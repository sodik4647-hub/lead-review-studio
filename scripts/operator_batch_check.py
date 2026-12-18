"""Verify the second-round batch workflow and its local history against server.py."""
import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from operator_smoke import api, import_csv, local_server, require, row_for


TARGET = "Пекарня Лист, север"
SECOND = "Пекарня Мята"
OLD_NOTE = "Синтетический ориентир LRS12: проверить расписание."
FRESH_NOTE = "Решение проверено, следующий шаг записан."
AUDIT_KEYS = {"revision", "at", "action", "status", "count"}


def load_history(port, *, action=None, limit=50, offset=0):
    query = f"?limit={limit}&offset={offset}"
    if action is not None:
        query += f"&action={action}"
    return api(port, "GET", "/api/history" + query)


def checkpoint(port):
    return api(port, "GET", "/api/state")


def batch_change(port, send, path, *, expect=200):
    return api(port, "POST" if path.endswith("/preview") else "PATCH", path, send, expect)


def audit_is_minimal(history):
    for entry in history["entries"]:
        require(set(entry) == AUDIT_KEYS, "В журнале неожиданные поля; затронута прозрачность или приватность")
        require(datetime.fromisoformat(entry["at"].replace("Z", "+00:00")).utcoffset() is not None,
                "У времени журнала нет часового пояса")
    text = json.dumps(history, ensure_ascii=False)
    require(not any(x in text for x in (OLD_NOTE, FRESH_NOTE, TARGET, SECOND, "https://list.example.org")),
            "В журнал попал текст карточки")


def review_action(port, revision, item, note, *, status=None):
    return api(port, "PATCH", "/api/item",
               {"revision": revision, "id": item["id"], "status": status or item["status"], "note": note})


