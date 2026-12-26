"""Minimal Sprites 2 Box gateway client and a filesystem simulator."""
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, quote
from urllib.request import Request, urlopen
import json
import os
import re
import subprocess
import threading
import uuid

ROOT = Path(__file__).resolve().parent
LIMIT = 256 * 1024
GATEWAY = "http://sprite.internal/v1/gateway"
PILE = "Sweater Pile"


class BoxError(Exception):
    def __init__(self, message, status=502, conflict=None):
        super().__init__(message)
        self.status, self.conflict = status, conflict


def multipart(parent, name, data):
    boundary = "quilt" + uuid.uuid4().hex
    attributes = json.dumps({"name": name, "parent": {"id": str(parent)}})
    safe = re.sub(r'["\\\r\n]', "_", name)
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="attributes"\r\n'
            f'Content-Type: application/json\r\n\r\n{attributes}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n')
    body = head.encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return body, "multipart/form-data; boundary=" + boundary


def request(url, data=None, mime="application/json", binary=False, timeout=15):
    headers = {"Content-Type": mime} if data is not None else {}
    req = Request(url, data=data, headers=headers)
    try:
        with urlopen(req, timeout=timeout) as response:
            if binary:
                return response.read(LIMIT + 1)
            return json.load(response)
    except HTTPError as exc:
        conflict = None
        if exc.code == 409:
            try:
                payload = json.loads(exc.read(65536))
                if payload.get("code") == "item_name_in_use":
                    found = payload.get("context_info", {}).get("conflicts", [])
                    conflict = found[0] if isinstance(found, list) and found else found
            except (ValueError, AttributeError, OSError):
                pass
        msg = {401: "Check connector authorization.", 403: "Check Box grants and gateway paths.",
               409: "A name is already in use.", 429: "Rate limited. Try again later."}
        raise BoxError(f"Box {req.get_method()} returned HTTP {exc.code}. " +
                       msg.get(exc.code, "Check access and retry."), exc.code, conflict) from None
    except (TimeoutError, URLError, OSError, ValueError):
        raise BoxError("Box gateway unreachable or invalid response. Check the connector.") from None


