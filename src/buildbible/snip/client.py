"""Delivery to the local Studio: config, helper token, payload, POST, and the outbox when the Studio is away."""
from __future__ import annotations

import base64
import itertools
import json
import os
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

from ..core.helper_token import token_path

DEFAULT_URL = "http://127.0.0.1:8790"
CONFIG = "snip.json"
OUTBOX = "snip_outbox"
_turn = itertools.count()   # two snapshots within one tick of the clock (15 ms on Windows) still go out in the order they were made
HELPER_HEADER = "X-BuildBible-Helper-Token"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def default_state_dir() -> Path:
    from ..storage.db import get_default_db_path
    return get_default_db_path().parent


def check_loopback(url: str) -> str:
    """The helper talks to this computer only: the token must never travel anywhere else."""
    parts = urlsplit(url)
    if parts.scheme != "http" or (parts.hostname or "") not in LOOPBACK:
        raise ValueError("Помощник отправляет снимки только в Студию на этом компьютере (http://127.0.0.1:порт)")
    return url.rstrip("/")


def read_token(state_dir: Path) -> Optional[str]:
    try:
        token = token_path(state_dir).read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return None
    return token or None


def load_config(state_dir: Path) -> Dict[str, Any]:
    try:
        data = json.loads((Path(state_dir) / CONFIG).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(state_dir: Path, config: Dict[str, Any]) -> None:
    path = Path(state_dir) / CONFIG
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(config, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def build_payload(*, note: str, original_png: bytes, preview_png: Optional[bytes], shapes: List[Dict[str, Any]],
                  context: Dict[str, Any], target: Optional[str] = None, private: bool = False,
                  at: Optional[str] = None) -> Dict[str, Any]:
    """The JSON body of ``POST /api/connected/{id}/snapshots``. Markup is data; both pictures are kept."""
    body: Dict[str, Any] = {
        "note": note.strip(), "private": bool(private), "shapes": shapes, "context": context,
        "at": at or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "original_png": base64.b64encode(original_png).decode("ascii"),
    }
    if preview_png is not None and preview_png != original_png:
        body["preview_png"] = base64.b64encode(preview_png).decode("ascii")
    if target and target.strip():
        body["target"] = target.strip()
    return body


class StudioUnavailable(Exception):
    """The Studio did not answer (not started, other port)."""


class StudioRefused(Exception):
    """The Studio answered with an error; ``detail`` is for the person."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


def _request(url: str, token: str, method: str, body: Optional[bytes] = None, timeout: float = 20.0) -> Any:
    request = urllib.request.Request(url, data=body, method=method, headers={
        HELPER_HEADER: token, **({"Content-Type": "application/json"} if body is not None else {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("detail", "")
        except (ValueError, AttributeError):
            detail = ""
        raise StudioRefused(exc.code, detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False))
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        why = getattr(exc, "reason", exc)
        if body is not None and isinstance(why, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            # a refusing Studio answers and hangs up before it has taken the body: the answer is lost, so ask without a body
            parts = urlsplit(url)
            _request(f"{parts.scheme}://{parts.netloc}/api/snip/projects", token, "GET", timeout=timeout)
        raise StudioUnavailable(str(exc))


def list_projects(url: str, token: str, timeout: float = 4.0) -> List[Dict[str, str]]:
    return _request(check_loopback(url) + "/api/snip/projects", token, "GET", timeout=timeout)


def next_trigger(url: str, token: str, timeout: float = 3.0) -> Optional[Dict[str, Any]]:
    """The Studio's «Снимок» button leaves a trigger; the helper takes it here (and so proves it is alive)."""
    return (_request(check_loopback(url) + "/api/snip/next", token, "GET", timeout=timeout) or {}).get("trigger")


def post_snapshot(url: str, token: str, project_id: str, payload: Dict[str, Any], timeout: float = 30.0) -> Dict[str, Any]:
    from urllib.parse import quote
    return _request(f"{check_loopback(url)}/api/connected/{quote(project_id, safe='')}/snapshots", token, "POST",
                    json.dumps(payload, ensure_ascii=False).encode("utf-8"), timeout)


def save_outbox(state_dir: Path, project_id: str, payload: Dict[str, Any]) -> Path:
    """The Studio is not running: keep the snapshot on disk and send it at the next start."""
    folder = Path(state_dir) / OUTBOX
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}-{next(_turn):05d}-{uuid.uuid4().hex[:6]}.json"
    path.write_text(json.dumps({"project": project_id, "payload": payload}, ensure_ascii=False), encoding="utf-8")
    return path


def flush_outbox(state_dir: Path, send: Callable[[str, Dict[str, Any]], Any]) -> int:
    """Send what waits in the outbox; stop at the first failure. Returns how many went out."""
    sent = 0
    folder = Path(state_dir) / OUTBOX
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            send(item["project"], item["payload"])
        except StudioUnavailable:
            break
        except (StudioRefused, ValueError, KeyError, OSError):
            path.rename(path.with_suffix(".rejected"))  # a bad item must not block the ones behind it
            continue
        path.unlink()
        sent += 1
    return sent
