"""An explicit link is published with the asset, never by writing into a product.
The movement board projects only committed revisions, not orphaned output files.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs
from ...onboarding.machine_lock import state_dir
from . import review_guide as guide, review_movements as movements


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=200)
    stage: int = Field(ge=0, le=11)
    role: Literal["attempt", "view", "evidence"]
    output: str | None = Field(default=None, min_length=1, max_length=100)
    step: str | None = Field(default=None, min_length=1, max_length=100)
    note: str = Field(default="", max_length=400)
    title: str = Field(default="", max_length=120)


def validate_media(name, binding):
    allowed = movements.VIDEOS + (movements.MODELS if binding["role"] == "attempt" else ())
    if not str(name).lower().endswith(allowed):
        raise ValueError("Для этой роли нужен ролик или поддерживаемая модель движения")


def validate_binding(companion, binding, *, output=None):
    ref = Binding.model_validate(binding)
    if output is not None and ref.output not in (None, output):
        raise ValueError("Привязка движения указывает на другой выход")
    root = Path(companion).resolve()
    pid = json.loads((root / ".buildbible/project.json").read_text(encoding="utf-8-sig"))["id"]
    state = state_dir()
    if guide.roots(state, pid).get("companion") != root:
        raise ValueError("Проект движения не подключён к этой Студии")
    if ref.role == "attempt":
        movements.goes_on(state, {"project_id": pid, "code": ref.code, "stage": ref.stage})
    else:
        data = movements.movements(state, pid)
        if ref.stage >= len(data["stages"]) or not any(r["code"].casefold() == ref.code.casefold() for r in data["movements"]):
            raise ValueError("Укажите существующее движение и ступень для дополнительного материала")
    clean = ref.model_dump(exclude_none=True, exclude_defaults=True)
    if output is not None:
        clean["output"] = output
    return clean


@lru_cache(maxsize=4096)
def _load(path, identity):
    # Current pointer and immutable revision records are small. Cache only the
    # parsed metadata, never a verdict, a gate, or the inventory of a directory.
    return json.loads(path.read_bytes())


def _record(file, root):
    if not file.is_file() or file.resolve() != file or not file.is_relative_to(root):
        return {}
    s = file.stat()
    if s.st_size > 4_194_304:
        return {}
    data = _load(file, (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns))
    return data if isinstance(data, dict) else {}


def published(root):
    """Only a successful current.json commit can publish an origin binding."""
    if not root:
        return
    from .review_video_index import _sha
    assets = root / "assets"
    if not assets.is_dir() or assets.resolve() != assets:
        return
    for folder in sorted(assets.iterdir()):
        if not jobs.ASSET_ID.fullmatch(folder.name) or not folder.is_dir() or folder.resolve() != folder:
            continue
        try:
            head = _record(folder / "current.json", root)
        except (OSError, ValueError):
            continue
        for sha in dict.fromkeys(h["sha"] for h in head.get("log") or [] if isinstance(h, dict) and isinstance(h.get("sha"), str)):
            if not jobs.SHA.fullmatch(sha):
                continue
            rev = folder / "revs" / sha
            try:
                meta = _record(rev / "meta.json", root)
                origin = meta.get("origin")
                if not isinstance(origin, dict) or not origin.get("binding") or meta.get("sha256") != sha:
                    continue
                binding = Binding.model_validate(origin["binding"])
                name = meta["name"]
                if not isinstance(name, str) or Path(name).name != name or ":" in name or "\\" in name:
                    continue
                validate_media(name, origin["binding"])
                path = rev / name
                if path.resolve() != path or not path.is_file():
                    continue
                changed = meta["size"] != path.stat().st_size or _sha(path) != sha
                yield {"integrity_error": changed, "key": "companion:" + path.relative_to(root).as_posix(), "sha": sha,
                       "created": path.stat().st_mtime_ns,
                       "job": origin.get("job"), **binding.model_dump(exclude_none=True)}
            except (KeyError, OSError, ValueError):
                continue


def include_attempts(saved, rows, roots, count):
    """Augment a freshly read view. Do not copy imported source reviews onto a second key."""
    known = {attempt["key"] for attempts in saved["steps"].values() for attempt in attempts}
    known.update(saved.get("detached", {}))
    mapped = {k for row in rows for step in row["steps"] for one in step.values()
              for k in (one.get("video"), one.get("model")) if k}
    seen = set()
    # A second asset name must not transfer the original review to a different
    # key merely because it sorts first alphabetically.
    for entry in sorted(published(roots.get("companion")), key=lambda e: (e["created"], e["key"])):
        if entry["role"] != "attempt" or entry["stage"] >= count or entry["key"] in known:
            continue
        copied = jobs.copied_from(roots["companion"], entry["key"].partition(":")[2])
        if copied in mapped and not entry["integrity_error"]:
            from .review_video_index import _safe_file, _sha
            source = _safe_file(roots, copied)
            if source and _sha(source) == entry["sha"]:
                continue
        code = movements._kept(saved["steps"], entry["code"])
        identity = (code.casefold(), entry["stage"], entry["sha"])
        if identity in seen and not entry["integrity_error"]:
            continue
        seen.add(identity)
        note = entry["note"]
        if entry["job"] and entry["job"] not in note:
            note = (note + " · " if note else "") + "Задание " + entry["job"]
        saved["steps"].setdefault(code, []).append({**entry, "note": note})


def _assigned(state, pid, roots):
    from .review_video_index import _safe_file, _sha
    saved = movements._read(state, pid).get("video_links", {})
    for key, link in saved.items():
        path = _safe_file(roots, key)
        if path and _sha(path) == link["sha"]:
            yield {"key": key, **link}


def _assign(state, pid, roots, videos, payload):
    """Owner-only attachment of a specific, still visible unassigned revision."""
    from .review_video_index import _safe_file, _sha
    key = payload.get("item_key")
    row = next((v for v in videos if v["key"] == key and v["role"] == "unassigned"), None)
    if row is None:
        raise ValueError("Видео уже связано, скрыто или недоступно. Обновите список")
    source = _safe_file(roots, key)
    if not source or payload.get("seen_modified") != row["modified"] or round(source.stat().st_mtime, 3) != row["modified"]:
        raise ValueError("Видео изменилось. Обновите список")
    binding = validate_binding(roots["companion"], payload.get("binding"))
    if binding["role"] not in ("view", "evidence"):
        raise ValueError("Дополнительный материал не заменяет попытку")
    sha = _sha(source)
    if not sha:
        raise ValueError("Не удалось сверить версию видео")

    def add(data):
        table = data.setdefault("video_links", {})
        if key in table and table[key]["sha"] == sha:
            raise ValueError("Версия уже назначена. Обновите список")
        if key in table:
            data.setdefault("video_link_history", []).append({"key": key, **table[key]})
        table[key] = {**binding, "sha": sha}

    movements.update_json_file(movements._file(state, pid), movements._made, add)
    return {"ok": True}


def indexed_videos(state, pid, view, roots):
    from .review_video_index import index
    explicit = {v["key"]: v for v in published(roots.get("companion"))}
    found = index(state, pid, view["movements"], bindings=explicit)
    explicit.update({v["key"]: v for v in _assigned(state, pid, roots)})
    direct = {a["key"]: (m["code"], i) for m in view["movements"]
              for i, stage in enumerate(m["steps"]) for a in stage}
    for v in found["videos"]:
        ref = explicit.get(v["key"])
        if ref and ref.get("integrity_error"):
            v.update(conflict=True, role="unassigned", reason="Содержимое сохранённой версии изменилось")
        elif v["role"] == "alias" and v.get("canonical") in direct:
            code, stage = direct[v["canonical"]]
            v.update(code=code, stage=stage)
            if ref and (ref["code"].casefold(), ref["stage"]) != (code.casefold(), stage):
                v.update(conflict=True, reason="Привязка копии расходится с исходным движением")
        elif ref and ref["role"] != "attempt":
            v.update({k: ref[k] for k in ("code", "stage", "role", "note", "job") if k in ref},
                     reason="Материал привязан к этой версии")
    known = {v["key"]: v for v in found["videos"] if v.get("code") and v["role"] != "unassigned"}
    for v in found["videos"]:  # a copy of a view or of a material belongs where its original does
        if v["role"] == "alias" and not v.get("code") and (original := known.get(v.get("canonical"))):
            v.update(code=original["code"], stage=original["stage"])
    return found


def video_action(state, payload, *, attach=False):
    pid = movements.board._validate_project_id(payload.get("project_id"))
    if not state:
        raise ValueError("Нет доступа к проекту")
    view = movements.movements(state, pid)
    roots = guide.roots(state, pid)
    found = indexed_videos(state, pid, view, roots)
    if attach:
        return _assign(state, pid, roots, found["videos"], payload)
    role = payload.get("role")
    code = str(payload.get("code") or "").casefold()
    rows = [v for v in found["videos"] if (not role or v["role"] == role)
            and (not code or str(v.get("code", "")).casefold() == code)]
    offset, limit = int(payload.get("offset", 0)), int(payload.get("limit", 100))
    if offset < 0 or not 1 <= limit <= 500:
        raise ValueError("Укажите начало списка и от 1 до 500 записей")
    from . import review_opening
    from .review_attention import _of_movements, snapshot
    review_opening.keep(state, pid, "movements", _of_movements(view, found["videos"]))  # the board and the list of movements know it too
    told, status = movements._told_by_agents(state, pid), snapshot(state, pid, view=view, videos=found["videos"])
    page = [{**v, **({"answers": movements.answers_to(v, told[v["key"]])} if v["key"] in told else {}), **({"attention": status[v["key"]]} if v["key"] in status else {})}
            for v in rows[offset:offset+limit]]
    return {**found, "videos": page, "total": len(rows), "stages": view["stages"],
            "counts": {**found["counts"], **{r: sum(v["role"] == r for v in found["videos"])
                       for r in ("unassigned", "view", "alias", "evidence")}}}
