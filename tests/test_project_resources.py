"""One project-scoped catalog from creation to accepted and dependent resources."""
import hashlib
import json

import pytest

from buildbible.extensions.workbench import review_movements as movements
from buildbible.onboarding import changes, conveyor, jobs, packages, resources
from buildbible.server.app import create_app
from buildbible.tracks.service import ProductionTracks
from conftest import owner_client
from test_conveyor import game  # noqa: F401
from test_packages import _glb
from test_review_iterations import glb


def test_project_wizard_isolates_same_name_and_pins_exact_model(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    client = owner_client(create_app(db_path=state / "buildbible.db"))
    projects = {}
    resource_ids = {}
    for kind, last in [("film", "in_shot"), ("game", "in_engine")]:
        result = client.post("/api/wizard/create", json={
            "answers": {"kind": {"option": kind}}, "name": kind, "folder": str(tmp_path / kind),
            "resources": {"character": ["Spark"]},
        })
        assert result.status_code == 200, result.text
        pid = result.json()["project_id"]
        data = client.get(f"/api/connected/{pid}/conveyor/packages?resources=true").json()
        actor, = data["resources"]
        assert actor["name"] == "Spark" and actor["steps"][-1]["id"] == last
        resource_ids[kind] = actor["resource_id"]
        assert actor["resource_id"].startswith("r-")
        group, = (g for g in movements.movements(state, pid)["groups"] if g.get("thing"))
        assert group["thing"] == actor["thing"]
        projects[kind] = pid, group
    pid, group = projects["game"]
    assert group["thing"] != projects["film"][1]["thing"]
    assert resource_ids["film"] != resource_ids["game"]
    assert client.get(f"/api/connected/{pid}/conveyor/packages?card=" + resource_ids["film"]).status_code in (400, 404, 422)
    target = tmp_path / "game" / "test.glb"
    target.write_bytes(glb(b"first"))
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    pin = dict(project_id=pid, track=group["track"], character="product:test.glb",
               previous_character="", character_sha256=digest)
    def assign(**change):
        return movements.set_way(state, movements.SetWay(**{**pin, **change}))
    assert assign()["character_sha256"] == digest
    with pytest.raises(ValueError, match="Назначение"):
        assign()
    target.write_bytes(glb(b"changed"))
    with pytest.raises(ValueError):
        assign(previous_character="product:test.glb")
    assert movements.movements(state, pid)["ways"][group["track"]]["character_sha256"] == digest
    assert not movements.movements(state, projects["film"][0])["ways"]
    assert assign(previous_character="product:test.glb", character="", character_sha256="")["character"] == ""


def test_resource_template_follows_track_and_role_overrides(game):  # noqa: F811
    service = ProductionTracks()
    def hero(*tracks):
        return next((row for row in resources.templates(service, tracks) if row["kind"] == "character"), None)
    assert hero("game")["steps"][-1]["id"] == "in_engine"
    assert hero("film")["steps"][-1]["id"] == "in_shot"
    assert hero("film", "game") == hero("film")
    assert hero("cad") is None
    assert hero("game")["role_steps"]["rig"] == "rig"
    assert hero("film")["role_steps"]["rig"] == "model"
    assert hero("game")["inputs"]["motion-studio"] == ["rig"]
    companion, _ = game
    table = companion / "packages" / "roles.json"
    table.parent.mkdir(exist_ok=True)
    table.write_text(json.dumps({"schema": packages.ROLES_SCHEMA, "roles": [
        {"id": "rig", "title": "Armature", "files": ["model"], "steps": ["rig"], "tools": ["custom-tool"]}
    ]}), encoding="utf-8")
    own = next(r for r in resources.catalog(companion)["templates"] if r["kind"] == "character")
    assert own["inputs"]["custom-tool"] == ["rig"] and "motion-studio" not in own["tools"]
    assert hero("game")["inputs"]["motion-studio"] == ["rig"]


def test_no_source_card_gets_a_stable_group_and_survives_rename(game):  # noqa: F811
    c, _ = game
    a = conveyor.add_thing(c, "owner", "character", "Aster")["target"]
    conveyor.add_thing(c, "owner", "prop", "Chalice")
    saved = {"groups": {}}
    groups = movements._character_groups(c, None, saved)
    assert list(groups.values()) == [a]
    track = next(iter(groups))
    assert movements._new_row(track + "01", None, ["A"], saved["groups"])["group"] == "Aster"
    conveyor.change_thing(c, "owner", a, name="Aster 2")
    again = {"groups": {}}
    assert movements._character_groups(c, None, again) == groups
    assert again["groups"][track] == "Aster 2"


def test_character_from_empty_card_through_exact_revision_to_owner_decision(game):  # noqa: F811
    companion, pid = game
    owner = owner_client(create_app(db_path=companion.parent / "bb.db"))
    api = f"/api/connected/{pid}/conveyor"
    tid = conveyor.add_thing(companion, "owner", "character", "Linn")["target"]
    other = conveyor.add_thing(companion, "owner", "action", "Wave", uses=[tid])["target"]
    def read():
        data = owner.get(api + "/packages?resources=true").json()
        return next(r for r in data["resources"] if r["thing"] == tid)
    def card():
        return owner.get(api + f"/things/{tid}/packages").json()
    assert not card()["versions"] and card()["template"]["kind"] == "character"
    assert read()["used_by"][0]["thing"] == other
    product = changes.source_path(companion, "product")
    _glb(product / "a.glb", bones=4)
    who = "agent:codex"
    binding = {"type": "resource", "role": "rig", "thing": tid}
    f = jobs.import_asset(companion, who, "new-body", "product", "a.glb", binding=binding)
    proposal = read()["roles"]["rig"]
    assert set(proposal) == {"candidate"} and proposal["candidate"][0]["sha"] == f["sha"]
    assert f["sha"] in packages.as_text(companion, card())
    src = {"from": "companion:" + f["file"], "role": "rig"}
    take = packages.save(companion, who, tid, "rig", [src], origin="own")
    assert set(read()["roles"]["rig"]) == {"waiting"}
    with pytest.raises(PermissionError):
        conveyor.step_action(companion, who, tid, "rig", "accept", ref=take["take"])
    conveyor.step_action(companion, "owner", tid, "rig", "accept", ref=take["take"])
    assert read()["roles"]["rig"]["approved"][0]["sha"] == f["sha"]
    assert not card()["candidates"]
    _glb(product / "b.glb", bones=5)
    jobs.import_asset(companion, who, "changed", "product", "b.glb", binding=binding)
    assert set(read()["roles"]["rig"]) == {"approved", "candidate"}
    assert read()["roles"]["rig"]["approved"][0]["sha"] == f["sha"]
    assert "resources" not in owner.get(api + "/packages").json()


def test_tool_offers_and_workbench_describe_the_same_map_and_frame_inputs(monkeypatch):
    from buildbible.extensions.workbench import textures, video_gif

    monkeypatch.setattr(jobs, "OPERATIONS", {})
    monkeypatch.setattr(jobs, "TOOLS", {})
    textures.configure(None)
    video_gif.configure(None)
    tools = {item["id"]: item for item in jobs.describe_tools(every=True)}
    offers = {o["id"]: o for t in tools.values() for o in t["offers"]}
    for name in (textures.MATERIAL, video_gif.GIF, video_gif.FRAMES):
        described = jobs.describe_operation(jobs.OPERATIONS[name])
        for key in ("input_roles", "input_formats"):
            assert described.get(key) == offers[name].get(key)
    assert offers[textures.MATERIAL]["input_roles"]["normal"] == ["maps.normal"]
    assert offers[textures.MATERIAL]["input_roles"]["basecolor"] == ["maps.basecolor"]
    assert "gif" in offers[video_gif.GIF]["input_formats"]["video"]
    assert "gif" in tools["video-gif"]["resource_formats"]


def test_card_tools_follow_purpose_and_project_overrides(game):  # noqa: F811
    def plans(direction):
        return {t["kind"]: t for t in resources.templates(ProductionTracks(), [direction])}

    game_plans = plans("game")
    prop = game_plans["prop"]
    assert set(prop["tools"]) == {"dossier", "image-3d", "models", "mesh-check", "textures", "motion-studio", "projection"}
    assert prop["inputs"]["motion-studio"] == ["mesh"]
    assert "clip" not in prop["roles"] and "worn.*" not in prop["roles"]
    assert {"dossier", "textures"} == set(game_plans["material"]["tools"])
    assert "sound-fx" in game_plans["sound"]["tools"] and "sound-fx" not in game_plans["text"]["tools"]
    assert "video-gif" in game_plans["action"]["tools"]
    assert "effects" in game_plans["effect"]["tools"]
    assert "preview" in game_plans["action"]["inputs"]["video-gif"]
    assert "preview" not in game_plans["action"]["inputs"]["face"]
    assert "motion-studio" not in game_plans["level"]["tools"]
    film = plans("film")
    assert all("sound-fx" in film[k]["tools"] for k in ("music", "voice"))
    assert all("video-gif" in film[k]["tools"] for k in ("shot", "scene"))
    assert "image-3d" in film["set"]["tools"]
    assert not any(set(t["tools"]) & {"face", "motion-studio", "sound-fx"} for t in plans("cad").values())
    assert not any(t["tools"] for t in plans("software").values())

    c, _ = game
    table = c / "packages" / "roles.json"
    table.parent.mkdir(exist_ok=True)
    spec = {"id": "mesh", "title": "Свой формат", "files": ["model"], "steps": ["mesh"],
            "tools_by_kind": {"prop": ["my-editor"]}}
    table.write_text(json.dumps({"schema": packages.ROLES_SCHEMA, "roles": [spec]}), encoding="utf-8")
    own = {r["kind"]: r for r in resources.catalog(c)["templates"]}
    assert own["prop"]["inputs"]["my-editor"] == ["mesh"]
    assert "motion-studio" not in own["prop"]["tools"] and "my-editor" not in own["character"]["tools"]
    spec["tools_by_kind"]["prop"] = "invalid"
    table.write_text(json.dumps({"schema": packages.ROLES_SCHEMA, "roles": [spec]}), encoding="utf-8")
    with pytest.raises(ValueError, match="tools_by_kind"):
        packages.roles(c)
