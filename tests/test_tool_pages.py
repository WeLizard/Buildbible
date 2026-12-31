"""A tool's page gets everything it is made of from the place it came from itself, and asks for it at once.

From outside the page is answered by the project's PC and «/static/…» by the shell on the home server: a page newer
than the kit it received did not start, and the owner saw an empty rectangle (24.12.2026)."""
from __future__ import annotations

import re
from posixpath import dirname, join, normpath

import pytest

from buildbible.onboarding import jobs
from buildbible.server import tool_pages
from buildbible.server.app import create_app
from conftest import owner_client

_LINK = re.compile(r"<(?:link|script)\b[^>]*?\b(?:href|src)=\"([^\"]+)\"")
_PRELOAD = re.compile(r"<link rel=\"modulepreload\"[^>]*? href=\"([^\"]+)\"")
_MODULE = re.compile(r"<script type=\"module\"[^>]*? src=\"([^\"]+)\"")
_IMPORT = re.compile(r"^\s*(?:import\s*|(?:import|export)\b[^'\";=()]*?\bfrom\s*)['\"]([^'\"\n]+)['\"]", re.M)
OWN_BUNDLE = {"face-capture"}  # built by its own bundler, which writes the list itself


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path))
    app = create_app(db_path=tmp_path / "bb.db")
    jobs.load_operations(tmp_path)
    return owner_client(app)


def _full(base: str, name: str) -> str:
    return name if name.startswith("/") else normpath(join(dirname(base), name))


def _modules(studio, entry: str) -> list[str]:
    """Every module the entry asks for, directly or through another one, without the entry itself."""
    seen, wait = {entry}, [entry]
    while wait:
        at = wait.pop()
        answer = studio.get(at)
        assert answer.status_code == 200, at
        for name in _IMPORT.findall(answer.text):
            full = _full(at, name)
            if full not in seen:
                seen.add(full)
                wait.append(full)
    return sorted(seen - {entry})


def _pages(studio) -> dict[str, str]:
    pages = {t["id"]: t["ui_url"] for t in studio.get("/api/workbench/tools").json()["tools"] if t["ui_url"]}
    assert {"review-board", "motion-studio", "sound-fx", "image-3d"} <= set(pages)
    return pages


def test_a_page_asks_for_nothing_outside_the_place_it_came_from(studio):
    for tool, url in _pages(studio).items():
        html = studio.get(url).text
        links = [_full(url, name) for name in _LINK.findall(html)]
        assert links, tool
        entries = [_full(url, name) for name in _MODULE.findall(html)]
        files = links + [m for e in entries for m in _modules(studio, e)]
        for name in files:
            assert name.startswith("/api/workbench/ui/"), f"{tool}: {name}"
            answer = studio.get(name)
            assert answer.status_code == 200, f"{tool}: {name}"
            if name.endswith((".mjs", ".js", ".css")) and tool not in OWN_BUNDLE:
                assert not re.search(r"[\"'`(]/static/", answer.text), f"{tool}: {name}"


def test_a_page_names_all_its_modules_at_once(studio):
    """One after another they wait in the browser's queue of six requests four times over."""
    for tool, url in _pages(studio).items():
        if tool in OWN_BUNDLE:
            continue
        html = studio.get(url).text
        needed = {m for e in _MODULE.findall(html) for m in _modules(studio, _full(url, e))}
        named = {_full(url, name) for name in _PRELOAD.findall(html)}
        assert named == needed, f"{tool}: не названы {sorted(needed - named)}, лишние {sorted(named - needed)}"


def test_shared_files_are_the_studios_own_and_nothing_else(studio):
    kit = studio.get(tool_pages.SHARED_URL + "kit/kit.mjs")
    assert kit.status_code == 200 and kit.headers["content-type"].startswith("application/javascript")
    assert studio.get("/static/kit/kit.mjs").status_code == 200  # the Studio's own screen and plugins keep the old address
    assert studio.get(tool_pages.SHARED_URL + "kit/no-such.mjs").status_code == 404
    assert studio.get(tool_pages.SHARED_URL + "..%2Fserver%2Fapp.py").status_code in (400, 403, 404, 422)
    with pytest.raises(ValueError):
        jobs.register_tool(jobs.Tool(id=jobs.SHARED_FILES, title="Чужой", about="", operations=["x"]))


def test_only_addresses_are_changed(tmp_path):
    page = tmp_path / "a.mjs"
    page.write_bytes("import '/static/kit/kit.mjs';\nconst text = 'файлы лежат в /static/ рядом';\n".encode())
    assert tool_pages.page_bytes(page).decode("utf-8") == \
        "import '/api/workbench/ui/studio-files/kit/kit.mjs';\nconst text = 'файлы лежат в /static/ рядом';\n"
    picture = tmp_path / "a.png"
    picture.write_bytes(b"\x89PNG '/static/kit")
    assert tool_pages.page_bytes(picture) == b"\x89PNG '/static/kit"
