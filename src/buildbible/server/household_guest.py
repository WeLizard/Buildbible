"""Read-only guest view for one explicitly configured project snapshot.

This is deliberately an isolated ASGI application. It does not reuse the
owner's Studio session and it never exposes a caller-selected filesystem path.
The host must mount it at ``/guest`` (or pass a different ``base_path``), set
the public HTTPS origin, and provide a password hash and signing key.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

SESSION_TTL = 12 * 60 * 60
COOKIE_NAME = "__Secure-bb_household_guest"
PASSWORD_HASH_PREFIX = "scrypt"
MAX_FORM_BYTES = 2048
MAX_DOCUMENT_BYTES = 1024 * 1024

# Only these source files can be shown. Paths are relative to the configured
# snapshot root; this is not a general file browser.
DOCUMENTS: tuple[tuple[str, str, str], ...] = (
    ("overview", "О проекте", "README.md"),
    ("tasks", "Задачи проекта", "TASKS.md"),
    ("vision", "Замысел игры", "docs/00_VISION.md"),
    ("design", "Дизайн игры", "docs/01_GAME_DESIGN.md"),
    ("characters", "Персонажи и мир", "docs/03_CHARACTERS_WORLD.md"),
)
_DOCUMENT_BY_SLUG = {slug: (title, Path(relative)) for slug, title, relative in DOCUMENTS}


@dataclass(frozen=True)
class _Origin:
    origin: str
    host: str


def hash_guest_password(password: str, *, salt: bytes | None = None) -> str:
    """Create the password verifier expected by ``create_guest_app``.

    Persist the returned value in the host's private configuration. Never
    persist the plaintext password.
    """
    if not 12 <= len(password) <= 256:
        raise ValueError("Гостевой пароль должен содержать от 12 до 256 символов")
    salt = salt or secrets.token_bytes(16)
    if len(salt) != 16:
        raise ValueError("Соль пароля должна содержать 16 байт")
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{PASSWORD_HASH_PREFIX}${salt.hex()}${derived.hex()}"


def _verify_password(password: str, verifier: str) -> bool:
    try:
        scheme, salt_hex, expected_hex = verifier.split("$", 2)
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(expected_hex)
        if scheme != PASSWORD_HASH_PREFIX or len(salt) != 16 or len(expected) != 32:
            return False
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _configured_origin(value: str) -> _Origin:
    parsed = urlsplit(value)
    if (parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError("public_origin должен быть HTTPS origin без пути")
    if parsed.scheme == "http" and parsed.hostname.lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("HTTP разрешён только на loopback для локальной проверки")
    host = parsed.netloc.lower()
    if parsed.netloc != host:
        raise ValueError("public_origin должен быть записан в нижнем регистре")
    return _Origin(f"{parsed.scheme}://{host}", host)


def _base_path(value: str) -> str:
    if value == "/":
        return ""
    if not value.startswith("/") or value.endswith("/") or "//" in value or re.search(r"[^/A-Za-z0-9_-]", value):
        raise ValueError("base_path должен выглядеть как /guest")
    return value


def _cookie_signature(key: bytes, project_id: str, expires: str, nonce: str) -> str:
    message = f"household-guest-v1\n{project_id}\n{expires}\n{nonce}".encode("utf-8")
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _make_cookie(key: bytes, project_id: str) -> str:
    expires = str(int(time.time()) + SESSION_TTL)
    nonce = secrets.token_urlsafe(32)
    signature = _cookie_signature(key, project_id, expires, nonce)
    return f"{expires}.{nonce}.{signature}"


def _valid_cookie(token: str, key: bytes, project_id: str) -> bool:
    try:
        expires, nonce, signature = token.split(".", 2)
        if (not expires.isdecimal() or len(nonce) != 43 or len(signature) != 64
                or int(expires) <= int(time.time())):
            return False
        expected = _cookie_signature(key, project_id, expires, nonce)
        return hmac.compare_digest(signature, expected)
    except (ValueError, TypeError):
        return False


def _html_page(title: str, body: str, *, base: str) -> HTMLResponse:
    safe_title = html.escape(title)
    page = f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safe_title}</title><style>
:root{{color-scheme:dark;--bg:#0d1d2a;--panel:#172c3d;--line:#35546b;--text:#e5edf4;--muted:#a8bdcc;--accent:#78d6ad}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:16px/1.55 system-ui,sans-serif}}
header,main{{width:min(100% - 32px,960px);margin:auto}}header{{padding:24px 0 12px;border-bottom:1px solid var(--line)}}
h1{{font-size:1.35rem;margin:0}}main{{padding:22px 0 48px}}a{{color:#b9d8ee}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:12px}}
.card,article,form{{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px}}.card{{display:block;text-decoration:none}}
.card:hover{{border-color:var(--accent)}}.muted{{color:var(--muted)}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;margin:0}}
form{{max-width:420px}}label{{display:block;margin-bottom:8px}}input,button{{font:inherit;border-radius:6px;padding:10px 12px}}input{{width:100%;background:#0d1d2a;color:var(--text);border:1px solid var(--line)}}
button{{margin-top:12px;background:#e5edf4;color:#12202b;border:0;font-weight:650}}.back{{display:inline-block;margin-bottom:16px}}
@media(max-width:480px){{header,main{{width:calc(100% - 24px)}}}}
</style></head><body><header><h1>{safe_title}</h1></header><main>{body}</main></body></html>"""
    return HTMLResponse(page)


