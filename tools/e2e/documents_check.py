"""«Документы» (V-178) in real Chromium over a real Studio with a throwaway project: a Markdown file reads as a page wherever it is opened, its links lead to
the very place and back, the tables fit a phone, and what is written inside stays a text: nothing of it runs and no file of the project changes.

    python -m pytest tools/e2e/documents_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / part) for part in ("src", "tests")]

from dossier_project import describe  # noqa: E402
from studio_nav import open_project, open_tab  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")  # a folder: the page is also photographed at every size
PLAN, BASE = "docs/story/PLAN.md", "docs/comedy/BASE.md"

PLAN_TEXT = """---
status: draft
---
# План кампании

Правила смешного — в [проверке шутки](../comedy/BASE.md#проверка-шутки), приём — [по метке](../comedy/BASE.md#gag-7).

## Главы

| Глава | Место | Кто мешает | Чем кончится | Сколько |
|---|---|---|---|---|
| Первая | Кухня и кладовая | Сосед с длинной лестницей | Всё падает, и никто не виноват | 25 минут |
| Вторая | Гараж | Собака | Дверь закрывается сама | 10 минут |

## Что готово

- [x] Первая глава
- [ ] Вторая глава

{filler}

## Куда дальше

Пропавшее место: [старая ссылка](../comedy/BASE.md#нет-такого). Папка: [главы](chapters/). Числа: [таблица](../data/plan.json).
Нет файла: [удалённый](gone.md). Папка с точкой: [версия](../v1.2/). Файл без точки: [лицензия](../../LICENSE).
Конец плана ведёт [к проверке](../comedy/BASE.md#проверка-шутки).
"""

BASE_TEXT = """# Как строится смешное

## Опасные места

Текст <script>window.__ran = 'script'</script> после скрипта.

<img src="x" onerror="window.__ran = 'img'">

<iframe srcdoc="<script>parent.__ran = 'iframe'</script>"></iframe>

<svg onload="window.__ran = 'svg'"><a xlink:href="javascript:window.__ran = 1">знак</a></svg>

[Кнопка](javascript:window.__ran='link') и [данные](data:text/html,<script>1</script>), картинка ![снаружи](https://outside.example/pic.png).

## Приёмы

{filler}

<a id="gag-7"></a>

Седьмой приём стоит под своей меткой.

{filler}

## Проверка шутки

Понятно без звука.

## Источники

{filler}
"""
FILLER = "\n\n".join(f"Абзац {i}. " + "Герой идёт по дому и не замечает, что за ним уже идут. " * 4 for i in range(12))

FILES = {
    PLAN: PLAN_TEXT.replace("{filler}", FILLER).encode(), BASE: BASE_TEXT.replace("{filler}", FILLER).encode(),
    "docs/story/chapters/CH01.md": "# Глава первая\n\n## Кратко\n\nВсё начинается на кухне. [План](../PLAN.md#главы)\n".encode(),
    "docs/env/SOURCES.md": "# Откуда взяты вещи\n\nСписок.\n".encode(), "docs/data/plan.json": b'{"levels": 2}',
    "docs/v1.2/NOTES.md": "# Заметки к версии\n".encode(), "LICENSE": "Можно всё.\n".encode(),
    "env/pyvenv.cfg": b"home = /usr\n", "env/lib/README.md": b"# Library of someone else\n",
}


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        chromium = pw.chromium.launch()
        yield chromium
        chromium.close()


class Stand:
    def __init__(self, base, page, project):
        self.base, self.page, self.project = base, page, project
        self.written = {}   # what the owner has saved himself: path → text
        self.sheet = page.locator(".bk-sheet")
        self.shelves = page.locator(".bk-shelves")

    def open(self, path, anchor=""):
        self.page.goto(f"{self.base}/?project={self.project}&tab=docs&doc={quote(path)}" + (f"&at={quote(anchor)}" if anchor else ""))
        self.reads(path)

    def reads(self, path):
        expect(self.sheet.locator(".bk-path")).to_have_text(path)
        expect(self.sheet.locator(".md")).to_be_visible()

    def shown(self, css):
        """The one of the two buttons that this width shows: in the head of the page or in the bar over it."""
        return self.page.locator(f".bk-main {css}").filter(visible=True)

    def stands_on_top(self, words):
        """The place is on the screen right under what stays over the page, or the page is at its end and goes no higher."""
        self.page.wait_for_function("""words => {
          const node = [...document.querySelectorAll('.bk-sheet .md :is(h1, h2, h3, p)')].find(n => n.textContent.startsWith(words));
          const over = [...document.querySelectorAll('.bk-bar, .bk-head')].filter(n => n.getClientRects().length && getComputedStyle(n).position === 'sticky').map(n => n.getBoundingClientRect().bottom);
          const gap = node.getBoundingClientRect().top - Math.max(0, ...over);
          let box = node.parentElement;
          while (box && !(box.scrollHeight > box.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
          box = box || document.scrollingElement;
          const end = box.scrollTop + box.clientHeight >= box.scrollHeight - 2;
          return gap >= 0 && (gap < 40 || (end && node.getBoundingClientRect().bottom < innerHeight)); }""", arg=words)

    def place_of(self, link):
        """Where the link stands once the page is at rest: what is above it may still be coming."""
        return link.evaluate("""async n => {
          let was = NaN, calm = 0;
          for (let k = 0; k < 60 && calm < 5; k++) { const now = n.getBoundingClientRect().top; calm = now === was ? calm + 1 : 0; was = now; await new Promise(done => setTimeout(done, 50)); }
          return was; }""")

    def shot(self, name):
        if SHOTS:
            Path(SHOTS).mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=Path(SHOTS) / f"{name}.png")


@pytest.fixture
def stand(browser, tmp_path):
    product, outside = tmp_path / "game", []
    with running(tmp_path) as studio, owner_page(browser, studio, product, tmp_path / "bb", FILES) as (page, project):
        page.on("request", lambda r: outside.append(r.url) if urlsplit(r.url).scheme.startswith("http") and not r.url.startswith(studio[1]) else None)
        page.set_default_timeout(12000)
        made = Stand(studio[1], page, project)
        yield made
        assert page.evaluate("() => window.__ran") is None, "a script written inside a document has run"
    assert not [url for url in outside if "outside.example" in url], "a document has called another site by itself"
    now = {p.relative_to(product).as_posix(): p.read_bytes() for p in product.rglob("*") if p.is_file()}
    assert now == {**FILES, **made.written}, "reading changes no file of the project"


def test_a_document_reads_as_a_page_and_is_found_on_its_shelf(stand):
    open_project(stand.page, stand.project)
    open_tab(stand.page, "docs")
    # the shelves are named with ordinary words; a folder «env» of documents is there, an installed environment is not
    for shelf in ("Сюжет", "Окружение и источники"):
        expect(stand.shelves.locator("summary").filter(has_text=shelf)).to_have_count(1)
    expect(stand.shelves).not_to_contain_text("Library of someone else")
    shelf = stand.shelves.locator("details").filter(has=stand.page.locator("summary", has_text="Сюжет"))
    if shelf.get_attribute("open") is None:
        shelf.locator("summary").click()
    shelf.get_by_role("button", name="План кампании").click()
    stand.reads(PLAN)
    text = stand.sheet.locator(".md")
    expect(text.locator("h1")).to_contain_text("План кампании")
    expect(text.locator("th")).to_have_text(["Глава", "Место", "Кто мешает", "Чем кончится", "Сколько"])
    expect(text.locator(".md-box")).to_have_count(2)
    assert not re.search(r"^#+ |\|---|\]\(", text.inner_text(), re.M), "no sign of the markup is left on the page"
    # the contents lead to a place
    stand.shown(".bk-toc summary").click()
    stand.shown(".bk-toc-list").get_by_role("button", name="Куда дальше").click()
    stand.stands_on_top("Куда дальше")
    # what was read is one click away
    stand.page.get_by_role("button", name="Недавние").click()
    expect(stand.shelves.get_by_role("button", name="План кампании")).to_have_count(2)   # read by him, and written lately
    # and a word finds a document
    stand.page.get_by_label("Найти в документах").fill("седьмой приём")
    expect(stand.shelves).to_contain_text("Нашлось: 1")
    stand.shelves.get_by_role("button", name="Как строится смешное").click()
    stand.reads(BASE)


@pytest.mark.parametrize("width", [1920, 1440, 390, 360, 320])
def test_a_link_leads_to_the_very_place_and_back(stand, width):
    page = stand.page
    page.set_viewport_size({"width": width, "height": 850})
    stand.open(PLAN)
    link = stand.sheet.get_by_role("link", name="к проверке", exact=True)
    link.scroll_into_view_if_needed()
    was = stand.place_of(link)
    link.click()
    stand.reads(BASE)
    stand.stands_on_top("Проверка шутки")
    stand.shot(f"place-{width}")
    cut = page.evaluate("() => [...document.querySelectorAll('.bk-bar > *, .bk-bar .bk-back-t')].filter(n => n.getClientRects().length && n.scrollWidth > n.clientWidth + 1).map(n => n.textContent)")
    assert not cut and page.evaluate("() => { const b = document.querySelector('.bk-bar'); return b.scrollWidth <= b.clientWidth + 1; }"), f"the buttons over the page are cut: {cut}"
    stand.shown(".bk-back").click()
    stand.reads(PLAN)
    page.wait_for_function("was => Math.abs([...document.querySelectorAll('.bk-sheet .md a')].pop().getBoundingClientRect().top - was) < 8", arg=was)
    expect(stand.shown(".bk-back")).to_have_count(0)
    # a mark of the text itself; the button of the browser goes the same way back
    stand.sheet.get_by_role("link", name="по метке").click()
    stand.reads(BASE)
    stand.stands_on_top("Седьмой приём")
    page.go_back()
    stand.reads(PLAN)
    # a place that is gone is said, a file that is no document and a folder open in the window of files
    stand.sheet.get_by_role("link", name="старая ссылка").click()
    stand.reads(BASE)
    expect(stand.sheet.locator(".bk-lost")).to_contain_text("нет-такого")
    stand.shown(".bk-back").click()
    stand.reads(PLAN)
    stand.sheet.get_by_role("link", name="таблица").click()
    expect(page.locator(".vw-text")).to_contain_text('"levels": 2')
    page.keyboard.press("Escape")
    for folder, inside in (("главы", "CH01.md"), ("версия", "NOTES.md")):
        stand.sheet.get_by_role("link", name=folder).click()
        expect(page.locator(".vw-list").get_by_text(inside)).to_be_visible()   # on a phone the list lies over the file
        page.keyboard.press("Escape")
    stand.sheet.get_by_role("link", name="лицензия").click()
    expect(page.locator(".vw-head-name")).to_contain_text("LICENSE")   # a file, not a folder of this name
    page.keyboard.press("Escape")
    # a document that is gone: it is said, and the way back is there
    stand.sheet.get_by_role("link", name="удалённый").click()
    expect(stand.sheet.locator(".bk-bad")).to_be_visible()
    stand.shown(".bk-back").click()
    stand.reads(PLAN)


def test_a_link_opens_in_a_tab_of_its_own(stand):
    stand.open(PLAN)
    with stand.page.context.expect_page() as made:
        stand.sheet.get_by_role("link", name="проверке шутки").click(modifiers=["ControlOrMeta"])
    other = Stand(stand.base, made.value, stand.project)
    other.reads(BASE)
    other.stands_on_top("Проверка шутки")
    stand.reads(PLAN)


def test_the_address_leads_there_after_signing_in_and_a_reload_stays(stand, browser):
    where = f"{stand.base}/?project={stand.project}&tab=docs&doc={quote(BASE)}&at=gag-7"
    stranger = browser.new_context()
    page = stranger.new_page()
    page.goto(where)
    page.wait_for_load_state("networkidle")
    assert "doc=" in page.url and "gag-7" in page.url, "signing in reloads the Studio: the address must still be there"
    assert page.locator(".bk-sheet .md").count() == 0
    stranger.close()
    stand.page.goto(where)
    stand.reads(BASE)
    stand.stands_on_top("Седьмой приём")
    stand.page.wait_for_function("() => !location.search")
    stand.page.reload()
    stand.reads(BASE)


def test_leaving_while_a_text_is_saved_keeps_the_other_draft(stand):
    page, held = stand.page, []
    stand.open(BASE)
    stand.sheet.get_by_role("button", name="Править", exact=True).first.click()
    area = stand.sheet.locator("textarea.bk-whole")
    area.fill("# Черновик базы\n")
    page.wait_for_timeout(500)   # the draft is put aside by itself
    stand.open(PLAN)
    stand.sheet.get_by_role("button", name="Править", exact=True).first.click()
    stand.written[PLAN] = "# План короче\n".encode()
    area.fill("# План короче\n")
    page.route("**/documents/page", lambda r: held.append(r) if r.request.method == "PUT" else r.continue_())
    stand.sheet.get_by_role("button", name="Сохранить").click()
    page.wait_for_timeout(200)
    page.evaluate("p => window.BBBook.open(p, 'product', 'docs/comedy/BASE.md')", stand.project)
    stand.reads(BASE)
    with page.expect_response(lambda r: r.request.method == "PUT"):
        held[0].continue_()
    page.wait_for_timeout(300)
    stand.reads(BASE)   # the answer does not take him back
    stand.sheet.get_by_role("button", name="Продолжить правку").click()
    expect(area).to_have_value("# Черновик базы\n")
    page.once("dialog", lambda d: d.accept())
    stand.sheet.get_by_role("button", name="Отмена").click()
    stand.open(PLAN)
    expect(stand.sheet.locator("h1")).to_contain_text("План короче")
    expect(stand.sheet.get_by_role("button", name="Продолжить правку")).to_have_count(0)


def test_a_part_of_a_document_opens_the_whole_at_the_place(stand, tmp_path):
    page = stand.page
    describe(tmp_path / "bb")   # a project with a way has «Вещи» and «Производство»
    # a card shows a piece of its file: a link to a place outside the piece leads into the file
    stand.open(PLAN)
    asked = page.evaluate("""() => { const got = [], card = window.BBMarkdown.render('[там](A.md#d-5) [весь](A.md) [тут](#d-7)', { path: 'docs/A.md', open: (...to) => got.push(to) }).node;
      document.body.append(card); card.querySelectorAll('a').forEach(a => a.click()); card.remove(); return got; }""")
    assert asked == [["docs/A.md", "d-5"], ["docs/A.md", ""], ["docs/A.md", "d-7"]]
    # the same page in the card of «Производство»
    open_tab(page, "conveyor")
    page.get_by_role("button", name="Все файлы", exact=True).click()
    panel = page.locator('.pj-panel[data-panel="workspace"]')
    panel.get_by_label("Найти файл").fill("PLAN.md")
    panel.get_by_text("PLAN.md", exact=True).first.click()
    card = panel.locator(".ws-page .md")
    expect(card.locator("h1")).to_have_text("План кампании")
    card.get_by_role("link", name="к проверке", exact=True).click()
    stand.reads(BASE)
    stand.stands_on_top("Проверка шутки")


def test_the_page_and_its_tables_fit_every_window(stand):
    page = stand.page
    stand.open(PLAN)
    for width, height in [*SIZES, (390, 844), (320, 640)]:
        page.set_viewport_size({"width": width, "height": height})
        table = stand.sheet.locator(".md-table")
        table.scroll_into_view_if_needed()
        wide, over = page.evaluate("() => { const t = document.querySelector('.bk-sheet .md-table'); return [document.documentElement.scrollWidth - innerWidth, t.scrollWidth - t.clientWidth]; }")
        assert wide <= 0 and over <= 0, f"{width}: the page is wider by {wide}, the table by {over}"
        assert not edge_flaws(page), width
        stand.shot(f"table-{width}")
    # on a phone a row is a card, and every value says its column
    said = stand.sheet.locator("td").nth(2).evaluate("n => getComputedStyle(n, '::before').content")
    assert "Кто мешает" in said


def test_what_is_written_inside_stays_a_text(stand):
    page = stand.page
    stand.open(BASE)
    expect(stand.sheet.locator(".md")).to_contain_text("window.__ran = 'script'")
    stand.sheet.get_by_text("Кнопка", exact=True).click()   # a link to a script is a word: pressing it does nothing
    page.evaluate("p => window.BBViewer.open({ projectId: p, root: 'product', path: 'docs/comedy/BASE.md' })", stand.project)
    expect(page.locator(".vw-page .md")).to_contain_text("window.__ran = 'script'")
    for where in (".bk-sheet .md", ".vw-page .md"):
        text = page.locator(where)
        expect(text.locator("script, iframe, svg, object, embed, style, form")).to_have_count(0)
        bad = text.evaluate("""n => [...n.querySelectorAll('*')].flatMap(x => [...x.attributes].filter(a => /^on/i.test(a.name)
          || (a.name !== 'title' && /^\\s*(javascript|data):/i.test(a.value))).map(a => `${x.outerHTML} ${a.name}`))""")
        assert not bad, bad


def test_the_window_of_files_shows_the_same_page(stand):
    page = stand.page
    stand.open(PLAN)
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 850})
        page.evaluate("p => window.BBViewer.open({ projectId: p, root: 'product', path: 'docs/story/chapters/CH01.md' })", stand.project)
        window = page.locator(".vw-page")
        expect(window.locator("h1")).to_have_text("Глава первая")
        window.get_by_role("link", name="План").click()
        expect(window.locator("h1")).to_have_text("План кампании")
        expect(window.locator("h2", has_text="Главы")).to_be_in_viewport()
        page.locator(".vw-back").click()
        expect(window.locator("h1")).to_have_text("Глава первая")
        expect(page.locator(".vw-back")).to_have_count(0)
        window.get_by_role("link", name="План").click()
        expect(window.locator("h1")).to_have_text("План кампании")
        stand.shot(f"window-{width}")
        page.get_by_role("button", name="Как в файле").click()
        expect(page.locator(".vw-text")).to_contain_text("## Главы")
        expect(window).to_be_hidden()
        page.get_by_role("button", name="Открыть в документах").click()
        stand.reads(PLAN)
        expect(page.locator(".vw-page")).to_have_count(0)


def test_the_window_shows_the_file_opened_last(stand):
    page, held = stand.page, []
    stand.open(PLAN)
    page.route("**/file?*BASE.md*", lambda r: held.append(r))
    show = "([p, path]) => { window.BBViewer.open({ projectId: p, root: 'product', path }); }"
    page.evaluate(show, [stand.project, PLAN])
    expect(page.locator(".vw-page h1")).to_have_text("План кампании")
    page.evaluate(show, [stand.project, BASE])
    page.wait_for_timeout(600)
    page.evaluate(show, [stand.project, "docs/story/chapters/CH01.md"])
    expect(page.locator(".vw-page h1")).to_have_text("Глава первая")
    assert held
    held[0].continue_()
    page.wait_for_timeout(600)
    expect(page.locator(".vw-page h1")).to_have_text("Глава первая")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
