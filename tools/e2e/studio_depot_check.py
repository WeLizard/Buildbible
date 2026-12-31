"""D.4: real Chromium discovers projects in the owner's places and relinks selected projects.

Only this driver moves the disposable fixtures. Studio must leave every product
unchanged, keep its existing companion/history, and work without AI or a network.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from urllib.parse import urlsplit

import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from buildbible.server.app import create_app
from buildbible.onboarding.route import set_route
from studio_nav import open_list, open_places, open_project, open_tab, open_task


def open_move(page):
    """The rare «folder moved» action lives in the project head's menu."""
    page.locator('#cx-detail .tb-more').click()
    page.get_by_role('menuitem', name='Папка проекта переехала…', exact=True).click()


def snapshot(root):
    """Include git metadata and empty directories, without following links."""
    result = {}
    for path in sorted(root.rglob('*')):
        key = path.relative_to(root).as_posix()
        if path.is_symlink():
            result[key] = 'link:' + os.readlink(path)
        elif path.is_dir():
            result[key] = 'directory'
        elif path.is_file():
            result[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def git(root, *arguments):
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0')
    subprocess.run(['git', '-c', 'user.name=Depot fixture', '-c', 'user.email=fixture@example.invalid',
                    '-c', 'core.hooksPath=' + os.devnull, *arguments], cwd=root, env=env,
                   check=True, capture_output=True, timeout=20)


def pp(path) -> str:
    """The server reports paths with forward slashes on every system."""
    return Path(path).as_posix()


def shown(path, whole=True):
    """A path as the page shows it: the system's own separators are fine too."""
    body = re.escape(pp(path)).replace('/', r'[\\/]')
    return re.compile('^' + body + '$' if whole else body)


def project(path, *, repository=False):
    path.mkdir(parents=True)
    (path / 'TASKS.md').write_text('- [ ] **T1 Проверить проект после переезда.**\n', encoding='utf-8')
    (path / 'AGENTS.md').write_text('Очередь: `TASKS.md`.\n', encoding='utf-8')
    (path / 'package.json').write_text('{"name":"depot-fixture","private":true}\n', encoding='utf-8')
    if repository:
        git(path, 'init', '-q')
        git(path, 'add', '-A')
        git(path, 'commit', '-qm', 'Fixture history')
        git(path, 'remote', 'add', 'origin', 'https://example.invalid/owner/depot-fixture.git')
    return path


def main():
    for key in list(os.environ):
        if key.endswith('API_KEY'):
            os.environ.pop(key)
    output = Path(os.environ.get('BB_DEPOT_E2E_OUT', str(ROOT / 'artifacts/project-depot')))
    output.mkdir(parents=True, exist_ok=True)
    for name in ('report.json', 'depot-overview.png', 'depot-after-move.png', 'depot-failure.png', 'depot-places-1280.png'):
        (output / name).unlink(missing_ok=True)
    checks, details, errors, external = {}, {}, [], []
    original_connect = socket.socket.connect

    def local_only(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ('127.0.0.1', '::1'):
            external.append('server:' + str(address))
            raise OSError('External requests forbidden in the depot test')
        return original_connect(sock, address)

    with tempfile.TemporaryDirectory(prefix='bb-depot-e2e-') as folder:
        temp = Path(folder)
        # Never the real agent home or clients (the project page reads them).
        (temp / 'no-clients').mkdir()
        os.environ.update(BUILDBIBLE_AGENT_HOME=str(temp / 'agent-home'), CODEX_HOME=str(temp / 'agent-home' / '.codex'),
                          BUILDBIBLE_CLIENT_BIN_DIR=str(temp / 'no-clients'))
        depot = temp / 'depot'
        git_product = project(depot / 'git-project', repository=True)
        plain = project(depot / 'plain-project')
        group = depot / 'collection'
        first = project(group / 'first-root')
        xss = project(group / ("&lt;img src=x onerror=window.__depot_xss=1&gt;" if os.name == 'nt' else '<img src=x onerror=window.__depot_xss=1>'))
        ignored = [project(depot / 'node_modules/hidden-package'),
                   project(depot / '_buildbible/existing-companion')]
        private = project(temp / 'private-outside-depot')
        (private / 'private.txt').write_text('Synthetic private sentinel, never a real owner file.\n', encoding='utf-8')
        link = depot / 'linked-private'
        try:
            link.symlink_to(private, target_is_directory=True)
        except OSError:  # Windows without the symlink privilege: a junction is the same escape route
            subprocess.run(['cmd', '/c', 'mklink', '/J', os.path.normpath(link), os.path.normpath(private)], check=True, capture_output=True)
        outside = project(temp / 'external-project')
        wrong_git = temp / 'wrong-origin'
        shutil.copytree(git_product, wrong_git)
        git(wrong_git, 'remote', 'set-url', 'origin', 'https://example.invalid/other/foreign.git')
        products = [git_product, plain, first, xss, *ignored, private, outside, wrong_git]
        before = {path: snapshot(path) for path in products}
        locations = {path: path for path in products}
        depot_before = snapshot(depot)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        base, server, thread, page = f'http://127.0.0.1:{port}', None, None, None
        socket.socket.connect = local_only
        try:
            app = create_app(temp / 'state/buildbible.db')
            server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port,
                                                  log_level='warning', access_log=False))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.1)
            if not server.started:
                raise RuntimeError('Depot test server did not start')
            with sync_playwright() as playwright:
                launch: dict = {'args': ['--disable-background-networking']}
                if os.environ.get('BUILDBIBLE_CHROMIUM'):
                    launch['executable_path'] = os.environ['BUILDBIBLE_CHROMIUM']
                browser = playwright.chromium.launch(**launch)
                context = browser.new_context(service_workers='block', viewport={'width': 1440, 'height': 1100})

                def network(route):
                    url = urlsplit(route.request.url)
                    if url.hostname == '127.0.0.1' and url.port == port:
                        route.continue_()
                    else:
                        external.append('browser:' + (url.hostname or 'unknown'))
                        route.abort()

                def api(path, payload=None):
                    response = (context.request.get(base + path) if payload is None else
                                context.request.post(base + path, data=payload, headers={'Origin': base}))
                    assert response.ok, f'{path}: {response.status} {response.text()[:400]}'
                    return response.json()

                def response_for(path, method):
                    return lambda response: response.url == base + path and response.request.method == method

                def row(path):
                    return page.locator('#cx-depot .cx-depot-row').filter(has=page.get_by_text(path.name, exact=True))

                def pick_folder(target):
                    """Use the real picker, through its drives, folder rows and choose button."""
                    dialog = page.get_by_role('dialog', name='Выбор папки', exact=True)
                    expect(dialog).to_be_visible()
                    root = Path(target.anchor)
                    dialog.locator('.fp-drive').filter(has_text=re.compile('^' + re.escape(str(root).rstrip(chr(92) + '/') or str(root)) + '$')).click()
                    expect(dialog.locator('.fp-current-path')).to_have_text(str(root))
                    for component in target.parts[1:]:
                        entry = dialog.locator('.fp-open').filter(
                            has=page.locator('.fp-name > span').filter(has_text=re.compile('^' + re.escape(component) + '$')))
                        entry.click()
                        root = root / component
                        expect(dialog.locator('.fp-current-path')).to_have_text(str(root))
                    dialog.get_by_role('button', name='Выбрать эту папку', exact=True).click()
                    expect(dialog).not_to_be_visible()

                page = context.new_page()
                page.on('pageerror', lambda error: errors.append(str(error)))
                context.route('**/*', network)
                page.goto(base + '/auth/bootstrap?code=' + app.state.session_mgr.issue_bootstrap_code())
                places = page.locator('#cx-places')
                # A new Studio opens on the first steps; whoever skips them gets one question and one button.
                steps = page.locator('#first-steps')
                expect(steps.get_by_role('heading', name='Первые шаги', exact=True)).to_be_visible()
                steps.get_by_role('button', name='Пропустить и открыть Студию', exact=True).click()
                expect(places.locator('.pl-empty')).to_be_visible()
                checks['Новая Студия открывает «Первые шаги»; их можно пропустить и сразу добавить папку'] = True
                places.get_by_role('button', name='Выбрать папку…', exact=True).click()
                with page.expect_response(response_for('/api/places', 'POST')) as saved:
                    pick_folder(depot)
                assert saved.value.ok and Path(saved.value.json()['depot']) == depot.resolve()
                assert [place['kind'] for place in saved.value.json()['places']] == ['projects']
                panel = page.locator('#cx-depot')
                overview = api('/api/depot')
                expected_paths = {str(path) for path in (git_product, plain, first, xss)}
                assert {entry['path'] for entry in overview['found']} == expected_paths
                assert {entry['group'] for entry in overview['found'] if entry['path'] in (str(first), str(xss))} == {group.name}
                assert all(entry['connected'] is None for entry in overview['found'])
                assert next(entry for entry in overview['found'] if entry['path'] == str(git_product))['git']
                assert not next(entry for entry in overview['found'] if entry['path'] == str(plain))['git']
                expect(panel.locator('.cx-depot-row')).to_have_count(4)
                expect(panel.locator('.cx-depot-group').filter(has=page.get_by_text(group.name, exact=True))).to_be_visible()
                expect(row(xss)).to_contain_text(xss.name)
                expect(row(xss).locator('img, script')).to_have_count(0)
                assert api('/api/connected') == [] and snapshot(depot) == depot_before
                checks['Обзор находит проекты Git, обычную папку и группу; сам ничего не подключает'] = True
                checks['Зависимости, служебные папки и ссылки не предлагаются как проекты'] = True
                for path in (git_product, plain, first, xss):
                    expect(row(path).get_by_role('checkbox')).not_to_be_checked()
                expect(panel.get_by_role('button', name='Отметьте проекты, которые подключить', exact=True)).to_be_disabled()
                panel.evaluate("node => node.scrollIntoView({block: 'start'})")
                page.screenshot(path=str(output / 'depot-overview.png'), full_page=True)

                panel.get_by_role('button', name='Отметить все новые', exact=True).click()
                for path in (git_product, plain, first, xss):
                    expect(row(path).get_by_role('checkbox')).to_be_checked()
                panel.get_by_role('button', name='Снять все отметки', exact=True).click()
                group_panel = panel.locator('.cx-depot-group').filter(has=page.get_by_text(group.name, exact=True))
                group_panel.get_by_role('button', name='отметить все в группе', exact=True).click()
                for path in (first, xss):
                    expect(row(path).get_by_role('checkbox')).to_be_checked()
                for path in (git_product, plain):
                    expect(row(path).get_by_role('checkbox')).not_to_be_checked()
                group_panel.get_by_role('button', name='снять', exact=True).click()
                checks['Счётчик, общие отметки и отметки группы не подключают проекты без решения'] = api('/api/connected') == []
                for path in (git_product, plain):
                    row(path).get_by_role('checkbox').check()
                panel.get_by_role('button', name=re.compile('^Подключить отмеченные')).click()
                expect(page.locator('#nav-projects .nav-project')).to_have_count(2)
                # After a connect the project page opens by itself and the places screen goes away.
                expect(places).to_be_hidden()
                expect(page.locator('#cx-detail .tb-title')).to_have_text(plain.name)
                expect(page.locator('#nav-projects .nav-project.active')).to_have_count(1)
                checks['После подключения меню «Мои проекты» показывает проекты и открывается страница проекта'] = True
                connected = api('/api/connected')
                assert {item['product'] for item in connected} == {pp(git_product), pp(plain)}, ([item['product'] for item in connected], pp(git_product), pp(plain))
                by_path = {item['product']: item for item in connected}
                for path in (git_product, plain):
                    assert Path(by_path[pp(path)]['companion']) == depot / '_buildbible' / path.name
                checks['Подключаются только выбранные проекты; спутники создаются в общей служебной папке'] = True

                open_places(page)
                places.get_by_role('button', name='+ Добавить место', exact=True).click()
                with page.expect_response(response_for('/api/places', 'POST')) as placed:
                    pick_folder(outside)
                assert [place['kind'] for place in placed.value.json()['places']] == ['projects', 'project']
                expect(places.locator('.pl-place')).to_have_count(2)
                row(outside).get_by_role('checkbox').check()
                with page.expect_response(response_for('/api/connected', 'POST')) as added:
                    panel.get_by_role('button', name='Подключить отмеченные (1)', exact=True).click()
                assert added.value.ok
                expect(page.locator('#nav-projects .nav-project')).to_have_count(3)
                external_row = next(item for item in api('/api/connected') if item['product'] == pp(outside))
                assert Path(external_row['companion']) == depot / '_buildbible' / outside.name
                checks['Второе место — папка одного проекта: он подключается, спутник в той же служебной папке'] = True

                detail = page.locator('#cx-detail')
                expect(detail.get_by_role('heading', name=outside.name, exact=True)).to_be_visible()
                open_tab(page, 'overview')
                detail.get_by_role('button', name='Пройти мастер', exact=True).click()
                expect(detail.get_by_role('heading', name=f'Настройки проекта «{outside.name}»', exact=True)).to_be_visible()
                expect(detail.get_by_label('Где проект сейчас')).to_have_count(0)
                step_path = f"/api/connected/{external_row['id']}/wizard/step"
                page.wait_for_load_state('networkidle')  # the look over the computer behind the page is done
                held_steps = []
                page.route(base + step_path, lambda route: held_steps.append(route))
                with page.expect_request(lambda request: request.url == base + step_path):
                    detail.get_by_role('button', name=re.compile('^3D-печать')).click()
                detail.get_by_role('button', name='Отмена', exact=True).click()
                expect(detail.get_by_role('heading', name=outside.name, exact=True)).to_be_visible()
                with page.expect_response(response_for(step_path, 'POST')):
                    held_steps.pop().continue_()
                page.unroute(base + step_path)
                page.wait_for_timeout(100)
                expect(detail.get_by_role('heading', name=outside.name, exact=True)).to_be_visible()
                expect(detail.locator('.wz')).to_have_count(0)
                checks['После подключения одной папки мастер сразу открывает выбор комплекта'] = True
                checks['Ответ на запрос мастера после отмены не закрывает страницу проекта'] = True

                detail.get_by_role('button', name='Настроить маршрут', exact=True).click()
                expect(detail.get_by_role('heading', name=f'Маршрут проекта «{outside.name}»', exact=True)).to_be_visible()
                where = detail.get_by_label('Где проект сейчас')
                expect(where).to_be_visible()
                evidence = detail.get_by_text(re.compile('^(нашли|не нашли): ')).first
                expect(evidence).to_be_hidden()
                detail.get_by_text(re.compile('^Что нашлось в файлах для этапа')).click()
                expect(evidence).to_be_visible()
                stage_id = where.locator('optgroup option').nth(2).get_attribute('value')
                with page.expect_response(response_for(step_path, 'POST')):
                    where.select_option(stage_id)
                expect(detail.locator('.wz-line .here')).to_have_count(1)
                detail.get_by_role('button', name='Согласовать маршрут', exact=True).click()
                # The list of tools comes first when there is something to connect.
                to_project = detail.get_by_role('button', name='Открыть проект', exact=True)
                rebuilt = detail.get_by_role('button', name='Пересобрать маршрут', exact=True)
                expect(to_project.or_(rebuilt)).to_be_visible()
                if to_project.is_visible():
                    to_project.click()
                expect(detail.get_by_role('button', name='Пересобрать маршрут', exact=True)).to_be_visible()
                route = api(f"/api/connected/{external_row['id']}/route")
                assert route['position']['stage'] == stage_id and route['accepted'] == []
                checks['Явная настройка маршрута сворачивает список и доказательства и записывает выбранный этап'] = True

                # The list read right after a connect fails twice: the menu says so (never "no projects yet"),
                # tries again by itself, and the project page still opens.
                list_url = re.compile(re.escape(base + '/api/connected') + '$')
                failing = {'left': 0}

                def flaky_list(route):
                    if route.request.method == 'GET' and failing['left'] > 0:
                        failing['left'] -= 1
                        route.abort()
                    else:
                        route.continue_()

                page.route(list_url, flaky_list)
                with page.expect_response(response_for('/api/places', 'GET')):
                    open_places(page)
                expect(panel).to_be_visible()
                row(first).get_by_role('checkbox').check()
                failing['left'] = 2
                panel.get_by_role('button', name='Подключить отмеченные (1)', exact=True).click()
                open_list(page)
                expect(page.locator('#nav-projects .nav-error')).to_be_visible()
                assert 'Пока нет' not in page.locator('#nav-projects').inner_text()
                expect(page.locator('#nav-projects .nav-project')).to_have_count(4, timeout=20000)
                first_id = next(item['id'] for item in api('/api/connected') if item['product'] == pp(first))
                expect(page.locator(f'#nav-projects .nav-project.active[data-project="{first_id}"]')).to_have_count(1)
                expect(places).to_be_hidden()
                expect(page.locator('#cx-detail .tb-title')).to_have_text(first.name)
                checks['Сбой чтения списка после подключения не оставляет меню пустым: ошибка, повтор, проект открывается'] = True
                # The first read of the page fails: an error with a retry, not "no projects yet".
                failing['left'] = 1
                page.reload()
                expect(page.locator('#workspace-status')).to_contain_text('Не удалось загрузить проекты')
                open_list(page)
                expect(page.locator('#nav-projects .nav-error')).to_be_visible()
                assert 'Пока нет' not in page.locator('#nav-projects').inner_text()
                expect(page.locator('#nav-projects .nav-project')).to_have_count(4, timeout=20000)
                expect(page.locator('#cx-detail .tb-title')).to_be_visible()
                page.unroute(list_url)
                checks['Сбой первого чтения списка при открытии Студии: ошибка и повтор вместо «Пока нет»'] = True

                # Route data is a fixture, from the ordinary shipped direction catalog.
                # The check below exercises the shared project/route screen after a move.
                git_id = by_path[pp(git_product)]['id']
                set_route(Path(by_path[pp(git_product)]['companion']), 'owner',
                          'Проверить вымышленное приложение после переезда', ['software'])
                remembered_route = api(f'/api/connected/{git_id}/route')
                remembered = {}
                for path in (git_product, plain):
                    ident = by_path[pp(path)]['id']
                    for action in ('take', 'evidence', 'result'):
                        result = api(f'/api/connected/{ident}/manual-work', {'task': 'T1', 'action': action,
                            'text': 'История до переезда <img src=x onerror=window.__depot_xss=1>'})
                    api(f'/api/connected/{ident}/events', {'kind': 'accept', 'target': 'T1',
                        'ref': result['id'], 'text': 'Личная приёмка до переезда'})
                    remembered[ident] = api(f'/api/connected/{ident}')

                def select(ident):
                    open_project(page, ident)
                    name = next(item['name'] for item in by_path.values() if item['id'] == ident)
                    expect(page.locator('#cx-detail .tb-title')).to_have_text(name)
                    open_task(page, 'T1')
                    expect(page.locator('#cx-detail .cx-task[data-task-id="T1"]')).to_contain_text('Вы приняли')

                def submit_move(ident, target, *, confirmation=None):
                    open_move(page)
                    responses = []
                    def moved_response(response):
                        if response_for(f'/api/connected/{ident}/relink', 'POST')(response):
                            responses.append(response)
                    dialogs = []
                    def confirm_move(dialog):
                        dialogs.append(dialog.message)
                        assert confirmation is not None, 'Unexpected confirmation request'
                        dialog.accept() if confirmation else dialog.dismiss()
                    page.on('response', moved_response)
                    page.once('dialog', confirm_move)
                    try:
                        with page.expect_response(response_for(f'/api/connected/{ident}/relink', 'POST')):
                            pick_folder(target)
                        deadline = time.monotonic() + 10
                        while time.monotonic() < deadline:
                            if responses and (responses[-1].ok or
                                    (confirmation is None and responses[-1].status != 200) or
                                    (confirmation is False and dialogs)):
                                break
                            page.wait_for_timeout(20)
                        if confirmation is not None:
                            assert len(dialogs) == 1 and 'без git' in dialogs[0].lower()
                        return responses[-1], responses
                    finally:
                        page.remove_listener('response', moved_response)
                        try:
                            page.remove_listener('dialog', confirm_move)
                        except KeyError:  # a once-listener that has already fired
                            pass

                for path, target in ((plain, temp / 'relocated-plain'), (git_product, temp / 'relocated-git')):
                    ident = by_path[pp(path)]['id']
                    select(ident)
                    page.wait_for_load_state('networkidle')  # Windows moves no folder while the page still reads its git history
                    # This is an owner action in the test driver, never an API or runtime move.
                    shutil.move(str(path), str(target))
                    locations[path] = target
                    assert not path.exists() and snapshot(target) == before[path]
                    if path == plain:
                        refused, attempts = submit_move(ident, target, confirmation=False)
                        assert refused.status == 422 and len(attempts) == 1
                        assert next(item['product'] for item in api('/api/connected') if item['id'] == ident) == pp(path)
                        moved, attempts = submit_move(ident, target, confirmation=True)
                        assert len(attempts) == 2 and attempts[0].status == 422
                        checks['Переезд проекта без Git требует явного подтверждения владельца'] = True
                    else:
                        refused, attempts = submit_move(ident, wrong_git)
                        assert refused.status == 422 and len(attempts) == 1
                        assert next(item['product'] for item in api('/api/connected') if item['id'] == ident) == pp(path)
                        checks['Папка с чужим Git origin отклоняется без изменения подключения'] = True
                        moved, attempts = submit_move(ident, target)
                        assert len(attempts) == 1
                    assert moved.ok and moved.json()['project_id'] == ident
                    expect(page.locator('#cx-detail .tb-path')).to_have_text(shown(target))
                    page.reload()
                    select(ident)
                    view = api(f'/api/connected/{ident}')
                    assert pp(view['brief']['project']['product']) == pp(target)
                    assert view['work'] == remembered[ident]['work']
                    assert {event['id'] for event in remembered[ident]['events']} <= {event['id'] for event in view['events']}
                    moves = [event for event in view['events'] if event['kind'] == 'product_moved']
                    assert len(moves) == 1 and pp(moves[0]['old']) == pp(path) and pp(moves[0]['new']) == pp(target)
                    saved_row = next(item for item in api('/api/connected') if item['id'] == ident)
                    assert saved_row['companion'] == by_path[pp(path)]['companion']
                    expect(page.locator('#cx-detail')).to_contain_text(shown(target, whole=False))
                    if path == git_product:
                        route_after = api(f'/api/connected/{ident}/route')
                        assert route_after['plan'] == remembered_route['plan']
                        assert route_after['stages'] == remembered_route['stages']
                        first_stage = route_after['stages'][0]
                        open_tab(page, 'overview')  # the route
                        expect(page.locator('#cx-detail .rt-btn')).to_have_count(len(route_after['stages']))
                        page.locator(f'#cx-detail .rt-btn[data-stage="{first_stage["id"]}"]').click()
                        expect(page.get_by_role('region', name=f'Этап «{first_stage["title"]}»', exact=True)).to_be_visible()
                        checks['Переезд сохраняет маршрут; новая панель этапов работает вместе со страницей проекта'] = True
                checks['Переезд того же Git-проекта подтверждается после переноса папки владельцем'] = True
                checks['После перезагрузки сохранены проект, задачи, спутник, история и запись о переезде'] = True
                open_places(page)
                saved_places = api('/api/places')['places']
                assert [Path(place['path']) for place in saved_places] == [depot.resolve(), outside.resolve()]
                expect(places.locator('.pl-place-path').first).to_have_text(saved_places[0]['path'])
                checks['Места с проектами сохраняются после перезагрузки'] = True
                select(by_path[pp(git_product)]['id'])
                page.locator('#cx-detail').evaluate("node => node.scrollIntoView({block: 'start'})")
                page.screenshot(path=str(output / 'depot-after-move.png'), full_page=True)

                old_id, selected_id = by_path[pp(git_product)]['id'], by_path[pp(plain)]['id']
                old_view, held = api(f'/api/connected/{old_id}'), []
                pattern = re.compile(re.escape(base + f'/api/connected/{old_id}') + '$')
                page.route(pattern, lambda request: held.append(request))
                open_project(page, old_id)
                deadline = time.monotonic() + 5
                while not held and time.monotonic() < deadline:
                    page.wait_for_timeout(50)
                assert held, 'Expected an old project response to be held'
                select(selected_id)
                for request in held:
                    request.fulfill(json=old_view)
                page.unroute(pattern)
                page.wait_for_timeout(100)
                expect(page.locator('#cx-detail .pj > .tb .tb-title')).to_have_text(plain.name)
                expect(page.locator('#cx-detail')).to_contain_text(shown(locations[plain], whole=False))
                checks['Запоздалый ответ не подменяет выбранный проект и форму переезда'] = True

                # Navigation updates the selected id before the list is received.
                # Old project actions must disappear during that gap as well.
                select(old_id)
                list_pattern = re.compile(re.escape(base + '/api/connected') + '$')
                list_held = []
                page.wait_for_timeout(3100)  # a list read within three seconds is not read again by a choice (NAV_FRESH_MS)
                page.route(list_pattern, lambda request: list_held.append(request))
                open_project(page, selected_id)
                deadline = time.monotonic() + 5
                while not list_held and time.monotonic() < deadline:
                    page.wait_for_timeout(20)
                assert len(list_held) == 1
                expect(page.locator('#cx-detail .cx-task')).to_have_count(0)
                expect(page.locator('#cx-detail .tb-more')).to_have_count(0)
                list_held[0].fulfill(json=api('/api/connected'))
                page.unroute(list_pattern)
                expect(page.locator('#cx-detail .tb-title')).to_have_text(plain.name)
                checks['При задержке списка прежние кнопки исчезают до загрузки выбранного проекта'] = True

                # The move can finish after the owner has switched to another project.
                # That completion must not reopen the project that was left behind.
                select(old_id)
                another_place = temp / 'relocated-git-again'
                shutil.move(str(locations[git_product]), str(another_place))
                locations[git_product] = another_place
                move_url = base + f'/api/connected/{old_id}/relink'
                move_held = []
                page.route(move_url, lambda request: move_held.append(request))
                open_move(page)
                pick_folder(another_place)
                deadline = time.monotonic() + 5
                while not move_held and time.monotonic() < deadline:
                    page.wait_for_timeout(20)
                assert len(move_held) == 1
                select(selected_id)
                with page.expect_response(response_for(f'/api/connected/{old_id}/relink', 'POST')) as delayed_move:
                    move_held[0].continue_()
                assert delayed_move.value.ok
                page.unroute(move_url)
                page.wait_for_timeout(100)
                expect(page.locator('#cx-detail .tb-title')).to_have_text(plain.name)
                expect(page.locator('#cx-detail .tb-path')).to_have_text(shown(locations[plain]))
                assert pp(api(f'/api/connected/{old_id}')['brief']['project']['product']) == pp(another_place)
                assert len([event for event in api(f'/api/connected/{selected_id}')['events']
                            if event['kind'] == 'product_moved']) == 1
                checks['Запоздалое сохранение переезда не переключает пользователя на другой проект'] = True

                # A -> B -> A: matching the project id alone would accept the old A response.
                held.clear()
                def hold_first(request):
                    if not held:
                        held.append(request)
                    else:
                        request.continue_()
                page.route(pattern, hold_first)
                open_project(page, old_id)
                deadline = time.monotonic() + 5
                while not held and time.monotonic() < deadline:
                    page.wait_for_timeout(20)
                assert held
                select(selected_id)
                select(old_id)
                expect(page.locator('#cx-detail .tb-path')).to_have_text(shown(another_place))
                held[0].fulfill(json=old_view)
                page.unroute(pattern)
                page.wait_for_timeout(100)
                expect(page.locator('#cx-detail .tb-path')).to_have_text(shown(another_place))
                checks['При повторном выборе того же проекта старая загрузка не возвращает прежний путь'] = True
                expect(page.locator('#cx-detail .cx-task[data-task-id="T1"] img, #cx-detail .cx-task[data-task-id="T1"] script')).to_have_count(0)
                checks['Названия и ручные записи показываются текстом и не исполняются'] = page.evaluate('window.__depot_xss || 0') == 0
                checks['Программа не меняет файлы проектов, включая данные Git'] = all(
                    snapshot(locations[path]) == before[path] for path in products)
                checks['Приватная тестовая папка вне обзора остаётся неизменной'] = snapshot(private) == before[private]
                # The places screen at 1280x860: a theme folder is a foldable group with its own tick-all,
                # and the sticky foot covers no row (the list scrolls fully above it).
                many = depot.parent / 'many'
                for number in range(12):
                    project(many / f'loose-{number:02d}')
                theme = many / 'theme-folder'
                inner = [project(theme / 'sub-one'), project(theme / 'sub-two')]
                api('/api/places', {'folder': str(many)})
                page.set_viewport_size({'width': 1280, 'height': 860})
                with page.expect_response(response_for('/api/places', 'GET')):
                    open_places(page)
                section = page.locator('.pl-sec').filter(has=page.locator('.pl-sec-name', has_text='many'))
                expect(section).to_be_visible()
                group_here = section.locator('.cx-depot-group').filter(has=page.get_by_text('theme-folder', exact=True))
                expect(group_here.locator('.cx-depot-row')).to_have_count(2)
                expect(section.locator('.cx-depot-row')).to_have_count(14)
                # A local action belongs to its count, including when the row wraps.
                for width in (1600, 1000, 820, 600, 390):
                    page.set_viewport_size({'width': width, 'height': 860})
                    for bar in (page.locator('#cx-depot .cx-depot-bar').first, group_here.locator('.cx-depot-ghead')):
                        gap = bar.evaluate('''el => {
                            const a = el.firstElementChild.getBoundingClientRect();
                            const b = el.querySelector('.cx-depot-tick').getBoundingClientRect();
                            return b.top >= a.bottom ? Math.abs(b.left - a.left) : b.left - a.right;
                        }''')
                        assert 0 <= gap <= 16, (width, gap)
                page.set_viewport_size({'width': 1280, 'height': 860})
                checks['Кнопки выбора проектов остаются у счётчиков на пяти ширинах'] = True
                group_here.get_by_role('button', name='отметить все в группе', exact=True).click()
                for path in inner:
                    expect(row(path).get_by_role('checkbox')).to_be_checked()
                assert page.locator('#cx-depot input:checked').count() == 2
                group_here.locator('.cx-depot-fold').click()
                expect(group_here.locator('.cx-depot-gbody')).to_be_hidden()
                group_here.locator('.cx-depot-fold').click()
                checks['Проекты внутри папки-темы — сворачиваемая группа со своей отметкой «все в группе» на экране мест'] = True
                page.evaluate("document.getElementById('view-connected').scrollTo(0, 1e6)")
                page.wait_for_timeout(100)
                geometry = page.evaluate("""() => {
                    const rows = [...document.querySelectorAll('#cx-depot .cx-depot-row')];
                    const foot = document.querySelector('#cx-depot .cx-depot-foot').getBoundingClientRect();
                    const view = document.getElementById('view-connected').getBoundingClientRect();
                    const panel = document.getElementById('cx-depot');
                    return {last: rows[rows.length - 1].getBoundingClientRect().bottom, foot: foot.top, footBottom: foot.bottom,
                            frame: parseFloat(getComputedStyle(panel).borderBottomWidth), panel: panel.getBoundingClientRect().bottom,
                            view: view.bottom}}""")
                assert geometry['last'] <= geometry['foot'] + 1, geometry
                # Nothing shows below the foot: only the line of the panel's own frame, and the panel ends with the screen.
                assert abs(geometry['panel'] - geometry['frame'] - geometry['footBottom']) <= 0.1, geometry
                assert abs(geometry['panel'] - geometry['view']) <= 1, geometry
                page.evaluate("document.getElementById('view-connected').scrollTo(0, 400)")
                page.wait_for_timeout(100)
                geometry = page.evaluate("""() => {
                    const foot = document.querySelector('#cx-depot .cx-depot-foot').getBoundingClientRect();
                    return {footBottom: foot.bottom, view: document.getElementById('view-connected').getBoundingClientRect().bottom}}""")
                assert abs(geometry['footBottom'] - geometry['view']) <= 1, geometry  # stuck flush while the list scrolls under it
                page.screenshot(path=str(output / 'depot-places-1280.png'))
                checks['Нижняя панель «Подключить отмеченные» не перекрывает строки и не оставляет щели под собой'] = True
                details['connected_projects'] = [{'id': item['id'], 'name': item['name']} for item in api('/api/connected')]
                browser.close()
        except Exception as error:
            checks['Сценарий завершён'] = False
            details['error'] = re.sub(r'([?&]code=)[^&\s]+', r'\1[redacted]', str(error))
            details['traceback'] = re.sub(r'([?&]code=)[^&\s]+', r'\1[redacted]', traceback.format_exc())
            if page is not None and not page.is_closed():
                try:
                    page.screenshot(path=str(output / 'depot-failure.png'), full_page=True, timeout=5000)
                except Exception:
                    pass
        finally:
            if server:
                server.should_exit = True
            if thread:
                thread.join(timeout=10)
            socket.socket.connect = original_connect
    checks['В браузере нет ошибок'] = not errors
    checks['Внешних сетевых запросов нет'] = not external
    details.update(browser_errors=errors, external_requests=external)
    report = {'checks': checks, 'details': details}
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if checks and all(checks.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
