"""«Звуки и музыка»: a description → takes of Stable Audio 3 (V-116, V-08, V-09).

The model itself is not run here: ``jobs.run_program`` is replaced by a fake that writes the takes the way the
worker does, so the tests check the setup, the translation, the worker's lines and the errors. What the worker does
with the sound after the model — the look-over and putting a part back — is checked on made waves.
"""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from buildbible.extensions.media_workbench import sound_worker
from buildbible.extensions.motion_studio import translator
from buildbible.extensions.workbench import sound
from buildbible.onboarding import jobs, services


@pytest.fixture
def setup(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    hub = tmp_path / "hub"
    weights = sound._weights(hub, "effect") / "snapshots" / "abc"
    weights.mkdir(parents=True)
    (weights / "model.safetensors").write_bytes(b"w")
    services.set_runtime(state, sound.RUNTIME, {"python": sys.executable, "hub": str(hub)})
    monkeypatch.setattr(sound, "_STATE", state)
    calls = []

    def run(argv, env=None, timeout=None, on_line=None, **_):
        calls.append({"argv": argv, "env": env})
        out = sound.Path(argv[argv.index("--out") + 1])
        for line in ("PROGRESS loading", "PROGRESS generating", "PROGRESS writing"):
            on_line(line)
        count = int(argv[argv.index("--takes") + 1])
        for i in range(1, count + 1):
            (out / f"take_{i}.wav").write_bytes(b"RIFF")
        (out / "takes.json").write_text(json.dumps([{"silent": False, "begins": 0, "cut": i == 2} for i in range(1, count + 1)]))
        return SimpleNamespace(code=0, output="PROGRESS done", errors="")

    monkeypatch.setattr(jobs, "run_program", run)
    return state, weights, calls, tmp_path / "out"


def test_without_a_runtime_a_person_reads_plain_words_and_the_agent_its_memo(tmp_path, monkeypatch):
    monkeypatch.setattr(sound, "_STATE", tmp_path)
    said = sound._problem()
    assert "модель звука" in said and "памятке" in said and "buildbible runtime" not in said, "a command is not for the screen"
    assert "buildbible runtime set stable-audio" in (sound.GUIDES / "sound-fx.md").read_text(encoding="utf-8")


def test_the_weights_are_found_in_the_hub_cache(setup):
    state, weights, _, _ = setup
    assert sound._problem() is None
    (weights / "model.safetensors").unlink()
    assert "нет модели для звуков" in sound._problem()


def test_a_program_that_was_moved_away_is_named(setup):
    state, _, _, tmp = setup
    services.set_runtime(state, sound.RUNTIME, {"python": str(tmp.parent / "gone" / "python.exe")})
    assert "не найдена на своём месте" in sound._problem()


def test_music_asks_for_the_model_of_music(setup):
    _, weights, calls, out = setup
    out.mkdir()
    ask = sound.SoundParams(kind="music", prompt="slow accordion waltz", duration=20.0, takes=1)
    with pytest.raises(ValueError, match="нет модели для музыки"):
        sound._generate({}, ask, out)
    other = sound._weights(weights.parents[2], "music") / "snapshots" / "abc"
    other.mkdir(parents=True)
    (other / "model.safetensors").write_bytes(b"w")
    sound._generate({}, ask, out)
    assert calls[0]["argv"][calls[0]["argv"].index("--model") + 1] == "small-music"


def test_an_english_description_makes_the_asked_takes(setup):
    _, _, calls, out = setup
    out.mkdir()
    produced = sound._generate({}, sound.SoundParams(prompt="metal bucket hits a wooden floor", duration=2.5, takes=2), out)
    assert set(produced) == {"take1", "take2", "report"}
    argv = calls[0]["argv"]
    assert argv[argv.index("--prompt") + 1] == "metal bucket hits a wooden floor"
    assert argv[argv.index("--duration") + 1] == "2.5" and argv[argv.index("--model") + 1] == "small-sfx" and "--sample" not in argv
    assert calls[0]["env"]["HF_HUB_CACHE"].endswith("hub")
    report = json.loads(produced["report"].read_text(encoding="utf-8"))
    assert report["model"] == "stabilityai/stable-audio-3-small-sfx" and len(report["takes"]) == 2
    assert report["remarks"] == ["дубль 2 обрывается: звук не успел закончиться"]


def test_only_the_named_seconds_of_a_recording_are_made_anew(setup):
    _, _, calls, out = setup
    out.mkdir()
    recording = out.parent / "door.wav"
    recording.write_bytes(b"RIFF")
    with pytest.raises(ValueError, match="с какой по какую секунду"):
        sound._generate({"sound": recording}, sound.SoundParams(prompt="door creak", takes=1), out)
    assert not calls, "nothing is started without the seconds"
    sound._generate({"sound": recording}, sound.SoundParams(prompt="door creak", takes=1, part_from=0.5, part_to=1.25), out)
    argv = calls[-1]["argv"]
    assert argv[argv.index("--sample") + 1] == str(recording)
    assert argv[argv.index("--part") + 1:argv.index("--part") + 3] == ["0.5", "1.25"]
    with pytest.raises(ValueError, match="выберите её"):
        sound._generate({}, sound.SoundParams(prompt="door creak", part_to=1.0), out)


def test_a_recording_from_a_phone_is_decoded_first(setup, monkeypatch):
    _, _, calls, out = setup
    out.mkdir()
    fake, decodes = jobs.run_program, []

    def run(argv, **more):
        if "-vn" not in argv:
            return fake(argv, **more)
        decodes.append(argv)
        if "voice.m4a" in argv[argv.index("-i") + 1]:
            sound.Path(argv[-1]).write_bytes(b"RIFF")
            return SimpleNamespace(code=0, output="", errors="")
        return SimpleNamespace(code=1, output="", errors="no audio")

    monkeypatch.setattr(jobs, "run_program", run)
    monkeypatch.setattr(sound, "_decoder", lambda: ["decoder"])
    ask = sound.SoundParams(prompt="door creak", takes=1, part_from=0.5, part_to=1.25)
    produced = sound._generate({"sound": out.parent / "voice.m4a"}, ask, out)
    assert calls[-1]["argv"][calls[-1]["argv"].index("--sample") + 1] == str(out / "recording.wav") and len(decodes) == 1
    assert "recording.wav" not in {p.name for p in out.iterdir()}, "the decoded copy is not a result"
    assert set(produced) == {"take1", "report"}
    with pytest.raises(ValueError, match="silent.mp4 нет звука"):
        sound._generate({"sound": out.parent / "silent.mp4"}, ask, out)


def test_seconds_past_the_end_are_refused_in_plain_words(setup, monkeypatch):
    with pytest.raises(sound_worker.Unfit, match="В записи 3 с, а переделать просят с 4 по 5"):
        sound_worker.window(3.0, 4.0, 5.0)
    with pytest.raises(sound_worker.Unfit, match="поправьте секунды"):
        sound_worker.window(3.0, 2.0, 3.5)
    assert sound_worker.window(3.0, 1.0, 3.0) == (0.0, 3.0)
    # a long recording is heard around the asked seconds, never longer than the model holds
    assert sound_worker.window(600.0, 300.0, 302.0) == (246.0, 356.0)
    assert sound_worker.window(600.0, 1.0, 2.0) == (0.0, 110.0) and sound_worker.window(600.0, 598.0, 600.0) == (490.0, 600.0)
    _, _, _, out = setup
    out.mkdir()
    monkeypatch.setattr(jobs, "run_program", lambda *a, **k: SimpleNamespace(
        code=2, output="PROGRESS loading\nUNFIT: В записи 3 с, а переделать просят с 4 по 5: поправьте секунды", errors=""))
    with pytest.raises(ValueError, match="^В записи 3 с"):
        sound._generate({"sound": out.parent / "door.wav"}, sound.SoundParams(prompt="door creak", part_from=4.0, part_to=5.0), out)


def test_a_part_keeps_the_channels_of_the_recording():
    made = np.stack([np.full(100, 0.2), np.full(100, 0.4)])
    assert sound_worker.as_channels(made, 2) is made
    assert np.allclose(sound_worker.as_channels(made, 1), 0.3) and sound_worker.as_channels(made, 1).shape == (1, 100)
    with pytest.raises(sound_worker.Unfit, match="каналов: 6"):
        sound_worker.as_channels(made, 6)


def test_a_take_begins_with_its_sound_and_says_when_its_end_is_cut():
    rate = 44100
    wave = np.sin(np.arange(rate) * 0.1)[None] * 0.3
    quiet = np.zeros((1, rate // 2))
    take, said = sound_worker.look_over(np.concatenate([quiet, wave], 1), rate, True)
    assert abs(take.shape[1] - rate) < rate * 0.01 and said["begins"] < 0.006 and said["cut"] is True
    assert abs(np.abs(take).max() - sound_worker.PEAK) < 1e-3 and take[0, -1] == 0
    take, said = sound_worker.look_over(np.concatenate([quiet, wave, quiet], 1), rate, False)
    assert take.shape[1] == rate * 2 and abs(said["begins"] - 0.5) < 0.01 and said["cut"] is False
    assert sound_worker.look_over(np.zeros((2, 100)), rate, True)[1]["silent"] is True


def test_a_part_made_anew_leaves_the_rest_as_it_was():
    rate = 1000
    whole, made = np.full((2, 3000), 0.2), np.full((2, 2990), 0.8)
    out = sound_worker.put_back(whole, made, rate, 1.0, 2.0)
    assert out.shape == whole.shape
    assert (out[:, :979] == 0.2).all() and (out[:, 1000:2000] == 0.8).all() and (out[:, 2021:] == 0.2).all()
    assert np.abs(np.diff(out[0])).max() < 0.05


def test_a_russian_description_is_translated_as_a_sound(setup, monkeypatch):
    _, _, calls, out = setup
    out.mkdir()
    asked = {}

    def translate(text, state_dir=None, timeout=25.0, about=""):
        asked["about"] = about
        return "a cat knocks a cup off the table"

    monkeypatch.setattr(translator, "translate_ru_en", translate)
    produced = sound._generate({}, sound.SoundParams(prompt="кошка роняет чашку со стола", takes=1), out)
    argv = calls[0]["argv"]
    assert argv[argv.index("--prompt") + 1] == "a cat knocks a cup off the table"
    assert "sound effect" in asked["about"]
    assert json.loads(produced["report"].read_text(encoding="utf-8"))["prompt"] == "кошка роняет чашку со стола"


def test_a_failed_worker_says_its_reason(setup, monkeypatch):
    _, _, _, out = setup
    out.mkdir()
    monkeypatch.setattr(jobs, "run_program", lambda *a, **k: SimpleNamespace(
        code=1, output="PROGRESS loading\nERROR: RuntimeError: CUDA недоступна в этом Python", errors=""))
    with pytest.raises(ValueError, match="CUDA недоступна"):
        sound._generate({}, sound.SoundParams(prompt="door creak"), out)


def test_limits_of_the_request():
    for bad in ({"prompt": "ab"}, {"prompt": "door", "duration": 121.0}, {"prompt": "door", "takes": 4},
                {"prompt": "door", "part_from": 2.0, "part_to": 1.0}, {"prompt": "door", "part_from": 2.0},
                {"prompt": "door", "part_from": 1.0, "part_to": 62.0}):
        with pytest.raises(Exception):
            sound.SoundParams(**bad)


def test_the_workbench_offers_the_operation_on_the_gpu():
    sound.configure(None)
    op = jobs.OPERATIONS[sound.GENERATE]
    assert op.gpu is True and op.derives is True and op.inputs == [] and op.optional == ["sound"]
    assert sound.GENERATE in jobs.TOOLS[sound.TOOL].operations
