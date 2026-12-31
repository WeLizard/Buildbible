"""«Анимация персонажа», «Лицо»: a person plays before the camera, the character says a text, feelings, muscles, folds.

The camera is a film (``--film``, MJPEG or Y4M: the face is calm for the first four seconds) shown to Chromium as a camera,
the voice of the microphone is ``--sound`` (WAV). The parts do not depend on each other and may go at the same time:

    python -B tools/e2e/motion_face_check.py --character hero.glb --film actor.mjpeg --sound line.wav --only camera [--shots DIR]

``camera`` a face before the camera and its take; ``hand`` feelings, muscles, shapes, sounds; ``skin`` folds and their maps
for the engine; ``narrow`` the card in narrow windows; ``voice`` a text becomes lips, then only the brows and the eyes are
played over them; ``video`` a face off a recorded film (``--video``, MP4). The last two, and the reader of the drawn face in
``camera``, need what is set up on this computer: ``--real`` copies those settings. The character needs shapes of the face.

By hand: it needs a film of a real face before the camera and a character with shapes of the face, which are not in the repository.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]
from buildbible.server.app import create_app  # noqa: E402

# what the face of the character does now, by the common names
FACE = """() => { const B = window.bench.state, at = {}; for (const n of ['jawOpen', 'mouthSmileLeft', 'mouthSmileRight', 'browInnerUp', 'eyeBlinkLeft', 'eyeBlinkRight'])
  at[n] = Math.max(0, ...B.perf.shapesOf(n).map(s => s.asked ?? s.mesh.morphTargetInfluences[s.index]));
  const h = B.perf.headAt(B.t, B.doc, B.sources); return { t: B.t, at, head: h && h.map(v => Math.round(v)), track: B.sources.face && { n: B.sources.face.n, fps: B.sources.face.fps, sound: Boolean(B.sources.face.sound), source: B.sources.face.source }, long: B.doc.long, live: Boolean(B.perf.live), layers: B.doc.layers.map(l => l.name), face: B.doc.face }; }"""

# the clip is looked through in small bites after every change; between them the figure has to stand on the frame that is shown
STEADY = """async () => { const B = window.bench.state, seen = new Set(), now = () => B.perf.shapesOf('browInnerUp').map(s => (s.asked ?? s.mesh.morphTargetInfluences[s.index]).toFixed(3)).join();
  for (const end = performance.now() + 1500; performance.now() < end;) { seen.add(now()); await new Promise(done => { setTimeout(done, 1); }); } return [...seen]; }"""

most = lambda rows, n: max(r["at"][n] for r in rows)  # noqa: E731
turn = lambda rows: (min(r["head"][0] for r in rows if r["head"]), max(r["head"][0] for r in rows if r["head"]))  # noqa: E731


def played(s, frames=30):
    """The face of the character over the whole track, moment by moment."""
    now, rows = s.face(), []
    for k in range(frames):
        s.page.evaluate("t => { window.bench.state.t = t; }", now["track"]["n"] / now["track"]["fps"] * k / (frames - 1))
        s.page.wait_for_timeout(60)
        rows.append(s.face())
    return rows


def tell(title, rows, **more):
    print(json.dumps({title: {n: round(most(rows, n), 2) for n in rows[0]["at"]}, "turn": turn(rows), **more}, ensure_ascii=False))


def take(s, seconds):
    s.page.get_by_role("button", name="Записать", exact=True).click()
    expect(s.page.get_by_text("Пишу.")).to_be_visible(timeout=10_000)
    s.shot("4-writes", 1000)
    s.page.wait_for_timeout(seconds * 1000)
    s.page.get_by_role("button", name="Закончить запись").click()
    expect(s.page.get_by_role("button", name="Включить камеру")).to_be_visible(timeout=60_000)
    expect(s.page.locator(".bn-face-card").get_by_text("Поворот головы:")).to_be_visible(timeout=60_000)


def camera_part(s):
    """The character repeats at once, a take is written with its sound, and what was seen live is what was written."""
    s.tab("Съёмка")
    s.shot("2-camera-off")
    s.page.get_by_role("button", name="Включить камеру").click()
    expect(s.page.get_by_text("Лицо персонажа повторяет за вами.")).to_be_visible(timeout=60_000)
    seen = []
    for k in range(40):
        s.page.wait_for_timeout(250)
        seen.append(s.face())
        if k in (6, 12, 18, 24):
            s.shot(f"3-live-{k}", 0)
    take(s, 9)
    after = s.face()
    s.shot("5-taken", 1000)
    rows = played(s)
    close_up(s, "5-close", rows)
    tell("live", seen)
    tell("take", rows, track=after["track"], long=after["long"], face=after["face"])
    assert not after["live"] and after["track"]["sound"] == bool(s.args.sound)
    for n in ("jawOpen", "mouthSmileLeft", "browInnerUp"):
        assert abs(most(seen, n) - most(rows, n)) < 0.35, f"{n}: live {most(seen, n):.2f}, written {most(rows, n):.2f}"


def hand_part(s):
    page = s.page
    s.tab("Эмоции")
    expect(page.locator(".bn-feel i[style*=background-image]").first).to_be_visible(timeout=60_000)
    s.shot("6-feel", 800)
    page.locator(".bn-feel", has_text="Радость").first.click()
    expect(page.get_by_text("На этом движении")).to_be_visible()
    s.shot("6-feel-laid", 600)
    page.get_by_label("Название эмоции").fill("Моё лицо")
    page.get_by_role("button", name="Запомнить").click()
    expect(page.locator(".bn-feel", has_text="Моё лицо")).to_be_visible(timeout=20_000)
    for name in ("Мышцы", "Формы"):
        s.tab(name)
        s.shot(f"7-{name}", 600)
    s.tab("Мышцы")
    page.get_by_label("Код лица").fill("1D+2D+26D")
    page.keyboard.press("Tab")
    steady = page.evaluate(STEADY)
    assert len(steady) == 1, f"the face of another frame is seen between the bites of the look: {steady}"
    surprise = s.face()
    assert surprise["at"]["browInnerUp"] > 0.5 and surprise["at"]["jawOpen"] > 0.3, surprise
    s.shot("7-code", 300)
    s.tab("Речь")
    page.locator("summary", has_text="Поправить звук руками").click()
    s.shot("8-sounds", 400)


def skin_part(s):
    s.tab("Мышцы")
    s.page.get_by_label("Код лица").fill("1E+2E+12E")
    s.page.keyboard.press("Tab")
    s.tab("Кожа")
    s.page.get_by_label("Сила морщин").fill("1")
    s.page.get_by_label("Сила морщин").dispatch_event("change")
    maps = s.page.get_by_role("button", name="Карты морщин для игры")
    expect(maps).to_be_visible(timeout=30_000)
    s.shot("9-skin", 800)
    with s.page.expect_download(timeout=60_000) as got:
        maps.click()
    kept = (Path(s.args.shots) if s.args.shots else s.temp) / "folds.zip"
    got.value.save_as(kept)
    with zipfile.ZipFile(kept) as z:
        assert z.testzip() is None
        print("folds:", [(i.filename, i.file_size) for i in z.infolist()])


def narrow_part(s):
    for width in (1000, 820, 600, 400):
        s.page.set_viewport_size({"width": width, "height": 860})
        s.page.wait_for_timeout(300)
        if not s.page.locator(".bn-face-card").is_visible():
            s.rail.get_by_role("button", name="Лицо").click()
        for name in ("Речь", "Съёмка", "Эмоции", "Мышцы"):
            s.tab(name)
            card = s.page.locator(".bn-left")
            assert card.evaluate("n => n.scrollWidth <= n.clientWidth + 1"), f"«{name}» is wider than its card at {width}"
            face, over = s.page.locator(".bn-face").bounding_box(), card.bounding_box()
            assert min(face["width"], face["height"]) >= 150, f"the face is too small to work on at {width}: {face}"
            assert face["x"] >= over["x"] + over["width"] or face["y"] + face["height"] <= over["y"], f"the card hides the face at {width}: {face}, {over}"
            s.shot(f"w{width}-{name}", 200)
    s.page.set_viewport_size({"width": 1440, "height": 900})


def counted(s, title, shot):
    expect(s.page.get_by_text(f"{title}: считаю")).to_be_visible(timeout=20_000)
    s.shot(f"{shot}-counting", 200)
    expect(s.page.get_by_text(f"{title}: считаю")).to_have_count(0, timeout=180_000)
    s.shot(f"{shot}-done", 800)
    assert s.face()["track"], "nothing came on the face"


def voice_part(s):
    page = s.page
    s.tab("Речь")
    page.locator(".bn-face-card").get_by_role("button", name="Текст", exact=True).click()
    page.get_by_label("Текст реплики").fill("Привет! Я тебя давно ждал. Пойдём скорее, пока светло.")
    page.get_by_role("button", name="Сделать губы").click()
    counted(s, "Губы по голосу", "10-voice")
    said = played(s)
    close_up(s, "11-close", said)
    tell("said", said, track=s.face()["track"])
    # the lips stay with the voice, a person plays the rest
    s.tab("Съёмка")
    page.get_by_role("button", name="Включить камеру").click()
    expect(page.get_by_text("Лицо персонажа повторяет за вами.")).to_be_visible(timeout=60_000)
    page.get_by_label("Только брови, глаза и голова").check()
    take(s, 5)
    both = played(s)
    tell("over", both, track=s.face()["track"])
    s.shot("12-over", 300)
    assert abs(most(both, "jawOpen") - most(said, "jawOpen")) < 0.1, "the lips of the voice were lost"
    assert turn(both)[1] - turn(both)[0] > 10, "the head of the person did not come"


def video_part(s):
    s.tab("Съёмка")
    s.page.locator(".bn-face-card").get_by_role("button", name="Видео", exact=True).click()
    s.shot("13-video", 1200)
    s.page.locator(".bn-face-card input[type=file]").set_input_files(str(s.args.video))
    counted(s, "Лицо с ролика", "14-video")
    rows = played(s)
    close_up(s, "15-close", rows)
    tell("video", rows, track=s.face()["track"], long=s.face()["long"])


REAL = ("voice", "video")


# the face alone, large, at the moments where a shape is strongest: the stage shows it too small to judge
CLOSE = """async times => { const at = p => new URL(p, document.baseURI).href, T = await import('/static/vendor/three/three.module.js'), { atFace, studio } = await import(at('bench/sheet.mjs'));
  const B = window.bench.state, p = B.perf, spot = p.faceSpot(), C = 420, sheet = document.createElement('canvas'), room = studio(T, p.root, C, C), cam = new T.PerspectiveCamera(24, 1, p.height * 0.01, p.height * 20);
  sheet.width = C * times.length; sheet.height = C; const g = sheet.getContext('2d'); g.font = '18px sans-serif';
  try { times.forEach(([name, t], i) => { p.pose(t, B.doc, B.sources); atFace(T, cam, room.key, p.bones[spot.bone].localToWorld(spot.at.clone()), spot.size, p.front.clone().setY(0).normalize(), p.height, 0.7);
    room.renderer.render(room.scene, cam); g.drawImage(room.renderer.domElement, i * C, 0); g.fillText(`${name} ${t.toFixed(2)}`, i * C + 8, 22); }); } finally { room.done(); }
  p.pose(B.t, B.doc, B.sources); return sheet.toDataURL('image/jpeg', 0.92).split(',')[1]; }"""


def close_up(s, name, rows):
    if s.args.shots:
        moments = [["calm", 0], *([n, max(rows, key=lambda r: r["at"][n])["t"]] for n in ("jawOpen", "mouthSmileLeft", "browInnerUp", "eyeBlinkLeft"))]
        (Path(s.args.shots) / f"{name}.jpg").write_bytes(base64.b64decode(s.page.evaluate(CLOSE, moments)))


def browser_run(base, app, temp, args):
    origin = urlsplit(base)
    shots = Path(args.shots) if args.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    camera = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", f"--use-file-for-fake-video-capture={args.film}", *([f"--use-file-for-fake-audio-capture={args.sound}"] if args.sound else [])]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, channel="chromium", args=["--disable-background-networking", "--autoplay-policy=no-user-gesture-required", *camera])
        c = browser.new_context(service_workers="block", viewport={"width": 1440, "height": 900}, accept_downloads=True)
        c.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).netloc in ("", origin.netloc) or route.request.url.startswith(("blob:", "data:")) else route.abort())
        # the state of the bench is told to this check; the page itself keeps it to itself
        c.route("**/bench/bench.mjs", lambda route: route.fulfill(response=(r := route.fetch()), body=r.text().replace("  return {\n    get isOpen()", "  return window.bench = {\n    get isOpen()")))
        page = c.new_page()
        errors = []
        page.on("pageerror", lambda error: (errors.append(str(error)), print("PAGE:", error)))
        page.on("response", lambda r: r.status >= 400 and print("REFUSED:", r.status, r.url[-80:], (r.request.post_data or "")[:300]))
        page.on("console", lambda m: m.type == "error" and "favicon" not in m.text and not m.text.startswith("INFO:") and "Failed to load resource" not in m.text and errors.append(m.text))
        page.goto(base + "/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
        made = c.request.post(base + "/api/connected", headers={"Origin": base}, data={"product": str(temp / "game"), "companion": str(temp / "game-comp")})
        assert made.ok, made.text()
        pid = made.json()["project_id"]

        def shot(name, wait=400):
            if shots:
                page.wait_for_timeout(wait)
                page.screenshot(path=str(shots / f"{name}.png"))

        face = lambda: page.evaluate(FACE)
        tab = lambda name: page.locator(".bn-face-tabs").get_by_role("button", name=name, exact=True).click()
        page.goto(f"{base}/api/workbench/ui/motion-studio/index.html?project={pid}")
        page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="Правка").click(timeout=30_000)
        rail = page.get_by_role("toolbar", name="Панели и инструменты")
        rail.get_by_role("button", name="Файлы").click()
        for file in filter(None, (args.character, args.motion)):
            page.locator(".bn-file", has_text=file.name).first.get_by_role("button", name="Открыть").click(timeout=30_000)
            expect(page.locator(".bn-opened", has_text=file.name).first).to_be_visible(timeout=60_000)
        rail.get_by_role("button", name="Лицо").click()
        shot("1-voice", 1500)

        steps = {"camera": camera_part, "hand": hand_part, "skin": skin_part, "narrow": narrow_part, "voice": voice_part, "video": video_part}
        stage = SimpleNamespace(page=page, rail=rail, shot=shot, face=face, tab=tab, args=args, temp=temp)
        for name in args.only or [n for n in steps if args.real or n not in REAL]:
            started = time.monotonic()
            steps[name](stage)
            print(f"part {name}: passed in {time.monotonic() - started:.0f} s")
        assert not errors, errors
        browser.close()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--real", action="store_true")
    ask.add_argument("--character", type=Path, required=True)
    ask.add_argument("--film", type=Path, required=True)
    ask.add_argument("--sound", type=Path)
    ask.add_argument("--motion", type=Path)
    ask.add_argument("--video", type=Path)
    ask.add_argument("--only", action="append", choices=["camera", "hand", "skin", "narrow", *REAL])
    ask.add_argument("--shots")
    args = ask.parse_args()
    with tempfile.TemporaryDirectory(prefix="bb-motion-face-", ignore_cleanup_errors=True) as name:
        temp = Path(name)
        product, state = temp / "game", temp / "state"
        (product / "characters").mkdir(parents=True)
        (state / "workbench").mkdir(parents=True)
        (product / "TASKS.md").write_bytes(b"- [ ] **T1 Fixture.**\n")
        if args.real:
            from buildbible.storage.db import get_default_db_path
            shutil.copyfile(get_default_db_path().parent / "workbench" / "backends.json", state / "workbench" / "backends.json")
        for file in filter(None, (args.character, args.motion)):
            shutil.copyfile(file, product / "characters" / file.name)
            for picture in file.parent.glob(f"{file.stem}_*.png"):  # an FBX keeps its textures beside it
                shutil.copyfile(picture, product / "characters" / picture.name)
        os.environ["BUILDBIBLE_STATE_DIR"] = str(state)
        os.environ["BUILDBIBLE_AGENT_HOME"] = str(temp / "agent-home")
        app = create_app(state / "buildbible.db")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            assert server.started
            browser_run(f"http://127.0.0.1:{port}", app, temp, args)
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == "__main__":
    main()
