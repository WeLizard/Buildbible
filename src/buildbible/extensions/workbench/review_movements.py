"""Movements of a project on the way from a video to the game: which stage each one has reached and what it waits for.

A movement is everything that carries one code of the project's review map (or one series, when the project has no
map): videos, captures, the same movement on the character, a recording from the game. Nothing here is a verdict:
those stay in ``review_board``. What is stored are results made in the Studio (a file of the companion has no place
in the project's map) and how a group of movements is made (its character, its kind of capture).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path, PurePosixPath
from datetime import datetime
from typing import Annotated, Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ...storage.safe_io import read_settled, update_json_file
from . import review_board as board
from . import review_guide as guide
from .folders import sources_of

STAGES = ["Видео", "Захват", "На персонаже", "В игре"]
MODELS = (".glb", ".gltf", ".fbx")
VIDEOS = (".mp4", ".webm", ".mov", ".m4v")
SHOW_FOLDERS = {"preview", "previews", "review", "reviews", "video", "videos"}  # shows of a clip lie next to the clip
STEP_LIMIT = 40

# Who moves. «animal» is the older word for everything that is no human: what kind of body it has was not asked then.
BODY = Literal["", "human", "upright", "quad", "bird", "dragon", "other", "animal"]
_LATIN = dict(zip("абвгдеёжзийклмнопрстуфхцчшщыэюя", "a b v g d e e zh z i i k l m n o p r s t u f h c ch sh sh y e yu ya".split()))

_Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
_Track = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
_Key = Annotated[str, StringConstraints(min_length=3, max_length=1000)]


class Way(BaseModel):
    """How a group of movements is made: its character and what takes the movement off a video."""

    model_config = ConfigDict(extra="forbid", strict=True)
    character: str = Field(default="", max_length=1000, description="Source ID + ':' + path of the character's model")
    kind: BODY = ""
    auto: bool = True  # after the owner's approval the next step starts by itself


class SetWay(Way):
    project_id: str
    track: _Track
    character_sha256: str = Field(default="", pattern=r"^([0-9a-f]{64})?$")
    previous_character: Optional[str] = Field(default=None, max_length=1000)


class AddGroup(Way):
    """A character begun in the Studio: his movements get codes of their own, «r01», «r02»."""

    project_id: str
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class AddStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str
    code: _Code
    stage: int = Field(ge=0, le=11)
    item_key: _Key
    note: str = Field(default="", max_length=400)
    title: str = Field(default="", max_length=120, description="What a movement new to the project is called")
    enforce: bool = False  # automatic owner UI flows use the same gate as agents; manual attachment is evidence only
    agent: str = ""  # filled by the authenticated agent entry, not by an agent-supplied field


class SetRoute(BaseModel):
    """The owner chooses the required stages for this movement, not the agent doing the work."""

    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str
    code: _Code
    required: List[int] = Field(min_length=1, max_length=12)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


class DropStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str
    code: _Code
    item_key: _Key


class SetSpeed(BaseModel):
    """How fast a clip goes over the floor, as the owner has set it by eye (bench/floorshow.mjs)."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    project_id: str
    item_key: _Key
    clip: str = Field(default="", max_length=300, description="Its name when the file has several clips: a walk and a run in it go otherwise")
    m_s: Optional[float] = Field(ge=0, le=12, description="Metres a second; 0: as the feet of the clip tell, whatever the file says; null: nothing is said")
    seen_modified: Optional[float] = Field(default=None, description="When the file he looked at was written")


def _file(state: Path, pid: str) -> Path:
    return board._store_file(state, "review_movements", pid, "списку движений")


def _made(raw: Optional[bytes]) -> Dict[str, Any]:
    if raw is None:
        return {"steps": {}, "ways": {}, "groups": {}, "speeds": {}, "routes": {}}
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise ValueError("Повреждён список сделанных движений") from exc
    if not isinstance(data, dict) or not isinstance(data.get("steps"), dict) or not isinstance(data.get("ways"), dict):
        raise ValueError("Повреждён список сделанных движений")
    if not isinstance(data.setdefault("groups", {}), dict):
        raise ValueError("Повреждён список персонажей с движениями")
    if not isinstance(data.setdefault("speeds", {}), dict):
        raise ValueError("Повреждён список скоростей клипов")
    if not isinstance(data.setdefault("routes", {}), dict):
        raise ValueError("Повреждён список маршрутов движений")
    return data


def _read(state: Optional[Path], pid: str) -> Dict[str, Any]:
    try:
        return _made(None if state is None else read_settled(_file(state, pid)))
    except OSError as exc:
        raise ValueError("Не удалось прочитать список сделанных движений") from exc


