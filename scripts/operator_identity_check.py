"""Verify correction of imported records, exact dedup aliases and backup recovery."""
import argparse
from pathlib import Path
import tempfile

from operator_batch_check import checkpoint, load_history
from operator_recovery_check import export, sha
from operator_smoke import api, import_csv, local_server, require, row_for


ROUTE = "/api/item/identity"
ORIGINAL = {"company": "Студя Нить", "city": "Тверрь", "website": "https://needle.example.org/firstt"}
CORRECTED = {"company": "Студия Нить", "city": "Тверь", "website": "https://needle.example.org/first"}
COLLISION = CORRECTED | {"website": "https://needle.example.org/annex"}


def correct(port, revision, id_, identity, expect=200):
    return api(port, "PATCH", ROUTE, {"revision": revision, "id": id_, **identity}, expect)


def item_by_site(state, site):
    hits = [item for item in state["items"] if item["website"] == site]
    require(len(hits) == 1, f"Нужна ровно одна синтетическая строка для {site}")
    return hits[0]


def check(folder):
    main_path = folder / "studio.json"
    backup_path = folder / "restored.json"
    with local_server(main_path) as port:
        initial = checkpoint(port)
        imported = import_csv(port, "leads-correction-before.csv", initial["revision"])
        require(imported["report"] == {"added": 3, "duplicates": 0}, "Не загружены три карточки")
        first = checkpoint(port)
        target = row_for(first, ORIGINAL["company"])
        other = item_by_site(first, COLLISION["website"])
        first_hash = sha(main_path)
        audit = load_history(port)
        correct(port, first["revision"], target["id"], COLLISION, expect=400)
        correct(port, first["revision"], target["id"], CORRECTED | {"city": "  твЕРь  ", "website": COLLISION["website"]}, expect=400)
        correct(port, first["revision"] - 1, target["id"], CORRECTED, expect=409)
        require(sha(main_path) == first_hash and checkpoint(port) == first and load_history(port) == audit,
                "Отвергнутая правка изменила запись или её историю")
        fixed = correct(port, first["revision"], target["id"], CORRECTED)
        require(fixed["revision"] == first["revision"] + 1 and
                item_by_site(fixed, CORRECTED["website"]) == target | CORRECTED,
                "Успешная правка сменила не только реквизиты")
        require(item_by_site(fixed, COLLISION["website"]) == other and
                row_for(first, "Склад Ритм") == row_for(fixed, "Склад Ритм"),
                "Правка затронула другую карточку")
        edits = load_history(port, action="correction")
        require(edits["total"] == 1 and edits["entries"][0]["count"] == 1
                and edits["entries"][0]["status"] == target["status"], "История не отражает изменение реквизитов")
        raw, contents = export(port)
        raw_text = raw.decode("utf-8")
        require(not any(value in raw_text for value in ORIGINAL.values()),
                "В резервной копии остались старые реквизиты как открытый текст")
        require(contents["items"] == fixed["items"] and contents["revision"] == fixed["revision"],
                "Копия не сохранила исправленное состояние целиком")
        backup_path.write_bytes(raw)
        fixed_hash = sha(main_path)
        same = correct(port, fixed["revision"], target["id"], CORRECTED)
        require(same == fixed, "Повтор идентичного исправления создал лишнюю ревизию")
        correct(port, fixed["revision"], other["id"], ORIGINAL, expect=400)
        for fixture in ("leads-correction-after.csv", "leads-correction-before.csv"):
            dupe = import_csv(port, fixture, fixed["revision"])
            require(dupe["report"] == {"added": 0, "duplicates": 3} and dupe["revision"] == fixed["revision"],
                    "Реимпорт исходной или исправленной записи создал дубль")
        require(sha(main_path) == fixed_hash and checkpoint(port) == fixed and
                load_history(port, action="correction") == edits,
                "Реимпорт, старая идентичность или no-op затёрли исправления")

    with local_server(backup_path) as restored:
        require(checkpoint(restored) == fixed and load_history(restored, action="correction") == edits,
                "Отдельный JSON не восстановил ID, ревизию, правку и историю")
        before = import_csv(restored, "leads-correction-before.csv", fixed["revision"])
        require(before["report"] == {"added": 0, "duplicates": 3}, "Резервная копия потеряла прежний отпечаток")
        moved = correct(restored, before["revision"], target["id"], CORRECTED | {"website": "https://needle.example.org/main"})
        require(item_by_site(moved, "https://needle.example.org/main")["id"] == target["id"], "Повторная правка сменила ID")
        first_again = import_csv(restored, "leads-correction-before.csv", moved["revision"])
        require(first_again["report"] == {"added": 0, "duplicates": 3}, "Повторная правка потеряла исходный отпечаток")
        middle_again = import_csv(restored, "leads-correction-after.csv", moved["revision"])
        require(middle_again["report"] == {"added": 1, "duplicates": 2},
                "Промежуточный адрес должен стать отдельной записью, а не неявным псевдонимом")
        require(item_by_site(middle_again, CORRECTED["website"])["id"] != target["id"],
                "Запись промежуточного адреса заняла чужой ID")
    require(sha(main_path) == fixed_hash, "Учебное восстановление затронуло оригинал")
    print("PASS: duplicate rejection, stable correction, no-op/stale, old/current reimport, exact backup, intermediate policy")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lead-review-ops-identity-") as work:
        check(Path(work))


if __name__ == "__main__":
    main()
