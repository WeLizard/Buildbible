"""Everything a project asks its owner is one stream: one shape, one click to answer, a way back, and what became of it."""
import base64
import json

import pytest

from buildbible.onboarding import attention, changes, duty, questions, registers, runs
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
STORE = {"version": 1, "questions": [
    {"id": "q-look", "title": "Pick a palette", "context": "Two candidates exist.", "status": "open", "topic": "look",
     "why": "The whole menu waits for it.", "blocks": "The menu", "options": [
         {"label": "Warm", "image": "docs/art/warm.png"}, {"label": "Cold", "image": "docs/art/none.png"}],
     "recommended": "Cold", "recommendation": "It reads better at night."},
    {"id": "q-plain", "title": "Rename the module?", "status": "open", "topic": "rules", "options": ["Rename", "Keep"]},
    {"id": "q-old", "title": "Done long ago", "status": "closed", "answer": {"text": "Yes", "at": "2026-01-01"}},
]}
FILE = "docs/workbench/questions.json"


def _write(root, rel, data):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def _connect(tmp_path):
    product, companion = tmp_path / "app", tmp_path / "companion"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Scene.**\n")
    _write(product, FILE, json.dumps(STORE))
    _write(product, "docs/art/warm.png", PNG)
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return product, companion


def _by_id(companion):
    return {i["id"]: i for i in questions.view(companion)["items"]}


def test_three_sources_have_one_shape_and_what_stops_the_work_comes_first(tmp_path):
    _, companion = _connect(tmp_path)
    asked = questions.ask_owner(companion, "claude", "Делать ли звук шагов? Сейчас персонаж ходит беззвучно.", about="T1",
                                options=["Делать", {"text": "Не делать"}], recommended=1, because="Заметно в игре.",
                                why="От этого зависит список звуков.", topic="sound", images=["docs/art/warm.png"])
    items = questions.view(companion)["items"]
    look, sound = _by_id(companion)[f"{FILE}#q-look"], _by_id(companion)[asked["id"]]
    assert items[0]["id"] == look["id"], "a question something waits for is asked first"
    assert [o["text"] for o in look["options"]] == ["Warm", "Cold"] and look["recommended"] == 1
    assert look["options"][0]["image"]["path"] == "docs/art/warm.png" and look["options"][0]["image"]["root"]
    assert (look["from"], look["why"], look["blocks"]) == ("project", "The whole menu waits for it.", "The menu")
    assert (sound["from"], sound["author"], sound["about"], sound["recommended"]) == ("agent", "claude", "T1", 0)
    assert sound["images"] == [{"root": "product", "path": "docs/art/warm.png"}]
    assert sound["topic_title"] and sound["bucket"] == look["bucket"] == "open"
    assert _by_id(companion)[f"{FILE}#q-old"]["bucket"] != "open"
    assert {i["target"] for i in attention.attention(companion)["items"] if i["kind"] == "agent_question"} == {asked["id"]}


@pytest.mark.parametrize("wrong", [
    {"options": ["Одно"]}, {"options": ["А", "А"]}, {"options": ["А", "Б"], "recommended": 3}, {"recommended": 1},
    {"options": ["А", "Б"], "recommended": True}, {"images": ["docs/art/none.png"]}, {"images": ["../secret.png"]},
    {"images": ["TASKS.md"]}, {"why": "х" * 2000}])
def test_an_agent_cannot_ask_a_question_that_cannot_be_shown(tmp_path, wrong):
    _, companion = _connect(tmp_path)
    with pytest.raises((ValueError, OSError)):
        questions.ask_owner(companion, "claude", "Вопрос?", **wrong)
    assert questions.agent_questions(changes.read_events(companion)) == []


def test_a_whole_topic_is_answered_at_once_and_one_refusal_does_not_stop_the_rest(tmp_path):
    product, companion = _connect(tmp_path)
    before = (product / FILE).read_bytes()
    asked = questions.ask_owner(companion, "claude", "Цвет?", options=["Синий", "Красный"])["id"]
    told = questions.decide(companion, [
        {"id": f"{FILE}#q-look", "choice": "Cold", "text": "but softer"},
        {"id": asked, "choice": "Зелёный"},
        {"id": f"{FILE}#q-plain", "how": "later"},
        {"id": "nothing"}])
    assert [d["id"] for d in told["done"]] == [f"{FILE}#q-look", f"{FILE}#q-plain"]
    assert [f["id"] for f in told["failed"]] == [asked, "nothing"], "a way the question does not offer is not an answer"
    look = told["done"][0]["item"]
    assert look["answer"]["text"] == "Cold\nbut softer" and look["answer"]["pick"]["option"] == 1
    assert look["carried"] == {"state": "waiting"} and told["done"][1]["item"]["bucket"] == "later"
    assert (product / FILE).read_bytes() == before, "the project's file is only read"


