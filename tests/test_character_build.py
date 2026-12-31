"""The board of a character's build (V-143, BB-54): cells with takes the owner judges, from a picture or from a ready model to the file for a game.
The page itself: tests/test_build_page.mjs. The operations here are fakes that write small files; the real ones have tests of their own."""
import hashlib
import io
import json
import time
from typing import Optional

import pytest
import character_model as figure
from pydantic import BaseModel, Field

from buildbible.extensions.character import heads
from buildbible.extensions.dossier import build
from buildbible.extensions.motion_studio import glb_utils
from buildbible.extensions.workbench import dossier
from buildbible.onboarding import cards, conveyor, jobs, packages, pipelines
from buildbible.storage.safe_io import read_settled
from dossier_project import bare_model
from synthetic_media import build_glb, png_bytes
from test_dossier import _act, _id, shelves  # noqa: F401 (a fixture)
from test_pipelines import _wait


class Picture(BaseModel):
    prompt: str
    view: str = ""
    size: str = ""
    seed: int = 1
    part: str = ""


class Model(BaseModel):
    faces: int = 5000


class Nothing(BaseModel):
    pass


LOG = []
CHECKS = ("look", "poses", "show")      # what the program looks over by itself: when it comes does not matter to the order of the parts
SIDES = ["image_back", "image_left", "image_right"]


def _made(name, data, **more):
    def run(inputs, params, out):
        LOG.append((name, sorted(inputs), params.model_dump()))
        path = out / data[0]
        path.write_bytes(data[1](inputs, params))
        report = out / "report.json"
        report.write_text(json.dumps(more.get("report", {"state": "ok", "wrong": []})), encoding="utf-8")
        return {k: (path if k != "report" else report) for k in more["outputs"]}
    return run


@pytest.fixture
def board(shelves, monkeypatch):  # noqa: F811
    """The project of the dossier with the operations of the board replaced by quick ones."""
    companion, pid, state = shelves
    LOG.clear()
    jobs.ensure_loaded(state)   # or the first operation that is not there yet loads the real ones over these
    colour = lambda inputs, params: png_bytes(8, 8, lambda x, y: (params.seed * 40 % 255, len(params.prompt) % 255, 90))  # noqa: E731
    bones = lambda inputs, params: build_glb()[0]  # noqa: E731
    shape = lambda inputs, params: bare_model(height=1 + params.faces / 1e5 + sum(hashlib.sha256(p.read_bytes()).digest()[0] for p in inputs.values()) / 1e4)  # noqa: E731
    for op in (
        jobs.Operation("text-to-image", "Картинка", [], Picture, _made("draw", ("a.png", colour), outputs=["picture"]), ["picture"], derives=True, optional=["image"]),
        jobs.Operation("image-to-model", "Модель", ["image"], Model, _made("model", ("m.glb", shape), outputs=["model"]), ["model"], derives=True, optional=SIDES),
        jobs.Operation("motion-rig-character", "Скелет", ["mesh"], Nothing, _made("rig", ("r.glb", bones), outputs=["rigged_glb"]), ["rigged_glb"], derives=True),
        jobs.Operation("character-face", "Лицо", ["rigged"], Nothing, _made("face", ("f.glb", bones), outputs=["model"]), ["model"], derives=True),
        jobs.Operation("character-join", "Посадка", ["body", "head"], Nothing, _made("join", ("j.glb", lambda *_: bare_model(height=1.5)), outputs=["model"]), ["model"], derives=True),
        jobs.Operation("character-moves", "Движения", ["rigged"], Nothing, _made("moves", ("v.glb", bones), outputs=["model"]), ["model"], derives=True, optional=["motion"]),
        jobs.Operation("character-show", "Смотр", ["rigged"], Nothing, _made("show", ("w.mp4", lambda *_: b"film"), outputs=["film", "report"], report={"state": "warn", "notes": ["Лица нет"], "chapters": [{"id": "walk", "title": "Шаг", "at": 5.0, "seconds": 3.0, "state": "warn", "marks": [{"title": "Кожа сминается", "at": 6.2}]}]}), ["film", "report"], derives=True),
        jobs.Operation("character-pack", "Выгрузка", ["rigged"], Nothing, _made("pack", ("p.glb", bones), outputs=["model"]), ["model"], derives=True),
        jobs.Operation("character-mesh", "Осмотр", ["model"], Nothing, _made("look", ("x.txt", lambda *_: b"-"), outputs=["report"], report={"state": "warn", "wrong": ["Лишние обломки: 2"]}), ["report"], derives=True),
        jobs.Operation("character-poses", "Позы", ["model"], Nothing, _made("poses", ("s.png", lambda *_: png_bytes(8, 8, lambda x, y: (0, 0, 0))), outputs=["report", "sheet"]), ["report", "sheet"], derives=True),
    ):
        monkeypatch.setitem(jobs.OPERATIONS, op.id, op)
    monkeypatch.setattr(build.engines, "unread", lambda *_: {})       # or the ComfyUI of this computer is asked what it can read
    yield companion, pid, state, _id(state, pid, "character", "Кот")


def _asset(companion, name, data, ext="png"):
    made = jobs.add_asset_bytes(companion, "owner", name, f"{name}.{ext}", data)
    return f"{name}@{made['sha']}"


def _parts():
    """What was made, without what only looks it over."""
    return [one for one in LOG if one[0] not in CHECKS]


def _do(board, action="build", **payload):
    companion, pid, state, cat = board
    return _act(state, pid, action, name=cat, **payload)["build"]


def _ready(board, cell, status="review", takes=1):
    """The board when the latest take of the cell has come to this."""
    def now():
        c = _do(board)["cells"][cell]
        assert not any(t["status"] == "failed" for t in c["takes"][-1:]), c["takes"][-1]["error"]
        return c if len(c["takes"]) >= takes and c["takes"][-1]["status"] == status else None
    return _wait(now, what=f"{cell}: {status}")


def _person() -> bytes:
    """A figure on an even ground: a head, a neck, a body with arms, legs."""
    from PIL import Image, ImageDraw

    made = Image.new("RGB", (400, 600), (230, 230, 230))
    draw = ImageDraw.Draw(made)
    draw.ellipse((160, 40, 240, 140), fill=(190, 120, 90))
    draw.rectangle((185, 130, 215, 165), fill=(190, 120, 90))
    draw.rectangle((130, 160, 270, 360), fill=(60, 60, 140))
    for x in (90, 270):
        draw.rectangle((x, 170, x + 40, 340), fill=(60, 60, 140))
    for x in (140, 210):
        draw.rectangle((x, 350, x + 50, 570), fill=(40, 40, 60))
    out = io.BytesIO()
    made.save(out, "PNG")
    return out.getvalue()


def _drawn(board, cell, takes=1, **params):
    _do(board, "build_run", cell=cell, **({"params": params} if params else {}))
    _ready(board, cell, takes=takes)
    return [params for name, _, params in LOG if name == "draw"][-1]


def test_the_words_of_a_card_do_not_argue_with_the_picture(board):
    companion, *_, cat = board
    cards.set_field(companion, "owner", cat, "look", "Рыжий, в вязаной шапке")
    assert "Рыжий, в вязаной шапке." in _drawn(board, "body-front")["prompt"], "there is nothing but words yet"
    # he wears no cap on the picture: an engine that is told of it draws one
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", _person()))
    assert "шапке" not in _drawn(board, "body-front", takes=2)["prompt"] and "шапке" not in _drawn(board, "body-left")["prompt"]
    # what he writes on the board is said for these very drawings; the head follows the figure
    _do(board, "build_about", text="Синий шарф")
    assert "Синий шарф." in _drawn(board, "body-left", takes=2)["prompt"] and "шарф" not in _drawn(board, "head-front")["prompt"]


