"""One base of the agents' skills (V-111, part 6): every copy of a skill on this computer, which copy is
the main one, and bringing the others to it.

Agent programs keep skills in folders of their own (``toolbelt.user_skill_roots``): the same skill lies
in two or three of them and the copies drift apart. Here:

* **Copies.** A skill is a folder with ``SKILL.md``; its copies are the folders of the same name in the
  client folders. A copy that is a link or junction leads somewhere else (another copy, a repository of
  the owner's): it can be the main copy, but it is never written.
* **The main copy.** The owner's choice (``<state>/skills.json``); until he chooses, the most recently
  changed copy. A skill of BuildBible itself has no choice: its main copy is BuildBible's own source,
  installed the way ``agent_setup`` installs it.
* **Bringing copies to the main one** happens only by the owner's word. Every copy that is about to be
  overwritten is first kept whole in ``<state>/skill-backups/<skill>/<when>/`` (the last three times),
  and ``restore`` puts such a time back (keeping what it replaces the same way). What is not part of a
  skill's text — ``.git``, ``node_modules``, ``__pycache__``, links inside the folder — is neither compared,
  nor copied, nor removed.
* **For agents** — a short catalog first (a name and one line per skill, the MCP servers of the project)
  and one skill read in full by name (``catalog``, ``read``): they load only what the task needs.

Nothing here runs a skill or reads anything but the skill folders.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import agent_setup as setup
from . import toolbelt

SCHEMA = "buildbible.skill-base/1"
FILE = "skills.json"
BACKUPS = "skill-backups"
KEEP = 3
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
STAMP = re.compile(r"^\d{8}-\d{6}(?:-\d{1,3})?$")
SKIP = {"__pycache__", ".git", "node_modules", ".DS_Store"}
LIMIT_FILES = 3000
LIMIT_BYTES = 64 * 1024 * 1024
READ_LIMIT = 120 * 1024

_lock = threading.Lock()
_digests: Dict[str, Tuple[tuple, str]] = {}  # copy folder -> (what its files looked like, digest)


def _linked(path: Path) -> bool:
    try:
        return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())
    except OSError:
        return True


def _skipped(folder: str, names: List[str]) -> List[str]:
    """What is not part of the skill's text: tool folders and links inside it."""
    return [n for n in names if n in SKIP or _linked(Path(folder) / n)]


def _files(folder: Path) -> List[Tuple[str, Path]]:
    out: List[Tuple[str, Path]] = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in _skipped(root, dirs))
        for name in sorted(set(names) - set(_skipped(root, names))):
            path = Path(root) / name
            out.append((path.relative_to(folder).as_posix(), path))
            if len(out) > LIMIT_FILES:
                return out
    return out


def _digest(folder: Path) -> Dict[str, Any]:
    """What the copy holds: a digest of its files (names and contents), its newest change and its size.
    A folder too big to read whole is compared by its SKILL.md only, and says so."""
    stats = []
    for rel, path in _files(folder):
        try:
            st = path.stat()
        except OSError:
            continue
        stats.append((rel, st.st_mtime_ns, st.st_size))
    shape = tuple(stats)
    newest = max((s[1] for s in stats), default=0) / 1e9
    size = sum(s[2] for s in stats)
    partial = size > LIMIT_BYTES or len(stats) > LIMIT_FILES
    known = _digests.get(str(folder))
    if known and known[0] == shape:
        digest = known[1]
    else:
        h = hashlib.sha1()
        for rel, _, _ in [s for s in stats if s[0] == "SKILL.md"] if partial else stats:
            h.update(rel.encode("utf-8") + b"\0")
            try:
                h.update((folder / rel).read_bytes())
            except OSError:
                h.update(b"?")
        digest = h.hexdigest()
        _digests[str(folder)] = (shape, digest)
    return {"digest": digest, "changed": newest, "files": len(stats), "partial": partial}


def _own(name: str) -> Optional[str]:
    """SKILL.md as BuildBible installs its own skill, or None for a skill that is not BuildBible's."""
    source = setup.SKILLS_DIR / name / "SKILL.md"
    if not name.startswith("buildbible-") or not source.is_file():
        return None
    return setup._skill_copy(source)


def library() -> Dict[str, Path]:
    """Skills that come with BuildBible for a kind of work, not for working with BuildBible itself: agents read
    them through BuildBible, nothing is put into the folders of their programs. A copy the person keeps there
    under the same name comes first."""
    try:
        folders = sorted(setup.SKILLS_DIR.iterdir())
    except OSError:
        return {}
    return {f.name: f for f in folders
            if not f.name.startswith("buildbible-") and NAME.match(f.name) and (f / "SKILL.md").is_file()}


