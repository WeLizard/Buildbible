"""Items of a connected project's own registers: questions, decisions, ideas.

``observe`` only finds register FILES. This module reads them, read-only, into
items the Studio lists. What a heading, a status line or a status word looks like
is data (``catalog/registers.json``); nothing here knows a product or a project.

* The product is never written. The owner's answer to a project question goes to
  the companion journal (event kind ``question_answer``), never into the file.
* Paths come from the observe report of the companion and are checked against the
  source root (inside the root, no links) before anything is opened.
* A register whose markup is not recognised yields no items; its file is still
  listed as a source, so the owner can be asked how it marks open and closed.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..storage.safe_io import is_inside
from . import changes as ch
from .brief import split_row
from .observe import _archived, _inside_scan_root, _work_registers, _walk

CATALOG = Path(__file__).resolve().parents[3] / "catalog" / "registers.json"
ANSWER_KIND = "question_answer"
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
CHECKBOX = re.compile(r"^(\s*)(?:[-*+]|\d+\.)\s+\[([ xX~!\-/?])\]\s+(.*)$")
FENCE = ("```", "~~~")
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}")
EMPHASIS = re.compile(r"[*_`]+")
LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
SEPARATORS = " \t-–—:.·|"
_cache: Dict[Tuple[str, int, int, str], List[Dict[str, Any]]] = {}
_ideas_cache: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}


# ---------------------------------------------------------------- the catalog

@lru_cache(maxsize=1)
def _catalog() -> Dict[str, Any]:
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    flags = re.IGNORECASE
    data["_item_heading"] = {k: re.compile(v, flags) for k, v in data["item_heading"].items()}
    data["_item_key"] = re.compile(data["item_key"], flags)
    data["_placeholder"] = re.compile(data["placeholder_title"])
    for name in ("status_line", "answer_line", "date_line", "author_line"):
        data["_" + name] = re.compile(data[name], flags)
    data["_empty_anchor_line"] = re.compile(data["empty_anchor_line"], flags)
    data["_dates"] = [(re.compile(f["match"]), f["order"]) for f in data["date_formats"]]
    data["_words"] = [(r["status"], r.get("kinds"), re.compile(r"(?<!\w)(?:" + r["match"] + ")", flags))
                      for r in data["status_words"]]
    data["_sections"] = [(r["status"], re.compile(r"(?<!\w)(?:" + r["match"] + ")", flags))
                         for r in data["section_status"]]
    table = data["table"]
    data["_table"] = {"status": re.compile(table["status_column"], flags), "title": re.compile(table["title_columns"], flags),
                      "id": re.compile(table["id_columns"], flags)}
    return data


def topic_titles() -> Dict[str, str]:
    """What the topics of questions are called on the screen, in the order of the screen."""
    return _catalog()["topics"]["titles"]


def _limit(name: str) -> int:
    return int(_catalog()["limits"][name])


# ----------------------------------------------------------------- small tools

def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", EMPHASIS.sub("", LINK.sub(r"\1", text))).strip()


def _clip(text: str, size: int) -> str:
    return text if len(text) <= size else text[: size - 1].rstrip() + "…"


def _slug(text: str) -> str:
    return re.sub(r"[^\w]+", "-", text.lower(), flags=re.UNICODE).strip("-")[:60] or "item"


def _iso_date(text: str) -> Optional[str]:
    cat = _catalog()
    for pattern, order in cat["_dates"]:
        m = pattern.search(text)
        if m:
            y, mo, d = (m.group(i + 1) for i in order)
            if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31:
                return f"{y}-{mo}-{d}"
    return None


def normalize_status(raw: str, kind: str) -> str:
    """Raw status text to the closed vocabulary; ``other`` when no rule knows it."""
    cat = _catalog()
    text = _plain(raw).lower()
    best: Optional[Tuple[int, int, str]] = None
    for index, (status, kinds, pattern) in enumerate(cat["_words"]):
        if kinds and kind not in kinds:
            continue
        m = pattern.search(text)
        if m and (best is None or (m.start(), index) < best[:2]):
            best = (m.start(), index, status)
    return best[2] if best else "other"


def _section_status(heading: Optional[str]) -> Optional[str]:
    if not heading:
        return None
    text = _plain(heading).lower()
    for status, pattern in _catalog()["_sections"]:
        if pattern.search(text):
            return status
    return None


def _mask_fences(lines: List[str]) -> List[bool]:
    inside, out = False, []
    for line in lines:
        if line.lstrip().startswith(FENCE):
            inside = not inside
            out.append(True)
            continue
        out.append(inside)
    return out


def _item(source: str, kind: str, title: str, anchor: str, **fields: Any) -> Dict[str, Any]:
    status_text = _clip(fields.pop("status_text", "") or "", _limit("max_status_text_chars"))
    status = fields.pop("status", None) or (normalize_status(status_text, kind) if status_text
                                            else _catalog()["default_status"][kind])
    text = fields.pop("text", "") or ""
    if kind != "questions":
        title = _clip(title, _limit("max_title_chars"))
        text = _clip(text, _limit("max_text_chars"))
    return {"id": f"{source}#{anchor}", "title": title, "status": status,
            "status_text": status_text, "date": fields.pop("date", None), "author": fields.pop("author", None),
            "text": text, "source": source,
            "line": fields.pop("line", None), "answer": fields.pop("answer", None), "_key": fields.pop("key", None),
            "_rank": fields.pop("rank", 1)}


def _unique(items: List[Dict[str, Any]]) -> None:
    """Anchors are stable within a file: the same title twice gets -2, -3 by order."""
    seen: Dict[str, int] = {}
    for item in items:
        base = item["id"]
        seen[base] = seen.get(base, 0) + 1
        if seen[base] > 1:
            item["id"] = f"{base}-{seen[base]}"


# -------------------------------------------------------------------- markdown

def _split_heading(raw: str) -> Tuple[Optional[str], Optional[str], str]:
    """'KEY-1 — 2026-01-02 — Title' -> (key, date, title)."""
    cat = _catalog()
    text = _plain(raw)
    key = None
    m = cat["_item_key"].match(text)
    if m:
        key = re.sub(r"\s+", "-", m.group(1).upper())
        text = text[m.end():].lstrip(SEPARATORS)
    date = _iso_date(text)
    if date:
        for pattern, _ in cat["_dates"]:
            found = pattern.search(text)
            if found:
                text = (text[: found.start()] + " " + text[found.end():]).strip(SEPARATORS + " ")
                break
    return key, date, text.strip(SEPARATORS + " ") or (key or "")


def _body_meta(kind: str, body: List[str]) -> Dict[str, Any]:
    cat = _catalog()
    meta: Dict[str, Any] = {"text_lines": []}
    seen = 0
    for number, line in enumerate(body):
        stripped = line.strip()
        if not stripped:
            continue
        if kind == "questions" and cat["_empty_anchor_line"].fullmatch(stripped):
            continue
        seen += 1
        scan = seen <= int(cat["meta_scan_lines"])
        taken = False
        if scan:
            for field, pattern in (("status", "_status_line"), ("date", "_date_line"), ("author", "_author_line")):
                m = cat[pattern].match(stripped)
                if m and field not in meta:
                    meta[field] = _plain(m.group(1))
                    taken = True
                    break
        if not taken and number < int(cat["answer_scan_lines"]):
            m = cat["_answer_line"].match(stripped)
            if m and "answer" not in meta:
                meta["answer"] = _plain(m.group(1))
                taken = True
        if not taken and not stripped.startswith("|") and not TABLE_SEP.match(stripped):
            meta["text_lines"].append(_plain(stripped.lstrip("#>-* ")))
    return meta


def _from_headings(lines: List[str], masked: List[bool], rel: str, kind: str) -> List[Dict[str, Any]]:
    cat = _catalog()
    heads: List[Tuple[int, int, str]] = []
    for i, line in enumerate(lines):
        if masked[i]:
            continue
        m = HEADING.match(line)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    marked = [h for h in heads if cat["_item_heading"][kind].search(_plain(h[2]))]
    if not marked:
        # No numbered headings: headings that carry their own status line are the items,
        # but a single status line is far more likely to describe the document itself.
        owned = []
        for n, (i, level, text) in enumerate(heads):
            end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
            probe = [l.strip() for l, mk in zip(lines[i + 1:end], masked[i + 1:end]) if l.strip() and not mk]
            if any(cat["_status_line"].match(l) for l in probe[: int(cat["meta_scan_lines"])]):
                owned.append((i, level, text))
        marked = owned if len(owned) >= 2 else []
    chosen = {h[0] for h in marked}
    items: List[Dict[str, Any]] = []
    for i, level, text in marked:
        key, date, title = _split_heading(text)
        if cat["_placeholder"].search(text) or not title:
            continue
        end = len(lines)
        for j, lvl, _ in heads:
            if j > i and (lvl <= level or j in chosen):
                end = j
                break
        body = [l for l, mk in zip(lines[i + 1:end], masked[i + 1:end]) if not mk]
        meta = _body_meta(kind, body)
        status_text = meta.get("status", "")
        status = None
        if not status_text:
            parent = next((t for j, lvl, t in reversed(heads) if j < i and lvl < level and j not in chosen), None)
            status = _section_status(parent)
        answer = {"text": meta["answer"], "at": ""} if meta.get("answer") else None
        items.append(_item(rel, kind, title, key or _slug(title), status_text=status_text, status=status,
                           date=_iso_date(meta["date"]) if meta.get("date") else date, author=meta.get("author"),
                           text=" ".join(meta["text_lines"]), line=i + 1, answer=answer, key=key, rank=2))
    return items


def _from_checkboxes(lines: List[str], masked: List[bool], rel: str, kind: str) -> List[Dict[str, Any]]:
    cat = _catalog()
    mapping = cat["decision_checkbox_status"] if kind == "decisions" else cat["checkbox_status"]
    items: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None
    for i, line in enumerate(lines):
        if masked[i]:
            continue
        m = CHECKBOX.match(line)
        if m:
            text = _plain(m.group(3))
            key, date, title = _split_heading(text)
            current = _item(rel, kind, title or text, key or _slug(title or text), date=date, line=i + 1,
                            status=mapping.get(m.group(2), "other"), status_text=m.group(2).strip() or "[ ]",
                            key=key, rank=1)
            current["_more"] = []
            items.append(current)
        elif current is not None and line.strip() and line.startswith((" ", "\t")):
            continuation = line.strip()
            if kind == "questions" and cat["_empty_anchor_line"].fullmatch(continuation):
                continue
            current["_more"].append(_plain(continuation.lstrip("-*+ ")))
        elif current is not None and not line.strip():
            continue
        else:
            current = None
    for item in items:
        more = item.pop("_more", [])
        if more:
            text = " ".join(more)
            item["text"] = text if kind == "questions" else _clip(text, _limit("max_text_chars"))
    return items


def _from_tables(lines: List[str], masked: List[bool], rel: str, kind: str) -> List[Dict[str, Any]]:
    cat = _catalog()
    table = cat["_table"]
    out: List[Dict[str, Any]] = []
    section: Optional[str] = None
    i = 0
    while i < len(lines):
        if masked[i]:
            i += 1
            continue
        h = HEADING.match(lines[i])
        if h:
            section = h.group(2)
        if lines[i].strip().startswith("|") and i + 1 < len(lines) and TABLE_SEP.match(lines[i + 1]):
            header = [_plain(c).lower() for c in split_row(lines[i])]
            status_col = next((n for n, c in enumerate(header) if table["status"].search(c)), None)
            from_section = _section_status(section)
            if status_col is None and from_section is None:
                i += 2
                continue
            id_col = next((n for n, c in enumerate(header) if table["id"].match(c)), None)
            j = i + 2
            rows: List[Tuple[int, List[str]]] = []
            while j < len(lines) and lines[j].strip().startswith("|"):
                rows.append((j, [_plain(c) for c in split_row(lines[j])]))
                j += 1
            if id_col is None and rows and cat["_item_key"].match(rows[0][1][0] if rows[0][1] else ""):
                id_col = 0
            title_col = next((n for n, c in enumerate(header) if n != id_col and n != status_col and table["title"].search(c)), None)
            if title_col is None:
                title_col = next((n for n in range(len(header)) if n not in (id_col, status_col)), 0)
            for number, cells in rows:
                if len(cells) <= max(title_col, status_col or 0):
                    continue
                key = None
                if id_col is not None and id_col < len(cells):
                    m = cat["_item_key"].match(cells[id_col])
                    key = re.sub(r"\s+", "-", m.group(1).upper()) if m else (cells[id_col] or None)
                title = cells[title_col]
                if not title:
                    continue
                status_text = cells[status_col] if status_col is not None else ""
                out.append(_item(rel, kind, title, key or _slug(title), status_text=status_text,
                                 status=None if status_text else from_section, line=number + 1,
                                 key=key if key and cat["_item_key"].match(key) else None, rank=0))
            i = j
        else:
            i += 1
    return out


def parse_markdown(text: str, rel: str, kind: str, headings_only: bool = False) -> List[Dict[str, Any]]:
    """Items by headings, else checkbox lines, else table rows. ``headings_only`` is for files
    inside an item-per-file directory, where tables and checkboxes are ordinary document content."""
    lines = text.splitlines()
    masked = _mask_fences(lines)
    for finder in ((_from_headings,) if headings_only else (_from_headings, _from_checkboxes, _from_tables)):
        items = finder(lines, masked, rel, kind)
        if items:
            _unique(items)
            return items
    return []


# ------------------------------------------------------------------------ JSON

def _field(record: Dict[str, Any], names: List[str]) -> Any:
    """The first filled field; ``a.b`` looks into a nested record."""
    for name in names:
        value: Any = record
        for part in name.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if value not in (None, ""):
            return value
    return None


def _said(value: Any, size: int) -> str:
    return _clip(_plain(str(value)), size) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def _pictures(value: Any, names: List[str]) -> List[Dict[str, str]]:
    """Pictures as the record names them: paths inside the source, checked when they are asked for."""
    out = []
    for one in value if isinstance(value, list) else [value]:
        path = _field(one, names) if isinstance(one, dict) else one
        if isinstance(path, str) and path.strip() and len(path) <= 1000 and not re.match(r"^[a-z][a-z0-9+.-]*:", path, re.I):
            out.append({"path": path.strip().replace("\\", "/")})
    return out[:_limit("max_pictures")]


def _asking(row: Dict[str, Any], fields: Dict[str, List[str]]) -> Dict[str, Any]:
    """What helps to answer a question: the ways to choose from, the advice, why it is asked, pictures, what became of
    the answer. Only what the record says; the names of its fields are data of the catalog."""
    out: Dict[str, Any] = {}
    raw = _field(row, fields["options"])
    options = []
    for one in raw if isinstance(raw, list) else []:
        text = _said(_field(one, fields["option_text"]) if isinstance(one, dict) else one, _limit("max_option_chars"))
        if text and text not in [o["text"] for o in options]:
            picture = _pictures(_field(one, fields["option_image"]), fields["image_path"]) if isinstance(one, dict) else []
            options.append({"text": text, **({"image": picture[0]} if picture else {})})
    if options:
        out["options"] = options[:_limit("max_options")]
        best = _field(row, fields["recommended"])
        at = best if isinstance(best, int) and not isinstance(best, bool) else next(
            (n for n, o in enumerate(out["options"]) if o["text"] == _said(best, _limit("max_option_chars"))), None)
        if at is not None and 0 <= at < len(out["options"]):
            out["recommended"] = at
    for name in ("recommendation", "why", "blocks", "topic"):
        text = _said(_field(row, fields[name]), _limit("max_topic_chars" if name == "topic" else "max_why_chars"))
        if text:
            out[name] = text
    pictures = _pictures(_field(row, fields["images"]) or [], fields["image_path"])
    if pictures:
        out["images"] = pictures
    done = _field(row, fields["applied"])
    text = _said(_field(done, fields["applied_text"]) if isinstance(done, dict) else done, _limit("max_why_chars") * 4)
    if text:
        files = _field(done, fields["applied_files"]) if isinstance(done, dict) else None
        out["applied"] = {"text": text, "at": _said(_field(done, fields["date"]), 40) if isinstance(done, dict) else "",
                          "files": [f for f in files if isinstance(f, str)][:20] if isinstance(files, list) else []}
    return out


def parse_json(text: str, rel: str, kind: str) -> List[Dict[str, Any]]:
    cat = _catalog()
    store = cat["json_store"]
    try:
        data = json.loads(text)
    except (ValueError, UnicodeError):
        return []
    rows: List[Any] = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        for name in store["list_keys"]:
            if isinstance(data.get(name), list):
                rows = data[name]
                break
    fields = store["fields"]
    items: List[Dict[str, Any]] = []
    for n, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        ident = _field(row, fields["id"])
        title = _field(row, fields["title"])
        if title is None and ident is None:
            continue
        answer = _field(row, fields["answer"])
        if isinstance(answer, dict):
            answer = {"text": str(answer.get("text") or ""), "at": str(answer.get("at") or "")}
            answer = answer if answer["text"] else None
        elif answer:
            answer = {"text": str(answer), "at": ""}
        else:
            answer = None
        status_text = str(_field(row, fields["status"]) or "")
        date = _field(row, fields["date"])
        author = _field(row, fields["author"])
        items.append(_item(rel, kind, _plain(str(title if title is not None else ident)),
                           str(ident) if ident is not None else f"i{n + 1}",
                           status_text=status_text, date=_iso_date(str(date)) if date else None,
                           author=str(author) if author else None,
                           text=_plain(str(_field(row, fields["text"]) or "")), answer=answer, rank=2))
        if kind == "questions":
            items[-1].update(_asking(row, fields))
            if row.get("kind") in ("issue", "comment"):
                items[-1]["record_kind"] = row["kind"]
    _unique(items)
    return items


# ---------------------------------------------------------------- reading files

def _read(path: Path) -> Optional[str]:
    try:
        if path.stat().st_size > _limit("max_file_bytes"):
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _parse_file(path: Path, rel: str, kind: str, headings_only: bool = False) -> List[Dict[str, Any]]:
    try:
        st = path.stat()
    except OSError:
        return []
    key = (str(path), st.st_mtime_ns, st.st_size, kind + ("/h" if headings_only else ""))
    if key in _cache:
        return [dict(i) for i in _cache[key]]
    text = _read(path)
    if text is None:
        items: List[Dict[str, Any]] = []
    elif path.suffix.lower() == ".json":
        items = parse_json(text, rel, kind)
    else:
        items = parse_markdown(text, rel, kind, headings_only)
    if len(_cache) > 128:
        _cache.clear()
    _cache[key] = items
    return [dict(i) for i in items]


def _parse_directory(root: Path, directory: Path, kind: str) -> List[Dict[str, Any]]:
    """One file per item, or a file that itself lists items (an inbox next to dated notes)."""
    items: List[Dict[str, Any]] = []
    try:
        files = sorted(f for f in directory.iterdir() if f.suffix.lower() == ".md" and f.is_file())
    except OSError:
        return []
    for f in files[: _limit("max_directory_files")]:
        if f.stem.lower() in {"readme", "index"} or re.search(r"template|шаблон", f.name, re.I):
            continue
        if not _inside_scan_root(root, f):
            continue
        rel = f.relative_to(root).as_posix()
        found = _parse_file(f, rel, kind, headings_only=True)
        if found:
            items += found
            continue
        text = _read(f) or ""
        lines = text.splitlines()
        masked = _mask_fences(lines)
        first = next((HEADING.match(l) for l, mk in zip(lines, masked) if not mk and HEADING.match(l)), None)
        meta = _body_meta(kind, [l for l, mk in zip(lines, masked) if not mk][1:])
        title = _plain(first.group(2)) if first else f.stem
        status_text = meta.get("status", "")
        items.append(_item(rel, kind, title, f.stem, status_text=status_text,
                           date=_iso_date(meta["date"]) if meta.get("date") else _iso_date(f.stem),
                           author=meta.get("author"), text=" ".join(meta["text_lines"]), line=1, rank=2))
    _unique(items)
    return items


# -------------------------------------------------------------- the whole view

def _sources(companion: Path) -> List[Dict[str, Any]]:
    """Canonical, non-archived registers per kind, with the source root they live in."""
    onboarding = companion / "onboarding"
    project = ch._read_json(companion / ".buildbible" / "project.json", {})
    paths = {s["source_id"]: s["uri_or_path"] for s in project.get("sources", []) if s.get("uri_or_path")}
    reports: Dict[str, Tuple[Path, Dict[str, Any]]] = {}
    if (onboarding / "observe.json").is_file():
        reports["product"] = (onboarding / "observe.json", ch._read_json(onboarding / "observe.json", {}))
    for extra in sorted(onboarding.glob("observe.*.json")):
        reports[extra.name[len("observe."):-len(".json")]] = (extra, ch._read_json(extra, {}))
    out: List[Dict[str, Any]] = []
    for sid, (report_file, report) in reports.items():
        if sid not in paths:
            continue
        root = Path(paths[sid])
        registers = report.get("registers") or {}
        for kind in _catalog()["kinds"]:
            entries = registers.get(kind)
            if entries is None and kind == "ideas":
                entries = _discover_ideas(root, report_file)  # a report made before ideas were looked for
            for entry in entries or []:
                if entry.get("nested_in"):
                    continue  # a nested project's register belongs to that project
                if not entry.get("archived") and not _archived(entry["path"] + "/x" if entry.get("layout") == "directory" else entry["path"]):
                    out.append({"kind": kind, "sid": sid, "root": root, "path": entry["path"], "layout": entry.get("layout", "file")})
    return out


def _discover_ideas(root: Path, report_file: Path) -> List[Dict[str, Any]]:
    try:
        stamp = report_file.stat().st_mtime_ns
    except OSError:
        return []
    key = (str(root), stamp)
    if key not in _ideas_cache:
        # One entry per project: switching between projects must not walk them again.
        for old in [k for k in _ideas_cache if k[0] == key[0]]:
            del _ideas_cache[old]
        try:
            _ideas_cache[key] = _work_registers(_walk(root.resolve())).get("ideas", [])
        except OSError:
            _ideas_cache[key] = []
    return _ideas_cache[key]


def _resolve(root: Path, rel: str) -> Optional[Path]:
    """The register path inside the source root, or None (escape, link, missing)."""
    if not rel or rel.startswith(("/", "\\")) or ".." in re.split(r"[\\/]", rel):
        return None
    try:
        base = root.resolve(strict=True)
        target = (base / rel).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    if not is_inside(target, base) or not _inside_scan_root(base, target):
        return None
    return target


def _answers(events: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    latest: Dict[str, Dict[str, Any]] = {}
    void = ch.taken_back(events)
    for event in events:
        if event.get("kind") == ANSWER_KIND and isinstance(event.get("target"), str) and event["target"] and event["id"] not in void:
            latest[event["target"]] = answer_of(event)
    return latest


def answer_of(event: Dict[str, Any]) -> Dict[str, Any]:
    """An answer of the owner as the screens show it; ``pick`` says which of the offered ways it was."""
    return {"text": event.get("text", ""), "at": event.get("at", ""), "id": event["id"],
            **({"pick": event["pick"]} if isinstance(event.get("pick"), dict) else {})}


def put_off(events: List[Dict[str, Any]]) -> Dict[str, Dict[str, str]]:
    """Questions the owner said «not now» to: id → the reason, when he gave one."""
    void = ch.taken_back(events)
    return {e["target"]: {"text": e.get("text", ""), "at": e.get("at", ""), "id": e["id"]} for e in events
            if e.get("kind") == "question_later" and e.get("by") == "owner" and e.get("target") and e["id"] not in void}


def dropped(answer: Optional[Dict[str, Any]]) -> bool:
    """The owner closed the question as no longer needed: an answer that changes nothing."""
    return bool(answer) and (answer.get("pick") or {}).get("how") == "drop"


OWN_KINDS = {"decision_new": "decisions", "idea_new": "ideas"}


def same_title(title: str) -> str:
    """Two titles with one value are the same record: only letters and digits count, but all of them."""
    return re.sub(r"[^\w]+", " ", title.lower(), flags=re.UNICODE).strip()


def own_records(events: List[Dict[str, Any]], kind: str) -> List[Dict[str, Any]]:
    """Decisions or ideas the owner wrote in the Studio and did not take away, newest first, in his latest words. They
    live in the journal until an agent (or he) puts them into the project's own file."""
    gone = {e["target"] for e in events if e.get("kind") == "own_removed" and e.get("target")}
    text = {e["target"]: e["text"] for e in events if e.get("kind") == "own_text" and e.get("target")}
    out = []
    for e in reversed(events):
        if OWN_KINDS.get(e.get("kind") or "") != kind or not e.get("target") or e["target"] in gone:
            continue
        words = text.get(e["target"], e.get("text", ""))
        title, _, rest = words.strip().partition("\n")
        out.append({"id": e["target"], "title": _clip(title.strip(" #*"), _limit("max_title_chars")), "text": rest.strip(), "full": words,
                    "status": "accepted" if kind == "decisions" else "raw", "status_text": "", "date": e.get("at"), "author": None,
                    "source": None, "line": None, "answer": None, "own": True, "_key": None, "_rank": 3})
    return out


