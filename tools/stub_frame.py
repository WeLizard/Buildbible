"""Put drawings of future tools into the real frame of the Studio: its top, its menu with the tool in it, the bar of the tool.

    python tools/stub_frame.py FOLDER                     # every drawing FOLDER/<id>.jpg|png of a card -> web/stubs/<id>.webp and small/
    python tools/stub_frame.py FOLDER wardrobe icons --look OUT   # these only; OUT also gets them as they were photographed

A drawing shows only what is inside of a tool; who draws it does not know the frame and invents one. The frame is photographed from a
Studio that lives for these seconds in a temporary folder, with an empty project «Демо», so it is always the one of this version.
Needs Chromium of Playwright, like the checks of tools/e2e. ``FOLDER/tops.json`` — ``{"tops": {id: rows}}``: how much is cut off at the
top of a drawing that came with a frame of its own, in rows of a picture 1400 wide; ``[first, last]`` — what is left of it, when it is
empty below as well; ``null`` — the drawing is not put into the frame.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "e2e"), str(HERE.parent / "src")]

from stub_picture import make  # noqa: E402

from buildbible.onboarding import stubs  # noqa: E402

WIDTH = 1600
# Section of the menu and the sign of the row: by the group of the card, and for the cards that stand elsewhere.
GROUPS = {"Игры": ("Другое", "dice"), "Кино и видео": ("Звук и картинка", "film"), "Звук и музыка": ("Звук и картинка", "note"), "Персонажи и анимация": ("Персонажи", "walk"),
          "Материалы и графика": ("Звук и картинка", "material"), "Нейросети и данные": ("Другое", "stages"), "Тексты и документы": ("Другое", "letters"),
          "Программы и сервисы": ("Другое", "tools"), "Устройства, CAD и печать": ("Другое", "gear"), "Плагины": ("Другое", "layers")}
CARDS = {"textures": ("Модели и текстуры", "brush"), "tiles": ("Модели и текстуры", "bricks"), "shaders": ("Модели и текстуры", "curves"), "vfx": ("Мир и эффекты", "spark"), "wardrobe": ("Персонажи", "scissors"),
         "fonts": ("Звук и картинка", "letters"), "level-editor": ("Мир и эффекты", "map"), "npc-behavior": ("Мир и эффекты", "walk"),
         "game-audio": ("Звук и картинка", "speaker"), "sprites": ("Звук и картинка", "tiles"), "image-3d": ("Модели и текстуры", "make"), "mesh-check": ("Модели и текстуры", "check"), "cad-view": ("Модели и текстуры", "cube"),
         "live-character": ("Персонажи", "face"), "motion-library": ("Персонажи", "shelf"), "ui-editor": ("Звук и картинка", "cursor"),
         "code-motion": ("Звук и картинка", "keyframe"), "video-shots": ("Звук и картинка", "camera"), "hair": ("Персонажи", "scissors"), "people": ("Персонажи", "person"), "plants": ("Мир и эффекты", "tree"),
         "sketch-3d": ("Модели и текстуры", "make"), "posts": ("Звук и картинка", "send")}

DRESS = """({ title, section, icon, src }) => {
  for (const old of document.querySelectorAll('.is-drawn')) old.remove();
  for (const n of document.querySelectorAll('[data-was]')) { n.textContent = n.dataset.was; delete n.dataset.was; }
  for (const same of document.querySelectorAll('[data-away]')) { same.style.display = ''; delete same.dataset.away; }
  for (const row of document.querySelectorAll('#studio-nav .active')) row.classList.remove('active');
  const bar = document.querySelector('.tv-bar'), host = document.querySelector('.tv-host');
  bar.querySelector('.tv-title').textContent = title;
  for (const theirs of bar.querySelectorAll('.tv-modes, .tv-state')) theirs.remove();
  bar.className = 'tv-bar';   // it was folded to make room for what has just gone
  for (const inside of host.children) inside.style.display = 'none';
  host.append(Object.assign(new Image(), { className: 'is-drawn', src, style: 'display:block;width:100%;height:auto;flex:none' }));
  let row, after;
  if (section) {
    const all = [...document.querySelectorAll('#nav-daily details')];
    let box = all.find(d => d.querySelector('summary').firstChild.textContent.trim() === section);
    if (!box) {   // the menu shows a section when it has a tool; none of the Studio's own is in «Другое», the last one
      box = all.at(-1).cloneNode(true);
      box.classList.add('is-drawn');
      box.querySelector('summary').firstChild.textContent = section;
      for (const other of box.querySelectorAll('.nav-tool')) if (other !== box.lastElementChild) other.remove();
      all.at(-1).after(box);
      after = box.querySelector('summary');
      row = box.lastElementChild;
    } else {
      after = box.lastElementChild;
      row = after.cloneNode(true);
      for (const same of box.querySelectorAll('.nav-tool')) if (same.textContent.trim() === title) {   // a card may be about a tool that is there already
        same.style.display = 'none';
        same.dataset.away = '';
      }
    }
    box.open = true;
    const n = box.querySelector('.nav-tgroup-n'), rows = box.querySelectorAll('.nav-tool:not(.is-drawn, [data-away])').length + (row.parentElement ? 0 : 1);
    n.dataset.was = n.textContent;
    n.textContent = rows;
    row.querySelector('svg, .nav-tool-dot').replaceWith(window.BBIcons.icon(icon));
    row.querySelector('.nav-project-name').textContent = title;
    row.style.display = '';
    row.dataset.state = 'ready';
  } else {   // a part of the Studio itself stands among its own pages
    after = document.querySelector('.nav-item[data-view="feedback"]');
    row = after.cloneNode(false);
    row.removeAttribute('data-view');
    row.style.whiteSpace = 'normal';
    row.textContent = title;
  }
  row.classList.add('is-drawn', 'active');
  after.after(row);
  const nav = document.getElementById('studio-nav');
  nav.scrollTop = 0;
  nav.scrollTop = Math.max(0, row.getBoundingClientRect().bottom + 90 - nav.getBoundingClientRect().bottom);
  return host.querySelector('.is-drawn').decode();
}"""
# What the top of the Studio says of the computer: of a made-up one, the same on every picture.
COMPUTER = {"gpu_load": [{"name": "Видеокарта", "util_percent": 4}], "gpu": [{"name": "Видеокарта", "used_gb": 3, "total_gb": 16}],
            "memory": {"used_gb": 14, "total_gb": 32}, "disk": {"drive": "D:", "free_gb": 420, "total_gb": 1000}, "agents": []}
STANDS = """title => {
  const lit = [...document.querySelectorAll('#studio-nav .active')], bar = document.querySelector('.tv-bar');
  return bar.querySelector('.tv-title').textContent === title && !bar.querySelector('.tv-modes, .tv-state') && !!document.querySelector('.tv-host > .is-drawn') && lit.length === 1 && lit[0].classList.contains('is-drawn');
}"""


@contextmanager
def only_its_own():
    """The Studio with nothing but its own tools: what else is installed in this Python is nobody's business on a picture."""
    from importlib import metadata

    every = metadata.entry_points
    metadata.entry_points = lambda **which: () if which.get("group", "").startswith("buildbible.") else every(**which)
    try:
        yield
    finally:
        metadata.entry_points = every


