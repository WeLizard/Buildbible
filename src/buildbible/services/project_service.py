"""Project lifecycle and kit application service."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, List, Optional

from ..core.models import Project, ProjectKind, Source, Checkout, AuthorityLevel, Actor, ActorRole
from ..core.kits import get_kit, ProjectKit
from ..core.exceptions import (
    ProjectAlreadyExistsError,
    ProjectNotFoundError,
    KitApplicationError
)
from ..storage.project_store import ProjectStore
from ..storage.safe_io import validate_safe_id, atomic_write_file_cas, is_inside
import json


def point_product(project: Project, new_path: str, product_identity: Optional[dict] = None) -> None:
    """The product of ``project`` and every source inside its folder, at the new place. Nothing is saved here."""
    product = next((s for s in project.sources if s.source_id == "product"), None)
    if product is None:
        raise ValueError(f"Project '{project.id}' has no product source")
    old = product.uri_or_path.replace("\\", "/").rstrip("/")
    new = new_path.replace("\\", "/").rstrip("/")

    def moved(path: str) -> str:
        norm = path.replace("\\", "/")
        if norm.rstrip("/") == old:
            return new
        if norm.startswith(old + "/"):
            return new + norm[len(old):]
        return path

    for source in project.sources:
        source.uri_or_path = moved(source.uri_or_path)
        for checkout in source.checkouts:
            checkout.local_path = moved(checkout.local_path)
    if project.description.replace("\\", "/") == f"Companion of {old}":
        project.description = f"Companion of {new_path}"
    if product_identity is not None:
        project.metadata["product_identity"] = product_identity


class ProjectService:
    def __init__(self, project_store: ProjectStore):
        self.project_store = project_store

    def create_project(
        self,
        project_id: str,
        name: str,
        root_path: str,
        kind: ProjectKind = ProjectKind.GENERIC,
        description: str = "",
        kits: Optional[List[str]] = None,
        actor: Optional[Actor] = None
    ) -> Project:
        """Creates a new project in the specified root directory and applies kits.
        BB-15: Performs full preflight checks (ID uniqueness, collisions, kit catalog)
        BEFORE creating any root directories or touching the filesystem.
        """
        # 1. Preflight ID validation
        validate_safe_id(project_id)

        # 2. Preflight ID existence check
        try:
            existing = self.project_store.get_project(project_id)
            if existing:
                raise ProjectAlreadyExistsError(f"Project with ID '{project_id}' already exists")
        except ProjectNotFoundError:
            pass

        with self.project_store.db_manager.get_connection() as conn:
            cur = conn.execute("SELECT project_id FROM projects_index WHERE project_id = ?", (project_id,))
            if cur.fetchone():
                raise ProjectAlreadyExistsError(f"Project with ID '{project_id}' already exists in index")

        # 3. Preflight path normalization and collision check BEFORE mkdir
        norm_root = self.project_store._normalize_path(root_path)
        self.project_store._check_collision(norm_root, exclude_project_id=project_id)

        # 4. Preflight kit catalog validation BEFORE mkdir
        kits_to_apply = list(kits or [])
        if "doc_core" not in kits_to_apply:
            kits_to_apply.insert(0, "doc_core")

        for kit_id in kits_to_apply:
            if not get_kit(kit_id):
                raise KitApplicationError(f"Kit '{kit_id}' not found in catalog")

        # 5. All preflight checks passed: create directory on disk
        root = Path(norm_root)
        root.mkdir(parents=True, exist_ok=True)

        # Build initial source
        initial_source = Source(
            source_id="primary_root",
            project_id=project_id,
            name="Primary Root",
            type="local_dir",
            uri_or_path=norm_root,
            authority=AuthorityLevel.CANONICAL,
            checkouts=[
                Checkout(
                    checkout_id="default_checkout",
                    source_id="primary_root",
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
            sources=[initial_source],
            kits=[]
        )

        for kit_id in kits_to_apply:
            self._apply_kit_to_path(root, project, kit_id)

        self.project_store.save_project(project)
        return project

    def register_companion(
        self,
        project_id: str,
        name: str,
        companion_root: str,
        sources: List[Source],
        description: str = "",
        *,
        expected_sha256: Optional[str] = None,
        metadata: Optional[dict] = None,
        drop_sources: Iterable[str] = (),
    ) -> Project:
        """Registers a project whose root is a companion directory next to the product.

        Unlike ``create_project`` no kit is applied: the product keeps its own queue,
        instructions and canon, and a second TASKS.md in the companion would split it.
        Re-registering the same companion refreshes the sources (idempotent adopt);
        ``drop_sources`` are earlier sources the owner no longer wants.
        """
        validate_safe_id(project_id)
        norm_root = self.project_store._normalize_path(companion_root)
        for source in sources:
            validate_safe_id(source.source_id)
            source.project_id = project_id
        try:
            project = self.project_store.get_project(project_id)
        except ProjectNotFoundError:
            project = None
        if project is not None:
            if self.project_store._normalize_path(project.root_path) != norm_root:
                raise ProjectAlreadyExistsError(
                    f"Project '{project_id}' already exists with another root '{project.root_path}'")
            by_id = {s.source_id: s for s in project.sources if s.source_id not in set(drop_sources)}
            by_id.update({s.source_id: s for s in sources})
            project.sources = list(by_id.values())
        else:
            self.project_store._check_collision(norm_root, exclude_project_id=project_id)
            Path(norm_root).mkdir(parents=True, exist_ok=True)
            project = Project(id=project_id, name=name, description=description,
                              root_path=norm_root, sources=list(sources), kits=[],
                              metadata={"layout": "companion"})
        if metadata:
            project.metadata.update(metadata)
        self.project_store.save_project(project, expected_sha256=expected_sha256)
        return project

    def _apply_kit_to_path(self, root: Path, project: Project, kit_id: str) -> None:
        kit = get_kit(kit_id)
        if not kit:
            raise KitApplicationError(f"Kit '{kit_id}' not found in catalog")

        # Create directories
        for sub_dir in kit.standard_directories:
            (root / sub_dir).mkdir(parents=True, exist_ok=True)

        manifest_entries = []

        # Write template files safely preserving user edits
        for t_file in kit.template_files:
            target_path = root / t_file.relative_path
            new_content = t_file.content_template.format(
                project_name=project.name,
                project_description=project.description
            )
            target_path.parent.mkdir(parents=True, exist_ok=True)

            if target_path.exists():
                if t_file.is_protected:
                    # Protected canonical files are never overwritten
                    continue
                try:
                    with open(target_path, "r", encoding="utf-8") as f:
                        existing_content = f.read()
                    if existing_content == new_content:
                        continue
                    # User modified this template file: preserve user's version and save candidate update
                    candidate_path = target_path.with_name(f"{target_path.name}.new_template")
                    atomic_write_file_cas(candidate_path, new_content)
                    continue
                except Exception:
                    # BB-27: On read error, NEVER fall through and overwrite user's file!
                    candidate_path = target_path.with_name(f"{target_path.name}.new_template")
                    try:
                        atomic_write_file_cas(candidate_path, new_content)
                    except Exception:
                        pass
                    continue

            atomic_write_file_cas(target_path, new_content)
            manifest_entries.append(t_file.relative_path)

        if kit_id not in project.kits:
            project.kits.append(kit_id)

        # Record kit application in manifest
        meta_dir = root / ".buildbible"
        meta_dir.mkdir(parents=True, exist_ok=True)
        manifest_file = meta_dir / "kits_manifest.json"
        manifest_data = {}
        if manifest_file.exists():
            try:
                with open(manifest_file, "r", encoding="utf-8") as f:
                    manifest_data = json.load(f)
            except Exception:
                pass
        manifest_data[kit_id] = {
            "version": getattr(kit, "version", "1.0"),
            "applied_files": manifest_entries
        }
        atomic_write_file_cas(manifest_file, json.dumps(manifest_data, ensure_ascii=False, indent=2))

    def apply_kit(self, project_id: str, kit_id: str, actor: Optional[Actor] = None) -> Project:
        """Applies an additional kit to an existing project."""
        project = self.project_store.get_project(project_id)
        root = Path(project.root_path)
        self._apply_kit_to_path(root, project, kit_id)
        self.project_store.save_project(project)
        return project

    def list_projects(self) -> List[Project]:
        return self.project_store.list_projects()

    def get_project(self, project_id: str) -> Project:
        return self.project_store.get_project(project_id)

    def relink_product(self, project_id: str, new_path: str, *,
                       expected_sha256: Optional[str] = None,
                       product_identity: Optional[dict] = None) -> Project:
        """Points the ``product`` source at its new folder after the owner moved it.

        Sources that sat inside the old product folder (private documentation roots
        found there) follow it. The companion, its journal and the other sources stay.
        """
        project = self.project_store.get_project(project_id)
        point_product(project, new_path, product_identity)
        self.project_store.save_project(project, expected_sha256=expected_sha256, write_index=False)
        return project

    def rename_project(self, project_id: str, name: str) -> Project:
        """The name people see. The id, the folders and the journal stay as they are."""
        clean = " ".join(str(name).split())
        if not clean:
            raise ValueError("Название проекта не может быть пустым")
        if len(clean) > 120:
            raise ValueError("Название проекта длиннее 120 знаков")
        project = self.project_store.get_project(project_id)
        project.name = clean
        self.project_store.save_project(project)
        return project

    def relocate_project(self, project_id: str, new_root_path: str, actor: Optional[Actor] = None) -> Project:
        """Relocates a project to a new directory safely."""
        return self.project_store.relocate_project(project_id, new_root_path)

    def add_source(
        self,
        project_id: str,
        source_id: str,
        name: str,
        uri_or_path: str,
        type: str = "local_dir",
        authority: AuthorityLevel = AuthorityLevel.CANONICAL,
        is_private: bool = False
    ) -> Source:
        """Registers an explicit external source (repository or doc folder) to the project.
        BB-17: Remote URLs (git/http/ssh) are preserved as URIs without Path.resolve() mutation.
        """
        validate_safe_id(source_id)
        project = self.project_store.get_project(project_id)
        if any(s.source_id == source_id for s in project.sources):
            raise ValueError(f"Source with ID '{source_id}' already exists in project '{project_id}'")

        is_remote_url = uri_or_path.startswith(("http://", "https://", "git@", "ssh://"))
        if is_remote_url:
            norm_uri = uri_or_path.strip()
            checkout_path = str(Path(project.root_path) / "sources" / source_id).replace("\\", "/")
        else:
            norm_uri = str(Path(uri_or_path).resolve()).replace("\\", "/")
            checkout_path = norm_uri

        source = Source(
            source_id=source_id,
            project_id=project_id,
            name=name,
            type=type,
            uri_or_path=norm_uri,
            authority=authority,
            is_private=is_private,
            checkouts=[
                Checkout(
                    checkout_id=f"{source_id}_checkout",
                    source_id=source_id,
                    local_path=checkout_path
                )
            ]
        )
        project.sources.append(source)
        self.project_store.save_project(project)
        return source

    def list_sources(
        self,
        project_id: str,
        include_private: bool = True,
        actor: Optional[Actor] = None
    ) -> List[Source]:
        """Lists registered sources, respecting private boundary policy.
        Fail-closed: private sources are listed only for a verified OWNER actor.
        """
        project = self.project_store.get_project(project_id)
        sources = project.sources
        if not include_private or actor is None or actor.role != ActorRole.OWNER:
            sources = [s for s in sources if not s.is_private]
        return sources

    def resolve_source_path(
        self,
        project_id: str,
        source_id: str,
        relative_path: str,
        actor: Optional[Actor] = None
    ) -> str:
        """Resolves unambiguous absolute path within a source, preventing path traversal and boundary leaks."""
        project = self.project_store.get_project(project_id)
        source = next((s for s in project.sources if s.source_id == source_id), None)
        if not source:
            raise ValueError(f"Source '{source_id}' not found in project '{project_id}'")

        # BB-17: private source access requires a verified OWNER actor (fail-closed).
        is_owner = actor is not None and actor.role == ActorRole.OWNER
        if source.is_private and not is_owner:
            raise PermissionError(f"Access denied: source '{source_id}' is marked private and requires OWNER authorization")

        base = Path(source.uri_or_path).resolve()
        target = (base / relative_path).resolve()
        if not is_inside(target, base):
            raise PermissionError(f"Path traversal detected: '{relative_path}' is outside source root '{base}'")

        # BB-17: Check nested private source isolation
        for other in project.sources:
            if other.source_id != source_id and other.is_private and not is_owner:
                try:
                    other_base = Path(other.uri_or_path).resolve()
                except (OSError, ValueError):
                    # An unresolvable private boundary cannot be proven absent: deny.
                    raise PermissionError(
                        f"Access denied: private source '{other.source_id}' cannot be resolved")
                if is_inside(other_base, base) and is_inside(target, other_base):
                    raise PermissionError(
                        f"Access denied: target path '{relative_path}' falls within nested private boundary '{other.source_id}'"
                    )

        return str(target).replace("\\", "/")

