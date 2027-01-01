"""Freeze and compare revisions with the Review Board's remarks and owner verdicts."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator

from ...onboarding import changes, jobs, owner_lists, viewer_files as vf
from ...onboarding.inspect_gltf import image_size
from ...storage.safe_io import atomic_write_file_cas, exclusive_lock, plain_path, read_settled
from . import character_rules, review_board as board, review_guide
from .bin_preflight import _identity
from .folders import sent_jpeg
from .review_bindings import binding_fingerprint

REVISION = r"^[0-9a-f]{32}$"
SHA = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Id = Annotated[str, Field(pattern=REVISION)]
Tool = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
ItemKey = Annotated[str, StringConstraints(min_length=3, max_length=1000)]
Fingerprint = Annotated[str, StringConstraints(min_length=1, max_length=300)]
Picture = Annotated[str, Field(max_length=1_200_050)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
STORE = ".buildbible/review_iterations"
SNAPSHOT_LIMIT = 256_000
SNAPSHOT_PAGE_BYTES = 24 * 1024
HISTORY_LIMIT = 50
ASSET_PREFIX = "review-"
RIG_SCHEMA = "rig-bench/1"


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    project_id: str


class Source(Request):
    item_key: ItemKey


class Freeze(Source):
    tool_id: Tool
    task_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    snapshot: dict[str, JsonValue]
    picture: Picture | None = None
    expected_sha256: SHA | None = None


class History(Request):
    iteration_id: Id | None = None
    revision_id: Id | None = None
    tool_id: Tool | None = None
    item_key: ItemKey | None = None
    snapshot_sha256: SHA | None = None
    snapshot_offset: int | None = Field(default=None, ge=0, lt=SNAPSHOT_LIMIT)
    offset: int = Field(default=0, ge=0)


class Current(Request):
    iteration_id: Id
    expected_head: Id


class Candidate(Current):
    item_key: ItemKey
    expected_sha256: SHA | None = None
    rig_fingerprint: Fingerprint | None = None
    note: Note = ""
    agent: Annotated[str, Field(min_length=1, max_length=80)] | None = None


class Recapture(Current):
    expected_sha256: SHA
    rig_fingerprint: Fingerprint
    picture: Picture


class Annotation(Current):
    remark: board.Remark | None = None
    picture: Picture | None = None
    expected_remark_revision: int | None = Field(default=None, ge=0)
    remark_id: Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")] | None = None
    closed: bool | None = None

    @model_validator(mode="after")
    def one_change(self) -> Annotation:
        if self.closed is not None:
            if self.remark_id is None or self.expected_remark_revision is None:
                raise ValueError("Для статуса пометки нужны remark_id и expected_remark_revision")
            if self.remark is not None or self.picture is not None:
                raise ValueError("Статус пометки меняется отдельно от текста и кадра")
        elif self.remark_id is not None or self.remark is None:
            raise ValueError("Передай пометку в remark или укажи её статус в closed")
        return self


class Verdict(Current):
    verdict: Literal["rework", "like"]
    comment: Note = ""


REQUESTS = {
    "inspect_iteration_source": Source,
    "freeze_iteration": Freeze,
    "iteration_history": History,
    "publish_candidate": Candidate,
    "refreeze_iteration": Recapture,
    "mark_iteration": Annotation,
    "verdict_iteration": Verdict,
}


def agent_history(answer: dict, asked: dict) -> dict:
    if "iteration" not in answer:
        return answer
    iteration = answer["iteration"]
    if asked.get("revision_id"):
        revision = iteration["revisions"][0].copy()
        if len(_json(revision["snapshot"])) > 32_000:
            revision.pop("snapshot")
        return {**answer, "iteration": {**iteration, "revisions": [revision]}}
    # The pose can be large. Send one copy, and let the agent name an old revision for its full remarks.
    recent = iteration["revisions"][-1].copy()
    if len(_json(recent["snapshot"])) > 32_000:
        recent.pop("snapshot")
    metadata = [{k: v for k, v in rev.items() if k not in ("snapshot", "remarks")}
                for rev in iteration["revisions"]]
    return {**answer, "iteration": {**iteration, "revisions": metadata, "current": recent}}


def _source(roots: dict, key: str, expected: str | None = None) -> tuple[Path, dict]:
    # Owner and agent share the same series. Closed sources must not become readable through archive copies.
    file, identity = _identity(roots, key)
    source, _, path = key.partition(":")
    if plain_path(file).relative_to(plain_path(roots[source].resolve())).as_posix() != path:
        raise ValueError("Укажи точный путь к файлу с учётом регистра")
    size = identity[3]
    kind = vf.kind_of(file.name)
    if not size or size > jobs.IMPORT_LIMIT or kind not in ("model", "image", "audio", "video"):
        raise ValueError("Для приёмки нужен доступный медиафайл допустимого размера")
    if kind == "model" and file.suffix.lower() != ".glb":
        raise ValueError("Для повторного просмотра модели нужен GLB со встроенными ресурсами")
    fingerprint = binding_fingerprint(file, size) if kind == "model" else ""
    dimensions = None
    if kind == "image":
        with file.open("rb") as source_file:
            _, width, height = image_size(source_file.read(256 * 1024))
        if width and height:
            dimensions = [width, height]
    digest = jobs.sha_file(file)
    if identity != _identity(roots, key)[1] or expected is not None and digest != expected:
        raise jobs.Conflict("Файл изменился. Загрузи точную ревизию заново")
    return file, {"item_key": key, "sha256": digest, "kind": kind, "binding_fingerprint": fingerprint,
                  "dimensions": dimensions}


def _path(companion: Path, rel: str) -> Path:
    target = plain_path(companion) / rel
    if plain_path(target.resolve()) != target:
        raise ValueError("Путь к истории приёмки проходит через ссылку")
    return target


def _json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _read_snapshot(folder: Path, expected_sha: str) -> bytes:
    data = read_settled(_path(folder, "snapshot.json"))
    if data is None or len(data) > SNAPSHOT_LIMIT or hashlib.sha256(data).hexdigest() != expected_sha:
        raise ValueError("Исходный снимок отсутствует или изменился")
    return data


def _read(path: Path, *, include_snapshot: bool = True) -> dict:
    data = read_settled(path)
    if data is None:
        raise FileNotFoundError("Серия приёмки не найдена")
    try:
        result = json.loads(data)
        if (result["schema"] != "buildbible.review_iteration/1" or result["id"] != path.parent.name
                or result["head"] != result["revisions"][-1]["id"]):
            raise ValueError("Некорректная серия")
        if include_snapshot:
            result["snapshot"] = json.loads(_read_snapshot(path.parent, result["snapshot_sha256"]))
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise ValueError("Повреждена история приёмки") from exc
    return result


def _save_series(path: Path, series: dict, expected: str | None = None) -> None:
    atomic_write_file_cas(path, _json({k: v for k, v in series.items() if k != "snapshot"}), expected)


def _archive(companion: Path, iteration_id: str, file: Path, evidence: dict, by: str) -> str:
    asset = ASSET_PREFIX + iteration_id
    _path(companion, f"assets/{asset}/revs/{evidence['sha256']}")
    source, _, path = evidence["item_key"].partition(":")
    # Keep an immutable workbench revision without applying it to a working asset.
    with jobs.input_lock(companion):
        digest = jobs._store_revision(companion, asset, file, "revision" + file.suffix.lower(),
                                      {"import": {"source": source, "path": path}}, by)
        if digest != evidence["sha256"]:
            raise jobs.Conflict("Файл изменился при сохранении ревизии")
        key = f"assets/{asset}/revs/{digest}/revision{file.suffix.lower()}"
        archived, _ = _identity({"companion": companion}, f"companion:{key}")
        if jobs.sha_file(archived) != digest:
            raise jobs.Conflict("Архивная ревизия не совпадает с сохранённой")
    return f"companion:{key}"


def _frame(companion: Path, iteration_id: str, data: bytes) -> dict:
    digest = hashlib.sha256(data).hexdigest()
    rel = f"{STORE}/{iteration_id}/{digest}.jpg"
    atomic_write_file_cas(_path(companion, rel), data)
    return {"picture_key": f"companion:{rel}", "picture_sha256": digest}


def _snapshot(params: Freeze, evidence: dict, picture: bytes | None) -> dict:
    snapshot = params.snapshot
    schema = snapshot.get("schema")
    if not isinstance(schema, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}/[1-9][0-9]*", schema):
        raise ValueError("Нужна версия формата снимка")
    if len(_json(snapshot)) > SNAPSHOT_LIMIT:
        raise ValueError("Снимок состояния слишком большой")
    if params.tool_id == "rig-bench" or schema == RIG_SCHEMA:
        if schema != RIG_SCHEMA or evidence["kind"] != "model" or not evidence["binding_fingerprint"]:
            raise ValueError("Для снимка позы нужна модель с костями или морфами")
        if not params.expected_sha256 or not picture:
            raise ValueError("Для снимка позы нужны кадр и SHA загруженной модели")
        rig = snapshot.get("rig")
        fingerprint = rig.get("fingerprint") if isinstance(rig, dict) else None
        if (not isinstance(fingerprint, str) or not 1 <= len(fingerprint) <= 300
                or not all(isinstance(snapshot.get(name), dict) and snapshot[name] for name in ("pose", "camera"))):
            raise ValueError("Для снимка нужны привязка рига, поза и камера")
    return snapshot


def _rule_values(rules: Any) -> dict | None:
    if not isinstance(rules, dict):
        return None
    return {name: rules[name] for name in ("rules", "params", "bones") if name in rules} or None


def _compatibility(initial: dict, evidence: dict, snapshot: dict, claimed: str | None) -> dict:
    if initial["kind"] != evidence["kind"]:
        return {"status": "incompatible", "reason": "Другой тип файла"}
    if snapshot["schema"] == RIG_SCHEMA:
        if initial["binding_fingerprint"] != evidence["binding_fingerprint"]:
            return {"status": "incompatible", "reason": "Изменилась привязка костей или морфов"}
        if initial["rig_rules"] != evidence.get("rig_rules"):
            return {"status": "incompatible", "reason": "Изменились коррективы или законы костей"}
        if claimed is not None and snapshot["rig"]["fingerprint"] != claimed:
            return {"status": "incompatible", "reason": "Изменились контроллеры рига"}
        return {"status": "unverified", "reason": "Восстанови позу и сохрани кадр кандидата"}
    if snapshot["schema"] == "image/1" and initial["kind"] == "image":
        if not initial.get("dimensions") or initial["dimensions"] != evidence.get("dimensions"):
            return {"status": "incompatible", "reason": "Размеры изображения изменились или не определены"}
        return {"status": "compatible", "reason": ""}
    return {"status": "unverified", "reason": "Этот инструмент ещё не проверяет совпадение состояния"}


def _revision(evidence: dict, artifact_key: str, by: str, note: str, compatibility: dict) -> dict:
    return {**evidence, "id": uuid4().hex, "artifact_key": artifact_key, "remark_key": artifact_key,
            "by": by, "note": note, "created_at": board._now_iso(), "compatibility": compatibility}


def _render(state: Path, pid: str, iteration: dict, revision_id: str | None = None) -> dict:
    marks = board._load_verdicts(state, pid)
    revisions = []
    for rev in iteration["revisions"]:
        if revision_id and rev["id"] != revision_id:
            continue
        said = marks.get(rev["remark_key"], {})
        snapshot = {"snapshot": iteration["snapshot"]} if "snapshot" in iteration else {}
        revisions.append({**rev, **snapshot, "verdict": said.get("verdict", ""),
                          "comment": said.get("comment", ""), "remarks": board.told(state, pid, said.get("remarks"))})
    if not revisions:
        raise FileNotFoundError("Ревизия приёмки не найдена")
    return {**{k: v for k, v in iteration.items() if k != "snapshot"}, "revisions": revisions}


def iteration_summary(iteration: dict) -> dict:
    revision = iteration["revisions"][-1]
    return {k: iteration[k] for k in ("id", "tool_id", "head", "created_at")} | {
        "item_key": revision["item_key"], "artifact_key": revision["artifact_key"], "sha256": revision["sha256"],
        "verdict": revision["verdict"], "compatibility": revision["compatibility"],
        "remarks": len(revision["remarks"]), "task_id": iteration.get("task_id"),
    }


def _snapshot_page(companion: Path, params: History) -> dict:
    offset = params.snapshot_offset
    if params.iteration_id is None or params.revision_id is None or params.snapshot_sha256 is None or offset is None:
        raise ValueError("Для страницы снимка укажи iteration_id, revision_id, snapshot_sha256 и snapshot_offset")
    path = _path(companion, f"{STORE}/{params.iteration_id}/series.json")
    series = _read(path, include_snapshot=False)
    revision = next((r for r in series["revisions"] if r["id"] == params.revision_id), None)
    if revision is None:
        raise FileNotFoundError("Ревизия приёмки не найдена")
    if params.snapshot_sha256 != series["snapshot_sha256"]:
        raise jobs.Conflict("SHA исходного снимка не совпадает. Перечитай историю")
    data = _read_snapshot(path.parent, params.snapshot_sha256)
    if offset >= len(data):
        raise ValueError("Смещение выходит за пределы снимка")
    stop = min(offset + SNAPSHOT_PAGE_BYTES, len(data))
    return {"snapshot_page": {
        "iteration_id": series["id"], "revision_id": revision["id"], "revision_sha256": revision["sha256"],
        "snapshot_sha256": params.snapshot_sha256, "offset": offset, "total_bytes": len(data),
        "next_offset": stop, "complete": stop == len(data),
        "base64": base64.b64encode(data[offset:stop]).decode("ascii"),
    }}


def _history(state: Path, pid: str, companion: Path, params: History) -> dict:
    if params.snapshot_offset is not None or params.snapshot_sha256 is not None:
        return _snapshot_page(companion, params)
    if params.iteration_id:
        path = _path(companion, f"{STORE}/{params.iteration_id}/series.json")
        return {"iteration": _render(state, pid, _read(path), params.revision_id)}
    if params.revision_id:
        raise ValueError("Для чтения ревизии укажи серию")
    matches = []
    for folder in _path(companion, STORE).glob("*"):
        if not re.fullmatch(REVISION, folder.name):
            continue
        try:
            series = _read(_path(companion, f"{STORE}/{folder.name}/series.json"), include_snapshot=False)
        except FileNotFoundError:
            continue  # initial freeze is publishing the series
        if params.tool_id and params.tool_id != series["tool_id"]:
            continue
        if params.item_key and all(r["item_key"] != params.item_key for r in series["revisions"]):
            continue
        matches.append(series)
    matches.sort(key=lambda s: (s["revisions"][-1]["created_at"], s["id"]), reverse=True)
    page = matches[params.offset:params.offset + HISTORY_LIMIT]
    return {"iterations": [iteration_summary(_render(state, pid, s, s["head"])) for s in page],
            "truncated": len(matches) > params.offset + HISTORY_LIMIT}


def _freeze(state: Path, pid: str, roots: dict, companion: Path, params: Freeze) -> dict:
    if params.task_id:
        tasks = owner_lists.tasks_view(companion, files=False)
        if not any(row["id"] == params.task_id and not row.get("identity_requires_owner")
                   for row in tasks["items"] + tasks["own"]):
            raise ValueError("Укажи однозначный ID задачи этого проекта или оставь поле пустым")
    file, evidence = _source(roots, params.item_key, params.expected_sha256)
    data = sent_jpeg(params.picture, board.SHOT_BYTES, "Замороженный кадр") if params.picture else None
    snapshot = _snapshot(params, evidence, data)
    if snapshot["schema"] == RIG_SCHEMA:
        evidence["rig_rules"] = _rule_values(snapshot["rig"].get("rules"))
    ident = uuid4().hex
    asset = _archive(companion, ident, file, evidence, "owner")
    rev = _revision(evidence, asset, "owner", "", {"status": "compatible", "reason": ""})
    if data:
        rev.update(_frame(companion, ident, data))
    snapshot_rel = f"{STORE}/{ident}/snapshot.json"
    snapshot_sha = atomic_write_file_cas(_path(companion, snapshot_rel), _json(snapshot), "")
    iteration = {"schema": "buildbible.review_iteration/1", "id": ident, "tool_id": params.tool_id, "task_id": params.task_id,
                 "snapshot_key": f"companion:{snapshot_rel}", "snapshot_sha256": snapshot_sha,
                 "head": rev["id"], "created_at": rev["created_at"], "snapshot": snapshot, "revisions": [rev]}
    _save_series(_path(companion, f"{STORE}/{ident}/series.json"), iteration, "")
    _record(companion, iteration, rev, "review_iteration_frozen", "Сохранён исходный снимок")
    return {"ok": True, "iteration": _render(state, pid, iteration)}


def _record(companion: Path, series: dict, rev: dict, event: str, text: str, **fields: Any) -> None:
    _path(companion, "events/events.jsonl")
    # A journal target would advance the task claim version of another session.
    changes._record(companion, fields.pop("by", "owner"), event, None, text, task_id=series.get("task_id"),
                    iteration_id=series["id"], revision_id=rev["id"], item_key=rev["artifact_key"],
                    sha256=rev["sha256"], **fields)


def _mark(state: Path, pid: str, companion: Path, revision: dict, marks: dict, params: Annotation) -> str:
    remark = params.remark
    assert remark is not None
    old = next((r for r in marks.get("remarks", []) if r["id"] == remark.id), None)
    if old:
        if params.expected_remark_revision != old["drawing_revision"]:
            raise jobs.Conflict("Пометка изменилась. Загрузи историю заново")
        # A caller may echo the record it read; attribution and screenshot are managed by the board.
        remark = remark.model_copy(update={"drawing_revision": old["drawing_revision"] + 1,
                                           "done": old["done"], "fixed": old["fixed"],
                                           "shot": old["shot"], "created_at": old["created_at"]})
    else:
        if remark.id or params.expected_remark_revision is not None:
            raise jobs.Conflict("Пометка больше не найдена в текущей ревизии")
        if remark.done or remark.fixed or remark.shot or remark.created_at or remark.closure_history:
            raise ValueError("Дата, снимок и состояние новой пометки назначаются при сохранении")
        remark = remark.model_copy(update={"id": uuid4().hex[:12], "drawing_revision": 1})
    if remark.spot:
        spot = remark.spot
        lines = [spot.line, *spot.extra_lines]
        if any(not 0 <= coordinate <= 1 for line in lines for point in line for coordinate in point):
            raise ValueError("Пометка выходит за пределы кадра")
        if (spot.shape == "point" and len(spot.line) != 1) or (spot.shape == "arrow" and len(spot.line) != 2):
            raise ValueError("У точки должна быть одна координата, у стрелки — начало и конец")
        # A caller cannot attach a reference to a different file.
        prior_file = old["spot"]["file"] if old and old.get("spot") else None
        spot.file = prior_file or revision.get("picture_key") or revision["artifact_key"]
    if params.picture:
        board._shots_dir(state, pid)  # refused before anything is written, if a link leads elsewhere
        if remark.spot:
            data = sent_jpeg(params.picture, board.SHOT_BYTES, "Кадр к замечанию")
            remark.spot.file = _frame(companion, params.iteration_id, data)["picture_key"]
    board._save_remark(state, pid, revision["remark_key"], remark, params.picture, kind=revision["kind"])
    return remark.id


def _set_remark_status(state: Path, pid: str, key: str, params: Annotation) -> dict | None:
    event = None

    def update(entry: dict) -> None:
        nonlocal event
        remark = next((r for r in entry["remarks"] if r["id"] == params.remark_id), None)
        if remark is None or remark["drawing_revision"] != params.expected_remark_revision:
            raise jobs.Conflict("Пометка отсутствует или изменилась. Загрузи историю заново")
        if remark["done"] == params.closed:
            return
        event = {"closed": params.closed, "at": board._now_iso(), "drawing_revision": remark["drawing_revision"] + 1}
        remark["done"] = params.closed
        remark["drawing_revision"] = event["drawing_revision"]
        remark["closure_history"].append(event)

    board._change_entry(state, pid, key, update)
    return event


def _mutate(state: Path, pid: str, roots: dict, companion: Path, params: Current) -> dict:
    path = _path(companion, f"{STORE}/{params.iteration_id}/series.json")
    with exclusive_lock(path.with_name(".change")):
        series = _read(path)
        revision = series["revisions"][-1]
        if series["head"] != params.expected_head:
            raise jobs.Conflict("Появилась другая ревизия. Обнови историю")
        marks = board._load_verdicts(state, pid).get(revision["remark_key"], {})
        verdict = marks.get("verdict", "")
        fields = {}
        if isinstance(params, Candidate):
            if verdict != "rework":
                raise jobs.Conflict("Кандидата можно добавить после возврата владельцем")
            file, evidence = _source(roots, params.item_key, params.expected_sha256)
            if any(r["sha256"] == evidence["sha256"] for r in series["revisions"]):
                raise jobs.Conflict("Такая версия уже есть в истории")
            if series["snapshot"]["schema"] == RIG_SCHEMA and evidence["kind"] == "model":
                evidence["rig_rules"] = _rule_values(character_rules.rules_of(None, file, exact=True))
            by = "owner" if params.agent is None else f"agent:{params.agent}"
            compatible = _compatibility(series["revisions"][0], evidence, series["snapshot"], params.rig_fingerprint)
            key = _archive(companion, series["id"], file, evidence, by)
            new = _revision(evidence, key, by, params.note, compatible)
            series["revisions"].append(new)
            series["head"] = new["id"]
            revision = new
            event, text = "review_iteration_candidate", "Добавлен кандидат к возвращённой ревизии"
            fields = {"by": by}
        else:
            if verdict:
                raise jobs.Conflict("Владелец уже оценил эту ревизию. Обнови историю")
            # Recheck the archive bytes before linking evidence or recording an owner decision.
            if not isinstance(params, Verdict):
                _source({"companion": companion}, revision["artifact_key"], revision["sha256"])
            if isinstance(params, Recapture):
                if (series["snapshot"]["schema"] != RIG_SCHEMA or revision["compatibility"]["status"] != "unverified"
                        or params.rig_fingerprint != series["snapshot"]["rig"]["fingerprint"]):
                    raise ValueError("Кандидат не восстанавливает исходную привязку рига")
                if params.expected_sha256 != revision["sha256"]:
                    raise jobs.Conflict("Кадр сделан на другой ревизии модели")
                revision.update(_frame(companion, series["id"], sent_jpeg(params.picture, board.SHOT_BYTES, "Кадр кандидата")),
                                compatibility={"status": "compatible", "reason": ""})
                event, text = "review_iteration_recaptured", "Сохранён кадр восстановленной позы"
            elif isinstance(params, Annotation):
                if params.closed is None:
                    fields = {"remark_id": _mark(state, pid, companion, revision, marks, params)}
                    event, text = "review_iteration_annotated", "Сохранена пометка на ревизии"
                else:
                    status = _set_remark_status(state, pid, revision["remark_key"], params)
                    if status is None:
                        return {"ok": True, "iteration": _render(state, pid, series)}
                    fields = {"remark_id": params.remark_id, "closed": params.closed,
                              "drawing_revision": status["drawing_revision"]}
                    event = "review_iteration_remark_status"
                    text = "Владелец закрыл пометку" if params.closed else "Владелец снова открыл пометку"
            elif isinstance(params, Verdict):
                if params.verdict == "like" and revision["compatibility"]["status"] != "compatible":
                    raise ValueError("Для приёмки нужна совместимая ревизия с восстановленным состоянием")
                root, _, rel = revision["artifact_key"].partition(":")
                board._save_verdict(state, pid, revision["remark_key"], params.verdict, params.comment,
                                    root_id=root, rel_path=rel, kind=revision["kind"], expected_sha256=revision["sha256"])
                event, text = "review_iteration_decided", "Владелец оценил ревизию"
                fields = {"verdict": params.verdict}
        if isinstance(params, (Candidate, Recapture)):
            _save_series(path, series)
        _record(companion, series, revision, event, text, **fields)
        return {"ok": True, "iteration": _render(state, pid, series)}


def reserved_key(key: str) -> bool:
    """Iteration verdicts and annotations go through the same Review Board service after its CAS check."""
    return bool(re.match(r"^companion:assets/review-[0-9a-f]{32}/revs/", key))


def run(action: str, payload: dict, state: Path | None) -> dict | None:
    model = REQUESTS.get(action)
    if model is None:
        return None
    if state is None:
        raise ValueError("Не задана папка состояния Студии")
    params = model.model_validate(payload)
    pid = board._validate_project_id(params.project_id)
    roots = review_guide.roots(state, pid)
    companion = roots.get("companion")
    if companion is None:
        raise FileNotFoundError("Проект не подключён")
    if isinstance(params, Freeze):
        return _freeze(state, pid, roots, companion, params)
    if isinstance(params, Source):
        return _source(roots, params.item_key)[1]
    if isinstance(params, History):
        return _history(state, pid, companion, params)
    return _mutate(state, pid, roots, companion, params)
