"""What is wrong with a finished clip: feet that slide or sink, jumps, joints past their limit, the seam of a cycle.

The looking itself is done by the check of the screen (``ui/bench/performer.mjs``), started in Node by ``take_cli.mjs``
with ``look``: the owner on the stand, the tiles of a capture and an agent get the same findings for the same clip. It
knows any figure that stands on legs, a cycle walked in place and a body that fell. Here is what the report of a clip
says about them, and what it says when nobody could look.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

VERSION = 3
SEAM_M = 0.05
SCRIPT = Path(__file__).resolve().parent / "take_cli.mjs"
OLDEST_NODE = 20
NODE = {"id": "node", "kind": "program", "find": {"commands": ["node"], "paths": {
    "windows": ["%ProgramFiles%/nodejs/node.exe", "?:/nodejs/node.exe"],
    "linux": ["/usr/bin/node", "/usr/local/bin/node"],
    "darwin": ["/opt/homebrew/bin/node", "/usr/local/bin/node"]}}}
NEEDS_NODE = f"не найден Node.js {OLDEST_NODE} или новее: движение проверяет тот же код, что и экран"


def seam(positions: Any) -> float:
    """How far the pose of the last frame is from the first one, metres on average over the joints."""
    import numpy as np

    rel = np.asarray(positions, dtype=float)
    rel = rel - rel[:, :1]
    return float(np.mean(np.linalg.norm(rel[-1] - rel[0], axis=-1)))


def _marker(found: Dict[str, Any]) -> Dict[str, Any]:
    first, last = found["from_frame"], found["to_frame"]
    where = f"кадр {first}" if first == last else f"кадры {first}–{last}"
    return {"frame": found["worst_frame"], "kind": found["kind"], "text": f"{found['what']}, {where}"}


def report(positions: Any, looked: Dict[str, Any]) -> Dict[str, Any]:
    """``looked`` is the report of ``take_cli.mjs`` or ``{"why": …}`` when the clip was not looked over: then the report
    says so instead of an empty list, which would read as a clean clip."""
    apart = seam(positions)
    findings: List[Dict[str, Any]] = looked.get("findings") or []
    out: Dict[str, Any] = {"version": VERSION, "checked": "why" not in looked}
    if "why" in looked:
        out["why"] = looked["why"]
    if looked.get("like_video") is not None:
        out["like_video"] = looked["like_video"]
    if looked.get("hints"):  # where it is lifeless though nothing is wrong: apart from the findings, or a clean clip would count as a bad one
        out["hints"] = looked["hints"]
    return {**out, "findings": findings, "markers": [_marker(f) for f in findings],
            "loop_seam_m": round(apart, 3), "loop_ok": apart <= SEAM_M}
