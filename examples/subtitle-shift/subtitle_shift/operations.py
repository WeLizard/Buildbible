"""Чем инструмент подключён к BuildBible: операция (работа в фоне), экран, действия для экрана и агента, памятка.

Модуль назван в pyproject.toml. BuildBible импортирует его и зовёт ``configure`` при запуске и по кнопке «Обновить список»."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from buildbible.extensions.workbench.folders import project_folders
from buildbible.onboarding import jobs, viewer_files

from . import srt

TOOL = "subtitle-shift"  # одно имя на весь компьютер: латиница, цифры и дефис
HERE = Path(__file__).resolve().parent
MOST_BYTES = 5_000_000


class ShiftParams(BaseModel):
    """Настройки операции. По ним Студия рисует форму, а агент получает описание полей."""
    model_config = ConfigDict(extra="forbid")
    shift_s: float = Field(default=0, ge=-36000, le=36000, title="Сдвинуть на, секунд",
                           description="Плюс — реплики позже, минус — раньше")
    from_s: float = Field(default=0, ge=0, le=36000, title="Начиная с, секунд",
                          description="Реплики до этого момента остаются на месте")


def _read(path: Path) -> Tuple[List[srt.Cue], str]:
    """Реплики и предупреждение о буквах, если оно есть."""
    if path.stat().st_size > MOST_BYTES:
        raise ValueError("Файл субтитров больше 5 МБ: похоже, это не субтитры.")
    raw = path.read_bytes()
    return srt.parse(raw), srt.decode(raw)[1]


def _shifted(cues: List[srt.Cue], params: ShiftParams) -> List[srt.Cue]:
    return srt.shift(cues, round(params.shift_s * 1000), round(params.from_s * 1000))


def run(inputs: Dict[str, Path], params: ShiftParams, out: Path) -> Dict[str, Path]:
    """Работа. ``inputs`` — копии файлов, писать можно только в ``out``. Проект человека она не видит и не меняет."""
    source = inputs["subtitles"]
    jobs.report_progress(0.1, "Читаю субтитры")
    before, letters = _read(source)
    after = _shifted(before, params)
    if not after:
        raise ValueError("После такого сдвига не осталось ни одной реплики.")
    made = out / f"{source.stem}.srt"
    made.write_text(srt.write(after), encoding="utf-8", newline="\n")
    report = out / "report.json"
    report.write_text(json.dumps({"count": len(after), "gone": len(before) - len(after), "letters": letters,
                                  "notes": [{"at": srt.clock(c.start), "note": n} for c, n in zip(after, srt.notes(after)) if n]},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
    jobs.report_progress(1.0, f"Готово: реплик {len(after)}")
    return {"subtitles": made, "report": report}


# ---- короткие вопросы экрана: ответ сразу, без задания ---------------------------------------------------------------

def _files(product: Path) -> Dict[str, Any]:
    found = viewer_files.find_files(product, (), limit=200, seconds=5, more=(".srt",))
    return {"files": [f["path"] for f in found["files"]]}


def _look(companion: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Что станет с репликами, пока файл ещё не сделан."""
    asset, _, sha = str(payload.get("subtitles") or "").partition("@")
    state = jobs.asset_state(companion, asset)
    if sha != state["sha"]:
        raise jobs.Conflict("Файл с тех пор изменился: выберите его заново.")
    params = ShiftParams(**{k: payload[k] for k in ("shift_s", "from_s") if k in payload})
    before, letters = _read(companion / state["file"])
    after = _shifted(before, params)
    return {"name": Path(state["file"]).name, "count": len(after), "gone": len(before) - len(after), "letters": letters,
            "cues": [{"start": srt.clock(c.start), "end": srt.clock(c.end), "text": c.text, "note": n}
                     for c, n in zip(after, srt.notes(after))]}


def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    product, companion = project_folders(state_dir, payload.get("project"))
    if name == "files":
        return _files(product)
    if name == "look":
        return _look(companion, payload)
    raise ValueError(f"Неизвестное действие: {name}")


def _for_agent(told: Dict[str, Any], _payload: Dict[str, Any]) -> Dict[str, Any]:
    """Агенту хватает замечаний: весь текст реплик занял бы его память впустую."""
    return {"count": told["count"], "gone": told["gone"], "letters": told["letters"], "notes": [f"{c['start']} {c['note']}" for c in told["cues"] if c["note"]][:50]}


def configure(_state_dir: Optional[Path] = None) -> None:
    jobs.register(jobs.Operation(
        id=TOOL, title="Сдвинуть субтитры", inputs=["subtitles"], params=ShiftParams, run=run, outputs=["subtitles", "report"],
        about="Все реплики или реплики с выбранного момента показываются раньше или позже. Получается новый файл SRT, прежний не меняется.",
        labels={"subtitles": "субтитры SRT", "report": "замечания к репликам"}, input_formats={"subtitles": ("srt",)}, derives=True))
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Сдвиг субтитров", about="Субтитры отстают от речи или спешат: сдвинуть их и увидеть, где реплики мешают друг другу.",
        operations=[TOOL], group="media", icon="words",
        ui_dir=HERE / "ui", ui_title="Субтитры", action_fn=action, guide=HERE / "guide.md",
        agent_actions={"look": jobs.AgentAction(
            "Сколько реплик останется после сдвига и какие из них плохо читаются. Файл не создаётся.",
            {"subtitles": "файл в работе: имя@версия (list_assets)", "shift_s": "на сколько секунд сдвинуть", "from_s": "с какой секунды"},
            view=_for_agent)}))
