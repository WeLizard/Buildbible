"""The owner's tools open inside the Studio, start with the right address and say why they did not start.

Found on a real start: the Studio's environment had ``PORT`` set to the Studio's own port, BuildBible handed it
on to the tool, the tool tried to listen on the Studio's port and died — and BuildBible showed a silent
«не запущена». Now a service is told the port of the address the owner recorded, an ending by itself is
remembered with what the program wrote, and a tool with a page is shown in a frame inside the Studio.
"""
import json
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

from buildbible.onboarding import services
from buildbible.server.app import create_app
from buildbible.server.security import CONTENT_SECURITY_POLICY
from conftest import owner_client

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"

# A tool that listens where PORT says (as many small servers do) and writes that into its output.
LISTENER = r'''
import os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port = int(os.environ.get("PORT", "1"))
print("PORT=" + os.environ.get("PORT", "none"), flush=True)
class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", port), Page).serve_forever()
'''
DYING = r'''
import sys
print("читаю настройки", flush=True)
print("ОШИБКА: не найден файл весов", flush=True)
sys.exit(3)
'''
ENV_DUMP = r'''
import os, sys
print("PORT=" + os.environ.get("PORT", "none"), flush=True)
'''


def _free_port():
    import socket
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _wait(predicate, seconds=20.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("timeout")


@pytest.fixture
def state(tmp_path, monkeypatch):
    folder = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(folder))
    return folder


def _service(tmp_path, name, code, port, **extra):
    script = tmp_path / f"{name}.py"
    script.write_text(code, encoding="utf-8")
    return {"kind": "service", "title": name, "health_url": f"http://127.0.0.1:{port}/", "open_url": f"http://127.0.0.1:{port}/",
            "start": {"argv": [sys.executable, "-X", "utf8", str(script)], "cwd": str(tmp_path)}, **extra}


def test_a_service_listens_where_the_owner_recorded_it_whatever_port_the_studio_was_given(state, tmp_path, monkeypatch):
    port = _free_port()
    monkeypatch.setenv("PORT", "8790")  # whoever started the Studio told it its own port this way
    services.add(state, "tool", _service(tmp_path, "tool", LISTENER, port))
    try:
        assert services.start(state, "tool")["result"] == "started"
        _wait(lambda: services.status(state, "tool")["state"] == "running")
        assert f"PORT={port}" in services.log_tail(state, "tool")
        assert services.status(state, "tool")["exited"] is None
    finally:
        services.stop(state, "tool")
    assert services.status(state, "tool")["exited"] is None, "the owner stopped it: that is not a failure"


def test_a_program_without_an_address_does_not_inherit_the_studios_port(state, tmp_path, monkeypatch):
    monkeypatch.setenv("PORT", "8790")
    script = tmp_path / "env.py"
    script.write_text(ENV_DUMP, encoding="utf-8")
    services.add(state, "app", {"kind": "program", "title": "Приложение",
                                "start": {"argv": [sys.executable, str(script)], "cwd": str(tmp_path)}})
    services.start(state, "app")
    _wait(lambda: services.log_tail(state, "app"))
    assert services.log_tail(state, "app") == ["PORT=none"]


def test_a_service_that_ends_by_itself_is_remembered_with_what_it_wrote(state, tmp_path):
    services.add(state, "broken", _service(tmp_path, "broken", DYING, _free_port()))
    (state / "logs").mkdir(parents=True, exist_ok=True)
    (state / "logs" / "service-broken.log").write_text("старый запуск: всё было хорошо\n", encoding="utf-8")
    services.start(state, "broken")
    status = _wait(lambda: (s := services.status(state, "broken"))["state"] == "stopped" and s["exited"] and s)
    assert status["exited"]["at"] > 0 and status["started_by_us"] is False
    assert services.log_tail(state, "broken") == ["читаю настройки", "ОШИБКА: не найден файл весов"], \
        "only what this start wrote, not the earlier runs"
    services.start(state, "broken")  # a new start: the old ending is history until this one ends too
    _wait(lambda: services.status(state, "broken")["exited"])
    with pytest.raises(ValueError):
        services.log_tail(state, "no-such-tool")


