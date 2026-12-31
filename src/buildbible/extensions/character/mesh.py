"""A mesh looked over by itself: how many triangles, whether it is one piece, where it has holes and crumbs, how large it is.

A model drawn from a picture brings crumbs that hang in the air and holes nobody sees until it bends. Points split along the seams of a
texture are one place of the surface here, or every seam would look like a hole."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import numpy as np

from ..motion_studio import glb_utils

CRUMB = 0.01      # a piece with less than this share of the triangles that touches nothing is a crumb
MOST = 24         # pieces and holes that are told one by one
NEAR = 1e-5       # of the size of the model: points closer than that are one
WIDE = 0.004      # of the height: a hole narrower than that is a slit of the export, not a hole


def _places(points: np.ndarray, size: float) -> np.ndarray:
    """The number of the place each point is at."""
    keys = np.round(points / max(size * NEAR, 1e-9)).astype(np.int64)
    return np.unique(keys, axis=0, return_inverse=True)[1].ravel()


def groups(edges: np.ndarray, count: int) -> np.ndarray:
    """Which connected group each of ``count`` places is in: labels go along the edges until nothing changes."""
    label = np.arange(count)
    while len(edges):
        a, b = label[edges[:, 0]], label[edges[:, 1]]
        low = np.minimum(a, b)
        new = label.copy()
        np.minimum.at(new, a, low)
        np.minimum.at(new, b, low)
        new = new[new]
        if (new == label).all():
            break
        label = new
    return np.unique(label, return_inverse=True)[1].ravel()


def look(path: Path) -> Dict[str, Any]:
    """``{triangles, points, size, pieces, crumbs, holes, wrong, state}``; places are in the units and axes of the scene of the file."""
    points, faces = glb_utils.scene_triangles(path)
    if not len(faces):
        return {"triangles": 0, "wrong": ["В файле нет поверхности"], "state": "bad", "crumbs": [], "holes": [], "pieces": 0, "size": [0, 0, 0]}
    low, high = points.min(0), points.max(0)
    size = high - low
    place = _places(points, float(size.max()))
    tri = place[faces]
    whole = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])
    tri, flat = tri[whole], int((~whole).sum())
    count = int(place.max()) + 1
    at = np.zeros((count, 3))
    at[place] = points
    sides = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
    edges, uses = np.unique(sides, axis=0, return_counts=True)
    piece = groups(edges, count)
    of = piece[tri[:, 0]]
    names, many = np.unique(of, return_counts=True)
    order = np.argsort(-many)
    crumbs: List[Dict[str, Any]] = []
    for k in order[1:]:
        if many[k] < CRUMB * len(tri):
            mine = at[np.unique(tri[of == names[k]])]
            crumbs.append({"triangles": int(many[k]), "at": _said(mine.mean(0)), "size": round(float(np.ptp(mine, axis=0).max()), 4)})
    open_, holes = edges[uses == 1], []
    if len(open_):
        ring = groups(open_, count)[open_[:, 0]]
        for name in np.unique(ring):
            mine = open_[ring == name]
            spots = at[np.unique(mine)]
            wide = float(np.ptp(spots, axis=0).max())
            if len(mine) >= 3 and wide > WIDE * size[1]:
                holes.append({"edges": int(len(mine)), "at": _said(spots.mean(0)), "size": round(wide, 4)})
        holes.sort(key=lambda h: -h["size"])
    wrong = []
    if crumbs:
        wrong.append(f"Лишние обломки: {len(crumbs)}")
    if holes:
        wrong.append(f"Дыры в поверхности: {len(holes)}")
    knots = int((uses > 2).sum())
    if knots > 0.01 * len(edges):
        wrong.append(f"Поверхность слиплась сама с собой: {knots} рёбер у трёх и более треугольников")
    return {"triangles": int(len(faces)), "points": int(len(points)), "size": _said(size), "low": _said(low), "pieces": int(len(names)), "crumbs": crumbs[:MOST], "crumbs_all": len(crumbs),
            "holes": holes[:MOST], "holes_all": len(holes), "knots": knots, "flat": flat, "wrong": wrong, "state": "warn" if wrong else "ok"}


def _said(values: np.ndarray) -> List[float]:
    return [round(float(v), 4) for v in values]
