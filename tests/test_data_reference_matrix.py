"""Independent, deterministic CSV merge/export oracle for ordinary local data."""
import codecs
import csv
from dataclasses import dataclass
from io import StringIO
from itertools import product
from pathlib import Path
import random
import re
import tempfile
import unicodedata
import unittest

from state_store import InputError, StateStore

FIELDS = ("company","city","website","status","note")
VERNACULAR_FIELDS = ("Компания","Город","Веб-сайт","Статус","Заметка")
LANGUAGE_GROUPS = (
    ("fr","Café Horizon","CAFE\u0301 Horizon","Lyon","LYON"),
    ("de","Atelier Straße","ATELIER STRASSE","Köln","KO\u0308LN"),
    ("ru","Йод и Лён","И\u0306ОД И ЛЕ\u0308Н","Йошкар-Ола","И\u0306ОШКАР-ОЛА"),
    ("el","Σχολή Δέλτα","ΣΧΟΛΉ ΔΈΛΤΑ","Αθήνα","ΑΘΗ\u0301ΝΑ"),
    ("ja","ガラス工房","カ\u3099ラス工房","京都","京都"),
    ("ar","آفاق للأثاث","ا\u0653فاق للأثاث","القاهرة","القاهرة"),
    ("hi","क़लम कार्यशाला","क\u093cलम कार्यशाला","दिल्ली","दिल्ली"),
    ("tr","İzmir Atölye","I\u0307ZMIR ATÖLYE","İzmir","I\u0307ZMIR"),
)


@dataclass(frozen=True)
class Record:
    # Each equality class is assigned by the fixture authors, not the production
    # ID/key function. This independent key is the oracle for merge semantics.
    group: str
    company: str
    city: str
    website: str
    status: str
    note: str

    def cells(self):
        return tuple(getattr(self,key) for key in FIELDS)

    def shown(self):
        cells=dict(zip(FIELDS,self.cells()))
        for key in ("company","city","website"):
            cells[key]=unicodedata.normalize("NFC",cells[key]).strip()
        cells["note"]=re.sub(r"\r\n?", "\n",cells["note"])
        return cells


def records(seed):
    items=[]
    for group,company,equivalent,city,equiv_city in LANGUAGE_GROUPS:
        website=f"https://example.invalid/{group}/Path?source=%2F#start"
        items.append(Record(group,company,city,website,"ready",f'Caption "{group}", tab\t; line\r\n続き'))
        items.append(Record(group,"  "+equivalent+"  "," "+equiv_city+" ",website,"skipped",f"Duplicate {group},\nother"))
        # These are intentionally distinct; no URL decoding/redirect/branch guessing.
        items.append(Record(group+"-url",company,city,website.replace("%2F","/"),"new","Other literal URL"))
        items.append(Record(group+"-branch",company,city+" 2",website,"new","Distinct branch\nملاحظة"))
    # Default casefold does not make dotted Turkish İ equal to ASCII I.
    items.append(Record("tr-distinct","Izmir Atölye","İzmir","https://example.invalid/tr/Path?source=%2F#start",
                        "review","Distinct leading I"))
    items.append(Record("tr-dottedi","İZMİR ATÖLYE","İzmir","https://example.invalid/tr/Path?source=%2F#start",
                        "review","Distinct combining dot on internal I in default Unicode folding"))
    random.Random(seed).shuffle(items)
    return items


def csv_text(items, dialect, newline, bom, translated):
    f=StringIO(newline="")
    writer=csv.writer(f, delimiter=dialect,lineterminator=newline)
    writer.writerow(VERNACULAR_FIELDS if translated else FIELDS)
    writer.writerows(x.cells() for x in items)
    text=f.getvalue()
    if bom:
        text="\ufeff"+text
    # Deliberately split small byte chunks inside UTF-8 characters and CR/LF.
    # This models a decoder boundary; the app's CSV function takes complete text.
    decoder=codecs.getincrementaldecoder("utf-8")("strict")
    raw=text.encode("utf-8")
    decoded="".join(decoder.decode(raw[i:i + 7]) for i in range(0,len(raw),7))
    return decoded+decoder.decode(b"",final=True)


def plain(fields):
    return {key:fields[key] for key in FIELDS}


def export_rows(out):
    return list(csv.DictReader(StringIO(out.removeprefix("\ufeff"),newline="")))


