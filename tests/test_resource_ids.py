"""One resource identity with separate placements, jobs, files and conveyor addresses."""
import json
import re
import pytest

from buildbible.onboarding import cards, changes, conveyor, conveyor_sources as cs, dossier_resources as dr
from buildbible.onboarding import resources, resource_ids
from buildbible.server.app import create_app
from conftest import owner_client
from test_cards import own, _write  # noqa: F401
from test_conveyor import game  # noqa: F401


def _config(c):
    return json.loads(cs.path(c).read_text(encoding="utf-8-sig"))


def test_new_resource_from_things_then_external_card_with_id(game, tmp_path):
    c, pid = game
    product = changes.source_path(c, "product")
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    base = f"/api/connected/{pid}/conveyor"
    added = client.post(base + "/things", json={"kind": "prop", "name": "Кувшин"}).json()
    assert "thing" in added, added
    tid, rid = added["thing"]["id"], added["thing"]["resource_id"]
    assert re.fullmatch(resource_ids.PATTERN, rid) and rid == added["event"]["resource_id"]
    _write(product/"items/pot.json", {"name": "Новая подпись", "resource_id": rid})
    _write(product/"items/pot.glb", "model")
    cs.save(c, {"schema": cs.SCHEMA, "sources": [{"id": "art", "kind": "prop", "cards_only": True,
             "files": "items/*.json", "name": "{name}", "card": {"fields": {"model": "items/{stem}.glb"}}}]}, "agent:test")
    before = changes.read_events(c)
    data = client.get(base + "/packages?resources=true").json()
    row, = data["resources"]
    assert row["resource_id"] == rid and row["thing"] == tid
    assert row["roles"]["mesh"]["source"][0]["file"] == "pot.glb"
    assert client.get(base + "/packages?card=" + rid).json()["thing"] == tid
    assert client.get(base + "/card?name=" + rid).json()["resource_id"] == rid
    assert changes.read_events(c) == before
    assert cs.sync(c)["taken_over"] == 1
    assert not cs.sync(c)["taken_over"]
    assert cards.listing(c, rid, free=False)["found"] == 1
    assert cards.take(c, "owner", rid) == tid
    assert conveyor.thing(c, tid)["resource_id"] == rid
    assert conveyor.thing(c, tid)["source"] == "items/pot.json"


def test_id_is_project_scoped_and_survives_take_rename_move_and_model_change(own):
    c, _, p = own
    old = cards.card(c, "prop:cup_broken")
    rid = old["resource_id"]
    tid = cards.take(c, "owner", rid)
    assert dr.resolve_target(c, rid) == (tid, rid)
    assert dr.detail(c, old["resource"])["resource_id"] == rid
    conveyor.change_thing(c, "owner", tid, name="Другое название")
    src = p / old["source"]
    src.rename(src.with_name("new-location.json"))
    assert cs.sync(c)["taken_over"] == 1
    assert not cs.sync(c)["gone"]
    assert conveyor.thing(c, tid)["source"].endswith("new-location.json")
    assert cards.card(c, rid)["thing"] == tid
    assert dr.detail(c, old["resource"])["resource_id"] == rid
    assert len({r["resource_id"] for r in resources.catalog(c)["resources"]}) == cards.listing(c, free=False)["found"]
    other = "r-" + ("b" if rid[2] == "a" else "a") + rid[3:]
    with pytest.raises(ValueError):
        dr.resolve_target(c, other)
    with pytest.raises(ValueError):
        conveyor.add_thing(c, "owner", "prop", "X", resource_id=other)
    with pytest.raises(ValueError):
        conveyor.add_thing(c, "owner", "prop", "Y", resource_id=rid)


def test_same_name_and_bad_ids_do_not_capture_an_existing_thing(own):
    c, _, p = own
    target = conveyor.add_thing(c, "owner", "prop", "Два")["resource_id"]
    file = p/"data/prop/more.json"
    _write(file, {"id": "prop:more", "card":"art/more/card.json"})
    _write(p/"art/more/card.json", {"name":"Два"})
    book = cards._Book(c, fresh=True)
    view = book.ref(book.require("prop:more"))
    assert view["identity_warning"] and view["resource_id"] != target and not view["thing"]
    config = _config(c)
    props = next(s for s in config["sources"] if s["id"] == "props")
    props["card"]["bindings"] = {"more": {"resource_id": target}}
    cs.save(c, config, "agent:test")
    assert cards.card(c, "prop:more")["resource_id"] == target
    _write(p/"data/prop/conflict.json", {"id":"prop:conflict","resource_id":target})
    book = cards._Book(c, fresh=True)
    assert book.ref(book.require("prop:conflict"))["identity_warning"]
    assert not cs.sync(c)["taken_over"]
    assert not book.require(target)[1]


