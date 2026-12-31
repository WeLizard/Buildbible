"""An answer to a task and the owner's word on it (V-173): what the agent shows, accept, send back with marks."""
import base64
import subprocess

import pytest

from buildbible.onboarding import answers, work
from buildbible.onboarding.changes import pending, read_events, record_agent_event, render_changes
from buildbible.server.app import create_app
from buildbible.server.public_policy import owner_route, pc_owner_route
from conftest import owner_client

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
WAS = b"\xff\xd8\xff\xe0" + b"1" * 64
SHOT = "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()
TASKS = """# Очередь

- [~] **T1 Лицо кота.** «Сделай ему нос покруглее, а то
  не похож, и жду ответа». Новое лицо стоит. Осталось слово владельца: [было](art/face_before.jpg), `art/face_after.jpg`.
- [~] **T2 Забор.** Красят.
- [ ] **T3 Сад.** Посадить яблони.
"""


@pytest.mark.parametrize("text, waits", [
    ("Дверь стоит. Осталось слово владельца по игре.", True),
    ("Ролик лежит в папке и ждёт художественной оценки.", True),
    ("Готово, нужно его решение: оставить или убрать.", True),
    ("Выложено, на приёмке у владельца.", True),
    ("Ready, waiting for owner approval.", True),
    ("Осталось его «да».", True),
    ("Убрать список «Ждут оценки» после переезда.", False),        # the name of a list, not a word about this task
    ("«Не понял, где тут ждёт моего решения владельца», сказал он. Разобраться.", False),
    ("Не ждёт решения владельца.", False),
    ("Ждало долго. Ждёт решения владельца. Владелец принял 12.12.", False),
    ("Ждёт поставки краски.", False),
    ("Владелец сказал: покрасить.", False),
    ("Нужен его ответ.", True),
    ("Остался его выбор.", True),
    ("Ждём слова владельца.", True),
    ("Его решение нужно до пятницы.", True),
    ("Приёмка владельцем ожидается.", True),
    ("Осталось дождаться слова владельца.", True),
    ("Осталось выполнить его решение.", False),                   # the word is said, the work is left
    ("Агенту нужно записать его слова в документ.", False),
    ("Его решение нужно записать.", False),
])
def test_words_about_waiting(text, waits):
    assert bool(answers.waiting_words([f"- [~] **T1 Дверь.** {text}"])) is waits


def test_a_ticked_point_is_over_and_the_owners_own_words_are_not_the_answer():
    assert answers.waiting_words(["- [~] **T1 Дверь.**", "  - [x] ждёт решения владельца"]) is None
    said = answers.waiting_words(TASKS.splitlines()[2:4])
    assert said["text"] == "Новое лицо стоит. Осталось слово владельца: было, art/face_after.jpg."
    assert said["paths"] == ["art/face_before.jpg", "art/face_after.jpg"]
    assert said["id"] != answers.waiting_words(["- [~] **T1 Лицо кота.** Осталось слово владельца."])["id"]


def test_files_of_one_name_stand_as_a_pair():
    files = [{"path": p} for p in ("a/x_after.png", "a/x_before.png", "a/y.png", "было/z.png", "стало/z.png")]
    assert answers.pair_up(files) == [{"now": files[0], "was": files[1]}, {"now": files[2]}, {"was": files[3], "now": files[4]}]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    return owner_client(create_app(tmp_path_factory.mktemp("state") / "bb.db"))


@pytest.fixture
def studio(client, tmp_path):
    product, companion = tmp_path / "product", tmp_path / "companion"
    for rel, data in {"TASKS.md": TASKS.encode(), "AGENTS.md": b"Queue: `TASKS.md`.\n", "art/face_before.jpg": WAS, "art/face_after.jpg": JPEG,
                      "art/walk.mp4": b"film"}.items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "Первая запись"]):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args], cwd=product, capture_output=True, check=True)
    made = client.post("/api/connected", json={"product": str(product), "companion": str(companion)})
    assert made.status_code == 200, made.text
    base = f"/api/connected/{made.json()['project_id']}"
    client.get(base)

    class Studio:
        def __init__(self):
            self.product, self.companion = product, companion

        def task(self, code):
            got = client.get(base + "/lists/tasks").json()
            return next(i for i in got["items"] if i["id"] == code)

        def work(self, code):
            return client.get(base).json()["work"].get(code)

        def decide(self, task, decision, ref, status=200, **more):
            got = client.post(base + "/tasks/decide", json={"task": task, "decision": decision, "ref": ref, **more})
            assert got.status_code == status, got.text
            return got.json()

        def tick(self, task, status):
            assert client.post(base + "/lists/tasks/status", json={"task": task, "status": status}).status_code == 200
    return Studio()


