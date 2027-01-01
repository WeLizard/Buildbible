"""Executors of the Motion Studio engines (V-85 stage 2, docs/plan/PIPELINES.md).

Two kinds of engine make a skeletal clip for the slots ``video-to-motion`` and ``text-to-motion``:

* ``motion-command`` runs an outside motion-capture program by the argument template of its engine file (or by
  several templates in ``steps``: reconstruct, then export) and then finishes the clip the same way for every
  program: conversion to GLB, auto-loop, motion checks, a contact sheet. A new capture program is one more
  engine file.
* ``motion-adapter`` is for a model whose own output Motion Studio converts in code (``body.adapter``): the
  conversion lives in ``worker.py`` under the worker Python, the engine file holds the settings and checks.

Like the rest of Motion Studio this module imports no numerical package: heavy work runs in ``worker.py``.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from ...onboarding import engines, jobs
from . import ajian, clip_convert, providers

ADAPTER = "motion-adapter"
COMMAND = "motion-command"
ADAPTERS = ("gemx", "kimodo", "kimodo-full", "ajian-motion", "gait-motion")  # what worker.py can convert
OUTPUTS = {"motion_glb": "motion.glb", "sheet_png": "sheet.png", "checks_json": "checks.json"}
MORE = {"ajian-motion": ajian.ARTIFACTS, "gait-motion": {"recipe_json": "recipe.json"}}  # what an adapter leaves besides
_PLACE = re.compile(r"\{\{([a-z][a-z0-9_.]{0,60})\}\}")
_RESULT = re.compile(r"^[\w.-]{1,80}\.(?:glb|fbx|bvh)$")
_PING_TIMEOUT_S = 0.4
HERE = Path(__file__).resolve().parent  # programs of Motion Studio itself that run in another Python lie here

RunWorker = Callable[..., None]  # run_worker(subcommand, args, timeout=...)


def ping(url: str, timeout: float = _PING_TIMEOUT_S) -> Tuple[bool, str]:
    """Whether a web service answers (a ComfyUI root answers on /system_stats)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False, "некорректный URL"
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return False, "нужен адрес http:// или https://"
    probe = url if (parts.path and parts.path != "/") else url.rstrip("/") + "/system_stats"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(probe, method="GET"), timeout=timeout) as resp:
            return 200 <= resp.status < 400, f"HTTP {resp.status}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, str(exc)


def _python_problem(engine: engines.Engine, state: Optional[Path]) -> Optional[str]:
    needs = engine.body.get("needs") or []
    if not needs:
        return None
    info = providers.probe_python(state)
    if not info["ok"]:
        return info["detail"]
    lost = [name for name in needs if not info.get(name)]
    if lost:
        return ("в Python для Motion Studio нет " + ", ".join("Pillow" if n == "PIL" else n for n in lost)
                + " (buildbible runtime set motion-python python=…)")
    return None


def kimodo_tokenizer(settings: Dict[str, Any]) -> Optional[Path]:
    """Kimodo reads tokenizer.gguf that lies next to its text encoder or its motion model."""
    text = Path(str(settings.get("text") or ""))
    motion = Path(str(settings.get("motion") or ""))
    candidates = [text.parent / "tokenizer.gguf"] if settings.get("text") else []
    if settings.get("motion"):
        if motion.is_dir():
            candidates.append(motion / "tokenizer.gguf")
        candidates.append(motion.parent / "tokenizer.gguf")
    return next((c for c in candidates if c.is_file()), None)


def _fill(token: str, known: Dict[str, str], where: str) -> str:
    def put(match: "re.Match[str]") -> str:
        name = match.group(1)
        if name not in known:
            raise ValueError(f"{where}: в шаблоне неизвестное место {{{{{name}}}}}")
        return known[name]
    return _PLACE.sub(put, token)


def _steps(engine: engines.Engine) -> List[Dict[str, Any]]:
    """Runs of the program in order: ``steps`` of the engine file, or its single ``argv``."""
    return engine.body.get("steps") or [engine.body]


