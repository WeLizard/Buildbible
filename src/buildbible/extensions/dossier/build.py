"""The build of a thing on one board (V-143, BB-54): from a picture, or from a model that is there already, to a living character.

What a build is made of is data, ``builds/<kind>.json``: its stages and the cells on them. A **cell** is one thing to be made and judged by
itself: a view of the head, the mesh of the body, the skeleton. It names an operation, where each input comes from, and what to look at.
A source is a list, the first that has something wins: ``input.model`` is a file the person brought, ``rig.rigged_glb`` — an output of a cell.

Nothing here judges and nothing here runs: a take of a cell is a run of ``pipelines.start_gated``, so the owner's word, the history and the
retakes are the same as everywhere. The board keeps only which runs belong to which cell, ``builds/<thing>.json`` in the companion.

A cell may start from a take nobody has judged yet, or a person would wait at every step; such a take says so (``draft``). When its source
changes later the take is ``stale``, and so is everything made of it: it is shown with the reason, and nothing is made anew by itself.

What was said last holds. A finished model that was brought passes the parts before it, even those that had takes, until one of them is made
or approved again; a part he does not need gives nothing to the next ones, whatever is in it.
"""
from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from ...onboarding import cards, engines, jobs, packages, pipelines
from ...onboarding.changes import _now, _read_json, _record, _write_json, file_lock
from ...onboarding.inspect_gltf import packed_by
from ..model_library import facts

PLANS = Path(__file__).resolve().parent / "builds"
PLAN, SCHEMA = "buildbible.build/1", "buildbible.build-of/1"
OWNER = "owner"
SOURCE = re.compile(r"^([a-z][a-z0-9-]{0,39})\.([a-z][a-z0-9_]{0,39})$")
KINDS = {"image": {".png", ".jpg", ".jpeg", ".webp"}, "model": {".glb"}}
LOOKS = ("grid", "model", "join", "rig", "face", "test", "pack")
ABOUT_MAX, NOTE_MAX = 400, 2000
RUNS = 30               # runs of one cell the board keeps; each may hold several takes
CHECKED = 3             # the latest takes of a cell that are checked by the program, if its plan does not say otherwise (``checks_last``)
FIX = " Исправить: "    # before each remark of his in the description of a take
FRAMES = ("head",)      # what of a picture a cell may show its engine instead of the whole
TRIES = 3               # a look that was cut short by a restart begins again by itself so many times
REPORT_MAX = 512 * 1024
VERDICTS = ("approved", "rejected")
NOTHING = ("failed", "cancelled")       # a take that has given nothing
FOREVER = "9999"        # a part marked «not needed» before the board kept the time of it


# ---------- the plan ----------

def problems(plan: Any) -> List[str]:
    """What is wrong with a plan: every source must come from an input or from a cell above."""
    if not isinstance(plan, dict) or plan.get("schema") != PLAN or not all(isinstance(plan.get(k), t) for k, t in (("inputs", dict), ("stages", list), ("cells", list))):
        return [f"нужен документ {PLAN} с inputs, stages и cells"]
    out, stages, seen = [], {s.get("id"): s for s in plan["stages"] if isinstance(s, dict)}, set()
    for ident, stage in stages.items():
        if not isinstance(stage.get("title"), str) or stage.get("look") not in LOOKS or not set(stage.get("skip_with", ())) <= set(plan["inputs"]):
            out.append(f"этап {ident}: нужны title, look из {', '.join(LOOKS)}; skip_with — входы сборки")
    for name, one in plan["inputs"].items():
        if one.get("kind") not in KINDS or not one.get("title"):
            out.append(f"вход {name}: нужны title и kind из {', '.join(KINDS)}")

    def known(ref: Any, where: str) -> None:
        m = SOURCE.match(ref) if isinstance(ref, str) else None
        if not m or (m.group(2) not in plan["inputs"] if m.group(1) == "input" else m.group(1) not in seen):
            out.append(f"{where}: источник {ref!r} — input.<вход> или <ячейка выше>.<выход>")

    for cell in plan["cells"]:
        ident = cell.get("id")
        if not isinstance(ident, str) or not ident or ident in seen or ident == "input":
            out.append(f"id ячейки пустой или повторён: {ident!r}")
            continue
        if cell.get("stage") not in stages or cell.get("kind") not in KINDS or not all(isinstance(cell.get(k), str) and cell[k] for k in ("title", "operation", "output")):
            out.append(f"{ident}: нужны stage, title, operation, output и kind")
        for name, sources in (cell.get("inputs") or {}).items():
            if not isinstance(sources, list) or not sources:
                out.append(f"{ident}.{name}: список источников")
                continue
            for ref in sources:
                known(ref, f"{ident}.{name}")
        if cell.get("bones") and cell.get("kind") != "model":
            out.append(f"{ident}: bones — только у модели")
        if cell.get("when") and cell["when"] not in seen:
            out.append(f"{ident}: when — ячейка выше")
        if type(cell.get("checks_last", 1)) is not int or cell.get("checks_last", 1) < 1:
            out.append(f"{ident}: checks_last — у скольких последних дублей делать осмотр, целое от 1")
        if not all(isinstance(f, str) for f in cell.get("choose", ())):
            out.append(f"{ident}: choose — имена полей операции")
        if not set(cell.get("helps", ())) <= set(cell.get("inputs") or {}):
            out.append(f"{ident}: helps — её же входы, без которых дубль тоже получится")
        if not set((cell.get("tied") or {}).values()) <= set(cell.get("inputs") or {}):
            out.append(f"{ident}: tied — поле операции и её вход, о файле которого оно говорит")
        frame = cell.get("frame")
        if frame is not None and not (isinstance(frame, dict) and frame.get("what") in FRAMES and isinstance(frame.get("field"), str) and set(frame.get("of") or [None]) <= set((cell.get("inputs") or {}).get(frame.get("input"), ()))):
            out.append(f"{ident}: frame — field, input, what ({', '.join(FRAMES)}) и of: источники этого входа")
        seen.add(ident)
    for part in plan.get("parts", ()):
        if not part.get("id") or not part.get("title") or not part.get("cells") or not set(part["cells"]) <= seen:
            out.append(f"часть {part.get('id')!r}: нужны title и cells — ячейки сборки")
    for row in plan.get("saves", ()):
        for one in row["files"]:
            for ref in one["from"]:
                known(ref, f"saves {row['step']}")
    return out


