"""Pure, bounded preview of explicit rules on the operator's local cards."""
from collections.abc import Iterable, Mapping
import unicodedata

from csv_tools import MAX_CITY, STATUSES

MAX_LIMIT = 50
DEFAULT_LIMIT = 20
MAX_QUERY = 120
PUBLIC_FIELDS = ("id", "company", "city", "website", "status")
RULE_FIELDS = frozenset({"city", "status", "website", "query"})
WEBSITE_MODES = frozenset({"any", "present", "absent"})


class ScreenError(ValueError):
    """Invalid preview input; the message never echoes supplied values."""


def _normalize(value: str) -> str:
    nfc = unicodedata.normalize("NFC", value)
    return unicodedata.normalize("NFC", " ".join(nfc.split()).casefold())


def _plain(raw: object, title: str, max_len: int) -> str:
    if not isinstance(raw, str) or len(raw) > max_len:
        raise ScreenError(f"{title}: ожидается текст до {max_len} символов.")
    if any(unicodedata.category(char) in {"Cc", "Cs"} and char not in "\t\r\n" for char in raw):
        raise ScreenError(f"{title}: недопустимый управляющий символ.")
    return raw


def _display(value: str, title: str, max_len: int) -> str:
    plain = _plain(value, title, max_len)
    canonical = " ".join(unicodedata.normalize("NFC", plain).split())
    if len(canonical) > max_len:
        raise ScreenError(f"{title}: ожидается текст до {max_len} символов.")
    return canonical


def normalize_rules(raw: object) -> dict:
    """Canonical reusable rule fields, preserving readable city/query casing."""
    if not isinstance(raw, dict) or not raw.keys() <= RULE_FIELDS:
        raise ScreenError("У правил есть неизвестное поле или неверный формат.")
    city = _display(raw.get("city", ""), "Город", MAX_CITY)
    query = _display(raw.get("query", ""), "Поиск", MAX_QUERY)
    status = _plain(raw.get("status", ""), "Статус", 16).strip()
    if status and status not in STATUSES:
        raise ScreenError("Статус: допустимы new, review, ready или skipped.")
    website = _plain(raw.get("website", "any"), "Сайт", 16).strip() or "any"
    if website not in WEBSITE_MODES:
        raise ScreenError("Сайт: допустимы any, present или absent.")
    return dict(city=city, status=status, website=website, query=query)


def rule_key(raw: object) -> tuple[str, str, str, str]:
    """Rule equality means the same screening behavior, not identical labels."""
    rules = normalize_rules(raw)
    return _normalize(rules["city"]), rules["status"], rules["website"], _normalize(rules["query"])


def screen_preview(items: Iterable[Mapping], rules: dict, *, limit: int = DEFAULT_LIMIT) -> dict:
    """Apply every supplied condition, preserving workspace order. No changes or effects."""
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ScreenError(f"Количество результатов должно быть от 1 до {MAX_LIMIT}.")
    city, status, website, query = rule_key(rules)
    rows = []
    total = 0
    for item in items:
        if status and status != item["status"]:
            continue
        if city and city != _normalize(item["city"]):
            continue
        if website != "any" and bool(item["website"].strip()) != (website == "present"):
            continue
        if query:
            query_location = next((name for field, name in (
                ("company", "названии"), ("city", "городе"), ("website", "поле сайта")
            ) if query in _normalize(item[field])), "")
            if not query_location:
                continue
        total += 1
        if len(rows) == limit:
            continue
        reasons = []
        if city:
            reasons.append("Совпадает город")
        if status:
            reasons.append("Совпадает статус")
        if website != "any":
            reasons.append("Поле сайта заполнено" if website == "present" else "Поле сайта пустое")
        if query:
            reasons.append(f"Фраза найдена в {query_location}")
        rows.append({**{field: item[field] for field in PUBLIC_FIELDS}, "reasons": reasons})
    return {"total": total, "rows": rows, "limit": limit}
