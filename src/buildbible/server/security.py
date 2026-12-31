"""Security gate for the local Studio server (package 0B, WeLizard/BuildBible#2).

Threat model (WeLizard/BuildBible#1): BuildBible protects cooperating local
writers and the owner's decisions from accidental or forged use. It does not
claim protection from an arbitrary process running as the same OS user.

Rules enforced here, independent of individual route code (fail-closed):

* Only loopback ``Host`` names are served (DNS-rebinding guard).
* Every ``/api/*`` route except a small public allowlist requires an owner
  session: the ``X-BuildBible-Owner-Token`` header or the HttpOnly cookie
  issued by ``/auth/bootstrap``. A loopback client address alone grants nothing.
* A cookie-authenticated state-changing request must come from the Studio's own
  origin. Header-authenticated requests are exempt: a browser cannot attach a
  custom header cross-origin without CORS, and no CORS is enabled.
* Every response carries a restrictive Content-Security-Policy.
"""
from __future__ import annotations

import re
import secrets
from typing import Iterable, Optional
from urllib.parse import urlsplit

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

OWNER_HEADER = "X-BuildBible-Owner-Token"
OWNER_COOKIE = "buildbible_owner_token"
# The owner's local helper (the screenshot helper) has no cookie. Its token (core/helper_token.py)
# opens exactly these routes, only from a loopback client address; it never makes the caller the owner.
HELPER_HEADER = "X-BuildBible-Helper-Token"
HELPER_ROUTES = (("GET", re.compile(r"^/api/snip/projects$")),
                 ("GET", re.compile(r"^/api/snip/next$")),
                 ("POST", re.compile(r"^/api/connected/[^/]+/snapshots$")))
LOOPBACK_CLIENTS = frozenset({"127.0.0.1", "::1", "testclient"})  # "testclient" is the in-process test transport

DEFAULT_ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "testserver"})
PUBLIC_API_PATHS = frozenset({"/api/session", "/api/health"})
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


# Names no file: the owner starts BuildBible from his own shortcut, and a named file sent him to another
# launcher with other data.
SIGN_IN_HINT = ("Вход не выполнен. Запустите BuildBible ещё раз тем ярлыком, которым обычно запускаете, — он выполнит "
                "вход; работающая Студия при этом не перезапустится.")


def owner_cookie(request: Request, session_mgr) -> Optional[str]:
    """The owner token a browser sent: this Studio's own cookie, or the earlier common one. Only a
    token that verifies is returned, so a stale cookie of another Studio on the same computer is skipped."""
    for name in (session_mgr.cookie_name, OWNER_COOKIE):
        token = request.cookies.get(name)
        if token and session_mgr.verify_owner_token(token):
            return token
    return None


def set_owner_cookies(response: Response, session_mgr, max_age: int) -> Response:
    for name in dict.fromkeys((session_mgr.cookie_name, OWNER_COOKIE)):
        response.set_cookie(name, session_mgr.owner_token, max_age=max_age, httponly=True, samesite="strict", path="/")
    return response


TOOL_PAGES = ("/static/tools/", "/api/workbench/ui/")  # BuildBible's and plugins' tool pages: shown inside Studio only


def build_csp(frame_sources=(), ancestors: str = "'none'", wasm: bool = False) -> str:
    """CSP for every response. The Studio shows inside itself only its own tool pages (``'self'``), the
    owner's registered programs on this computer and what extensions allow; nobody may show the Studio
    inside another page (``ancestors``), except the Studio itself for its tool pages.

    ``wasm`` lets a tool page compile WebAssembly (``'wasm-unsafe-eval'``): tools run recognition and 3D
    runtimes in the browser itself. It allows no ``eval`` of scripts and no script from elsewhere."""
    frame_src = " ".join(dict.fromkeys(("'self'", *frame_sources)))
    tail = [part if not part.startswith("frame-ancestors") else f"frame-ancestors {ancestors}" for part in _CSP_TAIL]
    base = [_TOOL_SCRIPT_SRC if wasm and part == _SCRIPT_SRC else part for part in _CSP_BASE]
    return "; ".join(base + [f"frame-src {frame_src}"] + tail)


