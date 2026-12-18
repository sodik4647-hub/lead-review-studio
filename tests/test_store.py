"""Transactional storage regressions, without HTTP or external services."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from state_store import ConflictError, InputError, StateStore, StorageError


BASE = "company,city,website\nНорд,Тверь,\n"
FULL = (
    "company,city,website,status,note\n"
    "Маяк,Тверь,https://mayak.example/Card,review,Проверить сайт\n"
    " маяк , тверь ,https://mayak.example/Card,skipped,Не заменить первую\n"
    "Маяк,Тверь,https://mayak.example/card,new,Отдельный путь\n"
    "Маяк,Москва,https://mayak.example/Card,ready,Отдельный город\n"
)


class StoreTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="lead-review-store-")
        self.addCleanup(workspace.cleanup)
        self.path = Path(workspace.name) / "workspace.json"

    def test_preview_predicts_import_without_saving(self):
        with StateStore(self.path) as store:
            preview = store.preview(0, FULL)
            self.assertEqual(preview["revision"], 0)
            self.assertEqual({key: preview["preview"][key] for key in ("total", "added", "duplicates")}, {
                "total": 4, "added": 3, "duplicates": 1,
            })
            self.assertEqual(len(preview["preview"]["rows"]), 4)
            self.assertFalse(self.path.exists())
            committed = store.import_csv(0, FULL)
            self.assertEqual(committed["report"], {"added": 3, "duplicates": 1})
            self.assertEqual(committed["items"][0]["note"], "Проверить сайт")

    def test_preserve_edits_and_revisions_after_reimport_and_restart(self):
        with StateStore(self.path) as store:
            first = store.import_csv(0, BASE)
            key = first["items"][0]["id"]
            edited = store.patch_item(first["revision"], key, "ready", "проверить\r\nв понедельник")
            self.assertEqual(edited["revision"], 2)
            csv = "COMPANY,CITY,WEBSITE,STATUS,NOTE\nнорд,тверь,,skipped,не заменить\n"
            again = store.import_csv(edited["revision"], csv)
            self.assertEqual(again["report"], {"added": 0, "duplicates": 1})
            self.assertEqual(again["items"], edited["items"])
            self.assertEqual(again["revision"], edited["revision"])
        with StateStore(self.path) as store:
            self.assertEqual(store.get(), edited)
            self.assertEqual(store.get()["items"][0]["note"], "проверить\nв понедельник")
            self.assertEqual(store.patch_item(2, key, "ready", "проверить\nв понедельник"), edited)

    def test_failed_replace_does_not_change_live_state_or_workspace_file(self):
        with StateStore(self.path) as store:
            initial = store.import_csv(0, BASE)
            before = self.path.read_bytes()
            with patch("state_store.os.replace", side_effect=OSError("test I/O failure")):
                with self.assertRaises(StorageError):
                    store.patch_item(1, initial["items"][0]["id"], "ready", "не будет сохранено")
            self.assertEqual(store.get(), {"revision": 1, "items": initial["items"]})
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(list(self.path.parent.glob(".lead-review-*")), [])
        with StateStore(self.path) as reopened:
            self.assertEqual(reopened.get(), {"revision": 1, "items": initial["items"]})

    def test_rejects_bad_rows_without_merging_earlier_rows(self):
        with StateStore(self.path) as store:
            initial = store.import_csv(0, BASE)
            original = self.path.read_bytes()
            with self.assertRaises(InputError):
                store.import_csv(1, "company,city\nДопустимая,Омск\n,Пермь\n")
            self.assertEqual(store.get(), {"revision": 1, "items": initial["items"]})
            self.assertEqual(self.path.read_bytes(), original)

    def test_two_simultaneous_editors_one_revision_wins(self):
        with StateStore(self.path) as store:
            initial = store.import_csv(0, BASE)
            item_id = initial["items"][0]["id"]
            synchronized = Barrier(2, timeout=5)

            def edit(note):
                synchronized.wait()
                try:
                    store.patch_item(1, item_id, "review", note)
                except ConflictError:
                    return None
                return note

            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(edit, ("Оценка один", "Оценка два")))
            saved = store.get()
            self.assertEqual(results.count(None), 1)
            self.assertEqual(saved["revision"], 2)
            self.assertIn(saved["items"][0]["note"], results)

    def test_reopening_workspace_requires_first_writer_to_close(self):
        with StateStore(self.path):
            with self.assertRaises(StorageError):
                StateStore(self.path)
        with StateStore(self.path) as store:
            self.assertEqual(store.get(), {"revision": 0, "items": []})

    def test_broken_file_fails_closed_and_can_be_recovered_manually(self):
        corrupted = b'{"revision":7,"version":1,"items":['
        self.path.write_bytes(corrupted)
        with self.assertRaises(StorageError):
            StateStore(self.path)
        self.assertEqual(self.path.read_bytes(), corrupted)
        self.path.write_text(json.dumps({"version": 1, "revision": 7, "items": []}), encoding="utf-8")
        with StateStore(self.path) as store:
            self.assertEqual(store.get(), {"revision": 7, "items": []})

    def test_boolean_revision_and_bad_notes_do_not_mutate_any_state(self):
        with StateStore(self.path) as store:
            initial = store.import_csv(0, BASE)
            item_id = initial["items"][0]["id"]
            for version, value in [(True, ""), (1, "\x00"), (1, "я" * 1001)]:
                with self.subTest(version=version, length=len(value)):
                    with self.assertRaises(InputError):
                        store.patch_item(version, item_id, "ready", value)
            self.assertEqual(store.get(), {"revision": 1, "items": initial["items"]})

    def test_caller_cannot_mutate_live_state(self):
        with StateStore(self.path) as store:
            imported = store.import_csv(0, BASE)
            imported["items"][0]["note"] = "не записано"
            snapshot = store.get()
            snapshot["items"].clear()
            self.assertEqual(store.get()["items"][0]["note"], "")

    def test_batch_status_and_history_commit_together_or_not_at_all(self):
        with StateStore(self.path) as store:
            imported = store.import_csv(0, FULL)
            items = imported["items"]
            selection = [items[0]["id"], items[2]["id"]]
            before = self.path.read_bytes()
            event_count_before = store.history()["total"]
            checked = store.preview_batch(1, selection, "ready")
            summary = {"selected": 2, "changed": 1, "unchanged": 1, "status": "ready"}
            self.assertEqual(checked["preview"], summary)
            self.assertEqual(self.path.read_bytes(), before)
            with patch("state_store.os.replace", side_effect=OSError("test I/O failure")):
                with self.assertRaises(StorageError):
                    store.commit_batch(1, selection, "ready", checked["confirmation"])
            self.assertEqual(store.history()["total"], event_count_before)
            self.assertEqual(store.get(), {"revision": 1, "items": items})
            self.assertEqual(self.path.read_bytes(), before)
            result = store.commit_batch(1, list(reversed(selection)), "ready", checked["confirmation"])
            self.assertEqual(result["revision"], 2)
            self.assertEqual(result["batch"], summary)
            self.assertEqual([item["status"] for item in result["items"]], ["ready", "new", "ready"])
            self.assertEqual([item["note"] for item in result["items"]], [item["note"] for item in items])
            saved = store.history()
            self.assertEqual(saved["total"], 1)
            self.assertEqual(set(saved["entries"][0]), {"revision", "at", "status", "action", "count"})
            self.assertEqual(saved["entries"][0]["count"], 1)

        with StateStore(self.path) as store:
            self.assertEqual(store.history(), saved)
            self.assertEqual(store.get(), {"revision": 2, "items": result["items"]})

    def test_batch_requires_fresh_matching_confirmation_after_process_reopen(self):
        with StateStore(self.path) as store:
            imported = store.import_csv(0, FULL)
            a, b = [item["id"] for item in imported["items"][:2]]
            checked = store.preview_batch(1, [a], "skipped")
            with self.assertRaises(InputError):
                store.commit_batch(1, [a, b], "skipped", checked["confirmation"])
            with self.assertRaises(InputError):
                store.commit_batch(1, [a], "ready", checked["confirmation"])
        with StateStore(self.path) as store:
            with self.assertRaises(InputError):
                store.commit_batch(1, [a], "skipped", checked["confirmation"])
            self.assertEqual(store.history()["entries"], [])
            next_preview = store.preview_batch(1, [a], "skipped")
            saved = store.commit_batch(1, [a], "skipped", next_preview["confirmation"])
            with self.assertRaises(ConflictError):
                store.commit_batch(1, [a], "skipped", next_preview["confirmation"])
            self.assertEqual(saved["items"][0]["status"], "skipped")

    def test_legacy_workspace_opens_without_audit_and_no_op_stays_no_op(self):
        with StateStore(self.path) as store:
            imported = store.import_csv(0, BASE)
            key = imported["items"][0]["id"]
        legacy = json.loads(self.path.read_text(encoding="utf-8"))
        legacy.pop("history")
        self.path.write_text(json.dumps(legacy, ensure_ascii=False), encoding="utf-8")
        before = self.path.read_bytes()
        with StateStore(self.path) as store:
            self.assertEqual(store.get(), {"revision": 1, "items": imported["items"]})
            self.assertEqual(store.history()["entries"], [])
            checked = store.preview_batch(1, [key], "new")
            result = store.commit_batch(1, [key], "new", checked["confirmation"])
            self.assertEqual(result["batch"], {"selected": 1, "changed": 0, "unchanged": 1, "status": "new"})
            self.assertEqual(result["revision"], 1)
            self.assertEqual(self.path.read_bytes(), before)
            store.patch_item(1, key, "new", "Заметка о частной проверке")
        with StateStore(self.path) as store:
            history = store.history(action="review")
            self.assertEqual(history["total"], 1)
            self.assertEqual(history["entries"][0]["revision"], 2)
            self.assertNotIn("частной", json.dumps(history, ensure_ascii=False))

    def test_profile_save_and_failed_remove_are_atomic_with_existing_reviews(self):
        with StateStore(self.path) as store:
            imported = store.import_csv(0, BASE)
            item_id = imported["items"][0]["id"]
            review = store.patch_item(1, item_id, "review", "Локальная заметка о демо")
            profiles = store.create_profile(2, "  северный   регион ", {"city": " Тверь ", "website": "absent"})
            saved = profiles["profile"]
            self.assertEqual(saved["name"], "северный регион")
            self.assertEqual(saved["rules"], {"city": "Тверь", "status": "", "website": "absent", "query": ""})
            self.assertEqual(profiles["revision"], 3)
            original = self.path.read_bytes()
            with patch("state_store.os.replace", side_effect=OSError("test I/O failure")):
                with self.assertRaises(StorageError):
                    store.delete_profile(3, saved["id"])
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(store.profiles()["profiles"], [saved])
            self.assertEqual(store.get()["items"], review["items"])
            self.assertEqual(store.history()["total"], 1)

        with StateStore(self.path) as store:
            self.assertEqual(store.profiles(), {"revision": 3, "profiles": [saved]})
            deleted = store.delete_profile(3, saved["id"])
            self.assertEqual(deleted, {"revision": 4, "profiles": []})
            self.assertEqual(store.get()["items"], review["items"])
            self.assertEqual(store.history()["total"], 1)
            self.assertNotIn("profiles", json.loads(self.path.read_bytes()))

    def test_profile_change_conflicts_with_drafts_but_does_not_change_their_content(self):
        with StateStore(self.path) as store:
            imported = store.import_csv(0, BASE)
            item_id = imported["items"][0]["id"]
            store.create_profile(1, "Текущий поиск", {"query": "Норд"})
            with self.assertRaises(ConflictError):
                store.patch_item(1, item_id, "ready", "Устаревший черновик")
            self.assertEqual(store.get()["items"], imported["items"])
            self.assertEqual(store.history()["total"], 0)
            accepted = store.patch_item(2, item_id, "ready", "Новый сохранённый черновик")
            self.assertEqual(accepted["revision"], 3)
            self.assertEqual(store.profiles()["profiles"][0]["rules"]["query"], "Норд")

    def test_legacy_card_correction_keeps_first_input_match_without_raw_values(self):
        self.path.write_text(json.dumps({
            "version": 1, "revision": 1, "items": [{
                "id": "manual-card", "company": "Норд", "city": "Тверь", "website": "",
                "status": "ready", "note": "Сохранённая заметка",
            }]
        }, ensure_ascii=False), encoding="utf-8")
        with StateStore(self.path) as store:
            first = store.correct_identity(1, "manual-card", "Норд Концепт", "Тверь", "")
            self.assertEqual(first["items"][0]["id"], "manual-card")
            before = self.path.read_bytes()
            with patch("state_store.os.replace", side_effect=OSError("test I/O failure")):
                with self.assertRaises(StorageError):
                    store.correct_identity(2, "manual-card", "Норд Мастер", "Тверь", "")
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(store.get(), first)

        with StateStore(self.path) as store:
            persisted = json.loads(self.path.read_bytes())
            self.assertRegex(persisted["source_keys"]["manual-card"], r"^[0-9a-f]{32}$")
            again = store.import_csv(2, BASE)
            self.assertEqual(again["report"], {"added": 0, "duplicates": 1})
            self.assertEqual(again["items"][0]["note"], "Сохранённая заметка")
            self.assertEqual(again["items"][0]["status"], "ready")
            self.assertEqual(store.history(action="correction")["entries"][0]["revision"], 2)
            self.assertEqual(self.path.read_bytes(), before)

    def test_external_recovery_attempt_is_never_overwritten_by_stale_open_server(self):
        with StateStore(self.path) as store:
            saved = store.import_csv(0, BASE)
            previous = self.path.read_bytes()
            # Simulate the operator copying a damaged backup to the wrong
            # path while the original instance is still open.
            broken_copy = b'{"version":1,"items":['
            self.path.write_bytes(broken_copy)
            with self.assertRaisesRegex(StorageError, "изменился на диске"):
                store.patch_item(1, saved["items"][0]["id"], "ready", "Не записано")
            self.assertEqual(self.path.read_bytes(), broken_copy)
            self.assertEqual(store.get(), {"revision": 1, "items": saved["items"]})
            self.assertEqual(list(self.path.parent.glob(".lead-review-*")), [])
        with self.assertRaises(StorageError):
            StateStore(self.path)
        self.assertEqual(self.path.read_bytes(), broken_copy)
        self.path.write_bytes(previous)
        with StateStore(self.path) as reopened:
            self.assertEqual(reopened.get(), {"revision": 1, "items": saved["items"]})

    def test_externally_restored_file_after_empty_start_is_preserved(self):
        with StateStore(self.path) as store:
            reconstructed = b'{"version":1,"revision":7,"items":[]}\n'
            self.path.write_bytes(reconstructed)
            with self.assertRaisesRegex(StorageError, "изменился на диске"):
                store.import_csv(0, BASE)
            self.assertEqual(self.path.read_bytes(), reconstructed)
            self.assertEqual(store.get(), {"revision": 0, "items": []})
        with StateStore(self.path) as reopened:
            self.assertEqual(reopened.get(), {"revision": 7, "items": []})


if __name__ == "__main__":
    unittest.main()
