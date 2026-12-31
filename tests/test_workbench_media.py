"""Media tools of the workbench: key frames of a video and speech to text — for a person and for an agent.

The arithmetic is tested on made-up frames and sound. The operations run end to end through the job
contract with small stand-in programs in place of the video decoder and of the speech library, so the
tests need neither; one more test runs the real decoder where it is installed.
"""
import asyncio
import importlib
import json
import shutil
import sys
import zipfile
from array import array
from pathlib import Path

import pytest

from buildbible import cli
from buildbible.extensions.media_workbench import keyframes as kf
from buildbible.extensions.media_workbench import speech_worker as sw
from buildbible.extensions.workbench import media, speech
from buildbible.onboarding import jobs, services
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.mcp_server import build_server
from buildbible.server.app import create_app
from conftest import owner_client

WEB = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "web"

# A stand-in for the decoder: writes what the operation asks for, so the flow is tested without the program.
FAKE_DECODER = r'''
import sys
from pathlib import Path
args = sys.argv[1:]
if "-show_entries" in args:
    print("3.0")
    sys.exit(0)
source = Path(args[args.index("-i") + 1])
if source.read_bytes()[:5] == b"BROKE":
    print("Invalid data found when processing input", file=sys.stderr)
    sys.exit(1)
target, filters = Path(args[-1]), args[args.index("-vf") + 1] if "-vf" in args else ""
if "rawvideo" in args:            # the scan: 30 small grey frames — 10 dark, 10 light, 10 dark
    side = 96
    target.write_bytes(b"".join(bytes([20 if (i // 10) % 2 == 0 else 220]) * (side * side) for i in range(30)))
elif "s16le" in args:             # the sound: three seconds of a quiet tone
    import array
    array.array("h", [((i % 80) - 40) * 100 for i in range(48000)]).tofile(target.open("wb"))
else:                             # the chosen frames at full size
    from PIL import Image
    for order in range(filters.count("eq(n,")):
        Image.new("RGB", (160, 90), (40 * order % 255, 90, 160)).save(str(target).replace("%04d", f"{order:04d}"))
print("out_time_us=3000000")
'''

# A stand-in for the speech program: the same command line and the same files as the real one.
FAKE_SPEECH = r'''
import json, sys
from pathlib import Path
args = sys.argv[1:]
value = lambda name: args[args.index(name) + 1]
model = Path(value("--model"))
if not (model / "tokens.txt").is_file():
    print("ERROR: в папке модели нет файла tokens.txt")
    sys.exit(2)
out = Path(value("--out"))
out.mkdir(parents=True, exist_ok=True)
total = Path(value("--audio")).stat().st_size // 2
print(f"PROGRESS {total // 2} {total}", flush=True)
print(f"PROGRESS {total} {total}", flush=True)
words = [{"word": "проверка", "start": 0.1, "end": 0.6}, {"word": "связи", "start": 0.7, "end": 1.1}]
(out / "transcript.txt").write_text("проверка связи\n", encoding="utf-8")
(out / "transcript.json").write_text(json.dumps({"duration": total / 16000, "model": value("--title"),
    "features": value("--features"), "per_line": value("--words-per-line"), "text": "проверка связи", "words": words},
    ensure_ascii=False), encoding="utf-8")
(out / "subtitles.srt").write_text("1\n00:00:00,100 --> 00:00:01,400\nпроверка связи\n", encoding="utf-8")
'''


@pytest.fixture(autouse=True)
def the_loaded_module():
    """Another test may drop the workbench modules so that they load afresh. The operations then belong to
    the fresh module, so the stand-in programs must be put into it, not into the copy imported above."""
    global media, speech
    media = importlib.import_module("buildbible.extensions.workbench.media")
    speech = importlib.import_module("buildbible.extensions.workbench.speech")


@pytest.fixture
def state(tmp_path, monkeypatch):
    folder = tmp_path / "state"
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(folder))
    jobs.load_operations(folder)
    yield folder
    media.configure(None)
    speech.configure(None)


@pytest.fixture
def fake_decoder(tmp_path, monkeypatch):
    script = tmp_path / "fake_decoder.py"
    script.write_text(FAKE_DECODER, encoding="utf-8")
    monkeypatch.setattr(media, "_decoder", lambda: [sys.executable, str(script)])
    monkeypatch.setattr(media, "_prober", lambda: [sys.executable, str(script)])
    return script


