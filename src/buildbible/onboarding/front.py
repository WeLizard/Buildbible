"""The card of a project on the main page: a picture it is known by, what it is and the newest thing made in it.

Nothing is stored here: the picture is the newest one handed to the owner that has the shape of a cover, else the first
of the project's own README, else one the project itself calls its cover or screenshot, else the newest a tool made. A
project without any keeps its sign.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import unquote

from . import now, viewer_files
from .changes import read_events, source_path

README = ("README.md", "README.ru.md", "Readme.md", "readme.md")
README_BYTES = 200_000
IN_TEXT = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)|<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)", re.IGNORECASE)
ELSEWHERE = re.compile(r"[a-z][a-z0-9+.-]*:|//|#", re.IGNORECASE)
SMALLEST = 160  # a side in pixels: a badge or a sign is not a cover
WIDE = (1.25, 2.8)  # the shape of a cover, not of an avatar, of a detail cut out or of a strip
FLAT = 10  # how little the light of a picture may differ: a mask or an empty sheet shows nothing
FRESH_S = 60  # the project's git history is asked no more often
LOOK_S = 3600  # nor its folder, for a picture by its name
TRIES = 40  # how many named files are looked for: the old ones may be gone
# What people call the picture of their project, best first.
CALLED = (("cover", "обложка"), ("hero", "banner", "poster", "баннер", "постер"), ("title", "splash", "заставка"),
          ("screenshot", "screenshots", "screens", "скриншот", "скриншоты"), ("preview", "превью"))
# Folders with somebody else's pictures, with waste and with halves of work.
ASIDE = frozenset({"scratch", "external", "externals", "vendor", "third_party", "dist", "build", "test", "tests", "tmp", "work",
                   "backup", "backups", "archive", "source", "sources", "generation"})

_kept: Dict[str, Tuple[Any, float, Dict[str, Any]]] = {}
_looked: Dict[str, Tuple[float, Optional[str]]] = {}


def _suits(path: Path, wide: bool) -> bool:
    from PIL import Image, ImageStat
    try:
        with Image.open(path) as picture:
            width, height = picture.size
            if min(width, height) < SMALLEST or (wide and not WIDE[0] <= width / height <= WIDE[1]):
                return False
            picture.draft("RGB", (64, 64))
            return ImageStat.Stat(picture.convert("RGB").resize((32, 32)).convert("L")).stddev[0] >= FLAT
    except Exception:  # noqa: BLE001 - a broken picture is no cover, whatever Pillow says about it
        return False


def _place(roots: Dict[str, Optional[Path]], root: str, path: str, wide: bool = False) -> Optional[Dict[str, str]]:
    folder = roots.get(root)
    if folder is None or not path.lower().endswith(now.PICTURES):
        return None
    try:
        file = viewer_files.resolve(folder, path, "file")
    except (OSError, ValueError):
        return None
    return {"root": root, "path": path} if _suits(file, wide) else None


def _named(file: Any) -> Tuple[str, str]:
    """A file of an answer or of a take: (root, path)."""
    if isinstance(file, dict):
        if file.get("kept"):
            return "companion", str(file["kept"])
        return str(file.get("root") or "product"), str(file.get("path") or "")
    text = str(file)
    return ("companion", text.removeprefix("companion:")) if text.startswith("companion:") else ("product", text)


def _shown(events: List[Dict[str, Any]]) -> Iterator[Tuple[Any, str, str]]:
    """Pictures handed to the owner, the newest first: (when, root, path)."""
    for event in reversed(events):
        if event["kind"] not in ("result", "step_submitted"):
            continue
        pairs = [p.get("now") for p in event.get("shows") or [] if isinstance(p, dict)]
        for file in [*filter(None, pairs), *(event.get("files") or [])]:
            root, path = _named(file)
            if path.lower().endswith(now.PICTURES):
                yield event.get("at"), root, path


def _from_readme(product: Optional[Path]) -> Iterator[str]:
    for name in README if product else ():
        try:
            with open(product / name, "rb") as file:
                text = file.read(README_BYTES).decode("utf-8", errors="replace")
        except OSError:
            continue
        for found in IN_TEXT.findall(text):
            path = found[0] or found[1]
            if not ELSEWHERE.match(path):
                yield unquote(path.split("?")[0].split("#")[0]).removeprefix("./")
        return


def _aside(part: str) -> bool:
    return part.startswith(("_", ".")) or part.lower() in ASIDE


def _rank(path: str) -> Optional[int]:
    """How surely the name says that this is the picture of the project; None when it does not."""
    *folders, name = path.split("/")
    if any(map(_aside, folders)):
        return None
    words = set(re.findall(r"[^\W\d_]+", " ".join([name.rsplit(".", 1)[0], *folders[-2:]]).lower()))
    return next((n for n, called in enumerate(CALLED) if words & set(called)), None)


def _by_name(product: Path, roots: Dict[str, Optional[Path]]) -> Optional[str]:
    """A picture the project calls its cover or screenshot: the surest name, then the nearest to its root, then the newest."""
    key, clock = str(product), time.monotonic()
    if key in _looked and clock - _looked[key][0] < LOOK_S:
        return _looked[key][1]
    try:
        top = [entry.name for entry in product.iterdir() if _aside(entry.name) and not entry.name.startswith(".")]  # the hidden are never entered
        files = viewer_files.find_kind(product, "image", limit=2000, seconds=1.5, skip=top)["files"]
    except (OSError, ValueError):
        files = []
    ranked = sorted((rank, row["path"].count("/"), n, row["path"]) for n, row in enumerate(files) if (rank := _rank(row["path"])) is not None)
    best = next((path for *_, path in ranked[:TRIES] if _place(roots, "product", path, wide=True)), None)
    _looked[key] = (clock, best)
    return best


def cover(companion: Path, events: List[Dict[str, Any]], at: datetime) -> Optional[Dict[str, str]]:
    try:
        product: Optional[Path] = source_path(companion, "product")
    except (OSError, ValueError, KeyError):
        product = None
    roots = {"product": product, "companion": companion}
    old = None
    for tried, (when, root, path) in enumerate(_shown(events)):
        fresh = (day := now._at(when)) is not None and day >= at - now.LATELY
        if tried >= TRIES or (not fresh and old):
            break
        found = _place(roots, root, path, wide=True)
        if found and fresh:
            return found
        old = old or found or _place(roots, root, path)  # of another shape: only when the project has no better one
    for path in _from_readme(product):
        if found := _place(roots, "product", path, wide=True):
            return found
    if product and (path := _by_name(product, roots)) and (found := _place(roots, "product", path)):
        return found
    for tried, event in enumerate(e for e in reversed(events) if e["kind"] == "job_preview"):
        if tried >= TRIES:
            break
        view = now._view(event)
        if view and (found := _place(roots, "companion", view, wide=True)):
            return found
    return old


@lru_cache(maxsize=1)
def _words() -> Dict[str, str]:
    from .wizard_catalog import load_catalog
    return {track: option.title for question in load_catalog().questions for option in question.options
            if len(option.effects.tracks) == 1 for track in option.effects.tracks}


def kinds(companion: Path, events: List[Dict[str, Any]]) -> List[str]:
    """What the project is, in the words of the wizard: «Игра», «Программа». Empty until its route is agreed."""
    from .route import _load_plan
    chosen = next((e for e in reversed(events) if e["kind"] == "route_set"), None)
    if chosen is None:
        return []
    try:
        tracks = _load_plan(companion, chosen["plan"])["track_ids"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [_words()[t] for t in tracks if t in _words()][:3]


def state(companion: Path, at: Optional[datetime] = None) -> Dict[str, Any]:
    """``news`` — the newest thing made (``now.MADE``, a result of a tool, a commit), None when it was long ago."""
    companion = Path(companion)
    try:
        stat = (companion / "events" / "events.jsonl").stat()
        stamp: Any = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        stamp = None
    key, clock = str(companion), time.monotonic()
    kept = _kept.get(key)
    if at is None and kept and kept[0] == stamp and clock - kept[1] < FRESH_S:
        return kept[2]
    today = at or datetime.now(timezone.utc)
    events = read_events(companion)
    made = [*now._commits(companion, today - now.LATELY, 1), *now._made(companion, events, today - now.LATELY, {})]
    made.sort(key=lambda row: now._at(row["at"]) or today - now.LATELY, reverse=True)
    news = {k: made[0].get(k) for k in ("kind", "title", "word", "at")} if made else None
    out = {"kinds": kinds(companion, events), "cover": cover(companion, events, today), "news": news}
    _kept[key] = (stamp, clock, out)
    return out
