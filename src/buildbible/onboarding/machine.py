"""The machine at a glance, the owner's «stop everything» and a light daily look-over.

Nothing new is kept here: every fact comes from the core that owns it. Who holds the video card —
``machine_lock``; jobs of every connected project — ``jobs`` (the companion journals); agent runs —
``runs``; the owner's services — ``services``; memory, video memory and disk — ``environment``; agent
clients — the catalog ``agent_clients`` (which programs exist and how to find them) and ``agent_setup``
(what BuildBible connected); only what is on this computer: no sign-in is probed, nothing is sent out.

Rules:

* **Read-only status.** ``status`` changes nothing and is cheap: parts that cost something (``nvidia-smi``,
  service health URLs) are cached for a few seconds; a project's job counters are recomputed only when its
  journal file changed.
* **Stop only what BuildBible started.** ``stop_all`` cancels the open BuildBible jobs (in this Studio or,
  by a stop request, in an agent's MCP process) and the agent runs of this Studio, then removes a GPU lock
  only if its holder is dead. Services are stopped only when the owner ticked them, and ``services.stop``
  itself refuses a service BuildBible did not start. No other process is touched.
* **The look-over reports, it does not repair.** ``run_checks`` lists a lock left
  by a dead process, services that BuildBible started but that do not answer, agent-client skill copies that
  differ from ``skills/`` and hooks that point to missing files, and a nearly full data drive. The findings go
  to «Ждут меня»; nothing is restarted. (Jobs left open by a dead worker are marked ``interrupted`` — the same
  ``recover_jobs`` the Studio runs at start — so that they do not show as running forever.) Jobs that did
  not finish are no finding of a day: ``failures`` keeps their list, always as of now.

``projects`` everywhere is a list of ``{"id", "name", "companion"}`` of the connected projects.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import agent_clients as agent_clients_catalog
from . import agent_setup, environment, failures, heavy, jobs, machine_lock, process_load, runs, services
from .changes import _events_file, _read_json, _write_json, read_events

GPU_TTL = 4.0
DISKS_TTL = 15.0
SERVICES_TTL = 10.0
AGENTS_TTL = 60.0
PROCESSES_TTL = 3.0
CHECK_EVERY = 24 * 3600
SILENT_SERVICE_AFTER = 120.0  # seconds a started service may take before "does not answer" is said
LOW_DISK_GB = 10.0
LOW_DISK_SHARE = 0.05

_cache: Dict[str, Tuple[float, Any]] = {}
_cache_guard = threading.Lock()
_jobs_cache: Dict[str, Tuple[Tuple[int, int], Dict[str, Any]]] = {}
_checks_guard = threading.Lock()


def _cached(key: str, ttl: float, make: Callable[[], Any]) -> Any:
    with _cache_guard:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
    value = make()
    with _cache_guard:
        _cache[key] = (time.monotonic(), value)
    return value


def forget_cache() -> None:
    """After an action (stop, start a service) the next status reads everything anew."""
    with _cache_guard:
        _cache.clear()


def _who(by: Any) -> str:
    by = str(by or "")
    return "владелец" if by == "owner" else ("агент " + by[len("agent:"):] if by.startswith("agent:") else by)


# ---- jobs across projects ------------------------------------------------------------------------

def project_jobs(project: Dict[str, Any]) -> Dict[str, Any]:
    """Open jobs (with a live worker) and those that did not finish: failed, stopped, their worker gone.
    Recomputed only when the project's journal changed; liveness of workers is checked every time."""
    companion = Path(project["companion"])
    try:
        st = _events_file(companion).stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = (0, 0)
    key = str(companion)
    hit = _jobs_cache.get(key)
    if hit and hit[0] == stamp:
        base = hit[1]
    else:
        events = read_events(companion) if stamp != (0, 0) else []
        base = {"open": jobs.open_jobs(companion, events), "failed": failures.find(companion, events)}
        _jobs_cache[key] = (stamp, base)
    failed = failures.current(companion, base["failed"])
    items = []
    for job, status in base["open"].items():
        folder = companion / "jobs" / job
        if not jobs.worker_alive(companion, job):  # it is not running, whatever the journal says
            gone = failures.lost(companion, job)
            # it may have ended after the journal had been read here
            if gone and not (folder / failures.PUT_AWAY).is_file() and not jobs.job_state(companion, job)["finished"]:
                failed.insert(0, gone)
            continue
        manifest = _read_json(folder / "manifest.json", None) or {}
        progress = _read_json(folder / "progress.json", None) or {}
        queued = status == "queued"
        items.append({"project_id": project["id"], "project": project["name"], "job": job, "status": status,
                      "operation": jobs.title_of(manifest.get("operation")), "by": manifest.get("by"),
                      "who": _who(manifest.get("by")), "gpu": bool(manifest.get("gpu")), "since": manifest.get("at"),
                      # why it does not start yet, in words, and whether the owner may tell it not to wait
                      "waits": (progress.get("text") or None) if queued else None,
                      # how far it is, when the operation tells it, and what it says it does
                      "fraction": None if queued else progress.get("fraction"), "doing": None if queued else progress.get("text") or None,
                      "can_hurry": progress.get("waiting") in heavy.ROOM and not (folder / jobs.NO_WAIT).is_file()})
    return {"items": items, "failed": [{**f, "project_id": project["id"], "project": project["name"],
                                        "who": _who(f["by"])} for f in failed]}