@pytest.fixture
def project(tmp_path):
    product = tmp_path / "product"
    (product / "clips").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1 Разобрать запись.**\n", encoding="utf-8")
    (product / "clips" / "take.mp4").write_bytes(b"not a real video, the stand-in decoder does not read it")
    (product / "clips" / "broken.mp4").write_bytes(b"BROKEN")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "state" / "buildbible.db")
    return product, companion


def _asset(companion, name="take", path="clips/take.mp4"):
    return f"{name}@{jobs.import_asset(companion, 'owner', name, 'product', path)['sha']}"


def _speech_setup(state, tmp_path, **extra):
    model = tmp_path / "model"
    model.mkdir(exist_ok=True)
    (model / "tokens.txt").write_text("а 0\n", encoding="utf-8")
    (model / "speech.onnx").write_bytes(b"model")
    services.set_runtime(state, "speech", {"model": str(model), "python": sys.executable, "features": 64,
                                           "title": "Проверочная модель", **extra})
    return model


def _sherpa_problem(state):
    from buildbible.onboarding import engines
    return engines.engine_problem(engines.ENGINES["speech-sherpa"], state)


# ---- key frames: the arithmetic ----------------------------------------------------------------------

def _grey(level):
    return bytes([level]) * kf.FRAME


def _frames(levels):
    frames = kf.Frames()
    for level in levels:
        frames.add(_grey(level))
    return frames


def test_difference_is_zero_for_the_same_picture_and_one_for_black_against_white():
    assert kf.difference(_grey(0), _grey(0)) == 0.0
    assert kf.difference(_grey(0), _grey(255)) == pytest.approx(1.0)
    assert kf.difference(_grey(100), _grey(151)) == pytest.approx(0.2, abs=0.001)


def test_a_frame_is_kept_when_it_differs_from_the_last_kept_one_and_the_ends_always_are():
    frames = _frames([20] * 10 + [220] * 10 + [20] * 10)
    times = [i / 10 for i in range(30)]
    keep, diffs = kf.choose(frames, times, threshold=0.06, min_gap=0.25)
    assert keep == [0, 10, 20, 29], "one picture per scene, plus the last frame"
    assert diffs[10] == pytest.approx(200 / 255, abs=0.01) and diffs[29] == 0.0
    assert kf.choose(_frames([50] * 5), [0, 1, 2, 3, 4], 0.06, 0.25)[0] == [0, 4]
    assert kf.choose(_frames([50]), [0], 0.06, 0.25)[0] == [0]
    assert kf.choose(kf.Frames(), [], 0.06, 0.25) == ([], {})


def test_a_slow_change_adds_up_because_the_comparison_is_with_the_last_kept_frame():
    levels = list(range(0, 120, 4))            # each frame differs from its neighbour by 4/255 only
    keep, _ = kf.choose(_frames(levels), [i / 10 for i in range(len(levels))], threshold=0.06, min_gap=0.0)
    assert len(keep) > 4 and keep[1] == 4, "16/255 is the first step past the threshold"


def test_min_gap_and_the_frame_limit_thin_the_choice():
    flicker = _frames([20, 220] * 15)
    times = [i / 10 for i in range(30)]
    every, _ = kf.choose(flicker, times, 0.06, 0.0)
    assert len(every) == 30
    spaced, _ = kf.choose(flicker, times, 0.06, 0.5)
    assert all(b - a >= 5 for a, b in zip(spaced, spaced[1:-1])), "half a second between kept frames"
    steps = _frames([10, 10, 60, 60, 200, 200, 30, 30])   # changes of different size
    keep, _, used = kf.fit(steps, [i for i in range(8)], 0.06, 0.0, limit=4)
    assert len(keep) <= 4 and used > 0.06 and keep[0] == 0 and keep[-1] == 7
    assert kf.fit(steps, [i for i in range(8)], 0.06, 0.0, limit=50)[2] == 0.06


