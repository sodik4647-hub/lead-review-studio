"""CSV shape acceptance through the real loopback API; entirely synthetic."""
import csv
from io import StringIO
from pathlib import Path
import tempfile
import unicodedata
import unittest

from support import ManagedServer

PROFILES = (
    ("Café Horizon", "Düsseldorf"),
    ("Берёзовая мастерская", "Йошкар-Ола"),
    ("波デザイン", "京都"),
    ("ورشة الفن", "الرياض"),
    ("Ateliê de Vidro", "Porto"),
    ("Studio Δ", "Αθήνα"),
)
STATUS = ("new", "review", "ready", "skipped")
HEAD = ("Компания", "Город", "Веб-сайт", "Статус", "Заметка", "Email")


def synthetic_rows(count):
    for i in range(count):
        company, city = PROFILES[i % len(PROFILES)]
        # Repeated company names and overlapping paths are intentional. Each
        # locale/site pair is distinct; same site in another city is a branch.
        website = f"https://workshop.example.invalid/Service/{i // len(PROFILES)}"
        note = f'{company}: «договориться»; пример #{i}\n日本語 — الحالة 👩‍💻'
        yield company, city, website, STATUS[i % len(STATUS)], note, "ignored@example.invalid"


def serialize(rows, *, delim=";", header=HEAD):
    stream = StringIO(newline="")
    writer = csv.writer(stream, delimiter=delim, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return "\ufeff" + stream.getvalue()


class CSVLocalIntegration(unittest.TestCase):
    def workspace(self, path):
        path.mkdir()
        server = ManagedServer(path).start()
        self.addCleanup(server.stop)  # registered before TemporaryDirectory cleanup
        return server

    def send_csv(self, server, rows, revision, endpoint="import"):
        return server.json_call("POST", "/api/" + endpoint, {"revision": revision, "csv": serialize(rows)})

    def test_exact_input_boundary_multilingual_export_and_repeat(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        first = self.workspace(base / "first")
        second = self.workspace(base / "second")
        rows = list(synthetic_rows(4800))
        duplicate_rows = [
            (unicodedata.normalize("NFD", name).upper(), "  "+city.upper()+"  ", site,
             "skipped", "не переносить поверх первого", email)
            for name, city, site, _, _, email in rows[:200]
        ]
        all_rows = rows + duplicate_rows

        code, result = self.send_csv(first, all_rows, 0, "preview")
        self.assertEqual(code, 200)
        self.assertEqual(result["revision"], 0)
        preview = result["preview"]
        self.assertEqual((preview["total"], len(preview["rows"]), preview["added"], preview["duplicates"]),
                         (5000, 8, 4800, 200))
        self.assertEqual(first.json_call("GET", "/api/state"), (200, {"revision":0, "items":[]}))
        self.assertFalse(first.data_path.exists())

        code, result = self.send_csv(first, all_rows, 0)
        self.assertEqual((code,result["revision"],result["report"]), (200,1,{"added":4800,"duplicates":200}))
        items = result["items"]
        self.assertEqual(len(items), 4800)
        self.assertEqual(len({item["id"] for item in items}), 4800)
        self.assertEqual([item["status"] for item in items], [row[3] for row in rows])
        self.assertEqual([item["note"] for item in items], [row[4] for row in rows])
        saved = first.data_path.read_bytes()
        self.assertNotIn(b"ignored@example.invalid", saved)

        code, duplicate = self.send_csv(first, all_rows, 1)
        self.assertEqual((code,duplicate["revision"],duplicate["report"]),
                         (200,1,{"added":0,"duplicates":5000}))
        self.assertEqual(first.data_path.read_bytes(), saved)

        code, headers, exported = first.request("GET", "/api/export")
        self.assertEqual(code, 200)
        self.assertEqual(headers["content-type"],"text/csv; charset=utf-8")
        self.assertTrue(exported.startswith(b"\xef\xbb\xbfcompany,city,website,status,note\r\n"))
        self.assertNotIn(b"ignored@example.invalid", exported)
        code, reimported = second.json_call(
            "POST", "/api/import", {"revision":0,"csv":exported.decode("utf-8")}
        )
        self.assertEqual((code,reimported["revision"],reimported["report"]),
                         (200,1,{"added":4800,"duplicates":0}))
        self.assertEqual(reimported["items"], items)

    def test_malformed_final_row_and_capacity_overflow_are_atomic(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        workspace = self.workspace(Path(temp.name) / "capacity")
        all_rows = list(synthetic_rows(5000))
        code, accepted = self.send_csv(workspace, all_rows, 0)
        self.assertEqual((code,accepted["revision"],accepted["report"]["added"]),(200,1,5000))
        before = workspace.data_path.read_bytes()
        overflow = (*all_rows[0][:2], "https://workshop.example.invalid/final",
                    "ready", "new row would exceed capacity", "ignored@example.invalid")
        for rows, reason in [
            ([overflow], "превысит предел"),
            ([*all_rows, all_rows[0]], "5000 записей"),
            ([*all_rows[:-2], overflow, (*overflow[:3],"bad",*overflow[4:])], "Статус"),
        ]:
            with self.subTest(reason=reason):
                code, error = self.send_csv(workspace, rows, 1)
                self.assertEqual(code, 400)
                self.assertIn(reason, error["error"])
                self.assertEqual(workspace.data_path.read_bytes(), before)
                self.assertEqual(workspace.json_call("GET","/api/state")[1]["revision"],1)


if __name__ == "__main__":
    unittest.main()
