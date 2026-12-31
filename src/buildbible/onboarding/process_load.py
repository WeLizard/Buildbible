"""Which programs load the video card and the memory right now (the machine bar's «Видеокарта» and
«Память» panels).

Read-only and local: nothing is started, nothing is sent out, no process is touched. One measurement
takes about half a second (the video engines need two samples), so callers cache it.

* **Windows** — the system's performance counters (``pdh.dll`` through ctypes, no extra package, no
  console): ``GPU Process Memory\\Dedicated Usage`` and ``GPU Engine\\Utilization Percentage`` per process,
  ``Process\\Working Set - Private`` per process (what Task Manager shows as «Память»). English counter
  names, so a Russian Windows gives the same result.
* **Linux** — ``/proc/<pid>/status`` (``RssAnon``) for memory, ``nvidia-smi --query-compute-apps`` for
  video memory (it has no per-process load there).
* Elsewhere — ``available: false`` with a note.

Processes of one program («chrome» × 30) are added up into one row. Rows are program names as the system
knows them; BuildBible does not guess what a program is.
"""
from __future__ import annotations

import shutil
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .proctree import run_output

TOP = 8
SAMPLE_GAP = 0.5  # seconds between the two samples of the video engines
SKIP = {"_Total", "Idle"}
GB = 1024 ** 3

_measure_guard = threading.Lock()


# ---- grouping: shared by every system ----------------------------------------------------------------

def _group(rows: Iterable[Tuple[str, int, float]]) -> Dict[str, Dict[str, Any]]:
    """(name, pid, value) → per name: the sum and the number of its processes."""
    out: Dict[str, Dict[str, Any]] = {}
    for name, pid, value in rows:
        slot = out.setdefault(name, {"name": name, "value": 0.0, "pids": set()})
        slot["value"] += value
        slot["pids"].add(pid)
    return out


