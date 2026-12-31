"""The project's documents as a book and the owner's hand on its lists (V-161): reading, editing in place, history."""
import os
import subprocess

import pytest

from buildbible.onboarding import documents as docs
from buildbible.onboarding.brief import queue_items, split_row
from buildbible.onboarding.changes import detect_queue_changes, pending, read_events
from buildbible.server.app import create_app
from buildbible.server.public_policy import owner_route, pc_owner_route
from conftest import owner_client

TASKS = """# Очередь

## Сейчас

- [ ] **T1 Починить дверь.** Скрипит с утра, и это слышно
  во всём доме до самого чердака.

  - [ ] смазать петли
  - [x] купить масло
- [~] **T2 Покрасить забор.**
- [x] **T3 Вымыть окна.**

## Потом

1. [ ] **T4 Посадить сад.**
"""
DECISIONS = """# Журнал решений

| № | Решение | Почему |
|---|---|---|
| D-1 | Брать дерево | Тёплое \\| живое |
| D-2 | Без пластика | |
"""
IDEAS = "# Идеи\n\n## 2026-10-02 — Ночной сад\n\nСветящиеся цветы.\n\nИ пруд.\n"


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """One Studio for the module; every test connects a project of its own."""
    return owner_client(create_app(tmp_path_factory.mktemp("state") / "bb.db"))


@pytest.fixture
def studio(client, tmp_path):
    product = tmp_path / "product"
    files = {"TASKS.md": TASKS, "docs/README.md": "# Книга дома\n", "docs/DECISIONS.md": DECISIONS, "docs/IDEAS.md": IDEAS,
             "docs/rooms/attic.md": "# Чердак\n\nПыльно, но уютно. Ёлка здесь.\n", "AGENTS.md": "Queue: `TASKS.md`.\n",
             ".agents/skills/paint/SKILL.md": "---\nname: paint\n---\n# Красить\n", "docs/archive/old.md": "# Старое\n",
             "output.txt": "1\n2\n", "requirements.txt": "x\n"}
    for rel, text in files.items():
        path = product / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "Первая запись"]):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args], cwd=product, capture_output=True, check=True)
    made = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "companion")})
    assert made.status_code == 200, made.text
    base = f"/api/connected/{made.json()['project_id']}"
    client.get(base)  # the first reading takes the snapshot of the queue

    class Studio:
        def __init__(self):
            self.product, self.companion, self.client, self.base = product, tmp_path / "companion", client, base

        def ask(self, method, path, code=200, **kwargs):
            got = client.request(method, base + path, **kwargs)
            assert got.status_code == code, got.text
            return got.json()

        def kinds(self):
            return [e["kind"] for e in read_events(self.companion) if e["by"] == "owner"]
    return Studio()


def test_library_shelves_and_search(studio):
    lib = studio.ask("GET", "/documents")
    shelves = {s["title"]: [d["path"] for d in s["docs"]] for s in lib["shelves"]}
    assert list(shelves) == ["Главное", "Книга дома", "docs/rooms", "Правила и навыки агентов", "Архив"]
    assert shelves["Главное"] == ["AGENTS.md", "TASKS.md"], "a program's list of packages and its output are not documents"
    roles = {d["path"]: d.get("role") for s in lib["shelves"] for d in s["docs"]}
    assert (roles["TASKS.md"], roles["docs/DECISIONS.md"], roles["docs/IDEAS.md"], roles["AGENTS.md"]) == ("Задачи", "Решения", "Идеи", "Правила для агентов")
    found = studio.ask("GET", "/documents/search", params={"q": "елка уютно"})
    assert [f["path"] for f in found["found"]] == ["docs/rooms/attic.md"] and found["found"][0]["hits"][0]["line"] == 3


