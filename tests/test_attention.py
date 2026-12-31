"""«Ждут меня»: questions and results to accept, across all projects, from the shared journal."""
from buildbible.server.app import create_app
from conftest import owner_client


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_what_waits_for_the_owner_comes_and_goes(tmp_path):
    quiet = tmp_path / "quiet"
    _write(quiet, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(quiet, "TASKS.md", "- [ ] **T1 Сцена.**\n")
    _write(quiet, ".github/workflows/ci.yml", "on: push\n")
    _write(quiet, "pytest.ini", "[pytest]\n")
    unknown = tmp_path / "unknown"
    _write(unknown, "README.md", "# без очереди\n")
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    client.post("/api/connected", json={"product": str(quiet)})
    client.post("/api/connected", json={"product": str(unknown)})

    rows = {r["id"]: r for r in client.get("/api/connected").json()}
    asked = client.get("/api/connected/unknown").json()["attention"]["items"]
    assert rows["unknown"]["attention"] == len(asked) > 0, "an unclear project asks the owner"
    assert rows["quiet"]["attention"] == 0 and rows["quiet"]["last_event_at"] is None

    first = asked[0]
    client.post("/api/connected/unknown/events", json={"kind": "answer", "target": first["target"], "text": "в TASKS.md"})
    left = client.get("/api/connected/unknown").json()["attention"]["items"]
    assert first["target"] not in {i["target"] for i in left}, "an answered question stops waiting"

    client.post("/api/connected/quiet/manual-work", json={"action": "result", "task": "T1", "text": "Сделал руками"})
    waiting = {r["id"]: r for r in client.get("/api/attention").json()}
    assert [(i["kind"], i["target"]) for i in waiting["quiet"]["items"]] == [("acceptance", "T1")]
    assert client.get("/api/connected").json() and waiting["quiet"]["last_event_at"]

    result = client.get("/api/connected/quiet").json()["work"]["T1"]["result"]["id"]
    item = waiting["quiet"]["items"][0]
    assert item["result"] == result and item["summary"] == "Сделал руками", "«Ждут меня» can decide without the project page"
    client.post("/api/connected/quiet/events", json={"kind": "accept", "target": "T1", "text": "Принято", "ref": result})
    assert "quiet" not in {r["id"] for r in client.get("/api/attention").json()}, "an accepted result stops waiting"


def test_approving_a_check_answers_the_question_which_commands_are_checks(tmp_path):
    product = tmp_path / "tested"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n")
    _write(product, "package.json", '{"scripts": {"test": "node test.js"}}\n')  # commands to check with, no CI
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    pid = client.post("/api/connected", json={"product": str(product)}).json()["project_id"]

    data = client.get(f"/api/connected/{pid}").json()
    topics = data["brief"]["owner_question_topics"]
    assert len(topics) == len(data["brief"]["owner_questions"]) and "pipeline" in topics
    target = f"owner-question-{topics.index('pipeline') + 1}"
    assert target in {i["target"] for i in data["attention"]["items"]}, "no CI: BuildBible asks which commands are checks"

    proposed = client.get(f"/api/connected/{pid}/checks").json()["proposed"]
    assert proposed and not any(c["approved"] for c in proposed)
    client.post(f"/api/connected/{pid}/checks", json={"action": "approve", "check_id": proposed[0]["id"]})
    left = client.get(f"/api/connected/{pid}").json()["attention"]["items"]
    assert target not in {i["target"] for i in left}, "an approved check is the answer: no words needed"

    client.post(f"/api/connected/{pid}/checks", json={"action": "revoke", "check_id": proposed[0]["id"]})
    back = client.get(f"/api/connected/{pid}").json()["attention"]["items"]
    assert target in {i["target"] for i in back}, "with no check left the question is open again"