def content(path: Path, rows):
    """The drawing without the frame that was invented for it."""
    from PIL import Image

    image = Image.open(path).convert("RGB")
    first, last = rows if isinstance(rows, list) else (rows or 0, None)
    one = image.width / 1400
    return image.crop((0, round(first * one), image.width, round(last * one) if last else image.height))


def for_the_list(inside):
    """The drawing on a field of 16:9: the list shows its pictures so, and would cut the right side off a wider one."""
    from PIL import Image, ImageStat

    high = max(inside.height, round(inside.width * 9 / 16))
    field, above = Image.new("RGB", (inside.width, high)), (high - inside.height) // 2
    for row, at, tall in ((0, 0, above), (inside.height - 1, above + inside.height, high - inside.height - above)):   # its own ground goes on
        if tall:
            field.paste(tuple(ImageStat.Stat(inside.crop((0, row, inside.width, row + 1))).median), (0, at, inside.width, at + tall))
    field.paste(inside, (0, above))
    return field


def shoot(cards: list, folder: Path, look: Path) -> None:
    from playwright.sync_api import sync_playwright
    from studio_nav import open_project
    from studio_stand import owner_page, running

    tops = json.loads((folder / "tops.json").read_text(encoding="utf-8"))["tops"] if (folder / "tops.json").exists() else {}
    look.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp, only_its_own(), sync_playwright() as pw:
        home, browser = Path(tmp), pw.chromium.launch()
        (home / "Демо").mkdir()
        with running(home) as studio, owner_page(browser, studio, home / "Демо", home / "companion", {"readme.md": "# Демо\n".encode()}) as (page, project):
            page.route("**/api/machine/status", lambda route: route.fulfill(json={**route.fetch().json(), **COMPUTER}))
            page.set_viewport_size({"width": WIDTH, "height": 900})
            open_project(page, project)
            page.locator("#nav-daily .nav-tool", has_text="Просмотр и оценка").first.click()
            page.locator(".tv-host iframe").first.wait_for()
            page.locator(".mb-disk", has_text=str(COMPUTER["disk"]["free_gb"])).wait_for(timeout=60_000)
            page.add_style_tag(content="#studio-nav .nav-badge, #studio-nav [data-view=start] { display: none !important; }")   # what waits on this computer
            page.mouse.move(0, 0)   # no row of the menu stands lit under it
            for card, drawing in cards:
                name = drawing.stem
                if name in tops and tops[name] is None:
                    print(*make(drawing, name), sep="\n")
                    continue
                inside, data = content(drawing, tops.get(name)), io.BytesIO()
                inside.resize((WIDTH, round(inside.height * WIDTH / inside.width))).save(data, "PNG")
                section, icon = CARDS.get(card["id"]) or GROUPS.get(card["group"], (None, None))
                wide, around = page.evaluate("() => { const b = document.querySelector('.tv-host').getBoundingClientRect(); return [b.width, innerHeight - b.height]; }")
                page.set_viewport_size({"width": WIDTH, "height": round(around + wide * inside.height / inside.width)})
                what = {"title": card["title"], "section": section, "icon": icon, "src": "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()}
                for _ in range(5):   # the Studio paints its menu anew now and then
                    page.evaluate(DRESS, what)
                    page.screenshot(path=look / f"{name}.png", animations="disabled")   # a row that was lit before is not caught fading
                    if page.evaluate(STANDS, card["title"]):
                        break
                else:
                    raise RuntimeError(f"{name}: the Studio does not keep the name of the tool in its menu and bar")
                for_the_list(inside).save(look / f"{name}-small.png")
                for made in make(look / f"{name}.png", name, small=look / f"{name}-small.png"):
                    print(f"{made}  {made.stat().st_size // 1000} KB")
            page.unroute_all(behavior="ignoreErrors")   # an answer about the computer on its way would stop the browser from closing
        browser.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("names", nargs="*", help="names of the drawings without the ending; all of them if none is named")
    parser.add_argument("--look", type=Path, help="a folder for the photographs before they are squeezed")
    args = parser.parse_args(argv)
    # The picture of a card is named by its id, another one by the card that carries it.
    cards = {p["file"][:-5]: s for s in stubs.load()["stubs"] for p in s.get("pictures", [])}
    cards.update({s["id"]: s for s in stubs.load()["stubs"]})
    drawings = {p.stem: p for p in sorted(args.folder.iterdir()) if p.suffix in (".jpg", ".png")}
    names = args.names or list(drawings)
    if lost := [n for n in names if n not in drawings or n not in cards]:
        parser.error("no drawing or no card: " + ", ".join(lost))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        shoot([(cards[n], drawings[n]) for n in names], args.folder, args.look or Path(tmp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
