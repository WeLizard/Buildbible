"""Explicit links from stored resource candidates to one project's thing and package role."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


def _dossier_thing(companion: Path, thing_id: str) -> Dict[str, Any]:
    from . import cards, dossier_resources

    book = cards._Book(Path(companion), fresh=True)
    node = book.require(thing_id)
    plan = dossier_resources.Catalog(book).plan(node)
    return {"id": thing_id, "kind": book.kind(node), "steps": plan["steps"], "package": None}


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    type: str = Field(pattern=r"^resource$")
    thing: str = Field(pattern=r"^(?:t-[0-9a-f]{8}|d-[0-9a-f]{24}|r-[0-9a-f]{32})$")
    resource_id: Optional[str] = Field(default=None, pattern=r"^r-[0-9a-f]{32}$")
    role: str = Field(min_length=1, max_length=80)
    base: Optional[int] = Field(default=None, ge=0, le=2_147_483_647)
    output: Optional[str] = Field(default=None, min_length=1, max_length=100)
    step: Optional[str] = Field(default=None, min_length=1, max_length=100)


def _validated(companion: Path, binding: Dict[str, Any], *, output: Optional[str] = None,
               check_base: bool = True, thing_data: Optional[Dict[str, Any]] = None,
               role_table: Optional[List[Dict[str, Any]]] = None,
               resolved_target: Optional[tuple[str, str]] = None) -> Dict[str, Any]:
    from . import conveyor, dossier_resources, packages

    ref = Binding.model_validate(binding)
    ref_thing, resource_id = resolved_target or dossier_resources.resolve_target(
        Path(companion), ref.resource_id or ref.thing)
    if ref.thing not in (ref_thing, resource_id) or ref.resource_id not in (None, resource_id):
        raise ValueError("Технический и канонический ID указывают на разные ресурсы")
    if thing_data is not None:
        thing = thing_data
    elif ref_thing.startswith("t-"):
        thing = conveyor.thing(Path(companion), ref_thing)
    else:
        thing = _dossier_thing(Path(companion), ref_thing)
    table = role_table if role_table is not None else packages.roles(Path(companion))
    role = packages.role_of(table, ref.role)
    if role is None:
        raise ValueError(f"Нет роли ресурса {ref.role}")
    current = (thing.get("package") or {}).get("version") or 0
    base = current if ref.base is None else ref.base
    if check_base and base != current:
        from .jobs import Conflict
        raise Conflict(f"Пакет вещи изменился: привязка видела {base}, сейчас {current}; обновите и решите снова")
    if output is not None and ref.output not in (None, output):
        raise ValueError("Привязка ресурса указывает на другой выход")
    clean = ref.model_dump(exclude_none=True)
    clean["thing"] = ref_thing
    clean["resource_id"] = resource_id
    clean["base"] = base
    if output is not None:
        clean["output"] = output
    return clean


def validate_binding(companion: Path, binding: Dict[str, Any], *, output: Optional[str] = None,
                     check_base: bool = True,
                     resolved_target: Optional[tuple[str, str]] = None) -> Dict[str, Any]:
    """Validate the project thing, role, approved package base, and optional output pin."""
    return _validated(Path(companion), binding, output=output, check_base=check_base,
                      resolved_target=resolved_target)


def bindings_for_thing(companion: Path, thing_id: str, roles_by_output: Dict[str, str], *,
                       resolved_target: Optional[tuple[str, str]] = None) -> Dict[str, Dict[str, Any]]:
    """Make default per-output links for a real project card and roles the operation declares."""
    from . import conveyor, dossier_resources, packages

    thing_id, resource_id = resolved_target or dossier_resources.resolve_target(Path(companion), thing_id)
    if thing_id.startswith("t-"):
        thing = conveyor.thing(Path(companion), thing_id)
    else:
        thing = _dossier_thing(Path(companion), thing_id)
    table = packages.roles(Path(companion))
    base = (thing.get("package") or {}).get("version") or 0
    result = {}
    steps = {step["id"] for step in thing["steps"]}
    for output, role_id in roles_by_output.items():
        role = packages.role_of(table, role_id)
        if not isinstance(output, str) or not role or not packages.applies_to(role, thing["kind"], steps):
            continue
        result[output] = {"type": "resource", "thing": thing_id, "resource_id": resource_id,
                          "role": role_id, "base": base, "output": output}
    return result


def thing_from_current_package_inputs(companion: Path, pinned: Dict[str, Dict[str, Any]]):
    """Return one current, accepted thing named by all exact package inputs, or None.

    Mixed origins, cards, versions, temporary packages, and old or unaccepted
    versions do not identify an automatic output target.
    """
    from . import conveyor, packages

    if not pinned or any(not isinstance(source, dict) or not source.get("package") for source in pinned.values()):
        return None
    identities = set()
    for source in pinned.values():
        package = source["package"]
        thing, sep, version = str(package).partition("@")
        if not sep or not conveyor.THING.fullmatch(thing) or not version.isdigit():
            return None
        identities.add((thing, int(version)))
    if len(identities) != 1:
        return None
    thing_id, number = next(iter(identities))
    try:
        view = packages.view(Path(companion), thing_id)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if view.get("current") != number or view.get("temporary") or view.get("missing"):
        return None
    version = next((item for item in view.get("versions", []) if item.get("version") == number), None)
    if not version or version.get("state") != "acc" or not version.get("kept") or version.get("temporary"):
        return None
    files = version.get("files", [])
    for source in pinned.values():
        if not any(file.get("file") == source.get("file") and file.get("sha256") == source.get("sha")
                   and file.get("role") == source.get("role") for file in files):
            return None
    return thing_id, number


def validate_media(companion: Path, name: str, binding: Dict[str, Any]) -> None:
    """Ensure the actual kept/imported file kind is accepted by the selected package role."""
    from . import packages, viewer_files

    role = packages.role_of(packages.roles(Path(companion)), binding["role"])
    kind = viewer_files.kind_of(name)
    if role is None or kind not in role.get("files", []):
        raise ValueError(f"Файл {name} не подходит роли ресурса {binding['role']}")


def candidates(companion: Path, *, things=None, derivatives=None) -> List[Dict[str, Any]]:
    """List current, published resource-bound assets without hashing or opening their payloads."""
    from . import conveyor, jobs, packages, viewer_files

    root = Path(companion).resolve()
    assets = root / "assets"
    if not assets.is_dir() or assets.resolve() != assets:
        return []
    if things is None:
        things = conveyor.state(root, milestone=False).get("things", [])
    things = {item["id"]: item for item in things}
    role_table = packages.roles(root)
    out: List[Dict[str, Any]] = []
    # Resolve all old addresses against one snapshot. Re-reading every card and the
    # whole event journal for each saved file makes a project-wide catalog quadratic.
    book = None
    for folder in sorted(assets.iterdir()):
        if not jobs.ASSET_ID.fullmatch(folder.name) or not folder.is_dir() or folder.resolve() != folder:
            continue
        try:
            state = jobs.asset_state(root, folder.name)
            path = viewer_files.resolve(root, state["file"], "file")
            meta = jobs.revision_meta(root, folder.name, state["sha"])
            origin = meta.get("origin") or {}
            raw = origin.get("binding")
            card = origin.get("source_card")
            if derivatives is not None and not raw and isinstance(card, dict) and isinstance(card.get("id"), str):
                if (meta.get("sha256") == state["sha"] and meta.get("size") == path.stat().st_size and
                        any(e.get("action") == "keep" and e.get("job") == origin.get("job") and e.get("sha") == state["sha"]
                            for e in state.get("log", []))):
                    destination = card["id"]
                    if origin.get("resource_id"):
                        from . import cards, dossier_resources
                        if book is None:
                            book = cards._Book(root, fresh=True)
                        destination = dossier_resources.identity(book.require(origin["resource_id"]))
                    derivatives.setdefault(destination, []).append({
                        "role": card.get("role"), "inputs": card["refs"], "sha": state["sha"], "asset": folder.name,
                        "job": origin["job"], "output": origin["output"], "path": "companion:" + state["file"],
                        "file": path.name, "kind": viewer_files.kind_of(path.name)})
                continue
            if not isinstance(raw, dict) or raw.get("type") != "resource":
                continue
            key = raw.get("thing")
            target = things.get(key)
            if target and target.get("resource_id"):
                resolved = (key, target["resource_id"])
            else:
                from . import cards, dossier_resources
                if book is None:
                    book = cards._Book(root, fresh=True)
                node = book.require(key)
                technical, rid = dossier_resources.identity(node), book.resource_id(node)
                # Read only. An earlier draft address is allowed only on the same
                # resource, including an explicit alias and a subsequent move into work.
                if raw.get("resource_id") and book.require(raw["resource_id"]) != node:
                    continue
                if key != technical:
                    if not isinstance(key, str) or not key.startswith(("d-", "r-")):
                        continue
                    if key.startswith("d-") and not raw.get("resource_id"):
                        continue
                    raw = {**raw, "thing": technical, "resource_id": rid}
                target = things.get(technical) if node[0] else {"id": technical, "package": None}
                if not target:
                    continue
                resolved = (technical, rid)
            binding = _validated(root, raw, check_base=False, thing_data=target, role_table=role_table,
                                 resolved_target=resolved)
            role = packages.role_of(role_table, binding["role"])
            kind = viewer_files.kind_of(path.name)
            if role is None or kind not in role.get("files", []):
                continue
            if meta.get("sha256") != state["sha"] or meta.get("size") != path.stat().st_size:
                continue
            if not any(isinstance(entry, dict) and entry.get("sha") == state["sha"]
                       and entry.get("action") in ("keep", "import") for entry in state.get("log", [])):
                continue
            row = {"thing": binding["thing"], "resource_id": binding["resource_id"],
                   "role": binding["role"], "sha": state["sha"],
                   "path": "companion:" + state["file"], "file": path.name, "asset": folder.name,
                   "base": binding["base"], "kind": kind}
            if origin.get("job"):
                row["job"] = origin["job"]
            if origin.get("output"):
                row["output"] = origin["output"]
            if derivatives is not None and binding["thing"].startswith("d-"):
                try:
                    job = jobs.job_state(root, origin["job"]) if origin.get("job") else {}
                    refs = sorted({item["ref"] for item in (job.get("inputs") or {}).values()
                                   if item.get("card") == binding["thing"] and item.get("ref")})
                    derivatives.setdefault(binding["thing"], []).append({
                        "role": binding["role"], "inputs": refs, "sha": state["sha"], "asset": folder.name,
                        "job": origin.get("job"), "output": origin.get("output"),
                        "path": row["path"], "file": path.name, "kind": kind})
                except (ValueError, KeyError, TypeError):
                    pass
            out.append(row)
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            continue
    return out
