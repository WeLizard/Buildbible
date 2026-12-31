"""An agent's report in another language, in Russian, for the owner's screen.

The text never leaves this computer: a local translation model answers (``extensions/motion_studio/translator``).
A finished translation is kept in the state folder, so the same report is translated once.
"""
from __future__ import annotations

import hashlib
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from . import jobs, machine_lock
from .changes import _read_json, _write_json

FILE = "translations.json"
KEEP = 400  # the latest translations; an older report is translated again when it is opened
LIMIT = 20000
_lock = threading.Lock()


def _kept(state_dir: Path) -> Dict[str, Any]:
    data = _read_json(Path(state_dir) / FILE, None)
    return data if isinstance(data, dict) else {}


def to_russian(state_dir: Path, text: str) -> str:
    """The text in Russian. ``ValueError`` says in the owner's words why there is no translation now."""
    text = (text or "").strip()
    if not text or len(text) > LIMIT:
        raise ValueError("Текст пустой или слишком длинный для перевода")
    key = hashlib.sha256(text.encode("utf-8")).hexdigest()
    with _lock:  # one at a time: a second opening of the same report waits for the first
        known = _kept(state_dir).get(key)
        if isinstance(known, dict) and known.get("ru"):
            return known["ru"]
        if machine_lock.holder(jobs.GPU_LOCK):
            raise ValueError("Видеокарта занята заданием, поэтому перевести сейчас нельзя. Попробуйте позже")
        from ..extensions.motion_studio import translator  # lazy: a Studio without the translator still starts
        russian = translator.translate_en_ru(text, Path(state_dir))
        kept = {**_kept(state_dir), key: {"ru": russian, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}}
        newest = sorted(kept, key=lambda k: str(kept[k].get("at", "")), reverse=True)[:KEEP]
        _write_json(Path(state_dir) / FILE, {k: kept[k] for k in newest})
        return russian
