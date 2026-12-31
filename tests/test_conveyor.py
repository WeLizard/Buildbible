"""The conveyor (V-91): things of a project go through the steps of their kind; the owner decides on takes."""
import asyncio

import pytest

from buildbible.onboarding import changes, conveyor
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.attention import attention
from buildbible.onboarding.route import set_route
from buildbible.server.app import create_app
from buildbible.tracks.service import ProductionTracks
from conftest import owner_client
from test_mcp_server import _field, _session_run, _text
from test_route_studio import _product

AGENT = "agent:claude"


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.delenv("BUILDBIBLE_TRACKS_DIR", raising=False)
    companion = tmp_path / "companion"
    pid = adopt_project(_product(tmp_path), companion, db_path=tmp_path / "bb.db")["project_id"]
    set_route(companion, "owner", "Игра", ["game"])
    return companion, pid


def _thing(companion, tid):
    return conveyor.thing(companion, tid)


def _take(companion, tid, step):
    return next(s for s in _thing(companion, tid)["steps"] if s["id"] == step)["takes"][-1]["id"]


def _steps(companion, tid):
    return [s["state"] for s in _thing(companion, tid)["steps"]]


def test_every_built_in_track_says_what_its_project_is_made_of():
    tracks = ProductionTracks()
    for track_id in ("game", "film", "software", "plugin", "firmware", "cad", "print"):
        spec = tracks.conveyor_spec(track_id)
        assert spec and spec["kinds"], track_id
        stations = {p["station"] for p in spec["parts"]}
        assert {"product", "release"} <= stations, f"{track_id}: the belt ends with a look in the product and a release"
        assert all(k["steps"][-1]["look"] for k in spec["kinds"]), f"{track_id}: the last step says how to look"


def test_a_project_without_a_route_has_no_conveyor(tmp_path, monkeypatch):
    monkeypatch.delenv("BUILDBIBLE_TRACKS_DIR", raising=False)
    companion = tmp_path / "companion"
    adopt_project(_product(tmp_path), companion, db_path=tmp_path / "bb.db")
    assert conveyor.state(companion)["enabled"] is False
    with pytest.raises(conveyor.ConveyorError, match="маршрут"):
        conveyor.add_thing(companion, "owner", "prop", "Меч")


