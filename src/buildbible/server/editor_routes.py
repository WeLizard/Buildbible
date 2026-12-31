"""Lazy, owner-only editors mounted on the existing Studio ASGI application."""
from functools import lru_cache

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..onboarding import jobs


def mount_editors(app, state_dir, companion):
    @lru_cache(maxsize=32)
    def router(factory):
        return factory(companion)

    async def dispatch(scope, receive, send):
        if scope["type"] != "http":
            await send({"type": "websocket.close", "code": 1008})
            return
        if getattr(Request(scope).state, "mobile_device", None):
            raise HTTPException(403, "Этот редактор доступен владельцу")
        path = scope["path"].removeprefix(scope.get("root_path", ""))
        name = path.lstrip("/").partition("/")[0]
        if name not in jobs.TOOLS:
            await run_in_threadpool(jobs.ensure_loaded, state_dir)
        tool = jobs.TOOLS.get(name)
        if not tool or not tool.editor_router or tool.product or tool.products:
            raise HTTPException(404, "Редактор не найден")
        routes = await run_in_threadpool(router, tool.editor_router)
        await routes(scope, receive, send)

    app.mount("/api/editor", dispatch, name="editor")
