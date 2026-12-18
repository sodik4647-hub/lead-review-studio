from copy import deepcopy
import unittest

from screening import ScreenError, screen_preview

ITEMS = [
    dict(id="a",company="Café Nord",city="Нижний Новгород",website="https://cafe.example.invalid/menu",
         status="ready",note="hidden memo 00"),
    dict(id="b",company="Cafe\u0301  Bel",city="НИЖНИЙ  Новгород",website="",
         status="new",note="hidden memo 01 Nord"),
    dict(id="c",company="Atelier Straße",city="Москва",website="   ",status="ready",note="hidden memo 02"),
    dict(id="d",company="Studio Nord",city="Великий Новгород",website="договориться о сайте",
         status="ready",note="hidden memo 03"),
]


class ScreeningTests(unittest.TestCase):
    def assert_ids(self, rules, ids):
        result = screen_preview(ITEMS, rules)
        self.assertEqual([x["id"] for x in result["rows"]], ids)
        self.assertEqual(result["total"], len(ids))
        return result

    def test_exact_city_status_website_and_literal_query(self):
        result = self.assert_ids({"city":"нижний \tновгород", "status":"ready",
                                  "website":"present", "query":"CAFÉ  Nord"}, ["a"])
        self.assertEqual(result["rows"][0]["reasons"], [
            "Совпадает город","Совпадает статус","Поле сайта заполнено","Фраза найдена в названии",
        ])
        self.assert_ids({"city":"новгород"}, [])

    def test_search_nfc_casefold_and_whitespace(self):
        self.assert_ids({"query":"Cafe\u0301"}, ["a","b"])
        self.assert_ids({"query":"STRASSE"}, ["c"])
        self.assert_ids({"query":"CAFÉ bel"}, ["b"])

    def test_website_is_presence_not_validation(self):
        self.assert_ids({"website":"present"}, ["a","d"])
        self.assert_ids({"website":"absent"}, ["b","c"])
        rows=self.assert_ids({"query":"EXAMPLE.INVALID/menu"}, ["a"])["rows"]
        self.assertEqual(rows[0]["reasons"], ["Фраза найдена в поле сайта"])

    def test_reasons_no_query_or_notes_and_no_regex(self):
        self.assert_ids({"query":"hidden memo"}, [])
        self.assert_ids({"query":"Nord Нижний"}, [])
        self.assert_ids({"query":"Caf.*"}, [])
        self.assert_ids({"query":"("}, [])
        rows=self.assert_ids({"query":"Новгород"}, ["a","b","d"])["rows"]
        self.assertTrue(all(x["reasons"] == ["Фраза найдена в городе"] for x in rows))
        self.assertEqual(set(rows[0]), {"id","company","city","website","status","reasons"})

    def test_empty_rules_and_invalid_rules(self):
        self.assertTrue(all(not row["reasons"] for row in self.assert_ids({}, ["a","b","c","d"])["rows"]))
        self.assert_ids(dict(city=" ",status="",query=" ",website=""), ["a","b","c","d"])
        for invalid in (
            [], None, {"owner":"x"}, {"city":["Oslo"]}, {"status":"done"}, {"website":"real"},
            {"query":"x"*121}, {"query":"\ud800"}, {"city":"x\x00y"}, {"limit":1},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ScreenError):
                screen_preview(ITEMS, invalid)
        for limit in [True, 1.0, 0, 51, None, "20"]:
            with self.subTest(limit=limit), self.assertRaises(ScreenError):
                screen_preview(ITEMS, {}, limit=limit)

    def test_count_exact_and_materialization_bounded(self):
        items=({"id":str(i),"company":"Company","city":"Oslo","website":"",
                "status":"ready","note":"not returned"} for i in range(5000))
        result=screen_preview(items, {"status":"ready"}, limit=50)
        self.assertEqual((result["total"],result["limit"],len(result["rows"])), (5000,50,50))
        self.assertEqual([x["id"] for x in result["rows"]], [str(i) for i in range(50)])

    def test_read_only_and_result_not_linked_to_input(self):
        original=deepcopy(ITEMS)
        result=screen_preview(ITEMS, {"website":"any"}, limit=1)
        result["rows"][0]["company"]="other"
        self.assertEqual(ITEMS, original)
        self.assertEqual(screen_preview([],{}),{"total":0,"rows":[],"limit":20})


if __name__ == "__main__":
    unittest.main()