def _home(home: Optional[Path]) -> Optional[Path]:
    return Path(home) if home is not None else setup.agent_home_override()


def _places(name: str, home: Optional[Path]) -> Dict[str, Tuple[str, Path]]:
    """Where a copy of the skill may lie: its place as shown -> (agent program, folder)."""
    return {f"{shown}/{name}": (client, Path(root) / name)
            for client, root, shown in toolbelt.user_skill_roots(_home(home))}


def copies(home: Optional[Path] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Every skill folder of the client folders, by skill name. A link to a copy already seen is marked."""
    found: Dict[str, List[Dict[str, Any]]] = {}
    seen: Dict[str, str] = {}
    for client, root, shown in toolbelt.user_skill_roots(_home(home)):
        try:
            folders = sorted(p for p in Path(root).iterdir() if p.is_dir())
        except OSError:
            continue
        for folder in folders:
            if not NAME.match(folder.name) or not (folder / "SKILL.md").is_file():
                continue
            real = os.path.normcase(os.path.realpath(folder))
            where = f"{shown}/{folder.name}"
            copy = {"where": where, "client": client, "path": folder, "link": _linked(folder)}
            if real in seen:
                copy["same_as"] = seen[real]
            else:
                seen[real] = where
            found.setdefault(folder.name, []).append(copy)
    return found


def _read_state(state_dir: Path) -> Dict[str, Any]:
    try:
        data = json.loads((Path(state_dir) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"main": {}}
    main = data.get("main") if isinstance(data, dict) else None
    return {"main": {k: v for k, v in (main or {}).items() if isinstance(k, str) and isinstance(v, str)}}


def _write_state(state_dir: Path, data: Dict[str, Any]) -> None:
    path = Path(state_dir) / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"schema": SCHEMA, **data}, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)


def _when(seconds: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds)) if seconds else ""


def _manifest(at: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads((at / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _backups(state_dir: Path, name: str) -> List[Dict[str, Any]]:
    folder = Path(state_dir) / BACKUPS / name
    out = []
    stamps = sorted((p.name for p in folder.iterdir() if p.is_dir() and STAMP.match(p.name)), reverse=True) \
        if folder.is_dir() else []
    for stamp in stamps:
        manifest = _manifest(folder / stamp)
        if manifest is not None:
            out.append({"stamp": stamp, "at": manifest.get("at", ""), "why": manifest.get("why", "unify"),
                        "copies": [c.get("where") for c in manifest.get("copies", [])]})
    return out


def _measure(real: List[Dict[str, Any]], own: Optional[str]) -> None:
    for c in real:
        if len(real) > 1 or own is not None:
            c.update(_digest(c["path"]))
        else:  # one copy: nothing to compare it with, its instructions' date is enough
            try:
                changed = (c["path"] / "SKILL.md").stat().st_mtime
            except OSError:
                changed = 0
            c.update(digest="", changed=changed, files=None, partial=False)


def _pick_main(name: str, real: List[Dict[str, Any]], mains: Dict[str, str]) -> Optional[Dict[str, Any]]:
    if not real:
        return None
    return next((c for c in real if c["where"] == mains.get(name)), None) or max(real, key=lambda c: c["changed"])


def about(folder: Path) -> str:
    try:
        with open(folder / "SKILL.md", encoding="utf-8", errors="replace") as f:
            return toolbelt._front_matter_description(f.read(8192).lstrip("\ufeff"))
    except OSError:
        return ""


def _skill(state_dir: Path, name: str, found: List[Dict[str, Any]], mains: Dict[str, str]) -> Dict[str, Any]:
    own = _own(name)
    real = [c for c in found if "same_as" not in c]
    _measure(real, own)
    main = None
    if own is not None:
        for c in real:
            try:
                c["same"] = (c["path"] / "SKILL.md").read_text(encoding="utf-8") == own
            except (OSError, UnicodeDecodeError):
                c["same"] = False
    else:
        main = _pick_main(name, real, mains)
        for c in real:
            c["same"] = main is not None and c["digest"] == main["digest"]
    rows = []
    for c in found:
        row = {"where": c["where"], "client": c["client"], "link": c["link"]}
        if "same_as" in c:
            row["same_as"] = c["same_as"]
        else:
            row.update(changed_at=_when(c["changed"]), files=c["files"], same=c["same"],
                       main=main is not None and c is main, partial=c["partial"])
        rows.append(row)
    return {"name": name, "description": about((main or (real[0] if real else found[0]))["path"]),
            "own": own is not None,
            "main": "buildbible" if own is not None else (main["where"] if main else ""),
            "chosen": main is not None and mains.get(name) == main["where"],
            "copies": rows, "diverged": any(not c["same"] for c in real),
            "backups": _backups(state_dir, name)}


def listing(state_dir: Path, home: Optional[Path] = None, name: Optional[str] = None) -> Dict[str, Any]:
    """Every skill with its copies: which is the main one, which differ from it, the kept earlier copies."""
    found = copies(home)
    mains = _read_state(state_dir)["main"]
    names = [name] if name else sorted(found, key=str.casefold)
    skills = [_skill(state_dir, n, found[n], mains) for n in names if n in found]
    return {"skills": skills, "total": len(skills), "several": sum(1 for s in skills if len(s["copies"]) > 1),
            "diverged": sum(1 for s in skills if s["diverged"])}


def _one(state_dir: Path, name: str, home: Optional[Path]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    if not NAME.match(name or ""):
        raise ValueError(f"Нет навыка {name!r}")
    found = copies(home).get(name)
    if not found:
        raise ValueError(f"Навыка «{name}» нет ни в одной папке навыков")
    view = _skill(state_dir, name, found, _read_state(state_dir)["main"])
    return view, [c for c in found if "same_as" not in c]


def choose(state_dir: Path, name: str, where: str, home: Optional[Path] = None) -> Dict[str, Any]:
    """Owner: this copy is the main one. Nothing is copied yet."""
    with _lock:
        view, real = _one(state_dir, name, home)
        if view["own"]:
            raise ValueError("Это навык BuildBible: его главная копия — источник BuildBible")
        if not any(c["where"] == where for c in real):
            raise ValueError(f"У навыка «{name}» нет копии {where}")
        data = _read_state(state_dir)
        data["main"][name] = where
        _write_state(state_dir, data)
        return _skill(state_dir, name, copies(home)[name], data["main"])


# ---- writing copies ------------------------------------------------------------------------------------

def _clear_safe(target: Path) -> None:
    """Remove the skill's own files from a copy; tool folders (``.git``…) and links inside are never entered
    and stay as they are, and so do the folders holding them."""
    def clear(folder: Path) -> None:
        names = os.listdir(folder)
        skipped = set(_skipped(str(folder), names))
        for n in names:
            if n in skipped:
                continue
            path = folder / n
            if path.is_dir():
                clear(path)
                if not os.listdir(path):
                    os.rmdir(path)
            else:
                os.unlink(path)
    clear(target)


def _fill(target: Path, source: Path) -> None:
    """The copy takes the source's files; what the source does not hold is gone, tool folders stay."""
    _clear_safe(target)
    shutil.copytree(source, target, dirs_exist_ok=True, ignore=_skipped)


def _stamp(folder: Path) -> str:
    base = time.strftime("%Y%m%d-%H%M%S")
    stamp, n = base, 1
    while (folder / stamp).exists():
        n += 1
        stamp = f"{base}-{n}"
    return stamp


def _prune(state_dir: Path, name: str) -> None:
    """The last KEEP times stay; a time left without its list (a crash while keeping) goes as well."""
    keep = Path(state_dir) / BACKUPS / name
    if not keep.is_dir():
        return
    kept = 0
    for stamp in sorted((p.name for p in keep.iterdir() if p.is_dir() and STAMP.match(p.name)), reverse=True):
        if _manifest(keep / stamp) is not None and kept < KEEP:
            kept += 1
            continue
        shutil.rmtree(keep / stamp, ignore_errors=True)


def _keep(state_dir: Path, name: str, targets: List[Dict[str, Any]], why: str, main: str) -> Path:
    """Keep the copies about to change; the list is written last, so a time without it is incomplete."""
    keep = Path(state_dir) / BACKUPS / name
    keep.mkdir(parents=True, exist_ok=True)
    at = keep / _stamp(keep)
    entries = []
    try:
        for i, c in enumerate(targets, 1):
            shutil.copytree(c["path"], at / str(i), ignore=_skipped)
            entries.append({"where": c["where"], "kept": str(i)})
        (at / "manifest.json").write_text(json.dumps({"schema": SCHEMA, "name": name, "at": _when(time.time()),
                                                      "why": why, "main": main, "copies": entries},
                                                     ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        shutil.rmtree(at, ignore_errors=True)
        raise ValueError(f"Не удалось сохранить копии перед заменой ({exc.strerror or exc}); ничего не менялось") from exc
    return at


def _write(items: List[Tuple[Dict[str, Any], Path, Optional[Path]]], text: Optional[str] = None) -> None:
    """Write each copy from its source (or ``text`` into SKILL.md). Each item names what was kept of the copy
    before (None: the folder did not exist). On any failure every copy written so far, and the one that
    failed, is put back from what was kept."""
    done: List[Tuple[Dict[str, Any], Optional[Path]]] = []
    for c, source, kept in items:
        try:
            if text is not None:
                (c["path"] / "SKILL.md").write_text(text, encoding="utf-8", newline="\n")
            else:
                _fill(c["path"], source)
            done.append((c, kept))
        except Exception as exc:  # noqa: BLE001 — whatever broke, the copies go back
            lost = []
            for back, was in [(c, kept)] + done:
                try:
                    if was is not None:
                        _fill(back["path"], was)
                    else:
                        _clear_safe(back["path"])
                        if not os.listdir(back["path"]):
                            os.rmdir(back["path"])
                except Exception:  # noqa: BLE001
                    lost.append(back["where"])
            if lost:
                raise ValueError(f"Копию {c['where']} не удалось заменить, и не удалось вернуть {', '.join(lost)}: "
                                 "их прежние файлы сохранены, кнопка «Вернуть копии»") from exc
            raise ValueError(f"Копию {c['where']} не удалось заменить ({exc}); все копии возвращены как были") from exc


def _targets(real: List[Dict[str, Any]], source: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Copies to write: those differing from the main one, never a link and never BuildBible's own source."""
    sources = os.path.normcase(os.path.realpath(setup.SKILLS_DIR))
    out = []
    for c in real:
        if c is source or c["same"] or c["link"]:
            continue
        if os.path.normcase(os.path.realpath(c["path"])).startswith(sources + os.sep):
            continue
        out.append(c)
    return out


def unify(state_dir: Path, name: str, main: Optional[str] = None, home: Optional[Path] = None) -> Dict[str, Any]:
    """Owner: bring every copy of the skill to the main one. ``main`` is the copy the owner was shown as the
    main one (it becomes the main one); none — the current main one. The copies that change are kept first;
    if one fails to change, all of them are put back."""
    with _lock:
        view, real = _one(state_dir, name, home)
        text = _own(name)
        source = None
        if text is None:
            where = main or view["main"]
            source = next((c for c in real if c["where"] == where), None)
            if source is None:
                raise ValueError(f"У навыка «{name}» нет копии {where}")
            for c in real:
                c["same"] = c["digest"] == source["digest"]
        targets = _targets(real, source)
        data = _read_state(state_dir)
        if source is not None and data["main"].get(name) != source["where"]:
            data["main"][name] = source["where"]
            _write_state(state_dir, data)
        if targets:
            at = _keep(state_dir, name, targets, "unify", source["where"] if source else "buildbible")
            if source is not None:  # the main copy is read once, before any copy changes
                staged = at / "main"
                shutil.copytree(source["path"], staged, ignore=_skipped)
                _write([(c, staged, at / str(i)) for i, c in enumerate(targets, 1)])
                shutil.rmtree(staged, ignore_errors=True)
            else:
                _write([(c, at, at / str(i)) for i, c in enumerate(targets, 1)], text)
            _prune(state_dir, name)
        return _skill(state_dir, name, copies(home)[name], data["main"])


def restore(state_dir: Path, name: str, stamp: str, home: Optional[Path] = None) -> Dict[str, Any]:
    """Owner: put back the copies kept at one time. Each goes to the place it came from (a folder that is
    gone is made again; a place that is now a link is left alone). What it replaces is kept first."""
    with _lock:
        if not NAME.match(name or ""):
            raise ValueError(f"Нет навыка {name!r}")
        if not STAMP.match(stamp or ""):
            raise ValueError(f"Нет сохранённых копий {stamp!r}")
        at = Path(state_dir) / BACKUPS / name / stamp
        manifest = _manifest(at)
        if manifest is None:
            raise ValueError(f"Нет сохранённых копий {stamp}")
        places = _places(name, home)
        plan, skipped = [], []
        for entry in manifest.get("copies", []):
            where, kept = entry.get("where"), str(entry.get("kept", ""))
            place = places.get(where)
            if place is None or not kept.isdigit() or not (at / kept).is_dir() or _linked(place[1]):
                skipped.append(str(where))
                continue
            plan.append(({"where": where, "client": place[0], "path": place[1]}, at / kept))
        if not plan:
            raise ValueError("Ни одну сохранённую копию некуда вернуть: " + ", ".join(skipped))
        present = [c for c, _ in plan if c["path"].is_dir()]
        now = _keep(state_dir, name, present, "restore", stamp) if present else None
        was = {c["where"]: now / str(i) for i, c in enumerate(present, 1)} if now else {}
        for c, _ in plan:
            c["path"].mkdir(parents=True, exist_ok=True)
        try:
            _write([(c, kept, was.get(c["where"])) for c, kept in plan])
        finally:
            _prune(state_dir, name)
        view = _skill(state_dir, name, copies(home).get(name, []), _read_state(state_dir)["main"])
        view["skipped"] = skipped
        return view


# ---- for agents: a short catalog first, one skill in full by name -----------------------------------------

def _main_folder(name: str, state_dir: Optional[Path], home: Optional[Path]) -> Optional[Path]:
    real = [c for c in copies(home).get(name, []) if "same_as" not in c]
    _measure(real, None)
    main = _pick_main(name, real, _read_state(state_dir)["main"] if state_dir is not None else {})
    return main["path"] if main else None


def catalog(query: str = "", mcp: Optional[List[Dict[str, Any]]] = None, state_dir: Optional[Path] = None,
            home: Optional[Path] = None) -> str:
    """One line per skill (name — what it is for, from its main copy), the words of ``query`` narrowing it;
    then the MCP servers."""
    words = [w for w in query.lower().split() if w]
    mains = _read_state(state_dir)["main"] if state_dir is not None else {}
    lines = []
    shipped = library()
    everywhere = {**{name: [] for name in shipped}, **copies(home)}
    for name, found in sorted(everywhere.items(), key=lambda item: item[0].casefold()):
        if not found:
            told = about(shipped[name])
        elif _own(name) is not None:
            told = toolbelt._front_matter_description(_own(name) or "")
        else:
            real = [c for c in found if "same_as" not in c]
            _measure(real, None)
            main = _pick_main(name, real, mains)
            told = about(main["path"]) if main else ""
        if words and not all(w in f"{name} {told}".lower() for w in words):
            continue
        clients = sorted({c["client"] for c in found}) or ["BuildBible"]
        lines.append(f"{name} — {told[:120] or 'без описания'} [{', '.join(clients)}]")
    out = [f"SKILLS {len(lines)}" + (f" matching «{query}»" if words else "")] + lines
    if mcp:
        out.append(f"MCP {len(mcp)}")
        out += [f"{m['name']} [{', '.join(m['clients'])}]" for m in mcp]
    out.append("Read one skill in full with read_skill(name); its other files with read_skill(name, file).")
    return "\n".join(out)


def _head(path: Path) -> str:
    with open(path, "rb") as f:
        return f.read(READ_LIMIT).decode("utf-8", "replace")


def read(name: str, file: str = "", state_dir: Optional[Path] = None, home: Optional[Path] = None) -> str:
    """The main copy of a skill: SKILL.md and the list of its other files, or one of those files."""
    if not NAME.match(name or ""):
        raise ValueError(f"Нет навыка {name!r}")
    own = _own(name)
    folder = setup.SKILLS_DIR / name if own is not None else _main_folder(name, state_dir, home) or library().get(name)
    if folder is None:
        raise ValueError(f"Навыка «{name}» нет ни в одной папке навыков")
    try:
        if not file:
            text = own[:READ_LIMIT] if own is not None else _head(folder / "SKILL.md")
            others = [rel for rel, _ in _files(folder) if rel != "SKILL.md"][:80]
            return text + (("\n\nFILES\n" + "\n".join(others)) if others else "")
        target = (folder / file).resolve()
        if not target.is_relative_to(folder.resolve()) or not target.is_file():
            raise ValueError(f"В навыке «{name}» нет файла {file}")
        return _head(target)
    except (OSError, ValueError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith("В навыке"):
            raise
        raise ValueError(f"В навыке «{name}» не прочитать {file or 'SKILL.md'}") from exc
