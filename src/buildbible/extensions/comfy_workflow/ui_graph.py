"""Executor ``comfy-ui-workflow``: runs a scheme of ComfyUI's editor: the person's own one, else the one that comes
with BuildBible (V-116, from the 3D Lab of the game Bible; V-204).

The person's scheme is read from ComfyUI itself (``/api/userdata``) at every run, so a change made in ComfyUI is the
change BuildBible runs. When ComfyUI has no scheme by that name, the engine's own copy from ``pack/schemes`` is taken:
an engine works on a computer where nobody has ever saved a scheme. Whose the copies are, and where the extensions and
the files of weights they need come from, is said in ``pack/schemes/sources.json``: what ComfyUI lacks is named to the
person at once and in full, before anything is sent. The scheme is in the format of ComfyUI's editor
(nodes with widget values and links); it is turned into the API format with ComfyUI's own ``/object_info``: the
widgets of each node are matched to its inputs in their order, a bypassed node passes its one input through, and
only the nodes the outputs need are sent.

The engine's ``body`` says what a job changes in the scheme, by the names of node inputs after the conversion
(a widget's place differs from node to node, its name does not):

- ``workflow`` — the scheme's path among the user files of ComfyUI (``workflows/<folder>/<name>.json``);
- ``scheme`` — the copy in the pack folder, for a ComfyUI without that file; ``scheme_set`` — ``{"node", "name",
  "value"}``: what is changed in the copy alone, so that the author's file lies here as he published it;
- ``inputs`` — ``{"node", "name", "value"}``: a value, a template as in ``comfy-workflow`` (``{{image}}``,
  ``{{mesh}}``, ``{{seed}}``, ``{{faces}}``, ``{{prefix}}``, ``{{runtime.<setting>}}``); an entry with ``"if"``
  naming a setting is used only when that setting is filled in;
- ``choices`` — a setting of the engine picks a value: ``{"<setting>": {"node", "name", "values": {…}}}``;
- ``seeds`` — sampler nodes that get the job's seed;
- ``presets`` — a setting picks inputs of the one node of a class (``{"setting", "class_type", "values"}``);
- ``programs`` — ``{"<name>": "<program id>"}``: a program of the catalog (``catalog/programs.json``) whose path
  the scheme needs: the engine's setting of that name, else the program found on this computer;
- ``outputs`` — ``{"<output>": node}``: the save node whose file becomes that output (``3d`` files first);
  ``siblings`` — ``{"<output>": [node, "<suffix>"]}``: a file the node writes next to its reported one;
- ``views`` — more pictures of the same thing from other sides, for a scheme that makes a model from one. ``inputs``
  (``{"<input of the slot>": "<input of the node>"}``) are the other sides; when any is brought, the way of the picture from
  ``from`` (the node that loads it) to the input ``input`` of the node ``at`` is walked again for each of them, and ``at``
  becomes ``class_type`` with ``front`` and the other sides in it, ``keep`` — inputs left as they are, ``set`` — given
  values. ``weights`` (``node``, ``name``, ``setting``) — the file that reads several sides takes the place of the usual one;
  ``unless`` (``{"<setting>": "<value>"}``) — with this choice the scheme reads one picture; ``pad`` (``node``, ``name``) — the
  margin of the crop: every side is shown in one scale, so a figure with its arms spread is not larger from the side.
  Without the weights or the node the model is made from the one picture, and the job says so;
- ``checks`` — ``{"<input>": "<check>"}``: a check of ``glb_check`` an input passes before anything is sent.

Every input of the job is uploaded into ComfyUI's input folder and named in templates by its input name.
"""
from __future__ import annotations

import copy
import json
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ...onboarding import engines, jobs
from . import executor as ex
from . import glb_check

