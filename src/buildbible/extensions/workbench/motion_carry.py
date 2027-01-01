"""«Перенести движение и проверить»: a movement put on a character, looked over and written into a clip without a window.

The work itself is the code of the screen (``motion_studio/ui/bench/take.mjs``), started in Node by ``take_cli.mjs``: an
agent gets the same clip and the same findings the owner would see on the bench. The sheet with the video beside the
figure is drawn here (``take_sheet.py``) in the Studio's own Python.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

from ...core.exceptions import InvalidPathOrIdentifierError
from ...onboarding import jobs, programs
from ...storage.safe_io import safe_resolve_path
from ..motion_studio import checks
from . import character_rules, face
from .media import DECODER

CARRY = "motion-carry"
TIMEOUT = 1200
REEL = 432  # points: how high the film is
_NODE_AGE: Dict[str, int] = {}


class CarryParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    clip: str = Field(default="", max_length=200, title="Клип в файле движения", description="пусто — первый")
    name: str = Field(default="", max_length=120, title="Как назвать готовый клип")
    stance: bool = Field(default=True, title="Выпрямить осанку",
                         description="снятое движение часто приседает и сутулится все кадры подряд; настоящие приседы остаются")
    hold_feet: bool = Field(default=True, title="Удержать стопы",
                            description="скользящие и ушедшие в пол стопы встают на место; закрепления, которые уводят движение от ролика, снимаются")
    step_feet: bool = Field(default=False, title="Переступать, а не скользить",
                            description="стопа, которая скользит, потому что правда меняет место, поднимается и делает шаг; если едут обе, они "
                                        "переступают по очереди. Включай, когда скольжение осталось в замечаниях после удержания")
    settle_weight: bool = Field(default=False, title="Выровнять вес и наклон",
                                description="вес возвращается над стопы, таз и корпус встают ровно там, где наклон ничем не оправдан, "
                                            "прыжки ложатся на дугу, зависшая фигура опускается на пол; "
                                            "включай, когда об этом сказали замечания, и не включай там, где персонаж падает по сюжету")
    video_start_s: Optional[float] = Field(default=None, ge=0.0, le=36000.0, title="С какой секунды ролика начинается движение",
                                           description="захват помнит это сам; нужно только для клипов из других мест")
    frames: int = Field(default=8, ge=2, le=16, title="Моментов на листе")
    closeup: Literal["", "hands", "feet", "face"] = Field(default="", title="Крупный план на листе",
                                                  description="кисти и стопы — спереди и с внешней стороны вместо фигуры целиком, лицо — прямо и вполоборота",
                                                  json_schema_extra={"enum_titles": {"": "нет, фигура целиком", "hands": "кисти", "feet": "стопы", "face": "лицо"}})
    face_at_s: float = Field(default=0.0, ge=0.0, le=36000.0, title="С какой секунды движения начинается лицо", description="со входом face")
    other_parts: str = Field(default="", max_length=200, title="Какие части тела взять из другого движения",
                             description="через запятую, со входом other: legL, legR, armL, armR, torso, head, fingersL, fingersR, toesL, "
                                         "toesR, root (таз). Если оба клипа повторяются, шаг подгоняется под этот")
    other_clip: str = Field(default="", max_length=200, title="Клип в файле другого движения", description="пусто — первый")
    prop_hand: Literal["right", "left", "both", "both_left"] = Field(default="right", title="В какой руке предмет",
                                                                     description="со входом prop. Пальцы смыкаются на рукояти, вторая рука держится за неё все кадры",
                                                                     json_schema_extra={"enum_titles": {"right": "в правой", "left": "в левой", "both": "в обеих, правая ближе к голове предмета",
                                                                                                        "both_left": "в обеих, левая ближе к голове предмета"}})
    prop_length_cm: float = Field(default=0.0, ge=0.0, le=1000.0, title="Длина предмета, см", description="0 — как в файле, если такая рукоять ложится в руку; иначе размер подгоняется под руку. Какой вышел — в report.prop")
    prop_slide_cm: float = Field(default=0.0, ge=-300.0, le=300.0, title="Сдвинуть предмет в руке, см", description="вдоль рукояти: больше нуля — рука ближе к концу рукояти, меньше — ближе к голове предмета")
    prop_turn_deg: float = Field(default=0.0, ge=-360.0, le=360.0, title="Повернуть предмет вокруг рукояти, °", description="180 — бьёт другой стороной, 90 — ребром")
    prop_tilt_deg: float = Field(default=0.0, ge=-90.0, le=90.0, title="Наклонить предмет в руке, °", description="больше нуля — головой к пальцам, меньше — к запястью; одинаково для правой и левой")
    target_length_cm: float = Field(default=0.0, ge=0.0, le=5000.0, title="Размер цели, см", description="со входом target: самая длинная её сторона; 0 — как в файле")
    target_ahead_cm: Optional[float] = Field(default=None, ge=-5000.0, le=5000.0, title="Цель впереди персонажа, см", description="от места, где персонаж стоит вначале. Пусто — цель встаёт туда, куда приходит удар")
    target_aside_cm: Optional[float] = Field(default=None, ge=-5000.0, le=5000.0, title="Цель левее персонажа, см", description="меньше нуля — правее")
    target_turn_deg: float = Field(default=180.0, ge=-360.0, le=360.0, title="Куда смотрит цель, °", description="180 — на персонажа, 0 — туда же, куда он")
    film: bool = Field(default=True, title="Снять видео", description="персонаж спереди и сбоку рядом с роликом, весь клип")
    edits: Optional[Dict[str, Any]] = Field(default=None, title="Правки поверх движения", description="то же, что файл сборки: layers, range, "
                                            "tempo, seam, autos, speed (скорость шага, м/с), hands (кисть: как другая, держит хват, прижата к телу); вместе со входом assembly слои добавляются к её слоям, остальное заменяет её")


def progress_line(line: str, start: float = 0.0, share: float = 1.0) -> None:
    """``[progress] 0.4 what is being done`` of a helper program becomes the progress of the job; a program that does
    only a part of it moves the bar inside its ``share``."""
    if not line.startswith("[progress] "):
        return
    done, _, text = line[11:].strip().partition(" ")
    try:
        jobs.report_progress(start + share * float(done), text or "Выполнение...")
    except ValueError:
        return


def complaint(result: jobs.ProgramResult) -> str:
    """What a helper program said went wrong: its last ``ERROR:`` line, else its last line."""
    lines = [line.strip() for line in f"{result.errors or ''}\n{result.output or ''}".splitlines() if line.strip()]
    said = [line[7:].strip() for line in lines if line.startswith("ERROR: ") and line[7:].strip()]
    lines = [line for line in lines if not line.startswith("[progress] ")]
    return ((said or lines or [f"код завершения {result.code}"])[-1])[:400]


def _node_age(node: str) -> int:
    """The major version of Node; asked until it answers once."""
    if node not in _NODE_AGE:
        try:
            told = (jobs.run_program([node, "--version"], timeout=20).output or "").strip()
            _NODE_AGE[node] = int(told.lstrip("v").split(".")[0])
        except (OSError, ValueError, TimeoutError):
            return 0
    return _NODE_AGE[node]


def problem() -> Optional[str]:
    missing = [name for name, module in (("Pillow", "PIL"), ("numpy", "numpy")) if importlib.util.find_spec(module) is None]
    if missing:
        return f"Для листа кадров в Python Студии нужны {' и '.join(missing)}: поставьте набор «workbench»"
    return node_problem()


def node_problem() -> Optional[str]:
    """Why the code of the screen cannot be run without the screen."""
    node = programs.find(checks.NODE)
    if not node:
        return "Не найден Node.js: это делает тот же код, что и экран, ему нужен Node"
    age = _node_age(node)
    return None if age >= checks.OLDEST_NODE else f"Нужен Node.js {checks.OLDEST_NODE} или новее, найден {age or 'неизвестной версии'}"


FILM_TAIL = 0.15  # the movement and the video rarely end on the same frame: up to so much later is still its last one


def _film(video: Path, times: List[float], work: Path) -> List[Optional[Path]]:
    """The frames of the video at these moments; None where the video has already ended."""
    decoder = programs.find(DECODER)
    if not decoder:
        return []
    frames: List[Optional[Path]] = []
    for number, time in enumerate(times):
        frame = work / f"film{number:02}.png"
        # a little earlier than the moment itself: a frame is shown from its own time on; past the last one ffmpeg gives
        # nothing, so it is asked for the end of the video a little before
        for back in (0.01, FILM_TAIL):
            jobs.run_program([decoder, "-v", "error", "-y", "-ss", f"{max(0.0, time - back):.4f}", "-i", str(video), "-frames:v", "1",
                              "-vf", "scale=-2:'min(720,ih)'", str(frame)], timeout=120)
            if frame.is_file():
                break
        frames.append(frame if frame.is_file() else None)
    return frames


def _play(video: Path, times: List[float], fps: float, tall: int, work: Path) -> List[Path]:
    """The stretch of the video these moments lie in, every frame of it as a small picture."""
    decoder, start = programs.find(DECODER), max(0.0, min(times))
    if not decoder:
        return []
    jobs.run_program([decoder, "-v", "error", "-y", "-ss", f"{start:.4f}", "-t", f"{max(times) - start + 1:.4f}", "-i", str(video), "-an",
                      "-vf", f"fps={fps:g},scale=-2:{tall}", "-q:v", "3", str(work / "play%05d.jpg")], timeout=TIMEOUT)
    return sorted(work.glob("play*.jpg"))


def _reel(work: Path, target: Path, told: Dict[str, Any], paint: Any, video: Optional[Path]) -> Dict[str, Any]:
    """The film: the video beside the figure, frame by frame. Returns what the report tells of it: ``columns`` when it is there, else the
    ``note`` says why not. A film that did not come out takes nothing from the clip, that is made already."""
    from PIL import Image

    from ..motion_studio import take_sheet

    encoder = programs.find(DECODER)
    if not encoder:
        return {"note": "видео не собрано: не найден ffmpeg"}
    if told.get("failed"):
        return {"note": f"видео не собрано: {told['failed']}"}
    times, fps, tall = [s["film_s"] for s in told["shots"]], float(told["fps"]), int(told["tall"])
    play, start, wide = [], max(0.0, min(times)), 0
    try:
        play = _play(video, times, fps, tall, work) if video else []
        if play:
            with Image.open(play[0]) as first:
                wide = first.width
    except (TimeoutError, OSError):
        play = []

    def frame_of(_: int, second: float) -> Optional[Path]:
        number = round((second - start) * fps)
        return play[number] if 0 <= number < len(play) else None  # past its end the last frame stays

    begun, over, done = threading.Event(), threading.Event(), threading.Event()

    def feed(stdin: Any, _: Any) -> None:
        begun.set()
        pages = take_sheet.film(work, told, paint, frame_of, (wide, tall))
        try:
            for n, page in enumerate(pages):
                if over.is_set():
                    break
                try:
                    stdin.write(page)
                except OSError:
                    break  # the program has stopped taking them: it says itself why
                if n % 10 == 0:
                    jobs.report_progress(0.94 + 0.05 * n / len(times), "Собираю видео")
        finally:
            pages.close()
            done.set()

    try:
        made = jobs.run_program([encoder, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{wide + int(told['wide']) * 2}x{tall}", "-r", f"{fps:g}", "-i", "-",
                                 "-c:v", "libx264", "-threads", "4", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target)], timeout=TIMEOUT, interact=feed)
        why = "" if made.code == 0 and target.is_file() else complaint(made)
    except (ValueError, TimeoutError, OSError) as exc:
        why = str(exc.__cause__ or exc) or type(exc).__name__
    finally:  # cancelled or out of time, the one who feeds it may still be in the middle of a page: the work folder is not taken from under it
        over.set()
        if begun.is_set():
            done.wait(20)
    if why:
        target.unlink(missing_ok=True)
        return {"note": f"видео не собрано: {why}"}
    lone = "; кадров ролика рядом нет: он не прочитался или в этом месте уже кончился" if video and not play else ""
    return {"columns": [*(["ролик"] if wide else []), "спереди", "сбоку"], "fps": fps, "note": told.get("note", "номер в углу — кадр движения, как в замечаниях") + "; отметки на полу через 25 см" + lone}


def take(work: Path, request: Dict[str, Any], on_line: Callable[[str], None] = progress_line, script: Path = checks.SCRIPT, timeout: int = TIMEOUT) -> None:
    """A command of the code of the screen (``take_cli.mjs`` unless another is named) with this request. Raises with its own words."""
    path = work / "request.json"
    path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
    result = jobs.run_program([programs.find(checks.NODE) or "node", str(script), str(path)], timeout=timeout, on_line=on_line)
    if result.code != 0:
        raise ValueError(complaint(result))


def hand_over(work: Path, out: Path, body: Path, video: Optional[Path] = None, things: Sequence[Path] = ()) -> Dict[str, Any]:
    """The clip, the report, the sheet and the film out of the work folder into the results, as much of it as there is. ``things``: the models drawn
    with the figure. Returns the report."""
    from ..motion_studio import take_sheet

    report = json.loads((work / "report.json").read_text(encoding="utf-8"))
    jobs.check_cancelled()
    jobs.report_progress(0.92, "Собираю лист кадров")
    pictures, told = report.pop("pictures", None), report.pop("reel", None)
    if pictures:
        shots, paint = pictures["shots"], take_sheet.Paint(pictures["materials"], [(model, character_rules.homes(model)) for model in (body, *things)])
        film = _film(video, [s["film_s"] for s in shots], work) if video else []
        columns = take_sheet.draw(work, film, paint, out / "sheet.png")
        report["sheet"] = _legend(shots, film, bool(video), columns)
        if told:
            report["video"] = _reel(work, out / "clip.mp4", told, paint, video)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if (work / "clip.glb").is_file():
        shutil.move(str(work / "clip.glb"), str(out / "clip.glb"))
    return report


def clips_of(*saved: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """The files the parts of the body and the pieces of these assemblies take their movement from, and the face its track, by the name the
    screen keeps: ``companion:assets/…``. They are read from the project whose job this is, and only from inside it."""
    companion = jobs.current_companion()
    homes = {"figures": checks.SCRIPT.parent / "ui" / "figures", "companion": companion, "product": jobs.product_of(companion) if companion else None}
    found: Dict[str, str] = {}
    faces = [one["face"] for one in saved if one and isinstance(one.get("face"), dict) and not (one["face"].get("src") or {}).get("inside")]
    blend_refs = []
    for one in saved:
        if not one or "blends" not in one:
            continue
        if not isinstance(one["blends"], list):
            raise ValueError("в blends нужен список движений")
        for blend in one["blends"]:
            ref = blend.get("file") if isinstance(blend, dict) else None
            if not isinstance(ref, dict) or not isinstance(ref.get("root"), str) or not isinstance(ref.get("path"), str):
                raise ValueError("в смешивании движений не указан файл донора")
            blend_refs.append({"src": ref})
    for strip in [*(s for one in saved if one for s in one.get("strips") or []), *faces, *blend_refs]:
        source = strip.get("src") if isinstance(strip, dict) else None
        if not isinstance(source, dict) or not isinstance(source.get("path"), str):
            raise ValueError("в сборке у части тела из другого клипа не сказано, из какого файла она взята")
        if strip.get("on") is False:
            continue
        home, name = homes.get(source.get("root")), source["path"]
        if home is None:
            raise ValueError(f"в сборке движение взято из файла «{name}», которого нет в проекте: положите его в проект и соберите заново на экране")
        try:
            path = safe_resolve_path(home, name)
        except InvalidPathOrIdentifierError:
            raise ValueError(f"в сборке движение взято из файла «{name}» за пределами проекта") from None
        if not path.is_file():
            raise ValueError(f"в сборке движение взято из файла «{name}», а его больше нет")
        found[f"{source['root']}:{name}"] = str(path)
    return found


def _saved(path: Path) -> Dict[str, Any]:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        saved = None
    if not isinstance(saved, dict):
        raise ValueError(f"{path.name} — не сборка: нужен файл .bench.json, который сохраняет экран")
    return saved


def _run(inputs: Dict[str, Path], params: CarryParams, out: Path, state: Optional[Path]) -> Dict[str, Path]:
    found = problem()
    if found:
        raise ValueError(found)
    character, parts = inputs.get("character"), [p.strip() for p in params.other_parts.split(",") if p.strip()]
    if bool(parts) != ("other" in inputs):
        raise ValueError("Вход other и параметр other_parts нужны вместе: откуда брать движение и для каких частей тела")
    if "target" in inputs and "prop" not in inputs:
        raise ValueError("Вход target нужен вместе со входом prop: по цели бьют предметом")
    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    try:
        request = {
            "motion": str(inputs["motion"]), "character": str(character) if character else None,
            "assembly": str(inputs["assembly"]) if "assembly" in inputs else None,
            "physics": str(inputs["physics"]) if "physics" in inputs else None, "edits": params.edits,
            "track": {"path": str(inputs["face"]), "at": params.face_at_s} if "face" in inputs else None,
            "face": face.face_of_character(state, Path(character)) if character else None,
            "rules": character_rules.rules_of(state, Path(character or inputs["motion"])),
            "clip": params.clip, "title": params.name.strip(), "stance": params.stance, "feet": params.hold_feet, "steps": params.step_feet, "weight": params.settle_weight,
            "of_video": "video" in inputs, "video_start": params.video_start_s,
            "other": str(inputs["other"]) if parts else None, "otherParts": parts, "otherClip": params.other_clip,
            "moments": params.frames, "row": 420 if params.closeup else 300, "closeup": params.closeup, "out": str(work), "reel": REEL if params.film else 0, "reel_until": 0.75 * TIMEOUT,
            "prop": {"path": str(inputs["prop"]), "hand": params.prop_hand, "long": params.prop_length_cm / 100, "slide": params.prop_slide_cm / 100,
                     "turn": params.prop_turn_deg, "tilt": params.prop_tilt_deg} if "prop" in inputs else None,
            "target": {"path": str(inputs["target"]), "long": params.target_length_cm / 100, "turn": params.target_turn_deg,
                       **{k: None if v is None else v / 100 for k, v in (("ahead", params.target_ahead_cm), ("aside", params.target_aside_cm))}} if "target" in inputs else None,
        }
        try:
            request["files"] = clips_of(_saved(Path(inputs["assembly"])) if "assembly" in inputs else None, params.edits)
            take(work, request)
        except ValueError as exc:
            raise ValueError(f"Движение не перенесено: {exc}") from None
        report = hand_over(work, out, Path(character or inputs["motion"]), Path(inputs["video"]) if "video" in inputs else None, [Path(inputs[k]) for k in ("prop", "target") if k in inputs])
        jobs.report_progress(1.0, said(report))
        return {"clip_glb": out / "clip.glb", "report": out / "report.json", "sheet": out / "sheet.png", **({"film": out / "clip.mp4"} if (out / "clip.mp4").is_file() else {})}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _legend(shots: List[Dict[str, Any]], film: List[Optional[Path]], given: bool, columns: List[str]) -> Dict[str, Any]:
    seen, gone = any(film), [s["frame"] for s, f in zip(shots, film) if f is None]
    note = ("кадры ролика не прочитаны: проверь video_start_s и файл ролика" if given and not seen else
            f"ролик короче движения: для кадров {', '.join(map(str, gone))} в нём ничего нет" if gone else "")
    return {"frames": [s["frame"] for s in shots], "columns": columns, **({"note": note} if note else {})}


def said(report: Dict[str, Any]) -> str:
    """The outcome in one line: it is what the list of jobs and an agent see first."""
    like, held = report.get("like_video"), len(report["done"]["feet_held"])
    return "; ".join(filter(None, [
        f"Готово: замечаний {len(report['findings'])}",
        f"совпадение с роликом {int(like * 100)} %" if like is not None else "",
        f"стопы удержаны на отрезках: {held}" if held else "", _struck(report.get("target")),
        report["video"]["note"] if "columns" not in report.get("video", {"columns": []}) else ""]))


def _struck(target: Optional[Dict[str, Any]]) -> str:
    """How the thing met its target, in words. Nothing when it did not: a finding says how near it came."""
    touches = (target or {}).get("touches") or []
    return "предмет касается цели: " + ", ".join(f"кадр {t['from_frame']}" if t["from_frame"] == t["to_frame"] else f"кадры {t['from_frame']}–{t['to_frame']}" for t in touches) if touches else ""


def register(state: Callable[[], Optional[Path]]) -> str:
    jobs.register(jobs.Operation(
        CARRY, "Перенести движение и проверить", ["motion"], CarryParams,
        lambda inputs, params, out: _run(inputs, params, out, state()), ["clip_glb", "report", "sheet"],
        about="Кладёт движение на персонажа тем же кодом, что и экран «Анимация персонажа»: выпрямляет осанку, удерживает "
              "скользящие стопы, переносит лицо, сверяет с роликом и пишет замечания с номерами кадров. Без персонажа только "
              "проверяет движение на его собственном скелете. Даёт в руки предмет, ставит под удар цель и говорит, на каких кадрах он её "
              "касается. Кроме клипа отдаёт видео. Клип — GLB; для персонажа в FBX это его скелет с движением. Предмет в клип не входит: "
              "как он лежит в руке, сказано в отчёте.",
        labels={"motion": "движение (.glb, .fbx)", "character": "персонаж со скелетом (.glb, .fbx), необязательно",
                "video": "ролик, с которого снято движение, для сверки глазами, необязательно",
                "other": "другое движение, из которого взять части тела (other_parts), необязательно",
                "assembly": "сохранённая сборка правок (.bench.json), необязательно",
                "physics": "сохранённая физика персонажа (.physics.json), необязательно",
                "face": "дорожка лица (.face.json): губы по голосу или мимика с видео, необязательно; персонажу без движения дай её и его же файл в motion",
                "prop": "предмет в руки (.glb, .fbx), необязательно: рукоять находится сама", "target": "по чему бьют предметом (.glb, .fbx), необязательно, только вместе с prop",
                "film": "видео клипа рядом с роликом (.mp4)",
                "clip_glb": "готовый клип (.glb)", "report": "что сделано и замечания (.json)", "sheet": "лист кадров (.png)"},
        roles={"clip_glb": "clip", "sheet": "preview"},
        derives=True, optional=["character", "video", "other", "assembly", "physics", "face", "prop", "target"], extra_outputs=["film"], problem=problem))
    return CARRY
