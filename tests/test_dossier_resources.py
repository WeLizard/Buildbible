"""One catalog before / after taking a thing into work. Reads never approve or import."""
import hashlib

import pytest

from buildbible.onboarding import cards, changes, dossier_resources as dr, resources
from buildbible.server.app import create_app
from conftest import owner_client
from test_cards import own, _write  # noqa: F401
from test_conveyor import game  # noqa: F401


def _instance(product):
    _write(product / "data/prop/other.json", {"id": "prop:other", "card": "art/other/card.json",
           "relations": [{"type": "dossier", "target": "prop:cup"}, {"type": "located_in", "target": "room:k"}]})
    _write(product / "art/other/card.json", {"name": "Чашка на столе"})


def test_read_through_real_ui_endpoints(own, tmp_path):
    c, pid, product = own
    _instance(product)
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    base = f"/api/connected/{pid}/conveyor"
    events = changes.read_events(c)
    data = client.get(base + "/packages?resources=true").json()
    instance = cards.card(c, "prop:other")
    key = instance["resource"]
    assert key.startswith("d-") and not instance["thing"]
    cup = cards.card(c, "prop:cup")
    assert cup["resource"] == cards.card(c, "scene:cup-7")["resource"] != key
    assert len(data["resources"]) == cards.listing(c, free=False)["found"]
    assert len(set(r["thing"] for r in data["resources"])) == len(data["resources"])
    row, = [r for r in data["resources"] if r["thing"] == key]
    assert not row["in_work"] and row["steps"] == [] and not row["version"]
    file, = row["roles"]["mesh"]["source"]
    assert not file["sha"] and file["via"] == cup["resource"]
    assert file in data["source_files"] and not data["files"]
    detail = client.get(base + f"/packages?card={key}").json()
    assert not detail["current"] and not detail["versions"]
    src, = [f for f in detail["sources"] if f["role"] == "mesh"]
    assert src["sha"] == hashlib.sha256(b"glb").hexdigest()
    assert dr.input_file(c, src["ref"])[0] == product / "art/cup/models/cup.glb"
    assert client.get(base + "/packages?card=d-bad").status_code == 404
    assert changes.read_events(c) == events


def test_roles_follow_project_fields_and_known_texture_names(own):
    from buildbible.onboarding import conveyor_sources as cs
    c, _, product = own
    data = cs.load(c)
    props = next(s for s in data["sources"] if s["id"] == "props")
    props["card"]["fields"]["textures"] = "{card>..}/maps/*.png"
    for file in ("clay_basecolor", "clay_normal", "untitled"):
        _write(product / f"art/cup/maps/{file}.png", file)
    cs.save(c, data, "agent:tester")
    key = cards.card(c, "prop:cup")["resource"]
    roles = {s["file"]: s["role"] for s in dr.detail(c, key)["sources"]}
    assert roles["clay_normal.png"] == "maps.normal"
    assert roles["clay_basecolor.png"] == "maps.basecolor"
    assert roles["untitled.png"] == "maps.source"


def test_empty_editor_links_result_to_unstarted_card_without_claiming_an_input(own, monkeypatch):
    from buildbible.onboarding import jobs
    from buildbible.server.connected_routes import JobStartRequest, PipelineRunRequest
    from test_resource_binding import Empty, _rig

    c, _, product = own
    _instance(product)
    target = cards.card(c, "prop:other")["resource"]
    monkeypatch.setattr(jobs, "OPERATIONS", dict(jobs.OPERATIONS))
    jobs.register(jobs.Operation("card-output", "New output", [], Empty, _rig, outputs=["rig"]))
    assert PipelineRunRequest(thing=target).thing == target
    req = JobStartRequest(operation="card-output", thing=target)
    job = jobs.start_job(c, "owner", req.operation, {}, {}, origin={"thing": req.thing})
    jobs.keep_output(c, "owner", job["id"], "rig", "new-output", any_operation=True)
    result, = dr.detail(c, target)["derived"]
    assert result["inputs"] == [] and result["state"] == "linked"
    assert not dr.detail(c, cards.card(c, "prop:cup")["resource"])["derived"]
    for invalid in ("d-" + "0" * 24, "d-invalid"):
        with pytest.raises(ValueError):
            jobs.start_job(c, "owner", req.operation, {}, {}, origin={"thing": invalid})
    cards.take(c, "owner", target)
    with pytest.raises(ValueError):
        jobs.start_job(c, "owner", req.operation, {}, {}, origin={"thing": target})


