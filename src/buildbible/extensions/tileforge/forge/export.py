"""TileForge output: map images, a PBRgen-style zip (so existing converters take it as is), a seam report and a
2x2 sheet."""
import base64, io, json, os, time, zipfile
import numpy as np
from PIL import Image

from . import core
from .shade import render, seam_axes

MAPS = ("COL", "NRM", "HEIGHT", "AO", "ROUGH")
ZIP_TAG = {"COL": "COL", "NRM": "NRM", "HEIGHT": "DISP", "AO": "AO", "ROUGH": "ROUGH"}


def to_image(key, a):
    if key == "HEIGHT":
        return Image.fromarray(np.clip(a * 65535 + 0.5, 0, 65535).astype(np.uint16))
    return Image.fromarray(np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8))


def png_bytes(im, fast=False):
    buf = io.BytesIO()
    im.save(buf, "PNG", compress_level=1 if fast else 6)
    return buf.getvalue()


def preview(rec, size=512, *, height_bits=8):
    t = time.time()
    maps = render(rec, size)
    out = {}
    for k in MAPS:
        a = maps[k]
        im = to_image("AO" if k == "HEIGHT" and height_bits == 8 else k, a)
        out[k] = "data:image/png;base64," + base64.b64encode(png_bytes(im, fast=True)).decode()
    ax = seam_axes(rec)
    seams = {k: core.seam_rank(maps[k], ax) for k in MAPS}
    return {"maps": out, "ms": int((time.time() - t) * 1000), "seam": seams, "info": maps.get("INFO", ""),
            "grid": maps.get("GRID"), "axes": ax}


def safe_name(s):
    return "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in str(s))[:80] or "material"


def read_height(raw, size):
    width = int.from_bytes(raw[16:20], "big")
    height = int.from_bytes(raw[20:24], "big")
    if (raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR" or raw[24:26] != b"\x10\x00"
            or not (4 <= width <= 4096 and 4 <= height <= 4096)):
        raise ValueError("Expected a grayscale 16-bit height PNG")
    with Image.open(io.BytesIO(raw)) as image:
        field = np.asarray(image, dtype=np.float32) / 65535
    if (width, height) == (size, size):
        return field
    from scipy.ndimage import affine_transform

    scale = np.array([height, width]) / size
    return affine_transform(field, np.diag(scale), offset=(scale - 1) / 2, output_shape=(size, size),
                            mode="grid-wrap", order=1, prefilter=False)


def build(rec, out_root, size=None, *, height=None):
    t = time.time()
    name = safe_name(rec.get("name", "material"))
    size = int(size or rec.get("size", 2048))
    maps = render(rec, size)
    if height is not None:
        maps["HEIGHT"] = height
    d = os.path.join(out_root, name)
    os.makedirs(d, exist_ok=True)
    files = {}
    zpath = os.path.join(d, f"pbrgen_{name}.zip")
    resolution = f"{size // 1024}K" if size % 1024 == 0 else str(size)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for k in MAPS:
            im = to_image(k, maps[k])
            p = os.path.join(d, f"{name}_{k}.png")
            im.save(p)
            files[k] = p
            z.write(p, f"{name}_{ZIP_TAG[k]}_{resolution}.png")
    with open(os.path.join(d, "recipe.json"), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
    ax = seam_axes(rec)
    seams = {k: core.seam_rank(maps[k], ax) for k in MAPS}
    sheet = Image.new("RGB", (2048, 1024))
    for i, k in enumerate(("COL", "NRM")):
        im = to_image(k, maps[k]).convert("RGB").resize((512, 512), Image.LANCZOS)
        for x in range(2):
            for y in range(2):
                sheet.paste(im, (i * 1024 + x * 512, y * 512))
    sheet.save(os.path.join(d, "sheet_2x2.png"))
    report = {"name": name, "size": size, "seam": seams, "seam_axes": ax, "info": maps.get("INFO", ""), "zip": zpath, "files": files,
              "seconds": round(time.time() - t, 1)}
    with open(os.path.join(d, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return report


def source_png(src, size=512):
    """Colour map of a source archive (PBRgen zip) or image, for side-by-side comparison and the colour picker."""
    if src.lower().endswith(".zip"):
        z = zipfile.ZipFile(src)
        k = next(n for n in z.namelist() if "_COL_" in n)
        im = Image.open(io.BytesIO(z.read(k)))
    else:
        im = Image.open(src)
    im = im.convert("RGB").resize((size, size), Image.LANCZOS)
    return png_bytes(im, fast=True)
