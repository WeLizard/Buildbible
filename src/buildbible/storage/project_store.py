"""Project persistence and directory isolation."""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from .db import DatabaseManager
from ..core.models import Project, Source, Checkout, ProjectKind, AuthorityLevel
from ..core.exceptions import (
    ProjectNotFoundError,
    ProjectAlreadyExistsError,
    ProjectCollisionError
)
from .safe_io import validate_safe_id, atomic_write_file_cas, reentrant_lock


class ProjectStore:
    def __init__(self, db_manager: DatabaseManager):
        self.db_manager = db_manager

    def _normalize_path(self, path_str: str) -> str:
        """Returns normalized absolute path using forward slashes."""
        p = Path(path_str).resolve()
        return str(p).replace("\\", "/")

    def _check_collision(self, new_root: str, exclude_project_id: Optional[str] = None) -> None:
        """Ensures that new_root does not intersect or nest inside another project's root."""
        new_path = Path(new_root).resolve()
        all_projects = self.list_projects()
        for p in all_projects:
            if exclude_project_id and p.id == exclude_project_id:
                continue
            existing_path = Path(p.root_path).resolve()
            # Check if one is subpath of the other
            if new_path == existing_path:
                raise ProjectCollisionError(
                    f"Directory '{new_root}' is already the root of project '{p.id}'"
                )
            try:
                # If new_path is relative to existing_path or vice versa
                if new_path.is_relative_to(existing_path):
                    raise ProjectCollisionError(
                        f"Directory '{new_root}' is inside existing project root '{p.root_path}' (project '{p.id}')"
                    )
                if existing_path.is_relative_to(new_path):
                    raise ProjectCollisionError(
                        f"Directory '{new_root}' contains existing project root '{p.root_path}' (project '{p.id}')"
                    )
            except AttributeError:
                # Python < 3.9 fallback, though we are on 3.13
                pass

    def save_project(self, project: Project, expected_sha256: Optional[str] = None, *,
                     write_index: bool = True) -> None:
        """Persists project definition to .buildbible/project.json and indexes in DB."""
        # A source change may write only the manifest. Serialize both kinds of
        # update with the bin's final check of all registered source folders.
        with reentrant_lock(self.db_manager.db_path):
            self._save_project(project, expected_sha256, write_index)

    def _save_project(self, project: Project, expected_sha256: Optional[str], write_index: bool) -> None:
        norm_root = self._normalize_path(project.root_path)
        project.root_path = norm_root

        # Verify collisions with other projects
        validate_safe_id(project.id)
        self._check_collision(norm_root, exclude_project_id=project.id)

        if not write_index:
            # A product-path update changes only metadata. Do not create an
            # unnecessary second write/partial failure in the unchanged index.
            with self.db_manager.get_connection() as conn:
                row = conn.execute("SELECT name, kind, root_path FROM projects_index WHERE project_id = ?",
                                   (project.id,)).fetchone()
            if (row is None or row["name"] != project.name or row["kind"] != project.kind.value
                    or self._normalize_path(row["root_path"]) != norm_root):
                raise ValueError("Cannot skip indexing when indexed project fields have changed")

        meta_dir = Path(norm_root) / ".buildbible"
        meta_dir.mkdir(parents=True, exist_ok=True)
        meta_file = meta_dir / "project.json"

        # Serialize Pydantic v2
        data = project.model_dump(mode="json")
        content_str = json.dumps(data, ensure_ascii=False, indent=2)
        atomic_write_file_cas(meta_file, content_str, expected_sha256=expected_sha256)

        if not write_index:
            return

        # Index in database
        with self.db_manager.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO projects_index (project_id, name, kind, root_path, updated_at)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(project_id) DO UPDATE SET
                    name = excluded.name,
                    kind = excluded.kind,
                    root_path = excluded.root_path,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (project.id, project.name, project.kind.value, norm_root)
            )
            conn.commit()

    def get_project(self, project_id: str) -> Project:
        """Loads project by ID."""
        with self.db_manager.get_connection() as conn:
            cur = conn.execute(
                "SELECT root_path FROM projects_index WHERE project_id = ?",
                (project_id,)
            )
            row = cur.fetchone()
            if not row:
                raise ProjectNotFoundError(f"Project '{project_id}' not found in registry")
            root_path = row["root_path"]

        meta_file = Path(root_path) / ".buildbible" / "project.json"
        if not meta_file.exists():
            raise ProjectNotFoundError(f"Metadata file '{meta_file}' does not exist")

        with open(meta_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return Project.model_validate(data)

    def list_projects(self) -> List[Project]:
        """Lists all registered projects."""
        projects: List[Project] = []
        with self.db_manager.get_connection() as conn:
            cur = conn.execute("SELECT project_id, root_path FROM projects_index ORDER BY name ASC")
            rows = cur.fetchall()

        for row in rows:
            meta_file = Path(row["root_path"]) / ".buildbible" / "project.json"
            if meta_file.exists():
                try:
                    with open(meta_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    projects.append(Project.model_validate(data))
                    continue
                except Exception:
                    pass
            # BB-16: Preserve offline/unreachable/corrupt projects so collision checks still protect their registered root_path
            offline_proj = Project(
                id=row["project_id"],
                name=row["project_id"],
                root_path=row["root_path"],
                kind=ProjectKind.GENERIC,
                extensions={"status": "offline", "unreachable": True}
            )
            projects.append(offline_proj)
        return projects

    def register_existing_project(
        self,
        project_id: str,
        name: str,
        root_path: str,
        kind: ProjectKind = ProjectKind.GENERIC,
        description: str = ""
    ) -> Project:
        """Registers an existing project directory into BuildBible without damaging its files."""
        norm_root = self._normalize_path(root_path)
        meta_file = Path(norm_root) / ".buildbible" / "project.json"

        if meta_file.exists():
            with open(meta_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            project = Project.model_validate(data)
            # BB-16: Update root_path and primary source checkouts to current location
            project.root_path = norm_root
            if project.sources:
                for s in project.sources:
                    if s.source_id in ("root_source", "primary_root"):
                        s.uri_or_path = norm_root
                        for c in s.checkouts:
                            c.local_path = norm_root
            self.save_project(project)
            return project

        # If project.json doesn't exist yet, create default source for root
        default_source = Source(
            source_id="root_source",
            project_id=project_id,
            name="Primary Root",
            type="local_dir",
            uri_or_path=norm_root,
            authority=AuthorityLevel.CANONICAL,
            checkouts=[
                Checkout(
                    checkout_id="default_checkout",
                    source_id="root_source",
                    local_path=norm_root
                )
            ]
        )

        project = Project(
            id=project_id,
            name=name,
            description=description,
            kind=kind,
            root_path=norm_root,
            sources=[default_source]
        )
        self.save_project(project)
        return project

    def relocate_project(self, project_id: str, new_root_path: str) -> Project:
        """Atomically relocates a project to new_root_path, updating SQLite index and project.json."""
        project = self.get_project(project_id)
        norm_new_root = self._normalize_path(new_root_path)

        # Check collision on target directory
        self._check_collision(norm_new_root, exclude_project_id=project_id)

        old_root = Path(project.root_path)
        new_root = Path(norm_new_root)
        new_root.mkdir(parents=True, exist_ok=True)

        project.root_path = norm_new_root
        for s in project.sources:
            if s.source_id in ("root_source", "primary_root") or s.uri_or_path == str(old_root).replace("\\", "/"):
                s.uri_or_path = norm_new_root
                for c in s.checkouts:
                    if c.local_path == str(old_root).replace("\\", "/"):
                        c.local_path = norm_new_root

        self.save_project(project)
        return project
