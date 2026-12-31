"""The list of things kept in step with the project's files (V-114): nobody ticks things by hand."""
import asyncio
import json
import os
import shutil
import time

import pytest

from buildbible.onboarding import changes, conveyor, conveyor_sources as cs
from buildbible.server.app import create_app
from conftest import owner_client
from test_conveyor import game  # noqa: F401 - the fixture
from test_mcp_server import _field, _session_run, _text

DESCRIPTION = {
    "schema": cs.SCHEMA,
    "sources": [
        {"id": "heroes", "kind": "character", "files": "cards/heroes/*.json", "skip": ["cards/heroes/draft_*.json"],
         "name": ["{card>name}", "{name}"], "idea": ["{card>role}", "{note}"],
         "steps": {"concept": [{"files": "{card>..}/concept/*.png"}],
                   "in_engine": [{"files": "engine/{stem}.fbx"}, {"field": "state", "in": ["in_game"]}]}},
        {"id": "items", "kind": "prop", "files": ["cards/items/*.json"], "names": {"pan": "Сковорода"},
         "steps": {"in_engine": [{"field": "state", "in": ["in_game"]}]}},
    ],
}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False) if not isinstance(data, (str, bytes)) else data,
                    encoding="utf-8")


@pytest.fixture
def described(game):  # noqa: F811
    companion, pid = game
    product = changes.source_path(companion, "product")
    _write(product / "cards/heroes/cat.json", {"card": "art/cat/card.json", "note": "кот"})
    _write(product / "art/cat/card.json", {"name": "Кот", "role": "Хозяин дома"})
    _write(product / "art/cat/concept/one.png", b"png".decode())
    _write(product / "engine/cat.fbx", "fbx")
    _write(product / "cards/heroes/mouse.json", {"name": "Мышь", "state": "in_game"})
    _write(product / "cards/heroes/draft_x.json", {"name": "Черновик"})
    _write(product / "cards/items/pan.json", {"state": "in_game"})
    cs.save(companion, DESCRIPTION, "agent:claude")
    return companion, pid, product


def _by_name(companion):
    return {t["name"]: t for t in conveyor.state(companion, milestone=False)["things"]}


def _step(t, step):
    return next(s for s in t["steps"] if s["id"] == step)


def test_files_become_things_and_done_steps_are_marked_once_and_ask_nothing(described):
    companion, _, _ = described
    by_hand = conveyor.add_thing(companion, "owner", "character", "Мышь", idea="добавлена руками")["target"]
    report = cs.sync(companion)
    assert (report["added"], report["taken_over"], report["submitted"]) == (2, 1, 4), report
    things = _by_name(companion)
    assert set(things) == {"Кот", "Мышь", "Сковорода"}, "a skipped file is not a thing; a name may be given per file"
    cat, mouse, pan = things["Кот"], things["Мышь"], things["Сковорода"]
    assert mouse["id"] == by_hand and mouse["idea"] == "добавлена руками", "a thing added by hand is taken over, not doubled"
    assert cat["source"] == "cards/heroes/cat.json" and cat["idea"] == "Хозяин дома" and cat["by"] == cs.AUTHOR
    take = _step(cat, "concept")["takes"][0]
    assert _step(cat, "concept")["state"] == "made" and take["files"] == ["art/cat/concept/one.png"] and not take["ai"]
    assert take["by"] == cs.AUTHOR and "art/cat/concept/one.png" in take["note"] and "описал claude" in take["note"]
    assert _step(cat, "in_engine")["takes"][0]["files"] == ["engine/cat.fbx"], "the first evidence that holds"
    assert "state — in_game" in _step(mouse, "in_engine")["takes"][0]["note"]
    assert _step(pan, "in_engine")["state"] == "made" and cat["station"] == "made"
    assert conveyor.waiting(companion) == [], "what only lies in the files is not a question to the owner (23.12.2026)"

    again = cs.sync(companion)
    assert again["added"] == again["submitted"] == again["taken_over"] == 0 and not again["problems"], again
    assert cs.last(companion)["at"] and cs.last(companion)["submitted"] == 0