def work_dir(out: Path) -> Path:
    """Where a program may keep its own project between the steps; deleted when the take is ready."""
    return out / "_work"


def _known(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
           out: Path, state: Optional[Path] = None) -> Dict[str, str]:
    """What the places of a template mean. ``words`` of the engine file say how the program calls a field's value."""
    known: Dict[str, str] = {"out": str(out), "work": str(work_dir(out)), "here": str(HERE),
                             "cache": str(state / "cache" / "motion-studio") if state is not None else ""}
    known.update({k: "" if v is None else str(v) for k, v in params.items()})
    for field, words in (engine.body.get("words") or {}).items():
        known[field] = str(words.get(known.get(field, ""), known.get(field, "")))
    if params.get("seconds"):
        known["clip_end_s"] = f"{float(params.get('clip_start_s') or 0) + float(params['seconds']):g}"
    known.update({k: str(v) for k, v in inputs.items()})
    known.update({f"runtime.{k}": str(v) for k, v in engines.merged_settings(engine, settings).items()})
    return known


def command_lines(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
                  out: Path, python: List[str], state: Optional[Path] = None) -> List[List[str]]:
    """The program's arguments for every step from the engine's templates. ``{{runtime.<setting>}}``,
    ``{{<input>}}``, ``{{<field>}}``, ``{{clip_end_s}}``, ``{{out}}``, ``{{work}}``, ``{{here}}`` (the folder of Motion
    Studio) and ``{{cache}}`` (what a program may remember between takes) are filled in; a group of ``optional_args``
    is left out while a value it names is empty. A ``.py`` program runs under the worker Python."""
    where = engine.source or engine.id
    known = _known(engine, settings, inputs, params, out, state)
    lines = []
    for step in _steps(engine):
        argv = [_fill(str(t), known, where) for t in step["argv"]]
        for group in step.get("optional_args") or []:
            names = [m.group(1) for t in group for m in _PLACE.finditer(str(t))]
            if all(known.get(n) for n in names):
                argv.extend(_fill(str(t), known, where) for t in group)
        lines.append([*python, *argv] if argv[0].lower().endswith(".py") else argv)
    return lines


def _places(engine: engines.Engine) -> List[str]:
    tokens = [str(engine.body.get("cwd") or "")]
    for step in _steps(engine):
        tokens += [*(step.get("argv") or []), *(t for g in step.get("optional_args") or [] for t in g)]
    return [m.group(1) for t in tokens for m in _PLACE.finditer(str(t))]


def uses(engine: engines.Engine) -> List[str]:
    """The slot fields the engine reads, so the form shows only those: a program's are the places of its
    template, a model's are listed in ``body.uses``."""
    if engine.executor == COMMAND:
        slot = engines.SLOTS.get(engine.slot)
        fields = set(slot.params) if slot else set()
        used = set(_places(engine))
        if "clip_end_s" in used:
            used |= {"clip_start_s", "seconds"}
        return sorted(used & fields)
    return [str(n) for n in engine.body.get("uses") or []]


def _template_problem(engine: engines.Engine) -> Optional[str]:
    body = engine.body
    for step in _steps(engine):
        argv = step.get("argv") if isinstance(step, dict) else None
        if not isinstance(argv, list) or not argv or not all(isinstance(t, str) for t in argv):
            return "в файле движка нет шаблона argv"
        groups = step.get("optional_args") or []
        if not isinstance(groups, list) or not all(isinstance(g, list) and all(isinstance(t, str) for t in g)
                                                   for g in groups):
            return "optional_args — список групп строк"
    if not _RESULT.match(str(body.get("result") or "motion.glb")):
        return "result — имя файла .glb, .fbx или .bvh в папке результата"
    # a misspelt place shows here, before a run, not as a failed job
    slot = engines.SLOTS.get(engine.slot)
    known = {"out", "work", "here", "cache", "clip_end_s", *(f"runtime.{f['key']}" for f in engine.fields),
             *(f"runtime.{k}" for k in body.get("defaults") or {})}
    if slot:
        known |= set(slot.inputs) | set(slot.optional) | set(slot.params)
    unknown = sorted({name for name in _places(engine) if name not in known})
    if unknown:
        return "в шаблоне неизвестные места: " + ", ".join("{{" + n + "}}" for n in unknown)
    return None


