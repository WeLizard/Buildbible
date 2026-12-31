"""Remarks and seams that lie right on a model of the project (extensions/mesh_check/inspect.py, V-182)."""
from __future__ import annotations

import base64
import json
import math
import os
import struct

import pytest

from buildbible.extensions.mesh_check import inspect
from buildbible.extensions.workbench import mesh_check
from buildbible.onboarding import jobs
from synthetic_media import build_glb

PATH = "art/hero/hero.glb"
PLACE = {"kind": "ring", "at": [0.1, 1.2, 0.3], "normal": [0, 0, 1], "faces": [{"part": 0, "name": "Тело", "ranges": [[3, 5], [9, 9]]}],
         "eye": {"position": [0, 1, 3], "target": [0, 1, 0]}, "words": "Здесь дырка"}
SHOT = b"\xff\xd8\xff\xe0" + b"0" * 64
JPEG = "data:image/jpeg;base64," + base64.b64encode(SHOT).decode()
LINE = {"points": [[0, 0, 0], [0, .5, 0], [0, 1, 0]]}


@pytest.fixture
def place(tmp_path):
    product, companion = tmp_path / "game", tmp_path / "bb"
    (product / PATH).parent.mkdir(parents=True)
    companion.mkdir()
    (product / PATH).write_bytes(build_glb()[0])
    return product, companion


def test_a_remark_lies_on_the_model_with_its_picture(place):
    product, companion = place
    got = inspect.mark(product, companion, PATH, PLACE, JPEG)
    one = got["marks"][0]
    assert (one["n"], one["state"], one["count"], one["words"], one["changed"]) == (1, "fix", 4, "Здесь дырка", False)
    assert (companion / one["picture"]).read_bytes() == SHOT
    assert inspect.read(product, companion, PATH) == got
    assert inspect.mark(product, companion, PATH, {**PLACE, "words": "И здесь"})["marks"][1]["n"] == 2
    assert [p.name for p in product.rglob("*") if p.is_file()] == ["hero.glb"], "the project was written into"


def test_a_number_is_never_given_twice_while_its_remark_stands(place):
    product, companion = place
    for words in ("раз", "два", "три"):
        got = inspect.mark(product, companion, PATH, {**PLACE, "words": words}, JPEG)
    gone = got["marks"][1]
    left = inspect.unmark(product, companion, PATH, gone["id"])
    assert [m["n"] for m in left["marks"]] == [1, 3] and not (companion / gone["picture"]).exists()
    assert (companion / got["marks"][0]["picture"]).is_file()
    assert [m["n"] for m in inspect.mark(product, companion, PATH, PLACE)["marks"]] == [1, 3, 4]


def test_a_new_file_makes_the_numbers_of_the_faces_old(place):
    product, companion = place
    inspect.mark(product, companion, PATH, PLACE)
    inspect.seams(product, companion, PATH, [LINE], [], 0)
    data = (product / PATH).read_bytes()
    (product / PATH).write_bytes(data + b"\0\0\0\0")
    os.utime(product / PATH, (2_000_000_000, 2_000_000_000))
    got = inspect.read(product, companion, PATH)
    assert got["marks"][0]["changed"] and got["seams"]["changed"]
    (product / PATH).unlink()
    assert inspect.read(product, companion, PATH)["marks"][0]["words"] == "Здесь дырка"   # the words stay, whatever becomes of the file
    with pytest.raises(ValueError, match="уже нет"):
        inspect.mark(product, companion, PATH, PLACE)


def test_only_the_owner_closes_a_remark(place):
    product, companion = place
    one = inspect.mark(product, companion, PATH, PLACE)["marks"][0]
    told = inspect.answer(product, companion, PATH, 1, "Дырку зашила", "agent:claude")["marks"][0]
    assert told["state"] == "check" and told["answer"]["by"] == "agent:claude"
    back = inspect.mark(product, companion, PATH, {"id": one["id"], "state": "fix", "words": "Ещё видно"})["marks"][0]
    assert (back["state"], back["words"], back["answer"]["text"]) == ("fix", "Ещё видно", "Дырку зашила")
    assert inspect.mark(product, companion, PATH, {"id": one["id"], "state": "done"})["marks"][0]["state"] == "done"
    with pytest.raises(ValueError, match="уже закрыл"):
        inspect.answer(product, companion, PATH, 1, "ещё раз", "agent:claude")
    with pytest.raises(ValueError, match="вернуть в работу или закрыть"):
        inspect.mark(product, companion, PATH, {"id": one["id"], "state": "check"})


@pytest.mark.parametrize("asked, words", [
    ({**PLACE, "words": "  "}, "хоть слово"), ({**PLACE, "at": [0, 1]}, "три числа"), ({**PLACE, "at": [0, 1, float("nan")]}, "три числа"), ({**PLACE, "kind": "cloud"}, "одно из"),
    ({**PLACE, "faces": [{"part": 0, "ranges": [[5, 3]]}]}, "неверно"), ({**PLACE, "faces": [{"part": 0, "ranges": [[i, i] for i in range(0, 60000, 2)]}]}, "слишком много"),
    ({**PLACE, "eye": None}, "три числа"), ("слова", "Нужна пометка"), ({"id": "m-нет", "state": "done"}, "нет")])
