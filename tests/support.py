"""Local-only process, transport and synthetic data for release acceptance."""

import csv
import http.client
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOOPBACK = "127.0.0.1"


def csv_text(*rows):
    csv_file = io.StringIO(newline="")
    writer = csv.writer(csv_file)
    writer.writerow(["company", "city", "website"])
    writer.writerows(rows)
    return csv_file.getvalue()


# Reserved example domains are text-only fixtures. Tests never visit them.
KITE = ("Бюро «Синий змей»", "Казань", "https://kite.example")
NAMI = ("波デザイン", "京都", "https://nami.example/menu?locale=ja")
MARE = ('Café "Maré", Co.', "Porto", "")
FIXTURE = csv_text(KITE, NAMI, MARE, KITE)


class ManagedServer:
    """Run the shipped CLI. All checked requests go directly to its loopback."""

    def __init__(self, base):
        self.base = Path(base)
        self.data_path = self.base / "workspace.json"
        self.log_path = self.base / "server.log"
        self.port = None
        self.process = None

    @property
    def url(self):
        return f"http://{LOOPBACK}:{self.port}"

    def get_log(self):
        return self.log_path.read_text(encoding="utf-8", errors="replace") if self.log_path.exists() else ""

    def start(self, port=0):
        if self.process is not None:
            raise RuntimeError("Server is already running")
        self.port = None
        with self.log_path.open("w", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                [sys.executable, "-u", str(ROOT / "server.py"), "--port", str(port), "--data", str(self.data_path)],
                cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and self.process.poll() is None:
            if self.port is None:
                started = re.search(r"^Lead Review Studio: http://127\.0\.0\.1:(\d+)$", self.get_log(), re.MULTILINE)
                if started:
                    self.port = int(started.group(1))
                else:
                    time.sleep(0.03)
                    continue
            try:
                status, _, body = self.request("GET", "/api/state")
                if status == 200 and isinstance(json.loads(body).get("items"), list):
                    return self
            except (OSError, http.client.HTTPException, ValueError, AttributeError):
                pass
            time.sleep(0.03)
        log = self.get_log()
        self.stop()
        raise RuntimeError(f"Startup did not produce a state response:\n{log}")

    def stop(self):
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=3)
        self.process = None

    def request(self, method, path, payload=None):
        headers, body = {}, None
        if payload is not None:
            headers = {"Content-Type": "application/json", "Origin": self.url}
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        conn = http.client.HTTPConnection(LOOPBACK, self.port, timeout=3)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            return response.status, {key.lower(): val for key, val in response.getheaders()}, response.read()
        finally:
            conn.close()

    def json_call(self, method, path, payload=None):
        status, headers, raw = self.request(method, path, payload)
        if not headers.get("content-type", "").startswith("application/json"):
            raise AssertionError(f"Expected a JSON response, got HTTP {status} {headers!r}: {raw[:240]!r}")
        return status, json.loads(raw)


class LocalAppTestCase(unittest.TestCase):
    """Set up one isolated instance for a normal product acceptance scenario."""

    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="lead-review-http-")
        self.addCleanup(workspace.cleanup)
        self.app = ManagedServer(workspace.name)
        self.addCleanup(self.app.stop)
        self.app.start()

    def state(self):
        status, result = self.app.json_call("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(type(result["revision"]), int)
        self.assertIsInstance(result["items"], list)
        return result

    def imported(self, data=FIXTURE, revision=None):
        return self.app.json_call("POST", "/api/import", {
            "revision": self.state()["revision"] if revision is None else revision, "csv": data,
        })

    def edited(self, state, first, *, status="ready", note="Согласовали уточнить меню\nдо пятницы."):
        return self.app.json_call("PATCH", "/api/item", {
            "revision": state["revision"], "id": first["id"], "status": status, "note": note,
        })