def test_a_thing_goes_down_the_belt_by_the_owners_decisions(game):
    companion, _ = game
    tid = conveyor.add_thing(companion, "owner", "ui", "Главное меню")["target"]
    assert _thing(companion, tid)["station"] == "new" and _steps(companion, tid) == ["no"] * 4

    conveyor.step_action(companion, AGENT, tid, "sketch", "start")
    assert _thing(companion, tid)["station"] == "work" and _thing(companion, tid)["steps"][0]["who"] == AGENT
    conveyor.step_action(companion, AGENT, tid, "sketch", "submit", "Три кнопки", files=["ui/menu.png"])
    view = _thing(companion, tid)
    assert view["station"] == "review" and view["ai"], "an agent's take is marked as made by AI"
    first = _take(companion, tid, "sketch")
    waits = [i for i in attention(companion)["items"] if i["kind"] == "conveyor_review"]
    assert [(i["target"], i["result"]) for i in waits] == [(f"{tid}/sketch", first)]

    with pytest.raises(PermissionError):
        conveyor.step_action(companion, AGENT, tid, "sketch", "accept", ref=first)
    with pytest.raises(conveyor.ConveyorError, match="Назови вариант"):
        conveyor.step_action(companion, "owner", tid, "sketch", "accept")

    conveyor.step_action(companion, "owner", tid, "sketch", "redo", "Кнопки мелкие", ref=first)
    sketch = _thing(companion, tid)["steps"][0]
    assert sketch["state"] == "redo" and sketch["takes"][0]["comment"] == "Кнопки мелкие"
    assert _thing(companion, tid)["station"] == "work"

    conveyor.step_action(companion, AGENT, tid, "sketch", "submit", "Крупнее")
    second = _take(companion, tid, "sketch")
    with pytest.raises(conveyor.ConveyorError, match="новый вариант"):
        conveyor.step_action(companion, "owner", tid, "sketch", "accept", ref=first)
    conveyor.step_action(companion, AGENT, tid, "sketch", "checks", "идут", result="run")
    assert _thing(companion, tid)["station"] == "checks"
    conveyor.step_action(companion, AGENT, tid, "sketch", "checks", "текст не влезает", result="bad")
    with pytest.raises(conveyor.ConveyorError, match="проверки"):
        conveyor.step_action(companion, "owner", tid, "sketch", "accept", ref=second)
    assert not [i for i in attention(companion)["items"] if i["kind"] == "conveyor_review"], \
        "a take that failed its checks does not reach the owner"
    conveyor.step_action(companion, AGENT, tid, "sketch", "submit", "Текст влезает")
    third = _take(companion, tid, "sketch")
    conveyor.step_action(companion, AGENT, tid, "sketch", "checks", "чисто", result="ok")
    conveyor.step_action(companion, "owner", tid, "sketch", "comment", "Хорошо")
    conveyor.step_action(companion, "owner", tid, "sketch", "accept", ref=third)
    sketch = _thing(companion, tid)["steps"][0]
    assert sketch["state"] == "ok" and [t["state"] for t in sketch["takes"]] == ["rej", "old", "acc"]
    assert sketch["comments"][0]["ref"] == third, "a comment belongs to the take it was written on"

    # The owner did the next steps himself: no take, his word closes them.
    conveyor.step_action(companion, "owner", tid, "mockup", "accept")
    conveyor.step_action(companion, "owner", tid, "in_engine", "skip")
    view = _thing(companion, tid)
    assert view["station"] == "product" and view["steps"][3]["look"], "the last step is a look in the product"
    look, = [i for i in attention(companion)["items"] if i["kind"] == "conveyor_product"]
    assert look["target"] == f"{tid}/check" and look["at"] == view["steps"][2]["decision"]["at"], "it waits since his last decision"
    conveyor.step_action(companion, "owner", tid, "check", "accept")
    view = _thing(companion, tid)
    assert view["station"] == "published" and view["version"] == 1

    conveyor.step_action(companion, "owner", tid, "check", "reopen", "Поменяли шрифт")
    assert _thing(companion, tid)["station"] == "product" and _thing(companion, tid)["version"] == 1
    conveyor.step_action(companion, "owner", tid, "check", "accept")
    assert _thing(companion, tid)["version"] == 2, "a fix after publication is the next version"
    with pytest.raises(conveyor.ConveyorError, match="закрыт"):
        conveyor.step_action(companion, AGENT, tid, "check", "submit", "ещё")


def test_a_thing_goes_stale_when_what_it_uses_gets_a_new_version(game):
    companion, _ = game
    hero = conveyor.add_thing(companion, "owner", "ui", "Шрифт")["target"]
    menu = conveyor.add_thing(companion, "owner", "ui", "Меню", uses=[hero])["target"]
    for step in ("sketch", "mockup", "in_engine", "check"):
        conveyor.step_action(companion, "owner", hero, step, "accept")
    conveyor.step_action(companion, "owner", menu, "sketch", "accept")
    assert _thing(companion, menu)["station"] == "work"

    conveyor.step_action(companion, "owner", hero, "mockup", "reopen")
    with pytest.raises(conveyor.ConveyorError, match="не устарела"):
        conveyor.recheck(companion, menu)
    conveyor.step_action(companion, "owner", hero, "mockup", "accept")
    view = _thing(companion, menu)
    assert view["station"] == "stale" and view["uses"][0]["version"] == 2 and view["uses"][0]["seen"] == 1
    stale, = [i for i in attention(companion)["items"] if i["kind"] == "conveyor_stale"]
    assert stale["thing"] == menu and stale["at"] == _thing(companion, hero)["published"][-1]["at"], "it waits since the new version came out"
    conveyor.recheck(companion, menu, "keep")
    assert _thing(companion, menu)["station"] == "work"
    with pytest.raises(conveyor.ConveyorError, match="Нет вещей"):
        conveyor.add_thing(companion, "owner", "ui", "Сирота", uses=["t-00000000"])


