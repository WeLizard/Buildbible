"""Executor ``unimate``: a motion by text made right on the character's own rig (V-116, from the game Bible).

UniMate generates motion for an arbitrary skeleton, so it needs no retarget: the rig of step 1 goes in and
the same rig comes out with a new animation. One run is three programs, each checked before the next:

1. Blender (``unimate_blender.py check``) opens a copy of the character and exports its deform skeleton and
   ground with the UniMate-B3D add-on; a rig outside the model's joint range is refused here, before the GPU.
2. The UniMate Python runs the B3D worker through ``unimate_gate.py`` (cleanup with a damage gate). The model
   makes one window (60 frames) at a time; a longer step is several windows of the same description, each
   continuing the last, so the motion keeps its own speed.
3. Blender (``unimate_blender.py apply``) puts the motion on the rig as one Action and exports ``motion.glb``.

Then the clip is finished like every engine's: auto-loop, checks and the contact sheet (``worker.py finish``).
The engine's settings name the UniMate installation; the code holds no path of a product.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ...onboarding import engines, jobs
from . import engine_exec, translator

KIND = "unimate"
HERE = Path(__file__).resolve().parent
FAMILIES = {"human": "mixamo", "creature": "truebones", "other": "objaverse"}  # the checkpoint's statistics
AUTO = "auto"  # the body kind by the rig itself, see ``family_of``
FORWARD = ("auto", "-Y", "Y", "X", "-X")  # auto: by the feet
CLIP_MAX = 600  # frames of one description (the add-on's schedule)
OVERLAP = 10  # frames of context between descriptions
BLENDER_TIMEOUT_S = 900
_OFFLINE = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1"}  # nothing is written into the installation
_STAGES = (  # worker status lines -> progress of the job
    (re.compile(r"Loading text encoder"), .2, "UniMate: текстовый кодировщик"),
    (re.compile(r"Loading UniMate model"), .3, "UniMate: загрузка модели"),
    (re.compile(r"Generating (?:prompt|window) (\d+)/(\d+)"), None, ""),
    (re.compile(r"Checking self-collisions"), .7, "UniMate: проверка самопересечений и опоры"),
    (re.compile(r"Motion cleanup rejected"), .72, "UniMate: исправление отклонено, движение оставлено как есть"),
)


def _experiment(checkpoint: Path) -> Path:
    """The release folder: ``<experiment>/checkpoints/<checkpoint>.pt`` next to config.json and the statistics."""
    return checkpoint.parent.parent


def _weights(merged: Dict[str, Any]) -> Path:
    """The weights of this engine: ``weights`` of its data names the setting that holds them, so two releases of
    the model stand side by side as two engines of one installation."""
    return Path(str(merged[merged.get("weights") or "checkpoint"]))


def _model_config(checkpoint: Path) -> Dict[str, Any]:
    data = json.loads((_experiment(checkpoint) / "config.json").read_text(encoding="utf-8"))
    dataset = data.get("dataset") or {}
    return dict(min_joints=int(dataset.get("min_joints", 5)), max_joints=int(dataset.get("max_joints", 71)),
                window=int(dataset.get("max_motion_length", 60)))


def problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
    found = engines.check_settings(engine, settings)
    if found:
        return found
    merged = engines.merged_settings(engine, settings)
    try:
        engines.program_paths(engine, merged)
    except ValueError as exc:
        return str(exc)
    b3d = Path(str(merged["b3d"]))
    for part in ("backend/worker.py", "addon/unimate_motion/rig.py"):
        if not (b3d / part).is_file():
            return f"в папке UniMate-B3D нет {part}"
    experiment = _experiment(_weights(merged))
    for part in ("config.json", "dataset_stats.npy"):
        if not (experiment / part).is_file():
            return f"рядом с весами нет {part} (ожидается в {experiment})"
    if merged.get("family") not in (AUTO, *FAMILIES):
        return "family — одно из: " + ", ".join((AUTO, *FAMILIES))
    if merged.get("forward") not in FORWARD:
        return "forward — одно из: " + ", ".join(FORWARD)
    return None


def family_of(skeleton: Dict[str, Any]) -> str:
    """The body kind the model has statistics for, by the rig's own ground contacts: two feet is a human build
    (an animal walking upright moves like one), more is a creature; without feet nothing is assumed."""
    feet = len(skeleton.get("foot_profiles") or [])
    return "human" if feet == 2 else "creature" if feet > 2 else "other"


# Words that end like the verb of «the cat runs» and are none, and words after which a name is not a plain «small grey
# cat» any more: «a man with glasses walks», «the two friends dance», «the tail wags».
NOT_VERBS = frozenset("his its this these those us across towards besides perhaps less plus thus".split())
NOT_NAMES = frozenset("""with without in on of at by from to for into onto over off out up down forward backward around and or but as while who whose
which that his her its their my our your this these those the a an can could will would shall should may might must do two three four five six many several some all both tail hand arm leg head foot paw ear wing eye body torso""".split())
WHEN = frozenset("always sometimes then just now also still".split())


def _anyone(text: str) -> str:
    """A release trained on captions of one kind («An object runs forward.») follows only them: who moves is said
    by the rig, so the name of the character gives way. A phrase built otherwise stays as it is: a description less
    to the model's taste is better than one without its verb."""
    words = text.split(" ")
    if words[0].lower() not in ("a", "an", "the") or re.match(r"an object\b", text, re.I):
        return text
    for n, word in enumerate(words[1:6], 1):
        low = word.lower().rstrip(".,;:!")
        if n > 1 and (low == "is" or re.fullmatch(r"[a-z]{2,}(?<!s)s", low)) and low not in NOT_VERBS and low not in WHEN:
            how = [w for w in words[1:n] if w.lower() in WHEN or w.lower().endswith("ly")]  # «quickly turns» stays quick
            return " ".join(["An object", *how, *words[n:]]) if len(how) < n - 1 else text
        if low in NOT_NAMES or low in NOT_VERBS or not re.fullmatch(r"[\w-]+", word) or low.endswith("ing"):
            return text
    return text


