"""FastAPI HTTP application for BuildBible Studio and API."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import FastAPI, HTTPException, Query, Body, Header, Request, status
import os
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel

from .. import __version__
from ..core.models import (
    ProjectKind,
    TaskStatus,
    Actor,
    ActorRole,
    ProjectObject,
    ObjectRevision,
    Annotation,
    ReviewPackage,
    ReviewStatus,
    VerdictDecision,
    Source,
    AuthorityLevel,
    Question,
    QuestionKind,
    QuestionStatus,
    Decision,
    DecisionStatus,
    ECCSkill,
)
from ..core.exceptions import (
    ProjectNotFoundError,
    ProjectAlreadyExistsError,
    ProjectCollisionError,
    TaskConflictError,
    KitApplicationError,
    WriteScopeCollisionError,
    RunNotFoundError,
    OptimisticLockError,
    UnauthorizedOwnerActionError,
    InvalidPathOrIdentifierError,
    PipelineExecutionError,
)
from ..core.auth import LocalSessionManager
from ..onboarding import owner_words
from .security import (SecurityGateMiddleware, OWNER_COOKIE, OWNER_HEADER, LOOPBACK_CLIENTS, SIGN_IN_HINT,
                       owner_cookie, set_owner_cookies)

FILE_KINDS = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".html": "text/html", ".json": "application/json",
              ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml", ".webp": "image/webp", ".jpg": "image/jpeg",
              ".png": "image/png", ".ico": "image/x-icon", ".mp4": "video/mp4", ".mp3": "audio/mpeg"}
OWNER_COOKIE_MAX_AGE = 30 * 24 * 3600  # sign in once per browser, stay signed in for 30 days
from ..tracks.api import router as production_tracks_router
from ..storage.safe_io import validate_safe_id, safe_resolve_path, is_inside, atomic_write_file_cas, calc_file_sha256
from ..services.mesh_inspector import parse_glb_mesh_stats
from ..core.kits import AVAILABLE_KITS
from ..storage.db import DatabaseManager, get_default_db_path
from ..storage.project_store import ProjectStore
from ..services.project_service import ProjectService
from ..services.task_service import TaskService
from ..services.hub_adapter import HubAdapter
from ..services.runner_service import RunnerService
from ..services.event_bus import EventBus
from ..services.tool_discovery_service import ToolDiscoveryService
from ..services.object_service import ObjectService
from ..services.character_service import CharacterRigService, resolve_character_model_path
from ..services.bible_service import BibleService
from ..services.canon_sync_service import CanonSyncService
from ..services.external_project_adapter import ExternalProjectAdapter
from ..services.ecc_service import ECCSkillRanker, ECCToolSynthesizer
from ..services.review_capture_service import ReviewCaptureService
from ..services.motion_service import MotionService



class BoneSubsetRequest(BaseModel):
    selected_bones: List[str] = []
    model_path: str = "assets/models/character_test.glb"


class RegisterSourceRequest(BaseModel):
    source_id: str
    name: str
    uri_or_path: str
    type: str = "local_dir"
    authority: AuthorityLevel = AuthorityLevel.CANONICAL
    is_private: bool = False


class CreateQuestionRequest(BaseModel):
    id: str
    title: str
    kind: QuestionKind = QuestionKind.QUESTION
    domain: str = "general"
    description: str = ""
    options: Optional[List[str]] = None
    source_path: Optional[str] = None
    source_sha: Optional[str] = None
    source_offset: Optional[int] = None
    source_quote: Optional[str] = None
    context_before: Optional[str] = None
    context_after: Optional[str] = None


class AnswerQuestionRequest(BaseModel):
    answer: str
    actor_id: str = "owner"


class ApplyQuestionRequest(BaseModel):
    applied_files: List[str]
    actor_id: str = "agent"


class CreateDecisionRequest(BaseModel):
    id: str
    title: str
    context: str
    decision: str
    consequences: str = ""
    supersedes: Optional[List[str]] = None
    actor_id: str = "owner"


class AuditExternalProjectRequest(BaseModel):
    project_path: str
    project_id: Optional[str] = None
    # Owner-assigned policy from the project registry, e.g. "last". The core
    # never infers it from a project's name.
    migration_policy: Optional[str] = None


class RankSkillsRequest(BaseModel):
    query: str
    skills: Optional[List[ECCSkill]] = None
    top_k: int = 5


class RecordExecutionRequest(BaseModel):
    command: str
    exit_code: int = 0
    cwd: Optional[str] = None
    project_id: Optional[str] = None


# DTO Models
class CreateProjectRequest(BaseModel):
    id: str
    name: str
    root_path: str
    kind: ProjectKind = ProjectKind.GENERIC
    description: str = ""
    kits: Optional[List[str]] = None


class ApplyKitRequest(BaseModel):
    kit_id: str


class CreateTaskRequest(BaseModel):
    title: str
    acceptance_criteria: str = ""
    intent: str = ""
    weight: float = 1.0


class UpdateStageRequest(BaseModel):
    is_completed: bool
    evidence_summary: Optional[str] = None


class UpdateTaskStatusRequest(BaseModel):
    status: TaskStatus
    actor_role: Optional[ActorRole] = None
    actor_id: Optional[str] = None


class SaveFileContentRequest(BaseModel):
    path: str
    content: str
    expected_sha256: Optional[str] = None


class AddStageRequest(BaseModel):
    name: str
    criteria: str = ""
    weight: float = 1.0


class TaskNoteRequest(BaseModel):
    note: Optional[str] = None
    text: Optional[str] = None
    actor_id: Optional[str] = None
    author: Optional[str] = None


class TaskMoveRequest(BaseModel):
    direction: str = "up"


class CreateDocumentRequest(BaseModel):
    path: str
    title: str = ""
    content: str = ""


class StartRunRequest(BaseModel):
    actor_id: str = "agent"
    stage_id: Optional[str] = None
    write_scope: Optional[List[str]] = None
    lease_seconds: int = 60
    command: Optional[List[str]] = None
    attempt: int = 1
    generation: int = 1
    fencing_token: Optional[str] = None


class CompleteRunRequest(BaseModel):
    actor_id: str
    exit_code: int = 0
    result_summary: str = ""
    artifacts: Optional[List[str]] = None
    fencing_token: Optional[str] = None
    verify_artifacts_exist: bool = False


class HeartbeatRunRequest(BaseModel):
    actor_id: str
    additional_seconds: int = 60
    fencing_token: Optional[str] = None


class CancelRunRequest(BaseModel):
    actor_id: str = "agent"
    reason: str = "Run cancelled"


class ExecuteToolRequest(BaseModel):
    args: List[str] = []
    cwd: Optional[str] = None
    timeout_seconds: int = 30
    project_id: Optional[str] = None


class CreateObjectRequest(BaseModel):
    object_id: str
    name: str
    kind: str = "asset_3d"
    description: str = ""


class CreateRevisionRequest(BaseModel):
    source_path: str
    preview_path: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class CreateAnnotationRequest(BaseModel):
    content: str
    revision_id: Optional[str] = None
    target_type: str = "general"
    coordinates: Optional[Dict[str, Any]] = None
    author: str = "user"


class CreateReviewPackageRequest(BaseModel):
    revision_id: str
    title: str
    summary: str = ""
    checks: Optional[List[Dict[str, Any]]] = None


class SubmitVerdictRequest(BaseModel):
    decision: str  # "approved" | "changes_requested" | "provisional" | "rejected"
    comment: str = ""
    actor_id: Optional[str] = None
    role: Optional[ActorRole] = None


class CreateReviewCaptureRequest(BaseModel):
    cameras: Optional[List[str]] = None
    timestamps: Optional[List[float]] = None
    renderer_mode: str = "pbr"
    package_id: Optional[str] = None


class EvaluateTransitionRequest(BaseModel):
    source_clip: str
    target_clip: str
    duration_sec: float = 0.5
    elapsed_sec: float = 0.25
    curve: str = "smoothstep"


def create_app(
    db_path: Optional[Path] = None,
    allowed_hosts: Optional[List[str]] = None,
    *,
    mobile_origin: Optional[str] = None,
    mobile_only: bool = False,
) -> FastAPI:
    app = FastAPI(
        title="BuildBible Studio",
        description="Universal Autonomous Project Workspace API",
        version=__version__
    )


    # Local authentication and session manager (BB-02)
    # The owner token is kept in the state directory, so a browser signs in once and stays signed in.
    session_mgr = LocalSessionManager(
        state_dir=Path(db_path).parent if db_path else get_default_db_path().parent)
    app.state.session_mgr = session_mgr
    # No CORS: the Studio is served same-origin. The gate requires an owner
    # session for every /api route and checks Host/Origin.
    from .mobile_device import Devices, MobileGate, register_mobile_routes

    if mobile_only and not mobile_origin:
        raise ValueError("Для входа с телефона нужен HTTPS-адрес шлюза")
    devices = Devices(Path(db_path or get_default_db_path()).parent, mobile_origin) if mobile_origin else None
    # An order sent again with the same key gets its first answer (V-112); inside the gate, so only the owner's
    # orders reach it.
    from .idempotency import IdempotentOrders
    app.add_middleware(IdempotentOrders, folder=Path(db_path or get_default_db_path()).parent / "orders")
    if mobile_only:
        app.add_middleware(MobileGate, devices=devices)
    else:
        app.add_middleware(SecurityGateMiddleware, session_mgr=session_mgr, allowed_hosts=allowed_hosts)
    app.include_router(production_tracks_router)

    @app.exception_handler(UnauthorizedOwnerActionError)
    def handle_unauthorized_owner(request: Request, exc: UnauthorizedOwnerActionError):
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(StarletteHTTPException)
    async def handle_refusal(request: Request, exc: StarletteHTTPException):
        # The services answer agents in English; the person at the Studio reads the same refusal in his language.
        return await http_exception_handler(request, StarletteHTTPException(exc.status_code, owner_words.said(exc.detail), exc.headers))

    @app.exception_handler(InvalidPathOrIdentifierError)
    def handle_invalid_path(request: Request, exc: InvalidPathOrIdentifierError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(OptimisticLockError)
    def handle_optimistic_lock(request: Request, exc: OptimisticLockError):
        return JSONResponse(
            status_code=409,
            content={
                "detail": {
                    "error": "ConflictError",
                    "message": str(exc),
                    "current_sha256": exc.current_sha256,
                    "expected_sha256": exc.expected_sha256,
                    **({"conflict_draft": exc.conflict_draft}
                       if hasattr(exc, "conflict_draft") else {}),
                }
            },
        )

    def resolve_verified_actor(
        request: Optional[Request] = None,
        x_owner_token: Optional[str] = None,
        declared_actor_id: Optional[str] = None,
        declared_role: Optional[ActorRole] = None,
    ) -> Actor:
        if mobile_only:
            raise UnauthorizedOwnerActionError("Выполните эту операцию в Студии на ПК")
        token = x_owner_token
        if not token and request:
            token = request.headers.get("X-BuildBible-Owner-Token")
            if not token:
                token = owner_cookie(request, session_mgr)

        # A loopback address alone never grants the owner role.
        return session_mgr.resolve_actor(
            token=token,
            declared_actor_id=declared_actor_id,
            declared_role=declared_role
        )

    # Initialize components
    db_mgr = DatabaseManager(db_path)
    proj_store = ProjectStore(db_mgr)
    proj_service = ProjectService(proj_store)
    task_service = TaskService(proj_store)
    runner_service = RunnerService(db_mgr, task_service)
    event_bus = EventBus(db_mgr)
    hub_adapter = HubAdapter(proj_service, task_service)
    tool_service = ToolDiscoveryService()
    object_service = ObjectService(proj_store)
    character_service = CharacterRigService(proj_store)
    review_capture_service = ReviewCaptureService(proj_store, object_service)
    motion_service = MotionService()
    bible_service = BibleService(proj_store)
    canon_service = CanonSyncService(proj_service, bible_service)
    external_adapter = ExternalProjectAdapter()
    ecc_ranker = ECCSkillRanker()
    ecc_synthesizer = ECCToolSynthesizer(db_mgr)

    # Python takes the kinds of files from the registry of Windows: a clean one has no .webp, and some programs call .js plain
    # text, which a browser then refuses to run. The kinds the Studio gives out are named here, the same on every computer.
    for ending, kind in FILE_KINDS.items():
        mimetypes.add_type(kind, ending)
    # Web UI path
    web_dir = Path(__file__).parent.parent / "web"
    if web_dir.exists():
        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")
    register_mobile_routes(app, devices, web_dir, mobile_only, Path(db_path or get_default_db_path()).parent)

    @app.middleware("http")
    async def revalidate_studio_files(request: Request, call_next):
        # After an update the browser must not keep the old Studio: it asks the
        # server each time and gets "not modified" while the files are the same.
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/", include_in_schema=False)
    async def serve_index():
        index_file = web_dir / "index.html"
        if index_file.exists():
            return FileResponse(index_file)
        return {"status": "ok", "message": "BuildBible API is running."}

    @app.get("/api/session")
    def get_session_info(
        request: Request,
        x_buildbible_owner_token: Optional[str] = Header(None, alias="X-BuildBible-Owner-Token")
    ):
        """Reports the caller's role. Never returns the owner token."""
        if mobile_only:
            return {"authenticated": True, "is_owner": False, "role": "device", "mobile": True,
                    "actor_id": request.state.mobile_device, "extensions": [], "local_signin": False}
        token = x_buildbible_owner_token or owner_cookie(request, session_mgr)
        is_owner = session_mgr.verify_owner_token(token)
        if getattr(request.state, "public_gateway", False):
            return {"authenticated": is_owner, "is_owner": is_owner, "role": "owner" if is_owner else "anonymous",
                    "actor_id": "owner" if is_owner else None,
                    "extensions": list(app.state.extensions) if is_owner else [],
                    "local_signin": False, "public_gateway": True}
        return {
            "authenticated": is_owner,
            "is_owner": is_owner,
            "role": "owner" if is_owner else "anonymous",
            "actor_id": "owner" if is_owner else None,
            "extensions": list(app.state.extensions) if is_owner else [],
            # the owner allowed signing in from this computer without the launcher (POST /auth/local)
            "local_signin": session_mgr.local_signin_enabled(),
        }

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/auth/bootstrap", include_in_schema=False)
    def auth_bootstrap(code: Optional[str] = Query(None)):
        """Exchanges the launcher's one-time code for an HttpOnly owner cookie."""
        if not session_mgr.consume_bootstrap_code(code):
            return Response(
                "Ссылка входа недействительна или уже использована. " + SIGN_IN_HINT,
                status_code=403, media_type="text/plain; charset=utf-8")
        return set_owner_cookies(RedirectResponse("/", status_code=303), session_mgr, OWNER_COOKIE_MAX_AGE)

    @app.post("/auth/local", include_in_schema=False)
    def auth_local(request: Request):
        """Signs this browser in without the launcher — only when the owner turned that on for this
        computer (``buildbible local-signin on``; never over HTTP). Then being on this computer is enough:
        the Studio's own page, opened in a browser here, asks and gets the owner cookie.

        A page of another site cannot use it: its request is not same-origin (browsers set
        ``Sec-Fetch-Site`` themselves), and the Host guard stops a rebound name. Any PROGRAM on this
        computer can — that is exactly what the owner agreed to by turning it on.
        """
        client = request.client.host if request.client else ""
        if not session_mgr.local_signin_enabled():
            return JSONResponse({"detail": "Вход без ярлыка на этом компьютере не включён"}, status_code=403)
        if client not in LOOPBACK_CLIENTS or request.headers.get("sec-fetch-site") != "same-origin":
            return JSONResponse({"detail": "Только страница самой Студии на этом компьютере"}, status_code=403)
        return set_owner_cookies(Response(status_code=204), session_mgr, OWNER_COOKIE_MAX_AGE)

    @app.post("/auth/bootstrap-code", include_in_schema=False)
    def auth_bootstrap_code(request: Request):
        """A fresh one-time login code for the launcher of a Studio that is already running.

        Needs the owner token (the launcher reads it from the user-only file in the state directory),
        a loopback client and no browser Origin, so no web page can ask for it.
        """
        client = request.client.host if request.client else ""
        if client not in LOOPBACK_CLIENTS or request.headers.get("origin"):
            return JSONResponse({"detail": "Only the launcher on this computer may ask for a code"}, status_code=403)
        if not session_mgr.verify_owner_token(request.headers.get(OWNER_HEADER)):
            return JSONResponse({"detail": "Invalid owner token"}, status_code=401)
        return {"code": session_mgr.issue_bootstrap_code(), "ttl_seconds": session_mgr.BOOTSTRAP_TTL_SECONDS}

    @app.post("/api/session/logout-everywhere")
    def logout_everywhere():
        """Owner only (the security gate): the owner token changes, so every browser is signed out."""
        session_mgr.rotate_owner_token()
        response = JSONResponse({"signed_out": True})
        for name in dict.fromkeys((session_mgr.cookie_name, OWNER_COOKIE)):
            response.delete_cookie(name, path="/")
        return response

    # --- Project Endpoints ---

    @app.get("/api/projects")
    def list_projects():
        projects = proj_service.list_projects()
        return [p.model_dump(mode="json") for p in projects]

    @app.post("/api/projects", status_code=status.HTTP_201_CREATED)
    def create_project(req: CreateProjectRequest):
        try:
            p = proj_service.create_project(
                project_id=req.id,
                name=req.name,
                root_path=req.root_path,
                kind=req.kind,
                description=req.description,
                kits=req.kits
            )
            return p.model_dump(mode="json")
        except ProjectAlreadyExistsError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectCollisionError as e:
            raise HTTPException(status_code=409, detail=str(e))
        except KitApplicationError as e:
            raise HTTPException(status_code=422, detail=str(e))

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: str):
        try:
            validate_safe_id(project_id)
            p = proj_service.get_project(project_id)
            return p.model_dump(mode="json")
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/kits")
    def apply_kit(project_id: str, req: ApplyKitRequest):
        try:
            validate_safe_id(project_id)
            p = proj_service.apply_kit(project_id, req.kit_id)
            return p.model_dump(mode="json")
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except (ProjectNotFoundError, KitApplicationError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/kits")
    def list_kits():
        return [
            {
                "kit_id": k.kit_id,
                "name": k.name,
                "version": k.version,
                "description": k.description,
                "standard_directories": k.standard_directories,
                "template_files": [t.relative_path for t in k.template_files]
            }
            for k in AVAILABLE_KITS.values()
        ]

    @app.get("/api/projects/{project_id}/files")
    def list_project_files(project_id: str):
        try:
            validate_safe_id(project_id)
            p = proj_service.get_project(project_id)
            root = Path(p.root_path)
            files = []
            if root.exists():
                for item in root.rglob("*"):
                    # Skip hidden directories except .buildbible
                    if any(part.startswith(".") and part != ".buildbible" for part in item.parts):
                        continue
                    if "node_modules" in item.parts or "__pycache__" in item.parts:
                        continue
                    rel = item.relative_to(root).as_posix()
                    files.append({
                        "path": rel,
                        "name": item.name,
                        "is_dir": item.is_dir(),
                        "size": item.stat().st_size if item.is_file() else None
                    })
            return files
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/projects/{project_id}/files/content")
    def get_file_content(project_id: str, path: str = Query(...)):
        try:
            validate_safe_id(project_id)
            p = proj_service.get_project(project_id)
            root = Path(p.root_path).resolve()
            target = safe_resolve_path(root, path)
            if not target.exists() or not target.is_file():
                raise HTTPException(status_code=404, detail="File not found")
            raw_bytes = target.read_bytes()
            sha256 = hashlib.sha256(raw_bytes).hexdigest()
            has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
            eol = "CRLF" if b"\r\n" in raw_bytes else "LF"
            try:
                content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                content = raw_bytes.decode("utf-8", errors="replace")
            return {
                "path": path,
                "content": content,
                "sha256": sha256,
                "bytes": len(raw_bytes),
                "size": len(raw_bytes),
                "eol": eol,
                "has_bom": has_bom,
                "bom": has_bom,
                "revision": sha256[:12]
            }
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/projects/{project_id}/files/raw")
    def get_raw_file(project_id: str, path: str = Query(...)):
        try:
            validate_safe_id(project_id)
            p = proj_service.get_project(project_id)
            root = Path(p.root_path).resolve()
            target = safe_resolve_path(root, path)
            if not target.exists() or not target.is_file():
                raise HTTPException(status_code=404, detail="File not found")
            ext = target.suffix.lower()
            media_type = "model/gltf-binary" if ext == ".glb" else ("model/gltf+json" if ext == ".gltf" else None)
            return FileResponse(target, media_type=media_type)
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/projects/{project_id}/assets/3d")
    def list_3d_assets(project_id: str):
        try:
            p = proj_service.get_project(project_id)
            root = Path(p.root_path)
            if not root.exists():
                return []
            EXTS = {".glb", ".gltf", ".fbx", ".obj"}
            assets = []
            EXCLUDED_DIRS = {"node_modules", ".git", "__pycache__", ".buildbible", "venv"}
            for item in root.rglob("*"):
                if item.is_file() and item.suffix.lower() in EXTS:
                    parts = item.relative_to(root).parts
                    if any(part in EXCLUDED_DIRS for part in parts[:-1]):
                        continue
                    assets.append({
                        "path": item.relative_to(root).as_posix(),
                        "name": item.name,
                        "size": item.stat().st_size,
                        "ext": item.suffix.lower()
                    })
            return assets
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/projects/{project_id}/documents")
    def list_project_documents(project_id: str, mode: str = "canonical"):
        try:
            p = proj_service.get_project(project_id)
            root = Path(p.root_path)
            if not root.exists():
                return []

            documents = []
            EXCLUDED_DIRS = {
                "external", "node_modules", "tests", "__pycache__",
                ".buildbible", ".git", "backups", "dist", "build", "venv"
            }

            for item in root.rglob("*.md"):
                parts = item.relative_to(root).parts
                if mode == "canonical" and any(part in EXCLUDED_DIRS for part in parts[:-1]):
                    continue
                rel = item.relative_to(root).as_posix()

                if len(parts) == 1:
                    category = "Основные"
                elif parts[0] == "docs":
                    category = f"docs / {parts[1]}" if len(parts) > 2 else "docs"
                elif parts[0] in ("knowledge", "references"):
                    category = parts[0]
                else:
                    category = parts[0]

                documents.append({
                    "path": rel,
                    "title": item.stem.replace("_", " ").title(),
                    "category": category,
                    "size": item.stat().st_size
                })

            def sort_key(doc):
                cat = doc["category"]
                p = doc["path"]
                if p in ("README.md", "PLAN.md", "TASKS.md", "AGENTS.md"):
                    return (0, p)
                if cat.startswith("docs"):
                    return (1, p)
                return (2, p)

            documents.sort(key=sort_key)
            return documents
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.put("/api/projects/{project_id}/files/content")
    def save_file_content(project_id: str, req: SaveFileContentRequest):
        try:
            validate_safe_id(project_id)
            p = proj_service.get_project(project_id)
            root = Path(p.root_path).resolve()
            target = safe_resolve_path(root, req.path)

            new_sha = atomic_write_file_cas(
                file_path=target,
                content=req.content,
                expected_sha256=req.expected_sha256
            )
            raw_bytes = req.content.encode("utf-8")
            eol = "CRLF" if "\r\n" in req.content else "LF"

            event_bus.publish_event(
                project_id=project_id,
                actor_id="user_editor",
                event_type="document_edited",
                payload={"path": req.path, "bytes": len(raw_bytes), "sha256": new_sha}
            )
            return {
                "status": "saved",
                "path": req.path,
                "size": len(raw_bytes),
                "bytes": len(raw_bytes),
                "sha256": new_sha,
                "new_sha256": new_sha,
                "eol": eol,
                "has_bom": False,
                "revision": new_sha[:12]
            }
        except OptimisticLockError as e:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": "ConflictError",
                    "message": str(e),
                    "current_sha256": e.current_sha256,
                    "expected_sha256": e.expected_sha256
                }
            )
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/projects/{project_id}/graph")
    def get_project_graph(project_id: str):
        try:
            p = proj_service.get_project(project_id)
            tasks = task_service.list_tasks(project_id)

            lines = [
                "graph TD",
                f'  P["Проект: {p.name}<br/>({p.kind.value})"]'
            ]

            for idx, k in enumerate(p.kits):
                kid = f"K_{idx}"
                lines.append(f'  {kid}["Комплект: {k}"]')
                lines.append(f"  P --> {kid}")

            if tasks:
                lines.append('  TS["Очередь задач"]')
                lines.append("  P --> TS")
                for t_idx, t in enumerate(tasks[:6]):
                    tid = f"T_{t_idx}"
                    status_label = t.status.value.upper()
                    clean_title = t.title.replace('"', "'")[:30]
                    lines.append(f'  {tid}["{clean_title}<br/>[{status_label}]"]')
                    lines.append(f"  TS --> {tid}")

            mermaid_code = "\n".join(lines)

            # Structured DAG for interactive visual node canvas
            dag_nodes = [
                {
                    "id": "node_proj_root",
                    "type": "project",
                    "title": p.name,
                    "kind": p.kind.value,
                    "kits": p.kits,
                    "root_path": p.root_path,
                    "x": 40,
                    "y": 140
                }
            ]
            dag_edges = []

            for idx, k in enumerate(p.kits):
                kid = f"node_kit_{idx}"
                dag_nodes.append({
                    "id": kid,
                    "type": "kit",
                    "kit_id": k,
                    "title": f"Комплект: {k}",
                    "x": 280,
                    "y": 50 + idx * 130
                })
                dag_edges.append({
                    "from": "node_proj_root",
                    "from_socket": "kits",
                    "to": kid,
                    "to_socket": "project"
                })

            for t_idx, t in enumerate(tasks):
                tid = f"node_task_{t.id}"
                col = t_idx // 3
                row = t_idx % 3
                dag_nodes.append({
                    "id": tid,
                    "type": "task",
                    "task_id": t.id,
                    "title": t.title,
                    "status": t.status.value,
                    "intent": t.intent,
                    "acceptance_criteria": t.acceptance_criteria,
                    "weight": t.weight,
                    "stages_count": len(t.stages) if t.stages else 0,
                    "stages_completed": len([s for s in t.stages if s.is_completed]) if t.stages else (1 if t.status.value == "done" else 0),
                    "x": 520 + col * 250,
                    "y": 40 + row * 160
                })
                # BB-24: Only explicit declared dependencies form DAG edges (no artificial queue adjacency)
                declared_deps = list(t.dependencies or [])
                if not declared_deps:
                    ext_deps = t.extensions.get("depends_on") or t.extensions.get("dependencies")
                    if isinstance(ext_deps, list):
                        declared_deps.extend(ext_deps)
                    elif isinstance(ext_deps, str):
                        declared_deps.append(ext_deps)

                if declared_deps:
                    for dep_id in declared_deps:
                        dag_edges.append({
                            "from": f"node_task_{dep_id}",
                            "from_socket": "unlocks",
                            "to": tid,
                            "to_socket": "requires"
                        })
                else:
                    dag_edges.append({
                        "from": "node_proj_root",
                        "from_socket": "tasks",
                        "to": tid,
                        "to_socket": "requires"
                    })

            return {
                "project_id": project_id,
                "mermaid": mermaid_code,
                "dag": {
                    "nodes": dag_nodes,
                    "edges": dag_edges
                }
            }
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # --- Tasks Endpoints ---

    @app.get("/api/projects/{project_id}/tasks")
    def list_tasks(project_id: str):
        try:
            tasks = task_service.list_tasks(project_id)
            return [t.model_dump(mode="json") for t in tasks]
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/tasks", status_code=status.HTTP_201_CREATED)
    def create_task(project_id: str, req: CreateTaskRequest):
        try:
            t = task_service.create_task(
                project_id=project_id,
                title=req.title,
                acceptance_criteria=req.acceptance_criteria,
                intent=req.intent,
                weight=req.weight
            )
            return t.model_dump(mode="json")
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.put("/api/projects/{project_id}/tasks/{task_id}/stages/{stage_id}")
    @app.post("/api/projects/{project_id}/tasks/{task_id}/stages/{stage_id}")
    def update_stage(project_id: str, task_id: str, stage_id: str, req: UpdateStageRequest):
        try:
            t = task_service.update_stage(
                project_id=project_id,
                task_id=task_id,
                stage_id=stage_id,
                is_completed=req.is_completed,
                evidence_summary=req.evidence_summary
            )
            return t.model_dump(mode="json")
        except (ProjectNotFoundError, TaskConflictError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.put("/api/projects/{project_id}/tasks/{task_id}")
    @app.patch("/api/projects/{project_id}/tasks/{task_id}")
    @app.put("/api/projects/{project_id}/tasks/{task_id}/status")
    @app.patch("/api/projects/{project_id}/tasks/{task_id}/status")
    @app.post("/api/projects/{project_id}/tasks/{task_id}/status")
    def update_task_status(
        project_id: str,
        task_id: str,
        req: UpdateTaskStatusRequest,
        request: Request,
        x_owner_token: Optional[str] = Header(None, alias="X-BuildBible-Owner-Token")
    ):
        try:
            validate_safe_id(project_id)
            validate_safe_id(task_id)
            actor = resolve_verified_actor(
                request=request,
                x_owner_token=x_owner_token,
                declared_actor_id=req.actor_id,
                declared_role=req.actor_role
            )
            t = task_service.update_task_status(
                project_id=project_id,
                task_id=task_id,
                new_status=req.status,
                actor=actor
            )
            return t.model_dump(mode="json")
        except UnauthorizedOwnerActionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ProjectNotFoundError, TaskConflictError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/tasks/{task_id}/stages", status_code=status.HTTP_201_CREATED)
    def add_task_stage(project_id: str, task_id: str, req: AddStageRequest):
        try:
            validate_safe_id(project_id)
            validate_safe_id(task_id)
            t = task_service.add_stage_to_task(
                project_id=project_id,
                task_id=task_id,
                name=req.name,
                criteria=req.criteria,
                weight=req.weight
            )
            return t.model_dump(mode="json")
        except (ProjectNotFoundError, TaskConflictError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/tasks/{task_id}/notes")
    def add_task_note(project_id: str, task_id: str, req: TaskNoteRequest):
        try:
            validate_safe_id(project_id)
            validate_safe_id(task_id)
            text = req.note or req.text or ""
            author = req.actor_id or req.author or "owner"
            t = task_service.append_task_note(
                project_id=project_id,
                task_id=task_id,
                note=text,
                actor_id=author
            )
            return t.model_dump(mode="json")
        except (ProjectNotFoundError, TaskConflictError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/tasks/{task_id}/move")
    def move_task(project_id: str, task_id: str, req: TaskMoveRequest):
        try:
            tasks = task_service.reorder_task(
                project_id=project_id,
                task_id=task_id,
                direction=req.direction
            )
            return [t.model_dump(mode="json") for t in tasks]
        except (ProjectNotFoundError, TaskConflictError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/documents", status_code=status.HTTP_201_CREATED)
    def create_document(project_id: str, req: CreateDocumentRequest):
        try:
            p = proj_service.get_project(project_id)
            root = Path(p.root_path).resolve()
            rel_path = req.path.strip().lstrip("/")
            if not rel_path.endswith(".md"):
                rel_path += ".md"
            target = (root / rel_path).resolve()
            if not is_inside(target, root):
                raise HTTPException(status_code=403, detail="Access denied")
            if target.exists():
                raise HTTPException(status_code=409, detail=f"File '{rel_path}' already exists")
            target.parent.mkdir(parents=True, exist_ok=True)
            content = req.content if req.content else f"# {req.title or target.stem.replace('_', ' ').title()}\n\n"
            target.write_text(content, encoding="utf-8")
            event_bus.publish_event(
                project_id=project_id,
                actor_id="user_editor",
                event_type="document_created",
                payload={"path": rel_path, "bytes": len(content.encode("utf-8"))}
            )
            return {"status": "created", "path": rel_path, "size": len(content)}
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))


    # --- Runner & Execution Endpoints ---

    @app.post("/api/projects/{project_id}/tasks/{task_id}/runs", status_code=status.HTTP_201_CREATED)
    def start_task_run(project_id: str, task_id: str, req: StartRunRequest):
        try:
            run = runner_service.start_run(
                project_id=project_id,
                task_id=task_id,
                actor_id=req.actor_id,
                write_scope=req.write_scope,
                lease_seconds=req.lease_seconds,
                stage_id=req.stage_id,
                command=req.command,
                attempt=req.attempt,
                generation=req.generation,
                fencing_token=req.fencing_token
            )
            return run.model_dump(mode="json")
        except WriteScopeCollisionError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.get("/api/projects/{project_id}/tasks/{task_id}/runs")
    def list_task_runs(project_id: str, task_id: str):
        runs = runner_service.list_task_runs(project_id, task_id)
        return [r.model_dump(mode="json") for r in runs]

    @app.post("/api/runs/{run_id}/heartbeat")
    def run_heartbeat(run_id: str, req: HeartbeatRunRequest):
        try:
            run = runner_service.heartbeat(run_id, req.actor_id, req.additional_seconds, fencing_token=req.fencing_token)
            return run.model_dump(mode="json")
        except (RunNotFoundError, WriteScopeCollisionError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/runs/{run_id}/complete")
    def complete_run(run_id: str, req: CompleteRunRequest):
        try:
            run = runner_service.complete_run(
                run_id=run_id,
                actor_id=req.actor_id,
                exit_code=req.exit_code,
                result_summary=req.result_summary,
                artifacts=req.artifacts,
                fencing_token=req.fencing_token,
                verify_artifacts_exist=req.verify_artifacts_exist
            )
            return run.model_dump(mode="json")
        except RunNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except WriteScopeCollisionError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/runs/{run_id}/cancel")
    def cancel_run(run_id: str, req: CancelRunRequest):
        try:
            run = runner_service.cancel_run(run_id, req.actor_id, req.reason)
            return run.model_dump(mode="json")
        except RunNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except WriteScopeCollisionError as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/runner/recover")
    def recover_runs():
        recovered = runner_service.recover_crashed_runs()
        return {"recovered_count": len(recovered), "recovered_run_ids": recovered}

    @app.get("/api/projects/{project_id}/events")
    def get_events(project_id: str, limit: int = 50, since_event_id: Optional[int] = None):
        events = event_bus.list_events(project_id=project_id, limit=limit, since_event_id=since_event_id)
        return [e.model_dump(mode="json") for e in events]

    # --- Hub Compatibility API ---

    @app.get("/api/hub/projects")
    def hub_list_projects():
        return hub_adapter.get_projects_payload()

    @app.get("/api/hub/projects/{project_id}/tasks")
    def hub_list_tasks(project_id: str, limit: int = 50, offset: int = 0):
        try:
            return hub_adapter.get_tasks_payload(project_id, limit=limit, offset=offset)
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # --- Tool & Dataflow Assembler Execution API ---

    @app.post("/api/projects/{project_id}/pipeline/execute")
    @app.post("/api/projects/{project_id}/pipelines/execute")
    def execute_project_pipeline(project_id: str, payload: Dict[str, Any] = Body(default_factory=dict)):
        try:
            validate_safe_id(project_id)
            p = proj_service.get_project(project_id)
            root = Path(p.root_path).resolve()
            now_str = datetime.now().strftime("%H:%M:%S")

            if "graph" in payload and isinstance(payload["graph"], dict):
                nodes = payload["graph"].get("nodes", [])
                wires = payload["graph"].get("wires", [])
            else:
                nodes = payload.get("nodes", [])
                wires = payload.get("wires", [])

            target_task_id = payload.get("target_task_id")
            model_path_req = payload.get("model_path")

            logs = [
                f"[{now_str}] 🚀 Инициализация выполнения Dataflow-конвейера проекта '{p.name}'..."
            ]

            # 1. Graph verification: empty graph handling (BB-01)
            if not nodes:
                logs.append(f"[{now_str}] ⚠ Ошибка графа: узлы отсутствуют. Конвейер не содержит исполняемых этапов.")
                return {
                    "status": "unsupported",
                    "logs": logs,
                    "evidence": {
                        "verified_at": datetime.now(timezone.utc).isoformat(),
                        "status": "unsupported",
                        "error": "empty_graph",
                        "nodes_executed": 0
                    }
                }

            # 2. Cycle detection & topological sort (BB-01)
            node_ids = {n.get("id") for n in nodes if n.get("id")}
            adj: Dict[str, List[str]] = {nid: [] for nid in node_ids}
            in_degree: Dict[str, int] = {nid: 0 for nid in node_ids}
            for w in wires:
                src = w.get("fromNode") or w.get("from") or w.get("source")
                dst = w.get("toNode") or w.get("to") or w.get("target")
                if src in adj and dst in in_degree:
                    adj[src].append(dst)
                    in_degree[dst] += 1

            queue = [nid for nid, deg in in_degree.items() if deg == 0]
            visited_order: List[str] = []
            while queue:
                curr = queue.pop(0)
                visited_order.append(curr)
                for neighbor in adj[curr]:
                    in_degree[neighbor] -= 1
                    if in_degree[neighbor] == 0:
                        queue.append(neighbor)

            if len(visited_order) < len(node_ids):
                logs.append(f"[{now_str}] ❌ Ошибка топологии графа: обнаружен цикл в соединениях узлов.")
                raise HTTPException(status_code=400, detail="Ошибка топологии графа: обнаружен цикл в соединениях узлов.")

            node_map = {n.get("id"): n for n in nodes}
            pipeline_passed = True
            executed_nodes = 0
            mesh_stats = None
            verified_docs = 0

            # 3. Deterministic Node Execution in Topological Order
            for nid in visited_order:
                n = node_map[nid]
                ntype = str(n.get("type", "unknown")).lower()
                executed_nodes += 1

                # 3A. 3D Model Node / Validator
                if "val" in ntype or "mesh" in ntype or "3d" in ntype or ntype == "validator":
                    target_asset = None
                    node_data = n.get("data") if isinstance(n.get("data"), dict) else {}
                    node_model_path = node_data.get("model_path") or model_path_req
                    if node_model_path:
                        try:
                            cand = safe_resolve_path(root, node_model_path)
                            if cand.exists():
                                target_asset = cand
                        except InvalidPathOrIdentifierError:
                            pass

                    if not target_asset and root.exists():
                        for ext in (".glb", ".gltf"):
                            found = list(root.rglob(f"*{ext}"))
                            if found:
                                target_asset = found[0]
                                break

                    if not target_asset or not target_asset.exists():
                        logs.append(f"[{now_str}] ❌ 3D Валидатор ({nid}): целевой 3D файл не найден")
                        pipeline_passed = False
                        continue

                    # Validate real GLB mesh with true polygon counter
                    try:
                        mesh_stats = parse_glb_mesh_stats(target_asset)
                        tri_count = mesh_stats["triangles"]
                        vert_count = mesh_stats["vertices"]
                        size_kb = round(target_asset.stat().st_size / 1024, 1)
                        logs.append(f"[{now_str}] 📥 Источник 3D ({nid}): файл '{target_asset.relative_to(root).as_posix()}' ({size_kb} KB)")

                        max_budget = n.get("data", {}).get("max_triangles", 50000) if isinstance(n.get("data"), dict) else 50000
                        if tri_count <= max_budget:
                            logs.append(f"[{now_str}] ⚙ 3D Валидатор: полигонаж модели {tri_count} tris, {vert_count} вершин (< {max_budget:,} бюджет)")
                        else:
                            logs.append(f"[{now_str}] ❌ 3D Валидатор: полигонаж {tri_count} tris превышает лимит {max_budget:,} tris!")
                            pipeline_passed = False
                    except Exception as err:
                        logs.append(f"[{now_str}] ❌ 3D Валидатор ({nid}): сбой валидации GLB меша - {err}")
                        pipeline_passed = False

                # 3B. Document & Spec Linting Node
                elif "doc" in ntype or "spec" in ntype or "linter" in ntype:
                    canonical_files = ["README.md", "TASKS.md", "AGENTS.md"]
                    for doc_name in canonical_files:
                        doc_path = root / doc_name
                        if doc_path.exists():
                            verified_docs += 1
                    logs.append(f"[{now_str}] ⚙ Док-линтер ({nid}): верифицировано {verified_docs}/{len(canonical_files)} канонических спецификаций")

                # 3C. Tool Runner Node (Python / Blender / Git)
                elif "tool" in ntype or "python" in ntype or "blender" in ntype:
                    tool_id = "blender" if "blender" in ntype else "python"
                    tool_obj = tool_service.get_tool(tool_id)
                    if tool_obj and tool_obj.is_available:
                        logs.append(f"[{now_str}] 🛠 Tooling ({nid}): инструмент '{tool_id}' активен ({tool_obj.version or 'OK'})")
                    else:
                        logs.append(f"[{now_str}] ⚠ Tooling ({nid}): инструмент '{tool_id}' не обнаружен (unsupported)")
                        pipeline_passed = False

                # 3D. Pass-through structural nodes
                elif "source" in ntype or "sink" in ntype or "project" in ntype or "kit" in ntype:
                    logs.append(f"[{now_str}] 📦 Граф-узел ({nid}): '{n.get('title', nid)}' проверен")

                else:
                    logs.append(f"[{now_str}] ℹ Неподдерживаемый узел ({nid}): тип '{ntype}' помечен как unsupported")
                    pipeline_passed = False

            evidence_summary = {
                "verified_at": datetime.now(timezone.utc).isoformat(),
                "nodes_total": len(nodes),
                "nodes_executed": executed_nodes,
                "project_kind": p.kind.value,
                "mesh_stats": mesh_stats,
                "docs_checked": verified_docs,
                "assets_checked": 1 if mesh_stats else 0,
                "status": "passed" if pipeline_passed else "failed"
            }

            # 4. Explicit Task Attachment (BB-01: Never blindly pollute tasks[0]!)
            if target_task_id:
                tasks = task_service.list_tasks(project_id)
                target_task = next((t for t in tasks if t.id == target_task_id), None)
                if target_task:
                    logs.append(f"[{now_str}] 🎯 Evidence: фиксация доказательств для задачи '{target_task.title}' ({target_task.id})")
                    verdict_msg = "УСПЕШНО" if pipeline_passed else "ОШИБКА"
                    tri_info = f", меш: {mesh_stats['triangles']} tris" if mesh_stats else ""
                    task_service.append_task_note(
                        project_id=project_id,
                        task_id=target_task.id,
                        note=f"Автоматическая верификация конвейера [{verdict_msg}]: {verified_docs} спецификаций{tri_info}.",
                        actor_id="dataflow_pipeline"
                    )

            if pipeline_passed:
                logs.append(f"[{now_str}] ✓ Конвейер успешно завершён. Все соединенные узлы выполнили проверку.")
            else:
                logs.append(f"[{now_str}] ❌ Выполнение конвейера остановлено из-за ошибок или неподдерживаемых узлов.")

            event_bus.publish_event(
                project_id=project_id,
                actor_id="dataflow_assembler",
                event_type="pipeline_executed",
                payload={"verified": pipeline_passed, "executed_nodes": executed_nodes}
            )

            return {
                "status": "success" if pipeline_passed else "failed",
                "passed": pipeline_passed,
                "logs": logs,
                "evidence": evidence_summary
            }
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # --- Tool Discovery & Execution API ---

    @app.get("/api/tools")
    def list_discovered_tools():
        """List all discovered system tools and runtimes."""
        return [t.model_dump() for t in tool_service.list_tools()]

    @app.post("/api/tools/detect")
    def detect_tools():
        """Force re-detection of installed software and runtimes."""
        return [t.model_dump() for t in tool_service.detect_all_tools()]

    @app.post("/api/tools/{tool_id}/execute")
    def execute_tool(
        tool_id: str,
        req: ExecuteToolRequest = Body(default_factory=ExecuteToolRequest),
        request: Request = None,
        x_owner_token: Optional[str] = Header(None, alias="X-BuildBible-Owner-Token")
    ):
        """Execute a discovered tool binary with specified arguments (BB-03)."""
        actor = resolve_verified_actor(
            request=request,
            x_owner_token=x_owner_token,
            declared_role=ActorRole.OWNER
        )
        if actor.role != ActorRole.OWNER:
            raise HTTPException(status_code=403, detail="Unauthorized tool execution: Owner session token required")

        # Arbitrary argument execution stays off until the runner gets operation
        # classes and process-tree control.
        if os.environ.get("BUILDBIBLE_ENABLE_TOOL_EXECUTE") != "1":
            raise HTTPException(status_code=403, detail="Tool execution is disabled. Set BUILDBIBLE_ENABLE_TOOL_EXECUTE=1 to enable it explicitly.")

        if not tool_service.get_tool(tool_id):
            raise HTTPException(status_code=404, detail=f"Tool '{tool_id}' not found")

        proj_root = None
        if req.project_id:
            try:
                p = proj_service.get_project(req.project_id)
                proj_root = p.root_path
            except Exception:
                pass

        res = tool_service.execute_tool(
            tool_id=tool_id,
            args=req.args,
            cwd=req.cwd,
            timeout_seconds=req.timeout_seconds,
            project_root=proj_root
        )
        return res.model_dump()

    # --- Objects, Revisions, Annotations & Review Packages API ---

    @app.get("/api/projects/{project_id}/objects")
    def list_project_objects(project_id: str):
        try:
            objs = object_service.list_objects(project_id)
            return [o.model_dump(mode="json") for o in objs]
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/objects", status_code=status.HTTP_201_CREATED)
    def create_project_object(project_id: str, req: CreateObjectRequest):
        try:
            validate_safe_id(project_id)
            validate_safe_id(req.object_id)
            obj = ProjectObject(
                object_id=req.object_id,
                project_id=project_id,
                name=req.name,
                kind=req.kind,
                description=req.description,
            )
            saved = object_service.save_object(project_id, obj)
            return saved.model_dump(mode="json")
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/projects/{project_id}/objects/{object_id}")
    def get_project_object(project_id: str, object_id: str):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            obj = object_service.get_object(project_id, object_id)
            if not obj:
                raise HTTPException(status_code=404, detail=f"Object '{object_id}' not found")
            return obj.model_dump(mode="json")
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/objects/{object_id}/revisions", status_code=status.HTTP_201_CREATED)
    def create_object_revision(project_id: str, object_id: str, req: CreateRevisionRequest):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            rev = object_service.create_revision(
                project_id=project_id,
                object_id=object_id,
                source_path=req.source_path,
                preview_path=req.preview_path,
                metadata=req.metadata,
            )
            return rev.model_dump(mode="json")
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError, FileNotFoundError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/objects/{object_id}/diff")
    def diff_object_revisions(project_id: str, object_id: str, rev_a: str = Query(...), rev_b: str = Query(...)):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            validate_safe_id(rev_a)
            validate_safe_id(rev_b)
            diff = object_service.diff_revisions(
                project_id=project_id,
                object_id=object_id,
                rev_id_a=rev_a,
                rev_id_b=rev_b,
            )
            return diff
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/objects/{object_id}/revisions/{revision_id}/content")
    def get_object_revision_content(project_id: str, object_id: str, revision_id: str):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            validate_safe_id(revision_id)
            content_bytes = object_service.get_revision_content(project_id, object_id, revision_id)
            return Response(content=content_bytes, media_type="application/octet-stream")
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/objects/{object_id}/revisions/{revision_id}/stale")
    def check_object_revision_stale(project_id: str, object_id: str, revision_id: str):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            validate_safe_id(revision_id)
            stale_info = object_service.check_revision_stale(project_id, object_id, revision_id)
            return stale_info
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/objects/{object_id}/annotations")
    def list_object_annotations(project_id: str, object_id: str):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            annots = object_service.list_annotations(project_id, object_id)
            return [a.model_dump(mode="json") for a in annots]
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/objects/{object_id}/annotations", status_code=status.HTTP_201_CREATED)
    def add_object_annotation(project_id: str, object_id: str, req: CreateAnnotationRequest):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            ann = object_service.add_annotation(
                project_id=project_id,
                object_id=object_id,
                content=req.content,
                revision_id=req.revision_id,
                author=req.author,
                target_type=req.target_type,
                coordinates=req.coordinates,
            )
            return ann.model_dump(mode="json")
        except InvalidPathOrIdentifierError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/objects/{object_id}/reviews", status_code=status.HTTP_201_CREATED)
    def create_review_package(project_id: str, object_id: str, req: CreateReviewPackageRequest):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            pkg = object_service.create_review_package(
                project_id=project_id,
                object_id=object_id,
                revision_id=req.revision_id,
                title=req.title,
                summary=req.summary,
                checks=req.checks,
            )
            return pkg.model_dump(mode="json")
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/reviews/{package_id}/verdict")
    def submit_review_verdict(
        project_id: str,
        package_id: str,
        req: SubmitVerdictRequest,
        request: Request,
        x_owner_token: Optional[str] = Header(None, alias="X-BuildBible-Owner-Token")
    ):
        try:
            validate_safe_id(project_id)
            validate_safe_id(package_id)
            actor = resolve_verified_actor(
                request=request,
                x_owner_token=x_owner_token,
                declared_actor_id=req.actor_id,
                declared_role=req.role
            )

            pkg = object_service.submit_verdict(
                project_id=project_id,
                package_id=package_id,
                actor=actor,
                decision=req.decision,
                comment=req.comment,
            )
            return pkg.model_dump(mode="json")
        except UnauthorizedOwnerActionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/objects/{object_id}/revisions/{revision_id}/captures", status_code=status.HTTP_201_CREATED)
    def create_review_capture(
        project_id: str,
        object_id: str,
        revision_id: str,
        req: CreateReviewCaptureRequest
    ):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            validate_safe_id(revision_id)
            manifest = review_capture_service.create_capture_bundle(
                project_id=project_id,
                object_id=object_id,
                revision_id=revision_id,
                cameras=req.cameras,
                timestamps=req.timestamps,
                renderer_mode=req.renderer_mode,
                package_id=req.package_id,
            )
            return manifest.model_dump(mode="json")
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/objects/{object_id}/revisions/{revision_id}/captures")
    def get_review_capture_manifest(project_id: str, object_id: str, revision_id: str):
        try:
            validate_safe_id(project_id)
            validate_safe_id(object_id)
            validate_safe_id(revision_id)
            manifest = review_capture_service.get_capture_manifest(project_id, object_id, revision_id)
            if not manifest:
                raise HTTPException(status_code=404, detail="No capture manifest found for this revision")
            return manifest.model_dump(mode="json")
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/assets/resolve")
    def resolve_project_asset(project_id: str, path: str = Query(...), base_dir: Optional[str] = Query(None)):
        try:
            validate_safe_id(project_id)
            file_path = review_capture_service.resolve_project_asset(project_id, path, base_dir)
            return FileResponse(file_path)
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/motion/evaluate-transition")
    def evaluate_motion_transition(project_id: str, req: EvaluateTransitionRequest):
        try:
            validate_safe_id(project_id)
            return motion_service.evaluate_motion_transition(
                source_clip=req.source_clip,
                target_clip=req.target_clip,
                duration_sec=req.duration_sec,
                elapsed_sec=req.elapsed_sec,
                curve=req.curve
            )
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # --- Character Rig & Diagnostic API (Package 5) ---

    @app.get("/api/projects/{project_id}/characters/rig-profile")
    def get_character_rig_profile(project_id: str, model_path: str = "assets/models/character_test.glb"):
        try:
            profile = character_service.generate_rig_profile(project_id, relative_model_path=model_path)
            return profile.model_dump(mode="json")
        except (ProjectNotFoundError, FileNotFoundError) as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.get("/api/projects/{project_id}/characters/diagnose")
    def diagnose_character_rig(project_id: str, model_path: str = "assets/models/character_test.glb"):
        try:
            report = character_service.diagnose_character_rig(project_id, relative_model_path=model_path)
            return report.model_dump(mode="json")
        except (ProjectNotFoundError, FileNotFoundError) as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/characters/subset")
    def calculate_character_bone_subset(project_id: str, req: BoneSubsetRequest):
        try:
            root = Path(proj_store.get_project(project_id).root_path).resolve()
            model_file = resolve_character_model_path(root, req.model_path)
            bones, _ = character_service.parse_glb_nodes(model_file)
            closed = character_service.calculate_bone_subset_with_ancestors(bones, req.selected_bones)
            return {
                "project_id": project_id,
                "selected_bones": req.selected_bones,
                "closed_bones": closed,
                "ancestors_added_count": max(0, len(closed) - len(req.selected_bones))
            }
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # --- Sources, questions and decisions API (Package 6) ---

    @app.get("/api/projects/{project_id}/sources")
    def list_project_sources(project_id: str, request: Request):
        try:
            sources = proj_service.list_sources(project_id, actor=resolve_verified_actor(request=request))
            return [s.model_dump(mode="json") for s in sources]
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/sources", status_code=status.HTTP_201_CREATED)
    def register_project_source(project_id: str, req: RegisterSourceRequest):
        try:
            source = proj_service.add_source(
                project_id=project_id,
                source_id=req.source_id,
                name=req.name,
                uri_or_path=req.uri_or_path,
                type=req.type,
                authority=req.authority,
                is_private=req.is_private,
            )
            return source.model_dump(mode="json")
        except (ProjectNotFoundError, ValueError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/questions")
    def list_project_questions(project_id: str, status_filter: Optional[QuestionStatus] = None):
        try:
            questions = bible_service.list_questions(project_id, status_filter=status_filter)
            return [q.model_dump(mode="json") for q in questions]
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/questions", status_code=status.HTTP_201_CREATED)
    def create_project_question(project_id: str, req: CreateQuestionRequest):
        try:
            validate_safe_id(project_id)
            validate_safe_id(req.id)
            if req.source_path:
                p = proj_service.get_project(project_id)
                safe_resolve_path(Path(p.root_path), req.source_path)
            q = bible_service.create_question(
                project_id=project_id,
                question_id=req.id,
                title=req.title,
                kind=req.kind,
                domain=req.domain,
                description=req.description,
                options=req.options,
                source_path=req.source_path,
                source_sha=req.source_sha,
                source_offset=req.source_offset,
                source_quote=req.source_quote,
                context_before=req.context_before,
                context_after=req.context_after,
            )
            return q.model_dump(mode="json")
        except (ProjectNotFoundError, ValueError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/questions/{question_id}/answer")
    def answer_project_question(
        project_id: str,
        question_id: str,
        req: AnswerQuestionRequest,
        request: Request,
        x_owner_token: Optional[str] = Header(None, alias="X-BuildBible-Owner-Token")
    ):
        try:
            validate_safe_id(project_id)
            validate_safe_id(question_id)
            actor = resolve_verified_actor(
                request=request,
                x_owner_token=x_owner_token,
                declared_actor_id=req.actor_id,
                declared_role=ActorRole.OWNER
            )
            if actor.role != ActorRole.OWNER:
                raise UnauthorizedOwnerActionError("Only verified workspace owner can answer project questions")

            q = bible_service.answer_question(
                project_id=project_id,
                question_id=question_id,
                answer=req.answer,
                actor=actor,
            )
            return q.model_dump(mode="json")
        except UnauthorizedOwnerActionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.post("/api/projects/{project_id}/questions/{question_id}/apply")
    def apply_project_question(project_id: str, question_id: str, req: ApplyQuestionRequest):
        try:
            validate_safe_id(project_id)
            validate_safe_id(question_id)
            actor = Actor(
                id=req.actor_id,
                role=ActorRole.AGENT,
                session_id="studio-session",
                client_name="agent-executor"
            )
            q = bible_service.apply_question(
                project_id=project_id,
                question_id=question_id,
                applied_files=req.applied_files,
                actor=actor,
            )
            return q.model_dump(mode="json")
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/decisions")
    def list_project_decisions(project_id: str):
        try:
            validate_safe_id(project_id)
            decisions = bible_service.list_decisions(project_id)
            return [d.model_dump(mode="json") for d in decisions]
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/projects/{project_id}/decisions", status_code=status.HTTP_201_CREATED)
    def create_project_decision(
        project_id: str,
        req: CreateDecisionRequest,
        request: Request,
        x_owner_token: Optional[str] = Header(None, alias="X-BuildBible-Owner-Token")
    ):
        try:
            validate_safe_id(project_id)
            validate_safe_id(req.id)
            actor = resolve_verified_actor(
                request=request,
                x_owner_token=x_owner_token,
                declared_actor_id=req.actor_id,
                declared_role=ActorRole.OWNER
            )
            if actor.role != ActorRole.OWNER:
                raise UnauthorizedOwnerActionError("Only verified workspace owner can record architectural decisions (ADRs)")

            d = bible_service.create_decision(
                project_id=project_id,
                decision_id=req.id,
                title=req.title,
                context=req.context,
                decision=req.decision,
                consequences=req.consequences,
                supersedes=req.supersedes,
                actor=actor,
            )
            return d.model_dump(mode="json")
        except UnauthorizedOwnerActionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        except (ProjectNotFoundError, ValueError, InvalidPathOrIdentifierError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/api/projects/{project_id}/canon-sync")
    def verify_project_canon_sync(project_id: str):
        try:
            report = canon_service.verify_project_canon(project_id)
            return report
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    @app.post("/api/external/audit")
    def audit_external_project(req: AuditExternalProjectRequest):
        try:
            report = external_adapter.audit_external_project(
                req.project_path, project_id=req.project_id, migration_policy=req.migration_policy)
            return report
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.get("/api/projects/{project_id}/questions/{question_id}/anchor")
    def verify_question_anchor(project_id: str, question_id: str):
        try:
            return bible_service.verify_anchor(project_id, question_id)
        except ProjectNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))

    # --- ECC (Everything-as-Code) API ---

    @app.post("/api/ecc/rank-skills")
    def rank_ecc_skills(req: RankSkillsRequest):
        # The ranker works on a catalog the caller supplies. The core ships no
        # built-in catalog of specific products' skills (BB-19); a project
        # registry provides the real catalog later.
        skills = req.skills or []
        results = ecc_ranker.rank(req.query, skills, top_k=req.top_k)
        return {"query": req.query, "matches": results}
    @app.post("/api/ecc/record-execution")
    def record_ecc_execution(req: RecordExecutionRequest):
        ecc_synthesizer.record_execution(req.command, req.exit_code, req.cwd, project_id=req.project_id)
        candidates = ecc_synthesizer.detect_candidates(min_occurrences=2, project_id=req.project_id)
        return {"recorded": req.command, "active_candidates": candidates}

    @app.get("/api/ecc/synthesized-tools")
    def get_synthesized_tools(project_id: Optional[str] = None):
        return ecc_synthesizer.detect_candidates(min_occurrences=2, project_id=project_id)

    app.state.extensions = []
    from .connected_routes import register_connected_routes
    register_connected_routes(app, proj_service, db_mgr.db_path)
    from .connected_routes import _companion
    if not mobile_only and not allowed_hosts:
        from .agent_status import install as install_agent_status

        def status_project(pid):
            try:
                return _companion(proj_service, pid)
            except HTTPException:
                raise ValueError("Disconnected status source") from None

        install_agent_status(app, Path(db_mgr.db_path).parent, status_project)
    from .editor_routes import mount_editors
    mount_editors(app, Path(db_mgr.db_path).parent, lambda project: _companion(proj_service, project))
    if not mobile_only:
        from .feedback_routes import register_feedback_routes
        register_feedback_routes(app, proj_service, Path(db_mgr.db_path).parent, task_service)
    from .world_routes import register_world_routes
    register_world_routes(app, proj_service)
    from .document_routes import register_document_routes
    register_document_routes(app, proj_service)
    from .service_routes import register_service_routes
    register_service_routes(app, Path(db_mgr.db_path).parent, proj_service)
    if not mobile_only:
        from .web_apps import register_web_app_routes
        register_web_app_routes(app, Path(db_mgr.db_path).parent, proj_service)
    if not mobile_only and not allowed_hosts:
        # Access from a phone away from home: only the owner's own Studio switches its phone entrance on.
        from .remote_access_routes import register_remote_access_routes
        register_remote_access_routes(app, Path(db_mgr.db_path).parent)
    # The owner's programs open inside the Studio: their addresses on this computer may be shown in a frame.
    from ..onboarding import services as _services
    app.state.csp_frame_provider = lambda: _services.frame_origins(Path(db_mgr.db_path).parent)
    from .machine_routes import register_machine_routes
    register_machine_routes(app, proj_service, Path(db_mgr.db_path).parent)
    from .conveyor_routes import register_conveyor_routes
    register_conveyor_routes(app, lambda project_id: _companion(proj_service, project_id),
                             lambda: [Path(p.root_path) for p in proj_service.list_projects() if p.root_path],
                             state_dir=Path(db_mgr.db_path).parent)
    from .about_routes import register_about_routes
    register_about_routes(app, Path(db_mgr.db_path).parent)
    from .duty_routes import register_duty_routes
    register_duty_routes(app, proj_service)
    if not mobile_only:
        from .first_steps_routes import register_first_steps_routes
        register_first_steps_routes(app, proj_service, Path(db_mgr.db_path))
        from .update_routes import register_update_routes
        register_update_routes(app, Path(db_mgr.db_path))
    if db_path is None:          # the owner's own Studio, not one made for a test
        from ..onboarding.proctree import stay_responsive
        from .lag_watch import LagWatch
        app.router.on_startup.insert(0, stay_responsive)
        app.router.on_startup.append(LagWatch(get_default_db_path().parent / "logs" / "studio-slow.log").start)

    return app