def test_the_contact_sheet_puts_the_frames_in_rows_with_labels(tmp_path):
    from PIL import Image
    pictures = []
    for order in range(5):
        file = tmp_path / kf.frame_name(order, order * 1.5)
        Image.new("RGB", (320, 180), (order * 50, 40, 90)).save(file)
        pictures.append((file, f"{order}  {order * 1.5:.2f}s"))
    assert pictures[3][0].name == "kf_003_0004.50s.jpg"
    sheet = kf.contact_sheet(pictures, tmp_path / "sheet.jpg", columns=3)
    with Image.open(sheet) as image:
        assert image.size == (3 * kf.TILE, 2 * (135 + kf.LABEL))
    with pytest.raises(ValueError):
        kf.contact_sheet([], tmp_path / "none.jpg")


# ---- key frames: the operation -----------------------------------------------------------------------

def test_key_frames_of_a_video_become_a_sheet_an_archive_and_a_report(state, project, fake_decoder):
    product, companion = project
    before = sorted(p.name for p in (product / "clips").iterdir())
    done = jobs.start_job(companion, "owner", media.KEYFRAMES, {"video": _asset(companion)}, {"max_side": 640})
    assert done["status"] == "preview", done["error"]
    assert set(done["outputs"]) == {"sheet", "frames", "report"}
    out = companion / "jobs" / done["id"] / "out"
    report = json.loads((out / "keyframes.json").read_text(encoding="utf-8"))
    assert [row["t"] for row in report["frames"]] == [0.0, 1.0, 2.0, 2.9]
    assert report["scanned_frames"] == 30 and report["video"] == "take.mp4" and report["duration"] == 3.0
    names = [Path(row["file"]).name for row in report["frames"]]
    assert names == ["kf_000_0000.00s.jpg", "kf_001_0001.00s.jpg", "kf_002_0002.00s.jpg", "kf_003_0002.90s.jpg"]
    assert all((out / row["file"]).is_file() for row in report["frames"]), "an agent reads the frames one by one"
    with zipfile.ZipFile(out / "frames.zip") as bundle:
        assert bundle.namelist() == names, "a person saves them all at once"
    assert (out / "sheet.jpg").stat().st_size > 1000
    assert not (out / "_work").exists(), "nothing temporary is left in the job"
    assert done["progress"]["fraction"] == 1.0 and "кадров 4" in done["progress"]["text"]
    assert sorted(p.name for p in (product / "clips").iterdir()) == before, "the project is only read"


def test_a_video_that_cannot_be_read_fails_with_the_decoders_own_words(state, project, fake_decoder):
    product, companion = project
    failed = jobs.start_job(companion, "owner", media.KEYFRAMES,
                            {"video": _asset(companion, "broken", "clips/broken.mp4")}, {})
    assert failed["status"] == "failed"
    assert "Не удалось прочитать видео" in failed["error"] and "Invalid data found" in failed["error"]
    assert not (companion / "jobs" / failed["id"] / "out" / "_work").exists()


def test_wrong_parameters_are_refused_before_anything_runs(state, project, fake_decoder):
    product, companion = project
    ref = _asset(companion)
    for bad in ({"max_frames": 1}, {"threshold": 0}, {"fps": 100}, {"folder": "x"}, {"columns": 0}):
        with pytest.raises(ValueError):
            jobs.start_job(companion, "owner", media.KEYFRAMES, {"video": ref}, bad)
    assert jobs.list_jobs(companion) == []


def test_without_the_decoder_the_operation_says_so_instead_of_failing_later(state, monkeypatch):
    monkeypatch.setattr(media.programs, "find", lambda entry, **kw: None)
    described = {d["id"]: d for d in jobs.describe_operations()}
    assert "ffmpeg" in described[media.KEYFRAMES]["problem"]
    assert described[media.KEYFRAMES]["derives"] and described[media.KEYFRAMES]["labels"]["sheet"] == "лист с кадрами"
    assert described[media.KEYFRAMES]["about"].startswith("Оставляет из видео")


