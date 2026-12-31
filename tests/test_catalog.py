"""Ready-made tools as candidates: pinned, licensed, checked against the machine; the owner decides."""
import json

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import catalog
from buildbible.onboarding.environment import hardware_tier
from buildbible.server.app import create_app
from conftest import owner_client


def _env(gpus=(), tools=("git", "node")):
    env = {"os": {"system": "Windows"}, "tools": {t: t for t in tools},
           "hardware": {"ram_gb": 16.0, "disk_free_gb": 200.0, "gpus": list(gpus)}}
    env["hardware"]["tier"] = hardware_tier(env)
    return env


def test_the_starter_catalog_is_pinned_and_complete():
    data = catalog.load_catalog()
    assert catalog.validate(data) == []
    assert len(data["candidates"]) >= 10
    assert {"anthropic-skills", "superpowers", "everything-claude-code", "playwright-mcp",
            "context7", "github-mcp", "mcp-reference-servers", "blender-mcp", "unity-mcp",
            "kimodo", "comfyui", "invokeai"} <= {c["id"] for c in data["candidates"]}
    assert {c["kind"] for c in data["candidates"]} >= {"skills", "mcp", "model", "program"}
    assert all(isinstance(c["data_leaves_machine"], bool) for c in data["candidates"])


def test_only_the_reviewed_candidates_have_install_data():
    rows = {c["id"]: c for c in catalog.load_catalog()["candidates"]}
    assert {cid for cid, c in rows.items() if "install" in c} == {
        "anthropic-skills", "superpowers", "playwright-mcp", "context7", "blender-mcp",
        "chrome-devtools-mcp", "vercel-react-skills", "semgrep", "freecad-mcp",
        "gridline-aec-skills", "urban-design-skills", "awesome-gamedev-skills", "blender-agent-skills",
        "blender-image-to-3d", "godot-mcp", "focus-output-style", "grilling-skills", "roast-me"}
    assert set(rows["anthropic-skills"]["install"]["skills"]) == {
        "skills/skill-creator", "skills/frontend-design", "skills/webapp-testing", "skills/mcp-builder"}
    paths = rows["superpowers"]["install"]["skills"]
    assert len(paths) == len(set(paths)) == 15
    assert rows["blender-mcp"]["data_leaves_machine"] is True
    assert "вручную" in rows["blender-mcp"]["notes"]
    assert {"--no-usage-statistics", "--no-performance-crux", "--isolated"} <= set(
        rows["chrome-devtools-mcp"]["install"]["mcp"]["args"])
    assert set(rows["vercel-react-skills"]["install"]["skills"]) == {
        "skills/react-best-practices", "skills/composition-patterns"}


def test_copyleft_and_unlicensed_candidates_carry_no_install_data():
    rows = {c["id"]: c for c in catalog.load_catalog()["candidates"]}
    for cid in ("blendergis", "bonsai-bim", "bonsai-bim-skills", "blender-specialist-skills",
                "claude-code-game-studios", "mcp-unreal", "mr-mak-skills", "cline"):
        assert "install" not in rows[cid], cid
    for cid, row in rows.items():
        if "GPL-" in row["license"].replace("LGPL", ""):
            assert "install" not in row, cid


def test_skill_pack_recipes_name_folders_that_hold_the_core_of_the_pack():
    rows = {c["id"]: c for c in catalog.load_catalog()["candidates"]}
    assert "skills/blender-core" in rows["blender-agent-skills"]["install"]["skills"]
    assert set(rows["grilling-skills"]["install"]["skills"]) == {
        "skills/productivity/grill-me", "skills/productivity/grilling"}
    assert rows["godot-mcp"]["install"]["mcp"]["args"] == ["-y", "@coding-solo/godot-mcp@0.1.1"]
    assert rows["gridline-aec-skills"]["data_leaves_machine"] is True
    assert rows["roast-me"]["data_leaves_machine"] is True
    assert rows["urban-design-skills"]["group"] == rows["gridline-aec-skills"]["group"]


def test_reading_the_catalog_does_not_install_or_select_candidates(tmp_path, monkeypatch):
    def unexpected_side_effect(*args, **kwargs):
        pytest.fail("Catalog reads must not write state or run installation commands")

    monkeypatch.setattr(catalog, "_write_json", unexpected_side_effect)
    monkeypatch.setattr("subprocess.run", unexpected_side_effect)
    assert catalog.validate(catalog.load_catalog()) == []
    data = catalog.overview(tmp_path, _env())
    assert data["candidates"]
    assert all(c["decision"] is None for c in data["candidates"])
    assert list(tmp_path.iterdir()) == []