def test_a_head_is_drawn_from_the_head_of_the_figure(board):
    companion, *_ = board
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", _person()))
    made = _drawn(board, "head-front")
    left, top, right, bottom = map(float, made["part"].split())
    assert left < 160 / 400 and right > 240 / 400 and top < 40 / 600 and 145 / 600 < bottom < 230 / 600, "all of the head and the neck, and not the body"
    assert made["view"] == "голова спереди"
    # the side is drawn from the new head, which is a head already
    assert _drawn(board, "head-left")["part"] == "" and _drawn(board, "body-front")["part"] == ""
    # a picture no head is found on is shown whole
    _do(board, "build_input", input="picture", file=_asset(companion, "plain", png_bytes(8, 8, lambda x, y: (9, 9, 9))))
    _do(board, "build_skip", cell="body-front", on=True)
    assert _drawn(board, "head-front", takes=2)["part"] == ""


def _back(board, cell, comment, takes, **params):
    """The last take is sent back with a remark; what the next one is drawn by."""
    last = _do(board)["cells"][cell]["takes"][-1]
    _do(board, "build_verdict", cell=cell, take=last["id"], value="rejected", comment=comment, again=True, params=params)
    _ready(board, cell, takes=takes)
    return [params for name, _, params in LOG if name == "draw"][-1]


def test_a_picture_sent_back_is_drawn_by_the_words_of_now_and_all_his_remarks(board):
    companion, *_ = board
    _do(board, "build_about", text="Синий шарф")
    first = _drawn(board, "body-front")
    _do(board, "build_about", text="Зелёный шарф")
    second = _back(board, "body-front", "хвост длиннее", 2)
    assert second["prompt"] == first["prompt"].replace("Синий", "Зелёный") + " Исправить: хвост длиннее" and second["seed"] == first["seed"] + 1
    # he has said his word already: the next one is a run of its own, and it is told the same
    _do(board, "build_verdict", cell="body-front", take=_do(board)["cells"]["body-front"]["takes"][-1]["id"], value="approved")
    _do(board, "build_about", text="Красный шарф")
    third = _back(board, "body-front", "уши короче", 3)
    assert third["prompt"] == first["prompt"].replace("Синий", "Красный") + " Исправить: хвост длиннее Исправить: уши короче"
    assert _back(board, "body-front", "уши короче", 4)["prompt"] == third["prompt"], "one remark is not said twice in a row"
    # a file brought by hand has no description: the remark goes to the words of the board
    given = _do(board, "build_give", cell="body-left", file=_asset(companion, "side", _person()))["cells"]["body-left"]["takes"][-1]
    _do(board, "build_verdict", cell="body-left", take=given["id"], value="rejected", comment="без шляпы", again=True)
    _ready(board, "body-left", takes=2)
    told = [params for name, _, params in LOG if name == "draw"][-1]["prompt"]
    assert "Красный шарф." in told and told.endswith(" Исправить: без шляпы")


def test_a_description_written_by_hand_stays_when_the_picture_is_sent_back(board):
    assert _drawn(board, "body-front", prompt="Кот в сапогах")["prompt"] == "Кот в сапогах"
    _do(board, "build_about", text="Белый")
    assert _back(board, "body-front", "без шляпы", 2)["prompt"] == "Кот в сапогах Исправить: без шляпы"
    _do(board, "build_verdict", cell="body-front", take=_do(board)["cells"]["body-front"]["takes"][-1]["id"], value="approved")
    assert _back(board, "body-front", "усы", 3)["prompt"] == "Кот в сапогах Исправить: без шляпы Исправить: усы"
    # and he may write another one with the remark
    assert _back(board, "body-front", "не то", 4, prompt="Пёс")["prompt"] == "Пёс"
    assert _back(board, "body-front", "хвост", 5)["prompt"] == "Пёс Исправить: хвост"


def test_what_the_plan_says_now_goes_into_a_take_made_before_it(board, monkeypatch):
    """A take of an older plan was drawn from the whole figure: the next one is not, whichever way it is asked for."""
    companion, *_ = board
    look = heads.box
    monkeypatch.setattr(heads, "box", lambda path: None)
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", _person()))
    assert _drawn(board, "head-front")["part"] == ""
    monkeypatch.setattr(heads, "box", look)
    assert _back(board, "head-front", "", 2)["part"]


def test_a_build_that_goes_by_itself_begins_a_failed_drawing_with_the_words_of_now(board, monkeypatch):
    op = jobs.OPERATIONS["text-to-image"]

    def broken(inputs, params, out):
        raise ValueError("карта занята")

    monkeypatch.setitem(jobs.OPERATIONS, "text-to-image", jobs.Operation(op.id, op.title, [], Picture, broken, ["picture"], derives=True, optional=["image"]))
    _do(board, "build_about", text="Синий шарф")
    _do(board, "build_run", cell="body-front", params={"seed": 7})
    _wait(lambda: _do(board)["cells"]["body-front"]["state"] == "failed", what="it has failed")
    monkeypatch.setitem(jobs.OPERATIONS, "text-to-image", op)
    _do(board, "build_about", text="Зелёный шарф")
    _do(board, "build_go", on=True)
    _ready(board, "body-front", takes=2)
    drawn = next(params for name, _, params in LOG if name == "draw")
    assert "Зелёный шарф." in drawn["prompt"] and "Синий" not in drawn["prompt"] and drawn["seed"] == 7
    _do(board, "build_go", on=False)
    _wait(lambda: not any(t["status"] in pipelines.LIVE for c in _do(board)["cells"].values() for t in c["takes"]), what="nothing is made")


def test_a_picture_that_cannot_be_read_stops_the_build_and_does_not_close_the_board(board):
    companion, *_ = board
    _do(board, "build_input", input="picture", file=_asset(companion, "torn", _person()[:300]))
    _do(board, "build_skip", cell="body-front", on=True)
    with pytest.raises(ValueError, match="«Исходная картинка»: картинка не читается"):
        _do(board, "build_run", cell="head-front")
    _do(board, "build_go", on=True)
    b = _wait(lambda: (lambda b: b if not b["go"]["on"] else None)(_do(board)), what="the build stands")
    assert "Голова, спереди: «Исходная картинка»: картинка не читается" in b["go"]["why"]


def test_the_plans_are_whole():
    for path in build.PLANS.glob("*.json"):
        plan = build.plan_of(path.stem)
        assert plan["kind"] == path.stem and build.problems(plan) == []
        bad = json.loads(json.dumps(plan))
        bad["cells"][0]["inputs"] = {"image": ["later.picture"]}
        assert any("later.picture" in p for p in build.problems(bad)), "a source below the cell is not known yet"
        for frame in ({"field": "part", "input": "image", "what": "tail", "of": ["input.picture"]}, {"field": "part", "input": "image", "what": "head"}, {"field": "part", "input": "mesh", "what": "head", "of": ["input.picture"]}):
            bad = json.loads(json.dumps(plan))
            next(c for c in bad["cells"] if c.get("frame"))["frame"] = frame
            assert any(": frame" in p for p in build.problems(bad))
    assert build.plan_of("prop") is None and build.plan_of("../character") is None


