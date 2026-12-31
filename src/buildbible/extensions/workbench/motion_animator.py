"""«Проверить аниматор»: every passage and blend of a game's animator played on its character without the engine.

The animator is read from the project of the game as it is there (``motion_studio/engine_graph.py``) or taken from the set
the owner gathers on the screen; ``animator_cli.mjs`` plays it with its blends, helper bones and correctives and looks every
case over with the eyes of the bench. Out comes a list of the places where a passage or the shape breaks, a clip of each of
them, a sheet and a film of the worst. Nothing is written into the game.
"""
from __future__ import annotations

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...core.exceptions import InvalidPathOrIdentifierError
from ...onboarding import jobs
from ...storage.safe_io import is_inside, safe_resolve_path
from ..motion_studio import checks, engine_graph
from . import character_rules, folders, motion_carry, review_movements

ANIMATOR = "motion-animator"
SCRIPT = checks.SCRIPT.parent / "animator_cli.mjs"
SET = "motion-studio-pack"
REEL = 432


class AnimatorParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    animator: str = Field(default="", max_length=400, title="Аниматор игры",
                          description="файл .controller в папке игры, список даёт действие animators; пусто — набор со вкладки «Набор»")
    set_of: str = Field(default="", max_length=200, title="Чей набор", description="без аниматора игры: группа движений, пусто — тот, что открыт на экране")
    only: str = Field(default="", max_length=600, title="Только эти состояния", description="слова через запятую: имена состояний, клипов или слоёв; пусто — весь аниматор")
    fade_s: float = Field(default=0.2, ge=0.0, le=2.0, title="За сколько секунд код игры входит в состояние", description="для состояний, к которым не ведёт ни одна стрелка")
    ties: Optional[Dict[str, List[str]]] = Field(default=None, title="Какой параметр чему равен",
                                                 description='{"Speed": ["MoveX", "MoveZ"]} — Speed есть длина этой пары; {} — параметры не связаны; не передан — находится сам')
    script: Optional[Dict[str, Any]] = Field(default=None, title="Свой сценарий вместо всех случаев", description='{"title": "разбег и прыжок", "steps": [{"at": 0, "set": {"Speed": 5}}, '
                                             '{"at": 1.2, "state": "jump", "fade": 0.15}], "seconds": 3}; у шага ещё layer и weight. Стрелки аниматора при этом работают сами')
    surface: bool = Field(default=True, title="Смотреть, как гнётся поверхность")
    minutes: int = Field(default=10, ge=1, le=60, title="Сколько минут проверять, не дольше", description="чего не успела, сказано в отчёте")


def problem() -> Optional[str]:
    return motion_carry.problem()


def _of_game(animator: str) -> Dict[str, Any]:
    """The animator inside a folder of the project: its graph and the files of its clips."""
    known = folders.sources_of(jobs.current_companion())
    if not known:
        raise ValueError("у проекта нет папки игры: аниматор читается из неё")
    asked = animator.strip().strip('"').replace("\\", "/")
    whole = next(((source, root) for source, root in known.items() if Path(asked).is_absolute() and is_inside(Path(asked), root)), None)
    source, _, name = (whole[0], "", Path(asked).resolve().relative_to(whole[1].resolve()).as_posix()) if whole else asked.rpartition(":")
    root = known.get(source or "product")
    if root is None:
        raise ValueError(f"аниматор «{animator}» не лежит ни в одной папке проекта; папки: {', '.join(known)}")
    try:
        path = safe_resolve_path(root, name)
    except InvalidPathOrIdentifierError:
        raise ValueError(f"аниматор «{animator}» должен лежать внутри папки проекта, путь — от её корня") from None
    if not path.is_file():
        near = ", ".join(a["path"] for a in animators_of(known)[:8])
        raise ValueError(f"в проекте игры нет файла «{animator}»" + (f"; аниматоры в нём: {near}" if near else ""))
    graph = engine_graph.graph(path)
    return {"graph": graph, "files": {key: clip["path"] for key, clip in graph["clips"].items() if not clip.get("gone")}}


