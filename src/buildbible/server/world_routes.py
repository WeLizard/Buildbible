"""Studio routes of the world plan (``onboarding/world_map.py``): maps of a project, their data, edits.

The owner reads a map and saves edits here; agents do the same through MCP. Files live in the project's
companion (``world/<map>/``); the engine adapter reads the edits from there and writes its report back.
Images of a map are served by the viewer's file route (``root=companion``).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from ..onboarding import world_map as wm
from ..services.project_service import ProjectService

IMPORT_LIMIT = wm.MAX_DUMP_BYTES


class WorldEditsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document: Dict[str, Any]
    base_sha256: Optional[str] = Field(default=None, max_length=64)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, wm.EditsConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, FileNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


def register_world_routes(app: FastAPI, proj_service: ProjectService) -> None:
    from .connected_routes import _companion

    @app.get("/api/connected/{project_id}/world")
    def world_maps(project_id: str):
        return {"maps": wm.list_maps(_companion(proj_service, project_id))}

    @app.get("/api/connected/{project_id}/world/{map_id}")
    async def world_view(project_id: str, map_id: str):
        companion = _companion(proj_service, project_id)
        try:
            return await run_in_threadpool(wm.view_data, companion, map_id)
        except (wm.WorldError, ValueError, FileNotFoundError) as exc:
            raise _error(exc)

    @app.post("/api/connected/{project_id}/world/{map_id}/rebuild")
    async def world_rebuild(project_id: str, map_id: str):
        companion = _companion(proj_service, project_id)
        try:
            result = await run_in_threadpool(wm.build, companion, map_id, True)
        except (wm.WorldError, ValueError, FileNotFoundError) as exc:
            raise _error(exc)
        return {"built_at": result.get("built_at")}

    @app.put("/api/connected/{project_id}/world/{map_id}/edits")
    def world_save_edits(project_id: str, map_id: str, req: WorldEditsRequest):
        companion = _companion(proj_service, project_id)
        try:
            return wm.save_edits(companion, map_id, req.document, req.base_sha256, "owner")
        except (wm.WorldError, ValueError) as exc:
            raise _error(exc)

    @app.put("/api/connected/{project_id}/world/{map_id}/source", status_code=201)
    async def world_import(project_id: str, map_id: str, request: Request,
                           name: str = Query(min_length=1, max_length=200)):
        """A glTF/GLB model or a ready world dump becomes the map's geometry (a new map, or a new dump of it)."""
        companion = _companion(proj_service, project_id)
        try:
            folder = wm.map_dir(companion, map_id)
        except wm.WorldError as exc:
            raise _error(exc)
        suffix = Path(name).suffix.lower()
        if suffix not in (".glb", ".gltf", ".json"):
            raise HTTPException(status_code=422, detail="Нужен файл .glb, .gltf или выгрузка мира .json")
        staging = folder / ".incoming"
        staging.mkdir(parents=True, exist_ok=True)
        target = staging / ("source" + suffix)
        size = 0
        with target.open("wb") as stream:
            async for chunk in request.stream():
                size += len(chunk)
                if size > IMPORT_LIMIT:
                    stream.close()
                    target.unlink(missing_ok=True)
                    raise HTTPException(status_code=413, detail="Файл больше 512 МБ")
                stream.write(chunk)

        def take() -> Dict[str, Any]:
            try:
                if suffix == ".json":
                    wm.read_dump(target)
                    data = target.read_bytes()
                    from ..storage.safe_io import atomic_write_file_cas
                    atomic_write_file_cas(folder / wm.DUMP, data)
                    return {"map": map_id, "objects": len(json.loads(data).get("objects") or [])}
                return wm.import_model(companion, map_id, target)
            finally:
                target.unlink(missing_ok=True)
        try:
            return await run_in_threadpool(take)
        except (wm.WorldError, ValueError) as exc:
            raise _error(exc)
