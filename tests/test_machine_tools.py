"""The machine's tool registry (V-79) and its routes, CLI and MCP view (V-80).

Statuses are facts: a program the catalog cannot look for is «в каталоге нет поиска», never «не найдена»;
a path the owner stated wins over the find rules; a stated path that is gone says so.
"""
from __future__ import annotations

import http.server
import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import catalog, machine_tools as mt, programs, services, stubs
from buildbible.server.app import create_app
from buildbible.server.public_policy import owner_route, pc_owner_route
from conftest import owner_client

SRC = Path(__file__).resolve().parents[1] / "src"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _project(root: Path, ident: str) -> tuple[dict, Path]:
    """A companion with a product folder, as the Studio hands them in."""
    product = root / f"{ident}-product"
    companion = root / f"{ident}-companion"
    (companion / ".buildbible").mkdir(parents=True)
    product.mkdir()
    (companion / ".buildbible" / "project.json").write_text(json.dumps({
        "id": ident, "root_path": str(companion),
        "sources": [{"source_id": "product", "uri_or_path": str(product)}]}), encoding="utf-8")
    return {"id": ident, "name": ident.title(), "companion": str(companion)}, product


@pytest.fixture
def state(tmp_path, monkeypatch):
    state = tmp_path / "state"
    (state / "workbench").mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("BUILDBIBLE_CLIENT_BIN_DIR", str(tmp_path / "no-clients"))
    (tmp_path / "no-clients").mkdir()
    return state


def _rows(registry: dict) -> dict:
    return {r["id"]: r for r in registry["tools"]}


def test_program_without_find_rules_is_never_not_found(state, tmp_path):
    entries = programs.load()
    unsearchable = [cid for cid, e in entries.items()
                    if e["kind"] != "page" and not ((e.get("find") or {}).get("commands") or (e.get("find") or {}).get("paths"))]
    searchable = [cid for cid, e in entries.items()
                  if e["kind"] != "page" and ((e.get("find") or {}).get("commands") or (e.get("find") or {}).get("paths"))]
    assert unsearchable and searchable
    rows = _rows(mt.rebuild(state, [], home=tmp_path / "home", path_env=str(tmp_path / "no-clients")))
    for cid in unsearchable:
        row = rows[f"program:{cid}"]
        assert row["status"] != "not_found", row
        # nothing registered: the catalog cannot look for it — unless the service already answers here
        assert row["status"] in ("no_search", "responds"), row
    for cid in searchable:
        assert rows[f"program:{cid}"]["status"] in ("not_found", "on_pc"), rows[f"program:{cid}"]


def test_stated_path_wins_and_a_gone_path_says_so(state, tmp_path):
    proj, _ = _project(tmp_path, "pilot")
    exe = tmp_path / "apps" / "editor-launcher.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    # Two catalog programs without find rules, registered the way the owner does it (CLI: --path).
    no_find = [cid for cid, e in programs.load().items()
               if e["kind"] == "program" and not (e.get("find") or {})][:1]
    assert no_find, "the catalog has a program without find rules"
    cid = no_find[0]
    services.add_from_catalog(state, cid, cid, "pilot", path=str(exe))
    rows = _rows(mt.rebuild(state, [proj], home=tmp_path / "home"))
    row = rows[f"program:{cid}"]
    assert row["status"] == "configured" and row["where"] == str(exe)
    assert row["projects"] == ["pilot"] and row["service_ids"] == [cid]

    exe.unlink()
    row = _rows(mt.rebuild(state, [proj], home=tmp_path / "home"))[f"program:{cid}"]
    assert row["status"] == "missing", row


def test_own_services_answer_or_not(state, tmp_path):
    port_down = _free_port()

    class Ok(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, format, *args):  # noqa: A002 - quiet server
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Ok)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        up = f"http://127.0.0.1:{server.server_address[1]}/"
        services.add(state, "tool-up", {"kind": "service", "title": "Up", "health_url": up, "open_url": up,
                                       "projects": ["pilot"]})
        services.add(state, "tool-down", {"kind": "service", "title": "Down",
                                         "health_url": f"http://127.0.0.1:{port_down}/"})
        proj, _ = _project(tmp_path, "pilot")
        other, _ = _project(tmp_path, "other")
        rows = _rows(mt.rebuild(state, [proj, other], home=tmp_path / "home"))
    finally:
        server.shutdown()
    assert rows["service:tool-up"]["status"] == "responds" and rows["service:tool-up"]["open_url"] == up
    assert rows["service:tool-up"]["projects"] == ["pilot"]
    down = rows["service:tool-down"]
    assert down["status"] == "not_running" and "open_url" not in down
    assert down["projects"] == ["other", "pilot"]  # no list of projects: shown for every project


