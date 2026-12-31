"""Task management and verifiable progress calculation service."""
from __future__ import annotations

import uuid
import json
from pathlib import Path
from typing import List, Optional

from ..core.models import Task, Stage, TaskStatus, Actor, ActorRole, utc_now
from ..core.exceptions import TaskConflictError
from ..storage.project_store import ProjectStore
from ..storage.tasks_store import TasksStore
from ..storage.safe_io import safe_resolve_path, plain_path


class TaskService:
    def __init__(self, project_store: ProjectStore):
        self.project_store = project_store

    def _get_store(self, project_id: str) -> TasksStore:
        project = self.project_store.get_project(project_id)
        return TasksStore(project.root_path)

    def list_tasks(self, project_id: str) -> List[Task]:
        """Lists all tasks for a project."""
        store = self._get_store(project_id)
        return store.load_tasks(project_id)

    def create_task(
        self,
        project_id: str,
        title: str,
        acceptance_criteria: str = "",
        intent: str = "",
        stages: Optional[List[Stage]] = None,
        weight: float = 1.0,
        use_markdown: bool = True,
        actor: Optional[Actor] = None
    ) -> Task:
        """Creates a new task. If use_markdown is True, appends to TASKS.md as well."""
        store = self._get_store(project_id)
        task_id = f"task-{uuid.uuid4().hex[:8]}"

        task = Task(
            id=task_id,
            project_id=project_id,
            title=title,
            intent=intent,
            acceptance_criteria=acceptance_criteria,
            status=TaskStatus.BACKLOG,
            weight=weight,
            stages=stages or [],
            assigned_actor_id=actor.id if actor else None
        )

        if use_markdown:
            store.append_task_to_markdown(task)
        # Always persist structured JSON as source of truth for stages
        store.save_task_json(task)
        return task

    def create_task_once(
        self, project_id: str, task_id: str, title: str, acceptance_criteria: str = "",
        intent: str = "", *, expected_root: Optional[Path] = None,
    ) -> Task:
        """Owner-approved idempotent native creation, using the existing task queue.

        The caller supplies a durable reserved ID and exact authorized payload.
        Connected products use their shared owner journal, not this writer.
        """
        TasksStore.validate_create_once_id(task_id)
        for label, value, limit in (("title",title,500),("acceptance_criteria",acceptance_criteria,20000),("intent",intent,20000)):
            if not isinstance(value,str) or len(value)>limit or "\0" in value or (label=="title" and not value.strip()):
                raise ValueError(f"Invalid native task {label}")
        project = self.project_store.get_project(project_id)
        root = plain_path(Path(project.root_path).resolve())
        if expected_root is not None and root != plain_path(Path(expected_root).resolve()):
            raise TaskConflictError("Registered project root changed since owner approval")
        if not root.is_dir():
            raise TaskConflictError("Registered native project is unavailable")
        metadata = root / ".buildbible"
        lexical_manifest = metadata / "project.json"
        if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in (metadata,lexical_manifest)):
            raise TaskConflictError("Registered native project manifest cannot use linked storage")
        manifest = safe_resolve_path(root, ".buildbible/project.json")
        try:
            record = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError,ValueError) as exc:
            raise TaskConflictError("Registered native project manifest cannot be read") from exc
        if (not isinstance(record,dict) or record.get("id") != project_id
                or not isinstance(record.get("metadata") or {},dict)
                or (record.get("metadata") or {}).get("layout") == "companion"):
            raise TaskConflictError("Requested task is not in the reserved native project")
        task = Task(id=task_id, project_id=project_id, title=title, intent=intent,
                    acceptance_criteria=acceptance_criteria, status=TaskStatus.BACKLOG)
        def validate_target() -> None:
            current = self.project_store.get_project(project_id)
            if plain_path(Path(current.root_path).resolve()) != root:
                raise TaskConflictError("Registered project moved during reserved task creation; reconcile its receipt")
        return TasksStore(root).create_task_once(task, validate_target=validate_target)

    def update_stage(
        self,
        project_id: str,
        task_id: str,
        stage_id: str,
        is_completed: bool,
        evidence_summary: Optional[str] = None,
        actor: Optional[Actor] = None
    ) -> Task:
        """Marks a stage completed with evidence and recalculates progress."""
        store = self._get_store(project_id)
        tasks = store.load_tasks(project_id)
        target = next((t for t in tasks if t.id == task_id), None)
        if not target:
            raise TaskConflictError(f"Task '{task_id}' not found in project '{project_id}'")

        stage = next((s for s in target.stages if s.stage_id == stage_id), None)
        if not stage:
            raise TaskConflictError(f"Stage '{stage_id}' not found in task '{task_id}'")

        stage.is_completed = is_completed
        stage.evidence_summary = evidence_summary
        if is_completed:
            stage.completed_at = utc_now()
        else:
            stage.completed_at = None

        # Check if all stages are completed
        if target.stages and all(s.is_completed for s in target.stages):
            target.status = TaskStatus.REVIEW  # Awaits owner review, not automatically done!

        store.save_task_json(target)
        return target

    def update_task_status(
        self,
        project_id: str,
        task_id: str,
        new_status: TaskStatus,
        actor: Optional[Actor] = None
    ) -> Task:
        """Updates task status. Owner acceptance required for final DONE if actor is specified."""
        store = self._get_store(project_id)
        tasks = store.load_tasks(project_id)
        target = next((t for t in tasks if t.id == task_id), None)
        if not target:
            raise TaskConflictError(f"Task '{task_id}' not found in project '{project_id}'")

        # Enforce owner acceptance (BB-02):
        # Setting status to DONE strictly requires verified OWNER role.
        # If actor is None, SYSTEM, or AGENT, it transitions to REVIEW.
        if new_status == TaskStatus.DONE:
            if not actor or actor.role != ActorRole.OWNER:
                target.status = TaskStatus.REVIEW
            else:
                target.status = TaskStatus.DONE
        else:
            target.status = new_status


        store.save_task_json(target)
        return target

    def add_stage_to_task(
        self,
        project_id: str,
        task_id: str,
        name: str,
        criteria: str = "",
        weight: float = 1.0
    ) -> Task:
        """Adds a new verifiable stage to a task."""
        store = self._get_store(project_id)
        tasks = store.load_tasks(project_id)
        target = next((t for t in tasks if t.id == task_id), None)
        if not target:
            raise TaskConflictError(f"Task '{task_id}' not found in project '{project_id}'")

        stage_id = f"stage-{len(target.stages) + 1}-{uuid.uuid4().hex[:4]}"
        new_stage = Stage(
            stage_id=stage_id,
            title=name,
            weight=weight,
            is_completed=False,
            evidence_summary=criteria
        )
        target.stages.append(new_stage)
        store.save_task_json(target)
        return target

    def append_task_note(
        self,
        project_id: str,
        task_id: str,
        note: str,
        actor_id: str = "owner"
    ) -> Task:
        """Appends a timestamped note to task description."""
        store = self._get_store(project_id)
        tasks = store.load_tasks(project_id)
        target = next((t for t in tasks if t.id == task_id), None)
        if not target:
            raise TaskConflictError(f"Task '{task_id}' not found in project '{project_id}'")

        stamp = utc_now().strftime("%Y-%m-%d %H:%M")
        addition = f"\n\n> [{stamp} @{actor_id}]: {note.strip()}"
        if target.acceptance_criteria:
            target.acceptance_criteria += addition
        else:
            target.acceptance_criteria = addition.strip()

        store.save_task_json(target)
        return target

    def reorder_task(
        self,
        project_id: str,
        task_id: str,
        direction: str
    ) -> List[Task]:
        """Moves a task up or down in queue order."""
        store = self._get_store(project_id)
        tasks = store.load_tasks(project_id)
        idx = next((i for i, t in enumerate(tasks) if t.id == task_id), -1)
        if idx == -1:
            raise TaskConflictError(f"Task '{task_id}' not found")

        if direction == "up" and idx > 0:
            tasks[idx], tasks[idx - 1] = tasks[idx - 1], tasks[idx]
        elif direction == "down" and idx < len(tasks) - 1:
            tasks[idx], tasks[idx + 1] = tasks[idx + 1], tasks[idx]

        for order, t in enumerate(tasks):
            t.weight = float(len(tasks) - order)
            store.save_task_json(t)

        return tasks

