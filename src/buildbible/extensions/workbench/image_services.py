"""Registers the picture and 3D services of the game Bible: executors and engines for the shared slots (V-116).

Codex (the owner's ChatGPT subscription), Gemini API and Tripo API (paid: only the owner starts them)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from ...onboarding import engines, pipelines
from ..image_services import codex, gemini, tripo


def configure(state_dir: Optional[Path]) -> None:
    engines.configure(state_dir)
    engines.register_executor(codex.EXECUTOR)
    engines.register_executor(gemini.EXECUTOR)
    engines.register_executor(tripo.EXECUTOR)
    pipelines.register_pack(gemini.PACK)
