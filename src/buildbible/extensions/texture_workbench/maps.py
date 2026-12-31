"""The other maps of a flat material counted from its colour: height, relief, roughness, shading, metal, glow.

No neural network and no video card: brightness is read as height, everything else comes from the height. It is a guess
(a dark brick is not a hole), so the guess has handles — light or dark is high, how much fine detail, how deep — and
the person looks at the result under a lamp before keeping it. A map that is given is never counted over.

Every step wraps around the borders, so the maps of a seamless picture are seamless too. ``ui/maps.mjs`` counts the same
for the live view: the formulas, the order and the constants are one contract (tests/test_texture_material.py runs both).
Relief is OpenGL (green looks up), as glTF, Blender and Unity read it. The formulas of relief and shading come from the owner's own
tile generator (MIT), the rest was written here on 24.12.2026 (V-170).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import numpy as np

MAPS = ("basecolor", "normal", "roughness", "ao", "metallic", "height", "emissive")
DEPTH = 0.02       # relief 1 is this deep, as a part of the side of the tile
LIGHT_SPOT = 0.08  # brightness that changes slower than this part of the side is light on the photo, not height
GRAIN = 0.004      # below this part of the side it is grain, above it is shape


@dataclass(frozen=True)
class MaterialSettings:
    dark_is_high: bool = False  # bricks darker than the joints between them
    detail: int = 50            # per cent of the grain that goes into the height
    relief: int = 100           # per cent
    shading: int = 60           # per cent: how dark the hollows are
    roughness: int = 65         # per cent: the middle of the map
    spread: int = 35            # per cent: how much rougher the hollows are than the tops
    metal: int = 0              # per cent, one value for the whole picture
    glow: int = 80              # per cent of brightness above which the surface shines by itself


def soft(a: np.ndarray, radius: int) -> np.ndarray:
    """A blur that wraps around: three passes of a running mean over ``2·radius+1`` pixels along each side."""
    if radius < 1:
        return a.copy()
    out = a
    for axis in (1, 0):
        n = out.shape[axis]
        r = min(radius, (n - 1) // 2)
        if r < 1:
            continue
        for _ in range(3):
            wide = np.concatenate([np.take(out, range(n - r - 1, n), axis), out, np.take(out, range(r), axis)], axis)
            run = np.cumsum(wide, axis=axis, dtype=np.float64)
            out = (np.take(run, range(2 * r + 1, 2 * r + 1 + n), axis) - np.take(run, range(n), axis)) / (2 * r + 1)
    return out


def _radius(side: int, part: float) -> int:
    return max(1, int(side * part + 0.5))


def _level(a: np.ndarray, per_cent: float) -> float:
    """The value below which this part of the pixels lies (a plain rank, the same in the page)."""
    flat = np.sort(a, axis=None)
    return float(flat[min(flat.size - 1, int(flat.size * per_cent / 100))])


def brightness(rgb: np.ndarray) -> np.ndarray:
    return (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]) / 255.0


def dark_is_high(rgb: np.ndarray) -> bool:
    """Few light places on a darker ground are the mortar between bricks: the joints are lower, so the dark is high.

    Few dark lines on a lighter ground (gaps between boards, grout of a light floor) stay low. A picture with hardly any contrast says nothing."""
    light, side = brightness(rgb.astype(np.float64)), min(rgb.shape[:2])
    even = soft(light - soft(light, _radius(side, LIGHT_SPOT)), _radius(side, GRAIN))
    even = even - even.mean()
    spread = float(np.sqrt((even ** 2).mean()))
    return spread > 0.022 and float((even ** 3).mean()) / spread ** 3 > 0.6


def height_of(rgb: np.ndarray, s: MaterialSettings) -> np.ndarray:
    """0 — the bottom of the hollows, 1 — the tops."""
    light, side = brightness(rgb.astype(np.float64)), min(rgb.shape[:2])
    even = light - soft(light, _radius(side, LIGHT_SPOT))
    shape = soft(even, _radius(side, GRAIN))
    h = shape + (even - shape) * (s.detail / 100)
    if s.dark_is_high:
        h = -h
    low, high = _level(h, 1), _level(h, 99)
    return np.full_like(h, 0.5) if high - low < 1e-4 else np.clip((h - low) / (high - low), 0, 1)


def normal_of(h: np.ndarray, s: MaterialSettings) -> np.ndarray:
    k = 0.5 * DEPTH * min(h.shape) * (s.relief / 100)
    gx, gy = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * k, (np.roll(h, -1, 0) - np.roll(h, 1, 0)) * k
    z = 1 / np.sqrt(gx * gx + gy * gy + 1)
    return np.stack([-gx * z, gy * z, z], -1) * 127.5 + 127.5


def shading_of(h: np.ndarray, s: MaterialSettings) -> np.ndarray:
    """How far a place lies below what is around it, near and further."""
    side = min(h.shape)
    deep = 0.6 * np.clip(soft(h, _radius(side, 0.006)) - h, 0, None) + 0.4 * np.clip(soft(h, _radius(side, 0.02)) - h, 0, None)
    most = _level(deep, 99.5)
    return np.ones_like(h) if most < 1e-6 else np.clip(1 - s.shading / 100 * np.minimum(deep / most, 1), 0, 1)


def roughness_of(h: np.ndarray, s: MaterialSettings) -> np.ndarray:
    return np.clip(s.roughness / 100 + s.spread / 100 * (0.5 - h), 0.02, 1)


def glow_of(rgb: np.ndarray, s: MaterialSettings) -> np.ndarray:
    edge = s.glow / 100
    t = np.clip((brightness(rgb.astype(np.float64)) - edge) / 0.1, 0, 1)
    return rgb * (t * t * (3 - 2 * t))[..., None]


def byte(a: np.ndarray) -> np.ndarray:
    return np.clip(np.floor(a + 0.5), 0, 255).astype(np.uint8)


def flipped(normal: np.ndarray) -> np.ndarray:
    """A DirectX relief as OpenGL and back: the green channel the other way round."""
    out = normal.copy()
    out[..., 1] = 255 - out[..., 1]
    return out


def make(rgb: np.ndarray, s: MaterialSettings, given: Dict[str, np.ndarray], glow: bool = False) -> Dict[str, np.ndarray]:
    """All maps as bytes: colour H×W×3 and the six others; ``given`` ones are taken as they are (grey maps H×W)."""
    out: Dict[str, np.ndarray] = {"basecolor": rgb, **given}
    h = given["height"] / 255.0 if "height" in given else height_of(rgb, s)
    if "height" not in given:
        out["height"] = byte(h * 255)
    if "normal" not in given:
        out["normal"] = byte(normal_of(h, s))
    if "ao" not in given:
        out["ao"] = byte(shading_of(h, s) * 255)
    if "roughness" not in given:
        out["roughness"] = byte(roughness_of(h, s) * 255)
    if "metallic" not in given:
        out["metallic"] = np.full(rgb.shape[:2], byte(np.array(s.metal * 2.55)), np.uint8)
    if glow and "emissive" not in given:
        out["emissive"] = byte(glow_of(rgb, s))
    return out


def packed(maps: Dict[str, np.ndarray]) -> np.ndarray:
    """Shading, roughness and metal in one picture: red, green, blue."""
    return np.stack([maps["ao"], maps["roughness"], maps["metallic"]], -1)
