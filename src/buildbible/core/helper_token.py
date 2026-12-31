"""A token for the owner's own local helpers (the screenshot helper, I.5).

A helper is a separate process on the owner's machine that has no browser cookie. It reads this
token from a file in the state directory (created with the user's own permissions) and may use it
only against the narrow set of routes listed in ``server/security.py``; it never grants the owner
role, and it is accepted only from a loopback client address.
"""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
from pathlib import Path

TOKEN_FILE = "helper.token"


def token_path(state_dir: Path) -> Path:
    return Path(state_dir) / TOKEN_FILE


def load_or_create(state_dir: Path) -> str:
    """The helper token of this state directory; created once and kept across Studio restarts."""
    path = token_path(state_dir)
    try:
        token = path.read_text(encoding="ascii").strip()
        if len(token) >= 32:
            return token
    except (OSError, ValueError):
        pass
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # POSIX: owner only
    with os.fdopen(fd, "w", encoding="ascii") as stream:
        stream.write(token + "\n")
    return token


# Everyone, signed in, Users, SYSTEM, Administrators, "owner rights": a folder made with a list of its own hands these to a new
# file as the file's own entries, so dropping what is inherited leaves them.
_GROUPS = ("*S-1-1-0", "*S-1-5-11", "*S-1-5-32-545", "*S-1-5-18", "*S-1-5-32-544", "*S-1-3-4")


def restrict_to_current_user(path: Path) -> bool:
    """Windows: drop the permissions of others so only the current user can read the file. Best effort. Deleting is granted by name
    (``D``): without it the user could not remove his own state folder, and every throwaway Studio left one behind."""
    if sys.platform != "win32":
        return True
    user = os.environ.get("USERNAME")
    if not user:
        return False
    try:
        done = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(R,W,D)", "/remove", *_GROUPS],
                              capture_output=True, timeout=10)
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
