"""V-111, part 1: browser notifications. What is new in «Ждут меня» reaches the owner's devices once, encrypted for
the browser (RFC 8291) and signed by the Studio (RFC 8292); nothing is sent before the owner turns them on."""
import base64
import json
import os
import re
import time
from datetime import timedelta
from pathlib import Path

import http_ece
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.testclient import TestClient

from buildbible.onboarding import push
from buildbible.server.app import create_app
from conftest import owner_client

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://push.example.net/send/abc123"


def _b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Browser:
    """The receiving side of a subscription: its keys decrypt what the Studio sent."""

    def __init__(self, endpoint=ENDPOINT):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = os.urandom(16)
        self.endpoint = endpoint

    def subscription(self, **extra):
        public = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                    serialization.PublicFormat.UncompressedPoint)
        return {"endpoint": self.endpoint, "expirationTime": None,
                "keys": {"p256dh": _b64(public), "auth": _b64(self.auth)}, **extra}

    def read(self, body):
        return json.loads(http_ece.decrypt(body, private_key=self.key, auth_secret=self.auth, version="aes128gcm"))


@pytest.fixture(autouse=True)
def public_names(monkeypatch):
    """Every name of a push service leads into the internet unless a test says otherwise (no DNS in tests)."""
    monkeypatch.setattr(push, "_addresses", lambda host: ["93.184.215.14"])


@pytest.fixture
def outbox(monkeypatch):
    """The push service: what was posted, and the status it answers with."""
    box = {"sent": [], "status": 201}

    def post(url, body, headers, address):
        assert address == "93.184.215.14", "sent to the checked address, not resolved again"
        status = box["status"](len(box["sent"])) if callable(box["status"]) else box["status"]
        box["sent"].append((url, body, headers))
        return status, ""

    monkeypatch.setattr(push, "_post", post)
    return box


def _vapid_claims(headers, public_key_b64):
    """Check the signature as a push service does and return the signed claims."""
    m = re.fullmatch(r"vapid t=([\w-]+\.[\w-]+\.[\w-]+),k=([\w-]+)", headers["Authorization"])
    assert m, headers["Authorization"]
    token, k = m.groups()
    assert k == public_key_b64
    head, claims, sig = token.split(".")
    raw = _unb64(sig)
    key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(k))
    key.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
               f"{head}.{claims}".encode("ascii"), ec.ECDSA(hashes.SHA256()))
    assert json.loads(_unb64(head))["alg"] == "ES256"
    return json.loads(_unb64(claims))


def _rows(*items, pid="demo", name="Демо"):
    return [{"id": pid, "name": name, "items": list(items)}]


def test_a_new_item_reaches_the_device_once_encrypted_and_signed(tmp_path, outbox):
    state = tmp_path / "state"
    phone = Browser()
    device = push.subscribe(state, endpoint=phone.endpoint, label="Телефон", origin="https://bb.example.net",
                            **{k: v for k, v in phone.subscription()["keys"].items()})
    assert device["id"].startswith("d-") and device["label"] == "Телефон"
    done = {"kind": "run_done", "target": "r-1", "text": "Готово: тесты зелёные", "title": "Починить вход",
            "at": "2026-12-17T10:00:00+00:00"}
    waiting = [{"kind": "question", "target": "owner-question-1", "text": "Где очередь?"}]

    assert push.tick(state, lambda: _rows(*waiting)) == [], "what already waits when turned on is not news"
    assert outbox["sent"] == []

    report = push.tick(state, lambda: _rows(*waiting, done))
    assert [r["ok"] for r in report] == [True]
    (url, body, headers), = outbox["sent"]
    assert url == ENDPOINT and headers["Content-Encoding"] == "aes128gcm" and int(headers["TTL"]) > 0
    message = phone.read(body)
    assert message["title"] == "Демо: агент закончил и написал вам"
    assert message["body"] == "Починить вход. Готово: тесты зелёные"
    assert message["url"] == "/?view=attention&wait=demo%7Crun_done%7Cr-1"
    assert message["tag"] == "demo|run_done|r-1", "the same key as the screen picks the item by"
    claims = _vapid_claims(headers, push.public_key(state))
    assert claims["aud"] == "https://push.example.net" and claims["sub"] == "https://bb.example.net"
    assert time.time() < claims["exp"] <= time.time() + 24 * 3600

    assert push.tick(state, lambda: _rows(*waiting, done)) == [] and len(outbox["sent"]) == 1, "told once"
    again = {**done, "at": "2026-12-17T11:00:00+00:00"}
    push.tick(state, lambda: _rows(*waiting, again))
    assert len(outbox["sent"]) == 2, "a conversation that ended again is news again"
    assert push.devices(state)[0]["last_ok"], "the screen sees that it reached the device"
    stored = json.loads((state / "push" / "sent.json").read_text(encoding="utf-8"))
    assert "Готово" not in json.dumps(stored, ensure_ascii=False), "only the keys of told items are kept"


