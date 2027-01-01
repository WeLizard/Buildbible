"""«Просмотр и оценка» in a real browser over made-up answers of the Studio: what is shown, what is kept, and what is not lost.

    python -m pytest tools/e2e/review_board_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import io
import json
import mimetypes
import os
import re
import wave
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

from buildbible.extensions.workbench import review_files
from buildbible.onboarding import viewer_files as vf
from buildbible.server.tool_pages import SHARED_URL, WEB_DIR, page_bytes

SRC = Path(__file__).resolve().parents[2] / "src/buildbible"
UI = SRC / "extensions/review_board/ui"
KEY = "product:videos/take_01.mp4"
SENT = "assets/take-02/revs/abc/take_02.mp4"


class Studio:
    """The Studio as the page sees it."""

    def __init__(self, **data):
        self.files = [{"path": "videos/take_01.mp4", "name": "take_01.mp4", "size": 4096, "modified": 1000}]
        self.verdicts, self.agent_comments, self.media_info = {}, {}, {}
        self.agent_comments_error = ""
        self.sent = []       # files given to BuildBible: kept in the companion, not in the project
        self.walked = []     # what the board asked the Studio to walk: root, only these folders, not these
        self.roots = {}      # the board's settings
        self.writes = []
        self.hold = False    # answers to saves wait in ``held`` until they are let go
        self.held = []
        self.unmet = []      # addresses the page asked for and nobody answers
        self.sounds, self.wav = [], b""   # recordings and what each of them sounds like
        self.pictures = []
        self.known = {}      # the lists of the last time, by source: shown before the folders are walked
        self.__dict__.update(data)

    def saves(self):
        return [w["payload"] for w in self.writes if w["action"] == "save_verdict"]

    def answer(self, route):
        request = route.request
        path = urlsplit(request.url).path
        # The page as the Studio sends it, with BuildBible's own files beside it. «/static/…» is another computer's
        # answer when the owner is away from home, maybe of another version: here it answers nothing.
        file = UI / "index.html" if path == "/board/" else UI / Path(path).name if path.startswith("/board/") \
            else WEB_DIR / path.removeprefix(SHARED_URL) if path.startswith(SHARED_URL) else WEB_DIR / "none" if path.startswith("/static/") else None
        if file is not None:
            if file.is_file():
                kind = "text/javascript" if file.suffix in (".mjs", ".js") else mimetypes.guess_type(file.name)[0]
                route.fulfill(content_type=kind, body=page_bytes(file))
            else:
                self.unmet.append(path)
                route.fulfill(status=404, body="")
        elif path == "/api/connected":
            route.fulfill(json=[{"id": "fixture", "name": "Fixture project"}, {"id": "other", "name": "Other project"}])
        elif self.wav and path.endswith("/file"):
            first = int(re.match(r"bytes=(\d+)", request.headers.get("range", "bytes=0")).group(1))
            route.fulfill(status=206, content_type="audio/wav", body=self.wav[first:], headers={
                "Accept-Ranges": "bytes", "Content-Range": f"bytes {first}-{len(self.wav) - 1}/{len(self.wav)}"})
        elif path == "/api/workbench/tools/review-board/action":
            self.act(route, request.post_data_json)
        else:
            route.fulfill(status=404, body="")   # the videos themselves: there are none

    def cells(self, root):
        """What the Studio tells of a source: the real folding over these files."""
        rows = [{"kind": vf.kind_of(f["path"]), **f} for f in (self.sent if root == "companion" else [*self.files, *self.sounds, *self.pictures])]
        under, skip = review_files.folders_of(root, self.roots)
        self.walked.append((root, under, skip))
        skip = tuple(f"{s}/" for s in skip)
        files = {kind: {} for kind in review_files.KINDS}
        for cell in review_files.cells({root: [r for r in rows if not skip or not r["path"].startswith(skip)]}, self.media_info, self.verdicts)[root]:
            folder, _, name = cell.pop("path").rpartition("/")
            files[cell.pop("kind")].setdefault(folder, []).append({**cell, "name": name})
        return {"files": files, "part": False, "sign": f"{json.dumps(files)}"}

    def act(self, route, body):
        action, payload = body["action"], body["payload"]
        mine = payload["project_id"] == "fixture"
        if action == "list_files":
            told = {root: self.cells(root) if mine else {"files": {}, "part": False, "sign": "none"} for root in payload["roots"]}
            route.fulfill(json={"roots": {root: {"same": True} if payload["seen"].get(root) == one["sign"] else one for root, one in told.items()}})
            return
        if action in ("list_verdicts", "open_board"):
            marks = {"project_id": payload["project_id"], "verdicts": self.verdicts if mine else {},
                     "agent_comments": self.agent_comments if mine else {}, "agent_comments_error": self.agent_comments_error,
                     "media_info": self.media_info if mine else {}, "media_info_error": "", "board_settings": {"roots": self.roots}}
            route.fulfill(json=marks if action == "list_verdicts" else {
                "project_id": payload["project_id"], "name": "Fixture project" if mine else "Other project", "marks": marks,
                "sources": [{"id": "product", "name": "Product", "available": True, "temp": False}], "files": self.known if mine else {}})
            return
        if action == "list_takes":
            route.fulfill(json={"takes": []})
            return
        self.writes.append(body)
        if action == "set_board_settings":
            self.roots = payload["roots"]
            answer = {"board_settings": {"roots": self.roots}}
        elif action == "set_media_info":
            answer = {"entry": {k: payload[k] for k in ("title", "generator", "series", "made_from") if payload.get(k) is not None}}
            self.media_info[payload["item_key"]] = answer["entry"]
        elif action == "save_verdict":
            now = next((f["modified"] for f in self.files + self.sounds + self.sent if f["path"] == payload["path"]), 0)
            if now > payload["seen_modified"]:
                self.writes.pop()
                route.fulfill(status=422, json={"detail": "Файл изменился, пока вы его смотрели. Посмотрите новую версию"})
                return
            answer = {"entry": {"verdict": payload["verdict"], "comment": payload["comment"], "updated_at": "2026-01-01T12:02:00Z"}}
            self.verdicts[payload["item_key"]] = answer["entry"]
        else:
            route.fulfill(status=422, json={"detail": "Unexpected action"})
            return
        reply = lambda: route.fulfill(json={"ok": True, **answer})  # noqa: E731
        if self.hold:
            self.held.append(reply)
        else:
            reply()


@contextmanager
def opened(studio, **viewport):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("BUILDBIBLE_CHROMIUM"), args=["--mute-audio", "--disable-gpu"])
        page = browser.new_context(viewport={"width": 1100, "height": 900, **viewport}).new_page()
        broken = []
        page.on("pageerror", lambda e: broken.append(str(e)))
        page.route("**/*", studio.answer)
        try:
            page.goto("http://review.test/board/?project=fixture")
            expect(page.locator(".rb-card").first).to_be_visible()
            yield page
            assert broken == [] and studio.unmet == []
        finally:
            for reply in studio.held:
                reply()
            browser.close()


@pytest.fixture
def board_page():
    studio = Studio(
        verdicts={KEY: {"verdict": "like", "comment": "Keep the whole source", "updated_at": "2026-01-01T12:00:00Z"}},
        agent_comments={KEY: [{
            "id": "note-1", "agent": "Reviewer A", "created_at": "2026-01-01T12:01:00Z",
            "observation": "A backward step, followed by an overhead swing.",
            "suggested_uses": ["backward locomotion", "overhead attack"],
            "issues": "<img src=x onerror=window.agentNoteExecuted=true>",
        }]},
        media_info={KEY: {"title": "Меч — шаг назад", "generator": "Video Engine A"}})
    with opened(studio) as page:
        expect(page.locator(".rb-card")).to_have_count(1)
        yield page, studio


def refresh(page):
    page.get_by_role("button", name="Обновить").click()


def tile(page, name):
    return page.get_by_role("group", name="Оценка").first.get_by_role("button", name=name)


def about(page, card=None):
    (card or page.locator(".rb-card").first).locator(".rb-about").click()
    return page.get_by_role("dialog", name="О файле")


# ---- what is shown ------------------------------------------------------------------------------------------------

def test_media_title_and_generator_leave_technical_identity_intact(board_page):
    page, studio = board_page
    expect(page.locator(".rb-item-name")).to_have_text("Меч — шаг назад")
    expect(page.locator(".rb-generator-badge")).to_have_text("Video Engine A")
    expect(page.locator(".rb-card")).to_have_attribute("data-key", KEY)
    assert "take_01.mp4" in page.locator("video").get_attribute("src")
    expect(about(page).locator(".rb-item-path")).to_contain_text("videos/take_01.mp4")
    assert studio.writes == []


def test_files_sent_to_buildbible_are_on_the_board(board_page):
    """An agent gives a file for review with ``import_asset``: it lies in the companion, which the project's own
    sources do not list. The board showed only those, so the owner never saw what was sent (23.12.2026)."""
    page, studio = board_page
    assert ("companion", ["assets"], ["review"]) in studio.walked, "of the companion only what was sent is shown, and never the folder of his own marks"
    studio.sent = [{"path": SENT, "name": "take_02.mp4", "size": 4096, "modified": 2000}]
    studio.media_info["companion:" + SENT] = {"title": "Меч — второй дубль", "generator": ""}
    refresh(page)
    expect(page.locator(".rb-card")).to_have_count(2)
    card = page.locator(f'.rb-card[data-key="companion:{SENT}"]')
    expect(card.locator(".rb-item-name")).to_have_text("Меч — второй дубль")
    assert "root=companion" in card.locator("video").get_attribute("data-src")
    dialog = about(page, card)
    expect(dialog.locator(".rb-item-path")).to_contain_text("Присланное в BuildBible")
    dialog.get_by_role("button", name="Закрыть").click()
    page.get_by_label("Папка").select_option("root:companion")
    expect(page.locator(".rb-card")).to_have_count(1)


def test_a_copy_taken_into_work_does_not_ask_for_a_mark_again(board_page):
    """Capturing a movement copies its video into the companion. The copy came up as one more video without a mark,
    beside the one the owner had marked (23.12.2026)."""
    page, studio = board_page
    studio.sent = [{"path": SENT, "name": "take_01.mp4", "size": 4096, "modified": 2000, "copy_of": KEY}]
    refresh(page)
    page.wait_for_timeout(300)
    expect(page.locator(".rb-card")).to_have_count(1)
    # Asked for by name, it is there; and once an agent has written on it, it is on the board by itself.
    page.get_by_label("Папка").select_option("root:companion")
    expect(page.locator(f'.rb-card[data-key="companion:{SENT}"]')).to_have_count(1)
    page.get_by_label("Папка").select_option("all")
    expect(page.locator(f'.rb-card[data-key="{KEY}"]')).to_have_count(1)
    expect(page.locator(".rb-card")).to_have_count(1)
    # A remark about a moment, with no mark, is his word as well: the copy he wrote it on does not go away with it.
    studio.verdicts["companion:" + SENT] = {"verdict": "", "comment": "", "updated_at": "", "remarks": [{"id": "r1", "at": 1.5, "text": "Рука не там"}]}
    refresh(page)
    expect(page.locator(".rb-card")).to_have_count(2)
    expect(page.locator(".rb-remarks:visible")).to_contain_text("Рука не там")
    del studio.verdicts["companion:" + SENT]
    refresh(page)
    expect(page.locator(".rb-card")).to_have_count(1)
    studio.agent_comments["companion:" + SENT] = [{"id": "note-2", "agent": "Reviewer A", "created_at": "2026-01-02T12:01:00Z", "observation": "Look at the second swing."}]
    refresh(page)
    expect(page.locator(".rb-card")).to_have_count(2)


def test_owner_changes_what_is_shown_of_sent_files(board_page):
    page, studio = board_page
    studio.sent = [{"path": SENT, "name": "take_02.mp4", "size": 4096, "modified": 2000}]
    refresh(page)
    expect(page.locator(".rb-card")).to_have_count(2)
    # Hiding one folder does not open the rest of the companion.
    about(page, page.locator(f'.rb-card[data-key="companion:{SENT}"]')).get_by_role("button", name="Не показывать эту папку").click()
    page.wait_for_timeout(300)
    assert studio.roots == {"companion": {"under": ["assets"], "skip": ["assets/take-02/revs/abc"]}}
    assert studio.walked[-1] == ("companion", ["assets"], ["assets/take-02/revs/abc", "review"])

    def change(label, text):
        page.get_by_role("button", name="Что показывать").click()
        dialog = page.get_by_role("dialog", name="Что показывать")
        dialog.get_by_label(label).fill(text)
        dialog.get_by_role("button", name="Сохранить").click()
        expect(dialog).to_have_count(0)

    # Back to how it is by itself: nothing is written down.
    change("Не показывать папки: Присланное в BuildBible", "")
    assert studio.roots == {}
    # The whole companion, when the owner asks for it: the choice is kept.
    change("Только папки: Присланное в BuildBible", "")
    assert studio.roots == {"companion": {"under": [], "skip": [], "hidden": False}}
    assert studio.walked[-1] == ("companion", [], ["review"])


def test_title_and_generator_are_searchable(board_page):
    page, _studio = board_page
    for term in ("шаг назад", "Video Engine A", "take_01.mp4"):
        page.get_by_role("searchbox").fill(term)
        expect(page.locator(".rb-card")).to_have_count(1)


def test_agent_reuse_is_searchable_without_changing_owner_verdict(board_page):
    page, studio = board_page
    for term, cards in (("overhead attack", 1), ("Reviewer A", 1), ("absent phrase", 0)):
        page.get_by_role("searchbox").fill(term)
        expect(page.locator(".rb-card")).to_have_count(cards)
    assert studio.verdicts[KEY]["verdict"] == "like"
    assert studio.writes == []


def test_versions_of_one_result_are_one_card_that_opens(tmp_path):
    names = ["a_v1", "a_v2", "a_v3", "b"]
    studio = Studio(files=[{"path": f"videos/{n}.mp4", "name": f"{n}.mp4", "size": 1, "modified": 1000 + i} for i, n in enumerate(names)],
                    media_info={f"product:videos/{n}.mp4": {"title": "", "generator": "", "series": "Прыжок"} for n in names[:3]})
    with opened(studio) as page:
        expect(page.locator(".rb-card")).to_have_count(2)
        newest = page.locator('.rb-card[data-key="product:videos/a_v3.mp4"]')
        newest.get_by_role("button", name="v3 / 3").click()
        expect(page.locator(".rb-series .rb-card")).to_have_count(3)
        assert page.locator(".rb-series .rb-version").all_inner_texts() == ["v1 / 3", "v2 / 3", "v3 / 3"]
        page.locator(".rb-series").get_by_role("button", name="Свернуть").click()
        expect(page.locator(".rb-card")).to_have_count(2)


def test_a_late_answer_on_an_old_iteration_stays_with_the_latest_version():
    paths = [f"videos/jump-v{i}.mp4" for i in range(1, 4)]
    first, previous, latest = keys = [f"product:{path}" for path in paths]
    comment, answer = "Выровнять приземление", "Проверила правку после приземления"
    studio = Studio(
        files=[{"path": path, "size": 1, "modified": 1000 + i} for i, path in enumerate(paths)],
        media_info={key: {"series": "Прыжок"} for key in keys},
        verdicts={first: {"verdict": "like", "comment": "", "updated_at": "2026-01-01T12:00:00Z"},
                  previous: {"verdict": "rework", "comment": comment, "updated_at": "2026-01-01T12:00:00Z"}},
        agent_comments={previous: [{"id": "late", "agent": "Reviewer A", "created_at": "2026-01-01T12:01:00Z",
                                    "observation": answer}]},
    )
    with opened(studio) as page:
        cards = page.locator(".rb-card")
        newest = page.locator(f'.rb-card[data-key="{latest}"]')
        expect(cards).to_have_count(1)
        expect(newest.get_by_text("Ответ на предыдущую итерацию", exact=True)).to_be_visible()
        expect(newest.get_by_text(answer, exact=True).filter(visible=True)).to_have_count(1)
        for label, count in (("Все", 1), ("Внимание", 0), ("Ответы", 1), ("Без оценки", 1), ("На доработку", 0), ("Утверждено", 0)):
            expect(tile(page, label)).to_have_attribute("aria-label", f"{label} {count}")
        tile(page, "На доработку").click()
        expect(cards).to_have_count(0)
        tile(page, "Без оценки").click()
        expect(cards).to_have_count(1)
        expect(newest).to_be_visible()
        search = page.get_by_role("searchbox")
        for term in (answer, comment):
            search.fill(term)
            expect(cards).to_have_count(1)
            expect(newest).to_be_visible()
        newest.get_by_role("button", name="v3 / 3").click()
        series = page.locator(".rb-series")
        expect(series.locator(".rb-version")).to_have_text(["v1 / 3", "v2 / 3", "v3 / 3"])
        assert series.locator(".rb-card").evaluate_all("els => els.map(e => e.dataset.key)") == keys
        series.get_by_role("button", name="Свернуть").click()
        search.clear()
        newest.locator(".is-like").click()
        expect(cards).to_have_count(0)
        expect(tile(page, "Без оценки")).to_have_attribute("aria-label", "Без оценки 0")
        expect(tile(page, "Утверждено")).to_have_attribute("aria-label", "Утверждено 1")
        assert [(saved["item_key"], saved["verdict"]) for saved in studio.saves()] == [(latest, "like")]


def test_a_long_list_grows_as_it_is_scrolled():
    studio = Studio(files=[{"path": f"videos/{i:03}.mp4", "name": f"{i:03}.mp4", "size": 1, "modified": 1000 + i} for i in range(130)])
    with opened(studio) as page:
        assert page.locator(".rb-card").count() < 80
        expect(tile(page, "Все")).to_contain_text("130")
        for _ in range(12):
            page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
            page.wait_for_timeout(120)
        expect(page.locator(".rb-card")).to_have_count(130)


# ---- names --------------------------------------------------------------------------------------------------------

def test_title_refresh_preserves_player_and_owner_caption(board_page):
    page, studio = board_page
    page.locator("video").evaluate("v => { v.dataset.keepIdentity = 'yes'; }")
    studio.media_info[KEY] = {"title": "Меч — возврат в стойку", "generator": "Video Engine B"}
    refresh(page)
    expect(page.locator(".rb-item-name")).to_have_text("Меч — возврат в стойку")
    expect(page.locator(".rb-generator-badge")).to_have_text("Video Engine B")
    expect(page.locator("video")).to_have_attribute("data-keep-identity", "yes")
    expect(page.locator(".rb-card .rb-textarea")).to_have_value("Keep the whole source")


def test_unknown_generator_is_not_inferred_from_filename(board_page):
    page, studio = board_page
    studio.media_info[KEY]["generator"] = ""
    refresh(page)
    expect(page.locator(".rb-item-name")).to_have_text("Меч — шаг назад")
    expect(page.locator(".rb-generator-badge")).to_be_hidden()


def test_owner_can_edit_display_metadata_without_changing_verdict(board_page):
    page, studio = board_page
    dialog = about(page)
    dialog.get_by_label("Название").fill("Новый понятный заголовок")
    dialog.get_by_label("Где создано").fill("Video Engine C")
    dialog.get_by_role("button", name="Сохранить").click()
    expect(page.locator(".rb-item-name")).to_have_text("Новый понятный заголовок")
    expect(page.locator(".rb-generator-badge")).to_have_text("Video Engine C")
    assert [write["action"] for write in studio.writes] == ["set_media_info"]
    assert studio.verdicts[KEY]["verdict"] == "like"
    assert studio.verdicts[KEY]["comment"] == "Keep the whole source"


def test_words_typed_before_another_project_is_opened_stay_with_their_own(board_page):
    """The words were kept 0,85 s later under the project open by then: they went to a file of the other project."""
    page, studio = board_page
    page.locator(".rb-card .rb-textarea").fill("Words of the first project")
    page.get_by_role("combobox", name="Проект").select_option("other")
    expect(page.locator(".rb-card")).to_have_count(0)
    page.wait_for_timeout(1100)
    assert [(w["project_id"], w["item_key"], w["comment"]) for w in studio.saves()] == [("fixture", KEY, "Words of the first project")]


# ---- what agents say ------------------------------------------------------------------------------------------------

def test_agent_observation_and_reuse_are_separate_from_owner_caption(board_page):
    page, studio = board_page
    notes = page.locator(".rb-agent-comments")
    expect(notes).to_contain_text("Reviewer A")
    expect(notes.locator(".rb-note-last")).to_have_text("A backward step, followed by an overhead swing.")
    notes.locator("summary").click()
    expect(notes.get_by_text("overhead attack")).to_be_visible()
    expect(page.locator(".rb-card .rb-textarea")).to_have_value("Keep the whole source")
    expect(page.locator(".rb-card.v-like:not(.is-attn)")).to_have_count(1)   # an answer asks for no new mark, it is counted by itself
    expect(tile(page, "Ответы")).to_contain_text("1")
    expect(notes.locator("img")).to_have_count(0)
    assert page.evaluate("window.agentNoteExecuted === undefined")
    assert studio.writes == []


def test_refresh_adds_agent_note_without_replacing_video_or_owner_draft(board_page):
    page, studio = board_page
    page.locator("video").evaluate("v => { v.dataset.keepIdentity = 'yes'; }")
    page.locator(".rb-card .rb-textarea").fill("An owner draft remains here")
    studio.agent_comments[KEY].append({
        "id": "note-2", "agent": "Reviewer B", "created_at": "2026-01-01T12:03:00Z",
        "observation": "The recovery can be reused independently.", "suggested_uses": ["guard recovery"], "issues": "",
    })
    refresh(page)
    expect(page.locator(".rb-agent-comments")).to_contain_text("Reviewer B")
    expect(page.locator("video")).to_have_attribute("data-keep-identity", "yes")
    expect(page.locator(".rb-card .rb-textarea")).to_have_value("An owner draft remains here")
    assert studio.verdicts[KEY]["verdict"] == "like"


def test_notes_error_keeps_player_and_owner_controls(board_page):
    page, studio = board_page
    page.locator("video").evaluate("v => { v.dataset.keepIdentity = 'yes'; }")
    studio.agent_comments = {}
    studio.agent_comments_error = "The agent notes store is damaged"
    refresh(page)
    expect(page.locator(".rb-agent-comments")).to_contain_text("The agent notes store is damaged")
    expect(page.locator("video")).to_have_attribute("data-keep-identity", "yes")
    expect(page.locator(".rb-card .rb-textarea")).to_have_value("Keep the whole source")
    expect(page.locator(".is-like")).to_be_visible()
    assert studio.writes == []


def test_agent_text_wraps_in_narrow_card(board_page):
    page, studio = board_page
    studio.agent_comments[KEY][0]["suggested_uses"] = ["target_" + "long" * 100]
    page.set_viewport_size({"width": 400, "height": 900})
    refresh(page)
    notes = page.locator(".rb-agent-comments")
    notes.locator("summary").click()
    expect(notes.get_by_text("target_")).to_be_visible()
    assert notes.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# ---- marks and words --------------------------------------------------------------------------------------------------

def two_files(**data):
    return Studio(files=[{"path": "videos/a.mp4", "name": "a.mp4", "size": 4096, "modified": 1700000000},
                         {"path": "videos/b.mp4", "name": "b.mp4", "size": 4096, "modified": 1700000100}], **data)


A, B = "product:videos/a.mp4", "product:videos/b.mp4"


def test_comment_autosave_keeps_card_and_video_until_verdict():
    """A comment alone is not a verdict: while typing, autosave must not remove or rebuild the card in place."""
    studio = two_files(verdicts={B: {"verdict": "like", "comment": "", "updated_at": "2026-01-01T12:00:00Z"}})
    with opened(studio) as page:
        expect(page.locator(".rb-card")).to_have_count(2)
        # «Все»: the order must not change when a comment is autosaved.
        card = page.locator(f'.rb-card[data-key="{A}"]')
        card.locator("video").evaluate("v => { window.rbVideo = v; }")
        card.locator("textarea").fill("Поправить хвост")
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено", timeout=5000)
        assert [(w["verdict"], w["comment"]) for w in studio.saves()] == [("", "Поправить хвост")]
        assert page.locator(".rb-card").evaluate_all("els => els.map(e => e.dataset.key)") == [B, A]
        assert page.evaluate("window.rbVideo.isConnected") is True
        assert card.locator("textarea").input_value() == "Поправить хвост"
        # The same comment-only file stays in «Без оценки».
        tile(page, "Без оценки").click()
        expect(page.locator(".rb-card")).to_have_count(1)
        # Reload: the comment alone still leaves the file there (no verdict yet).
        page.reload()
        tile(page, "Без оценки").click()
        expect(page.locator(".rb-card")).to_have_count(1)
        card = page.locator(f'.rb-card[data-key="{A}"]')
        assert card.locator("textarea").input_value() == "Поправить хвост"
        # An explicit verdict is the owner's decision and does apply the filter.
        card.locator(".is-rework").click()
        expect(page.locator(".rb-card")).to_have_count(0, timeout=5000)
        assert studio.saves()[-1]["verdict"] == "rework"


def test_words_answering_an_agent_do_not_take_the_card_away():
    """The file stands in «Ответы» because an agent answered after the mark. The owner's reply is newer than the answer, so it is not
    one of them any more, but the card he writes on stays before him until he marks it or looks elsewhere."""
    studio = two_files(verdicts={A: {"verdict": "like", "comment": "", "updated_at": "2026-01-01T12:00:00Z"},
                                 B: {"verdict": "like", "comment": "", "updated_at": "2026-01-01T12:00:00Z"}},
                       agent_comments={A: [{"id": "n", "agent": "R", "created_at": "2026-01-01T12:01:00Z", "observation": "Готово"}]})
    with opened(studio) as page:
        tile(page, "Ответы").click()
        expect(page.locator(".rb-card")).to_have_count(1)
        card = page.locator(f'.rb-card[data-key="{A}"]')
        card.locator("textarea").fill("Хорошо")
        card.locator("textarea").press("Enter")
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено")
        expect(tile(page, "Ответы")).to_contain_text("0")
        refresh(page)
        page.wait_for_timeout(300)
        expect(card).to_have_count(1)
        assert [(w["verdict"], w["comment"]) for w in studio.saves()] == [("like", "Хорошо")]


def test_a_mark_pressed_right_after_the_words_is_not_wiped_by_them():
    """The words are kept 0,85 s after the last letter. The mark pressed meanwhile was answered later than that, so the words
    were kept with the mark of before: the new one was gone."""
    studio = two_files()
    with opened(studio) as page:
        card = page.locator(f'.rb-card[data-key="{A}"]')
        studio.hold = True
        card.locator("textarea").fill("Хорошо идёт")
        card.locator(".is-like").click()
        expect(card.locator(".is-like")).to_have_attribute("aria-pressed", "true")
        card.locator("textarea").press("End")
        card.locator("textarea").press_sequentially("!")
        page.wait_for_timeout(1200)
        assert len(studio.saves()) == 1, "what is saved for one card goes one after another"
        studio.hold = False
        studio.held.pop()()
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено")
        assert [(w["verdict"], w["comment"]) for w in studio.saves()] == [("like", "Хорошо идёт"), ("like", "Хорошо идёт!")]


def test_a_mark_that_was_not_kept_is_not_shown_as_kept():
    studio = two_files()
    with opened(studio) as page:
        card = page.locator(f'.rb-card[data-key="{A}"]')
        page.route("**/action", lambda route: route.fulfill(status=500, json={"detail": "Диск полон"}))
        card.locator("textarea").fill("Слова")
        card.locator(".is-dislike").click()
        expect(card.locator(".rb-status.is-bad")).to_have_text("Не сохранилось: Диск полон")
        expect(card.locator(".is-dislike")).to_have_attribute("aria-pressed", "false")
        assert card.locator("textarea").input_value() == "Слова"
        page.unroute("**/action")
        card.locator("textarea").press("Enter")
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено")
        assert [(w["verdict"], w["comment"]) for w in studio.saves()] == [("", "Слова")]


def test_keys_mark_the_card_under_the_pointer_and_the_mark_can_be_taken_back():
    studio = two_files()
    with opened(studio) as page:
        tile(page, "Без оценки").click()
        page.locator(f'.rb-card[data-key="{B}"] .rb-item-name').hover()
        page.keyboard.press("3")
        expect(page.locator(".rb-card")).to_have_count(1)
        assert [(w["item_key"], w["verdict"]) for w in studio.saves()] == [(B, "dislike")]
        expect(tile(page, "Брак")).to_contain_text("1")
        page.get_by_role("button", name="Вернуть").click()
        expect(page.locator(".rb-card")).to_have_count(2)
        assert studio.verdicts[B]["verdict"] == ""
        # digits of a comment are digits
        page.locator(f'.rb-card[data-key="{A}"] textarea').click()
        page.keyboard.type("12")
        page.keyboard.press("Enter")
        expect(page.locator(f'.rb-card[data-key="{A}"] .rb-status.is-ok')).to_have_text("Сохранено")
        assert (studio.saves()[-1]["verdict"], studio.saves()[-1]["comment"]) == ("", "12")


def test_a_file_written_anew_waits_for_a_new_mark_and_keeps_the_old_one_in_sight():
    old = {"verdict": "dislike", "comment": "Нога скользит", "updated_at": "2023-01-01T12:00:00Z"}
    studio = two_files(verdicts={A: old})
    with opened(studio) as page:
        card = page.locator(f'.rb-card[data-key="{A}"]')
        expect(card.locator(".rb-reason")).to_contain_text("изменён после оценки")
        expect(card.locator(".is-dislike")).to_have_attribute("aria-pressed", "false")
        assert card.locator("textarea").input_value() == ""
        expect(card.locator(".rb-history")).to_contain_text("Нога скользит")
        card.locator(".is-like").click()
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено")
        assert (studio.saves()[0]["new_version"], studio.saves()[0]["seen_updated_at"]) == (True, old["updated_at"])


def test_an_answer_asked_for_before_a_mark_does_not_take_the_mark_back():
    studio = two_files()
    with opened(studio) as page:
        late = []

        def slow(route):
            if route.request.post_data_json["action"] == "list_verdicts":
                late.append(route)
            else:
                route.fallback()

        page.route("**/action", slow)
        refresh(page)
        page.wait_for_timeout(200)
        page.locator(f'.rb-card[data-key="{A}"] .is-like').click()
        expect(page.locator(f'.rb-card[data-key="{A}"] .rb-status.is-ok')).to_have_text("Сохранено")
        page.unroute("**/action")
        late[0].fulfill(json={"verdicts": {}, "agent_comments": {}, "media_info": {}, "board_settings": {"roots": {}}})
        page.wait_for_timeout(300)
        expect(page.locator(f'.rb-card[data-key="{A}"] .is-like')).to_have_attribute("aria-pressed", "true")


def test_a_mark_does_not_pass_to_a_version_he_has_not_seen():
    """The file was written over while he wrote. The words were kept with the mark of before and a later time than the file has:
    a version nobody had looked at stood as approved."""
    studio = two_files(verdicts={A: {"verdict": "like", "comment": "", "updated_at": "2026-01-01T12:00:00Z"}})
    with opened(studio) as page:
        card = page.locator(f'.rb-card[data-key="{A}"]')
        expect(card.locator(".is-like")).to_have_attribute("aria-pressed", "true")
        card.locator("textarea").click()
        page.keyboard.type("Рука ")
        studio.files[0]["modified"] = 1800000000
        refresh_keeping_the_cursor(page)
        expect(card.locator(".rb-status")).to_contain_text("Файл изменился")
        page.keyboard.type("дрожит")          # the cursor is where it was
        assert card.locator("textarea").input_value() == "Рука дрожит"
        expect(card.locator(".is-like")).to_have_attribute("aria-pressed", "false")
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено")
        assert [(w["verdict"], w["comment"], w["new_version"], w["seen_modified"]) for w in studio.saves()] == [("", "Рука дрожит", True, 1800000000)]


def test_a_mark_on_a_file_written_over_unseen_is_refused_and_the_new_one_is_shown():
    studio = two_files()
    with opened(studio) as page:
        card = page.locator(f'.rb-card[data-key="{A}"]')
        card.locator("video").evaluate("v => { window.rbVideo = v; }")
        studio.files[0]["modified"] = 1800000000   # the page does not know of it yet
        card.locator(".is-like").click()
        page.wait_for_function("!window.rbVideo.isConnected")
        expect(card.locator(".rb-status")).to_contain_text("Посмотрите новую версию")
        expect(card.locator(".is-like")).to_have_attribute("aria-pressed", "false")
        assert studio.saves() == []
        card.locator(".is-like").click()
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено")
        assert studio.verdicts[A]["verdict"] == "like"


def test_words_that_were_not_kept_are_not_lost_with_the_card():
    studio = two_files()
    with opened(studio) as page:
        broken = lambda route: route.fulfill(status=500, json={"detail": "Диск полон"}) if route.request.post_data_json["action"] == "save_verdict" else route.fallback()  # noqa: E731
        page.route("**/action", broken)
        card = page.locator(f'.rb-card[data-key="{A}"]')
        card.locator("textarea").fill("Долгие слова")
        card.locator("textarea").press("Enter")
        expect(card.locator(".rb-status.is-bad")).to_be_visible()
        # another choice of files: the card goes, the words are told of
        tile(page, "Брак").click()
        expect(page.locator(".rb-card")).to_have_count(0)
        expect(page.locator(".rb-trouble")).to_contain_text("Не сохранился комментарий к «a.mp4»: Диск полон")
        tile(page, "Все").click()
        assert card.locator("textarea").input_value() == "Долгие слова"
        expect(page.locator(".rb-trouble")).to_be_empty()
        # another project and back
        project = page.get_by_label("Проект")
        project.select_option("other")
        expect(page.locator(".rb-trouble")).to_contain_text("a.mp4")
        project.select_option("fixture")
        expect(card.locator("textarea")).to_have_value("Долгие слова")
        expect(card.locator(".rb-status")).to_contain_text("Диск полон")
        # a mark that was not kept is sent again as it was pressed
        card.locator("textarea").fill("Долгие слова")
        card.locator(".is-like").click()
        expect(card.locator(".rb-status.is-bad")).to_be_visible()
        tile(page, "Брак").click()
        page.unroute("**/action", broken)
        page.locator(".rb-trouble").get_by_role("button", name="Повторить").click()
        expect(page.locator(".rb-trouble")).to_be_empty()
        assert [(w["verdict"], w["comment"]) for w in studio.saves()] == [("like", "Долгие слова")]
        studio.writes.clear()
        tile(page, "Все").click()
        page.route("**/action", broken)
        # the words typed just before the choice, too
        card.locator("textarea").press_sequentially("!")
        tile(page, "Брак").click()
        expect(page.locator(".rb-trouble")).to_contain_text("Диск полон")
        page.unroute("**/action", broken)
        page.locator(".rb-trouble").get_by_role("button", name="Повторить").click()
        expect(page.locator(".rb-trouble")).to_be_empty()
        assert [(w["verdict"], w["comment"]) for w in studio.saves()] == [("like", "Долгие слова!")]


def test_a_mark_that_could_not_be_taken_back_is_told_of():
    studio = two_files()
    with opened(studio) as page:
        tile(page, "Без оценки").click()
        page.locator(f'.rb-card[data-key="{B}"] .is-dislike').click()
        expect(page.locator(".rb-card")).to_have_count(1)
        broken = lambda route: route.fulfill(status=500, json={"detail": "Диск полон"}) if route.request.post_data_json["action"] == "save_verdict" else route.fallback()  # noqa: E731
        page.route("**/action", broken)
        page.get_by_role("button", name="Вернуть").click()
        expect(page.locator(".rb-trouble")).to_contain_text("Не сохранилась оценка «b.mp4»: Диск полон")
        # the card comes back alive, not as the one that was put away
        tile(page, "Все").click()
        card = page.locator(f'.rb-card[data-key="{B}"]')
        expect(card.locator(".is-dislike")).to_have_attribute("aria-pressed", "true")
        expect(card.locator(".rb-status")).to_contain_text("Диск полон")
        expect(card.locator("video")).to_have_attribute("src", re.compile("."))  # it is asked for when the card comes on the screen
        page.unroute("**/action", broken)
        card.locator(".is-dislike").click()
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено")
        assert studio.verdicts[B]["verdict"] == ""


def test_the_card_he_writes_in_stays_whatever_comes():
    files = [{"path": f"videos/f{i:02}.mp4", "name": f"f{i:02}.mp4", "size": 4096, "modified": 1700000000 + i} for i in range(40)]
    studio = Studio(files=files, media_info={"product:videos/f39.mp4": {"title": "Бег", "generator": "", "series": "Бег"}})
    with opened(studio) as page:
        page.evaluate("scrollTo(0, 0)")
        last = page.locator(".rb-card").last
        key, count = last.get_attribute("data-key"), page.locator(".rb-card").count()
        assert count < len(files)
        writing = page.locator(f'.rb-card[data-key="{key}"] textarea')
        writing.evaluate("e => e.focus({ preventScroll: true })")
        studio.files = files + [{"path": f"videos/n{i}.mp4", "name": f"n{i}.mp4", "size": 4096, "modified": 1700001000 + i} for i in range(3)]
        refresh_keeping_the_cursor(page)
        expect(page.locator('.rb-card[data-key="product:videos/n2.mp4"]')).to_be_visible()
        assert writing.evaluate("e => e === document.activeElement") is True
        # a new version of the series he writes of
        writing = page.locator('.rb-card[data-key="product:videos/f39.mp4"] textarea')
        writing.evaluate("e => e.focus({ preventScroll: true })")
        studio.files = studio.files + [{"path": "videos/f39b.mp4", "name": "f39b.mp4", "size": 4096, "modified": 1700002000}]
        studio.media_info["product:videos/f39b.mp4"] = {"title": "Бег", "generator": "", "series": "Бег"}
        refresh_keeping_the_cursor(page)
        expect(page.locator('.rb-card[data-key="product:videos/f39b.mp4"]')).to_be_visible()
        assert writing.evaluate("e => e === document.activeElement") is True
        # he has gone elsewhere: the earlier version folds up
        writing.evaluate("e => e.blur()")
        refresh_keeping_the_cursor(page)
        expect(page.locator('.rb-card[data-key="product:videos/f39.mp4"]')).to_have_count(0)


def refresh_keeping_the_cursor(page):
    """The Studio's own «Обновить» and the clock do not take the keyboard; a press of the button on the page would."""
    with page.expect_response(lambda r: r.url.endswith("/action") and r.request.post_data_json["action"] == "list_files"):
        page.evaluate("[...document.querySelectorAll('.rb-panel button')].find(b => b.title === 'Обновить').click()")


