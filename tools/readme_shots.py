"""The pictures of README.md: the sample that comes with BuildBible in a real Studio, photographed in Chromium.

Nobody's own project gets into them: the sample is put in place the way a newcomer does it, two more made-up projects stand beside
it, the Studio keeps its state in a throwaway folder. Run it after a change of the screens or of the sample:

    python tools/readme_shots.py docs/images [--only home,dossier]
"""
from __future__ import annotations

import argparse
import importlib.metadata
import io
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / part) for part in ("src", "tests", "tools/e2e")]
SIZE = {"width": 1600, "height": 960}
SAMPLE = "lighthouse"
OTHERS = {"Фильм «Прилив»": ("# Прилив\n\n- [x] **T1 Сценарий.**\n- [ ] **T2 Раскадровка причала.** Восемь кадров.\n- [ ] **T3 Голос рассказчика.** Три варианта.\n", "ada"),
          "Сайт пекарни": ("# Сайт пекарни\n\n- [x] **T1 Главная страница.**\n- [ ] **T2 Меню на неделю.** Меняется без программиста.\n- [ ] **T3 Заказ торта.** С датой и надписью.\n", "")}
COMPUTER = {"gpu": [{"name": "GPU", "used_gb": 3.2, "total_gb": 16.0}], "gpu_load": [{"name": "GPU", "util_percent": 7}], "memory": {"total_gb": 64.0, "used_gb": 21.4},
            "disk": {"drive": "D:\\", "total_gb": 1863.0, "free_gb": 812.0}, "disks": [{"drive": "D:\\", "total_gb": 1863.0, "free_gb": 812.0}]}


class Camera:
    def __init__(self, page, base, folder: Path, project: str, only):
        self.page, self.base, self.folder, self.project, self.only = page, base, folder, project, only
        self.frame = page.frame_locator(".tv-shop-frame")

    def wants(self, name):
        return not self.only or name in self.only

    def take(self, name, wait=900):
        self.page.wait_for_timeout(wait)
        self.page.mouse.move(1596, 956)
        self.page.wait_for_timeout(150)
        self.folder.mkdir(parents=True, exist_ok=True)
        from PIL import Image
        # A computer without a video card draws a model slowly, and the picture waits for a whole frame.
        Image.open(io.BytesIO(self.page.screenshot(timeout=180000))).convert("RGB").save(self.folder / f"{name}.jpg", quality=88, optimize=True, progressive=True)
        print("снимок", name, flush=True)

    def open(self, tab=None):
        from studio_nav import open_project
        self.page.goto(self.base)
        open_project(self.page, self.project, tab)
        self.page.wait_for_timeout(1500)

    def tool(self, tool, mode=None):
        self.page.goto(self.base)
        self.page.wait_for_function("t => window.BBTools?.shops?.().some(x => x.id === t)", arg=tool)
        self.page.evaluate("([t, p]) => window.BBTools.openShop(window.BBTools.shops().find(x => x.id === t), { project: p })", [tool, self.project])
        if mode:
            self.page.locator(f'.tv-mode[data-mode="{mode}"]').click()
        self.page.wait_for_timeout(1500)
        return self.frame


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__)
    ask.add_argument("folder", type=Path)
    ask.add_argument("--only", default="")
    args = ask.parse_args()
    box = Path(tempfile.mkdtemp(prefix="bb-shots-"))
    for name, sub in (("BUILDBIBLE_STATE_DIR", "state"), ("BUILDBIBLE_AGENT_HOME", "home"), ("BUILDBIBLE_CLIENT_BIN_DIR", "bin")):
        (box / sub).mkdir()
        os.environ[name] = str(box / sub)
    try:
        shoot(args.folder, box, {w for w in args.only.split(",") if w})
    finally:
        shutil.rmtree(box, ignore_errors=True)
    return 0


