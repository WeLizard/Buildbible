"""Runtime discovery, provider capability probing and status matrix for Motion Studio.

This module uses only the Python standard library plus ``buildbible.onboarding.services``
and ``buildbible.onboarding.programs`` — it never imports ``numpy``, ``scipy`` or ``PIL``
so Studio startup stays lightweight.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ...onboarding import programs, services
from . import atlas, checks, clip_library, presets, toolbox, translator

# pipelines of the Motion Studio pack (motion_studio/pack/pipelines)
MOTION_PIPELINES = ("text-video-motion",)
# frames a second of the engines that make a stretch anew, and the frames around it they cannot do without (piece_make.mjs)
PIECE_FPS, PIECE_ROOM = 30, 9

BLENDER_PROGRAM = {
    "id": "blender",
    "kind": "program",
    "find": {
        "commands": ["blender"],
        "paths": {
            "windows": [
                "%ProgramFiles%/Blender Foundation/Blender*/blender.exe",
                "%ProgramFiles(x86)%/Steam/steamapps/common/Blender/blender.exe",
                "?:/SteamLibrary/steamapps/common/Blender/blender.exe",
            ],
            "darwin": ["/Applications/Blender.app/Contents/MacOS/Blender"],
            "linux": ["/usr/bin/blender", "/usr/local/bin/blender"],
        },
    },
}

_PROBE_CACHE: Dict[Tuple[str, ...], Tuple[float, Dict[str, Any]]] = {}
_PROBE_TTL_S = 30.0


def runtimes_of(state_dir: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    if state_dir is None:
        return {}
    try:
        return services.runtimes(Path(state_dir))
    except ValueError:
        return {}


def _cfg_str(
    runtimes: Dict[str, Dict[str, Any]],
    runtime_name: str,
    field: str,
    env_var: Optional[str] = None,
) -> Optional[str]:
    if env_var:
        env_val = os.environ.get(env_var, "").strip()
        if env_val:
            return env_val
    rt = runtimes.get(runtime_name) or {}
    val = rt.get(field)
    if isinstance(val, str) and val.strip():
        return val.strip()
    return None


def _python(state_dir: Optional[Path]) -> Tuple[List[str], str]:
    """The Python that executes ``worker.py`` and where it comes from: the one named by the person, else the system's when it can do
    the work, else the Studio's own. A system Python without the libraries used to be taken before the Studio's, which has them."""
    named = _cfg_str(runtimes_of(state_dir), "motion-python", "python", "BB_MOTION_PYTHON")
    if named:
        return [named], "env:BB_MOTION_PYTHON" if os.environ.get("BB_MOTION_PYTHON", "").strip() else "runtime:motion-python"
    launcher = shutil.which("py")
    if launcher:
        found = _probe([launcher, "-3"])
        if found["numpy"] and found["PIL"]:
            return [launcher, "-3"], "system:py-3"
    return [sys.executable], "studio:sys.executable"


def python_cmd(state_dir: Optional[Path] = None) -> List[str]:
    """Select the Python command used to execute ``worker.py``."""
    return _python(state_dir)[0]


def probe_python(state_dir: Optional[Path] = None, *, force: bool = False) -> Dict[str, Any]:
    """Probe the configured worker Python for ``numpy``, ``scipy`` and ``PIL`` (cached)."""
    cmd, source = _python(state_dir)
    exe_cand = Path(cmd[0])
    if source in ("env:BB_MOTION_PYTHON", "runtime:motion-python"):
        if not exe_cand.is_file():
            return {
                "command": cmd,
                "source": source,
                "ok": False,
                "numpy": False,
                "scipy": False,
                "PIL": False,
                "detail": f"Указанный Python не найден: {exe_cand}",
            }

    return dict(_probe(cmd, force=force), source=source)


def _probe(cmd: List[str], *, force: bool = False) -> Dict[str, Any]:
    """What this Python has (cached)."""
    cache_key = tuple(cmd)
    now = time.monotonic()
    cached = _PROBE_CACHE.get(cache_key)
    if not force and cached and (now - cached[0]) < _PROBE_TTL_S:
        return dict(cached[1])

    script = (
        "import importlib.util as u, json; "
        "print(json.dumps({k: bool(u.find_spec(k)) for k in ('numpy', 'scipy', 'PIL')}))"
    )
    kwargs: Dict[str, Any] = {
        # A probe must not inherit the MCP stdio pipe held by the client reader on Windows.
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "text": True,
        "timeout": 5.0,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run([*cmd, "-c", script], **kwargs)
        if proc.returncode != 0:
            raise ValueError((proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[:200])
        caps = json.loads(proc.stdout.strip().splitlines()[-1])
        info = {
            "command": cmd,
            "ok": True,
            "numpy": bool(caps.get("numpy")),
            "scipy": bool(caps.get("scipy")),
            "PIL": bool(caps.get("PIL")),
            "detail": "Python готов",
        }
    except Exception as exc:
        info = {
            "command": cmd,
            "ok": False,
            "numpy": False,
            "scipy": False,
            "PIL": False,
            "detail": f"Не удалось проверить Python: {exc}",
        }

    _PROBE_CACHE[cache_key] = (now, info)
    return dict(info)


def _skintokens_entry(
    state_dir: Optional[Path],
    py_info: Dict[str, Any],
) -> Dict[str, Any]:
    provider_id, title = "skintokens", "SkinTokens (авто-риг)"
    rts = runtimes_of(state_dir)
    bin_raw = _cfg_str(rts, "skintokens", "bin", "BB_SKINTOKENS_BIN")
    model_raw = _cfg_str(rts, "skintokens", "model", "BB_SKINTOKENS_MODEL")
    fields = ["bin", "model"]
    configured = {"bin": bin_raw, "model": model_raw}
    missing = [k for k, v in configured.items() if not v]
    hint = "buildbible runtime set skintokens bin=<путь к skintokens-cli> model=<папка весов>"

    if not any(configured.values()):
        return {
            "id": provider_id,
            "title": title,
            "status": "not_configured",
            "ready": False,
            "runtime": "skintokens",
            "fields": fields,
            "missing": missing,
            "configured": configured,
            "detail": "Не указаны пути к SkinTokens",
            "hint": hint,
        }

    problems: List[str] = []
    if bin_raw and not Path(bin_raw).is_file():
        problems.append(f"не найден файл bin: {bin_raw}")
    if model_raw and not Path(model_raw).is_dir():
        problems.append(f"не найдена папка model: {model_raw}")

    if problems:
        return {
            "id": provider_id,
            "title": title,
            "status": "unavailable",
            "ready": False,
            "runtime": "skintokens",
            "fields": fields,
            "missing": missing,
            "configured": configured,
            "detail": "; ".join(problems),
            "hint": hint,
        }
    if missing:
        return {
            "id": provider_id,
            "title": title,
            "status": "not_configured",
            "ready": False,
            "runtime": "skintokens",
            "fields": fields,
            "missing": missing,
            "configured": configured,
            "detail": "Не заполнены поля: " + ", ".join(missing),
            "hint": hint,
        }
    if not py_info.get("numpy"):
        return {
            "id": provider_id,
            "title": title,
            "status": "unavailable",
            "ready": False,
            "runtime": "skintokens",
            "fields": fields,
            "missing": [],
            "configured": configured,
            "detail": "В настроенном Python для Motion Studio отсутствует numpy",
            "hint": "buildbible runtime set motion-python python=<путь к Python с numpy>",
        }
    return {
        "id": provider_id,
        "title": title,
        "status": "ready",
        "ready": True,
        "runtime": "skintokens",
        "fields": fields,
        "missing": [],
        "configured": configured,
        "detail": "Готов к работе",
        "hint": hint,
    }


def _clip_library_status(state_dir: Optional[Path]) -> Dict[str, Any]:
    rts = runtimes_of(state_dir)
    dir_raw = _cfg_str(rts, "clip-library", "dir", "BB_CLIP_LIBRARY_DIR")
    fields = ["dir"]
    configured = {"dir": dir_raw}
    hint = "buildbible runtime set clip-library dir=<папка с .glb клипами>"
    if not dir_raw:
        return {
            "id": "clip_library",
            "title": "Библиотека клипов (.glb)",
            "status": "not_configured",
            "state": "not_configured",
            "ready": False,
            "runtime": "clip-library",
            "runtime_key": "clip-library",
            "fields": fields,
            "missing": ["dir"],
            "configured": configured,
            "dir": None,
            "files": [],
            "detail": "Папка библиотеки клипов не настроена",
            "hint": hint,
        }
    lib_path = Path(dir_raw)
    if not lib_path.is_dir():
        return {
            "id": "clip_library",
            "title": "Библиотека клипов (.glb)",
            "status": "unavailable",
            "state": "unavailable",
            "ready": False,
            "runtime": "clip-library",
            "runtime_key": "clip-library",
            "fields": fields,
            "missing": [],
            "configured": configured,
            "dir": str(lib_path),
            "files": [],
            "detail": f"Папка библиотеки не найдена: {lib_path}",
            "hint": hint,
        }
    files = clip_library.list_library_files(lib_path)
    total_clips = sum(int(f.get("clip_count") or 0) for f in files)
    return {
        "id": "clip_library",
        "title": "Библиотека клипов (.glb)",
        "status": "ready",
        "state": "ready",
        "ready": True,
        "runtime": "clip-library",
        "runtime_key": "clip-library",
        "fields": fields,
        "missing": [],
        "configured": configured,
        "dir": str(lib_path),
        "files": files,
        "detail": f"Файлов GLB: {len(files)}, клипов: {total_clips}",
        "hint": hint,
    }


def _blender_entry(
    state_dir: Optional[Path],
    provider_id: str,
    title: str,
) -> Dict[str, Any]:
    rts = runtimes_of(state_dir)
    exe_raw = _cfg_str(rts, "blender", "exe", "BB_BLENDER_EXE") or _cfg_str(rts, "blender", "bin", None)
    detected = None
    if not exe_raw:
        try:
            detected = programs.find(BLENDER_PROGRAM)
        except Exception:
            detected = None
    exe_path = exe_raw or detected
    configured = {"exe": exe_path}
    hint = "buildbible runtime set blender exe=<путь к blender>"
    if not exe_path:
        return {
            "id": provider_id,
            "title": title,
            "status": "not_configured",
            "ready": False,
            "runtime": "blender",
            "fields": ["exe"],
            "missing": ["exe"],
            "configured": configured,
            "detail": "Blender не настроен и не найден в системе",
            "hint": hint,
        }
    if not Path(exe_path).is_file():
        return {
            "id": provider_id,
            "title": title,
            "status": "unavailable",
            "ready": False,
            "runtime": "blender",
            "fields": ["exe"],
            "missing": [],
            "configured": configured,
            "detail": f"Указанный файл Blender не найден: {exe_path}",
            "hint": hint,
        }
    exe_name = Path(exe_path).name
    return {
        "id": provider_id,
        "title": title,
        "status": "candidate",
        "ready": False,
        "runtime": "blender",
        "fields": ["exe"],
        "missing": [],
        "configured": configured,
        "detail": f"Blender найден ({exe_name}) — доступен для ручной доводки сцены",
        "hint": hint,
    }


_RUNTIME_FIELD_META: Dict[str, Dict[str, str]] = {
    "python": {"label": "Путь к Python (numpy, scipy, Pillow)", "placeholder": "python.exe"},
    "bin": {"label": "Исполняемый файл (CLI)", "placeholder": "<путь к программе>"},
    "model": {"label": "Модель / папка весов", "placeholder": "<путь к модели>"},
    "exe": {"label": "Исполняемый файл / скрипт", "placeholder": "<путь к файлу>"},
    "dir": {"label": "Папка библиотеки .glb клипов", "placeholder": "<путь к папке>"},
}


def _runtime_fields_meta(fields: List[str]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    for f in fields:
        meta = _RUNTIME_FIELD_META.get(f, {})
        out.append({"key": f, "label": meta.get("label", f), "placeholder": meta.get("placeholder", "")})
    return out


def _annotate_provider(entry: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(entry)
    out.setdefault("state", out.get("status", "unknown"))
    out.setdefault("runtime_key", out.get("runtime"))
    out.setdefault("runtime_fields", _runtime_fields_meta(list(out.get("fields") or [])))
    return out


def get_status(state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Build the full Motion Studio provider status and capabilities payload."""
    py_info = probe_python(state_dir)
    py_ready = bool(py_info["ok"] and py_info["numpy"] and py_info["PIL"])
    node = programs.find(checks.NODE)
    py_info = {
        **py_info,
        "ready": py_ready,
        "path": py_info["command"][0],
        "runtime_key": "motion-python",
        "runtime_fields": _runtime_fields_meta(["python"]),
    }

    sk_rig = _skintokens_entry(state_dir, py_info)
    clip_lib = _clip_library_status(state_dir)
    bl_rig = _blender_entry(state_dir, "blender_manual_rig", "Blender (ручная доводка рига)")
    tr_info = translator.probe_translator(state_dir)

    clip_lib_stage_entry = {k: v for k, v in clip_lib.items() if k != "files"}
    slots = _slots(state_dir)
    motion_pipelines = _pipelines(slots)

    stages = {
        "rig": [
            _annotate_provider(sk_rig),
            _annotate_provider({
                "id": "passthrough_rig",
                "title": "Готовый риг (Passthrough GLB)",
                "status": "ready",
                "ready": True,
                "runtime": None,
                "fields": [],
                "missing": [],
                "configured": {},
                "detail": "Проверка и приёмка модели со своим скелетом без запуска нейросети",
                "hint": "",
            }),
            _annotate_provider(bl_rig),
        ],
        "motion": [
            # a pipeline is a way to get a clip too: its steps stop at the owner's gates in step 3
            *[_annotate_provider({
                "id": f"pipeline:{item['id']}",
                "title": f"{item['title']} (с воротами)",
                "status": "unavailable" if item["problem"] else "ready",
                "ready": not item["problem"],
                "runtime": None,
                "fields": [],
                "missing": [],
                "configured": {},
                "detail": item["problem"] or item["about"],
                "hint": "",
                "pipeline": item["id"],
                "inputs": item["inputs"],  # an "image" input: step 3 offers the project's first frames
            }) for item in motion_pipelines],
            _annotate_provider(clip_lib_stage_entry),
            _annotate_provider({
                "id": "clip_import",
                "title": "Импорт готового клипа (.glb, .fbx, .bvh)",
                "status": "ready",
                "ready": True,
                "runtime": None,
                "fields": [],
                "missing": [],
                "configured": {},
                "detail": "Загрузка существующего клипа без генерации; FBX и BVH переводит Blender",
                "hint": "",
            }),
            *_engine_entries(slots, "video-to-motion"),
            *_engine_entries(slots, "text-to-motion"),
            *_engine_entries(slots, "procedural-motion"),
        ],
        "qa": [
            _annotate_provider({
                "id": "motion_checks",
                "title": "Проверка движения (пол, скольжение, рывки, шов)",
                "status": "ready" if (py_ready and node) else "unavailable",
                "ready": bool(py_ready and node),
                "runtime": "motion-python",
                "fields": ["python"],
                "missing": [] if py_info["ok"] else ["python"],
                "configured": {"python": py_info["command"][0], **({"node": str(node)} if node else {})},
                "detail": py_info["detail"] if not py_ready else "Готово" if node else checks.NEEDS_NODE,
                "hint": "buildbible runtime set motion-python python=<путь к Python с numpy и Pillow>",
            }),
        ],
        "export": [
            _annotate_provider({
                "id": "merged_glb",
                "title": "Единый GLB со всеми клипами",
                "status": "ready",
                "ready": True,
                "runtime": None,
                "fields": [],
                "missing": [],
                "configured": {},
                "detail": "Сборка одного GLB 2.0 со всеми анимациями пакета",
                "hint": "",
            }),
            _annotate_provider({
                "id": "clip_folder_pack",
                "title": "ZIP-пакет (character.glb + clips/ + manifest.json)",
                "status": "ready",
                "ready": True,
                "runtime": None,
                "fields": [],
                "missing": [],
                "configured": {},
                "detail": "Упаковка раздельных клипов и манифеста в ZIP-архив",
                "hint": "",
            }),
        ],
    }

    known = runtimes_of(state_dir)
    status = {
        "tool_id": "motion-studio",
        "python": py_info,
        "translator": tr_info,
        "clip_library": clip_lib,
        "stages": stages,
        "presets": presets.list_presets(),
        "runtimes": known,
        # chains of steps with the owner's gates that start here, with the engines of their slots (V-85)
        "pipelines": motion_pipelines,
        # what makes a stretch of a movement anew on the bench (V-128)
        "pieces": _pieces(slots),
        "atlas": atlas.status(known),
    }
    return {**status, "toolbox": toolbox.describe(status, slots, state_dir)}