def test_the_studio_may_show_inside_itself_only_the_owners_programs_and_its_own_tool_pages(state, tmp_path):
    app = create_app(state / "buildbible.db")
    owner = owner_client(app)
    bare = owner.get("/api/health").headers["content-security-policy"]
    assert bare == CONTENT_SECURITY_POLICY and "frame-src 'self';" in bare and "frame-ancestors 'none'" in bare
    assert owner.get("/api/health").headers["x-frame-options"] == "DENY"

    services.add(state, "tool", _service(tmp_path, "tool", LISTENER, 18931))
    services.add(state, "far", {"kind": "program", "title": "Без страницы",
                                "start": {"argv": [sys.executable, "-c", "pass"], "cwd": str(tmp_path)}})
    assert services.frame_origins(state) == ["http://127.0.0.1:18931"]
    page = owner.get("/")
    assert "frame-src 'self' http://127.0.0.1:18931;" in page.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"], "nobody shows the Studio inside another page"
    assert page.headers["x-frame-options"] == "DENY"

    tool_page = owner.get("/static/tools/font-viewer/index.html")
    assert tool_page.status_code == 200
    assert "frame-ancestors 'self'" in tool_page.headers["content-security-policy"], "only the Studio itself shows its tool pages"
    assert tool_page.headers["x-frame-options"] == "SAMEORIGIN"
    script = owner.get("/static/toolview.js")
    assert "frame-ancestors 'none'" in script.headers["content-security-policy"]

    services.remove(state, "tool")
    assert services.frame_origins(state) == [], "the registry is read again when it changes"


class _Headers(BaseHTTPRequestHandler):
    extra = {}

    def do_GET(self):
        self.send_response(200)
        for name, value in self.extra.items():
            self.send_header(name, value)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