def _mark(**more):
    return {"show": 0, "side": "now", "line": [[.2, .3], [.4, .5]], "text": "нос острый", "picture": SHOT, **more}


def test_words_in_the_list_are_an_answer_he_can_send_back(studio):
    said = studio.task("T1")["said"]
    assert said["decision"] is None
    assert [{s: (p[s]["path"], p[s]["kind"]) for s in p} for p in said["shows"]] == [{"was": ("art/face_before.jpg", "image"), "now": ("art/face_after.jpg", "image")}]
    assert "said" not in studio.task("T2")
    before = (studio.product / "TASKS.md").read_bytes()

    event = studio.decide("T1", "return", said["id"], text="Круглее", marks=[_mark()])["event"]
    assert (studio.product / "TASKS.md").read_bytes() == before, "a return changes nothing in the project"
    mark = event["marks"][0]
    assert mark["place"] == "20–40 % слева, 30–50 % сверху" and mark["file"] == "art/face_after.jpg"
    assert (studio.companion / mark["picture"]).read_bytes() == JPEG
    told = render_changes(pending(studio.companion, "claude"), "claude")
    assert "Лицо кота" in told and "Круглее" in told and "нос острый" in told and mark["picture"] in told

    assert studio.task("T1")["said"]["decision"]["kind"] == "return", "the same words do not wait for him twice"
    attempt = studio.work("T1")["attempts"][-1]
    assert (attempt["id"], attempt["from"], attempt["decision"]["text"]) == (said["id"], "said", "Круглее")
    assert "нос острый" in answers.returned_words(work.read_task_status(studio.companion, "T1"), studio.companion)
    studio.decide("T1", "accept", said["id"], 409)

    path = studio.product / "TASKS.md"
    path.write_bytes(before.replace("Новое лицо стоит.".encode(), "Нос круглый.".encode()))
    again = studio.task("T1")["said"]
    assert again["id"] != said["id"] and again["decision"] is None, "new words are a new answer"
    studio.decide("T1", "accept", said["id"], 409)
    assert studio.decide("T1", "accept", again["id"], close=True)["note"] is None
    assert studio.task("T1")["status"] == "done" and "[x] **T1" in path.read_text(encoding="utf-8")


def test_a_handed_answer_keeps_every_attempt(studio):
    claim = work.take(studio.companion, "claude", "T2")["id"]
    work.report(studio.companion, "claude", "T2", "Забор покрашен", claim_id=claim, changed="Цвет", checked="Дважды", left="Калитка",
                shows=[{"was": "art/face_before.jpg", "now": "art/walk.mp4", "note": "слева"}])
    first = studio.work("T2")["attempts"][-1]
    assert (first["changed"], first["checked"], first["left"], first["decision"]) == ("Цвет", "Дважды", "Калитка", None)
    assert (first["shows"][0]["now"]["path"], first["shows"][0]["now"]["kind"], first["shows"][0]["note"]) == ("art/walk.mp4", "video", "слева")
    studio.decide("T2", "return", first["id"], marks=[_mark(at=1.25, text="")])
    assert "1.25 с" in answers.returned_words(work.read_task_status(studio.companion, "T2"), studio.companion)

    claim = work.take(studio.companion, "claude", "T2")["id"]
    work.report(studio.companion, "claude", "T2", "И калитка", claim_id=claim)
    one, two = studio.work("T2")["attempts"]
    assert one["decision"]["kind"] == "return" and two["decision"] is None
    assert "новый ответ" in studio.decide("T2", "accept", one["id"], 409)["detail"]
    studio.decide("T2", "accept", two["id"])
    assert studio.work("T2")["decision"] == {"kind": "accept", "at": studio.work("T2")["decision"]["at"], "text": "Принято"}
    assert studio.task("T2")["status"] == "in_progress", "without the tick the list stays as it is"


def test_a_decision_settles_the_words_beside_the_answer(studio):
    work.take(studio.companion, "claude", "T1")
    work.report(studio.companion, "claude", "T1", "Сдано как положено")
    studio.decide("T1", "return", studio.work("T1")["attempts"][-1]["id"], text="Ещё раз")
    assert "said" not in studio.task("T1")
    path = studio.product / "TASKS.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Новое лицо стоит.", "Нос круглый."), encoding="utf-8")
    assert studio.task("T1")["said"]["decision"] is None


