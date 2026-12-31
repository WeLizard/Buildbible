"""Resource folders enter the live catalog without a custom mapping or import."""
import json
from pathlib import Path

from buildbible.onboarding import cards, changes, conveyor_sources as cs, resources, wizard
from buildbible.server.app import create_app
from conftest import owner_client
from test_conveyor import game  # noqa: F401


def put(root, rel, data=b"example"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_existing_tree_through_owner_catalog(game, tmp_path):
    c, pid = game
    p = changes.source_path(c, "product")
    base = "Existing/Assets/_Game/"
    for name in ("Audio/Resources/Sound/bell/bell_02.wav", "Audio/Resources/Sound/bell/bell_03.wav",
                 "Music/bell.wav", "Art/UI/icon.png", "Animations/run.glb", "Textures/oak_normal.png",
                 "Textures/oak_basecolor.png", "VFX/flash.png", "Props/box.fbx", "Characters/person.glb",
                 "Audio/generated/hidden.wav", "Art/UI/checks/old.png", "Audio/todo.md", "unknown/x.png"):
        put(p, base + name)
    put(p, "vendor/Assets/Audio/junk.wav")
    events = changes.read_events(c)
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    api = f"/api/connected/{pid}/conveyor/packages?"
    rows = client.get(api + "resources=true").json()["resources"]
    assert sorted(r["kind"] for r in rows) == ["action", "character", "effect", "material", "prop", "sound", "sound", "ui"]
    assert all(any(v["source"] for v in r["roles"].values()) for r in rows)
    material = next(r for r in rows if r["kind"] == "material")
    assert all(material["roles"][role]["source"] for role in ("maps.normal", "maps.basecolor"))
    bell = next(r for r in rows if len(r["roles"].get("sound", {}).get("source", [])) == 2)
    rid = bell["resource_id"]
    assert len(client.get(api + "card=" + rid).json()["sources"]) == 2
    put(p, base + "Audio/Resources/Sound/bell/bell_01.wav")
    cards._Book(c, fresh=True)
    again = client.get(api + "resources=true").json()["resources"]
    assert len(next(r for r in again if r["resource_id"] == rid)["roles"]["sound"]["source"]) == 3
    assert not cs.path(c).exists() and changes.read_events(c) == events


def test_partial_root_probe_is_not_a_complete_sync(game, monkeypatch):
    c, _ = game
    p = changes.source_path(c, "product")
    put(p, "records/a.json", b"{}")
    put(p, "Audio/rain.wav")
    cs.save(c, {"schema": cs.SCHEMA, "sources": [{"id": "manual", "kind": "sound",
             "files": "records/*.json", "cards_only": True}]}, "owner")
    monkeypatch.setattr(cs, "GLOB_LIMIT", 1)
    _, problems, complete, _ = cs.wanted(c, cs.effective(c))
    assert problems and not complete


def test_runtime_copies_and_review_files_do_not_multiply_cards(game):
    c, _ = game
    p = changes.source_path(c, "product")
    put(p, "art/ui/menu/start.png")
    put(p, "art/ui/menu/quit.png")
    put(p, "Existing/Assets/UI/start.png")
    put(p, "Existing/Assets/UI/quit.png", b"different")
    put(p, "VFX/Validation/frame.png")
    put(p, "VFX/Player/assets/export.png")
    put(p, "art/textures/unclassified.png")
    put(p, "Existing/Assets/Art/Props/parts.fbx")
    put(p, "records/cup.json", b"{}")
    cs.save(c, {"schema": cs.SCHEMA, "sources": [{"id": "manual", "kind": "prop",
             "files": "records/*.json", "cards_only": True,
             "card": {"fields": {"model": "models/*.glb"}}}]}, "owner")
    book = cards._Book(c, fresh=True)
    assert set(book.index.cards) == {"records/cup.json", "art/ui/menu/start.png",
                                     "art/ui/menu/quit.png", "Existing/Assets/UI/quit.png"}


def test_legacy_manual_reservations_are_exact(game):
    c, _ = game
    p = changes.source_path(c, "product")
    put(p, "records/a.json", b'{"track":"song"}')
    for name in ("song", "skip", "free"):
        put(p, f"content/music/album/{name}.wav")
    put(p, "Звуки/free.wav")
    cs.save(c, {"schema": cs.SCHEMA, "sources": [{"id": "manual", "kind": "sound",
             "files": "records/*.json", "cards_only": True, "skip": ["content/music/album/skip.wav"],
             "card": {"fields": {"audio": "content/music/album/{track}.wav"}}}]}, "owner")
    book = cards._Book(c, fresh=True)
    assert set(book.index.cards) == {"records/a.json", "content/music/album/free.wav", "Звуки/free.wav"}
    assert len({r["resource_id"] for r in resources.catalog(c)["resources"]}) == 3


def test_new_project_finds_cards_and_loose_resources(game, tmp_path):
    c, pid = game
    p = changes.source_path(c, "product")
    paths = {"material": ("oak/textures/oak_basecolor.png", "maps.basecolor"),
             "sound": ("bell/bell.wav", "sound"), "action": ("jump/take.glb", "clip"),
             "effect": ("smoke/effect/smoke.json", "effect"), "level": ("house/plan/layout.png", "plan"),
             "prop": ("cup/models/cup.glb", "mesh"), "text": ("intro/intro.md", "script")}
    for kind, (rel, _) in paths.items():
        put(p, f"resources/{kind}/{rel}")
    put(p, "resources/action/jump/video/preview.mp4")
    put(p, "resources/sound/bell/private.txt")
    put(p, "resources/music/music/sound.wav")
    events = changes.read_events(c)
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    base = f"/api/connected/{pid}/conveyor/packages?"
    state = client.get(f"/api/connected/{pid}/conveyor/sources").json()
    assert state["described"] and {r["kind"] for r in state["sources"]} == set(paths)
    assert c in cs.described([c])
    rows = client.get(base + "resources=true").json()["resources"]
    assert {r["kind"] for r in rows} == set(paths)
    for r in rows:
        rel, role = paths[r["kind"]]
        assert r["roles"][role]["source"][0]["path"] == f"product:resources/{r['kind']}/{rel}"
        detail = client.get(base + "card=" + r["resource_id"]).json()
        assert not detail["current"] and all(s["sha"] for s in detail["sources"])
    assert "video" in next(r for r in rows if r["kind"] == "action")["roles"]
    assert not cs.path(c).exists()
    assert cs.sync(c)["added"] == 0
    assert changes.read_events(c) == events


def test_film_inherits_only_its_route_and_attaches_owner_id(tmp_path):
    state = tmp_path / "state"
    p = tmp_path / "film"
    made = wizard.create(state, state / "bb.db", {"kind": {"option": "film"}}, "Film",
                         folder=str(p), resources={"music": ["Theme"]})
    c = Path(made["companion"])
    first, = resources.catalog(c)["resources"]
    rid = first["resource_id"]
    put(p, f"resources/music/{rid}/score.wav")
    put(p, "resources/scene/intro/intro.mp4")
    put(p, "resources/level/other/other.glb")
    put(p, "art/shots/cut/card.json", b'{"name":"Cut","id":"shot-a"}')
    put(p, "art/shots/cut/video/shot.mp4")
    book = cards._Book(c, fresh=True)
    assert not book.problem
    rows = resources.catalog(c)["resources"]
    assert len(rows) == 3
    assert next(r for r in rows if r["resource_id"] == rid)["roles"]["sound"]["source"]
    assert book.find("shot:shot-a")
    assert cs.sync(c)["taken_over"] == 1
    assert cs.sync(c)["taken_over"] == 0


def test_late_metadata_and_a_second_file_do_not_split_a_resource(game):
    c, _ = game
    p = changes.source_path(c, "product")
    put(p, "resources/sound/bell/b.wav")
    first, = resources.catalog(c)["resources"]
    rid = first["resource_id"]
    put(p, "resources/sound/bell/a.wav")
    for local in ("sound:bell", "new-key"):
        put(p, "resources/sound/bell/card.json", json.dumps({"id": local, "name": "Bells"}).encode())
        book = cards._Book(c, fresh=True)
        assert book.require(rid) == book.require("sound:" + local.removeprefix("sound:"))
        row, = resources.catalog(c)["resources"]
        assert row["resource_id"] == rid and len(row["roles"]["sound"]["source"]) == 2


def test_bad_definition_or_broken_metadata_never_falls_back_to_guessing(game):
    c, _ = game
    p = changes.source_path(c, "product")
    put(p, "resources/sound/bell/b.wav")
    f = put(p, "resources/sound/bell/card.json", b"{")
    assert not cards._Book(c, fresh=True).index.cards
    assert cs.sync(c)["problems"]
    f.write_bytes(b"{}")
    cs.path(c).parent.mkdir(exist_ok=True, parents=True)
    cs.path(c).write_text("{")
    b = cards._Book(c, fresh=True)
    assert b.problem and not b.index.cards


def test_art_source_uses_unclaimed_folders_only(game):
    c, _ = game
    p = changes.source_path(c, "product")
    put(p, "records/one.json", b'{"external":"art/sounds/one/card.json"}')
    for slug in ("one", "two", "excluded"):
        put(p, f"art/sounds/{slug}/card.json", b"{}")
        put(p, f"art/sounds/{slug}/clip.wav")
    cs.save(c, {"schema": cs.SCHEMA, "sources": [{"id": "manual", "kind": "sound",
             "files": "records/*.json", "cards_only": True, "skip": ["art/sounds/excluded/*"],
             "card": {"also": ["{external}"]}}]}, "owner")
    book = cards._Book(c, fresh=True)
    assert set(book.index.cards) == {"records/one.json", "art/sounds/two/card.json"}


def test_explicit_and_duplicate_folders(game):
    c, _ = game
    p = changes.source_path(c, "product")
    path = put(p, "resources/sound/a/card.json", b'{"id":"identical","name":"Rain"}')
    put(p, "resources/sound/a/sound.wav")
    put(p, "resources/sound/b/card.json", path.read_bytes())
    rows = resources.catalog(c)["resources"]
    assert len(rows) == 2 and all(r["identity_warning"] for r in rows)
    declared = {"schema": cs.SCHEMA, "sources": [{"id": "manual", "kind": "sound",
                "files": "resources/sound/*/card.json", "cards_only": True, "name": "Manual"}]}
    cs.save(c, declared, "owner")
    book = cards._Book(c, fresh=True)
    assert len(book.index.cards) == 2
    assert all(r["from"] == "manual" for r in book.index.cards.values())
    assert json.loads(cs.path(c).read_text())["sources"] == declared["sources"]
