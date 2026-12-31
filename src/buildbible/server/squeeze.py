"""Text goes outside packed (V-189). A list of a large project is a megabyte of JSON and the screen of the Studio is three megabytes
of code: packed they are four to eight times less, and over a phone's network that is the time he waits. On this computer nothing
is packed: the way is short, and packing would only cost.

Pictures, films, models and parts of files (Range) go as they are.
"""
from __future__ import annotations

import re
import zlib

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TEXTS = frozenset({"application/json", "application/javascript", "application/manifest+json", "application/wasm", "image/svg+xml",
                   "text/css", "text/html", "text/javascript", "text/markdown", "text/plain"})
LEAST = 1024   # bytes: less than this goes in one packet either way


def takes_gzip(accepts: str) -> bool:
    for one in accepts.split(","):
        name, _, weight = one.partition(";")
        if name.strip().lower() == "gzip":
            return not re.fullmatch(r"\s*q\s*=\s*0(\.0*)?\s*", weight)
    return False


class Squeezed:
    """The application ``app``, whose text answers are packed for a browser that takes them so."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        packed = scope["type"] == "http" and scope["method"] != "HEAD" and takes_gzip(Headers(scope=scope).get("accept-encoding", ""))
        await self.app(scope, receive, _Packer(send) if packed else send)


class _Packer:
    def __init__(self, send: Send):
        self.send, self.zip, self.whole = send, None, False

    async def __call__(self, message: Message) -> None:
        if message["type"] == "http.response.start":
            self._begin(message)
        elif message["type"] == "http.response.body" and self.zip is not None:
            more = message.get("more_body", False)
            body = self.zip.compress(message.get("body", b""))
            if not more:
                body += self.zip.flush()
            elif not self.whole:   # an answer that is still being written is shown as it comes
                body += self.zip.flush(zlib.Z_SYNC_FLUSH)
            if more and not body:
                return
            message = {**message, "body": body}
        await self.send(message)

    def _begin(self, message: Message) -> None:
        headers = MutableHeaders(scope=message)
        length = headers.get("content-length")
        if message["status"] != 200 or "content-encoding" in headers or headers.get("content-type", "").partition(";")[0].strip().lower() not in TEXTS \
                or length is not None and int(length) < LEAST:
            return
        self.zip, self.whole = zlib.compressobj(5, zlib.DEFLATED, 31), length is not None
        headers["content-encoding"] = "gzip"
        headers.add_vary_header("Accept-Encoding")
        for name in ("content-length", "accept-ranges"):
            if name in headers:
                del headers[name]
        if headers.get("etag", "").startswith('"'):
            headers["etag"] = "W/" + headers["etag"]   # the same content, but not the same bytes
