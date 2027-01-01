"""Owner-only V-175 preflight. Evidence is resolved on the server for every write."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

from ...onboarding import bin_dependencies, duty, jobs, owner_bin as storage
from ...storage.safe_io import calc_file_sha256, exclusive_lock, reentrant_lock
from . import bin_history, bin_stages, bin_temporary, review_board, review_files, review_guide, review_movements, review_store


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str
    keys: list[str] | None = Field(default=None, min_length=1, max_length=200)
    before: AwareDatetime
    verdict: Literal["like", "dislike", "all"]
    scope: Literal["board", "temporary"] = "board"


class Commit(Selection):
    keys: list[str] = Field(min_length=1, max_length=200)
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm_external: StrictBool


@dataclass(frozen=True)
class Evidence:
    role: str
    sha: str
    closed: bool = False
    current: bool = False
    replacement: str = ""
    lineage: str = ""
    blockers: tuple[str, ...] = ()
    links: tuple[str, ...] = ()
    review_proof: str = ""


@dataclass(frozen=True)
class Snapshot:
    generation: str
    facts: dict[str, Evidence]
    complete: bool = False
    errors: tuple[str, ...] = ()
    notices: tuple[str, ...] = ()


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


def _identity(roots, key):
    source, _, path = key.partition(":")
    if source not in roots or key != source + ":" + "/".join(storage.vf.clean_relative(path)):
        raise ValueError("Неизвестный источник или путь")
    file = storage.vf.resolve(roots[source], path)
    st = file.stat()
    if st.st_nlink != 1:
        raise ValueError("Несколько имён файла")
    return file, (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size, st.st_ctime_ns)


def _inventory(state, pid, roots, marks):
    """Use the same file walk and grouping rules as the board, including its secondary tabs."""
    settings = review_board._load_board_settings(state, pid)["roots"]
    info = review_board._load_media_info(state, pid)
    walked, warnings, links = {}, [], {}
    for source, folder in roots.items():
        found = storage.vf.find_files(folder, review_files.KINDS, review_files.FILES, review_files.SECONDS,
                                      *review_files.folders_of(source, settings))
        if not folder.is_dir() or found.get("truncated") or found.get("unread"):
            warnings.append(f"Не удалось полностью проверить источник {source}")
        walked[source] = found["files"]
    for source, cells in review_files.cells(walked, info, marks).items():
        for cell in cells:
            key = f"{source}:{cell['path']}"
            for form in cell.get("forms", ()):
                for entry in form["files"]:
                    child = f"{entry.get('root', source)}:{entry['path']}"
                    if child != key:
                        links.setdefault(key, set()).add(child)
                        links.setdefault(child, set()).add(key)
    keys = {f"{s}:{f['path']}" for s, files in walked.items() for f in files}
    for child, about in info.items():
        parent = about.get("made_from")
        if parent and ":" in parent:
            links.setdefault(child, set()).add(parent)
            links.setdefault(parent, set()).add(child)
    for key in marks.keys() | info.keys():
        if ":" in key and key not in keys:
            try:
                _identity(roots, key)
                keys.add(key)
            except (OSError, ValueError):
                pass
    return keys, links, warnings


def _asset_facts(companion, keys, marks, facts):
    """A superseded, accepted asset revision has a stable identity across any workshop.
    Only a recorded forward transition to the current accepted revision closes this branch.
    Keep the imported source and reject a branch whose tip is an undo.
    """
    for key in sorted(keys):
        parts = key.split("/")
        if len(parts) != 5 or parts[0] != "companion:assets" or parts[2] != "revs":
            continue
        _, asset, _, sha, _ = parts
        if not jobs.ASSET_ID.fullmatch(asset) or not jobs.SHA.fullmatch(sha):
            continue
        try:
            current = jobs.asset_state(companion, asset)
        except (ValueError, KeyError, OSError, TypeError):
            facts[key] = bin_stages.Fact(blockers=["Не удалось проверить журнал версий"])
            continue
        replacement = "companion:" + current["file"]
        if current["sha"] == sha or marks.get(replacement, {}).get("verdict") != "like":
            continue
        log = current["log"]
        history = [event["sha"] for event in log if event["action"] not in ("returned", "binned")]
        if not history or history[-1] != current["sha"] or sha not in history[:-1]:
            continue
        if any(event["action"] == "import" and event["sha"] == sha for event in log):
            facts[key] = bin_stages.Fact(role="input", blockers=["Исходная версия рабочего файла"])
            continue
        prior = facts.get(key)
        if next(e["action"] for e in reversed(log) if e["action"] not in ("returned", "binned")) == "undo":
            continue
        if prior and (prior.role != "unknown" or prior.blockers not in ([], ["Нет подтверждённого этапа или происхождения"])):
            continue
        if facts.get(replacement) and facts[replacement].blockers not in ([], ["Нет подтверждённого этапа или происхождения"]):
            continue
        lineage = "asset:" + asset
        facts[key] = bin_stages.Fact(role="version", current=False, closed=True, replacement=replacement, lineage=lineage)
        facts.setdefault(replacement, bin_stages.Fact())
        if facts[replacement].role == "unknown":
            facts[replacement] = bin_stages.Fact(role="version", closed=True, current=True, lineage=lineage)


def _shared_sources(state, pid, roots, candidates):
    """A second registration can consume a file under a completely different key."""
    if not candidates:
        return set()
    other_roots = set()
    db = (Path(state) / "buildbible.db").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(db, uri=True, timeout=1)) as conn:
        for other, path in conn.execute("SELECT project_id,root_path FROM projects_index WHERE project_id<>?", (pid,)):
            if not (Path(path) / ".buildbible/project.json").is_file():
                continue  # a standalone project is not a connected source
            registered = review_guide._registered(state, other)
            if not registered:
                raise ValueError("Регистрация общего источника не подтвердилась")
            base, manifest = registered
            other_roots.add(base)
            other_roots.update(root for _, root in review_guide._sources(other, manifest, private=True))
    shared = set()
    for key in candidates:
        source, _, path = key.partition(":")
        if source not in roots:
            continue
        file = Path(roots[source]).resolve() / path
        if any(file.is_relative_to(r) for r in other_roots) or any(
                source != name and file.is_relative_to(Path(r).resolve()) for name, r in roots.items()):
            shared.add(key)
    return shared


def _task_bindings(facts):
    """Use actual board membership, never folder names or a shared filename prefix."""
    bindings = {}
    for key, fact in facts.items():
        if not fact or not fact.lineage:
            continue
        line = fact.lineage
        bindings.setdefault(line, []).append(key)
        if line.startswith("movement:") and ":stage:" in line:
            movement = line.rsplit(":stage:", 1)[0]
            bindings.setdefault(movement, []).append(key)
            bindings.setdefault(movement.removeprefix("movement:"), []).append(key)
    return bindings


def snapshot(state, pid, roots, keys, marks, links, warnings, *, archived=None):
    """Capture real consumers, including the ones that only pin a job output by SHA."""
    stages = bin_stages.collect(state, pid, roots, keys, marks, archived=archived)
    facts = dict(stages.facts)
    _asset_facts(roots["companion"], keys, marks, facts)
    needed = keys | {facts[k].replacement for k in keys if k in facts and facts[k].replacement}
    identities = {k: {"sha256": k.split("/")[3] if k.startswith("companion:assets/") and len(k.split("/")) == 5
                      else marks.get(k, {}).get("sha256")} for k in needed}
    deps = bin_dependencies.collect(roots["companion"], roots, needed, archived={**identities, **(archived or {})},
                                    task_bindings=_task_bindings(facts))
    comments = review_board._load_agent_comments(state, pid)
    try:
        shared = _shared_sources(state, pid, roots, {k for k in keys if k in facts and facts[k].closed and not facts[k].current})
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        warnings.append("Не удалось проверить общие источники подключённых проектов")
        shared = set()
    errors = tuple(dict.fromkeys([*warnings, *stages.errors, *deps.errors]))
    result = {}
    for key in needed:
        f = facts.get(key, bin_stages.Fact())
        why = [*f.blockers, *deps.blockers.get(key, ())]
        if key in shared:
            why.append("Файл также подключён к другому источнику или проекту")
        related = sorted(links.get(key, ()))
        if related:
            why.append("Связанные файлы карточки защищены от неполного переноса")
        sha = identities[key]["sha256"] or ""
        proof = ""
        mark = marks.get(key, {})
        if not sha and mark.get("verdict") in ("like", "dislike"):
            receipt = (archived or {}).get(key)
            if receipt and receipt.get("review_proof") == "import" and receipt.get("mark") == _digest(mark):
                # verify_receipt has rehashed the original in the bin. Its filesystem
                # change time naturally reflects the move, not the original review.
                sha, reason = receipt["sha256"], ""
            else:
                sha, reason = bin_history.corroborate(roots, key, mark, deps.imports.get(key, ()), _identity)
            proof = "import" if sha else "unverified"
            if reason:
                why.append(reason)
        result[key] = Evidence(f.role, sha, f.closed, f.current, f.replacement, f.lineage, tuple(why), tuple(related), proof)
    generation = _digest([stages.generation, deps.generation,
                          {k: [marks.get(k), comments.get(k), result[k].sha] for k in needed}])
    return Snapshot(generation, result, not errors, errors, tuple(deps.notices))


@contextmanager
def _guard(state, pid, roots):
    # Same locks as job admission, asset imports, the work journal and the board's JSON writers.
    # Journal our own actions only after releasing the journal lock.
    companion = roots["companion"]
    journal = []
    files = [path(state, pid) for path in (review_board._verdicts_file, review_board._media_info_file, review_board._agent_comments_file,
                                           review_board._board_settings_file, review_movements._file)]
    with storage._alone(companion), review_store.as_they_lie():
        try:
            with ExitStack() as stack:
                stack.enter_context(jobs.input_lock(companion))
                stack.enter_context(duty._lock(companion))
                for file in files:
                    stack.enter_context(exclusive_lock(file, storage.TURN))
                stack.enter_context(storage.ch._journal_lock(companion))
                # Same order as relink: journal then registry, including a failed relink's rollback.
                stack.enter_context(reentrant_lock(Path(state) / "buildbible.db", storage.TURN))
                if roots != review_guide.roots(state, pid, private=True):
                    raise ValueError("Источники проекта изменились")
                yield journal
        finally:
            for action, item in journal:
                storage._journal(companion, action, item)


def _verified(file, fact):
    return bool(fact.sha and calc_file_sha256(file) == fact.sha)


def _revision(folder, name, cutoff):
    """An asset folder may contain exactly one reviewed file and its original metadata."""
    meta = folder / "meta.json"
    if (storage.vf._linked(folder) or {p.name for p in folder.iterdir()} != {name, "meta.json"}
            or storage.vf._linked(meta) or meta.stat().st_nlink != 1 or meta.stat().st_mtime >= cutoff):
        raise ValueError("В ревизии есть новый или непроверенный файл")
    return calc_file_sha256(meta)


def _exact(moves, asked, cutoff):
    """V-175 must not expand the owner's selection (thumbnails, sidecars, whole folders)."""
    files = {f: f for _, _, f in asked}
    meta = {}
    for move in moves:
        path = move["from"]
        if move.get("dir"):
            inside = [f for f in files if f.parent == path]
            if len(inside) != 1:
                raise ValueError("Не подтверждён состав ревизии")
            meta[path] = _revision(path, inside[0].name, cutoff)
            files.pop(inside[0])
        elif files.pop(path, None) is None:
            raise ValueError("Есть невыбранные связанные файлы")
    if files:
        raise ValueError("Состав переноса изменился")
    return meta

