"""Normal operator recovery in Chromium after bad input or local interruption."""
import os
import shutil
import tempfile
import unittest

from support import FIXTURE, KITE, ManagedServer

try:
    from playwright.sync_api import expect, sync_playwright
except ImportError:
    expect = sync_playwright = None


class OperatorRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not sync_playwright:
            if os.getenv("LRS_REQUIRE_BROWSER") == "1":
                raise RuntimeError("Chromium operator recovery requires Playwright")
            raise unittest.SkipTest("Playwright unavailable; local CLI tests do not require it")
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        binary = os.getenv("LRS_CHROMIUM") or shutil.which("chromium") or shutil.which("google-chrome")
        try:
            cls.browser = cls.playwright.chromium.launch(
                executable_path=binary, headless=True,
                args=["--disable-background-networking", "--no-proxy-server",
                      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"],
            )
        except Exception as exc:
            if os.getenv("LRS_REQUIRE_BROWSER") == "1" or os.getenv("LRS_CHROMIUM"):
                raise
            raise unittest.SkipTest("Chromium unavailable") from exc
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="lead-review-recovery-")
        self.addCleanup(workspace.cleanup)
        self.app = ManagedServer(workspace.name).start()
        self.addCleanup(self.app.stop)
        context = self.browser.new_context(viewport={"width": 960, "height": 760}, service_workers="block")
        self.addCleanup(context.close)
        self.off_origin = []

        def only_loopback(route):
            if route.request.url.startswith(self.app.url + "/"):
                route.continue_()
            else:
                self.off_origin.append(route.request.url)
                route.abort("blockedbyclient")

        context.route("**/*", only_loopback)
        self.addCleanup(self.assertEqual, self.off_origin, [])
        self.page = context.new_page()
        self.page.set_default_timeout(5000)
        self.page.goto(self.app.url + "/", wait_until="domcontentloaded")
        expect(self.page.locator("#status-bar")).to_contain_text("Локальная база открыта")
        self.field("#import-csv").fill(FIXTURE)
        self.response_to("#preview-submit", "/api/preview", 200)
        self.response_to("#import-submit", "/api/import", 200)
        expect(self.field("#count-label")).to_have_text("3 из 3")

    def field(self, selector):
        return self.page.locator(selector)

    def response_to(self, selector, endpoint, expected_status):
        with self.page.expect_response(lambda response: response.url == self.app.url + endpoint) as observed:
            self.field(selector).click()
        self.assertEqual(observed.value.status, expected_status, observed.value.text())
        return observed.value

    def test_partial_bad_csv_can_be_fixed_without_losing_existing_cards(self):
        before = self.app.data_path.read_bytes()
        malformed = "company,city,website\nБерег,Тверь,\n,Рязань,\n"
        self.field("#import-csv").fill(malformed)
        self.response_to("#preview-submit", "/api/preview", 400)
        expect(self.field("#import-feedback")).to_contain_text("Строка 3")
        expect(self.field("#import-feedback")).to_contain_text("не могут быть пустыми")
        expect(self.field("#import-submit")).to_be_disabled()
        expect(self.field("#import-csv")).to_have_value(malformed)
        expect(self.field("#count-label")).to_have_text("3 из 3")
        self.assertEqual(self.app.data_path.read_bytes(), before)

        fixed = malformed.replace("\n,Рязань,", "\nРязанский эскиз,Рязань,")
        self.field("#import-csv").fill(fixed)
        self.response_to("#preview-submit", "/api/preview", 200)
        expect(self.field("#import-preview")).to_contain_text("Будет добавлено: 2")
        expect(self.field("#count-label")).to_have_text("3 из 3")
        self.response_to("#import-submit", "/api/import", 200)
        expect(self.field("#count-label")).to_have_text("5 из 5")
        expect(self.field("#import-feedback")).to_contain_text("Добавлено: 2")
        self.assertNotEqual(self.app.data_path.read_bytes(), before)

    def test_failed_save_keeps_draft_until_same_port_restart(self):
        self.page.locator("#table-body tr").filter(has_text=KITE[0]).locator(".row-open").click()
        self.field("#editor-status").select_option("review")
        note = "Добавить пример заказа после перезапуска"
        self.field("#editor-note").fill(note)
        before = self.app.data_path.read_bytes()
        old_port = self.app.port

        self.app.stop()
        self.field("#editor-save").click()
        expect(self.field("#editor-feedback")).to_contain_text("Нет связи с локальным сервером")
        expect(self.field("#editor-note")).to_have_value(note)
        expect(self.field("#editor-save")).to_be_enabled()
        self.assertEqual(self.app.data_path.read_bytes(), before)

        self.app.start(port=old_port)
        self.response_to("#editor-save", "/api/item", 200)
        expect(self.field("#editor-feedback")).to_have_text("Карточка сохранена.")
        self.app.stop()
        self.app.start(port=old_port)
        self.page.reload(wait_until="domcontentloaded")
        self.page.locator("#table-body tr").filter(has_text=KITE[0]).locator(".row-open").click()
        expect(self.field("#editor-note")).to_have_value(note)
        expect(self.field("#editor-status")).to_have_value("review")


if __name__ == "__main__":
    unittest.main()
