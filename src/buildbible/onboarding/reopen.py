"""A project BuildBible already keeps, opened at another place: on a new computer, on another disk, out of an archive.

The companion of a project names folders by full paths of the computer it was made on: its own, the product's and those of the
private sources. Carried over, none is there. They are looked for where they lay from the companion. That the product found is the
same one is never taken from its path: git shows it (``relink.compare``), and where git cannot, the owner is asked. The history
stays as it is, the product is only read, and whatever the opening writes is put back when it does not come through.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections import deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ..core.exceptions import BuildBibleError
from ..core.models import Project
from ..services.project_service import ProjectService, point_product
from ..storage.db import DatabaseManager
from ..storage.project_store import ProjectStore
from ..storage.safe_io import atomic_write_file_cas, is_inside, plain_path
from .adopt import OWNER_QUEUE, adopt_project
from .depot import COMPANIONS
from .relink import (NeedsWord, _checked_path, _directory, _journal_place, _old_product_path, append_event, compare, git_identity,
                     moved_event, relink)

META = Path(".buildbible") / "project.json"
DEEP = 2  # a companion lies in the folder itself or in a folder of its group; ``_buildbible`` inside is counted anew
MANY = 5000  # folders looked into: a whole disk is not a shelf of companions
INSIDE = re.compile(r"private_\d+")  # private folders found inside the product: connecting finds them anew


def _said(path: Any) -> str:
    return str(path).replace("\\", "/").rstrip("/")


def _product(project: Project) -> str:
    return next(s.uri_or_path for s in project.sources if s.source_id == "product")


def _read(folder: Path) -> Optional[Tuple[Project, bytes]]:
    """The project kept in this folder, and its description as it stands in the file. None: none is kept here."""
    meta = folder / META
    if not meta.is_file():
        return None
    _checked_path(meta)
    body = meta.read_bytes()
    try:
        project = Project.model_validate_json(body)
    except ValueError as exc:
        raise ValueError(f"Описание проекта не читается: {meta}") from exc
    if project.metadata.get("layout") != "companion" or not any(s.source_id == "product" for s in project.sources):
        return None
    return project, body


def _lies(path: str, own: str, companion: Path, near: int = 1) -> Optional[Path]:
    """Where a folder lies if it was carried over together with the companion, whose place was ``own``. ``near``: how much of the way
    from the root they have to share; 2 is more than the disk alone."""
    home, there = _said(own).split("/"), _said(path).split("/")
    same = 0
    while same < min(len(home), len(there)) and home[same].casefold() == there[same].casefold():
        same += 1
    if same < near or _said(own) == _said(companion):
        return None  # they were too far apart to tell how they lie now; or the companion has not moved at all
    return Path(os.path.normpath(Path(companion, *[".."] * (len(home) - same), *there[same:])))


def _found(project: Project, companion: Path) -> Optional[Path]:
    """The folder of the product as far as the paths tell."""
    for path in (_lies(_product(project), project.root_path, companion), Path(_product(project))):
        if path is not None and path.is_dir() and not is_inside(path, companion) and not is_inside(companion, path):
            return path
    return None


def _service(db_path: Optional[Path]) -> ProjectService:
    return ProjectService(ProjectStore(DatabaseManager(db_path)))


def _row(service: ProjectService, project_id: str) -> Optional[Dict[str, Any]]:
    """What the list of this computer says of the project."""
    with service.project_store.db_manager.get_connection() as conn:
        row = conn.execute("SELECT * FROM projects_index WHERE project_id = ?", (project_id,)).fetchone()
    return dict(row) if row else None


def _stands(row: Optional[Dict[str, Any]], project: Project, companion: Path) -> Tuple[str, str]:
    """How the project in this folder is to the one in the list: ``new``, ``here``, ``gone`` (its folder is no longer there),
    ``taken`` (it works from another folder) or ``namesake`` (another project goes by the same id); and the folder of the list."""
    if not row:
        return "new", ""
    at = Path(row["root_path"])
    if plain_path(at.resolve()) == plain_path(companion.resolve()):
        return "here", str(at)
    try:
        listed = json.loads((at / META).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return "gone", str(at)
    except (OSError, ValueError):
        return "taken", str(at)
    mine = project.model_dump(mode="json")["created_at"]
    return ("taken" if isinstance(listed, dict) and listed.get("created_at") == mine else "namesake"), str(at)


def _shelf(top: Path) -> Tuple[List[Tuple[Path, Optional[Project], str]], bool]:
    """Every companion in the folder: (folder, project, what is wrong with it), and whether the folder was too big to look through."""
    todo, kept, looked = deque([(top, DEEP)]), [], 0
    while todo:
        place, deep = todo.popleft()
        looked += 1
        if looked > MANY:
            return kept, True
        try:
            if (place / META).is_file():
                found = _read(place)
                if found:
                    kept.append((place, found[0], ""))
                    continue
        except ValueError as exc:
            kept.append((place, None, str(exc)))
            continue
        except OSError:
            continue  # a folder that may not be looked into is no reason to show none of the others
        try:
            inner = sorted((e for e in os.scandir(place) if e.is_dir(follow_symlinks=False)), key=lambda e: e.name.casefold()) if deep else []
        except OSError:
            continue
        for e in inner:
            if not e.name.startswith((".", "$")) and e.name != "node_modules":
                todo.append((Path(e.path), DEEP if e.name == COMPANIONS else deep - 1))
    return kept, False


def look(folder: str | Path, *, db_path: Optional[Path] = None) -> Dict[str, Any]:
    """The projects kept in a folder: in itself or in the folders inside it. Only reads. ``cut``: it holds too much to be looked through.

    ``state`` of a row: ``ready`` — can be opened; ``lost`` — the folder of the product has to be shown; ``connected`` — is in the
    list; ``taken`` — works from another folder, ``from``; ``namesake`` — another project of the list, in ``from``, has the same id;
    ``broken`` — its description cannot be read, ``why``.
    """
    top, service, rows = _directory(folder), _service(db_path), []
    kept, cut = _shelf(top)
    for place, project, why in kept:
        if project is None:
            rows.append({"folder": str(place), "id": None, "name": place.name, "product": None, "was": None, "state": "broken", "from": None, "why": why})
            continue
        stands, at = _stands(_row(service, project.id), project, place)
        product = _found(project, place)
        state = {"here": "connected", "taken": "taken", "namesake": "namesake"}.get(stands) or ("ready" if product else "lost")
        rows.append({"folder": str(place), "id": project.id, "name": project.name, "product": str(product) if product else None,
                     "was": _product(project), "state": state, "from": at if state in ("taken", "namesake") else None, "why": None})
    return {"projects": rows, "cut": cut}


def waits(companion: str | Path, product: str | Path, *, db_path: Optional[Path] = None) -> bool:
    """Whether connecting this product is opening what lies in ``companion`` already: a history that is not in the list, or one
    of a product that is no longer where it says."""
    companion = Path(companion)
    try:
        kept = _read(companion)
    except (OSError, ValueError):
        return False  # the ordinary connection says what is wrong with it
    if not kept:
        return False
    if _stands(_row(_service(db_path), kept[0].id), kept[0], companion)[0] != "here":
        return True
    was = _product(kept[0])
    return _said(was).casefold() != _said(Path(product).absolute()).casefold() and not Path(was).is_dir()


def _settle(project: Project, companion: Path, known: bool) -> Tuple[Dict[str, str], List[str]]:
    """The other folders of the project at their new places: id → folder of the private ones the owner has added, and those that were
    not found. ``known``: the project was in the list of this very computer, so a full path still means what it meant; on
    another computer a folder that happens to have the same path is not the one he meant, and it is not read."""
    extras, lost, own = {}, [], project.root_path
    for source in project.sources:
        if source.source_id == "product" or INSIDE.fullmatch(source.source_id):
            continue
        was = source.uri_or_path
        here = known or _said(own) == _said(companion)
        place = next((p for p in (_lies(was, own, companion, near=2), Path(was) if here else None) if p is not None and p.is_dir()), None)
        if place is None:
            lost.append(was)
            continue
        source.uri_or_path = _said(place)
        for checkout in source.checkouts:
            if _said(checkout.local_path) == _said(was):
                checkout.local_path = _said(place)
        if source.source_id.startswith("private_extra_"):
            extras[source.source_id] = str(place)
    return extras, lost


class _Before:
    """What the opening may write, as it was: the description, what the reading of the product has given, and the row of the list."""

    def __init__(self, service: ProjectService, companion: Path, project_id: str):
        self.service, self.companion, self.project_id = service, companion, project_id
        self.files = {file: file.read_bytes() for file in self._all()}
        self.row = _row(service, project_id)

    def _all(self) -> List[Path]:
        onboarding = self.companion / "onboarding"
        return [f for f in (self.companion / META, self.companion / "README.md", *(onboarding.iterdir() if onboarding.is_dir() else ())) if f.is_file()]

    def back(self) -> None:
        for file in self._all():
            if file not in self.files:
                file.unlink()
        for file, body in self.files.items():
            if not file.is_file() or file.read_bytes() != body:
                atomic_write_file_cas(file, body)
        with self.service.project_store.db_manager.get_connection() as conn:
            conn.execute("DELETE FROM projects_index WHERE project_id = ?", (self.project_id,))
            if self.row:
                conn.execute(f"INSERT INTO projects_index ({', '.join(self.row)}) VALUES ({', '.join('?' * len(self.row))})", tuple(self.row.values()))
            conn.commit()


def _readme(companion: Path, pairs: List[Tuple[str, str]]) -> None:
    """The description beside the history names the folders too; the rest of it may be the owner's own words."""
    file = companion / "README.md"
    try:
        body = file.read_bytes().decode("utf-8")
    except (FileNotFoundError, UnicodeDecodeError):
        return  # not of our writing: it stays as he has it
    new = body
    for old, now in pairs:
        for way in {old, old.replace("/", "\\")}:
            new = new.replace(f"`{way}`", f"`{now}`")
    if new != body:
        atomic_write_file_cas(file, new)


