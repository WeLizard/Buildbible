"""The "path is inside the root" check ignores the Windows extended-length prefix.

On Windows ``Path.resolve()`` can return the same place as ``//?/D:/...`` while another
thread creates the file. That is not an escape; real escapes must still be rejected.
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from conftest import owner_client
from buildbible.core.exceptions import InvalidPathOrIdentifierError
from buildbible.server.app import create_app
from buildbible.services.project_service import ProjectService
from buildbible.services.tool_discovery_service import ToolDiscoveryService
from buildbible.storage import safe_io
from buildbible.storage.db import DatabaseManager
from buildbible.storage.project_store import ProjectStore
from buildbible.storage.safe_io import is_inside, plain_path, safe_resolve_path

def windows_only(fn):
    """Windows-only test: skipped elsewhere with an explicit policy marker, not as an error."""
    fn = pytest.mark.skipif(
        os.name != "nt", reason="the extended-length prefix exists only on Windows")(fn)
    return pytest.mark.requires_windows(fn)


PREFIX = "\\\\?\\"


def prefixed_resolve(monkeypatch, name):
    """Make resolve() return the extended-length form for paths whose last part is ``name``."""
    real = Path.resolve

    def extended(self, *args, **kwargs):
        found = real(self, *args, **kwargs)
        return Path(PREFIX + str(found)) if self.name == name else found

    monkeypatch.setattr(Path, "resolve", extended)


@windows_only
def test_is_inside_handles_plain_and_extended_paths(tmp_path):
    root = tmp_path.resolve()
    child = root / "a" / "b.txt"
    assert is_inside(child, root)
    assert is_inside(root, root)
    assert is_inside(Path(PREFIX + str(child)), root)
    assert is_inside(child, Path(PREFIX + str(root)))
    assert is_inside(Path(PREFIX + str(child)), Path(PREFIX + str(root)))


@windows_only
def test_is_inside_still_rejects_escapes(tmp_path):
    root = (tmp_path / "root").resolve()
    assert not is_inside(root.parent, root)
    assert not is_inside(root.parent / "rootless" / "x", root)
    assert not is_inside((root / ".." / "other").resolve(), root)
    assert not is_inside(Path(PREFIX + str(root.parent / "other")), root)
    # another drive and network paths never count as inside a local root
    assert not is_inside(Path("D:/elsewhere/x"), Path("C:/root"))
    assert not is_inside(Path(PREFIX + "UNC\\server\\share\\x"), Path("C:/root"))
    assert not is_inside(Path(PREFIX + "UNC\\server\\share\\x"), Path(PREFIX + "UNC\\other\\share"))
    assert str(plain_path(PREFIX + "UNC\\server\\share\\x")).startswith(PREFIX + "UNC")


def test_is_inside_on_any_platform(tmp_path):
    root = tmp_path.resolve()
    assert is_inside(root / "x", root)
    assert not is_inside(root.parent, root)
    assert not is_inside((root / ".." / "y").resolve(), root)


def test_safe_resolve_path_rejects_traversal(tmp_path):
    with pytest.raises(InvalidPathOrIdentifierError):
        safe_resolve_path(tmp_path, "../outside.txt")
    with pytest.raises(InvalidPathOrIdentifierError):
        safe_resolve_path(tmp_path, "a/../../outside.txt")


@windows_only
def test_safe_resolve_path_accepts_extended_form(tmp_path, monkeypatch):
    prefixed_resolve(monkeypatch, "inner.txt")
    found = safe_resolve_path(tmp_path, "inner.txt")
    assert found.name == "inner.txt"


@windows_only
def test_source_path_accepts_extended_form_and_rejects_traversal(tmp_path, monkeypatch):
    service = ProjectService(ProjectStore(DatabaseManager(tmp_path / "s.sqlite")))
    proj = service.create_project("p", "P", str(tmp_path / "product"))
    src = tmp_path / "source"
    src.mkdir()
    (src / "doc.md").write_text("x", encoding="utf-8")
    service.add_source(proj.id, "docs", "Docs", str(src))
    with pytest.raises(PermissionError):
        service.resolve_source_path(proj.id, "docs", "../outside.md")
    prefixed_resolve(monkeypatch, "doc.md")
    assert service.resolve_source_path(proj.id, "docs", "doc.md").endswith("/doc.md")


@windows_only
def test_create_document_accepts_extended_form(tmp_path, monkeypatch):
    root = tmp_path / "product"
    client = owner_client(create_app(tmp_path / "state.db"))
    try:
        created = client.post("/api/projects", json={
            "id": "pfx", "name": "Prefix", "root_path": str(root), "kits": []})
        assert created.status_code == 201, created.text
        bad = client.post("/api/projects/pfx/documents", json={"path": "../escape", "content": "x"})
        assert bad.status_code == 403
        prefixed_resolve(monkeypatch, "note.md")
        ok = client.post("/api/projects/pfx/documents", json={"path": "note", "content": "x"})
        assert ok.status_code == 201, ok.text
        assert (root / "note.md").is_file()
    finally:
        client.close()


@windows_only
def test_tool_cwd_accepts_extended_form_and_rejects_outside(tmp_path, monkeypatch):
    tools = ToolDiscoveryService()
    if tools.get_tool("python") is None or not tools.get_tool("python").is_available:
        pytest.fail("the python tool must be discoverable in the test environment")
    project = tmp_path / "work"
    project.mkdir()
    outside = tools.execute_tool("python", ["-c", "print(1)"], cwd=str(tmp_path), project_root=str(project))
    assert outside.is_success is False and "выходит за пределы" in outside.stderr
    prefixed_resolve(monkeypatch, "work")
    inside = tools.execute_tool("python", ["-c", "print(1)"], cwd=str(project), project_root=str(project))
    assert "выходит за пределы" not in inside.stderr


@windows_only
def test_one_file_has_one_lock_in_both_forms_of_its_path(tmp_path, monkeypatch):
    """While a file is being created, one writer may see its extended form: with a lock of its own it would write
    between the reading and the writing of another one."""
    path = tmp_path / "notes.json"
    names = []
    real = os.open
    monkeypatch.setattr(safe_io.os, "open", lambda name, *rest, **more: names.append(str(name)) or real(name, *rest, **more))
    with safe_io._exclusive_file_lock(path):
        pass
    prefixed_resolve(monkeypatch, "notes.json")
    with safe_io._exclusive_file_lock(path):
        pass
    locks = [n for n in names if n.endswith(".lock")]
    assert len(locks) == 2 and locks[0] == locks[1]


WRITER = """
import json, sys
from pathlib import Path
from buildbible.storage.safe_io import update_json_file
path, me = Path(sys.argv[1]), sys.argv[2]
for n in range(20):
    update_json_file(path, lambda raw: json.loads(raw) if raw else {}, lambda kept: kept.update({f"{me}-{n}": n}))
