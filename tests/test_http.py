"""Exercise the normal UI contract through the real loopback server process."""

import csv
import io
import re
import subprocess
import sys
import tempfile
import unittest

from support import FIXTURE, KITE, MARE, NAMI, ROOT, LocalAppTestCase, ManagedServer, csv_text


class HTTPAcceptance(LocalAppTestCase):
    def test_import_deduplicates_names_and_preserves_edits(self):
        blank = self.state()
        self.assertEqual(blank["items"], [])
        code, batch = self.imported()
        self.assertEqual(code, 200, batch)
        self.assertEqual(batch["report"], {"added": 3, "duplicates": 1})
        self.assertGreater(batch["revision"], blank["revision"])
        self.assertCountEqual([tuple(row[key] for key in ("company", "city", "website")) for row in batch["items"]], [KITE, NAMI, MARE])
        self.assertEqual(len({entry["id"] for entry in batch["items"]}), 3)
        kite = next(item for item in batch["items"] if item["company"] == KITE[0])
        code, changed = self.edited(batch, kite)
        self.assertEqual(code, 200, changed)
        code, duplicates = self.imported()
        self.assertEqual(code, 200, duplicates)
        self.assertEqual(duplicates["report"], {"added": 0, "duplicates": 4})
        self.assertEqual(duplicates["items"], changed["items"])
        updated = next(item for item in duplicates["items"] if item["id"] == kite["id"])
        self.assertEqual((updated["status"], updated["note"]), ("ready", "Согласовали уточнить меню\nдо пятницы."))

    def test_damaged_csv_does_not_partial_merge(self):
        self.assertEqual(self.imported()[0], 200)
        before = self.state()
        invalid = [
            csv_text(("Потенциально новая компания", "Брянск", ""), ("", "Лиссабон", "")),
            csv_text() + '"Данные оборвались,Пермь,\n',
        ]
        for sample in invalid:
            with self.subTest(sample=sample):
                code, result = self.imported(sample)
                self.assertEqual(code, 400, result)
                self.assertRegex(result["error"], re.compile(r"[А-Яа-яЁё]"))
                self.assertEqual(self.state(), before)

    def test_preview_has_counts_and_does_not_persist(self):
        before = self.state()
        code, result = self.app.json_call("POST", "/api/preview", {"revision": before["revision"], "csv": FIXTURE})
        self.assertEqual(code, 200, result)
        self.assertEqual(result["revision"], before["revision"])
        self.assertEqual({key: result["preview"][key] for key in ("total", "added", "duplicates")}, {
            "total": 4, "added": 3, "duplicates": 1,
        })
        self.assertEqual(self.state(), before)
        self.assertFalse(self.app.data_path.exists())

    def test_capacity_boundary_keeps_the_complete_5000_company_list(self):
        capacity = 5000
        batch = csv_text(*((f"Учебная организация {i:04d}", "Условный город", "") for i in range(capacity)))
        code, imported = self.imported(batch)
        self.assertEqual(code, 200, imported if code != 200 else "")
        self.assertEqual(imported["report"], {"added": capacity, "duplicates": 0})
        self.assertEqual(len(imported["items"]), capacity)
        code, extra = self.imported(csv_text(("Ещё одна компания", "Условный город", "")))
        self.assertEqual(code, 400, extra)
        self.assertIn("5000", extra["error"].replace(" ", ""))
        state = self.state()
        self.assertEqual(state["revision"], imported["revision"])
        self.assertEqual(state["items"], imported["items"])

    def test_two_editors_resolve_stale_revision_without_lost_notes(self):
        self.assertEqual(self.imported()[0], 200)
        left, right = self.state(), self.state()
        first = left["items"][0]
        self.assertEqual(left, right)
        code, accepted = self.edited(left, first, status="review", note="Сначала проверить меню")
        self.assertEqual(code, 200, accepted)
        self.assertGreater(accepted["revision"], right["revision"])
        code, rejected = self.edited(right, first, status="skipped", note="Параллельное изменение")
        self.assertEqual(code, 409, rejected)
        self.assertIsInstance(rejected["error"], str)
        code, stale_import = self.imported(csv_text(("Мастерская облаков", "Омск", "")), right["revision"])
        self.assertEqual(code, 409, stale_import)
        self.assertEqual(self.state(), accepted)
        code, recovered = self.edited(self.state(), first, status="ready", note="Проверено обоими редакторами")
        self.assertEqual(code, 200, recovered)
        self.assertIn("Проверено обоими редакторами", {item["note"] for item in recovered["items"]})

    def test_real_process_restart_preserves_revision_and_notes(self):
        _, batch = self.imported()
        code, committed = self.edited(batch, batch["items"][0], status="skipped", note="Решение на следующую неделю")
        self.assertEqual(code, 200, committed)
        self.assertTrue(self.app.data_path.is_file())
        self.app.stop()
        self.app.start()
        self.assertEqual(self.state(), committed)
        self.assertEqual(self.imported()[1]["report"]["added"], 0)

    def test_second_launch_on_same_workspace_leaves_the_first_untouched(self):
        code, batch = self.imported()
        self.assertEqual(code, 200, batch)
        attempt = subprocess.run([sys.executable, "-u", str(ROOT / "server.py"), "--port", "0", "--data",
                                  str(self.app.data_path)], cwd=ROOT, capture_output=True, text=True, timeout=5)
        self.assertEqual(attempt.returncode, 1, (attempt.stdout, attempt.stderr))
        self.assertIn("уже открыт", attempt.stderr)
        self.assertEqual(self.state()["items"], batch["items"])

    def test_workspace_damaged_on_disk_is_not_replaced_by_startup(self):
        self.app.stop()
        interrupted_document = b'{"version":1,"revision":1,"items":['
        self.app.data_path.write_bytes(interrupted_document)
        attempt = subprocess.run([sys.executable, "-u", str(ROOT / "server.py"), "--port", "0", "--data",
                                  str(self.app.data_path)], cwd=ROOT, capture_output=True, text=True, timeout=5)
        self.assertEqual(attempt.returncode, 1, (attempt.stdout, attempt.stderr))
        self.assertIn("не был изменён", attempt.stderr)
        self.assertEqual(self.app.data_path.read_bytes(), interrupted_document)

    def test_exports_a_bullet_note_as_literal_spreadsheet_text(self):
        code, batch = self.imported()
        self.assertEqual(code, 200, batch)
        note = "- Уточнить цены в понедельник"
        code, saved = self.edited(batch, batch["items"][0], note=note)
        self.assertEqual(code, 200, saved)
        code, _, data = self.app.request("GET", "/api/export")
        self.assertEqual(code, 200)
        annotated = next(row for row in csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")) if row["note"])
        self.assertEqual(annotated["note"], "'" + note)
        self.assertEqual(self.state()["items"][0]["note"], note)

    def test_csv_export_download_and_reimports_into_independent_workspace(self):
        code, first = self.imported()
        self.assertEqual(code, 200, first)
        code, saved = self.edited(first, first["items"][0], note="Дизайн, цены и сроки\nНовое примечание")
        self.assertEqual(code, 200, saved)
        code, headers, data = self.app.request("GET", "/api/export")
        self.assertEqual(code, 200)
        self.assertIn("text/csv", headers["content-type"])
        self.assertIn("attachment", headers["content-disposition"].lower())
        raw_csv = data.decode("utf-8-sig")
        exported = list(csv.DictReader(io.StringIO(raw_csv, newline="")))
        self.assertEqual(len(exported), 3)
        self.assertEqual(set(exported[0]) & {"company", "city", "website", "status", "note"}, {"company", "city", "website", "status", "note"})
        self.assertTrue(any(row["status"] == "ready" and row["note"] == "Дизайн, цены и сроки\nНовое примечание" for row in exported))
        with tempfile.TemporaryDirectory(prefix="lead-review-reimport-") as second_workspace:
            target = ManagedServer(second_workspace)
            try:
                target.start()
                _, blank = target.json_call("GET", "/api/state")
                code, replay = target.json_call("POST", "/api/import", {"revision": blank["revision"], "csv": raw_csv})
                self.assertEqual(code, 200, replay)
                self.assertEqual(replay["report"], {"added": 3, "duplicates": 0})
                self.assertCountEqual([tuple(row[key] for key in ("company", "city", "website")) for row in replay["items"]], [KITE, NAMI, MARE])
                self.assertEqual(replay["items"], saved["items"])
            finally:
                target.stop()

    def test_web_shell_loads_with_explicit_same_origin_policy(self):
        status, headers, data = self.app.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        csp = {directive.strip() for directive in headers["content-security-policy"].split(";")}
        self.assertTrue({"default-src 'none'", "script-src 'self'", "style-src 'self'", "connect-src 'self'",
                         "form-action 'none'", "frame-ancestors 'none'"} <= csp, csp)
        self.assertNotIn("unsafe-inline", headers["content-security-policy"])
        self.assertNotIn("unsafe-eval", headers["content-security-policy"])
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["referrer-policy"], "no-referrer")
        self.assertIn(b'id="table-body"', data)
        self.assertIn(b'id="import-csv"', data)


if __name__ == "__main__":
    unittest.main()
