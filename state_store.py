"""Transactional local state for Lead Review Studio."""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
from threading import RLock

from backup_validate import summarize_backup
from csv_tools import (
    CSVError, MAX_ROWS,
    export_csv, identity, parse_csv, stable_id, validate_identity_fields, validate_note, validate_status,
)
from profile_rules import (
    MAX_PROFILES, PROFILE_ID, ProfileError, normalize_profile_name,
    normalize_profile_rules, profile_name_key,
)
from screening import ScreenError, screen_preview
from workspace_codec import (
    HISTORY_ACTIONS, MAX_BATCH_IDS, MAX_HISTORY, MAX_REVISION, MAX_STATE_BYTES, VALID_ID,
    WorkspaceFormatError, decode_workspace, validate_source_keys, validate_workspace_item,
)

VALID_CONFIRMATION = re.compile(r"[a-f0-9]{64}\Z", re.ASCII)

class StoreError(Exception):
    """Controlled error safe to surface to the operator."""


class InputError(StoreError):
    pass


class ConflictError(StoreError):
    pass


class StorageError(StoreError):
    pass


def _workspace_bytes(state):
    raw = (json.dumps(state, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    if len(raw) > MAX_STATE_BYTES:
        raise StorageError("Рабочий файл достиг предельного размера.")
    return raw


def _file_marker(entry):
    if not stat.S_ISREG(entry.st_mode):
        raise OSError("Workspace is not a regular file")
    return (entry.st_dev, entry.st_ino, entry.st_size, entry.st_mtime_ns)


def _lock_file(path):
    if path.is_symlink():
        raise StorageError("Путь к файлу блокировки не может быть ссылкой.")
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("Invalid lock file type")
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(fd)
        raise StorageError("Рабочий файл уже открыт другим экземпляром или недоступен.") from exc
    return fd


class StateStore:
    """One workspace per server; serializes mutations and rejects stale revisions."""

    def __init__(self, path):
        target = Path(path).absolute()
        if not target.parent.is_dir():
            raise StorageError("Папка рабочего файла не найдена. Сначала создайте её.")
        self.path = target.parent.resolve() / target.name
        self._lock = RLock()
        self._confirmation_key = secrets.token_bytes(32)
        self._fd = None
        self._disk_marker = None
        try:
            self._fd = _lock_file(self.path.with_name(self.path.name + ".lock"))
            self._state = self._load()
        except PermissionError as exc:
            self.close()
            raise StorageError("Нет прав на рабочую папку. Выберите папку, в которой можно читать и записывать файлы.") from exc
        except OSError as exc:
            self.close()
            raise StorageError("Не удалось открыть рабочий файл.") from exc
        except BaseException:
            self.close()
            raise

    def close(self):
        with self._lock:
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def _current_disk_marker(self):
        try:
            return _file_marker(self.path.lstat())
        except FileNotFoundError:
            return None

    def _load(self):
        try:
            if self.path.is_symlink():
                raise StorageError("Путь к рабочему файлу не может быть ссылкой.")
            try:
                flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
                descriptor = os.open(self.path, flags)
            except FileNotFoundError:
                return {"version": 1, "revision": 0, "items": [], "history": []}
            with os.fdopen(descriptor, "rb") as source:
                before = _file_marker(os.fstat(source.fileno()))
                if before[2] > MAX_STATE_BYTES:
                    raise ValueError("File too large")
                raw = source.read(MAX_STATE_BYTES + 1)
                after = _file_marker(os.fstat(source.fileno()))
            if before != after or after != self._current_disk_marker():
                raise ValueError("Workspace changed while reading")
            state = decode_workspace(raw)
            self._disk_marker = after
            return state
        except PermissionError as exc:
            raise StorageError("Нет прав на чтение рабочего JSON. Проверьте права или откройте доступную копию.") from exc
        except (ValueError, OSError) as exc:
            raise StorageError("Не удалось прочитать рабочий файл. Он не был изменён. Проверьте копию или укажите другой файл.") from exc

    def _assert_disk_unchanged(self):
        entry = None
        try:
            entry = self.path.lstat()
            marker = _file_marker(entry)
        except FileNotFoundError:
            marker = None
        except OSError:
            marker = ()
        if marker != self._disk_marker:
            raise StorageError("Рабочий JSON изменился на диске. Остановите сервер и проверьте копию; изменения не записаны.")
        if entry is not None and (not (entry.st_mode & 0o222) or not os.access(self.path, os.W_OK)):
            raise StorageError("Рабочий JSON доступен только для чтения. Откройте копию с правом записи; изменения не записаны.")

    def _persist(self, state):
        temporary = None
        try:
            self._assert_disk_unchanged()
            raw = _workspace_bytes(state)
            with tempfile.NamedTemporaryFile(mode="wb", prefix=".lead-review-", dir=self.path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            new_marker = _file_marker(temporary.lstat())
            self._assert_disk_unchanged()
            os.replace(temporary, self.path)
            self._disk_marker = new_marker
            self._sync_parent_after_replace()
        except (OSError, ValueError) as exc:
            raise StorageError("Не удалось сохранить рабочий файл. Изменения не применены.") from exc
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def _sync_parent_after_replace(self):
        # The rename has already committed. An unsupported directory fsync
        # must not turn a successful transaction into an apparent failure.
        if os.name == "nt":
            return
        try:
            descriptor = os.open(self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        except OSError:
            pass

    def _public(self):
        return {"revision": self._state["revision"], "items": copy.deepcopy(self._state["items"])}

    def _assert_open(self):
        if self._fd is None:
            raise StorageError("Рабочий файл закрыт.")

    def _check_revision(self, revision):
        self._assert_open()
        if type(revision) is not int or not 0 <= revision <= MAX_REVISION:
            raise InputError("Некорректный номер версии рабочего списка.")
        if revision != self._state["revision"]:
            raise ConflictError("Список уже изменился. Обновите его и повторите действие.")

    def _commit(self, items, *, action=None, status=None, count=0, profiles=None, source_keys=None):
        revision = self._state["revision"] + 1
        if revision > MAX_REVISION:
            raise StorageError("Исчерпан диапазон ревизий рабочего файла.")
        history = self._state["history"]
        if action is not None:
            event = {
                "revision": revision,
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                "action": action,
                "status": status,
                "count": count,
            }
            history = (history + [event])[-MAX_HISTORY:]
        workspace_id = self._state.get("workspace_id") or secrets.token_hex(16)
        state = {"version": 1, "revision": revision, "items": items, "history": history,
                 "workspace_id": workspace_id}
        saved_profiles = self._state.get("profiles", []) if profiles is None else profiles
        if saved_profiles:
            state["profiles"] = saved_profiles
        saved_keys = self._state.get("source_keys", {}) if source_keys is None else source_keys
        if saved_keys:
            state["source_keys"] = saved_keys
        self._persist(state)
        self._state = state

    def get(self):
        with self._lock:
            self._assert_open()
            return self._public()

    def _merge_plan(self, csv_text):
        if not isinstance(csv_text, str):
            raise InputError("CSV должен быть текстом.")
        try:
            parsed = parse_csv(csv_text)
        except CSVError as exc:
            raise InputError(str(exc)) from exc

        existing = self._state["items"]
        identities = {identity(item) for item in existing}
        ids = {item["id"] for item in existing}
        reserved = set(self._state.get("source_keys", {}).values())
        added = []
        duplicates = 0
        for item in parsed:
            validate_workspace_item(item)
            key = identity(item)
            if key in identities or item["id"] in reserved:
                duplicates += 1
                continue
            if item["id"] in ids:
                raise InputError("Две разные карточки получили одинаковый идентификатор.")
            identities.add(key)
            ids.add(item["id"])
            added.append(item)
        if len(identities) > MAX_ROWS:
            raise InputError(f"Импорт превысит предел в {MAX_ROWS} карточек.")
        return parsed, added, duplicates

    def preview(self, revision, csv_text):
        with self._lock:
            self._check_revision(revision)
            parsed, added, duplicates = self._merge_plan(csv_text)
            rows = [{key: item[key] for key in ("company", "city", "website")} for item in parsed[:8]]
            return {"revision": revision, "preview": {
                "total": len(parsed),
                "rows": rows,
                "added": len(added),
                "duplicates": duplicates,
            }}

    def import_csv(self, revision, csv_text):
        with self._lock:
            self._check_revision(revision)
            _parsed, added, duplicates = self._merge_plan(csv_text)
            if added:
                self._commit(self._state["items"] + added)
            return self._public() | {"report": {"added": len(added), "duplicates": duplicates}}

    def patch_item(self, revision, item_id, status, note):
        with self._lock:
            self._check_revision(revision)
            if not isinstance(item_id, str) or not VALID_ID.fullmatch(item_id):
                raise InputError("Укажите идентификатор карточки.")
            try:
                status = validate_status(status)
                note = validate_note(note)
            except CSVError as exc:
                raise InputError(str(exc)) from exc
            items = self._state["items"]
            for index, item in enumerate(items):
                if item["id"] == item_id:
                    if item["status"] != status or item["note"] != note:
                        new_item = item | {"status": status, "note": note}
                        self._commit(items[:index] + [new_item] + items[index + 1:],
                                     action="review", status=status, count=1)
                    return self._public()
            raise InputError("Карточка не найдена. Обновите список.")

    def correct_identity(self, revision, item_id, company, city, website):
        with self._lock:
            self._check_revision(revision)
            if not isinstance(item_id, str) or not VALID_ID.fullmatch(item_id):
                raise InputError("Укажите идентификатор карточки.")
            try:
                fields = validate_identity_fields(company, city, website)
            except CSVError as exc:
                raise InputError(str(exc)) from exc

            items = self._state["items"]
            index = next((i for i, current in enumerate(items) if current["id"] == item_id), None)
            if index is None:
                raise InputError("Карточка не найдена. Обновите список.")

            old = items[index]
            updated = old | fields
            if updated == old:
                return self._public()

            new_identity = identity(updated)
            new_fingerprint = stable_id(updated)
            source_keys = self._state.get("source_keys", {})
            for item in items:
                other_id = item["id"]
                if other_id != item_id and (
                    new_identity == identity(item) or new_fingerprint in {other_id, source_keys.get(other_id)}
                ):
                    raise InputError("Эти данные уже относятся к другой карточке. Изменения не применены.")

            if new_identity != identity(old) and item_id not in source_keys:
                source_keys = source_keys | {item_id: stable_id(old)}
            replacement = items[:index] + [updated] + items[index + 1:]
            try:
                validate_source_keys(source_keys, replacement, {item["id"] for item in replacement})
            except ValueError as exc:
                raise InputError("Исходные данные пересекаются с другой карточкой. Изменения не применены.") from exc
            self._commit(replacement, action="correction", status=old["status"], count=1, source_keys=source_keys)
            return self._public()

    def _selected_items(self, ids):
        if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_BATCH_IDS:
            raise InputError(f"Выберите от 1 до {MAX_BATCH_IDS} карточек.")
        if any(not isinstance(item, str) or not VALID_ID.fullmatch(item) for item in ids):
            raise InputError("Список содержит недопустимый идентификатор карточки.")
        selection = set(ids)
        if len(selection) != len(ids):
            raise InputError("Выбранные карточки не должны повторяться.")
        selected = [item for item in self._state["items"] if item["id"] in selection]
        if len(selected) != len(selection):
            raise InputError("Не все выбранные карточки найдены. Обновите список.")
        return selection, selected

    def _batch_plan(self, ids, status):
        selection, selected = self._selected_items(ids)
        try:
            status = validate_status(status)
        except CSVError as exc:
            raise InputError(str(exc)) from exc

        changed_ids = {item["id"] for item in selected if item["status"] != status}
        summary = {
            "selected": len(selection),
            "changed": len(changed_ids),
            "unchanged": len(selection) - len(changed_ids),
            "status": status,
        }
        return selection, changed_ids, summary

    def _batch_confirmation(self, revision, selection, status):
        data = json.dumps([revision, sorted(selection), status], separators=(",", ":"), ensure_ascii=True)
        return hmac.new(self._confirmation_key, data.encode("ascii"), sha256).hexdigest()

    def preview_batch(self, revision, ids, status):
        with self._lock:
            self._check_revision(revision)
            selection, _changed, summary = self._batch_plan(ids, status)
            return {"revision": revision, "preview": summary,
                    "confirmation": self._batch_confirmation(revision, selection, status)}

    def commit_batch(self, revision, ids, status, confirmation):
        with self._lock:
            self._check_revision(revision)
            selection, changed, summary = self._batch_plan(ids, status)
            expected = self._batch_confirmation(revision, selection, status)
            if (not isinstance(confirmation, str) or not VALID_CONFIRMATION.fullmatch(confirmation)
                    or not hmac.compare_digest(expected, confirmation)):
                raise InputError("Подтверждение устарело или не совпадает. Повторите предпросмотр.")
            if changed:
                items = [item | {"status": status} if item["id"] in changed else item
                         for item in self._state["items"]]
                self._commit(items, action="batch_status", status=status, count=len(changed))
            return self._public() | {"batch": summary}

    def history(self, *, limit=20, offset=0, action=None):
        with self._lock:
            self._assert_open()
            if type(limit) is not int or not 1 <= limit <= MAX_HISTORY:
                raise InputError(f"Лимит истории должен быть от 1 до {MAX_HISTORY}.")
            if type(offset) is not int or not 0 <= offset <= MAX_HISTORY:
                raise InputError(f"Смещение истории должно быть от 0 до {MAX_HISTORY}.")
            if action is not None and (not isinstance(action, str) or action not in HISTORY_ACTIONS):
                raise InputError("Неизвестный тип изменения в истории.")
            entries = [event for event in reversed(self._state["history"])
                       if action is None or event["action"] == action]
            return {"revision": self._state["revision"], "entries": copy.deepcopy(entries[offset:offset + limit]),
                    "total": len(entries), "limit": limit, "offset": offset}

    def preview_screening(self, revision, rules, *, limit=20):
        with self._lock:
            self._check_revision(revision)
            try:
                result = screen_preview(self._state["items"], rules, limit=limit)
            except ScreenError as exc:
                raise InputError(str(exc)) from exc
            return {"revision": revision, "preview": result}

    def _profile_state(self):
        return {"revision": self._state["revision"], "profiles": copy.deepcopy(self._state.get("profiles", []))}

    @staticmethod
    def _find_profile(profiles, profile_id):
        if not isinstance(profile_id, str) or not PROFILE_ID.fullmatch(profile_id):
            raise InputError("Укажите допустимый идентификатор набора правил.")
        for index, profile in enumerate(profiles):
            if profile["id"] == profile_id:
                return index
        raise InputError("Набор правил не найден. Обновите список.")

    @staticmethod
    def _unique_profile_name(profiles, name, *, except_id=None):
        key = profile_name_key(name)
        if any(profile["id"] != except_id and profile_name_key(profile["name"]) == key for profile in profiles):
            raise InputError("Набор с таким названием уже существует. Выберите другое имя.")

    def profiles(self):
        with self._lock:
            self._assert_open()
            return self._profile_state()

    def create_profile(self, revision, name, rules):
        with self._lock:
            self._check_revision(revision)
            profiles = self._state.get("profiles", [])
            if len(profiles) >= MAX_PROFILES:
                raise InputError(f"Можно сохранить не больше {MAX_PROFILES} наборов правил.")
            try:
                name = normalize_profile_name(name)
                rules = normalize_profile_rules(rules)
            except ProfileError as exc:
                raise InputError(str(exc)) from exc
            self._unique_profile_name(profiles, name)
            profile_ids = {profile["id"] for profile in profiles}
            profile_id = secrets.token_hex(16)
            while profile_id in profile_ids:
                profile_id = secrets.token_hex(16)
            profile = {"id": profile_id, "name": name, "rules": rules}
            self._commit(self._state["items"], profiles=profiles + [profile])
            return self._profile_state() | {"profile": copy.deepcopy(profile)}

    def rename_profile(self, revision, profile_id, name):
        with self._lock:
            self._check_revision(revision)
            profiles = self._state.get("profiles", [])
            index = self._find_profile(profiles, profile_id)
            try:
                name = normalize_profile_name(name)
            except ProfileError as exc:
                raise InputError(str(exc)) from exc
            self._unique_profile_name(profiles, name, except_id=profile_id)
            profile = profiles[index]
            if profile["name"] != name:
                profile = profile | {"name": name}
                self._commit(self._state["items"], profiles=profiles[:index] + [profile] + profiles[index + 1:])
            return self._profile_state() | {"profile": copy.deepcopy(profile)}

    def delete_profile(self, revision, profile_id):
        with self._lock:
            self._check_revision(revision)
            profiles = self._state.get("profiles", [])
            index = self._find_profile(profiles, profile_id)
            self._commit(self._state["items"], profiles=profiles[:index] + profiles[index + 1:])
            return self._profile_state()

    def export_backup(self):
        with self._lock:
            self._assert_open()
            return _workspace_bytes(self._state)

    def inspect_backup(self, revision, raw):
        with self._lock:
            self._check_revision(revision)
            try:
                candidate = decode_workspace(raw)
            except WorkspaceFormatError as exc:
                raise InputError(str(exc)) from exc
            return {"revision": revision, "backup": summarize_backup(candidate, self._state)}

    def export_selected(self, revision, ids):
        with self._lock:
            self._check_revision(revision)
            _selection, items = self._selected_items(ids)
            return export_csv(items)

    def export(self):
        with self._lock:
            self._assert_open()
            return export_csv(self._state["items"])
