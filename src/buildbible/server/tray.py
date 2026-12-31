"""The installed Studio (Windows): an icon near the clock opens it, shows the access from a phone and closes it.

Closing is also asked for by name: ``python -m buildbible.desktop --stop`` sets the event of this port, and the server ends
the same careful way. That is how the installer frees the files before an update or a removal.
"""
from __future__ import annotations

import ctypes
import queue
import threading
import webbrowser
from pathlib import Path
from typing import Callable

import uvicorn

from ..snip.winapi import HotkeyTray

ICON = Path(__file__).resolve().parents[1] / "web" / "favicon.ico"
OPEN, PHONE, CLOSE = 1, 2, 3
MENU = [(OPEN, "Открыть BuildBible"), (PHONE, "Доступ с телефона"), (CLOSE, "Закрыть BuildBible")]
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateEventW.restype = kernel32.OpenEventW.restype = ctypes.c_void_p
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
kernel32.OpenEventW.argtypes = [ctypes.c_uint, ctypes.c_int, ctypes.c_wchar_p]
kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
kernel32.SetEvent.argtypes = kernel32.CloseHandle.argtypes = [ctypes.c_void_p]


def stop_event(port: int) -> str:
    return f"Local\\BuildBibleStudio-stop-{int(port)}"


def ask_to_stop(port: int) -> bool:
    """False when no installed Studio of this user listens to the request."""
    event = kernel32.OpenEventW(0x0002, False, stop_event(port))  # EVENT_MODIFY_STATE
    if not event:
        return False
    kernel32.SetEvent(event)
    kernel32.CloseHandle(event)
    return True


def confirm(text: str) -> bool:
    """Yes or no in a system window: there may be no browser open to ask in."""
    return ctypes.WinDLL("user32").MessageBoxW(None, text, "BuildBible", 0x00000004 | 0x00000030 | 0x00000100 | 0x00010000 | 0x00040000) == 6


class Tray:
    def __init__(self, server: uvicorn.Server, url: str, new_code: Callable[[], str], db_path: Path):
        self.server, self.url, self.new_code, self.db_path = server, url, new_code, Path(db_path)
        self.icon = HotkeyTray(None, MENU, tip="BuildBible", icon=str(ICON))
        self.event = kernel32.CreateEventW(None, True, False, stop_event(int(url.rsplit(":", 1)[1])))

    def start(self) -> None:
        self.icon.start()
        threading.Thread(target=self._listen, daemon=True, name="bb-tray").start()

    def stop(self) -> None:
        self.icon.stop()

    def _listen(self) -> None:
        while not self.server.should_exit:
            if self.event and kernel32.WaitForSingleObject(self.event, 0) == 0:
                self.server.should_exit = True
                return
            try:
                kind, value = self.icon.events.get(timeout=0.3)
            except queue.Empty:
                continue
            self.act(OPEN if kind == "snap" else value)

    def act(self, choice: int) -> None:
        if choice == CLOSE:
            from ..onboarding.machine_tools import running_jobs
            jobs = running_jobs(self.db_path)
            if not jobs or confirm("Студия ещё работает:\n\n" + "\n".join(jobs[:8]) + "\n\nЗакрыть её и остановить эту работу?"):
                self.server.should_exit = True
        else:
            webbrowser.open(f"{self.url}/auth/bootstrap?code={self.new_code()}" + ("#phone" if choice == PHONE else ""))
