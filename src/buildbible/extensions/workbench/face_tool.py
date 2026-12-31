"""«Лицо из видео»: the screen and the actions of an agent over the operations of ``face.py``.

A video of the project → what the reader sees on it → a track of the face; the person makes it calmer or stronger, puts
keys by hand, sees it on a character of the project and saves it. The page (``face_video/ui``) counts every change at
once; what is saved is counted here from the track that was read, by the same rules (``media_workbench/face_edit.py``).

A track of a video lives in one asset, ``<video>-face``: first as it was read, then with the changes, each as a new
revision. A revision with changes says what they are and which revision they were made over (``edit.of``), so opened
tomorrow it goes on from the same sliders and keys, and «как прочитано» is never lost.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ...onboarding import jobs
from ...onboarding.viewer_files import kind_of
from ..media_workbench import face_edit, face_track
from . import face, face_capture
from .folders import GUIDES, project_folders

TOOL = "face"
UI_DIR = Path(__file__).resolve().parents[1] / "face_video" / "ui"
TRACK_FILE = re.compile(r"\.face\.json$", re.I)
PROFILE = re.compile(r"face-profile.*\.json$", re.I)
MANY = 200              # finished readings the screen looks through
FACTS = ("source", "fps", "n", "face_found", "of", "edit")

_STATE: Optional[Path] = None
_READ: Dict[str, Tuple[Tuple[int, int], Dict[str, Any]]] = {}  # a file of a track or a profile -> its size and time, what a list tells of it


# ---- what there is -----------------------------------------------------------------------------------------------------

def _json(path: Path) -> Dict[str, Any]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Файл не прочитан: {path.name}") from exc
    if not isinstance(found, dict):
        raise ValueError(f"Файл не прочитан: {path.name}")
    return found


def _facts(path: Path) -> Dict[str, Any]:
    """What a list tells of a track or a profile. The numbers themselves are read by whoever opens it."""
    try:
        now = path.stat()
    except OSError:
        return {}
    mark, kept = (now.st_mtime_ns, now.st_size), _READ.get(str(path))
    if kept is None or kept[0] != mark:
        try:
            data = _json(path)
        except ValueError:
            data = {}
        if data.get("kind") == face_track.PROFILE_KIND:
            told = {"gain": len(data.get("gain") or {}), "takes": data.get("takes") or [],
                    "off": [face_track.SEEN_WORDS[k] for k, v in (data.get("seen") or {}).items() if not v and k in face_track.SEEN_WORDS]}
        else:
            told = {k: data[k] for k in FACTS if k in data}
        kept = _READ[str(path)] = (mark, told)
    return kept[1]


def _place(companion: Path, state: Dict[str, Any]) -> Dict[str, Any]:
    return {"asset": state["asset"], "sha": state["sha"], "file": state["file"], "name": state["file"].rsplit("/", 1)[-1],
            "at": (state["log"] or [{}])[-1].get("at", ""), "can_undo": state["can_undo"]}


def _video_of(facts: Dict[str, Any], videos: List[Dict[str, Any]]) -> str:
    """The asset of the video a track was read off: by what the track says; one made before tracks said it — by the name of the video."""
    told = str((facts.get("of") or {}).get("video") or "").partition("@")[0]
    if told:
        return told
    name = re.sub(r"^face_landmarker:|( \+profile)$", "", str(facts.get("source") or ""))
    return next((v["asset"] for v in videos if v["name"] == name), "")


def _tracks(companion: Path, assets: List[Dict[str, Any]], videos: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    """The tracks of every video, the latest first; under '' — those of no video. The first one is what the screen opens and what is saved over."""
    found: Dict[str, List[Dict[str, Any]]] = {}
    known = {v["asset"] for v in videos}
    for a in sorted((a for a in assets if TRACK_FILE.search(a["name"])), key=lambda a: a["at"], reverse=True):
        facts = _facts(companion / a["file"])
        video = _video_of(facts, videos)
        found.setdefault(video if video in known else "", []).append({**a, **facts})
    return found


def shelf(companion: Path) -> Dict[str, Any]:
    """The videos of the project with what was read off them, the tracks of their own, the profiles."""
    assets = [_place(companion, a) for a in jobs.list_assets(companion)]
    videos = [{**a, "read": None, "kept": None} for a in assets if kind_of(a["name"]) == "video"]
    by = {v["asset"]: v for v in videos}
    for state in jobs.list_jobs(companion, MANY, operation=face.TRACK):  # the latest first
        given = state["inputs"].get("video") or {}
        video = by.get(given.get("asset"))
        if state["status"] != "preview" or video is None or video["read"] or not state["outputs"].get("track"):
            continue
        folder = f"jobs/{state['id']}/"
        if not (companion / folder / state["outputs"]["track"]["file"]).is_file():
            continue
        video["read"] = {"job": state["id"], "at": state["receipt"]["at"], "same": given.get("sha") == video["sha"],
                         "profile": bool(state["inputs"].get("profile")),
                         **{name: folder + made["file"] for name, made in state["outputs"].items()}}
    tracks = _tracks(companion, assets, videos)
    alone = tracks.pop("", [])
    for asset, (last, *before) in tracks.items():
        by[asset]["kept"] = last
        alone += before
    profiles = [{**a, **_facts(companion / a["file"])} for a in assets if PROFILE.search(a["name"])]
    for found in (videos, alone, profiles):
        found.sort(key=lambda a: a["at"], reverse=True)
    return {"videos": videos, "tracks": alone, "profiles": profiles, "problem": face._problem(),
            "live": face_capture.page_ready(_STATE)}


# ---- saving -------------------------------------------------------------------------------------------------------------

def _track_of(companion: Path, ref: str) -> Dict[str, Any]:
    asset, _, sha = ref.partition("@")
    return face_track.check_track(_json(jobs._revision_file(companion, asset, sha)))


def _still(edit: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return {k: v for k, v in (edit or {}).items() if k != "of"}


def _over(track: Dict[str, Any], ref: str, companion: Path) -> Tuple[Dict[str, Any], str]:
    """The track the changes are made over and its reference. When it is gone, what is left of it — the saved one itself."""
    of = str((track.get("edit") or {}).get("of") or "")
    if not of:
        return track, ref
    try:
        return _track_of(companion, of), of
    except (ValueError, OSError):
        return track, ref


def _bytes(track: Dict[str, Any]) -> bytes:
    return json.dumps(track, separators=(",", ":")).encode("utf-8")


def _free(companion: Path, want: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", want).strip(".-")[:60] or "face"
    name, n = stem, 2
    while jobs.asset_exists(companion, name):
        name, n = f"{stem}-{n}", n + 1
    return name


def _home(companion: Path, video: str) -> Tuple[str, str]:
    """The asset the track of this video lives in and its current revision ('' — it does not live anywhere yet)."""
    assets = [_place(companion, a) for a in jobs.list_assets(companion)]
    last = _tracks(companion, assets, [a for a in assets if kind_of(a["name"]) == "video"]).get(video)
    return (last[0]["asset"], last[0]["sha"]) if last else ("", "")


def save(companion: Path, by: str, start: str, edit: Any, expected: Optional[str] = None) -> Dict[str, Any]:
    """Keep a track with the changes ``edit``. ``start``: ``job:<id>`` — a reading that was not kept yet, or
    ``asset:<name>@<sha>`` — a saved track. ``expected``: the revision the person saw as the last one, '' — there was none;
    nothing — whoever saves did not look (an agent)."""
    if start.startswith("job:"):
        job = start[4:]
        state = jobs.job_state(companion, job)
        made = (state.get("outputs") or {}).get("track")
        if state.get("operation") != face.TRACK or state["status"] != "preview" or not made:
            raise ValueError("Из этого задания нет дорожки лица")
        read = face_track.check_track(_json(companion / "jobs" / job / made["file"]))
        changes = face_edit.check(edit or {}, read["channels"])
        video = (state["inputs"].get("video") or {}).get("asset") or ""
        asset, sha = _home(companion, video) if video else ("", "")
        if asset:
            if expected is not None and sha != expected:
                raise jobs.Conflict("Дорожку этого ролика успели сохранить заново. Откройте её и повторите правку")
            kept = jobs.add_asset_bytes(companion, by, asset, made["file"].rsplit("/", 1)[-1], _bytes(read), expected=sha)
        else:
            asset = _free(companion, f"{video or 'take'}-face")
            kept = jobs.keep_output(companion, by, job, "track", asset)
        origin = f"{asset}@{kept['sha']}"
    elif start.startswith("asset:"):
        asset, _, sha = start[6:].partition("@")
        kept = jobs.asset_state(companion, asset)
        if (expected or sha) != kept["sha"]:
            raise jobs.Conflict("Эту дорожку успели сохранить заново. Откройте её и повторите правку")
        read, origin = _over(_track_of(companion, f"{asset}@{sha}"), f"{asset}@{sha}", companion)
        changes = face_edit.check(edit or {}, read["channels"])
    else:
        raise ValueError("Не сказано, какую дорожку сохранить")
    still = not changes["held"] and face_edit.is_still(changes)
    data = _bytes(read if still else {**face_edit.edited(read, changes), "edit": {**changes, "of": origin}})
    name = kept["file"].rsplit("/", 1)[-1]
    if data != (companion / kept["file"]).read_bytes():
        kept = jobs.add_asset_bytes(companion, by, asset, name, data, expected=kept["sha"])
    return {**_place(companion, kept), **_facts(companion / kept["file"])}


# ---- what an agent does ---------------------------------------------------------------------------------------------------

def _seen(track: Dict[str, Any], every: float = 0.5, most: int = 6) -> List[str]:
    """The course of a face in words of its channels: what is strongest, twice a second."""
    width, fps, out = len(track["channels"]), track["fps"], []
    step = max(1, int(round(every * fps)))
    for start in range(0, track["n"], step):
        peak: Dict[str, float] = {}
        for i in range(start, min(track["n"], start + step)):
            for name, v in zip(track["channels"], track["data"][i * width:(i + 1) * width]):
                if v > peak.get(name, 0.0):
                    peak[name] = v
        top = sorted((v, name) for name, v in peak.items() if v >= 0.15)[::-1][:most]
        out.append(f"{start / fps:.1f}: " + (", ".join(f"{name} {v:.2f}" for v, name in top) or "спокойно"))
    return out


def look(companion: Path, key: str) -> Dict[str, Any]:
    """One track for an agent: whose it is, its changes, what the face does twice a second."""
    if key.startswith("job:"):
        state = jobs.job_state(companion, key[4:])
        made = (state.get("outputs") or {}).get("track")
        if state.get("operation") != face.TRACK or not made:
            raise ValueError("Из этого задания нет дорожки лица")
        track = face_track.check_track(_json(companion / "jobs" / key[4:] / made["file"]))
    elif key.startswith("asset:"):
        track = _track_of(companion, key[6:])
    else:
        raise ValueError("Дорожка — это job:<id> или asset:<имя>@<sha> из ответа shelf")
    blind = [[round(v / track["fps"], 2) for v in span] for span in track.get("unseen") or []]
    return {**{k: track.get(k) for k in FACTS if track.get(k) is not None}, **({"edit": _still(track["edit"])} if track.get("edit") else {}), "seconds": round(track["n"] / track["fps"], 2), **({"unseen": blind} if blind else {}),
            "course": _seen(track)}


def shelf_view(told: Dict[str, Any], _payload: Dict[str, Any]) -> Dict[str, Any]:
    """The shelf for an agent: keys instead of files, videos without a track by name only."""
    def track(a: Dict[str, Any]) -> Dict[str, Any]:
        return {"key": f"asset:{a['asset']}@{a['sha']}", "at": a["at"], **({"edit": _still(a["edit"])} if a.get("edit") else {})}
    videos = [{"video": f"{v['asset']}@{v['sha']}", **({"read": f"job:{v['read']['job']}"} if v["read"] else {}), **({"saved": track(v["kept"])} if v["kept"] else {})}
              for v in told["videos"] if v["read"] or v["kept"]]
    return {"videos": videos, "without_track": [f"{v['asset']}@{v['sha']}" for v in told["videos"] if not (v["read"] or v["kept"])],
            "tracks": [track(a) for a in told["tracks"]], "profiles": [f"{p['asset']}@{p['sha']}" for p in told["profiles"]],
            **({"problem": told["problem"]} if told["problem"] else {})}


def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    product, companion = project_folders(state_dir if state_dir is not None else _STATE, payload.get("project"))
    if name == "shelf":
        return shelf(companion)
    if name == "heads":
        from ..model_library import shelf as models
        return models.faces(product, companion)
    if name == "look":
        return look(companion, str(payload.get("track") or ""))
    if name == "save":
        author, expected = payload.get("author"), payload.get("expected")
        return save(companion, f"agent:{author}" if author else "owner", str(payload.get("track") or ""), payload.get("edit"), None if expected is None else str(expected))
    raise ValueError(f"Неизвестное действие: {name}")


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir) if state_dir is not None else None
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Лицо из видео",
        about="Мимика с ролика или с камеры на лицо персонажа: 52 канала ARKit, поворот головы, правка по времени и проба на модели проекта.",
        operations=[face.TRACK, face.CALIBRATE], ui_dir=UI_DIR, ui_entry="index.html", ui_title="Лицо из видео", action_fn=action, opens=("video",),
        guide=GUIDES / "face.md",
        agent_actions={
            "shelf": jobs.AgentAction("ролики проекта, что с них уже прочитано и сохранено, профили лица", {}, view=shelf_view),
            "look": jobs.AgentAction("одна дорожка: чья, какие в ней правки и что делает лицо каждые полсекунды", {"track": "key из ответа shelf или job:<id задания face-track>"}),
            "save": jobs.AgentAction(
                "сохранить дорожку ролика, с правками или как прочитано. Правки считаются от прочитанного, прежние заменяются целиком",
                {"track": "job:<id> или key последней сохранённой", "edit": "calm 0–1 (дрожь), gain 0.5–2 (сила), off и held — списки из brows, eyes, mouth, cheeks, head, "
                 "keys — [{c: канал или headYaw/headPitch/headRoll, t: секунда, v: значение, spread: охват в секундах}]; пусто — как прочитано"}, author="author"),
        }))
    return []
