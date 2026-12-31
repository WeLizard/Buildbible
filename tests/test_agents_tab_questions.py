"""The «Агенты» tab does not only count the questions agents wait on — it shows them, and it says plainly
which agents can be given work from BuildBible and which cannot yet.

Found on the owner's project: the tab said «Агенты ждут вашего ответа: 7» and, beside it, «Агенты здесь ещё
не работали» — the seven questions (asked by agents working in their own windows) were nowhere to answer.
"""
from pathlib import Path

from buildbible.onboarding import questions, runs
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.changes import _record, read_events

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"


def test_a_question_of_an_agent_working_in_its_own_window_belongs_to_no_run(tmp_path):
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Сделать.**\n", encoding="utf-8")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    asked = _record(companion, "agent:claude", "agent_question", None, "Какой порт занять?")
    waiting = [q for q in questions.agent_questions(read_events(companion)) if not q["answer"]]
    assert [(q["id"], q["agent"], q["run"]) for q in waiting] == [(asked["id"], "claude", None)]
    assert runs.list_runs(companion) == [], "no run was started from BuildBible, and the question still waits"
    questions.answer_agent(companion, asked["id"], "8080")
    assert [q["answer"]["text"] for q in questions.agent_questions(read_events(companion))] == ["8080"]


def test_the_tab_shows_the_waiting_questions_and_says_what_the_list_of_agents_means():
    page = (WEB / "runs.js").read_text(encoding="utf-8")
    assert "const QUESTIONS = '__questions__'" in page and "s.sel === QUESTIONS" in page
    assert "`Агенты спрашивают вас: ${waiting.length}`" in page and "waiting.map(q => questionBox(projectId, q," in page
    assert "'data-act': 'questions'" in page, "the count is a button that opens the questions"
    assert "Агенты здесь ещё не работали" not in page, "agents working in their own windows did work here"
    # a project without errands shows the form with ready examples instead of a note that there is nothing yet
    assert "|| { id: NEW }).id" in page and "const EXAMPLES = [" in page
    assert "(не проверено)" not in page and "ещё не проверен" in page
    assert "function othersNote" in page and "Запустить отсюда нельзя" in page


def test_the_answer_form_sends_only_the_answer_and_continues_separately():
    page = (WEB / "questions.js").read_text(encoding="utf-8")
    assert "continue_run" not in page
    assert "/continue`" in page and "question_id: question }" in page, "the server names the answer to go on with"


def test_work_can_be_left_for_an_agent_in_its_own_window_where_the_owner_is_signed_in(tmp_path):
    """Found on the owner's computer: the command-line agent BuildBible starts was not signed in, though the
    desktop application of the same vendor was — they are signed in apart. Work left «в окно агента» starts
    nothing: it is a task of the owner that a connected agent gets as a change."""
    from buildbible.onboarding import changes as ch
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Сделать.**\n", encoding="utf-8")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    made = ch.record_owner_event(companion, "create", None, "Проверь настройку инструментов и напиши, что не так.")
    assert made["target"].startswith("new-") and made["by"] == "owner"
    seen = [e for e in ch.pending(companion, "claude") if e["id"] == made["id"]]
    assert seen and seen[0]["text"].startswith("Проверь настройку"), "an agent working in its own window gets the work"
    assert runs.list_runs(companion) == [], "nothing was started"

    page = (WEB / "runs.js").read_text(encoding="utf-8")
    assert "const WINDOW = '__window__'" in page and "'Агент, открытый у меня в окне'" in page
    assert "JSON.stringify({ kind: 'create', text: note })" in page
    assert "тот же агент" not in page, "a desktop application and the command-line agent are signed in apart"
    assert "вход в настольном приложении на него не распространяется" in page
    assert "выберите в поручении «Агент, открытый у меня в окне»" in page, "a sign-in failure names the way that needs no sign-in"
    assert "не подключён ни один агент" in page, "said before the work is left where nobody will see it"
