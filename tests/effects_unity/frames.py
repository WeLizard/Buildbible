"""The same effect at the same seconds in the Studio and in Unity, side by side.

    python tests/effects_unity/frames.py BUNDLE [BUNDLE …] --out DIR [--of 0.1 0.3 …] [--views front space] [--size 640]
    python tests/effects_unity/frames.py BUNDLE … --out DIR --unity DIR

The first call draws the frames with the code of the Studio (drawing.mjs, light.mjs) and writes what is to be shot, ``shots.json``. Unity makes its
frames of it under the same names: ``BuildBible.Effects.Editor.EffectShots.Take`` in the package. The second call lays the two beside each other with
the difference made three times brighter, a sheet for an effect, and prints how far apart they are.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from PIL import Image, ImageChops, ImageDraw, ImageStat

ROOT = Path(__file__).resolve().parents[2]
WEB, UI = ROOT / "src/buildbible/web", ROOT / "src/buildbible/extensions/effects/ui"
GROUND = "#2b323c"   # a dark ground that is neither black nor white: both light and dark edges are seen on it
FROM = {"front": [0, 0, 10], "space": [7, 4, 12], "side": [12, 2, 4]}   # the views of ui/view.mjs
HOST = "http://effects.test"
PAGE = """<!doctype html><meta charset="utf-8"><body style="margin:0"><script type="module">
import * as THREE from '/static/vendor/three/three.module.js';
import { airOf } from '/ui/bend.mjs';
import { Drawing } from '/ui/drawing.mjs';
import { lightOf, shine } from '/ui/light.mjs';
window.shoot = async (effect, size, from, seconds, high, middle, paint) => {
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, premultipliedAlpha: true, preserveDrawingBuffer: true }); renderer.setPixelRatio(1); renderer.setSize(size, size, false);
  const scene = new THREE.Scene(), camera = new THREE.OrthographicCamera(-high / 2, high / 2, high / 2, -high / 2, -50, 50), ground = new THREE.Color(paint), light = lightOf(effect), kept = {};
  const lamp = new THREE.DirectionalLight(0xffffff, 2); lamp.position.set(-3, 4, 5); scene.add(new THREE.HemisphereLight(0xe4eefc, 0x202b36, 2), lamp);
  camera.position.set(...from).add(new THREE.Vector3(0, middle, 0)); camera.lookAt(0, middle, 0); camera.updateMatrixWorld(); if (!light) renderer.setClearColor(ground, 1); else renderer.setClearColor(0x000000, 0);
  const art = new Drawing(THREE, name => '/pictures/' + name); art.hdr = Boolean(light); scene.add(art.root); await art.take(effect);
  if (art.lost.length) throw new Error('No pictures: ' + art.lost.join(', '));
  const out = []; for (const t of seconds) { art.draw(t, camera); shine(THREE, renderer, scene, camera, light, kept, { ground: light ? ground : null, air: airOf(THREE, renderer, art.bends, kept) }); out.push(renderer.domElement.toDataURL('image/png')); }
  art.dispose(); kept.light?.dispose(); kept.air?.dispose(); renderer.dispose(); renderer.forceContextLoss(); return out;
};
window.ready = true;
</script>"""


def opened(path: Path):
    """The effect of a bundle, its pictures and what the bundle says of it."""
    with zipfile.ZipFile(path) as pack:
        told = json.loads(pack.read("bundle.json"))
        return json.loads(pack.read(told["projectFile"])), {one["asset"]: pack.read(one["file"]) for one in told["sprites"]}, told


def moments(duration: float, said) -> list[float]:
    """The seconds to be shot; numbers after ``--of`` are shares of the whole length."""
    return [round(duration * k, 3) for k in said]


def studio(a) -> None:
    from base64 import b64decode

    from playwright.sync_api import sync_playwright

    a.out.mkdir(parents=True, exist_ok=True)
    shots = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chromium")   # on the video card: by the processor a cloud of particles takes minutes
        page, pictures = browser.new_page(), {}
        page.on("console", lambda m: m.type in ("error", "warning") and print("page:", m.text[:400]))

        def serve(route):
            path = unquote(urlsplit(route.request.url).path)
            if path == "/":
                return route.fulfill(body=PAGE, content_type="text/html; charset=utf-8")
            if path.startswith("/pictures/"):
                picture = pictures.get(path[len("/pictures/"):])
                return route.fulfill(body=picture, content_type="image/png") if picture else route.fulfill(status=404)
            home, rest = (WEB, path[len("/static/"):]) if path.startswith("/static/") else (UI, path[len("/ui/"):])
            file = home / rest
            return route.fulfill(body=file.read_bytes(), content_type="text/javascript" if file.suffix in (".js", ".mjs") else mimetypes.guess_type(file.name)[0] or "application/octet-stream") if file.is_file() else route.fulfill(status=404)

        page.route("**/*", serve)
        page.goto(HOST + "/")
        page.wait_for_function("window.ready")
        for bundle in a.bundles:
            effect, got, told = opened(bundle)
            pictures.clear(), pictures.update(got)
            at = moments(effect["duration"], a.of)
            for view in a.views:
                for t, url in zip(at, page.evaluate("all => window.shoot(...all)", [effect, a.size, FROM[view], at, a.high, a.middle, GROUND])):
                    (a.out / f"{told['name']}_{view}_{t:.3f}.png").write_bytes(b64decode(url.split(",")[1]))
            shots.append({"name": told["name"], "bundle": str(bundle.resolve()).replace("\\", "/"), "at": at})
            print(f"{told['name']}: {len(at)} × {', '.join(a.views)}")
        browser.close()
    (a.out / "shots.json").write_text(json.dumps({"size": a.size, "high": a.high, "middle": a.middle, "ground": GROUND, "views": [{"name": v, "from": FROM[v]} for v in a.views], "effects": shots}, indent=1), encoding="utf-8")


def beside(a) -> int:
    told, lost = json.loads((a.out / "shots.json").read_text(encoding="utf-8")), 0
    for one in told["effects"]:
        rows = [(v["name"], t) for v in told["views"] for t in one["at"]]
        side = 320
        sheet = Image.new("RGB", (side * 3, (side + 18) * len(rows)), "#101318")
        pen = ImageDraw.Draw(sheet)
        for n, (view, t) in enumerate(rows):
            name = f"{one['name']}_{view}_{t:.3f}.png"
            if not (a.unity / name).is_file():
                print("no frame:", name)
                lost += 1
                continue
            ours, theirs = Image.open(a.out / name).convert("RGB"), Image.open(a.unity / name).convert("RGB")
            apart = ImageChops.difference(ours, theirs)
            far = sum(ImageStat.Stat(apart).mean) / 3
            seen = ImageChops.lighter(*(ImageChops.difference(i, Image.new("RGB", i.size, told["ground"])) for i in (ours, theirs))).convert("L").point(lambda v: 255 if v > 8 else 0)
            drawn = sum(ImageStat.Stat(apart, seen).mean) / 3 if seen.getbbox() else 0
            y = n * (side + 18)
            for k, picture in enumerate((ours, theirs, apart.point(lambda v: min(255, v * 3)))):
                sheet.paste(picture.resize((side, side), Image.LANCZOS), (k * side, y + 18))
            pen.text((4, y + 3), f"{one['name']}  {view}  {t:.3f} s      Studio | Unity | difference x3      mean {far:.2f}, where drawn {drawn:.1f} of 255", fill="#dfe6ee")
            print(f"{name}: mean {far:.2f}, where drawn {drawn:.1f}")
        sheet.save(a.unity / f"{one['name']}_beside.png")
    return lost


if __name__ == "__main__":
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("bundles", type=Path, nargs="+")
    ask.add_argument("--out", type=Path, required=True)
    ask.add_argument("--unity", type=Path)
    ask.add_argument("--of", type=float, nargs="+", default=[.06, .15, .3, .45, .6, .8], help="when to shoot: shares of the length of an effect")
    ask.add_argument("--views", nargs="+", default=["front"], choices=list(FROM))
    ask.add_argument("--high", type=float, default=4, help="how much of the scene stands in the height of a frame")
    ask.add_argument("--middle", type=float, default=.6, help="how high the middle of a frame is")
    ask.add_argument("--size", type=int, default=640)
    a = ask.parse_args()
    sys.exit(beside(a) if a.unity else studio(a))
