"""Tests for Package 5: Character Rigging, Bone Subsets, and Shoulder Deformation Diagnostics."""
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from conftest import owner_client

from buildbible.server.app import create_app
from buildbible.services.character_service import CharacterRigService, BoneNode


@pytest.fixture
def character_api_client(tmp_path):
    db_path = tmp_path / "char_test.sqlite"
    app = create_app(db_path)
    client = owner_client(app)
    return client, tmp_path


def test_bone_subset_ancestor_closure():
    """Per §170 of PLAN.md: Bone subset must close all ancestors up to Hips/Root."""
    bones = [
        BoneNode(name="Hips", index=0, children=[1]),
        BoneNode(name="Spine", index=1, parent_index=0, children=[2]),
        BoneNode(name="LeftShoulder", index=2, parent_index=1, children=[3]),
        BoneNode(name="LeftArm", index=3, parent_index=2, children=[4]),
        BoneNode(name="LeftForeArm", index=4, parent_index=3, children=[]),
        BoneNode(name="RightShoulder", index=5, parent_index=1, children=[]),
    ]

    service = CharacterRigService(project_store=None)
    subset = service.calculate_bone_subset_with_ancestors(bones, ["LeftForeArm"])

    # Must contain Hips, Spine, LeftShoulder, LeftArm, and LeftForeArm
    assert "Hips" in subset
    assert "Spine" in subset
    assert "LeftShoulder" in subset
    assert "LeftArm" in subset
    assert "LeftForeArm" in subset
    assert "RightShoulder" not in subset


def test_character_rig_profile_and_diagnostics(character_api_client):
    client, tmp_path = character_api_client
    proj_dir = tmp_path / "char_motion_proj"

    # Create project
    client.post("/api/projects", json={
        "id": "char-proj",
        "name": "Character Test Project",
        "root_path": str(proj_dir),
        "kind": "game_3d",
        "kits": ["game_3d"]
    })

    # Create genuine binary GLB asset with bones (BB-29: no dummy fake strings)
    from buildbible.services.mesh_inspector import create_test_glb_bytes
    models_dir = proj_dir / "assets" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    dest_glb = models_dir / "character_test.glb"
    dest_glb.write_bytes(create_test_glb_bytes(
        num_triangles=24,
        bone_names=["Hips", "Spine", "LeftShoulder", "LeftArm", "LeftForeArm", "RightShoulder"]
    ))

    # 1. Test GET /api/projects/:id/characters/rig-profile
    resp_prof = client.get("/api/projects/char-proj/characters/rig-profile")
    assert resp_prof.status_code == 200
    prof = resp_prof.json()
    assert prof["schema_version"] == 1
    assert "modules" in prof
    assert "arm.L" in prof["modules"]
    assert "landmarks" in prof
    assert "shoulder.L" in prof["landmarks"]
    assert prof["frame"]["units"] == "meters"

    # 2. Test POST /api/projects/:id/characters/diagnose
    resp_diag = client.get("/api/projects/char-proj/characters/diagnose")
    assert resp_diag.status_code == 200
    diag = resp_diag.json()
    assert "shoulder_deformation_risk" in diag
    assert "measured_height_m" in diag
    assert diag["master_rig_preserved"] is True

    # 3. Test POST /api/projects/:id/characters/subset
    resp_sub = client.post("/api/projects/char-proj/characters/subset", json={
        "selected_bones": ["LeftArm", "LeftForeArm"]
    })
    assert resp_sub.status_code == 200
    sub_data = resp_sub.json()
    assert "closed_bones" in sub_data
    assert isinstance(sub_data["closed_bones"], list)
