"""Owner-facing Motion Studio action-plan smoke, on two disposable projects."""
from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from buildbible.server.app import create_app

FIXTURE = {
    'title': 'Fixture library',
    'sections': [{'id': 'props', 'short': 'Actions', 'nodes': [
        {'id': 'stand', 'name': 'Stand', 'next': ['glass']},
        {'id': 'glass', 'name': 'Lift glass', 'next': ['hold'], 'subnodes': [
            {'id': 'glass-slow', 'name': 'Lift slowly'}]},
        {'id': 'hold', 'name': 'Hold', 'next': ['stand']},
    ]}],
}


def open_plan(page, url):
    page.goto(url)
    page.get_by_role('button', name='Game').first.click(timeout=20000)  # the menu under the project's name
    page.get_by_role('button', name='План действий', exact=True).click()
    plan = page.get_by_role('dialog', name='План действий: Game')
    expect(plan).to_be_visible()
    return plan


def run(base, app, temp, fixture_sha):
    with sync_playwright() as pw:
        launch = {'headless': True, 'args': ['--disable-background-networking']}
        executable = os.environ.get('BUILDBIBLE_CHROMIUM')
        if executable:
            launch['executable_path'] = executable
        browser = pw.chromium.launch(**launch)
        context = browser.new_context(service_workers='block', viewport={'width': 1440, 'height': 850})
        origin = urlsplit(base)
        context.route('**/*', lambda route: route.continue_()
                      if urlsplit(route.request.url).netloc == origin.netloc else route.abort())
        page = context.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(base + '/auth/bootstrap?code=' + app.state.session_mgr.issue_bootstrap_code())

        project = {}
        for name in ('Game', 'Library'):
            made = context.request.post(base + '/api/connected', headers={'Origin': base}, data={
                'name': name, 'product': str(temp / name), 'companion': str(temp / (name + '-comp')),
            })
            assert made.ok, (made.status, made.text())
            project[name] = made.json()['project_id']
        api = f'{base}/api/connected/{project["Game"]}'
        wb = lambda: context.request.get(api + '/workbench').json()
        url = f'{base}/api/workbench/ui/motion-studio/index.html?project={project["Game"]}'
        dialog = open_plan(page, url)
        dialog.get_by_text('Откуда взять библиотеку', exact=True).click()
        dialog.get_by_label('Проект с библиотекой').select_option(project['Library'])
        dialog.get_by_label('JSON в проекте-источнике').fill('motion-library.json')
        dialog.get_by_role('button', name='Читать из проекта', exact=True).click()
        expect(dialog.get_by_role('status')).to_contain_text('Fixture library')
        dialog.get_by_role('checkbox', name='Lift glass', exact=True).check()
        dialog.get_by_role('checkbox', name='Hold', exact=True).check()
        dialog.get_by_role('button', name='Добавить выбранные').click()
        expect(dialog.get_by_role('button', name='Lift glass', exact=True)).to_be_visible()
        expect(dialog.get_by_role('button', name='Stand', exact=True)).to_have_count(0)
        expect(dialog.get_by_role('button', name='Lift slowly', exact=True)).to_have_count(0)
        dialog.get_by_label('Начало', exact=True).fill('Ready near the table')
        dialog.get_by_label('Ключевые позы, по одной на строку').fill('Reach\nContact')
        dialog.get_by_label('Выходы и условия, по одному на строку').fill('Hold\nCancel before contact')
        dialog.get_by_label('Выбранные ракурсы и материалы, по одному на строку').fill('Hand top')
        dialog.get_by_role('checkbox', name='Кисти и пальцы').check()
        dialog.get_by_role('checkbox', name='Предмет', exact=True).check()
        slot = dialog.get_by_label('Состояние в наборе для игры')
        slot_id = slot.locator('option').nth(1).get_attribute('value')
        slot.select_option(slot_id)
        dialog.get_by_role('button', name='Сохранить в проект').click()
        expect(dialog.get_by_role('status')).to_contain_text('Сохранено в проекте')

        asset = next(a for a in wb()['assets'] if a['asset'] == 'motion-action-plan')
        data = context.request.get(api + '/file', params={'root': 'companion', 'path': asset['file']}).json()
        assert [a['source']['node'] for a in data['actions']] == ['glass', 'hold']
        assert all(a['source']['sha'] == fixture_sha and a['binding'] is None for a in data['actions'])
        assert len(data['edges']) == 1
        check = data['actions'][0]
        assert check['keys'] == ['Reach', 'Contact'] and check['exits'] == ['Hold', 'Cancel before contact']
        assert check['channels'] == ['hands', 'object'] and check['slot'] == slot_id
        expect(dialog.get_by_role('button', name='Открыть в наборе')).to_be_enabled()
        dialog.get_by_role('button', name='Открыть в наборе').click()
        expect(dialog).to_have_count(0)

        first = open_plan(page, url)
        expect(first.get_by_label('Начало', exact=True)).to_have_value('Ready near the table')
        stale_page = context.new_page()
        stale_page.on('pageerror', lambda error: errors.append(str(error)))
        stale = open_plan(stale_page, url)
        expect(stale.get_by_label('Начало', exact=True)).to_have_value('Ready near the table')
        first.get_by_label('Начало', exact=True).fill('New accepted draft text')
        first.get_by_role('button', name='Сохранить в проект').click()
        expect(first.get_by_role('status')).to_contain_text('Сохранено в проекте')
        stale.get_by_label('Начало', exact=True).fill('Unsaved competing draft')
        with stale_page.expect_response(lambda r: r.request.method == 'POST' and r.url.endswith('/assets/upload')) as save:
            stale.get_by_role('button', name='Сохранить в проект').click()
        assert save.value.status == 409
        expect(stale.get_by_role('status')).to_contain_text('в другой вкладке')
        expect(stale.get_by_label('Начало', exact=True)).to_have_value('Unsaved competing draft')
        latest = next(a for a in wb()['assets'] if a['asset'] == 'motion-action-plan')
        assert latest['generation'] == asset['generation'] + 1
        assert context.request.get(api + '/file', params={
            'root': 'companion', 'path': latest['file'],
        }).json()['actions'][0]['start'] == 'New accepted draft text'
        assert (temp / 'Game' / 'TASKS.md').read_bytes() == b'- [ ] **T1 Fixture.**\n'
        assert fixture_sha == hashlib.sha256((temp / 'Library' / 'motion-library.json').read_bytes()).hexdigest()
        assert not errors, errors
        print('Motion Studio browser smoke: cross-project library, only selected actions, no controller, '
              'owner CAS, reload, stale-tab 409, slot navigation, source unchanged')
        browser.close()


def main():
    with tempfile.TemporaryDirectory(prefix='bb-motion-plan-') as name:
        temp = Path(name)
        os.environ['BUILDBIBLE_STATE_DIR'] = str(temp / 'state')
        os.environ['BUILDBIBLE_AGENT_HOME'] = str(temp / 'agent-home')
        os.environ['CODEX_HOME'] = str(temp / 'agent-home' / '.codex')
        no_clients = temp / 'no-clients'
        no_clients.mkdir()
        os.environ['BUILDBIBLE_CLIENT_BIN_DIR'] = str(no_clients)
        for folder in ('Game', 'Library'):
            project = temp / folder
            project.mkdir()
            (project / 'TASKS.md').write_bytes(b'- [ ] **T1 Fixture.**\n')
        raw = json.dumps(FIXTURE).encode()
        (temp / 'Library' / 'motion-library.json').write_bytes(raw)
        app = create_app(temp / 'state' / 'bb.db')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.1)
            assert server.started, 'Disposable application did not start'
            run(f'http://127.0.0.1:{port}', app, temp, hashlib.sha256(raw).hexdigest())
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == '__main__':
    main()
