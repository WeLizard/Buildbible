"""The review sheet of frames «до | после | эталон» as an operation of BuildBible (V-89).

The sheet itself is ``media_workbench/frames_sheet.py``. The gates of every workplace use this operation to
compare a take with an earlier one (``pipelines.compare_takes``); an agent or the owner can run it on any sets
of frames: a zip of pictures, a video or one picture. It makes new files and changes nothing (``derives``).
It runs in the Studio's own Python: the sheet needs Pillow and numpy, and the video frames need ffmpeg.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs, programs
from .media import DECODER

SHEET = "frames-sheet"
ORDER = (("before", "до"), ("after", "после"), ("reference", "эталон"))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class SheetParams(_Strict):
    title: str = Field(default="", max_length=200, title="Заголовок листа")
    cell: int = Field(default=600, ge=200, le=1600, title="Размер кадра на листе, px",
                      description="длинная сторона одного кадра; мельче 600 трудно разглядеть артефакт")
    sort: bool = Field(default=True, title="Виды по силе изменения", description="сильнее изменившиеся — выше")
    only_changed: bool = Field(default=False, title="Только изменившиеся виды")
    grid: bool = Field(default=True, title="Сетка координат кадра")
    zoom: bool = Field(default=True, title="Крупный план места изменения")
    split: str = Field(default="", pattern=r"^$|^[A-Za-z0-9]+,[A-Za-z0-9]+$", title="Делить один набор по хвосту имени",
                       description="напр. before,after — для кадров <вид>_before.png и <вид>_after.png в одном наборе")
    by_order: bool = Field(default=False, title="Сопоставлять кадры по порядку, а не по имени",
                           description="для видео разной длины и кадров с меткой времени в имени")
    video_frames: int = Field(default=8, ge=1, le=60, title="Кадров из видео")
    times: str = Field(default="", pattern=r"^$|^[0-9]+(\.[0-9]+)?(,[0-9]+(\.[0-9]+)?)*$",
                       title="Или секунды видео через запятую")
    ignore: List[str] = Field(default_factory=list, max_length=8, title="Не сравнивать прямоугольники",
                              description="x0,y0,x1,y1 в пикселях кадра — например часы интерфейса")


def _programs() -> Any:
    from ..media_workbench.frames_sheet import Programs

    found = programs.find(DECODER)
    if not found:
        return Programs(ffmpeg="ffmpeg", ffprobe=None)
    probe = Path(found).with_name(Path(found).name.lower().replace("ffmpeg", "ffprobe"))

    def run(argv: List[str]) -> str:
        result = jobs.run_program(argv, timeout=600)
        if result.code != 0:
            raise ValueError(f"{Path(argv[0]).stem}: {(result.errors or result.output or '').strip()[-300:]}")
        return result.output or ""

    return Programs(ffmpeg=found, ffprobe=str(probe) if probe.is_file() else None, run=run)


def _sheet(inputs: Dict[str, Path], params: SheetParams, out: Path) -> Dict[str, Path]:
    from ..media_workbench import frames_sheet as fs

    given = [(key, label) for key, label in ORDER if key in inputs]
    if params.split and len(given) != 1:
        raise ValueError("«Делить по хвосту имени» работает с одним набором")
    try:
        ignore = [fs.rectangle(r) for r in params.ignore]
    except ValueError:
        raise ValueError("Прямоугольник пишется четырьмя целыми через запятую: x0,y0,x1,y1") from None
    times = [float(t) for t in params.times.split(",")] if params.times else None
    work = out.parent / "scratch"  # inside the job folder: on the project's disk, gone when the sheet is made
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    try:
        jobs.report_progress(0.05, "Читаю наборы кадров")
        tools = _programs()
        sets = [fs.read_set(label, Path(inputs[key]), work, params.video_frames, times, tools)
                for key, label in given]
        if params.split:
            sets = fs.split_by_suffix(sets[0], params.split.split(","))
        jobs.report_progress(0.4, "Сравниваю и рисую лист")
        target = out / "sheet.jpg"
        report = fs.build(sets, out=target, title=params.title, cell=params.cell, grid=params.grid,
                          by_order=params.by_order, sort=params.sort, zoom=params.zoom,
                          only_changed=params.only_changed, ignore=ignore)
        Path(str(target) + ".json").unlink(missing_ok=True)  # the report goes out under its own name below
        pages = [Path(p) for p in report["pages"]]
        produced: Dict[str, Path] = {"sheet": target}
        if len(pages) > 1:
            with zipfile.ZipFile(out / "pages.zip", "w", zipfile.ZIP_STORED) as z:
                for p in pages:
                    z.write(p, p.name)
            for p in pages[1:]:
                p.unlink()
            produced["pages"] = out / "pages.zip"
        report["pages"] = [p.name for p in pages]
        for entry in report["views"]:  # the files were in a scratch folder: their names tell enough
            entry["files"] = {k: Path(v).name for k, v in entry.get("files", {}).items()}
        for s in report["sets"]:
            s["source"] = Path(s["source"]).name
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        produced["report"] = out / "report.json"
        warn = "; ".join(report["warnings"][:3])
        changed = max((e["change"] or 0 for e in report["views"]), default=0)
        jobs.report_progress(1.0, f"Готово: видов {len(report['views'])}, изменилось до {changed:.1%}"
                             + (f". Внимание: {warn}" if warn else ""))
        return produced
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _problem() -> Optional[str]:
    missing = [name for name, module in (("Pillow", "PIL"), ("numpy", "numpy"))
               if importlib.util.find_spec(module) is None]
    if missing:
        return "Для листа нужны библиотеки Python: " + ", ".join(missing)
    return None


def configure(state_dir: Optional[Path]) -> List[str]:
    jobs.register(jobs.Operation(
        id=SHEET, title="Лист «до | после | эталон»", inputs=["after"], params=SheetParams, run=_sheet,
        outputs=["sheet", "pages", "report"],
        about="Кадры «до | после | эталон» в один лист: строка — вид, рядом карта разницы (красным — что изменилось), "
              "сетка координат исходного кадра, крупный план места наибольшего изменения. Проверяет, что пары сняты "
              "одной камерой: размер, сдвиг кадра, доля изменившихся пикселей; несопоставимые помечены. Набор — zip с "
              "картинками (кадры одного вида называются одинаково), видео или одна картинка. Ворота рабочих мест "
              "сравнивают им дубль с прошлым.",
        labels={"before": "до (zip, видео или картинка)", "after": "после", "reference": "эталон (необязательно)",
                "sheet": "лист", "pages": "все листы (zip)", "report": "отчёт: виды, разница, предупреждения"},
        optional=["before", "reference"], derives=True, problem=_problem))
    return [SHEET]
