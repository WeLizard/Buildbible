"""Pending raw queue edits should never look like replacement work to a cold agent."""
import asyncio
import json
import os
import subprocess
import sys
from buildbible.onboarding import changes, work
from test_entry_identity_projection import _session_run
from test_mcp_server import SRC, _text
from test_manual_work import _connected
from test_queue_identity import LABEL


def _fixture(tmp_path):
    _,_,product,c,_,_=_connected(tmp_path,git=False)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} Old title.** Old requirement.\n',encoding='utf-8')
    changes.detect_queue_changes(c)
    old=changes.canonical_queue(c)['items'][0]['id']
    work.take(c,'claude',old)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} New title.** New requirement.\n- [ ] **T2 Other work.**\n',encoding='utf-8')
    new=changes.canonical_queue(c)['items'][0]['id']
    return product,c,old,new


def test_pending_mcp_and_cli_json_identify_raw_rename_and_keep_ack_ids(tmp_path):
    product,c,old,new=_fixture(tmp_path)
    async def steps(session):
        raw=await session.call_tool('pending_changes',{})
        text=_text(raw)
        assert f'IDENTITY {LABEL}' in text and f'working task {old}' in text and new in text
        assert 'not a cancellation or replacement' in text
        assert 'acknowledge' in text
        rows=changes.pending(c,'claude')
        assert all(e['id'] in text for e in rows)
        return rows
    rows=asyncio.run(_session_run(c,steps))
    cli=subprocess.run([sys.executable,'-B','-m','buildbible.cli','changes',str(c),'--agent','claude','--json'],
                       capture_output=True,text=True,encoding='utf-8',env={**os.environ,'PYTHONPATH':str(SRC)},timeout=60)
    assert cli.returncode==0
    assert json.loads(cli.stdout)==rows
    assert f'IDENTITY {LABEL}' in cli.stderr and f'working task {old}' in cli.stderr


def test_true_removal_is_not_annotated_as_rename(tmp_path):
    product,c,old,new=_fixture(tmp_path)
    (product/'TASKS.md').write_text('- [ ] **T2 Other work.**\n',encoding='utf-8')
    async def steps(session):
        result=await session.call_tool('pending_changes',{})
        assert 'not a cancellation or replacement' not in _text(result)
    asyncio.run(_session_run(c,steps))


def test_ambiguous_label_notice_requests_owner_not_merge(tmp_path):
    product,c,old,new=_fixture(tmp_path)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} New title.**\n- [ ] **{LABEL} Duplicate.**\n',encoding='utf-8')
    async def steps(session):
        result=await session.call_tool('pending_changes',{})
        text=_text(result)
        assert f'IDENTITY {LABEL}' in text and 'ask owner' in text
        assert 'not a cancellation or replacement' not in text
    asyncio.run(_session_run(c,steps))


def test_rename_back_to_the_original_row_still_explains_pending_alias(tmp_path):
    product,c,old,new=_fixture(tmp_path)
    changes.detect_queue_changes(c)
    (product/'TASKS.md').write_text(f'- [ ] **{LABEL} Old title.** Old requirement.\n',encoding='utf-8')
    assert changes.canonical_queue(c)['items'][0]['id']==old
    async def steps(session):
        result=await session.call_tool('pending_changes',{})
        text=_text(result)
        assert f'IDENTITY {LABEL}' in text and f'working task {old}' in text
    asyncio.run(_session_run(c,steps))
