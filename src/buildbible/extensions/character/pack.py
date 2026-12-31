"""A character made ready for a game (V-143): one file with the model, its bones, its face and the parts that swing by themselves.

``fit`` brings it to its height in metres, puts it on the floor in the middle of the scene and turns it to look forward. That is written into
the points and the bones themselves: a scale left on a node breaks retargeting and physics in the engines. ``told`` opens the finished file
anew and compares it with the source; it says what it measured, a judge is the person. The same character is also written as FBX
(``fbx.py``), for engines that do not read GLB of themselves, and that file is compared with the first one."""
from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from ..motion_studio import glb_utils
from . import body as bodies, fbx
from .face import SHAPES
from .out import Out

HOLDS = 4               # bones a point may follow: more are dropped by most engines, each in its own way
HEAVY = 60              # megabytes: over it a character is long to load
MANY = 80000            # triangles: over it a character is heavy for a game
WIDE = 4096             # points of a side of a picture
APART = 2e-4            # of the height: files that differ by less are the same
SCRIPT = Path(glb_utils.__file__).resolve().with_name("pack_cli.mjs")
SMALL, TALL = 0.02, 40  # metres: no character is lower or higher, so the units are wrong


# ---------- the change ----------

def _quat(m: np.ndarray) -> np.ndarray:
    """A turn about the vertical as x, y, z, w."""
    a = np.arctan2(m[0, 2], m[0, 0]) / 2
    return np.array([0.0, np.sin(a), 0.0, np.cos(a)])


