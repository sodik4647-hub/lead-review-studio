"""Pure v1 workspace codec shared by disk startup and read-only backup inspection."""
from __future__ import annotations

from datetime import datetime
import json
import re
import unicodedata

from csv_tools import MAX_CITY, MAX_COMPANY, MAX_ROWS, MAX_WEBSITE, identity, stable_id, validate_note, validate_status
from profile_rules import ProfileError, validate_profiles

MAX_STATE_BYTES = 32 * 1024 * 1024
MAX_REVISION = 9_007_199_254_740_991  # exact integer in browser JavaScript
MAX_BATCH_IDS = 250
MAX_HISTORY = 50
HISTORY_ACTIONS = frozenset({"review", "batch_status", "correction"})
HISTORY_KEYS = frozenset({"revision", "at", "action", "status", "count"})
ITEM_KEYS = frozenset({"id", "company", "city", "website", "status", "note"})
VALID_ID = re.compile(r"[a-z0-9_-]{1,64}\Z", re.ASCII)
VALID_WORKSPACE_ID = re.compile(r"[a-f0-9]{32}\Z", re.ASCII)



class WorkspaceFormatError(ValueError):
    """Readable workspace validation error without any record contents."""


def strict_object(pairs):
    """Decode JSON objects without silently accepting duplicate properties."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющийся ключ JSON.")
        result[key] = value
    return result


def no_constant(_name):
    raise ValueError("Недопустимое число JSON.")


def validate_workspace_item(item):
    if not isinstance(item, dict) or set(item) != ITEM_KEYS:
        raise ValueError("Неполная карточка.")
    if not isinstance(item["id"], str) or not VALID_ID.fullmatch(item["id"]):
        raise ValueError("Некорректный ID карточки.")
    validate_status(item["status"])
    for key, limit in (("company", MAX_COMPANY), ("city", MAX_CITY), ("website", MAX_WEBSITE)):
        if not isinstance(item[key], str) or len(item[key]) > limit:
            raise ValueError("Некорректное поле карточки.")
        if any(unicodedata.category(char) in {"Cc", "Cs"} for char in item[key]):
            raise ValueError("Некорректный символ поля.")
    if not item["company"].strip() or not item["city"].strip():
        raise ValueError("Пустое название или город.")
    if validate_note(item["note"]) != item["note"]:
        raise ValueError("Некорректное разделение строк в заметке.")


def _validate_history(history, revision):
    if not isinstance(history, list) or len(history) > MAX_HISTORY:
        raise ValueError("Invalid history")
    previous = 0
    for event in history:
        if not isinstance(event, dict) or set(event) != HISTORY_KEYS:
            raise ValueError("Invalid history entry")
        current = event["revision"]
        if type(current) is not int or not previous < current <= revision:
            raise ValueError("Invalid event revision")
        previous = current
        action = event["action"]
        if not isinstance(action, str) or action not in HISTORY_ACTIONS:
            raise ValueError("Invalid action")
        validate_status(event["status"])
        count = event["count"]
        if type(count) is not int or not 1 <= count <= (MAX_BATCH_IDS if action == "batch_status" else 1):
            raise ValueError("Invalid event count")
        at = event["at"]
        if not isinstance(at, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", at):
            raise ValueError("Invalid event timestamp")
        datetime.fromisoformat(at[:-1] + "+00:00")


def validate_source_keys(source_keys, items, item_ids):
    if not isinstance(source_keys, dict) or len(source_keys) > len(items):
        raise ValueError("Invalid source key list")
    current = {stable_id(item): item["id"] for item in items}
    seen = set()
    for item_id, key in source_keys.items():
        if (item_id not in item_ids or not isinstance(key, str)
                or not VALID_WORKSPACE_ID.fullmatch(key) or key in seen):
            raise ValueError("Invalid original fingerprint")
        if (key in item_ids and key != item_id) or current.get(key, item_id) != item_id:
            raise ValueError("Original fingerprint belongs to another card")
        seen.add(key)
    return source_keys


def decode_workspace(raw: bytes | str):
    """Load or inspect the same bounded version-1 JSON format, without writing."""
    if not isinstance(raw, (bytes, str)):
        raise WorkspaceFormatError("Рабочая копия должна быть JSON-файлом.")
    if len(raw) > MAX_STATE_BYTES:
        raise WorkspaceFormatError("Рабочая копия больше 32 МиБ.")
    try:
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        if len(raw) > MAX_STATE_BYTES:
            raise WorkspaceFormatError("Рабочая копия больше 32 МиБ.")
    except UnicodeError as exc:
        raise WorkspaceFormatError("Сохраните рабочую копию в кодировке UTF-8.") from exc
    try:
        state = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=strict_object, parse_constant=no_constant)
    except (ValueError, RecursionError) as exc:
        raise WorkspaceFormatError("Не удалось прочитать JSON рабочей копии. Проверьте формат и кодировку UTF-8.") from exc
    fields = {"version", "revision", "items", "history", "workspace_id", "profiles", "source_keys"}
    if not isinstance(state, dict) or not {"version", "items"} <= state.keys() <= fields:
        raise WorkspaceFormatError("Это не рабочая копия Lead Review Studio.")
    if type(state["version"]) is not int or state["version"] != 1:
        raise WorkspaceFormatError("Версия рабочей копии не поддерживается. Ожидается версия 1.")
    revision = state.setdefault("revision", 0)
    if type(revision) is not int or not 0 <= revision <= MAX_REVISION:
        raise WorkspaceFormatError("Номер ревизии в рабочей копии некорректен.")
    if "workspace_id" in state:
        workspace_id = state["workspace_id"]
        if not isinstance(workspace_id, str) or not VALID_WORKSPACE_ID.fullmatch(workspace_id):
            raise WorkspaceFormatError("Идентификатор рабочего пространства некорректен.")
    items = state["items"]
    try:
        if not isinstance(items, list) or len(items) > MAX_ROWS:
            raise ValueError("Invalid items")
        ids = set()
        identities = set()
        for item in items:
            validate_workspace_item(item)
            key = identity(item)
            if item["id"] in ids or key in identities:
                raise ValueError("Duplicate item")
            ids.add(item["id"])
            identities.add(key)
    except ValueError as exc:
        raise WorkspaceFormatError("В рабочей копии есть повреждённые или повторяющиеся карточки.") from exc
    if "source_keys" in state:
        try:
            if not validate_source_keys(state["source_keys"], items, ids):
                state.pop("source_keys")
        except ValueError as exc:
            raise WorkspaceFormatError("Исходные отпечатки карточек в копии не прошли проверку.") from exc
    try:
        _validate_history(state.setdefault("history", []), revision)
    except ValueError as exc:
        raise WorkspaceFormatError("История в рабочей копии не прошла проверку.") from exc
    if "profiles" in state:
        try:
            profiles = validate_profiles(state["profiles"])
            if not profiles:
                state.pop("profiles")
        except ProfileError as exc:
            raise WorkspaceFormatError("Наборы правил в рабочей копии не прошли проверку.") from exc
    return state


