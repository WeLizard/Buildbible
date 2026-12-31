"""What a thing is assembled of and what of it is there: the kit of a dossier.

The list of parts is data (``catalog/kits.json``, a project's own in ``packages/kits.json`` of its companion). Whether a part
is there is never typed in by anybody: it is read from the files the card names, the version of the thing's package that is in
use, the inside of its model and the steps the thing has passed. A part that only a step answers for says so: the step was
accepted, and the card names no file of it.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from ...onboarding import changes as ch
from ...onboarding import conveyor, file_names, packages, viewer_files
from ...onboarding.inspect_gltf import image_size, inspect_gltf

SCHEMA = "buildbible.kits/1"
BUILTIN = Path(__file__).resolve().parents[4] / "catalog" / "kits.json"
OWN = "packages/kits.json"
WEARABLE = "wearable"               # not a kind of things: a row of a card's table that has files of its own
SHEET = "sheet."                    # …nor is this: «sheet.character» is what an artist draws of a character
INSIDE = (".glb", ".gltf")          # a model whose inside is read here
FIELD_ROLES = {"concept": "concept", "clips": "clip", "audio": "sound"}   # a field of the card → the role of its files
APART = ("collider", "mesh.high", "mesh.lod*")   # models beside the thing itself: what they carry is not the thing's
VARIANTS = ("mesh.high", "mesh.lod*")            # …and of these a name tells only beside another model of the thing
UNLISTED = "Нет в карточке"                      # what was handed in for a thing the card has no row for: it is not to be lost


class KitError(ValueError):
    """A list of kits that cannot be used; the text is for the person who wrote it."""


# ---------- the lists ----------

def problems(data: Any) -> List[str]:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("kits"), list):
        return [f"нужен документ {SCHEMA} со списком kits"]
    named = data.get("names", {})
    out = [] if isinstance(named, dict) and all(isinstance(v, str) and v.strip() for v in named.values()) else ["names — слова: вид вещи и как называется полка"]
    taken: set = set()
    for kit in data["kits"]:
        if not isinstance(kit, dict) or set(kit) != {"for", "parts"} or not isinstance(kit["parts"], list) or not kit["parts"] \
                or not isinstance(kit["for"], list) or not kit["for"] or not all(isinstance(k, str) and k for k in kit["for"]):
            out.append("у комплекта два поля: for — виды вещей, parts — части")
            continue
        out += [f"вид {k} назван дважды" for k in kit["for"] if k in taken]
        taken.update(kit["for"])
        seen = set()
        for part in kit["parts"]:
            ident = part.get("id") if isinstance(part, dict) else None
            if not isinstance(ident, str) or not ident or ident in seen:
                out.append(f"{kit['for'][0]}: id части пустой или повторён: {ident!r}")
                continue
            seen.add(ident)
            where = f"{kit['for'][0]}.{ident}"
            if set(part) - {"id", "group", "title", "roles", "step", "must", "inside", "say"}:
                out.append(f"{where}: незнакомые поля")
            if any(not isinstance(part.get(k), str) or not part[k].strip() for k in ("group", "title")):
                out.append(f"{where}: нужны group и title")
            if not isinstance(part.get("roles", []), list) or not all(isinstance(r, str) and r for r in part.get("roles", [])) \
                    or not all(isinstance(part.get(k, ""), str) for k in ("step", "say")) or not all(isinstance(part.get(k, False), bool) for k in ("must", "inside")):
                out.append(f"{where}: roles — список ролей, step — шаг, say — что нарисовать, must и inside — да или нет")
            if not part.get("roles") and not part.get("step"):
                out.append(f"{where}: нечем проверить — нужны roles или step")
    return out


def _document(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise KitError(f"{path.name}: {exc}") from exc
    bad = problems(data)
    if bad:
        raise KitError(f"{path.name}: {'; '.join(bad)}")
    return {"names": data.get("names", {}), "parts": {kind: kit["parts"] for kit in data["kits"] for kind in kit["for"]}}


@lru_cache(maxsize=1)
def _builtin() -> Dict[str, Any]:
    return _document(BUILTIN)


def known(companion: Path) -> Dict[str, Any]:
    """``parts``: the kit of every kind that has one; ``names``: what a shelf of a kind is called, in the order of the shelves.
    The project's own lists stand instead of ours."""
    own, ours = Path(companion) / OWN, _builtin()
    theirs = _document(own) if own.is_file() else {"names": {}, "parts": {}}
    return {"names": {**ours["names"], **theirs["names"]}, "parts": {**ours["parts"], **theirs["parts"]}}


# ---------- what is there ----------

