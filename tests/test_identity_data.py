"""Data boundaries for operator corrections; no contacts and no network outside loopback."""
import csv
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from csv_tools import CSVError, identity, parse_csv, stable_id, validate_identity_fields
from state_store import WorkspaceFormatError, decode_workspace
from support import LocalAppTestCase, ManagedServer


def rows_csv(*rows):
    data=StringIO(newline="")
    writer=csv.writer(data,lineterminator="\r\n")
    writer.writerow(["company","city","website","status","note"])
    for row in rows:
        writer.writerow(row)
    return data.getvalue()


class IdentityPureTests(unittest.TestCase):
    def test_api_and_csv_share_same_normalization(self):
        company="  Cafe\u0301    Сова "
        city=" Йошкар-Ола "
        url=" https://demo.example.invalid/Path?u=%2F&x=%3F#Menu "
        manual=validate_identity_fields(company,city,url)
        self.assertEqual(manual,{"company":"Café    Сова","city":"Йошкар-Ола",
                                 "website":"https://demo.example.invalid/Path?u=%2F&x=%3F#Menu"})
        imported=parse_csv(rows_csv((company,city,url,"ready","fixture note")))[0]
        self.assertEqual({key:imported[key] for key in manual},manual)
        same=validate_identity_fields("CAFÉ СОВА","ЙОШКАР-ОЛА",url)
        self.assertEqual(identity(same),identity(manual))
        self.assertEqual(stable_id(same),imported["id"])
        other=validate_identity_fields(company,city,url.replace("%2F","/"))
        self.assertNotEqual(identity(manual),identity(other))

    def test_identity_validation_does_not_read_or_parse_websites(self):
        self.assertEqual(validate_identity_fields("ИП Звезда","Казань","домен уточняется /#")["website"],
                         "домен уточняется /#")
        for bad in [("Name","\u200b",""),("Name","Town","broken\nline"),(False,"Town",""),
                    ("Name","Town","x"*1025)]:
            with self.subTest(bad=bad), self.assertRaises(CSVError):
                validate_identity_fields(*bad)


