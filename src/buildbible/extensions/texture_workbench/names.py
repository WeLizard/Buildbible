"""Which surface a texture goes on and what it is made of, by the words of its name and folder.

The library sorts itself by these words, so nobody fills in a form for hundreds of files; a signature with an own choice always
wins (library.py). A name is never bent to fit: a picture whose words say nothing stays without a guess. Which map of a material
a picture is, the names of all files of a thing tell alike: ``onboarding/file_names.py``.
"""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from ...onboarding.file_names import words

# ---- what it goes on and what it is made of ------------------------------------------------------------------------------
# A word is matched by its beginning; with «=» only as a whole («=пол» is not «полка»).

SURFACES: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("wall", "Стены", ("стен", "обои", "обоев", "панел", "фартук", "wall", "panel", "wainscot", "backsplash")),
    ("floor", "Пол", ("=пол", "=пола", "=полы", "=полу", "паркет", "ламинат", "линолеум", "floor", "parquet", "laminate", "linoleum")),
    ("ceiling", "Потолок", ("потол", "ceiling")),
    ("facade", "Фасад", ("фасад", "сайдинг", "facade", "siding", "exterior")),
    ("roof", "Крыша", ("крыш", "кровл", "черепиц", "roof", "shingle")),
    ("ground", "Участок и земля", ("участ", "земл", "газон", "двор", "дорож", "тротуар", "подъезд", "трав", "асфальт", "улиц", "ground", "grass", "lawn", "path",
                                    "paving", "pavement", "road", "asphalt", "soil", "dirt", "gravel", "terrain", "cobble", "street")),
    ("furniture", "Мебель", ("мебел", "шкаф", "=стол", "столеш", "диван", "кресл", "furniture", "cabinet", "sofa", "tabletop", "countertop")),
    ("fabric", "Ткань", ("ткан", "штор", "ковёр", "ковер", "ковр", "вязк", "плед", "подуш", "одежд", "fabric", "cloth", "curtain", "rug", "knit", "carpet", "textile")),
    ("decor", "Наклейки и декор", ("наклейк", "стикер", "картин", "плакат", "книг", "облож", "вывеск", "рамк", "этикет", "упаков", "атлас", "sticker", "poster", "frame",
                                 "sign", "book", "spine", "cover", "label", "vinyl", "decor", "photo", "atlas", "packag", "magnet", "cutout", "decal")),
)
MATERIALS: Tuple[Tuple[str, str, Tuple[str, ...]], ...] = (
    ("brick", "Кирпич", ("кирпич", "кладк", "brick", "redbrick", "masonry")),
    ("wood", "Дерево", ("дерев", "доск", "паркет", "=дуб", "орех", "клён", "клен", "сосн", "фанер", "ламинат", "wood", "plank", "parquet", "=oak", "maple", "walnut", "=pine", "timber", "paneling", "decking")),
    ("shingle", "Черепица", ("черепиц", "shingle", "terracotta")),
    ("tile", "Плитка", ("плитк", "кафел", "мозаик", "керамик", "tile", "smalltile", "ceramic", "mosaic")),
    ("stone", "Камень", ("камен", "=плиты", "булыж", "мрамор", "гранит", "щеб", "грави", "брусчат", "stone", "slab", "cobble", "marble", "granite", "paving", "rock", "gravel", "pebble", "terrazzo")),
    ("plaster", "Штукатурка", ("штукатур", "побел", "plaster", "stucco")),
    ("concrete", "Бетон", ("бетон", "цемент", "асфальт", "concrete", "cement", "asphalt")),
    ("ground", "Трава и земля", ("трав", "земл", "песок", "грунт", "газон", "листв", "снег", "grass", "soil", "dirt", "sand", "ground", "lawn", "mud", "leaves", "snow")),
    ("fabric", "Ткань", ("ткан", "вязк", "шерст", "=лён", "=лен", "плед", "ковёр", "ковер", "ковр", "fabric", "cloth", "knit", "weave", "wool", "linen", "rug", "carpet", "denim", "velvet", "curtain")),
    ("wallpaper", "Обои", ("обои", "обоев", "wallpaper")),
    ("metal", "Металл", ("метал", "=сталь", "желез", "=медь", "хром", "ржав", "metal", "steel", "=iron", "copper", "rust", "chrome")),
    ("leather", "Кожа", ("=кожа", "кожан", "leather")),
    ("paper", "Бумага", ("бумаг", "картон", "paper", "cardboard", "kraft")),
)
SURFACE_IDS = tuple(one[0] for one in SURFACES)
MATERIAL_IDS = tuple(one[0] for one in MATERIALS)
USUAL = {"brick": "wall", "wallpaper": "wall", "plaster": "wall", "shingle": "roof", "ground": "ground"}  # where a material goes when nothing is said


def titles() -> Dict[str, List[Dict[str, str]]]:
    """The kinds as the page shows them, in their order."""
    return {"surfaces": [{"id": i, "title": t} for i, t, _ in SURFACES], "materials": [{"id": i, "title": t} for i, t, _ in MATERIALS]}


def _kinds(text: str, table) -> Iterable[str]:
    for word in words(text):
        for ident, _, marks in table:
            if any(word == mark[1:] if mark.startswith("=") else word.startswith(mark) for mark in marks):
                yield ident


def surfaces_said(*texts: str) -> List[str]:
    """Where it goes by the first of the texts that says anything, every surface it names once."""
    return next((list(dict.fromkeys(found)) for found in ([*_kinds(t, SURFACES)] for t in texts) if found), [])


def material_said(*texts: str) -> Optional[str]:
    """What it is made of: the first material named, in the order of the texts."""
    return next((kind for text in texts for kind in _kinds(text, MATERIALS)), None)
