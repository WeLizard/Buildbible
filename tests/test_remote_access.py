"""Access to the Studio from a phone away from home (owner's request 31.12.2026).

The ways are data; switching one on starts the way's program and then the separate phone entrance with the
address the program gave; switching off, or a tunnel that dropped, stops both. A stand-in program plays the tunnel
(tests/fake_tunnel.py): nothing is installed and nothing faces the internet. The phone entrance is the real one,
started as its own process, so pairing and refusals are checked on it."""
from __future__ import annotations

import http.client
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import remote_access
from buildbible.server.app import create_app
from buildbible.server.mobile_device import Devices, SHORT_TRIES

ROOT = Path(__file__).resolve().parents[1]
FAKE = Path(__file__).with_name("fake_tunnel.py")


def _shim(bin_dir: Path) -> None:
    """``faketunnel`` on PATH runs the stand-in, as a real tunnel program would be found."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        (bin_dir / "faketunnel.cmd").write_text(f'@"{sys.executable}" "{FAKE}" %*\r\n', encoding="ascii")
    else:
        script = bin_dir / "faketunnel"
        script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n', encoding="ascii")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)


def _catalog(tmp_path: Path) -> Path:
    data = remote_access.load()
    fake: dict = {key: "проверка" for key in remote_access._TEXT}
    fake.update({"id": "fake-quick", "title": "Подставной туннель", "steady": False, "limits": [],
                 "find": {"commands": ["faketunnel"]}, "run": ["{port}"],
                 "address_from": {"output": r"https://fake-[0-9]+\.example\.test"}})
    data["ways"].append(fake)
    path = tmp_path / "ways.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _env(tmp_path: Path, **extra) -> dict:
    bin_dir = tmp_path / "bin"
    _shim(bin_dir)
    env = {k: v for k, v in os.environ.items() if not k.startswith("FAKE_TUNNEL")}
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env.update(extra)
    return env


def _studio(tmp_path: Path, **env_extra):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    access = app.state.remote_access
    access.catalog_path = _catalog(tmp_path)
    access.env = _env(tmp_path, **env_extra)
    access.listener_wait = 90.0
    access.address_wait = 30.0
    return app, access


def _owner(app):
    return {"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}


def _wait(access, phases, timeout=120.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = access.overview()["state"]
        if state["phase"] in phases:
            return state
        time.sleep(0.2)
    raise AssertionError(f"still {access.overview()['state']} ({access.overview()['output']})")


def _phone(port, method, path, *, host, body=None, cookie=None, origin=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Host": host}
    if body is not None:
        body = json.dumps(body)
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    if origin:
        headers["Origin"] = origin
    conn.request(method, path, body=body, headers=headers)
    response = conn.getresponse()
    data = response.read()
    cookie_header = response.getheader("Set-Cookie")
    conn.close()
    return response.status, data, cookie_header


def _closed(port) -> bool:
    try:
        http.client.HTTPConnection("127.0.0.1", port, timeout=2).request("GET", "/api/health")
    except OSError:
        return True
    return False


def test_the_catalog_of_ways_is_valid_and_says_price_and_who_sees():
    ways = remote_access.load()["ways"]
    ids = {way["id"] for way in ways}
    assert {"tailscale", "cloudflare-quick", "ngrok", "caddy-domain", "own-server", "address-ready"} <= ids
    for way in ways:
        assert way["price"] and way["who_sees"] and way["address"]
        if way.get("run") is not None:
            assert way["terms"].startswith("https://") and way["site"].startswith("https://")
            assert "{port}" in " ".join(way["run"]), way["id"]  # a tunnel points at the phone entrance only
    quick = next(way for way in ways if way["id"] == "cloudflare-quick")
    assert quick["steady"] is False and any("SSE" in text for text in quick["limits"])


def test_the_catalog_refuses_fields_that_let_an_option_through(tmp_path):
    data = remote_access.load()
    data["ways"][0]["fields"] = [{"id": "server", "label": "x", "pattern": "^.+$"}]
    assert any("option" in problem for problem in remote_access.validate(data))
    data = remote_access.load()
    data["ways"][0]["run"] = ["{secret}"]
    assert any("unknown {secret}" in problem for problem in remote_access.validate(data))


def test_fields_are_checked_before_anything_starts(tmp_path):
    access = remote_access.RemoteAccess(tmp_path, env=_env(tmp_path))
    with pytest.raises(ValueError, match="Сервер для SSH"):
        access.enable("own-server", {"server": "-oProxyCommand=calc", "remote_port": "18791", "domain": "a.example.net"})
    with pytest.raises(ValueError, match="Ваш домен"):
        access.enable("caddy-domain", {"domain": "https://a.example.net/path"})
    with pytest.raises(ValueError, match="HTTPS-адрес"):
        access.enable("address-ready", {"address": "http://plain.example.net"})
    assert access.overview()["state"]["phase"] == "off" and not access.settings()["enabled"]


def test_a_way_without_its_program_says_what_to_install(tmp_path):
    app, access = _studio(tmp_path)
    access.env = {"PATH": str(tmp_path / "empty")}
    with TestClient(app) as client:
        listing = client.get("/api/remote-access", headers=_owner(app)).json()
        tailscale = next(way for way in listing["ways"] if way["id"] == "tailscale")
        assert tailscale["needs_program"] and not tailscale["installed"]
        ready = next(way for way in listing["ways"] if way["id"] == "address-ready")
        assert ready["installed"]
        refused = client.post("/api/remote-access/enable", json={"way": "fake-quick"}, headers=_owner(app))
        assert refused.status_code == 400 and "не найдена" in refused.json()["detail"]


def test_only_the_owner_switches_access_on(tmp_path):
    app, _ = _studio(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/remote-access").status_code == 401
        assert client.post("/api/remote-access/enable", json={"way": "fake-quick"}).status_code in (401, 403)


def test_switch_on_pair_by_short_code_refuse_strangers_and_switch_off(tmp_path):
    app, access = _studio(tmp_path)
    owner = _owner(app)
    with TestClient(app) as client:
        assert client.get("/api/mobile-device/status", headers=owner).json()["enabled"] is False
        answer = client.post("/api/remote-access/enable", json={"way": "fake-quick", "autostart": True}, headers=owner)
        assert answer.status_code == 200, answer.text
        state = _wait(access, {"on", "failed"})
        assert state["phase"] == "on", access.overview()
        port = access.settings()["port"]
        assert port != 8790
        origin = state["address"]
        assert origin == f"https://fake-{port}.example.test"  # the tunnel was pointed at the phone entrance
        host = origin.split("://")[1]
        status = client.get("/api/mobile-device/status", headers=owner).json()
        assert status == {"enabled": True, "origin": origin, "devices": []}

        # Strangers: no cookie, a wrong host, the owner's key from outside.
        assert _phone(port, "GET", "/api/connected", host=host)[0] == 401
        assert _phone(port, "GET", "/api/health", host="evil.example.test")[0] == 400
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/api/connected", headers={"Host": host, **owner})
        assert conn.getresponse().status == 401
        conn.close()

        pairing = client.post("/api/mobile-device/pairings", json={"label": "Айфон"}, headers=owner).json()
        assert pairing["url"].startswith(origin + "/pair#")
        assert re.fullmatch(r"[A-Z2-9]{4}-[A-Z2-9]{4}", pairing["short"])
        # The installed app of an iPhone types the short code; spaces and small letters are forgiven.
        typed = " " + pairing["short"].replace("-", " ").lower() + " "
        code, _, cookie = _phone(port, "POST", "/pair", host=host, body={"short": typed}, origin=origin)
        assert code == 204 and cookie
        cookie = cookie.split(";")[0]
        assert _phone(port, "GET", "/api/connected", host=host, cookie=cookie)[0] == 401  # the PC has not confirmed
        pending = json.loads(_phone(port, "GET", "/pair/status", host=host, cookie=cookie)[1])
        assert pending["state"] == "pending"
        device = next(d for d in client.get("/api/mobile-device/status", headers=owner).json()["devices"]
                      if d["verification"] == pending["verification"])
        assert client.post(f"/api/mobile-device/{device['id']}/approve", headers=owner).status_code == 204
        assert _phone(port, "GET", "/api/connected", host=host, cookie=cookie)[0] == 200
        assert _phone(port, "GET", "/api/fs/browse", host=host, cookie=cookie)[0] == 403

        off = client.post("/api/remote-access/disable", headers=owner).json()
        assert off["state"]["phase"] == "off" and off["enabled"] is False
        assert _closed(port)
        status = client.get("/api/mobile-device/status", headers=owner).json()
        assert status["enabled"] is False and status["devices"]  # a phone can be unlinked while access is off
        assert client.delete(f"/api/mobile-device/{device['id']}", headers=owner).status_code == 204
        assert client.get("/api/mobile-device/status", headers=owner).json()["devices"] == []
        assert access.settings()["autostart"] is True  # switching off keeps the owner's choice for next time


def test_a_dropped_tunnel_switches_the_phone_entrance_off(tmp_path):
    drop = tmp_path / "drop-the-tunnel"
    app, access = _studio(tmp_path, FAKE_TUNNEL_DIES_WHEN=str(drop))
    with TestClient(app) as client:
        client.post("/api/remote-access/enable", json={"way": "fake-quick"}, headers=_owner(app))
        assert _wait(access, {"on", "failed"})["phase"] == "on", access.overview()
        port = access.settings()["port"]
        drop.touch()
        state = _wait(access, {"failed"}, timeout=60)
        assert "туннеля остановилась" in state["message"]
        assert _closed(port)
        assert client.get("/api/mobile-device/status", headers=_owner(app)).json()["enabled"] is False
        assert any("the fake tunnel stops" in line for line in access.overview()["output"])


def test_a_tunnel_without_an_address_is_said_and_stopped(tmp_path):
    app, access = _studio(tmp_path, FAKE_TUNNEL_SILENT="1")
    access.address_wait = 20.0  # long enough for the program to start on a busy machine and say its first line
    access.enable("fake-quick", {})
    state = _wait(access, {"failed"}, timeout=60)
    assert "не сообщила адрес" in state["message"]
    assert access.overview()["output"]  # the window shows the program's last lines


def test_the_choice_switches_on_together_with_the_studio(tmp_path):
    app, access = _studio(tmp_path)
    access._save(way="fake-quick", fields={}, enabled=True, autostart=True)
    with TestClient(app):
        assert _wait(access, {"on", "failed"})["phase"] == "on", access.overview()
    assert access.overview()["state"]["phase"] == "off"  # the Studio closed: its programs went with it
    assert access.settings()["enabled"] is True


def test_five_wrong_short_codes_burn_the_pairing(tmp_path):
    devices = Devices(tmp_path, "https://bb.example.test")
    _, short = devices.pairing("Телефон")
    for _ in range(SHORT_TRIES):
        assert devices.claim_short("AAAA-AAAA" if short != "AAAA-AAAA" else "BBBB-BBBB") is None
    assert devices.claim_short(short) is None
    _, short = devices.pairing("Телефон")
    assert devices.claim_short(short)
    assert devices.claim_short(short) is None  # one time only
