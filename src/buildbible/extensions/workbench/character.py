"""What a character goes through on the board of its build (V-143, ``dossier/build.py``): the operations the board has of its own.

* ``character-mesh`` — a mesh looked over: pieces, crumbs, holes, size;
* ``character-join`` — a head made apart put on the body, the neck sewn;
* ``character-poses`` — a skeleton proved in poses: where the skin tears, with a picture of every pose;
* ``character-face`` — the 52 common shapes of a face for a model that has a skeleton: eyelids, a mouth that opens, brows;
* ``character-moves`` — the character given movements and tried in them: its feet, its skin, what swings by itself;
* ``character-show`` — a film of the character: turned round, in poses, walking, making faces, taking a thing; every take is filmed alike;
* ``character-pack`` — one file for a game: height, floor, bones, face and springs, opened anew and compared.

They tell what they have measured; what is right is said by the owner.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs, programs
from ..motion_studio import checks
from . import character_rules, face as reader, motion_film
from .motion_carry import complaint, problem as node_problem, progress_line
from .video_compress import binaries

MESH, JOIN, POSES, FACE, MOVES, SHOW, PACK = "character-mesh", "character-join", "character-poses", "character-face", "character-moves", "character-show", "character-pack"
TIMEOUT = 900
STILL, STILLS = 240, 8     # a picture of the sheet of a show: how wide, and how many stand in a row


_STATE: Optional[Path] = None


class Nothing(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JoinParams(BaseModel):
    """What the person moved by hand, on top of what the program has found."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    size: float = Field(default=1.0, ge=0.5, le=2.0, title="Размер головы", description="во сколько раз больше найденного")
    side: float = Field(default=0.0, ge=-1, le=1, title="Вбок", description="в высотах головы, плюс — влево от самого персонажа")
    up: float = Field(default=0.0, ge=-1, le=1, title="Вверх", description="в высотах головы")
    forward: float = Field(default=0.0, ge=-1, le=1, title="Вперёд", description="в высотах головы")
    nod: float = Field(default=0.0, ge=-45, le=45, title="Наклон", description="градусы, плюс — подбородок вниз")
    turn: float = Field(default=0.0, ge=-90, le=90, title="Поворот", description="градусы, плюс — влево от самого персонажа")
    weld: bool = Field(default=True, title="Срастить шею")


class PackParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    height: Optional[float] = Field(default=None, ge=0.02, le=40, title="Рост, м", description="настоящий рост персонажа в метрах; без него остаётся размер исходной модели")
    springs: bool = Field(default=True, title="Качание", description="хвост, уши, волосы и ткань на своих костях качаются сами")


class FaceParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    power: float = Field(default=1.0, ge=0.4, le=1.8, title="Сила мимики", description="во сколько раз дальше обычного ходят брови, губы и щёки")
    mouth: Literal["auto", "cut", "open"] = Field(default="auto", title="Рот", description="auto — программа решает сама, cut — прорезать губы и сделать рот, open — у модели рот уже открыт",
                                                  json_schema_extra={"enum_titles": {"auto": "Решить самой", "cut": "Прорезать", "open": "Уже открыт"}})
    teeth: bool = Field(default=True, title="Зубы")
    points: Optional[Dict[str, List[float]]] = Field(default=None, title="Точки разметки", description="где на модели части лица: {имя: [x, y, z]}. Имена и нынешние места — в отчёте прошлого дубля (points). Можно дать только те, что стоят мимо; без точек программа находит лицо сама")
    mirror: bool = Field(default=True, title="Точки парами", description="на ровном лице точка одной стороны ставит и такую же на другой; выключите, если лицо кривое или гримаса несимметрична", json_schema_extra={"beside": "points"})


class MovesParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lend: Literal["auto", "none", "man", "woman", "fox", "dog"] = Field(default="auto", title="Чьи движения", description="покой, шаг и бег готовой фигуры переложатся на этот скелет. Сама программа даёт их только тому, у кого своих движений нет",
                                                                        json_schema_extra={"enum_titles": {"auto": "Подобрать по телу", "none": "Только свои", "man": "Мужчина", "woman": "Женщина", "fox": "Зверь на двух ногах", "dog": "Зверь на четырёх лапах"}})


def _numpy() -> Optional[str]:
    return None if importlib.util.find_spec("numpy") else "В Python Студии нужен numpy: поставьте набор «workbench»"


