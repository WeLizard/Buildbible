"""The owner is not signed out by another Studio on the same computer, and may allow signing in without the launcher.

A browser keeps cookies per computer name, not per port: a trial Studio with other data used to overwrite
the owner's sign-in cookie. Each Studio now has its own cookie. And the owner may say that being on this
computer is enough (off by default, set from the command line only): then the Studio's page signs itself in.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible import cli
from buildbible.core.auth import LocalSessionManager
from buildbible.server.app import create_app
from buildbible.server.security import OWNER_COOKIE
from conftest import routes_of

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"


def _sign_in(app, client):
    code = app.state.session_mgr.issue_bootstrap_code()
    done = client.get(f"/auth/bootstrap?code={code}", follow_redirects=False)
    assert done.status_code == 303
    return done


def test_two_studios_on_one_computer_do_not_sign_each_other_out(tmp_path):
    mine, trial = create_app(tmp_path / "mine" / "s.db"), create_app(tmp_path / "trial" / "s.db")
    name_mine, name_trial = mine.state.session_mgr.cookie_name, trial.state.session_mgr.cookie_name
    assert name_mine != name_trial and name_mine.startswith(OWNER_COOKIE + "_")
    assert LocalSessionManager(state_dir=tmp_path / "mine").cookie_name == name_mine, "the same after a restart"

    browser = {}  # one browser: its cookies are shared by every port of this computer
    for app in (mine, trial):  # the owner signs in to his Studio, then opens a trial one
        done = _sign_in(app, TestClient(app))
        for cookie in done.headers.get_list("set-cookie"):
            name, _, value = cookie.split(";", 1)[0].partition("=")
            browser[name] = value  # a later cookie of the same name replaces the earlier one
    assert set(browser) == {name_mine, name_trial, OWNER_COOKIE}
    assert browser[OWNER_COOKIE] == trial.state.session_mgr.owner_token, "the common cookie now holds the trial's token"

    back = TestClient(mine)
    for name, value in browser.items():
        back.cookies.set(name, value)
    assert back.get("/api/session").json()["is_owner"] is True, "his own Studio still knows him"
    assert back.get("/api/projects").status_code == 200


def test_the_earlier_common_cookie_still_signs_in_and_a_wrong_one_does_not(tmp_path):
    app = create_app(tmp_path / "s.db")
    old = TestClient(app)
    old.cookies.set(OWNER_COOKIE, app.state.session_mgr.owner_token)  # signed in before this change
    assert old.get("/api/session").json()["is_owner"] is True
    stranger = TestClient(app)
    stranger.cookies.set(app.state.session_mgr.cookie_name, "not-the-token")
    stranger.cookies.set(OWNER_COOKIE, "not-the-token-either")
    refused = stranger.get("/api/projects")
    assert refused.status_code == 401 and "Вход не выполнен" in refused.json()["detail"]
    assert "ярлыком" in refused.json()["detail"] and "не перезапустится" in refused.json()["detail"]


def test_signing_out_everywhere_clears_both_cookies(tmp_path):
    app = create_app(tmp_path / "s.db")
    client = TestClient(app)
    _sign_in(app, client)
    out = client.post("/api/session/logout-everywhere", headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"})
    assert out.status_code == 200
    cleared = out.headers.get_list("set-cookie")
    assert any(c.startswith(app.state.session_mgr.cookie_name + "=") for c in cleared)
    assert any(c.startswith(OWNER_COOKIE + "=") for c in cleared)
    assert TestClient(app).get("/api/session").json()["is_owner"] is False


def test_being_on_this_computer_is_not_enough_until_the_owner_says_so(tmp_path):
    app = create_app(tmp_path / "s.db")
    page = TestClient(app)
    assert page.get("/api/session").json()["local_signin"] is False
    refused = page.post("/auth/local", headers={"Sec-Fetch-Site": "same-origin"})
    assert refused.status_code == 403 and "set-cookie" not in refused.headers
    assert page.get("/api/projects").status_code == 401


def test_with_the_owners_setting_the_studios_own_page_signs_in_and_nothing_else_does(tmp_path, monkeypatch, capsys):
    state = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    app = create_app(state / "buildbible.db")
    (state / "settings.json").write_text(json.dumps({"places": ["D:/projects"]}), encoding="utf-8")
    assert cli.main(["local-signin", "status"]) == 0 and "выключен" in capsys.readouterr().out
    assert cli.main(["local-signin", "on"]) == 0 and "включён" in capsys.readouterr().out
    assert json.loads((state / "settings.json").read_text(encoding="utf-8")) == {"places": ["D:/projects"], "local_signin": True}

    page = TestClient(app)
    assert page.get("/api/session").json() == {"authenticated": False, "is_owner": False, "role": "anonymous",
                                               "actor_id": None, "extensions": [], "local_signin": True}
    for headers in ({}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "none"}):
        other = TestClient(app).post("/auth/local", headers=headers)
        assert other.status_code == 403 and "set-cookie" not in other.headers, headers
    rebound = TestClient(app).post("/auth/local", headers={"Sec-Fetch-Site": "same-origin", "Host": "evil.example"})
    assert rebound.status_code == 400, "a rebound name is stopped by the Host guard"

    done = page.post("/auth/local", headers={"Sec-Fetch-Site": "same-origin"})
    assert done.status_code == 204
    cookie = done.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=2592000" in cookie
    assert app.state.session_mgr.owner_token not in done.text
    assert page.get("/api/session").json()["is_owner"] is True and page.get("/api/projects").status_code == 200

    assert cli.main(["local-signin", "off"]) == 0 and "выключен" in capsys.readouterr().out
    assert "local_signin" not in json.loads((state / "settings.json").read_text(encoding="utf-8"))
    assert TestClient(app).post("/auth/local", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 403
    assert page.get("/api/projects").status_code == 200, "who is signed in stays signed in"


def test_the_setting_is_not_reachable_over_http(tmp_path):
    app = create_app(tmp_path / "s.db")
    client = TestClient(app)
    _sign_in(app, client)
    paths = {path for path, _ in routes_of(app)}
    assert "/auth/local" in paths
    assert not [p for p in paths if "local-signin" in p or "local_signin" in p], "only the command line sets it"
    with pytest.raises(ValueError):
        LocalSessionManager().set_local_signin(True)
    assert LocalSessionManager().local_signin_enabled() is False


def test_the_page_signs_itself_in_once_and_says_what_to_do_otherwise():
    page = (WEB / "studio.js").read_text(encoding="utf-8")
    assert "sess.local_signin" in page and "fetch('/auth/local', { method: 'POST' })" in page
    assert "bb-local-signin-tried" in page, "no reload loop when signing in does not work"
    assert "Запустите BuildBible ещё раз тем ярлыком, которым обычно запускаете" in page
    assert "if (res.status === 401) signInAgain();" in page, "a restarted Studio signs the open tab in again"
