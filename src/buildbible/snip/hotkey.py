"""Hotkey strings such as ``Ctrl+Shift+S`` to Win32 modifiers and a virtual-key code (no Windows needed)."""
from __future__ import annotations

from typing import Tuple

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x1, 0x2, 0x4, 0x8
MODIFIERS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL, "shift": MOD_SHIFT,
             "win": MOD_WIN, "windows": MOD_WIN}
NAMED_KEYS = {"print": 0x2C, "printscreen": 0x2C, "prtsc": 0x2C, "space": 0x20, "tab": 0x09, "insert": 0x2D,
              "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22}
DEFAULT_HOTKEY = "Ctrl+Alt+S"  # not Ctrl+Shift+S: many programs use it for "Save as"


def parse_hotkey(text: str) -> Tuple[int, int]:
    """(modifiers, virtual key). At least one modifier is required (a bare letter would steal typing)."""
    parts = [p.strip().lower() for p in (text or "").split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError("Сочетание — модификатор и клавиша, например Ctrl+Shift+S")
    mods = 0
    for name in parts[:-1]:
        if name not in MODIFIERS:
            raise ValueError(f"Неизвестный модификатор: {name}")
        mods |= MODIFIERS[name]
    key = parts[-1]
    if len(key) == 1 and key.isalnum() and key.isascii():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif key in NAMED_KEYS:
        vk = NAMED_KEYS[key]
    else:
        raise ValueError(f"Неизвестная клавиша: {key}")
    return mods, vk
