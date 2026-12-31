"""Readable names for outputs/evidence (direction data) and the evidence kind of a hand-in."""
import asyncio
import json

import pytest

from buildbible.onboarding import changes, route, work
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.route import route_state, set_route, stage_target
from buildbible.server.app import create_app
from buildbible.tracks.service import ProductionTracks
from conftest import owner_client
from test_mcp_server import _session_run, _text
from test_route_studio import _product, _stage


def _track(stages=None, **extra):
    return {"schema_version": "bb.track/1", "id": "own", "title": "Own", **extra,
            "stages": stages or [{"id": "one", "title": "One", "outputs": ["note"],
                                  "evidence_types": ["doc", "photo"], "terminal": True}]}


def _load(tmp_path, data):
    (tmp_path / "own.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return ProductionTracks(tmp_path)


def test_labels_must_name_ids_used_by_the_stages(tmp_path):
    with pytest.raises(ValueError, match="evidence_labels.*unknown"):
        _load(tmp_path, _track(evidence_labels={"ghost": "Призрак"}))
    with pytest.raises(ValueError, match="output_labels.*unknown"):
        _load(tmp_path, _track(output_labels={"ghost": "Призрак"}))
    with pytest.raises(ValueError, match="empty label"):
        _load(tmp_path, _track(evidence_labels={"doc": "  "}))


def test_plan_carries_the_labels_of_each_stage(tmp_path):
    tracks = _load(tmp_path, _track(evidence_labels={"doc": "Документ"}, output_labels={"note": "Заметка"}))
    stage = tracks.preview("Цель", ["own"])["stages"][0]
    assert stage["evidence_labels"] == {"doc": "Документ"} and stage["output_labels"] == {"note": "Заметка"}


def test_every_bundled_direction_names_all_its_ids():
    tracks = ProductionTracks()
    for item in tracks.list_tracks():
        for stage in tracks.preview("Цель", [item["id"]])["stages"]:
            assert set(stage["evidence_labels"]) == set(stage["evidence_types"]), stage["id"]
            assert set(stage["output_labels"]) == set(stage["outputs"]), stage["id"]
            assert all(v.strip() and v != k for k, v in {**stage["evidence_labels"], **stage["output_labels"]}.items())


def _own_route(tmp_path, monkeypatch):
    monkeypatch.delenv("BUILDBIBLE_TRACKS_DIR", raising=False)
    product = _product(tmp_path)
    companion = tmp_path / "companion"
    pid = adopt_project(product, companion, db_path=tmp_path / "bb.db")["project_id"]
    set_route(companion, "owner", "Работа", ["software"])
    return companion, pid


def test_a_named_kind_closes_the_gap_and_no_kind_does_not(tmp_path, monkeypatch):
    companion, _ = _own_route(tmp_path, monkeypatch)
    target = stage_target("software:goal")
    stage = route_state(companion)["stages"][0]
    assert stage["id"] == "software:goal" and stage["missing_evidence_types"] == ["owner_decision"]
    assert stage["evidence_labels"]["owner_decision"] == "Решение владельца"
    work.record_manual_work(companion, target, "evidence", "Без вида")
    assert route_state(companion)["stages"][0]["missing_evidence_types"] == ["owner_decision"]
    work.record_manual_work(companion, target, "evidence", "Решили вместе", evidence_type="owner_decision")
    row = route_state(companion)["stages"][0]
    assert row["missing_evidence_types"] == [] and row["present_evidence_types"] == ["owner_decision"]
    # A statement is not a test: the verdict still has no passed checks.
    route.submit_stage(companion, "owner", "software:goal", "Сдаю")
    assert route_state(companion)["stages"][0]["work"]["verdict"] != "checks_passed"


def test_submit_with_a_kind_counts_and_a_foreign_kind_is_refused(tmp_path, monkeypatch):
    companion, _ = _own_route(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="не предусмотрен"):
        route.submit_stage(companion, "owner", "software:goal", "x", evidence_type="code_diff")
    with pytest.raises(ValueError, match="не предусмотрен"):
        route.submit_stage(companion, "owner", "software:goal", "x", evidence_type="Bad Kind!")
    with pytest.raises(ValueError, match="Некорректный"):
        work.record_manual_work(companion, stage_target("software:goal"), "evidence", "x",
                                evidence_type="Bad Kind!")
    route.submit_stage(companion, "owner", "software:goal", "Готово", evidence_type="owner_decision")
    row = route_state(companion)["stages"][0]
    assert row["present_evidence_types"] == ["owner_decision"] and row["work"]["verdict"] == "not_checked"


def test_http_passes_the_kind_and_checks_it(tmp_path, monkeypatch):
    companion, pid = _own_route(tmp_path, monkeypatch)
    client = owner_client(create_app(tmp_path / "bb.db"))
    manual = f"/api/connected/{pid}/manual-work"
    target = stage_target("software:goal")
    bad = client.post(manual, json={"action": "evidence", "task": target, "text": "x", "evidence_type": "code_diff"})
    assert bad.status_code == 422
    plain = client.post(manual, json={"action": "evidence", "task": "T1", "text": "x", "evidence_type": "owner_decision"})
    assert plain.status_code == 422
    ok = client.post(manual, json={"action": "evidence", "task": target, "text": "Решили",
                                   "evidence_type": "owner_decision"})
    assert ok.status_code == 201 and ok.json()["evidence_type"] == "owner_decision"
    view = client.get(f"/api/connected/{pid}/route").json()
    assert _stage(view, "software:goal")["missing_evidence_types"] == []
    refused = client.post(f"/api/connected/{pid}/route/stages/software:goal/submit",
                          json={"text": "x", "evidence_type": "nope_kind"})
    assert refused.status_code == 422
    done = client.post(f"/api/connected/{pid}/route/stages/software:goal/submit",
                       json={"text": "Цель", "evidence_type": "owner_decision"})
    assert done.status_code == 201 and done.json()["evidence_type"] == "owner_decision"


def test_mcp_submit_takes_the_kind_and_route_shows_names(tmp_path, monkeypatch):
    companion, _ = _own_route(tmp_path, monkeypatch)

    async def steps(session):
        shown = _text(await session.call_tool("project_route", {}))
        bad = await session.call_tool("submit_stage", {"stage": "software:goal", "summary": "x",
                                                       "evidence_type": "code_diff"})
        done = _text(await session.call_tool("submit_stage", {"stage": "software:goal", "summary": "Цель",
                                                              "evidence_type": "owner_decision"}))
        return shown, bad, done

    shown, bad, done = asyncio.run(_session_run(companion, steps))
    assert "Решение владельца (owner_decision)" in shown
    assert getattr(bad, "is_error", getattr(bad, "isError", None)) is True
    assert done.startswith("software:goal: сдано")
    assert route_state(companion)["stages"][0]["present_evidence_types"] == ["owner_decision"]
    assert changes.read_events(companion)[-1]["evidence_type"] == "owner_decision"
