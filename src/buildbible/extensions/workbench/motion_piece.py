"""«Догенерировать кусок»: a stretch of a movement made anew by words, everything around it left as it is (V-128).

Three steps, one after another: the code of the screen (``take_cli.mjs`` with ``piece``) writes the movement around the
stretch; an engine leads the body from one side of it to the other; the same code lays what came as a piece over the
movement, meets both ends, holds the feet and looks the clip over. The screen lays the very same ``piece.glb``.

An engine is a file of the slot ``motion-piece``; its ``maker`` names how it is started here and its ``kind`` what it
moves: a human body of its own (``human``) or the character's own skeleton (``own``). One with ``"words": false`` joins
what stands around the stretch by itself and is told nothing; one with ``"whole": true`` leads the body only as a whole.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from ...onboarding import engines, jobs
from ..motion_studio import engine_exec, unimate_exec
from . import character_rules, motion_carry

PIECE = "motion-piece"
KINDS = ("human", "own")
OUTPUTS = {"clip_glb": "clip.glb", "piece_glb": "piece.glb", "report": "report.json", "sheet": "sheet.png"}

# what a maker is given: the engine and its settings, the character's file, what to do and the folders
Maker = Callable[[engines.Engine, Dict[str, Any], Path, Dict[str, Any]], Dict[str, Any]]


def _whole_body(engine: engines.Engine, merged: Dict[str, Any], character: Path, ask: Dict[str, Any]) -> Dict[str, Any]:
    """The human model: it takes the frames around as they are and every joint that is to stay."""
    return engine_exec.ask(str(merged["python"]), "kimodo_full.py", {
        **ask, "settings": {k: str(merged[k]) for k in ("code", "model", "text", "adapter")}, "steps": int(merged["steps"]), "guidance": merged["guidance"]},
        engine, {}, .1, .6)


def _own_rig(engine: engines.Engine, merged: Dict[str, Any], character: Path, ask: Dict[str, Any]) -> Dict[str, Any]:
    """The model that moves any skeleton: the 3D editor reads the rig the way the model knows it, the rest is its own Python."""
    work = Path(ask["work"])
    checkpoint = unimate_exec._weights(merged)
    model = unimate_exec._model_config(checkpoint)
    source = work / f"character{character.suffix.lower()}"
    shutil.copy2(character, source)  # the editor opens a copy: the asset stays as it is
    jobs.report_progress(.1, "Blender: проверка рига")
    checked = unimate_exec._blender(engines.program_paths(engine, merged)["blender"], dict(
        action="check", b3d=str(merged["b3d"]), source=str(source), forward=merged["forward"], tips=bool(merged["tips"]), normalize_axes=bool(merged["normalize_axes"]),
        cleanup=False, limit=dict(min=model["min_joints"], max=model["max_joints"])), work, "check")
    if not checked.get("compatible"):
        raise ValueError("; ".join(checked.get("warnings") or ["риг не подходит модели"]))
    jobs.check_cancelled()
    family = merged["family"] if merged["family"] != unimate_exec.AUTO else unimate_exec.family_of(checked["skeleton"])
    phrase = unimate_exec._anyone if merged.get("captions") == "object" else str
    told = engine_exec.ask(str(merged["python"]), "unimate_piece.py", {
        **ask, "b3d": str(merged["b3d"]), "prompt": phrase(ask["prompt"]), "frames": model["window"], "overlap": unimate_exec.OVERLAP,
        "request": dict(schema=1, skeleton=checked["skeleton"], experiment=str(unimate_exec._experiment(checkpoint)), checkpoint=str(checkpoint),
                        stats_family=unimate_exec.FAMILIES[family], fps=30, guidance=float(merged["guidance"]))},
        engine, {"HF_HOME": str(merged["hf_home"])}, .2, .5)
    return {**told, "family": family, **({"warnings": checked["warnings"]} if checked.get("warnings") else {})}


def _between(engine: engines.Engine, merged: Dict[str, Any], character: Path, ask: Dict[str, Any]) -> Dict[str, Any]:
    """The human model that needs no words: from the poses before the stretch to those after it, on the processor."""
    if not (ask["before"] and ask["after"]):
        raise ValueError(f"{engine.title} соединяет две позы: нужны кадры и до отрезка, и после него")
    return engine_exec.ask(str(merged["python"]), "bricks_piece.py", {
        **ask, "model": str(merged["model"]), "body": str(engine_exec.HERE / "skeletons" / f"{engine.body['skeleton']}.json"), "threads": int(merged["threads"])},
        engine, {}, .1, .6)


MAKERS: Dict[str, Maker] = {"kimodo": _whole_body, "unimate": _own_rig, "motionbricks": _between}


def lay(inputs: Dict[str, Path], params: Dict[str, Any], out: Path, piece: Dict[str, Any], count: Callable[[Path, Path, Path], Dict[str, Any]], ready: str, state: Optional[Path]) -> Dict[str, Path]:
    """What every piece goes through, a stretch made by words as well as clothes counted as cloth. ``count`` is given the
    folder of the work, that of what the movement is and that of what has to be made, and returns what the engine told.
    ``state``: where the Studio remembers the rules of a figure."""
    body, work = Path(inputs.get("character") or inputs["motion"]), out / "_work"
    around, made = work / "around", work / "made"
    for folder in (around, made):
        folder.mkdir(parents=True, exist_ok=True)
    try:
        request = {"motion": str(inputs["motion"]), "character": str(inputs["character"]) if "character" in inputs else None, "clip": params.get("clip") or "",
                   "title": str(params.get("name") or "").strip(), "stance": False, "feet": False, "moments": int(params.get("frames") or 8), "row": 300, "out": str(work),
                   **character_rules.joints_of(state, body)}
        motion_carry.take(work, {**request, "piece": {**piece, "give": True, "dir": str(around)}}, lambda line: motion_carry.progress_line(line, 0, .1))
        jobs.check_cancelled()
        told = count(work, around, made)
        jobs.check_cancelled()
        motion_carry.take(work, {**request, "piece": {**piece, "dir": str(made)}}, lambda line: motion_carry.progress_line(line, .7, .22))
        shutil.move(str(work / "piece.glb"), str(out / OUTPUTS["piece_glb"]))
        report = motion_carry.hand_over(work, out, body)
        report["piece"]["engine_says"] = told
        (out / OUTPUTS["report"]).write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        jobs.report_progress(1.0, f"{ready}, кадры {report['piece']['from_frame']}–{report['piece']['to_frame']}; замечаний ко всему клипу {len(report['findings'])}")
        return {name: out / file for name, file in OUTPUTS.items()}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def executor(state: Callable[[], Optional[Path]]) -> engines.Executor:
    def problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
        if engine.body.get("maker") not in MAKERS or engine.body.get("kind") not in KINDS:
            return f"в файле движка maker — одно из: {', '.join(MAKERS)}; kind — одно из: {', '.join(KINDS)}"
        found = unimate_exec.problem(engine, settings) if engine.body["maker"] == "unimate" else engines.check_settings(engine, settings)
        return found or motion_carry.problem()

    def run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any], out: Path) -> Dict[str, Path]:
        merged = engines.merged_settings(engine, settings)
        body, says = Path(inputs.get("character") or inputs["motion"]), " ".join(str(params.get("prompt") or "").split())
        asked = unimate_exec._text(says, bool(params.get("auto_translate", True)), state()) if engine.body.get("words", True) else ""
        parts = [p.strip() for p in str(params.get("parts") or "").split(",") if p.strip()]
        if parts and engine.body.get("whole"):
            raise ValueError(f"{engine.title} ведёт всё тело целиком: части тела не указывайте или возьмите другой движок")
        kind, seed = engine.body["kind"], int(params.get("seed", 1))

        def count(work: Path, around: Path, made: Path) -> Dict[str, Any]:
            window = json.loads((around / "window.json").read_text(encoding="utf-8"))
            return MAKERS[engine.body["maker"]](engine, merged, body, {
                "prompt": asked, "seed": seed, "takes": int(merged["takes"]), "context": str(around), "out": str(made), "work": str(work),
                "free": [window["first"], window["last"]], "before": window["before"], "after": window["after"], "hold": window["hold"], "moves": window["moves"]})

        return lay(inputs, params, out, {
            "at": float(params["from_s"]), "to": float(params["to_s"]), "kind": kind, "parts": parts,
            "body": str(engine_exec.HERE / "skeletons" / f"{engine.body['skeleton']}.json") if kind == "human" else None,
            **{k: int(merged[k]) for k in ("margin", "most", "least")},
            "note": {"says": says, "asked": asked, "engine": engine.id, "seed": seed}}, count, "Кусок готов", state())

    return engines.Executor(PIECE, run, problem)