def test_results_follow_same_card_into_work_but_not_changed_inputs(own, monkeypatch):
    from buildbible.onboarding import jobs
    from test_card_inputs import Empty, _copy_source

    c, _, product = own
    _instance(product)
    original = cards.card(c, "prop:other")["resource"]
    src = next(f for f in dr.detail(c, original)["sources"] if f["role"] == "mesh")
    monkeypatch.setattr(jobs, "OPERATIONS", dict(jobs.OPERATIONS))
    jobs.register(jobs.Operation("card-source-copy", "Card source", ["source"], Empty, _copy_source,
                                 outputs=["copy"], derives=True, input_roles={"source": ("mesh",)},
                                 input_formats={"source": ("glb",)}))
    job = jobs.start_job(c, "owner", "card-source-copy", {"source": src["ref"]}, {})
    kept = jobs.keep_output(c, "owner", job["id"], "copy", "test-copy", any_operation=True)
    origin = jobs.revision_meta(c, "test-copy", kept["sha"])["origin"]
    assert origin["resource_id"] == cards.card(c, original)["resource_id"]
    before, = dr.detail(c, original)["derived"]
    assert before["state"] == "derived"
    key = cards.take(c, "owner", original)
    after = dr.detail(c, key)
    assert after["derived"] == [before] and after["current"] is None
    assert dr.detail(c, original)["thing"] == key
    rows = {r["thing"]: r for r in resources.catalog(c)["resources"]}
    assert original not in rows and len(rows[key]["derived"]) == 1
    assert not dr.detail(c, cards.card(c, "prop:cup")["resource"])["derived"]
    (product / "art/cup/models/cup.glb").write_bytes(b"changed")
    assert dr.detail(c, key)["derived"][0]["state"] == "outdated"


def test_confirmed_source_measurements_follow_exact_model_in_card(own):
    from buildbible.onboarding import prop_facts
    from synthetic_media import prop_glb
    c, _, product = own
    _instance(product)
    file = product / "art/cup/models/cup.glb"
    file.write_bytes(prop_glb())
    key = cards.card(c, "prop:other")["resource"]
    row, = prop_facts.preview(c, thing=key)["items"]
    prop_facts.approve(c, "owner", [{"thing": key, "token": row["token"], "mass_kg": 1.4, "grip": row["grip"],
                                    "dimensions": row["size"], "checked_grip": True}])
    assert cards.numbers_of(c, key, ["mass"])["mass"] == 1.4
    assert dr.detail(c, key)["physics"]["mass_kg"] == 1.4
    key = cards.take(c, "owner", key)
    assert cards.numbers_of(c, key, ["mass"])["mass"] == 1.4
    detail = dr.detail(c, key)
    assert detail["physics"]["ref"] == next(r["ref"] for r in detail["sources"] if r["role"] == "mesh")
    file.write_bytes(b"replaced")
    assert not cards.numbers_of(c, key, ["mass"]).get("mass")
    assert "physics" not in dr.detail(c, key)


def test_recheck_identity_role_and_contents(own):
    c, _, product = own
    _instance(product)
    _write(product / "art/cup/models/second.glb", "glb")
    key = cards.card(c, "prop:other")["resource"]
    models = [f for f in dr.detail(c, key)["sources"] if f["role"] == "mesh"]
    assert len({m["ref"] for m in models}) == 2
    src = models[0]
    rel, sha = src["path"].split(":", 1)[1], src["sha"]
    assert dr.resolve_file(c, key, "mesh", rel, sha, "models") == product / rel
    for role, name, tool in [("mesh", rel, "sound-fx"), ("rig", rel, "models"),
                             ("mesh", "../outside.glb", "models"), ("mesh", "art/other.glb", "models")]:
        with pytest.raises(ValueError):
            dr.resolve_file(c, key, role, name, sha, tool)
    (product / rel).write_bytes(b"new")
    with pytest.raises(ValueError):
        dr.input_file(c, src["ref"])
    assert dr.input_file(c, models[1]["ref"])[0].exists()
    _write(product / "data/prop/other.json", {"id": "prop:other", "card": "art/other/card.json"})
    with pytest.raises(ValueError):
        dr.input_file(c, models[1]["ref"])


def test_list_names_only_files_that_are_there_and_checks_a_folder_once(own, monkeypatch):
    from buildbible.onboarding import conveyor_sources as cs, viewer_files as vf
    c, _, product = own
    data = cs.load(c)
    props = next(s for s in data["sources"] if s["id"] == "props")
    props["card"]["fields"]["textures"] = "{card>..}/maps/*.png"
    names = [f"{part}_{kind}.png" for part in ("body", "lid", "base", "knob") for kind in ("basecolor", "normal", "roughness")]
    for name in names:
        _write(product / "art/cup/maps" / name, name)
    cs.save(c, data, "agent:tester")
    key = cards.card(c, "prop:cup")["resource"]
    whole, asked = vf.resolve, []
    monkeypatch.setattr(vf, "resolve", lambda root, rel, *a: asked.append(rel) or whole(root, rel, *a))
    listed = [r for r in resources.catalog(c)["source_files"] if r["thing"] == key]
    monkeypatch.undo()
    assert {r["file"] for r in listed} >= set(names)
    assert len(asked) == len(set(asked)) and not [rel for rel in asked if rel.endswith(".png")]
    # the list and the card opened by itself, with every file checked in full, name the same files
    full = [s for s in dr.detail(c, key)["sources"]]
    assert [(r["role"], r["path"]) for r in listed] == [(r["role"], r["path"]) for r in full]
    # a file the owner named by hand that has gone since is not offered
    cat = dr.Catalog(cards._Book(c))
    assert cat.listed("art/cup/maps/body_normal.png").name == "body_normal.png"
    assert cat.listed("art/cup/maps/none.png") is None and cat.listed("../outside.png") is None
