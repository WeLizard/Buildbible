"""PBR texture set of a model: which map is which, by file name, and how many material channels it closes.

Ported as is from the game project's studio (``materials.py``, ADR-040/082 there) on 2026-12-20 (V-116, item 9). One
source for the slots, their colour spaces and the ORM packing. Nothing here writes or knows about storage.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

SLOTS = [
    {"id": "basecolor", "label": "Цвет", "short": "Base Color", "space": "sRGB", "tone": "amber",
     "hint": "Альбедо без запечённых теней и бликов", "channel": True},
    {"id": "normal", "label": "Нормали", "short": "Normal", "space": "Linear", "tone": "violet",
     "hint": "Касательные, OpenGL (+Y). DirectX требует разворота зелёного канала", "channel": True},
    {"id": "roughness", "label": "Шероховатость", "short": "Roughness", "space": "Linear", "tone": "teal",
     "hint": "Белое — матовое, чёрное — глянец", "channel": True, "packed_by": "orm", "packed_channel": "G"},
    {"id": "metallic", "label": "Металл", "short": "Metallic", "space": "Linear", "tone": "steel",
     "hint": "Белое — металл, чёрное — диэлектрик", "channel": True, "packed_by": "orm", "packed_channel": "B"},
    {"id": "ao", "label": "Затенение", "short": "AO", "space": "Linear", "tone": "moss",
     "hint": "Мягкое затенение в складках и стыках", "channel": True, "packed_by": "orm", "packed_channel": "R"},
    {"id": "emissive", "label": "Свечение", "short": "Emissive", "space": "sRGB", "tone": "lime",
     "hint": "Что светится само: лампы, индикаторы, глаза", "channel": True},
    {"id": "orm", "label": "Упакованная ORM", "short": "ORM", "space": "Linear", "tone": "magenta",
     "hint": "Один файл на три канала: R — AO, G — шероховатость, B — металл", "packed": True,
     "covers": ["ao", "roughness", "metallic"]},
]
SLOT_BY_ID = {slot["id"]: slot for slot in SLOTS}
MAP_SLOTS = frozenset(SLOT_BY_ID)
CHANNELS = tuple(slot["id"] for slot in SLOTS if slot.get("channel"))
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
MODEL_EXT = (".glb", ".fbx", ".blend")

# Что чем зовут в выгрузках Substance, Blender, Marmoset, Meshy, Tripo и ручных наборах.
ALIASES = (
    ("orm", r"(?:^|_)(?:orm|rma|ao_?rough(?:ness)?_?metal(?:lic)?|metal(?:lic)?_?rough(?:ness)?|rough(?:ness)?_?metal(?:lic)?|packed)(?:_|$)"),
    ("basecolor", r"(?:^|_)(?:base_?colou?r|albedo|diffuse|diff|alb|colou?r|col)(?:_|$)"),
    ("normal", r"(?:^|_)(?:normal(?:_?gl|_?dx)?|normals|nrm|nor|norm)(?:_|$)"),
    ("roughness", r"(?:^|_)(?:roughness|rough|rgh)(?:_|$)"),
    ("metallic", r"(?:^|_)(?:metallic|metalness|metal|mtl)(?:_|$)"),
    ("ao", r"(?:^|_)(?:ao|ambient_?occlusion|occlusion|ambient)(?:_|$)"),
    ("emissive", r"(?:^|_)(?:emissive|emission|emit|glow|self_?illum(?:ination)?)(?:_|$)"),
)
# Короткие хвосты наборов вида Chest_BC, Chest_N, Chest_R, Chest_M — только последним токеном.
SHORT_TAIL = {"bc": "basecolor", "c": "basecolor", "n": "normal", "nrm": "normal", "r": "roughness",
              "m": "metallic", "ao": "ao", "e": "emissive", "em": "emissive"}
# Карты вне нашего набора и служебные файлы: не молча теряем, показываем отдельной строкой.
OUT_OF_SET = (
    (r"(?:^|_)(?:height|displacement|disp|bump)(?:_|$)", "Высота / рельеф — вне набора семи карт"),
    (r"(?:^|_)(?:opacity|alpha|transparency|trans)(?:_|$)", "Прозрачность — вне набора семи карт"),
    (r"(?:^|_)(?:curvature|curv|cavity|position|world_?space_?normal|thickness|scatter|specular|spec|gloss(?:iness)?)(?:_|$)",
     "Служебная карта движка — вне набора"),
    (r"(?:^|_)(?:mask|maskmap)(?:_|$)", "Маска Unity HDRP упакована иначе, чем ORM — выберите слот вручную"),
    (r"(?:^|_)(?:uv_?layout|uv|wireframe|wire|id_?map|readme|preview|render|turntable)(?:_|$)", "Не карта материала"),
)
NOISE = (r"(?:^|_)(?:v\d+|final|fix|fixed|new|old|copy|tmp|temp|test|backup|export|bake|baked|"
         r"\d{4}_?\d{2}_?\d{2}|\d{1,2}[kK]|1024|2048|4096|8192|hunyuan|meshy|tripo|rodin|retopo|substance|blender)(?:_|$)")

_CAMEL = re.compile(r"([a-z0-9])([A-Z])")
_NOT_WORD = re.compile(r"[^a-z0-9]+")
_NOISE = re.compile(NOISE)
_UNDERSCORES = re.compile(r"_+")
_PREFIX = re.compile(r"^(?:t|tex|texture|sm|mat|material)_")
_DX = re.compile(r"(?:^|_)(?:normal_?dx|dx)(?:_|$)")
_RIG = re.compile(r"(?:^|_)rig(?:_|$)")
_ALIASES = tuple((slot, re.compile(pattern)) for slot, pattern in ALIASES)
_OUT_OF_SET = tuple((re.compile(pattern), note) for pattern, note in OUT_OF_SET)


def split_name(filename: str) -> dict:
    name = PurePosixPath(str(filename or "").replace("\\", "/")).name
    dot = name.rfind(".")
    ext = name[dot:].lower() if dot > 0 else ""
    return {"name": name, "stem": name[:dot] if dot > 0 else name, "ext": ext}


def _strip(value: str) -> str:
    return value.strip("_")


def normalize(stem: str) -> str:
    value = _CAMEL.sub(r"\1_\2", stem).lower()
    value = _strip(_NOT_WORD.sub("_", value))
    value = _strip(_UNDERSCORES.sub("_", _NOISE.sub("_", value)))
    return value


def classify(filename: str, ident: str = "") -> dict:
    """Разбор одного имени: назначение, слот, уверенность и предупреждения. Молча не угадывает."""
    parts = split_name(filename)
    name, ext = parts["name"], parts["ext"]
    value = normalize(parts["stem"])
    if ident:
        value = re.sub(r"(?:^|_)" + re.escape(ident.lower()) + r"(?:_|$)", "_", value)
    value = _strip(_PREFIX.sub("", value))
    warnings: list[str] = []
    down = bool(_DX.search(value))
    if down:
        warnings.append("Нормали DirectX: в Unity зелёный канал нужно развернуть")
    base = {"name": name, "ext": ext, "slot": None, "directx": down, "warnings": warnings}

    if ext in MODEL_EXT:
        if ext == ".blend" and _RIG.search(value):
            return {**base, "target": "rig", "confidence": "exact"}
        return {**base, "target": "model", "format": ext[1:], "confidence": "exact"}
    if ext not in IMAGE_EXT:
        return {**base, "target": "skip", "confidence": "none",
                "note": "Формат не картинка и не модель — пропускаем"}
    for pattern, note in _OUT_OF_SET:
        if pattern.search(value):
            return {**base, "target": "skip", "confidence": "none", "note": note}
    hits = [slot for slot, pattern in _ALIASES if pattern.search(value)]
    if len(hits) == 1:
        return {**base, "target": "map", "slot": hits[0], "confidence": "exact"}
    if len(hits) > 1:
        return {**base, "target": "map", "confidence": "ambiguous", "candidates": hits,
                "note": "В имени больше одной карты: " + " + ".join(SLOT_BY_ID[slot]["short"] for slot in hits)}
    tail = value.split("_")[-1]
    if tail in SHORT_TAIL:
        return {**base, "target": "map", "slot": SHORT_TAIL[tail], "confidence": "short"}
    return {**base, "target": "map", "confidence": "none", "note": "Тип карты не определён по имени"}


def coverage(maps: dict) -> dict:
    """Сколько каналов материала закрыто: ORM закрывает сразу три. maps — слот → {state} или путь."""
    def present(slot: str) -> bool:
        value = (maps or {}).get(slot)
        if isinstance(value, dict):
            return value.get("state") == "available"
        return bool(value)

    covered: set[str] = set()
    files = 0
    for slot in SLOTS:
        if not present(slot["id"]):
            continue
        files += 1
        covered.update(slot["covers"] if slot.get("packed") else [slot["id"]])
    return {"covered": sorted(covered), "files": files, "total": len(CHANNELS)}