KIND = "comfy-ui-workflow"
WIDGET_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO", "COLOR", "LOAD_3D"}
SEED_MODES = {"fixed", "randomize", "increment", "decrement"}
SEEDED = {"KSampler", "UltraTexSampler"}  # samplers whose seed widget is followed by its «control after generate»
VIEWPORT = {  # a 3D preview widget wants a state; the scheme's own one is a browser's leftover
    "image": "", "mask": "", "normal": "", "recording": "", "model_3d_info": [],
    "camera_info": {"position": {"x": 10, "y": 10, "z": 10}, "target": {"x": 0, "y": 0, "z": 0}, "zoom": 1,
                    "cameraType": "perspective", "quaternion": {"x": 0, "y": 0, "z": 0, "w": 1}, "fov": 35,
                    "aspect": 1, "near": 0.01, "far": 10000,
                    "frustum": {"left": -5, "right": 5, "top": 5, "bottom": -5}},
}


def _is_widget(definition: Any) -> bool:
    return isinstance(definition, list) or definition in WIDGET_TYPES


def api_prompt(graph: Dict[str, Any], info: Dict[str, Any], output_nodes: List[Any]) -> Dict[str, Any]:
    """The API prompt of an editor scheme: the nodes the outputs need, their widget values and links."""
    nodes = {str(node["id"]): node for node in graph.get("nodes") or []}
    absent: List[str] = []
    links = {link[0]: link for link in graph.get("links") or []}
    wanted: Set[str] = set()

    def origin(link: List[Any]) -> Tuple[str, int]:
        source = nodes[str(link[1])]
        if source.get("mode", 0) == 4:  # bypassed: its one input goes on
            ports = [p for p in source.get("inputs", []) if p.get("link") in links]
            if len(ports) != 1 or len(source.get("outputs", [])) != 1:
                raise ValueError(f"Схема: нельзя обойти отключённый узел {source['id']}")
            return origin(links[ports[0]["link"]])
        return str(link[1]), link[2]

    def visit(ident: str) -> None:
        if ident in wanted:
            return
        node = nodes.get(ident)
        if node is None or node.get("mode", 0) != 0:
            raise ValueError(f"Схема: нужный узел {ident} отключён или удалён")
        wanted.add(ident)
        for port in node.get("inputs", []):
            link = links.get(port.get("link"))
            if link:
                visit(origin(link)[0])

    for ident in output_nodes:
        visit(str(ident))
    prompt: Dict[str, Any] = {}
    for ident in sorted(wanted, key=int):
        cls = nodes[ident]["type"]
        if not isinstance((info.get(cls) or {}).get("input"), dict) and cls not in absent:
            absent.append(cls)
    if absent:
        raise ValueError(_lacking_nodes(absent))
    for ident in sorted(wanted, key=int):
        node = nodes[ident]
        cls = node["type"]
        spec = info[cls]["input"]
        connected = {p["name"]: links[p["link"]] for p in node.get("inputs", []) if p.get("link") in links}
        widget_ports = {p["name"] for p in node.get("inputs", []) if p.get("widget")}
        values = list(node.get("widgets_values") or [])
        index, inputs = 0, {}
        for section in ("required", "optional"):
            for name, definition in (spec.get(section) or {}).items():
                widget = _is_widget(definition[0])
                if widget and (name not in connected or name in widget_ports):
                    if index < len(values):
                        value = values[index]
                        index += 1
                        if isinstance(definition[0], list) and isinstance(value, str) and definition[0] \
                                and isinstance(definition[0][0], int) and value.isdecimal():
                            value = int(value)
                        if cls in SEEDED and name == "seed" and index < len(values) and values[index] in SEED_MODES:
                            index += 1  # «control after generate» is a widget of the editor, not an input
                        if name == "viewport_state":
                            value = copy.deepcopy(VIEWPORT)
                        if name not in connected:
                            inputs[name] = value
                    elif section == "required" and name not in connected:
                        options = definition[1] if len(definition) > 1 and isinstance(definition[1], dict) else {}
                        if "default" not in options:
                            raise ValueError(f"Схема: у {cls}.{name} нет значения")
                        inputs[name] = options["default"]
                if name in connected:
                    inputs[name] = list(origin(connected[name]))
                elif not widget and section == "required":
                    raise ValueError(f"Схема: у {cls}.{name} нет связи")
        prompt[ident] = {"inputs": inputs, "class_type": cls, "_meta": {"title": node.get("title") or cls}}
    return prompt


