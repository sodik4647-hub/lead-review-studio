"""Actual browser acceptance for explicit group edits and local history."""

import re
import unittest
from urllib.parse import urlsplit

import test_browser
from support import KITE, MARE, NAMI, csv_text


class BatchBrowserAcceptance(test_browser.BrowserHarness):
    def checkbox(self, page, name):
        return page.locator("#table-body tr").filter(has_text=name).locator('input[type="checkbox"]')

    def state(self):
        code, result = self.app.json_call("GET", "/api/state")
        self.assertEqual(code, 200, result)
        return result

    def batch_endpoint(self, response, action):
        return urlsplit(response.url).path == {"preview": "/api/batch/preview", "apply": "/api/batch", "history": "/api/history"}[action]

    def preview(self, page, status, selected, changed=None):
        page.locator("#batch-status").select_option(status)
        with page.expect_response(lambda response: self.batch_endpoint(response, "preview")) as fetched:
            page.locator("#batch-preview").click()
        self.assertEqual(fetched.value.status, 200)
        proposed = fetched.value.json()["preview"]
        self.assertEqual(proposed["selected"], selected)
        self.assertEqual(proposed["changed"], selected if changed is None else changed)
        test_browser.expect(page.locator("#batch-dialog")).to_be_visible(timeout=5000)
        return proposed

    def test_mobile_individual_checks_cancel_then_explicitly_apply_selected_only(self):
        page = self.page(width=360, height=780)
        self.import_ui(page)
        before = self.state()
        patches = []
        page.on("request", lambda req: patches.append(req) if urlsplit(req.url).path == "/api/batch" and req.method == "PATCH" else None)
        self.checkbox(page, KITE[0]).check()
        self.checkbox(page, NAMI[0]).check()
        test_browser.expect(self.checkbox(page, MARE[0])).not_to_be_checked(timeout=5000)
        test_browser.expect(page.locator("#batch-count")).to_contain_text(re.compile(r"\b2\b"), timeout=5000)
        self.preview(page, "ready", 2)
        self.assert_viewport(page, 360)
        self.assertEqual(self.state(), before)
        self.assertEqual(patches, [])
        page.locator("#batch-cancel").click()
        test_browser.expect(page.locator("#batch-dialog")).not_to_be_visible(timeout=5000)
        self.assertEqual(self.state(), before)
        self.assertEqual(patches, [])
        # Cancellation may keep checkmarks; selecting explicitly ensures nothing else is included.
        self.checkbox(page, KITE[0]).check()
        self.checkbox(page, NAMI[0]).check()
        self.preview(page, "ready", 2)
        with page.expect_response(lambda response: self.batch_endpoint(response, "apply")) as response:
            page.locator("#batch-apply").click()
        self.assertEqual(response.value.status, 200)
        self.assertEqual(len(patches), 1)
        changed = {item["company"]: item["status"] for item in self.state()["items"]}
        self.assertEqual(changed, {KITE[0]: "ready", NAMI[0]: "ready", MARE[0]: "new"})
        test_browser.expect(page.locator("#batch-dialog")).not_to_be_visible(timeout=5000)
        with page.expect_response(lambda response: self.batch_endpoint(response, "history")) as updated:
            page.locator("#history-panel summary").click()
        self.assertEqual(updated.value.status, 200)
        test_browser.expect(page.locator("#history-list li")).to_have_count(1, timeout=5000)
        for company in (KITE[0], NAMI[0], MARE[0]):
            test_browser.expect(page.locator("#history-list")).not_to_contain_text(company, timeout=5000)
        self.assert_viewport(page, 360)
        self.screenshot(page, "mobile-360-batch-history.png")

    def test_select_page_targets_only_filtered_visible_rows_and_clears_on_navigation(self):
        payload = csv_text(*((f"Карточка {index:02d}", "Город Север" if index != 1 else "Город Юг", "")
                             for index in range(1, 29)))
        blank = self.state()
        code, batch = self.app.json_call("POST", "/api/import", {"revision": blank["revision"], "csv": payload})
        self.assertEqual(code, 200, batch)
        page = self.page()
        test_browser.expect(page.locator('#table-body input[type="checkbox"]')).to_have_count(25, timeout=5000)
        page.locator("#select-page").check()
        test_browser.expect(page.locator("#batch-count")).to_contain_text(re.compile(r"\b25\b"), timeout=5000)
        page.locator("#table-next").click()
        test_browser.expect(page.locator("#batch-count")).to_contain_text(re.compile(r"\b0\b"), timeout=5000)
        self.checkbox(page, "Карточка 27").check()
        test_browser.expect(page.locator("#batch-count")).to_contain_text(re.compile(r"\b1\b"), timeout=5000)
        page.locator("#filter-search").fill("город север")
        test_browser.expect(page.locator("#batch-count")).to_contain_text(re.compile(r"\b0\b"), timeout=5000)
        test_browser.expect(page.locator('#table-body input[type="checkbox"]')).to_have_count(25, timeout=5000)
        test_browser.expect(self.checkbox(page, "Карточка 01")).to_have_count(0, timeout=5000)
        test_browser.expect(self.checkbox(page, "Карточка 26")).to_have_count(1, timeout=5000)
        page.locator("#select-page").check()
        self.preview(page, "review", 25)
        with page.expect_response(lambda response: self.batch_endpoint(response, "apply")) as saved:
            page.locator("#batch-apply").click()
        self.assertEqual(saved.value.status, 200)
        actual = {item["company"]: item["status"] for item in self.state()["items"]}
        self.assertEqual({name for name, status in actual.items() if status == "review"},
                         {f"Карточка {index:02d}" for index in range(2, 27)})
        self.assertEqual((actual["Карточка 01"], actual["Карточка 27"], actual["Карточка 28"]), ("new", "new", "new"))

    def test_stale_batch_applies_nothing_and_a_fresh_preview_is_required(self):
        page = self.page()
        self.import_ui(page)
        self.checkbox(page, NAMI[0]).check()
        self.checkbox(page, MARE[0]).check()
        self.preview(page, "ready", 2)
        before = self.state()
        kite = next(item for item in before["items"] if item["company"] == KITE[0])
        code, current = self.app.json_call("PATCH", "/api/item", {
            "revision": before["revision"], "id": kite["id"], "status": "review", "note": "Другая вкладка обновила карточку",
        })
        self.assertEqual(code, 200, current)
        with page.expect_response(lambda response: self.batch_endpoint(response, "apply")) as rejected:
            page.locator("#batch-apply").click()
        self.assertEqual(rejected.value.status, 409)
        self.assertEqual(self.state(), current)
        cancelled_or_message = page.locator("#batch-feedback, #batch-dialog-feedback")
        test_browser.expect(cancelled_or_message.filter(has_text=re.compile("обнов|измен|заново", re.I)).first).to_be_visible(timeout=5000)
        if page.locator("#batch-dialog").is_visible():
            test_browser.expect(page.locator("#batch-apply")).to_be_disabled(timeout=5000)
            page.locator("#batch-cancel").click()
        self.checkbox(page, NAMI[0]).check()
        self.checkbox(page, MARE[0]).check()
        self.preview(page, "ready", 2)
        with page.expect_response(lambda response: self.batch_endpoint(response, "apply")) as accepted:
            page.locator("#batch-apply").click()
        self.assertEqual(accepted.value.status, 200)
        latest = {item["company"]: item["status"] for item in self.state()["items"]}
        self.assertEqual(latest, {KITE[0]: "review", NAMI[0]: "ready", MARE[0]: "ready"})


if __name__ == "__main__":
    unittest.main()
