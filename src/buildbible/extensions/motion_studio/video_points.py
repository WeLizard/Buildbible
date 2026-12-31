"""Points of the body, hands and feet in every frame of a video, one set for every view of the figure.

    python video_points.py VIDEO OUT.json --pose POSE.onnx [--det DET.onnx] [--views 0|1|2] [--device cpu|cuda]
                           [--start S] [--seconds S]

A script of its own: it runs in the Python that has ``rtmlib``, ``onnxruntime`` and ``cv2``; nothing of BuildBible is
imported. A clip may show one figure twice, from the front and from the side, on a plain ground: then every view is
followed on its own (``--views 0`` finds out by itself). A figure is followed from frame to frame: the box of the next
frame is taken from the points of the last one, and it is looked for again when they are lost.
OUT: {"schema": "video-points/v2", "fps", "size": [w, h], "frames": n, "layout": "coco-wholebody-133",
"views": [[[x, y, score, …133 times] …n frames] …views]} — pixels of the video, y down, views from left to right.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BODY = 23  # the first points are the body and the feet
SURE = 0.35
THREADS = 6  # the rest of the processor stays with the owner


def onnx_in(path: Path) -> str:
    """The model may be a file or the folder it was unpacked into."""
    if path.is_file():
        return str(path)
    found = sorted(path.rglob("*.onnx"))
    if not found:
        raise SystemExit(f"нет файла модели .onnx: {path.name}")
    return str(found[0])


def box_of(points, score, size, margin=0.18):
    """Box round the points the model is sure of; None when there are too few of them."""
    sure = points[score >= SURE]
    if len(sure) < 8:
        return None
    (x0, y0), (x1, y1) = sure.min(0), sure.max(0)
    w, h = max(x1 - x0, 8), max(y1 - y0, 8)
    pad = margin * max(w, h)
    return [max(0, x0 - pad), max(0, y0 - pad), min(size[0], x1 + pad), min(size[1], y1 + pad)]


def figures(frame, most=2):
    """Boxes of the figures on a plain ground, left to right: columns of the picture that differ from its border.
    Something small beside a figure (a prop, a shadow) is not a figure."""
    import cv2
    import numpy as np

    pixels = frame.astype(np.int16)
    height, width = pixels.shape[:2]
    border = np.concatenate([pixels[:16].reshape(-1, 3), pixels[:, :10].reshape(-1, 3), pixels[:, -10:].reshape(-1, 3)])
    ground = np.median(border, 0)
    if float(np.median(np.abs(border - ground))) > 12:
        return []  # not a plain ground
    mask = (np.abs(pixels - ground).max(2) > 28).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    filled = mask.sum(0, dtype=np.int64) > 3
    spans, start = [], None
    for x in range(width + 1):
        if x < width and filled[x]:
            start = x if start is None else start
        elif start is not None:
            if spans and start - spans[-1][1] < width * .012:
                spans[-1][1] = x
            else:
                spans.append([start, x])
            start = None
    weigh = [int(mask[:, a:b].sum(dtype=np.int64)) for a, b in spans]
    kept = [s for s, w in sorted(zip(spans, weigh), key=lambda p: -p[1])[:most] if w > max(weigh) * .3]
    boxes = []
    for a, b in sorted(kept):
        rows = np.where(mask[:, a:b].sum(1, dtype=np.int64) > 2)[0]
        pad = .08 * max(b - a, rows[-1] - rows[0])
        boxes.append([max(0, a - pad), max(0, rows[0] - pad), min(width, b + pad), min(height, rows[-1] + pad)])
    return boxes


def load(pose: Path, det: Path | None, device: str):
    os.environ.setdefault("OMP_NUM_THREADS", str(THREADS))
    import onnxruntime
    made = onnxruntime.InferenceSession

    def session(path_or_bytes=None, sess_options=None, **rest):  # rtmlib offers no way to name the threads
        options = sess_options or onnxruntime.SessionOptions()
        options.intra_op_num_threads = min(THREADS, os.cpu_count() or THREADS)
        return made(path_or_bytes, options, **rest)

    onnxruntime.InferenceSession = session
    try:
        from rtmlib import YOLOX, RTMPose3d
        detector = YOLOX(onnx_in(det), model_input_size=(640, 640), backend="onnxruntime", device=device) if det else None
        return detector, RTMPose3d(onnx_in(pose), model_input_size=(288, 384), backend="onnxruntime", device=device)
    finally:
        onnxruntime.InferenceSession = made


def look(frame, detector, views):
    """Boxes of the figures to follow, left to right."""
    found = figures(frame, views or 2)
    if len(found) < (views or 1) and detector is not None:
        seen = [list(map(float, b[:4])) for b in detector(frame)]
        seen.sort(key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))
        if len(seen) > len(found):
            found = sorted(seen[: views or 1])
    return found or [[0, 0, frame.shape[1], frame.shape[0]]]


def read(path: Path, detector, model, views=0, say=lambda row: None, start=0.0, seconds=0.0) -> dict:
    import cv2
    import numpy as np

    video = cv2.VideoCapture(str(path))
    if not video.isOpened():
        raise SystemExit("ролик не читается")
    fps = video.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(video.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    first, last = int(round(start * fps)), int(round((start + seconds) * fps)) if seconds else None
    if total:
        total = max(1, min(total, last or total) - first)
    rows, boxes, size, count, number = [], None, None, 0, -1
    while True:
        ok, frame = video.read()
        number += 1
        if not ok or (last is not None and number >= last):
            break
        if number < first:
            continue
        size = [frame.shape[1], frame.shape[0]]
        if boxes is None:
            boxes = look(frame, detector, views)
            rows = [[] for _ in boxes]
        elif None in boxes:
            again = look(frame, detector, len(boxes))
            boxes = [b or (again[i] if len(again) == len(boxes) else [i * size[0] / len(boxes), 0, (i + 1) * size[0] / len(boxes), size[1]])
                     for i, b in enumerate(boxes)]
        for i, box in enumerate(boxes):
            _, score, _, flat = model(frame, bboxes=[box])
            flat, score = np.asarray(flat[0], float), np.asarray(score[0], float).reshape(-1)
            rows[i].append([round(float(v), 3) for p, s in zip(flat, score) for v in (p[0], p[1], s)])
            boxes[i] = box_of(flat, score, size) if float(np.mean(score[:BODY] >= SURE)) >= 0.5 else None
        count += 1
        if count % 10 == 0:
            say({"progress": round(min(1, count / total), 3) if total else None, "frame": count})
    if not count:
        raise SystemExit("в ролике нет кадров")
    return {"schema": "video-points/v2", "fps": fps, "size": size, "frames": count, "layout": "coco-wholebody-133", "views": rows}


def main() -> int:
    ask = argparse.ArgumentParser()
    ask.add_argument("video", type=Path)
    ask.add_argument("out", type=Path)
    ask.add_argument("--pose", type=Path, required=True)
    ask.add_argument("--det", type=Path)
    ask.add_argument("--views", type=int, choices=(0, 1, 2), default=0)
    ask.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    ask.add_argument("--start", type=float, default=0.0)
    ask.add_argument("--seconds", type=float, default=0.0)
    args = ask.parse_args()
    say = lambda row: print(json.dumps(row), flush=True)
    result = read(args.video, *load(args.pose, args.det, args.device), args.views, say, args.start, args.seconds)
    args.out.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    say({"done": args.out.name, "frames": result["frames"], "views": len(result["views"])})
    return 0


if __name__ == "__main__":
    sys.exit(main())
