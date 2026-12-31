"""A cold agent can identify actual tool names without printing 62 JSON schemas."""
import asyncio
import json
from test_manual_work import _connected
from test_entry_identity_projection import _session_run
from test_mcp_server import _text


def test_project_entry_inventory_matches_actual_mcp_registration(tmp_path):
    _,_,_,c,_,_=_connected(tmp_path,git=False)
    async def steps(session):
        names=[t.name for t in (await session.list_tools()).tools]
        entry=json.loads(_text(await session.call_tool('agent_entry',{})))
        assert entry['available_tools']==names
        assert 'tool_help' in names and 'search_capabilities' in names
        assert {'find_cards','thing_card','fill_card'} <= set(names)
        workflow={w['tool']:w['why'] for w in entry['workflow']}
        assert 'thing_card' in workflow['find_cards'] and 'Do not duplicate' in workflow['job_status']
        assert all(w['tool'] in names for w in entry['workflow'])
        assert 'task_handoff' not in names and 'recover_claim' not in names
        assert entry['available_tool_count']==len(names)
    asyncio.run(_session_run(c,steps))
