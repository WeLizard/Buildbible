"""File signals can suggest a position; they never change an approved route."""
import hashlib
import json
from pathlib import Path

import pytest

from buildbible.onboarding import detect as signals
from buildbible.onboarding.observe import Walk, _walk
from buildbible.signals import validate_signals
from buildbible.tracks.service import ProductionTracks, StageSpec


def _stage(**fields):
    return StageSpec(id="review", title="Review", evidence_types=["owner_decision"], **fields)


def _write(root, name, text=""):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def test_optional_hints_do_not_change_the_route_plan():
    assert _stage().passed_hints == []
    tracks = ProductionTracks()
    before = tracks.preview("A testable result", ["software"])
    stage = tracks._tracks["software"].stages[0]
    stage.passed_hints = [{"file": "a.new-format"}]
    assert tracks.preview("A testable result", ["software"]) == before
    assert all("passed_hints" not in row for row in before["stages"])
    assert before["status"] == "preview" and before["owner_approved"] is False


@pytest.mark.parametrize("hints", [
    "file.txt", [{"shell": "do not run"}], [{"file": "../private"}],
    [{"file": "/private"}], [{"file": 7}], [{"file": ""}],
    [{"file": "x", "strong": "false"}], [{"file": "x", "extra": True}],
    [{"file": "x", "contains": {"glob": "x", "regex": "x"}}],
    [{"contains": {"glob": "x", "regex": "("}}],
    [{"contains": {"glob": "x", "regex": 1}}],
    [{"contains": {"glob": "x", "regex": "x", "command": "no"}}],
    [{"json_key": {"file": "*.json", "key": ""}}],
    [{"json_key": {"file": "*.json", "key": "a..b"}}],
    [{"json_key": {"file": "*.json", "key": "a", "extra": 1}}],
    [None], [{"file": "x"}] * 65,
])
def test_hint_schema_rejects_malformed_or_executable_data(hints):
    with pytest.raises(ValueError):
        _stage(passed_hints=hints)


def test_signals_share_the_detector_rules_and_read_only_proof(tmp_path):
    root = tmp_path / "product"
    _write(root, "parts/unit.sample")
    _write(root, "checks/check.txt", "header\nREADY\n")
    _write(root, "meta.json", json.dumps({"settings": {"ready": False}}))
    data = [{"file": "*.sample", "strong": True},
            {"contains": {"glob": "checks/*.txt", "regex": "^READY$"}},
            {"json_key": {"file": "*.json", "key": "settings.ready"}}]
    validated = _stage(passed_hints=data)
    validate_signals(validated.passed_hints)
    before = _snapshot(root)
    hits = signals.match_signals(_walk(root), validated.passed_hints)
    assert hits == [{"path": "parts/unit.sample", "signal": 0},
                    {"path": "checks/check.txt", "line": 2, "signal": 1},
                    {"path": "meta.json", "signal": 2}]
    assert _snapshot(root) == before
    assert all(set(hit) <= {"path", "line", "signal"} for hit in hits)


def test_each_signal_keeps_proof_even_if_the_first_one_matches_many_files(tmp_path):
    root = tmp_path / "product"
    for i in range(9):
        _write(root, f"many/{i}.txt")
    _write(root, "last.json", '{"ready": true}')
    hits = signals.match_signals(_walk(root), [
        {"file": "*.txt"}, {"file": "last.json"},
        {"json_key": {"file": "last.json", "key": "ready"}}])
    assert len([hit for hit in hits if hit["signal"] == 0]) == signals.MAX_EVIDENCE
    assert {hit["signal"] for hit in hits} == {0, 1, 2}
    assert [hit["path"] for hit in hits if hit["signal"] in {1, 2}] == ["last.json", "last.json"]


def test_signal_matching_does_not_follow_outside_paths(tmp_path, monkeypatch):
    root = tmp_path / "product"
    own = _write(root, "allowed.txt", "READY")
    outside = _write(tmp_path / "private", "outside.txt", "READY")
    read_text = signals._read_text
    def guarded(path):
        assert path == own
        return read_text(path)
    monkeypatch.setattr(signals, "_read_text", guarded)
    # Even a manually constructed Walk cannot turn a hint into an external read.
    hits = signals.match_signals(Walk(root=root, files=[own, outside]),
                                 [{"contains": {"glob": "*.txt", "regex": "READY"}}])
    assert hits == [{"path": "allowed.txt", "line": 1, "signal": 0}]


def test_builtin_test_hints_find_files_without_accepting_any_stage_ci_alone_is_weak(tmp_path):
    _write(tmp_path, ".github/workflows/check.yml", "name: checks\n")
    tracks = ProductionTracks()
    hints = tracks.stage_hints("software:tests")
    assert hints["passed"] and hints["weak"]
    assert not signals.match_signals(_walk(tmp_path), hints["passed"]), "a CI file alone does not say the stage is passed"
    assert {h["path"] for h in signals.match_signals(_walk(tmp_path), hints["weak"])} == {".github/workflows/check.yml"}
    _write(tmp_path, "tests/test_feature.py", "def test_feature():\n    assert True\n")
    assert {h["path"] for h in signals.match_signals(_walk(tmp_path), hints["passed"])} == {"tests/test_feature.py"}
    plan = tracks.preview("A testable result", ["software"])
    assert plan["owner_approved"] is False
    assert not any("accepted" in s or "checks_passed" in s or "hint" in " ".join(s) for s in plan["stages"])


def test_tracks_and_signals_do_not_import_onboarding():
    import buildbible.signals as neutral
    import buildbible.tracks.service as service
    for module in (neutral, service):
        lines = Path(module.__file__).read_text(encoding="utf-8").splitlines()
        assert not [l for l in lines if l.startswith(("from", "import")) and "onboarding" in l]


def test_position_step_shows_file_hints_without_choosing_for_the_owner(tmp_path):
    from test_wizard import _device, _snapshot as snap
    from buildbible.onboarding import wizard
    product, companion = _device(tmp_path)
    _write(product, "src/app.ino")
    before = snap(product)
    state = wizard.existing_step(companion, {})
    assert state["position_card"]["stages"] and state["position_said"] is False
    assert state["position"] == "firmware:firmware" and state["position_basis"] == "files", "offered, not confirmed by him"
    hints = {h["stage"]: h for h in state["hints"]}
    assert set(hints) == {"firmware:firmware"} and hints["firmware:firmware"]["weak"] is False
    assert {"platformio.ini", "src/app.ino"} <= set(hints["firmware:firmware"]["files"])
    assert state["hint_suggestion"]["stage"] == "firmware:firmware"
    assert (companion / "onboarding" / "stage_hints.json").is_file()
    assert snap(product) == before, "nothing is written into the product"
    # second call is served from the cache: no new walk
    from buildbible.onboarding import wizard as w
    calls = []
    original = w._walk
    w._walk = lambda *a, **k: calls.append(1) or original(*a, **k)
    try:
        assert wizard.existing_step(companion, {})["hints"] == state["hints"]
    finally:
        w._walk = original
    assert not calls


def test_weak_hint_alone_never_becomes_a_suggestion(tmp_path):
    from buildbible.onboarding import wizard
    root = tmp_path / "p"
    _write(root, ".github/workflows/ci.yml", "name: ci\n")
    from buildbible.onboarding.adopt import adopt_project
    companion = tmp_path / "c"
    adopt_project(root, companion, db_path=tmp_path / "s" / "bb.db")
    found = wizard.stage_hints(companion, ["software:tests"])
    assert found and found[0]["weak"] is True and found[0]["files"] == [".github/workflows/ci.yml"]
