"""Onboarding step 2, ``adopt``: connect an existing product through a companion.

The product stays clean (docs/VISION.md, requirement 8). Everything BuildBible
owns lives in the companion directory: project definition, onboarding report and
the proposed mapping of the product's registers. The product is registered as a
read-only source; private documentation roots found by ``observe`` become
private sources. The mapping stays ``proposed`` until the owner confirms it.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..core.exceptions import ProjectNotFoundError
from ..core.models import AuthorityLevel, Checkout, Source
from ..services.project_service import ProjectService
from ..storage.db import DatabaseManager
from ..storage.project_store import ProjectStore
from ..storage.safe_io import atomic_write_file_cas
from .latin import latin
from .observe import NESTED_ONLY_QUESTION, NO_QUEUE_QUESTION, _frontmatter, _read_text, _snapshot, _walk, observe_project, render_markdown
from .relink import _checked_path, git_identity

MAPPING_SCHEMA = "buildbible.onboarding.mapping/1"
PLAN_WORDS = re.compile(r"roadmap|plan|план", re.IGNORECASE)
QUEUE_DOC_TYPE = re.compile(r"task|queue|todo|backlog|очеред|задач", re.IGNORECASE)
CURRENT_NAME = re.compile(r"current|active|now|текущ|актуальн", re.IGNORECASE)
INACTIVE = {"archived", "superseded", "deprecated", "obsolete", "draft"}


class AdoptError(ValueError):
    pass


def _slug(name: str) -> str:
    """An id from a folder name: Cyrillic is transliterated, anything else unsafe becomes a dash."""
    return latin(name) or "project"


def _free_id(service: ProjectService, base: str, companion: Path) -> str:
    """``base`` or ``base-2``, ``base-3``…: the first id that is free or already belongs to this companion."""
    store = service.project_store
    wanted = store._normalize_path(str(companion))
    for n in range(1, 1000):
        candidate = base if n == 1 else f"{base}-{n}"
        try:
            found = service.get_project(candidate)
        except ProjectNotFoundError:
            return candidate
        if store._normalize_path(found.root_path) == wanted:
            return candidate
    raise AdoptError(f"Не удалось подобрать свободный id для «{base}»")


def _source(source_id: str, name: str, path: Path, *, private: bool, kind: str) -> Source:
    norm = str(path).replace("\\", "/")
    return Source(source_id=source_id, project_id="", name=name, type=kind, uri_or_path=norm,
                  authority=AuthorityLevel.CANONICAL, is_private=private, read_only=True,
                  checkouts=[Checkout(checkout_id=f"{source_id}_checkout", source_id=source_id, local_path=norm)])


def _declared_by_metadata(root: Optional[Path], rel: str) -> Optional[str]:
    """``doc_type`` in the file's front matter when it names a task queue or index."""
    if root is None:
        return None
    meta = _frontmatter(_read_text(root / rel) or "")
    doc_type = meta.get("doc_type", "")
    if QUEUE_DOC_TYPE.search(doc_type) and meta.get("status", "active").lower() not in INACTIVE:
        return doc_type
    return None


