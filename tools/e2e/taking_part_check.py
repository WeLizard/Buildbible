"""Somebody else's tool and a report about BuildBible in real Chromium over a real Studio: a person adds the folder of the example
tool with a button, moves subtitles with it and keeps the file; then writes what went wrong, sees the text without anything
personal and gets the address of the form. Nothing is sent: the form is never opened here.

    python -m pytest tools/e2e/taking_part_check.py -q -p no:cacheprovider

BUILDBIBLE_SHOTS — a folder: every stage is also photographed there.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from buildbible.onboarding import reporting  # noqa: E402
from studio_stand import SIZES, edge_flaws, owner_page, running  # noqa: E402

EXAMPLE = ROOT / "examples" / "subtitle-shift"
sys.path.insert(0, str(ROOT / "tools"))

from try_tool import walk_of  # noqa: E402

SHOTS = os.environ.get("BUILDBIBLE_SHOTS")
SIDEWAYS = "n => n.scrollWidth - n.clientWidth"
SRT = (EXAMPLE / "tests" / "samples" / "ep1.srt").read_text(encoding="utf-8")

pytestmark = pytest.mark.timeout(600)
expect.set_options(timeout=10_000)


@pytest.fixture(scope="module")
def stand(tmp_path_factory):
    here = tmp_path_factory.mktemp("part")
    # The folder a person was given lies anywhere on the disk, not among the sources of BuildBible.
    given = here / "given" / "subtitle-shift"
    shutil.copytree(EXAMPLE, given, ignore=shutil.ignore_patterns("__pycache__"))
    with sync_playwright() as p:
        browser = p.chromium.launch()
        with running(here / "state") as studio, owner_page(browser, studio, here / "Secret Film", here / "companion", {"video/ep1.srt": SRT.encode(), "video/Старая серия.srt": SRT.encode("cp1251")}) as (page, project):
            page.set_default_timeout(10_000)
            yield page, f"{studio[1]}/?project={project}&tab=tools", given, here
        browser.close()


def shot(page, name):
    if SHOTS:
        page.wait_for_timeout(300)
        page.screenshot(path=Path(SHOTS) / f"part-{name}.png")


def walk_sizes(page, name, box):
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(250)
        shot(page, f"{name}-{width}")
        assert box.evaluate(SIDEWAYS) <= 1, f"{name}: wider than its place at {width}"
        assert not edge_flaws(page), f"{name} at {width}"
    page.set_viewport_size({"width": 1440, "height": 900})


def pick_folder(page, folder: Path):
    """Through the window of folders by hand. A temporary folder of tests may be past what the window shows of a drive: it opens beside it."""
    page.evaluate("""start => { const own = window.BBFolderPicker.pick; window.BBFolderPicker.pick = () => { window.BBFolderPicker.pick = own; return own(start); }; }""", str(folder.parent))
    page.locator('dialog.tp-dialog [data-act="add-folder"]').click()
    picker = page.locator(".fp")
    picker.locator(".fp-open", has=page.get_by_text(folder.name, exact=True)).click()
    expect(picker.locator(".fp-crumb.here")).to_have_text(folder.name)
    picker.get_by_role("button", name="Выбрать эту папку").click()


def test_a_tool_from_a_folder_is_added_and_does_its_work(stand):
    page, tools, given, _here = stand
    page.goto(tools)
    page.locator('[data-act="own-tools"]').click()
    window = page.locator("dialog.tp-dialog")
    expect(window).to_contain_text("Пока ни одной папки")
    expect(window.locator("a")).to_have_attribute("href", re.compile(r"^https://.+/docs/MAKE_A_TOOL\.md$"))
    # A folder without a tool is refused in words, and nothing is added.
    pick_folder(page, given.parent)
    expect(window.locator(".tg-says")).to_contain_text("В этой папке нет инструмента")
    expect(window.locator(".tp-folder")).to_have_count(0)
    pick_folder(page, given)
    expect(window.locator(".tg-says")).to_have_text("Готово: «Сдвиг субтитров» в меню.")
    expect(window.locator(".tp-folder")).to_have_count(1)
    walk_sizes(page, "folders", window)
    window.locator(".tp-tool").click()
    tool = page.frame_locator(".tv-shop-frame")
    walk_of(EXAMPLE / "tests" / "walk.py")(page, tool, lambda name: shot(page, f"tool-{name}"))
    for width, height in SIZES:
        page.set_viewport_size({"width": width, "height": height})
        shot(page, f"tool-{width}")
        assert tool.locator("html").evaluate(SIDEWAYS) <= 1, width
        assert not edge_flaws(page), width
    page.set_viewport_size({"width": 1440, "height": 900})
    # Letters that had to be guessed are not guessed in silence, and a file is taken away under the name the page shows.
    expect(tool.locator(".ss-letters")).to_have_count(0)
    tool.get_by_role("button", name="Заменить файл").click()
    tool.get_by_text("Старая серия.srt").first.click()
    expect(tool.locator(".ss-letters")).to_contain_text("прочитан как Windows")
    expect(tool.locator(".ss-cue p").first).to_have_text("Привет.")
    shot(page, "tool-letters")
    tool.get_by_role("button", name="Сделать файл").click()
    expect(tool.locator(".ss-made")).to_contain_text("Готово: Старая серия.srt", timeout=60_000)
    with page.expect_download() as got:
        tool.get_by_role("link", name="Скачать").click()
    assert got.value.suggested_filename == "Старая серия.srt"


def test_the_checker_of_a_tool_walks_it_and_names_the_line_where_a_walk_stopped(tmp_path):
    """The command an author of a tool is given, as he runs it: with the example's own walk and with one that cannot be walked."""
    lost = tmp_path / "lost.py"
    lost.write_text("def walk(page, tool, shot):\n    tool.get_by_role('button', name='Такой кнопки нет').click(timeout=500)\n", encoding="utf-8")
    runs = []
    for script, name in ((EXAMPLE / "tests" / "walk.py", "good"), (lost, "lost")):
        command = [sys.executable, str(ROOT / "tools" / "try_tool.py"), str(EXAMPLE), "--files", str(EXAMPLE / "tests" / "samples"), "--walk", str(script), "--shots", str(tmp_path / name)]
        runs.append(subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}))
    good, stopped = ((run.communicate(timeout=300)[0].decode("utf-8", "replace"), run.returncode) for run in runs)
    assert good[1] == 0 and "путь пройден до конца" in good[0], good[0]
    assert {p.name for p in (tmp_path / "good").glob("*.png")} >= {"subtitle-shift-400.png", "subtitle-shift-kept.png", "subtitle-shift-work-400.png"}
    assert stopped[1] == 1 and "lost.py, строка 2" in stopped[0] and "Такой кнопки нет" in stopped[0], stopped[0]
    assert (tmp_path / "lost" / "subtitle-shift-stopped.png").is_file()


