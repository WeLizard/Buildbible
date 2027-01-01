"""Ходьба и бег без съёмки: из скорости, длины шага и роста получается клип, который повторяется без шва.

Углы бедра, колена и стопы по фазе шага и движение рук взяты из Gait Motion (MIT, `gait.LICENSE.txt`). Там один шаг
на одну скорость, а стопа держится пола приблизительно. Здесь опорная стопа закреплена: пятка, вся подошва, подушечка
стоят на месте по очереди, лодыжка считается от них, колено — от лодыжки и таза, высота таза — от того, куда достаёт
нога. В беге между опорами тело летит по дуге броска.

Меры внутри — для таза на высоте BASE. Другой рост меняет длины в `size` раз, а время в корень из `size`: у низкого
персонажа та же скорость выходит частыми шагами, как в жизни, и падает он с тем же ускорением.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy.interpolate import CubicHermiteSpline, PchipInterpolator
from scipy.spatial.transform import Rotation

from .glb_utils import write_skeleton_glb
from .skeleton import Skeleton

SOURCE = "https://github.com/na-bey/gait-motion"
FPS = 60
GRAVITY = 9.81
BASE = 0.85  # таз над суставом пальцев: по этой мере клип потом ложится на персонажа
THIGH, SHIN = 0.40, 0.36
ANKLE, HEEL, BALL, TIP = 0.09, 0.05, 0.105, 0.065  # лодыжка над подошвой; от неё до пятки и до подушечки; пальцы
HALF = .075  # от середины таза до тазобедренного сустава
CLEAR = .012  # столько подошва в переносе проходит над полом
SPAN = {"walk": .87, "run": .76}  # столько тело проходит, не отрывая стопы, самое большее
FADES = .6  # за эту долю переноса нога переходит от своих углов к углам таблицы и обратно
STRAIGHT = 4.0  # колено не выпрямляется дальше: у самой прямой ноги оно щёлкает
# Доля круга, бедро вперёд, сгиб колена, носок вниз — градусы. Конец строки замыкает круг.
WALK = ((0, 22, 5, -17), (.10, 21, 16, 0), (.18, 13, 14, 0), (.33, -5, 5, 0), (.47, -14, 9, 13), (.50, -14, 14, 20), (.59375, -2, 44, 57),
        (.64, 6, 57, 61), (.69, 13, 62, 52), (.78, 24, 55, 24), (.88, 25, 19, -10), (.96, 23, 5, -19), (1, 22, 5, -17))
RUN = ((0, 24, 19, -6), (.08, 22, 37, 0), (.15, 19, 44, 2), (.24, 6, 37, 14), (.35, -11, 26, 49), (.43, -9, 52, 70), (.5, 0, 76, 85),
       (.65, 27, 98, 76), (.75, 40, 75, 32), (.86, 34, 29, -5), (.94, 26, 17, -10), (1, 24, 19, -6))
LEAVES = {"walk": .59375, "run": .35}  # на этой доле круга таблицы стопа уходит с пола
SPEED = {"walk": (0.3, 2.2), "run": (1.6, 5.0)}  # м/с для роста BASE
STEP = {"walk": (0.2, 0.85), "run": (0.4, 1.7)}
RHYTHM = {"walk": (25, 200), "run": (110, 240)}  # шагов в минуту: чаще — ноги дёргаются, реже — бег становится прыжками
USUAL = {"walk": 1.3, "run": 3.0}
TITLE = {"walk": "Ходьба", "run": "Бег"}
HIPS = (0.05, 5.0)
SECONDS = (0.3, 20.0)
FINGERS = ("Index", "Middle", "Ring", "Pinky")


def usual_step(mode: str, speed: float, hips: float = BASE) -> float:
    """Длина шага, с которой так ходят и бегают сами: чем быстрее, тем и длиннее, и чаще."""
    size = hips / BASE
    pace = speed / math.sqrt(size)
    step = 0.62 * (pace / 1.16) ** 0.42 if mode == "walk" else pace / (2.55 + 0.1 * pace)
    return step * size


def limits(mode: str, hips: float = BASE, speed: float | None = None) -> dict[str, tuple[float, float]]:
    """Скорость и длина шага для этого роста; с названной скоростью — шаг, с которым она ещё похожа на ходьбу или бег."""
    size, (slow, fast), (short, long) = hips / BASE, SPEED[mode], STEP[mode]
    if speed is not None:
        minute, (rare, often) = 60 * speed / math.sqrt(size), RHYTHM[mode]
        short, long = max(short, minute / often), min(long, minute / rare)
    return {"speed": (slow * math.sqrt(size), fast * math.sqrt(size)), "step": (short * size, long * size)}


def _within(value: Any, bounds: tuple[float, float]) -> bool:
    return type(value) in (int, float) and bounds[0] - 5e-3 <= value <= bounds[1] + 5e-3


def _said(bounds: tuple[float, float], unit: str) -> str:
    return " до ".join(f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") for v in bounds) + unit


def parse(raw: Any) -> dict[str, Any]:
    """Рецепт ходьбы или бега; `step` пустой — длина шага выбирается по скорости."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as err:
        raise ValueError("Нужен рецепт движения в формате JSON") from err
    if not isinstance(data, dict) or data.get("mode") not in list(TITLE) or data.keys() - {"mode", "label", "seconds", "speed", "step", "hips"}:
        raise ValueError("В рецепте нужны вид движения walk или run, speed, step, seconds, hips и label")
    mode = data["mode"]
    out = {"mode": mode, "label": data.get("label") or TITLE[mode], "seconds": data.get("seconds", 4), "speed": data.get("speed", USUAL[mode]),
           "step": data.get("step"), "hips": data.get("hips", BASE)}
    label = out["label"]
    if not isinstance(label, str) or not label.strip() or len(label) > 32 or any(ord(c) < 32 for c in label):
        raise ValueError("Название движения: от 1 до 32 символов обычного текста")
    if not _within(out["hips"], HIPS):
        raise ValueError(f"Высота таза от {_said(HIPS, ' м')}")
    if not _within(out["seconds"], SECONDS):
        raise ValueError(f"Длительность от {_said(SECONDS, ' с')}")
    bounds = limits(mode, out["hips"])
    if not _within(out["speed"], bounds["speed"]):
        raise ValueError(f"{TITLE[mode]} при таком росте: скорость от {_said(bounds['speed'], ' м/с')}")
    steps = limits(mode, out["hips"], out["speed"])["step"]
    if out["step"] is not None and not _within(out["step"], steps):
        raise ValueError(f"{TITLE[mode]} при таких росте и скорости: длина шага от {_said(steps, ' м')}")
    return out