def animators_of(known: Dict[str, Path]) -> List[Dict[str, Any]]:
    """The animators in every folder of the project; one outside the main folder is named «folder:path», as files are on the screens."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        lists = pool.map(lambda one: [{**a, "path": a["path"] if one[0] == "product" else f"{one[0]}:{a['path']}"} for a in engine_graph.animators(one[1])], known.items())
        return sorted((a for found in lists for a in found), key=lambda a: -a["states"])


def _of_set(track: str) -> Dict[str, Any]:
    """The set of states the owner gathers on the screen, with the clip each of them has."""
    companion = jobs.current_companion()
    try:
        pack = json.loads((companion / jobs.asset_state(companion, SET)["file"]).read_text(encoding="utf-8")) if companion else {}
    except (OSError, ValueError, KeyError):
        pack = {}
    if track and track != pack.get("setOf"):
        if track not in (pack.get("sets") or {}):
            raise ValueError(f"набора «{track}» нет; есть: {', '.join(filter(None, [pack.get('setOf'), *(pack.get('sets') or {})])) or 'ни одного'}")
        pack = pack["sets"][track]
    homes = {**folders.sources_of(companion), "figures": checks.SCRIPT.parent / "ui" / "figures", "companion": companion}
    slots, files = [], {}
    for slot in pack.get("slots") or []:
        taken = slot.get("accepted") or {}
        name, home = taken.get("path") or taken.get("file"), homes.get(taken.get("root") or "companion")
        if not name or home is None:
            continue
        try:
            files[slot["id"]] = str(safe_resolve_path(home, name))
        except InvalidPathOrIdentifierError:
            raise ValueError(f"клип состояния «{slot.get('title') or slot['id']}» лежит за пределами проекта: {name}") from None
        slots.append({**{k: slot[k] for k in ("id", "title", "loop", "autoLoop") if k in slot}, "clip": taken.get("clipName") or ""})
    if len(slots) < 2:
        raise ValueError("в наборе меньше двух состояний с клипами: собери их на вкладке «Набор» или передай аниматор игры параметром animator")
    return {"set": {"slots": slots, "play": pack.get("play") or {}}, "files": files}


def _run(inputs: Dict[str, Path], params: AnimatorParams, out: Path, state: Optional[Path]) -> Dict[str, Path]:
    found = problem()
    if found:
        raise ValueError(found)
    character, work = Path(inputs["character"]), out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    try:
        asked = _of_game(params.animator) if params.animator.strip() else _of_set(params.set_of.strip())
        kept = review_movements.speeds_of(state, jobs.current_companion())
        request = {**asked, "speeds": {key: kept[path] for key, path in ((k, Path(p).resolve()) for k, p in asked["files"].items()) if path in kept},
                   "character": str(character), "rules": character_rules.rules_of(state, character), "ways": character_rules.ways_of(character),
                   "only": [w.strip() for w in params.only.split(",") if w.strip()], "fade": params.fade_s, "ties": params.ties, "script": params.script,
                   "surface": params.surface, "until": params.minutes * 60, "reel": REEL, "out": str(work)}
        motion_carry.take(work, request, script=SCRIPT, timeout=params.minutes * 60 + 900)
        report = motion_carry.hand_over(work, out, character)
        jobs.report_progress(1.0, said(report))
        return {"report": out / "report.json", **{name: out / file for name, file in (("clip_glb", "clip.glb"), ("sheet", "sheet.png"), ("film", "clip.mp4")) if (out / file).is_file()}}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def said(report: Dict[str, Any]) -> str:
    """The outcome in one line."""
    looked, places = report["looked"], report["places"]
    left = f"; не хватило времени на {looked['left_out']} случаев" if looked.get("left_out") else ""
    if not places:
        return f"Готово: проверено случаев {looked['cases']}, переходы и форма целы{left}"
    return f"Готово: проверено случаев {looked['cases']}, мест, где ломается: {len(places)}; хуже всего «{places[0]['title']}»: {places[0]['findings'][0]['what']}{left}"


def register(state: Callable[[], Optional[Path]]) -> str:
    jobs.register(jobs.Operation(
        ANIMATOR, "Проверить аниматор", ["character"], AnimatorParams,
        lambda inputs, params, out: _run(inputs, params, out, state()), ["report"],
        about="Проигрывает аниматор игры на персонаже без движка: все переходы, середины смешений, состояния, которые зовёт код, и верхние "
              "слои — с костями-помощниками и формами-коррективами. Отдаёт список мест, где переход или форма ломается, начиная с худшего, "
              "клип каждого места, лист и видео. Файлы игры только читает. Можно проверить часть аниматора (only) или свой сценарий (script). "
              "Физику волос и ткани и дотягивание стоп кодом игры не считает.",
        labels={"character": "персонаж со скелетом (.glb, .fbx)", "report": "места и что в них ломается (.json)",
                "clip_glb": "клипы этих мест на скелете персонажа (.glb)", "sheet": "худшие места (.png)", "film": "худшие места одно за другим (.mp4)"},
        roles={"sheet": "preview"}, derives=True, extra_outputs=["clip_glb", "sheet", "film"], problem=problem))
    return ANIMATOR
