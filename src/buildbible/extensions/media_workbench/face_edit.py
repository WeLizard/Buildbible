"""What a person changes in a face track after it was read off a video, and the track with these changes.

The track itself is never changed: the changes are a small document beside it, and the new track is counted anew from
the one that was read. So every slider goes back to its zero without a trace, and an edit may be continued tomorrow.
The page counts the same on every move of a slider (``extensions/face_video/ui/edit.mjs``); what is saved and what an
agent asks for is counted here. One set of cases checks both (``tests/test_face_edit.py``).

The document: ``{"calm": 0..1, "gain": 0.5..2, "off": [groups], "held": [groups], "keys": [{"c", "t", "v", "spread"}]}``

* ``calm`` takes the trembling off: a course is parted in the slow one and what stands out of it, and what stands out by
  little goes. A blink and a shout stand out by much and stay;
* ``gain`` makes the expression stronger or weaker. The lids and the look are left alone: twice as shut is not more
  feeling, and eyes that look twice as far aside look at something else;
* ``off``: a part of the face stays calm; ``held``: the two sliders do not touch a part;
* ``keys``: by hand, the value of one channel at one moment. Round it the course comes back to its own within ``spread``
  seconds; between two keys that stand close it goes straight from the one to the other.

What was put by hand goes along in the track apart (``hand``): the player of a character finds the strength of its own
shapes by how far the face of the video went (``moves``), and a value given by a person is no measurement.
"""
from __future__ import annotations

import math
from bisect import bisect_left, insort
from operator import mul
from typing import Any, Dict, List, Optional, Sequence, Tuple

GROUPS = {"brows": "Брови", "eyes": "Глаза", "mouth": "Рот", "cheeks": "Нос и щёки", "head": "Голова"}
HEAD = ["headYaw", "headPitch", "headRoll"]
HEAD_FAR = 90.0                    # degrees a key may turn the head
CALM = (0.0, 1.0)
GAIN = (0.5, 2.0)
SPREAD = (0.04, 3.0)               # seconds a key reaches to each side
USUAL_SPREAD = 0.25
MOST_KEYS = 2000
STILL = {"calm": 0.0, "gain": 1.0, "off": [], "held": [], "keys": []}


def group_of(channel: str) -> str:
    if channel in HEAD or channel.startswith("head"):
        return "head"
    if channel.startswith("brow"):
        return "brows"
    if channel.startswith("eye"):
        return "eyes"
    return "mouth" if channel.startswith(("jaw", "mouth", "tongue")) else "cheeks"


def _no_gain(channel: str) -> bool:
    return channel.startswith(("eyeBlink", "eyeLook"))


