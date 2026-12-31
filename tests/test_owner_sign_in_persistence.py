"""Owner signs in once per browser and stays signed in (restart, launcher on a running Studio)."""
import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from buildbible.core import owner_token
from buildbible.core.auth import LocalSessionManager
from buildbible.server import launcher
from buildbible.server.app import create_app
from buildbible.server.security import OWNER_COOKIE, OWNER_HEADER
from conftest import owner_client


def test_token_survives_restart_and_rotation_replaces_it(tmp_path):
    first = LocalSessionManager(state_dir=tmp_path)
    again = LocalSessionManager(state_dir=tmp_path)  # a "restart"
    assert first.owner_token == again.owner_token
    assert owner_token.read(tmp_path) == first.owner_token

    old = first.owner_token
    new = first.rotate_owner_token()
    assert new != old
    assert not first.verify_owner_token(old)
    assert first.verify_owner_token(new)
    assert LocalSessionManager(state_dir=tmp_path).owner_token == new  # rotation is persistent


def test_short_or_broken_token_file_is_replaced(tmp_path):
    owner_token.token_path(tmp_path).write_text("short\n", encoding="ascii")
    token = owner_token.load_or_create(tmp_path)
    assert len(token) >= owner_token.MIN_LENGTH
    assert owner_token.read(tmp_path) == token


def test_without_state_dir_token_is_per_process():
    assert LocalSessionManager().owner_token != LocalSessionManager().owner_token


def test_cookie_lasts_30_days_and_old_cookie_works_after_restart(tmp_path):
    db = tmp_path / "s.db"
    app = create_app(db_path=db)
    client = TestClient(app)
    code = app.state.session_mgr.issue_bootstrap_code()
    res = client.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
    set_cookie = res.headers["set-cookie"].lower()
    assert "max-age=2592000" in set_cookie
    assert "httponly" in set_cookie and "samesite=strict" in set_cookie
    assert app.state.session_mgr.owner_token not in res.text

    restarted = create_app(db_path=db)
    again = TestClient(restarted)
    again.cookies.set(OWNER_COOKIE, client.cookies.get(OWNER_COOKIE))
    assert again.get("/api/session").json()["is_owner"] is True


def test_loopback_alone_is_still_not_owner(tmp_path):
    app = create_app(db_path=tmp_path / "s.db")
    assert TestClient(app).get("/api/session").json()["is_owner"] is False
    assert TestClient(app).get("/api/projects").status_code == 401


def test_logout_everywhere_rotates_token_and_requires_owner(tmp_path):
    app = create_app(db_path=tmp_path / "s.db")
    assert TestClient(app).post("/api/session/logout-everywhere").status_code == 401
    old = app.state.session_mgr.owner_token
    res = owner_client(app).post("/api/session/logout-everywhere")
    assert res.status_code == 200
    assert old not in res.text and app.state.session_mgr.owner_token not in res.text
    assert app.state.session_mgr.owner_token != old
    stale = TestClient(app)
    stale.cookies.set(OWNER_COOKIE, old)
    assert stale.get("/api/projects").status_code == 401


def test_bootstrap_code_endpoint_needs_owner_token_and_no_origin(tmp_path):
    app = create_app(db_path=tmp_path / "s.db")
    client = TestClient(app)
    assert client.post("/auth/bootstrap-code").status_code == 401
    assert client.post("/auth/bootstrap-code", headers={OWNER_HEADER: "x" * 40}).status_code == 401
    token = app.state.session_mgr.owner_token
    assert client.post("/auth/bootstrap-code", headers={OWNER_HEADER: token,
                                                        "Origin": "http://evil.example"}).status_code == 403
    ok = client.post("/auth/bootstrap-code", headers={OWNER_HEADER: token})
    assert ok.status_code == 200
    assert token not in ok.text
    login = TestClient(app).get(f"/auth/bootstrap?code={ok.json()['code']}", follow_redirects=False)
    assert login.status_code == 303 and OWNER_COOKIE in login.headers["set-cookie"]


def test_unauthorized_texts_are_friendly(tmp_path):
    app = create_app(db_path=tmp_path / "s.db")
    client = TestClient(app)
    assert "ярлыком" in client.get("/api/projects").json()["detail"]
    bad = client.get("/auth/bootstrap?code=nope", follow_redirects=False)
    assert bad.status_code == 403 and "ярлыком" in bad.text


@pytest.fixture
def running_studio(tmp_path):
    state = tmp_path / "state"
    app = create_app(db_path=state / "s.db")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        if launcher.studio_is_running(url):
            break
        time.sleep(0.1)
    yield url, state, app
    server.should_exit = True
    thread.join(timeout=10)


def test_launcher_reuses_running_studio(running_studio):
    url, state, app = running_studio
    assert launcher.studio_is_running(url)
    link = launcher.login_url_from_running_studio(url, state)
    assert link and link.startswith(f"{url}/auth/bootstrap?code=")
    assert app.state.session_mgr.owner_token not in link
    code = link.split("code=", 1)[1]
    assert app.state.session_mgr.consume_bootstrap_code(code) is True  # a real, single-use code


