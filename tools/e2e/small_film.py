"""A small video drawn frame by frame, for checks that need a real one: the browser of the check encodes it, no program has to be installed.
Every frame stands exactly on its own second, the length is written in the file and any moment of it can be opened, as in a video of a camera."""
from __future__ import annotations

import base64
import struct

ENCODE = """async ({ draw, frames, fps, width, height, every }) => {
  const canvas = Object.assign(document.createElement('canvas'), { width, height }), g = canvas.getContext('2d'), paint = eval(draw), out = [];
  let failed = null;
  const encoder = new VideoEncoder({ error: e => { failed = e; }, output: chunk => { const bytes = new Uint8Array(chunk.byteLength); chunk.copyTo(bytes);
    out.push([chunk.type === 'key', btoa(Array.from(bytes, b => String.fromCharCode(b)).join(''))]); } });
  encoder.configure({ codec: 'vp8', width, height, bitrate: 900000, framerate: fps });
  for (const [i, frame] of frames.entries()) {
    paint(g, frame, width, height);
    const picture = new VideoFrame(canvas, { timestamp: Math.round(i * 1e6 / fps) });
    encoder.encode(picture, { keyFrame: i % every === 0 }); picture.close();
    if (encoder.encodeQueueSize > 8) await new Promise(ok => setTimeout(ok, 5));
  }
  await encoder.flush(); encoder.close();
  if (failed) throw failed;
  return out;
}"""


def _part(name: str, *inside: bytes) -> bytes:
    data = b"".join(inside)
    return bytes.fromhex(name) + struct.pack(">Q", 1 << 56 | len(data)) + data


def _number(name: str, value: int) -> bytes:
    return _part(name, struct.pack(">Q", value))


def film(browser, draw: str, frames: list, fps: int = 24, size=(320, 320), every: int = 12) -> bytes:
    """A WebM of these frames. ``draw`` — the text of a function of the page ``(g, frame, width, height)`` that paints one of them."""
    context = browser.new_context()
    page = context.new_page()
    place = "http://127.0.0.1:9/film"  # an address of this computer: a page without one is not allowed to encode
    page.route(place, lambda route: route.fulfill(content_type="text/html", body="<!doctype html><title>film</title>"))
    page.goto(place)
    told = page.evaluate(ENCODE, {"draw": f"({draw})", "frames": frames, "fps": fps, "width": size[0], "height": size[1], "every": every})
    context.close()
    clusters, starts = [], []
    for i, (key, data) in enumerate(told):
        at = round(i * 1000 / fps)
        if key:
            clusters.append([])
            starts.append(at)
        clusters[-1].append(_part("A3", b"\x81", struct.pack(">hB", at - starts[-1], 0x80 if key else 0), base64.b64decode(data)))
    clusters = [_part("1F43B675", _number("E7", at), *blocks) for at, blocks in zip(starts, clusters)]
    info = _part("1549A966", _number("2AD7B1", 1000000), _part("4489", struct.pack(">d", len(told) * 1000 / fps)), _part("4D80", b"check"), _part("5741", b"check"))
    track = _part("1654AE6B", _part("AE", _number("D7", 1), _number("73C5", 1), _number("83", 1), _part("86", b"V_VP8"), _number("23E383", round(1e9 / fps)),
                                    _part("E0", _number("B0", size[0]), _number("BA", size[1]))))

    def cues(places):
        return _part("1C53BB6B", *(_part("BB", _number("B3", at), _part("B7", _number("F7", 1), _number("F1", place))) for at, place in zip(starts, places)))
    place, places = len(info) + len(track) + len(cues(starts)), []
    for cluster in clusters:
        places.append(place)
        place += len(cluster)
    head = _part("1A45DFA3", _number("4286", 1), _number("42F7", 1), _number("42F2", 4), _number("42F3", 8), _part("4282", b"webm"), _number("4287", 2), _number("4285", 2))
    return head + _part("18538067", info, track, cues(places), *clusters)