@pytest.mark.requires_ffmpeg
def test_the_real_decoder_finds_the_cuts_of_a_generated_video(state, tmp_path):
    decoder = shutil.which("ffmpeg")
    if not decoder:
        pytest.skip("ffmpeg is not installed on this computer")
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Разобрать запись.**\n", encoding="utf-8")
    import subprocess
    made = subprocess.run(
        [decoder, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=2:r=25",
         "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=2:r=25", "-f", "lavfi", "-i", "color=c=white:s=320x180:d=2:r=25",
         "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1,format=yuv420p[v]", "-map", "[v]", str(product / "cuts.mp4")],
        capture_output=True, timeout=120)
    if made.returncode != 0:
        pytest.skip("this ffmpeg cannot generate the test video")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "state" / "buildbible.db")
    done = jobs.start_job(companion, "owner", media.KEYFRAMES, {"video": _asset(companion, "cuts", "cuts.mp4")}, {})
    assert done["status"] == "preview", done["error"]
    report = json.loads((companion / "jobs" / done["id"] / "out" / "keyframes.json").read_text(encoding="utf-8"))
    assert [row["t"] for row in report["frames"]][:3] == [0.0, 2.0, 4.0], "both cuts, to the frame"


# ---- speech: the arithmetic of the separate program ---------------------------------------------------

def test_the_cut_goes_into_the_quietest_moment():
    loud, quiet = [3000, -3000] * 400, [0] * 800
    samples = loud * 3 + quiet + loud * 3
    cut = sw.quietest(samples, 0, len(samples), window=800)
    assert 2400 <= cut - 400 <= 2400 + 1, "the middle of the silent stretch"
    assert sw.quietest([1, 2, 3], 0, 3, window=800) == 1, "shorter than the window: the middle"


def test_long_sound_is_cut_into_pieces_that_cover_it_without_gaps():
    rate = 100
    sound = array("h", ([500, -500] * 50 + [0] * 20) * 60)  # 72 "seconds" with a pause in every 1.2
    at = [0]

    def read(count):
        block = sound[at[0]:at[0] + count]
        at[0] += len(block)
        return block

    parts = list(sw.pieces(read, low=14.0, high=22.0, rate=rate))
    assert len(parts) >= 3 and parts[0][0] == 0
    assert all(14 * rate <= len(samples) <= 22 * rate for _first, samples in parts[:-1])
    assert all(first == sum(len(s) for _f, s in parts[:n]) for n, (first, _s) in enumerate(parts)), "no gaps, no overlaps"
    assert sum(len(samples) for _first, samples in parts) == len(sound)
    assert list(sw.pieces(lambda count: array("h"))) == [], "no sound: no pieces"


def test_letters_with_times_become_words_and_subtitles_do_not_overlap():
    tokens = ["п", "р", "и", " ", "в", "е", "т", " ", " ", "м", "и", "р"]
    stamps = [0.0, 0.1, 0.2, 0.3, 1.0, 1.1, 1.2, 1.3, 1.4, 2.0, 2.1, 2.2]
    words = sw.words_of(tokens, stamps, shift=10.0)
    assert words == [{"word": "при", "start": 10.0, "end": 10.2}, {"word": "вет", "start": 11.0, "end": 11.2},
                     {"word": "мир", "start": 12.0, "end": 12.2}]
    text = sw.subtitles(words, per_line=2)
    assert text.splitlines()[:3] == ["1", "00:00:10,000 --> 00:00:11,500", "при вет"]
    assert "2\n00:00:12,000 --> 00:00:12,500\nмир" in text
    close = [{"word": "а", "start": 0.0, "end": 1.0}, {"word": "б", "start": 1.1, "end": 2.0}]
    assert "00:00:00,000 --> 00:00:01,100" in sw.subtitles(close, per_line=1), "a line ends where the next begins"
    assert sw.clock(3661.5) == "01:01:01,500" and sw.subtitles([]) == ""


