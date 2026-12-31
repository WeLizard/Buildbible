"""Process execution and lifecycle utilities (cross-platform PID checks and termination)."""
from __future__ import annotations

import os
from ..onboarding.proctree import pid_alive


def is_process_running(pid: int) -> bool:
    """Inspect liveness without reaping another caller's child."""
    return pid_alive(pid)


def terminate_process(pid: int) -> bool:
    """Terminates a process by PID."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        PROCESS_TERMINATE = 0x0001
        handle = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
        if not handle:
            return False
        res = kernel32.TerminateProcess(handle, 1)
        kernel32.CloseHandle(handle)
        return bool(res)
    else:
        import signal
        try:
            os.kill(pid, signal.SIGTERM)
            return True
        except OSError:
            return False
