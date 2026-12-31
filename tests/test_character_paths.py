"""S.1: character routes may only open a relative model in the project.

The outside file is deliberately not a GLB. Spies fail on an attempted external
open, so an unrelated parser failure cannot be mistaken for a passing guard.
"""
import builtins
import io
import os
from pathlib import Path

import pytest

from conftest import owner_client
from buildbible.server.app import create_app
from buildbible.services.character_service import CharacterRigService
from buildbible.services.mesh_inspector import create_test_glb_bytes
from buildbible.core.exceptions import InvalidPathOrIdentifierError

ROUTES = ["diagnose", "subset", "rig-profile"]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "product"
    app = create_app(tmp_path / "state.db")
    client = owner_client(app)
    created = client.post("/api/projects", json={
        "id": "path-test", "name": "Path boundary test", "root_path": str(root), "kits": [],
    })
    assert created.status_code == 201, created.text
    model = root / "assets" / "models" / "inside.glb"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(create_test_glb_bytes(num_triangles=2, bone_names=["Hips", "Spine"]))
    outside = tmp_path / "outside.glb"
    outside.write_bytes(b"OUTSIDE-MODEL-MUST-NEVER-BE-OPENED")
    yield client, root, model, outside
    client.close()


def request_model(client, route, path):
    base = "/api/projects/path-test/characters/"
    if route == "subset":
        return client.post(base + route, json={"model_path": path, "selected_bones": ["Hips"]})
    return client.get(base + route, params={"model_path": path})


def forbid_open(monkeypatch, outside):
    """Watch both open() and Path.open(); setup has already written the sentinel."""
    attempted = []
    target = outside.resolve()
    original_builtin, original_io = builtins.open, io.open

    def wrap(original):
        def guarded(file, *args, **kwargs):
            if isinstance(file, (str, bytes, os.PathLike)):
                candidate = Path(os.fsdecode(file)).resolve()
                if candidate == target:
                    attempted.append(str(candidate))
                    raise AssertionError("Outside model was opened before validating the path")
            return original(file, *args, **kwargs)
        return guarded

    monkeypatch.setattr(builtins, "open", wrap(original_builtin))
    monkeypatch.setattr(io, "open", wrap(original_io))
    return attempted


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("form", ["parent", "backslash-parent", "absolute", "absolute-inside", "posix-rooted",
                                   "windows-drive", "windows-drive-relative", "windows-unc", "empty", "nul"])
def test_external_or_absolute_paths_are_400_before_model_read(project, monkeypatch, route, form):
    client, root, model, outside = project
    paths = {
        "parent": "../outside.glb",
        "backslash-parent": "..\\outside.glb",
        "absolute": str(outside.resolve()),
        "absolute-inside": str(model.resolve()),
        "posix-rooted": "/outside.glb",
        "windows-drive": "C:\\outside.glb",
        "windows-drive-relative": "C:outside.glb",
        "windows-unc": "\\\\server\\share\\outside.glb",
        "empty": "   ",
        "nul": "assets/\0inside.glb",
    }
    attempts = forbid_open(monkeypatch, outside)
    response = request_model(client, route, paths[form])
    assert response.status_code == 400, response.text
    assert attempts == []


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("path", ["assets/models/inside.glb", "assets\\models\\inside.glb"])
def test_valid_relative_model_still_works(project, route, path):
    client, root, model, outside = project
    before = model.read_bytes()
    response = request_model(client, route, path)
    assert response.status_code == 200, response.text
    if route == "subset":
        assert "Hips" in response.json()["closed_bones"]
    elif route == "diagnose":
        assert response.json()["model_path"] == "assets/models/inside.glb"
        assert response.json()["has_armature"] is True
    else:
        assert response.json()["settings"]["source_file"] == "assets/models/inside.glb"
    assert model.read_bytes() == before


if os.name != "nt":
    @pytest.mark.parametrize("route", ROUTES)
    @pytest.mark.parametrize("directory_link", [False, True])
    def test_symlink_outside_project_is_rejected_without_open(project, monkeypatch, route, directory_link):
        client, root, model, outside = project
        if directory_link:
            link = root / "linked-directory"
            link.symlink_to(outside.parent, target_is_directory=True)
            relative = "linked-directory/outside.glb"
        else:
            link = root / "linked.glb"
            link.symlink_to(outside)
            relative = "linked.glb"
        attempts = forbid_open(monkeypatch, outside)
        response = request_model(client, route, relative)
        assert response.status_code == 400, response.text
        assert attempts == []


@pytest.mark.parametrize("method", ["diagnose_character_rig", "generate_rig_profile"])
def test_service_cannot_fall_back_after_boundary_rejection(tmp_path, monkeypatch, method):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.glb"
    outside.write_bytes(b"NOT-A-MODEL")
    service = CharacterRigService()
    monkeypatch.setattr(service, "_get_project_root", lambda project_id: root)
    attempts = forbid_open(monkeypatch, outside)
    with pytest.raises(InvalidPathOrIdentifierError):
        getattr(service, method)("unused", "../outside.glb")
    assert attempts == []


@pytest.mark.parametrize("route", ["diagnose", "rig-profile"])
def test_missing_relative_file_preserves_404(project, route):
    client, _, _, _ = project
    assert request_model(client, route, "assets/models/missing.glb").status_code == 404
