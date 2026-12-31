"""Face video -> raw per-frame measurements, the part that needs the face library.

A separate program on purpose, like ``speech_worker.py``: BuildBible starts it with the Python that
has the face library (MediaPipe Face Landmarker) and the model file the owner names, so BuildBible
itself needs neither. It imports nothing from BuildBible. Everything that turns the measurements into
a track (filling gaps, smoothing, the neutral face, calibration) is done by BuildBible
(``face_track.py``) and is tested without the library.

  python -I face_worker.py --decoder FFMPEG --video FILE --model FILE --out FILE.json
  python -I face_worker.py --cards SHEET.jpg --cell N --names SHAPE,SHAPE --model FILE --out FILE.json
                           [--fps 24] [--frames N] [--max-side 1920] [--region X0,Y0,X1,Y1] [--dots]

Frames come from the decoder as PPM pictures through a pipe (each one says its own size, so a turned
phone video is read the right way; folders with any letters are fine). The face may be a small part of the
picture (a whole figure in the frame, a video with the figure drawn twice): the program finds it itself, looks at
that part enlarged and goes with it from frame to frame; when it loses the face, it looks around and finds it again
(``Follower``). ``--region`` (shares of the picture) says where to look when there are several faces.

Per frame it writes whether a face was found, the 52 blend shape scores in the order of ``--channels`` (the model's
own names), head rotation (yaw, pitch, roll in degrees), where the face is (``at``: the middle and the side of a square
that holds on to the eyes and the mouth, shares of the width of the picture), measurements of the face in the picture (``g``: ``GEO``), all
divided by the distance of the outer eye corners: lid gap / eye width per eye, mouth width, inner lip gap, lower cheek
width, and how far the mouth corners sit above the line of the lips' middle; and a few points of the face in the space
of the head (``p``: x, y, z of each of ``KEYS``), where a bowed head does not look like lowered brows, with where the
iris of each eye stands between its corners, to the subject's left (left eye, right eye) and up, in widths of the eye.
Every picture is looked at ``1 + len(LOOKS)`` times from squares a little apart, and the mean is written: where a brow
is said to be depends on where the edge of the square happens to lie, and the square rides with the head. How far the
looks go apart is the error of the reader; it is written too (``noise``), and ``face_track.quiet`` takes off as much.
A face that screams or bares its teeth is not recognised as it is: the library knows faces of ordinary photographs. It does
recognise one in a softened picture, or in one pressed together from above. So a lost face is looked at in several such ways
(``EASE``) where it was last seen, and is taken when a few of them see the same (``alike``) and the eyes are still about where they
were (``stays``): of puffed cheeks all the looks together make a face with its eyes in the fringe and the lashes for a mouth.
Softening moves the lines a little; how much, is learnt on frames of the same video that are read both ways, and taken off, and
a softened stretch that does not go on from the frames beside it is given up (``doubted``).
Where a face bares its teeth, cries or squeezes its eyes shut, the library finds it and still draws the mouth and the lids wrong.
There the picture itself is asked (``face_colour.py``): the outline of the mouth is taken from its colours, and ``c`` tells how far
each eye is open (left, right: 1 is open, 0 is shut) and what share of the bared mouth is teeth.
With ``--dots`` every frame also has ``d``: the points of the lines of the face (``DOTS``) as they lie in the picture, x and
y in ten-thousandths of its width, for a person who wants to see what the reader has caught; ``dots`` names the lines.
``--cards`` reads a sheet of square pictures of one character instead: its calm face, then the face with each of the named
shapes on; what is written is how far the reader sees each of them move the face (``face_track.cards``).
Prints ``PROGRESS <done> <of>``; a failure is one ``ERROR: …`` line and exit code 2.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import math
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Points of the face mesh of the model (478 points). The subject's left eye is on the right of the picture.
EYE_L = dict(lids=[(386, 374), (385, 380), (387, 373)], corners=(362, 263))
EYE_R = dict(lids=[(159, 145), (158, 153), (160, 144)], corners=(33, 133))
MOUTH, LIPS, CHEEK, IOD = (61, 291), (13, 14), [(58, 288), (172, 397)], (33, 263)
GEO = ["lid_l", "lid_r", "mouth_w", "lip_gap", "cheek_w", "corner"]
IRIS = (473, 468)
KEYS = {"brow_in_l": (285, 336, 295), "brow_in_r": (55, 107, 65), "brow_out_l": (276, 300, 283), "brow_out_r": (46, 70, 53),
        "eye_l": EYE_L["corners"], "eye_r": EYE_R["corners"], "nose": (2,), "lip_top": LIPS[:1], "lip_low": LIPS[1:],
        "corner_l": MOUTH[1:], "corner_r": MOUTH[:1], "chin": (152,)}  # l: the subject's left
# The lines of the face a person knows it by: a name, whether the line comes back to its beginning, its points in order.
DOTS = [("oval", True, (10, 297, 284, 389, 454, 361, 397, 379, 400, 152, 176, 150, 172, 132, 234, 162, 54, 67)),
        ("eye_l", True, (263, 387, 385, 398, 362, 381, 374, 390)), ("eye_r", True, (33, 160, 158, 173, 133, 154, 145, 163)),
        ("brow_l", False, (300, 334, 296, 336)), ("brow_r", False, (70, 105, 66, 107)), ("nose", False, (6, 5, 4)), ("wings", False, (98, 2, 327)),
        ("lips", True, (61, 40, 37, 0, 267, 270, 291, 321, 314, 17, 84, 91)), ("mouth", True, (78, 81, 13, 311, 308, 402, 14, 178))]
LINES = [i for _name, _closed, line in DOTS for i in line]
SEE = 2.2       # the square that is looked at, in sizes of the face
HOLD = 4.2      # the same square by the eyes and the mouth: in the hypotenuse of the eyes' distance and the way down to the mouth
LOOKS = ((.025, -.02, 1.07), (-.025, .02, .94))  # the other looks: aside, down (shares of the square) and how much wider
NOTHING = {"ok": 0, "s": None, "h": None, "g": None, "p": None, "c": None, "at": None}
START = .4      # seconds a clip begins with: the calm face
BY_LIPS = {"g": [GEO.index(name) for name in ("mouth_w", "lip_gap", "corner")],
           "p": [3 * list(KEYS).index(name) + axis for name in ("lip_top", "lip_low", "corner_l", "corner_r") for axis in range(3)]}
LOST_FAR = 60   # a head turned farther than this many degrees is not the face to follow
# How a lost face is looked at: softened by so much, pressed to so much of its height.
EASE = ((3, 1), (4, 1), (5, 1), (6, 1), (8, 1), (4, .8), (5, .8), (6, .8), (8, .8), (4, .65), (5, .65), (8, .65))
ALIKE, COMPANY = .15, 3  # so many looks saw the same face when its lines lie nearer than this, in the distance of the outer eye corners
STRAY = .2      # how far the eyes may go from one picture to the next for a softened look to be believed, in the same distance
SAMPLES = 16    # frames a video is learnt by: how the softened looks differ from the plain one on this very face
LEAP, FEW = 1.25, 2  # a mouth does not get so many times wider from one picture to the next; so few softened pictures only twitch


def euler(m):
    """yaw, pitch, roll (degrees) of the 4x4 face transform (camera frame, y up, z toward the camera)."""
    yaw = math.degrees(math.atan2(m[0][2], m[2][2]))
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, -m[1][2]))))
    roll = math.degrees(math.atan2(m[1][0], m[1][1]))
    return [yaw, pitch, roll]


def geometry(p):
    """The six measurements of one frame from points ``p`` [(x, y) in pixels]."""
    def d(a, b):
        return math.hypot(p[a][0] - p[b][0], p[a][1] - p[b][1])
    iod = max(1e-6, d(*IOD))

    def lid(eye):
        return sum(d(u, low) for u, low in eye["lids"]) / len(eye["lids"]) / max(1e-6, d(*eye["corners"]))
    ux, uy = (p[IOD[1]][0] - p[IOD[0]][0]) / iod, (p[IOD[1]][1] - p[IOD[0]][1]) / iod
    down = (-uy, ux)  # picture y points down
    mid = ((p[LIPS[0]][0] + p[LIPS[1]][0]) / 2, (p[LIPS[0]][1] + p[LIPS[1]][1]) / 2)
    ends = ((p[MOUTH[0]][0] + p[MOUTH[1]][0]) / 2, (p[MOUTH[0]][1] + p[MOUTH[1]][1]) / 2)
    corner = ((mid[0] - ends[0]) * down[0] + (mid[1] - ends[1]) * down[1]) / iod  # + : corners up
    cheek = sum(d(a, b) for a, b in CHEEK) / len(CHEEK) / iod
    return [lid(EYE_L), lid(EYE_R), d(*MOUTH) / iod, d(*LIPS) / iod, cheek, corner]


def held(p):
    """The square of the face by its eyes and mouth: (x, y, side). The outline of the face grows with an open mouth and
    jumps with a cap or a collar; a picture cut out by it jumps too."""
    eyes = [[(p[a][c] + p[b][c]) / 2 for c in (0, 1)] for a, b in (EYE_L["corners"], EYE_R["corners"])]
    high = [(a + b) / 2 for a, b in zip(*eyes)]
    low = [(p[MOUTH[0]][c] + p[MOUTH[1]][c]) / 2 for c in (0, 1)]
    return (high[0] + low[0]) / 2, (high[1] + low[1]) / 2, HOLD * math.hypot(math.dist(*eyes), math.dist(high, low))


def turned(p, m):
    """``KEYS`` in the space of the head: points ``p`` [(x, y, depth) in pixels] turned back by the face transform ``m``,
    from the middle between the eyes, in shares of the distance between their outer corners; then where the eyes look."""
    axes = []
    for c in range(3):
        v = [m[r][c] for r in range(3)]
        k = math.sqrt(sum(x * x for x in v)) or 1.0
        axes.append([x / k for x in v])

    def at(points):
        q = [sum(p[i][c] for i in points) / len(points) for c in range(3)]
        q = (q[0], -q[1], -q[2])  # the picture's y goes down and its depth away from the camera
        return [sum(a[c] * q[c] for c in range(3)) for a in axes]
    iod = max(1e-6, math.dist(at(IOD[:1]), at(IOD[1:])))
    left, right = at(EYE_L["corners"]), at(EYE_R["corners"])
    middle = [(a + b) / 2 for a, b in zip(left, right)]
    out = [(v - c) / iod for points in KEYS.values() for v, c in zip(at(points), middle)]
    if len(p) <= max(IRIS):
        return out + [0.0] * 4
    looks = [[(a - b) / max(1e-6, math.dist(at(eye["corners"][:1]), at(eye["corners"][1:]))) for a, b in zip(at((iris,)), corner)]
             for iris, eye, corner in zip(IRIS, (EYE_L, EYE_R), (left, right))]
    return out + [looks[0][0], looks[1][0], looks[0][1], looks[1][1]]


def mean(looks):
    """One face out of several looks at it."""
    def middle(rows):
        return [sum(column) / len(looks) for column in zip(*rows)]
    return {"points": [middle(p) for p in zip(*(s["points"] for s in looks))], "m": [middle(r) for r in zip(*(s["m"] for s in looks))],
            "scores": {c: sum(s["scores"].get(c, 0.0) for s in looks) / len(looks) for c in looks[0]["scores"]}}


def alike(looks):
    """One face out of looks of which some may have seen nonsense: the largest company that agrees with one of them (of two as
    large, the closer one), or None when too few agree. The library is as sure of the nonsense, but it seldom comes out the same."""
    company, far = [], 0.0
    for a in looks:
        ways = [(b, 0.0 if b is a else apart(a, b)) for b in looks]
        near = [(b, d) for b, d in ways if d < ALIKE]
        off = sum(d for _b, d in near) / len(near)
        if (len(near), -off) > (len(company), -far):
            company, far = [b for b, _d in near], off
    return mean(company) if len(company) >= COMPANY else None


def apart(a, b):
    """How far the lines of the face lie from each other in two looks at one picture, in the distance of the outer eye corners."""
    a, b = a["points"], b["points"]
    return sum(math.dist(a[i][:2], b[i][:2]) for i in LINES) / len(LINES) / max(1e-6, (wide(a) + wide(b)) / 2)


def wide(p):
    return math.dist(p[IOD[0]][:2], p[IOD[1]][:2])


def eyes(p):
    """The middle between the eyes, by their corners: where a face is, whatever its mouth does."""
    ends = (*EYE_L["corners"], *EYE_R["corners"])
    return [sum(p[i][c] for i in ends) / len(ends) for c in (0, 1)]


def stays(seen, last, gap=0):
    """Whether a face can be the one of the picture before (with ``gap`` pictures between them): the eyes are about there, as far
    from each other and as level."""
    (now, was), size = (seen["points"], last["points"]), max(1e-6, wide(last["points"]))

    def level(p):
        return math.atan2(p[IOD[1]][1] - p[IOD[0]][1], p[IOD[1]][0] - p[IOD[0]][0])
    turn = abs(level(now) - level(was))
    return math.dist(eyes(now), eyes(was)) < STRAY * size * (1 + min(gap, 10) / 10) and .75 < wide(now) / size < 1.33 and min(turn, math.tau - turn) < .35


def doubted(frames, eased):
    """The frames of a clip read by softened looks (``eased``, in order) that are better drawn over by a line. A mouth drawn together
    on puffed cheeks is read twice as wide when it is softened: a stretch whose mouth leaps at every end that can be judged was not
    seen. And a frame or two between ones seen as they are would only twitch: the two ways of looking differ by a little."""
    width, runs, out = GEO.index("mouth_w"), [], []
    for n in eased:
        if runs and runs[-1][-1] == n - 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    for run in runs:
        ends = [(frames[i]["g"][width], frames[n]["g"][width]) for i, n in ((run[0] - 1, run[0]), (run[-1] + 1, run[-1]))
                if 0 <= i < len(frames) and frames[i]["ok"]]
        leaps = [max(pair) > LEAP * min(pair) for pair in ends]
        if leaps and all(leaps) or len(ends) == 2 and len(run) <= FEW:
            out += run
    return out


class Follower:
    """Finds the face in the picture and goes with it: every frame is looked at only round the place where the face
    was in the frame before, enlarged. ``see(square)`` answers what the library sees in one square piece. ``head``: the
    middle of the eyes and the nose in the picture, when who asks knows it: a hand or a bag before a hidden face is not it.
    ``ease(square)``: harder looks at one piece, a list of what they saw, for a face that is lost; a face that was taken from
    them says so of itself (``eased``)."""

    def __init__(self, look, region=None, ease=None):
        self.see, self.ease, self.region, self.box, self.lost, self.head = look, ease, region, None, 0, None
        self.last, self.gap, self.place = None, 0, None  # the face that was seen last, how many pictures ago, and the square of it

    def look(self, square):
        seen = self.see(square)
        return seen if seen and self.on(seen, self.head) else None

    @classmethod
    def on(cls, seen, head):
        """Whether what is seen is on the head, when it is known where that is: the face takes less than a half of its square."""
        x, y, side = cls.around(seen)
        return not head or math.hypot(x - head[0], y - head[1]) <= side / 3

    def squares(self, w, h):
        """Pieces to search a whole picture by: it all, then smaller and smaller ones that overlap by a half."""
        x0, y0, x1, y1 = self.region or (0, 0, 1, 1)
        x0, y0, x1, y1 = x0 * w, y0 * h, x1 * w, y1 * h
        wide, high = x1 - x0, y1 - y0
        yield [((x0 + x1) / 2, (y0 + y1) / 2, max(wide, high))]
        for share in (.62, .42, .28):
            side = share * max(high, wide * .5)
            nx, ny = max(1, math.ceil(wide / side * 2) - 1), max(1, math.ceil(high / side * 2) - 1)
            yield [(x0 + side / 2 + (wide - side) * (i / (nx - 1) if nx > 1 else .5),
                    y0 + side / 2 + (high - side) * (j / (ny - 1) if ny > 1 else .5), side) for j in range(ny) for i in range(nx)]

    @staticmethod
    def around(seen):
        xs, ys = [p[0] for p in seen["points"]], [p[1] for p in seen["points"]]
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, SEE * max(max(xs) - min(xs), max(ys) - min(ys))

    def search(self, w, h):
        for pieces in self.squares(w, h):
            found = [s for s in map(self.look, pieces) if s and abs(euler(s["m"])[0]) < LOST_FAR]
            if found:  # the largest face that looks here
                return self.around(max(found, key=lambda s: self.around(s)[2] * math.cos(math.radians(euler(s["m"])[0]))))
        return None

    def next(self, w, h, head=None):
        """What is seen in the next frame, or None."""
        self.head = head
        seen = self.plain(w, h)
        if self.ease and self.last and not (seen and self.follows(seen)):
            # not seen, or it jumped: a quick head, another shot, or nonsense seen in a face that is still there
            seen = self.harder() or (seen if seen and self.sure(seen) else None)
            if not seen:
                self.box, self.lost = None, self.lost or 1
        if seen:
            self.place = seen.pop("place", None) or held(seen["points"])
            self.last, self.gap = seen, 0
        else:
            self.gap += 1
        return seen

    def follows(self, seen):
        """Whether what is seen as it is goes on from the face before. Between frames that were hardly read it is doubted more."""
        return stays(seen, self.last, self.gap) and ("eased" not in self.last or apart(seen, self.last) < ALIKE)

    def sure(self, seen):
        """Whether the same is seen from squares a little aside: nonsense seldom is."""
        x, y, side = held(seen["points"])
        return all(s and apart(s, seen) < ALIKE for s in (self.look((x + right * side, y + down * side, side * wider)) for right, down, wider in LOOKS))

    def harder(self):
        """A face that is not seen as it is, looked at in other ways where it was: in every frame of the first second or so,
        then now and then. The square goes with the eyes and stays as large: softened, a mouth is read narrower than it is."""
        if self.gap >= 24 and self.gap % 6:
            return None
        seen = alike([s for s in self.ease(self.place) if s and self.on(s, self.head) and stays(s, self.last, self.gap)])
        if not seen:
            return None
        self.box, self.lost = self.around(seen), 0
        (x, y, side), now, was = self.place, eyes(seen["points"]), eyes(self.last["points"])
        return {**seen, "eased": True, "place": (x + now[0] - was[0], y + now[1] - was[1], side)}

    def plain(self, w, h):
        """What is seen in the frame as it is."""
        if self.box is None:
            # a lost face is looked for where it was, and all over the picture at once and then twice a second, not in every frame
            if self.lost % 12 == 0:
                self.box = self.search(w, h)
            if self.box is None and self.place and self.look(self.place):
                self.box = self.place
            if self.box is None:
                self.lost += 1
                return None
        x, y, side = self.box
        for wider in (1, 1.5, .75):
            seen = self.look((x, y, side * wider))
            if seen:
                break
        else:
            self.lost += 1
            if self.lost > 6:
                self.box = None
                self.lost = 1
            return None
        nx, ny, now = self.around(seen)
        if max(abs(nx - x), abs(ny - y)) > .12 * side or not .8 < now / side < 1.25:
            again = self.look((nx, ny, now))  # it went aside: once more, with the face in the middle
            if again:
                seen, (nx, ny, now) = again, self.around(again)
        self.box, self.lost = (nx, ny, side + (now - side) * .35 if .7 < now / side < 1.4 else now), 0
        return seen


def read_ppm(stream):
    """One PPM picture from the pipe: (width, height, rgb bytes), or None at the end."""
    head, fields = b"", []
    while len(fields) < 4:
        c = stream.read(1)
        if not c:
            return None
        if c == b"#":
            while c not in (b"\n", b""):
                c = stream.read(1)
            continue
        if c.isspace():
            if head:
                fields.append(head)
                head = b""
            continue
        head += c
    if fields[0] != b"P6" or int(fields[3]) != 255:
        raise ValueError("the decoder gave a picture of an unknown kind")
    w, h = int(fields[1]), int(fields[2])
    data = stream.read(w * h * 3)
    if len(data) != w * h * 3:
        return None
    return w, h, data


def decoded(decoder, video, side):
    """Pictures of a video from the decoder, not larger than ``side``: (width, height, rows of RGB)."""
    import numpy as np
    scale = f"scale=w='if(gt(iw,ih),min(iw,{side}),-2)':h='if(gt(iw,ih),-2,min(ih,{side}))'"
    run = subprocess.Popen([decoder, "-v", "error", "-nostdin", "-i", video, "-an", "-vf", scale,
                            "-f", "image2pipe", "-vcodec", "ppm", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    count = 0
    try:
        while True:
            picture = read_ppm(run.stdout)
            if picture is None:
                break
            w, h, data = picture
            count += 1
            yield np.frombuffer(data, dtype=np.uint8).reshape(h, w, 3)
        errors = run.stderr.read().decode("utf-8", "replace").strip()
        run.wait()
        if not count:
            raise ValueError("в видео нет кадров" + (f" ({errors.splitlines()[-1][:200]})" if errors else ""))
    finally:
        if run.poll() is None:
            run.kill()


def beside(name):
    """A module that lies beside this program: neither is a part of a package here."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


