"""What a person typed is not lost (V-161), in real Chromium on a throwaway project without AI keys or network.

A draft waits while another task is ticked, another row, another tab or another document is opened; leaving it asks
first; a document changed by somebody else is not overwritten in silence; a draft is never replaced by the file.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from buildbible.onboarding import work  # noqa: E402
from buildbible.server.app import create_app  # noqa: E402
from studio_nav import open_project, open_tab  # noqa: E402

FILES = {
    'AGENTS.md': 'Queue: `TASKS.md`.\n',
    'TASKS.md': '# Очередь\n\n- [ ] **T1 Починить дверь.** Скрипит.\n- [ ] **T2 Покрасить забор.** Два слоя.\n- [ ] **T3 Вымыть окна.** Все.\n',
    'docs/README.md': '# Книга дома\n\nПервая глава.\n\n## Чердак\n\nПыльно.\n\nПодвал\n------\n\nСухо.\n',
    'docs/RULES.md': '# Правила\n\nНе бегать.\n',
}


def main() -> int:
    for key in list(os.environ):
        if key.endswith('API_KEY'):
            os.environ.pop(key)
    out = Path(os.environ.get('BB_E2E_OUT', str(ROOT / 'artifacts' / 'drafts')))
    out.mkdir(parents=True, exist_ok=True)
    checks, details, errors = {}, {}, []
    with tempfile.TemporaryDirectory(prefix='bb-drafts-e2e-', ignore_cleanup_errors=True) as temp:
        temp = Path(temp)
        os.environ['BUILDBIBLE_AGENT_HOME'] = str(temp / 'agent-home')
        (temp / 'no-clients').mkdir()
        os.environ['BUILDBIBLE_CLIENT_BIN_DIR'] = str(temp / 'no-clients')
        os.environ['CODEX_HOME'] = str(temp / 'agent-home' / '.codex')
        product, companion = temp / 'product', temp / 'companion'
        for rel, text in FILES.items():
            (product / rel).parent.mkdir(parents=True, exist_ok=True)
            (product / rel).write_text(text, encoding='utf-8', newline='\n')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        base = f'http://127.0.0.1:{port}'
        app = create_app(temp / 'bb.db')
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            time.sleep(0.1)
        try:
            with sync_playwright() as playwright:
                launch = {'args': ['--disable-background-networking']}
                if os.environ.get('BUILDBIBLE_CHROMIUM'):
                    launch['executable_path'] = os.environ['BUILDBIBLE_CHROMIUM']
                browser = playwright.chromium.launch(**launch)
                page = browser.new_context(service_workers='block', viewport={'width': 1440, 'height': 900}).new_page()
                page.on('pageerror', lambda e: errors.append(str(e)))
                answers = []  # what the next question of the browser is answered with, and what it said
                page.on('dialog', lambda d: (answers.append(d.message), d.accept() if page_says[0] else d.dismiss()))
                page_says = [False]
                page.goto(base + '/auth/bootstrap?code=' + app.state.session_mgr.issue_bootstrap_code())
                made = page.request.post(base + '/api/connected', data={'product': str(product), 'companion': str(companion)},
                                         headers={'Origin': base})
                assert made.ok, made.text()
                project = made.json()['project_id']
                page.reload()

                rows = page.locator('.pj-list[data-list="tasks"]')
                row = lambda key: rows.locator(f'.pj-row[data-id="{key}"]')  # noqa: E731
                detail = lambda key: page.locator(f'.cx-task[data-task-id="{key}"]')  # noqa: E731

                # ---- the tasks: a draft of an edit and of a new task live through a tick
                open_project(page, project, 'tasks')
                row('T2').locator('.pj-row-open').click()
                detail('T2').get_by_role('button', name='Править').click()
                area = detail('T2').get_by_label('Текст', exact=True)
                area.fill('**T2 Покрасить забор.** Три слоя, зелёным.')
                rows.get_by_role('button', name='+ Новая задача').click()
                new = rows.get_by_label('Что сделать и как понять, что готово')
                new.fill('Повесить качели')
                row('T3').locator('.pj-tick').click()
                expect(row('T3').locator('.pj-tick')).to_have_attribute('aria-checked', 'true')
                expect(area).to_have_value('**T2 Покрасить забор.** Три слоя, зелёным.')
                expect(new).to_have_value('Повесить качели')
                checks['a_tick_keeps_what_is_typed'] = '- [x] **T3' in (product / 'TASKS.md').read_text(encoding='utf-8')
                checks['the_tick_keeps_the_keyboard'] = page.evaluate("document.activeElement.classList.contains('pj-tick')")

                row('T1').locator('.pj-row-open').click()
                expect(detail('T1')).to_be_visible()
                expect(row('T2')).to_contain_text('есть несохранённый текст')
                page.screenshot(path=str(out / 'tasks-draft.png'))
                open_tab(page, 'docs')  # the page reads itself anew after the tick: not over a form being written
                page.wait_for_timeout(1500)
                open_tab(page, 'tasks')
                expect(new).to_have_value('Повесить качели')
                row('T2').locator('.pj-row-open').click()
                expect(area).to_have_value('**T2 Покрасить забор.** Три слоя, зелёным.')
                checks['another_row_and_another_tab_keep_it'] = True

                area.press('Escape')
                expect(area).to_be_visible()
                checks['escape_asks_before_throwing_away'] = answers[-1:] == ['Выбросить несохранённые правки?']
                detail('T2').get_by_role('button', name='Сохранить').click()
                expect(detail('T2')).to_contain_text('Три слоя, зелёным.')
                rows.get_by_role('button', name='Добавить задачу').click()
                expect(rows).to_contain_text('Повесить качели')
                expect(rows.locator('.cx-composer')).to_have_count(0)
                checks['both_are_saved_once'] = (product / 'TASKS.md').read_text(encoding='utf-8').count('Три слоя, зелёным.') == 1

                # ---- the book: one draft of a page, whatever is pressed
                open_tab(page, 'docs')
                sheet, shelf = page.locator('.bk-sheet'), page.locator('.bk-shelves')
                open_doc = lambda path: shelf.locator(f'.bk-doc[title="{path}"]').first.click()  # noqa: E731
                for closed in shelf.locator('details:not([open]) > summary').all():
                    closed.click()
                open_doc('docs/RULES.md')
                expect(sheet.get_by_role('heading', name='Правила')).to_be_visible()
                sheet.locator('.bk-head').get_by_role('button', name='Править').click()
                text = page.get_by_label('Текст документа docs/RULES.md')
                text.fill('# Правила\n\nМожно бегать.\n')
                open_doc('docs/README.md')
                expect(sheet.get_by_role('heading', name='Чердак')).to_be_visible()
                open_doc('docs/RULES.md')
                expect(sheet).to_contain_text('Здесь остался ваш несохранённый текст')
                sheet.locator('.bk-head').get_by_role('button', name='Править').click()
                expect(text).to_have_value('# Правила\n\nМожно бегать.\n')
                checks['edit_goes_on_with_the_draft'] = True

                # somebody else writes the file while the draft waits
                open_doc('docs/README.md')
                expect(sheet.get_by_role('heading', name='Чердак')).to_be_visible()
                (product / 'docs/RULES.md').write_text('# Правила\n\nНе бегать и не кричать.\n', encoding='utf-8', newline='\n')
                open_doc('docs/RULES.md')
                expect(sheet).to_contain_text('сам документ с тех пор изменился')
                sheet.get_by_role('button', name='Продолжить правку').click()
                sheet.get_by_role('button', name='Сохранить', exact=True).click()
                expect(sheet.get_by_role('button', name='Записать мой текст')).to_be_visible()
                checks['a_newer_file_is_not_overwritten_in_silence'] = 'не кричать' in (product / 'docs/RULES.md').read_text(encoding='utf-8')
                page.screenshot(path=str(out / 'book-conflict.png'))
                sheet.get_by_role('button', name='Записать мой текст').click()
                expect(sheet.get_by_role('button', name='История')).to_be_visible()
                checks['he_decides_which_text_stays'] = (product / 'docs/RULES.md').read_text(encoding='utf-8') == '# Правила\n\nМожно бегать.\n'

                # one section, left for another document
                open_doc('docs/README.md')
                expect(sheet.locator('.bk-pen')).to_have_count(2)  # an underlined heading has no pen of its own
                sheet.locator('.bk-pen').nth(1).click()
                part = sheet.get_by_label('Текст', exact=True)
                expect(part).to_have_value('Пыльно.')
                part.fill('Уже чисто.')
                open_doc('docs/RULES.md')
                expect(sheet.get_by_role('heading', name='Правила')).to_be_visible()
                open_doc('docs/README.md')
                sheet.get_by_role('button', name='Продолжить правку').click()
                whole = page.get_by_label('Текст документа docs/README.md')
                checks['a_section_left_unsaved_waits_in_the_page'] = whole.input_value() == FILES['docs/README.md'].replace('Пыльно.', 'Уже чисто.')
                sheet.get_by_role('button', name='Сохранить', exact=True).click()
                expect(sheet.get_by_role('button', name='История')).to_be_visible()
                checks['the_section_is_saved_with_the_page'] = (product / 'docs/README.md').read_text(encoding='utf-8') == FILES['docs/README.md'].replace('Пыльно.', 'Уже чисто.')

                # the open page is read anew when he comes back to the book
                open_tab(page, 'ideas')
                (product / 'docs/README.md').write_text('# Книга дома\n\nНовая глава.\n', encoding='utf-8', newline='\n')
                open_tab(page, 'docs')
                expect(sheet).to_contain_text('Новая глава.')
                checks['the_open_page_is_read_anew'] = True

                # ---- the project's registers cannot be read: the question of an agent still leads somewhere
                from buildbible.onboarding import runs  # noqa: F401 - the module the attention list reads
                page.route('**/registers', lambda r: r.fulfill(status=500, content_type='application/json', body='{"detail": "Файл занят"}'))
                work.take(companion, 'helper', 'T1')
                page.reload()
                open_project(page, project, 'questions')
                expect(page.locator('.pj-panel[data-panel="questions"]')).to_contain_text('Файл занят')
                page.get_by_role('button', name='Открыть основную страницу').click()
                checks['unread_registers_leave_a_way_to_answer'] = page.locator('#view-attention').is_visible()
                browser.close()
            checks['no_browser_errors'] = not errors
        except Exception as exc:
            checks['workflow_completed'] = False
            details['error'] = f'{type(exc).__name__}: {exc}'
            try:
                page.screenshot(path=str(out / 'failed.png'))
            except Exception:
                pass
        finally:
            server.should_exit = True
            thread.join(timeout=10)
    details['browser_errors'] = errors
    report = {'checks': checks, 'details': details}
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if checks and all(checks.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