def test_from_a_picture_to_a_skeleton_with_the_words_of_the_owner_between(board):
    companion, pid, state, _ = board
    b = _do(board)
    assert [s["id"] for s in b["stages"]] == ["views", "model", "join", "rig", "face", "test", "game"] and b["now"] == "views"
    # a character of one mesh, drawn from the front alone: that is for him to say, by himself it is made of a body and a head
    assert [(p["id"], p["on"]) for p in b["parts"]] == [("head", True)] and all(b["cells"][c]["must"] for c in ("body-back", "head-left", "model-head"))
    b = _do(board, "build_skip", cell="head", on=True)
    assert b["parts"][0]["on"] is False and {b["cells"][c]["state"] for c in b["parts"][0]["cells"]} == {"off"} == {b["cells"]["join"]["state"]}, "no head apart: nothing to join"
    for side in ("left", "right", "back"):
        _do(board, "build_skip", cell=f"body-{side}", on=True)
    assert b["cells"]["body-left"]["lacks"] == ["«Тело, спереди» или «Исходная картинка»"] and not b["cells"]["body-front"]["lacks"], "the front may be drawn from words alone"
    with pytest.raises(ValueError, match="сначала нужно"):
        _do(board, "build_run", cell="body-left")
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", png_bytes(8, 8, lambda x, y: (9, 9, 9))))
    _do(board, "build_about", text="Рыжий кот в синей куртке")
    _do(board, "build_run", cell="body-front")
    front = _ready(board, "body-front")
    assert front["state"] == "review" and front["current"]["id"] == front["takes"][0]["id"]
    assert LOG[0][1] == ["image"] and "Рыжий кот в синей куртке." in LOG[0][2]["prompt"], "the picture and the words about the character went into the drawing"
    # another take with his remark: the words go into the description, the variant is another
    _do(board, "build_verdict", cell="body-front", take=front["takes"][0]["id"], value="rejected", comment="хвост длиннее", again=True)
    front = _ready(board, "body-front", takes=2)
    assert [t["status"] for t in front["takes"]] == ["rejected", "review"] and front["takes"][0]["comment"] == "хвост длиннее"
    assert LOG[1][2]["prompt"].endswith("Исправить: хвост длиннее") and LOG[1][2]["seed"] == 2
    # the model starts from a drawing nobody has judged yet, and says so
    _do(board, "build_run", cell="model-body")
    model = _ready(board, "model-body")
    assert model["sources"]["image"]["from"] == "body-front.picture" and model["sources"]["image"]["draft"] is True
    checked = _wait(lambda: (lambda c: c if c.get("report") else None)(_do(board)["cells"]["model-body"]["takes"][-1].get("checks", {}).get("character-mesh", {})), what="the check of the mesh")
    assert checked["report"]["wrong"] == ["Лишние обломки: 2"], "the program looks a mesh over by itself"
    _do(board), _do(board)
    assert sum(name == "look" for name, *_ in LOG) == 1, "the same file is not looked over twice"
    # the word on the drawing does not make the model old: it is the same drawing
    _do(board, "build_verdict", cell="body-front", take=front["takes"][1]["id"], value="approved")
    model = _do(board)["cells"]["model-body"]
    assert model["takes"][-1]["stale"] == [] and model["sources"]["image"]["draft"] is False
    # another drawing does
    _do(board, "build_run", cell="body-front", params={"seed": 7})
    front = _ready(board, "body-front", takes=3)
    assert _do(board)["cells"]["model-body"]["takes"][-1]["stale"] == [], "a drawing that waits for a word does not replace the approved one"
    _do(board, "build_verdict", cell="body-front", take=front["takes"][-1]["id"], value="approved")
    assert _do(board)["cells"]["model-body"]["takes"][-1]["stale"] == ["Тело, спереди"]
    # and «again» then begins from the new one
    old = _do(board)["cells"]["model-body"]
    _do(board, "build_verdict", cell="model-body", take=old["takes"][-1]["id"], value="rejected", again=True, params={"faces": 9000})
    model = _ready(board, "model-body", takes=2)
    assert model["takes"][-1]["stale"] == [] and model["takes"][-1]["params"]["faces"] == 9000 and model["takes"][-1]["files"]["model"]["sha"] != old["takes"][-1]["files"]["model"]["sha"]
    b = _do(board, "build_verdict", cell="model-body", take=model["takes"][-1]["id"], value="approved")
    assert {s["id"]: s["state"] for s in b["stages"]} == {"views": "done", "model": "done", "join": "off", "rig": "empty", "face": "empty", "test": "empty", "game": "empty"} and b["now"] == "rig"
    _do(board, "build_run", cell="rig")
    rig = _ready(board, "rig")
    b = _do(board, "build_verdict", cell="rig", take=rig["takes"][-1]["id"], value="approved")
    # what is approved goes into the card, each step its own package
    assert [(s["step"], [f["role"] for f in s["files"]]) for s in b["save"]] == [("concept", ["view.front"]), ("mesh", ["mesh"])]
    # the drawing and the mesh were made of a picture he has brought, and nobody has said whose it is: that is asked, not taken for granted
    asked = _act(state, pid, "build_save", name=board[3])
    assert asked["saved"] == [] and [a["name"] for a in asked["asks"]] == ["sketch.png"] and len(asked["build"]["save"]) == 2
    with pytest.raises(ValueError, match="источник"):
        _act(state, pid, "build_save", name=board[3], whose={asked["asks"][0]["sha"]: {"origin": "outside"}})
    saved = _act(state, pid, "build_save", name=board[3], whose={asked["asks"][0]["sha"]: {"origin": "outside", "license": "CC BY 4.0", "source": "example.org/cat"}})
    assert [s["step"] for s in saved["saved"]] == ["concept", "mesh"] and saved["build"]["save"] == [] and "asks" not in saved
    package = packages.manifest(companion, board[3], saved["saved"][-1]["version"])["files"]
    assert {(f["license"], f["source"]) for f in package} == {("CC BY 4.0", "example.org/cat")}, "a file of another author is not written down as his own"
    steps = {s["id"]: s["state"] for s in cards.page(companion, board[3])["thing"]["steps"]}
    assert steps["concept"] == steps["mesh"] == "ok", steps
    with pytest.raises(ValueError, match="уже всё"):
        _do(board, "build_save")


def test_a_ready_model_goes_on_from_the_skeleton_and_a_rigged_one_from_the_face(board):
    companion = board[0]
    b = _do(board, "build_input", input="model", file=_asset(companion, "ready", bare_model(), "glb"))
    assert b["now"] == "rig" and b["cells"]["model-body"]["state"] == "off" and b["cells"]["rig"]["lacks"] == []
    assert b["cells"]["rig"]["sources"]["mesh"]["from"] == "input.model"
    assert [(s["id"], s["state"], s["given"]) for s in b["stages"]][:4] == [("views", "given", ["model"]), ("model", "given", ["model"]), ("join", "given", ["model"]), ("rig", "empty", [])], "a stage a ready model has passed is behind, not needless"
    b = _do(board, "build_input", input="rigged", file=_asset(companion, "boned", build_glb()[0], "glb"))
    assert b["cells"]["rig"]["state"] == "off" and b["cells"]["pack"]["sources"]["rigged"]["from"] == "input.rigged" and b["now"] == "face" or b["now"] == "game"
    b = _do(board, "build_input", input="rigged", file=None)
    assert b["now"] == "rig" and b["inputs"]["rigged"]["file"] is None
    with pytest.raises(ValueError, match="подходит модель GLB"):
        _do(board, "build_input", input="model", file=_asset(companion, "pic", png_bytes(8, 8, lambda x, y: (1, 2, 3))))


