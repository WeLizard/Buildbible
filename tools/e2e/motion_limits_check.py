"""«Анимация персонажа», «Правка», «Проверка»: how far the joints go is told, and by whom — by people or by a file beside the model.

The figure of the workshop walks (``floor_walks.mjs``, node draws it); nothing outside is asked:

    python -B tools/e2e/motion_limits_check.py [--shots DIR]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from bench_stage import ROOT, run
from playwright.sync_api import expect

OWN = {"about": "проверка", "joints": {"knee": {"bend": 40, "back": 0}, "wrist": {"max": 60, "turn_in": 85, "turn_out": 90}}}


def check(bench):
    page = bench.page
    page.set_default_timeout(15_000)
    beside = bench.temp / "game" / "characters" / "joint_limits_on_the_spot.json"  # the file of the walk has a figure of its own: it is the character then
    fold = page.locator("details", has=page.locator("summary", has_text="Пределы суставов"))
    said = page.locator(".bn-mark", has_text="у этой модели до 40°")
    limit = page.get_by_role("button", name="Ограничить суставы")

    def opened():
        bench.open_clip()
        bench.side("Проверка")
        expect(fold).to_be_visible()
        if fold.get_attribute("open") is None:
            fold.locator("summary").click()

    # without a file of its own the model goes as far as people do
    opened()
    expect(fold.locator("summary")).to_have_text("Пределы суставов: как у людей")
    expect(fold.locator("li", has_text="Локоть")).to_have_text("Локоть: сгиб 160°, назад 12°")
    expect(fold.locator("li")).to_have_count(6)
    expect(said).to_have_count(0)
    bench.shot("1-people")

    # with it — as far as the file tells, in the words of the remarks too, and the joints are brought inside
    beside.write_text(json.dumps(OWN), encoding="utf-8")
    opened()
    expect(fold.locator("summary")).to_have_text("Пределы суставов: свои у этой модели")
    expect(fold.locator("li", has_text="Колено")).to_have_text("Колено: сгиб 40°, назад 0°")
    expect(fold.locator("li", has_text="Кисть")).to_contain_text("к ладони 60°, к тылу 60°, к большому пальцу 40°, к мизинцу 50°, поворот внутрь 85°, поворот наружу 90°")
    expect(fold.locator("li", has_text="Локоть")).to_contain_text("как у людей")
    expect(fold).to_contain_text("joint_limits_on_the_spot.json")
    expect(said.first).to_be_visible(timeout=30_000)
    bench.shot("2-own")
    for width in (1600, 1000, 820, 600, 400):
        bench.resize(width, 900)
        if not fold.is_visible():  # in a narrow window the card is called over the scene
            bench.side("Проверка")
        expect(fold).to_be_visible()
        fold.evaluate("n => n.scrollIntoView({ block: 'nearest' })")  # at once: the card is drawn anew after a change of width, and a wait for it to stand still may lose it
        bench.shot(f"3-{width}")
        assert fold.evaluate("n => n.scrollWidth <= n.clientWidth + 1"), width
        box = fold.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1, (width, box)
    bench.resize(1440, 900)
    limit.click()
    expect(said).to_have_count(0, timeout=30_000)
    bench.shot("4-limited")

    # a file that cannot be read is named, and the figure goes on as people do
    beside.write_text('{"joints": {"tail": {"bend": 5}}}', encoding="utf-8")
    opened()
    expect(fold.locator("summary")).to_have_text("Пределы суставов: как у людей")
    bench.shot("5-wrong-file")
    for _ in range(150):  # the stage hears a message as it comes: the message itself is gone in seconds, sooner than a busy computer draws the card
        if bench.errors:
            break
        page.wait_for_timeout(100)
    assert bench.errors and all("сустава tail нет" in e for e in bench.errors), bench.errors
    bench.errors.clear()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--shots")
    args = ask.parse_args()
    with tempfile.TemporaryDirectory(prefix="bb-limits-walk-") as folder:
        subprocess.run(["node", str(ROOT / "tools" / "e2e" / "floor_walks.mjs"), folder], check=True, timeout=120)
        args.real, args.character, args.motion = False, None, Path(folder) / "on_the_spot.glb"
        run(args, "bb-motion-limits-", check)
    print("пределы суставов: всё сошлось")


if __name__ == "__main__":
    main()
