"""The DRAMA-3 adapter runs through real BB jobs, with a tiny audio fixture and no model inference."""
from __future__ import annotations

import json
import struct
import uuid
import wave
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from urllib.error import URLError

import pytest

from buildbible.extensions.workbench import sound, sound_drama as drama, voice
from buildbible.onboarding import jobs


VOICE = "example/character_00001_.safetensors"


class FixtureComfy:
    def __init__(self, *, saved=True):
        self.saved = saved
        self.graph = {}
        self.prompt_id = ""
        self.asked = []

    def json(self, route, payload=None, **_):
        self.asked.append((route, payload))
        if route.startswith("/object_info/"):
            node = route.rsplit("/", 1)[-1]
            fields = {
                "Drama3Loader": {"model_name": ["COMBO", {"options": ["weights/" + drama.MODEL, "other.safetensors"]}]},
                "Drama3CodecLoader": {"codec_name": [[drama.CODEC]]},
                "Drama3LoadVoice": {"voice": ["COMBO", {"options": [VOICE, "../../outside.safetensors"] if self.saved else []}]},
                "Drama3Generate": {}, "Drama3Decode": {}, "PreviewAudio": {},
            }
            return {node: {"input": {"required": fields[node]}}}
        if route == "/prompt":
            self.prompt_id, self.graph = payload["prompt_id"], payload["prompt"]
            return {"prompt_id": self.prompt_id}
        if route == f"/history/{self.prompt_id}":
            outputs = {key: {"audio": [{"type": "temp", "filename": f"voice_{key}.flac", "subfolder": ""}]}
                       for key, node in self.graph.items() if node["class_type"] == "PreviewAudio"}
            return {self.prompt_id: {"status": {"status_str": "success", "completed": True}, "outputs": outputs}}
        if route == "/queue":
            return {"queue_running": [], "queue_pending": []}
        if route == "/free":
            return {}
        raise AssertionError(route)

    def request(self, route, **_):
        self.asked.append((route, None))
        assert route.startswith("/view?") and "type=temp" in route
        return b"fLaCfixture"


def _wav(path: Path, amplitude=225) -> None:
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16000)
        stream.writeframes(struct.pack("<h", amplitude) * 1600)


@pytest.mark.parametrize("data", [
    {"text": " ", "voice": VOICE},
    {"text": "<|speaker:2|> привет", "voice": VOICE},
    {"text": "Привет", "voice": "", "voice_description": ""},
    {"text": "Привет", "voice": VOICE, "voice_description": "теплый голос"},
    {"text": "Привет", "voice": VOICE, "consent": False},
])
def test_bad_requests_cannot_enter_the_queue(data):
    with pytest.raises(ValueError):
        drama.DramaParams(**{"consent": True, **data})


def test_a_ready_runtime_reads_real_node_fields_and_allows_description_without_saved_voices(monkeypatch):
    monkeypatch.setattr(drama, "_decoder", lambda: ["test-decoder"])
    found = drama._status(FixtureComfy())
    assert found["ready"] and found["allow_description"] and found["voices"][0]["id"] == VOICE
    assert len(found["voices"]) == 1
    empty = FixtureComfy(saved=False)
    assert drama._status(empty) == {"ready": True, "reason": "", "voices": [], "allow_description": True}
    described = drama.DramaParams(text="Где ты?", voice_description="тихий молодой голос", direction="с паузой", consent=True)
    graph, sinks = drama._graph(drama._discover(empty), described)
    assert all(node["class_type"] != "Drama3LoadVoice" for node in graph.values())
    assert "voices.voice0" not in graph["4"]["inputs"]
    assert graph["4"]["inputs"]["text"] == "<|speaker:0|> Direction: Voice: тихий молодой голос; acting: с паузой\nLine: Где ты?"
    assert sinks == ["6"]


def test_unavailable_runtime_is_reported_without_autostart(monkeypatch):
    class Offline:
        def json(self, route, **_):
            assert route == "/object_info/Drama3Loader"
            raise URLError("offline")

    monkeypatch.setattr(drama, "_decoder", lambda: ["test-decoder"])
    assert "не отвечает" in drama._status(Offline())["reason"]


def test_cancel_removes_only_our_pending_prompt_and_waits_if_it_is_running(monkeypatch):
    ident = str(uuid.uuid4())
    foreign = str(uuid.uuid4())
    queue = [{"queue_running": [[0, ident]], "queue_pending": [[1, foreign]]},
             {"queue_running": [[1, foreign]], "queue_pending": []}]
    commands = []

    class Service:
        def json(self, route, payload=None, **_):
            commands.append((route, payload))
            if route == "/queue" and payload is None:
                return queue.pop(0)
            return {}

    def cancel():
        raise jobs.JobCancelled()

    monkeypatch.setattr(jobs, "check_cancelled", cancel)
    monkeypatch.setattr(drama.time, "sleep", lambda _seconds: None)
    with pytest.raises(jobs.JobCancelled):
        drama._wait(Service(), ident)
    assert not queue
    assert ("/queue", {"delete": [ident]}) in commands
    assert all(route != "/interrupt" for route, _ in commands)