def test_the_program_recognizes_piece_by_piece_and_shifts_the_times():
    class Stream:
        def __init__(self):
            self.result = None

        def accept_waveform(self, rate, samples):
            assert rate == 16000 and all(-1.0 <= value <= 1.0 for value in samples[:100])
            self.count = len(samples)

    class Recognizer:
        def __init__(self):
            self.calls = 0

        def create_stream(self):
            return Stream()

        def decode_stream(self, stream):
            self.calls += 1
            stream.result = type("Result", (), {"text": f" часть{self.calls} ", "tokens": ["д", "а"], "timestamps": [0.5, 0.6]})()

    sound = array("h", [1000] * (16000 * 50))  # 50 seconds: three pieces
    at = [0]

    def read(count):
        block = sound[at[0]:at[0] + count]
        at[0] += len(block)
        return block

    seen = []
    recognizer = Recognizer()
    text, words, heard = sw.transcribe(recognizer, read, len(sound), lambda done, total: seen.append((done, total)))
    assert recognizer.calls == 3 and text == "часть1 часть2 часть3" and heard == len(sound)
    assert [w["word"] for w in words] == ["да", "да", "да"]
    assert words[0]["start"] == 0.5 and words[1]["start"] > 14 and words[2]["start"] > words[1]["start"]
    assert seen[-1] == (len(sound), len(sound))


