"""Studio API for connected projects: the owner works with buttons, the product stays clean."""
import hashlib

from fastapi.testclient import TestClient

from buildbible.server.app import create_app
from conftest import owner_client


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _content(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_owner_connects_reads_and_answers_through_the_studio(tmp_path):
    product = tmp_path / "app"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [~] **T1 Сцена.**\n- [ ] **T2 Звук.**\n")
    before = _content(product)
    app = create_app(db_path=tmp_path / "state" / "bb.db")

    assert TestClient(app).get("/api/connected").status_code == 401, "owner only"
    client = owner_client(app)
    connected = client.post("/api/connected", json={"product": str(product)}).json()
    assert connected["product_unchanged"] and connected["companion"].endswith("app-buildbible")
    assert [r["id"] for r in client.get("/api/connected").json()] == ["app"]

    overview = client.get("/api/connected/app").json()
    assert [(i["id"], i["title"]) for i in overview["brief"]["queue"]["items"]] == [("T1", "Сцена"), ("T2", "Звук")]
    # A tool that only needs to know where the files lie does not wait for the whole summary (V-189).
    assert client.get("/api/connected/app?only=sources").json() == {"sources": overview["sources"]}
    assert client.get("/api/connected/app?only=all").status_code == 422

    event = client.post("/api/connected/app/events", json={"kind": "cancel", "target": "T2", "text": "Не нужно"}).json()
    assert event["by"] == "owner"
    assert client.post("/api/connected/app/events", json={"kind": "delete-all", "text": "x"}).status_code == 422
    assert [e["id"] for e in client.get("/api/connected/app").json()["events"]] == [event["id"]]

    assert client.post("/api/connected/app/mapping/confirm").json()["status"] == "confirmed"
    assert client.get("/api/connected/app").json()["brief"]["mapping_status"] == "confirmed"
    assert "Приведение очереди" in client.post("/api/connected/app/tidy").json()["plan"]
    setup = client.get("/api/connected/app/agent-setup?client=codex&agent=codex").json()
    assert any(c["what"].startswith("MCP") for c in setup["changes"]), "the owner sees the changes first"
    assert client.get("/api/connected/app/agent-setup?agent=../x").status_code == 422
    assert client.get("/api/connected/missing").status_code == 404
    assert _content(product) == before


def test_connect_refuses_a_companion_inside_the_product(tmp_path):
    product = tmp_path / "app"
    _write(product, "README.md", "# app\n")
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    r = client.post("/api/connected", json={"product": str(product), "companion": str(product / "bb")})
    assert r.status_code == 422 and not (product / "bb").exists()


def test_studio_shows_work_evidence_and_owner_tasks(tmp_path):
    from buildbible.onboarding.work import report, take
    product = tmp_path / "app"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n")
    app = create_app(db_path=tmp_path / "bb.db")
    client = owner_client(app)
    companion = client.post("/api/connected", json={"product": str(product)}).json()["companion"]
    created = client.post("/api/connected/app/events", json={"kind": "create", "text": "Добавить свет"}).json()
    take(companion, "claude", "T1")
    report(companion, "claude", "T1", "Готово")
    overview = client.get("/api/connected/app").json()
    assert overview["work"]["T1"]["verdict"] == "state_unknown", "no git: the code state cannot be pinned"
    assert "не засчитаны" in overview["work"]["T1"]["verdict_text"]
    assert overview["owner_tasks"] == [{"id": created["target"], "text": "Добавить свет", "at": created["at"]}]
    client.post("/api/connected/app/events", json={"kind": "cancel", "target": created["target"], "text": "не надо"})
    assert client.get("/api/connected/app").json()["owner_tasks"] == [], "a cancelled task is not listed as open"
    assert client.post("/api/connected/app/events", json={"kind": "accept", "target": "T1", "text": "ok"}).status_code == 422, \
        "an accept must name the result the owner saw"
    result_id = overview["work"]["T1"]["result"]["id"]
    assert client.post("/api/connected/app/events",
                       json={"kind": "accept", "target": "T1", "text": "ok", "ref": result_id}).status_code == 200
    assert client.get("/api/connected/app").json()["work"]["T1"]["decision"]["kind"] == "accept"


def test_rescan_refreshes_the_scan_and_keeps_journal_and_route(tmp_path):
    import json
    product = tmp_path / "app"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n")
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    companion = client.post("/api/connected", json={"product": str(product)}).json()["companion"]
    event = client.post("/api/connected/app/events", json={"kind": "cancel", "target": "T1", "text": "Нет"}).json()
    before_events = client.get("/api/connected/app").json()["events"]
    observe_file = tmp_path / "app-buildbible" / "onboarding" / "observe.json"
    assert observe_file.is_file() and companion.endswith("app-buildbible")
    assert json.loads(observe_file.read_text(encoding="utf-8"))["registers"]["queue"][0]["items"] == 1

    _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n- [ ] **T2 Звук.**\n")
    (tmp_path / "app-buildbible" / "onboarding" / "components.json").write_text("{}", encoding="utf-8")
    result = client.post("/api/connected/app/rescan")
    assert result.status_code == 200 and result.json()["project_id"] == "app"
    assert json.loads(observe_file.read_text(encoding="utf-8"))["registers"]["queue"][0]["items"] == 2
    assert not (tmp_path / "app-buildbible" / "onboarding" / "components.json").exists()
    after_ids = [e["id"] for e in client.get("/api/connected/app").json()["events"]]
    assert after_ids[:len(before_events)] == [e["id"] for e in before_events]  # nothing lost, the edit is only added
    assert event["id"] in [e["id"] for e in before_events]
    assert client.post("/api/connected/missing/rescan").status_code == 404
