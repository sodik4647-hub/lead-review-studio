"""Pure validation and equality for local screening profiles."""
from collections.abc import Mapping
import re
import unicodedata

from screening import ScreenError, normalize_rules, rule_key

MAX_PROFILES = 15
MAX_PROFILE_NAME = 48
RAW_PROFILE_NAME_LIMIT = MAX_PROFILE_NAME * 4
PROFILE_KEYS = frozenset({"id", "name", "rules"})
PROFILE_ID = re.compile(r"[a-f0-9]{32}\Z", re.ASCII)


class ProfileError(ValueError):
    """A malformed screening profile or profile set; details never echo input."""


def normalize_profile_name(value: object) -> str:
    if not isinstance(value, str) or len(value) > RAW_PROFILE_NAME_LIMIT:
        raise ProfileError(f"Название профиля: до {MAX_PROFILE_NAME} символов.")
    if any(unicodedata.category(char) in {"Cc", "Cs"} and char not in "\t\r\n" for char in value):
        raise ProfileError("Название профиля содержит недопустимый символ.")
    name = " ".join(unicodedata.normalize("NFC", value).split())
    if not 1 <= len(name) <= MAX_PROFILE_NAME or not any(unicodedata.category(c) != "Cf" and not c.isspace() for c in name):
        raise ProfileError(f"Введите название профиля от 1 до {MAX_PROFILE_NAME} символов.")
    return name


def profile_name_key(name: object) -> str:
    return unicodedata.normalize("NFC", normalize_profile_name(name).casefold())


def normalize_profile_rules(rules: object) -> dict:
    try:
        return normalize_rules(rules)
    except ScreenError as exc:
        raise ProfileError(str(exc)) from None


def profile_rule_key(rules: object) -> tuple[str, str, str, str]:
    try:
        return rule_key(rules)
    except ScreenError as exc:
        raise ProfileError(str(exc)) from None


def normalize_profile(name: object, rules: object) -> dict:
    return dict(name=normalize_profile_name(name), rules=normalize_profile_rules(rules))


def validate_profiles(value: object) -> list:
    """Check a stored list without accepting aliases or silently altering history."""
    if not isinstance(value, list) or len(value) > MAX_PROFILES:
        raise ProfileError(f"Разрешено не больше {MAX_PROFILES} сохранённых профилей.")
    names, ids = set(), set()
    for profile in value:
        if not isinstance(profile, Mapping) or set(profile) != PROFILE_KEYS:
            raise ProfileError("Некорректный формат сохранённого профиля.")
        ident, name, rules = (profile[key] for key in ("id", "name", "rules"))
        if not isinstance(ident, str) or not PROFILE_ID.fullmatch(ident):
            raise ProfileError("Некорректный идентификатор профиля.")
        if normalize_profile_name(name) != name or normalize_profile_rules(rules) != rules:
            raise ProfileError("Некорректные поля сохранённого профиля.")
        key = profile_name_key(name)
        if ident in ids or key in names:
            raise ProfileError("В списке есть профили с повторяющимся названием или идентификатором.")
        ids.add(ident)
        names.add(key)
    return value