_SCRIPT_SRC = "script-src 'self'"
_TOOL_SCRIPT_SRC = "script-src 'self' 'wasm-unsafe-eval'"
_CSP_BASE = [
    "default-src 'self'",
    _SCRIPT_SRC,
    # The Studio markup uses many inline style attributes; styles cannot run code.
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    # a recording made in the page itself (camera, microphone) is looked at before it is sent anywhere
    "media-src 'self' blob:",
    "connect-src 'self' blob: data:",
    "worker-src 'self' blob:",
    "font-src 'self' data:",
]
_CSP_TAIL = [
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
]

# Policy of the bare core, without extensions.
CONTENT_SECURITY_POLICY = build_csp()


def _host_name(host_header: str) -> str:
    host = host_header.strip().lower()
    if host.startswith("["):  # [::1]:8790
        return host[1:host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


class SecurityGateMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, session_mgr, allowed_hosts: Optional[Iterable[str]] = None):
        super().__init__(app)
        self.session_mgr = session_mgr
        self.allowed_hosts = frozenset(h.lower() for h in (allowed_hosts or DEFAULT_ALLOWED_HOSTS))

    async def dispatch(self, request: Request, call_next):
        if _host_name(request.headers.get("host", "")) not in self.allowed_hosts:
            return self._secure(JSONResponse({"detail": "Host not allowed"}, status_code=400))

        path = request.url.path
        if path.startswith("/api/") and path not in PUBLIC_API_PATHS:
            helper_token = request.headers.get(HELPER_HEADER)
            if helper_token and not request.headers.get(OWNER_HEADER):
                return await self._helper(request, call_next, helper_token)
            header_token = request.headers.get(OWNER_HEADER)
            if header_token:
                if not self.session_mgr.verify_owner_token(header_token):
                    return self._secure(JSONResponse({"detail": "Invalid owner token"}, status_code=401))
            elif owner_cookie(request, self.session_mgr):
                if request.method not in SAFE_METHODS and not self._same_origin(request):
                    return self._secure(JSONResponse(
                        {"detail": "Cross-origin state change rejected"}, status_code=403))
            else:
                return self._secure(JSONResponse({"detail": SIGN_IN_HINT}, status_code=401))

        response = await call_next(request)
        if path.startswith(TOOL_PAGES):  # a tool page may be shown inside the Studio's own pages, nowhere else
            response.headers["Content-Security-Policy"] = build_csp(self._frames(request), ancestors="'self'", wasm=True)
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
        else:
            response.headers["Content-Security-Policy"] = build_csp(self._frames(request))
        return self._secure(response)

    @staticmethod
    def _frames(request: Request):
        """What the Studio's pages may show inside themselves: extensions' origins and the owner's programs."""
        sources = list(getattr(request.app.state, "csp_frame_sources", ()))
        provider = getattr(request.app.state, "csp_frame_provider", None)
        if provider is not None:
            try:
                sources += list(provider())
            except Exception:  # a broken registry must not take the Studio's pages down
                pass
        return sources

    async def _helper(self, request: Request, call_next, token: str):
        expected = getattr(request.app.state, "helper_token", None)
        in_scope = any(request.method == m and rx.match(request.url.path) for m, rx in HELPER_ROUTES)
        client = request.client.host if request.client else ""
        if not expected or not secrets.compare_digest(token.strip(), expected):
            return self._secure(JSONResponse({"detail": "Invalid helper token"}, status_code=401))
        if client not in LOOPBACK_CLIENTS:
            return self._secure(JSONResponse({"detail": "Helper token works from this computer only"}, status_code=403))
        if not in_scope:
            return self._secure(JSONResponse({"detail": "The helper token does not cover this route"}, status_code=403))
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = build_csp(getattr(request.app.state, "csp_frame_sources", ()))
        return self._secure(response)

    @staticmethod
    def _same_origin(request: Request) -> bool:
        """Fail-closed check for cookie-authenticated state changes.

        At least one trustworthy browser signal must confirm the Studio's own
        origin; a request carrying neither is rejected. ``Origin`` is compared
        with scheme and host, not host alone.
        """
        fetch_site = request.headers.get("sec-fetch-site")
        origin = request.headers.get("origin")
        if fetch_site is None and origin is None:
            return False
        if fetch_site is not None and fetch_site != "same-origin":
            return False
        if origin is not None:
            expected = f"{request.url.scheme}://{request.headers.get('host', '')}".lower()
            if origin.lower() != expected:
                return False
        return True

    @staticmethod
    def _secure(response: Response) -> Response:
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response