def test_a_step_made_in_the_files_is_behind_and_the_owner_may_still_decide_on_it(described):
    companion, _, _ = described
    cs.sync(companion)
    pan = _by_name(companion)["Сковорода"]
    steps = [s["id"] for s in pan["steps"]]
    before = [s for s in pan["steps"] if s["id"] != "in_engine"]
    assert all(s["state"] == "made" and s["implied"] and not s["takes"] for s in before), "a thing in the game has passed them"
    assert pan["progress"]["done"] == pan["progress"]["total"] and pan["version"] == 0, "only the owner makes a version"
    with pytest.raises(conveyor.ConveyorError, match="Назови вариант"):
        conveyor.step_action(companion, "owner", pan["id"], "in_engine", "accept")
    take = _step(pan, "in_engine")["takes"][0]["id"]
    conveyor.step_action(companion, "owner", pan["id"], "in_engine", "accept", ref=take)
    for step in steps:
        if step != "in_engine":
            conveyor.step_action(companion, "owner", pan["id"], step, "accept")
    pan = _by_name(companion)["Сковорода"]
    assert (pan["station"], pan["version"]) == ("published", 1)
    # an agent may take such a step up, and what he hands in is the owner's to decide as always
    cat = _by_name(companion)["Кот"]
    conveyor.step_action(companion, "agent:claude", cat["id"], "concept", "start")
    conveyor.step_action(companion, "agent:claude", cat["id"], "concept", "submit", "новый эскиз")
    assert _by_name(companion)["Кот"]["station"] == "review"
    assert [i["thing"] for i in conveyor.waiting(companion)] == [cat["id"]]


def test_a_step_people_touched_is_never_submitted_again(described):
    companion, _, product = described
    cs.sync(companion)
    cat = _by_name(companion)["Кот"]
    take = _step(cat, "concept")["takes"][0]["id"]
    conveyor.step_action(companion, "owner", cat["id"], "concept", "redo", "Не тот кот", ref=take)
    _write(product / "art/cat/concept/two.png", "png")
    assert cs.sync(companion)["submitted"] == 0, "a returned step is the people's now"
    assert _step(_by_name(companion)["Кот"], "concept")["state"] == "redo"


def test_gone_back_and_renamed_files(described):
    companion, _, product = described
    cs.sync(companion)
    (product / "cards/items/pan.json").unlink()
    assert cs.sync(companion)["gone"] == 1
    pan = _by_name(companion)["Сковорода"]
    assert pan["source_gone"], "the thing stays: removing it is the owner's"
    _write(product / "cards/items/pan.json", {"state": "in_game"})
    assert cs.sync(companion)["back"] == 1 and not _by_name(companion)["Сковорода"]["source_gone"]

    _write(product / "art/cat/card.json", {"name": "Кот Василий"})
    assert cs.sync(companion)["renamed"] == 1 and "Кот Василий" in _by_name(companion)
    tid = _by_name(companion)["Кот Василий"]["id"]
    conveyor.change_thing(companion, "owner", tid, name="Мой кот")
    _write(product / "art/cat/card.json", {"name": "Кот Барсик"})
    report = cs.sync(companion)
    assert report["renamed"] == 0 and "Мой кот" in _by_name(companion), "a name a person gave stays"


def test_a_thing_the_owner_removed_does_not_come_back(described):
    companion, _, _ = described
    cs.sync(companion)
    conveyor.remove_thing(companion, _by_name(companion)["Сковорода"]["id"], "не нужна")
    assert cs.sync(companion)["added"] == 0 and "Сковорода" not in _by_name(companion)


def test_a_missing_project_folder_marks_nothing_gone(described, tmp_path):
    companion, _, product = described
    cs.sync(companion)
    moved = tmp_path / "away"
    shutil.move(str(product), str(moved))
    try:
        report = cs.sync(companion)
        assert report["gone"] == 0 and report["problems"] and "папки проекта нет" in report["problems"][0]
        assert not any(t["source_gone"] for t in _by_name(companion).values())
    finally:
        shutil.move(str(moved), str(product))


