"""Local owner endpoint and optional per-installation status delivery."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import logging
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from fastapi import HTTPException, Request
from starlette.responses import JSONResponse

from .security import LOOPBACK_CLIENTS, OWNER_HEADER, owner_cookie

LOG = logging.getLogger(__name__)
INTERVAL = 60
MCP_POLL = 8


def deliver(state, destination, packet):
    """SFTP is noninteractive. No secrets, remote commands or payload in argv."""
    data = json.dumps(packet, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    if len(data) > 131072:
        raise ValueError("Status snapshot too large")
    temp = ".buildbible-" + secrets.token_hex(10)
    batch = (f"cd {destination.directory}\nput status.json {temp}\n"
             f"chmod 600 {temp}\nrename {temp} buildbible.json\n")
    with tempfile.TemporaryDirectory(prefix="status-", dir=state) as directory:
        path = Path(directory) / "status.json"
        path.write_bytes(data)
        subprocess.run(["sftp", "-q", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                        "-oConnectTimeout=6", "-oClearAllForwardings=yes", "-b", "-", destination.host],
                       cwd=directory, input=batch.encode("ascii"), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=15, check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)


def install(app, state: Path, resolve):
    from ..onboarding.agent_status import load_profile, snapshot

    def read():
        try:
            profile = load_profile(state)
        except (OSError, ValueError):
            raise HTTPException(503, "Проверь настройки личного пульта") from None
        if profile is None:
            raise HTTPException(404, "Пульт не подключён")
        return snapshot(profile, resolve, state=state)

    @app.get("/api/agent-status")
    def agent_status(request: Request):
        session = app.state.session_mgr
        if not request.client or request.client.host not in LOOPBACK_CLIENTS:
            raise HTTPException(403, "Только на этом компьютере")
        if getattr(request.state, "public_gateway", False) or not session.verify_owner_token(
                request.headers.get(OWNER_HEADER) or owner_cookie(request, session)):
            raise HTTPException(403, "Только для владельца")
        return JSONResponse(read(), headers={"Cache-Control": "no-store"})

    def session_stamp():
        from ..onboarding.mcp_presence import _db
        try:
            return _db(state).stat().st_mtime_ns
        except OSError:
            return 0

    def tick():
        profile = load_profile(state)
        if profile and profile.sftp:
            stamp = session_stamp() if profile.mcp_sessions else None
            packet = snapshot(profile, resolve, state=state)
            # Do not publish a previous scope if the owner changed it mid-read.
            if profile == load_profile(state):
                deliver(state, profile.sftp, packet)
                return stamp

    async def publish(stop):
        while not stop.is_set():
            stamp = None
            try:
                stamp = await asyncio.to_thread(tick)
            except Exception:
                # A missing destination or a corrupt card must not take down Studio.
                LOG.warning("Не удалось обновить статусы личного пульта")
            # Coalesce bursts. Idle profiles keep their original one-minute cadence.
            remaining = INTERVAL
            while remaining > 0 and not stop.is_set():
                delay = min(remaining, MCP_POLL) if stamp is not None else remaining
                try:
                    await asyncio.wait_for(stop.wait(), delay)
                except asyncio.TimeoutError:
                    remaining -= delay
                    if stamp is not None and stamp != await asyncio.to_thread(session_stamp):
                        break

    previous = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(instance):
        async with previous(instance) as data:
            stop = asyncio.Event()
            worker = asyncio.create_task(publish(stop))
            try:
                yield data
            finally:
                stop.set()
                await worker

    app.router.lifespan_context = lifespan
