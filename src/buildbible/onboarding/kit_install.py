"""Connecting the tools of a project: what its wizard put together becomes usable with one button (V-149, BB-43).

``needs`` sorts what a project needs onto shelves; here one item of a shelf is really connected, each kind in its
own way:

* a program, a page or a service: it appears on the project's page (the owner's registry, ``services``);
* skills or a server of the catalog that are not here yet: installed for the agents of this project by the pinned
  recipe of ``catalog/starter.json``. Skills are copied from exactly the recorded commit; a server is started and
  asked before any settings are touched, so one that does not answer changes nothing;
* what this computer has for every project already (a section of BuildBible, a skill, a server, a command):
  nothing to change. It is checked and written into the project's kit, so that agents learn of it.

Then the item is asked whether it works, and the answer is kept as it was given: ``ok`` is true, false, or None when
there is nobody to ask. The kit lies in the companion (``studio/kit.json``) with the steps made for each item;
``disconnect`` takes back exactly these. Skills and some servers are shared by all projects of the computer, so
``<state>/machine/installed.json`` remembers which projects asked for each: it goes away with the last of them. A
folder or a server that BuildBible did not put there, or that was changed since, is never overwritten or removed.

Settings can be changed past BuildBible. Connecting such an item again makes only what is missing: steps that still
stand are carried over, and a failure takes back only what this press has done.

Only the owner connects (the Studio's button). Nothing arrives from outside but the id of an item that the
project's own shelves hold; commands and addresses come from the catalog alone.
"""
from __future__ import annotations

import hashlib
import json
import locale
import os
import re
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from . import agent_clients, agent_setup as setup, catalog, services, toolbelt
from .changes import _read_json, _record, _write_json, source_path
from .proctree import Tree

SCHEMA = "bb.kit/1"
KIT = Path("studio") / "kit.json"
SHARED = Path("machine") / "installed.json"
MARKER = ".buildbible-source.json"
START_TIMEOUT = 150.0  # the first start of a server downloads its package
ASK_TIMEOUT = 40.0
FETCH_TIMEOUT = 180
MAX_FILES, MAX_BYTES = 2000, 50 * 1024 * 1024
RUNNABLE = {".py", ".sh", ".js", ".mjs", ".cjs", ".ts", ".ps1", ".bat", ".cmd", ".exe", ".dll", ".rb", ".pl"}

Checked = Tuple[Optional[bool], str]
_ONE = threading.Lock()  # settings of the clients and the lists below are changed by one request at a time


class Failed(ValueError):
    """The item could not be connected; the text is for the owner."""


@dataclass
class _Place:
    """Where an item is connected: the project, this computer and the agents that work on the project."""
    state_dir: Path
    companion: Path
    project: str
    product: Path
    home: Optional[Path]
    clients: List[str]
    titles: Dict[str, str]
    servers: Dict[str, set]  # client -> names of the servers it has for this project
    recipes: List[Dict[str, Any]]  # what the catalog can install and the owner has not refused
    notes: List[str] = field(default_factory=list)
    kept: List[Dict[str, Any]] = field(default_factory=list)  # steps of an earlier press that still stand

    def keeps(self, **step: Any) -> bool:
        return any(all(s.get(k) == v for k, v in step.items()) for s in self.kept)

    def named(self, clients: Iterable[str]) -> str:
        return ", ".join(self.titles.get(c, c) for c in clients)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _look(state_dir: Path, companion: Path, home: Optional[Path], rows: Iterable[Dict[str, Any]]) -> _Place:
    companion = Path(companion).resolve()
    home = home or setup.agent_home_override()
    project = str(_read_json(companion / ".buildbible" / "project.json", {}).get("id") or "")
    titles = {e["id"]: e.get("title") or e["id"] for e in agent_clients.load(setup.CLIENTS)}
    seen = toolbelt.inventory(companion, None, home)["clients"]
    own = setup._server_name(project)
    servers = {c["client"]: {m["name"] for m in c["mcp"]} for c in seen}
    mine = [c for c, names in servers.items() if own in names]  # the agents this project is connected to
    refused = {r["id"] for r in rows if r.get("decision") == "not_needed"}
    recipes = [c for c in catalog.load_catalog().get("candidates", []) if c.get("install") and f"candidate:{c['id']}" not in refused]
    return _Place(Path(state_dir), companion, project, source_path(companion, "product"), home,
                  mine or [c for c in setup.CLIENTS if setup.find_client(c)], titles, servers, recipes)


# ---- what is kept -----------------------------------------------------------------------------------

def _kit(companion: Path) -> Dict[str, Any]:
    data = _read_json(Path(companion) / KIT, None)
    if data is None and (Path(companion) / KIT).is_file():
        raise Failed("Список подключённых инструментов проекта повреждён: studio/kit.json не читается")
    tools = data.get("tools") if isinstance(data, dict) else None
    return {"schema": SCHEMA, "tools": tools if isinstance(tools, dict) else {}}


def _strict(path: Path, what: str) -> Dict[str, Any]:
    """A JSON file that must not be taken for an empty one when it cannot be read."""
    data = _read_json(path, None)
    if data is None and path.is_file() or data is not None and not isinstance(data, dict):
        raise Failed(f"{what}: файл {path.name} не читается")
    return data or {}


def _shared(state_dir: Path) -> Dict[str, Any]:
    """Things put on this computer for several projects: key -> who asked for it and, for a server, how it was written."""
    return _strict(Path(state_dir) / SHARED, "Список общих инструментов компьютера повреждён")


def _join_shared(place: _Place, key: str, sha: Optional[str] = None) -> None:
    data = _shared(place.state_dir)
    entry = data.get(key) or {}
    data[key] = {"projects": sorted({*entry.get("projects", []), place.project}), "sha": sha or entry.get("sha")}
    _write_json(place.state_dir / SHARED, data)


