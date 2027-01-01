"""Native Review Board workbench tool: owner approval (like / rework / dislike) & comments on generated project media."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Callable, Dict, List, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from ...onboarding import jobs, owner_bin
from ...onboarding import viewer_files as vf
from ...storage.safe_io import atomic_write_file_cas, plain_path, read_settled, update_json_file
from . import review_files, review_store
from .folders import GUIDES, sent_jpeg

TOOL_ID = "review-board"
_P = "project_id"


def _agent_movements(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """All the movements in a line each; with a code — that movement with its files and words."""
    if asked.get("code"):
        # said outright: an absent field would read as a broken answer, and the character would be guessed
        ways = {m["track"]: answer["ways"].get(m["track"]) or {} for m in answer["movements"]}
        return {**{k: v for k, v in answer.items() if k != "speeds"}, "ways": ways, "character": next((w["character"] for w in ways.values() if w.get("character")), None)
                or "не назначен владельцем: возьми файл, которым персонаж стоит в игре, и назови его в наблюдении"}
    rows = [{"code": m["code"], "title": m["title"], "group": m.get("group"), "attempts": [len(s) for s in m["steps"]], "now": m["now"], "required": m["required"], "legacy_final": m["legacy_final"], "blocked": m["blocked"]}
            for m in answer["movements"]]
    return {**answer, "movements": rows, "files": "файлы, оценки и слова владельца — list_movements с полем code"}


def _agent_verdicts(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """The owner's present marks in brief; with a file's key — everything said of it. What was approved without a word is
    only counted until it is asked for."""
    if asked.get("item_key"):
        return answer
    info, rows, silent, gone = answer.get("media_info") or {}, {}, 0, set(answer.get("gone") or ())
    for key, said in answer["verdicts"].items():
        if key in gone:
            continue
        if not asked.get("verdict") and said["verdict"] == "like" and not said["comment"] and not said["remarks"]:
            silent += 1
        elif (said["verdict"] or said["comment"] or said["remarks"]) and (asked.get("verdict") or said["verdict"]) == said["verdict"]:
            rows[key] = {"title": (info.get(key) or {}).get("title"), "verdict": said["verdict"],
                         "comment": said["comment"][:160] + ("…" if len(said["comment"]) > 160 else ""), "remarks": len(said["remarks"]) or None}
    return {"project_id": answer["project_id"], "verdicts": rows,
            "taken_away": f"{len(gone)}: владелец убрал эти файлы сам, переделывать их не нужно" if gone else None,
            "approved_without_words": f"{silent}, список — с полем verdict: like" if silent else None, "files": "целиком, с пометками по кадрам, — list_verdicts с полем item_key"}


def _agent_comments(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    if asked.get("item_key"):
        return answer
    return {**answer, "agent_comments": {key: {"count": len(rows), "agent": rows[-1]["agent"], "at": rows[-1]["created_at"][:16]}
                                         for key, rows in answer["agent_comments"].items()},
            "files": "сами наблюдения — list_agent_comments с полем item_key"}


def _there(state: Optional[Path], asked: Dict[str, Any]) -> None:
    """A note to a file that does not exist would never be seen: the board shows words beside their file."""
    from .review_movements import there
    there(state, str(asked.get(_P) or ""), str(asked.get("item_key") or ""))
    if asked.get("made_from") and asked["made_from"] != review_files.ALONE:
        there(state, str(asked.get(_P) or ""), str(asked["made_from"]))


def _goes_on(state: Optional[Path], asked: Dict[str, Any]) -> None:
    from .review_movements import goes_on
    goes_on(state, asked)


def _iteration_for_agent(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    from .review_iterations import agent_history
    return agent_history(answer, asked)


def _candidate_for_agent(answer: Dict[str, Any], _asked: Dict[str, Any]) -> Dict[str, Any]:
    from .review_iterations import iteration_summary
    return {"ok": True, **iteration_summary(answer["iteration"])}


_KEY = "ключ файла: product:папка/файл или companion:папка/файл"
# What an agent does here by itself. A verdict, the words of a remark, the way a movement is made and the board's
# settings are not among them: those are the owner's. That a remark is put right says the one who did it: the owner
# learns it from the board and takes the tick off when he does not agree.
AGENT_ACTIONS = {
    "iteration_history": jobs.AgentAction(
        "серии приёмки, точная ревизия, поза и замечания владельца. С iteration_id показывает одну серию",
        {"iteration_id": "id серии", "revision_id": "id одной ревизии для полных пометок",
         "snapshot_sha256": "SHA снимка из ответа истории, для чтения страниц",
         "snapshot_offset": "смещение страницы в байтах: сначала 0, затем next_offset до complete",
         "offset": "сколько серий пропустить в списке истории",
         "tool_id": "фильтр по инструменту", "item_key": "фильтр по исходному файлу"},
        project=_P, view=_iteration_for_agent, narrow="Укажи iteration_id и revision_id нужной попытки."),
    "publish_candidate": jobs.AgentAction(
        "положить переделанный файл после того, как владелец вернул текущую ревизию. Приёмка остаётся владельцу",
        {"iteration_id": "id серии", "expected_head": "id возвращённой ревизии",
         "item_key": "точный ключ нового файла source:path", "expected_sha256": "SHA проверенного файла",
         "rig_fingerprint": "отпечаток контроллеров, если его дал инструмент", "note": "что изменилось"},
        project=_P, author="agent", view=_candidate_for_agent),
    "list_movement_videos": jobs.AgentAction(
        "дополнительные ракурсы, копии, видео без назначения и расхождения оценок. Без изменения маршрута и оценок",
        {"code": "код движения, необязательно", "role": "view, evidence, alias или unassigned", "offset": "с какого видео", "limit": "сколько записей"},
        project=_P, narrow="Укажи код движения или роль и ограничь число записей."),
    "list_movements": jobs.AgentAction(
        "движения проекта: сколько попыток на каждой ступени и что нужно дальше (now). С полем code — одно движение целиком: "
        "файлы попыток, оценки, комментарии и пометки владельца. speed_m_s у попытки (в файле с несколькими клипами — clip_speeds_m_s) и speeds в общем списке — скорость клипа, "
        "которую владелец подобрал на глаз: бери её, а не мерь заново",
        {"code": "код движения, необязательно"}, project=_P, narrow="Укажи code: одно движение.", view=_agent_movements),
    "list_verdicts": jobs.AgentAction(
        "оценки и комментарии владельца. С полем item_key — всё сказанное об одном файле, с пометками по кадрам",
        {"item_key": _KEY + ", необязательно", "verdict": "только с этой оценкой: like, rework или dislike, необязательно"},
        project=_P, narrow="Укажи verdict или item_key.", view=_agent_verdicts),
    "check_movement_stage": jobs.AgentAction(
        "проверить допуск к обязательной ступени движения по выбранному владельцем маршруту до начала работы; ничего не записывает",
        {"code": "код движения", "stage": "номер ступени с нуля"}, project=_P),
    "add_movement_step": jobs.AgentAction(
        "положить результат новой попыткой движения",
        {"code": "код движения", "stage": "ступень с нуля, порядок — stages из list_movements", "item_key": _KEY,
         "note": "чем сделано, необязательно", "title": "как назвать, только для нового движения"}, project=_P, author="agent", check=_goes_on),
    "add_agent_comment": jobs.AgentAction(
        "записать свои наблюдения к файлу, владелец увидит их рядом с ним",
        {"item_key": _KEY, "observation": "что видно", "issues": "что не так, текстом, необязательно",
         "suggested_uses": "куда годится, список строк, необязательно"}, project=_P, author="agent", check=_there),
    "close_remark": jobs.AgentAction(
        "отметить пометку владельца исправленной: он увидит это у пометки и у новой попытки",
        {"item_key": _KEY + " — файл, на котором пометка стоит", "remark_id": "id пометки из list_movements или list_verdicts",
         "fixed_in": "ключ файла, в котором исправлено: новая попытка", "text": "что сделано, одной-двумя фразами"}, project=_P, author="agent"),
    "list_agent_comments": jobs.AgentAction(
        "наблюдения агентов: к каким файлам они есть. С полем item_key — сами наблюдения к одному файлу",
        {"item_key": _KEY + ", необязательно"}, project=_P, view=_agent_comments),
    "request_review": jobs.AgentAction(
        "передать на оценку точную версию самостоятельного результата без движения. "
        "Для движения передавайте попытку на текущий этап. Ответ на замечание не запрашивает оценку. "
        "Новая версия того же результата не должна стать отдельной карточкой: либо тот же путь поверх прежнего файла, либо новый файл с той же series (set_media_info). "
        "Копию прежней версии держи в папке _backup_<дата>: доска покажет её прежней версией той же карточки. Если в ответе есть warning — исправь до отчёта",
        {"item_key": _KEY}, project=_P, check=_there),
    "set_media_info": jobs.AgentAction(
        "подписать файл", {"item_key": _KEY, "title": "название", "generator": "чем сделан, необязательно", "series": "общее имя всех версий одного результата: доска показывает их одной карточкой, новейшая сверху. "
                                     "Без него файл с новым именем встанет отдельной карточкой",
                           "made_from": "ключ файла, из которого сделан этот (лист кадров, сравнение, крупный план): он встанет вкладкой в ячейку того файла, "
                                        "и оценка у них будет одна; alone — отдельная ячейка; необязательно"},
        project=_P, check=_there),
}
EXPORT_VERDICTS = "review-export-verdicts"
_PROJECT_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
_STATE: Optional[Path] = None


class ExportVerdictsParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    project_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$", title="Проект",
                            json_schema_extra={"studio_context": "project"})
    verdict_filter: Literal["all", "like", "rework", "dislike"] = Field(
        default="all", title="Фильтр оценок", json_schema_extra={"enum_titles": {
            "all": "Все оценки", "like": "Нравится", "rework": "На доработку", "dislike": "Не нравится"}})


class _AgentCommentFields(BaseModel):
    """Agent observations are self-declared notes, never authenticated owner acceptance."""

    model_config = ConfigDict(extra="forbid", strict=True)

    agent: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    observation: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    suggested_uses: List[Annotated[str, Field(max_length=500)]] = Field(default_factory=list, max_length=16)
    issues: str = Field(default="", max_length=4000)


class AddAgentCommentParams(_AgentCommentFields):
    project_id: str
    item_key: str


class AgentCommentEntry(_AgentCommentFields):
    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    created_at: str
    suggested_uses: List[Annotated[str, Field(max_length=500)]] = Field(max_length=16)
    issues: str = Field(max_length=4000)

    @field_validator("created_at")
    @classmethod
    def valid_timestamp(cls, value: str) -> str:
        if datetime.fromisoformat(value).tzinfo is None:
            raise ValueError("Дата наблюдения должна содержать часовой пояс")
        return value


class _MediaInfoFields(BaseModel):
    """Display labels only; generator provenance is caller-supplied data."""

    model_config = ConfigDict(extra="forbid", strict=True)

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    generator: Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)] = ""
    # Files of one series are iterations of one result (a take's working check, its review video, a redo): the
    # board shows them as one group, the newest first. Empty: the file stands alone.
    series: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    # The file this one is made from: it stands in the cell of that file, as another form of the same work. "alone": a cell of
    # its own; empty: as the names say (review_files.py).
    made_from: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class SetMediaInfoParams(_MediaInfoFields):
    project_id: str
    made_from: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]] = None  # not said: stays as it was
    item_key: str = Field(
        description="Exact connected-source ID + ':' + relative media path; preserve case and use forward slashes.",
        examples=["product:videos/take_01.mp4"],
    )


class MediaInfoEntry(_MediaInfoFields):
    updated_at: str
    # What ``made_from`` said before the file was set apart: that is where «back into the cell» leads.
    was_from: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""

    @field_validator("updated_at")
    @classmethod
    def valid_timestamp(cls, value: str) -> str:
        if datetime.fromisoformat(value).tzinfo is None:
            raise ValueError("Дата названия должна содержать часовой пояс")
        return value


# What to do with the marked piece, and where the flaw is to be mended.
REMARK_WHAT = {"fix": "исправить", "drop": "не использовать", "keep": "оставить как есть"}
REMARK_WHERE = {"motion": "движение", "video": "видео", "picture": "картинка", "sound": "звук", "model": "модель", "game": "игра"}


Point = Annotated[List[float], Field(min_length=3, max_length=3)]
Dot = Annotated[List[float], Field(min_length=2, max_length=2)]
Stroke = Annotated[List[Dot], Field(min_length=1, max_length=64)]


class Spot(BaseModel):
    """The very place the owner pointed at: on the picture always, on the body too when a live figure was shown."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    on: Literal["video", "picture", "figure"]
    shape: Literal["point", "stroke", "arrow"] | None = None
    line: Stroke = Field(description="A click (one point) or a stroke round the place; fractions of the picture, from its upper left corner")
    extra_lines: List[Stroke] = Field(default_factory=list, max_length=31, description="Additional strokes on the same picture")
    file: str = Field(default="", max_length=1000, description="'source:path' of the video or the picture under the stroke")
    moment: Optional[float] = Field(default=None, ge=0, le=86400, description="Seconds in that video")
    bone: str = Field(default="", max_length=160)
    mesh: str = Field(default="", max_length=160)
    at: Optional[Point] = Field(default=None, description="Metres in the scene: x, height over the floor, z")
    local: Optional[Point] = Field(default=None, description="The same point in the axes of the bone")
    loop: List[Point] = Field(default_factory=list, max_length=64, description="The stroke in the axes of the bone")
    eye: Optional[Point] = Field(default=None, description="Where the camera stood")
    look: Optional[Point] = Field(default=None, description="Where the camera looked")


