from copy import deepcopy

import pytest

from buildbible.onboarding import cards, changes, conveyor, dossier_resources, packages, prop_facts, resources
from buildbible.server.app import create_app
from conftest import owner_client
from synthetic_media import prop_glb
from test_cards import own  # noqa: F401
from test_conveyor import game  # noqa: F401


def _model(c, name, tid=None, **kw):
    tid = tid or conveyor.add_thing(c, "owner", "prop", name)["target"]
    src = changes.source_path(c, "product") / (name + ".glb")
    src.write_bytes(prop_glb(**kw))
    packages.save(c, "owner", tid, "mesh", [{"from": "product:" + src.name, "role": "mesh"}],
                  origin="own", accept=True)
    return tid


def _rows(c):
    return {r["thing"]: r for r in prop_facts.preview(c)["items"]}


def _choice(row, mass=2):
    return {"thing": row["thing"], "token": row["token"], "mass_kg": mass, "checked_grip": True, "grip": deepcopy(row["grip"])}


def _fits(c):
    return {r["thing"]: r["physics"] for r in resources.catalog(c)["resources"] if r.get("physics")}


def test_select_two_in_studio_as_owner_and_use_only_the_matching_mesh(game):
    c, pid = game
    a = _model(c, "Blue", density=1200)
    b = _model(c, "Stone", height=.5)
    empty = conveyor.add_thing(c, "owner", "prop", "Empty")["target"]
    client = owner_client(create_app(db_path=c.parent / "bb.db"))
    base = f"/api/connected/{pid}/conveyor"
    data = client.get(base + "/cards?physics=true").json()
    rows = {r["thing"]: r for r in data["items"]}
    assert data["total"] == 3 and rows[empty]["problem"]
    assert rows[a]["density_kg_m3"] == 1200 and rows[a]["computed_kg"] > 0
    assert rows[b]["mass_kg"] is None and not _fits(c)
    assert rows[a]["size"][1] == pytest.approx(.25)
    first = {**_choice(rows[a], None), "density_kg_m3": 1200, "remember": True}
    first["grip"]["point"][1] = .21
    second = _choice(rows[b], 3.2)
    second["grip"]["mode"] = "both"
    reply = client.post(base + "/card", json={"physics": [first, second]})
    assert reply.status_code == 200 and reply.json()["confirmed"] == 2, reply.text
    assert client.post(base + "/card", json={"physics": [first]}).status_code == 409
    got = _fits(c)
    assert got[a]["mass_kg"] == pytest.approx(rows[a]["computed_kg"])
    assert got[b]["mass_kg"] == 3.2 and got[b]["grip"]["mode"] == "both"
    assert got[a]["grip"]["point"][1] == .21
    assert got[a]["ref"].startswith("pack:" + a + "@1/")
    fields = cards.numbers_of(c, a, ["size", "mass", "grips"])
    assert fields["size"] == pytest.approx([rows[a]["size"][i] for i in [0, 2, 1]])
    assert fields["mass"] == got[a]["mass_kg"] and "0.21" in fields["grips"][0]
    with pytest.raises(PermissionError):
        cards.set_field(c, "agent:test", a, "mass", 7)
    assert _rows(c)[b]["density_kg_m3"] == 1200
    cards.set_field(c, "owner", b, "mass", 2)
    assert b not in _fits(c)
    _model(c, "BlueV2", a, height=.7)
    assert not _fits(c)
    assert not cards.numbers_of(c, a, ["size", "mass", "grips"])
    assert not _rows(c)[a]["confirmed"]


