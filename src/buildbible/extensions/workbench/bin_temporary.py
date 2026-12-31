"""Read-only proof for disposable job input copies. Never enumerate general project media.

The runner in jobs._execute uses copy2(source, job / "in" / role / source.name).
The copied mtime can predate the job. The manifest, journal, directory layout,
independent original and file change time all have to agree.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from ...onboarding import bin_dependencies, jobs, owner_bin, packages, viewer_files as vf
from ...onboarding.runs import RUN_ID
from ...onboarding.work import work_state
from ...storage.safe_io import calc_file_sha256
from . import bin_history, review_board, review_movements

_ERRORS = (ValueError, KeyError, TypeError, OSError, RuntimeError, OverflowError, AttributeError)
_REPORTS = {".json", ".jsonl", ".csv", ".log", ".txt", ".md", ".html", ".xml", ".yaml", ".yml", ".toml"}
_LIMIT = 16 * 1024 * 1024


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def _time(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Неизвестен часовой пояс задания")
    return stamp.timestamp()


def _path(root, rel, want="file"):
    if not isinstance(rel, str) or ":" in rel or rel != "/".join(vf.clean_relative(rel)):
        raise ValueError("Некорректный путь задания")
    file = vf.resolve(root, rel, want)
    if file.relative_to(root).as_posix() != rel:
        raise ValueError("Путь к файлу изменился")
    return file


def _json(root, rel):
    path = _path(root, rel)
    if path.stat().st_size > _LIMIT:
        raise ValueError("Слишком большое описание задания")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Повреждено описание задания")
    return data


def _files(folder, *, skip_inputs=False):
    """Do not follow links even if an agent placed one underneath a job."""
    pending = [folder]
    while pending:
        for path in sorted(pending.pop().iterdir()):
            st = path.lstat()
            if vf._leads_away(st):
                raise ValueError("В составе задания есть ссылка")
            if stat.S_ISDIR(st.st_mode):
                if not (skip_inputs and path.parent.parent == folder and path.name == "in"):
                    pending.append(path)
            elif stat.S_ISREG(st.st_mode):
                yield path, st
            else:
                raise ValueError("Необычный тип файла задания")


def _stamp(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_nlink)


def _hash(file, cache):
    before = _stamp(file.stat())
    if not before[1]:
        raise ValueError("Не удалось определить файл")
    if before not in cache:
        digest = calc_file_sha256(file)
        if _stamp(file.stat()) != before:
            raise ValueError("Файл изменился во время проверки")
        cache[before] = digest
    return cache[before], before


def _original(root, job, ref, finals):
    """Resolve only persisted input references, never a path sent by the browser."""
    if not isinstance(ref, dict) or sum(k in ref for k in ("asset", "job", "package")) != 1:
        raise ValueError("Неизвестное происхождение входа")
    sha = ref.get("sha")
    if not isinstance(sha, str) or not jobs.SHA.fullmatch(sha):
        raise ValueError("Нет контрольной суммы оригинала")
    if "asset" in ref:
        asset = ref["asset"]
        if not jobs.ASSET_ID.fullmatch(asset):
            raise ValueError("Неизвестная версия рабочего файла")
        base = f"assets/{asset}/revs/{sha}"
        meta = _json(root, base + "/meta.json")
        name = meta["name"]
        if (meta["sha256"] != sha or not name or name == "meta.json" or "/" in name
                or {p.name for p in (root / base).iterdir()} != {name, "meta.json"}):
            raise ValueError("Версия оригинала изменилась")
        file = _path(root, f"{base}/{name}")
        if meta["size"] != file.stat().st_size:
            raise ValueError("Размер оригинала изменился")
    elif "job" in ref:
        other = ref["job"]
        if not jobs.JOB_ID.fullmatch(other) or other == job:
            raise ValueError("Неизвестное задание-источник")
        event = finals.get(other, {})
        out = event.get("outputs", {}).get(ref["output"], {})
        if (event.get("kind") != "job_preview" or out.get("sha") != sha
                or not out.get("file", "").startswith("out/")):
            raise ValueError("Не подтверждён результат предыдущего задания")
        file = _path(root, f"jobs/{other}/{out['file']}")
    else:
        match = packages.REF.fullmatch(f"{ref['package']}/{ref['file']}")
        if not match:
            raise ValueError("Неизвестный пакет")
        base = f"packages/{match[1]}/v{int(match[2])}"
        entries = _json(root, base + "/package.json")["files"]
        entry, = [e for e in entries if e.get("file") == match[3]]
        if entry.get("role") != ref["role"] or entry.get("sha256") != sha:
            raise ValueError("Состав пакета изменился")
        file = _path(root, f"{base}/{match[3]}")
    return file, sha


def _inventory(root, cutoff):
    keys, warnings = [], []
    if not os.path.lexists(root / "jobs"):
        return keys, warnings
    jobs_dir = _path(root, "jobs", "dir")
    for folder in sorted(jobs_dir.iterdir()):
        if not jobs.JOB_ID.fullmatch(folder.name):
            continue
        try:
            job = _path(root, "jobs/" + folder.name, "dir")
            if not os.path.lexists(job / "in"):
                continue
            for file, st in _files(_path(job, "in", "dir")):
                if st.st_mtime_ns < cutoff:
                    keys.append("companion:" + file.relative_to(root).as_posix())
        except _ERRORS:
            warnings.append(f"Не удалось полностью проверить входы задания {folder.name}")
    return keys, warnings


def _refs(text):
    return text.casefold().replace("\\/", "/").replace("\\\\", "/").replace("\\", "/")


def _report_refs(root):
    # Collect explicit references across jobs too. A report in another job may
    # refer to the copy by its full path. Do not read the actual input payloads.
    for area in ("jobs", "pipelines", "route", "rails", "duty", "evidence", "conveyor", "runs"):
        if not os.path.lexists(root / area):
            continue
        folder = _path(root, area, "dir")
        if area == "runs":
            # Only the run metadata. Agent scratch space, prompts and transcripts are private.
            for run in folder.iterdir():
                if RUN_ID.fullmatch(run.name):
                    meta = _json(root, f"runs/{run.name}/run.json")
                    yield _refs(json.dumps(meta, ensure_ascii=False))
            continue
        for file, st in _files(folder, skip_inputs=area == "jobs"):
            if file.suffix.lower() not in _REPORTS:
                continue
            if st.st_size > _LIMIT:
                raise ValueError(f"Слишком большой отчёт для проверки связей · {file.name}")
            text = _refs(file.read_text(encoding="utf-8-sig", errors="replace"))
            if "in/" not in text and "/in" not in text:
                continue
            # Relative in/<role> resolves within this job. A qualified reference
            # to another job must not be attributed to this one's same role.
            if area == "jobs":
                job = file.relative_to(folder).parts[0]
                text = re.sub(r'(?<![\w/-])(?:\.\.?/)*in/', f'jobs/{job}/in/', text)
            yield text


_INPUT_LINK = re.compile(r"""jobs/(j-[a-f0-9]{24})/in(?=/|[\s"',)\]}]|$)(?:/([^/\s"',)\]}]+))?""")


def _links(root, state, pid, events):
    links = set(_INPUT_LINK.findall(_review_refs(state, pid, events)))
    for text in _report_refs(root):
        links.update(_INPUT_LINK.findall(text))
    return links


def _review_refs(state, pid, events):
    # Include previous verdicts, attachments and files referred to by arbitrary
    # tools. The bin journal itself is not a consumer of a removed copy.
    refs = []
    for path in (review_board._verdicts_file, review_board._media_info_file,
                 review_board._agent_comments_file, review_movements._file):
        file = path(state, pid)
        if os.path.lexists(file):
            if vf._linked(file):
                raise ValueError("Ссылка в истории проекта")
            refs.append(json.loads(file.read_text(encoding="utf-8-sig")))
    refs.extend(e for e in events if e.get("kind") not in {"file_binned", "file_returned", "file_burned"})
    return _refs(json.dumps(refs, ensure_ascii=False))


def _job(root, job, finals, active, claims, cutoff, cache):
    folder = _path(root, f"jobs/{job}", "dir")
    manifest = _json(folder, "manifest.json")
    event = finals.get(job, {})
    status = event.get("kind", "").removeprefix("job_")
    inputs = manifest.get("inputs")
    if manifest.get("id") != job or not isinstance(inputs, dict) or not manifest.get("operation"):
        raise ValueError("Не удалось подтвердить описание задания")
    if status not in {"preview", "failed", "cancelled"} or job in active:
        raise ValueError("Не подтверждено завершение задания")
    start, finish = _time(manifest["at"]), _time(event["at"])
    if os.path.lexists(folder / "worker.json"):
        _path(folder, "worker.json")
    if jobs.worker_alive(root, job, started_by=finish):
        raise ValueError("Процесс задания ещё активен")
    if finish < start or finish >= cutoff / 1e9:
        raise ValueError("Задание не завершилось до выбранной даты")
    if event.get("operation", manifest["operation"]) != manifest["operation"] or event.get("target") != manifest.get("task"):
        raise ValueError("В журнале указана другая операция")
    for task in (manifest.get("task"), job if job in claims else None):
        if task and claims.get(task) not in {"accepted", "released", "cancelled", "closed", "done"}:
            raise ValueError(f"Не подтверждено завершение задачи {task}")

    members, roles = [], set()
    for file, st in _files(folder):
        rel = file.relative_to(folder)
        # copy2 can preserve mtime. The same applies to a replaced report or manifest.
        with file.open("rb") as stream:
            changed = bin_history._last_change_ns(stream)
        if changed <= 0 or max(st.st_mtime_ns, changed) >= cutoff:
            raise ValueError("В задании есть файлы от выбранной даты или новее")
        members.append((rel.as_posix(), _stamp(st), changed))
        if rel.parts[0] == "in":
            if len(rel.parts) != 3 or rel.parts[1] not in inputs or rel.parts[1] in roles:
                raise ValueError("Состав входной папки не соответствует заданию")
            roles.add(rel.parts[1])
    if status == "preview":
        if not event.get("outputs"):
            raise ValueError("Не подтверждён состав результата задания")
        for out in event["outputs"].values():
            if not out["file"].startswith("out/") or _hash(_path(folder, out["file"]), cache)[0] != out["sha"]:
                raise ValueError("Результат задания отсутствует или изменён")
    return manifest, status, _digest([manifest, event]), _digest(members)


def _check_copy(root, row, setup, finals, refs, cache, cutoff, receipt):
    job, role, name = owner_bin.temporary_parts(row["key"])
    manifest, status, signature, members = setup
    row.update(operation=manifest["operation"], job_status=status)
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", role) or role not in manifest["inputs"]:
        raise ValueError("В задании нет такого входа")
    original, expected = _original(root, job, manifest["inputs"][role], finals)
    if original.name != name:
        raise ValueError("Имя копии расходится с оригиналом")
    rel = row["key"].partition(":")[2]
    copy = receipt["file"] if receipt else _path(root, rel)
    if copy.stat().st_nlink != 1 or copy.samefile(original):
        raise ValueError("Это не отдельная рабочая копия")
    if not receipt and copy.stat().st_mtime_ns >= cutoff:
        raise ValueError("Копия новее выбранной даты")
    sha, identity = _hash(copy, cache)
    source_sha, source_identity = _hash(original, cache)
    if sha != expected or source_sha != expected or identity[2] != source_identity[2]:
        raise ValueError("Копия или оригинал не совпадают с версией из задания")
    original_key = "companion:" + original.relative_to(root).as_posix()
    row.update(copy_matches=True, original_key=original_key, sha256=sha)
    if receipt and (receipt.get("signature") != signature or receipt["replacement"] != original_key
                    or receipt["sha256"] != sha or receipt["mtime_ns"] >= cutoff):
        raise ValueError("Задание или источник изменились с момента переноса")
    if (job, "") in refs or (job, role.casefold()) in refs:
        raise ValueError("На рабочую копию или её папку ссылается отчёт или запись проекта")
    proof = dict(root=str(root), role="temporary", sha256=sha, mtime_ns=identity[3],
                 modified=copy.stat().st_mtime, replacement=original_key,
                 replacement_sha=expected, signature=signature)
    return proof, (identity, source_identity, members, signature)


def inspect(state, roots, request, shared_sources, *, archived=None):
    """Compute a fresh plan. Neither a hash nor an origin from the client is accepted."""
    if request.verdict != "all":
        raise ValueError("Оценка относится к материалам доски")
    pid, root = request.project_id, roots["companion"].resolve()
    cutoff = round(request.before.timestamp() * 1e9)
    if request.keys:
        keys, warnings = request.keys, []
        for key in keys:
            owner_bin.temporary_parts(key)
        if len(set(keys)) != len(keys):
            raise ValueError("Одна копия выбрана несколько раз")
    else:
        keys, warnings = _inventory(root, cutoff)
    groups = defaultdict(list)
    for key in keys:
        groups[key.split("/")[1]].append(key)
    deps = bin_dependencies.collect(root, roots, set(keys), task_bindings=groups)
    warnings.extend(deps.errors)
    finals, ambiguous, started, running = {}, set(), {}, {}
    for event in deps.events:
        job = event.get("ref")
        if not isinstance(job, str):
            continue
        kind = event.get("kind")
        if kind in jobs.FINAL_KINDS:
            if job in finals or job not in running:
                ambiguous.add(job)
            finals[job] = event
        elif kind in {"job_started", "job_running"}:
            if job in finals or job in running:
                ambiguous.add(job)
            if kind == "job_started":
                if job in started:
                    ambiguous.add(job)
                started[job] = event
            else:
                if job not in started:
                    ambiguous.add(job)
                running[job] = event
    for job in ambiguous:
        finals.pop(job, None)
    active = set(jobs.open_jobs(root, deps.events)) | ambiguous
    claims = {k: (v.get("claim") or {}).get("status") for k, v in work_state(deps.events).items()}
    refs = set()
    if keys:
        try:
            refs = _links(root, state, pid, deps.events)
        except _ERRORS:
            warnings.append("Не все отчёты и ссылки на рабочие копии удалось проверить")
    shared = shared_sources(state, pid, roots, set(keys))
    rows, proofs, identities, cache = [], {}, {}, {}
    for job, members in groups.items():
        setup, reason = None, ""
        try:
            setup = _job(root, job, finals, active, claims, cutoff, cache)
            manifest = setup[0]
            if any(e.get("operation") != manifest["operation"] or e.get("target") != manifest.get("task")
                   for e in (started[job], running[job])):
                raise ValueError("Записи о запуске расходятся с описанием задания")
        except _ERRORS as exc:
            reason = str(exc) if isinstance(exc, ValueError) else "Не удалось проверить задание и его результаты"
        for key in members:
            why = list(deps.blockers.get(key, ()))
            row = dict(key=key, size=0, role="temporary", verdict="", job_id=job, copy_matches=False,
                       job_status=finals.get(job, {}).get("kind", "").removeprefix("job_"),
                       group="blocked", blockers=why, links=[])
            rows.append(row)
            if warnings:
                why.append("Не все зависимости проверены")
            if key in shared:
                why.append("Путь подключён ещё к одному источнику")
            if reason:
                why.append(reason)
            try:
                saved = archived[key] if archived is not None else None
                file = saved["file"] if saved else _path(root, key.partition(":")[2])
                st = file.stat()
                row.update(size=st.st_size, modified_ns=st.st_mtime_ns)
                if not why and setup:
                    proofs[key], identities[key] = _check_copy(root, row, setup, finals, refs, cache, cutoff, saved)
                    row["group"] = "eligible"
            except _ERRORS as exc:
                why.append(str(exc) if isinstance(exc, ValueError) else "Не удалось сверить копию с оригиналом")
    totals = {}
    for group in ("eligible", "confirm", "blocked"):
        subset = [row for row in rows if row["group"] == group]
        totals[group] = dict(count=len(subset), bytes=sum(row["size"] for row in subset))
    token = _digest(["temporary", pid, request.before.isoformat(), request.keys, deps.generation, rows, identities])
    return dict(scope="temporary", before=request.before.isoformat(), token=token, rows=rows,
                totals=totals, warnings=warnings[:8], notices=list(deps.notices)), proofs
