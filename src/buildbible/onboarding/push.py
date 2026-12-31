"""Browser notifications (V-111, part 1): «an agent finished or waits for you» on the owner's phone.

The owner turns them on in the Studio (at the foot of the main page): the browser gives a subscription (the push
service's address and the keys to encrypt for it), the Studio keeps it here, in the state folder of this computer.
Once a minute a background thread compares «Ждут меня» across all projects with what it already told about and sends
what is new: one notification per item, or one summary when many came at once. Sent with the Web Push standard
(RFC 8030, the message encrypted by RFC 8291, the sender signed by RFC 8292); nothing about a project is stored here
but the keys of the items already told about.

The encryption and the signature come from two small libraries (``http_ece``, ``py_vapid``); without them the Studio
works as before and the screen says what is missing.
"""
from __future__ import annotations

import base64
import binascii
import ipaddress
import json
import logging
import secrets
import socket
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote, urlsplit

from . import changes as ch

PUSH_DIR = "push"
KEY_FILE = "vapid.pem"
SUBS_FILE = "subscriptions.json"
SENT_FILE = "sent.json"
EVERY = 60.0
FIRST_DELAY = 20.0
REMEMBER_DAYS = 14
# An item without its own time (a paused duty, an agent's question) that left the list and came back later is news
# again; a short absence (a project read badly once) is not.
GONE_GRACE = timedelta(minutes=10)
MAX_DEVICES = 20
GROUP_OVER = 3
TTL = 24 * 3600
TEXT_LIMIT = 300
TITLE_LIMIT = 120
SEND_TIMEOUT = 15.0
# The same words as «Ждут меня» on the screen (``ASKS`` in web/now.js); a test keeps the two lists equal.
KIND_LABEL = {
    "question": "вопрос проекта", "agent_question": "агент ждёт вашего ответа",
    "acceptance": "сделано, примите или верните", "failed": "сделано, но проверки не прошли",
    "conveyor_review": "сделано, годится или переделать?", "conveyor_product": "принято, посмотрите в готовом проекте",
    "conveyor_stale": "сделано по старому образцу", "run_done": "агент закончил и написал вам",
    "duty_report": "сообщение агента", "duty_paused": "дежурный агент остановлен",
    "duty_failed": "дежурный агент не справился",
    "card_review": "карточка готова, утвердить?",
    "said_tasks": "агенты написали об этом в списке задач",
}
_lock = threading.RLock()
_tick_lock = threading.Lock()
_resets = [0]  # how many times the list of told items was dropped (turning on anew); a round in flight then yields
log = logging.getLogger(__name__)


def available() -> bool:
    try:
        import http_ece  # noqa: F401
        import py_vapid  # noqa: F401
    except ImportError:
        return False
    return True


MISSING = "Для уведомлений нужны пакеты http-ece и py-vapid: поставьте зависимости BuildBible заново (pip install -e .)"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _dir(state_dir: Path) -> Path:
    return Path(state_dir) / PUSH_DIR


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---- The Studio's own signing key ---------------------------------------------------------------------------------

def _vapid(state_dir: Path):
    """The key the push services know this Studio by; made once and kept in the state folder."""
    from py_vapid import Vapid02

    path = _dir(state_dir) / KEY_FILE
    with _lock:
        if path.is_file():
            return Vapid02.from_file(str(path))
        key = Vapid02()
        key.generate_keys()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{KEY_FILE}-{secrets.token_hex(4)}")
        tmp.write_bytes(key.private_pem())
        tmp.replace(path)
        return key


def public_key(state_dir: Path) -> str:
    from cryptography.hazmat.primitives import serialization

    raw = _vapid(state_dir).public_key.public_bytes(serialization.Encoding.X962,
                                                    serialization.PublicFormat.UncompressedPoint)
    return _b64(raw)


# ---- Devices ------------------------------------------------------------------------------------------------------

def _devices(state_dir: Path) -> List[Dict[str, Any]]:
    data = ch._read_json(_dir(state_dir) / SUBS_FILE, [])
    return [d for d in data if isinstance(d, dict) and d.get("id") and d.get("endpoint")] if isinstance(data, list) else []


def _save_devices(state_dir: Path, devices: List[Dict[str, Any]]) -> None:
    ch._write_json(_dir(state_dir) / SUBS_FILE, devices)


def devices(state_dir: Path) -> List[Dict[str, Any]]:
    """What the screen shows of a device: no keys and no address of the push service."""
    return [{k: d.get(k) for k in ("id", "label", "created_at", "last_ok", "last_error")} for d in _devices(state_dir)]