class IdentityDataHTTPTests(LocalAppTestCase):
    @staticmethod
    def change(revision, ident, fields):
        return {"revision":revision,"id":ident,**dict(zip(("company","city","website"),fields))}

    @staticmethod
    def fields(item):
        return tuple(item[key] for key in ("company","city","website"))

    def correct(self, revision, ident, fields):
        return self.app.json_call("PATCH","/api/item/identity",self.change(revision,ident,fields))

    def test_previous_source_reserved_but_intermediate_identity_not_an_alias(self):
        original=("Café  Riva","Город","https://riva.example.invalid/Card?code=%2F#Hours")
        transition=("Café Riva Annex","Город","https://riva.example.invalid/Card?code=%2F")
        final=("Студия Рива","Крылов","https://riva.example.invalid/Correct?code=%2F&language=ru#Reserve")
        code, first=self.imported(rows_csv((*original,"ready","Сохранённая заметка строка 1\nстрока 2")))
        self.assertEqual((code,first["revision"]),(200,1))
        saved=first["items"][0]
        row_id=saved["id"]
        code, edited=self.correct(1,row_id,transition)
        self.assertEqual((code,edited["revision"]),(200,2))
        code, edited=self.correct(2,row_id,final)
        self.assertEqual((code,edited["revision"]),(200,3))
        self.assertEqual(self.fields(edited["items"][0]),final)
        self.assertEqual(tuple(edited["items"][0][k] for k in ("id","status","note")),
                         tuple(saved[k] for k in ("id","status","note")))
        checkpoint=self.app.data_path.read_bytes()
        doc=json.loads(checkpoint)
        self.assertEqual(doc["source_keys"],{row_id:stable_id(saved)})
        self.assertNotIn(original[2],json.dumps(doc["source_keys"],ensure_ascii=False))
        code,history=self.app.json_call("GET","/api/history?action=correction")
        self.assertEqual((code,history["total"]),(200,2))
        self.assertEqual([x["revision"] for x in history["entries"]],[3,2])
        for event in history["entries"]:
            self.assertEqual(set(event),{"revision","action","status","count","at"})
            self.assertEqual((event["action"],event["status"],event["count"]),("correction","ready",1))

        # In a recurring CSV an older export may use the denormalized original.
        legacy=("  CAFE\u0301  RIVA  "," ГОРОД ",original[2])
        code, repeated=self.imported(rows_csv((*legacy,"skipped","unsafe to overwrite"),
                                              (*final,"new","unsafe to overwrite")),revision=3)
        self.assertEqual((code,repeated["revision"],repeated["report"]),
                         (200,3,{"added":0,"duplicates":2}))
        self.assertEqual(self.app.data_path.read_bytes(),checkpoint)

        code,result=self.imported(rows_csv((*transition,"new","separate older version")),revision=3)
        self.assertEqual((code,result["revision"],result["report"]),(200,4,{"added":1,"duplicates":0}))
        self.assertNotEqual(result["items"][1]["id"],row_id)
        self.assertEqual(result["items"][1]["note"],"separate older version")
        self.assertEqual(result["items"][0],edited["items"][0])
        self.assertEqual(json.loads(self.app.data_path.read_bytes())["source_keys"],{row_id:stable_id(saved)})

    def test_refuse_current_collision_and_reserved_origin_with_no_partial_write(self):
        a=("Studio A","Kazan","https://a.example.invalid/Path?q=%2F#Top")
        b=("Studio B","Kazan","https://b.example.invalid/Path")
        ac=("Studio A Corrected","Kazan","https://a.example.invalid/Correct")
        code, imported=self.imported(rows_csv((*a,"ready","A note"),(*b,"review","B note")))
        self.assertEqual(code,200)
        aid,bid=[x["id"] for x in imported["items"]]
        code, active=self.correct(1,aid,ac)
        self.assertEqual((code,active["revision"]),(200,2))
        snapshot=self.app.data_path.read_bytes()
        older=(" STUDIO   A ","KAZAN",a[2])
        for target,revision,expected in [(older,2,400),(ac,2,400),((b[0],"",b[2]),2,400),
                                        (("new name","Kazan",b[2]),1,409)]:
            with self.subTest(target=target,revision=revision):
                code,result=self.correct(revision,bid,target)
                self.assertEqual(code,expected)
                self.assertEqual(set(result),{"error"})
                self.assertEqual(self.state(),active)
                self.assertEqual(self.app.data_path.read_bytes(),snapshot)

    def test_backup_copies_reserved_source_and_distinct_url_forms(self):
        a=("Name","Kazan","https://demo.example.invalid/old?q=%2F#top")
        a2=(a[0],a[1],"https://demo.example.invalid/Current?q=%2F#top")
        code,first=self.imported(rows_csv((*a,"ready","note lives here")))
        self.assertEqual(code,200)
        ident=first["items"][0]["id"]
        code,edited=self.correct(1,ident,a2)
        self.assertEqual(code,200)
        snap=self.app.request("GET","/api/backup")[2]
        doc=decode_workspace(snap)
        self.assertEqual(doc["source_keys"],{ident:stable_id(first["items"][0])})
        for sources in [{"f"*32: "f"*32}, {ident:"bad-fingerprint"}]:
            with self.subTest(sources=sources), self.assertRaises(WorkspaceFormatError):
                decode_workspace(json.dumps(doc|{"source_keys":sources}))

        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        backup=ManagedServer(Path(temp.name))
        self.addCleanup(backup.stop)
        backup.data_path.write_bytes(snap)
        backup.start()
        self.assertEqual(backup.json_call("GET","/api/state"),(200,edited))
        code,same=backup.json_call("POST","/api/import",{
            "revision":2,"csv":rows_csv((*a,"skipped","do not overwrite")),
        })
        self.assertEqual((code,same["report"],same["revision"]),(200,{"added":0,"duplicates":1},2))
        self.assertEqual(backup.data_path.read_bytes(),snap)
        different=(a2[0],a2[1],a2[2].replace("%2F","/"))
        code,new=backup.json_call("POST","/api/import",{
            "revision":2,"csv":rows_csv((*different,"new","URL is literal")),
        })
        self.assertEqual((code,new["report"]),(200,{"added":1,"duplicates":0}))
        self.assertEqual(self.state(),edited)


if __name__ == "__main__":
    unittest.main()
