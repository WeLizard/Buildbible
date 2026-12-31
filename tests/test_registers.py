"""Items of a connected project's own registers: questions, decisions, ideas (read-only, answers in the journal)."""
import hashlib
import json

from fastapi.testclient import TestClient

from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.observe import observe_project
from buildbible.onboarding.registers import answer_question, normalize_status, parse_json, parse_markdown, registers_view
from buildbible.server.app import create_app
from conftest import owner_client

QUESTIONS_MD = """# Open questions

## Q-1 Which format do we ship?

Status: open
Author: Reviewer

Needs a call on the export format.

## Q-2 Where do logs live?

**Status:** Answered
Answer: In the shared folder.

## Q-3 Old topic

Status: closed, not needed any more
"""

DECISIONS_MD = """# Decision log

```text
ADR-XXX — Title
Status: Proposed / Accepted / Superseded
```

## ADR-001 — Use a plain database

Status: Accepted for prototype

Decision: keep it simple.

## ADR-002 — Cloud sync

**Status:** Proposed (2026-03-01)

## ADR-003 — Old layout

Status: Superseded by ADR-001
"""

IDEAS_MD = """# Idea inbox

## YYYY-MM-DD — short name

Template entry, not an idea.

## IDEA-0001 — 2026-09-14 — Sticky floors

**Status:** RAW

Floors that slow the player down.

## 2026-10-02 — Night mode

Free text of the idea.
"""

