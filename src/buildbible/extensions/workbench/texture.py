"""BB-51.1: texture operations for the shared companion job contract.

Import registers the three ordinary operations without loading Pillow or a model.
The trusted application composition root calls configure(Path(db_path).parent).
No model registry is discovered from a project, cwd, request or environment path.
The HTTP/MCP composition roots are separate BB-50.2/50.3 cards.
"""
from __future__ import annotations

import hashlib
import json
import re
import stat
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model, field_validator

from ...onboarding import jobs
from ...storage.safe_io import atomic_write_file_cas, is_inside
from ..texture_workbench import model_backends
from ..texture_workbench.masked_edit import MAX_BYTES, TextureInputError, render_preview

REGISTRY_LIMIT = 4 * 1024 * 1024
MODEL_OPERATION = "texture-model-edit"
ROLES = {"image": "maps.basecolor"}   # what the result is in the package of a thing


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class PatchParams(_Strict):
    opacity: int = Field(default=255, ge=0, le=255)


class FillParams(PatchParams):
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")

    @field_validator("color")
    @classmethod
    def exact_color(cls, value):
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError("Use exactly #rrggbb")
        return value


class BlurParams(PatchParams):
    radius: float = Field(default=1.0, ge=0, le=64)


class _ModelParams(PatchParams):
    backend_id: str
    prompt: str = Field(min_length=1, max_length=32000)

    @field_validator("prompt")
    @classmethod
    def meaningful_prompt(cls, value):
        if not value.strip():
            raise ValueError("A non-empty prompt is required")
        return value


class _ProjectPermit(_Strict):
    companion: str = Field(min_length=1, max_length=4096)
    allow_remote: bool = False

    @field_validator("companion")
    @classmethod
    def absolute_companion(cls, value):
        if not Path(value).is_absolute():
            raise ValueError("The owner must bind an absolute companion path")
        return value


class _Backend(_Strict):
    binding: dict[str, Any]
    allow_model_request: bool = False
    allow_remote: bool = False
    projects: dict[str, _ProjectPermit] = Field(default_factory=dict)
    timeout: float = Field(default=180.0, gt=0, le=1800)
    poll_interval: float = Field(default=0.5, gt=0, le=10)


class _Registry(_Strict):
    format: Literal["buildbible.texture_backends/1"] = Field(alias="schema")
    backends: dict[str, _Backend] = Field(default_factory=dict)
    # Programs under BuildBible's care (kind "service"): the same owner file, validated and used by
    # onboarding/services.py. Opaque here so one registry serves models and services.
    services: dict[str, Any] = Field(default_factory=dict)
    # What operations need installed on this computer (onboarding/services.py, ``runtimes``): opaque here too.
    runtimes: dict[str, Any] = Field(default_factory=dict)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _json(path: Path, limit: int, problem: str):
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError()
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError()
        value = json.loads(data, object_pairs_hook=_unique_object)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (OSError, ValueError, UnicodeError, RecursionError):
        # Never put malformed owner config contents, URLs or credentials in logs.
        raise ValueError(problem) from None


def _registry(path: Path) -> _Registry:
    try:
        if path.resolve(strict=True) != path.absolute():
            raise ValueError()
        result = _Registry.model_validate(_json(path, REGISTRY_LIMIT, "Invalid texture backend registry"))
        if len(result.backends) > 32:
            raise ValueError()
        for ident, entry in result.backends.items():
            if (not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ident)
                    or entry.binding.get("id") != ident or len(entry.projects) > 256):
                raise ValueError()
            # Existing adapter's pure validation; this does not contact any server.
            model_backends._config(entry.binding, entry.allow_remote)
        return result
    except (OSError, ValueError, ValidationError, RuntimeError):
        raise ValueError("Invalid or unavailable owner texture backend registry") from None


def _context(out: Path):
    out = out.resolve(strict=True)
    folder = out.parent
    if out.name != "out" or folder.parent.name != "jobs" or not re.fullmatch(r"j-[0-9a-f]{24}", folder.name):
        raise ValueError("Texture operation needs a shared job context")
    manifest = _json(folder / "manifest.json", REGISTRY_LIMIT, "Invalid texture job manifest")
    if manifest.get("id") != folder.name:
        raise ValueError("Texture job identity does not match its folder")
    return folder.parent.parent, folder, manifest


def _inputs(inputs: dict[str, Path], out: Path):
    companion, folder, manifest = _context(out)
    pinned = manifest.get("inputs", {})
    if set(pinned) != set(inputs):
        raise TextureInputError("Input snapshot does not match the job manifest")
    payloads = {}
    for role, path in inputs.items():
        path = Path(path)
        try:
            if (not is_inside(path.resolve(strict=True), (folder / "in" / role).resolve(strict=True))
                    or not stat.S_ISREG(path.lstat().st_mode)):
                raise ValueError()
            with path.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        except (OSError, ValueError, RuntimeError):
            raise TextureInputError("Unreadable input snapshot") from None
        expected = pinned[role].get("sha")
        if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != expected:
            raise TextureInputError("Input snapshot bytes do not match the pinned revision")
        payloads[role] = data
    return companion, folder, manifest, payloads


