"""Executable Pillow backend tests; run explicitly with the workbench extra.

Outside default testpaths so core CI need not install optional editors. A separate
required matrix runs this suite; no tests disappear via importorskip/skip markers.
"""
import hashlib
import io
import json
import random
import socket
import struct
import subprocess
import zlib

import pytest
from PIL import Image, PngImagePlugin

from buildbible.extensions.texture_workbench import (
    SourceRevisionMismatch, TextureInputError, render_preview,
)
from buildbible.extensions.texture_workbench import masked_edit as backend


def encode(image, info=None):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", pnginfo=info)
    return buffer.getvalue()


def decode(data):
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        return image.copy()


def image(mode="RGBA", size=(17, 13)):
    rng = random.Random(73)
    bands = len(mode)
    return Image.frombytes(mode, size, bytes(rng.randrange(256) for _ in range(size[0] * size[1] * bands)))


def chunk(kind, payload):
    return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(payload, zlib.crc32(kind)) & 0xFFFFFFFF)


def insert(data, kind, payload):
    return data[:33] + chunk(kind, payload) + data[33:]


def full_mask(size=(17, 13)):
    return encode(Image.new("L", size, 255))


@pytest.mark.parametrize("mode", ["RGB", "RGBA"])
@pytest.mark.parametrize("operation,options", [("fill", {"color": [250, 80, 40]}), ("patch", {}), ("blur", {"radius": 3})])
@pytest.mark.parametrize("opacity", [1, 128, 255])
def test_mask_and_alpha_preserved_for_every_pixel(mode, operation, options, opacity):
    source_image = image(mode)
    mask_image = Image.new("L", source_image.size, 0)
    for y in range(4, 9):
        for x in range(3, 12):
            mask_image.putpixel((x, y), 100 if x == 3 else 255)
    source, mask = encode(source_image), encode(mask_image)
    patch = encode(Image.new("RGBA", source_image.size, (200, 40, 90, 120))) if operation == "patch" else None
    before = (source, mask, patch)
    result = render_preview(source, mask, operation=operation, parameters={**options, "opacity": opacity}, patch_png=patch)
    out = decode(result.png)
    assert (source, mask, patch) == before
    assert out.mode == source_image.mode and out.size == source_image.size
    for y in range(out.height):
        for x in range(out.width):
            if mask_image.getpixel((x, y)) == 0:
                assert out.getpixel((x, y)) == source_image.getpixel((x, y))
            if mode == "RGBA":
                assert out.getpixel((x, y))[3] == source_image.getpixel((x, y))[3]
    receipt = result.receipt
    assert receipt["outside_mask_changed_pixels"] == 0
    assert receipt["alpha_preserved"] is True
    assert receipt["owner_approved"] is False and receipt["status"] == "preview"
    assert receipt["output_sha256"] == hashlib.sha256(result.png).hexdigest()
    assert receipt["source_sha256"] == hashlib.sha256(source).hexdigest()
    json.dumps(receipt, allow_nan=False)


def test_soft_mask_and_patch_alpha_have_documented_color_semantics():
    source = encode(Image.new("RGBA", (1, 1), (0, 0, 0, 75)))
    half = encode(Image.new("L", (1, 1), 128))
    result = render_preview(source, half, operation="fill", parameters={"color": [255, 100, 50]})
    assert decode(result.png).getpixel((0, 0)) == (128, 50, 25, 75)
    patch = encode(Image.new("RGBA", (1, 1), (255, 255, 255, 128)))
    result = render_preview(source, half, operation="patch", patch_png=patch)
    assert decode(result.png).getpixel((0, 0)) == (64, 64, 64, 75)


@pytest.mark.parametrize("operation,options,mask_value", [
    ("fill", {"color": [99, 88, 77], "opacity": 0}, 255),
    ("fill", {"color": [99, 88, 77]}, 0),
    ("blur", {"radius": 0}, 255),
])
def test_noop_retains_original_encoded_bytes_metadata_and_hash(operation, options, mask_value):
    info = PngImagePlugin.PngInfo(); info.add_text("Artist", "private no-op metadata")
    source = encode(image(), info)
    result = render_preview(source, encode(Image.new("L", (17, 13), mask_value)), operation=operation, parameters=options)
    assert result.png == source
    assert result.receipt["no_op"] is True and result.receipt["metadata_removed"] == []


def test_transparent_patch_does_not_change_hidden_color_or_source_alpha():
    source = encode(image())
    result = render_preview(source, full_mask(), operation="patch", patch_png=encode(Image.new("RGBA", (17, 13), (255, 0, 0, 0))))
    assert result.png == source


def test_repeat_is_deterministic_and_thread_safe():
    from concurrent.futures import ThreadPoolExecutor
    source, mask = encode(image()), full_mask()
    def run(_):
        return render_preview(source, mask, operation="fill", parameters={"color": [12, 55, 67]})
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run, range(8)))
    assert all(result == results[0] for result in results)


