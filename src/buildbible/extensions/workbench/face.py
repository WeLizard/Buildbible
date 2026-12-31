"""Face operations of the workbench: a face video -> a track of the 52 ARKit channels; calibration takes -> a face profile.

Both make new files from their inputs and never change them (``derives``): the track and the profile are
kept as new assets of the project (``jobs.keep_output``), so a profile is the input of the next track.

What they need is named by the owner once, in his registry (``<state dir>/workbench/backends.json``,
``runtimes.face``; the command ``buildbible runtime set face model=<face_landmarker.task> [python=<file>]``):
the model file of the face network and the Python that has its library. The library is used by a separate
small program (``media_workbench/face_worker.py``); BuildBible itself imports neither. Frames are read by the
same video decoder as the other media operations.

The measurements of a video are kept by the video's content in ``<state dir>/cache/face``: a take that was
already looked at (for calibration, or with another profile) is not looked at again.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs, services
from ...storage.safe_io import atomic_write_file_cas
from ..media_workbench import face_track as ft
from . import media
from .folders import sent_jpeg

WORKER = Path(__file__).resolve().parents[1] / "media_workbench" / "face_worker.py"
LIBRARY = "mediapipe"
TIMEOUT = 4 * 3600
CACHE_VERSION = 3  # what is seen on the pictures of a character
READ_VERSION = 6   # what is read off a video: three looks at a picture, a lost face looked at softened, mouth and eyes by their colours, the lines of the face
CARDS_BYTES = 6 << 20
TRACK, CALIBRATE = "face-track", "face-calibrate"
TAKES = ["take1", "take2", "take3", "take4"]
SETUP_HINT = ("укажите файл модели командой: buildbible runtime set face model=<файл face_landmarker.task> "
              "[python=<Python с библиотекой распознавания лица>]")

_STATE: Optional[Path] = None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class TrackParams(_Strict):
    neutral_sec: float = Field(default=0.4, ge=0.05, le=5, title="Нейтральное лицо в начале, секунд",
                               description="дубль начинается со спокойного лица: от него считается каждый канал")
    max_side: int = Field(default=1920, ge=256, le=4096, title="Длинная сторона кадра для разбора, пикселей",
                          description="лицо программа находит и увеличивает сама; меньшая сторона нужна только очень большим видео")


class CalibrateParams(TrackParams):
    pass


def _runtime(state_dir: Optional[Path]) -> Dict[str, str]:
    raw = services.runtimes(state_dir).get("face") if state_dir is not None else None
    if not isinstance(raw, dict) or not raw.get("model"):
        raise ValueError("Распознавание лица не настроено — " + SETUP_HINT)
    model = Path(str(raw["model"]))
    if not model.is_absolute() or not model.is_file():
        raise ValueError(f"Файл модели распознавания лица не найден: {model}")
    python = raw.get("python")
    if python:
        if not Path(str(python)).is_absolute() or not Path(str(python)).is_file():
            raise ValueError(f"Python для распознавания лица не найден: {python}")
    elif importlib.util.find_spec(LIBRARY) is not None:
        python = sys.executable
    else:
        raise ValueError("В Python самой BuildBible нет библиотеки распознавания лица — "
                         "добавьте python=<Python, где она установлена>: " + SETUP_HINT)
    return {"python": str(python), "model": str(model)}


def _probe(video: Path) -> Dict[str, float]:
    """Frame rate and frame count, when the decoder's neighbour can tell them."""
    prober = media._prober()
    found = {"fps": 0.0, "frames": 0.0}
    if not prober:
        return found
    try:
        result = jobs.run_program([*prober, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                   "stream=avg_frame_rate,r_frame_rate,nb_frames", "-of", "json", str(video)], timeout=120)
        stream = (json.loads(result.output or "{}").get("streams") or [{}])[0]
    except (ValueError, TimeoutError, OSError, IndexError):
        return found
    for key in ("avg_frame_rate", "r_frame_rate"):
        top, _, bottom = str(stream.get(key) or "").partition("/")
        try:
            rate = float(top) / float(bottom or 1)
        except (ValueError, ZeroDivisionError):
            continue
        if 0 < rate <= 240:
            found["fps"] = rate
            break
    try:
        found["frames"] = float(stream.get("nb_frames") or 0)
    except ValueError:
        pass
    return found


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def measure(video: Path, max_side: int, low: float, high: float, what: str) -> Dict[str, Any]:
    """Raw measurements of a video (``face_worker.py``), from the cache when it was looked at before."""
    runtime = _runtime(_STATE)
    model = Path(runtime["model"])
    film = _sha(video)[:32]
    key = f"{film}-{model.stat().st_size}-{max_side}-v{READ_VERSION}"
    cache = (_STATE / "cache" / "face") if _STATE is not None else None
    if cache is not None and (cache / f"{key}.json").is_file():
        try:
            return json.loads((cache / f"{key}.json").read_text(encoding="utf-8"))
        except ValueError:
            pass
    decoder = media._decoder()
    info = _probe(video)
    out = video.with_name(video.stem + ".face.raw.json")  # next to the job's own copy of the video

    def seen(line: str) -> None:
        if line.startswith("PROGRESS "):
            _word, done, total = line.split()
            share = int(done) / max(1, int(total))
            jobs.report_progress(low + (high - low) * min(1.0, share), f"{what}: кадр {done} из {total}")

    result = jobs.run_program(
        [runtime["python"], "-I", "-X", "utf8", str(WORKER), "--decoder", decoder[0], "--video", str(video),
         "--model", str(model), "--out", str(out), "--fps", f"{info['fps'] or 24.0:.6g}",
         "--frames", str(int(info["frames"])), "--max-side", str(max_side), "--dots"], timeout=TIMEOUT, on_line=seen)
    if result.code != 0 or not out.is_file():
        said = [line[7:] for line in result.output.splitlines() if line.startswith("ERROR: ")]
        raise ValueError("Разбор лица не удался: " + (said[-1][:300] if said else media._why(result)))
    data = json.loads(out.read_text(encoding="utf-8"))
    out.unlink()
    if cache is not None:
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f"{key}.json").write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        for old in cache.glob(f"{film}-*.json"):  # the same video read by a former reader: nobody will ask for it
            if not old.stem.endswith(f"-v{READ_VERSION}"):
                old.unlink(missing_ok=True)
    return data


