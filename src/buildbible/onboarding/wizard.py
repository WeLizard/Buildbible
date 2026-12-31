"""P.8 / P.5: the project wizard: what the owner does, on one page, and what that assembles.

The owner writes a phrase or ticks cards; the wizard puts together the tools, the route and the project's
mechanisms at once. Questions are data (``catalog/wizard.json``, models in ``wizard_catalog``): an option may
switch on directions, needs, mechanisms and stages of the route, and open the questions of its branch
(``when``). How the page is made of the answers is in ``wizard_page``. The core knows no product: names live
only in the data.

The wizard is stateless: the caller sends the owner's answers and his phrase and gets the whole page. Nothing
has to be answered: every question may be skipped. A question may come from an agent (``origin: agent``): it
has the same shape and is applied only by the owner's answer.

The same page connects an existing project (P.5): components found by ``observe`` (P.1) tick what they prove,
the stage hints of the route (data in ``tracks/catalog``) point to where the project is, the owner confirms it,
picks another stage or leaves it to the files, and "agree" sets the route. The position is never an acceptance:
stages before it stay unaccepted until C.3 accepts each one.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from ..storage.safe_io import atomic_update_file_cas, atomic_write_file_cas
from ..tracks.service import FULL, ProductionTracks
from . import conveyor, depot, kit_install, needs as needs_book, resources as resource_catalog, wizard_page as page
from .adopt import adopt_project
from .catalog import STARTER
from .changes import _check_name, _record, read_events, record_checked
from .detect import catalog_digest, match_signals
from .observe import _components, _walk
from .relink import _checked_path
from .route import set_route
from .wizard_catalog import LATER, Option, Question, WizardCatalog, chosen_of, is_open, load_catalog, normalize, picked_ids

NAME = re.compile(r"^[^<>:\"/\\|?*\x00-\x1f]{1,120}$")
AUTO = "auto"  # the owner leaves the position to the files
POSITION = "position"
NEW_SIZE = 2  # a new project starts with the route "for oneself"
SETUP = Path("studio") / "setup.json"
COMPONENTS = Path("onboarding") / "components.json"
COMPONENTS_SCHEMA = "bb.wizard.components/1"
HINTS = Path("onboarding") / "stage_hints.json"
HINTS_SCHEMA = "bb.wizard.stage_hints/3"
HINT_LABELS = {"passed": "этап, возможно, уже пройден", "weak": "есть проверки (это не значит, что этап пройден)"}


def _starter() -> List[Dict[str, Any]]:
    try:
        return json.loads(STARTER.read_text(encoding="utf-8")).get("candidates", [])
    except (OSError, ValueError):
        return []


def _unique(items: Iterable[str]) -> List[str]:
    seen, out = set(), []
    for item in items:
        key = item.casefold().strip()
        if key and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _proof(found: Optional[List[Dict[str, Any]]]):
    """Option -> the files that prove it, by the components found in an existing project."""
    hits = {c["id"]: c for c in found or []}

    def files(o: Optional[Option]) -> List[str]:
        out: List[str] = []
        for cid in (o.detected_by if o else []):
            for e in hits.get(cid, {}).get("evidence", []):
                if e["path"] not in out:
                    out.append(e["path"])
        return out[:3]
    return files


def step(answers: Dict[str, Any], extra: Iterable[Dict[str, Any]] = (), **more: Any) -> Dict[str, Any]:
    """The page for the owner's answers: groups of cards, tools, the route.

    ``phrase`` is the project in the owner's words, ``before`` — the same line before his last edit: newly named
    things win over an older click. ``off`` lists mechanisms the owner switched off: reported with ``on: false``.
    ``found`` are the components of an existing project (P.1): they tick what they prove. ``machine`` are the
    rows of the computer's registry (``machine_tools``): with them the shelves say what is here already;
    without them only the catalogs are known. ``route`` is the owner's say about the route: ``size`` (1 a trial,
    2 for oneself, 3 for other people), ``cut`` and ``own`` stages.

    ``answers`` in the result are the ones in force, ``given`` — only what the owner said himself: the caller
    sends ``given`` back, so that a tick brought by a card leaves together with the card.
    """
    return _page(answers, extra, **more)[0]


def _page(answers: Dict[str, Any], extra: Iterable[Dict[str, Any]] = (), catalog: Optional[WizardCatalog] = None,
          off: Iterable[str] = (), found: Optional[List[Dict[str, Any]]] = None,
          machine: Optional[List[Dict[str, Any]]] = None, phrase: Optional[str] = None, before: Optional[str] = None,
          route: Optional[Dict[str, Any]] = None, size: int = NEW_SIZE, project: Optional[str] = None):
    """``step``, plus the route as arguments of ``set_route`` (None without a direction)."""
    catalog = catalog or load_catalog()
    known_ids = {q.id for q in catalog.questions}  # an agent question never replaces one of the catalog
    questions = list(catalog.questions) + [Question.model_validate({**q, "origin": "agent"}) for q in extra
                                           if q.get("id") not in known_ids]
    by_id = {q.id: q for q in questions}
    given = normalize(questions, answers)
    phrase = " ".join(phrase.split()) if isinstance(phrase, str) else ""
    heard = page.hear(questions, phrase, catalog.speech)
    if before is not None:
        given = page.told_anew(questions, given, page.hear(questions, before, catalog.speech), heard)
    proof = _proof(found)
    answers, origins = page.lay(questions, given, heard, proof)
    given = {qid: a for qid, a in given.items() if is_open(by_id[qid], chosen_of(answers))}
    picks = page.in_force(questions, answers)

    # Several options of one question: their effects are merged (union, first mention wins).
    effects = [(o.title, o.effects) for _, o, _ in picks]
    effects += [(page.answer_text(by_id[parent], answers[parent]), q.otherwise) for q in questions
                if q.when and is_open(q, chosen_of(answers))
                and not any(q.option(i).effects.needs for i in picked_ids(answers.get(q.id)))
                for parent in list(q.when)[:1]]
    directions = _unique(t for _, e in effects for t in e.tracks)
    off = set(off or ())
    mechanisms: List[Dict[str, Any]] = []
    for title, e in effects:
        for m in e.mechanisms:
            if m not in {x["id"] for x in mechanisms}:
                mechanisms.append({"id": m, "title": catalog.mechanisms[m].title,
                                   "kind": catalog.mechanisms[m].kind, "from": title, "on": m not in off})
    switched = {m["id"] for m in mechanisms}
    detected = {c["id"] for c in found or []}
    kit = [{"id": mid, "title": m.project_section, "hint": m.section_hint,
            "recommended": mid in switched or bool(detected.intersection(m.section_detected_by)),
            "existing_default": m.section_existing, "on": mid not in off}
           for mid, m in catalog.mechanisms.items() if m.project_section]

    def wanted(key: str) -> List[Dict[str, str]]:
        out: Dict[str, Dict[str, str]] = {}
        for title, e in effects:
            for n in getattr(e, key):
                out.setdefault(n.casefold(), {"need": n, "from": title})
        return list(out.values())

    needs = wanted("needs")
    shelves = needs_book.shelves(needs, machine, handy=wanted("handy"),
                                 tools=[t for _, e in effects for t in e.tools], project=project)
    rows = {r["id"]: r for r in machine or []}

    def here(o: Option) -> bool:
        """The program an option is about is on this computer already."""
        need = needs_book.find(o.effects.needs[0]) if rows and o.effects.needs else None
        return bool(need) and needs_book.cover(need, rows, project)[0] == "here"

    def brings(o: Option) -> List[str]:
        """What ticking an option adds, in words: what it needs, else what it switches on in the project."""
        return _unique((needs_book.find(n) or {"title": n})["title"] for n in o.effects.needs) or [
            catalog.mechanisms[m].title for m in o.effects.mechanisms]

    choice = page.route_choice(route, size)
    stages: List[Dict[str, Any]] = []
    gone: List[Dict[str, Any]] = []
    spec = None
    resource_templates = []
    if directions:
        service = ProductionTracks()
        spec = page.route_spec(picks, directions, choice)
        stages, gone = page.route_rows(service, spec, picks, choice)
        resource_templates = resource_catalog.templates(service, directions)

    trail = []
    for q in questions:
        a = answers.get(q.id)
        text = page.answer_text(q, a) if a else ""
        if not text:
            continue
        marks = origins.get(q.id, {})
        trail.append({"id": q.id, "text": q.text, "answer": text, "own": "own" in a, "later": LATER in a,
                      "found": list(dict.fromkeys(f for i in picked_ids(a) for f in proof(q.option(i))))[:3],
                      "filled": bool(marks) and all(m.by == "files" for m in marks.values())})
    return {
        "answers": answers, "given": given, "phrase": phrase,
        "understood": page.understood(questions, heard), "examples": catalog.examples,
        "groups": page.groups(questions, answers, origins, proof, here, brings),
        "guess": page.guess(questions, answers, origins),
        "off": _unique(m["id"] for m in [*mechanisms, *kit] if not m["on"]),
        "trail": trail,
        "route": choice,
        "assembled": {"tracks": [{"id": t, "title": _track_title(t)} for t in directions],
                      "route": stages, "cut": gone, "mechanisms": mechanisms, "kit": kit, "needs": needs,
                      "shelves": shelves, "resources": resource_templates},
    }, spec


def _track_title(track_id: str) -> str:
    return next((t["title"] for t in ProductionTracks().list_tracks() if t["id"] == track_id), track_id)


def slug(name: str) -> str:
    text = re.sub(r"[^\w\-]+", "-", name.strip().casefold(), flags=re.UNICODE).strip("-_")
    return text[:60] or "project"


def _setup(state: Dict[str, Any], *, configure_kit: bool = False, take: Iterable[str] = (), **more: Any) -> Dict[str, Any]:
    """The companion's ``studio/setup.json``: one format for a new and an existing project.

    ``answers`` are the ones in force, for whoever reads the file. ``given`` is where the next pass starts:
    facts brought by the cards are not in it, so they can leave with their cards. Mechanisms the owner
    switched off are kept as switched off, ``take`` are the handy tools he ticked, ``route`` his say about the
    route and what to do at its stages.
    """
    assembled = {key: value for key, value in state["assembled"].items() if key not in ("kit", "cut")}
    mechanisms = assembled["mechanisms"]
    facts = {q.id for q in load_catalog().questions if q.layered}
    given = {**{k: v for k, v in state["answers"].items() if k not in facts},
             **{k: v for k, v in state["given"].items() if k in facts}}
    setup = {"schema_version": "bb.project_setup/1", "answers": state["answers"], "given": given,
             "phrase": state["phrase"], "trail": state["trail"], "assembled": assembled,
             "route": {**state["route"], "todo": {s["id"]: s["todo"] for s in assembled["route"] if s["todo"]}},
             "take": _known_refs(state, take),
             "mechanisms": {"on": [m["id"] for m in mechanisms if m["on"]],
                            "off": [m["id"] for m in mechanisms if not m["on"]]}, **more}
    if configure_kit:
        setup["kit"] = {m["id"]: m["on"] for m in state["assembled"]["kit"]}
    return setup


def _known_refs(state: Dict[str, Any], take: Iterable[str]) -> List[str]:
    """Only what the page offered as handy: a stale tick is not kept."""
    offered = {item["ref"] for item in state["assembled"]["shelves"]["handy"]}
    return [ref for ref in dict.fromkeys(take or ()) if ref in offered]


def _resource_names(templates: List[Dict[str, Any]], submitted: Optional[Dict[str, List[str]]]) -> Dict[str, List[str]]:
    """Normalize and validate requested resource cards before the new project folder exists."""
    if submitted is None:
        submitted = {}
    if not isinstance(submitted, dict):
        raise ValueError("Ресурсы должны быть списком имён для предложенных видов")
    by_kind = {item["kind"]: item for item in templates}
    if set(submitted) - set(by_kind):
        raise ValueError("Направление изменилось. Обновите шаблоны ресурсов и повторите создание")
    out: Dict[str, List[str]] = {}
    total = 0
    for kind, raw_names in submitted.items():
        if not isinstance(raw_names, list) or len(raw_names) > 30:
            raise ValueError("Для каждого шаблона можно указать не больше 30 имён")
        names: List[str] = []
        seen = set()
        for raw in raw_names:
            if not isinstance(raw, str):
                raise ValueError("Имя ресурса должно быть текстом")
            name = " ".join(raw.split())
            if not name:
                continue
            if len(name) > conveyor.NAME_LIMIT:
                raise ValueError(f"Имя ресурса не должно быть длиннее {conveyor.NAME_LIMIT} знаков")
            folded = name.casefold()
            if folded in seen:
                raise ValueError(f"Повторяется имя «{name}» в шаблоне «{by_kind[kind]['title']}»")
            seen.add(folded)
            names.append(name)
        total += len(names)
        if names:
            out[kind] = names
    if total > 100:
        raise ValueError("В проекте можно сразу создать не больше 100 ресурсов")
    return out


def create(state_dir: Path, db_path: Path, answers: Dict[str, Any], name: str,
           folder: Optional[str] = None, off: Iterable[str] = (), *,
           configure_kit: bool = False, take: Iterable[str] = (),
           resources: Optional[Dict[str, List[str]]] = None, **page_args: Any) -> Dict[str, Any]:
    """A new project from the wizard: an empty folder, its companion and the route.

    BuildBible creates only the empty project folder; everything of its own goes to the companion. Nothing has
    to be answered: without a direction the project has no route yet. ``page_args`` are those of ``step``.
    """
    if not isinstance(name, str) or not NAME.fullmatch(name.strip()):
        raise ValueError("Название проекта: от 1 до 120 символов, без < > : \" / \\ | ? *")
    name = name.strip()
    state, spec = _page(answers, off=off, **page_args)
    named_resources = _resource_names(state["assembled"].get("resources", []), resources)
    if folder:
        product = Path(folder).expanduser()
    else:
        home = depot.get_depot(state_dir)
        if home is None:
            raise ValueError("Укажите папку проекта или сначала задайте папку с проектами")
        product = home / slug(name)
    product = product.resolve()
    if product.exists() and (not product.is_dir() or any(product.iterdir())):
        raise ValueError(f"Папка {product} уже существует и не пуста. Для готового проекта выберите «Подключить существующую папку»")
    companion = depot.companion_for(state_dir, product)
    product.mkdir(parents=True, exist_ok=True)
    result = adopt_project(product, companion, name=name, db_path=db_path)
    setup = _setup(state, configure_kit=configure_kit, take=take, mode="new")
    atomic_write_file_cas(Path(result["companion"]) / SETUP, json.dumps(setup, ensure_ascii=False, indent=2))
    if spec:
        set_route(Path(result["companion"]), "owner", state["phrase"] or name, **spec)
        for kind, names in named_resources.items():
            for resource_name in names:
                conveyor.add_thing(Path(result["companion"]), "owner", kind, resource_name)
    return {"project_id": result["project_id"], "product": str(product), "companion": result["companion"]}


# ------------------------------------------------------- an existing project (P.5)

def _project(companion: Path) -> Dict[str, Any]:
    return json.loads((Path(companion) / ".buildbible" / "project.json").read_text(encoding="utf-8"))


def _git_dir(product: Path) -> Optional[Path]:
    """The product's ``.git`` from files only: a directory, or the file a worktree has."""
    dot = product / ".git"
    if dot.is_dir():
        return dot
    if dot.is_file():
        try:
            line = dot.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
        if line.startswith("gitdir:"):
            target = Path(line.split(":", 1)[1].strip())
            return target if target.is_absolute() else (product / target).resolve()
    return None