"""


def test_two_programs_that_write_one_new_file_lose_nothing(tmp_path):
    path = tmp_path / "new" / "store.json"
    writers = [subprocess.Popen([sys.executable, "-c", WRITER, str(path), str(k)], stderr=subprocess.PIPE, text=True) for k in range(3)]
    errors = [w.communicate(timeout=120)[1] for w in writers]
    assert [w.returncode for w in writers] == [0, 0, 0], errors
    assert len(json.loads(path.read_text(encoding="utf-8"))) == 60


def test_threads_that_make_one_new_file_lose_nothing(tmp_path):
    for attempt in range(6):
        path = tmp_path / str(attempt) / "store.json"
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda n: safe_io.update_json_file(
                path, lambda raw: json.loads(raw) if raw else {}, lambda kept: kept.update({str(n): n})), range(16)))
        assert len(json.loads(path.read_text(encoding="utf-8"))) == 16


def test_a_document_that_does_not_read_or_change_stays_as_it_was(tmp_path):
    path = tmp_path / "store.json"
    path.write_bytes(b"{broken")

    def read(raw):
        try:
            return json.loads(raw)
        except ValueError:
            raise ValueError("повреждён") from None

    with pytest.raises(ValueError, match="повреждён"):
        safe_io.update_json_file(path, read, lambda kept: kept.update(a=1))
    assert path.read_bytes() == b"{broken"
    path.write_bytes(b'{"a": 1}')

    def change(kept):
        kept["a"] = 2
        raise ValueError("передумал")

    with pytest.raises(ValueError, match="передумал"):
        safe_io.update_json_file(path, read, change)
    assert path.read_bytes() == b'{"a": 1}'
    assert safe_io.update_json_file(path, read, lambda kept: kept.pop("a")) == 1
    assert json.loads(path.read_bytes()) == {} and safe_io.read_settled(tmp_path / "none.json") is None
