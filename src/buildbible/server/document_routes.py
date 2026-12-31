"""Studio routes of a project's own screens (V-161): the first one (``now.py``), its documents and its lists
(``documents.py``, ``owner_lists.py``). The owner reads the project's text files as a book and edits them; his click is
the only way a file of the project changes here.
"""
from __future__ import annotations

from typing import Callable, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding import documents as docs
from ..onboarding import front, now, owner_lists as lists
from ..services.project_service import ProjectService

Source = Field(default="product", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
SOURCE = Query(default="product", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
PATH = Query(min_length=1, max_length=1000)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SaveRequest(_Body):
    source: str = Source
    path: str = Field(min_length=1, max_length=1000)
    text: str = Field(max_length=docs.MAX_BYTES)
    base_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class BlockRequest(_Body):
    source: str = Source
    path: str = Field(min_length=1, max_length=1000)
    line: int = Field(ge=1)
    was: str = Field(min_length=1, max_length=docs.MAX_BYTES)
    text: Optional[str] = Field(default=None, max_length=docs.MAX_BYTES)
    cells: Optional[List[str]] = Field(default=None, max_length=60)


class NewRequest(_Body):
    source: str = Source
    folder: str = Field(default="", max_length=600)
    name: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=200)


class StatusRequest(_Body):
    task: str = Field(min_length=1, max_length=400)
    status: Literal["done", "open"]


class RecordRequest(_Body):
    kind: Literal["decision", "idea"]
    text: str = Field(min_length=1, max_length=lists.TEXT_LIMIT)


class RewriteRequest(_Body):
    item: str = Field(min_length=1, max_length=400)
    text: str = Field(min_length=1, max_length=lists.TEXT_LIMIT)


class ItemRequest(_Body):
    item: str = Field(min_length=1, max_length=400)


class IdeaRequest(_Body):
    item: str = Field(min_length=1, max_length=400)
    state: Literal["new", "later", "no", "task"]
    text: str = Field(default="", max_length=4000)


def _answer(work: Callable):
    try:
        return work()
    except docs.DocumentConflict as exc:
        raise HTTPException(status_code=409, detail={"message": str(exc), "current": exc.current})
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def register_document_routes(app: FastAPI, proj_service: ProjectService) -> None:
    from .connected_routes import _companion
    at = lambda project_id: _companion(proj_service, project_id)
    base = "/api/connected/{project_id}/documents"

    @app.get("/api/connected/{project_id}/now")
    def project_now(project_id: str):
        return _answer(lambda: now.state(at(project_id), project_id))

    @app.get("/api/connected/{project_id}/front")
    def project_front(project_id: str):
        """The card of the project on the main page: its picture, what it is, the newest thing made in it."""
        return _answer(lambda: front.state(at(project_id)))

    @app.get(base)
    def documents_library(project_id: str):
        return _answer(lambda: docs.library(at(project_id)))

    @app.get(base + "/page")
    def documents_page(project_id: str, path: str = PATH, source: str = SOURCE):
        return _answer(lambda: docs.page(at(project_id), source, path))

    @app.get(base + "/block")
    def documents_block(project_id: str, of: Literal["task", "decision", "idea", "question"], id: str = Query(min_length=1, max_length=400)):
        """The whole text of one item of a list, as it stands in the project's file now."""
        return _answer(lambda: docs.item_block(at(project_id), of, id))

    @app.get(base + "/search")
    def documents_search(project_id: str, q: str = Query(min_length=2, max_length=200)):
        return _answer(lambda: docs.search(at(project_id), q))

    @app.get(base + "/history")
    def documents_history(project_id: str, path: str = PATH, source: str = SOURCE):
        return _answer(lambda: docs.history(at(project_id), source, path))

    @app.get(base + "/version")
    def documents_version(project_id: str, path: str = PATH, source: str = SOURCE, version: str = Query(max_length=100)):
        return _answer(lambda: docs.version(at(project_id), source, path, version))

    @app.put(base + "/page")
    def documents_save(project_id: str, req: SaveRequest):
        return _answer(lambda: docs.save(at(project_id), req.source, req.path, req.text, req.base_sha256))

    @app.put(base + "/block")
    def documents_save_block(project_id: str, req: BlockRequest):
        if (req.text is None) == (req.cells is None):
            raise HTTPException(status_code=422, detail="Нужен либо текст, либо ячейки строки таблицы")
        return _answer(lambda: docs.save_block(at(project_id), req.source, req.path, req.line, req.was, req.text, req.cells))

    @app.post(base + "/new", status_code=201)
    def documents_new(project_id: str, req: NewRequest):
        return _answer(lambda: docs.create(at(project_id), req.source, req.folder, req.name, req.title))

    @app.get("/api/connected/{project_id}/lists/tasks")
    def tasks_list(project_id: str):
        return _answer(lambda: lists.tasks_view(at(project_id)))

    @app.post("/api/connected/{project_id}/lists/tasks/status")
    def tasks_status(project_id: str, req: StatusRequest):
        return _answer(lambda: docs.set_task_status(at(project_id), req.task, req.status))

    @app.post("/api/connected/{project_id}/lists/records", status_code=201)
    def records_add(project_id: str, req: RecordRequest):
        return _answer(lambda: lists.add(at(project_id), req.kind, req.text))

    @app.put("/api/connected/{project_id}/lists/records")
    def records_rewrite(project_id: str, req: RewriteRequest):
        return _answer(lambda: lists.rewrite(at(project_id), req.item, req.text))

    @app.post("/api/connected/{project_id}/lists/records/remove")
    def records_remove(project_id: str, req: ItemRequest):
        return _answer(lambda: lists.remove(at(project_id), req.item))

    @app.post("/api/connected/{project_id}/lists/ideas/state")
    def ideas_state(project_id: str, req: IdeaRequest):
        return _answer(lambda: lists.set_idea(at(project_id), req.item, req.state, req.text))
