"""«Речь в текст» (V-02): two engines of one operation, TinyASR's program and model, the mended text kept in the project.

TinyASR is tested with a stand-in for the ``wasmtime`` package that plays its C API over a memory of bytes, so the tests
need neither the package nor the model; the download — with a stand-in for the network. A real recognition is measured
by ``tools/speech_compare.py`` on the owner's computer, not here.
"""
import gzip
import hashlib
import importlib
import json
import struct
import sys
from array import array
from pathlib import Path

import pytest

from buildbible.extensions.media_workbench import speech_worker as sw
from buildbible.onboarding import engines, jobs, services
from buildbible.server.app import create_app
from conftest import owner_client

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def fresh():
    global speech, media
    media = importlib.import_module("buildbible.extensions.workbench.media")
    speech = importlib.import_module("buildbible.extensions.workbench.speech")


@pytest.fixture
def state(tmp_path, monkeypatch):
    folder = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(folder))
    jobs.load_operations(folder)
    yield folder
    speech.configure(None)


# ---- the operation and its engines --------------------------------------------------------------------------------------

def test_one_operation_offers_the_owners_model_and_tinyasr(state):
    op = jobs.find_operation(speech.SLOT)
    field = op.params.model_json_schema()["properties"]["engine"]
    assert field["enum"] == ["speech-sherpa", "speech-tinyasr"], "the owner's model stays the default for agents"
    assert field["enum_idle"] == {"speech-sherpa": ["language"]}, "his model knows one language: the page hides the choice"
    assert op.derives and op.inputs == ["media"] and op.outputs == ["text", "subtitles", "report"]
    tool = jobs.TOOLS[speech.TOOL]
    assert tool.operations == [speech.SLOT] and tool.ui_dir == speech.UI_DIR and (tool.ui_dir / "index.html").is_file()
    assert tool.guide.is_file() and "speech-tinyasr" in tool.guide.read_text(encoding="utf-8")
    assert {"save_text", "model_status"} <= set(tool.agent_actions) and "model_get" not in tool.agent_actions, \
        "the download is the owner's button"


def test_tinyasr_says_what_it_lacks_before_it_runs(state, tmp_path, monkeypatch):
    monkeypatch.setattr(media, "_decoder", lambda: ["decoder"])
    engine = engines.ENGINES["speech-tinyasr"]
    services.set_runtime(state, "speech-tiny", {"python": str(tmp_path / "no-python.exe")})
    assert "Python для распознавания речи не найден" in engines.engine_problem(engine, state)
    services.set_runtime(state, "speech-tiny", {"python": sys.executable, "folder": str(tmp_path / "model")})
    problem = engines.engine_problem(engine, state)
    assert "модель не скачана (около 37 МБ)" in problem and "«Скачать модель»" in problem
    services.set_runtime(state, "speech-tiny", {"python": sys.executable, "folder": "relative/folder"})
    assert "полный путь" in engines.engine_problem(engine, state)
    services.remove_runtime(state, "speech-tiny")
    monkeypatch.setattr(speech.importlib.util, "find_spec", lambda name: None)
    assert "нет пакета wasmtime" in engines.engine_problem(engine, state)


def test_what_the_computer_lacks_is_said_apart_from_the_model(state, monkeypatch):
    """Whoever downloads the model first and only then hears of a missing program has waited for nothing."""
    services.set_runtime(state, "speech-tiny", {"python": sys.executable})
    monkeypatch.setattr(media.programs, "find", lambda entry: "decoder")
    assert speech.model_status(state)["needs"] is None
    monkeypatch.setattr(media.programs, "find", lambda entry: None)
    found = speech.model_status(state)
    assert "ffmpeg" in found["needs"] and found["ready"] is False and "broken" not in found


def _pinned(engine, folder, commit=None):
    folder.mkdir(parents=True, exist_ok=True)
    for spec in engine.body["download"]["files"]:
        (folder / spec["name"]).write_bytes(b"stand-in")
    (folder / speech.PINNED).write_text(json.dumps({"commit": commit or engine.body["download"]["commit"]}), encoding="utf-8")


