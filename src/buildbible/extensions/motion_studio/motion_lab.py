"""Local motion tools, each in its own interpreter. Studio never takes executable or file paths from a request."""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIMIT = 6 * 1024 * 1024


def _bytes(value):
    if not isinstance(value, str) or not 1 <= len(value) <= LIMIT * 4 // 3:
        raise ValueError("Выбери встроенный GLB до 6 МБ")
    try:
        return base64.b64decode(value, validate=True)
    except ValueError as exc:
        raise ValueError("Не удалось прочитать GLB") from exc


def _config():
    from .contact_tools import motion_home
    home = motion_home()
    config = home / "studio.json"
    if not config.is_file():
        raise ValueError("Локальная мастерская движений не подключена на этом ПК")
    cfg = json.loads(config.read_text(encoding="utf-8-sig"))
    guard = Path(cfg["queue"])
    if not guard.is_absolute() or not guard.is_file():
        raise ValueError("Не найдена локальная очередь тяжёлых операций")
    return home, guard


def _made_by(report, kind):
    """A report of a local tool names its maker before the kind: ``<maker>-transition/1``."""
    return str(report.get("schema") or "").endswith("-" + kind)


def _gnm_ready(root):
    import importlib.util
    from .gnm_prediction import _verified, MODEL_SHA256, METADATA_SHA256
    try:
        _verified(root / "model.tflite", 3_000_000, MODEL_SHA256)
        _verified(root / "metadata.json", 40_000, METADATA_SHA256)
    except (OSError, ValueError):
        return False
    return (any((root / "runtime/ai_edge_litert").glob("*interpreter*.pyd")) and
            importlib.util.find_spec("numpy") is not None and
            (root / "runtime/ai_edge_litert/interpreter.py").is_file())


def _catalog():
    home, guard = _config()
    from . import contact_tools
    a = home / "ardy"
    tools = contact_tools.catalog()
    entries = tools["tools"] if isinstance(tools, dict) else tools
    for item in entries:
        item.setdefault("available", item.get("state") == "ready")
        if item["id"] == "handhold":
            item["available"] = (contact_tools.handhold_root() / "scripts/handhold.mjs").is_file() and item["available"]
    return {"tools": entries,
            "ardy": all(p.is_file() for p in (a / "venv/Scripts/python.exe", a / "reader/model.safetensors",
                a / "models/ARDY-SOMA-RP-30FPS-Horizon60/denoiser.safetensors")),
            "gnm": _gnm_ready(home / "gnm")}


def _request(kind, data, work):
    if kind == "ardy":
        from .ardy_local import validated
        return validated(data)
    if kind == "gnm":
        from .contact_tools import motion_home
        if not _gnm_ready(motion_home() / "gnm"):
            raise ValueError("Нужны модель GNM v4, метаданные, NumPy и локальный LiteRT")
        track = data.get("track")
        if not isinstance(track, dict) or not isinstance(track.get("frames"), list) or not 1 <= len(track["frames"]) <= 900:
            raise ValueError("Выбери запись GNM от 1 до 900 кадров")
        return {"track": track, "targets": data.get("targets")}
    if kind in ("intent-demo", "foot", "transition"):
        return {}
    if kind == "handhold":
        hand, item = _bytes(data.get("hand")), _bytes(data.get("item"))
        (work / "hand.glb").write_bytes(hand)
        (work / "item.glb").write_bytes(item)
        grip = data.get("grip")
        if not isinstance(grip, list) or len(grip) != 3 or not all(type(v) in (float, int) and 0 <= v <= 1 for v in grip):
            raise ValueError("Укажи X, Y, Z от 0 до 1")
        return {"grip": grip}
    raise ValueError("Неизвестный инструмент движений")


def _finish_ardy(work):
    from . import glb_utils, kimodo_full, skeleton
    spec = skeleton.load_skeleton("soma30")
    roots, rotations = kimodo_full.streams(work, len(spec.names))
    output = work / "ardy.glb"
    glb_utils.write_skeleton_glb(output, roots, rotations, spec, fps=30, clip_name="ArdyMotion")
    return output


