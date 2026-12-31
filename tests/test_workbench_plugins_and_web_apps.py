"""Local workbench plugins and remotely opened web apps of a project: the limits that keep them safe."""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from buildbible.core.exceptions import InvalidPathOrIdentifierError
from buildbible.onboarding import jobs
from buildbible.server import connected_routes, tool_ingress, web_apps
from buildbible.server.app import create_app
from conftest import owner_client


@pytest.mark.parametrize("name,allowed", [
    ("my_plugin", True), ("my_plugin.ops", True), ("buildbible.extensions.workbench.extra", True),
    ("json", False), ("os.path", False), ("sys", False), ("buildbible", False), ("buildbible.onboarding.jobs", False),
    ("", False),
])
def test_a_plugin_names_only_its_own_module(name, allowed):
    assert jobs._plugin_module_allowed(name) is allowed


def test_a_registered_folder_never_shadows_python_or_buildbible(tmp_path, monkeypatch):
    folder = tmp_path / "plugin"
    folder.mkdir()
    (folder / "bb_test_plugin_x.py").write_text("LOADED = True\n", encoding="utf-8")
    (folder / "plugin.json").write_text(json.dumps({"module": "bb_test_plugin_x"}), encoding="utf-8")
    state = tmp_path / "state"
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delitem(sys.modules, "bb_test_plugin_x", raising=False)
    with pytest.raises(ValueError):
        jobs.register_plugin_path(state, folder, module="json")
    jobs.register_plugin_path(state, folder)
    assert sys.path[-1] == str(folder.resolve()), "the folder goes to the end of the import path"
    assert sys.modules["bb_test_plugin_x"].LOADED
    sys.modules.pop("bb_test_plugin_x", None)


def test_the_studio_takes_a_plugin_folder_in(tmp_path, monkeypatch):
    folder = tmp_path / "plugin"
    folder.mkdir()
    (folder / "bb_test_plugin_y.py").write_text("LOADED = True\n", encoding="utf-8")
    (folder / "plugin.json").write_text(json.dumps({"module": "bb_test_plugin_y"}), encoding="utf-8")
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    client = owner_client(create_app(tmp_path / "state" / "s.db"))
    refused = client.post("/api/workbench/plugins", json={"path": str(tmp_path / "nowhere")})
    assert refused.status_code == 422 and isinstance(refused.json()["detail"], str), refused.text
    try:
        done = client.post("/api/workbench/plugins", json={"path": str(folder)})
        assert done.status_code == 201, done.text
        assert sys.modules["bb_test_plugin_y"].LOADED and "bb_test_plugin_y" not in str(done.json()["load_errors"])
    finally:
        sys.modules.pop("bb_test_plugin_y", None)


def test_a_plugin_page_never_serves_a_secret_file(tmp_path, monkeypatch):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<p>ok</p>", encoding="utf-8")
    (ui / ".env").write_text("TOKEN=x", encoding="utf-8")
    monkeypatch.setitem(jobs.TOOLS, "plug-ui", SimpleNamespace(ui_dir=str(ui), ui_entry="index.html"))
    assert jobs.tool_ui_file("plug-ui", "").name == "index.html"
    with pytest.raises(FileNotFoundError):
        jobs.tool_ui_file("plug-ui", ".env")
    (tmp_path / "outside.txt").write_text("x", encoding="utf-8")
    with pytest.raises(InvalidPathOrIdentifierError):  # the Studio answers it with 4xx
        jobs.tool_ui_file("plug-ui", "../outside.txt")


def test_a_project_id_of_the_studio_is_a_valid_project_of_a_web_app():
    tool = tool_ingress._read_tool({"project": "Pilot.v2", "port": 8000})
    assert tool.project == "Pilot.v2"
    for bad in ("../x", "", "a/b", ".hidden"):
        with pytest.raises(ValueError):
            tool_ingress._read_tool({"project": bad, "port": 8000})


def test_a_broken_service_address_is_not_a_web_service():
    good = {"kind": "service", "projects": ["p"], "open_url": "http://127.0.0.1:8188/"}
    assert web_apps.service_port(good, "p") == 8188
    assert web_apps.service_port({**good, "open_url": "http://127.0.0.1:99999/"}, "p") is None
    assert web_apps.service_port(good, "other") is None


REVISION = {"a": "a" * 64, "b": "b" * 64}


def test_one_service_is_opened_remotely_for_one_project_only(tmp_path, monkeypatch):
    def fake_preview(state, companion, project, app_id, relative):
        summary = {"descriptor": relative, "revision": REVISION[project], "script_hashes": ["sha256-x"],
                   "request_headers": [], "blocked_components": []}
        return summary, {"spec": {"project": project}, "descriptor": relative}

    monkeypatch.setattr(connected_routes, "_companion", lambda projects, project: tmp_path / project)
    monkeypatch.setattr(web_apps, "preview", fake_preview)
    monkeypatch.setattr(web_apps, "grant_is_current", lambda *a: True)
    monkeypatch.setattr(web_apps, "grant_source_is_current", lambda *a: True)
    monkeypatch.setattr(web_apps.services, "registered", lambda state: {})
    app = FastAPI()
    web_apps.register_web_app_routes(app, tmp_path / "state", projects=None)
    client = TestClient(app)

    seen = client.post("/api/connected/a/web-apps/viewer/preview", json={"descriptor": "web/app.json"}).json()
    assert seen["script_hashes"] == ["sha256-x"], "the owner sees what he approves"
    assert client.put("/api/connected/a/web-apps/viewer",
                      json={"descriptor": "web/app.json", "revision": REVISION["a"]}).status_code == 200
    taken = client.put("/api/connected/b/web-apps/viewer", json={"descriptor": "web/app.json", "revision": REVISION["b"]})
    assert taken.status_code == 409 and "«a»" in taken.json()["detail"]
    assert set(client.get("/api/connected/a/web-apps").json()["apps"]) == {"viewer"}
    assert client.get("/api/connected/b/web-apps").json()["apps"] == {}
    assert client.delete("/api/connected/a/web-apps/viewer").status_code == 204
    assert client.put("/api/connected/b/web-apps/viewer",
                      json={"descriptor": "web/app.json", "revision": REVISION["b"]}).status_code == 200
