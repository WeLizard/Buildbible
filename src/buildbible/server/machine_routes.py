"""Owner-only routes of the machine bar (see onboarding/machine.py): status, «stop everything», look-over.

Like every /api route they need the owner's session (server/security.py); agents have no HTTP access.
Thin: check the request, call the service."""
from __future__ import annotations

from pathlib import Path
import threading
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding import failures, jobs, machine, machine_tools, skill_base, translation
from ..onboarding.attention import machine_attention
from ..onboarding.services import SERVICE_ID


class StopAllRequest(BaseModel):
    """Only which services to stop as well; jobs and agent runs are always all of them."""
    model_config = ConfigDict(extra="forbid")
    services: List[str] = Field(default_factory=list, max_length=64)


class FailedJob(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: str = Field(min_length=1, max_length=128)
    job: str = Field(pattern=r"^j-[0-9a-f]{24}$")


class FailuresAwayRequest(BaseModel):
    """Which jobs that did not finish leave the list."""
    model_config = ConfigDict(extra="forbid")
    jobs: List[FailedJob] = Field(min_length=1, max_length=200)


class RenewSkillsRequest(BaseModel):
    """Which agent program gets the current text of BuildBible's skills."""
    model_config = ConfigDict(extra="forbid")
    client: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")


class TranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=20000)


class SkillMainRequest(BaseModel):
    """Which copy of a skill is the main one (its place, as the listing shows it)."""
    model_config = ConfigDict(extra="forbid")
    where: str = Field(min_length=1, max_length=400)


class SkillUnifyRequest(BaseModel):
    """Bring the copies to this main copy; none — to the current main one."""
    model_config = ConfigDict(extra="forbid")
    main: Optional[str] = Field(default=None, max_length=400)


class SkillRestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stamp: str = Field(min_length=1, max_length=40)


