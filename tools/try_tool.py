"""Your own tool in a real Studio, before it is offered to anybody: a throwaway Studio with a project of its own adds the folder,
opens the tool from the menu and photographs it in every width the Studio is used in.

    python tools/try_tool.py <folder of the tool> [--files <folder with files to work on>] [--walk <script>] [--shots <folder>] [--show]

A screen that has just been opened is empty. ``--walk`` goes on as a person would: a Python file with ``walk(page, tool, shot)``,
where ``page`` is the page of the Studio, ``tool`` is the page of the tool in it (both of Playwright) and ``shot("name")`` takes a
picture. After it the page is photographed in every width once more, now with work in it. ``examples/subtitle-shift/tests/walk.py``
is one to begin with. ``--show`` opens a visible browser and waits: work with the tool by hand, close the window to finish.

Named as trouble: an error of the page or of its requests, a request to the network, a page wider than its window, a frame of
the chosen button or field that a box around it cuts off, a button over the line of its panel, a tool that is not in the menu, a walk that did not reach its end. An answer 409 or 422 during a walk is not: so a tool refuses in words.
Your own Studio, its projects and its list of tools are not touched. Needs ``pip install playwright`` and
``python -m playwright install chromium``.
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools" / "e2e")]

PATIENCE = 20_000  # milliseconds
WIDER = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


def walk_of(script: Path) -> Callable:
    spec = importlib.util.spec_from_file_location("bb_tool_walk", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "walk", None)):
        raise ValueError(f"{script.name}: нужна функция walk(page, tool, shot)")
    return module.walk


def where(script: Path, exc: BaseException) -> str:
    """The line of the walk that failed and the first words about it: Playwright tells a page of them."""
    line = next((f.lineno for f in reversed(traceback.extract_tb(exc.__traceback__)) if Path(f.filename) == script), "?")
    said = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).split()) or type(exc).__name__
    return f"Путь не пройден, {script.name}, строка {line}: {said[:400]}"


def look(folder: Path, files: dict[str, bytes], shots: Path | None, show: bool, script: Path | None = None) -> list[str]:
    """What is wrong with the tool on the screen, in words; nothing — an empty list."""
    from playwright.sync_api import Error, expect, sync_playwright

    from studio_stand import SIZES, cut_frames, owner_page, running, stuck_out

    expect.set_options(timeout=PATIENCE)  # for the walk too: a busy computer is slow, and that is no fault of the tool
    wrong: list[str] = []
    walk, refusals = walk_of(script) if script else None, False

    def heard(words: str, status: str = "") -> None:
        if not (refusals and re.search(r"\b(?:409|422)\b", status)):
            wrong.append(words)

    def shot(page, name: str) -> None:
        if shots:
            page.screenshot(path=shots / f"{name}.png")

    def sizes(page, name: str) -> None:
        for width, height in SIZES:
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(700)
            frame = page.locator(".tv-shop-frame").element_handle().content_frame()
            if frame and (extra := frame.evaluate(WIDER)) > 1:
                wrong.append(f"При ширине окна {width} страница шире своего места на {extra} точек")
            if frame:
                wrong.extend(f"При ширине окна {width} срезана рамка выбранного: {cut}" for cut in cut_frames(frame))
                wrong.extend(f"При ширине окна {width} не помещается в свой блок: {out}" for out in stuck_out(frame))
            shot(page, f"{name}-{width}")
        page.set_viewport_size({"width": 1440, "height": 900})

    with tempfile.TemporaryDirectory(prefix="bb-try-tool-", ignore_cleanup_errors=True) as box, sync_playwright() as p:
        browser = p.chromium.launch(headless=not show)
        here = Path(box)
        with running(here / "state") as studio, owner_page(browser, studio, here / "project", here / "companion", files) as (page, _project):
            base = studio[1]
            page.set_default_timeout(PATIENCE)
            page.on("console", lambda m: heard(f"Ошибка на странице: {m.text}", m.text) if m.type == "error" else None)
            page.on("response", lambda r: heard(f"Запрос не прошёл ({r.status}): {r.url.removeprefix(base)}", str(r.status)) if r.status >= 400 else None)
            page.on("request", lambda r: wrong.append(f"Страница обращается в сеть: {r.url}") if r.url.startswith(("http:", "https:", "ws:")) and not r.url.startswith((base, base.replace("http", "ws", 1))) else None)
            added = page.request.post(base + "/api/workbench/plugins", data={"path": str(folder)}, headers={"Origin": base})
            if not added.ok:
                return [added.json().get("detail", added.text())]
            mine = next(f for f in added.json()["plugins"] if Path(f["path"]) == folder)
            if mine["problem"]:
                return [mine["problem"]]
            page.reload()
            for tool in mine["tools"]:
                row = page.locator("#nav-daily .nav-tool", has=page.get_by_text(tool["title"], exact=True))
                step = "нет в меню"
                try:
                    row.first.wait_for(state="attached")
                    step = "есть в меню, но его страница не открылась"
                    for _ in range(50):   # the menu is drawn anew as the Studio wakes: a row taken a moment ago may be out of the page already
                        row.first.evaluate("n => { for (let g = n.closest('details'); g; g = g.parentElement?.closest('details')) g.open = true; }")
                        if row.first.is_visible():
                            break
                        page.wait_for_timeout(100)
                    row.first.click()
                    page.locator(".tv-shop-frame").wait_for()
                except Error as exc:
                    wrong.append(f"«{tool['title']}» {step}: {str(exc).splitlines()[0]}")
                    shot(page, f"{tool['id']}-stopped")
                    continue
                sizes(page, tool["id"])
                if walk:
                    refusals = True
                    try:
                        walk(page, page.frame_locator(".tv-shop-frame"), lambda name: (page.wait_for_timeout(400), shot(page, f"{tool['id']}-{name}")))
                    except Exception as exc:  # whatever the script stumbled on is the answer
                        wrong.append(where(script, exc))
                        shot(page, f"{tool['id']}-stopped")
                    else:
                        sizes(page, f"{tool['id']}-work")
                    walk = None  # one walk is of one tool: the first
                if show:
                    print("Инструмент открыт. Закройте окно браузера, когда закончите.")
                    page.wait_for_event("close", timeout=0)
                    return wrong
        browser.close()
    return list(dict.fromkeys(wrong))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--files", type=Path, help="A folder with files the tool works on: they lie in the throwaway project")
    parser.add_argument("--walk", type=Path, help="A Python file with walk(page, tool, shot): the way of a person through the tool")
    parser.add_argument("--shots", type=Path, help="Where to put the pictures")
    parser.add_argument("--show", action="store_true", help="A visible browser: work with the tool by hand")
    args = parser.parse_args()
    folder = args.folder.resolve()
    files = {p.relative_to(args.files).as_posix(): p.read_bytes() for p in args.files.rglob("*") if p.is_file()} if args.files else {}
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    try:
        wrong = look(folder, files or {"README.md": b"# Try\n"}, args.shots, args.show, args.walk.resolve() if args.walk else None)
    except ImportError as exc:
        print(f"Нет {exc.name}. Нужны «pip install -e .[test]», «pip install playwright» и «python -m playwright install chromium».")
        return 2
    except (OSError, SyntaxError, ValueError) as exc:
        print(f"Не начать: {exc}")
        return 2
    print("\n".join(wrong) if wrong else "Инструмент открылся из меню, " + ("путь пройден до конца, " if args.walk else "") + "ошибок нет, страница помещается во все окна, кнопки не вылезают из блоков, рамка выбранного нигде не срезана.")
    if not (args.walk or args.show):
        print("Проверен только пустой экран. Чтобы пройти путь с файлом, дайте сценарий: --walk.")
    if args.shots:
        print(f"Снимки: {args.shots}. Посмотрите каждый: программа не видит, понятен ли экран.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