def inspect(selection: Selection, roots, marks, graph: Snapshot, *, inventory=None, archived=None):
    cutoff = selection.before.timestamp()
    rows, seen, physical = [], {}, set()
    keys = set(selection.keys or ())
    for key in sorted(keys if inventory is None else inventory):
        mark = marks.get(key, {})
        fact = graph.facts.get(key)
        row = dict(key=key, verdict=mark.get("verdict", ""), reviewed=mark.get("updated_at"),
                   role=fact.role if fact else "unknown", blockers=list(fact.blockers) if fact else [],
                   links=list(fact.links) if fact else [], replacement=fact.replacement if fact else "",
                   size=0, group="blocked")
        if fact and fact.review_proof:
            row["review_proof"] = fact.review_proof
        rows.append(row)
        why = row["blockers"]
        try:
            if archived is not None:
                saved = archived[key]
                file = saved["file"]
                stat = file.stat()
                ident = (stat.st_dev, stat.st_ino, round(saved["modified"] * 1e9), stat.st_size)
            else:
                file, ident = _identity(roots, key)
            if ident[:2] in physical:
                raise ValueError("Повторная ссылка на один файл")
            physical.add(ident[:2])
            seen[key] = ident
            row["size"] = ident[3]
            row["modified_ns"] = ident[2]
            stamp = review_guide._said_after(mark, saved["modified"] if archived is not None else file.stat().st_mtime)
            if ident[2] >= round(cutoff * 1_000_000_000) or (stamp and stamp.timestamp() >= cutoff):
                why.append("За границей периода")
            if not stamp or row["verdict"] not in ("like", "dislike"):
                why.append("Нет окончательной оценки этой версии")
            if selection.verdict not in ("all", row["verdict"]):
                why.append("Другая оценка")
            if not graph.complete or not graph.generation or not fact:
                why.append("Не подтверждены этапы и зависимости")
                continue
            if fact.role != "unknown" and (not fact.closed or fact.current):
                why.append("Открытая ветка или текущая версия")
            if fact.role not in ("version", "derived", "preview", "storyboard") and not why:
                why.append("Защищённая роль")
            if not why and not _verified(file, fact):
                why.append("Изменилось содержимое")
            if row["verdict"] == "like" or fact.replacement:
                other = graph.facts.get(fact.replacement)
                accepted = marks.get(fact.replacement, {})
                row["accepted_at"] = accepted.get("updated_at")
                if not (other and other.current and other.closed and other.role == fact.role and fact.lineage
                        and other.lineage == fact.lineage and fact.replacement not in keys and accepted.get("verdict") == "like"):
                    why.append("Нет актуальной принятой замены")
                elif not why:
                    target, identity = _identity(roots, fact.replacement)
                    seen[fact.replacement] = identity
                    when = review_guide._said_after(accepted, target.stat().st_mtime)
                    if not (when and stamp and when > stamp and identity[:2] != ident[:2] and _verified(target, other)):
                        why.append("Замена не подтверждена")
            if not why and archived is None:
                source, path = key.split(":", 1)
                asked = [(source, path, file)]
                moves, versions = storage._plan(roots["companion"], roots, asked)
                metadata = _exact(moves, asked, cutoff)
                if versions:
                    if not all(v["after"] for v in versions):
                        raise ValueError("Последняя рабочая версия")
                    seen[key] = [ident, metadata[file.parent], versions]
                    row["size"] += (file.parent / "meta.json").stat().st_size
            if not why:
                row["group"] = "eligible" if key.startswith("companion:") else "confirm"
        except (ValueError, OSError, RuntimeError, KeyError) as exc:
            why.append(str(exc) if isinstance(exc, ValueError) else "Файл недоступен")
    totals = {}
    for group in ("eligible", "confirm", "blocked"):
        subset = [r for r in rows if r["group"] == group]
        totals[group] = dict(count=len(subset), bytes=sum(r["size"] for r in subset))
    data = [selection.project_id, selection.before.isoformat(), selection.verdict, selection.keys, rows, seen, graph.generation]
    return dict(rows=rows, totals=totals, token=_digest(data), before=selection.before.isoformat(),
                warnings=list(graph.errors[:8]), notices=list(graph.notices))


