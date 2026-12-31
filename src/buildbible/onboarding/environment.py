"""The scripted half of ``buildbible init``: what this machine can run.

Facts only, no judgement: operating system, memory, disk, GPUs, developer tools
and installed agent clients. Tool scouting later matches candidate requirements
(local models included) against this profile with ``fits`` so the owner is only
offered what the hardware can actually carry (docs/VISION.md, requirements 10-11).
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = "buildbible.environment/1"

# Command-line tools that matter for setting projects up. Presence only.
DEV_TOOLS = ["git", "python3", "python", "node", "npm", "uv", "docker", "ollama", "nvcc", "cmake"]
# Agent clients and their per-user configuration directories.
AGENT_CLIENTS = {
    "claude": [".claude"],
    "codex": [".codex"],
    "gemini": [".gemini"],
    "cursor-agent": [".cursor"],
    "aider": [],
    "opencode": [".config/opencode"],
}
# Hardware tiers by usable accelerator memory, GB. Local models and tools state
# requirements in the same units, so the tier is only a label for people.
TIERS = [(24, "gpu_large"), (12, "gpu_medium"), (6, "gpu_small")]


def _run(cmd: List[str], timeout: float = 5.0) -> Optional[str]:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _windows_memory() -> Optional[Tuple[int, int]]:
    """(total, available) physical memory in bytes on Windows."""
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
    status = MemoryStatus()
    status.dwLength = ctypes.sizeof(MemoryStatus)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return int(status.ullTotalPhys), int(status.ullAvailPhys)
    return None


def _ram_gb() -> Optional[float]:
    if sys.platform == "win32":
        memory = _windows_memory()
        return round(memory[0] / 2**30, 1) if memory else None
    try:
        return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except (ValueError, OSError, AttributeError):
        out = _run(["sysctl", "-n", "hw.memsize"])
        return round(int(out) / 2**30, 1) if out and out.isdigit() else None


def _gpus(ram_gb: Optional[float]) -> List[Dict[str, Any]]:
    gpus: List[Dict[str, Any]] = []
    out = _run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"])
    for line in (out or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2:
            try:
                vram = round(float(parts[1]) / 1024, 1)
            except ValueError:
                vram = None
            gpus.append({"vendor": "nvidia", "name": parts[0], "vram_gb": vram,
                         "driver": parts[2] if len(parts) > 2 else None})
    if not gpus and sys.platform == "darwin" and platform.machine() == "arm64":
        # Apple silicon shares memory between CPU and GPU.
        gpus.append({"vendor": "apple", "name": "Apple silicon", "vram_gb": ram_gb, "unified_memory": True})
    return gpus


# ---- live readings for the Studio's machine bar: cheap, read-only, nothing leaves the computer ----

def memory_now(meminfo: Path = Path("/proc/meminfo")) -> Optional[Dict[str, float]]:
    """Physical memory now, GB: ``total`` and ``used``. None where the system does not tell."""
    total = available = None
    if sys.platform == "win32":
        memory = _windows_memory()
        if memory:
            total, available = memory
    else:
        try:
            fields = {}
            for line in meminfo.read_text(encoding="ascii", errors="replace").splitlines():
                name, _, rest = line.partition(":")
                parts = rest.split()
                if parts and parts[0].isdigit():
                    fields[name.strip()] = int(parts[0]) * 1024
            total, available = fields.get("MemTotal"), fields.get("MemAvailable")
        except OSError:
            pass
    if not total or available is None:
        return None
    return {"total_gb": round(total / 2**30, 1), "used_gb": round((total - available) / 2**30, 1)}


def _cpu_times(stat: Path = Path("/proc/stat")) -> Optional[Tuple[float, float]]:
    """(idle, all) time of every core together since the system started, in the system's own units."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        whole = lambda t: float((t.dwHighDateTime << 32) + t.dwLowDateTime)
        return whole(idle), whole(kernel) + whole(user)  # Windows counts the idle time into the kernel's
    try:
        parts = [float(x) for x in stat.read_text(encoding="ascii").splitlines()[0].split()[1:9]]
    except (OSError, ValueError, IndexError):
        return None
    return (parts[3] + parts[4], sum(parts)) if len(parts) > 4 else None


_cpu_last: Optional[Tuple[float, Tuple[float, float]]] = None


def cpu_busy_now(gap: float = 0.4) -> Optional[float]:
    """How busy the processor is, percent: over the time since the last question when that was a moment ago, else over
    ``gap`` seconds. None where the system does not tell."""
    global _cpu_last
    before, times = _cpu_last, _cpu_times()
    if times is None:
        return None
    if before is None or not 0.5 <= time.monotonic() - before[0] <= 10 or times[1] <= before[1][1]:
        before = (time.monotonic(), times)
        time.sleep(gap)
        times = _cpu_times() or times
    _cpu_last = (time.monotonic(), times)
    spent = times[1] - before[1][1]
    return round(max(0.0, min(100.0, 100.0 * (1 - (times[0] - before[1][0]) / spent))), 1) if spent > 0 else None


