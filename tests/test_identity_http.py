"""Correcting imported company identity without recreating or overwriting cards."""

import json
import unittest

from support import FIXTURE, KITE, MARE, NAMI, LocalAppTestCase, csv_text
from test_backup_http import BACKUP, inspect_file

PATCH = "/api/item/identity"
NEW = ("Бюро Синий змей: новый филиал", "Уфа", "https://kite-updated.example")
SECOND_NEW = ("Бюро Синий змей", "Тула", "https://kite-updated.example/main")
NOTE = "Исходная заметка должна остаться"


class IdentityHTTPAcceptance(LocalAppTestCase):
    def baseline(self):
        code, batch = self.imported(FIXTURE)
        self.assertEqual(code, 200, batch)
        rows = {item["company"]: item for item in batch["items"]}
        code, reviewed = self.edited(batch, rows[KITE[0]], status="review", note=NOTE)
        self.assertEqual(code, 200, reviewed)
        return self.state(), rows

    def correct(self, state, item, fields):
        return self.app.json_call("PATCH", PATCH, {"revision": state["revision"], "id": item["id"],
                                                  **dict(zip(("company", "city", "website"), fields))})

    def test_corrected_identity_survives_restart_retaining_card_status_and_private_note(self):
        before, rows = self.baseline()
        original = rows[KITE[0]]
        code, changed = self.correct(before, original, NEW)
        self.assertEqual(code, 200, changed)
        self.assertEqual(changed["revision"], before["revision"] + 1)
        by_id = {row["id"]: row for row in changed["items"]}
        updated = by_id[original["id"]]
        self.assertEqual(tuple(updated[key] for key in ("company", "city", "website", "status", "note")), (*NEW, "review", NOTE))
        self.assertEqual(by_id[rows[MARE[0]]["id"]], rows[MARE[0]])
        history = self.app.json_call("GET", "/api/history?action=correction")
        self.assertEqual(history[0], 200)
        event, = history[1]["entries"]
        self.assertEqual(set(event), {"revision", "at", "action", "status", "count"})
        self.assertEqual((event["revision"], event["action"], event["status"], event["count"]),
                         (changed["revision"], "correction", "review", 1))
        self.app.stop()
        self.app.start()
        self.assertEqual(self.state(), changed)
        self.assertEqual(self.app.json_call("GET", "/api/history?action=correction"), history)

    def test_correction_collision_current_or_reserved_original_leaves_json_and_history_unchanged(self):
        before, rows = self.baseline()
        code, after = self.correct(before, rows[KITE[0]], NEW)
        self.assertEqual(code, 200, after)
        bytes_before = self.app.data_path.read_bytes()
        time_before = self.app.data_path.stat().st_mtime_ns
        history = self.app.json_call("GET", "/api/history")
        for conflict in (NEW, KITE):
            with self.subTest(conflict=conflict):
                code, error = self.correct(after, rows[NAMI[0]], conflict)
                self.assertEqual(code, 400, error)
                self.assertIsInstance(error["error"], str)
                self.assertEqual(self.state(), after)
                self.assertEqual(self.app.json_call("GET", "/api/history"), history)
                self.assertEqual(self.app.data_path.read_bytes(), bytes_before)
                self.assertEqual(self.app.data_path.stat().st_mtime_ns, time_before)

    def test_original_and_current_csv_records_are_duplicates_even_after_two_corrections_and_restart(self):
        before, rows = self.baseline()
        original = rows[KITE[0]]
        code, first = self.correct(before, original, NEW)
        self.assertEqual(code, 200, first)
        code, latest = self.correct(first, original, SECOND_NEW)
        self.assertEqual(code, 200, latest)
        self.app.stop()
        self.app.start()
        raw_file = self.app.data_path.read_bytes()
        code, dry = self.app.json_call("POST", "/api/preview", {"revision": latest["revision"], "csv": csv_text(KITE, SECOND_NEW)})
        self.assertEqual(code, 200, dry)
        self.assertEqual((dry["preview"]["added"], dry["preview"]["duplicates"]), (0, 2))
        code, imported = self.imported(csv_text(KITE, SECOND_NEW))
        self.assertEqual(code, 200, imported)
        self.assertEqual(imported["report"], {"added": 0, "duplicates": 2})
        self.assertEqual(self.state(), latest)
        self.assertEqual(self.app.data_path.read_bytes(), raw_file)
        corrected = next(row for row in latest["items"] if row["id"] == original["id"])
        self.assertEqual((corrected["company"], corrected["note"], corrected["status"]), (SECOND_NEW[0], NOTE, "review"))
        code, middle = self.app.json_call("POST", "/api/preview", {"revision": latest["revision"], "csv": csv_text(NEW)})
        self.assertEqual(code, 200, middle)
        self.assertEqual((middle["preview"]["added"], middle["preview"]["duplicates"]), (1, 0),
                         "Intermediate identities are not aliases; show the extra card in preview before importing")
        self.assertEqual(self.state(), latest)

    def test_reentering_identical_values_does_not_increase_revision_and_stale_edit_does_not_write(self):
        before, rows = self.baseline()
        history = self.app.json_call("GET", "/api/history")
        raw = self.app.data_path.read_bytes()
        code, same = self.correct(before, rows[KITE[0]], KITE)
        self.assertEqual(code, 200, same)
        self.assertEqual(same, before)
        self.assertEqual(self.app.data_path.read_bytes(), raw)
        self.assertEqual(self.app.json_call("GET", "/api/history"), history)
        code, authoritative = self.edited(before, rows[MARE[0]], status="ready", note="Проверено в другой вкладке")
        self.assertEqual(code, 200, authoritative)
        code, lost = self.correct(before, rows[KITE[0]], NEW)
        self.assertEqual(code, 409, lost)
        self.assertEqual(self.state(), authoritative)

    def test_backup_metadata_does_not_print_old_or_new_identity_and_csv_exports_only_current_values(self):
        before, rows = self.baseline()
        code, current = self.correct(before, rows[KITE[0]], NEW)
        self.assertEqual(code, 200, current)
        _, _, raw_csv = self.app.request("GET", "/api/export")
        decoded_csv = raw_csv.decode("utf-8-sig")
        self.assertIn(NEW[0], decoded_csv)
        self.assertNotIn(KITE[2], decoded_csv)
        _, _, backup = self.app.request("GET", BACKUP)
        code, metadata = inspect_file(self.app, backup, current["revision"])
        self.assertEqual(code, 200, metadata)
        self.assertTrue(metadata["backup"]["sameSnapshot"])
        summary = json.dumps(metadata, ensure_ascii=False)
        self.assertNotIn(KITE[0], summary)
        self.assertNotIn(NEW[0], summary)
        self.assertNotIn(NOTE, summary)


if __name__ == "__main__":
    unittest.main()
