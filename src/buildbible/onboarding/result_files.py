"""Relative references to project results shared by the journal writer and timeline reader."""
from __future__ import annotations

import json
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path

from ..storage.safe_io import is_inside, plain_path
from . import viewer_files

MARKS = "review"   # the folder of a companion with what the owner has said about the files, and its pictures
INNER = frozenset({".buildbible", ".bin", "events", "studio", "onboarding", MARKS})   # folders of a companion that are the owner's alone


@lru_cache(maxsize=1)
def _secret_patterns() -> tuple[str, ...]:
    catalog = Path(__file__).resolve().parents[3] / "catalog" / "secret_names.json"
    return tuple(json.loads(catalog.read_text(encoding="utf-8")))


def is_secret_component(part: str) -> bool:
    return any(fnmatchcase(part.casefold(), pattern) for pattern in _secret_patterns())


def attachment_roots(companion: Path) -> tuple[dict[str, Path], list[Path]]:
    companion = Path(companion)
    project = json.loads((companion / ".buildbible" / "project.json").read_text(encoding="utf-8"))
    sources = project["sources"]
    roots = {"companion": companion}
    private = []
    for source in sources:
        path = Path(source["uri_or_path"])
        if source.get("is_private"):
            private.append(path.resolve())
        elif source["source_id"] == "product":
            roots["product"] = path
    return roots, private


def resolve_attachment(roots: dict[str, Path], private_roots: list[Path], root: str, path: str,
                       *, allow_directory: bool = False) -> Path:
    if root not in roots or not isinstance(path, str) or not path.strip() or len(path) > 2048:
        raise ValueError("Укажи относительный путь к файлу результата")
    parts = viewer_files.clean_relative(path)
    if not parts and not (allow_directory and path.strip() == "."):
        raise ValueError("Нужен путь к файлу результата")
    if any(":" in part or is_secret_component(part)
           for part in parts):
        raise ValueError("Служебный или закрытый файл нельзя приложить к результату")
    target = viewer_files.resolve(roots[root], path, want="any" if allow_directory else "file")
    first = plain_path(target).relative_to(plain_path(roots[root].resolve())).parts[:1]
    if root == "companion" and first and first[0].lower() in INNER:
        raise ValueError("Внутренние настройки, журнал, оценки и корзина не прикладываются к результату")
    if any(is_inside(target, hidden) for hidden in private_roots):
        raise ValueError("Файл находится в приватной папке проекта")
    if not allow_directory and target.stat().st_size > viewer_files.MAX_SERVE_BYTES:
        raise ValueError("Файл превышает предел просмотра в Студии")
    return target


def validate_files(companion: Path, files: list[dict], *, stage: bool = False) -> list[dict]:
    if not isinstance(files, (list, tuple)) or len(files) > 30:
        raise ValueError("К результату можно приложить до 30 файлов")
    if not files:
        return []
    roots, private = attachment_roots(companion)
    checked = []
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("Для каждого файла нужны путь и, при желании, подпись")
        root = item.get("root", "product")
        note = item.get("note", "")
        if not isinstance(root, str) or (stage and root != "product") or not isinstance(note, str) or len(note) > 2000:
            raise ValueError("Недопустимая папка или подпись результата")
        target = resolve_attachment(roots, private, root, item.get("path"), allow_directory=stage)
        ref = {"path": plain_path(target).relative_to(plain_path(roots[root].resolve())).as_posix(),
               "note": note.strip()}
        if root != "product":
            ref["root"] = root
        checked.append(ref)
    return checked
