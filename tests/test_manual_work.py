"""BB-46/47: human UI/API workflow without AI, and the same state via real MCP.

No provider credentials or external network are available in the HTTP scenario.
An observation must never masquerade as an executed test or implicit acceptance.
"""
import asyncio
import hashlib
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding.changes import ack, pending, read_events
from buildbible.onboarding.checks import approve as approve_check
from buildbible.onboarding.work import record_manual_work, work_state
from buildbible.onboarding.work import run_check as _run_check
from buildbible.server.app import create_app
from conftest import owner_client


def _snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file() and '.git' not in p.relative_to(root).parts}


def _connected(tmp_path, git=True):
    product = tmp_path / 'product'
    product.mkdir()
    (product / 'TASKS.md').write_text('- [ ] **T1 Проверить изделие.**\n', encoding='utf-8')
    (product / 'AGENTS.md').write_text('Queue: `TASKS.md`.\n', encoding='utf-8')
    (product / 'part.txt').write_text('baseline\n', encoding='utf-8')
    if git:
        for args in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'baseline']):
            subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid', *args],
                           cwd=product, capture_output=True, check=True)
    db = tmp_path / 'state' / 'bb.db'
    app = create_app(db)
    client = owner_client(app)
    response = client.post('/api/connected', json={'product': str(product), 'companion': str(tmp_path / 'companion')})
    assert response.status_code == 200, response.text
    data = response.json()
    return app, client, product, Path(data['companion']), db, data['project_id']


def _manual(client, project_id, action, **fields):
    return client.post(f'/api/connected/{project_id}/manual-work',
                       json={'task': 'T1', 'action': action, 'text': 'Проверено человеком', **fields})


