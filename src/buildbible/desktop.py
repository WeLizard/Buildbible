"""BuildBible as an installed program (Windows): what the Start menu entry runs, with no console window.

    pythonw -m buildbible.desktop            start the Studio, or open it when it already runs
    pythonw -m buildbible.desktop --stop     close it and wait until it is gone
    pythonw -m buildbible.desktop --stop --all    also what agents started from this copy (an update, a removal)
    pythonw -m buildbible.desktop --forget-agents    take this copy out of the settings of agents (a removal)
    pythonw -m buildbible.desktop --move-data FOLDER    close the Studio, copy its data there and open it again

This process only starts the Studio with a hidden console, waits for its answer and leaves; the Studio then lives with an
icon near the clock (``server/tray.py``). Everything the Studio starts shares the hidden console, so no window ever pops
up. What it says goes to ``logs/studio.log`` of the data folder; if it did not start, a window tells why.
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

from .server.reach import studio_is_running
from .storage.db import get_default_db_path

HIDDEN_CONSOLE = 0x00000200 | 0x08000000  # a console of its own that is not shown (see onboarding/services.py)
LOG_LIMIT = 2_000_000


def tell(text: str) -> None:
    if os.name == "nt":
        import ctypes
        ctypes.WinDLL("user32").MessageBoxW(None, text, "BuildBible", 0x00000030 | 0x00010000)
    else:
        print(text, file=sys.stderr)


def environment() -> Dict[str, str]:
    """Another Python of this computer must not mix its packages in."""
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP")}
    return {**env, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "PYTHONNOUSERSITE": "1"}


def port_taken(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def log_file(state: Path) -> Path:
    log = state / "logs" / "studio.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        if log.stat().st_size > LOG_LIMIT:
            log.replace(log.with_name("studio.previous.log"))
    except OSError:
        pass  # no log yet, or the running Studio holds it
    return log


def start(port: int, extra: List[str], wait: float = 120.0) -> int:
    url, state = f"http://127.0.0.1:{port}", get_default_db_path().parent
    running = studio_is_running(url)
    if not running and port_taken(port):
        tell(f"Адрес {url} занят другой программой, поэтому BuildBible не запустилась.\n\nЗакройте ту программу и запустите BuildBible снова.")
        return 1
    log = log_file(state)
    python = Path(sys.executable).with_name("python.exe") if os.name == "nt" else Path(sys.executable)
    with open(log, "ab") as out:
        child = subprocess.Popen([str(python), "-m", "buildbible.server.launcher", "--port", str(port), *([] if running or os.name != "nt" else ["--desktop"]), *extra],
                                 cwd=state, env=environment(), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, close_fds=True,
                                 **({"creationflags": HIDDEN_CONSOLE} if os.name == "nt" else {"start_new_session": True}))
    until = time.monotonic() + wait
    while time.monotonic() < until:
        code = child.poll()
        if code is not None:
            if code == 0 and running:
                return 0  # the running Studio signed the browser in
            tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-12:]
            tell("BuildBible не запустилась.\n\n" + "\n".join(line[:200] for line in tail) + f"\n\nВесь журнал: {log}")
            return 1
        if not running and studio_is_running(url):
            return 0
        time.sleep(0.3)
    tell(f"BuildBible не ответила за {int(wait)} секунд. Журнал: {log}")
    return 1


def stop(port: int, wait: float = 25.0) -> int:
    """0 when nothing of it runs any more."""
    from .server.tray import ask_to_stop
    if not ask_to_stop(port):
        return 0
    until = time.monotonic() + wait
    while time.monotonic() < until:
        if not port_taken(port):
            time.sleep(1.5)  # the server is gone; its process closes the files
            return 0
        time.sleep(0.3)
    return 1


def installed() -> Optional[Path]:
    """The folder of the installed program (``python`` and ``app`` side by side), None for a checkout or a venv."""
    home = Path(sys.prefix).resolve().parent
    return home if Path(__file__).resolve().is_relative_to(home / "app") else None


def others_of_this_copy() -> List[int]:
    """Processes that run the Python of the installed program: servers that agents started, helpers of the Studio."""
    home = installed()
    if os.name != "nt" or home is None:
        return []
    import ctypes
    from .snip.winapi import _exe_of
    pids, size = (ctypes.c_uint32 * 16384)(), ctypes.c_uint32()
    ctypes.WinDLL("kernel32").K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(size))
    folder = os.path.normcase(str(home / "python")) + os.sep
    return [pid for pid in pids[:size.value // 4] if pid and pid != os.getpid() and os.path.normcase(_exe_of(pid) or "").startswith(folder)]


def stop_all(port: int, wait: float = 10.0) -> int:
    """The Studio is asked to close, the rest is ended: a file in use can be neither replaced nor removed."""
    left = stop(port)
    until = time.monotonic() + wait
    while others_of_this_copy():
        for pid in others_of_this_copy():
            try:
                os.kill(pid, 15)
            except OSError:
                pass  # it has ended by itself
        if time.monotonic() > until:
            return 1
        time.sleep(0.3)
    return left


def move_data(port: int, folder: Path) -> int:
    """Whatever happens, the Studio opens again: on the new place, or on the old one with the reason on its page."""
    from .onboarding import first_steps
    here = get_default_db_path().parent
    if stop_all(port):
        first_steps._put(here, move_failed="Перенести не получилось: Студия не закрылась. Всё осталось на прежнем месте.")
        return 1
    failed = 0
    try:
        first_steps.move_data(here, folder)
    except OSError:
        failed = 1
    return start(port, ["--no-browser"]) or failed


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="BuildBible Studio as an installed program")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--stop", action="store_true", help="close the running Studio")
    parser.add_argument("--all", action="store_true", help="with --stop: also end what agents started from this copy")
    parser.add_argument("--forget-agents", action="store_true", help="take this copy out of the settings of agents")
    parser.add_argument("--move-data", type=Path, metavar="FOLDER", help="close the Studio, copy its data there and open it again")
    args, extra = parser.parse_known_args(argv)
    if args.forget_agents:
        from .onboarding.farewell import forget_agents
        return 1 if forget_agents()["failed"] else 0
    if args.stop:
        return stop_all(args.port) if args.all else stop(args.port)
    if args.move_data:
        return move_data(args.port, args.move_data)
    return start(args.port, extra)


if __name__ == "__main__":
    raise SystemExit(main())
