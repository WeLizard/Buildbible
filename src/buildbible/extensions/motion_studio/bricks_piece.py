"""MotionBricks between two moments of a movement: the body goes from one to the other by itself, no words are needed.

Runs in a Python that has numpy and ONNX Runtime (``python -I bricks_piece.py request.json``), so it imports nothing of
BuildBible. It works on the processor: a stretch takes seconds and the video card stays free. Movements go in and out as the
streams of ``glb_utils.read_streams``: root places and turns of the bones on their parents, the 30 joints of SOMA, 30
frames a second.

The network counts the turns of the joints from a rest where every bone lies along its own X (``along_x`` of the body), not
from a figure with its arms out, as the streams do.

The network sees four poses before the stretch and four after it, and gives 24 to 64 frames in steps of four, those eight
among them. The nearest length is asked for and played a little slower or faster, so that it fills the stretch exactly.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

FPS = 30
TOKEN = 4  # frames in one step of the network, and poses it is given on each side
TOKENS = range(6, 17)
EDGE = TOKEN - 1  # frames of the answer that stand before the last given pose, and as many after the first one to come


def say(share: float, text: str) -> None:
    print(json.dumps({"progress": round(share, 3), "say": text}, ensure_ascii=False), flush=True)


# ---- turns: quaternions x, y, z, w -----------------------------------------------------------------------------------

def unit(q):
    return q / np.maximum(1e-12, np.linalg.norm(q, axis=-1, keepdims=True))


def times(a, b):
    ax, ay, az, aw = np.moveaxis(a, -1, 0)
    bx, by, bz, bw = np.moveaxis(b, -1, 0)
    return np.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], -1)


def back(q):
    return q * np.array([-1.0, -1.0, -1.0, 1.0])


def turned(q, v):
    u, w = q[..., :3], q[..., 3:]
    t = 2 * np.cross(u, v)
    return v + w * t + np.cross(u, t)


def between(a, b, k):
    """From ``a`` (k = 0) to ``b`` (k = 1) the short way."""
    dot = np.sum(a * b, -1, keepdims=True)
    b, dot = np.where(dot < 0, -b, b), np.clip(np.abs(dot), 0, 1)
    angle = np.arccos(dot)
    sine = np.maximum(1e-6, np.sin(angle))
    return unit(np.where(angle < 1e-3, a + (b - a) * k, (np.sin((1 - k) * angle) * a + np.sin(k * angle) * b) / sine))


def from_axes(x, y):
    """The turn whose first two columns these are, made square."""
    x = x / np.maximum(1e-9, np.linalg.norm(x, axis=-1, keepdims=True))
    z = np.cross(x, y)
    z = z / np.maximum(1e-9, np.linalg.norm(z, axis=-1, keepdims=True))
    m = np.stack([x, np.cross(z, x), z], -1)
    # the largest of the four is taken first, so nothing is divided by a small number
    d = np.stack([m[..., 0, 0], m[..., 1, 1], m[..., 2, 2]], -1)
    four = np.concatenate([1 + 2 * d - d.sum(-1, keepdims=True), 1 + d.sum(-1, keepdims=True)], -1)
    off = {(0, 1): m[..., 0, 1] + m[..., 1, 0], (0, 2): m[..., 0, 2] + m[..., 2, 0], (1, 2): m[..., 1, 2] + m[..., 2, 1],
           (0, 3): m[..., 2, 1] - m[..., 1, 2], (1, 3): m[..., 0, 2] - m[..., 2, 0], (2, 3): m[..., 1, 0] - m[..., 0, 1]}
    rows = np.stack([np.stack([four[..., i] if i == j else off[min(i, j), max(i, j)] for j in range(4)], -1) for i in range(4)], -2)
    best = np.argmax(four, -1)
    return unit(np.take_along_axis(rows, best[..., None, None], -2)[..., 0, :])


# ---- the body ----------------------------------------------------------------------------------------------------------

class Body:
    def __init__(self, spec: dict):
        self.names, self.parents, self.offsets = spec["names"], spec["parents"], np.array(spec["offsets"], float)
        self.hips = [self.names.index("RightLeg"), self.names.index("LeftLeg")]
        self.along_x = unit(np.array(spec["along_x"], float))

    def stand(self, roots, turns):
        """Places and turns of every joint in the world."""
        places, world = np.zeros((*turns.shape[:-1], 3)), np.zeros_like(turns)
        for j, p in enumerate(self.parents):
            world[:, j] = turns[:, j] if p < 0 else unit(times(world[:, p], turns[:, j]))
            places[:, j] = roots if p < 0 else places[:, p] + turned(world[:, p], self.offsets[j])
        return places, world

    def on_parents(self, world):
        return np.stack([world[:, j] if p < 0 else unit(times(back(world[:, p]), world[:, j])) for j, p in enumerate(self.parents)], 1)

    def heading(self, places):
        """Where the hips look, around the axis up; nought — along +Z."""
        across = places[:, self.hips[0]] - places[:, self.hips[1]]
        return np.arctan2(across[:, 2], -across[:, 0])


def given(body: Body, places, world, known: int) -> dict:
    """Four poses before and four after as the network reads them. They already stand in the middle of the floor."""
    look, hips = body.heading(places), places[:, 0]
    after = np.array([1, 2, 3, 3, 5, 6, 7, 7])  # how fast the body goes is told by the next pose of the same side
    turn = np.arctan2(np.sin(look[after] - look), np.cos(look[after] - look))
    floor = hips * [1, 0, 1]
    turns = times(world, np.broadcast_to(body.along_x, world.shape))
    first, second = turned(turns, np.array([1.0, 0, 0])), turned(turns, np.array([0, 1.0, 0]))
    on = np.arange(8) < TOKEN + known
    moves = on & ~np.isin(np.arange(8), [TOKEN - 1, TOKEN + known - 1])
    return {"global_root_values": np.column_stack([hips, np.cos(look), np.sin(look)]),
            "has_global_root_values": on,
            "local_root_values": np.column_stack([turn * FPS, (hips[after] - hips)[:, [0, 2]] * FPS, hips[:, 1]]),
            "has_local_root_values": moves,
            "local_poses": np.concatenate([(places[:, 1:] - floor[:, None]).reshape(8, -1), np.concatenate([first, second], -1).reshape(8, -1)], 1),
            "has_local_poses": on}


def lead(session, body: Body, roots, turns, first: int, last: int, before: bool, after: bool):
    """The frames from ``first`` to ``last`` made anew: (root places, turns on the parents, what is known of it)."""
    count = len(roots)
    near = [max(0, first - k) if before else first for k in (3, 2, 1, 0)]
    far = [min(count - 1, last + k) for k in range(TOKEN if after else 1)]
    known = len(set(far))
    ask = near + (far + [far[-1]] * TOKEN)[:TOKEN]
    places, world = body.stand(roots[ask], turns[ask])
    # the last pose before the stretch stands in the middle of the floor with the face along +X
    angle = body.heading(places)[TOKEN - 1] - np.pi / 2
    way, middle = np.array([0, np.sin(angle / 2), 0, np.cos(angle / 2)]), places[TOKEN - 1, 0] * [1, 0, 1]
    places, world = turned(back(way), places - middle), times(np.broadcast_to(back(way), world.shape), world)

    inside = last - first
    tokens = min(TOKENS, key=lambda n: abs(n * TOKEN - 2 * EDGE - 1 - inside))
    asked = given(body, places, world, known)
    asked["allowed_pred_num_tokens"] = np.array([n == tokens for n in TOKENS])
    kinds = {i.name: np.int32 if "int32" in i.type else np.float32 for i in session.get_inputs()}
    made = dict(zip([o.name for o in session.get_outputs()], session.run(None, {n: np.asarray(v)[None].astype(kinds[n]) for n, v in asked.items()})))
    raw = made["pred_global_motions"][0, EDGE:int(made["pred_num_tokens"][0]) * TOKEN - EDGE].astype(float)

    joints, at = len(body.names), 5 + (len(body.names) - 1) * 3
    six = raw[:, at:at + joints * 6].reshape(len(raw), joints, 2, 3)
    new = body.on_parents(times(from_axes(six[:, :, 0], six[:, :, 1]), np.broadcast_to(back(body.along_x), (len(raw), joints, 4))))
    new[:, 0] = times(np.broadcast_to(way, new[:, 0].shape), new[:, 0])
    root = turned(way, raw[:, :3]) + middle
    apart = float(np.linalg.norm(body.stand(root, new)[0][[0, -1]] - body.stand(roots[[first, last]], turns[[first, last]])[0], axis=-1).mean())

    # both ends are brought to the poses they have to meet, the more the nearer to them
    k = np.linspace(0, 1, len(new))[:, None]
    root = root + (1 - k) * (roots[first] - root[0]) + k * (roots[last] - root[-1])
    still = np.array([0, 0, 0, 1.0])
    for edge, share in ((first, 1 - k), (last, k)):
        now = new[0 if edge == first else -1]
        # a turn of the whole body is mended in the world, that of a joint on its parent
        delta = times(turns[edge], back(now))
        new = unit(times(between(np.broadcast_to(still, new.shape), np.broadcast_to(delta, new.shape), share[:, None]), new))

    # as many frames as the stretch has
    moment = np.linspace(0, len(new) - 1, inside + 1)
    low = np.minimum(len(new) - 2, moment.astype(int))
    part = (moment - low)[:, None]
    return root[low] * (1 - part) + root[low + 1] * part, between(new[low], new[low + 1], part[:, None]), {
        "apart_cm": round(apart * 100, 1), "made_frames": len(new) - 1, "played_frames": inside}


def main() -> None:
    ask = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    import onnxruntime as ort

    around, out, (first, last) = Path(ask["context"]), Path(ask["out"]), ask["free"]
    body = Body(json.loads(Path(ask["body"]).read_text(encoding="utf-8")))
    roots = np.fromfile(around / "root_positions.f32", dtype="<f4").reshape(-1, 3).astype(float)
    turns = unit(np.fromfile(around / "local_rotations_xyzw.f32", dtype="<f4").reshape(len(roots), len(body.names), 4).astype(float))
    say(.1, "Читаю сеть")
    options = ort.SessionOptions()
    options.intra_op_num_threads = int(ask.get("threads") or 4)  # the rest of the processor is left to the person
    session = ort.InferenceSession(ask["model"], options, providers=["CPUExecutionProvider"])
    say(.6, "Веду тело от позы к позе")
    root, turn, told = lead(session, body, roots, turns, first, last, ask["before"], ask["after"])
    roots[first:last + 1], turns[first:last + 1] = root, turn
    roots.astype("<f4").tofile(out / "root_positions.f32")
    turns.astype("<f4").tofile(out / "local_rotations_xyzw.f32")
    print(json.dumps(told), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - the last line tells the Studio what went wrong, the log keeps the trace
        import traceback

        traceback.print_exc()
        print(json.dumps({"error": str(exc)[:400] or type(exc).__name__}, ensure_ascii=False), flush=True)
        sys.exit(1)
