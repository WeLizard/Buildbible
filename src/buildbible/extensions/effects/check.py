"""Reading a file of an effect: every value there and within its limits, whatever version it came from.

The page does the same (``ui/effect.mjs``); the values, their limits and what they are when they are not given stand in one table for
both, ``ui/format.mjs``: what follows «=» there is plain JSON.
"""
from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List

_TABLE = (Path(__file__).resolve().parent / "ui" / "format.mjs").read_text(encoding="utf-8")
FORMAT: Dict[str, Any] = json.loads(re.search(r"export const FORMAT = (\{.*?\n\});", _TABLE, re.S)[1])
DRAWN = frozenset(FORMAT["drawn"])  # what is drawn by a formula and needs no picture
OWN_FAMILY = "buildbible"
NAME = re.compile(r"([a-z0-9_-]{1,40})\.vfx/1\.([0-6])")
WIDE = FORMAT["wide"]  # what the players of version 1.4 do not know
LARGE = FORMAT["large"]  # what the players of version 1.5 do not bear
PICTURES = (".png", ".webp")


def is_wide(effect: Dict[str, Any]) -> bool:
    """Whether an effect has something the players of version 1.4 do not know: many particles, the living looks, the new nodes. They read
    every value of every layer, those that its own kind does not use too."""
    layers = effect["layers"]
    return "light" in effect.get("stage", {}) or sum(instances(one) for one in layers) > WIDE["instances"] or any(
        one["particleCount"] > WIDE["particles"] or one["burstShape"] in WIDE["looks"] or one["meshShape"] in WIDE["bodies"]
        or any(node["type"] in WIDE["nodes"] for node in one.get("flow", {}).get("nodes", [])) for one in layers)


def is_large(effect: Dict[str, Any]) -> bool:
    """Whether an effect goes beyond what the players of version 1.5 bear: so many particles that only the video card can count them, a long
    life, a great graph, its new nodes and looks, keys, a camera."""
    layers = effect["layers"]
    return bool(effect.get("keys")) or "camera" in effect or any(one.get("keys") or one.get("foot") or one.get("swell") or one.get("blow") or one["phase"] == "flight" for one in layers) or sum(instances(one) for one in layers) > LARGE["instances"] or effect["duration"] > LARGE["duration"] or any(
        one["particleCount"] > LARGE["particles"] or one["particleLife"] > LARGE["life"] or one["emissionDuration"] > LARGE["life"]
        or len(one.get("flow", {}).get("nodes", [])) > LARGE["nodes"] or one["burstShape"] in LARGE["looks"]
        or any(node["type"] in LARGE["news"] or _beyond(node) for node in one.get("flow", {}).get("nodes", [])) for one in layers)


def _beyond(node: Dict[str, Any]) -> bool:
    """A number of a node that older players take for a mistake."""
    return any(isinstance(allowed, list) and len(allowed) > 3 and not allowed[0] <= node["params"][key] <= allowed[1]
               for key, allowed in FORMAT["flow"]["params"][node["type"]].items())


def schema_of(family: str = "", effect: Any = None) -> str:
    """The oldest version that holds all of the effect, so that an older player opens what it can play."""
    version = LARGE["version"] if effect and is_large(effect) else WIDE["version"] if effect and is_wide(effect) else FORMAT["version"]
    return f"{family or OWN_FAMILY}.vfx/1.{version}"


def family_of(schema: Any) -> str:
    """Whose format a file is written in: the first word of its schema; '' for what is no effect."""
    found = NAME.fullmatch(schema) if isinstance(schema, str) else None
    return found[1] if found else ""


def picture_fits(path: Any) -> bool:
    """The path of a picture as a layer names it: inside the folder of pictures, PNG or WebP."""
    return isinstance(path, str) and path.lower().endswith(PICTURES) and not re.search(r"^[\\/]|:", path) and ".." not in re.split(r"[\\/]", path)


def instances(layer: Dict[str, Any]) -> int:
    mode = layer["renderMode"]
    return layer["orbitCount"] if mode == "orbit3d" else layer["particleCount"] if mode in ("burst3d", "mesh3d") else 1


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name}: нужно число")
    return value


