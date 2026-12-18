"""Read-only qualification rules through the real loopback product entry point."""

import csv
import io
import unittest

from support import LocalAppTestCase

NORTH = "Санкт-Петербург"
ELKA = "Кофейня «Ёлка»"
MARE = "Café Maré"
PERM = "Студия «Ёлка»"
TEXT_WEBSITE = "Нами"
JP = "波デザイン"
NOTE_ONLY = "Заметку не показывать в отборе"
ROWS = (
    (ELKA, NORTH, "", "new", "Договориться о времени"),
    (MARE, NORTH, "https://mare.example/menu", "ready", ""),
    (PERM, "Пермь", "", "new", ""),
    (TEXT_WEBSITE, "京都", "сайт уточняется", "new", ""),
    (JP, "京都", "   ", "review", NOTE_ONLY),
)


def screening_csv():
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["company", "city", "website", "status", "note"])
    writer.writerows(ROWS)
    return output.getvalue()


class ScreeningHTTPAcceptance(LocalAppTestCase):
    def baseline(self):
        code, batch = self.imported(screening_csv())
        self.assertEqual(code, 200, batch)
        return self.state()

    def preview(self, state, rules, limit=None):
        request = {"revision": state["revision"], "rules": rules}
        if limit is not None:
            request["limit"] = limit
        code, result = self.app.json_call("POST", "/api/screening/preview", request)
        self.assertEqual(code, 200, result)
        self.assertEqual(result["revision"], state["revision"])
        self.assertEqual(result["preview"]["limit"], limit if limit is not None else 20)
        return result["preview"]

    def test_combine_city_status_empty_website_and_unicode_query(self):
        state = self.baseline()
        report = self.preview(state, {"city": "  саНКТ-пеТЕРбург  ", "status": "new", "website": "absent", "query": "ЁлКА"})
        self.assertEqual(report["total"], 1)
        row, = report["rows"]
        self.assertEqual(set(row), {"id", "company", "city", "website", "status", "reasons"})
        self.assertEqual((row["company"], row["city"], row["website"], row["status"]), (ELKA, NORTH, "", "new"))
        self.assertEqual(len(row["reasons"]), 4)
        self.assertTrue(all(isinstance(reason, str) and reason for reason in row["reasons"]))
        decomposed = self.preview(state, {"query": "  CAFE\u0301  "})
        self.assertEqual([row["company"] for row in decomposed["rows"]], [MARE])
        japanese = self.preview(state, {"query": "京都", "website": "absent"})
        self.assertEqual([row["company"] for row in japanese["rows"]], [JP])

    def test_literal_present_absent_notes_excluded_and_no_match(self):
        state = self.baseline()
        present = self.preview(state, {"website": "present"})
        self.assertCountEqual([row["company"] for row in present["rows"]], [MARE, TEXT_WEBSITE])
        missing = self.preview(state, {"website": "absent"})
        self.assertCountEqual([row["company"] for row in missing["rows"]], [ELKA, JP, PERM])
        address = self.preview(state, {"query": "mare.example"})
        self.assertEqual([row["company"] for row in address["rows"]], [MARE])
        for query in (NOTE_ONLY, "Не существует в списке"):
            with self.subTest(query=query):
                no_match = self.preview(state, {"query": query})
                self.assertEqual((no_match["total"], no_match["rows"]), (0, []))

    def test_preview_bounds_and_leaves_json_revision_history_untouched(self):
        before = self.baseline()
        code, reviewed = self.edited(before, before["items"][0], status="review", note=NOTE_ONLY)
        self.assertEqual(code, 200, reviewed)
        self.assertEqual(reviewed, self.state())
        original_file = self.app.data_path.read_bytes()
        original_time = self.app.data_path.stat().st_mtime_ns
        original_history = self.app.json_call("GET", "/api/history")
        limited = self.preview(reviewed, {}, limit=1)
        self.assertGreater(limited["total"], len(limited["rows"]))
        self.assertEqual(limited["total"], len(ROWS))
        self.assertEqual(limited["rows"][0]["reasons"], [])
        self.preview(reviewed, {"website": "absent"}, limit=50)
        self.preview(reviewed, {"query": "Не существует в списке"})
        self.assertEqual(self.state(), reviewed)
        self.assertEqual(self.app.json_call("GET", "/api/history"), original_history)
        self.assertEqual(self.app.data_path.read_bytes(), original_file)
        self.assertEqual(self.app.data_path.stat().st_mtime_ns, original_time)

    def test_empty_workspace_preview_does_not_create_workspace_file(self):
        before = self.state()
        self.assertFalse(self.app.data_path.exists())
        report = self.preview(before, {"website": "absent"})
        self.assertEqual((report["total"], report["rows"]), (0, []))
        self.assertEqual(self.state(), before)
        self.assertFalse(self.app.data_path.exists())

    def test_stale_preview_and_unavailable_rule_do_not_update_state(self):
        before = self.baseline()
        code, current = self.edited(before, before["items"][0], status="review", note=NOTE_ONLY)
        self.assertEqual(code, 200, current)
        code, stale = self.app.json_call("POST", "/api/screening/preview", {
            "revision": before["revision"], "rules": {"city": NORTH},
        })
        self.assertEqual(code, 409, stale)
        code, invalid = self.app.json_call("POST", "/api/screening/preview", {
            "revision": current["revision"], "rules": {"notes": NOTE_ONLY},
        })
        self.assertEqual(code, 400, invalid)
        self.assertEqual(self.state(), current)


if __name__ == "__main__":
    unittest.main()
