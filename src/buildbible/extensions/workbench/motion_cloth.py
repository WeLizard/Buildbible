"""«Посчитать тканью»: the clothes of a figure counted as cloth over a finished movement (V-135).

The same way as a stretch made anew (motion_piece.py ``lay``): the code of the screen gives out the figure and the way of its
skeleton, a solver counts the cloth and finds where the bones of the clothes have to stand for it, and what came is laid over
the whole movement on the part of the clothes alone. The body, the hands and the movement itself are not touched.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional

from ...onboarding import engines
from ..motion_studio import engine_exec
from . import motion_carry, motion_piece

CLOTH = "motion-cloth"
FABRICS = {"thin": "тонкая", "usual": "обычная", "dense": "плотная", "shaped": "держит форму"}


def executor(state: Callable[[], Optional[Path]]) -> engines.Executor:
    def problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
        return engines.check_settings(engine, settings) or motion_carry.problem()

    def run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any], out: Path) -> Dict[str, Path]:
        merged, fabric, home = engines.merged_settings(engine, settings), str(params.get("fabric") or "usual"), state()
        # what the solver builds for this video card is kept: the first count takes a minute longer than the rest
        env = {"WARP_CACHE_PATH": str(home / "cache" / "warp")} if home is not None else {}

        def count(work: Path, around: Path, made: Path) -> Dict[str, Any]:
            return engine_exec.ask(str(merged["python"]), "cloth_piece.py", {"context": str(around), "out": str(made), "work": str(work), "fabric": fabric}, engine, env, .1, .6)

        return motion_piece.lay(inputs, params, out, {"at": 0, "to": 0, "kind": "cloth", "parts": ["cloth"], "body": None,
                                                      "note": {"says": f"Ткань: {FABRICS[fabric]}", "fabric": fabric, "engine": engine.id}}, count, "Ткань посчитана", home)

    return engines.Executor(CLOTH, run, problem)