def test_a_take_on_decision_stays_the_owners_and_steps_move_only_forward(game):
    companion, _ = game
    tid = conveyor.add_thing(companion, "owner", "ui", "Меню")["target"]
    conveyor.step_action(companion, AGENT, tid, "sketch", "submit", "Первый")
    first = _take(companion, tid, "sketch")
    with pytest.raises(conveyor.ConveyorError, match="ждёт решения"):
        conveyor.step_action(companion, AGENT, tid, "sketch", "start")
    assert _steps(companion, tid)[0] == "wait", "an agent cannot take a take off the owner's list"
    conveyor.step_action(companion, AGENT, tid, "sketch", "submit", "Второй")
    conveyor.step_action(companion, AGENT, tid, "sketch", "checks", "идут", result="run")
    second = _take(companion, tid, "sketch")
    with pytest.raises(conveyor.ConveyorError, match="ещё идут"):
        conveyor.step_action(companion, "owner", tid, "sketch", "accept", ref=second)
    conveyor.step_action(companion, "owner", tid, "sketch", "comment", "Про первый", ref=first)
    assert _thing(companion, tid)["steps"][0]["comments"][0]["ref"] == first
    conveyor.step_action(companion, AGENT, tid, "sketch", "checks", "чисто", result="ok")
    conveyor.step_action(companion, "owner", tid, "sketch", "accept", ref=second)
    with pytest.raises(conveyor.ConveyorError, match="открой его заново"):
        conveyor.step_action(companion, "owner", tid, "sketch", "redo", "ещё раз")
    with pytest.raises(conveyor.NoThing):
        conveyor.step_action(companion, "owner", "t-00000000", "sketch", "start")


def test_one_redone_step_does_not_refresh_a_stale_thing_and_a_take_shows_before_staleness(game):
    companion, _ = game
    font = conveyor.add_thing(companion, "owner", "ui", "Шрифт")["target"]
    menu = conveyor.add_thing(companion, "owner", "ui", "Меню", uses=[font])["target"]
    for step in ("sketch", "mockup", "in_engine", "check"):
        conveyor.step_action(companion, "owner", font, step, "accept")
    conveyor.step_action(companion, "owner", menu, "sketch", "accept")
    conveyor.step_action(companion, "owner", menu, "mockup", "accept")
    conveyor.step_action(companion, "owner", font, "check", "reopen")
    conveyor.step_action(companion, "owner", font, "check", "accept")
    assert _thing(companion, menu)["station"] == "stale"

    conveyor.step_action(companion, "owner", menu, "mockup", "reopen")
    conveyor.step_action(companion, AGENT, menu, "mockup", "submit", "На новом шрифте")
    view = _thing(companion, menu)
    assert view["station"] == "review", "a take on decision is shown even when the thing is stale"
    assert [i["thing"] for i in attention(companion)["items"] if i["kind"] == "conveyor_review"] == [menu]
    conveyor.step_action(companion, "owner", menu, "mockup", "accept", ref=_take(companion, menu, "mockup"))
    view = _thing(companion, menu)
    assert view["station"] == "stale" and view["uses"][0]["seen"] == 1, \
        "the sketch was still accepted on the old font"
    conveyor.recheck(companion, menu)
    assert _thing(companion, menu)["station"] == "work"
    with pytest.raises(conveyor.ConveyorError, match="круг"):
        conveyor.change_thing(companion, "owner", font, uses=[menu])


def test_a_release_names_the_published_versions(game):
    companion, _ = game
    with pytest.raises(conveyor.ConveyorError, match="нечего"):
        conveyor.make_release(companion, "v0.1")
    tid = conveyor.add_thing(companion, "owner", "text", "Пролог")["target"]
    for step in ("draft", "edit", "in_game", "translation"):
        conveyor.step_action(companion, "owner", tid, step, "accept")
    conveyor.make_release(companion, "v0.1", "первый показ")
    with pytest.raises(conveyor.ConveyorError, match="уже есть"):
        conveyor.make_release(companion, "v0.1")
    view = conveyor.state(companion)
    assert view["releases"][0]["things"] == [{"id": tid, "name": "Пролог", "version": 1}]
    assert view["counts"]["release"] == "v0.1"
    assert next(p for p in view["composition"] if p["id"] == "release")["value"] == "v0.1"
    assert next(p for p in view["composition"] if p["id"] == "content") == {
        "id": "content", "title": next(p["title"] for p in view["parts"] if p["id"] == "content"),
        "note": next(p.get("note", "") for p in view["parts"] if p["id"] == "content"), "station": None,
        "done": 1, "total": 1}


