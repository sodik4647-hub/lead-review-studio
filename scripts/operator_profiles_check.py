"""Verify repeated screening with two local profiles, restart and backup isolation."""
import argparse
import json
from pathlib import Path
import tempfile

from operator_batch_check import checkpoint, load_history
from operator_recovery_check import export, inspect, sha
from operator_screening_check import preview
from operator_smoke import FIXTURES, api, import_csv, local_server, require


ROUTE = "/api/screening/profiles"


def profile_path(port, method="GET", body=None, expect=200):
    return api(port, method, ROUTE, body, expect)


def compare_preview(port, revision, profile, sample):
    snapshot = preview(port, revision, profile["rules"])["preview"]
    require(snapshot["total"] == len(sample["expectedCompanies"]) and
            {r["company"] for r in snapshot["rows"]} == set(sample["expectedCompanies"]),
            "Сохранённое правило подставило не те критерии")


def check(folder):
    main_path = folder / "workspace.json"
    backup_path = folder / "restore.json"
    samples = json.loads((FIXTURES / "screening-profiles.json").read_text(encoding="utf-8"))
    with local_server(main_path) as port:
        initial = checkpoint(port)
        data = import_csv(port, "leads-screening.csv", initial["revision"])
        no_profile = profile_path(port)
        require(not no_profile["profiles"], "Новая рабочая база не должна содержать профилей")
        history = load_history(port)["entries"]
        moscow, petersburg = samples
        first = profile_path(port, "POST", {"revision": data["revision"], "name": moscow["name"],
                                             "rules": moscow["rules"]})
        a = first["profile"]
        require(a["rules"] == moscow["rules"] and a["name"] == moscow["name"], "Первый профиль не сохранён")
        second = profile_path(port, "POST", {"revision": first["revision"], "name": petersburg["name"],
                                              "rules": petersburg["rules"]})
        b = second["profile"]
        require(b["rules"] == petersburg["rules"] and b["name"] == petersburg["name"] and a["id"] != b["id"],
                "Второй профиль перезаписал первый или получил его ID")
        dual_file = sha(main_path)
        profile_path(port, "POST", {"revision": second["revision"], "name": "  " + moscow["name"].upper() + "  ",
                                    "rules": petersburg["rules"]}, expect=400)
        profile_path(port, "POST", {"revision": second["revision"], "name": "Я" * 49,
                                    "rules": moscow["rules"]}, expect=400)
        profile_path(port, "PATCH", {"revision": first["revision"], "id": a["id"], "name": moscow["rename"]}, expect=409)
        require(sha(main_path) == dual_file, "Неуспешная запись изменила JSON")
        renamed = profile_path(port, "PATCH", {"revision": second["revision"], "id": a["id"], "name": moscow["rename"]})
        new_a = a | {"name": moscow["rename"]}
        require(renamed["profile"] == new_a and renamed["profiles"] == [new_a, b],
                "Переименование изменило порядок, ID, правила или другой профиль")
        before_recall = sha(main_path)
        same = profile_path(port, "PATCH", {"revision": renamed["revision"], "id": a["id"], "name": moscow["rename"]})
        require(same == renamed, "Переименование в то же имя создало лишнее изменение")
        compare_preview(port, renamed["revision"], new_a, moscow)
        compare_preview(port, renamed["revision"], b, petersburg)
        require(sha(main_path) == before_recall, "Предпросмотр или переименование без изменения записали JSON")
        require(checkpoint(port)["items"] == data["items"] and load_history(port)["entries"] == history,
                "Настройка профиля изменила карточки или журнал")
        raw, contents = export(port)
        require(contents["profiles"] == [new_a, b], "Экспорт JSON не включил оба профиля")
        info = inspect(port, renamed["revision"], raw)
        require(info["profileCount"] == 2, "Сводка копии не подтвердила 2 профиля")
        backup_path.write_bytes(raw)

    with local_server(main_path) as original:
        require(profile_path(original)["profiles"] == [new_a, b], "После перезапуска потеряны профили")
        main_hash = sha(main_path)
        with local_server(backup_path) as recovered:
            restored = profile_path(recovered)
            require(restored["revision"] == renamed["revision"] and restored["profiles"] == [new_a, b],
                    "Из JSON восстановились не оба набора правил")
            profile_path(recovered, "DELETE", {"revision": first["revision"], "id": b["id"]}, expect=409)
            profile_path(recovered, "DELETE", {"revision": restored["revision"], "id": "missing-profile"}, expect=400)
            removed = profile_path(recovered, "DELETE", {"revision": restored["revision"], "id": b["id"]})
            require(removed["profiles"] == [new_a], "Удаление задело второй профиль")
            compare_preview(recovered, removed["revision"], new_a, moscow)
            require(checkpoint(recovered)["items"] == data["items"] and load_history(recovered)["entries"] == history,
                    "Удаление профиля поменяло карточки или журнал в восстановленной копии")
        require(sha(main_path) == main_hash and profile_path(original)["profiles"] == [new_a, b],
                "Работа в восстановленной копии изменила оригинал")

    limits_path = folder / "limits.json"
    with local_server(limits_path) as port:
        rules = samples[0]["rules"]
        last = profile_path(port)
        for i in range(15):
            last = profile_path(port, "POST", {"revision": last["revision"], "name": f"Набор {i + 1:02d}", "rules": rules})
        require(len(last["profiles"]) == 15, "Не сохранились 15 правил с разными именами")
        limit_hash = sha(limits_path)
        profile_path(port, "POST", {"revision": last["revision"], "name": "Шестнадцатый набор", "rules": rules}, expect=400)
        require(sha(limits_path) == limit_hash, "Отвергнутая запись повредила рабочий файл")
        freed = profile_path(port, "DELETE", {"revision": last["revision"], "id": last["profiles"][0]["id"]})
        replacement = profile_path(port, "POST", {"revision": freed["revision"], "name": "Шестнадцатый набор", "rules": rules})
        require(len(replacement["profiles"]) == 15 and replacement["profiles"][-1]["name"] == "Шестнадцатый набор",
                "Удаление не освободило место для нового профиля")
        require(checkpoint(port)["items"] == [] and load_history(port)["total"] == 0,
                "Добавление набора на пустой базе создало лиды или фальшивую правку")

    print("PASS: two presets, repeated distinct results, stable rename, duplicate/length/stale, exact backup, isolated deletion, 15-limit")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="lead-review-ops-profiles-") as work:
        check(Path(work))


if __name__ == "__main__":
    main()
