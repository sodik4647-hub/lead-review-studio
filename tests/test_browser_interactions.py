"""Browser interactions: no duplicate acceptance flow, all fixtures are synthetic."""
import csv
import json
import tempfile
import unittest

import test_browser
from support import FIXTURE, KITE, ManagedServer, csv_text


class BrowserInteractions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_browser.BrowserAcceptance.setUpClass.__func__(cls)

    def setUp(self):
        test_browser.BrowserAcceptance.setUp(self)

    def page(self, width=960, height=800):
        return test_browser.BrowserAcceptance.page(self, width, height)

    def seed(self, source=FIXTURE):
        _, old_state = self.app.json_call("GET", "/api/state")
        status, new_state = self.app.json_call(
            "POST", "/api/import", {"revision": old_state["revision"], "csv": source}
        )
        self.assertEqual(status, 200)
        return new_state

    @staticmethod
    def state(page):
        return test_browser.expect(page.locator("#import-feedback"))

    def test_preview_cancel_edit_and_recover_from_import_revision_conflict(self):
        page = self.page()
        expect = test_browser.expect
        target = page.locator("#import-csv")
        preview = page.locator("#preview-submit")
        submit = page.locator("#import-submit")
        target.fill(csv_text(KITE))
        preview.click()
        expect(page.locator("#import-preview")).to_contain_text("Будет добавлено: 1")
        expect(submit).to_be_enabled()
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"], [])

        source = csv_text(("Пекарня «Вымысел»", "Тула", ""))
        target.fill(source)
        expect(submit).to_be_disabled()
        expect(page.locator("#import-preview")).to_be_hidden()
        preview.click()
        expect(submit).to_be_enabled()
        self.seed(csv_text(KITE))

        with page.expect_response("**/api/import") as conflict:
            submit.click()
        self.assertEqual(conflict.value.status, 409)
        # Native textarea normalizes CSV CRLF to LF.
        expect(target).to_have_value(source.replace("\r\n", "\n"))
        expect(submit).to_be_disabled()
        self.state(page).to_contain_text("Текст сохранён")

        preview.click()
        expect(submit).to_be_enabled()
        submit.click()
        self.state(page).to_contain_text("Добавлено: 1")
        self.assertEqual(len(self.app.json_call("GET", "/api/state")[1]["items"]), 2)

    def test_keyboard_keeps_closed_draft_and_saves_explicitly(self):
        self.seed(csv_text(KITE))
        page = self.page()
        expect = test_browser.expect
        row = page.locator(".row-open")
        note = page.locator("#editor-note")
        row.press("Enter")
        expect(page.locator("#editor-title")).to_be_focused()
        note.fill("Синтетический черновик\nВторая строка")
        note.press("Escape")
        expect(page.locator("#editor-form")).to_be_hidden()
        expect(row).to_be_focused()
        expect(row).to_have_text("Черновик")
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"][0]["note"], "")
        row.press("Enter")
        expect(note).to_have_value("Синтетический черновик\nВторая строка")
        with page.expect_response("**/api/item") as saved:
            note.press("Control+Enter")
        self.assertEqual(saved.value.status, 200)
        expect(page.locator("#editor-feedback")).to_have_text("Карточка сохранена.")
        item = self.app.json_call("GET", "/api/state")[1]["items"][0]
        self.assertEqual(item["note"], "Синтетический черновик\nВторая строка")

    def test_conflict_review_only_replaces_fields_edited_here(self):
        first = self.seed(csv_text(KITE))
        page = self.page()
        expect = test_browser.expect
        page.locator(".row-open").click()
        note = page.locator("#editor-note")
        note.fill("Моя заметка")
        item_id = first["items"][0]["id"]
        remote = self.app.json_call("PATCH", "/api/item", {
            "id": item_id, "revision": first["revision"], "status": "ready", "note": "",
        })
        self.assertEqual(remote[0], 200)

        save = page.locator("#editor-save")
        with page.expect_response("**/api/item") as rejected:
            save.click()
        self.assertEqual(rejected.value.status, 409)
        expect(note).to_have_value("Моя заметка")
        expect(save).to_be_disabled()
        page.locator("#editor-review-conflict").click()
        expect(page.locator("#editor-status")).to_have_value("ready")
        expect(note).to_have_value("Моя заметка")
        with page.expect_response("**/api/item") as accepted:
            save.click()
        self.assertEqual(accepted.value.status, 200)
        item = self.app.json_call("GET", "/api/state")[1]["items"][0]
        self.assertEqual((item["status"], item["note"]), ("ready", "Моя заметка"))

    def test_search_resets_pagination_international_letters_and_empty_result(self):
        rows = [("Тестовая компания %02d" % n, "Пермь", "") for n in range(53)]
        rows.append(("Студия «Ёжик»", "Казань", ""))
        self.seed(csv_text(*rows))
        page = self.page(width=360, height=720)
        expect = test_browser.expect
        buttons = page.locator(".row-open")
        expect(buttons).to_have_count(25)
        page.locator("#table-next").click()
        expect(page.locator("#page-label")).to_have_text("26–50 из 54")
        page.locator("#table-next").click()
        expect(buttons).to_have_count(4)
        expect(page.locator("#table-next")).to_be_disabled()
        search = page.locator("#filter-search")
        search.fill("КАЗАНЬ ежик")
        expect(buttons).to_have_count(1)
        expect(buttons).to_have_attribute("aria-label", "Открыть Студия «Ёжик»")
        page.locator("#filter-status").select_option("ready")
        expect(buttons).to_have_count(0)
        expect(page.locator("#empty-state")).to_contain_text("Ничего не найдено")
        page.locator("#filter-clear").click()
        expect(search).to_be_focused()
        expect(page.locator("#page-label")).to_have_text("1–25 из 54")
        no_overflow = page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        self.assertTrue(no_overflow)

    def test_read_file_rejects_non_utf8_then_previews_valid_bom_csv(self):
        page = self.page()
        file_input = page.locator("#import-file")
        file_input.set_input_files({
            "name": "sample.csv", "mimeType": "text/csv", "buffer": "Название".encode("cp1251"),
        })
        self.state(page).to_contain_text("UTF-8")
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"], [])
        file_input.set_input_files({
            "name": "sample.csv", "mimeType": "text/csv", "buffer": csv_text(KITE).encode("utf-8-sig"),
        })
        self.state(page).to_contain_text("Файл прочитан")
        page.locator("#preview-submit").click()
        test_browser.expect(page.locator("#import-preview")).to_contain_text(KITE[0])
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"], [])

    def test_network_failure_can_reload_and_does_not_clear_csv_text(self):
        page = self.page()
        expect = test_browser.expect
        source = csv_text(KITE)
        target = page.locator("#import-csv")
        target.fill(source)
        page.route("**/api/state", lambda route: route.abort(), times=1)
        page.locator("#reload-state").click()
        expect(page.locator("#status-bar")).to_contain_text("Нет связи")
        expect(target).to_have_value(source.replace("\r\n", "\n"))
        page.locator("#reload-state").click()
        expect(page.locator("#status-bar")).to_contain_text("Локальная база открыта")
        expect(target).to_have_value(source.replace("\r\n", "\n"))


    def test_batch_same_status_disables_commit_and_returns_focus_to_opener(self):
        started = self.seed()
        page = self.page(width=360, height=760)
        expect = test_browser.expect
        page.locator("#select-page").check()
        expect(page.locator("#batch-count")).to_contain_text("3")
        page.locator("#batch-status").select_option("new")
        opener = page.locator("#batch-preview")
        opener.click()
        expect(page.locator("#batch-dialog")).to_be_visible()
        expect(page.locator("#batch-cancel")).to_be_focused()
        expect(page.locator("#batch-summary")).to_contain_text("Изменится: 0")
        expect(page.locator("#batch-apply")).to_be_disabled()
        page.keyboard.press("Escape")
        expect(page.locator("#batch-dialog")).to_be_hidden()
        expect(opener).to_be_focused()
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["revision"], started["revision"])
        self.assertEqual(self.app.json_call("GET", "/api/history")[1]["entries"], [])

    def test_batch_and_unsaved_editor_draft_do_not_overwrite_each_other(self):
        first = self.seed(csv_text(KITE))
        page = self.page()
        expect = test_browser.expect
        page.locator(".row-open").click()
        note = page.locator("#editor-note")
        note.fill("Заметка не должна попасть в историю")
        page.locator(".row-select").check()
        page.locator("#batch-status").select_option("ready")
        page.locator("#batch-preview").click()
        expect(page.locator("#batch-apply")).to_be_enabled()
        page.locator("#batch-apply").click()
        expect(page.locator("#batch-dialog")).to_be_hidden()
        expect(page.locator("#batch-feedback")).to_contain_text("Изменено: 1")
        expect(page.locator("#editor-save")).to_be_disabled()
        expect(note).to_have_value("Заметка не должна попасть в историю")
        page.locator("#editor-review-conflict").click()
        expect(page.locator("#editor-status")).to_have_value("ready")
        page.locator("#editor-save").click()
        expect(page.locator("#editor-feedback")).to_have_text("Карточка сохранена.")
        actual = self.app.json_call("GET", "/api/state")[1]
        self.assertEqual(actual["revision"], first["revision"] + 2)
        self.assertEqual(actual["items"][0]["status"], "ready")
        self.assertEqual(actual["items"][0]["note"], "Заметка не должна попасть в историю")

        page.locator("#history-panel summary").click()
        history = page.locator("#history-list")
        expect(history.locator(".history-entry")).to_have_count(2)
        self.assertNotIn("Заметка не должна попасть в историю", history.inner_text())
        self.assertNotIn(KITE[0], history.inner_text())
        if page.locator("#history-filter").count():
            page.locator("#history-filter").select_option("batch_status")
            expect(history.locator(".history-entry")).to_have_count(1)
            expect(history).to_contain_text("Группа")

    def test_note_limit_counts_astral_characters_without_truncating_notes(self):
        self.seed(csv_text(KITE))
        page = self.page(width=360, height=760)
        expect = test_browser.expect
        page.locator(".row-open").click()
        note = page.locator("#editor-note")
        save = page.locator("#editor-save")
        proof = "🙂" * 1000
        note.fill(proof)
        expect(page.locator("#note-count")).to_have_text("1000 / 1000")
        expect(save).to_be_enabled()
        with page.expect_response("**/api/item") as saved:
            save.click()
        self.assertEqual(saved.value.status, 200)
        expect(note).to_have_value(proof)
        note.fill("а" * 1001)
        expect(page.locator("#note-count")).to_have_text("1001 / 1000")
        expect(note).to_have_attribute("aria-invalid", "true")
        expect(save).to_be_disabled()
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"][0]["note"], proof)

    def test_maximum_workspace_renders_only_25_dom_rows(self):
        rows = [("Тестовая компания %04d" % n, "Пермь", "") for n in range(5000)]
        self.seed(csv_text(*rows))
        page = self.page(width=360, height=720)
        expect = test_browser.expect
        expect(page.locator("#count-label")).to_have_text("5000 из 5000")
        expect(page.locator("#table-body tr")).to_have_count(25)
        page.locator("#select-page").check()
        expect(page.locator("#table-body .row-select:checked")).to_have_count(25)
        page.locator("#table-next").click()
        expect(page.locator("#table-body .row-select:checked")).to_have_count(0)
        expect(page.locator("#table-body tr")).to_have_count(25)
        page.locator("#filter-search").fill("4999")
        expect(page.locator("#table-body tr")).to_have_count(1)
        expect(page.locator("#table-body")).to_contain_text("Тестовая компания 4999")


    def screen_panel(self, page):
        panel = page.locator("#screen-panel")
        if not panel.evaluate("(element) => element.open"):
            panel.locator(":scope > summary").click()
        return panel

    def test_screening_ignores_drafts_and_explains_filters_without_mutating(self):
        starting = self.seed()
        page = self.page(width=360, height=760)
        expect = test_browser.expect
        page.locator(".row-open").first.click()
        page.locator("#editor-note").fill("Словоизчерновика")
        self.screen_panel(page)
        page.locator("#screen-search").fill("Словоизчерновика")
        submit = page.locator("#screen-submit")
        submit.press("Enter")
        expect(page.locator("#screen-count")).to_have_text("Совпадений: 0")
        expect(page.locator("#screen-empty")).to_be_visible()
        page.locator("#screen-search").fill("Синий")
        expect(page.locator("#screen-result")).to_be_hidden()
        page.locator("#screen-city").fill(KITE[1].lower())
        page.locator("#screen-status").select_option("new")
        page.locator("#screen-website").select_option("present")
        submit.press("Enter")
        expect(page.locator("#screen-count")).to_have_text("Совпадений: 1")
        expect(page.locator("#screen-count")).to_be_focused()
        expect(page.locator("#screen-list .screen-entry")).to_have_count(1)
        expect(page.locator("#screen-list")).to_contain_text(KITE[0])
        self.assertNotIn("Словоизчерновика", page.locator("#screen-list").inner_text())
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["revision"], starting["revision"])
        self.assertEqual(self.app.json_call("GET", "/api/history")[1]["entries"], [])
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        page.locator("#screen-clear").click()
        expect(page.locator("#screen-city")).to_be_focused()
        expect(page.locator("#screen-city")).to_have_value("")
        expect(page.locator("#screen-result")).to_be_hidden()

    def test_screening_does_not_replace_completed_result_with_aborted_old_request(self):
        self.seed()
        page = self.page()
        expect = test_browser.expect
        self.screen_panel(page)
        pending = []
        page.route("**/api/screening/preview", lambda route: pending.append(route), times=1)
        page.locator("#screen-search").fill("Синий")
        page.locator("#screen-submit").click()
        expect(page.locator("#screen-cancel")).to_be_visible()
        page.locator("#screen-cancel").click()
        expect(page.locator("#screen-submit")).to_be_focused()
        expect(page.locator("#screen-feedback")).to_contain_text("отменена")
        expect(page.locator("#screen-result")).to_be_hidden()
        page.locator("#screen-search").fill("Maré")
        page.locator("#screen-submit").click()
        expect(page.locator("#screen-list .screen-entry")).to_have_count(1)
        expect(page.locator("#screen-list")).to_contain_text("Maré")
        self.assertEqual(len(pending), 1)
        # Chromium may already have canceled the request. If the route is
        # still fulfillable, its completion must not replace the new result.
        from playwright.sync_api import Error as PlaywrightError

        try:
            pending[0].fulfill(json={"revision": 1, "preview": {"total": 0, "rows": [], "limit": 20}})
        except PlaywrightError:
            pass
        expect(page.locator("#screen-list")).to_contain_text("Maré")

    def test_screening_preserves_rules_on_stale_revision_and_rechecks(self):
        initial = self.seed(csv_text(KITE))
        page = self.page()
        expect = test_browser.expect
        self.screen_panel(page)
        status = page.locator("#screen-status")
        status.select_option("ready")
        next_state = self.app.json_call("PATCH", "/api/item", {
            "id": initial["items"][0]["id"], "revision": initial["revision"], "status": "ready", "note": "Сохранённая заметка",
        })
        self.assertEqual(next_state[0], 200)

        with page.expect_response("**/api/screening/preview") as stale:
            page.locator("#screen-submit").click()
        self.assertEqual(stale.value.status, 409)
        expect(page.locator("#screen-feedback")).to_contain_text("База обновилась")
        expect(page.locator("#screen-result")).to_be_hidden()
        expect(status).to_have_value("ready")
        page.locator("#screen-submit").click()
        expect(page.locator("#screen-count")).to_have_text("Совпадений: 1")
        self.assertNotIn("Сохранённая заметка", page.locator("#screen-list").inner_text())

    def test_screening_invalidation_after_save_and_twenty_row_preview_cap(self):
        self.seed(csv_text(*[("Карточка %02d" % n, "Пермь", "") for n in range(41)]))
        page = self.page()
        expect = test_browser.expect
        self.screen_panel(page)
        page.locator("#screen-city").fill("Пермь")
        page.locator("#screen-submit").click()
        expect(page.locator("#screen-count")).to_have_text("Совпадений: 41")
        expect(page.locator("#screen-list .screen-entry")).to_have_count(20)
        page.locator(".row-open").first.click()
        page.locator("#editor-status").select_option("ready")
        page.locator("#editor-save").click()
        expect(page.locator("#editor-feedback")).to_have_text("Карточка сохранена.")
        expect(page.locator("#screen-result")).to_be_hidden()
        expect(page.locator("#screen-feedback")).to_contain_text("База обновилась")
        expect(page.locator("#screen-city")).to_have_value("Пермь")


    def backup_panel(self, page):
        panel = page.locator("#backup-panel")
        if not panel.evaluate("(element) => element.open"):
            panel.locator(":scope > summary").click()
        return panel

    def test_backup_download_and_inspection_are_explicit_and_never_show_notes(self):
        starting = self.seed(csv_text(KITE))
        marker = "Приватная тестовая заметка"
        updated = self.app.json_call("PATCH", "/api/item", {
            "id": starting["items"][0]["id"], "revision": starting["revision"],
            "status": "review", "note": marker,
        })[1]
        page = self.page(width=360, height=760)
        expect = test_browser.expect
        self.backup_panel(page)
        with page.expect_download() as downloaded:
            page.locator("#backup-download").click()
        copy = downloaded.value
        self.assertEqual(copy.suggested_filename, "lead-review-workspace.json")
        raw = copy.path().read_bytes()
        self.assertEqual(json.loads(raw)["items"][0]["note"], marker)

        calls = []
        page.on("request", lambda request: calls.append(request.url) if "/api/backup/inspect" in request.url else None)
        page.locator("#backup-file").set_input_files({
            "name": "local-copy.json", "mimeType": "application/json", "buffer": raw,
        })
        expect(page.locator("#backup-result")).to_be_hidden()
        self.assertEqual(calls, [])
        page.locator("#backup-inspect").press("Enter")
        expect(page.locator("#backup-result")).to_be_visible()
        expect(page.locator("#backup-count")).to_have_text("1")
        expect(page.locator("#backup-revision")).to_have_text(str(updated["revision"]))
        expect(page.locator("#backup-history")).to_have_text("1")
        expect(page.locator("#backup-comparison")).to_contain_text("совпадает")
        self.assertNotIn(marker, page.locator("#backup-result").inner_text())
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1], updated)
        page.locator("#backup-clear").click()
        expect(page.locator("#backup-file")).to_have_value("")
        expect(page.locator("#backup-inspect")).to_be_disabled()
        expect(page.locator("#backup-result")).to_be_hidden()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))

    def test_backup_rejects_bad_json_and_retains_file_when_comparison_is_stale(self):
        starting = self.seed(csv_text(KITE))
        status, _, copy = self.app.request("GET", "/api/backup")
        self.assertEqual(status, 200)
        page = self.page()
        expect = test_browser.expect
        self.backup_panel(page)
        selector = page.locator("#backup-file")
        inspect = page.locator("#backup-inspect")
        selector.set_input_files({
            "name": "broken.json", "mimeType": "application/json", "buffer": b"not-json",
        })
        with page.expect_response("**/api/backup/inspect?*") as invalid:
            inspect.click()
        self.assertEqual(invalid.value.status, 400)
        expect(page.locator("#backup-result")).to_be_hidden()
        expect(page.locator("#backup-feedback")).to_have_attribute("data-state", "error")

        selector.set_input_files({
            "name": "earlier.json", "mimeType": "application/json", "buffer": copy,
        })
        next_state = self.app.json_call("PATCH", "/api/item", {
            "id": starting["items"][0]["id"], "revision": starting["revision"],
            "status": "ready", "note": "",
        })
        self.assertEqual(next_state[0], 200)
        with page.expect_response("**/api/backup/inspect?*") as stale:
            inspect.click()
        self.assertEqual(stale.value.status, 409)
        expect(page.locator("#backup-feedback")).to_contain_text("база обновилась")
        expect(page.locator("#backup-filename")).to_have_text("earlier.json")
        inspect.click()
        expect(page.locator("#backup-result")).to_be_visible()
        expect(page.locator("#backup-comparison")).to_contain_text("отличается")
        self.assertEqual(self.app.json_call("GET", "/api/state")[1], next_state[1])

    def test_backup_over_limit_is_rejected_before_body_is_sent(self):
        self.seed(csv_text(KITE))
        page = self.page()
        expect = test_browser.expect
        self.backup_panel(page)
        calls = []
        page.on("request", lambda request: calls.append(request.url) if "/api/backup/inspect" in request.url else None)
        page.locator("#backup-file").evaluate("""(input) => {
          const transfer = new DataTransfer();
          transfer.items.add(new File([new Uint8Array(32 * 1024 * 1024 + 1)],
            "too-big.json", {type: "application/json"}));
          input.files = transfer.files;
          input.dispatchEvent(new Event("change", {bubbles: true}));
        }""")
        expect(page.locator("#backup-feedback")).to_contain_text("больше 32 МиБ")
        expect(page.locator("#backup-inspect")).to_be_disabled()
        self.assertEqual(calls, [])


    def profiles_panel(self, page):
        self.screen_panel(page)
        panel = page.locator("#profiles-panel")
        if not panel.evaluate("(element) => element.open"):
            panel.locator(":scope > summary").click()
        return panel

    def test_profile_keyboard_recall_after_page_reload_never_starts_preview(self):
        starting = self.seed()
        page = self.page(width=360, height=760)
        expect = test_browser.expect
        self.profiles_panel(page)
        page.locator("#screen-city").fill(KITE[1])
        page.locator("#screen-website").select_option("present")
        page.locator("#profiles-name").fill("Казанские карточки")
        expect(page.locator("#profiles-create")).to_be_enabled()
        with page.expect_response("**/api/screening/profiles") as created:
            page.locator("#profiles-name").press("Enter")
        self.assertIn(created.value.status, (200, 201))
        profile_id = created.value.json()["profile"]["id"]

        after = self.app.json_call("GET", "/api/state")[1]
        self.assertEqual(after["items"], starting["items"])
        self.assertEqual(self.app.json_call("GET", "/api/history")[1]["entries"], [])
        page.reload(wait_until="domcontentloaded")
        self.profiles_panel(page)
        requests = []
        page.on("request", lambda request: requests.append(request.url) if "/api/screening/preview" in request.url else None)
        page.locator("#profiles-select").select_option(profile_id)
        expect(page.locator("#screen-city")).to_have_value("")
        page.locator("#profiles-load").press("Enter")
        expect(page.locator("#screen-city")).to_have_value(KITE[1])
        expect(page.locator("#screen-website")).to_have_value("present")
        expect(page.locator("#screen-city")).to_be_focused()
        expect(page.locator("#screen-result")).to_be_hidden()
        self.assertEqual(requests, [])

    def test_profile_conflict_keeps_name_criteria_and_unsaved_editor_draft(self):
        starting = self.seed(csv_text(KITE))
        page = self.page()
        expect = test_browser.expect
        page.locator(".row-open").click()
        page.locator("#editor-note").fill("Незаконченный черновик")
        self.profiles_panel(page)
        page.locator("#screen-city").fill(KITE[1])
        name = page.locator("#profiles-name")
        name.fill("Мои критерии")
        create = page.locator("#profiles-create")
        expect(create).to_be_enabled()
        other = self.app.json_call("POST", "/api/screening/profiles", {
            "revision": starting["revision"], "name": "Другая вкладка", "rules": {"status": "new"},
        })
        self.assertIn(other[0], (200, 201))

        with page.expect_response("**/api/screening/profiles") as stale:
            create.click()
        self.assertEqual(stale.value.status, 409)
        expect(page.locator("#profiles-feedback")).to_contain_text("База обновилась")
        expect(name).to_have_value("Мои критерии")
        expect(page.locator("#screen-city")).to_have_value(KITE[1])
        expect(page.locator("#editor-note")).to_have_value("Незаконченный черновик")
        expect(create).to_be_enabled()
        create.click()
        expect(page.locator("#profiles-feedback")).to_contain_text("Новый набор сохранён")
        expect(page.locator("#editor-note")).to_have_value("Незаконченный черновик")
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["items"], starting["items"])
        self.assertEqual(len(self.app.json_call("GET", "/api/screening/profiles")[1]["profiles"]), 2)


    def test_identity_duplicate_keeps_inputs_and_does_not_change_review_draft(self):
        starting = self.seed()
        page = self.page(width=360, height=760)
        expect = test_browser.expect
        page.locator(".row-open").first.click()
        note = page.locator("#editor-note")
        note.fill("Черновик отдельного решения")
        page.locator("#editor-status").select_option("review")
        page.locator("#identity-open").click()
        expect(page.locator("#identity-company")).to_be_focused()
        for field in ("company", "city", "website"):
            page.locator(f"#identity-{field}").fill(starting["items"][1][field])
        save = page.locator("#identity-save")
        with page.expect_response("**/api/item/identity") as duplicate:
            save.click()
        self.assertEqual(duplicate.value.status, 400)
        expect(page.locator("#identity-feedback")).to_have_attribute("data-state", "error")
        expect(page.locator("#identity-company")).to_have_value(starting["items"][1]["company"])
        unchanged = self.app.json_call("GET", "/api/state")[1]
        self.assertEqual(unchanged["revision"], starting["revision"])
        self.assertEqual(unchanged["items"], starting["items"])

        page.locator("#identity-company").fill("Синтетическое исправленное название")
        with page.expect_response("**/api/item/identity") as corrected:
            save.click()
        self.assertEqual(corrected.value.status, 200)
        expect(page.locator("#identity-dialog")).to_be_hidden()
        expect(page.locator("#editor-company")).to_have_text("Синтетическое исправленное название")
        expect(note).to_have_value("Черновик отдельного решения")
        expect(page.locator("#editor-status")).to_have_value("review")
        persisted = self.app.json_call("GET", "/api/state")[1]["items"][0]
        self.assertEqual(persisted["id"], starting["items"][0]["id"])
        self.assertEqual(persisted["status"], starting["items"][0]["status"])
        self.assertEqual(persisted["note"], starting["items"][0]["note"])

    def test_identity_conflict_requires_review_and_merges_untouched_field_only(self):
        starting = self.seed(csv_text(KITE))
        page = self.page()
        expect = test_browser.expect
        page.locator(".row-open").click()
        page.locator("#identity-open").click()
        page.locator("#identity-website").fill("https://example.test/local-proposal")
        first = starting["items"][0]
        remote = self.app.json_call("PATCH", "/api/item/identity", {
            "id": first["id"], "revision": starting["revision"], "company": "Имя из другой вкладки",
            "city": first["city"], "website": first["website"],
        })
        self.assertEqual(remote[0], 200)

        save = page.locator("#identity-save")
        with page.expect_response("**/api/item/identity") as stale:
            save.click()
        self.assertEqual(stale.value.status, 409)
        expect(page.locator("#identity-conflict")).to_contain_text("Имя из другой вкладки")
        expect(page.locator("#identity-company")).to_have_value(first["company"])
        expect(page.locator("#identity-website")).to_have_value("https://example.test/local-proposal")
        expect(save).to_be_disabled()
        page.locator("#identity-review").click()
        expect(page.locator("#identity-company")).to_have_value("Имя из другой вкладки")
        expect(page.locator("#identity-website")).to_have_value("https://example.test/local-proposal")
        save.click()
        expect(page.locator("#identity-dialog")).to_be_hidden()
        saved = self.app.json_call("GET", "/api/state")[1]["items"][0]
        self.assertEqual(saved["id"], first["id"])
        self.assertEqual(saved["company"], "Имя из другой вкладки")
        self.assertEqual(saved["website"], "https://example.test/local-proposal")


    def test_selected_csv_keyboard_does_not_export_on_selection_and_revokes_blob(self):
        starting = self.seed()
        page = self.page(width=360, height=760)
        expect = test_browser.expect
        calls = []
        page.on("request", lambda request: calls.append(request.url) if "/api/export" in request.url else None)
        page.evaluate("""() => {
          window.__releasedExports = [];
          const revoke = URL.revokeObjectURL;
          URL.revokeObjectURL = (url) => {
            window.__releasedExports.push(url);
            revoke.call(URL, url);
          };
        }""")
        page.clock.install()
        page.locator(".row-select").first.press("Space")
        expect(page.locator("#batch-count")).to_contain_text("1")
        self.assertEqual(calls, [])
        with page.expect_download() as downloaded:
            page.locator("#export-selected-csv").press("Enter")
        item = downloaded.value
        self.assertEqual(item.suggested_filename, "lead-review-selected.csv")
        with item.path().open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual([row["company"] for row in rows], [starting["items"][0]["company"]])
        self.assertEqual(calls, [self.app.url + "/api/export/selected"])
        page.clock.fast_forward(31_000)
        self.assertEqual(page.evaluate("window.__releasedExports.length"), 1)
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["revision"], starting["revision"])
        self.assertEqual(self.app.json_call("GET", "/api/history")[1]["entries"], [])

    def test_selected_csv_ignores_response_if_filter_changes_in_flight(self):
        self.seed()
        page = self.page()
        expect = test_browser.expect
        page.locator("#select-page").check()
        pending, downloads, full = [], [], []
        page.on("download", lambda item: downloads.append(item))
        page.on("request", lambda req: full.append(req.url) if req.url.endswith("/api/export") else None)
        page.route("**/api/export/selected", lambda route: pending.append(route), times=1)
        page.locator("#export-selected-csv").click()
        expect(page.locator("#selected-export-feedback")).to_contain_text("Готовим CSV")
        page.locator("#filter-search").fill("Maré")
        expect(page.locator("#table-body .row-select:checked")).to_have_count(0)
        expect(page.locator("#export-selected-csv")).to_be_disabled()
        self.assertEqual(len(pending), 1)
        from playwright.sync_api import Error as PlaywrightError

        try:
            pending[0].fulfill(content_type="text/csv", body="company,city\nplaceholder,fixture")
        except PlaywrightError:
            pass
        self.assertEqual(downloads, [])
        self.assertEqual(full, [])


    def test_slow_state_reload_does_not_replace_newer_local_preset_revision(self):
        starting = self.seed(csv_text(KITE))
        page = self.page()
        expect = test_browser.expect
        self.profiles_panel(page)
        name = page.locator("#profiles-name")
        name.fill("Первый набор")
        expect(page.locator("#profiles-create")).to_be_enabled()
        held = []
        page.route("**/api/state", lambda route: held.append(route), times=1)
        page.locator("#reload-state").click()
        expect(page.locator("#status-bar")).to_contain_text("Загружаем")
        page.locator("#profiles-create").click()
        expect(page.locator("#profiles-feedback")).to_contain_text("Новый набор сохранён")
        self.assertEqual(len(held), 1)
        extra_loads = []
        page.on("request", lambda request: extra_loads.append(request.url)
                if request.method == "GET" and request.url.endswith("/api/screening/profiles") else None)
        held[0].fulfill(json={"revision": starting["revision"], "items": starting["items"]})
        expect(page.locator("#status-bar")).to_contain_text("Локальная база открыта")
        name.fill("Второй набор")
        expect(page.locator("#profiles-create")).to_be_enabled()
        self.assertEqual(extra_loads, [], "An outdated response triggered re-loading already current profiles")
        page.locator("#profiles-create").click()
        expect(page.locator("#profiles-feedback")).to_contain_text("Новый набор сохранён")
        self.assertEqual(len(self.app.json_call("GET", "/api/screening/profiles")[1]["profiles"]), 2)


    def test_two_contexts_backup_reconnect_and_selection_keep_review_draft(self):
        starting = self.seed(csv_text(KITE))
        _, _, snapshot = self.app.request("GET", "/api/backup")
        first, other = self.page(width=360, height=760), self.page()
        expect = test_browser.expect
        first.locator(".row-open").click()
        first.locator("#editor-note").fill("Локальная заметка в работе")
        first.locator("#select-page").check()
        self.backup_panel(first)
        first.locator("#backup-file").set_input_files({
            "name": "before-review.json", "mimeType": "application/json", "buffer": snapshot,
        })
        other.locator(".row-open").click()
        other.locator("#editor-status").select_option("ready")
        other.locator("#editor-save").click()
        expect(other.locator("#editor-feedback")).to_have_text("Карточка сохранена.")
        expected_rev = starting["revision"] + 1

        with first.expect_response("**/api/backup/inspect?*") as stale:
            first.locator("#backup-inspect").click()
        self.assertEqual(stale.value.status, 409)
        expect(first.locator("#backup-feedback")).to_contain_text("база обновилась")
        expect(first.locator(".row-select:checked")).to_have_count(0)
        expect(first.locator("#editor-note")).to_have_value("Локальная заметка в работе")
        expect(first.locator("#editor-save")).to_be_disabled()
        first.route("**/api/state", lambda route: route.abort(), times=1)
        first.locator("#reload-state").click()
        expect(first.locator("#status-bar")).to_contain_text("Нет связи")
        first.locator("#reload-state").click()
        expect(first.locator("#status-bar")).to_contain_text("Локальная база открыта")
        expect(first.locator("#backup-filename")).to_have_text("before-review.json")

        first.locator("#backup-inspect").click()
        expect(first.locator("#backup-comparison")).to_contain_text("отличается")
        self.assertEqual(self.app.json_call("GET", "/api/state")[1]["revision"], expected_rev)
        first.locator("#editor-review-conflict").click()
        expect(first.locator("#editor-status")).to_have_value("ready")
        expect(first.locator("#editor-note")).to_have_value("Локальная заметка в работе")
        first.locator("#editor-save").click()
        expect(first.locator("#editor-feedback")).to_have_text("Карточка сохранена.")
        expect(first.locator("#backup-result")).to_be_hidden()
        actual = self.app.json_call("GET", "/api/state")[1]
        self.assertEqual(actual["items"][0]["id"], starting["items"][0]["id"])
        self.assertEqual(actual["items"][0]["status"], "ready")
        self.assertEqual(actual["items"][0]["note"], "Локальная заметка в работе")


if __name__ == "__main__":
    unittest.main()