STORE = {"version": 1, "questions": [
    {"id": "q-a1", "title": "Pick a palette", "context": "Two candidates exist.", "status": "open",
     "author": "Reviewer", "created_at": "2026-09-29T10:00:00+00:00", "answer": None},
    {"id": "q-b2", "title": "Rename the module", "context": "Naming clash.", "status": "closed",
     "answer": {"text": "Renamed.", "by": "someone", "at": "2026-09-30T08:00:00+00:00"}},
]}


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _content(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _product(tmp_path):
    product = tmp_path / "app"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Scene.**\n- [ ] **T2 Sound.**\n")
    _write(product, "docs/OPEN_QUESTIONS.md", QUESTIONS_MD)
    _write(product, "docs/DECISIONS_LOG.md", DECISIONS_MD)
    _write(product, "docs/ideas/IDEA_INBOX.md", IDEAS_MD)
    _write(product, "docs/workbench/questions.json", json.dumps(STORE))
    _write(product, "docs/archive/OLD_QUESTIONS.md", "## Q-9 Ancient\n\nStatus: open\n")
    _write(product, "docs/BACKLOG_IDEAS_NOTES.md", "Just prose about ideas, no entries at all.\n")
    return product


def _connect(tmp_path):
    product = _product(tmp_path)
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return product, companion


def test_status_words_map_to_the_closed_vocabulary():
    assert normalize_status("Accepted for prototype", "decisions") == "accepted"
    assert normalize_status("Proposed (2026-03-01), does not change accepted ADR", "decisions") == "proposed"
    assert normalize_status("Superseded by D-4", "decisions") == "superseded"
    assert normalize_status("закрыт", "questions") == "closed"
    assert normalize_status("RAW", "ideas") == "raw"
    assert normalize_status("something else", "questions") == "other"


def test_markdown_questions_keep_status_author_and_answer():
    items = {i["id"]: i for i in parse_markdown(QUESTIONS_MD, "docs/q.md", "questions")}
    q1, q2, q3 = items["docs/q.md#Q-1"], items["docs/q.md#Q-2"], items["docs/q.md#Q-3"]
    assert (q1["status"], q1["author"], q1["title"]) == ("open", "Reviewer", "Which format do we ship?")
    assert q1["text"] == "Needs a call on the export format." and q1["line"] == 3
    assert (q2["status"], q2["answer"]) == ("answered", {"text": "In the shared folder.", "at": ""})
    assert q3["status"] == "closed" and q3["status_text"].startswith("closed")


def test_adr_decisions_skip_the_template_in_a_code_fence():
    items = parse_markdown(DECISIONS_MD, "log.md", "decisions")
    assert [(i["id"].split("#")[1], i["status"]) for i in items] == [
        ("ADR-001", "accepted"), ("ADR-002", "proposed"), ("ADR-003", "superseded")]
    assert items[0]["title"] == "Use a plain database" and items[0]["status_text"] == "Accepted for prototype"


def test_dated_ideas_and_placeholders():
    items = parse_markdown(IDEAS_MD, "ideas.md", "ideas")
    assert [(i["title"], i["date"], i["status"]) for i in items] == [
        ("Sticky floors", "2026-09-14", "raw"), ("Night mode", "2026-10-02", "raw")]
    assert items[0]["id"] == "ideas.md#IDEA-0001" and items[1]["id"].startswith("ideas.md#night-mode")


def test_checkbox_and_table_registers():
    boxes = parse_markdown("- [ ] first thing\n- [x] second thing\n", "q.md", "questions")
    assert [(i["title"], i["status"]) for i in boxes] == [("first thing", "open"), ("second thing", "closed")]
    table = "| ID | Question | Status |\n|---|---|---|\n| Q1 | Which engine? | open |\n| Q2 | Which font? | done |\n"
    rows = parse_markdown(table, "t.md", "questions")
    assert [(i["id"], i["title"], i["status"]) for i in rows] == [
        ("t.md#Q1", "Which engine?", "open"), ("t.md#Q2", "Which font?", "closed")]


def test_view_reads_all_registers_and_leaves_the_product_untouched(tmp_path):
    product, companion = _connect(tmp_path)
    before = _content(product)
    view = registers_view(companion)
    questions = {i["id"]: i for i in view["questions"]["items"]}
    assert "docs/OPEN_QUESTIONS.md#Q-1" in questions and "docs/workbench/questions.json#q-a1" in questions
    store_closed = questions["docs/workbench/questions.json#q-b2"]
    assert store_closed["status"] == "closed" and store_closed["answer"]["text"] == "Renamed."
    assert questions["docs/workbench/questions.json#q-a1"]["date"] == "2026-09-29"
    assert not any("OLD_QUESTIONS" in i["source"] for i in view["questions"]["items"]), "archived registers stay out"
    assert [i["status"] for i in view["decisions"]["items"]] == ["accepted", "proposed", "superseded"]
    assert [i["title"] for i in view["ideas"]["items"]] == ["Sticky floors", "Night mode"]
    for block in view.values():
        assert block["sources"]
        for item in block["items"]:
            fields = {"id", "title", "status", "status_text", "date", "author", "text", "source", "line", "answer"}
            assert set(item) == (fields | {"bucket"} if block is view["questions"] else fields)
            assert len(item["text"]) <= 400
    assert _content(product) == before


def test_unparsed_register_is_listed_without_items(tmp_path):
    product = tmp_path / "app"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Scene.**\n- [ ] **T2 Sound.**\n")
    _write(product, "docs/QUESTIONS.md", "Some free prose about questions without any markup.\n")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    block = registers_view(companion)["questions"]
    assert block["items"] == [] and block["sources"] == [{"path": "docs/QUESTIONS.md", "source": "product", "items": 0, "parsed": False}]


def test_observe_finds_ideas_registers_and_skips_archived(tmp_path):
    product = _product(tmp_path)
    ideas = observe_project(product)["registers"]["ideas"]
    live = {e["path"] for e in ideas if not e["archived"]}
    assert "docs/ideas/IDEA_INBOX.md" in live and "docs/BACKLOG_IDEAS_NOTES.md" in live
    _write(product, "docs/archive/IDEA_OLD.md", "## IDEA-1 — Gone\n")
    archived = {e["path"] for e in observe_project(product)["registers"]["ideas"] if e["archived"]}
    assert archived == {"docs/archive/IDEA_OLD.md"}


def test_answer_round_trip_writes_the_journal_only(tmp_path):
    product, companion = _connect(tmp_path)
    before = _content(product)
    item_id = "docs/OPEN_QUESTIONS.md#Q-1"
    item = answer_question(companion, item_id, "Ship the compact format.")
    assert item["status"] == "answered" and item["answer"]["text"] == "Ship the compact format." and item["answer"]["at"]
    again = answer_question(companion, item_id, "Actually, the long one.")
    assert again["answer"]["text"] == "Actually, the long one.", "the latest answer wins"
    lines = (companion / "events" / "events.jsonl").read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines]
    assert [(e["kind"], e["target"], e["by"]) for e in events] == [("question_answer", item_id, "owner")] * 2
    assert _content(product) == before


def test_answer_refuses_unknown_items_and_path_escape(tmp_path):
    _, companion = _connect(tmp_path)
    for bad in ("../outside.md#Q-1", "docs/OPEN_QUESTIONS.md#Q-99", "docs/DECISIONS_LOG.md#ADR-001", "", "x" * 500):
        try:
            answer_question(companion, bad, "text")
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad!r}")
    assert not (companion / "events" / "events.jsonl").exists()


def test_register_paths_cannot_escape_the_product(tmp_path):
    _, companion = _connect(tmp_path)
    secret = tmp_path / "secret_questions.md"
    secret.write_text("## Q-7 Leaked\n\nStatus: open\n", encoding="utf-8")
    report_file = companion / "onboarding" / "observe.json"
    report = json.loads(report_file.read_text(encoding="utf-8"))
    report["registers"]["questions"].append({"path": "../secret_questions.md", "layout": "file", "archived": False})
    report_file.write_text(json.dumps(report), encoding="utf-8")
    assert not any("Leaked" in i["title"] for i in registers_view(companion)["questions"]["items"])


