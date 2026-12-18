"""Optional Chromium walkthrough for two distinct saved screening rules."""
import argparse
import json
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from operator_batch_check import checkpoint, load_history
from operator_smoke import FIXTURES, import_csv, local_server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Path to installed Chromium; omit for Playwright's binary")
    args = parser.parse_args()
    from playwright.sync_api import expect, sync_playwright

    cases = json.loads((FIXTURES / "screening-profiles.json").read_text(encoding="utf-8"))
    moscow, petersburg = cases
    with tempfile.TemporaryDirectory(prefix="lead-review-profiles-ui-") as directory,          local_server(Path(directory) / "workspace.json") as port, sync_playwright() as playwright:
        url = f"http://127.0.0.1:{port}"
        import_csv(port, "leads-screening.csv", checkpoint(port)["revision"])
        baseline = checkpoint(port)["items"]
        history_before = load_history(port)["entries"]
        browser = playwright.chromium.launch(
            executable_path=args.chromium, headless=True,
            args=["--disable-background-networking", "--no-proxy-server",
                  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"],
        )
        context = browser.new_context(viewport={"width": 360, "height": 800}, service_workers="block")
        origin = urlsplit(url).netloc
        errors, off_origin, used_screen = [], [], []

        def intercept(route):
            request_url = urlsplit(route.request.url)
            if request_url.netloc != origin:
                off_origin.append(route.request.url)
                route.abort()
                return
            if request_url.path == "/api/screening/preview":
                used_screen.append(request_url.path)
            route.continue_()
        context.route("**/*", intercept)
        page = context.new_page()
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        expect(page.locator("#table-body tr")).to_have_count(8)
        page.locator("#screen-panel summary").first.click()
        profiles = page.locator("#profiles-panel")
        if profiles.evaluate("(e) => e.tagName === 'DETAILS' && !e.open"):
            profiles.locator("summary").click()
        selector = page.locator("#profiles-select")
        title = page.locator("#profiles-name")
        city = page.locator("#screen-city")
        status = page.locator("#screen-status")
        web = page.locator("#screen-website")
        query = page.locator("#screen-search")
        rows = page.locator("#screen-list .screen-entry")

        def option(name):
            # A select's options are usually hidden, so query attachment, not visibility.
            return selector.locator("option").filter(has_text=name)

        def create(case):
            rules = case["rules"]
            city.fill(rules["city"])
            status.select_option(rules["status"])
            web.select_option(rules["website"])
            query.fill(rules["query"])
            title.fill(case["name"])
            page.locator("#profiles-create").click()
            expect(option(case["name"])).to_have_count(1)
            key = option(case["name"]).get_attribute("value")
            assert key
            return key

        moscow_id = create(moscow)
        petersburg_id = create(petersburg)
        assert not used_screen
        selector.select_option(moscow_id)
        title.fill(moscow["rename"])
        page.locator("#profiles-rename").click()
        expect(option(moscow["rename"])).to_have_count(1)
        expect(option(moscow["name"])).to_have_count(0)
        assert option(moscow["rename"]).get_attribute("value") == moscow_id

        def load_then_preview(case, id_):
            selector.select_option(id_)
            count_before = len(used_screen)
            page.locator("#profiles-load").click()
            expect(city).to_have_value(case["rules"]["city"])
            expect(status).to_have_value(case["rules"]["status"])
            expect(web).to_have_value(case["rules"]["website"])
            expect(query).to_have_value(case["rules"]["query"])
            expect(page.locator("#screen-result")).to_be_hidden()
            assert len(used_screen) == count_before, "Загрузка правил неожиданно запустила отбор"
            page.locator("#screen-submit").click()
            expect(rows).to_have_count(len(case["expectedCompanies"]))
            for name in case["expectedCompanies"]:
                expect(rows.filter(has_text=name)).to_have_count(1)

        load_then_preview(moscow, moscow_id)
        load_then_preview(petersburg, petersburg_id)
        pending = page.locator("#profiles-delete-dialog")
        page.locator("#profiles-delete").click()
        expect(pending).to_be_visible()
        expect(page.locator("#profiles-delete-name")).to_contain_text(petersburg["name"])
        page.locator("#profiles-cancel").click()
        expect(pending).to_be_hidden()
        expect(option(petersburg["name"])).to_have_count(1)
        page.locator("#profiles-delete").click()
        page.locator("#profiles-confirm").click()
        expect(pending).to_be_hidden()
        expect(option(petersburg["name"])).to_have_count(0)
        expect(option(moscow["rename"])).to_have_count(1)
        assert checkpoint(port)["items"] == baseline and load_history(port)["entries"] == history_before
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()
        assert not errors, errors
        assert not off_origin, off_origin
    print("PASS Chromium 360 px: two named presets, stable rename, explicit recall/preview, cancel, delete, no lead changes")


if __name__ == "__main__":
    main()
