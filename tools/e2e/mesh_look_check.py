"""The large screen of «Проверка модели» (V-182) in real Chromium over a real Studio with a throwaway project: the model stands in the middle and
turns, its seams have the same colours on it and on its unfolding, faces that look inside are named, a place under the mouse is shown on both.

    python -m pytest tools/e2e/mesh_look_check.py -q -p no:cacheprovider

With BUILDBIBLE_REAL_MODEL=<a .glb> the pictures of BUILDBIBLE_SHOTS are taken of that model.
"""
from __future__ import annotations

import io
import json
import math
import os
import struct
import sys
import time
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from buildbible.onboarding.route import set_route  # noqa: E402
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, owner_page, running  # noqa: E402
from synthetic_media import png_bytes  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")
REAL = os.environ.get("BUILDBIBLE_REAL_MODEL")
BARREL = "art/barrel/models/barrel.glb"
CRATE = "art/crate/models/crate.glb"
AROUND, HIGH = 24, 8


def _barrel(turned=()):
    """A barrel of quads: its side is one island with a seam from top to bottom, the lids are two islands more. ``turned`` — quads of the side that look inside."""
    at, uv, faces = [], [], []
    radius = lambda t: .3 + .08 * math.sin(t * math.pi)  # noqa: E731
    for j in range(HIGH + 1):
        for i in range(AROUND + 1):
            a, t = i / AROUND * 2 * math.pi, j / HIGH
            at.append((radius(t) * math.sin(a), t, radius(t) * math.cos(a))); uv.append((.02 + .96 * i / AROUND, .98 - .56 * t))
    for j in range(HIGH):
        for i in range(AROUND):
            a = j * (AROUND + 1) + i
            quad = (a, a + 1, a + AROUND + 2, a + AROUND + 1)
            faces.append(quad[::-1] if j * AROUND + i in turned else quad)
    for top in (False, True):
        mid, first = len(at), len(at) + 1
        cx, cy, y = (.75, .2, 1.) if top else (.25, .2, 0.)
        at.append((0, y, 0)); uv.append((cx, cy))
        for i in range(AROUND):
            a = i / AROUND * 2 * math.pi
            at.append((.3 * math.sin(a), y, .3 * math.cos(a))); uv.append((cx + .17 * math.sin(a), cy + .17 * math.cos(a)))
        for i in range(0, AROUND, 2):  # the lid too is of quads: the middle and three points of the rim
            rim = [first + (i + k) % AROUND for k in range(3)]
            faces.append((mid, *rim) if top else (mid, *rim[::-1]))
    index = [v for a, b, c, d in faces for v in (a, b, c, a, c, d)]
    return at, uv, index


def _packed(doc, chunks):
    """A .glb of this description, a view of the buffer for a chunk."""
    views, body = [], b""
    for chunk in chunks:
        views.append({"buffer": 0, "byteOffset": len(body), "byteLength": len(chunk)}); body += chunk + b"\0" * (-len(chunk) % 4)
    text = json.dumps({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], **doc, "bufferViews": views, "buffers": [{"byteLength": len(body)}]}).encode()
    text += b" " * (-len(text) % 4)
    return struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(body)) + struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(body), b"BIN\0") + body


def _glb(at, uv, index, picture):
    chunks = [b"".join(struct.pack("<3f", *p) for p in at), b"".join(struct.pack("<2f", *p) for p in uv), b"".join(struct.pack("<H", i) for i in index), picture]
    low, high = [min(p[k] for p in at) for k in range(3)], [max(p[k] for p in at) for k in range(3)]
    doc = {"nodes": [{"mesh": 0, "name": "Бочка"}],
           "meshes": [{"name": "Бочка", "primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}],
           "materials": [{"name": "дерево", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0}}], "textures": [{"source": 0}], "images": [{"bufferView": 3, "mimeType": "image/png"}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(at), "type": "VEC3", "min": low, "max": high}, {"bufferView": 1, "componentType": 5126, "count": len(uv), "type": "VEC2"},
                         {"bufferView": 2, "componentType": 5123, "count": len(index), "type": "SCALAR"}]}
    return _packed(doc, chunks)


