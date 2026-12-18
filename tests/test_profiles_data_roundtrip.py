"""Workspace roundtrip of validated rule-only profiles with exact rollback evidence."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from state_store import WorkspaceFormatError, decode_workspace
from support import FIXTURE, LocalAppTestCase, ManagedServer

PROFILE_URL = "/api/screening/profiles"


class ProfileWorkspaceTests(LocalAppTestCase):
    def create(self, revision, name, rules):
        return self.app.json_call("POST",PROFILE_URL,{"revision":revision,"name":name,"rules":rules})

    def test_limit_noop_and_rollback_preserve_leads_and_history(self):
        code,state=self.imported(FIXTURE)
        self.assertEqual(code,200)
        code,edited=self.edited(state,state["items"][0],status="ready",note="fixture label")
        self.assertEqual((code,edited["revision"]),(200,2))
        revision=edited["revision"]
        rules={"city":"  Казань  ","status":"ready","website":"any","query":"  тест "}
        first_name="CafÉ  Пульс"
        code,first=self.create(revision,first_name,rules)
        self.assertIn(code,(200,201))
        revision=first["revision"]
        profile=first["profile"]
        self.assertEqual(profile["name"],"CafÉ Пульс")
        self.assertEqual(profile["rules"],{"city":"Казань","status":"ready","website":"any","query":"тест"})
        backup_before_cap=self.app.request("GET","/api/backup")[2]
        before=self.app.data_path.read_bytes()
        code,_=self.create(revision,"cafe\u0301\tПУЛЬС",rules)
        self.assertEqual(code,400)
        self.assertEqual(self.app.data_path.read_bytes(),before)
        code,noop=self.app.json_call("PATCH",PROFILE_URL,{
            "revision":revision,"id":profile["id"],"name":"  CafE\u0301\tПульс  ",
        })
        self.assertEqual((code,noop["revision"]),(200,revision))
        self.assertEqual(self.app.data_path.read_bytes(),before)

        for i in range(14):
            code, saved=self.create(revision,"Профиль "+str(i),rules)
            self.assertIn(code,(200,201))
            revision+=1
            self.assertEqual(saved["revision"],revision)
        self.assertEqual(len(saved["profiles"]),15)
        self.assertTrue(all(x["rules"]==profile["rules"] for x in saved["profiles"]))
        capped=self.app.data_path.read_bytes()
        code,_=self.create(revision,"Профиль extra",rules)
        self.assertEqual(code,400)
        self.assertEqual(self.app.data_path.read_bytes(),capped)

        code,_=self.app.json_call("DELETE",PROFILE_URL,{"revision":revision-1,"id":profile["id"]})
        self.assertEqual(code,409)
        self.assertEqual(self.app.data_path.read_bytes(),capped)
        code,deleted=self.app.json_call("DELETE",PROFILE_URL,{"revision":revision,"id":profile["id"]})
        self.assertEqual((code,deleted["revision"],len(deleted["profiles"])),(200,revision+1,14))
        self.assertEqual([x["id"] for x in deleted["profiles"]],[x["id"] for x in saved["profiles"][1:]])
        self.assertEqual(self.state()["items"],edited["items"])
        code,history=self.app.json_call("GET","/api/history")
        self.assertEqual((code,history["total"],history["entries"][0]["revision"]),(200,1,2))
        disjoint=self.app.data_path.read_bytes()

        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        restored=ManagedServer(Path(temp.name))
        self.addCleanup(restored.stop)
        restored.data_path.write_bytes(backup_before_cap)
        restored.start()
        self.assertEqual(restored.json_call("GET",PROFILE_URL),(200,{
            "revision":first["revision"],"profiles":[profile],
        }))
        self.assertEqual(restored.json_call("GET","/api/state")[1]["items"],edited["items"])
        self.assertEqual(restored.data_path.read_bytes(),backup_before_cap)
        self.assertEqual(self.app.data_path.read_bytes(),disjoint)

    def test_loader_accepts_old_v1_but_rejects_noncanonical_profiles(self):
        old={"version":1,"revision":0,"items":[]}
        canonical=decode_workspace(json.dumps(old))
        self.assertNotIn("profiles",canonical)
        self.assertEqual(decode_workspace(json.dumps(old|{"profiles":[]})),canonical)
        prof={"id":"a"*32,"name":"Spring","rules":{"city":"","status":"","website":"any","query":""}}
        with_profiles=old|{"profiles":[prof]}
        saved=decode_workspace(json.dumps(with_profiles))
        self.assertEqual(saved["profiles"],[prof])
        for bad in ([prof, deepcopy(prof)],
                    [prof, prof|{"id":"b"*32,"name":"SPRING"}],
                    [prof|{"rules":{"website":"any"}}]):
            with self.subTest(bad=bad), self.assertRaises(WorkspaceFormatError):
                decode_workspace(json.dumps(old|{"profiles":bad}))


if __name__ == "__main__":
    unittest.main()
