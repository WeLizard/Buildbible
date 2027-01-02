"""Stubs of future tools and features (card V-71): the catalog is whole, every stub has its cards in the queue,
broken entries are named, and the Studio, the API and the CLI give the same list."""
from __future__ import annotations

import copy
import json
import mimetypes
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from buildbible.onboarding import stubs
from buildbible.server.app import create_app
from conftest import owner_client

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "buildbible" / "web"


def _catalog():
    return json.loads(stubs.BUILTIN.read_text(encoding="utf-8"))


def test_the_catalog_is_whole_and_covers_every_place_of_the_studio():
    data = stubs.load()
    assert len(data["stubs"]) >= 40
    places = {p for s in data["stubs"] for p in s["places"]}
    assert places == set(stubs.PLACES)
    assert {s["group"] for s in data["stubs"]} == set(data["groups"]), "an empty group or a stub outside the groups"
    titles = [s["title"] for s in data["stubs"]]
    assert len(titles) == len(set(titles)), "links name stubs by title: titles are unique"
    assert "`" not in stubs.BUILTIN.read_text(encoding="utf-8"), "texts are shown as they are: no markdown"


def test_every_stub_has_its_cards_in_the_queue():
    queue = (ROOT / "TASKS.md").read_text(encoding="utf-8")
    missing = [(s["id"], card) for s in stubs.load()["stubs"] for card in s["cards"]
               if not re.search(rf"\*\*{re.escape(card)}\b", queue)]
    assert not missing, f"no card in TASKS.md for {missing}"


def test_a_link_to_another_stub_names_an_existing_one_or_a_common_word():
    data = stubs.load()
    titles = {s["title"] for s in data["stubs"]}
    words = {"все инструменты", "Мастер подключения", "Таймлайн проекта", "Анимация персонажа", "Ждёт меня", "Карточка вещи",
             "Речь в текст"}
    loose = [(s["id"], t) for s in data["stubs"] for t in s["links"]["from"] + s["links"]["to"] if t not in titles | words]
    assert not loose, loose


PICTURE = {"file": "a.webp", "kind": "mockup", "caption": "Экран"}


def _broken(change):
    data = _catalog()
    stub = data["stubs"][0]
    change(data, stub)
    return stubs.problems(data)


@pytest.mark.parametrize("change, said", [
    (lambda d, s: d.update(schema="other"), "schema"),
    (lambda d, s: d["stubs"].append(copy.deepcopy(s)), "id repeats"),
    (lambda d, s: s.update(id="Bad Id"), "slug"),
    (lambda d, s: s.update(kind="toy"), "kind is one of"),
    (lambda d, s: s.update(group="Нет такой"), "group is one of"),
    (lambda d, s: s.update(places=["nowhere"]), "places are some of"),
    (lambda d, s: (s.update(places=["project-tab"]), s.pop("tab", None)), "tab title"),
    (lambda d, s: s.update(cards=["v66"]), "cards name"),
    (lambda d, s: s.update(cards=[]), "cards name"),
    (lambda d, s: s["zones"][0].update(kind="hologram"), "known kind"),
    (lambda d, s: s.update(layout=[s["layout"][0] + " extra"] + s["layout"][1:]), "differ in width"),
    (lambda d, s: s.update(layout=[re.sub(r"^\S+", "ghost", r) for r in s["layout"]]), "unknown zone ghost"),
    (lambda d, s: s.update(steps=[]), "steps is a list of texts"),
    (lambda d, s: s.update(links={"from": []}), "links is"),
    (lambda d, s: s.update(secret="x"), "unknown fields"),
    (lambda d, s: s.update(pictures=[]), "leave the field out"),
    (lambda d, s: s.update(pictures=[{**PICTURE, "caption": " "}]), "a picture is {file, kind, caption}"),
    (lambda d, s: s.update(pictures=[{**PICTURE, "author": "x"}]), "a picture is {file, kind, caption}"),
    (lambda d, s: s.update(pictures=[{**PICTURE, "file": "../../secret.webp"}]), "a picture is named like"),
    (lambda d, s: s.update(pictures=[{**PICTURE, "file": "Снимок.png"}]), "a picture is named like"),
    (lambda d, s: s.update(pictures=[{**PICTURE, "kind": "photo"}]), "a picture is one of mockup, screen"),
])
def test_a_broken_entry_is_named(change, said):
    found = _broken(change)
    assert any(said in p for p in found), found


def test_a_zone_that_is_not_a_rectangle_is_named():
    data = _catalog()
    stub = data["stubs"][0]
    stub["zones"] = [{"id": "a", "kind": "list", "label": "A", "note": "a"}, {"id": "b", "kind": "grid", "label": "B", "note": "b"}]
    stub["layout"] = ["a b", "b a"]
    assert any("is not a rectangle" in p for p in stubs.problems(data))


