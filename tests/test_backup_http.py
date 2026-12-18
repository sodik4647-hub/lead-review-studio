"""Read-only inspection of exact backup bytes; restore is separate CLI startup."""

import http.client
import json
import unittest
from urllib.parse import urlencode

from support import FIXTURE, KITE, LocalAppTestCase, csv_text


BACKUP = "/api/backup"
INSPECT = "/api/backup/inspect"
META_KEYS = {"version", "revision", "total", "historyCount", "profileCount", "statusCounts", "sameWorkspace", "sameSnapshot"}
SYNTHETIC_NOTE = "Заметку не печатать в сводке о копии"
EXTRA = ("Мастерская нового проекта", "Москва", "")


def inspect_file(app, raw, revision):
    conn = http.client.HTTPConnection("127.0.0.1", app.port, timeout=4)
    try:
        conn.request("POST", INSPECT + "?" + urlencode({"revision": revision}), body=raw, headers={
            "Origin": app.url, "Content-Type": "application/json",
        })
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()


class BackupHTTPAcceptance(LocalAppTestCase):
    def baseline(self):
        code, batch = self.imported(FIXTURE)
        self.assertEqual(code, 200, batch)
        kite = next(item for item in batch["items"] if item["company"] == KITE[0])
        code, state = self.edited(batch, kite, status="review", note=SYNTHETIC_NOTE)
        self.assertEqual(code, 200, state)
        return state

    def test_attachment_bytes_preflight_is_metadata_only_and_does_not_replace_active_state(self):
        recorded = self.baseline()
        original_history = self.app.json_call("GET", "/api/history")[1]
        code, headers, raw = self.app.request("GET", BACKUP)
        self.assertEqual(code, 200)
        self.assertIn("application/json", headers["content-type"])
        self.assertIn("attachment", headers["content-disposition"].lower())
        self.assertIn("lead-review-workspace.json", headers["content-disposition"])
        parsed = json.loads(raw)
        self.assertEqual(parsed["items"], recorded["items"])
        self.assertEqual(parsed["history"], original_history["entries"])
        self.assertIn(SYNTHETIC_NOTE, raw.decode())
        code, exact = inspect_file(self.app, raw, recorded["revision"])
        self.assertEqual(code, 200, exact)
        self.assertTrue(exact["backup"]["sameSnapshot"])
        self.assertTrue(exact["backup"]["sameWorkspace"])
        code, imported = self.imported(csv_text(EXTRA))
        self.assertEqual(code, 200, imported)
        active = self.state()
        timestamp = self.app.data_path.stat().st_mtime_ns
        active_file = self.app.data_path.read_bytes()
        code, metadata = inspect_file(self.app, raw, active["revision"])
        self.assertEqual(code, 200, metadata)
        self.assertEqual(set(metadata), {"revision", "backup"})
        self.assertEqual(set(metadata["backup"]), META_KEYS)
        self.assertEqual(metadata["revision"], active["revision"])
        self.assertEqual(metadata["backup"], {
            "version": 1, "revision": recorded["revision"], "total": 3, "historyCount": 1, "profileCount": 0,
            "statusCounts": {"new": 2, "review": 1, "ready": 0, "skipped": 0},
            "sameWorkspace": True, "sameSnapshot": False,
        })
        safe_view = json.dumps(metadata, ensure_ascii=False)
        self.assertNotIn(SYNTHETIC_NOTE, safe_view)
        self.assertNotIn(KITE[0], safe_view)
        self.assertEqual(self.state(), active)
        self.assertEqual(self.app.data_path.stat().st_mtime_ns, timestamp)
        self.assertEqual(self.app.data_path.read_bytes(), active_file)
        self.assertEqual(self.app.json_call("GET", "/api/history")[1]["entries"], original_history["entries"])

    def test_incomplete_older_file_and_stale_preflight_leave_active_workspace_unchanged(self):
        before = self.baseline()
        _, _, raw = self.app.request("GET", BACKUP)
        _, current = self.imported(csv_text(EXTRA))
        persisted = self.app.data_path.read_bytes()
        code, stale = inspect_file(self.app, raw, before["revision"])
        self.assertEqual(code, 409, stale)
        code, damaged = inspect_file(self.app, raw[:len(raw)//2], current["revision"])
        self.assertEqual(code, 400, damaged)
        self.assertIn("error", damaged)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"], current["items"])
        self.assertEqual(self.app.data_path.read_bytes(), persisted)

    def test_blank_workspace_backup_and_inspection_do_not_create_state_file(self):
        before = self.state()
        self.assertFalse(self.app.data_path.exists())
        code, _headers, raw = self.app.request("GET", BACKUP)
        self.assertEqual(code, 200)
        code, empty = inspect_file(self.app, raw, before["revision"])
        self.assertEqual(code, 200, empty)
        self.assertEqual(empty["backup"]["total"], 0)
        self.assertEqual(empty["backup"]["historyCount"], 0)
        self.assertEqual(empty["backup"]["statusCounts"], {"new": 0, "review": 0, "ready": 0, "skipped": 0})
        self.assertEqual(empty["backup"]["sameWorkspace"], None)
        self.assertTrue(empty["backup"]["sameSnapshot"])
        self.assertEqual(self.state(), before)
        self.assertFalse(self.app.data_path.exists())


if __name__ == "__main__":
    unittest.main()
