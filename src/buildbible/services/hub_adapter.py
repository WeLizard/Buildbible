"""Hub compatibility adapter matching Project Context Hub JSON schemas.
BB-18: Exposes a standardized JSON facade contract for Project Context Hub tools
and agent environments, maintaining exact task and project identities without creating
duplicate queue backends.
"""
from __future__ import annotations

from typing import Any, Dict, List
from .project_service import ProjectService
from .task_service import TaskService


class HubAdapter:
    ADAPTER_MODE = "facade_compat"
    CONTRACT_VERSION = "1.0.0"

    def __init__(self, project_service: ProjectService, task_service: TaskService):
        self.project_service = project_service
        self.task_service = task_service

    def get_projects_payload(self) -> Dict[str, Any]:
        """Returns JSON schema matching GET /api/projects from Hub."""
        projects = self.project_service.list_projects()
        items = []
        for p in projects:
            sources_summary = [
                {
                    "source_id": s.source_id,
                    "type": s.type,
                    "uri_or_path": s.uri_or_path,
                    "authority": s.authority.value,
                    "is_private": s.is_private
                }
                for s in p.sources
            ]
            items.append({
                "id": p.id,
                "name": p.name,
                "root": p.root_path,
                "description": p.description,
                "kind": p.kind.value,
                "sources": sources_summary
            })
        return {
            "adapter_mode": self.ADAPTER_MODE,
            "contract_version": self.CONTRACT_VERSION,
            "projects": items,
            "total": len(items)
        }

    def get_tasks_payload(self, project_id: str, limit: int = 50, offset: int = 0) -> Dict[str, Any]:
        """Returns JSON schema matching GET /api/projects/:id/tasks from Hub."""
        all_tasks = self.task_service.list_tasks(project_id)
        sliced = all_tasks[offset:offset + limit]

        items = []
        for t in sliced:
            items.append({
                "id": t.id,
                "title": t.title,
                "state": t.status.value,
                "progress": t.progress_percentage,
                "waiting_owner": t.status.value == "review",
                "acceptance": t.acceptance_criteria,
                "task_ref": {
                    "project_id": project_id,
                    "path": t.source_file,
                    "block_sha256": t.block_sha256
                }
            })

        next_offset = offset + limit if offset + limit < len(all_tasks) else None
        return {
            "adapter_mode": self.ADAPTER_MODE,
            "contract_version": self.CONTRACT_VERSION,
            "project_id": project_id,
            "tasks": items,
            "total": len(all_tasks),
            "next_offset": next_offset,
            "warnings": []
        }