def test_a_ready_tinyasr_hands_the_language_to_its_program(state, tmp_path, monkeypatch):
    engine = engines.ENGINES["speech-tinyasr"]
    folder = tmp_path / "model"
    _pinned(engine, folder, commit="older")
    services.set_runtime(state, "speech-tiny", {"python": sys.executable, "folder": str(folder)})
    monkeypatch.setattr(media, "_decoder", lambda: ["decoder"])
    assert "не скачана" in engines.engine_problem(engine, state), "a download of another commit is not used"
    _pinned(engine, folder)
    assert engines.engine_problem(engine, state) is None
    asked = {}
    monkeypatch.setattr(speech, "_recognize", lambda inputs, out, python, arguments: asked.update(python=python, arguments=arguments) or {})
    speech._tiny_run(engine, engines.settings(engine, state), {"media": Path("x")}, {"language": "uk", "words_per_line": 4}, tmp_path)
    args = asked["arguments"]
    assert args[:2] == ["--engine", "tinyasr"] and args[args.index("--lang") + 1] == "uk" and args[args.index("--model") + 1] == str(folder)
    assert args[args.index("--words-per-line") + 1] == "4" and asked["python"] == sys.executable
    with pytest.raises(ValueError, match="не знает язык de"):
        speech._tiny_run(engine, engines.settings(engine, state), {"media": Path("x")}, {"language": "de"}, tmp_path)


# ---- the download --------------------------------------------------------------------------------------------------------