def _told(out: Path, report: Dict[str, Any]) -> Path:
    path = out / "report.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


def _mesh(inputs: Dict[str, Path], _: Nothing, out: Path) -> Dict[str, Path]:
    from ..character import mesh

    jobs.report_progress(0.1, "Осматриваю сетку")
    return {"report": _told(out, mesh.look(inputs["model"]))}


def _join(inputs: Dict[str, Path], params: JoinParams, out: Path) -> Dict[str, Path]:
    import cv2
    from ..character import body as bodies, join

    jobs.report_progress(0.05, "Открываю тело и голову")
    body, head = bodies.read(inputs["body"]), bodies.read(inputs["head"])
    jobs.report_progress(0.2, "Примеряю голову")
    made = join.make(body, head, params.size, (params.side, params.up, params.forward), params.nod, params.turn, params.weld)
    jobs.check_cancelled()
    jobs.report_progress(0.7, "Записываю персонажа")
    told = join.save(made, out / "joined.glb")
    jobs.report_progress(0.85, "Снимаю шею вблизи")
    (out / "sheet.jpg").write_bytes(cv2.imencode(".jpg", join.proof(out / "joined.glb", made.report)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes())
    return {"model": out / "joined.glb", "sheet": out / "sheet.jpg", "report": _told(out, {**made.report, **told})}


def _pack(inputs: Dict[str, Path], params: PackParams, out: Path) -> Dict[str, Path]:
    from ..character import pack

    jobs.report_progress(0.05, "Открываю персонажа")
    report = pack.pack(inputs["rigged"], out / "character.glb", str(programs.find(checks.NODE) or "node"), node, params.height, params.springs, out / "character-fbx.zip")
    second = out / "character-fbx.zip"
    return {"model": out / "character.glb", **({"fbx": second} if second.is_file() else {}), "report": _told(out, report)}


def node(argv: List[str], timeout: int = TIMEOUT) -> None:
    """A script of the screen's code in Node; raises with its own words."""
    result = jobs.run_program(argv, timeout=timeout, on_line=progress_line)
    if result.code != 0:
        raise ValueError(complaint(result))


def _poses(inputs: Dict[str, Path], _: Nothing, out: Path) -> Dict[str, Path]:
    from ..motion_studio import poses

    poses.prove(inputs["model"], out, str(programs.find(checks.NODE) or "node"), node)
    return {"report": out / "report.json", "sheet": out / "sheet.png", "poses": out / "poses.json"}


def _moves(inputs: Dict[str, Path], params: MovesParams, out: Path) -> Dict[str, Path]:
    from ..motion_studio import poses

    poses.tried(inputs["rigged"], out, str(programs.find(checks.NODE) or "node"), node, params.lend, [inputs["motion"]] if inputs.get("motion") else [], jobs.report_progress,
                character_rules.joints_of(_STATE, inputs["rigged"]))
    return {"model": out / "moves.glb", "sheet": out / "sheet.jpg", "report": out / "report.json"}


def _show(inputs: Dict[str, Path], _: Nothing, out: Path) -> Dict[str, Path]:
    with tempfile.TemporaryDirectory(prefix="_show-", dir=out) as tmp:
        work = Path(tmp)
        (work / "request.json").write_text(json.dumps({"model": str(inputs["rigged"]), "out": tmp, **character_rules.joints_of(_STATE, inputs["rigged"])}), encoding="utf-8")
        node([str(programs.find(checks.NODE) or "node"), str(Path(checks.__file__).with_name("show_cli.mjs")), str(work / "request.json")])
        report = json.loads((work / "plan.json").read_text(encoding="utf-8"))
        jobs.check_cancelled()
        params = motion_film.FilmParams(**report.pop("film"))
        made = motion_film.shoot({"motion": work / "show.glb"}, params, work, _STATE)
        shot = json.loads(made["report"].read_text(encoding="utf-8"))
        film = made["film"].replace(out / "show.mp4")
    pics = [p for c in report["chapters"] for p in c["pics"]]
    for n, p in enumerate(pics):
        p["n"] = n
    rows, frames = -(-len(pics) // STILLS), "+".join(f"eq(n,{round(p['at'] * params.fps)})" for p in pics)
    node([str(binaries()[0]), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i", str(film), "-vf", f"select='{frames}',scale={STILL}:-2:flags=lanczos,tile={STILLS}x{rows}:color=0x171820",
          "-frames:v", "1", "-q:v", "2", str(out / "sheet.jpg")])
    return {"film": film, "sheet": out / "sheet.jpg", "report": _told(out, {**report, "size": [shot["width"], shot["height"]], "sheet": {"columns": STILLS, "rows": rows, "tile": [STILL, round(STILL * shot["height"] / shot["width"] / 2) * 2]}})}


def _face(inputs: Dict[str, Path], params: FaceParams, out: Path) -> Dict[str, Path]:
    import cv2
    import numpy as np
    from ..character import body as bodies, face, marks

    jobs.report_progress(0.03, "Открываю модель")
    body = bodies.read(inputs["rigged"])
    if body.head is None:
        raise ValueError("У скелета нет кости головы: лицо некому вести. Назовите её «Head» или сделайте скелет заново")
    jobs.report_progress(0.1, "Ищу глаза, брови и рот")
    view = bodies.front(body)
    known = {name for name, _, _ in marks.POINTS}
    own = {k: v for k, v in (params.points or {}).items() if k in known}
    if any(len(v) != 3 for v in own.values()):
        raise ValueError("Точка разметки — это три числа: x, y, z")
    placed = {k: np.array(v, float) @ body.frame.T for k, v in own.items()}
    own = {k: (float(v[0]), float(v[1])) for k, v in placed.items()}
    if len(own) == len(known):
        chosen = {"points": own, "by": "person", "sure": 1.0, "mirror": marks.by_points(view, own)}
    else:
        chosen = marks.propose(view, lambda box: bodies.front(body, 640, box), lambda pictures: reader.lines_on(pictures, _STATE), params.mirror)
        chosen["points"] = marks.moved(view, chosen["points"], own, chosen["mirror"] if params.mirror and chosen["mirror"].even else None)
    chosen["by"] = "person" if own else chosen["by"]
    wrong = marks.even(chosen["points"])
    if wrong:
        raise ValueError(". ".join(wrong))
    jobs.check_cancelled()
    made = face.make(body, chosen, params.power, cut=True, teeth=params.teeth, stands_open=None if params.mouth == "auto" else params.mouth == "open", told=jobs.report_progress)
    jobs.check_cancelled()
    jobs.report_progress(0.7, "Проверяю выражения")
    judged = face.judged(made)
    (out / "sheet.jpg").write_bytes(cv2.imencode(".jpg", face.proof(made)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes())
    jobs.report_progress(0.93, "Записываю модель")
    told = face.save(made, out / "face.glb")
    at = {k: np.array([x, y, float(made.face.high(np.array([x]), np.array([y]), "eye")[0])]) @ body.frame for k, (x, y) in chosen["points"].items()}
    line = chosen["mirror"]
    notes = [*made.notes, *([f"Половины лица разные (расходятся на {line.odd:.0%} расстояния между глазами): точки стоят каждая сама по себе"] if params.mirror and not line.even else []), *([f"Своих форм у модели было {told['kept']}: они остались как есть"] if told["kept"] else []),
             *(["Лицо найдено неуверенно: посмотрите на точки и поправьте те, что стоят мимо"] if chosen["sure"] < 0.5 else [])]
    report = {"by": chosen["by"], "sure": chosen["sure"], "open": made.face.open, "added": made.added, "triangles": told["triangles"], "kept": told["kept"], "notes": notes,
              "eyes": round(made.face.e, 5), "frame": np.round(body.frame, 6).tolist(),
              "mirror": {"x": round(line.x, 5), "y": round(line.y, 5), "slope": round(line.slope, 5), "even": line.even, "odd": round(line.odd, 4), "pairs": params.mirror and line.even}, "points": [{"id": k, "title": title, "group": group, "at": [round(float(v), 5) for v in at[k]]} for k, title, group in marks.POINTS],
              "shapes": judged, "sheet": [{"id": k, "title": title, "shapes": shapes} for k, title, shapes in face.PROOF], "state": "warn" if notes or any(s["state"] != "ok" for s in judged) else "ok"}
    return {"model": out / "face.glb", "sheet": out / "sheet.jpg", "report": _told(out, report)}


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None
    jobs.register(jobs.Operation(
        id=MESH, title="Осмотр сетки", inputs=["model"], params=Nothing, run=_mesh, outputs=["report"], derives=True, problem=_numpy,
        about="Считает треугольники, находит лишние обломки, дыры и слипшиеся места. Модель не меняет.",
        labels={"model": "Модель GLB", "report": "Что нашлось"}, input_formats={"model": ("glb",)}))
    jobs.register(jobs.Operation(
        id=JOIN, title="Посадить голову на тело", inputs=["body", "head"], params=JoinParams, run=_join, outputs=["model", "sheet", "report"], derives=True, problem=_numpy,
        about="Берёт подробную голову и ставит её на место грубой головы тела: размер, место и поворот находит сама, шею сращивает. Исходные файлы не меняются.",
        labels={"body": "Тело с головой, GLB", "head": "Отдельная голова, GLB", "model": "Персонаж целиком", "sheet": "Голова и шея вблизи", "report": "Размер, место и шов"},
        input_formats={"body": ("glb",), "head": ("glb",)}, roles={"model": "mesh"}))
    jobs.register(jobs.Operation(
        id=POSES, title="Проба скелета в позах", inputs=["model"], params=Nothing, run=_poses, outputs=["report", "sheet", "poses"], derives=True, problem=node_problem,
        about="Ставит персонажа в десять поз и показывает, где кожа рвётся, сминается или заламывается. Модель не меняет.",
        labels={"model": "Модель со скелетом GLB", "report": "Что нашлось", "sheet": "Позы на одном листе", "poses": "Положение костей в позах"}, input_formats={"model": ("glb",)}))
    jobs.register(jobs.Operation(
        id=FACE, title="Лицо: веки, рот и выражения", inputs=["rigged"], params=FaceParams, run=_face, outputs=["model", "sheet", "report"], derives=True, problem=_numpy,
        about="Находит на модели глаза, брови и рот, прорезает губы, строит веки, зубы и язык и делает 52 формы лица, которые понимают движки и захват мимики. "
              "Исходный файл не меняется, свои формы модели остаются.",
        labels={"rigged": "Модель со скелетом GLB", "model": "Модель с лицом", "sheet": "Лицо в крайних выражениях", "report": "Точки и проверка форм"}, input_formats={"rigged": ("glb",)}, roles={"model": "model"}))
    jobs.register(jobs.Operation(
        id=MOVES, title="Персонаж в движении", inputs=["rigged"], optional=["motion"], params=MovesParams, run=_moves, outputs=["model", "sheet", "report"], derives=True, problem=lambda: _numpy() or node_problem(),
        about="Кладёт на персонажа покой, шаг и бег готовой фигуры или движения из файла и смотрит, как он в них живёт: стоят ли стопы, держится ли кожа, что качается само. "
              "Свои движения персонажа остаются. Исходный файл не меняется.",
        labels={"rigged": "Модель со скелетом GLB", "motion": "Файл с движением, GLB", "model": "Персонаж с движениями", "sheet": "Кадры движений", "report": "Что умеет и что проверено"},
        input_formats={"rigged": ("glb",), "motion": ("glb",)}, roles={"model": "model"}))
    jobs.register(jobs.Operation(
        id=SHOW, title="Смотр персонажа", inputs=["rigged"], params=Nothing, run=_show, outputs=["film", "sheet", "report"], gpu=True, derives=True, problem=lambda: node_problem() or motion_film.problem(_STATE),
        about="Снимает короткий ролик: персонаж поворачивается, встаёт в позы, идёт и бежит, показывает лицо и звуки речи, берёт предмет. "
              "Каждый дубль снимается одинаково, поэтому два ролика сравниваются бок о бок. Модель не меняет.",
        labels={"rigged": "Персонаж с движениями, GLB", "film": "Ролик", "sheet": "Кадры ролика", "report": "Что когда показано и что найдено"}, input_formats={"rigged": ("glb",)}, roles={"film": "video", "sheet": "preview"}))
    jobs.register(jobs.Operation(
        id=PACK, title="Файл для игры", inputs=["rigged"], params=PackParams, run=_pack, outputs=["model", "report"], extra_outputs=["fbx"], derives=True, problem=lambda: _numpy() or node_problem(),
        about="Собирает один файл: рост в метрах, стопы на полу, лицом вперёд, хвост, уши и волосы качаются. Потом открывает его заново и сверяет с исходным: форму, кости, веса, мимику, движения.",
        labels={"rigged": "Модель со скелетом GLB", "model": "Персонаж для игры, GLB", "fbx": "Он же в FBX с картинками, ZIP", "report": "Что проверено"}, input_formats={"rigged": ("glb",)}, roles={"model": "rig"}))
    return []
