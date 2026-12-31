"""Run one local ARDY-SOMA take. The launcher owns the request and all paths."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path


def _numeric(data, shape):
    if not shape:
        if type(data) not in (int, float) or not math.isfinite(data) or abs(data) > 1000:
            raise ValueError("Нужны конечные координаты в метрах и углы в радианах")
        return float(data)
    if not isinstance(data, list) or len(data) != shape[0]:
        raise ValueError("У ограничения неверное число кадров, костей или координат")
    return [_numeric(x, shape[1:]) for x in data]


def constraints(data, count):
    if not isinstance(data, list) or len(data) > 32:
        raise ValueError("Нужен список ограничений ARDY (до 32 дорожек)")
    result, occupied = [], set()
    for c in data:
        if not isinstance(c, dict) or c.get("type") not in ("root2d", "fullbody", "left-hand", "right-hand", "left-foot", "right-foot"):
            raise ValueError("Задай корень, позу тела, кисть или стопу в формате ARDY")
        ids = c.get("frame_indices")
        if not isinstance(ids, list) or not ids or any(type(i) is not int or not 0 <= i < count for i in ids) or sorted(set(ids)) != ids:
            raise ValueError("Кадры ограничения должны возрастать и входить в дубль")
        kind = c["type"]
        for i in ids:
            if (kind, i) in occupied or ("fullbody", i) in occupied or kind == "fullbody" and any(n == i for _, n in occupied):
                raise ValueError(f"Два ограничения на одну кость в кадре {i}")
            occupied.add((kind, i))
        item = {"type": kind, "frame_indices": ids}
        if kind == "root2d" or "root_2d" in c:
            item["root_2d"] = _numeric(c.get("root_2d"), (len(ids), 2))
        if kind == "root2d" and "global_root_heading" in c:
            item["global_root_heading"] = _numeric(c["global_root_heading"], (len(ids), 2))
        if kind != "root2d":
            item["root_positions"] = _numeric(c.get("root_positions"), (len(ids), 3))
            item["local_joints_rot"] = _numeric(c.get("local_joints_rot"), (len(ids), 30, 3))
        if set(c) - item.keys():
            raise ValueError("Неподдерживаемое поле ограничения ARDY. Проверь имена полей")
        result.append(item)
    return result


def validated(ask):
    text = ask.get("prompt")
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 500:
        raise ValueError("Для ARDY нужно описание движения до 500 знаков")
    frames, seed = ask.get("frames", 60), ask.get("seed", 7)
    if type(frames) is not int or not 30 <= frames <= 300 or type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError("Укажи от 30 до 300 кадров и неотрицательный seed до 2147483647")
    return dict(prompt=text.strip(), frames=frames, seed=seed, constraints=constraints(ask.get("constraints", []), frames))


def generate(home, work, ask):
    import numpy as np
    import torch
    from ardy.constraints import load_constraints_lst
    from ardy.model import load_model
    from ardy.postprocess import post_process_motion
    from ardy.motion_rep.tools import length_to_mask
    from ardy.tools import seed_everything
    from ardy_lite import ArdyLiteEncoder

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from kimodo_full import quaternions

    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    encoder = ArdyLiteEncoder.from_pretrained(str(home / "reader"), device="cpu", dtype=torch.float32)
    model = load_model("soma", device="cpu", text_encoder=encoder, checkpoints_dir=str(home / "models"))
    spec = json.loads((Path(__file__).parent / "skeletons/soma30.json").read_text("utf-8"))
    if list(model.skeleton.bone_order_names) != spec["names"] or model.motion_rep.fps != 30:
        raise ValueError("Порядок костей или частота ARDY отличаются от SOMA30 ББ")
    n = ask["frames"]
    lengths = torch.tensor([n])
    rules = load_constraints_lst(ask["constraints"], model.skeleton)
    observed = mask = None
    if rules:
        observed, mask = model.motion_rep.create_conditions_from_constraints_batched(
            rules, lengths, to_normalize=True, device="cpu")
    seed_everything(ask["seed"])
    stride = model.num_frames_per_token
    with torch.no_grad():
        motion = model([ask["prompt"]], n, num_denoising_steps=int(model.diffusion.num_base_steps),
                       pad_mask=length_to_mask(lengths), first_heading_angle=torch.zeros(1),
                       motion_mask=mask, observed_motion=observed, cfg_weight=(2., 2.),
                       crop_history_length=(300 - model.gen_horizon_len) // stride * stride)
        output = model.motion_rep.inverse(motion, is_normalized=True)
        output.update(post_process_motion(output["local_rot_mats"], output["root_positions"],
                                          output["foot_contacts"], model.skeleton, constraint_lst=rules or None))
    roots = output["root_positions"][0].cpu().numpy()
    turns = quaternions(output["local_rot_mats"][0].cpu().numpy())
    if roots.shape != (n, 3) or turns.shape != (n, 30, 4) or not np.isfinite(roots).all() or not np.isfinite(turns).all():
        raise ValueError("Не все кадры ARDY доступны")
    from scipy.spatial.transform import Rotation
    axes = Rotation.from_quat(turns.reshape(-1, 4)).as_rotvec().reshape(n, 30, 3)
    (work / "poses.json").write_text(json.dumps({"root_positions": roots.round(6).tolist(),
        "local_joints_rot": axes.round(6).tolist()}, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    roots.astype("<f4").tofile(work / "root_positions.f32")
    turns.astype("<f4").tofile(work / "local_rotations_xyzw.f32")


if __name__ == "__main__":
    folder = Path(sys.argv[2])
    try:
        generate(Path(sys.argv[1]), folder, validated(json.loads((folder / "request.json").read_text("utf-8"))))
    except (ValueError, RuntimeError, ImportError, FileNotFoundError) as exc:
        reason = "Отсутствует модуль ARDY" if isinstance(exc, ImportError) else (
            "Нет локальных весов ARDY или кодировщика" if isinstance(exc, FileNotFoundError) else str(exc))
        (folder / "reason.txt").write_text(reason[:300], encoding="utf-8")
        raise
