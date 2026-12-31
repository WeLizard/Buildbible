"""Start a program so that its whole process tree can be stopped (agent runs, A.2).

The runner requires an owned tree. It never falls back to signalling a recorded PID.

* Windows: the process starts suspended, joins a Job Object with ``KILL_ON_JOB_CLOSE`` and only
  then resumes, so every child it starts is in the job from its first instruction. Stopping
  terminates the job; if the Studio itself dies, the job handle closes and the tree goes with it.
  ``taskkill /T /F`` is the fallback when a job cannot be made.
* POSIX: the process leads a new session; stopping signals the whole group (TERM, then KILL).

Nothing here takes a command from a request: callers build ``argv`` from data.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from typing import Dict, List, Optional

WINDOWS = sys.platform == "win32"

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")

    class _BasicLimit(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount",
                                                         "OtherOperationCount", "ReadTransferCount",
                                                         "WriteTransferCount", "OtherTransferCount")]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimit), ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _Accounting(ctypes.Structure):
        _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                    ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                    ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                    ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]

    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _k32.OpenJobObjectW.restype = wintypes.HANDLE
    _k32.OpenJobObjectW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                               ctypes.c_void_p]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.GetPriorityClass.argtypes = [wintypes.HANDLE]
    _k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    _ntdll.NtSetInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG]

    CREATE_SUSPENDED = 0x00000004
    CREATE_NO_WINDOW = 0x08000000
    KILL_ON_JOB_CLOSE = 0x00002000
    EXTENDED_LIMIT_INFORMATION = 9
    BASIC_ACCOUNTING_INFORMATION = 1
    QUERY_LIMITED_INFORMATION = 0x1000
    SYNCHRONIZE = 0x00100000


def stay_responsive() -> bool:
    """Give this process the usual turn at the processor, the disk and the memory; True when it has it now.

    Windows runs a scheduled task below normal, and the Studio is brought up by one: while a render took every core,
    an answer of a second and a half took two minutes. What the Studio starts stays below normal (``Tree``): the
    screens must answer while the work goes on."""
    if not WINDOWS:
        return True
    me, low = _k32.GetCurrentProcess(), (0x40, 0x4000)     # IDLE_PRIORITY_CLASS, BELOW_NORMAL_PRIORITY_CLASS
    if _k32.GetPriorityClass(me) not in low:
        return True
    raised = bool(_k32.SetPriorityClass(me, subprocess.NORMAL_PRIORITY_CLASS))
    for call, what, level in ((_ntdll.NtSetInformationProcess, 33, 2), (_k32.SetProcessInformation, 0, 5)):   # the disk; the memory
        call(me, what, ctypes.byref(wintypes.ULONG(level)), 4)
    return raised


def pid_alive(pid: int, *, started_by: Optional[float] = None) -> bool:
    """With a known deadline, ignore a Windows PID reissued after that time."""
    if pid <= 0:
        return False
    if WINDOWS:
        handle = _k32.OpenProcess(QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
        if not handle:
            return ctypes.get_last_error() != 87  # only ERROR_INVALID_PARAMETER proves no such PID
        try:
            if started_by is not None:
                times = [wintypes.FILETIME() for _ in range(4)]
                if _k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                    ticks = times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
                    if (ticks - 116444736000000000) / 10_000_000 > started_by:
                        return False
            # 259 (STILL_ACTIVE) is also a legal exit code. Only a signalled
            # process handle proves completion; access failures stay unknown.
            return _k32.WaitForSingleObject(handle, 0) != 0
        finally:
            _k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    if hasattr(os, "waitid") and hasattr(os, "WNOWAIT"):
        try:
            return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None
        except ChildProcessError:
            pass  # not our child
    try:  # a zombie is finished
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as stat:
            return stat.read().rsplit(")", 1)[-1].split()[0] != "Z"
    except OSError:
        return True


def birth_mark(pid: int) -> Optional[str]:
    """What tells this process from any other that ever has the same number: when the system began it, on a clock
    nobody moves. None when the system does not tell (the process is gone, or it is neither Windows nor Linux)."""
    if pid <= 0:
        return None
    if WINDOWS:
        handle = _k32.OpenProcess(QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if not _k32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                return None
            return str(times[0].dwHighDateTime << 32 | times[0].dwLowDateTime)
        finally:
            _k32.CloseHandle(handle)
    try:  # ticks since the computer started, and which start of the computer it was
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as boot, \
                open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as stat:
            return f"{boot.read().strip()}:{stat.read().rsplit(')', 1)[-1].split()[19]}"
    except (OSError, IndexError):
        return None


def group_empty(pgid: int) -> bool:
    """Read-only check. A dead leader alone does not establish that the group is empty."""
    if pgid <= 0:
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    if not sys.platform.startswith("linux"):
        return False
    # A container's PID 1 may never reap orphaned zombies. They cannot write.
    found = False
    try:
        for pid in os.listdir("/proc"):
            if not pid.isdecimal():
                continue
            try:
                with open(f"/proc/{pid}/stat", "rb") as f:
                    fields = f.read().rsplit(b")", 1)[-1].split()
            except (FileNotFoundError, ProcessLookupError):
                continue
            if int(fields[2]) == pgid:
                if fields[0] not in (b"Z", b"X"):
                    return False
                found = True
    except (OSError, ValueError, IndexError):
        return False
    return found


def tree_gone(pid: Optional[int], name: str) -> bool:
    """After owner loss, inspect only. Never signal a reconstructed PID or group."""
    if not pid:
        return False
    if not WINDOWS:
        return group_empty(pid)
    job = _k32.OpenJobObjectW(4, False, name)  # JOB_OBJECT_QUERY
    if not job:
        return ctypes.get_last_error() == 2 and not pid_alive(pid)  # ERROR_FILE_NOT_FOUND
    _k32.CloseHandle(job)
    return False


class Tree:
    """A started program and everything it starts."""

    def __init__(self, argv: List[str], cwd: str, env: Dict[str, str], *,
                 ownership: Optional[str] = None, stdout=subprocess.PIPE, stderr=subprocess.PIPE):
        self.job = None
        self.ownership = ownership
        kwargs: Dict = {"cwd": cwd, "env": env, "stdin": subprocess.DEVNULL if ownership else subprocess.PIPE,
                        "stdout": stdout, "stderr": stderr}
        if WINDOWS:
            self.job = self._make_job(ownership)
            if ownership and not self.job:
                raise OSError("Cannot create an exclusive process job")
            # work gives way to the screens and to whatever the owner does himself
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
            kwargs["creationflags"] = flags | (CREATE_SUSPENDED if self.job else 0)
        else:
            kwargs["start_new_session"] = True
        try:
            self.proc = subprocess.Popen(argv, **kwargs)
            if WINDOWS and self.job:
                handle = int(self.proc._handle)  # type: ignore[attr-defined]
                if not _k32.AssignProcessToJobObject(self.job, handle):
                    if ownership:
                        raise ctypes.WinError(ctypes.get_last_error())
                    self.close()
                if _ntdll.NtResumeProcess(handle) < 0:
                    raise OSError("Cannot resume suspended process")
        except BaseException:
            self.close()
            if hasattr(self, "proc"):
                self.proc.kill()
                self.proc.wait()
            raise

    @property
    def pid(self) -> int:
        return self.proc.pid

    @staticmethod
    def _make_job(name=None):
        job = _k32.CreateJobObjectW(None, name)
        if not job:
            return None
        if name and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            _k32.CloseHandle(job)
            return None
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE
        if not _k32.SetInformationJobObject(job, EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)):
            _k32.CloseHandle(job)
            return None
        return job

    def active(self) -> Optional[int]:
        """How many processes of the tree still run (Windows job only; None when unknown)."""
        if not (WINDOWS and self.job):
            return None
        acc = _Accounting()
        if not _k32.QueryInformationJobObject(self.job, BASIC_ACCOUNTING_INFORMATION, ctypes.byref(acc),
                                              ctypes.sizeof(acc), None):
            return None
        return int(acc.ActiveProcesses)

    def leader_exited(self) -> bool:
        """Keep the POSIX leader waitable until the last group signal, pinning its ID."""
        if WINDOWS or self.proc.returncode is not None or not hasattr(os, "WNOWAIT"):
            return self.proc.poll() is not None
        return os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None

    def finished(self) -> bool:
        """A successful launcher can leave a worker writing the requested output."""
        if not self.leader_exited():
            return False
        if WINDOWS:
            return self.active() == 0
        if not sys.platform.startswith("linux"):
            # Without /proc even the dead leader makes killpg(0) succeed.
            # Once reaped, only observe the group, never signal it by ID.
            self.proc.wait()
        return group_empty(self.pid)

    def _stop_group(self, grace: float) -> bool:
        if self.proc.returncode is not None:
            return group_empty(self.pid)  # already reaped: no more authority to signal
        for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 2.0)):
            try:
                if hasattr(os, "WNOWAIT"):
                    self.leader_exited()  # ECHILD if another waiter has reaped our leader
                elif self.proc.poll() is not None:
                    return group_empty(self.pid)
                os.killpg(self.pid, sig)
            except ProcessLookupError:
                break
            except (ChildProcessError, PermissionError):
                return False
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                if self.leader_exited() and group_empty(self.pid):
                    self.proc.wait()
                    return True
                time.sleep(0.03)
        try:
            self.proc.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            return False
        return group_empty(self.pid)

    def kill(self, grace: float = 5.0) -> bool:
        """Stop the whole tree. True only when the started process has really ended."""
        if self.ownership and not WINDOWS:
            return self._stop_group(grace)
        if WINDOWS:
            if self.job:
                _k32.TerminateJobObject(self.job, 1)
            elif self.ownership:
                return False
            elif self.proc.poll() is None:
                subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True,
                               creationflags=CREATE_NO_WINDOW)
        else:
            for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 2.0)):
                try:
                    os.killpg(self.proc.pid, sig)
                except (ProcessLookupError, PermissionError):
                    break
                deadline = time.monotonic() + wait
                while time.monotonic() < deadline and self.proc.poll() is None:
                    time.sleep(0.05)
                if self.proc.poll() is not None:
                    break
        try:
            self.proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            return False
        if WINDOWS and self.job:  # children of the tree too, not only the started process
            deadline = time.monotonic() + grace
            while self.active() != 0 and time.monotonic() < deadline:
                time.sleep(0.05)
            return self.active() == 0
        return True

    def close(self) -> None:
        """Release the job handle. With KILL_ON_JOB_CLOSE anything still in the job ends here."""
        if WINDOWS and self.job:
            _k32.CloseHandle(self.job)
            self.job = None


def run_output(argv: List[str], timeout: float = 5.0, cwd: Optional[str] = None) -> Optional[str]:
    """A short read-only probe (a tool's version, a counter): its standard output, or None when the
    program is missing, fails or does not answer in ``timeout`` seconds (its tree is stopped then)."""
    # communicate() can reap the leader before a child closes the pipe. Keep
    # the group identity until all writers exit or the timeout stops them.
    try:
        with tempfile.TemporaryFile() as out:
            tree = Tree([str(a) for a in argv], cwd or os.getcwd(), dict(os.environ),
                        ownership="bb-probe-" + uuid.uuid4().hex, stdout=out, stderr=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + timeout
                while not tree.finished():
                    if time.monotonic() >= deadline:
                        return None
                    time.sleep(0.02)
                if tree.proc.wait() != 0:
                    return None
                out.seek(0)
                return out.read().decode("utf-8", "replace").strip()
            finally:
                try:
                    # On Windows a leader that has ended does not end its worker, and closing the job does not wait for it.
                    if WINDOWS or tree.proc.returncode is None:
                        tree.kill(grace=1.0)
                finally:
                    tree.close()
    except OSError:
        return None
