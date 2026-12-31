"""End-to-end, data-only production tracks chosen by author intent."""
from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from buildbible.server.app import create_app
from buildbible.tracks.service import ProductionTracks, TrackLink, TrackSpec


def test_three_independent_author_intents_have_distinct_outcomes():
    catalog = ProductionTracks()
    summaries = {entry["id"]: entry for entry in catalog.list_tracks()}
    assert {"film", "game", "software"} <= set(summaries)

    software = catalog.preview("Делаю веб-сервис для 3D печати", ["software"])
    game = catalog.preview("Делаю приключенческую игру", ["game"])
    film = catalog.preview("Делаю анимационный фильм", ["film"])

    assert "software:tests" in {s["id"] for s in software["stages"]}
    for plan in (software, game, film):
        assert len(plan["terminal_stage_ids"]) == 1
        terminal = next(stage for stage in plan["stages"] if stage["terminal"])
        assert terminal["id"] == plan["terminal_stage_ids"][0]
        assert terminal["accepted_by"] == "owner"
        assert terminal["evidence_types"]
    assert "game:vertical_slice" in {s["id"] for s in game["stages"]}
    assert "film:storyboard" in {s["id"] for s in film["stages"]}
    assert "film:storyboard" not in {s["id"] for s in software["stages"]}
    assert software["owner_approved"] is False
    assert software["project_files_changed"] is False
    assert all(not track.skills for track in catalog._tracks.values())


def test_author_intent_is_not_guessed_from_engine_or_filename():
    catalog = ProductionTracks()
    assert catalog.suggest("Unity") == [], "A technology is not the creator's goal"
    assert catalog.suggest("AcmeHub") == [], "Brand/project name is not an intent"
    assert catalog.suggest("Я киношник")[0]["track_id"] == "film"
    assert catalog.suggest("Я разработчик")[0]["track_id"] == "software"
    assert catalog.suggest("Я геймдев")[0]["track_id"] == "game"
    proposal = catalog.suggest("Пишу веб-сервис")
    assert proposal[0]["track_id"] == "software"
    assert all(item["requires_confirmation"] for item in proposal)
    assert catalog.suggest("Делаю игровую анимацию и ролик"), "Composite goals can suggest multiple paths"


def test_hybrid_graphs_keep_separate_stage_ids_and_explicit_dependencies():
    catalog = ProductionTracks()
    preview = catalog.preview("Игровой проект с кат-сценами", ["game", "film"])
    stages = {s["id"]: s for s in preview["stages"]}
    assert len(stages) == len(preview["stages"])
    assert "game:vertical_slice" in stages
    assert "film:animatic" in stages
    assert not any(
        dependency.startswith("film:") for stage in stages.values()
        if stage["track_id"] == "game" for dependency in stage["requires"]
    )
    assert "game:vertical_slice" not in stages["film:animatic"]["requires"]

    linked = catalog.preview(
        "Игра с кат-сценами", ["game", "film"],
        links=[TrackLink(from_stage="game:vertical_slice", to_stage="film:animatic")],
    )
    graph = {s["id"]: s for s in linked["stages"]}
    assert "game:vertical_slice" in graph["film:animatic"]["requires"]
    position = {stage["id"]: pos for pos, stage in enumerate(linked["stages"])}
    assert position["game:vertical_slice"] < position["film:animatic"]
    assert linked["packs"] == ["doc_core", "code_app", "game_unity", "media_video", "media_audio"]
    assert linked["owner_approved"] is False


def test_unknown_stage_cycle_and_duplicate_paths_are_rejected():
    catalog = ProductionTracks()
    with pytest.raises(ValueError, match="Unknown production track"):
        catalog.preview("Делаю программу", ["unknown"])
    with pytest.raises(ValueError, match="distinct"):
        catalog.preview("Делаю игру", ["game", "game"])
    with pytest.raises(ValueError, match="explicit"):
        catalog.preview(" ", ["game"])
    with pytest.raises(ValueError, match="unknown stage"):
        catalog.preview(
            "Игра", ["game", "film"],
            links=[TrackLink(from_stage="game:no_such_stage", to_stage="film:animatic")],
        )
    with pytest.raises(ValueError, match="Cycle"):
        catalog.preview("Игра и фильм", ["game", "film"], links=[
            TrackLink(from_stage="game:vision", to_stage="film:concept"),
            TrackLink(from_stage="film:concept", to_stage="game:vision"),
        ])


