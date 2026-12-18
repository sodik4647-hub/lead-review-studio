"""A saved rule preset never applies qualification or changes the contacts."""

import re
import unittest
from urllib.parse import urlsplit

import test_browser
from test_screening_http import ELKA, NORTH, screening_csv


PROFILE_PATH = "/api/screening/profiles"
PROFILE_NAME = "Север без сайта"
PROFILE_RENAMED = "Север — пустой сайт"


class ProfilesBrowserAcceptance(test_browser.BrowserHarness):
    def baseline(self, width=360):
        _, blank = self.app.json_call("GET", "/api/state")
        code, batch = self.app.json_call("POST", "/api/import", {"revision": blank["revision"], "csv": screening_csv()})
        self.assertEqual(code, 200, batch)
        page = self.page(width=width, height=800)
        self.open_profiles(page)
        return page, self.app.json_call("GET", "/api/state")[1]

    def open_profiles(self, page):
        if not page.locator("#screen-panel").evaluate("node => node.open"):
            page.locator("#screen-summary").click()
        profile_panel = page.locator("#profiles-panel")
        test_browser.expect(profile_panel).to_be_visible(timeout=5000)
        if profile_panel.evaluate("node => node.tagName === 'DETAILS' && !node.open"):
            profile_panel.locator("summary").first.click()
        test_browser.expect(page.locator("#profiles-select")).to_be_visible(timeout=5000)

    def profile_response(self, response):
        return urlsplit(response.url).path == PROFILE_PATH and response.request.method != "GET"

    def create_profile(self, page, title=PROFILE_NAME, code_set=(200, 201)):
        page.locator("#screen-city").fill(NORTH)
        page.locator("#screen-status").select_option("new")
        page.locator("#screen-website").select_option("absent")
        page.locator("#screen-search").fill("Ёлка")
        page.locator("#profiles-name").fill(title)
        with page.expect_response(self.profile_response) as result:
            page.locator("#profiles-create").click()
        self.assertIn(result.value.status, code_set, result.value.json())
        return result.value.json()

    def test_mobile_profile_reload_load_rename_and_cancel_delete_without_changing_cards(self):
        page, initial = self.baseline()
        self.create_profile(page)
        options = page.locator("#profiles-select option")
        test_browser.expect(options.filter(has_text=PROFILE_NAME)).to_have_count(1, timeout=5000)
        test_browser.expect(page.locator("#screen-result")).not_to_be_visible(timeout=5000)
        with page.expect_response(lambda response: urlsplit(response.url).path == "/api/state"):
            page.reload(wait_until="domcontentloaded")
        self.open_profiles(page)
        test_browser.expect(options.filter(has_text=PROFILE_NAME)).to_have_count(1, timeout=5000)
        selector = page.locator("#profiles-select")
        profile_id = options.filter(has_text=PROFILE_NAME).get_attribute("value")
        selector.select_option(profile_id)
        page.locator("#screen-city").fill("Другой город")
        scope_requests = []
        page.on("request", lambda request: scope_requests.append(request.url)
                if urlsplit(request.url).path == "/api/screening/preview" else None)
        page.locator("#profiles-load").click()
        test_browser.expect(page.locator("#screen-city")).to_have_value(NORTH, timeout=5000)
        test_browser.expect(page.locator("#screen-status")).to_have_value("new", timeout=5000)
        test_browser.expect(page.locator("#screen-website")).to_have_value("absent", timeout=5000)
        test_browser.expect(page.locator("#screen-search")).to_have_value("Ёлка", timeout=5000)
        self.assertEqual(scope_requests, [], "Loading a preset should only fill the form")
        with page.expect_response(lambda response: urlsplit(response.url).path == "/api/screening/preview") as run:
            page.locator("#screen-submit").click()
        self.assertEqual(run.value.status, 200)
        test_browser.expect(page.locator("#screen-list .screen-entry").first).to_contain_text(ELKA, timeout=5000)
        page.locator("#profiles-name").fill(PROFILE_RENAMED)
        with page.expect_response(self.profile_response) as renamed:
            page.locator("#profiles-rename").click()
        self.assertEqual(renamed.value.status, 200)
        test_browser.expect(options.filter(has_text=PROFILE_RENAMED)).to_have_count(1, timeout=5000)
        self.assertEqual(options.filter(has_text=PROFILE_RENAMED).get_attribute("value"), profile_id)
        selector.select_option(profile_id)
        self.assert_viewport(page, 360)
        self.screenshot(page, "mobile-360-rule-profile.png")
        page.locator("#profiles-delete").click()
        test_browser.expect(page.locator("#profiles-delete-dialog")).to_be_visible(timeout=5000)
        test_browser.expect(page.locator("#profiles-delete-name")).to_contain_text(PROFILE_RENAMED, timeout=5000)
        page.locator("#profiles-cancel").click()
        test_browser.expect(page.locator("#profiles-delete-dialog")).not_to_be_visible(timeout=5000)
        test_browser.expect(options.filter(has_text=PROFILE_RENAMED)).to_have_count(1, timeout=5000)
        page.locator("#profiles-delete").click()
        with page.expect_response(self.profile_response) as removed:
            page.locator("#profiles-confirm").click()
        self.assertEqual(removed.value.status, 200)
        test_browser.expect(options.filter(has_text=PROFILE_RENAMED)).to_have_count(0, timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"], initial["items"])
        self.assert_viewport(page, 360)

    def test_conflict_requires_refresh_and_preserves_input_for_retry(self):
        page, _initial = self.baseline(width=1440)
        self.create_profile(page)
        selector = page.locator("#profiles-select")
        options = selector.locator("option").filter(has_text=PROFILE_NAME)
        test_browser.expect(options).to_have_count(1, timeout=5000)
        profile_id = options.get_attribute("value")
        selector.select_option(profile_id)
        _, live = self.app.json_call("GET", "/api/state")
        original = live["items"][0]
        code, amended = self.app.json_call("PATCH", "/api/item", {
            "revision": live["revision"], "id": original["id"], "status": "ready", "note": "Новая заметка из другой вкладки",
        })
        self.assertEqual(code, 200, amended)
        name = page.locator("#profiles-name")
        name.fill(PROFILE_RENAMED)
        with page.expect_response(self.profile_response) as stale:
            page.locator("#profiles-rename").click()
        self.assertEqual(stale.value.status, 409)
        test_browser.expect(name).to_have_value(PROFILE_RENAMED, timeout=5000)
        test_browser.expect(page.locator("#profiles-feedback")).to_contain_text(re.compile(r"обнов|снова|повтор|устар", re.I), timeout=5000)
        test_browser.expect(options).to_have_count(1, timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state"), (200, amended))
        selector.select_option(profile_id)
        with page.expect_response(self.profile_response) as accepted:
            page.locator("#profiles-rename").click()
        self.assertEqual(accepted.value.status, 200)
        test_browser.expect(selector.locator("option").filter(has_text=PROFILE_RENAMED)).to_have_count(1, timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"], amended["items"])


if __name__ == "__main__":
    unittest.main()