def _crate():
    """Two boxes of different materials, one on the other; the file itself lays the pair out three times (EXT_mesh_gpu_instancing). No picture inside."""
    def box(low, high, left):
        at, uv, index = [], [], []
        for k, (axis, side) in enumerate((a, s) for a in range(3) for s in (0, 1)):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            for i, (p, q) in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
                point = [0., 0., 0.]
                point[axis], point[u], point[v] = (low, high)[side][axis], (low, high)[p][u], (low, high)[q][v]
                at.append(point); uv.append((left + .01 + (k % 3) * .16 + p * .14, .02 + (k // 3) * .5 + q * .4))
            index += [k * 4 + i for i in ((0, 1, 2, 0, 2, 3) if side else (0, 2, 1, 0, 3, 2))]
        return at, uv, index

    chunks, accessors, primitives = [], [], []

    def put(data, kind, component, count, **more):
        accessors.append({"bufferView": len(chunks), "componentType": component, "count": count, "type": kind, **more}); chunks.append(data)
        return len(accessors) - 1

    for m, (at, uv, index) in enumerate((box((-.3, 0, -.3), (.3, .6, .3), 0), box((-.2, .6, -.2), (.2, .9, .2), .5))):
        low, high = [min(p[k] for p in at) for k in range(3)], [max(p[k] for p in at) for k in range(3)]
        primitives.append({"attributes": {"POSITION": put(b"".join(struct.pack("<3f", *p) for p in at), "VEC3", 5126, len(at), min=low, max=high),
                                          "TEXCOORD_0": put(b"".join(struct.pack("<2f", *p) for p in uv), "VEC2", 5126, len(uv))},
                           "indices": put(b"".join(struct.pack("<H", i) for i in index), "SCALAR", 5123, len(index)), "material": m})
    where = put(b"".join(struct.pack("<3f", x, 0, 0) for x in (-1, 0, 1)), "VEC3", 5126, 3)
    return _packed({"nodes": [{"mesh": 0, "name": "Ящик", "extensions": {"EXT_mesh_gpu_instancing": {"attributes": {"TRANSLATION": where}}}}], "meshes": [{"name": "Ящик", "primitives": primitives}],
                    "materials": [{"name": "доски"}, {"name": "крышка"}], "accessors": accessors, "extensionsUsed": ["EXT_mesh_gpu_instancing"]}, chunks)


def _files():
    picture = png_bytes(256, 256, lambda x, y: (176, 128, 84) if (x // 16 + y // 16) % 2 else (150, 106, 68))
    real = {"art/hero/models/hero.glb": Path(REAL).read_bytes()} if REAL else {}
    return {BARREL: _glb(*_barrel(turned=(30, 31, 32)), picture), "art/barrel/card.json": json.dumps({"id": "barrel", "name": "Бочка", "kind": "prop", "size_m": [.76, .76, 1]}, ensure_ascii=False).encode(),
            CRATE: _crate(), "art/crate/models/crate_basecolor.png": picture, **real}


class Stand:
    def __init__(self, page, product, companion, project):
        self.page, self.product, self.companion, self.project = page, product, companion, project
        self.frame = page.frame_locator(".tv-shop-frame")
        self.node, self.panel, self.map = self.frame.locator(".ms"), self.frame.locator(".ms-panel"), self.frame.locator(".ms-map")
        self.hint, self.canvas = self.frame.locator(".ms-hint"), self.frame.locator(".ms-scene .k-model-canvas")

    def open(self, path=BARREL):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'mesh-check')")
        self.page.evaluate("([p, open]) => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'mesh-check'), { project: p, open })", [self.project, f"product:{path}"])
        expect(self.frame.locator(".mc-look .k-model-said")).to_be_hidden(timeout=30000)
        self.button("Осмотреть и пометить").click()
        self.ready()

    def ready(self):
        expect(self.panel.get_by_role("heading", name="Развёртка")).to_be_visible(timeout=60000)

    def button(self, words, inside=None):
        return (inside or self.frame).get_by_role("button", name=words, exact=True)

    def check(self, words):
        return self.panel.locator(".k-check").filter(has_text=words).locator("input")

    def facts(self):
        return dict(self.panel.locator(".ms-facts").last.evaluate("dl => [...dl.querySelectorAll('dt')].map(t => [t.textContent, t.nextElementSibling.textContent])"))

    def box(self):
        return self.canvas.bounding_box()

    def at(self, x, y):
        """A point of the window with the model, in shares of its sides."""
        b = self.box()
        return b["x"] + b["width"] * x, b["y"] + b["height"] * y

    def colours(self, where=None):
        """How many points of each seam colour are seen on the model (or on the unfolding)."""
        script = """node => { const c = node.matches('canvas') ? node : node.querySelector('canvas'), t = document.createElement('canvas'); t.width = c.width; t.height = c.height; const g = t.getContext('2d'); g.drawImage(c, 0, 0);
          const d = g.getImageData(0, 0, t.width, t.height).data, tones = [[255, 79, 184], [181, 140, 255], [255, 138, 92], [143, 214, 107], [237, 219, 92], [255, 64, 51]], out = tones.map(() => 0);
          for (let i = 0; i < d.length; i += 4) tones.forEach((q, k) => { if (Math.abs(d[i] - q[0]) + Math.abs(d[i + 1] - q[1]) + Math.abs(d[i + 2] - q[2]) < 24) out[k] += 1; }); return out; }"""
        return (where or self.canvas).evaluate(script)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        yield chromium
        chromium.close()


@pytest.fixture
def stand(browser, tmp_path):
    product, companion = tmp_path / "game", tmp_path / "bb"
    files = _files()
    with running(tmp_path) as studio, owner_page(browser, studio, product, companion, files) as (page, project):
        open_project(page, project)
        yield Stand(page, product, companion, project)
    assert {p.relative_to(product).as_posix(): p.read_bytes() for p in product.rglob("*") if p.is_file()} == files, "the project was written into"


def _until(check, what, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(.1)
    raise AssertionError(what)


def test_the_model_stands_large_with_its_seams_and_its_unfolding(stand):
    stand.open()
    expect(stand.frame.locator(".mc-list")).to_be_hidden()
    expect(stand.node.locator(".ms-chip")).to_contain_text("развёртка есть")
    assert stand.facts()["Островов"] == "3"
    expect(stand.map).to_be_visible()
    _until(lambda: max(stand.colours()[:5]) > 60, "no seam is seen on the model")
    on_model, on_map = stand.colours()[:5], stand.colours(stand.map.locator("canvas"))[:5]
    assert all(on_map[k] > 60 for k, n in enumerate(on_model) if n > 60), (on_model, on_map)
    stand.check("Швы развёртки").uncheck()
    _until(lambda: max(stand.colours()[:5]) < 20, "the seams are still there")
    # three quads look inside: six triangles
    expect(stand.panel.locator(".k-check").filter(has_text="Вывернутые грани (6)")).to_be_visible()


def test_a_place_leads_from_the_model_to_the_unfolding_and_back(stand):
    stand.open()
    page = stand.page
    page.mouse.move(*stand.at(.5, .5)); page.mouse.down(); page.mouse.up()
    expect(stand.hint).to_contain_text("остров")
    said = stand.hint.text_content()
    b = stand.map.locator("canvas").bounding_box()
    page.mouse.click(b["x"] + b["width"] * .75, b["y"] + b["height"] * .2)   # the upper lid
    _until(lambda: stand.hint.text_content() != said, "the place on the unfolding was not told about")
    time.sleep(.6)
    page.mouse.move(*stand.at(.5, .5)); page.mouse.down(); page.mouse.up()   # the camera has come to that place: it is in the middle now
    lid = stand.hint.text_content()
    page.mouse.click(b["x"] + b["width"] * .75, b["y"] + b["height"] * .2)
    assert lid.split(",")[1] == stand.hint.text_content().split(",")[1]


def test_the_list_comes_back_as_it_was(stand):
    stand.open()
    stand.button("К списку", stand.node).click()
    expect(stand.node).to_be_hidden()
    expect(stand.frame.locator(".mc-look .k-model-canvas canvas")).to_be_visible()
    stand.button("Осмотреть и пометить").click()
    stand.ready()
    assert stand.facts()["Островов"] == "3"


def _tool(stand, words):
    stand.node.locator(".ms-tool").filter(has_text=words).click()


def _write(stand, words):
    box = stand.frame.locator(".ms-box")
    expect(box).to_be_visible()
    box.locator("textarea").fill(words)
    stand.button("Сохранить", box).click()
    expect(box).to_be_hidden()


def _drag(stand, points, steps=6):
    mouse = stand.page.mouse
    mouse.move(*stand.at(*points[0])); mouse.down()
    for p in points[1:]:
        mouse.move(*stand.at(*p), steps=steps)
    mouse.up()


def _ring(x, y, r=.07, n=14):
    return [(x + r * math.cos(i / n * 2 * math.pi) * .6, y + r * math.sin(i / n * 2 * math.pi)) for i in range(n)]


def _kept(stand):
    files = list((stand.companion / "mesh-check" / "looks").glob("*.json"))
    return json.loads(files[0].read_text("utf-8"))["marks"] if files else []


def test_a_place_is_pressed_and_ringed_and_the_words_belong_to_it(stand):
    stand.open()
    marks = stand.frame.locator(".ms-marks")
    _tool(stand, "Пометка")
    stand.page.mouse.click(*stand.at(.5, .5))
    _write(stand, "Здесь вмятина")
    expect(marks.get_by_role("heading")).to_have_text("Пометки (1)")
    _drag(stand, _ring(.5, .35))
    _write(stand, "Шов заметен спереди")
    expect(marks.get_by_role("heading")).to_have_text("Пометки (2)")
    first, second = _kept(stand)
    assert (first["kind"], first["count"], first["words"], first["state"]) == ("point", 2, "Здесь вмятина", "fix"), first
    assert abs(math.hypot(first["at"][0], first["at"][2]) - .37) < .03 and first["normal"][2] > .7, "the place is on the front of the barrel"
    assert second["kind"] == "ring" and second["count"] >= 4 and second["count"] % 2 == 0, second
    for m in (first, second):
        assert (stand.companion / m["picture"]).read_bytes()[:3] == b"\xff\xd8\xff"
    expect(stand.frame.locator(".ms-pin")).to_have_count(2)
    # beside the model the ring takes nothing, and nothing is written down
    _drag(stand, _ring(.12, .3, .04))
    expect(stand.hint).to_contain_text("не попало ни одной грани")
    expect(stand.frame.locator(".ms-box")).to_be_hidden()
    # the list tells how many wait
    stand.button("К списку", stand.node).click()
    expect(stand.frame.locator('.mc-badge[data-said="fix"]')).to_have_text("2")


def test_faces_are_painted_with_a_brush_and_picked_one_by_one(stand):
    stand.open()
    _tool(stand, "Кисть")
    _drag(stand, [(.45, .5), (.55, .5)])
    chosen = stand.node.locator(".ms-chosen")
    expect(chosen).to_be_visible()
    many = int(chosen.text_content().split()[1])
    _tool(stand, "Грань")
    stand.page.mouse.click(*stand.at(.5, .5))   # a chosen face is let go
    expect(chosen).to_contain_text(f"Выбрано: {many - 1} ")
    stand.page.mouse.click(*stand.at(.5, .5))
    expect(chosen).to_contain_text(f"Выбрано: {many} ")
    stand.page.keyboard.press("Enter")
    _write(stand, "Полигонов здесь слишком много")
    mark, = _kept(stand)
    assert mark["kind"] == "faces" and mark["count"] == many * 2, (mark["count"], many)
    expect(chosen).to_be_hidden()
    stand.page.mouse.click(*stand.at(.5, .5))
    stand.page.keyboard.press("Escape")
    expect(chosen).to_be_hidden()


def test_unsent_words_wait_and_go_to_another_place(stand):
    stand.open()
    _tool(stand, "Пометка")
    stand.page.mouse.click(*stand.at(.5, .5))
    words = stand.frame.locator(".ms-box textarea")
    words.fill("Недописанное")
    stand.page.mouse.click(*stand.at(.48, .3))
    expect(words).to_have_value("Недописанное")
    stand.button("К списку", stand.node).click()
    stand.button("Осмотреть и пометить").click()
    stand.ready()
    expect(words).to_have_value("Недописанное")
    words.press("Control+Enter")
    expect(stand.frame.locator(".ms-pin")).to_have_count(1)


def test_an_answered_remark_is_closed_or_sent_back_by_the_owner(stand):
    stand.open()
    _tool(stand, "Пометка")
    stand.page.mouse.click(*stand.at(.5, .5))
    _write(stand, "Сгладить")
    from buildbible.extensions.mesh_check import inspect
    inspect.answer(stand.product, stand.companion, BARREL, 1, "Сгладил нормали", "agent:probe")
    stand.button("К списку", stand.node).click()
    stand.page.locator('[data-act="refresh"]:visible').click()
    badge = stand.frame.locator('.mc-badge[data-said="check"]')
    expect(badge).to_have_text("1")
    stand.button("Осмотреть и пометить").click()
    stand.ready()
    marks = stand.frame.locator(".ms-marks")
    expect(marks.locator(".ms-answer")).to_contain_text("Агент probe: Сгладил нормали")
    marks.locator(".ms-mark-head").click()
    stand.button("Не то", marks).click()
    marks.locator("textarea").fill("Сгладить и край")
    stand.button("Сохранить", marks).click()
    expect(marks.locator(".ms-mark")).to_have_attribute("data-state", "fix")
    _until(lambda: _kept(stand)[0]["words"] == "Сгладить и край", "the words were not changed")
    stand.button("Готово", marks).click()
    expect(marks.locator(".ms-mark")).to_have_attribute("data-state", "done")
    stand.button("Убрать пометку 1", marks).click()
    stand.button("Убрать насовсем", marks).click()
    expect(marks.locator(".ms-mark")).to_have_count(0)
    assert _kept(stand) == []


def _seams(stand):
    files = list((stand.companion / "mesh-check" / "looks").glob("*.json"))
    return json.loads(files[0].read_text("utf-8"))["seams"] if files else {"own": [], "gone": [], "version": 0}


def _fact(stand, name):
    return dict(stand.frame.locator(".ms-seams .ms-facts").evaluate("dl => [...dl.querySelectorAll('dt')].map(t => [t.textContent, t.nextElementSibling.textContent])")).get(name) if stand.frame.locator(".ms-seams .ms-facts").count() else None


def _shaky(x, top, bottom, n=26, by=.012):
    return [(x + by * math.sin(i * 1.9), top + (bottom - top) * i / n) for i in range(n + 1)]


OWN, ASKED = (54, 214, 255), (255, 181, 71)
FILE = ((255, 79, 184), (181, 140, 255), (255, 138, 92), (143, 214, 107), (237, 219, 92))


def _where(stand, *tones, y=.5):
    """Where along a line of the window a seam of these colours is, as a share of its width."""
    script = """(node, [tones, y]) => { const c = node.querySelector('canvas'), t = document.createElement('canvas'); t.width = c.width; t.height = c.height; const g = t.getContext('2d'); g.drawImage(c, 0, 0);
      for (let k = 0; k < 40; k += 1) { const d = g.getImageData(0, Math.round(c.height * y) + k, c.width, 1).data;
        for (let x = 0; x < c.width; x += 1) if (tones.some(q => Math.abs(d[x * 4] - q[0]) + Math.abs(d[x * 4 + 1] - q[1]) + Math.abs(d[x * 4 + 2] - q[2]) < 30)) return x / c.width; }
      return -1; }"""
    found = []

    def seen():
        found[:] = [stand.canvas.evaluate(script, [[list(t) for t in tones], y])]
        return found[0] > 0
    _until(seen, f"no seam of {tones} is seen")
    return found[0] + .002


def test_a_pencil_line_becomes_an_even_seam_and_is_kept(stand):
    stand.open()
    page, seams = stand.page, stand.frame.locator(".ms-seams")
    _tool(stand, "Карандаш")
    _drag(stand, _shaky(.52, .13, .935), steps=3)
    ask = stand.frame.locator(".ms-seam-acts")
    expect(ask).to_be_visible()
    stand.button("Принять", ask).click()
    expect(ask).to_be_hidden()
    expect(seams).to_contain_text("Сохранено в BuildBible")
    line, = _seams(stand)["own"]
    turns = {round(math.degrees(math.atan2(x, z))) for x, y, z in line["points"]}
    assert len(turns) <= 2, f"a shaky line down the barrel is not even: {turns}"
    heights = [p[1] for p in line["points"]]
    assert max(heights) == 1 and min(heights) == 0, "the ends beside the seams of the lids are put on them"
    assert _fact(stand, "Нарисовано").startswith("1 линия")
    assert _fact(stand, "Кусков станет") == "4", "the side falls in two"
    # the way back and forth, with the server told of both
    page.keyboard.press("Control+z")
    _until(lambda: _seams(stand)["own"] == [], "the seam is still saved")
    page.keyboard.press("Control+y")
    _until(lambda: len(_seams(stand)["own"]) == 1, "the seam did not come back")
    # it is there when the model is opened again
    stand.button("К списку", stand.node).click()
    stand.button("Осмотреть и пометить").click()
    stand.ready()
    expect(seams).to_contain_text("1 линия")
    _tool(stand, "Ластик")
    page.mouse.click(*stand.at(_where(stand, OWN), .5))
    _until(lambda: _seams(stand)["own"] == [], "the eraser left the line")


def test_the_line_is_moved_and_refused_before_it_is_taken(stand):
    stand.open()
    page, ask = stand.page, stand.frame.locator(".ms-seam-acts")
    _tool(stand, "Карандаш")
    _drag(stand, _shaky(.52, .3, .75), steps=3)
    expect(ask).to_be_visible()
    x, box = _where(stand, ASKED), ask.bounding_box()
    left, middle = stand.at(x, .52)
    assert not (box["x"] < left < box["x"] + box["width"] and box["y"] < stand.at(x, .75)[1] and box["y"] + box["height"] > stand.at(x, .3)[1]), "the buttons lie on the line"
    stand.button("Подвинуть", ask).click()
    _drag(stand, [(x, .52), (x + .06, .52), (x + .12, .52)])
    page.keyboard.press("Escape"); page.keyboard.press("Enter")   # Esc ends the moving, Enter takes the line
    _until(lambda: len(_seams(stand)["own"]) == 1, "the line was not taken")
    turns = {round(math.degrees(math.atan2(x, z)) / 15) for x, y, z in _seams(stand)["own"][0]["points"]}
    assert len(turns) >= 2, f"the line did not go to the new place: {turns}"
    _drag(stand, _shaky(.45, .3, .75), steps=3)
    expect(ask).to_be_visible()
    stand.button("Стереть", ask).click()
    expect(ask).to_be_hidden()
    time.sleep(.6)
    assert len(_seams(stand)["own"]) == 1


def test_a_seam_goes_from_press_to_press_and_a_seam_of_the_file_is_sewn_up(stand):
    stand.open()
    page = stand.page
    _tool(stand, "Шов")
    for x, y in ((.46, .35), (.46, .7), (.54, .7)):
        page.mouse.move(*stand.at(x, y)); page.mouse.down(); page.mouse.up()
        time.sleep(.1)
    page.keyboard.press("Enter")
    _until(lambda: len(_seams(stand)["own"]) == 1, "the line was not taken")
    points = _seams(stand)["own"][0]["points"]
    steps = [(a[1] != b[1], abs(math.degrees(math.atan2(a[0], a[2]) - math.atan2(b[0], b[2]))) > 1) for a, b in zip(points, points[1:])]
    assert all(up != aside for up, aside in steps), f"every step goes along one edge: {points}"
    assert [up for up, _aside in steps].count(True) == 3 and 1 <= [aside for _up, aside in steps].count(True) <= 2, points   # how many edges lie between two presses beside each other is told by the size of the window
    assert points[0][1] != points[-1][1], points
    # the seam down the side of the barrel belongs to the file; seen from the front it is in the middle
    stand.frame.get_by_label("Камера").select_option("front")
    time.sleep(.8)
    _tool(stand, "Ластик")
    gap = _where(stand, *FILE)
    page.mouse.click(*stand.at(gap, .5))
    _until(lambda: len(_seams(stand)["gone"]) == 1, "the seam of the file is not sewn up")
    expect(stand.frame.locator(".ms-seams")).to_contain_text("Зашито")


def _parts(data):
    """The faces of a GLB as any program reads them: [(three points, three places in the picture)], and the picture."""
    size, = struct.unpack_from("<I", data, 12)
    doc, body = json.loads(data[20:20 + size]), data[28 + size:]
    mesh, = doc["meshes"]
    one, = mesh["primitives"]

    def read(i):
        a = doc["accessors"][i]
        v = doc["bufferViews"][a["bufferView"]]
        n, letter = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[a["type"]], {5123: "H", 5125: "I", 5126: "f"}[a["componentType"]]
        step = v.get("byteStride") or n * struct.calcsize(letter)
        return [struct.unpack_from(f"<{n}{letter}", body, v.get("byteOffset", 0) + a.get("byteOffset", 0) + k * step) for k in range(a["count"])]

    at, uv, order = read(one["attributes"]["POSITION"]), read(one["attributes"]["TEXCOORD_0"]), [v for v, in read(one["indices"])]
    image = doc["images"][doc["textures"][doc["materials"][one["material"]]["pbrMetallicRoughness"]["baseColorTexture"]["index"]]["source"]]
    view = doc["bufferViews"][image["bufferView"]]
    picture = Image.open(io.BytesIO(body[view.get("byteOffset", 0):][:view["byteLength"]])).convert("RGB")
    return [([at[v] for v in order[i:i + 3]], [uv[v] for v in order[i:i + 3]]) for i in range(0, len(order), 3)], picture


def _same_picture(before, after):
    """The share of places of the model that have the colour they had. Places at an edge between two colours are left out."""
    (old, old_picture), (new, new_picture) = before, after
    assert [[tuple(round(v, 5) for v in p) for p in face] for face, _ in old] == [[tuple(round(v, 5) for v in p) for p in face] for face, _ in new], "the faces are no longer where they were"

    def seen(picture, places, share, near=0):
        x, y = (sum(p[k] * s for p, s in zip(places, share)) for k in (0, 1))
        x, y = int(x * picture.width), int(y * picture.height)
        around = [picture.getpixel((min(picture.width - 1, max(0, x + i)), min(picture.height - 1, max(0, y + j)))) for i in range(-near, near + 1) for j in range(-near, near + 1)]
        return around[len(around) // 2] if len(set(around)) == 1 else None

    good = every = 0
    for (_, was), (_, now) in zip(old, new):
        for share in ((1 / 3, 1 / 3, 1 / 3), (.6, .2, .2), (.2, .6, .2), (.2, .2, .6)):
            colour = seen(old_picture, was, share, near=1)
            if colour is None:
                continue
            every += 1
            good += max(abs(a - b) for a, b in zip(colour, seen(new_picture, now, share))) <= 12
    assert every > 500, f"only {every} places can be compared"
    return good / every


def _change(stand):
    """The table «Было → стало» of the trial."""
    return {row[0]: row[1:] for row in stand.panel.locator(".ms-change tbody").evaluate("t => [...t.rows].map(r => [...r.cells].map(c => c.textContent))")}


def _draw_seam(stand):
    _tool(stand, "Карандаш")
    _drag(stand, _shaky(.52, .13, .935), steps=3)
    expect(stand.frame.locator(".ms-seam-acts")).to_be_visible()


def test_the_model_is_cut_by_the_seams_and_only_shown(stand):
    stand.open()
    page, trial = stand.page, stand.panel.get_by_role("heading", name="Новая развёртка")
    files = {p: p.read_bytes() for p in stand.product.rglob("*") if p.is_file()}
    cut = stand.button("Разрезать по швам")
    expect(cut).to_have_attribute("aria-disabled", "true")
    _draw_seam(stand)
    cut.click()   # the line that was waiting for an answer is taken
    expect(trial).to_be_visible(timeout=60000)
    _until(lambda: _change(stand).get("Островов", ["", "…"])[1] != "…", "the trial was not measured", 20)
    told = _change(stand)
    assert told["Островов"] == ["3", "5"], f"two sides, two lids and the faces that look inside: {told}"
    expect(stand.panel).to_contain_text("Вывернутые грани легли отдельными островами")
    assert told["Друг на друге"][1] == "0 %" and float(told["Растяжение"][1].split()[1].rstrip("×").replace(",", ".")) < 1.4, told
    # nothing is drawn on a trial, the model can be turned
    expect(stand.frame.get_by_role("button", name="Карандаш")).to_have_attribute("aria-disabled", "true")
    stand.frame.get_by_role("button", name="Карандаш").click(force=True)
    expect(stand.hint).to_contain_text("Это проба")
    expect(stand.frame.locator(".ms-seams")).to_be_hidden()
    with page.expect_download() as got:
        stand.button("Скачать").click()
    assert got.value.suggested_filename == "barrel.glb"
    made = Path(got.value.path()).read_bytes()
    share = _same_picture(_parts(files[stand.product / BARREL]), _parts(made))
    assert share > .985, f"only {share:.1%} of the picture is where it was"
    assert {p: p.read_bytes() for p in stand.product.rglob("*") if p.is_file()} == files, "the project was written into"
    stand.button("Вернуться к модели").click()
    expect(trial).to_be_hidden()
    stand.ready()
    expect(stand.frame.locator(".ms-seams")).to_contain_text("1 линия")
    assert stand.facts()["Островов"] == "3"
    expect(stand.frame.get_by_role("button", name="Карандаш")).not_to_have_attribute("aria-disabled", "true")


def test_leaving_a_trial_leaves_the_model_as_it_is(stand):
    stand.open()
    _draw_seam(stand)
    stand.page.keyboard.press("Enter")
    stand.button("Разрезать по швам").click()
    expect(stand.panel.get_by_role("heading", name="Новая развёртка")).to_be_visible(timeout=60000)
    stand.button("К списку", stand.node).click()
    stand.button("Осмотреть и пометить").click()
    stand.ready()
    assert stand.facts()["Островов"] == "3" and len(_seams(stand)["own"]) == 1


def test_seams_are_proposed_by_the_computer_and_sewn_up_at_once(stand):
    stand.open()
    page = stand.page
    stand.button("Зашить все швы").click()
    _until(lambda: _seams(stand).get("bare") or len(_seams(stand)["gone"]) == 3, f"the seams of the file: {_seams(stand)}")
    page.keyboard.press("Control+z")
    _until(lambda: _seams(stand)["gone"] == [], "the seams did not come back")
    stand.button("Предложить швы").click()
    _until(lambda: _seams(stand)["own"], "nothing was proposed", 40)
    assert int(_fact(stand, "Кусков станет").split()[0]) >= 2
    expect(stand.button("Разрезать по швам")).not_to_have_attribute("aria-disabled", "true")


def test_a_trial_goes_to_the_card_and_the_work_to_an_agent(stand):
    stand.open()
    page, panel = stand.page, stand.frame.locator(".ms-marks")
    give = stand.button("Отдать агенту")
    give.click(force=True)
    expect(stand.hint).to_contain_text("Сначала поставьте пометку")
    _tool(stand, "Пометка")
    page.mouse.click(*stand.at(.45, .4))
    _write(stand, "Обод отошёл")
    expect(panel).to_contain_text("Обод отошёл")
    _draw_seam(stand)
    page.keyboard.press("Enter")
    _until(lambda: len(_seams(stand)["own"]) == 1, "the line was not taken")
    give.click()
    errand = page.locator("dialog.tv-errand")
    expect(errand).to_be_visible()
    words = errand.locator("textarea").input_value()
    assert "1. Обод отошёл" in words and "проведены: 1 линия" in words and BARREL in words, words
    page.keyboard.press("Escape")
    expect(errand).to_be_hidden()
    stand.button("Разрезать по швам").click()
    expect(stand.panel.get_by_role("heading", name="Новая развёртка")).to_be_visible(timeout=60000)
    into, window = stand.button("В карточку вещи"), page.locator("dialog.pk-dialog")
    into.click()
    expect(window).to_contain_text("В маршруте проекта нет направления")   # a project without a list of things: the window says so and waits for nothing
    expect(window.get_by_text("Смотрю файлы")).to_be_hidden()
    page.keyboard.press("Escape")
    set_route(stand.companion, "owner", "Игра", ["game"])
    into.click()
    expect(window.locator(".pk-file:not(.off)")).to_have_count(1)
    window.get_by_role("button", name="+ Новая вещь").click()
    window.get_by_label("Название новой вещи").fill("Бочка")
    window.get_by_text("Мой", exact=True).click()
    window.get_by_role("button", name="Сохранить", exact=True).click()
    expect(stand.hint).to_contain_text("В карточке: Бочка, версия 1")
    kept, = [p for p in (stand.companion / "packages").rglob("*.glb")]
    assert _same_picture(_parts((stand.product / BARREL).read_bytes()), _parts(kept.read_bytes())) > .985


class Gate:
    """The page's requests of one kind, held back or refused while it is shut: ``name`` — an action of the tool, or a file by its name with
    the ending: a word alone would also shut out the code of the page itself."""
    def __init__(self, page, name):
        self.page, self.name, self.shut, self.held = page, name, "", []
        page.route("**/api/**", self._come)

    def _come(self, route):
        ask = route.request
        mine = "." in self.name and self.name in ask.url if ask.method == "GET" else "/tools/mesh-check/action" in ask.url and json.loads(ask.post_data or "{}").get("action") == self.name
        if not mine or not self.shut:
            route.fallback()
        elif self.shut == "hold":
            self.held.append(route)
        else:
            self.held.append(None)
            route.fulfill(status=500, json={"detail": "диск полон"})

    def came(self):
        """A request has come to the gate; the page is let run meanwhile."""
        end = time.monotonic() + 8
        while not self.held and time.monotonic() < end:
            self.page.wait_for_timeout(50)
        assert self.held, f"{self.name} was not asked for"

    def open(self):
        self.shut, held, self.held = "", self.held, []
        for route in held:
            if route:
                route.fallback()


def _again(stand, path=BARREL):
    """Back to the list and from it into the large screen of this model; the page stays the same."""
    if stand.node.is_visible():
        stand.button("К списку", stand.node).click()
    stand.frame.locator(f'.mc-model[data-id="{path}"]').click()
    stand.button("Осмотреть и пометить").click()
    stand.ready()


def test_a_look_that_was_not_read_says_what_to_do(stand):
    gate = Gate(stand.page, "look")
    gate.shut = "refuse"
    stand.open()
    foot = stand.node.locator(".ms-foot")
    _until(lambda: "не прочитались: диск полон. Вернитесь к списку" in foot.inner_text(), "the failed reading is not told")
    assert not stand.node.locator(".ms-marks").is_visible(), "an empty strip stands where the remarks should be"
    gate.open()
    _again(stand)
    _until(lambda: "не прочитались" not in foot.inner_text() and stand.node.locator(".ms-marks").is_visible(), "the second reading did not help")


def test_a_remark_saved_late_stays_with_its_own_model(stand):
    stand.open()
    page, gate, marks = stand.page, Gate(stand.page, "mark"), stand.frame.locator(".ms-marks")
    words, heading = stand.frame.locator(".ms-box textarea"), marks.get_by_role("heading")
    _tool(stand, "Пометка")
    page.mouse.click(*stand.at(.5, .5))
    words.fill("Обруч сполз")
    # it is refused when another model stands on the screen already: the words wait at their own one
    gate.shut = "hold"
    words.press("Control+Enter")
    gate.came()
    _again(stand, CRATE)
    gate.held.pop().fulfill(status=500, json={"detail": "диск полон"})
    expect(stand.frame.get_by_text("Пометка на модели barrel.glb не сохранилась: диск полон")).to_be_visible()
    expect(heading).to_have_text("Пометки"); expect(stand.frame.locator(".ms-box")).to_be_hidden()
    gate.open()
    _again(stand)
    expect(words).to_have_value("Обруч сполз")
    # it is saved when another one stands there: nothing of it is seen here, and it is not written twice
    gate.shut = "hold"
    words.press("Control+Enter")
    gate.came()
    _again(stand, CRATE)
    gate.open()
    _until(lambda: page.wait_for_timeout(50) or len(_kept(stand)) == 1, "the remark was not saved")
    page.wait_for_timeout(300)
    expect(heading).to_have_text("Пометки"); expect(stand.frame.locator(".ms-pin")).to_have_count(0)
    _again(stand)
    expect(heading).to_have_text("Пометки (1)"); expect(stand.frame.locator(".ms-box")).to_be_hidden()
    # new words of an old remark are not lost when they are not taken
    marks.locator(".ms-mark-head").click()
    stand.button("Изменить", marks).click()
    gate.shut = "refuse"
    marks.locator("textarea").fill("Обруч сполз и погнут")
    stand.button("Сохранить", marks).click()
    expect(stand.frame.get_by_text("Пометка не изменилась: диск полон")).to_be_visible()
    expect(marks.locator("textarea")).to_have_value("Обруч сполз и погнут")
    gate.open()
    stand.button("Сохранить", marks).click()
    expect(marks.locator("textarea")).to_have_count(0)
    assert [m["words"] for m in _kept(stand)] == ["Обруч сполз и погнут"]


def test_seams_that_were_not_saved_wait_for_the_model(stand):
    stand.open()
    page, gate, seams = stand.page, Gate(stand.page, "seams"), stand.frame.locator(".ms-seams")
    gate.shut = "refuse"
    _draw_seam(stand)
    page.keyboard.press("Enter")
    expect(seams).to_contain_text("Швы не сохранились: диск полон")
    stand.button("К списку", stand.node).click()
    expect(stand.frame.get_by_text("Они остались в этом браузере")).to_be_visible()
    gate.open()
    _again(stand)
    expect(seams).to_contain_text("не успели сохраниться, на месте")
    _until(lambda: page.wait_for_timeout(50) or len(_seams(stand)["own"]) == 1, "the line that waited is not saved")
    # the page is closed right after the stroke
    _tool(stand, "Карандаш")
    _drag(stand, _shaky(.44, .3, .7), steps=3)
    expect(stand.frame.locator(".ms-seam-acts")).to_be_visible()
    page.keyboard.press("Enter"); page.reload()
    open_project(page, stand.project)
    stand.open()
    expect(seams).to_contain_text("2 линии")
    _until(lambda: page.wait_for_timeout(50) or len(_seams(stand)["own"]) == 2, "the last stroke was lost with the page")
    _again(stand)
    expect(seams).to_contain_text("2 линии"); expect(seams).not_to_contain_text("прошлый раз")


@pytest.mark.parametrize("key", ["Escape", "v"])
def test_a_stroke_of_the_eraser_that_is_broken_off_is_kept(stand, key):
    stand.open()
    page = stand.page
    stand.frame.get_by_label("Камера").select_option("front")
    page.wait_for_timeout(800)
    x = _where(stand, *FILE)
    _tool(stand, "Ластик")
    page.mouse.move(*stand.at(x, .35)); page.mouse.down(); page.mouse.move(*stand.at(x, .6), steps=8)
    page.keyboard.press(key)
    _until(lambda: page.wait_for_timeout(50) or _seams(stand)["gone"], "what was rubbed out is not saved")
    kept = _seams(stand)["gone"]
    page.mouse.move(*stand.at(x, .8), steps=4); page.mouse.up()
    page.wait_for_timeout(600)
    assert _seams(stand)["gone"] == kept, "the stroke went on after it was broken off"


def test_the_work_stops_at_once_and_a_file_written_anew_is_not_cut(stand):
    stand.open()
    page, gate, busy = stand.page, Gate(stand.page, "barrel.glb"), stand.frame.locator(".ms-busy")
    _draw_seam(stand)
    page.keyboard.press("Enter")
    cut = stand.button("Разрезать по швам")
    gate.shut = "hold"
    cut.click()
    gate.came()
    expect(busy).to_contain_text("Читаю модель")
    stand.button("Остановить", busy).click()
    expect(busy).to_be_hidden(timeout=1000)
    _tool(stand, "Карандаш")
    expect(stand.frame.get_by_role("button", name="Карандаш")).to_have_attribute("aria-pressed", "true")
    gate.open()
    page.wait_for_timeout(700)
    expect(stand.panel.get_by_role("heading", name="Новая развёртка")).to_be_hidden(); expect(busy).to_be_hidden()
    # a trial that has not opened says why when the model is back
    stand.canvas.evaluate("() => { const was = URL.createObjectURL; URL.createObjectURL = () => { URL.createObjectURL = was; return 'blob:none'; }; }")
    cut.click()
    expect(stand.hint).to_contain_text("Не вышло: новая модель не открылась", timeout=60000)
    stand.ready()
    expect(stand.frame.locator(".ms-seams")).to_contain_text("1 линия")
    file = stand.product / BARREL
    was = file.read_bytes()
    try:
        file.write_bytes(was + b"\0\0\0\0")
        cut.click()
        expect(stand.hint).to_contain_text("файл модели с тех пор записан заново")
        # and what is said of the model on the screen is known to be of the former file
        _tool(stand, "Пометка")
        page.mouse.click(*stand.at(.5, .3))
        _write(stand, "Царапина")
        stand.frame.locator(".ms-marks .ms-mark-head[aria-expanded=true]").wait_for()
        expect(stand.frame.locator(".ms-marks")).to_contain_text("записана заново")
    finally:
        file.write_bytes(was)


def test_the_large_screen_follows_a_file_written_anew(stand):
    stand.open()
    page, file = stand.page, stand.product / BARREL
    _tool(stand, "Пометка")
    page.mouse.click(*stand.at(.5, .5))
    _write(stand, "Обруч сполз")
    was = file.read_bytes()
    try:
        file.write_bytes(_glb(*_barrel(), png_bytes(64, 64, lambda x, y: (90, 120, 90))))
        page.wait_for_timeout(2200)
        page.locator('[data-act="refresh"]:visible').click()
        expect(stand.panel.get_by_text("Вывернутых граней нет")).to_be_visible(timeout=30000)
        expect(stand.frame.locator(".ms-pin")).to_have_count(1)
        expect(stand.hint).to_contain_text("Щёлкните по месту")
        stand.frame.locator(".ms-marks .ms-mark-head").click()
        expect(stand.frame.locator(".ms-marks")).to_contain_text("записана заново")
    finally:
        file.write_bytes(was)


def test_a_mesh_the_file_lays_out_many_times_is_cut_and_the_maps_left_beside_are_named(stand):
    stand.open(CRATE)
    page, before = stand.page, (stand.product / CRATE).read_bytes()
    stand.button("Зашить все швы").click()
    stand.button("Предложить швы").click()
    expect(stand.hint).to_contain_text("Швы предложены", timeout=40000)
    _until(lambda: page.wait_for_timeout(50) or 0 < len(_seams(stand)["gone"]) < 72, "some of the seams of the file stay, some are sewn up")
    stand.button("Разрезать по швам").click()
    expect(stand.panel.get_by_role("heading", name="Новая развёртка")).to_be_visible(timeout=60000)
    expect(stand.panel).to_contain_text("Карты рядом с моделью не перенесены: crate_basecolor.png")
    with page.expect_download() as got:
        stand.button("Скачать").click()
    made = Path(got.value.path()).read_bytes()
    was, now = (json.loads(data[20:20 + struct.unpack_from("<I", data, 12)[0]]) for data in (before, made))
    faces = lambda doc: [doc["accessors"][p["indices"]]["count"] for p in doc["meshes"][0]["primitives"]]  # noqa: E731
    assert now["nodes"] == was["nodes"] and faces(now) == faces(was) == [36, 36], "the file lays the same boxes out as before"
    page.keyboard.press("Escape")


@pytest.mark.skipif(not SHOTS, reason="pictures are asked for by BUILDBIBLE_SHOTS")
def test_pictures(stand):
    out = Path(SHOTS)
    out.mkdir(parents=True, exist_ok=True)
    stand.open("art/hero/models/hero.glb" if REAL else BARREL)
    time.sleep(1.5)
    for tint in ("Как есть", "Острова", "Растяжение"):
        stand.button(tint, stand.panel).click()
        time.sleep(.5)
        stand.page.screenshot(path=str(out / f"look-{tint}.png"))
    stand.button("Как есть", stand.panel).click()
    _tool(stand, "Пометка")
    stand.page.mouse.click(*stand.at(.5, .3))
    _write(stand, "Шов заметен спереди, спрячь его за ухом")
    _drag(stand, _ring(.5, .55, .09))
    _write(stand, "Здесь складка ломается")
    _tool(stand, "Кисть")
    _drag(stand, [(.47, .7), (.53, .72)])
    stand.page.screenshot(path=str(out / "look-brush.png"))
    stand.page.keyboard.press("Enter")
    stand.frame.locator(".ms-box textarea").fill("Полигонов здесь слишком много")
    stand.page.screenshot(path=str(out / "look-words.png"))
    stand.button("Сохранить", stand.frame.locator(".ms-box")).click()
    stand.frame.locator(".ms-mark-head").nth(1).click()
    time.sleep(1)
    stand.page.screenshot(path=str(out / "look-marks.png"))
    _tool(stand, "Карандаш")
    _drag(stand, _shaky(.52, .2, .8), steps=3)
    stand.page.screenshot(path=str(out / "seam-wait.png"))
    stand.page.keyboard.press("Enter")
    _drag(stand, [(.42 + .16 * i / 20, .5 + .03 * math.sin(i / 3)) for i in range(21)], steps=3)
    time.sleep(1)
    stand.page.screenshot(path=str(out / "seam-taken.png"))
    stand.button("По новым швам", stand.panel).click()
    time.sleep(.5)
    stand.page.screenshot(path=str(out / "seam-pieces.png"))
    stand.button("Как есть", stand.panel).click()
    stand.check("Сетка полигонов").check()
    for width, height in SIZES:
        stand.page.set_viewport_size({"width": width, "height": height})
        time.sleep(.8)
        stand.page.screenshot(path=str(out / f"look-{width}.png"))


@pytest.mark.skipif(not SHOTS, reason="pictures are asked for by BUILDBIBLE_SHOTS")
def test_pictures_of_a_trial(stand):
    out, page = Path(SHOTS), stand.page
    out.mkdir(parents=True, exist_ok=True)
    stand.open("art/hero/models/hero.glb" if REAL else BARREL)
    if REAL:
        stand.check("Швы развёртки").uncheck()
        page.wait_for_timeout(800)
        page.screenshot(path=str(out / "cut-was.png"))
        stand.check("Швы развёртки").check()
        start = time.monotonic()
        stand.button("Предложить швы").click()
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "cut-busy.png"))
        _until(lambda: _seams(stand)["own"], "nothing was proposed", 400)
        (out / "times.txt").write_text(f"proposed in {time.monotonic() - start:.0f} s\n", encoding="utf-8")
        page.wait_for_timeout(1500)
        page.screenshot(path=str(out / "cut-proposed.png"))
    else:
        _draw_seam(stand)
    start = time.monotonic()
    stand.button("Разрезать по швам").click()
    expect(stand.panel.get_by_role("heading", name="Новая развёртка")).to_be_visible(timeout=400000)
    _until(lambda: _change(stand).get("Островов", ["", "…"])[1] != "…", "the trial was not measured", 60)
    with (out / "times.txt").open("a", encoding="utf-8") as said:
        said.write(f"cut in {time.monotonic() - start:.0f} s: {_change(stand)}\n")
    page.wait_for_timeout(1200)
    page.screenshot(path=str(out / "cut-1440.png"))
    stand.check("Швы развёртки").uncheck()
    page.wait_for_timeout(800)
    page.screenshot(path=str(out / "cut-now.png"))
    stand.check("Швы развёртки").check()
    stand.button("Острова", stand.panel).click()
    page.wait_for_timeout(500)
    page.screenshot(path=str(out / "cut-islands.png"))
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(800)
        page.screenshot(path=str(out / f"cut-{width}.png"))
