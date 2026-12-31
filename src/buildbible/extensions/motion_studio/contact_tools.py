"""Bounded local adapters for contact and grip tools.

Handhold is run from its pinned, locally installed checkout. Callers must put
this operation behind BuildBible's shared machine-load queue; this module does
not start a server or accept command-line options from the caller.
"""
from __future__ import annotations

import io
import argparse
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any

HANDHOLD_COMMIT = "3401ae6aff52ded1c08570676bfbb836872234c2"
INTENT_COMMIT = "4b01157aa556a7bc99e294d6b497d77996515545"
FOOT_CONTACT_COMMIT = "557476f5b8228f1df1d69ac189747a16032010e2"
MAX_INPUT_BYTES = 6 * 1024 * 1024
MAX_OUTPUT_BYTES = 64 * 1024 * 1024
RUN_TIMEOUT_SECONDS = 240
_JSON_CHUNK = 0x4E4F534A
_URI_SCHEME = re.compile(r"(?i)\b(?:https?|ftp|file|ws|wss)://|\bfile:")
_ABSOLUTE_PATH = re.compile(r"(?i)(?:^|[\s\"'=])(?:[a-z]:[\\/]|\\\\|/)[^\s\"'<>]*")


class ContactToolError(ValueError):
    """A safe, user-facing validation or local-tool error."""


def motion_home() -> Path:
    """The folder with the locally installed motion tools: ``BUILDBIBLE_MOTION_HOME``, or ``motion_home`` in
    ``settings.json`` of the state folder, or ``motion-lab`` beside it. A worker started with ``-I`` gets the
    variable from its parent, so only the parent reads the settings."""
    setting = os.environ.get("BUILDBIBLE_MOTION_HOME")
    if setting:
        return Path(setting)
    from buildbible.onboarding.machine_lock import state_dir
    state = state_dir()
    try:
        value = json.loads((state / "settings.json").read_text(encoding="utf-8")).get("motion_home")
    except (OSError, ValueError, AttributeError):
        value = None
    return Path(value) if isinstance(value, str) and value else state / "motion-lab"


def handhold_root() -> Path:
    return motion_home() / "handhold-3401ae6aff52"


def intent_root() -> Path:
    return motion_home() / "intent-retarget-4b01157aa5"


def foot_contact_package() -> Path:
    return motion_home() / "foot-contact-package-557476f5b8" / "foot-contact-blender.zip"


def _scratch() -> Path:
    """Temporary folders of a run live beside the tools, on the disk the owner chose for them."""
    folder = motion_home() / "jobs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def catalog() -> list[dict[str, Any]]:
    """Describe the three reviewed tools without exposing local install paths."""
    return [
        {
            "id": "handhold",
            "title": "Handhold",
            "state": "ready",
            "operation": "hold_bytes",
            "source_url": "https://github.com/Ozbrett/handhold",
            "license": "MIT",
            "pinned_commit": HANDHOLD_COMMIT,
            "inputs": [
                {"name": "hand_glb", "type": "glb2-bytes", "max_bytes": MAX_INPUT_BYTES},
                {"name": "object_glb", "type": "glb2-bytes", "max_bytes": MAX_INPUT_BYTES},
                {"name": "grip", "type": "list[float]", "items": 3, "range": [0, 1]},
            ],
            "output": {"type": "zip-bytes", "files": ["hold.glb", "hold.pose.json", "summary.json"]},
        },
        {
            "id": "intent-retarget",
            "title": "Intent Retarget",
            "state": "local_cli_ready",
            "operation": None,
            "source_url": "https://github.com/leacvikas0/intent-retarget",
            "license": "MIT",
            "pinned_commit": INTENT_COMMIT,
            "inputs": [
                {"name": "input", "type": "local-npz", "required_arrays": ["world", "names", "parents", "rest"], "allow_pickle": False},
                {"name": "intent", "type": "local-json"},
                {"name": "rig", "type": "local-json", "optional": True},
            ],
            "output": {"type": "local-directory", "files": ["solved_intent.npz", "intent_report.json"]},
            "local_command": "python -m buildbible.extensions.motion_studio.contact_tools intent --input FILE.npz --intent FILE.json --output OUT_DIR [--rig FILE.json]",
            "sample_operation": "intent_demo_bytes",
            "glb_export": "requires Blender 5.2+ and a separate bake step",
        },
        {
            "id": "blender-foot-contact",
            "title": "Blender Foot Contact",
            "state": "local_addon_archive_available" if foot_contact_package().is_file() else "source_only",
            "operation": None,
            "source_url": "https://github.com/ChrisJohnson89/blender-foot-contact/releases/latest/download/foot-contact-blender.zip",
            "repository_url": "https://github.com/ChrisJohnson89/blender-foot-contact",
            "license": "GPL-3.0-or-later",
            "pinned_commit": FOOT_CONTACT_COMMIT,
            "local_archive": str(foot_contact_package()),
            "local_archive_available": foot_contact_package().is_file(),
            "install_help": "Blender > Preferences > Add-ons > Install from Disk; select the local archive, then enable Foot Contact.",
            "inputs": [
                {"name": "scene", "type": "existing-blend-session", "description": "loaded scene and selected contact meshes"},
                {"name": "left_groups", "type": "list[str]"},
                {"name": "right_groups", "type": "list[str]"},
                {"name": "floor_z_m", "type": "float"},
                {"name": "contact_band_mm", "type": "float"},
            ],
            "output": {"type": "offline-report", "files": ["html", "csv"]},
        },
    ]


