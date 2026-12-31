"""«Обработка файла» of «Звуки и музыка» (V-168): one recording → the same recording cut, cleaned, evened and saved in the form needed.

Everything is done by the decoder of the workbench (ffmpeg), without neural networks. The recording itself is never
changed: the result is a new file (``derives``). The order is fixed, so the same request always gives the same file:
the part → silence at the edges → noise → tone and speed → loudness → fades → the form of the file.

Loudness is measured (EBU R128) and set by one gain for the whole recording: no compressor, the recording keeps its own
dynamics. The peak never goes over −1 dBTP; when that stops the gain earlier, the report says so.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...onboarding import jobs
from . import media

EDIT = "sound-edit"
SOUND_FORMATS = ("wav", "mp3", "ogg", "oga", "opus", "flac", "m4a")
TIMEOUT = 1800.0
CEILING = -1.0       # dBTP
EVEN = -16.0         # LUFS: what game and web players bring speech and effects to
JOINT = 0.005        # seconds: the edges of a cut are eased, or they click
QUIET = 45.0         # dB under the loudest moment is silence at the edges
NOISE = {"light": 10, "strong": 22}
CODECS = {"ogg": ["-c:a", "libvorbis", "-q:a", "6"], "mp3": ["-c:a", "libmp3lame", "-q:a", "2"], "flac": ["-c:a", "flac"]}


class EditParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    part: Literal["all", "keep", "remove"] = Field(default="all", title="Что взять", json_schema_extra={
        "enum_titles": {"all": "запись целиком", "keep": "только выбранный кусок", "remove": "всё, кроме выбранного куска"}})
    part_from: float = Field(default=0.0, ge=0.0, title="Кусок с секунды")
    part_to: float = Field(default=0.0, ge=0.0, title="…до секунды")
    silence: bool = Field(default=False, title="Убрать тишину в начале и в конце")
    noise: Literal["keep", "light", "strong"] = Field(default="keep", title="Шум и шипение", json_schema_extra={
        "enum_titles": {"keep": "не трогать", "light": "убрать слегка", "strong": "убрать сильно"}})
    hum: bool = Field(default=False, title="Убрать низкий гул", description="всё ниже 80 Гц")
    tone: float = Field(default=0.0, ge=-12.0, le=12.0, title="Выше или ниже, полутонов", description="длина не меняется")
    speed: float = Field(default=1.0, ge=0.5, le=2.0, title="Скорость", description="1 — как есть; высота звука не меняется")
    loudness: Literal["keep", "peak", "even"] = Field(default="keep", title="Громкость", json_schema_extra={
        "enum_titles": {"keep": "как есть", "peak": "поднять до предела", "even": "выровнять на слух (−16 LUFS)"}})
    gain: float = Field(default=0.0, ge=-30.0, le=30.0, title="Громче или тише, дБ", description="сверх выбранной громкости")
    fade_in: float = Field(default=0.0, ge=0.0, le=60.0, title="Нарастание, секунд")
    fade_out: float = Field(default=0.0, ge=0.0, le=60.0, title="Затухание, секунд")
    format: Literal["wav", "ogg", "mp3", "flac"] = Field(default="wav", title="Формат", json_schema_extra={
        "enum_titles": {"wav": "WAV", "ogg": "OGG", "mp3": "MP3", "flac": "FLAC"}})
    rate: Literal[0, 22050, 44100, 48000] = Field(default=0, title="Частота, Гц", json_schema_extra={
        "enum_titles": {"0": "как в записи", "22050": "22 050", "44100": "44 100", "48000": "48 000"}})
    channels: Literal["keep", "mono", "stereo"] = Field(default="keep", title="Каналы", json_schema_extra={
        "enum_titles": {"keep": "как в записи", "mono": "моно", "stereo": "стерео"}})

    @model_validator(mode="after")
    def _part(self) -> "EditParams":
        if self.part != "all" and self.part_to - self.part_from < 0.02:
            raise ValueError("Кусок: «до» должно быть больше «с»")
        return self


def _run(argv: List[str], what: str) -> jobs.ProgramResult:
    result = jobs.run_program([*media._decoder(), "-hide_banner", "-nostdin", "-y", *argv], timeout=TIMEOUT)
    if result.code != 0:
        raise ValueError(f"{what}: {media._why(result)}")
    return result


def _heard(file: Path) -> float:
    """Length by playing it through: a recording written on the go (a browser, a stream) does not tell it."""
    text = _run(["-i", str(file), "-map", "0:a:0", "-f", "null", "-"], "Не удалось узнать длину записи").errors or ""
    h, m, s = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", text)[-1]
    return int(h) * 3600 + int(m) * 60 + float(s)


def about(file: Path) -> Dict[str, Any]:
    """Seconds, rate, channels and depth of the first sound of a file."""
    prober = media._prober()
    if not prober:
        raise ValueError("Рядом с ffmpeg не найден ffprobe: он нужен, чтобы узнать длину и вид записи")
    result = jobs.run_program([*prober, "-v", "error", "-select_streams", "a:0", "-show_entries",
                               "stream=sample_rate,channels,bits_per_raw_sample,bits_per_sample,sample_fmt,duration:format=duration",
                               "-of", "json", str(file)], timeout=120)
    try:
        said = json.loads(result.output or "{}")
        stream = said["streams"][0]
        seconds = float(stream.get("duration") or (said.get("format") or {}).get("duration") or 0) or _heard(file)
        bits = max(int(stream.get("bits_per_raw_sample") or 0), int(stream.get("bits_per_sample") or 0))
        fmt = str(stream.get("sample_fmt") or "")
        return {"seconds": round(seconds, 3), "rate": int(stream["sample_rate"]), "channels": int(stream["channels"]),
                "deep": bits > 16 or (bits == 0 and fmt.startswith(("s32", "dbl")))}
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError(f"В файле {file.name} нет звука, который можно прочитать") from None


def loudness(file: Path) -> Dict[str, Optional[float]]:
    """How loud a recording is to the ear (LUFS) and its true peak (dBTP); None where there is nothing to measure."""
    text = _run(["-i", str(file), "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"], "Не удалось измерить громкость").errors or ""
    tail = text[text.rfind("Summary:"):]

    def number(pattern: str, silent: float) -> Optional[float]:
        found = re.search(pattern, tail)
        value = float(found.group(1)) if found and found.group(1) not in ("-inf", "inf", "nan") else None
        return value if value is not None and value > silent else None

    return {"lufs": number(r"I:\s*(-?[\d.]+|-inf|nan) LUFS", -69.9), "peak": number(r"Peak:\s*(-?[\d.]+|-inf|nan) dBFS", -100.0)}


def _shape(params: EditParams, seconds: float) -> str:
    """The filter that takes the part of the recording, its edges eased."""
    a, b = params.part_from, min(params.part_to, seconds)
    if params.part == "all":
        return "[0:a:0]anull[out]"
    if a >= seconds or b - a < 0.02:
        raise ValueError(f"В записи {seconds:.2f} с: поправьте границы куска")
    if params.part == "keep":
        return f"[0:a:0]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS,afade=t=in:d={JOINT},afade=t=out:st={max(0.0, b - a - JOINT):.6f}:d={JOINT}[out]"
    if a < 0.02 and b > seconds - 0.02:
        raise ValueError("Вырезать всю запись нельзя: выберите кусок поменьше")
    if a < 0.02:
        return f"[0:a:0]atrim=start={b:.6f},asetpts=PTS-STARTPTS,afade=t=in:d={JOINT}[out]"
    first = f"atrim=end={a:.6f},afade=t=out:st={max(0.0, a - JOINT):.6f}:d={JOINT}"
    if b > seconds - 0.02:
        return f"[0:a:0]{first}[out]"
    return (f"[0:a:0]asplit[x][y];[x]{first}[p];[y]atrim=start={b:.6f},asetpts=PTS-STARTPTS,afade=t=in:d={JOINT}[q];"
            "[p][q]concat=n=2:v=0:a=1[out]")


def _pace(speed: float) -> str:
    return f"atempo={speed:.6f}"


def _tone(semitones: float, rate: int) -> List[str]:
    """Higher or lower with the length kept: played faster at a higher rate, then slowed back."""
    ratio = 2 ** (semitones / 12)
    return [f"asetrate={round(rate * ratio)}", f"aresample={rate}", _pace(1 / ratio)]


def _said(semitones: float) -> str:
    n = abs(semitones)
    word = "полутона" if n % 1 or 1 < n < 5 else "полутон" if n == 1 else "полутонов"
    return f"{n:g} {word}".replace(".", ",")


def edit(inputs: Dict[str, Path], params: EditParams, out: Path) -> Dict[str, Path]:
    source = Path(inputs["sound"])
    work = out / "_work"
    work.mkdir()
    done: List[str] = []
    remarks: List[str] = []
    try:
        jobs.report_progress(0.05, "Читаю запись")
        was = {**about(source), **loudness(source)}
        rate = was["rate"]
        now = work / "a.wav"
        plain = ["-c:a", "pcm_f32le", "-rf64", "auto"]  # floats: nothing is lost or clipped between the steps
        _run(["-i", str(source), "-filter_complex", _shape(params, was["seconds"]), "-map", "[out]", *plain, str(now)], "Не удалось взять кусок записи")
        if params.part != "all":
            done.append("оставлен кусок" if params.part == "keep" else "кусок вырезан")
        jobs.check_cancelled()

        chain: List[str] = []
        if params.silence:
            peak = loudness(now)["peak"]
            if peak is None:
                raise ValueError("В этом куске тишина: нечего оставить")
            edge = f"silenceremove=start_periods=1:start_threshold={peak - QUIET:.2f}dB:start_silence=0.01:detection=peak"
            chain += [edge, "areverse", edge, "areverse"]
            done.append("тишина по краям убрана")
        if params.hum:
            chain.append("highpass=f=80")
            done.append("низкий гул убран")
        if params.noise != "keep":
            chain.append(f"afftdn=nr={NOISE[params.noise]}:nt=w:tn=1")
            done.append("шум убран " + ("слегка" if params.noise == "light" else "сильно"))
        if abs(params.tone) > 0.01:
            chain += _tone(params.tone, rate)
            done.append(f"{'выше' if params.tone > 0 else 'ниже'} на {_said(params.tone)}")
        if abs(params.speed - 1) > 0.001:
            chain.append(_pace(params.speed))
            done.append(f"скорость {params.speed:g}×".replace(".", ","))
        if chain:
            jobs.report_progress(0.3, "Чищу запись")
            after = work / "b.wav"
            _run(["-i", str(now), "-af", ",".join(chain), "-ar", str(rate), *plain, str(after)], "Не удалось обработать запись")
            now = after
            jobs.check_cancelled()
        seconds = about(now)["seconds"]
        if seconds < 0.01:
            raise ValueError("После обработки от записи ничего не осталось")

        jobs.report_progress(0.6, "Ставлю громкость")
        heard = loudness(now)
        last: List[str] = []
        if heard["peak"] is None:
            remarks.append("в записи тишина")
        else:
            gain = params.gain
            if params.loudness == "peak":
                gain += CEILING - heard["peak"]
            elif params.loudness == "even":
                if heard["lufs"] is None:  # shorter than the ear's measure needs
                    gain += CEILING - heard["peak"]
                    remarks.append("запись слишком короткая, чтобы мерить громкость на слух: поднята до предела")
                else:
                    gain += EVEN - heard["lufs"]
            room = CEILING - heard["peak"]
            if gain > room + 0.05 and (gain > 0 or params.loudness != "keep"):  # «как есть» and quieter is his own choice
                asked, gain = gain, max(room, 0.0) if params.loudness == "keep" else room
                remarks.append(f"вышло на {asked - gain:.1f} дБ тише, чем нужно: громче звук начал бы хрипеть".replace(".", ","))
            if abs(gain) > 0.05:
                last.append(f"volume={gain:.3f}dB")
                done.append(f"{'громче' if gain > 0 else 'тише'} на {abs(gain):.1f} дБ".replace(".", ","))
        rise, fall = params.fade_in, params.fade_out
        if rise + fall > seconds:  # both fit, in the same proportion
            rise, fall = rise * seconds / (rise + fall), fall * seconds / (rise + fall)
            remarks.append("нарастание и затухание укорочены до длины записи")
        if rise > 0.001:
            last.append(f"afade=t=in:d={rise:.4f}")
            done.append("нарастание")
        if fall > 0.001:
            last.append(f"afade=t=out:st={max(0.0, seconds - fall):.4f}:d={fall:.4f}")
            done.append("затухание")

        jobs.report_progress(0.8, "Записываю файл")
        target = out / f"sound.{params.format}"
        codec = CODECS.get(params.format) or ["-c:a", "pcm_s24le" if was["deep"] else "pcm_s16le"]
        count = {"mono": ["-ac", "1"], "stereo": ["-ac", "2"]}.get(params.channels, [])
        _run(["-i", str(now), *(["-af", ",".join(last)] if last else []), "-ar", str(params.rate or rate), *count, "-map_metadata", "-1", *codec, str(target)],
             "Не удалось записать файл")
        # the length of the sound itself: an MP3 counts the padding of its first and last frames too
        result = {**about(target), **loudness(target), "seconds": seconds}
        if params.format != "wav" or was["rate"] != result["rate"] or was["channels"] != result["channels"]:
            done.append(f"{params.format.upper()}, {result['rate']} Гц, {'моно' if result['channels'] == 1 else 'стерео' if result['channels'] == 2 else result['channels']}")
        report = out / "report.json"
        report.write_text(json.dumps({"source": source.name, "before": was, "after": result, "done": done, "remarks": remarks,
                                      "params": params.model_dump()}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        jobs.report_progress(1.0, "Готово: " + (", ".join(done) or "запись не изменилась") + (". " + "; ".join(remarks).capitalize() if remarks else ""))
        return {"sound": target, "report": report}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def problem() -> Optional[str]:
    try:
        media._decoder()
    except ValueError as exc:
        return str(exc)
    return None if media._prober() else "Рядом с ffmpeg не найден ffprobe: он нужен, чтобы узнать длину и вид записи"


def operation() -> jobs.Operation:
    return jobs.Operation(
        id=EDIT, title="Обработка записи", inputs=["sound"], params=EditParams, run=edit, outputs=["sound", "report"],
        input_roles={"sound": ("sound",)},
        input_formats={"sound": SOUND_FORMATS},
        about="Обрезать, вырезать кусок, убрать тишину, шум и гул, поставить громкость, нарастание и затухание, сменить высоту, "
              "скорость и формат. Без нейросетей. Исходная запись не меняется: получается новый файл.",
        labels={"sound": "запись", "report": "отчёт: что сделано, громкость до и после"}, roles={"sound": "sound"}, derives=True, problem=problem)