def test_a_folder_taken_off_the_list_leaves_the_menu_and_stays_on_the_disk(stand):
    page, tools, given, _here = stand
    row = page.locator("#nav-daily .nav-tool", has_text="Сдвиг субтитров")
    expect(row).to_have_count(1)
    page.goto(tools)
    page.locator('[data-act="own-tools"]').click()
    window = page.locator("dialog.tp-dialog")
    window.get_by_role("button", name=re.compile("Убрать из списка")).click()
    expect(window).to_contain_text("Пока ни одной папки")
    expect(window.locator(".tg-says")).to_contain_text("файлы на месте")
    expect(row).to_have_count(0)
    assert (given / "pyproject.toml").is_file()
    window.get_by_role("button", name="Закрыть").click()


def test_a_report_loses_what_is_personal_and_waits_for_the_person(stand):
    page, _tools, _given, here = stand
    asked = []
    page.on("request", lambda r: asked.append(r.url))
    page.locator("#nav-report").click()
    window = page.locator("dialog.tp-dialog")
    go = window.locator(".tp-go")
    expect(window.locator(".tp-kinds button")).to_have_count(len(reporting.community()["kinds"]))
    expect(go).not_to_have_attribute("href", re.compile("."))   # nothing said yet: nothing to open
    window.locator('[data-field="what"]').fill("Кнопка осталась серой")
    expect(window.locator(".tp-text")).to_contain_text("Кнопка осталась серой")
    expect(window).not_to_contain_text("null")   # nothing to take out: no word about it, and no trace of an empty place
    expect(window.locator(".tp-taken, .tp-key")).to_have_count(0)
    window.locator('[data-field="what"]').fill(f"Открыла «Secret Film», файл {here / 'Secret Film' / 'video' / 'ep 1.srt'}, и кнопка осталась серой")
    window.locator('[data-field="steps"]').fill("1. Открыть инструмент\n2. Войти с token=abcd1234efgh, почта me@example.com")
    text = window.locator(".tp-text")
    expect(text).to_contain_text("кнопка осталась серой")
    expect(text).to_contain_text("BuildBible")
    expect(window.locator(".tp-taken")).to_contain_text("название проекта")
    expect(window.locator(".tp-key")).to_contain_text("замените его там, где он выдан")
    expect(go).to_have_attribute("href", re.compile("^https://"))
    for secret in ("Secret Film", str(here), "abcd1234efgh", "me@example.com", Path.home().name + "\\"):
        assert secret not in text.inner_text() and secret not in go.get_attribute("href"), secret
    link = urlsplit(go.get_attribute("href"))
    query = parse_qs(link.query)
    assert f"{link.scheme}://{link.netloc}{link.path}" == reporting.community()["repository"] + "/issues/new"
    assert query["template"] == ["bug.yml"] and "серой" in query["what"][0] and "Войти" in query["steps"][0] and "BuildBible" in query["system"][0]
    walk_sizes(page, "report", window)
    kinds = window.locator(".tp-kinds button")
    assert min(kinds.nth(i).bounding_box()["height"] for i in range(kinds.count())) >= 34   # a row of buttons once shrank to a line nobody could press
    # Another kind asks its own questions; a stray Esc loses nothing.
    window.locator('[data-kind="tool"]').click()
    expect(window.locator('[data-field="files"]')).to_be_visible()
    expect(go).not_to_have_attribute("href", re.compile("."))
    window.locator('[data-kind="bug"]').click()
    page.keyboard.press("Escape")
    expect(window).to_have_count(0)
    page.locator("#nav-report").click()
    expect(window.locator('[data-field="what"]')).to_have_value(re.compile("серой"))
    window.get_by_role("button", name="Закрыть").click()
    outside = [url for url in asked if not url.startswith(("http://127.0.0.1", "data:", "blob:"))]
    assert not outside, outside