def test_a_movement_that_was_brought_makes_the_take_without_it_old(board):
    companion = board[0]
    _do(board, "build_input", input="rigged", file=_asset(companion, "boned", build_glb()[0], "glb"))
    _do(board, "build_run", cell="moves")
    cell = _ready(board, "moves")
    assert _parts()[-1][:2] == ("moves", ["rigged"]) and cell["takes"][0]["stale"] == []
    b = _do(board, "build_input", input="motion", file=_asset(companion, "dance", build_glb()[0], "glb"))
    assert b["cells"]["moves"]["takes"][0]["stale"] == ["Движение из файла"]
    _do(board, "build_run", cell="moves")
    cell = _ready(board, "moves", takes=2)
    assert _parts()[-1][:2] == ("moves", ["motion", "rigged"]) and cell["takes"][-1]["stale"] == []
    b = _do(board, "build_input", input="motion", file=None)
    assert b["cells"]["moves"]["takes"][-1]["stale"] == ["Движение из файла"] and b["cells"]["moves"]["takes"][0]["stale"] == []
    assert b["cells"]["pack"]["sources"]["rigged"]["from"] == "moves.model", "what goes to the game is the character with its movements"


def test_a_model_with_the_controls_of_its_rig_comes_with_the_bones_of_its_skin(board, tmp_path):
    """In an editor the constraints hold such a skeleton together; in a file there are none, and the hips would go down without the back."""
    companion = board[0]
    whole = figure.with_controls(figure.write(tmp_path / "one.glb", figure.parts(.4), bones=True), tmp_path / "rigged.glb").read_bytes()
    raw = _asset(companion, "raw", whole, "glb")
    for b, file in ((_do(board, "build_give", cell="rig", file=raw), lambda b: b["cells"]["rig"]["takes"][-1]["files"]["rigged_glb"]), (_do(board, "build_input", input="rigged", file=raw), lambda b: b["inputs"]["rigged"]["file"])):
        kept = file(b)
        doc = glb_utils.split_glb((companion / kept["path"].partition(":")[2]).read_bytes())[0]
        assert kept["ref"] != raw and kept["name"] == "raw.glb"
        assert {doc["nodes"][j]["name"] for j in doc["skins"][0]["joints"]} == {f"DEF-{n}" for n in figure.BONES}
    asset, _, sha = raw.partition("@")
    assert jobs._revision_file(companion, asset, sha).read_bytes() == whole, "what was brought stays as it is"


def test_a_model_without_bones_is_not_taken_for_a_rigged_one(board):
    """Taken silently, it would fail two steps later and nobody would know why."""
    companion = board[0]
    bare, boned = _asset(companion, "ready", bare_model(), "glb"), _asset(companion, "boned", build_glb()[0], "glb")
    for action, place in (("build_give", dict(cell="rig")), ("build_give", dict(cell="face")), ("build_give", dict(cell="pack")), ("build_input", dict(input="rigged"))):
        with pytest.raises(ValueError, match="нет костей"):
            _do(board, action, **place, file=bare)
    b = _do(board, "build")
    assert not b["cells"]["rig"]["takes"] and b["inputs"]["rigged"]["file"] is None, "nothing is written of a file that was refused"
    assert _do(board, "build_give", cell="rig", file=boned)["cells"]["rig"]["state"] == "approved"
    assert _do(board, "build_give", cell="model-body", file=bare)["cells"]["model-body"]["state"] == "approved"


def test_a_file_made_elsewhere_is_a_take_and_a_part_may_be_left_out(board):
    companion = board[0]
    ref = _asset(companion, "drawn", png_bytes(8, 8, lambda x, y: (5, 6, 7)))
    b = _do(board, "build_give", cell="head-front", file=ref, note="нарисовала сама")
    take = b["cells"]["head-front"]["takes"][0]
    assert (take["id"], take["status"], take["note"], take["given"]) == ("given/1", "approved", "нарисовала сама", True), "the owner's own file needs no second word"
    b = _do(board, "build_verdict", cell="head-front", take="given/1", value="rejected", comment="не то лицо")
    assert b["cells"]["head-front"]["state"] == "rejected" and b["cells"]["head-front"]["current"] is None
    b = _do(board, "build_skip", cell="head-back", on=True)
    assert b["cells"]["head-back"]["state"] == "off" and b["cells"]["head-back"]["skip"] is True
    assert _do(board, "build_skip", cell="head-back", on=False)["cells"]["head-back"]["state"] == "empty"
    for wrong, words in ((dict(cell="nose"), "нет части"), (dict(cell="head-front", take="given/9"), "дубля нет"), (dict(cell="head-front", take="x"), "дубл"), (dict(cell="head-front", take="given/1", value="ok"), "Оценка")):
        with pytest.raises(ValueError, match=words):
            _do(board, "build_verdict", **{"take": "given/1", "value": "approved", **wrong})


def test_an_agent_works_on_the_board_but_never_says_what_is_right(board):
    companion, pid, state, cat = board
    ask = lambda action, **payload: _act(state, pid, action, name=cat, author="claude", **payload)["build"]  # noqa: E731
    b = ask("build_give", cell="body-front", file=_asset(companion, "agents", png_bytes(8, 8, lambda x, y: (5, 5, 5))))
    assert b["cells"]["body-front"]["state"] == "review", "a file of an agent waits for the owner"
    ask("build_run", cell="model-body")
    assert _ready(board, "model-body")["takes"][0]["by"] == "agent:claude"
    _do(board, "build_input", input="picture", file=_asset(companion, "mine", png_bytes(8, 8, lambda x, y: (1, 1, 1))))
    with pytest.raises(PermissionError, match="выбрал владелец"):
        ask("build_input", input="picture", file=_asset(companion, "other", png_bytes(8, 8, lambda x, y: (2, 2, 2))))
    tool = next(t for t in jobs.TOOLS.values() if t.id == "dossier")
    assert {a for a in tool.agent_actions if a.startswith("build")} == {"build", "build_input", "build_run", "build_give", "build_go", "build_stop", "build_check"}
    told = tool.agent_actions["build"].view(_act(state, pid, "build", name=cat), {})
    cell = next(c for c in told["cells"] if c["cell"] == "model-body")
    assert cell["takes"][0]["status"] == "review" and next(c for c in told["cells"] if c["cell"] == "join")["waits_for"] == ["«Модель головы»"]


def test_what_is_made_can_be_stopped_and_a_failure_is_told(board, monkeypatch):
    gate = {"open": False}

    def slow(inputs, params, out):
        while not gate["open"]:
            jobs.check_cancelled()
            time.sleep(0.02)
        raise ValueError("сломалось")

    monkeypatch.setitem(jobs.OPERATIONS, "image-to-model", jobs.Operation("image-to-model", "Модель", ["image"], Model, slow, ["model"], derives=True))
    companion = board[0]
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", png_bytes(8, 8, lambda x, y: (9, 9, 9))))
    assert _do(board, "build_run", cell="model-body")["cells"]["model-body"]["state"] == "work"
    _do(board, "build_stop", cell="model-body")
    assert _wait(lambda: _do(board)["cells"]["model-body"]["state"] == "cancelled", what="stopped")
    gate["open"] = True
    _do(board, "build_run", cell="model-body")
    failed = _wait(lambda: (lambda c: c if c["state"] == "failed" else None)(_do(board)["cells"]["model-body"]), what="failed")
    assert failed["takes"][-1]["error"].endswith("сломалось") and next(s for s in _do(board)["stages"] if s["id"] == "model")["state"] == "back"


def _sketch(board, tone=9):
    return _do(board, "build_input", input="picture", file=_asset(board[0], f"sketch{tone}", png_bytes(8, 8, lambda x, y: (tone, tone, tone))))


