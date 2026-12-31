"""The answer to a task and the owner's word on it (V-173, 24.12.2026).

An agent answers with ``report_result``: pictures «было → стало», what changed, what was checked, what is left. Many
agents only write in the project's own list that the task waits for the owner. Such words are an answer too («said»):
they are read out of the task's text and shown with the files it names, so a task that waits for him does not look like
one that is simply in work. The list itself is never changed here: only his own button ticks a task (``documents.py``).
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import uuid
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import changes as ch
from . import marks as spots
from .result_files import attachment_roots, resolve_attachment, validate_files
from .viewer_files import kind_of

PAIRS = 12
MARKS = 24
WORDS = 4000
TOLD = 700  # of an agent's words in the list that go beside the pictures
SAID = "said-"
SEEN = ("image", "video", "audio", "model")
KEPT = 3  # last attempts whose shown files are held as they were
KEEP_BYTES = 64 * 1024 * 1024
WHOLE = (".glb", ".fbx")  # models that need no files beside them


class Stale(ValueError):
    """What he decides about is no longer what he saw: the task has to be looked at anew."""


# ---- what is written in the list -----------------------------------------------------------------

_WAIT = r"(?:жд[её]т|ждут|жд[её]м|жду|ожида[её]т(?:ся)?|ожидают(?:ся)?|нужен|нужн[оаы]|остал(?:ся|[оаи]сь)|оста[её]тся|требу[ею]тся)"
_WORD = r"(?:слов[оа]|«да»|решени[еяй]|ответа?|согласи[ея]|одобрени[ея]|выбор[а]?|оценк[аиу]|при[её]мк[аиу]|просмотр[а]?)"
_OWNER = r"(?:владел\w+|его|е[её]|ваш\w*|тво\w+)"
_JUDGE = r"(?:(?:\w+(?:ой|ей|ная|ную)\s+)?(?:оценк[аиу]|при[её]мк[аиу]))"
# «Осталось выполнить его решение»: another verb stands between, the word is already said. «Получить», «дождаться» are waiting.
_DOING = (r"(?!(?:получить|дожд[аи]ться|услышать|спросить|узнать|взять|пять|девять|десять|опять|память|печать|сеть|путь|суть)\b)"
          r"(?:\w+(?:[аяеиоуы]ть)(?:ся)?|\w*(?:нести|вести|везти|йти|мочь))\b")
_GAP = rf"(?:(?!\b{_DOING})[^.;:!?]){{0,60}}?"
WAITS = re.compile("|".join((
    rf"(?<!не )\b{_WAIT}\b{_GAP}\b{_OWNER}\s+{_WORD}",                       # «нужно его слово», «ждёт его «да»»
    rf"\b{_OWNER}\s+{_WORD}\s+{_WAIT}\b(?!\s+{_DOING})",                     # «его решение нужно до пятницы»
    rf"\b{_WORD}\s+владел\w+\s+{_WAIT}\b(?!\s+{_DOING})",                    # «решение владельца ждём»
    rf"(?<!не )\b{_WAIT}\b{_GAP}\b{_WORD}\s+(?:от\s+|у\s+)?{_OWNER}",        # «осталось слово владельца»
    rf"(?<!не )\b(?:жд[её]т|ждут|ожида\w+)\s+{_JUDGE}\b",                    # «ждёт художественной оценки»
    rf"\b{_JUDGE}\b[^.;:!?]{{0,40}}\bждут\b",                                # «оценки на доске ждут семь роликов»
    rf"\bна\s+(?:просмотр\w*|при[её]мк\w+|оценк\w+|согласовани\w+)\s+(?:у\s+)?владел\w+",
    r"\b(?:awaiting|waiting for|needs|pending)\b[^.;:!?]{0,40}\b(?:owner|owner's|approval|acceptance|sign-off)\b",
)), re.I)
SETTLED = re.compile(r"(?<!не )\b(?:принят[оаы]?|принял[аи]?|одобрен[оаы]?|одобрил[аи]?|согласовал[аи]?)\b(?!\s+(?:как|за\s))", re.I)
OPENS = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
DONE = re.compile(r"^\s*[-*+]\s+\[[xXхХ]\]\s")
HEAD = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[.\]\s+)?")
HELD = re.compile(r"«(?:[^«»]|«[^«»]*»){12,}»|\"[^\"]{12,}\"")  # the owner's own words, quoted: not said by the agent
QUOTE = re.compile(r"«(?!да»)(?:[^«»]|«[^«»]*»)*»|\"[^\"]*\"")  # a name of a button or a list says nothing about waiting; «да» is his word
LINK = re.compile(r"!?\[([^\]]*)\]\(<?([^)>]+?)>?\)")
CODE = re.compile(r"`([^`]+)`")
END = re.compile(r"(?<=[.!?…])\s+(?=[^a-zа-яё])")
BRACES = re.compile(r"\{([^{}]+)\}")
BEFORE_AFTER = (("before", "after"), ("old", "new"), ("было", "стало"), ("до", "после"))


def _chunks(lines: Iterable[str]) -> List[str]:
    """The text of a task by its points: a point of a list or a paragraph is one chunk. What is ticked is left out."""
    out: List[List[str]] = []
    fenced, skip, fresh = False, False, True
    for line in lines:
        bare = line.strip()
        if bare.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        if not bare:
            fresh = True
            continue
        if fresh or OPENS.match(line) or bare.startswith(("|", "#")):
            skip = bool(DONE.match(line))
            out.append([])
            fresh = False
        if not skip:
            out[-1].append(bare)
    return [" ".join(chunk) for chunk in out if chunk]


def _sentences(chunk: str) -> List[Tuple[str, str]]:
    """(as written, with quotes, links and code blanked) of every sentence. A full stop inside a quote ends nothing."""
    blank = chunk
    for pattern in (QUOTE, LINK, CODE):
        blank = pattern.sub(lambda m: "\0" * len(m.group()), blank)
    out, at = [], 0
    for cut in [m.span() for m in END.finditer(blank)] + [(len(blank), len(blank))]:
        out.append((chunk[at:cut[0]], blank[at:cut[0]]))
        at = cut[1]
    return [s for s in out if s[0].strip()]


def _plain(text: str) -> str:
    text = HEAD.sub("", text)
    text = LINK.sub(lambda m: m.group(1), text)
    return re.sub(r"[*`]+", "", text).strip()


def _paths(text: str) -> List[str]:
    found: List[str] = []
    for raw in [m.group(2) for m in LINK.finditer(text)] + [m.group(1) for m in CODE.finditer(text)]:
        raw = raw.strip().split("#")[0].replace("\\", "/")
        if "://" in raw or raw.startswith("/") or kind_of(raw) not in SEEN:
            continue
        inside = BRACES.search(raw)
        options = [raw[:inside.start()] + part.strip() + raw[inside.end():] for part in inside.group(1).split(",")] if inside else [raw]
        found += [o for o in options if o not in found]
    return found


def waiting_words(lines: Iterable[str]) -> Optional[Dict[str, Any]]:
    """What the text of a task says about waiting for the owner: the agent's own words, the files they name and the
    code of exactly this text; None when it says nothing of the kind."""
    told, paths, exact = [], [], []
    for chunk in _chunks(lines):
        sentences = _sentences(chunk)
        last = None
        for n, (_, blank) in enumerate(sentences):
            if WAITS.search(blank):
                last = n
            elif last is not None and SETTLED.search(blank):
                last = None
        if last is None:
            continue
        exact.append(re.sub(r"\s+", " ", HEAD.sub("", chunk)))  # a tick set or taken back changes no words
        own: List[str] = []
        for raw, blank in reversed(sentences[:last + 1]):
            if HELD.search(raw) or own and len(" ".join([raw, *own])) > TOLD:
                break  # before it stand the owner's words, which are the task itself
            own.insert(0, raw)
        paths += [p for p in _paths(" ".join(raw for raw, _ in sentences)) if p not in paths]
        words = [_plain(raw) for raw in own if LINK.sub("", raw).strip(" .,;")]
        told.append(" ".join(w for w in words if w) or _plain(sentences[last][0])[-TOLD:])
    if not told:
        return None
    code = hashlib.sha1("\n".join(exact).encode("utf-8")).hexdigest()[:16]
    return {"id": SAID + code, "text": "\n".join(told[-4:]), "paths": paths}


def _twin(path: str) -> Optional[Tuple[str, str]]:
    """The same file name on the other side of «before / after», and which side this one is."""
    for before, after in BEFORE_AFTER:
        for word, other, side in ((before, after, "was"), (after, before, "now")):
            pattern = re.compile(rf"(?<![^\W_]){word}(?![^\W_])", re.I)
            if pattern.search(path):
                return pattern.sub(other, path), side
    return None


def pair_up(files: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Files a text names, as things to look at: ``x_before`` stands beside ``x_after``."""
    by_path, used, out = {f["path"].casefold(): f for f in files}, set(), []
    for f in files:
        if f["path"] in used:
            continue
        used.add(f["path"])
        twin = _twin(f["path"])
        other = by_path.get(twin[0].casefold()) if twin else None
        if other and other["path"] not in used:
            used.add(other["path"])
            out.append({twin[1]: f, "now" if twin[1] == "was" else "was": other})
        else:
            out.append({"now": f})
    return out[:PAIRS]


