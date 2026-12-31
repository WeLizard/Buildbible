"""Series are a view over the files. Agent help never approves or renames a take."""
import asyncio
import json
import os
import sqlite3

import pytest

from buildbible.extensions.workbench import review_board as board, review_guide as guide
from buildbible.onboarding import machine_lock, mcp_server


@pytest.fixture
def series(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(machine_lock, "state_dir", lambda: state)
    root, comp = tmp_path / "product", tmp_path / "comp"
    (comp / ".buildbible").mkdir(parents=True)
    (comp / ".buildbible/project.json").write_text(json.dumps({
        "root_path": str(comp), "id": "test", "sources": [{"source_id": "product", "project_id": "test",
                                                          "uri_or_path": str(root), "is_private": False}]
    }), encoding="utf-8")
    with sqlite3.connect(state / "buildbible.db") as db:
        db.execute("CREATE TABLE projects_index(project_id TEXT, root_path TEXT)")
        db.execute("INSERT INTO projects_index VALUES ('test', ?)", (str(comp),))
    for directory in ("docs", "initial", "mocap", "rig", "play"):
        (root / directory).mkdir(parents=True)
    (root / guide.GUIDE).write_text(json.dumps({
        "stages": ["Source", "Capture", "Rig", "Game"],
        "tracks": [{"prefix": "a", "title": "Actor", "folders": [["initial"], ["mocap"], ["rig"], ["play"]]}]
    }), encoding="utf-8")
    for n, directory in enumerate(("initial", "mocap")):
        path = root / directory / "a01_action.mp4"
        path.write_bytes(b"fixture")
        os.utime(path, (1000 + n, 1000 + n))
    return state, root, comp


def test_read_only_series_and_owner_labels(series):
    state, _, _ = series
    base = {"product:initial/a01_action.mp4": {"series": "Author", "title": "Start"}}
    view = guide.grouped_info(state, "test", base)
    assert view["product:mocap/a01_action.mp4"]["series"] == "Author"
    assert len(base) == 1
    assert guide.grouped_info(state, "other", {}) == {}
    assert not (state / "workbench").exists()
    mixed = {**base, "product:mocap/a01_action.mp4": {"series": "Other"}}
    assert guide.grouped_info(state, "test", mixed) == mixed


def test_bound_help_stops_at_missing_review_or_new_revision(series):
    state, root, comp = series
    path = state / "workbench/review_verdicts/test.json"
    path.parent.mkdir(parents=True)
    records = {f"product:{folder}/a01_action.mp4": {"verdict": "like", "updated_at": f"1970-01-01T00:16:4{i}+00:00"}
               for i, folder in enumerate(("initial", "mocap"))}
    path.write_text(json.dumps(records), encoding="utf-8")
    saved = path.read_bytes()
    assert "для показа — Rig" in guide.review_help(comp, state, "A01")
    other = root / "mocap/a01_fix.mp4"
    other.write_bytes(b"new")
    assert "итерация — Capture" in guide.review_help(comp, state, "a01")
    os.utime(root / "initial/a01_action.mp4", None)
    assert "итерация — Source" in guide.review_help(comp, state, "a01")
    assert path.read_bytes() == saved
    assert guide.project(state, "test", root) is None
    with pytest.raises(ValueError):
        guide.review_help(comp, state, "../a01")
    config = root / guide.GUIDE
    config.write_text(config.read_text(encoding="utf-8").replace("mocap", "../mocap"), encoding="utf-8")
    response = board._run_action("list_verdicts", {"project_id": "test"}, state)
    assert response["guide_error"] and not response["media_info_error"] and response["verdicts"]
    assert path.read_bytes() == saved


def test_mcp_help_is_read_only_and_tied_to_companion(series):
    state, _, comp = series

    async def run():
        server = mcp_server.build_server(comp, "test")
        tools = {t.name: t for t in await server.list_tools()}
        schema = tools["review_help"].model_dump(by_alias=True)["inputSchema"]
        assert set(schema["properties"]) == {"code"}
        result = await server.call_tool("review_help", {"code": "a01"})
        assert "initial/a01_action.mp4" in str(result) and "итерация — Source" in str(result)
        assert not (state / "workbench").exists()

    asyncio.run(run())

def test_all_revisions_need_review_and_owner_can_clarify(series):
    from datetime import date
    state, root, comp = series
    older, newer = (1000, "old"), (1010, "new")
    decisions = {"new": {"verdict": "like", "updated_at": "1970-01-01T00:17:00+00:00"}}

    def check(since=None):
        return guide.step_status("Capture", [older, newer], decisions, 0, since)

    assert "old" in check()
    decisions["old"] = {"verdict": "rework", "updated_at": "1970-01-01T00:16:49+00:00"}
    assert check() == ""
    assert "1970-01-02" in check(date(1970, 1, 2))
    decisions["old"]["updated_at"] = "1970-01-01T00:16:51+00:00"
    assert "порядок" in check()
    config = root / guide.GUIDE
    data = json.loads(config.read_text(encoding="utf-8"))
    data["tracks"][0]["review_since"] = {"Capture": "1970-01-02"}
    config.write_text(json.dumps(data), encoding="utf-8")
    assert guide.load(root).tracks[0].review_since["Capture"] == date(1970, 1, 2)
    assert guide.grouped_info(state, "test", {}, {"roots": {"product": {"skip": ["mocap"]}}}) == {}
    assert guide.project(state, "test", comp.parent / "other") is None


def test_help_explains_alternate_and_hidden_paths(series):
    state, root, comp = series
    config = root / guide.GUIDE
    data = json.loads(config.read_text(encoding="utf-8"))
    data["tracks"][0]["folders"][0].append("rework")
    config.write_text(json.dumps(data), encoding="utf-8")
    assert "rework" in guide.review_help(comp, state, "a01")
    path = state / "workbench/review_board_settings/test.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"roots": {"product": {"skip": ["mocap", "rework"]}}}), encoding="utf-8")
    for code in ("", "a01"):
        help_text = guide.review_help(comp, state, code)
        assert "папка скрыта" in help_text
        assert "rework" not in help_text and "mocap/" not in help_text


def test_a_mark_made_right_after_the_file_is_not_older_than_it(tmp_path):
    """The time of a mark used to be cut to a whole second: one made in the second the file was written read as a word about an older file."""
    file = tmp_path / "take.mp4"
    for _ in range(20):
        file.write_bytes(b"x")
        assert not guide.outdated({"verdict": "like", "updated_at": board._now_iso()}, file.stat().st_mtime)
