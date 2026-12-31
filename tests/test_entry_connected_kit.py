"""The owner's new connected kit is visible at cold project entry, not in discovery."""
import asyncio
import json

from buildbible.onboarding.agent_entry import project_entry
from buildbible.onboarding.kit_install import KIT, SCHEMA
from test_mcp_server import _project, _session_run, _text


def test_cold_entry_lists_bounded_owner_connected_kit_without_running_it(tmp_path):
    companion = _project(tmp_path)
    path = companion / KIT
    path.parent.mkdir(exist_ok=True)
    records = {f"tool-{i}": {"item":{"tool":f"Tool {i}", "kind_title":"MCP", "for":["preview"]},
                            "check":{"ok":i != 1}, "private_setup":{"command":"not-a-real-command"}}
               for i in range(15)}
    path.write_text(json.dumps({"schema":SCHEMA,"tools":records}),encoding="utf-8")
    before = path.read_bytes()
    async def cold(session):
        result = json.loads(_text(await session.call_tool("agent_entry", {})))
        kit = result["connected_tools"]
        assert kit["count"] == 15 and len(kit["items"]) == 12
        assert kit["items"][0]["tool"] == "Tool 0" and kit["items"][0]["last_check_ok"] is True
        assert kit["items"][1]["last_check_ok"] is False
        assert "not-a-real-command" not in json.dumps(kit)
        return kit
    asyncio.run(_session_run(companion,cold))
    assert "connected_tools" not in project_entry(companion,"claude",discovery_only=True)
    assert path.read_bytes() == before