def cards(sheet, cell, count):
    """The square pictures of a sheet, row by row: one face with one shape on each."""
    import cv2
    import numpy as np
    whole = cv2.imdecode(np.fromfile(sheet, dtype=np.uint8), cv2.IMREAD_COLOR)
    across = whole.shape[1] // cell if whole is not None else 0
    if not across or (count - 1) // across * cell + cell > whole.shape[0]:
        raise ValueError("лист снимков лица не прочитан")
    for i in range(count):
        x, y = i % across * cell, i // across * cell
        yield whole[y:y + cell, x:x + cell, ::-1].copy()


def watch(pictures, model, fps, region=None, say=lambda done: None, still=False, heads=None, dots=False):
    """Measurements of the face in every picture of a clip (rows of RGB): what ``face_track.Raw`` reads.
    ``still``: the pictures are not a clip, the face is found in each anew. ``heads``: where the head is in every picture
    (x, y in shares of its width, or None), when the body has been followed already. ``dots``: the lines of the face too."""
    import cv2
    import mediapipe as mp
    import numpy as np
    from mediapipe.tasks import python as mpt
    from mediapipe.tasks.python import vision
    colour = beside("face_colour")

    opts = vision.FaceLandmarkerOptions(
        base_options=mpt.BaseOptions(model_asset_buffer=model), running_mode=vision.RunningMode.IMAGE, num_faces=1,
        output_face_blendshapes=True, output_facial_transformation_matrixes=True,
        min_face_detection_confidence=0.3, min_face_presence_confidence=0.3)
    channels, frames, spread, size, samples, every, eased = [], [], [], None, [], 1, []
    drawn, plainly, squares = {}, {}, []  # how far the lips of a frame went to where the picture shows them, the frame without it, its eyes

    def row(seen):
        return {"s": [seen["scores"].get(c, 0.0) for c in channels], "h": euler(seen["m"]), "g": geometry(seen["points"]), "p": turned(seen["points"], seen["m"])}

    def written(seen, w, teeth, at):
        return {"ok": 1, **{k: [round(v, 3 if k == "h" else 5) for v in vs] for k, vs in row(seen).items()}, "c": [1.0, 1.0, round(teeth, 3)], "at": [round(v / w, 5) for v in held(at["points"])],
                **({"d": [round(seen["points"][i][c] / w * 1e4) for _name, _round, line in DOTS for i in line for c in (0, 1)]} if dots else {})}

    def seen_in(picture, square, lm, soft=0, high=1):
        """What the library sees in a square of a picture, in the places of the whole picture, or None. ``soft``: how much
        the square is softened, ``high``: how much of its height is left."""
        x, y, side = square
        out = 512 if side <= 512 or soft else min(1024, int(side))
        k = out / max(side, 8)
        piece = cv2.warpAffine(picture, np.float32([[k, 0, out / 2 - x * k], [0, k * high, out / 2 - y * k * high]]), (out, out),
                               flags=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
        r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.GaussianBlur(piece, (0, 0), soft) if soft else piece))
        if not r.face_blendshapes:
            return None
        return {"points": [(x + (q.x - .5) * side, y + (q.y - .5) * side / high, q.z * side) for q in r.face_landmarks[0]],
                "scores": {c.category_name: float(c.score) for c in r.face_blendshapes[0]},
                "m": [[float(v) for v in line] for line in np.asarray(r.facial_transformation_matrixes[0])]}

    def head_of(n, w):
        head = heads[n] if heads and n < len(heads) else None
        return head and (head[0] * w, head[1] * w)

    def packed(picture):
        return cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 95])[1]

    with contextlib.ExitStack() as open_, ThreadPoolExecutor(len(LOOKS)) as aside:
        lm, *others = [open_.enter_context(vision.FaceLandmarker.create_from_options(opts)) for _ in range(1 + len(LOOKS))]

        def look(square, lm=lm):
            return seen_in(rgb, square, lm)

        def ease(square, picture=None):
            """A face the library does not recognise as it is, looked at in other ways."""
            whole, readers = rgb if picture is None else picture, (lm, *others)
            return [seen for part in range(0, len(EASE), len(readers))
                    for seen in aside.map(lambda way, one: seen_in(whole, square, one, *way), EASE[part:part + len(readers)], readers)]

        def again(first, square, lm):
            """The same face once more, or nothing: a wider square may show another one."""
            seen = look(square, lm)
            return seen if seen and math.dist(held(seen["points"])[:2], held(first["points"])[:2]) < square[2] / 12 else None
        eye = Follower(look, region, None if still else ease)
        for rgb in pictures:
            h, w = rgb.shape[:2]
            size = [w, h]
            if still:
                eye = Follower(look, region)
            r = eye.next(w, h, head_of(len(frames), w))
            channels = channels or [c for c in r["scores"] if c != "_neutral"] if r else channels
            if r and "eased" in r:
                eased.append(len(frames))
            elif r:
                x, y, side = held(r["points"])
                looks = [r, *filter(None, aside.map(lambda way, lm: again(r, (x + way[0] * side, y + way[1] * side, side * way[2]), lm), LOOKS, others))]
                r = mean(looks)
                if len(looks) > 1:
                    rows = [row(s) for s in looks]
                    spread.append({k: np.std([one[k] for one in rows], axis=0, ddof=1) for k in rows[0]})
                if not still and len(frames) % every == 0:
                    samples.append((packed(rgb), r))
                    if len(samples) > SAMPLES:
                        samples, every = samples[::2], every * 2
            n = len(frames)
            mouth = colour.bared(rgb, r["points"]) if r else None
            frames.append(written(r, w, mouth["teeth"] if mouth else 0.0, r) if r else dict(NOTHING))
            share = colour.ramp(mouth["beyond"], *colour.BEYOND) if mouth else 0
            if share:
                drawn[n], plainly[n] = share, frames[n]
                frames[n] = written({**r, "points": colour.outlined(r["points"], mouth, share)}, w, mouth["teeth"], r)
            squares.append(colour.around_eyes(rgb, r["points"], (EYE_L["corners"], EYE_R["corners"])) if r and not still else None)
            say(len(frames))
        begin = [n for n, f in enumerate(frames[:1 if still else max(1, round(START * fps))]) if f["ok"]]
        if sum(n in drawn for n in begin) * 2 > len(begin):  # a moustache or paint: this face is like an open mouth when it is calm, too
            for n, as_read in plainly.items():
                frames[n] = as_read
            drawn = {}
        for side in (0, 1) if not still else ():
            seen = colour.opened([s and s[side] for s in squares], [f["g"][side] if f["ok"] else 0.0 for f in frames])
            for f, share in zip(frames, seen):
                if f["ok"]:
                    f["c"][side] = share
        both = [(row(plain), row(seen)) for picture, plain in (samples if eased else [])
                for seen in [alike([s for s in ease(held(plain["points"]), cv2.imdecode(picture, cv2.IMREAD_COLOR)) if s and stays(s, plain)])] if seen]
        for k in ("h", "g", "p") if len(both) > 2 else ():
            off = np.median([np.subtract(plain[k], soft[k]) for plain, soft in both], axis=0)
            for n in eased:
                own = off.copy()
                own[BY_LIPS.get(k, [])] *= 1 - drawn.get(n, 0)  # lips that lie where the picture shows them are not softened
                frames[n][k] = [round(v, 3 if k == "h" else 5) for v in np.add(frames[n][k], own).tolist()]
        for n in doubted(frames, eased):
            frames[n] = dict(NOTHING)
    noise = {k: [round(v, 6) for v in np.median([s[k] for s in spread], axis=0).tolist()] for k in ("s", "h", "g", "p")} if spread else None
    return {"fps": fps, "size": size, "channels": channels, "geometry": GEO, "keys": list(KEYS), "frames": frames, **({"noise": noise} if noise else {}),
            **({"dots": [[name, len(line), closed] for name, closed, line in DOTS]} if dots else {})}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--decoder")
    ap.add_argument("--video")
    ap.add_argument("--cards")
    ap.add_argument("--cell", type=int, default=512)
    ap.add_argument("--names", default="")
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fps", type=float, default=24.0)
    ap.add_argument("--frames", type=int, default=0)
    ap.add_argument("--max-side", type=int, default=1920)
    ap.add_argument("--region", default="")
    ap.add_argument("--dots", action="store_true")
    a = ap.parse_args()
    names = [n for n in a.names.split(",") if n]
    if not (a.cards and names or a.video and a.decoder):
        ap.error("--video with --decoder, or --cards with --names")
    try:
        import cv2  # noqa: F401
        import mediapipe  # noqa: F401
        import numpy  # noqa: F401
    except ImportError as exc:
        print(f"ERROR: в этом Python нет библиотеки распознавания лица ({exc.name})", flush=True)
        return 2
    try:
        model = open(a.model, "rb").read()
    except OSError as exc:
        print(f"ERROR: файл модели не прочитан: {exc}", flush=True)
        return 2
    try:
        region = [float(v) for v in a.region.split(",")] if a.region else None
        if region and not (len(region) == 4 and 0 <= region[0] < region[2] <= 1 and 0 <= region[1] < region[3] <= 1):
            raise ValueError
    except ValueError:
        print("ERROR: участок кадра задаётся четырьмя долями: слева, сверху, справа, снизу", flush=True)
        return 2
    try:
        pictures = cards(a.cards, a.cell, len(names) + 1) if a.cards else decoded(a.decoder, a.video, max(64, a.max_side))
        found = watch(pictures, model, a.fps if a.fps > 0 else 24.0, region,
                      lambda done: done % 10 == 0 and print(f"PROGRESS {done} {max(a.frames, done)}", flush=True), bool(a.cards), dots=a.dots)
        if a.cards:
            found = beside("face_track").cards(found, names)
    except Exception as exc:  # a broken frame or model: one plain line for the owner
        print("ERROR: " + (str(exc) if isinstance(exc, ValueError) else f"разбор кадров не удался: {type(exc).__name__}: {exc}"), flush=True)
        return 2
    with open(a.out, "w", encoding="utf-8") as out:
        json.dump(found, out, separators=(",", ":"))
    print("PROGRESS 1 1", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