def _finish_args(out: Path, clip: Path, params: Dict[str, Any], engine: engines.Engine) -> List[str]:
    # name=value: a value that starts with "-" must not read as an option
    args = ["--out-dir", str(out), "--clip", str(clip), "--engine", engine.id,
            f"--slot={params.get('slot') or ''}",
            f"--loop-min={params.get('loop_min_s', 0.8)}", f"--loop-max={params.get('loop_max_s', 4.0)}"]
    if params.get("auto_loop"):
        args.append("--auto-loop")
    if engine.slot == "video-to-motion":
        args.append(f"--video-start={float(params.get('clip_start_s') or 0)}")
    return args


def _outputs(out: Path, engine: engines.Engine) -> Dict[str, Path]:
    found = {name: out / file for name, file in {**OUTPUTS, **MORE.get(str(engine.body.get("adapter")), {})}.items()}
    lost = [p.name for p in found.values() if not p.is_file()]
    if lost:
        raise ValueError(f"{engine.title} не оставил {', '.join(lost)}")
    return found


def _heard(title: str, start: float, share: float) -> Callable[[str], None]:
    """Progress a program tells by itself: a line ``{"progress": 0…1, "say": "…"}`` moves the bar inside its step."""
    def on_line(line: str) -> None:
        if '"progress"' not in line[:200]:
            return
        told = json.loads(line)
        done = told.get("progress") if isinstance(told, dict) else None
        if isinstance(done, (int, float)) and not isinstance(done, bool):
            jobs.report_progress(start + share * min(1.0, max(0.0, float(done))), f"{title}: {str(told.get('say') or 'идёт')[:160]}")
    return on_line


def _complaint(result: jobs.ProgramResult) -> str:
    """What the program itself said went wrong: the ``error`` of a JSON last line, else its last line."""
    said = [ln.strip() for ln in (result.output or "").splitlines() if ln.strip()]
    try:
        told = json.loads(said[-1]) if said else None
    except ValueError:
        told = None
    if isinstance(told, dict) and told.get("error"):
        return str(told["error"])[:400]
    tail = [ln.strip() for ln in (result.errors or "").splitlines() if ln.strip()] or said
    return tail[-1][:400] if tail else str(result.code)


OFFLINE = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "PYTHONUTF8": "1"}


def ask(python: str, program: str, request: Dict[str, Any], engine: engines.Engine, env: Dict[str, str], start: float, share: float) -> Dict[str, Any]:
    """One run of a program of Motion Studio in the engine's own Python; its last line is what it has to tell."""
    path = Path(request["work"]) / "engine.json"
    path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    result = jobs.run_program([python, "-u", "-B", str(HERE / program), str(path)], cwd=Path(request["work"]), env={**os.environ, **OFFLINE, **env},
                              timeout=float(engine.body.get("timeout") or 1800), on_line=_heard(engine.title, start, share))
    if result.code != 0:
        raise ValueError(f"{engine.title}: {_complaint(result)}")
    said = [line for line in (result.output or "").splitlines() if line.strip().startswith("{")]
    return json.loads(said[-1]) if said else {}


def _check_inputs(params: Dict[str, Any]) -> None:
    if params.get("auto_loop") and float(params.get("loop_max_s", 4.0)) < float(params.get("loop_min_s", 0.8)):
        raise ValueError("Максимальная длина цикла не может быть меньше минимальной")