def measure_cards(sheet: Any, cell: Any, names: Any, state_dir: Optional[Path]) -> Dict[str, Any]:
    """What the reader sees on the face of a character with one shape on at a time (``face_track.cards``): a JPEG sheet
    of square pictures sent by the page, the calm face first. Kept by the content of the sheet."""
    data = sent_jpeg(sheet, CARDS_BYTES, "Лист снимков лица")
    if not isinstance(cell, int) or not 128 <= cell <= 1024 or not isinstance(names, list) or not 0 < len(names) <= 60 \
            or not all(isinstance(n, str) and n in ft.IX for n in names):
        raise ValueError("Лист снимков лица описан неверно")
    runtime = _runtime(state_dir)
    told = hashlib.sha256(data + json.dumps([cell, names]).encode()).hexdigest()[:32]
    cache = (state_dir / "cache" / "face") if state_dir is not None else None
    kept = cache / f"cards-{told}-{Path(runtime['model']).stat().st_size}-v{CACHE_VERSION}.json" if cache is not None else None
    if kept is not None and kept.is_file():
        try:
            return json.loads(kept.read_text(encoding="utf-8"))
        except ValueError:
            pass
    with tempfile.TemporaryDirectory(prefix="bb-face-") as folder:
        picture, out = Path(folder) / "cards.jpg", Path(folder) / "cards.json"
        picture.write_bytes(data)
        result = jobs.run_program([runtime["python"], "-I", "-X", "utf8", str(WORKER), "--cards", str(picture), "--cell", str(cell),
                                   "--names", ",".join(names), "--model", runtime["model"], "--out", str(out)], timeout=180)
        if result.code != 0 or not out.is_file():
            said = [line[7:] for line in result.output.splitlines() if line.startswith("ERROR: ")]
            raise ValueError("Снимки лица не разобраны: " + (said[-1][:300] if said else media._why(result)))
        found = json.loads(out.read_text(encoding="utf-8"))
    if kept is not None:
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(json.dumps(found, separators=(",", ":")), encoding="utf-8")
    return found


