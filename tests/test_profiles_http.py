"""Named qualification presets covered through the genuine loopback CLI."""

import json
import unittest

from support import LocalAppTestCase
from test_backup_http import BACKUP, inspect_file
from test_screening_http import ELKA, NORTH, screening_csv


PROFILES = "/api/screening/profiles"
DEFAULT_RULE = {"city": NORTH, "status": "new", "website": "absent", "query": "Ёлка"}


class ProfilesHTTPAcceptance(LocalAppTestCase):
    def state_with_contacts(self):
        code, batch = self.imported(screening_csv())
        self.assertEqual(code, 200, batch)
        return self.state()

    def list_profiles(self):
        code, result = self.app.json_call("GET", PROFILES)
        self.assertEqual(code, 200, result)
        self.assertIsInstance(result["profiles"], list)
        return result

    def create(self, name, revision=None, rules=None, code_set=(200, 201)):
        code, result = self.app.json_call("POST", PROFILES, {
            "revision": self.state()["revision"] if revision is None else revision,
            "name": name, "rules": DEFAULT_RULE if rules is None else rules,
        })
        self.assertIn(code, code_set, result)
        return result

    def test_legacy_workspace_stays_intact_and_restarts_with_an_activatable_profile(self):
        initial = self.state_with_contacts()
        _, reviewed = self.edited(initial, initial["items"][0], status="new", note="Старая заметка сохранена")
        earlier = self.state()
        self.assertEqual(reviewed, earlier)
        self.app.stop()
        # Prior releases did not have a profiles key. Start with a synthetic v1 copy from that schema.
        original = {"version": 1, "items": earlier["items"], "revision": earlier["revision"]}
        self.app.data_path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
        before = self.app.data_path.read_bytes()
        self.app.start()
        self.assertEqual(self.list_profiles(), {"revision": earlier["revision"], "profiles": []})
        self.assertEqual(self.app.data_path.read_bytes(), before)
        result = self.create("  Cafe\u0301    Nord  ", rules={**DEFAULT_RULE, "city": f" {NORTH}  "})
        profile = result["profile"]
        self.assertEqual(set(profile), {"id", "name", "rules"})
        self.assertEqual(profile["name"], "Café Nord")
        self.assertEqual(profile["rules"], DEFAULT_RULE)
        self.assertEqual(result["revision"], earlier["revision"] + 1)
        self.app.stop()
        self.app.start()
        self.assertEqual(self.list_profiles(), {"revision": result["revision"], "profiles": [profile]})
        self.assertEqual(self.state()["items"], earlier["items"])
        code, selected = self.app.json_call("POST", "/api/screening/preview", {
            "revision": result["revision"], "rules": profile["rules"],
        })
        self.assertEqual(code, 200, selected)
        self.assertEqual([row["company"] for row in selected["preview"]["rows"]], [ELKA])
        self.assertEqual(self.state()["revision"], result["revision"])

    def test_duplicate_normalized_names_rejected_and_rename_keeps_id_and_rules(self):
        first = self.create("Пробный набор")
        first_id = first["profile"]["id"]
        second = self.create("Café Nord")
        second_id = second["profile"]["id"]
        state = self.list_profiles()
        before = self.app.data_path.read_bytes()
        duplicate = self.create("  CAFE\u0301   NORD ", code_set=(400,))
        self.assertIsInstance(duplicate["error"], str)
        code, conflict = self.app.json_call("PATCH", PROFILES, {
            "revision": state["revision"], "id": first_id, "name": " cafe\u0301  nord ",
        })
        self.assertEqual(code, 400, conflict)
        self.assertEqual(self.list_profiles(), state)
        self.assertEqual(self.app.data_path.read_bytes(), before)
        code, unchanged = self.app.json_call("PATCH", PROFILES, {
            "revision": state["revision"], "id": second_id, "name": " Café    Nord ",
        })
        self.assertEqual(code, 200, unchanged)
        self.assertEqual(unchanged["revision"], state["revision"])
        self.assertEqual(self.app.data_path.read_bytes(), before)
        code, renamed = self.app.json_call("PATCH", PROFILES, {
            "revision": state["revision"], "id": first_id, "name": "Основной набор",
        })
        self.assertEqual(code, 200, renamed)
        self.assertEqual([row["id"] for row in renamed["profiles"]], [first_id, second_id])
        self.assertEqual((renamed["profile"]["name"], renamed["profile"]["rules"]), ("Основной набор", DEFAULT_RULE))

    def test_stale_create_rename_and_delete_leave_profiles_contacts_and_history_unchanged(self):
        initial = self.state_with_contacts()
        profile = self.create("Пустые поля сайта")["profile"]
        old = self.state()
        code, current = self.edited(old, initial["items"][0], status="review", note="Правка в другом окне")
        self.assertEqual(code, 200, current)
        live_history = self.app.json_call("GET", "/api/history")
        for method, payload in (
            ("POST", {"name": "Параллельное добавление", "rules": DEFAULT_RULE}),
            ("PATCH", {"id": profile["id"], "name": "Новый набор"}),
            ("DELETE", {"id": profile["id"]}),
        ):
            with self.subTest(method=method):
                status, refused = self.app.json_call(method, PROFILES, {"revision": old["revision"], **payload})
                self.assertEqual(status, 409, refused)
                self.assertEqual(self.state(), current)
                self.assertEqual(self.list_profiles()["profiles"], [profile])
                self.assertEqual(self.app.json_call("GET", "/api/history"), live_history)

    def test_delete_is_only_one_preset_and_never_removes_contacts_or_review_events(self):
        before = self.state_with_contacts()
        code, edited = self.edited(before, before["items"][0], status="ready", note="Запись сохраняется")
        self.assertEqual(code, 200, edited)
        history = self.app.json_call("GET", "/api/history")[1]["entries"]
        primary = self.create("Рабочий набор")["profile"]
        spare = self.create("Временный набор")["profile"]
        current = self.state()
        code, after = self.app.json_call("DELETE", PROFILES, {"revision": current["revision"], "id": spare["id"]})
        self.assertEqual(code, 200, after)
        self.assertEqual(after["profiles"], [primary])
        self.assertEqual(self.state()["items"], edited["items"])
        self.assertEqual(self.app.json_call("GET", "/api/history")[1]["entries"], history)
        code, _, raw = self.app.request("GET", BACKUP)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["profiles"], [primary])
        code, metadata = inspect_file(self.app, raw, after["revision"])
        self.assertEqual(code, 200, metadata)
        self.assertEqual(metadata["backup"]["profileCount"], 1)
        self.assertNotIn(primary["name"], json.dumps(metadata, ensure_ascii=False))
        self.assertNotIn("Запись сохраняется", json.dumps(metadata, ensure_ascii=False))

    def test_limit_rejects_sixteenth_preset_without_discarding_earlier_ones(self):
        initial = self.state()
        for index in range(1, 16):
            self.create(f"Набор {index:02d}")
        before = self.list_profiles()
        self.assertEqual(len(before["profiles"]), 15)
        self.create("Шестнадцатый набор", code_set=(400,))
        self.assertEqual(self.list_profiles(), before)
        self.assertEqual(self.state()["items"], initial["items"])


if __name__ == "__main__":
    unittest.main()
