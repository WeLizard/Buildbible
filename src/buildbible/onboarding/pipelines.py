"""Pipelines with the owner's gates (V-85, docs/plan/PIPELINES.md).

A **pipeline** is data in a pack's ``pipelines/<id>.json``: the inputs and fields of a run and its steps. A step
names an operation (a slot of ``engines.py`` or any registered operation), its parameters (``"{{field}}"`` takes a
field of the run), where its inputs come from (``input.<name>`` — an input of the run, ``<step>.<output>`` — the
approved take of an earlier step) and whether a gate stands after it.

A **run** lives in the companion (``pipelines/<run>.json``); each **take** is an ordinary job. When a take of a
gated step is ready the run waits: the owner looks at it in place and approves it or rejects it with a comment.
An approved take is kept as an asset revision and every approved take starts the next step; a rejected take stays
in the history with its comment, and «ещё дубль» runs the step again with edited fields. A step without a gate
passes its takes on by itself. Only the owner gives a verdict; agents start runs, read them and see the comments.
"""
from __future__ import annotations

import contextlib
import re
import threading
import uuid
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import ValidationError, create_model

from . import engines, jobs
from .changes import _now, _read_json, _record, file_lock

ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
RUN_ID = re.compile(r"^p-[0-9a-f]{20}$")
REF = re.compile(r"^(input|[a-z0-9][a-z0-9-]{0,63})\.([a-z][a-z0-9_]{0,39})$")
WHOLE = re.compile(r"^\{\{([a-z][a-z0-9_]{0,39})\}\}$")
COMMENT_LIMIT = 2000
TAKES_PER_STEP = 40  # a runaway loop of retakes stops here; the owner sees why
VERDICTS = ("approved", "rejected")
LIVE = ("queued", "running")
PIPELINES: Dict[str, Dict[str, Any]] = {}
# Threads of one process; the file lock below keeps the Studio and the CLI apart. It is held while a take starts, which may load the
# workshops (``jobs.ensure_loaded``): nothing a workshop does at its loading may take it.
_LOCK = threading.RLock()
_HELD = threading.local()


@contextlib.contextmanager
def _locked(companion: Path):
    """Runs of a companion change one at a time, across threads and processes."""
    with _LOCK:
        if getattr(_HELD, "depth", 0):
            _HELD.depth += 1
            try:
                yield
            finally:
                _HELD.depth -= 1
            return
        with file_lock(Path(companion) / "pipelines" / ".lock", 30.0, "pipeline runs"):
            _HELD.depth = 1
            try:
                yield
            finally:
                _HELD.depth = 0


# ---- definitions ---------------------------------------------------------------------------------------

def parse(data: Dict[str, Any], source: str = "") -> Dict[str, Any]:
    """Check the shape of a pipeline file. Whether its operations exist is checked when it is listed or run:
    operations of other packs may load later."""
    where = source or "конвейер"
    if not isinstance(data.get("id"), str) or not ID.match(data["id"]):
        raise ValueError(f"{where}: id конвейера — строчная латиница, цифры и дефис")
    if not isinstance(data.get("title"), str) or not data["title"].strip():
        raise ValueError(f"{where}: нужно название title")
    inputs = data.get("inputs") or {}
    if not isinstance(inputs, dict) or not all(engines.FIELD.match(k) and isinstance(v, dict) for k, v in inputs.items()):
        raise ValueError(f"{where}: inputs — объект {{имя: {{title, optional}}}}")
    params = data.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError(f"{where}: params — объект полей")
    checked_params = {k: engines._param_spec(k, v, where) for k, v in params.items()}
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError(f"{where}: нужен хотя бы один шаг")
    seen: List[str] = []
    checked_steps = []
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"{where}: шаг {i} — объект")
        sid = step.get("id")
        if not isinstance(sid, str) or not ID.match(sid) or sid == "input" or sid in seen:
            raise ValueError(f"{where}: у шага {i} нужен свой id (не input)")
        if not isinstance(step.get("operation"), str) or not step["operation"]:
            raise ValueError(f"{where}: у шага {sid} нужна operation")
        refs = step.get("inputs") or {}
        if not isinstance(refs, dict):
            raise ValueError(f"{where}: inputs шага {sid} — объект")
        for name, ref in refs.items():
            m = REF.match(ref) if isinstance(ref, str) else None
            if not m or (m.group(1) == "input" and m.group(2) not in inputs) or (m.group(1) != "input" and m.group(1) not in seen):
                raise ValueError(f"{where}: вход {name} шага {sid} должен ссылаться на вход прогона "
                                 f"(input.<имя>) или на выход прежнего шага (<шаг>.<выход>), а не {ref!r}")
        sparams = step.get("params") or {}
        if not isinstance(sparams, dict):
            raise ValueError(f"{where}: params шага {sid} — объект")
        for value in sparams.values():
            m = WHOLE.match(value) if isinstance(value, str) else None
            if m and m.group(1) not in checked_params:
                raise ValueError(f"{where}: шаг {sid} берёт поле {m.group(1)}, которого нет в params конвейера")
        edit = step.get("edit") or []
        if not isinstance(edit, list) or not all(isinstance(e, str) for e in edit):
            raise ValueError(f"{where}: edit шага {sid} — список полей, которые владелец правит у дубля")
        seen.append(sid)
        checked_steps.append({"id": sid, "title": str(step.get("title") or sid), "operation": step["operation"],
                              "inputs": dict(refs), "params": dict(sparams), "edit": list(edit),
                              "gate": bool(step.get("gate", True))})
    return {"id": data["id"], "title": data["title"].strip(), "about": str(data.get("about") or ""),
            "inputs": {k: {"title": str(v.get("title") or k), "optional": bool(v.get("optional"))}
                       for k, v in inputs.items()},
            "params": checked_params, "steps": checked_steps, "source": source}


