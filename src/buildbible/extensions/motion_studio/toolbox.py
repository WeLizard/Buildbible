"""Every instrument of the workshop in one list (``pack/toolbox.json``): what gives a movement, what corrects it, what a
part of it is made with — and what is not here, with the reason. The state is told honestly: a program that is not on
this computer, one that waits for a person's word and one that was looked at and not taken are in the same list.

A person's own programs, which no pack can know, are added the same way in ``<state>/workbench/motion-toolbox.json``:
``{"groups": [{"id": "words", "tools": [...]}]}``; ``"open": "tool:<id>"`` opens another tool of the Studio.
"""
from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

PACK = Path(__file__).parent / "pack" / "toolbox.json"
OWN = Path("workbench") / "motion-toolbox.json"
FOLDER = [{"key": "dir", "label": "Папка программы", "placeholder": "где она стоит на этом компьютере"}]


@lru_cache(maxsize=1)
def groups() -> List[Dict[str, Any]]:
    return json.loads(PACK.read_text(encoding="utf-8"))["groups"]


def _own(state_dir: Optional[Path]) -> Dict[str, List[Dict[str, Any]]]:
    """The programs a person added by hand, by the group they belong to. A broken file adds nothing."""
    if state_dir is None or not (Path(state_dir) / OWN).is_file():
        return {}
    try:
        kept = json.loads((Path(state_dir) / OWN).read_text(encoding="utf-8-sig"))["groups"]
        return {str(g["id"]): [t for t in g["tools"] if all(isinstance(t.get(k), str) for k in ("id", "title", "gives"))] for g in kept}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("Свой список инструментов движения не прочитан: %s", exc)
        return {}


def _plain(engine: Dict[str, Any]) -> str:
    """What an engine lacks, for a person: the settings by their names on the screen, without the command for a terminal."""
    says = re.sub(r"\s*\(buildbible runtime set [^)]*\)", "", str(engine["problem"]))
    if says.startswith("не заданы "):
        names = {f["key"]: f.get("label") or f.get("title") or f["key"] for f in engine.get("fields", []) if isinstance(f, dict) and f.get("key")}
        says = "Не указано: " + ", ".join(names.get(k, k) for k in says.removeprefix("не заданы ").split(", "))
    return says[:1].upper() + says[1:]


def _state(tool: Dict[str, Any], runtimes: Dict[str, Dict[str, Any]], engines: Dict[str, Dict[str, Any]], stages: Dict[str, Dict[str, Any]], atlas: Dict[str, Any], library: Dict[str, Any]) -> Dict[str, Any]:
    ask = lambda source: ("ready", "") if source.get("ready") else ("off", str(source.get("detail") or source.get("hint") or ""))  # noqa: E731
    for state in ("no", "later", "wait"):
        if tool.get(state):
            return {"state": state, "says": tool[state]}
    if tool.get("engine"):
        engine = engines.get(tool["engine"])
        state, says = ("absent", "Движок не описан в этой сборке") if engine is None else ("off", _plain(engine)) if engine.get("problem") else ("ready", "")
    elif tool.get("stage"):
        state, says = ask(stages.get(tool["stage"]) or {})
    elif tool.get("atlas"):
        state, says = ask(atlas)
    elif tool.get("library"):
        state, says = ask(library)
    elif tool.get("runtime"):
        folder = str((runtimes.get(tool["runtime"]) or {}).get(tool.get("place", "dir")) or "").strip()
        state, says = ("absent", "Папка программы не указана") if not folder else ("ready", "") if Path(folder).is_dir() else ("off", f"Папка не найдена: {folder}")
        return {"state": state, "says": says, "runtime_key": tool["runtime"], "runtime_fields": tool.get("fields", FOLDER)}
    else:
        state, says = "ready", ""
    return {"state": state, "says": says}


def describe(status: Dict[str, Any], slots: Dict[str, Dict[str, Any]], state_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The list with the state of every instrument, computed from what the workshop already knows of itself."""
    engines = {f"{slot_id}/{e['id']}": e for slot_id, slot in slots.items() for e in slot.get("engines", [])}
    stages = {f"{step}/{p['id']}": p for step, rows in (status.get("stages") or {}).items() for p in rows if isinstance(p, dict) and p.get("id")}
    known = (status.get("runtimes") or {}, engines, stages, status.get("atlas") or {}, status.get("clip_library") or {})
    own = _own(state_dir)
    return [{**{k: g[k] for k in ("id", "title", "about")},
             "tools": [{**{k: t[k] for k in ("id", "title", "gives", "picture", "bodies", "open", "ask", "link", "engine") if k in t}, **_state(t, *known)} for t in [*g["tools"], *own.get(g["id"], [])]]} for g in groups()]
