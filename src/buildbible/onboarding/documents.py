"""The project's own documents as a book: the library, a page, one item's full text, the owner's edits, history.

The owner reads and edits here the Markdown and text files his project already keeps (V-161, 23.12.2026). Nothing is
copied: the file of the project is the document. A write happens only on the owner's own click, keeps the encoding and
the line ends, refuses to overwrite what somebody else has changed meanwhile, and leaves the previous text in the
companion (``documents/``). Agents have no way in here: they change files by the project's own rules.
"""
from __future__ import annotations

import difflib
import hashlib
import re
import threading
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from itertools import islice
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..core.exceptions import OptimisticLockError
from ..storage.safe_io import atomic_update_file_cas
from . import changes as ch
from . import observe
from .brief import INLINE_ITEM, STATUS_COL, STATUS_FIELD, _sections, split_row
from .queue_identity import queue_view
from .viewer_files import clean_relative, resolve

SUFFIXES = (".md", ".markdown", ".rst", ".txt")
# A bare text file is mostly a program's list or output; one written for a reader says so by its name or its folder.
PLAIN_DOC = re.compile(r"read.?me|прочти|прочита|инструк|guide|manual|note|заметк|todo|задач|план|plan|идеи|changelog|history|описан|lore|сценар", re.I)
PLAIN_FOLDER = re.compile(r"(^|/)\.?(docs?|документ\w*|notes?|заметки)(/|$)", re.I)
MAX_BYTES = 2 * 1024 * 1024
HEAD_BYTES = 6000
KEEP_VERSIONS = 10
DIFF_LINES = 600
SEARCH_DOCS, SEARCH_HITS = 60, 4
RECENT_DOCS = 12
FOLDER_WORDS = Path(__file__).resolve().parents[3] / "catalog" / "folder_words.json"
MARKS = {"done": "x", "open": " ", "in_progress": "~"}
ROLE_WORD = {"tasks": "Задачи", "decisions": "Решения", "questions": "Вопросы", "ideas": "Идеи", "rules": "Правила для агентов"}
MARK_LINE = re.compile(r"^(\s*(?:[-*+]|\d+\.)\s+\[)([ xX~!\-/?])(\]\s+)")
LIST_ITEM = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+")
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
DEVICE_NAME = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)

_titles: Dict[str, Tuple[int, int, str, bool]] = {}
_titles_lock = threading.Lock()


class DocumentError(ValueError):
    """What the owner is told instead of the page."""


class Gone(DocumentError):
    """The item is not in the project's files any more."""


class DocumentConflict(DocumentError):
    """Somebody changed the text meanwhile. ``current`` is what the file says now."""

    def __init__(self, message: str, current: Dict[str, Any]):
        super().__init__(message)
        self.current = current


# ---- files ---------------------------------------------------------------------------------------

def is_text(name: str) -> bool:
    return name.lower().endswith(SUFFIXES)


def is_document(rel: str) -> bool:
    folder, _, name = rel.rpartition("/")
    return is_text(name) and (not name.lower().endswith(".txt") or bool(PLAIN_DOC.search(name) or PLAIN_FOLDER.search(folder + "/")))


def _root(companion: Path, source: str) -> Path:
    return ch.source_path(companion, source)


def _file(companion: Path, source: str, rel: str) -> Tuple[Path, str]:
    """The checked file of a document and its path as the disk spells it."""
    root = _root(companion, source)
    try:
        target = resolve(root, rel, "file")
    except ValueError as exc:
        raise DocumentError(str(exc)) from None
    if not is_text(target.name):
        raise DocumentError("Это не текстовый документ")
    return target, target.relative_to(root.resolve()).as_posix()


def _decode(raw: bytes) -> Tuple[str, Optional[str]]:
    """The text and, when it must not be edited here, the reason."""
    body = raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw
    if len(raw) > MAX_BYTES:
        return body[:MAX_BYTES].decode("utf-8", errors="replace"), "Документ больше 2 МБ: здесь видна только его часть"
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("cp1251", errors="replace"), "Файл сохранён не в UTF-8: правка отсюда испортила бы его"
    return text, "В файле есть нетекстовые данные" if "\0" in text else None


def _lines(text: str) -> List[str]:
    return text.splitlines(keepends=True)


def _bare(line: str) -> str:
    return line.rstrip("\r\n")


def _newline(text: str) -> str:
    return "\r\n" if text.count("\r\n") * 2 > text.count("\n") else "\n"