def create_guest_app(
    *,
    snapshot_root: Path,
    project_id: str,
    public_origin: str,
    password_hash: str = "",
    signing_key: bytes = b"",
    display_name: str = "BuildBible",
    base_path: str = "/guest",
    public_gateway: bool = False,
    account_url: str = "/authelia/",
) -> FastAPI:
    """Create an isolated, read-only guest viewer for one project snapshot.

    ``snapshot_root`` is resolved once and only the named files in
    :data:`DOCUMENTS` are ever read. The app has no owner token, writes,
    uploads, arbitrary paths, or HTML source routes. ``account_url`` is the page of the gateway where a
    person changes how he signs in; empty when it has none.
    """
    if not project_id or len(project_id) > 128 or "\n" in project_id:
        raise ValueError("Нужен явный project_id одного проекта")
    if not public_gateway and len(signing_key) < 32:
        raise ValueError("signing_key должен содержать не меньше 32 случайных байт")
    if not public_gateway and not password_hash.startswith(PASSWORD_HASH_PREFIX + "$"):
        raise ValueError("password_hash должен быть создан функцией hash_guest_password")
    origin = _configured_origin(public_origin)
    base = _base_path(base_path)
    root = Path(snapshot_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("snapshot_root должен быть каталогом одного проекта")

    app = FastAPI(title="BuildBible household guest", docs_url=None, redoc_url=None, openapi_url=None)
    failures: dict[str, tuple[int, int]] = {}
    failures_lock = Lock()

    def check_request(request: Request, *, post: bool = False) -> None:
        host = request.headers.get("host", "").lower()
        if host != origin.host:
            raise HTTPException(400, "Host не разрешён")
        if post and request.headers.get("origin") != origin.origin:
            raise HTTPException(403, "Origin не разрешён")

    def authenticated(request: Request) -> bool:
        if public_gateway:
            return getattr(request.state, "public_gateway", False)
        return _valid_cookie(request.cookies.get(COOKIE_NAME, ""), signing_key, project_id)

    def require_guest(request: Request) -> None:
        if not authenticated(request):
            raise HTTPException(401, "Сначала войдите по паролю")

    def document_text(relative: Path) -> str:
        candidate = (root / relative).resolve(strict=False)
        if not candidate.is_relative_to(root):
            raise HTTPException(404, "Документ не найден")
        try:
            if not candidate.is_file():
                raise HTTPException(404, "Документ не найден")
            if candidate.stat().st_size > MAX_DOCUMENT_BYTES:
                raise HTTPException(413, "Документ слишком большой для просмотра")
            return candidate.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise HTTPException(404, "Документ не найден") from exc

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        try:
            check_request(request, post=request.method == "POST")
        except HTTPException as exc:
            response = HTMLResponse(html.escape(str(exc.detail)), status_code=exc.status_code)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; "
            "frame-ancestors 'none'; object-src 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Form POSTs need their same-origin Origin for the CSRF check.
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def login_page(message: str = "") -> HTMLResponse:
        notice = f'<p class="muted">{html.escape(message)}</p>' if message else ""
        body = (f"{notice}<form method=post action=\"{base}/login\"><label for=password>Пароль гостевого доступа</label>"
                f"<input id=password name=password type=password autocomplete=current-password required maxlength=256>"
                f"<button type=submit>Войти</button></form>")
        return _html_page(display_name, body, base=base)

    @app.get(base + "/", response_class=HTMLResponse)
    async def home(request: Request):
        if not authenticated(request):
            if public_gateway:
                raise HTTPException(401, "Вход через HTTPS-шлюз обязателен")
            return login_page()
        cards = []
        for slug, title, relative in DOCUMENTS:
            path = root / relative
            if path.is_file():
                cards.append(f'<a class="card" href="{base}/doc/{slug}"><strong>{html.escape(title)}</strong>'
                             f'<div class="muted">Открыть документ</div></a>')
        if not cards:
            cards.append('<p class="muted">В этом снимке пока нет доступных документов.</p>')
        account = f'<form method=post action="{base}/logout"><button type=submit>Выйти</button></form>'
        if public_gateway:
            account = f'<p><a href="{html.escape(account_url)}">Управление входом</a></p>' if account_url else ""
        body = f'<p class="muted">Гостевой просмотр · проект {html.escape(display_name)}</p><section class=cards>{"".join(cards)}</section>{account}'
        return _html_page(display_name, body, base=base)

    @app.get(base + "/doc/{slug}", response_class=HTMLResponse)
    async def read_document(slug: str, request: Request):
        require_guest(request)
        item = _DOCUMENT_BY_SLUG.get(slug)
        if item is None:
            raise HTTPException(404, "Документ не найден")
        title, relative = item
        contents = html.escape(document_text(relative))
        body = f'<a class=back href="{base}/">← К документам</a><article><pre>{contents}</pre></article>'
        return _html_page(f"{display_name} · {title}", body, base=base)

    if public_gateway:
        return app

    @app.post(base + "/login")
    async def login(request: Request):
        length = request.headers.get("content-length", "")
        if length and (not length.isdecimal() or int(length) > MAX_FORM_BYTES):
            raise HTTPException(413, "Форма слишком большая")
        body = await request.body()
        if len(body) > MAX_FORM_BYTES:
            raise HTTPException(413, "Форма слишком большая")
        peer = request.client.host if request.client else "unknown"
        now = int(time.time())
        with failures_lock:
            for old_peer, (_, since) in list(failures.items()):
                if now - since >= 300:
                    failures.pop(old_peer, None)
            if peer not in failures and len(failures) >= 1024:
                failures.pop(next(iter(failures)))
            count, since = failures.get(peer, (0, now))
            if now - since >= 300:
                count, since = 0, now
            if count >= 8:
                raise HTTPException(429, "Слишком много попыток. Повторите через несколько минут.")
        try:
            encoded = parse_qs(body.decode("ascii"), keep_blank_values=True).get("password", [""])[0]
            password = encoded
        except (UnicodeDecodeError, ValueError):
            password = ""
        if len(password) > 256 or not _verify_password(password, password_hash):
            with failures_lock:
                failures[peer] = (count + 1, since)
            return login_page("Пароль не подошёл.")
        with failures_lock:
            failures.pop(peer, None)
        response = RedirectResponse(base + "/", status_code=303)
        response.set_cookie(COOKIE_NAME, _make_cookie(signing_key, project_id), max_age=SESSION_TTL,
                            secure=True, httponly=True, samesite="strict", path=base or "/")
        return response

    @app.post(base + "/logout", status_code=204)
    async def logout(request: Request):
        require_guest(request)
        response = Response(status_code=204)
        response.delete_cookie(COOKIE_NAME, secure=True, httponly=True, samesite="strict", path=base or "/")
        return response

    return app


def create_configured_guest_app() -> FastAPI:
    config_path = Path(os.environ["BUILDBIBLE_HOUSEHOLD_CONFIG"])
    config = json.loads(config_path.read_text(encoding="utf-8"))
    return create_guest_app(snapshot_root=Path(config["snapshot_root"]), project_id=config["project_id"],
                            public_origin=config["origin"], password_hash=config["password_hash"],
                            signing_key=bytes.fromhex(config["signing_key"]), display_name=config["display_name"])
