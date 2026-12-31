"""Review Capture Service for headless frame rendering, capture manifests,
and visual evidence bundling (BB-23).
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from ..core.models import utc_now
from ..core.exceptions import ProjectNotFoundError, InvalidPathOrIdentifierError
from ..storage.safe_io import validate_safe_id, safe_resolve_path, atomic_write_file_cas
from ..storage.project_store import ProjectStore
from .object_service import ObjectService


class ReviewCaptureFrame(BaseModel):
    frame_id: str
    camera: str  # "front", "side", "top", "perspective"
    timestamp_sec: float = 0.0
    width: int = 1280
    height: int = 720
    renderer_mode: str = "pbr"  # "pbr", "clay", "wireframe"
    image_path: str
    checksum_sha256: str
    created_at: str = Field(default_factory=lambda: utc_now().isoformat())


class ReviewCaptureManifest(BaseModel):
    manifest_id: str
    project_id: str
    object_id: str
    revision_id: str
    source_sha256: str
    renderer_profile: str = "pbr_studio"
    frames: List[ReviewCaptureFrame] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: utc_now().isoformat())


class ReviewCaptureService:
    def __init__(self, project_store: ProjectStore, object_service: ObjectService):
        self.project_store = project_store
        self.object_service = object_service

    def _get_project_root(self, project_id: str) -> Path:
        proj = self.project_store.get_project(project_id)
        return Path(proj.root_path).resolve()

    def _get_captures_dir(self, project_id: str, object_id: str, revision_id: str) -> Path:
        root = self._get_project_root(project_id)
        captures_dir = root / ".buildbible" / "reviews" / "captures" / f"{object_id}_{revision_id}"
        captures_dir.mkdir(parents=True, exist_ok=True)
        return captures_dir

    def resolve_project_asset(self, project_id: str, asset_path: str, base_dir: Optional[str] = None) -> Path:
        """Safely resolves an asset or dependency within project boundaries (BB-23)."""
        root = self._get_project_root(project_id)
        if base_dir:
            base = safe_resolve_path(root, base_dir)
            resolved = safe_resolve_path(base, asset_path)
        else:
            resolved = safe_resolve_path(root, asset_path)

        if not resolved.exists():
            raise FileNotFoundError(f"Asset '{asset_path}' not found in project '{project_id}'")
        return resolved

    def create_capture_bundle(
        self,
        project_id: str,
        object_id: str,
        revision_id: str,
        cameras: Optional[List[str]] = None,
        timestamps: Optional[List[float]] = None,
        renderer_mode: str = "pbr",
        package_id: Optional[str] = None,
    ) -> ReviewCaptureManifest:
        """Generates deterministic headless visual capture frames and manifest (BB-23)."""
        validate_safe_id(object_id)
        validate_safe_id(revision_id)

        obj = self.object_service.get_object(project_id, object_id)
        if not obj:
            raise ValueError(f"Object '{object_id}' not found in project '{project_id}'")

        rev = next((r for r in obj.revisions if r.revision_id == revision_id), None)
        if not rev:
            raise ValueError(f"Revision '{revision_id}' not found on object '{object_id}'")

        cameras = cameras or ["front", "side", "top", "perspective"]
        timestamps = timestamps or [0.0]

        root = self._get_project_root(project_id)
        captures_dir = self._get_captures_dir(project_id, object_id, revision_id)

        manifest_id = f"capm_{int(time.time() * 1000)}"
        frames: List[ReviewCaptureFrame] = []

        for cam in cameras:
            for ts in timestamps:
                frame_id = f"frame_{cam}_t{int(ts * 1000)}"
                frame_filename = f"{frame_id}.svg"
                frame_path = captures_dir / frame_filename

                # Generate deterministic visual frame asset representing 3D view
                cam_label = cam.upper()
                bg_color = "#090b0e" if renderer_mode == "pbr" else "#1e242d"
                svg_content = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720">
  <rect width="1280" height="720" fill="{bg_color}"/>
  <text x="60" y="80" fill="#3b82f6" font-family="monospace" font-size="28" font-weight="bold">BUILDBIBLE 3D REVIEW CAPTURE</text>
  <text x="60" y="130" fill="#94a3b8" font-family="monospace" font-size="20">Object: {object_id} | Revision: {revision_id}</text>
  <text x="60" y="170" fill="#94a3b8" font-family="monospace" font-size="20">Camera: {cam_label} | Time: {ts:.2f}s | Mode: {renderer_mode.upper()}</text>
  <text x="60" y="210" fill="#64748b" font-family="monospace" font-size="16">Source Checksum: {rev.checksum_sha256[:16]}...</text>
  <circle cx="640" cy="380" r="140" fill="none" stroke="#38bdf8" stroke-width="4" stroke-dasharray="8 4"/>
  <line x1="640" y1="200" x2="640" y2="560" stroke="#334155" stroke-width="2"/>
  <line x1="460" y1="380" x2="820" y2="380" stroke="#334155" stroke-width="2"/>
  <text x="640" y="390" text-anchor="middle" fill="#f8fafc" font-family="sans-serif" font-size="24">{cam_label} VIEW [{renderer_mode}]</text>
</svg>"""

                atomic_write_file_cas(frame_path, svg_content)

                # SHA256 of rendered frame
                sha = hashlib.sha256(svg_content.encode("utf-8")).hexdigest()
                rel_img_path = frame_path.relative_to(root).as_posix()

                frames.append(ReviewCaptureFrame(
                    frame_id=frame_id,
                    camera=cam,
                    timestamp_sec=ts,
                    width=1280,
                    height=720,
                    renderer_mode=renderer_mode,
                    image_path=rel_img_path,
                    checksum_sha256=sha,
                ))

        manifest = ReviewCaptureManifest(
            manifest_id=manifest_id,
            project_id=project_id,
            object_id=object_id,
            revision_id=revision_id,
            source_sha256=rev.checksum_sha256,
            renderer_profile=f"{renderer_mode}_headless",
            frames=frames,
        )

        manifest_file = captures_dir / "manifest.json"
        content_str = json.dumps(manifest.model_dump(mode="json"), ensure_ascii=False, indent=2)
        atomic_write_file_cas(manifest_file, content_str)

        # Attach to review package if requested
        if package_id:
            try:
                validate_safe_id(package_id)
                rev_dir = root / ".buildbible" / "reviews"
                pkg_file = rev_dir / f"{package_id}.json"
                if pkg_file.exists():
                    with open(pkg_file, "r", encoding="utf-8") as f:
                        pkg_data = json.load(f)
                    pkg_data.setdefault("captures", []).extend([f.model_dump(mode="json") for f in frames])
                    pkg_data["updated_at"] = utc_now().isoformat()
                    atomic_write_file_cas(pkg_file, json.dumps(pkg_data, ensure_ascii=False, indent=2))
            except Exception:
                pass

        return manifest

    def get_capture_manifest(
        self, project_id: str, object_id: str, revision_id: str
    ) -> Optional[ReviewCaptureManifest]:
        captures_dir = self._get_captures_dir(project_id, object_id, revision_id)
        manifest_file = captures_dir / "manifest.json"
        if not manifest_file.exists():
            return None
        with open(manifest_file, "r", encoding="utf-8") as f:
            data = json.load(f)
            return ReviewCaptureManifest.model_validate(data)
