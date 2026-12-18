"""Cross-feature normal operator flows, using the shipped local CLI."""
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import json
from pathlib import Path
import tempfile
from threading import Barrier
import unittest

from support import ManagedServer


SOURCE = (
    "company,city,website,status,note\n"
    "Лист,Тверь,https://leaf.example/original,new,- уточнить этап\n"
    "Мята,Тверь,,new,есть черновик дизайна\n"
    "Волна,Ижевск,,review,новый филиал\n"
)


class WorkspaceLifecycle(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="lead-integration-lifecycle-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.app = ManagedServer(self.directory).start()
        self.addCleanup(self.app.stop)
        initial = self.ok(self.app, "POST", "/api/import", {"revision": 0, "csv": SOURCE})
        self.assertEqual(initial["report"], {"added": 3, "duplicates": 0})
        self.assertEqual(initial["revision"], 1)
        self.items = initial["items"]
        self.first, self.second, self.third = [item["id"] for item in self.items]

    def ok(self, app, method, route, payload=None):
        code, result = app.json_call(method, route, payload)
        self.assertEqual(code, 200, result)
        return result

    def test_correct_review_profile_batch_and_exact_backup_copy_work_together(self):
        target = self.ok(self.app, "PATCH", "/api/item/identity", {
            "revision": 1, "id": self.first, "company": "Лист Ремесло",
            "city": "Тверь", "website": "https://leaf.example/final",
        })
        self.assertEqual((target["items"][0]["id"], target["items"][0]["note"]),
                         (self.first, "- уточнить этап"))
        profile = self.ok(self.app, "POST", "/api/screening/profiles", {
            "revision": 2, "name": "Проверка Твери",
            "rules": {"city": "Тверь", "website": "present"},
        })
        profile_id = profile["profile"]["id"]
        screening = self.ok(self.app, "POST", "/api/screening/preview", {
            "revision": 3, "rules": profile["profile"]["rules"],
        })
        self.assertEqual([row["id"] for row in screening["preview"]["rows"]], [self.first])
        self.assertNotIn("note", screening["preview"]["rows"][0])

        selection = {"revision": 3, "ids": [self.third, self.first], "status": "ready"}
        checked = self.ok(self.app, "POST", "/api/batch/preview", selection)
        saved = self.ok(self.app, "PATCH", "/api/batch", selection | {"confirmation": checked["confirmation"]})
        self.assertEqual(saved["batch"]["changed"], 2)
        self.assertEqual([item["status"] for item in saved["items"]], ["ready", "new", "ready"])

        original_again = self.ok(self.app, "POST", "/api/import", {"revision": 4, "csv": SOURCE})
        self.assertEqual(original_again["report"], {"added": 0, "duplicates": 3})
        self.assertEqual(original_again["items"], saved["items"])
        self.assertEqual(original_again["revision"], 4)
        self.assertEqual(self.ok(self.app, "GET", "/api/screening/profiles")["profiles"], profile["profiles"])

        history = self.ok(self.app, "GET", "/api/history")
        self.assertEqual([entry["action"] for entry in history["entries"]], ["batch_status", "correction"])
        self.assertNotIn("Лист", json.dumps(history, ensure_ascii=False))
        self.assertNotIn("уточнить", json.dumps(history, ensure_ascii=False))

        code, headers, raw_csv = self.app.request("POST", "/api/export/selected", {
            "revision": 4, "ids": [self.third, self.first],
        })
        self.assertEqual(code, 200)
        self.assertIn("lead-review-selected.csv", headers["content-disposition"])
        rows = list(csv.DictReader(io.StringIO(raw_csv.decode("utf-8-sig"), newline="")))
        self.assertEqual([row["company"] for row in rows], ["Лист Ремесло", "Волна"])
        self.assertEqual(rows[0]["note"], "'- уточнить этап")
        self.assertEqual(self.ok(self.app, "GET", "/api/state")["items"][0]["note"], "- уточнить этап")

        code, _, backup = self.app.request("GET", "/api/backup")
        self.assertEqual(code, 200)
        original_disk = self.app.data_path.read_bytes()
        restored_path = self.directory / "another workspace"
        restored_path.mkdir()
        (restored_path / "workspace.json").write_bytes(backup)
        copy_app = ManagedServer(restored_path).start()
        self.addCleanup(copy_app.stop)
        self.assertEqual(self.ok(copy_app, "GET", "/api/state"), {"revision": 4, "items": saved["items"]})
        self.assertEqual(self.ok(copy_app, "GET", "/api/history"), history)
        self.assertEqual(self.ok(copy_app, "GET", "/api/screening/profiles")["profiles"], profile["profiles"])
        after_copy = self.ok(copy_app, "DELETE", "/api/screening/profiles", {"revision": 4, "id": profile_id})
        self.assertEqual(after_copy, {"revision": 5, "profiles": []})
        self.assertEqual(self.ok(copy_app, "GET", "/api/state")["items"], saved["items"])
        self.assertEqual(self.app.data_path.read_bytes(), original_disk)

    def test_simultaneous_batch_and_identity_edit_share_one_revision_without_partial_save(self):
        plan = {"revision": 1, "ids": [self.first, self.second], "status": "ready"}
        checked = self.ok(self.app, "POST", "/api/batch/preview", plan)
        barrier = Barrier(2, timeout=5)

        def batch():
            barrier.wait()
            return self.app.json_call("PATCH", "/api/batch", plan | {"confirmation": checked["confirmation"]})

        def correction():
            barrier.wait()
            return self.app.json_call("PATCH", "/api/item/identity", {
                "revision": 1, "id": self.first, "company": "Лист у воды",
                "city": "Тверь", "website": "https://leaf.example/landing",
            })

        with ThreadPoolExecutor(max_workers=2) as pool:
            left, right = pool.submit(batch), pool.submit(correction)
            batch_result, correction_result = left.result(timeout=7), right.result(timeout=7)
        self.assertEqual(sorted([batch_result[0], correction_result[0]]), [200, 409])
        current = self.ok(self.app, "GET", "/api/state")
        events = self.ok(self.app, "GET", "/api/history")
        self.assertEqual(current["revision"], 2)
        self.assertEqual(events["total"], 1)
        self.assertEqual([item["note"] for item in current["items"]], [item["note"] for item in self.items])

        if batch_result[0] == 200:
            self.assertEqual(events["entries"][0]["action"], "batch_status")
            self.assertEqual([item["status"] for item in current["items"]], ["ready", "ready", "review"])
            self.assertEqual(current["items"][0]["company"], "Лист")
        else:
            self.assertEqual(events["entries"][0]["action"], "correction")
            self.assertEqual([item["status"] for item in current["items"]], ["new", "new", "review"])
            self.assertEqual(current["items"][0]["company"], "Лист у воды")
        self.app.stop()
        self.app.start()
        self.assertEqual(self.ok(self.app, "GET", "/api/state"), current)
        self.assertEqual(self.ok(self.app, "GET", "/api/history"), events)


if __name__ == "__main__":
    unittest.main()
