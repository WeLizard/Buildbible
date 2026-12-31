"""The delivery gate permits CAS coordination, but never global agent setup."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from buildbible.storage.safe_io import atomic_write_file_cas


@pytest.fixture
def delivery():
    path = Path(__file__).resolve().parents[1] / "tools/e2e/installed_check.py"
    spec = importlib.util.spec_from_file_location("installed_check", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(profile, relative, content=b"existing settings"):
    target = profile / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def test_real_cas_write_is_not_global_agent_setup(tmp_path, monkeypatch, delivery):
    profile = tmp_path / "profile"
    write(profile, ".claude/settings.json")
    write(profile, ".codex/config.toml")
    before = delivery.snapshot(profile)
    monkeypatch.setattr(Path, "home", lambda: profile)

    atomic_write_file_cas(tmp_path / "companion" / "result.json", "{}")

    ok, changes = delivery.audit_home(before, delivery.snapshot(profile))
    assert ok
    assert len(changes["coordination_locks"]) == 1
    assert changes["unexpected_added"] == changes["modified"] == changes["removed"] == []


@pytest.mark.parametrize("relative", [
    ".claude.json", ".claude/skills/buildbible/SKILL.md", ".codex/hooks.json",
    ".agents/skills/buildbible/SKILL.md", ".buildbible/settings.json",
    ".buildbible/locks/not-a-lock.lock",
])
def test_new_agent_setup_or_unknown_home_file_fails(tmp_path, delivery, relative):
    write(tmp_path, relative)
    ok, changes = delivery.audit_home({}, delivery.snapshot(tmp_path))
    assert not ok
    assert changes["unexpected_added"] == [relative]


@pytest.mark.parametrize("action", ["modify", "remove"])
@pytest.mark.parametrize("relative", [".claude/settings.json", ".codex/config.toml"])
def test_existing_agent_settings_must_remain_unchanged(tmp_path, delivery, relative, action):
    settings = write(tmp_path, relative)
    before = delivery.snapshot(tmp_path)
    if action == "modify":
        settings.write_bytes(b"replaced")
    else:
        settings.unlink()

    ok, changes = delivery.audit_home(before, delivery.snapshot(tmp_path))
    assert not ok
    assert changes["modified" if action == "modify" else "removed"] == [relative]


def test_expected_lock_name_does_not_hide_unexpected_content(tmp_path, delivery):
    relative = ".buildbible/locks/" + "a" * 64 + ".lock"
    write(tmp_path, relative, b"not an empty coordination lock")
    ok, changes = delivery.audit_home({}, delivery.snapshot(tmp_path))
    assert not ok
    assert changes["unexpected_added"] == [relative]
    assert changes["coordination_locks"] == []