def _one_mesh(board):
    """A character of one mesh, up to its skeleton; everything is approved."""
    _sketch(board)
    _do(board, "build_skip", cell="head", on=True)
    for cell in ("model-body", "rig"):
        _do(board, "build_run", cell=cell)
        _do(board, "build_verdict", cell=cell, take=_ready(board, cell)["takes"][-1]["id"], value="approved")


def test_he_may_change_his_mind_about_a_take_he_has_judged(board):
    """A run takes one word on a take; the board used to say «не ждёт оценки» to every other one."""
    _sketch(board)
    _do(board, "build_run", cell="body-front")
    one = _ready(board, "body-front")["takes"][0]["id"]
    _do(board, "build_verdict", cell="body-front", take=one, value="approved")
    _do(board, "build_verdict", cell="body-front", take=one, value="rejected", comment="хвост короче", again=True)
    cell = _ready(board, "body-front", takes=2)
    assert [(t["status"], t["comment"]) for t in cell["takes"]] == [("rejected", "хвост короче"), ("review", "")] and cell["current"]["id"] == cell["takes"][1]["id"]
    assert LOG[-1][2]["prompt"].endswith("Исправить: хвост короче") and LOG[-1][2]["seed"] == 2
    # and one he has sent back may still be the best
    _do(board, "build_verdict", cell="body-front", take=cell["takes"][1]["id"], value="rejected")
    b = _do(board, "build_verdict", cell="body-front", take=one, value="approved")
    assert b["cells"]["body-front"]["state"] == "approved" and b["cells"]["body-front"]["current"]["id"] == one and b["save"][0]["files"][0]["role"] == "view.front"
    saved = _act(board[2], board[1], "build_save", name=board[3], whose={a["sha"]: {"origin": "own"} for a in _act(board[2], board[1], "build_save", name=board[3])["asks"]})
    assert [s["step"] for s in saved["saved"]] == ["concept"]


def test_a_model_brought_later_is_the_one_that_is_built_from(board):
    """It used to lie on the board unused while the skeleton went on being made from the old mesh."""
    companion = board[0]
    _one_mesh(board)
    ready = _asset(companion, "ready", bare_model(height=3), "glb")
    b = _do(board, "build_input", input="model", file=ready)
    assert b["cells"]["rig"]["sources"]["mesh"]["from"] == "input.model" and b["cells"]["model-body"]["state"] == "off" and b["cells"]["model-body"]["takes"]
    assert {s["id"]: s["state"] for s in b["stages"]}["model"] == "given" and b["cells"]["rig"]["state"] == "old"
    # what he does by hand after that holds again: made anew, or an old take approved once more
    b = _do(board, "build_verdict", cell="model-body", take=b["cells"]["model-body"]["takes"][0]["id"], value="approved")
    assert b["cells"]["rig"]["sources"]["mesh"]["from"] == "model-body.model" and b["cells"]["rig"]["state"] == "approved"
    b = _do(board, "build_input", input="model", file=ready)
    _do(board, "build_run", cell="model-body", params={"faces": 9000})
    assert _ready(board, "model-body", takes=2)["state"] == "approved", "the approved one stands until he judges the new one"
    assert _do(board)["cells"]["rig"]["sources"]["mesh"]["from"] == "model-body.model"


def test_the_model_is_made_of_all_the_sides_there_are(board, monkeypatch):
    _do(board, "build_input", input="picture", file=_asset(board[0], "look", _person()))
    _do(board, "build_run", cell="body-front")
    first = _ready(board, "body-front")
    _do(board, "build_verdict", cell="body-front", take=first["takes"][-1]["id"], value="approved")
    _do(board, "build_run", cell="model-body")      # it does not wait for the sides
    alone = _ready(board, "model-body")
    assert set(alone["takes"][-1]["inputs"]) == {"image"} and [names for what, names, _ in LOG if what == "model"] == [["image"]] and not alone["lacks"]
    for side in ("left", "back"):
        _do(board, "build_run", cell=f"body-{side}")
        _ready(board, f"body-{side}")
    now = _do(board)["cells"]["model-body"]
    assert now["state"] == "review" and not now["takes"][-1]["stale"], "a model that is ready is not old because a new drawing has come"
    assert set(now["sources"]) == {"image", "image_left", "image_back"} and now["helps"] == ["image_left", "image_back", "image_right"]
    _do(board, "build_run", cell="model-body")
    both = _ready(board, "model-body", takes=2)["takes"][-1]
    assert set(both["inputs"]) == {"image", "image_left", "image_back"}
    # what it was made from has changed: now it is old
    _do(board, "build_run", cell="body-left", params={"seed": 5})
    _ready(board, "body-left", takes=2)
    old, new = _do(board)["cells"]["model-body"]["takes"]
    assert not old["stale"] and new["stale"] == ["Тело, слева"]
    # an engine that cannot read a side is not given it, and the page knows why
    monkeypatch.setattr(build.engines, "unread", lambda *_: {name: "нет файла весов" for name in SIDES})
    _do(board, "build_run", cell="model-body")
    assert set(_ready(board, "model-body", takes=3)["takes"][-1]["inputs"]) == {"image"}


def test_a_head_that_is_not_needed_any_more_goes_nowhere(board):
    companion = board[0]
    _do(board, "build_give", cell="model-body", file=_asset(companion, "body", bare_model(), "glb"))
    _do(board, "build_give", cell="model-head", file=_asset(companion, "head", bare_model(height=.4), "glb"))
    b = _do(board)
    assert b["save"] == [], "a body alone is no mesh of a character with a head of its own"
    _do(board, "build_run", cell="join")
    joined = _ready(board, "join")["takes"][0]["id"]
    b = _do(board, "build_verdict", cell="join", take=joined, value="approved")
    assert b["cells"]["rig"]["sources"]["mesh"]["from"] == "join.model" and b["save"][0]["files"][0]["title"] == "Голова на теле"
    b = _do(board, "build_skip", cell="head", on=True)
    assert b["cells"]["model-head"]["state"] == b["cells"]["join"]["state"] == "off" and b["cells"]["model-head"]["current"] is None and len(b["cells"]["join"]["takes"]) == 1
    assert b["cells"]["rig"]["sources"]["mesh"]["from"] == "model-body.model" and b["save"][0]["files"][0]["title"] == "Модель тела"
    b = _do(board, "build_skip", cell="head", on=False)
    assert b["cells"]["join"]["state"] == "approved" and b["cells"]["rig"]["sources"]["mesh"]["from"] == "join.model", "nothing of it was thrown away"


def test_what_is_made_of_the_old_is_not_done_and_is_not_offered_to_the_card(board):
    _one_mesh(board)
    for cell in ("face", "moves", "pack"):
        _do(board, "build_run", cell=cell)
        _do(board, "build_verdict", cell=cell, take=_ready(board, cell)["takes"][-1]["id"], value="approved")
    b = _do(board)
    assert "rig" in [s["step"] for s in b["save"]] and {s["id"]: s["state"] for s in b["stages"]}["game"] == "done"
    b = _do(board, "build_give", cell="model-body", file=_asset(board[0], "other", bare_model(height=2), "glb"))
    assert {s["id"]: s["state"] for s in b["stages"]} == {"views": "empty", "model": "done", "join": "off", "rig": "old", "face": "old", "test": "old", "game": "old"} and b["now"] == "views"
    assert b["cells"]["pack"]["takes"][0]["stale"] == ["Персонаж в движении"], "it is made of what is old itself"
    assert [s["step"] for s in b["save"]] == ["mesh"]


