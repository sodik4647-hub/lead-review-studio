"""Private workflow acceptance against the documented loopback batch/history API."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest

from support import ROOT, FIXTURE, LocalAppTestCase, ManagedServer, csv_text


class ReviewDataTests(LocalAppTestCase):
    def initial(self):
        code,state = self.imported(FIXTURE)
        self.assertEqual((code,state["revision"],len(state["items"])), (200,1,3))
        return state

    def preview(self, revision, ids, status):
        return self.app.json_call("POST","/api/batch/preview",
                                  {"revision":revision,"ids":ids,"status":status})

    def apply(self, revision, ids, status, confirmation):
        return self.app.json_call("PATCH","/api/batch",{
            "revision":revision,"ids":ids,"status":status,"confirmation":confirmation,
        })

    def history(self, query=""):
        code,page=self.app.json_call("GET","/api/history"+query)
        self.assertEqual(code,200)
        return page

    def assert_event(self, event, revision, action, status, count):
        self.assertEqual(set(event),{"revision","action","status","count","at"})
        self.assertEqual((event["revision"],event["action"],event["status"],event["count"]),
                         (revision,action,status,count))
        utc=datetime.fromisoformat(event["at"].replace("Z","+00:00"))
        self.assertEqual(utc.utcoffset(),timezone.utc.utcoffset(utc))

    def test_batch_set_not_order_and_only_changed_count(self):
        state=self.initial()
        a,b,c = [item["id"] for item in state["items"]]
        notes="синтетическая заметка только у Alpha; 📐"
        code, edited=self.edited(state,state["items"][0],status="ready",note=notes)
        self.assertEqual((code,edited["revision"]),(200,2))
        baseline=self.app.data_path.read_bytes()
        code, plan=self.preview(2,[c,a,b],"ready")
        self.assertEqual((code,plan["revision"]),(200,2))
        self.assertEqual(plan["preview"],dict(selected=3,changed=2,unchanged=1,status="ready"))
        self.assertEqual(self.app.data_path.read_bytes(),baseline)
        self.assertEqual(self.history()["total"],1)

        # The user selected C, A, B; the list re-render may present the same set
        # as A, B, C. Neither order may reorder the underlying workbook.
        code, applied=self.apply(2,[a,b,c],"ready",plan["confirmation"])
        self.assertEqual((code,applied["revision"],applied["batch"]),(200,3,plan["preview"]))
        self.assertEqual([x["id"] for x in applied["items"]],[a,b,c])
        self.assertEqual([x["status"] for x in applied["items"]],["ready"]*3)
        self.assertEqual(applied["items"][0]["note"],notes)
        self.assertEqual([x["note"] for x in applied["items"][1:]],["",""])
        history=self.history()
        self.assertEqual(history["total"],2)
        self.assert_event(history["entries"][0],3,"batch_status","ready",2)
        self.assert_event(history["entries"][1],2,"review","ready",1)
        log=json.dumps(history,ensure_ascii=False)
        self.assertNotIn(notes,log)
        for x in (a,b,c,*(item["company"] for item in applied["items"])):
            self.assertNotIn(x,log)

        checkpoint=self.app.data_path.read_bytes()
        code, plan=self.preview(3,[c,a,b],"ready")
        self.assertEqual((code,plan["preview"]["changed"]),(200,0))
        code,no_op=self.apply(3,[b,c,a],"ready",plan["confirmation"])
        self.assertEqual((code,no_op["revision"],no_op["batch"]["unchanged"]),(200,3,3))
        self.assertEqual(self.app.data_path.read_bytes(),checkpoint)
        self.assertEqual(self.history(),history)

    def test_stale_selection_no_partial_save(self):
        state=self.initial()
        first,second,third=state["items"]
        a,b,c=first["id"],second["id"],third["id"]
        code, old_plan=self.preview(1,[a,b],"ready")
        self.assertEqual(code,200)
        code, live=self.edited(state,third,status="review",note="Синтетическое действие второй вкладки.")
        self.assertEqual((code,live["revision"]),(200,2))
        snapshot=self.app.data_path.read_bytes()
        history=self.history()
        code, _=self.apply(1,[a,b],"ready",old_plan["confirmation"])
        self.assertEqual(code,409)
        self.assertEqual(self.app.data_path.read_bytes(),snapshot)
        self.assertEqual(self.history(),history)

        for selected in ([a,a], [a,"missing-card"], []):
            with self.subTest(selected=selected):
                code,_=self.preview(2,selected,"ready")
                self.assertEqual(code,400)
                self.assertEqual(self.app.data_path.read_bytes(),snapshot)
        code, new_plan=self.preview(2,[a,b],"ready")
        self.assertEqual(code,200)
        code,_=self.apply(2,[c,a],"skipped",new_plan["confirmation"])
        self.assertEqual(code,400)  # user changed the plan; re-preview required
        self.assertEqual(self.state(),live)
        self.assertEqual(self.app.data_path.read_bytes(),snapshot)
        self.assertEqual(self.history(),history)

    def test_history_capacity_paging_filters_and_restart(self):
        state=self.initial()
        a,b,_=state["items"]
        revision=state["revision"]
        for i in range(55):
            if i % 2:
                target="ready" if i % 4 == 1 else "skipped"
                code,plan=self.preview(revision,[b["id"]],target)
                self.assertEqual(code,200)
                code,saved=self.apply(revision,[b["id"]],target,plan["confirmation"])
            else:
                code,saved=self.app.json_call("PATCH","/api/item",{
                    "revision":revision,"id":a["id"],"status":"new","note":f"synthetic note {i}",
                })  # note-only events with no note value in history
            revision+=1
            self.assertEqual((code,saved["revision"]),(200,revision))
        newest=self.history("?limit=50")
        self.assertEqual((newest["revision"],newest["total"],newest["limit"],newest["offset"]),
                         (56,50,50,0))
        self.assertEqual([evt["revision"] for evt in newest["entries"]],list(range(56,6,-1)))
        self.assertFalse(any("synthetic note" in json.dumps(evt) for evt in newest["entries"]))
        reviews=self.history("?action=review&limit=10&offset=8")
        batches=self.history("?action=batch_status&limit=10&offset=8")
        for action,result in [("review",reviews),("batch_status",batches)]:
            self.assertEqual((result["total"],result["limit"],result["offset"]),(25,10,8))
            expected=[evt for evt in newest["entries"] if evt["action"]==action][8:18]
            self.assertEqual(result["entries"],expected)
        snap=self.app.data_path.read_bytes()
        persisted=json.loads(snap)
        self.assertEqual(len(persisted["history"]),50)
        self.assertEqual(set(persisted["history"][0]),{"revision","action","status","count","at"})
        self.assertNotIn("synthetic note",json.dumps(persisted["history"]))

        # Reading the last page must not append an event or make cleanup writes.
        self.assertEqual(self.history("?limit=20&offset=50")["entries"],[])
        self.assertEqual(self.app.data_path.read_bytes(),snap)
        self.app.stop()
        self.app.start()
        self.assertEqual(self.history("?limit=50"),newest)
        self.assertEqual(self.app.data_path.read_bytes(),snap)

    def test_preview_confirmation_expires_after_restart_without_changing_revision(self):
        state=self.initial()
        ids=[item["id"] for item in state["items"]][:2]
        code,plan=self.preview(1,ids,"ready")
        self.assertEqual(code,200)
        snap=self.app.data_path.read_bytes()
        self.app.stop()
        self.app.start()
        self.assertEqual(self.state()["revision"],1)
        code,_=self.apply(1,ids,"ready",plan["confirmation"])
        self.assertEqual(code,400)
        self.assertEqual(self.app.data_path.read_bytes(),snap)
        self.assertEqual(self.history()["total"],0)
        code,new_plan=self.preview(1,ids,"ready")
        self.assertEqual(code,200)
        code,saved=self.apply(1,ids,"ready",new_plan["confirmation"])
        self.assertEqual((code,saved["revision"]),(200,2))
        self.assertEqual(self.history()["total"],1)

    def test_inconsistent_history_snapshot_is_not_overwritten(self):
        baseline={"revision":4,"at":"2026-12-17T22:52:00Z","action":"review","status":"ready","count":1}
        bad_history=[
            [baseline | {"note":"лишнее поле"}], [baseline, baseline], [baseline | {"revision":5}],
            [baseline | {"count":2}], [baseline | {"at":"2026-08-99T09:00:00Z"}],
        ]
        with tempfile.TemporaryDirectory() as work:
            snapshot=Path(work)/"damaged-history.json"
            for damaged in bad_history:
                with self.subTest(damaged=damaged):
                    raw=json.dumps({"version":1,"revision":4,"items":[],"history":damaged},
                                   ensure_ascii=False).encode("utf-8")
                    snapshot.write_bytes(raw)
                    run=subprocess.run([sys.executable,"-B",str(ROOT/"server.py"),"--port","0","--data",str(snapshot)],
                                       capture_output=True,text=True,timeout=10)
                    self.assertEqual(run.returncode,1)
                    self.assertIn("не был изменён",run.stderr)
                    self.assertEqual(snapshot.read_bytes(),raw)

    def test_maximum_selection_then_one_more(self):
        rows=tuple(("Atelier "+str(i), "Riverton", "https://limit.example.invalid") for i in range(251))
        code,saved=self.imported(csv_text(*rows))
        self.assertEqual(code,200)
        ids=[x["id"] for x in saved["items"]]
        baseline=self.app.data_path.read_bytes()
        code,plan=self.preview(1,ids,"ready")
        self.assertEqual(code,400)
        self.assertEqual(self.app.data_path.read_bytes(),baseline)
        code,plan=self.preview(1,ids[:250],"ready")
        self.assertEqual((code,plan["preview"]["changed"]),(200,250))
        code,state=self.apply(1,list(reversed(ids[:250])),"ready",plan["confirmation"])
        self.assertEqual((code,state["revision"]),(200,2))
        self.assertEqual([x["status"] for x in state["items"]],["ready"]*250+["new"])
        self.assert_event(self.history()["entries"][0],2,"batch_status","ready",250)

    def test_history_migration_of_version_one_data_does_not_rewrite_on_read(self):
        original={
            "version":1,"revision":7,"items":[{
                "id":"legacy_id","company":"Demo l'ancien","city":"Porto",
                "website":"https://legacy.example.invalid","status":"review","note":"прежняя синтетическая заметка",
            }]
        }
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        server=ManagedServer(Path(temp.name))
        self.addCleanup(server.stop)
        initial=(json.dumps(original,ensure_ascii=False)+"\n").encode("utf-8")
        server.data_path.write_bytes(initial)
        server.start()
        self.assertEqual(server.json_call("GET","/api/state"),(200,{"revision":7,"items":original["items"]}))
        self.assertEqual(server.json_call("GET","/api/history")[1]["entries"],[])
        self.assertEqual(server.data_path.read_bytes(),initial)

        code,result=server.json_call("PATCH","/api/item",{
            "revision":7,"id":"legacy_id","status":"ready","note":original["items"][0]["note"],
        })
        self.assertEqual((code,result["revision"]),(200,8))
        migrated=json.loads(server.data_path.read_bytes())
        self.assertEqual(migrated["version"],1)
        self.assertEqual(migrated["items"][0]["note"],original["items"][0]["note"])
        self.assert_event(migrated["history"][0],8,"review","ready",1)
        self.assertNotIn(original["items"][0]["note"],json.dumps(migrated["history"],ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
