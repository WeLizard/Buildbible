"""The page of future tools as a stranger goes through it: looks, picks, writes a wish, takes the message and the link away.

    python -m pytest tools/e2e/site_check.py -q -p no:cacheprovider

Needs Playwright alone. Pictures of the page go to ``BUILDBIBLE_SHOTS`` when it is set.
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_site  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")
WIDTHS = [*range(1600, 400, -60), 400, 360]
# Nothing hangs over the side of the page or of its box, and no button has lost a part of its words.
FLAWS = """() => { const out = [], wide = document.documentElement.scrollWidth - innerWidth;
  if (wide > 0) out.push(`the page is wider than the window by ${wide}`);
  for (const n of document.querySelectorAll('button, a, input, select, textarea, h1, h2')) {
    if (!n.checkVisibility({ visibilityProperty: true })) continue;
    const at = n.getBoundingClientRect(), box = n.closest('.st-card, .iw-board, .st-mine, .st-send, dialog') || document.body, inside = box.getBoundingClientRect();
    if (at.right > inside.right + 1 || at.left < inside.left - 1) out.push(`${n.className || n.tagName} «${n.textContent.trim().slice(0, 30)}» is out of its box`);
    if (n.matches('textarea') && !n.value && n.scrollHeight > n.clientHeight + 1) out.push(`the hint of a note is cut off: ${n.clientWidth} px wide`);
    if (n.matches('button, a') && n.scrollWidth > n.clientWidth + 1 && getComputedStyle(n).display !== 'inline') out.push(`«${n.textContent.trim().slice(0, 30)}» is cut off`);
  }
  return out; }"""

pytestmark = pytest.mark.timeout(120)
GITHUB = "https://api.github.com/repos/WeLizard/Buildbible/issues?"


def report(number, title, body="", days=0, by="maker", labels=("in work",), **more):
    """A report as GitHub gives it: opened three days before somebody last wrote in it ``days`` ago."""
    heard = datetime.now(timezone.utc) - timedelta(days=days)
    return {"number": number, "title": title, "body": body, "user": {"login": by}, "labels": [{"name": name} for name in labels],
            "html_url": f"https://github.com/WeLizard/Buildbible/issues/{number}", "created_at": (heard - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "updated_at": heard.strftime("%Y-%m-%dT%H:%M:%SZ"), **more}


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class Host(http.server.ThreadingHTTPServer):
    request_queue_size = 128   # five by default: a page of a hundred pictures is then refused some of its own files

    def handle_error(self, *args):   # a picture that is no longer needed is dropped by the browser half-way
        pass


@pytest.fixture(scope="module")
def place(tmp_path_factory):
    out = build_site.build(tmp_path_factory.mktemp("site") / "out")
    server = Host(("127.0.0.1", 0), functools.partial(Quiet, directory=str(out)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser, f"http://127.0.0.1:{server.server_port}/"
        browser.close()
    server.shutdown()


@pytest.fixture
def page(place):
    browser, base = place
    context = browser.new_context(viewport={"width": 1440, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
    page, wrong = context.new_page(), []
    page.on("pageerror", lambda e: wrong.append(str(e)))
    page.on("request", lambda r: wrong.append(f"asked outside: {r.url}") if not r.url.startswith((base, "data:", GITHUB)) else None)
    page.base, page.wrong, page.reports = base, wrong, []   # ``reports``: what GitHub answers, None — it does not
    page.route(f"{GITHUB}**", lambda route: route.abort() if page.reports is None
               else route.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"}, body=json.dumps(page.reports)))
    page.goto(base)
    expect(page.locator(".st-card").first).to_be_visible()
    yield page
    context.close()
    assert not wrong, wrong


def shot(page, name):
    if SHOTS:
        page.wait_for_timeout(400)
        page.screenshot(path=Path(SHOTS) / f"site-{name}.png")


def copied(page):
    return page.evaluate("() => navigator.clipboard.readText()").replace("\r\n", "\n")


def test_a_selection_becomes_a_message_and_a_link(page, place):
    first, second = page.locator(".st-card").nth(0), page.locator(".st-card").nth(4)
    names = [card.locator(".sb-ov-title").inner_text() for card in (first, second)]
    first.locator(".st-pick").click()
    second.locator(".st-open").click()
    sheet = page.locator("dialog.st-sheet")
    expect(sheet.locator("#st-title")).to_have_text(names[1])
    expect(sheet).not_to_contain_text("TASKS.md")
    expect(sheet).not_to_contain_text("Откуда взялось")
    sheet.locator(".st-pick").click()
    sheet.get_by_label("Как было бы удобно вам").fill("Из набросков & с 100% повтором #1\nвторая строка")
    sheet.get_by_role("button", name="Закрыть", exact=True).click()
    expect(page.locator(".st-tray")).to_contain_text("2 инструмента")
    expect(page).to_have_url(page.base)   # the sheet closes by a step back, and that is not done at once
    page.reload()   # the browser keeps it
    page.locator(".st-tray button").click()
    go = page.get_by_role("link", name="Открыть обсуждение на GitHub")
    asked = parse_qs(urlsplit(go.get_attribute("href")).query)
    assert urlsplit(go.get_attribute("href")).path.endswith("/discussions/new") and all(name in asked["body"][0] for name in names)
    assert "   > Из набросков & с 100% повтором #1\n   > вторая строка" in asked["body"][0]
    shot(page, "mine")
    page.get_by_role("button", name="Скопировать текст").click()
    expect(page.get_by_role("button", name="Скопировано")).to_be_visible()
    assert copied(page) == asked["body"][0]
    page.locator(".st-send-acts button").nth(1).click()
    link = copied(page)
    # Somebody else opens the link: sees the same and takes it.
    other = place[0].new_page()
    other.goto(page.base + "#" + link.split("#")[1])
    expect(other.locator(".st-given")).to_contain_text("2 инструмента")
    assert [n.inner_text() for n in other.locator(".st-card .sb-ov-title").all()] == names
    other.get_by_role("button", name="Добавить всё в мою подборку").click()
    expect(other.locator(".st-mine")).to_have_count(2)
    other.close()


def test_a_long_selection_is_copied_and_the_address_stays_short(page):
    page.evaluate("""async () => { const all = (await BBStubs.load()).stubs.map(s => s.id);
      localStorage.setItem('bb-future-tools/1', JSON.stringify({ picked: all.slice(0, 60), notes: { [all[0]]: 'слово '.repeat(200) } })); }""")
    page.reload()
    page.locator(".st-tray button").click()
    go = page.get_by_role("link", name="Открыть обсуждение на GitHub")
    assert len(go.get_attribute("href")) < 1500
    page.evaluate("() => document.querySelector('.st-link.is-primary').addEventListener('click', ev => ev.preventDefault())")
    go.click()
    page.wait_for_timeout(200)
    assert copied(page).count("\n   > ") == 1 and "60. [" in copied(page)
    page.get_by_role("button", name="Очистить").click()
    expect(page.locator(".st-mine")).to_have_count(0)
    page.get_by_role("button", name="Вернуть как было").click()
    expect(page.locator(".st-mine")).to_have_count(60)


def test_search_sections_and_the_way_back(page):
    whole = page.locator(".st-card").count()
    page.locator(".st-groups button").nth(2).click()
    part = page.locator(".st-card").count()
    assert 0 < part < whole and page.locator(".st-list section").count() == 1
    page.locator(".st-groups button").first.click()
    page.get_by_role("searchbox").fill("раскадровк")
    assert 0 < page.locator(".st-card").count() < whole
    page.get_by_role("searchbox").fill("ничегопохожего")
    expect(page.get_by_role("link", name="Предложить такой инструмент")).to_be_visible()
    page.get_by_role("searchbox").fill("")
    card = page.locator(".st-open").nth(3)
    one = card.get_attribute("data-open")
    card.click()
    expect(page.locator("dialog.st-sheet")).to_be_visible()
    assert page.url.endswith(f"#{one}")
    page.go_back()
    expect(page.locator("dialog.st-sheet")).to_have_count(0)
    page.go_forward()
    expect(page.locator("dialog.st-sheet")).to_be_visible()
    page.get_by_role("button", name="Дальше", exact=True).click()
    assert not page.url.endswith(f"#{one}")
    page.keyboard.press("Escape")
    expect(page.locator("dialog.st-sheet")).to_have_count(0)
    expect(page).to_have_url(page.base)
    page.goto(page.base + "#" + one)   # by a link from a chat
    page.reload()
    expect(page.locator("dialog.st-sheet")).to_be_visible()
    page.get_by_role("button", name="Задание агенту").click()
    expect(page.get_by_role("button", name="Скопировано")).to_be_visible()
    assert "MAKE_A_TOOL.md" in copied(page) and "Как он должен работать:" in copied(page)
    page.get_by_role("button", name="Закрыть", exact=True).click()


def test_a_narrow_window_has_a_way_down_to_the_sending(page):
    for n in range(5):
        page.locator(".st-pick").nth(n).click()
    page.set_viewport_size({"width": 400, "height": 860})
    page.locator(".st-tray button").click()
    go = page.get_by_role("link", name="Открыть обсуждение на GitHub")
    expect(go).not_to_be_in_viewport()
    page.get_by_role("button", name="К отправке").click()
    expect(go).to_be_in_viewport(ratio=1)
    expect(go).to_be_focused()
    shot(page, "send-400")
    page.set_viewport_size({"width": 1000, "height": 860})
    expect(page.locator(".st-tray")).to_be_hidden()


def test_a_thing_is_taken_seen_by_everybody_let_go_and_picked_up(page):
    card = page.locator(".st-card").first
    name, one = card.locator(".sb-ov-title").inner_text(), card.locator(".st-open").get_attribute("data-open")
    board = page.locator(".iw-board")
    expect(board).to_contain_text("Пока никто ничего не взял")
    expect(card.locator(".iw-line")).to_be_hidden()
    assert "good%20first%20issue" in board.get_by_role("link", name="Выбрать дело").get_attribute("href")   # for those who do not know what to take
    # The button leads to the form with the card in it; what the person sends there is what comes back to the page.
    take = card.get_by_role("link", name="Беру в работу")
    asked = parse_qs(urlsplit(take.get_attribute("href")).query)
    assert asked["template"] == ["take.yml"] and asked["title"] == [f"Беру: {name}"] and asked["what"][0].endswith(f"/Buildbible/#{one}")
    page.reports = [report(7, asked["title"][0], f"### Какое дело / What you are making\n\n{asked['what'][0]}"),
                    report(8, "Кнопка серая", labels=["bug"]), report(9, "Беру: правка", labels=[], pull_request={"url": "…"}),
                    report(10, "Беру: Сад и трава", "Своё, чего в списке нет", labels=[], by="agent-of-somebody")]
    page.context.route("https://github.com/**", lambda route: route.fulfill(status=200, content_type="text/html", body="form"))
    with page.context.expect_page() as form:
        take.click()
    form.value.close()
    page.evaluate("() => dispatchEvent(new Event('focus'))")   # the person comes back to the page
    expect(card.locator(".iw-line")).to_contain_text("Делает maker с")
    expect(card.get_by_role("link", name="Написать автору")).to_have_attribute("href", "https://github.com/WeLizard/Buildbible/issues/7")
    expect(board.locator("li")).to_have_count(2)
    expect(board).to_contain_text("Сад и трава")
    shot(page, "taken")
    board.get_by_role("button", name=name).click()
    sheet = page.locator("dialog.st-sheet")
    expect(sheet.locator(".iw-talk")).to_contain_text("закройте заявку, и дело снова свободно")
    shot(page, "taken-sheet")
    sheet.get_by_role("button", name="Задание агенту").click()
    expect(sheet.get_by_role("button", name="Скопировано")).to_be_visible()
    assert "это уже делают. Делает maker" in copied(page) and "issues/7" in copied(page)
    page.keyboard.press("Escape")
    expect(page).to_have_url(page.base)   # the sheet closes by a step back, and that is not done at once
    # Two weeks of silence: the next one may pick it up, and the report says after whom.
    page.reports = [report(7, f"Беру: {name}", days=15)]   # the card is known by its name too
    page.reload()
    expect(card.locator(".iw-line")).to_have_text("maker: без вестей 15 дней")
    again = parse_qs(urlsplit(card.get_by_role("link", name="Подхватить").get_attribute("href")).query)
    assert again["what"][0].endswith("Прежняя заявка: https://github.com/WeLizard/Buildbible/issues/7")
    page.reports.append(report(11, f"Беру: {name}", by="second"))
    page.reload()
    expect(card.locator(".iw-line")).to_contain_text("Делает second с")
    expect(board.locator("li")).to_have_count(1)   # the silent one no longer calls for somebody
    shot(page, "picked-up")
    page.reports = []   # closed
    page.reload()
    expect(board).to_contain_text("Пока никто ничего не взял")
    expect(card.get_by_role("link", name="Беру в работу")).to_be_visible()


def test_without_an_answer_of_github_the_page_is_the_same(page):
    page.reports = None
    page.reload()
    board = page.locator(".iw-board")
    expect(board).to_contain_text("GitHub не ответил")
    expect(page.locator(".st-card .iw-go")).to_have_count(0)
    page.reports = []
    board.get_by_role("button", name="Спросить ещё раз").click()
    expect(page.locator(".st-card .iw-go").first).to_be_visible()


@pytest.mark.parametrize("lost", ["words.js", "site.js", "stubs.json"])
def test_a_file_that_has_not_come_is_said_aloud(page, lost):
    page.route(f"**/{lost}*", lambda route: route.abort())
    page.reload()
    expect(page.get_by_role("alert")).to_contain_text("Карточки не открылись")
    expect(page.get_by_text("Читаю карточки")).to_be_hidden()
    page.wrong.clear()   # the other scripts stumble without the lost one: that is what is played here
    page.unroute(f"**/{lost}*")
    page.get_by_role("link", name="Откройте её ещё раз").click()
    expect(page.locator(".st-card").first).to_be_visible()


@pytest.mark.parametrize("font", ["", "Verdana, 'DejaVu Sans'"], ids=["own", "wide"])   # another system has wider letters
def test_nothing_is_cut_off_at_any_width(page, font):
    names = page.locator(".sb-ov-title")
    page.reports = [report(20 + n, f"Беру: {names.nth(n).inner_text()}", by="a-maker-with-quite-a-long-name-39-signs", days=16 if n == 2 else 1) for n in range(8)]
    page.reload()
    expect(page.locator(".iw-board li")).to_have_count(6)
    if font:
        page.add_style_tag(content=f":root {{ --font-text: {font} !important; --font-ui: {font} !important; }} * {{ font-family: {font} !important; }}")
    for n in (0, 1, 5):
        page.locator(".st-pick").nth(n).click()
    found = {}
    for where, go in (("all", None), ("sheet", ".st-open >> nth=2"), ("mine", '[data-view="mine"] >> nth=0')):
        page.set_viewport_size({"width": 1440, "height": 900})
        if go:
            page.locator(go).click()
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 860})
            flaws = page.evaluate(FLAWS)
            if flaws:
                found[f"{where} {width}"] = flaws[:3]
            if width in (1600, 1000, 820, 580, 400):
                shot(page, f"{'wide-' if font else ''}{where}-{width}")
        if where == "sheet":
            page.keyboard.press("Escape")
    assert not found, found
