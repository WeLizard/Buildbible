"""«Анимация персонажа», «Правка», «Части тела»: a model whose bones are bone_0, bone_1… is known by its build, and a person puts right
what has been known wrong — one side by hand, the other one by itself. What he has said is there when the model is opened again.

The figure of the workshop with its bones renamed; nothing outside is asked:

    python -B tools/e2e/motion_naming_check.py [--shots DIR]
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import tempfile
from pathlib import Path

from bench_stage import STUDIO, run
from playwright.sync_api import expect


def nameless(source: Path, target: Path) -> dict:
    """A copy of the model with bones that say nothing: {was: is}."""
    data = source.read_bytes()
    size = struct.unpack("<I", data[12:16])[0]
    doc, called = json.loads(data[20:20 + size]), {}
    for n, i in enumerate(doc["skins"][0]["joints"]):
        called[doc["nodes"][i]["name"].split(":")[-1]] = doc["nodes"][i]["name"] = f"bone_{n}"
    doc.pop("animations", None)
    text = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    text += b" " * (-len(text) % 4)
    rest = data[20 + size:]
    target.write_bytes(struct.pack("<4sII", b"glTF", 2, 20 + len(text) + len(rest)) + struct.pack("<I4s", len(text), b"JSON") + text + rest)
    return called


def check(bench):
    page, bone = bench.page, bench.bones
    page.set_default_timeout(15_000)
    parts, known = page.locator(".bn-parts"), page.locator(".bn-known")
    what = page.get_by_label("Что это за кость")

    def opened():
        page.goto(f"{bench.base}/api/workbench/ui/motion-studio/index.html?project={bench.pid}")
        page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="Правка").click(timeout=30_000)
        bench.side("Файлы")
        row = page.locator(".bn-file", has_text=bench.args.character.name).first
        row.get_by_role("button", name="Открыть").click(timeout=30_000)
        expect(page.locator(".bn-opened", has_text=bench.args.character.name).first).to_be_visible(timeout=60_000)
        bench.side("Части")

    def choose(part, name):
        row = parts.locator(".bn-part", has=page.get_by_role("button", name=re.compile(f"^{part}")))
        if "is-open" not in (row.get_attribute("class") or ""):
            row.locator(".bn-part-name").click()
        row.locator("li button").filter(has_text=re.compile(f"^{name}(?!\\d)")).click()

    # nothing in the names, and still the body is there, and it is said how it was known
    opened()
    expect(known).to_contain_text("узнаны по строению")
    for part in ("Левая рука", "Правая рука", "Левая нога", "Правая нога"):
        expect(parts.get_by_role("button", name=re.compile(f"^{part}"))).to_be_visible()
    choose("Левая рука", bone["LeftForeArm"])
    expect(what.locator("option:checked")).to_have_text("Предплечье")
    expect(parts.locator("li [aria-current] small")).to_have_text("Предплечье")
    bench.shot("1-by-build")

    # a person calls the bone otherwise: the twin is called alike, the word is kept with the model
    choose("Левая рука", bone["LeftShoulder"])
    with page.expect_response(re.compile("/workbench/")) as kept:
        what.select_option("leftUpperArm")
    assert kept.value.ok, kept.value.text()
    expect(known).to_contain_text("названа вами")
    expect(what.locator("option:checked")).to_have_text("Плечо")
    bench.shot("2-said")
    saved = [json.loads(p.read_text(encoding="utf-8")) for p in (bench.temp / "state" / "workbench" / "rigs").glob("*.json")]
    assert len(saved) == 1 and saved[0]["bones"] == {"leftUpperArm": bone["LeftShoulder"], "rightUpperArm": bone["RightShoulder"]}, saved
    opened()
    expect(known).to_contain_text("названа вами")
    choose("Правая рука", bone["RightShoulder"])
    expect(what.locator("option:checked")).to_have_text("Плечо")
    for width in (1600, 1000, 820, 600, 400):
        bench.resize(width, 900)
        if not known.is_visible():
            if what.is_visible():  # the card of the bone lies over the buttons in a narrow window
                page.get_by_role("button", name="Свойства").first.click()
            bench.side("Части")
        known.scroll_into_view_if_needed()
        assert known.evaluate("n => n.scrollWidth <= n.clientWidth + 1"), width
        bench.shot(f"3-list-{width}")
        if not what.is_visible():
            if width <= 600:  # there the list lies over the button
                page.locator(".bn-left").get_by_role("button", name="Убрать карточку").click()
            page.get_by_role("button", name="Свойства").first.click()
        what.scroll_into_view_if_needed()
        box = what.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1, (width, box)
        bench.shot(f"4-bone-{width}")
    bench.resize(1440, 900)

    # and takes it back
    if not known.is_visible():
        bench.side("Части")
    page.get_by_role("button", name="Забыть мои названия").click()
    expect(known).to_contain_text("По именам костей не понять")
    assert not list((bench.temp / "state" / "workbench" / "rigs").glob("*.json"))
    choose("Левая рука", bone["LeftArm"])
    expect(what.locator("option:checked")).to_have_text("Плечо")
    bench.shot("5-forgotten")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--shots")
    args = ask.parse_args()
    with tempfile.TemporaryDirectory(prefix="bb-naming-") as folder:
        args.real, args.character, args.motion = False, Path(folder) / "nameless.glb", None
        bones = nameless(STUDIO / "ui" / "figures" / "man.glb", args.character)

        def named(bench):
            bench.bones = bones
            check(bench)
        run(args, "bb-motion-naming-", named)
    print("названия костей: всё сошлось")


if __name__ == "__main__":
    main()