def gpu_memory_now(timeout: float = 3.0) -> List[Dict[str, Any]]:
    """Video memory now per NVIDIA card (``nvidia-smi``, run through proctree with a timeout), GB.
    Empty when there is no such card or tool; other vendors are not read yet."""
    from .proctree import run_output
    if not shutil.which("nvidia-smi"):
        return []
    out = run_output(["nvidia-smi", "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"],
                     timeout=timeout)
    return parse_gpu_memory(out or "")


def parse_gpu_memory(text: str) -> List[Dict[str, Any]]:
    cards = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        try:
            used, total = float(parts[1]) / 1024, float(parts[2]) / 1024
        except ValueError:
            continue
        cards.append({"name": parts[0][:80], "used_gb": round(used, 1), "total_gb": round(total, 1)})
    return cards


def gpu_load_now(timeout: float = 3.0) -> List[Dict[str, Any]]:
    """GPU utilization now per NVIDIA card (``nvidia-smi``), percent; empty when unavailable."""
    from .proctree import run_output
    if not shutil.which("nvidia-smi"):
        return []
    out = run_output(["nvidia-smi", "--query-gpu=name,utilization.gpu", "--format=csv,noheader,nounits"],
                     timeout=timeout)
    return parse_gpu_load(out or "")


def parse_gpu_load(text: str) -> List[Dict[str, Any]]:
    cards = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        try:
            util = int(float(parts[1]))
        except ValueError:
            continue
        if not 0 <= util <= 100:
            continue
        cards.append({"name": parts[0][:80], "util_percent": util})
    return cards


def disk_now(folder: Path) -> Optional[Dict[str, Any]]:
    """Space on the drive that holds ``folder``, GB."""
    folder = Path(folder)
    probe = folder if folder.exists() else Path(folder.anchor or ".")
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return None
    return {"drive": folder.anchor or "/", "total_gb": round(usage.total / 2**30, 1),
            "free_gb": round(usage.free / 2**30, 1)}


def _windows_local_drives() -> List[str]:
    """Mounted Windows drive letters, excluding network, optical and RAM drives."""
    import ctypes
    api = ctypes.windll.kernel32
    mask = api.GetLogicalDrives()
    return [root for i in range(26) if mask & (1 << i)
            for root in [chr(65 + i) + ":\\"]
            if api.GetDriveTypeW(ctypes.c_wchar_p(root)) in (2, 3)]


def local_disks_now() -> Optional[List[Dict[str, Any]]]:
    """Readable local volumes on Windows; None where inventory is unsupported."""
    if sys.platform != "win32":
        return None
    disks = []
    for drive in _windows_local_drives():
        try:
            usage = shutil.disk_usage(drive)
        except OSError:
            continue
        if usage.total <= 0:
            continue
        disks.append({"drive": drive, "total_gb": round(usage.total / 2**30, 1),
                      "free_gb": round(usage.free / 2**30, 1)})
    return disks


def hardware_tier(env: Dict[str, Any]) -> str:
    vram = max((g.get("vram_gb") or 0 for g in env["hardware"]["gpus"]), default=0)
    for threshold, name in TIERS:
        if vram >= threshold:
            return name
    return "cpu_only"


def inspect_environment(state_dir: Optional[Path] = None) -> Dict[str, Any]:
    home = Path.home()
    ram = _ram_gb()
    disk_root = state_dir if state_dir and state_dir.exists() else home
    usage = shutil.disk_usage(disk_root)
    clients = []
    for name, config_dirs in AGENT_CLIENTS.items():
        exe = shutil.which(name)
        configs = [d for d in config_dirs if (home / d).is_dir()]
        if exe or configs:
            clients.append({"name": name, "executable": exe, "config_dirs": configs})
    env: Dict[str, Any] = {
        "schema": SCHEMA,
        "inspected_at": datetime.now(timezone.utc).isoformat(),
        "os": {"system": platform.system(), "release": platform.release(), "machine": platform.machine()},
        "python": platform.python_version(),
        "hardware": {
            "cpu_count": os.cpu_count(),
            "ram_gb": ram,
            "disk_free_gb": round(usage.free / 2**30, 1),
            "gpus": _gpus(ram),
        },
        "tools": {t: shutil.which(t) for t in DEV_TOOLS if shutil.which(t)},
        "agent_clients": clients,
    }
    env["hardware"]["tier"] = hardware_tier(env)
    return env


def _gb(value: Any) -> str:
    return str(value if value is not None else 0).replace(".", ",")


