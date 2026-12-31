"""Путь человека по инструменту: открыть файл, увидеть новое время, сделать файл, скачать его и оставить в проекте.

    python tools/try_tool.py examples/subtitle-shift --files examples/subtitle-shift/tests/samples --walk examples/subtitle-shift/tests/walk.py

``page`` — страница Студии, ``tool`` — страница инструмента в ней, ``shot("имя")`` — снимок. Кнопки и поля ищите по словам,
которые видит человек: если их не найти так, их не найдёт и он."""
from playwright.sync_api import expect


def walk(page, tool, shot):
    make = tool.get_by_role("button", name="Сделать файл")
    expect(make).to_be_disabled()
    tool.get_by_role("button", name="Выбрать файл").click()
    shot("picker")
    tool.get_by_text("ep1.srt").first.click()
    expect(tool.locator(".ss-cue")).to_have_count(3)
    expect(tool.locator(".ss-cue time").first).to_have_text("00:00:01,000 → 00:00:03,000")
    expect(make).to_be_disabled()   # сдвига ещё нет, делать нечего

    tool.get_by_label("Сдвинуть на, секунд").fill("-100")
    expect(tool.locator(".ss-order")).to_contain_text("реплик не останется")   # отказ словами, а не пустой файл
    tool.get_by_label("Сдвинуть на, секунд").fill("2.5")
    expect(tool.locator(".ss-cue time").first).to_have_text("00:00:03,500 → 00:00:05,500")
    make.click()
    expect(tool.locator(".ss-made")).to_contain_text("Готово", timeout=60_000)
    with page.expect_download() as got:
        tool.get_by_role("link", name="Скачать").click()
    assert got.value.suggested_filename == "ep1.srt"
    tool.get_by_role("button", name="Оставить в проекте").click()
    expect(tool.locator(".ss-made")).to_contain_text("В проекте")
    shot("kept")
