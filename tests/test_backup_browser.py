"""Verify the real downloaded JSON, explicit inspection and manual CLI recovery."""

import json
from pathlib import Path
import re
import tempfile
import unittest
from urllib.parse import urlsplit

import test_browser
from support import FIXTURE, KITE, ManagedServer, csv_text
from test_backup_http import BACKUP, EXTRA, INSPECT, META_KEYS, SYNTHETIC_NOTE


class BackupBrowserAcceptance(test_browser.BrowserHarness):
    def baseline(self):
        _, blank = self.app.json_call("GET", "/api/state")
        code, batch = self.app.json_call("POST", "/api/import", {"revision": blank["revision"], "csv": FIXTURE})
        self.assertEqual(code, 200, batch)
        kite = next(item for item in batch["items"] if item["company"] == KITE[0])
        code, reviewed = self.app.json_call("PATCH", "/api/item", {
            "revision": batch["revision"], "id": kite["id"], "status": "review", "note": SYNTHETIC_NOTE,
        })
        self.assertEqual(code, 200, reviewed)
        return reviewed

    def open_backup_panel(self, page):
        page.locator("#backup-panel summary").click()
        test_browser.expect(page.locator("#backup-download")).to_be_visible(timeout=5000)

    def test_mobile_download_inspect_prior_snapshot_keep_live_data_then_manually_open_copy(self):
        earlier = self.baseline()
        original_history = self.app.json_call("GET", "/api/history")
        page = self.page(width=360, height=800)
        self.open_backup_panel(page)
        inspected_requests = []
        unexpected_writes = []

        def observe(request):
            name = urlsplit(request.url).path
            if name == INSPECT:
                inspected_requests.append(request)
            elif request.method in ("POST", "PATCH", "PUT", "DELETE"):
                unexpected_writes.append(request.url)

        page.on("request", observe)
        with page.expect_download() as downloaded:
            page.locator("#backup-download").click()
        artifact = downloaded.value
        self.assertEqual(artifact.suggested_filename, "lead-review-workspace.json")
        raw = Path(artifact.path()).read_bytes()
        self.assertEqual(json.loads(raw)["revision"], earlier["revision"])
        self.assertIn(SYNTHETIC_NOTE, raw.decode())
        code, current = self.app.json_call("POST", "/api/import", {"revision": earlier["revision"], "csv": csv_text(EXTRA)})
        self.assertEqual(code, 200, current)
        source_bytes = self.app.data_path.read_bytes()
        source_mtime = self.app.data_path.stat().st_mtime_ns
        with page.expect_response(lambda response: urlsplit(response.url).path == "/api/state") as refreshed:
            page.locator("#reload-state").click()
        self.assertEqual(refreshed.value.status, 200)
        test_browser.expect(page.locator("#table-body tr").filter(has_text=EXTRA[0])).to_have_count(1, timeout=5000)
        page.locator("#backup-file").set_input_files({"name": artifact.suggested_filename, "mimeType": "application/json", "buffer": raw})
        test_browser.expect(page.locator("#backup-inspect")).to_be_enabled(timeout=5000)
        test_browser.expect(page.locator("#backup-result")).not_to_be_visible(timeout=5000)
        self.assertEqual(inspected_requests, [], "Selecting a file must not run inspection or restore")
        with page.expect_response(lambda response: urlsplit(response.url).path == INSPECT) as result:
            page.locator("#backup-inspect").click()
        self.assertEqual(result.value.status, 200)
        preview = result.value.json()
        self.assertEqual(set(preview["backup"]), META_KEYS)
        self.assertEqual(preview["revision"], current["revision"])
        self.assertEqual((preview["backup"]["revision"], preview["backup"]["total"], preview["backup"]["sameSnapshot"]),
                         (earlier["revision"], 3, False))
        pane = page.locator("#backup-result")
        test_browser.expect(pane).to_be_visible(timeout=5000)
        test_browser.expect(pane).not_to_contain_text(SYNTHETIC_NOTE, timeout=5000)
        test_browser.expect(pane).not_to_contain_text(KITE[0], timeout=5000)
        test_browser.expect(page.locator("#backup-revision")).to_contain_text(str(earlier["revision"]), timeout=5000)
        test_browser.expect(page.locator("#table-body tr").filter(has_text=EXTRA[0])).to_have_count(1, timeout=5000)
        self.assertEqual(len(inspected_requests), 1)
        self.assertEqual(unexpected_writes, [])
        self.assertEqual(self.app.data_path.stat().st_mtime_ns, source_mtime)
        self.assertEqual(self.app.data_path.read_bytes(), source_bytes)
        self.assert_viewport(page, 360)
        self.screenshot(page, "mobile-360-backup-inspection.png")

        # Inspected bytes never select the active workspace. Opening them starts a separate process,
        # only after the running source has stopped, exactly as an operator would do.
        self.app.stop()
        with tempfile.TemporaryDirectory(prefix="lead-review-browser-restore-") as temporary:
            candidate = ManagedServer(temporary)
            artifact.save_as(str(candidate.data_path))
            try:
                candidate.start()
                self.assertEqual(candidate.json_call("GET", "/api/state"), (200, earlier))
                self.assertEqual(candidate.json_call("GET", "/api/history"), original_history)
                self.assertEqual(candidate.data_path.read_bytes(), raw)
            finally:
                candidate.stop()
        self.assertEqual(self.app.data_path.read_bytes(), source_bytes)
        self.app.start()
        self.assertEqual(self.app.json_call("GET", "/api/state"), (200, {"revision": current["revision"], "items": current["items"]}))

    def test_invalid_candidate_shows_readable_error_without_touching_workspace(self):
        active = self.baseline()
        original_data = self.app.data_path.read_bytes()
        page = self.page(width=1440)
        self.open_backup_panel(page)
        page.locator("#backup-file").set_input_files({"name": "uncompleted-copy.json", "mimeType": "application/json",
                                                     "buffer": b'{"version":1,"revision":1,"items":['})
        with page.expect_response(lambda response: urlsplit(response.url).path == INSPECT) as refused:
            page.locator("#backup-inspect").click()
        self.assertEqual(refused.value.status, 400)
        test_browser.expect(page.locator("#backup-feedback")).to_have_attribute("data-state", "error", timeout=5000)
        test_browser.expect(page.locator("#backup-feedback")).to_contain_text(re.compile(r"json|файл|копи", re.I), timeout=5000)
        test_browser.expect(page.locator("#backup-result")).not_to_be_visible(timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state"), (200, active))
        self.assertEqual(self.app.data_path.read_bytes(), original_data)


if __name__ == "__main__":
    unittest.main()
