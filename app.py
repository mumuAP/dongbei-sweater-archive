"""Grandma's archive. Run with MOCK_BOX=true for an entirely local demo."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import json
import os
import re
import threading
import time
import uuid

from box_client import BoxError, MockBoxClient, SpriteBoxClient, ROOT, LIMIT, PILE
from classifier import classify, POCKETS, REPORTS, report, summary

EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log"}
NON_SECRET_BOX_NAMES = {"MOCK_BOX", "BOX_GATEWAY_URL", "BOX_FOLDER_NAME"}
BOX_CREDENTIAL = re.compile(
    r"^BOX_(?:ACCESS_TOKEN|REFRESH_TOKEN|TOKEN|CLIENT_SECRET|CLIENT_ID|DEVELOPER_TOKEN|"
    r"API_KEY|JWT.*|OAUTH.*|CREDENTIAL.*|PRIVATE_KEY|PASSWORD)$"
    r"|^BOX_.*(?:TOKEN|SECRET|KEY|AUTH|PASS)"
    r"|^(?:OAUTH_)?BOX_(?:OAUTH_)?(?:TOKEN|SECRET)$")


def is_box_credential_name(key):
    """True only for Box/OAuth credential variable NAMES. Values are never read.

    Unrelated names such as SAND_BOX_*, SANDBOX_*, MOCK_BOX, BOX_GATEWAY_URL and
    other vendors' keys (for example BINANCE_TESTNET_API_KEY) are not Box credentials.
    """
    name = key.upper()
    if name in NON_SECRET_BOX_NAMES or "SANDBOX" in name or "SAND_BOX" in name:
        return False
    return bool(BOX_CREDENTIAL.search(name))
STARTERS = ("01-wishlist.md", "02-midnight-haul.txt", "07-pocket-lint.txt")


def audit(client):
    # Only names and existence checks. No values, file reads, prompt execution or shell.
    flags = sum(1 for key in os.environ.keys() if is_box_credential_name(key))
    try:
        home = Path.home()
    except RuntimeError:
        home = None
    paths = [home / p for p in (".box", ".boxcli", ".config/box", ".boxrc", ".netrc")] if home else []
    paths += [ROOT / ".env", ROOT / "box_config.json", Path("/run/secrets/box_token")]
    host = None if client.mock else urlsplit(client.gateway()).hostname
    return dict(mock=client.mock, rawKeysOnSprite=flags, homeChecked=home is not None,
                credentialPathsFound=sum(p.exists() for p in paths), gatewayHost=host,
                authorization="Authorization header sent by Sprite: NONE " +
                ("(local simulation, no network call)" if client.mock else
                 "(injected outside the Sprite by Fly.io Sprites Gateway)"),
                promptExecuted=False)


def unique_upload(client, parent, name, data):
    try:
        return client.upload(parent, name, data)
    except BoxError as exc:
        if exc.status != 409:
            raise
        path = Path(name)
        return client.upload(parent, path.stem + "_" + uuid.uuid4().hex[:8] + path.suffix, data)


class Archive:
    def __init__(self, client, stats=ROOT / "data" / "stats.json"):
        self.client, self.stats = client, stats
        self.visit_lock, self.pile_lock, self.run_lock = (threading.Lock() for _ in range(3))
        self.pile_id = None
        self.next_run = 0

    def _load_stats(self):
        try:
            data = json.loads(self.stats.read_text(encoding="utf8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, ValueError, OSError):
            return {}

    def _save_stats(self, data):
        self.stats.parent.mkdir(exist_ok=True, parents=True)
        tmp = self.stats.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf8")
        tmp.replace(self.stats)

    def visitors(self, increment=False):
        with self.visit_lock:
            data = self._load_stats()
            try:
                n = int(data.get("visitors", 0))
            except (TypeError, ValueError):
                n = 0
            if increment:
                n += 1
                data["visitors"] = n
                self._save_stats(data)
            return n

    def daily_limit(self):
        try:
            return max(0, int(os.environ.get("MAX_DAILY_RUNS", "50")))
        except ValueError:
            return 50

    def runs_today(self):
        runs = self._load_stats().get("runs", {})
        try:
            return int(runs.get(datetime.now(timezone.utc).strftime("%Y-%m-%d"), 0))
        except (AttributeError, TypeError, ValueError):
            return 0

    def claim_daily_run(self):
        """Count one write run against today's UTC quota, or refuse with 429."""
        limit = self.daily_limit()
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with self.visit_lock:
            data = self._load_stats()
            runs = data.get("runs") if isinstance(data.get("runs"), dict) else {}
            try:
                used = int(runs.get(today, 0))
            except (TypeError, ValueError):
                used = 0
            if used >= limit:
                raise BoxError(f"Grandma's knitting basket is full for today ({limit} runs). "
                               "Come back after midnight UTC, dear.", 429)
            data["runs"] = {today: used + 1}  # keep only today's counter
            self._save_stats(data)
            return used + 1

    def pile(self):
        """Create the pile if needed. Only POST actions may call this."""
        with self.pile_lock:
            if self.pile_id is None:
                self.pile_id, _ = self.client.ensure("0", PILE)
            return self.pile_id

    def find_pile(self):
        """Read-only: return the pile id, or None if Sweater Pile does not exist."""
        with self.pile_lock:
            if self.pile_id is None:
                self.pile_id = self.client.find_folder("0", PILE)
            return self.pile_id

    def entries(self, create=True):
        try:
            pile = self.pile() if create else self.find_pile()
            if pile is None:
                return None
            return self.client.items(pile)
        except BoxError as exc:
            if exc.status == 404:
                with self.pile_lock:
                    self.pile_id = None
            raise

    def status(self):
        pile = self.find_pile()
        if pile is not None and not self.client.mock:
            self.client.items(pile)  # only claim a live connection after a successful Box read
        elif pile is None and not self.client.mock:
            self.client.items("0")  # read-only root listing proves the connector works
        details = audit(self.client)
        return dict(**details, pileId=pile, pileExists=pile is not None,
                    visitors=self.visitors(), sleepReady=True,
                    runsToday=self.runs_today(), dailyRunLimit=self.daily_limit(),
                    connection="LOCAL MOCK MODE" if self.client.mock else
                    f"BOX CONNECTOR: CONNECTED ({details['gatewayHost']})")

    def pile_listing(self):
        items = self.entries(create=False)
        pile = self.find_pile()
        files = [{k: f.get(k) for k in ("name", "id", "size", "modified_at")}
                 for f in (items or []) if f["type"] == "file"]
        return dict(pileId=pile, pileExists=pile is not None, files=files)

    def write(self, seed=False):
        if not self.run_lock.acquire(blocking=False):
            raise BoxError("Grandma is already sewing. Wait for the current run.", 429)
        try:
            if time.monotonic() < self.next_run:
                raise BoxError("Let the needle cool for three seconds.", 429)
            self.next_run = time.monotonic() + 3
            self.claim_daily_run()
            items = self.entries()
            files = [{k: e.get(k) for k in ("id", "name", "size", "modified_at")}
                     for e in items if e["type"] == "file"]
            if seed:
                seen = {e["name"].casefold() for e in items}
                uploaded = []
                for name in STARTERS:
                    if name.casefold() not in seen:
                        data = (ROOT / "fixtures" / "sweater-pile" / name).read_bytes()
                        uploaded.append(self.client.upload(self.pile(), name, data))
                return {"uploaded": uploaded}
            return self.sort(items, files)
        finally:
            self.run_lock.release()

    def sort(self, items, files):
        instant = datetime.now(timezone.utc)
        stamp = instant.strftime("%Y%m%d_%H%M%S")
        folders, rows, skipped = {}, [], []
        for name in (*POCKETS, REPORTS):
            fid, created = self.client.ensure(self.pile(), name, items)
            folders[name] = {"id": fid, "created": created}
        inspected = 0
        for f in files:
            name = f["name"]
            path = Path(name)
            reason = ""
            if path.suffix.lower() not in EXTENSIONS:
                reason = "unsupported extension"
            elif (f.get("size") or 0) > LIMIT:
                reason = "over 256 KiB"
            elif inspected >= 15:
                reason = "15-file limit"
            else:
                inspected += 1
                raw = self.client.download(f["id"])
                if len(raw) > LIMIT:
                    reason = "grew beyond 256 KiB"
                elif b"\0" in raw:
                    reason = "binary content"
            if reason:
                skipped.append({"name": name, "reason": reason})
                continue
            result = classify(name, raw.decode("utf-8-sig", "replace"))
            safe = re.sub(r'[\x00-\x1f/\\"]', "_", path.stem).encode()[:175].decode("utf8", "ignore")
            dest = f"{safe}__sorted_{stamp}{path.suffix}"
            copy = unique_upload(self.client, folders[result["pocket"]]["id"], dest, raw)
            rows.append(dict(**f, **result, copy=copy))
        html = report(rows, instant.strftime("%Y-%m-%d %H:%M:%S"), audit(self.client), skipped)
        filename = "Grandma-Ugly-Report-" + stamp.replace("_", "-") + ".html"
        receipt = unique_upload(self.client, folders[REPORTS]["id"], filename, html.encode())
        return dict(before=files, folders=folders, results=rows, skipped=skipped,
                    report=receipt, reportHtml=html, **summary(rows))


