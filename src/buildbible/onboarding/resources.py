"""Project resources are a projection of cards, takes and pinned output origins.

This is not a second decision log. Only the current accepted package supplies a
default. A kept result is a candidate, even if it is newer or has the same name.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from . import changes, conveyor, packages, prop_facts, resource_binding


def role_matches(role, allowed):
    """Whether one stored resource role is allowed by a tool's exact or wildcard input role."""
    return isinstance(role, str) and isinstance(allowed, (list, tuple)) and any(
        isinstance(item, str) and (role.startswith(item[:-1]) if item.endswith("*") else role == item)
        for item in allowed
    )


def _templates(kinds, table):
    plans = []
    for item in kinds:
        steps = [{"id": s["id"], "title": s["title"]} for s in item["steps"]]
        ids = {s["id"] for s in steps}
        roles = [role for role in table if role.get("steps") and packages.applies_to(role, item["id"], ids)]
        inputs = defaultdict(list)
        for role in roles:
            extra = role.get("tools_by_kind", {}).get(item["id"], [])
            for tool in dict.fromkeys([*role.get("tools", []), *extra]):
                inputs[tool].append(role["id"])
        # A preview can be opened by a compatible editor without becoming a production step.
        for extra in table:
            if not extra.get("steps") and packages.applies_to(extra, item["id"], ids):
                for tool in extra.get("tools_by_kind", {}).get(item["id"], ()):
                    if tool in inputs and extra["id"] not in inputs[tool]:
                        inputs[tool].append(extra["id"])
        plans.append({"kind": item["id"], "title": item["title"], "steps": steps,
                      "roles": [r["id"] for r in roles], "tools": list(inputs),
                      "role_titles": {r["id"]: r["title"] for r in roles},
                      "role_steps": {r["id"]: next(s for s in r["steps"] if s in ids) for r in roles},
                      "inputs": dict(inputs)})
    return plans


def template_for(thing, table):
    """The actual steps of this card include the project's track overrides."""
    return _templates([{"id": thing["kind"], "title": thing["kind_title"], "steps": thing["steps"]}], table)[0]


def templates(service, directions):
    """Same precedence as conveyor.active_spec: the first kind in route order wins."""
    kinds = {}
    for direction in directions:
        spec = service.conveyor_spec(direction)
        for item in (spec or {}).get("kinds", []):
            kinds.setdefault(item["id"], item)
    return _templates(kinds.values(), packages.roles())


def submissions(companion, current, files, only=None, things=None, derivatives=None):
    """Offer one copy of each result per role; keep older bases visible as such."""
    seen = {(f["thing"], f["role"], f["sha"]) for f in files}
    archived = {}
    for item in resource_binding.candidates(companion, things=things, derivatives=derivatives):
        thing = item["thing"]
        key = (thing, item["role"], item["sha"])
        if thing not in current or (only and thing != only) or key in seen:
            continue
        # A returned or superseded take is still in the package history. Its
        # kept asset must not make it reappear as a fresh review request.
        if not only:
            if thing not in archived:
                archived[thing] = {(f["role"], f["sha256"]) for n in packages.numbers(companion, thing)
                                   for f in packages.manifest(companion, thing, n)["files"]}
            if (item["role"], item["sha"]) in archived[thing]:
                continue
        seen.add(key)
        yield {**item, "state": "candidate" if item["base"] == current[thing] else "outdated"}


def catalog(companion: Path) -> dict:
    """Resolve references within this companion only. Keep the legacy files list intact."""
    companion = Path(companion)
    state = conveyor.state(companion, milestone=False)
    things = state.get("things", [])
    files = packages.index(companion, things=things)
    current = {t["id"]: (t.get("package") or {}).get("version") or 0 for t in things}
    users = defaultdict(list)
    roles = defaultdict(dict)
    for t in things:
        for dep in t.get("uses", []):
            users[dep["id"]].append({"thing": t["id"], "name": t["name"], "stale": dep["stale"],
                                     "seen": dep.get("seen_package")})
    derivatives = {}
    for f in [*files, *submissions(companion, current, files, things=things, derivatives=derivatives)]:
        slot = roles[f["thing"]].setdefault(f["role"], {})
        slot.setdefault(f["state"], []).append({k: f[k] for k in (
            "path", "file", "sha", "kind", "version", "ref", "label", "asset", "base", "job", "output"
        ) if k in f})
    resources = [{"thing": t["id"], "name": t["name"], "kind": t["kind"], "version": current[t["id"]],
                  "temporary": bool(t["temp"] or (t.get("package") or {}).get("temporary")), "missing": t["source_gone"], "station": t["station"],
                  "roles": roles[t["id"]], "used_by": users[t["id"]],
                  "steps": [{"id": s["id"], "title": s["title"], "state": s["state"]} for s in t["steps"]]}
                 for t in things]
    fits = prop_facts.accepted(changes.read_events(companion), {t["id"]: t for t in things})
    for r in resources:
        fit = fits.get(r["thing"])
        if fit and any(f["sha"] == fit["sha"] and f["ref"] == fit["ref"]
                       for f in r["roles"].get("mesh", {}).get("approved", ())):
            r["physics"] = {k: fit[k] for k in ("ref", "version", "sha", "size", "mass_kg", "grip")}
    sources = []
    problem = None
    if state.get("enabled"):
        from . import cards, dossier_resources
        catalog = dossier_resources.Catalog(cards._Book(companion))
        problem = catalog.book.problem
        by_id = {r["thing"]: r for r in resources}
        for key, node in catalog.nodes.items():
            ref = catalog.book.ref(node)
            row = by_id.get(key)
            if row is None:
                row = {"thing": key, "name": ref["name"], "kind": ref["kind"], "version": None,
                       "temporary": False, "missing": False, "station": None, "roles": {}, "used_by": [], "steps": []}
                resources.append(row)
            row.update(source=ref["source"], in_work=bool(node[0]), resource_id=ref["resource_id"],
                       identity_warning=ref["identity_warning"])
            linked = dossier_resources.linked_results(node, derivatives, catalog.book)
            if linked:
                row["derived"] = linked
            for source in catalog.sources(key):
                sources.append(source)
                row["roles"].setdefault(source["role"], {}).setdefault("source", []).append(source)
    return {"schema": "buildbible.resources/1", "files": files, "resources": resources,
            "source_files": sources, "problem": problem,
            "templates": _templates(state.get("kinds", []), packages.roles(companion))}
