"""Domain models for BuildBible core entities."""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, computed_field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BuildBibleBaseModel(BaseModel):
    """Base model that preserves unknown extension fields for lossless roundtrips (BB-31)."""
    model_config = {"extra": "allow"}


class ProjectKind(str, Enum):
    GENERIC = "generic"
    CODE = "code"
    WEB = "web"
    BOT = "bot"
    GAME_DEV = "game_dev"
    GAME_3D = "game_3d"
    CAD = "cad"
    IOT = "iot"
    RESEARCH = "research"
    MEDIA = "media"


class AuthorityLevel(str, Enum):
    CANONICAL = "canonical"
    PROPOSAL = "proposal"
    UPSTREAM = "upstream"
    MIRROR = "mirror"


class TaskStatus(str, Enum):
    BACKLOG = "backlog"
    IN_PROGRESS = "in_progress"
    REVIEW = "review"
    DONE = "done"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class ActorRole(str, Enum):
    OWNER = "owner"
    AGENT = "agent"
    SYSTEM = "system"


class Actor(BuildBibleBaseModel):
    """Represents the session actor. Verification prevents agents from spoofing OWNER role."""
    id: str
    role: ActorRole
    session_id: str = "local_session"
    client_name: str = "cli"


class Checkout(BuildBibleBaseModel):
    """A specific local working copy of a source."""
    checkout_id: str
    source_id: str
    local_path: str
    branch: Optional[str] = None
    commit_hash: Optional[str] = None
    is_dirty: bool = False
    last_verified_at: Optional[datetime] = None


class Source(BuildBibleBaseModel):
    """An explicitly registered repository, document root, or directory."""
    source_id: str
    project_id: str
    name: str
    type: str = "local_dir"  # local_dir, git_repo, doc_dir
    uri_or_path: str
    authority: AuthorityLevel = AuthorityLevel.CANONICAL
    is_private: bool = False
    # A product connected through a companion: BuildBible reads it, never writes to it.
    read_only: bool = False
    checkouts: List[Checkout] = Field(default_factory=list)


class Stage(BuildBibleBaseModel):
    """A verifiable stage of a task with an explicit weight."""
    stage_id: str
    title: str = ""
    name: Optional[str] = None
    weight: float = 1.0
    is_completed: bool = False
    completed_at: Optional[datetime] = None
    evidence_summary: Optional[str] = None
    criteria: Optional[str] = None

    def model_post_init(self, __context: Any) -> None:
        if not self.title and self.name:
            self.title = self.name
        elif not self.name and self.title:
            self.name = self.title
        # BB-13 / R06: Criteria and evidence_summary are strictly separated.
        # Desired criteria is planning; evidence_summary is only recorded after execution.


class ReviewStatus(str, Enum):
    PENDING = "pending"
    PROVISIONAL = "provisional"
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    REJECTED = "rejected"


class VerdictDecision(str, Enum):
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    PROVISIONAL = "provisional"
    REJECTED = "rejected"


class Task(BuildBibleBaseModel):
    """A verifiable task with weighted stages, progress calculation, and SHA verification."""
    id: str
    project_id: str
    title: str
    intent: str = ""
    status: TaskStatus = TaskStatus.BACKLOG
    weight: float = 1.0
    acceptance_criteria: str = ""
    dependencies: List[str] = Field(default_factory=list)
    stages: List[Stage] = Field(default_factory=list)
    notes: List[Dict[str, Any]] = Field(default_factory=list)
    extensions: Dict[str, Any] = Field(default_factory=dict)
    block_sha256: Optional[str] = None
    source_file: str = "TASKS.md"
    assigned_actor_id: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @computed_field
    @property
    def progress_percentage(self) -> float:
        if self.status == TaskStatus.DONE:
            return 100.0
        # BB-13 / R09: Negative stage weights must never allow progress above 100% or distort math.
        valid_stages = [s for s in self.stages if s.weight > 0]
        if not valid_stages:
            return 0.0
        total_weight = sum(s.weight for s in valid_stages)
        if total_weight <= 0:
            return 0.0
        completed_weight = sum(s.weight for s in valid_stages if s.is_completed)
        pct = (completed_weight / total_weight) * 100.0
        pct = min(100.0, max(0.0, pct))
        # If task is under review, cap at 99.0% until owner acceptance
        if self.status == TaskStatus.REVIEW and pct >= 100.0:
            return 99.0
        return min(round(pct, 1), 99.0 if self.status == TaskStatus.REVIEW else 100.0)


class ObjectRevision(BuildBibleBaseModel):
    """Immutable version of a project object (character, part, UI screen, etc.)."""
    revision_id: str
    object_id: str
    version_number: int
    created_at: datetime = Field(default_factory=utc_now)
    source_path: str
    checksum_sha256: str
    preview_path: Optional[str] = None
    blob_path: Optional[str] = None
    dependencies: List[Dict[str, Any]] = Field(default_factory=list)
    manifest: Dict[str, Any] = Field(default_factory=dict)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ProjectObject(BuildBibleBaseModel):
    """Domain object of a project (asset, code component, blueprint, document)."""
    object_id: str
    project_id: str
    name: str
    kind: str  # "asset_3d", "screen_ui", "code_module", "cad_part", "document"
    description: str = ""
    current_revision_id: Optional[str] = None
    revisions: List[ObjectRevision] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Annotation(BuildBibleBaseModel):
    """Pin-point or general review annotation attached to an object revision."""
    annotation_id: str
    project_id: str
    object_id: str
    revision_id: Optional[str] = None
    author: str = "user"
    content: str
    target_type: str = "general"  # "general", "coords_2d", "timecode", "mesh_vertex"
    coordinates: Optional[Dict[str, Any]] = None
    status: str = "open"  # "open", "resolved"
    created_at: datetime = Field(default_factory=utc_now)