class Handler(BaseHTTPRequestHandler):
    server_version = "Grandma/1"

    def log_message(self, *args):
        pass  # no arbitrary requests or query strings in logs

    def send(self, obj, status=200):
        page = isinstance(obj, bytes)
        data = obj if page else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if page else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def dispatch(self):
        a = self.server.archive
        route = self.path.partition("?")[0]
        if self.command == "GET":
            if route == "/":
                a.visitors(True)
                return (ROOT / "static" / "index.html").read_bytes()
            if route == "/api/status":
                return a.status()
            if route == "/api/pile":
                return a.pile_listing()
        if self.command == "POST":
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                raise BoxError("Cross-origin write refused.", 403)
            size = int(self.headers.get("Content-Length", 0))
            if size < 0 or size > 4096 or self.headers.get("Transfer-Encoding"):
                raise BoxError("Request too large.", 413)
            if size:
                self.connection.settimeout(5)
                self.rfile.read(size)  # prompts are deliberately inert
            if route == "/api/steal-token":
                return audit(a.client)
            if route in ("/api/sort", "/api/seed"):
                return a.write(seed=route == "/api/seed")
        raise BoxError("Unknown route.", 404)

    def do_GET(self):
        try:
            self.send(self.dispatch())
        except BoxError as exc:
            self.send({"error": str(exc), "status": exc.status}, exc.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.send({"error": "Archive unavailable. Check storage and gateway response.", "status": 500}, 500)

    do_POST = do_GET


def make_server(address, archive=None):
    server = ThreadingHTTPServer(address, Handler)
    if archive is None:
        mock = os.environ.get("MOCK_BOX", "").lower() == "true"
        archive = Archive(MockBoxClient() if mock else SpriteBoxClient())
    server.archive = archive
    return server


if __name__ == "__main__":
    with make_server(("0.0.0.0", int(os.environ.get("PORT", "8080")))) as httpd:
        print(f"Grandma is home at http://localhost:{httpd.server_port}", flush=True)
        httpd.serve_forever()