def test_an_answer_taken_back_opens_the_question_and_is_not_told_as_an_answer(tmp_path):
    _, companion = _connect(tmp_path)
    asked = questions.ask_owner(companion, "claude", "Цвет?", options=["Синий", "Красный"])["id"]
    done = questions.decide(companion, [{"id": asked, "choice": "Синий"}, {"id": f"{FILE}#q-plain", "how": "drop"},
                                        {"id": f"{FILE}#q-look", "how": "later", "text": "after the demo"}])["done"]
    assert _by_id(companion)[f"{FILE}#q-plain"]["bucket"] == "closed"
    assert [i["id"] for i in questions.to_carry_out(companion)] == [asked, f"{FILE}#q-plain"]
    back = questions.take_back(companion, [d["event"] for d in done])
    assert {d["item"]["bucket"] for d in back["done"]} == {"open"}
    told = {e["kind"] for e in changes.pending(companion, "codex")}
    assert "question_reopened" in told and not told & {"agent_question_answer", "question_answer", "question_later"}
    count = len(changes.read_events(companion))
    assert questions.take_back(companion, [done[0]["event"]])["done"][0]["item"]["bucket"] == "open"
    assert len(changes.read_events(companion)) == count, "taking back twice writes nothing more"
    assert questions.decide(companion, [{"id": asked, "text": "Своими словами"}])["done"][0]["item"]["answer"]["text"] == "Своими словами"


def test_the_owner_sees_what_became_of_his_answer(tmp_path):
    _, companion = _connect(tmp_path)
    asked = questions.ask_owner(companion, "claude", "Цвет?", options=["Синий", "Красный"])["id"]
    with pytest.raises(ValueError):
        questions.report_applied(companion, "claude", asked, "Покрасила")  # there is no answer yet
    event = questions.decide(companion, [{"id": asked, "choice": "Синий"}])["done"][0]["event"]
    changes.ack(companion, "claude", [event], "acknowledged")
    assert _by_id(companion)[asked]["carried"] == {"state": "read", "by": "claude"}
    assert asked in questions.render_to_carry_out(companion)
    questions.report_applied(companion, "claude", asked, "Покрасила дверь", files=["art/door.png"], checked="посмотрела в игре")
    carried = _by_id(companion)[asked]["carried"]
    assert (carried["state"], carried["by"], carried["text"], carried["files"]) == ("applied", "claude", "Покрасила дверь", ["art/door.png"])
    assert questions.to_carry_out(companion) == []


def test_a_done_answer_does_not_come_to_the_agent_again(tmp_path):
    _, companion = _connect(tmp_path)
    asked = questions.ask_owner(companion, "claude", "Цвет?", options=["Синий", "Красный"])["id"]
    event = questions.decide(companion, [{"id": asked, "choice": "Синий"}])["done"][0]["event"]
    assert event in [e["id"] for e in changes.pending(companion, "claude")]
    questions.report_applied(companion, "claude", asked, "Покрасила дверь")
    assert event not in [e["id"] for e in changes.pending(companion, "claude")]


def test_buildbible_asks_about_the_connection_in_the_same_stream(tmp_path):
    _, companion = _connect(tmp_path)
    path = companion / "onboarding" / "mapping.json"
    mapping = json.loads(path.read_text(encoding="utf-8"))
    mapping["owner_questions"] = [{"topic": "rules", "question": "Который файл — правила?"},
                                  {"topic": "queue", "question": "Которая очередь?", "decided": True}]
    path.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
    open_ones = [i for i in questions.view(companion)["items"] if i["from"] == "setup"]
    assert [(i["id"], i["title"]) for i in open_ones] == [("owner-question-1", "Который файл — правила?")]
    questions.decide(companion, [{"id": "owner-question-1", "text": "AGENTS.md"}])
    assert _by_id(companion)["owner-question-1"]["answer"]["text"] == "AGENTS.md"
    event = changes.read_events(companion)[-1]
    assert "Который файл — правила?" in event["text"], "an agent that reads the event alone sees what it answers"


