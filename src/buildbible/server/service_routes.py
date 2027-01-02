"""Owner-only routes for services and programs under BuildBible's care (see onboarding/services.py).

No route here is open to the screenshot helper (it has its own short allow-list) and agents have
no HTTP access at all: the Studio session is the owner. No start command and no file path arrive
over HTTP: an entry of the owner's own comes from his CLI, and the one thing the Studio can add is
a program of BuildBible's catalog at the place BuildBible found it itself."""
from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..onboarding import machine, opening, services, viewer_files
from ..onboarding.changes import source_path


class FromCatalog(BaseModel):
    """Which catalog program to put on which project's page. Nothing else: no path, no arguments."""
    catalog: str = Field(min_length=1, max_length=64)
    project: str = Field(min_length=1, max_length=64)


class OpenOutside(BaseModel):
    """A file of a project and what opens it: a program of the catalog by its id, or, without one, the folder it lies in."""
    model_config = ConfigDict(extra="forbid")

    root: Literal["product", "companion"] = "product"
    path: str = Field(min_length=1, max_length=1000)
    program: Optional[str] = Field(default=None, max_length=64)
    anyway: bool = False


def register_service_routes(app: FastAPI, state_dir: Path, proj_service=None) -> None:
    state_dir = Path(state_dir)

    def product_of(project_id: Optional[str]) -> Optional[Path]:
        """The product folder of a connected project; 404 for a project the Studio does not know."""
        if project_id is None:
            return None
        from .connected_routes import _companion
        if proj_service is None:
            raise HTTPException(status_code=404, detail="Project is not connected through a companion")
        return source_path(_companion(proj_service, project_id), "product")

    def run(action, ident: str, *extra, **named):
        try:
            return action(state_dir, ident, *extra, **named)
        except services.ComputerBusy as exc:  # not an error: the owner is asked whether to start it anyway
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            message = str(exc)
            code = 404 if message.startswith("No service ") else 422
            raise HTTPException(status_code=code, detail=message)
        finally:
            machine.forget_cache()  # the machine bar shows the new state at once

    @app.get("/api/services")
    def list_services(project: Optional[str] = None):
        """Every registered service and program with its live state. With ``project`` — the ones
        shown on that project's page: registered for it, or for every project."""
        product_of(project)
        try:
            return {"services": services.list_services(state_dir, project)}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/services/{service_id}/start", status_code=202)
    def start_service(service_id: str, project: Optional[str] = None, anyway: bool = False):
        """Attach to a running service, or start the entry with the owner's registered command
        (detached). ``project`` is the page it was asked from; an entry whose command names the
        product folder is started for that project. 409: the computer is busy, the reason is in the
        answer; ``anyway`` starts it all the same."""
        return run(services.start, service_id, project, product_of(project), anyway=anyway)

    @app.post("/api/services/{service_id}/stop")
    def stop_service(service_id: str, project: Optional[str] = None):
        """Stops only what BuildBible itself started; anything else is refused."""
        product_of(project)
        return run(services.stop, service_id, project)

    @app.get("/api/services/{service_id}/status")
    def service_status(service_id: str, project: Optional[str] = None):
        """The live state of one entry: only its own address is asked, so the answer does not wait for
        the other programs."""
        product_of(project)
        try:
            return services.status(state_dir, service_id, project)
        except ValueError as exc:
            raise HTTPException(status_code=404 if str(exc).startswith("No service ") else 422, detail=str(exc))

    @app.get("/api/services/{service_id}/log")
    def service_log(service_id: str, project: Optional[str] = None):
        """What the entry wrote since BuildBible last started it: the owner sees why it did not come up."""
        product_of(project)
        try:
            return {"lines": services.log_tail(state_dir, service_id, project)}
        except ValueError as exc:
            raise HTTPException(status_code=404 if str(exc).startswith("No service ") else 422, detail=str(exc))

    @app.get("/api/services/{service_id}/embed")
    def service_embed(service_id: str, request: Request):
        """Whether the entry's page can be shown inside the Studio (a program may forbid it)."""
        try:
            return services.embed_check(state_dir, service_id, f"{request.url.scheme}://{request.url.netloc}")
        except ValueError as exc:
            raise HTTPException(status_code=404 if str(exc).startswith("No service ") else 422, detail=str(exc))

    @app.get("/api/programs/openers")
    def program_openers():
        """The programs of this computer that open files of a project: «Открыть в …» is offered only for these."""
        return {"programs": opening.openers(state_dir)}

    @app.post("/api/connected/{project_id}/open-outside")
    def open_outside(project_id: str, body: OpenOutside):
        """Open a file of the project in a program of this computer, or show it in its folder. 409: the computer is busy, the reason is in
        the answer; ``anyway`` opens it all the same. Only the Studio of this computer: neither a phone nor the site has this address."""
        from .connected_routes import _companion
        root = product_of(project_id) if body.root == "product" else _companion(proj_service, project_id)
        try:
            file = viewer_files.resolve(root, body.path)
            if not body.program:
                return opening.show_in_folder(file)
            return opening.open_in(state_dir, body.program, file, body.anyway, keeper=root if body.root == "companion" else None)
        except services.ComputerBusy as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/programs/catalog")
    def program_catalog(project: Optional[str] = None):
        """BuildBible's catalog of programs with what is known here: found on this computer or not,
        already on the project's page or not."""
        product_of(project)
        try:
            return {"programs": services.catalog_overview(state_dir, project),
                    "own": services.own_overview(state_dir, project) if project else []}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/stubs")
    def future_tools(place: Optional[str] = None):
        """Stubs of tools and features BuildBible does not have yet: a mock-up of each screen, what it
        will do and the cards that will build it (``catalog/stubs.json``). Nothing on them runs."""
        from ..onboarding import stubs
        try:
            return stubs.listing(place)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/stubs/in-work")
    def who_makes_what(asked: bool = False):
        """Which future tools somebody already makes: open reports of the public repository. ``asked``: a person pressed
        the button, so GitHub is asked even when the owner has turned its regular questions off."""
        from ..onboarding import in_work
        return in_work.listing(state_dir, asked)

    @app.post("/api/services/from-catalog", status_code=201)
    def add_catalog_program(req: FromCatalog):
        """Put a catalog program on a project's page. The description is the catalog's and the file is
        the one BuildBible finds by the catalog's rules (or the one the owner stated earlier)."""
        product_of(req.project)
        try:
            services.add_from_catalog(state_dir, req.catalog, req.catalog, req.project)
            return services.status(state_dir, req.catalog, req.project)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        finally:
            machine.forget_cache()

    @app.post("/api/services/{service_id}/bind")
    def bind_service(service_id: str, project: str):
        """Put an entry the owner already registered on one more project's page."""
        product_of(project)
        return run(services.bind, service_id, project)

    @app.post("/api/services/{service_id}/unbind")
    def unbind_service(service_id: str, project: str):
        """Take an entry off one project's page; the entry goes away with its last project."""
        product_of(project)
        return run(services.unbind, service_id, project)

    @app.post("/api/services/{service_id}/free")
    def free_service(service_id: str):
        """Asks a running service to release video memory (the owner's registered request)."""
        return run(services.free, service_id)