def test_every_picture_a_card_names_is_in_its_place_and_light_enough():
    assert stubs.picture_problems(stubs.load()) == []


def test_every_group_shows_what_its_tools_may_look_like():
    data = stubs.load()
    bare = [g for g in data["groups"] if not any(s.get("pictures") for s in data["stubs"] if s["group"] == g)]
    assert not bare, f"no picture in {bare}"


def _webp(width, height=90, data=b""):
    """The head of a WebP file of this size; ``data`` makes it heavier."""
    body = b"VP8X" + (10).to_bytes(4, "little") + bytes(4) + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little") + data
    return b"RIFF" + (len(body) + 4).to_bytes(4, "little") + b"WEBP" + body


def _shown(*names):
    return {"stubs": [{"id": f"s{i}", "pictures": [{**PICTURE, "file": n}]} for i, n in enumerate(names)] + [{"id": "bare"}]}


def test_a_lost_a_heavy_a_wide_and_a_forgotten_picture_are_named(tmp_path):
    small = tmp_path / "small"
    small.mkdir()
    for name in ("good", "heavy", "wide", "text", "lone", "forgotten"):
        (tmp_path / f"{name}.webp").write_bytes(_webp(1600))
        (small / f"{name}.webp").write_bytes(_webp(480))
    (tmp_path / "heavy.webp").write_bytes(_webp(1600, data=bytes(stubs.PICTURE_BYTES + 2_000)))
    (small / "wide.webp").write_bytes(_webp(481))
    (tmp_path / "text.webp").write_text("not a picture", encoding="utf-8")
    (small / "lone.webp").unlink()
    found = stubs.picture_problems(_shown("good.webp", "heavy.webp", "wide.webp", "text.webp", "lone.webp", "gone.webp"), tmp_path)
    assert sorted(found) == sorted([
        "heavy.webp: 127.0 KB, at most 125", "small/wide.webp: 481 px wide, at most 480", "text.webp: not a WebP picture",
        "small/lone.webp: no such file", "gone.webp: no such file", "small/gone.webp: no such file", "forgotten.webp: no card shows it"])
    assert stubs.picture_problems(_shown("good.webp", "good.webp"), tmp_path)[0] == "good.webp: two cards show the same picture"


def test_all_the_pictures_together_have_a_limit(tmp_path, monkeypatch):
    (tmp_path / "small").mkdir()
    (tmp_path / "a.webp").write_bytes(_webp(1600))
    (tmp_path / "small" / "a.webp").write_bytes(_webp(480))
    assert stubs.picture_problems(_shown("a.webp"), tmp_path) == []
    monkeypatch.setattr(stubs, "PICTURES_BYTES", 50)
    assert any("pictures take" in p for p in stubs.picture_problems(_shown("a.webp"), tmp_path))


def test_the_tool_makes_a_picture_within_the_limits(tmp_path):
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import stub_picture
    finally:
        sys.path.pop(0)
    noise = Image.effect_noise((2000, 1000), 90).convert("RGB")  # nothing compresses worse
    noise.save(tmp_path / "original.png")
    large, small = stub_picture.make(tmp_path / "original.png", "a", crop=(0, 0, 1, 0.9), folder=tmp_path / "out")
    assert stubs.picture_problems(_shown("a.webp"), tmp_path / "out") == []
    for path in (large, small):
        with Image.open(path) as made:
            assert stubs.webp_size(path.read_bytes()) == made.size
            assert abs(made.width / made.height - 2000 / 900) < 0.02
    large.write_bytes(large.read_bytes()[:-500])  # copied halfway: its head is whole, the picture is not
    assert stubs.picture_problems(_shown("a.webp"), tmp_path / "out") == ["a.webp: not a WebP picture"]
    with pytest.raises(ValueError, match="small Latin letters"):
        stub_picture.make(tmp_path / "original.png", "Экран", folder=tmp_path / "out")
    with pytest.raises(ValueError, match="four shares"):
        stub_picture.make(tmp_path / "original.png", "b", crop=(0.5, 0, 0.2, 1), folder=tmp_path / "out")
    noise.crop((0, 0, 1000, 1000)).save(tmp_path / "inside.png")   # the list shows what is inside of the frame, not the whole window
    large, small = stub_picture.make(tmp_path / "original.png", "c", folder=tmp_path / "framed", small=tmp_path / "inside.png")
    assert stubs.picture_problems(_shown("c.webp"), tmp_path / "framed") == []
    with Image.open(large) as window, Image.open(small) as inside:
        assert (round(window.width / window.height), round(inside.width / inside.height)) == (2, 1)


