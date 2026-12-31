"""Owner-configured model adapters; no UI-supplied URLs, keys or workflows.

ComfyUI on loopback and an images/edits-compatible API are real HTTP transports,
not bundled models. Output always goes through the local mask/alpha compositor.
The common job service owns authorization, durable tickets, idempotency and apply.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import ipaddress
import json
import math
import os
import re
import time
import uuid
from collections.abc import Callable, Mapping
from urllib.parse import urlsplit, urlunsplit

from .masked_edit import (
    MAX_BYTES, PreviewResult, TextureInputError, _decode, _pillow, render_preview,
)

JSON_LIMIT = 90 * 1024 * 1024  # one bounded base64 image; no URL downloads
SMALL_JSON_LIMIT = 2 * 1024 * 1024
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,128}")


class ModelBackendError(RuntimeError):
    """Sanitized failure. No response bodies, credentials or input data in messages."""
    def __init__(self, code: str, *, ticket: dict | None = None, remote_may_be_running: bool = False):
        super().__init__(code)
        self.code = code
        self.ticket = copy.deepcopy(ticket)
        self.remote_may_be_running = remote_may_be_running


def _digest(value) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def _config(raw: Mapping, allow_remote: bool):
    if not isinstance(raw, Mapping):
        raise TextureInputError("Model binding must be an owner-configured object")
    config = copy.deepcopy(dict(raw))
    allowed = {"id", "kind", "base_url", "model", "api_key_env", "workflow", "bindings", "output_node"}
    if set(config) - allowed:
        raise TextureInputError("Unknown model binding fields")
    if not isinstance(config.get("id"), str) or not TOKEN.fullmatch(config["id"]):
        raise TextureInputError("Invalid backend ID")
    if config.get("kind") not in ("comfyui", "images_edit"):
        raise TextureInputError("Backend kind must be comfyui or images_edit")
    value = config.get("base_url")
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
        raise TextureInputError("Invalid configured backend endpoint")
    try:
        url = urlsplit(value)
        port = url.port
        if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                or url.password is not None or url.query or url.fragment or port == 0
                or "%" in url.path or any(p in (".", "..") for p in url.path.split("/"))):
            raise ValueError()
    except ValueError:
        raise TextureInputError("Invalid configured backend endpoint") from None
    host = url.hostname.lower()
    if host == "localhost":
        host = "127.0.0.1"  # no DNS rebinding for a declared local backend
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = False
    if not local and (not allow_remote or url.scheme != "https"):
        raise TextureInputError("Non-loopback backends require explicit remote permission and HTTPS")
    if config["kind"] == "comfyui" and not local:
        raise TextureInputError("This ComfyUI adapter is loopback-only; cloud Comfy uses another API")
    authority = f"[{host}]" if ":" in host else host
    config["base_url"] = urlunsplit((url.scheme, authority + (f":{port}" if port else ""), url.path.rstrip("/"), "", ""))
    env = config.get("api_key_env")
    if env is not None and (not isinstance(env, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,127}", env)):
        raise TextureInputError("Use an environment variable name, never a key in the binding")
    if config["kind"] == "images_edit":
        if any(k in config for k in ("workflow", "bindings", "output_node")):
            raise TextureInputError("images_edit does not accept a workflow")
        model = config.get("model")
        if not isinstance(model, str) or not 1 <= len(model) <= 128 or any(ord(c) < 32 for c in model):
            raise TextureInputError("images_edit requires an exact model ID")
    else:
        workflow = config.get("workflow")
        bindings = config.get("bindings")
        if not isinstance(workflow, dict) or not 1 <= len(workflow) <= 256 or len(json.dumps(workflow, allow_nan=False)) > SMALL_JSON_LIMIT:
            raise TextureInputError("ComfyUI requires a bounded, reviewed API workflow")
        if not isinstance(bindings, dict) or set(bindings) != {"source", "mask", "prompt"}:
            raise TextureInputError("ComfyUI needs explicit source, mask and prompt input bindings")
        targets = []
        for name, node in workflow.items():
            if (not isinstance(name, str) or not TOKEN.fullmatch(name) or not isinstance(node, dict)
                    or not isinstance(node.get("class_type"), str) or not isinstance(node.get("inputs"), dict)):
                raise TextureInputError("Invalid ComfyUI API workflow")
        for pair in bindings.values():
            if (not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) for v in pair)
                    or pair[0] not in workflow or pair[1] not in workflow[pair[0]]["inputs"]):
                raise TextureInputError("Invalid workflow input binding")
            targets.append(tuple(pair))
        if len(set(targets)) != 3 or config.get("output_node") not in workflow:
            raise TextureInputError("Ambiguous input bindings or missing output node")
    return config, local


class _HTTP:
    def __init__(self, config: dict, timeout: float):
        import requests
        self.requests = requests
        self.session = requests.Session()
        self.session.trust_env = False  # no proxy or .netrc credential surprises
        self.base = config["base_url"]
        self.timeout = timeout
        env = config.get("api_key_env")
        if env:
            secret = os.environ.get(env)
            if not secret or any(ord(c) < 32 for c in secret):
                self.session.close()
                raise ModelBackendError("missing_or_invalid_api_key")
            self.session.headers["Authorization"] = "Bearer " + secret

    def close(self):
        self.session.close()

    def call(self, method: str, path: str, *, limit=SMALL_JSON_LIMIT, effect=False, ticket=None, **kwargs) -> bytes:
        # Only adapter-defined paths, never an output URL received from a server.
        try:
            with self.session.request(method, self.base + path, allow_redirects=False, stream=True,
                                      timeout=(min(5.0, self.timeout), self.timeout), **kwargs) as response:
                if not 200 <= response.status_code < 300:
                    raise ModelBackendError(f"backend_http_{response.status_code}", ticket=ticket,
                                            remote_may_be_running=effect and response.status_code >= 500)
                chunks, total = [], 0
                for data in response.iter_content(65536):
                    total += len(data)
                    if total > limit:
                        raise ModelBackendError("backend_response_too_large", ticket=ticket, remote_may_be_running=effect)
                    chunks.append(data)
                return b"".join(chunks)
        except self.requests.RequestException:
            # An interrupted POST may already have generated/billed. Never retry it.
            raise ModelBackendError("submission_unknown" if effect else "backend_unreachable",
                                    ticket=ticket, remote_may_be_running=effect) from None

    def json(self, method: str, path: str, **kwargs) -> dict:
        raw = self.call(method, path, **kwargs)
        try:
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError()
            return result
        except (ValueError, UnicodeError):
            raise ModelBackendError("invalid_backend_json", ticket=kwargs.get("ticket"),
                                    remote_may_be_running=kwargs.get("effect", False)) from None


def _encode(image, colors=()):
    _, _, _, PngModule, _ = _pillow()
    meta = PngModule.PngInfo()
    for name, value in colors:
        meta.add(name, value)
    out = io.BytesIO()
    image.save(out, format="PNG", pnginfo=meta)
    return out.getvalue()


def _model_input(source: bytes, mask: bytes, expected: str | None):
    # Validate revision and both full PNGs before any endpoint can be contacted.
    render_preview(source, mask, operation="blur", parameters={"radius": 0}, expected_source_sha256=expected)
    Image, *_ = _pillow()
    image, colors, _ = _decode(source, "source", Image)
    selection, _, _ = _decode(mask, "mask", Image)
    if any(kind != b"sRGB" for kind, _ in colors):
        raise TextureInputError("Model editing requires untagged/sRGB input; explicitly convert ICC/gamma first")
    # Do not upload private textual/EXIF metadata embedded in the source container.
    return image, selection, colors, _encode(image), _encode(selection)


def probe_model_backend(config: Mapping, *, allow_remote=False, timeout=10) -> dict:
    """Connectivity metadata only, not a model install or a generation-quality test."""
    binding, local = _config(config, allow_remote)
    http = _HTTP(binding, timeout)
    try:
        if binding["kind"] == "comfyui":
            nodes = http.json("GET", "/object_info", limit=16 * 1024 * 1024)
            missing = sorted({v["class_type"] for v in binding["workflow"].values()} - set(nodes))
            return {"id": binding["id"], "local": local, "reachable": True,
                    "missing_nodes": missing, "ready": not missing, "generation_verified": False}
        models = http.json("GET", "/models")
        found = any(isinstance(row, dict) and row.get("id") == binding["model"] for row in models.get("data", []))
        return {"id": binding["id"], "local": local, "reachable": True,
                "model_listed": found, "ready": found, "generation_verified": False}
    finally:
        http.close()


def _safe_name(value, *, folder=False):
    if not isinstance(value, str) or len(value) > 255 or "\\" in value or ":" in value or "%" in value:
        raise ModelBackendError("unsafe_backend_file_reference")
    if any(ord(c) < 32 for c in value) or value.startswith("/") or any(p in (".", "..") for p in value.split("/")):
        raise ModelBackendError("unsafe_backend_file_reference")
    if not folder and (not value or "/" in value):
        raise ModelBackendError("unsafe_backend_file_reference")
    return value


def render_model_preview(source_png: bytes, mask_png: bytes, *, config: Mapping, prompt: str,
                         expected_source_sha256: str | None = None, opacity: int = 255,
                         allow_model_request=False, allow_remote=False, timeout: float = 180,
                         poll_interval: float = 0.5, resume_ticket: dict | None = None,
                         on_submitted: Callable[[dict], None] | None = None,
                         on_prepared: Callable[[dict], None] | None = None,
                         cancelled: Callable[[], bool] | None = None) -> PreviewResult:
    """Execute one model edit and locally constrain the returned image to the mask.

    Trusted caller persists a submission intent before invoking this function and
    saves the callback ticket in its job. Resume polls ONLY that ticket, no new POST.
    Timeout/cancel stops waiting; it does not interrupt another ComfyUI user's job.
    Model output must be a same-sized RGB/RGBA PNG; no silent resampling.
    """
    if allow_model_request is not True:
        raise ModelBackendError("model_request_not_authorized")
    binding, local = _config(config, allow_remote)
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 32000:
        raise TextureInputError("Prompt must be 1..32000 characters")
    if type(opacity) is not int or not 0 <= opacity <= 255:
        raise TextureInputError("Opacity must be 0..255")
    if (type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 1800
            or type(poll_interval) not in (int, float) or not math.isfinite(poll_interval) or not 0 < poll_interval <= 10):
        raise TextureInputError("Invalid timeout or polling interval")
    image, selection, colors, clean_source, clean_mask = _model_input(source_png, mask_png, expected_source_sha256)
    if opacity == 0 or selection.getbbox() is None:
        return render_preview(source_png, mask_png, operation="blur", parameters={"radius": 0})
    identity = {"binding": _digest(binding), "source": _digest(source_png), "mask": _digest(mask_png),
                "prompt": _digest(prompt.encode()), "opacity": opacity}
    request_digest = _digest(identity)
    ticket = {"schema": "buildbible.model_ticket/1", "backend_id": binding["id"],
              "request_digest": request_digest, "request_id": uuid.uuid4().hex}
    if resume_ticket is not None:
        if (binding["kind"] != "comfyui" or not isinstance(resume_ticket, dict)
                or resume_ticket.get("schema") != ticket["schema"] or resume_ticket.get("backend_id") != binding["id"]
                or resume_ticket.get("request_digest") != request_digest
                or not isinstance(resume_ticket.get("remote_id"), str) or not TOKEN.fullmatch(resume_ticket["remote_id"])
                or not isinstance(resume_ticket.get("request_id"), str) or not TOKEN.fullmatch(resume_ticket["request_id"])):
            raise TextureInputError("Resume ticket does not match this exact request")
        ticket = copy.deepcopy(resume_ticket)
    if cancelled and cancelled():
        raise ModelBackendError("waiting_cancelled", ticket=ticket, remote_may_be_running=resume_ticket is not None)
    if resume_ticket is None and on_prepared:
        try:
            on_prepared(copy.deepcopy(ticket))
        except Exception:
            raise ModelBackendError("intent_persistence_failed", ticket=ticket) from None
    http = _HTTP(binding, timeout if binding["kind"] == "images_edit" else min(timeout, 10))
    try:
        if binding["kind"] == "images_edit":
            Image, *_ = _pillow()
            api_mask = Image.new("RGBA", selection.size, (0, 0, 0, 255))
            # API fully transparent = editable; local grayscale white = editable.
            api_mask.putalpha(selection.point(lambda value: 0 if value else 255))
            reply = http.json("POST", "/images/edits", effect=True, ticket=ticket, limit=JSON_LIMIT,
                              data={"model": binding["model"], "prompt": prompt, "n": "1", "output_format": "png"},
                              files={"image": ("source.png", clean_source, "image/png"),
                                     "mask": ("mask.png", _encode(api_mask), "image/png")})
            try:
                data = reply["data"]
                if not isinstance(data, list) or len(data) != 1:
                    raise ValueError()
                encoded = data[0]["b64_json"]
                if not isinstance(encoded, str) or len(encoded) > ((MAX_BYTES + 2) // 3) * 4:
                    raise ValueError()
                candidate = base64.b64decode(encoded, validate=True)
            except (KeyError, ValueError, TypeError):
                raise ModelBackendError("expected_single_base64_png_no_url_download", ticket=ticket) from None
        else:
            if resume_ticket is None:
                nodes = http.json("GET", "/object_info", limit=16 * 1024 * 1024)
                if any(node["class_type"] not in nodes for node in binding["workflow"].values()):
                    raise ModelBackendError("comfy_workflow_nodes_missing")
                workflow = copy.deepcopy(binding["workflow"])
                for role, payload in (("source", clean_source), ("mask", clean_mask)):
                    name = f"bb-{ticket['request_id']}-{role}.png"
                    uploaded = http.json("POST", "/upload/image", files={"image": (name, payload, "image/png")},
                                         data={"type": "input", "overwrite": "false"})
                    if uploaded.get("type") != "input" or uploaded.get("name") != name or uploaded.get("subfolder", "") != "":
                        raise ModelBackendError("unexpected_upload_reference")
                    node, field = binding["bindings"][role]
                    workflow[node]["inputs"][field] = name
                node, field = binding["bindings"]["prompt"]
                workflow[node]["inputs"][field] = prompt
                reply = http.json("POST", "/prompt", effect=True, ticket=ticket,
                                  json={"prompt": workflow, "client_id": ticket["request_id"],
                                        "extra_data": {"buildbible_request": ticket["request_id"]}})
                remote_id = reply.get("prompt_id")
                if not isinstance(remote_id, str) or not TOKEN.fullmatch(remote_id):
                    raise ModelBackendError("submission_unknown", ticket=ticket, remote_may_be_running=True)
                ticket["remote_id"] = remote_id
                if on_submitted:
                    try:
                        on_submitted(copy.deepcopy(ticket))
                    except Exception:
                        raise ModelBackendError("ticket_persistence_failed", ticket=ticket, remote_may_be_running=True) from None
            deadline = time.monotonic() + timeout
            while True:
                if cancelled and cancelled():
                    raise ModelBackendError("waiting_cancelled", ticket=ticket, remote_may_be_running=True)
                if time.monotonic() >= deadline:
                    raise ModelBackendError("generation_pending", ticket=ticket, remote_may_be_running=True)
                history = http.json("GET", "/history/" + ticket["remote_id"], ticket=ticket)
                row = history.get(ticket["remote_id"])
                if row:
                    if not isinstance(row, dict) or not isinstance(row.get("status"), dict):
                        raise ModelBackendError("invalid_history_entry", ticket=ticket, remote_may_be_running=True)
                    status = row["status"]
                    if status.get("status_str") == "error":
                        raise ModelBackendError("generation_failed", ticket=ticket)
                    if status.get("completed") is True:
                        try:
                            images = row["outputs"][binding["output_node"]]["images"]
                            if len(images) != 1:
                                raise ValueError()
                            result = images[0]
                            name = _safe_name(result["filename"])
                            folder = _safe_name(result.get("subfolder", ""), folder=True)
                            kind = result["type"]
                            if kind not in ("output", "temp"):
                                raise ValueError()
                        except (KeyError, TypeError, ValueError):
                            raise ModelBackendError("expected_single_workflow_image", ticket=ticket) from None
                        candidate = http.call("GET", "/view", limit=MAX_BYTES, ticket=ticket,
                                              params={"filename": name, "subfolder": folder, "type": kind})
                        break
                time.sleep(min(poll_interval, max(0, deadline - time.monotonic())))
    except ModelBackendError as exc:
        # Preserve the accepted remote ID even on a polling/decoding interruption.
        if "remote_id" in ticket:
            if exc.ticket is None:
                exc.ticket = copy.deepcopy(ticket)
            if exc.code in ("backend_unreachable", "invalid_backend_json", "backend_response_too_large"):
                exc.remote_may_be_running = True
        raise
    finally:
        http.close()
    Image, *_ = _pillow()
    generated, output_colors, _ = _decode(candidate, "patch", Image)
    if generated.size != image.size:
        raise ModelBackendError("model_output_size_mismatch", ticket=ticket)
    if any(kind != b"sRGB" for kind, _ in output_colors):
        raise ModelBackendError("model_output_color_conversion_required", ticket=ticket)
    # Model alpha never overrides original transparency or gates the requested edit.
    # Re-encoding retains only the known source sRGB tag, no private model metadata.
    patch = _encode(generated.convert("RGB"), colors)
    result = render_preview(source_png, mask_png, operation="patch", parameters={"opacity": opacity},
                            patch_png=patch, expected_source_sha256=expected_source_sha256)
    receipt = {**result.receipt, "model_edit": {"backend_id": binding["id"], "kind": binding["kind"],
               "local_transport": local, "binding_sha256": identity["binding"], "model": binding.get("model"),
               "request_digest": request_digest, "prompt_sha256": identity["prompt"],
               "candidate_sha256": _digest(candidate), "ticket": ticket,
               "model_alpha_policy": "discard candidate alpha; preserve source alpha"}}
    return PreviewResult(png=result.png, receipt=receipt)
