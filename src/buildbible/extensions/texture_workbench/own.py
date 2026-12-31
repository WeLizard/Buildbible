"""What was made here and stays in the library: tiles and whole materials, every one with its versions.

A tile is a file in work of the companion (``assets/<name>``): its versions are the revisions, and a revision knows the
job that made it, so any version opens in the editor again with the picture and the settings it was made with. A
material is a folder of maps beside the signatures, ``textures/materials/<id>/v<N>``, described by ``material.json`` of
the schema ``buildbible.material/1``. A version is never written over: the next one stands beside it. The project itself
is not touched; ``forget`` takes a thing out of the library and leaves its files where they are.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from ...onboarding import jobs
from . import library

MATERIAL = "buildbible.material/1"
MATERIALS = "textures/materials"
TILE, SET = "asset:", "material:"
VERSION = re.compile(r"v([1-9]\d{0,5})")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
MAX_PRESETS, MAX_SETTINGS = 60, 4000  # characters of one preset


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _title(value: Any, otherwise: str) -> str:
    title = " ".join(str(value or "").split()) or otherwise
    if len(title) > 80:
        raise ValueError("Название — до 80 знаков")
    return title


# ---- what the library lists ----------------------------------------------------------------------------------------------

def _made_by(companion: Path, job: Any) -> Dict[str, Any]:
    """The picture and the settings a version was made of: the page opens it in the editor again."""
    if not isinstance(job, str) or not jobs.JOB_ID.fullmatch(job):
        return {}
    told = _read(companion / "jobs" / job / "manifest.json")
    inputs = {}
    for name, one in (told.get("inputs") or {}).items():
        if one.get("asset"):
            file = _file(companion, one["asset"], one["sha"])
            inputs[name] = {"ref": f"{one['asset']}@{one['sha']}", "path": file.relative_to(companion).as_posix() if file else None}
        elif one.get("job"):
            inputs[name] = {"ref": f"{jobs.JOB_INPUT}{one['job']}/{one['output']}@{one['sha']}"}
        elif one.get("package"):
            thing, _, version = one["package"].partition("@")
            path = f"packages/{thing}/v{version}/{one['file']}"
            inputs[name] = {"ref": f"{jobs.PACKAGE_INPUT}{one['package']}/{one['file']}", "path": path if (companion / path).is_file() else None}
    return {"job": job, "operation": told.get("operation"), "inputs": inputs, "params": told.get("params") or {}} if told else {}


def _file(companion: Path, asset: str, sha: str) -> Optional[Path]:
    folder = companion / "assets" / asset / "revs" / sha
    return next((p for p in folder.glob("*") if p.is_file() and p.name != "meta.json"), None) if folder.is_dir() else None


def _tile(companion: Path, asset: str) -> Optional[Dict[str, Any]]:
    try:
        state = jobs.asset_state(companion, asset)
    except ValueError:
        return None
    versions: List[Dict[str, Any]] = []
    for line in state["log"]:
        if line.get("action") == "undo" or any(v["sha"] == line["sha"] for v in versions):
            continue
        file = _file(companion, asset, line["sha"])
        if file is not None:
            versions.append({"v": len(versions) + 1, "sha": line["sha"], "at": line.get("at"), "path": file.relative_to(companion).as_posix(),
                             "now": line["sha"] == state["sha"], **_made_by(companion, line.get("job"))})
    now = next((v for v in versions if v["now"]), None)
    if now is None:
        return None
    return {"own": "tile", "asset": asset, "ref": f"{asset}@{state['sha']}", "generation": state["generation"], "path": now["path"], "versions": versions[::-1]}


def _numbers(folder: Path) -> List[int]:
    try:
        return sorted(int(m[1]) for p in folder.iterdir() if p.is_dir() and (m := VERSION.fullmatch(p.name)))
    except OSError:
        return []


def _material(companion: Path, ident: str) -> Optional[Dict[str, Any]]:
    folder = companion / MATERIALS / ident
    versions = []
    for number in _numbers(folder)[::-1]:
        told = _read(folder / f"v{number}" / "material.json")
        maps = {role: f"{MATERIALS}/{ident}/v{number}/{file}" for role, file in (told.get("maps") or {}).items() if file}
        if told.get("schema") == MATERIAL and "basecolor" in maps:
            versions.append({"v": number, "at": told.get("at"), "path": maps.pop("basecolor"), "maps": maps, "now": not versions,
                             "size_m": told.get("size_m"), **_made_by(companion, (told.get("recipe") or {}).get("job"))})
    return {"own": "material", "id": ident, "path": versions[0]["path"], "maps": versions[0]["maps"], "versions": versions} if versions else None


def entries(companion: Path, data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The things made here as the library lists the pictures of the project."""
    out = []
    for key, kept in data["own"].items():
        name = key.partition(":")[2]
        if not isinstance(kept, dict) or not NAME.fullmatch(name):
            continue
        found = _tile(companion, name) if key.startswith(TILE) else _material(companion, name) if key.startswith(SET) else None
        if found is None:
            continue
        file = companion / found["path"]
        width, height = library.size_of(file)
        meta = library.known(data["entries"].get(key))
        title = kept.get("title") or name
        out.append({"key": key, "name": title, "folder": "", "width": width, "height": height, "bytes": file.stat().st_size if file.is_file() else 0,
                    "at": found["versions"][0]["at"], "meta": meta, "signed": bool(meta), **library.kinds(meta, title), "role": "basecolor", **found})
    return sorted(out, key=lambda e: str(e["at"]), reverse=True)