def _others(place: _Place, key: str) -> List[str]:
    return [p for p in (_shared(place.state_dir).get(key) or {}).get("projects", []) if p != place.project]


def _leave_shared(place: _Place, key: str, everybody: bool = False) -> None:
    """The project no longer needs a shared thing (``everybody``: the thing itself is gone)."""
    data = _shared(place.state_dir)
    if key not in data:
        return
    left = [] if everybody else _others(place, key)
    if left:
        data[key]["projects"] = left
    else:
        del data[key]
    _write_json(place.state_dir / SHARED, data)


def release(state_dir: Path, project: str) -> None:
    """A project taken off the list holds nothing any more. What it shared stays known as BuildBible's own, so the
    next project that needs it can take it over and later take it away."""
    with _ONE:
        try:
            data = _shared(state_dir)
        except Failed:
            return  # a broken list must not keep the project here; connecting tells about it
        held = [e for e in data.values() if project in e.get("projects", [])]
        for entry in held:
            entry["projects"].remove(project)
        if held:
            _write_json(Path(state_dir) / SHARED, data)


def connected(companion: Path) -> Dict[str, str]:
    """Every registry id that the project's kit covers -> the id of its item: a candidate that was installed
    shows up in the registry as the skills or the server it brought."""
    covered: Dict[str, str] = {}
    try:
        tools = _kit(companion)["tools"]
    except Failed:
        return {}
    for ref, entry in tools.items():
        for other in [ref, *entry.get("gives", [])]:
            covered[other] = ref
    return covered


# ---- programs, pages, services ----------------------------------------------------------------------

