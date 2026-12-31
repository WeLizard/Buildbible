"""Owner-only routes of browser notifications (onboarding/push.py, V-111 part 1).

Like every /api route they need the owner's session (server/security.py). The subscription is kept on this computer
and the messages are sent from here, so through the HTTPS gateway these routes go to the PC (public_policy.py).
Thin: check the request, call the service."""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding import push

DEVICE_ID = re.compile(r"d-[0-9a-f]{12}")


class SubscriptionKeys(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)
    p256dh: str = Field(min_length=80, max_length=120)
    auth: str = Field(min_length=16, max_length=40)


class SubscribeRequest(BaseModel):
    """What ``PushSubscription.toJSON()`` gives, plus the device's name and the page's address."""
    model_config = ConfigDict(extra="ignore", strict=True)
    endpoint: str = Field(min_length=12, max_length=2048)
    keys: SubscriptionKeys
    label: str = Field(default="", max_length=120)
    origin: str = Field(default="", max_length=200)


def register_push_routes(app: FastAPI, state_dir: Path, waiting: Callable[[], List[Dict[str, Any]]]) -> None:
    state_dir = Path(state_dir)
    notifier = push.Notifier(state_dir, waiting)
    app.state.push_notifier = notifier
    app.router.on_startup.append(notifier.start)
    app.router.on_shutdown.append(notifier.stop)

    def device_id(value: str) -> str:
        if not DEVICE_ID.fullmatch(value):
            raise HTTPException(status_code=404, detail="Такого устройства нет")
        return value

    @app.get("/api/push")
    def push_state():
        """Are notifications possible here, the key to subscribe with, and the devices that have them on."""
        if not push.available():
            return {"available": False, "detail": push.MISSING, "devices": push.devices(state_dir)}
        return {"available": True, "key": push.public_key(state_dir), "devices": push.devices(state_dir)}

    @app.post("/api/push/devices")
    def push_subscribe(req: SubscribeRequest):
        try:
            device = push.subscribe(state_dir, endpoint=req.endpoint, p256dh=req.keys.p256dh, auth=req.keys.auth,
                                    label=req.label, origin=req.origin)
            # Collecting «Ждут меня» takes a moment: the answer does not wait for it.
            threading.Thread(target=push.remember_now, args=(state_dir, waiting), name="push-remember", daemon=True).start()
            return device
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.delete("/api/push/devices/{device}")
    def push_unsubscribe(device: str):
        if not push.unsubscribe(state_dir, device_id(device)):
            raise HTTPException(status_code=404, detail="Такого устройства нет")
        return {"removed": device}

    @app.post("/api/push/devices/{device}/test")
    def push_test(device: str):
        """A test message to one device, to see that the notifications reach it."""
        device = device_id(device)
        if not push.available():
            raise HTTPException(status_code=503, detail=push.MISSING)
        if not any(d["id"] == device for d in push.devices(state_dir)):
            raise HTTPException(status_code=404, detail="Такого устройства нет")
        report = push.notify(state_dir, [{"title": "BuildBible: уведомления работают",
                                          "body": "Сюда придёт, когда агент закончит или будет ждать вас.",
                                          "url": "/?view=attention", "tag": "bb-test"}], only=device)
        return report[0] if report else {"id": device, "ok": False, "detail": "Устройство отключено"}
