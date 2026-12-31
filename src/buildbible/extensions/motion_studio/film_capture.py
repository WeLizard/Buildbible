"""A movement with a face from one video that shows the figure twice, from the front and from the side.

    python film_capture.py VIDEO OUT.glb --pose POSE.onnx [--det DET.onnx] [--face FACE.task] [--start S] [--seconds S]
                           [--who NAME --memory DIR] [--report REPORT.json]

Three readers one after another on the same frames, and one file that holds everything:

1. ``video_points.py`` finds both figures and follows the points of the body, the hands and the feet;
2. ``two_view.py`` puts the two views together into a skeleton that moves;
3. ``face_worker.py`` finds the face of the front figure, looks at it enlarged and goes with it, and
   ``face_track.py`` turns that into 52 channels of a face. They lie in the clip itself (``extras.face`` of the
   scene), so whoever opens the clip has the body and the face together.

A take may begin in the middle of a feeling, and an arm that is held akimbo looks short. So two things are remembered for a
character: its face at rest and how long its bones are. Every take of ``--who`` leaves its own in ``--memory``, and from
the third one on the middle of them is taken.

A script of its own: it runs in the Python that has the libraries of the readers; nothing of BuildBible is imported.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
AWAY = .5  # the cosine between where the head looks and the front camera: under it (60 degrees) the face is not seen


def neighbour(name: str, folder: Path = HERE):
    """A script that lies beside this one, as a module: the Python is started without the folder on its path."""
    spec = importlib.util.spec_from_file_location(name, folder / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def say(share: float, words: str) -> None:
    print(json.dumps({"progress": round(share, 3), "say": words}, ensure_ascii=False), flush=True)


def pictures(path: Path, start: float, seconds: float):
    """Frames of the piece of the video, as OpenCV reads them (BGR)."""
    import cv2
    video = cv2.VideoCapture(str(path))
    fps = video.get(cv2.CAP_PROP_FPS) or 30.0
    first, last = int(round(start * fps)), int(round((start + seconds) * fps)) if seconds else None
    number = 0
    while True:
        ok, frame = video.read()
        if not ok or (last is not None and number >= last):
            break
        if number >= first:
            yield frame
        number += 1
    video.release()


def front_region(front, size):
    """The part of the picture where the front figure ever is, in shares."""
    import numpy as np
    seen = front[front[..., 2] > .3]
    if not len(seen):
        return None
    pad = .06 * size[0]
    low, high = np.quantile(seen[:, :2], .001, axis=0) - pad, np.quantile(seen[:, :2], .999, axis=0) + pad
    return [float(np.clip(v, 0, 1)) for v in (low[0] / size[0], low[1] / size[1], high[0] / size[0], high[1] / size[1])]


def heads_of(front, size):
    """Where the head of the front figure is in every frame: the middle of its nose, eyes and ears in shares of the
    width of the picture, None where they are not seen."""
    import numpy as np
    points = [frame[:5][frame[:5, 2] > .3] for frame in front]
    return [[float(v) / size[0] for v in np.median(p[:, :2], axis=0)] if len(p) else None for p in points]


@contextlib.contextmanager
def alone(lock: Path, patience: float = 10.0):
    """One process at a time; a lock older than that was left by one that died."""
    until = time.time() + patience
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
            break
        except (FileExistsError, PermissionError):
            if time.time() > until:
                break
            time.sleep(.05)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()


def put(fresh: Path, path: Path, tries: int = 40) -> None:
    """Windows does not replace a file while another process reads it: a moment later it does."""
    for left in range(tries, 0, -1):
        try:
            fresh.replace(path)
            return
        except PermissionError:
            if left == 1:
                raise
            time.sleep(.05)


class Memory:
    """What the takes of one character tell about it, by the content of the video, in a small file."""

    def __init__(self, folder, who: str, what: str = "calm-face", field: str = "starts"):
        name = re.sub(r"[^\w-]+", "_", who.strip())[:60]
        self.path = Path(folder) / f"{what}-{name}.json" if folder and name else None
        self.what, self.field = what, field
        self.starts = self.read()

    def read(self) -> dict:
        if self.path:
            with contextlib.suppress(OSError, ValueError, AttributeError):
                return dict(json.loads(self.path.read_text(encoding="utf-8")).get(self.field) or {})
        return {}

    def add(self, key: str, start) -> None:
        """Several takes of one character may be captured at once: each adds its own to what the others wrote meanwhile.
        A memory that cannot be written costs the next takes a hint, never this one its clip."""
        if not self.path or not start:
            return
        self.starts = {**self.starts, key: start}
        fresh = self.path.with_suffix(f".{os.getpid()}.tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with alone(self.path.with_suffix(".lock")):
                self.starts = {**self.read(), key: start}
                fresh.write_text(json.dumps({"schema": f"{self.what}/v1", self.field: self.starts}, separators=(",", ":")), encoding="utf-8")
                put(fresh, self.path)
        except OSError as exc:
            print(f"Не запомнила, каков персонаж в этом ролике: {exc}", file=sys.stderr)
        finally:
            with contextlib.suppress(OSError):
                fresh.unlink(missing_ok=True)

    def same_kind(self, start):
        return [s for s in self.starts.values() if s.keys() == start.keys() and all(len(s[k]) == len(v) for k, v in start.items())]


def take_of(args) -> str:
    """The name of a take in the memory: the content of the video and where the piece begins."""
    return f"{hashlib.sha256(args.video.read_bytes()).hexdigest()[:16]}@{args.start:g}"


def build_for(args, views, both, fps=24.):
    """(how the character is built by its takes, how it stands straight by them, each None while they are few, how many
    takes tell the build)."""
    import numpy as np
    memory = Memory(args.memory, args.who, "build", "takes")
    if not memory.path:
        return None, None, 0
    bones, stance = views.figure_of(both, fps)
    own = {"bones": [round(float(v), 4) for v in bones], "stance": [round(v, 4) for v in stance or ()]}
    memory.add(take_of(args), own)

    def told(what, size):
        found = [v[what] for v in memory.starts.values() if len(v.get(what) or ()) == size]
        return (np.median(found, axis=0) if len(found) >= 3 else None), len(found)
    (build, takes), (stance, _n) = told("bones", len(bones)), told("stance", 4)
    return build, stance, takes


def face_of(args, front, size, fps, count, head, wrong=()):
    """(track of the face or None, what is said about it). ``head``: how the head is turned, frame by frame; the face of a
    head that looks at the floor is not seen from the front, and what the reader finds there is a cap or a collar.
    ``wrong``: the frames, from and to, where the front figure stands aside though it should not: a face in profile."""
    media = HERE.parent / "media_workbench"
    worker, track = neighbour("face_worker", media), neighbour("face_track", media)
    region = front_region(front, size)
    found = worker.watch((f[:, :, ::-1].copy() for f in pictures(args.video, args.start, args.seconds)), args.face.read_bytes(), fps,
                         region, lambda n: n % 12 == 0 and say(.72 + .2 * n / count, "Смотрю на лицо"), heads=heads_of(front, size))
    hidden = {n for a, b in wrong for n in range(a, b + 1)}
    for n, (f, turn) in enumerate(zip(found["frames"], head)):
        if turn[2][2] < AWAY or n in hidden:
            f.update(ok=0, s=None, h=None, g=None, p=None, at=None)
    if not any(f["ok"] for f in found["frames"]):
        return None, {"found": 0}
    raw = track.Raw(found)
    start = track.start_of(raw)
    memory = Memory(args.memory, args.who)
    memory.add(take_of(args), start)
    # a take that begins with the face out of sight does not show the calm one, and the first face that comes into view
    # may look anywhere; what the other takes told about the character holds all the same
    rest = track.calm(memory.same_kind({name: rows[0] for name, rows in track.rows_of(raw).items()})) if raw.shaped else None
    made = track.make_track(raw, args.video.name, None, rest=rest)
    made["at"] = track.places(found["frames"], fps)
    # which of the two it was counted from, and how far this take's first moments are from the calm face
    told = {"found": made["face_found"], "rest": "character" if rest else "take", "takes_known": len(memory.starts),
            "strongest": track.peaks(made, 8)}
    return made, told


def main() -> int:
    ask = argparse.ArgumentParser()
    ask.add_argument("video", type=Path)
    ask.add_argument("out", type=Path)
    ask.add_argument("--pose", type=Path, required=True)
    ask.add_argument("--det", type=Path)
    ask.add_argument("--face", type=Path)
    ask.add_argument("--start", type=float, default=0.0)
    ask.add_argument("--seconds", type=float, default=0.0)
    ask.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    ask.add_argument("--who", default="")
    ask.add_argument("--memory", type=Path)
    ask.add_argument("--report", type=Path)
    ask.add_argument("--points", type=Path, help="keep the points here, or take them from here when the file is there")
    args = ask.parse_args()
    began = time.time()
    import numpy as np
    points, views = neighbour("video_points"), neighbour("two_view")
    try:
        if args.points and args.points.is_file():
            seen = json.loads(args.points.read_text(encoding="utf-8"))
        else:
            say(.02, "Ищу фигуру спереди и сбоку")
            seen = points.read(args.video, *points.load(args.pose, args.det, args.device), 2,
                               lambda row: say(.04 + .56 * (row.get("progress") or 0), "Смотрю на тело, кисти и стопы"), args.start, args.seconds)
            if args.points:
                args.points.write_text(json.dumps(seen, separators=(",", ":")), encoding="utf-8")
        both = [np.asarray(v, float).reshape(len(v), -1, 3) for v in seen["views"]]
        front, _ = views.sort_views(both)
        say(.62, "Свожу два вида в одно движение")
        build, stance, takes = build_for(args, views, both, float(seen["fps"]))
        rest, turn, where, report, shown = views.solve(both, build, float(seen["fps"]), stance)
        report["build"] = {"by": "character" if build is not None else "take", "takes_known": takes}
        face, about = None, None
        if args.face:
            try:
                face, about = face_of(args, front, seen["size"], float(seen["fps"]), len(front), turn["Head"], report.get("argue", ()))
            except ImportError as exc:
                about = {"problem": f"в этом Python нет библиотеки лица ({exc.name})"}
            except Exception as exc:  # the body is ready: a face that failed must not take it away
                about = {"problem": f"{type(exc).__name__}: {exc}"[:300]}
    except (ValueError, SystemExit) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), flush=True)
        return 2
    say(.94, "Записываю клип")
    report["face"] = about
    report["seconds_spent"] = round(time.time() - began, 1)
    views.write_glb(args.out, rest, turn, where, float(seen["fps"]), args.video.stem, {"filmed": {**shown, "fps": float(seen["fps"])}, **({"face": face} if face else {})})
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