def test_an_agent_takes_back_nothing_the_owner_has_said(board, monkeypatch):
    companion, pid, state, cat = board
    ask = lambda action, **payload: _act(state, pid, action, name=cat, author="claude", **payload)["build"]  # noqa: E731
    gate = {"open": False}

    def slow(inputs, params, out):
        while not gate["open"]:
            jobs.check_cancelled()
            time.sleep(0.02)
        (out / "m.glb").write_bytes(bare_model())
        return {"model": out / "m.glb"}

    monkeypatch.setitem(jobs.OPERATIONS, "image-to-model", jobs.Operation("image-to-model", "Модель", ["image"], Model, slow, ["model"], derives=True))
    _sketch(board)
    _do(board, "build_skip", cell="head", on=True)
    drawn = _asset(companion, "drawn", png_bytes(8, 8, lambda x, y: (5, 6, 7)))
    for action, more in (("build_run", {}), ("build_give", {"file": drawn})):
        with pytest.raises(PermissionError, match="решил владелец"):
            ask(action, cell="head-front", **more)
    _do(board, "build_run", cell="model-body")
    with pytest.raises(PermissionError, match="запустил не ты"):
        ask("build_stop", cell="model-body")
    assert _do(board)["cells"]["model-body"]["state"] == "work"
    _do(board, "build_go", on=True)
    with pytest.raises(PermissionError, match="пустил владелец"):
        ask("build_go", on=False)
    ask("build_go", on=True)
    assert _do(board)["go"]["by"] == "owner", "the build he has started stays his"
    _do(board, "build_go", on=False)
    _do(board, "build_stop", cell="model-body")
    _wait(lambda: _do(board)["cells"]["model-body"]["state"] == "cancelled", what="stopped by the owner")
    for side in ("front", "left", "right", "back"):
        _do(board, "build_skip", cell=f"body-{side}", on=True)
    ask("build_go", on=True)
    b = _do(board)
    assert b["go"]["on"] is False and "остановлено" in b["go"]["why"], "what he has stopped an agent does not begin anew"
    # its own work it does stop
    ask("build_run", cell="model-body")
    ask("build_stop", cell="model-body")
    assert _wait(lambda: _do(board)["cells"]["model-body"]["state"] == "cancelled", what="stopped by the agent")
    gate["open"] = True


def test_a_look_that_was_cut_short_begins_again_and_a_failed_one_when_asked(board, monkeypatch):
    companion = board[0]
    looks = lambda: _do(board)["cells"]["model-body"]["takes"][-1].get("checks", {}).get("character-mesh", {})  # noqa: E731
    real, cut = jobs.start_job, []

    def start(*args, **kwargs):
        made = real(*args, **kwargs)
        if args[2] == "character-mesh" and (made["id"] in cut or not cut):      # the first one: BuildBible was closed in the middle of it
            cut.append(made["id"])
            return {**made, "status": "interrupted"}
        return made

    monkeypatch.setattr(jobs, "start_job", start)
    _do(board, "build_give", cell="model-body", file=_asset(companion, "body", bare_model(), "glb"))
    done = _wait(lambda: (lambda c: c if c.get("report") else None)(looks()), what="the second try")
    assert done["try"] == 1 and done["job"] not in cut
    _wait(lambda: sum(line[0] == "look" for line in LOG) == 2, what="the first one, only called cut short, writes its line too")
    monkeypatch.setattr(jobs, "start_job", real)
    _wait(lambda: jobs.job_state(companion, cut[0])["finished"], what="the first one is only said to be cut short: it ends too")

    def broken(inputs, params, out):
        LOG.append(("look", [], {}))
        raise ValueError("не хватило памяти")

    fine = jobs.OPERATIONS["character-mesh"]
    monkeypatch.setitem(jobs.OPERATIONS, "character-mesh", jobs.Operation("character-mesh", "Осмотр", ["model"], Nothing, broken, ["report"], derives=True))
    LOG.clear()
    b = _do(board, "build_give", cell="model-body", file=_asset(companion, "body2", bare_model(height=2), "glb"))
    failed = _wait(lambda: (lambda c: c if c.get("status") == "failed" else None)(looks()), what="failed")
    _do(board), _do(board)
    assert failed["error"].endswith("не хватило памяти") and LOG == [("look", [], {})], "it is not tried over and over"
    monkeypatch.setitem(jobs.OPERATIONS, "character-mesh", fine)
    take = b["cells"]["model-body"]["takes"][-1]["id"]
    _do(board, "build_check", cell="model-body", take=take, check="character-mesh")
    done = _wait(lambda: (lambda c: c if c.get("report") else None)(looks()), what="asked for again")
    _do(board, "build_check", cell="model-body", take=take, check="character-mesh")
    assert looks()["job"] == done["job"], "one that has ended well is not done twice"
    with pytest.raises(ValueError, match="character-mesh"):
        _do(board, "build_check", cell="model-body", take=take, check="character-poses")


def test_the_last_two_takes_are_filmed_and_an_agent_is_told_how_many_there_are(board):
    companion = board[0]
    for n in range(4):
        _do(board, "build_give", cell="moves", file=_asset(companion, f"walks{n}", build_glb(height=2 + n)[0], "glb"))
    films = lambda: [((t.get("checks") or {}).get("character-show") or {}).get("report") for t in _do(board)["cells"]["moves"]["takes"]]  # noqa: E731
    _wait(lambda: all(films()[-2:]), what="the films")
    assert [bool(r) for r in films()] == [False, False, True, True]
    seen = next(c for c in dossier.build_view({"build": _do(board)}, {})["cells"] if c["cell"] == "moves")
    assert (seen["takes_all"], len(seen["takes"])) == (4, 3)
    found = seen["takes"][-1]["found"][0]
    assert found["chapters"] == [{"chapter": "Шаг", "at": 5.0, "state": "warn", "marks": ["Кожа сминается, 6.2 с"]}] and found["notes"] == ["Лица нет"] and found["files"]["film"].endswith("w.mp4")


def test_the_take_on_the_screen_is_filmed_before_the_one_beside_it(board, monkeypatch):
    companion, real, asked = board[0], jobs.start_job, []

    def later(companion, by, operation, inputs, params, **more):
        if operation == "character-show":
            raise jobs.Conflict("машина занята")
        return real(companion, by, operation, inputs, params, **more)

    monkeypatch.setattr(jobs, "start_job", later)
    for n in range(3):
        b = _do(board, "build_give", cell="moves", file=_asset(companion, f"runs{n}", build_glb(height=2 + n)[0], "glb"))
    monkeypatch.setattr(jobs, "start_job", lambda companion, by, operation, inputs, params, **more: (asked.append((operation, *inputs.values())), real(companion, by, operation, inputs, params, **more))[1])
    _do(board)
    takes = [t["files"]["model"] for t in b["cells"]["moves"]["takes"]]
    assert [file for operation, file in asked if operation == "character-show"] == [f.get("made") or f["ref"] for f in (takes[2], takes[1])]


def test_places_on_an_old_model_do_not_go_into_the_new_one(board, monkeypatch):
    class Points(BaseModel):
        power: float = 1
        points: Optional[dict] = None

    monkeypatch.setitem(jobs.OPERATIONS, "character-face", jobs.Operation("character-face", "Лицо", ["rigged"], Points, _made("face", ("f.glb", lambda *_: build_glb()[0]), outputs=["model"]), ["model"], derives=True))
    companion = board[0]
    faces = lambda: [params for name, _, params in LOG if name == "face"]  # noqa: E731
    _do(board, "build_input", input="rigged", file=_asset(companion, "boned", build_glb()[0], "glb"))
    _do(board, "build_run", cell="face", params={"power": 1.5, "points": {"chin": [0, 1, 0]}})
    first = _ready(board, "face")["takes"][0]
    assert first["loose"] == []
    # of the same model they hold
    _do(board, "build_verdict", cell="face", take=first["id"], value="approved")
    _do(board, "build_verdict", cell="face", take=first["id"], value="rejected", again=True)
    assert _ready(board, "face", takes=2) and faces()[-1] == {"power": 1.5, "points": {"chin": [0, 1, 0]}}
    # of another they do not, whichever way the next one is asked for
    b = _do(board, "build_input", input="rigged", file=_asset(companion, "boned2", build_glb(height=3)[0], "glb"))
    now = b["cells"]["face"]["takes"][-1]
    assert now["loose"] == ["points"] and b["cells"]["face"]["tied"] == {"points": "rigged"}
    _do(board, "build_verdict", cell="face", take=now["id"], value="rejected", again=True)
    assert _ready(board, "face", takes=3) and faces()[-1] == {"power": 1.5, "points": None}


