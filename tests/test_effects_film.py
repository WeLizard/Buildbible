"""«Кадры и ролик» (V-236): the pictures the page has drawn become one file that an editing program lays over its film."""
from __future__ import annotations

import base64
import json
import struct
import subprocess
import zipfile
import zlib

import pytest

from buildbible.extensions.effects import film
from buildbible.extensions.workbench import video_compress as coder


def png(width, height, rgba):
    part = lambda name, data: struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))  # noqa: E731
    rows = b"".join(b"\0" + bytes(rgba) * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


def shot(companion, kind, count=3, **more):
    asked = {"kind": kind, "width": 128, "height": 64, "fps": 25, "count": count, "name": "Огненный удар", **more}
    return film.begin(companion, asked)["film"]


def give(companion, one, i, data):
    return film.take(companion, {"film": one, "i": i, "data": base64.b64encode(data).decode()})


def test_pictures_come_in_any_order_and_make_an_archive(tmp_path):
    one = shot(tmp_path, "pictures")
    for i in (2, 0, 1):
        give(tmp_path, one, i, png(128, 64, (200, 100, 50, 10 * i)))
    out = tmp_path / "out"
    out.mkdir()
    made = film.build(tmp_path, one, out)
    with zipfile.ZipFile(made) as box:
        assert box.namelist() == [f"Огненный-удар_{n:05d}.png" for n in (1, 2, 3)]
        assert box.read("Огненный-удар_00003.png") == png(128, 64, (200, 100, 50, 20))
    assert not list((tmp_path / "jobs").glob(".upload-*"))  # its pictures are not kept twice


def test_what_is_not_a_picture_of_this_film_is_refused(tmp_path):
    one = shot(tmp_path, "pictures")
    for i, data in ((0, b"text"), (0, png(64, 64, (1, 2, 3, 4))), (3, png(128, 64, (1, 2, 3, 4)))):
        with pytest.raises(ValueError):
            give(tmp_path, one, i, data)
    with pytest.raises(ValueError, match="Не хватает кадров: 3 из 3"):
        film.build(tmp_path, one, tmp_path)
    for wrong in ({"kind": "gif"}, {"fps": 23}, {"width": 127}, {"width": 8192}, {"count": 0}):
        with pytest.raises(ValueError):
            shot(tmp_path, **{"kind": "pictures", **wrong})
    for name in ("../jobs", "0" * 32, None):
        with pytest.raises(ValueError):
            give(tmp_path, name, 0, png(128, 64, (1, 2, 3, 4)))
    film.drop(tmp_path, {"film": one})
    assert not list((tmp_path / "jobs").glob(".upload-*"))


@pytest.mark.requires_ffmpeg
@pytest.mark.skipif(not coder.binaries(), reason="FFmpeg is not on this computer")
@pytest.mark.parametrize("kind, codec, pixels", [("alpha", "prores", "yuva444p12le"), ("plain", "h264", "yuv420p")])
def test_a_film_keeps_its_colours_and_what_is_seen_through_it(tmp_path, kind, codec, pixels):
    one = shot(tmp_path, kind)
    for i in range(3):
        give(tmp_path, one, i, png(128, 64, (200, 100, 50, 128)))
    made = film.build(tmp_path, one, tmp_path)
    ffmpeg, ffprobe = coder.binaries()
    told = json.loads(subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_name,pix_fmt,width,height,r_frame_rate,nb_frames,color_space", "-of", "json", str(made)], capture_output=True, check=True).stdout)["streams"][0]
    assert (told["codec_name"], told["width"], told["height"], told["r_frame_rate"], told["nb_frames"], told["color_space"]) == (codec, 128, 64, "25/1", "3", "bt709")
    if kind == "alpha":
        assert told["pix_fmt"] in (pixels, "yuva444p10le")
        raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(made), "-frames:v", "1", "-pix_fmt", "rgba", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
        assert all(abs(a - b) <= 3 for a, b in zip(raw[:4], (200, 100, 50, 128)))
