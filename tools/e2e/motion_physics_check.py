"""«Анимация персонажа», «Правка», «Физика»: capsules by the shape of the body, from the first chain to the files for Unity.

Without arguments: a ready figure in a skirt made here and a drawn walk. With a character and a movement of one's own the same
way is walked over them, and the film shows what the hands do to the skirt (``--part Волосы`` — to the hair):

    python -B tools/e2e/motion_physics_check.py [--shots DIR]
    python -B tools/e2e/motion_physics_check.py --character hero.glb --motion hands.glb --part Одежда --shots DIR
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from bench_stage import STUDIO, run
from motion_cloth_check import dress
from playwright.sync_api import expect


def check(bench):
    args, page, shot = bench.args, bench.page, bench.shot
    panel, card = page.locator(".bn-physics"), page.locator(".bn-right")
    # a row says its name and how much of it there is; beside it stands its switch
    row = lambda name: panel.locator(".bn-layer.is-row").filter(has=page.get_by_role("button", name=re.compile(f"^{name}"))).first
    count = lambda name: int(re.search(r"капсул: (\d+)", row(name).inner_text())[1])
    switch = lambda name: row(name).get_by_role("button", name=re.compile("^(Вкл|Выкл)$"))
    # what the browser keeps of this character
    kept = lambda: page.evaluate("Object.entries(localStorage).filter(([k]) => k.startsWith('bb-physics:')).map(([, v]) => JSON.parse(v))[0]")
    auto = lambda group=None: [c for c in kept()["colliders"] if c.get("auto") and group in (None, c.get("group"))]

    bench.open_clip()
    bench.side("Физика")
    expect(panel.get_by_text("Капсулы по форме тела встанут сами")).to_be_visible()

    # the first chain puts capsules along the whole body: hands and feet too
    switch(args.part).click()
    expect(row("Всё тело")).to_be_visible(timeout=60_000)
    usual = {name: count(name) for name in ("Всё тело", "Корпус", "Голова и шея", "Руки", "Ладони и пальцы", "Ноги и стопы")}
    assert all(usual.values()) and usual["Ладони и пальцы"] >= 2 and usual["Всё тело"] == len(auto()) >= sum(v for k, v in usual.items() if k != "Всё тело"), usual
    assert {c["bone"] for c in auto("legs")} and any(re.search("foot|toe", c["bone"], re.I) for c in auto("legs"))
    row("Всё тело").get_by_role("button").first.click()
    expect(card.get_by_role("heading", name="Всё тело")).to_be_visible()
    shot("1-body")

    # fewer and back again: the same capsules come back
    before = auto()
    many = page.get_by_role("group", name="Сколько капсул по телу")
    many.get_by_role("button", name="Меньше").click()
    expect(many.get_by_role("button", name="Меньше")).to_have_attribute("aria-pressed", "true")
    assert 0 < count("Всё тело") < usual["Всё тело"]
    shot("2-fewer")
    many.get_by_role("button", name="Обычно").click()
    assert auto() == before

    # thicker palms: only they grow
    row("Ладони и пальцы").get_by_role("button").first.click()
    slider = card.get_by_role("slider", name="Толще")
    slider.focus()
    for _ in range(5):
        page.keyboard.press("ArrowRight")
    page.wait_for_timeout(400)
    grown = {c["id"]: c["radius"] for c in auto()}
    assert all(abs(grown[c["id"]] - c["radius"] - (.005 if c["group"] == "hands" else 0)) < 2e-4 for c in before)
    shot("3-palms")
    bench.fits(card.get_by_role("heading", name="Ладони и пальцы"), "3-palms")

    # what is switched off stays off when their number changes, one moved by hand is not put twice
    switch("Голова и шея").click()
    row("Корпус").get_by_role("button").first.click()
    card.locator("summary", has_text="По одной").click()
    name = card.locator(".bn-physics-list .bn-layer-name").first
    title = name.inner_text()
    name.click()
    radius = card.get_by_label("Радиус, см")
    radius.fill("3")
    radius.press("Tab")
    page.wait_for_timeout(400)
    mine = [c for c in kept()["colliders"] if not c.get("auto") and c["id"] != "floor"]
    assert len(mine) == 1 and mine[0]["name"] == title and abs(mine[0]["radius"] - .03) < 1e-6 and count("Корпус") == usual["Корпус"] - 1
    many.get_by_role("button", name="Обычно").click()
    page.wait_for_timeout(300)
    assert [c for c in kept()["colliders"] if not c.get("auto") and c["id"] != "floor"] == mine and count("Корпус") == usual["Корпус"] - 1
    assert all(c["on"] is False for c in auto("head")) and all(c["on"] for c in auto("arms"))
    assert next(c["radius"] for c in auto("hands")) == grown[auto("hands")[0]["id"]]
    row(title).get_by_role("button").first.click()
    card.get_by_role("button", name="Удалить", exact=True).click()
    many.get_by_role("button", name="Обычно").click()
    switch("Голова и шея").click()
    page.wait_for_timeout(300)
    assert len(auto()) == len(before) and all(c["on"] for c in auto())

    # the movement with them
    row(args.part).get_by_role("button").first.click()
    shot("4-swings")
    frames = page.get_by_label("Кадр", exact=True).first
    last = int(float(frames.get_attribute("max") or 0)) or args.last
    bench.side("Файлы")  # the figure alone, without the lines of the physics and the bones over it, and closer
    page.get_by_role("button", name="Кости", exact=True).click()
    stage = page.locator(".bn-canvas canvas").first.bounding_box()
    page.mouse.move(stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] / 2)
    for _ in range(args.closer):
        page.mouse.wheel(0, -120)
        page.wait_for_timeout(60)
    for name, turn in (("5-moves", 0), ("5-moves-side", 90), ("5-moves-behind", 90)):
        bench.film(name, 0, last, turn=turn)
    page.get_by_role("button", name="Кости", exact=True).click()
    bench.side("Физика")

    # what goes to Unity
    got = {}
    page.on("download", lambda d: got.__setitem__(d.suggested_filename, d))
    page.get_by_role("button", name="Для ткани Unity").click()
    for _ in range(40):
        if len(got) == 3:
            break
        page.wait_for_timeout(100)
    assert {"SpringChains.cs", "ClothCapsules.cs"} < set(got) and len(got) == 3, list(got)
    file = json.loads(Path(got[next(n for n in got if n.endswith(".json"))].path()).read_text(encoding="utf-8"))
    assert file["schema"] == "spring-chains/v2" and file["joints"] and 2 <= len(file["cloth"]) <= 16
    if args.part == "Одежда":
        assert file["ties"], "the cloth between the chains of a skirt"
    assert max(n for j in file["joints"] for n in [*j["whole"], *(o["n"] for o in j["odd"])]) < len(file["colliders"])

    # capsules set before, one for a bone, stay until a person asks for new ones
    page.evaluate("""() => { const k = Object.keys(localStorage).find(k => k.startsWith('bb-physics:')), v = JSON.parse(localStorage[k]); delete v.fit;
        const floor = v.colliders.find(c => c.id === 'floor'), one = v.colliders.find(c => c.group === 'trunk'); v.colliders = [floor, { ...one, id: 'auto-' + one.bone, group: undefined, base: undefined }]; localStorage[k] = JSON.stringify(v); }""")
    bench.open_clip()
    bench.side("Физика")
    expect(panel.get_by_text("Сейчас стоят прежние капсулы")).to_be_visible()
    assert len(auto()) == 1
    shot("6-earlier")
    many.get_by_role("button", name="Обычно").click()
    expect(row("Всё тело")).to_be_visible(timeout=60_000)
    assert len(auto()) == len(before)
    print(json.dumps({"capsules": usual, "joints": len(file["joints"]), "ties": len(file["ties"]), "file, KB": round(len(json.dumps(file)) / 1024)}, ensure_ascii=False))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--character", type=Path)
    ask.add_argument("--motion", type=Path)
    ask.add_argument("--part", default="Одежда", help="what swings, as the screen names it")
    ask.add_argument("--last", type=int, default=30, help="the last frame of the film")
    ask.add_argument("--closer", type=int, default=4, help="how many turns of the wheel to come closer for the film")
    ask.add_argument("--shots")
    args = ask.parse_args()
    args.real = False
    figure = None if args.character else lambda folder: dress(STUDIO / "ui" / "figures" / "man.glb", folder / "dressed.glb")
    run(args, "bb-motion-physics-", check, None, figure)


if __name__ == "__main__":
    main()
