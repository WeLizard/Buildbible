"""A made-up street with one house and the measured plan of that house: what the checks of «План мира» work on."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from buildbible.onboarding import world_map as wm

MAP, HOUSE = "Town", "N01"


def slab(name, x0, z0, x1, z1, y=0.0, material=()):
    """A flat quad facing up: what a road, a lawn or a paving slab is."""
    verts = [(x0, y, z0), (x0, y, z1), (x1, y, z0), (x1, y, z1)]
    return wm.describe_mesh(name, "District/" + name, verts, [(0, 1, 2), (1, 3, 2)], material)


def box(name, x0, y0, z0, x1, y1, z1, path=None):
    """A closed box: walls and roof, as a house or a tree trunk."""
    v = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    # indices: x-bit 4, y-bit 2, z-bit 1
    faces = [(2, 3, 6), (3, 7, 6), (0, 4, 1), (1, 4, 5), (0, 1, 2), (1, 3, 2),
             (4, 6, 5), (5, 6, 7), (0, 2, 4), (2, 6, 4), (1, 5, 3), (3, 5, 7)]
    return wm.describe_mesh(name, path or ("District/" + name), v, faces)


def stands(ident, path, prefab, pos, size, yaw=0, scale=1.0, foot=0.0):
    """A prefab of the scene: its box is the one of a box turned and scaled. ``foot`` - how far below the point it is held by its bottom is."""
    a = math.radians(yaw)
    w, h, d = (v * scale for v in size)
    wide, deep = (w * abs(math.cos(a)) + d * abs(math.sin(a))) / 2, (w * abs(math.sin(a)) + d * abs(math.cos(a))) / 2
    return {"id": ident, "name": path.split("/")[-1], "path": path, "prefab": prefab, "pos": pos, "yaw": yaw, "bounds": [pos[0] - wide, pos[1] - foot, pos[2] - deep, pos[0] + wide, pos[1] - foot + h, pos[2] + deep]}


def district():
    objects = [
        slab("Street__road", -40, -10, 40, -4),
        slab("Street__sidewalk", -40, -4, 40, -2, y=0.15),
        box("N01__house", -20, 0, 5, -10, 6, 13),
        slab("N01__lawn", -25, -2, -5, 20, y=0.05),
        slab("N01__driveway", -9, -2, -5.5, 5, y=0.06),
        slab("N01__path", -16, -2, -14.5, 5, y=0.07),
        box("Oak_tree", 9, 0, 9, 11, 5, 11),
        box("Lamp", -15.2, 2, 8.8, -14.8, 2.4, 9.2),
    ]
    return {"format": wm.FORMAT, "version": wm.VERSION, "source": {"kind": "test", "name": "town"},
            "units": "m", "up": "y", "objects": objects,
            "instances": [{"id": "inst-1", "name": "Bench", "path": "District/Bench", "prefab": "Assets/Bench.prefab",
                           "pos": [0, 0, 0], "yaw": 0, "bounds": [-1, 0, -0.3, 1, 0.8, 0.3]}],
            "lights": [{"id": "l1", "name": "Street light", "type": "point", "pos": [30, 4, -3]}],
            "catalog": [{"id": "Assets/Bench.prefab", "name": "Bench", "size": [2, 0.8, 0.6], "in_scene": 1}]}


# ---- the house inside: walls of 0.2 m, a hall with a stair, a kitchen, a store, a bedroom above --------------------

def rect(x0, z0, x1, z1):
    return [[x0, z0], [x1, z0], [x1, z1], [x0, z1]]


def layout():
    room = lambda ident, level, name, polygon, y: {"id": ident, "level": level, "name": name, "polygon": polygon, "y": y, "clear_height": 2.7}
    door = lambda ident, a, b, axis, coord, along, width=0.9, **more: {"id": ident, "level": "G", "type": "door", "from": a, "to": b, "axis": axis, "coord": coord, "along": along, "width": width, "height": 2.1, **more}
    return {
        "meta": {"revision": "TownHouse-A"},
        "parameters": {"wall": 0.2, "slab": 0.3, "ceilings": {"G": 2.7, "U": 2.6}, "door_width": 0.9, "door_height": 2.1},
        "levels": {"SITE": {"name": "Участок", "y": 0}, "G": {"name": "Первый этаж", "y": 0}, "U": {"name": "Второй этаж", "y": 3}},
        "envelopes": {"G": [rect(-20, 5, -10, 13)], "U": [rect(-20, 5, -10, 13)]},
        "rooms": [room("YARD", "SITE", "Двор", rect(-25, -2, -5, 4.99), 0), room("G1", "G", "Прихожая", rect(-19.8, 5.2, -15.1, 12.8), 0), room("G2", "G", "Кухня", rect(-14.9, 5.2, -10.2, 8.9), 0),
                  room("G3", "G", "Кладовая", rect(-14.9, 9.1, -10.2, 12.8), 0), room("U1", "U", "Спальня", rect(-19.8, 5.2, -10.2, 12.8), 3)],
        "portals": [door("D1", "YARD", "G1", "z", 5.1, -16.2), door("D2", "G1", "G2", "x", -15, 7), door("D3", "G1", "G3", "x", -15, 11)],
        "windows": [{"id": "W1", "level": "G", "room": "G2", "axis": "x", "coord": -10.1, "along": 7, "width": 1.2, "height": 1.2, "sill": 0.9}],
        "stairs": [{"id": "ST1", "name": "Лестница", "kind": "straight", "from": "G1", "to": "U1", "levels": ["G", "U"], "footprint": rect(-19.7, 7.5, -18.7, 12), "width": 1.0, "rise_total": 3,
                    "path": [[-19.2, 0, 7.5], [-19.2, 3, 12]]}],
        "routes": [{"id": "R1", "level": "G", "name": "К столу", "kind": "ordinary", "width": 0.8, "path": [[-16.2, 6], [-15.5, 7], [-14, 7]]}],
        "actors": [{"id": "adult", "name": "Взрослый", "standing_height": 1.75, "diameter": 0.5, "speed": 1.4}, {"id": "cat", "name": "Кошка", "standing_height": 0.35, "crawl_height": 0.25, "diameter": 0.25, "speed": 2}],
        "objects": [{"id": "O1", "name": "Стол", "kind": "table", "under_clearance": 0.65}, {"id": "O2", "name": "Чашка", "kind": "cup"}, {"id": "O3", "name": "Котёл", "kind": "boiler"},
                    {"id": "O4", "name": "Полка в стене", "kind": "shelf", "room": "G1", "level": "G", "position": [-16, 0, 12.6], "size": [1, 0.3, 2], "yaw_deg": 0}],
    }


def items():
    thing = lambda ident, plan, name, room, x, y, z, size, **more: {"id": ident, "plan_id": plan, "name": name, "roomId": room, "level": "G", "x": x, "y": y, "z": z, "yaw": 0, "bounds_size": size, "bounds_center": [0, size[1] / 2, 0],
                                                                    "placementMode": "floor", "editable": True, **more}
    return {"scene": f"Assets/Scenes/{MAP}.unity", "exported_at": "2026-12-01T10:00:00Z",
            "furniture": [thing("obj-table", "O1", "O1_Table", "G2", -12.5, 0, 7, [1.4, 0.75, 0.8]), thing("obj-boiler", "O3", "O3_Boiler", "G3", -10.8, 0, 12.3, [0.6, 1.6, 0.6], editable=False, locked_reason="Трубы вмурованы в стену")],
            "items": [thing("obj-cup", "O2", "Item_Cup", "G2", -12.3, 0.75, 7, [0.1, 0.1, 0.1], anchorObjectId="obj-table", placementMode="surface")],
            "catalog": [{"asset_path": "Assets/Props/Chair.fbx", "name": "Стул", "category": "furniture", "bounds_size": [0.5, 0.9, 0.5], "normalize_origin": True},
                        {"asset_path": "Assets/Props/Sofa.fbx", "name": "Диван", "category": "furniture", "bounds_size": [2, 0.8, 0.9], "normalize_origin": True}]}


def scene():
    """The dump of the district with the furniture of the house in it: the table stands where the plan says, the boiler has been moved since."""
    dump = district()
    dump["objects"] += [box("Top", -13.2, 0, 6.6, -11.8, 0.75, 7.4, "House/Furniture/O1_Table/Top"), box("Body", -11.6, 0, 12.0, -11.0, 1.6, 12.6, "House/Furniture/O3_Boiler/Body"),
                        box("Cup", -12.35, 0.75, 6.95, -12.25, 0.85, 7.05, "House/Items/Item_Cup")]
    return dump


def files():
    """The documents of the made-up project: where its plan lies nobody tells BuildBible, it finds it."""
    return {"docs/house/layout.json": json.dumps(layout(), ensure_ascii=False).encode(), "docs/house/items.json": json.dumps(items(), ensure_ascii=False).encode()}


def put_map(companion, dump=None, name=MAP):
    folder = companion / "world" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / wm.DUMP).write_text(json.dumps(dump or scene(), ensure_ascii=False), encoding="utf-8")
    return folder


class Engine:
    """The manners of the adapter in a few lines, for a scene that is open: it remembers by prints what stands in it, touches only what has another
    print and takes away only what it is told to. All of it lies in the folder of the map, so another look at it is another ``Engine``."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.doc = self._read("send/standing.json") or {"format": "buildbible.world-standing", "version": 1, "project": "", "scene": "", "unsaved": False, "applied": []}

    def _read(self, name):
        path = self.folder / name
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    @property
    def stands(self):
        return {r["id"]: r["sha"] for r in self.doc["applied"]}

    def tell(self, stands, hands=(), unsaved=True):
        """What stands in the scene; what is on the disk is kept until the scene is saved."""
        disk = self.doc.get("saved", self.doc["applied"])
        self.doc = {**self.doc, "unsaved": unsaved, "applied": [{"id": k, "sha": v, **({"hand": True} if k in hands else {})} for k, v in stands.items()]}
        self.doc.pop("saved", None)
        if unsaved:
            self.doc["saved"] = disk
        (self.folder / "send").mkdir(exist_ok=True)
        (self.folder / "send" / "standing.json").write_text(json.dumps(self.doc), encoding="utf-8")

    def save(self):
        self.tell(self.stands, unsaved=False)

    def close(self):
        """Closed without being saved: what is on the disk is all there is."""
        self.tell({r["id"]: r["sha"] for r in self.doc.get("saved", self.doc["applied"])}, unsaved=False)

    def claim(self, ident):
        with open(self.folder / "send" / f"{ident}.taken", "x", encoding="utf-8") as f:
            f.write(json.dumps({"by": "engine", "at": int(time.time())}))

    def take(self, wrong=(), scene="Assets/Scenes/Town.unity", saved=False, **more):
        """What was asked is done, all but ``wrong`` (numbers or kinds of edits). The answer: what has been touched."""
        asked, stands, done = self._read("send/request.json"), self.stands, []
        self.claim(asked["id"])
        for ident in asked["gone"]:
            if stands.pop(ident, None) is not None:
                done.append({"id": ident, "op": "", "status": "returned", "message": "убрано"})
        for e in asked["edits"]:
            if e["op"] == "keep" or not e.get("again") and stands.get(e["id"]) == e["sha"]:
                continue
            bad = e["id"] in wrong or e["op"] in wrong
            done.append({"id": e["id"], "op": e["op"], "status": "failed" if bad else "applied", "message": "нет такой модели" if bad else ""})
            if not bad:
                stands[e["id"]] = e["sha"]
        self.tell(stands, unsaved=not saved)
        (self.folder / "apply_report.json").write_text(json.dumps({"format": "buildbible.world-apply", "request": asked["id"], "scene": scene, "applied_at": "2026-12-31T10:00:00Z", "saved": saved, "results": done, **more}), encoding="utf-8")
        return {r["id"]: r["status"] for r in done}