def discover():
    override = os.environ.get("BOX_GATEWAY_URL", "").strip()
    if override:
        return override.rstrip("/")
    state = None
    answered = False
    try:
        result = subprocess.run(["sprite-env", "connectors", "find", "box"], timeout=5,
                                capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
        answered = isinstance(data, dict)
        state = data.get("match") if answered else None
        url = ((data.get("connector") or {}).get("gateway_base_url")
               if isinstance(data, dict) else None)
        if state == "connected" and url:
            return url.rstrip("/")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        pass
    payload = request(GATEWAY + "/list", timeout=5)
    for entry in payload if isinstance(payload, list) else payload.get("connections", []):
        if any(str(entry.get(k, "")).lower() == "box" for k in ("provider", "name")):
            cid = entry.get("connection_id") or entry.get("id")
            if cid:
                return GATEWAY + "/box/" + quote(str(cid), safe="")
    detail = f" sprite-env reported match={state!r}." if answered else ""
    raise BoxError("No connected Box connector for this Sprite." + detail +
                   " Grant this Sprite access to Box in Fly.io.", 503)


class SpriteBoxClient:
    mock = False

    def __init__(self):
        self._url = None
        self.lock = threading.Lock()

    def gateway(self):
        with self.lock:
            if not self._url:
                url = discover()
                parts = urlsplit(url)
                if (parts.scheme not in ("http", "https") or parts.hostname != "sprite.internal"
                        or parts.username is not None or parts.query or parts.fragment):
                    raise BoxError("Expected a Sprites 2 gateway on sprite.internal.", 503)
                self._url = url
            return self._url

    def call(self, path, data=None, mime="application/json", binary=False):
        for attempt in range(2):
            try:
                return request(self.gateway() + path, data, mime, binary)
            except BoxError as exc:
                if exc.status not in (401, 403, 404, 502, 503):
                    raise
                with self.lock:
                    self._url = None
                if data is not None or attempt:
                    raise  # never replay an ambiguous write

    def find_folder(self, parent, name):
        """Read-only lookup. Returns the folder id, or None if it does not exist."""
        for item in self.items(parent):
            if item.get("type") == "folder" and str(item.get("name", "")).casefold() == name.casefold():
                return str(item["id"])
        return None

    def items(self, folder):
        entries = []
        base = f"/2.0/folders/{quote(str(folder), safe='')}/items?fields=id,name,type,size,modified_at&limit=100"
        offset = 0
        while True:
            page = self.call(base + (f"&offset={offset}" if offset else ""))
            batch = page["entries"]
            entries.extend(batch)
            offset += len(batch)
            if not batch or offset >= page.get("total_count", offset):
                return entries

    def ensure(self, parent, name, known=None):
        for item in self.items(parent) if known is None else known:
            if item["type"] == "folder" and item["name"].casefold() == name.casefold():
                return str(item["id"]), False
        data = json.dumps({"name": name, "parent": {"id": str(parent)}}).encode()
        try:
            return str(self.call("/2.0/folders", data)["id"]), True
        except BoxError as exc:
            if exc.status != 409:
                raise
            c = exc.conflict
            if isinstance(c, dict) and c.get("id") and c.get("type", "folder") == "folder":
                return str(c["id"]), False
            for item in self.items(parent):
                if item["type"] == "folder" and item["name"].casefold() == name.casefold():
                    return str(item["id"]), False
            raise

    def download(self, fid):
        return self.call(f"/2.0/files/{quote(str(fid), safe='')}/content", binary=True)

    def upload(self, parent, name, data):
        body, mime = multipart(parent, name, data)
        entry = self.call("/upload/files/content", body, mime)["entries"][0]
        return {"id": str(entry["id"]), "name": entry["name"]}


class MockBoxClient:
    mock = True
    pile = "mock-folder-pile"

    def __init__(self, fixtures=ROOT / "fixtures"):
        self.source = fixtures / "sweater-pile"
        self.out = fixtures / "out"
        self.folders = {self.pile: self.source}
        self.source.mkdir(exist_ok=True, parents=True)

    @staticmethod
    def file_id(path):
        return "mock-file-" + uuid.uuid5(uuid.NAMESPACE_URL, path.name).hex[:10]

    def find_folder(self, parent, name):
        """Read-only lookup. Never creates a folder."""
        if parent == "0" and name == PILE:
            return self.pile if self.source.is_dir() else None
        fid = "mock-folder-" + name.split()[0].lower()
        return fid if fid in self.folders else None

    def ensure(self, parent, name, known=None):
        if parent == "0" and name == PILE:
            self.source.mkdir(exist_ok=True, parents=True)
            self.folders[self.pile] = self.source
            return self.pile, False
        target = self.out / name
        fid = "mock-folder-" + name.split()[0].lower()
        created = not target.exists()
        target.mkdir(exist_ok=True, parents=True)
        self.folders[fid] = target
        return fid, created

    def items(self, folder):
        rows = []
        for p in sorted(self.folders[folder].iterdir()):
            if p.is_file() and not p.is_symlink():
                stat = p.stat()
                rows.append(dict(name=p.name, id=self.file_id(p), type="file", size=stat.st_size,
                                 modified_at=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()))
        return rows

    def download(self, fid):
        for path in self.source.iterdir():
            if not path.is_symlink() and path.is_file() and self.file_id(path) == fid:
                with path.open("rb") as f:
                    return f.read(LIMIT + 1)
        raise BoxError("Mock file disappeared. Refresh the pile.", 404)

    def upload(self, parent, name, data):
        path = self.folders[parent] / name
        try:
            with path.open("xb") as f:
                f.write(data)
        except FileExistsError:
            raise BoxError("Mock filename taken.", 409) from None
        return dict(id=self.file_id(path), name=name)
