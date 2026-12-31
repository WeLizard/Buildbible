"""P.1: components a project carries, found by data-driven signals.

The detectors are data (``catalog/detectors.json``); the matcher names no program.
"""
import hashlib
import json
from pathlib import Path

import pytest

from buildbible.onboarding import observe_project
from buildbible.onboarding.detect import BUILTIN, detect, load_detectors
from buildbible.onboarding.observe import _walk
from buildbible.tracks.service import ProductionTracks


def _write(root: Path, rel: str, text: str = "") -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _ids(root: Path, detectors=None):
    return {c["id"]: c for c in detect(_walk(root), detectors)}


def _catalog(tmp_path: Path, detectors) -> Path:
    path = tmp_path / "extra.json"
    path.write_text(json.dumps({"detectors": detectors}), encoding="utf-8")
    return path


def test_every_signal_kind_finds_a_component_with_proof(tmp_path):
    root = tmp_path / "p"
    _write(root, "firmware/platformio.ini", "[env:esp32]\nboard = x\n")
    _write(root, "bot/main.py", "import os\nfrom aiogram import Bot\n")
    _write(root, "ui/package.json", json.dumps({"dependencies": {"react": "18"}}))
    found = _ids(root)

    pio = found["firmware.platformio"]
    assert pio["strong"] and pio["evidence"][0]["path"] == "firmware/platformio.ini", "a file signal at any depth"
    bot = found["software.telegram-bot"]
    assert bot["evidence"][0] == {"path": "bot/main.py", "line": 2, "signal": 0}, "contains gives the line"
    assert found["software.web-frontend"]["evidence"][0]["path"] == "ui/package.json", "json_key"
    assert "firmware" in pio["suggests_tracks"] and pio["needs"]


def test_weak_and_strong_signals_differ_and_strong_come_first(tmp_path):
    root = tmp_path / "p"
    _write(root, "models/part.stl", "solid x")
    _write(root, "out/part.gcode", "G28\n")
    comps = detect(_walk(root))
    by_id = {c["id"]: c for c in comps}
    assert by_id["print.gcode"]["strong"] and not by_id["print.mesh-models"]["strong"]
    assert [c["strong"] for c in comps] == sorted((c["strong"] for c in comps), reverse=True)


def test_nothing_is_guessed_from_names_and_skipped_folders_are_not_read(tmp_path):
    root = tmp_path / "p"
    _write(root, "platformio_notes.md", "мы когда-нибудь возьмём platformio")  # a word, not a signal
    _write(root, "node_modules/x/platformio.ini", "[env:x]")                 # skipped folder
    _write(root, ".venv/lib/a.py", "from fastapi import FastAPI")
    assert _ids(root) == {}


def test_evidence_is_capped_and_unique(tmp_path):
    root = tmp_path / "p"
    for n in range(9):
        _write(root, f"parts/p{n}.SLDPRT", "x")
    ev = _ids(root)["cad.solidworks-models"]["evidence"]
    assert len(ev) == 5 and len({e["path"] for e in ev}) == 5


@pytest.mark.parametrize("bad, message", [
    ({"id": "Bad Id", "title": "x", "signals": [{"file": "a"}]}, "bad detector id"),
    ({"id": "a.b", "title": "", "signals": [{"file": "a"}]}, "no title"),
    ({"id": "a.b", "title": "x", "signals": []}, "no signals"),
    ({"id": "a.b", "title": "x", "signals": [{"file": "a", "contains": {"glob": "a", "regex": "b"}}]}, "exactly one"),
    ({"id": "a.b", "title": "x", "signals": [{"contains": {"glob": "*.py", "regex": "("}}]}, "signal 0"),
    ({"id": "a.b", "title": "x", "signals": [{"file": "../outside"}]}, "Bad glob"),
    ({"id": "a.b", "title": "x", "signals": [{"file": "a"}], "needs": "one"}, "needs"),
    ({"id": "a.b", "title": "x", "signals": [{"file": "a"}], "checks": [{"title": "t", "argv": "run all"}]}, "argv"),
    ({"id": "a.b", "title": "x", "signals": [{"file": "a"}], "checks": [{"title": "t", "argv": ["x"], "on_signal": 3}]},
     "on_signal"),
])
def test_a_broken_detector_says_what_is_wrong(tmp_path, bad, message):
    with pytest.raises(ValueError, match=message):
        load_detectors([_catalog(tmp_path, [bad])])