# ---- keeping ---------------------------------------------------------------------------------------------------------------

def _free(want: str, taken) -> str:
    name, n = want, 2
    while taken(name):
        name, n = f"{want}-{n}", n + 1
    return name


def _ident(value: Any) -> str:
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise ValueError("Имя файла — латинские буквы, цифры, точка, дефис, до 64 знаков")
    return value


def _picture(companion: Path, job: Any, output: Any, allowed) -> Dict[str, Any]:
    state = jobs.job_state(companion, str(job))
    if state.get("operation") not in allowed:
        raise ValueError("Это задание сделано другим инструментом")
    made = (state.get("outputs") or {}).get(output)
    if state["status"] != "preview" or not made or Path(made["file"]).suffix.lower() not in library.IMAGE_EXT:
        raise ValueError("У задания нет готовой картинки")
    return state


def _signature(kept: Any, payload: Dict[str, Any], into: Any) -> Dict[str, Any]:
    """The signature of what is being kept. A new version leaves his words alone: it only says what the new picture itself decides, its
    width in metres and whether it lies without a seam. What it does not name stays, what it names empty is no longer known."""
    raw = payload.get("meta") or {}
    clean, before = library.clean_meta(raw), library.known(kept)
    if not (into and before):
        return clean
    told = {k: clean.get(k) for k in ("seamless", "tile_size_m") if k in raw}
    return library.known({**before, **told})