def fits(requirements: Dict[str, Any], env: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Check a candidate's stated requirements against this machine.

    Known keys: ``min_vram_gb``, ``min_ram_gb``, ``min_disk_gb``, ``os`` (list of
    ``platform.system()`` names), ``gpu_vendor`` (list), ``tools`` (list).
    Returns (fits, reasons it does not).
    """
    hw, reasons = env["hardware"], []
    vram = max((g.get("vram_gb") or 0 for g in hw["gpus"]), default=0)
    # A card sold as 16 GB reports 15.9: the need is compared with the size on the box.
    if requirements.get("min_vram_gb") and vram + 0.5 < requirements["min_vram_gb"]:
        reasons.append(f"нужно {_gb(requirements['min_vram_gb'])} ГБ видеопамяти, есть {_gb(vram)}")
    if requirements.get("min_ram_gb") and (hw.get("ram_gb") or 0) < requirements["min_ram_gb"]:
        reasons.append(f"нужно {_gb(requirements['min_ram_gb'])} ГБ ОЗУ, есть {_gb(hw.get('ram_gb'))}")
    if requirements.get("min_disk_gb") and hw["disk_free_gb"] < requirements["min_disk_gb"]:
        reasons.append(f"нужно {_gb(requirements['min_disk_gb'])} ГБ на диске, свободно {_gb(hw['disk_free_gb'])}")
    if requirements.get("os") and env["os"]["system"].lower() not in {o.lower() for o in requirements["os"]}:
        named = [{"darwin": "macOS"}.get(o.lower(), o) for o in (*requirements["os"], env["os"]["system"])]
        reasons.append(f"работает на {' или '.join(named[:-1])}, а здесь {named[-1]}")
    vendors = {g["vendor"] for g in hw["gpus"]}
    if requirements.get("gpu_vendor") and not vendors & set(requirements["gpu_vendor"]):
        reasons.append(f"нужна видеокарта {'/'.join(requirements['gpu_vendor'])}")
    # On Windows Python answers to «python».
    missing = [t for t in requirements.get("tools", []) if t not in env["tools"] and not (t == "python3" and "python" in env["tools"])]
    if missing:
        reasons.append(f"не установлено: {', '.join(missing)}")
    return not reasons, reasons


def beyond(requirements: Dict[str, Any], env: Dict[str, Any]) -> List[str]:
    """What this machine cannot give at all: memory of the card, its maker, the system. A program that is only
    not installed yet is no reason against a candidate."""
    return fits({k: v for k, v in requirements.items() if k != "tools"}, env)[1]


def diff_environment(old: Optional[Dict[str, Any]], new: Dict[str, Any]) -> List[str]:
    """Human-readable changes since the previous ``init``; empty when nothing moved."""
    if not old:
        return []
    changes = []
    for key, label in [("os", "ОС"), ("python", "Python")]:
        if old.get(key) != new.get(key):
            changes.append(f"{label}: {old.get(key)} → {new.get(key)}")
    oh, nh = old.get("hardware", {}), new["hardware"]
    for key, label in [("ram_gb", "ОЗУ, ГБ"), ("gpus", "видеокарты"), ("tier", "класс железа")]:
        if oh.get(key) != nh.get(key):
            changes.append(f"{label}: {oh.get(key)} → {nh.get(key)}")
    for key, label in [("tools", "инструменты"), ("agent_clients", "клиенты агентов")]:
        before = set(old.get(key) or []) if key == "tools" else {c["name"] for c in old.get(key) or []}
        after = set(new[key]) if key == "tools" else {c["name"] for c in new[key]}
        if before != after:
            added, removed = sorted(after - before), sorted(before - after)
            changes.append(f"{label}: " + ", ".join([f"+{a}" for a in added] + [f"-{r}" for r in removed]))
    return changes


def render_environment(env: Dict[str, Any], changes: Optional[List[str]] = None) -> str:
    hw = env["hardware"]
    gpus = ", ".join(f"{g['name']} ({g.get('vram_gb')} ГБ)" for g in hw["gpus"]) or "не найдены"
    clients = ", ".join(c["name"] for c in env["agent_clients"]) or "не найдены"
    lines = [
        f"ОС: {env['os']['system']} {env['os']['release']} ({env['os']['machine']}), Python {env['python']}",
        f"Железо: {hw['cpu_count']} ядер, ОЗУ {hw['ram_gb']} ГБ, свободно на диске {hw['disk_free_gb']} ГБ",
        f"Видеокарты: {gpus}. Класс железа: {hw['tier']}",
        f"Инструменты: {', '.join(sorted(env['tools'])) or 'не найдены'}",
        f"Клиенты агентов: {clients}",
    ]
    if changes is not None:
        lines.append("Изменилось с прошлого запуска: " + ("; ".join(changes) if changes else "ничего"))
    return "\n".join(lines)
