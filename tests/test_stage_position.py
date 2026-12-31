"""An existing project: BuildBible looks at the files and says where the project is; the owner only confirms.

Hints are observations with file evidence, never a verdict: the position is the owner's word, or —
when the owner leaves it to the files — the stage they point to, marked as not confirmed.
No stage is accepted by connecting a project.
"""
import json

import pytest

from buildbible.onboarding import wizard
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.brief import route_view
from buildbible.onboarding.changes import read_events
from buildbible.onboarding.route import accept_said_stages, route_state
from buildbible.tracks.service import ProductionTracks

TRACKS = ("game", "software", "plugin", "firmware", "print", "cad", "film")


def _write(root, name, text="x\n"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _snapshot(folder):
    return sorted((str(p.relative_to(folder)), p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*"))


def _adopt(tmp_path, files):
    product = tmp_path / "product"
    product.mkdir()
    for name, text in files.items():
        _write(product, name, text)
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "state" / "bb.db")
    return product, companion


GAME = {  # an engine project: settings, a scene, a script, a model, a design document
    "ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.0.1f1\n",
    "Packages/manifest.json": '{"dependencies": {}}',
    "Assets/Scenes/Main.unity": "%YAML 1.1\n",
    "Assets/Scripts/Player.cs": "class Player {}\n",
    "Assets/Models/Hero.fbx": "model",
    "Docs/GDD.md": "# Game design\n",
}
PACKAGE = {  # a Python package with tests and CI, not yet built or released
    "README.md": "# Sample tool\n",
    "pyproject.toml": "[project]\nname = 'sample'\n",
    "src/sample/__init__.py": "VALUE = 1\n",
    "tests/test_sample.py": "def test_value():\n    assert True\n",
    ".github/workflows/ci.yml": "name: ci\non: push\n",
}
SOFTWARE = {"kind": {"option": "software"}}


@pytest.mark.parametrize("track", TRACKS)
def test_every_stage_of_every_track_says_what_it_looks_for_in_plain_words(track):
    tracks = ProductionTracks()
    for stage in tracks.preview("a project", [track])["stages"]:
        hints = tracks.stage_hints(stage["id"])
        assert hints["passed"], f"{stage['id']}: no file hints, the owner would have to guess"
        for signal in hints["passed"] + hints["weak"]:
            assert signal.get("label", "").strip(), f"{stage['id']}: {signal} has no words for the owner"
            assert not {"command", "shell", "run"} & set(signal), "a hint is data, never something to run"


def test_an_engine_game_is_placed_by_its_files(tmp_path):
    product, companion = _adopt(tmp_path, GAME)
    before = _snapshot(product)
    state = wizard.existing_step(companion, {})
    q = state["position_card"]
    assert state["answers"]["kind"] == {"option": "game"}
    assert q["by_files"] is True and q["suggested"] == "game:asset_pipeline", "the furthest stage whose work is visible"
    assert q["text"].startswith("Мы посмотрели файлы проекта")
    stages = {s["id"]: s for s in q["stages"]}
    assert stages["game:vision"]["seen"] and stages["game:mechanic_prototype"]["seen"]
    assert not stages["game:vertical_slice"]["seen"] and not stages["game:shipping"]["seen"]
    found = {g["label"]: g["files"] for g in stages["game:mechanic_prototype"]["looked"] if g["files"]}
    assert found["сцены игры"] == ["Assets/Scenes/Main.unity"]
    missing = [g["label"] for g in stages["game:shipping"]["looked"] if not g["files"]]
    assert missing, "what was looked for and not found is said too"
    assert state["position_said"] is False and state["position_basis"] == "files", "an offer, not his word: he confirms"
    assert _snapshot(product) == before, "the product is only read"


def test_a_python_package_with_tests_is_at_its_tests(tmp_path):
    _, companion = _adopt(tmp_path, PACKAGE)
    q = wizard.existing_step(companion, SOFTWARE)["position_card"]
    assert q["suggested"] == "software:tests"
    seen = [s["id"] for s in q["stages"] if s["seen"]]
    assert seen == ["software:goal", "software:implementation", "software:tests"]
    tests = next(s for s in q["stages"] if s["id"] == "software:tests")
    by_label = {g["label"]: g for g in tests["looked"]}
    assert by_label["автотесты"]["files"] == ["tests/test_sample.py"]
    assert by_label["настройки тестов и CI"]["weak"] and by_label["настройки тестов и CI"]["files"] == [".github/workflows/ci.yml"]


def test_an_empty_folder_says_so_and_offers_the_first_stage(tmp_path):
    _, companion = _adopt(tmp_path, {})
    state = wizard.existing_step(companion, SOFTWARE)
    q = state["position_card"]
    assert state["position"] == "later", "nothing was found: nothing is marked as passed"
    assert q["by_files"] is False and q["suggested"] == "software:goal"
    assert "не нашлось" in q["text"] and not any(s["seen"] for s in q["stages"])
    assert state["hints"] == [] and state["hint_suggestion"] is None


def test_dont_know_lets_the_files_decide_and_says_it_is_not_confirmed(tmp_path):
    product, companion = _adopt(tmp_path, PACKAGE)
    before = _snapshot(product)
    state = wizard.existing_step(companion, SOFTWARE, position="auto")
    assert state["position"] == "software:tests" and state["position_basis"] == "files"
    marks = {s["id"]: s.get("basis") for s in state["assembled"]["route"]}
    assert marks["software:goal"] == "files" and marks["software:requirements"] == "inferred"
    assert marks["software:tests"] == "files" and "software:package" not in {k for k, v in marks.items() if v}
    row = next(t for t in state["trail"] if t["id"] == "position")
    assert "не подтверждено владельцем" in row["answer"] and row["found"] == ["tests/test_sample.py"]

    done = wizard.connect_existing(companion, state["given"], position="auto")
    assert done["position"] == "software:tests" and done["basis"] == "files" and done["accepted"] == []
    assert done["said"] == {"software:goal": "files", "software:requirements": "inferred",
                            "software:architecture": "inferred", "software:implementation": "files"}
    event = [e for e in read_events(companion) if e["kind"] == "route_position"][-1]
    assert event["by"] == "owner" and event["basis"] == "files" and "не подтверждал" in event["text"]
    assert event["evidence"]["software:tests"][0] == {"label": "автотесты", "files": ["tests/test_sample.py"]}
    assert not any(e["kind"] == "accept" for e in read_events(companion)), "nothing is accepted"
    assert route_state(companion)["accepted"] == []
    assert wizard.saved(companion)["position"] == "auto", "the next pass decides by the files again"

    view = route_view(companion)
    assert view["position"]["basis"] == "files"
    assert {"track_id": "software", "stage": "software:tests", "basis": "files"} in view["here"]
    said = {s["id"]: s["said_basis"] for s in view["stages"] if s["said"]}
    assert said == done["said"], "the route view says why each stage is marked"
    assert _snapshot(product) == before


def test_one_click_confirms_the_offer_and_keeps_the_files_as_the_reason(tmp_path):
    _, companion = _adopt(tmp_path, PACKAGE)
    offered = wizard.existing_step(companion, SOFTWARE)["position_card"]["suggested"]
    state = wizard.existing_step(companion, SOFTWARE, position=offered)
    assert state["position_basis"] == "owner_word"
    done = wizard.connect_existing(companion, state["given"], position=offered)
    assert done["basis"] == "owner_word"
    # Confirming the offer says nothing about a stage with no traces before it: it is marked because
    # later work is visible, not by the owner's word.
    assert done["said"]["software:goal"] == "files" and done["said"]["software:requirements"] == "inferred"
    setup = json.loads((companion / "studio" / "setup.json").read_text(encoding="utf-8"))
    assert setup["position"]["basis"] == "owner_word" and setup["position"]["said"] == done["said"]

    # Only the owner accepts; the journal keeps what each acceptance rests on.
    accepted = accept_said_stages(companion, "owner", list(done["said"]))
    assert accepted["accepted"] == list(done["said"])
    accepts = {e["target"]: e for e in read_events(companion) if e["kind"] == "accept"}
    goal, req = accepts["stage.software.goal"], accepts["stage.software.requirements"]
    assert goal["basis"] == "files" and "по файлам" in goal["text"]
    assert req["basis"] == "inferred" and "со слов владельца" not in req["text"]
    result = next(e for e in read_events(companion) if e["kind"] == "result" and e["target"] == "stage.software.goal")
    assert "README.md" in result["text"], "the result names the files it rests on"


def test_a_stage_the_owner_picks_past_the_files_marks_the_gap_by_his_word(tmp_path):
    """Past the last stage with visible work, only the owner's choice puts stages behind the project."""
    _, companion = _adopt(tmp_path, PACKAGE)
    state = wizard.existing_step(companion, SOFTWARE, position="software:release")
    marks = {s["id"]: s.get("basis") for s in state["assembled"]["route"]}
    assert marks["software:requirements"] == "inferred", "later work is visible: not his word"
    assert marks["software:tests"] == "files"
    assert marks["software:package"] == "owner_word", "nothing visible after it: he said so"


def test_examples_of_found_files_start_nearest_the_root(tmp_path):
    files = {f"docs/notes/deep/n{i}/README.md": "# n\n" for i in range(6)}
    files["README.md"] = "# Product\n"
    _, companion = _adopt(tmp_path, files)
    looks = wizard.stage_looks(companion, ["software:goal"])
    found = next(g for g in looks["software:goal"]["looked"] if g["files"])["files"]
    assert found[0] == "README.md" and len(found) == 5


def test_new_detectors_reach_a_project_connected_before_them(tmp_path):
    """Components found at connection time are looked at again when the detector data changes."""
    _, companion = _adopt(tmp_path, {"package.json": '{"dependencies": {"express": "^4"}}', "Dockerfile": "FROM node\n"})
    report_file = companion / "onboarding" / "observe.json"
    report = json.loads(report_file.read_text(encoding="utf-8"))
    report["components"] = [c for c in report["components"] if c["id"] != "software.web-service-node"]
    report["components_catalog"] = "older-catalog"
    report_file.write_text(json.dumps(report), encoding="utf-8")
    assert "software.web-service-node" in {c["id"] for c in wizard.components(companion)}
    state = wizard.existing_step(companion, SOFTWARE, position="software:goal")
    assert state["answers"].get("software_type") == {"option": "service"}, "a Node web server answers the question"


def test_studio_api_takes_dont_know(tmp_path):
    from conftest import owner_client
    from buildbible.server.app import create_app
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    product = tmp_path / "pkg"
    for name, text in PACKAGE.items():
        _write(product, name, text)
    pid = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "c")}).json()["project_id"]
    base = f"/api/connected/{pid}/wizard"
    state = client.post(f"{base}/step", json={"answers": SOFTWARE, "position": "auto"}).json()
    assert state["position"] == "software:tests" and state["position_basis"] == "files"
    assert state["position_said"] is True
