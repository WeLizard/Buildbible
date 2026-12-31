"""Owner-only routes of the first steps (onboarding/first_steps.py). Only the Studio of this computer: neither a phone nor the
site has these addresses, for they make folders here and close the Studio to move its data."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding import depot, first_steps, sample_projects


class MarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["open", "close", "pass", "return"]
    step: str = Field(default="", max_length=20)


class FolderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    folder: str = Field(min_length=1, max_length=1000)


class SampleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1, max_length=60)


def register_first_steps_routes(app: FastAPI, proj_service, db_path: Path) -> None:
    state_dir = Path(db_path).parent

    def projects():
        return [{"id": p.id, "name": p.name, "root": p.root_path} for p in proj_service.list_projects() if p.root_path]

    def show():
        have = projects()
        return {**first_steps.overview(state_dir, have, movable=bool(getattr(app.state, "desktop", False))), "samples": sample_projects.listed(have)}

    @app.get("/api/start")
    def read():
        return show()

    @app.get("/api/start/wanted")
    def wanted():
        have = projects()
        return {"show": first_steps.wanted(state_dir, bool(have)), "samples": [s for s in sample_projects.listed(have) if not s["project"]]}

    @app.post("/api/start")
    def mark(req: MarkRequest):
        try:
            first_steps.mark(state_dir, req.action, req.step)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return show()

    @app.post("/api/start/folder")
    def projects_folder(req: FolderRequest):
        try:
            first_steps.make_projects_folder(state_dir, req.folder)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return show()

    @app.post("/api/start/sample", status_code=201)
    def sample(req: SampleRequest):
        """A copy of a project that came with BuildBible, among the projects of this computer and on the list."""
        def home() -> Path:
            return depot.get_depot(state_dir) or Path(first_steps.make_projects_folder(state_dir, str(first_steps.suggested_folder()))["folder"])
        try:
            return {"project": sample_projects.install(state_dir, Path(db_path), req.id, projects(), home)}
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/start/data", status_code=202)
    def move_data(req: FolderRequest, request: Request):
        """The Studio closes, its data is copied, and it opens on the new place: the page waits for it."""
        from ..onboarding.machine_tools import running_jobs
        if not getattr(app.state, "desktop", False):
            raise HTTPException(status_code=409, detail="Перенести данные может только установленная программа.")
        why = first_steps.why_not_move(state_dir, Path(req.folder.strip()), projects())
        if why:
            raise HTTPException(status_code=422, detail=why)
        if running_jobs(db_path):
            raise HTTPException(status_code=409, detail="Сейчас идут задания. Дождитесь их конца: перед переносом Студия закрывается.")
        from ..desktop import HIDDEN_CONSOLE, environment
        first_steps._put(state_dir, move_failed=None)  # what an earlier try said
        subprocess.Popen([sys.executable, "-m", "buildbible.desktop", "--port", str(request.url.port or 80), "--move-data", req.folder.strip()],
                         env=environment(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, creationflags=HIDDEN_CONSOLE)
        return {"moving": True}
