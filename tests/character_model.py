"""A character for the checks of its build (V-143): one metre tall, it looks along +Z, with a drawn face, a neck, arms, legs and a tail, with or
without bones. Its parts are closed surfaces of turning, so a hole anywhere is a fault of what was done with it."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from buildbible.extensions.character.out import Out
from buildbible.extensions.motion_studio import glb_utils

NECK, CHIN, EYES, MOUTH = 0.765, 0.80, 0.90, 0.845       # how high they are
# bone → its parent and its place
BONES = {"Hips": (None, (0, .48, 0)), "Spine": ("Hips", (0, .6, 0)), "Neck": ("Spine", (0, .74, 0)), "Head": ("Neck", (0, .80, 0)),
         **{f"{s}{n}": (f"{s}{up}" if up else "Hips" if n == "UpLeg" else "Spine", (x * w, y, z)) for s, w in (("Left", 1), ("Right", -1)) for n, up, x, y, z in (
             ("UpLeg", "", .06, .45, 0), ("Leg", "UpLeg", .06, .25, .005), ("Foot", "Leg", .06, .05, 0), ("ToeBase", "Foot", .06, .02, .06),
             ("Arm", "", .12, .69, 0), ("ForeArm", "Arm", .24, .69, -.005), ("Hand", "ForeArm", .36, .69, 0))},
         "Tail1": ("Hips", (0, .46, -.1)), "Tail2": ("Tail1", (0, .46, -.2)), "Tail3": ("Tail2", (0, .46, -.3))}
NAMES = list(BONES)


def picture(size=1024) -> bytes:
    """The face as it is seen from the front; the picture lies over a square metre."""
    image = Image.new("RGB", (size, size), (214, 160, 120))
    draw, at = ImageDraw.Draw(image), lambda x, y: ((x + .5) * size, (1 - y) * size)

    def spot(x, y, a, b, colour):
        (cx, cy), a, b = at(x, y), a * size, b * size
        draw.ellipse((cx - a, cy - b, cx + a, cy + b), fill=colour)

    for x in (-.04, .04):
        spot(x, EYES, .021, .016, (250, 250, 250))
        spot(x, EYES, .011, .011, (20, 25, 30))
        draw.line([at(x - .02, .932), at(x + .02, .932)], fill=(80, 45, 25), width=size // 160)
    draw.line([at(-.028, MOUTH + .002), at(0, MOUTH), at(.028, MOUTH + .002)], fill=(110, 40, 40), width=max(2, size // 300))
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def turned(line, radius, sides, along=(0, 1, 0), flat=1.0):
    """A closed surface round a straight line: ``line`` — places on it, ``radius`` — at each; the ends come to a point."""
    along = np.array(along, float)
    across = np.array([1.0, 0, 0]) if abs(along[1]) > .9 else np.array([0, 1.0, 0])
    beside = np.cross(across, along)
    turn = np.linspace(0, 2 * np.pi, sides, endpoint=False)
    ring = across[None] * np.cos(turn)[:, None] + flat * beside[None] * np.sin(turn)[:, None]
    at = np.concatenate([line[:1], (line[1:-1, None] + ring[None] * radius[1:-1, None, None]).reshape(-1, 3), line[-1:]])
    rows, n = len(line) - 2, sides
    k = np.arange(n)
    faces = [np.stack([np.zeros(n, int), 1 + (k + 1) % n, 1 + k], 1)]
    for r in range(rows - 1):
        a, b = 1 + r * n + k, 1 + r * n + (k + 1) % n
        faces += [np.stack([a, b, a + n], 1), np.stack([b, b + n, a + n], 1)]
    last = 1 + (rows - 1) * n
    faces.append(np.stack([np.full(n, len(at) - 1), last + k, last + (k + 1) % n], 1))
    faces = np.concatenate(faces)
    v = at[faces]
    if np.einsum("ij,ij->i", v[:, 0], np.cross(v[:, 1], v[:, 2])).sum() < 0 or np.einsum("ij,ij->i", v[:, 0] - at.mean(0), np.cross(v[:, 1] - at.mean(0), v[:, 2] - at.mean(0))).sum() < 0:
        faces = faces[:, ::-1]
    return at, faces


def trunk(fine=1.0, low=.40, neck=.045, collar=0.0):
    """The torso, the neck and the head of one skin; ``low``: only what is above it."""
    y = np.linspace(low, 1.0, int(90 * fine * (1 - low) / .6))
    profile = [(.40, 0), (.41, .06), (.45, .105), (.6, .115), (.68, .125), (.72, .10), (.74, neck + .012), (.755, neck), (.78, neck), (.792, neck + .012)]
    r = np.interp(y, [p[0] for p in profile], [p[1] for p in profile])
    head = np.sqrt(np.clip(1 - ((y - .895) / .105) ** 2, 0, None)) * .115
    r = np.where(y > .80, np.maximum(head, np.where(y < .83, r[np.searchsorted(y, .792)] if low < .79 else 0, 0)), r)
    r[[0, -1]] = 0
    at, faces = turned(np.stack([np.zeros_like(y), y, np.zeros_like(y)], 1), r, int(64 * fine), flat=.95)
    front = at[:, 2] > 0
    at[:, 2] += front * .022 * np.exp(-(at[:, 0] / .013) ** 2 - ((at[:, 1] - .872) / .014) ** 2)
    if collar:
        up = np.array([.70, .701, .76, collar, collar + .001])
        ring, more = turned(np.stack([0 * up, up, 0 * up], 1), np.array([0, .10, .125, .125, 0]), 48)
        at, faces = np.concatenate([at, ring]), np.concatenate([faces, more + len(at)])
    return at, faces


def _mix(value, stops):
    """Shares of bones along a line: ``stops`` — (place, bone), smooth between."""
    out, places = np.zeros((len(value), len(NAMES))), [s[0] for s in stops]
    for i, (_, bone) in enumerate(stops):
        out[:, NAMES.index(bone)] += np.interp(value, places, np.eye(len(stops))[i])
    return out


def parts(fine=1.0, tail=True, **trunk_shape):
    """``[(places, triangles, shares of the bones)]``."""
    at, faces = trunk(fine, **trunk_shape)
    out = [(at, faces, _mix(at[:, 1], [(.44, "Hips"), (.56, "Spine"), (.71, "Spine"), (.75, "Neck"), (.79, "Neck"), (.815, "Head")]))]
    for side, w in (("Left", 1), ("Right", -1)):
        x = np.linspace(.09, .44, 24)
        at, faces = turned(np.stack([x * w, np.full(24, .69), 0 * x], 1), np.array([0, *np.full(22, .024), 0]), 14, (w, 0, 0))
        out.append((at, faces, _mix(np.abs(at[:, 0]), [(.09, "Spine"), (.13, f"{side}Arm"), (.21, f"{side}Arm"), (.27, f"{side}ForeArm"), (.34, f"{side}ForeArm"), (.38, f"{side}Hand")])))
        y = np.linspace(.0, .5, 30)
        at, faces = turned(np.stack([np.full(30, .06 * w), y, 0 * y], 1), np.array([0, *np.full(28, .035), 0]), 14)
        at[:, 2] += (at[:, 1] < .05) * (at[:, 2] > 0) * .05
        out.append((at, faces, _mix(at[:, 1], [(.03, f"{side}ToeBase"), (.05, f"{side}Foot"), (.2, f"{side}Leg"), (.3, f"{side}UpLeg"), (.42, f"{side}UpLeg"), (.5, "Hips")])))
    if tail:
        z = np.linspace(-.05, -.42, 24)
        at, faces = turned(np.stack([0 * z, np.full(24, .46), z], 1), np.array([0, *np.full(22, .018), 0]), 10, (0, 0, -1))
        out.append((at, faces, _mix(-at[:, 2], [(.08, "Hips"), (.12, "Tail1"), (.18, "Tail1"), (.22, "Tail2"), (.28, "Tail2"), (.32, "Tail3")])))
    return out


def write(path: Path, pieces, bones=False, way=None, shift=(0, 0, 0), over=None, more=0, clip=True) -> Path:
    """The GLB. ``way``: a matrix 3×3 all the places go through; ``over``: a scale of the node over the bones, as files counted in centimetres
    have; ``more``: so many extra bones with a small share at every point; ``clip``: with bones it also has a movement, a nod."""
    way, shift = np.eye(3) if way is None else np.array(way, float), np.array(shift, float)
    out = Out({"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": "Body", "mesh": 0}], "meshes": [{"name": "Body", "primitives": []}],
               "materials": [{"name": "Skin", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0, "roughnessFactor": .8}}], "textures": [{"source": 0}]}, b"")
    out.doc["images"] = [{"mimeType": "image/png", "name": "Skin", "bufferView": out.view(picture())}]
    at, faces = np.concatenate([p[0] for p in pieces]), np.concatenate([p[1] + n for p, n in zip(pieces, np.cumsum([0, *(len(p[0]) for p in pieces)]))])
    v = at[faces]
    normal = np.zeros_like(at)
    np.add.at(normal, faces.reshape(-1), np.repeat(np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]), 3, 0))
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    uv, shares = np.stack([at[:, 0] + .5, 1 - at[:, 1]], 1), np.concatenate([p[2] for p in pieces]) if bones else None
    # the picture lies over the front only: the back has points of its own at a plain place of it
    back = v[:, :, 2].mean(1) < -1e-9
    used, number = np.unique(faces[back], return_inverse=True)
    faces = faces.copy()
    faces[back] = len(at) + number.reshape(-1, 3)
    at, normal, uv = np.concatenate([at, at[used]]), np.concatenate([normal, normal[used]]), np.concatenate([uv, np.full((len(used), 2), .03)])
    shares = np.concatenate([shares, shares[used]]) if bones else None
    spread = way / np.cbrt(np.linalg.det(way))
    prim = {"attributes": {"POSITION": out.put((at @ way.T + shift).astype("<f4"), "VEC3", bounds=True), "NORMAL": out.put((normal @ spread.T).astype("<f4"), "VEC3"),
                           "TEXCOORD_0": out.put(uv.astype("<f4"), "VEC2")},
            "indices": out.put(faces.reshape(-1).astype("<u4"), "SCALAR", target=34963), "material": 0}
    out.doc["meshes"][0]["primitives"].append(prim)
    if bones:
        size, unit = np.cbrt(np.linalg.det(way)), over or 1.0
        place = {n: spread @ np.array(p, float) * size + shift for n, (_, p) in BONES.items()}
        nodes = out.doc["nodes"]
        nodes.append({"name": "Skeleton", "scale": [unit] * 3} if over else {"name": "Skeleton"})
        half = np.arctan2(spread[0, 2], spread[0, 0]) / 2       # the bones stand the way the figure looks
        first = len(nodes)
        for name, (up, _) in BONES.items():
            local = place[name] / unit if up is None else spread.T @ (place[name] - place[up]) / unit
            nodes.append({"name": name, "translation": local.tolist(), **({"rotation": [0, float(np.sin(half)), 0, float(np.cos(half))]} if up is None and abs(half) > 1e-9 else {})})
            (nodes[1] if up is None else nodes[first + NAMES.index(up)]).setdefault("children", []).append(len(nodes) - 1)
        back = np.tile(np.eye(4), (len(NAMES), 1, 1))
        for i, name in enumerate(NAMES):
            stand = np.eye(4)
            stand[:3, :3], stand[:3, 3] = spread * unit, place[name]
            back[i] = np.linalg.inv(stand)
        order = np.argsort(-shares, axis=1, kind="stable")[:, :4 + (4 if more else 0)]
        weight = np.take_along_axis(shares, order, 1)
        if more:
            weight[:, :4 + more] += .02
            weight /= weight.sum(1, keepdims=True)
        for s in range(order.shape[1] // 4):
            prim["attributes"][f"JOINTS_{s}"] = out.put(order[:, s * 4:s * 4 + 4].astype("<u2"), "VEC4")
            prim["attributes"][f"WEIGHTS_{s}"] = out.put(weight[:, s * 4:s * 4 + 4].astype("<f4"), "VEC4")
        out.doc["skins"] = [{"joints": list(range(first, first + len(NAMES))), "inverseBindMatrices": out.put(back.transpose(0, 2, 1).reshape(-1, 16).astype("<f4"), "MAT4", target=None)}]
        nodes[0]["skin"] = 0
        out.doc["scenes"][0]["nodes"] = [0, 1]
    if bones and clip:
        time = out.put(np.array([0, .5, 1], "<f4"), "SCALAR", target=None)
        turn = np.array([[0, 0, 0, 1], [np.sin(.3), 0, 0, np.cos(.3)], [0, 0, 0, 1]], "<f4")
        hips = np.array(nodes[first]["translation"]) + np.array([[0, 0, 0], [0, .1, .2], [0, 0, 0]]) * size / unit
        out.doc["accessors"][time].update(min=[0.0], max=[1.0])
        out.doc["animations"] = [{"name": "Кивок", "samplers": [{"input": time, "output": out.put(turn, "VEC4", target=None)}, {"input": time, "output": out.put(hips.astype("<f4"), "VEC3", target=None)}],
                                  "channels": [{"sampler": 0, "target": {"node": first + NAMES.index("Head"), "path": "rotation"}}, {"sampler": 1, "target": {"node": first, "path": "translation"}}]}]
    out.write(path)
    return path


GEAR = {"root": "Skeleton", "MCH-torso": "Skeleton", "ORG-Hips": "MCH-torso", "ORG-Spine": "ORG-Hips", "hand_ik": "Skeleton"}


def with_controls(source: Path, path: Path) -> Path:
    """The same character as an editor of rigs gives it out: the handles and their gear beside the bones. The bones of the skin hang where the
    gear left them — the back on the root, the legs and the arms on copies, the tip of the tail on nothing — and stand and move as they did."""
    doc, binary = glb_utils.split_glb(source.read_bytes())
    out = Out(doc, bytes(binary))
    doc, nodes = out.doc, out.doc["nodes"]
    at = {n: i for i, n in enumerate(x.get("name") for x in nodes)}
    place = {n: np.array(p, float) for n, (_, p) in BONES.items()}
    where = {"root": np.zeros(3), "MCH-torso": np.array([0, .55, 0]), "ORG-Hips": place["Hips"], "ORG-Spine": place["Spine"], "hand_ik": place["LeftHand"], "Skeleton": np.zeros(3), **place}
    over = {n: up for n, (up, _) in BONES.items()}
    over.update({"Hips": "root", "LeftUpLeg": "ORG-Hips", "RightUpLeg": "ORG-Hips", "Tail1": "ORG-Hips", "LeftArm": "ORG-Spine", "RightArm": "ORG-Spine", "Tail3": "Skeleton", **GEAR})
    for name in GEAR:
        at[name] = len(nodes)
        nodes.append({"name": name})
    for name, i in at.items():
        nodes[i].pop("children", None)
    for name, up in over.items():
        nodes[at[name]]["translation"] = (where[name] - where[up]).tolist()
        nodes[at[up]].setdefault("children", []).append(at[name])
    skin = doc["skins"][0]
    binds = np.concatenate([glb_utils.read_accessor(doc, binary, skin["inverseBindMatrices"]), np.stack([np.linalg.inv(np.block([[np.eye(3), where[n][:, None]], [np.zeros((1, 3)), 1.0]])).T.ravel() for n in GEAR])])
    skin.update(joints=skin["joints"] + [at[n] for n in GEAR], inverseBindMatrices=out.put(binds.astype("<f4"), "MAT4", target=None))
    for clip in doc.get("animations", []):
        for name in ("ORG-Hips", "Tail3"):      # what the constraints gave to the gear is written into its own tracks
            moved = next(c for c in clip["channels"] if c["target"] == {"node": at["Hips"], "path": "translation"})
            sampler = clip["samplers"][moved["sampler"]]
            rows = glb_utils.read_accessor(doc, bytes(out.binary), sampler["output"]) - where["Hips"] + where[name] - where[over[name]]
            clip["samplers"].append({**sampler, "output": out.put(rows.astype("<f4"), "VEC3", target=None)})
            clip["channels"].append({"sampler": len(clip["samplers"]) - 1, "target": {"node": at[name], "path": "translation"}})
    for name in BONES:
        nodes[at[name]]["name"] = f"DEF-{name}"
    out.write(path)
    return path


def open_edges(at, faces, size=1e-5) -> int:
    """Edges that have a triangle on one side only: a slit or a hole."""
    same = np.unique(np.round(at / size).astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1)
    f = same[faces]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    edges = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), 1)
    return int((np.unique(edges, axis=0, return_counts=True)[1] == 1).sum())