def test_a_description_stays_inside_the_project(described):
    companion, _, product = described
    kinds = cs._kinds(companion)
    bad = [
        ({"files": "../other/*.json"}, "внутри проекта"),
        ({"files": "C:/Windows/*.ini"}, "внутри проекта"),
        ({"files": "cards/**/*.json"}, "быстрой"),
        ({"kind": "spaceship"}, "нет такого вида"),
        ({"steps": {"fly": [{"files": "a"}]}}, "нет такого шага"),
        ({"steps": {"concept": [{"run": "rm"}]}}, "доказательство"),
    ]
    for change, words in bad:
        source = {**DESCRIPTION["sources"][0], **change}
        with pytest.raises(cs.SourcesError, match=words):
            cs.validate({"schema": cs.SCHEMA, "sources": [source]}, kinds)
    with pytest.raises(cs.SourcesError, match="schema"):
        cs.validate({"sources": []}, kinds)
    # A card that points outside the project gives neither a name nor evidence from there.
    (product.parent / "outside").mkdir(exist_ok=True)
    _write(product.parent / "outside/card.json", {"name": "Чужой"})
    _write(product.parent / "outside/concept/x.png", "png")
    _write(product / "cards/heroes/stranger.json", {"card": "../outside/card.json", "name": "Свой"})
    cs.sync(companion)
    stranger = _by_name(companion)["Свой"]
    assert not _step(stranger, "concept")["takes"]


def test_the_studio_shows_and_runs_the_keeping(described, tmp_path):
    companion, pid, _ = described
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    view = client.get(f"/api/connected/{pid}/conveyor/sources").json()
    assert view["described"] and [s["id"] for s in view["sources"]] == ["heroes", "items"] and view["last"] is None
    report = client.post(f"/api/connected/{pid}/conveyor/sync").json()
    assert report["added"] == 3
    assert client.get(f"/api/connected/{pid}/conveyor/sources").json()["last"]["added"] == 3
    cs.path(companion).unlink()
    assert client.post(f"/api/connected/{pid}/conveyor/sync").status_code == 409
    assert "/sync" in client.get("/static/conveyor.js").text

    from buildbible.server.public_policy import owner_route
    assert owner_route("GET", "/api/connected/proj/conveyor/sources")
    assert owner_route("POST", "/api/connected/proj/conveyor/sync")


def test_the_keeper_rounds_in_the_background(described):
    companion, _, _ = described
    keeper = cs.Keeper(lambda: [companion, companion.parent / "nothing"], first_delay=0.01, every=60)
    keeper.start()
    try:
        for _ in range(200):
            if cs.last(companion):
                break
            time.sleep(0.05)
    finally:
        keeper.stop()
    assert cs.last(companion)["added"] == 3


def test_an_agent_describes_the_project_once(described):
    companion, _, _ = described
    cs.path(companion).unlink()

    async def steps(session):
        empty = _text(await session.call_tool("conveyor_sources", {}))
        bad = await session.call_tool("conveyor_sources", {"description": "{\"schema\": 1}"})
        done = _text(await session.call_tool("conveyor_sources", {"description": json.dumps(DESCRIPTION)}))
        same = await session.call_tool("conveyor_sources", {"description": DESCRIPTION})
        return empty, bad, done, same

    empty, bad, done, same = asyncio.run(_session_run(companion, steps))
    assert "not described yet" in empty and "\"schema\"" in empty
    assert _field(bad, "isError") is True and "schema" in _text(bad)
    assert _field(same, "isError") is not True and json.loads(_text(same))["added"] == 0, "an object is taken as well as its text"
    assert json.loads(done)["added"] == 3 and cs.path(companion).is_file()


def test_a_file_being_saved_changes_nothing(described):
    companion, _, product = described
    cs.sync(companion)
    (product / "art/cat/card.json").write_text("{\"name\": \"Ко", encoding="utf-8")  # half written
    report = cs.sync(companion)
    assert report["renamed"] == 0 and any("не читается" in p for p in report["problems"])
    assert "Кот" in _by_name(companion) and not _by_name(companion)["Кот"]["source_gone"]
    (product / "art/cat/card.json").write_text("\ufeff" + json.dumps({"name": "Кот"}), encoding="utf-8")
    report = cs.sync(companion)
    assert report["renamed"] == 0 and not report["problems"], "a file with a BOM reads"


