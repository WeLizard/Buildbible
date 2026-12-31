"""The one full Studio behind the authenticated HTTPS gateway.

The private reverse proxy authenticates the owner and the guest and overwrites both gateway headers
on every upstream request. This wrapper maps the verified identity to the Studio's own owner token
or to the read-only guest app; the owner gets the same full Studio as at home, the guest only the
guest view. In frontend mode, project APIs belong to the authenticated project PC relay.

While the PC is unreachable the gateway hands project requests to this frontend. An order that carries its key (a
task, a note, an agent run; ``server/pc_queue.py``) waits here — command and state only, no project data — and is
delivered to the PC when the relay answers again; everything else is refused as before (V-112).
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import ssl
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote, urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .app import create_app
from .household_guest import create_guest_app
from .idempotency import QUERY, order_key
from .mobile_device import validate_origin
from .pc_queue import BODY_LIMIT, KEY, OrderQueue, deliver, order_route
from .public_policy import READ_METHODS, pc_owner_route
from .security import HELPER_HEADER, OWNER_HEADER, SecurityGateMiddleware
from .squeeze import Squeezed

GATEWAY_KEY = "x-buildbible-gateway-key"
GATEWAY_USER = "x-buildbible-gateway-user"
_CREDENTIAL_HEADERS = frozenset({
    GATEWAY_KEY, GATEWAY_USER, OWNER_HEADER.lower(), HELPER_HEADER.lower(),
    "authorization", "cookie",
})
_GUEST_READ = re.compile(r"/guest/(?:doc/[a-z-]+)?")
_FRONTEND_READ = frozenset({"/", "/api/health", "/api/session"})
QUEUE_PATH = "/pc-queue"
_QUEUE_ITEM = re.compile(rf"{QUEUE_PATH}/([A-Za-z0-9-]{{16,64}})")
_QUEUED = "Ждёт домашний ПК: поручение уйдёт, когда ПК включится"
_SETTLED = {"delivered": "Это поручение уже передано на ПК", "failed": "ПК уже отказал в этом поручении"}
log = logging.getLogger(__name__)


class _Queued:
    """Marker: the owner's order waits for the PC (the body is read in ``__call__``)."""

    def __init__(self, key: str):
        self.key = key


