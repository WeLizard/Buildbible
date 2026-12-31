"""GEM-X video-to-SOMA78 -> SOMA30 skeleton GLB conversion adapter (NumPy, invoked by worker.py)."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from . import glb_utils
from .skeleton import load_skeleton

# Mapping from 30 SOMA30 joints to the 78 world transform slots emitted by SomaFixedGs1BodyAdapter.
SOMA30_IN_SOMA78_INDICES: List[int] = [
    1, 2, 3, 4, 5, 6, 7, 9, 10, 11,
    12, 13, 14, 15, 19, 29, 40, 41, 42, 43,
    47, 57, 68, 69, 70, 71, 73, 74, 75, 76,
]


def _orthonormalize_3x3(mats: np.ndarray) -> np.ndarray:
    """Project (..., 3, 3) rotation matrices onto SO(3) via polar SVD when needed."""
    flat = mats.reshape(-1, 3, 3)
    eye = np.eye(3, dtype=np.float64)[None, ...]
    err = np.max(np.abs(np.swapaxes(flat, -1, -2) @ flat - eye))
    if err <= 1e-5:
        return mats
    u, _s, vt = np.linalg.svd(flat)
    r = u @ vt
    det = np.linalg.det(r)
    neg = det < 0.0
    if neg.any():
        u_fix = u[neg].copy()
        u_fix[:, :, -1] *= -1.0
        r[neg] = u_fix @ vt[neg]
    return r.reshape(mats.shape)


def _matrices_to_quats_xyzw(mats: np.ndarray) -> np.ndarray:
    """Convert (..., 3, 3) rotation matrices to unit (x, y, z, w) quaternions."""
    m = np.asarray(mats, dtype=np.float64)
    shape = m.shape[:-2]
    r = m.reshape(-1, 3, 3)
    n = r.shape[0]
    q = np.empty((n, 4), dtype=np.float64)

    trace = r[:, 0, 0] + r[:, 1, 1] + r[:, 2, 2]
    c0 = trace > 0.0
    c1 = (~c0) & (r[:, 0, 0] >= r[:, 1, 1]) & (r[:, 0, 0] >= r[:, 2, 2])
    c2 = (~c0) & (~c1) & (r[:, 1, 1] >= r[:, 2, 2])
    c3 = (~c0) & (~c1) & (~c2)

    if c0.any():
        s = np.sqrt(np.maximum(trace[c0] + 1.0, 1e-12)) * 2.0
        q[c0, 0] = (r[c0, 2, 1] - r[c0, 1, 2]) / s
        q[c0, 1] = (r[c0, 0, 2] - r[c0, 2, 0]) / s
        q[c0, 2] = (r[c0, 1, 0] - r[c0, 0, 1]) / s
        q[c0, 3] = 0.25 * s
    if c1.any():
        s = np.sqrt(np.maximum(1.0 + r[c1, 0, 0] - r[c1, 1, 1] - r[c1, 2, 2], 1e-12)) * 2.0
        q[c1, 0] = 0.25 * s
        q[c1, 1] = (r[c1, 0, 1] + r[c1, 1, 0]) / s
        q[c1, 2] = (r[c1, 0, 2] + r[c1, 2, 0]) / s
        q[c1, 3] = (r[c1, 2, 1] - r[c1, 1, 2]) / s
    if c2.any():
        s = np.sqrt(np.maximum(1.0 + r[c2, 1, 1] - r[c2, 0, 0] - r[c2, 2, 2], 1e-12)) * 2.0
        q[c2, 0] = (r[c2, 0, 1] + r[c2, 1, 0]) / s
        q[c2, 1] = 0.25 * s
        q[c2, 2] = (r[c2, 1, 2] + r[c2, 2, 1]) / s
        q[c2, 3] = (r[c2, 0, 2] - r[c2, 2, 0]) / s
    if c3.any():
        s = np.sqrt(np.maximum(1.0 + r[c3, 2, 2] - r[c3, 0, 0] - r[c3, 1, 1], 1e-12)) * 2.0
        q[c3, 0] = (r[c3, 0, 2] + r[c3, 2, 0]) / s
        q[c3, 1] = (r[c3, 1, 2] + r[c3, 2, 1]) / s
        q[c3, 2] = 0.25 * s
        q[c3, 3] = (r[c3, 1, 0] - r[c3, 0, 1]) / s

    norms = np.maximum(np.linalg.norm(q, axis=-1, keepdims=True), 1e-12)
    q = q / norms
    return q.reshape(*shape, 4)


def world_transforms78_to_soma30(
    transforms_w: np.ndarray,
    rest_transforms_w: np.ndarray,
    soma30_parents: List[int],
) -> Tuple[np.ndarray, np.ndarray]:
    """Convert SOMA78 world transform matrices (T, 78, 4, 4) to SOMA30 roots and local xyzw rotations."""
    tw = np.asarray(transforms_w, dtype=np.float64)
    if tw.ndim == 5 and tw.shape[0] == 1:
        tw = tw[0]
    if tw.ndim != 4 or tw.shape[1] < 77 or tw.shape[2:] != (4, 4):
        raise ValueError(f"Ожидалась форма transforms_w (T, 78, 4, 4), получено {tw.shape}")

    rw = np.asarray(rest_transforms_w, dtype=np.float64)
    while rw.ndim > 3 and rw.shape[0] == 1:
        rw = rw[0]
    if rw.ndim != 3 or rw.shape[1:] != (4, 4) or rw.shape[0] < 77:
        raise ValueError(f"Ожидалась форма rest_transforms_w (78, 4, 4), получено {rw.shape}")

    if len(soma30_parents) != len(SOMA30_IN_SOMA78_INDICES):
        raise ValueError("Длина soma30_parents должна быть равна 30")

    idx78 = np.asarray(SOMA30_IN_SOMA78_INDICES, dtype=np.int64)
    frames = tw.shape[0]
    joints = len(idx78)

    w_rest_rot = _orthonormalize_3x3(rw[idx78, :3, :3])  # (30, 3, 3)
    w_anim_rot = _orthonormalize_3x3(tw[:, idx78, :3, :3])  # (T, 30, 3, 3)
    r_world_delta = w_anim_rot @ np.swapaxes(w_rest_rot, -1, -2)[None, ...]  # (T, 30, 3, 3)

    roots = tw[:, idx78[0], :3, 3].astype(np.float32)

    r_local = np.empty((frames, joints, 3, 3), dtype=np.float64)
    for j, parent in enumerate(soma30_parents):
        if parent < 0:
            r_local[:, j] = r_world_delta[:, j]
        else:
            r_local[:, j] = np.swapaxes(r_world_delta[:, parent], -1, -2) @ r_world_delta[:, j]

    r_local = _orthonormalize_3x3(r_local)
    quats = _matrices_to_quats_xyzw(r_local)

    # Enforce temporal hemisphere continuity per joint so SLERP never flips the long way around.
    for t in range(1, frames):
        dots = np.sum(quats[t] * quats[t - 1], axis=-1)
        flip = dots < 0.0
        if flip.any():
            quats[t, flip] *= -1.0

    return roots, quats.astype(np.float32)


_EXTRACT_SOMA78_CODE = r"""
import json
import sys
from pathlib import Path
import numpy as np
import torch

