"""«Речь в текст» (V-02) in a real Studio: the owner opens the tool, picks a recording of the project, downloads TinyASR's
model with the button, recognizes, plays a word, mends a phrase, keeps the text and opens it again after a reload.

By default the program that hears speech is replaced by known words (the download is served from here, with its own
pinned files), so the check needs no model. With ``BB_SPEECH_AUDIO=<recording>`` and ``BB_SPEECH_STATE=<state folder
of a Studio whose runtimes speech-tiny / speech are set>`` everything is real: TinyASR hears that recording.
``BB_SPEECH_SHOTS=<folder>`` keeps pictures of the screen at the owner's window sizes.

    python -m pytest -q -p no:cacheprovider tools/e2e/speech_text_check.py
"""
from __future__ import annotations

import io
import json
import os
from functools import partial
from pathlib import Path
import sys
import time

from playwright.sync_api import expect
import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]
from sound_portrait_check import browser  # noqa: E402,F401
from studio_nav import open_project  # noqa: E402
from studio_stand import SIZES, cut_frames, owner_page, running  # noqa: E402
from synthetic_media import wav_bytes  # noqa: E402
from buildbible.extensions.workbench import speech  # noqa: E402
from buildbible.onboarding import services  # noqa: E402

REAL = os.environ.get("BB_SPEECH_AUDIO")
SHOTS = os.environ.get("BB_SPEECH_SHOTS")
HEARD = [("Привет,", 0.10, 0.45), ("это", 0.50, 0.70), ("проверка", 0.75, 1.30), ("речи.", 1.35, 1.80),
         ("Второе", 2.60, 3.00), ("предложение", 3.05, 3.70), ("здесь.", 3.75, 4.10)]
MODEL = b"model of a test" * 4096


def _fake_pins(real):
    """The engine's pinned download, made of one small file served from here."""
    def pins(engine):
        found = dict(real(engine))
        found.update(base="http://pinned.test/", commit="test-commit", files=[
            {"name": "asr.tzf", "path": "models/asr.tzf", "size": len(MODEL), "blob": _blob(MODEL), "gzip": False}])
        return found
    return pins


def _blob(data: bytes) -> str:
    import hashlib
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


class _Slow(io.BytesIO):
    """The file as a download gives it: by parts, a little at a time, so the page shows how it goes."""
    def read(self, size: "int | None" = -1) -> bytes:
        time.sleep(0.15)
        return super().read(len(MODEL) // 6 + 1 if size is None or size < 0 else min(size, len(MODEL) // 6 + 1))

    def __enter__(self):
        return self


def _heard(inputs, out, python, arguments):
    """What the program would leave for the recording: TinyASR's words with their times."""
    words = [{"word": w, "start": s, "end": e} for w, s, e in HEARD]
    words[3]["after"] = "\n"
    report = {"engine": "tinyasr", "model": "TinyASR", "language": arguments[arguments.index("--lang") + 1], "words": words,
              "text": "Привет, это проверка речи.\nВторое предложение здесь."}
    (out / "transcript.txt").write_text(report["text"] + "\n", encoding="utf-8")
    (out / "subtitles.srt").write_text("1\n00:00:00,100 --> 00:00:01,800\nПривет, это проверка речи.\n", encoding="utf-8")
    (out / "transcript.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return {"text": out / "transcript.txt", "subtitles": out / "subtitles.srt", "report": out / "transcript.json"}


def _shots(page, name):
    if not SHOTS:
        return
    folder = Path(SHOTS)
    folder.mkdir(parents=True, exist_ok=True)
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(350)
        page.screenshot(path=str(folder / f"{name}-{width}.png"))
    page.set_viewport_size({"width": 1440, "height": 900})


def test_a_missing_program_is_named_before_the_model_is_downloaded(tmp_path, browser, monkeypatch):
    if REAL:
        pytest.skip(reason="the owner's computer has the program")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "test-home"))
    monkeypatch.setenv("BUILDBIBLE_AGENT_HOME", str(tmp_path / "agent-home"))
    monkeypatch.setattr(speech.media.programs, "find", lambda entry: None)
    monkeypatch.setattr(speech, "_tiny_python", lambda settings: sys.executable)
    services.set_runtime(tmp_path, "speech-tiny", {"folder": str(tmp_path / "tinyasr")})
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "source", tmp_path / "comp",
                                                 {"audio/take.wav": wav_bytes(seconds=1)}) as (page, project):
        open_project(page, project)
        page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'speech-text')")
        page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'speech-text'), {project:p})", project)
        side = page.frame_locator(".tv-shop-frame:visible").locator(".st-side")
        expect(side.get_by_role("button", name="Распознать")).to_be_disabled(timeout=15000)
        expect(side).to_contain_text("не найдена программа ffmpeg")
        expect(side.get_by_role("button", name="Скачать модель")).to_be_visible()
        _shots(page, "0-no-program")


