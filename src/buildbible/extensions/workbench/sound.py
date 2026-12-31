"""«Звуки и музыка»: a description → a few takes to listen to and keep in the project (V-116, V-08, V-09).

Stable Audio 3 runs offline in its own Python (``media_workbench/sound_worker.py``, started by the job, so a cancel
stops it); BuildBible imports neither the model's package nor torch. A Russian description is translated first by the
shared translator (LM Studio, then Argos), because the model understands English. The takes are new files
(``derives``): the owner listens to them in the operations panel and keeps the good ones in the project. A recording
given as ``sound`` keeps everything but the chosen seconds, which are made anew. «Another like this one» is not offered:
the small models lose the recording at any noise level (measured 2026-12-22, even at 5 %).

Setup: ``buildbible runtime set stable-audio python=<Python with stable-audio-3 and torch> hub=<Hugging Face hub cache>``.
It took the place of AudioGen on 2026-12-22, after the owner's decision in the game project (AudioGen's takes were
hum and crackle, 16 kHz mono).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...onboarding import jobs, services
from . import sound_drama, sound_edit
from .folders import GUIDES
from .media import _decoder

TOOL = "sound-fx"
GENERATE = "sound-fx-generate"
RUNTIME = "stable-audio"
MODELS = {"effect": "small-sfx", "music": "small-music"}
UI_DIR = Path(__file__).resolve().parents[1] / "sound_studio" / "ui"
WORKER = Path(__file__).resolve().parents[1] / "media_workbench" / "sound_worker.py"
READS = (".wav", ".mp3", ".ogg", ".oga", ".opus", ".flac")  # the model's program reads these; the rest goes through the decoder
TIMEOUT = 900.0  # loading the model takes up to a minute, two minutes of music a little more
SETUP_HINT = ("укажите среду командой: buildbible runtime set stable-audio python=<Python с пакетом stable-audio-3> "
              "hub=<папка кэша Hugging Face с весами>")
ABOUT = {"effect": "The text describes a sound effect for a game; write it as a short English description of the sound.",
         "music": "The text describes a piece of instrumental music; write it as a short English description: genre, instruments, mood, tempo."}
STAGES = {"loading": (0.1, "Загружаю модель звука"), "generating": (0.35, "Генерирую дубли"),
          "writing": (0.9, "Проверяю и записываю дубли"), "done": (0.97, "Дубли готовы")}

_STATE: Optional[Path] = None


class SoundParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    kind: Literal["effect", "music"] = Field(default="effect", title="Что нужно", json_schema_extra={
        "enum_titles": {"effect": "звуковой эффект", "music": "музыка без слов"}})
    prompt: str = Field(min_length=3, max_length=500, title="Что звучит",
                        description="например: «удар металлического ведра о деревянный пол»; по-русски переведётся само")
    duration: float = Field(default=3.0, ge=1.0, le=120.0, title="Длина, секунд", description="при переделке — длина записи")
    takes: int = Field(default=3, ge=1, le=3, title="Сколько дублей")
    part_from: float = Field(default=0.0, ge=0.0, title="Переделать с секунды", description="только если выбрана запись")
    part_to: float = Field(default=0.0, ge=0.0, title="…до секунды", description="только если выбрана запись; кусок не длиннее минуты")

    @model_validator(mode="after")
    def _part(self) -> "SoundParams":
        if (self.part_from or self.part_to) and self.part_to - self.part_from < 0.05:
            raise ValueError("Кусок для переделки: «до» должно быть больше «с»")
        if self.part_to - self.part_from > 60:
            raise ValueError("Кусок для переделки — не длиннее минуты")
        return self


def _weights(hub: Path, kind: str) -> Path:
    return hub / f"models--stabilityai--stable-audio-3-{MODELS[kind]}"


def _runtime(state_dir: Optional[Path], kind: str = "effect") -> Dict[str, Path]:
    raw = services.runtimes(state_dir).get(RUNTIME) if state_dir is not None else None
    if not isinstance(raw, dict) or not raw.get("python") or not raw.get("hub"):
        raise ValueError("Чтобы делать звуки по описанию, нужна модель звука: она бесплатная, но ставится отдельно. "
                         "Свою запись можно обработать и без неё. Поставить модель поможет агент: порядок есть в его памятке")
    python, hub = Path(str(raw["python"])), Path(str(raw["hub"]))
    if not python.is_absolute() or not python.is_file():
        raise ValueError(f"Программа модели звука не найдена на своём месте: {python}. Если её перенесли, {SETUP_HINT}")
    if not any((_weights(hub, kind) / "snapshots").glob("*/model.safetensors")):
        raise ValueError(f"На диске нет модели для {'музыки' if kind == 'music' else 'звуков'}: {_weights(hub, kind)}")
    return {"python": python, "hub": hub}


def _english(prompt: str, kind: str) -> str:
    from ..motion_studio import translator

    if not translator.has_cyrillic(prompt):
        return prompt.strip()
    try:
        return translator.translate_ru_en(prompt, _STATE, about=ABOUT[kind])
    except ValueError as exc:
        raise ValueError(f"Описание по-русски, а переводчик не ответил: {exc}. Напишите описание по-английски.") from None


def _remarks(takes: List[Dict[str, Any]]) -> List[str]:
    """What the program heard wrong in the takes, in the owner's words."""
    found = []
    for i, take in enumerate(takes, 1):
        if take.get("silent"):
            found.append(f"дубль {i} пустой")
        elif take.get("cut"):
            found.append(f"дубль {i} обрывается: звук не успел закончиться")
    return found