def test_a_walk_begun_before_a_folder_was_hidden_does_not_bring_it_back():
    studio = Studio(files=[{"path": "good/a.mp4", "name": "a.mp4", "size": 4096, "modified": 1700000000},
                           {"path": "trash/b.mp4", "name": "b.mp4", "size": 4096, "modified": 1700000100}])
    with opened(studio) as page:
        place = page.get_by_label("Папка", exact=True)
        place.select_option("root:product")
        expect(page.locator(".rb-card")).to_have_count(2)
        slow = []
        before = {"product": {**studio.cells("product"), "sign": "before"}}
        hold = lambda route: slow.append(route) if route.request.post_data_json["action"] == "list_files" else route.fallback()  # noqa: E731
        page.route("**/action", hold)
        refresh(page)
        page.wait_for_timeout(200)
        assert slow
        page.unroute("**/action", hold)
        about(page, page.locator('.rb-card[data-key="product:trash/b.mp4"]')).get_by_role("button", name="Не показывать эту папку").click()
        expect(page.locator(".rb-card")).to_have_count(1)
        for route in slow:
            route.fulfill(json={"roots": before})
        page.wait_for_timeout(300)
        expect(page.locator(".rb-card")).to_have_count(1)
        assert studio.roots["product"]["skip"] == ["trash"]
        # what he was looking at is what he looks at still
        expect(place).to_have_value("root:product")


