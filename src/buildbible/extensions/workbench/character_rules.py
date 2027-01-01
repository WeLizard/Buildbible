"""What lies beside a character and belongs to it: the rules by which its corrective shapes and helper bones set themselves,
how its joints bend, and the ways its clips carry it over the floor.

A game keeps such rules in files next to the model: ``correctives_<model>.json`` for the shapes, ``rig_laws_<rig>.json`` for
the bones no clip moves, ``joint_limits_<rig>.json`` for how far the joints go and ``rig_reference_<rig>.json`` for the rig
they follow (one file for every model of the rig), ``rootmotion_<model>.json`` for the ways. The bench reads them there. A model put on the
skeleton of another one carries inside how the joints of that one bend (``rig_seat.py``); a file beside it goes before. A copy of the character in the companion project is
looked for beside its original. A clip made on it has no such neighbour, so the rules are remembered by what the figure is
made of — the names of its bones and shapes — and found again for every file of the same figure.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ...core.exceptions import InvalidPathOrIdentifierError
from ...onboarding import jobs, viewer_files
from . import folders
from ...storage.safe_io import atomic_write_file_cas, safe_resolve_path

LIMIT = 4 << 20
_KINDS = {"table", "lin2", "product", "eq", "eqall"}
# what the laws of helper bones are made of: a list and what every row of it must name
_LAWS = {"segments": ("name", "A", "B", "P", "D", "a_rest"), "twist": ("bone", "segment", "f"), "inputs": ("name", "segment", "k"),
         "helpers": ("bone", "X", "Y", "pivot", "w"), "toes": ("bone", "src", "share"), "follow": ("bone", "src", "share")}
# the joints a model may tell of and the ways each of them goes, as the bench knows them (motion_studio/ui/bench/limits.mjs);
# ``max`` — every way of a joint aside at once
JOINTS = {"elbow": ("bend", "back"), "knee": ("bend", "back"), "wrist": ("palm", "back", "thumb", "little", "turn_in", "turn_out", "max"),
          "ankle": ("up", "lift", "down", "in", "out", "turn", "max"), "collar": ("any", "max"), "neck": ("forward", "back", "side", "turn", "max")}


def _json_of(glb: Path) -> Optional[Dict[str, Any]]:
    """The description inside a .glb, without its meshes."""
    try:
        with glb.open("rb") as f:
            head = f.read(20)
            if len(head) < 20 or head[:4] != b"glTF":
                return None
            return json.loads(f.read(struct.unpack("<I", head[12:16])[0]))
    except (OSError, ValueError):
        return None


def figure_of(character: Path) -> Optional[str]:
    """One key for all the files of one figure: the names of its bones and of the shapes of its meshes."""
    told = _json_of(character)
    if not told:
        return None
    nodes, bones, shapes = told.get("nodes") or [], set(), set()
    for skin in told.get("skins") or []:
        bones.update(nodes[i].get("name", "") for i in skin.get("joints") or [] if 0 <= i < len(nodes))
    for mesh in told.get("meshes") or []:
        shapes.update((mesh.get("extras") or {}).get("targetNames") or [])
    return hashlib.sha256(json.dumps([sorted(bones), sorted(shapes)]).encode()).hexdigest()[:32] if bones and shapes else None


def check(told: Any) -> Dict[str, Any]:
    """Rules as the bench needs them. Raises when the file is of another kind."""
    rows = told.get("rules") if isinstance(told, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("в файле правил нет списка rules")
    kept = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or row.get("kind") not in _KINDS:
            raise ValueError(f"правило {i}: нужны name и kind ({', '.join(sorted(_KINDS))})")
        kept.append({k: row[k] for k in ("name", "kind", "expr", "input", "inputs", "x", "y", "k", "on", "on1", "vmin", "vmax") if k in row})
    params = told.get("params")
    return {"rules": kept, "params": params if isinstance(params, dict) else {}}


def check_laws(told: Any) -> Dict[str, Any]:
    """The laws of helper bones as the bench needs them. Raises when the file is of another kind."""
    if not isinstance(told, dict) or not any(told.get(k) for k in ("twist", "helpers", "toes", "follow")):
        raise ValueError("в файле нет ни одного закона: twist, helpers, toes или follow")
    kept: Dict[str, Any] = {}
    for part, needs in _LAWS.items():
        rows = told.get(part) or []
        for i, row in enumerate(rows, 1):
            lacks = [k for k in needs if not isinstance(row, dict) or k not in row]
            if lacks:
                raise ValueError(f"{part}, строка {i}: нет {', '.join(lacks)}")
        kept[part] = [{k: row[k] for k in (*needs, "loc", "orient") if k in row} for row in rows]
    return kept


def check_limits(told: Any) -> Dict[str, Dict[str, float]]:
    """How far the joints of a model go, degrees from a straight joint: {joint: {way: degrees}}. Raises when the file is of another kind."""
    joints = told.get("joints") if isinstance(told, dict) else None
    if not isinstance(joints, dict) or not joints:
        raise ValueError("в файле пределов нет joints")
    kept: Dict[str, Dict[str, float]] = {}
    for joint, ways in joints.items():
        if joint not in JOINTS:
            raise ValueError(f"сустава {joint} нет; есть: {', '.join(JOINTS)}")
        if not isinstance(ways, dict) or not ways:
            raise ValueError(f"{joint}: нужны стороны и градусы, например {{\"{JOINTS[joint][0]}\": 90}}")
        for way, degrees in ways.items():
            if way not in JOINTS[joint]:
                raise ValueError(f"{joint}: стороны {way} нет; есть: {', '.join(JOINTS[joint])}")
            if isinstance(degrees, bool) or not isinstance(degrees, (int, float)) or not 0 <= degrees <= 180:
                raise ValueError(f"{joint}.{way}: нужны градусы от 0 до 180")
        kept[joint] = dict(ways)
    return kept


REFERENCE = "rig-reference/1"


def _numbers(told: Any, size: int) -> Optional[List[float]]:
    """A row of plain numbers of this length, or None."""
    good = isinstance(told, list) and len(told) == size and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in told)
    return [float(v) for v in told] if good else None


def check_reference(told: Any) -> Dict[str, Any]:
    """The rig a figure follows, as the bench needs it (motion_studio/ui/bench/reference.mjs): what its bones are, how long, round
    what they bend, where a hand and a foot have their zero and how an upper bone is turned round itself. Every part may be absent. Raises when the file is of another kind."""
    if not isinstance(told, dict) or told.get("format") != REFERENCE:
        raise ValueError(f"это не файл эталона: нужно \"format\": \"{REFERENCE}\"")
    parts = {part: told.get(part, {}) for part in ("bones", "lengths", "hinges", "zero", "rolls")}
    for part, rows in parts.items():
        if not isinstance(rows, dict):
            raise ValueError(f"{part}: нужен список \"имя\": значение")
        for slot, value in rows.items():
            if part == "bones" and not (isinstance(value, str) and value):
                raise ValueError(f"bones, {slot}: нужно имя кости")
            if part == "lengths" and not (_numbers([value], 1) and value > 0):
                raise ValueError(f"lengths, {slot}: нужна длина в метрах, больше нуля")
            if part in ("hinges", "zero") and (_numbers(value, 3) is None or part == "hinges" and not any(value)):
                raise ValueError(f"{part}, {slot}: нужны три числа, {'ось' if part == 'hinges' else 'поворот'}")
            if part == "rolls" and value != 0:
                points = [k for k in ("round", "to", "rest") if isinstance(value, dict) and k in value]
                if points not in (["round", "to"], ["round", "to", "rest"], ["rest"]) or not all(_numbers(value[k], 3) for k in points):
                    raise ValueError(f"rolls, {slot}: нужен 0 или две точки, round и to, по три числа; покой, от которого записан закон, — в rest")
                if "to" in points and slot not in parts["lengths"]:
                    raise ValueError(f"rolls, {slot}: точки заданы в метрах, поэтому назови длину этой кости в lengths")
    return {"title": str(told.get("title") or "").strip(), **{part: dict(rows) for part, rows in parts.items() if rows}}


# what a person has said the bones of a model are, when its names and its build have not told it or told it wrong
NAMED = Path("workbench") / "rigs"


def _named_file(state_dir: Optional[Path], character: Path) -> Optional[Path]:
    """Where it is kept: by the skeleton, its bones and what each of them hangs on, so a clip made on the model finds it too."""
    told = _json_of(character) if state_dir is not None else None
    nodes = (told or {}).get("nodes") or []
    joints = {i for skin in (told or {}).get("skins") or [] for i in skin.get("joints") or [] if 0 <= i < len(nodes)}
    if not joints:
        return None
    over = {child: i for i, node in enumerate(nodes) for child in node.get("children") or []}
    rows = sorted(f"{nodes[i].get('name', '')}<{nodes[over[i]].get('name', '') if over.get(i) in joints else ''}" for i in joints)
    return Path(state_dir) / NAMED / f"{hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:32]}.json"


def named_bones(state_dir: Optional[Path], character: Path) -> Dict[str, str]:
    """Name in the standard VRM → bone, as a person has said of this model; empty: he has named nothing."""
    kept = _named_file(state_dir, Path(character))
    try:
        return check_reference(json.loads(kept.read_text(encoding="utf-8"))).get("bones", {}) if kept and kept.is_file() else {}
    except (OSError, ValueError):
        return {}


def name_bones(state_dir: Optional[Path], character: Path, bones: Any) -> None:
    """Keep what a person calls the bones of this model; nothing named — forget it."""
    kept = _named_file(state_dir, Path(character))
    if kept is None:
        raise ValueError("Кости можно назвать только у модели .glb со скелетом")
    said = check_reference({"format": REFERENCE, "bones": bones or {}}).get("bones")
    if not said:
        kept.unlink(missing_ok=True)
        return
    kept.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_file_cas(kept, json.dumps({"format": REFERENCE, "bones": said}, ensure_ascii=False, indent=1))


def _with_named(found: Dict[str, Any], mine: Dict[str, str]) -> Dict[str, Any]:
    """The rig with the bones a person has named: his word goes before that of the file."""
    told = found.get("reference") or {"title": "ваши имена костей"}
    others = {slot: bone for slot, bone in told.get("bones", {}).items() if slot not in mine and bone not in mine.values()}
    return {"files": {}, "file": "", **found, "named": mine, "reference": {**told, "bones": {**others, **mine}}}


def homes(character: Path) -> List[Path]:
    """The folders the neighbours of this character may lie in: its own and, when the file is a copy taken into work, that of the original."""
    found = [character.parent]
    try:
        came = json.loads((character.parent / "meta.json").read_text(encoding="utf-8"))["origin"]["import"]
        root = folders.sources_of(jobs.current_companion()).get(came["source"])
        if root:
            found.append(safe_resolve_path(root, came["path"]).parent)
    except (OSError, ValueError, KeyError, TypeError, InvalidPathOrIdentifierError):
        pass
    return found


def _near(character: Path, *names: str, exact: bool = False) -> Optional[Path]:
    if exact:
        # A recorded revision can only attest to plain files beside its exact source.
        return next((p for name in names if (p := viewer_files.file_in(character.parent, name))
                     and p.stat().st_size <= LIMIT), None)
    return next((p for home in homes(character) for p in (home / n for n in names) if p.is_file() and p.stat().st_size <= LIMIT), None)


def _stems(character: Path) -> List[str]:
    """The name of a model and its beginnings, the longest first: one rig serves several models, «fox_red_v2» → «fox_red», «fox»."""
    words = character.stem.split("_")
    return ["_".join(words[:n]) for n in range(len(words), 0, -1)]


def beside(character: Path, *, exact: bool = False) -> Optional[Path]:
    """The file of rules next to a model, if there is one."""
    return _near(character, f"correctives_{character.stem}.json", f"{character.stem}.correctives.json", exact=exact)


def _told(source: Path, read: Any, what: str, said: Any = None) -> Dict[str, Any]:
    try:
        return read(json.loads(source.read_text(encoding="utf-8-sig")) if said is None else said)
    except ValueError as exc:
        raise ValueError(f"{what} {source.name} не прочитаны: {exc}") from exc


def ways_of(character: Path) -> Dict[str, Any]:
    """Where the clips of a character carry it, told apart from the clips: clip → {fps, forward, left, yaw}, metres and radians
    from where the clip begins. Empty: the clips carry it themselves or stand in place."""
    source = _near(Path(character), *(f"rootmotion_{stem}.json" for stem in _stems(Path(character))))
    if source is None:
        return {}
    told = _told(source, lambda v: v.get("clips") if isinstance(v, dict) else None, "Пути клипов")
    if not isinstance(told, dict):
        raise ValueError(f"Пути клипов {source.name} не прочитаны: нет clips")
    return {name: {k: way[k] for k in ("fps", "forward", "left", "yaw") if k in way} for name, way in told.items() if isinstance(way, dict) and way.get("fps") and way.get("forward")}


# the kinds of rules: how a file is read, how it is called, under which keys what it says is given
_READ = {"rules": (check, "Правила коррективов", None), "bones": (check_laws, "Законы костей", "bones"), "limits": (check_limits, "Пределы суставов", "limits"),
         "reference": (check_reference, "Эталон рига", "reference")}
_KEYS = {"rules": ("rules", "params"), "bones": ("bones",), "limits": ("limits",), "reference": ("reference",)}
_JOINTS = {"limits": "joint_limits", "reference": "rig_reference"}  # how the joints bend: the kind and the beginning of its file
CARRIED = "buildbible_rig"  # under this name in the extras of a .glb (motion_studio/ui/bench/seat.mjs)
_PLACES = 8  # a model lies in the game and as a copy in work: that many of its files of each of them are remembered


def _inside(character: Path) -> Dict[str, Any]:
    """What the model itself carries of its joints, by the kinds of ``_JOINTS``: written there when it was put on a standard."""
    told = (_json_of(character) or {}).get("asset") or {}
    for part in ("extras", CARRIED):
        told = told.get(part) if isinstance(told, dict) else None
    return {kind: told[kind] for kind in _JOINTS if told.get(kind)} if isinstance(told, dict) else {}


def _taken_back(kind: str, place: Optional[str]) -> bool:
    """Whether a model has taken back how its joints bend: the file it was last read from is gone and its folder is not. Then
    they bend as people's. The other kinds have nothing to go by instead, so they stay remembered."""
    return kind in _JOINTS and bool(place) and not Path(place).is_file() and Path(place).parent.is_dir()