def _addresses(host: str) -> List[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not (ip.is_multicast or ip.is_reserved)


def check_endpoint(endpoint: str, *, resolve: bool = True) -> List[str]:
    """A push service's address from the browser. Only a public HTTPS name that leads into the internet: the Studio
    sends to it from this computer, so an address inside the home network or of this computer is refused, also when
    a public-looking name points there. Returns the checked addresses: the message goes to one of them, so the name
    cannot point elsewhere between the check and the sending."""
    if not isinstance(endpoint, str) or len(endpoint) > 2048:
        raise ValueError("Адрес службы уведомлений слишком длинный")
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").rstrip(".").lower()
    if parts.scheme != "https" or not host or parts.username or parts.password:
        raise ValueError("Браузер дал адрес службы уведомлений не по HTTPS")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("В адресе службы уведомлений неверный порт") from None
    if port not in (None, 443):
        raise ValueError("Служба уведомлений должна быть на стандартном порту HTTPS")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("Служба уведомлений должна быть указана именем, а не IP-адресом")
    if "." not in host or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home")):
        raise ValueError("Служба уведомлений должна быть в интернете, а не в домашней сети")
    if not resolve:
        return []
    try:
        addresses = _addresses(host)
    except (OSError, UnicodeError):
        raise ConnectionError("Имя службы уведомлений сейчас не находится: нет связи?") from None
    if not addresses or not all(_public(a) for a in addresses):
        raise ValueError("Служба уведомлений должна быть в интернете, а не в домашней сети")
    return addresses


def _subject(origin: str) -> str:
    """Who sends, for the push service: the Studio's public address. Never the owner's e-mail."""
    parts = urlsplit(origin or "")
    if parts.scheme == "https" and parts.hostname and "." in parts.hostname:
        return f"https://{parts.hostname}"
    return "https://localhost"


def subscribe(state_dir: Path, *, endpoint: str, p256dh: str, auth: str, label: str = "",
              origin: str = "") -> Dict[str, Any]:
    if not available():
        raise RuntimeError(MISSING)
    try:
        check_endpoint(endpoint)
    except ConnectionError as exc:
        raise ValueError(str(exc)) from None
    try:
        key, secret = _unb64(p256dh), _unb64(auth)
    except (binascii.Error, ValueError):
        raise ValueError("Ключи подписки браузера повреждены") from None
    if len(key) != 65 or key[0] != 4 or len(secret) != 16:
        raise ValueError("Ключи подписки браузера повреждены")
    label = " ".join(str(label or "").split())[:60] or "Браузер"
    with _lock:
        known = _devices(state_dir)
        same = next((d for d in known if d["endpoint"] == endpoint), None)
        if same is None and len(known) >= MAX_DEVICES:
            raise ValueError(f"Уведомления включены уже на {MAX_DEVICES} устройствах: отключите лишние")
        if not known:
            # Turned on anew: what waits already is not news. Without the list of told items the next round only
            # remembers what waits (kept on disk, so a restart of the Studio in between changes nothing).
            (_dir(state_dir) / SENT_FILE).unlink(missing_ok=True)
            _resets[0] += 1
        device = same or {"id": "d-" + secrets.token_hex(6), "created_at": _now()}
        device.update({"endpoint": endpoint, "p256dh": p256dh, "auth": auth, "label": label,
                       "subject": _subject(origin), "last_error": None})
        if same is None:
            known.append(device)
        _save_devices(state_dir, known)
    public_key(state_dir)  # the key exists before the first message
    return {k: device.get(k) for k in ("id", "label", "created_at", "last_ok", "last_error")}


def unsubscribe(state_dir: Path, device_id: str) -> bool:
    with _lock:
        known = _devices(state_dir)
        left = [d for d in known if d["id"] != device_id]
        if len(left) == len(known):
            return False
        _save_devices(state_dir, left)
        return True


# ---- Sending ------------------------------------------------------------------------------------------------------

def _encrypt(device: Dict[str, Any], payload: bytes) -> bytes:
    import http_ece
    from cryptography.hazmat.primitives.asymmetric import ec

    return http_ece.encrypt(payload, private_key=ec.generate_private_key(ec.SECP256R1()),
                            dh=_unb64(device["p256dh"]), auth_secret=_unb64(device["auth"]), version="aes128gcm")


def _post(url: str, body: bytes, headers: Dict[str, str], address: str) -> Tuple[Optional[int], str]:
    """POST to the checked ``address``; the certificate is still checked against the service's name."""
    import certifi
    import urllib3

    parts = urlsplit(url)
    host = parts.hostname or ""
    pool = urllib3.HTTPSConnectionPool(address, 443, server_hostname=host, assert_hostname=host,
                                       cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(),
                                       timeout=urllib3.Timeout(total=SEND_TIMEOUT), retries=False)
    try:
        response = pool.urlopen("POST", parts.path + (f"?{parts.query}" if parts.query else ""), body=body,
                                headers={**headers, "Host": parts.netloc}, redirect=False, preload_content=True)
    except urllib3.exceptions.HTTPError as exc:
        return None, f"Нет связи со службой уведомлений ({type(exc).__name__})"
    finally:
        pool.close()
    return response.status, ""  # the service's words stay out of the screen: only the status is shown


def send(state_dir: Path, device: Dict[str, Any], message: Dict[str, Any], *, urgent: bool = False
         ) -> Tuple[Optional[int], str]:
    """One message to one device. Returns the push service's status and its words."""
    addresses = check_endpoint(device["endpoint"])  # resolved again: the name may point elsewhere by now
    parts = urlsplit(device["endpoint"])
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "sub": device.get("subject") or "https://localhost",
              "exp": int(time.time()) + 12 * 3600}
    headers = {**_vapid(state_dir).sign(claims), "TTL": str(TTL), "Content-Encoding": "aes128gcm",
               "Content-Type": "application/octet-stream", "Urgency": "high" if urgent else "normal"}
    plain = json.dumps(message, ensure_ascii=False).encode("utf-8")
    if len(plain) > 3000:  # a push message holds about 4 KB with its encryption
        plain = json.dumps({**message, "body": _cut(message.get("body", ""), 200)}, ensure_ascii=False).encode("utf-8")
    body = _encrypt(device, plain)
    return _post(device["endpoint"], body, headers, addresses[0])


