"""Independent browser acceptance of ordinary company data corrections."""

import re
import unittest
from urllib.parse import urlsplit

import test_browser
from support import FIXTURE, KITE, MARE

IDENTITY_PATH = "/api/item/identity"
CORRECTION = ("Бюро «Синий змей II»", "Уфа", "https://kite-updated.example")
SERVER_NOTE = "Прежняя сохранённая заметка"
DRAFT_NOTE = "Новый черновик заметки"


class IdentityBrowserAcceptance(test_browser.BrowserHarness):
    def baseline(self, width=360):
        _, blank = self.app.json_call("GET", "/api/state")
        code, batch = self.app.json_call("POST", "/api/import", {"revision": blank["revision"], "csv": FIXTURE})
        self.assertEqual(code, 200, batch)
        original = next(row for row in batch["items"] if row["company"] == KITE[0])
        code, before = self.app.json_call("PATCH", "/api/item", {
            "revision": batch["revision"], "id": original["id"], "status": "review", "note": SERVER_NOTE,
        })
        self.assertEqual(code, 200, before)
        return self.page(width=width, height=800), before, original["id"]

    def fill_identity(self, page, fields):
        for selector, value in zip(("#identity-company", "#identity-city", "#identity-website"), fields):
            page.locator(selector).fill(value)

    def submit(self, page, expected_status):
        with page.expect_response(lambda response: urlsplit(response.url).path == IDENTITY_PATH and response.request.method == "PATCH") as submit:
            page.locator("#identity-save").click()
        self.assertEqual(submit.value.status, expected_status, submit.value.json())
        return submit.value.json()

    def test_mobile_corrects_company_identity_not_local_review_draft_or_saved_note(self):
        page, before, original_id = self.baseline()
        self.open_editor(page, KITE[0])
        page.locator("#editor-note").fill(DRAFT_NOTE)
        page.locator("#identity-open").click()
        test_browser.expect(page.locator("#identity-dialog")).to_be_visible(timeout=5000)
        test_browser.expect(page.locator("#identity-company")).to_have_value(KITE[0], timeout=5000)
        test_browser.expect(page.locator("#identity-city")).to_have_value(KITE[1], timeout=5000)
        test_browser.expect(page.locator("#identity-website")).to_have_value(KITE[2], timeout=5000)
        self.fill_identity(page, CORRECTION)
        self.assert_viewport(page, 360)
        self.screenshot(page, "mobile-360-edit-company.png", full_page=False)
        self.submit(page, 200)
        test_browser.expect(page.locator("#identity-dialog")).not_to_be_visible(timeout=5000)
        test_browser.expect(page.locator("#table-body tr").filter(has_text=CORRECTION[0])).to_have_count(1, timeout=5000)
        test_browser.expect(page.locator("#editor-note")).to_have_value(DRAFT_NOTE, timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["revision"], before["revision"] + 1)
        current = next(row for row in self.app.json_call("GET", "/api/state")[1]["items"] if row["id"] == original_id)
        self.assertEqual(tuple(current[field] for field in ("company", "city", "website", "status", "note")),
                         (*CORRECTION, "review", SERVER_NOTE))
        with page.expect_response(lambda response: urlsplit(response.url).path == "/api/state"):
            page.reload(wait_until="domcontentloaded")
        self.open_editor(page, CORRECTION[0])
        test_browser.expect(page.locator("#editor-note")).to_have_value(SERVER_NOTE, timeout=5000)
        test_browser.expect(page.locator("#editor-status")).to_have_value("review", timeout=5000)
        self.assert_viewport(page, 360)

    def test_collision_gives_readable_error_preserves_dialog_and_disk_then_cancel(self):
        page, before, _original_id = self.baseline(width=1440)
        old_file = self.app.data_path.read_bytes()
        old_mtime = self.app.data_path.stat().st_mtime_ns
        self.open_editor(page, KITE[0])
        page.locator("#identity-open").click()
        self.fill_identity(page, MARE)
        self.submit(page, 400)
        test_browser.expect(page.locator("#identity-dialog")).to_be_visible(timeout=5000)
        test_browser.expect(page.locator("#identity-feedback")).to_contain_text(re.compile(r"похож|друг|есть|дубл|совпад", re.I), timeout=5000)
        test_browser.expect(page.locator("#identity-company")).to_have_value(MARE[0], timeout=5000)
        page.locator("#identity-cancel").click()
        test_browser.expect(page.locator("#identity-dialog")).not_to_be_visible(timeout=5000)
        test_browser.expect(page.locator("#editor-company")).to_have_text(KITE[0], timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state"), (200, before))
        self.assertEqual(self.app.data_path.stat().st_mtime_ns, old_mtime)
        self.assertEqual(self.app.data_path.read_bytes(), old_file)

    def test_stale_identity_requires_reading_competing_values_before_retry(self):
        page, before, original_id = self.baseline(width=1440)
        self.open_editor(page, KITE[0])
        page.locator("#identity-open").click()
        self.fill_identity(page, CORRECTION)
        revised_elsewhere = "Бюро Синий змей — правка в другом окне"
        code, current = self.app.json_call("PATCH", IDENTITY_PATH, {
            "revision": before["revision"], "id": original_id, "company": revised_elsewhere,
            "city": KITE[1], "website": KITE[2],
        })
        self.assertEqual(code, 200, current)
        self.submit(page, 409)
        test_browser.expect(page.locator("#identity-company")).to_have_value(CORRECTION[0], timeout=5000)
        test_browser.expect(page.locator("#identity-conflict")).to_contain_text(revised_elsewhere, timeout=5000)
        test_browser.expect(page.locator("#identity-save")).to_be_disabled(timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state"), (200, current))
        page.locator("#identity-review").click()
        self.submit(page, 200)
        actual = next(row for row in self.app.json_call("GET", "/api/state")[1]["items"] if row["id"] == original_id)
        self.assertEqual(actual["company"], CORRECTION[0])
        self.assertEqual((actual["status"], actual["note"]), ("review", SERVER_NOTE))


if __name__ == "__main__":
    unittest.main()
