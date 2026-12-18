"""Optional Chromium walkthrough for filtered selection, batch and local history."""
import argparse
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from operator_batch_check import FRESH_NOTE, OLD_NOTE, SECOND, TARGET, checkpoint, load_history, review_action
from operator_smoke import FIXTURES, local_server, row_for


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Path to installed Chromium; omit for Playwright's binary")
    args = parser.parse_args()
    from playwright.sync_api import expect, sync_playwright

    with tempfile.TemporaryDirectory(prefix="lead-review-batch-browser-") as directory,          local_server(Path(directory) / "batch.json") as port, sync_playwright() as playwright:
        url = f"http://127.0.0.1:{port}"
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
        page.locator("#import-file").set_input_files(FIXTURES / "leads-batch.csv")
        page.locator("#preview-submit").click()
        expect(page.locator("#import-preview")).to_contain_text("Будет добавлено: 6")
        page.locator("#import-submit").click()
        tr = page.locator("#table-body tr")
        expect(tr).to_have_count(6)
        before = checkpoint(port)
        page.locator("#filter-search").fill("пекарня вологда")
        expect(tr).to_have_count(3)

        def choose(company):
            tr.filter(has_text=company).locator(".row-select").check()
        choose(TARGET)
        choose(SECOND)
        expect(page.locator("#table-body .row-select:checked")).to_have_count(2)
        page.locator("#filter-search").fill("пекарня вологда мята")
        expect(tr).to_have_count(1)
        expect(page.locator("#table-body .row-select:checked")).to_have_count(0)
        page.locator("#filter-search").fill("пекарня вологда")
        expect(tr).to_have_count(3)
        choose(TARGET)
        choose(SECOND)
        dialog = page.locator("#batch-dialog")
        page.locator("#batch-status").select_option("ready")
        page.locator("#batch-preview").click()
        expect(dialog).to_be_visible()
        expect(page.locator("#batch-apply")).to_be_enabled()
        page.locator("#batch-cancel").click()
        expect(dialog).to_be_hidden()
        assert checkpoint(port) == before and load_history(port)["total"] == 0
        # Cancellation may keep or clear selection according to current UX.
        choose(TARGET)
        choose(SECOND)
        page.locator("#batch-status").select_option("ready")
        page.locator("#batch-preview").click()
        expect(dialog).to_be_visible()
        expect(page.locator("#batch-apply")).to_be_enabled()
        side = row_for(before, "Галерея Солнце")
        latest = review_action(port, before["revision"], side, "Параллельное решение в другой карточке.")
        with page.expect_response(lambda r: r.url == url + "/api/batch" and r.request.method == "PATCH") as stale:
            page.locator("#batch-apply").click()
        assert stale.value.status == 409
        expect(page.locator("#batch-dialog-feedback")).to_contain_text("Группа не изменена")
        expect(page.locator("#batch-apply")).to_be_disabled()
        assert checkpoint(port) == latest
        page.locator("#batch-cancel").click()
        expect(dialog).to_be_hidden()
        choose(TARGET)
        choose(SECOND)
        page.locator("#batch-status").select_option("ready")
        page.locator("#batch-preview").click()
        expect(dialog).to_be_visible()
        expect(page.locator("#batch-apply")).to_be_enabled()
        with page.expect_response(lambda r: r.url == url + "/api/batch" and r.request.method == "PATCH") as applied:
            page.locator("#batch-apply").click()
        assert applied.value.status == 200 and applied.value.json()["batch"]["changed"] == 2
        expect(dialog).to_be_hidden()
        after = checkpoint(port)
        assert row_for(after, TARGET)["status"] == row_for(after, SECOND)["status"] == "ready"
        assert row_for(after, TARGET)["note"] == OLD_NOTE
        remaining = {row["company"]: row for row in latest["items"] if row["company"] not in (TARGET, SECOND)}
        assert all(row_for(after, name) == row for name, row in remaining.items())
        tr.filter(has_text=TARGET).locator(".row-open").click()
        page.locator("#editor-note").fill(FRESH_NOTE)
        with page.expect_response(lambda r: r.url == url + "/api/item" and r.request.method == "PATCH") as saved:
            page.locator("#editor-save").click()
        assert saved.value.status == 200
        panel = page.locator("#history-panel")
        if not panel.evaluate("(node) => node.open"):
            panel.locator("summary").click()
        expect(page.locator("#history-list li")).to_have_count(3)
        journal = page.locator("#history-list").inner_text()
        assert OLD_NOTE not in journal and FRESH_NOTE not in journal and TARGET not in journal
        history_filter = page.locator("#history-filter")
        history_filter.select_option("batch_status")
        expect(page.locator("#history-list li")).to_have_count(1)
        expect(page.locator("#history-list li")).to_contain_text("2")
        history_filter.select_option("review")
        expect(page.locator("#history-list li")).to_have_count(2)
        history_filter.select_option("")
        expect(page.locator("#history-list li")).to_have_count(3)
        browser.close()
        assert not errors, errors
        assert not off_origin, off_origin
    print("PASS Chromium 360 px: page selection, filter reset, cancel, stale 409, apply exactly 2, review, minimal history")


if __name__ == "__main__":
    main()
