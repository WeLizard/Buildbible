"""A stretch of a movement made anew by UniMate on the character's own skeleton (V-128). Runs under the UniMate Python.

``python unimate_piece.py request.json``. The movement around the stretch comes from the bench (``piece_make.mjs``): where
the hips are and how every bone is turned from its rest, frame by frame. UniMate's own editing keeps chosen bones over a
whole clip; here it keeps every bone on the frames around the stretch and lets the stretch go, so the model leads the body
from one to the other. Nothing of the installation is changed: what is replaced lives only in this process.

The model counts the way of the body in steps and does not know where it has to arrive. When it arrives elsewhere, its
way is stretched to end where the movement goes on, and the body is made once more along that way: the feet then belong
to it. The last line of the output is JSON: ``{"joints": …, "off_cm": …}`` or ``{"error": …}``.
"""
from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path

NEAR = .02  # of the size of the body: an end this close needs no second go
SKEWED = .03  # of the size of the body: how far a joint may be from its place in the other program


def say(share: float, text: str) -> None:
    print(json.dumps({"progress": round(share, 3), "say": text}, ensure_ascii=False), flush=True)


def between(ours, theirs):
    """The turn, the scale and the shift that lay the skeleton of the bench on the one of the 3D editor."""
    import numpy as np

    a, b = np.asarray(ours, float), np.asarray(theirs, float)
    ca, cb = a.mean(0), b.mean(0)
    u, s, vt = np.linalg.svd((b - cb).T @ (a - ca))
    flip = np.diag([1.0, 1.0, np.sign(np.linalg.det(u @ vt))])
    turn = u @ flip @ vt
    scale = float((s * np.diag(flip)).sum() / ((a - ca) ** 2).sum())
    shift = cb - scale * turn @ ca
    size = float(np.linalg.norm(np.ptp(b, axis=0)))
    off = float(np.linalg.norm(scale * a @ turn.T + shift - b, axis=1).max())
    if not off <= SKEWED * size:
        raise ValueError(f"поза покоя персонажа на станке и в 3D-редакторе разная (расхождение {off / size:.0%} роста): выгрузите персонажа с позой покоя")
    return turn, scale, shift


class Movement:
    """The movement of the bench in the frame and the joints of the model, and back."""

    def __init__(self, folder: Path, skeleton: dict):
        import numpy as np
        from scipy.spatial.transform import Rotation

        self.np, self.Rotation, self.skeleton = np, Rotation, skeleton
        self.window = json.loads((folder / "window.json").read_text(encoding="utf-8"))
        names, bones = self.window["names"], skeleton["bone_names"]
        count = self.window["count"]
        self.places = np.fromfile(folder / "root_positions.f32", "<f4").reshape(count, 3).astype(float)
        turns = np.fromfile(folder / "world_turns_xyzw.f32", "<f4").reshape(count, len(names), 4)
        rest = np.asarray(self.window["rest"], float)
        # a joint past the last bone is the end of that bone: it has no turn of its own
        self.owner = [names.index(b) if b in names else -1 for b in bones]
        known = [j for j, i in enumerate(self.owner) if i >= 0]
        if 0 not in known or len(known) < 5:
            raise ValueError("скелет персонажа на станке и в 3D-редакторе разный: кости не совпали по именам")
        self.known, self.heads = known, np.asarray(skeleton["heads"], float)
        self.turn, self.scale, self.shift = between(rest[[self.owner[j] for j in known]], self.heads[known])
        self.world = self.turn @ Rotation.from_quat(turns.reshape(-1, 4)).as_matrix().reshape(count, len(names), 3, 3) @ self.turn.T
        self.hips, self.root = names.index(self.window["hips"]), self.owner[0]
        self.lever = self.scale * self.turn @ (rest[self.root] - rest[self.hips])  # from the hips to the root of the model
        self.below = self._under(self.root)  # whose turn that lever has: the higher of the two

    def _under(self, i: int) -> bool:
        parents = self.window["parents"]
        k = self.hips
        while k >= 0 and k != i:
            k = parents[k]
        return k == i

    def given(self):
        """(positions, turns) of the joints of the model."""
        np, parents = self.np, self.skeleton["parents"]
        count, turns = len(self.places), np.empty((len(self.places), len(parents), 3, 3))
        for j, parent in enumerate(parents):
            turns[:, j] = self.world[:, self.owner[j]] if self.owner[j] >= 0 else turns[:, parent]
        places = np.empty((count, len(parents), 3))
        lead = self.world[:, self.root if self.below else self.hips]
        places[:, 0] = self.scale * self.places @ self.turn.T + self.shift + lead @ self.lever
        for j, parent in enumerate(parents[1:], 1):
            places[:, j] = places[:, parent] + turns[:, parent] @ (self.heads[j] - self.heads[parent])
        return places, turns

    def write(self, folder: Path, places, turns) -> None:
        np = self.np
        lead = turns[:, 0] if self.below else self.world[:, self.hips]
        hips = (places[:, 0] - lead @ self.lever - self.shift) @ self.turn / self.scale
        back = self.turn.T @ turns[:, self.known] @ self.turn
        quats = self.Rotation.from_matrix(back.reshape(-1, 3, 3)).as_quat().reshape(len(places), len(self.known), 4)
        folder.mkdir(parents=True, exist_ok=True)
        hips.astype("<f4").tofile(folder / "root_positions.f32")
        quats.astype("<f4").tofile(folder / "world_turns_xyzw.f32")
        (folder / "made.json").write_text(json.dumps({"names": [self.window["names"][self.owner[j]] for j in self.known]}), encoding="utf-8")