def test_a_card_does_not_name_our_own_numbers():
    """The page on the internet shows these words to people who have no list of our tasks; ``source`` and ``cards`` stay with us."""
    for stub in stubs.load()["stubs"]:
        words = json.dumps({key: value for key, value in stub.items() if key not in ("source", "cards")}, ensure_ascii=False)
        assert not re.findall(r"\b(?:V|BB|T)-\d+", words), stub["id"]


def test_the_frame_knows_every_section_and_sign_it_names(monkeypatch):
    """tools/stub_frame.py puts a tool into the menu of the Studio: a group or a sign that is gone would stop it halfway."""
    monkeypatch.setattr(sys, "path", [str(ROOT / "tools"), *sys.path])
    import stub_frame

    data = stubs.load()
    assert set(stub_frame.GROUPS) | {"BuildBible"} == set(data["groups"])
    assert set(stub_frame.CARDS) <= {stub["id"] for stub in data["stubs"]}
    icons, sections = (WEB / "icons.js").read_text(encoding="utf-8"), (WEB / "tool-cards.js").read_text(encoding="utf-8")
    for section, sign in [*stub_frame.GROUPS.values(), *stub_frame.CARDS.values()]:
        assert f", '{section}', {{ " in sections, section
        assert re.search(rf"[\s']{re.escape(sign)}'?: 'M", icons), sign
    wide = Image.new("RGB", (1000, 400), (20, 30, 40))
    shown = stub_frame.for_the_list(wide)   # the list shows 16:9: a wide drawing is not cut, its ground goes on above and under it
    assert shown.size == (1000, 562) and shown.getcolors() == [(562_000, (20, 30, 40))]


def test_the_pictures_go_with_the_package():
    packed = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"web/stubs/*.webp"' in packed and '"web/stubs/small/*.webp"' in packed


def test_a_broken_file_is_refused_whole(tmp_path):
    bad = tmp_path / "stubs.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="cannot read"):
        stubs.load(bad)


def test_the_studio_gives_the_list_to_the_owner_only(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    mimetypes.init()
    monkeypatch.setattr(mimetypes, "_db", mimetypes.MimeTypes())  # a clean Windows knows no .webp, and some program calls .js plain text
    mimetypes._db.types_map[True].pop(".webp", None)
    mimetypes.add_type("text/plain", ".js")
    app = create_app(tmp_path / "state" / "buildbible.db")
    assert TestClient(app).get("/api/stubs").status_code == 401
    owner = owner_client(app)
    every = owner.get("/api/stubs").json()
    assert every["schema"] == stubs.SCHEMA and len(every["stubs"]) == len(stubs.load()["stubs"])
    tabs = owner.get("/api/stubs", params={"place": "project-tab"}).json()["stubs"]
    assert tabs and all("project-tab" in s["places"] and s["tab"] for s in tabs)
    assert owner.get("/api/stubs", params={"place": "nowhere"}).status_code == 422
    assert owner.get("/static/stubs.js").headers["content-type"].startswith("text/javascript")
    shown = next(p["file"] for s in every["stubs"] for p in s.get("pictures", []))
    for place in ("", "small/"):
        answer = owner.get(f"/static/stubs/{place}{shown}")
        assert answer.status_code == 200 and answer.headers["content-type"] == "image/webp"


def test_the_cli_gives_the_same_list(tmp_path):
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "buildbible_entry.py"), "stubs", "--place", "wizard"],
                         capture_output=True, text=True, encoding="utf-8", check=True,
                         env={**__import__("os").environ, "BUILDBIBLE_STATE_DIR": str(tmp_path)}).stdout
    ids = [line.split("\t")[0] for line in out.splitlines() if line]
    assert ids == [s["id"] for s in stubs.load()["stubs"] if "wizard" in s["places"]]


def test_the_studio_page_loads_the_stubs_before_the_tool_view_and_draws_text_only():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert page.index("/static/stubs.js") < page.index("/static/toolview.js")
    assert 'data-stub-place="machine"' in page
    code = (WEB / "stubs.js").read_text(encoding="utf-8")
    assert "innerHTML" not in code and "insertAdjacentHTML" not in code
    # every zone kind of the catalog has its own sketch
    for kind in stubs.ZONE_KINDS:
        assert re.search(rf"^\s+{kind}: \(\) =>", code, re.M), kind
    tools = (WEB / "toolview.js").read_text(encoding="utf-8")
    assert "openStub" in tools and "group('Будущие'" in tools
    assert "addStubTabs" in (WEB / "connected.js").read_text(encoding="utf-8")
