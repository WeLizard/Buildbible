"""Expose registered local web tools through the owner's authenticated relay."""
from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import ntpath
from pathlib import Path, PureWindowsPath
import re
from urllib.parse import quote, urlsplit

import anyio
import httpx
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

from buildbible.onboarding.result_files import is_secret_component
from buildbible.server.mobile_device import validate_origin

TOOL_PREFIX = "/apps/"
MAX_BODY = 40 * 1024 * 1024
_READ = frozenset({"GET", "HEAD"})
_METHODS = _READ | {"POST", "PUT", "PATCH", "DELETE"}
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_PROJECT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")  # the Studio's project ids (services.PROJECT_ID)
_ENCODED_SEPARATOR = re.compile(rb"%(?:2f|5c)", re.IGNORECASE)
_RESERVED = getattr(ntpath, "isreserved", lambda value: PureWindowsPath(value).is_reserved())
_CUSTOM_HEADER = re.compile(r"x-[a-z0-9]+(?:-[a-z0-9]+)*")
_FORBIDDEN_HEADER_PREFIXES = ("x-buildbible", "x-forwarded", "x-original", "x-auth", "x-remote", "x-real-ip")
_REQUEST_HEADERS = frozenset({"accept", "content-type", "range", "if-match"})
_RANGE_HEADERS = frozenset({"accept-ranges", "content-range", "etag"})
_STATIC_MIME = {
    ".bin": "application/octet-stream", ".css": "text/css", ".data": "application/octet-stream",
    ".gif": "image/gif", ".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".ico": "image/x-icon",
    ".jpeg": "image/jpeg", ".jpg": "image/jpeg", ".js": "text/javascript", ".json": "application/json",
    ".mjs": "text/javascript", ".mp3": "audio/mpeg", ".mp4": "video/mp4", ".ogg": "audio/ogg",
    ".png": "image/png", ".svg": "image/svg+xml", ".ttf": "font/ttf", ".txt": "text/plain",
    ".wasm": "application/wasm",
    ".wav": "audio/wav", ".webm": "video/webm", ".webp": "image/webp", ".woff": "font/woff",
    ".woff2": "font/woff2",
}
_API_MIME = frozenset({
    "application/json", "application/octet-stream", "application/zip", "audio/mpeg", "audio/ogg",
    "audio/wav", "image/gif", "image/jpeg", "image/png", "image/webp", "model/gltf-binary",
    "model/gltf+json", "text/plain", "video/mp4", "video/webm",
})
_SAFE_HEADERS = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
}
_INERT_CSP = "default-src 'none'; sandbox; frame-ancestors 'self'"


def _path_parts(value: str) -> tuple[str, ...]:
    if value == "/":
        return ()
    if not isinstance(value, str) or not value.startswith("/"):
        raise ValueError("Нужен путь внутри инструмента")
    parts = tuple(value[1:].split("/"))
    for part in parts:
        if (not part or part.startswith(".") or part != part.rstrip(" .")
                or any(ord(char) < 32 or ord(char) == 127 or char in '<>:"\\|?*%#' for char in part)
                or _RESERVED(part)):
            raise ValueError("Недопустимый путь инструмента")
    return parts


def _absolute(value: str) -> Path:
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError("Нужен абсолютный путь к файлу или папке инструмента")
    return Path(value)


def _script_hash(value: str) -> str:
    try:
        prefix, encoded = value.split("-", 1)
        decoded = base64.b64decode(encoded, validate=True) if prefix == "sha256" else b""
    except (AttributeError, ValueError, binascii.Error) as exc:
        raise ValueError("Нужен хеш скрипта SHA-256 в base64") from exc
    if len(decoded) != 32 or base64.b64encode(decoded).decode("ascii") != encoded:
        raise ValueError("Нужен хеш скрипта SHA-256 в base64")
    return f"'{value}'"


@dataclass(frozen=True)
class _Tool:
    project: str
    port: int
    files: dict[str, Path]
    mounts: dict[str, tuple[Path, frozenset[str]]]
    api: dict[str, frozenset[str]]
    script_hashes: tuple[str, ...]
    request_headers: frozenset[str]
    blocked_components: frozenset[str]


