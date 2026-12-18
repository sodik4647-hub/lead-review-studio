"""Simulate rollback between two local workspaces using checked synthetic snapshots."""
import argparse
from hashlib import sha256
import http.client
import json
from pathlib import Path
import tempfile

from operator_batch_check import checkpoint, load_history, review_action
from operator_smoke import call, import_csv, local_server, require, row_for


A_TARGET = "Пекарня Лист, север"
B_TARGET = "Хлеб и точка"
A_ORIGINAL = "Вымышленная запись A1 для резервной копии."
A_LATER = "Изменение только в исходном пространстве A."
A_RECOVERED = "Изменение только в учебной восстановленной копии."
B_SAVED = "Вымышленная запись для текущего пространства B."


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def export(port):
    http, data, kind = call(port, "GET", "/api/backup")
    require(http == 200 and kind.startswith("application/json"), "Копия не скачалась в JSON")
    decoded = json.loads(data)
    require(decoded.get("version") == 1 and isinstance(decoded.get("history"), list)
            and isinstance(decoded.get("workspace_id"), str), "Снимок не содержит формат, историю или ID")
    return data, decoded


def inspect(port, revision, raw, expected=200):
    con = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        con.request("POST", f"/api/backup/inspect?revision={revision}",
                    body=raw, headers={"Content-Type": "application/json"})
        response = con.getresponse()
        doc = json.loads(response.read())
        require(response.status == expected, f"Проверка копии: HTTP {response.status}, ожидался {expected}")
    finally:
        con.close()
    if expected != 200:
        require(isinstance(doc.get("error"), str) and doc["error"].strip(), "Нет читаемой ошибки")
        return doc
    summary = doc["backup"]
    metadata_fields = {"version", "revision", "total", "historyCount", "statusCounts", "sameWorkspace", "sameSnapshot"}
    require(doc["revision"] == revision and metadata_fields <= set(summary) <= metadata_fields | {"profileCount"},
            "Проверка копии раскрыла лишнее или потеряла поля")
    if "profileCount" in summary:
        require(type(summary["profileCount"]) is int and 0 <= summary["profileCount"] <= 15, "Некорректное число профилей")
    shown = json.dumps(doc, ensure_ascii=False)
    require(not any(x in shown for x in (A_TARGET, B_TARGET, A_ORIGINAL, A_LATER, A_RECOVERED, B_SAVED)),
            "Проверка копии раскрыла данные карточки")
    return summary


def declare(port, fixture, name, note, status):
    initial = checkpoint(port)
    imported = import_csv(port, fixture, initial["revision"])
    return review_action(port, imported["revision"], row_for(imported, name), note, status=status)


def recovery(folder):
    a_file = folder / "source-a.json"
    b_file = folder / "source-b.json"
    download = folder / "downloaded-source-a.json"
    restored = folder / "restored-a-test-only.json"
    with local_server(a_file) as a:
        a_state = declare(a, "leads-batch.csv", A_TARGET, A_ORIGINAL, "ready")
        a_audit = load_history(a)
        a_hash = sha(a_file)
        raw, snapshot = export(a)
        require(sha(a_file) == a_hash and checkpoint(a) == a_state and load_history(a) == a_audit,
                "Скачивание записало рабочий файл или журнал")
        require(snapshot == json.loads(a_file.read_bytes()) and snapshot["items"] == a_state["items"]
                and snapshot["revision"] == a_state["revision"], "Скачанная копия не совпала с A")
        download.write_bytes(raw)
        saved_hash = sha(download)
        same = inspect(a, a_state["revision"], raw)
        require((same["sameWorkspace"], same["sameSnapshot"]) == (True, True), "Свежая копия A не опознана")
        a_latest = review_action(a, a_state["revision"], row_for(a_state, A_TARGET), A_LATER, status="review")
        a_latest_hash = sha(a_file)
        old = inspect(a, a_latest["revision"], raw)
        require((old["sameWorkspace"], old["sameSnapshot"]) == (True, False),
                "Старая копия A не отличается от более свежей A")
        with local_server(b_file) as b:
            b_state = declare(b, "leads-before.csv", B_TARGET, B_SAVED, "review")
            b_history = load_history(b)
            b_hash = sha(b_file)
            other = inspect(b, b_state["revision"], raw)
            require((other["version"], other["revision"], other["total"], other["historyCount"]) ==
                    (1, a_state["revision"], 6, 1),
                    "Числа из чужой копии не совпадают со снимком")
            require(other["statusCounts"] == {"new": 2, "review": 1, "ready": 2, "skipped": 1},
                    "Неверная сводка статусов скачанной копии")
            require((other["sameWorkspace"], other["sameSnapshot"]) == (False, False),
                    "Скопированная A ошибочно принята за нынешнюю B")
            inspect(b, b_state["revision"], raw.rstrip()[:-1], expected=400)
            inspect(b, b_state["revision"] - 1, raw, expected=409)
            legacy = {key: value for key, value in snapshot.items() if key != "workspace_id"}
            legacy_summary = inspect(b, b_state["revision"], json.dumps(legacy).encode("utf-8"))
            require(legacy_summary["sameWorkspace"] is None, "Из старого снимка неясную линию угадали")
            require(sha(a_file) == a_latest_hash and sha(b_file) == b_hash and sha(download) == saved_hash,
                    "Проверка копий изменила один из файлов")
            require(checkpoint(b) == b_state and load_history(b) == b_history, "Проверка копии подменила B")

        # Restore by opening an independent copy. Never replace the current path.
        restored.write_bytes(download.read_bytes())
        with local_server(restored) as reopened:
            require(checkpoint(reopened) == a_state and load_history(reopened) == a_audit,
                    "Временное восстановление не соответствует моменту скачивания")
            changed = review_action(reopened, a_state["revision"], row_for(a_state, A_TARGET), A_RECOVERED, status="skipped")
            require(row_for(changed, A_TARGET)["note"] == A_RECOVERED, "Восстановленная копия не редактируется")
        require(sha(a_file) == a_latest_hash and sha(b_file) == b_hash and sha(download) == saved_hash,
                "Тестовое восстановление затронуло оригинал, копию или B")
        require(checkpoint(a) == a_latest, "В открытом A потеряна последующая правка")
        with local_server(b_file) as rollback:
            require(checkpoint(rollback) == b_state and load_history(rollback) == b_history,
                    "Не получилось вернуться к B с его заметкой и историей")

    print("PASS: live JSON snapshot, same/older/other/legacy, invalid 400, stale 409, exact A restore, independent edit, B rollback")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lead-review-ops-recovery-") as work:
        recovery(Path(work))


if __name__ == "__main__":
    main()
