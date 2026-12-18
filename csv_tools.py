"""CSV validation, stable identity, and spreadsheet-safe text export."""
from collections.abc import Iterable, Mapping
import csv
from hashlib import sha256
from io import StringIO
import json
import re
import unicodedata

MAX_ROWS = 5_000
MAX_CSV_BYTES = 4 * 1024 * 1024
MAX_NOTE = 1_000
MAX_COLUMNS = 64
MAX_COMPANY = 200
MAX_CITY = 160
MAX_WEBSITE = 1_024
STATUSES = frozenset({"new", "review", "ready", "skipped"})
FIELDS = ("company", "city", "website", "status", "note")
HEADERS = {
    "company": {"company", "organisation", "organization", "company name",
                "название", "компания", "организация", "название компании"},
    "city": {"city", "town", "locality", "город", "населенный пункт", "населённый пункт"},
    "website": {"website", "web site", "site", "url", "сайт", "веб сайт", "адрес сайта"},
    "status": {"status", "статус"},
    "note": {"note", "notes", "заметка", "примечание", "комментарий"},
}
ALIASES = {alias: field for field, names in HEADERS.items() for alias in names}
STATUS_ALIASES = dict(
    zip(("новый", "проверка", "готово", "пропущен"), ("new", "review", "ready", "skipped"))
)


class CSVError(ValueError):
    """Invalid input with a human-readable, non-data-bearing error."""


def _nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def _collapse(s: str) -> str:
    return " ".join(s.split())


def _visible(s: str) -> bool:
    # Preserve spacing/joiners within words, but require some actual name content.
    return any(not c.isspace() and unicodedata.category(c) != "Cf" for c in s)


def _text(value: str, label: str, limit: int, multiline: bool = False) -> str:
    if not isinstance(value, str):
        raise CSVError(f"{label}: ожидался текст.")
    if any(unicodedata.category(c) in {"Cc", "Cs"} and
           not (multiline and c in "\t\r\n") for c in value):
        raise CSVError(f"{label}: недопустимый управляющий символ.")
    # Do not silently normalize a note or trim its leading indentation.
    result = value.replace("\r\n", "\n").replace("\r", "\n") if multiline else _nfc(value).strip()
    if len(result) > limit:
        raise CSVError(f"{label}: максимум {limit} символов.")
    return result


def validate_identity_fields(company: str, city: str, website: str = "") -> dict[str, str]:
    """Canonical display values for import and manual correction; everything stays text."""
    company_text = _text(company, "Компания", MAX_COMPANY)
    city_text = _text(city, "Город", MAX_CITY)
    if not _visible(company_text) or not _visible(city_text):
        raise CSVError("Компания и город не могут быть пустыми.")
    return dict(company=company_text, city=city_text,
                website=_text(website, "Сайт", MAX_WEBSITE))


def validate_note(value: str) -> str:
    """Validate a note from a CSV record or the API edit form."""
    return _text(value, "Заметка", MAX_NOTE, multiline=True)


def validate_status(value: str, *, importing: bool = False) -> str:
    """UI/API edits require canonical values; CSV imports allow blank/RU labels."""
    if importing:
        value = _text(value, "Статус", 32).casefold()
        value = STATUS_ALIASES.get(value, value) or "new"
    if not isinstance(value, str) or value not in STATUSES:
        raise CSVError("Статус: допустимы new, review, ready или skipped.")
    return value


def identity(item: Mapping) -> tuple[str, str, str]:
    """Only company and city are case-insensitive; do not merge distinct URL paths."""
    return (_collapse(_nfc(item["company"])).casefold(),
            _collapse(_nfc(item["city"])).casefold(),
            _nfc(item["website"]).strip())


def stable_id(item: Mapping) -> str:
    key = json.dumps(identity(item), ensure_ascii=False, separators=(",", ":"))
    return sha256(key.encode("utf-8")).hexdigest()[:32]


def _header_name(value: str) -> str:
    return _collapse(re.sub(r"[_‐‑–—-]+", " ", _nfc(value).casefold()))


def _reader(text: str):
    """Choose one supported separator using recognizable headers, not sample rows."""
    for delimiter in (",", ";", "\t"):
        reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter, strict=True)
        try:
            head = next((row for row in reader if row and (len(row) != 1 or row[0].strip())), [])
        except csv.Error:
            continue
        mapped = [ALIASES.get(_header_name(h)) for h in head]
        if "company" in mapped and "city" in mapped:
            if len(head) > MAX_COLUMNS:
                raise CSVError(f"В CSV должно быть не больше {MAX_COLUMNS} столбцов.")
            if any(not _header_name(h) for h in head):
                raise CSVError("В заголовке CSV есть пустое имя столбца.")
            labels = [_header_name(h) for h in head]
            fields = [h for h in mapped if h]
            if len(set(labels)) != len(labels) or len(set(fields)) != len(fields):
                raise CSVError("В заголовке CSV есть повторяющийся столбец.")
            return reader, mapped
    raise CSVError("Не нашёл заголовки company и city. Разделитель: запятая, точка с запятой или табуляция.")


def parse_csv(text: str) -> list[dict]:
    """Return all validated rows. No state changes; caller handles deduplication."""
    if not isinstance(text, str):
        raise CSVError("Ожидался текст CSV.")
    if len(text) > MAX_CSV_BYTES:
        raise CSVError("Файл CSV больше 4 МиБ.")
    try:
        if len(text.encode("utf-8")) > MAX_CSV_BYTES:
            raise CSVError("Файл CSV больше 4 МиБ.")
    except UnicodeError:
        raise CSVError("CSV должен содержать корректный текст UTF-8.") from None
    reader, headers = _reader(text.removeprefix("\ufeff"))
    rows = []
    try:
        for record in reader:
            if not record or (len(record) == 1 and not record[0].strip()):
                continue
            if len(rows) == MAX_ROWS:
                raise CSVError(f"В CSV должно быть не больше {MAX_ROWS} записей.")
            if len(record) != len(headers):
                raise CSVError(f"Строка {reader.line_num}: ожидалось {len(headers)} полей, получено {len(record)}.")
            cells = {field: value for field, value in zip(headers, record) if field}
            try:
                item = validate_identity_fields(cells["company"], cells["city"], cells.get("website", ""))
                item["status"] = validate_status(cells.get("status", ""), importing=True)
                item["note"] = validate_note(cells.get("note", ""))
            except CSVError as exc:
                raise CSVError(f"Строка {reader.line_num}: {exc}") from None
            rows.append({"id": stable_id(item), **item})
    except csv.Error:
        raise CSVError(f"Строка {reader.line_num}: повреждённый или слишком длинный текст CSV.") from None
    if not rows:
        raise CSVError("После заголовка CSV нет записей.")
    return rows


def _sheet_text(value: str) -> str:
    # Ignore whitespace/format characters *for detection*; preserve the data bytes.
    probe = unicodedata.normalize("NFKC", value)
    head = next((c for c in probe if not c.isspace() and unicodedata.category(c) != "Cf"), "")
    if value.startswith(("\t", "\r", "\n")) or head in {"=", "+", "-", "@", "−"}:
        return "'" + value
    return value


def export_csv(items: Iterable[Mapping]) -> str:
    """UTF-8 BOM, CSV fields in fixed order; neutralize formulas before writing."""
    out = StringIO(newline="")
    out.write("\ufeff")
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(FIELDS)
    for item in items:
        writer.writerow(_sheet_text(item[name]) for name in FIELDS)
    return out.getvalue()
