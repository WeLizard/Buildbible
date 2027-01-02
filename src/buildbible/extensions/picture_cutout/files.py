"""A picture read for work on its colours: eight bits a colour, turned as people see it, its transparency apart, and a profile that
belongs to red, green and blue. Sixteen bits are brought to eight and not cut off at them; the colours of print and of a grey
profile are counted through their own profile, which the made picture then does not carry."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Tuple


def read(source: Path) -> Tuple[Any, Any, Any]:
    """The colours (RGB), the transparency (L, or None) and the profile (bytes, or None)."""
    from PIL import Image, ImageOps

    with Image.open(source) as file:
        icc = file.info.get("icc_profile")
        picture = ImageOps.exif_transpose(file)
        picture.load()
    if picture.mode[0] in "IF":
        picture = _eight(picture)
    alpha = picture.convert("RGBA").getchannel("A") if "A" in picture.getbands() or "transparency" in picture.info else None
    if icc:
        picture, icc = _through(picture, icc)
    return picture.convert("RGB"), alpha, icc


def _eight(picture: Any) -> Any:
    import numpy as np
    from PIL import Image

    numbers = np.asarray(picture).astype(np.float64)
    top = float(numbers.max(initial=0))
    full = 1.0 if picture.mode == "F" and top <= 1 else 65535.0 if picture.mode.startswith("I;16") or top > 255 else 255.0
    return Image.fromarray((np.clip(numbers / full, 0, 1) * 255 + .5).astype(np.uint8))


def _through(picture: Any, icc: bytes) -> Tuple[Any, Any]:
    from PIL import ImageCms

    try:
        profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
        space = profile.profile.xcolor_space.strip()
        if space == "RGB":
            return picture, icc if picture.mode != "CMYK" else None
        plain = picture.convert("L") if space == "GRAY" else picture
        return ImageCms.profileToProfile(plain, profile, ImageCms.createProfile("sRGB"), outputMode="RGB"), None
    except (ImageCms.PyCMSError, OSError, ValueError):   # a broken profile, or one of other colours than the picture has
        return picture, None