def test_what_is_no_remark_is_refused(place, asked, words):
    with pytest.raises(ValueError, match=words):
        inspect.mark(*place, PATH, asked)
    assert not inspect.counts(place[1])


@pytest.mark.parametrize("path", ["../secret.glb", "art/hero/readme.md", "", None, "C:/x.glb"])
def test_only_a_model_of_the_project_has_remarks(place, path):
    with pytest.raises(ValueError):
        inspect.mark(*place, path, PLACE)


def test_a_picture_that_is_no_picture_is_refused_and_leaves_no_remark(place):
    for bad in ("data:image/png;base64,AAAA", "data:image/jpeg;base64,%%%", "data:image/jpeg;base64," + base64.b64encode(b"text").decode(), 5):
        with pytest.raises(ValueError, match="Снимок пометки"):
            inspect.mark(*place, PATH, PLACE, bad)
    assert not list(place[1].rglob("*.jpg")) and not inspect.counts(place[1])


def test_two_windows_do_not_write_over_each_other(place):
    product, companion = place
    got = inspect.seams(product, companion, PATH, [LINE], [], 0)["seams"]
    assert got["version"] == 1 and got["own"] == [{"points": [[0.0, 0.0, 0.0], [0.0, 0.5, 0.0], [0.0, 1.0, 0.0]]}]
    with pytest.raises(jobs.Conflict):
        inspect.seams(product, companion, PATH, [], [], 0)
    inspect.seams(product, companion, PATH, [], [{**LINE, "loop": True}], 1)
    assert inspect.read(product, companion, PATH)["seams"]["gone"][0]["loop"] is True
    for bad in ([{"points": [[0, 0, 0]]}], [{"points": "линия"}], "линия"):
        with pytest.raises(ValueError):
            inspect.seams(product, companion, PATH, bad, [], 2)


def test_a_damaged_file_is_not_written_over(place):
    product, companion = place
    inspect.mark(product, companion, PATH, PLACE)
    file = next((companion / "mesh-check/looks").glob("*.json"))
    file.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="повреждён"):
        inspect.mark(product, companion, PATH, PLACE)
    assert file.read_text(encoding="utf-8") == "{" and inspect.counts(companion) == {}


def test_an_agent_reads_the_remarks_and_answers_them(place, monkeypatch):
    product, companion = place
    monkeypatch.setattr(mesh_check, "project_folders", lambda state, project: (product, companion))
    owner = lambda name, **more: mesh_check.action(name, {"project": "game", "path": PATH, **more}, None)  # noqa: E731
    owner("mark", mark=PLACE, picture=JPEG)
    owner("seams", own=[LINE], gone=[], version=0)
    overview = mesh_check.action("overview", {"project": "game"}, None)
    assert overview["said"] == {PATH: {"fix": 1, "check": 0, "done": 0, "seams": 1}}
    assert PATH in mesh_check.overview_view(overview, {})["said_on_models"]["models"]
    seen = mesh_check.look_view(owner("look"), {"project": "game"})
    one = seen["marks"][0]
    assert one["words"] == "Здесь дырка" and one["faces"][0]["ranges"] == [[3, 5], [9, 9]] and open(one["picture"], "rb").read() == SHOT
    assert seen["seams"]["own"][0]["points"][1] == [0, .5, 0] and "Blender" in seen["axes"]
    told = owner("answer", n=1, text="Зашила", author="claude")
    assert told["marks"][0]["answer"]["by"] == "agent:claude"
    mesh_check.configure(None)
    tool = jobs.TOOLS["mesh-check"]
    assert set(tool.agent_actions) == {"overview", "look", "answer"}   # what the owner decides stays his
    json.dumps(seen, ensure_ascii=False)


def test_a_sheet_comes_back_flat_and_a_broken_one_is_refused(place, monkeypatch):
    monkeypatch.setattr(mesh_check, "project_folders", lambda state, project: place)
    flat = lambda body: mesh_check.action("flatten", {"project": "game", "path": PATH, "mesh": base64.b64encode(body).decode()}, None)["flat"]  # noqa: E731
    bent = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (1, 0, -1), (1, 1, -1)]   # two squares at a right angle
    faces = [(0, 1, 2), (0, 2, 3), (1, 4, 5), (1, 5, 2)]
    body = struct.pack("<III", len(bent), len(faces), 0) + b"".join(struct.pack("<3f", *p) for p in bent) + b"".join(struct.pack("<3I", *f) for f in faces)
    got = base64.b64decode(flat(body))
    size, = struct.unpack_from("<I", got)
    uv = [struct.unpack_from("<2f", got, 4 + size + i * 8) for i in range(len(bent))]
    assert math.dist(uv[0], uv[4]) == pytest.approx(2, abs=.01) and math.dist(uv[0], uv[3]) == pytest.approx(1, abs=.01), "the angle is unrolled, the sizes stay"
    for broken in (b"", b"123", body[:-4]):
        with pytest.raises(ValueError):
            flat(broken)
    with pytest.raises(ValueError, match="не пришёл"):
        mesh_check.action("flatten", {"project": "game", "path": PATH}, None)