def _head(git: Path) -> Optional[str]:
    """Current HEAD without running git: a loose ref, ``packed-refs``, or a detached commit."""
    try:
        head = (git / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not head.startswith("ref:"):
        return head or None
    ref = head.split(":", 1)[1].strip()
    try:
        return (git / ref).read_text(encoding="utf-8", errors="replace").strip() or f"ref:{ref}"
    except OSError:
        pass
    try:
        lines = (git / "packed-refs").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return f"ref:{ref}"
    for line in lines:
        if line.startswith(("#", "^")):
            continue
        sha, _, name = line.partition(" ")
        if name.strip() == ref:
            return sha
    return f"ref:{ref}"


def _mark(product: Path) -> Dict[str, Any]:
    """The product state found components belong to: a commit, or the folder itself."""
    git = _git_dir(product)
    head = _head(git) if git is not None else None
    if head is not None:
        return {"vcs": "git", "head": head}
    try:
        return {"vcs": "none", "mtime_ns": product.stat().st_mtime_ns,
                "entries": len(list(product.iterdir()))}
    except OSError:
        return {"vcs": "none", "mtime_ns": None, "entries": None}


def components(companion: Path) -> List[Dict[str, Any]]:
    """What the project carries, from the companion's observe report (P.1).

    A companion made before P.1 has no ``components``: the product is looked at
    again, read-only, with the same walk and limits as ``observe``. What was found
    is kept in the companion's ``onboarding/components.json`` together with the
    product state it belongs to, so later steps skip the walk until that state
    changes. Nothing is written into the product itself.
    """
    companion = Path(companion)
    try:
        report = json.loads((companion / "onboarding" / "observe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {}
    digest = catalog_digest()
    if isinstance(report.get("components"), list) and report.get("components_catalog") == digest:
        return report["components"]  # the report knows every detector of the current catalog
    product = next((s.get("uri_or_path") for s in _project(companion).get("sources", [])
                    if s.get("source_id") == "product"), None)
    if not product or not Path(product).is_dir():
        return []
    product = Path(product)
    mark = _mark(product)
    try:
        cached = json.loads((companion / COMPONENTS).read_text(encoding="utf-8"))
        if (cached.get("mark") == mark and cached.get("catalog") == digest
                and isinstance(cached.get("components"), list)):
            return cached["components"]
    except (OSError, ValueError):
        pass
    try:
        found = _components(_walk(product))
    except (OSError, ValueError):
        return []
    try:
        atomic_write_file_cas(companion / COMPONENTS, json.dumps(
            {"schema_version": COMPONENTS_SCHEMA, "mark": mark, "catalog": digest, "components": found},
            ensure_ascii=False, indent=2))
    except OSError:
        pass
    return found


def _looked_for(signal: Dict[str, Any]) -> str:
    """What a signal looks for, in words: its label, or the file pattern when the data has none."""
    if isinstance(signal.get("label"), str) and signal["label"].strip():
        return signal["label"].strip()
    if "file" in signal:
        return f"файлы {signal['file']}"
    if "contains" in signal:
        return f"текст в файлах {signal['contains']['glob']}"
    return f"ключ {signal['json_key']['key']} в {signal['json_key']['file']}"


def stage_looks(companion: Path, stage_ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """What was looked for in the product's files for each stage, and what was found.

    ``{stage: {"looked": [{label, weak, files}], "passed": bool, "weak": bool}}`` for every
    stage that has hint data, in the data's order; ``files`` is empty when nothing matched.
    ``passed``: a non-weak hint found files (work of the stage is visible); ``weak``: only
    weak ones did. Observations only (read-only walk, ``match_signals``): they never pick
    a position or accept a stage. Cached in the companion, keyed by the product state and
    the stage's hint data, so the product is walked only when it changed or a stage is new.
    """
    companion = Path(companion)
    tracks = ProductionTracks()
    specs = {sid: tracks.stage_hints(sid) for sid in dict.fromkeys(stage_ids)}
    specs = {sid: h for sid, h in specs.items() if h["passed"] or h["weak"]}
    if not specs:
        return {}
    product = next((s.get("uri_or_path") for s in _project(companion).get("sources", [])
                    if s.get("source_id") == "product"), None)
    if not product or not Path(product).is_dir():
        return {}
    product = Path(product)
    mark = _mark(product)
    try:
        cache = json.loads((companion / HINTS).read_text(encoding="utf-8"))
        if cache.get("schema_version") != HINTS_SCHEMA or cache.get("mark") != mark or not isinstance(cache.get("rows"), dict):
            cache = {}
    except (OSError, ValueError):
        cache = {}
    rows = cache.get("rows", {})
    key = {sid: hashlib.sha256(json.dumps(h, sort_keys=True).encode()).hexdigest()[:16] for sid, h in specs.items()}
    stale = [sid for sid in specs if rows.get(sid, {}).get("key") != key[sid]]
    if stale:
        try:
            walk = _walk(product)
            for sid in stale:
                looked: List[Dict[str, Any]] = []
                for kind in ("passed", "weak"):
                    signals = specs[sid][kind]
                    hits = match_signals(walk, signals) if signals else []
                    groups: Dict[str, Dict[str, Any]] = {}
                    for signal in signals:
                        label = _looked_for(signal)
                        groups.setdefault(label, {"label": label, "weak": kind == "weak", "files": []})
                    for hit in hits:
                        files = groups[_looked_for(signals[hit["signal"]])]["files"]
                        if hit["path"] not in files:
                            files.append(hit["path"])
                    for group in groups.values():
                        # Shown as examples: the files nearest the root first (README.md, server.ts),
                        # not whatever the walk met first deep inside docs/.
                        group["files"] = sorted(group["files"], key=lambda p: (p.count("/"), p.lower()))[:5]
                    looked += groups.values()
                rows[sid] = {"key": key[sid], "looked": looked}
        except (OSError, ValueError):
            return {}
        try:
            atomic_write_file_cas(companion / HINTS, json.dumps(
                {"schema_version": HINTS_SCHEMA, "mark": mark, "rows": rows}, ensure_ascii=False, indent=2))
        except OSError:
            pass
    out = {}
    for sid in specs:
        looked = rows[sid]["looked"]
        passed = any(g["files"] and not g["weak"] for g in looked)
        out[sid] = {"looked": looked, "passed": passed,
                    "weak": not passed and any(g["files"] for g in looked)}
    return out


def _short(looks: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for sid, look in looks.items():
        if not (look["passed"] or look["weak"]):
            continue
        weak = not look["passed"]
        files = list(dict.fromkeys(f for g in look["looked"] if g["weak"] == weak for f in g["files"]))[:5]
        out.append({"stage": sid, "label": HINT_LABELS["weak" if weak else "passed"], "weak": weak, "files": files})
    return out


def stage_hints(companion: Path, stage_ids: Iterable[str]) -> List[Dict[str, Any]]:
    """Files that make a stage look done: ``[{stage, label, weak, files}]``, route order.

    The short form of ``stage_looks`` for agents (where to look first when they verify a
    stage): only stages where something was found, the non-weak files first.
    """
    return _short(stage_looks(companion, stage_ids))


def _found_rows(look: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What was found for a stage, as ``[{label, files}]``: kept with the owner's position."""
    return [{"label": g["label"], "files": g["files"][:3]} for g in (look or {}).get("looked", [])
            if g["files"] and not g["weak"]]


def _read_setup(companion: Path) -> Dict[str, Any]:
    try:
        data = json.loads((Path(companion) / SETUP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _stored_kit(data: Dict[str, Any]) -> Dict[str, bool]:
    kit = data.get("kit")
    return {mid: on for mid, on in kit.items() if isinstance(on, bool)} if isinstance(kit, dict) else {}


def project_kit(companion: Path) -> Dict[str, bool]:
    """Sections configured by the owner. An older setup has no explicit preference."""
    return _stored_kit(_read_setup(companion))


def _tracks(companion: Path) -> ProductionTracks:
    """The project's own directions, or the ones of BuildBible."""
    rails = companion / "rails"
    try:
        return ProductionTracks(catalog_dir=rails) if rails.is_dir() and not rails.is_symlink() else ProductionTracks()
    except ValueError:
        return ProductionTracks()  # a broken catalog of the project does not hide its route


def stage_skills(companion: Path, stage_ids: Iterable[str]) -> Dict[str, List[str]]:
    """The skills an agent reads for the work of each stage."""
    tracks = _tracks(Path(companion))
    return {sid: tracks.stage_skills(sid) for sid in stage_ids}


def stage_todo(companion: Path, stage_ids: Iterable[str]) -> Dict[str, List[Dict[str, str]]]:
    """What to do at each stage: ``[{"text", "from"?}]``, ``from`` — the owner's answer it comes from.

    As the owner's last route gave it; for a stage it does not know (a route made before that, or made
    outside the wizard) the words of the track itself.
    """
    companion = Path(companion)
    route = _read_setup(companion).get("route")
    told = route.get("todo") if isinstance(route, dict) and isinstance(route.get("todo"), dict) else {}
    tracks = _tracks(companion)
    out = {}
    for sid in stage_ids:
        rows = told.get(sid)
        valid = isinstance(rows, list) and all(isinstance(r, dict) and isinstance(r.get("text"), str) for r in rows)
        out[sid] = rows if valid else [{"text": text} for text in tracks.stage_todo(sid)]
    return out


def saved(companion: Path) -> Dict[str, Any]:
    """The choices of the last pass, so that the next one starts from them."""
    data = _read_setup(companion)
    where = data.get("position") if isinstance(data.get("position"), dict) else {}
    if where.get("stage") and where.get("basis") == "files":
        position = AUTO  # "let BuildBible decide by the files": decided again on the next pass
    else:
        position = where.get("stage") or (LATER if where.get(LATER) else None)
    mechanisms = data.get("mechanisms")
    old_off = mechanisms.get("off") if isinstance(mechanisms, dict) else None
    kit = _stored_kit(data)
    off = [mid for mid in old_off if isinstance(mid, str) and mid not in kit] if isinstance(old_off, list) else []
    answers = next((data[key] for key in ("given", "answers") if isinstance(data.get(key), dict)), {})
    route = data.get("route") if isinstance(data.get("route"), dict) else {}
    return {"answers": answers, "phrase": data.get("phrase") if isinstance(data.get("phrase"), str) else "",
            "route": {key: route[key] for key in ("size", "cut", "own") if key in route},
            "take": data.get("take") if isinstance(data.get("take"), list) else [],
            "position": position, "off": [*off, *(mid for mid, on in kit.items() if not on)],
            **({"kit": kit} if kit else {})}


def _position_card(route: List[Dict[str, Any]], looks: Dict[str, Dict[str, Any]],
                   suggested: Dict[str, Any], seen: bool) -> Dict[str, Any]:
    """"Where is the project now": the stage the files point to is offered; the owner confirms or picks."""
    if seen:
        text = "Мы посмотрели файлы проекта — похоже, вы здесь"
        why = ("Этапы до него отметятся пройденными: где нашлись следы — по файлам; где следов нет, но дальше "
               "нашлась работа, — с такой пометкой, а не с ваших слов. Это не приёмка: каждый этап вы примете отдельно.")
    else:
        text = "Мы посмотрели файлы проекта — следов этапов не нашлось"
        why = ("Если проект дальше начала, выберите свой этап: этапы до него отметятся пройденными "
               "с ваших слов. Это не приёмка: каждый этап вы примете отдельно.")
    stages = []
    for s in route:
        look = looks.get(s["id"])
        stages.append({"id": s["id"], "title": s["title"], "terminal": s["terminal"],
                       "known": look is not None, "seen": bool(look and look["passed"]),
                       "looked": (look or {}).get("looked", [])})
    return {"text": text, "why": why, "stages": stages, "suggested": suggested["id"], "by_files": seen}


def existing_step(companion: Path, answers: Dict[str, Any], position: Optional[str] = None,
                  off: Iterable[str] = (), *, keep_route: bool = False, **page_args: Any) -> Dict[str, Any]:
    """The page for a connected project: what was found in it and where it is on the route.

    Where the project is comes from its files first: the furthest stage whose work is visible in them. Until the
    owner says something else the position is that stage (``position_basis: files``, not confirmed by him), or
    "later" when nothing was found; he confirms it, picks another or says "later" (``position_said``).
    With ``keep_route`` the page only configures the project: the existing route (including an unset one) is
    authoritative, no position is looked for. ``page_args`` are those of ``step``.
    """
    state = _existing_page(companion, answers, position, off, keep_route=keep_route, **page_args)[0]
    covered = kit_install.connected(companion)
    for shelf in ("connect", "get", "handy"):
        for item in state["assembled"]["shelves"][shelf]:
            if item["ref"] in covered:
                item["connected"] = True
    return state


def wanted_tools(companion: Path, machine: Optional[List[Dict[str, Any]]]):
    """The shelves by the project's saved answers and its files, as of now, and the handy tools the owner ticked:
    what ``kit_install`` connects. A project that has not been through the wizard has what its files prove."""
    last = saved(companion)
    state = _existing_page(companion, last["answers"], off=last["off"], keep_route=True, machine=machine, phrase=last["phrase"])[0]
    return state["assembled"]["shelves"], last["take"]


def tools_summary(companion: Path) -> Optional[Dict[str, int]]:
    """How many of the tools chosen in the wizard are connected; None for a project that has not been through it."""
    setup = _read_setup(companion)
    assembled = setup.get("assembled")
    shelves = assembled.get("shelves") if isinstance(assembled, dict) else None
    return kit_install.summary(companion, shelves, saved(companion)["take"]) if isinstance(shelves, dict) else None


def _existing_page(companion: Path, answers: Dict[str, Any], position: Optional[str] = None,
                   off: Iterable[str] = (), *, keep_route: bool = False, **page_args: Any):
    companion = Path(companion).resolve()
    found = components(companion)
    project = _project(companion)
    state, spec = _page(answers, open_questions(companion), off=off, found=found, size=FULL,
                        project=project.get("id"), **page_args)
    state.update(mode="existing", project=project.get("name"), keep_route=keep_route,
                 found=[{"id": c["id"], "title": c["title"], "strong": c.get("strong", False),
                         "evidence": c.get("evidence", [])[:3]} for c in found])
    if keep_route:
        state["assembled"].update(tracks=[], route=[], cut=[])
        return state, None
    route = state["assembled"]["route"]
    if not route:
        state.update(position=None, position_basis=None, position_said=False, position_card=None)
        return state, spec
    ids = [s["id"] for s in route]
    looks = stage_looks(companion, ids)
    seen = [s for s in route if looks.get(s["id"], {}).get("passed")]
    suggested = seen[-1] if seen else route[0]
    said = position in (AUTO, LATER) or position in ids
    if not said:
        position = AUTO if seen else LATER
    auto = position == AUTO
    where = suggested["id"] if auto else position
    state.update(position_card=_position_card(route, looks, suggested, bool(seen)), hints=_short(looks),
                 hint_suggestion={"stage": seen[-1]["id"], "title": seen[-1]["title"]} if seen else None,
                 suggestion={"stage": suggested["id"], "title": suggested["title"], "by_files": bool(seen)})
    here = ids.index(where) if where in ids else -1
    # Stages with no traces of their own before a stage whose work is visible are marked because of
    # that later work, not because the owner said so: confirming the offered stage says nothing of them.
    visible = [i for i, s in enumerate(route) if i <= here and looks.get(s["id"], {}).get("passed")]
    for i, s in enumerate(route):
        s["place"] = "before" if i < here else "here" if i == here else "after"
        if i < here:  # why a passed stage is marked: its own files, the owner's word, or a later stage's files
            own = looks.get(s["id"], {}).get("passed")
            later = any(j > i for j in visible)
            s["basis"] = "files" if own else "inferred" if (auto or later) else "owner_word"
        elif i == here:
            s["basis"] = "files" if auto else "owner_word"
    title = route[here]["title"] if here >= 0 else "пока не знаю"
    state["trail"].insert(min(1, len(state["trail"])), {
        "id": POSITION, "text": "Где проект сейчас?",
        "answer": title + (" — по файлам, не подтверждено владельцем" if auto else ""), "own": False,
        "later": where == LATER, "auto": auto,
        "found": [f for row in _found_rows(looks.get(where)) for f in row["files"]][:3] if here >= 0 else []})
    state.update(position=where, position_said=said,
                 position_basis=("files" if auto else "owner_word") if here >= 0 else None)
    return state, spec


def _existing_setup_data(previous: Optional[bytes]) -> Dict[str, Any]:
    try:
        setup = json.loads(previous) if previous is not None else {"mode": "existing"}
    except ValueError as exc:
        raise ValueError("Настройки проекта повреждены") from exc
    if not isinstance(setup, dict):
        raise ValueError("Настройки проекта повреждены")
    return setup


def _update_existing_setup(companion: Path, update: Callable[[Dict[str, Any]], None]) -> None:
    def transform(previous: Optional[bytes]) -> bytes:
        setup = _existing_setup_data(previous)
        update(setup)
        return json.dumps(setup, ensure_ascii=False, indent=2).encode("utf-8")

    atomic_update_file_cas(_checked_path(companion / SETUP, must_exist=False), transform)


def save_existing_kit(companion: Path, answers: Dict[str, Any], off: Iterable[str] = (), *,
                      configure_kit: bool = False, edited_answers: bool = False, take: Iterable[str] = (),
                      **page_args: Any) -> Dict[str, Any]:
    """Save the owner's selections without assigning a route or moving its position."""
    state = _existing_page(companion, answers, off=off, keep_route=True, **page_args)[0]
    selections = _setup(state, configure_kit=configure_kit, take=take)

    def update(setup: Dict[str, Any]) -> None:
        for key in ("mechanisms", "assembled", "kit"):
            if key in setup and not isinstance(setup[key], dict):
                raise ValueError("Настройки проекта повреждены")
        setup.setdefault("schema_version", selections["schema_version"])
        setup.setdefault("mechanisms", {}).update(selections["mechanisms"])
        setup["take"] = selections["take"]
        if configure_kit:
            setup.setdefault("kit", {}).update(selections["kit"])
        if edited_answers:
            setup.update({key: selections[key] for key in ("answers", "given", "phrase")})
        assembled = setup.setdefault("assembled", {})
        for key in ("mechanisms", "needs", "shelves"):
            assembled[key] = selections["assembled"][key]
        for old in ("tools", "gaps"):  # the lists of an earlier pass: the shelves replace them
            assembled.pop(old, None)

    _update_existing_setup(companion, update)
    return {"saved": True}


def _titles(stages: List[Dict[str, Any]]) -> str:
    return ", ".join(f"«{s['title']}»" for s in stages)


def _position_text(stages: List[Dict[str, Any]], here: Optional[int], basis: Optional[str],
                   said: Dict[str, str]) -> str:
    """The journal's words for the position: where, and on what each passed stage rests."""
    if here is None:
        return "Где проект на маршруте, владелец укажет позже."
    before = stages[:here]
    at = stages[here]["title"]
    if basis == "files":
        text = f"По файлам проекта похоже, что проект на этапе «{at}»; владелец это не подтверждал."
    else:
        text = f"Проект сейчас на этапе «{at}»." if before else f"Проект в начале маршрута: этап «{at}»."
    groups = (("files", "По файлам пройдены"), ("owner_word", "Со слов владельца пройдены"),
              ("inferred", "Отмечены пройденными, потому что дальше по маршруту нашлась работа"))
    for key, words in groups:
        part = [s for s in before if said.get(s["id"]) == key]
        if part:
            text += f" {words}: {_titles(part)}."
    if before:
        text += " Это не приёмка: каждый этап принимается отдельно, по доказательствам."
    return text


def connect_existing(companion: Path, answers: Dict[str, Any], position: Optional[str] = None,
                     off: Iterable[str] = (), *, configure_kit: bool = False, take: Iterable[str] = (),
                     **page_args: Any) -> Dict[str, Any]:
    """"Agree": the owner's route, answers and mechanisms, and where the project is.

    The position is the owner's word, or - when the owner left it to the files or said nothing
    (``"auto"``) - the stage the files point to, marked so (``basis: files``). Each stage
    before it keeps what it rests on: its own files, the owner's word, or (``inferred``)
    only a later stage's files. Only the companion is written: ``route/``,
    ``studio/setup.json`` and the journal. Stages before the position are NOT accepted
    here: acceptance needs the owner's decision per stage (C.3).
    """
    companion = Path(companion).resolve()
    state, spec = _existing_page(companion, answers, position, off, **page_args)
    if spec is None:
        raise ValueError("Без направления маршрут не задать: отметьте, что вы делаете")
    setup_path = _checked_path(companion / SETUP, must_exist=False)
    _existing_setup_data(setup_path.read_bytes() if setup_path.exists() else None)
    name = state["project"] or companion.name
    route = set_route(companion, "owner", state["phrase"] or name, **spec)
    stages = route["stages"]
    where = state["position"]
    here = next((i for i, s in enumerate(stages) if s["id"] == where), None)
    before = stages[:here] if here is not None else []
    basis = state["position_basis"] if here is not None else None
    marks = {s["id"]: s.get("basis") for s in state["assembled"]["route"]}
    said = {s["id"]: marks.get(s["id"]) or "owner_word" for s in before}
    evidence: Dict[str, List[Dict[str, Any]]] = {}
    if here is not None:
        looks = stage_looks(companion, [s["id"] for s in stages[:here + 1]])
        for sid in [*said, where]:
            rows = _found_rows(looks.get(sid))
            if rows:
                evidence[sid] = rows
    text = _position_text(stages, here, basis, said)
    setup = _setup(
        state, mode="existing", components=[c["id"] for c in state["found"]], configure_kit=configure_kit, take=take,
        position={"stage": where if here is not None else None, LATER: here is None,
                  "before": [s["id"] for s in before], "basis": basis or "owner_word",
                  **({"said": said} if said else {}), **({"evidence": evidence} if evidence else {})})
    _update_existing_setup(companion, lambda previous: previous.update(setup))
    event = _record(companion, "owner", "route_position", None, text, plan=route["plan"],
                    stage=where if here is not None else None, before=[s["id"] for s in before],
                    basis=basis, said=said or None, evidence=evidence or None)
    return {"plan": route["plan"], "stages": len(stages), "position": where if here is not None else None,
            "basis": basis, "said": said, "before": [s["id"] for s in before], "accepted": route["accepted"],
            "event": event["id"]}


# ------------------------------------------------------- questions from agents
#
# An agent may PROPOSE a question; the owner answers it (or dismisses it) in the
# Studio like any other. The question lives in the companion's journal:
#   wizard_question            by agent:<name>, target <question id>, question = the Question as data
#   wizard_question_withdrawn  by agent:<name>, target <question id>  (the author takes it back)
#   wizard_question_dismissed  by owner,        target <question id>  (final: the id is not reopened)
# The agent never answers and never agrees a route: both stay with the owner.

AGENT_PREFIX = "agent_"
MAX_OPEN_PER_AGENT = 10
# What an agent may say in a question. The rest of the catalog's format (how the phrase is read, what the
# cards bring, stages of the route) stays with the catalog.
AGENT_QUESTION = {"id", "text", "why", "weight", "when", "options", "multi", "origin", "agent"}
AGENT_OPTION = {"id", "title", "note", "effects", "detected_by"}
AGENT_EFFECTS = {"tracks", "needs", "mechanisms", "tools"}
QUESTION_EVENT, WITHDRAWN_EVENT, DISMISSED_EVENT = "wizard_question", "wizard_question_withdrawn", "wizard_question_dismissed"


def _fold(events: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Journal -> question id -> {question, agent, status: open|withdrawn|dismissed, event}. The first author keeps an id."""
    out: Dict[str, Dict[str, Any]] = {}
    for e in events:
        qid, kind, by = e.get("target"), e.get("kind"), str(e.get("by", ""))
        if kind not in (QUESTION_EVENT, WITHDRAWN_EVENT, DISMISSED_EVENT) or not isinstance(qid, str):
            continue
        cur = out.get(qid)
        if kind == QUESTION_EVENT:
            if not by.startswith("agent:") or not isinstance(e.get("question"), dict):
                continue
            if cur and (cur["status"] == "dismissed" or cur["agent"] != by.removeprefix("agent:")):
                continue
            out[qid] = {"question": e["question"], "agent": by.removeprefix("agent:"), "status": "open", "event": e["id"]}
        elif cur and kind == WITHDRAWN_EVENT and by == f"agent:{cur['agent']}" and cur["status"] == "open":
            cur["status"] = "withdrawn"
        elif cur and kind == DISMISSED_EVENT and by == "owner" and cur["status"] != "dismissed":
            cur["status"] = "dismissed"
    return out


def agent_questions(companion: Path) -> Dict[str, Dict[str, Any]]:
    return _fold(read_events(Path(companion)))


def open_questions(companion: Path) -> List[Dict[str, Any]]:
    """The open questions of agents, in the shape ``step(..., extra=...)`` takes."""
    return [{**s["question"], "agent": s["agent"]} for s in agent_questions(companion).values()
            if s["status"] == "open"]


def _problems(exc: Exception) -> str:
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return str(exc)
    return "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'вопрос'}: {e['msg']}" for e in errors()[:5])


def validate_agent_question(agent: str, raw: Any, others: Iterable[Dict[str, Any]] = ()) -> Question:
    """Same format as a catalog question, and the same references must exist."""
    if not isinstance(raw, dict):
        raise ValueError("Вопрос должен быть объектом: id, text, options (не меньше двух) и необязательные why, weight, when")
    try:
        question = Question.model_validate({**raw, "origin": "agent", "agent": agent})
    except ValueError as exc:
        raise ValueError(f"Вопрос не принят: {_problems(exc)}") from exc
    said = {*(set(question.model_fields_set) - AGENT_QUESTION),
            *(key for o in question.options for key in o.model_fields_set - AGENT_OPTION),
            *(key for o in question.options for key in o.effects.model_fields_set - AGENT_EFFECTS)}
    if said:
        raise ValueError(f"Вопрос не принят: поля {sorted(said)} только для вопросов каталога")
    catalog = load_catalog()
    by_id = {q.id: q for q in catalog.questions}
    if question.id in by_id:
        raise ValueError(f"Вопрос не принят: id «{question.id}» занят вопросом каталога")
    if not question.id.startswith(AGENT_PREFIX):
        raise ValueError(f"Вопрос не принят: id вопроса агента начинается с «{AGENT_PREFIX}»")
    for o in others:  # a condition may rest on another open question of agents
        by_id.setdefault(o["id"], Question.model_validate({**o, "origin": "agent"}))
    for parent, options in question.when.items():
        if parent not in by_id or parent == question.id:
            raise ValueError(f"Вопрос не принят: условие ссылается на неизвестный вопрос «{parent}»")
        if not options or not set(options) <= {o.id for o in by_id[parent].options}:
            raise ValueError(f"Вопрос не принят: условие ссылается на неизвестные варианты вопроса «{parent}»")
    tracks = {t["id"] for t in ProductionTracks().list_tracks()}
    candidates = {c.get("id") for c in _starter()}
    for o in question.options:
        e = o.effects
        if o.detected_by:
            raise ValueError(f"Вопрос не принят: {o.id}: detected_by только для вопросов каталога")
        if set(e.tracks) - tracks:
            raise ValueError(f"Вопрос не принят: {o.id}: неизвестные направления {sorted(set(e.tracks) - tracks)}")
        if set(e.mechanisms) - set(catalog.mechanisms):
            raise ValueError(f"Вопрос не принят: {o.id}: неизвестные механизмы {sorted(set(e.mechanisms) - set(catalog.mechanisms))}")
        if set(e.tools) - candidates:
            raise ValueError(f"Вопрос не принят: {o.id}: неизвестные инструменты {sorted(set(e.tools) - candidates)}")
        if len(e.needs) > 10 or any(not n.strip() or len(n) > 120 for n in e.needs):
            raise ValueError(f"Вопрос не принят: {o.id}: потребностей не больше 10, каждая до 120 символов")
    return question


def propose_question(companion: Path, agent: str, raw: Any) -> Dict[str, Any]:
    """An agent offers the owner a question. Nothing is applied: only the owner's answer does that."""
    agent = _check_name("agent", agent)
    companion = Path(companion).resolve()
    others = [s["question"] for s in agent_questions(companion).values() if s["status"] == "open"]
    question = validate_agent_question(agent, raw, others)
    data = question.model_dump(exclude={"origin", "agent"}, exclude_defaults=True)

    def check(events: List[Dict[str, Any]]) -> None:
        state = _fold(events)
        cur = state.get(question.id)
        if cur and cur["status"] == "dismissed":
            raise ValueError(f"Владелец отклонил вопрос «{question.id}»: предложите другой, с новым id")
        if cur and cur["agent"] != agent:
            raise ValueError(f"id «{question.id}» уже занят вопросом агента {cur['agent']}")
        mine = [i for i, s in state.items() if s["agent"] == agent and s["status"] == "open" and i != question.id]
        if len(mine) >= MAX_OPEN_PER_AGENT:
            raise ValueError(f"Открытых вопросов уже {MAX_OPEN_PER_AGENT}: дождитесь ответа владельца или отзовите лишние")

    event = record_checked(companion, f"agent:{agent}", QUESTION_EVENT, question.id, question.text, check, question=data)
    return {"id": question.id, "event": event["id"]}


def withdraw_question(companion: Path, agent: str, question_id: str) -> Dict[str, Any]:
    """The author takes its own open question back."""
    agent = _check_name("agent", agent)

    def check(events: List[Dict[str, Any]]) -> None:
        cur = _fold(events).get(question_id)
        if not cur or cur["agent"] != agent:
            raise ValueError(f"У агента {agent} нет вопроса «{question_id}»")
        if cur["status"] != "open":
            raise ValueError(f"Вопрос «{question_id}» уже закрыт")

    event = record_checked(Path(companion).resolve(), f"agent:{agent}", WITHDRAWN_EVENT, question_id,
                           "Агент отозвал свой вопрос", check)
    return {"id": question_id, "event": event["id"]}


def dismiss_question(companion: Path, question_id: str) -> Dict[str, Any]:
    """The owner removes an agent's question without answering it."""
    def check(events: List[Dict[str, Any]]) -> None:
        cur = _fold(events).get(question_id)
        if not cur or cur["status"] != "open":
            raise ValueError(f"Открытого вопроса агента «{question_id}» нет")

    event = record_checked(Path(companion).resolve(), "owner", DISMISSED_EVENT, question_id,
                           "Владелец отклонил вопрос агента", check)
    return {"id": question_id, "event": event["id"]}


def agent_view(companion: Path) -> Dict[str, Any]:
    """What an agent may know about its project's wizard: the owner's saved answers, what was
    already asked (open, withdrawn, dismissed) and the catalog ids a ``when`` can rest on."""
    companion = Path(companion).resolve()
    mine = agent_questions(companion)
    catalog = load_catalog()
    last = saved(companion)
    state = step(last["answers"], phrase=last["phrase"],
                 extra=[{**s["question"], "agent": s["agent"]} for s in mine.values() if s["status"] == "open"])
    return {"answers": [{"id": t["id"], "text": t["text"], "answer": t["answer"], "later": t["later"]}
                        for t in state["trail"]],
            "open": [{"id": i, "agent": s["agent"], "text": s["question"].get("text")}
                     for i, s in mine.items() if s["status"] == "open"],
            "closed": [{"id": i, "agent": s["agent"], "status": s["status"], "text": s["question"].get("text")}
                       for i, s in mine.items() if s["status"] != "open"],
            "catalog": [{"id": q.id, "options": [o.id for o in q.options]} for q in catalog.questions],
            "mechanisms": sorted(catalog.mechanisms),
            "tracks": [t["id"] for t in ProductionTracks().list_tracks()]}
