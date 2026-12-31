"""Start-of-session brief for an agent joining an adopted project.

Scenario 2: a fresh agent understands the current
state without the owner explaining it again and without thousands of lines of
history. The brief is built from the companion (mapping, observe report) and a
fresh read-only pass over the product's canonical queue. It points to files
instead of copying them and is bounded in size.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from .observe import CHECKBOX, CHECKBOX_STATUS, HEADING, TABLE_SEP, _read_text

CURRENT_SECTION = re.compile(r"актуальн|текущ|сейчас|current|active|в работе|now", re.I)
HISTORY_SECTION = re.compile(r"истори|history|архив|archive|журнал|log\b", re.I)
BOLD_TITLE = re.compile(r"\*\*(.+?)\*\*")
# A key at the start of an item ("CALC-1 ...", "T12: ...", "POOL-0042 — ...") is the item's own id.
KEY_IN_TITLE = re.compile(r"^`?([A-Z][A-Z0-9_]*-\d+|[A-Z]\d+)`?(?=[\s:.,—–-])")
ACTIVE = ("in_progress", "blocked")
MAX_OPEN = 15
MAX_TEXT = 220
MAX_TOOLS = 20
# Hygiene thresholds: past them a queue stops working as a queue for people and agents.
HISTORY_LINES = 400
CURRENT_SHARE = 0.3
WIP_LIMIT = 10


def _item_id(path: str, title: str) -> str:
    norm = re.sub(r"\W+", " ", title.lower()).strip()
    return hashlib.sha1(f"{path}\n{norm}".encode("utf-8")).hexdigest()[:8]


MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")


def _short(text: str, limit: int = MAX_TEXT) -> str:
    text = MD_LINK.sub(r"\1", text)  # a link reads as its text; the file:line reference points to the source
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _content_hash(text: str) -> str:
    # Fingerprint source content, not the truncated/links-stripped display text.
    # Ignore trailing whitespace and blank lines, preserve meaningful indentation.
    normalized = "\n".join(line.rstrip() for line in text.splitlines()).strip("\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _sections(lines: List[str]) -> List[Dict[str, Any]]:
    """Split Markdown into heading sections with their level and line range."""
    marks = [(i, len(m.group(0)) - len(m.group(0).lstrip("#")), m.group(1))
             for i, line in enumerate(lines) for m in [HEADING.match(line)] if m]
    sections = []
    for n, (start, level, title) in enumerate(marks):
        end = next((s for s, lv, _ in marks[n + 1:] if lv <= level), len(lines))
        sections.append({"start": start, "end": end, "level": level, "title": title})
    return sections


NEW_BLOCK = re.compile(r"^\s*(?:[-*+]\s|\d+[.)]\s|\||>|#{1,6}\s|```|~~~|$)")


def _continued(lines: List[str], i: int) -> List[str]:
    """The item's sentence to its end: the lines under it up to a blank one or a step of its own."""
    out = []
    for line in lines[i + 1:i + 9]:
        if NEW_BLOCK.match(line):
            break
        out.append(line.strip())
    return out


