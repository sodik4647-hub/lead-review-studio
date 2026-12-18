"""Real, local HTTP preview contracts against synthetic workspaces."""
import csv
from io import StringIO
import unittest

from support import LocalAppTestCase


class ScreeningHTTPTests(LocalAppTestCase):
    def make_rows(self, count):
        text = StringIO(newline="")
        writer = csv.writer(text)
        writer.writerow(["company","city","website","status","note"])
        for i in range(count):
            writer.writerow([f"Café {i}", "Йошкар-Ола" if i % 2 == 0 else "Казань",
                             "" if i % 5 == 0 else f"https://workshop.example.invalid/{i}",
                             "ready" if i % 3 == 0 else "new", f"hidden synthetic note {i}"])
        return text.getvalue()

    def preview(self, revision, rules, **options):
        return self.app.json_call("POST","/api/screening/preview",{"revision":revision,"rules":rules,**options})

    def assert_no_changes(self,state,snapshot,history):
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.data_path.read_bytes(),snapshot)
        self.assertEqual(self.app.json_call("GET","/api/history"),(200,history))

    def test_preview_count_reasons_no_notes_or_writes(self):
        amount=240
        code,imported=self.imported(self.make_rows(amount))
        self.assertEqual((code,imported["revision"]),(200,1))
        state=self.state()
        saved=self.app.data_path.read_bytes()
        code,history=self.app.json_call("GET","/api/history")
        self.assertEqual(code,200)
        code,all_matches=self.preview(1,{})
        self.assertEqual((code,all_matches["revision"]),(200,1))
        preview=all_matches["preview"]
        self.assertEqual((preview["total"],preview["limit"],len(preview["rows"])),(240,20,20))
        code,filtered=self.preview(1,{
            "city":"йошкар-ола","status":"ready","website":"absent", "query":"CAFE\u0301"
        },limit=3)
        self.assertEqual((code,filtered["revision"]),(200,1))
        preview=filtered["preview"]
        self.assertEqual((preview["total"],preview["limit"],len(preview["rows"])),(8,3,3))
        self.assertEqual([x["company"] for x in preview["rows"]],["Café 0","Café 30","Café 60"])
        for row in preview["rows"]:
            self.assertEqual(set(row),{"id","company","city","website","status","reasons"})
            self.assertEqual(row["reasons"],[
                "Совпадает город","Совпадает статус","Поле сайта пустое","Фраза найдена в названии",
            ])
        code,note=self.preview(1,{"query":"hidden synthetic note 0"})
        self.assertEqual((code,note["preview"]["total"]),(200,0))
        self.assert_no_changes(state,saved,history)

    def test_stale_boundary_and_invalid_rule_are_read_only(self):
        code,state=self.imported(self.make_rows(2))
        self.assertEqual(code,200)
        code,edited=self.edited(state,state["items"][0],status="ready",note="fixture change")
        self.assertEqual((code,edited["revision"]),(200,2))
        saved=self.app.data_path.read_bytes()
        code,history=self.app.json_call("GET","/api/history")
        self.assertEqual(code,200)
        for revision,rules,options,expected in [
            (1,{"status":"ready"},{},409), (2,{"city":"Казань"},{"limit":51},400),
            (2,{"tag":"new"},{},400), (2,{},{"limit":True},400),
        ]:
            with self.subTest(revision=revision,rules=rules,options=options):
                code,result=self.preview(revision,rules,**options)
                self.assertEqual(code,expected)
                self.assertEqual(set(result),{"error"})
                self.assert_no_changes(edited,saved,history)


if __name__ == "__main__":
    unittest.main()
