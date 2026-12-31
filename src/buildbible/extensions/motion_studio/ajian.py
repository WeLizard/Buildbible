"""Явный рецепт процедурного движения, исполняемый в изолированном процессе Motion Studio."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path
from typing import Any

from ...onboarding import programs
from . import checks

VERSION = "6.3.1"
SOURCE = "f37c3479462327996db137d595e86cc96e1524e451525f5c4e9fdbbff54c11a8"
ARTIFACTS = {"recipe_json": "recipe.json", "motion_json": "motion.json", "motion_bvh": "motion.bvh"}
MAX_RECIPE = 950000


def signature(root: Path) -> str:
    """Отпечаток исполняемой части исходного архива 6.3.1 вместе с данными скелета и модели."""
    paths = [root / name for name in ("motion.py", "rig.json", "model/synthetic.json", "LICENSE", "NOTICE.md")]
    paths.extend((root / "movement").glob("*.py"))
    paths.extend((root / "runtime").glob("*.js"))
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda p: p.relative_to(root).as_posix()):
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def problem(settings: dict) -> str | None:
    root = Path(settings.get("code") or "")
    try:
        if not root.is_absolute() or signature(root) != SOURCE:
            return f"Нужны неизменённые исходники Ajian Motion {VERSION} (Source), папка с motion.py"
    except OSError as err:
        return f"Неполная установка Ajian Motion {VERSION}: {err.filename}"
    if not programs.find(checks.NODE):
        return checks.NEEDS_NODE
    return None


def _number(value: Any, lo: float, hi: float) -> bool:
    return type(value) in (float, int) and lo <= value <= hi


def parse(raw: str) -> dict:
    """Общая граница задания. Конкретные пределы поз и углов задаёт закреплённый контроллер."""
    if not isinstance(raw, str) or not 1 <= len(raw) <= MAX_RECIPE:
        raise ValueError("Нужен рецепт движения в формате JSON")
    try:
        data = json.loads(raw)
        json.dumps(data, allow_nan=False)
    except (ValueError, RecursionError) as err:
        raise ValueError("Нужен JSON без бесконечности и NaN") from err
    if not isinstance(data, dict):
        raise ValueError("Рецепт должен быть объектом JSON")
    mode = data.get("mode")
    extra = {"gesture": {"events"}, "walk": {"speed"}, "run": {"speed"}, "sprint": set(),
             "reconstruct": {"poses", "keys"}}
    if not isinstance(mode, str) or mode not in extra or data.keys() - {"mode", "label", "seconds"} - extra[mode]:
        raise ValueError("Проверь вид движения и набор полей рецепта")
    label = data.setdefault("label", mode)
    if not isinstance(label, str) or not label.strip() or len(label) > 32 or any(c in '<>&"' or ord(c) < 32 for c in label):
        raise ValueError("Название движения должно содержать от 1 до 32 символов обычного текста")
    seconds = data.get("seconds")
    lo, hi = {"gesture": (1.2, 18), "reconstruct": (.1, 18)}.get(mode, (1.5, 9))
    if not _number(seconds, lo, hi):
        raise ValueError(f"Длительность от {lo} до {hi} с")
    if mode in ("walk", "run"):
        low, high, speed = (.85, 1.48, 1.18) if mode == "walk" else (1.92, 4.05, 3.42)
        if not _number(data.setdefault("speed", speed), low, high):
            raise ValueError(f"Скорость от {low} до {high} м/с")
    if mode == "gesture":
        events = data.get("events")
        if not isinstance(events, list) or not 1 <= len(events) <= 48:
            raise ValueError("Добавь от 1 до 48 событий")
        for i, ev in enumerate(events, 1):
            if (not isinstance(ev, dict) or not isinstance(ev.get("kind"), str)
                    or not _number(ev.get("at"), .01, seconds)
                    or not _number(ev.get("duration"), .42, seconds)
                    or ev["at"] + ev["duration"] > seconds - .009
                    or any(not _number(v, -1000, 1000) for k, v in ev.items() if k not in ("kind", "side", "xyz"))
                    or ("side" in ev and ev["side"] not in ("left", "right"))
                    or ("xyz" in ev and (not isinstance(ev["xyz"], list) or len(ev["xyz"]) != 3
                                         or not all(_number(v, -65, 65) for v in ev["xyz"])))):
                raise ValueError(f"Проверь время и параметры события {i}")
    if mode == "reconstruct":
        keys, poses = data.setdefault("keys", 21), data.get("poses")
        if type(keys) is not int or keys not in (7, 13, 21):
            raise ValueError("Для восстановления нужно 7, 13 или 21 опорных поз")
        if not isinstance(poses, list) or not 2 <= len(poses) <= 241:
            raise ValueError("Нужны от 2 до 241 позы скелета Ajian")
        for row in poses:
            if not isinstance(row, list) or len(row) != 207 or not all(_number(v, -100, 100) for v in row):
                raise ValueError("В позе должны быть три координаты таза и 51 кватернион XYZW")
            if any(abs(math.hypot(*row[k:k+4]) - 1) > .005 for k in range(3, 207, 4)):
                raise ValueError("Проверь длину кватернионов опорных поз")
    return data


def generate(request: dict, out: Path) -> dict:
    """Запускается только в worker.py. Node наследует дерево процесса задания и его отмену."""
    from .ajian_glb import PROCEDURAL_GESTURE_WARNING, convert, prepare_gesture

    recipe = parse(request["params"].get("recipe_json"))
    settings = request["settings"]
    error = problem(settings)
    if error:
        raise ValueError(error)
    root = Path(settings["code"])
    os.environ["AJIAN_NODE"] = str(programs.find(checks.NODE))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    from motion import rebuild
    from movement.compose import author
    from movement.export import bvh
    from movement.format import gait, rig_info

    started = time.monotonic()
    rig = json.loads((root / "rig.json").read_text(encoding="utf-8"))
    if rig != rig_info():
        raise ValueError("Описание скелета отличается от используемого движком")
    mode = recipe["mode"]
    if mode == "gesture":
        try:
            track = author({k: recipe[k] for k in ("events", "label", "seconds")})
        except (KeyError, TypeError, ValueError) as err:
            raise ValueError(f"Проверь события Ajian Motion: {err}") from err
        if any(e["kind"] == "walk" for e in recipe["events"]):
            track["controller"] = "walking-scene"
        else:
            track = rebuild(track)
    elif mode == "reconstruct":
        track = rebuild({"duration": recipe["seconds"], "poses": recipe["poses"]}, recipe["keys"])
    else:
        track = gait(mode, recipe.get("speed"), recipe["seconds"])
        track["controller"] = "coordinated-run" if mode == "run" else mode
    elapsed = time.monotonic() - started
    # В сценах 6.3.1 движение ладони компенсируется поворотом основания пальцев.
    # Оставляем независимые треки восстановления и сырой JSON без изменений.
    hold = mode == "gesture" and any(e["kind"] in {"arm", "wave", "walk", "rotate"} for e in recipe["events"])
    prepared = prepare_gesture(track, rig) if hold else track
    meta = convert(prepared, rig, out / "motion.glb", recipe["label"])
    if hold:
        meta["warnings"].append(PROCEDURAL_GESTURE_WARNING)
    for key, value in (("recipe_json", recipe), ("motion_json", track)):
        (out / ARTIFACTS[key]).write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    bvh(out / ARTIFACTS["motion_bvh"], prepared)
    return {**meta, "engine": request["engine"], "provider": "ajian-motion", "version_ajian": VERSION,
            "source_sha256": SOURCE, "generated_s": round(elapsed, 4), "controller": track["controller"],
            "recipe": {k: v for k, v in recipe.items() if k != "poses"}, "input_pose_count": len(recipe.get("poses", [])),
            "face": False, "props_transferred": False}
