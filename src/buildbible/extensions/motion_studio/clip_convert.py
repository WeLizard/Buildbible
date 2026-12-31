"""Clips of other programs as GLB: Motion Studio works with GLB, capture programs and tracker suits leave FBX or BVH."""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from subprocess import TimeoutExpired
from typing import Optional

from ...onboarding import proctree

SCRIPT = Path(__file__).resolve().with_name("clip_convert_blender.py")
CONVERTED = (".fbx", ".bvh")
FORMATS = (".glb", *CONVERTED)
NEEDS_BLENDER = ("Клип в формате FBX или BVH переводит Blender, а он не настроен "
                 "(buildbible runtime set blender exe=<путь к blender>)")


def as_glb(clip: Path, target: Path, blender: Optional[Path], *, name: str = "Clip", timeout: int = 600) -> Path:
    """Put ``clip`` at ``target`` as a GLB: a GLB is copied as it is, FBX and BVH go through Blender."""
    suffix = clip.suffix.lower()
    if suffix not in FORMATS:
        raise ValueError(f"Клип {clip.name}: понимаю {', '.join(FORMATS)}")
    if suffix == ".glb":
        if clip.resolve() != target.resolve():
            shutil.copy2(clip, target)
        return target
    if blender is None:
        raise ValueError(NEEDS_BLENDER)
    tree = proctree.Tree([str(blender), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(SCRIPT), "--",
                          str(clip), str(target), name], os.getcwd(), dict(os.environ))
    try:
        said_out, said_err = tree.proc.communicate(timeout=timeout)
    except TimeoutExpired:
        raise ValueError(f"Blender переводил {clip.name} дольше {timeout} секунд и остановлен") from None
    finally:
        if tree.proc.poll() is None:
            tree.kill(grace=1.0)
        tree.close()
    if tree.proc.returncode != 0 or not target.is_file():
        lines = [ln.strip() for ln in (said_out + b"\n" + said_err).decode("utf-8", "replace").splitlines() if ln.strip()]
        said = next((ln.split(":", 1)[1].strip() for ln in lines if ln.startswith("CLIP_CONVERT:")), None)
        raise ValueError(f"Blender не перевёл {clip.name} в GLB: {said or ' | '.join(lines[-3:])[:400]}")
    return target