@pytest.mark.parametrize("body", [
    {"decision": "return"}, {"decision": "return", "text": "  "}, {"decision": "later", "text": "x"},
    {"decision": "return", "marks": [_mark(show=4)]}, {"decision": "return", "marks": [_mark(line=[[2, 0]])]},
    {"decision": "return", "marks": [_mark(picture="data:image/png;base64,AAAA")]}, {"decision": "return", "marks": [_mark(at="1")]},
])
def test_what_is_not_a_decision_leaves_nothing(studio, body):
    studio.decide("T1", ref=studio.task("T1")["said"]["id"], status=422, **body)
    assert not (studio.companion / "answers").exists() and not [e for e in read_events(studio.companion) if e["kind"] in ("accept", "return")]


@pytest.mark.parametrize("shows", [["art/walk.mp4"], [{"was": "art/walk.mp4"}], [{"now": "нет.png"}], [{"now": "../x.png"}], [{"now": "art/walk.mp4"}] * 13])
def test_an_agent_shows_only_what_is_there(studio, shows):
    work.take(studio.companion, "claude", "T3")
    with pytest.raises(ValueError):
        work.report(studio.companion, "claude", "T3", "Готово", shows=shows)


def test_pictures_among_the_files_are_shown_at_once(studio):
    work.take(studio.companion, "claude", "T3")
    work.report(studio.companion, "claude", "T3", "Окна чистые", files=[{"path": p} for p in ("art/face_before.jpg", "art/face_after.jpg", "TASKS.md")])
    answer = studio.work("T3")["attempts"][-1]
    assert [(p["was"]["path"], p["now"]["path"]) for p in answer["shows"]] == [("art/face_before.jpg", "art/face_after.jpg")]
    assert [f["path"] for f in answer["files"]] == ["TASKS.md"], "a file already shown is not listed once more"


def test_pictures_without_a_pair_are_not_called_now(studio):
    """The owner saw «Стало» over a picture of how it was: the agent had handed in a plain list of files."""
    files = [{"path": "art/face_before.jpg", "note": "Как было"}, {"path": "art/fence.png", "note": "После правки"}]
    (studio.product / "art/fence.png").write_bytes(b"after")
    work.take(studio.companion, "claude", "T3")
    work.report(studio.companion, "claude", "T3", "Окна чистые", files=files)
    attempt = studio.work("T3")["attempts"][-1]
    assert [("was" in p, p["note"]) for p in attempt["shows"]] == [(False, "Как было"), (False, "После правки")]
    studio.decide("T3", "return", attempt["id"], marks=[{"show": 0, "side": "now", "line": [[0.1, 0.1], [0.2, 0.2]], "text": "Тут"}])
    told = answers.taken_words(studio.companion, "T3", "claude", "c")
    assert "Метка 1 (art/face_before.jpg" in told and "на «стало»" not in told


def test_an_agent_hears_how_to_show_what_was_and_what_is_now():
    pair = [{"was": "a.png", "now": "b.png"}]
    lone, twins = [{"path": "a.png"}, {"path": "b.png"}], [{"path": "wall_before.png"}, {"path": "wall_after.png"}]
    assert answers.advice(None, None, None) == answers.BLIND
    assert answers.advice(None, lone, None) == answers.LONE
    assert [answers.advice(*given) for given in ((pair, None, None), (pair, lone, None), (None, twins, None), (None, [{"path": "a.md"}], None),
                                                 (None, lone[:1], None), (None, None, "https://example.org"))] == [""] * 6


def test_an_old_result_with_files_in_plain_words_is_still_read(studio):
    """Results of the first versions named their files in words: the task shows them and loses nothing."""
    work.take(studio.companion, "claude", "T3")
    record_agent_event(studio.companion, "claude", "result", "T3", "Окна чистые",
                       files=[{"path": "art/face_after.jpg"}, "снимок в папке проекта"])
    answer = studio.work("T3")["attempts"][-1]
    assert [p["now"]["path"] for p in answer["shows"]] == ["art/face_after.jpg"]
    assert answer["files"] == ["снимок в папке проекта"]


