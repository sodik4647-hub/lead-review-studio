"""Selected-only status changes and durable private review history via real HTTP."""

from datetime import datetime
import json
import unittest
from urllib.parse import urlencode

from support import KITE, MARE, NAMI, LocalAppTestCase


class BatchHTTPAcceptance(LocalAppTestCase):
    def history(self, *, limit=20, offset=0, action=None):
        query = {"limit": limit, "offset": offset}
        if action:
            query["action"] = action
        code, result = self.app.json_call("GET", "/api/history?" + urlencode(query))
        self.assertEqual(code, 200, result)
        self.assertEqual((result["limit"], result["offset"]), (limit, offset))
        return result

    def baseline(self):
        code, imported = self.imported()
        self.assertEqual(code, 200, imported)
        return self.state(), {item["company"]: item for item in imported["items"]}

    def preview(self, state, items, status):
        selection = {"revision": state["revision"], "ids": [item["id"] for item in items], "status": status}
        code, proposed = self.app.json_call("POST", "/api/batch/preview", selection)
        self.assertEqual(code, 200, proposed)
        self.assertEqual(proposed["revision"], state["revision"])
        self.assertIsInstance(proposed["confirmation"], str)
        self.assertGreater(len(proposed["confirmation"]), 0)
        self.assertEqual(proposed["preview"]["selected"], len(items))
        self.assertEqual(proposed["preview"]["status"], status)
        self.assertEqual(proposed["preview"]["changed"] + proposed["preview"]["unchanged"], len(items))
        return proposed, selection | {"confirmation": proposed["confirmation"]}

    def test_selected_multi_status_updates_preserve_notes_and_create_one_history_entry(self):
        before, rows = self.baseline()
        kite, nami, mare = [rows[item[0]] for item in (KITE, NAMI, MARE)]
        private_note = "История не должна повторять рабочую заметку"
        code, before = self.edited(before, kite, status="review", note=private_note)
        self.assertEqual(code, 200, before)
        before_history = self.history()
        proposed, request = self.preview(before, [kite, nami], "ready")
        self.assertEqual(proposed["preview"], {"selected": 2, "changed": 2, "unchanged": 0, "status": "ready"})
        self.assertEqual(self.state(), before)
        self.assertEqual(self.history(), before_history)
        code, committed = self.app.json_call("PATCH", "/api/batch", request)
        self.assertEqual(code, 200, committed)
        self.assertEqual(committed["revision"], before["revision"] + 1)
        self.assertEqual(committed["batch"], proposed["preview"])
        updated = {item["id"]: item for item in committed["items"]}
        self.assertEqual((updated[kite["id"]]["status"], updated[kite["id"]]["note"]), ("ready", private_note))
        self.assertEqual(updated[nami["id"]]["status"], "ready")
        self.assertEqual(updated[mare["id"]], mare)
        history = self.history()
        self.assertEqual(history["revision"], committed["revision"])
        self.assertEqual(history["total"], before_history["total"] + 1)
        event = history["entries"][0]
        self.assertEqual(set(event), {"revision", "at", "action", "status", "count"})
        self.assertEqual((event["revision"], event["action"], event["status"], event["count"]),
                         (committed["revision"], "batch_status", "ready", 2))
        self.assertIsNotNone(datetime.fromisoformat(event["at"].replace("Z", "+00:00")).tzinfo)
        self.assertEqual(self.history(action="review")["entries"], before_history["entries"])
        self.assertEqual(self.history(action="batch_status")["entries"], [event])

    def test_preview_confirmation_matches_the_selected_items_and_status(self):
        before, rows = self.baseline()
        kite, nami, mare = [rows[item[0]] for item in (KITE, NAMI, MARE)]
        _, payload = self.preview(before, [kite, nami], "ready")
        omitted_confirmation = {key: value for key, value in payload.items() if key != "confirmation"}
        altered_selection = payload | {"ids": [kite["id"], mare["id"]]}
        altered_status = payload | {"status": "review"}
        before_history = self.history()
        for variant in (omitted_confirmation, altered_selection, altered_status):
            with self.subTest(variant=variant):
                code, result = self.app.json_call("PATCH", "/api/batch", variant)
                self.assertEqual(code, 400, result)
                self.assertIsInstance(result["error"], str)
                self.assertEqual(self.state(), before)
                self.assertEqual(self.history(), before_history)
        self.assertEqual(self.app.json_call("PATCH", "/api/batch", payload)[0], 200)

    def test_unknown_selected_card_refuses_whole_batch(self):
        before, rows = self.baseline()
        valid = rows[KITE[0]]["id"]
        pending = {"revision": before["revision"], "ids": [valid, "missing-in-workspace"], "status": "review"}
        history = self.history()
        code, result = self.app.json_call("POST", "/api/batch/preview", pending)
        self.assertEqual(code, 400, result)
        self.assertIsInstance(result["error"], str)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.history(), history)

    def test_later_review_expires_a_batch_without_any_partial_write(self):
        before, rows = self.baseline()
        _, payload = self.preview(before, [rows[KITE[0]], rows[NAMI[0]]], "ready")
        code, current = self.edited(before, rows[MARE[0]], status="review", note="Решение коллеги")
        self.assertEqual(code, 200, current)
        history = self.history()
        code, result = self.app.json_call("PATCH", "/api/batch", payload)
        self.assertEqual(code, 409, result)
        self.assertIsInstance(result["error"], str)
        self.assertEqual(self.state(), current)
        self.assertEqual(self.history(), history)
        _, confirmed_again = self.preview(current, [rows[KITE[0]], rows[NAMI[0]]], "ready")
        self.assertEqual(self.app.json_call("PATCH", "/api/batch", confirmed_again)[0], 200)

    def test_successful_no_change_batch_does_not_add_noise_or_revise(self):
        before, rows = self.baseline()
        history = self.history()
        proposed, payload = self.preview(before, [rows[KITE[0]], rows[NAMI[0]]], "new")
        self.assertEqual(proposed["preview"], {"selected": 2, "changed": 0, "unchanged": 2, "status": "new"})
        code, result = self.app.json_call("PATCH", "/api/batch", payload)
        self.assertEqual(code, 200, result)
        self.assertEqual(result["batch"], proposed["preview"])
        self.assertEqual(self.state(), before)
        self.assertEqual(self.history(), history)

    def test_preview_held_across_shutdown_requires_a_new_confirmation(self):
        before, rows = self.baseline()
        selected = [rows[KITE[0]], rows[NAMI[0]]]
        _, payload = self.preview(before, selected, "ready")
        history = self.history()
        self.app.stop()
        self.app.start()
        code, result = self.app.json_call("PATCH", "/api/batch", payload)
        self.assertEqual(code, 400, result)
        self.assertEqual(self.state(), before)
        self.assertEqual(self.history(), history)
        _, refreshed = self.preview(before, selected, "ready")
        self.assertEqual(self.app.json_call("PATCH", "/api/batch", refreshed)[0], 200)

    def test_legacy_workspace_migration_preserves_card_details(self):
        start, rows = self.baseline()
        code, snapshot = self.edited(start, rows[NAMI[0]], note="Заметка в прежней версии", status="review")
        self.assertEqual(code, 200, snapshot)
        self.app.stop()
        # A previous release had no history field. Model that ordinary upgrade from a synthetic snapshot.
        older = {"version": 1, **snapshot}
        self.app.data_path.write_text(json.dumps(older, ensure_ascii=False), encoding="utf-8")
        before = self.app.data_path.read_bytes()
        self.app.start()
        self.assertEqual(self.state(), snapshot)
        self.assertEqual(self.history()["entries"], [])
        self.assertEqual(self.app.data_path.read_bytes(), before)
        _, proposal = self.preview(snapshot, [rows[NAMI[0]]], "ready")
        code, evolved = self.app.json_call("PATCH", "/api/batch", proposal)
        self.assertEqual(code, 200, evolved)
        stored = json.loads(self.app.data_path.read_text(encoding="utf-8"))
        self.assertEqual((stored["version"], len(stored["history"])), (1, 1))
        nami = next(item for item in stored["items"] if item["id"] == rows[NAMI[0]]["id"])
        self.assertEqual((nami["status"], nami["note"]), ("ready", "Заметка в прежней версии"))

    def test_history_keeps_last_50_in_order_across_real_restart(self):
        current, rows = self.baseline()
        initial_revision = current["revision"]
        event_count = 53
        private_note = "Рабочий комментарий, который не включаем в историю"
        for index in range(event_count):
            status = ("review", "ready", "skipped")[index % 3]
            code, current = self.edited(current, rows[KITE[0]], status=status, note=private_note)
            self.assertEqual(code, 200, current)
        windows = [self.history(offset=offset) for offset in (0, 20, 40)]
        self.assertEqual([window["total"] for window in windows], [50, 50, 50])
        self.assertEqual([len(window["entries"]) for window in windows], [20, 20, 10])
        self.assertEqual(self.history(offset=50)["entries"], [])
        expected = [entry for window in windows for entry in window["entries"]]
        self.assertEqual([entry["revision"] for entry in expected], list(range(initial_revision + event_count,
                                                                                initial_revision + event_count - 50, -1)))
        for event in expected:
            self.assertEqual(set(event), {"revision", "at", "action", "status", "count"})
            self.assertEqual((event["action"], event["count"]), ("review", 1))
            self.assertIsNotNone(datetime.fromisoformat(event["at"].replace("Z", "+00:00")).tzinfo)
        self.app.stop()
        self.app.start()
        self.assertEqual([self.history(offset=offset) for offset in (0, 20, 40)], windows)
        self.assertEqual(self.state(), current)


if __name__ == "__main__":
    unittest.main()