def test_fallback_is_one_card_and_aliases_do_not_collapse_placements(own):
    c, _, p = own
    config = _config(c)
    props = next(s for s in config["sources"] if s["id"] == "props")
    props["card"]["same"] = {"cup":"prop:delivery"}
    _write(p/"data/prop/delivery.json", {"id":"prop:delivery","card":"art/delivery/card.json"})
    _write(p/"art/delivery/card.json", {"name":"Альтернативное описание"})
    _write(p/"art/cup/card.json", {"name":"Чашка","id":"cup"})
    _write(p/"art/single/card.json", {"name":"Новая","id":"single"})
    _write(p/"art/single/models/one.glb", "new")
    config["sources"].append({"id":"standalone","kind":"prop","files":"art/*/card.json","name":"{name}",
        "cards_only":True, "card":{"key":"prop:{id}","fallback":True,"fields":{"model":"{dir}/models/*.glb"}}})
    cs.save(c, config, "agent:test")
    primary = cards.card(c, "scene:cup-7")
    for key in ("prop:cup", "prop:delivery", "art/cup/card.json"):
        assert cards.card(c, key)["resource_id"] == primary["resource_id"]
    solo = cards.card(c, "prop:single")
    assert dr.detail(c, solo["resource_id"])["sources"][0]["file"] == "one.glb"
    _write(p/"data/prop/solo.json", {"id":"prop:single","card":"art/single/card.json"})
    book = cards._Book(c, fresh=True)
    assert book.resource_id(book.require("prop:single")) == solo["resource_id"]
    assert cards.listing(c, "Новая", free=False)["found"] == 1


def test_sync_and_take_respect_same_as_and_conflicting_things(own):
    c, _, p = own
    config = _config(c)
    scene = next(s for s in config["sources"] if s["files"] == "data/scene/*.json")
    before = cards.take(c, "owner", "prop:cup_broken")
    _write(p/"data/scene/table.json", {"id":"scene:table", "name":"Разбитая чашка на столе"})
    scene["card"]["same"]["table"] = "prop:cup_broken"
    cs.save(c, config, "agent:test")
    assert cs.sync(c)["added"] == 0
    assert cards.take(c, "owner", "scene:table") == before
    assert not cs.sync(c)["added"]
    # Two pre-existing work histories must never be merged or spawn a third one.
    other = conveyor.add_thing(c, "owner", "prop", "Ещё одна", source="data/scene/table.json")
    cs.save(c, config, "agent:test")
    journal = changes.read_events(c)
    result = cs.sync(c)
    assert not result["added"] and any("Конфликт ID" in s for s in result["problems"])
    with pytest.raises(ValueError, match="Конфликт ID"):
        cards.take(c, "owner", "scene:table")
    assert cards.card(c, other["resource_id"])["thing"] == other["target"]
    assert changes.read_events(c) == journal


def test_keyless_move_is_held_until_explicitly_identified(game):
    c, _ = game
    p = changes.source_path(c, "product")
    _write(p/"items/original.json", {"name":"Название"})
    cs.save(c, {"schema":cs.SCHEMA, "sources":[{"id":"art","kind":"prop","name":"{name}",
             "files":"items/*.json"}]}, "agent:test")
    assert cs.sync(c)["added"] == 1
    old = cards.card(c, "items/original.json")
    moved = p/"items/new.json"
    (p/"items/original.json").rename(moved)
    for _ in range(2):
        report = cs.sync(c)
        assert not report["added"] and any("перенесён" in s for s in report["problems"])
    with pytest.raises(ValueError, match="перенесён"):
        cards.take(c, "owner", "items/new.json")
    _write(p/"items/different.json", {"name":"Другой предмет"})
    assert cs.sync(c)["added"] == 1
    assert cards.card(c, "items/different.json")["resource_id"] != old["resource_id"]
    _write(moved, {"name":"Другое название","resource_id":old["resource_id"]})
    assert cs.sync(c)["taken_over"] == 1
    assert cards.take(c, "owner", "items/new.json") == old["thing"]
    assert not conveyor.thing(c, old["thing"])["source_gone"]