def _times(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    x, y, z, w = a
    p, q, r, s = np.moveaxis(b, -1, 0)
    return np.stack([w * p + x * s + y * r - z * q, w * q - x * r + y * s + z * p, w * r + x * q - y * p + z * s, w * s - x * p - y * q - z * r], -1)


def _longer(value: Any, size: float) -> None:
    """Lengths of the springs that are in the file already."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in ("offset", "tail") and isinstance(v, list):
                value[k] = [x * size for x in v]
            elif k in ("radius", "hitRadius", "gravityPower") and isinstance(v, (int, float)):
                value[k] = v * size
            else:
                _longer(v, size)
    elif isinstance(value, list):
        for v in value:
            _longer(v, size)


def level(out: Out) -> bool:
    """The scale of the nodes over the bones and of the bones themselves goes into the lengths: an exporter that counts in centimetres leaves
    a node of 0.01 there, and retargeting and physics are counted in its units. A scale that is not the same along the axes stays."""
    doc, nodes = out.doc, out.doc.get("nodes") or []
    up = bodies._tree(doc)
    joints = {j for s in doc.get("skins") or [] for j in s["joints"]}
    over = set(joints)
    for j in joints:
        while j in up:
            j = up[j]
            over.add(j)
    if any("matrix" in nodes[i] for i in over):
        return False
    own = {i: np.array(nodes[i].get("scale", [1, 1, 1]), float) for i in over}
    if any(np.ptp(s) > 1e-3 * np.abs(s).max() or s.min() <= 0 for s in own.values()) or all(abs(s[0] - 1) < 1e-4 for s in own.values()):
        return False
    size: Dict[int, float] = {}

    def of(i: int) -> float:
        """How much bigger everything on this node was."""
        if i not in size:
            size[i] = (of(up[i]) if i in up else 1.0) * (float(own[i].mean()) if i in own else 1.0)
        return size[i]

    before = {i: of(up[i]) if i in up else 1.0 for i in range(len(nodes))}
    for i, node in enumerate(nodes):
        if i in over:
            node.pop("scale", None)
        elif before[i] != 1.0 and (i not in up or up[i] in over):         # what hangs on a bone and is none keeps its size by itself
            if "matrix" in node:
                node["matrix"] = (np.array(node["matrix"], float).reshape(4, 4) * [[before[i]] * 3 + [1]]).reshape(-1).tolist()
                continue
            node["scale"] = (np.array(node.get("scale", [1, 1, 1]), float) * before[i]).tolist()
        else:
            continue
        if "translation" in node:
            node["translation"] = (np.array(node["translation"], float) * before[i]).tolist()
    read = lambda i: glb_utils.read_accessor(doc, out.binary, i).astype(float)
    for skin in doc.get("skins") or []:
        if "inverseBindMatrices" in skin:
            back = read(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1).copy()
            back[:, :3] *= np.array([of(j) for j in skin["joints"]])[:, None, None]
            skin["inverseBindMatrices"] = out.put(back.transpose(0, 2, 1).reshape(-1, 16).astype("<f4"), "MAT4", target=None)
    for clip in doc.get("animations") or []:
        samplers = []
        for channel in clip["channels"]:
            node, path = channel["target"].get("node"), channel["target"].get("path")
            sampler = dict(clip["samplers"][channel["sampler"]])
            by = before.get(node, 1.0) if path == "translation" else 1 / float(own[node].mean()) if path == "scale" and node in own else before.get(node, 1.0) if path == "scale" and up.get(node) in over else 1.0
            if by != 1.0:
                sampler["output"] = out.put((read(sampler["output"]) * by).astype("<f4"), "VEC3", target=None)
            channel["sampler"] = len(samplers)
            samplers.append(sampler)
        clip["samplers"] = samplers
    for spring in [e for n, e in (doc.get("extensions") or {}).items() if n.startswith("VRMC_springBone")]:
        for one in spring.get("colliders") or []:
            for shape in [one.get("shape") or {}, *((e.get("shape") or {}) for e in (one.get("extensions") or {}).values())]:
                for body in shape.values():
                    for k in ("offset", "tail"):
                        if k in body:
                            body[k] = [x * of(one["node"]) for x in body[k]]
    return True


def moved(out: Out, size: float, turn: np.ndarray, shift: np.ndarray) -> None:
    """The whole scene ``size`` times bigger, then turned about the vertical and shifted. Nodes keep a scale of their own only if they had one."""
    doc, read = out.doc, lambda i: glb_utils.read_accessor(out.doc, out.binary, i).astype(float)
    nodes = doc.get("nodes") or []
    under = {c for n in nodes for c in n.get("children", [])}
    skinned = {n["mesh"] for n in nodes if "mesh" in n and "skin" in n}
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = turn, shift
    turned, done = not np.allclose(turn, np.eye(3)), {}

    def once(index: int, key: Tuple[Any, ...], make: Any) -> int:
        if (index, *key) not in done:
            done[(index, *key)] = make(read(index))
        return done[(index, *key)]

    for k, mesh in enumerate(doc.get("meshes") or []):
        way, off = (turn, shift) if k in skinned else (np.eye(3), np.zeros(3))
        for prim in mesh["primitives"]:
            a = prim["attributes"]
            a["POSITION"] = once(a["POSITION"], ("at", k in skinned), lambda v: out.put((v * size @ way.T + off).astype("<f4"), "VEC3", bounds=True))
            if turned and k in skinned:
                for name in ("NORMAL", "TANGENT"):
                    if name in a:
                        a[name] = once(a[name], (name,), lambda v: out.put(np.hstack([v[:, :3] @ way.T, v[:, 3:]]).astype("<f4"), f"VEC{v.shape[1]}"))
            for target in prim.get("targets") or []:
                for name in list(target):
                    grow = size if name == "POSITION" else 1.0
                    if grow != 1.0 or turned and k in skinned:
                        target[name] = once(target[name], ("few", name, k in skinned), lambda v: out.few(v * grow @ way.T))
    for skin in doc.get("skins") or []:
        if "inverseBindMatrices" in skin:
            def bind(v: np.ndarray) -> int:
                back = v.reshape(-1, 4, 4).transpose(0, 2, 1).copy()
                back[:, :3, 3] *= size
                return out.put((back @ np.linalg.inv(m)).transpose(0, 2, 1).reshape(-1, 16).astype("<f4"), "MAT4", target=None)
            skin["inverseBindMatrices"] = once(skin["inverseBindMatrices"], ("bind",), bind)
    for i, node in enumerate(nodes):
        if "matrix" in node:
            own = np.array(node["matrix"], float).reshape(4, 4).T
            own[:3, 3] *= size
            node["matrix"] = (own if i in under else m @ own).T.reshape(-1).tolist()
            continue
        at = np.array(node.get("translation", [0, 0, 0]), float) * size
        if i not in under:
            at = turn @ at + shift
            if turned:
                node["rotation"] = _times(_quat(turn), np.array(node.get("rotation", [0, 0, 0, 1]), float)).tolist()
        if np.abs(at).max() > 0 or "translation" in node:
            node["translation"] = at.tolist()
    for clip in doc.get("animations") or []:
        for channel in clip["channels"]:
            path, node = channel["target"].get("path"), channel["target"].get("node")
            top, sampler = node is not None and node not in under, clip["samplers"][channel["sampler"]]
            cubic = sampler.get("interpolation") == "CUBICSPLINE"
            if path == "translation":
                def go(v: np.ndarray) -> int:
                    v = v * size
                    if top:
                        v = v @ turn.T
                        v[1::3 if cubic else 1] += shift if cubic else 0
                        v += 0 if cubic else shift
                    return out.put(v.astype("<f4"), "VEC3", target=None)
                sampler["output"] = once(sampler["output"], ("go", top, cubic), go)
            elif path == "rotation" and top and turned:
                sampler["output"] = once(sampler["output"], ("spin",), lambda v: out.put(_times(_quat(turn), v).astype("<f4"), "VEC4", target=None))
    for name, extension in (doc.get("extensions") or {}).items():
        if name.startswith("VRMC_springBone"):
            _longer(extension, size)


def four(out: Out) -> int:
    """No point follows more than four bones and its shares make one; returns how many points were changed."""
    changed = 0
    for mesh in out.doc.get("meshes") or []:
        for prim in mesh["primitives"]:
            a = prim["attributes"]
            if "JOINTS_0" not in a or "WEIGHTS_0" not in a:
                continue
            rows = {n: glb_utils.read_accessor(out.doc, out.binary, i).astype(float) for n, i in a.items() if n.startswith(("JOINTS_", "WEIGHTS_"))}
            sets = sorted(int(n[7:]) for n in rows if n.startswith("JOINTS_"))
            joints, weights = (np.concatenate([rows[f"{k}_{s}"] for s in sets], 1) for k in ("JOINTS", "WEIGHTS"))
            best = np.argsort(-weights, axis=1, kind="stable")[:, :HOLDS]
            j, w = np.take_along_axis(joints, best, 1), np.take_along_axis(weights, best, 1)
            total = w.sum(1, keepdims=True)
            wrong = (np.abs(total[:, 0] - 1) > 1e-3) & (total[:, 0] > 1e-6)
            if len(sets) == 1 and not wrong.any():
                continue
            changed += int((wrong | ((weights > 1e-4).sum(1) > HOLDS)).sum())
            w = np.where(total > 1e-6, w / np.maximum(total, 1e-9), w)
            j = np.where(w > 0, j, 0)
            for n in list(a):
                if n.startswith(("JOINTS_", "WEIGHTS_")):
                    del a[n]
            a["JOINTS_0"], a["WEIGHTS_0"] = out.put(j.astype("<u2" if j.max() > 255 else "u1"), "VEC4"), out.put(w.astype("<f4"), "VEC4")
    return changed


def _maps(material: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Where a material names its pictures, those of its extensions with them. What says by which places a picture lies stands in the
    extension that moves it, when there is one."""
    found, left = [], [material]
    while left:
        for key, one in left.pop().items():
            if isinstance(one, dict) and key != "extras":
                moved_by = (one.get("extensions") or {}).get("KHR_texture_transform") or {}
                found += [moved_by if "texCoord" in moved_by else one] if key.endswith("Texture") and "index" in one else []
                left.append(one)
    return found


def first(out: Out) -> int:
    """The skin of a character lies by the first set of places: engines and FBX read that one, whichever a file names. The sets change places,
    so nothing is lost; returns how many materials it was done for."""
    changed = 0
    prims = [p for mesh in out.doc.get("meshes") or [] for p in mesh.get("primitives") or []]
    for i, material in enumerate(out.doc.get("materials") or []):
        skin = next((m for m in ((material.get("pbrMetallicRoughness") or {}).get("baseColorTexture"),
                                 ((material.get("extensions") or {}).get("KHR_materials_pbrSpecularGlossiness") or {}).get("diffuseTexture"), material.get("emissiveTexture")) if m), None)
        which = int(_maps({"skinTexture": skin})[0].get("texCoord", 0)) if skin else 0
        own = [p["attributes"] for p in prims if p.get("material") == i]
        if not which or any(f"TEXCOORD_{which}" not in a for a in own):
            continue
        swap = {0: which, which: 0}
        for a in {id(a): a for a in own}.values():
            sets = {n: a.pop(n) for n in ("TEXCOORD_0", f"TEXCOORD_{which}") if n in a}
            a.update({f"TEXCOORD_{swap[int(n[9:])]}": v for n, v in sets.items()})
        for one in _maps(material):
            one["texCoord"] = swap.get(int(one.get("texCoord", 0)), one.get("texCoord", 0))
        changed += 1
    return changed


def fit(source: Path, target: Path, height: Optional[float] = None) -> Dict[str, Any]:
    """The file brought to its height, its place and its way; tells what was done with it."""
    body = bodies.read(source)
    if not body.doc.get("skins"):
        raise ValueError("У модели нет скелета: в игру идёт модель с костями")
    at = np.concatenate([p.at for p in body.parts])
    low, tall = float(at[:, 1].min()), float(np.ptp(at[:, 1]))
    if not tall:
        raise ValueError("Модель плоская: у неё нет роста")
    size = (height / tall) if height else 1.0
    size = size if abs(size - 1) > 0.002 else 1.0
    quarter = int(np.round(np.degrees(np.arctan2(body.front[0], body.front[2])) / 90)) % 4       # a skeleton puts its feet a little apart: only a turn that is meant is undone
    turn = np.array([[[1, 0, 0], [0, 1, 0], [0, 0, 1]], [[0, 0, -1], [0, 1, 0], [1, 0, 0]], [[-1, 0, 0], [0, 1, 0], [0, 0, -1]], [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]][quarter], float)
    middle = turn @ np.median(at, axis=0)
    aside = np.array([middle[0], 0, middle[2]])
    shift = -(aside if np.linalg.norm(aside) > 0.25 * tall else np.zeros(3)) * size
    shift[1] = -low * size if abs(low) > 0.002 * tall else 0.0
    out = Out(body.doc, body.binary)
    held, flat, laid = four(out), level(out), first(out)
    if size != 1.0 or quarter or shift.any():
        moved(out, size, turn, shift)
    out.write(target)
    done = [*([f"Рост был {_said(tall, 2)} м, стал {_said(tall * size, 2)} м"] if size != 1.0 else []), *([f"Персонаж смотрел в сторону и развёрнут вперёд: на {quarter * 90}°"] if quarter else []),
            *(["Масштаб снят с узлов скелета и записан в длины костей: движкам так проще"] if flat else []), *(["Стопы поставлены на пол"] if shift[1] else []), *(["Персонаж поставлен в середину сцены"] if shift[0] or shift[2] else []),
            *(["Рисунок кожи лежал по второй развёртке модели, теперь она первая: движки берут только первую"] if laid else []),
            *([f"Веса поправлены у {held} точек: не больше четырёх костей на точку, сумма ровно единица"] if held else [])]
    return {"size": size, "quarter": quarter, "turn": turn.tolist(), "shift": shift.tolist(), "done": done}


# ---------- the finished file, opened anew ----------

def _names(mesh: Dict[str, Any]) -> List[str]:
    many = max((len(p.get("targets") or []) for p in mesh["primitives"]), default=0)
    names = (mesh.get("extras") or {}).get("targetNames") or []
    return [str(names[i]) if i < len(names) else f"#{i + 1}" for i in range(many)]


def _bones(doc: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """The bones by their names with the bone each hangs on."""
    nodes, up = doc.get("nodes") or [], bodies._tree(doc)
    joints = {j for s in doc.get("skins") or [] for j in s["joints"]}
    name = lambda i: str(nodes[i].get("name") or f"#{i}")
    return {name(j): name(up[j]) if up.get(j) in joints else None for j in joints}


def _pictures(doc: Dict[str, Any], binary: bytes) -> Tuple[int, int, List[str]]:
    import cv2

    wide, wrong = 0, []
    images = doc.get("images") or []
    for i, image in enumerate(images):
        name = image.get("name") or f"картинка {i + 1}"
        if "bufferView" not in image:
            if not str(image.get("uri", "")).startswith("data:"):
                wrong.append(f"{name}: лежит в отдельном файле")
            continue
        view = doc["bufferViews"][image["bufferView"]]
        start = int(view.get("byteOffset", 0))
        seen = cv2.imdecode(np.frombuffer(bytes(binary[start:start + int(view["byteLength"])]), np.uint8), cv2.IMREAD_UNCHANGED)
        if seen is None:
            wrong.append(f"{name}: не открывается")
        else:
            wide = max(wide, *seen.shape[:2])
    return len(images), wide, wrong


def _said(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _row(ident: str, title: str, value: str, state: str = "ok", note: str = "") -> Dict[str, str]:
    return {"id": ident, "title": title, "value": value, "state": state, "note": note}


def told(source: Path, packed: Path, change: Dict[str, Any], height: Optional[float], other: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The finished file read anew against the source. ``other``: what a program that shows it has read in it and how its springs swing."""
    was, now = bodies.read(source), bodies.read(packed)
    turn, shift = np.array(change["turn"]), np.array(change["shift"])
    rows: List[Dict[str, str]] = []
    a, b = (np.concatenate([p.at for p in x.parts]) for x in (was, now))
    tall = float(np.ptp(b[:, 1]))
    faces = [sum(len(p.faces) for p in x.parts) for x in (was, now)]

    off = float(np.abs(a * change["size"] @ turn.T + shift - b).max()) if a.shape == b.shape else np.inf
    same = faces[0] == faces[1] and off < 2e-4 * tall
    rows.append(_row("shape", "Форма", f"{faces[1]:,} треугольников".replace(",", " "), "bad" if not same else "warn" if faces[1] > MANY else "ok",
                     "Форма разошлась с исходной" if not same else "Для одного персонажа в игре это много" if faces[1] > MANY else "Совпала с исходной"))

    old, new = _bones(was.doc), _bones(now.doc)
    lost = [n for n in old if n not in new or old[n] != new[n] and old[n] is not None]
    rows.append(_row("bones", "Скелет", f"костей {len(new)}", "bad" if lost else "ok", f"Пропали или перевешены: {', '.join(lost[:5])}" if lost else "Кости и их связи на месте"))

    loose, over, uneven = 0, 0, 0
    for p in now.parts:
        if "JOINTS_0" not in p.rows:
            continue
        total = sum(p.rows[n].sum(1) for n in p.rows if n.startswith("WEIGHTS_"))
        loose, uneven, over = loose + int((total < 1e-3).sum()), uneven + int((np.abs(total - 1) > 0.01).sum()), over + int("JOINTS_1" in p.rows)
    rows.append(_row("weights", "Веса", f"без костей точек: {loose}" if loose else "все точки держатся за кости", "bad" if loose or uneven or over else "ok",
                     "Эти точки останутся на месте, когда персонаж пойдёт" if loose else "Сумма весов не равна единице" if uneven else "Больше четырёх костей на точку" if over else "Не больше четырёх костей на точку"))

    shapes, before = ({n for i in {p.mesh for p in x.parts} for n in _names(x.doc["meshes"][i])} for x in (was, now))
    gone, common = sorted(shapes - before), [n for n in SHAPES if n in before]
    apart = 0.0
    if len(was.parts) == len(now.parts):
        for p, q in zip(was.parts, now.parts):
            for s, t in zip(p.targets, q.targets):
                if "POSITION" in s and "POSITION" in t and len(s["POSITION"]) == len(t["POSITION"]):
                    way = turn.T if "JOINTS_0" in p.rows else np.eye(3)
                    apart = max(apart, float(np.abs(s["POSITION"] * change["size"] @ way - t["POSITION"]).max()))
    bent = apart > 2e-4 * tall
    rows.append(_row("face", "Мимика", f"форм {len(before)}" if before else "нет", "bad" if gone or bent else "ok" if len(common) == len(SHAPES) else "warn",
                     f"Пропали: {', '.join(gone[:5])}" if gone else "Формы сдвинулись" if bent else f"Все {len(SHAPES)} общие формы на месте: их понимают движки и захват лица" if len(common) == len(SHAPES)
                     else f"Общих форм {len(common)} из {len(SHAPES)}: захват лица сыграет не всё" if before else "Персонаж останется без выражений"))

    count, wide, wrong = _pictures(now.doc, now.binary)
    bare = [i for i, m in enumerate(now.doc.get("materials") or []) if (m.get("pbrMetallicRoughness") or {}).get("baseColorTexture") is None]
    rows.append(_row("look", "Материалы", f"{len(now.doc.get('materials') or [])}, картинок {count}" + (f" до {wide} точек" if wide else ""), "bad" if wrong else "warn" if wide > WIDE or not count and bare else "ok",
                     "; ".join(wrong[:3]) if wrong else "Картинка больше 4096 точек: в игре её придётся уменьшить" if wide > WIDE else "Цвет сплошной, без картинок" if not count else "Все картинки внутри файла и открываются"))

    odd = not SMALL < tall < TALL
    rows.append(_row("height", "Рост", f"{_said(tall, 2)} м", "bad" if odd or height and abs(tall - height) > 0.01 * height else "ok" if height else "warn",
                     "Похоже на другие единицы: впишите рост в метрах" if odd else "Как задано" if height else "Рост не задан: файл остался в размере исходной модели"))
    low, side = float(b[:, 1].min()), float(np.degrees(np.arctan2(now.front[0], now.front[2])))
    rows.append(_row("stand", "Стоит", "на полу, лицом вперёд" if abs(low) < 0.005 * tall and abs(side) < 46 else f"до пола {low:.3f} м, поворот {side:.0f}°", "ok" if abs(low) < 0.005 * tall and abs(side) < 46 else "bad"))

    clips = [[c.get("name") for c in x.doc.get("animations") or []] for x in (was, now)]
    if clips[0]:
        off = [n for n in clips[0] if n not in clips[1]]
        for name in clips[0] if not off else []:
            (a, _, long), (b, _, last) = (glb_utils.sample_glb_skeleton_positions(p, max_frames=4, clip_name=name) for p in (source, packed))
            if a.shape != b.shape or abs(long - last) > 1e-3 or np.abs(a * change["size"] @ turn.T + shift - b).max() > 1e-3 * tall:
                off.append(name)
        rows.append(_row("clips", "Движения", str(len(clips[1])), "bad" if off else "ok", f"Пошли иначе: {', '.join(str(n) for n in off[:4])}" if off else "Кости идут так же, как в исходном файле"))
    if other:
        swing = other.get("springs") or []
        still = [s["title"] for s in swing if s["state"] != "ok"]
        rows.append(_row("springs", "Качание", ", ".join(s["title"].lower() for s in swing) if swing else "нет", "bad" if still else "ok",
                         f"Не качается или не успокаивается: {', '.join(still)}" if still else "Проверено толчком: качаются и успокаиваются" if swing else other.get("why") or "Нет хвоста, ушей, волос и ткани на своих костях"))
        missed = [n for n, had in ((n, set(other["bones"])) for n in new) if n not in had and not n.startswith("#")] + [n for n in sorted(before) if n not in other["shapes"] and not n.startswith("#")]
        rows.append(_row("opens", "Открывается", "да", "bad" if missed else "ok", f"Другая программа не нашла: {', '.join(missed[:5])}" if missed else "Другая программа нашла те же кости и формы"))
    mb = Path(packed).stat().st_size / 1e6
    rows.append(_row("file", "Файл", f"{_said(mb, 1)} МБ", "warn" if mb > HEAVY else "ok", "Тяжёлый: уменьшите картинки" if mb > HEAVY else ""))
    states = {r["state"] for r in rows}
    return {"rows": rows, "done": change["done"], "height": round(tall, 4), "triangles": faces[1], "bones": len(new), "shapes": sorted(before), "mb": round(mb, 1), "state": "bad" if "bad" in states else "warn" if "warn" in states else "ok"}


def _second(work: Path, target: Path, other: Path, ask: Callable[..., Dict[str, Any]]) -> Dict[str, str]:
    """The same character as FBX with its pictures beside it, in one archive; it is told as a row of the report."""
    folder, title = work / "fbx", "Второй файл, FBX"
    folder.mkdir()
    try:
        made = fbx.write(target, folder)
        seen = ask("twin", target, other=str(folder / made["file"]))
    except (ValueError, KeyError, IndexError) as e:
        return _row("fbx", title, "не записан", "warn", f"Первый файл цел. Что случилось: {e}")
    lost = [n for k in ("meshes", "bones", "shapes", "clips") for n in seen[k]]
    off = max(seen["off"].values(), default=0.0)
    if lost or off > APART:
        return _row("fbx", title, "не сошёлся", "warn", f"Первый файл цел. Во втором {'нет: ' + ', '.join(lost[:5]) if lost else 'точки сдвинулись'}, поэтому он не отдан")
    with zipfile.ZipFile(other, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for one in sorted(folder.iterdir()):
            z.write(one, one.name)
    pictures = len(made["pictures"])
    # an engine that counts them anew turns the light on the whole face with every shape: the ones in the file are right
    light = ["Нормали форм лица берите из файла: при импорте выберите Blend Shape Normals — Import"] if made["shapes"] else []
    return _row("fbx", title, f"{_said(Path(other).stat().st_size / 1e6, 1)} МБ" + (f", картинок рядом {pictures}" if pictures else ""), "ok",
                ". ".join(["Кости, формы и движения совпали с первым", *([f"Не помещается в FBX: {'; '.join(made['lost'])}"] if made["lost"] else []), *light]))


def pack(source: Path, target: Path, node: str, run: Callable[[List[str]], None], height: Optional[float] = None, springs: bool = True, other: Optional[Path] = None) -> Dict[str, Any]:
    """The whole way: made, written, opened anew, told. ``run`` starts a command and raises when it fails. ``other``: where the archive with the FBX goes."""
    with tempfile.TemporaryDirectory(prefix="bb-pack-") as tmp:
        work = Path(tmp)

        def ask(what: str, model: Path, **more: str) -> Dict[str, Any]:
            request, out = work / f"{what}-ask.json", work / f"{what}.json"
            request.write_text(json.dumps({"do": what, "model": str(model), "out": str(out), "glb": str(work / "sprung.glb"), **more}), encoding="utf-8")
            run([node, str(SCRIPT), str(request)])
            return json.loads(out.read_text(encoding="utf-8"))

        change = fit(source, work / "fit.glb", height)
        lively = ask("springs", work / "fit.glb") if springs else {}
        made = work / "sprung.glb"
        shutil.copyfile(made if made.is_file() else work / "fit.glb", target)
        seen = ask("look", target)
        if not springs:
            seen["why"] = "Выключено при сборке"
        elif lively.get("had"):
            change["done"].append("Качание уже было в файле: оставлено как есть")
        report = told(source, target, change, height, seen)
        if other is not None:
            row = _second(work, target, other, ask)
            report["rows"].append(row)
            report["state"] = report["state"] if report["state"] != "ok" else row["state"]
        return report
