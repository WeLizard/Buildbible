"""Synthetic, read-only checks for the bin stage fact provider."""
from __future__ import annotations

import json
import os
import sqlite3
import time

from buildbible.extensions.workbench import bin_stages as stages


def _route(*, done: bool = True):
    return {"movements": [{"code": "a01", "now": {"stage": 1 if done else 0, "need": "done" if done else "review"},
                          "steps": [[
                              {"key": "product:video/old.mp4", "written": 10, "verdict": "like", "stale": False},
                              {"key": "product:video/new.mp4", "written": 20, "verdict": "like", "stale": False},
                          ]]}]}


def test_closed_route_links_only_explicitly_accepted_replacement(tmp_path, monkeypatch):
    root = tmp_path / "product"
    (root / "video").mkdir(parents=True)
    (root / "video/old.mp4").write_bytes(b"old")
    (root / "video/new.mp4").write_bytes(b"new")
    monkeypatch.setattr(stages.review_board, "_load_media_info", lambda state, pid: {})
    monkeypatch.setattr(stages.review_movements, "_movements", lambda state, pid: _route())

    result = stages.collect(tmp_path / "state", "demo", {"product": root},
                            {"product:video/old.mp4", "product:video/new.mp4"}, {})

    old = result.facts["product:video/old.mp4"]
    latest = result.facts["product:video/new.mp4"]
    assert old.role == "version" and old.closed and not old.current
    assert old.replacement == "product:video/new.mp4"
    assert old.lineage == latest.lineage == "movement:a01:stage:0"
    assert latest.current and latest.closed and not latest.replacement
    assert result.generation and not result.errors


def test_incomplete_route_never_marks_replacement_closed(tmp_path, monkeypatch):
    root = tmp_path / "product"
    (root / "video").mkdir(parents=True)
    for name in ("old", "new"):
        (root / f"video/{name}.mp4").write_bytes(name.encode())
    monkeypatch.setattr(stages.review_board, "_load_media_info", lambda state, pid: {})
    monkeypatch.setattr(stages.review_movements, "_movements", lambda state, pid: _route(done=False))

    result = stages.collect(tmp_path / "state", "demo", {"product": root},
                            {"product:video/old.mp4", "product:video/new.mp4"}, {})
    old = result.facts["product:video/old.mp4"]
    assert old.replacement == "product:video/new.mp4"
    assert not old.closed
    assert "Маршрут движения ещё не завершён" in old.blockers


def test_rejected_attempt_can_be_replaced_only_after_new_acceptance_on_closed_route():
    data = _route(done=True)
    data["movements"][0]["steps"][0][0]["verdict"] = "dislike"
    facts = {}
    stages._movement_facts(data["movements"], facts)
    rejected = facts["product:video/old.mp4"]
    assert rejected.closed and not rejected.current
    assert rejected.replacement == "product:video/new.mp4"
    assert not rejected.blockers


def test_explicit_made_from_blocks_source_and_marks_child_derived(tmp_path, monkeypatch):
    root = tmp_path / "product"
    root.mkdir()
    (root / "source.bin").write_bytes(b"source")
    (root / "render.bin").write_bytes(b"render")
    monkeypatch.setattr(stages.review_board, "_load_media_info", lambda state, pid: {
        "product:render.bin": {"made_from": "product:source.bin"}
    })
    monkeypatch.setattr(stages.review_movements, "_movements", lambda state, pid: {"movements": []})

    result = stages.collect(tmp_path / "state", "demo", {"product": root},
                            {"product:source.bin", "product:render.bin"}, {})
    assert result.facts["product:render.bin"].role == "derived"
    assert any("связанная производная" in text for text in result.facts["product:source.bin"].blockers)


def test_archived_fact_needs_trusted_manifest_and_still_requires_recheck(tmp_path, monkeypatch):
    root = tmp_path / "product"
    root.mkdir()
    (root / "replacement.mp4").write_bytes(b"replacement")
    key = "product:gone.mp4"
    monkeypatch.setattr(stages.review_board, "_load_media_info", lambda state, pid: {})
    monkeypatch.setattr(stages.review_movements, "_movements", lambda state, pid: {"movements": []})

    result = stages.collect(tmp_path / "state", "demo", {"product": root}, {key}, {}, {
        key: {"role": "version", "lineage": "movement:a01:stage:0", "closed": True,
             "replacement": "product:replacement.mp4", "modified": 10, "sha256": "a" * 64}
    })
    archived = result.facts[key]
    assert archived.role == "version" and archived.closed and not archived.current
    assert archived.replacement == "product:replacement.mp4"
    assert "Требуется заново подтвердить замену на месте" in archived.blockers


def test_archived_fact_clears_blocker_only_for_fresh_closed_same_lineage_replacement(tmp_path, monkeypatch):
    root = tmp_path / "product"
    (root / "video").mkdir(parents=True)
    (root / "video/new.mp4").write_bytes(b"new")
    os.utime(root / "video/new.mp4", (20, 20))
    monkeypatch.setattr(stages.review_board, "_load_media_info", lambda state, pid: {})
    monkeypatch.setattr(stages.review_movements, "_movements", lambda state, pid: _route())
    old_key, new_key = "product:video/old.mp4", "product:video/new.mp4"
    marks = {new_key: {"verdict": "like", "updated_at": "1970-01-01T00:00:30+00:00"}}

    result = stages.collect(tmp_path / "state", "demo", {"product": root}, {old_key, new_key}, marks, {
        old_key: {"role": "version", "lineage": "movement:a01:stage:0", "closed": True,
                  "replacement": new_key, "modified": 10, "sha256": "a" * 64}
    })

    assert result.facts[old_key].blockers == []


