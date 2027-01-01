"""Subprocess CLI worker for Motion Studio heavy operations (NumPy / SciPy / Pillow / external CLIs)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

_SRC_DIR = str(Path(__file__).resolve().parents[3])
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from buildbible.extensions.motion_studio import (  # noqa: E402
    clip_convert,
    checks,
    clip_library,
    gemx_adapter,
    glb_utils,
    loop_utils,
    providers,
    rig_finish,
    sheet,
    translator,
)
from buildbible.extensions.character import plain  # noqa: E402
from buildbible.extensions.motion_studio.skeleton import load_skeleton  # noqa: E402
from buildbible.onboarding import programs  # noqa: E402

DIFFUSION_STEPS = 100


def _progress(fraction: float, text: str) -> None:
    clamped = min(1.0, max(0.0, float(fraction)))
    print(f"[progress] {clamped:.3f} {text}", flush=True)


def _prepare_text_prompts(
    args: argparse.Namespace,
    state_dir: Optional[Path],
    *,
    fps: int,
) -> tuple[Optional[str], str, Optional[List[Dict[str, Any]]]]:
    """Parse single prompt or multi-step sequence and optionally translate RU->EN."""
    prompt_original: Optional[str] = args.prompt_ru.strip() if args.prompt_ru and args.prompt_ru.strip() else None

    def maybe_tr(txt: str) -> str:
        if args.auto_translate and translator.has_cyrillic(txt):
            return translator.translate_ru_en(txt, state_dir)
        return txt

    if args.sequence_json:
        raw_seq = json.loads(Path(args.sequence_json).read_text(encoding="utf-8"))
        if not isinstance(raw_seq, list) or not (2 <= len(raw_seq) <= 6):
            raise ValueError("В последовательности должно быть от 2 до 6 шагов")
        seq_steps: List[Dict[str, Any]] = []
        orig_parts: List[str] = []
        en_parts: List[str] = []
        for idx, st in enumerate(raw_seq, 1):
            raw_txt = str(st.get("prompt") or "").strip()
            orig_parts.append(raw_txt)
            p_txt = maybe_tr(raw_txt)
            en_parts.append(p_txt)
            if not (3 <= len(p_txt) <= 400):
                raise ValueError(f"Шаг {idx}: промпт должен содержать от 3 до 400 символов")
            frames_val = (
                int(st["frames"])
                if st.get("frames") is not None
                else int(round(float(st.get("seconds") if st.get("seconds") is not None else st.get("duration", 0)) * fps))
            )
            if not (1 <= frames_val <= 6 * fps):
                raise ValueError(f"Шаг {idx}: длительность от 1 кадра до 6 секунд")
            seq_steps.append({"prompt": p_txt, "frames": frames_val})
        if sum(s["frames"] for s in seq_steps) > 10 * fps:
            raise ValueError("Суммарная длительность последовательности не должна превышать 10 секунд")
        if prompt_original is None:
            prompt_original = " → ".join(orig_parts)
        return prompt_original, " → ".join(en_parts), seq_steps

    raw_prompt = (args.prompt or "").strip()
    if prompt_original is None and raw_prompt:
        prompt_original = raw_prompt
    prompt_en = maybe_tr(raw_prompt)
    if not (3 <= len(prompt_en) <= 400):
        raise ValueError("Промпт должен содержать от 3 до 400 символов")
    return prompt_original, prompt_en, None


def _run_subprocess(
    cmd: List[str],
    *,
    cwd: Optional[Path] = None,
    env: Optional[Dict[str, str]] = None,
    timeout: int = 1800,
) -> subprocess.CompletedProcess[str]:
    kwargs: Dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    if env is not None:
        kwargs["env"] = env
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(cmd, **kwargs)


def _skintokens_env(exe: Path) -> Dict[str, str]:
    return dict(
        os.environ,
        PATH=str(exe.parent) + os.pathsep + str(exe.parent.parent) + os.pathsep + os.environ.get("PATH", ""),
    )


def _kimodo_env(exe: Path) -> Dict[str, str]:
    return dict(
        os.environ,
        PATH=str(exe.parent / "bin") + os.pathsep + str(exe.parent) + os.pathsep + os.environ.get("PATH", ""),
    )


def _tail(proc: subprocess.CompletedProcess[str], limit: int = 500) -> str:
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return combined[-limit:] if combined else f"код завершения {proc.returncode}"


def _look_over(clip_path: Path, *, fps: int, clip_name: Optional[str] = None) -> Dict[str, Any]:
    """The findings of the screen's check for this clip, or why it could not look (``checks.report`` takes both)."""
    node = programs.find(checks.NODE)
    if not node:
        return {"why": checks.NEEDS_NODE}
    with tempfile.TemporaryDirectory(prefix="bb-look-") as work:
        request = Path(work) / "request.json"
        request.write_text(json.dumps({"look": True, "motion": str(clip_path), "clip": clip_name or "", "fps": int(fps), "out": work}), encoding="utf-8")
        try:
            proc = _run_subprocess([str(node), str(checks.SCRIPT), str(request)], timeout=600)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"why": str(exc)[:300]}
        if proc.returncode != 0:
            said = [line[7:] for line in (proc.stderr or "").splitlines() if line.startswith("ERROR: ")]
            return {"why": (said[-1] if said else _tail(proc))[:300]}
        return json.loads((Path(work) / "report.json").read_text(encoding="utf-8"))


