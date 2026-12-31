"""The owner renames a connected project: the name changes everywhere, the id, folders and journal stay."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from buildbible.server.app import create_app
from conftest import owner_client


def test_the_owner_renames_a_project_and_nothing_else_moves(tmp_path):
    product = tmp_path / "home-service"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    made = client.post("/api/connected", json={"product": str(product)}).json()
    pid, companion = made["project_id"], made["companion"]
    before = (product / "TASKS.md").read_bytes()

    url = f"/api/connected/{pid}/name"
    assert TestClient(app).put(url, json={"name": "Чужое"}).status_code in (401, 403), "only the owner renames"
    for bad in ({"name": "   "}, {"name": "x" * 121}, {"name": "ok", "id": "other"}):
        assert client.put(url, json=bad).status_code == 422, bad

    done = client.put(url, json={"name": "  Домашний   сервис  "}).json()
    assert done == {"id": pid, "name": "Домашний сервис"}, "spaces are tidied, the id stays"
    assert {r["id"]: r["name"] for r in client.get("/api/connected").json()}[pid] == "Домашний сервис"
    assert client.get(f"/api/connected/{pid}").json()["brief"]["project"]["name"] == "Домашний сервис"
    stored = json.loads((Path(companion) / ".buildbible" / "project.json").read_text(encoding="utf-8"))
    assert stored["id"] == pid and stored["name"] == "Домашний сервис"
    assert (product / "TASKS.md").read_bytes() == before and not (product / ".buildbible").exists(), "the product is untouched"