def test_the_command_line_answers_like_the_tool(studio, capsys):
    from buildbible.cli import main
    home = str(studio.companion)
    assert main(["take", home, "T2", "--agent", "claude"]) == 0
    claim = capsys.readouterr().out.split("Claim ")[1].split(";")[0]
    say = ["report", home, "--agent", "claude", "--task", "T2", "--claim-id", claim, "--summary", "Забор стоит"]
    assert main([*say, "--show", "art/face_before.jpg", "art/face_after.jpg", "слева", "--show", "art/walk.mp4",
                 "--changed", "Цвет", "--checked", "Дважды", "--left", "Калитка"]) == 0
    answer = studio.work("T2")["attempts"][-1]
    assert [[(p.get(s) or {}).get("path") for s in ("was", "now")] + [p.get("note")] for p in answer["shows"]] == [
        ["art/face_before.jpg", "art/face_after.jpg", "слева"], [None, "art/walk.mp4", None]]
    assert (answer["changed"], answer["checked"], answer["left"]) == ("Цвет", "Дважды", "Калитка")
    studio.decide("T2", "return", answer["id"], text="Повыше")
    capsys.readouterr()
    assert main(["take", home, "T2", "--agent", "claude"]) == 0
    assert "Повыше" in capsys.readouterr().out, "what he sent back is told where the work begins again"
    with pytest.raises(SystemExit):
        main([*say, "--show", "a", "b", "c", "d"])


def test_words_of_the_lists_wait_on_the_main_page_in_one_line(studio):
    from buildbible.onboarding.attention import attention
    said = lambda: [i for i in attention(studio.companion)["items"] if i["kind"] == "said_tasks"]  # noqa: E731
    line, = said()
    assert (line["count"], line["title"], line["quiet"]) == (1, "Лицо кота", True) and "1 задача ждёт" in line["text"]
    studio.decide("T1", "return", studio.task("T1")["said"]["id"], text="Круглее")
    assert not said()
    work.take(studio.companion, "claude", "T1")
    work.report(studio.companion, "claude", "T1", "Сдано")
    assert not said(), "a handed answer has its own line"


def test_from_outside_through_the_owners_computer_only():
    path = "/api/connected/p/tasks/decide"
    assert pc_owner_route("POST", path) and not owner_route("POST", path) and not pc_owner_route("GET", path)


def test_the_answer_keeps_its_pictures_when_the_file_is_written_over(studio):
    picture = studio.product / "art/face_after.jpg"
    work.take(studio.companion, "claude", "T2")
    pair = {"was": "art/face_before.jpg", "now": "art/face_after.jpg"}
    work.report(studio.companion, "claude", "T2", "Первый", shows=[pair])
    one = studio.work("T2")["attempts"][-1]["shows"][0]
    picture.write_bytes(JPEG + b"new")
    assert (studio.companion / one["now"]["kept"]).read_bytes() == JPEG, "he looks at what was handed in"
    studio.decide("T2", "return", studio.work("T2")["attempts"][-1]["id"], text="Ещё")

    told = answers.taken_words(studio.companion, "T2", "claude", "c")
    assert one["now"]["kept"] in told, "the next «было» is what he saw last"
    with pytest.raises(ValueError, match="одно и то же"):
        work.report(studio.companion, "claude", "T2", "Второй", shows=[{"was": "art/face_after.jpg", "now": "art/face_after.jpg"}])
    work.report(studio.companion, "claude", "T2", "Второй", shows=[{"was": {"root": "companion", "path": one["now"]["kept"]}, "now": "art/face_after.jpg"}])
    two = studio.work("T2")["attempts"][-1]["shows"][0]
    assert two["was"]["kept"] == one["now"]["kept"], "the same picture is held once"
    assert (studio.companion / two["now"]["kept"]).read_bytes() == JPEG + b"new"

    for n in range(3):
        picture.write_bytes(JPEG + bytes([n]))
        work.report(studio.companion, "claude", "T2", f"Ещё {n}", shows=[{"now": "art/face_after.jpg"}])
    held = {f["kept"] for a in studio.work("T2")["attempts"][-3:] for p in a["shows"] for f in p.values() if isinstance(f, dict)}
    assert {p.relative_to(studio.companion).as_posix() for p in (studio.companion / "answers").rglob("*") if p.is_file()} == held