def roles_of(field: str, path: str, kind: str, named: Optional[str], drawn: bool = True) -> List[str]:
    """What a file of the card is for the kit. ``field`` is the field that names it, ``named`` — what its own name says (``file_names``),
    ``drawn`` — an artist draws a sheet of such things: a fabric is a piece of the sheet of a character, not of a material."""
    if named == "rig" and Path(path).suffix.lower() in INSIDE:
        named = None   # whether it has bones is seen inside
    if field == "model":
        if kind != "model":
            return []
        return [named] if named and _fits(APART, named) else ["mesh", "rig"] if named == "rig" else ["mesh"]
    if field in ("views", "concept") and kind == "image" and named and named.startswith(SHEET) and drawn:
        return [named]
    if field == "views":
        return [f"view.{v}" for v in file_names.views_named(Path(path).stem)] if kind == "image" else []
    if field == "textures":
        return [named] if named and named.startswith("maps.") else []
    if field == "take":
        return [named] if named else []
    if field == "concept" and kind != "image":
        return []
    return [FIELD_ROLES[field]] if field in FIELD_ROLES else []


_inside: Dict[str, Tuple[Tuple[int, int], Optional[List[str]]]] = {}


def inside(path: Path) -> Optional[List[str]]:
    """What a model carries in itself: a body, a skeleton, shapes of a face, movements, maps; None when the file cannot be read."""
    try:
        about = path.stat()
        mark, held = (about.st_mtime_ns, about.st_size), _inside.get(str(path))
        if held and held[0] == mark:
            return held[1]
    except OSError:
        return None
    out: Optional[List[str]] = None
    try:
        got = inspect_gltf(path)
        out = [role for role, there in (("mesh", got["triangles"]), ("rig", got["bones"]), ("shapes", got["morph_targets"]), ("clip", got["animation_count"])) if there]
        out += [f"maps.{name}" for name in got["maps"]]
    except OSError:
        return None   # it may be being written at this very moment: the next look asks again
    except ValueError:
        pass
    if len(_inside) > 4000:
        _inside.clear()
    _inside[str(path)] = (mark, out)
    return out


def _pixels(path: Optional[Path]) -> Optional[List[int]]:
    """Width and height of a picture, from its first bytes."""
    try:
        with path.open("rb") as file:  # type: ignore[union-attr]
            _, width, height = image_size(file.read(1 << 18))
    except (OSError, AttributeError, ValueError):
        return None
    return [width, height] if width and height else None