def test_conveyor_events_have_labels_and_owner_decisions_by_others_do_not_count(game):
    companion, _ = game
    assert set(changes.CONVEYOR_KINDS) <= set(changes.EVENT_LABELS)
    tid = conveyor.add_thing(companion, "owner", "prop", "Меч")["target"]
    # A forged accept written into the journal by an agent is ignored.
    changes._record(companion, AGENT, "step_accepted", f"{tid}/concept", "сам принял")
    assert _steps(companion, tid)[0] == "no"


def test_the_studio_drives_the_conveyor(game, tmp_path):
    companion, pid = game
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    view = client.get(f"/api/connected/{pid}/conveyor").json()
    assert view["enabled"] and view["things"] == [] and view["milestone"]["total"] > 0
    assert all(set(c) == {"title", "met"} for c in view["milestone"]["criteria"])
    made = client.post(f"/api/connected/{pid}/conveyor/things", json={"kind": "prop", "name": "Щит"})
    assert made.status_code == 201
    tid = made.json()["thing"]["id"]
    bad = client.post(f"/api/connected/{pid}/conveyor/things", json={"kind": "nope", "name": "Х"})
    assert bad.status_code == 409 and "вида" in bad.json()["detail"]
    started = client.post(f"/api/connected/{pid}/conveyor/things/{tid}/steps/concept", json={"action": "start"})
    assert started.json()["steps"][0]["who"] == "owner"
    done = client.post(f"/api/connected/{pid}/conveyor/things/{tid}/steps/concept", json={"action": "accept"})
    assert done.json()["steps"][0]["state"] == "ok"
    renamed = client.patch(f"/api/connected/{pid}/conveyor/things/{tid}", json={"name": "Круглый щит", "temp": True})
    assert renamed.json()["name"] == "Круглый щит" and renamed.json()["temp"] is True
    assert client.post(f"/api/connected/{pid}/conveyor/things/t-zz/steps/concept",
                       json={"action": "start"}).status_code == 404
    assert client.post(f"/api/connected/{pid}/conveyor/things/t-00000000/steps/concept",
                       json={"action": "start"}).status_code == 404
    assert client.delete(f"/api/connected/{pid}/conveyor/things/{tid}").status_code == 200
    assert client.get(f"/api/connected/{pid}/conveyor").json()["things"] == []


def test_an_agent_works_the_conveyor_through_mcp_and_cannot_accept(game):
    companion, _ = game

    async def steps(session):
        tools = {t.name for t in (await session.list_tools()).tools}
        made = _text(await session.call_tool("add_thing", {"kind": "sound", "name": "Шаги по снегу"}))
        tid = made.split(":")[0]
        await session.call_tool("conveyor_step", {"thing": tid, "step": "brief", "action": "submit",
                                                  "text": "Задание готово", "files": ["sound/brief.md"]})
        refused = await session.call_tool("conveyor_step", {"thing": tid, "step": "brief", "action": "accept"})
        state = _text(await session.call_tool("conveyor_state", {}))
        return tools, tid, refused, state

    tools, tid, refused, state = asyncio.run(_session_run(companion, steps))
    assert {"conveyor_state", "add_thing", "conveyor_step"} <= tools
    assert _field(refused, "isError") is True and "владелец" in _text(refused)
    assert f"{tid} [sound] Шаги по снегу @review" in state and "brief:wait" in state
    assert _thing(companion, tid)["steps"][0]["takes"][0]["files"] == ["sound/brief.md"]