class Fixed(BaseModel):
    """An agent's word that a remark is put right. The remark open again beside it: the owner does not agree."""

    model_config = ConfigDict(extra="forbid", strict=True)

    agent: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    item_key: str = Field(min_length=1, max_length=1200, description="The file it is put right in")
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    at: str


class CloseRemarkParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    project_id: str
    item_key: str
    remark_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    fixed_in: str
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    agent: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class RemarkStateChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    closed: bool
    at: str
    drawing_revision: int = Field(ge=1)


class Remark(BaseModel):
    """The owner's words about a moment or a stretch of the item, about the whole figure or a part of it."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    id: str = Field(default="", pattern=r"^([0-9a-f]{12})?$")
    at: Optional[float] = Field(default=None, ge=0, le=86400, description="Seconds from the start; null: the whole item")
    until: Optional[float] = Field(default=None, ge=0, le=86400, description="End of the stretch; null: one moment")
    fps: float = Field(default=0, ge=0, le=480, description="Frames a second the owner saw, to name the frame")
    part: str = Field(default="", max_length=40)
    part_title: str = Field(default="", max_length=80)
    what: Literal["fix", "drop", "keep"] = "fix"
    where: Literal["motion", "video", "picture", "sound", "model", "game"] = "motion"
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    done: bool = False
    fixed: Optional[Fixed] = Field(default=None, description="Who put it right and where, set by ``close_remark`` alone")
    spot: Optional[Spot] = None
    drawing_revision: int = Field(default=0, ge=0)
    closure_history: List[RemarkStateChange] = Field(default_factory=list)
    shot: str = Field(default="", pattern=r"^([0-9a-f]{12}\.jpg)?$", description="The picture kept with the remark, set by the board")
    created_at: str = ""

    @model_validator(mode="before")
    @classmethod
    def _as_given_out(cls, raw: Any) -> Any:
        """What the board gave out may be sent back changed: ``says`` is made anew every time."""
        return {k: v for k, v in raw.items() if k != "says"} if isinstance(raw, dict) else raw


REMARK_LIMIT = 200
SHOT_BYTES = 900_000


def remark_text(r: Dict[str, Any]) -> str:
    """A remark in one line: when, about what, what to do."""
    def moment(t: float) -> str:
        return f"{t:.2f} с" + (f" (кадр {round(t * r['fps'])})" if r.get("fps") else "")
    when = "" if r["at"] is None else moment(r["at"]) + (f" – {moment(r['until'])}" if r["until"] is not None else "")
    head = [when, r["part_title"] or r["part"], REMARK_WHAT[r["what"]], "где: " + REMARK_WHERE[r["where"]]]
    place = spot_text(r["spot"]) if r.get("spot") else ""
    fixed = r.get("fixed")
    if r.get("closure_history"):
        state = " · владелец закрыл пометку" if r["done"] else " · владелец снова открыл пометку"
    else:
        state = "" if not fixed else f" · {'исправлено' if r['done'] else 'владелец вернул: не исправлено'} в {fixed['item_key']}"
    return " · ".join(x for x in head if x) + (f" · {r['text']}" if r["text"] else "") + (f" · место: {place}" if place else "") + state


def spot_text(spot: Dict[str, Any]) -> str:
    """The marked place in words an agent can act on without looking for it."""
    def percent(a: float, b: float) -> str:
        return f"{a * 100:.0f}" if b - a < 0.01 else f"{a * 100:.0f}–{b * 100:.0f}"

    def picture(line: List[Dot], of: str) -> str:
        xs, ys = zip(*line)
        if spot["on"] != "figure" and len(line) > 2 and max(xs) - min(xs) > 0.98 and max(ys) - min(ys) > 0.98:
            return "целиком"
        return f"{percent(min(xs), max(xs))} % слева, {percent(min(ys), max(ys))} % сверху {of}"

    extra = spot.get("extra_lines", [])
    of = {"video": "кадра", "picture": "картинки", "figure": "вида"}[spot["on"]]
    places = " и ".join(picture(line, of) for line in [spot["line"], *extra])
    if spot["on"] != "figure":
        source = REMARK_WHERE[spot["on"]] + (f" {spot['file']}" if spot["file"] else "") + ("" if spot["moment"] is None else f", {spot['moment']:.2f} с")
        return f"{source}, {places}"
    said = [f"кость {spot['bone']}" if spot["bone"] else "", f"сетка {spot['mesh']}" if spot["mesh"] else "",
            "точка сцены [{:.3f}, {:.3f}, {:.3f}] м".format(*spot["at"]) if spot["at"] else f"мимо тела, {places}",
            places if spot["at"] and extra else "",
            "в осях кости [{:.3f}, {:.3f}, {:.3f}]".format(*spot["local"]) if spot["local"] else ""]
    return ", ".join(x for x in said if x)


def _shots_dir(state_dir: Path, project_id: str) -> Path:
    return review_store.pictures_of(state_dir, _validate_project_id(project_id))


def told(state_dir: Optional[Path], project_id: str, remarks: Any) -> List[Dict[str, Any]]:
    """Remarks with ``says``: each in one line for an agent, with the full path of its picture."""
    out, folder = [], None
    for r in _clean_remarks(remarks):
        says = remark_text(r)
        if r["shot"] and state_dir is not None:
            folder = folder or _shots_dir(state_dir, project_id)
            says += f" · картинка: {folder / r['shot']}"
        out.append({**r, "says": says})
    return out


def _shots_of(entry: Dict[str, Any]) -> set:
    """Pictures of the remarks of an item, its kept earlier versions included."""
    return {r["shot"] for said in [entry, *entry.get("previous", [])] for r in said.get("remarks", []) if r["shot"]}


def _clean_remarks(raw: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        try:
            out.append(Remark.model_validate(item).model_dump())
        except (ValueError, TypeError):
            continue
    return out[:REMARK_LIMIT]


def _now_iso() -> str:
    """Whole: cut to a second, a mark made in the second the file was written would read as older than the file."""
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def _validate_project_id(raw: Any) -> str:
    pid = str(raw or "").strip()
    if not pid or not _PROJECT_RE.match(pid) or "/" in pid or "\\" in pid or ".." in pid:
        raise ValueError("Некорректный идентификатор проекта (project_id)")
    return pid


def _validate_item_key(raw: Any) -> str:
    key = str(raw or "").strip()
    if not key or len(key) > 1000 or "\x00" in key or ".." in key.split("/"):
        raise ValueError("Некорректный ключ элемента (item_key)")
    return key


# The owner's verdicts: approved, sent back for rework (neither approved nor rejected), rejected; "" = none.
VERDICTS = ("like", "rework", "dislike", "")


def _store_file(state_dir: Path, folder: str, project_id: str, what: str) -> Path:
    """A project's file in one of the board's stores."""
    return review_store.file_of(state_dir, folder, _validate_project_id(project_id), what)


def _verdicts_file(state_dir: Path, project_id: str) -> Path:
    return _store_file(state_dir, "review_verdicts", project_id, "файлу оценок")


def _verdicts_of(raw: Optional[bytes]) -> Dict[str, Any]:
    """What the file holds; a damaged one is refused, never taken for an empty board and written over."""
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("Ожидался объект")
        return data
    except ValueError as exc:
        raise ValueError("Повреждено хранилище оценок; запись отменена") from exc


def _load_verdicts(state_dir: Optional[Path], project_id: str) -> Dict[str, Dict[str, Any]]:
    if state_dir is None:
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for k, v in _verdicts_of(read_settled(_verdicts_file(state_dir, project_id))).items():
        if not isinstance(k, str) or not isinstance(v, dict):
            continue
        verdict = v.get("verdict") if v.get("verdict") in VERDICTS else ""
        out[k] = {
            "verdict": verdict,
            "comment": str(v.get("comment") or ""),
            "updated_at": str(v.get("updated_at") or ""),
            **_version_of(v),
            "root": str(v.get("root") or ""),
            "path": str(v.get("path") or ""),
            "kind": str(v.get("kind") or ""),
            "previous": _clean_history(v.get("previous")),
            "remarks": _clean_remarks(v.get("remarks")),
        }
    from . import review_same  # late: it reads the files by the rules of the movements, which read the marks
    if not review_store.held() and (found := review_same.recognize(state_dir, project_id, out)):
        def keep(held: Dict[str, Any]) -> None:
            for key, modified in found.items():
                if isinstance(held.get(key), dict) and held[key].get("sha256") == out[key]["sha256"]:
                    held[key]["same_at"] = out[key]["same_at"] = modified
        update_json_file(_verdicts_file(state_dir, project_id), _verdicts_of, keep)
    return out


def _version_of(said: Dict[str, Any]) -> Dict[str, Any]:
    """Which version of the file it was said of: its contents, and the time of the file that has been found to have them."""
    return {**({"sha256": said["sha256"]} if isinstance(said.get("sha256"), str) else {}),
            **({"same_at": float(said["same_at"])} if isinstance(said.get("same_at"), (int, float)) else {})}


# Marks the owner gave to earlier versions of a file overwritten in place under the same name, newest first.
HISTORY_LIMIT = 20


def _clean_history(raw: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        verdict = item.get("verdict") if item.get("verdict") in VERDICTS else ""
        comment = str(item.get("comment") or "")
        remarks = _clean_remarks(item.get("remarks"))
        if verdict or comment.strip() or remarks:
            out.append({"verdict": verdict, "comment": comment, "updated_at": str(item.get("updated_at") or ""),
                        **({"sha256": item["sha256"]} if isinstance(item.get("sha256"), str) else {}),
                        **({"remarks": remarks} if remarks else {})})
    return out[:HISTORY_LIMIT]


def _save_verdict(
    state_dir: Path,
    project_id: str,
    item_key: str,
    verdict: str,
    comment: str,
    *,
    root_id: str = "",
    rel_path: str = "",
    kind: str = "",
    new_version: bool = False,
    seen_updated_at: Optional[str] = None,
    expected_sha256: Optional[str] = None,
    strict_seen: bool = False,
    reconsider: bool = False,
) -> Dict[str, Any]:
    """``new_version``: the file changed after the mark it carries (overwritten in place), so that mark belongs to
    the earlier version: it moves into ``previous`` and the new mark starts clean; nothing of it is erased.
    ``seen_updated_at``: the time of the mark the caller saw as old. A mark saved since (a second click before the
    answer came, another tab) is a mark on the new version and is not moved."""
    if verdict not in VERDICTS:
        raise ValueError("Оценка должна быть 'like', 'rework', 'dislike' или пустой строкой")

    # Missing and older reviews remain usable on the board, but cannot authorize a transfer.
    sha = ""
    if (expected_sha256 is not None or verdict or str(comment or "").strip()) and ":" in item_key:
        from ...storage.safe_io import calc_file_sha256
        from . import review_guide
        from .bin_preflight import _identity
        try:
            roots = review_guide.roots(state_dir, project_id, private=True)
            file, identity = _identity(roots, item_key)
            sha = calc_file_sha256(file)
            if identity != _identity(roots, item_key)[1]:
                sha = ""
        except (OSError, ValueError, RuntimeError):
            sha = ""
    if expected_sha256 is not None and expected_sha256 != sha:
        raise jobs.Conflict("Архивная ревизия изменилась. Загрузи историю заново")

    def mark(entry: Dict[str, Any]) -> None:
        entry.pop("sha256", None), entry.pop("same_at", None)
        if sha:
            entry["sha256"] = sha
        entry.update(verdict=verdict, comment=str(comment or "").strip(), updated_at=_now_iso())

    return _change_entry(state_dir, project_id, item_key, mark, root_id=root_id, rel_path=rel_path, kind=kind,
                         new_version=new_version, seen_updated_at=seen_updated_at, strict_seen=strict_seen, reconsider=reconsider)


def _same_file(state_dir: Path, project_id: str, item_key: str, seen: Any) -> None:
    """``seen``: when the file the owner looked at was written. One written over since is another version: a mark kept now
    would be later than the file and would read as his word on what he has not seen."""
    if isinstance(seen, bool) or not isinstance(seen, (int, float)):
        return
    from .review_movements import listed, written
    # the folder's own list, which the board was made from, may lag behind the file: then the board could never show it anew
    if written(state_dir, project_id, item_key) > seen + 0.01 and listed(state_dir, project_id, item_key) > seen + 0.01:
        raise ValueError("Файл изменился, пока вы его смотрели. Посмотрите новую версию")


def _change_entry(
    state_dir: Path,
    project_id: str,
    item_key: str,
    change: Callable[[Dict[str, Any]], None],
    *,
    root_id: str = "",
    rel_path: str = "",
    kind: str = "",
    new_version: bool = False,
    seen_updated_at: Optional[str] = None,
    remark_id: str = "",
    strict_seen: bool = False,
    reconsider: bool = False,
) -> Dict[str, Any]:
    """Change what the owner said of one item under the lock; see ``_save_verdict`` for ``new_version``.
    ``remark_id``: the change is about this remark; one of the earlier version stays there with the rest of it."""

    def write(existing: Dict[str, Any]) -> tuple[Dict[str, Any], set]:
        prev = existing.get(item_key) if isinstance(existing.get(item_key), dict) else {}
        verdict = prev.get("verdict") if prev.get("verdict") in VERDICTS else ""
        entry: Dict[str, Any] = {
            "verdict": verdict,
            "comment": str(prev.get("comment") or ""),
            "updated_at": str(prev.get("updated_at") or ""),
            **_version_of(prev),
            "root": root_id or str(prev.get("root") or ""),
            "path": rel_path or str(prev.get("path") or ""),
            "kind": kind or str(prev.get("kind") or ""),
            "previous": _clean_history(prev.get("previous")),
            "remarks": _clean_remarks(prev.get("remarks")),
        }
        if strict_seen and entry["updated_at"] != seen_updated_at:
            raise ValueError("Оценка уже изменилась. Обновите список")
        pictures = _shots_of(entry)
        said = entry["verdict"] or entry["comment"].strip() or entry["remarks"]
        of_before = bool(remark_id) and any(r["id"] == remark_id for r in entry["remarks"])
        if (new_version or reconsider) and said and not of_before and (seen_updated_at is None or entry["updated_at"] == seen_updated_at):
            entry["previous"] = _clean_history([{k: entry[k] for k in ("verdict", "comment", "updated_at", "remarks", "sha256") if k in entry}]
                                               + entry["previous"])
            if new_version:
                entry.update(verdict="", comment="", updated_at="", remarks=[])
                entry.pop("sha256", None), entry.pop("same_at", None)
        change(entry)
        if not entry["remarks"]:
            del entry["remarks"]
        if not entry["verdict"] and not entry["comment"] and not entry["previous"] and "remarks" not in entry:
            existing.pop(item_key, None)
        else:
            existing[item_key] = entry
        return entry, pictures - _shots_of(entry)

    entry, gone = update_json_file(_verdicts_file(state_dir, project_id), _verdicts_of, write)
    for name in gone:  # a picture lives as long as its remark
        (_shots_dir(state_dir, project_id) / name).unlink(missing_ok=True)
    return entry


def _save_remark(state_dir: Path, project_id: str, item_key: str, remark: Remark, picture: Any = None,
                 *, picture_mode: str = "", create_only: bool = False, **about: Any) -> Dict[str, Any]:
    """Add a remark or replace the one with this id. The page names a new one itself: what it sends twice, not knowing whether
    the first time arrived, is one remark all the same. The verdict and the comment stay as they are.
    ``picture_mode``: the board requests a sheet for the exact stretch, then attaches it without rewriting the remark.
    Other tools keep a still of the same place when the seconds change."""
    data = sent_jpeg(picture, SHOT_BYTES, "Снимок к замечанию") if picture else None
    if remark.at is None and not remark.text and not remark.spot:
        raise ValueError("Напишите замечание или укажите кадр")
    if remark.until is not None and (remark.at is None or remark.until < remark.at):
        raise ValueError("Конец отрезка раньше начала")
    from .review_same import contents
    seen = contents(state_dir, project_id, item_key)

    def put(entry: Dict[str, Any]) -> None:
        one = remark.model_dump()
        old = next((r for r in entry["remarks"] if r["id"] == one["id"]), None) if one["id"] else None
        if old and create_only:
            return  # the caption sent on pagehide reached the Studio before the original stroke
        if old and picture_mode == "stretch" and 0 < one["drawing_revision"] < old["drawing_revision"]:
            return  # a newer version of the drawing arrived first
        if old and not one["drawing_revision"]:
            one["drawing_revision"] = old["drawing_revision"]  # another editor may only know the original fields
        same = old and old["spot"] == one["spot"]
        if same and (not one["spot"] or picture_mode in ("stretch", "attach")):
            same = (old["at"], old["until"]) == (one["at"], one["until"])
        if picture_mode == "attach":
            # A late picture must not undo changes made in another tab while the frames were being decoded.
            if not same or not data:
                return
            one = old.copy()
        before = {r["id"] for v in entry["previous"] for r in v.get("remarks", [])}   # its picture is named by it
        one["id"] = one["id"] if one["id"] and (old or one["id"] not in before) else uuid4().hex[:12]
        one["created_at"] = old["created_at"] if old else _now_iso()
        one["shot"] = old["shot"] if same else ""
        one["fixed"] = old["fixed"] if old else None
        one["closure_history"] = old.get("closure_history", []) if old else []
        if data:
            one["shot"] = f"{one['id']}.jpg"
            folder = _shots_dir(state_dir, project_id)
            if plain_path((folder / one["shot"]).resolve()) != folder / one["shot"]:
                raise ValueError("Путь к снимку проходит через ссылку")
            atomic_write_file_cas(folder / one["shot"], data)
        if old:
            entry["remarks"][entry["remarks"].index(old)] = one
        elif len(entry["remarks"]) >= REMARK_LIMIT:
            raise ValueError(f"К одному файлу помещается не больше {REMARK_LIMIT} замечаний")
        else:
            entry["remarks"].append(one)
        entry["remarks"].sort(key=lambda r: (r["at"] is not None, r["at"] or 0))
        # A remark on a new version is written after the file: the board must not take it for an old one.
        if not entry["updated_at"]:
            entry["updated_at"] = _now_iso()
            if seen:
                entry["sha256"] = seen

    if picture_mode == "attach":
        return _change_entry(state_dir, project_id, item_key, put)
    return _change_entry(state_dir, project_id, item_key, put, remark_id=remark.id, **about)


def _has_remark(state_dir: Path, project_id: str, item_key: str, remark: Any) -> bool:
    """Is it one that is kept already? Then it may be changed whatever became of the file since."""
    asked = remark.get("id") if isinstance(remark, dict) else None
    return bool(asked) and any(r["id"] == asked for r in _load_verdicts(state_dir, project_id).get(item_key, {}).get("remarks") or [])


def _close_remark(state_dir: Path, project_id: str, item_key: str, params: CloseRemarkParams) -> Dict[str, Any]:
    """An agent says a remark is put right and in which file. A file nobody changed since the remark cannot be it."""
    from .review_movements import there
    if params.agent.casefold() == "owner":
        raise ValueError("Об исправлении пометки сообщает агент под своим именем")
    there(state_dir, project_id, item_key)
    fixed_in = _validate_item_key(params.fixed_in)
    made = there(state_dir, project_id, fixed_in)

    def close(entry: Dict[str, Any]) -> None:
        one = next((r for r in entry["remarks"] if r["id"] == params.remark_id), None)
        if one is None:
            raise ValueError(f"Пометки {params.remark_id} у этого файла нет. Пометки с их id — list_verdicts с полем item_key")
        if one["created_at"] and made < datetime.fromisoformat(one["created_at"]).timestamp():
            raise ValueError("Файл в fixed_in старше пометки: исправления в нём быть не может. Назови новую попытку")
        one.update(done=True, fixed=Fixed(agent=params.agent, item_key=fixed_in, text=params.text, at=_now_iso()).model_dump())

    return _change_entry(state_dir, project_id, item_key, close)


def _drop_remark(state_dir: Path, project_id: str, item_key: str, remark_id: str) -> Dict[str, Any]:
    def drop(entry: Dict[str, Any]) -> None:
        entry["remarks"] = [r for r in entry["remarks"] if r["id"] != remark_id]
    return _change_entry(state_dir, project_id, item_key, drop)


def _agent_comments_file(state_dir: Path, project_id: str) -> Path:
    return _store_file(state_dir, "review_agent_comments", project_id, "наблюдениям агента")


def _unique_comment_object(pairs: List[tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющийся ключ в хранилище наблюдений агента")
        result[key] = value
    return result


def _agent_comments_of(data: Optional[bytes]) -> Dict[str, List[Dict[str, Any]]]:
    """Malformed storage must never become an empty board."""
    if data is None:
        return {}
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_comment_object)
        if not isinstance(raw, dict):
            raise ValueError("Ожидался объект")
        for key, entries in raw.items():
            if _validate_item_key(key) != key or not isinstance(entries, list):
                raise ValueError("Некорректный список наблюдений")
            for entry in entries:
                if AgentCommentEntry.model_validate(entry).model_dump() != entry:
                    raise ValueError("Некорректное наблюдение")
        return raw
    except (ValueError, TypeError) as exc:
        raise ValueError("Повреждено хранилище наблюдений агента; запись отменена") from exc


def _load_agent_comments(state_dir: Optional[Path], project_id: str) -> Dict[str, List[Dict[str, Any]]]:
    if state_dir is None:
        return {}
    try:
        data = read_settled(_agent_comments_file(state_dir, project_id))
    except OSError as exc:
        raise ValueError("Не удалось прочитать хранилище наблюдений агента") from exc
    return _agent_comments_of(data)


def _append_agent_comment(
    state_dir: Path, project_id: str, item_key: str, params: AddAgentCommentParams,
) -> Dict[str, Any]:
    entry = {
        "id": uuid4().hex,
        "agent": params.agent,
        "observation": params.observation,
        "suggested_uses": params.suggested_uses,
        "issues": params.issues,
        "created_at": _now_iso(),
    }
    update_json_file(_agent_comments_file(state_dir, project_id), _agent_comments_of,
                     lambda existing: existing.setdefault(item_key, []).append(entry))
    return entry


def _media_info_file(state_dir: Path, project_id: str) -> Path:
    return _store_file(state_dir, "review_media_info", project_id, "названиям медиа")


def _unique_media_info_object(pairs: List[tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющийся ключ в хранилище названий медиа")
        result[key] = value
    return result


def _media_info_of(data: Optional[bytes]) -> Dict[str, Dict[str, Any]]:
    """Never silently discard damaged display metadata."""
    if data is None:
        return {}
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_media_info_object)
        if not isinstance(raw, dict):
            raise ValueError("Ожидался объект")
        for key, entry in raw.items():
            checked = MediaInfoEntry.model_validate(entry).model_dump()
            for later in ("series", "made_from", "was_from"):  # entries written before these existed, and files without them
                if later not in entry and not checked[later]:
                    del checked[later]
            if _validate_item_key(key) != key or checked != entry:
                raise ValueError("Некорректное название медиа")
        return raw
    except (ValueError, TypeError) as exc:
        raise ValueError("Повреждено хранилище названий медиа; запись отменена") from exc


def _load_media_info(state_dir: Optional[Path], project_id: str) -> Dict[str, Dict[str, Any]]:
    if state_dir is None:
        return {}
    try:
        data = read_settled(_media_info_file(state_dir, project_id))
    except OSError as exc:
        raise ValueError("Не удалось прочитать хранилище названий медиа") from exc
    return _media_info_of(data)


def _set_media_info(
    state_dir: Path, project_id: str, item_key: str, params: SetMediaInfoParams,
) -> Dict[str, Any]:
    if params.made_from and params.made_from != review_files.ALONE and _validate_item_key(params.made_from) == item_key:
        raise ValueError("Файл не может быть сделан из самого себя")
    entry = {"title": params.title, "generator": params.generator, "updated_at": _now_iso()}
    if params.series:
        entry["series"] = params.series

    def put(existing: Dict[str, Any]) -> None:
        had = existing.get(item_key) or {}
        before = had.get("made_from", "")
        made_from = before if params.made_from is None else params.made_from
        if before == review_files.ALONE and made_from == "":
            made_from = had.get("was_from", "")
        elif made_from == review_files.ALONE and (before if before != review_files.ALONE else had.get("was_from")):
            entry["was_from"] = before if before != review_files.ALONE else had["was_from"]
        if made_from:
            entry["made_from"] = made_from
        existing[item_key] = entry
    update_json_file(_media_info_file(state_dir, project_id), _media_info_of, put)
    return entry


# What the board shows of each root of a project: only some folders (``under``), not some folders (``skip``), and
# whether the root is part of «Все корни» (``hidden``; unset: a root of working files is hidden, others are shown).
# The project's data, kept by the Studio: the owner sets it on the board, an agent through the same action.
class BoardRootSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    under: List[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]] = Field(
        default_factory=list, max_length=50)
    skip: List[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]] = Field(
        default_factory=list, max_length=50)
    hidden: Optional[bool] = None


_ROOT_ID = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]


class SetBoardSettingsParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    project_id: str
    roots: Dict[_ROOT_ID, BoardRootSettings] = Field(max_length=32)


def _board_settings_file(state_dir: Path, project_id: str) -> Path:
    return _store_file(state_dir, "review_board_settings", project_id, "настройкам доски")


def _clean_board_roots(roots: Dict[str, BoardRootSettings]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for rid, cfg in roots.items():
        try:
            under = vf._clean_prefixes(cfg.under)
            skip = vf._clean_prefixes(cfg.skip)
        except ValueError as exc:
            raise ValueError(f"Корень {rid}: {exc}") from None
        entry: Dict[str, Any] = {"under": under, "skip": skip}
        if cfg.hidden is not None:
            entry["hidden"] = cfg.hidden
        if under or skip or cfg.hidden is not None:
            out[rid] = entry
    return out


def _load_board_settings(state_dir: Optional[Path], project_id: str) -> Dict[str, Any]:
    if state_dir is None:
        return {"roots": {}}
    try:
        data = read_settled(_board_settings_file(state_dir, project_id))
        if data is None:
            return {"roots": {}}
        raw = json.loads(data.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Повреждены настройки доски") from exc
    try:
        roots = SetBoardSettingsParams.model_validate({"project_id": project_id, "roots": raw.get("roots", {})}).roots
        return {"roots": _clean_board_roots(roots), "updated_at": str(raw.get("updated_at") or "")}
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Повреждены настройки доски") from exc


def _set_board_settings(state_dir: Path, params: SetBoardSettingsParams) -> Dict[str, Any]:
    pid = _validate_project_id(params.project_id)
    data = {"roots": _clean_board_roots(params.roots), "updated_at": _now_iso()}
    # The new settings replace the old ones whole: what was there, even damaged, is not needed.
    update_json_file(_board_settings_file(state_dir, pid), lambda _raw: {}, lambda document: document.update(data))
    return data


def _run_export_verdicts(inputs: Dict[str, Path], params: ExportVerdictsParams, out: Path) -> Dict[str, Path]:
    del inputs
    out.mkdir(parents=True, exist_ok=True)
    from .review_bin import gone
    verdicts, taken = _load_verdicts(_STATE, params.project_id), gone(_STATE, params.project_id)
    # an entry left with only the marks of earlier versions is no mark on the file as it is now; a file he took away is no file
    filtered = {
        k: v
        for k, v in verdicts.items()
        if k not in taken and (v.get("verdict") or v.get("comment", "").strip() or v.get("remarks"))
        and (params.verdict_filter == "all" or v.get("verdict") == params.verdict_filter)
    }
    report = {
        "project_id": params.project_id,
        "filter": params.verdict_filter,
        "generated_at": _now_iso(),
        "counts": {
            "total": len(filtered),
            "like": sum(1 for v in filtered.values() if v.get("verdict") == "like"),
            "rework": sum(1 for v in filtered.values() if v.get("verdict") == "rework"),
            "dislike": sum(1 for v in filtered.values() if v.get("verdict") == "dislike"),
        },
        "items": filtered,
    }
    report_json = out / "verdicts_report.json"
    report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"verdicts_report": report_json}


def _status(state_dir: Optional[Path]) -> Dict[str, Any]:
    from .review_iterations import REQUESTS
    has_state = state_dir is not None
    return {
        "tool_id": TOOL_ID,
        "ready": has_state,
        "status": "ready" if has_state else "unavailable",
        "detail": (
            "Готов к просмотру и оценке (видео, изображения, аудио)"
            if has_state
            else "Папка состояния Студии не задана"
        ),
        "storage": "review — в папке истории проекта",
        "actions": {
            **{name: model.model_json_schema() for name, model in REQUESTS.items()},
            "set_media_info": SetMediaInfoParams.model_json_schema(),
            "list_media_info": {"required": ["project_id"]},
            "add_agent_comment": AddAgentCommentParams.model_json_schema(),
            "list_agent_comments": {"required": ["project_id"]},
            "set_board_settings": SetBoardSettingsParams.model_json_schema(),
            "list_movements": {"required": ["project_id"]},
            "save_remark": {"required": ["project_id", "item_key", "remark"], "remark": Remark.model_json_schema(),
                            "picture": "data:image/jpeg;base64,…", "picture_mode": "stretch | attach", "create_only": "boolean"},
        },
    }


def _run_action(action: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    from . import review_attention, review_bin, review_iterations, review_opening
    if action == "open_board":  # for the screen of the owner: the closed sources too
        return review_opening.opening(state_dir, _validate_project_id(payload.get("project_id")))
    if action == "read_replies":
        return review_attention.read_replies(state_dir, payload)
    if action == "request_review":
        return review_attention.request_review(state_dir, payload)
    if action == "list_takes":
        return review_attention.takes(state_dir, payload)
    if action == "join_takes":
        return review_attention.join_takes(state_dir, payload)
    if action in review_iterations.REQUESTS:
        return review_iterations.run(action, payload, state_dir)
    if action == "list_verdicts":
        pid = _validate_project_id(payload.get("project_id"))
        verdicts = _load_verdicts(state_dir, pid)
        if payload.get("item_key"):  # what is said of one file, and whether it was written anew since
            from .review_movements import said_of
            key = _validate_item_key(payload["item_key"])
            taken = review_bin.gone(state_dir, pid).of(key)
            return {"project_id": pid, "verdicts": said_of(state_dir, pid, key, verdicts.get(key)), **({"taken_away": f"Владелец убрал этот файл {taken['at'][:10]}: переделывать его не нужно"} if taken else {})}
        if payload.get("only") == "marks":  # for a shelf that shows them on its own cards: nothing of the board itself
            return {"project_id": pid, "verdicts": {k: v for k, v in verdicts.items() if v.get("verdict") or v.get("comment") or v.get("remarks")}}
        comments_error = ""
        try:
            comments = _load_agent_comments(state_dir, pid)
        except ValueError as exc:
            comments = {}
            comments_error = str(exc)
        media_info_error = ""
        try:
            media_info = _load_media_info(state_dir, pid)
        except ValueError as exc:
            media_info = {}
            media_info_error = str(exc)
        settings_error = ""
        try:
            board_settings = _load_board_settings(state_dir, pid)
        except ValueError as exc:
            board_settings = {"roots": {}}
            settings_error = str(exc)
        attention = {}
        if payload.get("attention"):  # «kept»: as it was told last time, when it was
            attention["read_replies"] = review_attention.read_ids(state_dir, pid)
            anew = {"attention": payload["attention"] != "kept", "movements": bool(payload.get("movements"))}
            known = {what: None if asked else review_opening.kept(state_dir, pid, what) for what, asked in anew.items()}
            if missing := [what for what, v in known.items() if not isinstance(v, dict)]:
                for what, v in review_attention.inbox(state_dir, pid, missing, verdicts=verdicts, comments=comments, info=media_info).items():
                    review_opening.keep(state_dir, pid, what, v)
                    known[what] = v
            attention.update(known)
        guide_error = ""
        if not media_info_error and not settings_error:
            from .review_guide import grouped_info
            try:
                media_info = grouped_info(state_dir, pid, media_info, board_settings)
            except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, RuntimeError, AttributeError):
                guide_error = "Не удалось прочитать карту серий проекта. Сохранённые названия и оценки доступны."
        companion, taken = review_bin.companion_of(state_dir, pid), review_bin.gone(state_dir, pid)
        answer = {
            "project_id": pid,
            "verdicts": verdicts,
            **attention,
            "bin": owner_bin.count(companion) if companion else 0,
            **({"gone": away} if (away := sorted(key for key in verdicts if key in taken)) else {}),
            **({"guide_error": guide_error} if guide_error else {}),
            "board_settings": board_settings,
            "board_settings_error": settings_error,
            "agent_comments": comments,
            "agent_comments_error": comments_error,
            "media_info": media_info,
            "media_info_error": media_info_error,
        }
        if not isinstance(payload.get("seen"), str):
            return answer
        sign = review_opening.sign_of(answer)  # ``seen``: what the page has already is not told again
        return {"project_id": pid, "same": True, "sign": sign} if payload["seen"] == sign else {**answer, "sign": sign}

    if action == "list_files":  # for the screen of the owner: the closed sources too
        from . import review_guide
        pid = _validate_project_id(payload.get("project_id"))
        asked, seen = payload.get("roots"), payload.get("seen") or {}
        if not isinstance(asked, list) or not isinstance(seen, dict):
            raise ValueError("roots — список источников, seen — что страница уже знает")
        there = review_guide.roots(state_dir, pid, private=True)
        info, verdicts = {}, _load_verdicts(state_dir, pid)
        try:
            info = _load_media_info(state_dir, pid)
        except ValueError:
            pass  # list_verdicts says it; the files are shown all the same
        settings: Dict[str, Any] = {}
        try:
            settings = _load_board_settings(state_dir, pid)["roots"]
        except ValueError:
            pass  # said by list_verdicts as well: his files are not taken away because of it
        found = review_files.listing({r: there[r] for r in asked if r in there}, settings, seen, info, verdicts, review_bin.gone(state_dir, pid),
                                     review_opening.keep_files(state_dir, pid, there, settings))
        return {"project_id": pid, "roots": {**{str(r): {"error": "Такого источника у проекта нет"} for r in asked}, **found}}

    if action == "list_media_info":
        pid = _validate_project_id(payload.get("project_id"))
        return {"project_id": pid, "media_info": _load_media_info(state_dir, pid)}

    if action == "set_media_info":
        params = SetMediaInfoParams.model_validate(payload)
        pid = _validate_project_id(params.project_id)
        key = _validate_item_key(params.item_key)
        if state_dir is None:
            raise ValueError("Не задана папка состояния Студии для сохранения названий медиа")
        return {
            "ok": True,
            "project_id": pid,
            "item_key": key,
            "entry": _set_media_info(state_dir, pid, key, params),
        }

    if action == "set_board_settings":
        params = SetBoardSettingsParams.model_validate(payload)
        if state_dir is None:
            raise ValueError("Не задана папка состояния Студии для настроек доски")
        return {"ok": True, "project_id": params.project_id, "board_settings": _set_board_settings(state_dir, params)}

    if action == "list_agent_comments":
        pid = _validate_project_id(payload.get("project_id"))
        comments = _load_agent_comments(state_dir, pid)
        if payload.get("item_key"):
            key = _validate_item_key(payload["item_key"])
            comments = {key: comments[key]} if key in comments else {}
        return {"project_id": pid, "agent_comments": comments}

    if action == "add_agent_comment":
        params = AddAgentCommentParams.model_validate(payload)
        pid = _validate_project_id(params.project_id)
        key = _validate_item_key(params.item_key)
        if state_dir is None:
            raise ValueError("Не задана папка состояния Студии для сохранения наблюдений агента")
        return {
            "ok": True,
            "project_id": pid,
            "item_key": key,
            "entry": _append_agent_comment(state_dir, pid, key, params),
        }

    if action == "close_remark":
        closing = CloseRemarkParams.model_validate(payload)
        if state_dir is None:
            raise ValueError("Не задана папка состояния Студии для сохранения пометок")
        pid, key = _validate_project_id(closing.project_id), _validate_item_key(closing.item_key)
        if review_iterations.reserved_key(key):
            raise ValueError("Пометки сохранённой ревизии проверяет владелец. Опиши исправление в примечании кандидата")
        entry = _close_remark(state_dir, pid, key, closing)
        return {"ok": True, "project_id": pid, "item_key": key,
                "remark": next(r for r in told(state_dir, pid, entry["remarks"]) if r["id"] == closing.remark_id)}

    if action in ("save_verdict", "save_remark", "drop_remark"):
        if state_dir is None:
            raise ValueError("Не задана папка состояния Студии для сохранения оценок")
        pid = _validate_project_id(payload.get("project_id"))
        key = _validate_item_key(payload.get("item_key"))
        if review_iterations.reserved_key(key):
            raise ValueError("Пометки и оценки сохранённой ревизии меняются в её серии приёмки")
        about: Dict[str, Any] = {
            "root_id": str(payload.get("root") or "").strip()[:80],
            "rel_path": str(payload.get("path") or "").strip()[:1000],
            "kind": str(payload.get("kind") or "").strip()[:32],
            "new_version": payload.get("new_version") is True,
            "seen_updated_at": payload["seen_updated_at"] if isinstance(payload.get("seen_updated_at"), str) else None,
        }
        remark = payload.get("remark")
        if action == "save_verdict" or action == "save_remark" and not _has_remark(state_dir, pid, key, remark):
            _same_file(state_dir, pid, key, payload.get("seen_modified"))
        if action == "save_verdict" or action == "save_remark" and about["new_version"]:
            review_attention.guard(state_dir, pid, key, payload, about, remark=action == "save_remark")
        if action == "save_verdict":
            entry = _save_verdict(state_dir, pid, key, str(payload.get("verdict") or "").strip(),
                                  str(payload.get("comment") or ""), **about)
        elif action == "save_remark":
            entry = _save_remark(state_dir, pid, key, Remark.model_validate(payload.get("remark")), payload.get("picture"),
                                 picture_mode=payload.get("picture_mode", ""), create_only=payload.get("create_only") is True, **about)
        else:
            entry = _drop_remark(state_dir, pid, key, str(payload.get("remark_id") or ""))
        if entry.get("remarks"):
            entry = {**entry, "remarks": told(state_dir, pid, entry["remarks"])}
        return {
            "ok": True,
            "project_id": pid,
            "item_key": key,
            "entry": entry,
            **({"attention": review_attention.snapshot(state_dir, pid, only=key).get(key)}
               if action == "save_verdict" and payload.get("review_token") else {}),
        }

    from . import review_movements
    for more in (review_movements, review_bin):
        done = more.run(action, payload, state_dir)
        if done is not None:
            return done
    raise ValueError(f"Неизвестное действие {TOOL_ID}: {action!r}")


def configure(state_dir: Optional[Path]) -> List[str]:
    """Register the global Review Board workbench operation and tool."""
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None

    jobs.register(
        jobs.Operation(
            EXPORT_VERDICTS,
            "Сводка оценок приёмки",
            [],
            ExportVerdictsParams,
            _run_export_verdicts,
            ["verdicts_report"],
            gpu=False,
            about="Экспортирует утверждённые и отбракованные генерации с комментариями владельца в JSON-отчёт.",
            labels={"verdicts_report": "отчёт оценок (.json)"},
            derives=False,
        )
    )

    jobs.register_tool(
        jobs.Tool(
            id=TOOL_ID,
            title="Просмотр и оценка",
            about="Просмотр видео, изображений и аудио проекта с оценками (👍/👎) и комментариями владельца перед переходом к следующему этапу.",
            operations=[EXPORT_VERDICTS],
            product=None,
            ui_dir=Path(__file__).resolve().parents[1] / "review_board" / "ui",
            ui_entry="index.html",
            ui_title="Просмотр",
            status_fn=lambda sd: _status(sd or _STATE),
            action_fn=lambda action, payload, sd: _run_action(action, payload, sd or _STATE),
            guide=GUIDES / "review-board.md",
            agent_actions=AGENT_ACTIONS,
        )
    )
    return [EXPORT_VERDICTS]


configure(None)
