"""Slots and engines described by data (V-85, docs/plan/PIPELINES.md).

A **slot** is an operation whose way of working is chosen: "picture → video", "video → motion". A pack of an
extension describes it in ``slots/<id>.json`` (inputs, outputs, the common fields of its form). An **engine** is
one way to do a slot, described in ``engines/<id>.json``: its slot, the runtime that holds its settings
(``buildbible runtime``), the executor that runs it and the executor's own body (a graph template, a command).
An **executor** is code an extension registers for one kind of engine.

The core registers every slot as an ordinary ``jobs`` operation whose parameters are the slot's fields plus
``engine``: a choice among the engines known for it. A new engine of a known executor is one more file; the core
and the slot stay as they are. The core knows no program, model or service by name.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, create_model

from . import heavy, jobs, programs, services

ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
FIELD = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_TYPES = {"string": str, "number": float, "integer": int, "boolean": bool}
_GUARD = threading.RLock()
PART_LEAST = 768        # points along the short side of a part of a picture shown to an engine
PART_MOST = 2048        # and along the long one, when it is made larger
PART_SMALL = 24         # with fewer points there is nothing to see on it


@dataclass
class Slot:
    id: str
    title: str
    about: str
    inputs: List[str]
    optional: List[str]
    outputs: List[str]
    labels: Dict[str, str]
    params: Dict[str, Dict[str, Any]]
    gpu: bool = False
    remote: bool = False
    source: str = ""
    # outputs some engines give besides the common ones (a high poly next to the game model): kept when made
    extra_outputs: List[str] = field(default_factory=list)
    roles: Dict[str, str] = field(default_factory=dict)  # output → its role in the package of a thing (packages.py)
    ai: bool = False  # its engines are neural networks
    button: str = ""  # jobs.Operation.button


@dataclass
class Engine:
    id: str
    title: str
    slot: str
    executor: str
    about: str = ""
    runtime: Optional[str] = None
    body: Dict[str, Any] = field(default_factory=dict)
    folder: Optional[Path] = None  # the pack folder: files the body names are read from here
    source: str = ""
    # the settings the owner fills in for this engine: [{key, label, placeholder}], shown by the Studio
    fields: List[Dict[str, str]] = field(default_factory=list)


@dataclass
class Executor:
    """``run(engine, settings, inputs, params, out)`` returns output files by the slot's output names.
    ``problem(engine, settings)`` says quickly why the engine cannot run here, or None.
    ``elsewhere(engine, settings)``: the work is done on another computer (a paid service, a second PC), so this one
    is not loaded and the job does not wait for its memory.
    ``blind(engine, settings)``: inputs the slot may do without and this engine cannot use here now, each with the reason
    in the owner's words (the file of weights that reads them is not there)."""
    kind: str
    run: Callable[[Engine, Dict[str, Any], Dict[str, Path], Dict[str, Any], Path], Dict[str, Path]]
    problem: Callable[[Engine, Dict[str, Any]], Optional[str]]
    elsewhere: Callable[[Engine, Dict[str, Any]], bool] = lambda engine, settings: False
    blind: Callable[[Engine, Dict[str, Any]], Dict[str, str]] = lambda engine, settings: {}


SLOTS: Dict[str, Slot] = {}
ENGINES: Dict[str, Engine] = {}
EXECUTORS: Dict[str, Executor] = {}
_STATE: Optional[Path] = None


def configure(state_dir: Optional[Path]) -> None:
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None


def register_executor(executor: Executor) -> Executor:
    if not ID.match(executor.kind):
        raise ValueError(f"Bad executor kind: {executor.kind!r}")
    with _GUARD:
        EXECUTORS[executor.kind] = executor
    return executor


def _read(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path.name}: не читается как JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: ожидается объект JSON")
    return data


def _names(value: Any, what: str, where: str) -> List[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and FIELD.match(v) for v in value):
        raise ValueError(f"{where}: {what} — список имён из латиницы")
    return list(value)