def test_the_last_words_go_even_when_the_page_is_left_before_the_answer():
    studio = two_files()
    with opened(studio) as page:
        studio.hold = True
        words = page.locator(f'.rb-card[data-key="{A}"] textarea')
        words.fill("Первые")
        words.press("Enter")
        words.fill("Первые и вторые")
        words.press("Enter")
        page.wait_for_timeout(100)
        assert len(studio.saves()) == 1
        page.evaluate("dispatchEvent(new PageTransitionEvent('pagehide'))")
        page.wait_for_timeout(200)
        assert [w["comment"] for w in studio.saves()] == ["Первые", "Первые и вторые"]


def test_a_recording_is_walked_through_by_seconds_and_has_its_loudness():
    body = io.BytesIO()
    with wave.open(body, "wb") as w:
        w.setnchannels(1), w.setsampwidth(1), w.setframerate(4000)
        w.writeframes(b"\x80" * 4000 * 120)
    studio = two_files(sounds=[{"path": "audio/rain.wav", "name": "rain.wav", "size": 480044, "modified": 1700000000}], wav=body.getvalue())
    with opened(studio) as page:
        page.get_by_role("button", name="Аудио").click()
        card = page.locator('.rb-card[data-key="product:audio/rain.wav"]')
        expect(card.locator(".k-film-time")).to_contain_text("2:00")
        card.get_by_label("Место в записи").focus()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        expect(card.locator(".k-film-time")).to_contain_text("0:04 / 2:00")
        card.get_by_role("button", name="1x").click()
        assert card.locator("audio").evaluate("a => a.playbackRate") == 1.5
        loud = card.get_by_label("Громкость")
        assert loud.bounding_box()["width"] == 0
        card.get_by_role("button", name="Выключить звук").hover()
        page.wait_for_timeout(300)
        assert loud.bounding_box()["width"] > 50
        loud.press("ArrowLeft")
        assert card.locator("audio").evaluate("a => a.volume") == pytest.approx(0.95)
        expect(card.locator(".k-film-time")).to_contain_text("0:04 / 2:00")