# ---- what the ComfyUI lacks ------------------------------------------------------------------------------

WEIGHTS = (".safetensors", ".pt", ".pth", ".gguf", ".ckpt", ".onnx", ".bin")


def _sources() -> Dict[str, Any]:
    return json.loads((ex.PACK / "schemes" / "sources.json").read_text(encoding="utf-8"))


def _lacking_nodes(absent: List[str]) -> str:
    """Unknown nodes as the extensions they come from; a node no known extension has is named by itself."""
    known, left = _sources()["extensions"], list(absent)
    said = []
    for one in known:
        mine = [cls for cls in left if cls in one["nodes"]]
        if mine:
            said.append(f"{one['title']} ({one['source']})")
            left = [cls for cls in left if cls not in mine]
    parts = [f"Этому ComfyUI не хватает расширений: {'; '.join(said)}. Поставьте их и перезапустите ComfyUI."] if said else []
    if left:
        parts.append(f"ComfyUI не знает узл{'ы' if len(left) > 1 else 'а'} {', '.join(left)}: обновите ComfyUI или поставьте расширение, из которого {'они' if len(left) > 1 else 'он'}.")
    return " ".join(parts)


def find_weights(prompt: Dict[str, Any], info: Dict[str, Any]) -> None:
    """Every file of weights the prompt names, called the way this ComfyUI calls it (it may lie in a folder of its own).
    Those that are not there are named all together, each with its folder and address."""
    absent: List[str] = []
    for node in prompt.values():
        told = info.get(node["class_type"]) or {}
        for name, value in node["inputs"].items():
            if not isinstance(value, str) or not value.lower().endswith(WEIGHTS):
                continue
            spec = told.get("input") or {}
            definition = ({**(spec.get("optional") or {}), **(spec.get("required") or {})}).get(name) or [None]
            if definition[0] != "COMBO" and not isinstance(definition[0], list):
                continue  # not a list of files: nothing to look the name up in
            found = ex.named_in(ex.options_of(told, name), value)
            if found:
                node["inputs"][name] = found
            elif value not in absent:
                absent.append(value)
    if absent:
        known = {one["file"]: one for one in _sources()["weights"]}
        said = [f"{name} → models/{known[name]['folder']} ({known[name]['source']}{'; ' + known[name]['note'] if known[name].get('note') else ''})"
                if name in known else name for name in absent]
        raise ValueError(f"В ComfyUI нет файлов весов: {'; '.join(said)}. Положите их и запустите снова.")


def scheme_of(engine: engines.Engine, base: str) -> Tuple[Dict[str, Any], bool]:
    """The scheme to run, and whether it is the copy that comes with BuildBible: the person's own one goes first."""
    try:
        return _scheme(base, engine.body["workflow"]), False
    except ex.Refused as exc:
        if exc.code != 404 or not engine.body.get("scheme"):
            raise
    return ex._graph(engine, "scheme"), True


def _scheme(base: str, path: str) -> Dict[str, Any]:
    raw = ex._http(f"{base}/api/userdata/{urllib.parse.quote(path, safe='')}", timeout=30.0)
    try:
        graph = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ValueError(f"Схема ComfyUI «{path}» не читается как JSON") from None
    if not isinstance(graph.get("nodes"), list) or not isinstance(graph.get("links"), list):
        raise ValueError(f"«{path}» — не схема редактора ComfyUI (нет nodes и links)")
    return graph


