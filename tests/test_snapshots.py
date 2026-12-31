"""I.5: screenshots. Server (auth, limits, files only in the companion, journal, hook) and the helper's
display-free logic (region math, hotkey, context, payload, markup, outbox)."""
import base64
import hashlib
import json
import struct
import threading
import time
import zlib

import pytest
from fastapi.testclient import TestClient

from buildbible.core import helper_token
from buildbible.onboarding import changes as ch
from buildbible.server.app import create_app
from buildbible.snip import client as snip_client
from buildbible.snip import context as snip_context
from buildbible.snip import geometry, hotkey, render
from conftest import owner_client

HELPER = "X-BuildBible-Helper-Token"


def png(width=6, height=4, color=(200, 30, 30)):
    raw = b"".join(b"\x00" + bytes(color) * width for _ in range(height))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def b64(data):
    return base64.b64encode(data).decode("ascii")


def body(**over):
    out = {"note": "тут съехал размер", "original_png": b64(png()), "preview_png": b64(png(color=(0, 0, 255))),
           "shapes": [{"type": "rect", "x": 1, "y": 1, "w": 3, "h": 2, "label": "рамка"},
                      {"type": "arrow", "x1": 0, "y1": 0, "x2": 4, "y2": 3},
                      {"type": "text", "x": 2, "y": 2, "text": "подпись"}],
           "context": {"process": "app.exe", "title": "Окно", "adapters": {"browser": {"url": "https://site/page"}}}}
    out.update(over)
    return out


