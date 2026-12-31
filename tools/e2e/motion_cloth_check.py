"""«Анимация персонажа», «Правка», «Физика»: the clothes of a clip are counted as cloth, from the button to the clip.

Without arguments: a ready figure in a skirt made here, a drawn walk and a solver of this file that swings the skirt; nothing
outside is asked. With a character and a movement of one's own and ``--real`` the engine of this computer counts (its settings
are copied, the video card works):

    python -B tools/e2e/motion_cloth_check.py [--shots DIR]
    python -B tools/e2e/motion_cloth_check.py --real --character hero.glb --motion walk.glb --fabric shaped --shots DIR
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from bench_stage import STUDIO, run
from playwright.sync_api import expect

from buildbible.extensions.motion_studio import engine_exec, glb_utils
from buildbible.onboarding import engines

ENGINE = {"id": "fixture-cloth", "title": "Проверочная ткань", "slot": "motion-cloth", "executor": "motion-cloth", "about": "Качает юбку.", "body": {"rank": 1, "defaults": {"python": sys.executable}}}
FABRICS = {"thin": "Тонкая", "usual": "Обычная", "dense": "Плотная", "shaped": "Держит форму"}
BODY = re.compile(r"hips|pelvis|spine|chest|neck|head|shoulder|clavicle|arm|hand|thumb|index|middle|ring|pinky|finger|thigh|leg|shin|calf|foot|toe", re.I)
SIDES, ROWS, CHAINS = 48, 13, 8


def dress(source, path):
    """The figure ``source`` in a plain skirt on eight chains of two bones."""
    doc, blob = glb_utils.split_glb(Path(source).read_bytes())
    world, nodes = glb_utils._compute_world_matrices(doc), doc["nodes"]
    hips = next(i for i, n in enumerate(nodes) if n.get("name", "").lower().endswith("hips"))
    middle, tall = world[hips][:3, 3], max(m[1, 3] for m in world) - min(m[1, 3] for m in world)
    waist, hem, long = .1 * tall, .25 * tall, .24 * tall
    top = middle + [0, .03 * tall, 0]
    around = lambda a, r, y: top + [r * np.sin(a), -y, r * np.cos(a)]
    joints, back = [hips], [np.linalg.inv(world[hips])]
    for k in range(CHAINS):
        above, matrix = hips, world[hips]
        for name, r, y in (("a", waist, .02 * tall), ("b", (waist + hem) / 2, long / 2)):
            here = around(2 * np.pi * k / CHAINS, r, y)
            nodes.append({"name": f"skirt_{k + 1:02d}_{name}", "translation": (np.linalg.inv(matrix) @ [*here, 1])[:3].tolist()})
            nodes[above].setdefault("children", []).append(len(nodes) - 1)
            above, matrix = len(nodes) - 1, matrix @ np.block([[np.eye(3), (np.linalg.inv(matrix) @ [*here, 1])[:3, None]], [np.zeros((1, 3)), np.ones((1, 1))]])
            joints.append(above)
            back.append(np.linalg.inv(matrix))
    at, slots, weights, tris = [], [], [], []
    for row, t in enumerate(np.linspace(0, 1, ROWS)):
        for j in range(SIDES):
            a = 2 * np.pi * j / SIDES
            at.append(around(a, waist + (hem - waist) * t, long * t))
            k, part, deep = int(a * CHAINS / 2 / np.pi) % CHAINS, a * CHAINS / 2 / np.pi % 1, float(np.clip(2 * t - .5, 0, 1))
            slots.append([0, 0, 0, 0] if not row else [1 + 2 * k, 2 + 2 * k, 1 + 2 * ((k + 1) % CHAINS), 2 + 2 * ((k + 1) % CHAINS)])
            weights.append([1, 0, 0, 0] if not row else [(1 - part) * (1 - deep), (1 - part) * deep, part * (1 - deep), part * deep])
            if row:
                n = (j + 1) % SIDES
                b, c = (row - 1) * SIDES, row * SIDES
                tris += [b + j, c + j, b + n, b + n, c + j, c + n]
    at = np.asarray(at, "<f4")
    put = lambda values, kind, dtype, component, **more: glb_utils._append_accessor(blob, doc, np.asarray(values, dtype).tobytes(), component=component, kind=kind, count=len(values), **more)
    out = at - top * [1, 0, 1] - [0, 1, 0] * at
    shape = {"POSITION": put(at, "VEC3", "<f4", 5126, min_vals=at.min(0).tolist(), max_vals=at.max(0).tolist()), "NORMAL": put(out / np.linalg.norm(out, axis=1, keepdims=True), "VEC3", "<f4", 5126),
             "JOINTS_0": put(slots, "VEC4", "<u2", 5123), "WEIGHTS_0": put(weights, "VEC4", "<f4", 5126)}
    doc["materials"].append({"name": "skirt", "doubleSided": True, "pbrMetallicRoughness": {"baseColorFactor": [.16, .3, .55, 1], "metallicFactor": 0, "roughnessFactor": .9}})
    doc["meshes"].append({"name": "skirt", "primitives": [{"attributes": shape, "indices": put(tris, "SCALAR", "<u4", 5125), "material": len(doc["materials"]) - 1}]})
    doc["skins"].append({"name": "skirt", "joints": joints, "inverseBindMatrices": put(np.asarray(back).transpose(0, 2, 1).reshape(-1, 16), "MAT4", "<f4", 5126)})
    nodes.append({"name": "skirt", "mesh": len(doc["meshes"]) - 1, "skin": len(doc["skins"]) - 1})
    doc["scenes"][doc.get("scene", 0)]["nodes"].append(len(nodes) - 1)
    path.write_bytes(glb_utils.join_glb(doc, blob))
    return path


def swing_the_skirt(python, program, request, engine, env, start, share):
    """Stands for the solver: every bone of the clothes swings about its own place."""
    time.sleep(1.5)  # long enough to be seen under way
    if request["fabric"] == "shaped":
        raise ValueError("Проверочная ткань: такую считать не умею")
    around, out = Path(request["context"]), Path(request["out"])
    told = json.loads((around / "figure.json").read_text(encoding="utf-8"))
    way = np.fromfile(around / "way.f32", "<f4").reshape(-1, len(told["names"]), 3, 4)[told["lead"]::told["sub"], told["soft"]].copy()
    a = .35 * np.sin(np.arange(len(way)) / 5)
    turn = np.stack([np.stack([1 + 0 * a, 0 * a, 0 * a], -1), np.stack([0 * a, np.cos(a), -np.sin(a)], -1), np.stack([0 * a, np.sin(a), np.cos(a)], -1)], 1)
    way[..., :3] = turn[:, None] @ way[..., :3]
    way.astype("<f4").tofile(out / "made.f32")
    about = {"fabric": request["fabric"], "inside_body_was": {"percent": 3.2}, "inside_body": {"percent": .1}}
    (out / "made.json").write_text(json.dumps({"names": [told["names"][i] for i in told["soft"]], "count": told["count"], "about": about}), encoding="utf-8")
    return about


def check(bench):
    args, page, wait, shot, title = bench.args, bench.page, bench.wait, bench.shot, FABRICS[bench.args.fabric]
    heading = lambda name, **more: page.get_by_role("heading", name=name, **more)
    button = lambda name: page.locator(".bn-right").get_by_role("button", name=name, exact=True)
    jobs = lambda: bench.jobs_of("motion-cloth")
    same = lambda one, other: one.keys() == other.keys() and all(np.allclose(v, other[k], atol=1e-6) for k, v in one.items())

    def take(name):
        bench.side("Файлы")  # the ready clip is not shown over the physics
        return bench.download(name)

    def clothes():
        bench.side("Физика")
        page.locator(".bn-physics").get_by_role("button", name=re.compile("^Одежда")).click()

    def count(name):
        page.get_by_role("group", name="Какая ткань").get_by_role("button", name=name, exact=True).click()
        page.locator(".bn-right").get_by_role("button", name=re.compile("^Посчитать (тканью|заново)$")).click()
        expect(heading(f"Ткань, {name.lower()}: считаю")).to_be_visible(timeout=30_000)

    bench.open_clip()
    before = take("before.glb")
    clothes()
    expect(heading("Ткань", exact=True)).to_be_visible()
    shot("1-offered")
    bench.fits(page.get_by_role("group", name="Какая ткань"), "1-offered")
    count(title)
    shot("2-counting")
    lies = heading(f"Ткань: {title.lower()}", exact=True)
    expect(lies.or_(heading(f"Ткань, {title.lower()}: не вышло"))).to_be_visible(timeout=wait)
    shot("3-counted")
    expect(lies).to_be_visible()
    expect(page.get_by_text("Внутри тела было")).to_be_visible()
    last = max(len(v) for v in before.values()) - 1
    bench.film("3-moves", 0, last)
    bench.film("3-moves-behind", 0, last, turn=180)
    after = take("after.glb")

    # the clothes moved, everything else stands where it stood
    assert before.keys() == after.keys()
    moved = {k: float(np.abs(v - after[k]).max()) for k, v in before.items() if np.abs(v - after[k]).max() > 1e-5}
    bones = sorted({name for name, _ in moved})
    assert bones and max(moved.values()) > 1e-2 and not [n for n in bones if BODY.search(n)], bones

    # a turn is written the same way in neighbouring frames: a game that mixes them plainly would jerk the bone otherwise
    flips = [n for (n, what), v in after.items() if what == "rotation" and len(v) > 1 and (v[1:] * v[:-1]).sum(-1).min() < 0]
    assert not flips, flips

    # what it was before, a step back and forth
    clothes()
    button("Показать как было").click()
    assert same(take("shown-before.glb"), before)
    clothes()
    button("Показать ткань").click()
    undo, redo = (page.locator(".bn-transport").get_by_role("button", name=name, exact=True) for name in ("Отменить", "Вернуть"))
    for _ in range(3):
        undo.click()
    expect(lies).to_have_count(0)
    for _ in range(3):
        redo.click()
    expect(redo).to_be_disabled()
    assert same(take("again.glb"), after) and len(jobs()) == 1

    if not args.real:
        # another cloth takes the place of the first one, also when the page was closed meanwhile
        clothes()
        button("Удалить").click()
        expect(lies).to_have_count(0)
        assert same(take("bare.glb"), before)
        clothes()
        count("Тонкая")
        bench.open_clip()
        clothes()
        expect(heading("Ткань, тонкая: готово")).to_be_visible(timeout=wait)
        shot("4-waits")
        button("Надеть").click()
        expect(heading("Ткань: тонкая", exact=True)).to_be_visible(timeout=30_000)
        count("Плотная")
        expect(heading("Ткань: плотная", exact=True)).to_be_visible(timeout=wait)
        assert page.locator(".bn-right").get_by_role("button", name="Посчитать заново").count() == 1  # one cloth lies there, not two
        # what did not come out says why and leaves the clothes as they were
        count("Держит форму")
        expect(heading("Ткань, держит форму: не вышло")).to_be_visible(timeout=wait)
        expect(page.get_by_text("такую считать не умею")).to_be_visible()
        shot("5-refused")
        button("Убрать").click()
        expect(heading("Ткань, держит форму: не вышло")).to_have_count(0)
        expect(heading("Ткань: плотная", exact=True)).to_be_visible()
        assert len(jobs()) == 4
    print(json.dumps({"bones": len(bones), "moved": round(max(moved.values()), 3), "report": bench.report(jobs()[-1])}, ensure_ascii=False))


def fixtures(temp):
    """The solver of this file in place of the real one."""
    (temp / "pack" / "engines").mkdir(parents=True)
    (temp / "pack" / "engines" / f"{ENGINE['id']}.json").write_text(json.dumps(ENGINE), encoding="utf-8")
    engine_exec.ask = swing_the_skirt
    engines.register_pack(temp / "pack")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--real", action="store_true")
    ask.add_argument("--character", type=Path)
    ask.add_argument("--motion", type=Path)
    ask.add_argument("--fabric", choices=list(FABRICS), default="usual")
    ask.add_argument("--shots")
    args = ask.parse_args()
    figure = None if args.character else lambda folder: dress(STUDIO / "ui" / "figures" / "man.glb", folder / "dressed.glb")
    run(args, "bb-motion-cloth-", check, None if args.real else fixtures, figure)


if __name__ == "__main__":
    main()
