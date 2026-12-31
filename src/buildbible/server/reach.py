"""Is a Studio already running at an address, and how to sign a browser in to it (used before a second one starts)."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from ..core import owner_token


def studio_is_running(url: str) -> bool:
    """True when a BuildBible Studio already answers on ``url``."""
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=2) as response:
            return json.load(response).get("status") == "ok"
    except (OSError, ValueError, urllib.error.URLError):
        return False


def login_url_from_running_studio(url: str, state_dir: Path) -> Optional[str]:
    """Asks the running Studio for a fresh one-time login link.

    The owner token is read from the user-only file in the state directory and goes only to the
    loopback server; the link carries a one-time code, never the token. None when the Studio refuses
    (for example it was started from another state directory).
    """
    token = owner_token.read(state_dir)
    if not token:
        return None
    request = urllib.request.Request(f"{url}/auth/bootstrap-code", data=b"", method="POST",
                                     headers={"X-BuildBible-Owner-Token": token})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            code = json.load(response).get("code")
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return f"{url}/auth/bootstrap?code={code}" if code else None
