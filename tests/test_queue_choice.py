"""The owner names the project's task list, and the choice holds.

Observation proposes a canonical queue; often it is the wrong file (a handoff note instead of the
list in a private docs folder). The owner's word goes to the companion, the mapping in force follows
it, a later look at the project keeps it, and the setup question about the queue is closed.
"""
import json
import subprocess
from pathlib import Path

import pytest

from buildbible.onboarding import adopt, observe
from buildbible.onboarding.adopt import adopt_project, choose_queue
from buildbible.onboarding.attention import attention
from buildbible.onboarding.brief import build_brief, render_compact
from buildbible.onboarding.changes import canonical_queue, read_events
from buildbible.server.app import create_app
from conftest import owner_client


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def two_queues(tmp_path):
    root = tmp_path / "product"
    _write(root, "TASKS.md", "- [ ] one\n- [x] two\n")
    _write(root, "docs/BACKLOG.md", "- [ ] first\n- [ ] second\n- [ ] third\n")
    return root


def _mapping(companion):
    return json.loads((companion / "onboarding" / "mapping.json").read_text(encoding="utf-8"))


def test_the_owner_choice_becomes_the_queue_and_survives_a_new_look(two_queues, tmp_path):
    companion = tmp_path / "companion"
    db = tmp_path / "bb.db"
    adopt_project(two_queues, companion, db_path=db)
    before = _mapping(companion)
    asked = [n for n, q in enumerate(before["owner_questions"], 1) if q["topic"] == "queue"]
    assert asked, "two live queues should raise the queue question"
    assert {item["target"] for item in attention(companion)["items"]} >= {f"owner-question-{asked[0]}"}

    made = choose_queue(companion, "product", "docs/BACKLOG.md")
    assert made["items"] == 3
    assert canonical_queue(companion)["path"] == "docs/BACKLOG.md"
    mapping = _mapping(companion)
    assert mapping["queue"]["basis"] == adopt.OWNER_BASIS
    roles = {r["path"]: r["role"] for r in mapping["queue"]["registers"]}
    assert roles["docs/BACKLOG.md"] == "canonical" and roles["TASKS.md"] != "canonical"
    # Same number of setup questions in the same order: the Studio answers them by number.
    assert [q["topic"] for q in mapping["owner_questions"]] == [q["topic"] for q in before["owner_questions"]]
    assert not any(item["target"] == f"owner-question-{asked[0]}" for item in attention(companion)["items"])
    answer = [e for e in read_events(companion) if e["kind"] == "answer"]
    assert answer and answer[-1]["by"] == "owner" and "docs/BACKLOG.md" in answer[-1]["text"]
    assert "указал владелец" in (companion / "onboarding" / "MAPPING.md").read_text(encoding="utf-8")
    still_open = len(before["owner_questions"]) - len(asked)
    owner_lines = [l for l in render_compact(build_brief(companion)).splitlines() if l.startswith("OWNER")]
    assert owner_lines == ([f"OWNER {still_open} open questions; do not decide for the owner"] if still_open else [])

    adopt_project(two_queues, companion, db_path=db)  # a new look proposes again; the owner's word stays
    assert canonical_queue(companion)["path"] == "docs/BACKLOG.md"


def test_a_file_that_is_gone_is_no_choice(two_queues, tmp_path):
    companion = tmp_path / "companion"
    db = tmp_path / "bb.db"
    adopt_project(two_queues, companion, db_path=db)
    choose_queue(companion, "product", "docs/BACKLOG.md")
    (two_queues / "docs" / "BACKLOG.md").unlink()
    adopt_project(two_queues, companion, db_path=db)
    assert _mapping(companion)["queue"]["basis"] != adopt.OWNER_BASIS


