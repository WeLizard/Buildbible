"""The owner's bin on the review board (V-175): his button takes away the whole cell, the file and what was made from it.

None of this is among the actions of agents (``AGENT_ACTIONS``): an agent reads that a file is gone and makes no new take of it.
The marks and the notes stay where they are: they are kept by the name of the file, and are there again when it comes back.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from ...onboarding import owner_bin
from . import review_board as board
from . import review_guide

UNREAD = (OSError, sqlite3.Error, ValueError, KeyError)   # a project that cannot be read has no bin to show; the board says why


class Return(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str
    id: str


class Burn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str
    confirm_permanent: StrictBool
    ids: List[str] = Field(min_length=1, max_length=5000)


def companion_of(state: Optional[Path], pid: str) -> Optional[Path]:
    try:
        return review_guide.roots(state, pid).get("companion") if state is not None else None
    except UNREAD:
        return None


class Gone:
    """Files he took away that are not there again under the same name. A file is looked for only when it is asked of: there may
    be tens of thousands of them, the frames of his videos."""

    def __init__(self, taken: Dict[str, Dict[str, Any]], roots: Dict[str, Path]):
        self._taken, self._roots, self._there = taken, roots, {}

    def of(self, key: str) -> Optional[Dict[str, Any]]:
        """``{at, modified}``: when he took it away and of what time it was; None for a file that was not taken or is there again."""
        if key not in self._taken:
            return None
        if key not in self._there:
            root, _, path = key.partition(":")
            self._there[key] = root in self._roots and (self._roots[root] / path).is_file()
        return None if self._there[key] else self._taken[key]

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and self.of(key) is not None


def gone(state: Optional[Path], pid: str) -> Gone:
    companion = companion_of(state, pid)
    taken = owner_bin.taken(companion) if companion else {}
    return Gone(taken, review_guide.roots(state, pid, private=True) if taken else {})


def run(action: str, payload: Dict[str, Any], state: Optional[Path]) -> Optional[Dict[str, Any]]:
    """The actions of the bin behind the board's one entry; ``None``: not an action of this module."""
    if action not in ("list_bin", "bin_file", "return_file", "burn_files", "plan_bin", "apply_bin_plan"):
        return None
    if state is None:
        raise ValueError("Не задана папка состояния Студии")
    pid = board._validate_project_id(payload.get("project_id"))
    roots = review_guide.roots(state, pid, private=True)
    companion = roots.get("companion")
    if companion is None:
        raise ValueError("Проект не подключён")
    from . import bin_preflight
    if action in ("plan_bin", "apply_bin_plan"):
        return bin_preflight.execute(action, payload, state, roots)
    if action == "list_bin":
        return {"project_id": pid, "items": owner_bin.items(companion), "unread": owner_bin.unread(companion)}
    if action == "bin_file":
        return bin_preflight.execute("apply_bin_plan", payload, state, roots)
    if action == "return_file":
        done = {"item": bin_preflight.restore(state, pid, roots, Return.model_validate(payload).id)}
    else:
        asked = Burn.model_validate(payload)
        if not asked.confirm_permanent:
            raise ValueError("Подтвердите удаление навсегда")
        done = bin_preflight.burn(state, pid, roots, asked.ids)
    return {"ok": True, "project_id": pid, **done, "bin": owner_bin.count(companion)}