def test_launcher_gets_nothing_from_studio_with_other_state_dir(running_studio, tmp_path):
    url, _, _ = running_studio
    other = tmp_path / "other"
    owner_token.load_or_create(other)
    assert launcher.login_url_from_running_studio(url, other) is None
    assert launcher.login_url_from_running_studio(url, tmp_path / "nothing") is None


def test_launcher_main_opens_login_link_when_studio_runs(running_studio, monkeypatch):
    url, state, _ = running_studio
    host, port = url.rsplit("//", 1)[1].split(":")
    opened = []
    monkeypatch.setattr(launcher.webbrowser, "open", opened.append)
    monkeypatch.setattr(launcher, "get_default_db_path", lambda: state / "s.db")
    monkeypatch.setattr("sys.argv", ["launcher", "--port", port])
    launcher.main()  # must return instead of failing on the busy port
    assert len(opened) == 1 and opened[0].startswith(f"{url}/auth/bootstrap?code=")
    browser = TestClient(running_studio[2])
    assert browser.get(opened[0].replace(url, ""), follow_redirects=False).status_code == 303


# ---- Where the state lives: explicit folder, older BUILDBIBLE_HOME, per-user data folder -------------

def test_state_dir_resolution_order(tmp_path, monkeypatch):
    from buildbible.storage.db import get_default_db_path, user_data_dir
    monkeypatch.delenv("BUILDBIBLE_STATE_DIR", raising=False)
    monkeypatch.delenv("BUILDBIBLE_HOME", raising=False)
    assert get_default_db_path() == user_data_dir() / "buildbible.db"

    monkeypatch.setenv("BUILDBIBLE_HOME", str(tmp_path / "old-home"))
    assert get_default_db_path() == tmp_path / "old-home" / ".buildbible_state" / "buildbible.db"

    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "explicit"))
    assert get_default_db_path() == tmp_path / "explicit" / "buildbible.db"


def test_the_default_folder_may_point_at_the_owners_data(tmp_path, monkeypatch):
    """Data kept elsewhere: a launcher without the variable finds it, not an empty Studio."""
    from buildbible.storage.db import get_default_db_path, user_data_dir
    monkeypatch.delenv("BUILDBIBLE_STATE_DIR", raising=False)
    monkeypatch.delenv("BUILDBIBLE_HOME", raising=False)
    data = tmp_path / "owner-data"
    data.mkdir()
    user_data_dir().mkdir(parents=True, exist_ok=True)
    pointer = user_data_dir() / "state_dir.txt"
    pointer.write_text(str(data) + "\n", encoding="utf-8")
    assert get_default_db_path() == data / "buildbible.db"
    pointer.write_text("relative/folder", encoding="utf-8")
    assert get_default_db_path() == user_data_dir() / "buildbible.db", "only a real absolute folder counts"
    pointer.write_text(str(tmp_path / "gone"), encoding="utf-8")
    assert get_default_db_path() == user_data_dir() / "buildbible.db"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "explicit"))
    assert get_default_db_path() == tmp_path / "explicit" / "buildbible.db", "the variable still wins"


def test_default_state_is_per_user_not_the_code_folder(monkeypatch):
    import sys
    from buildbible.storage.db import get_default_db_path, user_data_dir
    monkeypatch.delenv("BUILDBIBLE_STATE_DIR", raising=False)
    monkeypatch.delenv("BUILDBIBLE_HOME", raising=False)
    code_root = Path(__file__).resolve().parent.parent
    assert code_root not in get_default_db_path().resolve().parents
    if sys.platform == "win32":
        assert user_data_dir() == Path(os.environ["LOCALAPPDATA"]) / "BuildBible"
    monkeypatch.setenv("XDG_DATA_HOME", str(code_root / "xdg-probe"))
    if sys.platform != "win32":
        assert user_data_dir() == code_root / "xdg-probe" / "buildbible"


def test_tests_never_see_the_real_user_data_dir(monkeypatch):
    """conftest moves HOME and LOCALAPPDATA into a temporary fake home for every test."""
    from buildbible.storage.db import user_data_dir
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert Path(os.environ["HOME"]).resolve() in user_data_dir().resolve().parents


@pytest.mark.requires_windows
def test_only_the_user_reads_the_token_and_he_can_remove_it(tmp_path):
    """The right to delete is given by name: a folder may grant its user «modify» without «delete what is inside»."""
    if os.name != "nt":
        pytest.skip("access lists of Windows")
    import subprocess
    path = owner_token.token_path(tmp_path)
    path.touch()  # entries of the file's own, not inherited from the folder: these used to stay
    subprocess.run(["icacls", str(path), "/grant", "*S-1-1-0:(R)", "*S-1-5-32-544:(F)"], capture_output=True, timeout=10, check=True)
    owner_token.load_or_create(tmp_path)
    said = subprocess.run(["icacls", str(path)], capture_output=True, timeout=10).stdout.decode("ascii", "replace")
    granted = [line for line in said.replace(str(path), "").splitlines() if ":(" in line]
    assert len(granted) == 1 and os.environ["USERNAME"].lower() in granted[0].lower() and "(R,W,D)" in granted[0]
    path.unlink()
