"""Security and lifecycle contract for BuildBible's QR-paired mobile device.

These tests use two app instances backed by one SQLite file: the owner's local
Studio mints/revokes devices and the public mobile listener validates them.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from buildbible.server.app import create_app


ORIGIN = "https://bb.example.test"
DEVICE_COOKIE = "__Host-bb_device"


def _apps(tmp_path):
    db_path = tmp_path / "mobile.db"
    local = create_app(db_path=db_path, mobile_origin=ORIGIN)
    mobile = create_app(db_path=db_path, mobile_origin=ORIGIN, mobile_only=True)
    return local, mobile


def _owner_headers(app):
    return {"X-BuildBible-Owner-Token": app.state.session_mgr.owner_token}


def _mint_pairing(local_client, app, label="Phone"):
    response = local_client.post(
        "/api/mobile-device/pairings",
        json={"label": label},
        headers=_owner_headers(app),
    )
    assert response.status_code in {200, 201}, response.text
    payload = response.json()
    assert payload["url"].startswith(f"{ORIGIN}/pair#")
    assert payload.get("qr")
    assert payload.get("expires_in", 0) > 0
    code = urlsplit(payload["url"]).fragment
    assert code
    return payload, code


def _pair(mobile_client, code, *, origin=ORIGIN):
    return mobile_client.post("/pair", json={"code": code}, headers={"Origin": origin})


def _approve(owner, local, phone):
    assert phone.get("/api/connected").status_code == 401
    state = phone.get("/pair/status").json()
    assert state["state"] == "pending"
    assert len(state["verification"]) == 6
    headers = _owner_headers(local)
    devices = owner.get("/api/mobile-device/status", headers=headers).json()["devices"]
    device = next(item for item in devices if item["verification"] == state["verification"])
    assert owner.post(f"/api/mobile-device/{device['id']}/approve", headers=headers).status_code == 204


def test_qr_pairing_creates_mobile_only_session_and_scoped_reads(tmp_path):
    local, mobile = _apps(tmp_path)
    owner = TestClient(local)
    phone = TestClient(mobile, base_url=ORIGIN)

    pairing, code = _mint_pairing(owner, local)
    assert phone.get("/pair").status_code == 200

    accepted = _pair(phone, code)
    assert accepted.status_code == 204
    cookie = accepted.headers.get("set-cookie", "").lower()
    assert DEVICE_COOKIE.lower() in cookie
    assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
    _approve(owner, local, phone)

    session = phone.get("/api/session")
    assert session.status_code == 200
    assert session.json()["authenticated"] is True
    assert session.json()["is_owner"] is False
    assert session.json()["mobile"] is True

    # The mobile identity may inspect the Studio's connected-project index,
    # but it must not gain owner-only project management or filesystem routes.
    assert phone.get("/api/connected").status_code == 200
    origin = {"Origin": ORIGIN}
    assert phone.get("/api/fs/browse").status_code == 403
    assert phone.get("/api/connected/project/capabilities").status_code == 403
    assert phone.get("/api/connected/project/capabilities/local.demo/workbench").status_code == 403
    assert phone.put("/api/connected/project/capabilities/local.demo", json={}, headers=origin).status_code == 403
    assert phone.post("/api/capabilities/import", json={}, headers=origin).status_code == 403
    assert phone.get("/api/connected/project/snapshots").status_code == 403
    assert phone.get("/api/connected/project/snapshots/capture/image.png").status_code == 403
    assert phone.post("/api/projects", json={"id": "x"}, headers=origin).status_code == 403
    assert phone.post("/api/runner/recover", headers=origin).status_code == 403
    # Questions may be read and decided from a phone (which ones: questions.decide); an agent is not started from it.
    assert phone.get("/api/questions").status_code == 200
    decide = "/api/connected/project/questions/decide"
    assert phone.post(decide, json={"decisions": [{"id": "x", "text": "Yes"}]}, headers=origin).status_code == 404
    assert phone.post(decide.replace("decide", "take-back"), json={"events": ["e-1"]}, headers=origin).status_code == 404
    assert phone.post("/api/connected/project/runs/run-1/continue", json={"text": "Yes"}, headers=origin).status_code == 403

    status = owner.get("/api/mobile-device/status", headers=_owner_headers(local))
    assert status.status_code == 200
    body = status.json()
    devices = body.get("devices", body if isinstance(body, list) else None)
    assert isinstance(devices, list)
    assert any(device.get("label") == "Phone" for device in devices)
    assert pairing["url"].startswith(ORIGIN)


def test_pairing_is_single_use_and_device_revocation_is_shared_between_apps(tmp_path):
    local, mobile = _apps(tmp_path)
    owner = TestClient(local)
    phone = TestClient(mobile, base_url=ORIGIN)
    _, code = _mint_pairing(owner, local, "Tablet")

    accepted = _pair(phone, code)
    assert accepted.status_code == 204
    replay = _pair(TestClient(mobile, base_url=ORIGIN), code)
    assert replay.status_code in {400, 401, 403, 410}
    _approve(owner, local, phone)

    status = owner.get("/api/mobile-device/status", headers=_owner_headers(local))
    assert status.status_code == 200
    payload = status.json()
    devices = payload.get("devices", payload if isinstance(payload, list) else None)
    device = next(item for item in devices if item.get("label") == "Tablet")
    device_id = device.get("id", device.get("device_id"))
    assert device_id

    revoked = owner.delete(
        f"/api/mobile-device/{device_id}", headers=_owner_headers(local)
    )
    assert revoked.status_code in {200, 204}
    assert phone.get("/api/session").status_code == 401
    assert phone.get("/api/connected").status_code == 401


def test_mobile_listener_rejects_owner_credentials_and_owner_bootstrap(tmp_path):
    local, mobile = _apps(tmp_path)
    phone = TestClient(mobile, base_url=ORIGIN)

    assert phone.get("/api/connected", headers=_owner_headers(local)).status_code == 401
    assert phone.post("/api/runner/recover", headers=_owner_headers(local)).status_code == 401
    assert phone.get("/auth/bootstrap?code=not-a-valid-code", follow_redirects=False).status_code in {403, 404}


def test_pair_endpoint_requires_exact_configured_origin_and_allowed_host(tmp_path):
    local, mobile = _apps(tmp_path)
    owner = TestClient(local)
    _, code = _mint_pairing(owner, local, "Origin check")

    wrong_origin = _pair(
        TestClient(mobile, base_url=ORIGIN), code, origin="https://attacker.example"
    )
    assert wrong_origin.status_code == 403

    wrong_host = TestClient(mobile, base_url=ORIGIN).get(
        "/pair", headers={"Host": "attacker.example"}
    )
    assert wrong_host.status_code == 400
