"""«Посадить модель на эталон»: the skeleton of one model put into another one, so what moves the first moves the second by itself.

The work is the code of the screen (``motion_studio/ui/bench/seat.mjs``), started in Node by ``seat_cli.mjs``. It looks the new file
over — the skin at rest and in the clips, a pose of the standard — and gives none that came out otherwise than it went in.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Callable, Dict, Optional

from pydantic import BaseModel, ConfigDict

from ...onboarding import jobs
from ..motion_studio import checks
from . import character_rules, motion_carry

SEAT = "rig-seat"
SCRIPT = Path(checks.__file__).with_name("seat_cli.mjs")


class SeatParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def said(report: Dict[str, object]) -> str:
    """What came of it, in a line."""
    parts = [f"общих костей {report['bones']}", *([f"добавлено {report['added']}"] if report["added"] else []), *([f"своих осталось {report['kept']}"] if report["kept"] else []),
             *([f"скруток получили кожу {report['twists']}"] if report.get("twists") else []), *([f"клипов {report['clips']}"] if report["clips"] else [])]
    return f"Модель сидит на эталоне: {', '.join(parts)}"


def _run(inputs: Dict[str, Path], _: SeatParams, out: Path, state: Optional[Path]) -> Dict[str, Path]:
    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    try:
        motion_carry.take(work, {"model": str(inputs["model"]), "standard": str(inputs["standard"]), "out": str(work),
                                 "rules": {name: character_rules.joints_of(state, inputs[name]) for name in ("model", "standard")}}, script=SCRIPT)
        made = out / f"{inputs['model'].stem[:40]}_on_{inputs['standard'].stem[:40]}.glb"
        shutil.move(str(work / "seated.glb"), str(made))
        shutil.move(str(work / "report.json"), str(out / "report.json"))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    jobs.report_progress(1.0, said(json.loads((out / "report.json").read_text(encoding="utf-8"))))
    return {"rigged_glb": made, "report": out / "report.json"}


def register(state: Callable[[], Optional[Path]]) -> str:
    jobs.register(jobs.Operation(
        SEAT, "Посадить модель на эталон", ["model", "standard"], SeatParams, lambda inputs, params, out: _run(inputs, params, out, state()), ["rigged_glb", "report"],
        about="Ставит скелет одной модели — эталона — в другую: те же имена, порядок и оси костей, а суставы там, где они у модели. После этого "
              "движения и настройки эталона подходят ей без переноса. Кожа и материалы не меняются; долю веса получают только кости скрутки эталона, которых у модели не было. Волосы, одежда и хвост остаются на "
              "своих костях, клипы модели пересчитываются. Перед выдачей файл сверяется с исходным. Обе модели — на двух ногах или обе на четырёх лапах.",
        labels={"model": "модель, которую сажают (.glb)", "standard": "эталон: модель с нужным скелетом (.glb)", "rigged_glb": "модель со скелетом эталона (.glb)", "report": "что сделано и сверка (.json)"},
        roles={"rigged_glb": "rig"}, derives=True, problem=motion_carry.node_problem))
    return SEAT