repo = Path(sys.argv[1])
soma_assets = Path(sys.argv[2])
raw_pt = Path(sys.argv[3])
out_dir = Path(sys.argv[4])
sys.path.insert(0, str(repo))

from gem.common.soma import SomaFixedGs1BodyAdapter, SomaRuntimeConfig

raw = torch.load(raw_pt, map_location="cpu", weights_only=False)
params = dict(raw["pred_soma_params_global"])
length = int(torch.as_tensor(raw.get("length", params["body_pose"].shape[1])).item())

def trim_param(v):
    if not isinstance(v, torch.Tensor):
        return v
    if v.ndim >= 2 and v.shape[1] >= length:
        return v[:, :length].to(dtype=torch.float32, device="cpu")
    return v.to(dtype=torch.float32, device="cpu")

trimmed = {
    k: trim_param(params[k])
    for k in ("global_orient", "body_pose", "identity_coeffs", "scale_params", "transl")
    if k in params
}
adapter = SomaFixedGs1BodyAdapter(SomaRuntimeConfig(data_root=soma_assets, device="cpu", mode="torch"))
with torch.inference_mode():
    out_anim = adapter(**trimmed, return_joints_only=True)
    out_rest = adapter(
        global_orient=torch.zeros(1, 1, 3),
        body_pose=torch.zeros(1, 1, 76, 3),
        identity_coeffs=torch.zeros(1, 1, 128),
        scale_params=torch.ones(1, 1, 57),
        transl=torch.zeros(1, 1, 3),
        return_joints_only=True,
    )