def test_studio_routes(tmp_path):
    product = _product(tmp_path)
    before = _content(product)
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    anonymous = TestClient(create_app(db_path=tmp_path / "other" / "bb.db"))
    assert anonymous.get("/api/connected/app/registers").status_code == 401
    assert client.post("/api/connected", json={"product": str(product)}).status_code == 200
    view = client.get("/api/connected/app/registers").json()
    assert set(view) == {"questions", "decisions", "ideas"}
    open_q = next(i for i in view["questions"]["items"] if i["title"] == "Which format do we ship?")
    sent = client.post("/api/connected/app/registers/answer", json={"item_id": open_q["id"], "text": "Compact"})
    assert sent.json()["status"] == "answered"
    assert client.post("/api/connected/app/registers/answer", json={"item_id": "../x#1", "text": "no"}).status_code == 422
    assert client.post("/api/connected/app/registers/answer", json={"item_id": open_q["id"], "text": ""}).status_code == 422
    assert client.get("/api/connected/missing/registers").status_code == 404
    after = client.get("/api/connected/app/registers").json()
    assert next(i for i in after["questions"]["items"] if i["id"] == open_q["id"])["answer"]["text"] == "Compact"
    assert _content(product) == before

LONG_QUESTION_TITLE = ('A detailed question title ' + ('with context ' * 20)).strip()
LONG_QUESTION_BODY = 'Long question context with all necessary details. ' * 140


def test_questions_keep_long_titles_and_bodies_in_markdown_formats():
    from buildbible.onboarding.registers import parse_markdown

    cases = [
        ('heading', f'## Q-999 {LONG_QUESTION_TITLE}\n\nStatus: open\n\n{LONG_QUESTION_BODY}\n',
         LONG_QUESTION_BODY.strip()),
        ('checkbox', f'- [ ] {LONG_QUESTION_TITLE}\n    {LONG_QUESTION_BODY}\n',
         LONG_QUESTION_BODY.strip()),
        ('table', '| ID | Question | Status |\n|---|---|---|\n'
         f'| Q-999 | {LONG_QUESTION_TITLE} | open |\n', ''),
    ]
    for name, source, expected_text in cases:
        item = parse_markdown(source, f'{name}.md', 'questions')[0]
        assert item['title'] == LONG_QUESTION_TITLE, name
        assert item['text'] == expected_text, name


def test_registers_view_keeps_long_markdown_question_title_and_body(tmp_path):
    product, companion = _connect(tmp_path)
    _write(product, 'docs/OPEN_QUESTIONS.md',
           f'## Q-999 {LONG_QUESTION_TITLE}\n\nStatus: open\n\n{LONG_QUESTION_BODY}\n')
    _write(product, 'docs/workbench/questions.json', json.dumps({'questions': [{
        'id': 'Q-998', 'title': LONG_QUESTION_TITLE, 'status': 'open', 'context': LONG_QUESTION_BODY,
    }]}))

    questions = registers_view(companion)['questions']['items']
    for item_id in ('docs/OPEN_QUESTIONS.md#Q-999', 'docs/workbench/questions.json#Q-998'):
        item = next(i for i in questions if i['id'] == item_id)
        assert item['title'] == LONG_QUESTION_TITLE
        assert item['text'] == LONG_QUESTION_BODY.strip()


def test_questions_keep_long_titles_and_bodies_in_json():
    source = json.dumps({'questions': [{'id': 'Q-999', 'title': LONG_QUESTION_TITLE,
                                        'status': 'open', 'context': LONG_QUESTION_BODY}]})
    item = parse_json(source, 'questions.json', 'questions')[0]
    assert item['title'] == LONG_QUESTION_TITLE
    assert item['text'] == LONG_QUESTION_BODY.strip()


def test_non_question_register_fields_keep_their_existing_limits():
    for kind in ('decisions', 'ideas'):
        source = json.dumps({'items': [{'id': 'item-1', 'title': LONG_QUESTION_TITLE,
                                       'status': 'open', 'context': LONG_QUESTION_BODY}]})
        item = parse_json(source, 'register.json', kind)[0]
        assert len(item['title']) == 200
        assert len(item['text']) == 400


