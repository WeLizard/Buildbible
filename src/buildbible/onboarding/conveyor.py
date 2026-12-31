"""The conveyor of a project (V-91, docs/plan/mockups/studio): what the project is made of and how far each thing went.

The kinds of things and their steps come from the route's tracks (``"conveyor"`` of a track; the project's own
rails first). Things, steps, takes and decisions live in the project's event journal, so the Studio, the CLI and
agents read one history and nothing else is stored. A thing goes through the steps of its kind; the station of
the belt it stands at is computed from the states of its steps:

* ``new`` — nothing started; ``work`` — someone works on a step, or a step came back for redo;
* ``checks`` — automatic checks run on a take or found a problem: the owner does not get it yet;
* ``review`` — a take waits for the owner's 👍 or 👎;
* ``product`` — every step but the last is done, and the last is the look where the thing will live
  (the build, the cut, the bench);
* ``published`` — every step is done. The version is fixed; a fix reopens a step and becomes the next version;
* ``made`` — every step is behind, some of them by the project's files alone. When BuildBible finds the evidence of
  a step in the files (conveyor_sources.py), the step is ``made``: nobody handed it in for a decision, so it asks
  the owner for nothing. He may still accept or return it; only his accept makes a version. Untouched steps before
  one the files show are behind too (``implied``): a thing that stands in the product has passed them;
* ``stale`` — a thing it uses has published a newer version than the one it was accepted against, or has another
  file in the place of one of its approved package (packages.py) since then.

Only the owner accepts, returns, skips or reopens a step, rechecks a stale thing, removes a thing and makes a
release. An accept and a return name the take they decide on, so a newer take is never accepted by habit, and a
new take does not inherit an earlier decision. A comment belongs to the take it was written on.

A take may bring a package (packages.py): its files with their roles, kept beside the journal. The decision on the
take is the decision on the package; the thing then has an approved package, ``package`` in its view.
"""
from __future__ import annotations

import functools
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import changes as ch
from . import route as route_mod
from .workspace import route_track_ids, track_registries

THING = re.compile(r"^t-[0-9a-f]{8}$")
VERSION = re.compile(r"^[\w.+-]{1,32}$")
NAME_LIMIT = 120
TEXT_LIMIT = 4000
FILES_LIMIT = 20
FILE_LIMIT = 500
USES_LIMIT = 40

KINDS = ch.CONVEYOR_KINDS
# What only the owner decides; such an event written by anyone else is ignored when the journal is read.
OWNER_ONLY = frozenset({"step_accepted", "step_redo", "step_skipped", "step_reopened",
                        "thing_rechecked", "thing_removed", "release_made"})
ACTIONS = {"start": "step_started", "checks": "step_checks", "submit": "step_submitted", "comment": "step_comment",
           "accept": "step_accepted", "redo": "step_redo", "skip": "step_skipped", "reopen": "step_reopened"}
CHECK_RESULTS = ("run", "ok", "bad")
FILES_AUTHOR = "buildbible"  # who hands a step in when the project's files show it is done (conveyor_sources.py)
DONE = ("ok", "skip")  # decided by the owner
PASSED = (*DONE, "made")  # behind the thing: nothing is left to do on the step
LIVE = ("wait", "chk", "chk_bad", "redo", "work")
PENDING = ("wait", "chk", "chk_bad", "made")  # the latest take has no decision yet
# A thing's card shows the latest picture of its takes as a cover (V-111, part 4); files of other types are not shown.
COMPANION = "companion:"  # a file kept by BuildBible itself, not one of the project: ``companion:packages/…``
COVER_TYPES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".svg")
TAKE_ORDER = {"acc": 0, "cur": 1, "old": 2}  # a returned take is never the cover


class ConveyorError(ValueError):
    """A request the conveyor refuses; the text is for the person who made it."""


class NoThing(ConveyorError):
    """The thing named is not in the project (never was, or removed)."""


# ---------- what a project is made of ----------

def active_spec(companion: Path) -> Optional[Dict[str, Any]]:
    """Parts, kinds and steps of the route's tracks merged in route order; None when no track says."""
    track_ids = route_track_ids(companion)
    if not track_ids:
        return None
    registries = track_registries(companion)
    merged: Optional[Dict[str, Any]] = None
    for track_id in track_ids:
        for registry in registries:
            spec = registry.conveyor_spec(track_id)
            if spec is None:
                continue
            if merged is None:
                merged = {**spec, "parts": list(spec["parts"]), "kinds": list(spec["kinds"]),
                          "station_labels": dict(spec["station_labels"]), "track_ids": [track_id]}
            else:
                have_parts = {p["id"] for p in merged["parts"]}
                have_kinds = {k["id"] for k in merged["kinds"]}
                merged["parts"] += [p for p in spec["parts"] if p["id"] not in have_parts]
                merged["kinds"] += [k for k in spec["kinds"] if k["id"] not in have_kinds]
                merged["station_labels"] = {**spec["station_labels"], **merged["station_labels"]}
                merged["track_ids"].append(track_id)
            break
    return merged


