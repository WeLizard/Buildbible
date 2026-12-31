"""Runs the UniMate-B3D worker with a damage gate around its motion cleanup (V-116, from the game Bible).

``python unimate_gate.py --b3d-root <UniMate-B3D> --request … --output … --status …`` under the UniMate Python.
The upstream cleanup (self-collisions, ground contact, joint limits) can make a valid motion of a custom rig
worse. Its full report is kept, but the decoded motion stays when a correction is extreme: a joint moves more
than a quarter of the rig, turns more than 65°, or the largest overlap grows. Nothing of the installation is
changed; the replacement lives only in this process.
"""
from __future__ import annotations

import argparse
import math
import runpy
import sys
from pathlib import Path

MAX_MOVE = .25  # of the rig size
MAX_TURN = 65.0  # degrees


def guard_cleanup(positions, rotations, skeleton, ground, cleanup, *options, **named):
    """``options`` are whatever newer upstream versions pass after the ground: they go through untouched."""
    import numpy as np

    cleaned_p, cleaned_r, attempted = cleanup(positions, rotations, skeleton, ground, *options, **named)
    raw_p, raw_r = np.asarray(positions), np.asarray(rotations)
    clean_p, clean_r = np.asarray(cleaned_p), np.asarray(cleaned_r)
    size = float(np.linalg.norm(np.ptp(np.asarray(skeleton["heads"]), axis=0)))
    reasons = []
    if (clean_p.shape != raw_p.shape or clean_r.shape != raw_r.shape
            or not np.isfinite(clean_p).all() or not np.isfinite(clean_r).all()):
        reasons.append("исправление вернуло некорректную геометрию")
        max_move, max_turn = math.inf, math.inf
    else:
        max_move = float(np.linalg.norm(clean_p - raw_p, axis=-1).max())
        relative = clean_r @ raw_r.swapaxes(-1, -2)
        u, _, vt = np.linalg.svd(relative)
        angle = np.arccos(np.clip((np.trace(u @ vt, axis1=-2, axis2=-1) - 1) / 2, -1, 1))
        max_turn = float(np.degrees(angle.max()))
        if max_move > max(size * MAX_MOVE, 1e-4):
            reasons.append(f"смещение суставов {max_move:.3f} больше четверти размера рига")
        if max_turn > MAX_TURN:
            reasons.append(f"поворот суставов {max_turn:.1f}° больше {MAX_TURN:.0f}°")
    before = float(attempted.get("initial_collision_pass", {}).get(
        "maximum_overlap_before", attempted.get("max_penetration_before", 0)))
    after = float(attempted.get("max_penetration_after", 0))
    if after > before + max(size * .01, 1e-5):
        reasons.append("наибольшее пересечение после исправления выросло")
    safety = dict(max_joint_displacement=max_move, max_rotation_change_degrees=max_turn, rig_size=size,
                  attempted_overlap_before=before, attempted_overlap_after=after)
    if reasons:
        reason = "; ".join(reasons)
        report = dict(method="B3D cleanup with damage gate", cleanup_applied=False, reason=reason,
                      safety=safety, attempted=attempted,
                      frames_with_remaining_contacts=int(attempted.get("frames_with_remaining_contacts", 0)),
                      max_penetration_before=before, max_penetration_after=before,
                      ground_contact={"unresolved_contact_frames": 0})
        print("Motion cleanup rejected; keeping decoded motion: " + reason, flush=True)
        return raw_p, raw_r, report
    attempted["cleanup_applied"] = True
    attempted["safety"] = safety
    return clean_p, clean_r, attempted


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--b3d-root", required=True)
    args, worker_args = parser.parse_known_args()
    root = Path(args.b3d_root).resolve()
    worker = root / "backend" / "worker.py"
    if not worker.is_file():
        raise SystemExit(f"UniMate-B3D worker not found: {worker}")
    sys.path.insert(0, str(root / "backend"))
    sys.path.insert(0, str(root))
    import collision
    upstream = collision.cleanup
    collision.cleanup = lambda p, r, s, g=None, *options, **named: guard_cleanup(
        p, r, s, g, upstream, *options, **named)
    sys.argv = [str(worker), *worker_args]
    runpy.run_path(str(worker), run_name="__main__")


if __name__ == "__main__":
    main()
