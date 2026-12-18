"""Pure data rules for local screening profiles."""
from copy import deepcopy
import unittest

from profile_rules import (
    MAX_PROFILES, MAX_PROFILE_NAME, ProfileError, normalize_profile, normalize_profile_name,
    normalize_profile_rules, profile_name_key, profile_rule_key, validate_profiles,
)
from screening import screen_preview


def make(profile_number, name, rules=None):
    return {"id":f"{profile_number:032x}", **normalize_profile(name, rules or {})}


class ProfileRulesTests(unittest.TestCase):
    def test_title_display_in_nfc_and_semantic_duplicate(self):
        title="  CafE\u0301\t—\nStraße  "
        self.assertEqual(normalize_profile_name(title),"CafÉ — Straße")
        self.assertEqual(profile_name_key(title),profile_name_key("CAFÉ — STRASSE"))

    def test_title_controls_boundary_and_visibility(self):
        self.assertEqual(normalize_profile_name("🌱"*MAX_PROFILE_NAME),"🌱"*MAX_PROFILE_NAME)
        self.assertEqual(normalize_profile_name(" "+"e\u0301"*MAX_PROFILE_NAME+" "),"é"*MAX_PROFILE_NAME)
        for bad in [""," \t ","\u200d\u200b", "x\x00y", "x\ud800y","🌱"*(MAX_PROFILE_NAME+1),None]:
            with self.subTest(bad=bad), self.assertRaises(ProfileError):
                normalize_profile_name(bad)

    def test_rules_canonical_reusable_and_equivalent(self):
        original={"city":"  Cafe\u0301 City  ","status":"ready","website":" ","query":"StrAße\t  studio"}
        canonical={"city":"Café City","status":"ready","website":"any","query":"StrAße studio"}
        self.assertEqual(normalize_profile_rules(original),canonical)
        self.assertEqual(normalize_profile_rules(canonical),canonical)
        self.assertEqual(profile_rule_key(canonical),profile_rule_key(
            {"city":"café CITY","status":"ready","query":"STRASSE studio"}))
        self.assertNotEqual(profile_rule_key(canonical),profile_rule_key(canonical|{"website":"present"}))
        self.assertNotEqual(profile_rule_key(canonical),profile_rule_key(canonical|{"status":"new"}))
        self.assertEqual(original["website"]," ")

    def test_unicode_casefold_expands_in_key_not_stored_value(self):
        original={"query":"ß"*120,"city":"Å"*160}
        canonical=normalize_profile_rules(original)
        self.assertEqual(len(canonical["query"]),120)
        self.assertEqual(len(profile_rule_key(canonical)[-1]),240)
        self.assertEqual(normalize_profile_rules(canonical),canonical)
        # Some NFC code points decompose rather than shrink; check after canonicalization too.
        with self.assertRaises(ProfileError):
            normalize_profile_rules({"query":"\u0344"*120})

    def test_duplicate_titles_and_ids_only(self):
        for bad in ([make(1,"Café"),make(2,"CAFE\u0301")],
                    [make(1,"Straße"),make(2,"STRASSE")],
                    [make(1,"A"),make(1,"B")]):
            with self.subTest(bad=bad),self.assertRaises(ProfileError):
                validate_profiles(bad)
        allowed=[make(1,"A"),make(2,"B")]
        self.assertEqual(validate_profiles(allowed),allowed)
        self.assertEqual(profile_rule_key(allowed[0]["rules"]),profile_rule_key(allowed[1]["rules"]))

    def test_strict_persisted_shape_does_not_invent_fields(self):
        good=make(3,"Список",{"website":"present"})
        for bad in (good|{"title":"extra"},good|{"name":"  Список  "},good|{"id":"D"*32},
                    good|{"rules":{"website":"present"}},good|{"rules":good["rules"]|{"query":"  padded "}},
                    good|{"rules":good["rules"]|{"city":31}}):
            with self.subTest(bad=bad),self.assertRaises(ProfileError):
                validate_profiles([bad])
        original=deepcopy(good)
        self.assertEqual(validate_profiles([good]),[original])
        self.assertEqual(good,original)

    def test_profile_count_boundary(self):
        profiles=[make(i,"Профиль "+str(i)) for i in range(MAX_PROFILES)]
        self.assertEqual(len(validate_profiles(profiles)),MAX_PROFILES)
        with self.assertRaisesRegex(ProfileError,"15"):
            validate_profiles([*profiles,make(MAX_PROFILES,"Дополнительный")])
        self.assertEqual(validate_profiles([]),[])
        for bad in (None, {}, "[]"):
            with self.subTest(bad=bad),self.assertRaises(ProfileError):
                validate_profiles(bad)

    def test_canonical_profile_replays_screening_without_note_read(self):
        profile=make(1,"Вывески",{"city":"MOSKVA","query":"Straße","website":"present"})
        rows=[{"id":"1","company":"Team STRASSE","city":"Moskva","website":"готовится","status":"new"},
              {"id":"2","company":"Team STRASSE","city":"Moskva","website":"","status":"ready"}]
        out=screen_preview(rows,profile["rules"])
        self.assertEqual((out["total"],out["rows"][0]["id"]),(1,"1"))


if __name__ == "__main__":
    unittest.main()
