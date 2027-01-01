"""The movement of a four-legged beast as a clip of its own skeleton (V-129).

A network that reads a beast from the points of a video gives, frame by frame, how the trunk is turned and where it is, and
17 points of the body: eyes, nose, withers, root of the tail, and of every leg three joints. With them come the lengths of
the bones and the places of the shoulders and hips on the trunk. Here it becomes a skeleton in the pose a beast stands in
and the turns of its bones. The bones bear the names of a human figure: whoever carries the clip onto a character looks at
where the hands are, and hands on the floor are front paws.

Numpy only: the program that runs the network lives in ``beast_capture.py``.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np


def _two_view():
    """The capture beside this file: this module also runs in the Python of the network, where BuildBible is not installed."""
    if __package__:
        from . import two_view
        return two_view
    spec = importlib.util.spec_from_file_location("two_view", Path(__file__).with_name("two_view.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


V = _two_view()
FPS = 30.0
HIPS_M = .5  # the hips of the made skeleton over the floor; whoever carries it scales it to the character
NOSE, WITHERS, PELVIS = 2, 3, 4
LEGS = {"LeftArm": (5, 6, 7), "RightArm": (8, 9, 10), "LeftUpLeg": (11, 12, 13), "RightUpLeg": (14, 15, 16)}
PAWS = (7, 10, 13, 16)
CHAIN = {"Arm": ("Arm", "ForeArm", "Hand"), "UpLeg": ("UpLeg", "Leg", "Foot")}
# how the network itself draws a beast that stands, degrees from straight down, plus is back (measured on three standing figures):
# a movement is carried from this stand to the stand of the character, so what the network always gets a little wrong is taken away
STANDS = {"Arm": (2, -15, -18), "UpLeg": (-22, 48, 0)}
NECK, SNOUT = (0, .5, .87), (0, -.12, .99)
GL = np.array([[0., 1, 0], [0, 0, 1], [1, 0, 0]])  # the network has x ahead, y to the left, z up
ON_HIND = 35.0  # degrees the trunk rises while the beast stands on its hind legs, and
MOSTLY = .5     # so much of the clip: then it is no four-legged movement, and the network guesses it wrong
STRAIGHT = 20.0  # degrees most frames keep to one way while a beast goes straight on, and
SWAYS = 10.0     # so much its trunk may sway to a side then
REACHES = .15    # so much of the body a paw goes down by itself to stand on the floor
CALM = .08      # seconds the height of the body is smoothed over
UNSURE = .35    # how sure the points must be on the whole


def _down(angles):
    a = np.radians(np.asarray(angles, float))
    return np.stack([np.zeros_like(a), -np.cos(a), -np.sin(a)], -1)


def _pitch(angle):
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def _swing(a, b):
    """The shortest turn that brings direction ``a`` to ``b``, by frames."""
    a, b = np.broadcast_arrays(V.unit(np.asarray(a, float)), V.unit(np.asarray(b, float)))
    v, c = np.cross(a, b), np.sum(a * b, -1)
    k = np.zeros(v.shape[:-1] + (3, 3))
    k[..., 0, 1], k[..., 0, 2], k[..., 1, 0] = -v[..., 2], v[..., 1], v[..., 2]
    k[..., 1, 2], k[..., 2, 0], k[..., 2, 1] = -v[..., 0], -v[..., 1], v[..., 0]
    return np.eye(3) + k + k @ k / np.maximum(1 + c, 1e-4)[..., None, None]


def _between(times, wanted, values):
    """Values by a smooth curve through the frames of the network, at the frames of the clip."""
    if len(times) < 2:
        return np.repeat(values[:1], len(wanted), 0)
    slope = np.gradient(values, times, axis=0)
    i = np.clip(np.searchsorted(times, wanted, "right") - 1, 0, len(times) - 2)
    wide = times[i + 1] - times[i]
    t = ((wanted - times[i]) / wide).reshape((-1,) + (1,) * (values.ndim - 1))
    wide = wide.reshape(t.shape)
    return ((2 * t**3 - 3 * t**2 + 1) * values[i] + (t**3 - 2 * t**2 + t) * wide * slope[i]
            + (3 * t**2 - 2 * t**3) * values[i + 1] + (t**3 - t**2) * wide * slope[i + 1])


def _orthogonal(m):
    x = V.unit(m[..., 0])
    y = V.unit(m[..., 1] - np.sum(m[..., 1] * x, -1, keepdims=True) * x)
    return np.stack([x, y, np.cross(x, y)], -1)


def _build(morph):
    """The standing beast: places of its joints, and how much the trunk is tipped for all four paws to be on the floor."""
    at = lambda row: GL @ np.asarray(row, float)
    withers, pelvis, front, hind = (at(morph[k:k + 3]) for k in (0, 3, 6, 9))
    lengths = {"Arm": np.asarray(morph[12:15], float), "UpLeg": np.asarray(morph[15:18], float)}
    ways = {kind: _down(angles) for kind, angles in STANDS.items()}
    drop = {kind: -float((ways[kind][:, 1] * lengths[kind]).sum()) for kind in ways}
    middle = {"Arm": front * (0, 1, 1), "UpLeg": hind * (0, 1, 1)}
    tips = np.radians(np.arange(-30, 30.5, .5))
    apart = [abs((_pitch(a) @ middle["Arm"])[1] - drop["Arm"] - (_pitch(a) @ middle["UpLeg"])[1] + drop["UpLeg"]) for a in tips]
    tip = _pitch(tips[int(np.argmin(apart))])
    hips = (middle["UpLeg"] + pelvis * (0, 1, 1)) / 2
    chest = (middle["Arm"] + withers * (0, 1, 1)) / 2
    own = {"Hips": hips, "Spine": hips + (chest - hips) / 3, "Spine1": hips + (chest - hips) * 2 / 3, "Spine2": chest, "Neck": withers * (0, 1, 1)}
    rest = {name: tip @ p for name, p in own.items()}
    rest["Head"] = rest["Neck"] + V.unit(np.array(NECK)) * float(morph[18])
    for side, sign in (("Left", 1), ("Right", -1)):
        for kind, base in (("Arm", front), ("UpLeg", hind)):
            place = tip @ (base * (sign, 1, 1))
            for name, way, long in zip(CHAIN[kind], ways[kind], lengths[kind]):
                rest[side + name] = place
                place = place + way * long
            if kind == "UpLeg":
                rest[f"{side}ToeBase"] = place
            else:
                rest[f"{side}HandMiddle1"] = place
                rest[f"{side}Shoulder"] = (rest[f"{side}Arm"] + rest["Neck"]) / 2
    floor = min(rest["LeftToeBase"][1], rest["LeftHandMiddle1"][1])
    k = HIPS_M / (rest["Hips"][1] - floor)
    zero = np.array([0, floor, rest["Hips"][2]])
    return {name: (p - zero) * k for name, p in rest.items()}, tip, own["Hips"], k


def _looks(ahead, few):
    """Where the beast looks over the floor, and by how much every frame has to be turned back to it. A beast seen from the side
    may look a little to the camera or a little away from it, and the network takes one for the other, some frames even for a
    beast that comes at you: when it goes straight on, such leaps are taken out. One that turns looks where it begins."""
    ways = np.arctan2(ahead[0], ahead[2])
    middle = lambda a: float(np.arctan2(np.median(np.sin(a - a[len(a) // 2])), np.median(np.cos(a - a[len(a) // 2]))) + a[len(a) // 2])
    whole = middle(ways)
    off = np.angle(np.exp(1j * (ways - whole)))
    if np.quantile(np.abs(off), .8) >= np.radians(STRAIGHT):
        return middle(ways[:few]), np.zeros(len(ways))
    most = np.radians(SWAYS)
    return whole, most * np.tanh(off / most) - off


def solve(lifted: dict, fps: float):
    """``lifted``: ``R`` turns of the trunk to the world, ``body`` its places, ``pts`` the 17 points in the world, ``morph`` the
    build, ``stance`` which paws stand. Gives (rest, turn, where) at ``FPS`` frames a second, as ``two_view.solve`` does."""
    R, body, pts = (np.asarray(lifted[k], float) for k in ("R", "body", "pts"))
    morph, stance = np.asarray(lifted["morph"], float), np.asarray(lifted["stance"], float)
    if len(pts) < 3:
        raise ValueError("в отрезке меньше трёх кадров со зверем")
    size = np.median(np.linalg.norm(pts[:, WITHERS] - pts[:, PELVIS], axis=1)) / np.linalg.norm(morph[:3] - morph[3:6])
    rest, tip, hips, k = _build(morph)
    head_way, back = _looks(GL @ R[:, :, 0].T, max(1, round(.5 * fps)))  # it starts looking where every character looks
    c, s, o, one = np.cos(back), np.sin(back), np.zeros(len(back)), np.ones(len(back))
    turned_back = np.stack([np.stack([c, -s, o], -1), np.stack([s, c, o], -1), np.stack([o, o, one], -1)], 1)  # about the upright of the network
    R, pts = turned_back @ R, np.einsum("tij,tnj->tni", turned_back, pts - body[:, None]) + body[:, None]
    rows = np.arange(len(pts)) / fps
    times = np.arange(int(np.floor(rows[-1] * FPS + 1e-6)) + 1) / FPS
    c, s = np.cos(-head_way), np.sin(-head_way)
    home = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    trunk = _orthogonal(_between(rows, times, home @ GL @ R @ GL.T))
    turned = np.einsum("ij,tnj->tni", home @ GL, pts)
    place = np.einsum("ij,tj->ti", home @ GL, body)
    at = _between(rows, times, place) + np.einsum("tij,j->ti", trunk, hips) * size
    way = lambda a, b: V.unit(_between(rows, times, V.unit(turned[:, b] - turned[:, a])))
    turn = {name: trunk @ tip.T for name in ("Hips", "Spine", "Spine1", "Spine2", "LeftShoulder", "RightShoulder")}
    base = turn["Spine2"]
    anchors = {side + kind: np.einsum("tij,j->ti", trunk, (GL @ morph[row:row + 3]) * (sign, 1, 1)) * size
               for side, sign in (("Left", 1), ("Right", -1)) for kind, row in (("Arm", 6), ("UpLeg", 9))}
    smooth = _between(rows, times, turned - place[:, None])
    pressed = np.clip(_between(rows, times, stance), 0, 1)

    def legs(lower):
        """The turns of the legs; ``lower``: how much further down than the network says a paw has to reach, by frames."""
        for leg, (root, joints) in enumerate(LEGS.items()):
            side, kind = root[:-len("Arm")] if root.endswith("Arm") else root[:-len("UpLeg")], "Arm" if root.endswith("Arm") else "UpLeg"
            above, ways, down = base, _down(STANDS[kind]), np.array([0, -1., 0]) * lower[:, leg, None]
            points = [anchors[root], *(smooth[:, j] + down * share for j, share in zip(joints, (.35, .75, 1)))]
            for name, stands, a, b in zip(CHAIN[kind], ways, points, points[1:]):
                above = _swing(np.einsum("tij,j->ti", above, stands), b - a) @ above
                turn[side + name] = above
            # the toes lie on the floor while the paw stands and go on with it in the air
            flat = _swing(np.einsum("tij,j->ti", above, np.array([0, 1., 0])), np.array([0, 1., 0])) @ above
            stands = pressed[:, leg, None, None]
            turn[side + ("ToeBase" if kind == "UpLeg" else "HandMiddle1")] = _orthogonal(flat * stands + above * (1 - stands))

    legs(np.zeros((len(times), 4)))
    eyes = (turned[:, 0] + turned[:, 1]) / 2
    snout, across = V.unit(_between(rows, times, turned[:, NOSE] - eyes)), way(1, 0)
    neck = way(WITHERS, NOSE)
    turn["Neck"] = _swing(np.einsum("tij,j->ti", base, V.unit(np.array(NECK) * .7 + np.array(SNOUT) * .3)), neck) @ base
    looks, stood = _frame(snout, across), _frame(V.unit(np.array(SNOUT, float)), np.array([1., 0, 0]))
    turn["Head"] = looks @ stood.T
    where = (at - np.array([at[0, 0], 0, at[0, 2]])) * k / size
    level, lower = where[:, 1].copy(), np.zeros((len(times), 4))
    for _ in range(3):  # the height of the body first, then every paw that stands goes the rest of the way itself
        where[:, 1] = level + _on_the_floor(rest, turn, where * (1, 0, 1) + level[:, None] * (0, 1, 0), pressed)
        high = _paws(rest, turn, where) * np.clip((pressed - .5) / .3, 0, 1)
        lower = np.clip(lower + V.soften(high, CALM * FPS / 2) * size / k, -REACHES * size, REACHES * size)
        legs(lower)
    where[:, 1] += V.soften(np.maximum(0, -_paws(rest, turn, where).min(1))[:, None], CALM * FPS / 2)[:, 0]
    return rest, turn, where


def _paws(rest, turn, where):
    """How high every paw is over the place it stands at, by frames."""
    places = V.walk(rest, turn, where)
    return np.stack([places[name][:, 1] - rest[name][1] for name in ("LeftHandMiddle1", "RightHandMiddle1", "LeftToeBase", "RightToeBase")], 1)


def _on_the_floor(rest, turn, where, stands):
    """How much higher the beast has to be, frame by frame, for the paws that stand to be on the floor and none to be under it.
    The network is sure of the legs and less sure of the height: from frame to frame it is off by some shares of the body."""
    low = _paws(rest, turn, where)
    w = np.clip((stands - .5) / .3, 0, 1)
    sure = w.max(1) > .5
    if sure.sum() < 3:
        up = np.full(len(low), -float(np.quantile(low.min(1), .1)))
    else:
        rows = np.arange(len(low))
        up = np.interp(rows, rows[sure], -((low * w).sum(1)[sure] / w.sum(1)[sure]))
    up = V.soften(up[:, None], CALM * FPS)[:, 0]
    under = np.maximum(0, -(low + up[:, None]).min(1))
    return up + V.soften(under[:, None], CALM * FPS / 2)[:, 0]


def _frame(ahead, across):
    x = V.unit(across - np.sum(across * ahead, -1, keepdims=True) * ahead)
    return np.stack([x, np.cross(ahead, x), ahead], -1)


def doubts(lifted: dict, sure) -> list:
    """What makes this capture not to be trusted, in the words of the screen."""
    R, stance, sure = np.asarray(lifted["R"], float), np.asarray(lifted["stance"], float), np.asarray(sure, float)
    rises = np.degrees(np.arcsin(np.clip(R[:, 2, 0], -1, 1)))
    hind = (rises > ON_HIND) & (stance[:, :2].max(1) < .5)
    said = []
    if hind.mean() > MOSTLY:
        said.append("Зверь почти весь отрезок стоит на задних лапах. Эта программа знает только движение на четырёх и здесь ошибается: снимите такой ролик захватом для зверя-гуманоида.")
    if np.median(sure.mean(1)) < UNSURE:
        said.append("Лапы на ролике видны плохо: движение во многом угадано. Лучше ролик, где зверь виден целиком и сбоку.")
    return said


def write(path: Path, rest, turn, where, title: str, more=None) -> None:
    V.write_glb(Path(path), rest, turn, where, FPS, title, more)
