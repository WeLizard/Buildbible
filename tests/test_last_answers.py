"""A page begins with the last answer to a question that takes seconds, and has it checked beside (V-189)."""
from __future__ import annotations

import os

import pytest

from buildbible.onboarding import jobs, last_answers
from buildbible.server.app import create_app
from conftest import owner_client


class Shelf:
    """A tool whose list takes long to find: every reading of it is counted."""

    def __init__(self):
        self.cards, self.read, self.later = ["стул"], 0, False

    def act(self, action, payload, state_dir):
        if action == "touch":
            return {"done": True}
        self.read += 1
        return {"cards": [*self.cards, payload.get("q", "")], **({"later": True} if self.later else {})}


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "TOOLS", dict(jobs.TOOLS))
    made = Shelf()
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<!doctype html>", encoding="utf-8")
    jobs.register_tool(jobs.Tool(id="slow-shelf", title="Полка", about="", operations=[], ui_dir=tmp_path / "ui", action_fn=made.act, kept_actions=("list",)))
    app = create_app(db_path=tmp_path / "state" / "studio.db")
    made.http = owner_client(app)
    made.state = tmp_path / "state"
    made.ask = lambda have=None, action="list", **payload: made.http.post("/api/workbench/tools/slow-shelf/action", json={"action": action, "payload": payload, **({} if have is None else {"have": have})})
    return made


def test_the_first_time_the_question_is_worked_out_and_the_second_time_the_last_answer_comes_at_once(shelf):
    first = shelf.ask("").json()
    assert first["answer"] == {"cards": ["стул", ""]} and "kept" not in first and shelf.read == 1
    again = shelf.ask("").json()
    assert again == {"sign": first["sign"], "answer": first["answer"], "kept": True} and shelf.read == 1


def test_the_same_list_is_not_sent_twice_and_a_changed_one_is(shelf):
    sign = shelf.ask("").json()["sign"]
    assert shelf.ask(sign).json() == {"sign": sign, "same": True}
    shelf.cards.append("стол")
    fresh = shelf.ask(sign).json()
    assert fresh["answer"]["cards"] == ["стул", "стол", ""] and fresh["sign"] != sign
    assert shelf.ask("").json()["answer"] == fresh["answer"]   # the next opening begins with it


def test_every_question_has_an_answer_of_its_own(shelf):
    shelf.ask("", q="дуб")
    assert shelf.ask("", q="ель").json()["answer"]["cards"] == ["стул", "ель"]


def test_a_new_project_under_the_name_of_an_old_one_does_not_begin_with_the_old_list(shelf):
    ask = lambda where: jobs.tool_answer("slow-shelf", "list", {"kind": "a"}, shelf.state, "", where)
    first = ask("D:/old-companion")
    assert "kept" not in first and ask("D:/old-companion")["kept"] is True
    assert "kept" not in ask("D:/new-companion")


def test_a_list_that_is_still_being_read_is_not_what_the_next_opening_begins_with(shelf):
    shelf.later = True
    assert shelf.ask("").json()["answer"]["later"] is True
    shelf.later = False
    assert "kept" not in shelf.ask("").json()


def test_a_list_read_the_usual_way_is_the_last_one_too(shelf):
    shelf.ask("")
    shelf.cards.append("стол")
    assert shelf.ask().json()["cards"] == ["стул", "стол", ""]
    assert shelf.ask("").json()["answer"]["cards"] == ["стул", "стол", ""] and shelf.read == 2


def test_without_the_sign_the_action_answers_as_before_and_an_action_that_changes_something_is_never_kept(shelf):
    assert shelf.ask().json() == {"cards": ["стул", ""]}
    assert shelf.ask("", action="touch").status_code == 422 and shelf.ask(action="touch").json() == {"done": True}


def test_a_damaged_or_missing_cache_costs_only_time(shelf):
    shelf.ask("")
    folder = shelf.state / "cache" / "tool-slow-shelf"
    file, = folder.glob("*.json")
    file.write_text('{"cards": [', encoding="utf-8")
    assert "kept" not in shelf.ask("").json()
    assert shelf.ask("").json()["kept"] is True   # it was written again over the damaged one
    file.unlink()
    assert "kept" not in shelf.ask("").json()


def test_the_cache_does_not_grow_without_end(tmp_path, monkeypatch):
    monkeypatch.setattr(last_answers, "MOST", 3)
    for n in range(5):
        last_answers.keep(tmp_path, "area", f"q{n}", {"n": n})
        os.utime(last_answers.file_of(tmp_path, "area", f"q{n}"), (n, n))
    assert [last_answers.kept(tmp_path, "area", f"q{n}") for n in range(5)] == [None, None, {"n": 2}, {"n": 3}, {"n": 4}]


def test_only_lists_are_kept_by_the_tools_of_the_studio(tmp_path):
    """Whatever is named in ``kept_actions`` is asked twice at every opening: it may only read."""
    jobs.load_operations(tmp_path)
    assert {(tool.id, action) for tool in jobs.TOOLS.values() for action in tool.kept_actions} == {
        ("models", "shelf"), ("mesh-check", "overview"), ("dossier", "shelf"), ("dossier", "kits"), ("textures", "library")}
