"""Acceptance of the installed program, not of an import from the developer checkout.

    python tools/e2e/installed_check.py --root <folder of the program> --out <folder of the report>
    python tools/e2e/installed_check.py --python <interpreter with BuildBible> --out ...    an installation from source

Server and MCP run under the Python of the program. The browser and a Python audit hook forbid external connections during
the test. One fictional product is created here as a real repository; its code/tests are never executed.
"""
from __future__ import annotations
import argparse
import asyncio
import hashlib
import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import traceback
from pathlib import Path

from buildbible.server.reach import login_url_from_running_studio, studio_is_running

AUDIT = '''import sys, runpy

def guard(event, args):
    if event == 'socket.connect':
        address = args[1]
        if isinstance(address, tuple) and address[0] not in ('127.0.0.1', '::1'):
            print('FORBIDDEN_EXTERNAL_CONNECTION', file=sys.stderr, flush=True)
            raise PermissionError('This check is offline')
sys.addaudithook(guard)
runpy.run_module(sys.argv.pop(1), run_name='__main__', alter_sys=True)
'''


def snapshot(root):
    result = {}
    for file in sorted(root.rglob('*')):
        if file.is_file() and '.git' not in file.relative_to(root).parts:
            h = hashlib.sha256()
            with file.open('rb') as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                    h.update(chunk)
            result[file.relative_to(root).as_posix()] = h.hexdigest()
    return result


def write(root, relative, text):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def environment(home, state):
    env = {k: v for k, v in os.environ.items() if not k.endswith('API_KEY') and k not in ('PYTHONPATH', 'PYTHONHOME', 'BUILDBIBLE_SEED_DEMO')}
    env.update(HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(home / '.codex'),
               BUILDBIBLE_STATE_DIR=str(state), PYTHONUNBUFFERED='1', PYTHONUTF8='1')
    return env


def program_files(root):
    """What lies in the folder of the program: running it must leave the folder as the installer made it."""
    return {str(f.relative_to(root)): (f.stat().st_size, f.stat().st_mtime_ns) for f in root.rglob('*') if f.is_file()} if root else {}


def launch(python, state, env):
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    proc = subprocess.Popen([str(python), '-I', '-c', AUDIT, 'buildbible.server.launcher', '--no-browser', '--port', str(port)],
                            cwd=state.parent, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding='utf-8', errors='replace')
    history, base = [], f'http://127.0.0.1:{port}'
    threading.Thread(target=lambda: history.extend(proc.stdout), daemon=True).start()
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and proc.poll() is None:
        login = login_url_from_running_studio(base, state) if studio_is_running(base) else None
        if login:
            return proc, login, base, history
        time.sleep(0.3)
    stop(proc)
    raise AssertionError('The installed server did not start: ' + ''.join(line for line in history if 'code=' not in line)[-3000:])