def test_a_folder_called_env_is_read_unless_it_is_a_python_environment(studio):
    for rel, text in {"docs/env/SOURCES.md": "# Откуда материалы\n", "env/pyvenv.cfg": "home = x\n", "env/lib/notes.md": "# Чужое\n"}.items():
        (studio.product / rel).parent.mkdir(parents=True, exist_ok=True)
        (studio.product / rel).write_text(text, encoding="utf-8")
    shelves = {s["title"]: [d["path"] for d in s["docs"]] for s in studio.ask("GET", "/documents")["shelves"]}
    assert shelves["Окружение и источники"] == ["docs/env/SOURCES.md"], "an ordinary folder has an ordinary name"
    assert not any("lib/notes.md" in p for docs_ in shelves.values() for p in docs_)


def test_shelves_named_alike_are_told_apart_and_a_folder_inside_stands_together(studio):
    for rel in ("docs/tools/a.md", "tools/b.md", "docs/story/03_end.md", "docs/story/parts/README.md", "docs/story/parts/02.md", "docs/story/01_begin.md"):
        (studio.product / rel).parent.mkdir(parents=True, exist_ok=True)
        (studio.product / rel).write_text("Текст.\n", encoding="utf-8")
    shelves = {s["title"]: [d["path"] for d in s["docs"]] for s in studio.ask("GET", "/documents")["shelves"]}
    assert (shelves["Инструменты"], shelves["tools"]) == (["docs/tools/a.md"], ["tools/b.md"])
    assert shelves["Сюжет"] == ["docs/story/01_begin.md", "docs/story/03_end.md", "docs/story/parts/README.md", "docs/story/parts/02.md"]


def test_the_papers_written_last_come_first(studio):
    for n, rel in enumerate(("docs/DECISIONS.md", "docs/archive/old.md", ".agents/skills/paint/SKILL.md", "docs/rooms/attic.md")):
        os.utime(studio.product / rel, (2_000_000_000 + n, 2_000_000_000 + n))
    recent = studio.ask("GET", "/documents")["recent"]
    assert [r["path"] for r in recent[:2]] == ["docs/rooms/attic.md", "docs/DECISIONS.md"]
    assert recent[0]["changed_at"].startswith("2033-05-18") and not {"docs/archive/old.md", ".agents/skills/paint/SKILL.md"} & {r["path"] for r in recent}


def test_task_text_is_whole_and_edited_in_place(studio):
    view = studio.ask("GET", "/lists/tasks")
    assert [(i["section"], i["status"] == "done") for i in view["items"]].count(("Сейчас", True)) == 1 and len(view["items"]) == 4
    block = studio.ask("GET", "/documents/block", params={"of": "task", "id": "T1"})
    assert block["text"].startswith("- [ ] **T1") and block["text"].endswith("- [x] купить масло"), "the item with everything under it"
    # Somebody adds a line above while the owner is writing: his task is found by its text, the new line stays.
    path = studio.product / "TASKS.md"
    path.write_bytes(path.read_bytes().replace("## Сейчас\n".encode(), "## Сейчас\n\nНовая строка агента.\n".encode()))
    saved = studio.ask("PUT", "/documents/block", json={"path": "TASKS.md", "line": block["line"], "was": block["text"],
                                                       "text": block["text"].replace("Скрипит с утра", "Скрипит всегда")})
    text = path.read_text(encoding="utf-8")
    assert "Скрипит всегда" in text and "Новая строка агента." in text and saved["line"] == block["line"] + 2
    assert text.replace("Скрипит всегда", "Скрипит с утра").replace("\nНовая строка агента.\n", "") == TASKS
    # The same task changed by somebody else meanwhile: nothing is written over.
    refused = studio.ask("PUT", "/documents/block", 409, json={"path": "TASKS.md", "line": block["line"], "was": block["text"], "text": "- [ ] моё"})
    assert "Скрипит всегда" in refused["detail"]["current"]["text"] or refused["detail"]["current"]["line"]
    assert path.read_text(encoding="utf-8") == text