def test_a_component_suggests_its_check_for_the_folder_it_was_found_in(tmp_path):
    """The check comes from data; the folder is passed as ./folder, so a folder named like an option stays a path."""
    from buildbible.onboarding.adopt import adopt_project
    from buildbible.onboarding.checks import listing
    root = tmp_path / "p"
    _write(root, "addon/blender_manifest.toml", 'schema_version = "1.0.0"\n')
    _write(root, "--evil/blender_manifest.toml", 'schema_version = "1.0.0"\n')
    found = _ids(root)["plugin.blender-addon"]
    argvs = sorted(c["argv"][-1] for c in found["checks"])
    assert argvs == ["./--evil", "./addon"] and found["strong"]
    companion = tmp_path / "c"
    adopt_project(root, companion, db_path=tmp_path / "state" / "bb.db")
    proposed = {c["argv"][-1]: c for c in listing(companion)["proposed"]}
    assert proposed["./addon"]["source"] == "addon/blender_manifest.toml"
    assert not proposed["./addon"]["approved"], "a proposal, the owner approves it"
    report = json.loads((companion / "onboarding" / "observe.json").read_text(encoding="utf-8"))
    pipeline = next(q for q in report["owner_questions"] if q["topic"] == "pipeline")
    assert "Не найдено" not in pipeline["question"] and any("./addon" in o for o in pipeline["options"])


def test_extra_detectors_add_but_never_silently_override(tmp_path):
    extra = _catalog(tmp_path, [{"id": "custom.thing", "title": "Своё", "signals": [{"file": "*.thing", "strong": True}]}])
    detectors = load_detectors([extra])
    root = tmp_path / "p"
    _write(root, "a.thing")
    assert "custom.thing" in _ids(root, detectors)
    clash = _catalog(tmp_path, [{"id": "firmware.platformio", "title": "x", "signals": [{"file": "y"}]}])
    with pytest.raises(ValueError, match="repeated"):
        load_detectors([clash])


def test_builtin_data_is_valid_and_points_to_existing_rails():
    detectors = load_detectors()
    assert len(detectors) >= 30
    rails = {t["id"] for t in ProductionTracks().list_tracks()}
    unknown = {(d["id"], t) for d in detectors for t in d["suggests_tracks"] if t not in rails}
    assert not unknown, f"detectors suggest rails that do not exist: {sorted(unknown)}"
    assert json.loads(BUILTIN.read_text(encoding="utf-8"))["schema"] == "buildbible.detectors/1"


def test_observe_reports_components_read_only_and_the_brief_shows_them(tmp_path):
    from buildbible.onboarding.adopt import adopt_project
    from buildbible.onboarding.brief import build_brief, render_compact
    root = tmp_path / "stand"
    _write(root, "TASKS.md", "- [ ] **T1 Стенд.**\n")
    _write(root, "platformio.ini", "[env:esp32]\n")
    _write(root, "src/main.cpp", "void setup(){}\n")
    before = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}

    report = observe_project(root)
    assert [c["id"] for c in report["components"]] == ["firmware.platformio"]
    assert report["read_only"]["unchanged"]

    adopt_project(root, tmp_path / "stand-bb", db_path=tmp_path / "bb.db")
    assert "COMP firmware.platformio*" in render_compact(build_brief(tmp_path / "stand-bb"))
    after = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
    assert before == after, "nothing is written into the product"


def test_drawing_standard_signal_ignores_prose_but_sees_drawing_files(tmp_path):
    _write(tmp_path, "docs/plan.md", "Оформление по ЕСКД, ГОСТ 2.104.\n")
    assert "cad.eskd-documents" not in _ids(tmp_path)
    _write(tmp_path, "drawings/part.cdw", "x")
    assert "cad.eskd-documents" in _ids(tmp_path)