def test_no_ai_keys_or_external_network_human_work_restart_and_handoff(tmp_path, monkeypatch):
    for name in list(os.environ):
        if name.endswith('API_KEY') or name in {'OPENAI_API_BASE', 'ANTHROPIC_BASE_URL'}:
            monkeypatch.delenv(name, raising=False)
    attempts = []
    real_connect = socket.socket.connect

    def only_local(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ('127.0.0.1', '::1'):
            attempts.append(str(address))
            raise AssertionError('External network forbidden in human-only test')
        return real_connect(sock, address)

    monkeypatch.setattr(socket.socket, 'connect', only_local)
    app, client, product, companion, db, pid = _connected(tmp_path)
    original = _snapshot(product)
    assert client.get(f'/api/connected/{pid}').json()['agents'] == []
    taken = _manual(client, pid, 'take')
    assert taken.status_code == 201 and taken.json()['by'] == 'owner'
    evidence = _manual(client, pid, 'evidence', text='Проверил размеры вручную', link='https://example.invalid/photo')
    assert evidence.status_code == 201
    assert evidence.json()['evidence_kind'] == 'manual'
    assert 'passed' not in evidence.json() and 'command' not in evidence.json()
    result = _manual(client, pid, 'result', text='Результат готов к отдельной приёмке')
    assert result.status_code == 201
    overview = client.get(f'/api/connected/{pid}').json()
    state = overview['work']['T1']
    assert state['verdict'] == 'not_checked' and state['checks_on_result'] == 0
    assert state['manual_evidence_count'] == 1 and state['result']['agent'] == 'owner'
    assert state['decision'] is None
    accepted = client.post(f'/api/connected/{pid}/events', json={
        'kind': 'accept', 'target': 'T1', 'text': 'Принимаю после личного осмотра', 'ref': result.json()['id']})
    assert accepted.status_code == 200

    # Re-open the same durable data in a new application/session. No agent needed.
    restarted = owner_client(create_app(db))
    again = restarted.get(f'/api/connected/{pid}').json()['work']['T1']
    assert again['result']['id'] == result.json()['id']
    assert again['decision']['kind'] == 'accept'
    assert again['verdict'] == 'not_checked', 'acceptance must not invent test evidence'
    ids = [e['id'] for e in pending(companion, 'returning-agent')]
    assert taken.json()['id'] in ids and evidence.json()['id'] in ids and result.json()['id'] in ids
    ack(companion, 'returning-agent', ids, 'acknowledged')
    assert not pending(companion, 'returning-agent')
    assert _snapshot(product) == original
    assert attempts == []


@pytest.mark.parametrize('extra', [{'passed': True}, {'state': {'known': True}}, {'actor': 'owner'},
                                   {'command': ['anything']}, {'cwd': '/outside'}, {'by': 'agent:fake'}])
def test_manual_route_rejects_client_claimed_authority_or_execution(tmp_path, extra):
    _, client, _, companion, _, pid = _connected(tmp_path)
    before = read_events(companion)
    assert _manual(client, pid, 'evidence', **extra).status_code == 422
    assert read_events(companion) == before


@pytest.mark.parametrize('fields', [
    {'task': '../escape'}, {'task': 'T1\n'}, {'text': '   '}, {'action': 'run_check'},
    {'link': 'javascript:alert(1)'}, {'link': 'file:///etc/passwd'},
    {'link': 'https://user:password@example.invalid/result'}, {'link': 'https:///missing-host'},
])
def test_manual_route_rejects_bad_input_without_events(tmp_path, fields):
    _, client, _, companion, _, pid = _connected(tmp_path)
    before = read_events(companion)
    response = _manual(client, pid, 'evidence', **fields) if 'action' not in fields else client.post(
        f'/api/connected/{pid}/manual-work', json={'task': 'T1', 'text': 'test', **fields})
    assert response.status_code == 422, response.text
    assert read_events(companion) == before


def test_manual_route_requires_owner_and_does_not_disclose_unknown_projects(tmp_path):
    app, client, _, companion, _, pid = _connected(tmp_path)
    before = read_events(companion)
    assert _manual(TestClient(app), pid, 'take').status_code == 401
    assert _manual(client, 'unknown-project', 'take').status_code == 404
    assert read_events(companion) == before


def test_manual_evidence_never_hides_a_failed_test_or_borrows_old_acceptance(tmp_path):
    _, client, product, companion, _, pid = _connected(tmp_path)
    failing = [sys.executable, '-B', '-c', 'raise SystemExit(1)']
    approve_check(companion, argv=failing)
    _run_check(companion, 'tester', 'T1', failing)
    _manual(client, pid, 'evidence', text='Мне всё кажется исправным')
    first = _manual(client, pid, 'result').json()
    assert work_state(read_events(companion))['T1']['verdict'] == 'checks_failed'
    client.post(f'/api/connected/{pid}/events', json={'kind': 'accept', 'target': 'T1', 'ref': first['id'], 'text': 'Принято'})
    before = read_events(companion)
    assert _manual(client, pid, 'result', text='Неявная пересдача').status_code == 422
    assert read_events(companion) == before
    returned = client.post(f'/api/connected/{pid}/events', json={'kind': 'return', 'target': 'T1',
                           'ref': first['id'], 'text': 'Явно возвращаю на новый проход'})
    assert returned.status_code == 200
    second = _manual(client, pid, 'result', text='Новая сдача').json()
    client.post(f'/api/connected/{pid}/events', json={'kind': 'accept', 'target': 'T1', 'ref': first['id'], 'text': 'Старое решение'})
    state = work_state(read_events(companion))['T1']
    assert state['decision'] is None and state['result']['id'] == second['id']
    (product / 'part.txt').write_text('new revision\n', encoding='utf-8')
    _manual(client, pid, 'result', text='После изменений')
    assert work_state(read_events(companion))['T1']['verdict'] == 'not_checked'


def test_manual_work_and_acceptance_remain_available_without_git(tmp_path):
    _, client, _, companion, _, pid = _connected(tmp_path, git=False)
    _manual(client, pid, 'take')
    _manual(client, pid, 'evidence')
    result = _manual(client, pid, 'result').json()
    assert work_state(read_events(companion))['T1']['verdict'] == 'state_unknown'
    accepted = client.post(f'/api/connected/{pid}/events', json={
        'kind': 'accept', 'target': 'T1', 'ref': result['id'], 'text': 'Принимаю ручную работу без автоматических тестов'})
    assert accepted.status_code == 200
    assert work_state(read_events(companion))['T1']['decision']['kind'] == 'accept'


def test_real_mcp_reads_the_same_human_result_and_acknowledges_it(tmp_path):
    _, client, _, companion, _, pid = _connected(tmp_path)
    _manual(client, pid, 'take')
    _manual(client, pid, 'evidence', text='MANUAL-HANDOFF: проверил сам')
    submitted = _manual(client, pid, 'result', text='HUMAN-RESULT').json()
    owner_view = client.get(f'/api/connected/{pid}').json()['work']['T1']

    async def scenario():
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        env = {k: v for k, v in os.environ.items() if not k.endswith('API_KEY')}
        env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src')
        params = StdioServerParameters(command=sys.executable, args=[
            '-m', 'buildbible.cli', 'mcp', str(companion), '--agent', 'resume'], env=env)
        def text(result):
            return ''.join(getattr(c, 'text', '') for c in result.content)
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                status = json.loads(text(await session.call_tool('task_status', {'task_id': 'T1'})))
                updates = text(await session.call_tool('pending_changes', {}))
                assert 'MANUAL-HANDOFF' in updates and 'HUMAN-RESULT' in updates
                ids = [e['id'] for e in pending(companion, 'resume')]
                await session.call_tool('acknowledge', {'event_ids': ids, 'status': 'acknowledged'})
                return status
    actual = asyncio.run(scenario())
    assert actual == owner_view
    assert actual['result']['id'] == submitted['id']
    assert not pending(companion, 'resume')


def test_agent_reads_the_owners_manual_work_as_the_owners(tmp_path):
    """The agent's view names the owner and marks a manual statement as not a test."""
    from buildbible.onboarding.brief import build_brief, render_compact
    from buildbible.onboarding.changes import render_changes
    _, client, _, companion, _, project_id = _connected(tmp_path)
    for action in ('take', 'evidence', 'result'):
        assert _manual(client, project_id, action).status_code == 201
    text = render_changes(pending(companion, 'claude'), 'claude')
    assert 'агент' not in text.split('\n', 3)[-1].replace('для агента', ''), text
    assert 'взята в работу `T1` (владелец)' in text
    assert 'ручное свидетельство, не тест' in text
    assert 'WORK T1 owner not_checked' in render_compact(build_brief(companion)), 'agents see the task is taken'
    labels = client.get(f'/api/connected/{project_id}').json()['kind_labels']
    assert labels['take'] == 'взята в работу', 'the Studio and the agent read one set of labels'