@pytest.mark.parametrize("task, line", [("T1", "- [x] **T1 Починить дверь.** Скрипит с утра, и это слышно"), ("T4", "1. [x] **T4 Посадить сад.**")])
def test_done_is_marked_in_the_file_and_can_be_taken_back(studio, task, line):
    studio.ask("POST", "/lists/tasks/status", json={"task": task, "status": "done"})
    path = studio.product / "TASKS.md"
    assert line in path.read_text(encoding="utf-8").splitlines()
    assert next(i for i in studio.ask("GET", "/lists/tasks")["items"] if i["id"] == task)["status"] == "done"
    assert studio.kinds()[-1] == "task_done" and "task_done" in [e["kind"] for e in pending(studio.companion, "helper")]
    assert detect_queue_changes(studio.companion) == [], "the owner's mark is not reported a second time as an unknown edit"
    studio.ask("POST", "/lists/tasks/status", json={"task": task, "status": "open"})
    assert path.read_text(encoding="utf-8") == TASKS


@pytest.mark.parametrize("text, done", [
    ("# Now\n\n| ID | Task | Status |\n|---|---|---|\n| T-1 | Door | open |\n| T-2 | Fence | closed |\n", "| T-1 | Door | closed |"),
    ("# Очередь\n\n| № | Задача | Статус |\n|---|---|---|\n| T-1 | a \\| b | открыта |\n", "| T-1 | a \\| b | готово |"),
    ("# Backlog\n\n### T-1\n\n- Goal: Door\n- Status: open\n\n### T-2\n\n- Goal: Fence\n- Status: open\n", "- Status: готово"),
    ("# Now\n\n| Task | Next |\n|---|---|\n| **T-1 · OPEN — Door** | nail |\n", "| **T-1 · готово — Door** | nail |"),
])
def test_done_in_tables_and_headings(studio, text, done):
    path = studio.product / "TASKS.md"
    path.write_text(text, encoding="utf-8", newline="\n")
    studio.ask("POST", "/lists/tasks/status", json={"task": "T-1", "status": "done"})
    after = path.read_text(encoding="utf-8")
    assert done in after.splitlines()
    assert sum(a != b for a, b in zip(after.splitlines(), text.splitlines())) == 1, "one line changed"
    assert next(i for i in queue_items(studio.product, "TASKS.md", include_closed=True)["closed"] if i["id"] == "T-1")


def test_a_list_without_marks_is_not_touched(studio):
    path = studio.product / "TASKS.md"
    path.write_text("# Now\n\n| Task | Next |\n|---|---|\n| T-1 Door | nail |\n", encoding="utf-8")
    before = path.read_bytes()
    assert "нет места для отметки" in studio.ask("POST", "/lists/tasks/status", 422, json={"task": "T-1", "status": "done"})["detail"]
    assert path.read_bytes() == before and "task_done" not in studio.kinds()


