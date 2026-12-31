"""V-112: an order made while the project PC is off waits on the server and runs on the PC exactly once."""
import json

import pytest
from fastapi.testclient import TestClient

from buildbible.server import pc_queue
from buildbible.server.app import create_app
from buildbible.server.household_guest import create_guest_app
from buildbible.server.pc_queue import OrderQueue, deliver
from buildbible.server.public_studio import GATEWAY_KEY, GATEWAY_USER, PublicStudio
from conftest import owner_client

ORIGIN = "https://bb.example.net"
GATE = "a" * 64
OWNER = {GATEWAY_KEY: GATE, GATEWAY_USER: "owner", "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
KEY1 = "order-0000000000000001"
KEY2 = "order-0000000000000002"
TASK = {"kind": "create", "text": "Поправить свет в сцене"}


def _pc(tmp_path):
    """The Studio on the PC with one connected project."""
    product = tmp_path / "app"
    product.mkdir()
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
    client = owner_client(create_app(db_path=tmp_path / "pc" / "bb.db"))
    assert client.post("/api/connected", json={"product": str(product)}).status_code in (200, 201)
    return client


def _creates(client):
    return [e for e in client.get("/api/connected/app").json()["events"] if e["kind"] == "create"]


def _shell(tmp_path, queue):
    """The remote Studio's frontend on the server, as the gateway reaches it while the PC is off."""
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    studio = create_app(db_path=tmp_path / "server" / "bb.db", allowed_hosts=["bb.example.net"])
    guest = create_guest_app(snapshot_root=snapshot, project_id="demo", public_origin=ORIGIN,
                             public_gateway=True, display_name="Demo")
    return TestClient(PublicStudio(studio, guest, origin=ORIGIN, gateway_key=GATE, owner_user="owner",
                                   guest_user="guest", server_shell=True, queue=queue), base_url=ORIGIN)


def _to(client):
    """A sender that hands an order to the PC's Studio the way the relay does: the key in the query."""
    def send(order):
        response = client.post(f"{order['path']}?idem={order['key']}", json=order["body"])
        return response.status_code, response.json()
    return send


def test_the_studio_runs_an_order_with_the_same_key_once(tmp_path):
    pc = _pc(tmp_path)
    first = pc.post(f"/api/connected/app/events?idem={KEY1}", json=TASK)
    again = pc.post("/api/connected/app/events", json=TASK, headers={"Idempotency-Key": KEY1})
    assert first.status_code == again.status_code == 200
    assert again.json() == first.json() and again.headers["idempotent-replayed"] == "true"
    assert len(_creates(pc)) == 1, "a resent order does not make a second task"
    other = pc.post(f"/api/connected/app/events?idem={KEY1}", json={**TASK, "text": "Другое"})
    assert other.status_code == 422 and "занят" in other.json()["detail"]
    assert pc.post("/api/connected/app/events?idem=short", json=TASK).status_code == 422
    # Without a key nothing changes: two clicks are two tasks, as before.
    pc.post("/api/connected/app/events", json=TASK)
    assert len(_creates(pc)) == 2
    # A refused order is not kept: sent again once the reason is gone, it runs.
    refused = pc.post(f"/api/connected/app/events?idem={KEY2}", json={"kind": "delete-all", "text": "x"})
    assert refused.status_code == 422
    assert pc.post(f"/api/connected/app/events?idem={KEY2}", json={"kind": "delete-all", "text": "x"}).status_code == 422


def test_an_order_made_while_the_pc_is_off_waits_and_runs_once_when_it_is_back(tmp_path):
    queue = OrderQueue(tmp_path / "server" / "orders")
    shell = _shell(tmp_path, queue)
    # The PC is off: a task from work waits instead of being lost.
    made = shell.post(f"/api/connected/app/events?idem={KEY1}", json=TASK, headers=OWNER)
    assert made.status_code == 202 and made.json()["queued"] and "Ждёт домашний ПК" in made.json()["detail"]
    # The page was refreshed and the button pressed again: still one order.
    assert shell.post(f"/api/connected/app/events?idem={KEY1}", json=TASK, headers=OWNER).json()["repeated"]
    listed = shell.get("/pc-queue", headers=OWNER).json()["orders"]
    assert [(o["key"], o["state"], o["project"]) for o in listed] == [(KEY1, "waiting", "app")]
    # Without a key, or for an action that acts on the PC at once, the answer stays «unavailable».
    assert shell.post("/api/connected/app/events", json=TASK, headers=OWNER).status_code == 503
    assert shell.post(f"/api/connected/app/pipelines/build/runs?idem={KEY2}", json={}, headers=OWNER).status_code == 503
    assert shell.get("/pc-queue", headers={GATEWAY_KEY: GATE, GATEWAY_USER: "guest"}).status_code == 403

    # The PC is still off: delivery keeps the order.
    assert deliver(queue, lambda order: (None, None)) == {"delivered": 0, "failed": 0, "waiting": 1}
    assert queue.get(KEY1)["state"] == "waiting" and queue.get(KEY1)["tries"] == 1

    # The PC is on: one run, and its result comes back to the queue.
    pc = _pc(tmp_path)
    assert deliver(queue, _to(pc)) == {"delivered": 1, "failed": 0, "waiting": 0}
    order = queue.get(KEY1)
    assert order["state"] == "delivered" and order["answer"]["kind"] == "create"
    assert len(_creates(pc)) == 1
    # The answer was lost on the way back and the order is sent again: the PC answers with the same task.
    queue.settle(KEY1, "waiting")
    deliver(queue, _to(pc))
    assert len(_creates(pc)) == 1 and queue.get(KEY1)["answer"] == order["answer"]
    shown = shell.get("/pc-queue", headers=OWNER).json()["orders"][0]
    assert shown["state"] == "delivered" and shown["answer"]["id"] == order["answer"]["id"]


def test_delivery_keeps_the_order_of_orders_and_reports_refusals(tmp_path):
    queue = OrderQueue(tmp_path / "orders")
    for n in range(3):
        queue.put(f"order-000000000000000{n}", "POST", "/api/connected/app/events", json.dumps(TASK).encode())
    answers = iter([(200, {"id": "e-1"}), (409, {"detail": "Это поручение ещё выполняется", "in_progress": True})])
    assert deliver(queue, lambda order: next(answers)) == {"delivered": 1, "failed": 0, "waiting": 2}
    assert [o["state"] for o in queue.orders()] == ["delivered", "waiting", "waiting"]
    assert deliver(queue, lambda order: (403, {"detail": "Операция доступна в локальной Студии"})) == \
        {"delivered": 0, "failed": 2, "waiting": 0}
    assert queue.orders()[1]["detail"] == "Операция доступна в локальной Студии"
    with pytest.raises(ValueError, match="занят"):
        queue.put("order-0000000000000001", "POST", "/api/connected/app/events", b'{"kind": "create", "text": "x"}')
    with pytest.raises(ValueError, match="на ПК сразу"):
        queue.put("order-0000000000000009", "POST", "/api/connected/app/services/x/start", b"{}")
    # A waiting order may be taken back; a delivered one stays as history.
    queue.put("order-000000000000000a", "POST", "/api/connected/app/events", b"{}")
    assert queue.remove("order-000000000000000a") and not queue.remove("order-0000000000000000")


def test_settled_orders_leave_after_two_weeks(tmp_path):
    queue = OrderQueue(tmp_path / "orders")
    queue.put(KEY1, "POST", "/api/connected/app/events", b"{}")
    queue.put(KEY2, "POST", "/api/connected/app/events", b"{}")
    queue.settle(KEY1, "delivered", answer={"id": "e-1"})
    import time
    assert queue.prune(time.time() + pc_queue.KEEP_SECONDS + 60) == 1
    assert [o["key"] for o in queue.orders()] == [KEY2], "a waiting order is never dropped by age"


def test_an_order_being_handed_over_cannot_be_taken_back_and_the_loop_survives(tmp_path, monkeypatch):
    queue = OrderQueue(tmp_path / "orders")
    queue.put(KEY1, "POST", "/api/connected/app/events", b"{}")

    def send(order):
        assert not queue.remove(order["key"]), "the PC may already be running it"
        assert queue.get(order["key"])["state"] == "sending"
        return 200, {"id": "e-1"}
    assert deliver(queue, send)["delivered"] == 1
    # A settled order is never put back to waiting by a late answer, and a vanished one does not break delivery.
    assert queue.settle(KEY1, "waiting")["state"] == "delivered"
    assert queue.settle("order-00000000000000ff", "delivered") is None
    # The sender died while handing over: the order is sent again (the PC answers the same key once).
    queue.put(KEY2, "POST", "/api/connected/app/events", b"{}")
    queue.claim(KEY2)
    assert [o["key"] for o in queue.waiting()] == [KEY2]
    # Too many orders without the PC: the queue says so instead of growing without end.
    monkeypatch.setattr(pc_queue, "WAITING_LIMIT", 1)
    with pytest.raises(ValueError, match="ждут уже"):
        queue.put("order-0000000000000003", "POST", "/api/connected/app/events", b"{}")


def test_the_delivery_loop_outlives_a_failing_round(tmp_path):
    import threading
    from buildbible.server.public_studio import deliver_forever
    queue = OrderQueue(tmp_path / "orders")
    queue.put(KEY1, "POST", "/api/connected/app/events", b"{}")
    calls, stop = [], threading.Event()

    def send(order):
        calls.append(order["key"])
        if len(calls) == 1:
            raise RuntimeError("relay broke")
        stop.set()
        return 200, {"id": "e-1"}
    worker = threading.Thread(target=deliver_forever, args=(queue, send), kwargs={"every": 0.01, "stop": stop})
    worker.start()
    worker.join(5)
    assert len(calls) >= 2 and queue.get(KEY1)["state"] == "delivered"


def test_a_repeated_order_after_delivery_says_so(tmp_path):
    queue = OrderQueue(tmp_path / "server" / "orders")
    shell = _shell(tmp_path, queue)
    shell.post(f"/api/connected/app/events?idem={KEY1}", json=TASK, headers=OWNER)
    queue.settle(KEY1, "delivered", answer={"id": "e-1"})
    again = shell.post(f"/api/connected/app/events?idem={KEY1}", json=TASK, headers=OWNER).json()
    assert again["repeated"] and again["detail"] == "Это поручение уже передано на ПК"


def test_the_queue_resending_in_its_own_spelling_is_the_same_order(tmp_path):
    pc = _pc(tmp_path)
    first = pc.post(f"/api/connected/app/events?idem={KEY1}", content=json.dumps(TASK, ensure_ascii=False).encode(),
                    headers={"Content-Type": "application/json"})
    # The remote Studio's queue sends the same order with escaped Cyrillic and other spacing.
    again = pc.post(f"/api/connected/app/events?idem={KEY1}", content=json.dumps(TASK).encode(),
                    headers={"Content-Type": "application/json"})
    assert again.status_code == 200 and again.json() == first.json()
    assert len(_creates(pc)) == 1


def test_a_broken_relay_setting_leaves_the_frontend_up(tmp_path, caplog):
    from buildbible.server.public_studio import start_delivery
    queue = OrderQueue(tmp_path / "orders")
    relay = {"url": "https://127.0.0.1:9", "server_name": "relay.internal", "ca_file": str(tmp_path / "missing.crt"),
             "gateway_key_file": str(tmp_path / "missing.key")}
    assert start_delivery(queue, relay, owner_user="owner", origin=ORIGIN) is False
    assert "не настроена" in caplog.text
