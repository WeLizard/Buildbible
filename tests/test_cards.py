"""The card of a thing (V-140, О1): one screen for a project with cards of its own and for one without them."""
import asyncio
import json

import pytest

from buildbible.onboarding import card_fields as cf, cards, changes, conveyor, conveyor_sources as cs
from buildbible.server.app import create_app
from buildbible.server.public_policy import owner_route
from buildbible.tracks.service import ProductionTracks
from conftest import owner_client
from test_conveyor import game  # noqa: F401 - the fixture
from test_mcp_server import _session_run, _text

LINKS = [{"items": "relations", "to": "target", "word": "type"}]
DESCRIPTION = {
    "schema": cs.SCHEMA,
    "sources": [
        {"id": "heroes", "kind": "character", "files": "data/hero/*.json", "name": ["{card>name}", "{name}"],
         "steps": {"concept": [{"files": "{card>..}/concept/*.png"}]},
         "card": {"also": ["{card}"], "key": "{id}", "links": LINKS, "cover": ["{card>..}/{card>cover}"],
                  "fields": {"height": "card>height_m", "personality": "card>traits", "passport": "card>passport",
                             "relations": {"from": "card>relations", "names": {"with": "hero:{value}"}}}}},
        {"id": "scene-items", "kind": "prop", "files": "data/scene/*.json", "name": "{name}",
         "card": {"key": "{id}", "links": LINKS, "same": {"cup-7": "prop:cup"}, "fields": {"tags": "tags"}}},
        {"id": "props", "kind": "prop", "cards_only": True, "files": "data/prop/*.json", "name": ["{card>name}", "{id}"],
         "idea": "{card>look}", "steps": {"concept": [{"files": "{card>..}/concept/*.png"}]},
         "card": {"also": ["{card}"], "key": "{id}", "variant_of": ["art/{card>base}/card.json"], "links": LINKS,
                  "cover": ["{card>..}/concept/*.png"],
                  "fields": {"look": "card>look", "size": "card>size_m", "mass": "card>mass", "carry": "card>carry",
                             "states": "card>states", "gags": "card>gags", "aliases": "card>aliases",
                             "model": "{card>..}/models/*.glb", "concept": "{card>..}/concept/*.png",
                             "stands": {"from": "card>room", "names": "room:{value}"}}}},
        {"id": "rooms", "kind": "level", "cards_only": True, "files": "data/room/*.json", "name": "{name}",
         "card": {"key": "{id}", "fields": {"size": "size"}}},
    ],
    "cards": {"fields": [{"id": "gags", "title": "Гэги", "type": "list", "kinds": ["prop"], "group": "object"}],
              "words": {"carry": {"fixed": "Не переносится", "one": "Одной рукой"}},
              "titles": {"passport.eyes": "Глаза"},
              "links": {"located_in": ["Находится в", "Здесь находится"]}},
}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def own(game):  # noqa: F811
    """A project that keeps cards of its own."""
    companion, pid = game
    product = changes.source_path(companion, "product")
    _write(product / "data/hero/cat.json", {"id": "hero:cat", "name": None, "card": "art/cat/card.json"})
    _write(product / "art/cat/card.json", {
        "name": "Кот", "cover": "views/front.png", "height_m": 0.7, "traits": ["ленивый"], "passport": {"eyes": "зелёные", "ears": ""},
        "relations": [{"with": "mouse", "attitude": "соперник"}, {"with": "stranger", "attitude": "незнаком"}], "motto": "Мяу"})
    _write(product / "art/cat/views/front.png", "png")
    _write(product / "art/cat/concept/one.png", "png")
    _write(product / "data/hero/mouse.json", {"id": "hero:mouse", "name": "Мышь"})
    _write(product / "data/scene/cup-7.json", {"id": "scene:cup-7", "name": "Чашка на столе", "tags": ["хрупкая"],
                                               "relations": [{"type": "located_in", "target": "room:k"}]})
    _write(product / "data/prop/cup.json", {"id": "prop:cup", "card": "art/cup/card.json"})
    _write(product / "art/cup/card.json", {"name": "Чашка", "look": "Белая, с щербинкой", "size_m": [0.1, 0.1, 0.12], "mass": "0,3",
                                           "carry": "one", "states": ["целая", "разбитая"], "gags": ["катится"], "room": "k"})
    _write(product / "art/cup/models/cup.glb", "glb")
    _write(product / "art/cup/concept/a.png", "png")
    _write(product / "data/prop/cup_broken.json", {"id": "prop:cup_broken", "card": "art/cup_broken/card.json"})
    _write(product / "art/cup_broken/card.json", {"name": "Осколки чашки", "base": "cup", "states": ["лежат"], "aliases": ["черепки"]})
    _write(product / "data/room/k.json", {"id": "room:k", "name": "Кухня", "size": {"x": 5, "y": 4, "z": 2.7}})
    cs.save(companion, DESCRIPTION, "agent:claude")
    cs.sync(companion)
    return companion, pid, product


