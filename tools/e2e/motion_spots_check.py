"""«Анимация персонажа», «Правка»: places shown right on the figure. A click and a ring become remarks with a bone and a picture, stand
over the figure with their numbers, and keep the picture when only their seconds are changed.

    python -B tools/e2e/motion_spots_check.py [--shots DIR]
"""
from __future__ import annotations

import argparse
import math
import re
import time

from bench_stage import run
from playwright.sync_api import expect


def check(bench):
    page = bench.page
    page.set_default_timeout(10_000)
    bench.open_clip()
    pins, rings, words = page.locator(".bn-spot-pin"), page.locator(".bn-spots path"), page.get_by_label("Замечание", exact=True)

    def said(n, right=lambda all_: True):
        """The remarks in the Studio, once there are ``n`` of them and they are as they should be."""
        for _ in range(60):
            answer = bench.context.request.post(f"{bench.base}/api/workbench/tools/review-board/action", headers={"Origin": bench.base}, data={"action": "list_verdicts", "payload": {"project_id": bench.pid}}).json()
            found = [r for v in answer["verdicts"].values() for r in v.get("remarks", [])]
            if len(found) == n and right(found):
                return found
            time.sleep(.1)
        raise AssertionError(f"not {n} remarks as they should be: {found}")

    # a click on the figure: the bone under it, the picture he saw, a number beside the ring
    page.wait_for_timeout(1500)  # the camera has come to its place before the hand
    stage = page.locator(".bn-canvas canvas").first.bounding_box()
    x, y = stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] * .45
    page.get_by_role("button", name="Пометка", exact=True).first.click()
    page.mouse.click(x, y)
    words.fill("грудь проваливается")
    words.press("Enter")
    [one] = said(1)
    assert one["spot"]["on"] == "figure" and one["spot"]["bone"] and one["shot"] and one["at"] is not None, one
    expect(pins).to_have_text(["1"])
    path = [float(v) for v in re.findall(r"-?[\d.]+", rings.last.get_attribute("d"))[:2]]
    box = page.locator(".bn-spots").bounding_box()
    assert abs(path[0] + 11 + box["x"] - x) < 3 and abs(path[1] + box["y"] - y) < 3, (path, box, x, y)
    bench.shot("1-click")

    # its seconds are changed, the place is not: the picture stays with it
    pins.first.click()
    page.locator("summary", has_text="Уточнить").click()
    page.get_by_role("button", name="Ко всему клипу").click()
    page.get_by_role("button", name="Сохранить", exact=True).first.click()
    [again] = said(1, lambda all_: all_[0]["at"] is None)
    assert again["id"] == one["id"] and again["shot"] == one["shot"] and again["spot"] == one["spot"], again

    # a ring round a place is closed
    page.get_by_role("button", name="Пометка", exact=True).first.click()
    r = stage["height"] * .06
    page.mouse.move(x + r, y)
    page.mouse.down()
    for k in range(1, 24):
        page.mouse.move(x + r * math.cos(k * math.pi / 12), y + r * math.sin(k * math.pi / 12))
    page.mouse.up()
    words.fill("здесь складка")
    words.press("Enter")
    both = said(2)
    assert max(len(o["spot"]["line"]) for o in both) > 6 and all(o["shot"] for o in both)
    expect(pins).to_have_count(2)
    assert any((rings.nth(i).get_attribute("d") or "").endswith("Z") for i in range(rings.count()))
    bench.shot("2-ring")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shots", help="a folder for the pictures")
    args = ap.parse_args()
    args.character = args.motion = None
    args.real = False
    run(args, "bb-spots-", check)
    print("Пометки на персонаже: место, кость, снимок и номер на месте")


if __name__ == "__main__":
    main()
