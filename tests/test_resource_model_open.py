from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from test_cards import own  # noqa: F401
from test_conveyor import game  # noqa: F401

from buildbible.extensions.workbench import mesh_check, models


THING = "t-abcdef01"
REL = f"companion:packages/{THING}/v2/prop.glb"


def _glb() -> bytes:
    document = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
                "nodes": [{"mesh": 0}], "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
                "accessors": [{"count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 2, 3]}]}
    body = json.dumps(document, separators=(",", ":")).encode("utf-8")
    body += b" " * (-len(body) % 4)
    return b"glTF" + struct.pack("<II", 2, 20 + len(body)) + struct.pack("<II", len(body), 0x4E4F534A) + body


@pytest.fixture
def accepted_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    companion = tmp_path / "companion"
    file = companion / "packages" / THING / "v2" / "prop.glb"
    file.parent.mkdir(parents=True)
    file.write_bytes(_glb())
    sha = hashlib.sha256(file.read_bytes()).hexdigest()
    monkeypatch.setattr(models.conveyor, "state", lambda *_a, **_kw: {
        "things": [{"id": THING, "name": "Тестовый предмет", "temp": False, "source_gone": False,
                    "kind": "prop", "kind_title": "Предмет", "steps": [{"id": "mesh", "title": "Модель"}],
                    "package": {"version": 2}}]
    })
    monkeypatch.setattr(models.packages, "manifest", lambda *_a, **_kw: {
        "files": [{"file": "prop.glb", "role": "mesh", "sha256": sha},
                  {"file": "basecolor.png", "role": "maps.basecolor", "sha256": "1" * 64},
                  {"file": "normal.png", "role": "maps.normal", "sha256": "2" * 64}]
    })
    monkeypatch.setattr(models, "project_folders", lambda *_a, **_kw: (tmp_path / "product", companion))
    monkeypatch.setattr(mesh_check, "project_folders", lambda *_a, **_kw: (tmp_path / "product", companion))
    monkeypatch.setattr(models.resources, "template_for", lambda *_a, **_kw: {
        "inputs": {"models": ["mesh"], "mesh-check": ["mesh"]}
    })
    return companion, sha, file


def test_model_tools_resolve_exact_current_accepted_glb(accepted_model):
    companion, sha, file = accepted_model
    payload = {"project": "p-demo", "card": THING, "path": REL, "sha256": sha}

    opened = models.action("open_package", payload, companion.parent)
    checked = mesh_check.action("open_package", payload, companion.parent)

    assert opened["path"] == f"packages/{THING}/v2/prop.glb"
    assert checked["path"] == opened["path"]
    assert opened["size"] == file.stat().st_size
    assert opened["sha256"] == sha
    assert opened["geometry"]["triangles"] == 1
    assert opened["geometry"]["vertices"] == 3
    assert opened["geometry"]["bounds"]["size"] == [1, 2, 3]
    assert checked["checks"]["budget"]["state"] == "unavailable"
    assert checked["checks"]["package_maps"]["roles"] == ["maps.basecolor", "maps.normal"]
    assert checked["checks"]["package_maps"]["covered"] == ["basecolor", "normal"]


def test_mesh_check_uses_existing_triangle_budget_for_exact_package_geometry(accepted_model):
    companion, sha, _ = accepted_model
    product = companion.parent / "product"
    product.mkdir()
    (product / "poly-budget.json").write_text(json.dumps({
        "unit": "треугольники", "tiers": {"prop": {"label": "предмет", "min": 1, "max": 10}}
    }), encoding="utf-8")
    payload = {"card": THING, "path": REL, "sha256": sha}

    checked = mesh_check.action("open_package", payload, companion.parent)

    assert checked["checks"]["budget"]["state"] == "ok"
    assert checked["checks"]["budget"]["value"] == 1
    assert checked["checks"]["budget"]["unit"] == "треугольники"


@pytest.mark.parametrize("card,path,sha", [
    ("t-abcdef02", REL, "0" * 64),
    (THING, f"companion:packages/{THING}/v1/prop.glb", "0" * 64),
    (THING, REL, "0" * 64),
    (THING, f"companion:packages/{THING}/v2/../v2/prop.glb", "0" * 64),
    (THING, f"companion:packages/{THING}/v2/prop.blend", "0" * 64),
])
def test_model_tools_reject_wrong_or_stale_package_target(accepted_model, card, path, sha):
    companion, _, _ = accepted_model

    with pytest.raises(ValueError):
        models.resolve_package_model(companion, card, path, sha, models.TOOL)


def test_model_tools_reject_changed_bytes(accepted_model):
    companion, sha, file = accepted_model
    file.write_bytes(b"changed after acceptance")

    with pytest.raises(ValueError, match="изменилось"):
        models.resolve_package_model(companion, THING, REL, sha, models.TOOL)


def test_model_tools_reject_missing_thing(accepted_model, monkeypatch):
    companion, sha, _ = accepted_model
    monkeypatch.setattr(models.conveyor, "state", lambda *_a, **_kw: {"things": []})

    with pytest.raises(ValueError, match="принятой"):
        models.resolve_package_model(companion, THING, REL, sha, models.TOOL)


def test_model_tools_reject_temporary_thing(accepted_model, monkeypatch):
    companion, sha, _ = accepted_model
    monkeypatch.setattr(models.conveyor, "state", lambda *_a, **_kw: {
        "things": [{"id": THING, "name": "Черновик", "temp": True, "package": {"version": 2}}]
    })

    with pytest.raises(ValueError, match="временная"):
        models.resolve_package_model(companion, THING, REL, sha, models.TOOL)


@pytest.mark.parametrize("manifest", [
    {"temporary": True, "files": [{"file": "prop.glb", "role": "mesh", "sha256": "0" * 64}]},
    {"files": [{"file": "prop.glb", "role": "mesh", "temporary": True, "sha256": "0" * 64}]},
])
def test_model_tools_reject_temporary_package_files(accepted_model, monkeypatch, manifest):
    companion, sha, _ = accepted_model
    manifest["files"][0]["sha256"] = sha
    monkeypatch.setattr(models.packages, "manifest", lambda *_a, **_kw: manifest)

    with pytest.raises(ValueError, match="Временные файлы"):
        models.resolve_package_model(companion, THING, REL, sha, models.TOOL)


def test_model_tools_reject_a_role_not_allowed_by_this_card_template(accepted_model, monkeypatch):
    companion, sha, _ = accepted_model
    monkeypatch.setattr(models.resources, "template_for", lambda *_a, **_kw: {
        "inputs": {models.TOOL: ["rig"], mesh_check.TOOL: ["clip"]}
    })

    with pytest.raises(ValueError, match="Роль этого файла"):
        models.resolve_package_model(companion, THING, REL, sha, models.TOOL)
    with pytest.raises(ValueError, match="Роль этого файла"):
        mesh_check.action("open_package", {"card": THING, "path": REL, "sha256": sha}, companion.parent)


@pytest.mark.parametrize("tool", [models, mesh_check])
def test_model_tools_resolve_card_bound_product_glb_without_accepting_package(own, monkeypatch, tool):
    from buildbible.onboarding import cards, dossier_resources
    from test_dossier_resources import _instance

    companion, _, product = own
    _instance(product)
    product_file = product / "art/cup/models/cup.glb"
    product_file.write_bytes(_glb())
    sha = hashlib.sha256(product_file.read_bytes()).hexdigest()
    monkeypatch.setattr(tool, "project_folders", lambda *_a, **_kw: (product, companion))
    key = cards.card(companion, "prop:other")["resource"]
    payload = {"card": key, "role": "mesh", "path": "product:art/cup/models/cup.glb", "sha256": sha}
    with pytest.raises(ValueError, match="ID ресурса"):
        tool.action("open_package", {**payload, "resource_id": "r-" + "0" * 32}, companion.parent)
    payload["resource_id"] = cards.card(companion, key)["resource_id"]
    opened = tool.action("open_package", payload, companion.parent)
    assert opened["path"] == "art/cup/models/cup.glb"
    assert opened["root"] == "product" and opened["accepted"] is False
    assert opened["sha256"] == sha and opened["geometry"]["triangles"] == 1
    assert not dossier_resources.detail(companion, key)["current"]
    if tool is models:
        assert opened["card"]["key"] == key and opened["card"]["path"] == opened["path"]
    else:
        assert opened["kind"] == "prop" and opened["checks"]["package_maps"]["roles"] == []
    product_file.write_bytes(b"changed")
    with pytest.raises(ValueError):
        tool.action("open_package", payload, companion.parent)


def test_model_tools_do_not_resolve_non_glb_source_or_missing_role(accepted_model, monkeypatch):
    companion, _, _ = accepted_model
    with pytest.raises(ValueError, match="GLB"):
        models.action("open_package", {"card": THING, "role": "mesh", "path": "product:props/source.obj", "sha256": "0" * 64}, companion.parent)
    with pytest.raises(ValueError, match="точную модель"):
        models.action("open_package", {"card": THING, "path": "product:props/source.glb", "sha256": "0" * 64}, companion.parent)
