"""«Видео и GIF» (V-168, V-170) in real Chromium over a real Studio with a throwaway project: a film becomes a smaller MP4 that goes beside it,
comes apart into pictures and goes together into an animation. The films are real, made by the FFmpeg of this computer.

    python -m pytest tools/e2e/video_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from dossier_project import describe  # noqa: E402
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the page is also photographed at every size
COLOURS = [(220, 40, 40), (40, 200, 60), (50, 70, 230), (240, 220, 40)]
LONG = 60000  # a work of the video program on a busy computer


def _gif():
    out, images = io.BytesIO(), [Image.new("RGB", (160, 120), c) for c in COLOURS]
    images[0].save(out, "GIF", save_all=True, append_images=images[1:], duration=[100, 200, 50, 400], loop=0)
    return out.getvalue()


def _moving_png():
    out, images = io.BytesIO(), [Image.new("RGBA", (160, 120), (*c, 255)) for c in COLOURS]
    images[0].save(out, "PNG", save_all=True, append_images=images[1:], duration=[100, 200, 50, 400], loop=0)
    return out.getvalue()


def _film(folder: Path, name: str, *how: str, seconds: float = 4) -> bytes:
    """A real film: numbers and stripes that run, with a sound."""
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "нужен FFmpeg: им делаются ролики проверки и сами работы инструмента"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=24", "-f", "lavfi", "-i", "sine=frequency=440", "-t", str(seconds), *how, str(folder / name)], check=True, timeout=60)
    return (folder / name).read_bytes()


class Stand:
    def __init__(self, base, page, product, companion, project):
        self.base, self.page, self.product, self.companion, self.project = base, page, product, companion, project
        self.frame = page.frame_locator(".tv-shop-frame")
        self.source, self.said = self.frame.locator(".vg-source"), self.frame.locator(".vg-said")
        self.was, self.now = self.frame.locator(".vg-side.is-was"), self.frame.locator(".vg-side.is-now")
        self.cards, self.pictures, self.order = self.frame.locator(".vg-card"), self.frame.locator(".vg-frame"), self.frame.locator(".vg-order")

    def open(self, path="", known=True):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'video-gif')")
        self.page.evaluate("([p, o]) => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'video-gif'), { project: p, ...o })", [self.project, {"open": f"product:{path}"} if path else {}])
        expect(self.source).to_be_visible(timeout=20000)
        if path and known:
            expect(self.source.locator(".vg-facts span").first).to_be_visible(timeout=20000)

    def refused(self, card):
        """The work of a card is still under way, as far as the page knows; the answer lets it be over."""
        job, held = card.get_attribute("data-job"), [True]

        def answer(route):
            got = route.fetch()
            told = got.json()
            for one in told["jobs"] if "jobs" in told else [told]:
                if held and one.get("id") == job:
                    one.update(status="running", outputs={})
            route.fulfill(response=got, json=told)
        self.page.route(re.compile(rf"/jobs(\?limit=200|/{job})$"), answer)
        return held.clear

    def button(self, words):
        return self.frame.get_by_role("button", name=words, exact=True)

    def mode(self, words):
        button = self.page.locator(".tv-mode").get_by_text(words, exact=True).locator("xpath=ancestor-or-self::button")
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")

    def pick(self, group, words):
        self.frame.get_by_role("group", name=group).get_by_role("button", name=words, exact=True).click()

    def js(self, code, arg=None):
        return self.page.evaluate(f"(arg) => {{ const doc = document.querySelector('.tv-shop-frame').contentDocument; {code} }}", arg)

    def plays_mp4(self):
        return bool(self.js("return doc.createElement('video').canPlayType('video/mp4; codecs=\"avc1.42E01E\"');"))

    def times(self):
        return self.js("return [...doc.querySelectorAll('.vg-box video')].map(v => v.currentTime);")

    def until(self, code, words, seconds=8.0, arg=None):
        end = time.monotonic() + seconds
        while not self.js(code, arg):
            assert time.monotonic() < end, words
            self.page.wait_for_timeout(100)

    def job(self, card):
        folder = self.companion / "jobs" / card.get_attribute("data-job")
        return json.loads((folder / "manifest.json").read_text(encoding="utf-8")), folder / "out"

    def shot(self, name):
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(Path(SHOTS) / f"video-{name}.png"))


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        chromium = pw.chromium.launch(channel=os.environ.get("BUILDBIBLE_BROWSER") or None, args=["--autoplay-policy=no-user-gesture-required"])
        yield chromium
        chromium.close()


@pytest.fixture(scope="module")
def films(tmp_path_factory):
    folder = tmp_path_factory.mktemp("films")
    return {"video/dance.webm": _film(folder, "dance.webm", "-c:v", "libvpx", "-b:v", "3M", "-deadline", "realtime", "-g", "12", "-c:a", "libvorbis"),
            "video/live.webm": _film(folder, "live.webm", "-c:v", "libvpx", "-b:v", "1M", "-deadline", "realtime", "-g", "12", "-an", "-live", "1", seconds=2),
            "video/old.avi": _film(folder, "old.avi", "-c:v", "mpeg4", "-q:v", "4", "-an", seconds=1), "video/broken.mp4": b"not a film", "art/wave.gif": _gif()}


@pytest.fixture
def stand(browser, tmp_path, films):
    product, companion = tmp_path / "game", tmp_path / "bb"
    with running(tmp_path) as studio, owner_page(browser, studio, product, companion, films) as (page, project):
        describe(companion)
        open_project(page, project)
        page.set_default_timeout(10000)
        made = Stand(studio[1], page, product, companion, project)
        yield made
        made.shot("last")


def test_a_film_is_made_smaller_and_goes_beside_it(stand):
    page, frame = stand.page, stand.frame
    stand.open()
    expect(stand.was).to_contain_text("Выберите ролик, GIF или архив с кадрами")
    expect(stand.order.get_by_role("button")).to_be_disabled()
    # chosen among the files of the project
    stand.button("Выбрать файл").click()
    dialog = frame.get_by_role("dialog", name="Ролик, GIF или архив с кадрами")
    dialog.get_by_role("searchbox").fill("dance")
    dialog.get_by_role("button", name=re.compile("dance.webm")).click()
    for words in ("0:04,0", "640×360", "24 кадр/с", "VP8", "со звуком"):
        expect(stand.source).to_contain_text(words)
    expect(stand.was.locator("video")).to_be_visible()
    stand.until("const c = doc.querySelector('.vg-strip-pics'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let full = 0; for (let x = 0; x < 20; x += 1) if (d[(Math.floor(c.height / 2) * c.width + Math.floor((x + .5) * c.width / 20)) * 4 + 3]) full += 1; return full === 20;",
                "the strip shows the film from end to end", 15)
    # ordered: smaller and lighter
    stand.pick("Высота кадра", "240")
    stand.button("Сжать MP4").click()
    card = stand.cards.first
    expect(card).to_be_visible(timeout=LONG)
    expect(card).to_contain_text("dance-compressed.mp4")
    expect(card).to_have_attribute("data-shown", "")
    job, out = stand.job(card)
    assert job["params"]["height"] == 240 and job["params"]["crf"] == 23 and (out / "dance-compressed.mp4").stat().st_size > 1000
    if not stand.plays_mp4():
        expect(stand.now).to_contain_text("Браузер не показывает этот файл. Он готов: скачайте его ниже.")
    else:
        expect(stand.now.locator("figcaption")).to_contain_text(re.compile(r"(КБ|МБ), (меньше|больше|столько)"))
        # the two go together, step by step and by themselves
        stand.button("+1к").click(click_count=1)
        stand.button("+1к").click()
        stand.until("const [a, b] = [...doc.querySelectorAll('.vg-box video')]; return !a.seeking && !b.seeking && a.currentTime > .07 && Math.abs(a.currentTime - b.currentTime) < .02;", "a step moves both to one frame")
        stand.button("Смотреть").click()
        stand.until("const [a, b] = [...doc.querySelectorAll('.vg-box video')]; return a.currentTime > .8 && Math.abs(a.currentTime - b.currentTime) < .2;", "they play together")
        stand.button("Пауза").click()
        stand.until("return [...doc.querySelectorAll('.vg-box video')].every(v => v.paused);", "both rest")
    # what is made may be taken: downloaded, kept in the project, given to a thing
    link = card.get_by_role("link", name="Скачать")
    assert link.get_attribute("download") == "dance-compressed.mp4" and page.request.get(stand.base + link.get_attribute("href")).ok
    card.get_by_role("button", name="Оставить в проекте").click()
    expect(card).to_contain_text("В проекте: ")
    card.get_by_role("button", name=re.compile("карточку вещи")).click()
    expect(page.locator("dialog.pk-dialog textarea")).to_have_value("MP4 из dance.webm")


def test_a_stretch_is_cut_out_by_hand_and_by_keys(stand):
    page, frame = stand.page, stand.frame
    stand.open("video/dance.webm")
    first, last = frame.get_by_role("slider", name="Начало отрезка"), frame.get_by_role("slider", name="Конец отрезка")
    box = frame.locator(".vg-lane").bounding_box()
    hand = first.bounding_box()
    page.mouse.move(hand["x"] + hand["width"] / 2, hand["y"] + hand["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 4, box["y"] + 10, steps=6)
    page.mouse.up()
    assert float(first.get_attribute("aria-valuenow")) == pytest.approx(1, abs=.06)
    stand.until("return Math.abs(doc.querySelector('.vg-side.is-was video').currentTime - 1) < .07;", "the film shows where the stretch begins")
    last.focus()
    for _ in range(4):
        page.keyboard.press("Shift+ArrowLeft")
    page.keyboard.press("ArrowLeft")
    assert float(last.get_attribute("aria-valuenow")) == pytest.approx(4 - 41 / 24, abs=.02)
    expect(frame.locator(".vg-strip-said")).to_contain_text("Отрезок 0:01,3")
    stand.button("Сжать MP4").click()
    card = stand.cards.first
    expect(card).to_be_visible(timeout=LONG)
    params = stand.job(card)[0]["params"]
    assert params["from_s"] == pytest.approx(1, abs=.06) and params["to_s"] == pytest.approx(2.292, abs=.02)
    if stand.plays_mp4():   # its first picture stands beside the picture of the source it was made of
        stand.until("const [a, b] = [...doc.querySelectorAll('.vg-box video')]; return b && !a.seeking && !b.seeking && b.readyState >= 2 && Math.abs(a.currentTime - b.currentTime - arg) < .05;", "the piece goes from the beginning of the stretch", arg=params["from_s"])
    # the whole film again; an older piece is still opened with its place
    stand.button("Весь ролик").click()
    expect(frame.locator(".vg-strip-said")).to_contain_text("Весь ролик")
    expect(stand.button("Весь ролик")).to_be_hidden()
    # the page remembers the file and the mode
    stand.open()
    expect(stand.source).to_contain_text("dance.webm")
    expect(card).to_have_attribute("data-shown", "", timeout=15000)


def test_a_film_comes_apart_and_goes_together_again(stand, tmp_path):
    page, frame = stand.page, stand.frame
    stand.open("video/dance.webm")
    stand.mode("Кадры")
    expect(frame.get_by_text("Получится кадров: 96, 0:04,0")).to_be_visible()
    stand.pick("Кадров в секунду", "2")
    expect(frame.get_by_text("Получится кадров: 8, 0:04,0")).to_be_visible()
    stand.button("Разобрать на кадры").click()
    expect(stand.pictures).to_have_count(8, timeout=LONG)
    expect(frame.locator(".vg-frames-of h2")).to_contain_text("8 кадров, 0:04,0")
    # a press on a picture shows its moment
    stand.pictures.nth(3).get_by_role("button").click()
    stand.until("return Math.abs(doc.querySelector('.vg-side.is-was video').currentTime - 1.5) < .06;", "the film goes to the picture")
    expect(stand.pictures.nth(3)).to_have_attribute("data-now", "")
    # chosen: without 2–4 by Shift, then every second one, the last stands longer
    ticks = frame.get_by_role("checkbox", name=re.compile(r"^Кадр \d"))
    ticks.nth(1).click()
    ticks.nth(3).click(modifiers=["Shift"])
    expect(frame.locator(".vg-frames-of h2")).to_contain_text("отмечено 5 из 8")
    stand.button("Каждый второй").click()
    expect(frame.locator(".vg-frames-of h2")).to_contain_text("отмечено 3 из 8")
    every = frame.get_by_role("spinbutton", name=re.compile("каждый отмеченный"))
    every.fill("84")
    every.press("Enter")
    delay = frame.get_by_role("spinbutton", name="Кадр 8: сколько стоит, миллисекунд")
    expect(delay).to_have_value("80")
    delay.fill("400")
    delay.press("Enter")
    # the archive has them and opens here again
    with page.expect_download() as waiting:
        stand.button("Скачать PNG (ZIP)").click()
    archive = tmp_path / waiting.value.suggested_filename
    waiting.value.save_as(archive)
    assert archive.name == "dance-frames-3.zip"
    with zipfile.ZipFile(archive) as bundle:
        told = json.loads(bundle.read("manifest.json"))
        assert [f["duration_ms"] for f in told["frames"]] == [80, 80, 400] and bundle.testzip() is None
    # the animation of the chosen ones: seen as a draft, then made
    frame.locator(".vg-frames-of").get_by_role("button", name="Собрать GIF").click()
    expect(stand.cards.first).to_contain_text(".gif", timeout=LONG)
    gif = next(stand.job(stand.cards.first)[1].glob("*.gif"))
    with Image.open(gif) as image:
        assert image.n_frames == 3
        delays = []
        for i in range(3):
            image.seek(i)
            delays.append(image.info["duration"])
        assert delays == [80, 80, 400]
    expect(stand.now.locator("canvas")).to_be_visible()
    # the archive goes back in: the same pictures and delays
    frame.locator('.vg-source [data-id="choose"]').click()
    frame.locator('.k-dialog input[type="file"]').set_input_files(str(archive))
    expect(stand.source).to_contain_text("dance-frames-3.zip", timeout=20000)
    expect(stand.source).to_contain_text("кадров 3")
    stand.mode("Кадры")
    stand.button("Разобрать на кадры").click()
    expect(stand.pictures).to_have_count(3, timeout=LONG)
    expect(frame.get_by_role("spinbutton", name="Кадр 3: сколько стоит, миллисекунд")).to_have_value("400")
    expect(stand.was.locator("canvas")).to_be_visible()


def test_the_switch_of_what_it_is_made_of_shows_what_there_is(stand):
    page, frame = stand.page, stand.frame
    stand.open("video/dance.webm")
    stand.mode("Собрать GIF")
    stand.pick("Высота кадра", "240")
    stand.pick("Кадров в секунду", "2")
    stand.button("Собрать GIF").click()
    expect(stand.cards).to_have_count(1, timeout=LONG)
    made = stand.now.locator("figcaption")
    expect(made).to_contain_text(re.compile("меньше|больше"))
    stand.mode("Кадры")
    stand.pick("Кадров в секунду", "2")
    stand.button("Разобрать на кадры").click()
    expect(stand.pictures).to_have_count(8, timeout=LONG)
    stand.mode("Собрать GIF")
    stand.pick("Из чего", "Из отмеченных кадров")
    expect(made).to_contain_text("черновик")
    stand.pick("Из чего", "Из отрезка")
    expect(made).to_contain_text(re.compile("меньше|больше"))
    # the button under the pictures asks for them, and the form says so
    tick, stands = frame.get_by_role("checkbox", name="Кадр 1", exact=True), frame.get_by_role("spinbutton", name="Кадр 2: сколько стоит, миллисекунд")
    tick.click()
    stands.fill("300")
    stands.press("Enter")
    frame.locator(".vg-frames-of").get_by_role("button", name="Собрать GIF").click()
    expect(frame.get_by_role("group", name="Из чего").get_by_role("button", name="Из отмеченных кадров")).to_have_attribute("aria-pressed", "true")
    expect(stand.cards).to_have_count(3, timeout=LONG)
    job = stand.job(stand.cards.first)[0]
    assert job["params"]["picks"][0] == [1, 300] and len(job["params"]["picks"]) == 7
    # what he has ticked and written outlives the page
    page.reload()
    stand.open()
    expect(stand.pictures).to_have_count(8, timeout=20000)
    expect(tick).not_to_be_checked()
    expect(stands).to_have_value("300")
    # a file that a work has made is a source too, before it is kept
    page.evaluate("([p, o]) => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'video-gif'), { project: p, open: o })", [stand.project, f"companion:jobs/{job['id']}/out/dance.gif"])
    expect(stand.source).to_contain_text("кадров 7", timeout=20000)


def test_a_work_under_way_shows_its_result_on_a_page_opened_anew(stand):
    stand.open("video/dance.webm")
    stand.mode("Собрать GIF")
    stand.pick("Кадров в секунду", "2")
    stand.button("Собрать GIF").click()
    expect(stand.cards).to_have_count(1, timeout=LONG)
    over = stand.refused(stand.cards.first)
    stand.page.reload()
    stand.open()
    expect(stand.source).to_contain_text("dance.webm", timeout=20000)
    expect(stand.order.get_by_role("button", name=re.compile("Остановить|Отменить"))).to_be_visible(timeout=20000)
    expect(stand.cards).to_have_count(0)
    over()
    expect(stand.cards).to_have_count(1, timeout=20000)
    expect(stand.now.locator("figcaption")).to_contain_text(re.compile("меньше|больше"))
    expect(stand.cards.first).to_have_attribute("data-shown", "")


def test_a_film_that_does_not_say_its_length_plays_and_is_cut(stand):
    stand.open("video/live.webm")
    expect(stand.source).to_contain_text("0:02,0")
    stand.button("Смотреть").click()
    stand.until("return doc.querySelector('.vg-side.is-was video').currentTime > .6;", "it plays")
    stand.button("Пауза").click()
    stand.frame.get_by_role("slider", name="Начало отрезка").focus()
    stand.page.keyboard.press("Shift+ArrowRight")
    stand.until("const v = doc.querySelector('.vg-side.is-was video'); return !v.seeking && Math.abs(v.currentTime - 10 / 24) < .06;", "the film goes with the hand")


def test_a_moving_png_is_taken_and_a_still_one_is_not(stand):
    stand.open()
    still = io.BytesIO()
    Image.new("RGB", (30, 20)).save(still, "PNG")
    choose, given = stand.frame.locator('.vg-source [data-id="choose"]'), stand.frame.locator('.k-dialog input[type="file"]')
    choose.click()
    given.set_input_files({"name": "still.png", "mimeType": "image/png", "buffer": still.getvalue()})
    expect(stand.said).to_contain_text("Это обычная картинка, в ней один кадр")
    if not stand.frame.get_by_role("dialog").is_visible():
        choose.click()
    given.set_input_files({"name": "wave.png", "mimeType": "image/png", "buffer": _moving_png()})
    expect(stand.source).to_contain_text("кадров 4", timeout=20000)
    stand.button("Сжать MP4").click()
    expect(stand.cards.first).to_contain_text("wave-compressed.mp4", timeout=LONG)


def test_a_gif_is_led_by_frames_and_becomes_a_film(stand):
    frame = stand.frame
    stand.open("art/wave.gif")
    expect(stand.source).to_contain_text("кадров 4")
    colour = "const c = doc.querySelector('.vg-side.is-was canvas'); return c.width && [...c.getContext('2d').getImageData(5, 5, 1, 1).data].slice(0, 3).every((v, i) => Math.abs(v - arg[i]) < 12);"
    stand.until(colour, "the first picture", arg=COLOURS[0])
    stand.button("+1к").click()
    stand.until(colour, "the second one", arg=COLOURS[1])
    expect(frame.locator(".vg-time")).to_have_text("0:00,1 / 0:00,8")
    stand.button("+1к").click()
    stand.until(colour, "and the third, which stands for a moment", arg=COLOURS[2])
    stand.button("−1к").click()
    stand.until(colour, "and back", arg=COLOURS[1])
    expect(stand.button("Звук")).to_be_hidden()
    stand.button("Сжать MP4").click()
    expect(stand.cards.first).to_contain_text("wave-compressed.mp4", timeout=LONG)


def test_what_cannot_be_done_is_said(stand):
    frame = stand.frame
    stand.open("video/broken.mp4", known=False)
    expect(stand.said).to_contain_text("Файл не открылся: ", timeout=20000)
    expect(stand.was).to_contain_text("Выберите ролик")
    # a film the browser cannot show is still cut and made smaller
    stand.open("video/old.avi")
    expect(stand.source).to_contain_text("MPEG-4")
    expect(stand.was).to_contain_text("Браузер не показывает такой файл")
    stand.pick("Чем задать размер", "Не больше, чем")
    limit = frame.get_by_role("spinbutton", name="Мегабайт, не больше")
    limit.fill("")
    expect(stand.order).to_contain_text("Напишите, сколько мегабайт можно")
    expect(stand.order.get_by_role("button")).to_be_disabled()
    limit.fill("1.6")
    limit.press("Tab")
    expect(limit).to_have_value("1")
    stand.button("Сжать MP4").click()
    expect(stand.cards.first).to_contain_text("old-compressed.mp4", timeout=LONG)
    assert stand.job(stand.cards.first)[0]["params"]["max_mib"] == 1
    # a file of another kind is not taken
    stand.js("""const data = new DataTransfer(); data.items.add(new File(['x'], 'cat.glb'));
        for (const name of ['dragenter', 'dragover', 'drop']) doc.body.dispatchEvent(new DragEvent(name, { bubbles: true, cancelable: true, dataTransfer: data }));""")
    expect(stand.said).to_contain_text("Сюда подходит ролик, GIF или ZIP с картинками")


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_the_page_at_every_size(stand, size):
    page = stand.page
    page.set_viewport_size({"width": size[0], "height": size[1]})
    stand.open("video/dance.webm")
    stand.until("return doc.querySelector('.vg-side.is-was video')?.readyState >= 2;", "the film is there", 15)
    assert not edge_flaws(page)
    stand.shot(f"squeeze-{size[0]}")
    stand.mode("Кадры")
    stand.pick("Кадров в секунду", "2")
    stand.button("Разобрать на кадры").click()
    expect(stand.pictures).to_have_count(8, timeout=LONG)
    stand.mode("Собрать GIF")
    stand.button("Собрать GIF").first.click()
    expect(stand.cards.first).to_contain_text(".gif", timeout=LONG)
    expect(stand.now.locator("canvas, img")).to_be_visible()
    page.wait_for_timeout(300)
    stand.shot(f"gif-{size[0]}")
    wide = stand.js("const d = doc.documentElement; return [d.scrollWidth, d.clientWidth, [...doc.querySelectorAll('button, input, .k-seg, h2')].filter(n => n.offsetParent && !n.closest('.vg-frames, .k-dialog') && n.getBoundingClientRect().right > d.clientWidth + 1).map(n => n.outerHTML.slice(0, 90))];")
    assert wide[0] <= wide[1] and not wide[2], wide
    x, y = size[0] * .55, size[1] * .6
    page.mouse.move(x, y)
    page.mouse.wheel(0, 6000)
    page.wait_for_timeout(300)
    stand.shot(f"gif-{size[0]}-down")
    expect(stand.cards.first).to_be_in_viewport()