def test_runtimes_candidates_stubs_and_skills(state, tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    services.set_runtime(state, "speech", {"model_dir": str(model), "api_key": "SECRET-VALUE", "title": "Голос по тексту"})
    services.set_runtime(state, "gone", {"python": str(tmp_path / "nope" / "python.exe")})
    first = catalog.load_catalog()["candidates"][0]["id"]
    catalog.decide(state, first, "not_needed", "есть своё")
    skill = tmp_path / "home" / ".claude" / "skills" / "drawing-check"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: drawing-check\ndescription: Checks drawings\n---\n", encoding="utf-8")

    registry = mt.rebuild(state, [], home=tmp_path / "home")
    rows = _rows(registry)
    assert rows["runtime:speech"]["status"] == "configured"
    assert "SECRET-VALUE" not in json.dumps(registry, ensure_ascii=False)
    assert rows["runtime:speech"]["title"] == "Голос по тексту"
    assert rows["runtime:speech"]["detail"] == "подключено к BuildBible, адрес записан"  # words, not the names of its settings
    assert rows["runtime:gone"]["status"] == "missing"
    cand = rows[f"candidate:{first}"]
    assert cand["status"] == "not_installed" and cand["decision"] == "not_needed" and cand["decision_reason"] == "есть своё"
    assert sum(1 for r in registry["tools"] if r["kind"] == "candidate") == len(catalog.load_catalog()["candidates"])
    assert sum(1 for r in registry["tools"] if r["kind"] == "stub") == len(stubs.listing()["stubs"])
    assert rows["skill:drawing-check"]["status"] == "on_pc"
    assert rows["skill:drawing-check"]["detail"] == "Checks drawings"
    assert set(registry["kinds"]) >= {r["kind"] for r in registry["tools"]}
    assert set(registry["statuses"]) >= {r["status"] for r in registry["tools"]}
    assert mt.registry_path(state).is_file()


def test_project_scripts_are_a_separate_bounded_list(state, tmp_path):
    proj, product = _project(tmp_path, "pilot")
    (product / "tools").mkdir()
    (product / "tools" / "bake_atlas.py").write_text(
        '# SPDX-License-Identifier: MIT\n"""Packs texture masks into an atlas."""\n', encoding="utf-8")
    (product / "tools" / "__init__.py").write_text("", encoding="utf-8")
    (product / "tools" / "notes.txt").write_text("not a script", encoding="utf-8")
    (product / "node_modules" / "pkg" / "tools").mkdir(parents=True)
    (product / "node_modules" / "pkg" / "tools" / "x.js").write_text("// vendored", encoding="utf-8")
    (product / "src").mkdir()
    (product / "src" / "game.py").write_text("print(1)", encoding="utf-8")

    registry = mt.rebuild(state, [proj], home=tmp_path / "home")
    assert registry["scripts"] == {"total": 1, "projects": 1}
    assert not [r for r in registry["tools"] if r["kind"] == "script"]
    found = mt.query(state, scripts=True)
    assert [(r["where"], r["detail"], r["projects"]) for r in found["tools"]] == [
        ("tools/bake_atlas.py", "Packs texture masks into an atlas.", ["pilot"])]


def test_query_filters(state, tmp_path):
    with pytest.raises(ValueError):
        mt.query(state, kind="nonsense")
    assert mt.query(state)["built_at"] is None
    services.set_runtime(state, "speech", {"model_dir": str(tmp_path / "secret-folder-name")})
    mt.rebuild(state, [], home=tmp_path / "home")
    stubs_only = mt.query(state, kind="stub")
    assert stubs_only["matched"] == len(stubs.listing()["stubs"]) and all(r["kind"] == "stub" for r in stubs_only["tools"])
    assert mt.query(state, kind="stub", limit=2)["shown"] == 2
    # The owner searches disk paths too; an agent's view does not match words against them.
    assert [r["id"] for r in mt.query(state, text="secret-folder-name")["tools"]] == ["runtime:speech"]
    assert mt.query(state, text="secret-folder-name", search_paths=False)["matched"] == 0


def test_review_edges(state, tmp_path):
    """Statuses carry over to candidates, per-project entries do not offer a start without a project,
    broken state files do not break the registry."""
    proj, _ = _project(tmp_path, "pilot")
    entries = programs.load()
    cid = next(k for k, v in entries.items() if v.get("candidate") and v["kind"] == "program")
    exe = tmp_path / "gone" / "app.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    services.add_from_catalog(state, cid, cid, "pilot", path=str(exe))
    exe.unlink()
    services.add(state, "per-project", {"kind": "program", "title": "Per project",
                                       "start": {"argv": [sys.executable, services.PRODUCT]}})
    (state / "registry.json").write_text("[]", encoding="utf-8")
    rows = _rows(mt.rebuild(state, [proj], home=tmp_path / "home"))
    assert rows[f"program:{cid}"]["status"] == "missing"
    cand = rows[f"candidate:{entries[cid]['candidate']}"]
    assert cand["status"] == "missing" and cand["installed_as"] == f"program:{cid}" and cand.get("decision") is None
    assert not rows["service:per-project"].get("can_start")


def test_routes_build_on_first_read_and_are_owner_only(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_CLIENT_BIN_DIR", str(tmp_path / "no-clients"))
    (tmp_path / "no-clients").mkdir()
    app = create_app(tmp_path / "state" / "bb.db")
    assert TestClient(app).get("/api/machine/tools").status_code in (401, 403)
    owner = owner_client(app)
    first = owner.get("/api/machine/tools", params={"kind": "stub"})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["built_at"] and body["tools"] and all(r["kind"] == "stub" for r in body["tools"])
    assert owner.get("/api/machine/tools", params={"kind": "nonsense"}).status_code == 422
    rebuilt = owner.post("/api/machine/tools/rebuild")
    assert rebuilt.status_code == 200 and rebuilt.json()["summary"]["total"] >= body["summary"]["total"] - 1
    assert owner.get("/api/machine/tools", params={"scripts": "true"}).json()["tools"] == []
    # The page the Studio opens: one menu item, its section and its script.
    page = owner.get("/").text
    assert 'data-view="machine-tools"' in page and 'id="view-machine-tools"' in page
    assert "/static/machine-tools.js" in page
    assert owner.get("/static/machine-tools.js").status_code == 200


def test_outside_gateway_reads_and_rebuilds_on_the_pc_only():
    assert pc_owner_route("GET", "/api/machine/tools")
    assert pc_owner_route("POST", "/api/machine/tools/rebuild")
    assert not owner_route("GET", "/api/machine/tools")  # the server's own copy of the Studio has no machine


def test_cli_lists_the_registry(tmp_path):
    state = tmp_path / "state"
    env = dict(os.environ, BUILDBIBLE_STATE_DIR=str(state), PYTHONPATH=str(SRC),
               BUILDBIBLE_CLIENT_BIN_DIR=str(tmp_path), PYTHONIOENCODING="utf-8")
    out = subprocess.run([sys.executable, "-m", "buildbible.cli", "tools", "--kind", "stub", "--json"],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=180)
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout)
    assert data["tools"] and all(r["kind"] == "stub" for r in data["tools"])
    assert mt.registry_path(state).is_file()
    bad = subprocess.run([sys.executable, "-m", "buildbible.cli", "tools", "--kind", "nonsense"],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=180)
    assert bad.returncode != 0


@pytest.mark.requires_local_data
def test_owner_machine_finds_programs_the_catalog_cannot_look_for(tmp_path):
    """On the owner's machine: programs without find rules that he registered are not «не найдена».
    The state folder comes from BUILDBIBLE_LOCAL_STATE_DIR, never written here."""
    local = os.environ.get("BUILDBIBLE_LOCAL_STATE_DIR", "")
    backends = Path(local) / "workbench" / "backends.json" if local else None
    if backends is None or not backends.is_file():
        pytest.skip("BUILDBIBLE_LOCAL_STATE_DIR with workbench/backends.json is not set")
    state = tmp_path / "state"
    (state / "workbench").mkdir(parents=True)
    (state / "workbench" / "backends.json").write_bytes(backends.read_bytes())
    registered = {s.get("catalog") for s in services.registered(state).values() if s.get("catalog")}
    rows = _rows(mt.rebuild(state, [], with_scripts=False))
    no_find = [cid for cid, e in programs.load().items() if e["kind"] != "page" and not (e.get("find") or {})]
    checked = [cid for cid in no_find if cid in registered]
    assert checked, "the owner registered at least one program the catalog cannot look for"
    for cid in checked:
        assert rows[f"program:{cid}"]["status"] in ("configured", "responds", "not_running", "missing"), rows[f"program:{cid}"]


def test_profile_mcp_shows_the_registry_within_its_projects(tmp_path, monkeypatch):
    from buildbible.onboarding.adopt import adopt_project
    from buildbible.onboarding.profile_mcp import ProfileWorkbench

    state_dir = tmp_path / "state"
    state_dir.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state_dir))
    monkeypatch.setenv("BUILDBIBLE_CLIENT_BIN_DIR", str(tmp_path))
    for ident in ("pilot", "other"):
        product = tmp_path / f"{ident}-product"
        product.mkdir()
        adopt_project(product, tmp_path / f"{ident}-companion", project_id=ident, name=ident.title(),
                      db_path=state_dir / "buildbible.db")
    services.add(state_dir, "shared-tool", {"kind": "service", "title": "Shared",
                                           "health_url": f"http://127.0.0.1:{_free_port()}/"})

    everything = ProfileWorkbench("codex").machine_tools(kind="service")
    assert everything.splitlines()[0].startswith("MACHINE-TOOLS built")
    assert "service not_running shared-tool | Shared | other,pilot" in everything
    limited = ProfileWorkbench("codex", ["pilot"]).machine_tools(kind="service")
    assert "service not_running shared-tool | Shared | pilot" in limited and "other" not in limited
    with pytest.raises(ValueError):
        ProfileWorkbench("codex", ["pilot"]).machine_tools(project_id="other")


