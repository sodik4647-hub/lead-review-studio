"""Selected-only CSV must never silently become all-card export."""

import csv
import io
import json
import unittest

from support import FIXTURE, KITE, MARE, NAMI, LocalAppTestCase, csv_text

SELECTED_PATH = "/api/export/selected"
CSV_NOTE = "- Уточнить весеннее меню\nСпросить про цены"


def csv_rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))


class SelectedExportHTTPAcceptance(LocalAppTestCase):
    def baseline(self):
        code, batch = self.imported(FIXTURE)
        self.assertEqual(code, 200, batch)
        rows = {item["company"]: item for item in batch["items"]}
        code, reviewed = self.edited(batch, rows[KITE[0]], status="review", note=CSV_NOTE)
        self.assertEqual(code, 200, reviewed)
        return self.state(), rows

    def test_attachment_has_only_selected_in_workspace_order_and_can_be_read_without_writes(self):
        before, rows = self.baseline()
        original_file = self.app.data_path.read_bytes()
        original_time = self.app.data_path.stat().st_mtime_ns
        history = self.app.json_call("GET", "/api/history")
        code, headers, raw = self.app.request("POST", SELECTED_PATH, {
            "revision": before["revision"], "ids": [rows[MARE[0]]["id"], rows[KITE[0]]["id"]],
        })
        self.assertEqual(code, 200)
        self.assertIn("text/csv", headers["content-type"])
        self.assertIn('filename="lead-review-selected.csv"', headers["content-disposition"])
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        exported = csv_rows(raw)
        self.assertEqual([row["company"] for row in exported], [KITE[0], MARE[0]])
        self.assertEqual(set(exported[0]), {"company", "city", "website", "status", "note"})
        self.assertEqual((exported[0]["status"], exported[0]["note"]), ("review", "'" + CSV_NOTE))
        code, full_headers, full = self.app.request("GET", "/api/export")
        self.assertEqual(code, 200)
        self.assertIn('filename="lead-review.csv"', full_headers["content-disposition"])
        self.assertCountEqual([row["company"] for row in csv_rows(full)], [KITE[0], NAMI[0], MARE[0]])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.app.json_call("GET", "/api/history"), history)
        self.assertEqual(self.app.data_path.read_bytes(), original_file)
        self.assertEqual(self.app.data_path.stat().st_mtime_ns, original_time)

    def test_empty_duplicate_and_missing_selection_return_no_attachment(self):
        before, rows = self.baseline()
        known = rows[KITE[0]]["id"]
        original_file = self.app.data_path.read_bytes()
        for ids in ([], [known, known], [known, "not-in-this-list"]):
            with self.subTest(ids=ids):
                code, headers, raw = self.app.request("POST", SELECTED_PATH, {"revision": before["revision"], "ids": ids})
                self.assertEqual(code, 400)
                self.assertNotIn("content-disposition", headers)
                self.assertIn("application/json", headers["content-type"])
                self.assertIsInstance(json.loads(raw)["error"], str)
                self.assertNotIn(KITE[0], raw.decode())
                self.assertEqual(self.state(), before)
                self.assertEqual(self.app.data_path.read_bytes(), original_file)

    def test_later_review_expires_selection_without_csv_and_fresh_choice_is_required(self):
        before, rows = self.baseline()
        ids = [rows[NAMI[0]]["id"], rows[MARE[0]]["id"]]
        code, current = self.edited(before, rows[KITE[0]], status="ready", note="Решение другого окна")
        self.assertEqual(code, 200, current)
        raw_file = self.app.data_path.read_bytes()
        code, headers, raw = self.app.request("POST", SELECTED_PATH, {"revision": before["revision"], "ids": ids})
        self.assertEqual(code, 409)
        self.assertNotIn("content-disposition", headers)
        self.assertIsInstance(json.loads(raw)["error"], str)
        self.assertEqual(self.state(), current)
        self.assertEqual(self.app.data_path.read_bytes(), raw_file)
        code, _, raw = self.app.request("POST", SELECTED_PATH, {"revision": current["revision"], "ids": ids})
        self.assertEqual(code, 200)
        self.assertEqual([row["company"] for row in csv_rows(raw)], [NAMI[0], MARE[0]])

    def test_api_supports_250_selected_cards_and_rejects_251_without_partial_csv(self):
        code, baseline = self.imported(csv_text(*((f"Карточка примера {index:03d}", "Казань", "") for index in range(251))))
        self.assertEqual(code, 200, baseline)
        ids = [item["id"] for item in baseline["items"]]
        code, _, raw = self.app.request("POST", SELECTED_PATH, {"revision": baseline["revision"], "ids": ids[1:]})
        self.assertEqual(code, 200)
        self.assertEqual(len(csv_rows(raw)), 250)
        code, headers, _ = self.app.request("POST", SELECTED_PATH, {"revision": baseline["revision"], "ids": ids})
        self.assertEqual(code, 400)
        self.assertNotIn("content-disposition", headers)
        self.assertEqual(self.state()["revision"], baseline["revision"])


if __name__ == "__main__":
    unittest.main()