def tree(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def _studio(tmp_path_factory):
    """Connecting a project is slow on Windows, so one Studio serves the module; ``studio`` wipes its journal."""
    tmp_path = tmp_path_factory.mktemp("snip-studio")
    product = tmp_path / "app"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    owner = owner_client(app)
    companion = owner.post("/api/connected", json={"product": str(product)}).json()["companion"]
    helper = TestClient(app)
    helper.headers[HELPER] = app.state.helper_token
    return type("S", (), {"app": app, "owner": owner, "helper": helper, "product": product,
                          "companion": __import__("pathlib").Path(companion), "state": tmp_path / "state"})


@pytest.fixture
def studio(_studio):
    import shutil
    for name in ("inbox", "events"):
        shutil.rmtree(_studio.companion / name, ignore_errors=True)
    return _studio


# --------------------------------------------------------------------------- server

def test_helper_token_is_a_file_in_the_state_dir_and_opens_only_two_routes(studio):
    token_file = studio.state / helper_token.TOKEN_FILE
    assert token_file.read_text().strip() == studio.app.state.helper_token
    assert create_app(db_path=studio.state / "bb.db").state.helper_token == studio.app.state.helper_token, "kept across restarts"
    assert studio.helper.get("/api/snip/projects").json() == [{"id": "app", "name": "app"}]
    for method, path in (("get", "/api/connected"), ("get", "/api/connected/app"), ("get", "/api/connected/app/snapshots"),
                         ("get", "/api/depot"), ("post", "/api/connected/app/events"), ("get", "/api/catalog")):
        assert getattr(studio.helper, method)(path).status_code == 403, path
    assert studio.helper.get("/api/connected/app/snapshots/s-12345678/preview.png").status_code == 403


def test_helper_token_rules(studio):
    plain = TestClient(studio.app)
    assert plain.post("/api/connected/app/snapshots", json=body()).status_code == 401, "no credentials"
    wrong = TestClient(studio.app, headers={HELPER: "x" * 43})
    assert wrong.post("/api/connected/app/snapshots", json=body()).status_code == 401
    far = TestClient(studio.app, client=("203.0.113.9", 50000), headers={HELPER: studio.app.state.helper_token})
    assert far.post("/api/connected/app/snapshots", json=body()).status_code == 403, "loopback only"
    # The helper token never makes anyone the owner: the owner's own header wins and is checked as usual.
    both = TestClient(studio.app, headers={HELPER: studio.app.state.helper_token, "X-BuildBible-Owner-Token": "bad"})
    assert both.get("/api/connected").status_code == 401
    assert not (studio.companion / "inbox" / "snapshots").exists()


def test_snapshot_files_land_in_the_companion_only(studio):
    before = tree(studio.product)
    r = studio.helper.post("/api/connected/app/snapshots", json=body(target="T1"))
    assert r.status_code == 201, r.text
    snap = r.json()
    folder = studio.companion / "inbox" / "snapshots" / snap["id"]
    assert sorted(p.name for p in folder.iterdir()) == ["original.png", "preview.png", "snapshot.json"]
    assert (folder / "original.png").read_bytes() == png() and (folder / "preview.png").read_bytes() == png(color=(0, 0, 255))
    meta = json.loads((folder / "snapshot.json").read_text(encoding="utf-8"))
    assert meta["shapes"][0] == {"type": "rect", "x": 1, "y": 1, "w": 3, "h": 2, "label": "рамка"}
    assert meta["context"]["adapters"]["browser"]["url"] == "https://site/page"
    assert (meta["note"], meta["target"], meta["private"], meta["size"]) == ("тут съехал размер", "T1", False, {"w": 6, "h": 4})
    assert tree(studio.product) == before, "the product is never written to"
    assert not list((studio.companion / "inbox" / "snapshots").glob(".*.tmp")), "no half-written folder is left"


def test_without_a_preview_the_original_stands_in(studio):
    data = body()
    del data["preview_png"]
    snap = studio.helper.post("/api/connected/app/snapshots", json=data).json()
    folder = studio.companion / "inbox" / "snapshots" / snap["id"]
    assert (folder / "preview.png").read_bytes() == (folder / "original.png").read_bytes()


@pytest.mark.parametrize("change", [
    {"original_png": b64(b"GIF89a" + b"\x00" * 40)},                                   # not a PNG
    {"original_png": b64(b"<svg onload=alert(1)>" + b"\x00" * 40)},
    {"original_png": "###"},                                                           # not base64
    {"original_png": b64(png(20000, 1))},                                              # too many pixels per side
    {"preview_png": b64(b"nope" * 20)},
    {"note": "  "},
    {"note": "две\nстроки"},
    {"note": "я" * 501},
    {"target": "../x"},
    {"shapes": [{"type": "script", "x": 1}]},
    {"shapes": [{"type": "rect", "x": "1", "y": 1, "w": 1, "h": 1}]},
    {"shapes": [{"type": "text", "x": 1, "y": 1, "text": ""}]},
    {"shapes": [{"type": "rect", "x": 1, "y": 1, "w": 1, "h": 1}] * 201},
    {"context": {"big": "x" * 30000}},
    {"surprise": 1},
])
def test_bad_snapshots_are_refused_and_leave_nothing(studio, change):
    r = studio.helper.post("/api/connected/app/snapshots", json=body(**change))
    assert r.status_code == 422, r.text
    assert not (studio.companion / "inbox" / "snapshots").exists() or not list((studio.companion / "inbox" / "snapshots").iterdir())
    assert not [e for e in ch.read_events(studio.companion) if e["kind"] == "snapshot_added"]


def test_size_limit(studio, monkeypatch):
    from buildbible.onboarding import snapshots
    monkeypatch.setattr(snapshots, "MAX_IMAGE_BYTES", 100)
    r = studio.helper.post("/api/connected/app/snapshots", json=body(original_png=b64(png(40, 40))))
    assert r.status_code == 422
    from buildbible.server import connected_routes
    monkeypatch.setattr(connected_routes, "MAX_SNAPSHOT_BODY", 200)
    assert studio.helper.post("/api/connected/app/snapshots", json=body()).status_code == 413


def test_unknown_project_and_unsafe_ids(studio):
    assert studio.helper.post("/api/connected/missing/snapshots", json=body()).status_code == 404
    assert studio.owner.get("/api/connected/app/snapshots/..%2F..%2Fx/preview.png").status_code == 404
    assert studio.owner.get("/api/connected/app/snapshots/s-12345678/snapshot.py").status_code == 404


def test_snapshot_is_journalled_and_reaches_the_agent_hook(studio):
    snap = studio.helper.post("/api/connected/app/snapshots", json=body(target="T1")).json()
    events = ch.read_events(studio.companion)
    event = next(e for e in events if e["kind"] == "snapshot_added")
    assert (event["by"], event["target"], event["text"]) == ("owner", "T1", "тут съехал размер")
    assert event["snapshot"] == snap["id"] and event["path"] == snap["path"] and "private" not in event
    # The agent: the hook counts it as an owner change, pending_changes shows the text and the file path.
    sessions = {"hook_event_name": "SessionStart", "session_id": "a1"}
    announced = ch.hook(studio.companion, "claude", sessions)["hookSpecificOutput"]["additionalContext"]
    assert "1 неучтённых" in announced and "от владельца 1" in announced
    text = ch.render_changes(ch.pending(studio.companion, "claude"), "claude")
    assert "снимок экрана от владельца" in text and "тут съехал размер" in text
    assert str(studio.companion / "inbox" / "snapshots" / snap["id"]) in text and "preview.png" in text
    # The Studio feed labels the kind in Russian.
    overview = studio.owner.get("/api/connected/app").json()
    assert overview["kind_labels"]["snapshot_added"] == "снимок экрана от владельца"
    assert any(e["kind"] == "snapshot_added" for e in overview["events"])


def test_during_a_session_a_new_snapshot_is_announced(studio):
    start = {"hook_event_name": "SessionStart", "session_id": "a2"}
    ch.hook(studio.companion, "claude", start)
    studio.helper.post("/api/connected/app/snapshots", json=body())
    tool = ch.hook(studio.companion, "claude", {"hook_event_name": "PostToolUse", "session_id": "a2"})
    assert "от владельца 1" in tool["hookSpecificOutput"]["additionalContext"]


def test_private_snapshot_is_the_owners_alone(studio):
    snap = studio.helper.post("/api/connected/app/snapshots", json=body(private=True)).json()
    event = next(e for e in ch.read_events(studio.companion) if e["kind"] == "snapshot_added")
    assert event["private"] is True
    assert ch.pending(studio.companion, "claude") == []
    # a fresh agent is greeted in a quiet project as well, but nothing in the greeting tells of the private picture
    told = ch.hook(studio.companion, "claude", {"hook_event_name": "SessionStart", "session_id": "p"})["hookSpecificOutput"]["additionalContext"]
    assert told.endswith("No pending changes.") and not any(word in told for word in (snap["id"], event["id"], event["text"], "snapshot"))
    listed = studio.owner.get("/api/connected/app/snapshots").json()
    assert [s["id"] for s in listed] == [snap["id"]] and listed[0]["private"] is True, "the owner still sees it"


def test_snapshot_event_cannot_be_forged_through_the_events_route(studio):
    r = studio.owner.post("/api/connected/app/events", json={"kind": "snapshot_added", "text": "x", "target": "T1"})
    assert r.status_code == 422


def test_owner_lists_and_opens_files(studio):
    first = studio.helper.post("/api/connected/app/snapshots", json=body()).json()
    second = studio.helper.post("/api/connected/app/snapshots", json=body(note="второй")).json()
    listed = studio.owner.get("/api/connected/app/snapshots").json()
    assert [s["id"] for s in listed] == [second["id"], first["id"]], "newest first"
    got = studio.owner.get(f"/api/connected/app/snapshots/{first['id']}/preview.png")
    assert got.status_code == 200 and got.headers["content-type"] == "image/png" and got.content == png(color=(0, 0, 255))
    assert studio.owner.get(f"/api/connected/app/snapshots/{first['id']}/snapshot.json").json()["note"] == "тут съехал размер"
    assert TestClient(studio.app).get(f"/api/connected/app/snapshots/{first['id']}/preview.png").status_code == 401


# --------------------------------------------------------------------------- helper logic (no display)

def test_drag_and_clamp_math():
    assert geometry.normalize_drag((50, 40), (10, 90)) == (10, 40, 40, 50), "any direction"
    assert geometry.clamp_rect((-10, -10, 50, 50), (0, 0, 100, 100)) == (0, 0, 40, 40)
    assert geometry.clamp_rect((200, 0, 10, 10), (0, 0, 100, 100))[2] == 0
    assert not geometry.is_region((0, 0, 3, 100)) and geometry.is_region((0, 0, 4, 4))


def test_negative_origin_and_mixed_scale_monitors():
    left = geometry.Monitor(2, -1920, -200, 1920, 1080, 1.0)
    main = geometry.Monitor(1, 0, 0, 2560, 1440, 1.5, primary=True)
    monitors = [main, left]
    desktop = geometry.union(m.rect for m in monitors)
    assert desktop == (-1920, -200, 4480, 1640)
    region = (-100, 50, 400, 300)  # straddles the seam, most of it on the main monitor
    assert geometry.monitor_for_rect(monitors, region) is main
    assert geometry.monitor_for_rect(monitors, (-1500, 0, 200, 200)) is left
    assert geometry.to_image(region, desktop[:2]) == (1820, 250, 400, 300), "pixels of the whole-desktop picture"
    assert geometry.monitor_at(monitors, (-1, 0)) is left and geometry.monitor_at(monitors, (0, 0)) is main
    assert geometry.monitor_at(monitors, (9999, 0)) is None


def test_window_under_the_pointer_uses_z_order():
    windows = [{"title": "top", "rect": (100, 100, 200, 200)}, {"title": "below", "rect": (0, 0, 1000, 1000)}]
    assert geometry.window_at(windows, (150, 150))["title"] == "top"
    assert geometry.window_at(windows, (500, 500))["title"] == "below"
    assert geometry.window_at(windows, (2000, 5)) is None


def test_editor_scale_keeps_markup_in_picture_pixels():
    scale = geometry.fit_scale((2400, 1200), (1200, 600))
    assert scale == 0.5
    assert geometry.display_to_image((300, 100), scale) == (600, 200)
    assert geometry.fit_scale((400, 300), (1200, 600)) == 1.0
    assert geometry.shape_from_drag("rect", (50, 60), (10, 20)) == {"type": "rect", "x": 10, "y": 20, "w": 40, "h": 40}
    assert geometry.shape_from_drag("arrow", (0, 0), (30, 40)) == {"type": "arrow", "x1": 0, "y1": 0, "x2": 30, "y2": 40}
    assert geometry.shape_from_drag("rect", (5, 5), (6, 6)) is None, "a click is not a shape"


def test_hotkey_parsing():
    assert hotkey.parse_hotkey("Ctrl+Shift+S") == (hotkey.MOD_CONTROL | hotkey.MOD_SHIFT, ord("S"))
    assert hotkey.parse_hotkey("alt+f9") == (hotkey.MOD_ALT, 0x78)
    assert hotkey.parse_hotkey("Ctrl+Win+Print")[1] == 0x2C
    for bad in ("S", "Ctrl+", "Hyper+S", "Ctrl+Shift+ёё", ""):
        with pytest.raises(ValueError):
            hotkey.parse_hotkey(bad)


def test_context_with_injected_providers_and_adapters_as_data(tmp_path):
    adapters = snip_context.load_adapters(tmp_path)
    assert {a["id"] for a in adapters} >= {"browser"}, "adapters come from catalog/snip_adapters.json"
    window = {"hwnd": 77, "process": "Browser.EXE", "exe": "C:/x/browser.exe", "title": "Страница", "rect": (0, 0, 800, 600)}
    seen = []

    def reader(hwnd):
        seen.append(hwnd)
        return "https://site/page"

    cap = snip_context.ContextCapture(lambda: window, lambda: [], [{"id": "browser", "processes": ["browser.exe"],
                                      "method": "address_bar", "field": "url"}], reader,
                                      now=lambda: __import__("datetime").datetime(2026, 10, 29, 12, 0))
    ctx = cap.finish((10, 20, 300, 200), {"index": 2, "scale": 1.5})
    assert seen == [77]
    assert ctx["process"] == "Browser.EXE" and ctx["title"] == "Страница" and ctx["window"] == {"x": 0, "y": 0, "w": 800, "h": 600}
    assert ctx["adapters"] == {"browser": {"url": "https://site/page"}}
    assert ctx["region"] == {"x": 10, "y": 20, "w": 300, "h": 200} and ctx["monitor"] == 2 and ctx["scale"] == 1.5 and ctx["at"]
    # Address not readable: the title is the fallback, not an error.
    cap = snip_context.ContextCapture(lambda: window, None, [{"id": "browser", "processes": ["browser.exe"],
                                      "method": "address_bar"}], lambda h: None)
    assert cap.finish()["adapters"] == {"browser": {"title": "Страница"}}
    # No adapter for the process, or a failing provider: general context only.
    plain = snip_context.ContextCapture(lambda: {"process": "other.exe", "title": "t"}, None, adapters, lambda h: "x")
    assert "adapters" not in plain.finish()
    def boom():
        raise OSError("no window")
    assert snip_context.ContextCapture(boom, None, adapters).finish()["at"]


def test_title_regex_adapter_and_switching_adapters_off(tmp_path):
    adapters = snip_context.load_adapters(tmp_path)
    editor = snip_context.adapter_for(adapters, "CODE.exe")
    got = snip_context.adapter_context(editor, {"title": "server.py - BuildBible - Visual Studio Code"})
    assert got == {"file": "server.py", "project": "BuildBible"}
    (tmp_path / "snip_adapters.json").write_text(json.dumps({"adapters": [{"id": "editor", "enabled": False}]}), encoding="utf-8")
    assert snip_context.adapter_for(snip_context.load_adapters(tmp_path), "code.exe") is None, "the owner can switch one off"
    (tmp_path / "snip_adapters.json").write_text("{broken", encoding="utf-8")
    assert snip_context.load_adapters(tmp_path), "a broken file never blocks the shot"


def test_url_normalizing():
    assert snip_context.normalize_url("example.com/a?b=1") == "https://example.com/a?b=1"
    assert snip_context.normalize_url("localhost:8790/x") == "http://localhost:8790/x"
    assert snip_context.normalize_url("https://a.b/c") == "https://a.b/c"
    assert snip_context.normalize_url("search for cats") is None and snip_context.normalize_url("") is None


def test_payload_and_markup_rendering():
    from PIL import Image
    shapes = [{"type": "rect", "x": 10, "y": 10, "w": 40, "h": 30}, {"type": "arrow", "x1": 90, "y1": 90, "x2": 60, "y2": 50},
              {"type": "marker", "x": 0, "y": 60, "w": 50, "h": 20}, {"type": "text", "x": 5, "y": 80, "text": "тут"}]
    image = Image.new("RGB", (100, 100), (255, 255, 255))
    flat = render.flatten(image, shapes)
    assert flat.size == (100, 100) and flat.getpixel((10, 20)) == render.COLOR, "frame edge drawn"
    assert flat.getpixel((20, 70)) != (255, 255, 255), "marker tints"
    assert image.getpixel((10, 20)) == (255, 255, 255), "the original is untouched"
    original, preview = render.png_bytes(image), render.png_bytes(flat)
    payload = snip_client.build_payload(note=" что это ", original_png=original, preview_png=preview, shapes=shapes,
                                        context={"process": "a.exe"}, target=" T1 ", private=True, at="2026-10-29T10:00:00")
    assert payload["note"] == "что это" and payload["target"] == "T1" and payload["private"] is True
    assert base64.b64decode(payload["original_png"]) == original and base64.b64decode(payload["preview_png"]) == preview
    assert "preview_png" not in snip_client.build_payload(note="x", original_png=original, preview_png=original,
                                                          shapes=[], context={})
    from buildbible.onboarding.snapshots import clean_shapes
    assert clean_shapes(shapes), "what the helper draws is what the server accepts"


def test_the_helper_posts_to_loopback_only():
    with pytest.raises(ValueError):
        snip_client.check_loopback("http://example.com:8790")
    with pytest.raises(ValueError):
        snip_client.check_loopback("https://127.0.0.1:8790")
    assert snip_client.check_loopback("http://127.0.0.1:8790/") == "http://127.0.0.1:8790"


def test_outbox_keeps_snapshots_while_the_studio_is_away(tmp_path):
    snip_client.save_outbox(tmp_path, "app", {"note": "a"})
    snip_client.save_outbox(tmp_path, "app", {"note": "b"})
    sent = []

    def away(project, payload):
        raise snip_client.StudioUnavailable("down")

    assert snip_client.flush_outbox(tmp_path, away) == 0 and len(list((tmp_path / "snip_outbox").glob("*.json"))) == 2
    assert snip_client.flush_outbox(tmp_path, lambda p, d: sent.append((p, d["note"]))) == 2
    assert sent == [("app", "a"), ("app", "b")] and not list((tmp_path / "snip_outbox").glob("*.json"))
    snip_client.save_outbox(tmp_path, "app", {"note": "bad"})

    def refuse(project, payload):
        raise snip_client.StudioRefused(422, "no")

    snip_client.flush_outbox(tmp_path, refuse)
    assert list((tmp_path / "snip_outbox").glob("*.rejected")), "a refused item is set aside, not retried forever"


def test_snapshots_made_within_one_tick_of_the_clock_keep_their_order(tmp_path, monkeypatch):
    class Still(snip_client.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 31, 12, tzinfo=tz)

    monkeypatch.setattr(snip_client, "datetime", Still)
    for n in range(12):
        snip_client.save_outbox(tmp_path, "app", {"note": n})
    sent = []
    snip_client.flush_outbox(tmp_path, lambda p, d: sent.append(d["note"]))
    assert sent == list(range(12))


def test_helper_end_to_end_against_a_live_studio(tmp_path):
    """The helper's own HTTP client against a real server on loopback (no display needed)."""
    import threading
    import time

    import uvicorn

    product = tmp_path / "app"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    companion = owner_client(app).post("/api/connected", json={"product": str(product)}).json()["companion"]
    import socket
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        url = f"http://127.0.0.1:{port}"
        token = snip_client.read_token(tmp_path / "state")
        assert token and snip_client.list_projects(url, token) == [{"id": "app", "name": "app"}]
        payload = snip_client.build_payload(note="живой", original_png=png(), preview_png=None, shapes=[], context={})
        saved = snip_client.post_snapshot(url, token, "app", payload)
        assert (tmp_path / "state").exists() and saved["note"] == "живой"
        with pytest.raises(snip_client.StudioRefused) as refused:
            snip_client.post_snapshot(url, "wrong-token", "app", payload)
        assert refused.value.status == 401
        assert [e["kind"] for e in ch.read_events(__import__("pathlib").Path(companion))] == ["snapshot_added"]
    finally:
        server.should_exit = True
        thread.join(5)


def test_a_refusal_is_told_even_when_the_studio_hangs_up_before_the_body_is_sent():
    """A stale token used to look like «the Studio is not running»: the snapshot then waited in the outbox for ever."""
    import socket
    import struct
    import threading
    seen, answer = [], b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"

    def studio(listening, status):
        for _ in range(2):
            conn, _addr = listening.accept()
            head = b""
            while b"\r\n\r\n" not in head:
                head += conn.recv(1)
            seen.append(head.split(b" ", 1)[0].decode())
            if seen[-1] == "POST":  # hangs up at once, the body unread
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if __import__("os").name == "nt" else "ii", 1, 0))
            else:
                conn.sendall(status)
            conn.close()

    def ask(status):
        seen.clear()
        with socket.create_server(("127.0.0.1", 0)) as listening:
            thread = threading.Thread(target=studio, args=(listening, status), daemon=True)
            thread.start()
            try:
                snip_client.post_snapshot(f"http://127.0.0.1:{listening.getsockname()[1]}", "stale", "app", {"original_png": "A" * 8_000_000})
            finally:
                thread.join(10)
                assert seen == ["POST", "GET"]

    with pytest.raises(snip_client.StudioRefused) as refused:
        ask(answer)
    assert refused.value.status == 401
    with pytest.raises(snip_client.StudioUnavailable):  # it knows the token, so the line itself broke: the snapshot is kept
        ask(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n[]")


# --------------------------------------------------------------------------- the Studio button

def test_trigger_is_owner_only_and_needs_a_running_helper(studio):
    plain = TestClient(studio.app)
    assert plain.post("/api/snip/trigger", json={}).status_code == 401
    assert plain.post("/api/snip/start").status_code == 401
    for path in ("/api/snip/trigger", "/api/snip/start"):  # the helper token only fetches
        assert studio.helper.post(path, json={}).status_code == 403, path
    fresh = create_app(db_path=studio.state / "bb.db")  # nobody has polled yet
    assert owner_client(fresh).post("/api/snip/trigger", json={}).status_code == 409


def test_pending_trigger_is_handed_to_the_helper_once(studio):
    get = studio.helper.get
    assert get("/api/snip/next").json() == {"trigger": None}, "polling marks the helper alive"
    assert studio.owner.post("/api/snip/trigger", json={"project_id": "app"}).status_code == 202
    assert get("/api/snip/next").json() == {"trigger": {"project_id": "app"}}
    assert get("/api/snip/next").json() == {"trigger": None}, "handed over once"
    studio.owner.post("/api/snip/trigger", json={"project_id": "no-such-project"})
    assert get("/api/snip/next").json() == {"trigger": {"project_id": None}}, "an unknown project is dropped"
    assert studio.owner.post("/api/snip/trigger", json={"project_id": "app", "x": 1}).status_code == 422
    far = TestClient(studio.app, client=("203.0.113.9", 1), headers={HELPER: studio.app.state.helper_token})
    assert far.get("/api/snip/next").status_code == 403
    assert TestClient(studio.app).get("/api/snip/next").status_code == 401


def test_start_spawns_the_helper_once_with_fixed_arguments(studio, monkeypatch):
    import subprocess
    import sys
    calls = []

    class Fake:
        def poll(self):
            return None

    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: (calls.append(args) if "buildbible.snip" in args else None) or Fake())
    fresh = create_app(db_path=studio.state / "bb.db")
    owner = owner_client(fresh)
    first, again = owner.post("/api/snip/start").json(), owner.post("/api/snip/start").json()
    assert first["started"] is True and again["started"] is False, "once, not once per click"
    assert len(calls) == 1 and calls[0][:3] == [sys.executable, "-m", "buildbible.snip"]
    assert calls[0][3] == "--url" and calls[0][5] == "--state-dir"
    helper = TestClient(fresh, headers={HELPER: fresh.state.helper_token})
    helper.get("/api/snip/next")  # the helper is up
    assert owner.post("/api/snip/start").json() == {"started": False, "running": True}