def _text(value: str, translate: bool, state: Optional[Path]) -> str:
    text = " ".join(str(value or "").split())
    if translate and translator.has_cyrillic(text):
        jobs.report_progress(.03, "Перевод описания на английский")
        text = translator.translate_ru_en(text, state)
    if not text:
        raise ValueError("Опишите движение")
    return text


def _chunks(frames: int, first: bool, window: int) -> List[int]:
    """Lengths of the windows that make ``frames`` of one description at about the model's own speed: the
    first window of the run gives ``window`` new frames, each next one ``window - OVERLAP`` (the rest is
    context). The count whose total is closest to the request wins; the worker retimes the small difference."""
    def capacity(count: int) -> List[int]:
        return [window if first and i == 0 else window - OVERLAP for i in range(count)]

    best = min(range(1, CLIP_MAX // 2 + 1), key=lambda n: abs(math.log(frames / sum(capacity(n)))))
    caps = capacity(best)
    lengths = [max(2, round(frames * c / sum(caps))) for c in caps]
    lengths[-1] += frames - sum(lengths)
    if lengths[-1] < 2:
        raise ValueError("Шаг сцены слишком короткий")
    return lengths


def plan_clips(params: Dict[str, Any], fps: int, window: int, translate: Callable[[str], str]) -> Dict[str, Any]:
    """The worker's ``frames`` and ``clips`` from one description or a scene of steps. One short description is
    the model's own window; anything longer becomes consecutive clips, each step split into windows."""
    steps: List[Dict[str, Any]] = []
    raw = str(params.get("steps_json") or "").strip()
    if raw:
        try:
            items = json.loads(raw)
        except ValueError as exc:
            raise ValueError(f"Сцена из шагов — не JSON: {exc}") from None
        if not isinstance(items, list) or not items:
            raise ValueError("Сцена из шагов — непустой список шагов")
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Шаг сцены — {prompt, seconds}")
            steps.append(dict(prompt=item.get("prompt"), seconds=item.get("seconds")))
    else:
        steps.append(dict(prompt=params.get("prompt"), seconds=params.get("seconds", 4.0)))
    clips: List[Dict[str, Any]] = []
    prompts: List[str] = []
    start = 1
    for step in steps:
        try:
            seconds = float(step["seconds"])
        except (TypeError, ValueError):
            raise ValueError("У шага сцены нет длительности") from None
        frames = int(round(seconds * fps)) if math.isfinite(seconds) else 0
        if not 2 <= frames <= CLIP_MAX:
            raise ValueError(f"Шаг сцены — от {2 / fps:.2f} до {CLIP_MAX / fps:.0f} секунд")
        prompt = translate(str(step["prompt"] or ""))
        prompts.append(prompt)
        for length in _chunks(frames, not clips, window):
            clips.append(dict(start=start, end=start + length - 1, prompt=prompt, references=[]))
            start += length
    if len(clips) > 32:
        raise ValueError("Сцена слишком длинная для UniMate: не больше 32 окон модели")
    if len(clips) == 1 and clips[0]["end"] <= window:
        return dict(frames=clips[0]["end"], prompt=clips[0]["prompt"])
    return dict(frames=window, prompt=" / ".join(prompts), clips=clips)


def _blender(blender: str, request: Dict[str, Any], work: Path, name: str) -> Dict[str, Any]:
    path = work / f"{name}-request.json"
    report = work / f"{name}-report.json"
    request = dict(request, report=str(report))
    path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    argv = [blender, "-b", "--factory-startup", "--python-exit-code", "1",
            "--python", str(HERE / "unimate_blender.py"), "--", "--request", str(path)]
    result = jobs.run_program(argv, cwd=work, timeout=BLENDER_TIMEOUT_S)
    data = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else {}
    if data.get("state") != "completed":
        tail = (result.errors or result.output or "").strip().splitlines()
        why = data.get("reason") or (tail[-1][:400] if tail else f"код {result.code}")
        raise ValueError(f"Blender: {why}")
    return data


def _on_worker_line(line: str) -> None:
    for pattern, value, text in _STAGES:
        match = pattern.search(line)
        if not match:
            continue
        if value is None:  # one step of the scene
            index, total = int(match.group(1)), int(match.group(2))
            jobs.report_progress(.35 + .3 * (index - 1) / max(total, 1), f"UniMate: описание {index} из {total}")
        else:
            jobs.report_progress(value, text)
        return


def _gate_report(work: Path, motion: Path, python: str) -> Dict[str, Any]:
    """What the cleanup did, read from the motion file by the UniMate Python (this process has no numpy)."""
    code = ("import json,sys,numpy as n;d=n.load(sys.argv[1],allow_pickle=False);"
            "print(json.dumps(json.loads(str(d['collision_report_json']))))")
    result = jobs.run_program([python, "-c", code, str(motion)], cwd=work, timeout=120)
    try:
        report = json.loads((result.output or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {}
    keep = ("cleanup_applied", "reason", "frames_with_remaining_contacts", "max_penetration_before",
            "max_penetration_after", "safety")
    return {k: report[k] for k in keep if k in report}


def executor(run_worker: engine_exec.RunWorker, state: Callable[[], Optional[Path]]) -> engines.Executor:
    def run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
            out: Path) -> Dict[str, Path]:
        character = inputs.get("character")
        if not character:
            raise ValueError(f"{engine.title} делает движение на риге персонажа: сначала утвердите риг на шаге 1")
        engine_exec._check_inputs(params)
        merged = engines.merged_settings(engine, settings)
        blender = engines.program_paths(engine, merged)["blender"]
        checkpoint = _weights(merged)
        model = _model_config(checkpoint)
        fps = int(merged.get("fps") or 30)
        translate = bool(params.get("auto_translate", True))
        phrase = _anyone if merged.get("captions") == "object" else str
        plan = plan_clips(params, fps, model["window"], lambda text: phrase(_text(text, translate, state())))
        rig = dict(b3d=str(merged["b3d"]), forward=merged["forward"], tips=bool(merged.get("tips", True)),
                   normalize_axes=bool(merged.get("normalize_axes", True)))
        work = out / "_work"
        work.mkdir(parents=True, exist_ok=True)
        try:
            source = work / f"character{Path(character).suffix.lower()}"
            shutil.copy2(character, source)  # Blender opens a copy: the asset stays as it is
            jobs.report_progress(.05, "Blender: проверка рига")
            checked = _blender(blender, dict(rig, action="check", source=str(source),
                                             cleanup=bool(merged.get("cleanup", True)),
                                             limit=dict(min=model["min_joints"], max=model["max_joints"])),
                               work, "check")
            if not checked.get("compatible"):
                raise ValueError("; ".join(checked.get("warnings") or ["риг не подходит модели"]))
            jobs.check_cancelled()
            family = merged["family"] if merged["family"] != AUTO else family_of(checked["skeleton"])
            motion = work / "motion.npz"
            request = dict(schema=1, skeleton=checked["skeleton"], prompt=plan["prompt"],
                           experiment=str(_experiment(checkpoint)), checkpoint=str(checkpoint),
                           stats_family=FAMILIES[family], frames=plan["frames"], fps=fps,
                           seed=int(params.get("seed", 1)), guidance=float(merged.get("guidance", 3.0)),
                           motion_cleanup=bool(merged.get("cleanup", True)), ground=checked.get("ground"))
            if plan.get("clips"):
                request.update(clips=plan["clips"], overlap=OVERLAP,
                               transition_frames=int(params.get("transition_frames", 10)), pose_approach_frames=60)
            (work / "worker-request.json").write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
            status = work / "status.json"
            env = {**os.environ, **_OFFLINE, "HF_HOME": str(merged["hf_home"])}
            jobs.report_progress(.12, "UniMate: запуск модели")
            result = jobs.run_program(
                [str(merged["python"]), "-u", str(HERE / "unimate_gate.py"), "--b3d-root", str(merged["b3d"]),
                 "--request", str(work / "worker-request.json"), "--output", str(motion), "--status", str(status)],
                cwd=Path(str(merged["b3d"])), env=env, timeout=float(engine.body.get("timeout") or 3600),
                on_line=_on_worker_line)
            told = json.loads(status.read_text(encoding="utf-8")) if status.is_file() else {}
            if result.code != 0 or told.get("state") != "complete" or not motion.is_file():
                tail = (result.errors or result.output or "").strip().splitlines()
                why = told.get("message") or (tail[-1][:400] if tail else f"код {result.code}")
                raise ValueError(f"UniMate: {why}")
            gate = _gate_report(work, motion, str(merged["python"]))
            jobs.report_progress(.75, "Blender: движение на риг")
            applied = _blender(blender, dict(rig, action="apply", source=str(source), motion=str(motion),
                                             forward=checked["forward"],
                                             tips=checked.get("tips", rig["tips"]), left_out=checked.get("left_out") or [],
                                             signature=checked["skeleton"]["signature"], output=str(work)),
                               work, "apply")
            clip = out / engine_exec.OUTPUTS["motion_glb"]
            (work / "motion.glb").replace(clip)
            jobs.report_progress(.85, "Проверка движения и лист кадров")
            finish = engine_exec._finish_args(out, clip, params, engine)
            run_worker("finish", [*finish, f"--fps={fps}"], timeout=1800)
            # the checks report carries what UniMate did, so the owner sees a refused cleanup next to the clip
            checks = out / engine_exec.OUTPUTS["checks_json"]
            if checks.is_file():
                data = json.loads(checks.read_text(encoding="utf-8"))
                data["unimate"] = dict(prompt=plan["prompt"], clips=plan.get("clips") or [], joints=checked["joints"],
                                       root_bone=checked["root_bone"], forward=checked["forward"],
                                       warnings=checked.get("warnings") or [],
                                       left_out=checked.get("left_out") or [], family=family, weights=_experiment(checkpoint).name, seed=request["seed"],
                                       rotation_correction=applied.get("rotation_correction"), cleanup=gate)
                checks.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return engine_exec._outputs(out, engine)

    return engines.Executor(KIND, run, problem)