def test_revision_guard_and_inputs_are_not_paths(tmp_path):
    source, mask = encode(image()), full_mask()
    with pytest.raises(SourceRevisionMismatch):
        render_preview(source, mask, operation="blur", expected_source_sha256="0" * 64)
    with pytest.raises(TextureInputError, match="lowercase SHA"):
        render_preview(source, mask, operation="blur", expected_source_sha256="not-a-sha")
    good = hashlib.sha256(source).hexdigest()
    assert render_preview(source, mask, operation="blur", expected_source_sha256=good).png
    path = tmp_path / "master.png"; path.write_bytes(source)
    with pytest.raises(TextureInputError):
        render_preview(path, mask, operation="blur")
    assert path.read_bytes() == source


@pytest.mark.parametrize("operation,parameters,patch", [
    ("run", {}, None), ("fill", {}, None), ("fill", {"color": [1, 2, True]}, None),
    ("fill", {"color": [1, 2, 256]}, None), ("fill", {"color": [1, 2, 3, 4]}, None),
    ("fill", {"color": [1, 2, 3], "command": "do something"}, None),
    ("blur", {"radius": -1}, None), ("blur", {"radius": float('nan')}, None),
    ("blur", {"radius": float('inf')}, None), ("blur", {"radius": 65}, None),
    ("blur", {"radius": True}, None), ("blur", {"opacity": -1}, None),
    ("blur", {"opacity": 0.5}, None), ("blur", {"opacity": True}, None),
    ("blur", [], None), ("blur", {}, b"unexpected patch"), ("patch", {}, None),
])
def test_invalid_options_fail_without_a_preview(operation, parameters, patch):
    with pytest.raises(TextureInputError):
        render_preview(encode(image()), full_mask(), operation=operation, parameters=parameters, patch_png=patch)


@pytest.mark.parametrize("role,mode,size", [
    ("source", "L", (17, 13)), ("source", "P", (17, 13)), ("source", "I;16", (17, 13)),
    ("mask", "RGBA", (17, 13)), ("mask", "L", (5, 5)), ("patch", "RGB", (5, 5)),
])
def test_mode_and_size_mismatch_are_never_silently_resized_or_converted(role, mode, size):
    inputs = {"source": encode(image()), "mask": full_mask(), "patch": encode(image())}
    inputs[role] = encode(Image.new(mode, size))
    with pytest.raises(TextureInputError):
        render_preview(inputs["source"], inputs["mask"], operation="patch", patch_png=inputs["patch"])


@pytest.mark.parametrize("mutation", [
    lambda data: data[:-5], lambda data: data + b"trailing", lambda data: b"not png",
    lambda data: data[:45] + bytes([data[45] ^ 1]) + data[46:],
    lambda data: insert(data, b"acTL", struct.pack(">II", 1, 0)),
    lambda data: insert(data, b"tRNS", b"\0\0\0\0\0\0"),
    lambda data: insert(data, b"ABCD", b"unknown critical"),
    lambda data: insert(data, b"cICP", b"\x01\x01\x00\x01"),
])
def test_malformed_or_unsupported_png_rejected(mutation):
    with pytest.raises(TextureInputError):
        render_preview(mutation(encode(image())), full_mask(), operation="blur")


def test_bounds_checked_before_decoder_allocates_pixels(monkeypatch):
    source = encode(image())
    w, h = 20000, 20000
    huge = source[:8] + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + source[33:]
    with pytest.raises(TextureInputError, match="limit exceeded"):
        render_preview(huge, full_mask(), operation="blur")
    monkeypatch.setattr(backend, "MAX_BYTES", 20)
    with pytest.raises(TextureInputError, match="bounded PNG bytes"):
        render_preview(source, full_mask(), operation="blur")


def test_compressed_metadata_and_icc_bombs_are_bounded():
    source = encode(image())
    bomb = zlib.compress(b"A" * (backend.MAX_PROFILE_BYTES + 1))
    with pytest.raises(TextureInputError, match="ICC profile limit"):
        render_preview(insert(source, b"iCCP", b"profile\0\0" + bomb), full_mask(), operation="blur")
    # Untrusted compressed text is dropped before the image decoder can inflate it.
    text_bomb = insert(source, b"zTXt", b"Comment\0\0" + bomb)
    result = render_preview(text_bomb, full_mask(), operation="fill", parameters={"color": [1, 2, 3]})
    assert result.receipt["metadata_removed"] == ["zTXt"]
    assert "Comment" not in decode(result.png).info


def test_profile_retained_and_incompatible_patch_rejected():
    info = PngImagePlugin.PngInfo(); info.add(b"sRGB", b"\0")
    info.add_text("Private", "do not publish")
    source = encode(image(), info)
    result = render_preview(source, full_mask(), operation="fill", parameters={"color": [11, 22, 33]})
    assert decode(result.png).info["srgb"] == 0
    assert "Private" not in decode(result.png).info
    assert "do not publish" not in json.dumps(result.receipt)
    with pytest.raises(TextureInputError, match="color-profile metadata differ"):
        render_preview(source, full_mask(), operation="patch", patch_png=encode(image()))
    assert render_preview(source, full_mask(), operation="patch", patch_png=encode(image(), info)).png


def test_no_external_calls_or_writes(tmp_path, monkeypatch):
    source, mask = encode(image()), full_mask()
    def forbidden(*args, **kwargs):
        raise AssertionError("The backend must not use network, shell or file I/O")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(__import__('builtins'), "open", forbidden)
    assert render_preview(source, mask, operation="blur").png
    assert list(tmp_path.iterdir()) == []