def shoot(folder: Path, box: Path, only) -> None:
    from playwright.sync_api import sync_playwright

    from buildbible.onboarding import work
    from studio_stand import running
    importlib.metadata.entry_points = lambda **asked: ()   # only what comes with BuildBible: not the plugins of this computer
    with sync_playwright() as pw, running(box / "state") as (app, base):
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        context = browser.new_context(viewport=SIZE, locale="ru-RU", color_scheme="dark")
        page = context.new_page()
        page.goto(base + "/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())

        def post(path, **data):
            got = context.request.post(base + path, data=data, headers={"Origin": base})
            assert got.ok, got.text()
            return got.json()
        post("/api/start/folder", folder=str(box / "Проекты"))
        sample = post("/api/start/sample", id=SAMPLE)["project"]
        game = next((box / "Проекты").glob("*/art")).parent
        for n, (name, (tasks, cover)) in enumerate(OTHERS.items()):
            product = box / "Проекты" / re.sub(r"[«»]", "", name)
            product.mkdir()
            (product / "TASKS.md").write_text(tasks, encoding="utf-8")
            if cover:
                picture = next(p for p in sorted(game.rglob("*.jpg")) if cover in p.as_posix().lower())
                shutil.copyfile(picture, product / "cover.jpg")
            made = post("/api/connected", product=str(product), companion=str(box / f"c{n}"))
            assert context.request.get(f"{base}/api/connected/{made['project_id']}").ok
        work.report(box / "c0", "художник", "T2", "Восемь кадров причала разложены по порядку.", claim_id=work.take(box / "c0", "художник", "T2")["id"])
        post("/api/start", action="close")
        quiet = context.request.get(base + "/api/machine/status").json()
        for asked in ("attention", "checks"):
            page.route(f"**/api/machine/{asked}", lambda route: route.fulfill(json={"checked_at": datetime.now(timezone.utc).isoformat(), "items": [], "count": 0}))
        page.route("**/api/machine/status", lambda route: route.fulfill(json={**quiet, **COMPUTER, "running": [], "queued": [], "failed": [], "runs": {"running": 0, "items": []},
                                                                               "jobs": {"running": 0, "queued": 0, "failed": 0}}))
        camera = Camera(page, base, folder, sample, only)
        for name, scene in SCENES.items():
            if camera.wants(name):
                try:
                    scene(camera)
                except Exception as problem:  # one screen that has changed does not take the others away
                    print("не снято", name, str(problem).splitlines()[0], flush=True)
                    try:
                        page.screenshot(path=str(folder / f"_{name}.png"), timeout=60000)
                    except Exception:
                        page.goto("about:blank")  # the page is too busy even for that: the next screen opens it anew
        context.close()
        browser.close()


def home(camera: Camera) -> None:
    camera.page.goto(camera.base)
    camera.page.locator('.nav-item[data-view="attention"]').click()
    camera.take("home", 3500)


def tab(name: str, where: str, wait: int = 3000):
    def scene(camera: Camera) -> None:
        camera.open(where)
        camera.take(name, wait)
    return scene


def task(camera: Camera) -> None:
    """An answer that waits: what was and what is now side by side."""
    camera.open("tasks")
    camera.page.get_by_text("Луч в тумане", exact=True).locator("visible=true").first.click()
    camera.take("work", 4000)


def question(camera: Camera) -> None:
    camera.open("now")
    camera.page.get_by_role("button", name="Отвечать по одному").locator("visible=true").first.click()
    camera.take("question", 3000)


def shelf(camera: Camera) -> None:
    frame = camera.tool("dossier")
    frame.locator(".ds-card").first.wait_for()
    camera.take("dossier-shelf", 3000)


def dossier(camera: Camera) -> None:
    frame = camera.tool("dossier")
    frame.locator(".ds-card").filter(has=frame.get_by_text("Искра", exact=True)).first.click()
    frame.locator(".ds-body").wait_for()
    camera.take("dossier", 7000)


def review(camera: Camera) -> None:
    frame = camera.tool("review-board")
    frame.get_by_role("button", name=re.compile("^Видео")).first.click()
    camera.take("review", 4500)


def review_place(camera: Camera) -> None:
    frame = camera.tool("review-board")
    frame.get_by_role("button", name=re.compile("^Видео")).first.click()
    frame.locator('.rb-card[data-key="product:video/botsman_run.mp4"]').get_by_role("button", name="На весь экран").click()
    frame.locator(".rb-card.is-full video").evaluate("v => new Promise(ok => { v.pause(); v.addEventListener('seeked', ok, { once: true }); v.currentTime = 2.7; })")
    camera.take("review-place", 2500)


def motion(camera: Camera) -> None:
    frame = camera.tool("motion-studio")
    frame.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="Правка").click(timeout=40000)
    panel = frame.get_by_role("toolbar", name="Панели и инструменты").get_by_role("button", name="Файлы")
    panel.click()
    frame.locator(".bn-file", has_text="iskra.glb").first.get_by_role("button", name="Открыть").click()
    camera.page.wait_for_timeout(7000)
    frame.get_by_role("button", name=re.compile("^Бег")).last.click()
    camera.page.wait_for_timeout(2500)
    panel.click()
    frame.get_by_label("Кадр", exact=True).first.fill("1")   # a leg and an arm are thrown forward: it is seen that she runs
    camera.page.keyboard.press("Enter")
    frame.locator("body").evaluate("() => document.activeElement?.blur()")
    camera.take("motion", 1500)


def effects(camera: Camera) -> None:
    frame = camera.tool("effects")
    camera.page.wait_for_timeout(2500)
    frame.get_by_role("button", name="Мои", exact=True).or_(frame.get_by_text("Мои", exact=True)).first.click()
    camera.page.wait_for_timeout(1200)
    frame.get_by_text("Огонь лампы", exact=True).first.click()
    camera.take("effects", 2300)


def textures(camera: Camera) -> None:
    frame = camera.tool("textures")
    frame.locator(".tx-card").first.wait_for()
    frame.locator(".tx-card").nth(1).click()
    camera.take("textures", 4000)


def future(camera: Camera) -> None:
    camera.page.goto(camera.base)
    camera.page.wait_for_function("() => window.BBTools?.openStubs")
    camera.page.evaluate("() => window.BBTools.openStubs('')")
    camera.page.locator(".sb-thumb img").first.wait_for()
    camera.take("future", 3500)


def phone(camera: Camera) -> None:
    camera.page.set_viewport_size({"width": 390, "height": 844})
    try:
        camera.page.goto(camera.base)
        camera.take("phone", 3500)
    finally:
        camera.page.set_viewport_size(SIZE)


def look(tool: str, name: str = "", wait: int = 5000, mode=None):
    def scene(camera: Camera) -> None:
        camera.tool(tool, mode)
        camera.take(name or tool, wait)
    return scene


SCENES = {"home": home, "project": tab("project", "now"), "route": tab("route", "overview"), "things": tab("things", "conveyor"), "work": task, "question": question,
          "dossier-shelf": shelf, "dossier": dossier, "review": review, "review-place": review_place, "motion": motion, "effects": effects, "textures": textures,
          "models": look("models", wait=12000), "image3d": look("image-3d", "image3d"), "world": look("world", wait=6000), "future": future, "phone": phone}

if __name__ == "__main__":
    raise SystemExit(main())
