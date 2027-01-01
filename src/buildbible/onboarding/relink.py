"""Reconnect an owner-moved product without replacing its companion or history.

Identity comes from the connected Git root, never from an enclosing repository or
an inherited GIT_* setting. Relocation only reads the product; its metadata and
journal stay in the companion. Owner adapters authorize this operation.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from typing import Any, Dict, Optional
import uuid

from ..core.models import Project
from ..core.exceptions import OptimisticLockError
from ..services.project_service import ProjectService
from ..storage.db import DatabaseManager
from ..storage.project_store import ProjectStore
from ..storage.safe_io import atomic_update_file_cas, is_inside, plain_path, reentrant_lock
from . import changes as ch
from .observe import _safe_git_remote

class NeedsWord(ValueError):
    """Only the owner can tell whether this is the same project; the text asks him, his yes is ``same`` or ``confirm_no_git``."""


GIT_WAIT = 30  # seconds; reading an address takes a moment, but not on a computer busy with a build
COMMIT = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def _linked(path: Path) -> bool:
    """Recognize symlinks and Windows junctions on every supported Python."""
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _checked_path(value: str | Path, *, must_exist: bool = True) -> Path:
    """Check the lexical path before resolving it, including all linked ancestors."""
    if not str(value).strip():
        raise ValueError("Укажите существующую папку проекта")
    path = Path(value).expanduser().absolute()
    try:
        for part in (path, *path.parents):
            try:
                linked = _linked(part)
            except FileNotFoundError:
                continue
            if linked:
                raise ValueError("Нужна сама папка проекта, без ссылок и junction в пути")
        return plain_path(path.resolve(strict=must_exist))
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Папка не найдена или недоступна: {path}") from exc


def _old_product_path(value: str | Path) -> tuple[Path, bool]:
    """Return the recorded product path and whether a link or junction lies on it.

    The old path is only a record of where the product used to be. A folder
    reached through a junction is a normal reason to move: the owner replaces
    the link with the real folder. Nothing is read through such a link.
    """
    path = Path(value).expanduser().absolute()
    linked = False
    for part in (path, *path.parents):
        try:
            linked = linked or _linked(part)
        except OSError:
            continue
    return plain_path(path), linked


def _directory(value: str | Path) -> Path:
    path = _checked_path(value)
    if not path.is_dir():
        raise ValueError(f"Это не папка: {path}")
    return path


def _git(root: Path, *args: str) -> Optional[str]:
    """What Git says, None when it refuses or is not installed. Silence is neither: a busy computer must not
    turn into «another project», nor be written down as «no address», so it is told as it is."""
    # No inherited checkout/config routing, replacement objects, hooks or lazy
    # network fetches may turn this local identity check into another operation.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="")
    try:
        # A disk from another computer belongs to another user, and git refuses such a folder: read as no answer, that
        # would make «another project» of it. Only what runs nothing of the folder is asked here, so this folder is let in.
        result = subprocess.run(["git", "--no-optional-locks", "-c", "protocol.allow=never", "-c", f"safe.directory={root.as_posix()}",
                                 "-C", str(root), *args], env=env, capture_output=True,
                                stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                                errors="replace", timeout=GIT_WAIT)
    except subprocess.TimeoutExpired:
        raise ValueError(f"Git не ответил за {GIT_WAIT} секунд: компьютер, похоже, занят. Ничего не изменено, повторите позже")
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def git_identity(root: Path) -> dict:
    """Read identity only when this directory owns a Git marker and is its root."""
    marker = root / ".git"
    present = marker.exists() or marker.is_symlink()
    identity = {"is_repository": present, "origin": None, "head": None}
    if not present:
        return identity
    _checked_path(marker)
    config = marker / "config"
    if config.exists() or config.is_symlink():
        _checked_path(config)
    top = _git(root, "rev-parse", "--show-toplevel")
    if not top or plain_path(Path(top).resolve()) != plain_path(root.resolve()):
        return identity  # An unreadable Git root is not treated as a non-Git folder.
    origins = (_git(root, "config", "--get-all", "remote.origin.url") or "").splitlines()
    origin = origins[0] if len(origins) == 1 else None
    safe = _safe_git_remote(origin) if origin else None
    identity["origin"] = safe if safe and not safe.startswith("[") else None
    head = _git(root, "rev-parse", "--verify", "HEAD^{commit}")
    identity["head"] = head if head and COMMIT.fullmatch(head) else None
    return identity


def _previous_identity(project: Project, old: Path, *, old_linked: bool = False) -> dict:
    saved = project.metadata.get("product_identity")
    if isinstance(saved, dict) and isinstance(saved.get("is_repository"), bool):
        return saved
    if not old_linked and old.is_dir():
        return git_identity(_directory(old))
    # Old observe reports also captured a parent repository for nested folders.
    # Their remotes/HEAD alone cannot prove that the vanished product was its root.
    if any(s.source_id == "product" and s.type == "git_repo" for s in project.sources):
        raise ValueError("В старых данных нет подтверждённого корня Git. Верните старую папку "
                         "на прежнее место и повторите проверку переезда")
    return {"is_repository": False}


def _common_commit(previous: dict, current: dict, new: Path) -> bool:
    head = previous.get("head")
    return bool(isinstance(head, str) and COMMIT.fullmatch(head) and current["head"] and _git(new, "merge-base", head, current["head"]))


def compare(previous: Optional[dict], current: dict, new: Path) -> tuple[str, str]:
    """Whether ``new`` holds the product whose identity was ``previous``: ``same`` and ``other`` are what git shows, ``unknown`` is
    for the owner to tell; and why, in words."""
    if previous is None:
        return "unknown", "В старых данных нет отпечатка проекта, сверить не с чем."
    was, now = bool(previous.get("is_repository")), current["is_repository"]
    if not was or not now:
        return "unknown", ("По git этого не видно: в папке его нет." if not was and not now
                           else "Раньше проект был под git, а в этой папке git нет." if was else "Когда проект подключали, git в нём не было.")
    before, address = previous.get("origin"), current["origin"]
    if _common_commit(previous, current, new):
        if before == address:
            return "same", "тот же origin и общий коммит" if address else "общий коммит, адреса у репозитория нет"
        return "unknown", f"История git общая, но адрес репозитория другой: был {before or 'не указан'}, теперь {address or 'не указан'}."
    if before and before == address:
        return "unknown", "Адрес репозитория тот же, но записи, с которой проект подключали, в его истории здесь нет."
    if not previous.get("head") or not current["head"]:
        return "unknown", "В истории git нечего сверить: в ней нет записей."
    return "other", "нет общего коммита"


def same_product(project: Project, old: Path, old_linked: bool, new: Path, confirm_no_git: bool) -> tuple[str, str, dict]:
    """How it is known that ``new`` holds the same product: in words, in short, and its identity there. Raises when it is another
    one, or when only the owner can tell and has not."""
    previous, current = _previous_identity(project, old, old_linked=old_linked), git_identity(new)
    if previous.get("is_repository") or current["is_repository"]:
        # a repository that never had an address is known by its history alone
        if previous.get("origin") != current["origin"] or not previous.get("is_repository") or not current["is_repository"]:
            raise ValueError("другой origin или адрес репозитория не подтверждён; переезд отклонён")
        answer, why = compare(previous, current, new)
        if answer != "same":
            raise ValueError("нет общего коммита в локальной истории: это другой проект или другая история")
        return (why + ("" if not old_linked and old.is_dir() else " (по записи при подключении)"),
                "git_origin_common_commit" if current["origin"] else "git_common_commit", current)
    if not confirm_no_git:
        raise NeedsWord("Папка без git — подтвердите, что это тот же проект")
    return "по подтверждению владельца, без git", "owner_confirmed_non_git", current


def _journal_place(companion: Path) -> None:
    """The journal is the companion's own file and is not reached through a link."""
    for name in ("events", "events/.lock", "events/events.jsonl"):
        path = companion / name
        if path.exists() or path.is_symlink():
            if _linked(path) or not is_inside(path.resolve(), companion):
                raise ValueError("Журнал должен находиться в служебной папке BuildBible, без ссылок")
            if (name == "events" and not path.is_dir()) or (name != "events" and not path.is_file()):
                raise ValueError("Повреждён путь журнала событий")


