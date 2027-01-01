"""Studio API for projects connected through a companion.

The owner works here with buttons, including without any agent or AI provider.
All routes sit behind the owner security gate. No HTTP route executes a command from the request:
the only program a route starts is an agent client described in the data catalog (A.2).
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Annotated, Any, Callable, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from ..core.exceptions import InvalidPathOrIdentifierError, ProjectNotFoundError
from ..onboarding import agent_setup as setup
from ..onboarding.attention import attention
from ..onboarding import catalog, discovery
from ..onboarding.capability_library import CapabilityManifest, import_manifest
from ..onboarding import disconnect as disconnect_mod
from ..onboarding import machine as machine_mod
from ..onboarding import actions as actions_mod
from ..onboarding import checks as checks_mod
from ..onboarding import depot
from ..onboarding import kit_install, machine_tools, wizard
from ..onboarding import services as svc_reg
from ..onboarding.services import HIDDEN_CONSOLE
from ..onboarding import tool_guides
from ..onboarding import toolbelt
from ..onboarding import changes as ch
from ..onboarding import snapshots as snaps
from ..onboarding import conveyor as conveyor_mod
from ..onboarding.dossier_resources import ID as RESOURCE_ID
from ..onboarding import pipelines as pipes
from ..onboarding import stage_work
from ..core import helper_token
from ..onboarding.adopt import AdoptError, adopt_project
from ..onboarding import questions as owner_questions
from ..onboarding.registers import answer_question, registers_view
from ..onboarding import reopen
from ..onboarding.relink import relink
from ..onboarding.result_files import MARKS
from ..onboarding.brief import build_brief, route_view
from ..onboarding.route import (accept_said_stages, check_evidence_type, decide_said_stage, place_tasks, request_verify_said,
                                set_route, stage_of, submit_stage)
from ..onboarding.tidy import render_plan, tidy_companion
from ..onboarding import workspace as workspace_mod
from ..onboarding.work import owner_tasks, record_manual_work, work_state
from ..services.project_service import ProjectService
from . import tool_pages
from .upload_parts import MAX_PIECES, Pieces
from ..storage.safe_io import atomic_write_file_cas, validate_safe_id


class ConnectRequest(BaseModel):
    product: str
    companion: Optional[str] = None
    private: List[str] = Field(default_factory=list)
    name: Optional[str] = None
    same: bool = False  # his word that it is the product the history found beside it is about


class ReadyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    folder: str = Field(min_length=1, max_length=1000)


class OpenReadyRequest(ReadyRequest):
    product: Optional[str] = Field(default=None, min_length=1, max_length=1000)
    same: bool = False


class DepotRequest(BaseModel):
    folder: Optional[str] = Field(default=None, max_length=1000)


class PlaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    folder: str = Field(min_length=1, max_length=1000)


class PlaceKindRequest(PlaceRequest):
    kind: Literal["projects", "project"]


class PrivateFoldersRequest(BaseModel):
    """Private documentation folders of a connected project: the whole list, as the owner left it."""
    model_config = ConfigDict(extra="forbid", strict=True)
    folders: List[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(default_factory=list, max_length=20)


class QueueChoiceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_id: str = Field(default="product", max_length=64)
    path: str = Field(min_length=1, max_length=1024)


class WizardStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: dict = Field(default_factory=dict)  # what the owner said himself: ``given`` of the last step
    phrase: str = Field(default="", max_length=400)  # the project in his own words
    before: Optional[str] = Field(default=None, max_length=400)  # that line before his last edit
    route: Optional[dict] = None  # {"size": 1|2|3, "cut": [stage], "own": [{"id", "title"}]}
    take: List[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=100)  # handy tools he ticked
    off: List[Annotated[str, Field(max_length=80)]] = Field(default_factory=list, max_length=100)  # mechanisms the owner unticked
    configure_kit: bool = False
    opened: bool = False  # the page has just been opened: look the computer over anew (takes seconds)

    def page(self) -> Dict[str, Any]:
        """What the wizard's page is made of besides the answers."""
        return {"phrase": self.phrase, "before": self.before, "route": self.route}


class WizardCreateRequest(WizardStepRequest):
    name: str = Field(min_length=1, max_length=120)
    folder: Optional[str] = Field(default=None, max_length=1000)
    resources: Dict[str, List[Annotated[str, Field(max_length=120)]]] = Field(default_factory=dict, max_length=20)


class ExistingWizardRequest(WizardStepRequest):
    position: Optional[str] = Field(default=None, max_length=80)  # a stage ID, "later" or "auto" (by the files)
    keep_route: bool = False
    edited_answers: bool = False


class KitItemRequest(BaseModel):
    """An item of the project's shelves by its registry id: no command and no address arrive from outside."""
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(min_length=3, max_length=200)


class WizardDismissRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question_id: str = Field(min_length=1, max_length=80)


class PlannedRouteRequest(BaseModel):
    """First route from the project's installed track manifests and existing task IDs."""
    model_config = ConfigDict(extra="forbid", strict=True)
    goal: str = Field(min_length=1, max_length=2000)
    track_ids: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=80)]] = Field(min_length=1, max_length=64)
    task_stages: dict[str, str] = Field(default_factory=dict, max_length=10000)


_StageOrNone = Optional[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*:[a-z][a-z0-9_]*$", max_length=160)]]


class PlaceTasksRequest(BaseModel):
    """Stages of tasks and of whole sections of the task file; null takes the word back."""
    model_config = ConfigDict(extra="forbid", strict=True)
    tasks: dict[Annotated[str, Field(min_length=1, max_length=80)], _StageOrNone] = Field(default_factory=dict, max_length=5000)
    sections: dict[Annotated[str, Field(max_length=1000)], _StageOrNone] = Field(default_factory=dict, max_length=1000)


class LookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    emoji: Optional[str] = Field(default=None, max_length=16)
    color: Optional[str] = Field(default=None, max_length=7)


class RenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=400)


class DecisionRequest(BaseModel):
    decision: str
    reason: str = Field(default="", max_length=2000)


class AgentSetupRequest(BaseModel):
    client: str = "claude"
    agent: str = "claude"
    remove: bool = False


class OwnerEventRequest(BaseModel):
    kind: str
    text: str = Field(min_length=1, max_length=20000)
    target: Optional[str] = Field(default=None, max_length=200)
    ref: Optional[str] = Field(default=None, max_length=80)


class TaskDecideRequest(BaseModel):
    """The owner's word on an answer to a task (``answers.decide``); a mark carries its picture as a data URL."""
    model_config = ConfigDict(extra="forbid", strict=True)
    task: str = Field(min_length=1, max_length=200)
    decision: str
    ref: str = Field(min_length=1, max_length=80)
    text: str = Field(default="", max_length=20000)
    marks: List[Dict[str, Any]] = Field(default_factory=list, max_length=24)
    close: bool = False
    seen: Optional[List[str]] = Field(default=None, max_length=24)


class RegisterAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    item_id: str = Field(min_length=1, max_length=400)
    text: str = Field(min_length=1, max_length=20000)


class QuestionDecision(BaseModel):
    """One answer of the owner: a way that was offered (its text), his own words, or both; or not now / not needed."""
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1, max_length=400)
    how: Literal["answer", "later", "drop"] = "answer"
    choice: Optional[str] = Field(default=None, min_length=1, max_length=400)
    text: str = Field(default="", max_length=20000)


class QuestionsDecideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decisions: List[QuestionDecision] = Field(min_length=1, max_length=100)


class QuestionsTakeBackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    events: List[str] = Field(min_length=1, max_length=100)


class RelinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    folder: str = Field(min_length=1, max_length=1000)
    confirm_no_git: bool = False


class DisconnectRequest(BaseModel):
    """Take the project off the list. ``keep_programs``: ids of programs recorded only for it that stay,
    shared by all projects. No path comes in: the folders are not touched."""
    model_config = ConfigDict(extra="forbid", strict=True)
    keep_programs: List[str] = Field(default_factory=list, max_length=64)


class ActionDecisionRequest(BaseModel):
    """Owner decision on a project action: pin a PROPOSED action by its id or unpin a pinned one,
    hide a proposal («не нужно») or offer it again. A command never arrives over HTTP (the owner
    types his own in the CLI)."""
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "revoke", "dismiss", "restore"]
    action_id: str = Field(pattern=r"^act-[0-9a-f]{8}$")


class ActionRunRequest(BaseModel):
    """``confirm`` is the owner's word for this very run of an action that reaches outside."""
    model_config = ConfigDict(extra="forbid")
    confirm: bool = False


class CheckDecisionRequest(BaseModel):
    """Owner decision on the checks agents may run. Approving stores a command; no route runs it."""
    model_config = ConfigDict(extra="forbid")
    action: Literal["approve", "revoke"]
    check_id: Optional[str] = Field(default=None, max_length=40)
    argv: Optional[List[Annotated[str, Field(max_length=1000)]]] = Field(default=None, max_length=40)
    title: str = Field(default="", max_length=200)
    cwd: str = Field(default="", max_length=500)


class EvidenceScopeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["set", "clear"]
    confirm: bool
    expected_id: Optional[str] = Field(default=None, max_length=80)
    inputs: List[Annotated[str, Field(min_length=1, max_length=500)]] = Field(default_factory=list, max_length=64)
    max_total_bytes: Optional[int] = Field(default=None, ge=1, le=512 * 1024 * 1024)


class ManualWorkRequest(BaseModel):
    # In particular, a client cannot supply actor, command, state or passed.
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["take", "evidence", "result"]
    task: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=20000)
    link: Optional[str] = Field(default=None, max_length=2048)
    evidence_type: Optional[str] = Field(default=None, max_length=64)  # a kind from the stage's evidence_types

    claim_id: Optional[str] = Field(default=None, max_length=128)


class TaskHandoffRequest(BaseModel):
    # The owner sees the precise assignment and checkpoint before choosing a successor.
    model_config = ConfigDict(extra="forbid", strict=True)
    task: str = Field(min_length=1, max_length=80)
    claim_id: str = Field(min_length=1, max_length=128)
    checkpoint_id: str = Field(min_length=1, max_length=128)
    successor: str = Field(min_length=1, max_length=86)
    reason: str = Field(min_length=1, max_length=4000)


class OwnerRecoveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    task: str = Field(min_length=1, max_length=80)
    expected_version: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=4000)
    successor: Optional[str] = Field(default=None, max_length=86)
    confirm_stopped: bool


class OwnerCheckpointRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    task: str = Field(min_length=1, max_length=80)
    claim_id: str = Field(min_length=1, max_length=128)
    summary: str = Field(min_length=1, max_length=12000)
    revision: str = Field(min_length=1, max_length=2000)
    next_step: str = Field(min_length=1, max_length=4000)
    previous_checkpoint_id: Optional[str] = Field(default=None, max_length=128)


class OwnerReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    task: str = Field(min_length=1, max_length=80)
    claim_id: str = Field(min_length=1, max_length=128)
    checkpoint_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=4000)


class SaidStagesRequest(BaseModel):
    # The stages the owner saw in the confirmation; the server accepts exactly these or nothing.
    model_config = ConfigDict(extra="forbid", strict=True)
    stages: List[Annotated[str, Field(max_length=80)]] = Field(min_length=1, max_length=200)


class SaidDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["accept", "withdraw"]
    text: Optional[str] = Field(default=None, max_length=2000)


class StageSubmitRequest(BaseModel):
    # The author is the signed-in owner; a client cannot claim another one or a check result.
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=20000)
    link: Optional[str] = Field(default=None, max_length=2048)
    evidence_type: Optional[str] = Field(default=None, max_length=64)

    claim_id: Optional[str] = Field(default=None, max_length=128)


MAX_SNAPSHOT_BODY = snaps.MAX_IMAGE_BYTES * 2 * 4 // 3 + 200_000  # original + preview in base64, plus the rest


class SnapshotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=1, max_length=snaps.MAX_NOTE)  # "что это", one line
    target: Optional[str] = Field(default=None, max_length=80)  # a task or a route stage
    private: bool = False  # "только для меня": journalled for the owner, never offered to agents
    at: Optional[str] = Field(default=None, max_length=40)
    original_png: str  # base64; the picture as taken
    preview_png: Optional[str] = None  # base64; with the markup burned in
    shapes: list = Field(default_factory=list, max_length=snaps.MAX_SHAPES)
    context: dict = Field(default_factory=dict)


# A.2: the owner gives work to an agent (onboarding/runs.py). Only ids, a note and a flag come in.
class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    runner: str = Field(min_length=1, max_length=80)
    kind: Literal["task", "question", "stage", "verify", "place", "free"]
    item: Optional[str] = Field(default=None, max_length=400)
    note: str = Field(default="", max_length=8000)
    allow_edits: bool = False


class RunQuietRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    quiet: bool


class RunHandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(default="", max_length=8000)  # what the new conversation should do next, if anything
    allow_edits: Optional[bool] = None


class RunHandoffLaterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    never: bool = False


class RunSeenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    seen: bool


class RunFollowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=8000)
    allow_edits: Optional[bool] = None
    question_id: Optional[str] = Field(default=None, min_length=1, max_length=400)


class AgentAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=20000)


class SnipTriggerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: Optional[str] = Field(default=None, max_length=80)


class JobStartRequest(BaseModel):
    """Workbench job (onboarding/jobs.py): an operation id from the registry, exact input revisions and
    typed parameters. No program, path or command comes in."""
    model_config = ConfigDict(extra="forbid")
    operation: str = Field(min_length=1, max_length=80)
    version: Optional[int] = Field(default=None, ge=1, strict=True)
    inputs: dict = Field(default_factory=dict)
    params: dict = Field(default_factory=dict)
    key: Optional[str] = Field(default=None, max_length=120)
    task: Optional[str] = Field(default=None, max_length=80)
    thing: Optional[str] = Field(default=None, pattern=rf"^{RESOURCE_ID}$")  # the project card it is made for
    resource_id: Optional[str] = Field(default=None, pattern=r"^r-[0-9a-f]{32}$")
    binding: Optional[dict] = None


class PipelineRunRequest(BaseModel):
    """A run of a pipeline (onboarding/pipelines.py): input revisions and the run's fields."""
    model_config = ConfigDict(extra="forbid")
    inputs: dict = Field(default_factory=dict)
    params: dict = Field(default_factory=dict)
    thing: Optional[str] = Field(default=None, pattern=rf"^{RESOURCE_ID}$")
    binding: Optional[dict] = None


class GatedRunRequest(BaseModel):
    """One operation with the owner's gate after it (pipelines.start_gated)."""
    binding: Optional[dict] = None
    model_config = ConfigDict(extra="forbid")
    operation: str = Field(min_length=1, max_length=80)
    inputs: dict = Field(default_factory=dict)
    params: dict = Field(default_factory=dict)
    title: str = Field(default="", max_length=200)
    edit: Optional[List[str]] = Field(default=None, max_length=40)


class PipelineReviewTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    job: str = Field(pattern=r"^j-[0-9a-f]{24}$")
    output: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")
    sha: str = Field(pattern=r"^[0-9a-f]{64}$")


class PipelineReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["draft", "submit", "discard"]
    expected_revision: int = Field(ge=0)
    target: PipelineReviewTarget
    text: Optional[str] = Field(default=None, max_length=pipes.COMMENT_LIMIT)


class PipelineVerdictRequest(BaseModel):
    """The owner's 👍 or 👎 on a take at a gate; with ``again`` a rejected take is made once more."""
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["approved", "rejected"]
    comment: str = Field(default="", max_length=pipes.COMMENT_LIMIT)
    again: bool = False
    edits: dict = Field(default_factory=dict)
    review_revision: Optional[int] = Field(default=None, ge=0, strict=True)
    review_target: Optional[PipelineReviewTarget] = None
    binding: Optional[dict] = None


class CompareTakesRequest(BaseModel):
    """Take ``b`` of a step against take ``a`` (pipelines.compare_takes)."""
    model_config = ConfigDict(extra="forbid")
    a: int = Field(ge=1, le=pipes.TAKES_PER_STEP)
    b: int = Field(ge=1, le=pipes.TAKES_PER_STEP)


class PipelineAgainRequest(BaseModel):
    """One more take of a step from an approved take of the step before it (``parent``: its number)."""
    model_config = ConfigDict(extra="forbid")
    parent: Optional[int] = Field(default=None, ge=1)
    edits: dict = Field(default_factory=dict)
    comment: str = Field(default="", max_length=pipes.COMMENT_LIMIT)
    source_take: Optional[int] = Field(default=None, ge=1, le=pipes.TAKES_PER_STEP, strict=True)
    review_revision: Optional[int] = Field(default=None, ge=0, strict=True)
    review_target: Optional[PipelineReviewTarget] = None


class CapabilityAccessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    version: int = Field(ge=1)
    expected: Optional[int] = Field(ge=1)


class AssetImportRequest(BaseModel):
    """A file of a registered source of the project becomes an asset: a copy in the companion."""
    model_config = ConfigDict(extra="forbid")
    asset: str = Field(min_length=1, max_length=80)
    source: str = Field(default="product", min_length=1, max_length=80)
    path: str = Field(min_length=1, max_length=1000)
    task: Optional[str] = Field(default=None, max_length=80)
    reuse: bool = False  # the same content already in work is given back instead of one more copy
    binding: Optional[dict] = None


UPLOAD_TEXT_LIMIT = 48 * 1024 * 1024  # characters of base64: about 36 MB of file


class AssetUploadRequest(BaseModel):
    """A file the owner picked on his computer (or painted in the Studio): a new asset, or — with
    ``expected`` and ``generation`` — the next revision of an existing one."""
    model_config = ConfigDict(extra="forbid")
    asset: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    data_base64: str = Field(min_length=1, max_length=UPLOAD_TEXT_LIMIT)
    expected: Optional[str] = Field(default=None, max_length=64)
    generation: Optional[int] = Field(default=None, ge=0)
    task: Optional[str] = Field(default=None, max_length=80)


class JobKeepRequest(BaseModel):
    """Keep an output of a job that makes new files as a new asset of the project."""
    model_config = ConfigDict(extra="forbid")
    output: str = Field(min_length=1, max_length=80)
    asset: str = Field(min_length=1, max_length=80)
    task: Optional[str] = Field(default=None, max_length=80)
    binding: Optional[dict] = None


class AssetApplyRequest(BaseModel):
    """Make a job's output the asset's current revision — only if the asset is still what the owner saw."""
    model_config = ConfigDict(extra="forbid")
    job: str = Field(min_length=1, max_length=40)
    output: str = Field(min_length=1, max_length=80)
    expected: str = Field(min_length=64, max_length=64)
    generation: int = Field(ge=0)
    task: Optional[str] = Field(default=None, max_length=80)


class AssetUndoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected: str = Field(min_length=64, max_length=64)
    generation: int = Field(ge=0)
    task: Optional[str] = Field(default=None, max_length=80)


class WorkspaceCaptureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    rel_path: str = Field(min_length=1, max_length=1000)
    asset_id: Optional[str] = Field(default=None, max_length=80)
    task: Optional[str] = Field(default=None, max_length=80)


class RuntimeUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    values: dict = Field(default_factory=dict)


class PluginRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=1000)
    module: Optional[str] = Field(default=None, max_length=200)


class ToolNoteRequest(BaseModel):
    """The owner's words to agents about a tool: ``sha`` is what the text was read with."""
    model_config = ConfigDict(extra="forbid")
    scope: str = Field(pattern="^(everywhere|project)$")
    text: str = Field(max_length=100_000)
    sha: str = Field(pattern="^([0-9a-f]{64})?$")


class ToolActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str = Field(min_length=1, max_length=64)
    payload: dict = Field(default_factory=dict)
    have: Optional[str] = Field(default=None, max_length=32)  # the page begins with the last answer: the sign of the one it has, or ""


def _told(answer) -> Response:
    """A large answer is packed where it was made, not in the loop that serves every other page meanwhile."""
    return Response(json.dumps(answer, ensure_ascii=False, separators=(",", ":"), default=jsonable_encoder, allow_nan=False).encode("utf-8"),
                    media_type="application/json")


