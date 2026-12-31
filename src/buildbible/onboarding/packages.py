"""The package of a thing (V-140, О2): one kind of folder the sections of BuildBible hand to each other and to the engine.

``<companion>/packages/<thing>/v<N>/`` holds the files of the thing and ``package.json`` that says what each of them
is (its role), what made it, whose it is and what it measures. The roles are data: ``catalog/packages.json`` and
``packages/roles.json`` of the project.

A package is saved as a take of a step of the thing, and the owner's 👍 or 👎 on that take is the decision about the
package: there is no second acceptance. Version N is «the thing if this take is accepted»: the files of the approved
version with the new ones in their places. When another version was approved meanwhile, accepting puts the take's
files over it, as a further version; a saved version itself is never changed.

Files are kept for three versions: the approved one, the one approved before it and the first; while there are fewer,
the newest one too. Those that wait for a decision are kept besides. Older versions keep their ``package.json``, so the
history stays readable. Files that are in the companion already (outputs of jobs, assets) are hard links: a package
costs no second copy on the disk, and its files are only read.

One thing's packages are changed by one caller at a time (``locked``): a saving counts on the approved version it began
with, and the removal of old files must not meet a saving half done.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
import wave
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import islice
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from . import changes as ch
from . import conveyor, file_names, jobs, viewer_files
from .conveyor import ConveyorError
from .inspect_gltf import GltfError, image_size, inspect_gltf
from .latin import latin

log = logging.getLogger(__name__)

SCHEMA = "buildbible.package/1"
ROLES_SCHEMA = "buildbible.package-roles/1"
BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "packages.json"
ROLE_ID = re.compile(r"^[a-z][a-z0-9_]{0,31}(?:\.[a-z0-9_]{1,32}\*?|\.\*)?$")
PLACE = re.compile(r"^packages/(t-[0-9a-f]{8})/v(\d{1,6})/([^/\\:]{1,200})$")
REF = re.compile(r"^(t-[0-9a-f]{8})@(\d{1,6})/([^/\\:]{1,200})$")
PREFIX = jobs.PACKAGE_INPUT                 # an input of a job that is a file of a package: ``pack:<thing>@<version>/<file>``
AT_ONCE = conveyor.FILES_LIMIT   # files one take brings
OWN = "своё"
SIZE_TOLERANCE = 1.25            # the model's longest side and the card's differing more than this are pointed out
UNFINISHED = 3600                # a version folder without its package.json older than this was left by a crash
KEPT = 3                         # versions that keep their files, besides those that wait for a decision
LOCK_WAIT = 120.0                # seconds: another saving of the same thing may be copying large files
# The fields of a card (catalog/cards.json) a package is compared with.
SIZE_FIELD, REPEAT_FIELD = "size", "repeat"
_BY_TYPE = {"model": "mesh", "image": "preview", "audio": "sound", "video": "video"}


# ---------- roles ----------

def _role_problem(role: Any) -> Optional[str]:
    if not isinstance(role, dict) or not isinstance(role.get("id"), str) or not ROLE_ID.match(role["id"]):
        return f"id роли — латиница, цифры, «_» и одна точка: {role.get('id') if isinstance(role, dict) else role!r}"
    if not isinstance(role.get("title"), str) or not role["title"].strip():
        return f"роль {role['id']}: нужно название (title)"
    for key in ("files", "steps", "after", "tools", "kinds", "card_fields"):
        if not isinstance(role.get(key, []), list) or not all(isinstance(v, str) for v in role.get(key, [])):
            return f"роль {role['id']}: {key} — список строк"
    per_kind = role.get("tools_by_kind", {})
    if not isinstance(per_kind, dict) or any(
        not isinstance(tools, list) or not all(isinstance(tool, str) and tool for tool in tools)
        for tools in per_kind.values()
    ):
        return f"роль {role['id']}: tools_by_kind — список инструментов для каждого вида вещи"
    if not isinstance(role.get("many", False), bool) or not isinstance(role.get("names", {}), dict):
        return f"роль {role['id']}: many — да или нет, names — слова"
    return None


def _roles_of(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != ROLES_SCHEMA or not isinstance(data.get("roles"), list):
        raise ConveyorError(f"{path.name}: нужен документ {ROLES_SCHEMA} со списком roles")
    bad = [p for p in map(_role_problem, data["roles"]) if p]
    if bad:
        raise ConveyorError(f"{path.name}: {'; '.join(bad)}")
    return data["roles"]


@lru_cache(maxsize=1)
def _builtin() -> Tuple[Dict[str, Any], ...]:
    return tuple(_roles_of(BUILTIN))


def roles(companion: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The roles a file may have; those of the project first (a role of the same id replaces ours)."""
    own: List[Dict[str, Any]] = []
    path = Path(companion) / "packages" / "roles.json" if companion is not None else None
    if path is not None and path.is_file():
        try:
            own = _roles_of(path)
        except (OSError, ValueError) as exc:
            raise ConveyorError(f"Роли проекта не читаются: {exc}") from exc
    return own + [r for r in _builtin() if r["id"] not in {o["id"] for o in own}]


def role_of(table: Iterable[Dict[str, Any]], ident: Any) -> Optional[Dict[str, Any]]:
    """The role ``mesh`` or ``maps.normal`` (one of ``maps.*``) with its own title, or None."""
    if not isinstance(ident, str) or not ROLE_ID.match(ident) or ident.endswith("*"):
        return None
    table = list(table)
    for role in table:
        if role["id"] == ident:
            return {**role, "title": role["title"]}
    for role in table:
        stem = role["id"][:-1]
        if role["id"].endswith("*") and ident.startswith(stem) and len(ident) > len(stem):
            part = ident[len(stem):]
            return {**role, "id": ident, "title": f"{role['title']} {role.get('names', {}).get(part, part)}"}
    return None


def _rank(table: List[Dict[str, Any]], ident: str) -> int:
    """The place of a role in the lists: as in the catalog."""
    return next((i for i, role in enumerate(table) if role_of([role], ident)), len(table))


def applies_to(role, kind, steps):
    """Automatic links require a compatible card. An auxiliary role without steps can accompany any step."""
    return ("kinds" not in role or kind in role["kinds"]) and (
        not role.get("steps") or bool(steps.intersection(role["steps"]))
    )


