"""«Обработка файла» of «Звуки и музыка» (V-168): what the decoder is asked to do, and what comes out of it.

The real decoder works on made waves, so the numbers here are of the finished file. Where it is not installed, only the
checks of the request itself are run.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import wave
from array import array

import pytest

from buildbible.extensions.workbench import media, sound, sound_edit as se
from buildbible.onboarding import jobs

RATE = 44100


def real(test):
    """The decoder itself works in this test: it runs where the decoder is installed."""
    return pytest.mark.requires_ffmpeg(pytest.mark.usefixtures("decoder")(test))


@pytest.fixture
def decoder():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg is not installed on this computer")


def tone(path, parts, channels=2):
    """A recording of parts: (seconds, loudness 0–1, Hz)."""
    data = array("h")
    for seconds, loud, hz in parts:
        for i in range(int(seconds * RATE)):
            data.extend([int(32767 * loud * math.sin(2 * math.pi * hz * i / RATE))] * channels)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(channels), file.setsampwidth(2), file.setframerate(RATE)
        file.writeframes(data.tobytes())
    return path


def samples(path):
    with wave.open(str(path), "rb") as file:
        data = array("h")
        data.frombytes(file.readframes(file.getnframes()))
        return data[::file.getnchannels()], file.getframerate(), file.getnchannels()


def loud(data, a, b):
    piece = data[int(a * RATE):int(b * RATE)]
    return max(map(abs, piece)) / 32767 if piece else 0.0


def crossings(data):
    return sum(1 for x, y in zip(data, data[1:]) if x < 0 <= y)


def ask(tmp_path, source, **params):
    out = tmp_path / "out"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    made = se.edit({"sound": source}, se.EditParams(**params), out)
    assert not (out / "_work").exists()
    return made["sound"], json.loads(made["report"].read_text(encoding="utf-8"))


@pytest.mark.parametrize("params", [{"part": "keep", "part_from": 1.0, "part_to": 1.0}, {"part": "remove"}, {"speed": 3.0}, {"tone": 13.0}, {"format": "exe"}, {"rate": 8000}])
def test_a_request_that_makes_no_sense_is_refused_before_the_job(params):
    with pytest.raises(ValueError):
        se.EditParams(**params)


def test_the_tool_offers_both_ways_and_its_own_screen():
    sound.configure(None)
    assert jobs.TOOLS[sound.TOOL].operations == [sound.GENERATE, se.EDIT, sound.sound_drama.OPERATION]
    page = jobs.tool_ui_file(sound.TOOL, "", None)
    assert page.name == "index.html" and page.is_file()
    ids = (page.parent / "rules.mjs").read_text(encoding="utf-8")
    assert f"GENERATE = '{sound.GENERATE}', EDIT = '{se.EDIT}'" in ids, "the page asks for these operations"


@real
def test_only_the_part_is_left_or_only_the_part_is_gone(tmp_path):
    source = tone(tmp_path / "a.wav", [(1.0, 0.5, 440), (1.0, 0.2, 440), (1.0, 0.8, 440)])
    before = source.read_bytes()
    kept, said = ask(tmp_path, source, part="keep", part_from=1.0, part_to=2.0)
    data, rate, channels = samples(kept)
    assert (rate, channels) == (RATE, 2) and len(data) == RATE and 0.19 < loud(data, 0.1, 0.9) < 0.21
    assert said["done"] == ["оставлен кусок"] and said["after"]["seconds"] == 1.0
    left, _ = ask(tmp_path, source, part="remove", part_from=1.0, part_to=2.0)
    data, *_ = samples(left)
    assert len(data) == 2 * RATE and 0.49 < loud(data, 0.1, 0.9) < 0.51 and 0.79 < loud(data, 1.1, 1.9) < 0.81
    assert abs(data[RATE - 1]) < 400 and abs(data[RATE]) < 400, "the joint is eased: no click"
    assert source.read_bytes() == before
    with pytest.raises(ValueError, match="Вырезать всю запись"):
        ask(tmp_path, source, part="remove", part_from=0.0, part_to=9.0)
    with pytest.raises(ValueError, match="поправьте границы"):
        ask(tmp_path, source, part="keep", part_from=5.0, part_to=6.0)


@real
def test_silence_at_the_edges_goes_and_the_pause_inside_stays(tmp_path):
    source = tone(tmp_path / "a.wav", [(0.7, 0.0, 440), (0.5, 0.05, 440), (0.4, 0.0, 440), (0.5, 0.05, 440), (0.9, 0.0, 440)])
    made, said = ask(tmp_path, source, silence=True)
    assert 1.38 < said["after"]["seconds"] < 1.45 and "тишина по краям убрана" in said["done"]
    empty = tone(tmp_path / "b.wav", [(1.0, 0.0, 440)])
    with pytest.raises(ValueError, match="тишина"):
        ask(tmp_path, empty, silence=True)


@real
def test_loudness_is_set_by_one_gain_and_never_over_the_ceiling(tmp_path):
    source = tone(tmp_path / "a.wav", [(2.0, 0.05, 1000), (2.0, 0.1, 1000)])
    made, said = ask(tmp_path, source, loudness="peak")
    data, *_ = samples(made)
    assert -1.2 < said["after"]["peak"] < -0.8 and abs(loud(data, 0.5, 1.5) / loud(data, 2.5, 3.5) - 0.5) < 0.02, "its own dynamics are kept"
    made, said = ask(tmp_path, source, loudness="even")
    assert abs(said["after"]["lufs"] - se.EVEN) < 0.6 and said["remarks"] == []
    made, said = ask(tmp_path, source, gain=30.0)
    assert -1.3 < said["after"]["peak"] < -0.7 and "хрипеть" in said["remarks"][0]
    made, said = ask(tmp_path, source, gain=-6.0)
    assert abs(said["before"]["peak"] - said["after"]["peak"] - 6) < 0.3
    short = tone(tmp_path / "s.wav", [(0.2, 0.1, 1000)])
    made, said = ask(tmp_path, short, loudness="even")
    assert "слишком короткая" in said["remarks"][0] and -1.6 < said["after"]["peak"] < -0.6


@real
def test_a_recording_over_the_edge_is_brought_under_the_ceiling_even_when_it_gets_quieter(tmp_path):
    # quiet to the ear, but with peaks near the edge: «ровно на слух» makes it a little quieter, and that is not enough
    source = tone(tmp_path / "a.wav", [(3.0, 0.15, 1000), (0.02, 0.99, 1000), (3.0, 0.15, 1000)])
    want = se.EVEN - se.loudness(source)["lufs"]
    assert se.CEILING < se.loudness(source)["peak"]
    made, said = ask(tmp_path, source, loudness="even", gain=-want - 0.4)  # all in all 0.4 dB quieter
    assert said["after"]["peak"] < se.CEILING + 0.3 and "хрипеть" in said["remarks"][0] and "тише на 0,9 дБ" in said["done"]
    made, said = ask(tmp_path, source, gain=-0.4)  # his own wish without any goal is kept to the letter
    assert abs(said["before"]["peak"] - said["after"]["peak"] - 0.4) < 0.2 and said["remarks"] == []


@real
def test_a_recording_that_does_not_tell_its_length_is_played_through(tmp_path):
    source = tone(tmp_path / "a.wav", [(1.5, 0.3, 440)])
    stream = tmp_path / "a.webm"
    # written into a pipe, as a browser records: the length cannot be put into the head of the file afterwards
    subprocess.run(f'ffmpeg -v error -i "{source}" -c:a libopus -f webm -live 1 - > "{stream}"', shell=True, check=True, timeout=60)
    assert abs(se.about(stream)["seconds"] - 1.5) < 0.05
    made, said = ask(tmp_path, stream, part="keep", part_from=0.5, part_to=1.0)
    assert said["after"]["seconds"] == 0.5


@real
def test_fades_tone_and_speed(tmp_path):
    source = tone(tmp_path / "a.wav", [(2.0, 0.5, 440)], channels=1)
    made, said = ask(tmp_path, source, fade_in=0.5, fade_out=1.0)
    data, *_ = samples(made)
    assert loud(data, 0.0, 0.05) < 0.06 and loud(data, 0.6, 0.9) > 0.45 and loud(data, 1.95, 2.0) < 0.04
    made, said = ask(tmp_path, source, fade_in=30.0, fade_out=10.0)
    assert said["after"]["seconds"] == 2.0 and "укорочены" in said["remarks"][0]
    made, said = ask(tmp_path, source, tone=12.0)
    assert said["done"] == ["выше на 12 полутонов"]
    data, *_ = samples(made)
    assert abs(len(data) / RATE - 2.0) < 0.06 and abs(crossings(data) / (len(data) / RATE) - 880) < 12
    made, said = ask(tmp_path, source, speed=2.0)
    data, *_ = samples(made)
    assert abs(len(data) / RATE - 1.0) < 0.06 and abs(crossings(data) / (len(data) / RATE) - 440) < 12


@real
def test_the_form_of_the_file(tmp_path):
    source = tone(tmp_path / "a.wav", [(1.0, 0.5, 440)])
    for form in ("wav", "ogg", "mp3", "flac"):
        made, said = ask(tmp_path, source, format=form, rate=22050, channels="mono")
        assert made.suffix == f".{form}" and (said["after"]["rate"], said["after"]["channels"]) == (22050, 1)
        assert abs(said["after"]["seconds"] - 1.0) < 0.01
        plain = tmp_path / "plain.wav"
        media.jobs.run_program([*media._decoder(), "-v", "error", "-y", "-i", str(made), str(plain)], timeout=60)
        with wave.open(str(plain), "rb") as file:  # and so much is heard when the file is played
            assert abs(file.getnframes() / file.getframerate() - 1.0) < 0.06, form
    text = tmp_path / "a.txt"
    text.write_text("not a sound")
    with pytest.raises(ValueError, match="нет звука"):
        ask(tmp_path, text)


def test_without_the_neighbour_program_the_problem_is_said(monkeypatch):
    monkeypatch.setattr(media, "_decoder", lambda: ["ffmpeg"])
    monkeypatch.setattr(media, "_prober", lambda: None)
    assert "ffprobe" in se.problem()