def _said(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


def _keys(said: Any, table: Dict[str, Any], called: str) -> List[Dict[str, Any]]:
    """Keys of movement: in order, each with its ease and nothing unknown (``ui/keys.mjs`` reads them the same way)."""
    def wrong(words: str) -> ValueError:
        return ValueError(f"{called}: {words}")

    rules = FORMAT["keys"]
    if not isinstance(said, list) or len(said) > rules["most"]:
        raise wrong(f"ключей движения — до {rules['most']}")
    keys = []
    for one in said:
        if not isinstance(one, dict):
            raise wrong("у ключа движения должны быть поля")
        told = {name: value for name, value in one.items() if name not in ("at", "ease")}
        at, ease = one.get("at"), one.get("ease", rules["eases"][0])
        if isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at) or not 0 <= at <= FORMAT["limits"]["duration"][1]:
            raise wrong("у ключа движения нет своей секунды")
        if ease not in rules["eases"]:
            raise wrong(f"незнакомый ход ключа «{ease}»")
        if not told:
            raise wrong("ключ движения ничего не говорит")
        for channel, value in told.items():
            if channel not in table:
                raise wrong(f"незнакомое значение ключа «{channel}»")
            least, most = table[channel][4:]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not least <= value <= most:
                raise wrong(f"{channel} в ключе движения — от {_said(least)} до {_said(most)}")
        keys.append({"at": at, "ease": ease, **told})
    keys.sort(key=lambda one: one["at"])
    if any(a["at"] == b["at"] for a, b in zip(keys, keys[1:])):
        raise wrong("два ключа движения на одной секунде")
    return keys


