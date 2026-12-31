"""The owner timeline reuses route, task, evidence and question records."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import changes, jobs, route, snapshots, work
from buildbible.onboarding.brief import queue_items
from buildbible.onboarding.questions import ask_owner
from buildbible.server.app import create_app
from conftest import owner_client
from test_snapshots import png


def test_report_rejects_unavailable_private_and_secret_files_before_writing(tmp_path):
    product = tmp_path / "product"
    product.mkdir()
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    made = client.post("/api/connected", json={"product": str(product)}).json()
    companion = Path(made["companion"])
    (product / "credentials.json").write_text("{}", encoding="utf-8")
    original = changes.read_events(companion)
    for item in ({"path": "../report.png"}, {"path": "missing.png"}, {"path": "credentials.json"},
                 {"root": "companion", "path": ".buildbible/project.json"}, {"root": "other", "path": "x.png"}):
        with pytest.raises(ValueError):
            work.report(companion, "writer", "T1", "Отчёт", files=[item])
    with pytest.raises(ValueError):
        work.take(companion, "writer", "T1", stage="software:absent")
    assert changes.read_events(companion) == original


def test_closed_table_is_the_queue_even_with_archived_checkboxes(tmp_path):
    path = tmp_path / "TASKS.md"
    path.write_text(
        "## Текущие задачи\n\n| ID | Задача | Статус |\n| --- | --- | --- |\n"
        "| T1 | Завершённая задача | готово |\n\n## Архив\n- [ ] **T2 Архивная запись.**\n",
        encoding="utf-8",
    )
    queue = queue_items(tmp_path, path.name, include_closed=True)
    assert queue["items"] == [] and queue["done"] == 1
    assert [item["id"] for item in queue["closed"]] == ["T1"]


def test_timeline_uses_full_journal_and_owner_answers(tmp_path):
    product = tmp_path / "app"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    queue = product / "TASKS.md"
    queue.write_text("- [ ] **T1 Первая задача.**\n- [x] **T2 Уже сделано.**\n- [ ] **T3 Связана с этапом.**\n",
                     encoding="utf-8")
    (product / "OPEN_QUESTIONS.md").write_text("## Q-1 Выбрать формат\n\nStatus: open\n", encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    connected = client.post("/api/connected", json={"product": str(product)})
    assert connected.status_code == 200, connected.text
    companion = Path(connected.json()["companion"])
    base = f"/api/connected/{connected.json()['project_id']}"
    url = f"{base}/timeline"
    assert TestClient(app).get(url).status_code == 401
    assert client.get(url).json()["route_status"] == "unset"

    route.set_route(companion, "owner", "Рабочий проект", ["software"])
    task = "T1"
    stage = route.stage_target("software:goal")
    work.take(companion, "reviewer", task)
    work.take(companion, "reviewer", stage)
    work.take(companion, "reviewer", "T3", stage="software:goal")
    question_id = ask_owner(companion, "reviewer", "Уже можно выпускать?", about=task)["id"]
    stage_question = ask_owner(companion, "reviewer", "Цель согласована?", about=stage)["id"]
    record = work.record_manual_work(companion, task, "evidence", "Проверено вручную")
    report = work.report(companion, "reviewer", task, "Готовый результат", link="https://example.invalid/demo")
    changes.record_owner_event(companion, "accept", task, "Принимаю", ref=report["id"])
    extra_task = changes.record_owner_event(companion, "create", None, "Дополнительная задача")["target"]
    changes.record_owner_event(companion, "cancel", extra_task, "Отмена")
    for n in range(203):
        changes.record_owner_event(companion, "note", None, f"Примечание {n}")

    response = client.get(url)
    assert response.status_code == 200, response.text
    view = response.json()
    tasks = {row["id"]: row for row in view["tasks"]}
    stages = {row["id"]: row for row in view["stages"]}
    assert tasks[task]["status"] == "accepted" and tasks[task]["stage_id"] is None
    assert tasks["T2"]["status"] == "done" and tasks["T2"]["title"] == "Уже сделано"
    assert tasks["T3"]["stage_id"] == "software:goal"
    assert tasks[extra_task]["status"] == "cancelled" and tasks[extra_task]["title"] == "Дополнительная задача"
    assert not any(task_id.startswith("stage.") for task_id in tasks)
    assert stages["software:goal"]["status"] == "in_work"
    assert stages["software:goal"]["events"][-1]["question"]["id"] == stage_question
    history = {event["id"]: event for event in tasks[task]["events"]}
    assert record["id"] in history
    assert history[report["id"]]["attachments"] == [
        {"kind": "link", "label": "Открыть ссылку", "url": "https://example.invalid/demo"}
    ]
    questions = [history[question_id]["question"],
                 next(event["question"] for event in view["events"] if event["kind"] == "project_question")]
    for question in questions:
        assert question["answer"] is None
        answered = client.post(question["answer_url"], json={**question["answer_body"], "text": "Да"})
        assert answered.status_code == 200, answered.text
    updated = client.get(url).json()
    updated_task = next(task for task in updated["tasks"] if task["id"] == "T1")
    updated_questions = [event["question"] for event in updated_task["events"] + updated["events"]
                         if "question" in event]
    assert [question["answer"] for question in updated_questions] == ["Да", "Да"]
    assert all(question["answer_url"] is None for question in updated_questions)
    assert not [event for event in updated_task["events"] + updated["events"]
                if event["kind"] in ("agent_question_answer", "question_answer")]

    route.set_route(companion, "owner", "Новая цель", ["software"])
    replanned = next(row for row in client.get(url).json()["tasks"] if row["id"] == "T3")
    # A rebuilt route keeps the IDs of its stages, so what was said about a task still stands.
    assert replanned["stage_id"] == "software:goal"
    assert [event["kind"] for event in replanned["events"]] == ["take"]


def test_explicit_route_assignments_include_existing_task_history(tmp_path):
    product = tmp_path / "app"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    queue_file = product / "TASKS.md"
    queue_text = "- [ ] **T1 Первая задача.**\n- [x] **T2 Закрытая задача.**\n- [ ] **T3 Другая задача.**\n"
    queue_file.write_text(queue_text, encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    connected = client.post("/api/connected", json={"product": str(product)}).json()
    companion = Path(connected["companion"])
    url = f"/api/connected/{connected['project_id']}/timeline"

    original = route.set_route(companion, "owner", "Рабочий проект", ["software"], expected_plan=None)
    report = work.report(companion, "reviewer", "T1", "Предыдущий отчёт", stage="software:goal")
    work.take(companion, "reviewer", "T3", stage="software:goal")
    journal_task = changes.record_owner_event(companion, "create", None, "Добавлена владельцем")["target"]
    assignments = {"T1": "software:tests", "T2": "software:tests", journal_task: "software:goal"}
    before = changes.read_events(companion)
    for bad in ({"T1": "software:unknown"}, {"unknown-task": "software:goal"},
                {"stage.software.goal": "software:tests"}):
        with pytest.raises(ValueError):
            route.set_route(companion, "owner", "Рабочий проект", ["software"], task_stages=bad)
    with pytest.raises(ValueError, match="Маршрут уже изменился"):
        route.set_route(companion, "owner", "Рабочий проект", ["software"], expected_plan=None)
    assert changes.read_events(companion) == before

    chosen = route.set_route(companion, "owner", "Рабочий проект", ["software"], task_stages=assignments,
                             expected_plan=original["plan"])
    assert chosen["plan"] == original["plan"]
    assert chosen["task_stages"] == assignments
    assert changes.read_events(companion) == [*before, chosen["route_event"]]
    assert queue_file.read_text(encoding="utf-8") == queue_text
    response = client.get(url)
    assert response.status_code == 200, response.text
    tasks = {row["id"]: row for row in response.json()["tasks"]}
    assert tasks["T1"]["stage_id"] == "software:tests"
    assert tasks["T1"]["work"]["result"]["id"] == report["id"]
    assert [event["id"] for event in tasks["T1"]["events"] if event["kind"] == "result"] == [report["id"]]
    assert tasks["T2"]["status"] == "done" and tasks["T2"]["stage_id"] == "software:tests"
    assert tasks["T3"]["stage_id"] == "software:goal"
    assert tasks[journal_task]["stage_id"] == "software:goal"

    same_plan = route.set_route(companion, "owner", "Рабочий проект", ["software"])
    assert same_plan["task_stages"] == assignments
    rebuilt = route.set_route(companion, "owner", "Новая цель", ["software"])
    assert rebuilt["plan"] != original["plan"] and rebuilt["task_stages"] == assignments
    tasks = {row["id"]: row for row in client.get(url).json()["tasks"]}
    assert {task: tasks[task]["stage_id"] for task in assignments} == assignments
    # A stage taken out of the route holds no tasks; put back, it has them again.
    cut = route.set_route(companion, "owner", "Без тестов", ["software"], cut=["software:tests"])
    assert "software:tests" not in {stage["id"] for stage in cut["stages"]}
    assert cut["task_stages"] == {journal_task: "software:goal"}
    assert route.set_route(companion, "owner", "Новая цель", ["software"])["task_stages"] == assignments
    tasks = {row["id"]: row for row in client.get(url).json()["tasks"]}
    assert tasks["T1"]["work"]["result"]["id"] == report["id"]


def test_timeline_attachment_previews_reuse_authenticated_file_routes(tmp_path):
    product = tmp_path / "app"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (product / "TASKS.md").write_text("- [ ] **T1 Preview**\n", encoding="utf-8")
    image = png()
    (product / "test #1.png").write_bytes(image)
    (product / ".env").write_text("SECRET_TOKEN=ignore", encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    connected = client.post("/api/connected", json={"product": str(product)}).json()
    companion = Path(connected["companion"])
    base = f"/api/connected/{connected['project_id']}"

    result = work.report(companion, "reviewer", "T1", "Картинка к результату", files=[
        {"path": "test #1.png", "note": "Первый вариант"},
    ])
    legacy = changes.record_agent_event(companion, "reviewer", "result", "T1", "Старые вложения", files=[
        {"path": "deleted.png", "note": "Moved"},
        {"path": "../outside.png", "note": "Outside"},
        {"path": ".env", "note": "Secret"},
        "not an object",
    ])
    snap = snapshots.add_snapshot(companion, note="Снимок", original=image, target="T1")
    jobs.add_asset_bytes(companion, "agent:reviewer", "sample", "source.png", image, task="T1")
    job = "j-" + "a" * 24
    output = companion / "jobs" / job / "out"
    output.mkdir(parents=True)
    (output / "output.png").write_bytes(image)
    preview = changes._record(companion, "agent:reviewer", "job_preview", "T1", "Вариант", ref=job,
                              outputs={"image": {"file": "out/output.png"}})

    response = client.get(f"{base}/timeline")
    assert response.status_code == 200, response.text
    items = response.json()["tasks"][0]["events"]
    by_id = {e["id"]: e["attachments"] for e in items}
    assert "../outside.png" not in response.text and ".env" not in response.text
    assert len(by_id[result["id"]]) == 1
    assert by_id[result["id"]][0]["label"] == "Первый вариант"
    assert by_id[legacy["id"]] == []
    assert by_id[snap["event"]][0]["path"].endswith("/preview.png")
    assert by_id[preview["id"]][0]["path"].endswith("/out/output.png")
    attachments = [file for files in by_id.values() for file in files]
    assert len(attachments) == 4
    for file in attachments:
        assert file["kind"] == "image"
        assert TestClient(app).get(file["url"]).status_code == 401
        reply = client.get(file["url"])
        assert reply.status_code == 200 and reply.headers["content-type"] == "image/png"
        assert reply.content == image


def test_timeline_signs_each_author_once_with_the_program_logo(tmp_path):
    product = tmp_path / "app"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Задача.**\n", encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    connected = client.post("/api/connected", json={"product": str(product)})
    assert connected.status_code == 200, connected.text
    companion = Path(connected.json()["companion"])
    work.take(companion, "codex-panel", "T1")
    work.take(companion, "reviewer", "T2")
    changes.record_owner_event(companion, "note", None, "Примечание")

    actors = client.get(f"/api/connected/{connected.json()['project_id']}/timeline").json()["actors"]
    assert actors["owner"] == {"kind": "owner", "name": "Вы"}
    assert actors["agent:codex-panel"]["program"] == "Codex" and actors["agent:codex-panel"]["mark"]["paths"]
    assert actors["agent:reviewer"]["mark"] is None


def test_a_status_change_in_the_task_file_is_shown_as_was_and_now(tmp_path):
    from buildbible.onboarding.timeline import _status_change
    title = "ЭСИ → ПКИ: реальные выходы"
    old = {"kind": "status_changed", "text": f"Ждёт LIVE → Открыто — проверено: {title}"}
    assert _status_change(old, title) == ("Ждёт LIVE", "Открыто — проверено")
    assert _status_change(old, title[:10] + "…") == ("Ждёт LIVE", "Открыто — проверено")
    assert _status_change({**old, "status_from": "open", "status_to": "done"}, title) == ("open", "done")
    assert _status_change({"kind": "status_changed", "text": "без стрелки"}, None) is None

    product = tmp_path / "app"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    queue = product / "TASKS.md"
    queue.write_text("| ID | Задача | Статус |\n|---|---|---|\n| T1 | Первая | Открыто |\n", encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    connected = client.post("/api/connected", json={"product": str(product)}).json()
    companion = Path(connected["companion"])
    changes.detect_queue_changes(companion)
    queue.write_text("| ID | Задача | Статус |\n|---|---|---|\n| T1 | Первая | Ждёт review |\n", encoding="utf-8")
    changes.detect_queue_changes(companion)
    view = client.get(f"/api/connected/{connected['project_id']}/timeline").json()
    moved = [e for t in view["tasks"] for e in t["events"] if e["kind"] == "status_changed"]
    assert [(e["status_from"], e["status_to"]) for e in moved] == [("Открыто", "Ждёт review")]
