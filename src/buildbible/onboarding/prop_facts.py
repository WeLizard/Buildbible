"""Owner review of measured prop cards. Each decision pins one exact model source."""
from __future__ import annotations

import hashlib
import json
import math
from contextlib import ExitStack
from pathlib import Path

from . import changes, conveyor, packages

EVENT = "prop_physics"
FIELDS = ("size", "mass", "grips")
FINGERS = ("thumb", "index", "middle", "ring", "little")
MODES = {"hand": "Рука", "both": "Две руки", "mouth": "Зубы", "paw": "Лапа"}
LIMIT = 20


def _current_version(thing):
    package = thing.get("package") or {}
    if thing["kind"] != "prop" or thing.get("temp") or thing.get("source_gone") or package.get("temporary"):
        return None
    return package.get("version")


def _entries(events):
    for event in events:
        if event["kind"] == EVENT and event["by"] == "owner":
            for item in event["items"]:
                yield event, item


def card_edits(events, things):
    """Expand one atomic selection as existing card edits. Never copy a grip onto another revision."""
    for event in events:
        if event["kind"] == "card_changed":
            yield event
        elif event["kind"] == EVENT and event["by"] == "owner":
            for item in event["items"]:
                if item.get("version") is None:
                    continue
                thing = things.get(item["thing"])
                if not thing or _current_version(thing) != item["version"]:
                    continue
                for field, value in item["values"].items():
                    yield {**event, "target": item["thing"], "field": field, "value": value,
                           "was": item["was"].get(field), "source": None,
                           "text": f"{thing['name']} · физика и хват · версия {item['version']}"}


def accepted(events, things):
    """A later manual correction supersedes the corresponding physical fit."""
    active = {}
    sources = {t["source"]: key for key, t in things.items() if t.get("source")}
    for event in events:
        if event["kind"] == EVENT and event["by"] == "owner":
            for item in event["items"]:
                if item.get("version") is None:
                    continue
                thing = things.get(item["thing"])
                if thing and _current_version(thing) == item["version"]:
                    active[item["thing"]] = item
        elif event["kind"] == "card_changed" and event.get("field") in FIELDS:
            active.pop(event.get("target"), None)
            active.pop(sources.get(event.get("source")), None)
    return active


def _source_key(row):
    path = str(row.get("path") or "")
    return row.get("source") or (path.partition(":")[0] if ":" in path else "")


def _source_mesh(book, key):
    """Return the one current source GLB for this card, or explain ambiguity."""
    from .dossier_resources import Catalog

    node = book.require(key)
    if node[0] and node[0] not in book.things:
        raise ValueError("Карточка предмета только что перешла в конвейер. Откройте расчёт заново")
    if key.startswith("d-") and node[0]:
        raise ValueError("Карточка уже переведена в конвейер. Откройте её как вещь")
    if book.kind(node) != "prop":
        raise ValueError("Физику можно измерять только у карточки предмета")
    rows = [r for r in Catalog(book).sources(key, pin=True, role_filter="mesh")
            if r.get("thing") == key and r.get("state") == "source" and r.get("role") == "mesh"
            and r.get("kind") == "model" and str(r.get("path", "")).lower().endswith(".glb")
            and r.get("version") is None and r.get("sha") and r.get("ref")]
    if len(rows) > 1:
        raise ValueError("В карточке несколько исходных моделей GLB с ролью mesh. Оставьте одну или примите модель в конвейере.")
    if not rows:
        raise ValueError("Нет принятой модели GLB или единственного исходного файла mesh")
    row = rows[0]
    # Re-resolve the exact dossier slot; a path alone is not a source identity.
    slot = str(row["ref"]).rsplit("/", 1)[-1]
    current = Catalog(book).resolve(key, slot, row["sha"])
    if current.get("ref") != row["ref"] or current.get("path") != row["path"] or current.get("role") != "mesh":
        raise ValueError("Исходный GLB изменился или больше не принадлежит этой карточке")
    return current