def test_catalog_updates_keep_existing_decisions_by_id(tmp_path):
    saved = {
        "everything-claude-code": {"decision": "wanted", "reason": "", "at": "2026-01-01"},
        "comfyui": {"decision": "not_needed", "reason": "Другой процесс работы", "at": "2026-01-01"},
    }
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"decisions": saved}), encoding="utf-8")
    before = registry.read_bytes()
    rows = {c["id"]: c for c in catalog.overview(tmp_path, _env())["candidates"]}
    assert {cid: rows[cid]["decision"] for cid in saved} == saved
    assert all(c["decision"] is None for cid, c in rows.items() if cid not in saved)
    assert registry.read_bytes() == before


def _with_install(install):
    return {"candidates": [{"id": "install-check", "name": "Test tool", "kind": "mcp", "group": "test",
                            "source": "https://example.org/tool", "commit": "a" * 40, "license": "MIT",
                            "gives": "test", "runs": "see manifest", "needs": ["test"],
                            "data_leaves_machine": False, "install": install}]}


def _mcp_install(**fields):
    return {"mcp": {"name": "test-server", "command": "npx",
                    "args": ["-y", "@example/server@1.2.3"], **fields}}


def test_catalog_entries_without_install_remain_valid():
    data = catalog.load_catalog()
    for candidate in data["candidates"]:
        candidate.pop("install", None)
    assert catalog.validate(data) == []


@pytest.mark.parametrize("install", [
    {"skills": ["skills/a", "skills/nested/b"]},
    _mcp_install(),
    _mcp_install(command="uvx", args=["example-server@1.2.3"]),
    _mcp_install(args=["--yes", "@example/server@1.2.3-rc.1+build.5", "--port", "8765"]),
    _mcp_install(command="docker", args=["run", "--rm", "example/server:1.2.3"]),
])
def test_valid_install_metadata(install):
    assert catalog.validate(_with_install(install)) == []


@pytest.mark.parametrize("install", [
    None, [], "skills", {}, {"unknown": []},
    {"skills": ["skills/a"], "mcp": _mcp_install()["mcp"]},
    {"skills": ["skills/a"], "extra": True},
    {"skills": None}, {"skills": []}, {"skills": "skills/a"}, {"skills": [3]},
    {"skills": ["skills/a", "skills/a"]}, {"mcp": None}, {"mcp": []}, {"mcp": {}},
    _mcp_install(env={"EXAMPLE": "value"}),
])
def test_install_requires_one_well_formed_variant(install):
    problems = catalog.validate(_with_install(install))
    assert problems and all(p.startswith("install-check:") and "install" in p for p in problems)


@pytest.mark.parametrize("path", [
    "", "skills", "skills/", "other/a", "/skills/a", "C:/skills/a", "skills/../outside",
    "skills/a/../../outside", "skills/./a", "skills//a", "skills/a/", "skills/a\\b", "skills/a:b",
    "skills/a\n", "skills/a\x00",
])
def test_skill_paths_are_canonical_and_stay_below_skills(path):
    problems = catalog.validate(_with_install({"skills": [path]}))
    assert any("skills" in p for p in problems)


@pytest.mark.parametrize("fields, field", [
    ({"name": ""}, "name"), ({"name": "A"}, "name"), ({"name": "a_b"}, "name"),
    ({"name": "a" * 41}, "name"), ({"name": "server\n"}, "name"), ({"name": None}, "name"),
    ({"command": "sh"}, "command"), ({"command": "/usr/bin/npx"}, "command"),
    ({"command": None}, "command"), ({"args": None}, "args"), ({"args": []}, "args"),
    ({"args": "example-server@1.2.3"}, "args"), ({"args": [3]}, "args"),
    ({"args": [""]}, "args"), ({"args": ["example-server@1.2.3\n"]}, "args"),
])
def test_mcp_fields_report_the_invalid_field(fields, field):
    problems = catalog.validate(_with_install(_mcp_install(**fields)))
    assert any(field in p for p in problems)


@pytest.mark.parametrize("target", [
    "example-server", "@example/server", "example-server@latest", "@example/server@latest",
    "example-server@1", "example-server@1.2", "example-server@^1.2.3", "example-server@1.2.*",
    "example-server@1.2.3junk", "example-server@1.2.3 || latest", "example-server@1.2.3 ",
])
def test_package_targets_require_an_exact_version(target):
    problems = catalog.validate(_with_install(_mcp_install(args=["-y", target])))
    assert any("args" in p for p in problems)


def test_mcp_requires_a_target_and_checks_later_explicit_package_versions():
    for args in (["-y"], ["example-server@1.2.3", "--peer", "other-server@latest"]):
        assert catalog.validate(_with_install(_mcp_install(args=args)))