def register_pack(folder: Path) -> Dict[str, List[str]]:
    """Slots, engines and pipelines of a pack folder (``slots/``, ``engines/``, ``pipelines/``)."""
    folder = Path(folder)
    found = engines.register_pack(folder)
    defs = []
    for path in sorted((folder / "pipelines").glob("*.json")):
        defs.append(parse(engines._read(path), path.name))
    # Without the lock of the runs: this is done while the workshops load, and whoever changes a run may be waiting for that.
    PIPELINES.update({d["id"]: d for d in defs})
    return {**found, "pipelines": [d["id"] for d in defs]}


def problem(pipeline: Dict[str, Any], fresh: bool = False) -> Optional[str]:
    """Why the pipeline cannot run here: a missing operation, a step input the operation does not take."""
    for step in pipeline["steps"]:
        op = jobs.find_operation(step["operation"])
        if op is None:
            return f"шаг «{step['title']}»: операция {step['operation']} не загружена"
        names = set(step["inputs"])
        if not set(op.inputs) <= names or not names <= set(op.inputs) | set(op.optional):
            return f"шаг «{step['title']}»: операция ждёт входы {op.inputs}, конвейер даёт {sorted(names)}"
        for ref in step["inputs"].values():
            src, _, out = ref.partition(".")
            if src != "input":
                prev = next(s for s in pipeline["steps"] if s["id"] == src)
                prev_op = jobs.find_operation(prev["operation"])
                if prev_op is not None and out not in prev_op.outputs:
                    return f"шаг «{step['title']}» берёт {ref}, а у шага «{prev['title']}» такого выхода нет"
        why = jobs._problem(op, fresh)
        if why:
            return f"шаг «{step['title']}»: {why}"
    return None


def _params_model(pipeline: Dict[str, Any]) -> type:
    fields: Dict[str, Any] = {name: engines._field(spec) for name, spec in pipeline["params"].items()}
    return create_model(f"Run_{pipeline['id'].replace('-', '_')}", __base__=engines._Strict, **fields)


def _step_schema(step: Dict[str, Any]) -> Dict[str, Any]:
    op = jobs.find_operation(step["operation"])
    if op is None or not step["edit"]:
        return {}
    props = op.params.model_json_schema().get("properties", {})
    return {k: props[k] for k in step["edit"] if k in props}


def _output_labels(step: Dict[str, Any]) -> Dict[str, str]:
    """The owner's words for the step's output names, so a take shows «клип движения», not ``motion_glb``."""
    op = jobs.find_operation(step["operation"])
    return {name: op.labels[name] for name in op.outputs if name in op.labels} if op else {}


def describe(pipeline: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": pipeline["id"], "title": pipeline["title"], "about": pipeline["about"],
            "inputs": pipeline["inputs"], "params": _params_model(pipeline).model_json_schema(),
            "steps": [{"id": s["id"], "title": s["title"], "operation": s["operation"], "gate": s["gate"],
                       "edit": _step_schema(s),
                       "operation_title": jobs.title_of(s["operation"])}
                      for s in pipeline["steps"]],
            "problem": problem(pipeline)}


def listing() -> List[Dict[str, Any]]:
    # Describing unavailable operations may load workbench packs and add pipelines. Iterate a snapshot.
    return [describe(p) for p in tuple(PIPELINES.values())]


# ---- runs ----------------------------------------------------------------------------------------------

def _file(companion: Path, run: str) -> Path:
    if not RUN_ID.match(str(run)):
        raise ValueError(f"Нет прогона {run}")
    return Path(companion) / "pipelines" / f"{run}.json"


def _load(companion: Path, run: str) -> Dict[str, Any]:
    data = _read_json(_file(companion, run), None)
    if not isinstance(data, dict):
        raise ValueError(f"Нет прогона {run}")
    return data


def _save(companion: Path, data: Dict[str, Any]) -> None:
    from .changes import _write_json
    _write_json(_file(companion, data["id"]), data)


def _definition(data: Dict[str, Any]) -> Dict[str, Any]:
    """The pipeline as it was when the run started: a later edit of the file does not change a run under way."""
    return data["definition"]


def _resolve(value: Any, params: Dict[str, Any]) -> Any:
    if isinstance(value, str):
        m = WHOLE.match(value)
        if m:
            return params.get(m.group(1))
    if isinstance(value, dict):
        return {k: _resolve(v, params) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, params) for v in value]
    return value


def _take(data: Dict[str, Any], step_id: str, n: int) -> Dict[str, Any]:
    step = next((s for s in data["steps"] if s["id"] == step_id), None)
    if step is None:
        raise ValueError(f"В прогоне нет шага {step_id}")
    take = next((t for t in step["takes"] if t["n"] == n), None)
    if take is None:
        raise ValueError(f"У шага {step_id} нет дубля {n}")
    return take


