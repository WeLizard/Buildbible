"""The owner's bin on the review board (V-175) in real Chromium over a real Studio with a throwaway project: files really leave their
folders and come back, also while the page plays them.

    python -m pytest tools/e2e/review_bin_check.py -q -p no:cacheprovider
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import time
import wave
from datetime import date, timedelta

import pytest
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from studio_nav import open_project
from studio_stand import SIZES, edge_flaws, owner_page, running

WALK = "product:take/walk.webm"
# Two seconds of a moving square, recorded by the browser itself: no program has to be installed for it.
RECORD = """async () => {
  const canvas = Object.assign(document.createElement('canvas'), { width: 160, height: 120 }), g = canvas.getContext('2d');
  const tape = new MediaRecorder(canvas.captureStream(25), { mimeType: 'video/webm;codecs=vp8' }), parts = [];
  tape.ondataavailable = e => parts.push(e.data);
  const done = new Promise(ok => { tape.onstop = ok; });
  tape.start();
  for (let i = 0; i < 40; i += 1) { g.fillStyle = '#345'; g.fillRect(0, 0, 160, 120); g.fillStyle = '#fb4'; g.fillRect(i * 3, 40, 30, 30); await new Promise(ok => setTimeout(ok, 50)); }
  tape.stop(); await done;
  const bytes = new Uint8Array(await new Blob(parts).arrayBuffer());
  return btoa(Array.from(bytes, b => String.fromCharCode(b)).join(''));
}"""


def _png(shade, size=(160, 120)):
    out = io.BytesIO()
    Image.new("RGB", size, (shade, 120, 90)).save(out, format="PNG")
    return out.getvalue()


def _wav(seconds):
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(2)
        sound.setsampwidth(2)
        sound.setframerate(48000)
        sound.writeframes(bytes(int(48000 * seconds) * 4))
    return out.getvalue()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        opened = pw.chromium.launch(executable_path=os.environ.get("BUILDBIBLE_CHROMIUM") or None,
                                     args=["--mute-audio", "--disable-gpu"])
        yield opened
        opened.close()


@pytest.fixture(scope="module")
def film(browser):
    page = browser.new_page()
    data = base64.b64decode(page.evaluate(RECORD))
    page.close()
    return data


class Board:
    def __init__(self, base, page, product, companion, project):
        self.base, self.page, self.product, self.companion, self.project = base, page, product, companion, project
        self.frame = page.frame_locator(".tv-shop-frame")
        self.cards, self.slip, self.bin = self.frame.locator(".rb-card:not(.rb-slip)"), self.frame.locator(".rb-slip"), self.frame.locator(".rb-bin-button")
        self.window = self.frame.locator("dialog.rb-bin")

    def open(self):
        self.page.wait_for_function("() => window.BBTools?.shops?.().some(t => t.id === 'review-board')")
        self.page.evaluate("p => window.BBTools.openShop(window.BBTools.shops().find(t => t.id === 'review-board'), { project: p })", self.project)
        expect(self.cards.first).to_be_visible(timeout=15000)

    def open_owner_bin(self):
        menu = self.page.locator('.tv-actions [aria-haspopup="menu"]')
        expect(menu).to_be_visible()
        menu.click()
        self.page.get_by_role("menuitem", name="Корзина проекта").click()
        outer = self.page.locator("dialog.tv-owner-bin-dialog")
        expect(outer).to_be_visible(timeout=15000)
        frame = self.page.frame_locator("dialog.tv-owner-bin-dialog iframe")
        dialog = frame.locator("dialog.rb-bin")
        expect(dialog).to_be_visible(timeout=15000)
        return frame, dialog

    def card(self, key):
        return self.frame.locator(f'.rb-card[data-key="{key}"]')

    def kind(self, name):
        self.frame.get_by_role("group", name="Что смотреть").get_by_role("button", name=name).click()

    def act(self, action, **payload):
        answer = self.page.context.request.post(f"{self.base}/api/workbench/tools/review-board/action", headers={"Origin": self.base},
                                                data={"action": action, "payload": {"project_id": self.project, **payload}})
        assert answer.ok, answer.text()
        return answer.json()

    def think_again(self, key, verdict, comment):
        """What is accepted is marked anew only on purpose: the card does it by «Пересмотреть» (V-187)."""
        said = self.act("list_verdicts", attention=True)
        return self.act("save_verdict", item_key=key, verdict=verdict, comment=comment, reconsider=True,
                        review_token=said["attention"][key]["token"], seen_updated_at=said["verdicts"][key]["updated_at"])

    def files(self):
        return {p.relative_to(self.product).as_posix(): p.read_bytes() for p in self.product.rglob("*") if p.is_file()}


@pytest.fixture
def board(browser, film, tmp_path):
    files = {"AGENTS.md": b"Rules.\n", "take/walk.webm": film, "take/walk_compare.webm": film, "take/walk.webm.meta": b"guid", "take/cuts.jpg": _png(200),
             **{f"take/f_{i:04}.png": _png(60 + i) for i in range(12)}, "other/run.webm": film, "voice/line.wav": _wav(200), "pictures/tree.png": _png(30)}
    with running(tmp_path) as studio, owner_page(browser, studio, tmp_path / "product", tmp_path / "companion", files) as (page, project):
        open_project(page, project)
        made = Board(studio[1], page, tmp_path / "product", tmp_path / "companion", project)
        made.open()
        expect(made.cards).to_have_count(2)
        yield made


def _cutoff_tomorrow():
    return (date.today() + timedelta(days=1)).isoformat()


def _accepted_replacement(board, code="c01"):
    """Two real mapped iterations: an old accepted file and its newer accepted replacement."""
    product = board.product
    (product / "docs").mkdir(exist_ok=True)
    (product / "docs/review-board.json").write_text(json.dumps({
        "stages": ["Review"], "tracks": [{"prefix": "c", "title": "CAD", "folders": [["review"]]}]
    }), encoding="utf-8")
    folder = product / "review"
    folder.mkdir(exist_ok=True)
    old = f"product:review/{code}_panel_v01.mp4"
    new = f"product:review/{code}_panel_v02.mp4"
    for key, content, stamp in ((old, b"accepted old version", 1_000), (new, b"accepted new version", 2_000)):
        file = product / key.partition(":")[2]
        file.write_bytes(content)
        os.utime(file, (stamp, stamp))
        answer = board.act("save_verdict", item_key=key, verdict="like", comment="Принято")
        assert answer["entry"].get("verdict") == "like", answer
    return old, new


def _plan_row(dialog, path):
    row = dialog.locator(".rb-bin-plan-row").filter(has_text=path)
    expect(row).to_have_count(1)
    return row


def _run_all_plan(dialog, day):
    dialog.locator('input[type="date"]').fill(day)
    dialog.get_by_role("button", name="Рассчитать кандидатов").click()
    expect(dialog.locator(".rb-bin-plan-list")).to_be_visible(timeout=20000)


def test_upper_workshop_menu_opens_bin_without_running_a_plan(board):
    actions = []

    def saw_request(request):
        try:
            action = json.loads(request.post_data or "{}").get("action")
        except (TypeError, ValueError):
            action = None
        if action:
            actions.append(action)

    board.page.on("request", saw_request)
    _, dialog = board.open_owner_bin()
    expect(dialog).to_contain_text("Файлы останутся на месте.")
    expect(dialog).to_contain_text("В корзине пусто.")
    assert "list_bin" in actions and "plan_bin" not in actions
    assert board.page.locator("dialog.tv-owner-bin-dialog iframe").get_attribute("src").find("view=owner-bin") >= 0
    board.page.keyboard.press("Escape")
    expect(board.page.locator("dialog.tv-owner-bin-dialog")).to_have_count(0)
    expect(board.cards.first).to_be_visible()


def test_card_and_tab_preflights_protect_unverified_related_files(board):
    before = board.files()
    card = board.card(WALK)
    card.get_by_role("button", name="В корзину").click()
    expect(card.locator(".rb-status")).to_contain_text("Не убралось", timeout=15000)
    expect(card).to_be_visible()
    assert board.files() == before, "a blocked card must leave every tab and source file in place"
    assert "Связанные файлы карточки защищены" in card.locator(".rb-status").inner_text()

    tabs = card.get_by_role("group", name="Что показать").get_by_role("button")
    count_before = tabs.count()
    tabs.filter(has_text="Сравнение").click()
    card.locator(".rb-about").click()
    about = board.frame.get_by_role("dialog", name=re.compile("О файле"))
    about.get_by_role("button", name="В корзину").click()
    expect(card.locator(".rb-status")).to_contain_text("Не убралось", timeout=15000)
    expect(tabs).to_have_count(count_before)
    assert board.files() == before, "a protected tab cannot remove any part of the revision"
    expect(board.slip).to_have_count(0)


def test_dry_run_and_explicit_confirmation_move_only_a_live_checked_candidate(board):
    from buildbible.onboarding import changes
    old, new = _accepted_replacement(board)
    changes._record(board.companion, "agent:studio", "take", "another_task", "отдельная работа")
    original = board.product / old.partition(":")[2]
    replacement = board.product / new.partition(":")[2]
    day = _cutoff_tomorrow()
    _, dialog = board.open_owner_bin()
    _run_all_plan(dialog, day)

    summary = dialog.locator("summary").filter(has_text="Задачи без найденных связей")
    expect(summary).to_be_visible()
    summary.click()
    expect(dialog.locator("details.k-note")).to_contain_text("another_task")
    if os.environ.get("BUILDBIBLE_SHOTS"):
        board.page.screenshot(path=os.path.join(os.environ["BUILDBIBLE_SHOTS"], "bin-scope.png"))
    candidate = _plan_row(dialog, old.partition(":")[2])
    expect(candidate).to_have_class(re.compile("is-confirm"))
    expect(candidate).to_contain_text("Связи и замена")
    expect(candidate.locator('input[type="checkbox"]')).not_to_be_checked()
    assert original.is_file() and replacement.is_file(), "the dry-run has no side effects"
    candidate.locator('input[type="checkbox"]').check()
    dialog.get_by_role("button", name=re.compile("Пересчитать выбранное")).click()
    final = dialog.locator(".rb-bin-final")
    expect(final.get_by_role("button", name=re.compile("Перенести"))).to_be_enabled(timeout=20000)
    assert original.is_file() and replacement.is_file(), "the second plan also has no side effects"

    final.get_by_role("button", name=re.compile("Перенести")).click()
    rows = dialog.locator(".rb-bin-row")
    expect(rows).to_have_count(1, timeout=15000)
    assert not original.exists() and replacement.read_bytes() == b"accepted new version"
    rows.get_by_role("button", name="Вернуть").click()
    expect(rows).to_have_count(0, timeout=15000)
    assert original.read_bytes() == b"accepted old version"
    board.page.keyboard.press("Escape")
    expect(board.page.locator("dialog.tv-owner-bin-dialog")).to_have_count(0)
    expect(board.cards.first).to_be_visible(), "closing the bin returns to the same review screen"


def test_new_dependency_after_selection_unlocks_recalculation(board):
    old, new = _accepted_replacement(board)
    _, dialog = board.open_owner_bin()
    _run_all_plan(dialog, _cutoff_tomorrow())
    _plan_row(dialog, old.partition(":")[2]).locator('input[type="checkbox"]').check()
    board.think_again(new, "rework", "Ещё нужна проверка")
    dialog.get_by_role("button", name=re.compile("Пересчитать выбранное")).click()
    expect(dialog.locator('[role="status"]')).to_contain_text("исключила защищённые", timeout=15000)
    expect(dialog.locator(".rb-bin-final")).to_have_count(0)
    expect(dialog.get_by_role("button", name="Рассчитать кандидатов")).to_be_enabled()
    expect(dialog.locator('input[type="date"]')).to_be_enabled()
    assert (board.product / old.partition(":")[2]).is_file()


def test_bin_in_review_and_project_header_is_the_same_and_burn_requires_confirmation(board):
    old, new = _accepted_replacement(board)
    query = dict(keys=[old], verdict="all", before=_cutoff_tomorrow() + "T00:00:00Z")
    plan = board.act("plan_bin", **query)
    entry = board.act("bin_file", **query, token=plan["token"], confirm_external=True)["item"]["id"]
    board.bin.click()
    row = board.window.locator(".rb-bin-row")
    expect(row).to_have_count(1)
    row.get_by_role("button", name="Удалить навсегда").click()
    row.get_by_role("button", name="Не удалять").click()
    assert board.act("list_bin")["items"][0]["id"] == entry
    board.page.keyboard.press("Escape")
    expect(board.window).to_have_count(0)
    board.page.locator(".tv-actions .tv-close").click()
    board.page.locator(".tb-acts .tb-bin").click()
    frame = board.page.frame_locator("dialog.tv-owner-bin-dialog iframe")
    row = frame.locator(".rb-bin-row")
    expect(row).to_contain_text(old.partition(":")[2])
    row.get_by_role("button", name="Удалить навсегда").click()
    row.get_by_role("button", name="Удалить", exact=True).click()
    expect(frame.locator("dialog.rb-bin")).to_contain_text("В корзине пусто.", timeout=15000)
    assert not board.act("list_bin")["items"]
    assert (board.product / new.partition(":")[2]).read_bytes() == b"accepted new version"


def test_preflight_token_rejects_a_changed_replacement_without_moving_files(board):
    old, new = _accepted_replacement(board, "c02")
    original = board.product / old.partition(":")[2]
    day = _cutoff_tomorrow()
    _, dialog = board.open_owner_bin()
    _run_all_plan(dialog, day)
    candidate = _plan_row(dialog, old.partition(":")[2])
    candidate.locator('input[type="checkbox"]').check()
    dialog.get_by_role("button", name=re.compile("Пересчитать выбранное")).click()
    final = dialog.locator(".rb-bin-final")
    expect(final.get_by_role("button", name=re.compile("Перенести"))).to_be_enabled(timeout=20000)

    changed = board.think_again(new, "rework", "проверка гонки")
    assert changed["entry"].get("verdict") == "rework", changed
    final.get_by_role("button", name=re.compile("Перенести")).click()
    expect(dialog.locator('[role="status"]')).to_contain_text("Перенос не выполнен", timeout=15000)
    assert original.is_file(), "the server must reject a stale preflight token"
    assert not list((board.companion / ".bin").glob("*/item.json"))


def test_changed_date_discards_a_late_plan_response(board):
    day = _cutoff_tomorrow()
    _, dialog = board.open_owner_bin()
    pending = []

    def hold_first_plan(route):
        try:
            action = route.request.post_data_json.get("action")
        except (AttributeError, ValueError):
            action = ""
        if action == "plan_bin" and not pending:
            pending.append(route)
        else:
            route.continue_()

    board.page.route("**/review-board/action", hold_first_plan)
    dialog.locator('input[type="date"]').fill(day)
    dialog.get_by_role("button", name="Рассчитать кандидатов").click()
    for _ in range(50):
        if pending:
            break
        board.page.wait_for_timeout(100)
    assert pending, "the first read-only calculation reached the real route"
    next_day = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    dialog.locator('input[type="date"]').fill(next_day)
    expect(dialog.locator(".rb-bin-plan-list")).to_have_count(0)
    pending.pop().continue_()
    expect(dialog.locator('[role="status"]')).to_contain_text("Условия изменились", timeout=15000)
    board.page.unroute("**/review-board/action", hold_first_plan)
    dialog.get_by_role("button", name="Рассчитать кандидатов").click()
    expect(dialog.locator(".rb-bin-plan-list")).to_be_visible(timeout=20000)


def test_plan_rows_are_paged_by_40_and_fit_small_windows(board):
    for i in range(45):
        (board.product / "take" / f"batch_{i:02}_turn.webm").write_bytes(b"not reviewed")
    _, dialog = board.open_owner_bin()
    for width, height in [*SIZES, (1366, 768), (360, 740)]:
        board.page.set_viewport_size({"width": width, "height": height})
        board.page.wait_for_timeout(100)
        outer = board.page.locator("dialog.tv-owner-bin-dialog")
        assert outer.evaluate("d => { const r = d.getBoundingClientRect(); return r.left >= -1 && r.right <= innerWidth + 1; }"), width
        assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth"), width
        assert not edge_flaws(board.page), width
    day = _cutoff_tomorrow()
    _run_all_plan(dialog, day)
    entries = dialog.locator(".rb-bin-plan-row")
    expect(entries).to_have_count(40)
    dialog.get_by_role("button", name=re.compile("Показать ещё")).click()
    expect(entries).to_have_count(len([p for p in board.files() if p.endswith((".webm", ".png", ".jpg", ".wav"))]))
    large = entries.filter(has_text="voice/line.wav")
    expect(large).to_contain_text("МБ")


def test_temporary_bin_from_workshop_verifies_and_restores_only_job_input(board):
    import shutil
    from datetime import datetime, timezone
    from buildbible.onboarding import changes, jobs

    companion = board.companion
    asset = jobs.import_asset(companion, "owner", "video-copy", "product", "take/walk.webm")
    original, job = companion / asset["file"], "j-" + "a" * 24
    folder = companion / "jobs" / job
    copy = folder / "in" / "video" / original.name
    copy.parent.mkdir(parents=True)
    shutil.copy2(original, copy)
    output = folder / "out" / "preview.webm"
    output.parent.mkdir()
    output.write_bytes(b"synthetic-result")
    manifest = {"id": job, "at": datetime.now(timezone.utc).isoformat(), "operation": "video-preview",
                "inputs": {"video": {"asset": "video-copy", "sha": asset["sha"]}}}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for kind in ("job_started", "job_running"):
        changes._record(companion, "owner", kind, None, "test", ref=job, operation=manifest["operation"])
    changes._record(companion, "owner", "job_preview", None, "test", ref=job,
                    outputs={"preview": {"file": "out/preview.webm", "sha": jobs.sha_file(output)}})
    _, dialog = board.open_owner_bin()
    temporary = dialog.locator('button[data-scope="temporary"]')
    temporary.click()
    expect(dialog.locator("select")).to_have_count(0)
    _run_all_plan(dialog, _cutoff_tomorrow())
    row = dialog.locator(".rb-bin-plan-row")
    expect(row.locator(".rb-bin-copy-match")).to_be_visible()
    expect(row.locator("input")).to_be_checked()
    row.locator("summary").click()
    expect(row.locator("details")).to_contain_text(asset["sha"])
    row.locator("summary").click()
    assert copy.read_bytes() == original.read_bytes()
    size = board.page.viewport_size
    for width, height, suffix in [(1440, 900, ""), (390, 844, "-mobile")]:
        board.page.set_viewport_size({"width": width, "height": height})
        expect(temporary).to_be_visible()
        assert dialog.evaluate("node => node.scrollWidth <= node.clientWidth + 1")
        if os.environ.get("BUILDBIBLE_SHOTS"):
            board.page.screenshot(path=os.path.join(os.environ["BUILDBIBLE_SHOTS"], f"bin-temporary{suffix}.png"))
    board.page.set_viewport_size(size)
    confirm = dialog.get_by_role("button", name=re.compile("Пересчитать выбранное"))
    confirm.click()
    transfer = dialog.locator(".rb-bin-final").get_by_role("button", name=re.compile("Перенести"))
    expect(transfer).to_be_enabled(timeout=15000)
    dialog.locator('button[data-scope="materials"]').click()
    expect(transfer).to_have_count(0)
    expect(row).to_have_count(0)
    temporary.click()
    _run_all_plan(dialog, _cutoff_tomorrow())
    confirm.click()
    transfer.click()
    archived = dialog.locator(".rb-bin-row")
    expect(archived).to_have_count(1, timeout=15000)
    assert not copy.exists() and output.is_file() and original.is_file()
    archived.get_by_role("button", name="Вернуть").click()
    expect(archived).to_have_count(0, timeout=15000)
    assert copy.read_bytes() == original.read_bytes() == (board.product / "take/walk.webm").read_bytes()
