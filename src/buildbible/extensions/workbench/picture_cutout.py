"""«Убрать фон»: a button under a picture in the viewer (the slot ``picture-cutout``) and its engine without a network. The engine with a
network is in the pack of ComfyUI (comfy_workflow/pack)."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from ...onboarding import engines
from ..picture_cutout import cutout

PACK = Path(__file__).resolve().parents[1] / "picture_cutout" / "pack"


def configure(state_dir: Optional[Path]) -> List[str]:
    engines.configure(state_dir)
    engines.register_executor(engines.Executor("even-background", cutout.even_run, lambda engine, settings: None))
    return engines.register_pack(PACK)["slots"]