def _companion(proj_service: ProjectService, project_id: str) -> Path:
    try:
        validate_safe_id(project_id)
        project = proj_service.get_project(project_id)
    except (ProjectNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if project.metadata.get("layout") != "companion":
        raise HTTPException(status_code=404, detail="Project is not connected through a companion")
    return Path(project.root_path)


def _project_sources(proj_service: ProjectService, project_id: str) -> list[dict]:
    project = proj_service.get_project(project_id)
    out = []
    for src in project.sources:
        available = False
        if src.uri_or_path:
            try:
                available = Path(src.uri_or_path).exists()
            except OSError:
                available = False
        authority = src.authority.value if hasattr(src.authority, "value") else str(src.authority)
        out.append({
            "id": src.source_id,
            "name": src.name or src.source_id,
            "authority": authority,
            "read_only": bool(src.read_only),
            "available": available,
            "temp": workspace_mod.is_temp_source(src.source_id, authority),
        })
    return out


def _acks(companion: Path) -> dict:
    out = {}
    for path in sorted((companion / "events" / "acks").glob("*.json")):
        try:
            out[path.stem] = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
    return out


def register_connected_routes(app: FastAPI, proj_service: ProjectService, db_path: Path) -> None:
    state_dir = Path(db_path).parent
    machine: dict = {}

    @app.get("/api/catalog")
    def catalog_overview(where: bool = False):
        """The candidates; with ``where`` the map instead: what does each piece of work and where to look for more."""
        if not machine:
            from ..onboarding.environment import inspect_environment
            machine.update(inspect_environment(state_dir))
        if where:
            from ..onboarding import where_to_look
            return {"where": where_to_look.guide(state_dir, machine, machine_rows())}
        return catalog.overview(state_dir, machine)

    @app.post("/api/catalog/{candidate_id}/decision")
    def catalog_decision(candidate_id: str, req: DecisionRequest):
        try:
            return catalog.decide(state_dir, candidate_id, req.decision, req.reason)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    def _route_tracks(companion: Path) -> list[str]:
        from ..onboarding.route import route_state
        try:
            return list(route_state(companion).get("track_ids") or [])
        except (OSError, ValueError):
            return []

    def connected_rows():
        rows = []
        folders = depot._folders(state_dir)
        for p in proj_service.list_projects():
            if p.metadata.get("layout") != "companion":
                continue
            product = next((s.uri_or_path for s in p.sources if s.source_id == "product"), None)
            companion = Path(p.root_path)
            rows.append({"id": p.id, "name": p.name, "product": product, "companion": p.root_path,
                         "private_sources": [s.uri_or_path for s in p.sources if s.is_private],
                         # the ones the owner added himself; the others were found inside the product
                         "private_extra": [s.uri_or_path for s in p.sources if s.source_id.startswith("private_extra_")],
                         "group": depot.group_of(state_dir, product, folders),
                         "tracks": _route_tracks(companion),
                         "appearance": depot.appearance(companion)})
        return rows

    def with_attention(row):
        waits = attention(Path(row["companion"]))
        return {**row, "attention": waits["count"], "last_event_at": waits["last_event_at"]}

    @app.get("/api/connected")
    def list_connected():
        return [with_attention(r) for r in connected_rows()]

    @app.get("/api/attention")
    def waiting_for_owner():
        """Across all connected projects: questions to answer and results to accept."""
        out = []
        for r in connected_rows():
            waits = attention(Path(r["companion"]))
            if waits["items"]:
                out.append({"id": r["id"], "name": r["name"], "appearance": r["appearance"], **waits})
        return out

    @app.get("/api/questions")
    def questions_everywhere():
        """Open questions of every connected project, to answer them one after another. A project that cannot be read
        says so and does not hide the others."""
        out = []
        for r in connected_rows():
            row = {"id": r["id"], "name": r["name"], "appearance": r["appearance"]}
            try:
                items = [q for q in owner_questions.view(Path(r["companion"]))["items"] if q["bucket"] == "open"]
            except (OSError, ValueError) as exc:
                out.append({**row, "items": [], "error": str(exc)})
                continue
            if items:
                out.append({**row, "items": items})
        return out

    def waiting_for_notifications():
        """The same list for the notifications: one project that cannot be read does not silence the others."""
        out = []
        for r in connected_rows():
            try:
                waits = attention(Path(r["companion"]))
            except Exception:  # noqa: BLE001 - the screen shows that project's error; the round goes on
                continue
            if waits["items"]:
                out.append({"id": r["id"], "name": r["name"], **waits})
        return out

    # What is new in this list goes to the owner's devices as a browser notification (V-111, part 1).
    from .push_routes import register_push_routes
    register_push_routes(app, state_dir, waiting_for_notifications)

    @app.get("/api/depot")
    def depot_overview():
        """Read-only: what the depot folder holds; nothing is connected here."""
        return depot.overview(state_dir, {r["product"]: r["id"] for r in connected_rows()})

    @app.put("/api/depot")
    def depot_set(req: DepotRequest):
        try:
            depot.set_depot(state_dir, req.folder)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return depot_overview()

    def places_overview():
        return depot.places_overview(state_dir, {r["product"]: r["id"] for r in connected_rows()})

    @app.get("/api/places")
    def places_list():
        """Read-only: every place and what it holds; nothing is connected here."""
        return places_overview()

    @app.post("/api/places")
    def places_add(req: PlaceRequest):
        """One more place: a folder of projects or a single project, seen from its files."""
        try:
            depot.add_place(state_dir, req.folder)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return places_overview()

    @app.post("/api/places/remove")
    def places_remove(req: PlaceRequest):
        """Forget a place; projects connected from it stay connected."""
        try:
            depot.remove_place(state_dir, req.folder)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return places_overview()

    @app.post("/api/places/kind")
    def places_kind(req: PlaceKindRequest):
        """The owner says what a place is when its files fit both readings."""
        try:
            depot.set_place_kind(state_dir, req.folder, req.kind)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return places_overview()

    @app.get("/api/fs/browse")
    def fs_browse(path: Optional[str] = Query(default=None, max_length=1000)):
        """Read-only folder listing for the Studio's folder picker (owner only, not for agents)."""
        try:
            listed = depot.browse(path)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        folders = depot._folders(state_dir)  # quick ways back to the projects
        return {**listed, "depot": str(folders[0]) if folders else None,
                "places": [{"path": str(f), "name": f.name or str(f)} for f in folders]}

    def machine_rows(opened: bool = False) -> List[Dict[str, Any]]:
        """The computer's registry for the wizard, as kept; with ``opened`` looked over anew unless that was
        done within the last minute. It takes seconds, so the page asks for it after it is on screen."""
        projects = lambda: machine_tools.connected_projects(db_path)  # noqa: E731
        return machine_tools.fresh(state_dir, projects, max_age=60 if opened else 24 * 3600)["tools"]

    @app.post("/api/wizard/step")
    def wizard_step(req: WizardStepRequest):
        """The project wizard: the whole page and what the answers assemble."""
        try:
            return wizard.step(req.answers, off=req.off, machine=machine_rows(req.opened), **req.page())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/wizard/create")
    def wizard_create(req: WizardCreateRequest):
        try:
            return wizard.create(state_dir, db_path, req.answers, req.name, req.folder, off=req.off,
                                 configure_kit=req.configure_kit, take=req.take, resources=req.resources,
                                 machine=machine_rows(), **req.page())
        except (AdoptError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/connected/{project_id}/wizard")
    def existing_wizard_saved(project_id: str):
        """The last pass of the wizard for this project, to rebuild the route from it."""
        return wizard.saved(_companion(proj_service, project_id))

    @app.post("/api/connected/{project_id}/wizard/step")
    def existing_wizard_step(project_id: str, req: ExistingWizardRequest):
        """The wizard for a connected project: found components, questions, where it is now."""
        companion = _companion(proj_service, project_id)
        try:
            return wizard.existing_step(companion, req.answers, req.position, req.off, keep_route=req.keep_route,
                                        machine=machine_rows(req.opened), **req.page())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/wizard/dismiss")
    def existing_wizard_dismiss(project_id: str, req: WizardDismissRequest):
        """The owner removes an agent's question without answering it (journalled)."""
        companion = _companion(proj_service, project_id)
        try:
            return wizard.dismiss_question(companion, req.question_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/wizard/apply")
    def existing_wizard_apply(project_id: str, req: ExistingWizardRequest):
        """Save the existing project's kit or explicitly agree on a rebuilt route."""
        companion = _companion(proj_service, project_id)
        try:
            if req.keep_route:
                return wizard.save_existing_kit(companion, req.answers, req.off, configure_kit=req.configure_kit,
                                                edited_answers=req.edited_answers, take=req.take,
                                                machine=machine_rows(), **req.page())
            return wizard.connect_existing(companion, req.answers, req.position, req.off,
                                           configure_kit=req.configure_kit, take=req.take,
                                           machine=machine_rows(), **req.page())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    # The project's tools (V-149, BB-43): one request connects one item, so the page shows each answer as it comes.
    @app.get("/api/connected/{project_id}/kit")
    def project_tools_kit(project_id: str, fresh: bool = False):
        """Owner: the tools this project needs, what is connected and what connecting would change. Only looks."""
        companion = _companion(proj_service, project_id)
        rows = machine_rows(fresh)
        try:
            shelves, take = wizard.wanted_tools(companion, rows)
            return kit_install.overview(state_dir, companion, shelves, rows, take=take)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    def change_kit(project_id: str, ref: str, change: Callable[..., Any]) -> Any:
        companion = _companion(proj_service, project_id)
        rows = machine_rows()
        try:
            return change(state_dir, companion, ref, wizard.wanted_tools(companion, rows)[0], rows)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        finally:
            machine_mod.forget_cache()  # the bar shows the agents' settings as they are now

    @app.post("/api/connected/{project_id}/kit/connect")
    def connect_kit_item(project_id: str, req: KitItemRequest):
        """Owner: connect one tool the project needs and ask whether it answers; a connected one is asked again."""
        return {"item": change_kit(project_id, req.ref, kit_install.connect)}

    @app.post("/api/connected/{project_id}/kit/disconnect")
    def disconnect_kit_item(project_id: str, req: KitItemRequest):
        """Owner: take back what connecting this tool has changed."""
        return change_kit(project_id, req.ref, kit_install.disconnect)

    @app.post("/api/connected")
    def connect(req: ConnectRequest):
        product = Path(req.product).expanduser()
        companion = Path(req.companion).expanduser() if req.companion else depot.companion_for(state_dir, product)
        try:
            if reopen.waits(companion, product, db_path=db_path):  # its history is here already
                return reopen.open_ready(companion, product, same=req.same, name=req.name, private=req.private, db_path=db_path)
            return adopt_project(product, companion, name=req.name, private_paths=req.private, db_path=db_path)
        except reopen.NeedsWord as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/ready")
    def ready_projects(req: ReadyRequest):
        """Read-only: the projects whose history lies in this folder, and where their products are now."""
        try:
            return reopen.look(req.folder, db_path=db_path)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/open")
    def open_ready_project(req: OpenReadyRequest):
        """Owner: a project carried over with its history goes into the list. 409: the text asks him, ``same`` is his yes."""
        try:
            return reopen.open_ready(req.folder, req.product, same=req.same, db_path=db_path)
        except reopen.NeedsWord as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/connected/{project_id}")
    def connected_overview(project_id: str, request: Request, only: Optional[Literal["sources"]] = None):
        companion = _companion(proj_service, project_id)
        if only:  # a tool that needs to know where the files lie does not wait for the whole summary
            return {"sources": _project_sources(proj_service, project_id)}
        ch.detect_queue_changes(companion)  # edits made directly in the queue file show up as events
        brief = build_brief(companion)
        errors: List[int] = []
        events = ch.read_events(companion, errors)
        acks = _acks(companion)
        for e in events:
            e["acks"] = {agent: marks[e["id"]] for agent, marks in acks.items() if e["id"] in marks}
        from ..onboarding import jobs as work_files
        from ..onboarding.route import route_state, stage_target
        try:  # a stage waiting for acceptance is shown by its name, not by its journal target
            rs = route_state(companion)
            stage_titles = {stage_target(s["id"]): s.get("title") or s["id"] for s in rs["stages"] + rs["removed_stages"]}
        except (OSError, ValueError, KeyError):
            stage_titles = {}
        return {"brief": brief, "events": events[-200:], "agents": sorted(acks), "work": work_state(events),
                "stage_titles": stage_titles,
                "owner_tasks": owner_tasks(events), "journal_errors": errors, "attention": attention(companion),
                # Projects without an explicit kit show their workbench when files or jobs exist.
                "work_files": work_files.counts(companion),
                "project_kit": wizard.project_kit(companion),
                "tools_summary": wizard.tools_summary(companion),
                "manage_capabilities": not getattr(request.state, "mobile_device", None),
                # Whether the project has been through the wizard: offer it, or offer to rebuild the route.
                "setup": {"route": any(e["kind"] == "route_set" for e in events),
                          "wizard": (companion / wizard.SETUP).is_file()},
                "kind_labels": ch.EVENT_LABELS,
                "sources": _project_sources(proj_service, project_id),
                "workspace": workspace_mod.workspace_summary(companion),
                # The conveyor (V-91) replaces the «Производство» tab when the route says what the project is made of.
                "conveyor": {"enabled": conveyor_mod.active_spec(companion) is not None}}

    @app.get("/api/connected/{project_id}/timeline")
    def project_timeline(project_id: str):
        """Route, task branches and work from the full owner journal."""
        from ..onboarding.timeline import timeline_view
        companion = _companion(proj_service, project_id)
        ch.detect_queue_changes(companion)
        return timeline_view(companion, project_id)

    @app.post("/api/connected/{project_id}/events")
    def owner_event(project_id: str, req: OwnerEventRequest):
        companion = _companion(proj_service, project_id)
        try:
            event = ch.record_owner_event(companion, req.kind, req.target, req.text, ref=req.ref,
                                          require_current_result=True)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        from ..onboarding import duty
        woke = duty.wake_on_owner_event(companion, event)  # duty on: the task itself wakes the agent on duty
        return {**event, "duty_event": woke["id"] if woke else None,
                "duty_note": duty.wake_note(companion) if woke else None}

    @app.post("/api/connected/{project_id}/tasks/decide")
    def decide_task(project_id: str, req: TaskDecideRequest):
        """«Принять» or «На доработку»: about the very answer that was on the screen."""
        from ..onboarding import answers, duty
        companion = _companion(proj_service, project_id)
        try:
            made = answers.decide(companion, req.task, req.decision, req.ref, req.text, req.marks, req.close, req.seen)
        except answers.Stale as exc:  # the page reads the task anew and keeps his words
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        woke = duty.wake_on_owner_event(companion, made["event"])
        return {**made, "duty_note": duty.wake_note(companion) if woke else None}

    @app.get("/api/connected/{project_id}/registers")
    def project_registers(project_id: str):
        """The project's own decisions and ideas, read-only, and everything it asks the owner (questions.py)."""
        companion = _companion(proj_service, project_id)
        found = registers_view(companion)
        return {**found, "questions": owner_questions.view(companion, found["questions"])}

    @app.post("/api/connected/{project_id}/questions/decide")
    def decide_questions(project_id: str, req: QuestionsDecideRequest, request: Request):
        """The owner's answers: one, or a whole topic at once. Each is an event of the companion's journal."""
        return owner_questions.decide(_companion(proj_service, project_id), [d.model_dump() for d in req.decisions],
                                      project_only=bool(getattr(request.state, "mobile_device", None)))

    @app.post("/api/connected/{project_id}/questions/take-back")
    def take_questions_back(project_id: str, req: QuestionsTakeBackRequest, request: Request):
        """The owner takes answers back: these questions are open again."""
        return owner_questions.take_back(_companion(proj_service, project_id), req.events,
                                         project_only=bool(getattr(request.state, "mobile_device", None)))

    @app.post("/api/connected/{project_id}/registers/answer")
    def answer_project_question(project_id: str, req: RegisterAnswerRequest):
        """The owner answers a project question; the answer goes to the companion journal only."""
        companion = _companion(proj_service, project_id)
        try:
            return answer_question(companion, req.item_id, req.text)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/relink")
    def relink_product(project_id: str, req: RelinkRequest):
        _companion(proj_service, project_id)
        try:
            return relink(project_id, req.folder, confirm_no_git=req.confirm_no_git, db_path=db_path)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/connected/{project_id}/disconnect")
    def disconnect_plan(project_id: str):
        """What taking the project off the list would do: its programs and what keeps it busy."""
        _companion(proj_service, project_id)
        try:
            return disconnect_mod.plan(project_id, db_path=db_path, state_dir=state_dir)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/disconnect")
    def disconnect_project(project_id: str, req: DisconnectRequest):
        """The project leaves the list; the product and the companion stay as they are."""
        _companion(proj_service, project_id)
        try:
            result = disconnect_mod.disconnect_project(project_id, req.keep_programs, db_path=db_path,
                                                       state_dir=state_dir)
        except ValueError as exc:
            raise HTTPException(status_code=409 if "занят" in str(exc) else 422, detail=str(exc))
        machine_mod.forget_cache()
        return result

    def readopt(project_id: str, extra: Optional[List[str]] = None):
        """The same adopt as at connection: the journal and the route are kept, a confirmed
        mapping only gets ``mapping.proposed.json``."""
        companion = _companion(proj_service, project_id)
        project = proj_service.get_project(project_id)
        product = next((s.uri_or_path for s in project.sources if s.source_id == "product"), None)
        if not product:
            raise HTTPException(status_code=404, detail="Project has no product source")
        replace = extra is not None  # a new list from the owner replaces the old one
        if extra is None:
            extra = [s.uri_or_path for s in project.sources if s.source_id.startswith("private_extra_")]
        try:
            result = adopt_project(product, companion, project_id=project_id, name=project.name,
                                   private_paths=extra, db_path=db_path, replace_private=replace)
        except (AdoptError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        try:  # components found earlier are stale now
            (companion / wizard.COMPONENTS).unlink()
        except OSError:
            pass
        return result

    @app.post("/api/connected/{project_id}/rescan")
    def rescan(project_id: str):
        """Owner: look at the product again."""
        return readopt(project_id)

    @app.put("/api/connected/{project_id}/private")
    def private_folders(project_id: str, req: PrivateFoldersRequest):
        """Owner: private documentation folders beside the product, set after connecting.
        They are only read, like the product; the project is looked at again with them."""
        folders: List[str] = []
        for folder in req.folders:
            path = Path(folder.strip()).expanduser()
            if not path.is_absolute():
                raise HTTPException(status_code=422, detail=f"Нужен полный путь к папке, а не «{folder}»")
            if not any(Path(f) == path for f in folders):
                folders.append(str(path))
        return readopt(project_id, folders)

    @app.post("/api/connected/{project_id}/manual-work", status_code=201)
    def manual_work(project_id: str, req: ManualWorkRequest):
        companion = _companion(proj_service, project_id)
        try:
            if req.evidence_type:
                stage = stage_of(req.task)
                if stage is None:
                    raise ValueError("Вид доказательства задаётся только для этапа маршрута")
                check_evidence_type(companion, stage, req.evidence_type)
            return record_manual_work(companion, req.task, req.action, req.text, req.link, req.evidence_type, claim_id=req.claim_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/task-handoff", status_code=201)
    def task_handoff(project_id: str, req: TaskHandoffRequest):
        from ..onboarding.claims import transition_claim
        companion = _companion(proj_service, project_id)
        try:
            return transition_claim(companion, "owner", req.task, req.claim_id,
                                    req.checkpoint_id, successor=req.successor, reason=req.reason)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/task-recover", status_code=201)
    def task_recover(project_id: str, req: OwnerRecoveryRequest):
        from ..onboarding.claims import recover_claim
        companion = _companion(proj_service, project_id)
        try:
            return recover_claim(companion, req.task, req.expected_version, req.reason,
                                 successor=req.successor, confirm_stopped=req.confirm_stopped)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/task-checkpoint", status_code=201)
    def owner_checkpoint(project_id: str, req: OwnerCheckpointRequest):
        from ..onboarding.claims import save_checkpoint
        companion = _companion(proj_service, project_id)
        try:
            return save_checkpoint(companion, "owner", req.task, req.claim_id, req.next_step,
                                   req.summary, req.revision, req.previous_checkpoint_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/task-release", status_code=201)
    def owner_release(project_id: str, req: OwnerReleaseRequest):
        from ..onboarding.claims import transition_claim
        companion = _companion(proj_service, project_id)
        try:
            return transition_claim(companion, "owner", req.task, req.claim_id,
                                    req.checkpoint_id, reason=req.reason)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/connected/{project_id}/route")
    def project_route(project_id: str):
        """The project's route: stages with status from the shared work journal, the
        owner's stated position (not an acceptance) and where each direction is now.
        Routes and their task assignments belong to the connected project. ``work`` is what
        is being done on each stage: its tasks and its things (onboarding/stage_work.py)."""
        companion = _companion(proj_service, project_id)
        try:
            view = route_view(companion)
            return {**view, "work": stage_work.view(companion, view)}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/route", status_code=201)
    def initialize_project_route(project_id: str, req: PlannedRouteRequest):
        companion = _companion(proj_service, project_id)
        try:
            return set_route(companion, "owner", req.goal, req.track_ids,
                             task_stages=req.task_stages, expected_plan=None)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/route/place")
    def place_project_tasks(project_id: str, req: PlaceTasksRequest):
        """The owner says on which stages tasks and whole sections of the task file are; the file is not touched."""
        companion = _companion(proj_service, project_id)
        try:
            place_tasks(companion, "owner", req.tasks, req.sections)
            return stage_work.view(companion)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/route/stages/{stage}/submit", status_code=201)
    def submit_route_stage(project_id: str, stage: str, req: StageSubmitRequest):
        """The owner hands in a stage (refused while earlier stages are not accepted).
        Acceptance is the owner's ordinary accept/return decision on this result."""
        companion = _companion(proj_service, project_id)
        try:
            return submit_stage(companion, "owner", stage, req.text, req.link, req.evidence_type, claim_id=req.claim_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/route/accept-said")
    def accept_said_route_stages(project_id: str, req: SaidStagesRequest):
        """The owner accepts at once the stages passed by their word before the position.
        Each one stays a separate result and a separate owner acceptance in the journal."""
        companion = _companion(proj_service, project_id)
        try:
            return accept_said_stages(companion, "owner", req.stages)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/route/verify-said")
    def verify_said_route_stages(project_id: str, req: SaidStagesRequest):
        """The owner asks a connected agent to check stages passed by their word against the
        files. Only a request: nothing is accepted, and it works the same with no agent at all."""
        companion = _companion(proj_service, project_id)
        try:
            return request_verify_said(companion, "owner", req.stages)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/route/stages/{stage}/said")
    def decide_said_route_stage(project_id: str, stage: str, req: SaidDecisionRequest):
        """The owner's call on one stage passed by their word: accept it (as before) or withdraw it."""
        companion = _companion(proj_service, project_id)
        try:
            return decide_said_stage(companion, "owner", stage, req.action, req.text)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/mapping/confirm")
    def confirm_mapping(project_id: str):
        companion = _companion(proj_service, project_id)
        path = companion / "onboarding" / "mapping.json"
        mapping = json.loads(path.read_text(encoding="utf-8"))
        mapping["status"] = "confirmed"
        atomic_write_file_cas(path, json.dumps(mapping, ensure_ascii=False, indent=2))
        return {"status": "confirmed"}

    @app.get("/api/connected/{project_id}/mapping/queue")
    def queue_choices(project_id: str):
        """Files that may be the task list: the registers observation found, by source."""
        from ..onboarding.adopt import _owner_queue
        companion = _companion(proj_service, project_id)
        mapping = json.loads((companion / "onboarding" / "mapping.json").read_text(encoding="utf-8"))
        project = json.loads((companion / ".buildbible" / "project.json").read_text(encoding="utf-8"))
        sources = [{"id": s["source_id"], "label": Path(s["uri_or_path"]).name if s["source_id"] != "product" else "проект",
                    "private": bool(s.get("is_private"))} for s in project.get("sources", [])]
        candidates = [{"source_id": r.get("source_id", "product"), "path": r["path"], "role": r["role"], "items": r.get("items")}
                      for r in mapping["queue"]["registers"] if r["role"] != "nested"]
        return {"current": {"source_id": mapping.get("source_id"), "path": mapping["queue"]["canonical"],
                            "basis": mapping["queue"].get("basis")},
                "owner_chose": _owner_queue(companion / "onboarding") is not None,
                "sources": sources, "candidates": candidates}

    @app.post("/api/connected/{project_id}/mapping/queue")
    def choose_queue_route(project_id: str, req: QueueChoiceRequest):
        """The owner names the task list; it holds over every later look at the project."""
        from ..onboarding.adopt import choose_queue
        companion = _companion(proj_service, project_id)
        try:
            return choose_queue(companion, req.source_id, req.path)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/tidy")
    def tidy(project_id: str):
        companion = _companion(proj_service, project_id)
        try:
            summary = tidy_companion(companion)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"summary": summary, "plan": render_plan(summary), "folder": str(companion / "tidy")}

    @app.get("/api/connected/{project_id}/agent-setup")
    def agent_setup_plan(project_id: str, client: str = "claude", agent: str = "claude", remove: bool = False):
        """Preview connecting an optional agent client (or taking the connection back); not required
        for manual work."""
        companion = _companion(proj_service, project_id)
        try:
            planned = setup.plan(companion, agent, client, home=setup.agent_home_override(), remove=remove)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"client": client, "agent": agent, "changes": setup.describe(planned), "notes": planned["notes"]}

    @app.post("/api/connected/{project_id}/agent-setup")
    def agent_setup_apply(project_id: str, req: AgentSetupRequest):
        companion = _companion(proj_service, project_id)
        try:
            planned = setup.plan(companion, req.agent, req.client, home=setup.agent_home_override(),
                                 remove=req.remove)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        results = setup.apply(planned)
        machine_mod.forget_cache()  # the bar shows the new state at once, not after its cache runs out
        return {"client": req.client, "agent": req.agent, "results": results, "notes": planned["notes"]}

    @app.get("/api/connected/{project_id}/actions")
    def project_actions(project_id: str):
        """Owner: actions allowed for the project (each with its last run) and those BuildBible
        proposes from the project's own files."""
        return actions_mod.listing(_companion(proj_service, project_id))

    @app.post("/api/connected/{project_id}/actions")
    def decide_action(project_id: str, req: ActionDecisionRequest):
        """Owner: pin a proposed action or unpin it; hide a proposal or offer it again."""
        companion = _companion(proj_service, project_id)
        decide = {"approve": actions_mod.approve, "revoke": actions_mod.revoke,
                  "dismiss": actions_mod.dismiss, "restore": actions_mod.restore}[req.action]
        try:
            decide(companion, req.action_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return actions_mod.listing(companion)

    @app.post("/api/connected/{project_id}/actions/{action_id}/run", status_code=202)
    def run_action(project_id: str, action_id: str, req: ActionRunRequest):
        """Owner: start a pinned action, or run a proposed one once (``confirm`` required). Returns at
        once; the run is read with the route below."""
        companion = _companion(proj_service, project_id)
        try:
            return actions_mod.start(companion, action_id, confirm=req.confirm)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/connected/{project_id}/actions/runs/{run_id}")
    def action_run(project_id: str, run_id: str):
        """Owner: a run with the end of its output."""
        try:
            return actions_mod.run_state(_companion(proj_service, project_id), run_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/connected/{project_id}/actions/runs/{run_id}/cancel")
    def cancel_action_run(project_id: str, run_id: str):
        """Owner: stop a running action started from this Studio."""
        try:
            return actions_mod.cancel(_companion(proj_service, project_id), run_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.get("/api/connected/{project_id}/checks")
    def project_checks(project_id: str):
        """Owner: checks found by the scan (proposed) and those agents may run (approved)."""
        return checks_mod.listing(_companion(proj_service, project_id))

    @app.post("/api/connected/{project_id}/checks")
    def decide_check(project_id: str, req: CheckDecisionRequest):
        """Owner: approve a proposed check (or a command typed by the owner) or revoke an approved one."""
        companion = _companion(proj_service, project_id)
        try:
            if req.action == "revoke":
                if not req.check_id:
                    raise ValueError("Укажите check_id")
                checks_mod.revoke(companion, req.check_id)
            else:
                checks_mod.approve(companion, req.check_id, req.argv, req.title, req.cwd)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return checks_mod.listing(companion)

    @app.get("/api/connected/{project_id}/evidence-scope")
    def project_evidence_scope(project_id: str):
        from ..onboarding import evidence_scope
        return evidence_scope.describe(_companion(proj_service, project_id))

    @app.post("/api/connected/{project_id}/evidence-scope")
    def decide_evidence_scope(project_id: str, req: EvidenceScopeRequest):
        """Owner only: explicit scope approval; not a command, file write or work acceptance."""
        from ..onboarding import evidence_scope
        companion = _companion(proj_service, project_id)
        try:
            if not req.confirm:
                raise ValueError("Confirm the exact evidence scope before changing it.")
            if req.action == "clear":
                evidence_scope.clear(companion, expected_id=req.expected_id)
            else:
                evidence_scope.configure(companion, list(req.inputs), req.max_total_bytes, expected_id=req.expected_id)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return evidence_scope.describe(companion)

    @app.get("/api/connected/{project_id}/tools")
    def project_tools(project_id: str):
        """Read-only inventory: skills, MCP servers and hooks per agent client. No secrets, no writes."""
        companion = _companion(proj_service, project_id)
        home = os.environ.get("BUILDBIBLE_AGENT_HOME")  # tests point this at a fake home
        return toolbelt.inventory(companion, state_dir, Path(home) if home else None)

    # ---- A.2: the owner gives work to an agent; BuildBible runs it and shows what it does ----------
    # Owner-only like every /api route. The request names a runner id from the data catalog, an item,
    # a note and whether files may change; the program and its arguments come only from data.
    from ..onboarding import runs as agent_runs

    def _run_error(exc: Exception):
        if isinstance(exc, agent_runs.RunBusy):
            return HTTPException(status_code=409, detail=str(exc))
        if isinstance(exc, FileNotFoundError):
            return HTTPException(status_code=404, detail=str(exc))
        if isinstance(exc, ValueError):
            return HTTPException(status_code=422, detail=str(exc))
        return HTTPException(status_code=500, detail=str(exc))

    app.router.on_shutdown.append(lambda: agent_runs.stop_all("shutdown"))

    @app.get("/api/connected/{project_id}/runs")
    def list_agent_runs(project_id: str):
        """Which agents can be given work here and what they did (newest first)."""
        companion = _companion(proj_service, project_id)
        found = agent_runs.list_runs(companion)
        return {"runners": agent_runs.runners_view(found), "runs": found,
                "active": next((r["id"] for r in found if r["status"] == "running"), None),
                "questions": owner_questions.of_run(companion)}

    @app.post("/api/connected/{project_id}/runs", status_code=201)
    def start_agent_run(project_id: str, req: RunRequest):
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.start_run(companion, req.runner, req.kind, req.item, req.note, req.allow_edits)
        except (agent_runs.RunBusy, ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.get("/api/connected/{project_id}/runs/{run_id}")
    def agent_run_view(project_id: str, run_id: str, after: int = Query(default=0, ge=0)):
        """The run as a conversation: readable steps from line ``after`` of its stream (short polling)."""
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.conversation(companion, run_id, after)
        except (ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.get("/api/connected/{project_id}/runs/{run_id}/feedback-signals")
    def agent_run_feedback_signals(project_id: str, run_id: str):
        """Owner-only bounded preview for this run; no report is created."""
        from ..onboarding import feedback_signals
        companion = _companion(proj_service, project_id)
        try:
            return feedback_signals.preview(companion, run_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)
        except OSError as exc:
            raise HTTPException(503, "Run trace unavailable; no review performed") from exc

    @app.get("/api/connected/{project_id}/runs/{run_id}/files")
    def agent_run_files(project_id: str, run_id: str):
        """Which files the agent read and changed in the run, with their git state (read-only, V-111)."""
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.run_files(companion, run_id)
        except (ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.get("/api/connected/{project_id}/runs/{run_id}/files/diff")
    def agent_run_file_diff(project_id: str, run_id: str, path: str = Query(min_length=1, max_length=1000)):
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.run_file_diff(companion, run_id, path)
        except (ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.post("/api/connected/{project_id}/runs/{run_id}/seen")
    def agent_run_seen(project_id: str, run_id: str, req: RunSeenRequest):
        """Owner: the conversation is read, or marked unread again (V-111). Only his mark changes."""
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.mark_seen(companion, run_id, req.seen)
        except (ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.post("/api/connected/{project_id}/runs/{run_id}/quiet")
    def agent_run_quiet(project_id: str, run_id: str, req: RunQuietRequest):
        """Owner: no phone notifications about this conversation, or again (V-111). It still waits in «Ждут меня»."""
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.set_quiet(companion, run_id, req.quiet)
        except (ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.post("/api/connected/{project_id}/runs/{run_id}/handoff", status_code=201)
    def agent_run_handoff(project_id: str, run_id: str, req: RunHandoffRequest):
        """Owner: «Подвести итог и продолжить» (V-111). The agent writes a handoff in this conversation; a new
        conversation of the same work starts from it by itself."""
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.start_handoff(companion, run_id, req.text, req.allow_edits)
        except (agent_runs.RunBusy, ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.post("/api/connected/{project_id}/runs/{run_id}/handoff/later")
    def agent_run_handoff_later(project_id: str, run_id: str, req: RunHandoffLaterRequest):
        """Owner: not now (a day) or never for this conversation. Only his mark changes."""
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.handoff_later(companion, run_id, req.never)
        except (ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.post("/api/connected/{project_id}/runs/{run_id}/cancel")
    def cancel_agent_run(project_id: str, run_id: str):
        companion = _companion(proj_service, project_id)
        try:
            return agent_runs.cancel(companion, run_id)
        except (ValueError, FileNotFoundError, RuntimeError) as exc:
            raise _run_error(exc)

    @app.post("/api/connected/{project_id}/runs/{run_id}/continue", status_code=201)
    def continue_agent_run(project_id: str, run_id: str, req: RunFollowRequest):
        companion = _companion(proj_service, project_id)
        try:
            question = None
            if req.question_id is not None:
                events = ch.read_events(companion)
                question = next((q for q in owner_questions.agent_questions(events) if q["id"] == req.question_id), None)
                if question is None or question.get("run") != run_id:
                    raise ValueError("Такого вопроса этого разговора нет")
                if not question.get("answer"):
                    raise ValueError("Сначала ответьте на вопрос")
            if question is None:
                return agent_runs.follow_up(companion, run_id, req.text, req.allow_edits)
            answer = question["answer"]
            asked, said, answers = owner_questions.for_the_agent(events, question)
            try:
                run = agent_runs.follow_up(companion, run_id, said, req.allow_edits, question=asked)
            except agent_runs.RunBusy:
                from ..onboarding import duty
                queued = duty.post(companion, "owner", said, kind="answer", resume_run=run_id,
                                   question=asked, allow_edits=req.allow_edits, answers=answers,
                                   dedupe="answer:" + (answers[0] if len(answers) == 1 else
                                                       hashlib.sha256(" ".join(answers).encode()).hexdigest()))
                return {"question": question, "answer": answer, "run": None, "queued": queued}
            return {"question": question, "answer": answer, "run": run}
        except (agent_runs.RunBusy, ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    @app.post("/api/connected/{project_id}/agent-questions/{question_id}/answer")
    def answer_agent_question(project_id: str, question_id: str, req: AgentAnswerRequest):
        """The owner answers an agent's question. Continuing the run is a separate owner action."""
        companion = _companion(proj_service, project_id)
        try:
            return owner_questions.answer_agent(companion, question_id, req.text)
        except (agent_runs.RunBusy, ValueError, FileNotFoundError) as exc:
            raise _run_error(exc)

    # ---- Workbench jobs run in the background: start (202), poll progress, cancel (owner only) ----------
    from ..onboarding import jobs as wb_jobs
    from ..onboarding.copies import with_news

    def _job_error(exc: Exception):
        if isinstance(exc, wb_jobs.Conflict):
            return HTTPException(status_code=409, detail=str(exc))
        if str(exc).startswith("No job ") or str(exc).startswith("Bad job id"):
            return HTTPException(status_code=404, detail=str(exc))
        return HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/capabilities/import")
    def add_capability(req: CapabilityManifest):
        try:
            return import_manifest(state_dir, req)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.get("/api/connected/{project_id}/capabilities")
    def project_capabilities(project_id: str):
        try:
            return discovery.inventory(_companion(proj_service, project_id), state_dir)
        except ValueError as exc:
            raise _job_error(exc)

    @app.get("/api/connected/{project_id}/capabilities/{capability}")
    def capability_guide(project_id: str, capability: str):
        _companion(proj_service, project_id)
        try:
            return discovery.owner_guide(state_dir, capability)
        except ValueError as exc:
            raise _job_error(exc)

    @app.put("/api/connected/{project_id}/capabilities/{capability}")
    def change_capability_access(project_id: str, capability: str, req: CapabilityAccessRequest):
        try:
            discovery.set_access(_companion(proj_service, project_id), state_dir, capability,
                                 req.version, req.enabled, req.expected)
            return {"id": capability, "approved_version": req.version if req.enabled else None}
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    def _recover_all():
        try:  # jobs a stopped Studio left running become "interrupted" (nothing is started again)
            for p in proj_service.list_projects():
                if p.metadata.get("layout") == "companion":
                    wb_jobs.recover_jobs(Path(p.root_path))
        except Exception:
            pass

    # Operations (and the owner's model backends) are registered when the Studio starts, not when the app is
    # built: a bare core imports no extension (tests/test_core_has_no_product_knowledge.py).
    app.router.on_startup.append(lambda: wb_jobs.load_operations(state_dir))
    app.router.on_startup.append(_recover_all)
    app.router.on_shutdown.append(lambda: wb_jobs.shutdown_jobs())

    @app.post("/api/connected/{project_id}/jobs", status_code=202)
    def start_workbench_job(project_id: str, req: JobStartRequest):
        """Records the job and returns at once with its id; the work goes on in the background."""
        companion = _companion(proj_service, project_id)
        try:
            if req.operation not in discovery.catalog() and not req.operation.startswith("local."):
                wb_jobs.load_operations(state_dir)
            options = {"key": req.key, "task": req.task, "background": True, "state_dir": state_dir,
                       "version": req.version, "origin": {"thing": req.thing} if req.thing else None}
            if req.resource_id:
                options["origin"] = {"thing": req.thing or req.resource_id, "resource_id": req.resource_id}
            if req.binding is not None:
                options["binding"] = req.binding
            return wb_jobs.start_job(companion, "owner", req.operation, req.inputs, req.params, **options)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.get("/api/connected/{project_id}/jobs")
    def list_workbench_jobs(project_id: str, limit: int = Query(default=50, ge=1, le=200)):
        companion = _companion(proj_service, project_id)
        wb_jobs.recover_jobs(companion)
        return {"jobs": wb_jobs.list_jobs(companion, limit)}

    @app.get("/api/connected/{project_id}/jobs/{job_id}")
    def workbench_job(project_id: str, job_id: str):
        companion = _companion(proj_service, project_id)
        try:
            wb_jobs.recover_jobs(companion)
            return wb_jobs.job_state(companion, job_id)
        except ValueError as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/jobs/{job_id}/cancel")
    def cancel_workbench_job(project_id: str, job_id: str):
        companion = _companion(proj_service, project_id)
        try:
            return wb_jobs.cancel_job(companion, "owner", job_id)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/jobs/{job_id}/hurry")
    def hurry_workbench_job(project_id: str, job_id: str):
        """«Не ждать»: the job that waits for free memory starts in its turn anyway."""
        companion = _companion(proj_service, project_id)
        try:
            return wb_jobs.hurry_job(companion, "owner", job_id)
        except (wb_jobs.Conflict, ValueError) as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/jobs/{job_id}/keep", status_code=201)
    def keep_workbench_output(project_id: str, job_id: str, req: JobKeepRequest):
        companion = _companion(proj_service, project_id)
        try:
            wb_jobs.load_operations(state_dir)
            options = {"task": req.task}
            if req.binding is not None:
                options["binding"] = req.binding
            return wb_jobs.keep_output(companion, "owner", job_id, req.output, req.asset, **options)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    # Pipelines with the owner's gates (V-85): runs, takes, 👍/👎 with comments. Agents start and read runs
    # through MCP; a verdict is the owner's and has no agent entrance.

    @app.get("/api/connected/{project_id}/pipelines")
    def list_pipelines(project_id: str):
        companion = _companion(proj_service, project_id)
        wb_jobs.load_operations(state_dir)
        return {"pipelines": pipes.listing(), "runs": pipes.list_runs(companion)}

    @app.post("/api/connected/{project_id}/pipelines/{pipeline_id}/runs", status_code=202)
    def start_pipeline_run(project_id: str, pipeline_id: str, req: PipelineRunRequest):
        companion = _companion(proj_service, project_id)
        try:
            options = {"state_dir": state_dir}
            if req.binding is not None:
                options["binding"] = req.binding
            if req.thing is not None:
                options["thing"] = req.thing
            return pipes.start_run(companion, "owner", pipeline_id, req.inputs, req.params, **options)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/gated-runs", status_code=202)
    def start_gated_run(project_id: str, req: GatedRunRequest):
        companion = _companion(proj_service, project_id)
        wb_jobs.load_operations(state_dir)
        try:
            return pipes.start_gated(companion, "owner", req.operation, req.inputs, req.params, req.title,
                                     req.edit, state_dir=state_dir,
                                     **({"binding": req.binding} if req.binding is not None else {}))
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.get("/api/connected/{project_id}/pipeline-runs/{run_id}")
    def pipeline_run(project_id: str, run_id: str):
        companion = _companion(proj_service, project_id)
        try:
            return pipes.run_state(companion, run_id, state_dir=state_dir)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/connected/{project_id}/pipeline-runs/{run_id}/takes/{step_id}/{n}/review")
    def pipeline_take_review(project_id: str, run_id: str, step_id: str, n: int, req: PipelineReviewRequest):
        companion = _companion(proj_service, project_id)
        try:
            return pipes.review_take(companion, "owner", run_id, step_id, n, req.action, req.expected_revision,
                                     req.target.model_dump(), text=req.text, state_dir=state_dir)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/pipeline-runs/{run_id}/takes/{step_id}/{n}/verdict")
    def pipeline_verdict(project_id: str, run_id: str, step_id: str, n: int, req: PipelineVerdictRequest):
        companion = _companion(proj_service, project_id)
        try:
            options = {"again": req.again, "edits": req.edits, "state_dir": state_dir,
                       "review_revision": req.review_revision,
                       "review_target": req.review_target.model_dump() if req.review_target else None}
            if req.binding is not None:
                options["binding"] = req.binding
            return pipes.verdict(companion, run_id, step_id, n, req.verdict, req.comment, **options)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/pipeline-runs/{run_id}/steps/{step_id}/again", status_code=202)
    def pipeline_again(project_id: str, run_id: str, step_id: str, req: PipelineAgainRequest):
        companion = _companion(proj_service, project_id)
        try:
            run = pipes.run_state(companion, run_id, state_dir=state_dir)
            index = next((i for i, s in enumerate(run["steps"]) if s["id"] == step_id), None)
            parent = ({"step": run["steps"][index - 1]["id"], "n": req.parent}
                      if req.parent is not None and index else None)
            return pipes.again(companion, "owner", run_id, step_id, parent, req.edits, req.comment,
                               state_dir=state_dir, source_take=req.source_take, review_revision=req.review_revision,
                               review_target=req.review_target.model_dump() if req.review_target else None)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/pipeline-runs/{run_id}/steps/{step_id}/compare", status_code=202)
    def pipeline_compare(project_id: str, run_id: str, step_id: str, req: CompareTakesRequest):
        companion = _companion(proj_service, project_id)
        wb_jobs.load_operations(state_dir)
        try:
            return pipes.compare_takes(companion, "owner", run_id, step_id, req.a, req.b, state_dir=state_dir)
        except (ValueError, wb_jobs.Conflict) as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/pipeline-runs/{run_id}/stop")
    def stop_pipeline_run(project_id: str, run_id: str):
        companion = _companion(proj_service, project_id)
        try:
            return pipes.stop(companion, "owner", run_id)
        except ValueError as exc:
            raise _job_error(exc)

    # The workbench panel of the Studio (BB-50.2/50.4): the same contract functions agents call through MCP.
    # Files of assets and job outputs are read through the viewer's /file route with root=companion.

    @app.get("/api/connected/{project_id}/capabilities/{capability}/workbench")
    def selected_workbench(project_id: str, capability: str):
        companion = _companion(proj_service, project_id)
        try:
            operation = discovery.describe(companion, state_dir, capability)
            if operation.get("kind") == "skill":
                raise ValueError("Этот навык содержит только инструкцию")
            operation.pop("instruction")
            wb_jobs.recover_jobs(companion)
            return {"operations": [operation], "tools": [], "load_errors": {},
                    "assets": with_news(companion, wb_jobs.list_assets(companion)),
                    "jobs": wb_jobs.list_jobs(companion, 20, operation=capability)}
        except ValueError as exc:
            raise _job_error(exc)

    @app.get("/api/connected/{project_id}/workbench")
    def workbench(project_id: str):
        """Everything the panel shows: operations, the project's assets and its latest jobs."""
        companion = _companion(proj_service, project_id)
        wb_jobs.load_operations(state_dir)
        wb_jobs.recover_jobs(companion)
        product = wb_jobs.product_of(companion)
        operations = wb_jobs.describe_operations(product, scoped=True, companion=companion, state_dir=state_dir)
        return {"operations": operations, "tools": wb_jobs.describe_tools(product, operations=operations),
                "load_errors": dict(wb_jobs.LOAD_ERRORS),
                "assets": with_news(companion, wb_jobs.list_assets(companion)), "jobs": wb_jobs.list_jobs(companion, 20)}

    _PLUGIN_UI_TYPES = {
        ".html": "text/html; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".woff2": "font/woff2",
        ".woff": "font/woff",
        ".wasm": "application/wasm",
        ".glb": "model/gltf-binary",
    }

    def _collect_workbench_tools():
        every = wb_jobs.describe_tools(every=True)  # once: whether a tool can run now is not free to find out
        found = [{**tool, "project": None, "project_name": None} for tool in every if tool["product"] is None]
        owned = [tool for tool in every if tool["product"] is not None]
        for p in proj_service.list_projects() if owned else ():
            if p.metadata.get("layout") != "companion":
                continue
            product = wb_jobs.product_of(Path(p.root_path))
            found.extend({**tool, "project": p.id, "project_name": p.name} for tool in owned if wb_jobs.owns(tool, product))
        return found

    @app.get("/api/workbench/tools")
    def workbench_tools():
        """Workbenches that packages registered as tools, for the menu «Инструменты»: each with the connected
        project it belongs to (``project`` is None for a tool of every project)."""
        wb_jobs.load_operations(state_dir)
        return {"tools": _collect_workbench_tools(), "load_errors": dict(wb_jobs.LOAD_ERRORS)}

    @app.post("/api/workbench/reload")
    def reload_workbench_plugins():
        """Reload installed and registered workbench plugins without restarting the Studio (WB-PLUG-2)."""
        wb_jobs.load_operations(state_dir, reload_modules=True)
        return {"tools": _collect_workbench_tools(), "load_errors": dict(wb_jobs.LOAD_ERRORS)}

    @app.post("/api/workbench/plugins", status_code=201)
    def register_workbench_plugin(req: PluginRegisterRequest):
        """Register a local plugin directory and load it immediately without restarting the Studio."""
        if state_dir is None:
            raise HTTPException(status_code=503, detail="Папка состояния Студии не задана")
        try:
            wb_jobs.register_plugin_path(state_dir, Path(req.path), module=req.module)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"tools": _collect_workbench_tools(), "load_errors": dict(wb_jobs.LOAD_ERRORS), "plugins": wb_jobs.list_plugins(state_dir)}

    @app.get("/api/workbench/plugins")
    def workbench_plugins():
        """The folders the owner has added, what tools each gave and why it gave none."""
        return {"plugins": wb_jobs.list_plugins(state_dir) if state_dir is not None else []}

    @app.delete("/api/workbench/plugins")
    def forget_workbench_plugin(path: str = Query(min_length=1, max_length=1000)):
        """Take a folder off the list: its tools leave the menu, its files stay."""
        if state_dir is None:
            raise HTTPException(status_code=503, detail="Папка состояния Студии не задана")
        try:
            wb_jobs.forget_plugin_path(state_dir, Path(path))
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        return {"tools": _collect_workbench_tools(), "plugins": wb_jobs.list_plugins(state_dir)}

    @app.get("/api/workbench/ui/{tool_id}")
    @app.get("/api/workbench/ui/{tool_id}/{file_path:path}")
    def workbench_tool_ui(tool_id: str, file_path: str = ""):
        """Files of a tool's page: the ones shipped inside its package and BuildBible's own ones that it uses."""
        shared = tool_id == wb_jobs.SHARED_FILES
        if not shared and tool_id not in wb_jobs.TOOLS:  # loaded by the menu already; every file of the page must not reload all
            wb_jobs.load_operations(state_dir)
        try:
            target = tool_pages.shared_file(file_path) if shared else wb_jobs.tool_ui_file(tool_id, file_path, state_dir)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        suffix = target.suffix.lower()
        if suffix not in wb_jobs.PAGE_FILES:
            raise HTTPException(status_code=403, detail=f"Тип файла {suffix!r} не разрешён для экрана плагина")
        return Response(
            content=tool_pages.page_bytes(target),
            media_type=_PLUGIN_UI_TYPES.get(suffix, "application/octet-stream"),
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/api/workbench/tools/{tool_id}/status")
    def workbench_tool_status(tool_id: str, request: Request):
        """Return dynamic provider/runtime status for a registered workbench tool."""
        if getattr(request.state, "mobile_device", None):
            raise HTTPException(status_code=403, detail="Настройки инструментов доступны только владельцу на ПК")
        if tool_id not in wb_jobs.TOOLS:
            wb_jobs.load_operations(state_dir)
        try:
            return wb_jobs.tool_status(tool_id, state_dir)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    def _where(payload) -> str:
        try:
            return str(_companion(proj_service, payload.get("project")))
        except (HTTPException, InvalidPathOrIdentifierError):
            return ""  # the action itself says that there is no such project

    @app.post("/api/workbench/tools/{tool_id}/action")
    def workbench_tool_action(tool_id: str, req: ToolActionRequest, request: Request):
        """Run a synchronous owner helper action for a registered workbench tool."""
        if getattr(request.state, "mobile_device", None):
            raise HTTPException(status_code=403, detail="Действия инструментов доступны только владельцу на ПК")
        if tool_id not in wb_jobs.TOOLS:
            wb_jobs.load_operations(state_dir)
        try:
            return _told(wb_jobs.tool_answer(tool_id, req.action, req.payload, state_dir, req.have, _where(req.payload)))
        except wb_jobs.Conflict as exc:  # somebody else has written the same thing meanwhile
            raise HTTPException(status_code=409, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/connected/{project_id}/tools/{tool_id}/guide")
    def tool_guide(project_id: str, tool_id: str):
        """«Памятка агенту»: what an agent is told about a tool, with the owner's words for every project and this one."""
        companion = _companion(proj_service, project_id)
        wb_jobs.load_operations(state_dir)
        try:
            return tool_guides.view(companion, tool_id, state_dir)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.put("/api/connected/{project_id}/tools/{tool_id}/guide")
    def save_tool_note(project_id: str, tool_id: str, req: ToolNoteRequest, request: Request):
        """The owner's words to agents about a tool; a text changed meanwhile is not overwritten (409)."""
        if getattr(request.state, "mobile_device", None):
            raise HTTPException(status_code=403, detail="Памятку агенту меняет только владелец на ПК")
        companion = _companion(proj_service, project_id)
        wb_jobs.load_operations(state_dir)
        try:
            return tool_guides.save_note(req.scope, tool_id, req.text, req.sha, state_dir, companion)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/workbench/runtimes")
    def workbench_runtimes(request: Request):
        """Read configured external workbench runtimes (owner only)."""
        if getattr(request.state, "mobile_device", None):
            raise HTTPException(status_code=403, detail="Настройки инструментов доступны только владельцу на ПК")
        return {"runtimes": svc_reg.runtimes(state_dir) if state_dir is not None else {}}

    @app.put("/api/workbench/runtimes/{name}")
    def update_workbench_runtime(name: str, req: RuntimeUpdateRequest, request: Request):
        """Save or update an external workbench runtime configuration (owner only)."""
        if getattr(request.state, "mobile_device", None):
            raise HTTPException(status_code=403, detail="Настройки инструментов доступны только владельцу на ПК")
        if state_dir is None:
            raise HTTPException(status_code=503, detail="Папка состояния Студии не задана")
        try:
            updated = svc_reg.set_runtime(state_dir, name, req.values)
            return {"name": name, "runtime": updated}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.post("/api/connected/{project_id}/assets", status_code=201)
    def import_workbench_asset(project_id: str, req: AssetImportRequest):
        companion = _companion(proj_service, project_id)
        try:
            options = {"task": req.task, "reuse": req.reuse}
            if req.binding is not None:
                options["binding"] = req.binding
            return wb_jobs.import_asset(companion, "owner", req.asset, req.source, req.path, **options)
        except (ValueError, FileNotFoundError) as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/assets/upload", status_code=201)
    def upload_workbench_asset(project_id: str, req: AssetUploadRequest):
        companion = _companion(proj_service, project_id)
        if (req.expected is None) != (req.generation is None):
            raise HTTPException(status_code=422, detail="expected and generation come together: both for the next "
                                                        "revision of an asset, neither for a new asset")
        try:
            data = base64.b64decode(req.data_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=422, detail="data_base64 is not base64")
        try:
            return wb_jobs.add_asset_bytes(companion, "owner", req.asset, req.name, data, expected=req.expected,
                                           task=req.task, generation=req.generation)
        except ValueError as exc:
            raise _job_error(exc)

    @app.put("/api/connected/{project_id}/assets/{asset}/content", status_code=201)
    async def upload_workbench_file(project_id: str, asset: str, request: Request,
                                    name: str = Query(min_length=1, max_length=200)):
        """A file the owner picked on his computer, sent as it is: a video or a recording does not fit
        into a JSON request. It becomes a new asset; nothing of an existing asset is replaced."""
        companion = _companion(proj_service, project_id)
        limit = wb_jobs.IMPORT_LIMIT
        too_big = HTTPException(status_code=413, detail=f"Файл больше {limit // (1 << 20)} МБ")
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise too_big
        try:
            file_name = wb_jobs.upload_name(name)
            if wb_jobs.asset_exists(companion, asset):
                raise wb_jobs.Conflict(f"Asset {asset} already exists")
        except ValueError as exc:
            raise _job_error(exc)
        with wb_jobs.upload_staging(companion) as folder:
            target = folder / file_name
            size = 0
            try:
                with target.open("wb") as stream:
                    async for chunk in request.stream():
                        size += len(chunk)
                        if size > limit:
                            raise too_big
                        stream.write(chunk)
            except OSError:
                raise HTTPException(status_code=422, detail=f"Bad file name: {file_name!r}")
            if not size:
                raise HTTPException(status_code=422, detail="Файл пуст")
            try:
                return await run_in_threadpool(wb_jobs.add_asset_file, companion, "owner", asset, file_name, target)
            except ValueError as exc:
                raise _job_error(exc)

    @app.post("/api/connected/{project_id}/assets/{asset}/apply")
    def apply_workbench_preview(project_id: str, asset: str, req: AssetApplyRequest):
        companion = _companion(proj_service, project_id)
        try:
            return wb_jobs.apply(companion, "owner", req.job, req.output, asset, req.expected, task=req.task,
                                 generation=req.generation)
        except ValueError as exc:
            raise _job_error(exc)

    @app.post("/api/connected/{project_id}/assets/{asset}/undo")
    def undo_workbench_asset(project_id: str, asset: str, req: AssetUndoRequest):
        companion = _companion(proj_service, project_id)
        try:
            return wb_jobs.undo(companion, "owner", asset, req.expected, task=req.task, generation=req.generation)
        except ValueError as exc:
            raise _job_error(exc)

    @app.put("/api/connected/{project_id}/appearance")
    def set_look(project_id: str, req: LookRequest):
        companion = _companion(proj_service, project_id)
        try:
            return depot.set_look(companion, req.emoji, req.color)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.put("/api/connected/{project_id}/name")
    def rename_connected(project_id: str, req: RenameRequest):
        """Owner: the project's name in the Studio and in the agents' brief. Nothing in the product changes."""
        _companion(proj_service, project_id)
        try:
            project = proj_service.rename_project(project_id, req.name)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        return {"id": project.id, "name": project.name}

    @app.put("/api/connected/{project_id}/icon")
    async def put_icon(project_id: str, request: Request):
        companion = _companion(proj_service, project_id)
        if int(request.headers.get("content-length") or 0) > depot.MAX_ICON_BYTES:
            raise HTTPException(status_code=413, detail="Картинка больше 1 МБ")
        try:
            return depot.save_icon(companion, await request.body())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    @app.delete("/api/connected/{project_id}/icon")
    def delete_icon(project_id: str):
        return depot.remove_icon(_companion(proj_service, project_id))

    @app.get("/api/connected/{project_id}/icon-candidates")
    def icon_candidates(project_id: str):
        """Pictures the project already has (icons, logos): offered as its picture in one click."""
        _companion(proj_service, project_id)
        return {"items": depot.icon_candidates(_viewer_root(project_id, "product"))}

    @app.get("/api/connected/{project_id}/icon")
    def get_icon(project_id: str):
        found = depot.icon(_companion(proj_service, project_id))
        if found is None:
            raise HTTPException(status_code=404, detail="Картинки нет")
        data, media = found
        # The URL carries the picture's hash, so a long private cache is safe.
        return Response(content=data, media_type=media, headers={"Cache-Control": "private, max-age=31536000"})

    # ---- Screenshots (I.5): the helper posts, the Studio lists and serves; the product is never touched ----
    app.state.helper_token = helper_token.load_or_create(state_dir)

    @app.get("/api/snip/projects")
    def snip_projects():
        """What the screenshot helper may know: id and name of connected projects. ``own`` marks the one this Studio runs
        from: a picture of the Studio itself is about it."""
        code, out = Path(__file__).resolve(), []
        for p in proj_service.list_projects():
            if p.metadata.get("layout") != "companion":
                continue
            product = next((s.uri_or_path for s in p.sources if s.source_id == "product"), None)
            own = bool(product) and code.is_relative_to(Path(product).resolve())
            out.append({"id": p.id, "name": p.name, **({"own": True} if own else {})})
        return out

    pieces = Pieces(MAX_SNAPSHOT_BODY)

    @app.post("/api/connected/{project_id}/snapshots", status_code=201)
    async def add_snapshot(project_id: str, request: Request, upload: Optional[str] = Query(None, pattern=r"^[0-9a-f]{24}$"),
                           part: int = Query(0, ge=0, lt=MAX_PIECES), of: int = Query(1, ge=1, le=MAX_PIECES)):
        """A whole snapshot, or a piece of one (``upload``, ``part``, ``of``): the entrance from outside takes a megabyte at a time."""
        companion = _companion(proj_service, project_id)
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_SNAPSHOT_BODY:
            raise HTTPException(status_code=413, detail="Снимок слишком большой")
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_SNAPSHOT_BODY:
                raise HTTPException(status_code=413, detail="Снимок слишком большой")
        key = f"{project_id}/{upload}" if upload else ""
        if key:
            if (made := await run_in_threadpool(pieces.made, key)) is not None:
                return made  # the answer was lost on the way and the last piece came again: one snapshot, not two
            try:
                body = pieces.add(key, part, of, bytes(body))
            except ValueError as exc:
                raise HTTPException(status_code=413, detail=str(exc))
            if body is None:
                return JSONResponse({"part": part}, status_code=202)
        return await run_in_threadpool(_save_snapshot, companion, bytes(body), key)

    def _save_snapshot(companion: Path, body: bytes, key: str) -> Dict[str, Any]:
        """In a thread: megabytes are decoded and written, and the journal may be busy for seconds; the other pages go on."""
        made = None
        try:
            try:
                req = SnapshotRequest.model_validate_json(body)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=f"Неверный запрос снимка: {str(exc)[:300]}")
            original = snaps.decode_png(req.original_png, "original_png")
            preview = snaps.decode_png(req.preview_png, "preview_png") if req.preview_png else None
            made = snaps.add_snapshot(companion, note=req.note, original=original, preview=preview,
                                      shapes=req.shapes, context=req.context, target=req.target,
                                      private=req.private, at=req.at)
            return made
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        finally:
            if key:
                pieces.finish(key, made)

    @app.get("/api/connected/{project_id}/snapshots")
    def list_snapshots(project_id: str):
        """Owner only (the helper token covers POST only). Includes private ones: they are the owner's."""
        return snaps.list_snapshots(_companion(proj_service, project_id))

    @app.get("/api/connected/{project_id}/snapshots/{snapshot_id}/{name}")
    def snapshot_file(project_id: str, snapshot_id: str, name: str):
        companion = _companion(proj_service, project_id)
        try:
            path = snaps.snapshot_file(companion, snapshot_id, name)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        media = "application/json" if name.endswith(".json") else "image/png"
        return Response(content=path.read_bytes(), media_type=media, headers={"Cache-Control": "private, no-store"})

    # ---- The Studio's «Снимок» button: the owner triggers, the running helper picks the trigger up ----
    snip_state = {"pending": None, "seen": 0.0, "spawned": None}
    HELPER_ALIVE_SECONDS = 4.0  # the helper polls about once a second

    def helper_running() -> bool:
        return time.monotonic() - snip_state["seen"] < HELPER_ALIVE_SECONDS

    @app.get("/api/snip/next")
    def snip_next():
        """Helper token: one pending trigger (or none). Polling also tells the Studio the helper is alive."""
        snip_state["seen"] = time.monotonic()
        pending, snip_state["pending"] = snip_state["pending"], None
        return {"trigger": pending}

    @app.post("/api/snip/trigger", status_code=202)
    def snip_trigger(req: SnipTriggerRequest):
        """Owner only (the helper token does not cover this route). 409 when no helper is polling."""
        if not helper_running():
            raise HTTPException(status_code=409, detail="Помощник снимков не запущен")
        project = req.project_id if req.project_id and any(r["id"] == req.project_id for r in connected_rows()) else None
        snip_state["pending"] = {"project_id": project}
        return {"queued": True}

    @app.post("/api/snip/start")
    def snip_start(request: Request):
        """Owner only: start the helper once, with this Python and fixed arguments, detached."""
        if helper_running():
            return {"started": False, "running": True}
        previous = snip_state["spawned"]
        if previous is not None and previous.poll() is None:
            return {"started": False, "running": False, "starting": True}
        base = f"http://127.0.0.1:{request.url.port or 80}"
        # A hidden console of its own (see onboarding/services.HIDDEN_CONSOLE): detached, the helper's
        # interpreter would get a visible terminal window for as long as the helper runs.
        flags = HIDDEN_CONSOLE if os.name == "nt" else 0
        snip_state["spawned"] = subprocess.Popen(
            [sys.executable, "-m", "buildbible.snip", "--url", base, "--state-dir", str(state_dir)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
            close_fds=True)
        return {"started": True, "running": False}

    # ---- Viewer (U1.4): owner only, read only. Files of the product and of the companion --------------
    # A path is relative to its root and checked there (no climbing, no links, no .git). Nothing is
    # ever written: the product stays untouched. The numbers come from the server, so the window
    # and a job receipt quote the same inspection.
    from fastapi.responses import FileResponse
    from ..onboarding import viewer_files as vf

    SHELVES = {"bb-catalog": Path(__file__).resolve().parents[3] / "catalog", "bb-shared": state_dir / "shared"}

    def _viewer_root(project_id: str, root: str) -> Path:
        companion = _companion(proj_service, project_id)
        if root == "companion":
            return companion
        if root in SHELVES:  # what every project has: the catalog of BuildBible and the folder projects of this computer share
            return SHELVES[root]
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", root):
            raise HTTPException(status_code=400, detail="Некорректный идентификатор источника")
        project = proj_service.get_project(project_id)
        source = next((s for s in project.sources if s.source_id == root), None)
        if not source or not source.uri_or_path:
            if root == "product":
                raise HTTPException(status_code=404, detail="У проекта нет папки продукта")
            raise HTTPException(status_code=422, detail=f"Источник «{root}» не найден")
        root_path = Path(source.uri_or_path)
        if not root_path.exists():
            raise HTTPException(status_code=404, detail=f"Папка источника «{root}» недоступна")
        return root_path

    @app.get("/api/connected/{project_id}/files")
    def viewer_list(project_id: str, request: Request,
                    root: str = Query(default="product", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$"),
                    path: str = Query(default="", max_length=1000)):
        base = _viewer_root(project_id, root)
        try:
            access = _device_file_access(project_id, request, root)
            if access and vf.clean_relative(path):
                access(path, allow_directory=True)
            rows = vf.list_dir(base, path)
            if access:
                rows["entries"] = _device_visible_rows(rows["entries"], access)
            return {"root": root, **rows}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/connected/{project_id}/find")
    def viewer_find(project_id: str, request: Request, kind: Literal["model", "image", "audio", "video"] = "model",
                    root: str = Query(default="product", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$"),
                    under: list[str] = Query(default=[], max_length=50),
                    skip: list[str] = Query(default=[], max_length=50)):
        """Every file of one kind in the project, newest first: the catalogue of the built-in tools
        (models, pictures, sound, video). ``under``: only these folders of the root; ``skip``: folders left out.
        ``copy_of``: a file taken into work names the file of the project it was copied from. Read only."""
        base = _viewer_root(project_id, root)
        if any(len(p) > 1000 for p in [*under, *skip]):
            raise HTTPException(status_code=422, detail="Слишком длинный путь папки")
        try:
            access = _device_file_access(project_id, request, root)
            rows = vf.find_kind(base, kind, under=under, skip=[*skip, *([MARKS] if root == "companion" else [])])
            if access:
                rows["files"] = _device_visible_rows(rows["files"], access)
            elif root == "companion":
                rows["files"] = [{**row, "copy_of": was} if (was := wb_jobs.copied_from(base, row["path"])) else row
                                 for row in rows["files"]]
            return {"root": root, "kind": kind, **rows}
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/connected/{project_id}/inspect")
    def viewer_inspect(project_id: str, request: Request,
                       root: str = Query(default="product", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$"),
                       path: str = Query(default="", max_length=1000)):
        base = _viewer_root(project_id, root)
        try:
            access = _device_file_access(project_id, request, root)
            if access:
                access(path)
            return {"root": root, **vf.inspect_file(base, path)}
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/connected/{project_id}/file")
    def viewer_file(project_id: str, request: Request,
                    root: str = Query(default="product", pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$"),
                    path: str = Query(default="", max_length=1000),
                    small: int = Query(default=0, ge=0, le=1024), model: str = Query(default="", max_length=1000), save: str = Query(default="", max_length=200)):
        """``small`` — a picture no larger than this many pixels, for lists of cards. ``model`` — the file of a model that refers to
        this one: a picture that is not there under its old name is looked for beside the model. ``save`` — the name a person takes the
        file away under: the browser listens to the answer and not to the link."""
        base = _viewer_root(project_id, root)
        try:
            access = _device_file_access(project_id, request, root)
            opened = access or (lambda name: vf.resolve(base, name, "file"))
            try:
                target = opened(path)
            except ValueError:
                named = vf.picture_beside(base, model, path) if model else None
                if not named:
                    raise
                target = opened(named)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        if target.stat().st_size > vf.MAX_SERVE_BYTES:
            raise HTTPException(status_code=413, detail="Файл слишком большой для просмотра")
        picture = vf.small_picture(target, small, state_dir / "cache" / "small") if small else None
        if picture is not None:
            # A minute in the browser: a list drawn again on every change must not ask for a hundred pictures again.
            return Response(picture, media_type="image/webp",
                            headers={"Cache-Control": "private, max-age=60", "X-Content-Type-Options": "nosniff"})
        # Inline, typed, never sniffed into something active; ranges work for audio and video seeking.
        named = bool(save) and not re.search(r'[\\/:*?"<>|\x00-\x1f]', save) and Path(save).suffix.lower() == target.suffix.lower()
        return FileResponse(target, media_type=vf.media_type(target.name), content_disposition_type="attachment" if named else "inline",
                            filename=save if named else target.name,
                            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    def _device_file_access(project_id: str, request: Request, root: str):
        if not getattr(request.state, "mobile_device", None):
            return None
        from functools import partial
        from ..onboarding.result_files import attachment_roots, resolve_attachment

        try:
            roots, private = attachment_roots(_companion(proj_service, project_id))
            roots = {**roots, **SHELVES}
        except (OSError, KeyError, ValueError):
            raise HTTPException(status_code=404, detail="Папка проекта недоступна") from None
        if root not in roots:
            raise HTTPException(status_code=404, detail="Папка проекта недоступна")
        return partial(resolve_attachment, roots, private, root)

    def _device_visible_rows(rows, access):
        visible = []
        for row in rows:
            try:
                access(row["path"], allow_directory=row.get("type") == "dir")
            except ValueError:
                continue
            visible.append(row)
        return visible

    def _project_raw_sources(project_id: str) -> list[dict]:
        project = proj_service.get_project(project_id)
        return [
            {
                "source_id": s.source_id,
                "name": s.name,
                "uri_or_path": s.uri_or_path,
                "authority": s.authority.value if hasattr(s.authority, "value") else str(s.authority),
                "read_only": bool(s.read_only),
            }
            for s in project.sources
        ]

    def _allowed_ws_sources(request: Request) -> Optional[set[str]]:
        return {"product", "companion"} if getattr(request.state, "mobile_device", None) else None

    @app.get("/api/connected/{project_id}/workspace")
    def project_workspace(project_id: str, request: Request, refresh: bool = False):
        """Areas and pipeline summary across all read-only sources of this project."""
        companion = _companion(proj_service, project_id)
        return workspace_mod.workspace_overview(
            companion,
            refresh=refresh,
            extra_sources=_project_raw_sources(project_id),
            allowed_sources=_allowed_ws_sources(request),
        )

    @app.get("/api/connected/{project_id}/workspace/areas/{area_id}")
    def project_workspace_area(
        project_id: str,
        request: Request,
        area_id: str,
        stage: str = Query(default="all", max_length=40),
        source_id: str = Query(default="all", max_length=64),
        group_id: str = Query(default="", max_length=40),
        limit: int = Query(default=120, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        refresh: bool = False,
    ):
        """Four workspace blocks for one area: materials, recipes, tools, recent work."""
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", area_id):
            raise HTTPException(status_code=400, detail="Некорректный идентификатор области")
        companion = _companion(proj_service, project_id)
        try:
            return workspace_mod.workspace_area(
                companion,
                area_id,
                stage=stage,
                source_id=source_id,
                group_id=group_id or None,
                limit=limit,
                offset=offset,
                refresh=refresh,
                state_dir=state_dir,
                extra_sources=_project_raw_sources(project_id),
                allowed_sources=_allowed_ws_sources(request),
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/connected/{project_id}/workspace/search")
    def project_workspace_search(
        project_id: str,
        request: Request,
        q: str = Query(default="", max_length=200),
        area_id: str = Query(default="all", max_length=64),
        stage: str = Query(default="all", max_length=40),
        source_id: str = Query(default="all", max_length=64),
        kind: str = Query(default="all", max_length=40),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        """Search individual resources across all areas, stages, and sources."""
        companion = _companion(proj_service, project_id)
        try:
            return workspace_mod.workspace_search(
                companion,
                q=q,
                area_id=area_id,
                stage=stage,
                source_id=source_id,
                kind=kind,
                limit=limit,
                offset=offset,
                extra_sources=_project_raw_sources(project_id),
                allowed_sources=_allowed_ws_sources(request),
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/connected/{project_id}/workspace/resources/{resource_id}")
    def project_workspace_resource(project_id: str, request: Request, resource_id: str):
        """Resource card with metadata, server inspection, cross-area links, and revisions."""
        if not re.fullmatch(r"(?:res:[0-9a-f]{12}|asset:(?!\.)[\w.-]{1,80})", resource_id):
            raise HTTPException(status_code=400, detail="Некорректный идентификатор ресурса")
        companion = _companion(proj_service, project_id)
        try:
            return workspace_mod.workspace_resource(
                companion,
                resource_id,
                extra_sources=_project_raw_sources(project_id),
                allowed_sources=_allowed_ws_sources(request),
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.post("/api/connected/{project_id}/workspace/capture")
    def project_workspace_capture(project_id: str, request: Request, req: WorkspaceCaptureRequest):
        """Owner action: copy a draft or temp file permanently into companion assets."""
        if getattr(request.state, "mobile_device", None):
            raise HTTPException(status_code=403, detail="Захват черновиков доступен только с компьютера владельца")
        companion = _companion(proj_service, project_id)
        try:
            return workspace_mod.workspace_capture_draft(
                companion,
                by="owner",
                source_id=req.source_id,
                rel_path=req.rel_path,
                asset_id=req.asset_id,
                task=req.task,
                extra_sources=_project_raw_sources(project_id),
            )
        except InvalidPathOrIdentifierError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except ValueError as exc:
            msg = str(exc)
            code = 404 if ("не найден" in msg or "недоступен" in msg) else 422
            raise HTTPException(status_code=code, detail=msg)