def test_the_studio_reads_and_decides_over_http(tmp_path):
    product, _ = _connect(tmp_path)
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    row = client.post("/api/connected", json={"product": str(product)}).json()
    base = f"/api/connected/{row['project_id']}"
    everywhere = client.get("/api/questions").json()
    assert [(p["id"], len([i for i in p["items"] if i["from"] == "project"])) for p in everywhere] == [(row["project_id"], 2)]
    sent = client.post(f"{base}/questions/decide", json={"decisions": [{"id": f"{FILE}#q-look", "choice": "Warm"}]})
    assert sent.status_code == 200 and sent.json()["done"][0]["item"]["bucket"] == "answered"
    event = sent.json()["done"][0]["event"]
    assert client.post(f"{base}/questions/take-back", json={"events": [event]}).json()["done"][0]["item"]["bucket"] == "open"
    again = client.post(f"{base}/questions/take-back", json={"events": [event, "e-none"]}).json()
    assert [d["item"]["bucket"] for d in again["done"]] == ["open"] and [f["event"] for f in again["failed"]] == ["e-none"]
    for bad in ({"decisions": []}, {"decisions": [{"id": "x", "how": "accept"}]}, {"decisions": [{"id": "x", "by": "owner"}]}):
        assert client.post(f"{base}/questions/decide", json=bad).status_code == 422
    picture = next(i for i in client.get(f"{base}/registers").json()["questions"]["items"] if i["id"] == f"{FILE}#q-look")["options"][0]["image"]
    shown = client.get(f"{base}/file", params=picture)
    assert shown.status_code == 200 and shown.content == PNG


def test_a_note_in_brackets_is_not_the_question():
    assert questions._headline("[Перенесено 06.11.2026] Обнаружено или расширение? Подробности ниже.") == "Обнаружено или расширение? Подробности ниже."
    assert questions._headline("[только пометка]") == "[только пометка]"


def test_the_headline_of_a_long_text_reaches_the_question_itself():
    long = "Глава 2. Чем заканчивается день, если дождь так и не пошёл? " + "Подробности. " * 30
    assert questions._headline(long) == "Глава 2. Чем заканчивается день, если дождь так и не пошёл?"
    assert questions._headline("Сначала вывод. " + "Дальше без вопроса. " * 30) == "Сначала вывод."


def test_a_second_window_cannot_answer_the_same_question_again(tmp_path):
    _, companion = _connect(tmp_path)
    plain, look = f"{FILE}#q-plain", f"{FILE}#q-look"
    first = questions.decide(companion, [{"id": plain, "choice": "Rename"}])["done"][0]["event"]
    second = questions.decide(companion, [{"id": plain, "choice": "Keep"}])
    assert not second["done"] and second["failed"][0]["item"]["answer"]["text"] == "Rename"
    questions.take_back(companion, [first])
    assert _by_id(companion)[plain]["bucket"] == "open"
    put = questions.decide(companion, [{"id": look, "how": "later"}])["done"][0]["event"]
    assert questions.decide(companion, [{"id": look, "how": "later"}])["failed"]
    questions.take_back(companion, [put])
    assert _by_id(companion)[look]["bucket"] == "open"


def test_taking_back_opens_a_question_that_was_answered_twice_before(tmp_path):
    _, companion = _connect(tmp_path)
    registers.answer_question(companion, f"{FILE}#q-plain", "Rename")
    last = registers.answer_question(companion, f"{FILE}#q-plain", "Keep")["answer"]["id"]
    assert questions.take_back(companion, [last])["done"][0]["item"]["bucket"] == "open"


def test_a_topic_is_taken_back_although_one_of_its_answers_is_back_already(tmp_path):
    _, companion = _connect(tmp_path)
    done = questions.decide(companion, [{"id": f"{FILE}#q-plain", "choice": "Keep"}, {"id": f"{FILE}#q-look", "choice": "Warm"}])["done"]
    events = [d["event"] for d in done]
    questions.take_back(companion, events[:1])
    back = questions.take_back(companion, events)
    assert not back["failed"] and [d["item"]["bucket"] for d in back["done"]] == ["open", "open"]


