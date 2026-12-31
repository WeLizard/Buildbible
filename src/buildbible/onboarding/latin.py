"""Latin letters for a Cyrillic name: ids and file names are made from what a person called a thing."""
from __future__ import annotations

import re

_LETTERS = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюя", [
    "a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "i", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u",
    "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya"]))


def latin(text: str, joiner: str = "-") -> str:
    """Small Latin letters, digits and ``joiner`` between words; an empty string when nothing is left."""
    text = "".join(_LETTERS.get(c, c) for c in str(text).lower())
    return re.sub(r"[^a-z0-9_]+" if joiner == "_" else r"[^a-z0-9_-]+", joiner, text).strip("-_" if joiner == "_" else joiner)