def register_machine_routes(app: FastAPI, proj_service, state_dir: Path) -> None:
    state_dir = Path(state_dir)

    def projects():
        rows = []
        for p in proj_service.list_projects():
            if p.metadata.get("layout") == "companion":
                rows.append({"id": p.id, "name": p.name, "companion": p.root_path})
        return rows

    watcher = machine.Watcher(state_dir, projects)
    app.state.machine_watcher = watcher
    app.router.on_startup.append(watcher.start)
    app.router.on_shutdown.append(watcher.stop)

    @app.get("/api/machine/status")
    def machine_status():
        """Is the computer busy and with what; memory, video memory, disk; jobs of all projects; agents; services."""
        return machine.status(state_dir, projects())

    @app.get("/api/machine/processes")
    def machine_processes():
        """Which programs load the memory, the video memory and the video card now (read-only, local)."""
        return machine.processes()

    @app.get("/api/machine/stop-plan")
    def machine_stop_plan():
        """What «Остановить всё» would stop now, for the owner's confirmation."""
        return machine.stop_plan(state_dir, projects())

    @app.post("/api/machine/stop-all")
    def machine_stop_all(req: StopAllRequest):
        """Cancels every BuildBible job and agent run; stops only the ticked services BuildBible started."""
        bad = [s for s in req.services if not SERVICE_ID.match(s)]
        if bad:
            raise HTTPException(status_code=422, detail=f"Bad service id: {bad[0]!r}")
        return machine.stop_all(state_dir, projects(), sorted(set(req.services)))

    @app.get("/api/machine/attention")
    def machine_waits():
        """Findings of the last look-over of this computer (shown in «Ждут меня»)."""
        return machine_attention(state_dir, machine.failed_jobs(projects()))

    @app.post("/api/machine/checks")
    def machine_check_now():
        """Look the computer over now; reports, repairs nothing."""
        machine.run_checks(state_dir, projects())
        return machine_attention(state_dir, machine.failed_jobs(projects()))

    # ---- jobs that did not finish (onboarding/failures.py) ----------------------------------------------

    def companion_of(known: Dict[str, str], project: str) -> Path:
        if project not in known:
            raise HTTPException(status_code=404, detail=f"Проекта {project} нет")
        return Path(known[project])

    @app.post("/api/machine/failures/again", status_code=202)
    def machine_failure_again(req: FailedJob):
        """Owner: start the same work anew, on the same revisions, as a new job."""
        companion = companion_of({p["id"]: p["companion"] for p in projects()}, req.project)
        jobs.load_operations(state_dir)
        try:
            return failures.again(companion, req.job, state_dir)
        except jobs.Conflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/machine/failures/away")
    def machine_failures_away(req: FailuresAwayRequest):
        """Owner: these leave the list; the jobs and their records stay."""
        known = {p["id"]: p["companion"] for p in projects()}
        try:
            for row in req.jobs:
                failures.put_away(companion_of(known, row.project), row.job)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return machine_attention(state_dir, machine.failed_jobs(projects()))

    rebuild_lock = threading.Lock()

    @app.get("/api/machine/tools")
    def machine_tools_list(kind: str = Query("", max_length=32), status: str = Query("", max_length=32),
                           project: str = Query("", max_length=128), text: str = Query("", max_length=200),
                           scripts: bool = False, limit: int = Query(0, ge=0, le=20000)):
        """The kept registry of everything on this computer (V-79), filtered; ``scripts`` — the separate
        list of project scripts. Built on first request when there is none yet."""
        try:
            if machine_tools.load(state_dir) is None:
                with rebuild_lock:
                    if machine_tools.load(state_dir) is None:
                        machine_tools.rebuild(state_dir, projects())
            return machine_tools.query(state_dir, kind=kind, status=status, project=project, text=text,
                                       scripts=scripts, limit=limit)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/machine/tools/rebuild")
    def machine_tools_rebuild():
        """Build the registry anew from the catalogs, the Studio's registrations and this computer. Reads only."""
        if not rebuild_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="Реестр уже пересобирается")
        try:
            registry = machine_tools.rebuild(state_dir, projects())
        finally:
            rebuild_lock.release()
        return {"built_at": registry["built_at"], "summary": registry["summary"], "scripts": registry["scripts"]}

    # ---- one base of the agents' skills (V-111, part 6) -------------------------------------------------

    def skill_call(fn, *args):
        try:
            return fn(state_dir, *args)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/machine/skills")
    def machine_skills():
        """Every skill of the agent programs with its copies: the main one, the copies that differ, kept copies."""
        return skill_base.listing(state_dir)

    @app.get("/api/machine/skills/{name}")
    def machine_skill(name: str):
        view = skill_call(skill_base.listing, None, name)["skills"]
        if not view:
            raise HTTPException(status_code=404, detail=f"Навыка «{name}» нет")
        return view[0]

    @app.post("/api/machine/agents/renew")
    def machine_agent_renew(req: RenewSkillsRequest):
        """Owner: hand the agent program the current skills of BuildBible, then look the computer over again."""
        skill_call(machine.renew_skills, req.client)
        machine.run_checks(state_dir, projects())
        return machine_attention(state_dir, machine.failed_jobs(projects()))

    @app.post("/api/machine/translate")
    def machine_translate(req: TranslateRequest):
        """A report an agent wrote in English, in Russian: translated on this computer and kept."""
        return {"text": skill_call(translation.to_russian, req.text)}

    @app.post("/api/machine/skills/{name}/main")
    def machine_skill_main(name: str, req: SkillMainRequest):
        """Owner: this copy is the main one. Nothing is copied yet."""
        return skill_call(skill_base.choose, name, req.where)

    @app.post("/api/machine/skills/{name}/unify")
    def machine_skill_unify(name: str, req: SkillUnifyRequest):
        """Owner: bring every copy to the main one; the replaced copies are kept first."""
        return skill_call(skill_base.unify, name, req.main)

    @app.post("/api/machine/skills/{name}/restore")
    def machine_skill_restore(name: str, req: SkillRestoreRequest):
        """Owner: put back the copies kept before one bringing-together."""
        return skill_call(skill_base.restore, name, req.stamp)
