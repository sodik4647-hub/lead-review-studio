"""Chromium E2E against the actual local CLI server, not a DOM mock."""

import os
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.parse import urlsplit

from support import FIXTURE, KITE, MARE, NAMI, ManagedServer, csv_text

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None


EXPLICIT_CHROMIUM = os.getenv("LRS_CHROMIUM")
CHROMIUM = EXPLICIT_CHROMIUM or next(
    (path for command in ("chromium", "chromium-browser", "google-chrome", "chrome") if (path := shutil.which(command))),
    None,
)


class BrowserHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            if os.getenv("LRS_REQUIRE_BROWSER") == "1":
                raise RuntimeError("Chromium E2E requires Playwright in the Python environment")
            raise unittest.SkipTest("Playwright not available; API suite remains runnable with the stdlib")
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        candidates = [CHROMIUM] if EXPLICIT_CHROMIUM else list(dict.fromkeys((CHROMIUM, None)))
        last_error = None
        for binary in candidates:
            try:
                cls.browser = cls.playwright.chromium.launch(
                    executable_path=binary,
                    headless=True,
                    args=["--disable-background-networking", "--no-proxy-server",
                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"],
                )
                cls.addClassCleanup(cls.browser.close)
                return
            except Exception as error:
                last_error = error
        if os.getenv("LRS_REQUIRE_BROWSER") == "1" or EXPLICIT_CHROMIUM:
            raise RuntimeError("Chromium E2E could not start a browser") from last_error
        raise unittest.SkipTest("No working Chromium executable found; set LRS_CHROMIUM or use Playwright Chromium") from last_error

    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="lead-review-browser-")
        self.addCleanup(workspace.cleanup)
        self.app = ManagedServer(workspace.name).start()
        self.addCleanup(self.app.stop)
        self.off_origin, self.page_errors = [], []
        self.addCleanup(self.assertEqual, self.page_errors, [], "JavaScript raised an unhandled error")
        self.addCleanup(self.assertEqual, self.off_origin, [], "An ordinary UI flow attempted an off-origin request")

    def page(self, width=1440, height=920):
        mobile = width <= 430
        context = self.browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1,
                                           is_mobile=mobile, has_touch=mobile, locale="ru-RU", service_workers="block")
        origin = urlsplit(self.app.url)

        def only_loopback(route):
            url = urlsplit(route.request.url)
            if (url.scheme, url.netloc) != (origin.scheme, origin.netloc):
                self.off_origin.append(route.request.url)
                route.abort("blockedbyclient")
            else:
                route.continue_()

        context.route("**/*", only_loopback)
        self.addCleanup(context.close)
        page = context.new_page()
        page.set_default_timeout(5000)
        page.on("pageerror", lambda error: self.page_errors.append(str(error)))
        with page.expect_response(lambda response: response.url == self.app.url + "/api/state") as state:
            page.goto(self.app.url, wait_until="domcontentloaded")
        self.assertEqual(state.value.status, 200)
        expect(page.locator("#import-csv")).to_be_visible(timeout=5000)
        return page

    def import_ui(self, page):
        page.locator("#import-csv").fill(FIXTURE)
        commit = page.locator("#import-submit")
        expect(commit).to_be_disabled(timeout=5000)
        with page.expect_response(lambda response: response.url == self.app.url + "/api/preview") as preview:
            page.locator("#preview-submit").click()
        self.assertEqual(preview.value.status, 200)
        expect(page.locator("#import-preview")).to_be_visible(timeout=5000)
        expect(page.locator("#table-body .row-open")).to_have_count(0, timeout=5000)
        with page.expect_response(lambda response: response.url == self.app.url + "/api/import") as imported:
            commit.click()
        self.assertEqual(imported.value.status, 200)
        self.assertEqual(imported.value.json()["report"], {"added": 3, "duplicates": 1})
        for company in (KITE[0], NAMI[0], MARE[0]):
            expect(page.locator("#table-body tr").filter(has_text=company)).to_have_count(1, timeout=5000)

    def open_editor(self, page, company):
        page.locator("#table-body tr").filter(has_text=company).locator(".row-open").click()
        expect(page.locator("#editor-form")).to_be_visible(timeout=5000)

    def save_editor(self, page, note, status, expected_status=200):
        page.locator("#editor-status").select_option(status)
        page.locator("#editor-note").fill(note)
        with page.expect_response(lambda response: response.url == self.app.url + "/api/item" and response.request.method == "PATCH") as updated:
            page.locator("#editor-save").click()
        self.assertEqual(updated.value.status, expected_status)
        return updated.value.json()

    def assert_viewport(self, page, width):
        metrics = page.evaluate("""() => ({ innerWidth: window.innerWidth,
           clientWidth: document.documentElement.clientWidth,
           documentWidth: document.documentElement.scrollWidth, bodyWidth: document.body.scrollWidth })""")
        self.assertEqual(metrics["innerWidth"], width)
        self.assertLessEqual(max(metrics["documentWidth"], metrics["bodyWidth"]), metrics["clientWidth"] + 1, metrics)

    def screenshot(self, page, name, *, full_page=True):
        if target := os.getenv("LRS_SCREENSHOTS"):
            path = Path(target)
            path.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(path / name), full_page=full_page, animations="disabled")