def test_nothing_is_sent_about_a_conversation_the_owner_turned_quiet(tmp_path, outbox):
    state = tmp_path / "state"
    phone = Browser()
    push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    push.tick(state, lambda: [])
    quiet = {"kind": "run_done", "target": "r-1", "text": "готово", "at": "x", "quiet": True}
    asks = {"kind": "agent_question", "target": "q-1", "text": "Какой цвет?", "run": "r-1", "quiet": True}
    push.tick(state, lambda: _rows(quiet, asks))
    assert outbox["sent"] == []
    push.tick(state, lambda: _rows({**quiet, "quiet": False}))
    assert outbox["sent"] == [], "turned on again from inside the conversation: the owner knows about it"
    push.tick(state, lambda: _rows({**quiet, "quiet": False, "at": "y"}))
    assert len(outbox["sent"]) == 1, "the next end of it is news"


def test_many_new_items_come_as_one_summary(tmp_path, outbox):
    state = tmp_path / "state"
    phone = Browser()
    push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    push.tick(state, lambda: [])
    news = _rows(*({"kind": "acceptance", "target": f"T{n}", "text": "сделано", "at": "x"} for n in range(3)))
    news += _rows({"kind": "agent_question", "target": "q-1", "text": "Какой цвет?"}, pid="other", name="Второй")
    push.tick(state, lambda: news)
    (_, body, _), = outbox["sent"]
    message = phone.read(body)
    assert message["title"] == "Ждут меня: новых 4"
    assert message["body"] == "Демо — 3; Второй — 1" and message["url"] == "/?view=attention"


def test_a_dropped_subscription_is_forgotten_and_a_failure_is_shown(tmp_path, outbox):
    state = tmp_path / "state"
    phone, laptop = Browser(), Browser("https://push.example.org/x/1")
    first = push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    second = push.subscribe(state, endpoint=laptop.endpoint, **laptop.subscription()["keys"])
    outbox["status"] = 500
    report = push.notify(state, [{"title": "t", "body": "b"}])
    assert [r["ok"] for r in report] == [False, False]
    assert all("500" in d["last_error"] for d in push.devices(state))
    outbox["status"] = 410
    push.notify(state, [{"title": "t", "body": "b"}], only=first["id"])
    assert [d["id"] for d in push.devices(state)] == [second["id"]], "the browser dropped it: forgotten"
    again = push.subscribe(state, endpoint=laptop.endpoint, **laptop.subscription()["keys"])
    assert again["id"] == second["id"] and len(push.devices(state)) == 1, "the same browser again is the same device"


@pytest.mark.parametrize("endpoint", [
    "http://push.example.net/x", "https://127.0.0.1/x", "https://[::1]/x", "https://localhost/x",
    "https://printer.local/x", "https://push.example.net:8443/x", "https://user:pw@push.example.net/x",
    "https://intranet/x", "ftp://push.example.net/x", "https://push.example.net/" + "a" * 2100,
])
def test_only_a_public_push_service_is_accepted(tmp_path, endpoint):
    with pytest.raises(ValueError):
        push.check_endpoint(endpoint)


def test_a_public_name_that_leads_into_the_home_network_is_refused(tmp_path, monkeypatch, outbox):
    state = tmp_path / "state"
    phone = Browser()
    device = push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    for inside in (["192.168.0.5"], ["127.0.0.1"], ["93.184.215.14", "10.1.2.3"], ["::ffff:192.168.1.1"], ["fe80::1"],
                   ["100.64.0.7"], ["0.0.0.0"], ["fd12:3456::1"], ["::1"], ["169.254.169.254"]):
        monkeypatch.setattr(push, "_addresses", lambda host, inside=inside: inside)
        with pytest.raises(ValueError):
            push.check_endpoint(ENDPOINT)
    report = push.notify(state, [{"title": "t", "body": "b"}])
    assert outbox["sent"] == [] and not report[0]["ok"], "checked again at sending: the name may point home by now"
    assert push.devices(state)[0]["id"] == device["id"]