def _set(prompt: Dict[str, Any], ident: Any, name: str, value: Any) -> None:
    node = prompt.get(str(ident))
    if node is None or name not in node["inputs"]:
        raise ValueError(f"В схеме нет узла {ident} со входом {name}: схему изменили, обновите описание движка")
    if isinstance(node["inputs"][name], list) and not isinstance(value, list):
        raise ValueError(f"Вход {name} узла {ident} подключён связью: значение задачи туда не поставить")
    node["inputs"][name] = value


def _pick(runtime: Dict[str, Any], setting: str, values: Dict[str, Any]) -> Any:
    chosen = str(runtime.get(setting) or "")
    if chosen not in values:
        raise ValueError(f"Настройка {setting}: одно из {', '.join(values)}, а не «{chosen}»")
    return values[chosen]


def prepare(engine: engines.Engine, runtime: Dict[str, Any], graph: Dict[str, Any], known: Dict[str, Any],
            info: Dict[str, Any], shipped: bool = False) -> Dict[str, Any]:
    """The API prompt of the scheme with the job's values in the inputs the engine names; ``shipped`` — the scheme is
    the copy from the pack, with the engine's own changes to it."""
    body = engine.body
    prompt = api_prompt(graph, info, list((body.get("outputs") or {}).values()))
    for entry in (body.get("scheme_set") or []) if shipped else []:
        _set(prompt, entry["node"], entry["name"], entry["value"])
    for entry in body.get("inputs") or []:
        if entry.get("if") and not runtime.get(entry["if"]):
            continue
        _set(prompt, entry["node"], entry["name"], ex.fill(entry["value"], known))
    for setting, rule in (body.get("choices") or {}).items():
        _set(prompt, rule["node"], rule["name"], _pick(runtime, setting, rule["values"]))
    for ident in body.get("seeds") or []:
        node = prompt.get(str(ident)) or {"inputs": {}}
        _set(prompt, ident, "noise_seed" if "noise_seed" in node["inputs"] else "seed", known["seed"])
    for rule in body.get("presets") or []:
        values = _pick(runtime, rule["setting"], rule["values"])
        found = [n for n in prompt.values() if n["class_type"] == rule["class_type"]]
        if len(found) != 1:
            raise ValueError(f"В схеме не один узел {rule['class_type']}: настройку {rule['setting']} некуда поставить")
        found[0]["inputs"].update(values)
    return prompt


def _one_side(rule: Dict[str, Any], runtime: Dict[str, Any], info: Optional[Dict[str, Any]]) -> str:
    """Why the scheme reads one picture here, in the owner's words, or ''. ``info`` — /object_info of the two nodes at least, None when ComfyUI
    does not answer."""
    for setting, value in (rule.get("unless") or {}).items():
        if str(runtime.get(setting) or "") == value:
            return f"генератор {value} смотрит только на одну картинку"
    if info is None:
        return ""
    if rule["class_type"] not in info:
        return f"этот ComfyUI не знает узла {rule['class_type']}, его нужно обновить"
    weights = rule["weights"]
    wanted = runtime.get(weights["setting"])
    if not wanted or not ex.named_in(ex.options_of(info.get(weights["loader"]), weights["name"]), wanted):
        return f"в ComfyUI нет файла весов {wanted or 'для нескольких видов'}"
    return ""


_ASKED: Dict[Tuple[str, str], Tuple[float, Dict[str, Any]]] = {}      # what a ComfyUI said of a node, and when


def _of_node(base: str, name: str) -> Dict[str, Any]:
    """/object_info of one node, remembered for a minute: a page asks every few seconds, and a ComfyUI that is off answers slowly."""
    at, told = _ASKED.get((base, name), (0.0, {}))
    if not at or time.monotonic() - at > 60:
        try:
            told = {"ok": True, **ex._json(f"{base}/object_info/{urllib.parse.quote(name)}", timeout=1.5)}
        except (ValueError, OSError):
            told = {"ok": False}
        _ASKED[(base, name)] = (time.monotonic(), told)
    return told


