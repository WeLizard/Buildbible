"""«Анимация персонажа», «Риггинг», «Посадить на эталон»: a model of the project takes the skeleton of another one and is opened at once,
a thing that has no skeleton to give is not offered;
what came of it is said in words, a pair that cannot be made is refused in words too, and the block stands whole in a narrow window.

The figures of the workshop; nothing outside is asked:

    python -B tools/e2e/motion_seat_check.py [--shots DIR]
"""
from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import struct
import sys
import tempfile
from pathlib import Path

from bench_stage import STUDIO, run
from PIL import Image, ImageChops
from playwright.sync_api import expect

FIGURES = STUDIO / "ui" / "figures"


def bare(source: Path, target: Path, thing: bool = False) -> None:
    """The movements of the model without its body. ``thing`` — the other way round: one mesh, and nothing that could be a skeleton."""
    data = source.read_bytes()
    size = struct.unpack("<I", data[12:16])[0]
    doc = json.loads(data[20:20 + size])
    if thing:
        doc["nodes"], doc["scenes"], doc["scene"] = [{"name": "chair", "mesh": 0}], [{"nodes": [0]}], 0
        doc.pop("skins", None), doc.pop("animations", None)
    else:
        for node in doc["nodes"]:
            node.pop("mesh", None), node.pop("skin", None)
        doc.pop("meshes", None)
    text = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    text += b" " * (-len(text) % 4)
    rest = data[20 + size:]
    target.write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(text) + len(rest)) + struct.pack("<I4s", len(text), b"JSON") + text + rest)