class IndependentDataMatrix(unittest.TestCase):
    def assert_rows(self, current, expected, label):
        actual=[plain(x) for x in current]
        desired=list(expected.values())
        self.assertEqual(len(actual),len(desired),label)
        for i,(one,two) in enumerate(zip(actual,desired),start=1):
            self.assertEqual(one,two,f"{label} at first differing output row {i}")

    def test_merge_and_export_match_oracle_across_encodings(self):
        variants=list(product((",", ";", "\t"),("\n","\r\n"),(False,True),(False,True)))
        with tempfile.TemporaryDirectory() as work:
            for run,(dialect,newline,bom,translated) in enumerate(variants):
                with self.subTest(dialect=repr(dialect),newline=repr(newline),bom=bom,translated=translated):
                    label=f"dialect={dialect!r} newline={newline!r} bom={bom} translated={translated} seed={run}"
                    fixture=records(run)
                    groups={}
                    path=Path(work)/f"case-{run}.json"
                    with StateStore(path) as store:
                        rev=0
                        for batch in (fixture[:11],fixture[11:22],fixture[22:]):
                            duplicates=0
                            for row in batch:
                                if row.group in groups:
                                    duplicates+=1
                                else:
                                    groups[row.group]=row.shown()
                            result=store.import_csv(rev,csv_text(batch,dialect,newline,bom,translated))
                            added=len(batch)-duplicates
                            self.assertEqual(result["report"],{"added":added,"duplicates":duplicates},label)
                            rev+=int(bool(added))
                            self.assertEqual(result["revision"],rev,label)
                            self.assert_rows(result["items"],groups,label)
                        raw=path.read_bytes()
                        emitted=store.export()
                        self.assertTrue(emitted.startswith("\ufeffcompany,city,website,status,note\r\n"),label)
                        self.assertEqual(export_rows(emitted),list(groups.values()),label)
                        self.assertEqual(path.read_bytes(),raw,label)

                        # One normal row precedes a damaged last row: no partial merge.
                        candidate=Record("new after","Новый объект","Город","", "new","would add")
                        broken=csv_text([candidate],dialect,newline,bom,translated)+"OnlyOneField"+newline
                        with self.assertRaisesRegex(InputError,"Строка"):
                            store.import_csv(rev,broken)
                        self.assertEqual(path.read_bytes(),raw,label)
                        self.assert_rows(store.get()["items"],groups,label)

    def test_exact_oracle_for_current_original_and_intermediate_across_dialects(self):
        with tempfile.TemporaryDirectory() as work:
            for i,(dialect,language) in enumerate(product((",", ";", "\t"),LANGUAGE_GROUPS)):
                group,company,variant,city,variant_city=language
                with self.subTest(dialect=repr(dialect),language=group):
                    origin=Record("origin",company,city,"https://demo.example.invalid/Old?u=%2F","ready","fixture note")
                    alias=Record("origin",variant,variant_city,origin.website,"skipped","must not replace")
                    intermediate=Record("middle",company+" Annex",city,"https://demo.example.invalid/Middle","new","former but distinct")
                    current=Record("corrected",company+" Main",city,"https://demo.example.invalid/New?u=%2F","review","ignored by correction")
                    variant_url=Record("distinct-url",current.company,city,current.website.replace("%2F","/"),"new","not canonicalized")
                    path=Path(work)/f"alias-{i}.json"
                    with StateStore(path) as store:
                        first=store.import_csv(0,csv_text([origin],dialect,"\r\n",bool(i % 2),bool(i % 3)))
                        ident=first["items"][0]["id"]
                        for rev,card in [(1,intermediate),(2,current)]:
                            store.correct_identity(rev,ident,card.company,card.city,card.website)
                        active={**origin.shown(),"company":current.shown()["company"],"city":current.shown()["city"],
                                "website":current.website}
                        expected={"corrected":active}
                        baseline=path.read_bytes()
                        # Oracle treats only first source and current as aliases to the same card.
                        duplicate=store.import_csv(3,csv_text([alias,current,alias],dialect,"\n",True,True))
                        self.assertEqual(duplicate["report"],{"added":0,"duplicates":3})
                        self.assertEqual(path.read_bytes(),baseline)
                        self.assert_rows(duplicate["items"],expected,f"{group} original and current")
                        distinct=store.import_csv(3,csv_text([intermediate,variant_url],dialect,"\n",False,False))
                        expected["middle"]=intermediate.shown()
                        expected["distinct-url"]=variant_url.shown()
                        self.assertEqual(distinct["report"],{"added":2,"duplicates":0})
                        self.assert_rows(distinct["items"],expected,f"{group} intermediate and reserved URL")
                        self.assertEqual(distinct["items"][0]["id"],ident)
                        self.assertEqual(export_rows(store.export()),list(expected.values()))
                    with StateStore(path) as reopened:
                        self.assert_rows(reopened.get()["items"],expected,f"{group} JSON restart")
                        self.assertEqual(reopened.get()["revision"],4)

    def test_truncated_utf8_is_detected_by_codec_without_partial_delivery(self):
        payload="Какой город,京都,👩\n".encode("utf-8")
        cut=payload.rfind("👩".encode("utf-8"))+2
        decoder=codecs.getincrementaldecoder("utf-8")("strict")
        first=decoder.decode(payload[:cut],final=False)
        self.assertTrue(first.endswith("京都,"))
        with self.assertRaises(UnicodeDecodeError):
            decoder.decode(b"",final=True)
        recovered=codecs.getincrementaldecoder("utf-8")("strict")
        self.assertEqual(recovered.decode(payload[:cut],final=False)+recovered.decode(payload[cut:],final=True),
                         payload.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