def _replay(kind, data, work, product, home):
    """Only recorded project files can be processed. Executables and meshes come from host settings."""
    from ..workbench import motion_capture_log as logs
    from ...onboarding import viewer_files

    relative = logs._pose_relative(data.get("path"))
    target = viewer_files.resolve(Path(product), relative, "file")
    with target.open("rb") as f:
        raw = f.read(logs.MAX_FILE_BYTES + 1)
    if len(raw) > logs.MAX_FILE_BYTES:
        raise ValueError("Раздели запись на дубли меньше 16 МБ")
    doc = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(doc, dict) or doc.get("schema") != "unity-poses/2" or not isinstance(doc.get("actor"), str):
        raise ValueError("Нужна запись игры с персонажем и замерами")
    actor = doc["actor"]
    if not actor or actor != data.get("actor"):
        raise ValueError("Персонаж изменился, открой запись заново")
    source = work / "pose.json"
    source.write_bytes(raw)
    cfg = json.loads((home / "studio.json").read_text("utf-8-sig"))
    extra = {}
    if kind == "transition":
        ch = data.get("channel")
        i, j = data.get("fromFrame"), data.get("toFrame")
        if (not isinstance(ch, dict) or ch.get("kind") not in ("joint-angle", "blendshape") or
                not isinstance(ch.get("name"), str) or not 1 <= len(ch["name"]) <= 512 or
                type(i) is not int or type(j) is not int or i < 0 or not 2 <= j-i <= 300):
            raise ValueError("Выбери кость или вес лица и интервал от 2 до 300 шагов")
        spec = dict(actor=actor, fromFrame=i, toFrame=j, channel={"kind": ch["kind"], "name": ch["name"]})
        protected = data.get("protectedFrames", [])
        if (not isinstance(protected, list) or len(protected) > 10000 or
                any(type(frame) is not int or frame < 0 for frame in protected)):
            raise ValueError("Проверь номера закреплённых кадров")
        if any(i < frame < j for frame in protected):
            raise ValueError("Раздели переход в закреплённом кадре")
        if protected:
            spec["protectedFrames"] = protected
        (work / "request.json").write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        cmd = [home / "ml-agents/Scripts/python.exe", "-I", "-B", "-X", "utf8", cfg["transition"], "--single", source,
               "--request", work / "request.json", "--out-dir", work / "result"]
        out = work / "result/transition.json"
    else:
        import math
        rig = cfg.get("rigs", {}).get(actor)
        if not rig or not Path(rig).is_file():
            raise ValueError("На компьютере нет модели для этой записи")
        y = data.get("floor", cfg.get("floor"))
        if type(y) not in (int, float) or not math.isfinite(y) or abs(y) > 10000:
            raise ValueError("Укажи Y пола в мировых метрах Unity")
        cmd = [cfg["blender"], "--background", "--factory-startup", "--disable-autoexec", "--threads", "4",
               "--python-exit-code", "1", "--python", cfg["scan"], "--", "--pose", source, "--fbx", rig,
               "--out", work / "result", "--floor", str(y)]
        extra = {"BLENDER_USER_" + k: str(work / k) for k in ("CONFIG", "SCRIPTS", "EXTENSIONS")}
        out = work / "result/unity-contact.json"
    return cmd, out, extra