def test_a_press_tries_again_what_has_failed_and_the_row_of_takes_has_no_dead_end(board, monkeypatch):
    companion = board[0]
    broken = {"on": True}
    whole = jobs.OPERATIONS["image-to-model"].run

    def flaky(inputs, params, out):
        if broken["on"]:
            raise ValueError("память кончилась")
        return whole(inputs, params, out)

    monkeypatch.setitem(jobs.OPERATIONS, "image-to-model", jobs.Operation("image-to-model", "Модель", ["image"], Model, flaky, ["model"], derives=True))
    _do(board, "build_skip", cell="head", on=True)
    for side in ("left", "right", "back"):
        _do(board, "build_skip", cell=f"body-{side}", on=True)
    _do(board, "build_give", cell="body-front", file=_asset(companion, "drawn", png_bytes(8, 8, lambda x, y: (5, 6, 7))))
    stands = lambda: _wait(lambda: (lambda b: b if not b["go"]["on"] else None)(_do(board)), what="the build stands")  # noqa: E731
    for many in (1, 2):
        _do(board, "build_go", on=True)
        b = stands()
        assert "память кончилась" in b["go"]["why"] and len(b["cells"]["model-body"]["takes"]) == many, "one press is one try"
    broken["on"] = False
    _do(board, "build_go", on=True)
    b = stands()
    assert b["go"]["why"] == "" and b["cells"]["pack"]["state"] == "review"
    # the row holds so many; those that gave nothing go first, then those he has sent back, and what he has approved never
    monkeypatch.setattr(build, "RUNS", 3)
    good = b["cells"]["model-body"]["takes"][-1]["id"]
    _do(board, "build_verdict", cell="model-body", take=good, value="approved")
    for faces in (6000, 7000):
        _do(board, "build_run", cell="model-body", params={"faces": faces})
        last = _wait(lambda: (lambda t: t if t["status"] == "review" and t["params"]["faces"] == faces else None)(_do(board)["cells"]["model-body"]["takes"][-1]), what=str(faces))
    takes = _do(board)["cells"]["model-body"]["takes"]
    assert [t["params"]["faces"] for t in takes] == [20000, 6000, 7000] and takes[0]["id"] == good
    with pytest.raises(ValueError, match="отклоните лишние"):
        _do(board, "build_run", cell="model-body", params={"faces": 8000})
    _do(board, "build_verdict", cell="model-body", take=last["id"], value="rejected")
    assert [t["params"]["faces"] for t in _do(board, "build_run", cell="model-body", params={"faces": 8000})["cells"]["model-body"]["takes"]] == [20000, 6000, 8000]


def test_a_packed_model_is_refused_with_a_way_out(board):
    """Read as it stands it is a model of zeros: it used to pass and to come out as nothing three steps later."""
    doc, binary = glb_utils.split_glb(bare_model())
    doc["extensionsUsed"] = doc["extensionsRequired"] = ["KHR_draco_mesh_compression"]
    packed = glb_utils.join_glb(doc, binary)
    with pytest.raises(ValueError, match="сетка сжата .*без сжатия"):
        _do(board, "build_input", input="model", file=_asset(board[0], "packed", packed, "glb"))
    assert _do(board)["inputs"]["model"]["file"] is None
    at = doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"]
    glb_utils.read_accessor(doc, binary, at)
    del doc["accessors"][at]["bufferView"]
    with pytest.raises(ValueError, match="сжата"):
        glb_utils.read_accessor(doc, binary, at)


def test_a_file_of_any_name_is_taken_and_a_lost_one_does_not_close_the_board(board):
    companion = board[0]
    ref = _asset(companion, "Кот_Рыжий", bare_model(), "glb")
    b = _do(board, "build_input", input="model", file=ref)
    assert b["inputs"]["model"]["file"]["ref"] == ref and b["inputs"]["model"]["lost"] is False
    b = _do(board, "build_give", cell="body-front", file=_asset(companion, "Вид", png_bytes(8, 8, lambda x, y: (5, 6, 7))))
    for name in ("Кот_Рыжий", "Вид"):
        for path in (companion / "assets" / name / "revs").rglob("*.*"):
            if path.name != "meta.json":
                path.unlink()
    b = _do(board)
    assert b["inputs"]["model"] == {**b["inputs"]["model"], "file": None, "lost": True}
    take = b["cells"]["body-front"]["takes"][0]
    assert take["status"] == "failed" and "дайте его снова" in take["error"] and b["cells"]["body-front"]["current"] is None


def test_the_version_he_has_approved_goes_into_the_card_and_a_refusal_there_is_told(board, monkeypatch):
    companion, pid, state, cat = board
    old, new = bare_model(height=1), bare_model(height=2)
    _do(board, "build_skip", cell="head", on=True)
    first = _asset(companion, "cat", old, "glb")
    _do(board, "build_give", cell="model-body", file=first)
    second = jobs.add_asset_bytes(companion, "owner", "cat", "cat.glb", new, first.partition("@")[2])["sha"]
    b = _do(board, "build_give", cell="model-body", file=f"cat@{second}")
    b = _do(board, "build_verdict", cell="model-body", take="given/1", value="approved")
    assert b["cells"]["model-body"]["current"]["id"] == "given/1"
    asks = _act(state, pid, "build_save", name=cat)["asks"]
    own = {"whose": {a["sha"]: {"origin": "own"} for a in asks}}
    real = conveyor.step_action

    def refuses(companion, by, thing, step, action, *args, **kwargs):
        if action == "accept":
            raise conveyor.ConveyorError("Сначала закройте шаг «Концепт»")
        return real(companion, by, thing, step, action, *args, **kwargs)

    monkeypatch.setattr(conveyor, "step_action", refuses)
    got = _act(state, pid, "build_save", name=cat, **own)
    assert "Концепт" in got["saved"][0]["problem"] and [s["step"] for s in got["build"]["save"]] == ["mesh"], "it is not in the card yet, and the board does not say it is"
    monkeypatch.setattr(conveyor, "step_action", real)
    got = _act(state, pid, "build_save", name=cat)
    assert got["saved"][0]["problem"] is None and got["build"]["save"] == []
    file = next(f for f in packages.manifest(companion, cat, got["saved"][0]["version"])["files"] if f["role"] == "mesh")
    assert file["sha256"] == hashlib.sha256(old).hexdigest(), "the one he has approved, not the last that was loaded under this name"


def test_a_thing_out_of_work_and_a_damaged_record_say_so(board):
    companion, pid, state, cat = board
    with pytest.raises(ValueError, match="сборки пока нет"):
        _act(state, pid, "build", name=_id(state, pid, "prop", "Чашка"))
    _do(board, "build_about", text="кот")
    path = next((companion / "builds").glob("*.json"))
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError, match="повреждён"):
        _do(board)


