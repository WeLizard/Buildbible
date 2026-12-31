"""«Памятка агенту»: the memo of a tool — the shipped text, the owner's words, what an agent may do there (V-120)."""
import asyncio
import json
import re

import pytest
from fastapi.testclient import TestClient

from buildbible.core.exceptions import OptimisticLockError
from buildbible.extensions.workbench import review_board, review_iterations
from buildbible.onboarding import engines, jobs, tool_guides
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from buildbible.server.public_policy import owner_route, pc_owner_route
from conftest import owner_client
from test_mcp_server import _session_run, _text


@pytest.fixture
def place(tmp_path):
    """A connected project in a Studio of its own: (state folder, companion)."""
    product, state = tmp_path / "product", tmp_path / "state"
    (product / "takes").mkdir(parents=True)
    (product / "takes" / "a01_walk.mp4").write_bytes(b"film")
    companion = tmp_path / "companion"
    adopt_project(product, companion, project_id="demo", db_path=state / "buildbible.db")
    jobs.load_operations(state)
    yield state, companion
    jobs.load_operations(None)


def test_every_tool_of_the_studio_has_a_memo(place):
    state, companion = place
    shipped = {e.id: e for e in tool_guides.entries(companion)}
    for tool in ("motion-studio", "review-board", "image-3d", "mesh-check", "sound-fx", "textures", "video-gif", "world"):
        assert len(shipped[tool].guide) > 200, tool
    for entry in shipped.values():
        assert entry.title and entry.about and not entry.guide.startswith("operations:"), entry.id


def test_a_memo_names_only_what_exists(place):
    state, companion = place
    tools = {e.id: e for e in tool_guides.entries(companion)}
    # The rig bench is a mode of Motion Studio, named as an iteration filter.
    known = {*tools, *jobs.OPERATIONS, *engines.ENGINES, review_iterations.RIG_SCHEMA.partition("/")[0]}
    for one in tools.values():
        named = {n for n in re.findall(r"[`\"]([a-z0-9]+(?:-[a-z0-9]+)+)[`\"]", one.guide)}
        assert named <= known, f"{one.id}: {sorted(named - known)}"
        assert set(getattr(one.tool, "agent_operations", ())) <= set(jobs.OPERATIONS), one.id
        text = tool_guides.told(companion, one.id, state)
        assert all(f"- {name} — " in text for name in tool_guides._actions(one))
    # the way through the bench names the outputs the next step takes
    way = tools["motion-studio"].guide
    assert "motion_glb" in way and "motion_glb" in jobs.OPERATIONS["video-to-motion"].outputs
    assert "clip_glb" in way and "clip_glb" in jobs.OPERATIONS["motion-carry"].outputs


def test_the_list_leads_to_the_memo_and_the_memo_to_the_operation(place):
    state, companion = place
    listed = tool_guides.help_text(companion, state)
    assert "motion-studio «Анимация персонажа»" in listed and "face-capture" not in listed  # a part of «Лицо из видео»
    assert "video-keyframes" in listed.splitlines()[-1]
    memo = tool_guides.help_text(companion, state, "motion-studio")
    # The guide includes examples such as auto_balance with hold_feet disabled.
    # Only the generated operation list must stay short. Individual help gives the fields.
    catalogue = memo.split("## Операции\n", 1)[1]
    assert "motion-carry «Перенести движение и проверить»" in catalogue and "hold_feet" not in catalogue
    assert "motion-film «Снять ролик с персонажем»" in catalogue and "audio_start_s" not in catalogue
    film = tool_guides.help_text(companion, state, "motion-studio", "motion-film")
    assert "audio_start_s:" in film and "shots:" in film and "sync:" in film
    whole = tool_guides.help_text(companion, state, "motion-studio", "motion-carry")
    assert "hold_feet: boolean, по умолчанию true" in whole and "frames: integer 2…16" in whole
    assert '"both" (в обеих, правая ближе к голове предмета)' in whole  # a choice is told by its meaning, not by its key alone
    assert "film (видео клипа рядом с роликом (.mp4)) — не всегда" in whole  # what may be missing is named too: nobody asks for what he has not heard of
    assert "two-view" in tool_guides.help_text(companion, state, operation="video-to-motion")
    with pytest.raises(FileNotFoundError, match="motion-studio"):
        tool_guides.help_text(companion, state, "nothing")
    with pytest.raises(ValueError, match="motion-carry"):
        tool_guides.help_text(companion, state, "motion-studio", "video-compress")


def test_the_owners_words_come_first_and_stay_in_their_project(place, tmp_path):
    state, companion = place
    tool_guides.save_note("everywhere", "textures", "Сначала ищи в библиотеке.\r\n", "", state, companion)
    tool_guides.save_note("project", "textures", "Стены — только кирпич.", "", state, companion)
    text = tool_guides.told(companion, "textures", state)
    assert text.index("## Слова владельца") < text.index("Сначала ищи в библиотеке.") < text.index("Стены — только кирпич.") < text.index("## Порядок")
    assert "textures «Текстуры»" in tool_guides.catalogue(companion, state) and "[есть слова владельца]" in tool_guides.catalogue(companion, state)
    other = tmp_path / "other"
    (other / ".buildbible").mkdir(parents=True)
    assert tool_guides.note("project", "textures", state, other)["text"] == ""
    assert tool_guides.note("everywhere", "textures", state, other)["text"] == "Сначала ищи в библиотеке."


