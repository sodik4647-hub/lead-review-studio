"""Backup inspection is a local read-only comparison, never a restore operation."""
import http.client
import json
from pathlib import Path
import tempfile
import unittest

from state_store import WorkspaceFormatError, decode_workspace
from support import FIXTURE, LocalAppTestCase, LOOPBACK, ManagedServer


def as_bytes(value):
    return json.dumps(value,ensure_ascii=False).encode("utf-8")


class BackupDecoderTests(unittest.TestCase):
    def test_v1_legacy_defaults_and_bom(self):
        old = {"version":1,"items":[]}
        normalized = {"version":1,"revision":0,"items":[],"history":[]}
        self.assertEqual(decode_workspace("\ufeff"+json.dumps(old)),normalized)
        self.assertEqual(decode_workspace(as_bytes(old)),normalized)

    def test_synthetic_invalid_copies(self):
        malformed = [
            b'{"version":1,"version":1,"items":[]}', b'{"version":1,"items":[],"revision":NaN}',
            b'\xff\xfe', b'{"version":2,"items":[]}', b'{"version":1,"items":[],"revision":true}',
            b'{"version":1,"items":{},"workspace_id":"demo"}', b'{"version":1,"items":[],"history":[{}]}',
            b'{"version":1,"items":[],"path":"ordinary-filename.json"}',
        ]
        for data in malformed:
            with self.subTest(data=data), self.assertRaises(WorkspaceFormatError):
                decode_workspace(data)


class BackupReadOnlyHTTPTests(LocalAppTestCase):
    def inspect(self, data, revision, content_type="application/json"):
        client = http.client.HTTPConnection(LOOPBACK,self.app.port,timeout=4)
        try:
            client.request("POST",f"/api/backup/inspect?revision={revision}",body=data,
                           headers={"Origin":self.app.url,"Content-Type":content_type})
            response = client.getresponse()
            return response.status,json.loads(response.read())
        finally:
            client.close()

    def backup(self, app=None):
        code,headers,raw=(app or self.app).request("GET","/api/backup")
        self.assertEqual(code,200)
        self.assertTrue(headers["content-type"].startswith("application/json"))
        self.assertIn('attachment; filename="lead-review-workspace.json"',headers["content-disposition"])
        return raw

    def test_new_backup_exact_backup_older_same_workspace_and_legacy_hint(self):
        code,state=self.imported(FIXTURE)
        self.assertEqual(code,200)
        earlier=self.backup()
        earlier_parsed=json.loads(earlier)
        marker="Содержимое заметки уходит только в полную копию, не в проверку."
        code,active=self.edited(state,state["items"][0],status="ready",note=marker)
        self.assertEqual((code,active["revision"]),(200,2))
        source=self.app.data_path.read_bytes()
        new=self.backup()
        parsed=json.loads(new)
        self.assertEqual(parsed,json.loads(source))
        self.assertEqual(parsed["workspace_id"],earlier_parsed["workspace_id"])
        self.assertEqual(parsed["items"][0]["note"],marker)

        code,result=self.inspect(new,2)
        self.assertEqual((code,result["revision"]),(200,2))
        self.assertEqual(result["backup"],{
            "version":1,"revision":2,"total":3,"historyCount":1,"profileCount":0,
            "statusCounts":{"new":2,"review":0,"ready":1,"skipped":0},
            "sameWorkspace":True,"sameSnapshot":True,
        })
        text=json.dumps(result,ensure_ascii=False)
        self.assertNotIn(marker,text)
        self.assertNotIn(parsed["workspace_id"],text)
        self.assertNotIn(parsed["items"][0]["company"],text)

        code,result=self.inspect(earlier,2)
        self.assertEqual((code,result["backup"]["revision"],result["backup"]["historyCount"]),(200,1,0))
        self.assertIs(result["backup"]["sameWorkspace"],True)
        self.assertIsNot(result["backup"]["sameSnapshot"],True)

        legacy=as_bytes({"version":1,"items":earlier_parsed["items"]})
        code,result=self.inspect(legacy,2)
        self.assertEqual((code,result["backup"]["revision"],result["backup"]["historyCount"]),(200,0,0))
        self.assertIsNone(result["backup"]["sameWorkspace"])
        self.assertFalse(result["backup"]["sameSnapshot"])
        self.assertEqual(self.state(),active)
        self.assertEqual(self.app.data_path.read_bytes(),source)

    def test_other_workspace_invalid_and_stale_all_leave_source_unchanged(self):
        code,active=self.imported(FIXTURE)
        self.assertEqual(code,200)
        source=self.app.data_path.read_bytes()
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        other=ManagedServer(Path(temp.name)).start()
        self.addCleanup(other.stop)
        code, _=other.json_call("POST","/api/import",{"revision":0,"csv":FIXTURE})
        self.assertEqual(code,200)
        foreign=self.backup(other)
        code,response=self.inspect(foreign,1)
        self.assertEqual(code,200)
        self.assertEqual(response["backup"]["total"],3)
        self.assertFalse(response["backup"]["sameWorkspace"])
        self.assertFalse(response["backup"]["sameSnapshot"])

        for raw,revision,mime,expected in [
            (foreign,0,"application/json",409),
            (b'{"version":99,"items":[]}',1,"application/json",400),
            (b'{"path":"ordinary-filename.json"}',1,"application/json",400),
            (b'"ordinary-filename.json"',1,"application/json",400),
            (foreign,1,"text/plain",415),
        ]:
            with self.subTest(revision=revision,mime=mime,expected=expected):
                code,result=self.inspect(raw,revision,mime)
                self.assertEqual(code,expected)
                self.assertEqual(set(result),{"error"})
                self.assertEqual(self.state(),{"revision":1,"items":active["items"]})
                self.assertEqual(self.app.data_path.read_bytes(),source)

    def test_empty_backups_and_inspection_do_not_create_workspace(self):
        self.assertFalse(self.app.data_path.exists())
        raw=self.backup()
        self.assertEqual(json.loads(raw),{"version":1,"revision":0,"items":[],"history":[]})
        code,result=self.inspect(raw,0)
        self.assertEqual((code,result["backup"]["sameWorkspace"],result["backup"]["sameSnapshot"]),(200,None,True))
        self.assertFalse(self.app.data_path.exists())


if __name__ == "__main__":
    unittest.main()
