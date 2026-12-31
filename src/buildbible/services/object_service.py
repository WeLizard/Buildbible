"""Domain service for managing project objects, immutable revisions, annotations, and review packages."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..core.models import (
    ProjectObject,
    ObjectRevision,
    Annotation,
    ReviewPackage,
    ReviewStatus,
    VerdictDecision,
    Actor,
    ActorRole,
    utc_now,
)
from ..core.exceptions import (
    ProjectNotFoundError,
    InvalidPathOrIdentifierError,
    UnauthorizedOwnerActionError,
)
from ..storage.safe_io import validate_safe_id, safe_resolve_path, atomic_write_file_cas
from ..storage.project_store import ProjectStore


class ObjectService:
    def __init__(self, project_store: ProjectStore):
        self.project_store = project_store
        self._ephemeral_cache: Dict[str, Dict[str, ProjectObject]] = {}

    def _get_project_root(self, project_id: str) -> Path:
        proj = self.project_store.get_project(project_id)
        return Path(proj.root_path).resolve()

    def _get_objects_dir(self, project_id: str) -> Path:
        root = self._get_project_root(project_id)
        objs_dir = root / ".buildbible" / "objects"
        objs_dir.mkdir(parents=True, exist_ok=True)
        return objs_dir

    def _get_annotations_dir(self, project_id: str) -> Path:
        root = self._get_project_root(project_id)
        ann_dir = root / ".buildbible" / "annotations"
        ann_dir.mkdir(parents=True, exist_ok=True)
        return ann_dir

    def _get_reviews_dir(self, project_id: str) -> Path:
        root = self._get_project_root(project_id)
        rev_dir = root / ".buildbible" / "reviews"
        rev_dir.mkdir(parents=True, exist_ok=True)
        return rev_dir

    def _calc_file_sha256(self, file_path: Path) -> str:
        """Calculates factual SHA-256. Rejects missing files with FileNotFoundError (BB-11)."""
        if not file_path.exists():
            raise FileNotFoundError(f"Cannot calculate SHA256: file does not exist: {file_path}")
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        return h.hexdigest()

    def list_objects(self, project_id: str, persist_discovered: bool = False) -> List[ProjectObject]:
        """Lists registered objects for a project. Discovery is ephemeral by default (BB-12)."""
        objs_dir = self._get_objects_dir(project_id)
        objects: List[ProjectObject] = []

        for p in objs_dir.glob("*.json"):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    objects.append(ProjectObject.model_validate(data))
            except Exception:
                continue

        # If no objects registered yet, discover files from project directory ephemerally
        if not objects:
            objects = self._auto_discover_objects(project_id, persist=persist_discovered)

        # Sort by updated_at desc
        objects.sort(key=lambda x: x.updated_at, reverse=True)
        return objects

    def _auto_discover_objects(self, project_id: str, persist: bool = False) -> List[ProjectObject]:
        """Discovers existing 3D models and specs as ProjectObjects.
        Uses relative path slugs for stable unique IDs (BB-12).
        Does NOT write to disk during read/discovery unless persist=True.
        """
        root = self._get_project_root(project_id)
        discovered: List[ProjectObject] = []
        if project_id not in self._ephemeral_cache:
            self._ephemeral_cache[project_id] = {}

        # 1. 3D models (.glb, .gltf)
        for ext in (".glb", ".gltf"):
            for f in sorted(root.rglob(f"*{ext}")):
                # Skip buildbible internal dirs
                if ".buildbible" in f.parts:
                    continue
                rel = f.relative_to(root).as_posix()
                rel_slug = rel.replace("/", "_").replace("\\", "_").replace(".", "_").lower()
                obj_id = f"obj_{rel_slug}"
                size_bytes = f.stat().st_size
                sha = self._calc_file_sha256(f)

                rev = ObjectRevision(
                    revision_id="rev_1",
                    object_id=obj_id,
                    version_number=1,
                    source_path=rel,
                    checksum_sha256=sha,
                    preview_path=rel,
                    metadata={"size_bytes": size_bytes, "format": ext.lstrip(".").upper()},
                )

                obj = ProjectObject(
                    object_id=obj_id,
                    project_id=project_id,
                    name=f.stem.replace("_", " ").title(),
                    kind="asset_3d",
                    description=f"3D-ассет в формате {ext.upper()} ({rel})",
                    current_revision_id="rev_1",
                    revisions=[rev],
                )
                self._ephemeral_cache[project_id][obj_id] = obj
                if persist:
                    self.save_object(project_id, obj)
                discovered.append(obj)

        # 2. Canonical pipeline specs (.md)
        for doc_name in ["CHARACTER_PIPELINE.md", "README.md", "TASKS.md"]:
            doc_path = root / doc_name
            if not doc_path.exists():
                doc_path = root / "docs" / "art" / doc_name
            if doc_path.exists():
                rel = doc_path.relative_to(root).as_posix()
                rel_slug = rel.replace("/", "_").replace("\\", "_").replace(".", "_").lower()
                obj_id = f"doc_{rel_slug}"
                sha = self._calc_file_sha256(doc_path)
                size_bytes = doc_path.stat().st_size

                rev = ObjectRevision(
                    revision_id="rev_1",
                    object_id=obj_id,
                    version_number=1,
                    source_path=rel,
                    checksum_sha256=sha,
                    metadata={"size_bytes": size_bytes, "format": "MD"},
                )

                obj = ProjectObject(
                    object_id=obj_id,
                    project_id=project_id,
                    name=doc_path.stem.replace("_", " ").title(),
                    kind="document",
                    description=f"Каноническая спецификация проекта ({rel})",
                    current_revision_id="rev_1",
                    revisions=[rev],
                )
                self._ephemeral_cache[project_id][obj_id] = obj
                if persist:
                    self.save_object(project_id, obj)
                discovered.append(obj)

        return discovered

    def get_object(self, project_id: str, object_id: str) -> Optional[ProjectObject]:
        validate_safe_id(object_id)
        objs_dir = self._get_objects_dir(project_id)
        obj_file = objs_dir / f"{object_id}.json"
        if obj_file.exists():
            with open(obj_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return ProjectObject.model_validate(data)

        # Check in-memory ephemeral cache first to preserve discovery snapshot
        if project_id in self._ephemeral_cache and object_id in self._ephemeral_cache[project_id]:
            return self._ephemeral_cache[project_id][object_id]

        # Check ephemeral discovered objects
        discovered = self._auto_discover_objects(project_id, persist=False)
        for d in discovered:
            if d.object_id == object_id:
                return d
        return None

    def save_object(self, project_id: str, obj: ProjectObject) -> ProjectObject:
        validate_safe_id(obj.object_id)
        objs_dir = self._get_objects_dir(project_id)
        obj.updated_at = utc_now()
        obj_file = objs_dir / f"{obj.object_id}.json"
        content_str = json.dumps(obj.model_dump(mode="json"), ensure_ascii=False, indent=2)
        atomic_write_file_cas(obj_file, content_str)
        if project_id in self._ephemeral_cache:
            self._ephemeral_cache[project_id][obj.object_id] = obj
        return obj

    def create_revision(
        self,
        project_id: str,
        object_id: str,
        source_path: str,
        preview_path: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> ObjectRevision:
        """Creates an immutable revision of an object by storing a snapshot blob and dependency manifest (BB-11)."""
        validate_safe_id(object_id)
        obj = self.get_object(project_id, object_id)
        if not obj:
            raise ValueError(f"Object '{object_id}' not found in project '{project_id}'")

        root = self._get_project_root(project_id)
        file_path = safe_resolve_path(root, source_path)
        if not file_path.exists():
            raise FileNotFoundError(f"Source file '{source_path}' does not exist in project '{project_id}'")

        sha = self._calc_file_sha256(file_path)
        size_bytes = file_path.stat().st_size

        next_version = len(obj.revisions) + 1
        rev_id = f"rev_{next_version}"

        # BB-11: Immutable snapshot blob storage
        blob_dir = self._get_objects_dir(project_id) / object_id / "revisions" / rev_id
        blob_dir.mkdir(parents=True, exist_ok=True)
        blob_file = blob_dir / file_path.name
        blob_bytes = file_path.read_bytes()
        blob_file.write_bytes(blob_bytes)
        rel_blob_path = blob_file.relative_to(root).as_posix()

        # Extract dependency manifest (e.g. external textures / BIN for glTF)
        dep_manifest: List[Dict[str, Any]] = []
        if file_path.suffix.lower() == ".gltf":
            try:
                gltf_json = json.loads(blob_bytes.decode("utf-8"))
                for buf in gltf_json.get("buffers", []):
                    uri = buf.get("uri")
                    if uri and not uri.startswith("data:"):
                        dep_path = safe_resolve_path(file_path.parent, uri)
                        if dep_path.exists():
                            dep_sha = self._calc_file_sha256(dep_path)
                            dep_size = dep_path.stat().st_size
                            dep_rel = dep_path.relative_to(root).as_posix()
                            (blob_dir / Path(uri).name).write_bytes(dep_path.read_bytes())
                            dep_manifest.append({
                                "path": dep_rel,
                                "uri": uri,
                                "checksum_sha256": dep_sha,
                                "size_bytes": dep_size
                            })
                for img in gltf_json.get("images", []):
                    uri = img.get("uri")
                    if uri and not uri.startswith("data:"):
                        dep_path = safe_resolve_path(file_path.parent, uri)
                        if dep_path.exists():
                            dep_sha = self._calc_file_sha256(dep_path)
                            dep_size = dep_path.stat().st_size
                            dep_rel = dep_path.relative_to(root).as_posix()
                            (blob_dir / Path(uri).name).write_bytes(dep_path.read_bytes())
                            dep_manifest.append({
                                "path": dep_rel,
                                "uri": uri,
                                "checksum_sha256": dep_sha,
                                "size_bytes": dep_size
                            })
            except Exception:
                pass

        meta = dict(metadata or {})
        meta["size_bytes"] = size_bytes
        meta["blob_path"] = rel_blob_path

        manifest = {
            "source_path": source_path,
            "checksum_sha256": sha,
            "size_bytes": size_bytes,
            "blob_path": rel_blob_path,
            "dependencies": dep_manifest,
            "version_number": next_version,
            "created_at": utc_now().isoformat()
        }

        rev = ObjectRevision(
            revision_id=rev_id,
            object_id=object_id,
            version_number=next_version,
            source_path=source_path,
            checksum_sha256=sha,
            preview_path=preview_path or source_path,
            blob_path=rel_blob_path,
            dependencies=dep_manifest,
            manifest=manifest,
            metadata=meta,
        )

        obj.revisions.append(rev)
        obj.current_revision_id = rev_id
        self.save_object(project_id, obj)
        return rev

    def get_revision_content(self, project_id: str, object_id: str, revision_id: str) -> bytes:
        """Returns the immutable snapshot blob bytes of a specific revision (BB-11)."""
        obj = self.get_object(project_id, object_id)
        if not obj:
            raise ValueError(f"Object '{object_id}' not found in project '{project_id}'")
        rev = next((r for r in obj.revisions if r.revision_id == revision_id), None)
        if not rev:
            raise ValueError(f"Revision '{revision_id}' not found on object '{object_id}'")

        root = self._get_project_root(project_id)
        if rev.blob_path:
            blob_file = root / rev.blob_path
            if blob_file.exists():
                return blob_file.read_bytes()

        source_file = safe_resolve_path(root, rev.source_path)
        if source_file.exists():
            return source_file.read_bytes()

        raise FileNotFoundError(f"Neither snapshot blob nor source file found for revision '{revision_id}'")

    def check_revision_stale(self, project_id: str, object_id: str, revision_id: str) -> Dict[str, Any]:
        """Checks if current working copy in project root has drifted from the immutable revision manifest (BB-11)."""
        obj = self.get_object(project_id, object_id)
        if not obj:
            raise ValueError(f"Object '{object_id}' not found in project '{project_id}'")
        rev = next((r for r in obj.revisions if r.revision_id == revision_id), None)
        if not rev:
            raise ValueError(f"Revision '{revision_id}' not found on object '{object_id}'")

        root = self._get_project_root(project_id)
        source_file = safe_resolve_path(root, rev.source_path)

        source_changed = False
        missing_files: List[str] = []
        modified_dependencies: List[str] = []

        if not source_file.exists():
            missing_files.append(rev.source_path)
            source_changed = True
        else:
            curr_sha = self._calc_file_sha256(source_file)
            if curr_sha != rev.checksum_sha256:
                source_changed = True

        for dep in rev.dependencies:
            dep_path_rel = dep.get("path")
            expected_sha = dep.get("checksum_sha256")
            if not dep_path_rel:
                continue
            dep_file = safe_resolve_path(root, dep_path_rel)
            if not dep_file.exists():
                missing_files.append(dep_path_rel)
            else:
                dep_sha = self._calc_file_sha256(dep_file)
                if dep_sha != expected_sha:
                    modified_dependencies.append(dep_path_rel)

        is_stale = source_changed or len(missing_files) > 0 or len(modified_dependencies) > 0

        return {
            "object_id": object_id,
            "revision_id": revision_id,
            "is_stale": is_stale,
            "source_changed": source_changed,
            "missing_files": missing_files,
            "modified_dependencies": modified_dependencies
        }

    def diff_revisions(
        self,
        project_id: str,
        object_id: str,
        rev_id_a: str,
        rev_id_b: str,
    ) -> Dict[str, Any]:
        """Calculates factual difference between two immutable object revisions."""
        obj = self.get_object(project_id, object_id)
        if not obj:
            raise ValueError(f"Object '{object_id}' not found")

        rev_a = next((r for r in obj.revisions if r.revision_id == rev_id_a), None)
        rev_b = next((r for r in obj.revisions if r.revision_id == rev_id_b), None)
        if not rev_a or not rev_b:
            raise ValueError(f"Revisions '{rev_id_a}' or '{rev_id_b}' not found")

        size_a = rev_a.metadata.get("size_bytes", 0)
        size_b = rev_b.metadata.get("size_bytes", 0)

        return {
            "object_id": object_id,
            "revision_a": rev_a.model_dump(mode="json"),
            "revision_b": rev_b.model_dump(mode="json"),
            "checksum_changed": rev_a.checksum_sha256 != rev_b.checksum_sha256,
            "size_diff_bytes": size_b - size_a,
            "version_diff": rev_b.version_number - rev_a.version_number,
        }

    # --- Annotations ---

    def list_annotations(self, project_id: str, object_id: str) -> List[Annotation]:
        ann_dir = self._get_annotations_dir(project_id)
        ann_file = ann_dir / f"{object_id}.json"
        if not ann_file.exists():
            return []
        try:
            with open(ann_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                return [Annotation.model_validate(item) for item in data]
        except Exception:
            return []

    def add_annotation(
        self,
        project_id: str,
        object_id: str,
        content: str,
        revision_id: Optional[str] = None,
        author: str = "user",
        target_type: str = "general",
        coordinates: Optional[Dict[str, Any]] = None,
    ) -> Annotation:
        ann_dir = self._get_annotations_dir(project_id)
        validate_safe_id(object_id)
        ann_file = ann_dir / f"{object_id}.json"
        existing = self.list_annotations(project_id, object_id)

        ann = Annotation(
            annotation_id=f"ann_{int(time.time() * 1000)}",
            project_id=project_id,
            object_id=object_id,
            revision_id=revision_id,
            author=author,
            content=content,
            target_type=target_type,
            coordinates=coordinates,
            status="open",
        )
        existing.append(ann)

        content_str = json.dumps([a.model_dump(mode="json") for a in existing], ensure_ascii=False, indent=2)
        atomic_write_file_cas(ann_file, content_str)
        return ann

    # --- Review Packages & Verdicts ---

    def create_review_package(
        self,
        project_id: str,
        object_id: str,
        revision_id: str,
        title: str,
        summary: str = "",
        checks: Optional[List[Dict[str, Any]]] = None,
    ) -> ReviewPackage:
        """Creates a review package verifying object and revision existence (BB-12)."""
        validate_safe_id(object_id)
        obj = self.get_object(project_id, object_id)
        if not obj:
            raise ValueError(f"Object '{object_id}' not found in project '{project_id}'")

        # BB-12: Verify revision exists on object
        if obj.revisions:
            rev = next((r for r in obj.revisions if r.revision_id == revision_id), None)
            if not rev:
                raise ValueError(f"Revision '{revision_id}' not found on object '{object_id}'")
        else:
            if revision_id == "rev_1":
                rev = ObjectRevision(
                    revision_id="rev_1",
                    object_id=object_id,
                    version_number=1,
                    source_path="",
                    checksum_sha256="draft_initial",
                    metadata={"status": "draft"}
                )
                obj.revisions.append(rev)
                obj.current_revision_id = "rev_1"
                self.save_object(project_id, obj)
            else:
                raise ValueError(f"Object '{object_id}' has no revisions, cannot review '{revision_id}'")

        rev_dir = self._get_reviews_dir(project_id)
        pkg_id = f"revpkg_{int(time.time() * 1000)}"

        pkg = ReviewPackage(
            package_id=pkg_id,
            project_id=project_id,
            object_id=object_id,
            revision_id=revision_id,
            title=title,
            summary=summary,
            status=ReviewStatus.PENDING.value,
            checks=checks or [],
        )

        pkg_file = rev_dir / f"{pkg_id}.json"
        content_str = json.dumps(pkg.model_dump(mode="json"), ensure_ascii=False, indent=2)
        atomic_write_file_cas(pkg_file, content_str)
        return pkg

    def submit_verdict(
        self,
        project_id: str,
        package_id: str,
        actor: Actor,
        decision: str,  # "approved" | "changes_requested" | "provisional" | "rejected"
        comment: str = "",
    ) -> ReviewPackage:
        """Submits a verdict on a review package enforcing owner acceptance protocol (BB-02, BB-12)."""
        validate_safe_id(package_id)
        rev_dir = self._get_reviews_dir(project_id)
        pkg_file = rev_dir / f"{package_id}.json"
        if not pkg_file.exists():
            raise ValueError(f"Review package '{package_id}' not found")

        valid_decisions = [v.value for v in VerdictDecision]
        if decision not in valid_decisions:
            raise ValueError(f"Invalid verdict decision '{decision}'. Must be one of: {valid_decisions}")

        with open(pkg_file, "r", encoding="utf-8") as f:
            pkg = ReviewPackage.model_validate(json.load(f))

        # Enforce owner acceptance (BB-02, BB-12):
        # Final approval strictly requires verified OWNER role.
        # Non-owner recommendation cannot claim approved and does not become a negative changes_requested.
        # It is recorded as provisional with status provisional.
        recorded_decision = decision
        if decision == VerdictDecision.APPROVED.value:
            if actor.role != ActorRole.OWNER:
                recorded_decision = VerdictDecision.PROVISIONAL.value
                pkg.status = ReviewStatus.PROVISIONAL.value
                comment = f"[AGENT_VERDICT_PROVISIONAL]: {comment} (Требуется подтверждение владельца)"
            else:
                pkg.status = ReviewStatus.APPROVED.value
        elif decision == VerdictDecision.CHANGES_REQUESTED.value:
            pkg.status = ReviewStatus.CHANGES_REQUESTED.value
        elif decision == VerdictDecision.PROVISIONAL.value:
            pkg.status = ReviewStatus.PROVISIONAL.value
        elif decision == VerdictDecision.REJECTED.value:
            pkg.status = ReviewStatus.REJECTED.value
        else:
            pkg.status = decision

        verdict_entry = {
            "actor_id": actor.id,
            "role": actor.role.value,
            "decision": recorded_decision,
            "comment": comment,
            "submitted_at": utc_now().isoformat(),
        }
        pkg.verdicts.append(verdict_entry)
        pkg.updated_at = utc_now()

        content_str = json.dumps(pkg.model_dump(mode="json"), ensure_ascii=False, indent=2)
        atomic_write_file_cas(pkg_file, content_str)
        return pkg