def _table(rows: tuple[tuple[float, ...], ...]) -> PchipInterpolator:
    body = np.array(rows, float)
    turns = [body[:-1] + (lap, 0, 0, 0) for lap in (-1, 0, 1)] + [body[:1] + (2, 0, 0, 0)]
    whole = np.concatenate(turns)
    return PchipInterpolator(whole[:, 0], whole[:, 1:])


def _soft(t: np.ndarray) -> np.ndarray:
    u = np.clip(t, 0, 1)
    return u * u * (3 - 2 * u)


def _turn(x: Any = 0.0, y: Any = 0.0, z: Any = 0.0) -> np.ndarray:
    """Повороты кадра: наклон вперёд, потом разворот влево, потом крен."""
    angles = np.stack(np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float), np.asarray(z, float)), -1)
    return Rotation.from_euler("xyz", angles.reshape(-1, 3), degrees=True).as_matrix().reshape(angles.shape[:-1] + (3, 3))


def _planted(pitch: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Где лодыжка от середины стоящей стопы: пока носок вверх — над пяткой, когда носок вниз — над подушечкой."""
    a = np.radians(pitch)
    pivot = np.where(pitch < 0, HEEL, -BALL)
    return pivot * np.cos(a) + ANKLE * np.sin(a) - pivot, ANKLE * np.cos(a) - pivot * np.sin(a)


def _lowest(pitch: np.ndarray, toe: np.ndarray) -> np.ndarray:
    """Самая низкая точка подошвы под лодыжкой."""
    a = np.radians(pitch)
    heel, ball = -ANKLE * np.cos(a) + HEEL * np.sin(a), -ANKLE * np.cos(a) - BALL * np.sin(a)
    return np.minimum(np.minimum(heel, ball), ball - TIP * np.sin(np.radians(toe)))


def _bend(hip: np.ndarray, ankle: np.ndarray) -> np.ndarray:
    """Бедро и колено, градусы, у ноги с такими концами."""
    line = ankle - hip
    far = np.linalg.norm(line, axis=-1)
    knee = np.arccos(np.clip((far ** 2 - THIGH ** 2 - SHIN ** 2) / (2 * THIGH * SHIN), -1, 1))
    ahead = np.arctan2(line[..., 2], -line[..., 1]) + np.arctan2(SHIN * np.sin(knee), THIGH + SHIN * np.cos(knee))
    return np.degrees(np.stack([ahead, knee], -1))


def _reach(flex: Any) -> np.ndarray:
    return np.sqrt(THIGH ** 2 + SHIN ** 2 + 2 * THIGH * SHIN * np.cos(np.radians(flex)))


class _Gait:
    """Один круг из двух шагов в мерах BASE. Доля круга 0 — касание левой стопы, 0,5 — правой."""

    def __init__(self, mode: str, pace: float, step: float):
        run = mode == "run"
        self.run, self.pace, self.step = run, pace, step
        self.time = 2 * step / pace
        # Доля опоры падает со скоростью. Дальше SPAN над одной стопой не пройти: шаг ещё длиннее — это дольше лететь.
        # Она на 0,02–0,03 меньше, чем у человека: стопа здесь уходит с подушечки, а не с кончиков пальцев.
        self.duty = float(np.clip(min(.35 - .045 * (pace - 2), SPAN[mode] / (2 * step)), .2, .4) if run
                          else np.clip(min(.565 - .04 * (pace - 1.16), SPAN[mode] / (2 * step)), .52, .61))
        self.wide = float(np.clip(step / (.68 if run else .62), .4, 1.6))  # во сколько раз шаг шире табличного
        self.table, self.leaves = _table(RUN if run else WALK), LEAVES[mode]
        self.support = 2 * step * self.duty  # столько тело проходит над стоящей стопой
        # Таблица растягивается под свои доли опоры и переноса без излома скорости на их стыке.
        laps = np.array([-1, 0, 1])[:, None]
        self.clock = PchipInterpolator(np.append(laps + [0, self.duty], 2), np.append(laps + [0, self.leaves], 2))
        # Стопа ставится так, чтобы ни на приходе, ни на уходе нога не тянулась: это место, где таз стоит выше всего.
        tried = []
        for share in np.linspace(*((.34, .44) if run else (.37, .48)), 11):
            self.ahead, self.level, self.waves = self.support * float(share), 0.0, []
            self._stand_up()
            tried.append((self.level, self.ahead, self.waves))
        self.level, self.ahead, self.waves = max(tried, key=lambda one: one[0])
        self.lift, self.join = 0.0, self._joined()
        part = np.linspace(.12, .97, 160)
        air, clear = self.duty + part * (1 - self.duty), np.interp(part, [.12, .3, .75, .9, .97], [0, CLEAR, CLEAR, .003, -.001])
        for _ in range(12):  # стопа в переносе не задевает пол
            low = float((self.leg(air)[1][:, 1] + _lowest(*self.pitch(air)) - clear).min())
            if low >= 0:
                break
            self.lift += 1.0 - 120 * low

    def pitch(self, own: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Наклон стопы и пальцев. Пальцы стоящей стопы лежат на полу, пока пятка уже поднялась; в шаге они и дальше подняты."""
        pitch = self.table(self.clock(own % 1))[..., 2] * (np.clip(.88 + .06 * self.pace, .95, 1.2) if self.run else .35 + .65 * min(self.wide, 1.1))
        return pitch, np.where(pitch < 0, pitch, pitch * _soft((own % 1 - self.duty) / (1 - self.duty) / .4) * (.8 if self.run else .3))

    def trunk(self, p: np.ndarray) -> dict[str, np.ndarray]:
        """Таз и грудь: разворот, крен, качание вбок и вперёд."""
        a, wide = 2 * np.pi * p, min(self.wide, 1.35)
        return {"yaw": -(6.3 if self.run else 4.8) * wide * np.cos(a + .2), "roll": 3.2 * (.5 + .5 * wide) * np.sin(a + .45),
                "chest": (7.2 if self.run else 4.3) * wide * np.cos(a - .25), "x": (.0125 if self.run else .023) * np.sin(a + .35),
                "z": 0 * a if self.run else .010 * wide * np.sin(2 * (a - .28)),
                "lean": np.full_like(a, 5.5 + self.pace if self.run else 1.6 + 1.2 * self.pace)}

    def height(self, p: np.ndarray) -> np.ndarray:
        """Высота таза: в беге дуга броска и просадка на опоре, в ходьбе — несколько плавных волн под длину ног."""
        if not self.run:
            return self.level + 0 * p + sum(c * np.cos(4 * np.pi * k * p) + s * np.sin(4 * np.pi * k * p) for k, c, s in self.waves)
        half, fly = p % .5, (.5 - self.duty) * self.time
        t = (half - self.duty) * self.time
        sink = GRAVITY * fly * self.duty * self.time / (2 * np.pi)
        return self.level + np.where(half < self.duty, -sink * np.sin(np.pi * half / self.duty), GRAVITY / 2 * t * (fly - t))

    def _hip(self, own: np.ndarray) -> np.ndarray:
        """Левый тазобедренный сустав от точки пола под телом; правая нога — его отражение через полкруга."""
        t = self.trunk(own)
        return np.stack([t["x"], self.height(own), t["z"]], -1) + _turn(0, t["yaw"], t["roll"]) @ np.array([HALF, 0, 0])

    def _floor(self, own: np.ndarray) -> np.ndarray:
        """Лодыжка стоящей ноги: стопа на месте, тело проходит над ней."""
        along, up = _planted(self.pitch(own)[0])
        return np.stack([np.full_like(own, .035 if self.run else .055), up, self.ahead - self.support * own / self.duty + along], -1)

    def _stand_up(self) -> None:
        """Высота таза, при которой колено опорной ноги согнуто как в таблице и ни одна стоящая стопа не отрывается."""
        own = np.linspace(0, self.duty - 1e-6, 121)
        hip, ankle = self._hip(own), self._floor(own)
        hip[:, 1] -= self.height(own)
        flat = ((hip - ankle)[:, [0, 2]] ** 2).sum(-1)
        top = lambda flex: ankle[:, 1] - hip[:, 1] + np.sqrt(np.maximum(_reach(flex) ** 2 - flat, .01))
        part = own / self.duty
        want = top(np.maximum(self.table(self.clock(own))[:, 1], STRAIGHT))
        # Запас сгиба: у почти прямой ноги колено за кадр проходит десятки градусов, а у персонажа стопа и голень другие.
        land = 19 + 9 * max(0.0, self.pace - 3) if self.run else 10 + 6 * max(0.0, self.pace - 1.3)  # быстрее — мягче на приходе
        most = top(np.interp(part, *(([0, .25, .7, 1], [land, 14, 16, 33]) if self.run else ([0, .5, .8, 1], [land, 6, 14, 28]))))
        if self.run:
            self.level = float(np.mean((want - self.height(own))[(part > .1) & (part < .9)]))
        else:
            weight = _soft(part / .22) * _soft((1 - part) / .3) + 1e-6
            grid = np.arange(240) / 240
            sums, cap = np.zeros((2, 240)), np.full(240, np.inf)
            for shift in (0, .5):
                at = (grid + shift) % 1
                w = np.interp(at, own, weight, right=0)
                sums += w * np.interp(at, own, want), w
                cap = np.minimum(cap, np.interp(at, own, most, right=np.inf))
            mean = np.minimum(sums[0] / sums[1], cap)  # на двух ногах таз опускается, над одной встаёт
            self.waves = [(k, *(2 * float(np.mean(mean * f(4 * np.pi * k * grid))) for f in (np.cos, np.sin))) for k in (1, 2)]
            self.level = float(np.mean(mean))
        self.level -= max(0.0, float(np.max(self.height(own) - most)))

    def _angles(self, own: np.ndarray) -> np.ndarray:
        """Бедро и колено в переносе по таблице: на широком шаге нога выносится дальше."""
        out = self.table(self.clock(own))[..., :2].copy()
        out[..., 0] *= self.wide ** (.4 if self.run else .5)
        out[..., 1] *= self.wide ** .25
        return out

    def _joined(self) -> list[CubicHermiteSpline]:
        """Поправки к таблице: нога уходит с пола с теми же углами и той же скоростью, что была у опорной, и приходит на него."""
        eps = 1e-4
        leave, land = self.duty - eps * np.array([2, 1]), eps * np.array([0, 1])
        stood = [_bend(self._hip(t), self._floor(t)) for t in (leave, land)]
        flew = [self._angles(self.duty + eps * np.array([1, 2])), self._angles(1 - eps * np.array([2, 1]))]
        gap = [stood[0][1] - flew[0][0], stood[1][0] - flew[1][1]]
        rate = [np.diff(a, axis=0)[0] / eps - np.diff(b, axis=0)[0] / eps for a, b in zip(stood, flew)]
        none, fade = np.zeros(2), FADES * (1 - self.duty)
        # Встречная скорость уводит ногу от таблицы на 4/27 своего пути за это время; больше нескольких градусов ей не дать.
        leaves, lands = (np.clip(v, -most * 27 / 4 / fade, most * 27 / 4 / fade) for v, most in ((rate[0], 10.0), (rate[1], 1.5)))
        return [CubicHermiteSpline([self.duty, self.duty + fade], [gap[0], none], [leaves, none]),
                CubicHermiteSpline([1 - fade, 1.0], [none, gap[1]], [none, lands])]

    def leg(self, own: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Тазобедренный сустав и лодыжка левой ноги от точки пола под телом."""
        own = own % 1
        hip, floor, part = self._hip(own), self._floor(own), np.clip((own - self.duty) / (1 - self.duty), 0, 1)
        up = self.lift * _soft(part / .4) * _soft((1 - part) / .16)
        joined = self.join[0](np.clip(own, *self.join[0].x[[0, -1]])) + self.join[1](np.clip(own, *self.join[1].x[[0, -1]]))
        thigh, knee = np.moveaxis(self._angles(np.minimum(own, 1 - 1e-9)) + joined, -1, 0)
        knee = np.maximum(knee, STRAIGHT) + up
        thigh, shin = np.radians(thigh + up / 2), np.radians(thigh + up / 2 - knee)
        along, down = THIGH * np.sin(thigh) + SHIN * np.sin(shin), THIGH * np.cos(thigh) + SHIN * np.cos(shin)
        out = floor[:, 0] + .018 * np.sin(np.pi * part) ** 2
        same = np.sqrt(1 - (out - hip[:, 0]) ** 2 / (along ** 2 + down ** 2))  # нога чуть вбок не становится длиннее
        air = np.stack([out, hip[:, 1] - down * same, hip[:, 2] + along * same], -1)
        return hip, np.where((own < self.duty)[:, None], floor, air)


def _rest() -> tuple[list[str], list[int], np.ndarray]:
    """Скелет обмена: стоит прямо, руки в стороны, ладони вниз. +X — левая сторона персонажа, +Z — вперёд."""
    bones = [("Hips", "", (0, 0, 0)), ("Spine", "Hips", (0, .10, 0)), ("Spine1", "Spine", (0, .12, 0)), ("Spine2", "Spine1", (0, .13, 0)),
             ("Neck", "Spine2", (0, .19, 0)), ("Head", "Neck", (0, .06, 0))]
    for side, name in ((1, "Left"), (-1, "Right")):
        bones += [(f"{name}Shoulder", "Spine2", (.02 * side, .12, 0)), (f"{name}Arm", f"{name}Shoulder", (.12 * side, 0, 0)),
                  (f"{name}ForeArm", f"{name}Arm", (.25 * side, 0, 0)), (f"{name}Hand", f"{name}ForeArm", (.22 * side, 0, 0)),
                  (f"{name}UpLeg", "Hips", (HALF * side, 0, 0)), (f"{name}Leg", f"{name}UpLeg", (0, -THIGH, 0)),
                  (f"{name}Foot", f"{name}Leg", (0, -SHIN, 0)), (f"{name}ToeBase", f"{name}Foot", (0, -ANKLE, BALL)),
                  (f"{name}HandThumb1", f"{name}Hand", (.022 * side, -.008, .022)), (f"{name}HandThumb2", f"{name}HandThumb1", (.026 * side, 0, .026)),
                  (f"{name}HandThumb3", f"{name}HandThumb2", (.018 * side, 0, .018))]
        for k, finger in enumerate(FINGERS):
            bones += [(f"{name}Hand{finger}1", f"{name}Hand", (.085 * side, 0, .028 - .019 * k)), (f"{name}Hand{finger}2", f"{name}Hand{finger}1", (.036 * side, 0, 0)),
                      (f"{name}Hand{finger}3", f"{name}Hand{finger}2", (.024 * side, 0, 0))]
    names = [b[0] for b in bones]
    return names, [names.index(b[1]) if b[1] else -1 for b in bones], np.array([b[2] for b in bones], float)


def _limb(hip: np.ndarray, ankle: np.ndarray, turn: float) -> tuple[np.ndarray, np.ndarray]:
    """Бедро и голень в мире: колено сгибается вперёд, чуть наружу, на столько, чтобы лодыжка попала на своё место."""
    line = ankle - hip
    far = np.linalg.norm(line, axis=-1, keepdims=True)
    down, front = line / far, _turn(0, turn)[..., 2]
    front = front - (down * front).sum(-1, keepdims=True) * down
    front /= np.linalg.norm(front, axis=-1, keepdims=True)
    along = (THIGH ** 2 - SHIN ** 2 + far ** 2) / (2 * far)
    knee = hip + along * down + np.sqrt(np.maximum(THIGH ** 2 - along ** 2, 0)) * front
    side = np.cross(front, down)

    def frame(top: np.ndarray, bottom: np.ndarray) -> np.ndarray:
        up = (top - bottom) / np.linalg.norm(top - bottom, axis=-1, keepdims=True)
        return np.stack([side, up, np.cross(side, up)], -1)

    return frame(hip, knee), frame(knee, ankle)


def build(recipe: dict[str, Any]) -> tuple[Skeleton, np.ndarray, np.ndarray, dict[str, Any]]:
    """Скелет, путь таза, локальные повороты (кадр, кость, xyzw) и то, что вышло на самом деле."""
    mode, size = recipe["mode"], recipe["hips"] / BASE
    slow = math.sqrt(size)
    wanted = recipe["step"] or usual_step(mode, recipe["speed"], recipe["hips"])
    laps = max(1, math.floor(recipe["seconds"] * recipe["speed"] / (2 * wanted) + .5))  # половина вверх, как считает страница
    frames = max(8, round(laps * 2 * wanted / recipe["speed"] * FPS))
    step = recipe["speed"] * frames / FPS / (2 * laps)  # целое число кадров на все круги: клип замыкается точно
    gait = _Gait(mode, recipe["speed"] / slow, step / size)
    p = np.arange(frames + 1) * laps / frames
    names, parents, offsets = _rest()
    world, t = {}, gait.trunk(p)
    a = 2 * np.pi * p
    world["Hips"] = _turn(0, t["yaw"], t["roll"])
    for name, w in (("Spine", .2), ("Spine1", .5), ("Spine2", 1.0)):
        world[name] = _turn(t["lean"] * w, t["yaw"] + (t["chest"] - t["yaw"]) * w, t["roll"] * (1 - 1.25 * w))
    world["Neck"], world["Head"] = _turn(.55 * t["lean"], .55 * t["chest"]), _turn(.12 * t["lean"], .14 * t["chest"])
    root = np.stack([t["x"], gait.height(p), t["z"]], -1)
    knees, swing = [], min(gait.wide, 1.4)
    for side, name in ((1, "Left"), (-1, "Right")):
        own = p % 1 if side > 0 else (p + .5) % 1
        (hip, ankle), (pitch, toe) = gait.leg(own), gait.pitch(own)
        out = 3.0 * side
        world[f"{name}UpLeg"], world[f"{name}Leg"] = _limb(hip * (side, 1, 1), ankle * (side, 1, 1), out)
        world[f"{name}Foot"], world[f"{name}ToeBase"] = _turn(pitch, out), _turn(toe, out)
        knees.append(np.degrees(np.arccos(np.clip(np.einsum("fi,fi->f", world[f"{name}UpLeg"][..., 1], world[f"{name}Leg"][..., 1]), -1, 1))))
        # Рука идёт навстречу своей ноге; из стойки «руки в стороны» она сперва опускается ладонью к телу.
        phase = 2 * np.pi * own
        back, fold = np.cos(phase - .19), np.cos(phase - (.61 if gait.run else .52))
        arm = 13 + (22 + 3 * gait.pace) * back if gait.run else 5 + 16 * swing * back
        elbow = 82 - 16 * fold if gait.run else 14 + 6 * swing - 10 * swing * fold
        hang = _turn(0, 0, -90 * side)
        world[f"{name}Shoulder"] = _turn(t["lean"], t["chest"] + 2.2 * np.cos(a - .16))
        for part, swung, off, twist in (("Arm", arm, 11, 0), ("ForeArm", arm - elbow, 6, 10), ("Hand", arm - elbow + 3, 5, 12 if gait.run else 24)):
            world[f"{name}{part}"] = _turn(swung, t["chest"], off * side) @ _turn(0, -twist * side) @ hang
        # Кисть живая, а не доска: пальцы полусогнуты, в беге собраны, мизинец согнут сильнее указательного.
        curl = (42, 58, 30) if gait.run else (16, 24, 14)
        for k, finger in enumerate(FINGERS):
            for n in (1, 2, 3):
                own_turn = _turn(0, 0, -side * curl[n - 1] * (.85 + .13 * k))
                world[f"{name}Hand{finger}{n}"] = world[f"{name}Hand" if n == 1 else f"{name}Hand{finger}{n - 1}"] @ own_turn
        for n, bend in ((1, (0, 12, -14)), (2, (0, 12, -4)), (3, (0, 14, 0))):
            world[f"{name}HandThumb{n}"] = world[f"{name}Hand" if n == 1 else f"{name}HandThumb{n - 1}"] @ _turn(0, bend[1] * side, bend[2] * side)
    local = []
    for name, parent in zip(names, parents):
        own_world = np.array(np.broadcast_to(world[name], (frames + 1, 3, 3)))  # своя копия: старая scipy не берёт массив только для чтения
        if parent >= 0:
            own_world = np.swapaxes(np.broadcast_to(world[names[parent]], (frames + 1, 3, 3)), -1, -2) @ own_world
        q = Rotation.from_matrix(own_world).as_quat()
        q[1:] *= np.cumprod(np.where((q[1:] * q[:-1]).sum(-1) < 0, -1.0, 1.0))[:, None]
        local.append(q)
    root = root * size
    root[:, 2] += recipe["speed"] * np.arange(frames + 1) / FPS
    offsets = offsets * size
    offsets[0] = (0, recipe["hips"], 0)
    skeleton = Skeleton("gait", names, parents, offsets, (0,), (names.index("LeftFoot"), names.index("RightFoot"), names.index("LeftHand"), names.index("RightHand")))
    made = {"speed_m_s": round(recipe["speed"], 3), "step_m": round(step, 3), "steps_per_minute": round(60 * recipe["speed"] / step), "laps": laps,
            "stands_share": round(gait.duty, 3), "knee_deg": [round(float(np.min(knees)), 1), round(float(np.max(knees)), 1)]}
    return skeleton, root, np.stack(local, 1), made


def generate(request: dict[str, Any], out: Path) -> dict[str, Any]:
    """Клип и рецепт задания; вызывается из worker.py."""
    recipe = parse(request["params"].get("recipe_json"))
    skeleton, root, turns, made = build(recipe)
    write_skeleton_glb(out / "motion.glb", root, turns, skeleton, fps=FPS, clip_name=recipe["label"], root_rest=True)
    (out / "recipe.json").write_text(json.dumps(recipe, ensure_ascii=False), encoding="utf-8")
    return {"engine": request["engine"], "provider": "gait-motion", "source": SOURCE, "license": "MIT", "fps": FPS, "recipe": recipe, "made": made, "cycle": True}