def source_fit(book, key, rows):
    """The active source fit for one exact current card source, unless a later card edit superseded it."""
    node = book.require(key)
    if (node[0] and node[0] not in book.things) or (key.startswith("d-") and node[0]):
        return None
    if book.kind(node) != "prop":
        return None
    candidates = [r for r in rows or () if r.get("thing") == key and r.get("state") == "source"
                  and r.get("role") == "mesh" and r.get("kind") == "model"
                  and str(r.get("path", "")).lower().endswith(".glb") and r.get("version") is None
                  and r.get("sha") and r.get("ref")]
    if len(candidates) != 1:
        return None
    current = candidates[0]
    from .dossier_resources import history_refs
    refs = history_refs(node, current["ref"], book)
    events = book.journal
    edited = {e["id"] for e in book.edits(node) if e.get("kind") == "card_changed" and e.get("field") in FIELDS}
    active = None
    for event in events:
        if event.get("id") in edited:
            active = None
            continue
        if event.get("kind") != EVENT or event.get("by") != "owner":
            continue
        for item in event.get("items", ()):
            old_key = item.get("thing")
            if old_key not in refs or item.get("version") is not None:
                continue
            active = None
            if (item.get("source") in {_source_key(current), *(p["source"] for p in book.parts(node))}
                    and item.get("ref") == refs[old_key]
                    and item.get("sha") == current["sha"]):
                active = {**item, "thing": key, "ref": current["ref"], "at": event["at"]}
    return active