def _found(roots: Dict[str, Path], private: List[Path], folder: str, path: str) -> Optional[Dict[str, Any]]:
    """The file a text names; ``stamp`` tells one state of it from another."""
    for rel in dict.fromkeys((path, (PurePosixPath(folder) / path).as_posix())):
        try:
            info = resolve_attachment(roots, private, "product", rel).stat()
        except (ValueError, OSError):
            continue
        return {"path": rel, "kind": kind_of(rel), "stamp": f"{info.st_mtime_ns:x}-{info.st_size:x}"}
    return None


# ---- the files of an answer as they were -----------------------------------------------------------

def _folder(task: str) -> str:
    return f"answers/{re.sub(r'[^A-Za-z0-9._-]', '_', task)}"


def _sides(shows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [pair[side] for pair in shows or [] for side in ("was", "now") if pair.get(side)]


def keep_files(companion: Path, task: str, shows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The same pairs, each file with ``kept``: its copy in the companion. An agent writes the next attempt over the same
    file; without a copy the answer he already looked at would show the new picture. The same file twice is one copy."""
    if not shows:
        return []
    companion = Path(companion)
    roots, private = attachment_roots(companion)

    def held(ref: Dict[str, Any]) -> Dict[str, Any]:
        ref = {k: v for k, v in ref.items() if k not in ("stamp", "kept")}
        if ref["kind"] not in SEEN or ref["kind"] == "model" and PurePosixPath(ref["path"]).suffix.lower() not in WHOLE:
            return ref
        source = resolve_attachment(roots, private, ref.get("root", "product"), ref["path"])
        if source.stat().st_size > KEEP_BYTES:
            return ref
        folder = companion / _folder(task)
        folder.mkdir(parents=True, exist_ok=True)
        part, digest = folder / f"{uuid.uuid4().hex[:8]}.part", hashlib.sha256()
        try:
            with source.open("rb") as given, part.open("wb") as copy:  # counted while it is copied: the file may change under us
                for block in iter(lambda: given.read(1024 * 1024), b""):
                    digest.update(block)
                    copy.write(block)
            target = folder / digest.hexdigest()[:16] / source.name
            if not target.exists():
                target.parent.mkdir(exist_ok=True)
                os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)
        return {**ref, "kept": target.relative_to(companion).as_posix()}

    return [{**{side: held(pair[side]) for side in ("was", "now") if pair.get(side)}, **({"note": pair["note"]} if pair.get("note") else {})}
            for pair in shows]


def _code(ref: Optional[Dict[str, Any]]) -> Optional[str]:
    """The code of what is in a held file; the same for two files with one content."""
    return ref["kept"].split("/")[2] if ref and ref.get("kept") else None


def forget_files(companion: Path, task: str) -> None:
    """Copies of the last ``KEPT`` attempts stay; those of older ones go, and so do copies no answer was made with."""
    from .work import work_state
    folder = Path(companion) / _folder(task)
    if not folder.is_dir():
        return
    attempts = (work_state([e for e in ch.read_events(Path(companion)) if e.get("target") == task]).get(task) or {}).get("attempts") or []
    held = {_code(f) for a in attempts[-KEPT:] for f in _sides(a.get("shows"))}
    for copy in folder.iterdir():
        if copy.is_dir() and re.fullmatch(r"[0-9a-f]{16}", copy.name) and copy.name not in held:
            shutil.rmtree(copy, ignore_errors=True)


@lru_cache(maxsize=32)
def _said_in(path: str, _mtime: int, _size: int, at: Tuple[int, ...]) -> Dict[int, Dict[str, Any]]:
    from .documents import _decode, _fenced, _lines, block_range
    lines = _lines(_decode(Path(path).read_bytes())[0])
    code, out = _fenced(lines), {}
    for line in at:
        start, end, kind = block_range(lines, line - 1, code)
        words = waiting_words(lines[start:end]) if kind != "document" else None
        if words:
            out[line] = words
    return out


def _settled(events: Iterable[Dict[str, Any]]) -> Tuple[Dict[Tuple[str, str], Dict[str, Any]], Dict[Tuple[str, Optional[str]], str]]:
    """(his decision about the words of a task, words that stood beside an answer he has decided about)."""
    decided: Dict[Tuple[str, str], Dict[str, Any]] = {}
    over: Dict[Tuple[str, Optional[str]], str] = {}
    for e in events:
        task, ref = e.get("target"), str(e.get("ref") or "")
        if e["kind"] in ("take", "task_reopened"):
            over.pop((task, None), None)  # the work goes on: what is written now is new
            if e["kind"] == "task_reopened":  # he took the tick back, his «принято» with it
                for key in [k for k, d in decided.items() if k[0] == task and d["kind"] == "accept"]:
                    del decided[key]
                for key in [k for k, kind in over.items() if k[0] == task and kind == "accept"]:
                    del over[key]
        elif e["kind"] not in ("accept", "return"):
            continue
        elif ref.startswith(SAID):
            decided[(task, ref)] = e
        elif "said_ref" in e:
            over[(task, e["said_ref"])] = e["kind"]
        elif e["kind"] == "accept":
            over[(task, None)] = "accept"  # accepted before such words were read at all
        else:
            over.pop((task, None), None)
    return decided, over


def said_answers(companion: Path, items: Sequence[Dict[str, Any]], events: Sequence[Dict[str, Any]], *,
                 files: bool = True) -> Dict[str, Dict[str, Any]]:
    """By task: what the project's list says about waiting for the owner, and what he has decided about it. ``items``
    are the open tasks of the list with their lines. Without ``files`` the files the words name are not looked for."""
    root, rel = ch._canonical(Path(companion))
    open_items = [i for i in items if i.get("status") != "done" and not i.get("cancelled") and i.get("line")]
    if root is None or not open_items:
        return {}
    source = Path(root) / rel
    try:
        info = source.stat()
        words = _said_in(str(source), info.st_mtime_ns, info.st_size, tuple(sorted({i["line"] for i in open_items})))
    except (OSError, ValueError):
        return {}
    if not words:
        return {}
    decided, over = _settled(events)
    folder = PurePosixPath(str(rel).replace("\\", "/")).parent.as_posix()
    roots, private = attachment_roots(companion)
    product = files and "product" in roots and Path(root).resolve() == Path(roots["product"]).resolve()
    out = {}
    for item in open_items:
        said = words.get(item["line"])
        if not said or (item["id"], said["id"]) in over or (item["id"], None) in over:
            continue
        named = [f for f in (_found(roots, private, folder, p) for p in said["paths"][:PAIRS * 2]) if f] if product else []
        event = decided.get((item["id"], said["id"]))
        out[item["id"]] = {"id": said["id"], "text": said["text"], "shows": pair_up(named),
                           "decision": decision_of(event) if event else None}
    return out


# ---- what an agent hands in ----------------------------------------------------------------------

def clean_words(name: str, value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > WORDS:
        raise ValueError(f"{name}: нужен текст не длиннее {WORDS} знаков")
    return value.strip() or None


def clean_shows(companion: Path, shows: Any, *, stage: bool = False) -> List[Dict[str, Any]]:
    """«Было → стало» of a result: up to a dozen pairs of files. ``now`` is a must, ``was`` is not: a new thing had none."""
    if not shows:
        return []
    if not isinstance(shows, (list, tuple)) or len(shows) > PAIRS:
        raise ValueError(f"shows: до {PAIRS} пар «было — стало»")
    out = []
    for pair in shows:
        if not isinstance(pair, dict) or not pair.get("now") or set(pair) - {"was", "now", "note"}:
            raise ValueError("shows: у каждой пары нужны now («стало») и, если было, was («было»); note — подпись")
        row: Dict[str, Any] = {}
        for side in ("was", "now"):
            if not pair.get(side):
                continue
            given = {"path": pair[side]} if isinstance(pair[side], str) else pair[side]
            ref = validate_files(companion, [given], stage=stage)[0]
            row[side] = {**{k: v for k, v in ref.items() if k != "note"}, "kind": kind_of(ref["path"])}
        note = clean_words("note", pair.get("note"))
        if note:
            row["note"] = note
        out.append(row)
    return out


def shows_of(files: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pictures, films and sounds among the files of a result, as things to look at at once."""
    look = [{**f, "kind": kind_of(f["path"])} for f in files if kind_of(f["path"]) in ("image", "video", "audio")]
    return [{**{side: {k: v for k, v in f.items() if k != "note"} for side, f in pair.items()},
             **({"note": pair["now"]["note"]} if pair["now"].get("note") else {})} for pair in pair_up(look)]


def handed_shows(companion: Path, task: str, shows: Any, files: Optional[Sequence[Dict[str, Any]]], *, stage: bool = False) -> List[Dict[str, Any]]:
    """What a result shows, held as it is now: the pairs the agent named, else the pictures among its files."""
    named = clean_shows(companion, shows, stage=stage)
    held = keep_files(companion, task, named or shows_of(files or []))
    for pair in held if named else []:
        if _code(pair.get("was")) and _code(pair["was"]) == _code(pair["now"]):
            forget_files(companion, task)
            raise ValueError(f"«Было» и «стало» — одно и то же: {pair['now']['path']}. Если работа записана поверх прежнего файла, "
                             "«было» возьми из копии прошлого ответа: её путь сказан при взятии задачи")
    return held


def attempt_of(event: Dict[str, Any]) -> Dict[str, Any]:
    """A handed-in result as one attempt of its task. Pictures and films among its files are shown at once, unless the
    agent said himself what to look at."""
    seen = {k: event[k] for k in ("changed", "checked", "left", "shows", "files", "link") if event.get(k)}
    files = [{**f, "kind": kind_of(f["path"])} for f in seen.get("files") or [] if isinstance(f, dict) and isinstance(f.get("path"), str)]
    if "shows" not in seen:
        seen["shows"] = shows_of(files)
    if files and seen["shows"]:
        shown = {(f.get("root"), f["path"]) for f in _sides(seen["shows"])}
        # An old result may name its files in plain words: such a line is no file on the screen, it stays in the list.
        seen["files"] = [f for f in seen["files"] if not isinstance(f, dict) or (f.get("root"), f.get("path")) not in shown]
    seen = {k: v for k, v in seen.items() if v}
    return {"id": event["id"], "at": event["at"], "agent": event["by"].removeprefix("agent:"), "from": "handed", "text": event["text"],
            **seen, "decision": None}


def said_attempt(event: Dict[str, Any]) -> Dict[str, Any]:
    """The words of the list the owner decided about: they are kept with his decision, the list goes on changing."""
    return {"id": event["ref"], "at": event["at"], "agent": None, "from": "said", "text": event.get("said_text") or "",
            **({"shows": event["said_shows"]} if event.get("said_shows") else {}), "decision": None}


def decision_of(event: Dict[str, Any]) -> Dict[str, Any]:
    return {"kind": event["kind"], "at": event["at"], "text": event["text"], **({"marks": event["marks"]} if event.get("marks") else {})}


# ---- the owner's decision ------------------------------------------------------------------------

def _clean_marks(raw: Any, shows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MARKS:
        raise ValueError(f"На картинках помещается до {MARKS} меток")
    out = []
    for mark in raw:
        if not isinstance(mark, dict) or not isinstance(mark.get("show"), int) or mark.get("side") not in ("was", "now"):
            raise ValueError("Метка на картинке описана неверно")
        pair = shows[mark["show"]] if 0 <= mark["show"] < len(shows) else {}
        shown = pair.get(mark["side"])
        if not shown:
            raise ValueError("Картинки, на которой стоит метка, в ответе нет")
        line, at = spots.stroke(mark.get("line")), mark.get("at")
        if at is not None and not (isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= at <= 86400):
            raise ValueError("Метка на картинке описана неверно")
        out.append({"show": mark["show"], "side": mark["side"], "file": shown["path"], "line": line, "place": spots.place(line),
                    **({"at": round(float(at), 3)} if at is not None else {}), **({} if pair.get("was") else {"alone": True}),
                    "text": clean_words("Метка", mark.get("text")) or "", "jpeg": spots.jpeg(mark["picture"]) if mark.get("picture") else None})
    return out


def marks_told(marks: Sequence[Dict[str, Any]], companion: Optional[Path] = None) -> str:
    """The marks in words for an agent, one line each."""
    lines = []
    for n, m in enumerate(marks or [], 1):
        moment = f", {m['at']:.2f} с" if "at" in m else ""
        picture = f" Картинка: {Path(companion) / m['picture'] if companion else m['picture']}" if m.get("picture") else ""
        side = "" if m.get("alone") else " на «было»" if m["side"] == "was" else " на «стало»"
        lines.append(f"Метка {n}{side} ({m['file']}{moment}; {m['place']}): {m['text'] or 'смотри картинку'}.{picture}")
    return "\n".join(lines)


def returned_words(state: Optional[Dict[str, Any]], companion: Optional[Path] = None) -> str:
    """What the owner said when he sent the last answer back; empty when he did not. ``state``: a task of ``work_state``."""
    last = ((state or {}).get("attempts") or [None])[-1]
    said = (last or {}).get("decision")
    if not said or said["kind"] != "return":
        return ""
    return "\n".join(x for x in (said["text"], marks_told(said.get("marks") or [], companion)) if x)


BLIND = ". Владелец решает глазами: если работу видно или слышно, сдай ответ ещё раз с shows («было → стало»)"
LONE = (". Снимки стоят у владельца по два рядом, без «было» и «стало»: пар ты не назвал. "
        "Если среди них есть «было», сдай ответ ещё раз с shows: [{\"was\": …, \"now\": …, \"note\": …}]")


def advice(shows: Any, files: Any, link: Optional[str]) -> str:
    """What to tell an agent whose answer the owner will hardly read by eye; empty when it is fine."""
    if shows or link and not files:
        return ""
    if not files:
        return BLIND
    named = [{"path": f} if isinstance(f, str) else f for f in files]
    return LONE if sum(not pair.get("was") for pair in shows_of(named)) > 1 else ""


def taken_words(companion: Path, task: str, agent: str, claim_id: str) -> str:
    """What an agent hears when he takes a task: his claim, how to answer, and what the owner sent back last time."""
    from .work import read_task_status
    state = read_task_status(companion, task)
    back = returned_words(state, companion)
    if back:  # his next «было» is what he showed last: he may have written over the file since
        last = [pair["now"]["kept"] for pair in state["attempts"][-1].get("shows") or [] if pair["now"].get("kept")]
        if last:
            back += "\nПрошлый ответ, как он был (для «было», корень companion): " + ", ".join(last)
    return (f"Claim {claim_id}; {task}: взята агентом {agent}. Закончишь — сдай ответ (report_result или buildbible report): "
            "«было → стало» в shows, что изменилось, что проверено, что осталось. Без ответа владелец видит только «в работе»."
            + (f"\nВладелец вернул прошлый ответ:\n{back}" if back else ""))


DECIDED = {"accept": "Этот ответ вы уже приняли", "return": "Этот ответ вы уже вернули на доработку"}


def _still_open(task: str, kind: str, ref: str) -> Callable[[List[Dict[str, Any]]], None]:
    """One answer is decided about once; what was accepted may still be sent back. Asked under the lock of the journal:
    a second window or a press sent twice must not turn his word over."""
    def check(events: List[Dict[str, Any]]) -> None:
        if ref.startswith(SAID):
            before = _settled(events)[0].get((task, ref))
        else:
            before = next((e for e in reversed(events) if e["kind"] in ("accept", "return") and e.get("target") == task and e.get("ref") == ref), None)
        if before and not (before["kind"] == "accept" and kind == "return"):
            raise Stale(f"{DECIDED[before['kind']]}.")
    return check


def decide(companion: Path, task: str, kind: str, ref: str, text: str = "", marks: Any = None, close: bool = False,
           seen: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """«Принять» or «На доработку» about the very answer the owner saw. ``close``: an accepted task is ticked in the
    project's list as well, which is his own button and nobody else's. ``seen``: stamps of the files he looked at, for
    words of the list, whose files are not copied before he decides."""
    companion = Path(companion)
    if kind not in ("accept", "return"):
        raise ValueError("Неизвестное решение")
    if not isinstance(ref, str) or not ref:
        raise ValueError("Не сказано, про какой ответ решение")
    said_words = text.strip() if isinstance(text, str) else ""
    if len(said_words) > 20000:
        raise ValueError("Слишком длинный текст")
    from .owner_lists import tasks_view
    item = next((i for i in tasks_view(companion)["items"] if i["id"] == task), None)
    said = (item or {}).get("said")
    if ref.startswith(SAID):
        if not said or said["id"] != ref:
            raise Stale("Текст задачи с тех пор изменился.")
        shows = said["shows"]
        if seen is not None and list(seen) != [f["stamp"] for f in _sides(shows)]:
            raise Stale("Картинки с тех пор изменились.")
        extra = {"said_text": said["text"], "task_title": item["title"]}
    else:
        from .work import work_state
        found = (work_state([e for e in ch.read_events(companion) if e.get("target") == task]).get(task) or {}).get("attempts") or []
        attempt = next((a for a in found if a["id"] == ref), None)
        if attempt is None:
            raise Stale("Этого ответа в журнале уже нет.")
        if attempt is not found[-1]:
            raise Stale("Агент уже сдал новый ответ.")
        shows = attempt.get("shows") or []
        extra = {"said_ref": said["id"] if said else ""}  # the same words in the list are settled by this decision too
    clean = _clean_marks(marks, shows)
    if kind == "return" and not said_words and not clean:
        raise ValueError("Напишите, что доделать, или поставьте метку на картинку")
    _still_open(task, kind, ref)(ch.read_events(companion))  # before anything is written; once more under the lock
    if ref.startswith(SAID):
        try:
            extra["said_shows"] = keep_files(companion, task, shows) or None
        except ValueError as exc:
            raise Stale(f"Картинки с тех пор изменились. {exc}") from None
    folder = _folder(task)
    kept, code = [], uuid.uuid4().hex[:10]
    for n, mark in enumerate(clean, 1):
        data = mark.pop("jpeg")
        if data:
            target = companion / folder / f"{code}-{n}.jpg"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            mark["picture"] = f"{folder}/{target.name}"
        kept.append(mark)
    words = said_words or ("Принято" if kind == "accept" else "Доделать по меткам на картинках")
    try:
        event = ch.record_owner_event(companion, kind, task, words, ref=ref, require_current_result=not ref.startswith(SAID),
                                      extra={**extra, "marks": kept or None}, check=_still_open(task, kind, ref))
    except ValueError:
        for mark in kept:  # nothing was decided: the pictures would lie there without a word about them
            if mark.get("picture"):
                (companion / mark["picture"]).unlink(missing_ok=True)
        forget_files(companion, task)
        raise
    forget_files(companion, task)
    note = None
    if kind == "accept" and close:
        from .documents import DocumentError, set_task_status
        try:
            set_task_status(companion, task, "done")
        except (DocumentError, ValueError, OSError) as exc:
            note = f"Принято. Отметить в списке не вышло: {exc}"
    return {"event": event, "note": note}
