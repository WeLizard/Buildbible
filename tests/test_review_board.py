"""Tests for the native global Review Board workbench tool (review-board)."""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from buildbible.extensions.workbench import review_bin, review_board
from buildbible.onboarding import jobs, tool_guides
from buildbible.server.app import create_app
from buildbible.storage import safe_io
from conftest import owner_client

ORIGIN = "https://bb.example.test"


@pytest.fixture
def review_board_env(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    db_path = state / "buildbible.db"
    local = create_app(db_path=db_path, mobile_origin=ORIGIN)
    mobile = create_app(db_path=db_path, mobile_origin=ORIGIN, mobile_only=True)
    owner = owner_client(local)
    phone = TestClient(mobile, base_url=ORIGIN)

    headers = {"X-BuildBible-Owner-Token": local.state.session_mgr.owner_token}
    pairing = owner.post("/api/mobile-device/pairings", json={"label": "Phone"}, headers=headers).json()
    code = urlsplit(pairing["url"]).fragment
    assert phone.post("/pair", json={"code": code}, headers={"Origin": ORIGIN}).status_code == 204
    verif = phone.get("/pair/status").json()["verification"]
    devices = owner.get("/api/mobile-device/status", headers=headers).json()["devices"]
    dev = next(d for d in devices if d["verification"] == verif)
    assert owner.post(f"/api/mobile-device/{dev['id']}/approve", headers=headers).status_code == 204

    prod = tmp_path / "prod"
    comp = tmp_path / "comp"
    (prod / "videos").mkdir(parents=True)
    (prod / "videos" / "take_01.mp4").write_bytes(b"ftypmp42-sample-payload")
    conn = owner.post("/api/connected", json={"product": str(prod), "companion": str(comp)})
    assert conn.status_code in (200, 201), conn.text
    pid = conn.json()["project_id"]

    yield state, owner, phone, pid
    jobs.OPERATIONS.pop("review-export-verdicts", None)
    jobs.TOOLS.pop("review-board", None)


def test_review_board_registration_ui_and_find_stream(review_board_env):
    _state, owner, _phone, pid = review_board_env

    tools = owner.get("/api/workbench/tools").json()["tools"]
    matches = [t for t in tools if t["id"] == "review-board"]
    assert len(matches) == 1
    tool = matches[0]
    assert tool["project"] is None
    assert tool["has_status"] is True
    assert tool["has_action"] is True
    assert tool["ui_url"] == "/api/workbench/ui/review-board/index.html"

    st = owner.get("/api/workbench/tools/review-board/status")
    assert st.status_code == 200, st.text
    assert st.json()["ready"] is True

    for asset in ("index.html", "review.mjs", "card.mjs", "rules.mjs", "pages.mjs", "bin.mjs", "review.css"):
        res = owner.get(f"/api/workbench/ui/review-board/{asset}")
        assert res.status_code == 200 and len(res.content) > 0, asset

    found = owner.get(f"/api/connected/{pid}/find?kind=video&root=product")
    assert found.status_code == 200, found.text
    paths = [f["path"] for f in found.json()["files"]]
    assert "videos/take_01.mp4" in paths

    streamed = owner.get(f"/api/connected/{pid}/file?root=product&path=videos/take_01.mp4")
    assert streamed.status_code == 200
    assert streamed.content == b"ftypmp42-sample-payload"


def test_review_board_verdicts_roundtrip_security_and_mobile_guard(review_board_env):
    state, owner, phone, pid = review_board_env

    r0 = owner.post(
        "/api/workbench/tools/review-board/action",
        json={"action": "list_verdicts", "payload": {"project_id": pid}},
    )
    assert r0.status_code == 200, r0.text
    assert r0.json()["verdicts"] == {}

    r1 = owner.post(
        "/api/workbench/tools/review-board/action",
        json={
            "action": "save_verdict",
            "payload": {
                "project_id": pid,
                "item_key": "product:videos/take_01.mp4",
                "verdict": "like",
                "comment": "Good pacing, keep for transfer",
                "root": "product",
                "path": "videos/take_01.mp4",
                "kind": "video",
            },
        },
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["entry"]["verdict"] == "like"
    assert (state / "workbench" / "review_verdicts" / f"{pid}.json").is_file()

    r2 = owner.post(
        "/api/workbench/tools/review-board/action",
        json={"action": "list_verdicts", "payload": {"project_id": pid}},
    )
    assert r2.status_code == 200
    saved = r2.json()["verdicts"]["product:videos/take_01.mp4"]
    assert saved["verdict"] == "like"
    assert saved["comment"] == "Good pacing, keep for transfer"

    r3 = owner.post(
        "/api/workbench/tools/review-board/action",
        json={
            "action": "save_verdict",
            "payload": {
                "project_id": pid,
                "item_key": "product:videos/take_01.mp4",
                "verdict": "",
                "comment": "",
            },
        },
    )
    assert r3.status_code == 200
    r4 = owner.post(
        "/api/workbench/tools/review-board/action",
        json={"action": "list_verdicts", "payload": {"project_id": pid}},
    )
    assert r4.json()["verdicts"] == {}

    bad_pid = owner.post(
        "/api/workbench/tools/review-board/action",
        json={"action": "list_verdicts", "payload": {"project_id": "../etc"}},
    )
    assert bad_pid.status_code == 422

    bad_key = owner.post(
        "/api/workbench/tools/review-board/action",
        json={
            "action": "save_verdict",
            "payload": {"project_id": pid, "item_key": "a/../b", "verdict": "like", "comment": ""},
        },
    )
    assert bad_key.status_code == 422

    origin_hdr = {"Origin": ORIGIN}
    assert phone.get("/api/workbench/tools/review-board/status", headers=origin_hdr).status_code == 403
    assert phone.post(
        "/api/workbench/tools/review-board/action",
        json={"action": "list_verdicts", "payload": {"project_id": pid}},
        headers=origin_hdr,
    ).status_code == 403


def _agent_payload(project_id="project-a", **changes):
    return {
        "project_id": project_id,
        "item_key": "product:videos/take_01.mp4",
        "agent": "Reviewer A",
        "observation": "The subject turns left, then stops.",
        "suggested_uses": ["A pause before dialogue", "An idle transition"],
        "issues": "The left foot slides at the stop.",
        **changes,
    }


def _review_action(client, action, payload):
    return client.post(
        "/api/workbench/tools/review-board/action",
        json={"action": action, "payload": payload},
    )


def _owner_choice(owner, pid, key):
    data = _review_action(owner, "list_verdicts", {"project_id": pid, "attention": True}).json()
    status = data["attention"].get(key, {})
    if not status.get("protected"):
        return {}
    return {"reconsider": True, "review_token": status["token"],
            "seen_updated_at": data["verdicts"].get(key, {}).get("updated_at", "")}


def test_agent_comments_append_without_changing_owner_or_media(review_board_env):
    state, owner, _phone, pid = review_board_env
    payload = _agent_payload(pid)
    key = payload["item_key"]
    owner_payload = {
        "project_id": pid, "item_key": key, "verdict": "dislike",
        "comment": "Owner says not accepted", "root": "product",
        "path": "videos/take_01.mp4", "kind": "video",
    }
    assert _review_action(owner, "save_verdict", owner_payload).status_code == 200
    verdict_path = state / "workbench" / "review_verdicts" / f"{pid}.json"
    owner_bytes = verdict_path.read_bytes()
    media = state.parent / "prod" / "videos" / "take_01.mp4"
    media_bytes = media.read_bytes()
    entries = []
    for agent in ("  Reviewer A  ", "Reviewer B", "Reviewer A"):
        response = _review_action(owner, "add_agent_comment", {**payload, "agent": agent})
        assert response.status_code == 200, response.text
        result = response.json()
        assert set(result) == {"ok", "project_id", "item_key", "entry"}
        assert result["ok"] is True and result["project_id"] == pid and result["item_key"] == key
        entry = result["entry"]
        assert set(entry) == {"id", "agent", "observation", "suggested_uses", "issues", "created_at"}
        assert entry["agent"] == agent.strip()  # Self-declared label, not the owner identity.
        assert entry["observation"] == payload["observation"]
        assert entry["suggested_uses"] == payload["suggested_uses"]
        assert entry["issues"] == payload["issues"]
        assert UUID(entry["id"]).hex == entry["id"]
        assert datetime.fromisoformat(entry["created_at"]).tzinfo is not None
        entries.append(entry)
        assert verdict_path.read_bytes() == owner_bytes
    assert len({entry["id"] for entry in entries}) == 3
    comment_path = state / "workbench" / "review_agent_comments" / f"{pid}.json"
    assert json.loads(comment_path.read_text(encoding="utf-8")) == {key: entries}
    comment_bytes = comment_path.read_bytes()
    assert "read_replies" not in review_board.AGENT_ACTIONS
    read = {"project_id": pid, "ids": [entries[0]["id"]]}
    assert _review_action(owner, "read_replies", {**read, "ids": ["not-a-reply"]}).status_code == 422
    for _ in range(2):
        assert _review_action(owner, "read_replies", read).status_code == 200
    view = _review_action(owner, "list_verdicts", {"project_id": pid, "attention": True}).json()
    assert view["read_replies"] == read["ids"] and view["attention"][key]["protected"]
    assert verdict_path.read_bytes() == owner_bytes and comment_path.read_bytes() == comment_bytes
    assert _review_action(owner, "save_verdict", {**owner_payload, "verdict": "like"}).status_code == 422
    for verdict, comment in (("like", "Owner changed their mind"), ("", "")):
        response = _review_action(owner, "save_verdict", {
            **owner_payload, **_owner_choice(owner, pid, key), "verdict": verdict, "comment": comment,
        })
        assert response.status_code == 200, response.text
        board = _review_action(owner, "list_verdicts", {"project_id": pid}).json()
        assert board["agent_comments"] == {key: entries}
        if verdict:
            assert board["verdicts"][key]["verdict"] == verdict
            assert board["verdicts"][key]["comment"] == comment
        else:
            assert not board["verdicts"][key]["verdict"]
            assert board["verdicts"][key]["previous"][0]["verdict"] == "dislike"
        assert comment_path.read_bytes() == comment_bytes
    assert media.read_bytes() == media_bytes
    # A new application reads persisted entries, not an in-memory annotation cache.
    fresh_owner = owner_client(create_app(db_path=state / "bb.db", mobile_origin=ORIGIN))
    listed = _review_action(fresh_owner, "list_agent_comments", {"project_id": pid})
    assert listed.status_code == 200, listed.text
    assert listed.json() == {"project_id": pid, "agent_comments": {key: entries}}


def test_agent_comments_empty_read_is_non_mutating(tmp_path):
    for state in (None, tmp_path):
        assert review_board._run_action("list_agent_comments", {"project_id": "project-a"}, state) == {
            "project_id": "project-a", "agent_comments": {},
        }
        assert review_board._run_action("list_verdicts", {"project_id": "project-a"}, state) == {
            "project_id": "project-a", "verdicts": {}, "bin": 0, "agent_comments": {}, "agent_comments_error": "",
            "media_info": {}, "media_info_error": "",
            "board_settings": {"roots": {}}, "board_settings_error": "",
        }
    assert not (tmp_path / "workbench").exists()


def test_agent_comments_exact_keys_projects_and_hostile_text(tmp_path):
    hostile = '<script>alert("owner")</script>\n../outside; $(touch stolen)'
    entries = {}
    for key in ("product:videos/take_01.mp4", "companion:videos/take_01.mp4", "product:videos/TAKE_01.mp4"):
        result = review_board._run_action("add_agent_comment", _agent_payload(
            item_key=key, agent=hostile, observation="  " + hostile + "  ",
            suggested_uses=[hostile], issues=hostile,
        ), tmp_path)
        entry = result["entry"]
        assert entry["agent"] == hostile and entry["observation"] == hostile
        assert entry["suggested_uses"] == [hostile] and entry["issues"] == hostile
        entries[key] = [entry]
    assert review_board._run_action("list_agent_comments", {"project_id": "project-a"}, tmp_path)["agent_comments"] == entries
    assert review_board._run_action("list_agent_comments", {"project_id": "project-b"}, tmp_path)["agent_comments"] == {}
    one = "product:videos/take_01.mp4"
    assert review_board._run_action("list_agent_comments", {"project_id": "project-a", "item_key": one}, tmp_path)["agent_comments"] == {one: entries[one]}
    assert review_board._run_action("list_agent_comments", {"project_id": "project-a", "item_key": "product:none.mp4"}, tmp_path)["agent_comments"] == {}
    assert not (tmp_path / "workbench" / "review_verdicts").exists()
    assert not (tmp_path / "stolen").exists()


_INVALID_AGENT_CHANGES = [
    {"agent": ""}, {"agent": " \t\n"}, {"agent": "a" * 81}, {"agent": 42},
    {"agent": None}, {"observation": ""}, {"observation": " \n"},
    {"observation": "x" * 4001}, {"observation": False},
    {"issues": "x" * 4001}, {"issues": None}, {"issues": ["defect"]},
    {"suggested_uses": ["x"] * 17}, {"suggested_uses": ["x" * 501]},
    {"suggested_uses": [1]}, {"suggested_uses": "use"}, {"suggested_uses": None},
    {"suggested_uses": ("use",)},
    {"verdict": "like"}, {"comment": "Owner approved"}, {"owner": True},
    {"owner_id": "owner"}, {"kind": "owner"}, {"id": "injected"},
    {"created_at": "injected"}, {"root": "../outside"}, {"path": "../outside"},
    {"project_id": 123}, {"item_key": 123},
]


@pytest.mark.parametrize("changes", _INVALID_AGENT_CHANGES)
def test_agent_comment_strict_payload_rejects_invalid_fields(tmp_path, changes):
    with pytest.raises(ValidationError):
        review_board._run_action("add_agent_comment", _agent_payload(**changes), tmp_path)
    assert not (tmp_path / "workbench").exists()


@pytest.mark.parametrize("field", ["agent", "observation"])
def test_agent_comment_required_fields(tmp_path, field):
    payload = _agent_payload()
    del payload[field]
    with pytest.raises(ValidationError):
        review_board._run_action("add_agent_comment", payload, tmp_path)


def test_agent_comment_boundaries_and_defaults(tmp_path):
    payload = _agent_payload(agent="a" * 80, observation="o" * 4000,
                             issues="i" * 4000, suggested_uses=["u" * 500] * 16)
    assert review_board._run_action("add_agent_comment", payload, tmp_path)["entry"]["issues"] == "i" * 4000
    del payload["issues"]
    del payload["suggested_uses"]
    entry = review_board._run_action("add_agent_comment", payload, tmp_path)["entry"]
    assert entry["issues"] == "" and entry["suggested_uses"] == []


@pytest.mark.parametrize("changes", [
    {"project_id": "../escape"}, {"project_id": "a/b"}, {"project_id": "a\\b"},
    {"project_id": ""}, {"project_id": "a" * 81}, {"project_id": ".."},
    {"item_key": "a/../b"}, {"item_key": ""}, {"item_key": " "},
    {"item_key": "x\x00y"}, {"item_key": "x" * 1001},
])
def test_agent_comment_reuses_project_and_key_validation(tmp_path, changes):
    with pytest.raises(ValueError) as error:
        review_board._run_action("add_agent_comment", _agent_payload(**changes), tmp_path)
    assert "Неизвестное действие" not in str(error.value)
    assert not (tmp_path / "workbench").exists()


@pytest.mark.parametrize("raw", [
    b"{broken json", b"\xff", b"[]", b"null", b'{"key": {}}',
    b'{"key": [null]}', b'{"key": [{"agent": "a"}]}',
    b'{"a/../b": []}', b'{"key": [], "key": []}',
])
def test_agent_comments_corrupt_storage_errors_without_overwrite(tmp_path, raw):
    path = tmp_path / "workbench" / "review_agent_comments" / "project-a.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(raw)
    for action in ("add_agent_comment", "list_agent_comments"):
        with pytest.raises(ValueError, match="хранилищ"):
            review_board._run_action(action, _agent_payload() if action == "add_agent_comment" else {"project_id": "project-a"}, tmp_path)
        assert path.read_bytes() == raw
    board = review_board._run_action("list_verdicts", {"project_id": "project-a"}, tmp_path)
    assert board["agent_comments"] == {}
    assert "хранилищ" in board["agent_comments_error"]
    assert path.read_bytes() == raw
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("redirect", ["root", "file"])
def test_agent_comments_reject_resolved_path_escape(tmp_path, monkeypatch, redirect):
    state = tmp_path / "state"
    state.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    root = state / "workbench" / "review_agent_comments"
    candidate = root if redirect == "root" else root / "project-a.json"
    original_resolve = Path.resolve

    def resolve(path, *args, **kwargs):
        if path == candidate:
            return tmp_path if redirect == "root" else outside
        return original_resolve(path, *args, **kwargs)

    # Model a junction/symlink without requiring Windows symlink privileges.
    monkeypatch.setattr(Path, "resolve", resolve)
    for action in ("add_agent_comment", "list_agent_comments"):
        with pytest.raises(ValueError, match="хранилищ"):
            review_board._run_action(action, _agent_payload() if action == "add_agent_comment" else {"project_id": "project-a"}, state)
    board = review_board._run_action("list_verdicts", {"project_id": "project-a"}, state)
    assert board["agent_comments"] == {}
    assert "хранилищ" in board["agent_comments_error"]
    assert outside.read_text(encoding="utf-8") == "{}"
    assert not (state / "workbench").exists()


def test_corrupt_agent_notes_keep_owner_board_available(review_board_env):
    state, owner, _phone, pid = review_board_env
    payload = {"project_id": pid, "item_key": "product:videos/take_01.mp4", "verdict": "like", "comment": "Keep complete"}
    assert _review_action(owner, "save_verdict", payload).status_code == 200
    notes = state / "workbench" / "review_agent_comments" / f"{pid}.json"
    notes.parent.mkdir(parents=True)
    notes.write_bytes(b"{broken json")
    response = _review_action(owner, "list_verdicts", {"project_id": pid})
    assert response.status_code == 200, response.text
    board = response.json()
    assert board["verdicts"][payload["item_key"]]["comment"] == "Keep complete"
    assert board["verdicts"][payload["item_key"]]["verdict"] == "like"
    assert board["agent_comments_error"]
    assert notes.read_bytes() == b"{broken json"


def test_agent_comments_concurrent_append_keeps_every_author(tmp_path):
    def append(index):
        return review_board._run_action("add_agent_comment", _agent_payload(agent=f"Agent {index}"), tmp_path)["entry"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        entries = list(pool.map(append, range(12)))
    saved = review_board._run_action("list_agent_comments", {"project_id": "project-a"}, tmp_path)["agent_comments"]
    assert sorted(saved["product:videos/take_01.mp4"], key=lambda e: e["id"]) == sorted(entries, key=lambda e: e["id"])


def test_agent_comments_existing_authorization_and_no_edit_actions(review_board_env):
    state, owner, phone, pid = review_board_env
    anonymous = TestClient(owner.app)
    for client, denied_status in ((anonymous, 401), (phone, 403)):
        for action in ("add_agent_comment", "list_agent_comments", "list_verdicts"):
            payload = _agent_payload(pid) if action == "add_agent_comment" else {"project_id": pid}
            response = client.post("/api/workbench/tools/review-board/action",
                                   json={"action": action, "payload": payload}, headers={"Origin": ORIGIN})
            assert response.status_code == denied_status, response.text
    assert not (state / "workbench" / "review_agent_comments").exists()
    assert _review_action(owner, "add_agent_comment", _agent_payload(pid)).status_code == 200
    path = state / "workbench" / "review_agent_comments" / f"{pid}.json"
    before = path.read_bytes()
    for action in ("update_agent_comment", "delete_agent_comment"):
        assert _review_action(owner, action, _agent_payload(pid)).status_code == 422
    spoof = _review_action(owner, "add_agent_comment", _agent_payload(pid, verdict="like"))
    assert spoof.status_code == 422, spoof.text
    assert path.read_bytes() == before


def _media_payload(project_id="project-a", **changes):
    return {
        "project_id": project_id, "item_key": "product:videos/take_01.mp4",
        "title": "  A quiet turn  ", "generator": "  Experimental renderer  ", **changes,
    }


def test_media_info_roundtrip_persistence_leaves_media_owner_and_notes_unchanged(review_board_env):
    state, owner, _phone, pid = review_board_env
    payload = _media_payload(pid)
    key = payload["item_key"]
    assert _review_action(owner, "save_verdict", {
        "project_id": pid, "item_key": key, "verdict": "dislike", "comment": "Keep reviewing",
    }).status_code == 200
    assert _review_action(owner, "add_agent_comment", _agent_payload(pid)).status_code == 200
    media = state.parent / "prod" / "videos" / "take_01.mp4"
    protected = [media, *(state / "workbench" / folder / f"{pid}.json"
                          for folder in ("review_verdicts", "review_agent_comments"))]
    before = {path: path.read_bytes() for path in protected}
    response = _review_action(owner, "set_media_info", payload)
    assert response.status_code == 200, response.text
    result = response.json()
    entry = result["entry"]
    assert result == {"ok": True, "project_id": pid, "item_key": key, "entry": entry}
    assert set(entry) == {"title", "generator", "updated_at"}
    assert entry["title"] == "A quiet turn"
    assert entry["generator"] == "Experimental renderer"
    assert datetime.fromisoformat(entry["updated_at"]).tzinfo is not None
    path = state / "workbench" / "review_media_info" / f"{pid}.json"
    assert json.loads(path.read_text(encoding="utf-8")) == {key: entry}
    assert list(path.parent.iterdir()) == [path]
    fresh_owner = owner_client(create_app(db_path=state / "bb.db", mobile_origin=ORIGIN))
    listed = _review_action(fresh_owner, "list_media_info", {"project_id": pid})
    assert listed.status_code == 200, listed.text
    assert listed.json() == {"project_id": pid, "media_info": {key: entry}}
    board = _review_action(fresh_owner, "list_verdicts", {"project_id": pid}).json()
    assert board["media_info"] == {key: entry} and board["media_info_error"] == ""
    assert {path: path.read_bytes() for path in protected} == before
    assert list(media.parent.iterdir()) == [media]


def test_media_info_empty_read_is_non_mutating(tmp_path):
    for state in (None, tmp_path):
        assert review_board._run_action("list_media_info", {"project_id": "project-a"}, state) == {
            "project_id": "project-a", "media_info": {},
        }
    assert not (tmp_path / "workbench").exists()


def test_media_info_multiple_exact_keys_update_and_project_isolation(tmp_path):
    entries = {}
    keys = ("product:videos/take_01.mp4", "companion:videos/take_01.mp4", "product:videos/TAKE_01.mp4")
    for key in keys:
        result = review_board._run_action("set_media_info", _media_payload(item_key=key), tmp_path)
        entries[key] = result["entry"]
    title = '<script>alert("label")</script> / A different turn'
    result = review_board._run_action("set_media_info", _media_payload(
        project_id=" project-a ", item_key=f" {keys[0]} ", title=title,
    ), tmp_path)
    assert result["project_id"] == "project-a" and result["item_key"] == keys[0]
    assert result["entry"]["title"] == title
    entries[keys[0]] = result["entry"]
    assert review_board._run_action("list_media_info", {"project_id": "project-a"}, tmp_path)["media_info"] == entries
    assert review_board._run_action("list_media_info", {"project_id": "project-b"}, tmp_path)["media_info"] == {}
    assert {p.name for p in (tmp_path / "workbench").iterdir()} == {"review_media_info"}


def test_media_info_trimmed_boundaries_and_unknown_generator_stays_empty(tmp_path):
    payload = _media_payload(title=" " + "t" * 200 + " ", generator=" " + "g" * 80 + " ")
    entry = review_board._run_action("set_media_info", payload, tmp_path)["entry"]
    assert entry["title"] == "t" * 200 and entry["generator"] == "g" * 80
    for generator in ("", " \t\n"):
        entry = review_board._run_action("set_media_info", _media_payload(title=" T ", generator=generator), tmp_path)["entry"]
        assert entry["title"] == "T" and entry["generator"] == ""
    del payload["generator"]
    assert review_board._run_action("set_media_info", payload, tmp_path)["entry"]["generator"] == ""


def test_media_info_series_groups_iterations_and_old_entries_stay_valid(tmp_path):
    old = review_board._run_action("set_media_info", _media_payload(), tmp_path)["entry"]
    assert "series" not in old
    review_board._run_action("set_media_info", _media_payload(
        item_key="product:videos/take_02.mp4", title="Throw · 2. review", series="  Throw  "), tmp_path)
    listed = review_board._run_action("list_media_info", {"project_id": "project-a"}, tmp_path)["media_info"]
    assert listed["product:videos/take_01.mp4"] == old
    assert listed["product:videos/take_02.mp4"]["series"] == "Throw"
    with pytest.raises(ValidationError):
        review_board._run_action("set_media_info", _media_payload(series="s" * 121), tmp_path)
    with pytest.raises(ValidationError):
        review_board._run_action("set_media_info", _media_payload(series=7), tmp_path)


def test_attempts_with_one_name_are_put_on_one_card_by_one_press(review_board_env, tmp_path):
    state, owner, _phone, pid = review_board_env
    for name in ("walk.mp4", "walk_v2.mp4", "walk_new.mp4", "run.mp4"):
        (tmp_path / "prod/videos" / name).write_bytes(name.encode())
    (tmp_path / "prod/other").mkdir()
    (tmp_path / "prod/other/walk.mp4").write_bytes(b"another walk")
    ask = lambda action, **more: owner.post("/api/workbench/tools/review-board/action", json={"action": action, "payload": {"project_id": pid, **more}})  # noqa: E731
    walk, second, new = (f"product:videos/{name}" for name in ("walk.mp4", "walk_v2.mp4", "walk_new.mp4"))
    assert ask("set_media_info", item_key=second, title="Походка, вторая", generator="Съёмка").status_code == 200
    assert sorted(ask("list_takes", item_key=second).json()["takes"]) == sorted([walk, new])
    assert ask("list_takes", item_key="product:videos/run.mp4").json()["takes"] == []
    joined = ask("join_takes", item_key=second).json()["entries"]
    assert {key: entry["series"] for key, entry in joined.items()} == {walk: "videos/walk", second: "videos/walk", new: "videos/walk"}
    kept = ask("list_media_info").json()["media_info"]
    assert set(kept) == {walk, second, new}, "the walk of another folder is another work"
    assert (kept[second]["title"], kept[second]["generator"], kept[walk]["title"]) == ("Походка, вторая", "Съёмка", "walk.mp4")
    # A series one of them has is taken by the others; two different ones are not merged behind his back.
    ask("set_media_info", item_key=walk, title="walk.mp4", series="Походка")
    ask("set_media_info", item_key=second, title="walk_v2.mp4")
    ask("set_media_info", item_key=new, title="walk_new.mp4")
    assert {entry["series"] for entry in ask("join_takes", item_key=new).json()["entries"].values()} == {"Походка"}
    ask("set_media_info", item_key=second, title="walk_v2.mp4", series="Бег")
    refused = ask("join_takes", item_key=new)
    assert refused.status_code == 422 and "«Бег», «Походка»" in refused.json()["detail"]
    assert ask("join_takes", item_key="product:videos/run.mp4").status_code == 422
    assert not {"list_takes", "join_takes"} & set(review_board.AGENT_ACTIONS), "an agent says the series itself"


def test_what_lies_beside_is_told_from_the_list_he_sees(review_board_env, tmp_path, monkeypatch):
    """In a project of thousands of files a walk takes seconds: the words with the button came up in a window that was long open (31.12.2026)."""
    state, owner, _phone, pid = review_board_env
    folder = tmp_path / "prod/videos"
    for name in ("walk.mp4", "walk_v2.mp4", "walk_v3.mp4"):
        (folder / name).write_bytes(name.encode())
    ask = lambda action, **more: owner.post("/api/workbench/tools/review-board/action", json={"action": action, "payload": {"project_id": pid, **more}})  # noqa: E731
    walk, second, third, late = (f"product:videos/{name}.mp4" for name in ("walk", "walk_v2", "walk_v3", "walk_v4"))
    assert ask("list_files", roots=["product"], seen={}).status_code == 200
    walks, find = [], review_board.review_files.vf.find_files
    monkeypatch.setattr(review_board.review_files.vf, "find_files", lambda *a, **k: walks.append(a) or find(*a, **k))
    assert sorted(ask("list_takes", item_key=walk).json()["takes"]) == sorted([second, third])
    assert not walks, "the board has just walked these folders"
    # What came after the list was made is looked for in the folders, and what is written down holds only what is there now.
    (folder / "walk_v4.mp4").write_bytes(b"four")
    assert sorted(ask("list_takes", item_key=late).json()["takes"]) == sorted([walk, second, third])
    assert walks
    (folder / "walk_v2.mp4").unlink()
    assert set(ask("join_takes", item_key=walk).json()["entries"]) == {walk, third, late}


def test_media_info_keeps_what_the_file_is_made_from_until_it_is_said_anew(tmp_path):
    act = lambda **more: review_board._run_action("set_media_info", _media_payload(**more), tmp_path)["entry"]  # noqa: E731
    assert "made_from" not in act()
    assert act(made_from="product:videos/source.mp4")["made_from"] == "product:videos/source.mp4"
    assert act(title="Другое название")["made_from"] == "product:videos/source.mp4", "a new title says nothing of it"
    assert act(made_from="alone")["made_from"] == "alone"
    assert act(title="И ещё одно")["was_from"] == "product:videos/source.mp4"
    back = act(made_from="")
    assert back["made_from"] == "product:videos/source.mp4" and "was_from" not in back, "back into the cell it was taken from"
    assert "made_from" not in act(made_from="")
    with pytest.raises(ValueError, match="самого себя"):
        act(made_from=_media_payload()["item_key"])
    assert review_board._load_media_info(tmp_path, "project-a")


def test_files_are_listed_for_the_owner_alone_and_only_from_the_sources_of_the_project(review_board_env):
    state, owner, phone, pid = review_board_env
    ask = lambda client, **more: _review_action(client, "list_files", {"project_id": pid, "roots": ["product", "companion", "nowhere"], **more})  # noqa: E731
    told = ask(owner).json()["roots"]
    assert [c["name"] for c in told["product"]["files"]["video"]["videos"]] == ["take_01.mp4"]
    assert told["companion"]["files"] == {"video": {}, "image": {}, "audio": {}} and told["nowhere"]["error"]
    assert ask(owner, seen={"product": told["product"]["sign"]}).json()["roots"]["product"] == {"same": True}
    assert _review_action(owner, "set_board_settings", {"project_id": pid, "roots": {"product": {"under": [], "skip": ["videos"]}}}).status_code == 200
    assert ask(owner).json()["roots"]["product"]["files"]["video"] == {}
    assert ask(phone).status_code == 403
    review_board._board_settings_file(state, pid).write_text("{broken", encoding="utf-8")
    assert ask(owner).json()["roots"]["product"]["files"]["video"], "damaged settings do not take his files away"
    assert "list_files" not in review_board.AGENT_ACTIONS, "it shows the closed sources too"


def test_media_info_strict_payload_rejects_invalid_lengths_types_and_extra_fields(tmp_path):
    for changes in (
        {"title": ""}, {"title": " \t\n"}, {"title": "t" * 201}, {"generator": "g" * 81},
        {"title": 42}, {"title": None}, {"title": ["Title"]}, {"title": b"Title"},
        {"generator": False}, {"generator": None}, {"generator": {}}, {"generator": b"Renderer"},
        {"project_id": 123}, {"item_key": 123}, {"verdict": "like"}, {"comment": "Accepted"},
        {"updated_at": "injected"},
    ):
        with pytest.raises(ValidationError):
            review_board._run_action("set_media_info", _media_payload(**changes), tmp_path)
    assert not (tmp_path / "workbench").exists()


def test_media_info_required_fields(tmp_path):
    for field in ("project_id", "item_key", "title"):
        payload = _media_payload()
        del payload[field]
        with pytest.raises(ValidationError):
            review_board._run_action("set_media_info", payload, tmp_path)
    assert not (tmp_path / "workbench").exists()


def test_media_info_reuses_project_and_key_validators(tmp_path):
    for changes in (
        {"project_id": "../escape"}, {"project_id": "a/b"}, {"project_id": "a\\b"},
        {"project_id": ""}, {"project_id": "a" * 81}, {"project_id": ".."},
        {"item_key": "a/../b"}, {"item_key": ""}, {"item_key": " "},
        {"item_key": "x\x00y"}, {"item_key": "x" * 1001},
    ):
        with pytest.raises(ValueError, match="project_id|item_key"):
            review_board._run_action("set_media_info", _media_payload(**changes), tmp_path)
        if "project_id" in changes:
            with pytest.raises(ValueError, match="project_id"):
                review_board._run_action("list_media_info", changes, tmp_path)
    assert not (tmp_path / "workbench").exists()


def test_media_info_write_requires_state_directory():
    with pytest.raises(ValueError, match="папка состояния"):
        review_board._run_action("set_media_info", _media_payload(), None)


def test_media_info_corrupt_storage_cannot_be_overwritten(tmp_path):
    path = tmp_path / "workbench" / "review_media_info" / "project-a.json"
    path.parent.mkdir(parents=True)
    valid = {"title": "Turn", "generator": "", "updated_at": "2026-12-07T12:00:00+00:00"}
    corrupt = [b"{broken json", b"\xff", b"[]", b"null", b'{"key": null}', b'{"key": {}, "key": {}}']
    for changes in ({"title": " "}, {"title": "t" * 201}, {"generator": 42},
                    {"generator": "g" * 81}, {"updated_at": "yesterday"},
                    {"updated_at": "2026-12-07T12:00:00"}, {"verdict": "like"}):
        corrupt.append(json.dumps({"key": {**valid, **changes}}).encode())
    corrupt.extend(json.dumps({key: valid}).encode() for key in (" key ", "a/../b"))
    for field in valid:
        corrupt.append(json.dumps({"key": {k: v for k, v in valid.items() if k != field}}).encode())
    for raw in corrupt:
        path.write_bytes(raw)
        for action in ("set_media_info", "list_media_info"):
            with pytest.raises(ValueError, match="хранилищ"):
                review_board._run_action(action, _media_payload() if action == "set_media_info" else {"project_id": "project-a"}, tmp_path)
            assert path.read_bytes() == raw
        board = review_board._run_action("list_verdicts", {"project_id": "project-a"}, tmp_path)
        assert board["media_info"] == {} and board["media_info_error"]
        assert board["agent_comments_error"] == ""
        assert path.read_bytes() == raw and list(path.parent.iterdir()) == [path]


def test_media_info_corruption_and_note_corruption_are_isolated_from_owner_board(review_board_env):
    state, owner, _phone, pid = review_board_env
    payload = {"project_id": pid, "item_key": "product:videos/take_01.mp4", "verdict": "like", "comment": "Keep"}
    assert _review_action(owner, "save_verdict", payload).status_code == 200
    assert _review_action(owner, "add_agent_comment", _agent_payload(pid)).status_code == 200
    response = _review_action(owner, "set_media_info", _media_payload(pid))
    assert response.status_code == 200, response.text
    info = {payload["item_key"]: response.json()["entry"]}
    metadata = state / "workbench" / "review_media_info" / f"{pid}.json"
    notes = state / "workbench" / "review_agent_comments" / f"{pid}.json"
    notes_before = notes.read_bytes()
    metadata_before = metadata.read_bytes()
    metadata.write_bytes(b"{broken json")
    response = _review_action(owner, "list_verdicts", {"project_id": pid})
    assert response.status_code == 200, response.text
    board = response.json()
    assert board["verdicts"][payload["item_key"]]["comment"] == "Keep"
    assert board["agent_comments"] and board["agent_comments_error"] == ""
    assert board["media_info"] == {} and board["media_info_error"]
    assert _review_action(owner, "set_media_info", _media_payload(pid)).status_code == 422
    choice = _owner_choice(owner, pid, payload["item_key"])
    assert _review_action(owner, "save_verdict", {**payload, **choice, "verdict": "dislike"}).status_code == 200
    assert _review_action(owner, "list_verdicts", {"project_id": pid}).json()["verdicts"][payload["item_key"]]["verdict"] == "dislike"
    assert metadata.read_bytes() == b"{broken json" and notes.read_bytes() == notes_before
    metadata.write_bytes(metadata_before)
    notes.write_bytes(b"{broken notes")
    board = _review_action(owner, "list_verdicts", {"project_id": pid}).json()
    assert board["media_info"] == info and board["media_info_error"] == ""
    assert board["agent_comments"] == {} and board["agent_comments_error"]
    assert metadata.read_bytes() == metadata_before and notes.read_bytes() == b"{broken notes"


@pytest.mark.parametrize("redirect", ["root", "file"])
def test_media_info_rejects_resolved_path_escape(tmp_path, monkeypatch, redirect):
    state = tmp_path / "state"
    state.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    root = state / "workbench" / "review_media_info"
    candidate = root if redirect == "root" else root / "project-a.json"
    original_resolve = Path.resolve

    def resolve(path, *args, **kwargs):
        if path == candidate:
            return tmp_path if redirect == "root" else outside
        return original_resolve(path, *args, **kwargs)

    # Model a junction/symlink without requiring Windows symlink privileges.
    monkeypatch.setattr(Path, "resolve", resolve)
    for action in ("set_media_info", "list_media_info"):
        with pytest.raises(ValueError, match="хранилищ"):
            review_board._run_action(action, _media_payload() if action == "set_media_info" else {"project_id": "project-a"}, state)
    board = review_board._run_action("list_verdicts", {"project_id": "project-a"}, state)
    assert board["media_info"] == {} and board["media_info_error"]
    assert outside.read_text(encoding="utf-8") == "{}"
    assert not (state / "workbench").exists()


def test_media_info_status_discovers_callable_metadata_and_note_actions(review_board_env):
    _state, owner, _phone, pid = review_board_env
    response = owner.get("/api/workbench/tools/review-board/status")
    assert response.status_code == 200, response.text
    actions = response.json()["actions"]
    payloads = {
        "set_media_info": {"project_id": pid, "item_key": "product:videos/future.mp4", "title": "A planned turn"},
        "list_media_info": {"project_id": pid},
        "add_agent_comment": {"project_id": pid, "item_key": "product:videos/future.mp4", "agent": "Reviewer", "observation": "Planned"},
        "list_agent_comments": {"project_id": pid},
    }
    for action, payload in payloads.items():
        assert set(actions[action]["required"]) == set(payload)
        result = _review_action(owner, action, payload)
        assert result.status_code == 200, result.text


def test_media_info_concurrent_updates_keep_every_clip(tmp_path):
    def save(index):
        return review_board._run_action("set_media_info", _media_payload(
            item_key=f"product:videos/take_{index}.mp4", title=f"Turn {index}",
        ), tmp_path)

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(save, range(12)))
    saved = review_board._run_action("list_media_info", {"project_id": "project-a"}, tmp_path)["media_info"]
    assert saved == {result["item_key"]: result["entry"] for result in results}


def test_media_info_failed_atomic_replace_preserves_previous_store(tmp_path, monkeypatch):
    review_board._run_action("set_media_info", _media_payload(), tmp_path)
    path = tmp_path / "workbench" / "review_media_info" / "project-a.json"
    before = path.read_bytes()

    def fail_replace(source, target):
        assert target == path
        assert source.parent == path.parent
        assert json.loads(source.read_text(encoding="utf-8"))["product:videos/take_01.mp4"]["title"] == "Replacement"
        assert path.read_bytes() == before
        raise OSError("Simulated replace failure")

    monkeypatch.setattr(safe_io.os, "replace", fail_replace)
    with pytest.raises(OSError, match="Simulated replace failure"):
        review_board._run_action("set_media_info", _media_payload(title="Replacement"), tmp_path)
    assert path.read_bytes() == before and list(path.parent.iterdir()) == [path]


def test_rework_verdict_is_a_third_owner_state(tmp_path, monkeypatch):
    """"On rework" is neither approved nor rejected: it is saved, listed, exported and offered on the board."""
    import json as _json
    from pathlib import Path as _Path

    from buildbible.extensions.workbench import review_board as rb

    state = tmp_path / "state"
    pid = "demo"
    keys = {"like": "product:a.mp4", "rework": "product:b.mp4", "dislike": "product:c.mp4"}
    for verdict, key in keys.items():
        entry = rb._save_verdict(state, pid, key, verdict, "трясёт кисть" if verdict == "rework" else "")
        assert entry["verdict"] == verdict
    loaded = rb._load_verdicts(state, pid)
    assert {k: v["verdict"] for k, v in loaded.items()} == {v: k for k, v in keys.items()}
    assert loaded[keys["rework"]]["comment"] == "трясёт кисть"
    with pytest.raises(ValueError):
        rb._save_verdict(state, pid, "product:d.mp4", "maybe", "")

    monkeypatch.setattr(rb, "_STATE", state)
    out = tmp_path / "out"
    for flt, total in (("all", 3), ("rework", 1)):
        report = rb._run_export_verdicts({}, rb.ExportVerdictsParams(project_id=pid, verdict_filter=flt), out)
        data = _json.loads(report["verdicts_report"].read_text(encoding="utf-8"))
        assert data["counts"]["total"] == total and data["counts"]["rework"] == 1
    assert set(data["items"]) == {keys["rework"]}



def test_find_walks_only_chosen_folders_and_skips_left_out_ones(review_board_env):
    """A board shows of a root only the folders set for it: the search walks those and nothing else."""
    _state, owner, _phone, pid = review_board_env
    proj = owner.get(f"/api/connected/{pid}").json()
    sources = {s["id"]: s for s in proj["sources"]}
    assert sources["product"]["temp"] is False

    def paths(*params):
        q = "&".join(f"{k}={v}" for k, v in params)
        res = owner.get(f"/api/connected/{pid}/find?kind=video&root=product&{q}")
        assert res.status_code == 200, res.text
        return sorted(f["path"] for f in res.json()["files"])

    root = _product_root(owner, pid)
    for rel in ("review/a/one.mp4", "review/a/raw/two.mp4", "Assets/three.mp4"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"x")
    assert paths() == ["Assets/three.mp4", "review/a/one.mp4", "review/a/raw/two.mp4", "videos/take_01.mp4"]
    assert paths(("under", "review")) == ["review/a/one.mp4", "review/a/raw/two.mp4"]
    assert paths(("under", "review"), ("skip", "review/a/raw")) == ["review/a/one.mp4"]
    assert paths(("under", "review/"), ("under", "missing"), ("under", "review/a")) == [
        "review/a/one.mp4", "review/a/raw/two.mp4"]
    raw = "REVIEW/a/raw" if os.name == "nt" else "review/a/raw"  # the case of a name matters where the system says so
    assert paths(("skip", "Assets"), ("skip", raw)) == ["review/a/one.mp4", "videos/take_01.mp4"]
    for bad in ("../outside", "C:/Windows", ".git"):
        res = owner.get(f"/api/connected/{pid}/find?kind=video&root=product&under={bad}")
        assert res.status_code == 404, bad


def test_a_file_taken_into_work_names_the_file_it_was_copied_from(review_board_env):
    """The board leaves out a copy of what it shows already, so the search says of which file it is a copy."""
    _state, owner, _phone, pid = review_board_env
    res = owner.post(f"/api/connected/{pid}/assets",
                     json={"asset": "take-one", "source": "product", "path": "videos/take_01.mp4"})
    assert res.status_code == 201, res.text
    rows = owner.get(f"/api/connected/{pid}/find?kind=video&root=companion&under=assets").json()["files"]
    assert [(r["name"], r["copy_of"]) for r in rows] == [("take_01.mp4", "product:videos/take_01.mp4")]
    rows = owner.get(f"/api/connected/{pid}/find?kind=video&root=product").json()["files"]
    assert [r["path"] for r in rows if "copy_of" not in r] == ["videos/take_01.mp4"]


def _product_root(owner, pid, which="product"):
    for row in owner.get("/api/connected").json():
        if (row.get("id") or row.get("project_id")) == pid:
            return Path(row[which])
    raise AssertionError("product root not found")


def test_board_settings_roundtrip_validation_and_damage(tmp_path):
    saved = review_board._run_action("set_board_settings", {"project_id": "p", "roots": {
        "temp": {"hidden": True},
        "upstream": {"under": [" docs\\evidence/ ", "docs/evidence"], "skip": ["docs/evidence/raw"]},
        "empty": {"under": [], "skip": []},
    }}, tmp_path)["board_settings"]
    assert saved["roots"] == {
        "temp": {"under": [], "skip": [], "hidden": True},
        "upstream": {"under": ["docs/evidence"], "skip": ["docs/evidence/raw"]},
    }
    listed = review_board._run_action("list_verdicts", {"project_id": "p"}, tmp_path)
    assert listed["board_settings"]["roots"] == saved["roots"]
    assert listed["board_settings_error"] == ""
    assert review_board._run_action("list_verdicts", {"project_id": "other"}, tmp_path)["board_settings"] == {"roots": {}}

    for roots in ({"x": {"under": ["../up"]}}, {"x": {"skip": ["D:/abs"]}}, {"Bad Id": {}},
                  {"x": {"extra": 1}}, {"x": {"hidden": "yes"}}, {"x": {"under": ["a"] * 51}}):
        with pytest.raises((ValueError, ValidationError)):
            review_board._run_action("set_board_settings", {"project_id": "p", "roots": roots}, tmp_path)
    assert review_board._run_action("list_verdicts", {"project_id": "p"}, tmp_path)["board_settings"]["roots"] == saved["roots"]

    path = tmp_path / "workbench" / "review_board_settings" / "p.json"
    path.write_text("{broken", encoding="utf-8")
    listed = review_board._run_action("list_verdicts", {"project_id": "p"}, tmp_path)
    assert listed["board_settings"] == {"roots": {}}
    assert "Повреждены" in listed["board_settings_error"]
    with pytest.raises(ValueError):
        review_board._run_action("set_board_settings", {"project_id": "../x", "roots": {}}, tmp_path)


def test_mark_of_an_overwritten_file_moves_to_history_and_is_never_erased(tmp_path):
    """A file overwritten in place under the same name is a new version: its old mark is kept as history."""
    key = "product:videos/take_01.mp4"
    review_board._save_verdict(tmp_path, "p", key, "dislike", "Нога скользит")
    plain = review_board._save_verdict(tmp_path, "p", key, "rework", "Ещё раз")
    assert plain["previous"] == []  # the same version: the mark is just changed

    newer = review_board._run_action("save_verdict", {
        "project_id": "p", "item_key": key, "verdict": "like", "comment": "", "new_version": True,
    }, tmp_path)["entry"]
    assert newer["verdict"] == "like"
    assert [(h["verdict"], h["comment"]) for h in newer["previous"]] == [("rework", "Ещё раз")]

    cleared = review_board._save_verdict(tmp_path, "p", key, "", "", new_version=True)
    assert [h["verdict"] for h in cleared["previous"]] == ["like", "rework"]
    stored = review_board._load_verdicts(tmp_path, "p")[key]
    assert stored["verdict"] == "" and [h["verdict"] for h in stored["previous"]] == ["like", "rework"]

    # a flag that is not exactly true does not archive
    again = review_board._run_action("save_verdict", {
        "project_id": "p", "item_key": key, "verdict": "dislike", "comment": "", "new_version": "yes",
    }, tmp_path)["entry"]
    assert [h["verdict"] for h in again["previous"]] == ["like", "rework"]

    for i in range(30):
        review_board._save_verdict(tmp_path, "p", key, "like", f"v{i}", new_version=True)
    assert len(review_board._load_verdicts(tmp_path, "p")[key]["previous"]) == review_board.HISTORY_LIMIT

    # with no mark and no history, clearing removes the entry as before
    review_board._save_verdict(tmp_path, "p", "product:b.mp4", "like", "")
    review_board._save_verdict(tmp_path, "p", "product:b.mp4", "", "")
    assert "product:b.mp4" not in review_board._load_verdicts(tmp_path, "p")


def test_second_save_of_a_new_version_does_not_archive_the_fresh_mark(tmp_path, monkeypatch):
    """Two clicks before the answer came both say «new version»: only the mark the board saw as old moves."""
    key = "product:videos/take_01.mp4"
    times = iter(f"2026-12-13T10:00:0{i}+00:00" for i in range(9))
    monkeypatch.setattr(review_board, "_now_iso", lambda: next(times))
    old = review_board._save_verdict(tmp_path, "p", key, "dislike", "Старая версия")
    fresh = review_board._save_verdict(tmp_path, "p", key, "like", "", new_version=True,
                                       seen_updated_at=old["updated_at"])
    assert [h["comment"] for h in fresh["previous"]] == ["Старая версия"]
    second = review_board._run_action("save_verdict", {
        "project_id": "p", "item_key": key, "verdict": "rework", "comment": "", "new_version": True,
        "seen_updated_at": old["updated_at"],
    }, tmp_path)["entry"]
    assert second["verdict"] == "rework"
    assert [h["comment"] for h in second["previous"]] == ["Старая версия"]  # 👍 was a mark on the new version


def test_export_leaves_out_entries_with_only_marks_of_earlier_versions(tmp_path, monkeypatch):
    review_board._save_verdict(tmp_path, "p", "product:a.mp4", "dislike", "")
    review_board._save_verdict(tmp_path, "p", "product:a.mp4", "", "", new_version=True)
    review_board._save_verdict(tmp_path, "p", "product:b.mp4", "like", "")
    monkeypatch.setattr(review_board, "_STATE", tmp_path)
    out = tmp_path / "out"
    report = review_board._run_export_verdicts({}, review_board.ExportVerdictsParams(project_id="p"), out)
    data = json.loads(report["verdicts_report"].read_text(encoding="utf-8"))
    assert list(data["items"]) == ["product:b.mp4"] and data["counts"]["total"] == 1


def test_the_studio_gives_a_tool_all_the_height_left():
    """On a phone the workshop's screen fills the height left, without a frame (owner 19.12.2026). What the board itself does
    there (the head goes away, «Фильтры», signs instead of words) is looked at in a browser: tools/e2e/review_board_check.py."""
    import re

    root = Path(__file__).resolve().parents[1] / "src" / "buildbible"
    studio = (root / "web" / "studio.css").read_text(encoding="utf-8")
    toolview = (root / "web" / "toolview.js").read_text(encoding="utf-8")
    assert "style: 'display:block;width:100%;height:calc" not in toolview
    assert re.search(r"\.tv-frame \{ position: absolute; inset: 0; width: 100%; height: 100%", studio) and "class: 'tv-frame tv-shop-frame'" in toolview


def _bin_action(client, action, pid, **payload):
    return _review_action(client, action, {"project_id": pid, **payload})


def _as_agent(owner, state, pid, action, asked):
    companion = next(Path(row["companion"]) for row in owner.get("/api/connected").json() if (row.get("id") or row.get("project_id")) == pid)
    return json.loads(tool_guides.use(companion, "scout", "review-board", action, asked, state))


def _on_the_board(owner, pid, roots=("product", "companion")):
    told = _review_action(owner, "list_files", {"project_id": pid, "roots": list(roots)}).json()["roots"]
    return [f"{root}:{folder}/{one['name']}" for root in roots for folder, cells in told[root]["files"]["video"].items() for one in cells]


def _old_bin_entry(owner, pid, key, made=(), title=""):
    """Seed a historical V-175 entry. New UI requests can no longer bypass a plan."""
    roots = {s: _product_root(owner, pid, s) for s in ("product", "companion")}
    return review_bin.owner_bin.put(roots["companion"], roots, tuple(key.split(":", 1)),
                                    [tuple(one.split(":", 1)) for one in made], title)


def test_the_owner_takes_a_file_away_and_brings_it_back(review_board_env):
    state, owner, _phone, pid = review_board_env
    product, key = _product_root(owner, pid), "product:videos/take_01.mp4"
    (product / "videos/take_01_sheet.jpg").write_bytes(b"\xff\xd8sheet")
    assert _review_action(owner, "save_verdict", {"project_id": pid, "item_key": key, "verdict": "rework", "comment": "рука"}).status_code == 200
    assert _review_action(owner, "set_media_info", _media_payload(pid, item_key=key, title="Ходьба")).status_code == 200
    first = _review_action(owner, "list_verdicts", {"project_id": pid}).json()
    assert first["bin"] == 0 and "gone" not in first

    refused = _bin_action(owner, "bin_file", pid, item_key=key, seen_modified=5.0)
    assert refused.status_code == 422 and (product / "videos/take_01.mp4").is_file(), "it was written anew since he looked at it"

    seen = (product / "videos/take_01.mp4").stat().st_mtime
    done = _bin_action(owner, "bin_file", pid, item_key=key, seen_modified=seen, made=["product:videos/take_01_sheet.jpg"])
    assert done.status_code == 422, "rework is now protected even from the old button"
    item = _old_bin_entry(owner, pid, key, ["product:videos/take_01_sheet.jpg"], "Ходьба")
    assert (item["title"], item["count"], item["guarded"]) == ("Ходьба", 2, False)
    assert _bin_action(owner, "burn_files", pid, ids=[item["id"]], confirm_permanent=True).status_code == 422
    assert not list((product / "videos").iterdir()) and _on_the_board(owner, pid) == []
    after = _review_action(owner, "list_verdicts", {"project_id": pid}).json()
    assert (after["bin"], after["gone"]) == (1, [key]) and after["verdicts"][key]["comment"] == "рука", "the mark waits for the file"
    seen_there = owner.get(f"/api/connected/{pid}/file", params={"root": "companion", "path": item["preview"]})
    assert seen_there.status_code == 200 and seen_there.content == b"ftypmp42-sample-payload"

    listed = _bin_action(owner, "list_bin", pid).json()
    assert (listed["items"], listed["unread"]) == ([item], [])
    broken = next(iter(p for p in _product_root(owner, pid, "companion").glob(".bin/*/item.json")))
    record = broken.read_bytes()
    broken.write_bytes(record[:40])
    listed = _bin_action(owner, "list_bin", pid).json()
    assert (listed["items"], listed["unread"]) == ([], [f".bin/{item['id']}"]), "the files are there, and he is told where"
    broken.write_bytes(record)
    back = _bin_action(owner, "return_file", pid, id=item["id"])
    assert back.status_code == 200 and back.json()["bin"] == 0 and back.json()["item"]["missing"] == []
    assert _on_the_board(owner, pid) == [key] and (product / "videos/take_01_sheet.jpg").is_file()
    assert "gone" not in _review_action(owner, "list_verdicts", {"project_id": pid}).json()
    assert _bin_action(owner, "return_file", pid, id=item["id"]).status_code == 422


def test_a_file_burned_for_good_stays_known_to_agents(review_board_env):
    state, owner, _phone, pid = review_board_env
    product, key = _product_root(owner, pid), "product:videos/take_01.mp4"
    _review_action(owner, "save_verdict", {"project_id": pid, "item_key": key, "verdict": "rework", "comment": "рука"})
    ask = lambda **asked: _as_agent(owner, state, pid, "list_verdicts", asked)  # noqa: E731
    assert key in ask()["verdicts"]
    item = _old_bin_entry(owner, pid, key)
    burned = review_bin.owner_bin.burn(_product_root(owner, pid, "companion"), [item["id"]])
    assert burned["burned"] == 1 and burned["freed"] >= len(b"ftypmp42-sample-payload")
    assert not ask().get("verdicts") and "1: владелец убрал" in ask()["taken_away"]
    assert "убрал" in ask(item_key=key)["taken_away"]
    with pytest.raises(ValueError, match="владелец убрал сам"):
        _as_agent(owner, state, pid, "add_agent_comment", {"item_key": key, "observation": "Стопа", "suggested_uses": [], "issues": ""})
    # A new take under the same name is a file like any other.
    (product / "videos/take_01.mp4").write_bytes(b"ftypmp42-new")
    assert key in ask()["verdicts"] and _on_the_board(owner, pid) == [key]


def test_a_copy_in_work_does_not_come_forward_when_its_original_is_taken_away(review_board_env):
    _state, owner, _phone, pid = review_board_env
    key = "product:videos/take_01.mp4"
    assert owner.post(f"/api/connected/{pid}/assets", json={"asset": "take-one", "source": "product", "path": "videos/take_01.mp4"}).status_code == 201
    assert _on_the_board(owner, pid)[0] == key
    item = _old_bin_entry(owner, pid, key)
    assert _on_the_board(owner, pid) == []
    _bin_action(owner, "return_file", pid, id=item["id"])
    assert key in _on_the_board(owner, pid)


def test_a_whole_run_of_frames_is_taken_and_none_of_them_is_looked_for_in_vain(review_board_env, monkeypatch):
    """Whether a file is there again is asked of the files in question only: a bin holds tens of thousands of frames."""
    state, owner, _phone, pid = review_board_env
    product, key = _product_root(owner, pid), "product:videos/take_01.mp4"
    frames = [f"product:videos/frames/f_{n:04d}.png" for n in range(60)]
    (product / "videos/frames").mkdir()
    for one in frames:
        (product / one.partition(":")[2]).write_bytes(b"png")
    _review_action(owner, "save_verdict", {"project_id": pid, "item_key": key, "verdict": "like", "comment": ""})
    assert _bin_action(owner, "bin_file", pid, item_key=key, made=frames).status_code == 422
    assert _old_bin_entry(owner, pid, key, frames)["count"] == 61
    asked = []
    of = review_bin.Gone.of
    monkeypatch.setattr(review_bin.Gone, "of", lambda self, one: asked.append(one) or of(self, one))
    assert _review_action(owner, "list_verdicts", {"project_id": pid}).json()["gone"] == [key]
    assert set(asked) == {key}


def test_what_he_took_away_is_not_in_the_export(review_board_env, tmp_path, monkeypatch):
    state, owner, _phone, pid = review_board_env
    key = "product:videos/take_01.mp4"
    _review_action(owner, "save_verdict", {"project_id": pid, "item_key": key, "verdict": "dislike", "comment": ""})
    monkeypatch.setattr(review_board, "_STATE", state)
    total = lambda name: json.loads(review_board._run_export_verdicts({}, review_board.ExportVerdictsParams(project_id=pid), tmp_path / name)["verdicts_report"].read_text(encoding="utf-8"))["counts"]["total"]  # noqa: E731
    assert total("before") == 1
    _old_bin_entry(owner, pid, key)
    assert total("after") == 0


def test_the_bin_is_not_read_from_a_phone(review_board_env):
    _state, owner, phone, pid = review_board_env
    item = _old_bin_entry(owner, pid, "product:videos/take_01.mp4")
    for path in (item["preview"], item["preview"].replace(".bin", ".BIN"), item["preview"].replace(".bin", ".bin.")):
        assert phone.get(f"/api/connected/{pid}/file", params={"root": "companion", "path": path}).status_code == 404, path
    listed = phone.get(f"/api/connected/{pid}/files", params={"root": "companion"})
    assert listed.status_code == 200 and ".bin" not in [row["name"] for row in listed.json()["entries"]]


def test_the_bin_is_of_the_owner_alone(review_board_env):
    state, owner, phone, pid = review_board_env
    key = "product:videos/take_01.mp4"
    assert _bin_action(owner, "list_bin", pid).json()["items"] == []
    for action, asked in (("list_bin", {}), ("bin_file", {"item_key": key}), ("return_file", {"id": "b-000000000000"}), ("burn_files", {"ids": ["b-000000000000"]})):
        assert action not in review_board.AGENT_ACTIONS
        assert _bin_action(phone, action, pid, **asked).status_code == 403
        with pytest.raises(ValueError, match="нет действия"):
            _as_agent(owner, state, pid, action, asked)
    assert (_product_root(owner, pid) / "videos/take_01.mp4").is_file()
    for wrong in ({"item_key": "product:../take.mp4"}, {"item_key": "nowhere:videos/take_01.mp4"}, {"item_key": "product:videos"}, {"item_key": key, "by": "me"}):
        assert _bin_action(owner, "bin_file", pid, **wrong).status_code in (404, 422), wrong


def test_bin_plan_owner_http(review_board_env, monkeypatch, capsys):
    from dataclasses import replace
    import os

    from buildbible.extensions.workbench import bin_preflight as bp

    state, owner, phone, pid = review_board_env
    product = _product_root(owner, pid)
    folder = product / "videos"
    before = "2026-12-20T00:00:00+01:00"
    edge = datetime.fromisoformat(before).timestamp()
    keys = [f"product:videos/{name}.mp4" for name in
            ("old", "new", "active", "waiting", "edge", "shared", "reject", "rework", "proof", "single")]
    old, new, active, waiting, newer, shared, reject, rework, proof, single = keys
    facts = {}

    def path(key):
        return product / key.split(":", 1)[1]

    def mark(key, verdict, date):
        monkeypatch.setattr(review_board, "_now_iso", lambda: date)
        response = _bin_action(owner, "save_verdict", pid, item_key=key, verdict=verdict, comment="сохранить")
        assert response.status_code == 200, response.text

    for key in keys:
        f = path(key)
        f.write_bytes(key.encode())
        at = edge if key == newer else edge - 5 * 86400
        os.utime(f, (at, at))
        facts[key] = bp.Evidence("version", safe_io.calc_file_sha256(f), closed=True, lineage="demo")
        if key != waiting:
            mark(key, "dislike" if key == reject else "rework" if key == rework else "like",
                 "2026-12-21T11:00:00+01:00" if key in (new, newer) else "2026-12-18T12:00:00+01:00")
    facts[old] = replace(facts[old], replacement=new)
    facts[new] = replace(facts[new], current=True)
    facts[active] = replace(facts[active], closed=False, blockers=("agent:a", "task:t"))
    facts[shared] = replace(facts[shared], role="input", blockers=("job:x", "job:y"))
    facts[proof] = replace(facts[proof], role="evidence")
    facts[reject] = replace(facts[reject], blockers=("compare:z",))

    query = dict(keys=keys.copy(), before=before, verdict="all")
    def plan(**kw):
        res = _bin_action(owner, "plan_bin", pid, **{**query, **kw})
        assert res.status_code == 200, res.text
        return res.json()

    for action in ("plan_bin", "apply_bin_plan"):
        assert action not in review_board.AGENT_ACTIONS
        assert _bin_action(phone, action, pid, **query).status_code == 403
        with pytest.raises(ValueError, match="нет действия"):
            _as_agent(owner, state, pid, action, query)
    from buildbible import cli
    companion = review_bin.companion_of(state, pid)
    assert cli.main(["tool-use", str(companion), "review-board", "apply_bin_plan",
                     "--agent", "scout", "--payload", json.dumps(query)]) == 1
    assert "нет действия" in capsys.readouterr().err
    assert _bin_action(owner, "plan_bin", pid, **query, closed=True).status_code == 422
    assert plan()["totals"]["blocked"]["count"] == len(keys)
    assert _bin_action(owner, "apply_bin_plan", pid, **query, token="a"*64, confirm_external=True).status_code >= 400

    def fixture(*args, **kwargs):
        return bp.Snapshot("1", facts, complete=True)
    default_snapshot = bp.snapshot
    monkeypatch.setattr(bp, "snapshot", fixture)
    saved = {k: path(k).read_bytes() for k in keys}
    preview = plan()
    assert preview["totals"]["blocked"]["count"] == len(keys)
    # The current replacement itself is selected. Removing it together is forbidden.
    assert _bin_action(owner, "bin_file", pid, item_key=active).status_code == 422
    query["keys"].remove(new)
    preview = plan()
    assert preview["totals"]["confirm"] == {"count": 1, "bytes": len(saved[old])}
    by_key = {r["key"]: r for r in preview["rows"]}
    assert by_key[old]["group"] == "confirm"
    assert by_key[shared]["blockers"][:2] == ["job:x", "job:y"]
    assert "За границей периода" in by_key[newer]["blockers"]
    assert plan(verdict="dislike")["totals"]["confirm"]["count"] == 0
    assert _bin_action(owner, "list_bin", pid).json()["items"] == []
    assert saved == {k: path(k).read_bytes() for k in keys}

    query["keys"] = [old]

    def apply(token):
        return _bin_action(owner, "apply_bin_plan", pid, **query, token=token, confirm_external=True)
    first = plan()["token"]
    original = path(old).stat()
    path(old).write_bytes(b"X" * original.st_size)
    os.utime(path(old), ns=(original.st_atime_ns, original.st_mtime_ns))
    assert "Изменилось содержимое" in plan()["rows"][0]["blockers"]
    assert apply(first).status_code >= 400
    path(old).write_bytes(saved[old])
    os.utime(path(old), ns=(original.st_atime_ns, original.st_mtime_ns))
    token = plan()["token"]
    side = folder / "old.mp4.meta"
    side.write_bytes(b"new")
    os.utime(side, (edge, edge))
    assert apply(token).status_code >= 400 and side.exists() and path(old).exists()
    side.unlink()
    facts[old] = replace(facts[old], blockers=("queued:1",))
    assert apply(token).status_code >= 400
    facts[old] = replace(facts[old], blockers=())
    mark(old, "like", "2026-12-19T13:00:00+01:00")
    assert apply(token).status_code >= 400
    result = apply(plan()["token"])
    assert result.status_code == 200, result.text
    entry = result.json()["item"]["id"]
    assert not path(old).exists() and path(new).exists()
    assert _bin_action(owner, "burn_files", pid, ids=[entry]).status_code >= 400
    monkeypatch.setattr(bp, "snapshot", default_snapshot)
    assert _bin_action(owner, "burn_files", pid, ids=[entry], confirm_permanent=True).status_code >= 400
    path(old).write_bytes(b"conflict")
    assert _bin_action(owner, "return_file", pid, id=entry).status_code >= 400
    assert path(old).read_bytes() == b"conflict"
    path(old).unlink()
    assert _bin_action(owner, "return_file", pid, id=entry).status_code == 200
    assert saved == {k: path(k).read_bytes() for k in keys}
    assert review_board._load_verdicts(state, pid)[old]["comment"] == "сохранить"


def test_bin_guard_excludes_project_relink_and_registration(review_board_env, monkeypatch):
    from buildbible.extensions.workbench import bin_preflight, review_guide
    from buildbible.storage import project_store
    from buildbible.storage.db import DatabaseManager

    state, owner, _, pid = review_board_env
    store = project_store.ProjectStore(DatabaseManager(state / "buildbible.db"))
    roots = review_guide.roots(state, pid, private=True)
    project = store.get_project(pid)
    monkeypatch.setattr(project_store, "reentrant_lock", lambda target: safe_io.reentrant_lock(target, .05))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with bin_preflight._guard(state, pid, roots):
            for index in (True, False):
                attempt = pool.submit(store.save_project, project, write_index=index)
                with pytest.raises(TimeoutError, match="file lock"):
                    attempt.result(timeout=3)
        pool.submit(store.save_project, project, write_index=False).result(timeout=3)


def test_shared_bin_live_provider(review_board_env, monkeypatch):
    """Through the real Studio route, guide, marks, file picker, queue and durable receipt."""
    import os
    from buildbible.onboarding import changes, jobs
    state, owner, phone, pid = review_board_env
    product, companion = (_product_root(owner, pid, r) for r in ("product", "companion"))
    (product / "docs").mkdir(exist_ok=True)
    (product / "docs/review-board.json").write_text(json.dumps({
        "stages": ["Review"], "tracks": [{"prefix": "c", "title": "CAD", "folders": [["review"]]}]
    }), encoding="utf-8")
    (product / "review").mkdir()
    old, new = ("product:review/c01_panel_v0%d.mp4" % n for n in (1, 2))

    def verdict(key, date, value="like"):
        monkeypatch.setattr(review_board, "_now_iso", lambda: date)
        response = _bin_action(owner, "save_verdict", pid, item_key=key, verdict=value, comment="важно", **_owner_choice(owner, pid, key))
        assert response.status_code == 200, response.text

    for n, key in enumerate((old, new), 1):
        file = product / key.split(":")[1]
        file.write_bytes(f"test{n}".encode())
        os.utime(file, (1000*n, 1000*n))
        verdict(key, f"2026-12-1{n}T10:00:00+01:00")

    def action(name, **data):
        return _bin_action(owner, name, pid, **data)

    query = dict(before="2026-12-20T00:00:00+01:00", verdict="all")
    def plan(**more):
        response = action("plan_bin", **query, **more)
        assert response.status_code == 200, response.text
        return response.json()

    lookup = plan()
    assert not lookup["warnings"], lookup
    assert {r["key"] for r in lookup["rows"] if r["group"] == "confirm"} == {old}, lookup["rows"]
    assert not (companion / ".bin").exists()
    assert plan(keys=[new])["totals"]["blocked"]["count"] == 1
    original = product / old.split(":")[1]
    stale = plan(keys=[old])["token"]
    verdict(new, "2026-12-13T10:00:00+01:00", "rework")
    assert action("apply_bin_plan", **query, keys=[old], token=stale, confirm_external=True).status_code == 422
    assert original.read_bytes() == b"test1"
    verdict(new, "2026-12-14T10:00:00+01:00")

    def move(route):
        selection = plan(keys=[old])
        assert selection["totals"]["confirm"]["count"] == 1, selection
        res = action(route, **query, keys=[old], token=selection["token"], confirm_external=True)
        assert res.status_code == 200, res.text
        assert not original.exists()
        return res.json()["item"]["id"]

    entry = move("bin_file")
    assert action("return_file", id=entry).status_code == 200
    assert original.read_bytes() == b"test1"
    assert review_board._load_verdicts(state, pid)[old]["comment"] == "важно"
    entry = move("apply_bin_plan")
    assert action("burn_files", ids=[entry]).status_code == 422
    res = action("burn_files", ids=[entry], confirm_permanent=True)
    assert res.status_code == 200, res.text
    assert action("list_bin").json()["items"] == []
    assert old in review_bin.gone(state, pid)

    # Same bin for a generic uploaded revision without any movement or naming convention.
    first = jobs.add_asset_bytes(companion, "owner", "board", "design.png", b"v1")
    last = jobs.add_asset_bytes(companion, "owner", "board", "design.png", b"v2", expected=first["sha"])
    old, new = ("companion:" + r["file"] for r in (first, last))
    original = companion / first["file"]
    for n, key in enumerate((old, new), 1):
        file = companion / key.split(":")[1]
        os.utime(file, (1000*n, 1000*n))
        os.utime(file.parent / "meta.json", (1000*n, 1000*n))
        verdict(key, f"2026-12-1{n}T10:00:00+01:00")
    selected = plan(keys=[old])
    assert selected["totals"]["eligible"]["count"] == 1, selected
    result = action("apply_bin_plan", **query, keys=[old], token=selected["token"], confirm_external=True)
    assert result.status_code == 200, result.text
    entry = result.json()["item"]["id"]
    assert jobs.asset_state(companion, "board")["sha"] == last["sha"]
    with pytest.raises(ValueError, match="Владелец убрал"):
        jobs.add_asset_bytes(companion, "agent:studio", "board", "design.png", b"v1", expected=last["sha"])
    changes._record(companion, "artist", "evidence", "t1", "review", ref=old)
    assert action("burn_files", ids=[entry], confirm_permanent=True).status_code == 422
    assert action("return_file", id=entry).status_code == 200
    assert original.read_bytes() == b"v1"
    assert jobs.asset_state(companion, "board")["sha"] == last["sha"]


def test_old_review_requires_a_matching_independent_copy_and_scopes_claims(review_board_env, monkeypatch):
    """Actual HTTP route, historic marks, ordinary import and the live task journal."""
    from datetime import timedelta, timezone
    import os
    from buildbible.extensions.workbench import bin_history
    from buildbible.onboarding import changes

    state, owner, _, pid = review_board_env
    product, companion = (_product_root(owner, pid, r) for r in ("product", "companion"))
    (product / "docs").mkdir(exist_ok=True)
    (product / "docs/review-board.json").write_text(json.dumps({
        "stages": ["Review"], "tracks": [{"prefix": "c", "title": "Design", "folders": [["review"]]}]
    }), encoding="utf-8")
    (product / "review").mkdir()
    old, new = "product:review/c01_case_v01.mp4", "product:review/c01_case_v02.mp4"
    source = product / old.partition(":")[2]
    replacement = product / new.partition(":")[2]
    source.write_bytes(b"first")
    replacement.write_bytes(b"final")
    os.utime(source, (1000, 1000))
    os.utime(replacement, (2000, 2000))
    now = datetime.now(timezone.utc)
    mark = {"root": "product", "kind": "video", "verdict": "like", "comment": "оставить оценку"}
    marks = {key: {**mark, "path": key.partition(":")[2], "updated_at": (now + timedelta(seconds=i)).isoformat()}
             for i, key in enumerate([old, new], 1)}
    records = review_board._verdicts_file(state, pid)
    records.parent.mkdir(parents=True, exist_ok=True)
    records.write_text(json.dumps(marks), encoding="utf-8")
    query = dict(keys=[old], verdict="all", before=(now + timedelta(days=1)).isoformat())

    def plan():
        res = _bin_action(owner, "plan_bin", pid, **query)
        assert res.status_code == 200, res.text
        return res.json()

    def move(data):
        return _bin_action(owner, "apply_bin_plan", pid, **query, token=data["token"], confirm_external=True)

    def rejected():
        res = plan()
        assert res["totals"]["blocked"]["count"] == 1, res
        assert source.read_bytes() == b"first"
        return res

    assert rejected()["rows"][0]["review_proof"] == "unverified"
    jobs.import_asset(companion, "owner", "oldcase", "product", old)
    assert rejected()["rows"][0]["review_proof"] == "import", "the replacement also needs proof"
    jobs.import_asset(companion, "owner", "newcase", "product", new)
    changes._record(companion, "agent:studio", "take", "another_task", "отдельная работа")
    ok = plan()
    assert ok["notices"] and not ok["warnings"], ok
    assert ok["totals"]["confirm"]["count"] == 1, ok
    with monkeypatch.context() as mod:
        mod.setattr(bin_history, "_last_change_ns", lambda stream: int((now.timestamp() + 10) * 1e9))
        rejected()
        assert move(ok).status_code == 422
    copy = companion / jobs.asset_state(companion, "oldcase")["file"]
    copy.write_bytes(b"other")
    rejected()
    assert move(ok).status_code == 422
    copy.write_bytes(b"first")
    before = records.read_bytes()
    item = move(plan())
    assert item.status_code == 200, item.text
    assert not source.exists() and replacement.read_bytes() == b"final"
    assert records.read_bytes() == before
    entry = item.json()["item"]["id"]
    changes._record(companion, "agent:studio", "take", "c01", "защита именно этой ветки")
    assert _bin_action(owner, "burn_files", pid, ids=[entry], confirm_permanent=True).status_code == 422
    assert _bin_action(owner, "return_file", pid, id=entry).status_code == 200
    assert source.read_bytes() == b"first"
    assert records.read_bytes() == before
    assert any("c01" in s for s in rejected()["rows"][0]["blockers"])


def _temporary_bin_copy(owner, pid, *, payload=b"reviewed input", terminal="job_preview"):
    """A finished, tiny job with a real imported asset and a copied job input."""
    import hashlib
    import uuid
    from buildbible.onboarding import changes

    product = _product_root(owner, pid, "product")
    companion = _product_root(owner, pid, "companion")
    source = product / "videos" / "source.mp4"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(payload)
    job = "j-" + uuid.uuid4().hex[:24]
    asset = "bin-seed-" + job[-8:]
    imported = jobs.import_asset(companion, "owner", asset, "product", "videos/source.mp4")
    input_path = companion / "jobs" / job / "in" / "video" / source.name
    output_path = companion / "jobs" / job / "out" / "preview.mp4"
    input_path.parent.mkdir(parents=True)
    input_path.write_bytes(payload)
    outputs = {}
    if terminal == "job_preview":
        output_path.parent.mkdir(parents=True)
        output_path.write_bytes(b"derived preview")
        outputs = {"preview": {"file": "out/preview.mp4", "sha": hashlib.sha256(output_path.read_bytes()).hexdigest(),
                                "size": output_path.stat().st_size}}
    manifest = {
        "id": job,
        "at": datetime.now().astimezone().isoformat(),
        "operation": "synthetic-review-copy",
        "inputs": {"video": {"asset": asset, "sha": imported["sha"]}},
        "task": None,
    }
    (input_path.parents[2] / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    changes._record(companion, "owner", "job_started", None, "synthetic job", ref=job,
                    operation="synthetic-review-copy")
    changes._record(companion, "owner", "job_running", None, "synthetic job", ref=job,
                    operation="synthetic-review-copy")
    changes._record(companion, "owner", terminal, None, "synthetic job", ref=job, outputs=outputs)
    key = f"companion:jobs/{job}/in/video/{source.name}"
    original_key = f"companion:{imported['file']}"
    return companion, key, original_key, input_path, output_path, companion / imported["file"]


def test_temporary_bin_http_plan_rechecks_original_and_blocks_bypasses(review_board_env):
    """A stale original refuses transfer; direct paths, the old route, and agents cannot bypass preflight."""
    from datetime import timedelta, timezone

    _state, owner, _phone, pid = review_board_env
    companion, key, original_key, copy_path, output_path, original_path = _temporary_bin_copy(owner, pid)
    before = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    query = {"scope": "temporary", "verdict": "all", "before": before, "keys": [key]}

    planned = _bin_action(owner, "plan_bin", pid, **query)
    assert planned.status_code == 200, planned.text
    data = planned.json()
    row = next(item for item in data["rows"] if item["key"] == key)
    assert row["group"] == "eligible", data
    assert row["original_key"] == original_key
    assert row["sha256"] == jobs.sha_file(original_path)
    assert not (companion / ".bin").exists()

    output_key = f"companion:jobs/{key.split('/')[1]}/out/preview.mp4"
    direct = _bin_action(owner, "plan_bin", pid, **{**query, "keys": [output_key]})
    assert direct.status_code == 422, direct.text

    for terminal in ("job_failed", "job_cancelled"):
        _comp, other_key, _other_original, _input, _output, _source = _temporary_bin_copy(
            owner, pid, terminal=terminal, payload=terminal.encode("ascii"))
        rejected = _bin_action(owner, "plan_bin", pid, **{**query, "keys": [other_key]})
        assert rejected.status_code == 200, rejected.text
        row = next(item for item in rejected.json()["rows"] if item["key"] == other_key)
        assert row["group"] == "eligible", (terminal, row)
    for terminal in ("job_uncertain", "job_interrupted"):
        _comp, other_key, _other_original, _input, _output, _source = _temporary_bin_copy(
            owner, pid, terminal=terminal, payload=terminal.encode("ascii"))
        rejected = _bin_action(owner, "plan_bin", pid, **{**query, "keys": [other_key]})
        assert rejected.status_code == 200, rejected.text
        row = next(item for item in rejected.json()["rows"] if item["key"] == other_key)
        assert row["group"] == "blocked", (terminal, row)
    assert _bin_action(owner, "bin_file", pid, item_key=key, seen_modified=copy_path.stat().st_mtime).status_code == 422
    with pytest.raises(ValueError, match="нет действия"):
        _as_agent(owner, _state, pid, "apply_bin_plan", query)

    original = original_path.read_bytes()
    original_path.write_bytes(b"changed after preflight")
    stale = _bin_action(owner, "apply_bin_plan", pid, **query, token=data["token"], confirm_external=True)
    assert stale.status_code == 422, stale.text
    assert copy_path.read_bytes() == b"reviewed input"
    original_path.write_bytes(original)


def test_temporary_bin_moves_one_copy_and_restores_after_conflict_and_lost_original(review_board_env):
    from datetime import timedelta, timezone

    _state, owner, _phone, pid = review_board_env
    companion, key, _original_key, copy_path, _output_path, original_path = _temporary_bin_copy(owner, pid)
    before = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    query = {"scope": "temporary", "verdict": "all", "before": before, "keys": [key]}
    plan = _bin_action(owner, "plan_bin", pid, **query)
    assert plan.status_code == 200, plan.text
    result = _bin_action(owner, "apply_bin_plan", pid, **query, token=plan.json()["token"], confirm_external=True)
    assert result.status_code == 200, result.text
    assert not copy_path.exists()
    assert original_path.read_bytes() == b"reviewed input"
    entry_id = result.json()["item"]["id"]

    copy_path.parent.mkdir(parents=True, exist_ok=True)
    copy_path.write_bytes(b"conflict")
    refused = _bin_action(owner, "return_file", pid, id=entry_id)
    assert refused.status_code == 422, refused.text
    copy_path.unlink()
    original_path.unlink()
    restored = _bin_action(owner, "return_file", pid, id=entry_id)
    assert restored.status_code == 200, restored.text
    assert copy_path.read_bytes() == b"reviewed input"
    assert not (companion / ".bin" / entry_id).exists()


def test_temporary_bin_burn_rechecks_original_and_accepts_fresh_copy(review_board_env):
    from datetime import timedelta, timezone

    _state, owner, _phone, pid = review_board_env
    _companion, key, _original_key, copy_path, _output_path, original_path = _temporary_bin_copy(owner, pid)
    before = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    query = {"scope": "temporary", "verdict": "all", "before": before, "keys": [key]}

    def move():
        plan = _bin_action(owner, "plan_bin", pid, **query)
        assert plan.status_code == 200, plan.text
        result = _bin_action(owner, "apply_bin_plan", pid, **query, token=plan.json()["token"], confirm_external=True)
        assert result.status_code == 200, result.text
        return result.json()["item"]["id"]

    first = move()
    original_path.write_bytes(b"source changed while in bin")
    refused = _bin_action(owner, "burn_files", pid, ids=[first], confirm_permanent=True)
    assert refused.status_code == 422, refused.text
    assert _bin_action(owner, "return_file", pid, id=first).status_code == 200
    assert copy_path.read_bytes() == b"reviewed input"

    _companion, key, _original_key, copy_path, _output_path, original_path = _temporary_bin_copy(owner, pid)
    query["keys"] = [key]
    second = move()
    burned = _bin_action(owner, "burn_files", pid, ids=[second], confirm_permanent=True)
    assert burned.status_code == 200, burned.text
    assert not copy_path.exists()


def test_temporary_bin_real_job_roles_dates_and_report_dependencies(review_board_env, monkeypatch):
    """Use the runner's real copy2 layout. Only the exact input needed by a report is protected."""
    import os
    from datetime import timedelta, timezone
    from pydantic import BaseModel

    _, owner, _, pid = review_board_env
    companion, _, _, _, _, _ = _temporary_bin_copy(owner, pid)
    imported = jobs.import_asset(companion, "owner", "two-roles", "product", "videos/source.mp4")
    ref = "two-roles@" + imported["sha"]

    class Empty(BaseModel):
        pass

    def compare(files, params, out):
        report = out / "report.json"
        report.write_text(json.dumps({"read": str(files["after"])}), encoding="utf-8")
        return {"report": report}

    op = jobs.Operation("bin-compare", "Сравнение", ["before", "after"], Empty, compare, ["report"])
    monkeypatch.setitem(jobs.OPERATIONS, op.id, op)
    job = jobs.start_job(companion, "owner", op.id, {"before": ref, "after": ref}, {})["id"]
    folder = companion / "jobs" / job
    keys = [f"companion:jobs/{job}/in/{role}/source.mp4" for role in ("before", "after")]
    before = datetime.now(timezone.utc) + timedelta(days=1)
    query = {"scope": "temporary", "before": before.isoformat(), "verdict": "all", "keys": keys}

    def rows():
        plan = _bin_action(owner, "plan_bin", pid, **query)
        assert plan.status_code == 200, plan.text
        return plan.json()["rows"]

    first, second = rows()
    assert first["group"] == "eligible" and second["group"] == "blocked", (first, second)
    assert "отчёт" in " ".join(second["blockers"])
    pipeline = companion / "pipelines" / "test.json"
    pipeline.parent.mkdir(exist_ok=True)
    pipeline.write_text(json.dumps({"input": keys[0]}), encoding="utf-8")
    assert rows()[0]["group"] == "blocked"
    pipeline.write_text("{}", encoding="utf-8")
    stamp = int(before.timestamp()) + 1
    marker = folder / "out" / "new.txt"
    marker.write_text("new")
    os.utime(marker, (stamp, stamp))
    assert rows()[0]["group"] == "blocked"
    marker.unlink()
    # Restoring the old mtime cannot hide a recently rewritten report.
    from buildbible.extensions.workbench import bin_history
    real_change = bin_history._last_change_ns
    with monkeypatch.context() as change:
        change.setattr(bin_history, "_last_change_ns", lambda f: stamp * 10**9
                       if f.name.endswith("report.json") else real_change(f))
        assert rows()[0]["group"] == "blocked"
    assert rows()[0]["group"] == "eligible"
    copied = folder / "in" / "before" / "source.mp4"
    copied.write_bytes(b"edited input")
    assert rows()[0]["group"] == "blocked"
    copied.unlink()
    os.link(companion / imported["file"], copied)
    assert rows()[0]["group"] == "blocked"


def test_temporary_bin_windows_reissued_pid():
    import os
    import time
    from buildbible.onboarding import proctree

    assert proctree.pid_alive(os.getpid(), started_by=time.time() + 1)
    if proctree.WINDOWS:
        assert not proctree.pid_alive(os.getpid(), started_by=1)