NEXT_PRESS = """project => {
  const tool = document.querySelector('.tv-shop-frame'), lost = [];
  const ways = {
    'own tools': () => window.BBOwnTools.open(),
    'a report': () => document.getElementById('nav-report').click(),
    'the memo': () => window.BBToolGuide.open({ title: 'Инструмент', project, projectName: 'film', tool: 'review-board' }),
    'an errand': () => window.dispatchEvent(new MessageEvent('message', { origin: location.origin, source: tool.contentWindow,
      data: { type: 'bb-ask-agent', note: 'Сделай ещё раз', project } })),
    'files into a card': () => { window.BBPackages.save({ projectId: project }); },
  };
  for (const [name, open] of Object.entries(ways)) {
    open();
    const first = document.querySelector('dialog[open]');
    if (!first) { lost.push(`${name}: nothing opened`); continue; }
    first.close();
    open();
    open();   // a double press still opens one
    const now = document.querySelectorAll('dialog[open]');
    if (now.length !== 1) lost.push(`${name}: ${now.length} windows after the next press`);
    document.querySelectorAll('dialog').forEach(n => n.remove());
  }
  return lost;
}"""


def test_a_window_closed_a_moment_ago_does_not_swallow_the_next_press(stand):
    """The browser says that a window is closed only with its next picture, and a busy machine draws that one late: until then the
    closed window is still in the page, and the next press did nothing (31.12.2026, on the machine of GitHub)."""
    page, tools, _given, _here = stand
    page.goto(tools)
    page.locator('[data-act="own-tools"]').wait_for(state="attached")
    page.evaluate("() => window.BBTools.openShop(window.BBTools.shops().find(t => t.ui_url))")
    page.locator(".tv-shop-frame").wait_for()
    assert not page.evaluate(NEXT_PRESS, parse_qs(urlsplit(tools).query)["project"][0])
    # «Остановить всё»: the late word about the first window does not take the second one away.
    stop = page.locator('dialog[aria-labelledby="mb-dlg-title"]')
    page.locator(".mb-stop").wait_for(state="attached")
    page.evaluate("() => { window.addEventListener('close', ev => ev.stopImmediatePropagation(), { capture: true, once: true }); document.querySelector('.mb-stop').click(); }")
    stop.wait_for()
    page.evaluate("() => { window.wasStop = document.querySelector('dialog[open]'); window.wasStop.close(); }")
    stop.wait_for(state="hidden")
    page.wait_for_timeout(300)   # its word came and was held back
    page.evaluate("() => document.querySelector('.mb-stop').click()")
    stop.wait_for()
    page.evaluate("() => window.wasStop.dispatchEvent(new Event('close'))")
    expect(stop).to_be_visible()
    stop.get_by_role("button", name="Отмена").click()
    expect(stop).to_have_count(0)
