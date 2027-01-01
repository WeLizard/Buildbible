"""Браузерная проверка захвата зверя: новое движение на четырёх лапах, свой ролик, захват, движение на собаке, запись попытки.

Без аргументов проверяет путь до ролика и слова о том, что захват не подключён. С ``--real --film РОЛИК`` берёт настройки
локальной Студии, снимает движение и кладёт его на персонажа (запускать через очередь тяжёлого: нужна видеокарта).
``--figure cat`` — на какой готовой фигуре смотреть, ``--shots`` сохраняет кадры.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
from pathlib import Path

import small_film
from bench_stage import STUDIO, run
from PIL import Image, ImageChops
from playwright.sync_api import expect

OPERATION = "video-to-motion"
NOTES = "Оценка и замечания"
FIGURES = {"dog": "Готовая фигура: Собака", "cat": "Готовая фигура: Кошка", "mouse": "Готовая фигура: Мышь"}


def hole(page):
    """Какая доля сцены под роликом меняется, если его убрать: вырезать из неё он ничего не должен."""
    film = page.locator(".bn-video")
    expect(film.locator("video")).to_have_js_property("readyState", 4)
    box, dock = film.bounding_box(), page.locator(".bn-dock").bounding_box()
    under = box["x"], box["y"] + box["height"] + 40, box["x"] + box["width"], dock["y"] - 20
    seen = []
    for shown in ("visible", "hidden"):
        film.evaluate("(n, shown) => { n.style.visibility = shown; }", shown)
        page.wait_for_timeout(1000)
        seen.append(Image.open(io.BytesIO(page.screenshot())).convert("L").crop(tuple(map(round, under))))  # весь экран: без ролика в кадре дыры не видно
    film.evaluate("n => { n.style.visibility = ''; }")
    changed = ImageChops.difference(*seen).histogram()
    return sum(changed[12:]) / sum(changed)


def check(bench):
    page, args = bench.page, bench.args
    page.set_default_timeout(30_000)

    page.goto(f"{bench.base}/api/workbench/ui/motion-studio/index.html?project={bench.pid}")
    page.get_by_role("button", name="Инструменты", exact=True).click()
    page.get_by_role("dialog", name="Инструменты").get_by_role("button", name=re.compile("На четырёх лапах")).click()
    tool = page.locator(".bn-tool", has=page.get_by_text("PhysFauna", exact=True))
    expect(tool).to_contain_text("некоммерческого")  # лицензия весов сказана до запуска
    expect(tool.get_by_role("button", name="Открыть" if args.real else "Подключить", exact=True)).to_be_visible()
    bench.shot("beast-tools")
    page.get_by_role("button", name="Закрыть", exact=True).click()

    place = page.locator(".bn-start")
    place.get_by_role("radio", name=re.compile(r"^На четырёх лапах")).click()
    place.get_by_label("Как его зовут", exact=True).fill("Проба")
    place.get_by_role("combobox", name=re.compile(r"^Персонаж")).select_option(label=FIGURES[args.figure])
    film = place.get_by_role("button", name=re.compile(r"^С ролика"))
    bench.shot("beast-start")
    if not args.real:
        expect(film).to_be_enabled()  # ролик можно положить и без захвата
        own = bench.temp / "own.webm"
        own.write_bytes(small_film.film(bench.browser, "(g, at, w, h) => { g.fillStyle = '#ddd'; g.fillRect(0, 0, w, h); g.fillStyle = '#642'; g.fillRect(at * 8, h / 2, 60, 30); }", list(range(24))))
        film.click()
        page.get_by_label("Или свой готовый ролик", exact=True).set_input_files(str(own))
        page.get_by_role("button", name="Положить ролик", exact=True).click()
        # ролик открыт в широком окне, потом окно сузили: карточка с оценкой по-прежнему открывается кнопкой
        accept = page.locator(".bn-right").get_by_role("button", name="Принять", exact=True)
        expect(accept).to_be_visible(timeout=60_000)
        bench.shot("beast-own")
        bench.fits(accept, "beast-own", NOTES)
        accept.click()  # строка этапов внизу узнаёт об этом сразу
        expect(page.locator(".bn-stage[aria-current=step]")).to_contain_text("принято")
        # движение зверя можно положить и своим файлом: он стоит в сцене целиком, рядом с роликом, а не под ним
        page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name=re.compile("^Захват")).click()
        bench.side("Сделать")
        page.get_by_role("radiogroup", name="Откуда взять движение").get_by_role("radio", name="Готовый клип").click()
        page.get_by_label("Файл движения", exact=True).set_input_files(str(STUDIO / "ui" / "figures" / f"{args.figure}.glb"))
        page.get_by_role("button", name="Взять клип", exact=True).click()
        expect(page.get_by_role("button", name="Перенести на персонажа", exact=True)).to_be_visible(timeout=60_000)
        bench.shot("beast-clip")
        page.locator(".bn-transport").get_by_role("button", name="Пауза", exact=True).click()
        assert hole(page) < .01, "ролик закрывает сцену там, где его нет"
        assert not bench.jobs_of(OPERATION)
        print("Захват зверя: без программы экран говорит, что её нужно подключить.")
        return

    film.click()
    page.get_by_label("Или свой готовый ролик", exact=True).set_input_files(str(args.film))
    page.get_by_role("button", name="Положить ролик", exact=True).click()
    take = page.locator(".bn-ways").get_by_role("button", name="Снять движение с ролика", exact=True)
    accept = page.locator(".bn-right").get_by_role("button", name="Принять", exact=True)
    expect(page.locator(".bn-ways")).to_contain_text("Сначала нажмите «Принять» на этапе «Видео»", timeout=60_000)
    expect(take).to_be_disabled()  # доска всё равно отказала бы
    accept.click()
    expect(take).to_be_enabled(timeout=60_000)
    expect(page.locator(".bn-ways")).to_contain_text("CC BY-NC-SA")
    bench.shot("beast-film")
    bench.fits(take, "beast-film", NOTES)
    with page.expect_response(lambda r: r.request.method == "POST" and r.url == bench.api + "/jobs") as started:
        take.click()
    assert started.value.ok, started.value.text()
    posted = started.value.request.post_data_json
    assert posted["operation"] == OPERATION and posted["params"]["engine"] == "physfauna", posted["params"]
    page.wait_for_timeout(1500)
    bench.shot("beast-working")

    # пока человек смотрит ролик, его никуда не уводят: снятое открывает кнопка, и оно сразу на персонаже
    page.get_by_role("button", name="Посмотреть захват", exact=True).click(timeout=bench.wait)
    carry = page.get_by_role("button", name="Перенести на персонажа", exact=True)
    expect(carry).to_be_visible(timeout=bench.wait)
    playing = page.locator(".bn-transport").get_by_role("button", name="Пауза", exact=True)
    if playing.is_visible():
        playing.click()
    last = int(page.locator(".bn-clock").inner_text().strip("/ "))
    bench.shot("beast-capture")
    bench.film("beast-front", 0, last)
    bench.film("beast-side", 0, last, turn=90)
    bench.fits(carry, "beast-capture", NOTES)
    accept.click()  # принятое переходит на персонажа само
    expect(page.locator(".bn-tabs [aria-current=page]")).to_contain_text("На персонаже", timeout=60_000)
    expect(page.locator(".bn-clock")).to_be_visible(timeout=bench.wait)
    bench.shot("beast-carried")
    jobs = bench.jobs_of(OPERATION)
    assert len(jobs) == 1 and jobs[0]["status"] == "preview", jobs  # готово и ждёт слова человека
    print(json.dumps({"кадров": last + 1, "файлы": sorted(jobs[0]["outputs"])}, ensure_ascii=False))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shots", type=Path)
    ap.add_argument("--real", action="store_true")
    ap.add_argument("--film", type=Path)
    ap.add_argument("--figure", choices=sorted(FIGURES), default="dog")
    args = ap.parse_args()
    if args.real and not (args.film and args.film.is_file()):
        ap.error("для --real нужен --film: ролик, где зверь виден целиком")
    args.character = args.motion = None
    run(args, "bb-motion-beast-", check)


if __name__ == "__main__":
    main()
