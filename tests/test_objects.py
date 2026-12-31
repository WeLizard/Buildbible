"""Tests for Package 4: Objects, Immutable Revisions, Annotations, and Review Packages."""
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from conftest import owner_client

from buildbible.server.app import create_app
from buildbible.core.models import ActorRole


@pytest.fixture
def object_api_client(tmp_path):
    db_path = tmp_path / "obj_test.sqlite"
    app = create_app(db_path)
    client = owner_client(app)
    return client, tmp_path


def test_objects_lifecycle_revisions_and_diff(object_api_client):
    client, tmp_path = object_api_client
    proj_dir = tmp_path / "test_objects_proj"

    # 1. Create project
    client.post("/api/projects", json={
        "id": "obj-proj",
        "name": "Object Review Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })

    # Create dummy 3d asset
    model_dir = proj_dir / "assets" / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    hero_glb = model_dir / "hero.glb"
    hero_glb.write_bytes(b"GLTF_V1_INITIAL_BYTES_123456")

    # 2. Test auto-discovery via GET /api/projects/:id/objects
    resp_list = client.get("/api/projects/obj-proj/objects")
    assert resp_list.status_code == 200
    objs = resp_list.json()
    assert len(objs) >= 1
    hero_obj = next((o for o in objs if "hero" in o["object_id"]), None)
    assert hero_obj is not None
    assert hero_obj["kind"] == "asset_3d"
    assert len(hero_obj["revisions"]) == 1
    assert hero_obj["revisions"][0]["version_number"] == 1
    rev1_sha = hero_obj["revisions"][0]["checksum_sha256"]
    assert len(rev1_sha) == 64

    # 3. Create a second revision with modified content
    hero_glb.write_bytes(b"GLTF_V2_MODIFIED_BYTES_LONGER_DATA_987654321")
    resp_rev2 = client.post(f"/api/projects/obj-proj/objects/{hero_obj['object_id']}/revisions", json={
        "source_path": "assets/models/hero.glb",
        "metadata": {"notes": "Fixed shoulder deformation weight"}
    })
    assert resp_rev2.status_code == 201
    rev2_data = resp_rev2.json()
    assert rev2_data["version_number"] == 2
    assert rev2_data["checksum_sha256"] != rev1_sha
    assert rev2_data["metadata"]["notes"] == "Fixed shoulder deformation weight"

    # 4. Test diff between Revision 1 and Revision 2
    resp_diff = client.get(
        f"/api/projects/obj-proj/objects/{hero_obj['object_id']}/diff?rev_a=rev_1&rev_b=rev_2"
    )
    assert resp_diff.status_code == 200
    diff_data = resp_diff.json()
    assert diff_data["checksum_changed"] is True
    assert diff_data["size_diff_bytes"] > 0
    assert diff_data["version_diff"] == 1


def test_annotations_and_review_verdicts(object_api_client):
    client, tmp_path = object_api_client
    proj_dir = tmp_path / "test_review_proj"

    client.post("/api/projects", json={
        "id": "rev-proj",
        "name": "Review Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })

    # Register explicit object
    resp_create_obj = client.post("/api/projects/rev-proj/objects", json={
        "object_id": "obj_main_character",
        "name": "Главный Персонаж",
        "kind": "asset_3d",
        "description": "Основная модель игрока"
    })
    assert resp_create_obj.status_code == 201

    # 1. Add 2D / 3D Annotation
    resp_ann = client.post("/api/projects/rev-proj/objects/obj_main_character/annotations", json={
        "content": "Замечен артефакт скиннинга при вращении плечевой кости clavicle_L",
        "target_type": "coords_2d",
        "coordinates": {"x": 0.42, "y": 0.78, "frame": 24},
        "author": "art_lead"
    })
    assert resp_ann.status_code == 201
    ann_data = resp_ann.json()
    assert "clavicle_L" in ann_data["content"]
    assert ann_data["coordinates"]["frame"] == 24

    # 2. List annotations
    resp_ann_list = client.get("/api/projects/rev-proj/objects/obj_main_character/annotations")
    assert resp_ann_list.status_code == 200
    assert len(resp_ann_list.json()) == 1

    # 3. Create Review Package
    resp_pkg = client.post("/api/projects/rev-proj/objects/obj_main_character/reviews", json={
        "revision_id": "rev_1",
        "title": "Пакет приёмки: Тест рига и анимации плеча",
        "summary": "Автоматическая проверка полигонажа и костного подмножества",
        "checks": [{"check_id": "chk_tris", "passed": True, "value": 34500}]
    })
    assert resp_pkg.status_code == 201
    pkg = resp_pkg.json()
    pkg_id = pkg["package_id"]
    assert pkg["status"] == "pending"

    # 4. Test Agent Attempt to claim Owner Acceptance (Protocol enforcement)
    resp_agent_verdict = client.post(f"/api/projects/rev-proj/reviews/{pkg_id}/verdict", json={
        "decision": "approved",
        "comment": "Агент проверил: всё отлично",
        "actor_id": "ai_agent_01",
        "role": "agent"
    })
    assert resp_agent_verdict.status_code == 200
    agent_pkg = resp_agent_verdict.json()
    # Enforced: agent cannot finalize approval without owner (BB-02, BB-12: provisional, not approved)
    assert agent_pkg["status"] in ("provisional", "changes_requested")
    assert agent_pkg["verdicts"][-1]["decision"] != "approved"
    assert "AGENT_VERDICT_PROVISIONAL" in agent_pkg["verdicts"][-1]["comment"]

    # 5. Owner submits final approved verdict
    resp_owner_verdict = client.post(f"/api/projects/rev-proj/reviews/{pkg_id}/verdict", json={
        "decision": "approved",
        "comment": "Владелец проекта утвердил деформации плеча",
        "actor_id": "project_owner",
        "role": "owner"
    })
    assert resp_owner_verdict.status_code == 200
    owner_pkg = resp_owner_verdict.json()
    assert owner_pkg["status"] == "approved"
    assert len(owner_pkg["verdicts"]) == 2
