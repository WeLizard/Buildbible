"""Questions an agent proposes to the project wizard: the owner answers or dismisses them, nobody else."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import wizard
from buildbible.onboarding.changes import read_events
from buildbible.server.app import create_app
from conftest import owner_client
from test_mcp_server import _session_run, _text
from test_wizard import _device, _snapshot

QUESTION = {"id": "agent_power", "text": "От чего питается устройство?", "why": "От этого зависит прошивка.",
            "weight": 99, "when": {"kind": ["firmware"]},
            "options": [{"id": "battery", "title": "От батареи",
                         "effects": {"needs": ["расчёт энергопотребления"], "mechanisms": ["firmware_build"]}},
                        {"id": "mains", "title": "От сети"}]}


def _needs(state):
    return [n["need"] for n in state["assembled"]["needs"]]


def _agents(state):
    """What agents ask on the page: ``{question id: group}``."""
    return {g["id"]: g for g in state["groups"] if g["origin"] == "agent"}


def test_an_agent_question_reaches_the_wizard_and_waits_for_the_owner(tmp_path):
    _, companion = _device(tmp_path)
    done = wizard.propose_question(companion, "claude", QUESTION)
    assert done["id"] == "agent_power"
    event = next(e for e in read_events(companion) if e["kind"] == "wizard_question")
    assert event["by"] == "agent:claude" and event["target"] == "agent_power" and event["question"]["id"] == "agent_power"

    state = wizard.existing_step(companion, {}, position="later")
    assert list(_agents(state)) == ["agent_power"] and _agents(state)["agent_power"]["agent"] == "claude"
    assert "расчёт энергопотребления" not in _needs(state), "proposed, not applied"
    answered = wizard.existing_step(companion, {**state["answers"], "agent_power": {"option": "battery"}}, position="later")
    assert "расчёт энергопотребления" in _needs(answered), "the owner's answer applies the effects"
    other = wizard.existing_step(companion, {"kind": {"option": "print"}})
    assert _agents(other) == {}, "the condition still holds the question back"


@pytest.mark.parametrize("change, message", [
    ({"id": "kind"}, "занят вопросом каталога"),
    ({"id": "power"}, "начинается с"),
    ({"options": [{"id": "a", "title": "a", "effects": {"mechanisms": ["nope"]}}, {"id": "b", "title": "b"}]}, "неизвестные механизмы"),
    ({"options": [{"id": "a", "title": "a", "effects": {"tracks": ["nowhere"]}}, {"id": "b", "title": "b"}]}, "неизвестные направления"),
    ({"options": [{"id": "a", "title": "a", "effects": {"tools": ["no-such-tool"]}}, {"id": "b", "title": "b"}]}, "неизвестные инструменты"),
    ({"options": [{"id": "a", "title": "a"}]}, "options"),
    ({"when": {"ghost": ["x"]}}, "неизвестный вопрос"),
    ({"when": {"kind": ["ghost"]}}, "неизвестные варианты"),
    ({"options": [{"id": "a", "title": "a", "detected_by": ["game.unity"]}, {"id": "b", "title": "b"}]}, "detected_by"),
    ({"extra": 1}, "extra"),
    ({"layered": True}, "layered"),
    ({"mix": "parts"}, "mix"),
    ({"options": [{"id": "a", "title": "a", "words": ["часы"]}, {"id": "b", "title": "b"}]}, "words"),
    ({"options": [{"id": "a", "title": "a", "effects": {"stages": []}}, {"id": "b", "title": "b"}]}, "stages"),
])
def test_a_wrong_question_is_refused_with_a_reason_and_not_journalled(tmp_path, change, message):
    _, companion = _device(tmp_path)
    before = len(read_events(companion))
    with pytest.raises(ValueError, match=message):
        wizard.propose_question(companion, "claude", {**QUESTION, **change})
    with pytest.raises(ValueError, match="объектом"):
        wizard.propose_question(companion, "claude", "not a question")
    assert len(read_events(companion)) == before


def test_ids_belong_to_the_first_agent_and_open_questions_are_limited(tmp_path):
    _, companion = _device(tmp_path)
    wizard.propose_question(companion, "claude", QUESTION)
    with pytest.raises(ValueError, match="занят вопросом агента claude"):
        wizard.propose_question(companion, "codex", QUESTION)
    wizard.propose_question(companion, "claude", {**QUESTION, "text": "Питание?"})  # the author may repeat it
    assert [q["text"] for q in wizard.open_questions(companion)] == ["Питание?"]
    for i in range(wizard.MAX_OPEN_PER_AGENT - 1):
        wizard.propose_question(companion, "claude", {**QUESTION, "id": f"agent_q{i}"})
    with pytest.raises(ValueError, match="Открытых вопросов"):
        wizard.propose_question(companion, "claude", {**QUESTION, "id": "agent_one_more"})


def test_the_author_withdraws_its_question_and_nobody_else_can(tmp_path):
    _, companion = _device(tmp_path)
    wizard.propose_question(companion, "claude", QUESTION)
    with pytest.raises(ValueError, match="нет вопроса"):
        wizard.withdraw_question(companion, "codex", "agent_power")
    wizard.withdraw_question(companion, "claude", "agent_power")
    assert _agents(wizard.existing_step(companion, {}, position="later")) == {}
    with pytest.raises(ValueError, match="закрыт"):
        wizard.withdraw_question(companion, "claude", "agent_power")
    wizard.propose_question(companion, "claude", QUESTION)  # a withdrawn one may be offered again
    assert list(_agents(wizard.existing_step(companion, {}, position="later"))) == ["agent_power"]


def test_a_journal_line_forged_by_another_author_changes_nothing(tmp_path):
    from buildbible.onboarding.changes import _record
    _, companion = _device(tmp_path)
    wizard.propose_question(companion, "claude", QUESTION)
    _record(companion, "agent:codex", "wizard_question_withdrawn", "agent_power", "x")
    _record(companion, "agent:codex", "wizard_question_dismissed", "agent_power", "x")
    assert [q["id"] for q in wizard.open_questions(companion)] == ["agent_power"], "only the owner dismisses"


def test_the_owner_dismisses_a_question_and_the_agent_cannot_reopen_it(tmp_path):
    _, companion = _device(tmp_path)
    wizard.propose_question(companion, "claude", QUESTION)
    wizard.dismiss_question(companion, "agent_power")
    assert wizard.open_questions(companion) == []
    with pytest.raises(ValueError, match="отклонил"):
        wizard.propose_question(companion, "claude", QUESTION)
    with pytest.raises(ValueError, match="нет"):
        wizard.dismiss_question(companion, "agent_power")
    kinds = [e["kind"] for e in read_events(companion)]
    assert "wizard_question_dismissed" in kinds
    gone = wizard.existing_step(companion, {"agent_power": {"option": "battery"}}, position="later")
    assert "agent_power" not in gone["answers"] and "расчёт энергопотребления" not in _needs(gone)


def test_studio_dismisses_for_the_owner_only_and_the_product_stays_untouched(tmp_path):
    product, companion = _device(tmp_path)
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    pid = client.post("/api/connected", json={"product": str(product), "companion": str(companion)}).json()["project_id"]
    wizard.propose_question(companion, "claude", QUESTION)
    base = f"/api/connected/{pid}/wizard"
    before = _snapshot(product)
    shown = _agents(client.post(f"{base}/step", json={"answers": {}, "position": "later"}).json())
    assert list(shown) == ["agent_power"] and shown["agent_power"]["agent"] == "claude"
    plain = TestClient(app)
    assert plain.post(f"{base}/dismiss", json={"question_id": "agent_power"}).status_code in (401, 403)
    assert client.post(f"{base}/dismiss", json={"question_id": "agent_power", "by": "agent:claude"}).status_code == 422
    assert [q["id"] for q in wizard.open_questions(companion)] == ["agent_power"], "an agent request changes nothing"
    assert client.post(f"{base}/dismiss", json={"question_id": "agent_power"}).status_code == 200
    assert client.post(f"{base}/dismiss", json={"question_id": "agent_power"}).status_code == 422
    assert _agents(client.post(f"{base}/step", json={"answers": {}, "position": "later"}).json()) == {}
    assert _snapshot(product) == before


def test_a_real_mcp_agent_proposes_and_reads_but_cannot_answer_or_agree(tmp_path):
    _, companion = _device(tmp_path)

    async def steps(session):
        tools = {t.name for t in (await session.list_tools()).tools}
        first = _text(await session.call_tool("wizard_state", {}))
        done = _text(await session.call_tool("propose_wizard_question", {"question": QUESTION}))
        bad = await session.call_tool("propose_wizard_question", {"question": {**QUESTION, "id": "kind"}})
        after = _text(await session.call_tool("wizard_state", {}))
        return tools, first, done, bad, after

    tools, first, done, bad, after = asyncio.run(_session_run(companion, steps))
    assert {"wizard_state", "propose_wizard_question", "withdraw_wizard_question"} <= tools
    about_answers = {"owner_answers", "report_answer_applied"}  # he answered already: these read it and say what was done
    assert not [t for t in tools - about_answers if "answer" in t or "agree" in t or "apply" in t or "dismiss" in t], \
        "answering, agreeing and dismissing belong to the owner"
    assert "kind=game|" in first and "agent_power" not in first
    assert "предложено владельцу" in done
    assert getattr(bad, "is_error", getattr(bad, "isError", None)) is True and "занят" in _text(bad)
    assert "agent_power (агент claude)" in after

    event = next(e for e in read_events(companion) if e["kind"] == "wizard_question")
    assert event["by"] == "agent:claude"
    state = wizard.existing_step(companion, {}, position="later")
    assert list(_agents(state)) == ["agent_power"] and "расчёт энергопотребления" not in _needs(state)
    assert not (companion / "route").exists() or not list((companion / "route").glob("*.json")), "no route was agreed"
