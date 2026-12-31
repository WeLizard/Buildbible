"""The public HTTPS gateway wrapper around the one full Studio and the read-only guest view."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.server.app import create_app
from buildbible.server.household_guest import create_guest_app
from buildbible.server.public_studio import GATEWAY_KEY, GATEWAY_USER, PublicStudio, create_configured_public_studio

ORIGIN = "https://bb.example.net"
KEY = "a" * 64
OWNER = {GATEWAY_KEY: KEY, GATEWAY_USER: "owner"}
GUEST = {GATEWAY_KEY: KEY, GATEWAY_USER: "guest"}
WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"


def _gateway(tmp_path):
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    (snapshot / "README.md").write_text("# Demo\n", encoding="utf-8")
    studio = create_app(db_path=tmp_path / "state" / "bb.db", allowed_hosts=["bb.example.net"])
    guest = create_guest_app(snapshot_root=snapshot, project_id="demo", public_origin=ORIGIN,
                             public_gateway=True, display_name="Demo")
    gateway = PublicStudio(studio, guest, origin=ORIGIN, gateway_key=KEY, owner_user="owner", guest_user="guest")
    return studio, guest, gateway


def test_gateway_requires_host_key_and_known_identity(tmp_path):
    studio, _, gateway = _gateway(tmp_path)
    wrong_host = TestClient(gateway, base_url="https://evil.example.net")
    assert wrong_host.get("/api/health", headers=OWNER).status_code == 400
    client = TestClient(gateway, base_url=ORIGIN)
    assert client.get("/api/health").status_code == 401
    assert client.get("/api/health", headers={GATEWAY_KEY: "b" * 64, GATEWAY_USER: "owner"}).status_code == 401
    assert client.get("/api/health", headers={GATEWAY_KEY: KEY, GATEWAY_USER: "stranger"}).status_code == 403
    assert client.get("/api/health", headers=OWNER).status_code == 200


def test_owner_through_gateway_gets_full_studio_with_public_session(tmp_path):
    studio, _, gateway = _gateway(tmp_path)
    client = TestClient(gateway, base_url=ORIGIN)
    # A spoofed local owner token is removed; the gateway injects the real owner identity.
    headers = {**OWNER, "X-BuildBible-Owner-Token": "spoofed"}
    session = client.get("/api/session", headers=headers)
    assert session.status_code == 200
    data = session.json()
    assert data["is_owner"] is True and data["public_gateway"] is True and data["local_signin"] is False
    page = client.get("/", headers=OWNER)
    assert page.status_code == 200 and "BuildBible Studio" in page.text
    # No reduced owner allowlist: a write route outside the old owner_route policy reaches the app.
    same_origin = {**OWNER, "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
    assert client.post("/api/connected", headers=same_origin, json={}).status_code == 422
    # Cross-site writes stay closed.
    assert client.post("/api/connected", headers=OWNER, json={}).status_code == 403
    assert client.post("/api/connected", headers={**OWNER, "Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
                       json={}).status_code == 403
    # Local sign-in endpoints are not part of the external gateway.
    assert client.get("/auth/bootstrap", headers=OWNER, follow_redirects=False).status_code == 403


def test_guest_through_gateway_sees_only_guest_view_without_login(tmp_path):
    studio, guest, gateway = _gateway(tmp_path)
    client = TestClient(gateway, base_url=ORIGIN)
    redirect = client.get("/", headers=GUEST, follow_redirects=False)
    assert redirect.status_code == 303 and redirect.headers["location"] == "/guest/"
    home = client.get("/guest/", headers=GUEST)
    assert home.status_code == 200
    assert "Гостевой просмотр" in home.text and "Управление входом" in home.text
    assert "Пароль гостевого доступа" not in home.text
    assert client.get("/api/session", headers=GUEST).status_code == 403
    assert client.get("/api/connected", headers=GUEST).status_code == 403
    assert client.post("/guest/login", headers=GUEST).status_code == 403
    # Without the gateway state the guest app refuses instead of showing a login page.
    direct = TestClient(guest, base_url=ORIGIN)
    assert direct.get("/guest/").status_code == 401


@pytest.mark.parametrize("url, link", [("/account?a=1&b=2", 'href="/account?a=1&amp;b=2"'), ("", "")])
def test_the_page_of_the_gateway_for_signing_in_is_named_in_the_settings(tmp_path, monkeypatch, url, link):
    (tmp_path / "snapshot").mkdir()
    config = {"origin": ORIGIN, "snapshot_root": str(tmp_path / "snapshot"), "project_id": "demo", "gateway_key": KEY,
              "owner_user": "owner", "guest_user": "guest", "account_url": url}
    (tmp_path / "public.json").write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("BUILDBIBLE_PUBLIC_STUDIO_CONFIG", str(tmp_path / "public.json"))
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    home = TestClient(create_configured_public_studio(), base_url=ORIGIN).get("/guest/", headers=GUEST).text
    assert ("Управление входом" in home) == bool(url) and link in home


def test_local_studio_session_has_no_public_gateway_marker(tmp_path):
    studio, _, _ = _gateway(tmp_path)
    local = TestClient(studio, base_url=ORIGIN)
    local.headers["X-BuildBible-Owner-Token"] = studio.state.session_mgr.owner_token
    data = local.get("/api/session").json()
    assert data["is_owner"] is True and "public_gateway" not in data


def test_configured_public_studio_factory(tmp_path, monkeypatch):
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    (snapshot / "README.md").write_text("# Demo\n", encoding="utf-8")
    config = tmp_path / "studio.json"
    import json
    config.write_text(json.dumps({
        "origin": ORIGIN, "gateway_key": KEY, "owner_user": "owner", "guest_user": "guest",
        "snapshot_root": str(snapshot), "project_id": "demo", "display_name": "Demo",
    }), encoding="utf-8")
    monkeypatch.setenv("BUILDBIBLE_PUBLIC_STUDIO_CONFIG", str(config))
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    gateway = create_configured_public_studio()
    client = TestClient(gateway, base_url=ORIGIN)
    assert client.get("/api/session", headers=OWNER).json()["public_gateway"] is True


def test_remote_mode_ui_hooks_are_wired():
    studio_js = (WEB / "studio.js").read_text(encoding="utf-8")
    index = (WEB / "index.html").read_text(encoding="utf-8")
    connected = (WEB / "connected.js").read_text(encoding="utf-8")
    toolview = (WEB / "toolview.js").read_text(encoding="utf-8")
    css = (WEB / "studio.css").read_text(encoding="utf-8")
    assert "sess.public_gateway" in studio_js and "dataset.publicGateway = 'true'" in studio_js
    assert 'id="workspace-status"' in index
    assert "error.status !== 503" in connected and "workspaceStatus" in connected
    assert "outsideUrl" in connected and "p.public_url" in connected
    assert "isRemote" in toolview and "mountedUrl" in toolview and "showsInside" in toolview
    assert ".cx-workspace-status" in css


def test_server_frontend_never_substitutes_local_project_data_when_the_pc_relay_is_unavailable(tmp_path):
    studio, guest, _ = _gateway(tmp_path)
    public = PublicStudio(studio, guest, origin=ORIGIN, gateway_key=KEY, owner_user="owner",
                          guest_user="guest", server_shell=True)
    client = TestClient(public, base_url=ORIGIN)
    assert client.get("/api/session", headers=OWNER).status_code == 200
    assert client.get("/static/timeline.js", headers=OWNER).status_code == 200
    failed = client.get("/api/connected", headers=OWNER)
    assert failed.status_code == 503 and "ПК" in failed.json()["detail"]
    assert client.post("/api/workbench/tools/review-board/action",
                       headers={**OWNER, "Origin": ORIGIN}, json={}).status_code == 503
    assert client.post("/api/workbench/plugins", headers={**OWNER, "Origin": ORIGIN}, json={}).status_code == 403
    assert client.get("/api/connected", headers=GUEST).status_code == 403


def test_direct_links_for_project_tab_and_operation():
    studio_js = (WEB / "studio.js").read_text(encoding="utf-8")
    connected = (WEB / "connected.js").read_text(encoding="utf-8")
    workbench = (WEB / "workbench.js").read_text(encoding="utf-8")
    assert "new URLSearchParams(window.location.search)" in studio_js and "placeFromUrl" in studio_js
    assert "place.tab" in connected
    assert "URLSearchParams(location.search)" in workbench and "get('op')" in workbench


def test_the_screen_goes_outside_packed_and_is_kept_by_the_browser_but_his_data_is_not(tmp_path):
    client = TestClient(_gateway(tmp_path)[2], base_url=ORIGIN)
    packed = {**OWNER, "accept-encoding": "gzip"}
    code = client.get("/static/connected.js", headers=packed)
    assert code.headers["content-encoding"] == "gzip" and code.content == (WEB / "connected.js").read_bytes()
    assert code.headers["cache-control"] == "private, no-cache"
    again = client.get("/static/connected.js", headers={**packed, "if-none-match": code.headers["etag"]})
    assert again.status_code == 304 and again.headers["cache-control"] == "private, no-cache"
    assert client.get("/api/session", headers=packed).headers["cache-control"] == "private, no-store"
    assert client.get("/", headers=packed).headers["cache-control"] == "private, no-store"