def rules_of(state_dir: Optional[Path], character: Path, *, exact: bool = False, must: Sequence[str] = tuple(_READ)) -> Optional[Dict[str, Any]]:
    """The rules of a character: from the files beside it, or remembered for the same figure — each kind by itself, so a copy
    with the file of the bones alone does not lose the rules of the shapes; what is told of the joints and taken back is forgotten. None: it has
    none. ``rules`` is there only when the figure has a file for its shapes: without one the shapes are read by their names,
    ``limits`` and ``reference`` — only when it tells of its joints: without them they bend as people's. ``named`` — the bones a
    person has named himself; they are in ``reference`` too.
    ``exact`` only reads ordinary neighboring files for an archived review revision. ``must``: the kinds whose file
    stops it when it cannot be read; of another one ``troubles`` tells, and the rest is given."""
    character = Path(character)
    if not character.is_file():
        return None
    figure = None if exact else figure_of(character)
    kept = Path(state_dir) / "cache" / "face" / f"rules-{figure}.json" if state_dir is not None and figure else None
    near = {"rules": beside(character, exact=exact), "bones": _near(character, *(f"rig_laws_{stem}.json" for stem in _stems(character)), exact=exact),
            # a revision attests to the shapes and the bones only
            **{kind: None if exact else _near(character, *(f"{begins}_{stem}.json" for stem in _stems(character))) for kind, begins in _JOINTS.items()}}
    try:
        known = json.loads(kept.read_text(encoding="utf-8")) if kept else {}
    except (OSError, ValueError):
        known = {}
    found: Dict[str, Any] = {}
    files, troubles, inside = {}, [], {} if exact else _inside(character)
    # where it has been read how the joints of this figure bend, the last place first
    kept_places = known.get("places") if isinstance(known.get("places"), dict) else {}
    places = {kind: [p for p in kept_places.get(kind) or [] if isinstance(p, str)] for kind in _JOINTS}
    for kind, (read, title, key) in _READ.items():
        source = near[kind]
        own = source is None and kind in inside
        if source is None and not own:  # a clip of the figure has them from the file of its model
            source = next((Path(p) for p in places.get(kind, ()) if Path(p).is_file()), None)
        if source is not None or own:
            try:
                told = _told(character if own else source, read, title, **({"said": inside[kind]} if own else {}))
            except ValueError as exc:
                if kind in must:
                    raise
                troubles.append(str(exc))
                continue
            found.update({key: told} if key else told)
            files[kind] = (character if own else source).name
            if kind in places and not own:
                places[kind] = [str(source), *(p for p in places[kind] if p != str(source))][:_PLACES]
        elif not _taken_back(kind, next(iter(places.get(kind, ())), None)):
            found.update({k: known[k] for k in _KEYS[kind] if k in known})
            files.update({kind: known["files"][kind]} if kind in (known.get("files") or {}) else {})
    if found:
        found.update(files=files, file=", ".join(files.values()))
    if kept is not None and not troubles and (whole := {**found, "places": {k: v for k, v in places.items() if v}} if found else {}) != known:
        if found:
            kept.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_file_cas(kept, json.dumps(whole, ensure_ascii=False, separators=(",", ":")))
        else:
            kept.unlink(missing_ok=True)
    said = {} if exact else named_bones(state_dir, character)
    if said:
        found = _with_named(found, said)
    return {**found, **({"troubles": troubles} if troubles else {})} or None


def joints_of(state_dir: Optional[Path], character: Path) -> Dict[str, Any]:
    """How the joints of this model bend, as the programs of the bench are asked: ``limits`` — how far they go, ``reference`` — the rig
    they follow. None in the place of what it has not told: as people's. ``named`` — the bones a person has named himself, when he has."""
    told = rules_of(state_dir, character, must=tuple(_JOINTS)) or {}
    return {**{kind: told.get(kind) for kind in _JOINTS}, **({"named": told["named"]} if "named" in told else {})}