def set_way(state: Path, params: SetWay) -> Dict[str, Any]:
    way = params.model_dump(exclude={"project_id", "track", "previous_character", "character_sha256"})
    if params.character_sha256:
        from .review_iterations import _source
        _, evidence = _source(guide.roots(state, params.project_id), params.character, params.character_sha256)
        if evidence["kind"] != "model" or not evidence["binding_fingerprint"]:
            raise ValueError("Нужна точная версия модели с ригом")
        way["character_sha256"] = params.character_sha256

    def assign(data):
        prior = data["ways"].get(params.track) or {}
        if params.previous_character is not None and prior.get("character", "") != params.previous_character:
            raise ValueError("Назначение персонажа изменилось. Перечитай движения.")
        data["ways"][params.track] = way

    update_json_file(_file(state, params.project_id), _made, assign)
    return way


def _prefix(title: str, busy: List[str]) -> str:
    """Letters the codes of a new character begin with: his first ones, and further on while they are taken."""
    word = "".join(_LATIN.get(c, c) for c in title.lower())
    word = re.sub(r"[^a-z]", "", word)
    for one in [word[:1], word[:2], word[:3], *(word[:1] + c for c in "abcdefghijklmnopqrstuvwxyz"), *(f"x{c}" for c in "abcdefghijklmnopqrstuvwxyz")]:
        if one and one not in busy:
            return one
    raise ValueError("Персонажей слишком много: свободного кода не осталось")


def add_group(state: Path, params: AddGroup, plan: Optional[guide.Guide]) -> Dict[str, Any]:
    way = params.model_dump(exclude={"project_id", "title"})
    mapped = {t.prefix: t.title for t in plan.tracks} if plan else {}

    def add(data: Dict[str, Any]) -> Dict[str, str]:
        known = {**mapped, **data["groups"]}
        if params.title.casefold() in (t.casefold() for t in known.values()):
            raise ValueError(f"Персонаж «{params.title}» уже есть")
        track = _prefix(params.title, list(known))
        data["groups"][track] = params.title
        data["ways"][track] = way
        return {"track": track, "title": params.title}

    return {**update_json_file(_file(state, params.project_id), _made, add), "way": way}


def _kept(saved: Dict[str, Any], code: str) -> str:
    """The code this movement is already kept under. D13 and d13 are one movement: the files name it in small letters,
    and a step put under the capital one made a second card of the same movement (24.12.2026)."""
    return next((known for known in saved if known.casefold() == code.casefold()), code)


def _required(saved: Dict[str, Any], code: str, count: int) -> List[int]:
    route = saved.get("routes", {}).get(_kept(saved.get("routes", {}), code))
    if route is None:
        return list(range(count))
    required = route.get("required") if isinstance(route, dict) else None
    if (not isinstance(required, list) or not required or any(type(i) is not int or not 0 <= i < count for i in required)
            or required != sorted(set(required)) or required[-1] != count - 1):
        raise ValueError(f"Маршрут движения {code} не соответствует ступеням проекта: проверьте его с владельцем")
    return required


def set_route(state: Path, params: SetRoute, count: int) -> Dict[str, Any]:
    entry = {"required": params.required, "reason": params.reason, "at": board._now_iso()}
    _required({"routes": {params.code: entry}}, params.code, count)

    def write(data: Dict[str, Any]) -> None:
        key = _kept(data["routes"], params.code)
        previous = data["routes"].get(key)
        if previous is not None:
            data.setdefault("route_history", {}).setdefault(key, []).append(previous)
        data["routes"][key] = entry

    update_json_file(_file(state, params.project_id), _made, write)
    return entry


def _calendar_coverage(steps: List[List[Dict[str, Any]]]) -> None:
    """An accepted, current output may settle an older calendar request on the default route.
    Never use a missing input, changed pair, unresolved refusal or an earlier take as evidence.
    Only the returned view is annotated. No decision or time in the journal changes.
    """
    pending = []
    previous = 0.0
    for i, stage in enumerate(steps):
        if not stage:
            return
        item = stage[-1]
        if item.get("stale") or item["modified"] < previous:
            return
        previous = item["modified"]
        if item.get("review_since") and item.get("was") == "like":
            pending.append(item)
            continue
        if item.get("verdict") != "like":
            return
        stamp = guide.decision_time(item, previous)
        if stamp is None:
            return
        for earlier in pending:
            if stamp.date().isoformat() >= earlier["review_since"]:
                earlier["review_covered_by"] = i
        pending = [earlier for earlier in pending if "review_covered_by" not in earlier]


def _legacy_final(steps: List[List[Dict[str, Any]]], held: Dict[str, Dict[str, Any]]) -> bool:
    """A historical accepted final is not un-accepted because its source was never registered. New work still needs a route.
    A later changed/rejected upstream attempt invalidates readiness, not the recorded verdict."""
    if not steps or not steps[-1] or steps[-1][-1]["verdict"] != "like":
        return False
    last = steps[-1][-1]
    try:
        when = datetime.fromisoformat(last.get("updated_at", "")).timestamp()
    except (ValueError, TypeError, OSError):
        when = last.get("modified", 0)
    for i, stage in enumerate(steps[:-1]):
        if str(i) in held or (stage and stage[-1].get("verdict") in ("rework", "dislike")):
            return False
        if stage and stage[-1].get("review_since") and "review_covered_by" not in stage[-1]:
            return False
        if stage and (stage[-1].get("modified", 0) > when or stage[-1].get("stale")):
            return False
    return True