def test_what_did_not_reach_any_device_is_sent_again_and_what_came_back_is_news(tmp_path, monkeypatch, outbox):
    state = tmp_path / "state"
    phone = Browser()
    push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    push.tick(state, lambda: [])
    paused = {"kind": "duty_paused", "target": "duty", "text": "лимит запусков"}
    outbox["status"] = 503
    report = push.tick(state, lambda: _rows(paused))
    assert report and not report[0]["ok"] and "503" in report[0]["detail"]
    outbox["status"] = 201
    push.tick(state, lambda: _rows(paused))
    assert len(outbox["sent"]) == 2 and phone.read(outbox["sent"][-1][1])["title"] == "Демо: дежурный агент остановлен"
    push.tick(state, lambda: _rows(paused))
    assert len(outbox["sent"]) == 2, "delivered once, not again"
    push.tick(state, lambda: _rows({**paused, "at": "2026-12-25T01:00:00+00:00"}))
    assert len(outbox["sent"]) == 2, "its time became known or moved: the same pause is no news"

    push.tick(state, lambda: [])
    push.tick(state, lambda: _rows(paused))
    assert len(outbox["sent"]) == 2, "a short absence (a project read badly once) is no news"
    monkeypatch.setattr(push, "GONE_GRACE", timedelta(seconds=-5))
    push.tick(state, lambda: [])
    push.tick(state, lambda: _rows(paused))
    assert len(outbox["sent"]) == 3, "paused again later: news again"

    outbox["status"] = 403
    report = push.notify(state, [{"title": "t", "body": "b"}])
    assert "включите заново" in report[0]["detail"], "a subscription for an old key of the Studio says what to do"


def test_a_name_that_is_not_found_is_refused_now_and_tried_again_later(tmp_path, monkeypatch, outbox):
    def nowhere(host):
        raise OSError("no network")
    state = tmp_path / "state"
    phone = Browser()
    monkeypatch.setattr(push, "_addresses", nowhere)
    with pytest.raises(ValueError, match="не находится"):
        push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    monkeypatch.setattr(push, "_addresses", lambda host: ["93.184.215.14"])
    push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    push.tick(state, lambda: [])
    item = {"kind": "question", "target": "owner-question-1", "text": "Где очередь?"}
    monkeypatch.setattr(push, "_addresses", nowhere)
    report = push.tick(state, lambda: _rows(item))
    assert outbox["sent"] == [] and "не находится" in report[0]["detail"]
    monkeypatch.setattr(push, "_addresses", lambda host: ["93.184.215.14"])
    push.tick(state, lambda: _rows(item))
    assert len(outbox["sent"]) == 1, "the network is back: the item is told"


def test_only_what_failed_is_sent_again(tmp_path, outbox):
    state = tmp_path / "state"
    phone = Browser()
    push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    push.tick(state, lambda: [])
    items = [{"kind": "acceptance", "target": f"T{n}", "text": f"сделано {n}", "at": "x"} for n in range(3)]
    outbox["status"] = lambda n: 429 if n == 1 else 201  # the service refuses the second message only
    push.tick(state, lambda: _rows(*items))
    assert [phone.read(b)["body"] for _, b, _ in outbox["sent"]] == ["сделано 0", "сделано 1", "сделано 2"]
    outbox["status"] = 201
    push.tick(state, lambda: _rows(*items))
    assert [phone.read(b)["body"] for _, b, _ in outbox["sent"][3:]] == ["сделано 1"]