def test_a_table_row_is_edited_by_cells(studio):
    item = next(i for i in studio.ask("GET", "/registers")["decisions"]["items"] if "дерево" in i["title"])
    block = studio.ask("GET", "/documents/block", params={"of": "decision", "id": item["id"]})
    assert [(c["name"], c["text"]) for c in block["cells"]] == [("№", "D-1"), ("Решение", "Брать дерево"), ("Почему", "Тёплое | живое")]
    studio.ask("PUT", "/documents/block", json={"path": block["path"], "line": block["line"], "was": block["text"],
                                               "cells": ["D-1", "Брать дуб", "Крепче | дороже\nно ненамного"]})
    assert "| D-1 | Брать дуб | Крепче \\| дороже но ненамного |" in (studio.product / "docs/DECISIONS.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("bom, eol", [(b"", "\n"), (b"\xef\xbb\xbf", "\r\n"), (b"", "\r\n")])
def test_whole_page_keeps_encoding_and_line_ends(studio, bom, eol):
    path = studio.product / "docs/rooms/attic.md"
    path.write_bytes(bom + eol.join(["# Чердак", "", "Пыльно.", "", "Конец"]).encode("utf-8"))
    page = studio.ask("GET", "/documents/page", params={"path": "docs/rooms/attic.md"})
    assert page["text"] == "# Чердак\n\nПыльно.\n\nКонец" and page["editable"]
    saved = studio.ask("PUT", "/documents/page", json={"path": "docs/rooms/attic.md", "text": page["text"].replace("Пыльно.", "Чисто.\nСветло."), "base_sha256": page["sha256"]})
    assert path.read_bytes() == bom + eol.join(["# Чердак", "", "Чисто.", "Светло.", "", "Конец"]).encode("utf-8")
    event = [e for e in read_events(studio.companion) if e["kind"] == "document_saved"][-1]
    assert event["target"] == "docs/rooms/attic.md" and "строки 3–4" in event["text"]
    # An old version of the page is not written over a newer one.
    late = studio.ask("PUT", "/documents/page", 409, json={"path": "docs/rooms/attic.md", "text": "x", "base_sha256": page["sha256"]})
    assert late["detail"]["current"]["sha256"] == saved["sha256"]
    past = studio.ask("GET", "/documents/history", params={"path": "docs/rooms/attic.md"})
    assert len(past["kept"]) == 1 and [c["what"] for c in past["commits"]] == ["Первая запись"]
    text = lambda v: studio.ask("GET", "/documents/version", params={"path": "docs/rooms/attic.md", "version": v})["text"]
    assert text(past["kept"][0]["id"]) == page["text"] and "Ёлка здесь" in text(past["commits"][0]["id"])


def test_mixed_line_ends_change_only_where_the_owner_wrote(studio):
    path = studio.product / "docs/rooms/attic.md"
    path.write_bytes(b"a\r\nb\nc\r\nd\n")
    page = studio.ask("GET", "/documents/page", params={"path": "docs/rooms/attic.md"})
    studio.ask("PUT", "/documents/page", json={"path": "docs/rooms/attic.md", "text": "a\nb\nC\nd\n", "base_sha256": page["sha256"]})
    raw = path.read_bytes()
    assert raw.startswith(b"a\r\nb\nC") and raw.endswith(b"d\n")


def test_only_the_newest_versions_are_kept(studio):
    path = "docs/rooms/attic.md"
    for n in range(docs.KEEP_VERSIONS + 3):
        page = studio.ask("GET", "/documents/page", params={"path": path})
        studio.ask("PUT", "/documents/page", json={"path": path, "text": f"# {n}\n", "base_sha256": page["sha256"]})
    kept = studio.ask("GET", "/documents/history", params={"path": path})["kept"]
    assert len(kept) == docs.KEEP_VERSIONS
    assert studio.ask("GET", "/documents/version", params={"path": path, "version": kept[0]["id"]})["text"] == f"# {docs.KEEP_VERSIONS + 1}\n"


def test_what_must_not_be_edited_or_opened(studio, tmp_path):
    old = studio.product / "docs/old_encoding.md"
    old.write_bytes("# Привет".encode("cp1251"))
    page = studio.ask("GET", "/documents/page", params={"path": "docs/old_encoding.md"})
    assert not page["editable"] and "UTF-8" in page["why"] and page["text"] == "# Привет"
    studio.ask("PUT", "/documents/page", 422, json={"path": "docs/old_encoding.md", "text": "x", "base_sha256": page["sha256"]})
    assert old.read_bytes() == "# Привет".encode("cp1251")
    (tmp_path / "secret.md").write_text("чужое", encoding="utf-8")
    for bad in ("../secret.md", str(tmp_path / "secret.md"), ".git/config", "docs/none.md"):
        studio.ask("GET", "/documents/page", 422, params={"path": bad})
    (studio.product / "code.py").write_text("x = 1\n", encoding="utf-8")
    studio.ask("GET", "/documents/page", 422, params={"path": "code.py"})


def test_new_document(studio):
    made = studio.ask("POST", "/documents/new", 201, json={"folder": "docs/rooms", "name": "podval", "title": "Подвал"})
    assert made["path"] == "docs/rooms/podval.md" and (studio.product / "docs/rooms/podval.md").read_text(encoding="utf-8") == "# Подвал\n\n"
    assert "уже есть" in studio.ask("POST", "/documents/new", 422, json={"folder": "docs/rooms", "name": "podval.md", "title": "Другой"})["detail"]
    for folder, name in (("..", "a"), ("docs/none", "a"), ("docs", "a/b"), ("docs", "con"), ("docs", "a?")):
        studio.ask("POST", "/documents/new", 422, json={"folder": folder, "name": name, "title": "Т"})
    assert studio.kinds().count("document_new") == 1


def test_own_decisions_and_ideas(studio):
    made = studio.ask("POST", "/lists/records", 201, json={"kind": "decision", "text": "Двери только наружу\nТак велит пожарный."})
    first = studio.ask("GET", "/registers")["decisions"]["items"][0]
    assert (first["id"], first["own"], first["title"], first["text"]) == (made["id"], True, "Двери только наружу", "Так велит пожарный.")
    studio.ask("PUT", "/lists/records", json={"item": made["id"], "text": "Двери внутрь"})
    assert studio.ask("GET", "/registers")["decisions"]["items"][0]["title"] == "Двери внутрь"
    with (studio.product / "docs/DECISIONS.md").open("a", encoding="utf-8") as f:
        f.write("| D-3 | Двери внутрь | |\n")
    items = studio.ask("GET", "/registers")["decisions"]["items"]
    assert [i["source"] for i in items if i["title"] == "Двери внутрь"] == ["docs/DECISIONS.md"], "once it is in the file, the file is shown"
    idea = studio.ask("POST", "/lists/records", 201, json={"kind": "idea", "text": "Качели"})
    studio.ask("POST", "/lists/records/remove", json={"item": idea["id"]})
    assert "Качели" not in [i["title"] for i in studio.ask("GET", "/registers")["ideas"]["items"]]
    studio.ask("POST", "/lists/records/remove", 422, json={"item": idea["id"]})


def test_an_idea_becomes_a_task(studio):
    idea = next(i for i in studio.ask("GET", "/registers")["ideas"]["items"] if "Ночной сад" in i["title"])
    assert "И пруд." in studio.ask("GET", "/documents/block", params={"of": "idea", "id": idea["id"]})["text"]
    moved = studio.ask("POST", "/lists/ideas/state", json={"item": idea["id"], "state": "task"})
    own = studio.ask("GET", "/lists/tasks")["own"]
    assert own[0]["id"] == moved["task"] and "Ночной сад" in own[0]["text"] and "docs/IDEAS.md" in own[0]["text"]
    state = lambda: next(i for i in studio.ask("GET", "/registers")["ideas"]["items"] if i["id"] == idea["id"]).get("state")
    assert state()["task"] == moved["task"]
    studio.ask("POST", "/lists/ideas/state", 422, json={"item": idea["id"], "state": "task"})
    studio.ask("POST", "/lists/ideas/state", json={"item": idea["id"], "state": "new"})
    assert state() is None
    # A task of the owner's own: his words can be changed, and it can be done and opened again.
    studio.ask("PUT", "/lists/records", json={"item": moved["task"], "text": "Сад при луне"})
    studio.ask("POST", "/lists/tasks/status", json={"task": moved["task"], "status": "done"})
    assert studio.client.get(studio.base).json()["owner_tasks"] == [], "a done task leaves the open ones"
    assert studio.ask("GET", "/lists/tasks")["own"] == [{"id": moved["task"], "text": "Сад при луне", "at": own[0]["at"], "done": True}]


def test_the_journal_kinds_are_written_only_by_their_own_service(studio):
    for kind in ("task_done", "document_saved", "decision_new", "idea_state", "own_text"):
        assert studio.client.post(studio.base + "/events", json={"kind": kind, "target": "T1", "text": "x"}).status_code == 422


def test_from_outside_through_the_owners_computer_only():
    base = "/api/connected/p"
    for method, path in (("GET", "/documents"), ("GET", "/documents/page"), ("PUT", "/documents/page"), ("PUT", "/documents/block"),
                         ("POST", "/documents/new"), ("GET", "/lists/tasks"), ("POST", "/lists/tasks/status"), ("POST", "/lists/records"),
                         ("PUT", "/lists/records"), ("POST", "/lists/records/remove"), ("POST", "/lists/ideas/state")):
        assert pc_owner_route(method, base + path) and not owner_route(method, base + path), (method, path)


def test_split_row():
    assert split_row("| a \\| b | | c |") == ["a | b", "", "c"]
    assert split_row("a | b") == ["a", "b"]


@pytest.mark.parametrize("others, word", [
    (["отменено", "отменено", "готово"], "готово"),
    (["merged #41"], "готово"),
    (["сделано", "сделано 12.10"], "сделано"),
    (["done", "cancelled"], "done"),
])
def test_done_is_said_in_the_lists_own_word_but_never_in_another_tasks_word(studio, others, word):
    rows = "".join(f"| K-{n + 2} | Дело {n} | {said} |\n" for n, said in enumerate(others))
    (studio.product / "TASKS.md").write_text(f"| ID | Задача | Статус |\n|---|---|---|\n| K-1 | Мост | в работе |\n{rows}", encoding="utf-8")
    studio.ask("POST", "/lists/tasks/status", json={"task": "K-1", "status": "done"})
    assert (studio.product / "TASKS.md").read_text(encoding="utf-8").splitlines()[2] == f"| K-1 | Мост | {word} |"


@pytest.mark.parametrize("raw, kind", [("не сделано", "open"), ("Не готово", "open"), ("not done", "open"), ("сделано", "done"), ("готово, кроме окон", "done")])
def test_not_done_is_not_done(raw, kind):
    from buildbible.onboarding.brief import _status_kind
    assert _status_kind(raw) == kind


def test_a_save_that_did_not_happen_pushes_no_earlier_version_out(studio, monkeypatch):
    for n in range(3):
        base = studio.ask("GET", "/documents/page", params={"source": "product", "path": "docs/README.md"})["sha256"]
        docs.save(studio.companion, "product", "docs/README.md", f"# Книга {n}\n", base)
    before = len(docs.history(studio.companion, "product", "docs/README.md")["kept"])

    def busy(path, update, *_a):
        update(path.read_bytes())
        raise PermissionError("busy")
    monkeypatch.setattr(docs, "atomic_update_file_cas", busy)
    for _ in range(docs.KEEP_VERSIONS + 2):
        with pytest.raises(docs.DocumentError, match="занят"):
            docs.save(studio.companion, "product", "docs/README.md", "# Другая\n", None)
    assert len(docs.history(studio.companion, "product", "docs/README.md")["kept"]) == before + 1


def test_a_record_that_begins_like_another_is_shown_and_a_twin_is_refused(studio):
    long = "Светящиеся цветы вдоль всей дорожки от калитки до самого пруда и"
    first = studio.ask("POST", "/lists/records", code=201, json={"kind": "idea", "text": f"{long} обратно"})["id"]
    second = studio.ask("POST", "/lists/records", code=201, json={"kind": "idea", "text": f"{long} дальше"})["id"]
    shown = {i["id"] for i in studio.ask("GET", "/registers")["ideas"]["items"]}
    assert {first, second} <= shown
    from buildbible.onboarding import owner_lists
    with pytest.raises(ValueError, match="уже есть"):
        owner_lists.add(studio.companion, "idea", "Ночной сад\n\nЕщё раз.")