def _read_tool(spec: dict) -> _Tool:
    if not isinstance(spec, dict) or set(spec) - {
        "project", "port", "files", "mounts", "api", "script_hashes", "request_headers", "blocked_components",
    }:
        raise ValueError("Некорректное описание инструмента")
    project, port = spec.get("project"), spec.get("port")
    if not isinstance(project, str) or not _PROJECT.fullmatch(project):
        raise ValueError("Нужен идентификатор проекта инструмента")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Нужен локальный порт инструмента")

    files: dict[str, Path] = {}
    for path, value in spec.get("files", {}).items():
        _path_parts(path)
        file = _absolute(value)
        if file.name.startswith(".") or file.suffix.lower() not in _STATIC_MIME.keys() | {".html"}:
            raise ValueError("Неизвестный тип файла инструмента")
        files[path] = file
    mounts: dict[str, tuple[Path, frozenset[str]]] = {}
    for prefix, value in spec.get("mounts", {}).items():
        if not isinstance(prefix, str) or prefix == "/" or not prefix.endswith("/"):
            raise ValueError("Нужен префикс папки инструмента с завершающим /")
        _path_parts(prefix[:-1])
        suffixes = frozenset(value["suffixes"])
        if not suffixes or not suffixes <= _STATIC_MIME.keys():
            raise ValueError("Нужно явно разрешить типы файлов в папке инструмента")
        mounts[prefix] = _absolute(value["root"]), suffixes
    api: dict[str, frozenset[str]] = {}
    for path, configured_methods in spec.get("api", {}).items():
        _path_parts(path)
        methods = frozenset(configured_methods)
        if path == "/" or path in files or not methods or not methods <= _METHODS:
            raise ValueError("Нужен отдельный путь API инструмента и разрешённые методы")
        api[path] = methods
    hashes = tuple(_script_hash(value) for value in spec.get("script_hashes", []))
    custom = frozenset(spec.get("request_headers", []))
    if any(not isinstance(name, str) or not _CUSTOM_HEADER.fullmatch(name)
           or name.startswith(_FORBIDDEN_HEADER_PREFIXES) for name in custom):
        raise ValueError("Недопустимый заголовок запроса к инструменту")
    blocked = frozenset(_path_parts("/" + name)[0].casefold() for name in spec.get("blocked_components", [])
                        if isinstance(name, str) and "/" not in name)
    if len(blocked) != len(spec.get("blocked_components", [])):
        raise ValueError("Недопустимый закрытый каталог инструмента")
    return _Tool(project, port, files, mounts, api, hashes, custom, blocked)


def _file_response(file: Path, policy: str, *, single_link: bool = False) -> Response:
    try:
        real = file.resolve(strict=True)
        if real != file or not real.is_file() or (single_link and real.stat().st_nlink != 1):
            return _deny(404, "Файл инструмента не найден")
    except (OSError, RuntimeError):
        return _deny(404, "Файл инструмента не найден")
    media_type = _STATIC_MIME.get(real.suffix.lower())
    if real.suffix.lower() == ".html":
        media_type = "text/html"
    elif media_type == "image/svg+xml":
        policy = _INERT_CSP
    return FileResponse(real, media_type=media_type,
                        headers={**_SAFE_HEADERS, "Content-Security-Policy": policy})


def _deny(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status,
                        headers={**_SAFE_HEADERS, "Content-Security-Policy": _INERT_CSP})


class _ToolResponse(StreamingResponse):
    def __init__(self, upstream: httpx.Response, *, media_type: str, headers: dict):
        super().__init__(upstream.aiter_raw(), status_code=upstream.status_code, media_type=media_type, headers=headers)
        self.upstream = upstream

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self.upstream.aclose()


def _document_csp(base: str, hashes: tuple[str, ...]) -> str:
    scripts = " ".join((base, *hashes))
    return "; ".join((
        "default-src 'none'", f"script-src {scripts}", f"connect-src {base} blob:",
        f"frame-src {base}", f"style-src {base} 'unsafe-inline'",
        f"img-src {base} data: blob:", f"font-src {base} data:", f"media-src {base} blob:",
        f"worker-src {base} blob:", f"form-action {base}",
        "object-src 'none'", "base-uri 'none'", "frame-ancestors 'self'",
    ))


async def _read_body(request: Request) -> bytes:
    lengths = request.headers.getlist("content-length")
    if lengths:
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            raise HTTPException(400, "Некорректный размер запроса к инструменту")
        if len(lengths[0]) > 9 or int(lengths[0]) > MAX_BODY:
            raise HTTPException(413, "Запрос к инструменту слишком большой")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "Запрос к инструменту слишком большой")
        body.extend(chunk)
    return bytes(body)


