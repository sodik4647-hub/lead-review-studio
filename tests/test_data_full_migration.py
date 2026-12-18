"""Cross-feature recovery on a capacity-sized legacy workspace, synthetic only."""
from collections import Counter
import csv
import http.client
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from csv_tools import stable_id
from state_store import decode_workspace
from support import LOOPBACK, ManagedServer


def make_legacy(amount):
    names=["Студия Лён","Café Horizon","Ateliê Local","波デザイン","ورشة الفن","Studio Δ"]
    cities=["Йошкар-Ола","Düsseldorf","Porto","京都","الرياض","Αθήνα"]
    records=[]
    for i in range(amount):
        area=i % len(cities)
        records.append(dict(
            id=f"legacy-{i:04d}",company=names[area],city=cities[area],
            website=f"https://workshop.example.invalid/Portfolio/{i}?unit=%2F#start",
            status="review" if i % 4 == 0 else "new",
            note=f"Вымышленная заметка №{i}\nСводка; مرحبا • 京都",
        ))
    return {"version":1,"revision":42,"items":records}


def as_csv(items):
    output=StringIO(newline="")
    writer=csv.DictWriter(output,fieldnames=("company","city","website","status","note"),
                          extrasaction="ignore",lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(items)
    return "\ufeff"+output.getvalue()


def call_backup_inspect(app, revision, body):
    client=http.client.HTTPConnection(LOOPBACK,app.port,timeout=5)
    try:
        client.request("POST",f"/api/backup/inspect?revision={revision}",body=body,
                       headers={"Origin":app.url,"Content-Type":"application/json"})
        response=client.getresponse()
        return response.status,json.loads(response.read())
    finally:
        client.close()


class LegacyMigrationAcceptance(unittest.TestCase):
    def workspace(self, path, raw):
        path.mkdir()
        server=ManagedServer(path)
        server.data_path.write_bytes(raw)
        self.addCleanup(server.stop)
        return server.start()

    def test_capacity_legacy_migration_and_semantic_backup_restoration(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        legacy=make_legacy(5000)
        # Keep a distinct pre-upgrade file; none of the new workspace routes read arbitrary paths.
        handwritten=(json.dumps(legacy,ensure_ascii=False,indent=1)+"\n").encode("utf-8")
        original=base/"pre-upgrade.json"
        original.write_bytes(handwritten)
        app=self.workspace(base/"active",handwritten)
        code,baseline=app.json_call("GET","/api/state")
        self.assertEqual((code,baseline["revision"],baseline["items"]),(200,42,legacy["items"]))
        self.assertEqual(app.json_call("GET","/api/screening/profiles"),(200,{"revision":42,"profiles":[]}))
        self.assertEqual(app.json_call("GET","/api/history")[1]["entries"],[])
        code,_,old_download=app.request("GET","/api/backup")
        self.assertEqual(code,200)
        self.assertNotEqual(old_download,handwritten)
        self.assertEqual(decode_workspace(old_download),decode_workspace(handwritten))
        self.assertEqual(app.data_path.read_bytes(),handwritten)

        first, corrected=legacy["items"][:2]
        code,reviewed=app.json_call("PATCH","/api/item",{
            "revision":42,"id":first["id"],"status":"ready","note":"изменено после обновления\nשורה 2",
        })
        self.assertEqual((code,reviewed["revision"]),(200,43))
        code,adjusted=app.json_call("PATCH","/api/item/identity",{
            "revision":43,"id":corrected["id"],"company":"Café Horizon Annex","city":corrected["city"],
            "website":"https://workshop.example.invalid/Annex?unit=%2F",
        })
        self.assertEqual((code,adjusted["revision"]),(200,44))
        self.assertEqual(adjusted["items"][1]["note"],corrected["note"])
        self.assertEqual(adjusted["items"][1]["id"],corrected["id"])
        code,profiles=app.json_call("POST","/api/screening/profiles",{
            "revision":44,"name":"Продолжить проверку","rules":{"city":"Porto","query":"Ateliê"},
        })
        self.assertIn(code,(200,201))
        self.assertEqual(profiles["revision"],45)
        wanted=[legacy["items"][j]["id"] for j in (7,2,4)]
        plan={"revision":45,"ids":wanted,"status":"skipped"}
        code,prepared=app.json_call("POST","/api/batch/preview",plan)
        self.assertEqual((code,prepared["preview"]["changed"]),(200,3))
        code,batch=app.json_call("PATCH","/api/batch",plan|{"confirmation":prepared["confirmation"]})
        self.assertEqual((code,batch["revision"],len(batch["items"])),(200,46,5000))
        state={"revision":46,"items":batch["items"]}
        snapshot=app.data_path.read_bytes()
        doc=decode_workspace(snapshot)
        self.assertEqual((doc["version"],doc["revision"],len(doc["items"])),(1,46,5000))
        self.assertEqual(doc["source_keys"],{corrected["id"]:stable_id(corrected)})
        self.assertEqual(doc["profiles"],profiles["profiles"])
        self.assertEqual([x["id"] for x in doc["items"]],[x["id"] for x in legacy["items"]])
        self.assertEqual([x["action"] for x in doc["history"]],["review","correction","batch_status"])
        self.assertEqual([x["revision"] for x in doc["history"]],[43,44,46])
        self.assertRegex(doc["workspace_id"],r"^[a-f0-9]{32}$")

        code,repeated=app.json_call("POST","/api/import",{"revision":46,"csv":as_csv(legacy["items"])})
        self.assertEqual((code,repeated["revision"],repeated["report"]),
                         (200,46,{"added":0,"duplicates":5000}))
        self.assertEqual(app.data_path.read_bytes(),snapshot)
        self.assertEqual(original.read_bytes(),handwritten)
        code,_,selected=app.request("POST","/api/export/selected",{
            "revision":46,"ids":[legacy["items"][-1]["id"],first["id"]],
        })
        self.assertEqual(code,200)
        subset=list(csv.DictReader(StringIO(selected.decode("utf-8-sig"),newline="")))
        self.assertEqual([x["website"] for x in subset],[first["website"],legacy["items"][-1]["website"]])
        self.assertEqual(subset[0]["note"],"изменено после обновления\nשורה 2")

        code,_,fresh_download=app.request("GET","/api/backup")
        self.assertEqual((code,fresh_download),(200,snapshot))
        rearranged=json.dumps(doc,ensure_ascii=False,sort_keys=True,indent=1).encode("utf-8")
        self.assertNotEqual(rearranged,snapshot)
        code,inspection=call_backup_inspect(app,46,rearranged)
        self.assertEqual((code,inspection["revision"]),(200,46))
        counts=Counter(x["status"] for x in state["items"])
        self.assertEqual(inspection["backup"],{
            "version":1,"revision":46,"total":5000,"historyCount":3,"profileCount":1,
            "statusCounts":{label:counts[label] for label in ["new","review","ready","skipped"]},
            "sameWorkspace":True,"sameSnapshot":True,
        })
        self.assertEqual(app.data_path.read_bytes(),snapshot)

        restored=self.workspace(base/"restored",fresh_download)
        self.assertEqual(restored.json_call("GET","/api/state"),(200,state))
        self.assertEqual(restored.json_call("GET","/api/history")[1],app.json_call("GET","/api/history")[1])
        self.assertEqual(restored.json_call("GET","/api/screening/profiles"),(200,{
            "revision":46,"profiles":profiles["profiles"],
        }))
        self.assertEqual(restored.data_path.read_bytes(),snapshot)
        self.assertEqual(app.data_path.read_bytes(),snapshot)
        self.assertEqual(original.read_bytes(),handwritten)


if __name__ == "__main__":
    unittest.main()