def test_lost_submit_response_reports_an_uncertain_prompt_instead_of_retrying():
    class Lost:
        def json(self, route, payload, **_):
            assert route == "/prompt"
            assert uuid.UUID(payload["prompt_id"])
            raise URLError("reply lost")

    with pytest.raises(jobs.RemoteUncertain) as error:
        drama._submit(Lost(), {"1": {}})
    assert uuid.UUID(error.value.ticket["prompt_id"])
    assert error.value.ticket["service"] == "comfyui"


def test_wav_validation_distinguishes_silence_from_audible_data(tmp_path):
    file = tmp_path / "take.wav"
    _wav(file, amplitude=0)
    assert drama._measure(file) == {"seconds": 0.1, "rate": 16000, "channels": 1, "silent": True}
    _wav(file)
    assert drama._measure(file)["silent"] is False
    file.write_bytes(file.read_bytes()[:-100])
    with pytest.raises(ValueError, match="оборван"):
        drama._measure(file)


def test_owner_dub_and_microphone_both_enter_the_existing_face_job_as_pinned_sound(tmp_path, monkeypatch):
    comp = tmp_path / "comp"
    comp.mkdir()
    client = FixtureComfy()
    sound.configure(None)
    voice.configure(None)

    monkeypatch.setattr(drama, "Comfy", lambda: client)
    monkeypatch.setattr(drama, "_decoder", lambda: ["test-decoder"])
    def transcode(argv, **_):
        _wav(Path(argv[-1]))
        return SimpleNamespace(code=0)

    monkeypatch.setattr(jobs, "run_program", transcode)
    monkeypatch.setitem(jobs.OPERATIONS, drama.OPERATION, replace(drama.operation(), gpu=False, needs=None, problem=None))
    received = []

    def decoded(source, rate, out):
        with wave.open(str(source), "rb") as wav:
            assert wav.readframes(1) == struct.pack("<h", 225)
        received.append(source.read_bytes())
        out.write_bytes(b"numbers")
        return out

    def analyse(args, out, *_):
        if any(Path(arg).name == "voice_worker.py" for arg in args):
            out.write_text(json.dumps({"fps": 60, "n": 2, "channels": ["jawOpen"], "data": [0, 1],
                                       "moves": {"by": "surface", "names": [], "data": []}}), encoding="utf-8")
        else:
            out.write_bytes(b"OggS")
        return ""

    def no_tts(*_):
        pytest.fail("A pinned recording must never be replaced with system TTS")

    monkeypatch.setattr(voice, "_numbers", decoded)
    monkeypatch.setattr(voice, "_runtime", lambda _: {"python": "test", "model": "test-model", "device": "cpu"})
    monkeypatch.setattr(voice, "_spoken", no_tts)
    monkeypatch.setattr(voice, "_run", analyse)
    monkeypatch.setattr(voice.media, "_decoder", lambda: ["test-decoder"])
    monkeypatch.setattr(voice.media, "_duration", lambda _: 0.1)
    monkeypatch.setattr(voice.media, "sound_inside", lambda *_: "data:audio/webm;base64,AA==")
    monkeypatch.setitem(jobs.OPERATIONS, voice.VOICE, replace(jobs.OPERATIONS[voice.VOICE], problem=None))

    params = {"voice": VOICE, "consent": True, "text": "Сыр здесь.", "direction": "с улыбкой", "takes": 2, "seed": 41}
    blocked = jobs.start_job(comp, "agent:test", drama.OPERATION, {}, params)
    assert blocked["status"] == "failed" and "владелец" in blocked["error"]
    assert not client.asked
    done = jobs.start_job(comp, "owner", drama.OPERATION, {}, params)
    assert done["status"] == "preview", done["error"]
    assert set(done["outputs"]) == {"take1", "take2", "report"}
    assert client.graph["4"]["inputs"]["voices.voice0"] == ["3", 0]
    assert client.graph["4"]["inputs"]["seed"] == 41 and client.graph["7"]["inputs"]["seed"] == 42
    report_path = comp / "jobs" / done["id"] / done["outputs"]["report"]["file"]
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["consent"] == {"confirmed": True, "by": "owner"}
    assert report["attribution"] == "Built with Fish Audio"
    assert report["takes"][1]["seconds"] == 0.1 and report["takes"][1]["silent"] is False
    assert not list(report_path.parent.glob("*.flac"))

    chosen = done["outputs"]["take2"]
    microphone = tmp_path / "recorded.wav"
    _wav(microphone)
    recording = jobs.add_asset_file(comp, "owner", "microphone", "recorded.wav", microphone)
    for pin in (f"job:{done['id']}/take2@{chosen['sha']}", f"microphone@{recording['sha']}"):
        face = jobs.start_job(comp, "owner", voice.VOICE, {"sound": pin}, {})
        assert face["status"] == "preview", face["error"]
        assert set(face["outputs"]) == {"track", "sound", "report"}
    assert received == [microphone.read_bytes(), microphone.read_bytes()]