def _param_spec(name: str, spec: Any, where: str) -> Dict[str, Any]:
    if not FIELD.match(name) or name == "engine":
        raise ValueError(f"{where}: недопустимое имя поля {name!r}")
    if not isinstance(spec, dict) or spec.get("type") not in (*_TYPES, "choice"):
        raise ValueError(f"{where}: у поля {name} тип string, number, integer, boolean или choice")
    if spec["type"] == "choice" and not (isinstance(spec.get("choices"), list) and spec["choices"]
                                         and all(isinstance(c, str) for c in spec["choices"])):
        raise ValueError(f"{where}: у поля {name} типа choice нужен список choices")
    return dict(spec)


def parse_slot(data: Dict[str, Any], source: str = "") -> Slot:
    where = source or "слот"
    sid = data.get("id")
    if not isinstance(sid, str) or not ID.match(sid):
        raise ValueError(f"{where}: id слота — строчная латиница, цифры и дефис")
    if not isinstance(data.get("title"), str) or not data["title"].strip():
        raise ValueError(f"{where}: нужно название title")
    params = data.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError(f"{where}: params — объект полей")
    labels = data.get("labels") or {}
    if not isinstance(labels, dict) or not all(isinstance(v, str) for v in labels.values()):
        raise ValueError(f"{where}: labels — подписи строками")
    inputs = _names(data.get("inputs", []), "inputs", where)
    optional = _names(data.get("optional", []), "optional", where)
    outputs = _names(data.get("outputs", []), "outputs", where)
    if not outputs:
        raise ValueError(f"{where}: у слота должен быть хотя бы один выход")
    extra = _names(data.get("extra_outputs", []), "extra_outputs", where)
    roles = data.get("roles") or {}
    if not isinstance(roles, dict) or not all(k in (*outputs, *extra) and isinstance(v, str) for k, v in roles.items()):
        raise ValueError(f"{where}: roles — роль файла для выхода слота")
    return Slot(id=sid, title=data["title"].strip(), about=str(data.get("about") or ""), inputs=inputs,
                optional=optional, outputs=outputs, labels=dict(labels),
                params={k: _param_spec(k, v, where) for k, v in params.items()},
                gpu=bool(data.get("gpu")), remote=bool(data.get("remote")), source=source, extra_outputs=extra,
                roles=dict(roles), ai=bool(data.get("ai")), button=str(data.get("button") or ""))


def parse_engine(data: Dict[str, Any], folder: Optional[Path] = None, source: str = "") -> Engine:
    where = source or "движок"
    eid = data.get("id")
    if not isinstance(eid, str) or not ID.match(eid):
        raise ValueError(f"{where}: id движка — строчная латиница, цифры и дефис")
    for key in ("title", "slot", "executor"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"{where}: нужно поле {key}")
    runtime = data.get("runtime")
    if runtime is not None and (not isinstance(runtime, str) or not re.match(r"^[\w.-]{1,40}$", runtime)):
        raise ValueError(f"{where}: runtime — имя настройки из `buildbible runtime`")
    body = data.get("body") or {}
    if not isinstance(body, dict):
        raise ValueError(f"{where}: body — объект")
    if "heavy" in body:
        heavy.Needs.read(body["heavy"], where)
    _names(body.get("idle", []), "body.idle", where)
    _names(body.get("for", []), "body.for", where)
    fields = data.get("settings") or []
    if not isinstance(fields, list) or not all(isinstance(f, dict) and isinstance(f.get("key"), str)
                                               and FIELD.match(f["key"]) for f in fields):
        raise ValueError(f"{where}: settings — список {{key, label, placeholder}}")
    return Engine(id=eid, title=data["title"].strip(), slot=data["slot"], executor=data["executor"],
                  about=str(data.get("about") or ""), runtime=runtime, body=body, folder=folder, source=source,
                  fields=[{"key": f["key"], "label": str(f.get("label") or f["key"]),
                           "placeholder": str(f.get("placeholder") or "")} for f in fields])