def executors(run_worker: RunWorker, state: Callable[[], Optional[Path]]) -> List[engines.Executor]:
    """Both executors; ``run_worker`` runs a subcommand of worker.py under the worker Python with progress."""

    def adapter_problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
        if engine.body.get("adapter") not in ADAPTERS:
            return f"адаптер {engine.body.get('adapter')!r} не знаком Motion Studio (есть: {', '.join(ADAPTERS)})"
        found = engines.check_settings(engine, settings) or _python_problem(engine, state())
        if found:
            return found
        if engine.body["adapter"] == "ajian-motion":
            return ajian.problem(engines.merged_settings(engine, settings))
        if engine.body["adapter"] == "kimodo" and kimodo_tokenizer(engines.merged_settings(engine, settings)) is None:
            return "не найден tokenizer.gguf рядом с text или motion"
        return None

    def adapter_run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path],
                    params: Dict[str, Any], out: Path) -> Dict[str, Path]:
        _check_inputs(params)
        merged = engines.merged_settings(engine, settings)
        if engine.body["adapter"] == "ajian-motion":
            ajian.parse(params.get("recipe_json"))
        if engine.body["adapter"] == "kimodo":
            merged["tokenizer"] = str(kimodo_tokenizer(merged))
        work = work_dir(out)
        work.mkdir(parents=True, exist_ok=True)
        try:
            request = work / "request.json"
            request.write_text(json.dumps({
                "adapter": engine.body["adapter"], "engine": engine.id, "settings": merged, "body": engine.body,
                "inputs": {k: str(v) for k, v in inputs.items()}, "params": params,
            }, ensure_ascii=False), encoding="utf-8")
            jobs.report_progress(0.02, f"{engine.title}: запуск")
            run_worker("engine", ["--out-dir", str(out), "--request", str(request)],
                       timeout=int(engine.body.get("timeout") or 3600))
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return _outputs(out, engine)

    def command_problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
        found = _template_problem(engine) or engines.check_settings(engine, settings)
        if found:
            return found
        service = engine.body.get("service")
        if service:
            alive, why = ping(str(engines.merged_settings(engine, settings).get(service) or ""))
            if not alive:
                return f"{service} не отвечает ({why}): запустите сервис"
        if Path(str(engine.body.get("result") or "")).suffix in clip_convert.CONVERTED \
                and providers.resolve_blender(state()) is None:
            return clip_convert.NEEDS_BLENDER
        return _python_problem(engine, state())

    def command_run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path],
                    params: Dict[str, Any], out: Path) -> Dict[str, Path]:
        _check_inputs(params)
        lines = command_lines(engine, settings, inputs, params, out, providers.python_cmd(state()), state())
        cwd = Path(_fill(str(engine.body.get("cwd") or "{{out}}"), _known(engine, settings, inputs, params, out),
                         engine.source or engine.id))
        work = work_dir(out)
        work.mkdir(parents=True, exist_ok=True)
        try:
            for number, (step, argv) in enumerate(zip(_steps(engine), lines)):
                start = 0.1 + 0.7 * number / len(lines)
                jobs.report_progress(start, f"{engine.title}: {step.get('title') or 'запуск программы'}")
                result = jobs.run_program(argv, cwd=cwd, timeout=float(engine.body.get("timeout") or 3600),
                                          on_line=_heard(engine.title, start, 0.7 / len(lines)))
                if result.code != 0:
                    raise ValueError(f"{engine.title} завершился с ошибкой: {_complaint(result)}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
        clip = out / str(engine.body.get("result") or "motion.glb")
        if not clip.is_file():
            raise ValueError(f"{engine.title} не оставил {clip.name}")
        jobs.report_progress(0.85, "Проверка движения и лист кадров")
        run_worker("finish", _finish_args(out, clip, params, engine), timeout=1800)
        if clip.name != OUTPUTS["motion_glb"]:
            clip.unlink(missing_ok=True)
        return _outputs(out, engine)

    return [engines.Executor(ADAPTER, adapter_run, adapter_problem),
            engines.Executor(COMMAND, command_run, command_problem)]