# ---- a phone ----------------------------------------------------------------------------------------------------------

def test_on_a_phone_the_cards_get_the_screen():
    """The head of the board used to fill the screen of a phone (owner 19.12.2026): it goes away with the cards, the choice of
    files stands behind «Фильтры», and the marks are signs with their numbers: «👍 🔄 👎 are clear without the word»."""
    studio = two_files(verdicts={B: {"verdict": "like", "comment": "", "updated_at": "2026-01-01T12:00:00Z"}})
    with opened(studio, width=390, height=780) as page:
        assert page.locator(".rb-card").first.bounding_box()["y"] < 200
        edges = page.locator(".rb-tiles > button").evaluate_all("els => els.map(e => e.getBoundingClientRect().right)")
        assert len(edges) == 9 and max(edges) <= 390, "no mark waits behind the edge of the screen"
        expect(page.get_by_role("searchbox")).to_be_hidden()
        like = tile(page, "Утверждено")
        expect(like.locator(".rb-tile-word")).to_be_hidden()
        expect(like).to_contain_text("1")
        expect(page.locator(".rb-picked")).to_have_text("Видео")
        page.get_by_role("button", name="Фильтры").click()
        page.get_by_role("searchbox").fill("b.mp4")
        expect(page.locator(".rb-card")).to_have_count(1)
        page.get_by_role("button", name="Фильтры").click()
        expect(page.locator(".rb-picked")).to_have_text(re.compile("«b.mp4»"))
        expect(page.locator(".rb-picked")).to_be_visible()   # what is chosen is told only when something is
        page.get_by_role("button", name="Фильтры").click()
        page.get_by_role("searchbox").fill("")
        page.get_by_role("button", name="Фильтры").click()
        expect(page.locator(".rb-picked")).to_have_text("Видео")
        page.evaluate("scrollTo(0, 400)")
        assert page.locator(".rb-panel").bounding_box()["y"] < 0
        marks = page.locator(".rb-card").first.locator(".rb-mark")
        tops = {round(marks.nth(i).bounding_box()["y"]) for i in range(3)}
        assert len(tops) == 1, "the three marks stand in one line"
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# ---- one work in several forms (V-174) -----------------------------------------------------------------------------------

