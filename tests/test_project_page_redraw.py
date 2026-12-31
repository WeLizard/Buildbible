"""The project page draws its questions, decisions and ideas as soon as they are read, unless the owner is busy.

Busy means a form the owner works in: a focused field, a form with typed text, an empty form the owner opened and
sees. The standing empty «Новое поручение» form of the hidden «Агенты» tab is not: with it counted, a project with
agents kept «Читаю вопросы, решения и идеи проекта…» for ever (found by tools/e2e/studio_manual_work_check.py)."""
from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"


def test_the_standing_empty_agent_form_does_not_hold_the_questions_back():
    js = (WEB / "connected.js").read_text(encoding="utf-8")
    busy = js[js.index("function pageBusy()"):js.index("function redrawWhenQuiet")]
    assert "typedIn(form)" in busy
    assert "!form.closest('[hidden]')" in busy and "!form.closest('.ag-new')" in busy
    assert "/^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName)" in busy
    # On the shown tab the same form must not take the cursor by itself: a focused field is «busy» too.
    assert "if (!spec.standing) area.focus();" in (WEB / "runs.js").read_text(encoding="utf-8")