def _all_jobs(projects: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int]]:
    """Of every project: the open jobs, those that did not finish (newest first) and how many of each."""
    items: List[Dict[str, Any]] = []
    failed: List[Dict[str, Any]] = []
    counts = {"queued": 0, "running": 0, "failed": 0, "waiting_gpu": 0}
    for project in projects:
        try:
            found = project_jobs(project)
        except (OSError, ValueError):
            continue
        failed += found["failed"]
        for item in found["items"]:
            items.append(item)
            counts[item["status"]] += 1
            if item["status"] == "queued" and item["gpu"]:
                counts["waiting_gpu"] += 1
    counts["failed"] = len(failed)
    return items, sorted(failed, key=lambda r: str(r["at"]), reverse=True), counts


def failed_jobs(projects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What did not finish in every project, as «Ждут меня» shows it."""
    return [{"kind": "job", "text": f"{f['operation']}: {f['why']}", **f} for f in _all_jobs(projects)[1]]


def _errands(projects: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The agents at work now, each with the project it works in."""
    active = runs.active_runs()
    by_path = {str(Path(p["companion"]).resolve()): p for p in projects} if active else {}
    out = []
    for run in active:
        project = by_path.get(str(Path(run["companion"]).resolve()), {})
        out.append({**{k: v for k, v in run.items() if k != "companion"}, "project_id": project.get("id"), "project": project.get("name")})
    return out


def _gpu_lock(projects: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    info = machine_lock.holder(jobs.GPU_LOCK)
    if not info:
        return None
    job = str(info.get("owner") or "")
    lock = {"job": job, "pid": info.get("pid"), "since": info.get("at"), "this_studio": info.get("pid") == os.getpid(),
            "project_id": None, "project": None, "operation": None, "who": None}
    if jobs.JOB_ID.match(job):
        for project in projects:
            manifest = _read_json(Path(project["companion"]) / "jobs" / job / "manifest.json", None)
            if manifest:
                lock.update(project_id=project["id"], project=project["name"],
                            operation=jobs.title_of(manifest.get("operation")), who=_who(manifest.get("by")))
                break
    return lock


# ---- agent clients ---------------------------------------------------------------------------------

def _client_titles() -> Dict[str, str]:
    try:
        runners = runs.load_catalog()["runners"].values()
    except (OSError, ValueError):
        return {}
    return {r["program"]: r.get("title") or r["program"] for r in runners if isinstance(r.get("program"), str)}


def _link(connector: str, home: Optional[Path]) -> Tuple[str, Dict[str, int]]:
    """Are BuildBible's skills installed for a connector and current: the state and the counts."""
    rows = agent_setup.skill_targets(connector, home)
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in ("same", "differs", "missing")}
    state = "connected" if rows and counts["same"] == len(rows) else \
        "stale" if counts["same"] or counts["differs"] else "not_connected"
    return state, {"total": len(rows), **counts}


def _hook_projects(connector: str, home: Optional[Path], projects: List[Dict[str, Any]]) -> List[Tuple[Optional[str], str]]:
    """(id, name) of the projects whose changes the connector's shared hook reports (the list «Подключить
    агента» keeps next to the client's settings). A companion the Studio does not list goes by its folder
    and has no id."""
    listed = _read_json(agent_setup.projects_file(connector, home), {})
    agents = listed.get("agents") if isinstance(listed, dict) else None
    known = {os.path.normcase(os.path.normpath(str(p["companion"]))): (p["id"], p["name"]) for p in projects}
    found: List[Tuple[Optional[str], str]] = []
    for rows in agents.values() if isinstance(agents, dict) else []:
        for row in rows if isinstance(rows, list) else []:
            if isinstance(row, str) and row:
                pair = known.get(os.path.normcase(os.path.normpath(row)), (None, Path(row).name))
                if pair not in found:
                    found.append(pair)
    return found


def agent_clients(home: Optional[Path] = None, projects: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Per agent program of the catalog: is it on this computer, can BuildBible connect to it, and if
    so — are BuildBible's skills installed and current and for which projects. Whether the client is
    signed in is not probed (that would mean running it or contacting its service).

    ``state``: ``absent`` | ``connected`` | ``stale`` | ``not_connected`` | ``found`` (on this
    computer, but BuildBible has no connection for it yet). A program that keeps MCP servers in its
    own settings file (``mcp``) is connected when a project's BuildBible server is written there;
    ``mcp_projects`` names those projects."""
    titles = _client_titles()
    entries = agent_clients_catalog.load(agent_setup.CLIENTS) or [
        {"id": c, "title": c, "gives": "", "connect": c, "find": {"commands": [c]}} for c in agent_setup.CLIENTS]
    connector_of = {e["id"]: e["connect"] for e in entries if "connect" in e}
    out = []
    for entry in entries:
        own = entry.get("connect")
        connector = own or connector_of.get(entry.get("shares", ""))
        found = (agent_setup.find_client(own) if own else agent_clients_catalog.find(entry)) is not None
        state, skills = _link(connector, home) if connector else ("found", None)
        mcp_ids: List[str] = []
        names = {p["id"]: p["name"] for p in projects or []}
        if "mcp" in entry and found:
            mcp_ids = agent_clients_catalog.own_servers(entry, home or agent_setup.agent_home_override())
            if not connector:
                state = "connected" if mcp_ids else "not_connected"
        hooked = _hook_projects(connector, home, projects or []) if connector and found else []
        mark = entry.get("mark") or {}
        out.append({"client": entry["id"], "title": titles.get(own, entry["title"]) if own else entry["title"],
                    "found": found, "state": state if found else "absent", "skills": skills,
                    "connector": own, "shares": entry.get("shares"), "gives": entry.get("gives", ""),
                    "note": entry.get("note"), "mcp": "mcp" in entry,
                    "mcp_projects": [names.get(pid, pid) for pid in mcp_ids], "mcp_project_ids": mcp_ids,
                    "projects": [name for _, name in hooked], "project_ids": [pid for pid, _ in hooked if pid],
                    # what «Подключить агента» takes as ``client`` for this program; None — BuildBible cannot
                    "setup": own or (entry["id"] if "mcp" in entry else None),
                    "can_remove": "mcp" in entry and not own,
                    "actors": list(entry.get("actors") or []),
                    "looks_for": list((entry.get("find") or {}).get("commands") or []),
                    "mark": agent_clients_catalog.mark_of(mark.get("file"), mark.get("color"))})
    return out


# ---- status ------------------------------------------------------------------------------------------

def status(state_dir: Path, projects: List[Dict[str, Any]]) -> Dict[str, Any]:
    state_dir = Path(state_dir)
    items, failed, counts = _all_jobs(projects)
    active_runs = _errands(projects)
    lock = _gpu_lock(projects)
    try:
        # a page of BuildBible is not something that runs: the bar counts services and programs only
        listed = _cached(f"services:{state_dir}", SERVICES_TTL,
                         lambda: [s for s in services.list_services(state_dir) if s["kind"] != "page"])
        services_error = None
    except ValueError as exc:
        listed, services_error = [], str(exc)
    checks = last_checks(state_dir)
    return {
        "at": datetime.now(timezone.utc).isoformat(),
        "busy": bool(lock or counts["running"] or active_runs),
        "gpu_lock": lock,
        "gpu": _cached("gpu", GPU_TTL, environment.gpu_memory_now),
        "gpu_load": _cached("gpu_load", GPU_TTL, environment.gpu_load_now),
        "memory": environment.memory_now(),
        "disk": environment.disk_now(state_dir),
        "disks": _cached("local_disks", DISKS_TTL, environment.local_disks_now),
        "jobs": counts,
        "running": [i for i in items if i["status"] == "running"][:10],
        "queued": [i for i in items if i["status"] == "queued"][:10],
        "failed": failed[:20],
        "runs": {"running": len(active_runs), "items": active_runs[:10]},
        "agents": _cached("agents", AGENTS_TTL, lambda: agent_clients(projects=projects)),
        "projects": [{"id": p["id"], "name": p["name"]} for p in projects],
        "services": listed,
        "services_error": services_error,
        "checks": {"at": checks.get("at"), "count": len(checks.get("findings", []))},
    }


def processes() -> Dict[str, Any]:
    """Which programs load the memory, the video memory and the video card now (``process_load``);
    measured on request (the «Видеокарта» and «Память» panels), not by ``status``."""
    out = dict(process_load.snapshot(max_age=PROCESSES_TTL))
    out["at"] = datetime.now(timezone.utc).isoformat()
    return out


# ---- stop everything -------------------------------------------------------------------------------

def stop_plan(state_dir: Path, projects: List[Dict[str, Any]]) -> Dict[str, Any]:
    """What «stop everything» would stop right now: shown to the owner before he confirms."""
    items, _, _ = _all_jobs(projects)
    active = _errands(projects)
    try:
        listed = services.list_services(Path(state_dir))
    except ValueError:
        listed = []
    return {"jobs": items, "runs": active, "gpu_lock": _gpu_lock(projects),
            "services": [{**s, "can_stop": s["started_by_us"]} for s in listed]}


def stop_all(state_dir: Path, projects: List[Dict[str, Any]], service_ids: Optional[List[str]] = None,
             wait: float = 8.0) -> Dict[str, Any]:
    """The owner stops everything BuildBible runs: jobs, agent runs, and the services he ticked."""
    state_dir = Path(state_dir)
    companions = {p["id"]: Path(p["companion"]) for p in projects}
    items, _, _ = _all_jobs(projects)
    stopped_runs = runs.stop_all("owner")
    results = []
    for item in items:
        companion = companions[item["project_id"]]
        try:
            after = jobs.cancel_job(companion, "owner", item["job"], wait=0)
            results.append({**item, "status": after["status"], "asked": bool(after.get("cancel_requested"))})
        except (jobs.Conflict, ValueError) as exc:  # it ended by itself meanwhile
            results.append({**item, "status": "ended", "asked": False, "note": str(exc)})
    deadline = time.monotonic() + wait
    for row in results:  # stop requests to other processes: give them a moment to answer
        while row["asked"] and time.monotonic() < deadline:
            status = jobs.job_state(companions[row["project_id"]], row["job"])["status"]
            if status in jobs.TERMINAL:
                row["status"] = status
                break
            time.sleep(0.1)
    for row in results:
        row["stopped"] = row["status"] in jobs.TERMINAL or row["status"] == "ended"
    lock_note = None
    lock_deadline = time.monotonic() + 3.0
    while machine_lock.holder(jobs.GPU_LOCK) and time.monotonic() < lock_deadline:
        time.sleep(0.1)  # a worker releases the lock in its own cleanup, just after its receipt
    removed_stale = machine_lock.release_stale(jobs.GPU_LOCK)
    still = _gpu_lock(projects)
    if still:
        lock_note = (f"видеокарту всё ещё держит задание {still['job']} (процесс {still['pid']}): "
                     "оно не ответило на остановку; BuildBible не завершает процессы силой")
    stopped_services = []
    known = {s["id"]: s for s in services.list_services(state_dir)} if service_ids else {}
    for ident in service_ids or []:
        if ident not in known:
            stopped_services.append({"id": ident, "stopped": False, "note": "такой службы нет"})
            continue
        try:
            done = services.stop(state_dir, ident)
            stopped_services.append({"id": ident, "title": known[ident]["title"],
                                     "stopped": done["result"] == "stopped"})
        except ValueError as exc:
            stopped_services.append({"id": ident, "title": known[ident]["title"], "stopped": False, "note": str(exc)})
    forget_cache()
    return {"jobs": results, "runs": stopped_runs, "services": stopped_services,
            "gpu_lock": {"free": still is None, "removed_stale": removed_stale, "note": lock_note}}


# ---- the daily look-over -----------------------------------------------------------------------------

def _checks_file(state_dir: Path) -> Path:
    return Path(state_dir) / "machine" / "checks.json"


def last_checks(state_dir: Path) -> Dict[str, Any]:
    data = _read_json(_checks_file(state_dir), None)
    if not isinstance(data, dict):
        return {"at": None, "findings": []}
    # a look-over made before ``failures`` kept their list also named the jobs of that day
    return {**data, "findings": [f for f in data.get("findings", []) if f.get("kind") != "job"]}


def renew_skills(state_dir: Path, client: str, home: Optional[Path] = None) -> List[str]:
    """Owner: give one agent program the current text of BuildBible's skills. A copy that differs is kept first
    (skill_base.unify brings every copy of that skill to the source); a missing one is written. Returns their names."""
    from . import skill_base  # lazy: only this button needs it
    if client not in agent_setup.CLIENTS:
        raise ValueError(f"BuildBible не умеет обновлять инструкции агента {client!r}")
    done = []
    for row in agent_setup.skill_targets(client, home):
        if row["state"] == "differs":
            skill_base.unify(state_dir, row["skill"], home=home)
        elif row["state"] == "missing":
            row["path"].parent.mkdir(parents=True, exist_ok=True)
            row["path"].write_text(row["content"], encoding="utf-8")
        else:
            continue
        done.append(row["skill"])
    left = [r["skill"] for r in agent_setup.skill_targets(client, home) if r["state"] != "same"]
    if left:
        raise ValueError("Не обновились: " + ", ".join(left))
    return done


def _hook_findings(home: Optional[Path], titles: Dict[str, str]) -> List[Dict[str, Any]]:
    found = []
    for client in agent_setup.CLIENTS:
        for path in agent_setup.hook_files(client, home):
            settings = _read_json(path, None)
            if not isinstance(settings, dict) or not isinstance(settings.get("hooks"), dict):
                continue
            said, old_scheme = set(), False
            for match, shared in agent_setup.our_hooks(settings):
                python, entry = match.group(1), match.group(2)
                served = agent_setup.hook_companions(match.group(0)) or []
                missing = [p for p in (python, entry, *served) if p and not Path(p).exists()]
                moved = entry and Path(entry).resolve() != agent_setup.ENTRY.resolve()
                old_scheme = old_scheme or not shared
                if missing or moved:
                    what = ("обращается к тому, чего больше нет: " + ", ".join(missing)) if missing else \
                        "обращается к BuildBible в другой папке, не в той, что работает сейчас"
                    said.add(f"{titles.get(client, client)} {what}")
            if old_scheme:  # one command per project, also after every tool call: slow on every machine
                said.add(f"{titles.get(client, client)} подключён к BuildBible по-старому и из-за этого работает медленнее")
            for text in sorted(said):
                found.append({"kind": "hook", "client": client, "text": text,
                              "hint": "Подключите агента заново на странице проекта: настройки запишутся по-новому."})
    return found


def run_checks(state_dir: Path, projects: List[Dict[str, Any]], home: Optional[Path] = None) -> Dict[str, Any]:
    """Look the machine over and save the findings for «Ждут меня». Repairs nothing, restarts nothing."""
    state_dir = Path(state_dir)
    findings: List[Dict[str, Any]] = []
    for project in projects:
        try:
            jobs.recover_jobs(Path(project["companion"]))  # a job whose worker is gone is not "running" any more
        except (OSError, ValueError):
            continue
    dead = machine_lock.stale(jobs.GPU_LOCK)
    if dead:
        removed = machine_lock.release_stale(jobs.GPU_LOCK)
        findings.append({"kind": "lock", "text": "Видеокарта числилась занятой, хотя работа, которая её заняла, уже "
                                                 "закончилась" + (". BuildBible это исправил" if removed else ""),
                         "hint": "Следующие задания пойдут как обычно." if removed else "Перезапустите Студию."})
    try:
        for service in services.list_services(state_dir):
            started = services.owned_since(state_dir, service["id"])
            if service["state"] == "starting" and started and time.time() - started > SILENT_SERVICE_AFTER:
                minutes = int((time.time() - started) // 60)
                findings.append({"kind": "service", "service": service["id"],
                                 "text": f"Программа «{service['title']}» запущена {minutes} мин назад, но не отвечает",
                                 "hint": "Остановите её на панели «Компьютер» вверху и запустите снова."})
        for lost in services.missing_paths(state_dir):
            findings.append({"kind": "runtime", "runtime": lost["runtime"],
                             "text": f"«{lost['title']}» не найдена на прежнем месте: {lost['path']}",
                             "hint": "Инструмент, которому она нужна, не запустится. Укажите новое место в настройках "
                                     "этого инструмента."})
    except ValueError as exc:
        findings.append({"kind": "service", "text": f"Список программ BuildBible повреждён: {exc}", "hint": ""})
    titles = _client_titles()
    for client in agent_clients(home):
        if client["state"] == "stale" and client["connector"]:  # a client that shares settings would say it twice
            findings.append({"kind": "skill", "client": client["client"], "connector": client["connector"],
                             "text": f"{client['title']} работает по старой инструкции BuildBible",
                             "hint": "Инструкция — это навыки BuildBible, которые агент читает перед работой. Новая уже "
                                     "есть на этом компьютере, её нужно передать агенту."})
    findings += _hook_findings(home, titles)
    disk = environment.disk_now(state_dir)
    if disk and disk["total_gb"] and (disk["free_gb"] < LOW_DISK_GB or disk["free_gb"] / disk["total_gb"] < LOW_DISK_SHARE):
        findings.append({"kind": "disk", "text": f"На диске {disk['drive']} заканчивается место: свободно "
                                                 f"{disk['free_gb']} ГБ из {disk['total_gb']}",
                         "hint": "Здесь лежат данные BuildBible: новые результаты могут не поместиться."})
    result = {"at": datetime.now(timezone.utc).isoformat(), "findings": findings}
    with _checks_guard:
        _write_json(_checks_file(state_dir), result)
    forget_cache()
    return result


class Watcher:
    """Runs the look-over shortly after the Studio starts and then once a day, in a background thread."""

    def __init__(self, state_dir: Path, projects: Callable[[], List[Dict[str, Any]]], first_delay: float = 5.0,
                 every: float = CHECK_EVERY):
        self.state_dir, self.projects, self.first_delay, self.every = Path(state_dir), projects, first_delay, every
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="machine-watcher", daemon=True)
            self.thread.start()

    def _loop(self) -> None:
        delay = self.first_delay
        while not self.stop_event.wait(delay):
            try:
                run_checks(self.state_dir, self.projects())
            except Exception:  # a failed look-over must not take the Studio down; the next one tries again
                pass
            delay = self.every

    def stop(self) -> None:
        self.stop_event.set()
