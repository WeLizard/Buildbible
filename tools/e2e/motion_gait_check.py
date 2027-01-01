"""Браузерная проверка ходьбы и бега по числам: новое движение, рост с модели, дубль, правка рецепта, скорость на персонаже.

Движку ничего не нужно, поэтому проверка идёт целиком на любом компьютере. ``--shots`` сохраняет кадры, ``--character`` —
проверить на своём персонаже вместо готовой фигуры человека.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

from bench_stage import run
from playwright.sync_api import expect
from studio_stand import edge_flaws

OPERATION = "procedural-motion"
OUTPUTS = {"motion_glb", "sheet_png", "checks_json", "recipe_json"}


def check(bench):
    page = bench.page
    page.set_default_timeout(30_000)

    def last_frame():
        return int(page.locator(".bn-clock").inner_text().strip("/ "))

    def asset(link):
        response = bench.context.request.get(urljoin(page.url, link.get_attribute("href")))
        assert response.ok, response.text()
        return response.json()

    def send(label):
        button = page.get_by_role("button", name=label, exact=True)
        expect(button).to_be_enabled()
        with page.expect_response(lambda r: r.request.method == "POST" and r.url == bench.api + "/jobs") as started:
            button.click()
        assert started.value.ok, started.value.text()
        posted = started.value.request.post_data_json
        assert posted["operation"] == OPERATION and posted["params"]["engine"] == "gait-motion"
        return started.value.json()["id"], json.loads(posted["params"]["recipe_json"])

    def narrow(name):
        lost = {}
        for width in (1000, 820, 600, 400):
            page.set_viewport_size({"width": width, "height": 860})
            page.wait_for_timeout(300)
            speed = page.get_by_role("slider", name="Скорость", exact=True)
            if not speed.is_visible():
                page.get_by_role("toolbar", name="Панели и инструменты").get_by_role("button", name="Сделать").click()
            expect(speed).to_be_visible()
            assert page.locator(".bn-left").evaluate("n => n.scrollWidth <= n.clientWidth + 1"), f"форма шире своего места при {width}"
            side = page.locator(".bn-rail").bounding_box()
            assert side["x"] + side["width"] <= page.locator(".bn-left").bounding_box()["x"], f"форма закрывает колонку кнопок при {width}"
            for height in (640, 860):   # в низком окне видно, что потеряно сверху и снизу
                bench.resize(width, height)
                lost.update({f"{width}x{height}": flaws} if (flaws := edge_flaws(page)) else {})
            bench.shot(f"{name}-{width}")
        assert not lost, f"{name}: {json.dumps(lost, ensure_ascii=False, indent=1)}"
        page.set_viewport_size({"width": 1440, "height": 900})

    page.goto(f"{bench.base}/api/workbench/ui/motion-studio/index.html?project={bench.pid}")
    page.get_by_role("button", name="Инструменты", exact=True).click()
    tool = page.locator(".bn-tool", has=page.get_by_text("Ходьба и бег", exact=True))
    expect(tool.get_by_role("button", name="Открыть", exact=True)).to_be_visible()
    bench.shot("gait-tools")
    tool.get_by_role("button", name="Открыть", exact=True).click()
    start = page.get_by_role("dialog", name="Новое движение")
    start.get_by_role("radio", name=re.compile(r"^Человек ")).click()
    expect(start.get_by_role("button", name=re.compile(r"^Ajian Motion"))).to_contain_text("Не указано")  # словами, а не командой
    assert "buildbible" not in start.inner_text()
    bench.shot("gait-start")
    start.get_by_role("button", name=re.compile(r"^Ходьба и бег")).click()

    # персонаж сам встал в сцену, и рост взят с него
    hips = page.get_by_label("Высота таза, м", exact=True)
    expect(hips).not_to_have_value("0.85", timeout=60_000)
    stand = float(hips.input_value())
    assert .9 < stand < 1.05, stand
    page.get_by_role("button", name="Быстро", exact=True).click()
    page.wait_for_timeout(1500)  # проверка движения успевает пройти: стойку, с которой пришёл персонаж, она не судит
    expect(page.get_by_text(re.compile("^Программа заметила"))).to_have_count(0)
    for word in ("Принять", "Перенести на персонажа"):  # и результатом её не предлагает
        expect(page.get_by_role("button", name=word, exact=True)).to_have_count(0)
    bench.shot("gait-form")
    narrow("gait-form")
    first, recipe = send("Сделать движение")
    assert recipe["mode"] == "walk" and recipe["step"] is None and recipe["hips"] == stand and recipe["speed"] > 1.9
    link = page.get_by_role("link", name="Рецепт JSON", exact=True)
    expect(link).to_be_visible(timeout=bench.wait)
    assert first in link.get_attribute("href") and asset(link) == recipe
    made = asset(page.get_by_role("link", name="Проверки JSON", exact=True))
    assert made["made"]["speed_m_s"] == recipe["speed"] and made["license"] == "MIT" and made["findings"] == [], made["findings"]
    page.get_by_role("button", name="Пауза", exact=True).first.click()
    last = last_frame()
    bench.film("gait-walk", 0, last // 4)
    bench.film("gait-walk-side", 0, last // 4, turn=90)

    # бег с шагом подлиннее из рецепта этого же дубля
    page.get_by_role("button", name="Изменить рецепт", exact=True).click()
    page.get_by_role("button", name="Бег", exact=True).click()
    page.get_by_label("Длина шага сама, по скорости", exact=True).uncheck()
    step = page.get_by_role("slider", name="Длина шага", exact=True)
    step.fill("1.4")
    expect(page.get_by_text(re.compile(r"^Выйдет .* по 1,4 м"))).to_be_visible()
    bench.shot("gait-run-form")
    second, recipe = send("Сделать новый дубль")
    assert recipe["mode"] == "run" and recipe["step"] == 1.4 and recipe["hips"] == stand
    tries = page.get_by_role("group", name="Попытки", exact=True)
    expect(tries.get_by_role("button", name="2", exact=True)).to_have_attribute("aria-pressed", "true", timeout=bench.wait)
    assert second in link.get_attribute("href")
    page.get_by_role("button", name="Пауза", exact=True).first.click()
    last = last_frame()
    bench.film("gait-run", 0, last // 3)
    bench.film("gait-run-side", 0, last // 3, turn=90)
    jobs = {job["id"]: job for job in bench.jobs_of(OPERATION)}
    assert set(jobs) == {first, second} and all(set(job["outputs"]) == OUTPUTS for job in jobs.values())
    print(json.dumps({"таз": stand, "дублей": 2, "скорость": made["made"]["speed_m_s"]}, ensure_ascii=False))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shots", type=Path)
    ap.add_argument("--character", type=Path)
    args = ap.parse_args()
    args.real, args.motion = False, None
    run(args, "bb-motion-gait-", check)


if __name__ == "__main__":
    main()