def _journal_valid(companion: Path) -> None:
    _journal_place(companion)
    errors = []
    events = ch.read_events(companion, errors)
    if errors or any(not all(key in event for key in ("id", "kind", "by", "at", "text")) for event in events):
        raise ValueError("Журнал событий повреждён; переезд не записан")


def moved_event(old: str, new: str, verified: str, basis: str) -> dict:
    return {"id": "e-" + uuid.uuid4().hex, "at": ch._now(), "by": "owner", "kind": "product_moved", "target": None,
            "text": f"{old} → {new}", "old": old, "new": new, "verified": verified, "identity_basis": basis}


def append_event(companion: Path, event: dict) -> None:
    """One line more in the journal, or the journal as it was. The writer may have put some bytes down before the disk refused."""
    journal = companion / "events/events.jsonl"
    with ch._journal_lock(companion):
        size = journal.stat().st_size if journal.exists() else None
        try:
            ch._append_locked(companion, event)
        except OSError:
            if journal.exists():
                if size is None:
                    journal.unlink()
                else:
                    with journal.open("r+b") as stream:
                        stream.truncate(size)
                        stream.flush()
                        os.fsync(stream.fileno())
            raise


def _rollback_metadata(meta: Path, before: bytes, published: bytes) -> None:
    """Undo only this relocation, preserving a cooperating writer's later edits."""
    old, sent = json.loads(before), json.loads(published)
    published_sha = hashlib.sha256(published).hexdigest()
    missing = object()

    def restore_field(current: dict, previous: dict, written: dict, key: str) -> None:
        previous_value, written_value = previous.get(key, missing), written.get(key, missing)
        if previous_value != written_value and current.get(key, missing) == written_value:
            if previous_value is missing:
                current.pop(key, None)
            else:
                current[key] = previous_value

    def by_id(items: list, key: str) -> dict:
        return {item[key]: item for item in items if isinstance(item, dict) and key in item}

    def restore(current_bytes: Optional[bytes]) -> bytes:
        if current_bytes is not None and hashlib.sha256(current_bytes).hexdigest() == published_sha:
            return before
        try:
            current = json.loads(current_bytes or b"null")
            if (not isinstance(current, dict) or current.get("id") != old["id"]
                    or not isinstance(current.get("sources"), list)
                    or not isinstance(current.get("metadata"), dict)):
                raise ValueError
            previous_sources = by_id(old["sources"], "source_id")
            written_sources = by_id(sent["sources"], "source_id")
            for source in current["sources"]:
                sid = source.get("source_id")
                if sid not in previous_sources or sid not in written_sources:
                    continue  # A new source belongs to the concurrent writer.
                previous, written = previous_sources[sid], written_sources[sid]
                restore_field(source, previous, written, "uri_or_path")
                previous_checkouts = by_id(previous.get("checkouts", []), "checkout_id")
                written_checkouts = by_id(written.get("checkouts", []), "checkout_id")
                for checkout in source.get("checkouts", []):
                    cid = checkout.get("checkout_id")
                    if cid in previous_checkouts and cid in written_checkouts:
                        restore_field(checkout, previous_checkouts[cid], written_checkouts[cid], "local_path")
            restore_field(current["metadata"], old.get("metadata", {}), sent.get("metadata", {}), "product_identity")
            return json.dumps(current, ensure_ascii=False, indent=2).encode("utf-8")
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            raise OptimisticLockError("Не удалось восстановить путь: описание проекта изменено другим писателем") from exc

    # The callback only transforms the protected bytes; no database, journal or
    # other filesystem operations run while safe_io holds the metadata lock.
    atomic_update_file_cas(meta, restore)