@lru_cache(maxsize=8)
def plan_of(kind: str) -> Optional[Dict[str, Any]]:
    """How a thing of this kind is built, or None: then its page has no board."""
    path = PLANS / f"{kind}.json"
    if not re.fullmatch(r"[a-z][a-z_]{0,39}", kind or "") or not path.is_file():
        return None
    plan = json.loads(path.read_text(encoding="utf-8"))
    bad = problems(plan)
    if bad:
        raise ValueError(f"{path.name}: {'; '.join(bad)}")
    return plan


# ---------- what is kept ----------

def _file(companion: Path, thing: str) -> Path:
    return Path(companion) / "builds" / f"{thing}.json"


def _kept(companion: Path, thing: str) -> Dict[str, Any]:
    path = _file(companion, thing)
    data = _read_json(path, None)
    if data is None:
        if path.is_file() and path.stat().st_size:
            raise ValueError(f"Файл сборки builds/{thing}.json в папке спутника повреждён: восстанови его из копии или удали")
        return {"schema": SCHEMA, "thing": thing, "about": None, "inputs": {}, "cells": {}, "saved": {}}
    if data.get("schema") != SCHEMA:
        raise ValueError(f"Файл сборки builds/{thing}.json записан другой версией BuildBible")
    return data


@contextmanager
def _changing(companion: Path, thing: str) -> Iterator[Dict[str, Any]]:
    """The record of one build under a lock, written when the change is over without an error."""
    with file_lock(_file(companion, thing).with_suffix(".lock"), 30.0, "сборка"):
        data = _kept(companion, thing)
        yield data
        data["updated_at"] = _now()
        _write_json(_file(companion, thing), data)


def _of(companion: Path, name: Any) -> Tuple[Dict[str, Any], Dict[str, Any], str]:
    """The card, how such things are built and the id the build is kept under."""
    page = cards.page(companion, str(name or ""))
    plan = plan_of(page["card"]["kind"])
    if plan is None:
        raise ValueError(f"Для вида «{page['card']['kind_title']}» сборки пока нет")
    if not page["thing"]:
        raise ValueError("Сначала возьмите вещь в работу: сборка записывается за ней")
    return page["card"], plan, page["thing"]["id"]


def _cell(plan: Dict[str, Any], ident: Any) -> Dict[str, Any]:
    cell = next((c for c in plan["cells"] if c["id"] == ident), None)
    if cell is None:
        raise ValueError(f"В сборке нет части {ident!r}; есть: {', '.join(c['id'] for c in plan['cells'])}")
    return cell


# ---------- the files ----------

def _asset(companion: Path, ref: str) -> Dict[str, Any]:
    """A file kept as an asset: where the page takes it from and what it was called."""
    asset, _, sha = ref.partition("@") if isinstance(ref, str) else ("", "", "")
    if not jobs.ASSET_ID.fullmatch(asset) or not jobs.SHA.fullmatch(sha):
        raise ValueError("Файл сборки — asset@sha256: сначала загрузите его в BuildBible")
    path, meta = jobs._revision_file(companion, asset, sha), jobs.revision_meta(companion, asset, sha)
    return {"ref": ref, "sha": sha, "path": f"companion:{path.relative_to(Path(companion)).as_posix()}", "name": meta.get("name") or path.name}


def _there(companion: Path, ref: str) -> Optional[Dict[str, Any]]:
    """The same, or None when the file is gone from the disk: the rest of the board stands without it."""
    try:
        return _asset(companion, ref)
    except ValueError:
        return None


def _checked(companion: Path, by: str, ref: Any, place: Dict[str, Any]) -> Dict[str, Any]:
    """A file brought from outside or a take of another job, as an asset or a job output that fits this part or input of the plan."""
    kind = place["kind"]
    if isinstance(ref, str) and ref.startswith(jobs.JOB_INPUT):
        path, pin = jobs.job_output_file(companion, ref)
        file = {"ref": ref, "sha": pin["sha"], "path": f"companion:{path.relative_to(Path(companion)).as_posix()}", "name": path.name}
    else:
        file = _asset(companion, ref)
    if Path(file["path"]).suffix.lower() not in KINDS[kind]:
        raise ValueError(f"Сюда подходит {'картинка PNG, JPG или WebP' if kind == 'image' else 'модель GLB'}, а не {file['name']}")
    on_disk = Path(companion) / file["path"].partition(":")[2]
    packed = packed_by(facts.document(on_disk) or {}) if kind == "model" else ""
    if packed:
        raise ValueError(f"В файле {file['name']} сетка сжата ({packed}), прочитать её здесь нечем. Сохраните модель в GLB без сжатия и дайте этот файл")
    if place.get("bones") and facts.read(on_disk).get("bones") is False:
        raise ValueError(f"В файле {file['name']} нет костей, а сюда нужна модель со скелетом. Модель без скелета дайте на шаге раньше: программа сделает кости сама")
    return _without_controls(companion, by, file) if place.get("bones") else file


def _without_controls(companion: Path, by: str, file: Dict[str, Any]) -> Dict[str, Any]:
    """A model that has come with the controls of its rig stands on the board with the bones of its skin alone: every step after this one, and
    a game, has only them. The file that was brought stays as it is; the board keeps its own beside it."""
    from ..character import plain

    try:
        made = plain.plain((Path(companion) / file["path"].partition(":")[2]).read_bytes()) if file["name"].lower().endswith(".glb") else None
    except ImportError:     # the set that counts models is not here: nothing after this step would work either
        return file
    if made is None:
        return file
    sha = hashlib.sha256(made[0]).hexdigest()
    asset = f"bones-{sha[:16]}"
    try:
        return _asset(companion, f"{asset}@{sha}")
    except ValueError:
        jobs.add_asset_bytes(companion, by, asset, file["name"], made[0])
        return _asset(companion, f"{asset}@{sha}")