def notify(state_dir: Path, messages: Iterable[Dict[str, Any]], only: Optional[str] = None) -> List[Dict[str, Any]]:
    """Send to every device (or one). A device the push service no longer knows (404, 410) is forgotten: the
    browser dropped the subscription, the owner turns it on there again."""
    messages = list(messages)
    report, gone, results = [], set(), {}
    for device in _devices(state_dir):
        if only and device["id"] != only:
            continue
        ok, detail, reached = True, "", []
        for number, message in enumerate(messages):
            try:
                status, words = send(state_dir, device, message)
            except (ValueError, ConnectionError) as exc:
                status, words = None, str(exc)
            except Exception as exc:  # noqa: BLE001 - one broken device or key must not stop the others
                log.exception("Уведомление не отправлено")
                status, words = None, f"Студия не смогла подготовить уведомление ({type(exc).__name__})"
            if status in (404, 410):
                gone.add(device["id"])
                ok, detail = False, "Браузер отключил эту подписку: включите уведомления на устройстве заново"
                break
            if status in (401, 403):
                ok, detail = False, (f"Служба уведомлений не узнаёт ключ Студии (ответ {status}): выключите уведомления "
                                     "на этом устройстве и включите заново")
            elif status is None:
                ok, detail = False, words or "Нет связи со службой уведомлений"
            elif not 200 <= status < 300:
                ok, detail = False, f"Служба уведомлений ответила {status}"
            else:
                reached.append(number)
        results[device["id"]] = (ok, detail)
        report.append({"id": device["id"], "label": device.get("label"), "ok": ok, "detail": detail, "reached": reached})
    with _lock:
        known = _devices(state_dir)
        for device in known:
            if device["id"] in results:
                ok, detail = results[device["id"]]
                if ok:
                    device["last_ok"], device["last_error"] = _now(), None
                else:
                    device["last_error"] = detail
        _save_devices(state_dir, [d for d in known if d["id"] not in gone])
    return report


# ---- What to tell about -------------------------------------------------------------------------------------------

def item_key(project_id: str, item: Dict[str, Any]) -> str:
    """The same item of «Ждут меня» as the screen picks it (``keyOf`` in web/home.js)."""
    return f"{project_id}|{item.get('kind')}|{item.get('target')}"


COMES_AGAIN = frozenset({"acceptance", "failed", "agent_question", "conveyor_review", "card_review", "run_done"})


def _told_key(project_id: str, item: Dict[str, Any]) -> str:
    # A new result of the same task or a conversation that ended again is news again: its time is part of it. The other
    # kinds are told once however their time moves (a thing made on an old input goes stale once more by the next version).
    return f"{item_key(project_id, item)}|{(item.get('at') or '') if item.get('kind') in COMES_AGAIN else ''}"


