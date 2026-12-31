"""Read-only dependency snapshot for the owner's project bin.

This module deliberately reads manifests and the work journal only. It never opens
project media and treats an incomplete index as a reason to block the operation.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from bisect import bisect_left
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping


@dataclass(frozen=True)
class Snapshot:
    blockers: dict[str, list[str]]
    errors: list[str]
    generation: str
    notices: list[str] = field(default_factory=list)
    imports: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    events: tuple[dict[str, Any], ...] = field(default=(), repr=False)


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_key(key: str) -> tuple[str, str]:
    source, sep, rel = key.partition(":")
    if not sep or not source or not rel:
        raise ValueError(f"Некорректный ключ файла: {key}")
    p = Path(rel.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"Некорректный путь в ключе: {key}")
    return source, _normal_rel(p.as_posix())


def _normal_rel(value: str) -> str:
    return Path(value.replace("\\", "/")).as_posix().casefold()


def _linked(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def _metadata(path: Path, root: Path, generation: list[str], errors: list[str]) -> bool:
    """Record one named regular metadata file; never follow links or inspect payloads."""
    try:
        if _linked(path):
            errors.append(f"ссылка в индексе: {path}")
            return False
        if not path.exists():
            return False
        if not path.resolve().is_relative_to(root):
            errors.append(f"метаданные за границей проекта: {path.name}")
            return False
        st = path.stat(follow_symlinks=False)
        if not path.is_file() or not stat.S_ISREG(st.st_mode):
            errors.append(f"метаданные не являются обычным файлом: {path}")
            return False
        generation.append(f"f:{path.relative_to(root).as_posix()}:{st.st_dev}:{st.st_ino}:{st.st_ctime_ns}:{st.st_size}:{st.st_mtime_ns}")
        return True
    except OSError as exc:
        errors.append(f"не удалось прочитать метаданные {path}: {exc}")
        return False


def _subdirs(path: Path, generation: list[str], errors: list[str]) -> list[Path]:
    """List exactly one directory level. A linked directory makes the index uncertain."""
    if not path.exists():
        return []
    try:
        if _linked(path):
            errors.append(f"ссылка в индексе: {path}")
            return []
        st = path.stat(follow_symlinks=False)
        generation.append(f"d:{path.name}:{st.st_mtime_ns}")
        with os.scandir(path) as entries:
            found = []
            for entry in entries:
                if entry.is_symlink() or bool(getattr(Path(entry.path), "is_junction", lambda: False)()):
                    errors.append(f"ссылка в индексе: {entry.path}")
                elif entry.is_dir(follow_symlinks=False):
                    if not entry.name.casefold().startswith(".upload"):
                        found.append(Path(entry.path))
            return sorted(found, key=lambda item: item.name)
    except OSError as exc:
        errors.append(f"не удалось прочитать {path}: {exc}")
        return []


def _walk_metadata(root: Path, rel: str, generation: list[str], errors: list[str]) -> list[Path]:
    """Index only the exact manifest shapes; never walk jobs/out or upload payloads."""
    found: list[Path] = []
    base = root / rel
    if not base.exists():
        return found
    if rel == "jobs":
        for job in _subdirs(base, generation, errors):
            if not job.name.startswith("j-"):
                continue
            path = job / "manifest.json"
            if _metadata(path, root, generation, errors):
                found.append(path)
            else:
                errors.append(f"Нет манифеста задания {job.name}")
    elif rel == "packages":
        for thing in _subdirs(base, generation, errors):
            for version in _subdirs(thing, generation, errors):
                if re.fullmatch(r"v\d{1,6}", version.name):
                    path = version / "package.json"
                    if _metadata(path, root, generation, errors):
                        found.append(path)
                    else:
                        errors.append(f"Нет манифеста пакета {thing.name}/{version.name}")
    elif rel == "assets":
        for asset in _subdirs(base, generation, errors):
            current = asset / "current.json"
            if _metadata(current, root, generation, errors):
                found.append(current)
            revisions = asset / "revs"
            for revision in _subdirs(revisions, generation, errors):
                path = revision / "meta.json"
                if _metadata(path, root, generation, errors):
                    found.append(path)
                elif re.fullmatch(r"[a-f0-9]{64}", revision.name):
                    errors.append(f"Нет описания версии {asset.name}/{revision.name}")
    return found


def collect(companion: Path, roots: dict[str, Path], keys: set[str], *,
            archived: dict[str, dict[str, Any]] | None = None,
            task_bindings: Mapping[str, Iterable[str]] | None = None) -> Snapshot:
    """Find evidence that each requested path still has a consumer.

    Roots maps source IDs (normally ``product``) to their registered paths. Keys
    use ``source:relative/path``. Unknown or damaged metadata is reported in
    ``errors``; callers must make those rows ineligible.
    """
    companion = Path(companion).resolve()
    roots = {name: Path(root).resolve() for name, root in roots.items()}
    parsed = {key: _safe_key(key) for key in keys}
    archived = archived or {}
    task_bindings = task_bindings or {}
    blockers: dict[str, list[str]] = {key: [] for key in keys}
    errors: list[str] = []
    keys_by_path: dict[tuple[str, str], list[str]] = {}
    for key, path_key in parsed.items():
        keys_by_path.setdefault(path_key, []).append(key)
        source, rel = path_key
        if source != "companion" and source not in roots:
            errors.append(f"для источника {source} не передан корень")
        elif source in roots:
            candidate = roots[source] / rel
            try:
                candidate.resolve(strict=False).relative_to(roots[source])
            except (OSError, ValueError):
                errors.append(f"путь выходит за корень источника: {key}")
    path_index: dict[str, list[tuple[str, str]]] = {}
    for (source, rel), aliases in keys_by_path.items():
        path_index.setdefault(source, []).extend((rel, key) for key in aliases)
    for source in path_index:
        path_index[source].sort()
    binding_index: dict[str, list[str]] = {}
    for alias, values in task_bindings.items():
        if not isinstance(alias, str) or not alias:
            errors.append("Назначение задачи имеет пустой или неправильный идентификатор")
            continue
        if isinstance(values, str):
            values = [values]
        elif not isinstance(values, Iterable):
            errors.append(f"Назначение {alias} не содержит список файлов")
            continue
        selected: list[str] = []
        try:
            for value in values:
                if not isinstance(value, str):
                    raise ValueError("не строковый ключ")
                binding_source, binding_rel = _safe_key(value)
                if binding_source != "companion" and binding_source not in roots:
                    raise ValueError(f"неизвестный источник {binding_source}")
                selected.extend(keys_by_path.get((binding_source, binding_rel), ()))
        except (TypeError, ValueError) as exc:
            errors.append(f"Некорректная файловая область {alias}: {exc}")
            continue
        name = alias.casefold()
        binding_index[name] = sorted(set(selected).union(binding_index.get(name, ())))
    generation_parts: list[str] = ["bin-deps-v2", json.dumps(archived, sort_keys=True, default=str),
                                   json.dumps(binding_index, sort_keys=True)]

    # Exact references in tasks, results, evidence, and route submissions.
    event_path = companion / "events" / "events.jsonl"
    events: list[dict[str, Any]] = []
    if _linked(event_path.parent) or _linked(event_path):
        errors.append("Журнал событий доступен через ссылку")
    elif event_path.exists():
        try:
            raw = event_path.read_bytes()
            generation_parts.append("events:" + hashlib.sha256(raw).hexdigest())
            for n, line in enumerate(raw.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line.decode("utf-8"))
                    if not isinstance(row, dict):
                        raise ValueError("не объект")
                    events.append(row)
                except (UnicodeError, ValueError) as exc:
                    errors.append(f"повреждён журнал событий, строка {n}: {exc}")
        except OSError as exc:
            errors.append(f"не удалось прочитать журнал событий: {exc}")
    # Open jobs are addressed through their pinned inputs below. Missing or invalid
    # manifests keep the whole snapshot uncertain because their scope is unknown.
    open_jobs: dict[str, str] = {}
    try:
        from . import jobs
        open_jobs = jobs.open_jobs(companion, events)
        for event in events:
            if event.get("kind") in ("job_started", "job_running"):
                ref = event.get("ref")
                if not isinstance(ref, str) or not jobs.JOB_ID.fullmatch(ref):
                    errors.append("Очередь содержит задание с некорректным ID")
        for job, status in open_jobs.items():
            manifest = companion / "jobs" / job / "manifest.json"
            if _linked(companion / "jobs") or _linked(manifest) or not manifest.is_file():
                errors.append(f"задание {job} имеет статус {status}, но манифест пока не записан")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append(f"не удалось проверить очередь заданий: {exc}")

    # Direct assignments in the Studio need neither a duty event nor a task claim.
    from .runs import RUN_ID, STATUS_TEXT
    active_runs: list[dict[str, Any]] = []
    for folder in _subdirs(companion / "runs", generation_parts, errors):
        if not RUN_ID.fullmatch(folder.name):
            if folder.name.startswith("r-"):
                errors.append(f"Некорректный ID запуска агента: {folder.name}")
            continue
        path = folder / "run.json"
        if not _metadata(path, companion, generation_parts, errors):
            errors.append(f"Не удалось подтвердить завершение запуска {folder.name}")
            continue
        try:
            run = _json(path)
            if not isinstance(run, dict) or not isinstance(run.get("status"), str):
                raise ValueError("нет статуса запуска")
            if run["status"] not in STATUS_TEXT:
                raise ValueError("неизвестный статус запуска")
            if run["status"] == "running":
                active_runs.append({**run, "id": folder.name})
        except (OSError, ValueError, TypeError) as exc:
            errors.append(f"Не удалось проверить запуск {folder.name}: {exc}")

    # Duty inbox is the persisted source of truth. Active items are resolved
    # against their task/path scope after the SHA and binding indexes are built.
    active_duty: list[dict[str, Any]] = []
    duty_path = companion / "duty" / "inbox.json"
    if _linked(duty_path.parent) or _linked(duty_path):
        errors.append("Очередь агента доступна через ссылку")
    elif duty_path.exists():
        try:
            from . import duty
            duty_raw = duty_path.read_bytes()
            generation_parts.append("duty:" + hashlib.sha256(duty_raw).hexdigest())
            data = json.loads(duty_raw.decode("utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("events", []), list):
                raise ValueError("неверный формат duty/inbox.json")
            for item in data.get("events", []):
                if not isinstance(item, dict) or item.get("status") != "taken":
                    continue
                worker = str(item.get("taken_by") or "")
                if worker.startswith("run:") and (not re.fullmatch(r"r-[a-zA-Z0-9_-]+", worker[4:])
                        or _linked(companion / "runs" / worker[4:]) or _linked(companion / "runs" / worker[4:] / "run.json")):
                    errors.append("Не удалось проверить запись запуска агента")
                    continue
                if duty._claim_alive(companion, item, duty._utc(), duty._run_alive_from_file):
                    worker = item.get("taken_by", "неизвестный агент")
                    if isinstance(worker, str) and worker.startswith("run:"):
                        run_file = companion / "runs" / worker[4:] / "run.json"
                        try:
                            generation_parts.append("run:" + hashlib.sha256(run_file.read_bytes()).hexdigest())
                        except OSError as exc:
                            errors.append(f"не удалось проверить состояние активного запуска {worker}: {exc}")
                    active_duty.append(item)
                else:
                    # The window worker has a lease but no process heartbeat. An
                    # expired lease permits retry; it does not prove the old window stopped.
                    errors.append(f"событие {item.get('id', '?')} осталось taken, а живость агента не подтверждена")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors.append(f"не удалось проверить очередь дежурного агента: {exc}")

    # Read job manifests and package manifests. Inputs in manifests pin asset or package versions.
    manifests = _walk_metadata(companion, "jobs", generation_parts, errors)
    manifests += _walk_metadata(companion, "packages", generation_parts, errors)
    asset_origin: dict[tuple[str, str], set[str]] = {}
    imports: dict[str, list[dict[str, Any]]] = {}
    for path in _walk_metadata(companion, "assets", generation_parts, errors):
        try:
            meta = _json(path)
            if path.name == "current.json":
                if not isinstance(meta, dict) or meta.get("sha") is not None and not isinstance(meta.get("sha"), str):
                    raise ValueError("неверный текущий указатель")
                sha = meta.get("sha")
                if not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{64}", sha):
                    raise ValueError("неизвестная версия рабочего файла")
                revision_meta = path.parent / "revs" / sha / "meta.json"
                if not _metadata(revision_meta, companion, generation_parts, errors):
                    raise ValueError("текущая версия не найдена")
            elif path.name == "meta.json" and path.parent.parent.name == "revs":
                asset = path.parent.parent.parent.name
                sha = path.parent.name
                if (not isinstance(meta, dict) or not isinstance(meta.get("origin"), dict)
                        or meta.get("sha256") != sha or not re.fullmatch(r"[a-f0-9]{64}", sha)):
                    raise ValueError("не удалось подтвердить происхождение версии")
                imp = meta["origin"].get("import") or {}
                if isinstance(imp, dict) and isinstance(imp.get("source"), str) and isinstance(imp.get("path"), str):
                    source = imp["source"]
                    rel = _normal_rel(imp["path"])
                    if source != "companion" and source not in roots:
                        errors.append(f"Импорт {asset}@{sha[:12]} ссылается на незарегистрированный источник {source}")
                    origin = (source, rel)
                    asset_origin.setdefault((asset, sha), set()).add(f"{source}:{rel}")
                    for key in keys_by_path.get(origin, ()):
                        imports.setdefault(key, []).append({"asset": asset, "sha": sha,
                            "path": imp["path"], "name": meta.get("name"),
                            "at": meta.get("at"), "size": meta.get("size")})
                elif imp:
                    errors.append(f"повреждена ссылка импорта версии {asset}@{sha[:12]}")
        except (OSError, ValueError, TypeError) as exc:
            errors.append(f"не читается описание версии {path}: {exc}")

    key_sha: dict[str, set[str]] = {key: set() for key in keys}
    for key in keys:
        value = (archived.get(key) or {}).get("sha256")
        if isinstance(value, str):
            key_sha[key].add(value)
    keys_by_origin: dict[str, set[str]] = {}
    for (asset, sha), origins in asset_origin.items():
        for origin in origins:
            for key in keys_by_path.get(tuple(origin.split(":", 1)), ()):
                key_sha[key].add(sha)
                keys_by_origin.setdefault(origin, set()).add(key)
    keys_by_sha: dict[str, set[str]] = {}
    for key, shas in key_sha.items():
        for sha in shas:
            keys_by_sha.setdefault(sha, set()).add(key)

    package_keys: dict[str, set[str]] = {}
    for path in manifests:
        try:
            doc = _json(path)
        except (OSError, ValueError) as exc:
            errors.append(f"не читаются зависимости {path}: {exc}")
            continue
        if path.name == "manifest.json" and path.parent.parent == companion / "jobs":
            inputs = doc.get("inputs") if isinstance(doc, dict) else None
            if not isinstance(inputs, dict):
                errors.append(f"у задания нет полного списка входов: {path}")
                continue
            job_id = path.parent.name
            if doc.get("id", job_id) != job_id or (job_id in open_jobs and not inputs):
                errors.append(f"Не удалось подтвердить входы задания {job_id}")
                continue
            for ref in inputs.values():
                if not isinstance(ref, dict):
                    errors.append(f"неизвестный вход задания {job_id}")
                    continue
                asset, sha = ref.get("asset"), ref.get("sha")
                if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                    errors.append(f"не подтверждено содержимое входа задания {job_id}")
                    continue
                if isinstance(asset, str):
                    linked = set().union(*(keys_by_origin.get(origin, set())
                                           for origin in asset_origin.get((asset, sha), set())))
                    linked.update(keys_by_sha.get(sha, set()))
                    for key in linked:
                        blockers[key].append(f"зависит задание {job_id} ({asset}@{sha[:12]})")
                elif isinstance(ref.get("package"), str):
                    package_ref = ref["package"]
                    for key in keys_by_sha.get(ref["sha"], ()):
                        blockers[key].append(f"зависит задание {job_id} ({package_ref})")
                elif isinstance(ref.get("job"), str):
                    # Job outputs are content pinned too. An archived output blocks its consumers.
                    output_sha = ref["sha"]
                    for key in keys_by_sha.get(output_sha, ()):
                        blockers[key].append(f"зависит задание {job_id} (выход {ref['job']}/{ref.get('output', '?')})")
                else:
                    errors.append(f"неизвестный формат входа задания {job_id}")
        elif path.name == "package.json":
            files = doc.get("files") if isinstance(doc, dict) else None
            if not isinstance(files, list):
                errors.append(f"у пакета нет полного списка файлов: {path}")
                continue
            for item in files:
                if not isinstance(item, dict):
                    errors.append(f"повреждена запись файла пакета: {path}")
                    continue
                for source, rel in _references(item):
                    for key in _keys_for_refs(((source, rel),), path_index):
                        blockers[key].append(f"пакет {path.parent.relative_to(companion).as_posix()}")
                filename = item.get("file")
                if isinstance(filename, str):
                    package_key = f"{path.parent.parent.name}@{path.parent.name.removeprefix('v')}"
                    package_path = _normal_rel((path.parent / filename).relative_to(companion).as_posix())
                    package_keys.setdefault(package_key, set()).update(
                        keys_by_path.get(("companion", package_path), ()))
                sha = item.get("sha256")
                if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                    errors.append(f"не подтверждено содержимое файла пакета {path}")
                else:
                    for key in keys_by_sha.get(sha, ()):
                        blockers[key].append(f"содержимое сохранено в пакете {path.parent.relative_to(companion).as_posix()}")

    notices: list[str] = []

    # Historical work/evidence remains linked to its explicit files or hashes.
    # Import/apply and preview records describe production, not a forever consumer.
    for event in events:
        if event.get("kind") in ("file_binned", "file_returned", "file_burned",
                                  "asset_imported", "asset_applied", "job_preview"):
            continue
        refs = _event_references(event, roots)
        linked = _keys_for_refs(refs, path_index)
        if event.get("kind") in ("evidence", "result", "stage_verify_report", "step_submitted", "step_checks"):
            for sha in _event_shas(event):
                linked.update(keys_by_sha.get(sha, ()))
        label = f"работа {event.get('target') or event.get('ref') or event.get('id', 'без ID')}"
        for key in linked:
            blockers[key].append(label)

    # Current claim branch only. An unscoped task is informational; an explicit
    # stage/object binding is applied to matching files, not unrelated rows.
    try:
        from .work import work_state
        events_by_target: dict[str, list[dict[str, Any]]] = {}
        for event in events:
            target = event.get("target")
            if isinstance(target, str):
                events_by_target.setdefault(target, []).append(event)
        for task, state in work_state(events).items():
            claim = state.get("claim") or {}
            if claim.get("status") not in ("active", "returned", "awaiting_review", "conflict"):
                continue
            task_events = events_by_target.get(task, [])
            current = claim.get("claim_id") or claim.get("result_id")
            start = next((i for i, event in enumerate(task_events) if current and event.get("id") == current), None)
            # If multiple claims overlap, protect the union of their known
            # dependencies instead of guessing the winner.
            branch = task_events if claim.get("status") == "conflict" or start is None else task_events[start:]
            linked = set()
            for event in branch:
                linked.update(_scope_keys(event, roots, path_index, keys_by_sha, binding_index,
                                          package_keys, keys)[0])
            if not linked:
                notices.append(f"Задача {task} · связь с выбранными файлами не найдена.")
            for key in linked:
                blockers[key].append(f"активная задача {task}")

    except (KeyError, TypeError, ValueError) as exc:
        errors.append(f"не удалось проверить задачи и их исполнителей: {exc}")

    # A running process is active only for its proven path/SHA/package scope.
    # Freeform or malformed runs remain project-wide errors until scoped.
    for run in active_runs:
        linked, has_scope, unknown = _scope_keys(run, roots, path_index, keys_by_sha,
                                                 binding_index, package_keys, keys)
        if unknown:
            errors.append(f"Запуск агента ссылается на источник без регистрации: {', '.join(sorted(unknown))}")
        if not has_scope:
            errors.append(f"В проекте работает агент {run.get('id', '?')} без подтверждённой области")
        for key in linked:
            blockers[key].append(f"активный запуск агента {run.get('id', '?')}")

    # A taken duty item must either name its scope or be surfaced as unknown.
    for item in active_duty:
        linked, has_scope, unknown = _scope_keys(item, roots, path_index, keys_by_sha,
                                                 binding_index, package_keys, keys)
        if unknown:
            errors.append(f"Событие дежурного агента ссылается на неизвестный источник: {', '.join(sorted(unknown))}")
        if not has_scope:
            errors.append(f"Активное событие дежурного агента {item.get('id', '?')} не имеет подтверждённой области")
        for key in linked:
            blockers[key].append(f"активное событие дежурного агента {item.get('id', '?')}")

    return Snapshot({key: sorted(set(reasons)) for key, reasons in blockers.items()}, sorted(set(errors)),
                    hashlib.sha256("\n".join(sorted(generation_parts)).encode()).hexdigest(),
                    sorted(set(notices)), imports, tuple(events))


def _references(value: Any) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    if isinstance(value, dict):
        source, rel = value.get("source"), value.get("path")
        if isinstance(source, str) and isinstance(rel, str):
            found.add((source, _normal_rel(rel)))
        ref = value.get("from") or value.get("ref")
        if isinstance(ref, str) and ":" in ref:
            left, right = ref.split(":", 1)
            found.add((left, _normal_rel(right)))
        for child in value.values():
            found.update(_references(child))
    elif isinstance(value, list):
        for child in value:
            found.update(_references(child))
    elif isinstance(value, str):
        # File keys may occur directly in `target`, `evidence`, or `made_from`.
        match = re.fullmatch(r"([A-Za-z0-9_][A-Za-z0-9_.-]*):(.+)", value.strip())
        if match and not match[2].startswith("//"):
            found.add((match[1], _normal_rel(match[2])))
    return found


def _event_references(event: dict[str, Any], roots: dict[str, Path]) -> set[tuple[str, str]]:
    registered = set(roots) | {"companion"}
    found = {(source, rel) for source, rel in _references(event) if source in registered}
    if event.get("kind") == "step_submitted" and isinstance(event.get("files"), list):
        for value in event["files"]:
            if not isinstance(value, str):
                continue
            path = value.strip().replace("\\", "/")
            if path.startswith("companion:"):
                found.add(("companion", _normal_rel(path.removeprefix("companion:"))))
            else:
                # The conveyor contract defaults non-companion paths to product.
                found.add(("product", _normal_rel(path)))
    return found


def _event_shas(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for field_name in ("sha", "sha256", "digest"):
            sha = value.get(field_name)
            if isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{64}", sha):
                found.add(sha)
        for child in value.values():
            found.update(_event_shas(child))
    elif isinstance(value, list):
        for child in value:
            found.update(_event_shas(child))
    return found


def _bindings_for(value: Any, bindings: Mapping[str, Iterable[str]], valid_keys: set[str]) -> tuple[set[str], bool]:
    """Resolve explicit task/stage/object aliases to candidate file keys."""
    aliases: set[str] = set()
    fields = ("target", "task", "task_stage", "stage", "stage_id", "thing", "object", "object_id",
              "asset", "movement", "movement_code", "code")

    def gather(child: Any) -> None:
        if isinstance(child, dict):
            for field_name in fields:
                raw = child.get(field_name)
                if isinstance(raw, str) and raw:
                    if field_name in ("movement", "movement_code", "code"):
                        stage = child.get("stage_index")
                        if type(stage) is int and stage >= 0:
                            aliases.add(f"movement:{raw}:stage:{stage}")
                            continue
                        aliases.add(f"movement:{raw}")
                    aliases.add(raw)
                    aliases.add(f"{field_name}:{raw}")
                    if field_name == "target" and child.get("kind") == "stage":
                        aliases.add(f"stage:{raw}")
                    if field_name == "target" and "/" in raw:
                        aliases.add(f"thing:{raw.partition('/')[0]}")
                    if field_name in ("task_stage", "stage", "stage_id"):
                        aliases.add(f"stage:{raw}")
                    if field_name in ("thing", "object", "object_id"):
                        aliases.add(f"thing:{raw}")
            for nested in child.values():
                gather(nested)
        elif isinstance(child, list):
            for nested in child:
                gather(nested)

    gather(value)
    out: set[str] = set()
    has_binding = False
    for alias in {a.casefold() for a in aliases}:
        if alias not in bindings:
            continue
        has_binding = True
        values = bindings.get(alias, ())
        if isinstance(values, str):
            values = (values,)
        for key in values:
            if isinstance(key, str) and key in valid_keys:
                out.add(key)
    return out, has_binding


def _keys_for_refs(refs: Iterable[tuple[str, str]],
                   path_index: Mapping[str, list[tuple[str, str]]]) -> set[str]:
    """Resolve exact file and explicit folder refs to selected descendants."""
    out: set[str] = set()
    for source, rel in refs:
        rows = path_index.get(source, ())
        at = bisect_left(rows, (rel, ""))
        while at < len(rows) and rows[at][0] == rel:
            out.add(rows[at][1])
            at += 1
        prefix = rel.rstrip("/") + "/"
        at = bisect_left(rows, (prefix, ""))
        while at < len(rows) and rows[at][0].startswith(prefix):
            out.add(rows[at][1])
            at += 1
    return out


def _scope_keys(value: Any, roots: dict[str, Path], path_index: Mapping[str, list[tuple[str, str]]],
                keys_by_sha: Mapping[str, set[str]], binding_index: Mapping[str, Iterable[str]],
                package_keys: Mapping[str, set[str]], valid_keys: set[str]
                ) -> tuple[set[str], bool, set[str]]:
    refs = _event_references(value, roots) if isinstance(value, dict) else set()
    shas = _event_shas(value)
    linked = _keys_for_refs(refs, path_index)
    for sha in shas:
        linked.update(keys_by_sha.get(sha, ()))
    package_refs: set[str] = set()
    if isinstance(value, dict):
        target = value.get("target")
        thing = target.partition("/")[0] if isinstance(target, str) else ""
        number = value.get("package")
        if thing and isinstance(number, int) and not isinstance(number, bool):
            package_refs.add(f"{thing}@{number}")
        package = value.get("package")
        if isinstance(package, str) and re.fullmatch(r"t-[0-9a-f]{8}@\d{1,6}", package):
            package_refs.add(package)
    for package in package_refs:
        linked.update(package_keys.get(package, ()))
    bound, _ = _bindings_for(value, binding_index, valid_keys)
    linked.update(bound)
    # Free text, timestamps, arbitrary IDs and incidental hashes can add
    # blockers, but cannot prove that a running writer is limited to them.
    registered = set(roots) | {"companion"}
    explicit = {k: value[k] for k in ("target", "task", "task_stage", "stage", "stage_id",
                "thing", "object", "object_id", "asset", "movement", "movement_code",
                "stage_index", "kind", "source", "path", "files", "inputs") if k in value}
    explicit_refs = _event_references(explicit, roots)
    unknown = {source for source, _ in _references(explicit.get("files", [])) |
               _references(explicit.get("inputs", {})) if source not in registered}
    source = explicit.get("source")
    if isinstance(source, str) and "path" in explicit and source not in registered:
        unknown.add(source)
    has_scope = bool(_keys_for_refs(explicit_refs, path_index)
                     or _bindings_for(explicit, binding_index, valid_keys)[1]
                     or any(package_keys.get(p) for p in package_refs))
    return linked, has_scope, unknown