def test_words_changed_meanwhile_are_not_overwritten(place):
    state, companion = place
    first = tool_guides.save_note("everywhere", "textures", "первые", "", state, companion)
    with pytest.raises(OptimisticLockError):
        tool_guides.save_note("everywhere", "textures", "вторые", "", state, companion)
    assert tool_guides.note("everywhere", "textures", state, companion) == first
    gone = tool_guides.save_note("everywhere", "textures", "  ", first["sha"], state, companion)
    assert gone["text"] == "" and "Слова владельца" not in tool_guides.told(companion, "textures", state)
    tool_guides.save_note("everywhere", "textures", "снова", gone["sha"], state, companion)
    with pytest.raises(ValueError, match="12000"):
        tool_guides.save_note("project", "textures", "я" * 12_001, "", state, companion)
    with pytest.raises(FileNotFoundError):
        tool_guides.save_note("project", "../../x", "я", "", state, companion)


def test_an_agent_acts_in_its_own_project_and_name(place):
    state, companion = place
    key = "product:takes/a01_walk.mp4"
    with pytest.raises(ValueError, match="принят"):
        tool_guides.use(companion, "scout", "review-board", "add_movement_step", {"code": "a01", "stage": 1, "item_key": key}, state)
    review_board._run_action("set_movement_route", {"project_id": "demo", "code": "a01", "required": [1, 2, 3], "reason": "Готовый захват"}, state)
    tool_guides.use(companion, "scout", "review-board", "check_movement_stage", {"code": "a01", "stage": 1}, state)
    tool_guides.use(companion, "scout", "review-board", "add_movement_step", {"code": "a01", "stage": 1, "item_key": key, "note": "снято"}, state)
    found = json.loads(tool_guides.use(companion, "scout", "review-board", "list_movements", {"code": "a01"}, state))
    assert found["movements"][0]["steps"][1][0]["note"] == "снято" and found["movements"][0]["now"]["need"] == "review"
    assert '""' not in json.dumps(found) and found["movements"][0]["steps"][1][0]["stale"] is False  # a plain «нет» is an answer
    said = json.loads(tool_guides.use(companion, "scout", "review-board", "add_agent_comment",
                                      {"item_key": key, "observation": "стопы стоят", "agent": "владелец"}, state))
    assert said["entry"]["agent"] == "scout"
    remark = review_board._run_action("save_remark", {"project_id": "demo", "item_key": key, "remark": {"at": 1.0, "text": "рука"}}, state)["entry"]["remarks"][0]
    later = companion / "assets" / "again.mp4"
    later.parent.mkdir(exist_ok=True)
    later.write_bytes(b"x")
    closed = json.loads(tool_guides.use(companion, "scout", "review-board", "close_remark",
                                        {"item_key": key, "remark_id": remark["id"], "fixed_in": "companion:assets/again.mp4", "text": "переставлена"}, state))
    assert closed["remark"]["done"] is True and closed["remark"]["fixed"]["agent"] == "scout"
    with pytest.raises(ValueError, match="только со своим проектом"):
        tool_guides.use(companion, "scout", "review-board", "list_movements", {"project_id": "another"}, state)
    with pytest.raises(ValueError, match="нет"):
        tool_guides.use(companion, "scout", "review-board", "list_movements", {"code": "zz"}, state)
    with pytest.raises(ValueError, match="Файла product:takes/none.mp4 нет"):
        tool_guides.use(companion, "scout", "review-board", "add_movement_step", {"code": "a01", "stage": 1, "item_key": "product:takes/none.mp4"}, state)


def test_an_agent_sees_the_list_in_brief_and_one_thing_whole(place):
    state, companion = place
    key, silent = "product:takes/a01_walk.mp4", "product:takes/a02_run.mp4"
    long = "локоть уходит внутрь " * 20

    def ask(action, **payload):
        return json.loads(tool_guides.use(companion, "scout", "review-board", action, payload, state))

    review_board._run_action("set_movement_route", {"project_id": "demo", "code": "a01", "required": [1, 2, 3], "reason": "Готовый захват"}, state)
    ask("add_movement_step", code="a01", stage=1, item_key=key)
    review_board._save_verdict(state, "demo", key, "rework", long)
    review_board._save_verdict(state, "demo", silent, "like", "")
    row = ask("list_movements")["movements"][0]
    assert row["code"] == "a01" and row["attempts"][1] == 1 and "steps" not in row
    whole = ask("list_movements", code="a01")
    assert "не назначен владельцем" in whole["character"] and whole["movements"][0]["steps"][1][0]["key"] == key
    brief = ask("list_verdicts")
    assert list(brief["verdicts"]) == [key] and len(brief["verdicts"][key]["comment"]) == 161 and brief["approved_without_words"].startswith("1,")
    assert list(ask("list_verdicts", verdict="like")["verdicts"]) == [silent]
    assert ask("list_verdicts", item_key=key)["verdicts"][key]["comment"] == long.strip()
    ask("add_agent_comment", item_key=key, observation="стопы стоят")
    assert ask("list_agent_comments")["agent_comments"][key] == {
        "count": 1, "agent": "scout", "at": ask("list_agent_comments", item_key=key)["agent_comments"][key][0]["created_at"][:16]}


