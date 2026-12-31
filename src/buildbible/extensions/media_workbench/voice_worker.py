"""A recording of a voice -> the movements of the face that says it, the part that needs the network.

A separate program on purpose, like ``face_worker.py``: BuildBible starts it with the Python that has numpy and
ONNX Runtime and with the folder of the network the owner names, so BuildBible itself needs neither. It imports nothing
from BuildBible. The network is Audio2Face-3D (v3, the diffusion one): it hears sound, not words, so any language does,
and speech in a language that does not exist too.

  python -I voice_worker.py --audio FILE.f32 --model FOLDER --out FILE.json
                            [--actor Claire] [--feel JSON] [--device auto|cuda|cpu] [--loud 1]

The sound comes as bare numbers: one channel, 16 000 a second, 32-bit floats.

What the network gives is not strengths of shapes but how a head of its own bends: 24 002 points of the skin and the
tongue, 60 times a second, by pieces of a second that overlap by half; every piece starts from what the network
remembers of the one before. From these the strengths of the 52 common shapes of a face are found (the same head has
been sculpted with each of them on), and 16 shapes of the tongue. How far the brows, the lips and the corners of the
mouth of that head went goes along (``moves``, the same that a face video gives, ``face_track.MOVES``, and how much the
lips touch, ``shut``): by it the strengths are found anew for the face of each character (``facefit.mjs``). ``--feel``: a mood for the whole recording or over
time: ``{"joy": 0.6}`` or ``[{"at": 0, "joy": 0.6}, {"at": 2.5, "anger": 1}]``.

Writes ``{"fps": 60, "channels": [52 names], "n", "data", "moves": {"names", "data", "rest"},
"tongue": {"names", "data"}, "loud": [how loud, 0..1]}``.
Prints ``PROGRESS <done> <of>``; a failure is one ``ERROR: …`` line and exit code 2.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

RATE, WINDOW, STEP = 16000, 16000, 8000   # samples: a piece is a second, the next one begins half a second later
FPS, FIRST, KEEP = 60, 15, 30             # of the 60 frames of a piece the middle ones are good
FEELINGS = ["amazement", "anger", "cheekiness", "disgust", "fear", "grief", "joy", "outofbreath", "pain", "sadness"]
GAZE = 30.0                               # degrees of an eye turned to the end
SHUT = {"Claire": -.028, "James": 0.0, "Mark": 0.0}  # the lips touch: the calm mouth of the first head is a little open
MOVES = ["brow_in_l", "brow_in_r", "brow_out_l", "brow_out_r", "lip_up", "corner_l", "corner_r", "chin", "curve", "gap", "wide"]


def heard(audio, loud):
    """The recording as the network hears it: a quiet one is made as loud as the ones it learned from."""
    import numpy as np
    x = np.fromfile(audio, dtype="<f4")
    if not len(x):
        raise ValueError("в файле нет звука")
    if len(x) < RATE // 10:
        raise ValueError("запись короче десятой доли секунды")
    frame = RATE // 50
    level = np.sqrt((x[:len(x) // frame * frame].reshape(-1, frame) ** 2).mean(1))
    speech = float(np.percentile(level, 90))
    if speech < 1e-5:
        raise ValueError("в записи тишина")
    if loud:
        x = x * min(20.0, 0.12 / speech, 0.98 / float(np.abs(x).max()))
    return x


def moods(feel, times):
    """The ten feelings of the network at every moment: rows of numbers."""
    import numpy as np
    keys = [{"at": 0, **feel}] if isinstance(feel, dict) else sorted(feel or [{"at": 0}], key=lambda k: float(k.get("at", 0)))
    strange = {name for key in keys for name in key} - {"at", *FEELINGS}
    if strange:
        raise ValueError("нет такого настроения: " + ", ".join(sorted(strange)))
    at = [float(k.get("at", 0)) for k in keys]
    return np.stack([np.interp(times, at, [min(1.0, max(0.0, float(k.get(name, 0)))) for k in keys]) for name in FEELINGS], -1).astype(np.float32)


class Ruler:
    """How far the brows, the lips, the corners of the mouth and the chin of the head went, in shares of the distance
    between the outer corners of its eyes. Where they are the shapes tell themselves: it is what they move. The same
    measure as ``measureShapes`` of ``facefit.mjs``, so what it says is understood there."""

    def __init__(self, shapes):
        import numpy as np
        rest = shapes["neutral"].astype(np.float64)

        def reach(*names):
            far = [np.linalg.norm(shapes[n], axis=1) for n in names]
            return np.prod([v / v.max() for v in far], 0)

        def tops(a, share, fits=None):
            a = np.where(fits, a, 0) if fits is not None else a
            w = np.maximum(a / a.max() - share, 0)
            return w / w.sum()

        def unit(v):
            return v / np.linalg.norm(v)
        sides = ("Left", "Right")
        lids = [tops(reach(f"eyeBlink{s}"), .3) for s in sides]
        ends = [tops(reach(f"mouthSmile{s}", f"mouthFrown{s}", f"mouthStretch{s}"), .7) for s in sides]
        eye, corner = [w @ rest for w in lids], [w @ rest for w in ends]
        self.right, centre = unit(eye[0] - eye[1]), (eye[0] + eye[1]) / 2  # ``right``: to the left hand of the head
        up = centre - (corner[0] + corner[1]) / 2
        self.up = unit(up - self.right * (up @ self.right))
        aside = (rest - centre) @ self.right
        self.scale = aside[lids[0] > 0].max() - aside[lids[1] > 0].min()
        self.mouth = float((corner[0] - corner[1]) @ self.right / self.scale)  # how wide the mouth is beside the eyes
        near = np.abs(aside) < self.scale * .12
        brow = reach("browInnerUp")
        places = {
            "brow_in_l": tops(brow, .6, aside > self.scale * .05), "brow_in_r": tops(brow, .6, aside < -self.scale * .05),
            "brow_out_l": tops(reach("browOuterUpLeft"), .6), "brow_out_r": tops(reach("browOuterUpRight"), .6),
            "upper": tops(sum(reach(f"mouthUpperUp{s}") for s in sides), .7, near), "lower": tops(sum(reach(f"mouthLowerDown{s}") for s in sides), .7, near),
            "chin": tops(reach("jawOpen"), .85, near), "corner_l": ends[0], "corner_r": ends[1]}
        self.at = {k: (np.flatnonzero(w), w[w > 0]) for k, w in places.items()}
        self.rows = np.unique(np.concatenate([i for i, _w in self.at.values()]))
        self.at = {k: (np.searchsorted(self.rows, i), w) for k, (i, w) in self.at.items()}

    def moves(self, points):
        """(frames, points of ``rows``, 3) measured from the calm head -> (frames, ``MOVES``)."""
        import numpy as np
        go = {k: np.einsum("fpc,p->fc", points[:, i], w) for k, (i, w) in self.at.items()}
        high = {k: v @ self.up / self.scale for k, v in go.items()}
        return np.stack([high["brow_in_l"], high["brow_in_r"], high["brow_out_l"], high["brow_out_r"], -high["upper"], high["corner_l"], high["corner_r"], high["chin"],
                         (high["corner_l"] + high["corner_r"] - high["upper"] - high["lower"]) / 2, high["upper"] - high["lower"],
                         (go["corner_l"] - go["corner_r"]) @ self.right / self.scale], 1)


class Solver:
    """Strengths of shapes from the points of the bent head: least squares between 0 and 1, the way the authors of the
    network do it (their weights of the smooth and the even), all the frames at once.

    ``with_``: a shape that is only sculpted over another one goes no farther than it. Lips that close over an open jaw
    (mouthClose) are such: alone it pushes the lower lip of most characters up under the nose. Here it brings its jaw."""

    def __init__(self, shapes, config, only=None, with_=None):
        import numpy as np
        p = config["blendshape_params"]
        names = [n.decode() for n in shapes["poseNames"]][1:]
        rest = shapes["neutral"]
        self.rows = only if only is not None else np.arange(len(rest))
        self.rest = rest[self.rows].reshape(-1)
        self.names, self.live = names, [i for i, on in enumerate(p["bsSolveActivePoses"]) if on]
        self.d = np.stack([shapes[names[i]][self.rows].reshape(-1) for i in self.live], 1).astype(np.float32)
        self.over = [(self.live.index(names.index(a)), self.live.index(names.index(b))) for a, b in (with_ or {}).items()]
        for a, b in self.over:
            self.d[:, a] += self.d[:, b]
        s = float((np.linalg.norm(rest.max(0) - rest.min(0)) / p["templateBBSize"]) ** 2)
        pairs = {}
        for j, i in enumerate(self.live):
            pairs.setdefault(p["bsSolveSymmetryPoses"][i], []).append(j)
        even = np.zeros((len(self.live), len(self.live)))
        for key, two in pairs.items():
            if key >= 0 and len(two) == 2:
                a, b = two
                even[a, a] += 1
                even[b, b] += 1
                even[a, b] -= 1
                even[b, a] -= 1
        k = len(self.live)
        self.a = (self.d.T @ self.d).astype(np.float64) + p["strengthL1regularization"] ** 2 * .25 * s * np.ones((k, k)) \
            + (p["strengthL2regularization"] * 10 + p["strengthTemporalSmoothing"] * 100) * s * np.eye(k) + p["strengthSymmetry"] * 10 * s * even
        self.times, self.plus = np.array(p["bsWeightMultipliers"]), np.array(p["bsWeightOffsets"])

    def pull(self, points):
        """What of the shapes there is in points (frames, points of ``rows``, 3) measured from the calm face."""
        return points.reshape(len(points), -1) @ self.d

    def solve(self, pull):
        import numpy as np
        a, b = self.a, pull.astype(np.float64)
        x = np.clip(b / np.diag(a), 0, 1)
        for _turn in range(600):
            most = 0.0
            for j in range(len(a)):
                v = np.clip(x[:, j] + (b[:, j] - x @ a[:, j]) / a[j, j], 0, 1)
                most = max(most, float(np.abs(v - x[:, j]).max()))
                x[:, j] = v
            if most < 1e-4:
                break
        for one, two in self.over:
            x[:, two] = np.minimum(1, x[:, two] + x[:, one])
        out = np.zeros((len(b), len(self.names)))
        out[:, self.live] = x
        return out * self.times + self.plus


def smoothed(rows, seconds):
    """Two exponential passes one after another, as the authors do."""
    import numpy as np
    if seconds <= 0:
        return rows
    k, out = 1 - .5 ** (1 / FPS / seconds), rows
    for _pass in range(2):
        now, went = out[0].copy(), np.empty_like(out)
        for i, r in enumerate(out):
            now += (r - now) * k
            went[i] = now
        out = went
    return out


def session(model, device):
    import onnxruntime as ort
    ort.set_default_logger_severity(3)
    if device != "cpu" and hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception:  # no libraries of the video card here: the processor does it
            pass
    have = ort.get_available_providers()
    want = [("CUDAExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"})] if device != "cpu" and "CUDAExecutionProvider" in have else []
    if device == "cuda" and not want:
        raise ValueError("в этом Python нет поддержки видеокарты")
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(1, (__import__("os").cpu_count() or 4) // 2)  # half of the computer stays with its owner
    return ort.InferenceSession(str(Path(model) / "network.onnx"), opts, providers=[*want, "CPUExecutionProvider"])


def listen(x, model, actor, feel, device, say=lambda done, of: None):
    import numpy as np
    folder = Path(model)
    about = json.loads((folder / "network_info.json").read_text(encoding="utf-8"))["params"]
    config = json.loads((folder / f"model_config_{actor}.json").read_text(encoding="utf-8"))["config"]
    data = np.load(folder / f"model_data_{actor}.npz", allow_pickle=False)
    shapes = np.load(folder / f"bs_skin_{actor}.npz", allow_pickle=False)
    skin = Solver(shapes, json.loads((folder / f"bs_skin_config_{actor}.json").read_text(encoding="utf-8")), shapes["frontalMask"], {"mouthClose": "jawOpen"})
    ruler = Ruler(shapes)
    tongue = Solver(np.load(folder / f"bs_tongue_{actor}.npz", allow_pickle=False), json.loads((folder / f"bs_tongue_config_{actor}.json").read_text(encoding="utf-8")))
    if about["emotions"] != FEELINGS or actor not in about["identities"]:
        raise ValueError("папка модели не та: нужна Audio2Face-3D v3")
    rest = data["neutral_skin"]
    high = (rest[:, 1] - rest[:, 1].min()) / (rest[:, 1].max() - rest[:, 1].min())
    low = 1 / (1 + np.exp(-(config["face_mask_level"] - high) / config["face_mask_softness"]))
    low = low[None, :, None].astype(np.float32)
    rows, marks = skin.rows, ruler.rows
    opened = data["lip_open_pose_delta"] * config["lip_open_offset"] - data["eye_close_pose_delta"] * config["eyelid_open_offset"]
    away = (rest[rows].reshape(-1) - skin.rest) @ skin.d
    above = (data["neutral_tongue"].reshape(-1) - tongue.rest + np.tile([0, config["tongue_height_offset"], config["tongue_depth_offset"]], len(data["neutral_tongue"]))) @ tongue.d

    net = session(model, device)
    who = np.zeros((1, 3), np.float32)
    who[0, about["identities"].index(actor)] = 1
    noise = np.random.default_rng(0).standard_normal((1, about["num_diffusion_steps"] + 1, WINDOW // RATE * FPS, about["skin_size"] + about["tongue_size"] + about["jaw_size"] + about["eyes_size"]), np.float32)
    memory = np.zeros((about["num_diffusion_steps"], about["num_gru_layers"], 1, about["gru_latent_dim"]), np.float32)
    frames, starts = int(np.ceil(len(x) / RATE * FPS)), list(range(-WINDOW, len(x), STEP))
    lower, upper, licks, eyes, low_marks, high_marks = [], [], [], [], [], []
    for turn, start in enumerate(starts):
        piece = np.zeros((1, WINDOW), np.float32)
        a, b = max(0, start), min(len(x), start + WINDOW)
        if b > a:
            piece[0, a - start:b - start] = x[a:b]
        times = (start + WINDOW / 4) / RATE + np.arange(KEEP) / FPS
        bent, memory = net.run(["prediction", "output_latents"], {"window": piece * config["input_strength"], "identity": who, "emotion": moods(feel, times)[None], "input_latents": memory, "noise": noise})
        bent = bent[0, FIRST:FIRST + KEEP]
        of = about["skin_size"]
        face = bent[:, :of].reshape(KEEP, -1, 3) * config["skin_strength"] + opened
        below, above_ = face * low * config["lower_face_strength"], face * (1 - low) * config["upper_face_strength"]
        lower.append(skin.pull(below[:, rows]))
        upper.append(skin.pull(above_[:, rows]))
        low_marks.append(ruler.moves(below[:, marks]))
        high_marks.append(ruler.moves(above_[:, marks]))
        licks.append(tongue.pull(bent[:, of:of + about["tongue_size"]] * config["tongue_strength"]))
        eyes.append(bent[:, -about["eyes_size"]:])
        say(turn + 1, len(starts))
    skip = round((WINDOW - WINDOW // 4) / RATE * FPS)  # the network was warmed up on the silence before the first word

    def cut(rows_):
        out = np.concatenate(rows_)[skip:]
        return out[:frames] if len(out) >= frames else np.concatenate([out, np.repeat(out[-1:], frames - len(out), 0)])
    pull = smoothed(cut(lower), config["lower_face_smoothing"]) + smoothed(cut(upper), config["upper_face_smoothing"]) + away
    face = skin.solve(pull)
    went = smoothed(cut(low_marks), config["lower_face_smoothing"]) + smoothed(cut(high_marks), config["upper_face_smoothing"])
    went[:, MOVES.index("gap")] -= SHUT.get(actor, 0)
    look = cut(eyes) * config["eyeballs_strength"] / GAZE
    move = data["saccade_rot_matrix"]
    look = look + np.tile(move[np.arange(frames) % len(move)] * config["saccade_strength"] / GAZE, 2)
    at = {n: i for i, n in enumerate(skin.names)}
    for side, column in (("Right", 0), ("Left", 2)):  # turned about X: down, about Y: to the subject's left
        down, left = look[:, column], look[:, column + 1]
        to = (left, -left) if side == "Right" else (-left, left)
        for name, v in ((f"eyeLookDown{side}", down), (f"eyeLookUp{side}", -down), (f"eyeLookIn{side}", to[0]), (f"eyeLookOut{side}", to[1])):
            face[:, at[name]] = np.clip(v, 0, 1)
    size = RATE // FPS
    level = [float(np.sqrt((x[int(i * RATE / FPS):int(i * RATE / FPS) + size] ** 2).mean() if int(i * RATE / FPS) < len(x) else 0)) for i in range(frames)]
    top = max(level) or 1
    return {"fps": FPS, "channels": skin.names, "n": frames, "data": np.round(np.clip(face, 0, 1), 4).reshape(-1).tolist(),
            "moves": {"names": MOVES, "data": np.round(went, 4).reshape(-1).tolist(), "rest": [0.0] * len(MOVES), "by": "surface", "mouth": round(ruler.mouth, 4),
                      "shut": np.round(np.clip((.03 - went[:, MOVES.index("gap")]) / .024, 0, 1), 3).tolist()},
            "tongue": {"names": tongue.names, "data": np.round(np.clip(tongue.solve(cut(licks) + above), 0, 1), 4).reshape(-1).tolist()},
            "loud": [round(v / top, 3) for v in level], "device": net.get_providers()[0]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--actor", default="Claire")
    ap.add_argument("--feel", default="{}")
    ap.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    ap.add_argument("--loud", type=int, default=1)
    a = ap.parse_args()
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError as exc:
        print(f"ERROR: в этом Python нет библиотеки {exc.name}", flush=True)
        return 2
    try:
        found = listen(heard(a.audio, bool(a.loud)), a.model, a.actor, json.loads(a.feel), a.device,
                       lambda done, of: print(f"PROGRESS {done} {of}", flush=True))
    except Exception as exc:  # a broken file or model: one plain line for the owner
        print("ERROR: " + (str(exc) if isinstance(exc, ValueError) else f"губы по голосу не посчитаны: {type(exc).__name__}: {exc}"), flush=True)
        return 2
    with open(a.out, "w", encoding="utf-8") as out:
        json.dump(found, out, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
