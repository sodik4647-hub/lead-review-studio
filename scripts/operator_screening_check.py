"""Reproduce the read-only screening workflow on synthetic local records."""
import argparse
from pathlib import Path
import tempfile

from operator_batch_check import checkpoint, load_history, review_action
from operator_smoke import FIXTURES, api, import_csv, local_server, require, row_for


ROUTE = "/api/screening/preview"
RULES = {"city": "мОскВа", "status": "new", "website": "absent", "query": "кофейня"}
PICKS = {"Кофейня Маяк", "Кофейня Лён"}


def preview(port, revision, rules, limit=None, *, expect=200):
    body = {"revision": revision, "rules": rules}
    if limit is not None:
        body["limit"] = limit
    return api(port, "POST", ROUTE, body, expect)


def api_walk(file):
    with local_server(file) as port:
        initial = checkpoint(port)
        data = import_csv(port, "leads-screening.csv", initial["revision"])
        require(data["report"] == {"added": 8, "duplicates": 0}, "Нужны восемь независимых примеров")
        state = checkpoint(port)
        revision = state["revision"]
        before = file.read_bytes()
        audit = load_history(port)
        result = preview(port, revision, RULES)["preview"]
        names = {row["company"] for row in result["rows"]}
        require(result["total"] == len(result["rows"]) == 2 and names == PICKS,
                "Неверны совместные условия города, статуса, сайта и поиска")
        for record in result["rows"]:
            require(record["website"] == "" and record["status"] == "new", "Строка не соответствует условиям")
            reasons = record["reasons"]
            require(len(reasons) == 4 and len(set(reasons)) == 4 and
                    all(isinstance(s, str) and s.strip() for s in reasons), "Не объяснены четыре критерия")
            require("note" not in record and "Слово кофейня" not in " ".join(reasons), "Отбор раскрывает заметки")
        limit = preview(port, revision, RULES, 1)["preview"]
        require(limit["total"] == 2 and limit["limit"] == 1 and len(limit["rows"]) == 1, "Лимит скрыл общее число")
        for overrides, expected in (({"website": "present"}, "Кофейня Клён"), ({"status": "review"}, "Кофейня Дом")):
            result = preview(port, revision, RULES | overrides)["preview"]
            require(result["total"] == 1 and result["rows"][0]["company"] == expected, "Подмена условия не сработала")
        everything = preview(port, revision, {})["preview"]
        require(everything["total"] == 8 and all(not row["reasons"] for row in everything["rows"]),
                "Без правил должны быть видны все восемь строк без ложных объяснений")
        for invalid in (
            {"website": "maybe"}, {"status": "later"}, {"unexpected": True},
            {"query": "q" * 121}, {"city": "a" * 161},
        ):
            preview(port, revision, invalid, expect=400)
        preview(port, revision, RULES, 0, expect=400)
        preview(port, revision, RULES, 51, expect=400)
        require(checkpoint(port) == state and load_history(port) == audit and file.read_bytes() == before,
                "Чтение правил или ошибочный ввод изменили хранилище")
        other = row_for(state, "Мастерская \"Фильтр\"")
        latest = review_action(port, revision, other, "Параллельная отдельная заметка.")
        raw_updated = file.read_bytes()
        audit_updated = load_history(port)
        preview(port, revision, RULES, expect=409)
        require(checkpoint(port) == latest and load_history(port) == audit_updated and file.read_bytes() == raw_updated,
                "Устаревший просмотр вмешался в сохранённую правку")
    print("PASS API: AND rules, four reasons, page limit, no notes, invalid 400, stale 409, byte-identical no-write")


def browser_walk(file, chromium):
    from urllib.parse import urlsplit
    from playwright.sync_api import expect, sync_playwright

    with local_server(file) as port, sync_playwright() as playwright:
        url = f"http://127.0.0.1:{port}"
        initial = checkpoint(port)
        imported = import_csv(port, "leads-screening.csv", initial["revision"])
        baseline = checkpoint(port)
        raw_before = file.read_bytes()
        no_history = load_history(port)
        browser = playwright.chromium.launch(
            executable_path=chromium, headless=True,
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
        expect(page.locator("#table-body tr")).to_have_count(8)
        page.locator("#filter-search").fill("Мастерская")
        expect(page.locator("#table-body tr")).to_have_count(1)
        panel = page.locator("#screen-panel")
        panel.locator("summary").click()
        city = page.locator("#screen-city")
        status = page.locator("#screen-status")
        web = page.locator("#screen-website")
        search = page.locator("#screen-search")
        city.fill(RULES["city"])
        status.select_option(RULES["status"])
        web.select_option(RULES["website"])
        search.fill(RULES["query"])
        rows = page.locator("#screen-list .screen-entry")
        submit = page.locator("#screen-submit")
        submit.click()
        expect(rows).to_have_count(2)
        for company in PICKS:
            match = rows.filter(has_text=company)
            expect(match).to_have_count(1)
            reasons = match.locator(".screen-entry-reasons")
            for rule in ("Совпадает город", "Совпадает статус", "Поле сайта пустое", "Фраза найдена в названии"):
                expect(reasons).to_contain_text(rule)
        all_text = page.locator("#screen-list").inner_text()
        assert "Кофейня Дом" not in all_text and "Пекарня Лес" not in all_text and "Слово кофейня" not in all_text
        expect(page.locator("#table-body tr")).to_have_count(1)
        assert checkpoint(port) == baseline and load_history(port) == no_history and file.read_bytes() == raw_before
        search.fill("я" * 121)
        submit.click()
        expect(page.locator("#screen-feedback")).to_contain_text("до 120 символов")
        expect(page.locator("#screen-result")).to_be_hidden()
        assert checkpoint(port) == baseline and load_history(port) == no_history and file.read_bytes() == raw_before
        search.fill(RULES["query"])
        web.select_option("present")
        expect(page.locator("#screen-result")).to_be_hidden()
        other = row_for(imported, 'Мастерская "Фильтр"')
        revised = review_action(port, imported["revision"], other, "Уточнить предмет отдельно.")
        with page.expect_response(lambda r: r.url == url + ROUTE) as processed:
            submit.click()
        assert processed.value.status == 409
        expect(page.locator("#screen-result")).to_be_hidden()
        expect(city).to_have_value(RULES["city"])
        expect(status).to_have_value(RULES["status"])
        expect(web).to_have_value("present")
        expect(search).to_have_value(RULES["query"])
        submit.click()
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text("Кофейня Клён")
        page.locator("#screen-clear").click()
        expect(page.locator("#screen-result")).to_be_hidden()
        expect(city).to_have_value("")
        expect(status).to_have_value("")
        expect(search).to_have_value("")
        assert web.input_value() in ("", "any")
        assert checkpoint(port) == revised
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()
        assert not errors, errors
        assert not off_origin, off_origin
    print("PASS Chromium 360 px: independent screening, reset, invalidated preview, stale 409, exact results, no external traffic")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="Also test the Chromium UI (Playwright required)")
    parser.add_argument("--chromium", help="Path to installed Chromium; omit for Playwright's binary")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lead-review-screening-") as work:
        folder = Path(work)
        api_walk(folder / "workspace-api.json")
        if args.browser:
            browser_walk(folder / "workspace-browser.json", args.chromium)


if __name__ == "__main__":
    main()