def _encode(text: str, previous: Optional[bytes]) -> bytes:
    data = text.encode("utf-8")
    return b"\xef\xbb\xbf" + data if previous and previous.startswith(b"\xef\xbb\xbf") else data


def _title(text: str, name: str) -> str:
    body = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", text.replace("\r\n", "\n"), count=1, flags=re.S)
    fenced = False
    for line in body.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        m = None if fenced else HEADING.match(line)
        if m:
            words = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", m.group(2))
            return re.sub(r"[*_`]+", "", words).strip()[:160] or name
    named = re.search(r"\A---\s*\n.*?^(?:title|name):\s*[\"']?(.+?)[\"']?\s*$", text.replace("\r\n", "\n"), re.S | re.M)
    return named.group(1)[:160] if named else re.sub(r"[_-]+", " ", PurePosixPath(name).stem).strip() or name


def _about(path: Path) -> Tuple[str, bool]:
    """Title and "a script writes this file", read once per version of the file."""
    try:
        st = path.stat()
        known = _titles.get(str(path))
        if known and known[:2] == (st.st_mtime_ns, st.st_size):
            return known[2], known[3]
        with path.open("rb") as stream:
            head = stream.read(HEAD_BYTES).removeprefix(b"\xef\xbb\xbf").decode("utf-8", errors="replace")
    except OSError:
        return path.stem, False
    title, made = _title(head, path.name), bool(observe.GENERATED.search("\n".join(head.splitlines()[:12])))
    with _titles_lock:
        if len(_titles) > 20000:
            _titles.clear()
        _titles[str(path)] = (st.st_mtime_ns, st.st_size, title, made)
    return title, made


# ---- the library ---------------------------------------------------------------------------------

def _roles(companion: Path) -> Dict[Tuple[str, str], str]:
    """What a document is to the project: its task list, a register of decisions, ideas or questions."""
    from .registers import _sources
    found: Dict[Tuple[str, str], str] = {}
    for src in _sources(companion):
        found.setdefault((src["sid"], src["path"]), src["kind"])
    mapping = ch._read_json(Path(companion) / "onboarding" / "mapping.json", {})
    rel = (mapping.get("queue") or {}).get("canonical")
    if rel:
        found[(mapping.get("source_id", "product"), rel)] = "tasks"
    return found


def _shelf(rel: str) -> Tuple[int, str]:
    """Order and folder of the shelf a document stands on: main papers first, archive and agents' own files last."""
    parts = PurePosixPath(rel).parts[:-1]
    if observe._archived(rel):
        return 4, "archive"
    if any(p.startswith(".") and p.lower() not in (".docs", ".private") or p.lower() == "skills" for p in parts):
        return 3, "agents"
    if not parts:
        return 0, ""
    return (1, "/".join(parts[:2])) if PLAIN_FOLDER.search(parts[0] + "/") else (2, parts[0])


def _documents(companion: Path) -> List[Dict[str, Any]]:
    project = ch._read_json(Path(companion) / ".buildbible" / "project.json", {})
    roles, out = _roles(companion), []
    for n, source in enumerate(project.get("sources", [])):
        sid, folder = source.get("source_id"), source.get("uri_or_path")
        # The product and the owner's private notes about it. Other sources are programs' output shown on their own screens.
        if not folder or sid != "product" and not str(sid).startswith("private_extra_"):
            continue
        root = Path(folder)
        if not root.is_dir():
            continue
        root = root.resolve()
        for path in observe._walk(root, is_text).files:
            rel = path.relative_to(root).as_posix()
            if not is_document(rel):
                continue
            order, shelf = _shelf(rel)
            title, made = _about(path)
            role = roles.get((sid, rel)) or next((k for (s, d), k in roles.items() if s == sid and rel.startswith(d.rstrip("/") + "/")), None)
            if role is None and path.name.lower() in observe.INSTRUCTION_NAMES:
                role = "rules"
            out.append({"source": sid, "path": rel, "title": title, "role": ROLE_WORD.get(role or ""), "made": made or None,
                        "_path": path, "_order": (n, order, shelf.casefold()), "_shelf": shelf,
                        "_note": source.get("name") or sid})
    return out


@lru_cache(maxsize=1)
def _folder_words() -> Dict[str, str]:
    return ch._read_json(FOLDER_WORDS, {}).get("words", {})