def test_turned_on_again_what_waits_then_is_not_news(tmp_path, monkeypatch, outbox):
    state = tmp_path / "state"
    phone = Browser()
    first = push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    push.tick(state, lambda: [])
    old = {"kind": "question", "target": "owner-question-1", "text": "Где очередь?"}
    push.unsubscribe(state, first["id"])
    push.tick(state, lambda: _rows(old))  # nobody to tell: nothing happens
    push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
    push.remember_now(state, lambda: _rows(old))
    new = {"kind": "agent_question", "target": "q-1", "text": "Какой цвет?"}
    push.tick(state, lambda: _rows(old, new))
    assert [phone.read(b)["body"] for _, b, _ in outbox["sent"]] == ["Какой цвет?"]

    # Turned on anew while a round is collecting the list: that round does not overwrite the fresh start.
    third = {"kind": "agent_question", "target": "q-2", "text": "А размер?"}
    def collecting():
        push.unsubscribe(state, push.devices(state)[0]["id"])
        push.subscribe(state, endpoint=phone.endpoint, **phone.subscription()["keys"])
        return _rows(old, new)
    push.tick(state, collecting)
    assert not (state / "push" / "sent.json").exists(), "the next round starts from what waits then"
    push.tick(state, lambda: _rows(old, new, third))
    assert len(outbox["sent"]) == 1, "what waited when turned on anew is not news"


def test_the_owner_turns_notifications_on_tests_and_turns_them_off(tmp_path, outbox):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    assert TestClient(app).get("/api/push").status_code == 401
    assert TestClient(app).post("/api/push/devices", json=Browser().subscription()).status_code == 401

    state = client.get("/api/push").json()
    assert state["available"] and len(_unb64(state["key"])) == 65 and state["devices"] == []
    phone = Browser()
    device = client.post("/api/push/devices", json=phone.subscription(label="Телефон", origin="https://bb.example.net"))
    assert device.status_code == 200, device.text
    device = device.json()
    listed = client.get("/api/push").json()
    assert listed["key"] == state["key"], "the Studio keeps its key"
    assert listed["devices"] == [device] and "endpoint" not in json.dumps(listed), "the screen gets no service address"

    test = client.post(f"/api/push/devices/{device['id']}/test").json()
    assert test["ok"] and phone.read(outbox["sent"][-1][1])["title"] == "BuildBible: уведомления работают"

    bad = phone.subscription()
    bad["keys"]["p256dh"] = _b64(b"\x04" + b"1" * 60)
    assert client.post("/api/push/devices", json=bad).status_code == 422
    assert client.post("/api/push/devices", json=Browser("https://10.0.0.5/x").subscription()).status_code == 422
    assert client.post("/api/push/devices", json={"endpoint": ENDPOINT}).status_code == 422
    assert client.post("/api/push/devices/d-000000000000/test").status_code == 404
    assert client.delete("/api/push/devices/../x").status_code in (404, 405)

    assert client.delete(f"/api/push/devices/{device['id']}").json() == {"removed": device["id"]}
    assert client.get("/api/push").json()["devices"] == []
    assert client.delete(f"/api/push/devices/{device['id']}").status_code == 404


def test_the_studio_tells_about_what_waits_in_its_own_projects(tmp_path, outbox):
    """The background round reads the same «Ждут меня» as the screen."""
    product = tmp_path / "quiet"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    pid = client.post("/api/connected", json={"product": str(product)}).json()["project_id"]
    phone = Browser()
    client.post("/api/push/devices", json=phone.subscription())
    notifier = app.state.push_notifier
    push.tick(notifier.state_dir, notifier.waiting)
    client.post(f"/api/connected/{pid}/manual-work", json={"action": "result", "task": "T1", "text": "Сделал руками"})
    push.tick(notifier.state_dir, notifier.waiting)
    messages = [phone.read(body) for _, body, _ in outbox["sent"]]
    assert [m["tag"] for m in messages] == [f"{pid}|acceptance|T1"]
    assert messages[0]["title"].endswith(": сделано, примите или верните") and messages[0]["body"] == "Сделал руками"


def test_the_words_match_the_screen():
    """The kinds of «Ждут меня» and their words are the same in the notification and on the screen."""
    js = (ROOT / "src" / "buildbible" / "web" / "now.js").read_text(encoding="utf-8")
    block = re.search(r"const ASKS = \{(.*?)\n  \};", js, re.S).group(1)
    screen = dict(re.findall(r"(\w+): \{ word: '([^']+)'", block))
    assert screen.pop("job")  # a job that did not finish is shown on the screen, no notification is sent about it
    assert screen == push.KIND_LABEL
