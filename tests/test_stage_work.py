"""«Путь»: which tasks and things lie on which stage, and whose word decides it (V-96, V-149 А5)."""
import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import changes, conveyor, runs, stage_work, work
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.route import place_tasks, route_state, set_route
from buildbible.server.app import create_app
from buildbible.server.public_policy import owner_route, pc_owner_route
from buildbible.tracks import service
from buildbible.tracks.service import ProductionTracks, TrackSpec
from conftest import owner_client
from test_mcp_server import _session_run, _text

TASKS = """- [ ] **T0 Задача вне разделов.**

## Разное

- [ ] **T1 Кнопка входа.**
- [ ] **T2 Протестировать вход.**
- [ ] **T3 Починить `tests/login.py` (сломали тесты).**
- [x] **T4 Уже сделано.**

## **Тесты** и проверки

- [ ] **T5 Вход по ссылке.**
- [x] **T6 Вход по паролю.**

## Перед выпуском (не раньше тестов)

- [ ] **T7 Проверить откат.**
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.delenv("BUILDBIBLE_TRACKS_DIR", raising=False)
    product = tmp_path / "product"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (product / "TASKS.md").write_text(TASKS, encoding="utf-8")
    db, companion = tmp_path / "bb.db", tmp_path / "companion"
    pid = adopt_project(product, companion, db_path=db)["project_id"]
    return companion, pid, db, product


def _where(companion):
    return {t["id"]: (t["stage"], t["basis"], t["by"]) for t in stage_work.view(companion)["tasks"]}


def test_a_project_without_a_route_has_no_stages_to_work_on(project):
    companion, *_ = project
    assert stage_work.view(companion)["tasks"] == [] and stage_work.view(companion)["current"] is None
    with pytest.raises(ValueError, match="Маршрут не задан"):
        place_tasks(companion, "owner", {"T1": "software:tests"})


def test_a_task_nobody_placed_is_guessed_by_its_words_or_lies_on_the_current_stage(project):
    companion, *_ = project
    set_route(companion, "owner", "Вход", ["software"])
    where, view = _where(companion), stage_work.view(companion)
    assert view["current"] == "software:goal"
    assert where["T0"] == where["T1"] == ("software:goal", None, None), "no words: the current stage, and it says so"
    assert where["T2"] == ("software:tests", "words", None), "the title begins with the word"
    assert where["T3"] == ("software:goal", None, None), "a file name and a remark in brackets are not about the stage"
    assert where["T5"] == ("software:tests", "words", None), "the section speaks for its tasks"
    assert where["T7"][0] == "software:goal", "«тестов» in brackets does not make it a test"
    assert "T4" not in where and "T6" not in where and view["done_unplaced"] == 2, "finished work is not laid out by a guess"
    assert view["unplaced"] == 4 and view["stages"]["software:tests"]["tasks"] == 2
    [tests] = [s for s in view["sections"] if s["guess"]]
    assert (tests["title"], tests["name"], tests["guess"]) == ("**Тесты** и проверки", "Тесты и проверки", "software:tests")


def test_whose_word_decides_where_a_task_lies(project):
    companion, *_ = project
    set_route(companion, "owner", "Вход", ["software"])
    section = "Разное"
    place_tasks(companion, "agent:claude", sections={section: "software:implementation"})
    assert _where(companion)["T1"] == ("software:implementation", "section", "agent:claude")
    assert _where(companion)["T2"] == ("software:implementation", "section", "agent:claude"), "a word is stronger than a guess"
    assert _where(companion)["T4"][0] == "software:implementation", "a finished task shows on the stage named for its section"

    place_tasks(companion, "owner", sections={section: "software:requirements"})
    assert _where(companion)["T1"] == ("software:requirements", "section", "owner")
    said = place_tasks(companion, "agent:claude", {"T1": "software:tests"}, {section: "software:release", "": "software:goal"})
    assert said["kept"] == {"tasks": [], "sections": [section]}, "an agent does not move what the owner placed"
    assert _where(companion)["T1"] == ("software:tests", "task", "agent:claude"), "an agent's later word about one task"
    assert _where(companion)["T0"] == ("software:goal", "section", "agent:claude")
    place_tasks(companion, "owner", sections={section: "software:requirements"})
    assert _where(companion)["T1"][0] == "software:requirements", "the owner spoke of the whole section after that"

    place_tasks(companion, "owner", {"T1": "software:release"})
    work.take(companion, "claude", "T1", stage="software:tests")
    assert _where(companion)["T1"] == ("software:release", "task", "owner"), "taking a task does not move it either"
    assert place_tasks(companion, "agent:claude", {"T1": "software:tests"}) == {
        "event": None, "kept": {"tasks": ["T1"], "sections": []}}
    place_tasks(companion, "owner", {"T1": None}, {section: None})
    assert _where(companion)["T1"] == ("software:goal", None, None), "the words are taken back"

    before = changes.read_events(companion)
    work.take(companion, "claude", "T1", stage="software:tests")
    assert changes.read_events(companion) == before, "retry is a claim retry, not a second placement or take"
    assert _where(companion)["T1"] == ("software:goal", None, None)
    place_tasks(companion, "agent:claude", {"T1": "software:tests"})
    assert _where(companion)["T1"] == ("software:tests", "task", "agent:claude")


def test_a_bad_placement_changes_nothing(project):
    companion, *_ = project
    set_route(companion, "owner", "Вход", ["software"])
    before = changes.read_events(companion)
    for tasks, sections in (({"T1": "software:absent"}, None), ({"NOPE-1": "software:goal"}, None),
                            ({"stage.software.goal": "software:goal"}, None), (None, {"Нет такого": "software:goal"}),
                            ({"T1": "software:goal"}, {"Нет такого": None}), (None, None), ({}, {})):
        with pytest.raises(ValueError):
            place_tasks(companion, "owner", tasks, sections)
    for by in ("somebody", "agent:", "agent:../x", None):
        with pytest.raises(ValueError):
            place_tasks(companion, by, {"T1": "software:goal"})
    assert changes.read_events(companion) == before


def test_placements_outlive_a_rebuilt_route(project):
    companion, *_ = project
    first = set_route(companion, "owner", "Вход", ["software"])
    place_tasks(companion, "owner", {"T1": "software:release"}, {"": "software:tests"})
    second = set_route(companion, "owner", "Вход и выход", ["software"], cut=["software:release"])
    assert second["plan"] != first["plan"]
    assert _where(companion)["T0"] == ("software:tests", "section", "owner")
    assert _where(companion)["T1"][1] is None, "its stage is out of the route"
    set_route(companion, "owner", "Вход и выход", ["software"])
    assert _where(companion)["T1"] == ("software:release", "task", "owner"), "the stage is back, and so is the task"
    assert route_state(companion)["task_stages"] == {"T1": "software:release"}


def test_a_passed_stage_gets_no_guessed_tasks(project):
    companion, *_ = project
    state = set_route(companion, "owner", "Вход", ["software"])
    for stage in ("software:goal", "software:requirements", "software:architecture", "software:implementation", "software:tests"):
        target = next(s for s in state["stages"] if s["id"] == stage)["target"]
        result = work.record_manual_work(companion, target, "result", "Сделано")
        changes.record_owner_event(companion, "accept", target, "Принято", ref=result["id"])
    view = stage_work.view(companion)
    assert view["current"] not in ("software:tests", "software:goal")
    assert {t["stage"] for t in view["tasks"]} <= {view["current"], "software:release"}, "an accepted stage is not reopened by a guess"
    place_tasks(companion, "owner", {"T1": "software:tests"})
    assert _where(companion)["T1"][0] == "software:tests", "but the owner may still say so"


def test_a_task_shows_its_state_and_what_waits_for_the_owner_comes_first(project):
    companion, *_ = project
    set_route(companion, "owner", "Вход", ["software"])
    work.take(companion, "claude", "T1")
    work.report(companion, "claude", "T7", "Проверил откат")
    made = changes.record_owner_event(companion, "create", None, "Задача владельца")["target"]
    changes.record_owner_event(companion, "cancel", "T0", "Не нужно")
    tasks = stage_work.view(companion)["tasks"]
    states = {t["id"]: t["status"] for t in tasks}
    assert tasks[0]["id"] == "T7" and states["T7"] == "review" and states["T1"] == "in_progress"
    assert states[made] == "open" and next(t for t in tasks if t["id"] == made)["section"] is None
    assert "T0" not in states, "a cancelled task is not work of a stage"
    assert stage_work.view(companion)["stages"]["software:goal"]["tasks_review"] == 1


def test_a_thing_lies_on_the_stage_of_the_step_it_stands_on(project):
    companion, *_ = project
    set_route(companion, "owner", "Игра", ["game"])
    tid = conveyor.add_thing(companion, "owner", "level", "Кухня")["target"]
    kind = next(k for k in ProductionTracks().conveyor_spec("game")["kinds"] if k["id"] == "level")

    def thing():
        [row] = stage_work.view(companion)["things"]
        return row

    assert (thing()["stage"], thing()["station"], thing()["step"]) == ("game:vertical_slice", "new", kind["steps"][0]["title"])
    for step in kind["steps"]:
        if step["id"] == "dressing":
            break
        conveyor.step_action(companion, "owner", tid, step["id"], "skip")
    assert (thing()["stage"], thing()["step_id"]) == ("game:asset_pipeline", "dressing")
    conveyor.step_action(companion, "agent:claude", tid, "dressing", "submit", "Мебель", files=["a.png"])
    counts = stage_work.view(companion)["stages"]["game:asset_pipeline"]
    assert (counts["things"], counts["things_review"], counts["things_done"]) == (1, 1, 0)

    set_route(companion, "owner", "Игра покороче", ["game"], cut=["game:asset_pipeline"])
    assert thing()["stage"] == "game:integration", "no such stage in a short route: the nearest later one"


def test_the_tracks_name_a_stage_for_every_step_and_words_for_their_stages():
    tracks = ProductionTracks()
    for track in ("game", "film", "software", "plugin", "firmware", "cad", "print"):
        ids = tracks.stage_ids(track)
        for kind in tracks.conveyor_spec(track)["kinds"]:
            assert "stage" not in kind and all(step["stage"] in ids for step in kind["steps"]), (track, kind["id"])
            order = [ids.index(step["stage"]) for step in kind["steps"]]
            assert order == sorted(order), f"{track}/{kind['id']}: a thing does not go back along the route"
        used = [word for stage in ids for word in tracks.stage_words(stage)]
        assert used and len(used) == len(set(used)), f"{track}: one word speaks of one stage"


def test_a_step_cannot_name_a_stage_the_track_does_not_have():
    raw = (Path(service.__file__).parent / "catalog" / "print.json").read_text(encoding="utf-8")
    TrackSpec.model_validate_json(raw)
    with pytest.raises(ValueError, match="unknown stage"):
        TrackSpec.model_validate_json(raw.replace('"stage": "slicing"', '"stage": "absent"'))


def test_the_owner_places_tasks_from_the_studio(project):
    companion, pid, db, product = project
    set_route(companion, "owner", "Вход", ["software"])
    app = create_app(db_path=db)
    client, url = owner_client(app), f"/api/connected/{pid}/route"
    before = (product / "TASKS.md").read_bytes()
    assert TestClient(app).post(url + "/place", json={"tasks": {"T1": "software:tests"}}).status_code in (401, 403)
    assert client.get(url).json()["work"]["unplaced"] == 4
    made = client.post(url + "/place", json={"tasks": {"T1": "software:release"}, "sections": {"Разное": "software:tests"}})
    assert made.status_code == 200, made.text
    assert {t["id"]: t["stage"] for t in made.json()["tasks"]}["T1"] == "software:release"
    assert client.get(url).json()["work"] == made.json()
    [event] = [e for e in changes.read_events(companion) if e["kind"] == "tasks_placed"]
    assert event["by"] == "owner" and event["text"] == "раздел «Разное» → «Тесты и пользовательский сценарий»; T1 → «Выпуск»"
    shown = {t["id"]: t["stage_id"] for t in client.get(f"/api/connected/{pid}/timeline").json()["tasks"]}
    assert (shown["T1"], shown["T2"], shown["T5"]) == ("software:release", "software:tests", None), "a guess is not told as a fact"
    for bad in ({"tasks": {"T1": "release"}}, {"tasks": {"T1": "software:absent"}}, {}, {"by": "agent:x", "tasks": {"T1": None}}):
        assert client.post(url + "/place", json=bad).status_code == 422, bad
    assert (product / "TASKS.md").read_bytes() == before
    assert owner_route("POST", url + "/place") and pc_owner_route("POST", url + "/place")
    assert not owner_route("POST", url) and not owner_route("POST", url + "/place/x")


def test_an_agent_sees_the_work_of_the_stages_and_places_tasks(project):
    companion, *_ = project
    set_route(companion, "owner", "Вход", ["software"])
    place_tasks(companion, "owner", {"T1": "software:requirements"})

    async def steps(session):
        before = _text(await session.call_tool("project_route", {}))
        listed = _text(await session.call_tool("place_tasks", {}))
        done = _text(await session.call_tool("place_tasks", {"sections": {"": "software:goal", "Разное": "software:implementation"},
                                                            "tasks": {"T1": "software:tests"}}))
        bad = await session.call_tool("place_tasks", {"tasks": {"T1": "software:absent"}})
        return before, listed, done, bad

    before, listed, done, bad = asyncio.run(_session_run(companion, steps))
    assert "Этап не указан у задач: 3; пока они считаются на software:goal" in before and "| задач 3" in before
    assert '"**Тесты** и проверки": 1, этап не указан, похоже на software:tests' in listed
    assert "- T0 | Задача вне разделов | раздел \"\"" in listed and "- T2 | " in listed, "single tasks are named by ID"
    assert "- T1 | " not in listed, "the owner has placed it"
    assert "Без этапа осталось задач: 1" in done and "так разложил владелец: T1" in done
    assert bad.isError if hasattr(bad, "isError") else bad.is_error
    assert _where(companion)["T1"][0] == "software:requirements" and _where(companion)["T3"][0] == "software:implementation"


def test_placing_can_be_given_to_an_agent(project):
    companion, *_ = project
    with pytest.raises(ValueError, match="Маршрут не задан"):
        runs.resolve_item(companion, "place", None)
    set_route(companion, "owner", "Вход", ["software"])
    own = changes.record_owner_event(companion, "create", None, "Позвонить заказчику")["target"]
    place_tasks(companion, "owner", sections={"Разное": "software:implementation"})
    item = runs.resolve_item(companion, "place", None)
    text = runs.build_prompt(companion, item, "", False, Path("."))
    assert '"**Тесты** и проверки": 1, этап не указан, похоже на software:tests' in text and "place_tasks" in text
    assert "- T5 | " in text and f"- {own} | Позвонить заказчику | не из файла задач" in text, "every task by its ID"
    assert '"Разное"' not in "\n".join(item["lines"]), "what the owner placed is not handed out"
    place_tasks(companion, "owner", {own: "software:goal"}, {"": "software:goal"})
    place_tasks(companion, "agent:claude", sections={"Перед выпуском (не раньше тестов)": "software:release"})
    assert stage_work.view(companion)["unplaced"] == 0
    assert "- T5 | " in "\n".join(runs.resolve_item(companion, "place", None)["lines"]), "a guess is not a word"
    place_tasks(companion, "agent:claude", {"T5": "software:tests"})
    with pytest.raises(ValueError, match="уже разложены"):
        runs.resolve_item(companion, "place", None)
    assert runs.resolve_item(companion, "place", None, again=True)["title"], "the owner may go on with the conversation"


def test_the_list_for_an_agent_comes_in_parts_and_finds_any_open_task(project):
    companion, *_ = project
    set_route(companion, "owner", "Вход", ["software"])
    place_tasks(companion, "agent:claude", {"T1": "software:tests"})
    work = stage_work.view(companion)
    first, second = stage_work.laying(work, limit=3), stage_work.laying(work, offset=3, limit=3)
    ids = [line.split(" | ")[0][2:] for line in first + second if " | " in line]
    assert sorted(ids) == ["T0", "T2", "T3", "T5", "T7"] and len(set(ids)) == 5, "every task nobody placed, once"
    assert first[-1] == "Дальше: place_tasks(offset=3)" and "Дальше" not in second[-1]
    assert stage_work.laying(work, find="ВХОДА") == [
        "Задачи по запросу: 1", '- T1 | Кнопка входа | раздел "Разное" | этап software:tests (agent:claude)']
    assert stage_work.laying(work, find="такой нет") == []


def test_a_stage_taken_out_does_not_lock_the_owners_tasks(project):
    companion, *_ = project
    set_route(companion, "owner", "Вход", ["software"])
    place_tasks(companion, "agent:old", {"T1": "software:goal"})
    place_tasks(companion, "owner", {"T1": "software:release"}, {"Разное": "software:release"})
    set_route(companion, "owner", "Вход", ["software"], cut=["software:release"])
    assert _where(companion)["T1"][1] is None, "what an agent said before the owner's word does not come back"
    done = place_tasks(companion, "agent:claude", {"T1": "software:tests"}, {"Разное": "software:implementation"})
    assert done["kept"] == {"tasks": [], "sections": []}
    assert _where(companion)["T1"] == ("software:tests", "task", "agent:claude")
    assert _where(companion)["T3"] == ("software:implementation", "section", "agent:claude")
    set_route(companion, "owner", "Вход", ["software"])
    assert _where(companion)["T1"] == _where(companion)["T3"][:1] + ("task", "owner"), "the stage is back: the owner's word stands"
