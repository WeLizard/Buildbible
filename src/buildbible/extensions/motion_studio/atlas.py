"""An atlas of movements: a reference book drawn up beforehand — which movements there are, when each of them is needed
and what it is made of. The owner points at its folders (the connection ``motion-atlas``); the files are read where they
lie, nothing is copied and nothing is written there.

Two shapes of such a book are told apart by what is inside: sections of cards with pictures and variants (``sections`` →
``nodes`` → ``subnodes``) and a catalogue of modules with actions (``modules`` → ``actions``). Both become the same
sections of cards here, so the screen and an agent know one shape.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ...core.exceptions import InvalidPathOrIdentifierError
from ...storage.safe_io import safe_resolve_path

log = logging.getLogger(__name__)

RUNTIME = "motion-atlas"
FIELDS = [{"key": "dir", "label": "Папка атласа", "placeholder": "папка, где лежит файл атласа .json и его картинки"},
          {"key": "dir_2", "label": "Ещё одна папка атласа", "placeholder": "необязательно"}]
MOST_BYTES = 24 * 1024 * 1024  # a book is a few megabytes; anything bigger is not one
MOST_PICTURES = 40
MOST_FOUND = 40
SMALL, WIDE = 300, 960  # pixels across: a card in the sheet, an open card


def folders(runtimes: Dict[str, Dict[str, Any]]) -> List[Path]:
    kept = runtimes.get(RUNTIME) or {}
    return [Path(str(kept[f["key"]]).strip()) for f in FIELDS if str(kept.get(f["key"]) or "").strip()]


def _words(value: Any) -> str:
    return " ".join(str(value or "").split())


def _names(value: Any) -> List[str]:
    return [_words(v) for v in value if _words(v)] if isinstance(value, list) else []


def _card(raw: Dict[str, Any], statuses: Dict[str, str]) -> Dict[str, Any]:
    """A card of the book with pictures; its variants are cards too."""
    what, short = _words(raw.get("what")), _words(raw.get("short"))
    facts = [("Когда", raw.get("conditions")), ("Как устроено", raw.get("how")), ("Зачем", raw.get("why")), ("Смешивание", raw.get("blendLabel"))]
    return {"id": str(raw["id"]), "title": _words(raw.get("name")) or str(raw["id"]), "about": what or short, "picture": str(raw.get("image") or ""), "board": str(raw.get("storyboard") or ""),
            "state": statuses.get(str(raw.get("status")), ""), "facts": [[k, _words(v)] for k, v in facts if _words(v)], "clips": _names(raw.get("clips")),
            "next": [str(i) for i in [*(raw.get("next") or []), *(raw.get("crossNext") or [])]], "prev": [str(i) for i in [*(raw.get("prev") or []), *(raw.get("crossPrev") or [])]],
            "parts": [_card(p, statuses) for p in raw.get("subnodes") or [] if isinstance(p, dict) and p.get("id")]}


def _of_sections(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    statuses = {str(k): _words(v) for k, v in (raw.get("statuses") or {}).items()} if isinstance(raw.get("statuses"), dict) else {}
    return [{"id": str(s.get("id") or n), "title": _words(s.get("short") or s.get("title")), "about": _words(s.get("desc")),
             "cards": [_card(c, statuses) for c in s["nodes"] if isinstance(c, dict) and c.get("id")]}
            for n, s in enumerate(raw["sections"]) if isinstance(s, dict) and isinstance(s.get("nodes"), list)]


def _of_modules(raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    kinds = raw.get("kinds") if isinstance(raw.get("kinds"), dict) else {}
    methods = raw.get("methods") if isinstance(raw.get("methods"), dict) else {}
    out = []
    for n, m in enumerate(raw["modules"]):
        if not isinstance(m, dict) or not isinstance(m.get("actions"), list):
            continue
        told = [("Что участвует", m.get("body_scope")), ("Опоры", m.get("contacts")), ("Когда начинать", m.get("entry_guard")), ("Как выйти", m.get("exit_policy")),
                ("Частая ошибка", m.get("key_failure")), ("Как делают", "; ".join(_words(methods.get(k, k)).rstrip(".") for k in _names(m.get("methods"))))]
        facts = [[k, _words(v)] for k, v in told if _words(v)]
        # what sort a movement is (a loop, one time) is a fact of it, not a description: a way of making movements is told descriptions
        sort = lambda a: [["Вид", _words(kinds[a["kind"]])]] if _words(kinds.get(a.get("kind"))) else []  # noqa: E731
        out.append({"id": str(m.get("id") or n), "title": _words(m.get("name_ru") or m.get("name")), "about": _words(m.get("body_scope")),
                    "cards": [{"id": str(a["id"]), "title": _words(a.get("name_ru") or a.get("name")) or str(a["id"]), "about": "", "picture": "", "board": "", "state": "",
                               "facts": sort(a) + facts, "clips": _names(a.get("clip_bindings")), "next": [], "prev": [], "parts": []} for a in m["actions"] if isinstance(a, dict) and a.get("id")]})
    return out


@lru_cache(maxsize=32)
def _read(path: str, _stamp: Tuple[int, int]) -> Optional[Dict[str, Any]]:
    """One file as a book, or None when it is something else. Kept while the file stays as it is."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        log.info("Файл рядом с атласом не прочитан: %s", exc)
        return None
    if not isinstance(raw, dict):
        return None
    has = lambda key, inside: isinstance(raw.get(key), list) and any(isinstance(x, dict) and isinstance(x.get(inside), list) for x in raw[key])  # noqa: E731
    sections = _of_sections(raw) if has("sections", "nodes") else _of_modules(raw) if has("modules", "actions") else []
    if not sections:
        return None
    cards = {c["id"]: c for s in sections for card in s["cards"] for c in (card, *card["parts"])}
    return {"id": hashlib.sha256(path.encode("utf-8")).hexdigest()[:10], "path": path, "title": _words(re.sub(r"\s*\([^)]*\)\s*$", "", str(raw.get("title") or ""))) or Path(path).stem,
            "sections": sections, "cards": cards}


