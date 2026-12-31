"""The owner's switch for access from a phone: the ways, switching on and off, the state.

Only the owner's own Studio on this computer has it (not the phone entrance, not a Studio behind a public
gateway). The routes sit behind the Studio's gate like every /api route: the owner's session only.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding.remote_access import RemoteAccess
from .mobile_device import Devices


class EnableRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    way: str = Field(min_length=1, max_length=40)
    fields: Dict[str, str] = Field(default_factory=dict, max_length=8)
    autostart: Optional[bool] = None


class AutostartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: bool


def register_remote_access_routes(app: FastAPI, state_dir: Path, *, access: Optional[RemoteAccess] = None) -> RemoteAccess:
    state_dir = Path(state_dir)
    started_with = app.state.mobile_devices  # an address given at start (--mobile-origin) stays when this is off

    def on_origin(origin: Optional[str]) -> None:
        app.state.mobile_devices = Devices(state_dir, origin) if origin else started_with

    if access is None:
        access = RemoteAccess(state_dir, on_origin=on_origin)
    else:
        access.on_origin = on_origin
    app.state.remote_access = access
    app.router.on_startup.append(access.start_saved)
    app.router.on_shutdown.append(access.shutdown)

    def answer(data: Dict[str, Any]) -> Dict[str, Any]:
        return {**data, "started_with": started_with.origin if started_with else None}

    @app.get("/api/remote-access")
    def remote_access_overview():
        return answer(access.overview())

    @app.post("/api/remote-access/enable")
    def remote_access_enable(req: EnableRequest):
        try:
            return answer(access.enable(req.way, req.fields, req.autostart))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/remote-access/disable")
    def remote_access_disable():
        return answer(access.disable())

    @app.post("/api/remote-access/autostart")
    def remote_access_autostart(req: AutostartRequest):
        return answer(access.set_autostart(req.on))

    return access