def scenario(directory):
    source = directory / "workspace.json"
    backup = directory / "restore.json"
    with local_server(source) as port:
        initial = checkpoint(port)
        require(load_history(port)["total"] == 0, "Рабочее пространство не пусто")
        imported = import_csv(port, "leads-batch.csv", initial["revision"])
        state_before_preview = checkpoint(port)
        require(imported["report"] == {"added": 6, "duplicates": 0}, "Не загружены все шесть записей")
        a = row_for(imported, TARGET)
        b = row_for(imported, SECOND)
        ids = [a["id"], b["id"]]
        selection = {"revision": imported["revision"], "ids": ids, "status": "ready"}
        no_such_id = "nonexistent-synthetic-id"
        batch_change(port, selection | {"ids": [ids[0], no_such_id]}, "/api/batch/preview", expect=400)
        batch_change(port, selection | {"ids": [ids[0], ids[0]]}, "/api/batch/preview", expect=400)
        before_bytes = source.read_bytes()
        first_preview = batch_change(port, selection, "/api/batch/preview")
        require(first_preview["preview"] == {"selected": 2, "changed": 2, "unchanged": 0, "status": "ready"},
                "Предпросмотр не отделил выбранных от невидимых/невыбранных")
        require(checkpoint(port) == state_before_preview and source.read_bytes() == before_bytes
                and load_history(port)["total"] == 0, "Подготовка пакета записала данные или историю")
        batch_change(port, selection | {"confirmation": first_preview["confirmation"], "status": "skipped"},
                     "/api/batch", expect=400)
        require(checkpoint(port) == state_before_preview and source.read_bytes() == before_bytes,
                "Изменение неподтверждённого статуса не было отклонено")
        side = row_for(imported, "Галерея Солнце")
        later = review_action(port, imported["revision"], side, "Уточнить допуск на мероприятие.")
        audit_to_keep = load_history(port)
        bytes_to_keep = source.read_bytes()
        batch_change(port, selection | {"confirmation": first_preview["confirmation"]}, "/api/batch", expect=409)
        require(checkpoint(port) == later and source.read_bytes() == bytes_to_keep
                and load_history(port) == audit_to_keep, "Конфликт изменил список, файл или историю")
        selection = selection | {"revision": later["revision"]}
        checked = batch_change(port, selection, "/api/batch/preview")
        exact = selection | {"confirmation": checked["confirmation"]}
        committed = batch_change(port, exact, "/api/batch")
        require(committed["batch"] == checked["preview"] and committed["revision"] == later["revision"] + 1,
                "Сохранённый результат не соответствует проверенным двум изменениям")
        before_map = {r["id"]: r for r in later["items"]}
        after_map = {r["id"]: r for r in committed["items"]}
        require(before_map.keys() == after_map.keys(), "Пакет добавил или удалил карточки")
        for id_, original in before_map.items():
            expected = original | ({"status": "ready"} if id_ in ids else {})
            require(after_map[id_] == expected, "Пакет тронул заметку или невыбранную строку")
        listed = load_history(port)
        audit_is_minimal(listed)
        events = listed["entries"]
        require([e["action"] for e in events] == ["batch_status", "review"] and events[0]["count"] == 2,
                "Пакет не сохранился одним событием с числом изменений")
        only = load_history(port, action="batch_status")
        require(only["entries"] == [events[0]] and only["total"] == 1, "Не работает фильтр журнала: пакет")
        require(load_history(port, limit=1, offset=1)["entries"] == [events[1]], "Не работает смещение истории")
        a = row_for(committed, TARGET)
        revised = review_action(port, committed["revision"], a, FRESH_NOTE)
        entries = load_history(port)
        again = {"revision": revised["revision"], "ids": ids, "status": "ready"}
        no_changes = batch_change(port, again, "/api/batch/preview")
        require(no_changes["preview"]["changed"] == 0 and no_changes["preview"]["unchanged"] == 2,
                "Предпросмотр не отличает уже выставленный статус")
        changed = batch_change(port, again | {"confirmation": no_changes["confirmation"]}, "/api/batch")
        require(changed["revision"] == revised["revision"] and load_history(port) == entries,
                "Пакет без изменений записал фиктивное событие")
        audit_is_minimal(entries)
        updated_a = row_for(revised, TARGET)
        same_review = review_action(port, revised["revision"], updated_a, updated_a["note"])
        require(same_review["revision"] == revised["revision"] and load_history(port) == entries,
                "Повтор того же разбора добавил фиктивную запись")
        require(OLD_NOTE not in source.read_text(encoding="utf-8"), "Старая заметка осталась в сохранённой рабочей копии")
        before_restart = {"revision": revised["revision"], "ids": ids, "status": "skipped"}
        token = batch_change(port, before_restart, "/api/batch/preview")["confirmation"]

    # The last 50 are workspace-local and survive exact file restoration.
    with local_server(source) as port:
        require(checkpoint(port) == revised and load_history(port) == entries, "После рестарта отчёт не совпал")
        batch_change(port, before_restart | {"confirmation": token}, "/api/batch", expect=400)
        require(checkpoint(port) == revised and load_history(port) == entries,
                "Старое подтверждение было применено после перезапуска")
        freshest = revised
        for seq in range(52):
            item = row_for(freshest, TARGET)
            freshest = review_action(port, freshest["revision"], item, f"Контрольный шаг {seq + 1:02d}.")
        last = load_history(port)
        audit_is_minimal(last)
        revisions = [e["revision"] for e in last["entries"]]
        require(last["total"] == len(revisions) == 50 and
                revisions == list(range(freshest["revision"], freshest["revision"] - 50, -1)),
                "Сохранены не ровно 50 новейших изменений")
        require(load_history(port, action="batch_status")["total"] == 0, "Хвост не вытеснил старые события")
    shutil.copyfile(source, backup)
    with local_server(backup) as port:
        require(checkpoint(port) == freshest and load_history(port) == last, "Из точной копии не восстановлен журнал")
    legacy = directory / "legacy.json"
    old_shape = {"version": 1, **freshest}
    legacy.write_text(json.dumps(old_shape, ensure_ascii=False), encoding="utf-8")
    with local_server(legacy) as port:
        require(checkpoint(port) == freshest and load_history(port)["total"] == 0,
                "Рабочее пространство без history не открылось")
        newer = review_action(port, freshest["revision"], row_for(freshest, TARGET), "Правка после открытия версии 1.")
        require(newer["revision"] == freshest["revision"] + 1 and load_history(port)["total"] == 1,
                "Старая база не начала журнал при первой правке")
    with local_server(directory / "separate.json") as port:
        require(checkpoint(port)["items"] == [] and load_history(port)["total"] == 0,
                "Чужой журнал попал в отдельное рабочее пространство")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lead-review-batch-") as work:
        scenario(Path(work))
    print("PASS: preview/cancel, wrong batch, stale 409, exact commit, no-op, minimal audit, 50-entry retention, restore")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