def _fields(view):
    return {f["id"]: f for g in view["groups"] for f in g["fields"]}


def test_the_catalog_names_real_kinds_and_steps():
    assert cf.problems(json.loads(cf.BUILTIN.read_text(encoding="utf-8"))) == []
    tracks, steps = ProductionTracks(), {}
    for track in ("game", "film", "software", "plugin", "firmware", "cad", "print"):
        for kind in tracks.conveyor_spec(track)["kinds"]:
            steps.setdefault(kind["id"], set()).update(s["id"] for s in kind["steps"])
    for group in cf.catalog():
        for field in group["fields"]:
            for kind, step in (field.get("needed") or {}).items():
                known = steps.get(kind) if kind != "*" else set().union(*(steps[k] for k in group["for"] if k in steps))
                assert known and step in known, f"{group['id']}.{field['id']}: {kind} has no step {step}"
    bad = {"schema": cf.SCHEMA, "sets": [{"id": "x", "title": "X", "for": ["*"], "fields": [{"id": "a", "title": "A", "type": "colour"}]}]}
    assert "тип" in cf.problems(bad)[0]


def test_fields_with_one_heading_stand_together_and_a_field_of_the_project_joins_them(own):
    companion, _, _ = own
    data = cs.load(companion)
    data["cards"]["fields"] += [{"id": "fur", "title": "Шерсть", "type": "text", "kinds": ["character"], "group": "being", "section": "Тело и способности"},
                                {"id": "omen", "title": "Примета", "type": "text", "kinds": ["character"], "group": "being", "section": "Приметы"}]
    cs.save(companion, data, "agent:claude")
    group = next(g for g in cards.card(companion, "hero:cat")["groups"] if g["id"] == "being")
    heads = [f["section"] for f in group["fields"]]
    assert [h for i, h in enumerate(heads) if i == 0 or heads[i - 1] != h] == list(dict.fromkeys(heads)), "a heading is met once"
    assert heads[-1] == "Приметы" and heads[next(i for i, f in enumerate(group["fields"]) if f["id"] == "fur")] == "Тело и способности"
    data["cards"]["fields"][-1]["section"] = "я" * 81
    with pytest.raises(ValueError, match="section"):
        cs.save(companion, data, "agent:claude")