def _cut(text: str, limit: int = TEXT_LIMIT) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _messages(news: List[Tuple[Dict[str, Any], Dict[str, Any]]]) -> List[Tuple[Dict[str, Any], List[int]]]:
    """Notifications for new items (project row, item) — each apart, or one summary when there are many — and which of the
    items each one tells about."""
    if not news:
        return []
    if len(news) > GROUP_OVER:
        per: Dict[str, int] = {}
        for row, _ in news:
            per[row["name"]] = per.get(row["name"], 0) + 1
        return [({"title": f"Ждут меня: новых {len(news)}",
                  "body": _cut("; ".join(f"{name} — {n}" for name, n in per.items())),
                  "url": "/?view=attention", "tag": "bb-attention"}, list(range(len(news))))]
    out = []
    for number, (row, item) in enumerate(news):
        label = KIND_LABEL.get(str(item.get("kind")), "ждёт вас")
        lead = f"{str(item['title']).rstrip('. ')}. " if item.get("title") else ""  # what it is about, then the words of the agent
        key = item_key(row["id"], item)
        out.append(({"title": _cut(f"{row['name']}: {label}", TITLE_LIMIT), "body": _cut(lead + (item.get("text") or "")),
                     "url": f"/?view=attention&wait={quote(key, safe='')}", "tag": key}, [number]))
    return out


def tick(state_dir: Path, waiting: Callable[[], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """One round: what is new in «Ждут меня» since the last round goes to the devices. ``waiting`` gives the rows of
    /api/attention (id, name, items). The first round after turning on only remembers what already waits."""
    state_dir = Path(state_dir)
    with _tick_lock:  # the background round and the first round after turning on never overlap
        return _tick(state_dir, waiting)


def _tick(state_dir: Path, waiting: Callable[[], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    if not _devices(state_dir):
        return []
    resets = _resets[0]
    sent_path = _dir(state_dir) / SENT_FILE
    sent = ch._read_json(sent_path, None)
    first = not isinstance(sent, dict)
    # told: key -> when the item was last seen in the list
    told: Dict[str, str] = sent.get("told", {}) if isinstance(sent, dict) and isinstance(sent.get("told"), dict) else {}
    current: Dict[str, Tuple[Dict[str, Any], Dict[str, Any]]] = {}
    for row in waiting():
        for item in row.get("items", []):
            current[_told_key(row["id"], item)] = (row, item)
    # A conversation the owner turned quiet is remembered as told: turning it back on is no news about it.
    news = [] if first else [(key, pair) for key, pair in current.items() if key not in told and not pair[1].get("quiet")]
    planned = _messages([pair for _, pair in news])
    report = notify(state_dir, [message for message, _ in planned]) if planned else []
    reached = {n for r in report for n in r.get("reached", [])}
    # What reached no device is tried again next round; a device that keeps failing shows its error on the screen.
    retry = {news[i][0] for number, (_, items) in enumerate(planned) if number not in reached for i in items}
    now = datetime.now(timezone.utc)
    seen = now.isoformat(timespec="seconds")
    long_ago = (now - timedelta(days=REMEMBER_DAYS)).isoformat(timespec="seconds")
    lately = (now - GONE_GRACE).isoformat(timespec="seconds")
    # An item with its own time stays known for two weeks; one without it is forgotten soon after it left the list.
    told = {k: at for k, at in told.items() if k not in current and at >= (long_ago if not k.endswith("|") else lately)}
    told.update({key: seen for key in current if key not in retry})
    with _lock:
        if _resets[0] == resets:  # turned on anew meanwhile: the next round starts from what waits then
            ch._write_json(sent_path, {"told": told, "at": _now()})
    return report


def remember_now(state_dir: Path, waiting: Callable[[], List[Dict[str, Any]]]) -> None:
    """Right after turning on: remember what waits now, so what comes a moment later is news already (the background
    round may be up to a minute away)."""
    if not (_dir(state_dir) / SENT_FILE).is_file():
        tick(state_dir, waiting)


class Notifier:
    """The background round, like the machine look-over: shortly after the start and then once a minute. Does
    nothing while no device has notifications on."""

    def __init__(self, state_dir: Path, waiting: Callable[[], List[Dict[str, Any]]],
                 first_delay: float = FIRST_DELAY, every: float = EVERY):
        self.state_dir, self.waiting, self.first_delay, self.every = Path(state_dir), waiting, first_delay, every
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self.thread is None and available():
            self.thread = threading.Thread(target=self._loop, name="push-notifier", daemon=True)
            self.thread.start()

    def _loop(self) -> None:
        delay = self.first_delay
        while not self.stop_event.wait(delay):
            try:
                tick(self.state_dir, self.waiting)
            except Exception:  # noqa: BLE001 - a failed round must not stop the next one
                log.exception("Круг уведомлений не удался, следующий через минуту")
            delay = self.every

    def stop(self) -> None:
        self.stop_event.set()
