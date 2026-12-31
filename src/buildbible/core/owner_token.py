"""The owner's sign-in token, kept across Studio restarts (like ``helper_token``).

The token lives in a file of the state directory that only the current user can read. The Studio
loads it at start, so a browser that signed in once stays signed in after restarts; the launcher
reads the same file to ask a running Studio for a one-time login code. Rotating the token signs
every browser out. The token is never put into a response body.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from .helper_token import restrict_to_current_user

TOKEN_FILE = "owner.token"
MIN_LENGTH = 32


def token_path(state_dir: Path) -> Path:
    return Path(state_dir) / TOKEN_FILE


def read(state_dir: Path) -> str | None:
    """The stored token, or None when there is no usable file."""
    try:
        token = token_path(state_dir).read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return None
    return token if len(token) >= MIN_LENGTH else None


def _write(state_dir: Path, token: str) -> None:
    # Written in place: after ``restrict_to_current_user`` the file may be rewritten but not replaced
    # or deleted by rename (the Windows ACL it sets has no DELETE right).
    path = token_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # POSIX: owner only
    with os.fdopen(fd, "w", encoding="ascii") as stream:
        stream.write(token + "\n")
    restrict_to_current_user(path)  # Windows: only the current user may read it


def load_or_create(state_dir: Path) -> str:
    """The owner token of this state directory; created once and reused across restarts."""
    token = read(state_dir)
    if token is None:
        token = secrets.token_urlsafe(32)
        _write(state_dir, token)
    return token


def rotate(state_dir: Path) -> str:
    """A new token replaces the old one; every browser signed in with the old one is signed out."""
    token = secrets.token_urlsafe(32)
    _write(state_dir, token)
    return token
