"""Optional Chromium walkthrough for correcting identity without losing a review draft."""
import argparse
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from operator_batch_check import checkpoint, load_history, review_action
from operator_identity_check import COLLISION, CORRECTED, ORIGINAL, ROUTE, item_by_site
from operator_smoke import import_csv, local_server, row_for


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Path to installed Chromium; omit for Playwright's binary")
    args = parser.parse_args()
    from playwright.sync_api import expect, sync_playwright

    with tempfile.TemporaryDirectory(prefix="lead-review-identity-browser-") as directory,          local_server(Path(directory) / "workspace.json") as port, sync_playwright() as playwright:
        url = f"http://127.0.0.1:{port}"
        import_csv(port, "leads-correction-before.csv", checkpoint(port)["revision"])
        before = checkpoint(port)
        target = row_for(before, ORIGINAL["company"])
        browser = playwright.chromium.launch(
            executable_path=args.chromium, headless=True,
            args=["--disable-background-networking", "--no-proxy-server",
                  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"],
        )
        context = browser.new_context(viewport={"width": 360, "height": 800}, service_workers="block")
        origin = urlsplit(url).netloc
        errors, off_origin = [], []

        def intercept(route):
            if urlsplit(route.request.url).netloc != origin:
                off_origin.append(route.request.url)
                route.abort()
                return
            route.continue_()
        context.route("**/*", intercept)
        page = context.new_page()
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.locator("#table-body tr").filter(has_text=ORIGINAL["company"]).locator(".row-open").click()
        pending_note = "Незавершённый операторский разбор, не сохранять вместе с реквизитами."
        page.locator("#editor-note").fill(pending_note)
        page.locator("#editor-status").select_option("ready")
        page.locator("#identity-open").click()
        dialog = page.locator("#identity-dialog")
        expect(dialog).to_be_visible()
        for key in ("company", "city", "website"):
            page.locator("#identity-" + key).fill(COLLISION[key])
        save = page.locator("#identity-save")

        def submit(code):
            expect(save).to_be_enabled()
            with page.expect_response(lambda r: r.url == url + ROUTE) as response:
                save.click()
            assert response.value.status == code, response.value.status

        submit(400)
        expect(dialog).to_be_visible()
        expect(page.locator("#identity-feedback")).not_to_have_text("")
        expect(page.locator("#identity-website")).to_have_value(COLLISION["website"])
        assert checkpoint(port) == before
        page.locator("#identity-website").fill(CORRECTED["website"])
        unrelated = row_for(before, "Склад Ритм")
        latest = review_action(port, before["revision"], unrelated, "Отдельная правка на складе.")
        submit(409)
        expect(page.locator("#identity-conflict")).to_be_visible()
        expect(page.locator("#identity-feedback")).to_contain_text("База обновилась")
        expect(save).to_be_disabled()
        expect(page.locator("#identity-company")).to_have_value(CORRECTED["company"])
        expect(page.locator("#identity-city")).to_have_value(CORRECTED["city"])
        expect(page.locator("#identity-website")).to_have_value(CORRECTED["website"])
        assert checkpoint(port) == latest
        page.locator("#identity-review").click()
        submit(200)
        expect(dialog).to_be_hidden()
        expect(page.locator("#identity-outcome")).to_contain_text("Статус и заметка не изменены")
        expect(page.locator("#editor-status")).to_have_value("ready")
        expect(page.locator("#editor-note")).to_have_value(pending_note)
        fixed = checkpoint(port)
        assert item_by_site(fixed, CORRECTED["website"]) == target | CORRECTED
        assert row_for(fixed, "Склад Ритм") == row_for(latest, "Склад Ритм")
        assert load_history(port, action="correction")["total"] == 1
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()
        assert not errors, errors
        assert not off_origin, off_origin
    print("PASS Chromium 360 px: duplicate 400, stale 409, explicit reconcile, correction only, separate draft preserved")


if __name__ == "__main__":
    main()
