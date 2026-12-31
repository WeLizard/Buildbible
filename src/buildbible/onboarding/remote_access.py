"""Access to the Studio from a phone away from home: a way out (a tunnel, a domain, the owner's server) and the
separate entrance for a phone behind it.

The ways are data (``catalog/remote_ways.json``): what a way is in plain words, who sees the address, its price,
the program it needs, how that program is found and started, and how its address is learnt. Nothing here names a
program. The choice lives in the state folder (``remote-access.json``).

Switching on starts two programs, both owned by the Studio and gone with it (``proctree.Tree``):

1. the way's program, pointed at the phone entrance's loopback port (none for «the address is ready»);
2. the phone entrance itself — ``launcher --mobile-listener`` on that port with the learnt HTTPS address.

Only the phone entrance faces outside; the Studio's own port is never handed to a tunnel. When either program ends,
the other is stopped too and the state says why.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import programs
from .proctree import Tree

CATALOG = Path(__file__).resolve().parents[3] / "catalog" / "remote_ways.json"
STATE_FILE = "remote-access.json"
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_TEXT = ("title", "about", "who_sees", "address", "install", "phone_needs", "price", "license", "site", "terms")


def validate(data: Any) -> List[str]:
    """What is wrong with a catalog of ways (empty when it is fine)."""
    if not isinstance(data, dict) or not isinstance(data.get("ways"), list):
        return ["the catalog holds a list «ways»"]
    problems: List[str] = []
    seen = set()
    for way in data["ways"]:
        ident = way.get("id") if isinstance(way, dict) else None
        if not isinstance(ident, str) or not re.fullmatch(r"[a-z][a-z0-9-]{1,40}", ident) or ident in seen:
            problems.append(f"bad or repeated id: {ident!r}")
            continue
        seen.add(ident)
        for key in _TEXT:
            if not isinstance(way.get(key), str):
                problems.append(f"{ident}: {key} is text")
        if not isinstance(way.get("steady"), bool):
            problems.append(f"{ident}: steady is true or false")
        fields = way.get("fields", [])
        names = {"port"}
        for field in fields if isinstance(fields, list) else [None]:
            if not isinstance(field, dict) or not re.fullmatch(r"[a-z_]{2,20}", str(field.get("id"))):
                problems.append(f"{ident}: a field has an id")
                continue
            try:
                pattern = re.compile(field.get("pattern", ""))
            except re.error:
                problems.append(f"{ident}: field {field['id']} has a bad pattern")
                continue
            if not field.get("pattern", "").startswith("^") or not field["pattern"].endswith("$"):
                problems.append(f"{ident}: field {field['id']} pattern is anchored with ^ and $")
            if pattern.match("-x") or pattern.match(""):
                # A value starting with «-» would become an option of the program.
                problems.append(f"{ident}: field {field['id']} lets an option or nothing through")
            names.add(field["id"])
        run = way.get("run")
        if run is not None:
            if not isinstance(run, list) or not all(isinstance(a, str) for a in run):
                problems.append(f"{ident}: run is a list of arguments")
            elif "find" not in way:
                problems.append(f"{ident}: a way that runs a program says how to find it")
            else:
                problems += programs.find_problems(ident, way["find"])
                for arg in run:
                    for name in PLACEHOLDER.findall(arg):
                        if name not in names:
                            problems.append(f"{ident}: run uses unknown {{{name}}}")
        source = way.get("address_from")
        if not isinstance(source, dict) or len(source) != 1 or not set(source) <= {"output", "template"}:
            problems.append(f"{ident}: address_from is «output» (a pattern) or «template»")
        elif "output" in source:
            if run is None:
                problems.append(f"{ident}: an address read from the output needs a program")
            try:
                re.compile(source["output"])
            except (re.error, TypeError):
                problems.append(f"{ident}: address_from.output is a pattern")
        elif any(name not in names for name in PLACEHOLDER.findall(str(source["template"]))):
            problems.append(f"{ident}: address_from.template uses an unknown field")
    return problems


def load(path: Path = CATALOG) -> Dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    problems = validate(data)
    if problems:
        raise ValueError("; ".join(problems))
    return data


def _fill(template: str, values: Dict[str, str]) -> str:
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], template)


class RemoteAccess:
    """The owner's way to reach the Studio from a phone. One per Studio; thread safe.

    ``on_origin(origin or None)`` tells the Studio the phone entrance's address as soon as it answers, and None when
    it is off — the Studio's pairing window then mints QR codes for it without a restart."""

    def __init__(self, state_dir: Path, *, catalog: Path = CATALOG, env: Optional[Dict[str, str]] = None,
                 python: str = sys.executable, on_origin: Callable[[Optional[str]], None] = lambda origin: None,
                 address_wait: float = 60.0, listener_wait: float = 40.0):
        self.state_dir = Path(state_dir)
        self.catalog_path = Path(catalog)
        self.env = dict(os.environ) if env is None else dict(env)
        self.python = python
        self.on_origin = on_origin
        self.address_wait = address_wait
        self.listener_wait = listener_wait
        self._lock = threading.RLock()
        self._run_id = 0
        self._trees: List[Tree] = []
        self._output: deque = deque(maxlen=40)
        self._state: Dict[str, Any] = {"phase": "off", "address": None, "message": None, "since": None}

    # ---- the saved choice ---------------------------------------------------------------------------------
    @property
    def _file(self) -> Path:
        return self.state_dir / STATE_FILE

    def settings(self) -> Dict[str, Any]:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        return {"way": data.get("way"), "fields": data.get("fields") or {}, "enabled": bool(data.get("enabled")),
                "autostart": bool(data.get("autostart")), "port": data.get("port")}

    def _save(self, **changes) -> Dict[str, Any]:
        data = {**self.settings(), **changes}
        self.state_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self._file)
        return data

    def ways(self) -> List[Dict[str, Any]]:
        return load(self.catalog_path)["ways"]

    def _way(self, ident: str) -> Dict[str, Any]:
        for way in self.ways():
            if way["id"] == ident:
                return way
        raise KeyError(ident)

    def _program(self, way: Dict[str, Any]) -> Optional[str]:
        return programs.find(way, env=self.env) if way.get("run") is not None else None

    # ---- what the window shows ----------------------------------------------------------------------------
    def overview(self) -> Dict[str, Any]:
        saved = self.settings()
        ways = []
        for way in self.ways():
            needs_program = way.get("run") is not None
            path = self._program(way) if needs_program else None
            ways.append({**{key: way.get(key) for key in _TEXT + ("steady", "limits", "fields", "server_setup")},
                         "id": way["id"], "needs_program": needs_program, "installed": bool(path) or not needs_program})
        with self._lock:
            state = dict(self._state)
            output = list(self._output)
        return {"ways": ways, "choice": {"way": saved["way"], "fields": saved["fields"]},
                "enabled": saved["enabled"], "autostart": saved["autostart"], "port": saved["port"],
                "state": state, "output": output[-8:] if state["phase"] == "failed" else []}

    # ---- switching -----------------------------------------------------------------------------------------
    def check_fields(self, way: Dict[str, Any], fields: Dict[str, Any]) -> Dict[str, str]:
        clean: Dict[str, str] = {}
        for field in way.get("fields", []):
            value = str((fields or {}).get(field["id"], "")).strip()
            if field["id"] in ("domain", "address"):
                value = value.lower().rstrip("/")
            if not re.fullmatch(field["pattern"], value):
                raise ValueError(f"Проверьте поле «{field['label']}». {field.get('hint', '')}".strip())
            clean[field["id"]] = value
        return clean

    def enable(self, ident: str, fields: Dict[str, Any], autostart: Optional[bool] = None) -> Dict[str, Any]:
        try:
            way = self._way(ident)
        except KeyError:
            raise ValueError("Такого способа нет") from None
        clean = self.check_fields(way, fields)
        if way.get("run") is not None and not self._program(way):
            raise ValueError(f"Программа для способа «{way['title']}» не найдена на этом компьютере. {way['install']}")
        changes: Dict[str, Any] = {"way": ident, "fields": clean, "enabled": True}
        if autostart is not None:
            changes["autostart"] = bool(autostart)
        self._save(**changes)
        self.start()
        return self.overview()

    def set_autostart(self, on: bool) -> Dict[str, Any]:
        self._save(autostart=bool(on))
        return self.overview()

    def disable(self) -> Dict[str, Any]:
        self._save(enabled=False)
        self._stop("off", None)
        return self.overview()

    def start_saved(self) -> None:
        """At the Studio's start: switch on what the owner asked to switch on together with it."""
        saved = self.settings()
        if saved["enabled"] and saved["autostart"] and saved["way"]:
            try:
                self._way(saved["way"])
            except KeyError:
                return
            self.start()

    def shutdown(self) -> None:
        """The Studio closes: stop the programs, keep the choice."""
        self._stop("off", None)

    def start(self) -> None:
        """Start (or restart) the saved way in the background; ``overview()['state']`` follows it."""
        with self._lock:
            self._stop_trees()
            self._run_id += 1
            run_id = self._run_id
            self._output.clear()
            self._set("starting", None, "Доступ включается…")
        self.on_origin(None)
        threading.Thread(target=self._run, args=(run_id,), name="remote-access", daemon=True).start()

    # ---- the work ------------------------------------------------------------------------------------------
    def _set(self, phase: str, address: Optional[str], message: Optional[str]) -> None:
        self._state = {"phase": phase, "address": address, "message": message,
                       "since": time.strftime("%Y-%m-%dT%H:%M:%S")}

    def _current(self, run_id: int) -> bool:
        return run_id == self._run_id

    def _stop_trees(self) -> None:
        trees, self._trees = self._trees, []
        for tree in trees:
            try:
                tree.kill(grace=3.0)
            except OSError:
                pass
            finally:
                tree.close()

    def _stop(self, phase: str, message: Optional[str], run_id: Optional[int] = None) -> None:
        with self._lock:
            if run_id is not None and not self._current(run_id):
                return
            self._run_id += 1
            self._stop_trees()
            self._set(phase, None, message)
        self.on_origin(None)

    def _fail(self, run_id: int, message: str) -> None:
        self._stop("failed", message, run_id)

    def _spawn(self, argv: List[str], env: Dict[str, str], name: str) -> Tree:
        tree = Tree(argv, str(self.state_dir), env, ownership=f"bb-remote-{name}-{uuid.uuid4().hex}",
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        threading.Thread(target=self._read, args=(tree, name), daemon=True).start()
        return tree

    def _read(self, tree: Tree, name: str) -> None:
        stream = tree.proc.stdout
        if stream is None:
            return
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                with self._lock:
                    self._output.append(f"{name}: {line[:300]}")

    def _run(self, run_id: int) -> None:
        try:
            self._start(run_id)
        except Exception as exc:  # the window must say what happened instead of hanging in «starting»
            self._fail(run_id, f"Не удалось включить: {exc}")

    def _start(self, run_id: int) -> None:
        from ..server.mobile_device import free_loopback_port, validate_origin

        saved = self.settings()
        way = self._way(saved["way"])
        port = free_loopback_port(saved.get("port"))
        if port != saved.get("port"):
            self._save(port=port)
        values = {**saved["fields"], "port": str(port)}
        tunnel: Optional[Tree] = None
        if way.get("run") is not None:
            program = self._program(way)
            if not program:
                return self._fail(run_id, f"Программа для способа «{way['title']}» не найдена. {way['install']}")
            with self._lock:
                if not self._current(run_id):
                    return
                tunnel = self._spawn([program] + [_fill(arg, values) for arg in way["run"]], dict(self.env), "туннель")
                self._trees.append(tunnel)
        source = way["address_from"]
        if "template" in source:
            address = _fill(source["template"], values)
        else:
            address = self._wait_address(run_id, tunnel, re.compile(source["output"]))
            if address is None:
                return
        try:
            origin = validate_origin(address)
        except ValueError as exc:
            return self._fail(run_id, f"Неподходящий адрес {address}: {exc}")
        # The entrance runs the same code as this Studio, wherever another copy of the package is installed.
        package_root = str(Path(__file__).resolve().parents[2])
        path = [package_root] + [p for p in self.env.get("PYTHONPATH", "").split(os.pathsep) if p]
        env = {**self.env, "BUILDBIBLE_STATE_DIR": str(self.state_dir), "PYTHONUNBUFFERED": "1",
               "PYTHONPATH": os.pathsep.join(path)}
        argv = [self.python, "-m", "buildbible.server.launcher", "--mobile-listener", "--port", str(port),
                "--mobile-origin", origin]
        with self._lock:
            if not self._current(run_id):
                return
            listener = self._spawn(argv, env, "вход для телефона")
            self._trees.append(listener)
            self._set("starting", origin, "Жду, пока ответит вход для телефона…")
        if not self._wait_listener(run_id, listener, port, origin):
            return
        with self._lock:
            if not self._current(run_id):
                return
            self._set("on", origin, None)
        self.on_origin(origin)
        watched = [(listener, "Вход для телефона остановился")]
        if tunnel is not None:
            watched.insert(0, (tunnel, "Программа туннеля остановилась"))
        self._watch(run_id, watched)

    def _wait_address(self, run_id: int, tunnel: Optional[Tree], pattern) -> Optional[str]:
        deadline = time.monotonic() + self.address_wait
        while time.monotonic() < deadline:
            if not self._current(run_id):
                return None
            with self._lock:
                for line in self._output:
                    found = pattern.search(line)
                    if found:
                        return found.group(0)
            if tunnel is not None and tunnel.finished():
                self._fail(run_id, "Программа туннеля остановилась, не дав адреса. Её последние строки — ниже.")
                return None
            time.sleep(0.1)
        self._fail(run_id, "Программа туннеля не сообщила адрес за отведённое время.")
        return None

    def _wait_listener(self, run_id: int, listener: Tree, port: int, origin: str) -> bool:
        host = origin.split("://", 1)[1]
        deadline = time.monotonic() + self.listener_wait
        while time.monotonic() < deadline:
            if not self._current(run_id):
                return False
            if listener.finished():
                self._fail(run_id, "Вход для телефона не запустился. Его последние строки — ниже.")
                return False
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                conn.request("GET", "/api/health", headers={"Host": host})
                ok = conn.getresponse().status == 200
                conn.close()
                if ok:
                    return True
            except OSError:
                pass
            time.sleep(0.2)
        self._fail(run_id, "Вход для телефона не ответил за отведённое время.")
        return False

    def _watch(self, run_id: int, watched) -> None:
        while self._current(run_id):
            for tree, what in watched:
                if tree.finished():
                    return self._fail(run_id, f"{what}: доступ с телефона выключен. "
                                              "Нажмите «Включить», чтобы попробовать снова.")
            time.sleep(0.5)