def test_markdown_questions_drop_only_empty_html_anchors_from_body():
    long_body = 'Long question context that must remain complete. ' * 100
    source = f"""## Q-015 V8 section properties
Status: open
Answer: Keep the recorded response.
The visible question text stays. <a id="meaningful">visible label</a>
Literal code: `<a name='literal'></a>`
{long_body}
  <A ID = "q-016"></A> <a name='legacy-v9'></a>
<a id='another-empty-anchor'></a>
## Q-016 Chamfer behavior
Status: superseded
"""
    items = parse_markdown(source, 'questions.md', 'questions')
    by_id = {item['id']: item for item in items}

    assert set(by_id) == {'questions.md#Q-015', 'questions.md#Q-016'}
    assert by_id['questions.md#Q-015']['status'] == 'open'
    assert by_id['questions.md#Q-015']['answer']['text'] == 'Keep the recorded response.'
    assert by_id['questions.md#Q-016']['status'] == 'superseded'
    text = by_id['questions.md#Q-015']['text']
    assert len(text) > 400 and long_body.strip() in text
    assert 'q-016' not in text and 'legacy-v9' not in text and 'another-empty-anchor' not in text
    assert '<a id="meaningful">visible label</a>' in text
    assert "<a name='literal'></a>" in text


def test_checkbox_question_drops_only_empty_html_anchor_continuations():
    source = """- [ ] Q-100 Section property follow-up
    Start of the answer.
    <a id="q-101"></a> <A NAME = 'legacy-v101'></A>
    Keep <a id="inline">this label</a> in the text.
    Literal code: `<a id="literal"></a>`
    End of the answer.
"""
    item = parse_markdown(source, 'checkbox.md', 'questions')[0]

    assert item['id'] == 'checkbox.md#Q-100'
    assert item['status'] == 'open'
    assert 'q-101' not in item['text'] and 'legacy-v101' not in item['text']
    assert '<a id="inline">this label</a>' in item['text']
    assert '<a id="literal"></a>' in item['text']


def test_question_view_separates_history_notes_and_later_without_changing_answers(tmp_path):
    import pytest
    from buildbible.onboarding.runs import resolve_item
    from buildbible.onboarding.timeline import timeline_view

    product, companion = _connect(tmp_path)
    source = "docs/workbench/questions.json"
    old = "docs/OPEN_QUESTIONS.md"
    answer_question(companion, old + "#Q-1", "Keep this answer")
    rows = STORE["questions"] + [
        {"id": "bug", "kind": "issue", "status": "open", "title": "Fix a crash"},
        {"id": "note", "kind": "comment", "status": "open", "title": "A note"},
        {"id": "new", "kind": "question", "status": "open", "title": "New question"},
        {"id": "prior", "status": "open", "title": "Old wording"},
    ]
    _write(product, source, json.dumps(rows))
    before = _content(product)
    settings = {"history_sources": [old], "history": {source + "#prior": "Old wording"},
                "later": {source + "#q-a1": "Pick a palette", source + "#new": "Previous title"}}
    _write(companion, "onboarding/question_view.json", json.dumps(settings))

    def view():
        return {q["id"].split("#")[-1]: q for q in registers_view(companion)["questions"]["items"]}

    items = view()
    assert items["Q-1"]["answer"]["text"] == "Keep this answer"
    assert items["Q-1"]["bucket"] == items["prior"]["bucket"] == "history"
    assert items["q-a1"]["status"] == "open" and items["q-a1"]["bucket"] == "later"
    assert items["q-b2"]["bucket"] == "closed"
    assert items["bug"]["bucket"] == "issue" and items["note"]["bucket"] == "comment"
    assert [key for key, q in items.items() if q["bucket"] == "open"] == ["new"]
    events = timeline_view(companion, "product")["events"]
    pending = [row["question"]["id"] for row in events
               if row["kind"] == "project_question" and row["question"]["answer_url"]]
    assert pending == [source + "#new"]
    for key in ["prior", "Q-1", "note", "bug", "q-b2"]:
        with pytest.raises(ValueError):
            resolve_item(companion, "question", items[key]["id"])
    assert resolve_item(companion, "question", items["new"]["id"])["id"] == source + "#new"
    for key in ["prior", "Q-1", "note", "q-b2"]:
        with pytest.raises(ValueError):
            answer_question(companion, items[key]["id"], "No changes")
    for key in ["q-a1", "bug", "new"]:
        answer_question(companion, items[key]["id"], "My answer")
        assert view()[key]["bucket"] == "answered"
    assert view()["Q-1"]["answer"]["text"] == "Keep this answer"
    assert _content(product) == before


def test_question_view_broken_settings_do_not_hide_open_questions(tmp_path):
    _, companion = _connect(tmp_path)
    for invalid in [[], {"history_sources": "docs/OPEN_QUESTIONS.md", "later": [None]}, None]:
        _write(companion, "onboarding/question_view.json", json.dumps(invalid))
        active = [q for q in registers_view(companion)["questions"]["items"] if q["bucket"] == "open"]
        assert {q["title"] for q in active} == {"Which format do we ship?", "Pick a palette"}