@pytest.mark.parametrize("command, args", [
    ("uvx", ["--with", "dependency@1.2.3", "unversioned-server"]),
    ("npx", ["--package", "dependency@1.2.3", "unversioned-server"]),
    ("npx", ["--package=dependency@1.2.3", "unversioned-server"]),
])
def test_launcher_options_cannot_disguise_an_unpinned_executable(command, args):
    problems = catalog.validate(_with_install(_mcp_install(command=command, args=args)))
    assert any("args" in p for p in problems)


@pytest.mark.parametrize("commit", [42, "a" * 40 + "\n"])
def test_skill_source_requires_the_entire_commit_to_be_a_sha(commit):
    data = _with_install({"skills": ["skills/a"]})
    data["candidates"][0]["commit"] = commit
    assert any("pinned" in p for p in catalog.validate(data))


def test_validation_reports_independent_mcp_errors_together():
    problems = catalog.validate(_with_install(_mcp_install(name="Bad name", command="sh", args=[])))
    assert all(any(field in p for p in problems) for field in ("name", "command", "args"))


def test_validation_catches_unpinned_or_unclear_candidates():
    bad = {"candidates": [{"id": "x", "name": "X", "kind": "mcp", "group": "g", "source": "http://x",
                           "commit": "main", "license": "MIT", "gives": "g", "runs": "r", "needs": ["n"]}]}
    problems = catalog.validate(bad)
    assert any("pinned" in p for p in problems) and any("https" in p for p in problems)
    assert any("data_leaves_machine" in p for p in problems)


def test_declared_requirements_are_checked_against_the_machine(tmp_path):
    laptop = catalog.overview(tmp_path, _env())
    by_id = {c["id"]: c for c in laptop["candidates"]}
    assert by_id["kimodo"]["fits"] is False and "python3" in by_id["kimodo"]["fit_reasons"][0]
    assert by_id["github-mcp"]["fits"] is True, "remote mode does not require Docker"
    for cid in ("chrome-devtools-mcp", "repomix"):
        assert by_id[cid]["fits"] is False and "npm" in by_id[cid]["fit_reasons"][0]
    cpu_python = catalog.overview(tmp_path, _env(tools=("python3",)))
    assert next(c for c in cpu_python["candidates"] if c["id"] == "kimodo")["fits"] is True
    workstation = catalog.overview(tmp_path, _env([{"vendor": "nvidia", "name": "GPU", "vram_gb": 24.0}],
                                                  ("git", "node", "npm", "docker", "uv", "python3")))
    # A big Windows workstation fits everything except tools made only for another OS.
    other_os = {c["id"] for c in catalog.load_catalog()["candidates"]
                if c.get("requirements", {}).get("os") and "windows" not in
                {o.lower() for o in c["requirements"]["os"]}}
    assert all(c["fits"] for c in workstation["candidates"] if c["id"] not in other_os)
    assert all(not c["fits"] for c in workstation["candidates"] if c["id"] in other_os)


def test_the_owner_decides_and_a_refusal_needs_a_reason(tmp_path):
    with pytest.raises(ValueError):
        catalog.decide(tmp_path, "context7", "not_needed", "")
    with pytest.raises(ValueError):
        catalog.decide(tmp_path, "no-such-tool", "wanted")
    catalog.decide(tmp_path, "playwright-mcp", "wanted")
    catalog.decide(tmp_path, "context7", "not_needed", "приватные проекты: запросы уходят в облако")
    rows = {c["id"]: c for c in catalog.overview(tmp_path, _env())["candidates"]}
    assert rows["playwright-mcp"]["decision"]["decision"] == "wanted"
    assert "облако" in rows["context7"]["decision"]["reason"]


def test_catalog_api_is_owner_only_and_keeps_decisions(tmp_path):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    assert TestClient(app).get("/api/catalog").status_code == 401
    client = owner_client(app)
    data = client.get("/api/catalog").json()
    assert data["problems"] == [] and data["machine"]["tier"]
    expected = {c["id"]: c.get("install") for c in catalog.load_catalog()["candidates"]}
    assert {c["id"]: c.get("install") for c in data["candidates"]} == expected
    assert client.post("/api/catalog/superpowers/decision", json={"decision": "wanted"}).status_code == 200
    assert client.post("/api/catalog/superpowers/decision", json={"decision": "maybe"}).status_code == 422
    again = {c["id"]: c for c in client.get("/api/catalog").json()["candidates"]}
    assert again["superpowers"]["decision"]["decision"] == "wanted"