def test_reject_stale_mixed_batch_bad_grip_and_changed_bytes(game):
    c, _ = game
    a, b = _model(c, "A"), _model(c, "B")
    rows = _rows(c)
    one, two = _choice(rows[a]), _choice(rows[b])
    with pytest.raises(PermissionError):
        prop_facts.approve(c, "agent:test", [one])
    for key, value in (("point", [0, 999, 0]), ("flat", two["grip"]["axis"]), ("axis", [0, 0, 0]),
                       ("width", -1), ("fingers", ["alien"])):
        with pytest.raises(ValueError):
            prop_facts.approve(c, "owner", [one, {**two, "grip": {**two["grip"], key: value}}])
    cards.set_field(c, "owner", b, "mass", 9)
    with pytest.raises(conveyor.ConveyorError):
        prop_facts.approve(c, "owner", [one, two])
    assert not _fits(c)
    path, _ = packages.input_file(c, rows[a]["ref"])
    path.unlink()
    path.write_bytes(b"changed")
    assert _rows(c)[a]["problem"]
    with pytest.raises(conveyor.ConveyorError):
        prop_facts.approve(c, "owner", [one])


def test_project_material_and_grip_do_not_leak_into_film_with_same_model(game):
    from buildbible.onboarding.adopt import adopt_project
    from buildbible.onboarding.route import set_route
    from test_route_studio import _product

    c, _ = game
    a = _model(c, "Cup")
    prop_facts.approve(c, "owner", [{**_choice(_rows(c)[a], None), "density_kg_m3": 1200, "remember": True}])
    assert _rows(c)[a]["by_volume"]
    other = c.parent / "other"
    other.mkdir()
    film = other / "companion"
    adopt_project(_product(other), film, db_path=other / "bb.db")
    set_route(film, "owner", "Фильм", ["film"])
    b = _model(film, "Cup")
    row = _rows(film)[b]
    assert not row["confirmed"] and not row["density_kg_m3"] and not _fits(film)
    template = next(r for r in resources.catalog(film)["templates"] if r["kind"] == "prop")
    assert template["steps"][-1]["id"] == "in_shot" and template["inputs"]["motion-studio"] == ["mesh"]
    prop_facts.approve(film, "owner", [_choice(row, 2)])
    assert _fits(film)[b]["mass_kg"] == 2 and _fits(c)[a]["mass_kg"] != 2


def test_new_owner_edit_during_measurement_prevents_stale_write(game, monkeypatch):
    from buildbible.onboarding import prop_geometry

    c, _ = game
    a = _model(c, "Cup")
    decision = _choice(_rows(c)[a])
    measure = prop_geometry.measure

    def change_during_measurement(path):
        cards.set_field(c, "owner", a, "mass", 7)
        return measure(path)

    monkeypatch.setattr(prop_geometry, "measure", change_during_measurement)
    with pytest.raises(conveyor.ConveyorError):
        prop_facts.approve(c, "owner", [decision])
    assert not _fits(c) and cards.numbers_of(c, a, ["mass"])["mass"] == 7


def test_non_solid_requires_explicit_mass(game):
    c, _ = game
    a = _model(c, "Open", sealed=False)
    row = _rows(c)[a]
    assert not row["volume_m3"] and not row["computed_kg"]
    with pytest.raises(ValueError):
        prop_facts.approve(c, "owner", [{**_choice(row, None), "density_kg_m3": 1000}])
    prop_facts.approve(c, "owner", [_choice(row, .7)])
    assert _fits(c)[a]["mass_kg"] == .7