def test_a_card_of_the_project_is_read_in_place(own):
    companion, _, product = own
    cat = cards.card(companion, "hero:cat")
    f = _fields(cat)
    assert (cat["name"], cat["cover"], cat["in_work"]) == ("Кот", "art/cat/views/front.png", True)
    assert f["height"]["value"] == 0.7 and f["height"]["from"] == "file" and f["personality"]["value"] == ["ленивый"]
    assert f["passport"]["value"] == [{"key": "eyes", "value": "зелёные"}] and f["passport"]["titles"] == {"eyes": "Глаза"}
    assert f["relations"]["cards"]["with"]["mouse"]["name"] == "Мышь" and "stranger" not in f["relations"]["cards"]["with"]
    assert [(r["name"], r["value"]) for r in cat["rest"]] == [("motto", "Мяу")], "what no field shows is still seen"
    before = {p: p.read_bytes() for p in product.rglob("*") if p.is_file()}
    _write(product / "art/cat/card.json", {"name": "Кот", "height_m": 0.8})
    assert _fields(cards.card(companion, cat["thing"]))["height"]["value"] == 0.8, "an open card is never behind its file"
    assert {p for p in product.rglob("*") if p.is_file()} == set(before), "nothing is written into the project"


def test_two_cards_about_one_thing_are_one(own):
    companion, _, _ = own
    cup = cards.card(companion, "prop:cup")
    f = _fields(cup)
    assert cup["name"] == "Чашка на столе" and cup["thing"], "the thing in the scene and its dossier open as one card"
    assert cards.card(companion, "scene:cup-7")["thing"] == cup["thing"] == cards.card(companion, "art/cup/card.json")["thing"]
    assert (f["mass"]["value"], f["size"]["value"], f["tags"]["value"]) == (0.3, [0.1, 0.1, 0.12], ["хрупкая"])
    assert f["gags"]["title"] == "Гэги" and f["gags"]["value"] == ["катится"], "a field of the project's own data"
    assert next(o["title"] for o in f["carry"]["options"] if o["value"] == "one") == "Одной рукой"
    assert f["stands"]["cards"][""]["k"]["name"] == "Кухня"
    assert [(m["role"], m["path"]) for m in cup["media"]] == [("model", "art/cup/models/cup.glb"), ("concept", "art/cup/concept/a.png")]
    room = cards.card(companion, "room:k")
    assert _fields(room)["size"]["value"] == [5, 4, 2.7]
    assert [(g["title"], [i["name"] for i in g["items"]]) for g in room["links"]] == [("Здесь находится", ["Чашка на столе"])]
    assert [g["title"] for g in cup["links"]] == ["Находится в"]


def test_a_look_keeps_only_what_differs(own):
    companion, _, _ = own
    broken = cards.card(companion, "prop:cup_broken")
    f = _fields(broken)
    assert broken["base"]["name"] == "Чашка на столе" and [x["name"] for x in cards.card(companion, "prop:cup")["looks"]] == ["Осколки чашки"]
    assert (f["states"]["value"], f["states"]["from"]) == (["лежат"], "file")
    assert (f["look"]["value"], f["look"]["from"]) == ("Белая, с щербинкой", "base")
    assert f["model"]["value"] is None, "a file is the thing's own"
    cards.set_field(companion, "owner", "prop:cup", "look", "Синяя")
    assert _fields(cards.card(companion, "prop:cup_broken"))["look"]["value"] == "Синяя", "a look follows its base"
    made = cards.make_look(companion, "owner", "prop:cup", "Чашка с узором")
    assert made["base"]["name"] == "Чашка на столе" and _fields(made)["mass"]["value"] == 0.3
    assert {x["name"] for x in cards.card(companion, "prop:cup")["looks"]} == {"Осколки чашки", "Чашка с узором"}
    with pytest.raises(cf.CardError):
        cards.make_look(companion, "owner", "prop:cup", "чашка  на столе")