def _token(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _positive(value, title):
    if type(value) not in (int, float) or not 0 < value <= 1e12:
        raise ValueError(f"{title} должна быть положительным числом")
    return value


def _vector(value):
    if not isinstance(value, list) or len(value) != 3 or any(
            type(x) not in (int, float) or not -1e9 < x < 1e9 for x in value):
        raise ValueError("Для хвата нужны три конечных координаты")
    return value


def _unit(values):
    length = math.hypot(*values)
    if length < 1e-8:
        raise ValueError("Оси хвата не могут совпадать или иметь нулевую длину")
    return [x / length for x in values]


def _grip(raw, bounds):
    if not isinstance(raw, dict):
        raise ValueError("Выберите точку хвата")
    point = _vector(raw.get("point"))
    if any(x < lo - 1e-6 or x > hi + 1e-6 for x, lo, hi in zip(point, *bounds)):
        raise ValueError("Точка хвата выходит за габариты предмета")
    axis, flat = _unit(_vector(raw.get("axis"))), _unit(_vector(raw.get("flat")))
    dot = sum(a * b for a, b in zip(axis, flat))
    flat = _unit([b - dot * a for a, b in zip(axis, flat)])
    mode = raw.get("mode")
    fingers = raw.get("fingers")
    if mode not in tuple(MODES) or not isinstance(fingers, list) or any(f not in FINGERS for f in fingers):
        raise ValueError("Уточните способ хвата и пальцы")
    return {"point": point, "axis": axis, "flat": flat, "mode": mode, "fingers": list(dict.fromkeys(fingers)),
            "width": _positive(raw.get("width"), "Ширина"), "depth": _positive(raw.get("depth"), "Толщина")}


def _mesh(companion, thing):
    version = _current_version(thing)
    if not version:
        raise ValueError("Нет принятой постоянной модели")
    data = packages.manifest(companion, thing["id"], version)
    meshes = [f for f in data["files"] if f["role"] == "mesh" and not f.get("temporary")]
    if len(meshes) != 1 or not meshes[0]["file"].lower().endswith(".glb"):
        raise ValueError("Нужна одна принятая модель GLB")
    ref = packages.ref_to(thing["id"], version, meshes[0]["file"])
    path, info = packages.input_file(companion, ref)
    return path, ref, info["sha"]


def _has_mesh_package(companion, thing):
    version = _current_version(thing)
    if not version:
        return False
    data = packages.manifest(companion, thing["id"], version)
    return any(f.get("role") == "mesh" and not f.get("temporary") for f in data["files"])


def _row(book, thing, history, densities, source_row=None):
    tid = thing["id"]
    if source_row:
        from . import dossier_resources
        slot = str(source_row["ref"]).rsplit("/", 1)[-1]
        resolved = dossier_resources.Catalog(book).resolve(tid, slot, source_row["sha"])
        if resolved["ref"] != source_row["ref"] or resolved["role"] != "mesh" or not resolved["path"].lower().endswith(".glb"):
            raise ValueError("Исходная модель изменилась. Обновите карточку предмета")
        path = dossier_resources.Catalog(book).path(resolved["path"].removeprefix("product:"))
        ref, sha, version = resolved["ref"], resolved["sha"], None
        source_id = _source_key(resolved)
    else:
        path, ref, sha = _mesh(book.companion, thing)
        version, source_id = _current_version(thing), thing.get("source")
    from . import prop_geometry
    measured = prop_geometry.measure(path)
    node = book.require(tid)
    current = book.values(node)
    if any(field not in current for field in FIELDS):
        raise ValueError("Для этой карточки проект не задал размер, массу или хват")
    previous = {field: current[field]["value"] for field in FIELDS}
    material = measured.get("material") or ""
    density = densities.get(material) or measured.get("density_kg_m3")
    old = source_fit(book, tid, [source_row]) if source_row else history.get(tid)
    if old and (old["ref"], old["sha"]) != (ref, sha):
        old = None
    if old and isinstance(old.get("values"), dict):
        previous = {**previous, **old["values"]}
    by_volume = bool(old and old["density_kg_m3"])
    if by_volume:
        density = old["density_kg_m3"]
    initial = measured["grip"]
    grip = old["grip"] if old else ({**initial, "mode": "hand", "fingers": list(FINGERS)} if initial else None)
    manual_grip = grip is None
    if manual_grip:
        # A centre and enclosing span are only editable guides. Never auto-select them as a handle.
        lengths = measured["size"]
        along, across, deep = sorted(range(3), key=lengths.__getitem__, reverse=True)
        grip = {"point": [(a + b) / 2 for a, b in zip(*measured["bounds"])],
                "axis": [int(k == along) for k in range(3)], "flat": [int(k == across) for k in range(3)],
                "width": lengths[across], "depth": lengths[deep], "mode": "hand", "fingers": list(FINGERS)}
    volume = measured["volume_m3"]
    mass = previous["mass"]
    row = {"thing": tid, "name": thing["name"], "version": version, "sha": sha, "ref": ref,
           "path": "product:" + str(source_row["path"]).removeprefix("product:") if source_row else packages.place(book.companion, tid, version, path.name),
           "size": measured["size"], "bounds": measured["bounds"], "volume_m3": volume, "material": material,
           "density_kg_m3": density, "computed_kg": volume * density if volume and density else None,
           "mass_kg": mass, "by_volume": by_volume, "grip": grip, "previous": previous, "confirmed": bool(old),
           "warnings": measured["warnings"] if not old else [], "manual_grip": manual_grip, "source": source_id}
    row["token"] = _token([str(book.companion.resolve()), row])
    return row


def _context(companion):
    from . import cards
    book = cards._Book(Path(companion), fresh=True)
    events = book.journal
    densities = {item["material"]: item["density_kg_m3"] for _, item in _entries(events) if item.get("remember")}
    return book, accepted(events, book.things), densities


def preview(companion, *, thing="", offset=0, limit=LIMIT):
    """Only opened cards or a requested page. Missing or unsupported inputs remain visible."""
    book, history, densities = _context(companion)
    if thing:
        try:
            node = book.require(thing)
            if thing.startswith("r-"):
                from .dossier_resources import identity
                thing = identity(node)
            if book.kind(node) != "prop":
                return {"items": [{"thing": thing, "problem": "Карточка не относится к предметам"}], "total": 1, "offset": 0}
            if node[0]:
                props = [book.things[node[0]]]
            else:
                info = book.ref(node)
                props = [{"id": thing, "name": info["name"], "kind": "prop", "source": info.get("source"), "temp": False,
                          "source_gone": False, "package": None}]
        except (ValueError, conveyor.NoThing) as exc:
            return {"items": [{"thing": thing, "problem": str(exc)}], "total": 1, "offset": 0}
    else:
        # Keep the unfiltered page pipeline-only; source cards are measured only when explicitly opened.
        props = [t for t in book.things.values() if t["kind"] == "prop"]
    rows = []
    for t in props[offset:offset + min(LIMIT, limit)]:
        try:
            source_row = None
            if thing and not _has_mesh_package(book.companion, t):
                source_row = _source_mesh(book, thing)
            rows.append(_row(book, t, history, densities, source_row))
        except (ValueError, OSError) as exc:
            rows.append({"thing": t["id"], "name": t["name"], "problem": str(exc) if isinstance(exc, ValueError)
                         else "Файл сейчас недоступен"})
    return {"items": rows, "total": len(props), "offset": offset}


def _decision(row, change):
    if row["token"] != change.get("token"):
        raise conveyor.ConveyorError("Карточка, версия модели или плотность изменились. Обновите предложения.")
    density = change.get("density_kg_m3")
    manual = change.get("mass_kg")
    if manual is None:
        density = _positive(density, "Плотность")
        if not row["volume_m3"]:
            raise ValueError("Нет замкнутого объёма. Укажите массу вручную.")
        mass = density * row["volume_m3"]
    else:
        density = None
        mass = manual
    mass = _positive(mass, "Масса")
    remember = change.get("remember", False) is True
    if remember and (not density or not row["material"]):
        raise ValueError("Для правила нужны материал модели и плотность")
    if row["manual_grip"] and change.get("checked_grip") is not True:
        raise ValueError("Для этой формы проверьте хват вручную")
    grip = _grip(change.get("grip"), row["bounds"])
    x, y, z = row["size"]
    dimensions = _vector(change.get("dimensions", [x, z, y]))
    for d in dimensions:
        _positive(d, "Размерность")
    point = ", ".join(f"{p:.6g}" for p in grip["point"])
    title = f"{MODES[grip['mode']]} · XYZ ({point}) м · {grip['width']:.5g} × {grip['depth']:.5g} м"
    values = {"mass": mass, "size": dimensions, "grips": [title]}
    return {**{k: row[k] for k in ("thing", "source", "version", "ref", "sha", "size", "volume_m3", "material")},
            "density_kg_m3": density, "mass_kg": mass, "remember": remember, "grip": grip,
            "values": values, "was": row["previous"]}


def approve(companion, by, selection):
    """One explicit owner action, all rows validated again before a single journal append."""
    if by != "owner":
        raise PermissionError("Только владелец подтверждает физику предметов")
    if not isinstance(selection, list) or not 1 <= len(selection) <= LIMIT or any(
            not isinstance(i, dict) or not isinstance(i.get("thing"), str) for i in selection):
        raise ValueError("Выберите от одного до двадцати предметов")
    tids = {i["thing"] for i in selection}
    if len(tids) != len(selection):
        raise ValueError("Один предмет выбран дважды")
    companion = Path(companion)
    before = changes.read_events(companion)
    book, history, densities = _context(companion)
    from . import cards
    selected = {}
    for tid in tids:
        try:
            node = book.require(tid)
        except conveyor.NoThing as exc:
            raise conveyor.ConveyorError("Не все выбранные карточки доступны") from exc
        if (node[0] and node[0] not in book.things) or (tid.startswith("d-") and node[0]):
            raise conveyor.ConveyorError("Карточка уже переведена в конвейер. Откройте её как вещь")
        if book.kind(node) != "prop":
            raise conveyor.ConveyorError("Физику можно подтвердить только для предметов")
        thing = book.things.get(tid) if node[0] else {"id": tid, "name": book.name(node), "kind": "prop", "source": book.ref(node).get("source"),
                                                     "temp": False, "source_gone": False, "package": None}
        selected[tid] = (thing, None if _has_mesh_package(companion, thing) else _source_mesh(book, tid))
    with ExitStack() as stack:
        for tid in sorted(tids):
            if tid in book.things:
                stack.enter_context(packages.locked(companion, tid))
        items = []
        rules = {}
        for change in selection:
            thing_row, source_row = selected[change["thing"]]
            row = _row(book, thing_row, history, densities, source_row)
            item = _decision(row, change)
            if item["remember"] and rules.setdefault(item["material"], item["density_kg_m3"]) != item["density_kg_m3"]:
                raise ValueError("Выбраны разные плотности одного материала")
            items.append(item)

        def check(events):
            if len(events) != len(before) or (before and events[-1]["id"] != before[-1]["id"]):
                raise conveyor.ConveyorError("Проект изменился во время проверки. Откройте расчёт повторно.")
            # Do not recreate _Book under the journal lock: its constructor reads that same journal.
            # Refresh only the on-disk dossier card index, then pin source hashes again.
            if not any(item["version"] is None for item in items):
                return
            if cards.cs.load(book.companion, kinds=book.kinds) != book.description:
                raise conveyor.ConveyorError("Связи Досье изменились. Откройте расчёт повторно.")
            if cards.cs.keeps(book.description):
                book.index = cards._build(book.companion, book.description, book.index.stamp)
            book._reader = None
            for item in items:
                if item["version"] is not None:
                    continue
                try:
                    current = _source_mesh(book, item["thing"])
                except (ValueError, conveyor.NoThing) as exc:
                    raise conveyor.ConveyorError("Исходный GLB изменился во время проверки") from exc
                if (_source_key(current), current["ref"], current["sha"]) != (item["source"], item["ref"], item["sha"]):
                    raise conveyor.ConveyorError("Исходный GLB изменился во время проверки")

        event = changes.record_checked(companion, by, EVENT, None, f"Физика и хват предметов · {len(items)}", check, items=items)
        return {"id": event["id"], "confirmed": len(items)}
