"""Stubs of tools and features BuildBible does not have yet (owner's request 15.11.2026, card V-71).

``catalog/stubs.json`` describes each future tool once: what it will do, what exists today, where in
the Studio it shows up, a mock-up of its screen (zones on a grid) and the cards that will build it.
The Studio draws the mock-up as a drawing sheet marked «заглушка»; nothing on it works. Agents read
the same list through the CLI. When a tool is built, its entry leaves the catalog.

The core knows only the shape: ids, zone kinds, places. Titles and texts are data.

Shape of one stub::

    {"id": "video-frames", "title": "...", "kind": "tool" | "feature", "group": "<one of groups>",
     "places": ["tools", "project-tab", "project-tools", "wizard", "machine"],
     "tab": "<project tab title, with project-tab>", "cards": ["V-01"],
     "about": "...", "exists": "...", "source": "...",
     "zones": [{"id": "in", "kind": "<zone kind>", "label": "...", "note": "..."}],
     "layout": ["in grid grid", "ctl grid grid"],   # CSS grid areas over zone ids
     "steps": ["..."], "inputs": ["..."], "outputs": ["..."], "agent": ["..."],
     "links": {"from": ["<title>"], "to": ["<title>"]},
     "pictures": [{"file": "video-frames.webp", "kind": "mockup" | "screen", "caption": "...",
                   "works": "<what of the drawn already works>"}]}   # optional, the best one first

A picture lies in ``web/stubs/`` with a small copy under the same name in ``web/stubs/small/``;
``tools/stub_picture.py`` makes both from an original of any size. ``mockup`` is a drawing of what the tool
may look like, ``screen`` is a snapshot of something that works today; the Studio says which one it is.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = "bb.stubs/1"
BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "stubs.json"
STUB_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
ZONE_ID = re.compile(r"^[a-z][a-z0-9]{0,15}$")
CARD = re.compile(r"^[A-Z]{1,4}(?:[-.]\d{1,3}[a-z]?){0,2}$")  # V-66, ST-01, P.6, C.6b, BB-51.2, FD
KINDS = ("tool", "feature")
PLACES = ("tools", "project-tab", "project-tools", "wizard", "machine")
# What a zone of the mock-up shows; the Studio draws each kind its own way.
ZONE_KINDS = ("cards", "chart", "code", "compare", "curves", "drop", "form", "graph", "grid", "image", "list",
              "log", "map", "prompt", "sliders", "table", "timeline", "toggles", "tree", "viewport", "wave")
PICTURES = Path(__file__).resolve().parents[1] / "web" / "stubs"  # the Studio serves it as /static/stubs/
PICTURE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}\.webp$")
PICTURE_KINDS = ("mockup", "screen")
PICTURE_WIDTH, SMALL_WIDTH = 1600, 480
PICTURE_BYTES, SMALL_BYTES, PICTURES_BYTES = 125_000, 25_000, 12_000_000  # one, its small copy, all of them together
_TEXT = ("title", "about", "exists", "source")
_LISTS = ("steps", "inputs", "outputs", "agent")
_FIELDS = {"id", "kind", "group", "places", "tab", "cards", "zones", "layout", "links", "pictures", *_TEXT, *_LISTS}


def _texts(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)


def _layout_problems(where: str, layout: Any, zone_ids: List[str]) -> List[str]:
    """Rows of equal width over zone ids, every zone used, each zone a rectangle (a CSS grid rule)."""
    if not _texts(layout):
        return [f"{where}: layout is a list of rows"]
    rows = [row.split() for row in layout]
    if len({len(r) for r in rows}) != 1:
        return [f"{where}: layout rows differ in width"]
    problems = [f"{where}: layout names an unknown zone {name}"
                for name in sorted({n for r in rows for n in r} - set(zone_ids))]
    for zone in zone_ids:
        cells = [(y, x) for y, r in enumerate(rows) for x, n in enumerate(r) if n == zone]
        if not cells:
            problems.append(f"{where}: zone {zone} is not on the layout")
            continue
        ys, xs = [c[0] for c in cells], [c[1] for c in cells]
        box = (max(ys) - min(ys) + 1) * (max(xs) - min(xs) + 1)
        if box != len(cells):
            problems.append(f"{where}: zone {zone} is not a rectangle on the layout")
    return problems


def _picture_shape(where: str, pictures: Any) -> List[str]:
    if not isinstance(pictures, list) or not pictures:
        return [f"{where}: pictures is a list; leave the field out when there are none"]
    found = []
    for picture in pictures:
        if (not isinstance(picture, dict) or not {"file", "kind", "caption"} <= set(picture) <= {"file", "kind", "caption", "works"}
                or not all(isinstance(v, str) and v.strip() for v in picture.values())):
            found.append(f"{where}: a picture is {{file, kind, caption}}, with works when a part of it already works")
            continue
        if not PICTURE.fullmatch(picture["file"]):
            found.append(f"{where}: a picture is named like {where}.webp, not {picture['file']}")
        if picture["kind"] not in PICTURE_KINDS:
            found.append(f"{where}: a picture is one of {', '.join(PICTURE_KINDS)}")
    return found


def webp_size(data: bytes) -> Optional[Tuple[int, int]]:
    """Width and height from the head of a WebP file; None when it is not one or a part of it is missing."""
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP" or len(data) < 8 + int.from_bytes(data[4:8], "little"):
        return None
    chunk = data[12:16]
    if chunk == b"VP8X":
        return 1 + int.from_bytes(data[24:27], "little"), 1 + int.from_bytes(data[27:30], "little")
    if chunk == b"VP8L":
        bits = int.from_bytes(data[21:25], "little")
        return 1 + (bits & 0x3FFF), 1 + (bits >> 14 & 0x3FFF)
    if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
        return int.from_bytes(data[26:28], "little") & 0x3FFF, int.from_bytes(data[28:30], "little") & 0x3FFF
    return None


def picture_problems(data: Dict[str, Any], folder: Optional[Path] = None) -> List[str]:
    """What is wrong with the files of the pictures: a missing or a heavy one, one nobody shows, too much in all.

    The Studio opens without it: a lost picture must not take the whole list away. The tests and the tool that
    adds a picture ask."""
    folder = Path(folder) if folder is not None else PICTURES
    named = [p["file"] for s in data["stubs"] for p in s.get("pictures", [])]
    found = [f"{name}: two cards show the same picture" for name in sorted({n for n in named if named.count(n) > 1})]
    total = 0
    for name in sorted(set(named)):
        for path, width, limit in ((folder / name, PICTURE_WIDTH, PICTURE_BYTES), (folder / "small" / name, SMALL_WIDTH, SMALL_BYTES)):
            place = path.relative_to(folder).as_posix()
            if not path.is_file():
                found.append(f"{place}: no such file")
                continue
            raw = path.read_bytes()
            size = webp_size(raw)
            total += len(raw)
            if size is None:
                found.append(f"{place}: not a WebP picture")
            elif size[0] > width:
                found.append(f"{place}: {size[0]} px wide, at most {width}")
            if len(raw) > limit:
                found.append(f"{place}: {len(raw) / 1000:.1f} KB, at most {limit // 1000}")
    lying = {p.name for p in folder.glob("*.*")} | {p.name for p in folder.glob("small/*.*")}
    found += [f"{name}: no card shows it" for name in sorted(lying - set(named))]
    if total > PICTURES_BYTES:
        found.append(f"pictures take {total / 1e6:.1f} MB, at most {PICTURES_BYTES // 1_000_000}")
    return found


def problems(data: Any) -> List[str]:
    """Everything wrong with a stubs catalog; empty when it is fine."""
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return [f"stubs: schema is {SCHEMA}"]
    groups = data.get("groups")
    if not isinstance(groups, list) or not _texts(groups) or len(set(groups)) != len(groups):
        return ["stubs: groups is a list of distinct titles"]
    stubs = data.get("stubs")
    if not isinstance(stubs, list):
        return ["stubs: stubs is a list"]
    found: List[str] = []
    seen = set()
    for index, stub in enumerate(stubs):
        where = f"stubs[{index}]"
        if not isinstance(stub, dict):
            found.append(f"{where}: an object")
            continue
        ident = stub.get("id")
        if not isinstance(ident, str) or not STUB_ID.match(ident):
            found.append(f"{where}: id is a short lower-case slug")
        else:
            where = ident
            if ident in seen:
                found.append(f"{where}: id repeats")
            seen.add(ident)
        extra = set(stub) - _FIELDS
        if extra:
            found.append(f"{where}: unknown fields {', '.join(sorted(extra))}")
        found += [f"{where}: {field} is text" for field in _TEXT
                  if not isinstance(stub.get(field), str) or not stub[field].strip()]
        found += [f"{where}: {field} is a list of texts" for field in _LISTS
                  if not _texts(stub.get(field)) or not stub[field]]
        if stub.get("kind") not in KINDS:
            found.append(f"{where}: kind is one of {', '.join(KINDS)}")
        if stub.get("group") not in (groups or []):
            found.append(f"{where}: group is one of the catalog groups")
        places = stub.get("places")
        if not _texts(places) or not places or set(places) - set(PLACES):
            found.append(f"{where}: places are some of {', '.join(PLACES)}")
        elif "project-tab" in places and not (isinstance(stub.get("tab"), str) and stub["tab"].strip()):
            found.append(f"{where}: a project tab needs its tab title")
        cards = stub.get("cards")
        if not _texts(cards) or not cards or not all(CARD.match(c) for c in cards):
            found.append(f"{where}: cards name the queue cards that will build it")
        if "pictures" in stub:
            found += _picture_shape(where, stub["pictures"])
        zones = stub.get("zones")
        if not isinstance(zones, list) or not zones:
            found.append(f"{where}: zones is a list")
            continue
        zone_ids: List[str] = []
        for zone in zones:
            if (not isinstance(zone, dict) or set(zone) - {"id", "kind", "label", "note"}
                    or not isinstance(zone.get("id"), str) or not ZONE_ID.match(zone["id"])
                    or zone.get("kind") not in ZONE_KINDS
                    or not all(isinstance(zone.get(k), str) and zone[k].strip() for k in ("label", "note"))):
                found.append(f"{where}: a zone is {{id, kind, label, note}} with a known kind")
                continue
            if zone["id"] in zone_ids:
                found.append(f"{where}: zone {zone['id']} repeats")
            zone_ids.append(zone["id"])
        found += _layout_problems(where, stub.get("layout"), zone_ids)
        links = stub.get("links")
        if (not isinstance(links, dict) or set(links) != {"from", "to"}
                or not all(isinstance(links[k], list) and all(isinstance(v, str) and v.strip() for v in links[k])
                           for k in ("from", "to"))):
            found.append(f"{where}: links is {{from: [...], to: [...]}}")
    return found


def load(path: Optional[Path] = None) -> Dict[str, Any]:
    """The stubs catalog; a broken one is refused whole, with every problem named."""
    source = Path(path) if path is not None else BUILTIN
    try:
        data = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"stubs: cannot read {source.name}: {exc}") from exc
    found = problems(data)
    if found:
        raise ValueError("; ".join(found))
    return data


def listing(place: Optional[str] = None, path: Optional[Path] = None) -> Dict[str, Any]:
    """Groups and stubs, optionally only those shown at one place of the Studio."""
    if place is not None and place not in PLACES:
        raise ValueError(f"place is one of {', '.join(PLACES)}")
    data = load(path)
    stubs = [s for s in data["stubs"] if place is None or place in s["places"]]
    return {"schema": SCHEMA, "about": data.get("about", ""), "groups": data["groups"], "stubs": stubs}
