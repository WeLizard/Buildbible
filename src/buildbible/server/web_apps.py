"""Local owner grants for publishing a project web service in the PC relay."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from buildbible.onboarding import services
from buildbible.onboarding.result_files import attachment_roots, is_secret_component
from buildbible.storage.safe_io import atomic_update_file_cas, is_inside, plain_path

from .tool_ingress import _ID, _path_parts, _read_tool

REGISTERED_PREFIX = "/apps/registered/"
_SCHEMA = "buildbible.web-app/1"
_MAX_DESCRIPTOR = 32 * 1024


class Descriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    descriptor: str = Field(min_length=1, max_length=500)


class Approval(Descriptor):
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


def _encode(value: dict) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _digest(value: dict) -> str:
    return hashlib.sha256(_encode(value)).hexdigest()


def _table_path(state: Path) -> Path:
    return state / "workbench" / "web-app-grants.json"


def _decode(raw: bytes | None) -> dict:
    table = json.loads(raw) if raw is not None else {}
    if not isinstance(table, dict):
        raise ValueError("Реестр удалённых приложений повреждён")
    return table


def load_grants(state: Path) -> dict:
    try:
        return _decode(_table_path(state).read_bytes())
    except FileNotFoundError:
        return {}


def service_port(spec: dict | None, project: str) -> int | None:
    if not spec or spec.get("kind") != "service" or project not in spec.get("projects", []):
        return None
    url = urlsplit(spec.get("open_url") or "")
    if url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost"} and url.username is None:
        try:
            return url.port
        except ValueError:  # a broken port in the service's address: not a web service
            return None
    return None


def _source(companion: Path) -> tuple[Path, list[Path]]:
    roots, private = attachment_roots(companion)
    if "product" not in roots:
        raise ValueError("Проект закрыт для публикации")
    return plain_path(roots["product"].resolve(strict=True)), private


def _child(root: Path, relative: str, private: list[Path], *, directory: bool = False) -> Path:
    if not isinstance(relative, str) or not relative or len(relative) > 500:
        raise ValueError("Укажи путь внутри папки приложения")
    parts = _path_parts("/" + relative)
    if any(is_secret_component(part) for part in parts):
        raise ValueError("Закрытый файл или папку нельзя опубликовать")
    target = root.joinpath(*parts)
    real = plain_path(target.resolve(strict=True))
    if real != target or any(is_inside(real, hidden) or (directory and is_inside(hidden, real)) for hidden in private):
        raise ValueError("Путь приложения пересекает закрытую папку или ведёт через ссылку")
    if not (real.is_dir() if directory else real.is_file() and real.stat().st_nlink == 1):
        raise ValueError("В описании указан недоступный файл или каталог")
    return real


def preview(state: Path, companion: Path, project: str, app_id: str, relative: str) -> tuple[dict, dict]:
    if not _ID.fullmatch(app_id):
        raise ValueError("Идентификатор службы должен состоять из строчных букв, цифр, дефиса или подчёркивания")
    service = services.registered(state).get(app_id)
    port = service_port(service, project)
    if not port:
        raise ValueError("Выбери веб-службу этого проекта с локальным HTTP-портом")
    root, private = _source(companion)
    descriptor = _child(root, relative, private)
    if descriptor.parent == root or descriptor.suffix.lower() != ".json":
        raise ValueError("Помести JSON-описание в отдельную папку приложения")
    with descriptor.open("rb") as stream:
        raw = stream.read(_MAX_DESCRIPTOR + 1)
    if len(raw) > _MAX_DESCRIPTOR:
        raise ValueError("Описание приложения больше 32 КБ")
    doc = json.loads(raw)
    fields = {"schema", "files", "mounts", "api", "script_hashes", "request_headers", "blocked_components"}
    if not isinstance(doc, dict) or doc.get("schema") != _SCHEMA or set(doc) - fields:
        raise ValueError("Нужно описание buildbible.web-app/1")
    tables = {name: doc.get(name, {}) for name in ("files", "mounts", "api")}
    if any(not isinstance(table, dict) or len(table) > 64 for table in tables.values()):
        raise ValueError("Укажи до 64 путей каждого вида")
    files, mounts, api = (tables[name] for name in ("files", "mounts", "api"))
    entry = files.get("/")
    if not isinstance(entry, str) or Path(entry).suffix.lower() != ".html":
        raise ValueError("Для маршрута / укажи HTML-страницу")
    resolved_files = {}
    for route, path in files.items():
        target = _child(descriptor.parent, path, private)
        if target == descriptor:
            raise ValueError("Описание приложения нельзя публиковать как файл")
        resolved_files[route] = str(target)
    resolved_mounts = {}
    for route, mount in mounts.items():
        if (not isinstance(mount, dict) or set(mount) != {"root", "suffixes"} or
                not isinstance(mount["suffixes"], list) or not all(isinstance(s, str) for s in mount["suffixes"])):
            raise ValueError("Для папки укажи root и список suffixes")
        folder = _child(descriptor.parent, mount["root"], private, directory=True)
        resolved_mounts[route] = {"root": str(folder), "suffixes": mount["suffixes"]}
    if any(not path.startswith("/api/") or not isinstance(methods, list) or
           not all(isinstance(method, str) for method in methods) for path, methods in api.items()):
        raise ValueError("Для API укажи точные пути /api/… и список методов")
    spec = {"project": project, "port": port, "files": resolved_files, "mounts": resolved_mounts, "api": api}
    for field in ("script_hashes", "request_headers", "blocked_components"):
        values = doc.get(field, [])
        if not isinstance(values, list) or len(values) > 64 or not all(isinstance(v, str) for v in values):
            raise ValueError(f"Поле {field} должно быть списком строк")
        spec[field] = values
    _read_tool(spec)
    key = {"companion": str(plain_path(companion.resolve(strict=True))),
           "product": str(root), "private": sorted(str(path) for path in private),
           "service": _digest(service), "descriptor": relative, "spec": spec}
    revision = _digest({**key, "source": hashlib.sha256(raw).hexdigest()})
    # everything the owner approves is shown to him: what the revision covers
    return {"descriptor": relative, "revision": revision, "entry": entry, "files": files,
            "mounts": mounts, "api": api, "script_hashes": spec["script_hashes"],
            "request_headers": spec["request_headers"], "blocked_components": spec["blocked_components"]}, key


def grant_is_current(grant: dict, project: str, service: dict | None) -> bool:
    return (bool(service_port(service, project)) and grant["spec"]["project"] == project
            and grant["service"] == _digest(service))


def grant_source_is_current(grant: dict, companion: Path) -> bool:
    root, private = _source(companion)
    return (grant["companion"] == str(plain_path(companion.resolve(strict=True))) and grant["product"] == str(root)
            and grant["private"] == sorted(str(path) for path in private))


def register_web_app_routes(app: FastAPI, state: Path, projects) -> None:
    from .connected_routes import _companion

    base = "/api/connected/{project}/web-apps"

    def reviewed(project: str, app_id: str, descriptor: str) -> tuple[dict, dict]:
        companion = _companion(projects, project)
        try:
            return preview(state, companion, project, app_id, descriptor)
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            detail = str(exc) if isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError) else (
                "Не удалось прочитать описание или файлы приложения")
            raise HTTPException(422, detail) from exc

    @app.get(base)
    def list_web_apps(project: str):
        companion = _companion(projects, project)
        current = services.registered(state)
        return {"apps": {
            app_id: {"descriptor": grant["descriptor"],
                     "enabled": grant_is_current(grant, project, current.get(app_id))
                     and grant_source_is_current(grant, companion)}
            for app_id, grant in load_grants(state).items()
            if isinstance(grant, dict) and (grant.get("spec") or {}).get("project") == project
        }}

    @app.post(base + "/{app_id}/preview")
    def preview_web_app(project: str, app_id: str, body: Descriptor):
        return reviewed(project, app_id, body.descriptor)[0]

    @app.put(base + "/{app_id}")
    def publish_web_app(project: str, app_id: str, body: Approval):
        summary, grant = reviewed(project, app_id, body.descriptor)
        if summary["revision"] != body.revision:
            raise HTTPException(409, "Описание или служба изменились. Проверь их ещё раз")

        taken = []

        def update(previous):
            table = _decode(previous)
            other = (table.get(app_id) or {}).get("spec", {}).get("project")
            if other and other != project:  # one service, one remote address: never silently move it
                taken.append(other)
                return previous if previous is not None else _encode(table)
            table[app_id] = grant
            return _encode(table)

        atomic_update_file_cas(_table_path(state), update)
        if taken:
            raise HTTPException(409, f"Эта служба уже открыта удалённо для проекта «{taken[0]}». Сначала отключи её там")
        return {"descriptor": body.descriptor, "enabled": True}

    @app.delete(base + "/{app_id}", status_code=204)
    def disable_web_app(project: str, app_id: str):
        _companion(projects, project)

        def update(previous):
            table = _decode(previous)
            if app_id in table and table[app_id]["spec"]["project"] == project:
                del table[app_id]
            return _encode(table)

        atomic_update_file_cas(_table_path(state), update)
        return Response(status_code=204)