def _move_queue_choice(companion: Path, places: Dict[str, str]) -> None:
    """The owner's choice of the task list names the folder it lies in: for a private one that has moved it is written anew."""
    file = companion / "onboarding" / OWNER_QUEUE
    try:
        choice = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(choice, dict) and choice.get("source_id") in places:
        atomic_write_file_cas(file, json.dumps({**choice, "root": str(Path(places[choice["source_id"]]))}, ensure_ascii=False, indent=2))


def open_ready(folder: str | Path, product: Optional[str | Path] = None, *, same: bool = False, name: Optional[str] = None,
               private: Iterable[str | Path] = (), db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Put the project kept in ``folder`` in the list. ``product``: its folder, when it is not to be found by itself; ``name`` and
    ``private``: what he has set while connecting it. ``NeedsWord`` asks the owner what only he can tell; ``same`` is his yes."""
    companion = _directory(folder)
    kept = _read(companion)
    if not kept:
        raise ValueError("В этой папке нет проекта BuildBible. Нужна папка с его историей: её имя обычно совпадает с именем проекта, и лежит она в «_buildbible»")
    project, before = kept
    service = _service(db_path)
    stands, at = _stands(_row(service, project.id), project, companion)
    if stands == "taken":
        raise ValueError(f"Проект «{project.name}» уже подключён из папки {at}. Сначала отключите его там: файлы и история останутся")
    if stands == "namesake":
        raise ValueError(f"В списке уже есть другой проект с тем же внутренним именем «{project.id}», его история лежит в {at}. Открыть оба сразу пока нельзя")
    new = _directory(product) if product else _found(project, companion)
    if new is None:
        raise ValueError(f"Папка проекта не нашлась: раньше она была {_product(project)}. Укажите, где она теперь")
    new = _checked_path(new)
    if is_inside(new, companion) or is_inside(companion, new):
        raise ValueError("Папка проекта и папка с его историей не должны лежать одна в другой")
    moved = new != _old_product_path(_product(project))[0]
    if stands == "here":
        if moved:
            relink(project.id, new, confirm_no_git=same, db_path=db_path)
        return {"project_id": project.id, "companion": str(companion), "product": str(new), "already": not moved, "lost": [], "product_unchanged": True}
    for other in service.list_projects():
        if other.id != project.id and any(s.source_id == "product" and plain_path(Path(s.uri_or_path).resolve()) == new for s in other.sources):
            raise ValueError(f"Эта папка уже подключена к другому проекту: «{other.name}»")
    _journal_place(companion)

    saved = project.metadata.get("product_identity")
    saved = saved if isinstance(saved, dict) and isinstance(saved.get("is_repository"), bool) else None
    identity = git_identity(new)
    answer, why = compare(saved, identity, new)
    if answer == "other":
        raise ValueError(f"В папке {new} другой проект: у неё и у «{project.name}» нет ни одной общей записи в истории git. Укажите папку, где он лежит теперь")
    # Nothing was carried anywhere: it was taken off the list and is put back. Only git that has gone is a reason to ask.
    in_place = not moved and _said(project.root_path) == _said(companion) and not (saved or {}).get("is_repository")
    doubts = ([why] if answer == "unknown" and not in_place else []) + (
        [f"В списке он записан в папке {at}, сейчас её нет. Если это отключённый диск, подключите его и откажитесь."] if stands == "gone" else [])
    if doubts and not same:
        raise NeedsWord("\n\n".join([f"«{project.name}»: это тот же проект?", str(new), " ".join(doubts)]
                                    + ([f"Раньше он лежал в {Path(_product(project))}."] if moved else [])))

    was, root = _said(_product(project)), _said(project.root_path)
    extras, lost = _settle(project, companion, known=stands == "gone")
    last = max([0, *(int(sid.rsplit("_", 1)[1]) for sid in extras if sid.rsplit("_", 1)[1].isdigit())])
    extras.update({f"private_extra_{last + n}": str(path) for n, path in enumerate(private, 1)})
    point_product(project, str(new), identity)
    project.root_path, project.name = str(companion), name or project.name
    kept_before = _Before(service, companion, project.id)
    try:
        service.project_store.save_project(project, expected_sha256=hashlib.sha256(before).hexdigest())
        _move_queue_choice(companion, extras)
        made = adopt_project(new, companion, project_id=project.id, name=project.name, private_paths=extras, db_path=db_path, replace_private=True)
        _readme(companion, [(was, _said(new)), (root, _said(companion))])
        if moved:  # the last step: a line of the journal is not taken back
            append_event(companion, moved_event(was, _said(new), f"по слову владельца. {why}" if answer == "unknown" else why,
                                                "owner_confirmed" if answer == "unknown" else "git_common_commit"))
    except BaseException as exc:
        kept_before.back()
        if isinstance(exc, (OSError, sqlite3.Error, BuildBibleError)):
            raise ValueError(f"Открыть проект не получилось, его история осталась как была: {exc}") from exc
        raise
    return {"project_id": project.id, "companion": str(companion), "product": str(new), "already": False, "lost": lost,
            "product_unchanged": made["product_unchanged"]}