def _analyze_and_render_glb_clip(
    clip_path: Path,
    out_dir: Path,
    *,
    fps: int = 30,
    extra: Optional[Dict[str, Any]] = None,
    step_starts: Optional[List[int]] = None,
) -> Dict[str, Any]:
    positions, skel, duration = glb_utils.sample_glb_skeleton_positions(clip_path, fps=fps)
    report = checks.report(positions, _look_over(clip_path, fps=fps))
    report.update(
        frames=int(positions.shape[0]),
        fps=int(fps),
        duration_s=round(float(duration), 3),
        skeleton=skel.key,
    )
    if extra:
        report.update(extra)
    checks_path = out_dir / "checks.json"
    checks_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sheet.render_sheet(positions, skel, out_dir / "sheet.png", report["markers"], step_starts=step_starts)
    return report


def _cmd_rig(args: argparse.Namespace) -> int:
    state_dir = Path(args.state_dir) if args.state_dir else None
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mesh = Path(args.mesh)
    if not mesh.is_file():
        raise ValueError(f"Файл модели не найден: {mesh}")

    provider = args.provider
    if provider == "passthrough_rig":
        _progress(0.20, "Проверка существующего скина и костей GLB")
        info = glb_utils.inspect_glb_rig(mesh)
        if not info["has_mesh"]:
            raise ValueError("Во входном GLB отсутствует 3D-сетка (mesh)")
        if not info["has_skin"] or info["bone_count"] == 0:
            raise ValueError("Во входном GLB нет скина или костей — для авто-рига выберите SkinTokens")
        freed = plain.plain(mesh.read_bytes())
        if freed:
            (out_dir / "rigged.glb").write_bytes(freed[0])
            info = glb_utils.inspect_glb_rig(out_dir / "rigged.glb")
        else:
            shutil.copy2(mesh, out_dir / "rigged.glb")
        report = {"provider": "passthrough_rig", "ok": True, **info, **(freed[1] if freed else {})}
        (out_dir / "rig_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _progress(1.0, f"Риг принят: костей {info['bone_count']}")
        return 0

    if provider == "blender_manual_rig":
        bl = providers.resolve_blender(state_dir)
        if bl is not None:
            raise ValueError(
                f"Автоматический риг через Blender пока не выполняется без скрипта доводки: "
                f"откройте модель в Blender ({bl.name}) вручную или выберите SkinTokens / Готовый риг."
            )
        raise ValueError(
            "Blender не настроен (buildbible runtime set blender exe=<путь к blender>). "
            "Для авто-рига выберите SkinTokens или Готовый риг."
        )

    if provider != "skintokens":
        raise ValueError(f"Неизвестный провайдер рига: {provider!r}")

    cfg = providers.resolve_skintokens(state_dir)
    skip = tuple(s.strip() for s in (args.skip or "").split(",") if s.strip())

    with tempfile.TemporaryDirectory(prefix="bb-rig-") as tmp:
        work = Path(tmp)
        static_glb = work / "static.glb"
        native_glb = work / "native.glb"
        probe_glb = work / "probe_motion.glb"
        probe_out = work / "probe_out.glb"

        _progress(0.05, "Подготовка статической сетки для рига")
        static_info = glb_utils.prep_static(mesh, static_glb, skip=skip)

        _progress(0.20, "Построение скелета SkinTokens (это может занять 1–4 минуты)")
        env = _skintokens_env(cfg["bin"])
        rig_proc = _run_subprocess(
            [str(cfg["bin"]), "rig", str(cfg["model"]), str(static_glb), str(native_glb), "--device", args.device],
            env=env,
            timeout=1800,
        )
        if rig_proc.returncode != 0 or not native_glb.is_file():
            raise ValueError(f"SkinTokens rig завершился с ошибкой: {_tail(rig_proc)}")

        _progress(0.85, "Пробная проверка скелета на эталонном движении")
        skel = load_skeleton("soma30")
        import numpy as np

        roots = np.zeros((2, 3), dtype=np.float32)
        roots[:, 1] = 0.95
        rot = np.zeros((2, len(skel.parents), 4), dtype=np.float32)
        rot[..., 3] = 1.0
        glb_utils.write_skeleton_glb(probe_glb, roots, rot, skel, fps=30)

        check_proc = _run_subprocess(
            [str(cfg["bin"]), "retarget-generated", str(native_glb), str(probe_glb), str(probe_out)],
            env=env,
            timeout=180,
        )
        # A skeleton minutes were spent on is never thrown away unseen: what the trial did not like is said beside it.
        passed = check_proc.returncode == 0 and probe_out.is_file()

        _progress(0.95, "Сохранение результата и отчёта")
        target_glb = out_dir / "rigged.glb"
        dressed = rig_finish.dress(mesh, native_glb, target_glb, skip)
        rig_info = glb_utils.inspect_glb_rig(target_glb)
        report = {
            "provider": "skintokens",
            "ok": passed,
            "probe_passed": passed,
            **({} if passed else {"problem": "Готовые движения на этот скелет не ложатся: он не похож на человеческий или распался на части. Посмотрите его в позах."}),
            "device": args.device,
            "static": static_info,
            **rig_info,
            "dressed": dressed,
            "detail": _tail(check_proc, 300),
        }
        (out_dir / "rig_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _progress(1.0, f"Авто-риг завершён: костей {rig_info['bone_count']}" + ("" if passed else ", движения на него не ложатся"))
        return 0


def _from_video(target_glb: Path, start_s: float) -> None:
    """Note in the clip where in its video it begins: the clip is compared with the video at the same moments."""
    doc, binary = glb_utils.split_glb(target_glb.read_bytes())
    scene = (doc.get("scenes") or [{}])[doc.get("scene") or 0]
    scene["extras"] = {**(scene.get("extras") or {}), "video_start_s": round(start_s, 4)}
    target_glb.write_bytes(glb_utils.join_glb(doc, binary))


def _maybe_auto_loop(
    target_glb: Path,
    out_dir: Path,
    args: argparse.Namespace,
    *,
    fps: int,
    extra: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    if not getattr(args, "auto_loop", False):
        return None
    _progress(0.82, "Поиск окна цикла и сшивка шва")
    with tempfile.TemporaryDirectory(prefix="bb-loop-") as tmp:
        looped = Path(tmp) / "looped.glb"
        loop_res = loop_utils.trim_and_blend_loop_glb(
            target_glb,
            looped,
            fps=fps,
            min_s=float(args.loop_min),
            max_s=float(args.loop_max),
        )
        if looped.is_file():
            shutil.move(str(looped), str(target_glb))
    extra["loop_trim"] = loop_res
    return loop_res


def _cmd_generate(args: argparse.Namespace) -> int:
    state_dir = Path(args.state_dir) if args.state_dir else None
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    provider = args.provider
    fps = int(args.fps)
    target_glb = out_dir / "motion.glb"

    if provider == "clip_library":
        if not args.library_file:
            raise ValueError("Для библиотеки клипов укажите --library-file")
        lib_dir = providers.resolve_clip_library(state_dir)
        lib_cand = Path(args.library_file)
        if lib_cand.is_absolute():
            rel = lib_cand.resolve().relative_to(lib_dir.resolve()).as_posix()
            src_file = clip_library.resolve_library_file(lib_dir, rel)
        else:
            src_file = clip_library.resolve_library_file(lib_dir, args.library_file)

        _progress(0.20, "Извлечение клипа из библиотеки")
        ext_info = glb_utils.extract_single_animation_glb(
            src_file,
            target_glb,
            clip_selector=args.library_clip,
        )
        extra: Dict[str, Any] = {
            "provider": "clip_library",
            "slot": args.slot,
            "library_file": src_file.name,
            "library_clip": ext_info["clip_name"],
            "animations": [ext_info["clip_name"]],
        }
        _maybe_auto_loop(target_glb, out_dir, args, fps=fps, extra=extra)
        _progress(0.88, "Анализ движений и отрисовка листа кадров")
        report = _analyze_and_render_glb_clip(target_glb, out_dir, fps=fps, extra=extra)
        _progress(1.0, f"Клип из библиотеки готов: {report['frames']} кадров")
        return 0

    if provider == "clip_import":
        if not args.clip:
            raise ValueError("Для импорта готового клипа требуется вход clip (.glb, .fbx или .bvh)")
        clip_src = Path(args.clip)
        if not clip_src.is_file():
            raise ValueError(f"Файл клипа не найден: {clip_src}")
        _progress(0.15, "Чтение клипа")
        clip_convert.as_glb(clip_src, target_glb, providers.resolve_blender(state_dir), name=str(args.slot or "Clip"))
        info = glb_utils.inspect_glb_rig(target_glb)
        if info["animation_count"] < 1:
            raise ValueError("Во входном файле нет анимационных дорожек")
        extra = {"provider": "clip_import", "slot": args.slot, "animations": info["animations"]}
        _maybe_auto_loop(target_glb, out_dir, args, fps=fps, extra=extra)
        _progress(0.88, "Проверка движения и отрисовка листа кадров")
        report = _analyze_and_render_glb_clip(target_glb, out_dir, fps=fps, extra=extra)
        _progress(1.0, f"Клип импортирован: {report['frames']} кадров")
        return 0

    raise ValueError(f"Неизвестный провайдер генерации движения: {provider!r}")


def _loop_args(params: Dict[str, Any]) -> argparse.Namespace:
    return argparse.Namespace(auto_loop=bool(params.get("auto_loop")), loop_min=float(params.get("loop_min_s", 0.8)),
                              loop_max=float(params.get("loop_max_s", 4.0)))


def _adapter_gemx(request: Dict[str, Any], out_dir: Path, target_glb: Path) -> int:
    cfg = request["settings"]
    params = request["params"]
    video = Path(str(request["inputs"].get("video") or ""))
    if not video.is_file():
        raise ValueError("Для GEM-X нужно входное видео (video)")
    seconds = float(params.get("seconds") or 0)
    gemx_info = gemx_adapter.run_gemx_video(
        Path(cfg["python"]),
        Path(cfg["repo"]),
        Path(cfg["config"]),
        Path(cfg["soma_assets"]),
        video,
        target_glb,
        camera_mode=str(params.get("camera_mode") or "background"),
        start_s=float(params.get("clip_start_s") or 0.0),
        duration_s=seconds if seconds > 0 else None,
        clip_name=str(params.get("slot") or "") or "GEMXMotion",
        progress_cb=_progress,
    )
    _from_video(target_glb, float(params.get("clip_start_s") or 0.0))
    extra = {"provider": "gemx_video", "engine": request["engine"], "slot": params.get("slot") or None, "gemx": gemx_info}
    _maybe_auto_loop(target_glb, out_dir, _loop_args(params), fps=gemx_info["fps"], extra=extra)
    _progress(0.90, "Анализ клипа GEM-X и отрисовка листа кадров")
    report = _analyze_and_render_glb_clip(target_glb, out_dir, fps=gemx_info["fps"], extra=extra)
    _progress(1.0, f"GEM-X завершён: {report['frames']} кадров")
    return 0


def _kimodo_text(params: Dict[str, Any], work: Path, fps: int) -> argparse.Namespace:
    """The text fields of a Kimodo request as _prepare_text_prompts reads them. A scene of one step is
    an ordinary prompt with its own length; a scene of several goes to Kimodo as a sequence."""
    prompt = str(params.get("prompt") or "")
    seconds = float(params.get("seconds") or 4.0)
    sequence = None
    raw = str(params.get("steps_json") or "").strip()
    if raw:
        steps = json.loads(raw)
        if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps):
            raise ValueError("steps_json — JSON-массив шагов [{prompt, seconds}]")
        if len(steps) == 1:
            one = steps[0]
            prompt = str(one.get("prompt") or "")
            sec = one.get("seconds") if one.get("seconds") is not None else one.get("duration")
            if sec is None and one.get("frames") is not None:
                sec = float(one["frames"]) / float(fps)
            if sec is not None:
                seconds = max(1.0, min(10.0, float(sec)))
        else:
            sequence = work / "sequence.json"
            sequence.write_text(json.dumps(steps, ensure_ascii=False), encoding="utf-8")
    return argparse.Namespace(prompt=prompt, prompt_ru=str(params.get("prompt_ru") or "") or None,
                              auto_translate=bool(params.get("auto_translate", True)),
                              sequence_json=str(sequence) if sequence else None, duration=seconds)


def _kimodo_small(request: Dict[str, Any], work: Path, steps: List[Dict[str, Any]], seed: int, transition: int) -> None:
    """The build of Kimodo that is one program; it reads prompts from files beside it."""
    cfg = {k: Path(str(request["settings"][k])) for k in ("bin", "motion", "text")}
    head, tail = [str(cfg[k]) for k in ("bin", "motion", "text")], [str(int(request["body"].get("diffusion_steps") or DIFFUSION_STEPS)), str(seed), str(work)]
    files = []
    for number, step in enumerate(steps, 1):
        name = f"prompt_{number}.txt"
        (work / name).write_bytes(step["prompt"].encode("utf-8"))
        files += [str(step["frames"]), name]
    cmd = [*head, "--sequence", str(transition), *tail, *files] if len(steps) > 1 else [*head, files[1], files[0], *tail]
    proc = _run_subprocess(cmd, cwd=work, env=_kimodo_env(cfg["bin"]), timeout=1800)
    if proc.returncode != 0:
        raise ValueError(f"kmd-generate завершился с ошибкой: {_tail(proc)}")


def _kimodo_whole(request: Dict[str, Any], work: Path, steps: List[Dict[str, Any]], seed: int, transition: int) -> None:
    """The whole Kimodo with the light text reader, in its own Python (``kimodo_full.py``)."""
    cfg, ask = request["settings"], work / "ask.json"
    ask.write_text(json.dumps({"settings": {k: str(cfg[k]) for k in ("code", "model", "text", "adapter")}, "steps_of": steps, "seed": seed, "transition": transition,
                               "steps": int(cfg["steps"]), "guidance": cfg["guidance"], "out": str(work)}, ensure_ascii=False), encoding="utf-8")
    offline = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "PYTHONUTF8": "1"}
    program, last = Path(__file__).with_name("kimodo_full.py"), {}
    with (work / "errors.txt").open("w+", encoding="utf-8", errors="replace") as errors:
        with subprocess.Popen([str(cfg["python"]), "-u", "-B", str(program), str(ask)], cwd=str(work), env={**os.environ, **offline}, stdout=subprocess.PIPE, stderr=errors,
                              text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            for line in proc.stdout or ():
                if line.startswith("{"):
                    last = json.loads(line)
                    if "progress" in last:
                        _progress(0.15 + 0.6 * float(last["progress"]), str(last["say"]))
        if proc.returncode != 0:
            errors.seek(0)
            raise ValueError(f"Kimodo: {last.get('error') or errors.read().strip()[-400:] or proc.returncode}")


def _adapter_kimodo(request: Dict[str, Any], out_dir: Path, target_glb: Path, state_dir: Optional[Path], generate: Callable[..., None]) -> int:
    params = request["params"]
    fps = 30
    seed = int(params.get("seed") or 1)
    skel = load_skeleton("soma30")
    with tempfile.TemporaryDirectory(prefix="bb-kimodo-") as tmp:
        work = Path(tmp)
        text = _kimodo_text(params, work, fps)
        prompt_original, prompt_en, seq_steps = _prepare_text_prompts(text, state_dir, fps=fps)
        steps = seq_steps or [{"prompt": prompt_en, "frames": max(1, min(10 * fps, int(round(float(text.duration) * fps))))}]
        _progress(0.15, "Генерация движения Kimodo")
        generate(request, work, [{"prompt": s["prompt"], "frames": int(s["frames"])} for s in steps], seed, int(params.get("transition_frames") or 10))

        _progress(0.75, "Сборка GLB, анализ контактов и лист кадров")
        roots, rot = glb_utils.read_streams(work, len(skel.parents))
        slot = str(params.get("slot") or "") or None
        glb_utils.write_skeleton_glb(target_glb, roots, rot, skel, fps=fps, clip_name=slot or "KimodoMotion")
        extra = {
            "provider": "kimodo",
            "engine": request["engine"],
            "seed": seed,
            "slot": slot,
            "prompt": prompt_en,
            "prompt_en": prompt_en,
            "prompt_original": prompt_original,
            "prompt_ru": text.prompt_ru or (prompt_original if translator.has_cyrillic(prompt_original or "") else None),
        }
        looped = _maybe_auto_loop(target_glb, out_dir, _loop_args(params), fps=fps, extra=extra)
        # the steps of a sequence stand on the sheet where they were made; a clip cut into a cycle has other frames
        starts = [sum(s["frames"] for s in seq_steps[:i]) for i in range(len(seq_steps))] if seq_steps and looped is None else None
        report = _analyze_and_render_glb_clip(target_glb, out_dir, fps=fps, extra=extra, step_starts=starts)
        _progress(1.0, f"Движение готово: {report['frames']} кадров")
        return 0


KIMODO = {"kimodo": _kimodo_small, "kimodo-full": _kimodo_whole}


def _cmd_engine(args: argparse.Namespace) -> int:
    """A motion engine whose output Motion Studio converts in code (engine_exec ``motion-adapter``)."""
    request = json.loads(Path(args.request).read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target_glb = out_dir / "motion.glb"
    adapter = request.get("adapter")
    if adapter in ("ajian-motion", "gait-motion"):
        from buildbible.extensions.motion_studio import ajian, gait
        _progress(0.08, "Построение движения по рецепту")
        meta = (gait if adapter == "gait-motion" else ajian).generate(request, out_dir)
        _progress(0.8, "Проверка движения и лист кадров")
        _analyze_and_render_glb_clip(target_glb, out_dir, fps=round(meta["fps"]), extra=meta)
        _progress(1.0, "Движение построено")
        return 0
    if adapter == "gemx":
        return _adapter_gemx(request, out_dir, target_glb)
    if adapter in KIMODO:
        return _adapter_kimodo(request, out_dir, target_glb, Path(args.state_dir) if args.state_dir else None, KIMODO[adapter])
    raise ValueError(f"Неизвестный адаптер движка: {adapter!r}")


def _cmd_finish(args: argparse.Namespace) -> int:
    """The same end for every outside capture program (engine_exec ``motion-command``): the clip it left is
    checked to hold an animation, looped when asked, measured, and drawn on a contact sheet."""
    out_dir = Path(args.out_dir)
    target_glb = out_dir / "motion.glb"
    clip_convert.as_glb(Path(args.clip), target_glb, providers.resolve_blender(Path(args.state_dir) if args.state_dir else None),
                        name=str(args.slot or "Clip"))
    info = glb_utils.inspect_glb_rig(target_glb)
    if info["animation_count"] < 1:
        raise ValueError("В клипе, который оставила программа, нет анимации")
    extra: Dict[str, Any] = {"provider": args.engine, "engine": args.engine, "slot": args.slot or None,
                             "animations": info["animations"]}
    if args.video_start is not None:
        _from_video(target_glb, args.video_start)
    _maybe_auto_loop(target_glb, out_dir, args, fps=int(args.fps), extra=extra)
    _progress(0.9, "Анализ клипа и лист кадров")
    report = _analyze_and_render_glb_clip(target_glb, out_dir, fps=int(args.fps), extra=extra)
    _progress(1.0, f"Клип готов: {report['frames']} кадров")
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    character = Path(args.character)
    spec_data = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    clips = list(spec_data.get("clips") or [])
    if not clips:
        raise ValueError("Спецификация пакета не содержит ни одного клипа")

    mode = args.mode
    manifest_path = out_dir / "manifest.json"
    summary: Dict[str, Any] = {"mode": mode, "clip_count": len(clips)}

    if mode in ("both", "merged_glb"):
        _progress(0.25, f"Объединение {len(clips)} клипов в merged.glb")
        slot_pairs = [(str(c["slot"]), Path(c["path"])) for c in clips]
        merge_info = glb_utils.merge_animation_pack_glb(character, slot_pairs, out_dir / "merged.glb")
        summary["merged_glb"] = merge_info

    if mode in ("both", "clip_folder_pack"):
        _progress(0.65, "Сборка ZIP-пакета и manifest.json")
        pack_info = glb_utils.build_clip_folder_pack(
            character, clips, out_dir / "animation_pack.zip", manifest_path
        )
        summary["clip_folder_pack"] = {"clip_count": pack_info["clip_count"], "zip_bytes": pack_info["zip_bytes"]}
    elif not manifest_path.is_file():
        manifest = {
            "schema": "buildbible.animation_pack/1",
            "mode": mode,
            "merged_glb": "merged.glb",
            "character_rig": glb_utils.inspect_glb_rig(character),
            "clip_count": len(clips),
            "clips": [
                {"slot": str(c["slot"]), "title": str(c.get("title") or c["slot"])}
                for c in clips
            ],
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    _progress(1.0, f"Экспорт пакета завершён ({len(clips)} клипов)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="motion_studio.worker", description="Motion Studio CLI worker")
    sub = ap.add_subparsers(dest="command", required=True)

    p_rig = sub.add_parser("rig", help="Rig or inspect character GLB")
    p_rig.add_argument("--state-dir", default=None)
    p_rig.add_argument("--out-dir", required=True)
    p_rig.add_argument("--provider", required=True, choices=["skintokens", "passthrough_rig", "blender_manual_rig"])
    p_rig.add_argument("--mesh", required=True)
    p_rig.add_argument("--device", default="vulkan")
    p_rig.add_argument("--skip", default="")

    p_gen = sub.add_parser("generate", help="Take a clip from the library or import one")
    p_gen.add_argument("--state-dir", default=None)
    p_gen.add_argument("--out-dir", required=True)
    p_gen.add_argument(
        "--provider",
        required=True,
        choices=["clip_library", "clip_import"],
    )
    p_gen.add_argument("--fps", type=int, default=30)
    p_gen.add_argument("--clip", default=None)
    p_gen.add_argument("--slot", default=None)
    p_gen.add_argument("--library-file", default=None)
    p_gen.add_argument("--library-clip", default=None)
    p_gen.add_argument("--auto-loop", action="store_true")
    p_gen.add_argument("--loop-min", type=float, default=0.8)
    p_gen.add_argument("--loop-max", type=float, default=4.0)

    p_eng = sub.add_parser("engine", help="Run a motion engine converted in code (gemx, kimodo, kimodo-full)")
    p_eng.add_argument("--state-dir", default=None)
    p_eng.add_argument("--out-dir", required=True)
    p_eng.add_argument("--request", required=True)

    p_fin = sub.add_parser("finish", help="Loop, check and draw a clip left by a capture program")
    p_fin.add_argument("--state-dir", default=None)
    p_fin.add_argument("--out-dir", required=True)
    p_fin.add_argument("--clip", required=True)
    p_fin.add_argument("--engine", required=True)
    p_fin.add_argument("--slot", default="")
    p_fin.add_argument("--fps", type=int, default=30)
    p_fin.add_argument("--auto-loop", action="store_true")
    p_fin.add_argument("--video-start", type=float, default=None, help="Second of the video the clip begins at")
    p_fin.add_argument("--loop-min", type=float, default=0.8)
    p_fin.add_argument("--loop-max", type=float, default=4.0)

    p_exp = sub.add_parser("export", help="Export merged GLB and/or clip folder ZIP pack")
    p_exp.add_argument("--state-dir", default=None)
    p_exp.add_argument("--out-dir", required=True)
    p_exp.add_argument("--character", required=True)
    p_exp.add_argument("--spec", required=True)
    p_exp.add_argument("--mode", default="both", choices=["both", "merged_glb", "clip_folder_pack"])

    return ap


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "rig": _cmd_rig,
        "generate": _cmd_generate,
        "engine": _cmd_engine,
        "finish": _cmd_finish,
        "export": _cmd_export,
    }
    try:
        return dispatch[args.command](args)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