class Kits:
    """The lists, the steps and the roles of one project, read once for as many things as a shelf holds."""

    def __init__(self, companion: Path) -> None:
        self.companion = Path(companion)
        self.about, self.table = known(self.companion), packages.roles(self.companion)
        self.trails: Dict[str, Tuple[List[str], List[str]]] = {}   # a handed-in file → where it lay in every version, and what stood in its place before
        spec = conveyor.active_spec(self.companion) or {"kinds": []}
        self.steps = {k["id"]: {s["id"] for s in k["steps"]} for k in spec["kinds"]}
        try:
            self.product: Optional[Path] = ch.source_path(self.companion, "product").resolve()
        except (OSError, KeyError, ValueError):
            self.product = None

    def _place(self, path: str) -> Optional[Path]:
        held = path.startswith(conveyor.COMPANION)
        root = self.companion if held else self.product
        try:
            return viewer_files.resolve(root, path.removeprefix(conveyor.COMPANION), "file") if root else None
        except (ValueError, OSError):
            return None

    def _written(self, path: str) -> int:
        place = self._place(path)
        try:
            return int(place.stat().st_mtime * 1000) if place else 0
        except OSError:
            return 0

    def _held(self, thing_id: str, number: int) -> List[Dict[str, Any]]:
        """The files of a version of the package, with their places."""
        try:
            files = packages.manifest(self.companion, thing_id, number)["files"]
        except conveyor.ConveyorError:
            return []
        return [{**f, "path": packages.place(self.companion, thing_id, number, f["file"])} for f in files]

    def _handed(self, thing: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """The files handed in for the thing that count, each once: those of the accepted version, then what waits for the owner; never
        what he has sent back or what was replaced since. ``replaced``: another file waits to take its place. A file lies in every
        version it was carried on into: it is told by the first of them that is still there, ``trails`` keep the others."""
        if not thing:
            return []
        accepted = (thing.get("package") or {}).get("version")
        waits = dict.fromkeys(take["package"] for take in map(conveyor.waits, thing["steps"]) if take and take.get("package"))
        held = self._held(thing["id"], accepted) if accepted else []
        new = [f for n in waits if n != accepted for f in self._held(thing["id"], n) if f.get("since") == n]
        lay: Dict[Tuple[str, str], List[Tuple[Any, str]]] = {}   # the place in the package → the files that ever stood there
        for number in packages.numbers(self.companion, thing["id"]) if held or new else ():
            for f in self._held(thing["id"], number):
                lay.setdefault((f["role"], f.get("label") or ""), []).append((f.get("sha256"), f["path"]))
        comes = {(f["role"], f.get("label") or ""): f.get("sha256") for f in new}
        out, seen = [], set()
        for f, waits_for_him in [*((f, False) for f in held), *((f, True) for f in new)]:
            at, sha = (f["role"], f.get("label") or ""), f.get("sha256")
            if (at, sha) in seen:
                continue
            seen.add((at, sha))
            same, before = [p for s, p in lay.get(at, []) if s == sha], [p for s, p in lay.get(at, []) if s != sha]
            path = next((p for p in same if self._place(p)), f["path"])
            self.trails[path] = (same, before)
            out.append({"path": path, "kind": viewer_files.kind_of(f["file"]), "role": f["role"], "label": f.get("label") or "",
                        "replaced": not waits_for_him and comes.get(at, sha) != sha})
        return out

    def files(self, card: Mapping[str, Any], thing: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Every file that speaks for the kit: ``{path, kind, roles, steps, inside, time}``; ``inside`` is None for a file that was not read,
        ``time`` is when it was written, in milliseconds; ``replaced``: it is the accepted one and another waits to take its place."""
        given = {m["path"]: m for m in card["media"] if m.get("kept")}   # what was handed in as a file of the package is told by the package
        media = [m for m in card["media"] if m["path"] not in given]
        own, drawn = {w for name in (card["name"], Path(card.get("source") or "").parent.name) for w in file_names.words(name)}, f"{SHEET}{card['kind']}" in self.about["parts"]
        named = file_names.roles_named({m["path"]: (m["path"], m["kind"]) for m in media}, textures={m["path"] for m in media if m["role"] == "textures"}, own=own)
        out = [{"path": m["path"], "kind": m["kind"], "roles": roles_of(m["role"], m["path"], m["kind"], named[m["path"]], drawn),
                "steps": list(m.get("steps", [])), "time": m.get("time") or 0} for m in media]
        models = [f for m, f in zip(media, out) if m["role"] == "model" and f["roles"]]
        if models and all(_fits(VARIANTS, r) for f in models for r in f["roles"]):   # «tree_high.glb» alone is the tree
            for f in models:
                f["roles"] = ["mesh"]
        for f in self._handed(thing):
            if f["role"].startswith(file_names.WORN):
                continue   # a cap is no model of its owner
            steps = [s for p in self.trails[f["path"]][0] if p in given for s in given[p].get("steps", [])]
            out.append({"path": f["path"], "kind": f["kind"], "roles": [f["role"]], "steps": list(dict.fromkeys(steps)), "time": self._written(f["path"]), "replaced": f["replaced"]})
        for f in out:
            # a model of the thing itself: named so, or handed in without a word of what it is
            own = any(r in ("mesh", "rig", "clip") for r in f["roles"]) or not f["roles"] and f["steps"]
            reads = own and f["kind"] == "model" and Path(f["path"]).suffix.lower() in INSIDE and not any(_fits(APART, r) for r in f["roles"])
            place = self._place(f["path"]) if reads else None
            f["inside"] = inside(place) if place else None
        return out

    def of(self, card: Mapping[str, Any], thing: Optional[Mapping[str, Any]], near: bool = False) -> Optional[Dict[str, Any]]:
        """``{parts: [{id, group, title, must, step, roles, state, files}], done, total, missing}``; None for a kind without a kit.

        ``state``: ``file`` — there is one; ``step`` — its step is passed and no file is named; ``skip`` — the owner said the step
        is not needed; ``none``. ``done`` and ``total`` count the parts a kit cannot do without. ``files``: ``{path, kind, role, inside, time}``,
        the newest first, those that are only inside a model last; ``near`` — the page of one thing: its maps with their size in ``px`` and,
        for a map of normals of the DirectX kind, ``down``: its green looks down."""
        wanted = self.about["parts"].get(card["kind"])
        if not wanted:
            return None
        return self._count(wanted, self.files(card, thing), {s["id"]: s["state"] for s in (thing or {}).get("steps", [])}, self.steps.get(card["kind"], set()), near)

    def sheet(self, card: Mapping[str, Any], thing: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        """The pictures an artist draws of the thing, counted as ``of`` counts its parts, each with ``say`` — what it is to show;
        None for a kind nobody draws a sheet of. Of a picture drawn anew the new one is there, though it still waits for the owner."""
        wanted = self.about["parts"].get(f"{SHEET}{card['kind']}")
        return self._count(wanted, [f for f in self.files(card, thing) if not f.get("replaced")], {}, set(), False) if wanted else None

    def worn(self, card: Mapping[str, Any], thing: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """The rows of the card's tables that have files of their own — what the character puts on: ``{field, title, rows: [{name, about, kit}]}``.
        The files are those of the project the description names and those handed in for the row by its name; what was handed in for a name
        no row has stands apart (``UNLISTED``)."""
        wanted, out = self.about["parts"].get(WEARABLE), []
        if not wanted:
            return out
        fields = [f for g in card["groups"] for f in g["fields"] if f.get("row_files") is not None and f["value"]]
        held: Dict[str, List[Dict[str, Any]]] = {}
        for f in self._handed(thing):
            if f["role"].startswith(file_names.WORN):
                held.setdefault(f["label"], []).append(
                    {"path": f["path"], "kind": f["kind"], "roles": [file_names.role_by_itself(f["role"])], "time": self._written(f["path"]), "steps": [], "inside": None})
        rest = dict(held)
        for field in fields:
            rows = []
            for line, files in zip(field["value"], field["row_files"]):
                said = row_words(field, line)
                kinds, name = {p: viewer_files.kind_of(p) for p in files}, file_names.said(said[0])
                named = file_names.roles_named({p: (p, kinds[p]) for p in files}, textures=files)
                mine = [{"path": p, "kind": kinds[p], "roles": [file_names.role_by_itself(file_names.role_worn(kinds[p], named[p]) or "")], "time": self._written(p),
                         "steps": [], "inside": None} for p in files]
                rest.pop(name, None)
                rows.append({"name": name, "about": " ".join(said[1:]), "kit": self._count(wanted, mine + held.get(name, []), {}, set(), True)})
            out.append({"field": field["id"], "title": field["title"], "rows": rows})
        if rest:
            out.append({"field": "", "title": UNLISTED, "rows": [{"name": name, "about": "", "kit": self._count(wanted, files, {}, set(), True)} for name, files in sorted(rest.items())]})
        return out

    def _count(self, wanted: List[Dict[str, Any]], files: List[Dict[str, Any]], passed: Mapping[str, str], has: Iterable[str], near: bool) -> Dict[str, Any]:
        parts = []
        for part in wanted:
            roles, step = part.get("roles", []), part.get("step")
            if not roles and step not in has:
                continue   # this kind of project makes the thing without such a step
            # What was handed in on the step of the part is the part, if it is a file of its kind; a map is told by its name alone.
            kinds = {k for r in roles if not r.startswith("maps.") for k in (packages.role_of(self.table, r) or {}).get("files", [])}
            found = []
            for f in files:
                role = next((r for r in f["roles"] if _fits(roles, r)), None)
                named = role is not None
                # A body inside tells only of a file nobody has named: in a movement it is there for the sake of the bones.
                held = any(_fits(roles, r) for r in f["inside"] or [] if r != "mesh" or not f["roles"])
                # …and what must be inside is not there when the model was read and has none of it, whatever step it was handed in on.
                handed = bool(step) and step in f["steps"] and f["kind"] in kinds and (held or f["inside"] is None or not part.get("inside"))
                if named or held or handed:
                    found.append({"path": f["path"], "kind": f["kind"], "role": role, "inside": not named and not handed, "time": f["time"]})
            found.sort(key=lambda f: (f["inside"], -f["time"]))
            for f in found if near else []:
                if f["kind"] == "image" and str(f["role"]).startswith("maps."):
                    f["px"] = _pixels(self._place(f["path"]))
                    if f["role"] == "maps.normal" and file_names.map_named(Path(f["path"]).stem).down:
                        f["down"] = True
            stands = passed.get(step)
            state = "file" if found else "skip" if stands == "skip" else "step" if stands in conveyor.PASSED else "none"
            parts.append({**{k: part.get(k) for k in ("id", "group", "title")}, "must": bool(part.get("must")), "step": step if step in has else None,
                          "roles": roles, "state": state, "files": found, **({"say": part["say"]} if part.get("say") else {})})
        needed = [p for p in parts if p["must"]]
        return {"parts": parts, "done": sum(1 for p in needed if p["state"] != "none"), "total": len(needed),
                "missing": [p["title"] for p in needed if p["state"] == "none"]}


def row_words(field: Mapping[str, Any], line: Mapping[str, Any]) -> List[str]:
    """What a row of a card's table says, its name first: the columns that are shown, else whatever it has but its id."""
    return [str(line[c["id"]]) for c in field.get("columns") or [] if line.get(c["id"])] or [str(v) for k, v in line.items() if k != "id"] or [str(v) for v in line.values()]


def _fits(wanted: Iterable[str], role: str) -> bool:
    return any(role == w or w.endswith("*") and role.startswith(w[:-1]) for w in wanted)