def settings(engine: Engine, state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """The engine's settings on this computer (its runtime), {} when it has none."""
    state = state_dir or _STATE
    if not engine.runtime or state is None:
        return {}
    found = services.runtimes(Path(state)).get(engine.runtime)
    return dict(found) if isinstance(found, dict) else {}


def merged_settings(engine: Engine, settings: Dict[str, Any]) -> Dict[str, Any]:
    """The engine body's ``defaults`` overlaid with the filled-in settings of this computer."""
    return {**(engine.body.get("defaults") or {}), **{k: v for k, v in settings.items() if v not in (None, "")}}


def program_paths(engine: Engine, runtime: Dict[str, Any]) -> Dict[str, str]:
    """The paths of the programs an engine runs (``body.programs``: setting name -> catalog id): the engine's
    setting, else the catalog's find rules. Raises with the command that sets a path."""
    found: Dict[str, str] = {}
    catalog = None
    for name, ident in (engine.body.get("programs") or {}).items():
        path = str(runtime.get(name) or "")
        if not path:
            catalog = catalog if catalog is not None else programs.load()
            entry = catalog.get(ident)
            path = (programs.find(entry) if entry else None) or ""
        if not path or not Path(path).is_file():
            hint = f"buildbible runtime set {engine.runtime} {name}=<путь>" if engine.runtime else name
            raise ValueError(f"не найдена программа {ident}" + (f": {path}" if path else "") + f" ({hint})")
        found[name] = path
    return found


def check_settings(engine: Engine, settings: Dict[str, Any]) -> Optional[str]:
    """The checks every executor shares, from the engine's body: ``required`` settings are filled in, ``files``
    are files, ``dirs`` are folders, ``paths`` exist at all, ``contains`` names files that must lie inside a
    folder setting. Returns why the engine cannot run, with the command that fixes it, or None."""
    body = engine.body
    found = merged_settings(engine, settings)
    hint = f" (buildbible runtime set {engine.runtime} …)" if engine.runtime else ""
    missing = [k for k in body.get("required", []) if not found.get(k)]
    if missing:
        return "не заданы " + ", ".join(missing) + hint
    for key in body.get("files", []):
        if found.get(key) and not Path(str(found[key])).is_file():
            return f"нет файла {key}: {found[key]}"
    for key in body.get("dirs", []):
        if found.get(key) and not Path(str(found[key])).is_dir():
            return f"нет папки {key}: {found[key]}"
    for key in body.get("paths", []):
        if found.get(key) and not Path(str(found[key])).exists():
            return f"не найден {key}: {found[key]}"
    for key, names in (body.get("contains") or {}).items():
        lost = [n for n in names if found.get(key) and not (Path(str(found[key])) / n).exists()]
        if lost:
            return f"в {key} нет {', '.join(lost)}: {found[key]}"
    return None


def engine_problem(engine: Engine, state_dir: Optional[Path] = None) -> Optional[str]:
    executor = EXECUTORS.get(engine.executor)
    if executor is None:
        return f"нет исполнителя «{engine.executor}»: расширение с ним не загружено"
    try:
        found = executor.problem(engine, settings(engine, state_dir))
    except Exception as exc:  # a faulty check must not hide the other engines
        return f"не удалось проверить готовность: {type(exc).__name__}"
    return str(found)[:500] if found else None


def paid(engine: Engine) -> Optional[str]:
    """What one run of a paid engine costs, in the owner's words («около $0.04 за картинку»), or None when it is free.
    Its body says ``paid``: {"text": …}. A paid engine runs only when the owner himself starts the job."""
    found = engine.body.get("paid")
    if not found:
        return None
    return str(found.get("text") if isinstance(found, dict) else found) or "платно"


def unread(slot_id: str, engine_id: Optional[str] = None, state_dir: Optional[Path] = None) -> Dict[str, str]:
    """The inputs of a slot that may be left out and the engine makes nothing of, each with the reason ('' — it never reads them): whoever
    starts the work does not hand them over, so the record of a take names only what it was made from. No engine named — the usual one."""
    slot, engine = SLOTS.get(slot_id), ENGINES.get(engine_id or "")
    if engine is None:
        engine = next(iter(in_order(engines_of(slot_id))), None)
    if slot is None or engine is None or engine.slot != slot_id:
        return {}
    never = {name: "" for name in engine.body.get("idle", []) if name in slot.optional}
    executor = EXECUTORS.get(engine.executor)
    try:
        now = executor.blind(engine, settings(engine, state_dir)) if executor else {}
    except (ValueError, OSError):       # not known now: the engine itself will see when it works
        now = {}
    return {**{name: str(why) for name, why in now.items() if name in slot.optional}, **never}


def view_words(engine: Engine, params: Dict[str, Any]) -> Tuple[str, str]:
    """The engine's own words for the view a job chose (field ``view``): (for the prompt, for the negative prompt).
    A translator retelling the description may lose «from behind»; these words are never translated."""
    found = (engine.body.get("views") or {}).get(params.get("view"))
    if not isinstance(found, dict):
        return "", ""
    return str(found.get("prompt") or ""), str(found.get("negative") or "")


def engines_of(slot_id: str) -> List[Engine]:
    return [e for e in ENGINES.values() if e.slot == slot_id]


def _field(spec: Dict[str, Any]) -> Tuple[Any, Any]:
    kind = spec["type"]
    extra: Dict[str, Any] = {"title": str(spec.get("title") or "")}
    if spec.get("description"):
        extra["description"] = str(spec["description"])
    if kind == "choice":
        annotation: Any = Literal[tuple(spec["choices"])]  # type: ignore[misc]
    else:
        annotation = _TYPES[kind]
    for src, dst in (("minimum", "ge"), ("maximum", "le"), ("min_length", "min_length"),
                     ("max_length", "max_length")):
        if spec.get(src) is not None:
            extra[dst] = spec[src]
    if kind == "string" and "max_length" not in extra:
        extra["max_length"] = 4000
    if "default" in spec:
        return annotation, Field(default=spec["default"], **extra)
    return annotation, Field(..., **extra)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def _rank(engine: Engine) -> int:
    value = engine.body.get("rank", 50)
    return value if isinstance(value, int) and not isinstance(value, bool) else 50


def in_order(engines: List[Engine]) -> List[Engine]:
    """The first is the default one, and it is never a paid one; among the rest an engine's ``rank`` (body, 50 if unsaid)
    orders them, so the order does not depend on which pack or file happened to load first."""
    return sorted(engines, key=lambda e: (bool(paid(e)), _rank(e)))


def params_model(slot: Slot, engines: List[Engine]) -> type:
    """The form of a slot. Besides the names of the engines it tells what a page needs to show only what matters:
    ``enum_idle`` — fields this engine does not read (its body's ``idle``; its inputs — ``unread``), ``enum_english`` — engines that get a Russian
    description translated (their body's ``translate``), ``enum_for`` — kinds of things an engine is made for, when it is not made for all
    (its body's ``for``: words of the pack, the page of the pack reads them)."""
    engines = in_order(engines)
    ids = tuple(e.id for e in engines) or ("—",)
    idle = {e.id: [name for name in e.body.get("idle", []) if name in slot.params] for e in engines}
    fields: Dict[str, Any] = {
        "engine": (Literal[ids], Field(default=ids[0], title="Движок",  # type: ignore[misc]
                                       description="способ выполнения: " + ", ".join(e.title for e in engines),
                                       # a choice of one is told as a list too: by itself it would be a bare ``const``
                                       json_schema_extra={"enum": list(ids), "enum_titles": {e.id: e.title for e in engines},
                                                          "enum_about": {e.id: e.about for e in engines if e.about},
                                                          "enum_paid": {e.id: paid(e) for e in engines if paid(e)},
                                                          "enum_idle": {k: v for k, v in idle.items() if v},
                                                          "enum_for": {e.id: list(e.body["for"]) for e in engines if e.body.get("for")},
                                                          "enum_english": [e.id for e in engines if e.body.get("translate")]}))}
    for name, spec in slot.params.items():
        fields[name] = _field(spec)
    model = create_model(f"Slot_{slot.id.replace('-', '_')}", __base__=_Strict, **fields)
    return model


def part_of(picture: Path, frame: str, out: Path) -> Path:
    """The part of a picture an engine is shown: ``frame`` — left, top, right and bottom in shares of it. A new file; the picture stays."""
    try:
        left, top, right, bottom = (float(v) for v in frame.replace(",", " ").split())
    except ValueError:
        raise ValueError("Часть картинки — четыре числа от 0 до 1: слева, сверху, справа, снизу") from None
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("Часть картинки — четыре числа от 0 до 1, левый край левее правого, верхний выше нижнего")
    from PIL import Image, ImageOps

    with Image.open(picture) as opened:
        whole = ImageOps.exif_transpose(opened)
        w, h = whole.size
        cut = whole.crop((round(left * w), round(top * h), max(round(left * w) + 1, round(right * w)), max(round(top * h) + 1, round(bottom * h))))
        cut = cut if cut.mode in ("RGB", "RGBA", "L", "LA") else cut.convert("RGBA")
        short, long = min(cut.size), max(cut.size)
        if short < PART_SMALL:
            raise ValueError(f"Часть картинки слишком мала: {cut.size[0]}×{cut.size[1]} точек. Возьмите часть побольше или картинку крупнее")
        larger = min(PART_LEAST / short, PART_MOST / long)
        if larger > 1:      # an engine reads a small reference by its points: what is few of them is drawn as a blur
            cut = cut.resize((round(cut.size[0] * larger), round(cut.size[1] * larger)), Image.Resampling.LANCZOS)
        cut.save(out, "PNG")
    return out


def _runner(slot_id: str) -> Callable[[Dict[str, Path], BaseModel, Path], Dict[str, Path]]:
    def run(inputs: Dict[str, Path], params: BaseModel, out: Path) -> Dict[str, Path]:
        values = params.model_dump(mode="json")
        engine = ENGINES.get(values.pop("engine"))
        if engine is None or engine.slot != slot_id:
            raise ValueError("Выбранный движок больше не описан: обновите список")
        executor = EXECUTORS.get(engine.executor)
        if executor is None:
            raise ValueError(f"Нет исполнителя «{engine.executor}»")
        if paid(engine) and jobs.started_by() != "owner":
            raise ValueError(f"{engine.title} — платный движок ({paid(engine)}): его запускает только владелец в "
                             "Студии. Выберите бесплатный движок или попросите владельца.")
        state = settings(engine)
        why = executor.problem(engine, state)
        if why:
            raise ValueError(f"{engine.title}: {why}")
        never = [n for n in engine.body.get("idle", []) if n in inputs and n in SLOTS[slot_id].optional]
        if never:
            raise ValueError(f"{engine.title} не берёт: {', '.join(SLOTS[slot_id].labels.get(n, n) for n in never)}. Уберите это или выберите другой движок.")
        slot, frame, shown = SLOTS[slot_id], values.pop("part", "").strip() if "part" in SLOTS[slot_id].params else "", None
        if frame and inputs.get("image"):
            shown = part_of(Path(inputs["image"]), frame, out / f"{Path(inputs['image']).stem}-part.png")
            inputs = {**inputs, "image": shown}
        try:
            produced = executor.run(engine, state, inputs, values, out)
        finally:
            if shown is not None:
                shown.unlink(missing_ok=True)
        missing = [o for o in slot.outputs if o not in produced]
        if missing:
            raise ValueError(f"{engine.title} не отдал выходы: {', '.join(missing)}")
        return {k: Path(v) for k, v in produced.items() if k in slot.outputs or k in slot.extra_outputs}
    return run


def _slot_problem(slot_id: str) -> Callable[[], Optional[str]]:
    def problem() -> Optional[str]:
        found = engines_of(slot_id)
        if not found:
            return "нет ни одного движка"
        problems = [engine_problem(e) for e in found]
        if any(p is None for p in problems):
            return None
        return "; ".join(f"{e.title}: {p}" for e, p in zip(found, problems))
    return problem


def _needs(slot: Slot) -> Callable[[BaseModel], Optional[heavy.Needs]]:
    """How heavy a job of the chosen engine is. An engine is as heavy as its slot (``gpu``) unless its body says
    otherwise: ``"gpu": false`` — an engine of the processor, ``"gpu": true`` — a local one in a slot where the others
    are not, ``"heavy": {"ram_gb": …, "vram_gb": …}`` — heavy, and how much. Work done elsewhere is not heavy here."""
    def needs(params: BaseModel) -> Optional[heavy.Needs]:
        engine = ENGINES.get(getattr(params, "engine", ""))
        if engine is None:
            return heavy.Needs() if slot.gpu else None
        executor = EXECUTORS.get(engine.executor)
        if executor is not None and executor.elsewhere(engine, settings(engine)):
            return None
        said = engine.body.get("heavy")
        if said is None and not engine.body.get("gpu", slot.gpu):
            return None
        return heavy.Needs.read(said or {}, engine.id, model=engine.id)
    return needs


def _register_operation(slot: Slot) -> None:
    found = engines_of(slot.id)
    jobs.register(jobs.Operation(
        slot.id, slot.title, slot.inputs, params_model(slot, found), _runner(slot.id), slot.outputs,
        gpu=slot.gpu, needs=_needs(slot), remote=slot.remote, about=slot.about, labels=slot.labels, derives=True,
        problem=_slot_problem(slot.id), optional=slot.optional, extra_outputs=slot.extra_outputs,
        roles=slot.roles, ai=slot.ai, button=slot.button))


def register_pack(folder: Path) -> Dict[str, List[str]]:
    """Read ``slots/`` and ``engines/`` of a pack folder and (re)register the slots they touch.
    A broken file stops the pack with a clear error: half a pack is worse than none."""
    folder = Path(folder)
    slots = [parse_slot(_read(p), p.name) for p in sorted((folder / "slots").glob("*.json"))]
    engines = [parse_engine(_read(p), folder, p.name) for p in sorted((folder / "engines").glob("*.json"))]
    with _GUARD:
        for s in slots:
            SLOTS[s.id] = s
        for e in engines:  # an engine of a slot from a pack not read yet waits for that pack
            ENGINES[e.id] = e
        touched = sorted({s.id for s in slots} | {e.slot for e in engines})
        for sid in touched:
            if sid in SLOTS:
                _register_operation(SLOTS[sid])
    return {"slots": [s.id for s in slots], "engines": [e.id for e in engines]}


def orphans() -> List[str]:
    """Engines whose slot no loaded pack describes: shown as a problem, never silently dropped."""
    return [f"{e.source or e.id}: слот «{e.slot}» не описан ни одним пакетом" for e in ENGINES.values()
            if e.slot not in SLOTS]


def describe(state_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Slots with their engines and whether each can run here, for the Studio, the CLI and agents."""
    result = []
    for slot in SLOTS.values():
        result.append({
            "id": slot.id, "title": slot.title, "about": slot.about, "inputs": slot.inputs,
            "optional": slot.optional, "outputs": slot.outputs, "extra_outputs": slot.extra_outputs,
            "labels": slot.labels,
            "engines": [{"id": e.id, "title": e.title, "about": e.about, "executor": e.executor,
                         "runtime": e.runtime, "fields": e.fields, "problem": engine_problem(e, state_dir),
                         "paid": paid(e)}
                        for e in in_order(engines_of(slot.id))],
        })
    return result