def _ancestors(data: Dict[str, Any], parent: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """The approved take of every earlier step this take descends from, by step id."""
    found: Dict[str, Dict[str, Any]] = {}
    while parent:
        take = _take(data, parent["step"], parent["n"])
        found[parent["step"]] = take
        parent = take.get("parent")
    return found


def _start_take(companion: Path, data: Dict[str, Any], index: int, by: str, parent: Optional[Dict[str, Any]],
                edits: Optional[Dict[str, Any]] = None, comment: str = "",
                state_dir: Optional[Path] = None, *, attempt_of: Optional[Dict[str, Any]] = None,
                review_required: bool = False) -> Dict[str, Any]:
    definition = _definition(data)
    sdef = definition["steps"][index]
    step = data["steps"][index]
    if len(step["takes"]) >= TAKES_PER_STEP:
        raise ValueError(f"У шага «{sdef['title']}» уже {TAKES_PER_STEP} дублей: начните новый прогон")
    # a gated operation carries the owner's own values: a text like «{{x}}» in them is not a field of a run
    literal = definition.get("source") == "gated"
    params = dict(sdef["params"]) if literal else _resolve(sdef["params"], data["params"])
    params = {k: v for k, v in params.items() if v is not None}
    allowed = set(sdef["edit"])
    for key, value in (edits or {}).items():
        if key not in allowed:
            raise ValueError(f"Поле {key} у шага «{sdef['title']}» не правится")
        params[key] = value
    chain = _ancestors(data, parent)
    inputs: Dict[str, str] = {}
    for name, ref in sdef["inputs"].items():
        src, _, out = ref.partition(".")
        if src == "input":
            if out in data["inputs"]:
                inputs[name] = data["inputs"][out]
            continue
        kept = (chain.get(src) or {}).get("kept", {}).get(out)
        if not kept:
            raise ValueError(f"Шагу «{sdef['title']}» нужен утверждённый выход {ref}")
        inputs[name] = kept
    n = max((t["n"] for t in step["takes"]), default=0) + 1
    take: Dict[str, Any] = {"n": n, "status": "queued", "job": None, "parent": parent, "params": params,
                            "edits": dict(edits or {}), "note": comment[:COMMENT_LIMIT], "by": by, "at": _now(),
                            "verdict": None, "comment": "", "kept": {}, "error": None}
    if attempt_of is not None:
        take["attempt_of"] = attempt_of
    if review_required:
        take["review_required"] = True
    step["takes"].append(take)
    try:
        started = jobs.start_job(companion, by, sdef["operation"], inputs, params, background=True,
                                 state_dir=state_dir,
                                 origin={"pipeline_run": data["id"], "step": sdef["id"],
                                         **({"thing": data["thing"]} if data.get("thing") else {}),
                                         **({"resource_id": data["resource_id"]} if data.get("resource_id") else {})},
                                 binding=(data.get("binding") if (data.get("binding") or {}).get("step") == sdef["id"] else None))
    except (ValueError, jobs.Conflict) as exc:
        take.update(status="failed", error=str(exc)[:1000])
        return take
    # the job may already be over when start_job returns: _advance reads its real outcome from the journal
    if started.get("binding"):
        # start_job resolves the only output of a single-output operation.
        data["binding"] = started["binding"]
    take.update(job=started["id"], status="queued")
    return take


def start_run(companion: Path, by: str, pipeline_id: str, inputs: Dict[str, str], params: Dict[str, Any],
              state_dir: Optional[Path] = None, *, binding: Optional[Dict[str, Any]] = None,
              thing: Optional[str] = None) -> Dict[str, Any]:
    """Start a run: validate its fields and inputs and start the first step."""
    jobs._check(jobs.BY, "author", by)
    pipeline = PIPELINES.get(pipeline_id)
    if pipeline is None:
        raise ValueError(f"Нет конвейера {pipeline_id}")
    why = problem(pipeline, fresh=True)
    if why:
        raise ValueError(why)
    try:
        checked = _params_model(pipeline)(**params).model_dump(mode="json")
    except ValidationError as exc:
        err = exc.errors()[0]
        raise ValueError(f"Поле {'.'.join(map(str, err['loc']))}: {err['msg']}") from exc
    companion = Path(companion)
    resource_id = None
    if thing is not None:
        if not isinstance(thing, str):
            raise ValueError("Укажите вещь проекта по её ID")
        from . import dossier_resources
        thing, resource_id = dossier_resources.resolve_target(companion, thing)
    binding_target = (thing, resource_id) if thing is not None else None
    binding = jobs._validated_binding(companion, binding, resolved_target=binding_target)
    if binding is not None and binding.get("step") not in {step["id"] for step in pipeline["steps"]}:
        raise ValueError(f"Pipeline {pipeline_id} has no step {binding.get('step')}")
    return _begin(companion, by, pipeline, inputs, checked, state_dir, binding=binding,
                  thing=thing, resource_id=resource_id)


GATED_STEP = "take"


def gated(operation: str, params: Dict[str, Any], title: str = "",
          edit: Optional[List[str]] = None) -> Dict[str, Any]:
    """Any operation as a run of one gated step: the owner judges each take where the work is done (V-89,
    «на каждом этапе приёмка»). Its fields are the operation's own; ``edit`` names those the owner may change
    for the next take (all of them when not given)."""
    op = jobs.find_operation(operation)
    if op is None:
        raise ValueError(f"Нет операции {operation}")
    try:
        checked = op.params(**params).model_dump(mode="json")
    except ValidationError as exc:
        err = exc.errors()[0]
        raise ValueError(f"Поле {'.'.join(map(str, err['loc']))}: {err['msg']}") from exc
    names = [*op.inputs, *(n for n in op.optional if n not in op.inputs)]
    return {"id": operation, "title": (title or op.title).strip()[:200], "about": op.about,
            "inputs": {n: {"title": op.labels.get(n, n), "optional": n not in op.inputs} for n in names},
            "params": {},
            "steps": [{"id": GATED_STEP, "title": op.title, "operation": operation,
                       "inputs": {n: f"input.{n}" for n in names}, "params": checked,
                       "edit": _editable(op, edit), "gate": True}],
            "source": "gated"}


def _editable(op: Any, edit: Optional[List[str]]) -> List[str]:
    fields = list(op.params.model_json_schema().get("properties", {}))
    if edit is None:
        return fields
    unknown = [name for name in edit if name not in fields]
    if unknown:
        raise ValueError(f"У операции {op.id} нет полей {', '.join(unknown)}")
    return list(dict.fromkeys(edit))


def start_gated(companion: Path, by: str, operation: str, inputs: Dict[str, str], params: Dict[str, Any],
                title: str = "", edit: Optional[List[str]] = None,
                state_dir: Optional[Path] = None, *, binding: Optional[Dict[str, Any]] = None,
                thing: Optional[str] = None) -> Dict[str, Any]:
    """Start one operation with a gate after it; 👎 with «ещё дубль» runs it again with the edited fields. An input
    may also be an output of a finished job (``job:<job>/<output>@<sha256>``): a take nobody has judged yet."""
    jobs._check(jobs.BY, "author", by)
    pipeline = gated(operation, params, title, edit)
    why = problem(pipeline, fresh=True)
    if why:
        raise ValueError(why)
    if binding is not None:
        binding = jobs._validated_binding(companion, binding)
        if binding.get("step", GATED_STEP) != GATED_STEP:
            raise ValueError("У одиночного запуска только один шаг take")
        binding["step"] = GATED_STEP
    resource_id = None
    if thing is not None:
        from . import dossier_resources
        thing, resource_id = dossier_resources.resolve_target(Path(companion), thing)
    return _begin(Path(companion), by, pipeline, inputs, {}, state_dir, binding=binding, thing=thing,
                  resource_id=resource_id)


def _begin(companion: Path, by: str, pipeline: Dict[str, Any], inputs: Dict[str, str], checked: Dict[str, Any],
           state_dir: Optional[Path], *, binding: Optional[Dict[str, Any]] = None,
           thing: Optional[str] = None, resource_id: Optional[str] = None) -> Dict[str, Any]:
    unknown = set(inputs) - set(pipeline["inputs"])
    if unknown:
        raise ValueError(f"У конвейера нет входов {sorted(unknown)}")
    missing = [k for k, v in pipeline["inputs"].items() if not v["optional"] and k not in inputs]
    if missing:
        raise ValueError(f"Нужны входы: {', '.join(missing)}")
    for ref in inputs.values():
        if pipeline.get("source") == "gated" and str(ref).startswith(jobs.JOB_INPUT):
            jobs.job_output_file(companion, str(ref))
            continue
        asset, _, sha = str(ref).partition("@")
        jobs._check(jobs.ASSET_ID, "asset", asset)
        jobs._check(jobs.SHA, "revision", sha)
    run = "p-" + uuid.uuid4().hex[:20]
    data = {"id": run, "pipeline": pipeline["id"], "title": pipeline["title"], "by": by, "at": _now(),
            "inputs": dict(inputs), "params": checked, "definition": deepcopy(pipeline), "stopped": False,
            "steps": [{"id": s["id"], "takes": []} for s in pipeline["steps"]]}
    if binding is not None:
        data["binding"] = binding
    if thing is not None:
        data["thing"] = thing
        data["resource_id"] = resource_id
    elif binding is not None and binding.get("type") == "resource":
        data["thing"] = binding["thing"]
        data["resource_id"] = binding["resource_id"]
    with _locked(companion):
        _start_take(Path(companion), data, 0, by, None, state_dir=state_dir)
        _save(Path(companion), data)
    _record(Path(companion), by, "pipeline_started", None, f"{pipeline['title']}: прогон начат", ref=run)
    return run_state(companion, run, state_dir=state_dir)


def _keep(companion: Path, data: Dict[str, Any], step_id: str, take: Dict[str, Any], by: str) -> None:
    """An approved take becomes revisions of new assets, one per output: the next step reads them."""
    state = jobs.job_state(companion, take["job"])
    binding = take.get("binding") or state.get("binding") or data.get("binding")
    if binding and binding.get("step") == step_id and binding.get("output") not in state["outputs"]:
        raise ValueError("Указанный для движения выход не создан")
    for output in state.get("outputs", {}):
        if output in take["kept"]:
            continue
        # always a new asset: a name somebody took before (an agent's import) must never stand in for the take
        base = f"pl-{data['id'][2:14]}-{step_id[:24]}-{take['n']}-{output[:24]}".replace("_", "-").rstrip("-")
        asset, extra = base, 1
        while jobs.asset_exists(companion, asset):
            extra += 1
            asset = f"{base}-{extra}"
        selected_binding = (binding if isinstance(binding, dict) and binding.get("step") == step_id
                            and binding.get("output") == output else None)
        kept = jobs.keep_output(companion, by, take["job"], output, asset, any_operation=True,
                                binding=selected_binding)
        take["kept"][output] = f"{asset}@{kept['sha']}"
        if kept.get("resource_warning"):
            take.setdefault("resource_warnings", {})[output] = kept["resource_warning"]


def _advance(companion: Path, data: Dict[str, Any], state_dir: Optional[Path], start: bool = True) -> bool:
    """Bring takes up to date with their jobs and pass approved takes on. True when something changed.
    ``start=False`` only reads: a short-lived reader (``buildbible pipeline status``) must not start a take
    that would die with it."""
    changed = False
    definition = _definition(data)
    live = jobs.job_states(companion, [t["job"] for s in data["steps"] for t in s["takes"]
                                       if t["status"] in LIVE and t["job"]])
    for index, step in enumerate(data["steps"]):
        sdef = definition["steps"][index]
        for take in step["takes"]:
            if take["status"] in LIVE and take["job"]:
                state = live.get(take["job"]) or jobs.job_states(companion, [take["job"]]).get(take["job"])
                if state is None:  # a take started in this pass is read on its own
                    take.update(status="failed", error="задание пропало")
                    changed = True
                    continue
                if state["status"] == "preview":
                    take.update(status="review" if sdef["gate"] else "approved")
                    if not sdef["gate"]:
                        take.update(verdict="approved", comment="", verdict_by="pipeline", verdict_at=_now())
                    changed = True
                elif state["status"] in jobs.TERMINAL:
                    take.update(status="failed" if state["status"] != "cancelled" else "cancelled",
                                error=(state.get("error") or state["status"])[:1000])
                    changed = True
                elif state["status"] != take["status"]:
                    take["status"] = state["status"]
                    changed = True
            if take["status"] == "approved" and not take.get("passed") and not data.get("stopped") and start:
                # the owner's 👍 makes the next take the owner's; an ungated step acts for whoever started the run
                by = "owner" if take.get("verdict_by") == "owner" else data["by"]
                try:
                    _keep(companion, data, sdef["id"], take, by)
                except ValueError as exc:  # the verdict stands; the next reading tries again
                    take["error"] = f"выход не сохранился: {exc}"[:1000]
                    changed = True
                    continue
                take.update(passed=True, error=None)
                changed = True
                if index + 1 < len(data["steps"]):
                    try:
                        _start_take(companion, data, index + 1, by, {"step": sdef["id"], "n": take["n"]},
                                    state_dir=state_dir)
                    except ValueError as exc:  # e.g. too many takes: said on the take, the run stays readable
                        take["error"] = f"следующий шаг не начат: {exc}"[:1000]
    return changed


def _summary(data: Dict[str, Any]) -> Dict[str, Any]:
    takes = [t for s in data["steps"] for t in s["takes"]]
    last = data["steps"][-1]["takes"]
    if any(t["status"] == "approved" for t in last):
        status = "done"
    elif data.get("stopped"):
        status = "stopped"
    elif any(t["status"] in LIVE for t in takes):
        status = "running"
    elif any(t["status"] == "review" for t in takes):
        status = "review"
    else:
        status = "waiting"  # every take rejected or failed: the owner decides whether to take again
    return {"id": data["id"], "pipeline": data["pipeline"], "title": data["title"], "by": data["by"], "at": data["at"],
            **({"thing": data["thing"]} if data.get("thing") else {}),
            **({"resource_id": data["resource_id"]} if data.get("resource_id") else {}),
            "status": status, "review": sum(1 for t in takes if t["status"] == "review"),
            "approved": sum(1 for t in last if t["status"] == "approved")}


def run_state(companion: Path, run: str, state_dir: Optional[Path] = None, *, start: bool = True) -> Dict[str, Any]:
    """The run with every take, brought up to date with its jobs. Reading it moves an approved take on, so a
    restart of the Studio or a lost notice never leaves a run standing; a take whose process is gone (a closed
    agent session or command line) becomes failed instead of running forever."""
    return run_states(companion, [run], state_dir, start=start)[0]


def run_states(companion: Path, runs: List[str], state_dir: Optional[Path] = None, *,
               start: bool = True) -> List[Dict[str, Any]]:
    """Several runs read together, as ``run_state`` reads one: a screen of many runs asks for the jobs once."""
    companion = Path(companion)
    if not runs:
        return []
    jobs.recover_jobs(companion, "процесс, запустивший задание, закрылся")
    read = []
    with _locked(companion):
        for run in runs:
            data = _load(companion, run)
            if _advance(companion, data, state_dir, start):
                _save(companion, data)
            read.append(data)
    return [_told(companion, data) for data in read]


def _told(companion: Path, data: Dict[str, Any]) -> Dict[str, Any]:
    definition = _definition(data)
    known = jobs.job_states(companion, [t["job"] for s in data["steps"] for t in s["takes"] if t.get("job")])
    steps = []
    for index, step in enumerate(data["steps"]):
        sdef = definition["steps"][index]
        takes = []
        for take in step["takes"]:
            job = known.get(take.get("job") or "", {})
            takes.append({**take, "outputs": job.get("outputs", {}), "progress": job.get("progress")})
        steps.append({"id": sdef["id"], "title": sdef["title"], "operation": sdef["operation"], "gate": sdef["gate"],
                      "edit": _step_schema(sdef), "labels": _output_labels(sdef), "takes": takes})
    return {**_summary(data), "inputs": data["inputs"], "params": data["params"], "about": definition["about"],
            "steps": steps, "stopped": bool(data.get("stopped")),
            **({"binding": data["binding"]} if data.get("binding") is not None else {})}


def list_runs(companion: Path, limit: int = 30) -> List[Dict[str, Any]]:
    folder = Path(companion) / "pipelines"
    runs = []
    for path in sorted(folder.glob("p-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        data = _read_json(path, None)
        if isinstance(data, dict) and RUN_ID.match(str(data.get("id"))):
            runs.append(_summary(data))
    return runs


def _review_bound(take: Dict[str, Any]) -> bool:
    return bool(take.get("review") is not None or take.get("review_required"))


def _review_cas(companion: Path, take: Dict[str, Any], expected: Optional[int],
                target: Optional[Dict[str, str]]) -> Dict[str, Any]:
    """Check under the pipeline lock: no action can refer to an alias, another job or a stale draft."""
    saved = take.get("review")
    revision = saved["revision"] if saved is not None else 0
    if type(expected) is not int or expected != revision:
        raise jobs.Conflict("Take review has changed. Reload the exact take before deciding.")
    if (not isinstance(target, dict) or set(target) != {"job", "output", "sha"}
            or any(not isinstance(value, str) or not value for value in target.values())
            or target["job"] != take.get("job") or (saved is not None and target != saved["target"])):
        raise jobs.Conflict("Review belongs to a different take output.")
    try:
        job, output, sha = (target[name] for name in ("job", "output", "sha"))
        _, pinned = jobs.job_output_file(companion, f"job:{job}/{output}@{sha}")
    except (ValueError, OSError) as exc:
        raise jobs.Conflict("The reviewed output no longer matches the recorded take.") from exc
    if pinned != target:
        raise jobs.Conflict("Review must refer to the exact job output.")
    return saved if saved is not None else {"revision": 0, "target": dict(target), "draft": None, "rounds": []}


def review_take(companion: Path, by: str, run: str, step_id: str, n: int, action: str,
                expected_revision: int, target: Dict[str, str], *, text: Optional[str] = None,
                state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Edit a draft or seal a round on the very same take. Neither operation approves nor generates."""
    if by != "owner":
        raise PermissionError("Only the owner can change take review.")
    if action not in ("draft", "submit", "discard"):
        raise ValueError("Review action must be draft, submit or discard.")
    if action == "draft":
        if not isinstance(text, str) or len(text.strip()) > COMMENT_LIMIT:
            raise ValueError("Review draft must be text within the comment limit.")
    elif text is not None:
        raise ValueError("Only draft accepts text.")
    companion = Path(companion)
    with _locked(companion):
        data = _load(companion, run)
        _advance(companion, data, state_dir, start=False)
        take = _take(data, step_id, n)
        if data.get("stopped") or take["status"] != "review":
            raise jobs.Conflict("This take is not open for review.")
        review = _review_cas(companion, take, expected_revision, target)
        if action == "draft":
            review["draft"] = {"text": text.strip(), "by": by, "at": _now()}
        else:
            if review["draft"] is None:
                raise jobs.Conflict("There is no draft to submit or discard.")
            if action == "submit":
                if len(review["rounds"]) >= TAKES_PER_STEP:
                    raise ValueError("The maximum number of rounds for this take was reached.")
                review["rounds"].append({**review["draft"], "n": len(review["rounds"]) + 1,
                                         "submitted_at": _now()})
            review["draft"] = None
        review["revision"] += 1
        take["review"] = review
        _save(companion, data)
    return run_state(companion, run, state_dir=state_dir, start=False)


def _retry_edits(data: Dict[str, Any], step_index: int, take: Dict[str, Any],
                 edits: Optional[Dict[str, Any]], state_dir: Optional[Path]) -> Dict[str, Any]:
    """Validate edited fields before sealing a rejection or allocating any new take."""
    step = _definition(data)["steps"][step_index]
    combined = {**take.get("edits", {}), **(edits or {})}
    unknown = set(combined) - set(step["edit"])
    if unknown:
        raise ValueError(f"Поле {min(unknown)} у шага «{step['title']}» не правится")
    operation = jobs.find_operation(step["operation"], state_dir)
    if operation is None:
        raise ValueError("The operation for this take is no longer available.")
    try:
        operation.params(**{**take["params"], **combined})
    except ValidationError as exc:
        raise ValueError("Bad retake parameters: " + exc.errors()[0]["msg"]) from exc
    if len(data["steps"][step_index]["takes"]) >= TAKES_PER_STEP:
        raise ValueError("The maximum number of takes for this step was reached.")
    return combined


def verdict(companion: Path, run: str, step_id: str, n: int, value: str, comment: str = "", *,
            again: bool = False, edits: Optional[Dict[str, Any]] = None,
            state_dir: Optional[Path] = None, review_revision: Optional[int] = None,
            review_target: Optional[Dict[str, str]] = None,
            binding: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The owner's 👍 or 👎 on a take that waits at a gate. 👍 passes it on; 👎 keeps it with the comment and,
    with ``again``, runs the step once more from the same point with the edited fields."""
    if value not in VERDICTS:
        raise ValueError("Оценка — approved или rejected")
    comment = (comment or "").strip()
    if len(comment) > COMMENT_LIMIT:
        raise ValueError(f"Комментарий длиннее {COMMENT_LIMIT} знаков")
    companion = Path(companion)
    with _locked(companion):
        data = _load(companion, run)
        _advance(companion, data, state_dir, start=False)
        take = _take(data, step_id, n)
        if data.get("stopped"):
            raise ValueError("Прогон остановлен")
        if take["status"] != "review" and (_review_bound(take) or review_revision is not None
                                          or review_target is not None):
            raise jobs.Conflict("This take is no longer open for a verdict.")
        if take["status"] != "review":
            raise ValueError(f"Дубль {n} шага {step_id} не ждёт оценки (сейчас: {take['status']})")
        bound = _review_bound(take)
        review = None
        if bound or review_revision is not None or review_target is not None:
            review = _review_cas(companion, take, review_revision, review_target)
            if review["draft"] is not None or not review["rounds"]:
                raise jobs.Conflict("Submit a review round before recording a verdict.")
        index = next(i for i, s in enumerate(data["steps"]) if s["id"] == step_id)
        retry = _retry_edits(data, index, take, edits, state_dir) if value == "rejected" and again else None
        if binding is not None:
            if value != "approved":
                raise ValueError("A movement binding can be added only while approving a take")
            binding = jobs._validated_binding(companion, binding, output=binding.get("output"))
            if binding.get("step") != step_id or not binding.get("output"):
                raise ValueError("A pipeline verdict binding needs this step id and one selected output")
            existing = data.get("binding") or {}
            if existing.get("step") == step_id and existing != binding:
                raise ValueError("Привязку выбранного выхода уже задали при запуске")
            produced = jobs.job_state(companion, take["job"])["outputs"].get(binding["output"])
            if not produced:
                raise ValueError("У дубля нет указанного выхода движения")
            jobs._validate_bound_media(produced["file"], binding)
            take["binding"] = binding
        take.update(status=value, verdict=value, comment=comment, verdict_by="owner", verdict_at=_now())
        if review is not None:
            review.update(revision=review["revision"] + 1, verdict_round=review["rounds"][-1]["n"])
        if retry is not None:
            _start_take(companion, data, index, "owner", take.get("parent"), retry, comment, state_dir,
                        attempt_of={"step": step_id, "n": n}, review_required=bound)
        _advance(companion, data, state_dir)
        _save(companion, data)
    title = _definition(data)["steps"][index]["title"]
    word = "утверждён" if value == "approved" else "брак"
    _record(companion, "owner", "pipeline_verdict", None,
            f"{data['title']} — {title}, дубль {n}: {word}" + (f". {comment}" if comment else ""),
            ref=run, step=step_id, take=n, verdict=value)
    return run_state(companion, run, state_dir=state_dir)


def again(companion: Path, by: str, run: str, step_id: str, parent: Optional[Dict[str, Any]] = None,
          edits: Optional[Dict[str, Any]] = None, comment: str = "",
          state_dir: Optional[Path] = None, *, source_take: Optional[int] = None,
          review_revision: Optional[int] = None, review_target: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """One more take of a step, from the given approved take of the step before it (or the run's inputs)."""
    jobs._check(jobs.BY, "author", by)
    companion = Path(companion)
    with _locked(companion):
        data = _load(companion, run)
        if data.get("stopped"):
            raise ValueError("Прогон остановлен")
        index = next((i for i, s in enumerate(data["steps"]) if s["id"] == step_id), None)
        if index is None:
            raise ValueError(f"В прогоне нет шага {step_id}")
        latest = data["steps"][index]["takes"][-1] if data["steps"][index]["takes"] else None
        source = None
        if source_take is not None:
            if by != "owner":
                raise PermissionError("Only the owner can start a retake of a reviewed take.")
            source = _take(data, step_id, source_take)
            if source is not latest or source["status"] not in ("rejected", "failed", "cancelled"):
                raise jobs.Conflict("Retake must use the latest rejected, failed, or cancelled take of this step.")
            if (source["status"] == "rejected" and _review_bound(source)) or (
                    review_revision is not None or review_target is not None):
                _review_cas(companion, source, review_revision, review_target)
            if parent is not None and parent != source.get("parent"):
                raise jobs.Conflict("Retake must use the same parent as the reviewed take.")
            parent = source.get("parent")
            edits = _retry_edits(data, index, source, edits, state_dir)
        elif ((latest and _review_bound(latest) and latest["status"] != "approved")
              or review_revision is not None or review_target is not None):
            # A reviewed take still in review or not passed needs the exact reviewed retake; after an approved
            # one a plain variant stays possible, as before the review rounds.
            raise jobs.Conflict("Specify the exact rejected take and current review revision for this retake.")
        if index > 0:
            prev = _definition(data)["steps"][index - 1]["id"]
            if parent is None:
                approved = [t for t in data["steps"][index - 1]["takes"] if t["status"] == "approved"]
                if not approved:
                    raise ValueError("Сначала утвердите дубль прежнего шага")
                parent = {"step": prev, "n": approved[-1]["n"]}
            elif parent.get("step") != prev or _take(data, prev, int(parent.get("n", 0)))["status"] != "approved":
                raise ValueError("Дубль берётся только от утверждённого дубля прежнего шага")
        else:
            parent = None
        take = _start_take(companion, data, index, by, parent, edits, (comment or "").strip(), state_dir,
                           attempt_of={"step": step_id, "n": source_take} if source is not None else None,
                           review_required=source is not None and _review_bound(source))
        _save(companion, data)
    if take["status"] == "failed":
        raise ValueError(take["error"] or "дубль не запустился")
    return run_state(companion, run, state_dir=state_dir)


COMPARE = "frames-sheet"  # the review sheet «до | после» of BuildBible (extensions/workbench/frames.py)
PICTURE = re.compile(r"\.(png|jpe?g|webp|gif|bmp|tiff?|mp4|mov|webm|mkv|m4v|avi)$", re.IGNORECASE)
MOVING = re.compile(r"\.(mp4|mov|webm|mkv|m4v|avi)$", re.IGNORECASE)
COMPARE_ATTEMPTS = 20  # sheets of one pair that may fail before the owner has to make another take


def compare_takes(companion: Path, by: str, run: str, step_id: str, a: int, b: int,
                  state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Take ``b`` of a step against take ``a``: one review sheet «до | после» with the difference map for every
    picture or video output both takes made. Neither take is kept or changed; the sheets are ordinary jobs that read
    the takes' own files. The same pair gives the same jobs, so asking again shows the sheets already made."""
    jobs._check(jobs.BY, "author", by)
    if a == b:
        raise ValueError("Сравнить можно только два разных дубля")
    state = run_state(companion, run, state_dir=state_dir, start=False)
    step = next((s for s in state["steps"] if s["id"] == step_id), None)
    if step is None:
        raise ValueError(f"В прогоне нет шага {step_id}")
    takes = {t["n"]: t for t in step["takes"]}
    if a not in takes or b not in takes:
        raise ValueError(f"У шага «{step['title']}» нет дубля {a if a not in takes else b}")
    first, second = takes[a], takes[b]
    def kind(made: Optional[Dict[str, Any]]) -> str:
        file = (made or {}).get("file", "")
        return "" if not PICTURE.search(file) else "video" if MOVING.search(file) else "picture"

    # a picture against a video would be one frame against eight: only outputs of the same kind are compared
    names = [name for name, made in second["outputs"].items()
             if kind(made) and kind(made) == kind(first["outputs"].get(name))]
    if not names:
        raise ValueError("У этих дублей нет общих картинок или видео: сравнивать нечего")
    sheets = []
    for name in names:
        before, after = first["outputs"][name], second["outputs"][name]
        label = step["labels"].get(name, name)
        # by order: one picture against one picture whatever their file names, and a video against a video of
        # another length — the i-th frame of one against the i-th of the other
        params = {"title": f"{step['title']} · {label}: дубль {a} → дубль {b}"[:200], "by_order": True}
        refs = {"before": f"{jobs.JOB_INPUT}{first['job']}/{name}@{before['sha']}",
                "after": f"{jobs.JOB_INPUT}{second['job']}/{name}@{after['sha']}"}
        for attempt in range(1, COMPARE_ATTEMPTS + 1):
            # the same pair gives the same job; a sheet that failed (no ffmpeg, a restart) is made anew
            key = f"compare:{run}:{step_id}:{name}" + (f":{attempt}" if attempt > 1 else "")
            made = jobs.start_job(companion, by, COMPARE, refs, params, key=key, background=True,
                                  state_dir=state_dir, origin={"compared_in": run, "step": step_id})
            if not made.get("finished") or made["status"] == "preview":
                break
        sheets.append({"output": name, "label": label, "job": made["id"], "status": made["status"],
                       "finished": made.get("finished", False),
                       "outputs": made.get("outputs", {}), "progress": made.get("progress"), "error": made.get("error")})
    return {"run": run, "step": step_id, "a": a, "b": b, "sheets": sheets}


def stop(companion: Path, by: str, run: str) -> Dict[str, Any]:
    """Stop a run: its running takes are cancelled, nothing new starts. The history stays."""
    jobs._check(jobs.BY, "author", by)
    companion = Path(companion)
    with _locked(companion):
        data = _load(companion, run)
        data["stopped"] = True
        _save(companion, data)
        live = [t["job"] for s in data["steps"] for t in s["takes"] if t["status"] in LIVE and t["job"]]
    for job in live:
        try:
            jobs.cancel_job(companion, by, job, wait=0.5)
        except ValueError:
            pass
    _record(companion, by, "pipeline_stopped", None, f"{data['title']}: прогон остановлен", ref=run)
    return run_state(companion, run)


def _on_job_finished(companion: Path, job: str) -> None:
    """A take finished: move its run on at once (an ungated step starts the next one without a reader)."""
    manifest = _read_json(Path(companion) / "jobs" / job / "manifest.json", {})
    run = (manifest.get("origin") or {}).get("pipeline_run")
    if run and RUN_ID.match(str(run)) and _file(companion, run).is_file():
        run_state(companion, run, state_dir=engines._STATE)


jobs.FINISH_LISTENERS.append(_on_job_finished)
