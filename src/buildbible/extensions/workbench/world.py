"""«План мира»: a place from above, its houses inside, their edits and the way back to the engine (V-22, V-146).

The maps of scenes and their edits are read and written by the Studio's own addresses (``server/world_routes.py`` over
``onboarding/world_map.py``), agents use the same through ``world_maps``, ``world_map``, ``world_edits`` and ``world_save_edits``.
The plans of houses (``world_plan/plan.py``), the check of who gets where (``check.py``, ``outdoors.py``), the warehouse of things
(``things.py``), the filling of a room (``fill.py``) and the places made by rules (``make/``) are the actions of this tool, for the page and for an agent alike.
What goes to the engine (``send.py``) an agent may only look at: the person sends.
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict, List, Optional

from ...onboarding import conveyor, jobs, world_map as wm
from ..world_plan import check, fill, make, outdoors, plan, send, solid, things
from .folders import GUIDES, inside, project_folders, project_path

TOOL = "world"
UI_DIR = Path(__file__).resolve().parents[1] / "world_plan" / "ui"
ADAPTER = Path(__file__).resolve().parents[1] / "world_unity" / "BuildBibleWorld.cs"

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
        return plan.shown(product, companion, map_id, house)
    if name == "house_save":
        return plan.save(product, companion, map_id, house, payload.get("changes"), payload.get("base"), _who(payload), payload.get("title") or "")
    if name == "check":
        return _check(product, companion, map_id, house, payload)
    if name == "stock":
        return _stock(product, companion, map_id, house, payload)
    if name == "fill":
        if not house:
            raise ValueError("Наполняется комната дома: укажи house и room")
        now, edits, samples = _asked(product, companion, map_id, house, payload)
        seed = payload.get("seed", 1)
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed — целое число")
        rules = things.load(companion)
        return {"house": house, **fill.furnish(now, edits, samples, things.stock(rules, samples.values(), now["catalog"]), rules, str(payload.get("room") or ""), seed)}
    if name == "request":
        return _request(companion, payload)
    if name == "map_name":
        return wm.name_map(companion, map_id, payload.get("title"))
    if name == "sketch_of":
        return _sketch_of(product, companion, payload)
    if name in _MAKING:
        return _MAKING[name](companion, payload)
    if name == "solids":
        now, edits, samples = _asked(product, companion, map_id, house, payload)
        return {"house": house, "solids": solid.solids(now, edits, samples) if house else solid.outside(_district(product, companion, map_id, now, edits, samples, payload.get("drawn"))[0])}
    if name in _SENDING:
        return _SENDING[name](product, companion, map_id, payload)
    raise ValueError(f"Неизвестное действие: {name}")


_SENDING = {
    "send_state": lambda product, companion, m, p: send.state(product, companion, m, p.get("edits"), (str(p.get("house") or ""), p.get("changes"))),
    "send_look": lambda product, companion, m, p: send.look(product, companion, m),
    "send": lambda product, companion, m, p: send.send(product, companion, m, p.get("ids"), p.get("seen"), "owner", p.get("again") is True),
    "send_back": lambda product, companion, m, p: send.back(product, companion, m, "owner"),
    "send_cancel": lambda product, companion, m, p: send.cancel(companion, m),
    "send_adapter": lambda product, companion, m, p: {"name": ADAPTER.name, "text": ADAPTER.read_text(encoding="utf-8")},
}


_MAKING = {
    "make_kinds": lambda companion, p: make.kinds(companion),
    "make": lambda companion, p: make.make(companion, p.get("kind"), p.get("rules"), p.get("layout"), p.get("seed", 1), p.get("plan"), p.get("hold"), p.get("drawing")),
    "make_words": lambda companion, p: make.words(companion, p.get("kind"), p.get("text")),
    "make_kept": lambda companion, p: make.kept(companion),
    "make_keep": lambda companion, p: make.keep(companion, p.get("cards"), p.get("base")),
    "make_apply": lambda companion, p: make.apply(companion, p.get("variant") or _again(companion, p), p.get("title"), _who(p), p.get("inside", True)),
    "make_drop": lambda companion, p: make.drop(companion, p.get("map")),
    "sketches": lambda companion, p: {"sketches": make.sketch.listed(companion)},
    "sketch": lambda companion, p: make.sketch.opened(companion, p.get("id"), make.drawn.PLACES),
    "sketch_save": lambda companion, p: make.sketch.save(companion, p.get("id"), p.get("sketch"), p.get("base"), _who(p), make.drawn.PLACES, p.get("picture")),
    "sketch_drop": lambda companion, p: make.sketch.drop(companion, p.get("id")),
    "sketch_read": lambda companion, p: _read_picture(p),
}


def _read_picture(p: Dict[str, Any]) -> Dict[str, Any]:
    """A picture as layers of a drawing: a heat map - ``what: heights``, a drawn map or a view from above - ``what: layers``
    (``marked`` - its things are found already by ``picture-to-map`` and painted over). Saves nothing."""
    from ..world_plan.make import picture

    if p.get("what") == "heights":
        return picture.heights(p.get("picture"), p.get("low", 0), p.get("high", 40), p.get("scale"), p.get("turned") is True, p.get("shift"))
    if p.get("what") == "layers":
        return picture.layers(p.get("picture"), p.get("means"), p.get("shift"), p.get("marked") is True)
    raise ValueError("what — layers (вода, лес, дома, дороги) или heights (карта высот)")


def _sketch_of(product: Path, companion: Path, p: Dict[str, Any]) -> Dict[str, Any]:
    """A new drawing from pictures that lie in the project: the same reading as on the page, with the files named by their paths."""
    sketch, found = make.sketch.blank(str(p.get("title") or "Рисунок"), p.get("size", 240)), {}
    data = lambda rel: base64.b64encode(_picture_file(product, rel)).decode()
    if not any(p.get(k) for k in ("picture", "found", "heights")):
        raise ValueError("Назови картинку: picture — снимок или рисунок карты, found — его разбор нейросетью, heights — карта высот")
    if p.get("picture") or p.get("found"):
        marked = bool(p.get("found"))
        got = _read_picture({**p, "what": "layers", "marked": marked, "picture": base64.b64encode(jobs.job_output_file(companion, str(p["found"]))[0].read_bytes()).decode() if marked else data(p["picture"])})
        sketch.update(got["layers"])
        if got["high"]:     # a mountain is known to be high, with no map of heights too
            low, high = sketch["scale"]
            sketch["heights"] = [[None if v is None else round(low + v * (high - low), 1) for v in row] for row in got["high"]]
        found["colours"], found["meanings"] = got["colours"], dict(got["meanings"])
    if p.get("heights"):
        got = _read_picture({**p, "what": "heights", "picture": data(p["heights"])})
        sketch.update(heights=got["heights"], scale=got["range"])
        found.update(scale=got["scale"], known=got["known"])
    return {**make.sketch.save(companion, None, sketch, "", _who(p), make.drawn.PLACES), **found}


def _picture_file(product: Path, rel: Any) -> bytes:
    path = inside(product, project_path(rel))
    if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError(f"Картинки «{rel}» в проекте нет: подойдут PNG, JPEG и WebP")
    return path.read_bytes()


def _again(companion: Path, p: Dict[str, Any]) -> Dict[str, Any]:
    """An agent names a variant by its rules and number: the same ones give the same place."""
    return make.make(companion, p.get("kind"), p.get("rules"), p.get("layout"), p.get("seed", 1), drawing=p.get("drawing"))


def _who(p: Dict[str, Any]) -> str:
    return f"agent:{p['author']}" if p.get("author") else "owner"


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


def _stock(product: Optional[Path], companion: Path, map_id: str, house: Optional[str], payload: Dict[str, Any]) -> Dict[str, Any]:
    """What can be put on the map, with pictures of the models, and what kind of room every room of the house is."""
    from ..model_library import shelf

    rules = things.load(companion)
    now, _edits, samples = _asked(product, companion, map_id, house, {**payload, "edits": []})
    own = now["catalog"] if house else []
    cards = shelf.shelf(product, companion)["cards"] if product else []
    rows = things.stock(rules, samples.values(), own, pictures=things.shots(cards, [*samples, *(str(c.get("id")) for c in own)]))
    have = {r["family"] for r in rows}
    return {"things": rows, "families": [[k, v] for k, v in rules["families"].items() if k in have], "kinds": {k: {"title": t["title"], "size": t["size"], **things.manners(t["size"], t)} for k, t in rules["things"].items() if t.get("size")},
            "roles": [[k, r["title"]] for k, r in rules["rooms"].items()], "rooms": {a["id"]: things.role_of(a, rules) for a in now["areas"]} if house else {}}


def _request(companion: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """A model the map lacks goes to the list of things of the project, once: what is there by this name already is told instead."""
    name, size, where = str(payload.get("name") or "").strip(), payload.get("size"), str(payload.get("where") or "").strip()[:300]
    spec = conveyor.active_spec(companion)
    if spec is None:
        raise ValueError("В этом проекте пока нет списка вещей: он появится, когда будет согласован маршрут")
    had = next((t for t in conveyor.state(companion, milestone=False)["things"] if t["name"].strip().casefold() == name.casefold()), None)
    if had:
        return {"thing": had["id"], "name": had["name"], "was": True}
    kind = next((k["id"] for k in spec["kinds"] if k["id"] == "prop"), None) or next((k["id"] for k in spec["kinds"] if k["part"] == "content"), None)
    if not kind:
        raise ValueError("В списке вещей проекта нет вида, к которому относится модель предмета")
    said = " × ".join(f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") for v in size) if isinstance(size, list) and len(size) == 3 and all(isinstance(v, (int, float)) for v in size) else ""
    idea = " ".join(p for p in ("Нужна модель: на плане вместо неё стоит заглушка.", said and f"Место под неё {said} м (ширина, высота, глубина).", where and f"Где стоит: {where}.") if p)
    return {"thing": conveyor.add_thing(companion, "owner", kind, name, idea=idea)["target"], "name": name, "was": False}


def _check(product: Optional[Path], companion: Path, map_id: str, house: Optional[str], payload: Dict[str, Any]) -> Dict[str, Any]:
    """Who gets where: in a house, or from the street to every house."""
    masks, route = payload.get("masks", True) is not False, payload.get("route")
    if route is not None and not isinstance(route, dict):
        raise ValueError("route — {from: откуда, to: куда}")
    got, edits, samples = _asked(product, companion, map_id, house, payload)
    if house:
        return {"house": house, "title": got["title"], **check.check_house(got, edits, samples, route, masks)}
    district, bodies, titles, doors = _district(product, companion, map_id, got, edits, samples, payload.get("drawn"))
    return {"house": "", "title": "Район", **outdoors.check_district(district, bodies, district.bounds, titles, route, masks, doors)}


def _district(product: Optional[Path], companion: Path, map_id: str, dump: Dict[str, Any], edits: List[Dict[str, Any]], samples: Dict[str, Any], drawn: Any = None):
    """The district with the edits done, those who walk it, the names of its houses and where their front doors are. ``drawn`` - {house, changes}: the house that is changed on the page and not saved yet."""
    if drawn is not None and not (isinstance(drawn, dict) and isinstance(drawn.get("house"), str)):
        raise ValueError("drawn — {house: дом, changes: его изменения}")
    if not dump:
        raise wm.WorldError("У карты нет выгрузки сцены: проверять район не по чему")
    bodies, inside, outside, titles, doors = [], set(), [], {}, {}
    for h in plan.houses(product, companion, map_id):
        if h.get("error"):
            continue
        if drawn and h["house"] == drawn["house"]:
            now = plan.merged(plan.opened(product, companion, map_id, h["house"])["plan"], plan.check_changes(drawn.get("changes") or {}))
        else:
            now = plan.full(product, companion, map_id, h["house"])
        titles[h["house"]] = h["title"]
        if at := check.front_door(now):
            doors[h["house"]] = at
        bodies = bodies or [b for b in now["bodies"] if b.get("height") and b.get("width")]
        roofed = {v["id"] for v in now["levels"] if v.get("walls")}
        for t in check.standing(now, edits, samples):
            if t["state"] and t["level"] in roofed:
                inside.add(t["id"])
            elif t["state"] == "moved":
                outside.append(t)
    analysis, known = wm.build(companion, map_id), {str(o.get("id")) for o in dump["objects"]} | {str(o.get("id")) for o in dump.get("instances") or []}
    own = [e for e in edits if e["id"] not in inside and e.get("target") not in inside]
    return outdoors.District(dump, analysis, own, [t for t in outside if t["id"] not in known], samples), bodies or plan.BODIES, titles, doors


# ---- what an agent is told ------------------------------------------------------------------------------------

_ROW = {"areas": ("id", "name", "level", "height", "polygon"), "links": ("id", "kind", "level", "between", "axis", "at", "along", "width", "height", "sill"), "windows": ("id", "level", "area", "axis", "at", "along", "width", "height", "sill"),
        "stairs": ("id", "name", "levels", "between", "width", "path"), "paths": ("id", "name", "level", "kind", "width", "points"), "zones": ("id", "name", "level", "kind", "polygon")}


def _house_view(answer: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """A house for an agent: its floors, or one floor in full when it is named."""
    now, level = plan.merged(answer["plan"], answer["changes"]), payload.get("level")
    out: Dict[str, Any] = {"house": answer["house"], "title": answer["title"], "changes_sha256": answer["changes_sha256"], "source": answer["plan"].get("source"), "wall": now["wall"],
                           "levels": [{**{k: v.get(k) for k in ("id", "name", "y", "height")}, "rooms": [r["name"] for r in now["areas"] if r["level"] == v["id"]]} for v in now["levels"]], "bodies": now["bodies"]}
    out["materials"] = [m["path"] for m in answer.get("materials") or [] if m.get("level") == (level or None)]   # with no level: sections, details, papers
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


def _stock_view(answer: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """The warehouse for an agent: by the words of a name, without the pictures."""
    asked = str(payload.get("q") or "").casefold().split()
    rows = [r for r in answer["things"] if all(w in f"{r['title']} {r['name']} {r['kind']} {r['id']}".casefold() for w in asked)]
    return {"found": len(rows), "things": [{k: r[k] for k in ("id", "name", "title", "kind", "size", "in_scene") if r.get(k)} for r in rows[:80]], "kinds": {k: v["title"] for k, v in answer["kinds"].items()}, "rooms": answer["rooms"]}


def _made_view(answer: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """A variant for an agent: what came out, without the points of its drawing."""
    return {**{k: v for k, v in answer.items() if k != "plan"}, "next": "make_apply с теми же kind, layout, seed и rules делает из него новую карту"}


def _sketch_view(answer: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """A drawing for an agent: what there is on it; the squares themselves only when asked for."""
    s = answer["sketch"]
    if payload.get("rows") is True:
        return {k: answer[k] for k in ("id", "sketch", "sha256")}
    share = lambda rows, mark: round(sum(r.count(mark) for r in rows) / make.sketch.SIDE ** 2, 3)
    known = [v for r in s["heights"] for v in r if v is not None]
    return {"id": answer["id"], "title": s["title"], "size": s["size"], "scale": s["scale"], "sha256": answer["sha256"],
            "heights": {"drawn": round(len(known) / make.sketch.SIDE ** 2, 3), **({"low": min(known), "high": max(known)} if known else {})},
            "water": share(s["water"], "1"), "woods": share(s["woods"], "1"), "bare": share(s["woods"], "2"), "homes": share(s["homes"], "1"), "roads": s["roads"], "places": s["places"], "next": "rows=true — слои целиком; make с kind=drawn и drawing=<id> строит по рисунку"}


def _send_view(answer: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """What differs from the engine, for an agent: in words, with the places."""
    return {**{k: answer[k] for k in ("engine", "waiting", "standing", "report", "exported_at")}, "rows": [{k: r[k] for k in ("id", "group", "title", "note", "place", "house", "level") if r[k]} for r in answer["rows"]],
            "next": "Отправляет владелец кнопкой «Отправить в игру»."}


_RULES = {"kind": "вид места из make_kinds", "layout": "планировка из make_kinds", "seed": "целое число: другое число — другое место", "rules": "{size, density, …, needs: [], setting} — что есть у вида, говорит make_kinds", "drawing": "для вида drawn: id рисунка из sketches"}
AGENT_ACTIONS = {
    "houses": jobs.AgentAction("Дома карты, у которых есть план внутри: снятый проектом или нарисованный здесь.", {"map": "имя карты из world_maps"}),
    "house": jobs.AgentAction("План одного дома: этажи; с level — комнаты, двери, окна, лестницы, пути, зоны и вещи этого этажа с координатами в метрах сцены.",
                              {"map": "имя карты", "house": "дом из houses", "level": "этаж: его id"}, view=_house_view, narrow="Назови этаж: level"),
    "house_save": jobs.AgentAction("Сохранить изменения плана дома целиком: {список: {id: поля или null}}. Списки: levels, areas, links, windows, stairs, guards, paths, zones, points, bodies. "
                                   "Вещи двигают правками карты (world_save_edits), не здесь.",
                                   {"map": "имя карты", "house": "дом", "changes": "все изменения дома: прежние и новые", "base": "changes_sha256 из house", "title": "имя нового дома"}, author="author"),
    "check": jobs.AgentAction("Пройти план всеми телами: где узко, что заставлено, куда не войти, где тупик. С house — дом внутри, без него — район от улицы до каждого дома. Проверяется сохранённое; ничего не меняет.",
                              {"map": "имя карты", "house": "дом из houses; без него — район", "route": "{from, to}: комнаты дома (id) или дома района"}, view=_check_view),
    "stock": jobs.AgentAction("Склад: что можно поставить на карту — вид, размер в метрах и id для правки place (prefab). С house — ещё и вещи плана дома и виды его комнат.",
                              {"map": "имя карты", "house": "дом из houses", "q": "слова: вид или название вещи"}, view=_stock_view, narrow="Назови вещь: q"),
    "fill": jobs.AgentAction("Наполнить комнату: чего ей не хватает по её виду, и где это встанет, никому не загородив дорогу. Чего нет на складе, стоит заглушкой (stub). Ничего не сохраняет: "
                             "edits из ответа добавь к прежним и сохрани через world_save_edits. Тот же seed даёт ту же расстановку.",
                             {"map": "имя карты", "house": "дом", "room": "id комнаты", "seed": "целое число: другое число — другая расстановка"}),
    "make_kinds": jobs.AgentAction("Генератор карт: какие места он делает, их планировки, правила и обстановки.", {}),
    "make": jobs.AgentAction("Сделать вариант места или дома по правилам и посмотреть, что вышло: размеры, сколько домов или комнат, до всего ли можно дойти (lost — докуда нельзя). Ничего не сохраняет.", _RULES, view=_made_view),
    "make_apply": jobs.AgentAction("Сделать из варианта новую карту проекта; этажи и комнаты её домов открываются действием house. Прежние карты не трогает.", {**_RULES, "title": "имя карты", "inside": "false — дома посёлка без комнат внутри"}, author="author"),
    "sketches": jobs.AgentAction("Рисунки карты этого проекта: по ним генератор строит место вида drawn («По рисунку»).", {}),
    "sketch": jobs.AgentAction("Что лежит на рисунке: сторона карты и высоты в метрах, сколько занимают вода, лес и дома, дороги и важные места. С rows=true — все слои как есть, 128×128, первая строка — юг.",
                               {"id": "рисунок из sketches", "rows": "true — слои целиком"}, view=_sketch_view),
    "sketch_save": jobs.AgentAction("Сохранить рисунок карты целиком: {title, size, scale: [низ, верх], heights: 128 строк по 128 высот в метрах или null, water и homes: 128 строк из 0 и 1, woods: ещё 2 — здесь леса нет, "
                                    "roads: [{kind: main|side|trail, points: [[u, v], …]}], places: [{kind, at: [u, v]}]}. Места — доли стороны от 0 до 1, v растёт на север. Чего нет, придумает генератор.",
                                    {"id": "рисунок; без него — новый", "sketch": "рисунок", "base": "sha256 из sketch"}, author="author"),
    "sketch_of": jobs.AgentAction("Сделать рисунок карты из картинок проекта: picture — снимок сверху или нарисованная карта (вода, лес, дома, дороги), heights — цветная карта высот. Говорит, какой цвет чем посчитан; не так — повтори с means.",
                                  {"title": "имя рисунка", "picture": "путь картинки в проекте", "found": "вместо picture: выход picture готового задания picture-to-map, job:<задание>/picture@<sha256>. Оно ищет предметы нейросетью: для снимков сверху это намного точнее", "heights": "путь карты высот в проекте", "low": "высота самого низкого цвета, м", "high": "высота самого высокого цвета, м", "size": "сторона карты, м",
                                   "scale": "шкала высот: heat, rainbow, atlas, violet, glow, grey; без неё узнаётся сама", "turned": "true — шкала наоборот", "means": "{id цвета: land|water|woods|road|homes|rock|bare|skip}", "shift": "0…1: какой квадрат взять из неквадратной картинки"}, author="author"),
    "send_state": jobs.AgentAction("Что из плана ещё не в игре: чем сохранённые правки отличаются от сцены движка, открыт ли редактор и что он ответил на прошлую отправку. Ничего не отправляет.", {"map": "имя карты"}, view=_send_view),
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