def test_real_guide_and_movement_loader_from_synthetic_registered_project(tmp_path):
    state, product, companion = tmp_path / "state", tmp_path / "product", tmp_path / "companion"
    state.mkdir()
    product.mkdir()
    (companion / ".buildbible").mkdir(parents=True)
    (product / "review").mkdir()
    (product / "review/c01_panel_v01.mp4").write_bytes(b"old")
    (product / "review/c01_panel_v02.mp4").write_bytes(b"new")
    os.utime(product / "review/c01_panel_v01.mp4", (1000, 1000))
    os.utime(product / "review/c01_panel_v02.mp4", (2000, 2000))
    (product / "docs").mkdir()
    (product / "docs/review-board.json").write_text(json.dumps({
        "stages": ["Review"],
        "tracks": [{"prefix": "c", "title": "CAD part", "folders": [["review"]]}]
    }), encoding="utf-8")
    (companion / ".buildbible/project.json").write_text(json.dumps({
        "root_path": str(companion), "id": "demo",
        "sources": [{"source_id": "product", "project_id": "demo", "uri_or_path": str(product), "is_private": False}]
    }), encoding="utf-8")
    with sqlite3.connect(state / "buildbible.db") as db:
        db.execute("CREATE TABLE projects_index(project_id TEXT, root_path TEXT)")
        db.execute("INSERT INTO projects_index VALUES ('demo', ?)", (str(companion),))
    verdict_file = state / "workbench/review_verdicts/demo.json"
    verdict_file.parent.mkdir(parents=True)
    verdict_file.write_text(json.dumps({
        "product:review/c01_panel_v01.mp4": {"verdict": "like", "updated_at": "1970-01-01T00:16:45+00:00"},
        "product:review/c01_panel_v02.mp4": {"verdict": "like", "updated_at": "1970-01-01T00:33:25+00:00"},
    }), encoding="utf-8")

    keys = {"product:review/c01_panel_v01.mp4", "product:review/c01_panel_v02.mp4"}
    result = stages.collect(state, "demo", {"product": product, "companion": companion}, keys, {})

    old = result.facts["product:review/c01_panel_v01.mp4"]
    new = result.facts["product:review/c01_panel_v02.mp4"]
    assert old.lineage == new.lineage == "movement:c01:stage:0"
    assert old.replacement == "product:review/c01_panel_v02.mp4"
    assert old.closed and not old.current
    assert not old.blockers
    assert new.closed and new.current
    assert not result.errors


def test_last_stage_cannot_release_an_unreviewed_previous_input():
    data = _route()
    data["movements"][0]["steps"].insert(0, [{"key": "product:source", "verdict": "rework"}])
    facts = {}
    stages._movement_facts(data["movements"], facts)
    assert not facts["product:video/old.mp4"].closed


def test_a_second_registered_source_owns_the_same_directory(tmp_path):
    from buildbible.extensions.workbench import bin_preflight

    product = tmp_path / "product"
    other = tmp_path / "other"
    (other / ".buildbible").mkdir(parents=True)
    (other / ".buildbible/project.json").write_text(json.dumps({
        "root_path": str(other), "id": "second",
        "sources": [{"source_id": "extra", "project_id": "second", "uri_or_path": str(product / "shared")}]
    }), encoding="utf-8")
    with sqlite3.connect(tmp_path / "buildbible.db") as db:
        db.execute("CREATE TABLE projects_index(project_id TEXT, root_path TEXT)")
        db.execute("INSERT INTO projects_index VALUES ('second', ?)", (str(other),))
    keys = {"product:shared/old.mp4", "product:private/old.mp4"}
    assert bin_preflight._shared_sources(tmp_path, "one", {"product": product}, keys) == {"product:shared/old.mp4"}


def test_import_made_later_needs_unchanged_filesystem_identity_and_correct_source(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from buildbible.extensions.workbench import bin_history, bin_preflight

    product, companion = tmp_path / "source", tmp_path / "companion"
    product.mkdir()
    roots = {"product": product, "companion": companion}
    file = product / "case.mp4"
    file.write_bytes(b"first")
    os.utime(file, (1000, 1000))
    time.sleep(0.05)  # the time of a file is finer than the clock of a program: a mark made at once may read as an earlier one
    now = datetime.now(timezone.utc)
    mark = {"root": "product", "path": file.name, "kind": "video", "updated_at": now.isoformat()}
    digest = bin_preflight.calc_file_sha256(file)
    copy = companion / "assets/design/revs" / digest / file.name
    copy.parent.mkdir(parents=True)
    copy.write_bytes(file.read_bytes())
    record = dict(asset="design", name=file.name, path=file.name, sha=digest, size=5,
                  at=datetime.now(timezone.utc).isoformat())

    def check(row):
        return bin_history.corroborate(roots, "product:case.mp4", mark, [row], bin_preflight._identity)[0]

    assert check(record) == digest
    assert not check({**record, "path": "another/case.mp4"})
    assert not check({**record, "name": "other.mp4"})
    assert not check({**record, "size": 6})
    assert not check({**record, "at": "bad date"})
    assert not check({**record, "at": (now + timedelta(days=1)).isoformat()})
    with monkeypatch.context() as mod:
        mod.setattr(bin_history, "_last_change_ns", lambda stream: 0)
        assert not check(record)
    file.write_bytes(b"other")
    os.utime(file, (1000, 1000))
    assert not check(record)
