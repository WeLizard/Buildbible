"""Takes the movement of a four-legged beast off a video (V-129): ``beast_capture.py VIDEO OUT.glb --repo … --lift … --points …``.

Runs in the Python of the network that lifts the points (torch, onnxruntime, OpenCV); BuildBible is not installed there. Three
steps: where the beast is in the frame, its 17 points (a pose network for animals), and the movement in space out of them. The
network reads a beast on four legs only: one that stands on two it draws as a sitting dog, and the clip is not given then.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
import warnings
from pathlib import Path

RATE = 15.0           # frames a second the networks look at: a trot has seven of them in a step, more tells nothing new
LONGEST = 60.0
WORK = (640, 360)     # the frame the lifting network was taught on
CROP = 256
SIDE = 960            # the longer side of a frame that is kept: a beast is read at 256 dots, and a minute of a big video would not fit in memory
PAD = 1.25
SWAP = [1, 0, 2, 3, 4, 8, 9, 10, 5, 6, 7, 14, 15, 16, 11, 12, 13]  # the points of a mirrored beast
MEAN, SPREAD = (123.675, 116.28, 103.53), (58.395, 57.12, 57.375)
PLAIN = 14            # how even the edge of a frame is when there is nothing behind the beast, levels of 255
SEEN = .3             # a point is seen when the network is so sure of it
ANIMALS = range(16, 26)  # bird … giraffe in the list of things the finder knows


def say(share: float, words: str) -> None:
    print(json.dumps({"progress": round(share, 3), "say": words}, ensure_ascii=False), flush=True)


def beside(name: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def frames_of(video: Path, start: float, seconds: float):
    import cv2
    film = cv2.VideoCapture(str(video))
    rate = film.get(cv2.CAP_PROP_FPS) or 0
    if not film.isOpened() or rate <= 0:
        raise ValueError("не удалось открыть ролик")
    fps = min(RATE, rate)
    last = start + min(seconds or LONGEST, LONGEST)
    got, at, wanted = [], 0, start
    while True:
        ok, image = film.read()
        if not ok or at / rate >= last:
            break
        if at / rate >= wanted - .5 / rate:
            small = SIDE / max(image.shape[:2])
            got.append(cv2.resize(image, None, fx=small, fy=small, interpolation=cv2.INTER_AREA) if small < 1 else image)
            wanted += 1 / fps
        at += 1
    film.release()
    if len(got) < 5:
        raise ValueError("в выбранном отрезке ролика меньше пяти кадров")
    return got, fps


def is_plain(frames) -> bool:
    """Is there nothing but an even ground behind the beast? Then its outline tells where it is better than any finder."""
    import numpy as np
    spread = []
    for image in frames[::max(1, len(frames) // 6)]:
        h, w = image.shape[:2]
        rim = max(4, h // 24)
        edge = np.concatenate([image[:rim].reshape(-1, 3), image[-rim:].reshape(-1, 3), image[:, :rim].reshape(-1, 3), image[:, -rim:].reshape(-1, 3)])
        middle = np.median(edge, 0)
        spread.append(float(np.quantile(np.abs(edge - middle).max(1), .8)))
    return float(np.median(spread)) < PLAIN


def on_ground(image):
    """The things on an even ground as boxes, the largest first."""
    import cv2
    import numpy as np
    h, w = image.shape[:2]
    rim = max(4, h // 24)
    ground = np.median(np.concatenate([image[:rim].reshape(-1, 3), image[:, :rim].reshape(-1, 3), image[:, -rim:].reshape(-1, 3)]), 0)
    mask = (np.abs(image.astype(int) - ground).max(2) > 36).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    about = cv2.connectedComponentsWithStats(mask)[2][1:]
    return [([x, y, x + wide, y + high], area) for x, y, wide, high, area in sorted(about.tolist(), key=lambda row: -row[4]) if area > .004 * h * w]


def by_outline(frames):
    """The box of the beast on an even ground, frame by frame. A video that shows it twice, from the front and from the side in
    two halves, is read by the half where it is longer: from the side every paw is seen."""
    import numpy as np
    things, middle = [on_ground(image) for image in frames], frames[0].shape[1] / 2
    halves = [[next((box for box, _ in row if (box[0] + box[2] < 2 * middle) == left), None) for row in things] for left in (True, False)]
    twice = [a and b and a[2] <= middle * 1.04 and b[0] >= middle * .96 for a, b in zip(*halves)]
    if np.mean([bool(t) for t in twice]) > .8:
        return max(halves, key=lambda half: np.median([(b[2] - b[0]) / (b[3] - b[1]) for b in half if b]))
    return [row[0][0] if row else None for row in things]


def by_finder(frames, weights: Path, tell):
    """The box of the animal a common finder of things sees, the same one from frame to frame."""
    import cv2
    import numpy as np
    import torch
    import torchvision
    net = torchvision.models.detection.ssdlite320_mobilenet_v3_large(weights=None, weights_backbone=None, num_classes=91)
    net.load_state_dict(torch.load(weights, map_location="cpu", weights_only=True))
    net.eval()
    boxes, before = [], None
    for number, image in enumerate(frames):
        with torch.no_grad():
            seen = net([torch.from_numpy(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)).permute(2, 0, 1).float() / 255])[0]
        best, how = None, 0.
        for box, label, score in zip(seen["boxes"].numpy(), seen["labels"].numpy(), seen["scores"].numpy()):
            if int(label) not in ANIMALS or score < .22:
                continue
            wide = (box[2] - box[0]) * (box[3] - box[1]) / (image.shape[0] * image.shape[1])
            near = 0.
            if before is not None:
                a, b = np.maximum(box[:2], before[:2]), np.minimum(box[2:], before[2:])
                near = float(np.prod(np.clip(b - a, 0, None)) / max(1., min(np.prod(box[2:] - box[:2]), np.prod(before[2:] - before[:2]))))
            worth = float(score) + .75 * near + .5 * min(1., wide / .15)
            if worth > how:
                best, how = box, worth
        boxes.append(None if best is None else best.tolist())
        before = best if best is not None else before
        tell(number / len(frames))
    return boxes


def carried_over(boxes, fps):
    """The box of every frame: a short miss is the way between its neighbours; most frames without a beast are no capture."""
    import numpy as np
    seen = [i for i, b in enumerate(boxes) if b is not None]
    if len(seen) < max(5, .5 * len(boxes)):
        raise ValueError("зверя на ролике почти не видно: нужен ролик, где он в кадре целиком")
    at = np.arange(len(boxes))
    rows = np.array([boxes[i] for i in seen], float)
    whole = np.stack([np.interp(at, seen, rows[:, k]) for k in range(4)], 1)
    away = np.array([min(abs(i - s) for s in seen) for i in at]) / fps
    return whole, away < .4


class Points:
    """The points of a beast in its box: the picture and its mirror are read, the two answers are put together."""

    def __init__(self, path: Path):
        import onnxruntime as ort
        how = ort.SessionOptions()
        how.intra_op_num_threads = 4
        self.net = ort.InferenceSession(str(path), how, providers=["CPUExecutionProvider"])
        self.name = self.net.get_inputs()[0].name

    def __call__(self, image, box):
        import cv2
        import numpy as np
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        size = max(box[2] - box[0], box[3] - box[1]) * PAD / CROP
        crop = cv2.warpAffine(image, np.array([[1 / size, 0, CROP / 2 - x / size], [0, 1 / size, CROP / 2 - y / size]]), (CROP, CROP), flags=cv2.INTER_LINEAR)
        both = np.stack([(cv2.cvtColor(c, cv2.COLOR_BGR2RGB).astype(np.float32) - MEAN) / SPREAD for c in (crop, crop[:, ::-1])])
        across, down = [], []
        for one in both.transpose(0, 3, 1, 2).astype(np.float32):
            a, b = self.net.run(None, {self.name: one[None]})
            across.append(a[0])
            down.append(b[0])
        a, b = (across[0] + across[1][SWAP, ::-1]) / 2, (down[0] + down[1][SWAP]) / 2
        at = np.stack([a.argmax(1), b.argmax(1)], 1) / (a.shape[1] / CROP)
        return at * size + np.array([x, y]) - CROP / 2 * size, np.minimum(a.max(1), b.max(1)).clip(0, 1)


def in_work_frame(boxes, frames, plain: bool):
    """Turn from a frame of the video to the frame of the lifting network. On an even ground nothing is lost by coming nearer."""
    import numpy as np
    h, w = frames[0].shape[:2]
    if plain:
        low, high = boxes[:, :2].min(0), boxes[:, 2:].max(0)
        middle, wide = (low + high) / 2, max(high[0] - low[0], (high[1] - low[1]) * WORK[0] / WORK[1]) * 1.3
    else:
        middle, wide = np.array([w, h]) / 2, max(w, h * WORK[0] / WORK[1])
    k = WORK[0] / wide
    return np.array([[k, 0, WORK[0] / 2 - middle[0] * k], [0, k, WORK[1] / 2 - middle[1] * k]])


def lift(repo: Path, weights: Path, seen, sure, frames, fps, moves: bool):
    import torch
    sys.path.insert(0, str(repo))
    from physfauna.checkpoint import load_model
    from physfauna.pipeline import keypoints_to_3d, make_default_intrinsics
    torch.set_num_threads(4)
    got = keypoints_to_3d(load_model(weights, device="cpu"), seen, sure, make_default_intrinsics(), 1 / fps, frames_bgr=frames if moves else None,
                          camera_mode="klt" if moves else "level", device="cpu")
    return {"R": got["R_world"], "body": got["body"], "pts": got["pts_world"], "morph": got["morph"], "stance": got["contact_prob"]}, got["metrics"]


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("video", type=Path)
    ask.add_argument("out", type=Path)
    ask.add_argument("--repo", type=Path, required=True)
    ask.add_argument("--lift", type=Path, required=True)
    ask.add_argument("--points", type=Path, required=True)
    ask.add_argument("--finder", type=Path)
    ask.add_argument("--start", type=float, default=0.0)
    ask.add_argument("--seconds", type=float, default=0.0)
    ask.add_argument("--camera", choices=("static", "background"), default="background")
    ask.add_argument("--keep", type=Path, help="keep what the networks saw here (.npz)")
    args = ask.parse_args()
    warnings.filterwarnings("ignore")
    began = time.time()
    import cv2
    import numpy as np
    beast = beside("beast")
    try:
        say(.02, "Читаю ролик")
        frames, fps = frames_of(args.video, args.start, args.seconds)
        plain = is_plain(frames)
        say(.06, "Ищу зверя в кадре")
        if plain:
            boxes = by_outline(frames)
        elif args.finder:
            boxes = by_finder(frames, args.finder, lambda k: say(.06 + .24 * k, "Ищу зверя в кадре"))
        else:
            raise ValueError("на ролике есть фон, а программа поиска зверя не указана в настройках движка")
        boxes, close = carried_over(boxes, fps)
        points, rows = Points(args.points), []
        for number, (image, box) in enumerate(zip(frames, boxes)):
            rows.append(points(image, box))
            if number % 6 == 0:
                say(.3 + .5 * number / len(frames), "Смотрю на лапы, спину и голову")
        seen, sure = np.stack([r[0] for r in rows]), np.stack([r[1] for r in rows]) * close[:, None]
        say(.82, "Собираю движение в пространстве")
        to = in_work_frame(boxes, frames, plain)
        work = [cv2.warpAffine(f, to, WORK, flags=cv2.INTER_AREA) for f in frames] if not plain and args.camera == "background" else None
        lifted, about = lift(args.repo, args.lift, seen @ to[:, :2].T + to[:, 2], sure, work or [], fps, work is not None)
        if args.keep:
            np.savez(args.keep, seen=seen, sure=sure, boxes=boxes, fps=fps, **lifted)
        wrong = beast.doubts(lifted, sure)
        if wrong:
            raise ValueError(" ".join(wrong))
        rest, turn, where = beast.solve(lifted, fps)
    except (ValueError, ImportError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), flush=True)
        return 2
    say(.96, "Записываю клип")
    beast.write(args.out, rest, turn, where, args.video.stem)
    print(json.dumps({"frames": len(frames), "fps": round(fps, 2), "plain": plain, "sure": round(float(np.median(sure)), 2),
                      "off_px": about["reproj_px_median"], "seconds_spent": round(time.time() - began, 1)}, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