class ToolIngress:
    """Route mounted applications only after the relay verifies the owner."""

    def __init__(self, origin: str, web_tools: dict, *, project_files: bool = False, prefix: str = TOOL_PREFIX):
        self.origin = validate_origin(origin)
        self.project_files = project_files
        self.prefix = prefix
        self.host = urlsplit(self.origin).netloc
        if not re.fullmatch(r"[a-z0-9.\[\]:-]+", self.host) or not isinstance(web_tools, dict):
            raise ValueError("Некорректное описание входа для веб-инструментов")
        self.tools: dict[str, _Tool] = {}
        for tool_id, spec in web_tools.items():
            if not isinstance(tool_id, str) or not _ID.fullmatch(tool_id):
                raise ValueError("Некорректный идентификатор инструмента")
            self.tools[tool_id] = _read_tool(spec)

    def url_for(self, tool_id: str, project: str) -> str | None:
        tool = self.tools.get(tool_id)
        if tool and project == tool.project:
            return f"{self.prefix}{tool_id}/"
        return None

    def registered_url(self, tool_id: str, project: str, local_url: str) -> str | None:
        public = self.url_for(tool_id, project)
        if not public or not isinstance(local_url, str):
            return None
        try:
            parsed = urlsplit(local_url)
            if (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
                    and parsed.username is None and parsed.port == self.tools[tool_id].port):
                return public
        except ValueError:
            return None
        return None

    async def handle(self, request: Request, client: httpx.AsyncClient) -> Response:
        if request.headers.getlist("host") != [self.host]:
            return _deny(400, "Адрес входа инструмента не разрешён")
        path = request.scope["path"]
        if not path.startswith(self.prefix) or _ENCODED_SEPARATOR.search(request.scope.get("raw_path", b"")):
            return _deny(404, "Инструмент не найден")
        tool_id, separator, target = path[len(self.prefix):].partition("/")
        tool = self.tools.get(tool_id)
        if not tool:
            return _deny(404, "Инструмент не найден")
        target = "/" + target
        try:
            target_parts = _path_parts(target)
        except ValueError:
            return _deny(404, "Путь инструмента не найден")
        if any(part.casefold() in tool.blocked_components for part in target_parts):
            return _deny(404, "Путь инструмента не найден")
        method = request.method
        if method not in _READ and (
            request.headers.getlist("origin") != [self.origin]
            or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])
        ):
            return _deny(403, "Origin не разрешён")
        if not separator and method in _READ:
            return RedirectResponse(f"{self.prefix}{tool_id}/", headers=_SAFE_HEADERS)

        if target in tool.api:
            if method not in tool.api[target]:
                return _deny(405, "Метод запроса к инструменту не разрешён")
            return await self._proxy(request, client, target, tool)
        if method not in _READ:
            return _deny(405, "Метод запроса к инструменту не разрешён")

        policy = _document_csp(f"{self.origin}{self.prefix}{tool_id}/", tool.script_hashes)
        if target in tool.files:
            return _file_response(tool.files[target], policy, single_link=self.project_files)
        for prefix, (folder, suffixes) in sorted(tool.mounts.items(), key=lambda pair: -len(pair[0])):
            if target.startswith(prefix):
                file = folder.joinpath(*_path_parts("/" + target[len(prefix):]))
                if file.suffix.lower() in suffixes:
                    if self.project_files and any(map(is_secret_component, file.relative_to(folder).parts)):
                        break
                    return _file_response(file, policy, single_link=self.project_files)
                break
        return _deny(404, "Файл инструмента не найден")

    async def _proxy(self, request: Request, client: httpx.AsyncClient, path: str, tool: _Tool) -> Response:
        try:
            body = await _read_body(request) if request.method not in _READ else None
        except HTTPException as exc:
            return _deny(exc.status_code, exc.detail)
        raw_path = quote(path, safe="/-._~").encode("ascii")
        if request.scope["query_string"]:
            raw_path += b"?" + request.scope["query_string"]
        headers = {name: value for name, value in request.headers.items()
                   if name in _REQUEST_HEADERS or name in tool.request_headers}
        headers["accept-encoding"] = "identity"
        try:
            url = httpx.URL(f"http://127.0.0.1:{tool.port}").copy_with(raw_path=raw_path)
            upstream = await client.send(httpx.Request(request.method, url, headers=headers, content=body),
                                         stream=True, follow_redirects=False, auth=None)
        except (httpx.HTTPError, ValueError):
            return _deny(503, "Процесс инструмента сейчас недоступен")

        mime = upstream.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        output_headers = {**_SAFE_HEADERS, "Content-Security-Policy": _INERT_CSP}
        if upstream.status_code == 204:
            await upstream.aclose()
            return Response(status_code=204, headers=output_headers)
        if (300 <= upstream.status_code < 400 or mime not in _API_MIME
                or upstream.headers.get("content-encoding", "identity").lower() != "identity"):
            await upstream.aclose()
            return _deny(502, "Ответ инструмента не разрешён")
        output_headers.update({name: value for name, value in upstream.headers.items() if name in _RANGE_HEADERS})
        attachment = upstream.headers.get("content-disposition", "")
        if attachment.lower().startswith("attachment") and all(32 <= ord(char) < 127 for char in attachment):
            output_headers["Content-Disposition"] = attachment
        if request.method == "HEAD":
            await upstream.aclose()
            return Response(status_code=upstream.status_code, media_type=mime, headers=output_headers)
        return _ToolResponse(upstream, media_type=mime, headers=output_headers)
