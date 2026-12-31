"""Exercise the actual sound tab with small model substitutes, retaining the HTTP queue, files and Motion Studio."""
from dataclasses import replace
import json
from pathlib import Path
import sys

from playwright.sync_api import expect

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]
from sound_portrait_check import browser, describe, figure, open_project, owner_page, running, wav_bytes  # noqa: E402,F401
from buildbible.extensions.workbench import sound_drama as drama, voice  # noqa: E402


def test_recording_booth(tmp_path, browser, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "test-home"))
    monkeypatch.setenv("BUILDBIBLE_AGENT_HOME", str(tmp_path / "agent-home"))
    files = {"data/hero/actor.json": b'{"id":"hero:actor","card":"art/actor/card.json"}',
             "art/actor/card.json": json.dumps({"name": "Актёр"}, ensure_ascii=False).encode(),
             "art/actor/models/actor.glb": figure()}
    operation = drama.operation
    takes = [wav_bytes(freq=200), wav_bytes(freq=320)]
    heard = []

    def make(inputs, params, out):
        assert params.consent and params.takes == 2 and params.text == "Слушай!"
        output = {}
        for i, data in enumerate(takes, 1):
            path = out / f"take{i}.wav"
            path.write_bytes(data)
            output[f"take{i}"] = path
        return output

    def track(inputs, params, out):
        heard.append(inputs["sound"].read_bytes())
        path = out / "track.json"
        path.write_text(json.dumps({"channels": ["jawOpen"], "n": 72, "fps": 60, "data": [.25] * 72}))
        return {"track": path}

    monkeypatch.setattr(drama, "operation", lambda: replace(operation(), gpu=False, needs=None, problem=None, remote=False, run=make))
    monkeypatch.setattr(drama, "status", lambda: {"ready": True, "voices": [], "allow_description": True})
    monkeypatch.setattr(voice, "_voice", track)
    monkeypatch.setattr(voice, "_problem", lambda: None)
    comp = tmp_path / "comp"
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "source", comp, files) as (page, project):
        describe(comp)
        open_project(page, project)
        page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'sound-fx')")
        page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'sound-fx'), {project:p})", project)
        shop = page.frame_locator(".tv-shop-frame:visible")
        voice_tab = page.locator('.tv-mode[data-mode="voice"]')
        voice_tab.click(timeout=9000)
        expect(voice_tab).to_have_attribute("aria-pressed", "true")
        rig = shop.get_by_label("Риг персонажа из Досье")
        expect(rig).to_be_enabled()
        rig.select_option(index=1)
        expect(shop.locator(".vo-coverage")).to_contain_text("14 из 52", timeout=14000)
        shop.get_by_label("Название сцены").fill("Диалог_01.2")
        shop.get_by_label("Текст реплики").fill("Слушай!")
        shop.get_by_label("Описание нового голоса").fill("Тестовый")
        shop.get_by_label("Дублей", exact=True).select_option("2")
        shop.locator(".vo-agree input").check()
        shop.get_by_text("Озвучить", exact=True).click(timeout=5000)
        status = shop.locator(".vo-msg")
        expect(status).to_contain_text("Липсинк рассчитан", timeout=17000)
        expect(shop.locator(".vo-choice")).to_have_count(2)
        expect(shop.locator(".vo-editor")).not_to_have_attribute("inert", "", timeout=10000)
        assert heard == takes[::-1]
        shop.get_by_label("jawOpen", exact=True).first.press("End")
        shop.get_by_label("Выбрать дубль 1").click()
        shop.get_by_label("Выбрать дубль 2").click()
        expect(shop.get_by_label("jawOpen", exact=True).first).to_have_value("1")
        area = shop.locator(".vo-ruler .vo-area")
        area.click(position={"x": 80, "y": 17})
        cursor = shop.locator(".vo-time").inner_text()
        assert cursor != "0.000 с"
        shop.get_by_text("Сохранить", exact=True).click()
        expect(status).to_contain_text("сохранена")
        saved = shop.get_by_label("Сохранённые сцены")
        expect(saved.locator("option")).to_have_count(2)
        saved.select_option(index=1)
        expect(shop.locator(".vo-coverage")).to_contain_text("14 из 52")
        expect(shop.locator(".vo-time")).to_have_text(cursor)
        shop.get_by_text("Перенести в анимацию", exact=True).click()
        expect(shop.get_by_role("button", name="Играть", exact=True).first).to_be_visible(timeout=16000)
        shop.get_by_role("button", name="Вернуться в озвучку").click(timeout=7000)
        expect(shop.locator(".vo-choice")).to_have_count(2, timeout=16000)
        expect(shop.locator(".vo-time")).to_have_text(cursor)
        expect(shop.locator(".vo-coverage")).to_contain_text("14 из 52")
        expect(shop.locator('.vo-choice[aria-pressed="true"]')).to_have_attribute("aria-label", "Выбрать дубль 2")
        shop.get_by_label("В начало", exact=True).click()
        expect(shop.get_by_label("jawOpen", exact=True).first).to_have_value("1")
        shop.locator(".vo-editor input[type=file]").set_input_files(
            {"name": "manual.wav", "mimeType": "audio/wav", "buffer": wav_bytes()})
        expect(shop.locator(".vo-choice")).to_have_count(3)
        transfer = shop.get_by_text("Перенести в анимацию", exact=True)
        expect(transfer).to_be_disabled()
        shop.get_by_label("jawOpen", exact=True).first.press("End")
        expect(transfer).to_be_enabled()
        shop.get_by_text("Снять ключи", exact=True).click()
        expect(transfer).to_be_disabled()
        shop.get_by_label("jawOpen", exact=True).first.press("End")
        shop.get_by_text("Сохранить", exact=True).click()
        expect(status).to_contain_text("сохранена")
        transfer.click()
        expect(shop.get_by_role("button", name="Вернуться в озвучку")).to_be_visible(timeout=16000)
        snapshots = [json.loads(p.read_bytes()) for p in comp.glob("assets/voice-scene-*/revs/*/voice-scene-*.json")]
        assert any(len(s["lines"][0]["takes"]) == 3 and "@" in s["lines"][0]["takes"][2]["ref"] for s in snapshots)