def test_studio_tools_servers_and_plugins_are_in_the_registry(state, tmp_path):
    """V-149: the wizard called a gap what was connected all along — BuildBible's own tools, the agents'
    servers and what came with their plugins were not in the registry at all."""
    home = tmp_path / "home"
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {
        "scene-editor": {"command": "C:/apps/editor-mcp.exe", "args": ["--key", "SECRET-ARG"], "env": {"TOKEN": "SECRET-ENV"}},
        "remote-docs": {"type": "http", "url": "https://example.test/?token=SECRET-URL"}}}), encoding="utf-8")
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text('[mcp_servers.scene-editor]\ncommand = "editor-mcp"\n', encoding="utf-8")
    plugins = home / ".claude" / "plugins"
    for name in ("on-plugin", "off-plugin"):
        (plugins / name / "skills" / f"{name}-skill").mkdir(parents=True)
        (plugins / name / "skills" / f"{name}-skill" / "SKILL.md").write_text(
            f"---\nname: {name}-skill\ndescription: From a plugin\n---\n", encoding="utf-8")
        (plugins / name / ".mcp.json").write_text(json.dumps({f"{name}-server": {"command": "npx"}}), encoding="utf-8")
    (plugins / "installed_plugins.json").write_text(json.dumps({"plugins": {
        f"{n}@market": [{"scope": "user", "installPath": str(plugins / n)}] for n in ("on-plugin", "off-plugin")}}),
        encoding="utf-8")
    (home / ".claude" / "settings.json").write_text(json.dumps(
        {"enabledPlugins": {"on-plugin@market": True, "off-plugin@market": False}}), encoding="utf-8")

    registry = mt.rebuild(state, [], home=home)
    rows = _rows(registry)
    assert rows["mcp:scene-editor"]["clients"] == ["claude", "codex"] and rows["mcp:scene-editor"]["detail"] == "editor-mcp"
    assert rows["mcp:remote-docs"]["detail"] == "удалённый сервер"
    assert "SECRET" not in json.dumps(registry, ensure_ascii=False), "names only: arguments and addresses stay out"
    assert rows["mcp:on-plugin-server"]["detail"] == "из плагина on-plugin"
    assert rows["skill:on-plugin-skill"]["status"] == "on_pc"
    assert "mcp:off-plugin-server" not in rows and "skill:off-plugin-skill" not in rows, "switched off gives nothing"
    from buildbible.onboarding import jobs
    listed = {t["id"] for t in jobs.describe_tools(every=True)}
    assert listed and {r["id"] for r in rows.values() if r["kind"] == "tool"} == {f"tool:{t}" for t in listed}


def test_a_quick_look_over_keeps_the_list_of_scripts(state, tmp_path):
    proj, product = _project(tmp_path, "pilot")
    (product / "tools").mkdir()
    (product / "tools" / "bake.py").write_text('"""Bakes."""\n', encoding="utf-8")
    mt.rebuild(state, [proj], home=tmp_path / "home")
    quick = mt.rebuild(state, [proj], home=tmp_path / "home", with_scripts=False)
    assert quick["scripts"] == {"total": 1, "projects": 1} and len(mt.query(state, scripts=True)["tools"]) == 1


def test_fresh_rebuilds_only_an_old_registry(state, monkeypatch):
    calls = []
    real = mt.rebuild
    monkeypatch.setattr(mt, "rebuild", lambda *a, **k: calls.append(k) or real(*a, **k))
    first = mt.fresh(state, lambda: [])
    assert mt.fresh(state, lambda: [])["built_at"] == first["built_at"] and calls == [{"with_scripts": False}]
    assert mt.fresh(state, lambda: [], max_age=0)["built_at"] != first["built_at"] and len(calls) == 2