def test_two_keepers_at_once_give_one_thing_and_one_take(described):
    companion, _, _ = described
    rows, *_ = cs.wanted(companion, cs.load(companion))
    cat = next(r for r in rows if r["source"] == "cards/heroes/cat.json")
    tid = conveyor.add_thing(companion, cs.AUTHOR, "character", "Кот", source=cat["source"])["target"]
    with pytest.raises(conveyor.ConveyorError, match="уже есть вещь"):
        conveyor.add_thing(companion, cs.AUTHOR, "character", "Кот", source=cat["source"])
    conveyor.step_action(companion, cs.AUTHOR, tid, "concept", "submit", "один", untouched=True)
    with pytest.raises(conveyor.ConveyorError, match="начат или решён"):
        conveyor.step_action(companion, cs.AUTHOR, tid, "concept", "submit", "второй", untouched=True)


def test_a_round_hands_in_a_limited_number_of_takes(described, monkeypatch):
    companion, _, _ = described
    monkeypatch.setattr(cs, "SUBMIT_LIMIT", 2)
    first = cs.sync(companion)
    assert (first["submitted"], first["later"]) == (2, 2)
    second = cs.sync(companion)
    assert (second["submitted"], second["later"]) == (2, 0)


def test_names_with_mask_letters_and_service_folders(described):
    companion, _, product = described
    _write(product / "cards/heroes/odd[1].json", {"name": "Странный"})
    _write(product / "engine/odd[1].fbx", "fbx")
    _write(product / "engine/odd1.fbx", "fbx")
    _write(product / ".git/cards.json", {"name": "Служебный"})
    data = json.loads(cs.path(companion).read_text(encoding="utf-8"))
    data["sources"].append({"id": "hidden", "kind": "prop", "files": ".git/*.json"})
    with pytest.raises(cs.SourcesError, match="Служебная"):
        cs.save(companion, data, "owner")
    cs.sync(companion)
    odd = _by_name(companion)["Странный"]
    assert _step(odd, "in_engine")["takes"][0]["files"] == ["engine/odd[1].fbx"], "a name is a name, not a mask"


# ---------- rows of a status table (a project that keeps its mechanics and systems in its documents) ----------

MECHANICS = """# Бой

Вступление.

## Механики

| № | Механика | Статус | Чем подтверждено |
|---|---|:---:|---|
| Б1 | Тело от удара: [полёт](x.md) | владелец играл | плейтест |
| Б2 | Удар вещью | в коде | `Hit` \\| тесты `HitTests` |
| Б3 | Бросок вещи | описано | — |
| Б4 | Норы | вырезано | — |

```
| Б9 | Не таблица | в коде | — |
```

### Подробности

| № | Механика | Статус | Чем подтверждено |
|---|---|---|---|
| Б5 | Хватка | в коде | — |

## Другое

| № | Механика | Статус | Чем подтверждено |
|---|---|---|---|
| Б8 | Чужая таблица | в коде | — |
"""

PLAYED = ["владелец играл"]
CODED = ["в коде", "владелец играл"]
TABLES = {
    "schema": cs.SCHEMA,
    "sources": [
        {"id": "mechanics", "kind": "mechanic", "files": ["docs/systems/*.md#Б*"],
         "rows": {"under": "Механики", "key": "№", "drop": [{"field": "Статус", "in": ["вырезано"]}]},
         "skip": ["docs/systems/combat.md#Б5"], "name": ["{Механика}"], "idea": ["{Механика}. Сейчас: {Статус}"],
         "groups": [{"name": "Удар и бросок", "rows": ["docs/systems/combat.md#Б2", "docs/systems/combat.md#Б3",
                                                       "docs/systems/combat.md#Б4"]}],
         "steps": {"idea": [{"field": "Статус"}], "prototype": [{"field": "Статус", "in": CODED}],
                   "playtest": [{"field": "Статус", "in": PLAYED}]}},
        {"id": "systems", "kind": "system", "files": "docs/systems/combat.md#Б5",
         "rows": {"under": "механики", "key": "№"}, "name": "{Механика}",
         "steps": {"code": [{"field": "Статус", "in": CODED}],
                   "tests": [{"field": "Чем подтверждено", "has": ["ТЕСТ"]}]}},
    ],
}


@pytest.fixture
def tables(game):  # noqa: F811
    companion, pid = game
    product = changes.source_path(companion, "product")
    _write(product / "docs/systems/combat.md", MECHANICS)
    conveyor.add_thing(companion, "claude", "mechanic", "удар  И бросок", idea="заведено руками")
    cs.save(companion, TABLES, "agent:claude")
    return companion, product


