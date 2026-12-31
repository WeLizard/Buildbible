"""Loop window detection and cosine crossfade trimming for animated GLBs (NumPy)."""
from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from . import checks, glb_utils


def _extract_yaw_vectors(rel: np.ndarray) -> np.ndarray:
    """Return horizontal XZ left-to-right reference vectors (F, 2) for yaw canonicalization."""
    frames, joints, _ = rel.shape
    if joints == 30:
        # SOMA30: LeftLeg (22) - RightLeg (26).
        vec = rel[:, 22, [0, 2]] - rel[:, 26, [0, 2]]
    elif joints >= 4:
        # Pick the widest lateral pair in rest/first frame.
        x0 = rel[0, :, 0]
        i_left = int(np.argmax(x0))
        i_right = int(np.argmin(x0))
        if i_left != i_right and np.linalg.norm(rel[0, i_left] - rel[0, i_right]) > 0.05:
            vec = rel[:, i_left, [0, 2]] - rel[:, i_right, [0, 2]]
        else:
            vec = np.tile(np.array([1.0, 0.0], dtype=np.float64), (frames, 1))
    else:
        vec = np.tile(np.array([1.0, 0.0], dtype=np.float64), (frames, 1))
    return vec


def _unyaw_positions(positions: np.ndarray, roots: np.ndarray) -> np.ndarray:
    """Center at ``roots`` and rotate each frame around Y so its lateral axis aligns with +X."""
    rel = positions - roots[:, None, :]
    vec = _extract_yaw_vectors(rel)
    norms = np.hypot(vec[:, 0], vec[:, 1])
    valid = norms > 1e-4
    angles = np.zeros(len(rel), dtype=np.float64)
    if valid.any():
        angles[valid] = np.arctan2(vec[valid, 1], vec[valid, 0])
        if not valid.all():
            first_valid = int(np.argmax(valid))
            last_ang = angles[first_valid]
            for i in range(len(angles)):
                if valid[i]:
                    last_ang = angles[i]
                else:
                    angles[i] = last_ang

    c = np.cos(angles)[:, None]
    s = np.sin(angles)[:, None]
    out = rel.copy()
    x = rel[..., 0]
    z = rel[..., 2]
    out[..., 0] = x * c + z * s
    out[..., 2] = -x * s + z * c
    return out


def find_best_loop_window(
    positions: np.ndarray,
    roots: np.ndarray,
    fps: int = 30,
    min_s: float = 0.8,
    max_s: float = 4.0,
) -> Dict[str, Any]:
    """Find the (start, length) frame window minimizing yaw-invariant pose and velocity seam."""
    pos = np.asarray(positions, dtype=np.float64)
    rts = np.asarray(roots, dtype=np.float64)
    total = int(pos.shape[0])
    fps = max(1, int(fps))

    min_frames = max(2, int(round(float(min_s) * fps)))
    max_frames = max(min_frames, int(round(float(max_s) * fps)))

    if total < 4 or total - 1 < min_frames:
        return {
            "start_frame": 0,
            "length_frames": max(0, total - 1),
            "score": 0.0,
            "fallback": True,
        }

    unyaw = _unyaw_positions(pos, rts)
    vel = np.empty_like(unyaw)
    vel[1:-1] = (unyaw[2:] - unyaw[:-2]) * (0.5 * fps)
    vel[0] = (unyaw[1] - unyaw[0]) * fps
    vel[-1] = (unyaw[-1] - unyaw[-2]) * fps

    best_score = float("inf")
    best_start = 0
    best_len = min(max_frames, total - 1)
    upper_len = min(max_frames, total - 1)

    for length in range(min_frames, upper_len + 1):
        pos_diff = unyaw[length:] - unyaw[:-length]
        pos_dist = np.linalg.norm(pos_diff, axis=-1).mean(axis=-1)
        vel_diff = vel[length:] - vel[:-length]
        vel_dist = np.linalg.norm(vel_diff, axis=-1).mean(axis=-1)
        scores = pos_dist + 4.0 * vel_dist / float(fps)
        idx = int(np.argmin(scores))
        sc = float(scores[idx])
        if sc < best_score:
            best_score = sc
            best_start = idx
            best_len = length

    return {
        "start_frame": int(best_start),
        "length_frames": int(best_len),
        "score": round(float(best_score), 6),
        "fallback": False,
    }


