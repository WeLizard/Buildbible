"""Owner-only routes of the agent on duty (onboarding/duty.py, docs/plan/ALWAYS_ON.md).

Like every /api route they need the owner's session (server/security.py); agents reach the same operations
through MCP with their own, narrower rights. Thin: check the request, call the service. The Studio's worker
(a background thread) wakes the agents of every project whose duty is on."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding import duty, window_wake
from .connected_routes import _companion


class DutySettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: Optional[bool] = None
    worker: Optional[Literal["studio", "window"]] = None
    runner: Optional[str] = Field(default=None, max_length=80)
    allow_edits: Optional[bool] = None
    max_runs_per_day: Optional[int] = Field(default=None, ge=1, le=48)
    max_reports_per_day: Optional[int] = Field(default=None, ge=0, le=20)
    feedback_review_daily: Optional[bool] = None
    feedback_review_hour: Optional[int] = Field(default=None, ge=0, le=23)


class DutyMasterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    on: bool


class DutyNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=duty.TEXT_LIMIT)


class DutyTimerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=2000)
    at: Optional[str] = Field(default=None, max_length=40)  # ISO time with offset, for a reminder or a first time
    repeat: Optional[str] = Field(default=None, max_length=40)  # daily 09:00 | weekly mon 09:00 | every 3h


class DutyInstructionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(max_length=duty.INSTRUCTIONS_LIMIT)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, duty.Busy):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


def register_duty_routes(app: FastAPI, proj_service) -> None:
    def projects():
        return [{"id": p.id, "name": p.name, "companion": p.root_path} for p in proj_service.list_projects()
                if p.metadata.get("layout") == "companion"]

    worker = duty.Worker(projects)
    app.state.duty_worker = worker
    if os.environ.get("BUILDBIBLE_DUTY_WORKER", "on") != "off":  # tests drive tick() themselves
        app.router.on_startup.append(worker.start)
        app.router.on_shutdown.append(worker.stop)

    def name_of(project_id: str) -> str:
        try:
            return proj_service.get_project(project_id).name
        except Exception:
            return project_id

    @app.get("/api/duty")
    def duty_overview():
        """The header's switch: is duty on, which projects are on duty, what waits, what comes next."""
        return duty.overview(projects())

    @app.put("/api/duty")
    def duty_master(req: DutyMasterRequest):
        """Owner only: switch the agents on duty of all projects on or off. A run already working goes on."""
        duty.set_master(req.on)
        return duty.overview(projects())

    @app.get("/api/connected/{project_id}/duty")
    def duty_view(project_id: str):
        """Settings, the queue, timers, the agents' memory and their messages."""
        companion = _companion(proj_service, project_id)
        return {**duty.view(companion, name_of(project_id)), "window_wake": window_wake.status(companion)}

    @app.post("/api/connected/{project_id}/duty/window-wake", status_code=202)
    def duty_window_wake(project_id: str):
        """Owner-only local delivery request: it does not finish or take work."""
        try:
            return window_wake.request(_companion(proj_service, project_id))
        except (ValueError, duty.Busy) as exc:
            raise _error(exc)

    @app.put("/api/connected/{project_id}/duty/settings")
    def duty_settings(project_id: str, req: DutySettingsRequest):
        companion = _companion(proj_service, project_id)
        changes = req.model_dump(exclude_unset=True)
        if changes.get("feedback_review_daily"):
            raise HTTPException(409,"Dedicated feedback-only adapter unavailable; automatic review was not enabled")
        try:
            return duty.set_settings(companion, changes)
        except ValueError as exc:
            raise _error(exc)

    @app.post("/api/connected/{project_id}/duty/events", status_code=201)
    def duty_post(project_id: str, req: DutyNoteRequest):
        """The owner drops a note for the agent on duty: it is taken at the next pass."""
        try:
            return duty.post(_companion(proj_service, project_id), "owner", req.text)
        except ValueError as exc:
            raise _error(exc)

    @app.delete("/api/connected/{project_id}/duty/events/{event_id}")
    def duty_dismiss(project_id: str, event_id: str):
        try:
            return duty.dismiss(_companion(proj_service, project_id), event_id)
        except ValueError as exc:
            raise _error(exc)

    @app.post("/api/connected/{project_id}/duty/timers", status_code=201)
    def duty_timer(project_id: str, req: DutyTimerRequest):
        at = None
        if req.at:
            try:
                at = datetime.fromisoformat(req.at.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=422, detail="Время — в виде 2026-11-16T09:00+01:00")
            if at.tzinfo is None:
                at = at.astimezone()  # the computer's local time, as the owner typed it
            at = at.astimezone(timezone.utc)
        try:
            return duty.add_timer(_companion(proj_service, project_id), "owner", req.text, at=at, repeat=req.repeat)
        except ValueError as exc:
            raise _error(exc)

    @app.delete("/api/connected/{project_id}/duty/timers/{timer_id}")
    def duty_timer_cancel(project_id: str, timer_id: str):
        try:
            return duty.cancel_timer(_companion(proj_service, project_id), timer_id, "owner")
        except ValueError as exc:
            raise _error(exc)

    @app.put("/api/connected/{project_id}/duty/instructions")
    def duty_instructions(project_id: str, req: DutyInstructionsRequest):
        try:
            return {"text": duty.set_instructions(_companion(proj_service, project_id), req.text)}
        except ValueError as exc:
            raise _error(exc)

    @app.get("/api/connected/{project_id}/duty/notes/{name}")
    def duty_note(project_id: str, name: str):
        try:
            return {"name": name, "text": duty.read_note(_companion(proj_service, project_id), name)}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.delete("/api/connected/{project_id}/duty/notes/{name}")
    def duty_note_delete(project_id: str, name: str):
        try:
            return duty.write_note(_companion(proj_service, project_id), name, "")
        except ValueError as exc:
            raise _error(exc)

    @app.post("/api/connected/{project_id}/duty/reports/{report_id}/read")
    def duty_report_read(project_id: str, report_id: str):
        try:
            return duty.mark_read(_companion(proj_service, project_id), report_id)
        except ValueError as exc:
            raise _error(exc)

    @app.post("/api/connected/{project_id}/duty/tick")
    def duty_tick(project_id: str):
        """«Проверить сейчас»: one pass of the worker over this project without waiting for the next one."""
        try:
            return duty.tick(_companion(proj_service, project_id))
        except ValueError as exc:
            raise _error(exc)
