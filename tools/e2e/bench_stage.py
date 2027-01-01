"""What the browser checks of «Правка» share: a Studio of its own in a temporary folder and a page of the bench with a
character and a movement in it. Used by the ``motion_*_check.py`` of the pieces, the cloth, the floor and the places; runs nothing by itself."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from buildbible.server.app import create_app  # noqa: E402
from test_motion_carry import write_walk  # noqa: E402
from test_motion_piece import clip_of  # noqa: E402
from studio_stand import drawn, edge_flaws  # noqa: E402

STUDIO = ROOT / "src" / "buildbible" / "extensions" / "motion_studio"


@contextlib.contextmanager
def studio(args, prefix, prepare=None, figure=None):
    """A Studio with one project that has ``args.character``, ``args.motion`` and the models of ``args.more`` in it: (address, app, folder). With
    ``args.real`` it knows the engines of this computer; ``prepare(folder)`` adds others before it starts, ``figure(folder)`` makes
    the character when none is named."""
    with tempfile.TemporaryDirectory(prefix=prefix, ignore_cleanup_errors=True) as name:
        temp = Path(name)
        product, state = temp / "game", temp / "state"
        (product / "characters").mkdir(parents=True)
        (state / "workbench").mkdir(parents=True)
        (product / "TASKS.md").write_bytes(b"- [ ] **T1 Fixture.**\n")
        if args.real:
            from buildbible.storage.db import get_default_db_path
            shutil.copyfile(get_default_db_path().parent / "workbench" / "backends.json", state / "workbench" / "backends.json")
        else:  # the engines of a check take nothing: it does not depend on what else runs here (as tests/conftest.py)
            from buildbible.onboarding import heavy
            heavy.measure = lambda: heavy.Reading()
        if args.character is None:
            args.character = figure(temp) if figure else STUDIO / "ui" / "figures" / "man.glb"
        for file in filter(None, (args.character, args.motion, *getattr(args, "more", ()))):
            for each in (file, *(p for p in file.parent.glob(f"{file.stem}*") if p.suffix.lower() in (".png", ".jpg"))):  # with the pictures of its skin
                shutil.copyfile(each, product / "characters" / each.name)
        if args.motion is None:
            args.motion = product / "characters" / "walk.glb"
            write_walk(args.motion)
        os.environ["BUILDBIBLE_STATE_DIR"] = str(state)
        os.environ["BUILDBIBLE_AGENT_HOME"] = str(temp / "agent-home")
        app = create_app(state / "buildbible.db")
        if prepare:
            prepare(temp)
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
            yield f"http://127.0.0.1:{port}", app, temp
        finally:
            server.should_exit = True
            thread.join(10)


class Bench:
    """The page of the bench. Pictures go to ``args.shots``; nothing outside of the Studio is asked."""

    def __init__(self, pw, base, app, temp, args):
        self.base, self.temp, self.args, self.errors = base, temp, args, []
        self.shots = Path(args.shots) if args.shots else None
        if self.shots:
            self.shots.mkdir(parents=True, exist_ok=True)
        origin = urlsplit(base)
        # pictures are drawn by the video card, a run without them — by the processor, as on a machine of the checks
        launch = dict(headless=True, args=["--disable-background-networking", *([] if self.shots else ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])], **({"channel": "chromium"} if self.shots else {}))
        if os.environ.get("BUILDBIBLE_CHROMIUM"):
            launch["executable_path"] = os.environ["BUILDBIBLE_CHROMIUM"]
        self.browser = pw.chromium.launch(**launch)
        self.context = self.browser.new_context(service_workers="block", viewport={"width": 1440, "height": 900}, accept_downloads=True)
        self.context.route("**/*", lambda route: route.continue_() if urlsplit(route.request.url).netloc in ("", origin.netloc) or route.request.url.startswith(("blob:", "data:")) else route.abort())
        self.page = self.context.new_page()
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        # what the bench itself says went wrong is an error of the check too
        self.page.expose_function("benchSaidBad", lambda said: self.errors.append(said))
        self.page.add_init_script("""new MutationObserver(seen => seen.forEach(m => m.addedNodes.forEach(n =>
            n.matches?.('.cx-toast.bad') && window.benchSaidBad(n.textContent)))).observe(document, { childList: true, subtree: true })""")
        self.page.goto(base + "/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
        made = self.context.request.post(base + "/api/connected", headers={"Origin": base}, data={"product": str(temp / "game"), "companion": str(temp / "game-comp")})
        assert made.ok, made.text()
        self.pid = made.json()["project_id"]
        self.api, self.wait = f"{base}/api/connected/{self.pid}", 600_000 if args.real else 90_000

    def shot(self, name):
        if self.shots:
            self.page.wait_for_timeout(400)
            self.page.screenshot(path=str(self.shots / f"{name}.png"))

    def film(self, name, first, last, moments=8, turn=0):
        """The figure in the scene from one frame to another, moment by moment; ``turn`` — the camera goes
        around it by so many degrees first."""
        if not self.shots:
            return
        from PIL import Image
        box, cells = {"x": 390, "y": 100, "width": 700, "height": 660}, []
        if turn:  # the camera goes around the figure as by hand, from a place where nothing lies over the scene
            stage = self.page.locator(".bn-canvas canvas").first.bounding_box()
            x = stage["x"] + stage["width"] / 2
            y = next((at for at in (stage["y"] + stage["height"] * part for part in (.85, .78, .18)) if self.page.evaluate(
                "([x, y]) => Boolean(document.elementFromPoint(x, y)?.closest('.bn-canvas, .bn-views'))", [x - stage["height"] * turn / 720, at])), None)
            assert y is not None, "сцена закрыта панелями: камеру не повернуть"
            self.page.mouse.move(x - stage["height"] * turn / 720, y)
            self.page.mouse.down()
            self.page.mouse.move(x + stage["height"] * turn / 720, y, steps=12)
            self.page.mouse.up()
        for k in range(moments):
            self.page.get_by_label("Кадр", exact=True).first.fill(str(round(first + (last - first) * k / (moments - 1))))
            self.page.keyboard.press("Tab")
            self.page.wait_for_timeout(250)
            self.page.screenshot(path=str(self.shots / "cell.png"), clip=box)
            with Image.open(self.shots / "cell.png") as cell:
                cells.append(cell.convert("RGB").resize((560, 528)))
        sheet = Image.new("RGB", (560 * 4, 528 * -(-moments // 4)))
        for k, cell in enumerate(cells):
            sheet.paste(cell, (560 * (k % 4), 528 * (k // 4)))
        sheet.save(self.shots / f"{name}.png")
        (self.shots / "cell.png").unlink()

    def open_clip(self):
        page = self.page
        page.goto(f"{self.base}/api/workbench/ui/motion-studio/index.html?project={self.pid}")
        page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="Правка").click(timeout=30_000)
        self.side("Файлы")
        for file in (self.args.character, self.args.motion):
            row = page.locator(".bn-file", has_text=file.name).first
            row.get_by_role("button", name="Открыть").click(timeout=30_000)
            expect(page.locator(".bn-opened", has_text=file.name).first).to_be_visible(timeout=60_000)
        expect(page.get_by_role("button", name="Сделать отрезок заново")).to_be_visible(timeout=30_000)

    def side(self, name):
        self.page.get_by_role("toolbar", name="Панели и инструменты").get_by_role("button", name=name).click()

    def download(self, name):
        page = self.page
        if not page.get_by_role("button", name="Скачать GLB", exact=True).is_visible():
            page.locator("summary", has_text="Готовый клип").click()
        with page.expect_download(timeout=60_000) as got:
            page.get_by_role("button", name="Скачать GLB", exact=True).click()
        got.value.save_as(self.temp / name)
        return clip_of(self.temp / name)

    def resize(self, width, height):
        """The window is of this size and the page has followed it: the line of the knobs grows narrow little by little, everything beside
        it moves with it, and on a busy machine that takes longer than any pause."""
        self.page.set_viewport_size({"width": width, "height": height})
        self.page.wait_for_timeout(300)
        for _ in range(2):   # the knobs come to their width, then what is beside them
            drawn([self.page])

    def lost(self, width):
        """What an edge spoils in a window of this width, a low one and a usual one: the size of the window → the flaws."""
        found = {}
        for height in (640, 860):   # what is lost above and below shows in a low one
            self.resize(width, height)
            if flaws := edge_flaws(self.page):
                found[f"{width}x{height}"] = flaws
        return found

    def fits(self, label, name, knob="Свойства"):
        """The card in the windows the owner keeps the Studio in: nothing is wider than its place or cut off by an edge."""
        page, lost = self.page, {}
        for width in (1000, 820, 600, 400):
            self.resize(width, 860)
            if not label.is_visible():
                page.get_by_role("button", name=knob).first.click()
            expect(label).to_be_visible()
            assert page.locator(".bn-right").evaluate("n => n.scrollWidth <= n.clientWidth + 1"), f"the card is wider than its place at {width}"
            lost.update(self.lost(width))
            self.shot(f"{name}-{width}")
        assert not lost, f"{name}: {json.dumps(lost, ensure_ascii=False, indent=1)}"
        self.resize(1440, 900)

    def jobs_of(self, operation):
        return [j for j in self.context.request.get(self.api + "/jobs?limit=50").json()["jobs"] if j["operation"] == operation]

    def report(self, job):
        """What the report of a job says of the piece it made."""
        return self.context.request.get(f"{self.api}/file?root=companion&path=jobs/{job['id']}/out/report.json").json().get("piece")


def run(args, prefix, check, prepare=None, figure=None):
    with studio(args, prefix, prepare, figure) as (base, app, temp), sync_playwright() as pw:
        bench = Bench(pw, base, app, temp, args)
        try:
            check(bench)
            assert not bench.errors, bench.errors
        except BaseException:  # what the screen said is often the very reason why the check waited in vain
            if bench.errors:
                print("the screen said:", *bench.errors, sep="\n  ", file=sys.stderr)
            raise
        finally:
            bench.browser.close()
