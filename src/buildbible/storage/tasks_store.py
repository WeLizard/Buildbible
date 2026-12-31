"""Task storage supporting both Markdown queues (TASKS.md) and structured JSON."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Callable, List, Optional
from uuid import uuid4

from ..core.models import Task, Stage, TaskStatus, utc_now
from ..core.exceptions import TaskConflictError, TaskRevisionConflictError
from .safe_io import (
    validate_safe_id,
    safe_resolve_path,
    atomic_write_file_cas,
    atomic_update_file_cas,
    _exclusive_file_lock,
    read_settled,
)


# Regex pattern to match task lines like:
# - [ ] **Title.** Description or acceptance criteria...
TASK_LINE_RE = re.compile(
    r"^-\s*\[([ x~!X\-])\]\s+\*\*(.+?)\*\*(?:\s+(.*))?$"
)

STATUS_MAP = {
    " ": TaskStatus.BACKLOG,
    "~": TaskStatus.IN_PROGRESS,
    "x": TaskStatus.DONE,
    "X": TaskStatus.DONE,
    "!": TaskStatus.BLOCKED,
    "-": TaskStatus.CANCELLED,
}

REVERSE_STATUS_MAP = {
    TaskStatus.BACKLOG: " ",
    TaskStatus.IN_PROGRESS: "~",
    TaskStatus.DONE: "x",
    TaskStatus.BLOCKED: "!",
    TaskStatus.CANCELLED: "-",
}


TASK_ID_MARKER_RE = re.compile(r"<!--\s*id:\s*([a-zA-Z0-9_\-\.:]+)\s*-->")


class TasksStore:
    def __init__(self, project_root: str):
        self.project_root = Path(project_root).resolve()

    def _hash_block(self, text: str) -> str:
        """Returns SHA-256 hash of a text block."""
        return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()

    def load_tasks_from_markdown(
        self,
        relative_path: str = "TASKS.md",
        project_id: Optional[str] = None
    ) -> List[Task]:
        """Parses tasks from a Markdown file with stable IDs and block hashes."""
        md_file = self.project_root / relative_path
        if not md_file.exists():
            return []

        effective_project_id = project_id or self.project_root.name
        tasks: List[Task] = []
        with open(md_file, "r", encoding="utf-8") as f:
            lines = f.readlines()

        title_counts: dict[str, int] = {}
        for line_idx, line in enumerate(lines):
            stripped = line.strip()
            match = TASK_LINE_RE.match(stripped)
            if match:
                marker = match.group(1)
                title = match.group(2).strip()
                rest = TASK_ID_MARKER_RE.sub("", (match.group(3) or "")).strip()

                status = STATUS_MAP.get(marker, TaskStatus.BACKLOG)
                block_sha = self._hash_block(stripped)

                # BB-05 / R02: Stable task IDs via explicit marker or deterministic title hash
                id_match = TASK_ID_MARKER_RE.search(stripped)
                if id_match:
                    task_id = id_match.group(1)
                else:
                    count = title_counts.get(title, 0) + 1
                    title_counts[title] = count
                    slug = hashlib.sha256(title.encode("utf-8")).hexdigest()[:8]
                    task_id = f"task-{slug}" if count == 1 else f"task-{slug}-{count}"

                task = Task(
                    id=task_id,
                    project_id=effective_project_id,
                    title=title,
                    acceptance_criteria=rest,
                    status=status,
                    block_sha256=block_sha,
                    source_file=relative_path
                )
                tasks.append(task)
        return tasks

    def load_tasks(self, project_id: str) -> List[Task]:
        """Hybrid queue loader: combines Markdown tasks with structured JSON extensions."""
        md_tasks = self.load_tasks_from_markdown("TASKS.md", project_id=project_id)
        tasks_map = {t.id: t for t in md_tasks}
        order = [t.id for t in md_tasks]

        tasks_dir = self.project_root / ".buildbible" / "tasks"
        if tasks_dir.exists():
            corrupt_ids: set[str] = set()
            json_tasks: List[Task] = []
            for file_path in sorted(tasks_dir.glob("*.json")):
                if ".conflict." in file_path.name or ".draft." in file_path.name:
                    continue
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    jt = Task.model_validate(data)
                    if not jt.project_id or jt.project_id == self.project_root.name:
                        jt.project_id = project_id
                    json_tasks.append(jt)
                except Exception:
                    # BB-04 / R05: Corrupt structured task must NOT silently fall back to Markdown.
                    # We record corruption for this task ID so it is not silently replaced with raw markdown!
                    corrupt_ids.add(file_path.stem)

            # Exclude corrupted tasks from active queue so corruption is visible
            for cid in corrupt_ids:
                tasks_map.pop(cid, None)
                if cid in order:
                    order.remove(cid)

            # Overlay valid JSON tasks onto markdown tasks, or append standalone JSON tasks
            for jt in json_tasks:
                tasks_map[jt.id] = jt
                if jt.id not in order:
                    order.append(jt.id)

        return [tasks_map[tid] for tid in order if tid in tasks_map]

    @staticmethod
    def _candidate_payload(task: Task) -> tuple[Task, bytes]:
        """The normal revision hash, also used to initialize a task once."""
        candidate = task.model_copy(deep=True)
        candidate.updated_at = utc_now()

        # The previous implementation hashed only title/status/progress,
        # allowing simultaneous notes/stage updates to overwrite each other.
        # The revision now covers every writable field in the JSON task.
        fields = candidate.model_dump(
            mode="json",
            exclude={"block_sha256", "created_at", "updated_at", "progress_percentage"},
        )
        candidate.block_sha256 = hashlib.sha256(
            json.dumps(fields, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        payload = json.dumps(
            candidate.model_dump(mode="json"), ensure_ascii=False, indent=2
        ).encode("utf-8")

        return candidate, payload

    def save_task_json(self, task: Task) -> None:
        """Save a JSON task without a read/CAS/write race between processes.

        A stale update becomes a separate conflict draft, preserving the
        historical TasksStore behaviour. Corrupt JSON fails closed instead
        of being silently replaced with a new task.
        """
        validate_safe_id(task.id)
        task_file = self.project_root / ".buildbible" / "tasks" / f"{task.id}.json"
        task_file.parent.mkdir(parents=True, exist_ok=True)

        expected_revision = task.block_sha256
        candidate, payload = self._candidate_payload(task)

        class _StaleTaskRevision(Exception):
            pass

        current_revision: Optional[str] = None

        def update(current: Optional[bytes]) -> bytes:
            nonlocal current_revision
            if current is None:
                return payload
            try:
                stored = json.loads(current)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise TaskConflictError(
                    f"Task '{task.id}' has corrupt JSON: manual recovery required"
                ) from exc

            stored_revision = stored.get("block_sha256")
            current_revision = stored_revision
            if not stored_revision:
                raise TaskConflictError(
                    f"Task '{task.id}' has no stored revision: manual recovery required"
                )
            if expected_revision != stored_revision:
                raise _StaleTaskRevision()
            return payload

        try:
            atomic_update_file_cas(task_file, update)
        except _StaleTaskRevision:
            conflict_file = task_file.with_name(
                f"{task.id}.conflict.{uuid4().hex}.json"
            )
            atomic_write_file_cas(
                conflict_file,
                json.dumps(task.model_dump(mode="json"), ensure_ascii=False, indent=2),
                expected_sha256="",
            )
            raise TaskRevisionConflictError(
                f"Task '{task.id}' was modified by another writer; "
                "the rejected edit was saved as a conflict draft.",
                current_revision=current_revision,
                expected_revision=expected_revision,
                conflict_draft=conflict_file.relative_to(self.project_root).as_posix(),
            )

        task.updated_at = candidate.updated_at
        task.block_sha256 = candidate.block_sha256

    @staticmethod
    def validate_create_once_id(task_id: str) -> None:
        # This ID becomes a Windows filename (JSON and receipt), not merely a
        # logical journal label. Reject ADS, device names, trailing dots and
        # overlong/ambiguous path components rather than relying on resolve().
        if (not isinstance(task_id, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", task_id)
                or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])",task_id,re.I)):
            raise ValueError("Invalid native create-once file ID")

    def _checked_once_path(self, relative: str) -> Path:
        # Metadata and queue writers must not follow alias paths to another
        # task or project. The registered root itself is already canonical.
        current = self.project_root
        for part in Path(relative).parts:
            current = current / part
            if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
                raise TaskConflictError("Native task creation cannot use linked storage")
        return safe_resolve_path(self.project_root, relative)

    @staticmethod
    def _once_fingerprint(task: Task) -> str:
        # Only the originally authorized payload; not later mutable task work.
        payload = [task.project_id, task.id, task.title, task.acceptance_criteria, task.intent]
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()

    @staticmethod
    def _once_line(task: Task) -> str:
        def flat(value: str) -> str:
            # One physical queue row, no injected id marker. Keep the complete
            # original content in the structured task JSON.
            return " ".join(value.splitlines()).strip().replace("<!--", "&lt;!--").replace("-->", "--&gt;")
        title = flat(task.title).replace("**", r"\*\*")
        criteria = flat(task.acceptance_criteria)
        return (f"- [ ] **{title}** {criteria}".rstrip() + f" <!-- id:{task.id} -->")

    @staticmethod
    def _once_marker(data: Optional[bytes], task_id: str) -> Optional[str]:
        if data is None:
            return None
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeDecodeError as exc:
            raise TaskConflictError("Native task queue is not valid UTF-8") from exc
        matches = []
        for line in lines:
            ids = TASK_ID_MARKER_RE.findall(line)
            if task_id in ids:
                if ids != [task_id] or not TASK_LINE_RE.fullmatch(line.strip()):
                    raise TaskConflictError("Native task ID is present in an invalid queue row")
                matches.append(line.strip())
        if len(matches) > 1:
            raise TaskConflictError("Native task ID appears more than once in the queue")
        return matches[0] if matches else None

    def _append_markdown_once(self, path: Path, task: Task, line: str) -> None:
        raw = line.encode("utf-8")
        def update(current: Optional[bytes]) -> bytes:
            found = self._once_marker(current, task.id)
            if found:
                if found != line:
                    raise TaskConflictError("The reserved native queue row was changed; link it explicitly")
                return current
            if current is None:
                return b"# TASKS\n\n" + raw + b"\n"
            eol = b"\r\n" if b"\r\n" in current else b"\n"
            return current + (eol if current and not current.endswith(b"\n") else b"") + raw + eol
        atomic_update_file_cas(path, update)

    def _read_initial_task(self, data: bytes, task: Task, fingerprint: str) -> Task:
        try:
            found = Task.model_validate(json.loads(data))
        except (ValueError, TypeError) as exc:
            raise TaskConflictError("Reserved native task has unreadable JSON") from exc
        if (found.id != task.id or found.project_id != task.project_id
                or found.extensions.get("create_once_fingerprint") != fingerprint):
            raise TaskConflictError("Native task ID already belongs to a different creation")
        return found

    def _create_initial_json_once(self, path: Path, task: Task, fingerprint: str) -> Task:
        """Atomically initialize JSON, never update an already-existing task."""
        candidate, payload = self._candidate_payload(task)
        found = candidate
        def update(current: Optional[bytes]) -> bytes:
            nonlocal found
            if current is None:
                return payload
            found = self._read_initial_task(current, task, fingerprint)
            return current
        atomic_update_file_cas(path, update)
        return found

    def create_task_once(self, task: Task, *, validate_target: Optional[Callable[[], None]] = None) -> Task:
        """Create an owner-reserved native task at the end of the normal queue.

        Per-intent receipt sequences idempotent Markdown + JSON writers. A
        crash after append can be resumed with the exact ID/payload. A retry
        returns current structured work, NEVER the initial payload over it.
        A completed/deleted task is not resurrected. As with all BuildBible
        writers, arbitrary out-of-band file deletion inside the transaction
        cannot be made atomic with two files; inconsistent rows fail closed.
        """
        self.validate_create_once_id(task.id)
        if task.status != TaskStatus.BACKLOG or task.assigned_actor_id is not None or task.stages:
            raise ValueError("Create-once is for new unassigned backlog work")
        fingerprint = self._once_fingerprint(task)
        task = task.model_copy(deep=True)
        task.extensions = {**task.extensions, "create_once_fingerprint": fingerprint}
        md = self._checked_once_path("TASKS.md")
        structured = self._checked_once_path(f".buildbible/tasks/{task.id}.json")
        receipt = self._checked_once_path(f".buildbible/task-create-once/{task.id}.json")
        guard = self._checked_once_path(f".buildbible/task-create-once/{task.id}.guard")
        line = self._once_line(task)
        metadata = {"schema": 1, "task_id": task.id, "project_id": task.project_id, "digest": fingerprint}

        with _exclusive_file_lock(guard):
            if validate_target:
                validate_target()
            raw = read_settled(receipt)
            state = None
            if raw is not None:
                try:
                    record = json.loads(raw)
                except (ValueError, TypeError) as exc:
                    raise TaskConflictError("Native task creation receipt is damaged") from exc
                if (not isinstance(record, dict) or any(record.get(k) != v for k,v in metadata.items())
                        or record.get("state") not in ("reserved","markdown","complete")):
                    raise TaskConflictError("Native task creation ID or payload differs from its receipt")
                state = record["state"]

            def advance(next_state: str) -> None:
                nonlocal raw, state
                data = json.dumps({**metadata, "state": next_state},ensure_ascii=False,sort_keys=True).encode("utf-8")
                atomic_write_file_cas(receipt, data, expected_sha256=hashlib.sha256(raw).hexdigest() if raw is not None else "")
                raw, state = data, next_state

            existing = read_settled(structured)
            if state is None:
                if existing is not None or self._once_marker(read_settled(md), task.id) is not None:
                    raise TaskConflictError("Native task ID exists without its creation receipt")
                advance("reserved")
            if existing is not None:
                found = self._read_initial_task(existing, task, fingerprint)
                if state != "complete":
                    advance("complete")
                return found
            if state == "complete":
                raise TaskConflictError("Completed native creation is missing its task; reconcile, do not recreate")
            if state == "reserved":
                if validate_target:
                    validate_target()
                self._append_markdown_once(md, task, line)
                advance("markdown")
            # Read back the known row before initialization; do not overwrite
            # manual status/title changes or recreate a deliberately removed row.
            if self._once_marker(read_settled(md), task.id) != line:
                raise TaskConflictError("Reserved native queue row disappeared or changed; reconcile before linking")
            if validate_target:
                validate_target()
            result = self._create_initial_json_once(structured, task, fingerprint)
            advance("complete")
            return result

    def append_task_to_markdown(self, task: Task, relative_path: str = "TASKS.md") -> Task:
        """Append a task through the same interprocess-locked atomic update."""
        md_file = safe_resolve_path(self.project_root, relative_path)
        validate_safe_id(task.id)
        marker = REVERSE_STATUS_MAP.get(task.status, " ")
        # Stable ID links the Markdown line to the JSON task: no duplicate
        # shadow task when the two representations are read together.
        line = (f"- [{marker}] **{task.title}** {task.acceptance_criteria}".rstrip()
                + f" <!-- id:{task.id} -->\n")
        line_bytes = line.rstrip("\n").encode("utf-8")

        def append(current: Optional[bytes]) -> bytes:
            if current is None:
                return b"# TASKS\n\n" + line_bytes + b"\n"

            eol = b"\r\n" if b"\r\n" in current else b"\n"
            separator = eol if current and not current.endswith(b"\n") else b""
            return current + separator + line_bytes + eol

        atomic_update_file_cas(md_file, append)
        task.block_sha256 = self._hash_block(line)
        return task
