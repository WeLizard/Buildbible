"""Pictures of every tool in the menu of a running Studio: one size, one folder, filled screens and not «loading…».

For comparing a screen before and after a change, and for the owner, who draws a concept over a picture of the real one.

    python -X utf8 tools/studio_screens.py --project <id> [--out artifacts/tool-screens] [--only <word> ...] [--size 1600x900]
    python -X utf8 tools/studio_screens.py --page "Name=http://127.0.0.1:…/" [--page …]   (any local pages instead of the menu)

It walks the menu as a person does and presses nothing inside a tool. A program that is switched off is named in the
answer and stays off: a picture is no reason to start it. Needs local sign-in (``buildbible local-signin on``).
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import Error, Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ROWS = "#nav-daily .nav-tool, #nav-tools .nav-tool"
# What a screen says while it is still reading its data.
BUSY = re.compile(r"^\s*(Читаю|Загружа(?:ю|ем)|Открываю|Ищу|Считаю|Жду|Подождите)[^\n]{0,80}(…|\.\.\.)", re.M)


def shown_text(page: Page) -> str:
    """The words on the open tool: its own part of the Studio and, when it is a page in a frame, the frame; of another
    page, all its words."""
    parts = []
    for frame in page.frames:
        try:
            if frame == page.main_frame:
                parts.append(page.locator("#view-tool" if page.locator("#view-tool").count() else "body").inner_text(timeout=1000))
            elif frame.frame_element().is_visible():
                parts.append(frame.locator("body").inner_text(timeout=1000))
        except Error:
            continue  # the frame is being replaced right now
    return "\n".join(parts)


def settle(page: Page, limit: float) -> bool:
    """Wait until the screen stops saying that it is loading and its words stop changing."""
    deadline, before = time.monotonic() + limit, None
    page.wait_for_timeout(1200)
    while time.monotonic() < deadline:
        now = shown_text(page)
        if now and now == before and not BUSY.search(now):
            page.wait_for_timeout(800)  # pictures and 3D come after the words
            return True
        before = now
        page.wait_for_timeout(700)
    return False


def rows_of(page: Page) -> list[dict]:
    return page.eval_on_selector_all(ROWS, """rows => rows.map((b, at) => ({ at, state: b.dataset.state,
        name: (b.querySelector('.nav-project-name') || b).textContent.trim() }))""")


def shoot(page: Page, file: Path, limit: float) -> bool:
    whole = settle(page, limit)
    page.screenshot(path=str(file))
    print(f"{'ok  ' if whole else 'ЖДЁТ'} {file.name}" + ("" if whole else f": за {limit:.0f} с так и не заполнился"), flush=True)
    return whole


def file_name(words: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', " ", words).strip() + ".png"


def main() -> int:
    parser = argparse.ArgumentParser(description="Pictures of every tool in the menu of a running Studio")
    parser.add_argument("--project")
    parser.add_argument("--page", action="append", default=[], metavar="NAME=URL", help="a local page to take instead of the menu")
    parser.add_argument("--studio", default="http://127.0.0.1:8790/")
    parser.add_argument("--out", type=Path, default=ROOT / "artifacts" / "tool-screens")
    parser.add_argument("--only", nargs="*", default=[], help="words of the names to take; without it, every tool")
    parser.add_argument("--size", default="1600x900")
    parser.add_argument("--wait", type=float, default=40.0, help="seconds a screen may load")
    args = parser.parse_args()
    if bool(args.project) == bool(args.page):
        parser.error("--project (the menu of a project) or --page (named pages), one of them")
    width, height = (int(n) for n in args.size.split("x"))
    args.out.mkdir(parents=True, exist_ok=True)
    wrong = 0
    with sync_playwright() as play:
        browser = play.chromium.launch(args=["--use-angle=d3d11", "--enable-gpu", "--ignore-gpu-blocklist"])
        page = browser.new_page(viewport={"width": width, "height": height})
        for name, url in (p.split("=", 1) for p in args.page):
            page.goto(url)
            wrong += not shoot(page, args.out / file_name(name), args.wait)
        if args.page:
            browser.close()
            return 1 if wrong else 0
        page.goto(args.studio)
        page.wait_for_selector(f'.nav-project[data-project="{args.project}"]', state="attached", timeout=60000)  # the list is folded
        page.evaluate("id => document.dispatchEvent(new CustomEvent('bb:open-project', { detail: id }))", args.project)
        page.wait_for_selector("#nav-daily .nav-tool", timeout=60000)
        page.wait_for_selector("#nav-tools .nav-tool", state="attached", timeout=60000)
        page.wait_for_timeout(3000)  # the addresses of the programs come after the menu itself
        seen: set[str] = set()
        for number, row in enumerate(rows_of(page), 1):
            name = row["name"]
            if row["state"] == "stub" or name in seen or (args.only and not any(w.casefold() in name.casefold() for w in args.only)):
                continue
            seen.add(name)
            if row["state"] not in ("ready", "running"):
                print(f"-    {name}: не работает сейчас ({row['state']}), снимка нет")
                continue
            page.evaluate("([all, name]) => [...document.querySelectorAll(all)].find(b => b.textContent.trim() === name).click()", [ROWS, name])
            wrong += not shoot(page, args.out / file_name(f"{number:02d} {name}"), args.wait)
        browser.close()
    if not seen:
        print(f"Снимать нечего: {'в меню нет инструмента со словами ' + ', '.join(args.only) if args.only else 'меню проекта пустое'}", file=sys.stderr)
        return 2
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