def _read(state, roots, request, *, archived=None):
    pid = request.project_id
    marks = review_board._load_verdicts(state, pid)
    inventory, links, warnings = _inventory(state, pid, roots, marks)
    keys = set(request.keys) if request.keys else inventory
    graph = snapshot(state, pid, roots, keys, marks, links, warnings, archived=archived)
    plan = inspect(request, roots, marks, graph, inventory=None if request.keys else inventory, archived=archived)
    return plan, graph, marks


def execute(action, payload, state, roots):
    request = (Commit if action == "apply_bin_plan" else Selection).model_validate(payload)
    pid = review_board._validate_project_id(request.project_id)
    if pid != request.project_id or any(review_board._validate_item_key(k) != k or ":" not in k for k in request.keys or ()):
        raise ValueError("Некорректный проект или ключ")
    temporary = request.scope == "temporary"
    if not isinstance(request, Commit):
        if temporary:
            return bin_temporary.inspect(state, roots, request, _shared_sources)[0]
        return _read(state, roots, request)[0]
    if not request.confirm_external or len(set(request.keys)) != len(request.keys):
        raise ValueError("Подтвердите состав переноса")
    companion = roots["companion"]
    with _guard(state, pid, roots) as journal:
        def check(asked, moves, versions):
            if temporary:
                plan, proof = bin_temporary.inspect(state, roots, request, _shared_sources)
                if (plan["token"] != request.token or set(proof) != set(request.keys) or versions
                        or len(asked) != len(request.keys) or plan["warnings"]):
                    raise ValueError("Копия, оригинал или связи изменились. Повторите расчёт")
                return dict(project_id=pid, scope="temporary", before=request.before.isoformat(),
                            verdict="all", proof=proof)
            plan, graph, marks = _read(state, roots, request)
            if (plan["token"] != request.token or plan["totals"]["blocked"]["count"]
                    or len(asked) != len(request.keys) or not graph.complete):
                raise ValueError("Состав или зависимости изменились. Повторите расчёт")
            metadata = _exact(moves, asked, request.before.timestamp())
            proof = {}
            for source, rel, file in asked:
                key = f"{source}:{rel}"
                fact = graph.facts[key]
                proof[key] = dict(sha256=fact.sha, root=str(roots[source].resolve()), modified=file.stat().st_mtime,
                                  role=fact.role, closed=fact.closed, lineage=fact.lineage, replacement=fact.replacement,
                                  replacement_sha=graph.facts[fact.replacement].sha if fact.replacement else "",
                                  mark=_digest(marks[key]), review_proof=fact.review_proof, meta=metadata.get(file.parent),
                                  mtime_ns=file.stat().st_mtime_ns)
            return dict(project_id=pid, before=request.before.isoformat(), verdict=request.verdict, proof=proof)
        pairs = [tuple(k.split(":", 1)) for k in request.keys]
        if temporary:
            for key in request.keys:
                storage.temporary_parts(key)
            title = "Рабочие копии · " + Path(pairs[0][1]).name
        else:
            title = (review_board._load_media_info(state, pid).get(request.keys[0]) or {}).get("title", "")
        item = storage._put(companion, roots, pairs[0], pairs[1:], title, check=check, journal=journal,
                            temporary=temporary)
    return {"ok": True, "project_id": pid, "item": item, "bin": storage.count(companion)}