def test_many_runs_are_read_at_once_and_a_take_of_a_job_is_an_input(board):
    companion = board[0]
    one = pipelines.start_gated(companion, "owner", "text-to-image", {}, {"prompt": "a"})
    two = pipelines.start_gated(companion, "owner", "text-to-image", {}, {"prompt": "b"})
    done = _wait(lambda: (lambda s: s if all(r["steps"][0]["takes"][0]["status"] == "review" for r in s) else None)(pipelines.run_states(companion, [one["id"], two["id"]])), what="both")
    assert [r["id"] for r in done] == [one["id"], two["id"]] and pipelines.run_states(companion, []) == []
    take = done[0]["steps"][0]["takes"][0]
    ref = f"job:{take['job']}/picture@{take['outputs']['picture']['sha']}"
    assert pipelines.start_gated(companion, "owner", "image-to-model", {"image": ref}, {})["inputs"] == {"image": ref}
    with pytest.raises(ValueError):
        pipelines.start_gated(companion, "owner", "image-to-model", {"image": ref[:-3] + "000"}, {})


def test_one_press_goes_from_a_picture_to_the_file_for_a_game_and_approves_nothing(board):
    companion, pid, state, cat = board
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", png_bytes(8, 8, lambda x, y: (9, 9, 9))))
    b = _do(board, "build_go", on=True)
    assert b["go"]["on"] is True
    kept = lambda: json.loads(read_settled(next((companion / "builds").glob("t-*.json"))))  # noqa: E731
    _wait(lambda: not kept()["go"]["on"], what="the end of the build, with nobody looking at the page")
    assert [name for name, *_ in _parts()] == ["draw"] * 8 + ["model"] * 2 + ["join", "rig", "face", "moves", "pack"], "every part once: a body and a head from four sides"
    b = _do(board)
    assert b["go"]["on"] is False and b["go"]["why"] == "" and {s["state"] for s in b["stages"]} == {"wait"}
    # the owner sends the skeleton back: what was made from it is told to be old, and one press makes it anew from the new one
    rig = b["cells"]["rig"]["takes"][-1]
    _do(board, "build_verdict", cell="rig", take=rig["id"], value="rejected")
    b = _do(board, "build_go", on=True)
    assert _do(board)["go"]["on"] is False and "отклонён" in _do(board)["go"]["why"], "a part he sent back is not made behind his back"


def test_a_part_made_before_its_start_is_written_down_does_not_leave_the_build_standing(board, monkeypatch):
    """The end of a job is told once. It comes while the start of the same job is still being written down, and nobody has the page open."""
    companion = board[0]
    real, slow = pipelines.start_gated, []

    def start(*args, **kwargs):
        made = real(*args, **kwargs)
        if not slow:
            slow.append(made["steps"][0]["takes"][0]["job"])
            _wait(lambda: jobs.job_state(companion, slow[0])["finished"], what="the first drawing")
            time.sleep(0.5)     # those who were told of its end have come by now
        return made

    monkeypatch.setattr(pipelines, "start_gated", start)
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", png_bytes(8, 8, lambda x, y: (9, 9, 9))))
    build.go(companion, "owner", board[3], True)
    build.read(companion, board[3], board[2])
    kept = lambda: json.loads(read_settled(next((companion / "builds").glob("t-*.json"))))  # noqa: E731
    _wait(lambda: not kept()["go"]["on"], what="the end of the build")
    assert slow and _parts()[-1][0] == "pack"


def test_one_press_makes_a_character_of_one_mesh_when_he_wants_no_head_apart(board):
    companion = board[0]
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", png_bytes(8, 8, lambda x, y: (9, 9, 9))))
    _do(board, "build_skip", cell="head", on=True)
    _do(board, "build_go")
    b = _wait(lambda: (lambda b: b if not b["go"]["on"] else None)(_do(board)), what="the end of the build")
    assert [name for name, *_ in _parts()] == ["draw"] * 4 + ["model", "rig", "face", "moves", "pack"]
    assert {s["id"]: s["state"] for s in b["stages"]}["join"] == "off" and b["cells"]["rig"]["sources"]["mesh"]["from"] == "model-body.model"


def test_a_build_that_goes_by_itself_spends_no_money_and_tells_what_failed(board, monkeypatch):
    companion = board[0]

    class Paid(Model):
        engine: str = Field("own", json_schema_extra={"enum": ["own", "dear"], "enum_paid": {"dear": "40 кредитов"}})

    made = _made("model", ("m.glb", lambda inputs, params: bare_model(height=1 + inputs["image"].stat().st_size / 1e4)), outputs=["model"])
    monkeypatch.setitem(jobs.OPERATIONS, "image-to-model", jobs.Operation("image-to-model", "Модель", ["image"], Paid, made, ["model"], derives=True))
    _do(board, "build_input", input="picture", file=_asset(companion, "sketch", png_bytes(8, 8, lambda x, y: (9, 9, 9))))
    assert _do(board)["operations"]["image-to-model"]["fields"]["engine"]["enum_paid"] == {"dear": "40 кредитов"}, "the page knows what costs money"
    _do(board, "build_run", cell="model-body", params={"engine": "dear"})
    _ready(board, "model-body")
    _do(board, "build_give", cell="body-front", file=_asset(companion, "other", png_bytes(40, 40, lambda x, y: (x, y, 6))))
    _do(board, "build_go", on=True)
    b = _wait(lambda: (lambda b: b if not b["go"]["on"] else None)(_do(board)), what="the build stands")
    assert "платным движком" in b["go"]["why"] and len(b["cells"]["model-body"]["takes"]) == 1


def test_a_fresh_take_goes_before_an_approved_one_of_an_old_source():
    take = lambda n, status, stale=(): {"id": f"r/{n}", "status": status, "at": f"2026-01-0{n}", "said_at": None, "files": {"model": {}}, "stale": list(stale)}  # noqa: E731
    now = lambda *takes: build._current(list(takes), "model")["id"]  # noqa: E731
    assert now(take(1, "approved"), take(2, "review")) == "r/1", "the owner's word holds until he says another"
    assert now(take(1, "approved", ["Модель тела"]), take(2, "review")) == "r/2", "a skeleton of the old body is no skeleton of the new one"
    assert now(take(1, "approved", ["Модель тела"]), take(2, "review", ["Модель тела"])) == "r/1"


def test_a_take_tells_what_its_operation_wrote_and_the_card_fills_the_next_one(board, monkeypatch):
    class Size(BaseModel):
        height: Optional[float] = None

    told = {"state": "ok", "rows": [{"id": "height", "title": "Рост", "value": "0,70 м"}]}
    monkeypatch.setitem(jobs.OPERATIONS, "character-pack", jobs.Operation("character-pack", "Выгрузка", ["rigged"], Size, _made("pack", ("p.glb", lambda *_: build_glb()[0]), outputs=["model", "report"], report=told), ["model", "report"], derives=True))
    companion, _, _, cat = board
    build.set_input(companion, "owner", cat, "rigged", _asset(companion, "ready", build_glb()[0], "glb"))
    assert _do(board)["cells"]["pack"]["card"] == {"height": 0.7} and _do(board)["cells"]["face"]["card"] == {}
    _do(board, "build_run", cell="pack")
    cell = _ready(board, "pack")
    assert cell["takes"][0]["report"] == told and cell["current"]["report"] == told and LOG[-1][2] == {"height": 0.7}
    # what he sets himself goes before the card
    _do(board, "build_run", cell="pack", params={"height": 1.2})
    assert _ready(board, "pack", takes=2)["takes"][-1]["params"]["height"] == 1.2 and LOG[-1][2] == {"height": 1.2}