def propose_mapping(reports: Dict[str, Any], roots: Optional[Dict[str, Path]] = None) -> Dict[str, Any]:
    """Proposed role of each work register across all sources; the owner confirms or corrects it.

    ``reports`` maps source_id to an observe report (a single report means the product only).
    Work often lives outside the product, in a private docs repository next to it.
    """
    if "schema" in reports:
        reports = {"product": reports}
    roots = roots or {}
    queues, briefs = [], []
    for sid, rep in reports.items():
        queues += [{**q, "source_id": sid} for q in rep["registers"]["queue"]]
        briefs += [{**b, "source_id": sid} for b in rep["registers"]["briefs"]]
    # A nested project's queue (a copy of another project inside this one) is not this project's.
    live = [q for q in queues if not q.get("archived") and not q.get("nested_in")]
    declared = [q for q in live if q.get("declared_in")]
    by_meta = [(q, t) for q in live for t in [_declared_by_metadata(roots.get(q["source_id"]), q["path"])] if t]
    # A handoff file without item markup is filed under briefs by observe; when agent
    # instructions name it and no marked-up queue is named, it is still the work queue.
    declared_briefs = [b for b in briefs if not b.get("archived") and not b.get("nested_in") and b.get("declared_in")]
    canonical, basis = None, None
    if len(declared) == 1:
        canonical, basis = declared[0], "на неё ссылаются инструкции агентов: " + ", ".join(declared[0]["declared_in"])
    elif not declared and len(by_meta) == 1:
        canonical, basis = by_meta[0][0], f"объявлена в метаданных файла: doc_type: {by_meta[0][1]}"
    elif not declared and len([q for q, _ in by_meta if CURRENT_NAME.search(Path(q["path"]).stem)]) == 1:
        # Several files declare themselves task lists (an index and a full registry): the
        # one named "current" is proposed; the owner question below stays open.
        q, t = next((q, t) for q, t in by_meta if CURRENT_NAME.search(Path(q["path"]).stem))
        canonical, basis = q, f"метаданные doc_type: {t} и название текущей очереди; среди нескольких — решает владелец"
    elif not declared and not by_meta and len(declared_briefs) == 1:
        canonical = declared_briefs[0]
        basis = ("на него ссылаются инструкции агентов: " + ", ".join(canonical["declared_in"])
                 + "; разметка статусов не распознана")
        queues = [canonical] + queues
    elif len(live) == 1:
        canonical, basis = live[0], "единственная живая очередь"
    roles = []
    for q in queues:
        if canonical is not None and (q["source_id"], q["path"]) == (canonical["source_id"], canonical["path"]):
            role = "canonical"
        elif q.get("archived"):
            role = "history"
        elif q.get("nested_in"):
            role = "nested"
        elif PLAN_WORDS.search(q["path"]):
            role = "plan"
        else:
            role = "unknown"
        roles.append({"source_id": q["source_id"], "path": q["path"], "role": role,
                      "items": q.get("items"), "by_status": q.get("by_status"),
                      **({"nested_in": q["nested_in"]} if role == "nested" else {})})

    multi = len(reports) > 1
    def where(sid: str, path: str) -> str:
        # People read folder names, not internal source ids.
        label = roots[sid].name if sid in roots else sid
        return f"{label}/{path}" if multi and sid != "product" else path
    owner_questions = []
    has_checks = any(rep["pipeline"]["ci"] or rep["pipeline"]["test_configs"] for rep in reports.values())
    for sid, rep in reports.items():
        for q in rep["owner_questions"]:
            # Queue and pipeline questions are decided across all sources, not per source.
            if q["topic"] == "queue" or (q["topic"] == "pipeline" and has_checks):
                continue
            owner_questions.append({**q, "source_id": sid})
    live_roles = [r for r in roles if r["role"] not in ("history", "nested")]
    nested_roles = [r for r in roles if r["role"] == "nested"]
    if canonical is None and not live_roles and nested_roles:
        owner_questions.insert(0, {"topic": "queue", "question": NESTED_ONLY_QUESTION,
                                   "options": [f"{where(r['source_id'], r['path'])} ← вложенный проект {r['nested_in']}"
                                               for r in nested_roles[:10]]})
    elif canonical is None and not live_roles:
        owner_questions.insert(0, {"topic": "queue", "question": NO_QUEUE_QUESTION, "options": []})
    elif canonical is None or len(live_roles) > 1:
        owner_questions.insert(0, {"topic": "queue",
                                   "question": "Найдено несколько живых очередей. Какая из них каноническая, а какие — планы, "
                                               "дорожные карты или история?"
                                               + (f" Предложена: {where(canonical['source_id'], canonical['path'])} ({basis})."
                                                  if canonical else ""),
                                   "options": [where(r["source_id"], r["path"]) for r in live_roles[:10]]})
    return {
        "schema": MAPPING_SCHEMA,
        "status": "proposed",
        "source_id": canonical["source_id"] if canonical else "product",
        "queue": {"canonical": canonical["path"] if canonical else None, "basis": basis, "registers": roles},
        "questions": [where(sid, q["path"]) for sid, rep in reports.items()
                      for q in rep["registers"]["questions"] if not q.get("archived") and not q.get("nested_in")],
        "decisions": [where(sid, d["path"]) for sid, rep in reports.items()
                      for d in rep["registers"]["decisions"] if not d.get("archived") and not d.get("nested_in")],
        "owner_questions": owner_questions,
    }


OWNER_QUEUE = "queue.owner.json"  # the owner's word on which file is the task list: onboarding/<this>
OWNER_BASIS = "указал владелец"