def test_words_of_the_list_are_decided_about_with_the_pictures_he_saw(studio):
    said = studio.task("T1")["said"]
    seen = [p[s]["stamp"] for p in said["shows"] for s in ("was", "now")]
    (studio.product / "art/face_after.jpg").write_bytes(JPEG + b"new")
    assert "Картинки" in studio.decide("T1", "accept", said["id"], 409, seen=seen)["detail"]
    assert not (studio.companion / "answers").exists()
    seen = [p[s]["stamp"] for p in studio.task("T1")["said"]["shows"] for s in ("was", "now")]
    studio.decide("T1", "accept", said["id"], seen=seen)
    (studio.product / "art/face_after.jpg").write_bytes(JPEG)
    shown = studio.work("T1")["attempts"][-1]["shows"][0]["now"]
    assert (studio.companion / shown["kept"]).read_bytes() == JPEG + b"new" and "stamp" not in shown


@pytest.mark.parametrize("handed", [True, False])
def test_one_answer_is_decided_about_once(studio, handed):
    if handed:
        work.take(studio.companion, "claude", "T1")
        work.report(studio.companion, "claude", "T1", "Сдано")
    ref = studio.work("T1")["attempts"][-1]["id"] if handed else studio.task("T1")["said"]["id"]
    studio.decide("T1", "accept", ref)
    assert studio.work("T1")["word"]["kind"] == "accept"
    assert "уже приняли" in studio.decide("T1", "accept", ref, 409)["detail"], "a press sent twice is one word"
    studio.decide("T1", "return", ref, text="Передумал")
    assert "уже вернули" in studio.decide("T1", "accept", ref, 409)["detail"], "a second window does not turn his word over"
    assert [e["kind"] for e in read_events(studio.companion) if e["kind"] in ("accept", "return")] == ["accept", "return"]
    assert studio.work("T1")["word"] == {**studio.work("T1")["attempts"][-1]["decision"], "ref": ref}


@pytest.mark.parametrize("handed", [True, False])
def test_a_tick_taken_back_opens_the_task_again(studio, handed):
    if handed:
        claim = work.take(studio.companion, "claude", "T1")["id"]
        work.report(studio.companion, "claude", "T1", "Сдано", claim_id=claim)
    said = studio.task("T1")["said"]["id"]
    studio.decide("T1", "accept", studio.work("T1")["attempts"][-1]["id"] if handed else said, close=True)
    studio.tick("T1", "open")
    assert studio.work("T1")["word"] is None and studio.work("T1")["attempts"][-1]["decision"]["kind"] == "accept", "what he said stays in the history"
    assert studio.task("T1")["said"]["decision"] is None, "the words in the list wait for him again"
    studio.decide("T1", "return", said, text="Круглее")
    assert studio.work("T1")["word"]["kind"] == "return"


def test_work_that_goes_on_is_not_accepted_any_more(studio):
    studio.decide("T1", "accept", studio.task("T1")["said"]["id"])
    work.take(studio.companion, "claude", "T1")
    assert studio.work("T1")["word"] is None
    assert studio.task("T1")["said"]["decision"]["kind"] == "accept", "the old words are settled all the same"


def test_an_acceptance_older_than_such_words_does_not_hide_the_new_ones(studio):
    from buildbible.onboarding.changes import record_owner_event
    work.take(studio.companion, "claude", "T1")
    result = work.report(studio.companion, "claude", "T1", "Сдано")["id"]
    record_owner_event(studio.companion, "accept", "T1", "Принято", ref=result)
    assert "said" not in studio.task("T1")
    studio.tick("T1", "done")
    studio.tick("T1", "open")
    assert studio.task("T1")["said"]["decision"] is None


def test_his_marks_are_named_by_their_whole_path(studio):
    mark = studio.decide("T1", "return", studio.task("T1")["said"]["id"], marks=[_mark(), _mark(picture=None)])["event"]["marks"][0]
    told = render_changes(pending(studio.companion, "claude"), "claude", companion=studio.companion)
    assert str(studio.companion / mark["picture"]) in told


def test_the_queue_of_the_main_page_does_not_look_for_files(studio, monkeypatch):
    from buildbible.onboarding.attention import attention
    monkeypatch.setattr(answers, "resolve_attachment", lambda *a, **k: pytest.fail("not needed for a title"))
    assert [i["count"] for i in attention(studio.companion)["items"] if i["kind"] == "said_tasks"] == [1]


def test_a_decision_waits_for_the_computer_like_any_order():
    from buildbible.server.pc_queue import order_route
    assert order_route("POST", "/api/connected/p/tasks/decide") == "p"