def test_external_manifest_must_be_data_only_and_acyclic(tmp_path):
    basic = {
        "schema_version": "bb.track/1", "id": "custom", "title": "Custom",
        "stages": [
            {"id": "first", "title": "First", "requires": ["second"], "evidence_types": ["manual_check"]},
            {"id": "second", "title": "Second", "requires": ["first"], "evidence_types": ["owner_acceptance"], "terminal": True},
        ],
    }
    file = tmp_path / "custom.json"
    file.write_text(json.dumps(basic), encoding="utf-8")
    with pytest.raises(ValueError, match="Cycle"):
        ProductionTracks(tmp_path)

    basic["stages"][0]["requires"] = []
    basic["stages"][1]["requires"] = ["first"]
    basic["validator_python"] = "subprocess.run('anything')"
    file.write_text(json.dumps(basic), encoding="utf-8")
    with pytest.raises(ValueError, match="Extra inputs"):
        ProductionTracks(tmp_path)

    del basic["validator_python"]
    file.write_text(json.dumps(basic), encoding="utf-8")
    catalog = ProductionTracks(tmp_path)
    assert catalog.preview("Some original idea", ["custom"])["stages"][0]["id"] == "custom:first"


def test_api_suggest_and_preview_are_owner_session_read_only(tmp_path):
    app = create_app(db_path=tmp_path / "tracks.db")
    unauthenticated = TestClient(app)
    assert unauthenticated.get("/api/tracks").status_code == 401
    client = TestClient(
        app, headers={"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}
    )

    listed = client.get("/api/tracks")
    assert listed.status_code == 200
    assert {"film", "game", "software"} <= {t["id"] for t in listed.json()["tracks"]}
    suggestion = client.post("/api/tracks/suggest", json={"goal": "хочу фильм"})
    assert suggestion.status_code == 200
    assert suggestion.json()["selection_confirmed"] is False
    assert suggestion.json()["candidates"][0]["track_id"] == "film"

    preview = client.post("/api/tracks/preview", json={
        "goal": "Я делаю игру и анимационный фильм",
        "track_ids": ["game", "film"],
        "links": [{"from_stage": "game:vertical_slice", "to_stage": "film:animatic"}],
    })
    assert preview.status_code == 200, preview.text
    result = preview.json()
    assert result["owner_approved"] is False
    assert len(result["stages"]) > 12

    rejected = client.post("/api/tracks/preview", json={
        "goal": "Мой проект", "track_ids": ["film", "unknown"]
    })
    assert rejected.status_code == 422
    assert not (tmp_path / ".buildbible").exists()


def test_cli_lists_and_previews_without_installing_packs(tmp_path):
    command = [
        sys.executable, "-m", "buildbible.tracks", "preview",
        "--goal", "Фильм и игра", "game", "film",
        "--link", "game:vertical_slice=film:animatic",
    ]
    result = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    assert output["track_ids"] == ["game", "film"]
    assert output["owner_approved"] is False
    assert list(tmp_path.iterdir()) == [], "A preview may not write to the project"


def test_custom_rails_are_additive_for_api_cli_and_composition(tmp_path, monkeypatch):
    """An additional domain works without changing the core or shadowing built-in cad."""
    builtin_ids = {track["id"] for track in ProductionTracks().list_tracks()}
    custom = {
        "schema_version": "bb.track/1",
        "id": "user_cad",
        "title": "Мой производственный маршрут",
        "description": "Custom user-defined domain, not known to core.",
        "intent_tags": ["bespoke"],
        "packs": ["cad_print"],
        "agent_roles": ["design_engineer"],
        "skills": ["drawing_review"],
        "stages": [
            {
                "id": "drawing",
                "title": "Чертёж",
                "requires": [],
                "outputs": ["drawing_file"],
                "evidence_types": ["dimension_check"],
            },
            {
                "id": "prototype",
                "title": "Макет",
                "requires": ["drawing"],
                "outputs": ["prototype"],
                "evidence_types": ["inspection_photo"],
                "terminal": True,
                "needs": ["физический прототип"],
            },
        ],
    }
    (tmp_path / "user_cad.json").write_text(json.dumps(custom, ensure_ascii=False), encoding="utf-8")
    catalog = ProductionTracks(tmp_path)
    assert {track["id"] for track in catalog.list_tracks()} == builtin_ids | {"user_cad"}

    combined = catalog.preview(
        "Инженерный инструмент с интерфейсом", ["user_cad", "software"],
        [TrackLink(from_stage="user_cad:prototype", to_stage="software:tests")],
    )
    nodes = {node["id"]: node for node in combined["stages"]}
    assert nodes["software:tests"]["requires"] == ["software:implementation", "user_cad:prototype"]
    assert combined["owner_approved"] is False
    assert combined["project_files_changed"] is False
    assert "drawing_review" in combined["skills"]
    assert nodes["user_cad:prototype"]["needs"] == ["физический прототип"]
    assert "user_cad:prototype" in combined["terminal_stage_ids"]
    assert catalog.suggest("My bespoke workflow")[0]["track_id"] == "user_cad"

    # The ordinary API and CLI both discover the same configured custom catalog.
    monkeypatch.setenv("BUILDBIBLE_TRACKS_DIR", str(tmp_path))
    app = create_app(db_path=tmp_path / "track_api.db")
    client = TestClient(
        app, headers={"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}
    )
    assert {track["id"] for track in client.get("/api/tracks").json()["tracks"]} == builtin_ids | {"user_cad"}
    api_preview = client.post(
        "/api/tracks/preview",
        json={"goal": "Чертёж для проекта", "track_ids": ["user_cad"]},
    )
    assert api_preview.status_code == 200, api_preview.text
    assert {node["id"] for node in api_preview.json()["stages"]} == {
        "user_cad:drawing", "user_cad:prototype",
    }

    result = subprocess.run(
        [
            sys.executable, "-m", "buildbible.tracks",
            "--catalog-dir", str(tmp_path),
            "preview", "--goal", "User-defined CAD workflow", "user_cad",
        ],
        cwd=tmp_path, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["track_ids"] == ["user_cad"]
    assert not (tmp_path / ".buildbible").exists()


def test_track_catalog_is_not_limited_to_three_types_or_eight_combined_paths(tmp_path):
    """The examples must never become a fixed enum or an eight-track ceiling."""
    builtin_count = len(ProductionTracks().list_tracks())
    for i in range(9):
        manifest = {
            "schema_version": "bb.track/1",
            "id": f"domain_{i}",
            "title": f"Unique domain {i}",
            "stages": [{"id": "work", "title": "Work", "terminal": True, "evidence_types": ["owner_check"]}],
        }
        (tmp_path / f"{manifest['id']}.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
    registry = ProductionTracks(tmp_path)
    assert len(registry.list_tracks()) == builtin_count + 9
    identifiers = [f"domain_{i}" for i in range(9)]
    plan = registry.preview("Custom cross-domain work", identifiers)
    assert len(plan["stages"]) == 9
    assert len(plan["track_ids"]) == 9


def test_track_requires_real_evidence_and_an_end(tmp_path):
    """The author gets a clear error, not a fake endless or unverified workflow."""
    base = {
        "schema_version": "bb.track/1",
        "id": "own_rail",
        "title": "Собственные рельсы",
        "stages": [
            {"id": "first", "title": "Первый шаг", "evidence_types": ["review_note"]},
        ],
    }
    f = tmp_path / "own_rail.json"
    f.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="no terminal stage"):
        ProductionTracks(tmp_path)

    base["stages"][0]["terminal"] = True
    base["stages"][0]["evidence_types"] = []
    f.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="has no evidence_types"):
        ProductionTracks(tmp_path)

    base["stages"][0]["evidence_types"] = ["review_note"]
    base["stages"][0]["accepted_by"] = "unregistered_reviewer"
    f.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="unknown accepting role"):
        ProductionTracks(tmp_path)

    base["agent_roles"] = ["unregistered_reviewer"]
    f.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
    plan = ProductionTracks(tmp_path).preview("Творческая работа", ["own_rail"])
    assert plan["stages"][0]["accepted_by"] == "unregistered_reviewer"
    assert plan["terminal_stage_ids"] == ["own_rail:first"]


def test_terminal_stage_is_not_followed_by_more_local_work(tmp_path):
    manifest = {
        "schema_version": "bb.track/1",
        "id": "custom",
        "title": "Bad terminal dependency",
        "stages": [
            {
                "id": "done",
                "title": "Finished?",
                "terminal": True,
                "evidence_types": ["owner_review"],
            },
            {
                "id": "more",
                "title": "More work",
                "requires": ["done"],
                "evidence_types": ["owner_review"],
                "terminal": True,
            },
        ],
    }
    (tmp_path / "custom.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="cannot have successors"):
        ProductionTracks(tmp_path)


def test_invalid_custom_track_is_reported_without_runtime_traceback(tmp_path, monkeypatch):
    bad = {
        "schema_version": "bb.track/1",
        "id": "custom",
        "title": "Incomplete custom workflow",
        "stages": [{"id": "work", "title": "Work", "evidence_types": ["review"]}],
    }
    (tmp_path / "broken.json").write_text(json.dumps(bad), encoding="utf-8")

    with pytest.raises(ValueError, match="broken.json.*no terminal stage"):
        ProductionTracks(tmp_path)

    cli = subprocess.run(
        [sys.executable, "-m", "buildbible.tracks", "--catalog-dir", str(tmp_path), "list"],
        capture_output=True, text=True, timeout=20,
    )
    assert cli.returncode != 0
    assert "broken.json" in cli.stderr
    assert "no terminal stage" in cli.stderr
    assert "Traceback" not in cli.stderr

    monkeypatch.setenv("BUILDBIBLE_TRACKS_DIR", str(tmp_path))
    app = create_app(db_path=tmp_path / "bad-track-api.db")
    client = TestClient(
        app, headers={"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}
    )
    response = client.get("/api/tracks")
    assert response.status_code == 422
    assert "broken.json" in response.json()["detail"]


# C.6 extends the data catalog, not the set of types understood by Python.
OWNER_TRACKS = ("cad", "firmware", "print", "plugin")


@pytest.mark.parametrize("track_id", OWNER_TRACKS)
def test_owner_domain_manifest_is_valid_and_has_a_real_closeout(track_id):
    path = resources.files("buildbible.tracks").joinpath("catalog", f"{track_id}.json")
    spec = TrackSpec.model_validate_json(path.read_text(encoding="utf-8"))
    assert spec.id == track_id
    assert spec.intent_tags and spec.agent_roles
    assert spec.skills == [], "A declared need must not pretend a skill was installed"
    assert all(s.needs and s.outputs and s.evidence_types for s in spec.stages)
    assert [s.id for s in spec.stages if s.terminal] == ["closeout"]
    assert spec.stages[-1].id == "closeout"
    assert spec.stages[-1].accepted_by == "owner"
    assert "owner_acceptance" in spec.stages[-1].evidence_types
    graph = {s.id: s.requires for s in spec.stages}
    reachable = set()
    def include(stage):
        if stage not in reachable:
            reachable.add(stage)
            for prior in graph[stage]:
                include(prior)
    include("closeout")
    assert reachable == set(graph), "No disconnected stage may be hidden from closeout"
    preview = ProductionTracks().preview("Маршрут по явному выбору автора", [track_id])
    assert preview["terminal_stage_ids"] == [f"{track_id}:closeout"]
    assert preview["status"] == "preview" and preview["owner_approved"] is False
    assert preview["project_files_changed"] is False


@pytest.mark.parametrize(("goal", "track_id"), [
    ("чертёж детали", "cad"), ("engineering drawing", "cad"),
    ("прошивка для стенда", "firmware"), ("embedded firmware", "firmware"),
    ("напечатать деталь", "print"), ("3D printing", "print"),
    ("плагин для редактора", "plugin"), ("editor plugin", "plugin"),
])
def test_owner_domain_intent_suggestions_are_bilingual_and_nonbinding(goal, track_id):
    candidates = ProductionTracks().suggest(goal)
    assert candidates and candidates[0]["track_id"] == track_id
    assert all(item["requires_confirmation"] for item in candidates)


def test_cad_and_print_compose_with_an_explicit_model_to_technology_link(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    catalog = ProductionTracks()
    plain = catalog.preview("Деталь и её печать", ["cad", "print"])
    original = {s["id"]: s for s in plain["stages"]}
    assert not any(r.startswith("cad:") for s in original.values()
                   if s["track_id"] == "print" for r in s["requires"])
    link = TrackLink(from_stage="cad:model", to_stage="print:technology_review")
    combined = catalog.preview("Деталь и её печать", ["print", "cad"], [link])
    graph = {s["id"]: s for s in combined["stages"]}
    assert "cad:model" in graph["print:technology_review"]["requires"]
    order = {s["id"]: i for i, s in enumerate(combined["stages"])}
    assert order["cad:model"] < order["print:technology_review"]
    assert len(graph) == len(combined["stages"]) == len(original)
    assert set(combined["terminal_stage_ids"]) == {"cad:closeout", "print:closeout"}
    assert catalog.preview("Деталь и её печать", ["cad", "print"]) == plain
    assert list(tmp_path.iterdir()) == [], "Preview must not write or install anything"


def test_real_world_evidence_is_separate_from_build_success():
    catalog = ProductionTracks()
    firmware = {s["id"]: s for s in catalog.preview("Прошивка", ["firmware"])["stages"]}
    assert "build_log" in firmware["firmware:firmware"]["evidence_types"]
    assert "bench_log" in firmware["firmware:bench_test"]["evidence_types"]
    assert firmware["firmware:bench_test"]["evidence_types"] != firmware["firmware:firmware"]["evidence_types"]
    plugin = {s["id"]: s for s in catalog.preview("Плагин", ["plugin"])["stages"]}
    assert "build_log" in plugin["plugin:package"]["evidence_types"]
    assert "host_screenshot" in plugin["plugin:host_test"]["evidence_types"]
    assert "owner_decision" in plugin["plugin:publication"]["evidence_types"]
    assert "plugin:host_test" in plugin["plugin:publication"]["requires"]
    printing = {s["id"]: s for s in catalog.preview("Печать", ["print"])["stages"]}
    assert "gcode_with_profile" in printing["print:slicing"]["evidence_types"]
    assert "photo_measurement" in printing["print:inspection"]["evidence_types"]
    assert "print:inspection" in printing["print:closeout"]["requires"]


def test_new_builtin_id_collision_is_explicit_not_silent_override(tmp_path):
    source = resources.files("buildbible.tracks").joinpath("catalog", "cad.json")
    (tmp_path / "cad.json").write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate production track 'cad'"):
        ProductionTracks(tmp_path)


def test_c6_tracks_use_existing_http_contract(tmp_path):
    app = create_app(db_path=tmp_path / "c6.db")
    client = TestClient(app, headers={"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token})
    listed = client.get("/api/tracks")
    assert listed.status_code == 200
    assert set(OWNER_TRACKS) <= {item["id"] for item in listed.json()["tracks"]}
    payload = {"goal": "Спроектировать и напечатать деталь", "track_ids": ["cad", "print"],
               "links": [{"from_stage": "cad:model", "to_stage": "print:technology_review"}]}
    preview = client.post("/api/tracks/preview", json=payload)
    assert preview.status_code == 200, preview.text
    assert preview.json() == ProductionTracks().preview(
        payload["goal"], payload["track_ids"], [TrackLink(**payload["links"][0])])


def test_c6_tracks_use_existing_cli_without_a_model(tmp_path):
    result = subprocess.run([
        sys.executable, "-m", "buildbible.tracks", "preview", "--goal", "CAD and 3D printing",
        "cad", "print", "--link", "cad:model=print:technology_review",
    ], cwd=tmp_path, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    preview = json.loads(result.stdout)
    assert preview["track_ids"] == ["cad", "print"]
    assert preview["owner_approved"] is False
    assert list(tmp_path.iterdir()) == []