def lines_on(pictures: List[Any], state_dir: Optional[Path]) -> List[Optional[Dict[str, Any]]]:
    """The lines of the face on each of these pictures (rows of RGB, square), as the reader has seen them (``--dots``); ``None`` where it saw no
    face or is not set up: whoever asks has another way to find one."""
    import cv2

    try:
        runtime, decoder = _runtime(state_dir), media._decoder()
    except ValueError:
        return [None] * len(pictures)

    def one(job: Any) -> Optional[Dict[str, Any]]:
        picture, out = job[0], job[1].with_suffix(".json")
        job[1].write_bytes(cv2.imencode(".png", picture[..., ::-1])[1].tobytes())
        jobs.run_program([runtime["python"], "-I", "-X", "utf8", str(WORKER), "--decoder", decoder[0], "--video", str(job[1]), "--model", runtime["model"],
                          "--out", str(out), "--fps", "1", "--frames", "1", "--dots"], timeout=180)
        try:
            return json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    with tempfile.TemporaryDirectory(prefix="bb-face-") as folder:
        return [one((p, Path(folder) / f"face{i}.png")) for i, p in enumerate(pictures)]


def _character_file(state_dir: Path, character: Path) -> Path:
    return Path(state_dir) / "cache" / "face" / f"character-{_sha(character)[:32]}-v{CACHE_VERSION}.json"


def remember_face(state_dir: Optional[Path], character: Path, seen: Dict[str, Any]) -> None:
    """What the reader saw on the face of a character (``measure_cards``), kept by the content of its file."""
    if state_dir is None or not character.is_file():
        return
    atomic_write_file_cas(_character_file(state_dir, character), json.dumps(seen, separators=(",", ":")))


def face_of_character(state_dir: Optional[Path], character: Path) -> Optional[Dict[str, Any]]:
    """The same for a file that was measured before; None when nobody has opened this character with a face yet."""
    if state_dir is None:
        return None
    try:
        return json.loads(_character_file(state_dir, character).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _profile(path: Path) -> Dict[str, Any]:
    try:
        return ft.check_profile(json.loads(Path(path).read_text(encoding="utf-8")))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"Профиль лица не прочитан: {exc}") from exc


def lines_of(data: Dict[str, Any]) -> Dict[str, Any]:
    """The lines of the face over the picture, for the screen: ``parts`` — [name, how many points, whether it is closed], a
    row of a frame — x, y of every point in ten-thousandths of the width of the picture, 0 where no face was found."""
    return {"fps": data.get("fps"), "size": data.get("size"), "parts": data.get("dots") or [],
            "frames": [f.get("d") or 0 for f in data["frames"]]}


def _read_from() -> Dict[str, str]:
    """What the job that runs now reads, for whoever opens its track later: the job and the video as the project knows it."""
    companion, job = jobs.current_companion(), jobs.current_job()
    if companion is None or job is None:
        return {}
    given = (jobs.job_state(companion, job).get("inputs") or {}).get("video") or {}
    return {"job": job, **({"video": f"{given['asset']}@{given['sha']}"} if given.get("asset") else {})}


def _track(inputs: Dict[str, Path], params: TrackParams, out: Path) -> Dict[str, Path]:
    video = Path(inputs["video"])
    profile = _profile(inputs["profile"]) if "profile" in inputs else None
    jobs.report_progress(0.02, "Смотрю лицо на кадрах")
    measured = measure(video, params.max_side, 0.02, 0.9, "Смотрю лицо")
    raw = ft.Raw(measured)
    jobs.check_cancelled()
    jobs.report_progress(0.92, "Собираю дорожку")
    source = f"face_landmarker:{video.name}" + (" +profile" if profile else "")
    track = ft.make_track(raw, source, profile, params.neutral_sec)
    sound = media.sound_inside(video, out)
    if sound:
        track["sound"] = sound  # the bench plays it with the face: lips are judged by the ear
    track["of"] = _read_from()
    (out / "points.json").write_text(json.dumps(lines_of(measured), separators=(",", ":")), encoding="utf-8")
    name = video.stem + ".face.json"
    (out / name).write_text(json.dumps(track, separators=(",", ":")), encoding="utf-8")
    missing = [ft.SEEN_WORDS[k] for k, v in (profile or {}).get("seen", {}).items() if not v]
    report = {"video": video.name, "fps": track["fps"], "frames": track["n"], "seconds": round(track["n"] / track["fps"], 2),
              "face_found": track["face_found"], "profile": bool(profile),
              "profile_takes": (profile or {}).get("takes", []), "corrections_off": missing,
              "peaks": ft.peaks(track)}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    found = f"лицо на {round(track['face_found'] * 100)}% кадров"
    jobs.report_progress(1.0, f"Готово: {track['n']} кадров, {found}" + ("" if profile else ", без профиля лица"))
    return {"track": out / name, "report": out / "report.json", "points": out / "points.json"}


