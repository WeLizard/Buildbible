"""Play a pinned Dossier face and send its synchronized take through the real Studio menu."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from dossier_project import describe  # noqa: E402
from face_model import figure  # noqa: E402
from studio_nav import open_project  # noqa: E402
from studio_stand import owner_page, running  # noqa: E402
from synthetic_media import wav_bytes  # noqa: E402


HARNESS = """<!doctype html><meta charset="utf-8">
<link rel="stylesheet" href="/static/studio.css">
<link rel="stylesheet" href="/static/kit/kit.css">
<link rel="stylesheet" href="/api/workbench/ui/sound-fx/portrait.css">
<body class="k-page">
<main style="width:min(720px,100%);margin:8px auto"></main>
<script type="module">
import { mountPortrait } from '/api/workbench/ui/sound-fx/portrait.mjs';
import { projectOf, button } from '/static/kit/kit.mjs';
const project = projectOf(new URLSearchParams(location.search).get('project'));
const portrait = mountPortrait({project, onCharacter: value => { window.character = value; },
  onCoverage: value => { window.coverage = value; }});
document.querySelector('main').append(portrait.node,
  button('Перенести в анимацию', { on: () => { void portrait.transfer(window.transferInput); } }));
window.portrait = portrait;
window.ready = portrait.load();
window.addEventListener('pagehide', () => portrait.dispose(), {once:true});
</script>"""

AUDIO_HOOK = """() => {
  const Audio = globalThis.Audio;
  globalThis.testTakePlayers = [];
  globalThis.Audio = class extends Audio { constructor(src) { super(src); testTakePlayers.push(this); } };
}"""


@pytest.fixture
def browser():
    with sync_playwright() as pw:
        # a machine without the browser of Playwright (the home server) names its Chromium, as the other checks do
        own = os.environ.get("BUILDBIBLE_CHROMIUM")
        app = pw.chromium.launch(**({"executable_path": own} if own else {"channel": os.environ.get("BUILDBIBLE_BROWSER_CHANNEL") or None}), headless=True,
                                 args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader",
                                       "--disable-background-networking"])
        yield app
        app.close()


def test_portrait_to_animation(tmp_path, browser, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "test-home"))
    monkeypatch.setenv("BUILDBIBLE_AGENT_HOME", str(tmp_path / "agent-home"))
    audio = wav_bytes()
    model = figure()
    sha = hashlib.sha256(model).hexdigest()
    files = {"data/hero/actor.json": b'{"id":"hero:actor","card":"art/actor/card.json"}',
             "art/actor/card.json": json.dumps({"name": "Актёр"}, ensure_ascii=False).encode(),
             "art/actor/models/actor.glb": model, "voice.wav": audio}
    product = tmp_path / "source"
    companion = tmp_path / "companion"
    with running(tmp_path) as studio, owner_page(browser, studio, product, companion, files) as (page, project):
        base = studio[1]
        describe(companion)
        open_project(page, project)
        page.context.add_init_script(f"({AUDIO_HOOK})();")
        page.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).netloc ==
                   urlsplit(base).netloc or route.request.url.startswith(("blob:", "data:")) else route.abort())
        page.route("**/api/workbench/ui/sound-fx/index.html*", lambda route:
                   route.fulfill(status=200, content_type="text/html; charset=utf-8", body=HARNESS))
        def observe_bench(route):
            got = route.fetch()
            body, count = re.subn(r"return \{\s+get isOpen\(", "return window.bench = { editForTest: changed, get isOpen(", got.text())
            assert count == 1, "Тест не нашёл состояние стенда"
            route.fulfill(response=got, body=body)
        page.route("**/bench/bench.mjs*", observe_bench)
        page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'sound-fx')")
        page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'sound-fx'), {project:p})", project)
        stage = page.frame_locator(".tv-shop-frame")
        picker = stage.get_by_role("combobox", name="Риг персонажа из Досье")
        expect(picker.locator("option")).to_have_count(2)
        picker.select_option(index=1)
        expect(stage.get_by_text("Формы ARKit: 14 из 52")).to_be_visible(timeout=15_000)
        assert stage.locator("body").evaluate("() => character.sha") == sha
        assert stage.locator("body").evaluate("""async () => {
          const pin = character.key;
          await portrait.choose('');
          return await portrait.choose(pin);
        }""")
        page.set_viewport_size({"width": 400, "height": 850})
        assert stage.locator(".sn-portrait").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        page.set_viewport_size({"width": 1440, "height": 900})
        canvas = stage.locator("canvas.vw-canvas")
        stage.locator(".sn-portrait").screenshot(path=tmp_path / "portrait.png")
        neutral = canvas.evaluate("c => c.toDataURL()")
        stage.locator("body").evaluate("() => portrait.paint({jawOpen: .75})")
        stage.locator("body").evaluate("() => new Promise(ok => requestAnimationFrame(() => requestAnimationFrame(ok)))")
        assert canvas.evaluate("c => c.toDataURL()") != neutral
        uploaded = page.request.post(base + f"/api/connected/{project}/assets",
                                     headers={"Origin": base}, data={"asset": "voice", "source": "product", "path": "voice.wav"})
        assert uploaded.ok, uploaded.text()
        track = {"channels": ["jawOpen", "eyeLookOutLeft"], "fps": 60, "n": 60,
                 "data": [.75, .30] * 60, "sound": "data:audio/wav;base64," + base64.b64encode(audio).decode(), "source": "audio2face:fixture"}
        saved_scene = page.request.put(
            base + f"/api/connected/{project}/assets/voice-scene-probe/content?name=voice-scene-probe.json",
            headers={"Origin": base, "Content-Type": "application/json"}, data=b'{"title":"Fixture"}',
        )
        assert saved_scene.ok, saved_scene.text()
        scene = f"assets/voice-scene-probe/revs/{saved_scene.json()['sha']}/voice-scene-probe.json"
        stage.locator("body").evaluate("(body, data) => window.transferInput = data",
                                     {"track": track, "take": {"id": "second", "title": "Дубль 2", "ref": "voice@" + uploaded.json()["sha"], "scene": scene},
                                      "at": .30, "from": .15, "len": .60, "cursor": .54})
        stage.get_by_role("button", name="Перенести в анимацию").click()
        expect(stage.locator(".bn-face-card")).to_be_visible(timeout=25_000)
        state = stage.locator("body").evaluate("""async () => {
          const jawOf = s => {
            const form = s?.perf?.shapesOf('jawOpen')[0];
            return form?.mesh.morphTargetInfluences[form.index];
          };
          for (let i=0; i<20 && jawOf(window.bench?.state) !== .75; i++) await new Promise(ok => requestAnimationFrame(ok));
          const s = window.bench.state;
          return { sha: s.file.sha256, at:s.doc.face.at, from:s.doc.face.from, len:s.doc.face.len, t:s.t, fps:s.doc.fps,
            jaw:jawOf(s),
            audio:s.sources.face.sound.startsWith('data:audio/wav;base64,'),
            matched:s.sources.face.buildbible_voice.matched };
        }""")
        assert state == {"sha": sha, "at": .30, "from": .15, "len": .60, "t": .54, "fps": 60,
                         "jaw": .75, "audio": True, "matched": ["jawOpen"]}
        stage.get_by_role("button", name="Играть", exact=True).first.click()
        stage.locator("body").evaluate("""() => new Promise((ok, fail) => {
           const until = performance.now() + 2000;
           const check = () => {
             if (testTakePlayers.some(a => !a.paused && a.currentTime >= .37)) ok();
             else if (performance.now() > until) fail(Error('Синхронный звук не начался'));
             else requestAnimationFrame(check);
           };
           check();
        })""")

        path = stage.locator("body").evaluate("() => location.href")
        original = stage.locator("body").evaluate("() => window.bench.state.sources.face")
        first_clip = stage.locator("body").evaluate("""() => {
          const s = window.bench.state;
          s.doc.title = 'Первая ручная правка';
          window.bench.editForTest();
          return s.doc.base.clip;
        }""")

        stage.get_by_role("button", name="Вернуться в озвучку").click()
        expect(stage.get_by_role("combobox", name="Риг персонажа из Досье")).to_be_visible(timeout=15_000)
        back_url = stage.locator("body").evaluate("() => location.href")
        assert parse_qs(urlsplit(back_url).query)["open"] == ["companion:" + scene]

        def handoff_url(asset, document):
            response = page.request.put(
                base + f"/api/connected/{project}/assets/{asset}/content?name=voice-to-motion.json",
                headers={"Origin": base, "Content-Type": "application/json"},
                data=json.dumps(document).encode(),
            )
            assert response.ok, response.text()
            file = f"companion:assets/{asset}/revs/{response.json()['sha']}/voice-to-motion.json"
            return base + "/api/workbench/ui/motion-studio/index.html?" + urlencode({"project": project, "open": file})

        second = {**original, "source": "audio2face:new-revision", "data": [.24, .12] * 60}
        other_path = handoff_url("next-voice", second)
        page.goto(other_path)
        page.wait_for_function("() => window.bench?.state.sources.face?.source === 'audio2face:new-revision'")
        new = page.evaluate("""() => {
          const s = window.bench.state;
          const originalTitle = s.doc.title;
          s.doc.title = 'Вторая ручная правка';
          window.bench.editForTest();
          return {clip: s.doc.base.clip, title: originalTitle};
        }""")
        assert new["title"] == "Озвучка · Дубль 2"
        assert new["clip"] != first_clip

        page.goto(path)
        page.wait_for_function("() => window.bench?.state.doc.title === 'Первая ручная правка'")
        # A draft written by the previous tool version can be copied only to its own handoff.
        page.evaluate("""clip => {
          const key = Object.keys(localStorage).find(k => k.startsWith('bb-bench:') && k.endsWith('#' + clip));
          const legacy = JSON.parse(localStorage.getItem(key));
          legacy.base.clip = 'Озвучка · Дубль 2';
          legacy.title = 'Старая ручная правка';
          localStorage.setItem(key.slice(0, -clip.length) + legacy.base.clip, JSON.stringify(legacy));
          localStorage.removeItem(key);
        }""", first_clip)
        page.goto(path)
        page.wait_for_function("() => window.bench?.state.doc.title === 'Старая ручная правка'")
        page.goto(other_path)
        page.wait_for_function("() => window.bench?.state.doc.title === 'Вторая ручная правка'")

        altered = "data:audio/wav;base64," + base64.b64encode(wav_bytes(freq=440)).decode()
        page.goto(handoff_url("bad-voice", {**original, "sound": altered}))
        expect(page.get_by_text("Звук в дорожке отличается", exact=False)).to_be_visible(timeout=15_000)
        (product / "art/actor/models/actor.glb").write_bytes(model + b"\n")
        page.goto(path)
        expect(page.get_by_text("Версия GLB изменилась", exact=False)).to_be_visible(timeout=15_000)
