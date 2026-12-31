"""«Анимация персонажа», «Правка»: a stretch of a movement is made anew by words, from the choice of frames to the clip.

Without arguments: a ready figure, a drawn walk and an engine of this file that raises the right arm; nothing outside is asked.
With a character and a movement of one's own and ``--real`` the engines of this computer are used (their settings are
copied, the video card works):

    python -B tools/e2e/motion_piece_check.py [--shots DIR]
    python -B tools/e2e/motion_piece_check.py --real --character hero.fbx --motion walk.glb --frames 38 91 --words «…» --shots DIR

``--join`` goes the other way only: the stretch is joined without words, from the pose before it to the pose after it.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from bench_stage import run
from playwright.sync_api import expect

from buildbible.extensions.motion_studio import translator
from buildbible.extensions.workbench import motion_piece
from buildbible.onboarding import engines
from test_motion_piece import BRICKS, ENGINE, apart, raise_the_arm


def check(bench):
    args, page, wait, shot, film, fits, download, open_clip = bench.args, bench.page, bench.wait, bench.shot, bench.film, bench.fits, bench.download, bench.open_clip

    def choose(first, last):
        page.get_by_role("button", name="Сделать отрезок заново").click()
        for label, frame in (("С кадра", first), ("до кадра", last)):
            page.get_by_label(label, exact=True).first.fill(str(frame))
            page.keyboard.press("Tab")
        for label, frame in (("С кадра", first), ("до кадра", last)):
            expect(page.get_by_label(label, exact=True).first).to_have_value(str(frame))

    def nothing_is_drawn_anew_while_nothing_changes():
        """The page asks the Studio every few seconds what the project has; a panel it makes anew blinks under the eyes."""
        play = page.locator(".bn-transport").get_by_role("button", name="Играть", exact=True)
        play.click()
        page.evaluate("""() => { window.madeAnew = []; for (const c of ['.bn-what', '.bn-left', '.bn-right'])
            new MutationObserver(() => madeAnew.push(c)).observe(document.querySelector(c), { childList: true }); }""")
        with page.expect_response(lambda r: r.url.endswith("/workbench"), timeout=30_000):
            pass
        with page.expect_response(lambda r: r.url.endswith("/workbench"), timeout=30_000):
            pass
        page.wait_for_timeout(500)
        assert page.evaluate("madeAnew") == [], page.evaluate("madeAnew")
        # a file that appears meanwhile is still seen by itself
        put = bench.context.request.put(f"{bench.api}/assets/came-later/content?name=came-later.glb", headers={"Origin": bench.base}, data=args.motion.read_bytes())
        assert put.ok, put.text()
        expect(page.locator(".bn-file", has_text="came-later").first).to_be_visible(timeout=30_000)
        page.locator(".bn-transport").get_by_role("button", name="Пауза", exact=True).click()

    def moved_only_between(before, after):
        off = apart(before, after)
        still, moved = float(max(off[:first + 1].max(), off[last:].max())), float(off[first + 1:last].max())
        assert still < 1e-4 and moved > 1e-2, (still, moved)
        return still, moved

    def finish(still, moved):
        print(json.dumps({"other_frames_off": still, "piece_off": moved, "report": bench.report(jobs_of()[-1])}, ensure_ascii=False))

    def join(before):
        """The same stretch without words: the body goes by itself from the pose before it to the pose after it."""
        choose(first, last)
        way = page.get_by_role("group", name="Как сделать кусок")
        way.get_by_role("button", name="Соединить без слов").click()
        expect(page.get_by_label("Что здесь происходит")).to_have_count(0)
        shot("6-join")
        fits(way, "6-join")
        page.get_by_role("button", name="Соединить", exact=True).click()
        expect(page.get_by_role("heading", name="Делаю кусок")).to_be_visible(timeout=30_000)
        shot("7-joining")
        expect(page.get_by_role("heading", name="Новый кусок")).to_be_visible(timeout=wait)
        page.wait_for_timeout(1500)
        shot("8-joined")
        film("8-moves", max(0, first - 8), last + 8)
        expect(page.get_by_role("button", name="Соединить заново")).to_be_visible()
        return moved_only_between(before, download("joined.glb"))

    jobs_of = lambda: bench.jobs_of("motion-piece")
    first, last = args.frames
    open_clip()
    shot("1-open")
    nothing_is_drawn_anew_while_nothing_changes()
    before = download("before.glb")
    if args.join:
        return finish(*join(before))

    # a stretch that is too short says so and cannot be sent
    choose(first, first + 3)
    send = page.get_by_role("button", name="Догенерировать кусок")
    expect(send).to_be_disabled()
    expect(page.get_by_text("Отрезок короткий")).to_be_visible()
    page.get_by_label("до кадра", exact=True).first.fill(str(last))
    page.keyboard.press("Tab")
    expect(send).to_be_enabled()
    page.get_by_label("Что здесь происходит").fill(args.words)
    shot("2-asked")
    fits(page.get_by_label("Что здесь происходит"), "2-asked")
    send.click()
    expect(page.get_by_role("heading", name="Делаю кусок")).to_be_visible(timeout=30_000)
    shot("3-making")
    lies = page.get_by_role("heading", name="Новый кусок")
    expect(lies).to_be_visible(timeout=wait)
    page.wait_for_timeout(1500)
    shot("4-laid")
    film("4-moves", max(0, first - 8), last + 8)
    after = download("after.glb")
    found = moved_only_between(before, after)

    # what it was before, the piece again, a step back and forth
    page.get_by_role("button", name="Показать как было").click()
    expect(page.get_by_role("button", name="Показать кусок")).to_be_visible()
    page.get_by_role("button", name="Показать кусок").click()
    undo, redo = (page.locator(".bn-transport").get_by_role("button", name=name, exact=True) for name in ("Отменить", "Вернуть"))
    for _ in range(3):
        undo.click()
    expect(lies).to_have_count(0)
    assert len(jobs_of()) == 1
    for _ in range(3):
        redo.click()
    expect(redo).to_be_disabled()
    assert all(np.array_equal(v, after[k]) for k, v in download("again.glb").items())

    # another try takes the place of the first one, also when the page was closed meanwhile
    if not args.real:
        page.locator(".bn-right").get_by_role("button", name=args.words).click()  # the piece is chosen by its words
        page.get_by_role("button", name="Удалить кусок").click()
        choose(first, last)
        page.get_by_label("Что здесь происходит").fill(args.words)
        page.get_by_role("button", name="Догенерировать кусок").click()
        expect(page.get_by_role("heading", name="Делаю кусок")).to_be_visible(timeout=30_000)
        open_clip()
        put = page.get_by_role("button", name="Положить на место")
        expect(put).to_be_visible(timeout=wait)
        shot("5-waits")
        put.click()
        expect(lies).to_be_visible(timeout=30_000)
        assert len(jobs_of()) == 2
        page.get_by_role("button", name="Сделать другой вариант").click()
        expect(page.get_by_role("heading", name="Делаю кусок")).to_be_visible(timeout=30_000)
        expect(page.get_by_role("heading", name="Делаю кусок")).to_have_count(0, timeout=wait)
        expect(lies).to_be_visible()
        page.get_by_role("button", name="Удалить кусок").click()
        expect(lies).to_have_count(0)
        assert all(np.allclose(v, before[k], atol=1e-6) for k, v in download("bare.glb").items())  # one piece lay there, not two
        join(before)
    finish(*found)


def fixtures(temp):
    """The engines of this file in place of the real ones, and a translation that asks no model of this computer."""
    (temp / "pack" / "engines").mkdir(parents=True)
    for engine in (ENGINE, BRICKS):
        (temp / "pack" / "engines" / f"{engine['id']}.json").write_text(json.dumps(engine), encoding="utf-8")

    def slowly(*asked):
        time.sleep(1.5)  # long enough to be seen under way
        return raise_the_arm(*asked)

    motion_piece.MAKERS["fixture"] = slowly
    translator.translate_ru_en = lambda *asked, **how: "Someone raises the right arm and lowers it."
    engines.register_pack(temp / "pack")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--real", action="store_true")
    ask.add_argument("--character", type=Path)
    ask.add_argument("--motion", type=Path)
    ask.add_argument("--frames", type=int, nargs=2, default=(14, 36))
    ask.add_argument("--words", default="поднимает правую руку и опускает её")
    ask.add_argument("--join", action="store_true")
    ask.add_argument("--shots")
    args = ask.parse_args()
    run(args, "bb-motion-piece-", check, None if args.real else fixtures)


if __name__ == "__main__":
    main()
