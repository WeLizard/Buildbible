"""«План мира»: a place from above, its houses inside, their edits and the way back to the engine (V-22, V-146).

The maps of scenes and their edits are read and written by the Studio's own addresses (``server/world_routes.py`` over
``onboarding/world_map.py``), agents use the same through ``world_maps``, ``world_map``, ``world_edits`` and ``world_save_edits``.
The plans of houses (``world_plan/plan.py``) and the check of who gets where (``check.py``, ``outdoors.py``) are the actions
of this tool, for the page and for an agent alike.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from ...onboarding import jobs, world_map as wm
from ..world_plan import check, outdoors, plan, solid
from .folders import GUIDES, project_folders

TOOL = "world"
UI_DIR = Path(__file__).resolve().parents[1] / "world_plan" / "ui"

_STATE: Optional[Path] = None


def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    try:
        return _action(name, payload, state_dir)
    except wm.EditsConflict as exc:   # the page puts the two together and saves again
        raise jobs.Conflict(str(exc)) from None


def _action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    product, companion = project_folders(state_dir if state_dir is not None else _STATE, payload.get("project"))
    map_id, house = payload.get("map"), payload.get("house")
    if name == "houses":
        return {"houses": plan.houses(product, companion, map_id, bool(payload.get("fresh")))}
    if name == "house":
        return plan.opened(product, companion, map_id, house)
    if name == "house_save":
        who = f"agent:{payload['author']}" if payload.get("author") else "owner"
        return plan.save(product, companion, map_id, house, payload.get("changes"), payload.get("base"), who, payload.get("title") or "")
    if name == "check":
        return _check(product, companion, map_id, house, payload)
    if name == "solids":
        now, edits, samples = _asked(product, companion, map_id, house, payload)
        return {"house": house, "solids": solid.solids(now, edits, samples) if house else solid.outside(_district(product, companion, map_id, now, edits, samples)[0])}
    raise ValueError(f"Неизвестное действие: {name}")


def _asked(product: Optional[Path], companion: Path, map_id: str, house: Optional[str], payload: Dict[str, Any]):
    """The plan of a house and the edits of the map as the page has them: what is not saved yet comes with the question."""
    folder = wm.map_dir(companion, map_id)
    edits = wm.check_edits({"edits": payload["edits"]})["edits"] if payload.get("edits") is not None else wm.read_edits(companion, map_id)[0]["edits"]
    dump = wm.read_dump(folder / wm.DUMP) if (folder / wm.DUMP).is_file() else {}
    samples = {str(c.get("id")): c for c in dump.get("catalog") or []}
    if not house:
        return dump, edits, samples
    got = plan.opened(product, companion, map_id, house)
    changes = plan.check_changes(payload["changes"]) if payload.get("changes") is not None else got["changes"]
    return dict(plan.merged(got["plan"], changes), title=got["title"]), edits, samples


def _check(product: Optional[Path], companion: Path, map_id: str, house: Optional[str], payload: Dict[str, Any]) -> Dict[str, Any]:
    """Who gets where: in a house, or from the street to every house."""
    masks, route = payload.get("masks", True) is not False, payload.get("route")
    if route is not None and not isinstance(route, dict):
        raise ValueError("route — {from: откуда, to: куда}")
    got, edits, samples = _asked(product, companion, map_id, house, payload)
    if house:
        return {"house": house, "title": got["title"], **check.check_house(got, edits, samples, route, masks)}
    district, bodies, titles = _district(product, companion, map_id, got, edits, samples)
    return {"house": "", "title": "Район", **outdoors.check_district(district, bodies, district.bounds, titles, route, masks)}


def _district(product: Optional[Path], companion: Path, map_id: str, dump: Dict[str, Any], edits: List[Dict[str, Any]], samples: Dict[str, Any]):
    """The district with the edits done, those who walk it and the names of its houses."""
    if not dump:
        raise wm.WorldError("У карты нет выгрузки сцены: проверять район не по чему")
    bodies, inside, outside, titles = [], set(), [], {}
    for h in plan.houses(product, companion, map_id):
        if h.get("error"):
            continue
        now = plan.full(product, companion, map_id, h["house"])
        titles[h["house"]] = h["title"]
        bodies = bodies or [b for b in now["bodies"] if b.get("height") and b.get("width")]
        roofed = {v["id"] for v in now["levels"] if v.get("walls")}
        for t in check.standing(now, edits, samples):
            if t["state"] and t["level"] in roofed:
                inside.add(t["id"])
            elif t["state"] == "moved":
                outside.append(t)
    analysis, known = wm.build(companion, map_id), {str(o.get("id")) for o in dump["objects"]} | {str(o.get("id")) for o in dump.get("instances") or []}
    own = [e for e in edits if e["id"] not in inside and e.get("target") not in inside]
    return outdoors.District(dump, analysis, own, [t for t in outside if t["id"] not in known], samples), bodies or plan.BODIES, titles


# ---- what an agent is told ------------------------------------------------------------------------------------

_ROW = {"areas": ("id", "name", "level", "height", "polygon"), "links": ("id", "kind", "level", "between", "axis", "at", "along", "width", "height", "sill"), "windows": ("id", "level", "area", "axis", "at", "along", "width", "height", "sill"),
        "stairs": ("id", "name", "levels", "between", "width", "path"), "paths": ("id", "name", "level", "kind", "width", "points"), "zones": ("id", "name", "level", "kind", "polygon")}


def _house_view(answer: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """A house for an agent: its floors, or one floor in full when it is named."""
    now, level = plan.merged(answer["plan"], answer["changes"]), payload.get("level")
    out: Dict[str, Any] = {"house": answer["house"], "title": answer["title"], "changes_sha256": answer["changes_sha256"], "source": answer["plan"].get("source"), "wall": now["wall"],
                           "levels": [{**{k: v.get(k) for k in ("id", "name", "y", "height")}, "rooms": [r["name"] for r in now["areas"] if r["level"] == v["id"]]} for v in now["levels"]], "bodies": now["bodies"]}
    if not level:
        return dict(out, changes={k: list(v) for k, v in answer["changes"].items()}, next="level=<id> — комнаты, двери и вещи одного этажа")
    if level not in {v["id"] for v in now["levels"]}:
        raise ValueError(f"Этажа «{level}» нет: есть {', '.join(v['id'] for v in now['levels'])}")
    on = lambda r: r.get("level") == level or level in (r.get("levels") or [])
    return dict(out, **{name: [{k: r[k] for k in keys if k in r} for r in now[name] if on(r)] for name, keys in _ROW.items()},
                things=[{k: o[k] for k in ("id", "name", "area", "x", "y", "z", "yaw", "size", "on", "locked") if o.get(k) not in (None, "")} for o in now["objects"] if on(o)], changes=answer["changes"])


def _check_view(answer: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """The check for an agent: without the drawings of the page."""
    return {**{k: v for k, v in answer.items() if k != "bodies"}, "bodies": [{**{k: v for k, v in b.items() if k != "floors"}, "route": b["route"] and {k: b["route"][k] for k in ("to", "length", "seconds")}} for b in answer["bodies"]]}


AGENT_ACTIONS = {
    "houses": jobs.AgentAction("Дома карты, у которых есть план внутри: снятый проектом или нарисованный здесь.", {"map": "имя карты из world_maps"}),
    "house": jobs.AgentAction("План одного дома: этажи; с level — комнаты, двери, окна, лестницы, пути, зоны и вещи этого этажа с координатами в метрах сцены.",
                              {"map": "имя карты", "house": "дом из houses", "level": "этаж: его id"}, view=_house_view, narrow="Назови этаж: level"),
    "house_save": jobs.AgentAction("Сохранить изменения плана дома целиком: {список: {id: поля или null}}. Списки: levels, areas, links, windows, stairs, guards, paths, zones, points, bodies. "
                                   "Вещи двигают правками карты (world_save_edits), не здесь.",
                                   {"map": "имя карты", "house": "дом", "changes": "все изменения дома: прежние и новые", "base": "changes_sha256 из house", "title": "имя нового дома"}, author="author"),
    "check": jobs.AgentAction("Пройти план всеми телами: где узко, что заставлено, куда не войти, где тупик. С house — дом внутри, без него — район от улицы до каждого дома. Проверяется сохранённое; ничего не меняет.",
                              {"map": "имя карты", "house": "дом из houses; без него — район", "route": "{from, to}: комнаты дома (id) или дома района"}, view=_check_view),
}


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir) if state_dir is not None else None
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="План мира",
        about="Место игры сверху по настоящей сцене и дом внутри: этажи, комнаты, двери. Вещи ставят и двигают, стены, дороги и площадки рисуют, "
              "правки уходят в движок.",
        operations=[], ui_dir=UI_DIR, ui_entry="index.html", ui_title="План мира", action_fn=action, guide=GUIDES / "world.md", agent_actions=AGENT_ACTIONS))
    return []
