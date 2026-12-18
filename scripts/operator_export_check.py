"""Reproduce selected-only and complete CSV downloads on a synthetic workspace."""
import argparse
import csv
import http.client
import io
import json
from pathlib import Path
import tempfile
from urllib.parse import urlsplit

from operator_batch_check import checkpoint, load_history, review_action
from operator_recovery_check import sha
from operator_smoke import api, call, import_csv, local_server, require, row_for


ROUTE = "/api/export/selected"
FIRST = "Пекарня Лист, север"
SECOND = "Пекарня Мята"
EXPECTED = [FIRST, SECOND]
NOTE = "- Контрольная строка не становится формулой."


def rows(data):
    require(data.startswith(b"\xef\xbb\xbf"), "CSV не начинается с UTF-8 BOM")
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))


def selected(port, revision, ids):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        body = json.dumps({"revision": revision, "ids": ids}).encode("utf-8")
        client.request("POST", ROUTE, body=body, headers={"Content-Type": "application/json"})
        response = client.getresponse()
        data = response.read()
        require(response.status == 200 and response.getheader("Content-Type", "").startswith("text/csv"),
                "Не выдан выбранный CSV")
        require('filename="lead-review-selected.csv"' in response.getheader("Content-Disposition", ""),
                "У выбранного CSV неверное имя файла")
        return rows(data)
    finally:
        client.close()


def api_walk(file):
    with local_server(file) as port:
        imported = import_csv(port, "leads-batch.csv", checkpoint(port)["revision"])
        target = row_for(imported, FIRST)
        edited = review_action(port, imported["revision"], target, NOTE)
        other = row_for(edited, SECOND)
        revision = edited["revision"]
        before = sha(file)
        history = load_history(port)
        result = selected(port, revision, [other["id"], target["id"]])
        require([row["company"] for row in result] == EXPECTED, "Выбранный CSV вернул лишние или не те карточки")
        require(result[0]["note"] == "'" + NOTE, "CSV не нейтрализовал начальный минус")
        status, full, kind = call(port, "GET", "/api/export")
        require(status == 200 and kind.startswith("text/csv") and len(rows(full)) == 6,
                "Полный CSV изменился из-за экспорта выбранных")
        for bad in ([], [target["id"], target["id"]], [target["id"], "unknown-synthetic-id"]):
            api(port, "POST", ROUTE, {"revision": revision, "ids": bad}, expect=400)
        require(checkpoint(port) == edited and load_history(port) == history and sha(file) == before,
                "Выгрузка или ошибка изменили карточки, ревизию, историю или файл")
        moved = review_action(port, revision, other, "Поменялось в другой вкладке.")
        changed = sha(file)
        history = load_history(port)
        api(port, "POST", ROUTE, {"revision": revision, "ids": [target["id"], other["id"]]}, expect=409)
        require(checkpoint(port) == moved and load_history(port) == history and sha(file) == changed,
                "Старый запрос изменил более свежую базу")
    print("PASS API: selected in workspace order, full six untouched, BOM, formula text, empty/duplicate/missing 400, stale 409")


def browser_walk(file, chromium):
    from playwright.sync_api import expect, sync_playwright

    with local_server(file) as port, sync_playwright() as playwright:
        url = f"http://127.0.0.1:{port}"
        import_csv(port, "leads-batch.csv", checkpoint(port)["revision"])
        initial = checkpoint(port)
        browser = playwright.chromium.launch(
            executable_path=chromium, headless=True,
            args=["--disable-background-networking", "--no-proxy-server",
                  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"],
        )
        context = browser.new_context(viewport={"width": 360, "height": 800}, service_workers="block", accept_downloads=True)
        origin = urlsplit(url).netloc
        errors, off_origin, downloads, requests = [], [], [], []

        def intercept(route):
            request_url = urlsplit(route.request.url)
            if request_url.netloc != origin:
                off_origin.append(route.request.url)
                route.abort()
                return
            requests.append((route.request.method, request_url.path))
            route.continue_()
        context.route("**/*", intercept)
        page = context.new_page()
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("download", lambda download: downloads.append(download.suggested_filename))
        page.goto(url)
        body = page.locator("#table-body tr")
        expect(body).to_have_count(6)
        search = page.locator("#filter-search")
        search.fill("пекарня вологда")
        expect(body).to_have_count(3)

        def choose():
            # Deliberately select in opposite order to check output order.
            for company in (SECOND, FIRST):
                body.filter(has_text=company).locator(".row-select").check()
        choose()
        picked = page.locator("#export-selected-csv")
        expect(picked).to_be_enabled()
        with page.expect_download() as downloaded:
            picked.click()
        result = downloaded.value
        require(result.suggested_filename == "lead-review-selected.csv", "Кнопка «выбранные» загрузила другой файл")
        require([row["company"] for row in rows(result.path().read_bytes())] == EXPECTED,
                "В UI выбраны две из трёх, но CSV содержит другие компании")
        with page.expect_download() as full:
            page.locator("#export-csv").click()
        require(len(rows(full.value.path().read_bytes())) == 6, "Полная выгрузка не содержит шесть записей")
        require(checkpoint(port) == initial, "Выгрузка изменила карточки")

        search.fill("пекарня вологда мята")
        expect(body).to_have_count(1)
        expect(page.locator("#table-body .row-select:checked")).to_have_count(0)
        require(not picked.is_visible() or not picked.is_enabled(), "Экспорт видит пустое выделение как разрешённое")
        search.fill("пекарня вологда")
        expect(body).to_have_count(3)
        choose()
        side = row_for(initial, "Галерея Солнце")
        latest = review_action(port, initial["revision"], side, "Сторонняя уточнённая заметка.")
        baseline_downloads = list(downloads)
        previous_requests = len(requests)
        with page.expect_response(lambda r: r.url == url + ROUTE) as forbidden:
            picked.click()
        require(forbidden.value.status == 409, "Не обнаружена устаревшая ревизия выделения")
        expect(page.locator("#table-body .row-select:checked")).to_have_count(0)
        require(downloads == baseline_downloads and ("GET", "/api/export") not in requests[previous_requests:],
                "Выбранный экспорт при конфликте ошибочно скачал полный CSV")
        require(checkpoint(port) == latest, "Ошибка экспорта изменила свежие данные")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        browser.close()
        assert not errors, errors
        assert not off_origin, off_origin
    print("PASS Chromium 360 px: 2 of 3 visible vs all 6, clears selection on filter, stale 409 no downloaded fallback")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="Also test Chromium UI (Playwright required)")
    parser.add_argument("--chromium", help="Path to installed Chromium; omit for Playwright's binary")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lead-review-selected-export-") as work:
        folder = Path(work)
        api_walk(folder / "workspace-api.json")
        if args.browser:
            browser_walk(folder / "workspace-browser.json", args.chromium)


if __name__ == "__main__":
    main()
