"""User-level rule preview in Chromium: read-only, scoped, and race-aware."""

import re
import unittest
from urllib.parse import urlsplit

import test_browser
from test_screening_http import ELKA, MARE, NORTH, screening_csv

try:
    from playwright.sync_api import Error as PlaywrightError
except ImportError:
    PlaywrightError = None


SCREENING = "/api/screening/preview"


class ScreeningBrowserAcceptance(test_browser.BrowserHarness):
    def baseline(self, width=360):
        _, blank = self.app.json_call("GET", "/api/state")
        code, result = self.app.json_call("POST", "/api/import", {"revision": blank["revision"], "csv": screening_csv()})
        self.assertEqual(code, 200, result)
        page = self.page(width=width, height=800)
        page.locator("#screen-summary").click()
        test_browser.expect(page.locator("#screen-form")).to_be_visible(timeout=5000)
        return page, self.app.json_call("GET", "/api/state")[1]

    def preview(self, page, code=200):
        with page.expect_response(lambda response: urlsplit(response.url).path == SCREENING) as result:
            page.locator("#screen-submit").click()
        self.assertEqual(result.value.status, code)
        return result.value.json()

    def test_mobile_rules_preserve_main_filter_workspace_file_and_history(self):
        page, before = self.baseline()
        original_file = self.app.data_path.read_bytes()
        original_time = self.app.data_path.stat().st_mtime_ns
        history = self.app.json_call("GET", "/api/history")
        writes = []
        page.on("request", lambda request: writes.append(request.url)
                if request.method == "PATCH" or urlsplit(request.url).path == "/api/import" else None)
        page.locator("#filter-search").fill("maré")
        test_browser.expect(page.locator("#table-body .row-open")).to_have_count(1, timeout=5000)
        test_browser.expect(page.locator("#table-body")).to_contain_text(MARE, timeout=5000)
        page.locator("#screen-city").fill("  санкт-петербург  ")
        page.locator("#screen-status").select_option("new")
        page.locator("#screen-website").select_option("absent")
        page.locator("#screen-search").fill("ЁлКА")
        self.assertEqual(self.preview(page)["preview"]["total"], 1)
        entries = page.locator("#screen-list .screen-entry")
        test_browser.expect(entries).to_have_count(1, timeout=5000)
        test_browser.expect(entries.first).to_contain_text(ELKA, timeout=5000)
        test_browser.expect(page.locator("#table-body")).to_contain_text(MARE, timeout=5000)
        self.assert_viewport(page, 360)
        self.screenshot(page, "mobile-360-screening.png")
        page.locator("#screen-search").fill("Компания, которой нет")
        self.assertEqual(self.preview(page)["preview"]["total"], 0)
        test_browser.expect(entries).to_have_count(0, timeout=5000)
        test_browser.expect(page.locator("#screen-empty")).to_be_visible(timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1], before)
        self.assertEqual(self.app.json_call("GET", "/api/history"), history)
        self.assertEqual(self.app.data_path.read_bytes(), original_file)
        self.assertEqual(self.app.data_path.stat().st_mtime_ns, original_time)
        self.assertEqual(writes, [])

    def test_rule_changes_discard_delayed_real_response_and_keep_latest_result(self):
        page, before = self.baseline(width=1440)
        withheld = []
        failed = []
        page.on("requestfailed", lambda request: failed.append(request.failure)
                if urlsplit(request.url).path == SCREENING else None)

        def hold_once(route):
            # Fetch the actual same-origin response; pause its delivery so the human can change the rule.
            self.assertEqual(route.request.url, self.app.url + SCREENING)
            genuine = route.fetch(max_redirects=0)
            self.assertEqual(genuine.status, 200)
            self.assertIn(ELKA, {row["company"] for row in genuine.json()["preview"]["rows"]})
            withheld.append((route, genuine))

        page.route("**" + SCREENING, hold_once, times=1)
        field = page.locator("#screen-search")
        field.fill("Ёлка")
        page.locator("#screen-submit").click()
        test_browser.expect(page.locator("#screen-feedback")).to_have_attribute("data-state", "busy", timeout=5000)
        field.fill("CAFÉ")
        self.assertEqual(self.preview(page)["preview"]["total"], 1)
        entries = page.locator("#screen-list .screen-entry")
        test_browser.expect(entries).to_have_count(1, timeout=5000)
        test_browser.expect(entries.first).to_contain_text(MARE, timeout=5000)
        self.assertEqual(len(withheld), 1)
        route, original = withheld[0]
        try:
            route.fulfill(response=original)
        except PlaywrightError as error:
            # Chromium can already have discarded the cancelled route. Require its normal abort signal, not any error.
            if not any(reason and "ABORTED" in reason.upper() for reason in failed):
                raise error
        test_browser.expect(entries).to_have_count(1, timeout=5000)
        test_browser.expect(entries.first).to_contain_text(MARE, timeout=5000)
        test_browser.expect(page.locator("#screen-list")).not_to_contain_text(ELKA, timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1], before)

    def test_stale_workspace_requires_repreview_and_keeps_rules(self):
        page, before = self.baseline(width=1440)
        page.locator("#screen-city").fill(NORTH)
        first = next(item for item in before["items"] if item["company"] == ELKA)
        code, updated = self.app.json_call("PATCH", "/api/item", {
            "revision": before["revision"], "id": first["id"], "status": "review", "note": "Другой оператор уточнил статус",
        })
        self.assertEqual(code, 200, updated)
        self.preview(page, code=409)
        test_browser.expect(page.locator("#screen-feedback")).to_contain_text(re.compile(r"обнов|снова|повтор", re.I), timeout=5000)
        test_browser.expect(page.locator("#screen-city")).to_have_value(NORTH, timeout=5000)
        self.assertEqual(self.preview(page)["preview"]["total"], 2)
        test_browser.expect(page.locator("#screen-list .screen-entry")).to_have_count(2, timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1], updated)


if __name__ == "__main__":
    unittest.main()