def _takes(t):
    return {s["id"]: s["takes"][-1] for s in t["steps"] if s["takes"]}


def test_rows_of_a_status_table_become_things(tables):
    companion, product = tables
    report = cs.sync(companion)
    assert (report["added"], report["taken_over"]) == (2, 1), report
    things = _by_name(companion)
    assert set(things) == {"Тело от удара: полёт", "удар  И бросок", "Хватка"}  # no cut row, no fence, no other table
    body = things["Тело от удара: полёт"]
    assert body["source"] == "docs/systems/combat.md#Б1" and body["kind"] == "mechanic"
    assert set(_takes(body)) == {"idea", "prototype", "playtest"}
    assert "docs/systems/combat.md, Б1: Статус — владелец играл" in _takes(body)["playtest"]["note"]
    assert _takes(body)["playtest"]["files"] == ["docs/systems/combat.md"]
    # The group took the thing added by hand over; Б4 is cut, so it left the group; Б3 only described holds prototype.
    hit = things["удар  И бросок"]
    assert hit["source"] == "docs/systems/combat.md#Удар и бросок"
    assert set(_takes(hit)) == {"idea"}
    assert "По строкам таблицы docs/systems/combat.md: Б2 — в коде, Б3 — описано." in _takes(hit)["idea"]["note"]
    grip = things["Хватка"]  # skipped by the mechanics, taken by the systems; the heading is matched in any case
    assert grip["kind"] == "system" and set(_takes(grip)) == {"code"}

    # The table moves on: Б3 is coded, Б1 is gone, a new row is a new thing; nothing is handed in twice.
    text = MECHANICS.replace("| Б3 | Бросок вещи | описано |", "| Б3 | Бросок вещи | в коде |")
    text = text.replace("| Б1 | Тело от удара: [полёт](x.md) | владелец играл | плейтест |\n",
                        "| Б7 | Подножка | описано | — |\n")
    _write(product / "docs/systems/combat.md", text)
    report = cs.sync(companion)
    assert (report["added"], report["gone"], report["submitted"]) == (1, 1, 2), report
    things = _by_name(companion)
    assert things["Тело от удара: полёт"]["source_gone"] is True
    assert set(_takes(things["удар  И бросок"])) == {"idea", "prototype"}
    assert ("По строкам таблицы docs/systems/combat.md: Б2 — в коде, Б3 — в коде."
            in _takes(things["удар  И бросок"])["prototype"]["note"])
    assert set(_takes(things["Подножка"])) == {"idea"}
    assert cs.sync(companion)["submitted"] == 0


def test_a_row_of_a_group_missing_holds_its_steps(tables):
    companion, product = tables
    _write(product / "docs/systems/combat.md", MECHANICS.replace("| Б3 | Бросок вещи | описано | — |\n", ""))
    report = cs.sync(companion)
    hit = _by_name(companion)["удар  И бросок"]
    assert _takes(hit) == {} and any("Б3 нет в документе" in p for p in report["problems"])


def test_a_document_that_does_not_read_marks_nothing_gone(tables):
    companion, product = tables
    cs.sync(companion)
    (product / "docs/systems/combat.md").write_bytes(b"x" * (cs.LIMIT_TEXT + 1))
    report = cs.sync(companion)
    assert report["gone"] == 0 and not any(t["source_gone"] for t in _by_name(companion).values())
    assert any("не читается" in p for p in report["problems"])


def test_table_sources_are_checked(game):  # noqa: F811
    companion, _ = game

    def bad(**change):
        src = {**TABLES["sources"][0], **change}
        with pytest.raises(cs.SourcesError):
            cs.save(companion, {"schema": cs.SCHEMA, "sources": [src]}, "claude")
    bad(files=["docs/systems/*.md"])                                       # rows are taken as file#key
    bad(groups=[{"name": "А", "rows": ["docs/*.md#Б1"]}])                 # a group's row names one file
    bad(groups=[{"name": "А", "rows": ["docs/a.md#Б1"]}, {"name": "Б", "rows": ["docs/a.md#Б1"]}])
    bad(groups=[{"name": "А", "rows": ["d.md#Б1"]}, {"name": "а", "rows": ["d.md#Б2"]}])
    bad(rows={"under": "Механики"})
    bad(steps={"idea": [{"field": "Статус", "in": ["a"], "has": ["b"]}]})
    plain = {k: v for k, v in DESCRIPTION["sources"][1].items()}
    with pytest.raises(cs.SourcesError):
        cs.save(companion, {"schema": cs.SCHEMA, "sources": [{**plain, "groups": [{"name": "А", "rows": ["a.md#1"]}]}]},
                "claude")


