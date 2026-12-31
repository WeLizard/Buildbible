"""Pure, local PNG masked edits for the shared workshop job service.

No paths, network, commands, model loading, master writes or job state here.
Input bytes are immutable snapshots. Apply/idempotency/undo belong to jobs.py.
Version 1 edits RGB values only: original alpha is preserved everywhere.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import math
import re
import struct
import zlib
from dataclasses import dataclass
from typing import Any, Mapping

OPERATION_VERSION = "texture.masked_edit/1"
MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 4096 * 4096
MAX_SIDE = 8192
MAX_PROFILE_BYTES = 1024 * 1024
MAX_CHUNKS = 4096
SIGNATURE = b"\x89PNG\r\n\x1a\n"
_COLOR_CHUNKS = {b"iCCP", b"sRGB", b"gAMA", b"cHRM"}


class TextureInputError(ValueError):
    """Invalid or unsupported input; the caller must not publish a preview."""


class SourceRevisionMismatch(TextureInputError):
    """The supplied source bytes do not match the explicitly expected revision."""


@dataclass(frozen=True)
class PreviewResult:
    png: bytes
    receipt: dict[str, Any]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pillow():
    try:
        from PIL import Image, ImageChops, ImageFilter, PngImagePlugin, __version__
    except ImportError as exc:
        raise RuntimeError("Texture operations require the optional buildbible[workbench] extra") from exc
    return Image, ImageChops, ImageFilter, PngImagePlugin, __version__


def _png(data: bytes, role: str):
    """Validate a bounded PNG before Pillow sees compressed pixels or metadata.

    8-bit RGB/RGBA input, 8-bit grayscale mask. No silent palette/16-bit/APNG
    conversion or EXIF rotation. Text/EXIF are removed without decompression;
    color-profile chunks are retained. iCCP decompression is bounded explicitly.
    """
    if type(data) is not bytes or not data or len(data) > MAX_BYTES:
        raise TextureInputError(f"{role}: expected nonempty PNG bytes within {MAX_BYTES} bytes")
    if not data.startswith(SIGNATURE):
        raise TextureInputError(f"{role}: PNG signature required")
    kept, colors, removed = [SIGNATURE], [], set()
    offset, count, dimensions, idat, ended = 8, 0, None, False, False
    seen = set()
    while offset < len(data):
        count += 1
        if count > MAX_CHUNKS or offset + 12 > len(data):
            raise TextureInputError(f"{role}: too many chunks or truncated PNG")
        size = struct.unpack_from(">I", data, offset)[0]
        end = offset + size + 12
        if end > len(data):
            raise TextureInputError(f"{role}: truncated PNG chunk")
        kind, payload = data[offset + 4:offset + 8], data[offset + 8:end - 4]
        if not re.fullmatch(b"[A-Za-z]{4}", kind):
            raise TextureInputError(f"{role}: invalid PNG chunk type")
        expected_crc = struct.unpack_from(">I", data, end - 4)[0]
        if zlib.crc32(payload, zlib.crc32(kind)) & 0xFFFFFFFF != expected_crc:
            raise TextureInputError(f"{role}: PNG checksum mismatch")
        if count == 1 and kind != b"IHDR":
            raise TextureInputError(f"{role}: IHDR must be first")
        if kind == b"IHDR":
            if dimensions is not None or size != 13:
                raise TextureInputError(f"{role}: invalid IHDR")
            w, h, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", payload)
            if not (0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE and w * h <= MAX_PIXELS):
                raise TextureInputError(f"{role}: pixel/dimension limit exceeded")
            allowed = (0,) if role == "mask" else (2, 6)
            if depth != 8 or color not in allowed or compression or filtering or interlace not in (0, 1):
                raise TextureInputError(f"{role}: use 8-bit {'L' if role == 'mask' else 'RGB or RGBA'} PNG")
            dimensions = (w, h)
        elif kind in (b"cICP", b"mDCV", b"cLLI"):
            raise TextureInputError(f"{role}: HDR/CICP color metadata needs an explicit conversion")
        elif kind in (b"acTL", b"fcTL", b"fdAT", b"tRNS"):
            raise TextureInputError(f"{role}: animation or color-key transparency is unsupported; use static RGBA")
        elif kind == b"IDAT":
            idat = True
        elif kind == b"IEND":
            if size or not idat or end != len(data):
                raise TextureInputError(f"{role}: invalid IEND or trailing data")
            ended = True
        elif kind in _COLOR_CHUNKS:
            if kind in seen or idat:
                raise TextureInputError(f"{role}: duplicate or misplaced color profile")
            seen.add(kind)
            if kind == b"iCCP":
                name, separator, rest = payload.partition(b"\0")
                if not separator or not 1 <= len(name) <= 79 or len(rest) < 2 or rest[0] != 0:
                    raise TextureInputError(f"{role}: invalid ICC profile")
                try:
                    decoder = zlib.decompressobj()
                    decoded = decoder.decompress(rest[1:], MAX_PROFILE_BYTES + 1)
                except zlib.error as exc:
                    raise TextureInputError(f"{role}: invalid ICC compression") from exc
                if len(decoded) > MAX_PROFILE_BYTES or not decoder.eof or decoder.unused_data:
                    raise TextureInputError(f"{role}: ICC profile limit or format violation")
            elif kind == b"sRGB" and (size != 1 or payload[0] > 3):
                raise TextureInputError(f"{role}: invalid sRGB chunk")
            elif kind == b"gAMA" and (size != 4 or not int.from_bytes(payload, "big")):
                raise TextureInputError(f"{role}: invalid gamma chunk")
            elif kind == b"cHRM" and size != 32:
                raise TextureInputError(f"{role}: invalid chromaticity chunk")
            colors.append((kind, payload))
        elif kind == b"PLTE":
            # Optional RGB palette is unnecessary for these decoded modes.
            removed.add("PLTE")
        elif not kind[0] & 32:
            raise TextureInputError(f"{role}: unknown critical PNG chunk")
        else:
            removed.add(kind.decode("ascii"))
        if kind in {b"IHDR", b"IDAT", b"IEND"} or kind in _COLOR_CHUNKS:
            kept.append(data[offset:end])
        offset = end
    if not ended or dimensions is None:
        raise TextureInputError(f"{role}: incomplete PNG")
    if b"iCCP" in seen and b"sRGB" in seen:
        raise TextureInputError(f"{role}: conflicting color profiles")
    return b"".join(kept), dimensions, colors, sorted(removed)


def _decode(data: bytes, role: str, Image):
    safe, dimensions, colors, removed = _png(data, role)
    try:
        with Image.open(io.BytesIO(safe), formats=["PNG"]) as image:
            image.verify()
        with Image.open(io.BytesIO(safe), formats=["PNG"]) as image:
            image.load()
            if image.size != dimensions or image.mode not in (("L",) if role == "mask" else ("RGB", "RGBA")):
                raise TextureInputError(f"{role}: unexpected decoded PNG format")
            result = image.copy()
            result.info.clear()
    except TextureInputError:
        raise
    except (OSError, ValueError, SyntaxError) as exc:
        raise TextureInputError(f"{role}: PNG decoding failed") from exc
    return result, colors, removed


def _options(operation: str, parameters: Mapping[str, Any] | None, patch: bytes | None):
    if operation not in ("fill", "patch", "blur"):
        raise TextureInputError("Operation must be fill, patch or blur")
    if parameters is not None and not isinstance(parameters, Mapping):
        raise TextureInputError("Parameters must be an object")
    p = dict(parameters or {})
    allowed = {"opacity", *(('color',) if operation == 'fill' else ('radius',) if operation == 'blur' else ())}
    if set(p) - allowed:
        raise TextureInputError("Unknown parameters for this operation")
    opacity = p.get("opacity", 255)
    if type(opacity) is not int or not 0 <= opacity <= 255:
        raise TextureInputError("Opacity must be an integer from 0 to 255")
    options = {"opacity": opacity}
    if operation == "fill":
        color = p.get("color")
        if not isinstance(color, (list, tuple)) or len(color) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in color):
            raise TextureInputError("Fill needs three integer RGB values from 0 to 255")
        options["color"] = list(color)
    if operation == "blur":
        radius = p.get("radius", 2.0)
        if type(radius) not in (int, float) or not math.isfinite(radius) or not 0 <= radius <= 64:
            raise TextureInputError("Blur radius must be finite and between 0 and 64 pixels")
        options["radius"] = float(radius)
    if (operation == "patch") != (patch is not None):
        raise TextureInputError("Patch PNG is required only for operation=patch")
    return options


def render_preview(source_png: bytes, mask_png: bytes, *, operation: str,
                   parameters: Mapping[str, Any] | None = None, patch_png: bytes | None = None,
                   expected_source_sha256: str | None = None) -> PreviewResult:
    """Render RGB edits under a mask; preserve source alpha and dimensions.

    Patch must cover the same canvas. Its alpha multiplies the mask (it does not
    replace source alpha). Soft mask is coverage, not a yes/no selection. Blur
    reads neighboring source pixels but only writes within effective coverage.
    Color channels are blended in stored encoding, not linear-light/PBR space.
    No-op returns the original encoded bytes, not a needless new revision.
    """
    options = _options(operation, parameters, patch_png)
    if type(source_png) is not bytes or len(source_png) > MAX_BYTES:
        raise TextureInputError("Source must be bounded PNG bytes")
    source_sha = _sha(source_png)
    if expected_source_sha256 is not None:
        if not isinstance(expected_source_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_source_sha256):
            raise TextureInputError("Expected source revision must be a lowercase SHA-256")
        if not hmac.compare_digest(source_sha, expected_source_sha256):
            raise SourceRevisionMismatch("Source bytes changed; obtain a fresh snapshot before editing")
    Image, Chops, Filter, PngInfo, version = _pillow()
    source, colors, removed = _decode(source_png, "source", Image)
    mask, _, _ = _decode(mask_png, "mask", Image)
    if source.size != mask.size:
        raise TextureInputError("Mask dimensions must exactly match source; no implicit resizing")
    effective = mask.point(lambda p: (p * options["opacity"] + 127) // 255)
    rgba = source.convert("RGBA")
    base_rgb = rgba.convert("RGB")
    patch_sha = None
    if operation == "fill":
        candidate = Image.new("RGB", source.size, tuple(options["color"]))
    elif operation == "patch":
        patch, patch_colors, _ = _decode(patch_png, "patch", Image)
        if patch.size != source.size:
            raise TextureInputError("Patch dimensions must exactly match source")
        if sorted(colors) != sorted(patch_colors):
            raise TextureInputError("Source and patch color-profile metadata differ; convert explicitly first")
        effective = Chops.multiply(effective, patch.convert("RGBA").getchannel("A"))
        candidate = patch.convert("RGB")
        patch_sha = _sha(patch_png)
    else:
        # Premultiplied alpha avoids bleeding hidden RGB of transparent neighbors.
        candidate = (base_rgb if options["radius"] == 0 else
                     rgba.convert("RGBa").filter(Filter.GaussianBlur(options["radius"])).convert("RGBA").convert("RGB"))
    output = Image.composite(candidate, base_rgb, effective)
    if source.mode == "RGBA":
        output.putalpha(rgba.getchannel("A"))
    # Check every color channel. getbbox() on RGBA alone can miss RGB changes.
    channels = Chops.difference(source, output).split()
    delta = channels[0]
    for channel in channels[1:]:
        delta = Chops.lighter(delta, channel)
    changed = delta.point(lambda value: 255 if value else 0)
    outside = effective.point(lambda value: 0 if value else 255)
    outside_changes = Chops.multiply(changed, outside).histogram()[255]
    if outside_changes:
        raise RuntimeError("Texture invariant violated: changes outside effective mask")
    alpha_ok = source.mode != "RGBA" or source.getchannel("A").tobytes() == output.getchannel("A").tobytes()
    if not alpha_ok:
        raise RuntimeError("Texture invariant violated: source alpha changed")
    changed_pixels = changed.histogram()[255]
    png = source_png
    if changed_pixels:
        info = PngInfo.PngInfo()
        for kind, payload in colors:
            info.add(kind, payload)
        stream = io.BytesIO()
        output.save(stream, format="PNG", pnginfo=info, optimize=False, compress_level=6)
        png = stream.getvalue()
    receipt = {
        "schema": "buildbible.texture_preview/1", "operation_version": OPERATION_VERSION,
        "operation": operation, "parameters": options,
        "backend": {"id": "pillow-local", "version": version, "uses_model": False},
        "source_sha256": source_sha, "mask_sha256": _sha(mask_png), "patch_sha256": patch_sha,
        "output_sha256": _sha(png), "output_pixels_sha256": _sha(output.tobytes()),
        "dimensions": list(source.size), "mode": source.mode,
        "effective_mask_pixels": source.width * source.height - effective.histogram()[0],
        "changed_pixels": changed_pixels, "outside_mask_changed_pixels": outside_changes,
        "alpha_preserved": alpha_ok, "no_op": not bool(changed_pixels),
        "color_policy": "stored-channel RGB; source alpha and color-profile chunks preserved",
        "metadata_removed": removed if changed_pixels else [],
        "status": "preview", "owner_approved": False,
    }
    return PreviewResult(png=png, receipt=receipt)
