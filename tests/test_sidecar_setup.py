import json
import sys
from pathlib import Path

import pytest

from tools import antigravity_sidecar as sidecar
from buildbible.onboarding import agent_setup


def _fixture(tmp_path, monkeypatch):
    companion = tmp_path / "companion"
    (companion / ".buildbible").mkdir(parents=True)
    (companion / ".buildbible" / "project.json").write_text("{}", encoding="utf-8")
    settings = tmp_path / ".gemini" / "config"
    settings.mkdir(parents=True)
    config_file = settings / "mcp_config.json"
    command = sys.executable
    entry = agent_setup.cli_argv(command)[1:] + ["mcp", str(companion.resolve()), "--agent", "antigravity"]
    original = {"mcpServers": {"buildbible-demo": {"command": command, "args": entry}}}
    config_file.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(sidecar.window_wake, "status", lambda _companion: {"state": "idle"})
    monkeypatch.setattr(sidecar.window_wake, "bind", lambda *_args: {"client": "antigravity-wake"})
    return companion, settings, config_file, original


def test_setup_rejects_nonstandard_mcp_args_without_writing(tmp_path, monkeypatch):
    companion, settings, config_file, original = _fixture(tmp_path, monkeypatch)
    config = json.loads(config_file.read_text(encoding="utf-8"))
    config["mcpServers"]["buildbible-demo"]["args"].append("--extra")
    config_file.write_text(json.dumps(config), encoding="utf-8")
    before = config_file.read_bytes()

    with pytest.raises(ValueError, match="standard Antigravity MCP command"):
        sidecar.setup(companion, "demo", tmp_path)

    assert config_file.read_bytes() == before
    assert not (settings / "sidecars" / "buildbible-demo-wake").exists()


def test_setup_rejects_other_executable_even_with_standard_args(tmp_path, monkeypatch):
    companion, settings, config_file, _original = _fixture(tmp_path, monkeypatch)
    other = tmp_path / "powershell.exe"
    other.write_bytes(b"test-only placeholder")
    config = json.loads(config_file.read_text(encoding="utf-8"))
    entry = config["mcpServers"]["buildbible-demo"]
    entry["command"] = str(other)
    entry["args"] = agent_setup.cli_argv(str(other))[1:] + [
        "mcp", str(companion.resolve()), "--agent", "antigravity"
    ]
    config_file.write_text(json.dumps(config), encoding="utf-8")
    before = config_file.read_bytes()

    with pytest.raises(ValueError, match="verified Python executable"):
        sidecar.setup(companion, "demo", tmp_path)

    assert config_file.read_bytes() == before
    assert not (settings / "sidecars" / "buildbible-demo-wake").exists()


def test_setup_partial_config_write_leaves_no_sidecar_or_config_change(tmp_path, monkeypatch):
    companion, settings, config_file, _original = _fixture(tmp_path, monkeypatch)
    before = config_file.read_bytes()

    replace = sidecar.os.replace
    calls = 0

    def fail_config_replace(source, destination):
        nonlocal calls
        calls += 1
        if calls == 2:
            assert Path(source).is_file()
            assert Path(source).stat().st_size > 0
            raise OSError("simulated write failure")
        return replace(source, destination)

    monkeypatch.setattr(sidecar.os, "replace", fail_config_replace)
    with pytest.raises(OSError, match="simulated write failure"):
        sidecar.setup(companion, "demo", tmp_path)

    assert config_file.read_bytes() == before
    assert not (settings / "sidecars" / "buildbible-demo-wake").exists()


def test_setup_writes_only_its_disabled_sidecar_and_dedicated_mcp_entry(tmp_path, monkeypatch):
    companion, settings, config_file, original = _fixture(tmp_path, monkeypatch)

    side = sidecar.setup(companion, "demo", tmp_path)

    updated = json.loads(config_file.read_text(encoding="utf-8"))
    assert updated["mcpServers"]["buildbible-demo"] == original["mcpServers"]["buildbible-demo"]
    assert updated["mcpServers"]["bb-window-demo"]["args"][-2:] == ["--agent", "antigravity-wake"]
    assert (side / "sidecar.json").is_file()
    assert not (side / "mcp_config.before.json").exists()
    assert sorted(p.name for p in settings.glob("sidecars/*")) == ["buildbible-demo-wake"]