def test_the_conveyor_works_through_the_owners_gateway():
    from buildbible.server.public_policy import owner_route
    base = "/api/connected/proj/conveyor"
    assert owner_route("GET", base)
    for method, path in (("POST", "/things"), ("POST", "/things/t-0123abcd/steps/in_engine"),
                         ("POST", "/things/t-0123abcd/recheck"), ("POST", "/releases"),
                         ("PATCH", "/things/t-0123abcd"), ("DELETE", "/things/t-0123abcd")):
        assert owner_route(method, base + path), (method, path)
    assert not owner_route("POST", base + "/things/t-0123abcd/steps/../x")
    assert not owner_route("DELETE", base + "/releases")


def test_a_card_shows_the_latest_picture_of_the_thing_and_how_far_it_went(game, tmp_path):
    companion, _ = game
    product = changes.source_path(companion, "product")
    (product / "ui").mkdir(exist_ok=True)
    for name in ("menu.png", "menu2.webp"):
        (product / "ui" / name).write_bytes(b"picture")
    (product.parent / "outside.png").write_bytes(b"picture")
    tid = conveyor.add_thing(companion, "owner", "ui", "Главное меню")["target"]
    view = _thing(companion, tid)
    assert view["cover"] is None and view["progress"] == {"done": 0, "total": 4}

    conveyor.step_action(companion, AGENT, tid, "sketch", "start")
    conveyor.step_action(companion, AGENT, tid, "sketch", "submit", "Три кнопки", files=["ui/menu.png", "notes.md"])
    assert _thing(companion, tid)["cover"] == "ui/menu.png", "a picture of the take, not any file"
    conveyor.step_action(companion, "owner", tid, "sketch", "redo", "Кнопки мелкие", ref=_take(companion, tid, "sketch"))
    assert _thing(companion, tid)["cover"] is None, "a returned take is not the cover"

    conveyor.step_action(companion, AGENT, tid, "sketch", "submit", "Крупнее",
                         files=["ui/menu2.webp", "../outside.png", "ui/missing.png"])
    assert _thing(companion, tid)["cover"] == "ui/menu2.webp", "a missing file and one outside the project are skipped"
    conveyor.step_action(companion, "owner", tid, "sketch", "accept", ref=_take(companion, tid, "sketch"))
    view = _thing(companion, tid)
    assert view["cover"] == "ui/menu2.webp" and view["progress"] == {"done": 1, "total": 4}
    assert conveyor._covers([{"takes": [{"n": 1, "state": "acc", "files": ["a.png"]},
                                        {"n": 2, "state": "cur", "files": ["b.PNG"]}]}]) == ["a.png", "b.PNG"], \
        "the accepted take first, the newest after it"


def test_a_thing_keeps_its_idea_from_the_start_to_the_owners_card(game, tmp_path):
    companion, pid = game
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    made = client.post(f"/api/connected/{pid}/conveyor/things",
                       json={"kind": "prop", "name": "Щит", "idea": "Круглый деревянный щит героя, держится в левой руке"})
    tid = made.json()["thing"]["id"]
    assert made.json()["thing"]["idea"].startswith("Круглый деревянный")
    changed = client.patch(f"/api/connected/{pid}/conveyor/things/{tid}", json={"idea": "Щит с окованным краем"})
    assert changed.json()["idea"] == "Щит с окованным краем" and changed.json()["name"] == "Щит"
    event = changes.read_events(companion)[-1]
    assert (event["kind"], event["text"]) == ("thing_changed", "записан замысел")
    assert client.post(f"/api/connected/{pid}/conveyor/things",
                       json={"kind": "prop", "name": "Х", "idea": "x" * 5000}).status_code == 422
    plain = conveyor.add_thing(companion, "owner", "prop", "Без замысла")["target"]
    assert _thing(companion, plain)["idea"] == "", "a thing added before ideas existed reads as having none"

    async def told(session):
        await session.call_tool("add_thing", {"kind": "sound", "name": "Скрип щита", "idea": "Короткий скрип ремня"})
        return _text(await session.call_tool("conveyor_state", {}))

    state = asyncio.run(_session_run(companion, told))
    assert "idea: Щит с окованным краем" in state and "idea: Короткий скрип ремня" in state, \
        "an agent reads what each thing should become"
