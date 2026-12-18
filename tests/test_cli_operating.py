"""Non-default startup and recovery on disposable real CLI workspaces."""
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest

from support import ROOT


class CLIOperatingConditions(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory(prefix="lead-review-operating-")
        self.addCleanup(box.cleanup)
        self.folder = Path(box.name)
        self.cwd = self.folder / "Папка старта с пробелами"
        self.data_folder = self.folder / "Работа с копиями"
        self.cwd.mkdir()
        self.data_folder.mkdir()
        self.data_path = self.data_folder / "Клиенты демо.json"
        self.environment = os.environ.copy()
        self.environment.pop("PYTHONPATH", None)
        self.environment["PYTHONIOENCODING"] = "utf-8"

    def arguments(self, path, port):
        return [sys.executable, "-B", str(ROOT / "server.py"), "--port", str(port), "--data", str(path)]

    def startup_failure(self, path, port=0):
        result = subprocess.run(
            self.arguments(path, port), cwd=self.cwd, env=self.environment, stdin=subprocess.DEVNULL,
            capture_output=True, timeout=5, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 1, (result.stdout, result.stderr))
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    @contextmanager
    def server(self, path, port=0):
        with tempfile.TemporaryDirectory(dir=self.folder, prefix="cli-log-") as target:
            log = Path(target) / "process.log"
            with log.open("wb") as stream:
                process = subprocess.Popen(
                    self.arguments(path, port), cwd=self.cwd, env=self.environment, stdin=subprocess.DEVNULL,
                    stdout=stream, stderr=subprocess.STDOUT,
                )
            try:
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline:
                    report = log.read_text(encoding="utf-8", errors="replace")
                    match = re.search(r"^Lead Review Studio: http://127\.0\.0\.1:(\d+)$", report, re.MULTILINE)
                    if match:
                        break
                    if process.poll() is not None:
                        self.fail(report)
                    time.sleep(0.02)
                else:
                    self.fail("Server failed to start within six seconds: " + report)
                yield process, int(match.group(1)), log
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=5)

    def HTTP(self, port, method, route, payload=None):
        headers = {} if payload is None else {"Content-Type": "application/json"}
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            client.request(method, route, body=body, headers=headers)
            response = client.getresponse()
            raw = response.read()
            kind = response.getheader("Content-Type", "")
            return response.status, json.loads(raw) if kind.startswith("application/json") else raw
        finally:
            client.close()

    @unittest.skipUnless(os.name == "posix", "SIGINT and POSIX process behavior")
    def test_external_working_directory_cyrillic_then_sigint_restart(self):
        with self.server(self.data_path) as (app, port, log):
            code, page = self.HTTP(port, "GET", "/")
            self.assertEqual(code, 200)
            self.assertIn(b'id="table-body"', page)
            code, imported = self.HTTP(port, "POST", "/api/import", {
                "revision": 0, "csv": "company,city\nБулочная Полёт,Казань\n",
            })
            self.assertEqual(code, 200)
            self.assertTrue(self.data_path.is_file())
            self.assertEqual(list(self.cwd.iterdir()), [])
            app.send_signal(signal.SIGINT)
            self.assertEqual(app.wait(timeout=5), 0)
            self.assertNotIn("Traceback", log.read_text(encoding="utf-8"))
        with self.server(self.data_path, port=port) as (_, reopened_port, _):
            self.assertEqual(reopened_port, port)
            self.assertEqual(self.HTTP(port, "GET", "/api/state"),
                             (200, {"revision": 1, "items": imported["items"]}))

    def test_occupied_port_refuses_with_retry_advice_and_no_data_write(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen(1)
            port = occupied.getsockname()[1]
            report = self.startup_failure(self.data_path, port=port)
            self.assertIn("другой порт", report)
            self.assertFalse(self.data_path.exists())
        with self.server(self.data_path, port=port) as (_, reopened, _):
            self.assertEqual(reopened, port)
            self.assertEqual(self.HTTP(port, "GET", "/api/state"), (200, {"revision": 0, "items": []}))

    @unittest.skipUnless(os.name == "posix", "POSIX read-only permission bits")
    def test_readonly_workspace_can_be_read_but_explicit_save_refuses_without_replacing(self):
        snapshot = b'{"version":1,"revision":0,"items":[]}\n'
        self.data_path.write_bytes(snapshot)
        self.data_path.chmod(0o400)
        with self.server(self.data_path) as (_, port, _):
            self.assertEqual(self.HTTP(port, "GET", "/api/state"), (200, {"revision": 0, "items": []}))
            code, refused = self.HTTP(port, "POST", "/api/import", {
                "revision": 0, "csv": "company,city\nРучей,Омск\n",
            })
            self.assertEqual(code, 503)
            self.assertIn("только для чтения", refused["error"])
            self.assertEqual(self.data_path.read_bytes(), snapshot)
            self.assertEqual(stat.S_IMODE(self.data_path.stat().st_mode), 0o400)
            self.assertEqual(self.HTTP(port, "GET", "/api/backup")[0], 200)

    @unittest.skipUnless(os.name == "posix", "POSIX directory/read permissions")
    def test_permission_denied_has_distinct_readable_file_and_directory_diagnostics(self):
        self.data_folder.chmod(0o500)
        try:
            if os.access(self.data_folder, os.W_OK):
                self.skipTest("Test process can override directory permissions")
            report = self.startup_failure(self.data_path)
            self.assertIn("Нет прав на рабочую папку", report)
            self.assertFalse(self.data_path.exists())
        finally:
            self.data_folder.chmod(0o700)

        original = b'{"version":1,"revision":0,"items":[]}\n'
        self.data_path.write_bytes(original)
        self.data_path.chmod(0)
        try:
            report = self.startup_failure(self.data_path)
            self.assertIn("Нет прав на чтение рабочего JSON", report)
        finally:
            self.data_path.chmod(0o600)
        self.assertEqual(self.data_path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
