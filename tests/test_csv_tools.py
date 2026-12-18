import csv
from io import StringIO
import unittest

from csv_tools import (
    CSVError, MAX_COMPANY, MAX_CSV_BYTES, MAX_NOTE, MAX_ROWS, export_csv,
    identity, parse_csv, stable_id, validate_note, validate_status,
)


class CSVImportTests(unittest.TestCase):
    def test_synthetic_normal(self):
        rows = parse_csv('company,city,website,status,note\nNorth,Test,https://example.invalid,ready,"Needs, review"\n')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "ready")
        self.assertEqual(rows[0]["note"], "Needs, review")
        self.assertRegex(rows[0]["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(rows[0]["id"], stable_id(rows[0]))

    def test_unicode_semicolon_aliases(self):
        first, second = parse_csv(
            '\ufeffВеб-сайт;Город;Название компании;Статус;Заметка\r\n'
            'https://example.invalid/A;Москва;" Роза; студия ";проверка;"строка 1\r\nстрока 2"\r\n'
            'https://example.invalid/A;МОСКВА;"РОЗА;   СТУДИЯ";;\r\n'
        )
        self.assertEqual(first["company"], "Роза; студия")
        self.assertEqual(first["note"], "строка 1\nстрока 2")
        self.assertEqual(first["status"], "review")
        self.assertEqual(second["status"], "new")
        self.assertEqual(first["id"], second["id"])  # both rows remain for atomic merge

    def test_stable_nfc_and_exact_url_path(self):
        a,b,c = parse_csv("company\tcity\turl\nCafe\u0301\tBern\thttps://example.invalid/X\nCAFÉ\tBERN\thttps://example.invalid/X\nCAFÉ\tBERN\thttps://example.invalid/x\n")
        self.assertEqual(identity(a), identity(b))
        self.assertNotEqual(a["id"], c["id"])

    def test_blank_website_and_ignored_optional_fields(self):
        [row] = parse_csv("CITY,Company,Unknown,Email\nAlpha,Studio,x,test@example.invalid\n")
        self.assertEqual(row["website"], "")
        self.assertEqual(row["note"], "")
        self.assertEqual(set(row), {"id","company","city","website","status","note"})

    def test_blank_lines(self):
        self.assertEqual(len(parse_csv("\n   \ncompany;city\n\nOne;Brussels\n   \n\n")), 1)

    def test_bad_shape(self):
        for text, word in [
            ("", "заголовки"), ("company,website\nOne,x\n", "заголовки"),
            ("company,city\n\n", "нет записей"),
            ("company,city,Компания\nOne,x,Two\n", "повторяющийся"),
            ("company,city,\nOne,x,\n", "пустое имя"),
            ("company,city\nOne,x\nBad\n", "Строка 3"),
            ("company,city\nOne,x,z\n", "полей"),
            ('company,city,note\nOne,x,"unfinished\n', "повреждённый"),
        ]:
            with self.subTest(text=text):
                with self.assertRaisesRegex(CSVError, word):
                    parse_csv(text)

    def test_blank_required_status_and_control(self):
        for text, word in [
            ("company,city\n ,City\n", "не могут быть пустыми"),
            ("company,city\nOne, \n", "не могут быть пустыми"),
            ("company,city\n\u200b,Город\n", "не могут быть пустыми"),
            ("company,city,status\nOne,City,sent\n", "Статус"),
            ("company,city\nOne,ci\x00ty\n", "управляющий"),
            (f"company,city\n{'x'*(MAX_COMPANY+1)},City\n", "максимум"),
            ("company,city\n\ud800,City\n", "UTF-8"),
        ]:
            with self.subTest(word=word):
                with self.assertRaisesRegex(CSVError, word):
                    parse_csv(text)

    def test_150_ordinary_records_per_delimiter_roundtrip(self):
        names = ["R&D, «Демо»", 'Café "Maré"', "Mäori", "京都ダンス", "ورشة الفن", "Δοκιμή"]
        statuses = ["new", "review", "ready", "skipped"]
        for delimiter in [",", ";", "\t"]:
            with self.subTest(delimiter=delimiter):
                input_text = StringIO(newline="")
                writer = csv.writer(input_text, delimiter=delimiter, lineterminator="\r\n")
                writer.writerow(["company","city","website","status","note"])
                expected = []
                for i in range(150):
                    company = names[i % len(names)]
                    # Quote/delimiter variants are text, not test input from contacts.
                    city = f'Город, "округ"; {i}'
                    website = f"https://workshop.example.invalid/{i}"
                    status = statuses[i % len(statuses)]
                    note = f'{company}\r\nКатегории:\tдизайн; выставка, проект {i}'
                    writer.writerow([company, city, website, status, note])
                    expected.append((company,city,website,status,note.replace("\r\n","\n")))
                items = parse_csv(input_text.getvalue())
                self.assertEqual([(x["company"],x["city"],x["website"],x["status"],x["note"]) for x in items],
                                 expected)
                self.assertEqual(parse_csv(export_csv(items)), items)

    def test_limit_counts_rows_and_utf8_bytes(self):
        self.assertEqual(len(parse_csv("company,city\n" + "One,City\n" * MAX_ROWS)), MAX_ROWS)
        with self.assertRaisesRegex(CSVError, "5000"):
            parse_csv("company,city\n" + "One,City\n" * (MAX_ROWS + 1))
        with self.assertRaisesRegex(CSVError, "4 МиБ"):
            parse_csv("company,city\n" + "я" * (MAX_CSV_BYTES // 2))

    def test_note_and_status_helpers(self):
        self.assertEqual(validate_note("  a\tb\r\nc\r"), "  a\tb\nc\n")
        self.assertEqual(validate_note("a"*MAX_NOTE), "a"*MAX_NOTE)
        for value in ("a"*(MAX_NOTE+1), "note\x00", None):
            with self.subTest(value=value), self.assertRaises(CSVError):
                validate_note(value)
        self.assertEqual(validate_status("review"), "review")
        self.assertEqual(validate_status("", importing=True), "new")
        with self.assertRaises(CSVError):
            validate_status("Review")


class CSVExportTests(unittest.TestCase):
    def test_roundtrip_ordinary_data(self):
        rows = parse_csv('company,city,website,note,status\n"Кафе, № 1",Город,example.invalid,"a\nb",skipped\n')
        exported = export_csv(rows)
        self.assertTrue(exported.startswith("\ufeffcompany,city,website,status,note\r\n"))
        self.assertEqual(parse_csv(exported), rows)

    def test_neutralization_preserves_text_as_text(self):
        rows = parse_csv('company,city,website,note\n=North,+Test,@Example,"  − test"\n')
        exported = export_csv(rows)
        raw = list(csv.reader(StringIO(exported.removeprefix("\ufeff"), newline="")))
        self.assertEqual(raw[1], ["'=North", "'+Test", "'@Example", "new", "'  − test"])
        self.assertEqual(parse_csv(exported)[0]["note"], "'  − test")

    def test_guard_after_whitespace_or_invisible_chars(self):
        for token in ("\tword", "\nword", "\ufeff=1+1", "  ＝1+1", "\u200f@word", "\xa0-word"):
            row = dict(company="One", city="Town", website="", status="new", note=token)
            out = export_csv([row]).removeprefix("\ufeff")
            self.assertEqual(list(csv.reader(StringIO(out)))[1][4], "'" + token)

    def test_empty_export_valid_csv_header(self):
        self.assertEqual(export_csv([]), "\ufeffcompany,city,website,status,note\r\n")


if __name__ == "__main__":
    unittest.main()
