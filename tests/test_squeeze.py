"""Text goes outside packed; pictures, parts of files and answers in the making keep their ways (V-189)."""
import gzip
import json

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from buildbible.server.squeeze import Squeezed, takes_gzip

ROWS = [{"id": n, "title": "Одинаковые слова сжимаются хорошо"} for n in range(400)]


@pytest.fixture
def client(tmp_path):
    (tmp_path / "studio.js").write_bytes(b"// screen\n" * 900)
    (tmp_path / "frame.png").write_bytes(b"\x89PNG" + bytes(5000))

    async def words():
        for one in ("data: раз\n\n", "data: два\n\n"):
            yield one.encode()

    app = Starlette(routes=[
        Route("/rows", lambda request: JSONResponse(ROWS)),
        Route("/small", lambda request: JSONResponse({"ok": True})),
        Route("/lost", lambda request: JSONResponse(ROWS, 404)),
        Route("/ready", lambda request: Response(gzip.compress(b"x" * 5000), media_type="text/plain", headers={"content-encoding": "gzip"})),
        Route("/lines", lambda request: StreamingResponse(words(), media_type="text/plain")),
        Route("/events", lambda request: StreamingResponse(words(), media_type="text/event-stream")),
        Mount("/static", StaticFiles(directory=tmp_path)),
    ])
    return TestClient(Squeezed(app))


def _raw(client, path, **headers):
    with client.stream("GET", path, headers={"accept-encoding": "gzip, br", **headers}) as answer:
        return answer, b"".join(answer.iter_raw())


def test_a_long_answer_is_packed_and_reads_the_same(client):
    answer, body = _raw(client, "/rows")
    assert answer.headers["content-encoding"] == "gzip" and "accept-encoding" in answer.headers["vary"].lower()
    assert "content-length" not in answer.headers
    assert json.loads(gzip.decompress(body)) == ROWS
    assert len(body) * 8 < len(client.get("/rows", headers={"accept-encoding": "identity"}).content)


@pytest.mark.parametrize("path", ["/small", "/lost", "/events", "/static/frame.png"])
def test_what_gains_nothing_goes_as_it_is(client, path):
    answer, body = _raw(client, path)
    assert "content-encoding" not in answer.headers
    assert body == client.get(path, headers={"accept-encoding": "identity"}).content


def test_a_packed_answer_is_not_packed_twice(client):
    assert gzip.decompress(_raw(client, "/ready")[1]) == b"x" * 5000


def test_an_answer_that_is_being_written_comes_in_pieces(client):
    answer, body = _raw(client, "/lines")
    assert answer.headers["content-encoding"] == "gzip" and gzip.decompress(body).decode() == "data: раз\n\ndata: два\n\n"


def test_a_part_of_a_file_and_a_head_are_left_alone(client):
    answer, body = _raw(client, "/static/studio.js", range="bytes=0-1999")
    assert answer.status_code == 206 and "content-encoding" not in answer.headers and len(body) == 2000
    head = client.head("/static/studio.js", headers={"accept-encoding": "gzip"})
    assert "content-encoding" not in head.headers and head.headers["content-length"] == "9000"


def test_the_browser_is_told_that_the_file_has_not_changed(client):
    first, _ = _raw(client, "/static/studio.js")
    assert first.headers["content-encoding"] == "gzip" and first.headers["etag"].startswith('W/"')
    again, body = _raw(client, "/static/studio.js", **{"if-none-match": first.headers["etag"]})
    assert again.status_code == 304 and body == b""


@pytest.mark.parametrize("accepts, packed", [("gzip", True), ("br, GZIP;q=0.8", True), ("gzip;q=0", False), ("gzip; q=0.0, br", False),
                                             ("identity", False), ("", False), ("xgzip", False)])
def test_only_a_browser_that_takes_it_gets_it_packed(accepts, packed):
    assert takes_gzip(accepts) is packed