np.save(out_dir / "transforms_w.npy", out_anim["transforms"][0, :length].cpu().numpy().astype(np.float32))
np.save(out_dir / "rest_transforms_w.npy", out_rest["transforms"][0, 0].cpu().numpy().astype(np.float32))
fps_val = 30
if isinstance(raw.get("video"), dict) and raw["video"].get("fps"):
    fps_val = int(round(float(raw["video"]["fps"])))
(out_dir / "meta.json").write_text(json.dumps({"frames": length, "fps": fps_val}), encoding="utf-8")
"""


def _run_subprocess(cmd: List[str], *, cwd: Path, timeout: int = 3600) -> subprocess.CompletedProcess[str]:
    kwargs: Dict[str, Any] = {
        "cwd": str(cwd),
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "encoding": "utf-8",
        "errors": "replace",
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(cmd, **kwargs)


def run_gemx_video(
    gemx_python: Path,
    repo: Path,
    config: Path,
    soma_assets: Path,
    video: Path,
    out_glb: Path,
    *,
    camera_mode: str = "background",
    start_s: float = 0.0,
    duration_s: Optional[float] = None,
    device: Optional[str] = None,
    clip_name: str = "GEMXMotion",
    progress_cb=None,
) -> Dict[str, Any]:
    """Run GEM-X ``predict.py motion-video`` and convert SOMA78 outputs into a SOMA30 GLB."""
    predict_py = Path(repo) / "scripts" / "predict.py"
    if not predict_py.is_file():
        raise ValueError(f"В папке репозитория GEM-X отсутствует scripts/predict.py: {repo}")

    chosen_device = device
    if not chosen_device:
        probe = _run_subprocess(
            [str(gemx_python), "-c", "import torch; print('cuda' if torch.cuda.is_available() else 'cpu')"],
            cwd=repo,
            timeout=30,
        )
        chosen_device = "cuda" if probe.returncode == 0 and probe.stdout.strip().endswith("cuda") else "cpu"

    with tempfile.TemporaryDirectory(prefix="bb-gemx-") as tmp:
        work = Path(tmp)
        raw_pt = work / "gemx_pred.pt"
        cmd = [
            str(gemx_python),
            str(predict_py),
            "motion-video",
            "--task",
            "body",
            "--input",
            str(video),
            "--config",
            str(config),
            "--soma-assets",
            str(soma_assets),
            "--camera-mode",
            str(camera_mode),
            "--device",
            str(chosen_device),
            "--start",
            str(max(0.0, float(start_s))),
        ]
        if duration_s is not None and float(duration_s) > 0:
            cmd.extend(["--duration", str(min(60.0, float(duration_s)))])
        cmd.extend(["--postprocess", "--output", str(raw_pt)])

        if progress_cb:
            progress_cb(0.15, f"Запуск GEM-X ({chosen_device}, {camera_mode})")
        proc = _run_subprocess(cmd, cwd=repo, timeout=3600)
        if proc.returncode != 0 or not raw_pt.is_file():
            tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-500:]
            raise ValueError(f"GEM-X завершился с ошибкой: {tail or f'код {proc.returncode}'}")

        if progress_cb:
            progress_cb(0.68, "Вычисление мировых матриц SOMA78 и конвертация в SOMA30")
        ext_proc = _run_subprocess(
            [
                str(gemx_python),
                "-c",
                _EXTRACT_SOMA78_CODE,
                str(repo),
                str(soma_assets),
                str(raw_pt),
                str(work),
            ],
            cwd=repo,
            timeout=600,
        )
        if ext_proc.returncode != 0 or not (work / "transforms_w.npy").is_file():
            tail = ((ext_proc.stdout or "") + "\n" + (ext_proc.stderr or "")).strip()[-500:]
            raise ValueError(f"Не удалось извлечь матрицы SOMA78 из GEM-X: {tail or f'код {ext_proc.returncode}'}")

        transforms_w = np.load(work / "transforms_w.npy")
        rest_w = np.load(work / "rest_transforms_w.npy")
        meta = json.loads((work / "meta.json").read_text(encoding="utf-8"))
        fps_val = int(meta.get("fps") or 30)

    skel = load_skeleton("soma30")
    roots, rotations = world_transforms78_to_soma30(transforms_w, rest_w, skel.parents)
    glb_utils.write_skeleton_glb(out_glb, roots, rotations, skel, fps=fps_val, clip_name=clip_name)
    return {
        "frames": int(roots.shape[0]),
        "fps": fps_val,
        "device": chosen_device,
        "camera_mode": camera_mode,
    }