def _entries(place: _Place, row: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """The owner's records of this program (a catalog program may have several) or of this service."""
    live = services.registered(place.state_dir)
    if row["kind"] == "service":
        ident = row["id"].partition(":")[2]
        return {ident: live[ident]} if ident in live else {}
    return {i: s for i, s in live.items() if s.get("catalog") == row.get("catalog_id")}


def _on_page(place: _Place, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return next((s for s in _entries(place, row).values()
                 if not s.get("projects") or place.project in s["projects"]), None)


def _join_program(place: _Place, row: Dict[str, Any], steps: List[Dict[str, Any]]) -> None:
    if _on_page(place, row):
        return
    ready = next((i for i, s in _entries(place, row).items() if services.bindable(s)), None)
    made = ready is None
    if ready is not None:
        services.bind(place.state_dir, ready, place.project)
    elif row["kind"] == "service":
        raise Failed(f"«{row['title']}» запускается для одного проекта: для другого нужна своя запись")
    else:
        taken = (services._load(place.state_dir).get("services") or {})
        ready = row["catalog_id"]
        if ready in taken:  # an entry that is started for its own project: this one gets its own
            ready = re.sub(r"[^A-Za-z0-9_-]", "-", f"{ready}-{place.project}")[:64]
        services.add_from_catalog(place.state_dir, ready, row["catalog_id"], place.project)
    steps.append({"do": "entry", "id": ready, "made": made})


def _check_program(place: _Place, row: Dict[str, Any], entry: Dict[str, Any]) -> Checked:
    spec = _on_page(place, row)
    if spec is None:
        return False, "на странице проекта её нет"
    if spec["kind"] == "page":
        return True, "открывается в BuildBible"
    gone = services.missing_path(spec)
    if spec["kind"] == "service" and services.probe(spec["health_url"]):
        return True, "запущена и отвечает"
    if gone:
        return False, f"нет на диске: {gone}"
    return True, "на месте, запускается со страницы проекта"


# ---- what everybody on this computer has already -----------------------------------------------------

def _who_has_skill(place: _Place, name: str) -> List[str]:
    have = {c for c, root, _ in toolbelt.user_skill_roots(place.home) if (root / name / "SKILL.md").is_file()}
    have |= {s["client"] for s in toolbelt.plugin_skills(place.home) if s["name"] == name}
    return sorted(have)


def _who_has_server(place: _Place, name: str) -> Dict[str, str]:
    """Client -> the name it knows the server by (one that came with a plugin has a longer name)."""
    return {**{client: name for client, names in place.servers.items() if name in names},
            **{r["client"]: f"plugin:{r['plugin']}:{name}" if r.get("plugin") else name
               for r in toolbelt.user_mcp(place.home) if r["name"] == name}}


def _who(place: _Place, row: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """Agents of the project that have the skill or the server, and those that do not."""
    name = row["id"].partition(":")[2]
    have = _who_has_skill(place, name) if row["kind"] == "skill" else _who_has_server(place, name)
    return [c for c in place.clients if c in have], [c for c in place.clients if c not in have]


def _recipe_for(place: _Place, row: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], List[str], List[str]]:
    """The catalog's recipe for the agents that lack what another one has: ``(candidate, agents, folders of the
    skill)``. A server of the first client is there for one project only, so this is how the next project gets it."""
    kind, name = row["kind"], row["id"].partition(":")[2]
    if kind not in ("skill", "mcp"):
        return None, [], []
    lack = [c for c in _who(place, row)[1] if kind == "mcp" or setup.skill_folder(c, place.home) is not None]
    for cand in place.recipes if lack else []:
        paths = [p for p in cand["install"].get("skills", []) if kind == "skill" and Path(p).name == name]
        if paths or kind == "mcp" and cand["install"].get("mcp", {}).get("name") == name:
            return cand, lack, paths
    return None, [], []


def _lacking(place: _Place, lack: List[str]) -> str:
    return f". Нет у: {place.named(lack)}" if lack else ""


def _join_ready(place: _Place, row: Dict[str, Any], steps: List[Dict[str, Any]]) -> None:
    """Only the agents that lack it get it, when the catalog knows how. A thing BuildBible once put here for another
    project is kept for this one too."""
    name = row["id"].partition(":")[2]
    have = _who(place, row)[0] if row["kind"] in ("skill", "mcp") else []
    cand, lack, paths = _recipe_for(place, row)
    if cand is not None:
        _install_skills(place, cand, steps, lack, paths) if paths else _install_server(place, cand, steps, lack)
    held = _shared(place.state_dir)
    for client in have:
        if row["kind"] == "mcp":
            _share_server(place, client, name, held, steps)
        else:
            base = setup.skill_folder(client, place.home)
            path = str(base / name) if base is not None else ""
            if path and _skill_key(base / name) in held and not place.keeps(do="skill", path=path):
                _join_shared(place, _skill_key(base / name))
                steps.append({"do": "skill", "client": client, "path": path})


def _check_ready(place: _Place, row: Dict[str, Any], entry: Dict[str, Any]) -> Checked:
    kind, name = row["kind"], row["id"].partition(":")[2]
    if kind == "tool":
        from . import jobs  # lazy: jobs loads the extensions
        jobs.load_operations(place.state_dir)
        tool = next((t for t in jobs.describe_tools(every=True) if t["id"] == name), None)
        if tool is None:
            return False, "такого раздела в BuildBible больше нет"
        return (False, str(tool["problem"])) if tool["problem"] else (True, "раздел BuildBible готов")
    if kind == "command":
        return (True, "установлена") if shutil.which(name) else (False, "не найдена на этом компьютере")
    if kind == "skill":
        have, lack = _who(place, row)
        return (True, f"есть у: {place.named(have)}{_lacking(place, lack)}") if have else (False, "у агентов этого проекта навыка нет")
    if kind == "mcp":
        have, lack = _who(place, row)
        if not have:
            return False, "у агентов этого проекта сервера нет"
        known = _who_has_server(place, name)
        answers = {c: _ask_server(place, c, known[c]) for c in have}
        ok, said = _together(place, answers)
        return ok, said + _lacking(place, lack)
    return True, "есть на этом компьютере"


def _together(place: _Place, answers: Dict[str, Checked]) -> Checked:
    """Several agents asked about one thing: it works when none of them says no and at least one says yes."""
    said = ". ".join(f"{place.titles.get(c, c)}: {words}" for c, (_, words) in answers.items())
    oks = [ok for ok, _ in answers.values()]
    return (False if False in oks else True if True in oks else None), said


# ---- servers ----------------------------------------------------------------------------------------

def _server_key(client: str, name: str) -> str:
    return f"server:{client}:{name}"


def _written_server(place: _Place, client: str, name: str) -> Optional[str]:
    """The server as the client keeps it, as a fingerprint of the whole record: to know later that it is still the one
    BuildBible wrote. Its environment may hold the owner's keys, so the record itself is neither returned nor kept.
    None: there is none. Settings that cannot be read are an error, not an empty list."""
    raw: Any = None
    home, codex_home, _ = setup.client_homes(place.home)
    if client == "claude":
        folders = _strict(home / ".claude.json", "Настройки агента").get("projects") or {}
        mine = [v for k, v in folders.items() if toolbelt._norm(k) == toolbelt._norm(place.product) and isinstance(v, dict)]
        raw = next((v["mcpServers"][name] for v in mine if name in (v.get("mcpServers") or {})), None)
    elif client == "codex":
        raw = _codex_servers(codex_home).get(name)
    else:
        entry = next((e for e in setup.mcp_clients() if e["id"] == client), None)
        path = agent_clients.mcp_file(entry, place.home) if entry else None
        if entry and path:
            raw = agent_clients.mcp_servers(entry, agent_clients.read_mcp(path)).get(name)
    return None if raw is None else hashlib.sha256(json.dumps(raw, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def _codex_servers(codex_home: Path) -> Dict[str, Any]:
    path = codex_home / "config.toml"
    if not path.is_file():
        return {}
    try:
        found = tomllib.loads(path.read_text(encoding="utf-8")).get("mcp_servers")
    except (OSError, ValueError) as exc:
        raise Failed(f"Настройки агента: файл {path.name} не читается") from exc
    return found if isinstance(found, dict) else {}


def _share_server(place: _Place, client: str, name: str, held: Dict[str, Any], steps: List[Dict[str, Any]]) -> bool:
    """A server BuildBible has put into this client's common settings for another project is used by this one too."""
    key = _server_key(client, name)
    if key not in held:
        return False
    if not place.keeps(do="server", client=client, name=name):
        _join_shared(place, key)
        steps.append({"do": "server", "client": client, "name": name, "sha": held[key].get("sha")})
    return True


def _runnable(recipe: Dict[str, Any]) -> Dict[str, Any]:
    """The catalog's server as this system starts it: a launcher that is a script needs the command shell."""
    found = shutil.which(recipe["command"])
    if found is None:
        raise Failed(f"Нужна программа «{recipe['command']}», а на этом компьютере её нет")
    if os.name == "nt" and found.lower().endswith((".cmd", ".bat")):
        return {"command": "cmd", "args": ["/c", recipe["command"], *recipe["args"]]}
    return {"command": recipe["command"], "args": list(recipe["args"])}


async def _handshake(server: Dict[str, Any], cwd: str, log: Any, timeout: float) -> int:
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=server["command"], args=[str(a) for a in server.get("args") or []],
                                   env=server.get("env") or None, cwd=cwd)
    with anyio.fail_after(timeout):
        async with stdio_client(params, errlog=log) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return len((await session.list_tools()).tools)


def _start_and_ask(server: Dict[str, Any], timeout: float, *, words: bool) -> Checked:
    """Start a server the way a client does, ask what it can do, stop it. ``words``: tell what it printed when it
    fails; not for the owner's own servers, which may print their keys."""
    import anyio
    with tempfile.TemporaryDirectory(prefix="bb-ask-", ignore_cleanup_errors=True) as cwd:
        said = Path(cwd) / "said.txt"
        with open(said, "w", encoding="utf-8") as log:
            try:
                return True, f"отвечает, инструментов: {anyio.run(_handshake, server, cwd, log, timeout)}"
            except FileNotFoundError:
                return False, f"не запустился: нет программы «{Path(server['command']).name}»"
            except Exception as exc:  # whatever the server does wrong, the owner reads one line about it
                why = f"не ответил за {int(timeout)} с" if isinstance(exc, TimeoutError) else "не ответил"
        raw = said.read_bytes() if words else b""
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:  # a program of this system may print in the system's own code page
            # asked of the system itself: Python in its UTF-8 mode names UTF-8 whatever the system has
            text = raw.decode("mbcs" if os.name == "nt" else locale.getpreferredencoding(False), "replace")
        # Python writes the letters its code page does not have as \\u0434: they are given back as letters
        text = re.sub(r"\\u([0-9a-f]{4})", lambda m: chr(int(m[1], 16)) if chr(int(m[1], 16)).isalpha() else m[0], text)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return False, why + (f": {lines[-1][:200]}" if lines else "")


def _ask_server(place: _Place, client: str, name: str) -> Checked:
    """Does the client know the server and does it answer?"""
    ok, said = setup.sees_server(client, name, place.product, place.home)
    if ok is not True:
        return ok, said
    if client != "codex":
        return True, "отвечает"
    spec = _codex_servers(setup.client_homes(place.home)[1]).get(name) or {}
    if not isinstance(spec.get("command"), str):
        return None, "сервер в сети, ответ проверит сам клиент"
    return _start_and_ask({"command": spec["command"], "args": spec.get("args") or [], "env": spec.get("env")}, ASK_TIMEOUT, words=False)


def _change_settings(place: _Place, client: str, name: str, server: Optional[Dict[str, Any]]) -> None:
    home, codex_home, explicit = setup.client_homes(place.home)
    action = setup.server_action(client, name, server, place.product, place.home)
    result = setup.apply({"actions": [action], "home": str(home) if explicit else None, "codex_home": str(codex_home)})[0]
    if result["status"].startswith("нужно выполнить"):
        raise Failed(f"{place.titles.get(client, client)}: программа не найдена, изменить её настройки некому")
    if result["status"] == "ошибка":
        raise Failed(f"{place.titles.get(client, client)}: {(result.get('output') or 'настройки не изменились').splitlines()[0][:200]}")


def _install_server(place: _Place, cand: Dict[str, Any], steps: List[Dict[str, Any]], clients: List[str]) -> None:
    recipe = cand["install"]["mcp"]
    name = recipe["name"]
    held = _shared(place.state_dir)
    here, todo = [], []
    for client in clients:
        there = _written_server(place, client, name) is not None or name in place.servers.get(client, set())
        if not place.keeps(do="server", client=client, name=name):
            (here if there else todo).append(client)
    if todo:
        server = _runnable(recipe)
        ok, said = _start_and_ask(server, START_TIMEOUT, words=True)
        if not ok:
            raise Failed(f"Сервер {said}. Настройки агентов не менялись")
        for client in todo:
            _change_settings(place, client, name, server)
            step = {"do": "server", "client": client, "name": name, "sha": None}
            steps.append(step)
            step["sha"] = _written_server(place, client, name)
            if client not in setup.PROJECT_SCOPED:
                _join_shared(place, _server_key(client, name), step["sha"])
    for client in here:
        if not _share_server(place, client, name, held, steps):
            place.notes.append(f"{place.titles.get(client, client)}: сервер «{name}» уже есть, оставлен прежний")


def _undo_server(place: _Place, step: Dict[str, Any], left: List[str]) -> None:
    client, name = step["client"], step["name"]
    who, key = place.titles.get(client, client), _server_key(client, name)
    now = _written_server(place, client, name)
    if now is not None:
        if _others(place, key):
            left.append(f"{who}: сервер «{name}» нужен и другим проектам, он оставлен")
        elif step["sha"] is not None and now != step["sha"]:
            left.append(f"{who}: сервер «{name}» изменён после подключения, он оставлен")
        else:
            _change_settings(place, client, name, None)
    _leave_shared(place, key)


# ---- skills -----------------------------------------------------------------------------------------

def _skill_key(folder: Path) -> str:
    return f"skill:{toolbelt._norm(folder)}"


def _fingerprint(folder: Path) -> str:
    """What the folder holds, without BuildBible's own mark. Links are refused: they lead out of the skill."""
    digest, files, size = hashlib.sha256(), 0, 0
    for path in sorted(folder.rglob("*"), key=lambda p: p.relative_to(folder).as_posix()):
        rel = path.relative_to(folder).as_posix()
        if path.is_symlink():
            raise Failed(f"В навыке «{folder.name}» есть ссылка на другую папку ({rel}): такой не ставлю")
        if not path.is_file() or rel == MARKER or "__pycache__" in path.relative_to(folder).parts:
            continue  # Python leaves its cache where a script of the skill was run: that is not the owner's change
        data = path.read_bytes()
        files, size = files + 1, size + len(data)
        if files > MAX_FILES or size > MAX_BYTES:
            raise Failed(f"Навык «{folder.name}» слишком большой: больше {MAX_FILES} файлов или {MAX_BYTES // 2 ** 20} МБ")
        digest.update(f"{rel}\0{len(data)}\0".encode("utf-8") + data)
    return digest.hexdigest()


def _mark_of(folder: Path) -> Dict[str, Any]:
    data = _read_json(folder / MARKER, {})
    return data if isinstance(data, dict) else {}


def _git(args: List[str], cwd: Path) -> str:
    """Git without questions, windows, hooks and passwords: the sources are public and pinned."""
    git = shutil.which("git")
    if git is None:
        raise Failed("Нужна программа git, а на этом компьютере её нет")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", LC_ALL="C")
    safe = [f"core.hooksPath={os.devnull}", "credential.helper=", "core.symlinks=false", "core.autocrlf=false", "protocol.ext.allow=never"]
    tree = Tree([git, *(x for s in safe for x in ("-c", s)), *args], str(cwd), env)
    try:
        out, err = tree.proc.communicate(b"", timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Failed(f"Источник не ответил за {FETCH_TIMEOUT // 60} мин") from None
    finally:
        tree.kill(grace=1.0)
        tree.close()
    if tree.proc.returncode != 0:
        told = (err or out).decode("utf-8", "replace").strip().splitlines()
        raise Failed(told[-1][:300] if told else "git не ответил")
    return out.decode("utf-8", "replace").strip()


def _fetch(source: str, commit: str, paths: List[str], into: Path) -> Path:
    """The named folders of a repository at exactly one commit, without its history."""
    into.mkdir()
    _git(["init", "-q"], into)
    _git(["remote", "add", "origin", source], into)
    try:
        _git(["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", commit], into)
    except Failed as exc:
        raise Failed(f"Из источника не получить закреплённую версию {commit[:12]}: {exc}") from exc
    if _git(["rev-parse", "FETCH_HEAD^{commit}"], into) != commit:
        raise Failed(f"Источник отдал не ту версию, что закреплена ({commit[:12]}): не ставлю")
    # The files themselves arrive now, and only those of the named folders: a plain checkout of paths does not
    # fetch what the filter above has left out.
    _git(["sparse-checkout", "set", "--no-cone", *(f"/{p}/" for p in paths)], into)
    try:
        _git(["checkout", "-q", "--detach", commit], into)
    except Failed as exc:
        raise Failed(f"Файлы закреплённой версии не скачались: {exc}") from exc
    gone = [p for p in paths if not (into / p).is_dir()]
    if gone:
        raise Failed(f"В закреплённой версии нет нужных папок: {', '.join(gone)}")
    return into


def _beside(folder: Path) -> "tempfile.TemporaryDirectory[str]":
    """A temporary place on the same disk as the folder really is, so that whole folders are moved at once."""
    return tempfile.TemporaryDirectory(prefix=".bb-skill-", dir=Path(os.path.realpath(folder.parent)).parent, ignore_cleanup_errors=True)


def _put_skill(place: _Place, client: str, target: Path, source: Path, cand: Dict[str, Any], rel: str,
               steps: List[Dict[str, Any]]) -> None:
    who, mark = place.titles.get(client, client), _mark_of(target)
    if target.exists():
        if mark.get("candidate") != cand["id"]:
            place.notes.append(f"{who}: навык «{target.name}» у вас уже свой, он не тронут")
            return
        if mark.get("commit") != cand["commit"] and _fingerprint(target) != mark.get("sha256"):
            place.notes.append(f"{who}: навык «{target.name}» изменён вами, оставлен ваш вариант")
            return
    if not target.exists() or mark.get("commit") != cand["commit"]:
        if not (source / "SKILL.md").is_file():
            raise Failed(f"В папке {rel} нет SKILL.md: это не навык")
        sha = _fingerprint(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        with _beside(target) as tmp:
            fresh, old = Path(tmp) / target.name, Path(tmp) / "old"
            shutil.copytree(source, fresh)
            _write_json(fresh / MARKER, {"candidate": cand["id"], "source": cand["source"], "commit": cand["commit"], "path": rel,
                                         "license": cand.get("license"), "sha256": sha, "installed_at": _now()})
            if target.exists():
                os.replace(target, old)
            try:
                os.replace(fresh, target)
            except OSError:
                if old.exists():
                    os.replace(old, target)
                raise
    _join_shared(place, _skill_key(target))
    steps.append({"do": "skill", "client": client, "path": str(target)})


def _install_skills(place: _Place, cand: Dict[str, Any], steps: List[Dict[str, Any]], clients: List[str], paths: List[str]) -> None:
    targets = [(client, base / Path(rel).name, rel) for client in clients
               for base in [setup.skill_folder(client, place.home)] if base is not None for rel in paths]
    targets = [t for t in targets if not place.keeps(do="skill", path=str(t[1]))]
    marks = {target: _mark_of(target) for _, target, _ in targets}
    wanted = sorted({rel for _, target, rel in targets if not target.exists()
                     or marks[target].get("candidate") == cand["id"] and marks[target].get("commit") != cand["commit"]})
    with tempfile.TemporaryDirectory(prefix="bb-skills-", ignore_cleanup_errors=True) as tmp:
        root = _fetch(cand["source"], cand["commit"], wanted, Path(tmp) / "source") if wanted else Path(tmp)
        for client, target, rel in targets:
            _put_skill(place, client, target, root / rel, cand, rel, steps)
    if not steps and not place.kept:
        raise Failed("Ставить нечего. " + ". ".join(place.notes))


def _undo_skill(place: _Place, step: Dict[str, Any], left: List[str]) -> None:
    folder = Path(step["path"])
    who, key = place.titles.get(step["client"], step["client"]), _skill_key(folder)
    if folder.is_dir():
        if _others(place, key):
            left.append(f"{who}: навык «{folder.name}» нужен и другим проектам, он оставлен")
        elif _mark_of(folder).get("sha256") != _fingerprint(folder):
            left.append(f"{who}: навык «{folder.name}» изменён после установки, папка оставлена")
        else:
            with _beside(folder) as tmp:
                try:
                    os.replace(folder, Path(tmp) / folder.name)  # moved whole or not at all
                except OSError as exc:
                    raise Failed(f"{who}: папка навыка «{folder.name}» занята, закройте агента и повторите") from exc
    _leave_shared(place, key)


def _really(path: Any) -> str:
    """The file behind the links: a client names a skill by its real place, whatever way leads to it."""
    return toolbelt._norm(os.path.realpath(path))


def _check_skills(place: _Place, entry: Dict[str, Any]) -> Checked:
    answers: Dict[str, Checked] = {}
    by_client: Dict[str, List[Path]] = {}
    for step in entry["steps"]:
        if step["do"] == "skill":
            by_client.setdefault(step["client"], []).append(Path(step["path"]))
    for client, folders in by_client.items():
        gone = [f.name for f in folders if not (f / "SKILL.md").is_file()]
        if gone:
            answers[client] = False, f"пропали навыки: {', '.join(gone)}"
            continue
        listed = setup.listed_skills(place.product, place.home) if client == "codex" else None
        if listed is None:
            answers[client] = True, f"навыки на месте: {len(folders)}"
            continue
        seen = {_really(p) for p in listed}
        hidden = [f.name for f in folders if _really(f / "SKILL.md") not in seen]
        answers[client] = (False, f"не видит навыки: {', '.join(hidden)}") if hidden else (True, f"видит навыки: {len(folders)}")
    return _together(place, answers) if answers else (None, "проверять нечего")


# ---- candidates of the catalog ----------------------------------------------------------------------

def _candidate(row: Dict[str, Any]) -> Dict[str, Any]:
    ident = row["id"].partition(":")[2]
    return next((c for c in catalog.load_catalog().get("candidates", []) if c.get("id") == ident), {})


def _join_candidate(place: _Place, row: Dict[str, Any], steps: List[Dict[str, Any]]) -> None:
    cand = _candidate(row)
    if "skills" in cand["install"]:
        _install_skills(place, cand, steps, place.clients, cand["install"]["skills"])
    else:
        _install_server(place, cand, steps, place.clients)


def _check_candidate(place: _Place, row: Dict[str, Any], entry: Dict[str, Any]) -> Checked:
    if any(s["do"] == "skill" for s in entry["steps"]):
        return _check_skills(place, entry)
    name = (_candidate(row).get("install") or {}).get("mcp", {}).get("name") or next((s["name"] for s in entry["steps"] if s["do"] == "server"), "")
    if not place.clients or not name:
        return None, "спросить некого"
    return _together(place, {c: _ask_server(place, c, name) for c in place.clients})


def _gives(row: Dict[str, Any]) -> List[str]:
    install = _candidate(row).get("install") or {} if row["kind"] == "candidate" else {}
    if "skills" in install:
        return [f"skill:{Path(p).name}" for p in install["skills"]]
    return [f"mcp:{install['mcp']['name']}"] if "mcp" in install else []


# ---- one item ---------------------------------------------------------------------------------------

JOIN = {"program": _join_program, "page": _join_program, "service": _join_program, "candidate": _join_candidate}
CHECK = {"program": _check_program, "page": _check_program, "service": _check_program, "candidate": _check_candidate}


def _undo_entry(place: _Place, step: Dict[str, Any], left: List[str]) -> None:
    spec = services.registered(place.state_dir).get(step["id"])
    if not spec or place.project not in (spec.get("projects") or []):
        return
    if spec["projects"] == [place.project] and not step["made"]:  # the record goes away with its last project
        left.append(f"«{spec['title']}» осталась на странице проекта: её запись сделали вы, других проектов у неё нет")
    else:
        services.unbind(place.state_dir, step["id"], place.project)


UNDO = {"entry": _undo_entry, "server": _undo_server, "skill": _undo_skill}


def _plan(place: _Place, item: Dict[str, Any], row: Optional[Dict[str, Any]]) -> Tuple[List[str], Optional[str]]:
    """What connecting would change, in the owner's words, and what stands in the way."""
    if row is None:
        return [], "на этом компьютере его больше нет"
    kind = row["kind"]
    if kind in ("program", "page", "service"):
        return ["уже на странице проекта" if _on_page(place, row) else "появится на странице проекта"], None
    if kind == "tool":
        return ["раздел BuildBible, ставить нечего"], None
    if kind in ("skill", "mcp"):
        have, lack = _who(place, row)
        cand, todo, paths = _recipe_for(place, row)
        lines = [f"уже есть у: {place.named(have)}"] if have else []
        if cand is None:
            return ([f"{lines[0]}{_lacking(place, lack)}"], None) if have else (
                [], "у агентов этого проекта его нет" if place.clients else "это для ИИ-помощника, а к проекту он ещё не подключён")
        lines += [f"добавит: {_whom(place, todo, bool(paths))}", *_origin(cand)]
        return lines, _needs_program(cand)
    if kind != "candidate":
        return ["уже установлено"], None
    cand = _candidate(row)
    install = cand.get("install")
    if not install or item["how"] == "site":
        return ["ставится своим установщиком"], "ставится своим установщиком"
    if not place.clients:
        return [], "сначала подключите к проекту агента"
    if not place.product.is_dir():
        return [], "папка проекта недоступна"
    if "skills" in install:
        clients = [c for c in place.clients if setup.skill_folder(c, place.home) is not None]
        if not clients:
            return [], f"{place.named(place.clients)}: навыки туда не поставить"
        names = ", ".join(Path(p).name for p in install["skills"])
        return [f"скопирует навыков: {len(install['skills'])}", f"кому: {_whom(place, clients, True)}",
                f"навыки: {names}", *_origin(cand)], _needs_program(cand)
    return [f"добавит агентам сервер «{install['mcp']['name']}»", f"кому: {_whom(place, place.clients, False)}", *_origin(cand)], _needs_program(cand)


def _whom(place: _Place, clients: List[str], skills: bool) -> str:
    here = [c for c in clients if c in setup.PROJECT_SCOPED and not skills]
    wide = [c for c in clients if c not in here]
    return ", ".join([*([f"{place.named(here)} только в этом проекте"] if here else []), *([f"{place.named(wide)} во всех проектах"] if wide else [])])


def _origin(cand: Dict[str, Any]) -> List[str]:
    """Where it comes from and what exactly: the pinned version of the sources or the command with its version."""
    recipe = cand["install"].get("mcp")
    if recipe:
        return [f"запускается так: {recipe['command']} {' '.join(recipe['args'])}"]
    return [f"откуда: {cand['source'].partition('://')[2] or cand['source']}, версия {cand['commit'][:12]}"]


def _needs_program(cand: Dict[str, Any]) -> Optional[str]:
    program = cand["install"].get("mcp", {}).get("command", "git")
    return None if shutil.which(program) else f"нужна программа «{program}»"


def _step_stands(place: _Place, step: Dict[str, Any]) -> bool:
    if step["do"] == "entry":
        spec = services.registered(place.state_dir).get(step["id"])
        return spec is not None and (not spec.get("projects") or place.project in spec["projects"])
    if step["do"] == "skill":
        return Path(step["path"]).is_dir()
    return step["name"] in place.servers.get(step["client"], set())


def _stands(place: _Place, entry: Dict[str, Any]) -> bool:
    """Are the steps made for the item still there? Settings can be changed past BuildBible."""
    return all(_step_stands(place, step) for step in entry["steps"])


def _shown(place: _Place, item: Dict[str, Any], row: Optional[Dict[str, Any]], entry: Optional[Dict[str, Any]],
           group: str, ticked: bool = True) -> Dict[str, Any]:
    out = {k: item.get(k) for k in ("ref", "tool", "for", "kind", "kind_title", "about", "why", "how", "site", "license", "others", "unfit")}
    out.update(group=group, ticked=ticked, on=False, does=[], problem=None)
    if entry is not None and _stands(place, entry):
        out.update(on=True, check=entry.get("check"), notes=entry.get("notes") or [], changed=bool(entry["steps"]),
                   scripts=entry.get("scripts") or [])
        return out
    does, problem = _plan(place, item, row)
    out.update(does=does, problem=problem, lost=entry is not None)
    cand = None if row is None else _candidate(row) if row["kind"] == "candidate" else _recipe_for(place, row)[0]
    if cand:
        out.update(runs=cand.get("runs"), warning=cand.get("notes"), leaves=bool(cand.get("data_leaves_machine")))
    return out


def overview(state_dir: Path, companion: Path, shelves: Dict[str, List[Dict[str, Any]]], rows: Iterable[Dict[str, Any]], *,
             take: Iterable[str] = (), home: Optional[Path] = None) -> Dict[str, Any]:
    """The project's tools with what is connected, what connecting would change and what is in the way. Only looks."""
    by = {r["id"]: r for r in rows}
    place = _look(state_dir, companion, home, by.values())
    tools = _kit(companion)["tools"]
    covered = connected(companion)
    take = set(take)
    items, shown = [], set()
    for group, shelf in (("need", "connect"), ("need", "get"), ("handy", "handy")):
        for item in shelves.get(shelf, []):
            ref = covered.get(item["ref"], item["ref"])
            if ref in shown:
                continue
            shown.add(ref)
            entry = tools.get(ref)
            if ref != item["ref"]:  # the registry already names what the item brought
                item = {**entry["item"], "for": item["for"] or entry["item"].get("for")}
            items.append(_shown(place, item, by.get(ref), entry, group, group == "need" or item["ref"] in take))
    for ref, entry in tools.items():
        if ref not in shown:  # connected for an earlier answer: still here, may be taken back
            items.append(_shown(place, entry["item"], by.get(ref), entry, "earlier"))
    return {"project": place.project, "agents": place.named(place.clients), "items": items,
            "gaps": shelves.get("gaps", [])}


def _find_item(companion: Path, shelves: Dict[str, List[Dict[str, Any]]], ref: str) -> Tuple[Dict[str, Any], str]:
    for group, shelf in (("need", "connect"), ("need", "get"), ("handy", "handy")):
        for item in shelves.get(shelf, []):
            if item["ref"] == ref:
                return item, group
    entry = _kit(companion)["tools"].get(ref)
    if entry is None:
        raise Failed("Этого инструмента нет среди нужных проекту: откройте настройки проекта и отметьте, что в нём есть")
    return entry["item"], "earlier"


def _take_back(place: _Place, steps: List[Dict[str, Any]], left: List[str]) -> List[str]:
    """Undo steps, last first. ``steps`` keeps what could not be undone; returns why."""
    errors = []
    for step in reversed(list(steps)):
        try:
            UNDO[step["do"]](place, step, left)
            steps.remove(step)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            errors.append(str(exc))
    return errors


def connect(state_dir: Path, companion: Path, ref: str, shelves: Dict[str, List[Dict[str, Any]]], rows: Iterable[Dict[str, Any]], *,
            home: Optional[Path] = None) -> Dict[str, Any]:
    """Connect one item and ask whether it works; an item that is connected already is only asked again."""
    rows = list(rows)
    row = next((r for r in rows if r["id"] == ref), None)
    with _ONE:
        place = _look(state_dir, companion, home, rows)
        item, group = _find_item(companion, shelves, ref)
        kit = _kit(companion)
        entry = kit["tools"].get(ref)
        if entry is None or not _stands(place, entry):
            earlier = entry["steps"] if entry else []
            place.kept = [s for s in earlier if _step_stands(place, s)]
            does, problem = _plan(place, item, row)
            if problem or row is None:
                raise Failed(f"{item['tool']}: {problem}")
            steps: List[Dict[str, Any]] = []
            try:
                for step in earlier:
                    if step not in place.kept:
                        _forget(place, step)
                JOIN.get(row["kind"], _join_ready)(place, row, steps)
                entry = {"item": {k: v for k, v in item.items() if k not in ("from", "status", "status_title", "connected")},
                         "steps": [*place.kept, *steps], "gives": _gives(row), "at": _now(), "notes": list(place.notes)}
                entry["scripts"] = _scripts(entry["steps"])
                after = _look(state_dir, companion, home, rows)  # the agents' settings have just changed
                if not _stands(after, entry):
                    raise Failed("изменения записаны, но в настройках агента их не видно")
                _write_json(place.companion / KIT, {**kit, "tools": {**kit["tools"], ref: entry}})
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                trouble = _take_back(place, steps, [])
                raise Failed(f"{item['tool']}: {exc}" + (f". Вернуть как было удалось не всё: {'. '.join(trouble)}" if trouble else "")) from exc
            kit["tools"][ref] = entry
            place = after
            if steps:
                _record(place.companion, "owner", "kit_connected", ref, f"Подключён инструмент «{item['tool']}»: {'; '.join(does)}",
                        used_for=item.get("for") or None)
        if row is None:
            ok, said = False, "на этом компьютере его больше нет"
        else:
            try:
                ok, said = CHECK.get(row["kind"], _check_ready)(place, row, entry)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                ok, said = False, str(exc)
        entry["check"] = {"ok": ok, "said": said, "at": _now()}
        _write_json(place.companion / KIT, kit)
        return _shown(place, item, row, entry, group)


def _forget(place: _Place, step: Dict[str, Any]) -> None:
    """What was removed past BuildBible is nobody's any more. Settings that only cannot be read are not «removed»."""
    if step["do"] == "server":
        _written_server(place, step["client"], step["name"])
        _leave_shared(place, _server_key(step["client"], step["name"]), everybody=True)
    elif step["do"] == "skill":
        _leave_shared(place, _skill_key(Path(step["path"])), everybody=True)


def _scripts(steps: List[Dict[str, Any]]) -> List[str]:
    """Files of the installed skills that can be run: the owner sees what he let in."""
    found = set()
    for step in steps:
        if step["do"] == "skill":
            folder = Path(step["path"])
            found |= {f"{folder.name}/{p.relative_to(folder).as_posix()}" for p in folder.rglob("*") if p.suffix.lower() in RUNNABLE}
    return sorted(found)[:100]


def disconnect(state_dir: Path, companion: Path, ref: str, shelves: Dict[str, List[Dict[str, Any]]], rows: Iterable[Dict[str, Any]], *,
               home: Optional[Path] = None) -> Dict[str, Any]:
    """Take back what ``connect`` did for this item. ``left`` tells what stays and why."""
    rows = list(rows)
    row = next((r for r in rows if r["id"] == ref), None)
    with _ONE:
        place = _look(state_dir, companion, home, rows)
        kit = _kit(companion)
        entry = kit["tools"].get(ref)
        if entry is None:
            raise Failed("Этот инструмент не подключён")
        changed, left = bool(entry["steps"]), []
        errors = _take_back(place, entry["steps"], left)
        if errors:
            _write_json(place.companion / KIT, kit)
            raise Failed(f"{entry['item']['tool']}: отключить удалось не всё. {'. '.join(errors)}")
        del kit["tools"][ref]
        _write_json(place.companion / KIT, kit)
        if changed:
            _record(place.companion, "owner", "kit_disconnected", ref,
                    f"Отключён инструмент «{entry['item']['tool']}»" + (f". Осталось: {'; '.join(left)}" if left else ""))
        try:
            item, group = _find_item(companion, shelves, ref)
        except Failed:
            return {"item": None, "left": left}
        return {"item": _shown(_look(state_dir, companion, home, rows), item, row, None, group), "left": left}


def listed(companion: Path) -> List[Dict[str, Any]]:
    """The connected tools for an agent's brief."""
    try:
        tools = _kit(companion)["tools"]
    except Failed:
        return []
    return [{"tool": e["item"].get("tool"), "kind": e["item"].get("kind_title") or "", "for": list(e["item"].get("for") or []),
             "ok": (e.get("check") or {}).get("ok")} for e in tools.values()]


def summary(companion: Path, shelves: Dict[str, List[Dict[str, Any]]], take: Iterable[str] = ()) -> Dict[str, int]:
    """How many of the tools the owner chose are connected, from what is written down: for the project's page."""
    take, covered = set(take), connected(companion)
    chosen = {i["ref"] for i in [*shelves.get("connect", []), *shelves.get("get", []),
                                 *(h for h in shelves.get("handy", []) if h["ref"] in take)] if i.get("how") != "site"}
    done = {r for r in chosen if r in covered}
    silent = sum(1 for t in listed(companion) if t["ok"] is False)
    return {"chosen": len(chosen), "connected": len(done), "silent": silent}