def intent_demo_bytes() -> bytes:
    """Run only Intent Retarget's built-in synthetic CLI demo and package its NPZs.

    The operation accepts no NPZ paths or bytes. The parent must call it through
    the shared machine-load queue. Every generated NPZ is then loaded with
    allow_pickle=False before returning it.
    """
    python, git = shutil.which("python"), shutil.which("git")
    if not python or not git or not (intent_root() / "intent_retarget" / "__main__.py").is_file():
        raise ContactToolError("local Intent Retarget demo is unavailable")
    revision = subprocess.run([git, "-C", str(intent_root()), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=False)
    if revision.returncode or revision.stdout.strip() != INTENT_COMMIT:
        raise ContactToolError("local Intent Retarget revision does not match the pinned commit")
    scratch = _scratch()
    with tempfile.TemporaryDirectory(prefix="bb-intent-", dir=scratch) as temp:
        out_dir = Path(temp) / "out"
        code = "import runpy,sys; root,out=sys.argv[1:]; sys.path.insert(0,root); sys.argv=['intent_retarget','demo','--output',out,'--overwrite']; runpy.run_module('intent_retarget',run_name='__main__')"
        env = os.environ.copy()
        env["TEMP"] = env["TMP"] = str(scratch)
        try:
            result = subprocess.run([python, "-I", "-X", "utf8", "-c", code, str(intent_root()), str(out_dir)], cwd=intent_root(), env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT_SECONDS, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ContactToolError("Intent Retarget demo exceeded its local time limit") from exc
        if result.returncode:
            raise ContactToolError("Intent Retarget demo could not finish")

        import numpy as np

        payloads: dict[str, bytes] = {}
        for name in ("intent_dance_solved.npz", "walk_zero_skate.npz", "ladder_climb_solved.npz"):
            path = out_dir / name
            if not path.is_file() or path.stat().st_size > MAX_OUTPUT_BYTES:
                raise ContactToolError("Intent Retarget demo output is missing or oversized")
            try:
                with np.load(path, allow_pickle=False) as arrays:
                    for key in arrays.files:
                        if arrays[key].dtype.hasobject:
                            raise ContactToolError("Intent Retarget generated an object array")
            except (ValueError, OSError) as exc:
                raise ContactToolError("Intent Retarget generated an invalid NPZ") from exc
            payloads[name] = path.read_bytes()
        try:
            raw_summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ContactToolError("Intent Retarget returned no readable summary") from exc
        safe_summary = {
            "schema": "intent-retarget-demo/1",
            "intent_retarget_commit": INTENT_COMMIT,
            "data_source": "built-in synthetic demo",
            "metrics": {key: raw_summary[key] for key in ("intent_retarget", "ground_locomotion", "ladder_climb", "hand_chirality_check") if key in raw_summary},
        }
        payloads["summary.json"] = json.dumps(safe_summary, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for name, data in payloads.items():
            bundle.writestr(name, data)
    result_bytes = archive.getvalue()
    if len(result_bytes) > MAX_OUTPUT_BYTES:
        raise ContactToolError("Intent Retarget ZIP exceeds the 64 MiB limit")
    return result_bytes


def _validate_local_npz(path: Path) -> None:
    import numpy as np

    if path.suffix.lower() != ".npz" or not path.is_file() or path.is_symlink() or path.stat().st_size > 256 * 1024 * 1024:
        raise ContactToolError("input must be a regular local NPZ file no larger than 256 MiB")
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if not members or len(members) > 256 or any(member.filename.startswith(("/", "\\")) or ".." in re.split(r"[\\/]", member.filename) or not member.filename.endswith(".npy") for member in members):
                raise ContactToolError("NPZ contains an unsafe archive member")
            if sum(member.file_size for member in members) > 512 * 1024 * 1024:
                raise ContactToolError("NPZ expands beyond the 512 MiB limit")
        with np.load(path, allow_pickle=False) as arrays:
            required = {"world", "names", "parents", "rest"}
            if not required.issubset(arrays.files):
                raise ContactToolError("NPZ must contain world, names, parents and rest arrays")
            for name in arrays.files:
                if arrays[name].dtype.hasobject:
                    raise ContactToolError("NPZ contains an object array")
    except ContactToolError:
        raise
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        raise ContactToolError("NPZ is invalid or requires pickle loading") from exc


def _validate_local_json(path: Path, *, label: str) -> None:
    if path.suffix.lower() != ".json" or not path.is_file() or path.is_symlink() or path.stat().st_size > 2 * 1024 * 1024:
        raise ContactToolError(f"{label} must be a regular local JSON file no larger than 2 MiB")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContactToolError(f"{label} is invalid JSON") from exc
    if not isinstance(value, dict):
        raise ContactToolError(f"{label} must contain a JSON object")


def intent_local_cli(argv: list[str] | None = None) -> int:
    """Run local Intent Retarget on user-selected files; never expose this to HTTP."""
    parser = argparse.ArgumentParser(prog="contact_tools intent")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--intent", required=True, type=Path)
    parser.add_argument("--rig", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--fps", type=float)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    _validate_local_npz(args.input)
    _validate_local_json(args.intent, label="intent")
    if args.rig is not None:
        _validate_local_json(args.rig, label="rig")
    if args.fps is not None and (not math.isfinite(args.fps) or not 1 <= args.fps <= 240):
        raise ContactToolError("fps must be from 1 to 240")
    output_dir = args.output.resolve()
    if output_dir.exists() and not args.overwrite:
        raise ContactToolError("output directory already exists; pass --overwrite only when it is yours")
    python, git = shutil.which("python"), shutil.which("git")
    if not python or not git or not (intent_root() / "intent_retarget" / "__main__.py").is_file():
        raise ContactToolError("local Intent Retarget is unavailable")
    # This CLI may be invoked outside Motion Studio's guarded worker, so own its
    # version probe and compute with the process-tree runner as well.
    from ...onboarding import jobs
    try:
        revision = jobs.run_program([git, "-C", str(intent_root()), "rev-parse", "HEAD"], cwd=intent_root(), timeout=10)
    except TimeoutError as exc:
        raise ContactToolError("local Intent Retarget revision probe timed out") from exc
    if revision.code or revision.output.strip() != INTENT_COMMIT:
        raise ContactToolError("local Intent Retarget revision does not match the pinned commit")

    command = ["intent", f"--input={args.input.resolve()}", f"--intent={args.intent.resolve()}", f"--output={output_dir}"]
    if args.rig is not None:
        command.append(f"--rig={args.rig.resolve()}")
    if args.fps is not None:
        command.extend(("--fps", format(args.fps, ".9g")))
    if args.overwrite:
        command.append("--overwrite")
    code = "import runpy,sys; root,*args=sys.argv[1:]; sys.path.insert(0,root); from intent_retarget.cli import main; raise SystemExit(main(args))"
    env = os.environ.copy()
    env["TEMP"] = env["TMP"] = str(_scratch())
    try:
        result = jobs.run_program([python, "-I", "-X", "utf8", "-c", code, str(intent_root()), *command],
                                  cwd=intent_root(), env=env, timeout=RUN_TIMEOUT_SECONDS)
    except TimeoutError as exc:
        raise ContactToolError("Intent Retarget exceeded its local time limit") from exc
    if result.output:
        print(result.output, end="")
    if result.code:
        raise ContactToolError("Intent Retarget failed; check the local NPZ/JSON inputs")
    _validate_local_npz(output_dir / "solved_intent.npz")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(argv if argv is not None else __import__("sys").argv[1:])
    if args and args[0] == "intent":
        return intent_local_cli(args[1:])
    raise SystemExit("usage: python -m buildbible.extensions.motion_studio.contact_tools intent --input FILE.npz --intent FILE.json --output OUT.npz [--rig FILE.json]")


if __name__ == "__main__":
    raise SystemExit(main())


def _walk_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str):
                yield key
            yield from _walk_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_strings(child)


def _walk_uri_values(value: Any):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "uri":
                yield child
            yield from _walk_uri_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_uri_values(child)


def _validate_glb(data: bytes, *, label: str = "GLB") -> dict[str, Any]:
    """Read and validate a GLB 2 container without extracting its payload."""
    if not isinstance(data, bytes):
        raise ContactToolError(f"{label} must be bytes")
    if not data or (len(data) > MAX_INPUT_BYTES and label != "output GLB"):
        raise ContactToolError(f"{label} is empty or exceeds 6 MiB")
    if len(data) < 20:
        raise ContactToolError(f"{label} is not a complete GLB 2 file")
    magic, version, declared = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2 or declared != len(data):
        raise ContactToolError(f"{label} has an invalid GLB 2 header")

    offset = 12
    json_doc: dict[str, Any] | None = None
    while offset < len(data):
        if offset + 8 > len(data):
            raise ContactToolError(f"{label} has a truncated chunk header")
        size, chunk_type = struct.unpack_from("<II", data, offset)
        offset += 8
        end = offset + size
        if end > len(data):
            raise ContactToolError(f"{label} has a truncated chunk")
        if json_doc is None:
            if chunk_type != _JSON_CHUNK:
                raise ContactToolError(f"{label} must begin with a JSON chunk")
            try:
                parsed = json.loads(data[offset:end].decode("utf-8").rstrip(" \t\r\n\0"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ContactToolError(f"{label} contains invalid JSON") from exc
            if not isinstance(parsed, dict) or not isinstance(parsed.get("asset"), dict):
                raise ContactToolError(f"{label} has no glTF asset header")
            if parsed["asset"].get("version") != "2.0":
                raise ContactToolError(f"{label} must use glTF 2.0")
            json_doc = parsed
        offset = end
    if offset != len(data) or json_doc is None:
        raise ContactToolError(f"{label} has invalid chunk boundaries")

    for node in _walk_strings(json_doc):
        if _URI_SCHEME.search(node) or _ABSOLUTE_PATH.search(node):
            raise ContactToolError(f"{label} contains a URL or absolute path")
        if any(part == ".." for part in re.split(r"[\\/]", node)):
            raise ContactToolError(f"{label} contains a parent path segment")
    for item in _walk_uri_values(json_doc):
        if not isinstance(item, str) or not item.lower().startswith("data:"):
            raise ContactToolError(f"{label} refers to external content")
    return json_doc


def _validate_grip(grip: list[float]) -> tuple[float, float, float]:
    if not isinstance(grip, list) or len(grip) != 3:
        raise ContactToolError("grip must contain exactly three fractions")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in grip):
        raise ContactToolError("grip fractions must be finite numbers from 0 to 1")
    return tuple(float(v) for v in grip)


def _pinned_install() -> str:
    node, git = shutil.which("node"), shutil.which("git")
    if not node or not git or not (handhold_root() / "node_modules").is_dir():
        raise ContactToolError("local Handhold is not installed")
    if not (handhold_root() / "scripts" / "handhold.mjs").is_file():
        raise ContactToolError("local Handhold entry point is missing")
    result = subprocess.run([git, "-C", str(handhold_root()), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=False)
    if result.returncode or result.stdout.strip() != HANDHOLD_COMMIT:
        raise ContactToolError("local Handhold revision does not match the pinned commit")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10, check=False)
    match = re.search(r"v(\d+)\.(\d+)\.(\d+)", version.stdout)
    if version.returncode or not match or tuple(map(int, match.groups())) < (22, 12, 0):
        raise ContactToolError("local Handhold needs Node.js 22.12 or newer")
    return node


def _safe_artifact(summary: dict[str, Any], key: str, suffix: str, output_dir: Path) -> bytes:
    value = summary.get("exports", {}).get(key)
    if not isinstance(value, str):
        raise ContactToolError("Handhold did not produce the required files")
    name = value.replace("/", "\\").rsplit("\\", 1)[-1]
    if not name or name in {".", ".."} or ":" in name or not name.lower().endswith(suffix):
        raise ContactToolError("Handhold returned an invalid artifact name")
    path = (output_dir / name).resolve()
    if path.parent != output_dir.resolve() or not path.is_file() or path.is_symlink():
        raise ContactToolError("Handhold artifact is missing or outside its output folder")
    if path.stat().st_size > MAX_OUTPUT_BYTES:
        raise ContactToolError("Handhold output exceeds the 64 MiB limit")
    return path.read_bytes()


def _safe_summary(raw: dict[str, Any], grip: tuple[float, float, float]) -> bytes:
    allowed_grip_fields = ("holds", "squeeze", "robust", "fingers", "thumb", "palm", "segments", "at")
    grips = []
    for item in raw.get("grips", []):
        if not isinstance(item, dict):
            continue
        safe = {key: item[key] for key in allowed_grip_fields if key in item}
        if isinstance(safe.get("at"), dict):
            safe["at"] = {key: value for key, value in safe["at"].items() if key in {"theta", "pitch", "roll", "anchorU", "anchorS", "standoff"} and isinstance(value, (int, float)) and math.isfinite(value)}
        grips.append(safe)
    animations = []
    for item in raw.get("animations", []):
        if isinstance(item, dict):
            animations.append({key: item[key] for key in ("name", "seconds", "channels") if key in item and isinstance(item[key], (str, int, float))})
    sanitized = {
        "schema": "handhold-result/1",
        "handhold_commit": HANDHOLD_COMMIT,
        "holds": raw.get("holds") is True,
        "grip": list(grip),
        "grips": grips,
        "animations": animations,
        "artifacts": ["hold.glb", "hold.pose.json"],
    }
    return json.dumps(sanitized, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def hold_bytes(hand_glb: bytes, object_glb: bytes, grip: list[float]) -> bytes:
    """Return a ZIP containing the held GLB, pose JSON and path-free summary."""
    _validate_glb(hand_glb, label="hand GLB")
    _validate_glb(object_glb, label="object GLB")
    fractions = _validate_grip(grip)
    node = _pinned_install()
    scratch = _scratch()
    with tempfile.TemporaryDirectory(prefix="bb-handhold-", dir=scratch) as temp:
        base = Path(temp)
        hand_path, object_path = base / "hand.glb", base / "object.glb"
        out_dir = base / "out"
        out_dir.mkdir()
        hand_path.write_bytes(hand_glb)
        object_path.write_bytes(object_glb)
        command = [
            node, str(handhold_root() / "scripts" / "handhold.mjs"),
            "--hand", str(hand_path), "--object", str(object_path),
            "--grip", ",".join(format(value, ".9g") for value in fractions),
            "--name", "hold", "--out", str(out_dir), "--unreviewed",
        ]
        env = os.environ.copy()
        env["TEMP"] = env["TMP"] = str(scratch)
        env["E2E_CHANNEL"] = "msedge"
        env.pop("NODE_OPTIONS", None)
        env.pop("NODE_PATH", None)
        try:
            result = subprocess.run(command, cwd=handhold_root(), env=env, capture_output=True, text=True, timeout=RUN_TIMEOUT_SECONDS, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ContactToolError("Handhold exceeded its local time limit") from exc
        if result.returncode:
            raise ContactToolError("Handhold could not produce a stable grip")
        try:
            raw_summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ContactToolError("Handhold returned no readable result summary") from exc
        if not isinstance(raw_summary, dict) or raw_summary.get("holds") is not True or raw_summary.get("problems"):
            raise ContactToolError("Handhold did not confirm a stable grip")
        output_glb = _safe_artifact(raw_summary, "glb", ".glb", out_dir)
        pose = _safe_artifact(raw_summary, "pose", ".pose.json", out_dir)
        _validate_glb(output_glb, label="output GLB")
        try:
            pose_doc = json.loads(pose.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ContactToolError("Handhold returned invalid pose JSON") from exc
        if not isinstance(pose_doc, dict) or any(_URI_SCHEME.search(s) or _ABSOLUTE_PATH.search(s) or any(part == ".." for part in re.split(r"[\\/]", s)) for s in _walk_strings(pose_doc)):
            raise ContactToolError("Handhold pose contains an external path or URL")
        safe_summary = _safe_summary(raw_summary, fractions)

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        bundle.writestr("hold.glb", output_glb)
        bundle.writestr("hold.pose.json", pose)
        bundle.writestr("summary.json", safe_summary)
    result_bytes = archive.getvalue()
    if len(result_bytes) > MAX_OUTPUT_BYTES:
        raise ContactToolError("Handhold ZIP exceeds the 64 MiB limit")
    return result_bytes