def run(data, product=None):
    kind = data.get("kind")
    if kind == "catalog":
        return _catalog()
    home, guard = _config()
    scratch = home / "jobs"
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="take-", dir=scratch) as tmp:
        work = Path(tmp)
        payload = _request(kind, data, work)
        raw = json.dumps(payload, allow_nan=False, separators=(",", ":")).encode()
        if len(raw) > 10 * 1024 * 1024:
            raise ValueError("Данные движения превышают 10 МБ")
        (work / "request.json").write_bytes(raw)
        extra, report = {}, None
        if kind in ("foot", "transition"):
            cmd, report, extra = _replay(kind, data, work, product, home)
        elif kind == "ardy":
            a = home / "ardy"
            cmd = [a / "venv/Scripts/python.exe", "-I", "-B", HERE / "ardy_local.py", a, work]
        else:
            cmd = [sys.executable, "-I", "-B", HERE / "motion_lab.py", kind, home, work]
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OMP_NUM_THREADS="2",
                   TOKENIZERS_PARALLELISM="false", BUILDBIBLE_MOTION_HOME=str(home), TEMP=tmp, TMP=tmp, PYTHONUTF8="1", **extra)
        from ...onboarding import jobs
        try:
            proc = jobs.run_program([sys.executable, "-I", "-X", "utf8", guard, "run", "--wait", "180", "--", *cmd],
                                    cwd=work, timeout=600, env=env)
        except TimeoutError as exc:
            raise ValueError("За 10 минут расчёт не завершился. Проверь нагрузку и размер записи.") from exc
        if proc.code:
            if (work / "reason.txt").is_file():
                raise ValueError((work / "reason.txt").read_text("utf-8")[:300])
            if kind == "transition":
                raise ValueError("Не удалось подобрать переход. Проверь наличие соседних кадров, изменение канала и длину записи")
            if kind == "foot":
                raise ValueError("Не удалось проверить опору. Проверь FBX, актёра и его позу привязки")
            raise ValueError("Очередь занята или инструмент завершился с ошибкой. Проверь локальную установку.")
        if report is not None:
            if not report.is_file() or report.stat().st_size > 8 * 1024 * 1024:
                raise ValueError("Нет готового отчёта. Проверь длину записи и выбранный канал")
            result = json.loads(report.read_bytes())
            if not isinstance(result, dict):
                raise ValueError("Не удалось прочитать отчёт о движении")
            if kind == "transition":
                if not _made_by(result, "transition/1") or not isinstance(result.get("source"), dict):
                    raise ValueError("Неполный отчёт о переходе. Проверь установку инструментов.")
                result["source"]["file"] = data["path"]
            elif not _made_by(result, "foot-contact/1"):
                raise ValueError("Не удалось прочитать отчёт об опоре")
            return {"report": result}
        output = _finish_ardy(work) if kind == "ardy" else work / ("unity-face.json" if kind == "gnm" else "intent.zip" if kind == "intent-demo" else "handhold.zip")
        if not output.is_file() or output.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Нет результата до 32 МБ")
        result = {"name": output.name, "base64": base64.b64encode(output.read_bytes()).decode("ascii")}
        if kind == "ardy":
            result["poses"] = json.loads((work / "poses.json").read_text("utf-8"))
        return result


def _child(kind, home, work):
    sys.path.insert(0, str(HERE))
    request = json.loads((work / "request.json").read_text("utf-8"))
    if kind == "gnm":
        sys.path.insert(0, str(home / "gnm/runtime"))
        from gnm_prediction import ExpressionMapper, export_track
        out = export_track(request["track"], ExpressionMapper(home / "gnm/model.tflite"), request["targets"])
        (work / "unity-face.json").write_text(json.dumps(out, allow_nan=False), encoding="utf-8")
    elif kind == "intent-demo":
        from contact_tools import intent_demo_bytes
        (work / "intent.zip").write_bytes(intent_demo_bytes())
    elif kind == "handhold":
        from contact_tools import hold_bytes
        bundle = hold_bytes((work / "hand.glb").read_bytes(), (work / "item.glb").read_bytes(), request["grip"])
        (work / "handhold.zip").write_bytes(bundle)
    else:
        raise ValueError("Неизвестное действие")


if __name__ == "__main__":
    try:
        _child(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
    except (ValueError, RuntimeError) as exc:
        (Path(sys.argv[3]) / "reason.txt").write_text(str(exc), encoding="utf-8")
        raise
