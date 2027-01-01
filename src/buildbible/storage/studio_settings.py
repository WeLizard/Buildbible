"""``settings.json`` of the data folder: what a Studio remembers of itself — the places of projects, the first steps, the sign-in
without a code. Several threads and processes write it, each its own part, so nobody reads it, changes it and puts it back by himself:
two who do so at once lose what the other has written."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .safe_io import read_settled, update_json_file

NAME = "settings.json"


def _document(raw: Optional[bytes]) -> Dict[str, Any]:
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ValueError(f"Файл настроек {NAME} в папке данных Студии повреждён. Исправьте его или уберите: без него настройки начнутся заново.")
    return data


def read(state_dir: Path) -> Dict[str, Any]:
    """What is kept. A damaged file reads as an empty one, so that the Studio opens; ``change`` does not write over it."""
    raw = read_settled(Path(state_dir) / NAME)
    try:
        return _document(raw)
    except ValueError:
        return {}


def change(state_dir: Path, edit: Callable[[Dict[str, Any]], Any]) -> Any:
    """``edit`` changes the settings in place, as one step for every thread and process; what it raises leaves them as they were."""
    return update_json_file(Path(state_dir) / NAME, _document, edit)