def _take(**data):
    """A video with its frames, its sheet and its comparison, another one beside it, and a material of three maps."""
    frames = [{"path": f"take/f_{i:04}.png", "size": 100, "modified": 1700000000 + i / 10} for i in range(0, 60, 6)]
    return Studio(files=[{"path": f"{p}.mp4", "size": 4096, "modified": 1700000000} for p in ("take/walk", "take/walk_compare")],
                  pictures=[*frames, *({"path": p, "size": 200, "modified": 1700000010} for p in ("take/cuts.jpg", "maps/brick_basecolor.png", "maps/brick_normal.png", "maps/brick_roughness.png"))], **data)


W = "product:take/walk.mp4"


def test_what_is_made_from_a_video_stands_in_its_card():
    studio = _take(agent_comments={"product:take/f_0012.png": [{"id": "n1", "agent": "Reviewer A", "created_at": "2026-01-01T12:01:00Z", "observation": "Стопа под полом", "suggested_uses": [], "issues": ""}]})
    with opened(studio) as page:
        card = page.locator(".rb-card")
        expect(card).to_have_count(1)
        tabs = card.get_by_role("group", name="Что показать").get_by_role("button")
        assert [t.split() for t in tabs.all_inner_texts()] == [["Ролик"], ["Сравнение"], ["Кадры", "10"], ["Лист"]]
        expect(card.locator("video")).to_have_attribute("data-src", re.compile("walk.mp4"))
        expect(card.locator(".rb-agent-comments")).to_contain_text("вкладка «Кадры»")
        # The frames: the slider, the keys of the card, and the large view of the one before him.
        tabs.nth(2).click()
        picture = card.locator(".rb-picture")
        expect(picture).to_have_attribute("alt", "f_0000.png")
        expect(card.locator("video")).to_have_count(0)
        card.get_by_label("Место в ряду").fill("4")
        expect(picture).to_have_attribute("alt", "f_0018.png")
        expect(card.locator(".rb-page-now")).to_have_text("4 / 10")
        card.locator(".rb-item-name").hover()
        page.keyboard.press("ArrowRight")
        expect(picture).to_have_attribute("alt", "f_0024.png")
        page.keyboard.press("Space")
        expect(card.get_by_role("button", name="Остановить (пробел)")).to_be_visible()
        page.keyboard.press("Space")
        expect(card.get_by_role("button", name="Прокрутить подряд (пробел)")).to_be_visible()
        # The marks and what is read anew leave the open tab where it is; the mark is the one of the work.
        card.locator(".is-like").click()
        expect(card.locator(".rb-status.is-ok")).to_have_text("Сохранено")
        studio.pictures.append({"path": "take/walk_zoom.png", "size": 5, "modified": 1700000020})
        now = card.locator(".rb-page-now").inner_text()
        refresh(page)
        expect(tabs).to_have_count(5)
        expect(card.locator(".rb-page-now")).to_have_text(now)
        assert [w["item_key"] for w in studio.saves()] == [W]
        # Pictures: the maps of a material are one card, and nothing of the video is there once more. No waiting: all kinds are read.
        walked = len(studio.walked)
        page.get_by_role("button", name="Фото").click()
        expect(page.locator(".rb-card")).to_have_count(1)
        assert [t.strip() for t in page.locator(".rb-tabs button").all_inner_texts()] == ["Цвет", "Рельеф", "Шероховатость"]
        assert len(studio.walked) == walked
        page.get_by_role("searchbox").fill("brick_normal")
        expect(page.locator(".rb-card")).to_have_count(1)


