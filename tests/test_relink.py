"""D.4: "the project moved" — the owner moved the folder, BuildBible finds it again.

All folders are made up in a temporary directory; git repositories are real ones.
"""
import hashlib
import json
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from buildbible import cli
from buildbible.onboarding import changes as ch
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.brief import build_brief
from buildbible.onboarding.relink import relink
from buildbible.server.app import create_app
from conftest import owner_client

ORIGIN = "https://example.invalid/team/part.git"


def _git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
                   cwd=cwd, check=True, capture_output=True)


def _product(folder, origin=ORIGIN, text="reference\n"):
    folder.mkdir(parents=True)
    (folder / "TASKS.md").write_text("- [ ] **T1 Check the part.**\n", encoding="utf-8")
    (folder / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (folder / "part.txt").write_text(text, encoding="utf-8")
    _git(folder, "init", "-q")
    if origin:
        _git(folder, "remote", "add", "origin", origin)
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", "start")
    return folder


def _hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and ".git" not in p.relative_to(root).parts}


@pytest.fixture
def world(tmp_path):
    db = tmp_path / "state" / "buildbible.db"
    product = _product(tmp_path / "shelf" / "part")
    adopt_project(product, tmp_path / "bb" / "part", project_id="part", db_path=db)
    return tmp_path, db, product


def _move(tmp_path, product, name="moved"):
    target = tmp_path / "elsewhere" / name
    target.parent.mkdir(exist_ok=True)
    shutil.move(str(product), str(target))
    return target


def _product_path(db, pid="part"):
    from buildbible.services.project_service import ProjectService
    from buildbible.storage.db import DatabaseManager
    from buildbible.storage.project_store import ProjectStore
    project = ProjectService(ProjectStore(DatabaseManager(db))).get_project(pid)
    return next(s for s in project.sources if s.source_id == "product")


def test_moved_project_is_found_with_nothing_lost(world):
    tmp_path, db, product = world
    companion = tmp_path / "bb" / "part"
    ch.record_owner_event(companion, "note", "T1", "keep this")
    new = _move(tmp_path, product)
    before = _hashes(new)
    result = relink("part", new, db_path=db)
    assert result["new"].endswith("elsewhere/moved") and "общий коммит" in result["verified"]
    source = _product_path(db)
    assert source.uri_or_path == result["new"] and source.checkouts[0].local_path == result["new"]
    assert build_brief(companion)["queue"]["items"][0]["id"] == "T1"  # the brief reads the new folder
    events = ch.read_events(companion)
    moved = [e for e in events if e["kind"] == "product_moved"]
    assert len(moved) == 1 and moved[0]["old"].endswith("shelf/part") and moved[0]["new"] == result["new"]
    assert any(e["kind"] == "note" for e in events)  # the journal stays
    assert "проект переехал" in ch.render_changes(moved, "agent")
    assert _hashes(new) == before  # the product is untouched


def test_other_origin_is_refused(world):
    tmp_path, db, product = world
    other = _product(tmp_path / "other" / "part", origin="https://example.com/someone/else.git")
    with pytest.raises(ValueError, match="другой origin"):
        relink("part", other, db_path=db)
    assert _product_path(db).uri_or_path.endswith("shelf/part")


def test_no_common_commit_is_refused(world):
    tmp_path, db, product = world
    stranger = _product(tmp_path / "other" / "part", text="different\n")  # same origin, own history
    with pytest.raises(ValueError, match="нет общего коммита"):
        relink("part", stranger, db_path=db)


def test_folder_without_git_needs_confirmation(tmp_path):
    db = tmp_path / "state/buildbible.db"
    product = tmp_path / "original"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Check the part.**\n", encoding="utf-8")
    adopt_project(product, tmp_path / "companion", project_id="part", db_path=db)
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "TASKS.md").write_text("- [ ] **T1 Check the part.**\n", encoding="utf-8")
    with pytest.raises(ValueError, match="без git — подтвердите"):
        relink("part", plain, db_path=db)
    assert relink("part", plain, confirm_no_git=True, db_path=db)["verified"].startswith("по подтверждению")


def test_other_refusals(world):
    tmp_path, db, product = world
    with pytest.raises(ValueError, match="не найдена"):
        relink("part", tmp_path / "nowhere", db_path=db)
    with pytest.raises(ValueError, match="та же папка"):
        relink("part", product, db_path=db)
    with pytest.raises(ValueError, match="не найден"):
        relink("missing", product, db_path=db)
    with pytest.raises(ValueError, match="друг в друге"):
        relink("part", tmp_path / "bb", db_path=db)


def test_http_owner_only_and_422(world):
    tmp_path, db, product = world
    app = create_app(db_path=db)
    new = _move(tmp_path, product)
    body = {"folder": str(new)}
    assert TestClient(app).post("/api/connected/part/relink", json=body).status_code in (401, 403)
    client = owner_client(app)
    other = _product(tmp_path / "other" / "part", origin="https://example.com/someone/else.git")
    refused = client.post("/api/connected/part/relink", json={"folder": str(other)})
    assert refused.status_code == 422 and "другой origin" in refused.json()["detail"]
    assert client.post("/api/connected/part/relink", json={"folder": str(new), "extra": 1}).status_code == 422
    assert client.post("/api/connected/nope/relink", json=body).status_code == 404
    done = client.post("/api/connected/part/relink", json=body)
    assert done.status_code == 200 and done.json()["new"].endswith("elsewhere/moved")
    overview = client.get("/api/connected/part").json()
    assert overview["brief"]["project"]["product"].replace("\\", "/").endswith("elsewhere/moved")
    assert overview["kind_labels"]["product_moved"]


def test_cli_success_and_refusal(world, monkeypatch, capsys):
    tmp_path, db, product = world
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(db.parent))
    other = _product(tmp_path / "other" / "part", origin="https://example.com/someone/else.git")
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["relink", "part", str(other)])
    assert exit_info.value.code == 2 and "другой origin" in capsys.readouterr().err
    new = _move(tmp_path, product)
    assert cli.main(["relink", "part", str(new)]) == 0
    assert json.loads(capsys.readouterr().out)["new"].endswith("elsewhere/moved")
    assert _product_path(db).uri_or_path.endswith("elsewhere/moved")
