"""Projects that come with BuildBible to look at: one press puts a copy of one among the owner's projects.

``samples/<id>`` holds ``sample.json`` (the words for the page, when each file was made), ``product`` (the folder of the
project), ``companion`` (its route, tasks and journal) and ``marks`` (what the review board keeps about it in the Studio's own
folder). They name the two folders as ``{{product}}`` and ``{{companion}}``; a copy gets its own paths, and its days move so that
the work has just been done. ``pack`` makes such a folder out of a live project; a project built in one evening is spread over
the days it would have taken. A copy belongs to its owner: it is changed, taken off the list and thrown away like any other.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from . import depot
from .adopt import AdoptError, adopt_project

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
SCHEMA = "bb.sample/1"
WORDS = {".json", ".jsonl", ".md", ".txt", ".csv", ".yaml", ".yml"}  # files of a companion that may name folders and times
LEFT_OUT = {".lock", ".tmp", ".pyc"}
TIME = re.compile(r"\b20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})")
MARKS = "review_*"  # the stores of the review board in <state>/workbench: <store>/<project>.json and pictures in <store>/<project>/
PAUSE = 90.0  # seconds: what was done closer together belongs to one piece of work
WORKDAY = (7, 9)  # hours of UTC: the first one and how many follow


def _read(sample: Path) -> Dict[str, Any]:
    told = json.loads((sample / "sample.json").read_text(encoding="utf-8"))
    if told.get("schema") != SCHEMA:
        raise ValueError(f"{sample.name}: нужна схема {SCHEMA}")
    return {**told, "id": sample.name}


def listed(projects: List[Dict[str, Any]] = ()) -> List[Dict[str, Any]]:
    """What can be put in place, and under which id it already is there. ``projects``: ``{"id", "name", "root"}``."""
    ids = {p["id"] for p in projects}
    found = [_read(p.parent) for p in sorted(SAMPLES.glob("*/sample.json"))]
    return [{**{k: s[k] for k in ("id", "title", "about")}, "project": s["project"] if s["project"] in ids else None} for s in found]


def _each_text(folder: Path):
    """Every file that may name a folder or a time. One that is named by the hash of its content stays as it is."""
    for file in sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in WORDS):
        body = file.read_bytes()
        if hashlib.sha256(body).hexdigest() != file.stem:
            yield file, body.decode("utf-8")


def _instant(said: str) -> float:
    return datetime.fromisoformat(said.replace("Z", "+00:00")).timestamp()


def _retimed(text: str, new: Callable[[float], float]) -> str:
    """The text with every time in it changed; each keeps its zone and the number of its digits."""
    def other(match: "re.Match[str]") -> str:
        said = match.group()
        ending = "Z" if said.endswith("Z") else said[-6:]
        when = datetime.fromtimestamp(new(_instant(said)), datetime.fromisoformat(said.replace("Z", "+00:00")).tzinfo)
        digits = len(said[:-len(ending)].partition(".")[2])
        return when.strftime("%Y-%m-%dT%H:%M:%S") + (f".{when.microsecond:06d}"[:digits + 1] if digits else "") + ending
    return TIME.sub(other, text)


def _spread(times: Iterable[float], days: int) -> Callable[[float], float]:
    """Pieces of work in their order over ``days`` working days; inside a piece everything keeps its distance."""
    pieces: List[List[float]] = []
    for t in sorted(set(times)):
        if pieces and t - pieces[-1][-1] <= PAUSE:
            pieces[-1].append(t)
        else:
            pieces.append([t])
    last = datetime.fromtimestamp(pieces[-1][-1], timezone.utc).replace(hour=WORKDAY[0], minute=0, second=0, microsecond=0)
    share, starts, free = days / len(pieces), {}, 0.0
    for n, piece in enumerate(pieces):
        day, part = divmod(n * share, 1)
        start = max((last - timedelta(days=days - 1 - day)).timestamp() + part * WORKDAY[1] * 3600 + 60 * (n * 7 % 13), free)
        free = start + piece[-1] - piece[0] + PAUSE
        starts.update({t: start + t - piece[0] for t in piece})
    return starts.__getitem__


def _free(state_dir: Path, home: Path, title: str) -> Path:
    for n in range(1, 100):
        product = home / (title if n == 1 else f"{title} {n}")
        if not product.exists() and not depot.companion_for(state_dir, product).exists():
            return product
    raise ValueError(f"В папке {home} уже слишком много копий примера")


def install(state_dir: Path, db_path: Path, sample_id: str, projects: List[Dict[str, Any]], home: Callable[[], Path]) -> str:
    """The id of the project. A sample that is already connected is not copied again."""
    known = {s["id"]: s for s in listed(projects)}
    if sample_id not in known:
        raise ValueError(f"Нет такого примера: {sample_id}")
    if known[sample_id]["project"]:
        return known[sample_id]["project"]
    source = SAMPLES / sample_id
    told = _read(source)
    product = _free(state_dir, home(), told["folder"])
    companion = depot.companion_for(state_dir, product)
    shift = (datetime.now(timezone.utc) - datetime.fromisoformat(told["made_at"])).days * 86400  # whole days, down: working hours stay so, nothing is of tomorrow
    marks: List[Path] = []

    def own(folder: Path) -> None:
        for file, text in _each_text(folder) if folder.is_dir() else ():
            new = _retimed(text, lambda t: t + shift).replace("{{product}}", product.as_posix()).replace("{{companion}}", companion.as_posix())
            if new != text:
                file.write_text(new, encoding="utf-8", newline="")

    try:
        shutil.copytree(source / "product", product, copy_function=shutil.copyfile)
        for rel, made in told["files"].items():  # a mark is about the file it was put on, not about a later one
            os.utime(product / rel, (made + shift, made + shift))
        shutil.copytree(source / "companion", companion, copy_function=shutil.copyfile)
        own(companion)
        for thing in sorted((source / "marks").glob("*/*")):
            place = Path(state_dir) / "workbench" / thing.parent.name / thing.name
            if place.exists():
                continue  # his own marks, from an earlier copy
            place.parent.mkdir(parents=True, exist_ok=True)
            marks.append(place)
            if thing.is_dir():
                shutil.copytree(thing, place, copy_function=shutil.copyfile)
            else:
                text = thing.read_text(encoding="utf-8")
                place.write_text(_retimed(text, lambda t: t + shift).replace("{{product}}", product.as_posix()).replace("{{companion}}", companion.as_posix()),
                                 encoding="utf-8", newline="")
        return adopt_project(product, companion, name=told["title"], db_path=db_path)["project_id"]
    except (OSError, AdoptError, ValueError, KeyError) as exc:
        for made_now in (product, companion, *marks):  # all were made a moment ago by this very call
            shutil.rmtree(made_now, ignore_errors=True) if made_now.is_dir() else made_now.unlink(missing_ok=True)
        raise ValueError(f"Поставить пример не получилось: {exc}") from exc


def _leave_out(companion: Path) -> None:
    """What a newcomer's Studio finds out by itself: the reading of a map, which hangs on the sum of its file, and the skills and
    programs the wizard has seen on the computer of the owner."""
    for made in (*companion.glob("world/*/out"), *companion.glob("world/*/.incoming")):
        shutil.rmtree(made)
    setup = companion / "studio/setup.json"
    if setup.is_file():
        said = json.loads(setup.read_text(encoding="utf-8"))
        if (said.get("assembled") or {}).pop("shelves", None) is not None:
            setup.write_text(json.dumps(said, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def pack(product: Path, companion: Path, target: Path, *, title: str, about: str, state_dir: Optional[Path] = None, days: int = 0) -> Dict[str, Any]:
    """Make ``target`` (``samples/<id>``) out of a live project. ``state_dir``: the Studio it lives in, for the marks of the board.
    ``days``: over how many days to spread the work. Refuses when a path of this computer would leave with it."""
    product, companion = Path(product).resolve(), Path(companion).resolve()
    project = json.loads((companion / ".buildbible/project.json").read_text(encoding="utf-8"))["id"]
    if target.exists():
        shutil.rmtree(target)
    unwanted = shutil.ignore_patterns(".git", "__pycache__", *(f"*{s}" for s in LEFT_OUT))
    shutil.copytree(product, target / "product", ignore=unwanted, copy_function=shutil.copyfile)
    shutil.copytree(companion, target / "companion", ignore=unwanted, copy_function=shutil.copyfile)
    _leave_out(target / "companion")
    for thing in sorted((Path(state_dir) / "workbench").glob(f"{MARKS}/{project}*")) if state_dir else ():
        if thing.is_dir():
            shutil.copytree(thing, target / "marks" / thing.parent.name / thing.name, copy_function=shutil.copyfile)
        elif thing.stem == project:
            (target / "marks" / thing.parent.name).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(thing, target / "marks" / thing.parent.name / thing.name)
    made = {p.relative_to(target / "product").as_posix(): (product / p.relative_to(target / "product")).stat().st_mtime
            for p in sorted((target / "product").rglob("*")) if p.is_file()}
    names = sorted(((product, "{{product}}"), (companion, "{{companion}}")), key=lambda p: -len(str(p[0])))
    texts = {file: text for part in ("companion", "marks") if (target / part).is_dir() for file, text in _each_text(target / part)}
    times = [_instant(m) for text in texts.values() for m in TIME.findall(text)]
    if not times:
        raise ValueError("В спутнике нет ни одного времени: это не проект, в котором работали")
    new = _spread([*times, *made.values()], days) if days else float
    for file, text in texts.items():
        for folder, token in names:
            for way in (str(folder).replace("\\", "\\\\"), str(folder), folder.as_posix()):
                text = text.replace(way, token)
        text = re.sub(r"(\{\{(?:product|companion)\}\})((?:\\{1,2}[^\\\"'`\s<>|:*?]+)+)", lambda m: m[1] + re.sub(r"\\+", "/", m[2]), text)
        file.write_text(_retimed(text, new), encoding="utf-8", newline="")
    ours = {way for root in (product.parent, companion.parent) for way in (str(root), root.as_posix(), str(root).replace("\\", "\\\\"))}
    left = [p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file() and any(w.encode("utf-8") in p.read_bytes() for w in ours)]
    if left:
        shutil.rmtree(target)
        raise ValueError("В этих файлах остался путь этого компьютера: " + ", ".join(left[:8]))
    told = {"schema": SCHEMA, "title": title, "about": about, "folder": product.name, "project": project,
            "made_at": datetime.fromtimestamp(max(map(new, times)), timezone.utc).isoformat(), "files": {rel: round(new(t), 3) for rel, t in made.items()}}
    (target / "sample.json").write_text(json.dumps(told, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return told