@pytest.mark.parametrize("path", ["../outside.md", "C:/x.md", "/etc/passwd", "missing.md", ""])
def test_only_a_file_inside_the_source_can_be_the_queue(two_queues, tmp_path, path):
    companion = tmp_path / "companion"
    adopt_project(two_queues, companion, db_path=tmp_path / "bb.db")
    _write(tmp_path, "outside.md", "- [ ] not here\n")
    with pytest.raises(ValueError):
        choose_queue(companion, "product", path)
    with pytest.raises(ValueError):
        choose_queue(companion, "nowhere", "TASKS.md")
    assert not (companion / "onboarding" / adopt.OWNER_QUEUE).exists()


def test_the_studio_lists_files_and_applies_the_choice(two_queues, tmp_path):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    connected = client.post("/api/connected", json={"product": str(two_queues)}).json()
    url = f"/api/connected/{connected['project_id']}/mapping/queue"
    listed = client.get(url).json()
    assert {c["path"] for c in listed["candidates"]} >= {"TASKS.md", "docs/BACKLOG.md"}
    assert listed["sources"][0]["id"] == "product" and not listed["owner_chose"]
    assert client.post(url, json={"path": "../x.md"}).status_code == 422
    made = client.post(url, json={"source_id": "product", "path": "docs/BACKLOG.md"})
    assert made.status_code == 200, made.text
    assert client.get(url).json()["current"]["path"] == "docs/BACKLOG.md"
    brief = client.get(f"/api/connected/{connected['project_id']}").json()
    assert brief["brief"]["queue"]["path"] == "docs/BACKLOG.md"


def test_a_private_docs_folder_kept_out_of_git_is_still_read(tmp_path):
    root = tmp_path / "product"
    _write(root, "README.md", "# app\n")
    _write(root, ".gitignore", ".docs/\n")
    _write(root, ".docs/planning/TASKS.md", "- [ ] hidden task\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    files = {f.relative_to(root).as_posix() for f in observe._walk(root).files}
    assert ".docs/planning/TASKS.md" in files
    report = observe.observe_project(root)
    assert ".docs" in report["docs"]["private_roots"]


def test_a_table_whose_first_cell_carries_key_status_and_title(tmp_path):
    from buildbible.onboarding.brief import queue_items
    _write(tmp_path, "ROADMAP.md",
           "# План\n\n### Слоты\n\n| Слот | Наблюдение |\n| --- | --- |\n| `welcome` | нет GIF |\n\n"
           "## Этапы\n\n| ID / статус | Зависит от | Результат |\n| --- | --- | --- |\n"
           "| **KN-00 · TODO — базовая фиксация** | — | Записана ревизия. |\n"
           "| **KN-03 · IN PROGRESS — устойчивость связи** | KN-00 | Связь возвращается. |\n"
           "| **KN-09 · DONE — старое** | — | Сделано. |\n")
    q = queue_items(tmp_path, "ROADMAP.md")
    assert [(i["id"], i["status"], i["title"]) for i in q["items"]] == [
        ("KN-00", "open", "базовая фиксация"), ("KN-03", "in_progress", "устойчивость связи")]
    assert q["done"] == 1 and q["items"][1]["detail"] == "Связь возвращается."


def test_a_backlog_of_keyed_headings_with_fields(tmp_path):
    from buildbible.onboarding.brief import queue_items
    _write(tmp_path, "todo.md",
           "# TODO\n\n## P0\n\n### BG-P0-01\n\n- Outcome: Канон документации.\n- Done when: README есть.\n\n"
           "### BG-P0-02\n\n- Outcome: Объём среза.\n- Status: done\n\n## Deferred\n\n### BG-DEF-01\n\n- Outcome: Позже.\n")
    q = queue_items(tmp_path, "todo.md")
    assert q["method"] == "keyed headings"
    assert [(i["id"], i["title"], i["section"]) for i in q["items"]] == [
        ("BG-P0-01", "Канон документации.", "P0"), ("BG-DEF-01", "Позже.", "Deferred")]
    assert q["items"][0]["detail"] == "README есть." and q["done"] == 1