def test_speech_to_text_screen(tmp_path, browser, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "test-home"))
    monkeypatch.setenv("BUILDBIBLE_AGENT_HOME", str(tmp_path / "agent-home"))
    audio = Path(REAL).read_bytes() if REAL else wav_bytes(seconds=4.4)
    name = Path(REAL).name if REAL else "Запись разговора.wav"
    files = {f"audio/{name}": audio}
    if REAL:
        owner = services.runtimes(Path(os.environ["BB_SPEECH_STATE"]))
        for runtime in ("speech", "speech-tiny"):
            if runtime in owner:
                services.set_runtime(tmp_path, runtime, owner[runtime])
    else:
        services.set_runtime(tmp_path, "speech-tiny", {"folder": str(tmp_path / "tinyasr")})
        monkeypatch.setattr(speech, "_pins", _fake_pins(speech._pins))
        monkeypatch.setattr(speech, "_fetch", partial(speech._fetch, opener=lambda request, timeout: _Slow(MODEL)))
        monkeypatch.setattr(speech, "_tiny_python", lambda settings: sys.executable)
        monkeypatch.setattr(speech, "_recognize", _heard)
    comp = tmp_path / "comp"
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "source", comp, files) as (page, project):
        open_project(page, project)
        page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'speech-text')")
        held = []   # a large project is read for seconds: meanwhile the page does not say that something is broken
        page.route("**/workbench", lambda route: held.append(route))
        page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'speech-text'), {project:p})", project)
        shop = page.frame_locator(".tv-shop-frame:visible")
        expect(shop.get_by_text("Запись не выбрана")).to_be_visible(timeout=15000)
        expect(shop.locator(".st-run")).to_contain_text("Смотрю, чем распознавать")
        expect(shop.get_by_role("button", name="Распознать")).to_be_disabled()
        for route in held:
            route.continue_()
        page.unroute("**/workbench")
        expect(shop.get_by_role("group", name="Движок")).to_be_visible(timeout=15000)
        if not REAL:   # nothing is ready yet: the engine set up with a button is chosen, not the one installed by hand
            expect(shop.get_by_role("group", name="Движок").locator('[aria-pressed="true"]')).to_contain_text("TinyASR")
        shop.get_by_role("group", name="Движок").get_by_text("TinyASR", exact=False).click()
        expect(shop.get_by_role("group", name="Язык речи")).to_be_visible()
        if not REAL:   # the model is not here yet: the button, its size and licence beside it
            expect(shop.locator(".st-model")).to_contain_text("лицензия Apache-2.0")
            _shots(page, "1-empty")
            shop.get_by_role("button", name="Скачать модель").click()
            expect(shop.locator(".st-model")).to_contain_text("Скачиваю модель", timeout=5000)
            expect(shop.locator(".st-model")).to_be_hidden(timeout=15000)
            assert (tmp_path / "tinyasr" / "asr.tzf").read_bytes() == MODEL

        shop.get_by_role("button", name="Выбрать запись / с ПК").click()
        dialog = shop.get_by_role("dialog", name="Выбрать запись")
        dialog.get_by_text(name, exact=True).first.click(timeout=15000)
        expect(shop.locator(".st-record h2")).to_contain_text(name)
        expect(shop.get_by_role("button", name="Слушать")).to_be_visible()
        go = shop.get_by_role("button", name="Распознать")
        try:   # a computer that lacks something says what: that, not a silent wait, is the answer of a failed check
            expect(go).to_be_enabled(timeout=10000)
        except AssertionError as exc:
            raise AssertionError(f"«Распознать» is off; the side says: {shop.locator('.st-side').inner_text()}") from exc
        go.click()
        try:
            expect(shop.locator(".st-word").first).to_be_visible(timeout=600000 if REAL else 30000)
        except AssertionError as exc:   # what the page says instead of the words
            if SHOTS:
                page.screenshot(path=str(Path(SHOTS) / "failed.png"))
            raise AssertionError(f"no words; the side says: {shop.locator('.st-side').inner_text()}") from exc
        words = shop.locator(".st-word")
        if not REAL:
            expect(words).to_have_count(len(HEARD))
            expect(shop.locator(".st-line")).to_have_count(2)
            expect(shop.locator(".st-count")).to_contain_text("7 слов")
        _shots(page, "2-text")

        assert shop.locator('.st-word[tabindex="0"]').count() == 1, "one Tab stop for the whole text; the arrows go on"
        words.first.focus()
        words.first.press("ArrowRight")
        expect(words.nth(1)).to_be_focused()
        words.nth(1).press("ArrowDown")
        expect(shop.locator(".st-line").nth(1).locator(".st-word").first).to_be_focused()
        words.nth(2).click()   # the place of a word is played
        expect(shop.get_by_role("button", name="Стоп")).to_be_visible(timeout=5000)
        shop.get_by_role("button", name="Стоп").click()

        first = shop.locator(".st-line").first
        first.get_by_role("button", name="Исправить реплику").click()
        field = first.locator("textarea")
        expect(field).to_be_focused()
        old = field.input_value()
        field.fill(old.replace(old.split()[-1], "мира", 1) if REAL else "Привет, это проверка нашей речи.")
        field.press("Enter")
        expect(shop.locator(".st-side")).to_contain_text("Текст исправлен")
        if not REAL:
            expect(first.locator(".st-word")).to_have_count(5)
            assert first.locator(".st-word").nth(3).get_attribute("title") is not None
        _shots(page, "3-mended")

        shop.get_by_role("button", name="Сохранить в проекте").click()
        expect(shop.locator(".st-side")).to_contain_text("Сохранено в проекте", timeout=10000)
        expect(shop.get_by_role("link", name="Скачать: текст")).to_be_visible()
        expect(shop.get_by_role("link", name="Скачать: субтитры")).to_be_visible()
        stem = speech._stem(Path(name).stem)
        text = next(comp.glob(f"assets/{stem}-text/revs/*/{stem}.txt")).read_text(encoding="utf-8")
        if not REAL:
            assert text.startswith("Привет, это проверка нашей речи.\nВторое предложение здесь."), text
        kept = json.loads(next(comp.glob(f"assets/{stem}-words/revs/*/{stem}.json")).read_text(encoding="utf-8"))
        assert kept["edited"] is True and len(kept["words"]) >= 1
        frame = next(f for f in page.frames if "/speech-text/" in f.url)
        assert not cut_frames(frame), cut_frames(frame)

        page.reload()   # the text he kept opens again, as he left it, with its recording
        open_project(page, project)
        page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'speech-text'), {project:p})", project)
        shop = page.frame_locator(".tv-shop-frame:visible")
        expect(shop.locator(".st-word").first).to_be_visible(timeout=20000)
        expect(shop.locator(".st-before summary")).to_contain_text("Распознано раньше: 2")
        mended = "мира" if REAL else "нашей"
        expect(shop.locator(".st-lines")).to_contain_text(mended)
        expect(shop.locator(".st-record h2")).to_contain_text(Path(name).stem)
        expect(shop.locator(".st-side")).to_contain_text("Сохранено в проекте")
        line = shop.locator(".st-line").nth(1)   # mended again and kept: the same files, their next version
        line.get_by_role("button", name="Исправить реплику").click()
        line.locator("textarea").fill("Второе предложение тут.")
        line.locator("textarea").press("Enter")
        shop.get_by_role("button", name="Сохранить в проекте").click()
        expect(shop.locator(".st-side")).to_contain_text("Сохранено в проекте", timeout=10000)
        assert sorted(p.name for p in (comp / "assets").iterdir() if p.name.endswith("-words")) == [f"{stem}-words"]
        assert len(list(comp.glob(f"assets/{stem}-text/revs/*/{stem}.txt"))) == 2
        page.reload()
        open_project(page, project)
        page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'speech-text'), {project:p})", project)
        shop = page.frame_locator(".tv-shop-frame:visible")
        expect(shop.locator(".st-lines")).to_contain_text("Второе предложение тут.", timeout=20000)
        expect(shop.locator(".st-lines")).to_contain_text(mended)
        if REAL:
            report = json.loads(next(comp.glob("jobs/*/out/transcript.json")).read_text(encoding="utf-8"))
            print(f"\nTinyASR heard {len(report['words'])} words: {report['text'][:300]}")