def _recent(docs: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """The papers written last: not the archive, not the agents' own files, not what a program puts together."""
    times = []
    for doc in docs:
        if doc["_order"][1] <= 2 and not doc["made"]:
            try:
                times.append((doc["_path"].stat().st_mtime, doc))
            except OSError:
                continue
    times.sort(key=lambda t: -t[0])
    return [{"source": d["source"], "path": d["path"], "changed_at": datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="seconds")}
            for at, d in times[:RECENT_DOCS]]


def library(companion: Path) -> Dict[str, Any]:
    """Every document of the project on its shelf."""
    companion, shelves = Path(companion), {}
    docs = _documents(companion)
    product = [d for d in docs if d["source"] == "product"]
    for doc in docs:
        own = doc["source"] == "product"
        name = {"": "Главное" if own else doc["_note"], "docs": "Документы", "doc": "Документы", "archive": "Архив", "agents": "Правила и навыки агентов"}.get(doc["_shelf"], doc["_shelf"])
        shelf = shelves.setdefault(doc["_order"], {"id": f"{doc['source']}:{doc['_shelf']}", "title": name, "path": doc["_shelf"],
                                                   "note": None if own else doc["_note"], "docs": []})
        shelf["docs"].append(doc)
    taken = set()
    for _, shelf in sorted(shelves.items()):
        index = next((d for d in shelf["docs"] if shelf["path"] and PurePosixPath(d["path"]).parent.as_posix() == shelf["path"]
                      and PurePosixPath(d["path"]).name.lower() in observe.DOC_INDEX_NAMES), None)
        if index and len(index["title"]) <= 44 and index["title"].casefold() != "readme":
            shelf["title"] = index["title"]
        elif shelf["title"] == shelf["path"]:  # a bare folder: an ordinary word for it, unless another shelf has that word
            word = _folder_words().get(PurePosixPath(shelf["path"]).name.lower())
            shelf["title"] = word if word and word not in taken else shelf["title"]
        taken.add(shelf["title"])
        # A folder inside stands together, its own index first.
        shelf["docs"].sort(key=lambda d: (PurePosixPath(d["path"]).parent.as_posix() != shelf["path"], PurePosixPath(d["path"]).parent.as_posix().casefold(),
                                          PurePosixPath(d["path"]).name.lower() not in observe.DOC_INDEX_NAMES, d["path"].casefold()))
        shelf["docs"] = [{k: v for k, v in d.items() if not k.startswith("_") and v is not None} for d in shelf["docs"]]
    start = next((d for want in ("start_here.md", "readme.md", "index.md") for d in product
                  if PurePosixPath(d["path"]).name.lower() == want and d["path"].count("/") <= 1), None) or (docs[0] if docs else None)
    folders = sorted({"/".join(PurePosixPath(d["path"]).parts[:-1][:3]) for d in product if d["_order"][1] <= 2}, key=str.casefold)
    return {"shelves": [shelves[k] for k in sorted(shelves)], "total": len(docs), "folders": folders or [""], "recent": _recent(docs),
            "start": {"source": start["source"], "path": start["path"]} if start else None}


def search(companion: Path, words: str) -> Dict[str, Any]:
    """Documents where every word is found, with the places. ё reads as е."""
    fold = lambda s: s.casefold().replace("ё", "е")
    wanted = [w for w in fold(words).split() if w][:8]
    if not wanted:
        return {"found": [], "total": 0}
    found = []
    for doc in _documents(Path(companion)):
        try:
            if doc["_path"].stat().st_size > MAX_BYTES:
                continue
            text, _ = _decode(doc["_path"].read_bytes())
        except OSError:
            continue
        whole, named = fold(text), all(w in fold(f"{doc['title']} {doc['path']}") for w in wanted)
        if not named and not all(w in whole for w in wanted):
            continue
        hits = []
        for n, line in enumerate(text.splitlines(), 1):
            low = fold(line)
            at = next((low.find(w) for w in wanted if w in low), -1)
            if at >= 0:
                start = max(0, at - 50)
                hits.append({"line": n, "text": ("…" if start else "") + re.sub(r"\s+", " ", line[start:start + 170]).strip()
                             + ("…" if len(line) > start + 170 else ""), "_all": all(w in low for w in wanted)})
        hits.sort(key=lambda h: not h["_all"])
        found.append({**{k: v for k, v in doc.items() if not k.startswith("_") and v is not None}, "count": len(hits),
                      "hits": [{k: v for k, v in h.items() if k != "_all"} for h in hits[:SEARCH_HITS]],
                      "_rank": (not named, not any(h["_all"] for h in hits), doc["_order"][1])})
    found.sort(key=lambda f: f["_rank"])
    return {"found": [{k: v for k, v in f.items() if k != "_rank"} for f in found[:SEARCH_DOCS]], "total": len(found)}