def test_another_form_can_stand_by_itself_and_come_back():
    studio = _take()
    with opened(studio) as page:
        card = page.locator(f'.rb-card[data-key="{W}"]')
        tab = card.get_by_role("group", name="Что показать").get_by_role("button", name="Сравнение")
        tab.click()
        expect(card.locator("video")).to_have_attribute("data-src", re.compile("walk_compare.mp4"))
        dialog = about(page, card)
        expect(dialog.locator(".rb-item-path")).to_contain_text("take/walk_compare.mp4")
        expect(dialog).to_contain_text("Сделано из «walk.mp4»")
        dialog.get_by_role("button", name="Сделать отдельной карточкой").click()
        expect(page.locator(".rb-card")).to_have_count(2)
        expect(card.locator("video")).to_have_attribute("data-src", re.compile("walk.mp4"))
        expect(tab).to_have_count(0)
        assert studio.media_info["product:take/walk_compare.mp4"]["made_from"] == "alone"
        other = page.locator('.rb-card[data-key="product:take/walk_compare.mp4"]')
        about(page, other).get_by_role("button", name="Вернуть в карточку исходного").click()
        expect(page.locator(".rb-card")).to_have_count(1)
        # A file whose name says nothing is put there by hand; one with a mark of his own stays by itself.
        studio.files += [{"path": f"take/{n}.mp4", "size": 1, "modified": 1700000001} for n in ("другое", "третье")]
        studio.verdicts["product:take/третье.mp4"] = {"verdict": "rework", "comment": "рука", "updated_at": "2026-01-01T12:00:00Z"}
        refresh(page)
        expect(page.locator(".rb-card")).to_have_count(3)
        dialog = about(page, page.locator('.rb-card[data-key="product:take/третье.mp4"]'))
        expect(dialog.get_by_label("Сделано из")).to_be_disabled()
        dialog.get_by_role("button", name="Закрыть").click()
        dialog = about(page, page.locator('.rb-card[data-key="product:take/другое.mp4"]'))
        dialog.get_by_label("Сделано из").select_option(W)
        dialog.get_by_role("button", name="Сохранить").click()
        expect(page.locator(".rb-card")).to_have_count(2)
        expect(card.get_by_role("group", name="Что показать")).to_contain_text("Ролик")