def add_step(state: Path, params: AddStep) -> Dict[str, Any]:
    entry = {"stage": params.stage, "key": board._validate_item_key(params.item_key), "note": params.note,
             "created_at": board._now_iso(), "written": written(state, params.project_id, params.item_key), **({"title": params.title.strip()} if params.title.strip() else {})}

    def add(data: Dict[str, Any]) -> None:
        data.get("detached", {}).pop(params.item_key, None)
        code = _kept(data["steps"], params.code)
        steps = data["steps"].get(code, [])
        same = next((s for s in steps if s["key"] == entry["key"]), None)
        if same and same["stage"] != entry["stage"]:
            raise ValueError(f"Этот файл уже лежит в движении {params.code} ступенью {same['stage']}: новая попытка — новый файл")
        if same:  # sent once more: the attempt stays where it was
            same.update(note=entry["note"] or same.get("note", ""), written=entry["written"])
        else:
            data["steps"][code] = (steps + [entry])[-STEP_LIMIT:]

    update_json_file(_file(state, params.project_id), _made, add)
    return entry


def drop_step(state: Path, params: DropStep) -> bool:
    """Take a result off the movement. The file itself stays where it is."""

    from .movement_binding import published
    companion = guide.roots(state, params.project_id).get("companion")
    bound = any(e["key"] == params.item_key and e["role"] == "attempt"
                and e["code"].casefold() == params.code.casefold() for e in published(companion))

    def drop(data: Dict[str, Any]) -> bool:
        code = _kept(data["steps"], params.code)
        steps = data["steps"].get(code, [])
        left = [s for s in steps if s["key"] != params.item_key]
        if left:
            data["steps"][code] = left
        else:
            data["steps"].pop(code, None)
        if bound and params.item_key not in data.get("detached", {}):
            # Asset metadata and reviews stay immutable. Suppress only this revision.
            data.setdefault("detached", {})[params.item_key] = params.code
            return True
        return len(left) != len(steps)

    return update_json_file(_file(state, params.project_id), _made, drop)


def _words(code: str, name: str) -> str:
    """What the file name says about the movement, without its code, version and stage words."""
    stem = PurePosixPath(name).stem
    return re.sub(rf"^{re.escape(code)}[_\-. ]*", "", stem, flags=re.I).replace("_", " ").strip()


def _iteration(files: Dict[str, Dict[str, Any]], stem: str, key: str, modified: float) -> Dict[str, Any]:
    """A clip and the video that shows it are one iteration: the verdict on the video is the verdict on the clip."""
    one = files.setdefault(stem, {"modified": 0.0})
    one["model" if key.lower().endswith(MODELS) else "video"] = key
    one["modified"] = max(one["modified"], modified)
    return one


def _own_name(files: Dict[str, Dict[str, Any]], path: PurePosixPath) -> str:
    """Under which name a file laid by hand goes among the attempts. By its own name it meets its video or its clip, but what
    a tool makes is always called alike: a second «clip.glb» from another folder is a new attempt, and the first one stays
    with the verdict and the words said of it."""
    stem, own = path.stem.lower(), str(path.with_suffix("")).lower()
    if own in files:
        return own
    other = files.get(stem, {}).get("model" if path.name.lower().endswith(MODELS) else "video", "")
    return stem if not other or PurePosixPath(other.partition(":")[2]).parent == path.parent else own


def _track_names(track: guide.Track, plan: guide.Guide) -> List[str]:
    """The folders of one group alone: that is how its character's file is usually called."""
    own = {p for folders in track.folders for f in folders for p in PurePosixPath(f).parts}
    others = {p for t in plan.tracks if t is not track for fs in t.folders for f in fs for p in PurePosixPath(f).parts}
    return sorted(own - others)


def _new_row(code: str, plan: Optional[guide.Guide], stages: List[str], groups: Dict[str, str]) -> Dict[str, Any]:
    """A movement begun in the Studio: a code of the project's own kind puts it into the group it belongs to."""
    track = next((t for t in plan.tracks if re.fullmatch(t.prefix + guide.NUMBER, code)), None) if plan else None
    own = None if track else next((p for p in groups if re.fullmatch(re.escape(p) + guide.NUMBER, code)), None)
    if own:
        return {"code": code, "track": own, "group": groups[own], "names": [groups[own]], "steps": [{} for _ in stages]}
    return {"code": code, "track": track.prefix if track else "", "group": track.title if track else "",
            "names": _track_names(track, plan) if track else [], "steps": [{} for _ in stages]}


