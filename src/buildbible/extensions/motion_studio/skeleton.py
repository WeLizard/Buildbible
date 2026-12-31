"""Skeleton specifications for motion sources (joint names, parents, rest offsets)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent / "skeletons"
_SKELETON_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


@dataclass(frozen=True)
class Skeleton:
    key: str
    names: list[str]
    parents: list[int]
    offsets: np.ndarray
    hips: tuple[int, ...]
    end_effectors: tuple[int, ...]


def load_skeleton(key: str = "soma30") -> Skeleton:
    """Load a bundled skeleton specification by identifier."""
    if not isinstance(key, str) or not _SKELETON_KEY.match(key):
        raise ValueError(f"Invalid skeleton key: {key!r}")
    path = HERE / f"{key}.json"
    if not path.is_file():
        raise KeyError(key)
    data = json.loads(path.read_text(encoding="utf-8"))
    return Skeleton(
        key=str(data["key"]),
        names=[str(n) for n in data["names"]],
        parents=[int(p) for p in data["parents"]],
        offsets=np.asarray(data["offsets"], dtype=float),
        hips=tuple(int(i) for i in data["hips"]),
        end_effectors=tuple(int(i) for i in data["end_effectors"]),
    )
