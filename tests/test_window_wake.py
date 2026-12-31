"""The owner's desktop wake is a delivery request, never a second task queue."""

from pathlib import Path
import pytest
from buildbible.onboarding import duty, window_wake
from test_mcp_server import _project


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    companion = _project(tmp_path)
    duty.set_master(True)
    duty.set_settings(companion, {"enabled": True, "worker": "window", "allow_edits": False})
    window_wake.bind(companion, "desktop", "buildbible-test", "Test desktop")
    return companion


def test_round_trip(c):
    event = duty.post(c, "owner", "BB_PING")
    first = window_wake.request(c)
    assert window_wake.request(c)["id"] == first["id"]
    calls = []

    def send(prompt):
        calls.append(prompt)
        return "example-conversation"

    assert window_wake.run_once(c, send)["state"] == "sent"
    assert len(calls) == 1 and "buildbible-test" in calls[0]
    assert "BB_PING" not in calls[0]  # actual task only goes through the project server
    assert window_wake.run_once(c, send)["state"] == "sent"
    assert len(calls) == 1
    assert duty.inbox(c)[0]["status"] == "pending"  # dispatch is not work
    taken = window_wake.take_bound(c, "desktop", first["id"])["events"]
    assert [row["id"] for row in taken] == [event["id"]]
    window_wake.finish_bound(c, "desktop", first["id"], [event["id"]], "BB_PING_OK")
    assert window_wake.status(c)["state"] == "complete"


def test_empty_disabled_or_edit_mode_do_not_wake(c):
    with pytest.raises(ValueError):
        window_wake.request(c)
    duty.post(c, "owner", "hello")
    duty.set_settings(c, {"allow_edits": True})
    with pytest.raises(ValueError):
        window_wake.request(c)
    duty.set_settings(c, {"allow_edits": False})
    duty.set_master(False)
    with pytest.raises(ValueError):
        window_wake.request(c)


def test_uncertain_is_not_replayed(c):
    duty.post(c, "owner", "hello")
    wake = window_wake.request(c)

    def ambiguous(prompt):
        raise TimeoutError("no response")

    assert window_wake.run_once(c, ambiguous)["state"] == "uncertain"
    assert window_wake.request(c)["id"] == wake["id"]
    assert window_wake.run_once(c, lambda _: pytest.fail("duplicate dispatch"))["state"] == "uncertain"


def test_changed_queue_before_dispatch(c):
    e = duty.post(c, "owner", "hello")
    window_wake.request(c)
    duty.dismiss(c, e["id"])
    assert window_wake.run_once(c, lambda _: pytest.fail("stale dispatch"))["state"] == "not_needed"


def test_busy_queue(c):
    duty.post(c, "owner", "hello")
    duty.take_for_window(c, "other")
    with pytest.raises(ValueError):
        window_wake.request(c)


def test_dispatch_ack_is_not_duty_result(c):
    event = duty.post(c, "owner", "check")
    window_wake.request(c)
    window_wake.run_once(c, lambda _: "conv1")
    duty.dismiss(c, event["id"])
    assert window_wake.status(c)["state"] == "settled"


def test_stop_after_request(c):
    duty.post(c, "owner", "hello")
    window_wake.request(c)
    duty.set_master(False)
    assert window_wake.run_once(c, lambda _: pytest.fail("disabled dispatch"))["state"] == "not_needed"


def test_real_mcp_roundtrip(c):
    from test_desktop_agent_queue import _call

    event = duty.post(c, "owner", "check unique PING_X")
    wake = window_wake.request(c)
    window_wake.run_once(c, lambda _: "test-conversation")
    text, err = _call(c, "desktop", "duty_take", {"wake_id": wake["id"]})
    assert not err and event["id"] in text and "PING_X" in text
    assert wake["id"] in text and "duty_finish" in text and "duty_report" not in text
    # Actor identity and completion are enforced by the existing queue.
    text, err = _call(c, "other", "duty_finish", {"event_ids": [event["id"]], "summary": "wrong"})
    assert duty.inbox(c)[0]["status"] == "taken"
    text, err = _call(
        c, "desktop", "duty_finish", {"event_ids": [event["id"]], "summary": "PING_X_OK", "wake_id": wake["id"]}
    )
    assert not err
    assert window_wake.status(c)["state"] == "complete"


