#!/usr/bin/env python3
"""Exercise the local workspace using only synthetic rows and temporary storage."""
import argparse
import csv
import http.client
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def call(port, method, route, payload=None):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        client.request(method, route, body=body, headers=headers)
        response = client.getresponse()
        return response.status, response.read(), response.getheader("Content-Type", "")
    finally:
        client.close()


def api(port, method, route, payload=None, expect=200):
    status, data, kind = call(port, method, route, payload)
    require(status == expect, f"{method} {route}: HTTP {status}, ожидался {expect}")
    require(kind.startswith("application/json"), f"{method} {route}: не получен JSON")
    result = json.loads(data)
    if expect >= 400:
        require(isinstance(result.get("error"), str) and result["error"].strip(), "Нет сообщения об ошибке")
    return result


@contextmanager
def local_server(path):
    command = [sys.executable, "-B", "-u", str(ROOT / "server.py"), "--port", "0", "--data", str(path)]
    with tempfile.TemporaryDirectory(prefix="lead-review-ops-log-") as logs:
        log = Path(logs) / "server.log"
        with log.open("wb") as stream:
            server = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT)
        try:
            until = time.monotonic() + 8
            while time.monotonic() < until:
                output = log.read_text(encoding="utf-8", errors="replace")
                if server.poll() is not None:
                    raise RuntimeError("Сервер остановился: " + output[-4096:])
                listening = re.search(r"^Lead Review Studio: http://127\.0\.0\.1:(\d+)$", output, re.MULTILINE)
                if listening:
                    port = int(listening.group(1))
                    api(port, "GET", "/api/state")
                    break
                time.sleep(0.03)
            else:
                raise RuntimeError("Сервер не запустился за 8 секунд")
            yield port
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=3)


def import_csv(port, name, revision, expect=200, route="/api/import"):
    data = (FIXTURES / name).read_text(encoding="utf-8")
    return api(port, "POST", route, {"revision": revision, "csv": data}, expect)


def report_matches(report, added, duplicates):
    require(report.get("added") == added and report.get("duplicates") == duplicates, "Не совпали счётчики импорта")


def row_for(state, company, city=None):
    rows = [r for r in state["items"] if r["company"] == company and (city is None or r["city"] == city)]
    require(len(rows) == 1, f"Нужна ровно одна строка {company}, {city}")
    return rows[0]