def books(dirs: Iterable[Path]) -> List[Dict[str, Any]]:
    found = []
    for folder in dirs:
        try:
            files = sorted(p for p in folder.glob("*.json") if p.is_file())
        except OSError:
            continue
        for path in files:
            stat = path.stat()
            book = _read(str(path), (stat.st_mtime_ns, stat.st_size)) if stat.st_size <= MOST_BYTES else None
            if book is not None and book["id"] not in {b["id"] for b in found}:
                found.append(book)
    return sorted(found, key=lambda b: not any(c["picture"] for c in b["cards"].values()))  # the one with pictures first


def status(runtimes: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """What the screen says of the atlas without reading it whole into the page."""
    dirs = folders(runtimes)
    lost = [str(d) for d in dirs if not d.is_dir()]
    found = books(d for d in dirs if d.is_dir())
    detail = ("Папка атласа не указана" if not dirs else f"Папка не найдена: {lost[0]}" if lost and not found else "В папке нет файла атласа" if not found
              else "; ".join(f"{b['title']}: {len(b['cards'])}" for b in found))
    return {"title": "Атлас движений", "ready": bool(found), "status": "ready" if found else "not_configured" if not dirs else "unavailable", "detail": detail,
            "runtime_key": RUNTIME, "runtime_fields": FIELDS, "books": [{"id": b["id"], "title": b["title"], "count": len(b["cards"])} for b in found]}


def listing(runtimes: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Every card in a line: enough to look through and to search; the whole card is read when it is opened."""
    line = lambda c: {"id": c["id"], "title": c["title"], "about": c["about"][:160], "picture": bool(c["picture"]), "state": c["state"]}  # noqa: E731
    return {"books": [{"id": b["id"], "title": b["title"], "count": len(b["cards"]),
                       "sections": [{"id": s["id"], "title": s["title"], "about": s["about"], "cards": [{**line(c), "parts": [line(p) for p in c["parts"]]} for c in s["cards"]]} for s in b["sections"]]}
                      for b in books(folders(runtimes))]}


def find(runtimes: Dict[str, Dict[str, Any]], query: Any) -> Dict[str, Any]:
    """Cards by words, for an agent: the whole listing is too long to read. All the words must be in the card."""
    words = [w for w in _words(query).casefold().split() if w]
    if not words:
        raise ValueError("Назови слова для поиска полем query: например «ходьба» или «сесть стул»")
    hits = [{"book": b["id"], "id": c["id"], "title": c["title"], "about": c["about"][:160]} for b in books(folders(runtimes)) for c in b["cards"].values()
            if all(w in f"{c['title']} {c['about']} {c['id']}".casefold() for w in words)]
    return {"found": len(hits), "cards": hits[:MOST_FOUND]}


def _find(runtimes: Dict[str, Dict[str, Any]], book: Any) -> Dict[str, Any]:
    found = next((b for b in books(folders(runtimes)) if b["id"] == book), None)
    if found is None:
        raise ValueError("Такого атласа нет: проверьте его папку в «Подключениях инструментов»")
    return found


def card(runtimes: Dict[str, Dict[str, Any]], book: Any, card_id: Any) -> Dict[str, Any]:
    b = _find(runtimes, book)
    one = b["cards"].get(str(card_id))
    if one is None:
        raise ValueError("Такого движения в атласе нет")
    near = lambda ids: [{"id": i, "title": b["cards"][i]["title"]} for i in dict.fromkeys(ids) if i in b["cards"]]  # noqa: E731
    parent = next((c for s in b["sections"] for c in s["cards"] if any(p["id"] == one["id"] for p in c["parts"])), None)
    return {**one, "picture": bool(one["picture"]), "board": bool(one["board"]), "next": near(one["next"]), "prev": near(one["prev"]), "of": {"id": parent["id"], "title": parent["title"]} if parent else None,
            "parts": [{"id": p["id"], "title": p["title"], "about": p["about"][:160], "picture": bool(p["picture"]), "state": p["state"]} for p in one["parts"]]}


def _shrunk(source: Path, across: int, cache: Optional[Path]) -> bytes:
    """A picture of the book small enough for the page; the originals are megabytes each."""
    stat = source.stat()
    kept = cache / f"{hashlib.sha256(f'{source}|{stat.st_mtime_ns}|{stat.st_size}|{across}'.encode('utf-8')).hexdigest()[:32]}.webp" if cache is not None else None
    if kept is not None and kept.is_file():
        return kept.read_bytes()
    from PIL import Image  # only here: the rest of the workshop does without it
    with Image.open(source) as image:
        image.draft("RGB", (across, across))
        image = image.convert("RGB")
        image.thumbnail((across, across * 2), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        image.save(out, "WEBP", quality=80)
    if kept is not None:
        try:
            cache.mkdir(parents=True, exist_ok=True)
            kept.write_bytes(out.getvalue())
        except OSError as exc:
            log.info("Картинка атласа не сохранена в кэш: %s", exc)
    return out.getvalue()


def pictures(runtimes: Dict[str, Dict[str, Any]], book: Any, ids: Any, wide: bool = False, board: bool = False, cache: Optional[Path] = None) -> Dict[str, Any]:
    """Pictures of cards as data addresses. One that cannot be read is simply not there."""
    b = _find(runtimes, book)
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ValueError("Назовите карточки списком")
    out: Dict[str, str] = {}
    for one in ids[:MOST_PICTURES]:
        name = (b["cards"].get(one) or {}).get("board" if board else "picture")
        if not name:
            continue
        try:
            data = _shrunk(safe_resolve_path(Path(b["path"]).parent, name), WIDE if wide else SMALL, cache)
        except (OSError, ValueError, ImportError, InvalidPathOrIdentifierError) as exc:
            log.info("Картинка атласа не показана: %s", exc)
            continue
        out[one] = "data:image/webp;base64," + base64.b64encode(data).decode("ascii")
    return {"pictures": out}
