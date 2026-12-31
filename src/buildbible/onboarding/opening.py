"""A file of a project opened outside BuildBible: in a program of this computer or in the folder it lies in.

Which program opens what is data: ``opens`` of an entry of ``catalog/programs.json`` — the ending of a file and the arguments that open it,
``{file}`` stands for the file. No command and no path of the disk arrive over HTTP: a program is named by its id in the catalog, a file by its
root and its place in the project (``viewer_files.resolve``). The program is the owner's from then on: BuildBible only remembers that it has
opened it, so that its own restart does not take it for its work.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import heavy, programs, services
from .proctree import pid_alive

FILE = programs.FILE
COPIES = "models/opened"        # in the companion: copies of kept files a program has been given
UNTOUCHED = 7 * 86400           # a copy nobody has changed is thrown away after so many seconds


def _place(state_dir: Path, ident: str, entry: Dict[str, Any]) -> Optional[str]:
    """Where the program is: the path the owner has stated, else the one the rules of the catalog find."""
    stated = next((s["path"] for s in services.registered(state_dir).values() if s.get("catalog") == ident and s.get("path")), None)
    return stated if stated and Path(stated).is_file() else programs.find(entry)


def openers(state_dir: Path) -> List[Dict[str, Any]]:
    """The programs of this computer that open files, with the endings each takes."""
    return [{"id": ident, "title": entry["title"], "opens": sorted(entry["opens"])} for ident, entry in programs.load().items()
            if entry.get("opens") and _place(state_dir, ident, entry)]


def open_in(state_dir: Path, ident: str, file: Path, anyway: bool = False, keeper: Optional[Path] = None) -> Dict[str, Any]:
    """Open ``file`` in a program of the catalog. Refused with ``ComputerBusy`` while the computer is over the owner's limit, unless he
    has seen why and said ``anyway``. ``keeper``: the companion that keeps the file. A revision, a result of a tool and a file of a package do not
    change once they are made: a program that works on the file itself, so that «save» would write over it, gets a copy (``copy`` in the answer)."""
    entry = programs.load().get(ident)
    arguments = (entry or {}).get("opens", {}).get(file.suffix.lower())
    if arguments is None:
        raise ValueError(f"Чем открыть {file.suffix or 'файл без окончания'}, каталог программ не знает" if entry is None or not entry.get("opens")
                         else f"{entry['title']} не открывает {file.suffix or 'такой файл'}")
    exe = _place(state_dir, ident, entry)
    if exe is None:
        raise ValueError(f"{entry['title']} на этом компьютере не нашлась")
    why = None if anyway else heavy.shortage_now(heavy.Needs.read(entry.get("heavy") or {}, ident))
    if why:
        raise services.ComputerBusy(why)
    copy = _copy(keeper, file) if keeper is not None and arguments == [FILE] else None
    file = copy or file
    pid = _launch([exe, *(a.replace(FILE, str(file)) for a in arguments)], Path(exe).parent)
    _remember(Path(state_dir), pid, ident)
    return {"opened": entry["title"], **({"copy": copy.relative_to(keeper).as_posix()} if copy else {})}


def _copy(keeper: Path, file: Path) -> Path:
    """The copy of this state of a kept file. One that he has worked on already is opened as he left it."""
    folder, info = Path(keeper) / COPIES, file.stat()
    if folder in file.parents:
        return file             # it is such a copy itself
    for old in folder.iterdir() if folder.is_dir() else ():
        born = old.name.rpartition("-")[2]
        # a program leaves the former file beside the one it has saved: the folder goes only when nothing in it was changed
        if all(str(f.stat().st_mtime_ns) == born and time.time() - f.stat().st_ctime > UNTOUCHED for f in old.glob("*")):
            shutil.rmtree(old, ignore_errors=True)
    name = f"{hashlib.blake2s(str(file).encode('utf-8'), digest_size=5).hexdigest()}-{info.st_mtime_ns}"
    copy = folder / name / file.name
    if not copy.is_file():
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file, copy.with_name(f"{file.name}.part"))
        os.replace(copy.with_name(f"{file.name}.part"), copy)
        os.utime(copy, ns=(info.st_atime_ns, info.st_mtime_ns))
    return copy


def show_in_folder(file: Path) -> Dict[str, Any]:
    """The folder of the file in the file manager of the system, with the file chosen where the system can do that."""
    if os.name == "nt":
        # the file manager reads its command line by its own rules: the quotes stand inside the argument (a name on Windows holds none)
        _launch(f'"{Path(os.environ["SystemRoot"]) / "explorer.exe"}" /select,"{file}"', file.parent)
    else:
        _launch(["open", "-R", str(file)] if sys.platform == "darwin" else ["xdg-open", str(file.parent)], file.parent)
    return {"opened": "folder"}


def _launch(command, folder: Path) -> int:
    env = {k: v for k, v in os.environ.items() if k != "PORT"}   # there it names the Studio's own address
    try:
        return services.spawn(command, folder, env)
    except OSError as exc:
        raise ValueError(f"Не открылось: {exc.strerror or exc}") from exc


def _remember(state_dir: Path, pid: int, ident: str) -> None:
    """Beside the records of services: a restart of the Studio passes by every process named here (``services.started_pids``)."""
    folder = state_dir / "workbench" / "services"
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("opened-*.json"):
        if not pid_alive(int(old.stem.partition("-")[2] or 0)):
            old.unlink(missing_ok=True)
    (folder / f"opened-{pid}.json").write_text(json.dumps({"pid": pid, "started_at": time.time(), "program": ident}), encoding="utf-8")
