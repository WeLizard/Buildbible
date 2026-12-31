"""Security gate, package 0B (WeLizard/BuildBible#2).

Each test states an attack or mistake and requires a refusal. A green run means
these specific paths are closed; it does not claim the whole server is secure.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.core.models import Actor, ActorRole
from buildbible.server.app import create_app
from buildbible.server.security import CONTENT_SECURITY_POLICY, OWNER_COOKIE
from conftest import owner_client

MUTATING_PROBES = [
    ("post", "/api/projects", {"id": "x", "name": "x", "root_path": "/tmp/x"}),
    ("post", "/api/tools/detect", None),
    ("post", "/api/runner/recover", None),
    ("put", "/api/projects/p/files/content", {"path": "README.md", "content": "x"}),
]


@pytest.fixture
def app(tmp_path):
    return create_app(db_path=tmp_path / "gate.db")


def test_session_never_leaks_owner_token(app):
    anon = TestClient(app).get("/api/session")
    assert anon.status_code == 200
    body = anon.json()
    assert body["is_owner"] is False
    assert "owner_token" not in body
    assert app.state.session_mgr.owner_token not in anon.text

    owner = owner_client(app).get("/api/session")
    assert owner.json()["is_owner"] is True
    assert app.state.session_mgr.owner_token not in owner.text


def test_loopback_without_credentials_is_rejected_everywhere(app):
    client = TestClient(app)  # the test client connects from loopback
    assert client.get("/api/projects").status_code == 401
    for method, path, payload in MUTATING_PROBES:
        res = getattr(client, method)(path, json=payload) if payload is not None else getattr(client, method)(path)
        assert res.status_code == 401, (method, path, res.status_code)


def test_public_allowlist_is_minimal(app):
    client = TestClient(app)
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200  # the Studio shell itself is static


def test_bootstrap_code_is_single_use_and_sets_httponly_cookie(app):
    client = TestClient(app)
    code = app.state.session_mgr.issue_bootstrap_code()

    first = client.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
    assert first.status_code == 303
    set_cookie = first.headers["set-cookie"].lower()
    assert OWNER_COOKIE in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=strict" in set_cookie

    assert client.get("/api/session").json()["is_owner"] is True
    assert client.get("/api/projects").status_code == 200

    replay = TestClient(app).get(f"/auth/bootstrap?code={code}", follow_redirects=False)
    assert replay.status_code == 403
    assert TestClient(app).get("/auth/bootstrap?code=guess", follow_redirects=False).status_code == 403


def _cookie_client(app):
    client = TestClient(app)
    client.cookies.set(OWNER_COOKIE, app.state.session_mgr.owner_token)
    return client


def test_cookie_session_rejects_cross_origin_state_change(app, tmp_path):
    client = _cookie_client(app)
    payload = {"id": "csrf", "name": "csrf", "root_path": str(tmp_path / "csrf")}

    evil_origin = client.post("/api/projects", json=payload, headers={"Origin": "http://evil.example"})
    assert evil_origin.status_code == 403
    other_port = client.post("/api/projects", json=payload, headers={"Origin": "http://localhost:5173"})
    assert other_port.status_code == 403
    cross_site = client.post("/api/projects", json=payload, headers={"Sec-Fetch-Site": "cross-site"})
    assert cross_site.status_code == 403
    assert not (tmp_path / "csrf").exists()

    # Review on WeLizard/BuildBible#3: a cookie write must carry a same-origin signal.
    no_signal = client.post("/api/projects", json=payload)
    assert no_signal.status_code == 403
    other_scheme = client.post("/api/projects", json=payload, headers={"Origin": "https://testserver"})
    assert other_scheme.status_code == 403
    null_origin = client.post("/api/projects", json=payload, headers={"Origin": "null"})
    assert null_origin.status_code == 403
    same_site_not_origin = client.post("/api/projects", json=payload, headers={"Sec-Fetch-Site": "same-site"})
    assert same_site_not_origin.status_code == 403
    assert not (tmp_path / "csrf").exists()

    only_fetch_site = client.post("/api/projects", json={**payload, "id": "csrf2", "root_path": str(tmp_path / "csrf2")},
                                  headers={"Sec-Fetch-Site": "same-origin"})
    assert only_fetch_site.status_code == 201
    same_origin = client.post("/api/projects", json=payload,
                              headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"})
    assert same_origin.status_code == 201


def test_header_token_writes_do_not_need_browser_signals(app, tmp_path):
    """CLI path: an explicit owner header cannot be forged cross-origin without CORS."""
    res = owner_client(app).post("/api/projects", json={"id": "cli", "name": "cli", "root_path": str(tmp_path / "cli")})
    assert res.status_code == 201


def test_untrusted_host_is_rejected(app):
    client = owner_client(app)
    res = client.get("/api/projects", headers={"Host": "attacker.example"})
    assert res.status_code == 400


def test_no_cors_grant_for_other_local_origins(app):
    res = owner_client(app).get("/api/projects", headers={"Origin": "http://localhost:5173"})
    assert "access-control-allow-origin" not in {k.lower() for k in res.headers}
    assert "access-control-allow-credentials" not in {k.lower() for k in res.headers}


def test_security_headers_present(app):
    res = TestClient(app).get("/")
    assert res.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert "script-src 'self'" in CONTENT_SECURITY_POLICY
    assert "'unsafe-inline'" not in CONTENT_SECURITY_POLICY.split("script-src", 1)[1].split(";", 1)[0]
    assert res.headers["x-frame-options"] == "DENY"
    assert "wasm-unsafe-eval" not in CONTENT_SECURITY_POLICY


def test_tool_pages_may_compile_webassembly_and_nothing_more(app):
    # tool pages run recognition and 3D runtimes in the browser: WebAssembly, never script eval
    res = TestClient(app).get("/static/tools/font-viewer/index.html")
    policy = res.headers["content-security-policy"]
    script = policy.split("script-src", 1)[1].split(";", 1)[0].split()
    assert script == ["'self'", "'wasm-unsafe-eval'"]
    assert "frame-ancestors 'self'" in policy


def test_studio_shell_has_no_inline_scripts():
    html = (Path(__file__).resolve().parents[1] / "src/buildbible/web/index.html").read_text(encoding="utf-8")
    import re
    for tag in re.findall(r"<script\b[^>]*>", html):
        assert "src=" in tag, f"inline script would be blocked by CSP: {tag}"


def test_private_source_is_fail_closed_without_actor(tmp_path):
    from buildbible.storage.project_store import ProjectStore
    from buildbible.storage.db import DatabaseManager
    from buildbible.services.project_service import ProjectService

    svc = ProjectService(ProjectStore(DatabaseManager(tmp_path / "ps.db")))
    root = tmp_path / "proj"
    project = svc.create_project(project_id="priv", name="Priv", root_path=str(root))
    private_dir = root / "secret"
    private_dir.mkdir(parents=True)
    (private_dir / "notes.md").write_text("secret", encoding="utf-8")
    svc.add_source(project.id, source_id="secret", name="Secret",
                   uri_or_path=str(private_dir), type="local_dir", is_private=True)

    assert all(s.source_id != "secret" for s in svc.list_sources(project.id))
    with pytest.raises(PermissionError):
        svc.resolve_source_path(project.id, "secret", "notes.md")

    owner = Actor(id="owner", role=ActorRole.OWNER)
    assert any(s.source_id == "secret" for s in svc.list_sources(project.id, actor=owner))
    assert svc.resolve_source_path(project.id, "secret", "notes.md", actor=owner).endswith("notes.md")