def _owner_queue(onboarding: Path) -> Optional[Dict[str, Any]]:
    try:
        choice = json.loads((onboarding / OWNER_QUEUE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(choice, dict) and all(isinstance(choice.get(k), str) for k in ("source_id", "path", "root"))
    return choice if ok else None


def apply_owner_queue(mapping: Dict[str, Any], onboarding: Path, roots: Dict[str, Path]) -> Dict[str, Any]:
    """The owner's choice of the task list over what observation proposed.

    The choice names the folder of its source, not only the source id: extra private folders are
    numbered in the order the owner lists them. A file that is gone or unreadable is no choice: the
    proposal and its question stand again. The queue question stays in its place, marked decided:
    the Studio answers setup questions by their number."""
    from .brief import queue_items  # brief imports this module
    choice = _owner_queue(onboarding)
    if not choice:
        return mapping
    # There is one product, wherever it lies now.
    sid = "product" if choice["source_id"] == "product" else next(
        (sid for sid, root in roots.items() if Path(root).resolve() == Path(choice["root"]).resolve()), None)
    found = queue_items(roots[sid], choice["path"]) if sid is not None else {"unreadable": True}
    if found.get("unreadable"):
        return mapping
    queue = mapping["queue"]
    registers = [dict(r) for r in queue["registers"]]
    for r in registers:
        if r["role"] == "canonical":
            r["role"] = "plan" if PLAN_WORDS.search(r["path"]) else "unknown"
    chosen = next((r for r in registers if (r["source_id"], r["path"]) == (sid, choice["path"])), None)
    if chosen is None:
        chosen = {"source_id": sid, "path": choice["path"], "items": None, "by_status": None}
        registers.insert(0, chosen)
    chosen["role"] = "canonical"
    chosen["items"] = len(found["items"]) + found.get("done", 0)
    chosen.pop("nested_in", None)
    decided = f"Главный список задач — {choice['path']}"
    questions = [{**q, "decided": decided} if q.get("topic") == "queue" else q for q in mapping["owner_questions"]]
    return {**mapping, "source_id": sid,
            "queue": {**queue, "canonical": choice["path"], "basis": OWNER_BASIS, "registers": registers},
            "owner_questions": questions}


def _source_roots(companion: Path) -> Dict[str, Path]:
    project = json.loads((companion / ".buildbible" / "project.json").read_text(encoding="utf-8"))
    return {s["source_id"]: Path(s["uri_or_path"]) for s in project.get("sources", [])}


def choose_queue(companion: str | Path, source_id: str, path: str) -> Dict[str, Any]:
    """The owner names the file that is the project's task list. Nothing is written into the product:
    the choice goes to the companion and into the mapping in force, the journal keeps who and when."""
    from .brief import queue_items
    from .changes import record_owner_event
    companion = Path(companion)
    onboarding = companion / "onboarding"
    roots = _source_roots(companion)
    if source_id not in roots:
        raise ValueError(f"Нет такого источника: {source_id}")
    rel = str(path).strip().replace("\\", "/").strip("/")
    parts = Path(rel).parts
    if not rel or Path(rel).is_absolute() or ".." in parts or ":" in rel:
        raise ValueError("Укажите путь к файлу внутри папки источника")
    rel = "/".join(parts)
    queue = queue_items(roots[source_id], rel)
    if queue.get("unreadable"):
        raise ValueError(f"Файл {rel} не найден в источнике, лежит вне его или к нему ведёт ссылка")
    choice = {"source_id": source_id, "root": str(roots[source_id]), "path": rel}
    atomic_write_file_cas(onboarding / OWNER_QUEUE, json.dumps(choice, ensure_ascii=False, indent=2))
    for name in ("mapping.json", "mapping.proposed.json"):
        target = onboarding / name
        if target.exists():
            mapping = apply_owner_queue(json.loads(target.read_text(encoding="utf-8")), onboarding, roots)
            atomic_write_file_cas(target, json.dumps(mapping, ensure_ascii=False, indent=2))
            if name == "mapping.json":
                project = json.loads((companion / ".buildbible" / "project.json").read_text(encoding="utf-8"))
                atomic_write_file_cas(onboarding / "MAPPING.md", render_mapping(mapping, project.get("name", "")))
    current = json.loads((onboarding / "mapping.json").read_text(encoding="utf-8"))
    where = rel if source_id == "product" else f"{roots[source_id].name}/{rel}"
    text = f"Главный список задач — {where}: задач в нём {len(queue['items'])}."
    asked = [n for n, q in enumerate(current["owner_questions"], 1) if q.get("topic") == "queue"]
    for n in asked:
        record_owner_event(companion, "answer", f"owner-question-{n}", text)
    if not asked:
        record_owner_event(companion, "note", None, text)
    return {"source_id": source_id, "path": rel, "items": len(queue["items"]), "done": queue.get("done", 0),
            "method": queue.get("method"), "text": text}


def render_mapping(mapping: Dict[str, Any], product: str) -> str:
    q = mapping["queue"]
    names = {"canonical": "каноническая очередь", "history": "история", "plan": "план или дорожная карта",
             "unknown": "роль не ясна", "nested": "очередь вложенного проекта, не этого"}
    lines = [f"# Карта соответствия: `{product}`", "",
             f"Статус: **{'предложена, ждёт подтверждения владельца' if mapping['status'] == 'proposed' else mapping['status']}**.",
             "Продукт подключён источником `product` только для чтения. Задачи не копируются: очередь остаётся в продукте.", "",
             "## Очереди", ""]
    if q["canonical"]:
        src = f" в источнике `{mapping['source_id']}`" if mapping["source_id"] != "product" else ""
        lines.append(f"Каноническая очередь: `{q['canonical']}`{src} — основание: {q['basis']}.")
    else:
        lines.append("Каноническая очередь не определена: решает владелец.")
    lines.append("")
    for r in q["registers"]:
        src = f" (источник `{r['source_id']}`)" if r.get("source_id", "product") != "product" else ""
        lines.append(f"- `{r['path']}`{src} — {names[r['role']]}")
    if mapping["questions"] or mapping["decisions"]:
        lines += ["", "## Вопросы и решения", ""]
        lines += [f"- вопросы: `{p}`" for p in mapping["questions"]]
        lines += [f"- решения: `{p}`" for p in mapping["decisions"]]
    if mapping["owner_questions"]:
        lines += ["", "## Владельцу", ""]
        for item in mapping["owner_questions"]:
            lines.append(f"- {item['question']}" + (f" — решено: {item['decided']}" if item.get("decided") else ""))
    return "\n".join(lines) + "\n"


def _companion_readme(name: str, product: Path) -> str:
    return (f"# {name}: проект-спутник BuildBible\n\n"
            f"Продукт: `{product}`. BuildBible читает его и никогда в него не пишет.\n\n"
            "Здесь лежит всё своё: определение проекта (`.buildbible/`), отчёт наблюдения и карта "
            "соответствия (`onboarding/`). Очередь задач, решения и инструкции агентов остаются в продукте.\n")


def adopt_project(
    product: str | Path,
    companion: str | Path,
    *,
    project_id: Optional[str] = None,
    name: Optional[str] = None,
    private_paths: Iterable[str | Path] | Dict[str, str] = (),
    db_path: Optional[Path] = None,
    replace_private: bool = False,
) -> Dict[str, Any]:
    """Connect (or look again at) a product. ``replace_private``: ``private_paths`` is the
    owner's whole list of extra private folders, earlier ones not in it are forgotten; given by their
    ids, they keep them."""
    product = _checked_path(product)
    companion = _checked_path(companion, must_exist=False)
    if not product.is_dir():
        raise AdoptError(f"Папка проекта не найдена: {product}")
    if companion == product or product in companion.parents:
        raise AdoptError("Папка с историей не может лежать внутри проекта: в самом проекте BuildBible ничего не пишет")
    if companion in product.parents:
        raise AdoptError("Проект не может лежать внутри папки со своей историей")
    explicit_id = project_id
    name = name or product.name

    meta = companion / ".buildbible" / "project.json"
    _checked_path(meta, must_exist=False)
    if companion.exists() and any(companion.iterdir()) and not meta.exists():
        raise AdoptError(f"Папка {companion} не пуста, и истории BuildBible в ней нет. Выберите для истории другую папку")
    expected_sha = ""
    stale: list = []
    if meta.exists():
        previous_metadata = meta.read_bytes()
        expected_sha = hashlib.sha256(previous_metadata).hexdigest()
        existing = json.loads(previous_metadata)
        if not explicit_id and existing.get("id"):
            project_id = existing["id"]  # a repeated connection keeps the id the companion already has
        if existing.get("id") != project_id:
            raise AdoptError(f"В папке {companion} лежит история другого проекта: «{existing.get('name') or existing.get('id')}»")
        previous = next((s.get("uri_or_path") for s in existing.get("sources", [])
                         if s.get("source_id") == "product"), None)
        if replace_private:
            stale = [s.get("source_id") for s in existing.get("sources", [])
                     if str(s.get("source_id", "")).startswith("private_extra_")]
        if previous is None or Path(previous).resolve() != product:
            raise AdoptError("Спутник уже связан с другим продуктом; используйте «Проект переехал» или другой спутник")

    identity = git_identity(product)
    before = _snapshot(_walk(product))
    report = observe_project(product)
    if not report["read_only"]["unchanged"]:
        raise AdoptError("Проект менялся, пока BuildBible его читала. Повторите, когда в нём никто не работает")

    kind = "git_repo" if identity["is_repository"] else "local_dir"
    sources = [_source("product", name, product, private=False, kind=kind)]
    for i, rel in enumerate(report["docs"]["private_roots"], 1):
        sources.append(_source(f"private_{i}", f"{name}: {rel}", product / rel, private=True, kind="doc_dir"))
    reports: Dict[str, Any] = {"product": report}
    roots: Dict[str, Path] = {"product": product}
    named = private_paths if isinstance(private_paths, dict) else {f"private_extra_{i}": p for i, p in enumerate(private_paths, 1)}
    for sid, extra in named.items():
        extra = Path(extra).resolve()
        if not extra.is_dir():
            raise AdoptError(f"Личная папка не найдена: {extra}")
        if extra == companion or extra in companion.parents or companion in extra.parents:
            raise AdoptError("Личная папка и папка с историей не должны лежать одна в другой")
        extra_report = observe_project(extra)
        if not extra_report["read_only"]["unchanged"]:
            raise AdoptError(f"Папка {extra} менялась, пока BuildBible её читала. Повторите, когда в ней никто не работает")
        reports[sid], roots[sid] = extra_report, extra
        sources.append(_source(sid, extra.name, extra, private=True, kind="doc_dir"))

    # A repeated connection must not follow redirected output files into the
    # read-only product (or any other directory), even if the companion is valid.
    onboarding = companion / "onboarding"
    _checked_path(onboarding, must_exist=False)
    outputs = [companion / "README.md", onboarding / "mapping.json",
               onboarding / "mapping.proposed.json", onboarding / "MAPPING.md"]
    for sid in reports:
        suffix = "" if sid == "product" else f".{sid}"
        outputs.extend(onboarding / f"observe{suffix}.{ext}" for ext in ("json", "md"))
    for target in outputs:
        _checked_path(target, must_exist=False)

    service = ProjectService(ProjectStore(DatabaseManager(db_path)))
    if not project_id:
        project_id = _free_id(service, _slug(product.name), companion)
    project = service.register_companion(project_id, name, str(companion), sources,
                                         description=f"Companion of {product}",
                                         expected_sha256=expected_sha,
                                         metadata={"product_identity": identity},
                                         drop_sources=stale)

    onboarding.mkdir(parents=True, exist_ok=True)
    for sid, rep in reports.items():
        suffix = "" if sid == "product" else f".{sid}"
        atomic_write_file_cas(onboarding / f"observe{suffix}.json", json.dumps(rep, ensure_ascii=False, indent=2))
        atomic_write_file_cas(onboarding / f"observe{suffix}.md", render_markdown(rep))
    mapping = apply_owner_queue(propose_mapping(reports, roots), onboarding, roots)
    mapping_file = onboarding / "mapping.json"
    confirmed = (mapping_file.exists()
                 and json.loads(mapping_file.read_text(encoding="utf-8")).get("status") == "confirmed")
    # A confirmed mapping is the owner's decision: a re-run only proposes next to it.
    target = onboarding / ("mapping.proposed.json" if confirmed else "mapping.json")
    atomic_write_file_cas(target, json.dumps(mapping, ensure_ascii=False, indent=2))
    if not confirmed:
        atomic_write_file_cas(onboarding / "MAPPING.md", render_mapping(mapping, name))
    readme = companion / "README.md"
    if not readme.exists():
        atomic_write_file_cas(readme, _companion_readme(name, product))

    after = _snapshot(_walk(product))
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    return {
        "project_id": project.id,
        "companion": str(companion),
        "sources": [{"source_id": s.source_id, "path": s.uri_or_path, "private": s.is_private,
                     "read_only": s.read_only} for s in project.sources],
        "mapping": str(target),
        "mapping_status": "confirmed" if confirmed else "proposed",
        "canonical_queue": mapping["queue"]["canonical"],
        "owner_questions": len(mapping["owner_questions"]),
        "product_unchanged": not changed,
        "product_changed_paths": changed[:50],
    }