class BrowserAcceptance(BrowserHarness):
    def test_mobile_360_import_edit_filter_and_reload(self):
        page = self.page(width=360, height=780)
        self.assert_viewport(page, 360)
        self.import_ui(page)
        self.assert_viewport(page, 360)
        self.open_editor(page, NAMI[0])
        self.assert_viewport(page, 360)
        note = "Проверить часы работы по меню\nСпросить про сезонное предложение"
        changed = self.save_editor(page, note, "ready")
        match = next(row for row in changed["items"] if row["company"] == NAMI[0])
        self.assertEqual((match["status"], match["note"]), ("ready", note))
        page.locator("#filter-status").select_option("ready")
        expect(page.locator("#table-body .row-open")).to_have_count(1, timeout=5000)
        expect(page.locator("#table-body tr").filter(has_text=NAMI[0])).to_have_count(1, timeout=5000)
        page.locator("#filter-search").fill("京都")
        expect(page.locator("#table-body .row-open")).to_have_count(1, timeout=5000)
        page.locator("#filter-search").fill("Несуществующая компания")
        expect(page.locator("#table-body .row-open")).to_have_count(0, timeout=5000)
        page.locator("#filter-search").fill("")
        with page.expect_response(lambda response: response.url == self.app.url + "/api/state") as reloaded:
            page.reload(wait_until="domcontentloaded")
        self.assertEqual(reloaded.value.status, 200)
        self.open_editor(page, NAMI[0])
        expect(page.locator("#editor-status")).to_have_value("ready", timeout=5000)
        expect(page.locator("#editor-note")).to_have_value(note, timeout=5000)
        self.assert_viewport(page, 360)
        self.screenshot(page, "mobile-360-workspace.png")

    def test_desktop_filter_and_csv_download(self):
        page = self.page()
        self.import_ui(page)
        page.locator("#filter-search").fill("maré")
        expect(page.locator("#table-body .row-open")).to_have_count(1, timeout=5000)
        expect(page.locator("#table-body tr").filter(has_text=MARE[0])).to_have_count(1, timeout=5000)
        page.locator("#filter-search").fill("")
        expect(page.locator("#table-body .row-open")).to_have_count(3, timeout=5000)
        self.assert_viewport(page, 1440)
        self.open_editor(page, KITE[0])
        self.save_editor(page, "Предложить демо меню", "review")
        page.locator("#filter-status").select_option("review")
        expect(page.locator("#table-body .row-open")).to_have_count(1, timeout=5000)
        with page.expect_download() as downloaded:
            page.locator("#export-csv").click()
        download = downloaded.value
        self.assertTrue(download.suggested_filename.endswith(".csv"))
        exported = download.path().read_text(encoding="utf-8-sig")
        self.assertIn("Предложить демо меню", exported)
        self.assertIn(NAMI[0], exported)
        page.locator("#filter-status").select_option("")
        self.screenshot(page, "desktop-1440-workspace.png")

    def test_bad_file_preview_refuses_and_good_file_paginates(self):
        page = self.page()
        picker = page.locator("#import-file")
        csv_box = page.locator("#import-csv")
        malformed = csv_text(("Рабочая запись", "Тула", ""), ("", "Пермь", ""))
        picker.set_input_files({"name": "review-invalid.csv", "mimeType": "text/csv", "buffer": malformed.encode()})
        expect(csv_box).to_have_value(malformed.replace("\r\n", "\n"), timeout=5000)
        with page.expect_response(lambda response: response.url == self.app.url + "/api/preview") as invalid:
            page.locator("#preview-submit").click()
        self.assertEqual(invalid.value.status, 400)
        expect(page.locator("#import-feedback")).to_have_attribute("data-state", "error", timeout=5000)
        expect(page.locator("#import-submit")).to_be_disabled(timeout=5000)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"], [])
        valid = csv_text(*((f"Учебная компания {index:02d}", "Условный город", "") for index in range(1, 52)))
        picker.set_input_files({"name": "review-valid.csv", "mimeType": "text/csv", "buffer": valid.encode()})
        expect(csv_box).to_have_value(valid.replace("\r\n", "\n"), timeout=5000)
        page.locator("#preview-submit").click()
        expect(page.locator("#import-submit")).to_be_enabled(timeout=5000)
        page.locator("#import-submit").click()
        rows = page.locator("#table-body .row-open")
        expect(rows).to_have_count(25, timeout=5000)
        expect(page.locator("#table-prev")).to_be_disabled(timeout=5000)
        page.locator("#table-next").click()
        expect(page.locator("#table-body tr").filter(has_text="Учебная компания 26")).to_have_count(1, timeout=5000)
        page.locator("#table-next").click()
        expect(rows).to_have_count(1, timeout=5000)
        expect(page.locator("#table-next")).to_be_disabled(timeout=5000)
        expect(page.locator("#table-body tr").filter(has_text="Учебная компания 51")).to_have_count(1, timeout=5000)
        page.locator("#filter-search").fill("Учебная компания 01")
        expect(rows).to_have_count(1, timeout=5000)
        expect(page.locator("#table-body tr").filter(has_text="Учебная компания 01")).to_have_count(1, timeout=5000)

    def test_two_browser_tabs_keep_the_latest_revision(self):
        first = self.page()
        self.import_ui(first)
        stale = self.page()
        self.open_editor(first, KITE[0])
        self.open_editor(stale, KITE[0])
        self.save_editor(first, "Принято в первой вкладке", "review")
        response = self.save_editor(stale, "Черновик во второй вкладке", "ready", expected_status=409)
        self.assertIsInstance(response["error"], str)
        _, authoritative = self.app.json_call("GET", "/api/state")
        work = next(item for item in authoritative["items"] if item["company"] == KITE[0])
        self.assertEqual((work["note"], work["status"]), ("Принято в первой вкладке", "review"))
        expect(stale.locator("#editor-note")).to_have_value("Черновик во второй вкладке", timeout=5000)
        expect(stale.locator("#editor-feedback")).to_contain_text("Принято в первой вкладке", timeout=5000)
        expect(stale.locator("#editor-save")).to_be_disabled(timeout=5000)
        stale.locator("#editor-review-conflict").click()
        with stale.expect_response(lambda response: response.url == self.app.url + "/api/item" and response.request.method == "PATCH") as accepted:
            stale.locator("#editor-save").click()
        self.assertEqual(accepted.value.status, 200)
        _, revised = self.app.json_call("GET", "/api/state")
        work = next(item for item in revised["items"] if item["company"] == KITE[0])
        self.assertEqual((work["note"], work["status"]), ("Черновик во второй вкладке", "ready"))

    def test_mobile_full_workspace_limits_rows_and_finds_last_card(self):
        capacity = 5000
        content = csv_text(*((f"Карточка примера {index:04d}", "Условный город", "") for index in range(1, capacity + 1)))
        _, blank = self.app.json_call("GET", "/api/state")
        code, batch = self.app.json_call("POST", "/api/import", {"revision": blank["revision"], "csv": content})
        self.assertEqual(code, 200, batch if code != 200 else "")
        self.assertEqual(batch["report"]["added"], capacity)
        page = self.page(width=360, height=780)
        expect(page.locator("#table-body .row-open")).to_have_count(25, timeout=5000)
        expect(page.locator("#count-label")).to_contain_text("5000", timeout=5000)
        page.locator("#filter-search").fill("Карточка примера 5000")
        expect(page.locator("#table-body .row-open")).to_have_count(1, timeout=5000)
        self.open_editor(page, "Карточка примера 5000")
        expect(page.locator("#editor-company")).to_have_text("Карточка примера 5000", timeout=5000)
        self.assert_viewport(page, 360)


if __name__ == "__main__":
    unittest.main()