def _layer(source: Dict[str, Any], duration: float, order: int) -> Dict[str, Any]:
    one = dict(source)
    called = one.get("name") or one["id"]

    def refuse(words: str) -> None:
        raise ValueError(f"Слой «{called}»: {words}")

    for axis in ("x", "y"):  # the first versions had one place for the whole life of a layer
        still = _finite(one.pop(axis), axis) if axis in one else 0
        for end in ("Start", "End"):
            one.setdefault(axis + end, still)
    for key, (_, _, _, normal, least, most) in FORMAT["numbers"].items():
        value = _finite(one.get(key, duration if key == "end" else order if key == "z" else normal), key)
        if (least is not None and value < least) or (most is not None and value > most):
            refuse(f"{key} — " + (f"не меньше {_said(least)}" if most is None else f"от {_said(least)} до {_said(most)}"))
        if key in FORMAT["whole"]:
            if value != int(value):
                refuse(f"{key} — целое число")
            value = int(value)
        one[key] = value
    if one["end"] <= one["start"] or one["end"] > duration:
        refuse("начало раньше конца, конец не позже конца эффекта")
    for key, allowed in FORMAT["choices"].items():
        if key not in one or (key == "phase" and one[key] is None):
            one[key] = allowed[0]
        if one[key] not in allowed:
            refuse(f"{key}: незнакомое значение «{one[key]}»")
    for key, normal in FORMAT["flags"].items():
        if not isinstance(one.setdefault(key, normal), bool):
            refuse(f"{key} — да или нет")
    if "keys" in one:
        one["keys"] = _keys(one["keys"], FORMAT["keys"]["layer"], f"Слой «{called}»")
        if not one["keys"]:
            del one["keys"]
    if "behind" in one:
        if not isinstance(one["behind"], bool):
            refuse("behind — да или нет")
        if not one["behind"] or "keys" not in one:
            del one["behind"]
    if "hold" in one:
        if isinstance(one["hold"], bool) or not isinstance(one["hold"], (int, float)) or not 0 <= one["hold"] <= 1:
            refuse("hold — от 0 до 1")
        if not one["hold"] or "behind" not in one:
            del one["hold"]
    if "rides" in one:
        if not isinstance(one["rides"], str) or len(one["rides"]) > 120:
            refuse("rides — имя кости")
        if not one["rides"] or not any(axis in key for key in one.get("keys", []) for axis in ("x", "y", "z")):
            del one["rides"]
    if "blow" in one:
        if isinstance(one["blow"], bool) or not isinstance(one["blow"], (int, float)) or not -400 <= one["blow"] <= 400:
            refuse("blow — от -400 до 400")
        if not one["blow"] or one["renderMode"] not in ("burst3d", "mesh3d"):
            del one["blow"]
    if "foot" in one:
        if not isinstance(one["foot"], bool):
            refuse("foot — да или нет")
        if not one["foot"]:
            del one["foot"]
    if "swell" in one:  # the whole cloud so many times larger than its numbers say, about a point
        said = one["swell"]
        numbers = [said.get(key) for key in ("by", "x", "y")] if isinstance(said, dict) else [None]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in numbers) or not 1 <= numbers[0] <= 1000:
            refuse("swell — размер от 1 до 1000 и точка x, y")
        if numbers[0] == 1 or one["renderMode"] not in ("burst3d", "mesh3d"):
            del one["swell"]
        else:
            one["swell"] = dict(zip(("by", "x", "y"), numbers))
    one["tint"] = FORMAT["tint"] if one.get("tint") is None else one["tint"]
    if not isinstance(one["tint"], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", one["tint"]):
        refuse("цвет пишется как #RRGGBB")
    one["asset"] = "" if one.get("asset") is None else one["asset"]
    if not (one["renderMode"] in DRAWN and one["asset"] == "") and not picture_fits(one["asset"]):
        refuse("нужна картинка PNG или WebP из папки спрайтов")
    if "flow" in one:
        _flow(one)
        if one["particleCount"] > LARGE["particles"] and any(node["enabled"] and node["type"] in LARGE["without"] for node in one["flow"]["nodes"]):
            refuse(f"с «Хвостом», «Нитями» или «Разрядом» — до {LARGE['particles']} частиц")
    return one


def _flow(layer: Dict[str, Any]) -> None:
    """Typed links. Even disconnected nodes must be safe to reconnect later."""
    graph, spec = layer["flow"], FORMAT["flow"]
    if (layer["renderMode"] not in ("mesh3d", "burst3d") or not isinstance(graph, dict)
            or set(graph) != {"version", "nodes", "output"} or graph["version"] != 1
            or isinstance(graph["version"], bool) or not isinstance(graph["nodes"], list)
            or len(graph["nodes"]) > spec["limit"]):
        raise ValueError("Неверный граф частиц")
    types = {"source": False, "life": True, "one": True, "random": True}
    nodes = {}
    for node in graph["nodes"]:
        if not isinstance(node, dict):
            raise ValueError("Нужна нода частиц")
        ident, kind, params = node.get("id"), node.get("type"), node.get("params")
        if (not isinstance(ident, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", ident)
                or ident == "sink" or ident in types or not isinstance(kind, str) or kind not in spec["params"]
                or not isinstance(node.get("enabled"), bool) or not isinstance(params, dict)):
            raise ValueError("Неверный тип или идентификатор ноды")
        nodes[ident] = node
        types[ident] = kind in spec["signals"]
        fields = spec["params"][kind]
        keys = {"type", "id", "enabled", "drive", "params"}
        if not types[ident]:
            keys.add("from")
        if set(node) != keys or set(params) != set(fields):
            raise ValueError("Неверные поля ноды")
        for key, allowed in fields.items():
            value = params[key]
            if isinstance(allowed, list):
                least, most = allowed[3:] or allowed[:2]
                if not least <= _finite(value, key) <= most:
                    raise ValueError(f"Ноды частиц. Проверь параметр «{key}».")
            elif isinstance(allowed, dict):
                if not isinstance(value, str) or (value not in allowed["of"] if "of" in allowed else not re.fullmatch(r"[^\x00-\x1f]{0,200}", value)):
                    raise ValueError("Незнакомое значение ноды")
            elif not isinstance(value, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", value):
                raise ValueError("Неверный цвет ноды")
    if not isinstance(graph["output"], str) or types.get(graph["output"]) is not False:
        raise ValueError("Нет выхода частиц")
    for ident, node in nodes.items():
        if (not isinstance(node["drive"], str) or types.get(node["drive"]) is not True
                or not types[ident] and (not isinstance(node["from"], str) or types.get(node["from"]) is not False)):
            raise ValueError("Несовместимые порты нод")
    for ident in nodes:
        seen = set()
        port = "drive" if types[ident] else "from"
        while ident in nodes:
            if ident in seen:
                raise ValueError("Цикл в графе частиц")
            seen.add(ident)
            ident = nodes[ident][port]


def _births(effect: Dict[str, Any]) -> None:
    """Particles born of another layer: that layer is there, has particles too, and the way back to it makes no circle."""
    clouds = {one["id"]: one for one in effect["layers"] if one["renderMode"] in ("burst3d", "mesh3d")}
    parents = {ident: [node["params"]["layer"] for node in one.get("flow", {}).get("nodes", []) if node["type"] == "born"] for ident, one in clouds.items()}
    if any(len(of) > 1 for of in parents.values()):
        raise ValueError("Частицы рождаются только из одного слоя")
    for ident in clouds:
        seen = {ident}
        while parents.get(ident) and parents[ident][0]:
            ident = parents[ident][0]
            if ident not in clouds or ident in seen:
                raise ValueError("Частицы рождаются из слоя, которого нет, или по кругу")
            seen.add(ident)


def _compile_cues(effect: Dict[str, Any]) -> None:
    """Resolve the same layer timings as the editor, without recursive graph traversal."""
    layers = {layer["id"]: layer for layer in effect["layers"]}
    cues = effect.get("cues", [])
    if not isinstance(cues, list) or len(cues) > len(layers):
        raise ValueError("Неверный список связей слоёв")
    incoming, outgoing = {}, {}
    for cue in cues:
        if not isinstance(cue, dict) or set(cue) != {"from", "to", "edge", "delay"}:
            raise ValueError("Неверные поля связи")
        a, b = cue["from"], cue["to"]
        if not all(isinstance(k, str) and k in layers for k in (a, b)):
            raise ValueError("Связь указывает на неизвестный слой")
        if a == b or b in incoming or cue["edge"] not in ("start", "end"):
            raise ValueError("Недопустимая связь слоёв")
        _finite(cue["delay"], "Задержка")
        incoming[b] = cue
        outgoing.setdefault(a, []).append(b)
    queue = [k for k in layers if k not in incoming]
    while queue:
        a = queue.pop()
        for b in outgoing.get(a, []):
            cue, layer = incoming.pop(b), layers[b]
            start = layers[a][cue["edge"]] + cue["delay"]
            end = max(0, start) + (layer["end"] - layer["start"])
            if start < -1e-9 or end > effect["duration"] + 1e-9:
                raise ValueError("Связанный слой за пределами эффекта")
            layer["start"], layer["end"] = max(0, start), min(effect["duration"], end)
            if layer["end"] <= layer["start"]:
                raise ValueError("У связанного слоя нет длительности")
            queue.append(b)
    if incoming:
        raise ValueError("Цикл связей слоёв")


def _mixture(said: Any, ids: List[str]) -> Dict[str, Any]:
    """What has been mixed into an effect: the strength of every matter and the colours its plain layers had before."""
    wrong = ValueError("Примеси: незнакомая стихия или неверная сила")
    if not isinstance(said, dict) or not isinstance(said.get("matters"), dict):
        raise wrong
    for ident, power in said["matters"].items():
        if ident not in FORMAT["matters"] or isinstance(power, bool) or not isinstance(power, (int, float)) or not 0 < power <= 1:
            raise wrong
    tints = {one: two for one, two in (said.get("tints") if isinstance(said.get("tints"), dict) else {}).items() if one in ids}
    for two in tints.values():
        if not isinstance(two, list) or len(two) != 2 or not all(isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) for v in two):
            raise wrong
    return {"matters": dict(said["matters"]), "tints": tints, **({"lit": True} if said.get("lit") is True else {})}


def _flight(said: Any) -> Dict[str, Any]:
    """From where to where a group is thrown (``ui/aim.mjs``)."""
    wrong = ValueError("Полёт группы: нужны точки «откуда» и «куда» и дуга")

    def within(source: Any, key: str, otherwise: float, least: float, most: float) -> Any:
        value = source.get(key, otherwise)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not least <= value <= most:
            raise wrong
        return value

    if not isinstance(said, dict) or not isinstance(said.get("from"), dict) or not isinstance(said.get("to"), dict):
        raise wrong
    shots = within(said, "shots", 1, 1, 60)
    if shots != int(shots):
        raise wrong
    more = {"shots": int(shots), "pause": within(said, "pause", 0.1, 0.02, 3), "spread": within(said, "spread", 0, 0, 10)} if shots > 1 else {}
    return {**{end: {axis: within(said[end], axis, 0, -400, 400) for axis in ("x", "y", "z")} for end in ("from", "to")}, "arc": within(said, "arc", 0, -50, 50), **more}


def _kits(effect: Dict[str, Any]) -> None:
    """Layers that belong together: the names and the sizes of the groups (``ui/kits.mjs``). A layer of a group nobody has heard of stands alone."""
    wrong, said, kits = ValueError("Группы слоёв: у группы нужны название и размер"), effect.get("kits", {}), {}
    if not isinstance(said, dict):
        raise wrong
    for one in effect["layers"]:
        if "kit" not in one:
            continue
        kit = one["kit"]
        told = said.get(kit) if isinstance(kit, str) and kit.startswith("kit-") else None
        if not told:
            del one["kit"]
            continue
        if not isinstance(told, dict) or not isinstance(told.get("title"), str) or not told["title"].strip() or len(told["title"]) > 80 or _finite(told.get("size", 1), "Размер группы") <= 0:
            raise wrong
        kits[kit] = {"title": told["title"], "size": told.get("size", 1), **{axis: _finite(told.get(axis, 0), "Опора группы") for axis in ("x", "y")}, **({"flight": _flight(told["flight"])} if "flight" in told else {})}
    effect.pop("kits", None)
    if kits:
        effect["kits"] = kits


def read(source: Any) -> Dict[str, Any]:
    """A file of an effect, any family and any version from 1.0 on, made whole and brought to the newest version. Unknown fields stay."""
    family = family_of(source.get("schema")) if isinstance(source, dict) else ""
    if not family:
        raise ValueError("Это не файл эффекта: нужен формат «….vfx/1.0» — «….vfx/1.6»")
    effect, limits = copy.deepcopy(source), FORMAT["limits"]
    least, most = limits["duration"]
    effect["duration"] = duration = _finite(effect.get("duration", 1), "Длительность")
    if not least <= duration <= most:
        raise ValueError(f"Длительность эффекта — от {_said(least)} до {_said(most)} с")
    layers = effect.get("layers")
    if not isinstance(layers, list) or len(layers) > limits["layers"]:
        raise ValueError(f"Слоёв — до {limits['layers']}")
    for key in ("stage", "unity"):
        if key in effect and not isinstance(effect[key], dict):
            raise ValueError(f"{key}: здесь должны быть поля")
    stage, engine = effect.setdefault("stage", {"background": "checker"}), effect.setdefault("unity", {"unitsPerStageUnit": 0.25})
    if "pixel" in stage:
        pixel = stage["pixel"]
        if (not isinstance(pixel, dict) or pixel.get("height") not in (32, 64, 96, 128, 256)
                or pixel.get("palette") not in ("original", "fire", "ice", "spell", "ash")):
            raise ValueError("Проверьте размер и палитру пиксельного эффекта")
    if "background" in stage and stage["background"] not in FORMAT["backgrounds"]:
        raise ValueError("Незнакомый фон сцены")
    if "light" in stage:
        said = stage["light"]
        if not isinstance(said, dict):
            raise ValueError("light: здесь должны быть поля")
        stage["light"] = {key: _finite(said.get(key, usual), "Сияние") for key, (_, _, usual) in FORMAT["light"].items()}
        for key, (low, high, _) in FORMAT["light"].items():
            if not low <= stage["light"][key] <= high:
                raise ValueError(f"Сияние — от {_said(low)} до {_said(high)}")
    if _finite(engine.get("unitsPerStageUnit", 0.25), "Размер в движке") <= 0:
        raise ValueError("Размер в движке должен быть больше нуля")
    if "pivot" in engine:
        pivot = engine["pivot"]
        if not isinstance(pivot, dict) or "x" not in pivot or "y" not in pivot:
            raise ValueError("У точки опоры нужны x и y")
        for axis in ("x", "y"):
            _finite(pivot[axis], "Точка опоры")
    ids: List[str] = []
    for one in layers:
        ident = one.get("id") if isinstance(one, dict) else None
        if not isinstance(ident, str) or not ident.strip() or ident in ids:
            raise ValueError("У слоя нет своего имени или оно повторяется")
        ids.append(ident)
    effect["layers"] = [_layer(one, duration, order) for order, one in enumerate(layers)]
    if sum(instances(one) for one in effect["layers"]) > limits["instances"]:
        raise ValueError(f"В эффекте больше {limits['instances']:,} частиц".replace(",", "\u00a0"))
    if "keys" in effect:
        effect["keys"] = _keys(effect["keys"], FORMAT["keys"]["layer"], "Весь эффект")
        if not effect["keys"]:
            del effect["keys"]
    if not isinstance(effect.get("loop", False), bool):
        raise ValueError("loop — да или нет")
    if not effect.get("loop"):
        effect.pop("loop", None)
    if "camera" in effect:
        if not isinstance(effect["camera"], dict):
            raise ValueError("Камера: здесь должны быть поля")
        keys = _keys(effect["camera"].get("keys", []), FORMAT["keys"]["camera"], "Камера")
        effect["camera"] = {"keys": keys} if keys else {}
    if "mixture" in effect:
        effect["mixture"] = _mixture(effect["mixture"], ids)
    _kits(effect)
    _compile_cues(effect)
    _births(effect)
    effect["schema"] = schema_of(family, effect)
    return effect


def lean(effect: Dict[str, Any]) -> Dict[str, Any]:
    """The same effect without what goes without saying: ``read`` puts it back."""
    def short(one: Dict[str, Any]) -> Dict[str, Any]:
        normal = {**{key: said[3] for key, said in FORMAT["numbers"].items()}, **{key: allowed[0] for key, allowed in FORMAT["choices"].items()}, **FORMAT["flags"],
                  "tint": FORMAT["tint"], "asset": "", "end": effect["duration"]}
        return {key: value for key, value in one.items() if key not in normal or value != normal[key]}

    return {**effect, "layers": [short(one) for one in effect["layers"]]}


def same(one: Dict[str, Any], other: Dict[str, Any]) -> bool:
    """Whether two effects play alike: names and the background of the stage do not count, nor does the last digit of a number."""
    def heart(effect: Dict[str, Any]) -> str:
        whole = read(effect)
        fields = [*FORMAT["numbers"], *FORMAT["choices"], *FORMAT["flags"], "tint", "asset"]
        layers = [{key: round(one[key], 5) + 0.0 if key in FORMAT["numbers"] else one[key] for key in fields if key != "phase"} for one in whole["layers"]]
        pivot = whole["unity"].get("pivot")
        for result, layer in zip(layers, whole["layers"]):
            result.update({key: layer[key] for key in ("flow", "keys", "behind", "hold", "foot", "swell", "blow") if key in layer})
        return json.dumps([round(whole["duration"], 5) + 0.0, round(whole["unity"].get("unitsPerStageUnit", 0.25), 5) + 0.0,
                           [round(pivot[a], 5) + 0.0 for a in ("x", "y")] if pivot else None, whole["stage"].get("light"), whole.get("keys"), whole.get("camera"), whole.get("loop", False), layers], sort_keys=True)

    return heart(one) == heart(other)
