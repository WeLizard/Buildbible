"""Проверка самой работы, без BuildBible: python -m pytest examples/subtitle-shift/tests -q -p no:cacheprovider"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from subtitle_shift import srt  # noqa: E402

TEXT = """1
00:00:01,000 --> 00:00:02,500
Привет!

2
00:00:03,000 --> 00:00:05,000
Вторая
в две строки
"""


def test_a_file_survives_reading_and_writing():
    cues = srt.parse(TEXT.encode("utf-8"))
    assert [c.text for c in cues] == ["Привет!", "Вторая\nв две строки"]
    assert srt.parse(srt.write(cues).encode("utf-8")) == cues
    assert srt.parse(TEXT.replace("\n", "\r\n").encode("cp1251")) == cues, "старые файлы: Windows, cp1251"


def test_letters_that_had_to_be_guessed_are_not_guessed_in_silence():
    for name in ("utf-8", "utf-8-sig", "utf-16"):
        assert srt.decode(TEXT.encode(name)) == (TEXT, ""), name
    assert srt.parse(TEXT.encode("utf-16")) == srt.parse(TEXT.encode("utf-8"))
    assert srt.decode(TEXT.encode("cp1251")) == (TEXT, srt.GUESSED)
    assert srt.decode(TEXT.encode("koi8-r"))[1] == srt.GUESSED, "буквы вышли неверные — человек об этом узнаёт"


def test_cues_move_from_the_named_moment_and_none_begins_before_zero():
    cues = srt.parse(TEXT.encode("utf-8"))
    assert [c.start for c in srt.shift(cues, 500)] == [1500, 3500]
    assert [c.start for c in srt.shift(cues, 500, from_ms=2000)] == [1000, 3500]
    assert [(c.start, c.end) for c in srt.shift(cues, -1500)] == [(0, 1000), (1500, 3500)]
    assert len(srt.shift(cues, -2500)) == 1, "реплика, ушедшая за начало целиком, пропадает"


def test_a_cue_that_cannot_be_read_is_named():
    cue = srt.Cue
    assert srt.notes([cue(0, 2000, "Ок"), cue(3000, 5000, "Ок")]) == ["", ""]
    assert srt.notes([cue(0, 2000, "Ок"), cue(1000, 5000, "Ок")])[0] == "Накладывается на следующую"
    assert srt.notes([cue(0, 300, "Ок")]) == ["Видна меньше 0,7 секунды"]
    assert srt.notes([cue(0, 1000, "х" * 40)]) == ["Не успеть прочитать"]


def test_a_file_that_is_not_subtitles_is_refused_in_plain_words():
    with pytest.raises(ValueError, match="нет субтитров SRT"):
        srt.parse(b"hello")
