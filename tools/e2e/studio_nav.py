"""Walking the project page the way a person does: a section in the header first, then a tab inside it."""
from __future__ import annotations

from playwright.sync_api import Page, expect


def open_tab(page: Page, tab: str) -> None:
    """Show one tab of the project page. Only the tabs of the open section are on the screen, so the sections are
    tried one after another until the tab is there; a section with a single tab shows its panel at once. A narrow window
    keeps all of them in one list."""
    panel, button = page.locator(f'.pj-panel[data-panel="{tab}"]'), page.locator(f'.pj-tab[data-tab="{tab}"]')
    listed = page.locator('.pj-section-picker select')
    expect(page.locator('.pj-sec:visible, .pj-section-picker select:visible').first).to_be_visible()
    if listed.is_visible():
        listed.select_option(tab)
        expect(panel).to_be_visible()
        return
    for section in [None, *page.locator('.pj-sec').all()]:
        if section is not None:
            section.click()
        if button.is_visible():
            button.click()
        if panel.is_visible():
            return
    raise AssertionError(f'The project page has no tab "{tab}"')


def open_task(page: Page, task: str) -> None:
    """The page of a task among all of them, whatever became of it: the list opens on what is still to be done."""
    open_tab(page, 'tasks')
    page.locator('.pj-list[data-list="tasks"] [data-chip="all"]').click()
    row = page.locator(f'.pj-list[data-list="tasks"] .pj-row[data-id="{task}"]')
    if not page.locator(f'.cx-task[data-task-id="{task}"]').is_visible():
        row.click()
    expect(page.locator(f'.cx-task[data-task-id="{task}"]')).to_be_visible()


def open_list(page: Page) -> None:
    """The list of projects: it opens under the name at the top of the Studio."""
    if not page.locator('#project-switch').is_visible():
        page.locator('#project-button').click()
    expect(page.locator('#project-switch')).to_be_visible()


def open_places(page: Page) -> None:
    """«Добавить проекты», the last lines of the list."""
    open_list(page)
    page.locator('#project-switch [data-view="connected"]').click()


def open_project(page: Page, project: str, tab: str | None = None) -> None:
    open_list(page)
    page.locator(f'.nav-project[data-project="{project}"]').click()
    if tab:
        open_tab(page, tab)