def blind(engine: engines.Engine, settings: Dict[str, Any]) -> Dict[str, str]:
    """The other sides of the thing, when this ComfyUI has nothing to read them with. A ComfyUI that does not answer now is asked when it works."""
    rule = engine.body.get("views")
    if not rule:
        return {}
    runtime = engines.merged_settings(engine, settings)
    base = str(runtime.get("comfy_url") or "").rstrip("/")
    told = [_of_node(base, name) for name in (rule["class_type"], rule["weights"]["loader"])] if base else []
    known = bool(told) and all(t["ok"] for t in told)
    why = _one_side(rule, runtime, {k: v for t in told for k, v in t.items() if k != "ok"} if known else None)
    return {name: why for name in rule["inputs"]} if why else {}


def _spans(files: Dict[str, Path]) -> Dict[str, float]:
    """How long each figure is beside its own height: 1 for one that stands, more for one with its arms spread. Empty when a figure is not seen."""
    from ..character import heads
    import numpy as np

    out = {}
    for name, path in files.items():
        row, column = np.nonzero(heads.figure(path))
        if not len(row):
            return {}
        high, wide = int(np.ptp(row)) + 1, int(np.ptp(column)) + 1
        out[name] = max(high, wide) / high
    return out


def add_views(prompt: Dict[str, Any], rule: Dict[str, Any], sides: Dict[str, str], weights: str, spans: Dict[str, float]) -> None:
    """The scheme made to read the thing from several sides: ``sides`` — input of the slot → the picture as ComfyUI calls it."""
    first, at, pad = str(rule["from"]), str(rule["at"]), rule.get("pad")
    for ident, name in ((first, "image"), (at, rule["input"]), (str(rule["weights"]["node"]), rule["weights"]["name"])) + (((str(pad["node"]), pad["name"]),) if pad else ()):
        if ident not in prompt or name not in prompt[ident]["inputs"]:
            raise ValueError(f"В схеме нет узла {ident} со входом {name}: схему изменили, обновите описание движка")
    end = prompt[at]["inputs"][rule["input"]]
    way: Dict[str, bool] = {first: True}

    def leads(ident: str) -> bool:
        if ident not in way:
            way[ident] = False
            way[ident] = any([leads(str(v[0])) for v in prompt[ident]["inputs"].values() if isinstance(v, list) and len(v) == 2 and str(v[0]) in prompt])
        return way[ident]

    if not isinstance(end, list) or not leads(str(end[0])):
        raise ValueError(f"В схеме картинка узла {first} не доходит до узла {at}: схему изменили, обновите описание движка")
    walked = [ident for ident, on in way.items() if on]
    margin, longest = pad and float(prompt[str(pad["node"])]["inputs"][pad["name"]]), max(spans.values(), default=1.0)

    def framed(node: Dict[str, Any], name: str) -> None:
        if name in spans and longest > spans[name] * 1.01:
            node["inputs"][pad["name"]] = round(min(2.0, margin * longest / spans[name]), 3)

    free, seen = max(int(i) for i in prompt if i.isdecimal()) + 1, {rule["front"]: end}
    for name, picture in sides.items():
        ids = {ident: str(free + n) for n, ident in enumerate(walked)}
        free += len(walked)
        for ident, new in ids.items():
            node = copy.deepcopy(prompt[ident])
            node["inputs"] = {k: [ids.get(str(v[0]), v[0]), v[1]] if isinstance(v, list) and len(v) == 2 else v for k, v in node["inputs"].items()}
            prompt[new] = node
        prompt[ids[first]]["inputs"]["image"] = picture
        if pad and str(pad["node"]) in ids:
            framed(prompt[ids[str(pad["node"])]], name)
        seen[rule["inputs"][name]] = [ids[str(end[0])], end[1]]
    if pad:
        framed(prompt[str(pad["node"])], "image")
    was = prompt[at]["inputs"]
    prompt[at] = {"class_type": rule["class_type"], "_meta": {"title": rule["class_type"]},
                  "inputs": {**{k: was[k] for k in rule.get("keep", ())}, **(rule.get("set") or {}), **seen}}
    prompt[str(rule["weights"]["node"])]["inputs"][rule["weights"]["name"]] = weights


def problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
    common = engines.check_settings(engine, settings)
    if common:
        return common
    if not isinstance(engine.body.get("workflow"), str) or not engine.body.get("outputs"):
        return "в описании движка нет workflow или outputs"
    try:
        if engine.body.get("scheme"):
            ex._graph(engine, "scheme")
        engines.program_paths(engine, engines.merged_settings(engine, settings))
    except ValueError as exc:
        return str(exc)
    return None


def run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
        out: Path) -> Dict[str, Path]:
    body = engine.body
    runtime = engines.merged_settings(engine, settings)
    lost = [name for name, path in inputs.items() if not Path(path).is_file()]
    if lost:
        raise ValueError("Нет файла входа: " + ", ".join(lost))
    checked = {}
    for name, check in (body.get("checks") or {}).items():  # before ComfyUI: a refused model costs nothing
        if name in inputs:
            checked[name] = glb_check.CHECKS[check](inputs[name])
    jobs.report_progress(0.02, f"{engine.title}: подключение к ComfyUI")
    base = ex._wake(runtime, float(body.get("startup_timeout", 20)))
    graph, shipped = scheme_of(engine, base)
    jobs.report_progress(0.05, "Отправка входов в ComfyUI")
    seed = int(params.get("seed", 1))
    known = {**{f"runtime.{k}": v for k, v in runtime.items()}, **params, **engines.program_paths(engine, runtime),
             "seed": seed, "prefix": f"3d/bb_{engine.id}_{uuid.uuid4().hex[:8]}"}
    info = ex._json(f"{base}/object_info", timeout=60.0)
    rule = body.get("views") or {"inputs": {}}
    sides = [name for name in rule["inputs"] if name in inputs]
    alone = _one_side(rule, runtime, info) if sides else ""
    known.update({name: ex._upload(base, Path(path)) for name, path in inputs.items() if not (alone and name in sides)})
    prompt = prepare(engine, runtime, graph, known, info, shipped)
    if sides and not alone:
        weights = ex.named_in(ex.options_of(info.get(rule["weights"]["loader"]), rule["weights"]["name"]), runtime[rule["weights"]["setting"]])
        add_views(prompt, rule, {name: known[name] for name in sides}, str(weights), _spans({n: Path(inputs[n]) for n in ("image", *sides)}))
    find_weights(prompt, info)
    (out / "prompt.json").write_text(json.dumps(prompt, ensure_ascii=False, indent=1), encoding="utf-8")
    if checked:
        (out / "checks.json").write_text(json.dumps(checked, ensure_ascii=False, indent=1), encoding="utf-8")
    queued = ex._json(f"{base}/prompt", data=json.dumps({"prompt": prompt, "client_id": uuid.uuid4().hex}).encode(),
                      headers={"Content-Type": "application/json"}, timeout=60.0)
    if queued.get("node_errors"):
        raise ValueError(f"ComfyUI отклонил схему: {json.dumps(queued['node_errors'], ensure_ascii=False)[:800]}")
    prompt_id = str(queued.get("prompt_id") or "")
    if not prompt_id:
        raise ValueError(f"ComfyUI не вернул prompt_id: {queued}")
    jobs.report_ticket({"service": "ComfyUI", "prompt_id": prompt_id, "url": base})
    produced: Dict[str, Path] = {}
    try:
        entry = _wait(base, prompt_id, float(body.get("timeout", 3600)), str(body.get("stage") or engine.title))
        for name, node in body["outputs"].items():
            produced[name] = _fetch(base, entry, str(node), out / name)
        for name, (node, suffix) in (body.get("siblings") or {}).items():
            produced[name] = _fetch(base, entry, str(node), out / name, sibling=suffix)
    finally:
        ex.free(engine, settings, base)
    slot = engines.SLOTS.get(engine.slot)
    labels = slot.labels if slot else {}
    sizes = ", ".join(f"{labels.get(n, n)} — {_megabytes(p)}" for n, p in produced.items())
    seen = f", сделано по одной картинке: {alone}" if alone else f", сделано по {len(sides) + 1} видам" if sides else ""
    jobs.report_progress(1.0, f"Готово: {sizes}, seed {seed}{seen}")
    return produced


