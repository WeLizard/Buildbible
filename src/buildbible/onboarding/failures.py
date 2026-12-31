"""Jobs that did not finish, as the owner needs them: what it was, why it stopped, what can be done about it.

The journal keeps every failure for good; this is the short list of those that still matter. A job leaves it when

* the same work (operation, inputs and parameters) was started again later, by anyone;
* the owner put it away («Убрать»: a mark beside the job, nothing is deleted);
* a week has passed.

«Запустить снова» starts the same operation on the same exact revisions as a new job; the old one stays as it is.
A step of a pipeline is repeated in its pipeline, where its result is waited for, so here it is only shown.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import jobs
from .changes import _now, _read_json, _write_json, read_events

SHOWN_FOR = timedelta(days=7)
KINDS = {"job_failed": "failed", "job_interrupted": "interrupted", "job_uncertain": "uncertain"}
PUT_AWAY = "failure_seen.json"

STOPPED = "BuildBible остановился, пока задание шло"
_STAMP = re.compile(r"\s*\(\d{4}-\d{2}-\d{2}T[^)]*\)")
_HINT = {
    "interrupted": "Ничего не сломалось: программу закрыли или перезапустили посреди работы. Если результат ещё нужен, запустите снова.",
    "uncertain": "Работа могла закончиться в той программе, куда ушла. Сначала посмотрите там, потом запускайте снова.",
    "failed": "Уберите причину и запустите снова.",
    "limit": "Подождите до этого времени и запустите снова.",
    "limit over": "Это время уже прошло: можно запускать снова.",
}
_LIMIT = re.compile(r"usage limit.*?try again at ([^.\n]+)", re.I | re.S)
# What agent programs say in English when they stop, in the owner's words. The program's own text is kept beside it.
_SAID = (
    (re.compile(r"usage limit.*?try again (?:at|in) ([^.\n]+)", re.I | re.S), "у программы кончился лимит запросов. Снова заработает: {0}"),
    (re.compile(r"usage limit|rate limit|quota", re.I), "у программы кончился лимит запросов. Он восстановится сам, позже"),
    (re.compile(r"not logged in|please (?:log|sign) in|unauthorized|authentication", re.I), "программа не вошла в свой аккаунт. Откройте её и войдите"),
    (re.compile(r"out of memory|cuda.*memory", re.I), "не хватило памяти видеокарты"),
    (re.compile(r"no space left|not enough space", re.I), "на диске кончилось место"),
    (re.compile(r"timed? ?out", re.I), "программа не ответила вовремя"),
)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_OF = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")
_DAY = re.compile(r"\b(" + "|".join(_MONTHS) + r")[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4}),?\s*", re.I)
_CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})\s*([ap])\.?m\b\.?", re.I)
_CHAIN = "Это шаг цепочки: повторите его в её окне, иначе цепочка не увидит результат."


def _parse_at(value: Any) -> Optional[datetime]:
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _time_in_words(text: str) -> str:
    """«Dec 22nd, 2026 5:18 PM» → «22 декабря в 17:18»: the time an English program names, as it is said here."""
    text = _CLOCK.sub(lambda m: f"{int(m[1]) % 12 + (12 if m[3].lower() == 'p' else 0)}:{m[2]}", text.strip())
    day = lambda m: f"{int(m[2])} {_OF[_MONTHS.index(m[1].lower())]}" + (" в " if text[m.end():].strip() else "")  # noqa: E731
    return _DAY.sub(day, text)


def _hint(state: str, said: str) -> str:
    """What to do about it. A limit goes away by itself, so its hint looks at the clock: the program names local time."""
    found = _LIMIT.search(said) if state == "failed" else None
    day, clock = (_DAY.search(found[1]), _CLOCK.search(found[1])) if found else (None, None)
    if not clock:
        return _HINT[state]
    if not day:
        return _HINT["limit"]
    try:
        until = datetime(int(day[3]), _MONTHS.index(day[1].lower()) + 1, int(day[2]),
                         int(clock[1]) % 12 + (12 if clock[3].lower() == "p" else 0), int(clock[2]))
    except ValueError:  # a date no calendar has
        return _HINT["limit"]
    return _HINT["limit over" if datetime.now() > until else "limit"]


def _manifest(companion: Path, job: Any) -> Optional[Dict[str, Any]]:
    if not (isinstance(job, str) and jobs.JOB_ID.match(job)):
        return None
    data = _read_json(companion / "jobs" / job / "manifest.json", None)
    return data if isinstance(data, dict) else None


def _work(manifest: Dict[str, Any]) -> str:
    """What the job does, whoever started it: two jobs with the same text are the same work."""
    return json.dumps([manifest.get("operation"), manifest.get("inputs"), manifest.get("params")], sort_keys=True)


def _why(manifest: Dict[str, Any], text: str) -> str:
    """The reason alone: without the title the journal puts before it and without the machine's time stamp."""
    text = _STAMP.sub("", text or "").strip()
    for title in (jobs.title_of(manifest.get("operation")), str(manifest.get("operation") or "")):
        if title and text.startswith(title + ": "):
            return text[len(title) + 2:].strip()
    return text