def idea_states(events: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """What the owner said to do with an idea: item id → the latest word."""
    out: Dict[str, Dict[str, Any]] = {}
    for e in events:
        if e.get("kind") == "idea_state" and e.get("target"):
            out[e["target"]] = {"state": e.get("state"), "text": e.get("text", ""), "at": e.get("at", ""), "task": e.get("task")}
    return {k: v for k, v in out.items() if v["state"] != "new"}


def _dedupe(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The same decision in a log and in a generated index is listed once, from the fuller source."""
    best: Dict[str, int] = {}
    for n, item in enumerate(items):
        key = item.get("_key")
        if key:
            if key not in best or item["_rank"] > items[best[key]]["_rank"]:
                best[key] = n
    return [i for n, i in enumerate(items) if not i.get("_key") or best[i["_key"]] == n]


def _question_bucket(item: Dict[str, Any], settings: Dict[str, Any]) -> str:
    """A view only. Keep the source status, stable journal key and any answer intact.

    Optional companion onboarding/question_view.json: history_sources is a list of
    exact register paths. history and later map full item IDs to their imported
    titles, so a renamed or new question appears normally. No path is opened here.
    """
    sources = settings.get("history_sources")
    if isinstance(sources, list) and item["source"] in sources:
        return "history"
    if item["status"] in ("closed", "superseded", "accepted"):
        return "closed"
    if item.get("record_kind") == "comment":
        return "comment"

    def matches(key: str) -> bool:
        rules = settings.get(key)
        return isinstance(rules, dict) and rules.get(item["id"]) == item["title"]

    if matches("history"):
        return "history"
    if dropped(item.get("answer")):
        return "closed"
    if item.get("answer") or item["status"] == "answered":
        return "answered"
    if item["status"] == "deferred":
        return "deferred"
    if item.get("record_kind") == "issue":
        return "issue"
    return "later" if item.get("later") or matches("later") else "open"


def accepts_question_reply(item: Dict[str, Any]) -> bool:
    return item["bucket"] not in ("history", "comment", "closed")


def registers_view(companion: Path) -> Dict[str, Any]:
    companion = Path(companion)
    events = ch.read_events(companion)
    answers, later = _answers(events), put_off(events)
    settings = ch._read_json(companion / "onboarding" / "question_view.json", {})
    if not isinstance(settings, dict):
        settings = {}
    result: Dict[str, Any] = {}
    gathered: Dict[str, List[Dict[str, Any]]] = {k: [] for k in _catalog()["kinds"]}
    listed: Dict[str, List[Dict[str, Any]]] = {k: [] for k in _catalog()["kinds"]}
    seen: set = set()
    for src in _sources(companion):
        kind, root, rel = src["kind"], src["root"], src["path"]
        if (kind, str(root), rel) in seen:
            continue
        seen.add((kind, str(root), rel))
        target = _resolve(root, rel)
        if target is None:
            continue
        items = (_parse_directory(root.resolve(), target, kind) if target.is_dir()
                 else _parse_file(target, rel, kind) if target.is_file() else [])
        for item in items:
            if src["sid"] != "product":
                item["sid"] = src["sid"]
            for picture in [*item.get("images", []), *(o["image"] for o in item.get("options", []) if o.get("image"))]:
                picture["root"] = src["sid"]
        gathered[kind] += items
        listed[kind].append({"path": rel, "source": src["sid"], "items": len(items), "parsed": bool(items)})
    cap, moved = _limit("max_items_per_kind"), idea_states(events)
    for kind in gathered:
        items = _dedupe(gathered[kind])
        written = {same_title(i["title"]) for i in items}
        # One that has reached the project's file is shown from there.
        items = [i for i in own_records(events, kind) if same_title(i["title"]) not in written] + items
        for item in items if kind == "ideas" else []:
            if item["id"] in moved:
                item["state"] = moved[item["id"]]
        for item in items:
            mine = answers.get(item["id"])
            if mine and kind == "questions":
                item["answer"] = mine
                if item["status"] in ("open", "other"):
                    item["status"] = "answered"
            if kind == "questions":
                if item["id"] in later:
                    item["later"] = later[item["id"]]
                item["bucket"] = _question_bucket(item, settings)
        total = len(items)
        items = [{k: v for k, v in i.items() if not k.startswith("_")} for i in items[:cap]]
        result[kind] = {"sources": listed[kind], "items": items, "total": total, "truncated": total > cap}
    return result


def answer_question(companion: Path, item_id: str, text: str, pick: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The owner's answer to a project question: one journal event, the product untouched. ``pick``: questions.decide."""
    if not isinstance(item_id, str) or not item_id or len(item_id) > 400 or "\0" in item_id:
        raise ValueError("Некорректный номер вопроса")
    if not isinstance(text, str) or not text.strip() or len(text) > 20000:
        raise ValueError("Ответ пустой или слишком длинный")
    view = registers_view(companion)
    target = next((i for i in view["questions"]["items"] if i["id"] == item_id), None)
    if target is None:
        raise ValueError("Такого вопроса нет в реестрах проекта")
    if not accepts_question_reply(target):
        raise ValueError("Эта запись доступна только для чтения.")
    ch.record_checked(companion, "owner", ANSWER_KIND, item_id, text, lambda events: None, pick=pick)
    after = registers_view(companion)
    return next(i for i in after["questions"]["items"] if i["id"] == item_id)