def relink(project_id: str, new_folder: str | Path, *, confirm_no_git: bool = False,
           db_path: Optional[Path] = None) -> Dict[str, Any]:
    service = ProjectService(ProjectStore(DatabaseManager(db_path)))
    # Locate the companion without opening a potentially redirected metadata file.
    with service.project_store.db_manager.get_connection() as conn:
        row = conn.execute("SELECT root_path FROM projects_index WHERE project_id = ?", (project_id,)).fetchone()
    if row is None:
        raise ValueError(f"Проект не найден: {project_id}")
    companion = _directory(row["root_path"])
    meta = _checked_path(companion / ".buildbible/project.json")
    before = meta.read_bytes()
    project = Project.model_validate_json(before)
    if project.id != project_id or plain_path(Path(project.root_path).resolve()) != companion:
        raise ValueError("Описание проекта не соответствует записи в реестре")
    source = next((s for s in project.sources if s.source_id == "product"), None)
    if source is None or project.metadata.get("layout") != "companion":
        raise ValueError("Проект не подключён через спутник: путь продукта менять нечего")
    old, old_linked = _old_product_path(source.uri_or_path)
    new = _directory(new_folder)
    if new == old:
        raise ValueError("Это та же папка, что и сейчас: проект не переезжал")
    if is_inside(new, companion) or is_inside(companion, new):
        raise ValueError("Спутник и продукт не должны лежать друг в друге: выберите другую папку")
    for other in service.list_projects():
        if other.id != project_id and any(s.source_id == "product" and
                                          plain_path(Path(s.uri_or_path).resolve()) == new for s in other.sources):
            raise ValueError("Эта папка уже подключена к другому проекту: " + other.id)

    verified, basis, current = same_product(project, old, old_linked, new, confirm_no_git)

    old_path, new_path = str(old).replace("\\", "/"), str(new).replace("\\", "/")
    event = moved_event(old_path, new_path, verified, basis)
    _journal_valid(companion)
    with ch._journal_lock(companion), reentrant_lock(service.project_store.db_manager.db_path):
        _journal_valid(companion)
        updated = service.relink_product(project_id, new_path,
                                         expected_sha256=hashlib.sha256(before).hexdigest(),
                                         product_identity=current)
        # Match ProjectStore's serialization, not an unguarded reread that could
        # mistake another writer's update for the bytes this operation published.
        published = json.dumps(updated.model_dump(mode="json"), ensure_ascii=False, indent=2).encode("utf-8")
        try:
            append_event(companion, event)
        except OSError:
            _rollback_metadata(meta, before, published)
            raise
    return {"project_id": project_id, "old": old_path, "new": new_path, "verified": verified,
            "identity_basis": basis, "event_id": event["id"]}