HURRY = 3  # frames beside an edge where the model rushes to the frames it was given: they are left out
STEADY = 4  # frames by which the way of a bone at an edge is judged
SMOOTH = 1.0  # frames: the model trembles and turns a hand over within a frame or two
QUICK = 12.0  # degrees a frame: a faster start is not carried on past the edge


def carried_on(positions, turns, first: int, last: int, before: bool, after: bool, skeleton: dict, forward_kinematics, to_local):
    """The model keeps the frames around exactly and does not come to them smoothly: a paw rushes there in two or three
    frames. So beside an edge the stretch goes on the way it went before, a frame past the edge too, and the bench gives
    what is lacking there out over the whole of it (performer.mjs)."""
    import numpy as np
    from scipy.spatial.transform import Rotation

    local, root = to_local(turns, skeleton["parents"]).copy(), positions[:, 0].copy()
    rush = min(HURRY, (last - first) // 6)
    n = min(STEADY, max(1, (last - first) // 2 - rush - 1))
    for on, edge, inward in ((before, first, 1), (after, last, -1)):
        if not on:
            continue
        a = edge + inward * (1 + rush)
        b = a + inward * n
        step = (Rotation.from_matrix(local[b]).inv() * Rotation.from_matrix(local[a])).as_rotvec() / n  # one frame outwards
        fast = np.linalg.norm(step, axis=-1, keepdims=True)
        step *= np.minimum(1.0, np.radians(QUICK) / np.maximum(fast, 1e-9))
        for out in range(1, rush + 3):  # to the edge itself and to the frame past it, by which its speed is told
            f = a - inward * out
            if 0 <= f < len(root):
                local[f] = local[a] @ Rotation.from_rotvec(step * out).as_matrix()
                root[f] = root[a] + (root[a] - root[b]) / n * out
    return forward_kinematics(root, local, skeleton)


def main() -> int:
    ask = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    root, work = Path(ask["b3d"]).resolve(), Path(ask["work"])
    sys.path[:0] = [str(root), str(root / "backend")]
    import numpy as np
    import timeline

    worker = runpy.run_path(str(root / "backend" / "worker.py"), run_name="unimate_worker")
    geometry = worker["load_geometry"]()
    base = ask["request"]
    skeleton, (first, last) = base["skeleton"], ask["free"]
    move = Movement(Path(ask["context"]), skeleton)
    places, turns = move.given()
    count, joints, parents = len(places), len(skeleton["parents"]), skeleton["parents"]
    size = float(np.linalg.norm(np.ptp(move.heads, axis=0)))
    hold = set(ask.get("hold") or [])
    stay = [name in hold if name else False for name in skeleton["bone_names"]]
    for j, name in enumerate(skeleton["bone_names"]):
        if not name:  # the end of a bone goes with the bone
            stay[j] = stay[parents[j]]
    around = np.array([f <= first and ask["before"] or f >= last and ask["after"] for f in range(count)])

    # a joint's row holds its own place and the turn of the joint above it
    keep = np.zeros((joints, 12), bool)
    for j, parent in enumerate(parents):
        keep[j, :3] = stay[j]
        keep[j, 3:9] = stay[max(parent, 0)]
    keep[0, 9:] = stay[0]
    whole = {"way": False}

    def known_rows(normalized, _, start, window, first_slot):
        known, mask = np.zeros((joints, 12, window), np.float32), np.zeros((joints, 12, window), bool)
        for slot in range(first_slot, window):
            f = min(start + slot, count - 1)
            known[:, :, slot] = normalized[f]
            mask[:, :, slot] = True if around[f] else keep
            if whole["way"]:
                mask[0, :, slot] = True
        return known, mask

    made = {}

    def as_made(positions, rotations, *_):
        made["is"] = positions, rotations
        return positions, rotations

    timeline.edit_mask = lambda parents, regenerate: (keep, [])
    timeline.edit_window = known_rows
    timeline.restore_kept = as_made
    status, output = work / "status.json", work / "motion.npz"

    def go(seed: int, positions, turned, share: float, text: str):
        """One take: the joints in the frame of the character, beginning where the movement does."""
        say(share, text)
        request = dict(base, frames=min(count, ask["frames"]), seed=seed, prompt=ask["prompt"], overlap=ask["overlap"], motion_cleanup=False,
                       clips=[dict(start=1, end=count, prompt=ask["prompt"], references=[])],
                       edit=dict(regenerate=[], features=geometry.encode_motion(positions, turned, skeleton).tolist(), root_start=positions[0, 0].tolist()))
        path = work / "worker-request.json"
        path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        if worker["run_job"](path, output, status):
            raise ValueError(json.loads(status.read_text(encoding="utf-8")).get("message") or "UniMate не сделал движение")
        return made.pop("is")

    def apart(take) -> float:
        """How far a take is from the frames it has to meet, in the pose and in where the body has come to."""
        p, edges = take[0], [f for f, on in ((first, ask["before"]), (last, ask["after"])) if on]
        return sum(float(np.linalg.norm(p[f] - places[f], axis=-1).mean()) for f in edges)

    takes = max(1, int(ask.get("takes") or 1))
    tried = [go(int(ask["seed"]) + n, places, turns, .3 + .5 * n / takes, f"UniMate: проба {n + 1} из {takes}") for n in range(takes)]
    far = [apart(t) for t in tried]
    best = min(range(takes), key=far.__getitem__)
    p, r = tried[best]
    off = float(np.linalg.norm((p[last, 0] - places[last, 0])[:2])) if ask["after"] and not stay[0] else 0.0
    if off > NEAR * size:
        way = p.copy()
        flat = np.linalg.norm(np.diff(p[first:last + 1, 0, :2], axis=0), axis=1) + 1e-3 * size / (last - first)
        done = np.concatenate([[0.0], np.cumsum(flat) / flat.sum()])  # where the body goes, there it goes a little further or less
        lack = places[last, 0, :2] - p[last, 0, :2]
        way[first:last + 1, :, :2] += (done[:, None] * lack)[:, None]
        way[last + 1:] = places[last + 1:]
        whole["way"] = True
        p, r = go(int(ask["seed"]) + best, np.where(around[:, None, None], places, way), np.where(around[:, None, None, None], turns, r), .85,
                  "UniMate: ещё раз по пути, который приходит на место")
    p, r = timeline.smooth_motion(p, r, skeleton, SMOOTH)
    p, r = carried_on(p, r, first, last, ask["before"], ask["after"], skeleton, timeline.forward_kinematics, timeline.to_local)
    move.write(Path(ask["out"]), p, r)
    print(json.dumps({"joints": joints, "apart_cm": [round(100 * a / move.scale, 2) for a in far], "taken": best, "off_cm": round(100 * off / move.scale, 1)}), flush=True)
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
