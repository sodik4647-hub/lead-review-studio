"""CSV subset acceptance: explicit choices, ordinary international text, no mutation."""
import csv
from io import StringIO
import json
import unittest

from support import LocalAppTestCase


def render_fixture(rows):
    buf=StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\r\n")
    writer.writerow(("company","city","website","status","note"))
    writer.writerows(rows)
    return buf.getvalue()


def read_csv(raw):
    return list(csv.DictReader(StringIO(raw.decode("utf-8-sig"),newline="")))


class SelectedExportDataTests(LocalAppTestCase):
    def selected(self, revision, ids):
        return self.app.request("POST","/api/export/selected",{"revision":revision,"ids":ids})

    def assert_snapshot_unchanged(self, state, original, history):
        self.assertEqual(self.state(),state)
        self.assertEqual(self.app.json_call("GET","/api/history"),(200,history))
        self.assertEqual(self.app.data_path.read_bytes(),original)

    def test_only_selected_in_workspace_order_status_note_and_encoding(self):
        rows=[
            ("陶芸, Arco","京都","https://arco.example.invalid/Sale?q=%2F#top","ready","旧メモ"),
            ("Скрытая строка","Москва","https://unselected.example.invalid","new","UNSELECTED_NOTE_MARKER"),
            ("Atelier الورد","دبي","https://atelier.example.invalid/catalog","new","تفاصيل"),
            ("＝Студия Май","Сочи","","skipped","  +123"),
        ]
        code,state=self.imported(render_fixture(rows))
        self.assertEqual(code,200)
        code,edited=self.edited(state,state["items"][0],status="review",note="第一行\nКупить, проверить\tв понедельник")
        self.assertEqual((code,edited["revision"]),(200,2))
        revision=edited["revision"]
        before=self.app.data_path.read_bytes()
        code,history=self.app.json_call("GET","/api/history")
        self.assertEqual(code,200)
        full_before=self.app.request("GET","/api/export")
        self.assertEqual(full_before[0],200)

        ids=[edited["items"][i]["id"] for i in [3,0,2]]
        code,headers,raw=self.selected(revision,ids)
        self.assertEqual(code,200)
        self.assertEqual(headers["content-type"],"text/csv; charset=utf-8")
        self.assertIn('filename="lead-review-selected.csv"',headers["content-disposition"])
        self.assertTrue(raw.startswith(b"\xef\xbb\xbfcompany,city,website,status,note\r\n"))
        selected=read_csv(raw)
        self.assertEqual([x["company"] for x in selected],["陶芸, Arco","Atelier الورد","'＝Студия Май"])
        self.assertEqual([x["status"] for x in selected],["review","new","skipped"])
        self.assertEqual(selected[0]["note"],edited["items"][0]["note"])
        self.assertEqual(selected[0]["website"],rows[0][2])
        self.assertEqual(selected[2]["note"],"'  +123")
        self.assertNotIn(b"UNSELECTED_NOTE_MARKER",raw)
        self.assertNotIn(b"unselected.example.invalid",raw)
        self.assertEqual(self.app.request("GET","/api/export")[2],full_before[2])
        self.assertEqual(len(read_csv(full_before[2])),4)
        self.assert_snapshot_unchanged(edited,before,history)

    def test_stale_missing_repeated_or_wrong_selection_does_not_fall_back(self):
        code,state=self.imported(render_fixture([
            ("Сова","Пермь","","new","fixture one"),("Atelier A","Oslo","","ready","fixture two"),
        ]))
        self.assertEqual(code,200)
        code,edited=self.edited(state,state["items"][0],status="review",note="new snapshot")
        self.assertEqual(code,200)
        revision=edited["revision"]
        aid,bid=[item["id"] for item in edited["items"]]
        before=self.app.data_path.read_bytes()
        code,history=self.app.json_call("GET","/api/history")
        self.assertEqual(code,200)
        for rev,ids,expected in [(revision-1,[aid,bid],409),(revision,[aid,aid],400),
                                  (revision,[aid,"nobody"],400),(revision,[],400),
                                  (revision,"not-an-id-list",400),(revision,None,400)]:
            with self.subTest(rev=rev,ids=ids):
                code,headers,raw=self.selected(rev,ids)
                self.assertEqual(code,expected)
                self.assertTrue(headers["content-type"].startswith("application/json"))
                self.assertNotIn("content-disposition",headers)
                self.assertEqual(set(json.loads(raw)),{"error"})
                self.assert_snapshot_unchanged(edited,before,history)

    def test_limit_exactly_250_with_a_single_unselected_row(self):
        rows=[(f"Demo {i:03d}","Aarhus","","ready",f"note {i}") for i in range(251)]
        code,saved=self.imported(render_fixture(rows))
        self.assertEqual(code,200)
        ids=[item["id"] for item in saved["items"]]
        snapshot=self.app.data_path.read_bytes()
        code,headers,raw=self.selected(1,list(reversed(ids[1:])))
        self.assertEqual(code,200)
        subset=read_csv(raw)
        self.assertEqual([x["company"] for x in subset],[x[0] for x in rows[1:]])
        self.assertEqual(len(subset),250)
        code,headers,raw=self.selected(1,ids)
        self.assertEqual(code,400)
        self.assertNotIn("content-disposition",headers)
        self.assertEqual(self.app.data_path.read_bytes(),snapshot)

    def test_empty_workspace_does_not_create_new_file_or_an_empty_attachment(self):
        self.assertFalse(self.app.data_path.exists())
        code,headers,raw=self.selected(0,[])
        self.assertEqual(code,400)
        self.assertNotIn("content-disposition",headers)
        self.assertEqual(set(json.loads(raw)),{"error"})
        self.assertFalse(self.app.data_path.exists())


if __name__ == "__main__":
    unittest.main()