def role_choices(table: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The roles to choose from: a role with a star is given as its known parts."""
    out = []
    for role in table:
        ids = [role["id"][:-1] + part for part in role.get("names", {})] if role["id"].endswith("*") else [role["id"]]
        if role["id"].endswith("*") and not ids:
            ids = [role["id"][:-1] + "1"]
        for ident in ids:
            found = role_of([role], ident)
            out.append({"id": ident, "title": found["title"], "files": role.get("files", []),
                        "steps": role.get("steps", []), "many": bool(role.get("many"))})
    return out


# ---------- where the versions lie ----------

def _home(companion: Path, thing_id: str) -> Path:
    if not isinstance(thing_id, str) or not conveyor.THING.match(thing_id):
        raise conveyor.NoThing(f"Нет вещи {thing_id}")
    return Path(companion) / "packages" / thing_id


def _folder(companion: Path, thing_id: str, number: int) -> Path:
    return _home(companion, thing_id) / f"v{int(number)}"


_held = threading.local()


@contextmanager
def locked(companion: Path, thing_id: str) -> Iterator[None]:
    """The packages of a thing are ours until the end of the block; the same thread may enter it again."""
    home = _home(companion, thing_id)
    mine = _held.__dict__.setdefault("things", set())
    key = str(home.resolve())
    if key in mine:
        yield
        return
    guard = ch.file_lock(home / ".lock", LOCK_WAIT)
    try:
        guard.__enter__()
    except TimeoutError:
        raise TimeoutError("Файлы этой вещи сейчас сохраняет кто-то ещё: повторите через минуту") from None
    mine.add(key)
    try:
        yield
    finally:
        mine.discard(key)
        guard.__exit__(None, None, None)


def numbers(companion: Path, thing_id: str) -> List[int]:
    """The versions that are saved whole, oldest first."""
    home = _home(companion, thing_id)
    if not home.is_dir():
        return []
    return sorted(int(p.name[1:]) for p in home.iterdir()
                  if re.fullmatch(r"v\d{1,6}", p.name) and (p / "package.json").is_file())


_manifests: Dict[str, Tuple[int, Dict[str, Any]]] = {}


def manifest(companion: Path, thing_id: str, number: int) -> Dict[str, Any]:
    path = _folder(companion, thing_id, number) / "package.json"
    try:
        stamp = path.stat().st_mtime_ns
        held = _manifests.get(str(path))
        if held is None or held[0] != stamp:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("schema") != SCHEMA or not isinstance(data.get("files"), list):
                raise ValueError("это не версия файлов вещи")
            if len(_manifests) > 2000:
                _manifests.clear()
            held = _manifests[str(path)] = (stamp, data)
        return held[1]
    except FileNotFoundError:
        raise ConveyorError(f"Нет версии {number} у вещи {thing_id}") from None
    except (OSError, ValueError) as exc:
        raise ConveyorError(f"Версия {number} вещи {thing_id} не читается: {exc}") from exc


def brief(companion: Path, thing_id: str, number: Optional[int]) -> Optional[Dict[str, Any]]:
    """What the list of things says about the approved package, or None: a broken file must not hide the list."""
    if not number:
        return None
    try:
        data = manifest(companion, thing_id, number)
    except ConveyorError:
        return {"version": number, "broken": True}
    return {"version": number, "files": len(data["files"]), "temporary": bool(data.get("temporary")),
            "ai": bool(data.get("ai")), "licenses": _licenses(data["files"])}


def _licenses(files: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """The conditions of what came from outside, each once."""
    out = {(f["license"], f.get("source") or ""): None for f in files if f.get("license") and f["license"] != OWN}
    return [{"license": license_, "source": source} for license_, source in out]


def ref_to(thing_id: str, number: int, name: str) -> str:
    return f"{PREFIX}{thing_id}@{number}/{name}"


def place(companion: Path, thing_id: str, number: int, name: str) -> str:
    """The file as the screens name it: ``companion:packages/<thing>/v<N>/<file>``."""
    return f"{conveyor.COMPANION}packages/{thing_id}/v{number}/{name}"


def _checked_file(companion: Path, thing_id: str, number: int, entry: Dict[str, Any]) -> Path:
    path = _folder(companion, thing_id, number) / entry["file"]
    if not path.is_file():
        raise ConveyorError(f"Файлы версии {number} уже убраны: хранятся текущая, прошлая и первая версии")
    if jobs.sha_file(path) != entry["sha256"]:
        raise ConveyorError(f"Файл {entry['file']} версии {number} изменился после сохранения: такая версия не годится, "
                            "сохраните новую")
    return path


def input_file(companion: Path, ref: str) -> Tuple[Path, Dict[str, Any]]:
    """A file of a package as an input of a job, checked by its content."""
    found = REF.match(str(ref)[len(PREFIX):])
    if not found:
        raise ConveyorError(f"Файл версии называют так: {PREFIX}t-xxxxxxxx@3/файл.glb")
    thing_id, number, name = found[1], int(found[2]), found[3]
    entry = next((f for f in manifest(companion, thing_id, number)["files"] if f["file"] == name), None)
    if entry is None:
        raise ConveyorError(f"В версии {number} вещи {thing_id} нет файла {name}")
    path = _checked_file(companion, thing_id, number, entry)
    return path, {"package": f"{thing_id}@{number}", "file": name, "role": entry["role"], "sha": entry["sha256"]}


# ---------- where a file came from ----------

@dataclass
class _Line:
    """What is known of the making of a file: by which operations, by a neural network or not, from which packages,
    and the files brought in by hand it is made of (a picture a tile was cut from), by their content.

    ``shown``: files brought in by hand that a network only looked at. Nobody is asked whose they are, but when it is
    known that they are a stranger's, his conditions go along. ``terms``: a stranger's conditions that came with the
    files of packages it was made from."""
    ai: bool = False
    made: List[Dict[str, Any]] = field(default_factory=list)
    needs: Dict[str, int] = field(default_factory=dict)
    roots: Dict[str, str] = field(default_factory=dict)
    shown: Dict[str, str] = field(default_factory=dict)
    terms: List[Dict[str, str]] = field(default_factory=list)

    def take(self, other: "_Line", *, roots: bool = True) -> None:
        self.ai = self.ai or other.ai
        self.made += [m for m in other.made if m not in self.made]
        for thing_id, number in other.needs.items():
            self.needs[thing_id] = max(number, self.needs.get(thing_id, 0))
        (self.roots if roots else self.shown).update(other.roots)
        self.shown.update(other.shown)
        self.terms += [t for t in other.terms if t not in self.terms]

    def outside(self, known: Dict[str, Dict[str, str]]) -> List[Dict[str, str]]:
        """The conditions of strangers this file is under, as far as they are known."""
        said = self.terms + [known[sha] for sha in (*self.roots, *self.shown) if sha in known]
        return [t for i, t in enumerate(said) if t.get("license") and t["license"] != OWN and t not in said[:i]]


@dataclass
class _Source:
    ref: str
    path: Path
    name: str
    sha: str
    line: _Line
    role: Optional[str] = None      # what the operation that made it says it is
    job: Optional[str] = None
    told: bool = False              # that operation says what its results are: one it does not name is a report


class _Finder:
    """Looks sources up; the journal is read once for all of them."""

    def __init__(self, companion: Path, state_dir: Optional[Path] = None):
        self.companion, self.state_dir = Path(companion), state_dir
        self.events = ch.read_events(self.companion)

    def operation(self, name: Any) -> Optional[jobs.Operation]:
        try:
            return jobs.find_operation(str(name), self.state_dir)
        except (ValueError, OSError):
            return None

    def job(self, job: str) -> Dict[str, Any]:
        return jobs.job_from(self.companion, job, self.events)

    def job_line(self, job: str, seen: Tuple[str, ...] = ()) -> _Line:
        line = _Line()
        if job in seen or len(seen) > 40:
            return line
        try:
            state = self.job(job)
        except ValueError:  # its folder is gone: nothing more is known
            return line
        op = self.operation(state.get("operation"))
        for given in (state.get("inputs") or {}).values():
            # a network makes a new thing of what it was shown; anything else only changes the file it was given
            line.take(self.input_line(given, (*seen, job)), roots=not (op and op.ai))
        engine = (state.get("params") or {}).get("engine")
        line.ai = line.ai or bool(op and op.ai)
        line.made.append({"operation": state.get("operation"), **({"engine": engine} if isinstance(engine, str) else {})})
        return line

    def input_line(self, given: Any, seen: Tuple[str, ...]) -> _Line:
        if not isinstance(given, dict):
            return _Line()
        if given.get("card"):
            sha, path = given.get("sha"), given.get("path")
            if isinstance(sha, str) and isinstance(path, str) and path:
                return _Line(roots={sha: path})
            return _Line()
        if given.get("package"):
            thing_id, _, number = str(given["package"]).partition("@")
            line = _Line(needs={thing_id: int(number)} if number.isdigit() else {})
            try:
                entry = next((f for f in manifest(self.companion, thing_id, int(number or 0))["files"]
                              if f["sha256"] == given.get("sha")), {})
            except (ConveyorError, ValueError):
                entry = {}
            line.ai = bool(entry.get("ai"))
            if entry.get("license") and entry["license"] != OWN:
                line.terms.append({"license": entry["license"], "source": entry.get("source") or ""})
            return line
        if given.get("job"):
            return self.job_line(str(given["job"]), seen)
        if given.get("asset"):
            return self.asset_line(str(given["asset"]), str(given.get("sha") or ""), seen)
        return _Line()

    def asset_line(self, asset: str, sha: str, seen: Tuple[str, ...] = ()) -> _Line:
        try:
            meta = jobs.revision_meta(self.companion, asset, sha)
        except (ValueError, OSError):
            meta = {}
        origin = meta.get("origin") if isinstance(meta.get("origin"), dict) else {}
        if origin.get("job"):
            return self.job_line(str(origin["job"]), seen)
        packed = PLACE.match(str((origin.get("import") or {}).get("path") or ""))
        if packed and origin["import"].get("source") == "companion":  # opened from a package by a screen
            return self.input_line({"package": f"{packed[1]}@{packed[2]}", "sha": sha}, seen)
        return _Line(roots={sha: str((origin.get("import") or {}).get("path") or meta.get("name") or asset)})

    # -- one source by its name

    def all_of(self, ref: str) -> List[str]:
        """``job:<id>`` stands for every output of the job."""
        body = ref.partition(":")[2]
        if ref.startswith(jobs.JOB_INPUT) and "/" not in body:
            return [f"{jobs.JOB_INPUT}{body}/{name}" for name in self.job(body).get("outputs") or {}]
        return [ref]

    def find(self, ref: str, made_of: Iterable[str] = (), *, trusted: bool = True) -> _Source:
        """The file ``ref`` names. ``made_of``: what a file made by hand here (a clip corrected on the bench, a picture
        painted over) was made from; what is known of those is known of it, and nobody is asked whose it is. When one
        of those is not here any more, or the caller is not ``trusted`` to say so (an agent), it is asked all the same."""
        source = self._named(ref)
        made_of = [str(r) for r in made_of][:20]
        if made_of and not source.line.made and list(source.line.roots) == [source.sha]:
            line, all_here = _Line(), True
            for part in made_of:
                known = self.part_line(part)
                all_here = all_here and known is not None
                line.take(known or _Line())
            if not (trusted and all_here):
                line.take(source.line)
            source.line = line
        return source

    def part_line(self, ref: str) -> Optional[_Line]:
        """What is known of a file named by its place: ``companion:assets/…``, ``companion:jobs/…``, ``companion:packages/…``
        as the screens name them, or a source like any other. None: there is no such file here."""
        rest = ref.removeprefix(conveyor.COMPANION)
        packed, parts = PLACE.match(rest), rest.split("/")
        if packed:
            ref = ref_to(packed[1], int(packed[2]), packed[3])
        if ref.startswith(PREFIX):
            return self.input_line(input_file(self.companion, ref)[1], ())  # the thing rests on it, whatever made it
        if rest == ref:
            return self._named(ref).line
        asset = parts[0] == "assets" and len(parts) == 5 and parts[2] == "revs"
        if not asset and not (parts[0] == "jobs" and len(parts) >= 3):
            raise ConveyorError(f"Не знаю, откуда файл {rest}")
        path = (self.companion / rest).resolve()
        if not path.is_file() or not path.is_relative_to((self.companion / parts[0] / parts[1]).resolve()):
            return None
        return self.asset_line(parts[1], parts[3]) if asset else self.job_line(parts[1])

    def by_name(self, ref: str) -> str:
        """A file BuildBible keeps may be told by its place, ``companion:jobs/…``: the screens know it by that alone. Its name as a source."""
        if not ref.startswith(conveyor.COMPANION):
            return ref
        rest = ref.removeprefix(conveyor.COMPANION)
        packed, parts = PLACE.match(rest), rest.split("/")
        if packed:
            return ref_to(packed[1], int(packed[2]), packed[3])
        if len(parts) == 5 and parts[0] == "assets" and parts[2] == "revs":
            return f"asset:{parts[1]}@{parts[3]}"
        if len(parts) >= 3 and parts[0] == "jobs":
            for name, made in (self.job(parts[1]).get("outputs") or {}).items():
                if made.get("file") == "/".join(parts[2:]):
                    return f"{jobs.JOB_INPUT}{parts[1]}/{name}"
        raise ConveyorError(f"Не знаю, откуда файл {rest}")

    def _named(self, ref: str) -> _Source:
        ref = self.by_name(str(ref))
        kind, _, rest = ref.partition(":")
        if kind == "job":
            return self._job(rest)
        if kind == "asset":
            return self._asset(rest)
        if kind == "pack":
            path, pinned = input_file(self.companion, ref)
            line = self.input_line(pinned, ())
            thing_id, _, number = pinned["package"].partition("@")
            entry = next(f for f in manifest(self.companion, thing_id, int(number))["files"] if f["file"] == pinned["file"])
            line.made = [{"operation": o} for o in entry.get("made_with") or []]
            return _Source(ref, path, path.name, pinned["sha"], line, entry["role"], entry.get("job"))
        if kind == "card":
            from . import dossier_resources
            path, pinned = dossier_resources.input_file(self.companion, ref)
            line = self.input_line(pinned, ())
            return _Source(ref, path, path.name, pinned["sha"], line, pinned["role"], told=True)
        if kind == "product":
            from . import result_files  # lazy: it knows which folders are private and which names are secret
            roots, private = result_files.attachment_roots(self.companion)
            path = result_files.resolve_attachment(roots, private, "product", rest)
            if path.stat().st_size > jobs.IMPORT_LIMIT:
                raise ConveyorError(f"{path.name} больше {jobs.IMPORT_LIMIT // (1 << 20)} МБ")
            sha = jobs.sha_file(path)
            return _Source(ref, path, path.name, sha, _Line(roots={sha: rest}))
        raise ConveyorError(f"Файл называют так: job:<задание>/<выход>, asset:<имя>, product:<путь> или {PREFIX}…: {ref}")

    def _job(self, rest: str) -> _Source:
        body, _, sha = rest.partition("@")
        job, _, output = body.partition("/")
        state = self.job(job)
        made = (state.get("outputs") or {}).get(output) or {}
        path, _ = jobs.job_output_file(self.companion, f"{jobs.JOB_INPUT}{job}/{output}@{sha or made.get('sha') or ''}")
        op = self.operation(state.get("operation"))
        return _Source(f"{jobs.JOB_INPUT}{job}/{output}", path, path.name, made["sha"], self.job_line(job),
                       (op.roles.get(output) if op else None), job, bool(op and op.roles))

    def _asset(self, rest: str) -> _Source:
        """An asset as it is now, or the very version that is named: what a person has looked at goes into the card, not what came after it."""
        asset, _, sha = rest.partition("@")
        sha = sha or jobs.asset_state(self.companion, asset)["sha"]
        path = jobs._revision_file(self.companion, asset, sha)
        source = _Source(f"asset:{asset}@{sha}", path, path.name, sha, self.asset_line(asset, sha))
        origin = jobs.revision_meta(self.companion, asset, sha).get("origin") or {}
        if origin.get("job"):
            source.job = str(origin["job"])
            try:
                op = self.operation(self.job(source.job).get("operation"))
            except ValueError:
                op = None
            source.role = op.roles.get(str(origin.get("output"))) if op else None
        return source


# Whose the files brought in by hand are: asked once for a file, remembered by its content.

def _origins(companion: Path) -> Dict[str, Dict[str, str]]:
    known = ch._read_json(Path(companion) / "packages" / "origins.json", {})
    return known if isinstance(known, dict) else {}


def _remember_origins(companion: Path, roots: Iterable[str], terms: Dict[str, str]) -> None:
    path = Path(companion) / "packages" / "origins.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with ch.file_lock(path.with_suffix(".lock"), what="origins"):
        known = _origins(companion)
        for sha in roots:
            known[sha] = dict(terms)
        ch._write_json(path, known)


def _terms(line: _Line, known: Dict[str, Dict[str, str]]) -> Dict[str, str]:
    """The conditions of a file. Refuses when nobody said whose one of the files it is made of is."""
    for sha, name in line.roots.items():
        if sha not in known:
            raise ConveyorError(f"Скажите, чей файл {Path(name).name}: свой или со стороны (тогда — откуда и на каких условиях)")
    outside = line.outside(known)
    if not outside:
        return {"license": OWN, "source": ""}
    return {key: "; ".join(dict.fromkeys(t[key] for t in outside if t.get(key))) for key in ("license", "source")}


def whose(companion: Path, refs: Iterable[str], said: Any = None, *, state_dir: Optional[Path] = None) -> List[Dict[str, str]]:
    """The files these are made of that somebody has brought by hand and nobody has said yet whose they are: ``[{sha, name}]``. ``said`` —
    {sha: {origin, license, source}} — is the owner's answer about them: it is remembered, and they are not asked about again."""
    companion = Path(companion)
    if said is not None and not (isinstance(said, dict) and all(isinstance(v, dict) for v in said.values())):
        raise ConveyorError("Ответ, чьи это файлы: {sha: {origin, license, source}}")
    finder, known, roots = _Finder(companion, state_dir), _origins(companion), {}
    for ref in refs:
        roots.update(finder.find(ref).line.roots)
    for sha in [s for s in roots if s not in known and s in (said or {})]:
        terms = _given_terms(*(said[sha].get(k) or "" for k in ("origin", "license", "source")))
        if terms:
            _remember_origins(companion, [sha], terms)
            known[sha] = terms
    return [{"sha": sha, "name": Path(name).name} for sha, name in roots.items() if sha not in known]


def _given_terms(origin: str, license_: str, source: str) -> Optional[Dict[str, str]]:
    if origin not in ("", "own", "outside"):
        raise ConveyorError("Чьи файлы: own (свои) или outside (со стороны)")
    if not origin:
        return None
    if origin == "own":
        return {"license": OWN, "source": ""}
    license_, source = str(license_ or "").strip()[:300], str(source or "").strip()[:500]
    if not license_ or not source:
        raise ConveyorError("Для файлов со стороны нужны источник (адрес или имя) и лицензия")
    return {"license": license_, "source": source}


# ---------- measures and checks ----------

def measure(path: Path) -> Dict[str, Any]:
    """Numbers of a file read without any program: a glTF model, a picture, a WAV. Raises ``ConveyorError`` when the
    file is not what its name says."""
    ext, out = path.suffix.lower(), {}
    try:
        if ext in (".glb", ".gltf"):
            seen = inspect_gltf(path)
            out = {"triangles": seen["triangles"], "bones": seen["bones"],
                   "clips": [{"name": a["name"], "seconds": a["duration_s"]} for a in seen["animations"][:40]]}
            if seen["outside"]:
                raise ConveyorError(f"{path.name} держит свои части в соседних файлах ({', '.join(seen['outside'][:3])}): "
                                    "без них модель неполная. Сохраните её одним файлом .glb")
            if seen["bounds"]:
                out["size_m"] = seen["bounds"]["size"]
        elif ext == ".obj":
            with open(path, encoding="utf-8", errors="replace") as f:
                out["beside"] = next((line.split(maxsplit=1)[-1].strip()[:200] for line in islice(f, 2000)
                                      if line.startswith("mtllib")), None)
        elif viewer_files.kind_of(path.name) == "image":
            with open(path, "rb") as f:
                _, width, height = image_size(f.read(512 * 1024))
            if width and height:
                out["pixels"] = [width, height]
        elif ext == ".wav":
            with wave.open(str(path), "rb") as sound:
                out["seconds"] = round(sound.getnframes() / max(sound.getframerate(), 1), 2)
    except (GltfError, wave.Error, EOFError) as exc:
        if isinstance(exc, wave.Error) and "unknown format" in str(exc):
            return {}  # a WAV of floating point numbers: it plays, Python's reader does not know it
        raise ConveyorError(f"{path.name} не открывается: {exc}") from exc
    return {k: v for k, v in out.items() if v not in (None, [], 0)}


def _thousands(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def words(measures: Dict[str, Any]) -> str:
    """The numbers of a file in a few words."""
    out = []
    if measures.get("triangles"):
        out.append(f"треугольников {_thousands(measures['triangles'])}")
    if measures.get("size_m"):
        out.append(" × ".join(f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") or "0" for v in measures["size_m"]) + " м")
    if measures.get("bones"):
        out.append(f"костей {measures['bones']}")
    clips = measures.get("clips") or []
    if len(clips) == 1:
        out.append(f"{clips[0]['seconds']:g} с".replace(".", ","))
    elif clips:
        out.append(f"движений {len(clips)}")
    if measures.get("pixels"):
        out.append("{} × {} px".format(*measures["pixels"]))
    if measures.get("seconds"):
        out.append(f"{measures['seconds']:g} с".replace(".", ","))
    return ", ".join(out)


def _card_numbers(companion: Path, thing_id: str) -> Dict[str, Any]:
    """The size of the thing and the repeat of a material, as its card says."""
    from . import cards  # lazy: a card shows packages
    try:
        return cards.numbers_of(companion, thing_id, (SIZE_FIELD, REPEAT_FIELD))
    except (ValueError, OSError, KeyError) as exc:
        log.info("card of %s is not read for its package: %s", thing_id, exc)
        return {}


def _whole(files: List[Dict[str, Any]], card: Dict[str, Any]) -> Dict[str, Any]:
    """The numbers of the package as a whole: of its model and of its main picture."""
    out: Dict[str, Any] = {}
    model = next((f for r in ("mesh", "rig") for f in files if f["role"] == r), None)
    for key in ("size_m", "triangles", "bones") if model else ():
        if (model.get("measures") or {}).get(key):
            out[key] = model["measures"][key]
    color = next((f for f in files if f["role"] == "maps.basecolor"), None)
    repeat = card.get(REPEAT_FIELD)
    if color and isinstance(repeat, (int, float)) and repeat > 0 and (color.get("measures") or {}).get("pixels"):
        out["texel_per_m"] = round(color["measures"]["pixels"][0] / repeat)
    return out


def checks(files: List[Dict[str, Any]], card: Dict[str, Any], table: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What a program can say about the package. A failed one is a warning beside the 👍, it does not forbid it."""
    out = []
    whole = _whole(files, card)
    want = card.get(SIZE_FIELD)
    if whole.get("size_m") and isinstance(want, (list, tuple)) and any(isinstance(v, (int, float)) and v > 0 for v in want):
        have, limit = max(whole["size_m"]), max(v for v in want if isinstance(v, (int, float)))
        ok = 1 / SIZE_TOLERANCE <= have / limit <= SIZE_TOLERANCE
        say = [f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") for v in (have, limit)]
        out.append({"id": "size-vs-card", "ok": ok, "value": round(have, 3), "limit": round(limit, 3),
                    "text": f"Размер как в карточке: {say[0]} м" if ok else f"Модель {say[0]} м, а в карточке {say[1]} м"})
    for f in files:
        got = f.get("measures") or {}
        if got.get("beside"):
            out.append({"id": f"beside:{f['file']}", "ok": False,
                        "text": f"Материалы {f['file']} лежат в соседнем файле {got['beside']} и сюда не попали"})
        if f["file"].lower().endswith((".glb", ".gltf")):
            if f["role"] == "clip":
                out.append({"id": f"clip:{f['file']}", "ok": bool(got.get("clips")),
                            "text": "В файле движения есть движение" if got.get("clips") else f"В {f['file']} нет движения"})
            if f["role"] == "rig" and not got.get("bones"):
                out.append({"id": f"bones:{f['file']}", "ok": False, "text": f"В {f['file']} нет скелета"})
    newest = {f["role"]: f.get("since") or 0 for f in files}
    for f in files:
        for base in (role_of(table, f["role"]) or {}).get("after", []):
            if newest.get(base, 0) > (f.get("since") or 0):
                out.append({"id": f"older:{f['file']}", "ok": False,
                            "text": f"{f['title']} — из версии {f['since']}, а {role_of(table, base)['title'].lower()} новее: "
                                    f"версия {newest[base]}. Проверьте, что они подходят друг другу"})
    return out


# ---------- saving ----------

def _put(source: Path, target: Path, sha: str, *, link: bool) -> None:
    """A hard link, or a copy when the file is not ours or the disk cannot link; the content is checked."""
    if link:
        try:
            os.link(source, target)
            return
        except OSError:
            pass
    shutil.copyfile(source, target)
    if jobs.sha_file(target) != sha:
        raise ConveyorError(f"{source.name} изменился, пока его копировали: сохраните ещё раз")


def _name(stem: str, entry: Dict[str, Any], taken: Iterable[str]) -> str:
    role, said, ext = entry["role"], latin(entry.get("label") or "", "_")[:40], Path(entry["name"]).suffix.lower()
    part = role.partition(".")[2]
    if role.startswith(file_names.WORN):
        tail = "_".join(w for w in (said, "" if part == "mesh" else part) if w)
    else:
        tail = said or part or ("" if role == "mesh" else role)
    if part == "normal" and file_names.map_named(Path(entry["name"]).stem).down:
        tail += "_dx"   # whose green looks down is told by the name alone: it must not be lost with the old one
    base = f"{stem}_{tail}" if tail else stem
    name, n, taken = f"{base}{ext}", 2, {t.lower() for t in taken}
    while name in taken or name == "package.json":
        name, n = f"{base}_{n}{ext}", n + 1
    return name


def _write(companion: Path, thing: Dict[str, Any], base: Optional[int], new: List[Dict[str, Any]], **about: Any) -> int:
    """A new version: the files of ``base`` with ``new`` in their places. ``new``: the entries, each with its ``path``
    and ``name``; an entry with no ``since`` is of this version."""
    home = _home(companion, thing["id"])
    home.mkdir(parents=True, exist_ok=True)
    table = roles(companion)
    keep = []
    if base:
        steps = {e.get("step") for e in new}
        mine = {(e["role"], e.get("label") or "") for e in new}
        for f in manifest(companion, thing["id"], base)["files"]:
            if (f["role"], f.get("label") or "") in mine or (f["role"] == "preview" and f.get("step") in steps):
                continue  # replaced, or a picture of what is replaced
            keep.append({**f, "path": _checked_file(companion, thing["id"], base, f), "name": f["file"]})
    number = max([int(p.name[1:]) for p in home.iterdir() if re.fullmatch(r"v\d{1,6}", p.name)] or [0]) + 1
    while True:  # the folder is the claim on the number: two savings at once get two versions
        try:
            _folder(companion, thing["id"], number).mkdir()
            break
        except FileExistsError:
            number += 1
    folder = _folder(companion, thing["id"], number)
    stem = latin(thing["name"], "_")[:40].strip("_") or thing["id"]
    try:
        files, taken = [], {f["file"] for f in keep}
        for entry in keep + new:
            path = Path(entry["path"])
            row = {k: v for k, v in entry.items() if k not in ("path", "name", "copy")}
            if "file" not in row:
                row["file"] = _name(stem, entry, taken)
                taken.add(row["file"])
            row.setdefault("since", number)
            row["title"] = (role_of(table, row["role"]) or {"title": row["role"]})["title"]
            _put(path, folder / row["file"], row["sha256"], link=not entry.get("copy"))
            row["size"] = (folder / row["file"]).stat().st_size
            files.append(row)
        files.sort(key=lambda f: (_rank(table, f["role"]), f["file"]))
        card = _card_numbers(companion, thing["id"])
        data = {"schema": SCHEMA, "thing": thing["id"], "name": thing["name"], "kind": thing["kind"], "version": number,
                "from": base, "made_at": ch._now(), **about,
                "made_with": list(dict.fromkeys(o for f in files for o in f.get("made_with") or [])),
                "ai": any(f.get("ai") for f in files), "temporary": any(f.get("temporary") for f in files),
                "license": "; ".join(dict.fromkeys(f.get("license") or OWN for f in files)),
                "files": files, "measures": _whole(files, card),
                "needs": sorted({n for f in files for n in f.get("needs") or []}), "checks": checks(files, card, table)}
        ch._write_json(folder / "package.json", data)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return number


def _raw_thing(companion: Path, thing_id: str) -> Dict[str, Any]:
    spec = conveyor._require_spec(companion)
    thing = conveyor._live_things(ch.read_events(companion), spec).get(thing_id)
    if thing is None:
        raise conveyor.NoThing(f"Нет вещи {thing_id}")
    return thing


def _label(role: Dict[str, Any], row: Dict[str, Any], sha: str, base: List[Dict[str, Any]], used: Iterable[Tuple[str, str]]) -> str:
    """The name of one of several files of a role. A file nobody named stands beside those of the approved version; it
    takes the place of one of them when it has its name, when it is asked to (``replace``), or when it is the same file."""
    if not role.get("many"):
        return ""
    label = file_names.said(row.get("label"))
    if role["id"].startswith(file_names.WORN):
        if not label:
            raise ConveyorError(f"«{role['title']}»: впишите, что это за вещь — как она названа в карточке")
        return label   # one place each, as the maps of the thing itself
    taken = set(used)
    if not label and not row.get("replace"):
        same = next((f for f in base if f["role"] == role["id"] and f["sha256"] == sha), None)
        if same:
            label = same.get("label") or ""
        elif role["id"] != "preview":  # a picture goes with what its step made and is replaced with it
            taken |= {(f["role"], f.get("label") or "") for f in base}
    free, n = label, 2
    while (role["id"], free) in taken:
        free, n = f"{label} {n}".strip(), n + 1
    return free


def _handed_in(companion: Path, thing_id: str, step: Dict[str, Any], new: List[Dict[str, Any]], base: Optional[int],
               text: str) -> Optional[Dict[str, Any]]:
    """The take that waits on this step with just these files over the same approved version, or None: pressing «save»
    again, or accepting what an agent has handed in, does not make a second one."""
    last = conveyor.waits(step)
    if not last or not last.get("package") or text not in ("", last["note"]):
        return None
    try:
        data = manifest(companion, thing_id, last["package"])
        entries = [f for f in data["files"] if f["since"] == last["package"]]
        for f in data["files"]:
            _checked_file(companion, thing_id, last["package"], f)
    except ConveyorError:
        return None
    said = lambda rows: sorted((e["role"], e.get("label") or "", e["sha256"], e["license"], e["source"], e["temporary"], e["ai"]) for e in rows)  # noqa: E731
    return last if data.get("from") == base and said(entries) == said(new) else None


def _waiting(companion: Path, thing_id: str, step: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The files of the take that waits on this step, each with its ``path``; an empty list when nothing waits or they are gone."""
    last = conveyor.waits(step)
    if not last or not last.get("package"):
        return []
    return [{**f, "path": _checked_file(companion, thing_id, last["package"], f), "name": f["file"]}
            for f in manifest(companion, thing_id, last["package"])["files"] if f["since"] == last["package"]]


@jobs.changing_inputs
def save(companion: Path, by: str, thing_id: str, step_id: str, files: List[Dict[str, Any]], *, text: str = "",
         temporary: bool = False, ai: Optional[bool] = None, origin: str = "", license: str = "", source: str = "",
         accept: bool = False, with_waiting: bool = False, state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Save files as the next package of a thing and hand it in as a take of ``step_id``.

    ``files``: ``[{"from": ref, "role": role, "label": name of one of several, "replace": take the place of the approved
    file of that role and name, "made_from": refs of what a file made by hand here was made from}]``; a ref is
    ``job:<job>/<output>``, ``asset:<name>``, ``product:<path>`` or ``pack:<thing>@<version>/<file>``. ``origin`` (own or
    outside, then with ``license`` and ``source``) is needed when a file, or what it was made of, was brought in by hand
    and nobody said yet whose it is. ``accept``: the owner accepts it at once. ``with_waiting``: the files of the take that
    waits on this step go on into the new one, but for those whose place is taken: files brought one by one add up.

    Gives ``{version, take, thing, problem}``; ``problem``: why a package that is saved could not be accepted."""
    companion = Path(companion)
    if accept and by != "owner":
        raise PermissionError("Принять файлы вещи может только владелец")
    given = _given_terms(origin, license, source)
    if len(files) > AT_ONCE:
        raise ConveyorError(f"За один раз — не больше {AT_ONCE} файлов")
    with locked(companion, conveyor.thing(companion, thing_id)["id"]):
        return _save(companion, by, thing_id, step_id, files, text=text, temporary=temporary, ai=ai, given=given,
                     accept=accept, with_waiting=with_waiting, state_dir=state_dir)


def _save(companion: Path, by: str, thing_id: str, step_id: str, files: List[Dict[str, Any]], *, text: str, temporary: bool,
          ai: Optional[bool], given: Optional[Dict[str, str]], accept: bool, with_waiting: bool, state_dir: Optional[Path]) -> Dict[str, Any]:
    thing = conveyor.thing(companion, thing_id)
    step = next((s for s in thing["steps"] if s["id"] == step_id), None)
    if step is None:
        raise ConveyorError(f"У вещи «{thing['name']}» нет шага {step_id}")
    if step["state"] in conveyor.DONE and by != "owner":
        raise ConveyorError(f"Шаг «{step['title']}» уже закрыт. Чтобы переделать, владелец открывает его заново.")
    if not files:
        raise ConveyorError("Здесь нет файлов: выберите хотя бы один")
    known, base = _origins(companion), _raw_thing(companion, thing_id)["package"]
    approved = manifest(companion, thing_id, base)["files"] if base else []
    waiting = _waiting(companion, thing_id, step) if with_waiting else []
    finder, table = _Finder(companion, state_dir), roles(companion)
    new, asked, used = [], set(), set()
    for row in files:
        found = finder.find(str(row.get("from") or ""), row.get("made_from") or (), trusted=by == "owner")
        role = role_of(table, row.get("role") or found.role)
        if role is None:
            raise ConveyorError(f"{found.name}: выберите, что это за файл")
        if role.get("files") and viewer_files.kind_of(found.name) not in role["files"]:
            raise ConveyorError(f"{found.name} не подходит на роль «{role['title']}»")
        label = _label(role, row, found.sha, [*approved, *waiting], used)
        if (role["id"], label) in used:
            raise ConveyorError(f"«{role['title']}» у вещи {f'«{label}» ' if label else ''}одна: оставьте один файл")
        used.add((role["id"], label))
        unknown = [sha for sha in found.line.roots if sha not in known]
        terms = _terms(found.line, {**known, **{sha: given for sha in unknown if given}})
        asked.update(unknown)
        got = measure(found.path)
        new.append({"path": found.path, "name": found.name, "copy": found.ref.startswith("product:"),
                    "role": role["id"], **({"label": label} if label else {}), "sha256": found.sha,
                    "measures": got, "of": words(got), "step": step_id, "by": by,
                    "ai": found.line.ai if ai is None else bool(ai), "temporary": bool(temporary),
                    "made_with": [m["operation"] for m in found.line.made if m.get("operation")],
                    "engine": next((m["engine"] for m in reversed(found.line.made) if m.get("engine")), None),
                    "job": found.job, "license": terms["license"], "source": terms["source"],
                    "needs": [f"{t}@{n}" for t, n in sorted(found.line.needs.items()) if t != thing_id]})
    shown = any(e["role"] == "preview" for e in new)
    new += [{k: v for k, v in f.items() if k not in ("file", "since", "title", "size")} for f in waiting
            if (f["role"], f.get("label") or "") not in used and not (shown and f["role"] == "preview")]
    if len(new) > AT_ONCE:
        raise ConveyorError(f"Вместе с файлами, которые ждут решения, выходит больше {AT_ONCE}: сначала решите по ним")
    aside = all(e["role"].startswith(file_names.WORN) for e in new)   # nothing of the thing itself: its step is not decided by them
    if given and asked and by == "owner":  # what an agent says is written on the file, it is not the owner's answer
        _remember_origins(companion, asked, given)
    text = str(text or "").strip()[:conveyor.TEXT_LIMIT]
    take = _handed_in(companion, thing_id, step, new, base, text)
    if take:
        number, take_id = take["package"], take["id"]
    else:
        number = _write(companion, thing, base, new, by=by, step=step_id, note=text)
        try:
            if step["state"] in conveyor.DONE and not aside:
                conveyor.step_action(companion, by, thing_id, step_id, "reopen", f"новые файлы, версия {number}")
            own = [f for f in manifest(companion, thing_id, number)["files"] if f["since"] == number]
            take_id = conveyor.step_action(companion, by, thing_id, step_id, "submit", text, package=number,
                                           files=[place(companion, thing_id, number, f["file"]) for f in own],
                                           ai=any(f["ai"] for f in own), aside=aside)["id"]
        except BaseException:
            drop(companion, thing_id, number)
            raise
    # The take is handed in: from here on a trouble is told, it does not take the package back.
    problem = None
    try:
        _rest_on(companion, by, thing, {t for e in new for t in (n.partition("@")[0] for n in e["needs"])})
        if accept:
            conveyor.step_action(companion, "owner", thing_id, step_id, "accept", ref=take_id)
        else:
            trim(companion, thing_id)
    except (ValueError, OSError) as exc:
        log.warning("package %s of %s is saved, but: %s", number, thing_id, exc)
        problem = str(exc) if accept else None
    return {"version": number, "take": take_id, "thing": conveyor.thing(companion, thing_id), "problem": problem}


def _rest_on(companion: Path, by: str, thing: Dict[str, Any], needed: set) -> None:
    """What the files were made from, the thing rests on: a new version there marks it to be looked at again."""
    have = [u["id"] for u in thing["uses"]]
    for other in sorted(needed - set(have) - {thing["id"]}):
        try:
            conveyor.change_thing(companion, by, thing["id"], uses=[*have, other])
            have.append(other)
        except ConveyorError as exc:  # a circle, or the other thing is gone: the package names it anyway
            log.info("%s does not rest on %s: %s", thing["id"], other, exc)


# ---------- deciding ----------

def before_accept(companion: Path, thing: Dict[str, Any], number: int) -> Tuple[int, List[str]]:
    """The version that becomes the approved one when the take that brought ``number`` is accepted: itself, or a new
    one with its files over what was approved meanwhile; and the roles whose approved files it replaces with others.
    ``thing`` is as the journal says now."""
    data = manifest(companion, thing["id"], number)
    for f in data["files"]:
        _checked_file(companion, thing["id"], number, f)
    approved = thing["package"]
    if data.get("from") != approved and approved != number:
        folder = _folder(companion, thing["id"], number)
        new = [{**{k: v for k, v in f.items() if k not in ("file", "size", "title")}, "path": folder / f["file"],
                "name": f["file"]} for f in data["files"] if f["since"] == number]
        number = _write(companion, thing, approved, new, by="owner", step=data.get("step"), note=data.get("note", ""), merged=number)
    return number, _replaced(companion, thing["id"], approved, number)


def _replaced(companion: Path, thing_id: str, approved: Optional[int], number: int) -> List[str]:
    """The roles whose approved file is another one in the version ``number``: what was made of the old one is to be
    looked at again. A picture is nothing others are made of."""
    if not approved or approved == number:
        return []
    now = {(f["role"], f.get("label") or ""): f["sha256"] for f in manifest(companion, thing_id, number)["files"]}
    was = {(f["role"], f.get("label") or ""): f["sha256"] for f in manifest(companion, thing_id, approved)["files"]}
    return sorted({key[0] for key, sha in was.items() if key[0] != "preview" and now.get(key, sha) != sha})


def files_of(companion: Path, thing_id: str, take: Dict[str, Any]) -> List[str]:
    """The files a take brought, as they are named now: accepted over another approved version, they lie in the one
    that was made of both."""
    if take.get("approved") in (None, take["package"]):
        return take["files"]
    try:
        return [place(companion, thing_id, take["approved"], f["file"]) for f in manifest(companion, thing_id, take["approved"])["files"]
                if f["since"] == take["package"]]
    except ConveyorError:
        return take["files"]


def roles_kept(companion: Path, thing_id: str, take: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    """What the files a take brought are: ``{path: {role, label}}``; nothing for a take without a package."""
    out: Dict[str, Dict[str, str]] = {}
    for number in {n for n in (take.get("package"), take.get("approved")) if n}:
        try:
            out.update({place(companion, thing_id, number, f["file"]): {"role": f["role"], "label": f.get("label") or ""}
                        for f in manifest(companion, thing_id, number)["files"]})
        except ConveyorError:
            continue
    return out


def drop(companion: Path, thing_id: str, number: int) -> None:
    """Take back a version nobody was told about: the decision it was made for did not go through."""
    shutil.rmtree(_folder(companion, thing_id, number), ignore_errors=True)


def trim(companion: Path, thing_id: str) -> List[int]:
    """Remove the files of the versions that are not kept; their ``package.json`` stays. Returns their numbers."""
    have = numbers(companion, thing_id)
    if not have:
        return []
    thing = _raw_thing(companion, thing_id)
    approved = thing["approved"]
    keep = {approved[0] if approved else have[0], *approved[-1:], *[n for n in approved if n != approved[-1]][-1:]}
    if len(keep) < KEPT:
        keep.add(have[-1])
    keep |= {take["package"] for st in thing["steps"].values() for take in st["takes"]
             if take.get("package") and take["state"] == "cur" and st["state"] == "wait"}
    gone = []
    for number in have:
        if number in keep:
            continue
        for path in _folder(companion, thing_id, number).iterdir():
            if path.name != "package.json":
                try:
                    path.unlink()
                    gone.append(number)
                except OSError as exc:  # open in a viewer: the next saving tries again
                    log.info("a file of an old package stays: %s", exc)
    for path in _home(companion, thing_id).iterdir():
        if path.is_dir() and not (path / "package.json").is_file() and time.time() - path.stat().st_mtime > UNFINISHED:
            shutil.rmtree(path, ignore_errors=True)
    return sorted(set(gone))


# ---------- reading ----------

def view(companion: Path, thing_id: str, *, card_node=None, book=None) -> Dict[str, Any]:
    """Every version of the package of a thing, the newest first, with what happened to it."""
    companion = Path(companion)
    thing = conveyor.thing(companion, thing_id)
    thing_id = thing['id']
    raw = _raw_thing(companion, thing_id)
    titles = {s["id"]: s["title"] for s in thing["steps"]}
    table, card = roles(companion), _card_numbers(companion, thing_id)
    state: Dict[int, Dict[str, Any]] = {}
    for sid, st in raw["steps"].items():
        for take in st["takes"]:
            if take.get("package"):
                state[take["package"]] = {"state": take["state"], "take": take["id"], "comment": take["comment"]}
                if take.get("approved") not in (None, take["package"]):
                    state[take["package"]].update(state="merged", into=take["approved"])
                    state[take["approved"]] = {"state": "acc", "take": take["id"], "comment": ""}
    versions, names, have = [], {}, numbers(companion, thing_id)
    for number in reversed(have):
        if number not in state:  # saved, but the journal knows nothing of it
            continue
        data = manifest(companion, thing_id, number)
        folder = _folder(companion, thing_id, number)
        files = [{**f, "path": place(companion, thing_id, number, f["file"]), "ref": ref_to(thing_id, number, f["file"]),
                  "kind": viewer_files.kind_of(f["file"]), "new": f["since"] in (number, data.get("merged"))}
                 for f in data["files"]]
        for need in data["needs"]:
            names.setdefault(need.partition("@")[0], None)
        versions.append({**data, "files": files, "kept": all((folder / f["file"]).is_file() for f in data["files"]),
                         "checks": checks(data["files"], card, table) if number in (raw["package"], have[-1])
                         else data["checks"], "step_title": titles.get(data.get("step"), data.get("step")),
                         "licenses": _licenses(data["files"]), **state[number]})
    things = {t["id"]: t for t in conveyor.state(companion, milestone=False)["things"]} if names else {}
    for v in versions:
        v["needs"] = [_need(n, things) for n in v["needs"]]
    from .dossier_resources import linked_results
    from .resources import submissions, template_for
    known = ({"thing": thing_id, "role": f["role"], "sha": f["sha256"]} for v in versions for f in v["files"])
    derived = {}
    candidates = list(submissions(companion, {thing_id: raw["package"] or 0}, known, only=thing_id, derivatives=derived))
    return {"thing": thing_id, "resource_id": thing["resource_id"], "name": thing["name"], "current": raw["package"],
            "temporary": bool(thing.get("temp")), "missing": bool(thing.get("source_gone")), "versions": versions,
            "candidates": candidates, "derived": linked_results(card_node or (thing_id, thing.get("source")), derived, book),
            "template": template_for(thing, table),
            "roles": role_choices(table),
            "operations": _titles(o for v in versions for o in v["made_with"])}


def _need(need: str, things: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    thing_id, _, number = need.partition("@")
    other = things.get(thing_id)
    now = ((other or {}).get("package") or {}).get("version")
    return {"thing": thing_id, "version": int(number), "name": other["name"] if other else thing_id, "now": now,
            "newer": bool(now and now > int(number))}


def _titles(names: Iterable[str]) -> Dict[str, str]:
    return {name: jobs.title_of(name) for name in names}


def as_text(companion: Path, data: Dict[str, Any], only: int = 0) -> str:
    """The package for an agent: the version in force in full (or ``only``), the others in a line each."""
    lines = [f"{data['thing']} «{data['name']}» package {data['current'] or 'none approved'}"]
    words_of = {"acc": "approved", "cur": "waits for the owner", "rej": "returned", "old": "replaced by a newer take",
                "merged": "accepted as a part of a later version"}
    if template := data.get("template"):
        steps = " → ".join(step["id"] for step in template["steps"])
        lines.append(f'{template["kind"]} | {steps} | tools: {", ".join(template["tools"])}')
        if template["roles"]:
            lines.append("roles: " + ", ".join(template["roles"]))
    for c in data.get("candidates", []):
        lines.append(f"{c['state']} | {c['role']} | asset:{c['asset']}@{c['sha']} | base v{c['base']}")
    if not only:
        for f in data.get("derived", []):
            lines.append(f"{f.get('state', 'derived')} | {f['role'] or f['kind']} | {f['asset']}@{f['sha']}")
        for f in data.get("sources", []):
            lines.append(f"project source (not approved) | {f['role']} | {f['ref']} | {f['path']}")
    shown = only or data["current"] or (data["versions"][0]["version"] if data["versions"] else 0)
    for v in data["versions"]:
        state = words_of.get(v["state"], v["state"])
        if v["version"] != shown:
            lines.append(f"v{v['version']} {state} | step {v.get('step')}" + (f" | {v['comment'][:200]}" if v["comment"] else ""))
            continue
        flags = "".join(f" {w}" for w, on in (("ai", v["ai"]), ("temporary", v["temporary"]), ("files-removed", not v["kept"])) if on)
        lines.append(f"v{v['version']} {state}{flags} | step {v.get('step')} | made with {', '.join(v['made_with']) or '-'}"
                     f" | license {v['license']}" + (f" | {v['comment'][:400]}" if v["comment"] else ""))
        for f in v["files"]:
            lines.append(f"  {f['role']}: {f['ref']} | {f.get('of') or '-'} | v{f['since']}"
                         + (f" | {Path(companion) / f['path'].removeprefix(conveyor.COMPANION)}" if v["kept"] else ""))
        lines += [f"  needs {n['thing']}@{n['version']} «{n['name']}»" + (f" NEWER {n['now']}" if n["newer"] else "") for n in v["needs"]]
        lines += [f"  {'ok' if c['ok'] else 'WARN'} {c['text']}" for c in v["checks"]]
    return "\n".join(lines)


def index(companion: Path, *, things: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Every file of packages that can be given to a job or opened in a section: of the approved version of each thing
    and of the version that waits for a decision."""
    companion = Path(companion)
    out = []
    if things is None:
        things = conveyor.state(companion, milestone=False).get("things", [])
    for t in things:
        waits = [take["package"] for take in map(conveyor.waits, t["steps"]) if take and take.get("package")]
        seen = set()
        for number, state in [((t.get("package") or {}).get("version"), "approved")] + [(n, "waiting") for n in waits]:
            if not number:
                continue
            try:
                data = manifest(companion, t["id"], number)
            except ConveyorError:
                continue
            for f in data["files"]:
                identity = f["role"], f.get("label", ""), f["sha256"]
                if identity in seen or f["role"] == "preview":
                    continue
                seen.add(identity)
                out.append({"ref": ref_to(t["id"], number, f["file"]), "sha": f["sha256"], "thing": t["id"], "name": t["name"],
                            "thing_kind": t["kind"], "kind_title": t["kind_title"], "version": number, "state": state, "role": f["role"],
                            "title": f["title"], "label": f.get("label", ""), "file": f["file"], "of": f.get("of", ""),
                            "path": place(companion, t["id"], number, f["file"]), "kind": viewer_files.kind_of(f["file"])})
    return out


def _guess(source: _Source, table: List[Dict[str, Any]], got: Dict[str, Any], named: Optional[str]) -> Tuple[Optional[str], bool]:
    """What a file most likely is: what the operation that made it says, then its name (``named``), then what is in it; and whether
    anything told it — a picture of which nothing is known may be a map, a view or a drawing."""
    if source.role and role_of(table, source.role):
        return source.role, True
    kind = viewer_files.kind_of(source.name)
    if kind == "model" and got.get("clips") and not got.get("triangles"):
        return "clip", True
    if named and role_of(table, named) and not (named == "rig" and got and not got.get("bones")):
        return named, True
    if kind == "model" and got.get("bones"):
        return "clip" if got.get("clips") else "rig", True
    return _BY_TYPE.get(kind), kind != "image"


def plan(companion: Path, sources: List[Dict[str, Any]], *, state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """What would be saved, for the window that asks: each file with the role it most likely has, whose the files are
    if that is known, what they were made with and from. ``sources``: ``[{"from": ref, "made_from": [refs], "role": …, "label": …}]``, as in ``save``;
    a role of the sender goes before a guess. ``worn``: the name of the thing the character puts on that the file belongs to."""
    companion = Path(companion)
    finder, table, known = _Finder(companion, state_dir), roles(companion), _origins(companion)
    files, roots, needs, made, taken = [], {}, {}, [], set()
    refs = [finder.by_name(str(s["from"])) for s in sources[:AT_ONCE]]
    found = [(r, s, finder.find(r, s.get("made_from") or ())) for ref, s in zip(refs, sources) for r in finder.all_of(ref)][:60]
    named = file_names.roles_named({n: (source.name, viewer_files.kind_of(source.name)) for n, (_, _, source) in enumerate(found)},
                                   textures={n for n, (_, asked, _) in enumerate(found) if asked.get("worn")})
    for n, (ref, asked, source) in enumerate(found):
        made_of = asked.get("made_from") or ()
        try:
            got, problem = measure(source.path), None
        except ConveyorError as exc:
            got, problem = {}, str(exc)
        worn = str(asked.get("worn") or "").strip()
        role, told = (asked["role"], True) if asked.get("role") and role_of(table, asked["role"]) \
            else (file_names.role_worn(viewer_files.kind_of(source.name), named[n]), True) if worn else _guess(source, table, got, named[n])
        if ref not in refs and (role is None or (source.told and not source.role)):
            continue  # the whole job was asked about: its reports are nothing of the thing
        kind = role_of(table, role) if role else None
        first = (role, worn) not in taken
        taken.add((role, worn))
        files.append({"from": source.ref, "name": source.name, "sha": source.sha, "size": source.path.stat().st_size, "role": role, "known": told,
                      "kind": viewer_files.kind_of(source.name), "of": words(got), "problem": problem,
                      "on": bool(role and not problem and (first or role == "preview") and role != "mesh.high"),
                      "label": str(asked.get("label") or worn), "made_from": list(made_of), "ai": source.line.ai, "roots": list(source.line.roots),
                      "outside": source.line.outside(known),
                      "made_with": [m["operation"] for m in source.line.made if m.get("operation")],
                      "needs": list(source.line.needs),
                      "path": f"{conveyor.COMPANION}{source.path.relative_to(companion).as_posix()}"
                      if source.path.is_relative_to(companion) else source.ref,
                      "steps": (kind or {}).get("steps", [])})
        roots.update(source.line.roots)
        needs.update(source.line.needs)
        made += [m["operation"] for m in source.line.made if m.get("operation") and m["operation"] not in made]
    things = {t["id"]: t for t in conveyor.state(companion, milestone=False).get("things", [])}
    return {"files": files, "roles": role_choices(table),
            "roots": [{"sha": sha, "name": Path(name).name, "known": known.get(sha)} for sha, name in roots.items()],
            "made_with": [{"id": o, "title": t} for o, t in _titles(made).items()],
            "needs": [_need(f"{t}@{n}", things) for t, n in needs.items()],
            "for": next((f for f in (_meant_for(finder, r) for r in refs) if f in things), None)}


def _meant_for(finder: _Finder, ref: str) -> Optional[str]:
    """The thing a job was started for from its card."""
    if not ref.startswith(jobs.JOB_INPUT):
        return None
    try:
        return (finder.job(ref[len(jobs.JOB_INPUT):].partition("/")[0]).get("origin") or {}).get("thing")
    except ValueError:
        return None