def take(payload: Dict[str, Any]) -> Dict[str, Any]:
    """A take played before the camera of the page -> a face track. The page measures every moment with the same reader
    (``ui/bench/facelive.mjs``) and sends the rows of ``face_worker.py``: ``frames`` at even moments, ``calm`` — a few of
    the calm face that looks into the camera. ``mirror``: the character does what the person saw in a mirror."""
    def rows(name: str, most: int) -> List[Dict[str, Any]]:
        got = payload.get(name)
        if not isinstance(got, list) or not 0 < len(got) <= most or not all(isinstance(f, dict) for f in got):
            raise ValueError(f"в записи с камеры нет кадров ({name})")
        return got
    fps, channels = payload.get("fps"), payload.get("channels")
    if type(fps) not in (int, float) or not 5 <= fps <= 120:
        raise ValueError("в записи с камеры неверная частота кадров")
    if not isinstance(channels, list) or not channels or any(c not in ft.IX for c in channels):
        raise ValueError("в записи с камеры незнакомые каналы лица")
    same = {"fps": fps, "channels": channels, "keys": ft.KEYS}
    frames, read = rows("frames", 120 * 600), payload.get("read")  # the moments the page has really read
    if read is not None and not (isinstance(read, list) and all(type(i) is int and 0 <= i < len(frames) for i in read)):
        raise ValueError("в записи с камеры неверные моменты чтения")
    try:
        raw, calm = ft.Raw({**same, "read": read, "frames": frames}), ft.Raw({**same, "frames": rows("calm", 600)})
        rest = ft.start_of(calm, calm.n / calm.fps)
        if rest is None:
            raise ValueError("спокойное лицо не снято")
        track = ft.make_track(raw, "camera", rest=rest, ahead=True)
        track["at"] = ft.places(frames, fps)
    except (TypeError, IndexError, KeyError) as exc:
        raise ValueError("запись с камеры не прочитана") from exc
    return ft.mirrored(track) if payload.get("mirror") is True else track


def _calibrate(inputs: Dict[str, Path], params: CalibrateParams, out: Path) -> Dict[str, Path]:
    takes = [Path(inputs[name]) for name in TAKES if name in inputs]
    raws = []
    for i, take in enumerate(takes):
        low, high = 0.02 + 0.9 * i / len(takes), 0.02 + 0.9 * (i + 1) / len(takes)
        raws.append(ft.Raw(measure(take, params.max_side, low, high, f"Дубль {i + 1} из {len(takes)}")))
        jobs.check_cancelled()
    profile = ft.calibrate(raws, [t.name for t in takes], params.neutral_sec)
    (out / "face-profile.json").write_text(json.dumps(profile, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    off = [ft.SEEN_WORDS[k] for k, v in profile["seen"].items() if not v]
    jobs.report_progress(1.0, "Готово: каналов усилено " + str(len(profile["gain"]))
                         + (". Не было в дублях: " + ", ".join(off) if off else ""))
    return {"profile": out / "face-profile.json"}


def _problem() -> Optional[str]:
    try:
        media._decoder()
        _runtime(_STATE)
    except ValueError as exc:
        return str(exc)
    return None


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None
    jobs.register(jobs.Operation(
        TRACK, "Дорожка лица из видео", ["video"], TrackParams, _track, ["track", "report", "points"],
        about="Смотрит на лицо в видео и пишет дорожку мимики: 52 канала ARKit по кадрам и поворот головы. "
              "Дубль начинается со спокойного лица. С профилем лица (калибровка) каналы растянуты под это "
              "лицо, и то, чего сеть не видит на нарисованном лице, берётся по точкам. Видео не изменяется.",
        labels={"video": "видео лица", "profile": "профиль лица (необязательно)", "track": "дорожка лица",
                "report": "отчёт: что двигалось сильнее всего", "points": "линии лица на кадрах ролика"},
        roles={"track": "face"}, derives=True, problem=_problem, optional=["profile"]))
    jobs.register(jobs.Operation(
        CALIBRATE, "Калибровка лица", ["take1"], CalibrateParams, _calibrate, ["profile"],
        about="По одному–четырём коротким дублям, где лицо проходит все крайности (брови, закрытые и широко "
              "открытые глаза; широко открытый рот, трубочка, улыбка, грусть, надутые щёки), запоминает, как "
              "двигается это лицо. Профиль потом выбирается для дорожек.",
        labels={"take1": "дубль 1", "take2": "дубль 2", "take3": "дубль 3", "take4": "дубль 4",
                "profile": "профиль лица"},
        derives=True, problem=_problem, optional=TAKES[1:]))
    return [TRACK, CALIBRATE]


configure(None)
