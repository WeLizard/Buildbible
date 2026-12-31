"""Guard: tests reach neither the real home nor the real `claude`/`codex` (card A.0)."""
import json
import os
import shutil
from pathlib import Path

from conftest import REAL_CLAUDE_JSON
from buildbible.onboarding import agent_setup as setup


def test_home_and_clients_are_sandboxed(_fake_agent_home, _real_client_config_untouched):
    assert Path.home() == _fake_agent_home
    assert os.environ["BUILDBIBLE_AGENT_HOME"] == str(_fake_agent_home)
    assert Path(shutil.which("claude")).parent == _real_client_config_untouched
    assert Path(setup.find_client("codex")).parent == _real_client_config_untouched
    assert not str(_fake_agent_home).startswith(str(REAL_CLAUDE_JSON.parent) + os.sep + ".claude")


def test_apply_runs_the_fake_client_against_the_fake_home(tmp_path, _fake_agent_home, _real_client_config_untouched):
    from test_agent_setup import _adopted
    _, companion = _adopted(tmp_path)
    planned = setup.plan(companion, "claude", "claude")  # no explicit home: the sandbox variable decides
    results = setup.apply(planned)
    assert any(r["status"] == "подключено" for r in results), results
    names = json.loads((_fake_agent_home / ".claude.json").read_text(encoding="utf-8"))["mcpServers"]
    assert any(n.startswith("buildbible-") for n in names)
    calls = (_real_client_config_untouched / "calls.jsonl").read_text(encoding="utf-8")
    assert "add-json" in calls


def test_explicit_home_is_passed_to_the_client(tmp_path, _real_client_config_untouched):
    from test_agent_setup import _adopted
    _, companion = _adopted(tmp_path)
    other = tmp_path / "other-home"
    setup.apply(setup.plan(companion, "claude", "claude", home=other))
    assert (other / ".claude.json").is_file(), "the client wrote into the plan's home, not the process home"