# ---- one page ------------------------------------------------------------------------------------

def _page(source: str, rel: str, raw: bytes, path: Path) -> Dict[str, Any]:
    text, why = _decode(raw)
    title, made = _about(path)
    return {"source": source, "path": rel, "title": title, "text": text.replace("\r\n", "\n"),
            "sha256": hashlib.sha256(raw).hexdigest(), "editable": why is None, "why": why, "made": made,
            "changed_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}


def page(companion: Path, source: str, rel: str) -> Dict[str, Any]:
    target, rel = _file(companion, source, rel)
    return _page(source, rel, target.read_bytes(), target)


# ---- one item: a task, a decision, an idea --------------------------------------------------------

def _indent(line: str) -> int:
    body = line.expandtabs(4)
    return len(body) - len(body.lstrip(" "))


def _fenced(lines: List[str]) -> List[bool]:
    out, on = [], False
    for line in lines:
        mark = line.lstrip().startswith(("```", "~~~"))
        out.append(on or mark)
        on = on != mark
    return out


def block_range(lines: List[str], at: int, code: Optional[List[bool]] = None) -> Tuple[int, int, str]:
    """The Markdown block that begins at line ``at`` (from 0): start, end (exclusive) and what it is. ``code``: the
    lines inside code fences, when the caller asks about many blocks of one text."""
    if not 0 <= at < len(lines):
        raise DocumentError("Такой строки в документе больше нет")
    line, code = _bare(lines[at]), _fenced(lines) if code is None else code
    heading = None if code[at] else HEADING.match(line)
    if heading:
        level = len(heading.group(1))
        end = next((n for n in range(at + 1, len(lines)) if not code[n] and (m := HEADING.match(_bare(lines[n]))) and len(m.group(1)) <= level), len(lines))
        kind = "section"
    elif LIST_ITEM.match(line) and not code[at]:
        base, end, gap, kind = _indent(line), at + 1, False, "item"
        for n in range(at + 1, len(lines)):
            text = _bare(lines[n])
            if not text.strip():
                gap = True
                continue
            lazy = not gap and not LIST_ITEM.match(text) and not HEADING.match(text) and not text.lstrip().startswith(("|", ">", "```", "~~~"))
            if _indent(text) > base or lazy or code[n] and code[n - 1]:
                end = n + 1
                gap = False
                continue
            break
    elif line.lstrip().startswith("|"):
        return at, at + 1, "row"
    elif not line.strip() or line.strip() == "---":
        return 0, len(lines), "document"
    else:
        start = at
        while start > 0 and lines[start - 1].strip() and not HEADING.match(_bare(lines[start - 1])):
            start -= 1
        end = next((n for n in range(at + 1, len(lines)) if not lines[n].strip() or HEADING.match(_bare(lines[n]))), len(lines))
        return start, end, "text"
    while end > at + 1 and not lines[end - 1].strip():
        end -= 1
    return at, end, kind


def _row_columns(lines: List[str], at: int) -> List[str]:
    """Names of the columns of the table the row stands in."""
    top = at
    while top > 0 and lines[top - 1].lstrip().startswith("|"):
        top -= 1
    head = split_row(_bare(lines[top])) if top < at and observe.TABLE_SEP.match(lines[top + 1] if top + 1 < len(lines) else "") else []
    return [re.sub(r"[*`]+", "", h) for h in head]


def _place(companion: Path, of: str, item_id: str) -> Tuple[str, str, int, Dict[str, Any]]:
    """Where an item of a list stands now: source, path, line (from 1) and the item."""
    companion = Path(companion)
    if of == "task":
        queue = queue_view(companion, ch.canonical_queue(companion, include_closed=True), ch.read_events(companion))
        for item in (queue or {}).get("items", []) + (queue or {}).get("closed", []):
            if item["id"] == item_id:
                mapping = ch._read_json(companion / "onboarding" / "mapping.json", {})
                return mapping["source_id"], queue["path"], item["line"], item
        raise Gone("Этой задачи больше нет в файле проекта")
    from .registers import registers_view
    kind = {"decision": "decisions", "idea": "ideas", "question": "questions"}.get(of)
    if kind is None:
        raise DocumentError("Неизвестный список")
    item = next((i for i in registers_view(companion)[kind]["items"] if i["id"] == item_id and i.get("line")), None)
    if item is None:
        raise DocumentError("Этой записи больше нет в файлах проекта")
    return item.get("sid", "product"), item["source"], item["line"], item


def _block(lines: List[str], line: int) -> Dict[str, Any]:
    start, end, kind = block_range(lines, line - 1)
    out = {"line": start + 1, "end": end, "kind": kind, "text": "\n".join(_bare(x) for x in lines[start:end])}
    if kind == "row":
        cells, columns = split_row(_bare(lines[start])), _row_columns(lines, start)
        out["cells"] = [{"name": columns[n] if n < len(columns) else "", "text": c} for n, c in enumerate(cells)]
    return out


def block(companion: Path, source: str, rel: str, line: int) -> Dict[str, Any]:
    target, rel = _file(companion, source, rel)
    doc = _page(source, rel, target.read_bytes(), target)
    text = doc.pop("text")
    return {**doc, **_block(_lines(text), line)}


def item_block(companion: Path, of: str, item_id: str) -> Dict[str, Any]:
    source, rel, line, _ = _place(companion, of, item_id)
    return block(companion, source, rel, line)


# ---- writing -------------------------------------------------------------------------------------

def _shelf_of_versions(companion: Path, source: str, rel: str) -> Path:
    return Path(companion) / "documents" / hashlib.sha1(f"{source}\n{rel}".encode("utf-8")).hexdigest()[:16]


def _keep(companion: Path, source: str, rel: str, raw: bytes) -> None:
    """The text that is about to be replaced stays in the companion: the newest ``KEEP_VERSIONS`` of a document."""
    folder = _shelf_of_versions(companion, source, rel)
    folder.mkdir(parents=True, exist_ok=True)
    stamp, mark = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"), hashlib.sha256(raw).hexdigest()[:12]
    kept = sorted(folder.glob("*Z-*.txt"))
    if kept and kept[-1].name.endswith(f"-{mark}.txt"):
        return  # the save after this copy did not happen (the file was busy): trying again must not push older texts out
    (folder / f"{stamp}-{mark}.txt").write_bytes(raw)
    ch._write_json(folder / "about.json", {"source": source, "path": rel})
    for old in sorted(folder.glob("*Z-*.txt"))[:-KEEP_VERSIONS]:
        old.unlink(missing_ok=True)


def _write(companion: Path, source: str, rel: str, change: Callable[[str], str], base_sha: Optional[str] = None) -> Dict[str, Any]:
    """One edit of one file under the lock of every BuildBible writer. ``change`` gets and returns the whole text."""
    target, rel = _file(companion, source, rel)
    span: Dict[str, Any] = {}

    def update(raw: Optional[bytes]) -> bytes:
        if raw is None:
            raise DocumentError("Файла уже нет на диске")
        text, why = _decode(raw)
        if why:
            raise DocumentError(why)
        data = _encode(change(text), raw)
        if data != raw:
            _keep(companion, source, rel, raw)
            span.update(_span(text, _decode(data)[0]))
        return data

    try:
        atomic_update_file_cas(target, update, base_sha)
    except OptimisticLockError:
        raise DocumentConflict("Пока вы правили, файл изменил кто-то ещё.", page(companion, source, rel)) from None
    except PermissionError:
        raise DocumentError("Файл занят другой программой или закрыт от записи. Закройте его там и сохраните ещё раз.") from None
    return {"source": source, "path": rel, **span}


def _span(old: str, new: str) -> Dict[str, Any]:
    """Which lines of the new text differ, and the heading they stand under."""
    a, b = [_bare(x) for x in _lines(old)], [_bare(x) for x in _lines(new)]
    start = next((n for n, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    tail = next((n for n, (x, y) in enumerate(zip(reversed(a[start:]), reversed(b[start:]))) if x != y), min(len(a), len(b)) - start)
    end = max(start + 1, len(b) - tail)
    under = next((s["title"] for s in reversed(_sections(b)) if s["start"] <= start), None)
    return {"from": start + 1, "to": end, "under": re.sub(r"[*_`]+", "", under)[:120] if under else None}


def _tell(companion: Path, wrote: Dict[str, Any], title: str) -> None:
    if "from" not in wrote:
        return  # nothing differed
    where = f"раздел «{wrote['under']}», " if wrote.get("under") and wrote["under"] != title else ""
    lines = f"строка {wrote['from']}" if wrote["to"] <= wrote["from"] else f"строки {wrote['from']}–{wrote['to']}"
    ch._record(companion, "owner", "document_saved", wrote["path"], f"{title}: {where}{lines}", source=wrote["source"])


def _join(old: str, new: str) -> str:
    """The new text with the line ends of the file: lines that did not change keep their own bytes."""
    nl, a, b = _newline(old), _lines(old), _lines(new.replace("\r\n", "\n"))
    start = 0
    while start < min(len(a), len(b)) and _bare(a[start]) == _bare(b[start]) and a[start].endswith("\n") == b[start].endswith("\n"):
        start += 1
    tail = 0
    while tail < min(len(a), len(b)) - start and _bare(a[-1 - tail]) == _bare(b[-1 - tail]) and a[-1 - tail].endswith("\n") == b[-1 - tail].endswith("\n"):
        tail += 1
    middle = [_bare(x) + (nl if x.endswith("\n") else "") for x in b[start:len(b) - tail]]
    return "".join(a[:start] + middle + a[len(a) - tail:])


def save(companion: Path, source: str, rel: str, text: str, base_sha: str) -> Dict[str, Any]:
    """The whole page as the owner left it. ``base_sha``: the version he was editing."""
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise DocumentError("Документ больше 2 МБ")
    wrote = _write(companion, source, rel, lambda old: _join(old, text), base_sha)
    done = page(companion, source, wrote["path"])
    _tell(companion, wrote, done["title"])
    return done


def _find(lines: List[str], line: int, was: str) -> Tuple[int, int]:
    """The block the owner was looking at. Other lines of the file may have moved: the same text is looked for."""
    want = [x.rstrip() for x in was.replace("\r\n", "\n").split("\n")]
    same = lambda n: [_bare(x).rstrip() for x in lines[n:n + len(want)]] == want
    if same(line - 1):
        return line - 1, line - 1 + len(want)
    places = [n for n in range(len(lines) - len(want) + 1) if same(n)]
    if len(places) != 1:
        raise LookupError
    return places[0], places[0] + len(want)


def save_block(companion: Path, source: str, rel: str, line: int, was: str, text: Optional[str] = None,
               cells: Optional[List[str]] = None) -> Dict[str, Any]:
    """One item changed in place: the rest of the file may have changed meanwhile, the item itself may not."""
    at: Dict[str, int] = {}

    def change(old: str) -> str:
        lines, nl = _lines(old), _newline(old)
        start, end = _find(lines, line, was)
        if cells is not None:
            row = "| " + " | ".join(re.sub(r"(?<!\\)\|", r"\\|", re.sub(r"\s*\n\s*", " ", c)).strip() for c in cells) + " |"
            new = [re.match(r"\s*", lines[start]).group(0) + row]
        else:
            new = (text or "").replace("\r\n", "\n").strip("\n").split("\n")
        if not any(x.strip() for x in new):
            raise DocumentError("Пустой текст не сохраняю: чтобы убрать запись, откройте документ целиком")
        last = lines[end - 1].endswith("\n")
        at["line"] = start + 1
        return "".join(lines[:start] + [x + (nl if last or n < len(new) - 1 else "") for n, x in enumerate(new)] + lines[end:])

    try:
        wrote = _write(companion, source, rel, change)
    except LookupError:
        raise DocumentConflict("Эту запись уже изменил кто-то ещё. Ниже — как она выглядит сейчас.",
                               block(companion, source, rel, line)) from None
    done = block(companion, source, wrote["path"], at["line"])
    _tell(companion, wrote, done["title"])
    return done


# What a list may call a finished and an untouched task. A word of the project's own list is taken only from these:
# beside «готово» stand «отменено», «merged #41» and «готово 12.10», which say something about that one task.
PLAIN_WORDS = {
    "done": re.compile(r"(?:готов|сделан|выполнен|завершен|завершён|закрыт|решен|решён)[оаы]?|done|completed?|finished|closed|fixed|✅|✓", re.I),
    "open": re.compile(r"(?:открыт|запланирован|не начат)[оаы]?|новая|в очереди|к работе|open|to ?do|new|planned|backlog|not started", re.I),
}


def _own_words(pool: List[Dict[str, Any]], status: str) -> Counter:
    """How this list calls a task of this status."""
    said = (str(i.get("raw_status") or "").strip() for i in pool)
    return Counter(w for w in said if PLAIN_WORDS[status].fullmatch(w.strip("*` ")))


def _set_status(lines: List[str], at: int, item: Dict[str, Any], status: str, words: Counter) -> Optional[str]:
    """The line with another status, or None: this list has no place for one."""
    line = lines[at]
    mark = MARK_LINE.match(line)
    if mark:
        return line[:mark.start(2)] + MARKS[status] + line[mark.end(2):]
    word = (words.most_common(1) or [({"done": "готово", "open": "открыта", "in_progress": "в работе"}[status], 1)])[0][0]
    if line.lstrip().startswith("|"):
        bars = [m.start() for m in re.finditer(r"(?<!\\)\|", line)]
        cell = lambda n: (bars[n] + 1, bars[n + 1])
        inline = INLINE_ITEM.match(line[slice(*cell(0))].strip()) if len(bars) > 1 else None
        if inline and inline["status"]:
            begin = line.index(line[slice(*cell(0))].strip()) + inline.start("status")
            return line[:begin] + word + line[begin + len(inline["status"]):]
        column = next((n for n, name in enumerate(_row_columns(lines, at)) if STATUS_COL.search(name)), None)
        if column is None or column + 1 >= len(bars):
            return None
        begin, end = cell(column)
        return f"{line[:begin]} {word} {line[end:]}"
    return None


def set_task_status(companion: Path, task: str, status: str) -> Dict[str, Any]:
    """The owner marks a task done, or takes the mark back: in the project's file, or in the journal for a task he
    wrote in the Studio."""
    if status not in ("done", "open"):
        raise DocumentError("Неизвестная отметка")
    companion = Path(companion)
    from .work import owner_tasks
    own = next((t for t in owner_tasks(ch.read_events(companion), closed=True) if t["id"] == task), None)
    kind = "task_done" if status == "done" else "task_reopened"

    def mark(title: str) -> None:  # the version: whoever held the task needs a new claim to write again (claims.py)
        ch._record(companion, "owner", kind, task, title, claim_version=2 if status == "open" else None)

    if own:
        mark(own["text"].split("\n")[0][:300])
        return {"id": task, "status": status}
    try:
        source, rel, line, item = _place(companion, "task", task)
    except Gone:
        from .work import work_state
        if status == "open" and (work_state(ch.read_events(companion)).get(task) or {}).get("agent"):
            mark("Задачи нет в файле проекта: снята с исполнителя")  # nothing to tick, but somebody still holds it
            return {"id": task, "status": status}
        raise
    if status == "open" and item["status"] != "done":  # cancelled in the Studio only: the file never said so
        mark(item["title"])
        return {"id": task, "status": status}
    queue = ch.canonical_queue(companion, include_closed=True)
    pool = queue["closed"] if status == "done" else [i for i in queue["items"] if i["status"] == "open"]
    words = _own_words(pool, status)
    target, _ = _file(companion, source, rel)
    seen = _bare(_lines(_decode(target.read_bytes())[0])[line - 1])

    def change(old: str) -> str:
        lines = _lines(old)
        start, _end = _find(lines, line, seen)
        new = _set_status(lines, start, item, status, words)
        if new is None:
            start, new = _field_status(lines, start, words, status)
        if new is None:
            raise DocumentError("В этом списке нет места для отметки: у задач нет ни галочек, ни столбца «Статус». Поправьте текст задачи.")
        lines[start] = new
        return "".join(lines)

    try:
        _write(companion, source, rel, change)
    except LookupError:
        raise DocumentError("Задачу только что изменил кто-то ещё. Откройте её заново.") from None
    ch.detect_queue_changes(companion)  # the snapshot moves now; the owner's own event says who did it
    mark(item["title"])
    return {"id": task, "status": status}


def _field_status(lines: List[str], at: int, words: Counter, status: str) -> Tuple[int, Optional[str]]:
    """A task written as a heading with a list of fields: its «Статус: …» line."""
    if not HEADING.match(_bare(lines[at])):
        return at, None
    _start, end, _kind = block_range(lines, at)
    for n in range(at + 1, end):
        m = re.match(r"^(\s*[-*]\s+\**([^:*]{1,40}?)\**\s*:\s*\**\s*)(.+?)(\s*)$", _bare(lines[n]))
        if m and STATUS_FIELD.match(m.group(2).strip()):
            word = (words.most_common(1) or [({"done": "готово", "open": "открыта"}[status], 1)])[0][0]
            return n, m.group(1) + word + lines[n][len(_bare(lines[n])):]
    return at, None


def create(companion: Path, source: str, folder: str, name: str, title: str) -> Dict[str, Any]:
    """A new document of the project: a heading, and the page opens for writing."""
    title, name = title.strip(), name.strip()
    if not title:
        raise DocumentError("Назовите документ")
    name = name if name.lower().endswith(SUFFIXES) else name + ".md"
    if BAD_NAME.search(name) or name.startswith(".") or DEVICE_NAME.match(name) or len(name) > 120 or name != name.rstrip(". "):
        raise DocumentError("Такое имя файла не подойдёт: уберите знаки / \\ : * ? \" < > |")
    root = _root(companion, source).resolve()
    try:
        parts = clean_relative(folder)
        base = resolve(root, "/".join(parts), "dir")
    except ValueError as exc:
        raise DocumentError("Такой папки в проекте нет" if "нет" in str(exc) else str(exc)) from None
    target = base / name
    try:
        atomic_update_file_cas(target, lambda _: f"# {title}\n\n".encode("utf-8"), "")
    except (OptimisticLockError, IsADirectoryError):
        raise DocumentError(f"Файл {name} в этой папке уже есть") from None
    except OSError as exc:
        raise DocumentError(f"Файл не создался: {exc.strerror or exc}") from None
    rel = target.relative_to(root).as_posix()
    ch._record(Path(companion), "owner", "document_new", rel, title, source=source)
    return page(companion, source, rel)


# ---- history -------------------------------------------------------------------------------------

def history(companion: Path, source: str, rel: str) -> Dict[str, Any]:
    """Earlier texts of a page: what the owner replaced here, and the project's own commits."""
    target, rel = _file(companion, source, rel)
    root = _root(companion, source)
    kept = [{"id": f"kept:{f.name}", "at": datetime.strptime(f.name.split("Z-")[0], "%Y%m%dT%H%M%S%f").replace(tzinfo=timezone.utc).isoformat(timespec="seconds"),
             "who": "вы", "what": "Текст до вашей правки"} for f in sorted(_shelf_of_versions(companion, source, rel).glob("*Z-*.txt"), reverse=True)]
    return {"path": rel, "kept": kept, "commits": [{k: v for k, v in c.items() if k != "file"} for c in _commits(root, rel)]}


def _commits(root: Path, rel: str) -> List[Dict[str, Any]]:
    out = observe._git_bytes(root, "-c", "core.quotepath=off", "log", "--follow", "-n", "40", "--name-only", "--format=%x1e%H%x1f%cI%x1f%an%x1f%s", "--", rel)
    rows = []
    for part in (out or b"").decode("utf-8", errors="replace").split("\x1e")[1:]:
        head, _, files = part.partition("\n")
        bits = head.split("\x1f")
        name = next((f for f in files.split("\n") if f.strip()), None)
        if len(bits) == 4 and name:
            rows.append({"id": f"commit:{bits[0]}", "at": bits[1], "who": bits[2], "what": bits[3][:200], "file": name.strip().strip('"')})
    return rows


def version(companion: Path, source: str, rel: str, version_id: str) -> Dict[str, Any]:
    """An earlier text: to read, or to put back into the editor (saving stays the owner's click)."""
    target, rel = _file(companion, source, rel)
    kind, _, name = version_id.partition(":")
    raw: Optional[bytes] = None
    if kind == "kept" and re.fullmatch(r"\d{8}T\d{12}Z-[0-9a-f]{12}\.txt", name):
        path = _shelf_of_versions(companion, source, rel) / name
        raw = path.read_bytes() if path.is_file() else None
    elif kind == "commit" and re.fullmatch(r"[0-9a-f]{40,64}", name):
        root = _root(companion, source)
        commit = next((c for c in _commits(root, rel) if c["id"] == version_id), None)
        raw = observe._git_bytes(root, "show", f"{name}:{commit['file']}") if commit else None
    if raw is None:
        raise DocumentError("Этой версии больше нет")
    past, now = (_decode(x)[0].replace("\r\n", "\n") for x in (raw, target.read_bytes()))
    changes = list(islice(difflib.unified_diff(past.split("\n"), now.split("\n"), n=1, lineterm=""), 2, DIFF_LINES + 2))
    return {"id": version_id, "text": past, "changes": changes, "cut": len(changes) == DIFF_LINES}