def _outputs(result, source: Path, out: Path):
    # Preserve the source name while keeping a source called receipt.json distinct.
    image_dir = out / "image"
    image_dir.mkdir()
    image = image_dir / source.name
    receipt = out / "receipt.json"
    image.write_bytes(result.png)
    receipt.write_text(json.dumps(result.receipt, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return {"image": image, "receipt": receipt}


def _local(operation, inputs, params, out):
    _, _, manifest, data = _inputs(inputs, out)
    arguments = params.model_dump()
    if operation == "fill":
        color = arguments["color"]
        arguments["color"] = [int(color[n:n + 2], 16) for n in (1, 3, 5)]
    result = render_preview(data["image"], data["mask"], operation=operation, parameters=arguments,
                            patch_png=data.get("patch"), expected_source_sha256=manifest["inputs"]["image"]["sha"])
    return _outputs(result, inputs["image"], out)


def _model(registry_path, inputs, params, out):
    companion, folder, manifest, data = _inputs(inputs, out)
    entry = _registry(registry_path).backends.get(params.backend_id)
    if entry is None or not entry.allow_model_request:
        raise ValueError("model_request_not_authorized")
    project = _json(companion / ".buildbible" / "project.json", REGISTRY_LIMIT, "Unknown companion project identity")
    permit = entry.projects.get(project.get("id"))
    if permit is None or Path(permit.companion).resolve() != companion:
        raise ValueError("model_project_not_authorized")
    # Project-specific remote consent applies to ALL its bytes, including private
    # imports and edited derivatives. Do not infer public status from filenames.
    _, local = model_backends._config(entry.binding, entry.allow_remote)
    if not local and not permit.allow_remote:
        raise ValueError("remote_project_upload_not_authorized")

    def persist(phase, ticket):
        # A recovery ticket in the existing job, not a second job/status store.
        atomic_write_file_cas(folder / "model-ticket.json",
                              json.dumps({"phase": phase, "ticket": ticket}, sort_keys=True, allow_nan=False))

    try:
        result = model_backends.render_model_preview(
            data["image"], data["mask"], config=entry.binding,
            prompt=params.prompt, opacity=params.opacity,
            expected_source_sha256=manifest["inputs"]["image"]["sha"],
            allow_model_request=entry.allow_model_request,
            allow_remote=entry.allow_remote and permit.allow_remote,
            timeout=entry.timeout, poll_interval=entry.poll_interval,
            on_prepared=lambda ticket: persist("prepared", ticket),
            on_submitted=lambda ticket: persist("submitted", ticket),
        )
    except model_backends.ModelBackendError as exc:
        if exc.remote_may_be_running:
            raise jobs.RemoteUncertain(exc.code, exc.ticket or {}) from None
        raise ValueError(exc.code) from None
    return _outputs(result, inputs["image"], out)


def configure(state_dir: Path | None) -> list[str]:
    """Called by the trusted host with its owner-state directory, never a request.

    The file is ``state_dir/workbench/backends.json``. It is re-read at execution:
    deleting/revoking a grant does not leave cached permission to upload data.
    None or a missing file disables model operations but retains ordinary editing.
    One owner state directory per host process matches the existing global registry.
    """
    for ident, title, roles, schema, operation in (
        ("texture-fill", "Заливка по маске", ["image", "mask"], FillParams, "fill"),
        ("texture-blur", "Размытие по маске", ["image", "mask"], BlurParams, "blur"),
        ("texture-patch", "Вставка по маске", ["image", "mask", "patch"], PatchParams, "patch"),
    ):
        jobs.register(jobs.Operation(ident, title, roles, schema,
                      lambda i, p, o, method=operation: _local(method, i, p, o), ["image", "receipt"], roles=ROLES))
    old = jobs.OPERATIONS.get(MODEL_OPERATION)
    if old and old.run.__module__ == __name__:
        jobs.OPERATIONS.pop(MODEL_OPERATION)
    if state_dir is None:
        return []
    path = Path(state_dir).resolve() / "workbench" / "backends.json"
    if not path.exists() and not path.is_symlink():
        return []
    registry = _registry(path)
    ids = sorted(k for k, v in registry.backends.items() if v.allow_model_request and v.projects)
    if ids:
        schema = create_model("TextureModelParams", __base__=_ModelParams,
                              backend_id=(Literal[tuple(ids)], ...))
        jobs.register(jobs.Operation(MODEL_OPERATION, "Правка по маске моделью", ["image", "mask"], schema,
                                     lambda i, p, o: _model(path, i, p, o), ["image", "receipt"], roles=ROLES, ai=True))
    return ids


configure(None)
