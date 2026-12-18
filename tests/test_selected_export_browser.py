"""Actual browser downloads for selected export, with no silent full fallback."""

from pathlib import Path
import re
import unittest
from urllib.parse import urlsplit

import test_browser
from support import FIXTURE, KITE, MARE, NAMI
from test_selected_export_http import CSV_NOTE, SELECTED_PATH, csv_rows


class SelectedExportBrowserAcceptance(test_browser.BrowserHarness):
    def baseline(self, width):
        _, blank = self.app.json_call("GET", "/api/state")
        code, batch = self.app.json_call("POST", "/api/import", {"revision": blank["revision"], "csv": FIXTURE})
        self.assertEqual(code, 200, batch)
        card = next(row for row in batch["items"] if row["company"] == KITE[0])
        code, reviewed = self.app.json_call("PATCH", "/api/item", {
            "revision": batch["revision"], "id": card["id"], "status": "review", "note": CSV_NOTE,
        })
        self.assertEqual(code, 200, reviewed)
        return self.page(width=width, height=800), reviewed

    def select(self, page, names):
        for name in names:
            page.locator("#table-body tr").filter(has_text=name).locator(".row-select").check()

    def test_mobile_two_selected_download_stays_distinct_from_full_and_does_not_write(self):
        page, before = self.baseline(360)
        file_before = self.app.data_path.read_bytes()
        mtime_before = self.app.data_path.stat().st_mtime_ns
        history_before = self.app.json_call("GET", "/api/history")
        touches = []
        page.on("request", lambda request: touches.append((request.method, urlsplit(request.url).path)))
        selected = page.locator("#export-selected-csv")
        test_browser.expect(selected).not_to_be_visible(timeout=5000)
        self.select(page, [MARE[0], KITE[0]])
        test_browser.expect(selected).to_be_enabled(timeout=5000)
        self.assertEqual(touches, [], "Selecting rows should not start a download or update")
        self.assert_viewport(page, 360)
        self.screenshot(page, "mobile-360-selected-export.png")
        with page.expect_download() as downloaded:
            selected.click()
        self.assertEqual(downloaded.value.suggested_filename, "lead-review-selected.csv")
        file_bytes = Path(downloaded.value.path()).read_bytes()
        self.assertTrue(file_bytes.startswith(b"\xef\xbb\xbf"))
        output = csv_rows(file_bytes)
        self.assertEqual([row["company"] for row in output], [KITE[0], MARE[0]])
        self.assertEqual((output[0]["status"], output[0]["note"]), ("review", "'" + CSV_NOTE))
        with page.expect_download() as full:
            page.locator("#export-csv").click()
        self.assertTrue(full.value.suggested_filename.endswith(".csv"))
        self.assertCountEqual([row["company"] for row in csv_rows(Path(full.value.path()).read_bytes())], [KITE[0], MARE[0], NAMI[0]])
        self.assertCountEqual(touches, [("POST", SELECTED_PATH), ("GET", "/api/export")])
        self.assertEqual(self.app.json_call("GET", "/api/state"), (200, before))
        self.assertEqual(self.app.json_call("GET", "/api/history"), history_before)
        self.assertEqual(self.app.data_path.read_bytes(), file_before)
        self.assertEqual(self.app.data_path.stat().st_mtime_ns, mtime_before)

    def test_stale_selection_shows_error_does_not_download_and_requires_new_choice(self):
        page, before = self.baseline(1440)
        self.select(page, [MARE[0], KITE[0]])
        downloads = []
        requests = []
        page.on("download", lambda download: downloads.append(download))
        page.on("request", lambda request: requests.append((request.method, urlsplit(request.url).path)))
        other = next(row for row in before["items"] if row["company"] == NAMI[0])
        code, second = self.app.json_call("PATCH", "/api/item", {
            "revision": before["revision"], "id": other["id"], "status": "ready", "note": "Изменено в другом окне",
        })
        self.assertEqual(code, 200, second)
        source_after_edit = self.app.data_path.read_bytes()
        with page.expect_response(lambda response: urlsplit(response.url).path == SELECTED_PATH) as invalid:
            page.locator("#export-selected-csv").click()
        self.assertEqual(invalid.value.status, 409)
        self.assertNotIn("content-disposition", invalid.value.headers)
        test_browser.expect(page.locator("#status-bar")).to_contain_text(re.compile(r"не выгружен|не создан", re.I), timeout=5000)
        test_browser.expect(page.locator("#batch-feedback")).to_contain_text(re.compile(r"выберите|снова", re.I), timeout=5000)
        test_browser.expect(page.locator("#batch-count")).to_contain_text(re.compile(r"\b0\b"), timeout=5000)
        self.assertEqual(downloads, [])
        self.assertNotIn(("GET", "/api/export"), requests)
        self.assertEqual(self.app.json_call("GET", "/api/state"), (200, second))
        self.assertEqual(self.app.data_path.read_bytes(), source_after_edit)
        self.select(page, [NAMI[0]])
        with page.expect_download() as downloaded:
            page.locator("#export-selected-csv").click()
        self.assertEqual(downloaded.value.suggested_filename, "lead-review-selected.csv")
        rows = csv_rows(Path(downloaded.value.path()).read_bytes())
        self.assertEqual([(row["company"], row["status"]) for row in rows], [(NAMI[0], "ready")])


if __name__ == "__main__":
    unittest.main()
