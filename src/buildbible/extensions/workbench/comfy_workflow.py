"""Registers the ComfyUI executors and their pack: slots «картинка → видео» (FreeVideo, Wan 2.2) and «картинка
по описанию» (Flux 2 Klein on this computer), and the engines of «картинка → 3D-модель» that run the owner's own
ComfyUI schemes (``ui_graph``)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from ...onboarding import engines, pipelines
from ..comfy_workflow import executor, ui_graph


def configure(state_dir: Optional[Path]) -> None:
    engines.configure(state_dir)
    engines.register_executor(executor.EXECUTOR)
    engines.register_executor(ui_graph.EXECUTOR)
    pipelines.register_pack(executor.PACK)