def test_an_edit_lives_in_the_journal_beside_the_file(own):
    companion, _, product = own
    view = cards.set_field(companion, "owner", "hero:cat", "height", "0,75")
    f = _fields(view)["height"]
    assert (f["value"], f["from"], f["file"], f["changed"]) == (0.75, "studio", 0.7, False)
    event = changes.read_events(companion)[-1]
    assert (event["kind"], event["target"], event["field"], event["value"], event["was"]) == (cards.EVENT, view["thing"], "height", 0.75, 0.7)
    assert event["text"] == "Кот · Рост: 0.75 м" and view["edits"][0]["field"] == "Рост"
    count = len(changes.read_events(companion))
    cards.set_field(companion, "owner", "hero:cat", "height", 0.75)
    assert len(changes.read_events(companion)) == count, "the same value is not an edit"
    with pytest.raises(PermissionError, match="владелец"):
        cards.set_field(companion, "agent:claude", "hero:cat", "height", 1)
    card = json.loads((product / "art/cat/card.json").read_text(encoding="utf-8"))
    _write(product / "art/cat/card.json", {**card, "height_m": 0.9})
    assert _fields(cards.card(companion, "hero:cat"))["height"]["changed"] is True, "the file changed after the edit"
    _write(product / "art/cat/card.json", {**card, "height_m": 0.75})
    assert _fields(cards.card(companion, "hero:cat"))["height"]["from"] == "file", "an edit that reached the file is no edit"
    _write(product / "art/cat/card.json", card)
    back = _fields(cards.set_field(companion, "owner", "hero:cat", "height", reset=True))["height"]
    assert (back["value"], back["from"]) == (0.7, "file")
    empty = _fields(cards.set_field(companion, "owner", "hero:cat", "height", ""))["height"]
    assert (empty["value"], empty["from"], empty["file"]) == (None, "studio", 0.7), "a value of the file may be emptied"
    assert conveyor.thing(companion, view["thing"])["steps"][0]["state"] == "made", "an edit moves no step"


def test_values_are_checked(own):
    companion, _, _ = own
    for field, value, words in (("height", "много", "число"), ("passport", ["x"], "столбцов"), ("nothing", "x", "нет поля"),
                                ("personality", "строкой", "строк")):
        with pytest.raises(cf.CardError, match=words):
            cards.set_field(companion, "owner", "hero:cat", field, value)
    with pytest.raises(cf.CardError, match="Одной рукой"):
        cards.set_field(companion, "owner", "prop:cup", "carry", "две")
    with pytest.raises(cf.CardError, match="ширина"):
        cards.set_field(companion, "owner", "prop:cup", "size", [1, 2])
    with pytest.raises(cf.CardError, match="файлов проекта"):
        cards.set_field(companion, "owner", "prop:cup", "model", ["a.glb"])
    with pytest.raises(conveyor.NoThing):
        cards.card(companion, "prop:none")


def test_a_value_the_project_wrote_in_its_own_words_is_not_lost(own):
    companion, _, product = own
    path = product / "art/cup/card.json"
    _write(path, {**json.loads(path.read_text(encoding="utf-8")), "carry": "вдвоём на скатерти"})
    count = len(changes.read_events(companion))
    same = _fields(cards.set_field(companion, "owner", "prop:cup", "carry", "вдвоём на скатерти"))["carry"]
    assert (same["value"], same["from"]) == ("вдвоём на скатерти", "file") and len(changes.read_events(companion)) == count
    assert _fields(cards.set_field(companion, "owner", "prop:cup", "carry", "one"))["carry"]["value"] == "one"
    back = _fields(cards.set_field(companion, "owner", "prop:cup", "carry", "вдвоём на скатерти"))["carry"]
    assert back["value"] == "вдвоём на скатерти", "the word of the file may be chosen again"
    with pytest.raises(cf.CardError):
        cards.set_field(companion, "owner", "prop:cup", "carry", "втроём")


def test_a_thing_says_where_it_is_used(game):  # noqa: F811
    companion, _ = game
    wood = conveyor.add_thing(companion, "owner", "prop", "Доска")["target"]
    conveyor.add_thing(companion, "owner", "prop", "Лавка", uses=[wood])
    view = cards.card(companion, wood)
    assert [(g["title"], [i["name"] for i in g["items"]]) for g in view["links"]] == [("Используется в", ["Лавка"])]
    bench = cards.card(companion, view["links"][0]["items"][0]["thing"])
    assert bench["links"] == [] and f"made of: Доска ({wood})" in cards.as_text(bench)


