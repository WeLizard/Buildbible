"""The whole Kimodo with a light text reader: a movement of a human body by words, or a stretch of one made anew.

Runs in Kimodo's own Python (``python -I kimodo_full.py request.json``), so it imports nothing of BuildBible. Movements go
in and out as the streams of ``glb_utils.read_streams``: root places and turns of the bones on their parents, the 30
joints of SOMA, 30 frames a second.

With ``context`` in the request the folder holds a stretch of a movement as it stands: the frames of ``free`` (the first
and the last one that may change) are made anew by the words, the frames around them are held, and so are the joints named
in ``hold`` on every frame. Several takes are made at once and the one that meets its neighbours best is given.

The model reads prompts through ``adapter``: a small reader (Qwen3 0.6B) taught to answer like the big one of Kimodo.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

FPS = 30
MOST = 300  # frames of one movement the model was taught on
NEAR = .03  # metres: takes whose ends are this close to the best one end as well


def say(share: float, text: str) -> None:
    print(json.dumps({"progress": round(share, 3), "say": text}, ensure_ascii=False), flush=True)


def load(settings: dict, device: str):
    """The motion model with the light reader of prompts; everything is read from the disk of this computer."""
    import importlib.util

    from omegaconf import OmegaConf

    from kimodo.model.loading import instantiate_from_dict

    home = Path(settings["model"])
    conf = OmegaConf.merge(OmegaConf.load(home / "config.yaml"), {"checkpoint_dir": str(home)})
    conf = OmegaConf.to_container(conf, resolve=True)
    conf.pop("checkpoint_dir")
    conf["text_encoder"] = None
    model = instantiate_from_dict(conf, overrides={"device": device})

    adapter = Path(settings["adapter"])
    spec = importlib.util.spec_from_file_location("kimodo_qwen_encoder", adapter / "kimodo_qwen_encoder.py")
    assert spec and spec.loader
    reader: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    # the adapter names its base model on the net; here it lies in a folder
    read = reader.AutoTokenizer.from_pretrained, reader.AutoModel.from_pretrained
    text = str(settings["text"])
    reader.AutoTokenizer = type("Tokenizer", (), {"from_pretrained": staticmethod(lambda _, **named: read[0](text, **named))})
    reader.AutoModel = type("Model", (), {"from_pretrained": staticmethod(lambda _, **named: read[1](text, **named))})
    model.eval()
    model.text_encoder = reader.QwenKimodoEncoder.from_pretrained(adapter, device=device, quant="bf16" if device == "cuda" else None)
    if device == "cuda":
        import torch

        # only the counting goes in half precision: the adapter's own helper halves the model's table of measures too, and
        # held frames would then stand a little beside their places
        model.denoiser = reader._AutocastDenoiser(model.denoiser, torch.bfloat16)
    return model


def streams(folder: Path, joints: int):
    import numpy as np

    roots = np.fromfile(folder / "root_positions.f32", dtype="<f4").reshape(-1, 3)
    turns = np.fromfile(folder / "local_rotations_xyzw.f32", dtype="<f4").reshape(len(roots), joints, 4)
    return roots, turns


def matrices(xyzw):
    """Unit quaternions (x, y, z, w) as matrices."""
    import torch

    x, y, z, w = torch.nn.functional.normalize(xyzw, dim=-1).unbind(-1)
    rows = [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
            2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
            2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]
    return torch.stack(rows, -1).reshape(*xyzw.shape[:-1], 3, 3)


def quaternions(m):
    """Matrices as quaternions (x, y, z, w); neighbours in time keep one sign."""
    import numpy as np
    from scipy.spatial.transform import Rotation

    shape = m.shape[:-2]
    q = Rotation.from_matrix(np.asarray(m, dtype=np.float64).reshape(-1, 3, 3)).as_quat().reshape(*shape, 4)
    for f in range(1, len(q)):
        q[f][(q[f] * q[f - 1]).sum(-1) < 0] *= -1
    return q


def about_up(angle: float, device):
    import torch

    c, s = math.cos(angle), math.sin(angle)
    return torch.tensor([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], device=device, dtype=torch.float32)


class Held:
    """The given joints are where they are on the given frames: the pose around a stretch, or a body whose arm alone is
    made anew. Kimodo knows a whole pose or named ends of the body; here any joints are held on any frames."""

    name = "held"

    def __init__(self, skeleton, frames, joints, positions, turns, path, heading):
        self.skeleton, self.frames, self.joints = skeleton, frames, joints
        self.positions, self.turns, self.path, self.heading = positions, turns, path, heading

    def update_constraints(self, data: dict, index: dict) -> None:
        import torch

        frames, joints = self.frames, self.joints
        pairs = torch.stack([frames.repeat_interleave(len(joints)), joints.repeat(len(frames))], dim=1)
        data["global_joints_positions"].append(self.positions[frames][:, joints].reshape(-1, 3))
        index["global_joints_positions"].append(pairs)
        data["global_joints_rots"].append(self.turns[frames][:, joints].reshape(-1, 3, 3))
        index["global_joints_rots"].append(pairs)
        if int(self.skeleton.root_idx) not in joints.tolist():
            return
        data["smooth_root_2d"].append(self.path[frames])
        index["smooth_root_2d"].append(frames)
        data["root_y_pos"].append(self.positions[frames, self.skeleton.root_idx, 1])
        index["root_y_pos"].append(frames)
        data["global_root_heading"].append(self.heading[frames])
        index["global_root_heading"].append(frames)


def anew(model, ask: dict, folder: Path):
    """The stretch of the movement in ``folder`` made anew: (roots, turns on the parents, what is known of the takes)."""
    import torch
    from kimodo.constraints import compute_global_heading
    from kimodo.motion_rep.smooth_root import get_smooth_root_pos

    skeleton, device = model.skeleton, model.device
    names = skeleton.bone_order_names
    roots, turns = streams(folder, len(names))
    count, (first, last) = len(roots), ask["free"]
    if not (0 <= first < last < count and count <= MOST):
        raise ValueError(f"кусок {first}–{last} не помещается в {count} кадров")
    roots = torch.tensor(roots, device=device)
    local = matrices(torch.tensor(turns, device=device))
    # the model begins every movement in the middle of the floor with the face along +Z
    _, posed, _ = skeleton.fk(local, roots)
    heading = compute_global_heading(posed, skeleton)[0]
    turn = about_up(-math.atan2(float(heading[1]), float(heading[0])), device)
    from_here = roots[0] * torch.tensor([1.0, 0.0, 1.0], device=device)
    roots = (roots - from_here) @ turn.T
    local[:, skeleton.root_idx] = turn @ local[:, skeleton.root_idx]
    world, posed, _ = skeleton.fk(local, roots)
    path = get_smooth_root_pos(roots[None])[0][:, [0, 2]]
    look = compute_global_heading(posed, skeleton)

    around = [f for f in range(count) if f <= first and ask["before"] or f >= last and ask["after"]]
    everything = torch.arange(len(names), device=device)
    held = [Held(skeleton, torch.tensor(around, device=device), everything, posed, world, path, look)] if around else []
    kept = [names.index(n) for n in ask.get("hold") or []]
    if kept:
        held.append(Held(skeleton, torch.arange(count, device=device), torch.tensor(kept, device=device), posed, world, path, look))

    takes = max(1, int(ask.get("takes") or 1))
    # one more is made without words: what the body would do here by itself
    prompts = [ask["prompt"]] * takes + ([""] if takes > 1 else [])
    made, places = generate(model, prompts, [count] * len(prompts), ask, constraint_lst=[held] * len(prompts) if held else [])
    _, there, _ = skeleton.fk(made.reshape(-1, *made.shape[2:]), places.reshape(-1, 3))
    there = there.reshape(len(prompts), count, len(names), 3)
    # how far each take is from the frames it has to meet: at them and in the step to the next one
    edges = [f for f, on in ((first, ask["before"]), (last, ask["after"])) if on]
    apart, told = [0.0] * takes, [0.0] * takes
    if edges:
        far = (there[:takes, edges] - posed[edges]).norm(dim=-1).mean((1, 2))
        speed = torch.stack([((there[:takes, f + s] - there[:takes, f]) - (posed[f + s] - posed[f])).norm(dim=-1).mean(-1)
                             for f in edges for s in (-1, 1) if 0 <= f + s < count and (f + s <= first or f + s >= last)] or [far * 0]).mean(0)
        apart = (far + 3 * speed).tolist()
    if takes > 1:
        asked = [names.index(n) for n in ask.get("moves") or names]
        told = (there[:takes, first:last][:, :, asked] - there[takes, first:last][:, asked]).norm(dim=-1).mean((1, 2)).tolist()
    # the ends are brought together afterwards, so of the takes that end about as well the one that heeds the words is taken
    best = max((i for i in range(takes) if apart[i] <= min(apart) + NEAR), key=told.__getitem__)
    back = turn.T
    local, roots = made[best].clone(), places[best]
    local[:, skeleton.root_idx] = back @ local[:, skeleton.root_idx]
    roots = roots @ back.T + from_here
    return roots, local, {"apart_cm": [round(a * 100, 1) for a in apart], "by_words_cm": [round(t * 100, 1) for t in told], "taken": best}


def generate(model, prompts, frames, ask: dict, **named):
    """Turns on the parents and root places of every take, on the 30 joints the model itself counts in."""
    import torch

    torch.manual_seed(int(ask.get("seed") or 0))
    steps = int(ask.get("steps") or 100)

    def bar(indices):
        for n, i in enumerate(indices):
            if n % 5 == 0:
                say(0.3 + 0.6 * n / len(indices), "Kimodo делает движение")
            yield i

    with torch.inference_mode():
        out = model(prompts, frames, steps, cfg_weight=ask.get("guidance") or [2.0, 2.0], progress_bar=bar, **named)
        local = out["local_rot_mats"]
        if local.shape[-3] != len(model.skeleton.bone_order_names):
            local = local[..., model.skeleton.get_skel_slice(model.skeleton.somaskel77), :, :]
    return local.float().clone(), out["root_positions"].float().clone()


def by_words(model, ask: dict):
    """A movement by one description or by several, one after another."""
    prompts, frames = [s["prompt"] for s in ask["steps_of"]], [int(s["frames"]) for s in ask["steps_of"]]
    if any(not 2 <= n <= MOST for n in frames):
        raise ValueError(f"шаг движения — от 2 до {MOST} кадров")
    many = len(prompts) > 1
    local, roots = generate(model, prompts if many else prompts[0], frames if many else frames[0], ask,
                            **({"multi_prompt": True, "num_transition_frames": int(ask.get("transition") or 10), "num_samples": 1} if many else {}))
    return (roots[0], local[0], {}) if local.dim() == 5 else (roots, local, {})


def main() -> int:
    ask = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    settings, out = ask["settings"], Path(ask["out"])
    sys.path.insert(0, str(settings["code"]))
    say(0.02, "Загружаю Kimodo")
    import numpy as np
    import torch

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = load(settings, device)
    say(0.28, "Kimodo делает движение")
    folder = ask.get("context")
    roots, local, told = anew(model, ask, Path(folder)) if folder else by_words(model, ask)
    roots, turns = roots.cpu().numpy(), quaternions(local.cpu().numpy())
    if not (np.isfinite(roots).all() and np.isfinite(turns).all()):
        raise ValueError("Kimodo вернул нечисловое движение")
    out.mkdir(parents=True, exist_ok=True)
    roots.astype("<f4").tofile(out / "root_positions.f32")
    turns.astype("<f4").tofile(out / "local_rotations_xyzw.f32")
    say(1.0, "Движение готово")
    print(json.dumps({"frames": len(roots), "device": device, **told}), flush=True)
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:  # the last line tells the Studio what went wrong, the log keeps the trace
        import traceback

        traceback.print_exc()
        print(json.dumps({"error": str(exc)[:400] or type(exc).__name__}, ensure_ascii=False), flush=True)
        code = 1
    raise SystemExit(code)
