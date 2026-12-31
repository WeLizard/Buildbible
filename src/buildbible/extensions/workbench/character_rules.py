"""What lies beside a character and belongs to it: the rules by which its corrective shapes and helper bones set themselves,
and the ways its clips carry it over the floor.

A game keeps such rules in files next to the model: ``correctives_<model>.json`` for the shapes, ``rig_laws_<rig>.json`` for
the bones no clip moves (one file for every model of the rig), ``rootmotion_<model>.json`` for the ways. The bench reads them
there. A copy of the character in the companion project is looked for beside its original. A clip made on it has no such
neighbour, so the rules are remembered by what the figure is made of — the names of its bones and shapes — and found again for
every file of the same figure.
"""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional

from ...core.exceptions import InvalidPathOrIdentifierError
from ...onboarding import jobs, viewer_files
from . import folders
from ...storage.safe_io import atomic_write_file_cas, safe_resolve_path

LIMIT = 4 << 20
_KINDS = {"table", "lin2", "product", "eq", "eqall"}
# what the laws of helper bones are made of: a list and what every row of it must name
_LAWS = {"segments": ("name", "A", "B", "P", "D", "a_rest"), "twist": ("bone", "segment", "f"), "inputs": ("name", "segment", "k"),
         "helpers": ("bone", "X", "Y", "pivot", "w"), "toes": ("bone", "src", "share"), "follow": ("bone", "src", "share")}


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


def _told(source: Path, read: Any, what: str) -> Dict[str, Any]:
    try:
        return read(json.loads(source.read_text(encoding="utf-8-sig")))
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


def rules_of(state_dir: Optional[Path], character: Path, *, exact: bool = False) -> Optional[Dict[str, Any]]:
    """The rules of a character: from the files beside it, or remembered for the same figure — each kind by itself, so a copy
    with the file of the bones alone does not lose the rules of the shapes. None: it has none. ``rules`` is there only when
    the figure has a file for its shapes: without one the shapes are read by their names.
    ``exact`` only reads ordinary neighboring files for an archived review revision."""
    character = Path(character)
    if not character.is_file():
        return None
    figure = None if exact else figure_of(character)
    kept = Path(state_dir) / "cache" / "face" / f"rules-{figure}.json" if state_dir is not None and figure else None
    source = beside(character, exact=exact)
    laws = _near(character, *(f"rig_laws_{stem}.json" for stem in _stems(character)), exact=exact)
    try:
        known = json.loads(kept.read_text(encoding="utf-8")) if kept else None
    except (OSError, ValueError):
        known = None
    if source is None and laws is None:
        return known
    files = {**((known or {}).get("files") or {}), **{kind: p.name for kind, p in (("rules", source), ("bones", laws)) if p}}
    found = {**(known or {}), **(_told(source, check, "Правила коррективов") if source else {}), **({"bones": _told(laws, check_laws, "Законы костей")} if laws else {}),
             "files": files, "file": ", ".join(files.values())}
    if kept is not None:
        kept.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_file_cas(kept, json.dumps(found, ensure_ascii=False, separators=(",", ":")))
    return found