def _row(manifest: Dict[str, Any], state: str, at: Any, text: str) -> Dict[str, Any]:
    chain = bool((manifest.get("origin") or {}).get("pipeline_run"))
    said = _why(manifest, text)
    why = next((words.format(*(_time_in_words(g) for g in found.groups())) for known, words in _SAID
                if state == "failed" and (found := known.search(said))), said) or "причина не записана"
    return {"job": manifest["id"], "operation": jobs.title_of(manifest.get("operation")), "state": state, "at": at,
            "by": manifest.get("by"), "why": why, "said": said if said != why else "", "hint": _CHAIN if chain else _hint(state, said), "can_again": not chain}


def find(companion: Path, events: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Every failure of the last week that was not made up for by the same work later, newest first. What the owner
    put away, and what has grown old since, is left out by ``current``: neither changes the journal."""
    companion = Path(companion)
    last: Dict[str, tuple] = {}
    started: Dict[str, int] = {}
    for n, e in enumerate(read_events(companion) if events is None else events):
        job = e.get("ref")
        if e["kind"] == "job_started":
            started[job] = n
        elif e["kind"] in KINDS:
            last[job] = (n, KINDS[e["kind"]], e.get("at"), e.get("text", ""))
        elif e["kind"] in jobs.FINAL_KINDS:
            last.pop(job, None)
    since = datetime.now(timezone.utc) - SHOWN_FOR  # an old one is not shown, so the jobs after it need not be read
    last = {job: row for job, row in last.items() if (_parse_at(row[2]) or since) > since}
    if not last:
        return []
    first = min(started.get(job, 0) for job in last)
    works: Dict[str, int] = {}  # the work -> its latest start; only jobs started after the oldest failure matter
    manifests: Dict[str, Dict[str, Any]] = {}
    for job, n in started.items():
        if n >= first and (manifest := _manifest(companion, job)):
            manifests[job] = manifest
            works[_work(manifest)] = max(n, works.get(_work(manifest), 0))
    rows = []
    for job, (_, state, at, text) in last.items():
        manifest = manifests.get(job)
        if manifest and works[_work(manifest)] == started.get(job):
            rows.append(_row(manifest, state, at, text))
    return sorted(rows, key=lambda r: str(r["at"]), reverse=True)


def current(companion: Path, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Of ``find``'s rows, those of the last week the owner has not put away."""
    since = datetime.now(timezone.utc) - SHOWN_FOR
    return [r for r in rows if (_parse_at(r["at"]) or since) > since
            and not (Path(companion) / "jobs" / r["job"] / PUT_AWAY).is_file()]


def lost(companion: Path, job: str) -> Optional[Dict[str, Any]]:
    """A job the journal still shows as open though its worker is gone: the same row, before the journal says so."""
    manifest = _manifest(Path(companion), job)
    return _row(manifest, "interrupted", manifest.get("at"), STOPPED) if manifest else None


def put_away(companion: Path, job: str) -> None:
    """The owner has seen it: it leaves the list. The job and its record stay."""
    companion = Path(companion)
    if _manifest(companion, job) is None:
        raise ValueError(f"Задания {job} нет")
    _write_json(companion / "jobs" / job / PUT_AWAY, {"at": _now()})


def _ref(pinned: Dict[str, Any]) -> str:
    """The input a manifest keeps, as ``start_job`` takes it: the same revision, not the newest."""
    if "asset" in pinned:
        return f"{pinned['asset']}@{pinned['sha']}"
    if "job" in pinned:
        return f"{jobs.JOB_INPUT}{pinned['job']}/{pinned['output']}@{pinned['sha']}"
    return f"{jobs.PACKAGE_INPUT}{pinned['package']}/{pinned['file']}"


def again(companion: Path, job: str, state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """The owner starts the same work anew: a new job in his name. Asked twice (another tab, the phone), it is one job."""
    companion = Path(companion)
    manifest = _manifest(companion, job)
    if manifest is None:
        raise ValueError(f"Задания {job} нет")
    if (manifest.get("origin") or {}).get("pipeline_run"):
        raise jobs.Conflict(_CHAIN)
    jobs.recover_jobs(companion)  # one whose worker is gone is not "running" any more
    if not jobs.job_state(companion, job)["finished"]:
        raise jobs.Conflict("Это задание ещё идёт")
    return jobs.start_job(companion, "owner", manifest["operation"], {n: _ref(p) for n, p in manifest["inputs"].items()},
                          manifest["params"], key=f"again-{job}", task=manifest.get("task"), background=True, state_dir=state_dir,
                          version=manifest.get("version"))
