"""The atlas of movements read from the owner's folders, and the list of instruments with their honest state."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from buildbible.extensions.motion_studio import atlas, toolbox


def _book(folder: Path) -> Path:
    folder.mkdir()
    (folder / "img").mkdir()
    from PIL import Image as image
    image.new("RGB", (1200, 800), (90, 60, 160)).save(folder / "img" / "walk.jpg")
    (folder / "book.json").write_text(json.dumps({
        "title": "Книга движений (черновик)", "statuses": {"ready": "Готово"},
        "sections": [{"id": "ground", "title": "По земле", "desc": "Ноги", "nodes": [
            {"id": "walk", "name": "Ходьба", "what": "Спокойный шаг", "conditions": "Скорость до 2", "status": "ready", "image": "./img/walk.jpg", "next": ["run", "lost"],
             "subnodes": [{"id": "walk_left", "name": "Шаг влево", "image": "../../secret.jpg"}]},
            {"id": "run", "name": "Бег", "prev": ["walk"]}]}]}), encoding="utf-8")
    (folder / "other.json").write_text('{"sections": [{"id": 1}]}', encoding="utf-8")
    (folder / "broken.json").write_text("{", encoding="utf-8")
    return folder


def _catalogue(folder: Path) -> Path:
    folder.mkdir()
    (folder / "catalog.json").write_text(json.dumps({
        "title": "Каталог", "kinds": {"loop": "Цикл"}, "methods": {"blend": "Смешивание."},
        "modules": [{"id": "stand", "name_ru": "Стойки", "body_scope": "Ноги", "methods": ["blend"], "contacts": "Обе стопы", "actions": [{"id": "stand.calm", "name_ru": "Спокойная стойка", "kind": "loop"}]}]}), encoding="utf-8")
    return folder


@pytest.fixture
def known(tmp_path: Path):
    return {"motion-atlas": {"dir": str(_catalogue(tmp_path / "b")), "dir_2": str(_book(tmp_path / "a"))}}


def test_two_shapes_of_a_book_become_the_same_sections_of_cards(known):
    pictured, plain = atlas.listing(known)["books"]  # the one with pictures first, whatever folder it is in
    assert (pictured["title"], pictured["count"], plain["title"], plain["count"]) == ("Книга движений", 3, "Каталог", 1)
    walk = pictured["sections"][0]["cards"][0]
    assert walk["title"] == "Ходьба" and walk["picture"] and walk["state"] == "Готово" and [p["id"] for p in walk["parts"]] == ["walk_left"]
    whole = atlas.card(known, pictured["id"], "walk")
    assert whole["next"] == [{"id": "run", "title": "Бег"}] and ["Когда", "Скорость до 2"] in whole["facts"]
    assert atlas.card(known, pictured["id"], "walk_left")["of"] == {"id": "walk", "title": "Ходьба"}
    calm = atlas.card(known, plain["id"], "stand.calm")
    assert calm["about"] == "" and ["Вид", "Цикл"] in calm["facts"] and ["Опоры", "Обе стопы"] in calm["facts"] and ["Как делают", "Смешивание"] in calm["facts"]


def test_pictures_are_small_kept_and_never_from_outside_the_folder(known, tmp_path: Path):
    from PIL import Image
    Image.new("RGB", (8, 8)).save(tmp_path.parent / "secret.jpg")
    book = atlas.listing(known)["books"][0]["id"]
    kept = tmp_path / "cache"
    shown = atlas.pictures(known, book, ["walk", "walk_left", "run", "nothing"], cache=kept)["pictures"]
    assert list(shown) == ["walk"] and shown["walk"].startswith("data:image/webp;base64,") and len(shown["walk"]) < 20_000
    first = [(p.name, p.stat().st_mtime_ns) for p in kept.iterdir()]
    assert atlas.pictures(known, book, ["walk"], cache=kept)["pictures"] == shown and [(p.name, p.stat().st_mtime_ns) for p in kept.iterdir()] == first
    with pytest.raises(ValueError):
        atlas.pictures(known, book, "walk")
    with pytest.raises(ValueError):
        atlas.pictures(known, "nobody", ["walk"])


def test_an_agent_finds_a_card_by_all_its_words(known):
    assert [c["id"] for c in atlas.find(known, "спокойный ШАГ")["cards"]] == ["walk"]
    assert atlas.find(known, "спокойный полёт") == {"found": 0, "cards": []}
    with pytest.raises(ValueError):
        atlas.find(known, "  ")


def test_a_changed_book_is_read_anew(known, tmp_path: Path):
    before = atlas.listing(known)["books"][1]["count"]
    raw = json.loads((tmp_path / "b" / "catalog.json").read_text(encoding="utf-8"))
    raw["modules"][0]["actions"].append({"id": "stand.tired", "name_ru": "Усталая стойка"})
    (tmp_path / "b" / "catalog.json").write_text(json.dumps(raw), encoding="utf-8")
    assert (before, atlas.listing(known)["books"][1]["count"]) == (1, 2)


def test_the_state_of_the_atlas_is_told_plainly(known, tmp_path: Path):
    assert atlas.status({})["status"] == "not_configured"
    assert "не найдена" in atlas.status({"motion-atlas": {"dir": str(tmp_path / "nowhere")}})["detail"]
    (tmp_path / "empty").mkdir()
    assert not atlas.status({"motion-atlas": {"dir": str(tmp_path / "empty")}})["ready"]
    assert atlas.status(known)["ready"] and [b["count"] for b in atlas.status(known)["books"]] == [3, 1]


def test_every_instrument_of_the_pack_has_one_source_of_its_state_and_a_known_picture():
    ui = Path(toolbox.__file__).parent / "ui"
    sources = {"engine", "stage", "runtime", "own", "library", "atlas", "wait", "later", "no"}
    seen = [t for g in toolbox.groups() for t in g["tools"]]
    assert len({t["id"] for t in seen}) == len(seen)
    for tool in seen:
        assert len(sources & set(tool)) == 1, tool["id"]
        assert tool.get("no") or tool.get("later") or tool.get("gives"), tool["id"]
        assert set(tool.get("bodies", [])) <= {"human", "upright", "quad", "bird", "dragon", "other"}, tool["id"]
        assert not tool.get("ask") or tool.get("open") == "agent", tool["id"]
        if tool.get("picture"):
            assert (ui / "engines" / f"{tool['picture']}.webp").is_file(), tool["id"]


def test_the_engines_named_in_the_list_are_the_engines_of_the_pack():
    """A renamed engine must not turn silently into «not on this computer»."""
    extensions = Path(toolbox.__file__).parents[1]  # the videos to capture from are made by the engines of another extension
    there = {f"{e['slot']}/{e['id']}" for e in (json.loads(p.read_text(encoding="utf-8")) for p in extensions.glob("*/pack/engines/*.json"))}
    named = {t["engine"] for g in toolbox.groups() for t in g["tools"] if t.get("engine")}
    assert named <= there
    assert {e for e in there if e.split("/")[0] in ("video-to-motion", "text-to-motion", "motion-piece", "image-to-video")} <= named, "движок есть, а в списке инструментов его нет"


def test_the_state_of_an_instrument_comes_from_the_workshop_itself(tmp_path: Path):
    (tmp_path / "program").mkdir()
    slots = {"text-to-motion": {"id": "text-to-motion", "engines": [{"id": "kimodo", "problem": None}, {"id": "unimate", "problem": "Нет весов"}]}}
    status = {"runtimes": {"video2rig": {"dir": str(tmp_path / "program")}, "nedo": {"dir": str(tmp_path / "gone")}}, "stages": {}, "atlas": {"ready": False, "detail": "Папка атласа не указана"}, "clip_library": {"ready": True}}
    seen = {t["id"]: t for g in toolbox.describe(status, slots) for t in g["tools"]}
    assert seen["kimodo"]["state"] == "ready" and (seen["unimate"]["state"], seen["unimate"]["says"]) == ("off", "Нет весов")
    assert seen["video2rig"]["state"] == "ready" and seen["anymove"]["state"] == "absent" and "не найдена" in seen["nedo"]["says"]
    assert seen["anymove"]["runtime_key"] == "anymove" and seen["atlas"]["says"] == "Папка атласа не указана" and seen["library"]["state"] == "ready"
    assert seen["topocap"]["state"] == "no" and (seen["voice"]["state"], seen["voice"]["runtime_key"]) == ("absent", "voice") and seen["bonedry"]["state"] == "wait"
    # the lips by a voice need a folder of the model: named and there, they are ready
    status["runtimes"]["voice"] = {"model": str(tmp_path / "program")}
    seen = {t["id"]: t for g in toolbox.describe(status, slots) for t in g["tools"]}
    assert seen["voice"]["state"] == "ready"


def test_a_person_adds_his_own_program_and_a_broken_list_adds_nothing(tmp_path: Path):
    path = tmp_path / toolbox.OWN
    path.parent.mkdir()
    path.write_text(json.dumps({"groups": [{"id": "words", "tools": [{"id": "mine", "title": "Моя", "gives": "Движение", "own": True}, {"id": "half"}]}]}), encoding="utf-8")
    words = next(g for g in toolbox.describe({}, {}, tmp_path) if g["id"] == "words")
    assert words["tools"][-1]["id"] == "mine" and words["tools"][-1]["state"] == "ready"
    path.write_text("[]", encoding="utf-8")
    assert all(t["id"] != "mine" for g in toolbox.describe({}, {}, tmp_path) for t in g["tools"])