def _top(groups: Dict[str, Dict[str, Any]], key: str, scale: float, digits: int, top: int,
         extra: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    rows = sorted((g for g in groups.values() if g["value"] > 0), key=lambda g: -g["value"])
    shown, rest = rows[:top], rows[top:]
    items = []
    for g in shown:
        item = {"name": g["name"], "processes": len(g["pids"]), key: round(g["value"] / scale, digits)}
        item.update((extra or {}).get(g["name"], {}))
        items.append(item)
    return {"items": items, "others": {"programs": len(rest),
                                       key: round(sum(g["value"] for g in rest) / scale, digits)}}


def gpu_engines(rows: Iterable[Tuple[str, float]]) -> Dict[int, Tuple[float, str]]:
    """``GPU Engine`` instances (``pid_1234_luid_…_eng_0_engtype_3D``, percent) → per process the busiest
    engine type and its load, the way Task Manager counts it: engines of one type on one video card add
    up; types and cards (``luid``) do not."""
    per: Dict[int, Dict[Tuple[str, str], float]] = defaultdict(lambda: defaultdict(float))
    for instance, value in rows:
        pid = instance_pid(instance)
        if pid is None:
            continue
        kind = instance.rpartition("engtype_")[2] or "?"
        card = instance.partition("luid_")[2].partition("_phys")[0]
        per[pid][(card, kind)] += max(0.0, float(value))
    out = {}
    for pid, kinds in per.items():
        key = max(kinds, key=lambda k: kinds[k])
        out[pid] = (min(100.0, kinds[key]), key[1])
    return out


def instance_pid(instance: str) -> Optional[int]:
    """``pid_1234_luid_…`` → 1234."""
    head, _, rest = instance.partition("_")
    if head != "pid":
        return None
    number = rest.partition("_")[0]
    return int(number) if number.isdigit() else None


def summarize(names: Dict[int, str], ram: Iterable[Tuple[int, float]], vram: Iterable[Tuple[int, float]],
              engines: Dict[int, Tuple[float, str]], top: int = TOP) -> Dict[str, Any]:
    """Per-process numbers (bytes; percent) → the top programs by memory, by video memory and by video load."""
    label = lambda pid: names.get(pid) or f"процесс {pid}"
    ram_groups = _group((label(pid), pid, b) for pid, b in ram if label(pid) not in SKIP)
    vram_groups = _group((label(pid), pid, b) for pid, b in vram)
    load_groups = _group((label(pid), pid, p) for pid, (p, _) in engines.items())
    kind_of: Dict[str, Dict[str, Any]] = {}
    for pid, (p, kind) in engines.items():
        best = kind_of.get(label(pid))
        if best is None or p > best["_p"]:
            kind_of[label(pid)] = {"_p": p, "engine": kind}
    for g in load_groups.values():
        g["value"] = min(100.0, g["value"])
    engine = {name: {"engine": v["engine"]} for name, v in kind_of.items()}
    return {"available": True,
            "ram": _top(ram_groups, "gb", GB, 2, top),
            "vram": _top(vram_groups, "gb", GB, 2, top),
            "gpu_load": _top(load_groups, "percent", 1.0, 1, top, engine)}


def pair_processes(pids: List[Tuple[str, Optional[float]]], values: List[Tuple[str, Optional[float]]]
                   ) -> Tuple[Dict[int, str], List[Tuple[int, float]]]:
    """Two counters of the «Process» object read in one query → {pid: name} and [(pid, value)].

    The counter array gives every process of one program the same name («chrome» thirty times, without the
    «#3» Windows uses elsewhere), so the arrays are paired by position: one object, one query, one order.
    If the two arrays do not line up, only names that occur once are paired."""
    names: Dict[int, str] = {}
    rows: List[Tuple[int, float]] = []
    aligned = len(pids) == len(values) and all(a[0] == b[0] for a, b in zip(pids, values))
    if aligned:
        pairs = [(n, p, v) for (n, p), (_, v) in zip(pids, values)]
    else:
        counts: Dict[str, int] = defaultdict(int)
        for n, _ in pids:
            counts[n] += 1
        by_name = {n: v for n, v in values}
        pairs = [(n, p, by_name.get(n)) for n, p in pids if counts[n] == 1]
    for name, pid, value in pairs:
        base = name.partition("#")[0]
        if pid is None or not int(pid) or base in SKIP:
            continue
        names[int(pid)] = base
        if value is not None:
            rows.append((int(pid), value))
    return names, rows


# ---- Windows: performance counters --------------------------------------------------------------------

def _windows() -> Dict[str, Any]:
    import ctypes
    from ctypes import wintypes as W

    pdh = ctypes.WinDLL("pdh")
    FMT_DOUBLE, FMT_LARGE, FMT_NOCAP100 = 0x200, 0x400, 0x8000

    class _Value(ctypes.Union):
        _fields_ = [("long", ctypes.c_long), ("double", ctypes.c_double), ("large", ctypes.c_longlong),
                    ("a", ctypes.c_char_p), ("w", ctypes.c_wchar_p)]

    class _Fmt(ctypes.Structure):
        _fields_ = [("status", W.DWORD), ("value", _Value)]

    class _Item(ctypes.Structure):
        _fields_ = [("name", ctypes.c_wchar_p), ("fmt", _Fmt)]

    paths = {"pid": r"\Process(*)\ID Process", "ram": r"\Process(*)\Working Set - Private",
             "vram": r"\GPU Process Memory(*)\Dedicated Usage", "engine": r"\GPU Engine(*)\Utilization Percentage"}
    query = ctypes.c_void_p()
    if pdh.PdhOpenQueryW(None, None, ctypes.byref(query)) != 0:
        return {"available": False, "note": "Счётчики Windows не открылись."}
    try:
        counters = {}
        for key, path in paths.items():
            handle = ctypes.c_void_p()
            if pdh.PdhAddEnglishCounterW(query, path, None, ctypes.byref(handle)) == 0:
                counters[key] = handle
        if "pid" not in counters:
            return {"available": False, "note": "Счётчики процессов Windows недоступны."}
        pdh.PdhCollectQueryData(query)
        if "engine" in counters:
            time.sleep(SAMPLE_GAP)
            pdh.PdhCollectQueryData(query)

        def read(key: str, fmt: int) -> List[Tuple[str, float]]:
            handle = counters.get(key)
            if handle is None:
                return []
            size, count = W.DWORD(0), W.DWORD(0)
            pdh.PdhGetFormattedCounterArrayW(handle, fmt, ctypes.byref(size), ctypes.byref(count), None)
            if not size.value:
                return []
            buf = (ctypes.c_byte * size.value)()
            if pdh.PdhGetFormattedCounterArrayW(handle, fmt, ctypes.byref(size), ctypes.byref(count), buf) != 0:
                return []
            items = ctypes.cast(buf, ctypes.POINTER(_Item))
            out = []
            for i in range(count.value):
                it = items[i]
                ok = it.fmt.status in (0, 1)  # PDH_CSTATUS_VALID_DATA, PDH_CSTATUS_NEW_DATA
                value = (it.fmt.value.double if fmt & FMT_DOUBLE else float(it.fmt.value.large)) if ok else None
                out.append((it.name or "", value))
            return out

        pids = read("pid", FMT_LARGE)
        ram = read("ram", FMT_LARGE)
        vram = read("vram", FMT_LARGE)
        engines = read("engine", FMT_DOUBLE | FMT_NOCAP100)
    finally:
        pdh.PdhCloseQuery(query)
    names, ram_rows = pair_processes(pids, ram)
    vram_rows = []
    for instance, b in vram:
        pid = instance_pid(instance)
        if pid is not None and b is not None:
            vram_rows.append((pid, b))
    result = summarize(names, ram_rows, vram_rows, gpu_engines((i, v) for i, v in engines if v is not None))
    if "vram" not in counters:
        result["note"] = "Видеопамять по программам этой Windows не отдаёт (нужен драйвер WDDM 2.x)."
    return result


# ---- Linux: /proc and nvidia-smi ----------------------------------------------------------------------

def parse_proc_status(text: str) -> Tuple[str, int]:
    """``/proc/<pid>/status`` → (name, private memory in bytes: RssAnon, else VmRSS)."""
    name, anon, rss = "", None, 0
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key == "Name":
            name = value.strip()
        elif key in ("RssAnon", "VmRSS"):
            parts = value.split()
            kb = int(parts[0]) * 1024 if parts and parts[0].isdigit() else 0
            if key == "RssAnon":
                anon = kb
            else:
                rss = kb
    return name, anon if anon is not None else rss


def parse_compute_apps(text: str) -> List[Tuple[int, float]]:
    """``nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits`` → (pid, bytes).
    Rows with ``[N/A]`` (Windows drivers) are left out."""
    out = []
    for line in text.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 2 and parts[0].isdigit():
            try:
                out.append((int(parts[0]), float(parts[1]) * 1024 * 1024))
            except ValueError:
                continue
    return out


def _linux(proc: Path = Path("/proc")) -> Dict[str, Any]:
    names: Dict[int, str] = {}
    ram = []
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            name, private = parse_proc_status((entry / "status").read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        pid = int(entry.name)
        names[pid] = name
        ram.append((pid, private))
    vram: List[Tuple[int, float]] = []
    if shutil.which("nvidia-smi"):
        out = run_output(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                         timeout=3.0)
        vram = parse_compute_apps(out or "")
    result = summarize(names, ram, vram, {})
    result["note"] = "Загрузку видеокарты по программам здесь система не отдаёт; видна только видеопамять."
    return result


_last: Optional[Tuple[float, Dict[str, Any]]] = None


def _measure() -> Dict[str, Any]:
    try:
        if sys.platform == "win32":
            return _windows()
        if Path("/proc/self/status").exists():
            return _linux()
    except Exception as exc:  # a read-only probe of the system: any failure is a note, never a broken page
        return {"available": False, "note": f"Не удалось прочитать процессы: {exc}"}
    return {"available": False, "note": "На этой системе разбивку по программам BuildBible пока не читает."}


def snapshot(max_age: float = 0.0) -> Dict[str, Any]:
    """The top programs by memory, video memory and video load right now. One measurement at a time: a
    caller that waited for another one's measurement takes it when it is younger than ``max_age`` seconds."""
    global _last
    with _measure_guard:
        if _last and time.monotonic() - _last[0] < max_age:
            return _last[1]
        result = _measure()
        _last = (time.monotonic(), result)
        return result


def forget() -> None:
    global _last
    with _measure_guard:
        _last = None