def test_an_agent_does_not_change_the_fields_the_owner_added(game):  # noqa: F811
    companion, _ = game
    ident = cards.add_field(companion, "owner", "prop", "Объём воды", "number", "л")
    data = json.loads(cs.path(companion).read_text(encoding="utf-8"))
    (mine,) = data["cards"]["fields"]
    more = {"id": "smell", "title": "Запах", "type": "text", "by": "agent:claude"}
    for fields in ([], [{**mine, "type": "text"}], [{k: v for k, v in mine.items() if k != "by"}], [{**mine, "kinds": ["character"]}],
                   [mine, {**more, "by": "owner"}]):
        with pytest.raises(cs.SourcesError, match="владелец"):
            cs.save(companion, {**data, "cards": {"fields": fields}}, "agent:claude")
    cs.save(companion, {**data, "cards": {"fields": [mine, more]}}, "agent:claude")
    assert {ident, "smell"} <= set(_fields(cards.card(companion, conveyor.add_thing(companion, "owner", "prop", "Ведро")["target"])))


def test_cards_only_are_looked_through_and_taken_into_work(own):
    companion, _, _ = own
    names = lambda: {t["name"] for t in conveyor.state(companion, milestone=False)["things"]}  # noqa: E731
    assert names() == {"Кот", "Мышь", "Чашка на столе"}, "cards that nobody took are not on the conveyor"
    view = cards.listing(companion)
    assert [c["name"] for c in view["cards"]] == ["Кухня", "Осколки чашки"] and view["total"] == 2
    assert [c["name"] for c in cards.listing(companion, q="черепки")["cards"]] == ["Осколки чашки"]
    assert [c["name"] for c in cards.listing(companion, kind="level")["cards"]] == ["Кухня"]
    assert cards.listing(companion, free=False, q="чашк")["found"] == 2
    cards.set_field(companion, "owner", "prop:cup_broken", "mass", 0.2)
    tid = cards.take(companion, "owner", "prop:cup_broken")
    assert cards.take(companion, "owner", "prop:cup_broken") == tid and "Осколки чашки" in names()
    assert _fields(cards.card(companion, tid))["mass"]["value"] == 0.2, "an edit made before stays with the card"
    report = cs.sync(companion)
    assert report["added"] == report["gone"] == 0 and not report["problems"], report
    assert [c["name"] for c in cards.listing(companion)["cards"]] == ["Кухня"]


def test_a_field_the_step_needs_is_named(game):  # noqa: F811
    companion, _ = game
    tid = conveyor.add_thing(companion, "owner", "prop", "Ведро")["target"]
    look = lambda: _fields(cards.card(companion, tid))["look"]  # noqa: E731
    assert look()["missing"] is False and look()["step"] == "Концепт", "nothing is asked of a thing nobody started"
    conveyor.step_action(companion, "owner", tid, "concept", "start")
    f = _fields(cards.card(companion, tid))
    assert f["look"]["missing"] is True and f["size"]["missing"] is False
    cards.set_field(companion, "owner", tid, "look", "Цинковое\r\nс дужкой")
    assert look()["value"] == "Цинковое\nс дужкой" and look()["missing"] is False and look()["from"] == "studio"