def _outputs(take: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """The files a take has made. One the owner approved is kept as an asset of its own; a take not judged yet is taken from its job.
    ``made`` is its place in the job whatever was said of it."""
    out = {}
    for name, made in (take.get("outputs") or {}).items():
        first = f"{jobs.JOB_INPUT}{take['job']}/{name}@{made['sha']}"
        out[name] = {"ref": take.get("kept", {}).get(name) or first, "made": first, "sha": made["sha"], "path": f"companion:jobs/{take['job']}/{made['file']}", "name": Path(made["file"]).name}
    return out


# ---------- the state ----------

def _takes(companion: Path, cell: Dict[str, Any], kept: Dict[str, Any], runs: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every take of a cell, the oldest first: those of its runs and the files brought for it by hand. A run takes one word on a take; what the
    owner has said after it is kept by the board and goes before."""
    out = []
    for run in kept.get("runs", ()):
        state = runs.get(run)
        for t in state["steps"][0]["takes"] if state else ():
            ident = f"{run}/{t['n']}"
            status = "cancelled" if state["stopped"] and t["status"] in pipelines.LIVE else t["status"]
            said = kept.get("said", {}).get(ident) or {"status": status, "comment": t.get("comment") or "", "at": t.get("verdict_at")}
            out.append({"id": ident, "status": said["status"], "by": t["by"], "at": t["at"], "job": t["job"], "files": _outputs(t), "params": t["params"],
                        "inputs": state["inputs"], "progress": t.get("progress"), "error": t.get("error"), "comment": said["comment"], "note": t.get("note") or "", "said_at": said["at"]})
    for i, g in enumerate(kept.get("given", ()), 1):
        file = _there(companion, g["ref"])
        out.append({"id": f"given/{i}", "status": g["status"] if file else "failed", "by": g["by"], "at": g["at"], "job": None, "files": {cell["output"]: file} if file else {}, "params": {},
                    "inputs": {}, "progress": None, "error": None if file else "Этого файла больше нет в папке BuildBible: дайте его снова", "comment": g.get("comment") or "", "note": g.get("note") or "", "said_at": g.get("said_at"), "given": True})
    return sorted(out, key=lambda t: t["at"])


def _current(takes: List[Dict[str, Any]], output: str) -> Optional[Dict[str, Any]]:
    """What the next cells take: the take approved last, else the latest one that waits for a word. A take made from what has changed since
    gives way to a fresh one: an approved skeleton of the old body is no skeleton of the new one."""
    have = [t for t in takes if output in t["files"]]
    for old in (False, True):
        some = [t for t in have if bool(t.get("stale")) is old]
        good = [t for t in some if t["status"] == "approved"]
        if good:
            return max(good, key=lambda t: (t["said_at"] or t["at"], t["at"]))
        waits = [t for t in some if t["status"] == "review"]
        if waits:
            return waits[-1]
    return None


def _found(plan: Dict[str, Any], held: Dict[str, Any], sources: List[str]) -> Optional[Dict[str, Any]]:
    """The first source that has something: ``{from, title, file, draft, stale}``. A part that is not needed gives nothing."""
    for ref in sources:
        where, _, name = ref.partition(".")
        if where == "input":
            file = held["inputs"].get(name)
            if file:
                return {"from": ref, "title": plan["inputs"][name]["title"], "file": file, "draft": False, "stale": False}
        else:
            now = held["cells"][where]["current"]
            if now and name in now["files"]:
                return {"from": ref, "title": held["cells"][where]["title"], "file": now["files"][name], "draft": now["status"] != "approved", "stale": bool(now["stale"])}
    return None


def _said(plan: Dict[str, Any], sources: List[str]) -> str:
    """What is missing, in words: «Тело, спереди» or «Исходная картинка»."""
    names = [plan["inputs"][r.partition(".")[2]]["title"] if r.startswith("input.") else _cell(plan, r.partition(".")[0])["title"] for r in sources]
    return " или ".join(f"«{n}»" for n in dict.fromkeys(names))


def _touched(take: Dict[str, Any]) -> str:
    """When somebody last wanted this take: it was made then, or the owner approved it."""
    return max(take["at"], (take["said_at"] or "") if take["status"] == "approved" else "")


def _held(companion: Path, plan: Dict[str, Any], kept: Dict[str, Any], state_dir: Optional[Path], start: bool) -> Dict[str, Any]:
    """The whole board as it is now, cell after cell: a cell reads only those above it."""
    wanted = [run for c in plan["cells"] for run in kept["cells"].get(c["id"], {}).get("runs", ()) if pipelines._file(companion, run).is_file()]
    runs = {r["id"]: r for r in pipelines.run_states(companion, wanted, state_dir, start=start)}
    held: Dict[str, Any] = {"inputs": {k: file for k, v in kept["inputs"].items() if k in plan["inputs"] and (file := _there(companion, v["ref"]))}, "cells": {}}
    stages, off = {s["id"]: s for s in plan["stages"]}, {}      # ``off``: a part that is not needed → since when
    for cell in plan["cells"]:
        mine = kept["cells"].get(cell["id"], {})
        takes = _takes(companion, cell, mine, runs)
        now = {name: _found(plan, held, sources) for name, sources in cell["inputs"].items()}
        for take in takes:
            other = {} if take.get("given") else {n: titles for n, found in now.items() if (titles := _changed(plan, cell, n, take["inputs"].get(n), found))}
            take["stale"] = [title for titles in other.values() for title in titles]
            take["loose"] = [f for f, n in (cell.get("tied") or {}).items() if n in other and (not now[n] or not str(take["inputs"].get(n)).endswith(now[n]["file"]["sha"]))]
        # a finished model that was brought makes the drawings and the mesh unnecessary, until something is made there by hand after it
        since = [kept["inputs"][i]["at"] for i in stages[cell["stage"]].get("skip_with", ()) if i in held["inputs"]] + ([off[cell["when"]]] if cell.get("when") in off else [])
        if mine.get("skip"):
            off[cell["id"]] = mine["skip"] if isinstance(mine["skip"], str) else FOREVER
        elif since and max(map(_touched, takes), default="") <= max(since):
            off[cell["id"]] = max(since)
        current = None if cell["id"] in off else _current(takes, cell["output"])
        lacks = [_said(plan, cell["inputs"][n]) for n, f in now.items() if f is None and n not in (*cell.get("optional", ()), *cell.get("helps", ()))]
        live = any(t["status"] in pipelines.LIVE for t in takes)
        last = takes[-1]["status"] if takes else ""
        state = "off" if cell["id"] in off else "work" if live else ("old" if current["stale"] else current["status"]) if current else last or "empty"
        held["cells"][cell["id"]] = {**{k: cell[k] for k in ("id", "stage", "title", "operation", "output", "kind")}, "row": cell.get("row", ""), "column": cell.get("column", ""), "must": bool(cell.get("must")),
                                     "look": cell.get("look", []), "remark": cell.get("remark", ""), "helps": cell.get("helps", []), "choose": cell.get("choose", []), "params": cell.get("params", {}), "tied": cell.get("tied", {}), "state": state, "skip": bool(mine.get("skip")), "takes": takes, "current": current, "lacks": lacks,
                                     "sources": {n: {**f, "file": f["file"]} for n, f in now.items() if f}}
    return held


def _changed(plan: Dict[str, Any], cell: Dict[str, Any], name: str, was: Optional[str], now: Optional[Dict[str, Any]]) -> List[str]:
    """The source of a take is of another content now, or is itself made of what has changed: approving it does not change its content, so the
    take stays fresh. A source it may do without counts also when it has come or has been taken away since; one that only ``helps`` does not: the
    take is as good as it was."""
    if was and now:
        return [] if was.rpartition("@")[2] == now["file"]["sha"] and not now["stale"] else [now["title"]]
    return [_said(plan, cell["inputs"][name]).strip("«»")] if name in cell.get("optional", ()) and bool(was) != bool(now) else []


def _check_key(operation: str, file: Dict[str, Any]) -> str:
    return f"build-check:{operation}:{file['sha']}"


def _checks(companion: Path, plan: Dict[str, Any], held: Dict[str, Any], state_dir: Optional[Path], start: bool, again: Optional[Dict[str, int]] = None) -> None:
    """The program looks over the latest takes by itself. The same file is never looked over twice: the job is named after its content. One that
    was cut short begins again by itself; one that failed or was stopped waits until it is asked for (``again``: which try it is by now).
    The latest take goes first: it is the one the owner is looking at, and a film of it takes a minute."""
    asked: List[Tuple[Dict[str, Any], str, str, int]] = []
    for cell in plan["cells"]:
        one = held["cells"][cell["id"]]
        ready = [t for t in one["takes"] if t["status"] in ("review", "approved", "rejected") and one["output"] in t["files"]]
        for take in {t["id"]: t for t in [*reversed(ready[-cell.get("checks_last", CHECKED):]), *([one["current"]] if one["current"] else [])]}.values():
            for operation in cell.get("checks", ()):
                op, file = jobs.find_operation(operation, state_dir), take["files"][one["output"]]
                if op is None or len(op.inputs) != 1:
                    continue
                try:
                    key = _check_key(operation, file)
                    first = (again or {}).get(key, 0)
                    for n in range(first, first + TRIES) if start else ():
                        made = jobs.start_job(companion, take["by"], operation, {op.inputs[0]: file.get("made") or file["ref"]}, {}, key=f"{key}:{n}" if n else key, background=True, state_dir=state_dir)
                        if made["status"] != "interrupted" or n == first + TRIES - 1:
                            asked.append((take, operation, made["id"], n))
                            break
                except (ValueError, jobs.Conflict) as exc:
                    take.setdefault("checks", {})[operation] = {"status": "failed", "error": str(exc)[:500]}
    states = jobs.job_states(companion, [job for _, _, job, _ in asked])
    for take, operation, job, n in asked:
        state = states.get(job)
        if state:
            files = {n: {"path": f"companion:jobs/{job}/{m['file']}", "name": Path(m["file"]).name} for n, m in state["outputs"].items()}
            take.setdefault("checks", {})[operation] = {"status": state["status"], "job": job, "try": n, "progress": state["progress"], "error": state["error"], "files": files, "report": _report(companion, job, state)}


def _report(companion: Path, job: str, state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    made = state["outputs"].get("report")
    return _told(Path(companion) / "jobs" / job / made["file"]) if made else None


def _told(path: Path) -> Optional[Dict[str, Any]]:
    return _read_json(path, None) if path.is_file() and path.stat().st_size <= REPORT_MAX else None


def _own_reports(companion: Path, held: Dict[str, Any]) -> None:
    """What an operation tells of its own work, when it writes a report beside the result: the latest takes and the one that goes on."""
    for one in held["cells"].values():
        some = [t for t in one["takes"] if "report" in t["files"]]
        for take in {t["id"]: t for t in [*some[-CHECKED:], *([one["current"]] if one["current"] in some else [])]}.values():
            take["report"] = _told(Path(companion) / take["files"]["report"]["path"].partition(":")[2])


def _stages(plan: Dict[str, Any], held: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Each stage with how it stands: ``done`` — everything it must give is approved, ``wait`` — a take waits for the owner's word, ``old`` — what
    it gives was made from what has changed since, ``given`` — it is passed by a file the person has brought, ``off`` — he does not need it."""
    out = []
    for stage in plan["stages"]:
        mine = [c for c in held["cells"].values() if c["stage"] == stage["id"]]
        must = [c for c in mine if c["must"]]
        states = [c["state"] for c in mine]
        given = [i for i in stage.get("skip_with", ()) if held["inputs"].get(i)]
        done = [c for c in must if c["state"] == "approved"]
        rest = [c for c in must if c["state"] not in ("approved", "off")]
        state = ("work" if "work" in states else "wait" if "review" in states else ("given" if given else "off") if all(s == "off" for s in states) else "old" if "old" in states else
                 "done" if not rest and (done or "approved" in states) else "off" if not rest and must else "back" if {"rejected", "failed"} & set(states) else "empty")
        out.append({k: stage.get(k) for k in ("id", "title", "about", "look", "rows", "columns")} | {"state": state, "cells": [c["id"] for c in mine], "ready": any(not c["lacks"] for c in mine), "given": given if state == "given" else []})
    return out


def _operations(plan: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    """What the page needs to offer a start: the fields a person may choose and why the operation cannot be started here, if it cannot."""
    out: Dict[str, Dict[str, Any]] = {}
    for name in dict.fromkeys([c["operation"] for c in plan["cells"]] + [k for c in plan["cells"] for k in c.get("checks", ())]):
        op = jobs.find_operation(name, state_dir)
        if op is None:
            out[name] = {"title": name, "problem": "Этой операции ещё нет в BuildBible", "fields": {}}
            continue
        asked = {f for c in plan["cells"] if c["operation"] == name for f in c.get("choose", ())}
        fields = op.params.model_json_schema().get("properties", {}) if asked else {}
        if "engine" in asked and fields.get("engine"):      # what an engine cannot read here now, and why
            blind = {e: found for e in fields["engine"].get("enum", ()) if (found := engines.unread(name, e, state_dir))}
            fields["engine"] = {**fields["engine"], "enum_unread": blind}
        out[name] = {"title": op.title, "problem": jobs._problem(op), "fields": {f: fields[f] for f in fields if f in asked}}
    return out


def about_of(card: Dict[str, Any]) -> str:
    """How the thing looks, in the words of its card: it goes into every drawing, so it is short."""
    fields = {f["id"]: f.get("value") for g in card["groups"] for f in g["fields"]}
    words = next((v for v in (fields.get("look"), fields.get("build"), fields.get("summary"), card.get("idea")) if isinstance(v, str) and v.strip()), "")
    line = " ".join(words.split())
    return line if len(line) <= ABOUT_MAX else line[:ABOUT_MAX].rsplit(" ", 1)[0].rstrip(" ,;:—-")


def read(companion: Path, name: Any, state_dir: Optional[Path] = None, *, start: bool = True, patience: float = 0.0) -> Dict[str, Any]:
    """The board of one thing. ``start``: checks that are missing begin, as an approved take of a pipeline goes on when it is read.
    ``patience``: as in ``_go``."""
    companion = Path(companion)
    card, plan, thing = _of(companion, name)
    if start:
        _go(companion, plan, thing, state_dir, patience)
    kept = _kept(companion, thing)
    held = _held(companion, plan, kept, state_dir, start)
    _checks(companion, plan, held, state_dir, start, kept.get("again"))
    _own_reports(companion, held)
    for cell in plan["cells"]:
        held["cells"][cell["id"]]["card"] = _from_card(cell, card)
    stages = _stages(plan, held)
    return {"thing": thing, "name": card["name"], "title": plan["title"], "about": kept["about"] if kept["about"] is not None else about_of(card), "own_about": kept["about"] is not None, "height": _of_card(card, "height"),
            "inputs": {k: {**{x: v[x] for x in ("title", "kind", "from")}, "file": held["inputs"].get(k), "lost": k in kept["inputs"] and k not in held["inputs"]} for k, v in plan["inputs"].items()},
            "stages": stages, "parts": [{**part, "on": not all(held["cells"][c]["skip"] for c in part["cells"])} for part in plan.get("parts", ())], "now": next((s["id"] for s in stages if s["state"] not in ("done", "off", "given")), stages[-1]["id"]), "cells": held["cells"], "operations": _operations(plan, state_dir),
            "saved": kept["saved"], "save": _to_save(plan, held, kept), "go": kept.get("go"), "updated_at": kept.get("updated_at")}


# ---------- what is done ----------

def set_input(companion: Path, by: str, name: Any, which: Any, ref: Any) -> str:
    """The picture or the model the build begins with; ``ref`` empty takes it away. An agent does not replace what the owner brought."""
    _, plan, thing = _of(companion, name)
    if which not in plan["inputs"]:
        raise ValueError(f"Вход сборки — один из: {', '.join(plan['inputs'])}")
    file = _checked(companion, by, ref, plan["inputs"][which]) if ref else None
    if file and file["ref"].startswith(jobs.JOB_INPUT):
        raise ValueError("Вход сборки хранится файлом: сохраните результат задания в BuildBible")
    with _changing(companion, thing) as data:
        was = data["inputs"].get(which)
        if by != OWNER and was and was["by"] == OWNER:
            raise PermissionError(f"«{plan['inputs'][which]['title']}» выбрал владелец: заменить может только он")
        if file:
            data["inputs"][which] = {"ref": file["ref"], "by": by, "at": _now()}
        else:
            data["inputs"].pop(which, None)
    _record(companion, by, "build_input", None, f"{plan['inputs'][which]['title']}: {file['name'] if file else 'убрано из сборки'}", ref=thing)
    return thing


def set_about(companion: Path, by: str, name: Any, text: Any) -> str:
    """How the thing looks, for the drawings; None goes back to the words of the card."""
    _, _, thing = _of(companion, name)
    if text is not None and (not isinstance(text, str) or len(text.strip()) > ABOUT_MAX):
        raise ValueError(f"Описание внешности — до {ABOUT_MAX} знаков: оно уходит в каждый рисунок")
    with _changing(companion, thing) as data:
        data["about"] = " ".join(text.split()) if text is not None else None
    return thing


def _of_card(card: Dict[str, Any], field: str) -> Any:
    return next((f.get("value") for g in card["groups"] for f in g["fields"] if f["id"] == field), None)


def _from_card(cell: Dict[str, Any], card: Dict[str, Any]) -> Dict[str, Any]:
    """What the card knows for this cell: ``{a field of the operation: the value of the card}``."""
    return {k: v for k, v in ((k, _of_card(card, field)) for k, field in (cell.get("card") or {}).items()) if v not in (None, "")}


def _say(kept: Dict[str, Any], card: Dict[str, Any], shown: bool) -> str:
    """The words about the thing for a drawing. ``shown``: there is a picture it is drawn from. The card may tell of other clothes than those on
    the picture, and an engine would draw both; what was written on the board itself is said for this drawing."""
    return kept["about"] if kept["about"] is not None else "" if shown else about_of(card)


def _frame(companion: Path, cell: Dict[str, Any], sources: Dict[str, Any]) -> Dict[str, str]:
    """The field that tells the engine which part of the picture to look at. An engine that sees a whole figure draws a whole figure, whatever it is told."""
    frame = cell.get("frame")
    source = sources.get(frame["input"]) if frame else None
    if not source or source["from"] not in frame["of"]:
        return {}
    from ..character import heads

    try:
        box = heads.box(Path(companion) / source["file"]["path"].partition(":")[2])
    except ValueError as exc:
        raise ValueError(f"«{source['title']}»: {exc}") from exc
    return {frame["field"]: " ".join(map(str, box)) if box else ""}


def _filled(cell: Dict[str, Any], about: str, card: Dict[str, Any]) -> Dict[str, Any]:
    """The parameters of the plan with what the card knows (``card``: a field of the operation → a field of the card) and with the words
    about the thing put into its description."""
    params = dict(cell.get("params") or {})
    params.update(_from_card(cell, card))
    prompt = cell.get("prompt")
    if prompt:
        about = about.strip()
        params[prompt["field"]] = " ".join(prompt["text"].replace("{about}", about + ("" if not about or about[-1] in ".!?" else ".")).split())
    return params


def _settings(companion: Path, cell: Dict[str, Any], kept: Dict[str, Any], card: Dict[str, Any], one: Dict[str, Any], params: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]],
              fix: Optional[str], state_dir: Optional[Path]) -> Tuple[Dict[str, Any], List[str]]:
    """What the next take is made with, and which of it was said by hand instead of the plan. What was chosen for the take ``after`` which it comes
    holds, places on a model that is another by now do not. What the plan, the card and the words about the thing say is said anew: they may have
    changed since. ``fix``: his remark, it goes after his remarks of before; the variant is another then."""
    shown = any(s["file"]["name"].lower().endswith(tuple(KINDS["image"])) for s in one["sources"].values())
    fresh = {**_filled(cell, _say(kept, card, shown), card), **_frame(companion, cell, one["sources"])}
    was = {k: v for k, v in after["params"].items() if k not in after["loose"]} if after else {}
    chosen, params = cell.get("choose", ()), dict(params or {})
    own = [k for k in (kept["cells"].get(cell["id"], {}).get("own", {}).get(after["id"].rpartition("/")[0], ()) if after else ()) if k in was]
    again = {k: v for k, v in fresh.items() if k not in was or k in cell.get("card", ()) or k not in (*chosen, *own)}
    out, remark = {**was, **again}, cell.get("remark", "")
    if remark in again and isinstance(was.get(remark), str):
        out[remark] += "".join(was[remark].partition(FIX)[1:])
    if fix is not None:
        op = jobs.find_operation(cell["operation"], state_dir)
        fields = op.params.model_json_schema().get("properties", {}) if op else {}
        if remark and fix and remark not in params:
            most, tail = fields.get(remark, {}).get("maxLength") or 1000, FIX + fix
            said = str(out.get(remark) or "")
            out[remark] = said if said.endswith(tail) else (said[:max(0, most - len(tail))] + tail)[:most]
        if "seed" in fields and isinstance(was.get("seed"), int):
            out["seed"] = was["seed"] + 1
    return {**out, **params}, sorted({*own, *(k for k in params if k not in chosen)} - {"seed"})


def _needed(by: str, cell: Dict[str, Any], kept: Dict[str, Any]) -> None:
    """The owner takes his «not needed» back by working on the part himself; an agent does not do it for him."""
    if by != OWNER and kept["cells"].get(cell["id"], {}).get("skip"):
        raise PermissionError(f"«{cell['title']}» не нужна: так решил владелец. Вернуть её может только он")


def _outgrown(cell: Dict[str, Any], runs: List[str], takes: List[Dict[str, Any]]) -> List[str]:
    """The runs a cell forgets to have room for one more: those that gave nothing, then those he sent back, the oldest first."""
    over = len(runs) - RUNS + 1
    if over <= 0:
        return []
    of: Dict[str, List[str]] = {r: [] for r in runs}
    for t in takes:
        of.get(t["id"].rpartition("/")[0], []).append(t["status"])
    worth = {r: 0 if set(said) <= set(NOTHING) else 1 if set(said) <= {*NOTHING, "rejected"} else 2 for r, said in of.items()}
    free = sorted((r for r in runs if worth[r] < 2), key=lambda r: worth[r])[:over]
    if len(free) < over:
        raise ValueError(f"У части «{cell['title']}» уже {RUNS} дублей ждут оценки или приняты: сначала отклоните лишние")
    return free


def run(companion: Path, by: str, name: Any, ident: Any, params: Any = None, state_dir: Optional[Path] = None, *, after: Optional[Dict[str, Any]] = None, fix: Optional[str] = None) -> str:
    """One more take of a cell, from what its sources have now; ``after`` and ``fix`` — as in ``_settings``."""
    companion = Path(companion)
    if params is not None and not isinstance(params, dict):
        raise ValueError("params — поля операции")
    card, plan, thing = _of(companion, name)
    cell, kept = _cell(plan, ident), _kept(companion, thing)
    _needed(by, cell, kept)
    held = _held(companion, plan, kept, state_dir, False)
    one = held["cells"][cell["id"]]
    if one["lacks"]:
        raise ValueError(f"{cell['title']}: сначала нужно {', '.join(one['lacks'])}")
    gone = _outgrown(cell, kept["cells"].get(cell["id"], {}).get("runs", []), one["takes"])
    settings, own = _settings(companion, cell, kept, card, one, params, after, fix, state_dir)
    unread = engines.unread(cell["operation"], settings.get("engine"), state_dir)       # the take remembers only what it is made from
    made = pipelines.start_gated(companion, by, cell["operation"], {n: s["file"]["ref"] for n, s in one["sources"].items() if n not in unread}, settings,
                                 title=f"{card['name']}: {cell['title'].lower()}", state_dir=state_dir, thing=thing)
    with _changing(companion, thing) as data:
        mine = data["cells"].setdefault(cell["id"], {})
        mine["runs"] = [r for r in mine.get("runs", ()) if r not in gone] + [made["id"]]
        mine["said"] = {t: word for t, word in mine.get("said", {}).items() if t.rpartition("/")[0] not in gone}
        mine["own"] = {r: names for r, names in {**mine.get("own", {}), made["id"]: own}.items() if names and r not in gone}
        mine.pop("skip", None)
    return thing


def give(companion: Path, by: str, name: Any, ident: Any, ref: Any, note: Any = "") -> str:
    """A file made elsewhere stands in a cell as a take: the owner's own is approved by being brought, an agent's waits for his word."""
    _, plan, thing = _of(companion, name)
    cell = _cell(plan, ident)
    _needed(by, cell, _kept(companion, thing))
    file = _checked(companion, by, ref, cell)
    if file["ref"].startswith(jobs.JOB_INPUT):
        raise ValueError("Сначала сохраните результат задания в BuildBible: дубль сборки хранится файлом")
    note = _words(note)
    with _changing(companion, thing) as data:
        mine = data["cells"].setdefault(cell["id"], {})
        mine.setdefault("given", []).append({"ref": file["ref"], "by": by, "at": _now(), "note": note, **({"status": "approved", "said_at": _now()} if by == OWNER else {"status": "review"})})
        mine.pop("skip", None)
    _record(companion, by, "build_given", None, f"{cell['title']}: файл {file['name']}", ref=thing)
    return thing


def skip(companion: Path, name: Any, ident: Any, on: Any) -> str:
    """The owner does not need this cell, or needs it again; ``ident`` may also be a part of the plan, «head», which is several of them."""
    _, plan, thing = _of(companion, name)
    part = next((p for p in plan.get("parts", ()) if p["id"] == ident), None)
    cells = part["cells"] if part else [_cell(plan, ident)["id"]]
    with _changing(companion, thing) as data:
        for one in cells:
            mine = data["cells"].setdefault(one, {})
            mine.pop("skip", None)
            if on:
                mine["skip"] = _now()
    return thing


def _words(text: Any) -> str:
    text = str(text or "").strip()
    if len(text) > NOTE_MAX:
        raise ValueError(f"Замечание длиннее {NOTE_MAX} знаков")
    return text


def verdict(companion: Path, name: Any, ident: Any, take: Any, value: Any, comment: Any = "", again: Any = False, params: Any = None, state_dir: Optional[Path] = None) -> str:
    """The owner's word on one take. «Переделать» with ``again`` makes the next one at once: his remark goes into the description where the
    cell has one, and the variant is another, or the same numbers would draw the same picture (``_settings``). When what the take was made from has changed
    since, or he has already said his word on it, the next one is a run of its own from what is there now. He may change his mind: his last word
    holds."""
    companion = Path(companion)
    if value not in VERDICTS:
        raise ValueError("Оценка — approved или rejected")
    if params is not None and not isinstance(params, dict):
        raise ValueError("params — поля операции")
    card, plan, thing = _of(companion, name)
    cell, comment, again = _cell(plan, ident), _words(comment), bool(again) and value == "rejected"
    whole = _kept(companion, thing)
    kept = whole["cells"].get(cell["id"], {})
    where, _, n = str(take or "").rpartition("/")
    if not n.isdigit():
        raise ValueError("Назовите дубль")
    if where == "given":
        if not 1 <= int(n) <= len(kept.get("given", ())):
            raise ValueError("Такого дубля нет")
        if again:
            run(companion, OWNER, name, ident, params, state_dir, fix=comment)
        with _changing(companion, thing) as data:
            given = data["cells"][cell["id"]]["given"]
            given[int(n) - 1].update(status=value, comment=comment, said_at=_now())
        _told_word(companion, cell, value, comment, thing)
        return thing
    if where not in kept.get("runs", ()):
        raise ValueError("Такого дубля нет")
    state = pipelines.run_state(companion, where, state_dir, start=False)
    now = next((t for t in state["steps"][0]["takes"] if t["n"] == int(n)), None)
    if now is None:
        raise ValueError("Такого дубля нет")
    one = _held(companion, plan, whole, state_dir, False)["cells"][cell["id"]]
    seen = next(t for t in one["takes"] if t["id"] == take)
    if seen["status"] not in ("review", *VERDICTS):
        raise ValueError("Оценить можно только готовый дубль")
    first = now["status"] == "review" and not state["stopped"]      # the run itself still waits for his word
    straight = again and first and not seen["stale"]
    edits, own = _settings(companion, cell, whole, card, one, params, seen, comment, state_dir) if straight else (None, [])
    if again and not straight:
        run(companion, OWNER, name, ident, params, state_dir, after=seen, fix=comment)
    if first:
        pipelines.verdict(companion, where, pipelines.GATED_STEP, int(n), value, comment, again=straight, edits=edits, state_dir=state_dir)
        if own:
            with _changing(companion, thing) as data:
                data["cells"][cell["id"]].setdefault("own", {})[where] = own
        return thing
    with _changing(companion, thing) as data:
        data["cells"][cell["id"]].setdefault("said", {})[take] = {"status": value, "comment": comment, "at": _now()}
    _told_word(companion, cell, value, comment, thing)
    return thing


def _told_word(companion: Path, cell: Dict[str, Any], value: str, comment: str, thing: str) -> None:
    _record(companion, OWNER, "build_verdict", None, f"{cell['title']}: {'принято' if value == 'approved' else 'переделать'}" + (f". {comment}" if comment else ""), ref=thing)


def stop(companion: Path, by: str, name: Any, ident: Any) -> str:
    """Stop what is being made in a cell now. An agent stops only what it has started itself."""
    companion = Path(companion)
    _, plan, thing = _of(companion, name)
    cell = _cell(plan, ident)
    live = {}
    for one in _kept(companion, thing)["cells"].get(cell["id"], {}).get("runs", ()):
        whose = [t["by"] for t in pipelines.run_state(companion, one, start=False)["steps"][0]["takes"] if t["status"] in pipelines.LIVE]
        if whose:
            live[one] = by == OWNER or set(whose) == {by}
    if live and not any(live.values()):
        raise PermissionError(f"«{cell['title']}» запустил не ты: остановить может тот, кто запустил, или владелец")
    for one in (r for r, mine in live.items() if mine):
        pipelines.stop(companion, by, one)
    return thing


def check(companion: Path, name: Any, ident: Any, take: Any, operation: Any, state_dir: Optional[Path] = None) -> str:
    """Look a take over once more: the program was stopped at it, or it has failed. One that has ended well is not done twice."""
    companion = Path(companion)
    _, plan, thing = _of(companion, name)
    cell, kept = _cell(plan, ident), _kept(companion, thing)
    if operation not in cell.get("checks", ()):
        raise ValueError(f"Осмотр этой части — один из: {', '.join(cell.get('checks', ())) or 'его здесь нет'}")
    held = _held(companion, plan, kept, state_dir, False)
    _checks(companion, plan, held, state_dir, True, kept.get("again"))
    one = next((t for t in held["cells"][cell["id"]]["takes"] if t["id"] == take), None)
    was = ((one or {}).get("checks") or {}).get(operation)
    if was is None:
        raise ValueError("Этот дубль программа не осматривает: только последние и тот, что идёт дальше")
    if "try" in was and was["status"] in jobs.TERMINAL and not was["report"]:
        with _changing(companion, thing) as data:
            data.setdefault("again", {})[_check_key(operation, one["files"][cell["output"]])] = was["try"] + 1
    return thing


# ---------- to the end by itself ----------

def _next(plan: Dict[str, Any], held: Dict[str, Any], told: str = "", again: Iterable[str] = ()) -> Tuple[Optional[Dict[str, Any]], str]:
    """The part a build that goes by itself makes now, or why it stands: (cell, why). Both empty: everything is made, or something is being made.
    ``told``: when it was told to go; a take that had given nothing before that is tried again if it had ended so (``again``)."""
    for cell in plan["cells"]:
        one = held["cells"][cell["id"]]
        if one["state"] == "work":
            return None, ""
        if not (cell.get("must") or cell.get("go")) or one["state"] == "off":
            continue
        last = one["takes"][-1] if one["takes"] else None
        if one["current"] and not one["current"]["stale"]:
            continue
        if last and not last["stale"] and last["status"] in ("rejected", *NOTHING) and not (last["status"] in again and last["at"] < told):
            return None, f"{cell['title']}: {'не получилось. ' + (last['error'] or '') if last['status'] == 'failed' else 'дубль отклонён' if last['status'] == 'rejected' else 'остановлено'}".rstrip(". ")
        if one["lacks"]:
            return None, f"{cell['title']}: сначала нужно {', '.join(one['lacks'])}"
        return cell, ""
    return None, ""


def _paid(operation: str, state_dir: Optional[Path]) -> Dict[str, str]:
    """The engines of an operation that cost money: a build that goes by itself never spends it."""
    op = jobs.find_operation(operation, state_dir)
    return ((op.params.model_json_schema().get("properties", {}) if op else {}).get("engine") or {}).get("enum_paid") or {}


def _go(companion: Path, plan: Dict[str, Any], thing: str, state_dir: Optional[Path], patience: float = 0.0) -> None:
    """A build told to go to its end makes the next part as soon as the one before is there. It approves nothing: every take waits for the
    owner. It stops by itself at the first part that has not come out. ``patience``: how long to wait for another who is at it, seconds. A page
    asks again soon and does not wait. The end of a job is told once: the one who is at it may have looked before that end, so it is waited for."""
    if not (_kept(companion, thing).get("go") or {}).get("on"):
        return
    try:
        with file_lock(_file(companion, thing).with_suffix(".go"), patience, "сборка"):   # the page and the end of a job come here at once
            kept = _kept(companion, thing)
            if not (kept.get("go") or {}).get("on"):
                return
            held = _held(companion, plan, kept, state_dir, True)
            by = kept["go"]["by"]
            cell, why = _next(plan, held, kept["go"].get("at") or "", NOTHING if by == OWNER else NOTHING[:1])      # what the owner has stopped an agent does not begin anew
            if cell:
                last = next(iter(held["cells"][cell["id"]]["takes"][-1:]), None)
                try:
                    if last and last["params"].get("engine") in _paid(cell["operation"], state_dir):
                        raise ValueError("прошлый дубль сделан платным движком, такой запускается только своей кнопкой")
                    run(companion, by, thing, cell["id"], None, state_dir, after=last)
                    return
                except TimeoutError:        # somebody else writes: the next look at the board goes on
                    raise
                except (ValueError, OSError) as exc:
                    why = f"{cell['title']}: {exc}"
            elif not why and any(c["state"] == "work" for c in held["cells"].values()):
                return
            with _changing(companion, thing) as data:
                data["go"] = {**data["go"], "on": False, "why": why[:500], "ended_at": _now()}
    except TimeoutError:
        return


def go(companion: Path, by: str, name: Any, on: Any) -> str:
    """Make everything that is not there yet, one part after another, or stop doing so; what is being made now is finished either way. What the
    owner has told to go an agent does not stop."""
    _, _, thing = _of(companion, name)
    with _changing(companion, thing) as data:
        was = data.get("go") or {}
        if not on and by != OWNER and was.get("on") and was["by"] == OWNER:
            raise PermissionError("Сборку пустил владелец: остановить её может только он")
        begins = bool(on) and not was.get("on")
        if begins:
            data["go"] = {"on": True, "by": by, "at": _now()}
        elif not on:
            data["go"] = {**was, "on": False, "why": "", "ended_at": _now()}
    if begins:
        _record(companion, by, "build_go", None, "Сборка идёт до конца сама; оценка дублей остаётся за владельцем", ref=thing)
    return thing


def _on_job_finished(companion: Path, job: str) -> None:
    """A part has come out: the build goes on and the program looks the part over at once, whether or not somebody has the page open."""
    origin = (_read_json(Path(companion) / "jobs" / job / "manifest.json", {}) or {}).get("origin") or {}
    thing = origin.get("thing")
    if origin.get("pipeline_run") and isinstance(thing, str) and re.fullmatch(r"t-[0-9a-f]{8}", thing) and _file(companion, thing).is_file():
        read(companion, thing, engines._STATE, patience=60.0)


jobs.FINISH_LISTENERS.append(_on_job_finished)


# ---------- into the card ----------

def _to_save(plan: Dict[str, Any], held: Dict[str, Any], kept: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What is approved here and not yet in the card of the thing, by the step of its way it closes. The first source that is needed speaks for
    the file: while a head is not on its body yet the body alone is no mesh of the character. What was made of the old goes nowhere."""
    of = lambda refs: sorted(r.rpartition("@")[2] for r in refs)  # noqa: E731
    out = []
    for row in plan.get("saves", ()):
        files = []
        for one in row["files"]:
            for ref in one["from"]:
                where, _, output = ref.partition(".")
                cell = held["cells"][where]
                if cell["state"] == "off":
                    continue
                now = cell["current"]
                if now and now["status"] == "approved" and not now["stale"] and output in now["files"]:
                    files.append({"role": one["role"], "ref": now["files"][output]["ref"], "title": cell["title"]})
                break
        if files and of(f["ref"] for f in files) != of(kept["saved"].get(row["step"], {}).get("refs", ())):
            out.append({"step": row["step"], "files": files})
    return out


def _source(ref: str) -> str:
    """The very version that was approved, as a package names it."""
    return ref if ref.startswith(jobs.JOB_INPUT) else f"asset:{ref}"


def save(companion: Path, name: Any, whose: Any = None, state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """The owner puts everything he has approved into the card: a package of the thing, accepted at once, for each step it closes. When nobody has
    said yet whose a file brought from outside is, nothing is saved and the answer asks (``asks``: sha and name); ``whose`` — {sha: {origin,
    license, source}} — is what he says. ``problem``: a package that is in the card but could not be accepted there."""
    companion = Path(companion)
    _, plan, thing = _of(companion, name)
    kept = _kept(companion, thing)
    todo = _to_save(plan, _held(companion, plan, kept, state_dir, False), kept)
    if not todo:
        raise ValueError("Новых принятых частей нет: в карточке уже всё, что принято здесь")
    asks = packages.whose(companion, [_source(f["ref"]) for row in todo for f in row["files"]], whose, state_dir=state_dir)
    if asks:
        return {"saved": [], "asks": asks}
    out = []
    for row in todo:
        made = packages.save(companion, OWNER, thing, row["step"], [{"from": _source(f["ref"]), "role": f["role"]} for f in row["files"]],
                             text="Принято на доске сборки", accept=True, state_dir=state_dir)
        if not made.get("problem"):
            with _changing(companion, thing) as data:
                data["saved"][row["step"]] = {"version": made["version"], "refs": [f["ref"] for f in row["files"]], "at": _now()}
        out.append({"step": row["step"], "version": made["version"], "files": [f["title"] for f in row["files"]], "problem": made.get("problem")})
    return {"saved": out}
