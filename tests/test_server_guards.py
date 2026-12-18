"""Defensive checks against the project server, exclusively on loopback."""
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest

from csv_tools import MAX_CSV_BYTES
from server import MAX_BODY_BYTES, create_server


class ServerGuardTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="lead-review-guards-")
        self.addCleanup(workspace.cleanup)
        self.data_path = Path(workspace.name) / "workspace.json"
        self.server = create_server(self.data_path, port=0)
        self.addCleanup(self.server.server_close)
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02})
        self.thread.start()
        self.addCleanup(self._stop)
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"

    def _stop(self):
        self.server.shutdown()
        self.thread.join(timeout=3)

    def call(self, method, path, body=None, headers=None):
        target = HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            target.request(method, path, body=body, headers=headers or {})
            response = target.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            target.close()

    def import_call(self, **headers):
        head = {"Origin": self.origin, "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"}
        return self.call("POST", "/api/import", json.dumps({
            "revision": 0, "csv": "company,city\nОбразец,Самара\n",
        }), head | headers)

    def test_explicit_bind_and_same_origin_mutation(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        status, headers, raw = self.import_call()
        self.assertEqual(status, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(json.loads(raw)["report"], {"added": 1, "duplicates": 0})
        self.assertTrue(self.data_path.exists())

    def test_foreign_origins_and_hosts_do_not_write_local_data(self):
        for overrides in [
            {"Origin": "https://different.example"},
            {"Host": "different.example"},
            {"Origin": "null"},
            {"Sec-Fetch-Site": "cross-site"},
        ]:
            with self.subTest(headers=overrides):
                status, headers, raw = self.import_call(**overrides)
                self.assertEqual(status, 403)
                self.assertNotIn("Access-Control-Allow-Origin", headers)
                self.assertIsInstance(json.loads(raw)["error"], str)
        self.assertFalse(self.data_path.exists())

    def test_invalid_length_and_media_type_do_not_write_local_data(self):
        status, _, _ = self.call("POST", "/api/import", "not-json", {"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        status, _, _ = self.call("POST", "/api/import", None, {
            "Content-Type": "application/json",
            "Content-Length": str(MAX_BODY_BYTES + 1),
        })
        self.assertEqual(status, 413)
        status, _, _ = self.call("POST", "/api/import", None, {
            "Content-Type": "application/json",
            "Content-Length": "abc",
        })
        self.assertEqual(status, 400)
        self.assertFalse(self.data_path.exists())

    def test_reject_ambiguous_properties_and_unexpected_fields(self):
        samples = [
            '{"revision":0,"revision":0,"csv":"data"}',
            '{"revision":0,"csv":"data","unknown":true}',
            '{"revision":NaN,"csv":"data"}',
            "[]",
        ]
        for body in samples:
            with self.subTest(body=body):
                status, _, raw = self.call("POST", "/api/import", body, {"Content-Type": "application/json"})
                self.assertEqual(status, 400)
                self.assertIsInstance(json.loads(raw)["error"], str)
        self.assertFalse(self.data_path.exists())

    def test_no_workspace_static_route_and_normal_header_only_requests(self):
        self.assertEqual(self.import_call()[0], 200)
        self.assertTrue(self.data_path.exists())
        self.assertEqual(self.call("GET", "/workspace.json")[0], 404)
        status, headers, readme = self.call("GET", "/README.md")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/plain; charset=utf-8")
        self.assertIn(b"--data ./workspace.json", readme)
        status, headers, body = self.call("HEAD", "/api/state")
        self.assertEqual(status, 200)
        self.assertGreater(int(headers["Content-Length"]), 0)
        self.assertEqual(body, b"")
        status, headers, _ = self.call("PUT", "/api/state")
        self.assertEqual(status, 405)
        self.assertEqual(headers["Allow"], "GET, HEAD")

    def test_export_is_attachment_and_includes_utf8_bom_once(self):
        self.assertEqual(self.import_call()[0], 200)
        status, headers, raw = self.call("GET", "/api/export")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="lead-review.csv"')
        self.assertTrue(raw.decode("utf-8-sig").startswith("company,city,website,status,note\r\n"))
        self.assertIn("Образец,Самара", raw.decode("utf-8"))

    def test_exact_raw_csv_limit_supports_standard_unicode_json_encoding(self):
        header = "company,city,website,status,note\n"
        note = "п" * 925
        records = "".join(f"Демо {num:04d},Казань,,new,{note}\n" for num in range(2200))
        data = header + records
        padding = MAX_CSV_BYTES - len(data.encode("utf-8"))
        self.assertGreaterEqual(padding, 0)
        data += "\n" * padding
        self.assertEqual(len(data.encode("utf-8")), MAX_CSV_BYTES)
        for value, expected in ((data, 200), (data + "\n", 400)):
            body = json.dumps({"revision": 0, "csv": value}, ensure_ascii=True)
            self.assertGreater(len(body), MAX_CSV_BYTES * 2)
            status, _, raw = self.call("POST", "/api/preview", body, {"Content-Type": "application/json"})
            self.assertEqual(status, expected)
            result = json.loads(raw)
            if expected == 200:
                self.assertEqual(result["preview"]["total"], 2200)
                self.assertEqual(len(result["preview"]["rows"]), 8)
            else:
                self.assertIn("4 МиБ", result["error"])
        self.assertFalse(self.data_path.exists())

    def test_identity_form_accepts_maximum_unicode_fields_in_normal_json(self):
        status, _, raw = self.import_call()
        self.assertEqual(status, 200)
        article = json.loads(raw)["items"][0]
        changed = {"revision": 1, "id": article["id"], "company": "🍋" * 200,
                   "city": "🌳" * 160, "website": "📄" * 1024}
        body = json.dumps(changed, ensure_ascii=True)
        self.assertGreater(len(body), 16 * 1024)
        status, _, raw = self.call("PATCH", "/api/item/identity", body, {"Content-Type": "application/json"})
        self.assertEqual(status, 200)
        updated = json.loads(raw)["items"][0]
        self.assertEqual(updated["id"], article["id"])
        for field in ("company", "city", "website"):
            self.assertEqual(updated[field], changed[field])


if __name__ == "__main__":
    unittest.main()
