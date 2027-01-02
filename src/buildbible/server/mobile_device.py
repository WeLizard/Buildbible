"""Pairing and session policy for Studio's separate mobile listener."""
from __future__ import annotations

import base64
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import time
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response

from .security import HELPER_HEADER, OWNER_COOKIE, OWNER_HEADER, SecurityGateMiddleware, build_csp

COOKIE = "__Host-bb_device"
PAIR_TTL = 300
DEVICE_TTL = 30 * 86400
CODE = re.compile(r"[A-Za-z0-9_-]{43}")
# The short code is typed by hand in the installed app of an iPhone, which does not see the browser's sign-in:
# 8 signs of 32 (no 0/O, 1/I), five wrong tries in a row burn the pairing, and the PC still confirms the phone.
SHORT_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
SHORT = re.compile(rf"[{SHORT_ALPHABET}]{{8}}")
SHORT_TRIES = 5
# The pairing page may be saved to the home screen before the phone is paired (an iPhone does it from Safari).
PAIR_ASSETS = frozenset({"/static/mobile-pair.js", "/static/studio.css", "/static/favicon.svg", "/static/manifest.json",
                         "/static/icon-192.png", "/static/icon-512.png", "/static/icon-maskable-512.png",
                         "/static/apple-touch-icon.png", "/static/phone-app.css"})
PROJECT = r"/api/connected/[^/]+"
READ = re.compile(
    rf"{PROJECT}(?:/(?:timeline|registers|route|tools|actions|checks|workbench|files|file|find|inspect|icon|"
    r"runs(?:/[^/]+)?|jobs(?:/[^/]+)?|world(?:/[^/]+)?))?"
)
READ_GLOBAL = frozenset({
    "/api/health", "/api/session", "/api/connected", "/api/attention", "/api/questions", "/api/catalog",
    "/api/projects", "/api/kits", "/api/tools", "/api/stubs", "/api/stubs/in-work", "/api/programs/catalog",
})
READ_LEGACY = re.compile(
    r"/api/projects/[^/]+(?:/(?:tasks|documents|graph|objects(?:/[^/]+)?|assets/3d|questions|decisions|canon-sync))?"
)
# Questions of the project itself only: the route refuses the agents' ones to a phone (questions.decide, project_only).
WRITE = re.compile(rf"{PROJECT}/(?:registers/answer|questions/(?:decide|take-back))")


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


ENTRANCE_PORTS = range(8791, 8800)  # a steady port: a server or a proxy is set up for the phone entrance once


def free_loopback_port(preferred: int | None = None) -> int:
    """A free loopback port for the phone entrance: the one used before when it is free, else one of the usual."""
    for port in ([preferred] if preferred else []) + list(ENTRANCE_PORTS):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def validate_origin(origin: str) -> str:
    url = urlsplit(origin)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.path not in ("", "/") or url.query or url.fragment or url.netloc != url.netloc.lower()):
        raise ValueError("Нужен HTTPS-адрес шлюза без пути, например https://bb.example.net")
    if url.port == 443:
        raise ValueError("Для стандартного HTTPS-порта укажите адрес без :443")
    return "https://" + url.netloc


def short_code(text: str) -> str:
    """The short code as the person typed it, in the form it is kept: no spaces or dashes, capitals."""
    return re.sub(r"[\s-]", "", str(text or "")).upper()