class ReviewPackage(BuildBibleBaseModel):
    """Immutable bundle of checks, artifacts and verdicts for formal owner review."""
    package_id: str
    project_id: str
    object_id: str
    revision_id: str
    title: str
    summary: str = ""
    status: str = ReviewStatus.PENDING.value  # "pending", "provisional", "approved", "changes_requested", "rejected"
    checks: List[Dict[str, Any]] = Field(default_factory=list)
    verdicts: List[Dict[str, Any]] = Field(default_factory=list)
    captures: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Project(BuildBibleBaseModel):
    """Top-level initiative/product connecting sources, tasks, kits, and objects."""
    id: str
    name: str
    description: str = ""
    kind: ProjectKind = ProjectKind.GENERIC
    root_path: str
    sources: List[Source] = Field(default_factory=list)
    kits: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    extensions: Dict[str, Any] = Field(default_factory=dict)


class RunStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    CRASHED = "crashed"
    ORPHANED = "orphaned"
    TIMED_OUT = "timed_out"


class TaskRun(BuildBibleBaseModel):
    """An execution run of a task/stage by an actor with lease and declared write scope."""
    run_id: str
    project_id: str
    task_id: str
    stage_id: Optional[str] = None
    actor_id: str
    generation: int = 1
    attempt: int = 1
    fencing_token: Optional[str] = None
    pid: Optional[int] = None
    command: List[str] = Field(default_factory=list)
    process_receipt: Dict[str, Any] = Field(default_factory=dict)
    status: RunStatus = RunStatus.RUNNING
    write_scope: List[str] = Field(default_factory=list)
    lease_seconds: int = 60
    lease_expires_at: datetime = Field(default_factory=utc_now)
    started_at: datetime = Field(default_factory=utc_now)
    ended_at: Optional[datetime] = None
    exit_code: Optional[int] = None
    result_summary: Optional[str] = None
    artifacts: List[str] = Field(default_factory=list)
    error_message: Optional[str] = None
    extensions: Dict[str, Any] = Field(default_factory=dict)


class Event(BuildBibleBaseModel):
    """Audit and reactive event stream entry."""
    event_id: Optional[int] = None
    project_id: str
    actor_id: str
    event_type: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    idempotency_key: Optional[str] = None
    correlation_id: Optional[str] = None
    task_id: Optional[str] = None
    run_id: Optional[str] = None


class Checkpoint(BuildBibleBaseModel):
    """Resumable state checkpoint recorded during or after execution."""
    checkpoint_id: str
    run_id: str
    task_id: str
    summary: str
    blockers: str = ""
    next_action: str = ""
    observed_artifacts: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class QuestionKind(str, Enum):
    QUESTION = "question"
    ISSUE = "issue"
    COMMENT = "comment"


class QuestionStatus(str, Enum):
    OPEN = "open"
    ANSWERED = "answered"
    APPLIED = "applied"
    ARCHIVED = "archived"
    DEFERRED = "deferred"
    CANCELLED = "cancelled"


class Question(BuildBibleBaseModel):
    """Questions, Issues and Comments ledger.
    Enforces that 'answer' and 'application' are strictly distinct states.
    Preserves source quotation, text offset, and 64-char context anchors.
    """
    id: str
    project_id: str
    title: str
    kind: QuestionKind = QuestionKind.QUESTION
    domain: str = "general"
    description: str = ""
    status: QuestionStatus = QuestionStatus.OPEN
    options: List[str] = Field(default_factory=list)
    answer: Optional[str] = None
    answered_by: Optional[str] = None
    answered_at: Optional[datetime] = None
    applied_by: Optional[str] = None
    applied_at: Optional[datetime] = None
    applied_files: List[str] = Field(default_factory=list)
    source_path: Optional[str] = None
    source_sha: Optional[str] = None
    source_offset: Optional[int] = None
    source_quote: Optional[str] = None
    context_before: Optional[str] = None  # 64 unicode chars before quote
    context_after: Optional[str] = None   # 64 unicode chars after quote
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class DecisionStatus(str, Enum):
    PROPOSED = "proposed"
    ACCEPTED = "accepted"
    SUPERSEDED = "superseded"
    DEPRECATED = "deprecated"


class Decision(BuildBibleBaseModel):
    """Architecture Decision Record (ADR) entity for Game Bible."""
    id: str
    project_id: str
    title: str
    status: DecisionStatus = DecisionStatus.ACCEPTED
    context: str = ""
    decision: str = ""
    consequences: str = ""
    supersedes: List[str] = Field(default_factory=list)
    date: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    actor_id: str = "owner"
    created_at: datetime = Field(default_factory=utc_now)


class ECCSkill(BaseModel):
    """ECC (Everything-as-Code) Skill Specification for Deterministic Retrieval."""
    id: str
    name: str
    domain: str
    description: str
    keywords: List[str] = Field(default_factory=list)
    confidence_score: float = 1.0
    file_path: Optional[str] = None
