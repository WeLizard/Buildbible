"""Owner-only routes of the update (onboarding/updates.py). Only the Studio of this computer: from outside nobody replaces its program."""
from __future__ import annotations

from pathlib import Path
from typing import List, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from ..onboarding import updates


class UpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["ask", "auto_on", "auto_off", "install", "stop"]


def register_update_routes(app: FastAPI, db_path: Path) -> None:
    state = Path(db_path).parent

    def busy() -> List[str]:
        """What a closed Studio would break off: its jobs and the agents it started."""
        from ..onboarding.machine_tools import running_jobs
        from ..onboarding.runs import active_runs
        return [*running_jobs(db_path), *("Работает агент" for _ in active_runs()[:1])]

    @app.get("/api/updates")
    def read():
        return updates.overview(state)

    @app.post("/api/updates")
    def change(req: UpdateRequest, request: Request):
        try:
            if req.action == "ask":
                updates.ask(state)
            elif req.action == "install":
                updates.begin(state, request.url.port or 80, busy)
            elif req.action == "stop":
                updates.stop()
            else:
                updates.set_auto(state, req.action == "auto_on")
        except updates.Refused as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return updates.overview(state, look=False)