class Devices:
    """The phones of this Studio. ``origin`` is the phone entrance's HTTPS address; without it the list can still
    be read and a phone unlinked, but no new pairing is made."""

    def __init__(self, state_dir: Path, origin: str | None):
        self.origin = validate_origin(origin) if origin is not None else None
        self.host = urlsplit(self.origin).netloc if self.origin else None
        self.path = Path(state_dir) / "mobile-devices.sqlite3"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS pairings (
                    code TEXT PRIMARY KEY, label TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY, credential TEXT NOT NULL UNIQUE, label TEXT NOT NULL,
                    created INTEGER NOT NULL, expires INTEGER NOT NULL, verification TEXT
                );
                CREATE TABLE IF NOT EXISTS short_codes (
                    short TEXT PRIMARY KEY, code TEXT NOT NULL, expires INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS short_failures (
                    id INTEGER PRIMARY KEY CHECK (id = 1), count INTEGER NOT NULL
                );
            """)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            yield db

    def pairing(self, label: str) -> tuple[str, str]:
        """A new one-time pairing (any earlier one ends): the QR link and the short code for typing by hand."""
        if self.origin is None:
            raise ValueError("Вход с телефона выключен")
        code = secrets.token_urlsafe(32)
        short = "".join(secrets.choice(SHORT_ALPHABET) for _ in range(8))
        now = int(time.time())
        with self.connect() as db:
            db.execute("DELETE FROM pairings")
            db.execute("DELETE FROM short_codes")
            db.execute("DELETE FROM short_failures")
            db.execute("INSERT INTO pairings VALUES (?, ?, ?)", (_digest(code), label, now + PAIR_TTL))
            db.execute("INSERT INTO short_codes VALUES (?, ?, ?)", (_digest(short), _digest(code), now + PAIR_TTL))
        return f"{self.origin}/pair#{code}", f"{short[:4]}-{short[4:]}"

    def claim(self, code: str) -> str | None:
        if not CODE.fullmatch(code):
            return None
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._claim(db, _digest(code))

    def claim_short(self, text: str) -> str | None:
        """Pair by the short code. A wrong code counts; after five in a row the pairing is gone."""
        short = short_code(text)
        now = int(time.time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT code FROM short_codes WHERE short = ? AND expires > ?",
                             (_digest(short), now)).fetchone() if SHORT.fullmatch(short) else None
            if row is not None:
                db.execute("DELETE FROM short_failures")
                return self._claim(db, row[0])
            failures = (db.execute("SELECT count FROM short_failures").fetchone() or (0,))[0] + 1
            db.execute("INSERT OR REPLACE INTO short_failures VALUES (1, ?)", (failures,))
            if failures >= SHORT_TRIES:
                db.execute("DELETE FROM pairings")
                db.execute("DELETE FROM short_codes")
            return None

    def _claim(self, db, digest: str) -> str | None:
        credential = secrets.token_urlsafe(32)
        now = int(time.time())
        label = db.execute("SELECT label FROM pairings WHERE code = ? AND expires > ?", (digest, now)).fetchone()
        if label is None:
            return None
        db.execute("DELETE FROM pairings WHERE code = ?", (digest,))
        db.execute("DELETE FROM short_codes WHERE code = ?", (digest,))
        db.execute("DELETE FROM devices WHERE expires <= ?", (now,))
        verification = f"{secrets.randbelow(1000000):06d}"
        db.execute("INSERT INTO devices VALUES (?, ?, ?, ?, ?, ?)",
                   (uuid4().hex, _digest(credential), label[0], now, now + PAIR_TTL, verification))
        return credential

    def device(self, secret: str) -> str | None:
        if not CODE.fullmatch(secret):
            return None
        with self.connect() as db:
            found = db.execute("SELECT id FROM devices WHERE credential = ? AND expires > ? AND verification IS NULL",
                               (_digest(secret), int(time.time()))).fetchone()
        return found[0] if found else None

    def pairing_state(self, secret: str) -> dict:
        if not CODE.fullmatch(secret):
            return {"state": "unpaired"}
        with self.connect() as db:
            row = db.execute("SELECT verification FROM devices WHERE credential = ? AND expires > ?",
                             (_digest(secret), int(time.time()))).fetchone()
        if row is None:
            return {"state": "unpaired"}
        if row[0] is None:
            return {"state": "approved"}
        return {"state": "pending", "verification": row[0]}

    def approve(self, uid: str) -> bool:
        now = int(time.time())
        with self.connect() as db:
            return db.execute("UPDATE devices SET verification = NULL, expires = ? "
                              "WHERE id = ? AND expires > ? AND verification IS NOT NULL",
                              (now + DEVICE_TTL, uid, now)).rowcount == 1

    def listing(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute("SELECT id, label, created, verification FROM devices WHERE expires > ? ORDER BY created DESC",
                              (int(time.time()),)).fetchall()
        return [{"id": uid, "label": label, "verification": verification, "created_at": datetime.fromtimestamp(
            created, timezone.utc).isoformat()} for uid, label, created, verification in rows]

    def revoke(self, uid: str) -> None:
        with self.connect() as db:
            db.execute("DELETE FROM devices WHERE id = ?", (uid,))


class MobileGate(SecurityGateMiddleware):
    def __init__(self, app, devices: Devices):
        super().__init__(app, session_mgr=None)
        self.devices = devices

    async def dispatch(self, request: Request, call_next):
        path, method = request.url.path, request.method
        if request.headers.get("host", "") != self.devices.host:
            return self.response(JSONResponse({"detail": "Host not allowed"}, status_code=400))
        if (request.headers.get(OWNER_HEADER) or request.headers.get(HELPER_HEADER)
                or any(name.startswith(OWNER_COOKIE) for name in request.cookies)):
            return self.response(JSONResponse({"detail": "Локальный ключ здесь не принимается"}, status_code=401))
        if path.startswith("/auth/"):
            return self.response(JSONResponse({"detail": "Локальный вход здесь недоступен"}, status_code=403))
        if method not in ("GET", "HEAD") and request.headers.get("origin") != self.devices.origin:
            return self.response(JSONResponse({"detail": "Origin not allowed"}, status_code=403))
        if path == "/pair" and method == "POST":
            length = request.headers.get("content-length", "")
            if not re.fullmatch(r"[0-9]{1,3}", length) or int(length) > 512:
                return self.response(JSONResponse({"detail": "Недопустимый размер запроса"}, status_code=413))
        if (path == "/pair" and method in ("GET", "POST")) or (
                method in ("GET", "HEAD") and (path in PAIR_ASSETS or path == "/pair/status")):
            return self.response(await call_next(request))
        if method in ("GET", "HEAD") and path == "/api/health":
            return self.response(await call_next(request))
        device = self.devices.device(request.cookies.get(COOKIE, ""))
        if not device:
            if method == "GET" and path == "/":
                return self.response(RedirectResponse("/pair", status_code=303))
            return self.response(JSONResponse({"detail": "Привяжите телефон в Студии на ПК"}, status_code=401))
        # This listener never honors local owner/helper credentials. Use the same
        # project readers without giving the device an owner Actor or token.
        request.state.mobile_device = device
        allowed = (method in ("GET", "HEAD") and (
            path == "/" or path.startswith("/static/") or path in READ_GLOBAL
            or READ.fullmatch(path) or READ_LEGACY.fullmatch(path)
        )) or (method == "POST" and WRITE.fullmatch(path))
        if not allowed:
            return self.response(JSONResponse({"detail": "Это действие доступно в Студии на ПК"}, status_code=403))
        return self.response(await call_next(request), frame=path.startswith(("/static/tools/", "/api/workbench/ui/")))

    @classmethod
    def response(cls, response: Response, *, frame: bool = False) -> Response:
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Content-Security-Policy"] = build_csp(ancestors="'self'" if frame else "'none'")
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if frame else "DENY"
        return cls._secure(response)


class PairLabel(BaseModel):
    label: str = Field(default="Телефон", min_length=1, max_length=60)


class PairCode(BaseModel):
    code: str | None = Field(default=None, min_length=43, max_length=43)
    short: str | None = Field(default=None, min_length=8, max_length=16)


def register_mobile_routes(app, devices: Devices | None, web_dir: Path, mobile_only: bool,
                           state_dir: Path | None = None) -> None:
    """``devices`` is the entrance given at start. On the owner's Studio the entrance may change while it runs
    (access from a phone switched on or off in its window): the routes read ``app.state.mobile_devices``."""
    app.state.mobile_devices = devices
    if mobile_only:
        @app.get("/pair", include_in_schema=False)
        def pair_page():
            return FileResponse(web_dir / "mobile-pair.html")

        @app.post("/pair", include_in_schema=False)
        def pair_device(req: PairCode):
            assert devices is not None
            if req.code:
                credential = devices.claim(req.code)
                if credential is None:
                    raise HTTPException(400, "Код истёк или уже использован. Откройте новый QR на ПК.")
            elif req.short:
                credential = devices.claim_short(req.short)
                if credential is None:
                    raise HTTPException(400, "Код не подошёл. Проверьте его или покажите новый код в Студии на ПК: "
                                             "после пяти ошибок подряд код перестаёт действовать.")
            else:
                raise HTTPException(400, "Нужен код с ПК")
            response = Response(status_code=204)
            response.set_cookie(COOKIE, credential, max_age=DEVICE_TTL, secure=True, httponly=True, samesite="strict")
            return response

        @app.get("/pair/status", include_in_schema=False)
        def pair_status(request: Request):
            assert devices is not None
            return devices.pairing_state(request.cookies.get(COOKIE, ""))

        return

    def current() -> Devices | None:
        return app.state.mobile_devices

    def phones() -> Devices | None:
        """The list of phones, also while the entrance is off: a phone can always be unlinked."""
        return current() or (Devices(state_dir, None) if state_dir is not None else None)

    @app.get("/api/mobile-device/status")
    def device_status():
        devices, known = current(), phones()
        return {"enabled": devices is not None, "origin": devices.origin if devices else None,
                "devices": known.listing() if known else []}

    @app.post("/api/mobile-device/pairings")
    def issue_pairing(req: PairLabel):
        devices = current()
        if devices is None:
            raise HTTPException(409, "Вход с телефона выключен")
        from qrcode import make
        from qrcode.image.pure import PyPNGImage

        url, short = devices.pairing(req.label.strip() or "Телефон")
        png = io.BytesIO()
        make(url, image_factory=PyPNGImage).save(png)
        result = {"url": url, "short": short, "qr": "data:image/png;base64," + base64.b64encode(png.getvalue()).decode(),
                  "expires_in": PAIR_TTL}
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @app.delete("/api/mobile-device/{uid}", status_code=204)
    def revoke_device(uid: str):
        devices = phones()
        if devices is not None:
            devices.revoke(uid)
        return Response(status_code=204)

    @app.post("/api/mobile-device/{uid}/approve", status_code=204)
    def approve_device(uid: str):
        devices = current()
        if devices is None or not devices.approve(uid):
            raise HTTPException(404, "Запрос привязки истёк или уже подтверждён")
        return Response(status_code=204)