def _readable(sample: Path, out: Path) -> Path:
    """The recording in a form the model's program reads: a phone's .m4a or the sound of a video is decoded first."""
    if sample.suffix.lower() in READS:
        return sample
    plain = out / "recording.wav"
    result = jobs.run_program([*_decoder(), "-v", "error", "-nostdin", "-y", "-i", str(sample), "-vn", "-c:a", "pcm_s16le", str(plain)],
                              timeout=TIMEOUT)
    if result.code != 0 or not plain.is_file():
        raise ValueError(f"В файле {sample.name} нет звука, который можно прочитать")
    return plain


def _generate(inputs: Dict[str, Path], params: SoundParams, out: Path) -> Dict[str, Path]:
    runtime = _runtime(_STATE, params.kind)
    sample = inputs.get("sound")
    if params.part_to and sample is None:
        raise ValueError("Переделать кусок можно только у записи: выберите её")
    if sample is not None and not params.part_to:
        raise ValueError("Укажите, с какой по какую секунду переделать запись")
    jobs.report_progress(0.02, "Готовлю описание")
    english = _english(params.prompt, params.kind)
    jobs.check_cancelled()

    def seen(line: str) -> None:
        if line.startswith("PROGRESS "):
            stage = STAGES.get(line[9:].strip())
            if stage:
                jobs.report_progress(*stage)

    hub = str(runtime["hub"])
    env = {**os.environ, "HF_HUB_CACHE": hub, "HUGGINGFACE_HUB_CACHE": hub, "HF_HOME": str(runtime["hub"].parent),
           "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
    argv = [str(runtime["python"]), "-I", "-B", "-X", "utf8", str(WORKER), "--model", MODELS[params.kind], "--out", str(out),
            "--prompt", english, "--duration", f"{params.duration:g}", "--takes", str(params.takes)]
    if sample is not None:
        argv += ["--sample", str(_readable(sample, out)), "--part", str(params.part_from), str(params.part_to)]
    result = jobs.run_program(argv, env=env, timeout=TIMEOUT, on_line=seen)
    (out / "recording.wav").unlink(missing_ok=True)
    takes = {f"take{i}": out / f"take_{i}.wav" for i in range(1, params.takes + 1)}
    if result.code != 0 or not all(p.is_file() for p in takes.values()):
        lines = (result.output or "").splitlines()
        unfit = [line[7:] for line in lines if line.startswith("UNFIT: ")]
        if unfit:  # nothing broke: these seconds do not suit this recording
            raise ValueError(unfit[-1])
        said = [line[7:] for line in lines if line.startswith("ERROR: ")]
        tail = said[-1] if said else (result.errors or result.output or "").strip()[-300:]
        raise ValueError("Модель звука не справилась: " + (tail or f"код {result.code}"))
    measured = json.loads((out / "takes.json").read_text(encoding="utf-8"))
    (out / "takes.json").unlink()
    remarks = _remarks(measured)
    report = {"kind": params.kind, "prompt": params.prompt, "prompt_en": english, "takes": measured, "remarks": remarks,
              "sample": sample.name if sample else None,
              "part": [params.part_from, params.part_to] if params.part_to else None,
              "model": f"stabilityai/stable-audio-3-{MODELS[params.kind]}"}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    jobs.report_progress(1.0, f"Готово: {params.takes} дубл{'ь' if params.takes == 1 else 'я'} — «{english}»"
                         + (". " + "; ".join(remarks).capitalize() if remarks else ""))
    return {**takes, "report": out / "report.json"}


def _problem() -> Optional[str]:
    try:
        _runtime(_STATE)
    except ValueError as exc:
        return str(exc)
    return None


def action(name: str, _payload: Dict[str, Any], _state_dir: Optional[Path]) -> dict:
    if name == "drama_status":
        return sound_drama.status()
    raise ValueError(f"Неизвестное действие: {name}")


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir) if state_dir is not None else None
    jobs.register(jobs.Operation(
        id=GENERATE, title="Звук или музыка по описанию", inputs=[], optional=["sound"], params=SoundParams, run=_generate, gpu=True,
        input_roles={"sound": ("sound",)},
        input_formats={"sound": sound_edit.SOUND_FORMATS},
        outputs=["take1", "take2", "take3", "report"],
        about="Описание → до трёх дублей WAV (44,1 кГц, стерео) моделью на вашей видеокарте, без интернета. "
              "Русское описание переводится само. Если выбрать готовую запись (моно или стерео) и секунды, переделается "
              "только этот кусок, остальное останется как было, в тех же частоте и каналах. Дубли прослушиваются здесь же; удачный — «Оставить в проекте».",
        labels={"sound": "запись, в которой переделать кусок", "take1": "дубль 1", "take2": "дубль 2", "take3": "дубль 3",
                "report": "отчёт: описание, перевод, что заметила программа"},
        roles={"take1": "sound", "take2": "sound", "take3": "sound"}, ai=True, derives=True, problem=_problem))
    jobs.register(sound_edit.operation())
    jobs.register(sound_drama.operation())
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Звуки и музыка",
        about="Описание звука или мелодии → несколько дублей → прослушать, выбрать, оставить в проекте. "
              "Готовую запись — обрезать, почистить, поставить громкость, сменить формат.",
        operations=[GENERATE, sound_edit.EDIT, sound_drama.OPERATION], guide=GUIDES / "sound-fx.md", ui_dir=UI_DIR,
        ui_title="Звук", resource_formats=sound_edit.SOUND_FORMATS, action_fn=action))

    return [GENERATE, sound_edit.EDIT, sound_drama.OPERATION]