def test_a_project_without_cards_makes_its_own(game):  # noqa: F811
    companion, _ = game
    tid = conveyor.add_thing(companion, "owner", "prop", "Ведро")["target"]
    assert cards.listing(companion)["total"] == 0 and not cs.path(companion).is_file()
    cards.set_field(companion, "owner", tid, "size", ["0,31", 0.29, 0.31])
    ident = cards.add_field(companion, "owner", "prop", "Объём воды", "number", "л", "Предмет")
    assert ident == "obem_vody"
    view = cards.set_field(companion, "owner", tid, ident, 7)
    group = next(g for g in view["groups"] if g["id"] == "object")
    field = next(f for f in group["fields"] if f["id"] == ident)
    assert (field["value"], field["unit"], field["title"]) == (7, "л", "Объём воды"), "a field of the project's data, no code"
    assert ident not in _fields(cards.card(companion, conveyor.add_thing(companion, "owner", "character", "Дед")["target"]))
    with pytest.raises(cf.CardError, match="уже есть"):
        cards.add_field(companion, "owner", "prop", "масса", "number")
    assert cs.sync(companion)["described"] is False and conveyor.thing(companion, tid)["source_gone"] is False
    with pytest.raises(cs.SourcesError, match="Объём воды"):
        cs.save(companion, {"schema": cs.SCHEMA, "sources": []}, "agent:claude")
    cards.remove_field(companion, "owner", ident)
    assert ident not in _fields(cards.card(companion, tid))


def test_a_relation_names_cards(own):
    companion, _, _ = own
    sound = conveyor.add_thing(companion, "owner", "sound", "Мяу")["target"]
    view = cards.set_field(companion, "owner", sound, "speaker", ["hero:cat"])
    assert _fields(view)["speaker"]["cards"][""]["hero:cat"]["name"] == "Кот"
    with pytest.raises(cf.CardError, match="нет карточки"):
        cards.set_field(companion, "owner", sound, "speaker", ["hero:dog"])


def test_a_description_of_cards_is_checked(game):  # noqa: F811
    companion, _ = game
    def broken(**card):
        return {"schema": cs.SCHEMA, "sources": [{"id": "a", "kind": "prop", "files": "a/*.json", "card": card}]}
    def rows(**files):
        data = broken(fields={"look": "x", "origin": "y"})
        data["sources"][0]["row_files"] = files
        return data
    for data, words in ((broken(fields={"height": "h"}), "нет поля"), (broken(fields={"model": "../x/*.glb"}), "внутри"),
                        (broken(extra=1), "разделы"), (broken(links=[{"to": "x"}]), "links"),
                        (broken(fields={"look": {"from": "x", "names": "room"}}), "value"),
                        (rows(look="a/{value>id}.png"), "не таблица"), (rows(sounds="a/{value>id}.png"), "не таблица"),
                        (rows(origin=["a/{value>id}.png", "a/all.png"]), "в каждом пути"), (rows(origin="../{value>id}.png"), "внутри"),
                        ({"schema": cs.SCHEMA, "sources": [], "cards": {"fields": [{"id": "mass", "title": "М", "type": "text"}]}}, "уже есть"),
                        ({"schema": cs.SCHEMA, "sources": [], "cards": {"sets": {"dragon": ["being"]}}}, "вид")):
        with pytest.raises(cs.SourcesError, match=words):
            cs.save(companion, data, "agent:claude")


def test_the_rows_of_a_table_have_files_of_their_own(own):
    companion, _, _ = own
    product = changes.source_path(companion, "product")
    data = json.loads(json.dumps(DESCRIPTION))
    data["sources"][0]["card"]["fields"]["wear"] = "card>puts_on"
    data["sources"][0]["row_files"] = {"wear": ["{card>..}/wear/{value>id}.*", "{card>..}/wear/{value>id}/*"]}
    cs.save(companion, data, "agent:claude")
    card = json.loads((product / "art/cat/card.json").read_text(encoding="utf-8"))
    _write(product / "art/cat/card.json", {**card, "puts_on": [{"id": "cap", "name": "Кепка"}, {"id": "*", "name": "Всё подряд"}, {"id": "../views/front", "name": "Чужое"}, {"name": "Без имени"}]})
    for rel in ("cap.glb", "cap/normal.png", "scarf.glb"):
        _write(product / "art/cat/wear" / rel, "x")
    wear = _fields(cards.card(companion, "hero:cat"))["wear"]
    assert wear["row_files"][0] == ["art/cat/wear/cap.glb", "art/cat/wear/cap/normal.png"]
    assert wear["row_files"][1] == wear["row_files"][3] == [], "a value is a name and not a mask; without one there is nothing to look for"


