"""Read-only index of videos around the review board's existing movements."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path, PurePosixPath

from . import review_bin, review_board, review_files, review_guide, review_movements

_HASH_CACHE: dict[tuple[str, int, int, int, int], str] = {}
_CODE = re.compile(r"(?i)^([a-z]+\d+)(?:[_-]|$)")


def _key(root: str, folder: str, name: str) -> str:
    return f"{root}:{PurePosixPath(folder, name).as_posix()}"


def _rows(listed: dict) -> list[tuple[str, str, dict]]:
    result = []
    for root, payload in listed.items():
        if not isinstance(payload, dict) or payload.get("error"):
            continue
        for folder, entries in payload.get("files", {}).get("video", {}).items():
            for entry in entries:
                if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"].lower().endswith(review_movements.VIDEOS):
                    result.append((root, folder, entry))
    return result


def _safe_file(roots: dict[str, Path], key: str) -> Path | None:
    root, sep, rel = key.partition(":")
    if not sep or root not in roots or not rel or "\\" in rel:
        return None
    base = roots[root].resolve()
    path = base.joinpath(*PurePosixPath(rel).parts)
    try:
        if path.is_symlink() or not path.is_file() or path.resolve() != path or not path.resolve().is_relative_to(base):
            return None
        return path
    except (OSError, ValueError):
        return None


def _sha(path: Path) -> str | None:
    try:
        st = path.stat()
        identity = (str(path.resolve()), st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
        digest = _HASH_CACHE.get(identity)
        if digest is None:
            h = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    h.update(block)
            after = path.stat()
            if (after.st_mtime_ns, after.st_ctime_ns, after.st_size, after.st_ino) != (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino):
                return None
            if len(_HASH_CACHE) >= 1024:
                _HASH_CACHE.clear()
            digest = _HASH_CACHE[identity] = h.hexdigest()
        return digest
    except OSError:
        return None


def _movement_refs(board_rows: list[dict]) -> dict[str, list[tuple[str, int, dict]]]:
    refs: dict[str, list[tuple[str, int, dict]]] = {}
    for movement in board_rows:
        code = movement.get("code")
        if not isinstance(code, str):
            continue
        for stage, items in enumerate(movement.get("steps") or []):
            for item in items or []:
                if isinstance(item, dict) and isinstance(item.get("key"), str):
                    refs.setdefault(item["key"], []).append((code, stage, item))
    return refs


def _origin_views(key: str, companion: Path, guide) -> tuple[str, int, str] | None:
    """An imported capture crop is a view only when its exact origin folder is mapped."""
    from ...onboarding.jobs import copied_from

    copied = copied_from(companion, key.partition(":")[2])
    if not copied or not copied.startswith("product:"):
        return None
    rel = copied.partition(":")[2]
    path = PurePosixPath(rel)
    parts = path.parts
    if "_crop" not in parts:
        return None
    crop_at = parts.index("_crop")
    capture_dir = PurePosixPath(*parts[:crop_at]).as_posix()
    found = []
    for track in guide.tracks:
        for stage, folders in enumerate(track.folders):
            if any(capture_dir == folder or
                   (PurePosixPath(folder).name.casefold() in review_movements.SHOW_FOLDERS
                    and PurePosixPath(folder).parent.as_posix() == capture_dir) for folder in folders):
                code = None
                for part in (*parts[:-1], path.stem):
                    match = re.match(rf"(?i)^({re.escape(track.prefix)}\d+)(?:_(?:front|side))?$", part)
                    if match:
                        code = match[1].casefold()
                        break
                if code:
                    found.append((code, stage, track.title))
    return found[0] if len(found) == 1 else None


def index(state: Path, pid: str, board_rows: list, *, bindings=None) -> dict:
    """Index unassigned and supplemental videos without changing review or movement data."""
    state = Path(state)
    roots = review_guide.roots(state, pid)
    companion, product = roots.get("companion"), roots.get("product")
    if companion is None:
        return {"counts": {}, "videos": [], "partial": True}
    settings = review_board._load_board_settings(state, pid).get("roots", {})
    verdicts = review_board._load_verdicts(state, pid)
    info = review_board._load_media_info(state, pid)
    def feedback(key):
        row = verdicts.get(key) or {}
        return {"stale": review_guide.outdated(row, review_movements._time(roots, key)), "updated_at": row.get("updated_at", ""),
                "remarks": review_board.told(None, pid, row.get("remarks"))}

    gone = review_bin.gone(state, pid)
    asked = [root for root in ("companion", "product") if root in roots]
    listed = review_files.listing({r: roots[r] for r in asked}, settings, {}, info, verdicts, gone)
    rows = _rows(listed)
    partial = any(bool(listed.get(r, {}).get("part")) or "error" in listed.get(r, {}) for r in asked)
    refs = _movement_refs(board_rows)
    bound = {(code.casefold(), stage, item["binding"]["sha"]): key
             for key, links in refs.items() for code, stage, item in links
             if item.get("binding", {}).get("sha") and item.get("video") and not item.get("stale")}
    movement_lists: dict[str, list[dict]] = {}
    for row in board_rows:
        if isinstance(row.get("code"), str):
            movement_lists.setdefault(row["code"].casefold(), []).append(row)
    counts = {f"{root}_{kind}": 0 for root in ("product", "companion") for kind in ("total", "direct", "unmatched")}

    guide = review_guide.load(product) if product else None
    prefixes = {track.prefix.casefold(): track for track in guide.tracks} if guide else {}
    allowed: dict[str, set[tuple[str, int, str]]] = {}
    if guide:
        for track in guide.tracks:
            for stage, folders in enumerate(track.folders):
                for folder in folders:
                    allowed.setdefault(folder.casefold(), set()).add((track.title, stage, track.prefix))

    direct_keys = set(refs)
    product_videos = [(r, f, e, _key(r, f, e["name"])) for r, f, e in rows if r == "product"]
    outputs = []
    for root, folder, entry in rows:
        key = _key(root, folder, entry["name"])
        counts[f"{root}_total"] += 1
        if key in direct_keys:
            counts[f"{root}_direct"] += 1
            continue
        if root == "product":
            path_parts = tuple(p.casefold() for p in PurePosixPath(folder).parts)
            if folder.casefold() not in allowed and not (path_parts[:2] == ("art", "animation") or ("checks" in path_parts and "rig" in path_parts)):
                continue
        verdict_row = verdicts.get(key) or {}
        record = {"key": key, **feedback(key), "modified": entry.get("modified"), "role": "unassigned",
                  "reason": "Нет однозначной связи с движением", "verdict": str(verdict_row.get("verdict") or ""),
                  "comment": str(verdict_row.get("comment") or ""), "conflict": False}

        # A companion revision may alias its explicitly recorded import. For legacy
        # copies without provenance, demand a unique basename+size+SHA match.
        canonical = entry.get("copy_of") if root == "companion" else None
        own = _safe_file(roots, key)
        if root == "companion" and own:
            candidates = []
            if isinstance(canonical, str):
                candidates = [(r, f, e, k) for r, f, e, k in product_videos if k == canonical]
            else:
                candidates = [(r, f, e, k) for r, f, e, k in product_videos
                              if e.get("name", "").casefold() == entry["name"].casefold() and e.get("size") == entry.get("size")]
            own_hash = _sha(own) if candidates else None
            matches = []
            if own_hash:
                for r, f, e, candidate_key in candidates:
                    other = _safe_file(roots, candidate_key)
                    if other and other.stat().st_size == own.stat().st_size and _sha(other) == own_hash:
                        matches.append(candidate_key)
            link = (bindings or {}).get(key)
            if not matches and link and link["role"] == "attempt" and not link.get("integrity_error"):
                original_key = bound.get((link["code"].casefold(), link["stage"], link["sha"]))
                if original_key and original_key != key:
                    matches.append(original_key)
            if len(matches) == 1:
                original = verdicts.get(matches[0]) or {}
                mark = original.get("verdict", "")
                record.update(role="alias", canonical=matches[0], canonical_verdict=mark,
                              canonical_comment=original.get("comment", ""),
                              **{"canonical_" + k: v for k, v in feedback(matches[0]).items()},
                              conflict=bool(mark and record["verdict"] and mark != record["verdict"]),
                              reason="Точная копия исходного видео по размеру и SHA-256")
                outputs.append(record)
                continue

        if root == "companion" and guide:
            origin = _origin_views(key, companion, guide)
            if origin:
                code, stage, character = origin
                candidates = movement_lists.get(code.casefold(), [])
                if len(candidates) == 1:
                    movement = candidates[0]
                    record.update(role="view", code=movement["code"], stage=stage, character=character,
                                  reason="Импортированная вырезка из точной папки этапа захвата")
                    outputs.append(record)
                    continue

        if root == "product" and guide:
            options = allowed.get(folder.casefold(), set())
            target = next(iter(options)) if len(options) == 1 else None
            match = _CODE.match(PurePosixPath(entry["name"]).stem)
            code_prefix = re.match(r"(?i)^([a-z]+)(\d+)$", match[1]) if match else None
            if target and code_prefix and code_prefix[1].casefold() in prefixes and code_prefix[1].casefold() != target[2].casefold():
                candidates = movement_lists.get(match[1].casefold(), [])
                if len(candidates) == 1:
                    movement = candidates[0]
                    record.update(role="evidence", code=movement["code"], stage=target[1], character=target[0],
                                  reason="Код движения совпадает, но запись лежит в папке другого персонажа. Это материал для проверки.")
                    outputs.append(record)
                    continue
        outputs.append(record)
    for root in ("product", "companion"):
        counts[f"{root}_unmatched"] = counts[f"{root}_total"] - counts[f"{root}_direct"]
    return {"counts": counts, "videos": outputs, "partial": partial}
