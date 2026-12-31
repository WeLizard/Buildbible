"""Shoot the bench's current assembly in an isolated Studio and check the returned film.

    python -B tools/e2e/motion_film_check.py [--shots DIR]

Requires Chromium with H.264 playback, the motion Python runtime with Playwright, and
FFmpeg with libx264 alongside ffprobe. The Studio uses its real heavy-job gate.

By hand: it needs a browser that plays H.264, and the Chromium of the checks does not.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import urljoin

import numpy as np
from playwright.sync_api import expect

from bench_stage import run
from buildbible.extensions.motion_studio import glb_utils, two_view
from buildbible.extensions.workbench import motion_film
from buildbible.onboarding import heavy, jobs
from test_motion_carry import REST, turn_x

FPS, DURATION = 24, 0.5
LOOK = {"format": "square", "quality": "draft", "fps": FPS, "duration_s": DURATION}
OUTPUTS = {"film": "Скачать MP4", "sheet": "Скачать лист кадров",
           "recipe": "Скачать рецепт съёмки", "report": "Скачать отчёт"}


def short_walk(path):
    """Eighteen frames of the usual test rig with a visible lift of the left foot."""
    frames = 18
    turn = {bone: np.repeat(np.eye(3)[None], frames, axis=0) for bone in REST}
    lift = 0.6 * np.sin(np.linspace(0, np.pi, frames))
    turn["LeftUpLeg"] = turn_x(-lift)
    turn["LeftLeg"] = turn_x(lift / 2)
    two_view.write_glb(path, REST, turn, np.repeat(REST["Hips"][None], frames, axis=0), FPS, "short-step")


def require_room():
    reason = heavy.shortage_now(heavy.Needs())
    if reason:
        raise SystemExit(reason)


def assert_shoot_settings(dialog):
    for label, key in (("Формат", "format"), ("Качество", "quality"),
                       ("Кадров в секунду", "fps"), ("Длина видео, с", "duration_s")):
        expect(dialog.get_by_label(label, exact=True)).to_have_value(str(LOOK[key]))


def recipe_round_trip(bench, dialog):
    dialog.get_by_text("Отрезок, темп и звук", exact=True).click()
    dialog.get_by_text("Рецепт съёмки", exact=True).click()
    dialog.get_by_label("Формат", exact=True).select_option(LOOK["format"])
    dialog.get_by_label("Кадров в секунду", exact=True).select_option(str(FPS))
    dialog.get_by_label("Длина видео, с", exact=True).fill(str(DURATION))
    assert_shoot_settings(dialog)
    # A blank, now hidden audio control must not block a silent take or its recipe.
    sound = dialog.get_by_label("Звуковая дорожка", exact=True)
    sound.select_option("disk")
    dialog.get_by_label("Начало звука, с", exact=True).fill("")
    dialog.get_by_label("Затухание звука, с", exact=True).fill("1")
    sound.select_option("none")

    with bench.page.expect_download() as downloaded:
        dialog.get_by_role("button", name="Скачать настройки", exact=True).click()
    saved = bench.temp / "settings.json"
    downloaded.value.save_as(saved)
    recipe = json.loads(saved.read_text(encoding="utf-8"))
    assert {key: recipe[key] for key in LOOK} == LOOK, recipe
    assert recipe["audio_start_s"] == recipe["audio_fade_s"] == 0

    dialog.get_by_label("Кадров в секунду", exact=True).select_option("30")
    dialog.get_by_label("Загрузить настройки из JSON", exact=True).set_input_files(saved)
    expect(dialog.get_by_text("Настройки загружены.", exact=False)).to_be_visible()
    assert_shoot_settings(dialog)
    return recipe


def check_outputs(bench, pane, job, recipe):
    expect(pane.get_by_role("status")).to_have_text(
        re.compile(r"^(Клип готов|Съёмка не удалась|Съёмка отменена|Съёмка прервана|Требуется проверка)"),
        timeout=120_000,
    )
    reply = bench.context.request.get(f"{bench.api}/jobs/{job['id']}")
    assert reply.ok, reply.text()
    done = reply.json()
    assert done["status"] == "preview", done
    assert set(done["outputs"]) == set(OUTPUTS), done["outputs"]

    for key, label in OUTPUTS.items():
        link = pane.get_by_role("link", name=label, exact=True)
        expect(link).to_be_visible()
        href = link.get_attribute("href")
        expected = done["outputs"][key]
        expect(link).to_have_attribute("download", Path(expected["file"]).name)
        body = bench.context.request.get(urljoin(bench.base, href))
        assert body.ok, (key, body.status)
        payload = body.body()
        assert len(payload) == expected["size"] and hashlib.sha256(payload).hexdigest() == expected["sha"], key
        if key == "recipe":
            assert body.json() == recipe, body.text()
        if key == "film":
            assert payload[4:8] == b"ftyp", "MP4 header is missing"

    video = pane.locator('video[aria-label="Готовый клип"]')
    expect(video).to_be_visible()
    video.evaluate("v => { v.preload = 'auto'; v.load(); }")
    handle = video.element_handle()
    media = bench.page.wait_for_function(
        """v => v.error ? {error: v.error.message} : v.readyState >= 2 &&
          {width: v.videoWidth, height: v.videoHeight, duration: v.duration}""",
        arg=handle, timeout=15_000,
    ).json_value()
    assert (media.get("width"), media.get("height")) == (360, 360), media
    assert abs(media["duration"] - DURATION) <= 1 / FPS, media
    video.evaluate("v => { v.currentTime = v.duration / 2; }")
    bench.page.wait_for_function("v => !v.seeking && v.currentTime > 0", arg=handle, timeout=10_000)

    pane.get_by_text("Лист кадров", exact=True).click()
    sheet = pane.get_by_role("img", name="Лист кадров клипа", exact=True)
    expect(sheet).to_be_visible()
    bench.page.wait_for_function("img => img.complete && img.naturalWidth > 0",
                                 arg=sheet.element_handle(), timeout=10_000)
    if bench.shots:
        sheet.scroll_into_view_if_needed()
        bench.shot("film-sheet")
        pane.evaluate("p => { p.scrollTop = 0; }")


def check(bench):
    page = bench.page
    page.set_default_timeout(10_000)
    bench.open_clip()
    navigation = page.get_by_role("navigation", name="Рабочее пространство")
    start = navigation.get_by_role("button", name="Снять клип", exact=True)
    start.click()
    dialog = page.get_by_role("dialog", name="Снять клип", exact=True)
    expect(dialog).to_be_visible()
    expect(dialog.get_by_label("Источник движения", exact=True)).to_have_value("scene")
    expect(dialog.get_by_label("Звуковая дорожка", exact=True)).to_have_value("none")
    recipe = recipe_round_trip(bench, dialog)
    bench.shot("film-settings")

    require_room()
    with page.expect_response(
        lambda res: res.url == f"{bench.api}/jobs" and res.request.method == "POST",
        timeout=30_000,
    ) as submitted:
        dialog.get_by_role("button", name="Снять клип", exact=True).click()
    reply = submitted.value
    assert reply.ok, reply.text()
    job = reply.json()
    assert job["operation"] == motion_film.FILM and job["params"] == recipe, job
    assert set(job["inputs"]) == {"motion"}, job["inputs"]
    motion = jobs._revision_file(bench.temp / "game-comp", **job["inputs"]["motion"])
    doc, _ = glb_utils.split_glb(motion.read_bytes())
    assert doc["meshes"] and doc["animations"], "The baked GLB must contain the character and the animation"

    check_outputs(bench, dialog.get_by_role("complementary", name="Результаты съёмки"), job, recipe)
    bench.shot("film-result")
    assert [item["id"] for item in bench.jobs_of(motion_film.FILM)] == [job["id"]]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--shots", help="folder for screenshots of the settings and result")
    args = parser.parse_args()
    args.character = args.motion = None
    args.real = False
    os.environ.setdefault("BB_MOTION_PYTHON", sys.executable)
    if problem := motion_film.problem(None):
        parser.exit(1, f"{problem}\n")
    require_room()
    if not os.environ.get("BUILDBIBLE_CHROMIUM"):
        from buildbible.extensions.motion_studio.film_worker import browser_path
        os.environ["BUILDBIBLE_CHROMIUM"] = browser_path()
    measure = heavy.measure

    def prepare(temp):
        # The bench helper supplies a fake reading for its usual small jobs. This job uses the real worker.
        heavy.measure = measure
        short_walk(temp / "game" / "characters" / "walk.glb")

    run(args, "bb-motion-film-", check, prepare=prepare)
    print("Съёмка клипа проверена: рецепт вернулся в форму, MP4 и лист кадров открылись в Студии.")


if __name__ == "__main__":
    main()
