"""Onboarding step 2 (`adopt`) and the scripted half of `init`.

`adopt` connects a product through a companion directory: the product is a
read-only source and nothing is written into it (docs/VISION.md, requirement 8).
"""
import hashlib
import json

import pytest

from buildbible.onboarding.adopt import AdoptError, adopt_project
from buildbible.onboarding.environment import diff_environment, fits, hardware_tier, inspect_environment
from buildbible.services.project_service import ProjectService
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _content(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def product(tmp_path):
    root = tmp_path / "product"
    _write(root, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(root, "TASKS.md", "- [ ] one\n- [x] two\n")
    _write(root, "docs/ROADMAP.md", "- [ ] later\n")
    _write(root, "docs/archive/OLD_TASKS.md", "- [ ] old\n")
    _write(root, ".docs/secret.md", "# private\n")
    return root


def test_adopt_keeps_the_product_clean(product, tmp_path):
    before = _content(product)
    db = tmp_path / "state" / "bb.db"
    result = adopt_project(product, tmp_path / "companion", db_path=db)

    assert _content(product) == before and result["product_unchanged"] is True
    companion = tmp_path / "companion"
    assert (companion / ".buildbible" / "project.json").exists()
    assert not (companion / "TASKS.md").exists(), "no second queue next to the product's own"

    project = ProjectService(ProjectStore(DatabaseManager(db))).get_project("product")
    sources = {s.source_id: s for s in project.sources}
    assert sources["product"].read_only and not sources["product"].is_private
    assert sources["private_1"].is_private and sources["private_1"].uri_or_path.endswith("/.docs")

    mapping = json.loads((companion / "onboarding" / "mapping.json").read_text(encoding="utf-8"))
    assert mapping["status"] == "proposed"
    roles = {r["path"]: r["role"] for r in mapping["queue"]["registers"]}
    assert roles == {"TASKS.md": "canonical", "docs/ROADMAP.md": "plan", "docs/archive/OLD_TASKS.md": "history"}
    assert "AGENTS.md" in mapping["queue"]["basis"]


def test_adopt_is_idempotent_and_keeps_a_confirmed_mapping(product, tmp_path):
    db, companion = tmp_path / "bb.db", tmp_path / "companion"
    adopt_project(product, companion, db_path=db)
    mapping_file = companion / "onboarding" / "mapping.json"
    confirmed = json.loads(mapping_file.read_text(encoding="utf-8")) | {"status": "confirmed"}
    mapping_file.write_text(json.dumps(confirmed), encoding="utf-8")

    result = adopt_project(product, companion, db_path=db)
    assert result["mapping_status"] == "confirmed"
    assert json.loads(mapping_file.read_text(encoding="utf-8"))["status"] == "confirmed"
    assert (companion / "onboarding" / "mapping.proposed.json").exists()
    project = ProjectService(ProjectStore(DatabaseManager(db))).get_project("product")
    assert len(project.sources) == 2


@pytest.mark.parametrize("where", ["inside", "same", "parent", "foreign"])
def test_adopt_refuses_unsafe_companions(product, tmp_path, where):
    companion = {"inside": product / "bb", "same": product, "parent": tmp_path, "foreign": tmp_path / "other"}[where]
    if where == "foreign":
        _write(companion, "notes.txt", "someone else's files\n")
    before = _content(product)
    with pytest.raises(AdoptError):
        adopt_project(product, companion, db_path=tmp_path / "bb.db")
    assert _content(product) == before


def _env(gpus, ram=16.0, disk=100.0, system="Linux", tools=("git",)):
    env = {"os": {"system": system}, "tools": {t: f"/usr/bin/{t}" for t in tools},
           "hardware": {"ram_gb": ram, "disk_free_gb": disk, "gpus": gpus}}
    env["hardware"]["tier"] = hardware_tier(env)
    return env


def test_hardware_tiers_and_fit():
    laptop = _env([])
    workstation = _env([{"vendor": "nvidia", "name": "GPU", "vram_gb": 24.0}], ram=64.0)
    assert laptop["hardware"]["tier"] == "cpu_only" and workstation["hardware"]["tier"] == "gpu_large"

    motion_model = {"min_vram_gb": 17, "gpu_vendor": ["nvidia"], "min_disk_gb": 20}
    ok, reasons = fits(motion_model, laptop)
    assert not ok and any("видеопамяти" in r for r in reasons) and any("nvidia" in r for r in reasons)
    assert fits(motion_model, workstation) == (True, [])
    assert fits({"tools": ["ollama"], "os": ["Windows"]}, workstation)[1] == ["работает на Windows, а здесь Linux",
                                                                          "не установлено: ollama"]
    assert fits({"os": ["Windows", "Darwin"]}, workstation)[1] == ["работает на Windows или macOS, а здесь Linux"]


def test_environment_profile_and_diff():
    env = inspect_environment()
    assert env["schema"] == "buildbible.environment/1"
    assert env["hardware"]["tier"] in {"cpu_only", "gpu_small", "gpu_medium", "gpu_large"}
    assert diff_environment(env, env) == []
    upgraded = json.loads(json.dumps(env))
    upgraded["hardware"]["gpus"] = [{"vendor": "nvidia", "name": "GPU", "vram_gb": 16.0}]
    # A class different from this machine's own, so the change is real wherever the test runs.
    upgraded["hardware"]["tier"] = "gpu_large" if env["hardware"]["tier"] != "gpu_large" else "gpu_small"
    upgraded["agent_clients"] = env["agent_clients"] + [{"name": "newclient", "executable": None, "config_dirs": []}]
    changes = diff_environment(env, upgraded)
    assert any("класс железа" in c for c in changes) and any("+newclient" in c for c in changes)
