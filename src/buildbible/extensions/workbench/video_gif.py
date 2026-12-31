"""«Видео и GIF»: a film or a GIF becomes a smaller MP4, a set of pictures, or a GIF.

Three operations over one source (a film, a GIF, an archive of pictures), each of the whole of it or of a stretch:
``video-compress`` (``video_compress.py``), ``film-frames`` — its pictures as PNG, with how long each stands, and ``gif-make`` —
an animation of all of them or of the chosen ones, with delays of their own. The page is ``video_gif/ui``.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple

from pydantic import Field

from ...onboarding import jobs
from ..media_workbench import frame_set as fs
from . import video_compress as vc
from .folders import GUIDES
from .media import DECODE_TIMEOUT, _decoded

TOOL, FRAMES, GIF = "video-gif", "film-frames", "gif-make"
TAKES = ("mp4", "webm", "m4v", "mov", "mkv", "avi", "ts", "flv", "ogv", "gif", "apng", "png", "zip")
UI_DIR = Path(__file__).resolve().parents[1] / "video_gif" / "ui"


class FrameParams(vc.Stretch):
    fps: float = Field(default=0, ge=0, le=60, title="Кадров в секунду (0 — каждый кадр)")


class GifParams(FrameParams):
    picks: List[Annotated[Tuple[int, int], Field(strict=False)]] = Field(default_factory=list, max_length=fs.MAX_FRAMES, title="Какие кадры и сколько каждый стоит",
                                         description="пары [номер кадра с нуля, миллисекунды]; пусто — все кадры отрезка")
    loop: int = Field(default=0, ge=-1, le=100, title="Повтор (0 — без конца, −1 — один раз)")
    colors: int = Field(default=256, ge=8, le=256, title="Цветов", description="Меньше цветов — меньше файл.")
    dither: Literal["smooth", "grain", "flat"] = Field(default="smooth", title="Переходы цвета")
    kind: Literal["gif", "png"] = Field(default="gif", title="Формат", description="png — анимированный PNG: все цвета и полупрозрачность, файл больше")


# ---- the source ----------------------------------------------------------------------------------------------------------

def _is_archive(path: Path) -> bool:
    return path.suffix.lower() == ".zip"


LONG, HEAVY = 900, 512 << 20  # the pictures of a longer or a heavier film are not counted one by one before the work


def _moving(path: Path) -> Dict[str, Any]:
    """What a GIF says of its pictures; empty: it is a film, or a GIF so long or large that it goes the way of one."""
    if path.suffix.lower() not in vc.LOOPED:
        return {}
    told = fs.gif_facts(path)
    if told["count"] == 1 and path.suffix.lower() == ".png":
        raise ValueError("Это обычная картинка, в ней один кадр. Нужен ролик, GIF или архив с кадрами.")
    return told if told["ms"] else {}


def about(path: Path) -> Dict[str, Any]:
    """What a source is like: ``kind`` (film, gif, pictures), its size, length and pictures; ``ms`` — how long each of them stands, of a
    film only when they come at uneven moments (``uneven``)."""
    weight = path.stat().st_size
    if _is_archive(path):
        rows, _loop = fs.archive_list(path)
        image = next(iter(fs.archive_pictures(path, [name for name, _ms in rows], 0)))
        return {"kind": "pictures", "bytes": weight, "width": image.size[0], "height": image.size[1], "count": len(rows),
                "seconds": sum(ms for _name, ms in rows) / 1000, "fps": 0, "codec": "", "sound": False, "ms": [ms for _name, ms in rows]}
    told = _moving(path)
    if told:
        seconds = sum(told["ms"]) / 1000
        return {"kind": "gif", "bytes": weight, "width": told["width"], "height": told["height"], "count": told["count"], "seconds": seconds,
                "fps": round(told["count"] / seconds, 2) if seconds else 0, "codec": path.suffix[1:].lower(), "sound": False, "ms": told["ms"]}
    film = vc.facts(path)
    begins, uneven = film.pop("begins"), not film.pop("even")
    out = {"kind": "film", "bytes": weight, "count": round(film["seconds"] * film["fps"]), **film, "uneven": uneven}
    if uneven and film["seconds"] <= LONG and weight <= HEAVY:
        starts = vc.moments(path, begins)
        rows = fs.between([0.0, *(at * 1000 for at in starts[1:])], max(film["seconds"], starts[-1]) * 1000)
        out.update(count=len(rows), fps=round(len(rows) / film["seconds"], 2), ms=[ms for _at, ms in rows])
    return out


def _as_they_are(source: Path, params: FrameParams, film: Dict[str, Any], folder: Path, high: float, wanted: Optional[List[Tuple[int, int]]]) -> List[fs.Frame]:
    """Every picture of a stretch of a film, at the moment it is shown: none is lost and none is doubled when they come at uneven moments.
    The first is the one that stands at the beginning of the stretch, also when it came before it."""
    vc.stretch(params, film)
    start, end = params.from_s, min(params.to_s or film["seconds"], film["seconds"]) or params.to_s
    near = vc.moments(source, film["begins"], start, end)
    first = max((at for at in near if at <= start + 1e-4), default=start)
    count = sum(first - 1e-4 <= at < end - 5e-4 for at in near)
    if wanted and any(not 0 <= n < count for n, _ms in wanted):
        raise ValueError(f"Такого кадра нет: в отрезке их {count}.")
    if not wanted:
        fs.refuse_many(count)
    need = sorted({n for n, _ms in wanted}) if wanted else list(range(count))
    seek = max(0.0, first - 0.002)  # a hair before it: the moment of a picture is not a round number
    raw = folder / "raw"
    raw.mkdir()
    pick = ["select='" + "+".join(f"eq(n,{n})" for n in need) + "'"] if wanted and len(need) < count else []
    size = [f for f in vc.pictures(params, film) if f.startswith("scale")]
    # the name of every picture is the moment it is shown, in hundred-thousandths of a second
    vc.checked([vc.binaries()[0], "-hide_banner", "-loglevel", "error", "-nostdin", "-n", *vc.LOCAL, *(["-ss", f"{seek:.4f}"] if seek else []), "-t", f"{end - seek - 5e-4:.4f}",
                "-i", str(source), "-map", "0:V:0", "-an", "-vf", ",".join([*pick, "settb=1/100000", *size]), "-fps_mode", "passthrough", "-enc_time_base", "1:100000",
                "-frames:v", str(max(1, len(need))), "-compression_level", "20", "-frame_pts", "1", "-progress", "pipe:1", "-nostats", str(raw / "%010d.png")],
               cwd=folder, timeout=DECODE_TIMEOUT, on_line=_decoded(max(0.01, end - seek), 0.05, high, "Достаю кадры"))
    files = sorted(raw.glob("*.png"))
    if not files:
        raise ValueError("Из ролика не вышло ни одного кадра.")
    shown = [max(0.0, seek + int(file.stem) / 1e5 - start) * 1000 for file in files]
    rows = fs.between(shown, (end - start) * 1000, start * 1000)
    out = []
    if wanted:
        place = {n: min(i, len(files) - 1) for i, n in enumerate(need)}
        order = [(place[n], max(10, round(ms / 10) * 10)) for n, ms in wanted]
    else:
        order = [(i, ms) for i, (_at, ms) in enumerate(rows)]
    for i, (which, ms) in enumerate(order):
        file = folder / f"{i + 1:04d}.png"
        shutil.copyfile(files[which], file) if wanted else files[which].rename(file)
        out.append(fs.Frame(file, rows[which][0], ms))
    shutil.rmtree(raw)
    return out


def _pictures(source: Path, params: FrameParams, folder: Path, high: float, wanted: Optional[List[Tuple[int, int]]] = None, often: float = 0) -> Tuple[List[fs.Frame], Optional[int]]:
    """The pictures of the asked stretch in ``folder`` and how the source repeats. ``wanted``: [(which of them, how long it stands)];
    ``often``: no more of them in a second than this."""
    say = lambda done, of: jobs.check_cancelled() or jobs.report_progress(0.05 + (high - 0.05) * done / max(1, of), f"Кадр {done} из {of}")

    def chosen(rows: List[Any]) -> List[Any]:
        if not wanted:
            fs.refuse_many(len(rows))
            return rows
        if any(not 0 <= n < len(rows) for n, _ms in wanted):
            raise ValueError(f"Такого кадра нет: в отрезке их {len(rows)}.")
        return [(*rows[n][:-1], max(10, round(ms / 10) * 10)) for n, ms in wanted]
    told = {} if _is_archive(source) else _moving(source)
    if _is_archive(source) or told:
        if _is_archive(source):
            listed, loop = fs.archive_list(source)
            names, delays = [name for name, _ms in listed], [ms for _name, ms in listed]
        else:
            delays, loop = told["ms"], told["loop"]
        rows = chosen(fs.taken(delays, params.from_s * 1000, params.to_s * 1000, min(params.fps, often) if often else params.fps))
        images = (fs.archive_pictures(source, [names[i] for i, _at, _ms in rows], params.height) if _is_archive(source)
                  else fs.gif_pictures(source, [i for i, _at, _ms in rows], params.height))
        return fs.write(images, [(at, ms) for _i, at, ms in rows], folder, lambda done: say(done, len(rows))), loop
    tools = vc.binaries()
    if not tools:
        raise ValueError(vc.problem())
    film = vc.facts(source)
    if not film["seconds"] or not film["fps"]:
        raise ValueError("Не понять, сколько длится ролик: сначала сожмите его в MP4.")
    fps = params.fps or film["fps"]
    if often and fps > often:
        fps = often
    elif not params.fps or fps >= film["fps"] - 0.01:
        return _as_they_are(source, params, film, folder, high, wanted), 0
    cut, length = vc.stretch(params, film)
    count = max(1, round(length * fps))
    fs.refuse_many(len(wanted) if wanted else count)
    rows = chosen([(i, at, ms) for i, (at, ms) in enumerate(fs.even(count, 1000 / fps, params.from_s * 1000))])
    need = sorted({n for n, _at, _ms in rows})
    size = [f for f in vc.pictures(params, film) if f.startswith("scale")]
    pick = [] if len(need) == count else ["select='" + "+".join(f"eq(n,{n})" for n in need) + "'"]
    raw = folder / "raw"
    raw.mkdir()
    vc.checked([tools[0], "-hide_banner", "-loglevel", "error", "-nostdin", "-n", *vc.LOCAL, *cut, "-i", str(source), "-map", "0:V:0", "-an",
                "-vf", ",".join([f"fps={fps:g}", *pick, *size]), "-fps_mode", "passthrough", "-frames:v", str(len(need)), "-compression_level", "20",
                "-progress", "pipe:1", "-nostats", str(raw / "%05d.png")], cwd=folder, timeout=DECODE_TIMEOUT, on_line=_decoded(length, 0.05, high, "Достаю кадры"))
    files = sorted(raw.glob("*.png"))
    if not files:
        raise ValueError("Из ролика не вышло ни одного кадра.")
    place = {n: min(i, len(files) - 1) for i, n in enumerate(need)}   # the last picture of a film may be missing: the one before stands for it
    out = []
    for i, (n, at, ms) in enumerate(rows if len(files) == len(need) or wanted else rows[:len(files)]):
        file = folder / f"{i + 1:04d}.png"
        shutil.copyfile(files[place[n]], file) if wanted else files[place[n]].rename(file)
        out.append(fs.Frame(file, at, ms))
    shutil.rmtree(raw)
    return out, 0


# ---- the operations --------------------------------------------------------------------------------------------------------

def _frames(inputs: Dict[str, Path], params: FrameParams, out: Path) -> Dict[str, Path]:
    source, folder = Path(inputs["video"]), out / "frames"
    folder.mkdir()
    jobs.report_progress(0.02, "Читаю ролик")
    frames, loop = _pictures(source, params, folder, 0.9)
    jobs.report_progress(0.92, "Собираю лист")
    rows = [{"file": f"frames/{f.file.name}", "t": round(f.start / 1000, 3), "duration_ms": f.ms} for f in frames]
    report = out / "frames.json"
    report.write_text(json.dumps({"source": source.name, "loop": loop, "count": len(rows), "frames": rows}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    made = {"sheet": fs.sheet(frames, out / "sheet.jpg"), "report": report}
    jobs.report_progress(1.0, f"Готово: кадров {len(rows)}")
    return made


def _gif(inputs: Dict[str, Path], params: GifParams, out: Path) -> Dict[str, Path]:
    source, work = Path(inputs["video"]), out / "_work"
    work.mkdir()
    try:
        jobs.report_progress(0.02, "Читаю ролик")
        frames, _own = _pictures(source, params, work, 0.6, [(n, ms) for n, ms in params.picks] or None, 0 if params.picks else fs.OFTEN)
        frames = fs.steady(frames)
        target, loop = out / f"{source.stem}.{params.kind}", None if params.loop < 0 else params.loop
        jobs.report_progress(0.65, "Собираю анимацию")
        tools = vc.binaries()
        if not tools:
            raise ValueError(vc.problem())
        for words in fs.png_words(frames, work, target, loop) if params.kind == "png" else fs.gif_words(frames, work, target, params.colors, params.dither, loop):
            vc.checked([tools[0], "-hide_banner", "-loglevel", "error", "-nostdin", "-n", *words], cwd=work, timeout=DECODE_TIMEOUT)
        if not target.is_file() or not target.stat().st_size:
            raise ValueError("Анимация не записалась.")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    jobs.report_progress(1.0, f"Готово: кадров {len(frames)}, {target.stat().st_size / 1024**2:.2f} МиБ")
    return {"gif": target}


# ---- the screen --------------------------------------------------------------------------------------------------------------

def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    from .folders import project_folders
    _product, companion = project_folders(state_dir, payload.get("project"))
    if name != "about":
        raise ValueError(f"Неизвестное действие: {name}")
    video = str(payload.get("video") or "")
    if video.startswith(jobs.CARD_INPUT):
        from ...onboarding import dossier_resources
        path, source = dossier_resources.input_file(companion, video)
        file = source["path"]
    elif video.startswith(jobs.PACKAGE_INPUT):
        from ...onboarding import packages
        path, _ = packages.input_file(companion, video)
        file = path.relative_to(companion).as_posix()
    elif video.startswith(jobs.JOB_INPUT):  # what another work has made, before it is kept
        path = jobs.job_output_file(companion, video)[0]
        file = path.relative_to(companion).as_posix()
    else:
        asset, _, sha = video.partition("@")
        state = jobs.asset_state(companion, asset)
        if sha and sha != state["sha"]:
            raise jobs.Conflict("Файл с тех пор изменился: выберите его заново.")
        video, file = f"{asset}@{state['sha']}", state["file"]
        path = companion / file
    return {"video": video, "file": file, "name": path.name, **about(path)}


def configure(state_dir: Optional[Path]) -> List[str]:
    jobs.register(jobs.Operation(
        FRAMES, "Разобрать на кадры", ["video"], FrameParams, _frames, ["sheet", "report"],
        input_roles={"video": ("video", "preview", "effect")},
        input_formats={"video": TAKES},
        about="Из ролика, GIF или архива картинок выходят кадры PNG по порядку, и сказано, сколько каждый стоит. Можно взять отрезок, реже кадры и меньший размер.",
        labels={"video": "ролик, GIF или архив картинок", "sheet": "лист с кадрами", "report": "список кадров с задержками"},
        derives=True, problem=vc.problem))
    jobs.register(jobs.Operation(
        GIF, "Собрать GIF", ["video"], GifParams, _gif, ["gif"],
        input_roles={"video": ("video", "preview", "effect")},
        input_formats={"video": TAKES},
        about="Анимация из отрезка ролика, из GIF или из архива картинок: из всех кадров или из выбранных, со своими задержками.",
        labels={"video": "ролик, GIF или архив картинок", "gif": "анимация"}, roles={"gif": "preview"},
        derives=True, problem=vc.problem))
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Видео и GIF", about="Сжать ролик, вырезать из него отрезок, разобрать на кадры или собрать GIF.",
        operations=[vc.OP, FRAMES, GIF], ui_dir=UI_DIR, ui_entry="index.html", ui_title="Видео и GIF", action_fn=action,
        guide=GUIDES / "video-gif.md", opens=("video",), opens_kept=True, resource_formats=TAKES,
        agent_actions={"about": jobs.AgentAction("Что за ролик: размер, длина, частота кадров, кодек, есть ли звук.", {"video": "файл в работе: имя@версия, или готовый выход задания: job:<задание>/<выход>@<версия>"},
                                                 view=lambda told, _payload: {k: v for k, v in told.items() if k != "ms"})}))
    return [FRAMES, GIF]