def test_sidecar_setup_matches_exact_server(tmp_path, monkeypatch):
    import importlib.util, json
    from test_mcp_server import _project

    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("sidecar_adapter", root / "tools" / "antigravity_sidecar.py")
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    companion = _project(tmp_path / "project")
    home = tmp_path / "home"
    base = home / ".gemini" / "config"
    base.mkdir(parents=True)
    file = base / "mcp_config.json"
    import sys
    from buildbible.onboarding.agent_setup import cli_argv

    cmd = cli_argv(sys.executable)
    original = {
        "mcpServers": {
            "buildbible-test": {
                "command": cmd[0],
                "args": [*cmd[1:], "mcp", str(companion.resolve()), "--agent", "antigravity"],
            }
        }
    }
    file.write_text(json.dumps(original), encoding="utf-8")
    with pytest.raises(ValueError):
        adapter.setup(companion.resolve(), "wrong", home)
    side = adapter.setup(companion.resolve(), "test", home)
    config = json.loads((side / "sidecar.json").read_text("utf-8"))
    assert config["agent_permissions"]["access_grants"] == [
        "mcp(bb-window-test/duty_take)",
        "mcp(bb-window-test/duty_finish)",
    ]
    assert not (base / "config.json").exists()
    now = json.loads(file.read_text("utf-8"))
    assert now["mcpServers"]["buildbible-test"] == original["mcpServers"]["buildbible-test"]
    assert now["mcpServers"]["bb-window-test"]["args"][-1] == "antigravity-wake"
    assert not (side / "mcp_config.before.json").exists(), (
        "Do not copy the owner's whole configuration into the worker directory"
    )
    with pytest.raises(ValueError):
        adapter.setup(companion.resolve(), "test", home)


def test_sidecar_identity_cannot_share_a_normal_window_claim(c):
    # The normal desktop is already working: it must not be resumed by the adapter.
    duty.post(c, "owner", "work")
    window_wake.request(c)
    duty.take_for_window(c, "antigravity")
    assert window_wake.run_once(c, lambda _: pytest.fail("busy queue dispatch"))["state"] == "not_needed"
    assert duty.take_for_window(c, "antigravity-wake")["events"] == []


def test_dispatch_claim_race(c):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    duty.post(c, "owner", "work")
    window_wake.request(c)
    started, release = Event(), Event()
    calls = []

    def send(prompt):
        calls.append(prompt)
        started.set()
        assert release.wait(5)
        return "conv"

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(window_wake.run_once, c, send)
        assert started.wait(5)
        b = pool.submit(window_wake.run_once, c, send)
        try:
            assert b.result(timeout=3)["state"] == "sending"
        finally:
            release.set()
        assert a.result(timeout=5)["state"] == "sent"
    assert len(calls) == 1


def test_late_wake_cannot_take_new_events(c):
    first = duty.post(c, "owner", "old")
    wake = window_wake.request(c)
    window_wake.run_once(c, lambda _: "conv")
    later = duty.post(c, "owner", "new")
    with pytest.raises(ValueError):
        window_wake.take_bound(c, "desktop", None)
    events = window_wake.take_bound(c, "desktop", wake["id"])["events"]
    assert [e["id"] for e in events] == [first["id"]]
    with pytest.raises(ValueError):
        window_wake.finish_bound(c, "desktop", wake["id"], [later["id"]], "wrong")
    window_wake.finish_bound(c, "desktop", wake["id"], [first["id"]], "ok")
    newer = window_wake.request(c)
    assert newer["id"] != wake["id"]
    with pytest.raises(ValueError):
        window_wake.take_bound(c, "desktop", wake["id"])
    assert any(e["id"] == later["id"] and e["status"] == "pending" for e in duty.inbox(c))