def test_default_hotkey_is_not_save_as():
    assert hotkey.DEFAULT_HOTKEY == "Ctrl+Alt+S"
    assert hotkey.parse_hotkey(hotkey.DEFAULT_HOTKEY) == (hotkey.MOD_CONTROL | hotkey.MOD_ALT, ord("S"))


def test_studio_page_has_the_snapshot_button():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"
    page = (web / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-snip"' in page and "snip-button.js" in page
    assert "/api/snip/trigger" in (web / "snip-button.js").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- a picture taken in the page (V-190)

def test_a_big_snapshot_comes_in_pieces_in_any_order_and_once(studio):
    whole = json.dumps(body(note="по частям 🙂"), ensure_ascii=False).encode("utf-8")
    size, upload, url = len(whole) // 3 + 1, "ab" * 12, "/api/connected/app/snapshots"
    pieces = [whole[i:i + size] for i in range(0, len(whole), size)]

    def put(part):
        return studio.owner.post(url, params={"upload": upload, "part": part, "of": 3}, content=pieces[part])

    assert [put(2).status_code, put(0).status_code, put(0).status_code] == [202, 202, 202], "a piece may come twice"
    assert not (studio.companion / "inbox" / "snapshots").exists(), "nothing is kept before the last piece"
    made = put(1)
    assert made.status_code == 201 and made.json()["note"] == "по частям 🙂"
    assert put(1).json()["id"] == made.json()["id"], "the answer was lost and the piece came again: the same snapshot"
    assert len(list((studio.companion / "inbox" / "snapshots").iterdir())) == 1
    folder = studio.companion / "inbox" / "snapshots" / made.json()["id"]
    assert (folder / "original.png").read_bytes() == png()


@pytest.mark.parametrize("query, code", [
    ({"upload": "../../x", "part": 0, "of": 2}, 422), ({"upload": "cd" * 12, "part": 5, "of": 2}, 413), ({"upload": "cd" * 12, "part": 0, "of": 100000}, 422),
])
def test_pieces_that_do_not_fit_are_refused(studio, query, code):
    assert studio.owner.post("/api/connected/app/snapshots", params=query, content=b"{}").status_code == code
    assert not (studio.companion / "inbox" / "snapshots").exists()


def test_pieces_are_bounded_and_forgotten():
    from buildbible.server.upload_parts import KEEP_SECONDS, OPEN_AT_ONCE, Pieces
    now = [0.0]
    pieces = Pieces(10, clock=lambda: now[0])
    with pytest.raises(ValueError):
        pieces.add("big", 0, 3, b"x" * 11)
    assert pieces.add("a", 0, 2, b"12") is None
    now[0] += KEEP_SECONDS + 1
    assert pieces.add("a", 1, 2, b"34") is None, "the first piece is forgotten by now"
    for i in range(OPEN_AT_ONCE):
        now[0] += 1
        assert pieces.add(f"n{i}", 0, 2, b"1") is None
    assert pieces.add("a", 0, 2, b"12") is None, "the longest silent upload gave its place"
    assert pieces.add("a", 1, 2, b"34") == b"1234"


def test_one_that_comes_again_while_the_first_is_being_saved_waits_for_it(studio, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from buildbible.server import connected_routes
    began, go = threading.Event(), threading.Event()
    save = connected_routes.snaps.add_snapshot

    def slow(*args, **more):
        began.set()
        assert go.wait(20)
        return save(*args, **more)

    monkeypatch.setattr(connected_routes.snaps, "add_snapshot", slow)
    send = lambda: studio.owner.post("/api/connected/app/snapshots", params={"upload": "ef" * 12}, json=body())  # noqa: E731
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(send)
        assert began.wait(20)
        second = pool.submit(send)
        time.sleep(.3)
        assert not second.done()
        go.set()
        answers = [first.result(30), second.result(30)]
    assert [a.status_code for a in answers] == [201, 201] and answers[0].json()["id"] == answers[1].json()["id"]
    assert len(list((studio.companion / "inbox" / "snapshots").iterdir())) == 1


def test_one_the_journal_did_not_take_leaves_no_folder_and_may_come_again(studio, monkeypatch):
    from buildbible.onboarding import snapshots
    record, busy = snapshots._record, [True]

    def locked(*args, **more):
        if busy:
            busy.pop()
            raise TimeoutError("journal is locked")
        return record(*args, **more)

    monkeypatch.setattr(snapshots, "_record", locked)
    kept = studio.companion / "inbox" / "snapshots"
    with pytest.raises(TimeoutError):
        studio.owner.post("/api/connected/app/snapshots", params={"upload": "0a" * 12}, json=body())
    assert not list(kept.iterdir())
    assert studio.owner.post("/api/connected/app/snapshots", params={"upload": "0a" * 12}, json=body()).status_code == 201
    assert len(list(kept.iterdir())) == 1


def test_the_project_this_studio_runs_from_is_named(studio, monkeypatch):
    from buildbible.server import connected_routes
    monkeypatch.setattr(connected_routes, "__file__", str(studio.product / "src" / "routes.py"))
    assert studio.owner.get("/api/snip/projects").json() == [{"id": "app", "name": "app", "own": True}]


def test_from_outside_a_snapshot_is_sent_and_the_helper_stays_on_the_pc():
    from buildbible.server.public_policy import owner_route, pc_owner_route
    sent = "/api/connected/app/snapshots"
    assert pc_owner_route("POST", sent) and pc_owner_route("GET", "/api/snip/projects")
    assert not owner_route("POST", sent) and not owner_route("GET", "/api/snip/projects"), "only with the PC on"
    for method, path in (("POST", "/api/snip/start"), ("POST", "/api/snip/trigger"), ("GET", "/api/snip/next"), ("DELETE", sent), ("POST", sent + "/x")):
        assert not pc_owner_route(method, path), path