def _megabytes(path: Path) -> str:
    return f"{path.stat().st_size / 1048576:.1f}".replace(".", ",") + " МБ"


def _wait(base: str, prompt_id: str, timeout: float, stage: str) -> Dict[str, Any]:
    started = time.monotonic()
    try:
        while True:
            jobs.check_cancelled()
            elapsed = time.monotonic() - started
            if elapsed > timeout:
                raise ValueError(f"ComfyUI не закончил за {int(timeout // 60)} мин")
            entry = ex._json(f"{base}/history/{prompt_id}", timeout=30.0).get(prompt_id)
            if entry is not None:
                break
            ahead = 0
            try:
                queue = ex._json(f"{base}/queue", timeout=10.0)
                running = any(isinstance(i, list) and len(i) > 1 and i[1] == prompt_id
                              for i in queue.get("queue_running") or [])
                ahead = 0 if running else len(queue.get("queue_running") or []) + len(queue.get("queue_pending") or [])
            except (ValueError, json.JSONDecodeError):
                pass
            text = f"В очереди ComfyUI, перед нами задач: {ahead}" if ahead else f"{stage} ({int(elapsed // 60)} мин)"
            jobs.report_progress(min(0.9, 0.1 + elapsed / max(600.0, timeout) * 0.8), text)
            time.sleep(5.0)
    except jobs.JobCancelled:
        ex._drop(base, prompt_id)
        raise
    status = entry.get("status") or {}
    if status.get("status_str") != "success":
        events = [m for m in status.get("messages") or [] if isinstance(m, list) and len(m) > 1 and isinstance(m[1], dict)]
        stopped = next((m[1] for m in events if m[0] == "execution_interrupted"), None)
        if stopped is not None:
            raise ValueError(f"ComfyUI прервал задание на узле {stopped.get('node_type') or stopped.get('node_id')}: "
                             "его остановили в ComfyUI или кнопкой отмены")
        messages = [m[1].get("exception_message", "") for m in events]
        raise ValueError("ComfyUI закончил с ошибкой: " + (" ".join(filter(None, messages))
                                                         or json.dumps(status, ensure_ascii=False))[:800])
    return entry


def _fetch(base: str, entry: Dict[str, Any], node: str, target: Path, sibling: str = "") -> Path:
    """The file a save node reported, or with ``sibling`` the file it wrote next to it (``<stem><sibling>``)."""
    result = (entry.get("outputs") or {}).get(node) or {}
    files = [f for key in ("3d", "images", "gifs") for f in (result.get(key) or []) if isinstance(f, dict)]
    if not files:
        raise ValueError(f"ComfyUI закончил без файла узла {node}")
    picked = files[0]
    name = picked.get("filename")
    if isinstance(name, str) and ("/" in name or "\\" in name):  # some 3D savers report «3d/name.glb»
        sub, _, name = name.replace("\\", "/").rpartition("/")
        picked = {**picked, "filename": name, "subfolder": "/".join(filter(None, [picked.get("subfolder"), sub]))}
    if sibling:
        picked = {**picked, "filename": Path(str(picked["filename"])).stem + sibling}
    query = urllib.parse.urlencode({"filename": str(picked["filename"]), "subfolder": str(picked.get("subfolder") or ""),
                                    "type": str(picked.get("type") or "output")})
    data = ex._http(f"{base}/view?{query}", timeout=600.0)
    out = target.with_suffix(Path(str(picked["filename"])).suffix.lower() or ".glb")
    out.write_bytes(data)
    return out


EXECUTOR = engines.Executor(KIND, run, problem, ex.elsewhere, blind)
