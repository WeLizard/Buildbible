"""Tools that ship inside BuildBible as pages of the Studio (catalog entries of kind «page»).

A page works in the browser on files the owner picks. It lives under ``web/tools/``, obeys the
Studio's content security policy (no script inside the HTML, nothing from the network), and reaches
a project like a catalog program — except that there is nothing to find and nothing to start.
"""
import json
import re

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import machine, programs, services
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client

PAGES = {cid: entry for cid, entry in programs.load().items() if entry["kind"] == "page"}


def test_the_catalog_ships_pages_and_their_files_are_in_place():
    assert "font-viewer" in PAGES
    for entry in PAGES.values():
        page = programs.WEB / entry["page"]
        assert page.is_file(), entry["page"]
        assert programs.find(entry) == str(page), "a page is found where BuildBible keeps it"
        assert programs.spec(entry, "", (), ["alpha"]) == {
            "kind": "page", "title": entry["title"], "open_url": "/static/" + entry["page"], "projects": ["alpha"]}


@pytest.mark.parametrize("cid", sorted(PAGES))
def test_a_page_keeps_the_studio_rules(cid):
    """No script or handler inside the HTML, every file of its own, nothing from the network."""
    page = programs.WEB / PAGES[cid]["page"]
    html = page.read_text(encoding="utf-8")
    scripts = re.findall(r"<script\b([^>]*)>(.*?)</script>", html, flags=re.S | re.I)
    assert scripts, "the page does something"
    assert all("src=" in attrs and not body.strip() for attrs, body in scripts), "a script inside the page is blocked by the policy"
    assert not re.search(r"\son[a-z]+\s*=", html, flags=re.I), "handlers are set in the script, not in the markup"
    assert "<style" not in html.lower() and "<iframe" not in html.lower()
    linked = re.findall(r"""(?:src|href)=["']([^"']+)["']""", html)
    assert linked and all(url == "/" or url.startswith("/static/") for url in linked), linked
    for url in linked:
        if url != "/":
            assert (programs.WEB / url[len("/static/"):]).is_file(), url
    for path in page.parent.iterdir():
        text = path.read_text(encoding="utf-8")
        assert not _has_network_url(text), f"{path.name}: nothing is loaded from or sent to the network"
        if path.suffix in {".js", ".mjs"}:
            assert "eval(" not in text and "new Function" not in text and "innerHTML" not in text, path.name


def _has_network_url(text):
    # The XML namespace on the exported SVG is an identifier, not a request.
    return bool(re.search(r"https?://", text.replace('<svg xmlns="http://www.w3.org/2000/svg"', '<svg'), re.I))


def test_svg_namespace_is_exempt_only_on_the_element():
    ns = 'http://www.w3.org/2000/svg'
    assert not _has_network_url(f'<svg xmlns="{ns}" width="12"></svg>')
    assert _has_network_url(f'fetch("{ns}")')
    assert _has_network_url(f'<svg xmlns="{ns}"><image href="https://example.org/a"/></svg>')
    assert _has_network_url(f'<svg xmlns="{ns}/other"/>')


@pytest.mark.parametrize("change, said", [
    ({"page": "tools/../index.html"}, "page is a file under web"),
    ({"page": "viewer.html"}, "page is a file under web"),
    ({"page": "tools/x/index.html", "argv": ["{exe}"]}, "not found or started"),
    ({"page": "tools/x/index.html", "open_url": "http://127.0.0.1:1/"}, "not found or started"),
    ({"kind": "program", "page": "tools/x/index.html"}, "only an entry of kind page"),
])
def test_a_wrong_page_entry_is_named(change, said):
    entry = {"id": "tool", "title": "Tool", "kind": "page", "gives": "Does a thing", **change}
    problems = programs.validate({"schema": programs.SCHEMA, "programs": [entry]})
    assert any(said in problem for problem in problems), problems


@pytest.fixture
def world(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    for pid in ("alpha", "beta"):
        product = tmp_path / pid
        product.mkdir()
        (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
        adopt_project(product, tmp_path / f"{pid}-bb", project_id=pid, db_path=state / "buildbible.db")
    machine.forget_cache()
    return state


def test_a_page_reaches_a_project_with_a_click_and_is_opened_not_started(world):
    state = world
    app = create_app(state / "buildbible.db")
    owner = owner_client(app)
    offered = {r["id"]: r for r in owner.get("/api/programs/catalog?project=alpha").json()["programs"]}
    assert offered["font-viewer"]["builtin"] and offered["font-viewer"]["found"] and offered["font-viewer"]["on_project"] is False
    assert TestClient(app).post("/api/services/from-catalog", json={"catalog": "font-viewer", "project": "alpha"}).status_code == 401

    added = owner.post("/api/services/from-catalog", json={"catalog": "font-viewer", "project": "alpha"})
    assert added.status_code == 201
    row = added.json()
    assert (row["kind"], row["state"], row["can_start"], row["missing"]) == ("page", "ready", False, None)
    assert row["open_url"] == "/static/tools/font-viewer/index.html"
    stored = json.loads(services.registry_path(state).read_text(encoding="utf-8"))["services"]["font-viewer"]
    assert stored == {"catalog": "font-viewer", "projects": ["alpha"]}, "no path and no command: only the projects"
    assert [r["id"] for r in owner.get("/api/services?project=alpha").json()["services"]] == ["font-viewer"]
    assert owner.get("/api/services?project=beta").json()["services"] == []
    assert owner.post("/api/services/font-viewer/start?project=alpha").status_code in (409, 422), "there is nothing to start"
    with pytest.raises(ValueError, match="открывают"):
        services.start(state, "font-viewer", "alpha")

    # one more project by a click, the same entry; then it is taken off the first one
    assert [o["id"] for o in owner.get("/api/programs/catalog?project=beta").json()["own"]] == ["font-viewer"]
    assert owner.post("/api/services/font-viewer/bind?project=beta").json()["projects"] == ["alpha", "beta"]
    assert owner.post("/api/services/font-viewer/unbind?project=alpha").json()["projects"] == ["beta"]
    assert owner.get("/api/services?project=alpha").json()["services"] == []

    # the bar counts what runs: a page is not a service
    assert owner.get("/api/machine/status").json()["services"] == []

    # the page itself is served by the Studio under its policy
    page = TestClient(app).get(row["open_url"])
    assert page.status_code == 200 and "script-src 'self'" in page.headers["content-security-policy"]
    assert TestClient(app).get("/static/tools/font-viewer/font-viewer.js").status_code == 200


def test_only_the_studios_own_pages_can_be_entries_of_kind_page(world):
    state = world
    for raw, said in (
            ({"kind": "page", "title": "X", "open_url": "http://example.invalid/"}, "own tools"),
            ({"kind": "page", "title": "X", "open_url": "/static/studio.js"}, "own tools"),
            ({"kind": "page", "title": "X", "open_url": "/static/tools/x/index.html", "start": {"argv": ["x"]}}, "own tools"),
            ({"catalog": "font-viewer", "path": "/usr/bin/env"}, "ни пути"),
            ({"catalog": "font-viewer", "args": ["--x"]}, "ни пути")):
        with pytest.raises(ValueError, match=said):
            services.add(state, "x", raw)
    with pytest.raises(ValueError, match="ни путь"):
        services.add_from_catalog(state, "fonts", "font-viewer", "alpha", path="/usr/bin/env")
    assert services.registered(state) == {}
