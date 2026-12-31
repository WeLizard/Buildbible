"""Cold start from an installation, a scoped connection and a live MCP session."""
import asyncio
import json
import os
import subprocess
import sys

import pytest

from buildbible.onboarding import changes, jobs, tool_guides
from buildbible.onboarding.agent_entry import profile_entry, project_entry
from buildbible.onboarding.profile_mcp import ProfileWorkbench
from test_entry_identity_projection import _session_run
from test_manual_work import _connected
from test_mcp_server import SRC, _text


def test_offline_cli_uses_only_packaged_guides(tmp_path):
    state = tmp_path / "empty"
    env = {**os.environ, "PYTHONPATH": str(SRC), "BUILDBIBLE_STATE_DIR": str(state)}

    def guide(*args):
        return subprocess.run([sys.executable, "-m", "buildbible.cli", "guide", *args],
                              cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=30)

    index = guide()
    assert index.returncode == 0, index.stderr
    for key in ("world", "textures", "motion-studio", "face"):
        assert f"\n{key}  " in index.stdout
    assert "UV и PBR" in guide("textures").stdout
    assert not state.exists()
    (tmp_path / "private.md").write_text("hidden text", encoding="utf-8")
    bad = guide("../private")
    assert bad.returncode != 0 and "hidden text" not in bad.stdout + bad.stderr


def test_index_tracks_the_shipped_live_memos(tmp_path):
    _, _, _, companion, db, _ = _connected(tmp_path, git=False)
    jobs.load_operations(db.parent)
    live = {item.id: item for item in tool_guides.entries(companion)}
    for path in tool_guides.WORKBENCH_GUIDES.glob("*.md"):
        assert path.read_text(encoding="utf-8").startswith("# ")
        assert live[path.stem].guide in tool_guides.installed_guide(path.stem)
        assert live[path.stem].guide


def test_guide_respects_connection_and_owner_notes(tmp_path, monkeypatch):
    _, _, _, companion, db, project_id = _connected(tmp_path, git=False)
    monkeypatch.setattr("buildbible.onboarding.profile_mcp.get_default_db_path", lambda: db)
    tool_guides.save_note("project", "world", "PRIVATE_MARKER", "", db.parent, companion)
    before = changes.read_events(companion)
    discovery = project_entry(companion, "tester", discovery_only=True)
    profile = profile_entry("tester", [])
    for data in (profile, discovery):
        assert all(call["tool"] in data["available_tools"] for call in data["tool_guide"]["mcp"])
        assert not data["task_access"] and "PRIVATE_MARKER" not in json.dumps(data)
    assert "tool_help" not in str(discovery["tool_guide"])
    assert "tool-help" not in str(profile["tool_guide"])
    calls = profile["tool_guide"]["mcp"]
    assert calls[0]["tool"] == "list_projects"
    assert all("project_id" in call["arguments"] for call in calls[1:])
    connection = ProfileWorkbench("tester", [project_id])
    assert "PRIVATE_MARKER" in connection.tool_help(project_id, "world")
    with pytest.raises(ValueError, match="не разрешён"):
        connection.tool_help("other", "world")
    assert "PRIVATE_MARKER" not in tool_guides.installed_guide("world")

    async def steps(session):
        entry = json.loads(_text(await session.call_tool("agent_entry", {})))
        assert "PRIVATE_MARKER" not in str(entry["tool_guide"])
        calls = entry["tool_guide"]["mcp"]
        schemas = {t.name: t.model_dump(by_alias=True)["inputSchema"] for t in (await session.list_tools()).tools}
        for call in calls:
            schema = schemas[call["tool"]]
            assert set(schema.get("required", [])) <= call["arguments"].keys() <= schema["properties"].keys()
        assert "world" in _text(await session.call_tool(calls[0]["tool"], calls[0]["arguments"]))
        assert "PRIVATE_MARKER" in _text(await session.call_tool(calls[1]["tool"], {"tool": "world"}))

    asyncio.run(_session_run(companion, steps))
    assert changes.read_events(companion) == before