def test_tabs_and_frames_fit_a_narrow_card():
    studio = _take()
    studio.pictures += [{"path": f"take/walk_{n}.png", "size": 5, "modified": 1700000020} for n in ("zoom", "wire", "review")]
    with opened(studio, width=360, height=780) as page:
        card = page.locator(".rb-card")
        card.get_by_role("button", name="Кадры").click()
        expect(card.locator(".rb-page-bar")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        bar, box = card.locator(".rb-page-bar").bounding_box(), card.bounding_box()
        assert bar["x"] >= box["x"] and bar["x"] + bar["width"] <= box["x"] + box["width"] + 1


def test_the_cards_of_the_last_time_stand_while_the_folders_are_walked():
    """V-189: he looks at the first cards at once; what was found since comes to them, nothing he has begun is lost."""
    studio = Studio()
    studio.known = {root: studio.cells(root) for root in ("product", "companion")}
    studio.files = [*studio.files, {"path": "videos/take_09.mp4", "name": "take_09.mp4", "size": 10, "modified": 2000}]
    asked, slow = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("BUILDBIBLE_CHROMIUM"), args=["--mute-audio", "--disable-gpu"])
        page = browser.new_context(viewport={"width": 1100, "height": 900}).new_page()
        page.route("**/*", studio.answer)

        def hold(route):
            action = route.request.post_data_json["action"]
            asked.append(action)
            if action in ("list_files", "list_verdicts"):
                slow.append(route)
            else:
                route.fallback()
        page.route("**/action", hold)
        try:
            page.goto("http://review.test/board/?project=fixture")
            cards = page.locator(".rb-card")
            expect(cards).to_have_count(1)
            expect(page.locator(".rb-tiles")).to_contain_text("1")
            page.wait_for_function("() => document.querySelectorAll('.rb-project option').length === 2")
            assert asked[0] == "open_board" and sorted(asked[1:3]) == ["list_files", "list_verdicts"], "neither waits for the other"
            words = cards.first.locator("textarea")
            words.fill("пишу, пока папки читаются")
            page.unroute("**/action", hold)
            for route in slow:
                route.fallback()
            expect(cards).to_have_count(2)
            expect(page.locator(f'.rb-card[data-key="{KEY}"] textarea')).to_have_value("пишу, пока папки читаются")
            expect(words.or_(page.locator("textarea:focus")).first).to_be_visible()
        finally:
            browser.close()