def restore(state, pid, roots, entry):
    with _guard(state, pid, roots) as journal:
        return storage._restore(roots["companion"], roots, entry, journal=journal)


def burn(state, pid, roots, ids):
    companion = roots["companion"]
    with _guard(state, pid, roots) as journal:
        def check(home, item):
            receipt = item.get("receipt") or {}
            if receipt.get("project_id") != pid or not receipt.get("proof"):
                raise ValueError("У старой записи нет подтверждения зависимостей. Доступен возврат")
            archived = storage.verify_receipt(home, item, roots)
            selection = Selection(project_id=pid, keys=list(archived), before=receipt["before"],
                                  verdict=receipt["verdict"], scope=receipt.get("scope", "board"))
            if selection.scope == "temporary":
                plan, proof = bin_temporary.inspect(state, roots, selection, _shared_sources, archived=archived)
                if set(proof) != set(archived) or plan["warnings"]:
                    raise ValueError("Не удалось подтвердить оригиналы или зависимости. Копии остались в корзине")
                return
            plan, graph, marks = _read(state, roots, selection, archived=archived)
            if plan["totals"]["blocked"]["count"] or not graph.complete:
                raise ValueError("Не удалось подтвердить отсутствие зависимостей. Файлы остались в корзине")
            for key, saved in archived.items():
                fact = graph.facts[key]
                replacement = graph.facts.get(fact.replacement)
                if (saved["mark"] != _digest(marks[key]) or fact.sha != saved["sha256"]
                        or fact.replacement != saved["replacement"] or fact.lineage != saved["lineage"]
                        or saved["replacement_sha"] != (replacement.sha if replacement else "")):
                    raise ValueError("Этап или оценка изменились. Уничтожение отменено")
        return storage._burn(companion, ids, check=check, journal=journal)