def test_corrupt_delivery_journal_fails_closed(c):
    duty.post(c, "owner", "work")
    window_wake.request(c)
    file = c / "duty" / "window-wake.json"
    file.write_text("{bad", encoding="utf-8")
    assert window_wake.status(c)["state"] == "invalid"
    with pytest.raises(ValueError):
        window_wake.request(c)
    with pytest.raises(ValueError):
        window_wake.run_once(c, lambda _: pytest.fail("corrupt request replayed"))
    assert file.read_text("utf-8") == "{bad"


def test_expired_delivery_never_runs(c):
    import json
    from datetime import timedelta

    duty.post(c, "owner", "work")
    row = window_wake.request(c)
    row["at"] = duty._iso(duty._utc() - timedelta(minutes=16))
    file = c / "duty" / "window-wake.json"
    file.write_text(json.dumps(row), encoding="utf-8")
    assert window_wake.run_once(c, lambda _: pytest.fail("expired request dispatched"))["state"] == "not_needed"
    assert duty.inbox(c)[0]["status"] == "pending"


def test_another_worker_cannot_supply_a_desktop_receipt(c):
    event = duty.post(c, "owner", "check")
    window_wake.request(c)
    window_wake.run_once(c, lambda _: "conv1")
    duty.take_for_window(c, "other")
    duty.finish(c, [event["id"]], "window:other", "done elsewhere")
    assert window_wake.status(c)["state"] == "settled"


def test_restricted_server_has_only_two_tools_even_after_binding_loss(c):
    import asyncio
    from buildbible.onboarding import mcp_server

    binding = c / "duty" / "window-wake-binding.json"
    assert binding.is_file()
    binding.unlink()
    for discovery in (True, False):
        server = mcp_server.build_server(c, "antigravity-wake", discovery_only=discovery)
        tools = asyncio.run(server.list_tools())
        assert {t.name for t in tools} == {"duty_take", "duty_finish"}
    duty.post(c, "owner", "private")
    with pytest.raises(ValueError):
        window_wake.take_bound(c, "antigravity-wake", None)
    assert duty.inbox(c)[0]["status"] == "pending"


def test_binding_change_and_pause_block_late_take(c):
    duty.post(c, "owner", "do not reclaim")
    wake = window_wake.request(c)
    window_wake.run_once(c, lambda _: "conv")
    duty._pause(c, "test")
    with pytest.raises(ValueError):
        window_wake.take_bound(c, "desktop", wake["id"])
    duty.set_settings(c, {"enabled": True})
    path = c / "duty" / "window-wake-binding.json"
    path.write_text(
        path.read_text(encoding="utf-8").replace("buildbible-test", "buildbible-else"), encoding="utf-8"
    )
    with pytest.raises(ValueError):
        window_wake.take_bound(c, "desktop", wake["id"])
    assert duty.inbox(c)[0]["status"] == "pending"


def test_cli_request_is_idempotent_and_does_not_dispatch(c):
    import json
    import os
    import subprocess
    import sys

    queued = duty.post(c, "owner", "CLI check")

    def cli(action):
        command = [sys.executable, "-B", "-m", "buildbible.cli", "duty", str(c), action]
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"), "PYTHONUTF8": "1"}
        return json.loads(subprocess.check_output(command, env=env, timeout=20))

    request = cli("wake-window")
    assert request["events"] == [queued["id"]]
    assert cli("wake-window")["id"] == request["id"]
    assert cli("status")["window_wake"]["state"] == "pending"
    assert duty.inbox(c)[0]["status"] == "pending"


def test_dedicated_mcp_process_never_registers_general_tools(c):
    from test_desktop_agent_queue import _mcp

    async def inventory(session):
        listing = await session.list_tools()
        return {tool.name for tool in listing.tools}

    assert _mcp(c, "antigravity-wake", inventory) == {"duty_take", "duty_finish"}
