"""Owner routes of the project conveyor (onboarding/conveyor.py, V-91).

Like every /api route they need the owner's session (server/security.py); agents use the same operations
through MCP and never accept, return, skip or reopen a step. Thin: check the request, call the service."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable, List, Literal, Optional, Union

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding import card_fields, cards, conveyor, conveyor_sources, packages, prop_facts


class ThingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=conveyor.NAME_LIMIT)
    uses: List[str] = Field(default_factory=list, max_length=conveyor.USES_LIMIT)
    temp: bool = False
    idea: str = Field(default="", max_length=conveyor.TEXT_LIMIT)


class ThingChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Optional[str] = Field(default=None, max_length=conveyor.NAME_LIMIT)
    uses: Optional[List[str]] = Field(default=None, max_length=conveyor.USES_LIMIT)
    temp: Optional[bool] = None
    idea: Optional[str] = Field(default=None, max_length=conveyor.TEXT_LIMIT)


class StepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "submit", "checks", "comment", "accept", "redo", "skip", "reopen"]
    text: str = Field(default="", max_length=conveyor.TEXT_LIMIT)
    files: List[str] = Field(default_factory=list, max_length=conveyor.FILES_LIMIT)
    ai: Optional[bool] = None
    ref: Optional[str] = Field(default=None, max_length=80)
    result: Optional[Literal["run", "ok", "bad"]] = None


class RecheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["recheck", "keep"] = "recheck"
    text: str = Field(default="", max_length=conveyor.TEXT_LIMIT)


class ReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=32)
    text: str = Field(default="", max_length=conveyor.TEXT_LIMIT)


class PackageSource(BaseModel):
    """A result of a job, an asset or a file of the project; ``made_from``: what a file corrected by hand was made from;
    ``role`` and ``label``: what the file is, when the sender knows; ``replace``: it takes the place of the approved file
    of that role and name (one of several without a name stands beside them otherwise)."""
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    from_: str = Field(alias="from", min_length=1, max_length=600)
    made_from: List[str] = Field(default_factory=list, max_length=20)
    worn: str = Field(default="", max_length=60)   # the thing the character puts on that the file belongs to
    role: str = Field(default="", max_length=80)
    label: str = Field(default="", max_length=60)
    replace: bool = False


class PackagePlanRequest(BaseModel):
    """Results of jobs, assets and files of the project that may become a package."""
    model_config = ConfigDict(extra="forbid")
    sources: List[PackageSource] = Field(min_length=1, max_length=packages.AT_ONCE)


class PackageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: str = Field(min_length=1, max_length=64)
    files: List[PackageSource] = Field(min_length=1, max_length=packages.AT_ONCE)
    text: str = Field(default="", max_length=conveyor.TEXT_LIMIT)
    temporary: bool = False
    ai: Optional[bool] = None
    origin: Literal["", "own", "outside"] = ""
    license: str = Field(default="", max_length=300)
    source: str = Field(default="", max_length=500)
    accept: bool = False
    with_waiting: bool = False   # the files of the take that waits on this step go on into the new one


class CardRequest(BaseModel):
    """A card is named by its thing, its source file or its key."""
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=conveyor.FILE_LIMIT)


class CardFieldRequest(CardRequest):
    field: str = Field(min_length=1, max_length=40)
    value: Any = None
    reset: bool = False
    note: str = Field(default="", max_length=1000)


class PropSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    physics: List[dict] = Field(min_length=1, max_length=prop_facts.LIMIT)


class LookRequest(CardRequest):
    title: str = Field(min_length=1, max_length=conveyor.NAME_LIMIT)


class OwnFieldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=80)
    type: str = Field(min_length=1, max_length=20)
    unit: str = Field(default="", max_length=20)
    group: str = Field(default="", max_length=80)


def _refused(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, TimeoutError):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, conveyor.NoThing):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=409 if isinstance(exc, (conveyor.ConveyorError, card_fields.CardError)) else 422, detail=str(exc))


def register_conveyor_routes(app: FastAPI, companion_of,
                             companions: Optional[Callable[[], Iterable[Path]]] = None,
                             state_dir: Optional[Path] = None) -> None:
    """``companion_of(project_id)`` gives the companion folder of a connected project or raises 404;
    ``companions()`` lists them all for the background keeping of things in step with project files."""
    if companions is not None:
        keeper = conveyor_sources.Keeper(companions)
        app.state.conveyor_keeper = keeper
        app.router.on_startup.append(keeper.start)
        app.router.on_shutdown.append(keeper.stop)

    def thing_id(value: str) -> str:
        if not conveyor.THING.match(value):
            raise HTTPException(status_code=404, detail=f"Нет вещи {value}")
        return value

    @app.get("/api/connected/{project_id}/conveyor")
    def conveyor_state(project_id: str):
        """What the project is made of: parts, kinds, things with their steps, stations, milestone, releases."""
        companion = companion_of(project_id)
        return cards.add_covers(companion, conveyor.state(companion))

    @app.get("/api/connected/{project_id}/conveyor/cards")
    def conveyor_cards(project_id: str, q: str = Query("", max_length=200), kind: str = Query("", max_length=64),
                       offset: int = Query(0, ge=0), limit: int = Query(60, ge=1, le=200), free: bool = True,
                       physics: bool = False, thing: str = Query("", max_length=64)):
        """Cards of the project's files; ``free`` — only those that are not in work yet."""
        try:
            if physics:
                return prop_facts.preview(companion_of(project_id), thing=thing, offset=offset, limit=limit)
            return cards.listing(companion_of(project_id), q, kind, limit, offset, free)
        except ValueError as exc:
            raise _refused(exc)

    @app.get("/api/connected/{project_id}/conveyor/card")
    def conveyor_card(project_id: str, name: str = Query(min_length=1, max_length=conveyor.FILE_LIMIT)):
        """Everything known about one thing: its fields, files, links and edits."""
        try:
            return cards.card(companion_of(project_id), name)
        except ValueError as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/card")
    def conveyor_card_field(project_id: str, req: Union[CardFieldRequest, PropSelection]):
        try:
            if isinstance(req, PropSelection):
                return prop_facts.approve(companion_of(project_id), "owner", req.physics)
            return cards.set_field(companion_of(project_id), "owner", req.name, req.field, req.value, reset=req.reset, note=req.note)
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/card/take", status_code=201)
    def conveyor_card_take(project_id: str, req: CardRequest):
        """Put a card on the conveyor; what its files already show of the steps is handed in at once."""
        try:
            companion = companion_of(project_id)
            thing = cards.take(companion, "owner", req.name)
            conveyor_sources.sync(companion)
            return {"thing": thing}
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/card/look", status_code=201)
    def conveyor_card_look(project_id: str, req: LookRequest):
        try:
            return cards.make_look(companion_of(project_id), "owner", req.name, req.title)
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/card/fields", status_code=201)
    def conveyor_card_add_field(project_id: str, req: OwnFieldRequest):
        """A field of the project's own, for every card of the kind."""
        try:
            return {"id": cards.add_field(companion_of(project_id), "owner", req.kind, req.title, req.type, req.unit, req.group)}
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.delete("/api/connected/{project_id}/conveyor/card/fields/{field_id}")
    def conveyor_card_remove_field(project_id: str, field_id: str):
        try:
            cards.remove_field(companion_of(project_id), "owner", field_id)
            return {"removed": field_id}
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/things", status_code=201)
    def conveyor_add(project_id: str, req: ThingRequest):
        try:
            event = conveyor.add_thing(companion_of(project_id), "owner", req.kind, req.name, req.uses, req.temp,
                                       req.idea)
            return {"event": event, "thing": conveyor.thing(companion_of(project_id), event["target"])}
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.patch("/api/connected/{project_id}/conveyor/things/{thing}")
    def conveyor_change(project_id: str, thing: str, req: ThingChangeRequest):
        try:
            companion = companion_of(project_id)
            conveyor.change_thing(companion, "owner", thing_id(thing), name=req.name, uses=req.uses, temp=req.temp,
                                  idea=req.idea)
            return conveyor.thing(companion, thing)
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.delete("/api/connected/{project_id}/conveyor/things/{thing}")
    def conveyor_remove(project_id: str, thing: str):
        try:
            return {"event": conveyor.remove_thing(companion_of(project_id), thing_id(thing))}
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/things/{thing}/steps/{step}")
    def conveyor_step(project_id: str, thing: str, step: str, req: StepRequest):
        """One move of a step; the owner's accept or return names the take (``ref``) he looked at."""
        try:
            companion = companion_of(project_id)
            conveyor.step_action(companion, "owner", thing_id(thing), step, req.action, req.text,
                                 files=req.files, ai=req.ai, ref=req.ref, result=req.result)
            return conveyor.thing(companion, thing)
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.get("/api/connected/{project_id}/conveyor/packages")
    def conveyor_packages(project_id: str, resources: bool = False, card: str = Query("", max_length=34)):
        """Files of packages that can be given to a job or opened in a section."""
        try:
            if card:
                from ..onboarding.dossier_resources import detail
                return detail(companion_of(project_id), card)
            if resources:
                from ..onboarding.resources import catalog
                return catalog(companion_of(project_id))
            return {"files": packages.index(companion_of(project_id))}
        except ValueError as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/packages/plan")
    def conveyor_package_plan(project_id: str, req: PackagePlanRequest):
        """What would be saved from these results; writes nothing."""
        try:
            return packages.plan(companion_of(project_id), [s.model_dump(by_alias=True) for s in req.sources],
                                 state_dir=state_dir)
        except ValueError as exc:
            raise _refused(exc)

    @app.get("/api/connected/{project_id}/conveyor/things/{thing}/packages")
    def conveyor_thing_packages(project_id: str, thing: str):
        try:
            from ..onboarding import dossier_resources
            return dossier_resources.detail(companion_of(project_id), thing_id(thing))
        except ValueError as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/things/{thing}/packages", status_code=201)
    def conveyor_save_package(project_id: str, thing: str, req: PackageRequest):
        """Save files as the next package of the thing: a take of the step, accepted at once when he says so."""
        try:
            return packages.save(companion_of(project_id), "owner", thing_id(thing), req.step,
                                 [f.model_dump(by_alias=True) for f in req.files], text=req.text, temporary=req.temporary,
                                 ai=req.ai, origin=req.origin, license=req.license, source=req.source, accept=req.accept,
                                 with_waiting=req.with_waiting, state_dir=state_dir)
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/things/{thing}/recheck")
    def conveyor_recheck(project_id: str, thing: str, req: RecheckRequest):
        try:
            companion = companion_of(project_id)
            conveyor.recheck(companion, thing_id(thing), req.mode, req.text)
            return conveyor.thing(companion, thing)
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.post("/api/connected/{project_id}/conveyor/releases", status_code=201)
    def conveyor_release(project_id: str, req: ReleaseRequest):
        try:
            return {"event": conveyor.make_release(companion_of(project_id), req.version, req.text)}
        except (ValueError, PermissionError, TimeoutError) as exc:
            raise _refused(exc)

    @app.get("/api/connected/{project_id}/conveyor/sources")
    def conveyor_sources_state(project_id: str):
        """Is the list of things kept in step with the project's files, by which description, and the last round."""
        companion = companion_of(project_id)
        out = {"described": False, "sources": [], "problem": None,
               "last": conveyor_sources.last(companion)}
        try:
            description = conveyor_sources.effective(companion)
            out["described"] = conveyor_sources.keeps(description)
            if description:
                out["sources"] = [{"id": s["id"], "kind": s["kind"], "files": s["files"], "steps": sorted(s["steps"])}
                                  for s in description["sources"]]
        except conveyor_sources.SourcesError as exc:
            out.update(described=True, problem=str(exc))
        return out

    @app.post("/api/connected/{project_id}/conveyor/sync")
    def conveyor_sync(project_id: str):
        """Bring the list of things in step with the project's files now, without waiting for the background round."""
        companion = companion_of(project_id)
        report = conveyor_sources.sync(companion)
        if not report["described"] and not report["problems"]:
            raise HTTPException(status_code=409, detail="У проекта не описано, какие его файлы — вещи конвейера")
        return report
