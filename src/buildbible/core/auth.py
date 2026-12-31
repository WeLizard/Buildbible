"""Local session and authorization manager for BuildBible (BB-02)."""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Optional
from buildbible.core import owner_token as owner_token_store
from buildbible.core.models import Actor, ActorRole
from buildbible.core.exceptions import UnauthorizedOwnerActionError


class LocalSessionManager:
    """Manages local authenticated session for the workspace owner.
    Prevents untrusted clients or subagents from asserting 'role=owner' without credentials.
    """

    def __init__(self, owner_token: Optional[str] = None, state_dir: Optional[Path] = None) -> None:
        """With ``state_dir`` the owner token is kept in a user-only file and survives restarts."""
        self._state_dir = Path(state_dir) if state_dir is not None else None
        if owner_token is None and self._state_dir is not None:
            owner_token = owner_token_store.load_or_create(self._state_dir)
        self._set_token(owner_token or secrets.token_hex(24))
        self._bootstrap_codes: dict[str, float] = {}
        self._codes_lock = threading.Lock()

    def _set_token(self, token: str) -> None:
        self._owner_token = token
        self._owner_actor = Actor(
            id="owner",
            role=ActorRole.OWNER,
            session_id=f"owner_sess_{token[:8]}",
            client_name="studio_owner"
        )

    @property
    def owner_token(self) -> str:
        return self._owner_token

    COOKIE = "buildbible_owner_token"

    @property
    def cookie_name(self) -> str:
        """The sign-in cookie of THIS Studio. A browser keeps cookies per computer name, not per port:
        two Studios on one computer (the owner's and a trial one with other data) would overwrite each
        other's cookie and sign the owner out. So the name carries a mark of the state directory."""
        if self._state_dir is None:
            return self.COOKIE
        mark = hashlib.sha256(str(self._state_dir.resolve()).lower().encode("utf-8")).hexdigest()[:10]
        return f"{self.COOKIE}_{mark}"

    def local_signin_enabled(self) -> bool:
        """The owner said that being on this computer is enough to be the owner (``settings.json`` of the
        state directory, ``local_signin``; set from the command line only). Off unless he turned it on."""
        if self._state_dir is None:
            return False
        try:
            data = json.loads((self._state_dir / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        return isinstance(data, dict) and data.get("local_signin") is True

    def set_local_signin(self, enabled: bool) -> bool:
        if self._state_dir is None:
            raise ValueError("No state directory: nothing to remember the setting in")
        path = self._state_dir / "settings.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError):
            raise ValueError("The settings file cannot be read") from None
        if not isinstance(data, dict):
            raise ValueError("The settings file is not an object")
        if enabled:
            data["local_signin"] = True
        else:
            data.pop("local_signin", None)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        return enabled

    def rotate_owner_token(self) -> str:
        """Signs every browser out: the old token stops working at once."""
        token = (owner_token_store.rotate(self._state_dir) if self._state_dir is not None
                 else secrets.token_hex(24))
        self._set_token(token)
        return token

    # --- Owner bootstrap (WeLizard/BuildBible#2) -------------------------------
    # The launcher opens the browser with a one-time code. The server exchanges
    # it for an HttpOnly cookie. The owner token itself is never sent in a
    # response body, and a loopback address alone never grants the owner role.

    BOOTSTRAP_TTL_SECONDS = 120

    def issue_bootstrap_code(self) -> str:
        code = secrets.token_urlsafe(24)
        with self._codes_lock:
            self._purge_expired_codes()
            self._bootstrap_codes[code] = time.monotonic() + self.BOOTSTRAP_TTL_SECONDS
        return code

    def consume_bootstrap_code(self, code: Optional[str]) -> bool:
        """Returns True exactly once for a valid, unexpired code."""
        if not code:
            return False
        with self._codes_lock:
            self._purge_expired_codes()
            match = next((c for c in self._bootstrap_codes if secrets.compare_digest(c, code)), None)
            if match is None:
                return False
            del self._bootstrap_codes[match]
            return True

    def _purge_expired_codes(self) -> None:
        now = time.monotonic()
        for c in [c for c, exp in self._bootstrap_codes.items() if exp < now]:
            del self._bootstrap_codes[c]

    def verify_owner_token(self, token: Optional[str]) -> bool:
        """Verifies if the provided token matches the active Owner session token."""
        if not token:
            return False
        return secrets.compare_digest(token.strip(), self._owner_token)

    def resolve_actor(
        self,
        token: Optional[str],
        declared_actor_id: Optional[str] = None,
        declared_role: Optional[ActorRole] = None
    ) -> Actor:
        """Resolves the verified actor based on the session token.
        If the token is valid, returns the authoritative OWNER actor.
        If the token is missing or invalid, an agent or external client cannot claim OWNER role.
        """
        if self.verify_owner_token(token):
            # A verified owner session may voluntarily act with a lower role
            # (e.g. record an agent's recommendation). The payload can lower
            # privileges but never raise them.
            if declared_role is not None and declared_role != ActorRole.OWNER:
                return Actor(
                    id=declared_actor_id or "agent",
                    role=declared_role,
                    session_id=self._owner_actor.session_id,
                    client_name="owner_session_downgraded",
                )
            return self._owner_actor

        # If token is invalid or missing, role CANNOT be OWNER
        if declared_role == ActorRole.OWNER:
            raise UnauthorizedOwnerActionError(
                "Action requires verified Owner session token. Provided token is invalid or missing."
            )

        actor_id = declared_actor_id or "agent"
        role = declared_role if declared_role and declared_role != ActorRole.OWNER else ActorRole.AGENT
        return Actor(
            id=actor_id,
            role=role,
            session_id=f"agent_sess_{secrets.token_hex(4)}",
            client_name="agent"
        )
