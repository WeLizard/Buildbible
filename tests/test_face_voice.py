"""Lips by a voice (``workbench/voice.py``), speech that nobody understands (``babble.py``), the rules of a character."""
from __future__ import annotations

import importlib
import json
import random
import struct
import sys
from pathlib import Path

import pytest

from buildbible.extensions.media_workbench import babble
from buildbible.extensions.workbench import character_rules
from buildbible.onboarding import jobs, services

SAID = "Привет, Аня! Where is the cheese?"


def test_an_invented_language_keeps_the_shape_of_the_text_and_none_of_its_words():
    made = babble.nonsense(SAID, 3)
    assert made == babble.nonsense(SAID, 3) and made != babble.nonsense(SAID, 4)     # one people — one language
    assert len(made) == len(SAID) and [c for c in made if not c.isalpha()] == [c for c in SAID if not c.isalpha()]
    assert [c.isupper() for c in made] == [c.isupper() for c in SAID]
    kinds = {c: k for name in babble._KINDS.values() for k, kind in enumerate(name) for c in kind}
    for was, now in zip(SAID.lower(), made.lower()):
        if was in kinds:
            assert now != was and kinds[now] == kinds[was]           # a vowel stays a vowel: the lips keep their rhythm
    words = babble.nonsense("сыр и сыр", 1).split()
    assert words[0] == words[2]


@pytest.mark.parametrize("count", [3, 5, 12, 40])
def test_syllables_change_places_and_no_two_stay_together(count):
    order = babble.shuffled(count, random.Random(7))
    assert sorted(order) == list(range(count))
    if count > 4:
        assert all(a != i for i, a in enumerate(order)) and all(b != a + 1 for a, b in zip(order, order[1:]))


# ---- the operation ---------------------------------------------------------------------------------------

WORKER = '''import json, sys
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
if "refuse" in a["--audio"]:
    sys.exit("нет звука")
json.dump({"fps": 60, "n": 2, "channels": ["jawOpen"], "data": [0, 1], "source": "audio2face", "heard": a["--audio"], "actor": a["--actor"], "feel": json.loads(a["--feel"]),
           "moves": {"by": "surface", "names": [], "data": []}}, open(a["--out"], "w", encoding="utf-8"))
'''


@pytest.fixture
def voice(tmp_path, monkeypatch):
    """The operation of a fresh state: the network, the voice of the computer and the decoder are stand-ins."""
    state, model = tmp_path / "state", tmp_path / "model"
    (state / "workbench").mkdir(parents=True)
    model.mkdir()
    jobs.load_operations(state)
    module, media = (importlib.import_module(f"buildbible.extensions.workbench.{name}") for name in ("voice", "media"))
    here = tmp_path / "bin"
    here.mkdir()
    (here / "voice_worker.py").write_text(WORKER, encoding="utf-8")
    monkeypatch.setattr(module, "HERE", here)
    monkeypatch.setattr(module, "_runtime", lambda state_dir: {"python": sys.executable, "model": str(model), "device": "cpu"})
    monkeypatch.setattr(media, "_decoder", lambda: ["decoder-not-used"])
    monkeypatch.setattr(media, "_prober", lambda: None)
    monkeypatch.setattr(media, "sound_inside", lambda source, work: "data:audio/webm;base64,AA==")
    run = module._run

    def ran(argv, out, *rest):
        if argv[0] != "decoder-not-used":
            return run(argv, out, *rest)
        out.write_bytes(b"OggS")
        return ""
    monkeypatch.setattr(module, "_run", ran)
    read = []

    def spoken(text, work):
        read.append(text)
        (work / "speech.wav").write_bytes(b"RIFF")
        return work / "speech.wav"
    monkeypatch.setattr(module, "_spoken", spoken)
    module.configure(state)
    companion = tmp_path / "comp"
    companion.mkdir()
    return {"companion": companion, "read": read, "tmp": tmp_path}


def _made(voice, inputs, params):
    done = jobs.start_job(voice["companion"], "owner", "face-voice", inputs, params)
    assert done["status"] == "preview", done["error"]
    return json.loads((voice["companion"] / "jobs" / done["id"] / done["outputs"]["track"]["file"]).read_text(encoding="utf-8"))


def test_a_text_without_a_recording_becomes_lips_with_a_sound(voice):
    track = _made(voice, {}, {"text": SAID, "mood": "joy", "mood_strength": 0.5})
    assert voice["read"] == [SAID] and track["sound"].startswith("data:audio/")
    assert list(track["feel"].values()) == [0.5]
    _made(voice, {}, {"text": SAID, "babble": True, "language": 3})
    assert voice["read"][1] == babble.nonsense(SAID, 3)      # turned before it is read, not after


def test_nothing_to_say_and_a_broken_recording_are_said_plainly(voice):
    nothing = jobs.start_job(voice["companion"], "owner", "face-voice", {}, {"text": "  "})
    assert nothing["status"] == "failed" and "запись голоса или текст" in nothing["error"]
    bad = voice["tmp"] / "refuse.wav"
    bad.write_bytes(b"RIFF0000WAVE")
    done = jobs.add_asset_file(voice["companion"], "owner", "refuse", "refuse.wav", bad)
    failed = jobs.start_job(voice["companion"], "owner", "face-voice", {"sound": f"refuse@{done['sha']}"}, {})
    assert failed["status"] == "failed" and "Губы по голосу не посчитаны" in failed["error"]


@pytest.fixture
def decoder(monkeypatch):
    """The program that reads sound is there: a machine without it is told of it first."""
    monkeypatch.setattr(importlib.import_module("buildbible.extensions.workbench.media"), "_decoder", lambda: ["decoder-not-used"])


def test_without_the_model_the_operation_tells_where_to_name_it(tmp_path, decoder):
    state = tmp_path / "state"
    (state / "workbench").mkdir(parents=True)
    jobs.load_operations(state)
    problem = jobs.find_operation("face-voice", state).problem()
    assert problem and "Губы по голосу" in problem and "Инструменты" in problem
    services.set_runtime(state, "voice", {"model": str(tmp_path / "gone"), "python": sys.executable})
    assert importlib.import_module("buildbible.extensions.workbench.voice")._problem()


def test_the_screen_is_told_why_the_face_work_cannot_be_done(tmp_path, decoder):
    state = tmp_path / "state"
    (state / "workbench").mkdir(parents=True)
    jobs.load_operations(state)
    told = jobs.tool_status("motion-studio", state)["problems"]
    assert {"face-voice", "face-track"} <= set(told) and "Губы по голосу" in told["face-voice"]


# ---- the rules of a character ------------------------------------------------------------------------------

def _glb(path: Path, extras=None) -> Path:
    body = json.dumps({"asset": {"version": "2.0"}, **({"extras": extras} if extras else {})}).encode()
    body += b" " * (-len(body) % 4)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 20 + len(body)) + struct.pack("<II", len(body), 0x4E4F534A) + body)
    return path


def test_the_rules_are_taken_from_beside_the_model_and_a_foreign_file_is_refused(tmp_path):
    hero = _glb(tmp_path / "hero.glb")
    assert character_rules.beside(hero) is None and character_rules.rules_of(None, hero) is None
    (tmp_path / "correctives_hero.json").write_text(json.dumps({"rules": [{"name": "Corr_A", "kind": "table", "x": [0, 1], "y": [0, 1], "input": {"type": "shape", "name": "jawOpen"}}]}), encoding="utf-8")
    assert character_rules.rules_of(None, hero)["rules"][0]["name"] == "Corr_A"
    with pytest.raises(ValueError):
        character_rules.check({"rules": "все"})