def _slots(state_dir: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    from ...onboarding import engines

    return {s["id"]: s for s in engines.describe(state_dir)}


def _pieces(slots: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The engines that make a stretch of a movement anew. The bench chooses among them by what an engine moves (``kind``)
    and by how long a stretch it takes, so it says both before the owner presses the button."""
    from ...onboarding import engines
    found = []
    for engine in (slots.get("motion-piece") or {}).get("engines", []):
        body = engines.ENGINES[engine["id"]].body if engine["id"] in engines.ENGINES else {}
        takes = body.get("defaults") or {}
        found.append({**engine, "kind": body.get("kind"), "words": body.get("words", True), "whole": bool(body.get("whole")), "seconds": [takes.get("least", 0) / PIECE_FPS, (takes.get("most", 0) - PIECE_ROOM) / PIECE_FPS]})
    return found


def _engine_entries(slots: Dict[str, Dict[str, Any]], slot_id: str) -> List[Dict[str, Any]]:
    """The engines of a motion slot as ways to get a clip in step 3: each engine file is one more way."""
    slot = slots.get(slot_id)
    if not slot:
        return []
    from ...onboarding import engines
    from . import engine_exec  # it imports this module: a late import
    kind = "video" if "video" in slot["inputs"] else "text"
    found = []
    for engine in slot["engines"]:
        problem = engine["problem"]
        if problem is None:
            status = "ready"
        elif problem.startswith("не заданы"):
            status = "not_configured"
        elif "не отвечает" in problem:
            status = "needs_service"
        else:
            status = "unavailable"
        runtime = engine["runtime"]
        found.append(_annotate_provider({
            "id": f"engine:{engine['id']}",
            "title": engine["title"],
            "status": status,
            "ready": problem is None,
            "runtime": runtime,
            "fields": [f["key"] for f in engine["fields"]],
            "runtime_fields": engine["fields"],
            "missing": [],
            "configured": {},
            "detail": problem or engine["about"] or "Готов к работе",
            "hint": f"buildbible runtime set {runtime} …" if runtime else "",
            # how step 3 starts it: the slot operation with this engine; kind picks a video or a text form
            "operation": slot_id,
            "engine": engine["id"],
            "kind": kind,
            # the slot fields this engine reads: step 3 shows only those
            "uses": engine_exec.uses(engines.ENGINES[engine["id"]]) if engine["id"] in engines.ENGINES else [],
            # inputs of the slot the engine needs besides the form, e.g. the rigged character of step 1
            "inputs": list(engines.ENGINES[engine["id"]].body.get("inputs") or []) if engine["id"] in engines.ENGINES else [],
        }))
    return found


def _pipelines(slots: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    from ...onboarding import pipelines

    found = []
    for item in pipelines.listing():
        if item["id"] not in MOTION_PIPELINES:
            continue
        for step in item["steps"]:
            slot = slots.get(step["operation"])
            if slot:
                step["engines"] = slot["engines"]
        found.append(item)
    return found


def operation_problem(state_dir: Optional[Path]) -> Optional[str]:
    """Quick readiness check for Operation.problem()."""
    py_info = probe_python(state_dir)
    if not py_info["ok"]:
        return py_info["detail"]
    if not py_info["numpy"]:
        return "В Python для Motion Studio нет numpy — укажите runtime motion-python"
    return None


def resolve_skintokens(state_dir: Optional[Path]) -> Dict[str, Path]:
    py_info = probe_python(state_dir)
    entry = _skintokens_entry(state_dir, py_info)
    if entry["status"] != "ready":
        raise ValueError(f"SkinTokens не готов: {entry['detail']}. Настройка: {entry['hint']}")
    return {key: Path(entry["configured"][key]) for key in ("bin", "model")}


def resolve_clip_library(state_dir: Optional[Path]) -> Path:
    info = _clip_library_status(state_dir)
    if info["status"] != "ready" or not info.get("dir"):
        raise ValueError(f"Библиотека клипов не готова: {info['detail']}. Настройка: {info['hint']}")
    return Path(info["dir"])


def resolve_blender(state_dir: Optional[Path]) -> Optional[Path]:
    entry = _blender_entry(state_dir, "blender", "Blender")
    exe = entry["configured"].get("exe")
    return Path(exe) if exe and Path(exe).is_file() else None