def check(bench):
    page = bench.page
    page.set_default_timeout(15_000)
    block = page.locator(".rb-resource", has_text="Посадить на эталон")
    standard, seat = block.get_by_label("Эталон"), block.get_by_role("button", name="Посадить")
    name, rows = page.locator(".rb-source strong"), block.locator(".rb-seat")
    page.goto(f"{bench.base}/api/workbench/ui/motion-studio/index.html?project={bench.pid}")
    page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="Правка").click(timeout=30_000)
    bench.side("Файлы")
    page.locator(".bn-file", has_text="hero.glb").first.get_by_role("button", name="Открыть").click(timeout=30_000)
    expect(page.locator(".bn-opened", has_text="hero.glb").first).to_be_visible(timeout=60_000)
    page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="Риггинг").click()
    expect(name).to_contain_text("hero", timeout=30_000)
    # the look over the clip in «Правка» stops here, and the model stands at rest, where its handles are
    page.wait_for_timeout(1500)
    bench.shot("0-rest")
    seen = []
    for _ in range(2):
        seen.append(Image.open(io.BytesIO(page.locator(".rb-view").screenshot())).convert("L"))
        page.get_by_role("button", name="Сбросить").click()
        page.wait_for_timeout(500)
    other = sum(ImageChops.difference(*seen).point(lambda v: 255 * (v > 24)).histogram()[255:])
    assert other < 0.002 * seen[0].width * seen[0].height, f"the model stands otherwise than its handles: {other} points of the picture"

    # the model itself is not offered as its own standard, and nothing is done till one is chosen
    block.locator("summary").first.click()
    expect(seat).to_be_disabled()
    expect(standard.locator("option", has_text="fox.glb")).to_have_count(1, timeout=30_000)
    expect(standard.locator("option", has_text="hero.glb")).to_have_count(0)
    expect(standard.locator("option", has_text="chair.glb")).to_have_count(0, timeout=15_000)
    expect(standard.locator("option", has_text="fox-moves.glb")).to_have_count(1)  # no body, but there are bones
    # the characters are under their own heading, before everything else
    assert standard.locator("optgroup").first.get_attribute("label") == "Персонажи"
    expect(standard.locator("optgroup[label='Персонажи'] option", has_text="fox.glb")).to_have_text("fox · fox.glb")
    bench.shot("1-block")

    # chosen once, before it was known to have no skeleton: it is said why it cannot be taken
    thing = standard.locator("option", has_text="fox.glb").get_attribute("value").replace("fox.glb", "chair.glb")
    page.evaluate("([pid, key]) => localStorage.setItem('bb-motion-standard:' + pid, key)", [bench.pid, thing])
    for _ in range(2):
        block.locator("summary").first.click()
    lacks = block.get_by_text(re.compile("^В модели «chair.*» нет скелета"))
    expect(lacks).to_be_visible()
    expect(seat).to_be_disabled()
    bench.shot("1-thing")

    standard.select_option(label=standard.locator("option", has_text="fox.glb").inner_text())
    expect(lacks).to_have_count(0)
    seat.click()
    expect(rows.first).to_contain_text("Готово", timeout=90_000)
    expect(rows.first).to_contain_text("Кожа не сдвинулась, поза эталона сошлась.")
    bench.shot("2-made")
    for width in (1600, 1000, 820, 600, 400):
        bench.resize(width, 900)
        if not block.is_visible():
            page.locator(".rb-mobile").get_by_role("button", name="Цепи").click()
        rows.first.scroll_into_view_if_needed()
        for part in (standard, seat, rows.first):
            box = part.bounding_box()
            assert box and box["x"] >= 0 and box["x"] + box["width"] <= width + 1, (width, box)
        assert block.evaluate("n => n.scrollWidth <= n.clientWidth + 1"), width
        bench.shot(f"3-{width}")
    bench.resize(1440, 900)

    # the new file is a model of the project, with the bones of the standard
    rows.first.get_by_role("button", name="Открыть").click()
    expect(name).to_contain_text("hero_on_fox", timeout=60_000)
    expect(page.get_by_label("Кость для замера", exact=True).locator("option", has_text=re.compile("^spine_01$"))).to_have_count(1, timeout=30_000)
    page.locator(".rb-cameras").get_by_role("button", name="Кости").click()
    page.wait_for_timeout(600)
    bench.shot("4-opened")

    # a movement of the standard is played by the new model without carrying it over
    page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="Правка").click()
    page.wait_for_timeout(500)
    if not page.locator(".bn-file").first.is_visible():  # the list is left open since the beginning
        bench.side("Файлы")
    page.locator(".bn-file", has_text="fox-moves.glb").first.get_by_role("button", name="Открыть").click(timeout=30_000)
    expect(page.locator(".bn-opened", has_text="fox-moves.glb").first).to_be_visible(timeout=60_000)
    strip = page.locator(".bn-stage")  # the clips of the file that is open now: the fox has three
    expect(strip).to_have_text([re.compile(f"^{name}") for name in ("Покой", "Шаг", "Бег")], timeout=30_000)
    strip.filter(has_text="Бег").click()
    page.wait_for_timeout(600)
    bench.film("5-clip-of-the-standard", 0, 16, turn=70)
    page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="Риггинг").click()

    # the choice is remembered; a man is not put on a cat, and it is said why
    expect(standard.locator("option:checked")).to_contain_text("fox.glb")
    standard.select_option(label=standard.locator("option", has_text="cat.glb").inner_text())
    seat.click()
    expect(rows.first).to_contain_text("Не вышло", timeout=90_000)
    expect(rows.first).to_contain_text("эталон стоит на четырёх лапах, а модель на двух ногах")
    bench.shot("6-refused")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--shots")
    args = ask.parse_args()
    with tempfile.TemporaryDirectory(prefix="bb-seat-") as folder:
        args.real, args.character, args.motion = False, Path(folder) / "hero.glb", Path(folder) / "fox-moves.glb"
        bare(FIGURES / "fox.glb", args.motion)
        shutil.copyfile(FIGURES / "man.glb", args.character)
        bare(FIGURES / "fox.glb", Path(folder) / "chair.glb", thing=True)
        args.more = [FIGURES / "fox.glb", FIGURES / "cat.glb", Path(folder) / "chair.glb"]
        run(args, "bb-motion-seat-", check)
    print("посадка на эталон: всё сошлось")


if __name__ == "__main__":
    main()