class _Response:
    def __init__(self, data):
        self.data, self.at = data, 0

    def read(self, n):
        block = self.data[self.at:self.at + n]
        self.at += len(block)
        return block

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _blob(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _engine_with(files):
    pins = {"base": "https://example.invalid/", "commit": "c0ffee", "license": "Apache-2.0", "project": "https://example.invalid/p", "files": []}
    for name, data, packed in files:
        sent = gzip.compress(data) if packed else data
        pins["files"].append({"name": name, "path": f"models/{name}" + (".gz" if packed else ""), "size": len(sent), "blob": _blob(sent), "gzip": packed, "_sent": sent})
    return engines.Engine(id="t", title="T", slot=speech.SLOT, executor="speech-tinyasr", body={"download": pins})


def test_the_model_is_downloaded_checked_unpacked_and_named(tmp_path):
    engine = _engine_with([("asr.tzf", b"model bytes" * 100, True), ("tinyasr.wasm", b"\0asm program", False)])
    served = {engine.body["download"]["base"] + f["path"]: f.pop("_sent") for f in engine.body["download"]["files"]}
    asked = []

    def opener(request, timeout):
        asked.append(request.full_url)
        return _Response(served[request.full_url])

    state = {"running": True, "loaded": 0, "error": None}
    speech._fetch(engine, tmp_path / "m", state, opener)
    assert state["error"] is None and state["running"] is False and len(asked) == 2
    assert (tmp_path / "m" / "asr.tzf").read_bytes() == b"model bytes" * 100, "unpacked"
    assert (tmp_path / "m" / "tinyasr.wasm").read_bytes() == b"\0asm program"
    assert speech.tiny_ready(engine, tmp_path / "m")
    assert sorted(p.name for p in (tmp_path / "m").iterdir()) == ["asr.tzf", "pinned.json", "tinyasr.wasm"], "no parts left"
    assert speech.blob_sha(tmp_path / "m" / "tinyasr.wasm") == _blob(b"\0asm program")


def test_a_changed_file_is_refused_and_nothing_half_done_stays(tmp_path):
    engine = _engine_with([("asr.tzf", b"model", True), ("vad.onnx", b"vad", False)])
    for f in engine.body["download"]["files"]:
        f.pop("_sent")
    state = {"running": True, "loaded": 0, "error": None}
    speech._fetch(engine, tmp_path / "m", state, lambda request, timeout: _Response(b"something else entirely"))
    assert "не совпал с файлом того коммита" in state["error"] or "больше, чем записано" in state["error"]
    assert not speech.tiny_ready(engine, tmp_path / "m") and not any((tmp_path / "m").iterdir())


def test_the_pinned_files_are_those_of_the_named_commit():
    data = json.loads((ROOT / "src/buildbible/extensions/media_workbench/pack/engines/speech-tinyasr.json").read_text(encoding="utf-8"))
    pins = data["body"]["download"]
    assert pins["base"].endswith(pins["commit"] + "/") and pins["license"] == "Apache-2.0"
    assert {f["name"] for f in pins["files"]} >= {"tinyasr.wasm", "asr.tzf", "vad.onnx", "para.tpar", "LICENSE"}
    assert all(len(f["blob"]) == 40 and f["size"] > 0 for f in pins["files"])
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "TinyASR" in notices and "Apache-2.0" in notices and "Silero VAD" in notices


# ---- TinyASR's program -------------------------------------------------------------------------------------------------------

def test_tinyasr_pieces_become_words_with_breaks_and_glued_parts():
    words = []
    sw.add_words([{"text": "Привет,", "start": 0.5, "end": 0.9}, {"text": "мир.", "start": 1.0, "end": 1.4},
                  {"text": "\n\n", "start": 1.4, "end": 1.4, "join": True}, {"text": "Да", "start": 2.0, "end": 2.2},
                  {"text": "-да", "start": 2.2, "end": 2.4, "join": True}], words)
    assert words == [{"word": "Привет,", "start": 0.5, "end": 0.9}, {"word": "мир.", "start": 1.0, "end": 1.4, "after": "\n\n"},
                     {"word": "Да-да", "start": 2.0, "end": 2.4}]
    assert sw.text_of(words) == "Привет, мир.\n\nДа-да"

    words = []  # a piece of several words: each word its own, the time shared by length; a glued part stays glued
    sw.add_words([{"text": "Ну", "start": 0.0, "end": 0.2}, {"text": "-ка раз", "start": 0.2, "end": 1.0, "join": True},
                  {"text": " два три", "start": 1.0, "end": 1.7, "join": True}], words)
    assert words == [{"word": "Ну-ка", "start": 0.0, "end": 0.6}, {"word": "раз", "start": 0.6, "end": 1.0},
                     {"word": "два", "start": 1.0, "end": 1.35}, {"word": "три", "start": 1.35, "end": 1.7}]


class _FakeWasm:
    """A stand-in for the wasmtime package: TinyASR's C API over a memory of bytes, as include/tinyasr.h describes it."""

    def __init__(self, lang_ok=("ru", "en", "uk"), load_fails=False, imports=(("env", "now"),)):
        fake = self
        self.memory, self.top, self.pushed, self.queue, self.finished = bytearray(1 << 16), 16, [], [], False
        self.lang_ok, self.load_fails, self.imports, self.freed, self.sizes = lang_ok, load_fails, imports, [], {}

        class Memory:
            def write(self, store, data, at):
                fake.memory[at:at + len(data)] = data

            def read(self, store, a, b):
                return bytearray(fake.memory[a:b])

            def data_len(self, store):
                return len(fake.memory)

        def cstr(at):
            at &= 0xFFFFFFFF
            return bytes(fake.memory[at:fake.memory.index(0, at)]).decode()

        def put(text):
            data = text.encode() + b"\0"
            at = alloc(len(data))
            fake.memory[at:at + len(data)] = data
            return at

        def dealloc(p, n):   # Rust frees by the layout it was given: the size must be the one asked for
            assert fake.sizes.pop(p & 0xFFFFFFFF) == n, f"freed {p} with size {n}, not its own"

        def given(n):
            at = alloc(n)
            fake.sizes[at] = n
            return at

        def alloc(n):
            at = fake.top
            fake.top += (n + 15) // 16 * 16
            if fake.top > len(fake.memory):
                fake.memory.extend(bytes(fake.top - len(fake.memory) + 4096))
            return at

        def load(asr, asr_n, vad, vad_n, err, err_n):
            if fake.load_fails or bytes(fake.memory[asr:asr + asr_n]) != b"ASR":
                fake.memory[err:err + 8] = b"bad tzf\0"
                return 0
            return -2000   # an address past 2 GB comes back with a sign

        def file_new(models, lang, beam, err, err_n):
            assert models == -2000, "the address goes back as it came"
            if cstr(lang) not in fake.lang_ok:
                fake.memory[err:err + 12] = b"no language\0"
                return 0
            return 77

        def push(f, pcm, n):
            fake.pushed.append(struct.unpack(f"<{n}f", bytes(fake.memory[pcm:pcm + 4 * n])))
            fake.queue.append(json.dumps([{"text": f"кусок{len(fake.pushed)}", "start": len(fake.pushed) * 10.0, "end": len(fake.pushed) * 10.0 + 0.5}]))

        def finish(f):
            fake.finished = True
            fake.queue.append(json.dumps([{"text": "конец.", "start": 99.0, "end": 99.5}]))

        def next_(f):
            return put(fake.queue.pop(0)) if fake.queue else 0

        self.exports = {
            "memory": Memory(), "tinyasr_alloc": lambda store, n: given(n), "tinyasr_dealloc": lambda store, p, n: dealloc(p, n),
            "tinyasr_load": lambda store, *a: load(*a), "tinyasr_set_para": lambda store, *a: 1,
            "tinyasr_file_new": lambda store, *a: file_new(*a), "tinyasr_file_push": lambda store, *a: push(*a),
            "tinyasr_file_finish": lambda store, f: finish(f), "tinyasr_file_next": lambda store, f: next_(f),
            "tinyasr_file_position": lambda store, f: len(fake.pushed) * 10.0 - 2,
            "tinyasr_file_free": lambda store, f: fake.freed.append("file"), "tinyasr_free": lambda store, m: fake.freed.append("models")}

        class Imported:
            def __init__(self, module, name):
                self.module, self.name = module, name

        class Module:
            imports = [Imported(*i) for i in fake.imports]

            @staticmethod
            def from_file(engine, path):
                return Module()

        class Linker:
            def __init__(self, engine):
                pass

            def define_func(self, module, name, ty, func):
                assert (module, name) == ("env", "now") and isinstance(func(), float)

            def instantiate(self, store, module):
                return type("Instance", (), {"exports": lambda self, store: fake.exports})()

        self.Engine = lambda config: object()
        self.Config = lambda: object()
        self.Store = lambda engine: object()
        self.Module, self.Linker = Module, Linker
        self.FuncType = lambda params, results: (params, results)
        self.ValType = type("ValType", (), {"f64": staticmethod(lambda: "f64")})


def _model_folder(tmp_path, para=True):
    for name, data in (("tinyasr.wasm", b"\0asm"), ("asr.tzf", b"ASR"), ("vad.onnx", b"VAD")) + ((("para.tpar", b"PAR"),) if para else ()):
        (tmp_path / name).write_bytes(data)
    return str(tmp_path)


def test_tinyasr_runs_through_its_c_api_piece_by_piece(tmp_path):
    fake = _FakeWasm()
    asr = sw.TinyAsr(_model_folder(tmp_path), "ru", wasmtime=fake)
    sound = array("h", [16384] * (sw.TINY_CHUNK + 1000))
    at = [0]

    def read(n):
        block = sound[at[0]:at[0] + n]
        at[0] += len(block)
        return block

    seen = []
    text, words, heard = sw.transcribe_tiny(asr, read, len(sound), lambda done, total: seen.append((done, total)))
    asr.close()
    assert heard == len(sound) and [len(p) for p in fake.pushed] == [sw.TINY_CHUNK, 1000]
    assert fake.pushed[0][0] == 0.5, "16-bit samples become floats from -1 to 1"
    assert text == "кусок1 кусок2 конец." and words[-1] == {"word": "конец.", "start": 99.0, "end": 99.5} and fake.finished
    assert seen[0] == (8 * sw.RATE, len(sound)), "the progress is what has been decoded, not what was given"
    assert seen[-1] == (len(sound), len(sound))
    assert fake.freed == ["file", "models"]


def test_tinyasr_tells_its_own_reason_of_a_failure(tmp_path):
    folder = _model_folder(tmp_path)
    with pytest.raises(ValueError, match="не прочитал модель: bad tzf"):
        sw.TinyAsr(folder, "ru", wasmtime=_FakeWasm(load_fails=True))
    with pytest.raises(ValueError, match="не начал распознавание: no language"):
        sw.TinyAsr(folder, "de", wasmtime=_FakeWasm())
    with pytest.raises(ValueError, match="просит неизвестное: wasi.fd_write"):
        sw.TinyAsr(folder, "ru", wasmtime=_FakeWasm(imports=(("env", "now"), ("wasi", "fd_write"))))
    (tmp_path / "vad.onnx").unlink()
    with pytest.raises(ValueError, match="нет файла vad.onnx"):
        sw.TinyAsr(folder, "ru", wasmtime=_FakeWasm())
    assert sw._i32(0xFFFFF830) == -2000 and sw._u32(-2000) == 0xFFFFF830


def test_the_program_writes_the_same_files_for_tinyasr(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sw, "TinyAsr", lambda folder, lang, beam: type("A", (), {
        "push": lambda self, s: None, "finish": lambda self: None, "position": lambda self: 1.0, "close": lambda self: None,
        "next": lambda self, q=[[{"text": "Раз,", "start": 0.1, "end": 0.4}, {"text": "два.", "start": 0.5, "end": 0.9}]]: q.pop() if q else None})())
    (tmp_path / "sound.raw").write_bytes(b"\0" * 32000)
    code = sw.main(["--engine", "tinyasr", "--audio", str(tmp_path / "sound.raw"), "--model", str(tmp_path), "--out", str(tmp_path / "out"), "--lang", "ru"])
    assert code == 0, capsys.readouterr().out
    report = json.loads((tmp_path / "out" / "transcript.json").read_text(encoding="utf-8"))
    assert report["text"] == "Раз, два." and report["model"] == "TinyASR" and report["language"] == "ru" and report["duration"] == 1.0
    assert isinstance(report["peak_mb"], int) and report["peak_mb"] > 0, "the program says how much memory it held"
    assert (tmp_path / "out" / "subtitles.srt").read_text(encoding="utf-8").startswith("1\n00:00:00,100 --> 00:00:01,200\nРаз, два.")


# ---- the mended text -------------------------------------------------------------------------------------------------------------

@pytest.fixture
def studio(tmp_path, state):
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Разобрать запись.**\n", encoding="utf-8")
    owner = owner_client(create_app(state / "buildbible.db"))
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp")}).json()
    return owner, made["project_id"], tmp_path / "comp"


def _act(owner, action, payload):
    return owner.post(f"/api/workbench/tools/{speech.TOOL}/action", json={"action": action, "payload": payload})


def test_the_mended_text_becomes_text_subtitles_and_words_in_work(studio):
    owner, pid, companion = studio
    words = [{"word": "Привет,", "start": 0.1, "end": 0.5}, {"word": "мир.", "start": 0.6, "end": 1.0, "after": "\n"},
             {"word": "Ещё", "start": 2.0, "end": 2.3}]
    saved = _act(owner, "save_text", {"project": pid, "name": "Запись 1", "words": words, "words_per_line": 2, "model": "TinyASR"})
    assert saved.status_code == 200, saved.text
    names = [s["asset"] for s in saved.json()["saved"]]
    assert names == ["Запись-1-text", "Запись-1-subtitles", "Запись-1-words"]
    text = (companion / saved.json()["saved"][0]["file"]).read_text(encoding="utf-8")
    srt = (companion / saved.json()["saved"][1]["file"]).read_text(encoding="utf-8")
    kept = json.loads((companion / saved.json()["saved"][2]["file"]).read_text(encoding="utf-8"))
    assert text == "Привет, мир.\nЕщё\n" and srt.startswith("1\n00:00:00,100 --> 00:00:01,300\nПривет, мир.\n")
    assert kept["edited"] is True and kept["words"][1]["after"] == "\n" and kept["model"] == "TinyASR"
    assert jobs.asset_state(companion, "Запись-1-text")["log"][0]["by"] == "owner"

    words[2]["word"] = "Ещё раз"
    assert _act(owner, "save_text", {"project": pid, "name": "Запись 1", "words": words}).status_code == 422, "a word without a space"
    words[2]["word"] = "Снова"
    again = _act(owner, "save_text", {"project": pid, "name": "Запись 1", "words": words})
    assert again.status_code == 200
    state = jobs.asset_state(companion, "Запись-1-text")
    assert state["can_undo"] and (companion / state["file"]).read_text(encoding="utf-8") == "Привет, мир.\nСнова\n", "a new version, the former in its history"


def test_words_that_cannot_be_kept_are_refused_with_the_reason(studio):
    owner, pid, _companion = studio
    good = {"word": "да", "start": 1.0, "end": 1.2}
    for words, said in (([], "список слов"), ([{"word": "да", "start": 2.0, "end": 1.0}], "время идёт назад"),
                        ([good, {"word": "нет", "start": 0.5, "end": 0.6}], "время идёт назад"),
                        ([{"word": "да", "start": "1", "end": 2}], "числа секунд"), ([{"word": " ", "start": 0, "end": 1}], "непустая строка")):
        answer = _act(owner, "save_text", {"project": pid, "name": "x", "words": words})
        assert answer.status_code == 422 and said in answer.json()["detail"], (words, answer.text)
    assert _act(owner, "save_text", {"project": "no-such", "name": "x", "words": [good]}).status_code == 422
    assert _act(owner, "save_text", {"project": pid, "name": "x", "words": [good], "words_per_line": 0}).status_code == 422


def test_texts_of_another_recording_get_their_own_name(studio):
    owner, pid, _companion = studio
    words = [{"word": "да", "start": 1.0, "end": 1.2}]

    def name(**more):
        answer = _act(owner, "save_text", {"project": pid, "name": "take", "words": words, **more})
        assert answer.status_code == 200, answer.text
        return answer.json()["name"]

    assert name(source="take-wav@aaa") == "take"
    assert name(source="take-wav@bbb") == "take", "a new version of the same recording keeps its name"
    assert name(source="take-mp4@aaa") == "take-2", "another recording with the same name does not overwrite it"
    assert name(source="take-mp4@ccc") == "take-2"
    assert name() == "take", "without a source the name given is used"
    answer = _act(owner, "save_text", {"project": pid, "name": "nul", "words": words})
    assert answer.status_code == 200 and answer.json()["name"] == "nul_", "a device name of Windows is not a file name"


def test_a_wrong_model_folder_is_said_and_the_other_engine_still_answers(studio, state):
    owner, pid, _companion = studio
    services.set_runtime(state, "speech-tiny", {"folder": "relative/folder"})
    answer = _act(owner, "status", {"project": pid})
    assert answer.status_code == 200, answer.text
    found = answer.json()
    assert found["model"]["broken"] is True and "полный путь" in found["model"]["error"]
    assert set(found["engines"]) == {"speech-sherpa", "speech-tinyasr"} and found["engines"]["speech-sherpa"]
    assert found["button"] == ["speech-tinyasr"], "the engine set up with a button is named by its data"


def test_the_page_offers_the_choice_the_words_and_the_saving():
    page = (ROOT / "src/buildbible/extensions/speech_studio/ui/speech.mjs").read_text(encoding="utf-8")
    assert "enginePicker(S.op" in page and "'save_text'" in page and "'model_get'" in page and "retime(" in page
    assert "wave.listen({ from:" in page, "a word is listened to from its place"


def test_the_comparison_counts_wrong_words_and_letters_of_plain_texts():
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import speech_compare as sc
    finally:
        sys.path.remove(str(ROOT / "tools"))
    assert sc.plain("Ёлка, ёлка — «зелёная»!") == ["елка", "елка", "зеленая"]
    assert sc.errors("Мама мыла раму.", "мама мыла раму") == {"wer": 0.0, "cer": 0.0, "words": 3, "heard_words": 3}
    got = sc.errors("мама мыла раму", "мама мыла рану сегодня")
    assert got["wer"] == round(100 * 2 / 3, 2) and 0 < got["cer"] < got["wer"]
    assert sc.distance("кот", "скот") == 1 and sc.distance([], [1, 2]) == 2
