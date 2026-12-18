from copy import deepcopy
import json
import unittest

from backup_validate import summarize_backup


def sample(workspace_id="a"*32, *, revision=8):
    result = {
        "version": 1, "revision":revision,
        "items": [
            {"id":"one","company":"Synthetic A","city":"Oslo","website":"https://a.example.invalid",
             "status":"new","note":"EXACT_NOTE_SHOULD_STAY_PRIVATE"},
            {"id":"two","company":"Synthetic B","city":"Tokyo","website":"","status":"new","note":"demo two"},
            {"id":"tri","company":"Synthetic C","city":"Tokyo","website":"","status":"ready","note":"demo three"},
        ],
        "history": [{
            "revision":revision,"at":"2026-03-04T11:00:00Z","action":"batch_status","status":"ready","count":1,
        }],
    }
    if workspace_id is not None:
        result["workspace_id"]=workspace_id
    return result


class BackupSummaryTests(unittest.TestCase):
    def test_exact_summary_only(self):
        candidate = sample()
        untouched = deepcopy(candidate)
        result = summarize_backup(candidate, deepcopy(candidate))
        self.assertEqual(result, {
            "version":1,"revision":8,"total":3,"historyCount":1,"profileCount":0,
            "statusCounts":{"new":2,"ready":1,"review":0,"skipped":0},
            "sameWorkspace":True,"sameSnapshot":True,
        })
        result["statusCounts"]["new"] = 9
        self.assertEqual(candidate, untouched)
        rendered = json.dumps(result,ensure_ascii=False)
        self.assertNotIn("EXACT_NOTE_SHOULD_STAY_PRIVATE",rendered)
        self.assertNotIn("Synthetic A",rendered)
        self.assertNotIn("https:",rendered)
        self.assertNotIn("a"*32,rendered)

    def test_changed_note_or_order_breaks_only_snapshot_match(self):
        a,b = sample(),sample()
        b["items"][0]["note"] += " changed"
        result = summarize_backup(a,b)
        self.assertTrue(result["sameWorkspace"])
        self.assertFalse(result["sameSnapshot"])
        b=sample()
        b["items"].reverse()
        self.assertFalse(summarize_backup(a,b)["sameSnapshot"])

    def test_workspace_identity_or_absence(self):
        a=sample(); b=sample(workspace_id="b"*32)
        self.assertIs(summarize_backup(a,b)["sameWorkspace"],False)
        self.assertIs(summarize_backup(a,b)["sameSnapshot"],False)
        for candidate,current in ((a,sample(None)),(sample(None),a),(sample(None),sample(None))):
            self.assertIsNone(summarize_backup(candidate,current)["sameWorkspace"])
        self.assertTrue(summarize_backup(sample(None),sample(None))["sameSnapshot"])

    def test_profile_count_only_and_profile_changing_snapshot(self):
        a,b = sample(), sample()
        a["profiles"] = [{"id":"0"*32,"name":"SECRET DEMO PROFILE","rules":{
            "city":"Unknown","status":"","website":"any","query":"DEMO PRIVATE RULE STRING",
        }}]
        result=summarize_backup(a,b)
        self.assertEqual(result["profileCount"],1)
        self.assertTrue(result["sameWorkspace"])
        self.assertFalse(result["sameSnapshot"])
        text=json.dumps(result)
        self.assertNotIn("SECRET DEMO PROFILE",text)
        self.assertNotIn("DEMO PRIVATE RULE STRING",text)

    def test_legacy_empty_snapshot_has_zero_for_every_status(self):
        candidate = {"version":1,"revision":0,"items":[],"history":[]}
        result = summarize_backup(candidate,candidate)
        self.assertEqual((result["total"],result["historyCount"],result["sameSnapshot"]),(0,0,True))
        self.assertEqual(set(result["statusCounts"]),{"new","ready","review","skipped"})
        self.assertFalse(any(result["statusCounts"].values()))


if __name__ == "__main__":
    unittest.main()