def _put_aside(state: Path, pid: str, verdicts: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Attempts he rejected and then took away himself (review_bin.py): the file is gone, his «no» is not."""
    from .review_bin import gone
    taken, out = gone(state, pid), {}
    for key, record in verdicts.items():
        was = taken.of(key) if record.get("verdict") == "dislike" else None
        if was and not guide.outdated(record, was["modified"]):
            out[key] = {"modified": was["modified"], "verdict": "dislike", "updated_at": record["updated_at"]}
    return out


def _mapped(product: Path, plan: guide.Guide, settings: Dict[str, Any], aside: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for track in plan.tracks:
        found: Dict[str, List[Dict[str, Dict[str, Any]]]] = {}
        away: Dict[str, List[List[Dict[str, Any]]]] = {}

        def code_of(name: str, kinds: tuple) -> str:
            match = re.fullmatch(rf"({track.prefix}{guide.NUMBER})_[\w.-]+", name.lower())
            return match[1] if match and name.lower().endswith(kinds) else ""

        for stage, folders in enumerate(track.folders):
            places = []
            for folder in folders:
                places.append(folder)
                parts = PurePosixPath(folder)
                if parts.name.lower() in SHOW_FOLDERS and len(parts.parts) > 1:
                    places.append(parts.parent.as_posix())
            for folder in dict.fromkeys(places):
                where, kinds = product / folder, VIDEOS + MODELS if folder in folders else MODELS
                if not guide.visible(folder, settings):
                    continue
                for key, was in aside.items():
                    beside, _, name = key.rpartition("/")
                    if beside == f"product:{folder}" and (code := code_of(name, kinds)):
                        away.setdefault(code, [[] for _ in plan.stages])[stage].append(was)
                if not where.is_dir() or where.resolve() != where:
                    continue
                for path in where.iterdir():
                    code = code_of(path.name, kinds)
                    if not code or path.is_symlink() or not path.is_file():
                        continue
                    steps = found.setdefault(code, [{} for _ in plan.stages])
                    key = "product:" + path.relative_to(product).as_posix()
                    _iteration(steps[stage], path.stem.lower(), key, path.stat().st_mtime)
        names = _track_names(track, plan)
        for code in sorted({*found, *away}):
            out.append({"code": code, "track": track.prefix, "group": track.title, "names": names,
                        "steps": found.get(code) or [{} for _ in plan.stages], "away": away.get(code) or [[] for _ in plan.stages]})
    return out


def _grouped(info: Dict[str, Dict[str, Any]], roots: Dict[str, Path], aside: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """A project without a map: files signed as one series are one movement, a generated video is its beginning."""
    found: Dict[str, Dict[str, Any]] = {}
    for key, entry in info.items():
        root, _, path = key.partition(":")
        file = roots.get(root)
        if not path.lower().endswith(VIDEOS) or file is None:
            continue
        try:
            modified = (file / path).stat().st_mtime
        except OSError:
            if key not in aside:
                continue
            modified = None
        name, stage = entry.get("series") or entry["title"], 0 if entry.get("generator") else 1
        one = found.setdefault(name, {"code": name[:200], "track": "", "group": "", "names": [], "title": name,
                                      "steps": [{} for _ in STAGES], "away": [[] for _ in STAGES]})
        if modified is None:
            one["away"][stage].append(aside[key])
        else:
            _iteration(one["steps"][stage], key, key, modified)
    return list(found.values())


def _held(steps: List[List[Dict[str, Any]]], away: List[List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """Stages where the newest attempt is one he rejected and took away: stage → what he said of it."""
    last = {i: max(gone, key=lambda x: x["modified"]) for i, gone in enumerate(away) if gone}
    return {str(i): one for i, one in last.items() if not steps[i] or one["modified"] > steps[i][-1]["modified"]}


def _stopped(steps: List[List[Dict[str, Any]]], held: Dict[str, Dict[str, Any]]) -> Optional[int]:
    """The first stage whose newest attempt the owner rejected: nothing made from it goes on. «To be redone» does not stop.
    That he took the rejected file away changes nothing, until a new attempt comes or he approves one that stayed."""
    return next((i for i, s in enumerate(steps) if (s and s[-1]["verdict"] == "dislike") or (str(i) in held and not (s and s[-1]["verdict"] == "like"))), None)


def _state_of(steps: List[List[Dict[str, Any]]], held: Dict[str, Dict[str, Any]], required: Optional[List[int]] = None) -> Dict[str, Any]:
    """The first required stage without a current approval is the gate. Seeing later files never approves earlier ones."""
    route = list(range(len(steps))) if required is None else required
    if not route:
        return {"stage": 0, "need": "make"}
    previous = 0.0
    for i in route:
        if not steps[i]:
            return {"stage": i, "need": "make"}
        item = steps[i][-1]
        mark = item.get("verdict") or ""
        if mark in ("dislike", "rework"):
            return {"stage": i, "need": "redo"}
        if item.get("modified", 0) < previous:
            return {"stage": i, "need": "redo"}  # an earlier input has changed, do not advance an old output
        # Creating a replacement cannot use the old approval of the very
        # output being replaced. The witness has to be in this prefix.
        covered = item.get("review_covered_by") in route
        if (mark != "like" and not covered) or item.get("stale"):
            return {"stage": i, "need": "review"}
        previous = max(previous, item.get("modified", 0))
    return {"stage": route[-1], "need": "done"}


def _told_by_agents(state: Path, pid: str) -> Dict[str, List[Dict[str, str]]]:
    """What agents wrote of a file: the owner reads it beside the attempt it answers for. A broken store of these notes
    does not take the movements away from him; the board says of it itself."""
    from .review_attention import read_ids
    try:
        notes, read = board._load_agent_comments(state, pid), set(read_ids(state, pid))
    except ValueError:
        return {}
    return {key: [{"id": n["id"], "agent": n["agent"], "at": n["created_at"], "text": n["observation"], "left": n["issues"], "read": n["id"] in read} for n in rows]
            for key, rows in notes.items()}


def answers_to(record: Dict[str, Any], notes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """``unread``: said after his decision and not marked by him as read, the same ones the board counts (rules.mjs, markOf)."""
    def later(note: Dict[str, Any]) -> bool:
        try:
            return datetime.fromisoformat(note["at"]) > datetime.fromisoformat(record["updated_at"])
        except (KeyError, ValueError, TypeError):
            return False
    return [{**{k: v for k, v in n.items() if k != "read"}, **({"unread": True} if record.get("verdict") and not n["read"] and later(n) else {})} for n in notes]


def _answered_beside(state: Path, pid: str) -> Dict[str, List[str]]:
    """Code → views, materials and copies an agent has answered about and the owner has not read it. Which files these are was found
    by the last walk of the folders (review_attention.inbox). An answer follows his decision, and the screens where he makes it
    have walked them by then."""
    from . import review_opening
    known = review_opening.kept(state, pid, "movements")
    beside = {key: at["code"] for key, at in known.items() if at.get("open")} if isinstance(known, dict) else {}
    told = _told_by_agents(state, pid) if beside else {}
    verdicts = board._load_verdicts(state, pid) if told else {}
    out: Dict[str, List[str]] = {}
    for key in beside.keys() & told.keys():
        if any(n.get("unread") for n in answers_to(verdicts.get(key, {}), told[key])):
            out.setdefault(beside[key], []).append(key)
    return out


def set_speed(state: Path, pid: str, params: SetSpeed) -> Dict[str, Any]:
    """The speed belongs to the file as it is now: one written over since is another clip and its feet go otherwise."""
    at = there(state, pid, params.item_key)
    board._same_file(state, pid, params.item_key, params.seen_modified)

    def write(data: Dict[str, Any]) -> None:
        key = f"{params.item_key}#{params.clip}" if params.clip else params.item_key
        data["speeds"].pop(key, None)
        if params.m_s is not None:
            data["speeds"][key] = {"m_s": round(params.m_s, 3), "written": at, **({"clip": params.clip} if params.clip else {})}

    update_json_file(_file(state, pid), _made, write)
    return {"item_key": params.item_key, "clip": params.clip, "m_s": None if params.m_s is None else round(params.m_s, 3)}


def _speeds(roots: Dict[str, Path], saved: Dict[str, Any]) -> Dict[Tuple[str, str], float]:
    """By the file and the name of the clip in it; the name is empty when the file is one clip."""
    known = (((key.removesuffix(f"#{said['clip']}") if said.get("clip") else key, said.get("clip") or ""), said) for key, said in saved["speeds"].items())
    return {(key, clip): said["m_s"] for (key, clip), said in known if abs(_time(roots, key) - said["written"]) < 0.01}


def _speed_words(speeds: Dict[Tuple[str, str], float], model: str) -> Dict[str, Any]:
    """What is told of a file beside an attempt: its one number, or a number for each of its clips."""
    own = {clip: m_s for (key, clip), m_s in speeds.items() if key == model and m_s > 0}
    whole = own.pop("", None)
    return {**({"speed_m_s": whole} if whole else {}), **({"clip_speeds_m_s": own} if own else {})}


def speeds_of(state: Optional[Path], companion: Optional[Path]) -> Dict[Path, Dict[str, float]]:
    """The same by the files themselves, for the work of a project: { name of the clip: metres a second the owner has set }."""
    if state is None or companion is None:
        return {}
    try:
        pid = json.loads((Path(companion) / ".buildbible/project.json").read_text(encoding="utf-8-sig"))["id"]
    except (OSError, ValueError, KeyError):
        return {}
    roots = {"companion": Path(companion), **sources_of(companion)}
    found: Dict[Path, Dict[str, float]] = {}
    for (key, clip), m_s in _speeds(roots, _read(state, pid)).items():
        root, _, path = key.partition(":")
        found.setdefault((roots[root] / path).resolve(), {})[clip] = m_s
    return found


def movements(state: Optional[Path], pid: str) -> Dict[str, Any]:
    """Every movement with its attempts. One that has nothing left but what he rejected and took away is not shown."""
    found = _movements(state, pid)
    begun = [m.pop("begun", False) for m in found["movements"]]   # one begun in the Studio keeps its code and its name
    return {**found, "movements": [m for m, own in zip(found["movements"], begun) if own or any(m["steps"]) or not m["put_aside"]]}


def _character_groups(companion, plan, saved):
    """A new project's cards become movement groups without editing the product's guide.

    Source-backed casts with their own map keep their existing codes. The stable
    eight-letter prefix for a new card survives renaming and reordering.
    """
    if not companion:
        return {}
    from ...onboarding import conveyor
    fixed = {t.prefix: t.title for t in plan.tracks} if plan else {}
    names = {**fixed, **saved["groups"]}
    ids = {}
    things = conveyor.state(companion, milestone=False).get("things", [])
    for t in things:
        if t["kind"] != "character" or t["temp"] or t["source_gone"]:
            continue
        if plan and t["source"] and not t["package"]:
            continue
        if any(title.casefold() == t["name"].casefold() for title in names.values()):
            continue
        code = t["id"][2:].translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
        if not re.fullmatch("[a-p]{8}", code) or code in names:
            continue
        saved["groups"][code] = t["name"]
        ids[code] = t["id"]
    return ids


def _movements(state: Optional[Path], pid: str, *, info=None, verdicts=None) -> Dict[str, Any]:
    pid = board._validate_project_id(pid)
    if state is None:
        return {"project_id": pid, "stages": STAGES, "movements": [], "ways": {}, "groups": [], "speeds": {}, "mapped": False, "routes": {}}
    saved = _read(state, pid)
    if verdicts is None:
        verdicts = board._load_verdicts(state, pid)
    if info is None:
        info = board._load_media_info(state, pid)
    roots = guide.roots(state, pid)
    product = roots.get("product")
    plan, aside = guide.load(product), _put_aside(state, pid, verdicts)
    character_ids = _character_groups(roots.get("companion"), plan, saved)
    rows = _mapped(product, plan, board._load_board_settings(state, pid), aside) if plan else _grouped(info, roots, aside)
    stages = plan.stages if plan else STAGES
    from .movement_binding import include_attempts
    include_attempts(saved, rows, roots, len(stages))
    by_code = {row["code"].casefold(): row for row in rows}
    given = {code.casefold(): next((s["title"] for s in steps if s.get("title")), "") for code, steps in saved["steps"].items()}
    for code, steps in saved["steps"].items():
        row = by_code.get(code.casefold())
        if row is None:
            row = {**_new_row(code, plan, stages, saved["groups"]), "title": given[code.casefold()] or code}
            by_code[code.casefold()] = row
            rows.append(row)
        row["begun"] = True
        for step in steps:
            root, _, path = step["key"].partition(":")
            if step["key"] in aside and step["stage"] < len(row["steps"]):
                row.setdefault("away", [[] for _ in row["steps"]])[step["stage"]].append(aside[step["key"]])
            try:
                modified = (roots[root] / path).stat().st_mtime
            except (KeyError, OSError):
                continue
            if step["stage"] < len(row["steps"]):
                files = row["steps"][step["stage"]]
                item = _iteration(files, _own_name(files, PurePosixPath(path)), step["key"], modified)
                item.update(made=step["key"], note=step["note"])
                if step.get("sha"):
                    item["integrity_error"] = step.get("integrity_error", False)
                    item["binding"] = {k: step[k] for k in ("code", "stage", "role", "sha", "job") if step.get(k) is not None}
    told, speeds = _told_by_agents(state, pid), _speeds(roots, saved)
    for row in rows:
        shown = []
        track = next((t for t in plan.tracks if t.prefix == row["track"]), None) if plan else None
        for stage, step in enumerate(row["steps"]):
            items = []
            since = track.review_since.get(stages[stage]) if track else None
            for one in sorted(step.values(), key=lambda x: x["modified"]):
                key = one.get("video") or one["model"]
                record = verdicts.get(key, {})
                at = _time(roots, key)
                # A preview and its model are one attempt; replacing either invalidates its old approval.
                revision_time = max(at, one["modified"])
                stale = one.get("integrity_error", False) or guide.outdated(record, revision_time)
                stamp = guide.decision_time(record, revision_time) if since else None
                review_due = bool(since and stamp and stamp.date() < since and record.get("verdict") == "like")
                items.append({"key": key, "video": one.get("video", ""), "model": one.get("model", ""),
                              "modified": one["modified"], "written": at, "made": one.get("made", ""), "note": one.get("note", ""),
                              "verdict": "" if stale or review_due else record.get("verdict", ""), "stale": stale,
                              "was": record.get("verdict", "") if stale or review_due else "",
                              **({"review_since": str(since)} if review_due else {}),
                              "comment": record.get("comment", ""), "updated_at": record.get("updated_at", ""),
                              "remarks": board.told(state, pid, record.get("remarks")),
                              **_speed_words(speeds, one.get("model", "")),
                              **({"integrity_error": True} if one.get("integrity_error") else {}),
                              **({"binding": one["binding"]} if one.get("binding") else {}),
                              "answers": answers_to(record, [x for k in dict.fromkeys((one.get("video"), one.get("model"))) for x in told.get(k, [])])})
            shown.append(items)
        first = next((s[0]["key"] for s in shown if s), "")
        titles = [info[k["key"]]["title"] for s in shown for k in s if info.get(k["key"], {}).get("title")]
        row["title"] = row.get("title") or (titles[0] if titles else given.get(row["code"].casefold()) or _words(row["code"], first.partition(":")[2]) or row["code"])
        row["steps"], row["put_aside"] = shown, _held(shown, row.pop("away", []))
        route = _required(saved, row["code"], len(stages))
        chosen = _kept(saved["routes"], row["code"]) in saved["routes"]
        row["required"], row["route_explicit"] = route, chosen
        # Taking the newest rejection away must not reactivate an older
        # approval. Only an explicit later verdict on the remaining attempt
        # can release it. This is a view, never a rewrite of the owner's log.
        for index, refusal in row["put_aside"].items():
            remaining = shown[int(index)]
            if remaining and (remaining[-1]["verdict"] == "like" or remaining[-1].get("review_since")):
                item = remaining[-1]
                try:
                    newer = (datetime.fromisoformat(item["updated_at"]).timestamp()
                             > datetime.fromisoformat(refusal["updated_at"]).timestamp())
                except (KeyError, ValueError, TypeError, OSError):
                    newer = False
                if not newer:
                    item.pop("review_since", None)
                    item.update(verdict="", stale=True, was="like", refusal_pending=True)
        if not chosen:
            _calendar_coverage(shown)
        row["now"] = _state_of(shown, row["put_aside"], route)
        row["legacy_final"] = not chosen and row["now"]["need"] != "done" and _legacy_final(shown, row["put_aside"])
        if row["legacy_final"]:
            row["now"] = {"stage": route[-1], "need": "done"}
        row["blocked"] = [i for i in route if i > row["now"]["stage"]] if row["now"]["need"] != "done" else []
    groups = [{"track": t.prefix, "title": t.title} for t in plan.tracks] if plan else []
    groups += [{"track": track, "title": title, **({"thing": character_ids[track]} if track in character_ids else {})}
               for track, title in saved["groups"].items() if track not in {g["track"] for g in groups}]
    return {"project_id": pid, "stages": stages, "movements": rows, "ways": saved["ways"], "groups": groups, "mapped": bool(plan), "routes": saved["routes"],
            "speeds": {f"{key}#{clip}" if clip else key: m_s for (key, clip), m_s in speeds.items()}}


def said_of(state: Optional[Path], pid: str, key: str, record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not record:
        return {}
    roots = guide.roots(state, pid) if state is not None else {}
    return {key: {**record, "remarks": board.told(state, pid, record.get("remarks")), "stale": guide.outdated(record, _time(roots, key))}}


def goes_on(state: Optional[Path], asked: Dict[str, Any]) -> None:
    """Agent publication requires approval of every preceding required gate. Existing evidence is not destroyed."""
    code, stage, found = asked.get("code"), asked.get("stage"), _movements(state, str(asked.get("project_id") or ""))
    if type(stage) is not int or not 0 <= stage < len(found["stages"]):
        raise ValueError("Такой ступени нет. Ступени: " + ", ".join(f"{i} — {name}" for i, name in enumerate(found["stages"])))
    row = next((m for m in found["movements"] if m["code"].casefold() == str(code).casefold()), None)
    required = row["required"] if row else _required({"routes": found.get("routes", {})}, str(code), len(found["stages"]))
    # A discovered file is NOT registration. Only an exact unchanged, already registered attempt can be replayed.
    key = asked.get("item_key")
    if key and state is not None:
        saved = _read(state, str(asked.get("project_id") or ""))["steps"]
        previous = next((x for x in saved.get(_kept(saved, str(code)), []) if x["stage"] == stage and x["key"] == key), None)
        if previous and previous.get("written") and abs(written(state, str(asked.get("project_id") or ""), key) - previous["written"]) < .01:
            return
    if stage not in required:
        raise ValueError(f"Ступень «{found['stages'][stage]}» не входит в маршрут движения {code}; маршрут выбирает владелец")
    steps = row["steps"] if row else [[] for _ in found["stages"]]
    held = row["put_aside"] if row else {}
    prior = [i for i in required if i < stage]
    if not prior:
        return
    gate = _state_of(steps, held, prior)
    if gate["need"] != "done":
        i = gate["stage"]
        if steps[i] and steps[i][-1].get("verdict") == "dislike" or str(i) in held:
            raise ValueError(f"Ступень «{found['stages'][i]}» движения {code} владелец отклонил: требуется новая принятая попытка")
        item = steps[i][-1] if steps[i] else {}
        if item.get("review_since"):
            raise ValueError(f"Ступень «{found['stages'][i]}» движения {code} должна быть повторно принята по решению от {item['review_since']} перед новой попыткой «{found['stages'][stage]}»")
        raise ValueError(f"Ступень «{found['stages'][i]}» движения {code} должна быть принята владельцем перед «{found['stages'][stage]}» (сейчас {gate['need']})")


def there(state: Optional[Path], pid: str, key: str) -> float:
    """When the file was written; one that does not exist is refused."""
    at = written(state, pid, key)
    if not at:
        from .review_bin import gone
        if key in gone(state, pid):
            raise ValueError(f"Файл {key} владелец убрал сам. Новый результат клади новым файлом")
        raise ValueError(f"Файла {key} нет. Ключ — это источник и путь в нём: product:папка/файл или companion:папка/файл")
    return at


def written(state: Optional[Path], pid: str, key: str) -> float:
    """When the file was written; 0 for one that does not exist."""
    return _time(guide.roots(state, pid), key)


def listed(state: Optional[Path], pid: str, key: str) -> float:
    """The same as the folder's list has it (``viewer_files``): Windows does not bring it up to date for a file with two names."""
    root, _, path = key.partition(":")
    try:
        file = guide.roots(state, pid)[root] / path
        with os.scandir(file.parent) as entries:
            return next((e.stat().st_mtime for e in entries if e.name == file.name), 0.0)
    except (KeyError, OSError):
        return 0.0


def _time(roots: Dict[str, Path], key: str) -> float:
    root, _, path = key.partition(":")
    try:
        return (roots[root] / path).stat().st_mtime
    except (KeyError, OSError):
        return 0.0


def run(action: str, payload: Dict[str, Any], state: Optional[Path]) -> Optional[Dict[str, Any]]:
    """The actions of this module behind the review board's one entry; ``None``: not an action of this module."""
    if action in ("list_movement_videos", "bind_movement_video"):
        from .movement_binding import video_action
        return video_action(state, payload, attach=action == "bind_movement_video")
    if action == "check_movement_stage":
        goes_on(state, {**payload, "item_key": None})  # preflight is never a replay
        return {"ok": True}
    if action == "list_movements":
        found, code = movements(state, payload.get("project_id")), payload.get("code")
        from .review_attention import snapshot
        attention = snapshot(state, found["project_id"], view=found)
        beside = _answered_beside(state, found["project_id"]) if state else {}
        for row in found["movements"]:
            if row["code"] in beside:
                row["answered_beside"] = sorted(beside[row["code"]])
            for step in row["steps"]:
                for item in step:
                    if item["key"] in attention:
                        item["attention"] = attention[item["key"]]
        if code:  # one movement for an agent that works on it, not the whole list
            found["movements"] = [m for m in found["movements"] if m["code"].casefold() == str(code).casefold()]
            if not found["movements"]:
                raise ValueError(f"Движения с кодом {str(code)[:80]!r} нет")
        return found
    kinds = {"set_clip_speed": SetSpeed, "set_movement_way": SetWay, "add_movement_group": AddGroup, "add_movement_step": AddStep, "drop_movement_step": DropStep, "set_movement_route": SetRoute}
    if action not in kinds:
        return None
    if state is None:
        raise ValueError("Не задана папка состояния Студии")
    params = kinds[action].model_validate(payload)
    pid = board._validate_project_id(params.project_id)
    if action == "set_clip_speed":
        return {"ok": True, "project_id": pid, "speed": set_speed(state, pid, params)}
    if action == "set_movement_way":
        return {"ok": True, "project_id": pid, "way": set_way(state, params)}
    if action == "add_movement_group":
        return {"ok": True, "project_id": pid, "group": add_group(state, params, guide.load(guide.roots(state, pid).get("product")))}
    if action == "set_movement_route":
        plan = guide.load(guide.roots(state, pid).get("product"))
        return {"ok": True, "project_id": pid, "route": set_route(state, params, len(plan.stages if plan else STAGES))}
    if action == "add_movement_step":
        if params.enforce or params.agent:
            goes_on(state, payload)
        there(state, pid, params.item_key)
        plan = guide.load(guide.roots(state, pid).get("product"))
        stages = plan.stages if plan else STAGES
        if params.stage >= len(stages):
            raise ValueError("Такой ступени нет. Ступени: " + ", ".join(f"{i} — {name}" for i, name in enumerate(stages)))
        return {"ok": True, "project_id": pid, "step": add_step(state, params)}
    return {"ok": drop_step(state, params), "project_id": pid}
