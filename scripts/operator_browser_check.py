"""Optional operator acceptance in a Chromium browser; only local synthetic data."""
import argparse
import csv
import io
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project-dir", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--chromium", default=os.environ.get("CHROMIUM"), help="Path to installed Chromium; omit for Playwright's binary")
args = parser.parse_args()
from playwright.sync_api import expect, sync_playwright

root = args.project_dir.resolve()
sys.path.insert(0, str(root / "scripts"))
from operator_smoke import api, local_server

viewport = {"width": 360, "height": 800}
fixture = root / "fixtures" / "leads-before.csv"
company = "Хлеб и точка"
note = "Проверка прервалась на обсуждении меню; продолжить с этого пункта."
unsaved = "Этот черновик появится только до перезагрузки."
external = set()
errors = []
t0 = time.perf_counter()
with tempfile.TemporaryDirectory(prefix="ops-browser-private-") as tmp, local_server(Path(tmp) / "workspace.json") as port:
    url = f"http://127.0.0.1:{port}"
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium,
                                    headless=True, args=["--disable-background-networking", "--no-proxy-server",
                                        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
        context = browser.new_context(viewport=viewport, accept_downloads=True, service_workers="block")
        origin = urlsplit(url).netloc

        def local_only(route):
            if urlsplit(route.request.url).netloc != origin:
                external.add(route.request.url)
                route.abort()
                return
            route.continue_()
        context.route("**/*", local_only)
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(5000)
        page.goto(url)
        actions = time.perf_counter()
        page.locator("#import-file").set_input_files(fixture)
        expect(page.locator("#import-csv")).to_have_value(fixture.read_text(encoding="utf-8"))
        expect(page.locator("#import-submit")).to_be_disabled()
        page.locator("#preview-submit").click()
        expect(page.locator("#import-preview")).to_contain_text("Будет добавлено: 5")
        expect(page.locator("#import-preview")).to_contain_text("Дубликатов: 1")
        expect(page.locator("#table-body .row-open")).to_have_count(0)
        page.locator("#import-submit").click()
        expect(page.locator("#table-body .row-open")).to_have_count(5)
        imported = time.perf_counter()
        row = page.locator("#table-body tr").filter(has_text=company)
        row.locator(".row-open").click()
        page.locator("#editor-status").select_option("ready")
        page.locator("#editor-note").fill(note)
        page.locator("#editor-close").click()
        expect(page.locator("#editor-form")).to_be_hidden()
        expect(page.locator("#status-bar")).to_contain_text("до закрытия страницы")
        assert next(x for x in api(port, "GET", "/api/state")["items"] if x["company"] == company)["note"] == ""
        page.locator("#filter-search").fill("Несуществующее место")
        page.locator("#filter-status").select_option("ready")
        expect(page.locator("#table-body .row-open")).to_have_count(0)
        page.locator("#filter-clear").click()
        expect(page.locator("#filter-search")).to_have_value("")
        expect(page.locator("#filter-status")).to_have_value("")
        expect(page.locator("#table-body .row-open")).to_have_count(5)
        expect(row.locator(".row-open")).to_have_text("Черновик")
        row.locator(".row-open").click()
        expect(page.locator("#editor-status")).to_have_value("ready")
        expect(page.locator("#editor-note")).to_have_value(note)
        page.locator("#editor-save").click()
        expect(page.locator("#editor-save")).to_be_disabled()
        page.locator("#filter-status").select_option("ready")
        expect(page.locator("#table-body .row-open")).to_have_count(1)
        reviewed = time.perf_counter()
        with page.expect_download() as downloaded:
            page.locator("#export-csv").click()
        records = list(csv.DictReader(io.StringIO(downloaded.value.path().read_text(encoding="utf-8-sig"))))
        assert len(records) == 5
        assert next(r for r in records if r["company"] == company)["note"] == note
        assert sum(r["status"] == "new" for r in records) == 4
        exported = time.perf_counter()
        page.locator("#editor-note").fill(unsaved)
        with page.expect_event("dialog") as notice:
            # Navigation blocks until the warning has been accepted.
            page.evaluate("() => { setTimeout(() => location.reload(), 0); }")
        notice.value.accept()
        expect(page.locator("#editor-form")).to_be_hidden()
        expect(page.locator("#table-body .row-open")).to_have_count(5)
        row.locator(".row-open").click()
        expect(page.locator("#editor-note")).to_have_value(note)
        browser.close()
        assert not errors, errors
        assert not external, external
        print(f"PASS: файл и обязательная проверка {(imported-actions)*1000:.0f} мс;"
              f" черновик + сброс + сохранение {(reviewed-imported)*1000:.0f} мс;"
              f" выгрузка 5 при 1 видимой {(exported-reviewed)*1000:.0f} мс;"
              f" reload: восстановлена сохранённая версия, диалог предупреждения подтверждён"
              f" | полный headless-прогон {time.perf_counter()-t0:.2f} с")