def _number(value: Any, low: float, high: float, what: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{what}: нужно число от {low:g} до {high:g}")
    return float(value)


def check(edit: Any, channels: Sequence[str]) -> Dict[str, Any]:
    """The document with everything in its place, or a plain reason."""
    if not isinstance(edit, dict):
        raise ValueError("правки дорожки описаны неверно")
    extra = set(edit) - set(STILL)
    if extra:
        raise ValueError("в правках дорожки есть незнакомое: " + ", ".join(sorted(map(str, extra))))
    out: Dict[str, Any] = {"calm": round(_number(edit.get("calm", 0.0), *CALM, "«Приглушить дрожь»"), 4),
                           "gain": round(_number(edit.get("gain", 1.0), *GAIN, "«Усилить эмоцию»"), 4)}
    for name in ("off", "held"):
        got = edit.get(name) or []
        if not isinstance(got, list) or any(g not in GROUPS for g in got):
            raise ValueError("части лица: " + ", ".join(GROUPS))
        out[name] = [g for g in GROUPS if g in got]
    keys = edit.get("keys") or []
    if not isinstance(keys, list) or len(keys) > MOST_KEYS or not all(isinstance(k, dict) for k in keys):
        raise ValueError(f"ключи руками — список, не больше {MOST_KEYS}")
    placed: Dict[Tuple[str, float], Dict[str, Any]] = {}
    for key in keys:
        channel = key.get("c")
        if channel not in HEAD and channel not in channels:
            raise ValueError(f"в дорожке нет канала «{channel}»")
        far = HEAD_FAR if channel in HEAD else 1.0
        one = {"c": channel, "t": round(_number(key.get("t"), 0, 1e5, "время ключа"), 4),
               "v": round(_number(key.get("v"), -far if channel in HEAD else 0.0, far, f"значение ключа «{channel}»"), 4),
               "spread": round(_number(key.get("spread", USUAL_SPREAD), *SPREAD, "охват ключа"), 4)}
        placed[(channel, one["t"])] = one  # two keys of one channel at one moment: the last one
    out["keys"] = sorted(placed.values(), key=lambda k: (k["c"], k["t"]))
    return out


def is_still(edit: Dict[str, Any]) -> bool:
    """Nothing is changed by it: a lock alone changes nothing."""
    return not edit["calm"] and edit["gain"] == 1.0 and not edit["off"] and not edit["keys"]


def _smooth(values: Sequence[float], sigma: float) -> List[float]:
    reach = max(1, int(3 * sigma))
    bell = [math.exp(-0.5 * (k / sigma) ** 2) for k in range(-reach, reach + 1)]
    total = sum(bell)
    bell = [k / total for k in bell]
    wide = [values[0]] * reach + list(values) + [values[-1]] * reach
    return [sum(map(mul, bell, wide[i:i + 2 * reach + 1])) for i in range(len(values))]


def _middle(values: Sequence[float], half: int) -> List[float]:
    """The middle one of the values round every frame: a blink is not in it at all, while a turn of the course is."""
    wide = [values[0]] * half + list(values) + [values[-1]] * half
    window = sorted(wide[:2 * half + 1])
    out = [window[half]]
    for i in range(1, len(values)):
        del window[bisect_left(window, wide[i - 1])]
        insort(window, wide[i + 2 * half])
        out.append(window[half])
    return out


def calmed(values: Sequence[float], fps: float, calm: float, least: float) -> List[float]:
    """``least``: what is surely trembling at the full strength of the slider, in the units of the course."""
    if not calm or len(values) < 3:
        return list(values)
    sigma, edge = fps * (0.04 + 0.16 * calm), least * (0.15 + 0.85 * calm)
    slow = _smooth(_middle(values, math.ceil(2.5 * sigma)), sigma)  # without its quick movements: they would swell it round themselves
    out = []
    for value, base in zip(values, slow):
        aside = value - base
        out.append(base + aside * min(1.0, max(0.0, (abs(aside) - edge) / edge)))
    return out


def _ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def by_hand(base: Sequence[float], keys: Sequence[Dict[str, Any]], fps: float, low: float, high: float) -> List[float]:
    """The course of one channel through its keys (in the order of time)."""
    n = len(base)
    at = [min(n - 1, max(0, int(k["t"] * fps + 0.5))) for k in keys]
    aside = [k["v"] - base[i] for k, i in zip(keys, at)]
    reach = [max(1.0, k["spread"] * fps) for k in keys]
    out, j = list(base), 0  # j: the first key that is not before the frame
    for i in range(n):
        while j < len(at) and at[j] < i:
            j += 1
        before, after = j - 1, j if j < len(at) else None
        if after is not None and at[after] == i:
            shift = aside[after]
        elif before >= 0 and after is not None and at[after] - at[before] <= reach[before] + reach[after]:
            k = _ease((i - at[before]) / (at[after] - at[before]))
            shift = aside[before] + (aside[after] - aside[before]) * k
        else:
            shift = 0.0
            if before >= 0:
                shift += aside[before] * (1 - _ease((i - at[before]) / reach[before]))
            if after is not None:
                shift += aside[after] * (1 - _ease((at[after] - i) / reach[after]))
        out[i] = min(high, max(low, base[i] + shift)) if shift else base[i]
    return out


def _columns(data: Sequence[float], width: int) -> List[List[float]]:
    return [list(data[j::width]) for j in range(width)]


def _rows(columns: Sequence[Sequence[float]], digits: int) -> List[float]:
    return [round(v, digits) for row in zip(*columns) for v in row]


def edited(track: Dict[str, Any], edit: Dict[str, Any]) -> Dict[str, Any]:
    """The track with the changes ``edit`` (of ``check``)."""
    if is_still(edit):
        return {k: v for k, v in track.items() if k not in ("edit", "hand")}
    channels, fps, calm, gain = track["channels"], track["fps"], edit["calm"], edit["gain"]
    off, held = set(edit["off"]), set(edit["held"])

    def changed(values: List[float], group: str, least: float, strong: bool, top: Optional[float]) -> List[float]:
        if group in off:
            return [0.0] * len(values)
        if group in held:
            return values
        values = calmed(values, fps, calm, least)
        if strong and gain != 1.0:
            values = [v * gain if top is None else min(max(top, v), v * gain) for v in values]
        return values

    keys: Dict[str, List[Dict[str, Any]]] = {}
    for key in edit["keys"]:
        if group_of(key["c"]) not in off:
            keys.setdefault(key["c"], []).append(key)
    columns, hand = [], {}
    for name, values in zip(channels, _columns(track["data"], len(channels))):
        base = changed(values, group_of(name), 0.15, not _no_gain(name), 1.0)
        if name in keys:
            moved = by_hand(base, keys[name], fps, 0.0, 1.0)
            hand[name] = [a - b for a, b in zip(moved, base)]
            base = moved
        columns.append(base)
    out = {k: v for k, v in track.items() if k not in ("edit", "hand")}
    out["data"] = _rows(columns, 4)
    if track.get("head"):
        turns = []
        for name, values in zip(HEAD, _columns(track["head"], 3)):
            base = changed(values, "head", 8.0, False, None)
            turns.append(by_hand(base, keys[name], fps, -HEAD_FAR, HEAD_FAR) if name in keys else base)
        out["head"] = _rows(turns, 2)
    went = track.get("moves")
    if went and went.get("data"):
        names = went["names"]
        out["moves"] = {**went, "data": _rows([changed(values, "brows" if name.startswith("brow") else "mouth", 0.015, True, None)
                                               for name, values in zip(names, _columns(went["data"], len(names)))], 4)}
    if hand:
        out["hand"] = {"names": list(hand), "data": _rows(list(hand.values()), 4)}
    return out
