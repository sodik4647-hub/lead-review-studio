"""Lossless version-1 JSON restoration contrasted with spreadsheet-safe CSV."""
import csv
from io import StringIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from csv_tools import MAX_COMPANY, MAX_NOTE, MAX_WEBSITE, parse_csv
from support import ManagedServer, ROOT


def make_csv(rows):
    io = StringIO(newline="")
    writer = csv.writer(io, lineterminator="\r\n")
    writer.writerow(["company","city","website","status","note"])
    writer.writerows(rows)
    return io.getvalue()


class WorkspaceSnapshotAcceptance(unittest.TestCase):
    def make_workspace(self, path, *, snapshot=None):
        path.mkdir()
        if snapshot:
            shutil.copyfile(snapshot, path/"workspace.json")
        server=ManagedServer(path).start()
        self.addCleanup(server.stop)
        return server

    def test_exact_restore_of_guarded_values_and_revisions(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base=Path(temp.name)
        first=self.make_workspace(base/"source")
        company="=" + "а"*(MAX_COMPANY-1)
        website="=" + "b"*(MAX_WEBSITE-1)
        note="=" + "🌱"*(MAX_NOTE-1)
        code, result=first.json_call("POST","/api/import",{"revision":0,"csv":make_csv([
            (company, "Tromsø", website, "review", "note"),
            ("Météo", "Tromsø", "", "skipped", "'=intentional apostrophe"),
        ])})
        self.assertEqual((code,result["revision"],result["report"]["added"]),(200,1,2))
        item=result["items"][0]
        code, expected=first.json_call("PATCH","/api/item",{
            "revision":1,"id":item["id"],"status":"ready","note":note
        })
        self.assertEqual((code,expected["revision"]),(200,2))
        self.assertEqual(expected["items"][0]["note"],note)
        raw_before=first.data_path.read_bytes()
        history_code, before_history=first.json_call("GET","/api/history")
        self.assertEqual((history_code,before_history["total"]),(200,1))
        document=json.loads(raw_before)
        workspace_id=document.get("workspace_id")
        self.assertIsInstance(workspace_id,str)
        self.assertRegex(workspace_id,r"^[0-9a-f]{32}$")
        self.assertEqual(document,{"version":1,**expected,"history":before_history["entries"],
                                   "workspace_id":workspace_id})

        code, _, data=first.request("GET","/api/export")
        self.assertEqual(code,200)
        # Exports prioritize safety, not a byte-for-byte JSON backup. At a
        # field length cap guard apostrophes make some cells one character longer.
        table=list(csv.reader(StringIO(data.decode("utf-8-sig"),newline="")))
        self.assertEqual(table[1],["'"+company,"Tromsø","'"+website,"ready","'"+note])
        self.assertEqual(table[2][4],"'=intentional apostrophe")
        with self.assertRaisesRegex(ValueError, "максимум 200"):
            parse_csv(data.decode("utf-8"))

        second=self.make_workspace(base/"restored",snapshot=first.data_path)
        self.assertEqual(second.json_call("GET","/api/state"),(200,expected))
        self.assertEqual(second.data_path.read_bytes(),raw_before)
        self.assertEqual(second.json_call("GET","/api/history"),(200,before_history))
        restored_id=expected["items"][0]["id"]
        code, amended=second.json_call("PATCH","/api/item",{
            "revision":2,"id":restored_id,"status":"skipped","note":"изменилось только в восстановленной копии"
        })
        self.assertEqual((code,amended["revision"],amended["items"][0]["id"]),(200,3,restored_id))
        self.assertEqual(first.data_path.read_bytes(),raw_before)
        self.assertEqual(first.json_call("GET","/api/state"),(200,expected))

    def test_newer_unknown_version_refused_without_data_write(self):
        with tempfile.TemporaryDirectory() as work:
            snapshot=Path(work)/"future.json"
            original=b'{"version":99,"revision":0,"items":[]}\n'
            snapshot.write_bytes(original)
            run=subprocess.run([sys.executable,"-B",str(ROOT/"server.py"),"--port","0","--data",str(snapshot)],
                               capture_output=True,text=True,timeout=10)
            self.assertEqual(run.returncode,1)
            self.assertNotIn("127.0.0.1",run.stdout)
            self.assertIn("не был изменён",run.stderr)
            self.assertEqual(snapshot.read_bytes(),original)


if __name__ == "__main__":
    unittest.main()