def stop(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def request(context, base, path, payload=None):
    response = (context.request.get(base + path) if payload is None else context.request.post(
        base + path, data=payload, headers={'Origin': base}))
    assert response.ok, f'{path}: {response.status} {response.text()[:500]}'
    return response.json()


async def mcp_roundtrip(python, companion, env, task):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=str(python), args=['-I', '-c', AUDIT,
        'buildbible.cli', 'mcp', str(companion), '--agent', 'returning'], env=env)
    def text(result):
        # The SDK 2 model exposes snake_case; SDK 1 exposed the protocol alias.
        assert getattr(result, 'is_error', getattr(result, 'isError', False)) is not True
        return ''.join(getattr(c, 'text', '') for c in result.content)
    async with stdio_client(params) as (read, send):
        async with ClientSession(read, send) as session:
            await session.initialize()
            brief = text(await session.call_tool('project_brief', {}))
            assert brief
            changes = text(await session.call_tool('pending_changes', {}))
            assert task in changes
            status = json.loads(text(await session.call_tool('task_status', {'task_id': task})))
            ids = [json.loads(line)['id'] for line in (companion / 'events/events.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
            text(await session.call_tool('acknowledge', {'event_ids': ids, 'status': 'acknowledged'}))
            assert 'новых изменений нет' in text(await session.call_tool('pending_changes', {}))
            return status


def audit_home(before, after):
    """Permit only new empty CAS locks, never changes to agent settings.

    safe_io coordinates all installations through ~/.buildbible/locks. These
    files must remain shared and persistent: moving or deleting them would let
    cooperating writers lock different inodes for the same target.
    """
    added = after.keys() - before.keys()
    lock_hash = hashlib.sha256(b'\0' if os.name == 'nt' else b'').hexdigest()
    locks = {name for name in added
             if re.fullmatch(r'\.buildbible/locks/[0-9a-f]{64}\.lock', name)
             and after[name] == lock_hash}
    changes = {
        'coordination_locks': sorted(locks),
        'unexpected_added': sorted(added - locks),
        'modified': sorted(name for name in before.keys() & after.keys()
                           if before[name] != after[name]),
        'removed': sorted(before.keys() - after.keys()),
    }
    return not any(changes[key] for key in ('unexpected_added', 'modified', 'removed')), changes


def main():
    from playwright.sync_api import expect, sync_playwright
    from studio_nav import open_places, open_tab, open_task
    parser = argparse.ArgumentParser()
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument('--root', type=Path, help='folder of the installed program')
    where.add_argument('--python', type=Path, help='interpreter where BuildBible is installed from source')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    root, output = args.root.resolve() if args.root else None, args.out.resolve()
    python = root / 'python/python.exe' if root else args.python.absolute()  # a venv is recognised by the unresolved path
    files_before = program_files(root)
    output.mkdir(parents=True, exist_ok=True)
    checks, details = {}, {}
    proc = None
    with tempfile.TemporaryDirectory(prefix='bb-installed-') as temporary:
        temp = Path(temporary)
        home, state = temp / 'client-home', temp / 'state'
        write(home, '.claude/settings.json', '{"unrelated": true}')
        write(home, '.codex/config.toml', '# existing unrelated settings\n')
        before_home = snapshot(home)
        env = environment(home, state)
        plain, legacy, service, private = [temp / name for name in ('plain', 'legacy', 'service', 'private-docs')]
        write(plain, 'TASKS.md', '- [ ] **T1 Проверить установку.**\n')
        write(plain, 'AGENTS.md', 'Queue: `TASKS.md`.\n')
        write(legacy, 'old_script.py', '# Existing undocumented work; do not execute\n')
        write(service, 'README.md', '# Product with separate documentation\n')
        write(private, 'CURRENT_TASKS.md', '- [ ] **P1 Сохранить приватную очередь.**\n')
        write(private, 'AGENTS.md', 'Canonical queue: `CURRENT_TASKS.md`.\n')
        gitted = temp / 'repo-backed'
        write(gitted, 'TASKS.md', '- [ ] **G1 Fictional repository task.**\n')
        write(gitted, 'src/app.py', '# Fictional product; never executed\n')
        vcs = ['git', '-c', 'user.name=Delivery Test', '-c', 'user.email=delivery@example.invalid']
        subprocess.run(['git', 'init', '-q', str(gitted)], check=True)
        subprocess.run(vcs + ['-C', str(gitted), 'add', '.'], check=True)
        subprocess.run(vcs + ['-C', str(gitted), 'commit', '-q', '-m', 'Fictional product'], check=True)
        sources = [plain, legacy, service, private, gitted]
        before = {str(path): snapshot(path) for path in sources}
        remembered = []
        external_requests, browser_errors = [], []
        try:
            proc, login, base, logs = launch(python, state, env)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                context = browser.new_context(viewport={'width': 1440, 'height': 1100}, service_workers='block')
                def network(route):
                    if route.request.url.startswith(base + '/'):
                        route.continue_()
                    else:
                        external_requests.append(route.request.url.split('?')[0])
                        route.abort()
                context.route('**/*', network)
                page = context.new_page()
                page.on('pageerror', lambda error: browser_errors.append(str(error)))
                page.goto(login)
                open_places(page)
                # «Добавить проекты»: the project folder becomes a place, then it is ticked and connected.
                page.get_by_label('Путь к месту с проектами', exact=True).fill(str(plain))
                page.get_by_role('button', name='Добавить', exact=True).click()
                page.locator('#cx-depot .cx-depot-row').filter(has=page.get_by_text(plain.name, exact=True)).get_by_role('checkbox').check()
                page.locator('#cx-depot .cx-depot-go').click()
                expect(page.locator('#nav-projects .nav-project')).to_have_count(1, timeout=20000)
                first_companion = Path(request(context, base, '/api/connected')[0]['companion'])
                # The project page is in sections; tasks live on their own tab.
                open_tab(page, 'tasks')
                task = page.locator('.cx-task[data-task-id="T1"]')
                expect(task).to_be_visible(timeout=20000)
                checks['browser_connect_existing_project'] = True
                task.get_by_role('button', name='Делаю сам', exact=True).click()
                task.get_by_role('button', name='Записать проверку', exact=True).click()
                task.get_by_label('Описание ручной работы').fill('Проверка человеком; не автотест')
                task.get_by_role('button', name='Сохранить ручную проверку', exact=True).click()
                expect(task).to_contain_text('проверено руками 1')
                task.get_by_role('button', name='Сдать с описанием', exact=True).click()
                task.get_by_label('Описание ручной работы').fill('Первый ручной результат в установленной программе')
                task.get_by_role('button', name='Сдать мой результат', exact=True).click()
                task.get_by_label('Замечание').fill('Принято человеком в тесте поставки')
                task.get_by_role('checkbox', name=re.compile('отметить задачу сделанной')).uncheck()  # the project's file stays as it is
                task.get_by_role('button', name='Принять', exact=True).click()
                open_task(page, 'T1')
                expect(task).to_contain_text('Вы приняли')
                view = request(context, base, '/api/connected/plain')['work']['T1']
                assert view['verdict'] in ('not_checked', 'state_unknown') and view['decision']['kind'] == 'accept'
                remembered.append(('plain', first_companion, 'T1', view))
                page.screenshot(path=str(output / 'manual-result.png'), full_page=True)
                checks['real_browser_manual_result_and_explicit_acceptance'] = True
                more = [('legacy', legacy, []), ('service', service, [str(private)])]
                more.append(('repo-backed', gitted, []))
                for name, product, extra in more:
                    companion = temp / 'companions' / name
                    connected = request(context, base, '/api/connected', {'product': str(product), 'companion': str(companion), 'private': extra})
                    pid = connected['project_id']
                    assert connected['product_unchanged']
                    current = request(context, base, f'/api/connected/{pid}')
                    if extra:
                        assert current['brief']['project']['private_sources']
                        checks['separate_private_source_retained'] = True
                    created = request(context, base, f'/api/connected/{pid}/events', {'kind': 'create', 'text': 'Проверка связи с BB; код продукта не изменять'})
                    target = created['target']
                    for action in ('take', 'evidence', 'result'):
                        event = request(context, base, f'/api/connected/{pid}/manual-work', {'task': target, 'action': action, 'text': 'Ручная проверка подключения'})
                    request(context, base, f'/api/connected/{pid}/events', {'kind': 'accept', 'target': target, 'ref': event['id'], 'text': 'Принято в рамках теста подключения'})
                    own = request(context, base, f'/api/connected/{pid}')['work'][target]
                    assert own['checks_on_result'] == 0 and own['decision']['kind'] == 'accept'
                    remembered.append((pid, companion, target, own))
                checks['undocumented_project_has_manual_work_path'] = True
                checks['several_projects_in_one_studio'] = len(request(context, base, '/api/connected')) == len(remembered)
                checks['no_browser_errors'] = not browser_errors
                checks['no_external_browser_requests'] = not external_requests
                checks['no_external_server_connection_attempts'] = not any('FORBIDDEN_EXTERNAL' in line for line in logs)
                browser.close()
            stop(proc)
            proc, login, base, new_logs = launch(python, state, env)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch()
                context = browser.new_context()
                page = context.new_page()
                page.goto(login)
                for pid, companion, target, prior in remembered:
                    assert request(context, base, f'/api/connected/{pid}')['work'][target] == prior
                browser.close()
            checks['real_server_restart_preserves_results'] = True
            stop(proc)
            proc = None
            for pid, companion, target, prior in remembered:
                received = asyncio.run(mcp_roundtrip(python, companion, env, target))
                assert received == prior
            checks['real_mcp_sees_same_results_and_acknowledges'] = True
            checks['all_source_files_unchanged'] = all(snapshot(path) == before[str(path)] for path in sources)
            # Derived from what this scenario observed: no AI keys were passed to the
            # server and neither browser nor server attempted an outside connection.
            checks['offline_runtime_and_no_ai_keys'] = (
                not any(k.endswith('API_KEY') for k in env) and not external_requests
                and not any('FORBIDDEN_EXTERNAL' in line for line in list(logs) + list(new_logs)))
            details['repo_backed_project'] = {'commit': subprocess.check_output(
                ['git', '-C', str(gitted), 'rev-parse', 'HEAD'], text=True).strip(),
                'files_hashed': len(before[str(gitted)]), 'product_tests_executed': False}
            details['version'] = subprocess.check_output([str(python), '-I', '-c', 'import buildbible; print(buildbible.__version__)'], text=True).strip()
            checks['program_folder_unchanged'] = program_files(root) == files_before
        except Exception as exc:
            checks['completed'] = False
            details['failure'] = str(exc)[:3000]
            details['failure_trace'] = traceback.format_exc(limit=8)[-6000:]
        finally:
            stop(proc)
            checks['no_global_agent_setup'], details['home_changes'] = audit_home(before_home, snapshot(home))
    report = {'checks': checks, 'details': details}
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if checks and all(checks.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