def test_what_an_agent_got_wrong_is_answered_with_what_there_is(place):
    state, companion = place
    key = "product:takes/a01_walk.mp4"

    def ask(action, **payload):
        return tool_guides.use(companion, "scout", "review-board", action, payload, state)

    with pytest.raises(ValueError, match="нет полей: movement. Есть: code"):
        ask("list_movements", movement="a01")
    with pytest.raises(ValueError, match="Такой ступени нет. Ступени: 0 — "):
        ask("add_movement_step", code="a01", stage=9, item_key=key)
    review_board._run_action("set_movement_route", {"project_id": "demo", "code": "a01", "required": [1, 2, 3], "reason": "Готовый захват"}, state)
    ask("add_movement_step", code="a01", stage=1, item_key=key)
    review_board._save_verdict(state, "demo", key, "like", "")
    with pytest.raises(ValueError, match="уже лежит в движении a01 ступенью 1"):
        ask("add_movement_step", code="a01", stage=2, item_key=key)


@pytest.mark.parametrize("action", ["save_verdict", "save_remark", "drop_remark", "set_clip_speed", "set_movement_way", "set_movement_route", "drop_movement_step", "set_board_settings"])
def test_what_is_the_owners_is_closed_to_agents(place, action):
    state, companion = place
    assert action not in review_board.AGENT_ACTIONS
    with pytest.raises(ValueError, match="нет действия"):
        tool_guides.use(companion, "scout", "review-board", action, {}, state)


def test_a_companion_that_took_the_id_of_another_project_is_refused(place, tmp_path):
    state, companion = place
    twin = tmp_path / "twin"
    (twin / ".buildbible").mkdir(parents=True)
    (twin / ".buildbible" / "project.json").write_bytes((companion / ".buildbible" / "project.json").read_bytes())
    with pytest.raises(ValueError, match="нет в списке Студии"):
        tool_guides.use(twin, "scout", "review-board", "list_movements", {}, state)


def test_a_too_long_answer_says_how_to_ask_for_less(place, monkeypatch):
    state, companion = place
    monkeypatch.setattr(tool_guides, "ANSWER_LIMIT", 10)
    with pytest.raises(ValueError, match="Укажи code"):
        tool_guides.use(companion, "scout", "review-board", "list_movements", {}, state)


def test_the_studio_reads_and_keeps_the_words(place):
    state, companion = place
    client = owner_client(create_app(db_path=state / "buildbible.db"))
    url = "/api/connected/demo/tools/textures/guide"
    memo = client.get(url).json()
    assert memo["title"] == "Текстуры" and memo["guide"] and memo["notes"]["project"] == {"text": "", "sha": ""}
    assert {"library", "sign"} == {a["name"] for a in memo["actions"]}
    kept = client.put(url, json={"scope": "project", "text": "Стены — кирпич.", "sha": ""})
    assert kept.status_code == 200 and client.get(url).json()["notes"]["project"] == kept.json()
    assert client.put(url, json={"scope": "project", "text": "другое", "sha": ""}).status_code == 409
    assert client.put(url, json={"scope": "all", "text": "", "sha": ""}).status_code == 422
    assert client.get("/api/connected/demo/tools/nothing/guide").status_code == 404
    assert client.get("/api/connected/nobody/tools/textures/guide").status_code == 404
    assert client.get("/api/connected/demo/tools/face/guide").json()["operations"][0]["id"] == "face-track"
    assert TestClient(create_app(db_path=state / "buildbible.db")).get(url).status_code == 401
    for method in ("GET", "PUT"):  # from outside through the computer's own gateway, not on the standalone server
        assert pc_owner_route(method, url) and not owner_route(method, url)


def test_an_agent_reads_the_memo_and_acts_through_mcp(place, monkeypatch):
    state, companion = place
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    tool_guides.save_note("project", "review-board", "Сначала прочитай мои пометки.", "", state, companion)

    async def steps(session):
        brief = _text(await session.call_tool("project_brief", {}))
        memo = _text(await session.call_tool("tool_help", {"tool": "review-board"}))
        done = await session.call_tool("use_tool", {"tool": "review-board", "action": "add_agent_comment",
                                                    "payload": {"item_key": "product:takes/a01_walk.mp4", "observation": "вижу"}})
        refused = await session.call_tool("use_tool", {"tool": "review-board", "action": "save_verdict", "payload": {}})
        return brief, memo, _text(done), refused

    brief, memo, done, refused = asyncio.run(_session_run(companion, steps))
    assert "tool_help(tool)" in brief and "Сначала прочитай мои пометки." in memo
    assert json.loads(done)["entry"]["agent"] == "claude"
    assert (getattr(refused, "isError", None) or getattr(refused, "is_error", None)) and "нет действия" in _text(refused)