def test_seams_of_a_shredded_model_are_told_by_what_is_left(place, monkeypatch):
    product, companion = place
    monkeypatch.setattr(mesh_check, "project_folders", lambda state, project: (product, companion))
    look = lambda name, **more: mesh_check.action(name, {"project": "game", "path": PATH, **more}, None)  # noqa: E731
    look("seams", own=[LINE], gone=[], bare=True, version=0)
    assert look("look")["seams"]["bare"] is True
    told = mesh_check.look_view(look("look"), {"project": "game"})["seams"]
    assert told["own"][0]["points"] and "gone" not in told and told["all"].startswith("own — все швы"), told
    assert mesh_check.action("overview", {"project": "game"}, None)["said"][PATH]["seams"] >= 1
    look("seams", own=[], gone=[], bare=True, version=1)   # all of them are sewn up and nothing is drawn: that too is a word of his
    assert mesh_check.action("overview", {"project": "game"}, None)["said"][PATH]["seams"] >= 1


def test_what_an_agent_reads_never_grows_too_long(place, monkeypatch):
    """A model full of remarks and seams still answers; what did not fit is named and lies in the file the answer gives."""
    product, companion = place
    monkeypatch.setattr(mesh_check, "project_folders", lambda state, project: (product, companion))
    owner = lambda name, **more: mesh_check.action(name, {"project": "game", "path": PATH, **more}, None)  # noqa: E731
    broken = [{"part": 0, "name": "Тело", "ranges": [[i * 3, i * 3 + 1] for i in range(300)]}]
    for n in range(1, 121):
        owner("mark", mark={**PLACE, "words": f"{n}: " + "очень подробно о том, что здесь не так. " * 8, "faces": broken})
    for one in owner("look")["marks"][:3]:
        owner("mark", mark={"id": one["id"], "state": "done"})
    owner("seams", own=[{"points": [[i, k / 7, .123456] for k in range(12)]} for i in range(5000)], gone=[], version=0)
    told = mesh_check.look_view(owner("look"), {"project": "game"})
    assert len(json.dumps(told, ensure_ascii=False, separators=(",", ":"))) < 60_000 * .9
    here = [m["n"] for m in told["marks"]]
    assert here == sorted(here) and sorted(here + told["rest"]["n"]) == list(range(1, 121)), "none is passed over in silence"
    full = [m for m in told["marks"] if m["state"] == "fix"]
    assert len(full) > 25 and full[0]["faces"] == broken and isinstance(full[-1]["faces"], str), "the faces of the first ones, the words of many"
    assert "линий: 5000, точек: 60000" in told["seams"]["own"] and told["seams"]["all"]
    whole = json.loads(open(told["file"], encoding="utf-8").read())
    assert len(whole["marks"]) == 120 and len(whole["seams"]["own"]) == 5000


def test_a_remark_that_is_done_is_told_in_a_line(place, monkeypatch):
    product, companion = place
    monkeypatch.setattr(mesh_check, "project_folders", lambda state, project: (product, companion))
    owner = lambda name, **more: mesh_check.action(name, {"project": "game", "path": PATH, **more}, None)  # noqa: E731
    one = owner("mark", mark=PLACE)["marks"][0]
    owner("mark", mark={**PLACE, "words": "Ещё"})
    told = mesh_check.look_view(owner("mark", mark={"id": one["id"], "state": "done"}), {"project": "game"})
    assert told["marks"][0] == {"n": 1, "state": "done", "words": "Здесь дырка"} and told["marks"][1]["faces"] and "file" not in told and "rest" not in told


def test_what_was_said_of_the_former_file_is_known_for_it(place):
    """The file was written anew while the page still showed the former one: the numbers of the faces are of the former."""
    product, companion = place
    was = inspect.read(product, companion, PATH)["stamp"]
    (product / PATH).write_bytes((product / PATH).read_bytes() + b"\0\0\0\0")
    got = inspect.mark(product, companion, PATH, {**PLACE, "stamp": was})
    assert got["stamp"] != was and got["marks"][0]["changed"]
    assert inspect.seams(product, companion, PATH, [LINE], [], 0, seen=was)["seams"]["changed"]
    now = inspect.mark(product, companion, PATH, {**PLACE, "stamp": got["stamp"]})
    assert not now["marks"][1]["changed"] and not inspect.seams(product, companion, PATH, [LINE], [], 1, seen=got["stamp"])["seams"]["changed"]
    for wrong in (7, "", "../x", ["a"]):
        with pytest.raises(ValueError, match="Версия файла"):
            inspect.mark(product, companion, PATH, {**PLACE, "stamp": wrong})
