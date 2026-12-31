"""What a file is by the words of its name: a map of a material, a side of a thing, a drawing, a part of its model.

Files come named in a few habitual ways (``wall_BaseColor.png``, ``roof_01_normal.png``, ``Chest_N``, ``hero_front.png``,
``barrel_LOD1.glb``), so nobody has to say it for every file by hand. A name is never bent to fit: a file whose words say
nothing stays without a guess, and what a person has said goes before any name.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any, Collection, Dict, List, Mapping, NamedTuple, Optional, Tuple

# ---------- the maps of a material ----------

ROLES = ("basecolor", "normal", "roughness", "ao", "metallic", "height", "emissive", "orm", "packed", "mask")
# orm: shading, roughness and metal in the three channels; packed: several maps in an order of its own, shown and not read; mask: not of the material itself

_JOINED = (("base_colour", "basecolor"), ("base_color", "basecolor"), ("ambient_occlusion", "ao"), ("open_gl", "opengl"),
           ("direct_x", "directx"), ("s_rgb", "srgb"))
# These words name a map wherever they stand in a name.
_SURE = {"basecolor": "basecolor", "albedo": "basecolor", "diffuse": "basecolor", "normal": "normal", "normals": "normal", "nrm": "normal",
         "roughness": "roughness", "ao": "ao", "occlusion": "ao", "metallic": "metallic", "metalness": "metallic", "height": "height",
         "displacement": "height", "bump": "height", "emissive": "emissive", "emission": "emissive", "orm": "orm", "rma": "packed"}
# These are ordinary words too («rusty metal», «book cover c»): a map only at the end of a name and only beside its other maps.
_MAYBE = {"color": "basecolor", "colour": "basecolor", "col": "basecolor", "alb": "basecolor", "diff": "basecolor", "bc": "basecolor",
          "c": "basecolor", "nor": "normal", "norm": "normal", "n": "normal", "rough": "roughness", "rgh": "roughness", "r": "roughness",
          "metal": "metallic", "mtl": "metallic", "m": "metallic", "ambient": "ao", "disp": "height", "h": "height", "glow": "emissive",
          "emit": "emissive", "e": "emissive", "mask": "mask"}
_NOISE = re.compile(r"^(?:v\d+[a-z]?|\d+k|\d{1,4}|\d+x\d+|srgb|linear|raw|opengl|gl|directx|dx|map|final)$")


def words(text: str) -> List[str]:
    value = re.sub(r"([a-zа-яё])([A-ZА-ЯЁ])", r"\1_\2", str(text or ""))
    value = re.sub(r"([A-Z]{2,})([A-Z][a-z])", r"\1_\2", value).lower()
    value = re.sub(r"[\W_]+", "_", value).strip("_")   # letters of any script: names that differ in them are different names
    for apart, one in _JOINED:
        value = re.sub(rf"(?:^|(?<=_)){apart}(?=_|$)", one, value)
    return [w for w in value.split("_") if w]


class Named(NamedTuple):
    role: Optional[str]  # one of ROLES, or None: the name does not say
    sure: bool           # the word names a map by itself; otherwise only its neighbours can prove it
    base: str            # the name without the word of the map: maps of one material share it
    down: bool           # a normal map of the DirectX kind: its green channel looks down


def map_named(stem: str) -> Named:
    parts = words(stem)
    at = next((i for i in range(len(parts) - 1, -1, -1) if parts[i] in _SURE), None)
    sure = at is not None
    if at is None:
        last = next((i for i in range(len(parts) - 1, 0, -1) if not _NOISE.match(parts[i])), None)
        at = last if last is not None and parts[last] in _MAYBE else None
    if at is None:
        return Named(None, False, "_".join(parts), False)
    role = _SURE[parts[at]] if sure else _MAYBE[parts[at]]
    several = {_SURE[w] for w in parts if w in _SURE} - {"basecolor"}
    packed = len(several) > 1
    if packed:
        role = "orm" if several <= {"ao", "roughness", "metallic", "orm"} else "packed"
    rest = [w for i, w in enumerate(parts) if i != at and not (packed and w in _SURE) and w not in ("opengl", "gl", "directx", "dx", "srgb", "linear", "raw", "map")]
    return Named(role, sure, "_".join(rest), role == "normal" and bool({"directx", "dx"} & set(parts)))


def together(stems: Mapping[Any, str]) -> Dict[Any, Tuple[Named, Dict[Optional[str], Any]]]:
    """Of every picture of one folder: what its name says and, by their maps, the pictures named alike up to the word of a map."""
    named = {key: map_named(stem) for key, stem in stems.items()}
    sets: Dict[str, Dict[Optional[str], Any]] = {}
    for key, n in named.items():
        sets.setdefault(n.base, {}).setdefault(n.role, key)
    return {key: (n, sets[n.base]) for key, n in named.items()}


def proven(near: Mapping[Optional[str], Any], known: Mapping[Any, Tuple[Named, Any]], textures: bool = False) -> bool:
    """Pictures named alike are maps of one material when a word of one of them says so. Letters prove it only as a colour beside
    a relief («Chest_C», «Chest_N»); «turn», «turn_r», «turn_e» are no maps. ``textures`` — the pictures lie where only textures
    do: there a colour is enough for any letter beside it."""
    return len(near) > 1 and (any(known[key][0].sure for key in near.values()) or "basecolor" in near and (textures or "normal" in near))


def materials(stems: Mapping[Any, str]) -> Dict[Any, Dict[str, Any]]:
    """Pictures of one folder that are surely one material: its colour and the other maps by their role."""
    out: Dict[Any, Dict[str, Any]] = {}
    known = together(stems)
    for _, near in known.values():
        color = near.get("basecolor", near.get(None))
        if color is not None and proven(near, known):
            out[color] = {role: key for role, key in near.items() if role and key != color}
    return out


# ---------- the sides of a thing ----------

VIEWS = {"front": "front", "anfas": "front", "фас": "front", "анфас": "front", "спереди": "front", "side": "side", "profile": "side",
         "профиль": "side", "сбоку": "side", "left": "left", "слева": "left", "right": "right", "справа": "right", "back": "back",
         "rear": "back", "спина": "back", "сзади": "back", "top": "top", "сверху": "top", "bottom": "bottom", "снизу": "bottom"}
SHEETS = {"turnaround", "turn", "orthos", "views", "разворот"}   # the three views in one picture
BETWEEN = re.compile(r"_(34|3_4|three_quarters?|threequarters?|quarter|полуоборот|вполоборота)_")   # a view between two sides is neither of them


def views_named(stem: str) -> Tuple[str, ...]:
    """The views a picture shows by its name: «back», «hero_front», «turnaround»; nothing for any other."""
    said = words(stem)
    found = [VIEWS[w] for w in said if w in VIEWS]
    if not found and [w for w in said if not _NOISE.match(w) and w != "sheet"][-1:] and [w for w in said if not _NOISE.match(w) and w != "sheet"][-1] in SHEETS:
        return ("front", "side", "back")   # «turn_r» is one frame of such a sheet, not the sheet
    return () if len(set(found)) != 1 or BETWEEN.search(f"_{'_'.join(said)}_") else (found[0],)


# ---------- the files of a thing ----------

MAP_PARTS = {"emissive": "emission"}   # the word of a file's name → the part of the role of a package
_SHEET = {"fabric": "fabric", "cloth": "fabric", "textile": "fabric", "ткань": "fabric", "ткани": "fabric",
          "detail": "detail", "details": "detail", "деталь": "detail", "детали": "detail"}   # pieces of an artist's sheet: the first word of a name or the last
_SHEET_NUMBERED = {"mat": "fabric", "det": "detail"}   # …so short a word only with a number: «mat_1», not «mat_preview»
_SHEET_FACE = {"face", "лицо"}                         # …and this one before the word of what is on it: «face_joy», not «clock_face»
_NOT_DRAWN = {"atlas", "preview", "thumb", "uv", "mask", "map", "sheet", "render"}   # a picture of a file, not of the thing
_DRAWN = {"concept", "концепт", "эскиз", "sketch"}
_BONED = {"rig", "rigged", "риг", "skeleton", "скелет", "skinned"}
_ROUGH = {"collider", "ucx", "коллайдер"}
_DENSE = {"highpoly", "hipoly", "sculpt", "скульпт"}
_LAST = {"collision": "collider", "high": "mesh.high"}   # ordinary words too («high chair»): said of the model only by the last word of its name


def sheet_named(stem: str, own: Collection[str] = ()) -> Optional[str]:
    """The part of an artist's sheet a picture is by its name: «sheet.detail» for «detail_buttons», «det_1»; None for any other. What
    the picture is stands last: «cloth_front» is a side of a cloth, «front_detail» — a detail. ``own`` — the words of the thing's own
    name: «cloth_hanger» of a hanger is not a piece of cloth."""
    said = words(stem)
    named = [w for w in said if not _NOISE.match(w)]
    if not named or named[-1] in VIEWS or named[-1] in SHEETS or set(named) & (_DRAWN | _NOT_DRAWN):
        return None
    if len(named) == 1 and len(said) == 2 and said[0] in _SHEET_NUMBERED:
        return f"sheet.{_SHEET_NUMBERED[said[0]]}"
    part = next((_SHEET[w] for w in (named[0], named[-1]) if w in _SHEET and w not in own), None)
    if not part and named[0] in _SHEET_FACE and len(said) > 1 and named[0] not in own and named[-1] not in _MAYBE:
        part = "face"
    return f"sheet.{part}" if part else None


def role_of_map(stem: str) -> Optional[str]:
    """The role of a package a picture has by its name: «maps.normal»; None for what is not a map of its own."""
    role = map_named(stem).role
    return f"maps.{MAP_PARTS.get(role, role)}" if role and role not in ("packed", "mask") else None


WORN = "worn."                 # the roles of a thing a character puts on: «worn.mesh», «worn.basecolor»


def said(name: Any) -> str:
    """The name of one of several as it is kept and compared: in one line and not too long."""
    return " ".join(str(name or "").split())[:60].rstrip()


def role_worn(kind: str, named: Optional[str]) -> Optional[str]:
    """What a file is for a thing that is put on, by the kind of the file and the role its name says."""
    if kind == "model":
        return f"{WORN}mesh"
    if kind != "image":
        return None
    return f"{WORN}{named[5:]}" if named and named.startswith("maps.") else f"{WORN}concept"


def role_by_itself(role: str) -> str:
    """The same role for the thing that is put on taken by itself: «worn.basecolor» → «maps.basecolor»."""
    part = role.removeprefix(WORN)
    return role if part == role else part if part in ("mesh", "concept") else f"maps.{part}"


def roles_named(files: Mapping[Any, Tuple[str, str]], textures: Collection[Any] = (), own: Collection[str] = ()) -> Dict[Any, Optional[str]]:
    """What each file handed in together is for the thing, by its name: ``{key: (name, kind)}`` → the id of a role or None.

    The letters that are maps only beside their neighbours («chest_n», «chest_r») are taken for maps when the neighbours prove it
    (``proven``); ``textures`` — the files known to be textures of something, ``own`` — the words of the name of the thing."""
    stems = {key: PurePosixPath(name).stem for key, (name, _) in files.items()}
    known = together({key: stems[key] for key, (_, kind) in files.items() if kind == "image"})
    out: Dict[Any, Optional[str]] = {}
    for key, (_, kind) in files.items():
        said, role = set(words(stems[key])), None
        if kind == "image":
            named, near = known[key]
            sides = views_named(stems[key])
            if named.role and (named.sure or proven(near, known, key in textures)):
                role = role_of_map(stems[key])
            elif sheet_named(stems[key], own):
                role = sheet_named(stems[key], own)
            elif len(sides) == 1:
                role = f"view.{sides[0]}"
            elif sides or said & _DRAWN:
                role = "concept"
        elif kind == "model":
            lod = next((w for w in said if re.fullmatch(r"lod[1-9]", w)), None)
            last = next((w for w in reversed(words(stems[key])) if not _NOISE.match(w)), "")
            role = f"mesh.{lod}" if lod else "collider" if said & _ROUGH else "mesh.high" if said & _DENSE else _LAST.get(last) or ("rig" if said & _BONED else None)
        out[key] = role
    return out