def _require_spec(companion: Path) -> Dict[str, Any]:
    spec = active_spec(companion)
    if spec is None:
        raise ConveyorError("У проекта нет конвейера: в его маршруте нет направления, которое описывает, "
                            "из чего состоит проект. Задай маршрут на вкладке «Путь».")
    return spec


# ---------- reading the journal ----------

def _blank_step() -> Dict[str, Any]:
    # ``seen``: the versions of the used things the step was accepted against. ``stood``: how the step stood before a take that is
    # not of the thing itself (``aside``) came to wait on it.
    return {"state": "no", "who": None, "takes": [], "checks": None, "decision": None, "comments": [], "seen": None, "stood": None}


def _own(step: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The takes of the thing itself: what it puts on goes through its steps too, but does not speak for them."""
    return [take for take in step["takes"] if not take.get("aside")]


def not_begun(step: Dict[str, Any]) -> bool:
    """Nobody has worked on the step of the thing itself or decided on it."""
    return step["state"] == "no" and not _own(step) and not step["decision"]


def waits(step: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The take of a step that has no decision yet, or None."""
    last = step["takes"][-1] if step["takes"] and step["state"] in PENDING else None
    return last if last and last["state"] == "cur" else None


def _effective(step: Dict[str, Any]) -> str:
    """The state a person sees: a take on its checks is not yet the owner's."""
    if step["state"] in ("wait", "made") and step["checks"]:
        result = step["checks"]["result"]
        if result == "run":
            return "chk"
        if result == "bad":
            return "chk_bad"
    return step["state"]


def _versions(things: Dict[str, Dict[str, Any]], uses: List[str]) -> Dict[str, Tuple[int, int]]:
    """The published version and the approved package of each used thing, as they are now."""
    return {u: (things[u]["version"], things[u]["package"] or 0) for u in uses if u in things}


def _seen(t: Dict[str, Any]) -> Dict[str, Tuple[int, int]]:
    """The oldest version and package of each used thing that an accepted step of ``t`` was made against: one step
    accepted on a new input does not make the steps made on the old one current."""
    seen: Dict[str, Tuple[int, int]] = {}
    for st in t["steps"].values():
        if st["state"] != "ok" or not st.get("seen"):
            continue
        for u, (version, package) in st["seen"].items():
            was = seen.get(u, (version, package))
            seen[u] = (min(version, was[0]), min(package, was[1]))
    return seen


def _stale(t: Dict[str, Any], things: Dict[str, Dict[str, Any]]) -> Dict[str, str]:
    """Used things that changed since a step of ``t`` was accepted against them, each with what came out: a newer
    ``version``, or a ``package`` where a file was replaced (one that only adds files changes nothing for others). A
    thing accepted on an unpublished input (version 0) is not stale when that input publishes its first version."""
    out = {}
    for u, (version, package) in _seen(t).items():
        if u not in t["uses"] or u not in things or things[u]["removed"]:
            continue
        if version and things[u]["version"] > version:
            out[u] = "version"
        elif package and things[u]["remade"] > package:
            out[u] = "package"
    return out


def _replay(events: List[Dict[str, Any]], spec: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    kinds = {k["id"]: k for k in spec["kinds"]}
    things: Dict[str, Dict[str, Any]] = {}
    releases: List[Dict[str, Any]] = []
    for e in events:
        kind = e.get("kind")
        if kind not in KINDS:
            continue
        if kind in OWNER_ONLY and e.get("by") != "owner":
            continue
        if kind == "release_made":
            releases.append({"id": e["id"], "version": e.get("target"), "note": e.get("text", ""), "at": e.get("at"),
                             "things": [{"id": t["id"], "name": t["name"], "version": t["version"]}
                                        for t in things.values() if not t["removed"] and t["version"]]})
            continue
        tid, _, sid = (e.get("target") or "").partition("/")
        if kind == "thing_added":
            if THING.match(tid) and tid not in things:
                things[tid] = {"id": tid, "resource_id": e.get("resource_id"), "kind": e.get("thing_kind"), "name": e.get("name") or "",
                               "idea": e.get("idea") or "", "uses": list(e.get("uses") or []), "temp": bool(e.get("temp")),
                               "by": e.get("by"), "at": e.get("at"), "steps": {}, "version": 0,
                               "published": [], "done": False, "removed": False, "rechecked": None,
                               "package": None, "approved": [],  # the approved package now and all that were, in order
                               "remade": 0,  # the last package that put another file in the place of an approved one
                               "source": e.get("source"), "source_name": e.get("source_name"), "source_gone": False}
            continue
        t = things.get(tid)
        if t is None or t["removed"]:
            continue
        if kind == "thing_changed":
            for field in ("name", "uses", "temp", "idea", "source", "source_name", "source_gone"):
                if field in e:
                    t[field] = e[field] if field != "uses" else list(e[field] or [])
        elif kind == "thing_removed":
            t["removed"] = True
        elif kind == "thing_rechecked":
            versions = _versions(things, t["uses"])
            for st in t["steps"].values():
                if st["state"] == "ok":
                    st["seen"] = versions
            t["rechecked"] = {"at": e.get("at"), "mode": e.get("mode"), "text": e.get("text", "")}
        else:
            _apply_step(t, t["steps"].setdefault(sid, _blank_step()), e, things)
            spec_kind = kinds.get(t["kind"])
            if spec_kind is not None:
                done = all(t["steps"].get(s["id"], {}).get("state") in DONE for s in spec_kind["steps"])
                if done and not t["done"]:
                    t["version"] += 1
                    t["published"].append({"version": t["version"], "at": e.get("at"), "package": t["package"]})
                t["done"] = done
    return things, releases


def _apply_step(t: Dict[str, Any], st: Dict[str, Any], e: Dict[str, Any], things: Dict[str, Dict[str, Any]]) -> None:
    # ``note`` is the person's own words (a take's note, a comment, the reason of a return); ``text`` is the
    # line the journal and the timeline show.
    kind, by, at, text = e["kind"], e.get("by"), e.get("at"), e.get("note", "")
    takes = st["takes"]
    decision = {"at": at, "text": text, "ref": e.get("ref")}
    if kind == "step_started":
        if st["state"] not in DONE and st["state"] != "wait":  # a take on decision stays the owner's
            st["state"], st["who"] = "work", by
    elif kind == "step_submitted":
        aside = bool(e.get("aside"))
        if not aside:
            st["stood"] = None
        elif not st["stood"]:
            shown = takes[-1]["id"] if takes and takes[-1]["state"] == "cur" and st["state"] == "made" else None
            st["stood"] = {"take": shown, "state": "work" if st["state"] == "wait" else st["state"], "who": st["who"],
                           "checks": None if st["state"] == "wait" else st["checks"], "decision": st["decision"]}
        for old in takes:
            if old["state"] == "cur":
                old["state"] = "old"  # superseded: a decision is made on the newest take only
        takes.append({"id": e["id"], "n": len(takes) + 1, "at": at, "by": by, "note": text,
                      "files": list(e.get("files") or []), "ai": bool(e.get("ai")), "state": "cur", "comment": "",
                      **({"package": e["package"]} if isinstance(e.get("package"), int) else {}), **({"aside": True} if aside else {})})
        st.update(state="made" if by == FILES_AUTHOR else "wait", who=by, checks=None, decision=None)
    elif kind == "step_checks":
        if takes and e.get("ref") == takes[-1]["id"]:
            st["checks"] = {"result": e.get("result"), "text": text, "at": at, "by": by}
    elif kind == "step_comment":
        st["comments"].append({"at": at, "by": by, "text": text, "ref": e.get("ref")})
    elif kind == "step_accepted":
        st.update(state="ok", decision={"kind": "accept", **decision})
        for take in takes:
            if take["id"] == e.get("ref"):
                take["state"] = "acc"
                if isinstance(e.get("package"), int):
                    take["approved"] = t["package"] = e["package"]
                    t["approved"].append(e["package"])
                    if e.get("replaced"):
                        t["remade"] = e["package"]
        stood = st["stood"] if takes and takes[-1].get("aside") and takes[-1]["id"] == e.get("ref") else None
        st["stood"] = None
        if not stood:
            st["seen"] = _versions(things, t["uses"])
            return
        # what the thing puts on is accepted, and its own step stands as it stood, with its own take the latest
        st.update({k: stood[k] for k in ("state", "who", "checks", "decision")})
        for take in takes:
            if take["id"] == stood["take"]:
                take["state"] = "cur"
        st["takes"] = [x for x in takes if x.get("aside")] + _own(st)
    elif kind == "step_redo":
        st.update(state="redo", decision={"kind": "redo", **decision})
        for take in takes:
            if take["id"] == e.get("ref"):
                take.update(state="rej", comment=text)
    elif kind == "step_skipped":
        st.update(state="skip", stood=None, decision={"kind": "skip", **decision})
    elif kind == "step_reopened":
        st.update(state="no", who=None, seen=None, stood=None, decision={"kind": "reopen", **decision})


def _station(states: List[str], stale: bool) -> str:
    # A take waiting for a decision or for its checks is shown first: «Ждут меня» lists it, and the decision on
    # it is also the way out of «устарело» for that step.
    if "wait" in states:
        return "review"
    if "chk" in states or "chk_bad" in states:
        return "checks"
    if stale:
        return "stale"
    if all(s == "no" for s in states):
        return "new"
    if all(s in PASSED for s in states):
        return "published" if all(s in DONE for s in states) else "made"
    last = len(states) - 1
    # The owner is called to look at the thing in its place only after he decided on some step of it himself: a
    # project joined halfway would otherwise call him to every thing it already has.
    if states[last] == "no" and all(s in PASSED for s in states[:last]) and "ok" in states[:last]:
        return "product"
    return "work"


def _current(states: List[str]) -> int:
    for wanted in (LIVE, ("no",)):
        for i, s in enumerate(states):
            if s in wanted:
                return i
    return len(states) - 1


def _thing_view(t: Dict[str, Any], kind: Dict[str, Any], things: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    steps = []
    for s in kind["steps"]:
        st = t["steps"].get(s["id"]) or _blank_step()
        steps.append({"id": s["id"], "title": s["title"], "look": s.get("look", ""), "state": _effective(st),
                      "who": st["who"], "takes": st["takes"], "checks": st["checks"], "decision": st["decision"],
                      "comments": st["comments"]})
    shown = max((i for i, s in enumerate(steps) if s["state"] == "made"), default=0)
    for s in steps[:shown]:
        if not_begun(s):
            s.update(state="made", implied=True)
    seen, stale_uses = _seen(t), _stale(t, things)
    uses = []
    for u in t["uses"]:
        dep = things.get(u)
        if dep is None or dep["removed"]:
            continue
        version, package = seen.get(u, (None, None))
        uses.append({"id": u, "name": dep["name"], "version": dep["version"], "seen": version,
                     "package": dep["package"], "seen_package": package, "stale": u in stale_uses, "newer": stale_uses.get(u)})
    states = [s["state"] for s in steps]
    stale = bool(stale_uses)
    return {"id": t["id"], "kind": kind["id"], "kind_title": kind["title"], "part": kind["part"], "name": t["name"],
            "idea": t.get("idea") or "", "source": t.get("source"), "source_gone": bool(t.get("source_gone")),
            "temp": t["temp"], "ai": any(s["takes"] and s["takes"][-1]["ai"] for s in steps),
            "by": t["by"], "at": t["at"], "uses": uses, "version": t["version"], "published": t["published"],
            "package": t["package"],
            "rechecked": t["rechecked"], "station": _station(states, stale), "current": _current(states),
            "progress": {"done": sum(1 for s in states if s in PASSED), "total": len(states)},
            "steps": steps}


def _covers(steps: List[Dict[str, Any]]) -> List[str]:
    """Pictures a card may show, best first: the latest step that has one; in it the accepted take, then the newest."""
    out: List[str] = []
    for s in reversed(steps):
        takes = sorted((x for x in s["takes"] if x.get("state") in TAKE_ORDER),
                       key=lambda x: (TAKE_ORDER[x["state"]], -x.get("n", 0)))
        for take in takes:
            out += [f for f in reversed(take.get("files") or []) if Path(f).suffix.lower() in COVER_TYPES]
    return out


def _cover(companion: Path, product: Optional[Path], steps: List[Dict[str, Any]]) -> Optional[str]:
    """The first picture that is a file inside the project, as a path from its folder (the Studio's file viewer
    serves it), or a picture of a package. A take that names a missing file or one outside gives no cover."""
    for name in _covers(steps):
        held = name.startswith(COMPANION)
        root = companion if held else product
        if root is None:
            continue
        try:
            path = (root / name.removeprefix(COMPANION)).resolve()
            if path.is_file() and path.is_relative_to(root / "packages" if held else root):
                return (COMPANION if held else "") + path.relative_to(root).as_posix()
        except (OSError, ValueError):
            continue
    return None


def _show_packages(companion: Path, view: Dict[str, Any]) -> None:
    """What the approved package is, and which takes no longer have their files (old versions are not kept)."""
    from . import packages  # lazy: packages are built on the conveyor
    view["package"] = packages.brief(companion, view["id"], view["package"])
    for step in view["steps"]:
        for take in step["takes"]:
            if take.get("package"):
                take["files"] = packages.files_of(companion, view["id"], take)
            if take.get("package") and take["files"] and not (companion / take["files"][0].removeprefix(COMPANION)).is_file():
                take.update(files=[], cleared=True)


def _milestone(companion: Path) -> Optional[Dict[str, Any]]:
    try:
        route = route_mod.route_state(Path(companion))
    except (OSError, ValueError):
        return None
    if route.get("status") == "unset" or not route.get("stages"):
        return None
    current = [s for s in route["stages"] if s["id"] in route.get("current", [])]
    # The criteria of the milestone are the kinds of evidence its stage asks for (data of the track).
    criteria = []
    if current:
        stage, labels = current[0], current[0].get("evidence_labels") or {}
        present = set(stage.get("present_evidence_types") or [])
        criteria = [{"title": labels.get(kind, kind), "met": kind in present} for kind in stage.get("evidence_types") or []]
    return {"title": current[0]["title"] if current else None, "current": [s["title"] for s in current],
            "criteria": criteria,
            "accepted": len(route.get("accepted", [])), "total": len(route["stages"]),
            "done": route.get("status") == "complete"}


def state(companion: Path, *, milestone: bool = True) -> Dict[str, Any]:
    """The whole conveyor of a project, as the Studio and agents read it. ``milestone`` False skips reading the
    project's path (the list of things alone is enough for «Ждут меня» and one thing's page)."""
    companion = Path(companion)
    spec = active_spec(companion)
    if spec is None:
        return {"enabled": False, "reason": "В маршруте проекта нет направления с описанием, из чего он состоит."}
    errors: List[int] = []
    things, releases = _replay(ch.read_events(companion, errors), spec)
    kinds = {k["id"]: k for k in spec["kinds"]}
    views = [_thing_view(t, kinds[t["kind"]], things) for t in things.values()
             if not t["removed"] and t["kind"] in kinds]
    try:
        product: Optional[Path] = ch.source_path(companion, "product").resolve()
    except (OSError, KeyError, ValueError):
        product = None
    from . import resource_ids
    scope = resource_ids.namespace(companion)
    home = companion.resolve()
    for v in views:
        v["resource_id"] = resource_ids.of_thing(scope, things[v["id"]])
        _show_packages(home, v)
        v["cover"] = _cover(home, product, [{"takes": _own(s)} for s in v["steps"]])
    unknown = sum(1 for t in things.values() if not t["removed"] and t["kind"] not in kinds)
    count = lambda station: sum(1 for v in views if v["station"] == station)  # noqa: E731
    latest = releases[-1]["version"] if releases else None
    composition = []
    for part in spec["parts"]:
        row = {"id": part["id"], "title": part["title"], "note": part.get("note", ""), "station": part.get("station")}
        if part.get("station") is None:
            mine = [v for v in views if v["part"] == part["id"]]
            row.update(done=sum(1 for v in mine if v["station"] in ("published", "made")), total=len(mine))
        elif part["station"] == "release":
            row["value"] = latest
        else:
            row["value"] = count(part["station"])
        composition.append(row)
    counts: Dict[str, Any] = {station: count(station) for station in ("new", "work", "checks", "review", "product", "made", "published", "stale")}
    counts.update(list=len(views), checks_bad=sum(1 for v in views if any(s["state"] == "chk_bad" for s in v["steps"])),
                  release=latest)
    return {"enabled": True, "title": spec["title"], "track_ids": spec["track_ids"],
            "station_labels": spec["station_labels"], "parts": spec["parts"], "kinds": spec["kinds"],
            "composition": composition, "things": views, "counts": counts, "unknown_kind": unknown,
            "milestone": _milestone(companion) if milestone else None, "releases": list(reversed(releases)), "journal_errors": errors}


def thing(companion: Path, thing_id: str) -> Dict[str, Any]:
    for view in state(companion, milestone=False).get("things", []):
        if thing_id in (view["id"], view["resource_id"]):
            return view
    raise NoThing(f"Нет вещи {thing_id}")


def waiting(companion: Path) -> List[Dict[str, Any]]:
    """What the conveyor waits from the owner, for «Ждут меня»: takes to decide on, things to look at in the
    product, things that came back because their input changed."""
    view = state(companion, milestone=False)
    companion = Path(companion).resolve()
    try:
        product: Optional[Path] = ch.source_path(companion, "product").resolve()
    except (OSError, ValueError, AttributeError):
        product = None
    items = []
    things = {t["id"]: t for t in view.get("things", [])}
    last = lambda times: max((at for at in times if at), default=None)  # noqa: E731 - when it began to wait for him
    for t in things.values():
        step = t["steps"][t["current"]]
        where = f"{t['name']}: "
        if t["station"] == "review":
            for s in t["steps"]:
                if s["state"] == "wait":
                    take = s["takes"][-1]
                    items.append({"kind": "conveyor_review", "target": f"{t['id']}/{s['id']}", "thing": t["id"],
                                  "step": s["id"], "result": take["id"], "at": take["at"],
                                  "agent": "owner" if take["by"] == "owner" else str(take["by"]).removeprefix("agent:"),
                                  "text": where + s["title"].lower(), "about": t["kind_title"],
                                  "picture": _cover(companion, product, [{"takes": [take]}]),
                                  "note": take["note"][:400] if take["by"] != FILES_AUTHOR else ""})
        elif t["station"] == "product":
            items.append({"kind": "conveyor_product", "target": f"{t['id']}/{step['id']}", "thing": t["id"],
                          "step": step["id"], "text": where + step["title"].lower(), "about": t["kind_title"],
                          "note": step["look"], "at": last(s["decision"]["at"] for s in t["steps"] if s["decision"])})
        elif t["station"] == "stale":
            newer = ", ".join(f"{u['name']}, версия {u['version']}" if u["newer"] == "version" else
                              f"{u['name']}, файлы версии {u['package']}" for u in t["uses"] if u["stale"])
            items.append({"kind": "conveyor_stale", "target": t["id"], "thing": t["id"], "about": t["kind_title"],
                          "text": f"{where}изменилось то, на чём она сделана ({newer})",
                          "at": last(p["at"] for u in t["uses"] if u["stale"] and u["id"] in things for p in things[u["id"]]["published"])})
    return items


# ---------- writing ----------

def _text(value: Optional[str], what: str, *, required: bool = False, limit: int = TEXT_LIMIT) -> str:
    value = (value or "").strip()
    if required and not value:
        raise ConveyorError(f"Нужен {what}")
    if len(value) > limit:
        raise ConveyorError(f"{what[0].upper() + what[1:]} длиннее {limit} знаков")
    return value


def _uses(value: Optional[List[str]], own: Optional[str] = None) -> List[str]:
    uses = list(dict.fromkeys(value or []))
    if len(uses) > USES_LIMIT:
        raise ConveyorError(f"Вещь опирается не больше чем на {USES_LIMIT} других")
    for u in uses:
        if not isinstance(u, str) or not THING.match(u) or u == own:
            raise ConveyorError(f"Не та вещь, на которую можно опереться: {u}")
    return uses


def _live_things(events: List[Dict[str, Any]], spec: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    things, _ = _replay(events, spec)
    return {k: v for k, v in things.items() if not v["removed"]}


def _check_uses(things: Dict[str, Dict[str, Any]], uses: List[str], own: Optional[str] = None) -> None:
    missing = [u for u in uses if u not in things]
    if missing:
        raise ConveyorError(f"Нет вещей: {', '.join(missing)}")
    if own is None:
        return
    # A thing may not rest on itself through others: its new version would make itself stale forever.
    seen, todo = set(), list(uses)
    while todo:
        u = todo.pop()
        if u == own:
            raise ConveyorError(f"Получается круг: «{things[uses[0]]['name']}» сама опирается на эту вещь")
        if u in seen or u not in things:
            continue
        seen.add(u)
        todo.extend(things[u]["uses"])


def add_thing(companion: Path, by: str, kind: str, name: str, uses: Optional[List[str]] = None,
              temp: bool = False, idea: str = "", *, source: Optional[str] = None,
              resource_id: Optional[str] = None) -> Dict[str, Any]:
    """``idea`` — what the thing should become, in the words of whoever added it: where its story starts.
    ``source`` — the project file the thing is kept in step with (conveyor_sources.py); its name is remembered too."""
    companion = Path(companion)
    spec = _require_spec(companion)
    kinds = {k["id"]: k for k in spec["kinds"]}
    if kind not in kinds:
        raise ConveyorError(f"Нет такого вида вещей: {kind}. Есть: {', '.join(kinds)}")
    name = _text(name, "название вещи", required=True, limit=NAME_LIMIT)
    idea = _text(idea, "замысел")
    uses = _uses(uses)
    source = _text(source, "файл вещи", limit=FILE_LIMIT) or None
    from . import resource_ids
    tid = "t-" + uuid.uuid4().hex[:8]
    scope = resource_ids.namespace(companion)
    resource_id = resource_id or scope + uuid.uuid4().hex[:20]
    if not resource_ids.valid(scope, resource_id):
        raise ConveyorError("ID ресурса неверен или принадлежит другому проекту")

    def check(events):
        things = _live_things(events, spec)
        _check_uses(things, uses)
        if tid in things or any(resource_ids.of_thing(scope, t) == resource_id for t in things.values()):
            raise ConveyorError("Этот ресурс уже взят в работу")
        # One thing per project file, also when two processes keep the list at once (the Studio and an agent).
        if source and any(t.get("source") == source for t in things.values()):
            raise ConveyorError(f"У файла {source} уже есть вещь")
    return ch.record_checked(companion, by, "thing_added", tid, f"{kinds[kind]['title']}: {name}", check,
                             resource_id=resource_id, thing_kind=kind, name=name, uses=uses or None, temp=True if temp else None,
                             idea=idea or None, source=source, source_name=name if source else None)


def change_thing(companion: Path, by: str, thing_id: str, *, name: Optional[str] = None,
                 uses: Optional[List[str]] = None, temp: Optional[bool] = None,
                 idea: Optional[str] = None, source: Optional[str] = None, source_name: Optional[str] = None,
                 source_gone: Optional[bool] = None) -> Dict[str, Any]:
    """``source``, ``source_name`` and ``source_gone`` are written by the keeping in step with project files only."""
    companion = Path(companion)
    spec = _require_spec(companion)
    fields: Dict[str, Any] = {}
    if name is not None:
        fields["name"] = _text(name, "название вещи", required=True, limit=NAME_LIMIT)
    if uses is not None:
        fields["uses"] = _uses(uses, thing_id)
    if temp is not None:
        fields["temp"] = bool(temp)
    if idea is not None:
        fields["idea"] = _text(idea, "замысел")
    if source is not None:
        fields["source"] = _text(source, "файл вещи", required=True, limit=FILE_LIMIT)
    if source_name is not None:
        fields["source_name"] = _text(source_name, "название вещи", required=True, limit=NAME_LIMIT)
    if source_gone is not None:
        fields["source_gone"] = bool(source_gone)
    if not fields:
        raise ConveyorError("Нечего менять")

    def check(events):
        things = _live_things(events, spec)
        if thing_id not in things:
            raise NoThing(f"Нет вещи {thing_id}")
        if fields.get("source") and any(t["id"] != thing_id and t.get("source") == fields["source"] for t in things.values()):
            raise ConveyorError("Этот источник уже связан с другой вещью")
        _check_uses(things, fields.get("uses", []), thing_id)
    label = fields.get("name") or ("записан замысел" if set(fields) == {"idea"} else
                                   "файла вещи больше нет в проекте" if fields.get("source_gone") else
                                   "вещь сверяется с файлом проекта" if "source" in fields or "source_gone" in fields else "")
    return ch.record_checked(companion, by, "thing_changed", thing_id, label or "изменена вещь", check, **fields)


def remove_thing(companion: Path, thing_id: str, text: str = "") -> Dict[str, Any]:
    companion = Path(companion)
    spec = _require_spec(companion)

    def check(events):
        if thing_id not in _live_things(events, spec):
            raise NoThing(f"Нет вещи {thing_id}")
    return ch.record_checked(companion, "owner", "thing_removed", thing_id, _text(text, "пояснение"), check)


def _alone(move: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
    """A decision on a take may make a version of the thing's package and removes old files: it waits for a saving of
    that thing to end, and the other way round."""
    @functools.wraps(move)
    def run(companion: Path, by: str, thing_id: str, step_id: str, action: str, *args: Any, **more: Any) -> Dict[str, Any]:
        if action in ("accept", "redo") and THING.match(str(thing_id)) and (Path(companion) / "packages" / thing_id).is_dir():
            from . import packages  # lazy: packages are built on the conveyor
            with packages.locked(companion, thing_id):
                return move(companion, by, thing_id, step_id, action, *args, **more)
        return move(companion, by, thing_id, step_id, action, *args, **more)
    return run


@_alone
def step_action(companion: Path, by: str, thing_id: str, step_id: str, action: str, text: str = "", *,
                files: Optional[List[str]] = None, ai: Optional[bool] = None, ref: Optional[str] = None,
                result: Optional[str] = None, untouched: bool = False, package: Optional[int] = None,
                aside: bool = False) -> Dict[str, Any]:
    """One move of a step. ``start``, ``submit`` (a take: a note and files), ``checks`` (automatic checks on the
    latest take: run, ok or bad) and ``comment`` are anyone's; ``accept``, ``redo``, ``skip`` and ``reopen`` are
    the owner's. An accept or a return of a take names it in ``ref``. ``untouched``: only if nobody touched the step
    yet (no take, no decision) — checked under the journal's lock, so two processes handing in the same evidence give
    one take. ``package``: the version of the thing's package a take brings (packages.save does it); ``aside``: a take only of
    what the thing puts on — a closed step need not be opened for it, and accepting it leaves the step as it stood."""
    companion = Path(companion)
    if action not in ACTIONS:
        raise ConveyorError(f"Нет такого действия: {action}")
    kind = ACTIONS[action]
    if kind in OWNER_ONLY and by != "owner":
        raise PermissionError("Принять, вернуть, пропустить или открыть шаг заново может только владелец")
    spec = _require_spec(companion)
    kinds = {k["id"]: k for k in spec["kinds"]}
    text = _text(text, "комментарий" if action in ("redo", "comment") else "текст",
                 required=action in ("redo", "comment"))
    clean_files = None
    if action == "submit":
        clean_files = [str(f).strip() for f in (files or []) if str(f).strip()]
        if len(clean_files) > FILES_LIMIT or any(len(f) > FILE_LIMIT for f in clean_files):
            raise ConveyorError(f"Не больше {FILES_LIMIT} файлов, путь не длиннее {FILE_LIMIT} знаков")
        if ai is None:
            ai = by.startswith("agent:")
    if action == "checks" and result not in CHECK_RESULTS:
        raise ConveyorError("Итог проверок: run, ok или bad")

    def locate(events):
        t = _live_things(events, spec).get(thing_id)
        if t is None:
            raise NoThing(f"Нет вещи {thing_id}")
        kind_spec = kinds.get(t["kind"])
        if kind_spec is None or step_id not in [s["id"] for s in kind_spec["steps"]]:
            raise ConveyorError(f"У вещи «{t['name']}» нет шага {step_id}")
        return t, t["steps"].get(step_id) or _blank_step()

    t0, st0 = locate(ch.read_events(companion))
    if action in ("checks", "comment") and ref is None:  # the latest take, checked again under the lock
        ref = st0["takes"][-1]["id"] if st0["takes"] else None
    step_title = next(s["title"] for s in kinds[t0["kind"]]["steps"] if s["id"] == step_id)
    line = f"{t0['name']} · {step_title}" + (f": {text[:300]}" if text else "")
    brought, approved, replaced = None, t0["package"], []
    if action == "accept" and st0["takes"] and _effective(st0) == "wait" and ref == st0["takes"][-1]["id"]:
        brought = st0["takes"][-1].get("package")
    if brought is not None:
        from . import packages  # lazy: packages are built on the conveyor
        package, replaced = packages.before_accept(companion, t0, brought)

    def check(events):
        t, st = locate(events)
        if brought is not None and t["package"] != approved:
            raise ConveyorError("Пока вы решали, у вещи приняли другие файлы: посмотрите и решите ещё раз")
        now = _effective(st)
        latest = st["takes"][-1] if st["takes"] else None
        pending = latest is not None and now in PENDING
        if untouched and not not_begun(st):
            raise ConveyorError("Шаг уже начат или решён")
        if action in ("start", "submit") and now in DONE and not (aside and action == "submit"):
            raise ConveyorError("Шаг уже закрыт. Чтобы переделать, владелец открывает его заново.")
        if action == "start" and pending and now != "made":  # what only lies in the files may be worked on
            raise ConveyorError("На шаге вариант ждёт решения владельца: новый сдаётся поверх него")
        if action == "checks":
            if latest is None or latest["id"] != ref:
                raise ConveyorError("Проверять можно только последний вариант шага")
        if action == "comment" and ref is not None and ref not in [x["id"] for x in st["takes"]]:
            raise ConveyorError("Нет такого дубля у шага")
        if action in ("accept", "redo"):
            if pending and ref != latest["id"]:
                raise ConveyorError("Пришёл новый вариант: посмотри его и реши заново" if ref
                                    else "Назови вариант, о котором решение")
            if not pending and ref is not None:
                raise ConveyorError("Этот вариант уже решён или заменён новым")
        if action == "accept":
            if now in DONE:
                raise ConveyorError("Шаг уже закрыт")
            if now == "chk_bad":
                raise ConveyorError(f"Принять нельзя: не пройдены проверки — {st['checks']['text'] or 'без пояснения'}")
            if now == "chk":
                raise ConveyorError("Проверки дубля ещё идут: решение — когда они закончатся")
        if action == "redo" and now in DONE:
            raise ConveyorError("Шаг закрыт: чтобы переделать, открой его заново")
        if action == "skip" and now in DONE:
            raise ConveyorError("Шаг уже закрыт")
        if action == "reopen" and now not in DONE:
            raise ConveyorError("Открыть заново можно принятый или пропущенный шаг")

    try:
        event = ch.record_checked(companion, by, kind, f"{thing_id}/{step_id}", line, check, ref=ref, note=text or None,
                                  files=clean_files or None, ai=True if (action == "submit" and ai) else None,
                                  result=result if action == "checks" else None,
                                  package=package if action in ("submit", "accept") else None, replaced=replaced or None,
                                  aside=True if (action == "submit" and aside) else None)
    except BaseException:
        if brought is not None and package not in (None, brought):
            packages.drop(companion, thing_id, package)  # made for this decision, and it did not go through
        raise
    if action in ("accept", "redo") and any(x.get("package") for x in st0["takes"]):
        from . import packages
        packages.trim(companion, thing_id)
    return event


def recheck(companion: Path, thing_id: str, mode: str = "recheck", text: str = "") -> Dict[str, Any]:
    """The owner looked at a stale thing on its new input: it still holds (``recheck``) or it stays on the old
    input on purpose (``keep``). Redoing it is a reopened step."""
    if mode not in ("recheck", "keep"):
        raise ConveyorError("Выход из «устарело»: recheck или keep")
    companion = Path(companion)
    spec = _require_spec(companion)

    def check(events):
        things = _live_things(events, spec)
        t = things.get(thing_id)
        if t is None:
            raise NoThing(f"Нет вещи {thing_id}")
        if not _stale(t, things):
            raise ConveyorError("Вещь не устарела")
    note = text or ("перепроверено на новой версии входа" if mode == "recheck" else "оставлено на прежней версии входа")
    return ch.record_checked(companion, "owner", "thing_rechecked", thing_id, _text(note, "пояснение"), check, mode=mode)


def make_release(companion: Path, version: str, text: str = "") -> Dict[str, Any]:
    companion = Path(companion)
    spec = _require_spec(companion)
    version = (version or "").strip()
    if not VERSION.match(version):
        raise ConveyorError("Версия выпуска — до 32 знаков: буквы, цифры, точка, дефис")

    def check(events):
        things, releases = _replay(events, spec)
        if any(r["version"] == version for r in releases):
            raise ConveyorError(f"Выпуск {version} уже есть")
        if not any(t["version"] for t in things.values() if not t["removed"]):
            raise ConveyorError("Выпускать нечего: ни одна вещь ещё не опубликована")
    return ch.record_checked(companion, "owner", "release_made", version, _text(text, "пояснение"), check)