class PublicStudio:
    """Serve the full Studio to the owner and the guest view to the guest through the gateway."""

    def __init__(self, studio, guest: ASGIApp, *, origin: str, gateway_key: str,
                 owner_user: str, guest_user: str, server_shell: bool = False,
                 queue: Optional[OrderQueue] = None):
        self.origin = validate_origin(origin)
        self.host = urlsplit(self.origin).netloc
        if not re.fullmatch(r"[0-9a-f]{64}", gateway_key):
            raise ValueError("Для HTTPS-шлюза нужен отдельный случайный ключ из 32 байт")
        if not owner_user or not guest_user or owner_user == guest_user:
            raise ValueError("Для владельца и гостя нужны разные учётные записи")
        if not isinstance(server_shell, bool):
            raise ValueError("server_shell must be a boolean")
        self.server_shell = server_shell
        self.gateway_key = gateway_key.encode("ascii")
        self.owner_user = owner_user
        self.guest_user = guest_user
        self.studio = studio
        self.guest = guest
        self.queue = queue if server_shell else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.studio(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return

        async def uncached(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                # The code of the screen holds nothing of his: the browser keeps it and only asks whether it has changed.
                headers["Cache-Control"] = "private, no-cache" if scope["path"].startswith("/static/") else "private, no-store"
                if "set-cookie" in headers:
                    del headers["set-cookie"]
            await send(message)

        app, forwarded = self._route(scope)
        if isinstance(app, _Queued):
            app = await self._enqueue(app.key, scope, receive)
        await Squeezed(app)(forwarded, receive, uncached)

    async def _enqueue(self, key: str, scope: Scope, receive: Receive) -> ASGIApp:
        body, more = b"", True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return self._deny(400, "Соединение оборвалось")
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > BODY_LIMIT:
                return self._deny(413, "Поручение слишком большое")
        try:
            order, created = self.queue.put(key, scope["method"], scope["path"], body)
        except ValueError as exc:
            return self._deny(422, str(exc))
        except OSError:
            return self._deny(503, "ПК проекта сейчас недоступен, а очередь поручений не записалась")
        return SecurityGateMiddleware._secure(JSONResponse(
            {"queued": True, "detail": _SETTLED.get(order["state"], _QUEUED) if not created else _QUEUED,
             "order": _public(order), "repeated": not created}, status_code=202))

    def _route(self, scope: Scope) -> tuple[ASGIApp, Scope]:
        headers = Headers(scope=scope)
        if headers.getlist("host") != [self.host]:
            return self._deny(400, "Host не разрешён"), scope

        keys = headers.getlist(GATEWAY_KEY)
        users = headers.getlist(GATEWAY_USER)
        if (len(keys) != 1 or len(users) != 1
                or not hmac.compare_digest(keys[0].encode("latin-1"), self.gateway_key)):
            return self._deny(401, "Нужен вход через HTTPS-шлюз"), scope

        method, path, user = scope["method"], scope["path"], users[0]
        if user == self.guest_user and method in READ_METHODS and path == "/":
            return RedirectResponse("/guest/", status_code=303), scope

        forwarded = {
            **scope,
            "scheme": "https",
            "headers": [(key, value) for key, value in scope["headers"]
                        if key.decode("latin-1").lower() not in _CREDENTIAL_HEADERS],
            "state": {**scope.get("state", {}), "public_gateway": True},
        }
        if user == self.guest_user:
            if method in READ_METHODS and _GUEST_READ.fullmatch(path):
                return self.guest, forwarded
            return self._deny(403, "Операция доступна только владельцу"), scope
        if user != self.owner_user:
            return self._deny(403, "Операция доступна только владельцу"), scope
        if path.startswith("/auth/"):
            return self._deny(403, "Локальный вход через шлюз недоступен"), scope
        if method not in READ_METHODS and (
                headers.getlist("origin") != [self.origin]
                or headers.getlist("sec-fetch-site") not in ([], ["same-origin"])):
            return self._deny(403, "Origin не разрешён"), scope

        # Active reverse proxy routes project reads/writes to the project PC. If such a
        # request lands on the server frontend during an outage, fail closed: do not
        # read or write a second project store or run a tool on the wrong host.
        if self.server_shell:
            frontend = method in READ_METHODS and (path in _FRONTEND_READ or path.startswith("/static/"))
            if self.queue is not None and (path == QUEUE_PATH or path.startswith(QUEUE_PATH + "/")):
                return self._queue_view(method, path), scope
            if not frontend:
                key = order_key(scope)
                if self.queue is not None and key and order_route(method, path) and pc_owner_route(method, path):
                    if not KEY.match(key):
                        return self._deny(422, "Номер поручения — от 16 до 64 латинских букв, цифр и дефисов"), scope
                    return _Queued(key), scope
                if pc_owner_route(method, path):
                    return self._deny(503, "ПК проекта сейчас недоступен"), scope
                return self._deny(403, "Этот маршрут недоступен через удалённую Студию"), scope

        # The verified owner gets the Studio's own owner identity; the real token never reaches the browser.
        token = self.studio.state.session_mgr.owner_token.encode("ascii")
        forwarded["headers"].append((OWNER_HEADER.lower().encode("ascii"), token))
        return self.studio, forwarded

    def _queue_view(self, method: str, path: str) -> ASGIApp:
        """The owner's orders that wait for the PC or were delivered lately; a waiting one may be taken back."""
        if method in READ_METHODS and path == QUEUE_PATH:
            self.queue.prune()
            return SecurityGateMiddleware._secure(JSONResponse(
                {"orders": [_public(o) for o in reversed(self.queue.orders())]}))
        item = _QUEUE_ITEM.fullmatch(path)
        if method == "DELETE" and item:
            if self.queue.remove(item[1]):
                return SecurityGateMiddleware._secure(JSONResponse({"removed": item[1]}))
            return self._deny(409, "Поручение уже передано на ПК или его нет")
        return self._deny(405, "Так с очередью поручений нельзя")

    @staticmethod
    def _deny(status: int, detail: str) -> JSONResponse:
        return SecurityGateMiddleware._secure(JSONResponse({"detail": detail}, status_code=status))


def _public(order: Dict[str, Any]) -> Dict[str, Any]:
    """What the browser sees of an order: no gateway details, the PC's answer as it came."""
    return {k: order.get(k) for k in ("key", "project", "path", "body", "at", "state", "tries", "last_try",
                                       "settled_at", "answer", "detail")}


class RelaySender:
    """Sends a waiting order to the PC through the same relay as the gateway: TLS checked against the relay's own
    CA, the owner's gateway identity, the order key in the query (the relay passes it to the Studio)."""

    def __init__(self, *, url: str, server_name: str, ca_file: Path, gateway_key: str, owner_user: str,
                 origin: str, timeout: float = 30.0):
        import httpx  # the frontend only needs it when it delivers

        if not re.fullmatch(r"[0-9a-f]{64}", gateway_key):
            raise ValueError("Для передачи на ПК нужен ключ шлюза ПК из 32 байт")
        self.url = url.rstrip("/")
        self.server_name = server_name
        self.headers = {"host": urlsplit(origin).netloc, "origin": origin, "content-type": "application/json",
                        "x-buildbible-gateway-user": owner_user, "x-buildbible-gateway-key": gateway_key}
        self.client = httpx.Client(verify=ssl.create_default_context(cafile=str(ca_file)), timeout=timeout,
                                   trust_env=False)
        self._httpx = httpx

    def __call__(self, order: Dict[str, Any]) -> Tuple[Optional[int], Any]:
        url = f"{self.url}{quote(order['path'], safe='/-._~')}?{QUERY}={order['key']}"
        try:
            response = self.client.post(url, headers=self.headers, content=json.dumps(order["body"]).encode("utf-8"),
                                        extensions={"sni_hostname": self.server_name})
        except self._httpx.HTTPError:
            return None, None
        try:
            answer = response.json()
        except ValueError:
            answer = None
        return response.status_code, answer


def deliver_forever(queue: OrderQueue, send, *, every: float = 15.0, stop: Optional[threading.Event] = None) -> None:
    """The frontend's background loop: hand waiting orders to the PC while there are any."""
    stop = stop or threading.Event()
    while not stop.wait(every):
        try:
            if queue.waiting():
                deliver(queue, send)
        except Exception:  # noqa: BLE001 - the loop must outlive any one bad round; the order stays to retry
            log.exception("Передача поручений на ПК не удалась, повтор в следующем круге")


def start_delivery(queue: OrderQueue, relay: Dict[str, Any], *, owner_user: str, origin: str) -> bool:
    """Start handing orders to the PC. A broken relay setting (an unreadable CA or key) is logged and leaves the
    frontend up: orders still wait, they are delivered once the setting is fixed and the service restarted."""
    try:
        sender = RelaySender(url=relay["url"], server_name=relay["server_name"], ca_file=Path(relay["ca_file"]),
                             gateway_key=Path(relay["gateway_key_file"]).read_text(encoding="ascii").strip(),
                             owner_user=owner_user, origin=origin)
    except (OSError, ValueError, KeyError, ssl.SSLError):
        log.exception("Передача поручений на ПК не настроена: поручения ждут, пока настройку не исправят")
        return False
    threading.Thread(target=deliver_forever, args=(queue, sender), name="pc-queue", daemon=True).start()
    return True


def create_configured_public_studio() -> PublicStudio:
    """ASGI factory for the full Studio behind the authenticated HTTPS gateway."""
    config = json.loads(Path(os.environ["BUILDBIBLE_PUBLIC_STUDIO_CONFIG"]).read_text(encoding="utf-8"))
    origin = validate_origin(config["origin"])
    studio = create_app(allowed_hosts=[urlsplit(origin).hostname])
    guest = create_guest_app(snapshot_root=Path(config["snapshot_root"]), project_id=config["project_id"],
                             public_origin=origin, public_gateway=True,
                             display_name=config.get("display_name", "BuildBible"),
                             account_url=config.get("account_url", "/authelia/"))
    queue = None
    pc_queue = config.get("pc_queue")
    if config.get("server_shell", False) and pc_queue:
        queue = OrderQueue(Path(pc_queue["folder"]))
        relay = pc_queue.get("relay")
        if relay:
            start_delivery(queue, relay, owner_user=config["owner_user"], origin=origin)
    return PublicStudio(studio, guest, origin=origin, gateway_key=config["gateway_key"],
                        owner_user=config["owner_user"], guest_user=config["guest_user"],
                        server_shell=config.get("server_shell", False), queue=queue)
