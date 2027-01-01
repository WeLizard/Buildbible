"""«Анимация персонажа», «Правка», «Пол»: the floor goes under the clip, its speed is found by eye and stays with the clip.

A ready figure walks on the spot and over the floor at a known speed (``floor_walks.mjs``, node draws both); nothing outside is asked:

    python -B tools/e2e/motion_floor_check.py [--shots DIR]
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from bench_stage import ROOT, run
from playwright.sync_api import expect

SPEED = 1.3
WALKS = ("on_the_spot", "travels")


def number(text, pattern):
    found = re.search(pattern, text)
    assert found, f"«{text}» says nothing of {pattern}"
    return float(found.group(1).replace(",", "."))


def check(bench):
    page = bench.page
    page.set_default_timeout(10_000)
    bench.open_clip()
    floor, panel = page.get_by_label("Пол", exact=True), page.get_by_role("group", name="Пол под персонажем")
    exact, slide = panel.get_by_label("Скорость пола, метров в секунду"), panel.get_by_label("Скорость пола", exact=True)
    says, tool = panel.locator(".bn-floor-says"), page.get_by_role("toolbar", name="Вид сцены")
    act = lambda name: panel.get_by_role("button", name=name)
    frame = lambda n: (page.get_by_label("Кадр", exact=True).first.fill(str(n)), page.keyboard.press("Tab"))
    undo = page.get_by_role("button", name="Отменить", exact=True).first
    expect(panel).to_be_hidden()

    # the walk on the spot: the floor goes as the feet tell, and they hold it
    floor.select_option(label="едет")
    expect(panel).to_be_visible()
    expect(exact).to_have_value(re.compile(r"1\.(29|3\d)"))
    expect(says).to_have_text("Стопы держатся за пол")
    expect(act("Сохранить скорость")).to_have_count(0)
    frame(12)
    bench.shot("1-holds")
    tool.get_by_role("button", name="Линейка на полу").click()
    frame(24)
    bench.shot("2-ruler")

    # it plays more than a round: the way goes on and does not begin again with the clip
    lap = number(panel.inner_text(), r"за круг ([\d,]+) м")
    assert abs(lap - SPEED * 64 / 30) < 0.12, lap
    page.get_by_role("button", name="Играть").first.click()
    page.wait_for_function("lap => parseFloat(/Пройдено ([\\d,]+)/.exec(document.querySelector('.bn-floor').textContent)?.[1].replace(',', '.')) > lap * 1.3", arg=lap, timeout=30_000)
    page.get_by_role("button", name="Пауза").first.click()
    bench.shot("3-second-round")
    page.keyboard.press("Home")
    frame(20)

    # the slider is pulled by the mouse: the feet leave their marks, and it is said by how much
    box = slide.bounding_box()
    share = float(exact.input_value()) / float(slide.get_attribute("max"))
    page.mouse.move(box["x"] + 8 + (box["width"] - 16) * share, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * .8, box["y"] + box["height"] / 2, steps=8)
    expect(says).to_contain_text("Стопа уходит от следа на")
    pulled = float(exact.input_value())
    assert pulled > SPEED + .2, pulled
    expect(act("Подогнать ноги")).to_have_count(0)  # nothing is offered while it is still in the hand
    bench.shot("4-pulled")
    page.mouse.up()
    expect(act("Подогнать ноги")).to_be_visible()
    assert abs(float(exact.input_value()) - pulled) < .02
    bench.shot("5-wrong-speed")

    # the legs are put right by it, or the tempo is; each is one step to take back
    exact.fill("1.7")
    page.keyboard.press("Tab")
    expect(exact).to_have_value("1.70")
    off = number(says.inner_text(), r"на (\d+) см")
    act("Подогнать ноги").click()
    expect(says).to_have_text("Стопы держатся за пол", timeout=20_000)
    expect(exact).to_have_value("1.70")
    bench.shot("6-legs-put-right")
    undo.click()
    expect(says).to_have_text(f"Стопа уходит от следа на {off:.0f} см")
    act("Подогнать темп").click()
    expect(says).to_have_text("Стопы держатся за пол", timeout=20_000)
    expect(exact).to_have_value("1.70")
    shorter = number(panel.inner_text(), r"за круг ([\d,]+) м")
    assert abs(shorter - lap) < .15, f"a step is as long as it was: {shorter} and {lap}"
    undo.click()
    expect(says).to_contain_text("Стопа уходит")

    # the number stays with the clip: the project knows it, and the clip is opened with it
    exact.fill("1.42")
    page.keyboard.press("Tab")
    act("Сохранить скорость").click()
    expect(panel).to_contain_text("Сохранено: 1,42 м/с")
    key = "product:characters/on_the_spot.glb"
    ask = lambda: bench.context.request.post(f"{bench.base}/api/workbench/tools/review-board/action", headers={"Origin": bench.base}, data={"action": "list_movements", "payload": {"project_id": bench.pid}}).json()["speeds"]
    assert ask() == {key: 1.42}
    bench.shot("7-kept")
    page.evaluate("localStorage.clear()")
    bench.open_clip()
    floor.select_option(label="едет")
    expect(exact).to_have_value("1.42")
    expect(panel).to_contain_text("Сохранено: 1,42 м/с")
    act(re.compile("^Как у стоп")).click()
    expect(exact).to_have_value(re.compile(r"1\.(29|3\d)"))
    act("Забыть сохранённую").click()
    expect(act("Забыть сохранённую")).to_have_count(0)
    assert ask() == {}

    # in the windows the owner keeps the Studio in the panel covers nothing
    exact.fill("1.6")
    page.keyboard.press("Tab")
    expect(act("Сохранить скорость")).to_be_visible()
    for width, height in ((1600, 950), (1000, 850), (820, 900), (600, 900), (400, 850), (844, 390)):
        bench.resize(width, height)
        bench.shot(f"8-{width}")
        expect(panel).to_be_visible()
        mine, parts = panel.bounding_box(), [n.bounding_box() for n in panel.locator(".bn-floor-speed > *, .bn-floor-exact, .bn-floor-says, .bn-floor > .bn-muted, .bn-floor-acts > *").all() if n.is_visible()]
        for k, a in enumerate(parts):
            assert a["x"] >= mine["x"] and a["x"] + a["width"] <= mine["x"] + mine["width"] + 1, (width, a)
            for b in parts[k + 1:]:
                over = min(a["x"] + a["width"], b["x"] + b["width"]) - max(a["x"], b["x"]), min(a["y"] + a["height"], b["y"] + b["height"]) - max(a["y"], b["y"])
                assert min(over) <= 1, f"at {width} words lie on words: {a} {b}"
        assert mine["x"] >= 0 and mine["x"] + mine["width"] <= width + 1, (width, mine)
        assert panel.evaluate("n => n.scrollWidth <= n.clientWidth + 1"), width
        for other in (".bn-dock", ".bn-rail", ".bn-looks", ".bn-tabs", ".bn-set"):
            node = page.locator(other).first
            expect(node).to_be_attached()
            if node.is_visible():
                its = node.bounding_box()
                over = min(mine["x"] + mine["width"], its["x"] + its["width"]) - max(mine["x"], its["x"]), min(mine["y"] + mine["height"], its["y"] + its["height"]) - max(mine["y"], its["y"])
                assert min(over) <= 1, f"at {width} the panel lies on {other} by {over}"
    # the card of properties is called over the scene in such a window: it comes and goes, the panel stays usable under it
    for width in (820, 600, 400):
        bench.resize(width, 900)
        tool.get_by_role("button", name="Свойства").click()
        card = page.get_by_role("complementary", name="Свойства")
        expect(card).to_be_visible()
        bench.shot(f"8-{width}-card")
        its, mine = card.bounding_box(), panel.bounding_box()
        assert its["y"] + its["height"] <= mine["y"] + 1, f"at {width} the card lies on the panel: {its} {mine}"
        tool.get_by_role("button", name="Свойства").click()
        expect(card).to_be_hidden()
    bench.resize(1440, 900)
    undo.click()

    # the walk that travels: the floor rests under it, it is far away in the end and still before the camera
    row = page.locator(".bn-file", has_text="travels.glb").first
    # the panel leaves with the clip it spoke of: on a slow machine it stayed for a while, and a speed typed into it was lost
    page.evaluate("""() => { const gone = new MutationObserver(() => {
        if (!document.querySelector('.bn-opened')?.textContent.includes('travels')) return;
        gone.disconnect(); window.panelLeft = document.querySelector('.bn-floor').hidden; });
      gone.observe(document.querySelector('.bench'), { childList: true, subtree: true, characterData: true }); }""")
    row.get_by_role("button", name="Открыть").click()
    expect(page.locator(".bn-opened", has_text="travels.glb").first).to_be_visible(timeout=30_000)
    assert page.evaluate("window.panelLeft") is True, "the panel of the floor still tells of the clip before"
    expect(panel).to_be_visible(timeout=30_000)
    expect(exact).to_have_value(re.compile(r"1\.(29|3\d)"))
    expect(says).to_have_text("Стопы держатся за пол")
    frame(50)
    bench.shot("9-travels")
    exact.fill("2.2")
    page.keyboard.press("Tab")
    expect(says).to_contain_text("Стопа уходит")
    act("Подогнать ноги").click()
    expect(says).to_have_text("Стопы держатся за пол", timeout=20_000)
    bench.shot("10-travels-faster")

    # its way is a layer that goes by the speed: nothing is written there by hand, and it is not taken for the layer of corrections
    layers = page.locator("details", has=page.locator("summary", has_text="Слои правок"))
    if layers.get_attribute("open") is None:
        layers.locator("summary").click()
    way = layers.locator(".bn-layer", has_text="Путь")
    expect(way).to_contain_text("по скорости пола")
    expect(way.locator("button.bn-layer-name")).to_have_count(0)
    expect(layers.get_by_role("button", name="Удалить слой")).to_be_disabled()
    bench.shot("10-layers")

    # what is kept leaves the steps back where they were, also when the list of movements is read anew
    act("Сохранить скорость").click()
    expect(panel).to_contain_text("Сохранено: 2,20 м/с")
    assert ask() == {"product:characters/travels.glb": 2.2}
    with page.expect_response(lambda r: r.url.endswith("/review-board/action") and "list_movements" in (r.request.post_data or "")):
        page.evaluate("dispatchEvent(new Event('focus'))")
    page.wait_for_timeout(300)
    expect(undo).to_be_enabled()
    undo.click()
    expect(says).to_contain_text("Стопа уходит")
    page.get_by_role("button", name="Вернуть", exact=True).first.click()
    expect(says).to_have_text("Стопы держатся за пол", timeout=20_000)
    expect(exact).to_have_value("2.20")
    floor.select_option(label="на месте")
    expect(panel).to_be_hidden()
    frame(20)
    bench.shot("11-stays")
    floor.select_option(label="как в клипе")
    bench.shot("12-as-in-the-clip")
    page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="В игре").click()
    expect(panel).to_be_hidden()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--shots")
    args = ask.parse_args()
    with tempfile.TemporaryDirectory(prefix="bb-floor-walks-") as folder:
        subprocess.run(["node", str(ROOT / "tools" / "e2e" / "floor_walks.mjs"), folder], check=True, timeout=120)
        args.real, args.character, args.motion = False, None, Path(folder) / f"{WALKS[0]}.glb"
        run(args, "bb-motion-floor-", check, lambda temp: shutil.copyfile(Path(folder) / f"{WALKS[1]}.glb", temp / "game" / "characters" / f"{WALKS[1]}.glb"))
    print("пол под персонажем: всё сошлось")


if __name__ == "__main__":
    main()