@pytest.mark.parametrize("headers,embeddable", [
    ({}, True),
    ({"X-Frame-Options": "DENY"}, False),
    ({"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'"}, False),
    ({"Content-Security-Policy": "frame-ancestors *"}, True),
    ({"Content-Security-Policy": "default-src 'self'"}, True),
])
def test_a_program_that_forbids_being_shown_inside_a_page_is_opened_in_a_window_instead(state, tmp_path, headers, embeddable):
    handler = type("Handler", (_Headers,), {"extra": headers})
    server = HTTPServer(("127.0.0.1", 0), handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        services.add(state, "tool", {"kind": "service", "title": "Инструмент", "health_url": f"http://127.0.0.1:{port}/",
                                     "open_url": f"http://127.0.0.1:{port}/"})
        answer = services.embed_check(state, "tool")
        assert answer["embeddable"] is embeddable and bool(answer["reason"]) is (not embeddable)
        assert answer.get("known", True), "the program itself has answered"
    finally:
        server.shutdown()
        server.server_close()


def test_a_program_that_does_not_answer_has_not_said_whether_it_may_be_shown(state):
    services.add(state, "asleep", {"kind": "service", "title": "Спит", "health_url": f"http://127.0.0.1:{(port := _free_port())}/",
                                   "open_url": f"http://127.0.0.1:{port}/"})
    assert services.embed_check(state, "asleep") == {"embeddable": True, "reason": None, "known": False}, "asked again when it answers"


def test_routes_for_one_program_its_state_its_log_and_whether_it_can_be_shown_inside(state, tmp_path):
    owner = owner_client(create_app(state / "buildbible.db"))
    services.add(state, "broken", _service(tmp_path, "broken", DYING, _free_port()))
    services.add(state, "app", {"kind": "program", "title": "Приложение",
                                "start": {"argv": [sys.executable, "-c", "pass"], "cwd": str(tmp_path)}})
    assert owner.post("/api/services/broken/start").status_code == 202
    status = _wait(lambda: (s := owner.get("/api/services/broken/status").json())["state"] == "stopped" and s["exited"] and s)
    assert status["id"] == "broken" and status["can_start"] is True
    assert owner.get("/api/services/broken/log").json()["lines"][-1] == "ОШИБКА: не найден файл весов"
    assert owner.get("/api/services/app/embed").json() == {"embeddable": False,
                                                           "reason": "у программы нет адреса страницы: это отдельное приложение"}
    for path in ("/api/services/none/status", "/api/services/none/log", "/api/services/none/embed"):
        assert owner.get(path).status_code == 404, path
    listed = {s["id"]: s for s in owner.get("/api/services").json()["services"]}
    assert listed["broken"]["exited"] and listed["app"]["exited"] is None


def test_one_program_may_hold_several_tools_as_named_pages_on_its_own_address(state, tmp_path):
    spec = {"kind": "service", "title": "Рабочее приложение", "health_url": "http://127.0.0.1:18940/",
            "open_url": "http://127.0.0.1:18940/app/", "pages": [
                {"id": "textures", "title": "Текстуры", "path": "/?tab=textures"},
                {"id": "models", "title": "Модели", "path": "/models/"}]}
    services.add(state, "app", spec)
    status = services.status(state, "app")
    assert status["pages"] == [{"id": "textures", "title": "Текстуры", "url": "http://127.0.0.1:18940/?tab=textures", "tool": False},
                               {"id": "models", "title": "Модели", "url": "http://127.0.0.1:18940/models/", "tool": False}]
    assert services.frame_origins(state) == ["http://127.0.0.1:18940"], "pages add no new address"
    for bad in ([{"id": "x", "title": "T", "path": "http://other.example/"}], [{"id": "x", "title": "T", "path": "//other.example/"}],
                [{"id": "x", "title": "T", "path": "no-slash"}], [{"id": "Bad Id", "title": "T", "path": "/a"}],
                [{"id": "x", "title": "", "path": "/a"}], [{"id": "x", "title": "T", "path": "/a"}, {"id": "x", "title": "T2", "path": "/b"}],
                [{"id": "x", "title": "T", "path": "/a", "start": "cmd"}], "not a list"):
        with pytest.raises(ValueError):
            services.check_spec("bad", {**spec, "pages": bad})
    with pytest.raises(ValueError, match="open_url"):
        services.check_spec("bad", {"kind": "service", "title": "T", "health_url": "http://127.0.0.1:18940/",
                                    "pages": [{"id": "x", "title": "T", "path": "/a"}]})
    with pytest.raises(ValueError, match="service, not a program"):
        services.check_spec("bad", {"kind": "program", "title": "T", "start": {"argv": ["x"]},
                                    "pages": [{"id": "x", "title": "T", "path": "/a"}]})
    # the owner's own page of a catalog program (an editor he added to it)
    referenced = services.resolve("node-editor", {"catalog": "comfyui", "path": sys.executable,
                                                   "pages": [{"id": "editor", "title": "Свой редактор", "path": "/my-editor/"}]})
    assert [p["title"] for p in services.page_urls(referenced)] == ["Свой редактор"]
    assert services.page_urls(referenced)[0]["url"].endswith("/my-editor/")


def test_the_owner_marks_which_entries_and_pages_are_his_tools(state, tmp_path):
    base = {"kind": "service", "title": "Текстуры", "health_url": "http://127.0.0.1:18941/", "open_url": "http://127.0.0.1:18941/"}
    services.add(state, "texture-tool", {**base, "tool": True})
    services.add(state, "generator", {**base, "title": "Генератор", "health_url": "http://127.0.0.1:18942/",
                                      "open_url": "http://127.0.0.1:18942/", "pages": [
                                          {"id": "editor", "title": "Редактор", "path": "/editor/", "tool": True},
                                          {"id": "queue", "title": "Очередь", "path": "/queue/"}]})
    listed = {s["id"]: s for s in services.list_services(state)}
    assert listed["texture-tool"]["tool"] is True and listed["generator"]["tool"] is False
    assert [(p["id"], p["tool"]) for p in listed["generator"]["pages"]] == [("editor", True), ("queue", False)]
    for bad in ({**base, "tool": "yes"}, {**base, "pages": [{"id": "x", "title": "T", "path": "/a", "tool": 1}]}):
        with pytest.raises(ValueError):
            services.check_spec("bad", bad)
    referenced = services.resolve("node-editor", {"catalog": "comfyui", "path": sys.executable, "tool": True})
    assert referenced.get("tool") is True


def test_a_built_in_tool_finds_every_file_of_a_kind_in_the_project_without_touching_it(state, tmp_path):
    owner = owner_client(create_app(state / "buildbible.db"))
    product = tmp_path / "game"
    for rel in ("art/hero.glb", "art/props/chair.fbx", "art/old/hero_v1.GLB", "notes/readme.md", "node_modules/pkg/skip.glb",
                ".cache/skip.glb", "engine/Assets/note.txt", "engine/Library/skip.fbx", "engine/obj/skip.fbx", "library/shelf.glb", "art/lamp/obj/lamp.obj",
                "sound/step.wav"):
        target = product / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x" * (10 + len(rel)))
    (product / "TASKS.md").write_text("- [ ] **T1 Сделать.**\n", encoding="utf-8")
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp")}).json()
    before = sorted(p.relative_to(product).as_posix() for p in product.rglob("*") if p.is_file())
    found = owner.get(f"/api/connected/{made['project_id']}/find?kind=model").json()
    assert found["kind"] == "model" and found["root"] == "product" and found["truncated"] is False
    assert sorted(f["path"] for f in found["files"]) == ["art/hero.glb", "art/lamp/obj/lamp.obj", "art/old/hero_v1.GLB", "art/props/chair.fbx", "library/shelf.glb"], \
        "caches, installed packages and hidden folders are not searched; a library and an obj are caches only in the project of an engine"
    assert all(set(f) == {"path", "name", "size", "modified"} for f in found["files"])
    assert [f["path"] for f in owner.get(f"/api/connected/{made['project_id']}/find?kind=audio").json()["files"]] == ["sound/step.wav"]
    assert owner.get(f"/api/connected/{made['project_id']}/find?kind=text").status_code == 422, "only the kinds a tool shows"
    assert owner.get("/api/connected/no-such/find?kind=model").status_code == 404
    assert sorted(p.relative_to(product).as_posix() for p in product.rglob("*") if p.is_file()) == before


def test_tools_programs_and_project_programs_are_three_different_places():
    view = (WEB / "toolview.js").read_text(encoding="utf-8")
    assert "BUILTIN" not in view and "native: 'world'" not in view, "every tool of BuildBible has a page of its own (V-22)"
    # the owner's word of 24.12.2026: his tools were lost in folds far below the list of projects, so all tools of a project now
    # stand at the top of the menu by what they are for (tests/test_tool_places_ui.mjs)
    for name in ("'Встроенные'", "'Ждут встраивания'"):
        assert name not in view, name
    assert "places(here)" in view and "function ownTools" in view
    assert "t.kind !== 'page' && !t.tool && !t.per_project" in view, "programs: not tools and not of one project"
    assert "Мастерская проекта" not in view and "/api/workbench/operations" not in view, "an operation is not a tool"
    assert "function showProgram" in view and "открывается отдельно, внутри Студии не показывается" in view
    # the list of models has become a tool with a page of its own (V-170): one list, and a place saved before leads to it
    assert "modelsTool" not in view and "place.kind === 'builtin') tools.openById(place.id, r.id)" in (WEB / "home.js").read_text(encoding="utf-8")
    assert "function waitForPage" in view and "Страница грузится долго" in view
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="nav-tools"' in page and 'id="nav-programs"' in page
    assert "group('Программы', rows, 'Открываются отдельно, своим окном', true)" in view, "long lists are folded by default"
    css = (WEB / "studio.css").read_text(encoding="utf-8")
    assert ".tv-host { position: relative; flex: 1 1 auto; min-height: 0; background: var(--ink-bg); }" in css, "no white rectangle"
    # «Инструменты» need the open project, its list and a thing's page; the notes page adds the way to a task, the name
    # of the project at the top (switcher.js) — its row and icon, choosing another one and going to the main page
    exported = re.search(r"window\.BBConnected = \{([^}]*)\}", (WEB / "connected.js").read_text(encoding="utf-8"))
    assert exported and {
        "current: () => current", "row: id => rowsById[id] || null", "icon: projectIcon", "onPage", "choose", "home",
        "known", "follow", "usual", "openThing", "openTask", "moreMenu"} == {p.strip() for p in exported.group(1).split(",")}


def test_the_studio_opens_a_tool_inside_and_offers_a_separate_window_only_as_an_extra():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="nav-tools"' in page and 'id="view-tool"' in page and '<script src="/static/toolview.js"></script>' in page
    view = (WEB / "toolview.js").read_text(encoding="utf-8")
    exported = re.search(r"window\.BBTools = \{([^}]*)\}", view)
    assert exported and {"open", "refresh: readTools", "hasPage"} <= {p.strip() for p in exported.group(1).split(",")}
    assert "el('iframe'" in view and "'Открыть отдельным окном'" in view and "'Закрыть'" in view
    assert "innerHTML" not in view and "eval(" not in view
    assert "/status" in view and "/log" in view and "/embed" in view
    rows = (WEB / "connected.js").read_text(encoding="utf-8")
    assert "window.BBTools.open(p.id, id)" in rows
    assert "window.BBTools.open(p.id, id, { start: true })" in rows
    assert "'Почему не работает?'" not in rows
    assert "'Открыть ↗'" not in rows, "a tool no longer opens in a separate tab by default"
    json.dumps({})  # keep the import used


def test_the_place_of_a_tool_in_the_menu_is_data_of_the_owners_registry(state):
    page = {"id": "editor", "title": "Редактор", "path": "/editor/", "tool": True}
    services.add(state, "generator", {"kind": "service", "title": "Генератор", "health_url": "http://127.0.0.1:18942/",
                                      "open_url": "http://127.0.0.1:18942/", "pages": [page]})
    done = services.place(state, "generator", "editor", group="media", icon="letters", about="Буквы по частям.", instead=["font-viewer"])
    assert done == {"id": "generator", "title": "Редактор", "group": "media", "icon": "letters", "about": "Буквы по частям.",
                    "instead": ["font-viewer"], "tool": True}
    shown = services.list_services(state)[0]
    assert (shown["pages"][0]["group"], shown["pages"][0]["instead"], shown["tool"]) == ("media", ["font-viewer"], False)
    again = services.place(state, "generator", "editor", icon="", instead=[])
    assert "icon" not in again and "instead" not in again and again["group"] == "media", "what is not named stays"
    assert "tool" not in services.place(state, "generator", "editor", tool=False)
    before = (state / "workbench" / "backends.json").read_bytes()
    for ident, where, bad in (("generator", "editor", {"group": "Звук и музыка"}), ("generator", "editor", {"about": "х" * 201}),
                              ("generator", None, {"instead": ["../x"]}), ("generator", "no-page", {"group": "media"}),
                              ("no-such", None, {"group": "media"}), ("generator", None, {"open_url": "http://example.com/"})):
        with pytest.raises(ValueError):
            services.place(state, ident, where, **bad)
    assert (state / "workbench" / "backends.json").read_bytes() == before, "a refused place writes nothing"


def test_a_program_may_let_only_the_studio_show_its_page():
    studio = "http://127.0.0.1:8790"
    admits = lambda policy, at=studio, *more: services._admits(services._ancestors([policy, *more]), at)
    assert admits("default-src 'self'"), "it says nothing about frames"
    assert admits("default-src 'self'; frame-ancestors 'self' http://127.0.0.1:8790")
    assert admits("frame-ancestors http://127.0.0.1:*") and admits("frame-ancestors *", None)
    for policy in ("frame-ancestors 'none'", "frame-ancestors 'self'", "frame-ancestors http://127.0.0.1:87900", "frame-ancestors https://127.0.0.1:8790"):
        assert not admits(policy), policy
    assert not admits("frame-ancestors http://127.0.0.1:8790", None), "no address of the Studio: nothing to compare"
    assert not admits("frame-ancestors *", studio, "frame-ancestors 'none'"), "every header has a say"
    assert not admits("frame-ancestors *, frame-ancestors 'none'"), "and every policy of one header"
    assert admits("frame-ancestors *", studio, "script-src http://other.test"), "a policy that is silent about frames forbids nothing"