def test_source_only_dossier_card_accepts_physics_without_accepting_a_model(own):
    from test_dossier_resources import _instance

    c, _, product = own
    _instance(product)
    source_path = product / "art/cup/models/cup.glb"
    source_path.write_bytes(prop_glb())
    key = cards.card(c, "prop:other")["resource"]
    rows = prop_facts.preview(c, thing=key)["items"]
    assert len(rows) == 1 and rows[0]["thing"] == key and "problem" not in rows[0]
    row = rows[0]
    assert row["version"] is None and row["path"] == "product:art/cup/models/cup.glb"
    assert row["ref"].startswith(f"card:{key}/") and row["sha"] and not row["confirmed"]
    assert key not in _rows(c), "unfiltered preview remains limited to conveyor things"

    reply = prop_facts.approve(c, "owner", [_choice(row, 1.4)])
    assert reply["confirmed"] == 1
    thing = next(t for t in conveyor.state(c, milestone=False)["things"] if t["id"] == key) if key in {t["id"] for t in conveyor.state(c, milestone=False)["things"]} else None
    assert thing is None or not thing.get("package"), "physical confirmation does not accept or create a model package"
    book = cards._Book(c, fresh=True)
    current = dossier_resources.Catalog(book).sources(key, pin=True)
    fit = prop_facts.source_fit(book, key, current)
    assert fit and fit["version"] is None and fit["ref"] == row["ref"] and fit["sha"] == row["sha"]
    assert fit["size"] == pytest.approx(row["size"]) and fit["mass_kg"] == pytest.approx(1.4)
    assert fit["grip"]["point"] == row["grip"]["point"] and fit["grip"]["mode"] == row["grip"]["mode"]

    cards.set_field(c, "owner", key, "mass", 3)
    assert prop_facts.source_fit(cards._Book(c, fresh=True), key,
                                 dossier_resources.Catalog(cards._Book(c, fresh=True)).sources(key, pin=True)) is None


def test_source_preview_refuses_ambiguous_mesh_glbs_and_stale_source_approval(own):
    from test_dossier_resources import _instance

    c, _, product = own
    _instance(product)
    source_path = product / "art/cup/models/cup.glb"
    source_path.write_bytes(prop_glb())
    key = cards.card(c, "prop:other")["resource"]
    row = prop_facts.preview(c, thing=key)["items"][0]
    prop_facts.approve(c, "owner", [_choice(row, 1.1)])
    current_book = cards._Book(c, fresh=True)
    current_rows = dossier_resources.Catalog(current_book).sources(key, pin=True)
    assert prop_facts.source_fit(current_book, key, current_rows)

    source_path.write_bytes(prop_glb(height=.65))
    newer_book = cards._Book(c, fresh=True)
    newer_rows = dossier_resources.Catalog(newer_book).sources(key, pin=True)
    assert prop_facts.source_fit(newer_book, key, newer_rows) is None
    preview = prop_facts.preview(c, thing=key)["items"][0]
    assert not preview["confirmed"] and preview["sha"] != row["sha"]

    (product / "art/cup/models/second.glb").write_bytes(prop_glb(height=.4))
    ambiguous = prop_facts.preview(c, thing=key)["items"][0]
    assert "несколько исходных моделей GLB" in ambiguous["problem"]
    with pytest.raises(ValueError, match="несколько исходных моделей GLB"):
        prop_facts.approve(c, "owner", [{"thing": key, "token": "stale"}])


def test_unpacked_conveyor_prop_can_measure_its_one_bound_source_glb(own):
    c, _, product = own
    source = product / "data/prop/loose.json"
    model = product / "art/loose/models/item.glb"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text('{"id":"prop:loose","card":"art/loose/card.json"}', encoding="utf-8")
    (product / "art/loose").mkdir(parents=True, exist_ok=True)
    (product / "art/loose/card.json").write_text(
        '{"name":"Loose","size_m":[0.2,0.2,0.2],"mass":1,"carry":"one"}', encoding="utf-8")
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(prop_glb())
    tid = conveyor.add_thing(c, "owner", "prop", "Loose", source="data/prop/loose.json")["target"]
    row, = prop_facts.preview(c, thing=tid)["items"]
    assert row["thing"] == tid and row["version"] is None and row["path"] == "product:art/loose/models/item.glb"
    prop_facts.approve(c, "owner", [_choice(row, .9)])
    book = cards._Book(c, fresh=True)
    assert prop_facts.source_fit(book, tid, dossier_resources.Catalog(book).sources(tid, pin=True))["mass_kg"] == .9
    current = next(t for t in conveyor.state(c, milestone=False)["things"] if t["id"] == tid)
    assert not current.get("package")