def smoke(folder):
    state_file = folder / "workspace.json"
    initial_file = "leads-before.csv"
    with local_server(state_file) as port:
        initial = api(port, "GET", "/api/state")
        require(initial["items"] == [], "Тест должен начинаться с пустого рабочего пространства")
        before_revision = initial["revision"]
        preview = import_csv(port, initial_file, before_revision, route="/api/preview")
        report_matches(preview["preview"], 5, 1)
        require(api(port, "GET", "/api/state") == initial, "Предпросмотр изменил базу")
        current = import_csv(port, initial_file, before_revision)
        report_matches(current["report"], 5, 1)
        require(current["revision"] > before_revision and len(current["items"]) == 5,
                "Импорт не сохранил пять строк новой ревизии")
        require(row_for(current, 'Студия "Линия", арт-пространство')["city"] == "Ижевск",
                "Кавычки или запятая разобраны неверно")
        require(row_for(current, "ハナ工房")["city"] == "京都", "Потерян Unicode")
        reviewed = json.loads((FIXTURES / "review-example.json").read_text(encoding="utf-8"))
        for r in reviewed:
            item = row_for(current, r["company"], r["city"])
            previous_revision = current["revision"]
            update = {"revision": previous_revision, "id": item["id"], "status": r["status"], "note": r["note"]}
            current = api(port, "PATCH", "/api/item", update)
            require(current["revision"] > previous_revision, "Редактирование не повысило ревизию")
            api(port, "PATCH", "/api/item", update, expect=409)
        merged = import_csv(port, "leads-round-two.csv", current["revision"])
        report_matches(merged["report"], 2, 2)
        require(len(merged["items"]) == 7, "Повторный импорт не дополнил список до семи строк")
        for r in reviewed:
            item = row_for(merged, r["company"], r["city"])
            require((item["status"], item["note"]) == (r["status"], r["note"]), "Импорт затёр разбор")
        require(row_for(merged, "Лавка Чай", "Рязань")["status"] == "new", "Отдельный филиал потерян")
        known = api(port, "GET", "/api/state")
        raw_before = state_file.read_bytes()
        import_csv(port, "leads-malformed.csv", known["revision"], expect=400)
        require(api(port, "GET", "/api/state") == known and state_file.read_bytes() == raw_before,
                "Ошибка изменила ревизию, записи или файл на диске")
        status, data, kind = call(port, "GET", "/api/export")
        require(status == 200 and kind.startswith("text/csv"), "Не удалось получить CSV")
        exported = data.decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(exported)))
        require(len(rows) == 7, "Экспорт содержит не все строки рабочего пространства")
        note = next(r["note"] for r in rows if r["company"] == "Orla Oficina")
        require(note.startswith("'-"), "Экспорт не нейтрализовал начальный минус")
        require(row_for(api(port, "GET", "/api/state"), "Orla Oficina")["note"].startswith("-"),
                "Экспорт изменил исходную заметку")

    # Exact restore uses JSON while stopped, not reimported CSV.
    restored = folder / "restored.json"
    shutil.copyfile(state_file, restored)
    for db in (state_file, restored):
        with local_server(db) as port:
            require(api(port, "GET", "/api/state") == known, "Перезапуск или восстановленная копия не совпали")
    with local_server(folder / "new.json") as port:
        state = api(port, "GET", "/api/state")
        result = api(port, "POST", "/api/import", {"revision": state["revision"], "csv": exported})
        require(len(result["items"]) == len(rows), "Выгрузка не читается повторным импортом")
        require(row_for(result, "Хлеб и точка", "Казань")["status"] == "ready", "Статус потерялся с CSV")
    print("PASS: предпросмотр → импорт → разбор → дубли → ошибки → экспорт → перезапуск, копия и повторный импорт")


def benchmark(folder, count):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(("company", "city", "website"))
    for num in range(count):
        writer.writerow((f"Вымышленная мастерская {num + 1:04d}", "Чебоксары", ""))
    payload = buffer.getvalue()
    path = folder / "bench.json"
    with local_server(path) as port:
        before = api(port, "GET", "/api/state")
        start = time.perf_counter()
        first = api(port, "POST", "/api/import", {"revision": before["revision"], "csv": payload})
        first_time = time.perf_counter() - start
        report_matches(first["report"], count, 0)
        require(len(first["items"]) == count, "Измерение импорта потеряло строки")
        start = time.perf_counter()
        again = api(port, "POST", "/api/import", {"revision": first["revision"], "csv": payload})
        duplicate_time = time.perf_counter() - start
        report_matches(again["report"], 0, count)
        start = time.perf_counter()
        code, result, _ = call(port, "GET", "/api/export")
        export_time = time.perf_counter() - start
        require(code == 200, "Измерение CSV: HTTP не 200")
        records = list(csv.DictReader(io.StringIO(result.decode("utf-8-sig"))))
        require(len(records) == count, "Измерение экспорта потеряло строки")
    print(f"PASS: {count} синтетических строк | импорт + HTTP {first_time * 1000:.1f} мс"
          f" | повтор + HTTP {duplicate_time * 1000:.1f} мс | экспорт + HTTP {export_time * 1000:.1f} мс"
          f" | JSON на диске {path.stat().st_size} Б")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", action="store_true", help="Также проверить ровно 1000 синтетических строк")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lead-review-ops-") as work:
        folder = Path(work)
        smoke(folder)
        if args.benchmark:
            benchmark(folder, 1000)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError, OSError, http.client.HTTPException) as e:
        print(f"FAIL: {e}", file=sys.stderr)
        sys.exit(1)
