"""Run the unit suite, exercise the real mock server, then check persisted output."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from urllib.request import urlopen, Request

from app import make_server, ROOT

os.chdir(ROOT)
os.environ["MOCK_BOX"] = "true"
subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], check=True)
with make_server(("127.0.0.1", 0)) as server:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for route in ("/", "/api/status", "/api/pile", "/api/sort", "/api/steal-token"):
            body = b"{}" if route in ("/api/sort", "/api/steal-token") else None
            req = Request(f"http://127.0.0.1:{server.server_port}" + route, data=body)
            with urlopen(req, timeout=15) as resp:
                print(req.get_method(), route, resp.status)
                assert resp.status == 200
                if route == "/":
                    assert b"Ugly Sweater Archive" in resp.read()
                    continue
                obj = json.load(resp)
                if route == "/api/status":
                    assert obj["mock"]
                if route == "/api/pile":
                    assert obj["files"]
                if route == "/api/sort":
                    out = ROOT / "fixtures" / "out"
                    assert obj["results"]
                    for row in obj["results"]:
                        source = ROOT / "fixtures" / "sweater-pile" / row["name"]
                        assert (out / row["pocket"] / row["copy"]["name"]).read_bytes() == source.read_bytes()
                    report = out / "Knitted Reports" / obj["report"]["name"]
                    assert report.read_bytes() == obj["reportHtml"].encode()
                    print(len(obj["results"]), "copies verified.", report)
                if route == "/api/steal-token":
                    assert not obj["promptExecuted"]
    finally:
        server.shutdown()
        thread.join()
print("Mock verification passed.")