def _checkbox_items(path: str, lines: List[str], done: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Open and active items, with closed items collected separately."""
    items, heading, in_fence = [], None, False
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        h = HEADING.match(line)
        if h:
            heading = h.group(1)
            continue
        m = CHECKBOX.match(line)
        if not m or line[:1].isspace():  # nested checkboxes are steps of their parent item
            continue
        status = CHECKBOX_STATUS.get(m.group(1), "other")
        if status not in ("open", "done") + ACTIVE:
            continue
        # The id comes from the first line alone, as it always did: the journal remembers tasks by it.
        first, more_lines = line[m.end():], _continued(lines, i)
        more = " ".join(more_lines)
        whole = f"{first} {more}".strip()
        bold = BOLD_TITLE.search(first)
        title = bold.group(1).rstrip(".") if bold else first
        key = KEY_IN_TITLE.match(title.strip())
        name = title.strip()[key.end():].lstrip(" `:.,—–-") or title if key else title
        ident = key.group(1) if key else _item_id(path, name)
        if not bold:  # the title may end on the next line
            wide = BOLD_TITLE.match(whole)
            name = wide.group(1).rstrip(".") if wide else (name + " " + more).strip()
            bold = wide
        rest = (whole[:bold.start()] + whole[bold.end():]).strip(" .—-") if bold else ""
        # What is written under the item belongs to it, up to the next unindented line (another item, a heading, prose).
        under = []
        for line_under in lines[i + 1 + len(more_lines):]:
            if line_under.strip() and not line_under[:1].isspace():
                break
            under.append(line_under)
        (done if status == "done" else items).append({
            "id": ident, "status": status,
            "title": _short(name, 140), "line": i + 1, "section": heading, "detail": _short(rest),
            "title_hash": _content_hash(name), "detail_hash": _content_hash("\n".join([rest, *under])),
        })
    return items


ID_COL = re.compile(r"^(id|№|#|ключ|код|key)$", re.I)
STATUS_COL = re.compile(r"статус|status|состояни|state", re.I)
TITLE_COL = re.compile(r"суть|задача|task|title|название|summary|описание|что|область|area", re.I)
DETAIL_COL = re.compile(r"осталось|следующ|next|remaining|подробн|details?|шаг", re.I)
SKIP_COL = re.compile(r"priority|приоритет|ссылк|link|owner|владел", re.I)
DONE_WORDS = re.compile(r"done|closed|готов|закрыт|merged|cancel|отмен|сделан", re.I)
WAIT_WORDS = re.compile(r"block|блок|owner|review|wait|hold|ждёт|ждет|ожида|gate", re.I)
ACTIVE_WORDS = re.compile(r"active|progress|partial|частичн|в работе|wip|verif|research|провер", re.I)


NOT_YET = re.compile(r"\bне\s+(?:до)?(?:сделан|готов|выполнен|закончен|законч|завершен|завершён|закрыт|решен|решён)|\bnot\s+(?:yet\s+)?(?:done|ready|finished|complete)|\bundone\b", re.I)


def _status_kind(raw: str) -> str:
    if DONE_WORDS.search(raw) and not NOT_YET.search(raw):
        return "done"
    if WAIT_WORDS.search(raw):
        return "blocked"
    if ACTIVE_WORDS.search(raw):
        return "in_progress"
    return "open"


def split_row(line: str) -> List[str]:
    """Cells of a table row; an escaped bar (``\\|``) is a character of its cell, not a border."""
    body = re.sub(r"^\||(?<!\\)\|$", "", line.strip())
    return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", body)]


# A first cell that carries the item itself: "**KN-03 · IN PROGRESS — устойчивость связи**".
INLINE_ITEM = re.compile(r"^\**`?(?P<key>[A-Z][A-Z0-9_]*-\d+|[A-Z]\d+)`?\s*"
                         r"(?:[·:|/]\s*(?P<status>[^—–*]+?)\s*)?[—–]\s*(?P<title>.+?)\**$")


def json_table_detail(header: list[str], cells: list[str], excluded: tuple) -> str:
    # Header names matter: changing a column from "notes" to "requirements"
    # may change how the same cell should be read.
    import json
    return json.dumps([(name, cells[n] if n < len(cells) else "")
                       for n, name in enumerate(header) if n not in excluded], ensure_ascii=False)


def _one_table(path: str, lines: List[str], i: int, end: int):
    """Open rows, closed rows and whether rows carry their own keys, for the table whose header is line ``i``."""
    header = split_row(lines[i])
    idx = range(len(header))
    id_col = next((n for n in idx if ID_COL.match(header[n].strip("`*"))), None)
    status_col = next((n for n in idx if STATUS_COL.search(header[n])), None)
    title_col = next((n for n in idx if TITLE_COL.search(header[n]) and n not in (id_col, status_col)), None)
    if title_col is None:
        title_col = next((n for n in idx if n not in (id_col, status_col) and not SKIP_COL.search(header[n])), 0)
    detail_col = next((n for n in idx if DETAIL_COL.search(header[n]) and n != title_col), None)
    if detail_col is None and len(header) - 1 not in (id_col, status_col, title_col):
        detail_col = len(header) - 1
    items, closed, keyed, j = [], [], False, i + 2
    while j < end and lines[j].strip().startswith("|"):
        cells = split_row(lines[j])
        get = lambda n: cells[n] if n is not None and n < len(cells) else ""
        inline = INLINE_ITEM.match(cells[0].strip()) if cells and id_col is None else None
        if inline:
            explicit, title = inline["key"], inline["title"]
            raw = (inline["status"] or (get(status_col) if status_col not in (None, 0) else "")).strip("`* ")
            has_status = bool(inline["status"]) or status_col not in (None, 0)
            detail = get(detail_col if detail_col not in (None, 0) else None)
        else:
            title = get(title_col)
            raw = get(status_col).strip("`* ")
            has_status = status_col is not None
            explicit = get(id_col).strip("`* ")
            key = None if explicit else KEY_IN_TITLE.match(title.strip("*` "))
            if key:  # "**T12 Сделать вход**" in the title column: the key is the id
                explicit = key.group(1)
                title = title.strip("*` ")[key.end():].lstrip(" `:.,—–-") or title
            detail = get(detail_col)
        if title:
            keyed = keyed or bool(explicit)
            kind = _status_kind(raw) if has_status else "open"
            (closed if kind == "done" else items).append({
                "id": explicit or _item_id(path, title), "status": kind, "raw_status": raw or None,
                "title": _short(title.strip("* "), 140), "line": j + 1, "section": None,
                "detail": _short(detail), "title_hash": _content_hash(title.strip("* ")),
                "detail_hash": _content_hash(json_table_detail(header, cells, (id_col, title_col, status_col, 0 if inline else None))),
            })
        j += 1
    return items, closed, keyed


def _table_items(path: str, lines: List[str], start: int, end: int,
                 done: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Rows of a table in the range, read by column headers.

    The first table whose rows carry task keys (an id column or "KEY · STATUS — title" in the first
    cell); without such a table, the first table. Explicit IDs become item ids; a status, when
    present, gives the status; otherwise every row is open and the queue is flagged for having no status.
    """
    first = None
    for i in range(start, end - 1):
        if not (lines[i].strip().startswith("|") and TABLE_SEP.match(lines[i + 1])):
            continue
        items, closed, keyed = _one_table(path, lines, i, end)
        if keyed:
            done.extend(closed)
            return items
        if first is None:
            first = (items, closed)
    if first is None:
        return []
    done.extend(first[1])
    return first[0]


FIELD = re.compile(r"^\s*[-*]\s+\**([^:*]{1,40}?)\**\s*:\s*(.+)$")
TITLE_FIELD = re.compile(r"^(outcome|goal|result|title|summary|цель|результат|итог|суть|задача|что)$", re.I)
STATUS_FIELD = re.compile(r"^(status|state|статус|состояние)$", re.I)
DONE_FIELD = re.compile(r"^(done when|acceptance|готово когда|критери[йи].*|приёмка|приемка)$", re.I)
KEYED_HEADING = re.compile(r"^`?([A-Z][A-Z0-9_]*(?:-[A-Z0-9]+)*-\d+)`?(?:\s*[·:.—–-]\s*(.*))?$")


def _heading_items(path: str, lines: List[str], done: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """A backlog of keyed headings ("### BG-P0-01") with a list of fields under each.

    The heading's key is the id; the title is the rest of the heading or the first goal-like field;
    a status field, when there is one, gives the status. The parent heading is the section."""
    items: List[Dict[str, Any]] = []
    sections = _sections(lines)
    for n, sec in enumerate(sections):
        m = KEYED_HEADING.match(sec["title"].strip())
        if not m:
            continue
        body_end = next((s["start"] for s in sections[n + 1:] if s["start"] > sec["start"]), sec["end"])
        fields = {}
        for line in lines[sec["start"] + 1:body_end]:
            f = FIELD.match(line)
            if f:
                fields.setdefault(f.group(1).strip(), f.group(2).strip())
        title = (m.group(2) or "").strip() or next((v for k, v in fields.items() if TITLE_FIELD.match(k)), "") \
            or next((l.strip(" -*") for l in lines[sec["start"] + 1:body_end] if l.strip()), m.group(1))
        raw = next((v for k, v in fields.items() if STATUS_FIELD.match(k)), "").strip("`* ")
        kind = _status_kind(raw) if raw else "open"
        parent = next((s["title"] for s in reversed(sections[:n]) if s["level"] < sec["level"]
                       and s["start"] < sec["start"] < s["end"]), None)
        detail = next((v for k, v in fields.items() if DONE_FIELD.match(k)), "")
        detail_lines = [line for line in lines[sec["start"] + 1:body_end]
                        if not ((match := FIELD.match(line)) and STATUS_FIELD.match(match.group(1).strip()))]
        (done if kind == "done" else items).append({
            "id": m.group(1), "status": kind, "raw_status": raw or None, "title": _short(title, 140),
            "line": sec["start"] + 1, "section": parent, "detail": _short(detail),
            "title_hash": _content_hash(title), "detail_hash": _content_hash("\n".join(detail_lines))})
    return items


def read_inside(root: Path, rel: str) -> Optional[str]:
    """Text of a file of the source; None if it is reached through a link or lies outside the root."""
    root = Path(root).resolve()
    parts = Path(rel).parts
    if not parts or Path(rel).is_absolute() or ".." in parts:
        return None
    try:
        for depth in range(1, len(parts) + 1):  # no link anywhere between the root and the file
            step = root.joinpath(*parts[:depth])
            if step.is_symlink() or getattr(step, "is_junction", lambda: False)():
                return None
        resolved = (root / rel).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    if root not in resolved.parents:
        return None
    return _read_text(resolved) or ""


def _unique_ids(items: List[Dict[str, Any]], rel: str) -> List[Dict[str, Any]]:
    """An id that names two items names neither: each falls back to a hash of its title,
    and of its line when even the title repeats."""
    counts = Counter(i["id"] for i in items)
    for item in items:
        if counts[item["id"]] > 1:
            item["id"] = _item_id(rel, item["title"])
    counts = Counter(i["id"] for i in items)
    for item in items:
        if counts[item["id"]] > 1:
            item["id"] = _item_id(rel, f"{item['title']}#{item['line']}")
    return items


def queue_items(product: Path, rel: str, *, include_closed: bool = False) -> Dict[str, Any]:
    text = read_inside(product, rel)
    if text is None:
        return {"path": rel, "lines": 0, "method": "unreadable", "current_section": None, "current_lines": None,
                "has_status": True, "items": [], "unreadable": True}
    lines = text.splitlines()
    sections = _sections(lines)
    current = next((s for s in sections if CURRENT_SECTION.search(s["title"])), None)
    if current:
        # A history subsection nested in the live section is not live.
        cut = next((s["start"] for s in sections if current["start"] < s["start"] < current["end"]
                    and HISTORY_SECTION.search(s["title"])), None)
        if cut is not None:
            current = {**current, "end": cut}
    # A table in the live section wins: checkboxes elsewhere in such a file are old queues.
    # The compact brief shows only a count of closed items. The timeline also needs their names.
    items, method, has_status, closed = [], "table in the current section", False, []
    if current:
        items = _table_items(rel, lines, current["start"], current["end"], closed)
        has_status = any(i.get("raw_status") for i in items)
    if not items and not closed:
        marked: List[Dict[str, Any]] = []
        items, method = _checkbox_items(rel, lines, marked), "checkboxes"
        if items or marked:
            closed = marked
    if not items and not current:
        rows: List[Dict[str, Any]] = []
        items, method = _table_items(rel, lines, 0, len(lines), rows), "table in the current section"
        has_status = any(i.get("raw_status") for i in items)
        if items or rows:
            closed = rows
    if not items and not closed:
        keyed: List[Dict[str, Any]] = []
        found = _heading_items(rel, lines, keyed)
        if found or keyed:
            items, closed, method = found, keyed, "keyed headings"
            has_status = any(i.get("raw_status") for i in found + keyed)
    if method == "checkboxes":
        has_status = True
    result = {"path": rel, "lines": len(lines), "method": method,
              "current_section": current["title"] if current else None,
              "current_lines": current["end"] - current["start"] if current else None,
              "has_status": has_status, "items": _unique_ids(items, rel), "done": len(closed)}
    if include_closed:
        live_ids = {item["id"] for item in items}
        for item in _unique_ids(closed, rel):
            if item["id"] in live_ids:
                item["id"] = _item_id(rel, f"{item['title']}#{item['line']}")
        result["closed"] = closed
    return result


def hygiene(queue: Optional[Dict[str, Any]], live_queues: int) -> List[Dict[str, str]]:
    """Order problems that make a project hard to continue; BuildBible proposes, the owner decides."""
    found: List[Dict[str, str]] = []
    if queue is None:
        return found
    items = queue["items"]
    current = queue.get("current_lines")
    if queue["lines"] > HISTORY_LINES and current is not None and current < queue["lines"] * CURRENT_SHARE:
        found.append({"code": "queue_mixed_with_history",
                      "finding": f"Очередь `{queue['path']}` смешана с историей: живой раздел — {current} строк из {queue['lines']}.",
                      "proposal": "Историю вынести в отдельный файл, в очереди оставить только живые пункты."})
    if not queue.get("has_status", True) and items:
        found.append({"code": "no_item_status",
                      "finding": f"У пунктов очереди `{queue['path']}` нет статуса: не видно, что в работе, что ждёт, что готово.",
                      "proposal": "Добавить статус каждому пункту: колонку в таблице или чекбоксы `[ ] [~] [!] [x]`."})
    wip = sum(1 for i in items if i["status"] == "in_progress")
    if wip > WIP_LIMIT:
        found.append({"code": "too_much_in_progress",
                      "finding": f"В работе одновременно {wip} пунктов.",
                      "proposal": "Пересмотреть: что реально делается сейчас, что отложено, что уже готово и не закрыто."})
    if live_queues > 2:
        found.append({"code": "many_live_queues",
                      "finding": f"Живых очередей {live_queues}: агенты не знают, куда смотреть.",
                      "proposal": "Одна каноническая очередь; остальное — план, дорожная карта или история."})
    return found


STAGE_MARK = {"in_work": "~", "submitted": "^", "open": ".", "waiting": "!", "accepted": "=",
              "cancelled": "!", "blocked": "!"}


BASES = ("owner_word", "files", "inferred")


def _route_position(events: List[Dict[str, Any]], plan: Optional[str]) -> Optional[Dict[str, Any]]:
    """Where the project is (wizard), for the CURRENT plan only.

    ``basis``: ``owner_word`` (the owner said or confirmed it) or ``files`` (the owner left it
    to the project's files and did not confirm). ``said``: for each stage before it, what its
    mark rests on: ``files`` (its own work is visible in the files), ``owner_word`` or
    ``inferred`` (no traces of its own; a later stage's work is visible). ``evidence``: what
    was found then, per stage. This is never an acceptance: stages before it stay open
    until each is accepted. A position recorded for an older plan is stale and is not shown.
    """
    found = [e for e in events if e.get("kind") == "route_position" and e.get("by") == "owner"]
    if not found or plan is None or found[-1].get("plan") != plan:
        return None
    last = found[-1]
    before = last.get("before") if isinstance(last.get("before"), list) else []
    # The owner may take back "passed by my word" for a stage; the position event itself stays.
    # Only withdrawals after this position count (a newer position restates the owner's word).
    from .route import stage_of  # here, not at the top: route imports changes, which imports this module
    after = events[events.index(last) + 1:]
    withdrawn = [stage_of(e.get("target")) for e in after
                 if e.get("kind") == "stage_said_withdrawn" and e.get("by") == "owner"]
    withdrawn = [w for w in dict.fromkeys(withdrawn) if w]
    kept = [s for s in before if isinstance(s, str) and s not in withdrawn]
    said = last.get("said") if isinstance(last.get("said"), dict) else {}
    evidence = last.get("evidence") if isinstance(last.get("evidence"), dict) else {}
    return {"stage": last.get("stage") if isinstance(last.get("stage"), str) else None,
            "before": kept,
            "withdrawn": [w for w in withdrawn if w in before], "text": last.get("text", ""),
            "at": last.get("at"), "event": last.get("id"),
            "basis": last.get("basis") if last.get("basis") in BASES else "owner_word",
            "said": {s: said.get(s) if said.get(s) in BASES else "owner_word" for s in kept},
            "evidence": {s: rows for s, rows in evidence.items() if isinstance(s, str) and isinstance(rows, list)}}


def _track_titles(companion: Path, track_ids: List[str]) -> Dict[str, str]:
    """Readable direction names from the bundled and the project's own catalog; ids as a fallback."""
    from ..tracks.service import ProductionTracks
    titles = {t: t for t in track_ids}
    rails = companion / "rails"
    if not track_ids or not rails.is_dir() or rails.is_symlink():
        return titles
    try:
        known = {t["id"]: t["title"] for t in ProductionTracks(catalog_dir=rails).list_tracks()}
    except ValueError:
        return titles  # a broken catalog does not hide the saved route
    return {t: known.get(t, t) for t in track_ids}


def route_view(companion: str | Path) -> Dict[str, Any]:
    """C.4: one view of the project's route for the Studio, MCP and the compact brief.

    Stages and their status come from ``route.route_state`` (the shared work journal).
    Added here: readable direction names, the owner's stated position and where each
    direction is now (``here``). Raises ``ValueError`` on a corrupt journal or plan.
    """
    from .changes import read_events
    from .route import route_state  # here, not at the top: route imports changes, which imports this module
    companion = Path(companion).resolve()
    state = route_state(companion)
    events = read_events(companion) if (companion / "events" / "events.jsonl").is_file() else []
    position = _route_position(events, state["plan"])
    said = (position or {}).get("stage")
    here = []
    effective = set(state.get("effective_accepted", state["accepted"]))
    for track in state["track_ids"]:
        stages = [s for s in state["stages"] if s["track_id"] == track]
        frontier = next((i for i, s in enumerate(stages) if s["id"] not in effective), None)
        if frontier is None:
            here.append({"track_id": track, "stage": None, "basis": "done"})
            continue
        # The owner's word moves "here" forward only; the work journal never moves back.
        stated = next((i for i, s in enumerate(stages) if s["id"] == said), None)
        if stated is not None and stated > frontier and stages[stated]["status"] != "accepted":
            here.append({"track_id": track, "stage": said, "basis": position["basis"]})
        else:
            here.append({"track_id": track, "stage": stages[frontier]["id"], "basis": "work"})
    titles = _track_titles(companion, state["track_ids"])
    from .route import said_stages  # lazy, as above
    view = {**state, "tracks": [{"id": t, "title": titles[t]} for t in state["track_ids"]],
            "position": position, "here": here}
    said = set(said_stages(view))
    marks = (position or {}).get("said") or {}
    from .wizard import stage_skills, stage_todo  # lazy: the wizard imports the route
    ids = [s["id"] for s in view["stages"]]
    todo, skills = stage_todo(companion, ids), stage_skills(companion, ids)
    for stage in view["stages"]:
        stage["todo"], stage["skills"] = todo[stage["id"]], skills[stage["id"]]
        stage["said"] = stage["id"] in said
        # On what "passed before BuildBible" rests, so the owner can see why the stage is marked.
        stage["said_basis"] = marks.get(stage["id"], "owner_word") if stage["said"] else None
        if not stage["said"] and (stage.get("verify") or {}).get("state") == "requested":
            stage["verify"] = None  # the request is moot: the owner took the word back or the stage has work
    acks = companion / "events" / "acks"
    view["agents"] = sorted(p.stem for p in acks.glob("*.json")) if acks.is_dir() else []
    return view


def route_focus(view: Dict[str, Any], following: int = 2) -> Dict[str, List[Dict[str, Any]]]:
    """Current stages (here, open, in work, submitted) and the next ``following`` not yet accepted."""
    stages = view.get("stages") or []
    here = {h["stage"] for h in view.get("here", []) if h.get("stage")}
    current = [s for s in stages if s["id"] in here or s["status"] in ("open", "in_work", "submitted")]
    taken = {s["id"] for s in current}
    rest = [s for s in stages if s["id"] not in taken and s["status"] != "accepted"
            and s["id"] not in ((view.get("position") or {}).get("before") or [])]
    return {"current": current, "next": rest[:following]}


def _route_summary(companion: Path) -> Dict[str, Any]:
    try:
        return route_view(companion)
    except ValueError as exc:
        return {"status": "error", "message": str(exc)}


def build_brief(companion: str | Path, *, include_closed: bool = False, raw_queue: bool = False) -> Dict[str, Any]:
    companion = Path(companion).resolve()
    project = json.loads((companion / ".buildbible" / "project.json").read_text(encoding="utf-8"))
    onboarding = companion / "onboarding"
    reports = {"product": json.loads((onboarding / "observe.json").read_text(encoding="utf-8"))}
    for extra in sorted(onboarding.glob("observe.*.json")):
        reports[extra.name[len("observe."):-len(".json")]] = json.loads(extra.read_text(encoding="utf-8"))
    mapping = json.loads((onboarding / "mapping.json").read_text(encoding="utf-8"))
    paths = {s["source_id"]: Path(s["uri_or_path"]) for s in project["sources"]}
    private = {s["source_id"] for s in project["sources"] if s.get("is_private")}
    multi = len(reports) > 1

    def where(sid: str, path: str) -> str:
        return f"{paths[sid]}/{path}".replace("\\", "/") if multi and sid != "product" else path

    canonical = mapping["queue"]["canonical"]
    queue_src = mapping["source_id"]
    queue: Optional[Dict[str, Any]] = queue_items(paths[queue_src], canonical, include_closed=True) if canonical else None
    if queue:
        queue["source_id"], queue["display_path"] = queue_src, where(queue_src, canonical)
    instructions, skills, ci, test_configs = [], set(), [], []
    for sid, rep in reports.items():
        # A nested project's instructions and skills are for that project, not for agents working here.
        instructions += [{"path": where(sid, i["path"]), "edit_via": i.get("source"), "private": sid in private}
                         for i in rep["agent_setup"]["instructions"] if not i.get("nested_in")]
        skills |= {s["name"] or s["path"] for s in rep["agent_setup"]["skills"] if not s.get("nested_in")}
        ci += [where(sid, c["path"]) for c in rep["pipeline"]["ci"]]
        test_configs += [where(sid, t) for t in rep["pipeline"]["test_configs"]]
    product_rep = reports["product"]
    from . import checks as approved_checks
    from .changes import read_events  # here, not at the top: changes imports this module
    from .kit_install import listed as connected_tools
    from .evidence_scope import describe as evidence_scope_description
    from .work import work_state
    work = {}
    journal_errors: List[int] = []
    journal = read_events(companion, journal_errors)
    from .queue_identity import queue_view
    presentation = queue_view(companion, queue, journal) if not journal_errors else queue
    open_ids = {row["id"] for row in (presentation or {}).get("items", [])}
    if not raw_queue:
        queue = presentation
    if queue is not None and not include_closed:
        queue = {k: v for k, v in queue.items() if k != "closed"}
    for task, w in (work_state(journal) if not journal_errors else {}).items():
        claim = w["claim"]
        if (claim["status"] not in ("free", "accepted") or claim["generation_required"] and claim["status"] == "free"
                or claim["status"] == "accepted" and task in open_ids):
            work[task] = {"by": w["agent"], "verdict": w["verdict"], "claim_status": claim["status"]}

    return {
        "schema": "buildbible.brief/1",
        "project": {"id": project["id"], "name": project["name"], "product": str(paths["product"]),
                    "git": product_rep["project"]["git"], "observed_at": product_rep["observed_at"],
                    "private_sources": [str(paths[sid]) for sid in reports if sid in private]},
        "mapping_status": mapping["status"],
        "queue": queue,
        "other_registers": [r for r in mapping["queue"]["registers"] if r["role"] != "canonical"],
        "questions": mapping["questions"],
        "decisions": mapping["decisions"],
        "instructions": instructions,
        "skills": sorted(skills),
        "checks": {"ci": ci, "test_configs": test_configs,
                   "approved": [{"id": c["id"], "argv": c["argv"], "cwd": c.get("cwd", "")}
                                for c in approved_checks.approved(companion)]},
        "owner_questions": [q["question"] for q in mapping["owner_questions"]],
        # Same order as owner_questions: the Studio answers some topics with its own controls (pipeline: checks).
        "owner_question_topics": [q.get("topic") for q in mapping["owner_questions"]],
        # A question the owner already decided with a control of the Studio (the task list) stays in its place.
        "owner_question_decided": [q.get("decided") for q in mapping["owner_questions"]],
        "hygiene": hygiene(queue, sum(1 for r in mapping["queue"]["registers"] if r["role"] not in ("history", "nested"))),
        "work": work,
        "work_available": not journal_errors,
        "journal_errors": journal_errors,
        "components": product_rep.get("components", []),  # absent in reports made before P.1
        "route": _route_summary(companion),
        "tools": connected_tools(companion),  # what the owner connected to the project (kit_install)
        "evidence_scope": evidence_scope_description(companion),
    }


def tool_words(tool: Dict[str, Any]) -> str:
    """One connected tool in a line: what it is and what the project takes it for."""
    return (f"{tool['tool']}" + (f" ({tool['kind']})" if tool["kind"] else "") + (f" — {', '.join(tool['for'])}" if tool["for"] else "")
            + (" [не отвечает]" if tool["ok"] is False else ""))


def _open_owner_questions(brief: Dict[str, Any]) -> List[str]:
    decided = brief.get("owner_question_decided") or []
    return [q for i, q in enumerate(brief["owner_questions"]) if not (i < len(decided) and decided[i])]


def render_brief(brief: Dict[str, Any]) -> str:
    p, q = brief["project"], brief["queue"]
    git = p["git"]
    lines = [f"# Вход в проект {p['name']}", "",
             f"Продукт: `{p['product']}` — только чтение через BuildBible."]
    lines.append("Внешний редактор (external editor): ББ читает продукт без изменений; правка допустима только по отдельному явному разрешению владельца в пределах задания.")
    if p.get("private_sources"):
        lines.append("Приватные источники (не публиковать, не отправлять во внешние сервисы): "
                     + ", ".join(f"`{x}`" for x in p["private_sources"]) + ".")
    if git.get("is_repository"):
        lines.append(f"Git на момент наблюдения: ветка `{git['branch']}`, коммит `{(git['head'] or '')[:12]}`.")
    if brief["mapping_status"] != "confirmed":
        lines.append("**Карта соответствия не подтверждена владельцем** — роли файлов ниже предварительные.")
    lines += ["", "## Правила", ""]
    for i in brief["instructions"]:
        edit = f" (сгенерирован; правится через `{i['edit_via']}`)" if i["edit_via"] else ""
        lines.append(f"- прочитай `{i['path']}`{edit}")
    if brief["skills"]:
        lines.append(f"- skills проекта: {', '.join(brief['skills'][:20])}")
    lines += [f"- инструмент проекта: {tool_words(t)}" for t in brief.get("tools", [])[:MAX_TOOLS]]
    lines += ["", "## Текущая работа", ""]
    if not q:
        lines.append("Каноническая очередь не определена — спроси владельца.")
    else:
        where = f", раздел «{q['current_section']}»" if q["current_section"] else ""
        shown = q.get("display_path", q["path"])
        lines.append(f"Очередь: `{shown}` ({q['lines']} строк{where}). Ниже — выжимка; подробности по номеру строки.")
        active = [i for i in q["items"] if i["status"] in ACTIVE]
        open_ = [i for i in q["items"] if i["status"] == "open"]
        for title, group in (("В работе и заблокировано", active), ("Открыто", open_[:MAX_OPEN])):
            if not group:
                continue
            lines += ["", f"### {title} ({len(group)})"]
            section = object()
            for i in group:
                if i["section"] != section and q["method"] == "checkboxes":
                    section = i["section"]
                    lines += ["", f"_{section or 'без раздела'}_", ""]
                elif section is not None and not isinstance(section, str) and q["method"] != "checkboxes":
                    section = None
                    lines.append("")
                mark = {"in_progress": "~", "blocked": "!", "open": " "}[i["status"]]
                rest = f" Осталось: {i['detail']}" if q["method"] != "checkboxes" and i["detail"] else ""
                if i.get("raw_status"):
                    rest = f" Состояние: {i['raw_status']}." + rest
                lines.append(f"- [{mark}] `{i['id']}` {i['title']} — `{q.get('display_path', q['path'])}:{i['line']}`.{rest}")
        if len(open_) > MAX_OPEN:
            lines.append(f"- … ещё {len(open_) - MAX_OPEN} открытых пунктов в файле")
    if brief["questions"] or brief["decisions"]:
        lines += ["", "## Вопросы и решения", ""]
        lines += [f"- вопросы: `{x}`" for x in brief["questions"]]
        lines += [f"- решения: `{x}`" for x in brief["decisions"]]
    others = [r for r in brief["other_registers"] if r["role"] not in ("history", "nested")]
    if others:
        lines += ["", "Не очередь (планы и неясное): " + ", ".join(f"`{r['path']}`" for r in others)]
    nested = [r for r in brief["other_registers"] if r["role"] == "nested"]
    if nested:
        lines += ["", "Очереди вложенных проектов, не этого — не брать из них задачи: "
                  + ", ".join(f"`{r['path']}`" for r in nested)]
    checks = brief["checks"]
    if checks["ci"] or checks["test_configs"]:
        lines += ["", "## Проверки", "", f"CI: {', '.join(checks['ci']) or 'нет'}; конфиги тестов: "
                  f"{', '.join(checks['test_configs']) or 'нет'}"]
    if checks.get("approved"):
        lines += ["", "Одобренные владельцем проверки для run_check:", ""]
        lines += [f"- `{c['id']}`: `{' '.join(c['argv'])}`" for c in checks["approved"]]
    scope = brief.get("evidence_scope") or {}
    if scope.get("status") == "configured":
        lines.append(f"Локальные доказательства без Git: владелец утвердил {len(scope['inputs'])} файлов, не весь проект.")
    if brief["hygiene"]:
        lines += ["", "## Порядок в проекте", "",
                  "Не создавай новых очередей и не дублируй пункты. Владельцу предложено:", ""]
        lines += [f"- {h['finding']} {h['proposal']}" for h in brief["hygiene"]]
    open_questions = _open_owner_questions(brief)
    if open_questions:
        lines += ["", "## Ждёт решения владельца", ""] + [f"- {x}" for x in open_questions]
    return "\n".join(lines) + "\n"


def verify_requests(route: Dict[str, Any]) -> List[str]:
    """Stage ids the owner asked an agent to verify against the files and nobody has answered yet."""
    return [s["id"] for s in route.get("stages") or []
            if s.get("said") and (s.get("verify") or {}).get("state") == "requested"]


def verification_reports(route: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Latest recorded file review per current stage, independent of automated checks.

    A confirmed review can be historical after a return/handoff; a negative
    review is not a result or an owner decision. Read existing journal values
    only, without rescanning files or running a check.
    """
    rows = []
    for stage in route.get("stages") or []:
        review = stage.get("verify") or {}
        verdict = review.get("state")
        if verdict not in ("confirmed", "missing", "contradicts"):
            continue
        work = stage.get("work") or {}
        result = work.get("result") or {}
        result_id = review.get("result_id")
        same_result = bool(result_id and result_id == result.get("id"))
        current = same_result and stage.get("status") in ("submitted", "accepted")
        decision = (work.get("decision") or {}).get("kind") if same_result else None
        rows.append({"stage": stage["id"], "verdict": verdict, "stage_status": stage["status"],
                     "result_id": result_id, "current_submission": current,
                     "awaiting_owner": current and stage["status"] == "submitted" and decision is None,
                     "owner_decision": decision, "at": review.get("at"),
                     "summary": _short(str(review.get("text") or ""), 240)})
    return rows


def _file_report_suffix(route: Dict[str, Any]) -> str:
    reports = verification_reports(route)
    if not reports:
        return ""
    marks = [r["stage"] + "=" + r["verdict"]
             + (" (awaiting owner)" if r["awaiting_owner"] else "") for r in reports[:5]]
    if len(reports) > 5:
        marks.append(f"+{len(reports)-5} more")
    return " | FILE_REPORTS " + "; ".join(marks) + " (recorded file review, not automated checks or acceptance)"


def route_line(route: Dict[str, Any]) -> str:
    """``ROUTE software,game: software:goal. game:vision~ software:requirements! …``.

    Marks after a stage: ``~`` in work, ``^`` submitted (the owner decides), ``.`` open,
    ``!`` waits for earlier stages, ``=`` accepted. Current stages, then the next two.
    """
    if route.get("status") == "error":
        return f"ROUTE unreadable: {_short(route.get('message', ''), 120)}"
    if not route.get("plan"):
        return "ROUTE none (only the owner sets it, in the Studio wizard)"
    head = "ROUTE " + ",".join(route["track_ids"]) + ":"
    if route.get("done"):
        return head + " done (terminal stages accepted)" + _file_report_suffix(route)
    focus = route_focus(route)
    parts = [s["id"] + STAGE_MARK.get(s["status"], "?") for s in focus["current"] + focus["next"]]
    accepted = sum(s["status"] == "accepted" for s in route["stages"])
    line = f"{head} {' '.join(parts)} | accepted {accepted}/{len(route['stages'])}"
    position = route.get("position")
    if position and position.get("stage"):
        word = "by the files, not confirmed by the owner" if position.get("basis") == "files" else "owner's word"
        line += f" | {word}: at {position['stage']}, not an acceptance"
    line += _file_report_suffix(route)
    ask = verify_requests(route)
    if ask:
        line += (f" | VERIFY {' '.join(ask)}: owner asks to check these against the files "
                 "(MCP said_stages_to_verify, then report_said_stage; read-only, you cannot accept)")
    return line


def render_compact(brief: Dict[str, Any]) -> str:
    """The same facts for an agent in as few tokens as possible: one fact per line, no prose.

    Legend: ``~`` in progress, ``!`` waiting or blocked, ``.`` open; ``@file:line``.
    The ``ROUTE`` line: see ``route_line``.
    """
    p, q = brief["project"], brief["queue"]
    out = [f"P {p['name']} | product {p['product']} | product observation: read-only",
           "ACCESS BuildBible reads the product without editing it. External edits require explicit owner authorization for the task and files; this brief grants none."]
    if p.get("private_sources"):
        out.append("PRIVATE " + " ".join(p["private_sources"]) + " (never publish or send out)")
    if brief["mapping_status"] != "confirmed":
        out.append("MAP proposed (mapping proposal, not write permission; not confirmed by owner). Confirm sources with owner if unclear; an explicit owner assignment is separate.")
    out += [f"RULES {i['path']}" + (f" <- edit {i['edit_via']}" if i["edit_via"] else "") for i in brief["instructions"]]
    # Components the conductor found; * marks a strong signal (P.1).
    if brief.get("components"):
        out.append("COMP " + " ".join(c["id"] + ("*" if c["strong"] else "") for c in brief["components"]))
    if brief.get("route"):
        out.append(route_line(brief["route"]))
    # What the owner connected to the project: prefer it to finding or installing something else.
    out += [f"TOOL {tool_words(t)}" for t in brief.get("tools", [])[:MAX_TOOLS]]
    scope = brief.get("evidence_scope") or {}
    if scope.get("status") == "configured":
        out.append(f"EVIDENCE SCOPE {scope['id']}: {len(scope['inputs'])} owner-approved non-Git inputs; not whole project. Paths: " + ", ".join(scope["inputs"][:12]))
    else:
        out.append("EVIDENCE SCOPE " + str(scope.get("status", "not_configured")) + "; non-Git checks are unbound unless owner configures exact files.")
    # run_check runs only these (owner-approved) ids.
    out += [f"RUN {c['id']} {' '.join(c['argv'])} (cwd: {c.get('cwd') or '.'})" for c in brief["checks"].get("approved", [])]
    if not brief["checks"].get("approved"):
        out.append("RUN none approved (run_check refuses; ask the owner to approve checks)")
    if q:
        base = q["path"].rsplit("/", 1)[-1]
        out.append(f"QUEUE {q.get('display_path', q['path'])}")
        mark = {"in_progress": "~", "blocked": "!", "open": "."}
        active = [i for i in q["items"] if i["status"] != "open"]
        open_ = [i for i in q["items"] if i["status"] == "open"]
        for i in sorted(active, key=lambda i: mark[i["status"]] != "~") + open_[:MAX_OPEN]:
            tail = f" | {_short(i['detail'], 80)}" if i["detail"] and q["method"] != "checkboxes" else ""
            raw = f" [{i['raw_status']}]" if i.get("raw_status") else ""
            conflict = " | identity conflict: ask owner" if i.get("identity_requires_owner") else ""
            prefix = "!" if conflict else mark[i["status"]]
            out.append(f"{prefix} {i['id']} {i['title']}{raw} @{base}:{i['line']}{tail}{conflict}")
        if len(open_) > MAX_OPEN:
            out.append(f". +{len(open_) - MAX_OPEN} more open in {base}")
    else:
        out.append("QUEUE none (ask owner)")
    # Work must not look free when the journal cannot be read in full.
    if not brief.get("work_available", True):
        out.append("WORK unavailable: damaged event journal; do not claim, resume or decide work.")
    else:
        out += [f"WORK {task} {w['by'] or '-'} {w['verdict']} [{w.get('claim_status', 'unknown')}]"
                for task, w in sorted(brief.get("work", {}).items())]
    out += [f"DEC {d}" for d in brief["decisions"]] + [f"QST {x}" for x in brief["questions"]]
    if brief["checks"]["ci"] or brief["checks"]["test_configs"]:
        out.append("CHECK " + " ".join(brief["checks"]["ci"] + brief["checks"]["test_configs"]))
    out += [f"ORDER {h['code']}" for h in brief["hygiene"]]
    if _open_owner_questions(brief):
        out.append(f"OWNER {len(_open_owner_questions(brief))} open questions; do not decide for the owner")
    return "\n".join(out) + "\n"
