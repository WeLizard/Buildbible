"""A robot that goes through screens of the Studio on a phone, with a finger, as a person would, and brings back the places where
it got stuck (lead's request 31.12.2026: the screens that appeared that day were not looked at on a phone by anyone).

    python tools/e2e/phone_walk.py FOLDER [screen …]

A throwaway Studio with its own state folder and an almost empty project; nothing outside this computer is asked: the requests
to other hosts are refused, and the update is shown from a made-up answer. Every screen is opened at 390×844 and 360×740, scrolled
from top to bottom with a picture of every step, and every button of it is tapped once; after a tap the robot comes back to the
screen. What it found goes to FOLDER/report.json and is printed: a part over the edge of the screen, a control too small for a
finger, text smaller than 12 px, words cut off, a whole page that moves sideways, an error of a script, a tap that did nothing
visible or broke the screen. The pictures are to be looked at by a person: numbers do not replace them.

By hand: its pictures are to be judged by a person.
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError, sync_playwright

from studio_stand import edge_flaws, running

SIZES = [(390, 844), (360, 740)]
FILES = {"README.md": "# Проверка телефона\n\nПроект для обхода экранов.\n".encode(),
         "TASKS.md": "# Задачи\n\n- [ ] T-1 Первая задача\n".encode()}
TAPS = 40  # buttons tapped on one screen at most

FLAWS = r"""(sel) => {
  const root = (sel && document.querySelector(sel)) || document.body, W = innerWidth, out = [];
  const vis = n => n.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && n.getBoundingClientRect().width > 1;
  const name = n => (n.getAttribute('aria-label') || n.textContent || n.getAttribute('placeholder') || n.tagName).trim().replace(/\s+/g, ' ').slice(0, 60);
  const sideways = n => { for (let p = n.parentElement; p; p = p.parentElement) { const s = getComputedStyle(p);
    if (/(auto|scroll)/.test(s.overflowX) && p.scrollWidth > p.clientWidth + 1) return true; } return false; };
  for (const n of root.querySelectorAll('*')) {
    if (!vis(n)) continue;
    const r = n.getBoundingClientRect();
    if ((r.right > W + 1 || r.left < -1) && !sideways(n)) out.push(['за краем экрана', name(n), `${Math.round(r.left)}…${Math.round(r.right)} при ширине ${W}`]);
  }
  for (const n of root.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, summary, [role=button], [role=link]')) {
    if (!vis(n)) continue;
    if (n.tagName === 'A' && n.closest('p, li') && !n.matches('[class]')) continue; // a link in running text is read, not aimed at
    const tick = n.matches('input[type=checkbox], input[type=radio]'), label = tick && n.closest('label');
    const r = (label || n).getBoundingClientRect(), small = tick && !label ? 16 : 32;  // a tick is aimed at with its words
    if (tick && n.getBoundingClientRect().width < 16) out.push(['мелкая галочка', name(label || n), `${Math.round(n.getBoundingClientRect().width)} px`]);
    if (Math.min(r.width, r.height) < small) out.push(['мелко для пальца', name(label || n), `${Math.round(r.width)}×${Math.round(r.height)}`]);
  }
  const seen = new Set(), walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const e = walk.currentNode.parentElement;
    if (!walk.currentNode.data.trim() || !e || seen.has(e) || !vis(e)) continue;
    seen.add(e);
    const size = parseFloat(getComputedStyle(e).fontSize);
    if (size < 12) out.push(['мелкий текст', name(e), `${size}px`]);
    const s = getComputedStyle(e);
    if ((s.textOverflow === 'ellipsis' || /hidden|clip/.test(s.overflowX)) && e.scrollWidth > e.clientWidth + 1) out.push(['обрезан текст', name(e), `${e.clientWidth} из ${e.scrollWidth}`]);
  }
  if (document.scrollingElement.scrollWidth > W + 1) out.push(['страница едет вбок', '', `${document.scrollingElement.scrollWidth} при ширине ${W}`]);
  return out;
}"""

SCROLLER = r"""(sel) => {
  const root = (sel && document.querySelector(sel)) || document.body;
  const scrolls = n => !n.matches('select, textarea') && n.checkVisibility() && n.scrollHeight > n.clientHeight + 8 && /(auto|scroll)/.test(getComputedStyle(n).overflowY);
  const all = [root, ...root.querySelectorAll('*')].filter(scrolls);
  for (let p = root.parentElement; p; p = p.parentElement) if (scrolls(p)) all.push(p);  // the screen may scroll in what holds it
  all.sort((a, b) => (b.clientHeight * b.clientWidth) - (a.clientHeight * a.clientWidth));
  document.querySelectorAll('[data-walk-scroll]').forEach(n => n.removeAttribute('data-walk-scroll'));
  if (all[0]) all[0].dataset.walkScroll = '1';
  return !!all[0];
}"""

BUTTONS = r"""(sel) => {
  const root = (sel && document.querySelector(sel)) || document.body;
  document.querySelectorAll('[data-walk-tap]').forEach(n => n.removeAttribute('data-walk-tap'));  // a hidden old one is not aimed at
  return [...root.querySelectorAll('button, [role=button], summary, a[href]:not([target=_blank])')]
    .filter(n => n.checkVisibility() && !n.disabled && n.getAttribute('aria-disabled') !== 'true')
    .map((n, i) => { n.dataset.walkTap = String(i); return (n.getAttribute('aria-label') || n.textContent || n.title || n.tagName).trim().replace(/\s+/g, ' ').slice(0, 50); });
}"""

UPDATE_NEW = {"version": "0.2.2", "itself": True, "auto": True, "asked_at": time.time() - 3600, "first_at": None, "silent": "",
              "newer": {"version": "0.3.0", "page": "https://example.test/releases/0.3.0", "at": time.time() - 7200, "size": 98_000_000,
                        "news": "## Что нового\n\n- Доступ с телефона включается из самой Студии: выберите способ, отсканируйте QR-код.\n"
                                "- Окно «Где искать» подсказывает проверенные программы по пятнадцати направлениям.\n"
                                "- Генератор домов и подземелий в «Плане мира».\n\n### Исправлено\n\n"
                                "- Длинные названия кнопок больше не вылезают за край карточки на узком экране телефона."},
              "can": True, "failed": "", "updated": None, "work": {"step": None}}
UPDATE_GOING = {**UPDATE_NEW, "work": {"step": "download", "version": "0.3.0", "got": 41_000_000, "size": 98_000_000}}


class Walk:
    def __init__(self, browser, studio, project, folder: Path, size):
        self.app, self.base = studio
        self.project, self.folder, self.size = project, folder, size
        self.found: list = []
        self.update = UPDATE_NEW
        self.context = browser.new_context(viewport={"width": size[0], "height": size[1]}, is_mobile=True, has_touch=True)
        self.context.route("**/*", self.only_here)
        self.page = self.context.new_page()
        self.page.set_default_timeout(15000)
        self.errors: list = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.context.on("page", lambda popup: (self.found.append([self.where, "открылась внешняя страница", popup.url, ""]), popup.close()))
        self.where = "вход"
        self.page.goto(self.base + "/auth/bootstrap?code=" + self.app.state.session_mgr.issue_bootstrap_code())

    def only_here(self, route):
        url = urlsplit(route.request.url)
        if url.hostname not in ("127.0.0.1", "localhost"):
            return route.abort()
        if url.path == "/api/updates":
            return route.fulfill(json=self.update)
        if url.path.startswith("/api/snip/"):  # no helper on this computer: nothing starts here, the page takes the picture itself
            return route.fulfill(status=409, json={"detail": "нет помощника"})
        return route.continue_()

    # ---- opening the screens ------------------------------------------------------------------------------
    def home(self, query=""):
        self.page.goto(f"{self.base}/{query}")
        self.page.wait_for_function("() => document.documentElement.dataset.ready !== undefined || document.readyState === 'complete'")
        self.page.wait_for_timeout(1500)

    def menu(self):
        toggle = self.page.locator("#nav-toggle")
        if toggle.is_visible() and toggle.get_attribute("aria-expanded") != "true":
            toggle.tap()
            self.page.wait_for_timeout(400)

    def view(self, name):
        self.menu()
        self.page.locator(f'.nav-item[data-view="{name}"]').first.tap()
        self.page.wait_for_timeout(1200)

    # ---- looking --------------------------------------------------------------------------------------------
    def look(self, name, scope):
        """Pictures of the screen from top to bottom and what is wrong on it."""
        shots, w = 0, self.size[0]
        has = self.page.evaluate(SCROLLER, scope)
        box = self.page.locator("[data-walk-scroll]") if has else None
        if box:
            box.evaluate("n => { n.scrollTop = 0; }")
        last = -1
        while shots < 10:
            self.page.wait_for_timeout(250)
            self.page.screenshot(path=str(self.folder / f"{w}-{name}-{shots}.png"))
            for flaw in self.page.evaluate(FLAWS, scope) + [["край", f, ""] for f in edge_flaws(self.page)]:
                self.note(name, *flaw)
            shots += 1
            if not box:
                break
            top = box.evaluate("n => { n.scrollTop += n.clientHeight * 0.85; return n.scrollTop; }")
            if top == last:
                break
            last = top
        if box:
            box.evaluate("n => { n.scrollTop = 0; }")

    def note(self, screen, kind, what, detail=""):
        item = [f"{self.size[0]}×{self.size[1]} {screen}", kind, what, str(detail)]
        if item not in self.found:
            self.found.append(item)

    def taps(self, name, scope, reopen):
        """Every button of the screen once; after it the screen is brought back."""
        labels = self.page.evaluate(BUTTONS, scope)
        for i, label in enumerate(labels[:TAPS]):
            if re.search(r"^(Закрыть|Отмена)$|Обновить до|Удалить|Выйти", label):
                continue
            self.where = f"{self.size[0]} {name}: «{label}»"
            # the screen may have been drawn anew by the last tap: the button is found again by its words and its place among equals
            nth = labels[:i].count(label)
            fresh = self.page.evaluate(BUTTONS, scope)
            places = [k for k, words in enumerate(fresh) if words == label]
            if len(places) <= nth:
                continue  # the last tap changed the screen so that this button is gone: that is what the tap did
            target = self.page.locator(f'[data-walk-tap="{places[nth]}"]')
            url, before = self.page.url, len(self.errors)
            try:
                self.page.wait_for_function("n => !n.disabled && n.getAttribute('aria-disabled') !== 'true'",
                                            arg=target.first.element_handle(), timeout=3000)  # a person waits a moment too
                target.first.evaluate("n => n.scrollIntoView({ block: 'center' })")  # not under a header that stays on top
                target.first.tap(timeout=3000)
            except PlaywrightError as e:
                self.note(name, "не нажимается", label, str(e).splitlines()[0][:120])
                continue
            self.page.wait_for_timeout(700)
            for err in self.errors[before:]:
                self.note(name, "ошибка скрипта", label, err[:200])
            nested = self.page.locator("dialog[open]")
            if nested.count() > (1 if scope and scope.startswith("dialog") else 0):
                self.page.screenshot(path=str(self.folder / f"{self.size[0]}-{name}-tap{i}.png"))
                for flaw in self.page.evaluate(FLAWS, "dialog[open]:last-of-type"):
                    self.note(f"{name} → «{label}»", *flaw)
                self.page.keyboard.press("Escape")
                self.page.wait_for_timeout(300)
            if self.page.url != url and urlsplit(self.page.url).path != urlsplit(url).path:
                self.page.screenshot(path=str(self.folder / f"{self.size[0]}-{name}-tap{i}.png"))
                self.page.go_back()
                self.page.wait_for_timeout(800)
            if scope and not self.page.locator(scope).count():
                reopen()

    def screen(self, name, opener, scope):
        self.where = name
        try:
            opener()
            if scope:
                self.page.locator(scope).first.wait_for(timeout=15000)
        except PlaywrightError as e:
            self.note(name, "не открылся", "", str(e).splitlines()[0][:160])
            return
        self.look(name, scope)
        self.taps(name, scope, opener)
        self.page.keyboard.press("Escape")


def screens(walk: Walk):
    p = walk.page

    def update_new():
        walk.update = UPDATE_NEW
        walk.home()
        walk.menu()
        p.locator("#nav-update").tap()

    def update_going():
        walk.update = UPDATE_GOING
        walk.home()
        walk.menu()
        p.locator("#nav-update").tap()

    def report():
        walk.home()
        walk.menu()
        p.locator("#nav-report").tap()
        p.locator(".tp-report .tp-kinds").wait_for()
        p.locator(".tp-report textarea").first.fill("Кнопка не нажимается на телефоне, если открыть окно и повернуть экран.")
        p.wait_for_timeout(800)

    def shot():
        walk.home()
        walk.menu()
        p.locator("#btn-snip").tap()

    def own_tools():
        walk.home(f"?project={walk.project}&tab=tools")
        p.locator('[data-act="own-tools"]').first.tap()

    def catalog():
        walk.home()
        walk.view("catalog")
        p.locator("#view-catalog .cat-card").first.wait_for(timeout=20000)

    def where():
        catalog()
        p.locator('#view-catalog [data-mode="where"]').tap()
        p.locator("#view-catalog .wl").first.wait_for(timeout=30000)  # «Смотрю, что есть на компьютере…» comes first

    def future():
        catalog()
        box = p.locator("#view-catalog details", has_text="Будущие функции BuildBible").first
        box.locator("summary").tap()
        p.wait_for_timeout(800)

    return {
        "update-new": (update_new, "dialog.tp-update"),
        "update-going": (update_going, "dialog.tp-update"),
        "report": (report, "dialog.tp-report"),
        "shot": (shot, "dialog.shot[open]"),
        "own-tools": (own_tools, "dialog.tp-dialog"),
        "catalog": (catalog, "#view-catalog"),
        "where": (where, "#view-catalog"),
        "future": (future, "#view-catalog"),
    }


def main() -> None:
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[2:]
    found: list = []
    with ExitStack() as stack:
        here = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="bb-phone-walk-")))
        (here / "state").mkdir()
        studio = stack.enter_context(running(here / "state"))
        app, base = studio
        product = here / "product"
        for rel, data in FILES.items():
            (product / rel).parent.mkdir(parents=True, exist_ok=True)
            (product / rel).write_bytes(data)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch()
        stack.callback(browser.close)
        project = None
        for size in SIZES:
            walk = Walk(browser, studio, project, folder, size)
            if project is None:
                made = walk.context.request.post(base + "/api/connected", headers={"Origin": base},
                                                 data={"product": str(product), "companion": str(here / "companion")})
                assert made.ok, made.text()
                project = walk.project = made.json()["project_id"]
            for name, (opener, scope) in screens(walk).items():
                if not wanted or name in wanted:
                    walk.screen(name, opener, scope)
            for err in walk.errors:
                walk.note("страница", "ошибка скрипта", "", err[:200])
            found += walk.found
            walk.context.close()
    (folder / "report.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    for item in found:
        print(" | ".join(item))
    print(f"{len(found)} мест; снимки в {folder}")


if __name__ == "__main__":
    main()