def test_the_program_says_plainly_what_is_missing(tmp_path, capsys):
    (tmp_path / "sound.raw").write_bytes(b"\0" * 3200)
    code = sw.main(["--audio", str(tmp_path / "sound.raw"), "--model", str(tmp_path), "--out", str(tmp_path / "out")])
    assert code == 2 and capsys.readouterr().out.startswith("ERROR: ")
    with pytest.raises(ValueError, match="tokens.txt"):
        sw.model_files(str(tmp_path))
    (tmp_path / "tokens.txt").write_text("а 0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="ровно один"):
        sw.model_files(str(tmp_path))
    (tmp_path / "one.onnx").write_bytes(b"m")
    assert sw.model_files(str(tmp_path)) == (str(tmp_path / "one.onnx"), str(tmp_path / "tokens.txt"))
    text = Path(sw.__file__).read_text(encoding="utf-8")
    assert "buildbible" not in text.replace("BuildBible", ""), "the program runs in a Python that has no BuildBible"


# ---- speech: the operation ---------------------------------------------------------------------------

def test_speech_of_a_recording_becomes_text_subtitles_and_a_report(state, project, fake_decoder, tmp_path, monkeypatch):
    product, companion = project
    worker = tmp_path / "fake_speech.py"
    worker.write_text(FAKE_SPEECH, encoding="utf-8")
    monkeypatch.setattr(speech, "WORKER", worker)
    _speech_setup(state, tmp_path)
    assert {d["id"]: d for d in jobs.describe_operations()}[speech.SLOT]["problem"] is None
    done = jobs.start_job(companion, "owner", speech.SLOT, {"media": _asset(companion)}, {"words_per_line": 5})
    assert done["status"] == "preview", done["error"]
    out = companion / "jobs" / done["id"] / "out"
    assert sorted(p.name for p in out.iterdir()) == ["subtitles.srt", "transcript.json", "transcript.txt"]
    assert (out / "transcript.txt").read_text(encoding="utf-8") == "проверка связи\n"
    report = json.loads((out / "transcript.json").read_text(encoding="utf-8"))
    assert report["duration"] == 3.0 and report["model"] == "Проверочная модель"
    assert report["features"] == "64" and report["per_line"] == "5", "the owner's settings and the parameter reach the program"
    assert "слов 2" in done["progress"]["text"]


def test_speech_that_is_not_set_up_says_how_to_set_it_up(state, project, fake_decoder, tmp_path):
    product, companion = project
    problem = {d["id"]: d for d in jobs.describe_operations()}[speech.SLOT]["problem"]
    assert "не настроено" in problem and "buildbible runtime set speech" in problem
    failed = jobs.start_job(companion, "owner", speech.SLOT, {"media": _asset(companion)}, {})
    assert failed["status"] == "failed" and "не настроено" in failed["error"]

    services.set_runtime(state, "speech", {"model": str(tmp_path / "no-such-folder"), "python": sys.executable})
    assert "не найдена" in {d["id"]: d for d in jobs.describe_operations()}[speech.SLOT]["problem"]
    model = _speech_setup(state, tmp_path, python=str(tmp_path / "no-python.exe"))
    assert "Python для распознавания речи не найден" in _sherpa_problem(state)
    services.set_runtime(state, "speech", {"python": sys.executable, "features": "много"})
    assert "features" in _sherpa_problem(state)
    services.set_runtime(state, "speech", {"features": 64})
    (model / "tokens.txt").unlink()
    assert "tokens.txt" in _sherpa_problem(state)


def test_a_failure_of_the_speech_program_reaches_the_owner_in_its_own_words(state, project, fake_decoder, tmp_path, monkeypatch):
    product, companion = project
    worker = tmp_path / "fake_speech.py"
    worker.write_text(FAKE_SPEECH.replace('if not (model / "tokens.txt").is_file():', "if True:"), encoding="utf-8")
    monkeypatch.setattr(speech, "WORKER", worker)
    _speech_setup(state, tmp_path)
    failed = jobs.start_job(companion, "owner", speech.SLOT, {"media": _asset(companion)}, {})
    assert failed["status"] == "failed" and "в папке модели нет файла tokens.txt" in failed["error"]
    assert not (companion / "jobs" / failed["id"] / "out" / "_work").exists()


# ---- the owner's settings for what operations need ----------------------------------------------------

def test_runtime_settings_live_in_the_owners_registry_beside_programs(state, capsys):
    services.add(state, "tool", {"kind": "program", "title": "Программа",
                                 "start": {"argv": [sys.executable, "-c", "pass"], "cwd": str(Path(sys.executable).parent)}})
    assert services.runtimes(state) == {}
    assert services.set_runtime(state, "speech", {"model": "D:/projects/model", "features": 64}) == \
        {"model": "D:/projects/model", "features": 64}
    assert services.set_runtime(state, "speech", {"features": None, "threads": 2}) == {"model": "D:/projects/model", "threads": 2}
    assert "tool" in services.registered(state), "programs are untouched"
    for name, values in (("Bad Name", {"a": 1}), ("speech", {"Bad-Key": 1}), ("speech", {"model": ["x"]}),
                         ("speech", {"flag": True}), ("speech", {"model": "x" * 1001})):
        with pytest.raises(ValueError):
            services.set_runtime(state, name, values)
    assert cli.main(["runtime", "set", "speech", "model=D:/projects/other", "features=80", "threads="]) == 0
    assert json.loads(capsys.readouterr().out) == {"model": "D:/projects/other", "features": 80}
    assert cli.main(["runtime", "list"]) == 0 and "D:/projects/other" in capsys.readouterr().out
    assert cli.main(["runtime", "remove", "speech"]) == 0 and services.runtimes(state) == {}
    assert services.remove_runtime(state, "speech") is False
    from buildbible.extensions.workbench import texture
    services.set_runtime(state, "speech", {"model": "D:/projects/model"})
    assert texture._registry(services.registry_path(state)).runtimes == {"speech": {"model": "D:/projects/model"}}, \
        "the same file still reads as the registry of model backends"


# ---- a person: the Studio -----------------------------------------------------------------------------

@pytest.fixture
def studio(tmp_path, state):
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Разобрать запись.**\n", encoding="utf-8")
    owner = owner_client(create_app(state / "buildbible.db"))
    made = owner.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp")}).json()
    return owner, f"/api/connected/{made['project_id']}", tmp_path / "comp"


def test_a_big_file_from_the_computer_is_sent_as_it_is_and_becomes_an_asset(studio, monkeypatch):
    owner, base, companion = studio
    data = bytes(range(256)) * 4000  # about a megabyte: more than fits comfortably into JSON text
    sent = owner.put(f"{base}/assets/take-1/content?name=Дубль%201.mp4", content=data,
                     headers={"Content-Type": "application/octet-stream"})
    assert sent.status_code == 201, sent.text
    asset = sent.json()
    assert asset["asset"] == "take-1" and asset["file"].endswith("/Дубль 1.mp4")
    assert (companion / asset["file"]).read_bytes() == data
    assert not list((companion / "jobs").glob(".upload-*")), "the staging folder is gone"
    again = owner.put(f"{base}/assets/take-1/content?name=other.mp4", content=b"x")
    assert again.status_code == 409 and jobs.asset_state(companion, "take-1")["sha"] == asset["sha"]
    assert owner.put(f"{base}/assets/empty/content?name=a.mp4", content=b"").status_code == 422
    assert owner.put(f"{base}/assets/bad%20id!/content?name=a.mp4", content=b"x").status_code == 422
    assert owner.put(f"{base}/assets/no-name/content", content=b"x").status_code == 422
    monkeypatch.setattr(jobs, "IMPORT_LIMIT", 10)
    assert owner.put(f"{base}/assets/huge/content?name=a.mp4", content=b"x" * 11).status_code == 413
    assert [a["asset"] for a in owner.get(f"{base}/workbench").json()["assets"]] == ["take-1"]


def test_the_panel_gets_the_owners_words_for_an_operation_and_runs_it(studio, fake_decoder):
    owner, base, companion = studio
    owner.put(f"{base}/assets/take/content?name=take.mp4", content=b"video bytes")
    shown = {o["id"]: o for o in owner.get(f"{base}/workbench").json()["operations"]}
    frames = shown[media.KEYFRAMES]
    assert frames["title"] == "Ключевые кадры видео" and frames["derives"] is True and frames["problem"] is None
    assert frames["labels"] == {"video": "видео", "sheet": "лист с кадрами", "frames": "все кадры архивом",
                                "report": "отчёт: время каждого кадра"}
    assert frames["params"]["properties"]["threshold"]["title"] == "Насколько кадр должен отличаться"
    assert shown[speech.SLOT]["problem"] and shown["texture-fill"]["derives"] is False
    sha = jobs.asset_state(companion, "take")["sha"]
    started = owner.post(f"{base}/jobs", json={"operation": media.KEYFRAMES, "inputs": {"video": f"take@{sha}"},
                                               "params": {"max_frames": 3}})
    assert started.status_code == 202
    for _ in range(600):
        job = owner.get(f"{base}/jobs/{started.json()['id']}").json()
        if job["finished"]:
            break
    assert job["status"] == "preview", job["error"]
    sheet = owner.get(f"{base}/file", params={"root": "companion", "path": f"jobs/{job['id']}/{job['outputs']['sheet']['file']}"})
    assert sheet.status_code == 200 and sheet.headers["content-type"] == "image/jpeg"


def test_the_panel_script_sends_files_whole_and_offers_to_open_and_save_results():
    page = (WEB / "workbench.js").read_text(encoding="utf-8")
    assert "/content?name=" in page and "method: 'PUT', body: file" in page
    assert "data_base64" not in page, "a picked file no longer goes through JSON text"
    assert "op.derives" in page and "'Сохранить'" in page and "'Открыть'" in page and "Показать текст" in page
    assert "op.problem" in page and "labelOf(op, name)" in page


# ---- an agent: MCP ------------------------------------------------------------------------------------

def _call(server, name, arguments=None):
    result = asyncio.run(server.call_tool(name, arguments or {}))
    content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
    return "".join(getattr(c, "text", str(c)) for c in content)


def test_an_agent_takes_a_file_into_work_runs_the_tool_and_reads_the_result(state, project, fake_decoder):
    product, companion = project
    server = build_server(companion, "claude")
    assert {"list_assets", "import_asset"} <= {t.name for t in asyncio.run(server.list_tools())}
    assert "Ассетов нет" in _call(server, "list_assets")
    listed = _call(server, "list_operations")
    assert "video-keyframes «Ключевые кадры видео»" in listed and "СЕЙЧАС НЕ ЗАПУСТИТЬ" in listed, \
        "speech is not set up here, and the agent is told so before it tries"
    ref = _call(server, "import_asset", {"asset": "take", "path": "clips/take.mp4"}).split(" — ")[0]
    assert ref.startswith("take@") and ref in _call(server, "list_assets")
    assert jobs.asset_state(companion, "take")["log"][0]["by"] == "agent:claude"
    job = _call(server, "start_job", {"operation": "video-keyframes", "inputs": {"video": ref}}).split()[0]
    for _ in range(600):
        line = _call(server, "job_status", {"job_id": job})
        if "[preview]" in line or "[failed]" in line:
            break
    assert "[preview]" in line and "готово, файлы" in line and "применяет он" not in line
    report = Path(line.split("report: ")[1].split(";")[0].strip())
    assert report.is_file() and report.name == "keyframes.json", "the line gives real paths to read"
    first = json.loads(report.read_text(encoding="utf-8"))["frames"][0]["file"]
    assert (report.parent / first).is_file()