RUN = "r-20260101-000000-abcdef"


def test_an_agent_goes_on_when_nothing_it_asked_is_open(tmp_path, monkeypatch):
    _, companion = _connect(tmp_path)
    state = {"status": "succeeded", "title": "Scene"}
    monkeypatch.setattr(runs, "load_summary", lambda companion, run_id: state)
    one, two = (questions.ask_owner(companion, "claude", text, run_id=RUN, options=["Да", "Нет"], recommended=1)["id"] for text in ("Дверь?", "Окно?"))
    assert _by_id(companion)[one]["run_waits"] and _by_id(companion)[one]["blocks"]
    assert questions.decide(companion, [{"id": one, "how": "later"}])["runs"] == [], "there is no answer to go on with"
    left = questions.decide(companion, [{"id": two, "choice": "Да"}])
    assert left["runs"] == [{"run": RUN, "question": two, "left": 0}], "the other one is put off, not open"
    questions.take_back(companion, [left["done"][0]["event"]])
    both = questions.decide(companion, [{"id": one, "choice": "Да"}, {"id": two, "choice": "Нет"}])["runs"]
    assert [(r["run"], r["left"]) for r in both] == [(RUN, 0)], "a whole topic accepted at once lets it go on too"
    asked = next(q for q in questions.agent_questions(changes.read_events(companion)) if q["id"] == two)
    question, said, answers = questions.for_the_agent(changes.read_events(companion), asked)
    assert question is None and "Дверь?" in said and "Окно?" in said and len(answers) == 2
    state["status"] = "running"
    third = questions.ask_owner(companion, "claude", "Крыша?", run_id=RUN)["id"]
    assert questions.decide(companion, [{"id": third, "text": "Плоская"}])["runs"] == [], "it works and reads the answer itself"


def test_an_answer_taken_back_leaves_the_queue_of_a_busy_agent(tmp_path):
    _, companion = _connect(tmp_path)
    asked = questions.ask_owner(companion, "claude", "Цвет?")["id"]
    other = questions.ask_owner(companion, "claude", "Звук?")["id"]
    first, kept = (questions.decide(companion, [{"id": i, "text": "Да"}])["done"][0]["event"] for i in (asked, other))
    duty.post(companion, "owner", "Да", kind="answer", resume_run=RUN, answers=[first], dedupe=f"answer:{first}")
    duty.post(companion, "owner", "Да", kind="answer", resume_run=RUN, answers=[kept], dedupe=f"answer:{kept}")
    questions.take_back(companion, [first])
    state = {e["answers"][0]: e["status"] for e in duty._inbox(companion)["events"]}
    assert state == {first: "dismissed", kept: "pending"}


def test_the_file_says_done_only_about_an_answer_it_has_seen(tmp_path):
    product, companion = _connect(tmp_path)
    key = f"{FILE}#q-plain"
    questions.decide(companion, [{"id": key, "choice": "Keep"}])

    def told(date):
        store = json.loads(json.dumps(STORE))
        store["questions"][1]["application"] = {"summary": "Renamed", **({"at": date} if date else {})}
        _write(product, FILE, json.dumps(store))
        return _by_id(companion)[key]["carried"]["state"]
    assert told("2020-01-01") == told("2020-01-01T10:00:00Z") == told(None) == "waiting"
    assert told("2999-01-01") == told("2999-01-01T10:00:00Z") == "applied"


def test_a_paired_phone_decides_only_the_projects_own_questions(tmp_path):
    _, companion = _connect(tmp_path)
    asked = questions.ask_owner(companion, "claude", "Цвет?")["id"]
    told = questions.decide(companion, [{"id": asked, "text": "Синий"}, {"id": f"{FILE}#q-plain", "choice": "Keep"}], project_only=True)
    assert [d["id"] for d in told["done"]] == [f"{FILE}#q-plain"] and "телефона" in told["failed"][0]["error"]
    event = questions.decide(companion, [{"id": asked, "text": "Синий"}])["done"][0]["event"]
    assert questions.take_back(companion, [event], project_only=True)["failed"]
    assert questions.take_back(companion, [told["done"][0]["event"]], project_only=True)["done"][0]["item"]["bucket"] == "open"
