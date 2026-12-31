"""Сама работа инструмента: прочитать субтитры SRT, сдвинуть, записать. Здесь нет ни слова о BuildBible, поэтому
эту часть легко проверить отдельно и взять в другую программу."""
from __future__ import annotations

import re
from codecs import BOM_UTF16_BE, BOM_UTF16_LE
from typing import List, NamedTuple, Tuple

TIME = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})")
FAST = 21  # знаков в секунду: быстрее зритель не успевает прочитать
SHORT_MS = 700
GUESSED = "Файл не в UTF‑8, прочитан как Windows‑1251. Если вместо букв видны значки, пересохраните его в UTF‑8."  # неразрывные дефисы


class Cue(NamedTuple):
    start: int  # миллисекунды от начала ролика
    end: int
    text: str


def _ms(hours: str, minutes: str, seconds: str, rest: str) -> int:
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(rest.ljust(3, "0"))


def clock(ms: int) -> str:
    seconds, rest = divmod(ms, 1000)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02},{rest:03}"


def decode(raw: bytes) -> Tuple[str, str]:
    """Текст файла и предупреждение, если буквы пришлось угадывать. Молчать о догадке нельзя: человек увидит значки вместо
    букв и не поймёт почему."""
    if raw.startswith((BOM_UTF16_LE, BOM_UTF16_BE)):
        return raw.decode("utf-16", errors="replace"), ""
    try:
        return raw.decode("utf-8-sig"), ""
    except UnicodeDecodeError:
        return raw.decode("cp1251", errors="replace"), GUESSED


def parse(raw: bytes) -> List[Cue]:
    text = decode(raw)[0]
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        at = next((n for n, line in enumerate(lines[:2]) if TIME.search(line)), None)
        if at is None:
            continue
        times = TIME.search(lines[at]).groups()
        cues.append(Cue(_ms(*times[:4]), _ms(*times[4:]), "\n".join(lines[at + 1:]).strip()))
    if not cues:
        raise ValueError("В файле нет субтитров SRT: не нашлось ни одной строки со временем вида 00:00:01,000 --> 00:00:02,000.")
    return cues


def shift(cues: List[Cue], by_ms: int, from_ms: int = 0) -> List[Cue]:
    """Реплики, которые начинаются с ``from_ms``, сдвигаются. Ушедшая целиком за начало ролика пропадает."""
    moved = [Cue(max(0, c.start + by_ms), c.end + by_ms, c.text) if c.start >= from_ms else c for c in cues]
    return sorted((c for c in moved if c.end > 0), key=lambda c: c.start)


def write(cues: List[Cue]) -> str:
    return "\n".join(f"{n}\n{clock(c.start)} --> {clock(c.end)}\n{c.text}\n" for n, c in enumerate(cues, 1))


def notes(cues: List[Cue]) -> List[str]:
    """Что не так с каждой репликой; пустая строка — всё в порядке."""
    found = []
    for n, cue in enumerate(cues):
        long, signs = cue.end - cue.start, len(cue.text.replace("\n", " "))
        after = cues[n + 1].start if n + 1 < len(cues) else None
        if long <= 0:
            found.append("Конец раньше начала")
        elif after is not None and cue.end > after:
            found.append("Накладывается на следующую")
        elif long < SHORT_MS:
            found.append("Видна меньше 0,7 секунды")
        elif signs * 1000 / long > FAST:
            found.append("Не успеть прочитать")
        else:
            found.append("")
    return found