def test_a_renamed_section_keeps_its_things(tables):
    companion, product = tables
    cs.sync(companion)
    _write(product / "docs/systems/combat.md", MECHANICS.replace("## Механики", "## Что есть в бою"))
    report = cs.sync(companion)
    assert report["gone"] == 0 and any("не нашлось раздела" in p for p in report["problems"])
    # The heading may be numbered and bold, the separator a single dash.
    text = (MECHANICS.replace("## Механики", "## 2. **Механики** ##").replace("|---|---|:---:|---|", "|-|-|:-:|-|")
            )
    _write(product / "docs/systems/combat.md", text + "\n")
    report = cs.sync(companion)
    assert report["gone"] == 0 and not any("не нашлось" in p for p in report["problems"]), report
    assert _by_name(companion)["Тело от удара: полёт"]["source_gone"] is False
    # A row is told from a file by «document.ext#key»; a folder or file with «#» in its own name stays a file.
    assert cs.ROW_SOURCE.match("docs/a.md##1").groups() == ("docs/a.md", "#1")
    assert cs.ROW_SOURCE.match("docs/C#/x.json") is None and cs.ROW_SOURCE.match("art/a#b.png") is None


def test_fences_skip_masks_and_double_keys(game):  # noqa: F811
    companion, _ = game
    product = changes.source_path(companion, "product")
    _write(product / "docs/a.md", "## Механики\n\n| № | Механика | Статус |\n|---|---|---|\n| Б1 | Один | в коде |\n"
                                  "| Б1 | Повтор | в коде |\n| Б2 | Два | в коде |\n\n````\n```\n| Б3 | В коде | — |\n````\n"
                                  "\n| № | Механика | Статус |\n|---|---|---|\n| Б4 | Четыре | в коде |\n")
    files, row = ("Docs/A.md#Б*", "DOCS/a.md#Б1") if os.name == "nt" else ("docs/a.md#Б*", "docs/a.md#Б1")
    cs.save(companion, {"schema": cs.SCHEMA, "sources": [
        {"id": "m", "kind": "mechanic", "files": files, "skip": ["docs/a.md#Б[2]"],
         "rows": {"under": "## Механики", "key": "№"}, "name": "{Механика}",
         "groups": [{"name": "Первая", "rows": [row]}]}]}, "claude")
    report = cs.sync(companion)
    assert set(_by_name(companion)) == {"Первая", "Четыре"}, report
    doubled = [p for p in report["problems"] if "номер Б1 уже занят строкой" in p]
    assert len(doubled) == 1, "said once, in words"


def test_group_rows_must_be_taken_by_the_source(game):  # noqa: F811
    companion, _ = game
    base = {"id": "m", "kind": "mechanic", "files": "docs/a.md#Б*", "rows": {"under": "Механики", "key": "№"}}
    for change in ({"groups": [{"name": "А", "rows": ["docs/b.md#Б1"]}]},
                   {"groups": [{"name": "А", "rows": ["docs/a.md#К1"]}]},
                   {"groups": [{"name": "А", "rows": ["docs/a.md#Б1"]}], "skip": ["docs/a.md#Б*"]},
                   {"groups": [{"name": "А/Б", "rows": ["docs/a.md#Б1"]}]},
                   {"files": "docs/a#Б*"}):
        with pytest.raises(cs.SourcesError):
            cs.save(companion, {"schema": cs.SCHEMA, "sources": [{**base, **change}]}, "claude")
    two = [{**base, "groups": [{"name": "А", "rows": ["docs/a.md#Б1"]}]},
           {**base, "id": "n", "groups": [{"name": "а", "rows": ["docs/a.md#Б2"]}]}]
    with pytest.raises(cs.SourcesError):
        cs.save(companion, {"schema": cs.SCHEMA, "sources": two}, "claude")