def test_a_card_taken_and_put_back_is_taken_anew(own):
    companion, _, _ = own
    source = next(c["source"] for c in cards.listing(companion, q="осколки")["cards"])
    thing = cards.take(companion, "owner", source)
    conveyor.remove_thing(companion, thing)
    again = cards.take(companion, "owner", source)
    assert conveyor.thing(companion, again)["name"] == "Осколки чашки" and cards.page(companion, source)["thing"]["id"] == again


def test_the_studio_reads_fills_and_takes(own, tmp_path):
    companion, pid, _ = own
    client = owner_client(create_app(db_path=tmp_path / "bb.db"))
    base = f"/api/connected/{pid}/conveyor"
    listed = client.get(f"{base}/cards", params={"q": "осколки"}).json()
    source = listed["cards"][0]["source"]
    assert client.get(f"{base}/card", params={"name": source}).json()["name"] == "Осколки чашки"
    assert client.post(f"{base}/card", json={"name": source, "field": "mass", "value": 0.1}).status_code == 200
    assert client.post(f"{base}/card", json={"name": source, "field": "mass", "value": "тяжёлая"}).status_code == 409
    assert client.get(f"{base}/card", params={"name": "no"}).status_code == 404
    thing = client.post(f"{base}/card/take", json={"name": source}).json()["thing"]
    state = client.get(base).json()
    assert next(t for t in state["things"] if t["id"] == thing)["name"] == "Осколки чашки"
    assert next(t for t in state["things"] if t["name"] == "Кот")["cover"] == "art/cat/views/front.png"
    assert client.post(f"{base}/card/look", json={"name": thing, "title": "Пыль"}).json()["base"]["thing"] == thing
    ident = client.post(f"{base}/card/fields", json={"kind": "prop", "title": "Цена", "type": "number"}).json()["id"]
    assert client.delete(f"{base}/card/fields/{ident}").json() == {"removed": ident}
    for method, path in (("GET", "/cards"), ("GET", "/card"), ("POST", "/card"), ("POST", "/card/take"), ("POST", "/card/look"),
                         ("POST", "/card/fields"), ("DELETE", "/card/fields/tsena")):
        assert owner_route(method, base + path), f"{method} {path} works from outside too"


def test_an_agent_finds_reads_and_fills_a_card(own):
    companion, _, _ = own

    async def talk(session):
        found = _text(await session.call_tool("find_cards", {"search": "чашк"}))
        read = _text(await session.call_tool("thing_card", {"name": "prop:cup"}))
        filled = _text(await session.call_tool("fill_card", {"name": "prop:cup", "field": "made_of", "value": ["фарфор"]}))
        described = _text(await session.call_tool("conveyor_sources", {}))
        return found, read, filled, described
    found, read, filled, described = asyncio.run(_session_run(companion, talk))
    assert "Осколки чашки" in found and "2 of" in found
    assert "mass: 0.3 кг" in read and "stands: Кухня" in read and "Находится в: Кухня" in read
    assert "made_of: фарфор [edited by agent:" in filled
    assert "FIELDS OF CARDS" in described and "cards_only" in described


def test_right_after_a_start_the_list_says_that_the_pictures_come_later(tmp_path, monkeypatch):
    """Until the cards are read a thing has no picture: the sheet of its last attempt must not stand for it."""
    view = {"enabled": True, "things": [{"id": "a", "source": "product:a.json", "cover": "attempt/texture.png"}, {"id": "b", "source": None, "cover": "b.png"}]}
    monkeypatch.setattr(cards, "_index", lambda *_, **__: None)
    monkeypatch.setattr(cards.cs, "load", lambda *_: {})
    told = cards.add_covers(tmp_path, view)
    assert told["covers_later"] and [t["cover"] for t in told["things"]] == [None, "b.png"]