def add(companion: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """A picture brought from outside (it lies among the files in work already) is listed by the library."""
    asset = _ident(payload.get("asset"))
    if Path(jobs.asset_state(companion, asset)["file"]).suffix.lower() not in library.IMAGE_EXT:
        raise ValueError("Текстура — картинка PNG, JPG или WebP")
    title, key = _title(payload.get("title"), asset), f"{TILE}{asset}"
    library.change(companion, lambda data: data["own"].setdefault(key, {"title": title}))
    return {"key": key, "asset": asset}


def keep_tile(companion: Path, payload: Dict[str, Any], allowed) -> Dict[str, Any]:
    """A finished picture stays in the library: as a new thing, or (``into``) as the next version of one that is there."""
    job, output = payload.get("job"), payload.get("output") or "tile"
    _picture(companion, job, output, allowed)
    into = payload.get("into")
    library.clean_meta(payload.get("meta") or {})  # what is wrong is refused before anything is written
    title = "" if into else _title(payload.get("title") or payload.get("name"), "")
    if into:
        asset = _ident(str(into).partition(":")[2]) if str(into).startswith(TILE) else ""
        if not asset or f"{TILE}{asset}" not in library.load(companion)["own"]:
            raise ValueError("Такой плитки в библиотеке уже нет: сохраните её под новым именем")
        state = jobs.asset_state(companion, asset)
        if state["sha"] != payload.get("expected"):
            raise jobs.Conflict("Пока плитка была открыта, появилась новая версия: обновите библиотеку")
        jobs.apply(companion, "owner", job, output, asset, state["sha"], generation=state["generation"])
    else:
        asset = _free(_ident(payload.get("name")), lambda name: jobs.asset_exists(companion, name))
        jobs.keep_output(companion, "owner", job, output, asset, any_operation=True)
    key = f"{TILE}{asset}"

    def put(data: Dict[str, Any]) -> None:
        if not into:
            data["own"][key] = {"title": title or asset}
        if meta := _signature(data["entries"].get(key), payload, into):
            data["entries"][key] = meta

    library.change(companion, put)
    return {"key": key, "asset": asset}


def keep_material(companion: Path, payload: Dict[str, Any], operation: str) -> Dict[str, Any]:
    """The maps of a finished job become a version of a material: a folder that nobody writes into any more."""
    job = str(payload.get("job"))
    state = jobs.job_state(companion, job)
    if state.get("operation") != operation or state["status"] != "preview":
        raise ValueError("У задания нет готового комплекта")
    files = {name: companion / "jobs" / job / made["file"] for name, made in state["outputs"].items()}
    for name, made in state["outputs"].items():
        if not files[name].is_file() or jobs.sha_file(files[name]) != made["sha"]:
            raise ValueError("Карты задания изменились после расчёта: соберите комплект заново")
    into, root = payload.get("into"), companion / MATERIALS
    library.clean_meta(payload.get("meta") or {})  # what is wrong is refused before anything is written
    said = "" if into else _title(payload.get("title") or payload.get("name"), "")
    if into:
        ident = _ident(str(into).partition(":")[2]) if str(into).startswith(SET) else ""
        if not ident or f"{SET}{ident}" not in library.load(companion)["own"]:
            raise ValueError("Такого материала в библиотеке уже нет: сохраните его под новым именем")
    else:
        ident = _free(_ident(payload.get("name")), lambda name: (root / name).exists())
    key, folder = f"{SET}{ident}", root / ident
    draft = folder / f".draft-{uuid.uuid4().hex}"
    draft.mkdir(parents=True)
    try:
        told = _read(files["material"])
        for role, file in told["maps"].items():
            if file:
                shutil.copyfile(files[role], draft / file)

        def put(data: Dict[str, Any]) -> int:
            title = data["own"].get(key, {}).get("title") if into else said or ident
            meta = _signature(data["entries"].get(key), payload, into)
            number = max(_numbers(folder), default=0) + 1
            size = meta.get("tile_size_m")
            told.update(id=ident, title=title, version=number, at=_now(), used_for=meta.get("surfaces") or [], made_of=meta.get("material"),
                        **({"size_m": library.sides(size, *told["resolution"])} if size else {}))
            told["recipe"]["job"] = job
            (draft / "material.json").write_text(json.dumps(told, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            os.replace(draft, folder / f"v{number}")
            data["own"][key] = {"title": title}
            if meta:
                data["entries"][key] = meta
            return number

        number = library.change(companion, put)
    finally:
        shutil.rmtree(draft, ignore_errors=True)
    return {"key": key, "version": number}


def sign(companion: Path, key: Any, meta: Any) -> Dict[str, Any]:
    if key not in library.load(companion)["own"]:
        raise ValueError("Этого в библиотеке уже нет")
    clean = library.clean_meta(meta)
    library.put_signature(companion, key, clean)
    return {"key": key, "meta": clean, "signed": bool(clean)}


def forget(companion: Path, key: Any) -> Dict[str, Any]:
    """The thing leaves the library; its files and versions stay on the disk."""
    def drop(data: Dict[str, Any]) -> None:
        if data["own"].pop(key, None) is None:
            raise ValueError("Этого в библиотеке уже нет")
        data["entries"].pop(key, None)

    library.change(companion, drop)
    return {"key": key}


# ---- sets of settings of the editor ------------------------------------------------------------------------------------------

def presets(companion: Path) -> Dict[str, Any]:
    return library.load(companion)["presets"]


def save_preset(companion: Path, name: Any, settings: Any) -> Dict[str, Any]:
    title = _title(name, "")
    if not title:
        raise ValueError("Назовите набор")
    if not isinstance(settings, dict) or not all(isinstance(k, str) and isinstance(v, (bool, int, float, str)) for k, v in settings.items()) \
            or len(json.dumps(settings)) > MAX_SETTINGS:
        raise ValueError("Набор — это настройки редактора: имена и простые значения")

    def put(data: Dict[str, Any]) -> Dict[str, Any]:
        if title not in data["presets"] and len(data["presets"]) >= MAX_PRESETS:
            raise ValueError(f"Наборов уже {MAX_PRESETS}: удалите ненужные")
        data["presets"][title] = settings
        return data["presets"]

    return {"presets": library.change(companion, put), "name": title}


def remove_preset(companion: Path, name: Any) -> Dict[str, Any]:
    def drop(data: Dict[str, Any]) -> Dict[str, Any]:
        data["presets"].pop(name, None)
        return data["presets"]

    return {"presets": library.change(companion, drop)}