def _slerp_one(a: np.ndarray, b: np.ndarray, u: float) -> np.ndarray:
    d = float(np.dot(a, b))
    if d < 0.0:
        b = -b
        d = -d
    if d > 0.9995:
        q = a + u * (b - a)
    else:
        th = math.acos(min(1.0, max(-1.0, d)))
        q = (math.sin((1.0 - u) * th) * a + math.sin(u * th) * b) / math.sin(th)
    n = float(np.linalg.norm(q))
    return q / n if n > 1e-12 else np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)


def _sample_channel(
    ts: np.ndarray,
    vals: np.ndarray,
    mode: str,
    query_times: np.ndarray,
    is_rot: bool,
) -> np.ndarray:
    if mode == "CUBICSPLINE":
        vals = vals[1::3]
    out = np.empty((len(query_times), vals.shape[1]), dtype=np.float64)
    for k, t in enumerate(query_times):
        i = int(np.searchsorted(ts, t, side="right") - 1)
        i = max(0, min(i, len(ts) - 1))
        j = min(i + 1, len(ts) - 1)
        if j == i or mode == "STEP" or ts[j] == ts[i]:
            v = vals[i].copy()
        else:
            u = float((min(max(t, ts[0]), ts[-1]) - ts[i]) / (ts[j] - ts[i]))
            v = _slerp_one(vals[i], vals[j], u) if is_rot else (vals[i] + (vals[j] - vals[i]) * u)
        if is_rot:
            n = float(np.linalg.norm(v))
            v = v / n if n > 1e-12 else np.array([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
            if k > 0 and float(np.dot(out[k - 1], v)) < 0.0:
                v = -v
        out[k] = v
    return out


def _blend_rotations(
    vals: np.ndarray,
    pre_vals: Optional[np.ndarray],
    k_blend: int,
) -> np.ndarray:
    """Cosine shortest-arc blend on the tail so ``vals[-1]`` matches ``vals[0]`` cleanly."""
    out = vals.copy()
    n = len(out)
    if k_blend < 1 or n < 3:
        return out
    tail_start = n - 1 - k_blend
    for m in range(k_blend + 1):
        u = float(m) / float(k_blend)
        w = 0.5 * (1.0 - math.cos(math.pi * u))
        target = pre_vals[m] if pre_vals is not None else out[0]
        out[tail_start + m] = _slerp_one(out[tail_start + m], target, w)
        if tail_start + m > 0 and float(np.dot(out[tail_start + m - 1], out[tail_start + m])) < 0.0:
            out[tail_start + m] = -out[tail_start + m]
    return out


def _blend_vectors(
    vals: np.ndarray,
    pre_vals: Optional[np.ndarray],
    k_blend: int,
    *,
    preserve_xz_drift: bool,
) -> np.ndarray:
    """Cosine blend for translation/scale while preserving overall XZ root travel if requested."""
    out = vals.copy()
    n = len(out)
    if k_blend < 1 or n < 3:
        return out
    tail_start = n - 1 - k_blend

    if preserve_xz_drift:
        drift = np.array([out[-1, 0] - out[0, 0], 0.0, out[-1, 2] - out[0, 2]], dtype=np.float64)
        t_frac = np.linspace(0.0, 1.0, n)
        osc = out - np.outer(t_frac, drift)
        if pre_vals is not None:
            dt_step = 1.0 / float(max(n - 1, 1))
            pre_frac = np.linspace(-k_blend * dt_step, 0.0, k_blend + 1)
            osc_pre = pre_vals - np.outer(pre_frac, drift)
        else:
            osc_pre = None
        for m in range(k_blend + 1):
            u = float(m) / float(k_blend)
            w = 0.5 * (1.0 - math.cos(math.pi * u))
            target = osc_pre[m] if osc_pre is not None else osc[0]
            osc[tail_start + m] = (1.0 - w) * osc[tail_start + m] + w * target
        return osc + np.outer(t_frac, drift)

    for m in range(k_blend + 1):
        u = float(m) / float(k_blend)
        w = 0.5 * (1.0 - math.cos(math.pi * u))
        target = pre_vals[m] if pre_vals is not None else out[0]
        out[tail_start + m] = (1.0 - w) * out[tail_start + m] + w * target
    return out


# What a capture tells beside the movement, frame by frame: the points of its video and the face (film_capture.py).
_TOLD = {"filmed": (("at",), ("sure",), ("hands", "L"), ("hands", "R"),
                    ("at_head", "L", "from"), ("at_head", "L", "w"), ("at_head", "R", "from"), ("at_head", "R", "w")),
         "face": (("data",), ("head",), ("at",), ("moves", "data"), ("hand", "data"))}


def _cut_told(more: Dict[str, Any], start_s: float, seconds: float, blend_s: float) -> None:
    """Cut the same window out of what the clip tells of its video, its end going over into the start as the bones do:
    left whole, the face and the comparison with the video would belong to another moment."""
    if "video_start_s" in more:
        more["video_start_s"] = round(float(more["video_start_s"]) + start_s, 4)
    times = more.get("video_times")  # of a finished clip: [[second of the clip, second of its video], …]
    if isinstance(times, list) and len(times) > 1:
        own, film = np.asarray(times, dtype=float).T
        ends = [start_s, start_s + seconds]
        kept = [ends[0], *own[(own > ends[0]) & (own < ends[1])], ends[1]]
        more["video_times"] = [[round(float(t - start_s), 4), round(float(np.interp(t, own, film)), 4)] for t in kept]
    for name, tracks in _TOLD.items():
        one = more.get(name)
        if not isinstance(one, dict):
            continue
        try:
            n, fps = int(one["n"]), float(one["fps"])
            count, k_blend, times = int(round(seconds * fps)) + 1, max(1, int(round(blend_s * fps))), np.arange(n) / fps
            query = start_s + np.arange(count) / fps
            before = start_s + np.arange(-k_blend, 1) / fps if start_s * fps >= k_blend else None
            for path in tracks:
                holder = one
                for key in path[:-1]:
                    holder = holder.get(key) or {}
                if path[-1] not in holder:
                    continue
                rows = np.asarray(holder[path[-1]], dtype=np.float64).reshape(n, -1)
                cut = _sample_channel(times, rows, "LINEAR", query, False)
                lead = _sample_channel(times, rows, "LINEAR", before, False) if before is not None else None
                holder[path[-1]] = np.round(_blend_vectors(cut, lead, k_blend, preserve_xz_drift=False), 4).ravel().tolist()
            one["n"] = count
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            more.pop(name)  # a shape this reader does not know: better nothing than another moment


def trim_and_blend_loop_glb(
    src_glb: Path | str,
    dst_glb: Path | str,
    *,
    fps: int = 30,
    min_s: float = 0.8,
    max_s: float = 4.0,
    blend_frames: int = 8,
) -> Dict[str, Any]:
    """Find best loop window, trim and cosine-crossfade all animation tracks, and write ``dst_glb``."""
    src_path = Path(src_glb)
    dst_path = Path(dst_glb)
    fps = max(1, int(fps))

    src_doc, src_bin = glb_utils.split_glb(src_path.read_bytes())
    anims = src_doc.get("animations") or []
    if not anims:
        raise ValueError("В GLB-файле нет анимации для зацикливания")

    positions, _skel, _dur = glb_utils.sample_glb_skeleton_positions(src_path, fps=fps, max_frames=3600)
    total_frames = int(positions.shape[0])
    seam_before_m = checks.seam(positions)

    win = find_best_loop_window(positions, positions[:, 0], fps=fps, min_s=min_s, max_s=max_s)
    start = int(win["start_frame"])
    length = int(win["length_frames"])
    if length < 3 or total_frames < 4:
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        dst_path.write_bytes(src_path.read_bytes())
        return {
            "applied": False,
            "reason": "клип слишком короткий для обрезки в цикл",
            "start_frame": 0,
            "length_frames": max(0, total_frames - 1),
            "duration_s": round(float(max(0, total_frames - 1)) / float(fps), 4),
            "seam_before_m": round(seam_before_m, 4),
            "seam_after_m": round(seam_before_m, 4),
            "root_speed_mps": 0.0,
        }

    k_blend = max(1, min(int(blend_frames), length // 4))
    query_times = np.arange(start, start + length + 1, dtype=np.float64) / float(fps)
    pre_times = (
        np.arange(start - k_blend, start + 1, dtype=np.float64) / float(fps)
        if start >= k_blend
        else None
    )
    new_times = (np.arange(length + 1, dtype=np.float64) / float(fps)).astype("<f4")

    anim = anims[0]
    nodes = src_doc.get("nodes") or []
    skins = src_doc.get("skins") or []
    root_node: Optional[int] = None
    if skins:
        root_node = skins[0].get("skeleton", skins[0]["joints"][0] if skins[0].get("joints") else None)
    if root_node is None:
        parent_set = {c for n in nodes for c in n.get("children", [])}
        for i in range(len(nodes)):
            if i not in parent_set and "mesh" not in nodes[i]:
                root_node = i
                break

    # Rebuild animation tracks in a clean compacted copy of src_doc.
    work_doc, work_bin = glb_utils.compact_glb_with_animations(src_doc, src_bin, [])
    time_acc = glb_utils._append_accessor(  # noqa: SLF001
        work_bin,
        work_doc,
        new_times.tobytes(),
        component=5126,
        kind="SCALAR",
        count=int(len(new_times)),
        min_vals=[float(new_times[0])],
        max_vals=[float(new_times[-1])],
    )

    new_samplers: List[Dict[str, Any]] = []
    new_channels: List[Dict[str, Any]] = []
    root_positions_out: Optional[np.ndarray] = None

    for ch in anim.get("channels") or []:
        target = ch.get("target") or {}
        node_idx = target.get("node")
        path = target.get("path")
        if node_idx is None or path not in ("translation", "rotation", "scale"):
            continue
        sampler = anim["samplers"][ch["sampler"]]
        ts = glb_utils.read_accessor(src_doc, src_bin, sampler["input"])[:, 0].astype(np.float64)
        vals = glb_utils.read_accessor(src_doc, src_bin, sampler["output"]).astype(np.float64)
        if len(ts) == 0:
            continue
        mode = sampler.get("interpolation", "LINEAR")
        is_rot = path == "rotation"

        sampled = _sample_channel(ts, vals, mode, query_times, is_rot)
        pre_sampled = _sample_channel(ts, vals, mode, pre_times, is_rot) if pre_times is not None else None

        if is_rot:
            blended = _blend_rotations(sampled, pre_sampled, k_blend)
            kind = "VEC4"
        else:
            is_root_trans = path == "translation" and (root_node is None or node_idx == root_node)
            blended = _blend_vectors(sampled, pre_sampled, k_blend, preserve_xz_drift=is_root_trans)
            if is_root_trans and len(blended):
                rest_t = nodes[node_idx].get("translation") or [0.0, 0.0, 0.0]
                blended[:, 0] -= blended[0, 0] - float(rest_t[0])
                blended[:, 2] -= blended[0, 2] - float(rest_t[2])
                root_positions_out = blended.copy()
            kind = "VEC3"

        arr_f32 = np.ascontiguousarray(blended, dtype="<f4")
        out_acc = glb_utils._append_accessor(  # noqa: SLF001
            work_bin,
            work_doc,
            arr_f32.tobytes(),
            component=5126,
            kind=kind,
            count=int(len(arr_f32)),
        )
        new_samplers.append({"input": time_acc, "output": out_acc, "interpolation": "LINEAR"})
        new_channels.append({"sampler": len(new_samplers) - 1, "target": copy.deepcopy(target)})

    for scene in work_doc.get("scenes") or []:
        if isinstance(scene.get("extras"), dict):
            scene["extras"] = copy.deepcopy(scene["extras"])
            _cut_told(scene["extras"], start / float(fps), length / float(fps), k_blend / float(fps))
    work_doc["animations"] = [
        {
            "name": str(anim.get("name") or "LoopClip"),
            "samplers": new_samplers,
            "channels": new_channels,
        }
    ]
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(glb_utils.join_glb(work_doc, work_bin))

    after_pos, _skel2, _dur2 = glb_utils.sample_glb_skeleton_positions(dst_path, fps=fps, max_frames=3600)
    seam_after_m = checks.seam(after_pos)

    duration_s = float(length) / float(fps)
    if root_positions_out is not None and len(root_positions_out) >= 2:
        xz_dist = float(np.linalg.norm(root_positions_out[-1, [0, 2]] - root_positions_out[0, [0, 2]]))
    else:
        xz_dist = float(np.linalg.norm(after_pos[-1, 0, [0, 2]] - after_pos[0, 0, [0, 2]]))
    root_speed_mps = xz_dist / max(duration_s, 1e-6)

    return {
        "applied": True,
        "start_frame": int(start),
        "length_frames": int(length),
        "duration_s": round(duration_s, 4),
        "seam_before_m": round(seam_before_m, 4),
        "seam_after_m": round(seam_after_m, 4),
        "root_speed_mps": round(root_speed_mps, 4),
    }
