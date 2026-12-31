"""Heavy work goes one at a time and only when the computer has room for it.

The owner's rule: while the processor, the memory or the video memory is more than 90 % busy, nothing heavy is
started. This module keeps it for everything BuildBible starts:

* **A heavy job waits by itself** (``enter``): in one line for the whole computer, and until what is taken now
  plus what the job needs fits under the limit. Whoever fits goes first: a small job is not held by a big one that
  waits for memory. Jobs of one model that stand in the line go one after another, so the model is loaded once.
* **A heavy program of the menu** (``shortage_now``) is not started silently on a busy computer: the owner is told
  why and decides (``services.start``).

How much a job needs is said by its operation or engine (``Needs``) and measured: while a job works the computer's
memory is looked at, and what it took on top is remembered (``<state dir>/heavy.json``, the last few runs of the same
model). The larger of the two counts. For work nobody has said a number for or measured yet a cautious share of the
memory must be free (``FIRST``). A measurement never locks a job out: from a state of the computer the job has worked
from before it may start again.

Only the owner may say «не ждать» (``jobs.hurry``). Nothing here ends a process; the one thing done to make room is
asking an idle service to unload its models, by the request its description holds (``free`` with ``when_empty``).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import environment, process_load
from .machine_lock import Busy, Cancelled, MachineLock, holder, state_dir

LIMIT = 0.90          # of the memory, the video memory and the processor
LOCK = "gpu"          # the machine-wide lock: the video card is what heavy jobs share first of all
POLL = 0.5            # seconds between two looks of a waiting job
READ_TTL = 1.0        # one reading serves every waiting job for so long
OVERTAKE = 8          # so many jobs may pass the first in the line because their model is loaded already
KEPT_FOR = 120.0      # a model left loaded for the next job is counted as loaded for so long
SETTLE = 60.0         # idle services are asked to make room at most once in this time
WHO_TTL = 15.0        # which program takes the most is measured once in this time
RUNS_KEPT = 5
MEASURE_EVERY = 2.0
MEASURE_FROM = 4.0    # a job shorter than this says nothing about its memory
SMALL = 0.3           # GB: less than the noise of a living computer
FIRST = {"ram": 1 / 8, "vram": 1 / 3}  # of the memory: so much must be free for work nobody has measured yet
SLACK = 0.05          # of the memory: how much more may be taken than when the job worked last
STRAINED = 0.95       # of the memory: a run that filled it so far does not prove that it may be repeated

ROOM = ("ram", "vram", "cpu")  # what a job may wait for besides its turn


@dataclass(frozen=True)
class Needs:
    """What a heavy job takes on top of what is taken now, GB (0 — not known), and the model it works with."""
    ram_gb: float = 0.0
    vram_gb: float = 0.0
    model: str = ""

    @classmethod
    def read(cls, raw: Any, where: str, model: str = "") -> "Needs":
        """``{"ram_gb": 33, "vram_gb": 8}`` of a description; ``{}`` — heavy, how much is not known."""
        if not isinstance(raw, dict) or set(raw) - {"ram_gb", "vram_gb"} or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 4096 for v in raw.values()):
            raise ValueError(f"{where}: сколько нужно памяти пишется как {{\"ram_gb\": число, \"vram_gb\": число}}")
        return cls(float(raw.get("ram_gb", 0)), float(raw.get("vram_gb", 0)), model)


@dataclass(frozen=True)
class Known:
    """What is known about a piece of work before it starts: how much it takes, from where that is known (``said``,
    ``measured`` or ``unknown``), and how much was taken already, GB, when it started and worked."""
    needs: Needs
    how: str = "said"
    ram_from: float = 0.0
    vram_from: float = 0.0


@dataclass(frozen=True)
class Reading:
    """The computer at one moment: (used, total) GB, per video card too; the processor in percent."""
    ram: Optional[Tuple[float, float]] = None
    cards: Tuple[Tuple[float, float], ...] = ()
    cpu: Optional[float] = None


# ---- the computer now --------------------------------------------------------------------------------

_read_guard = threading.Lock()
_reading: Optional[Tuple[float, Reading]] = None
_who: Optional[Tuple[float, Dict[str, Any]]] = None


def measure() -> Reading:
    memory = environment.memory_now()
    return Reading(ram=(memory["used_gb"], memory["total_gb"]) if memory else None,
                   cards=tuple((c["used_gb"], c["total_gb"]) for c in environment.gpu_memory_now()),
                   cpu=environment.cpu_busy_now())


def read_now() -> Reading:
    """The computer now; one measurement is shared by everybody who asks within a second."""
    global _reading
    with _read_guard:
        if _reading is None or time.monotonic() - _reading[0] > READ_TTL:
            made = measure()
            _reading = (time.monotonic(), made)
        return _reading[1]


def _biggest(kind: str) -> str:
    """«Больше всех занимает …» — the program that takes the most of what is short."""
    global _who
    if kind not in ("ram", "vram"):
        return ""
    if _who is None or time.monotonic() - _who[0] > WHO_TTL:
        try:
            _who = (time.monotonic(), process_load.snapshot(max_age=WHO_TTL))
        except Exception:  # noqa: BLE001 - a courtesy: the wait goes on without the name
            _who = (time.monotonic(), {})
    rows = (_who[1].get(kind) or {}).get("items") or []
    return f" Больше всех занимает {rows[0]['name']}: {_gb(rows[0]['gb'])}." if rows else ""


# A number and its unit stay on one line: a narrow panel would leave the unit alone on the next one.
def _gb(value: float) -> str:
    value = max(0.0, value)
    return (f"{value:.0f}" if value >= 10 else f"{value:.1f}".rstrip("0").rstrip(".")).replace(".", ",") + "\u00a0ГБ"


def _percent(value: float) -> str:
    return f"{value:.0f}\u00a0%"


# ---- does it fit -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Shortage:
    kind: str   # one of ROOM
    text: str   # in the owner's words, to go on a sentence: «не хватает памяти — нужно 33 ГБ, …»


def _roomiest(cards: Tuple[Tuple[float, float], ...]) -> Tuple[float, float]:
    """One card is enough for a job: the one with the most room."""
    return max(cards, key=lambda c: c[1] * LIMIT - c[0])


def shortage(work: Known, now: Reading) -> Optional[Shortage]:
    """What the work does not fit into now, or None. A reading the computer does not give is no obstacle."""
    limit = _percent(LIMIT * 100)

    def room(kind: str, words: Tuple[str, str], used: float, total: float, need: float, worked: float) -> Optional[Shortage]:
        if used > total * LIMIT:
            return Shortage(kind, f"{words[0]} занята на {_percent(used / total * 100)}, порог {limit}")
        if work.how == "unknown":
            need = total * FIRST[kind]
        free = total * LIMIT - used
        if need <= free or (worked and used <= worked + total * SLACK):
            return None
        if work.how == "unknown":
            return Shortage(kind, f"для первого запуска мало {words[1]} — до порога {limit} свободно {_gb(free)}, "
                                  f"а сколько займёт задание, ещё не измерено")
        return Shortage(kind, f"не хватает {words[1]} — нужно {'около ' if work.how == 'measured' else ''}{_gb(need)}, "
                              f"а до порога {limit} свободно {_gb(free)}")

    found = room("ram", ("память", "памяти"), *now.ram, work.needs.ram_gb, work.ram_from) if now.ram else None
    if found is None and now.cards:
        found = room("vram", ("видеопамять", "видеопамяти"), *_roomiest(now.cards), work.needs.vram_gb, work.vram_from)
    if found is None and now.cpu is not None and now.cpu > LIMIT * 100:
        found = Shortage("cpu", f"процессор занят на {_percent(now.cpu)}, порог {limit}")
    return found


def shortage_now(needs: Needs) -> Optional[str]:
    """Why a heavy program should not be started right now, in the owner's words, or None."""
    found = shortage(Known(needs), read_now())
    return f"Компьютер занят: {found.text}.{_biggest(found.kind)}" if found else None


def never_fits(needs: Needs) -> Optional[str]:
    """A stated need this computer cannot meet even when it is idle: waiting would last for ever."""
    now = read_now()
    for name, need, sizes in (("памяти", needs.ram_gb, [now.ram[1]] if now.ram else []),
                              ("видеопамяти", needs.vram_gb, [total for _, total in now.cards])):
        if sizes and need > max(sizes) * LIMIT:
            return f"нужно {_gb(need)} {name}, а на этом компьютере {_gb(max(sizes))}"
    return None


# ---- what earlier runs took --------------------------------------------------------------------------

_book_guard = threading.Lock()


def _book(directory: Optional[Path] = None) -> Path:
    return (directory or state_dir()) / "heavy.json"


def _runs() -> Dict[str, List[Dict[str, Any]]]:
    """The earlier runs; what is not a run is passed over: a damaged file costs the knowledge, never a job."""
    from .changes import _read_json
    data = _read_json(_book(), None)
    runs = data.get("runs") if isinstance(data, dict) else None
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    return {key: [r for r in rows if isinstance(r, dict) and number(r.get("ram_gb")) and number(r.get("vram_gb"))
                  and all(number(r.get(k, 0)) for k in ("ram_from", "vram_from"))]
            for key, rows in (runs.items() if isinstance(runs, dict) else ()) if isinstance(rows, list)}


def _took(rows: List[Dict[str, Any]], name: str) -> float:
    """How much the work takes by its runs. The second largest: one run in which another program grew says too much,
    and runs with the model loaded already say too little. Of one or two runs — the larger."""
    values = sorted((float(r[name]) for r in rows), reverse=True)
    return values[1 if len(values) > 2 else 0] if values else 0.0


def expected(key: str, said: Needs) -> Known:
    """What is known about the work: what it was said to need and what its earlier runs took."""
    rows = _runs().get(key) or []
    if not rows:
        return Known(said, "said" if said.ram_gb or said.vram_gb else "unknown")
    ram, vram = _took(rows, "ram_gb"), _took(rows, "vram_gb")
    return Known(Needs(max(ram if ram >= SMALL else 0.0, said.ram_gb), max(vram if vram >= SMALL else 0.0, said.vram_gb), said.model),
                 "measured", max(float(r.get("ram_from", 0)) for r in rows), max(float(r.get("vram_from", 0)) for r in rows))


def _remember(key: str, took: Tuple[float, float], start: Reading, worked: bool) -> None:
    from .changes import _now, _write_json
    ram, vram = took
    row: Dict[str, Any] = {"ram_gb": round(ram, 1), "vram_gb": round(vram, 1), "at": _now()}
    if worked:
        if start.ram and start.ram[0] + ram <= start.ram[1] * STRAINED:
            row["ram_from"] = round(start.ram[0], 1)
        if start.cards:  # video memory: a program takes what there is, a full card is no danger to the computer
            row["vram_from"] = round(_roomiest(start.cards)[0], 1)
    with _book_guard:
        runs = _runs()
        rows = runs.get(key) or []
        if not worked and ram <= _took(rows, "ram_gb") and vram <= _took(rows, "vram_gb"):
            return  # stopped or failed: it says something only when it took more than was known
        if max(ram, vram) < SMALL:  # the model was loaded already, or the work is light
            if any(max(r["ram_gb"], r["vram_gb"]) >= SMALL for r in rows):
                return
            rows = []
        runs[key] = (rows + [row])[-RUNS_KEPT:]
        try:
            _write_json(_book(), {"schema": "buildbible.heavy/1", "runs": runs})
        except OSError:  # read by someone this instant (Windows): the next run says it again
            pass


class _Meter:
    """Looks at the computer while a heavy job works and keeps the most it took above the start."""

    def __init__(self, start: Reading):
        self.start, self.since = start, time.monotonic()
        self.ram = self.vram = 0.0
        self._over = threading.Event()
        threading.Thread(target=self._watch, name="heavy-meter", daemon=True).start()

    def _watch(self) -> None:
        while not self._over.wait(MEASURE_EVERY):
            try:
                self._look(read_now())
            except Exception:  # noqa: BLE001 - a measurement never disturbs the work
                pass

    def _look(self, now: Reading) -> None:
        if now.ram and self.start.ram:
            self.ram = max(self.ram, now.ram[0] - self.start.ram[0])
        for before, after in zip(self.start.cards, now.cards):
            self.vram = max(self.vram, after[0] - before[0])

    def stop(self) -> Optional[Tuple[float, float]]:
        self._over.set()
        return (self.ram, self.vram) if time.monotonic() - self.since >= MEASURE_FROM else None


# ---- the line ----------------------------------------------------------------------------------------

@dataclass
class _Ticket:
    job: str
    title: str
    work: Known
    order: int
    passed: int = 0
    nowait: bool = False

    @property
    def model(self) -> str:
        return self.work.needs.model


@dataclass
class _Line:
    guard: threading.Lock = field(default_factory=threading.Lock)
    waiting: List[_Ticket] = field(default_factory=list)
    now: Optional[_Ticket] = None
    count: int = 0
    last_model: str = ""
    kept: Tuple[str, float] = ("", 0.0)  # a model its job left loaded for the next one
    asked: float = float("-inf")         # when idle services were asked to make room


LINE = _Line()


class Pass:
    """The right to work: held by one job of the computer at a time. ``close`` gives it to the next one."""

    def __init__(self, ticket: _Ticket, key: str, lock: MachineLock, start: Optional[Reading]):
        self._ticket, self._key, self._lock = ticket, key, lock
        self._meter = _Meter(start) if start is not None else None

    def close(self, worked: bool = False) -> None:
        took = self._meter.stop() if self._meter else None
        try:
            if took:
                _remember(self._key, took, self._meter.start, worked)
        finally:
            self._lock.release()
            with LINE.guard:
                if LINE.now is self._ticket:
                    LINE.now, LINE.last_model = None, self._ticket.model
        _let_go()


def _loaded(model: str) -> bool:
    return bool(model) and LINE.kept[0] == model and time.monotonic() - LINE.kept[1] < KEPT_FOR


def _choose(now: Reading) -> Optional[_Ticket]:
    """Whose turn it is among those who fit: a job of the model that worked last, else the first in the line.
    Called under the guard."""
    fit = [t for t in LINE.waiting if t.nowait or _loaded(t.model) or shortage(t.work, now) is None]
    if not fit:
        return None
    first = fit[0]
    same = next((t for t in fit if LINE.last_model and t.model == LINE.last_model), None)
    return same if same is not None and first.passed < OVERTAKE else first


def _step(ticket: _Ticket, nowait: bool) -> Tuple[Optional[Tuple[str, str]], Optional[Tuple[MachineLock, Optional[Reading]]]]:
    """One look of a waiting job: ((what it waits for, the words), None) or (None, (the lock, the reading))."""
    now = read_now()
    with LINE.guard:
        ticket.nowait = nowait
        if LINE.now is not None:
            return ("turn", f"Ждёт видеокарту: идёт «{LINE.now.title}»"), None
        chosen = _choose(now)
        if chosen is ticket:
            loaded = _loaded(ticket.model)
            LINE.waiting.remove(ticket)
            LINE.now = ticket
        ahead = LINE.waiting.index(ticket) if chosen is not ticket else 0
    if chosen is not ticket:
        short = None if nowait else shortage(ticket.work, now)
        if short is None:
            return ("turn", f"Ждёт своей очереди: впереди тяжёлых заданий — {max(1, ahead)}"), None
        _make_room(short.kind)
        return (short.kind, f"Ждёт: {short.text}.{_biggest(short.kind)}"), None
    lock = MachineLock(LOCK, ticket.job, title=ticket.title)
    try:
        lock.acquire(timeout=0, poll=0.01)
    except Busy:  # another BuildBible program of this computer (an agent's server) works on something heavy
        with LINE.guard:
            LINE.now = None
            LINE.waiting.append(ticket)
            LINE.waiting.sort(key=lambda t: t.order)
        info = holder(LOCK) or {}
        return ("turn", f"Ждёт видеокарту: идёт «{info.get('title') or info.get('owner') or 'другое задание'}»"), None
    with LINE.guard:
        for other in LINE.waiting:
            other.passed += other.order < ticket.order
        LINE.kept = ("", 0.0)
    return None, (lock, None if loaded else now)


def enter(job: str, title: str, key: str, needs: Needs, *, cancelled: Callable[[], bool],
          nowait: Callable[[], bool], say: Callable[[str, str], None]) -> Pass:
    """Wait for the turn and for room, then hold both until ``Pass.close``. ``say(what, words)`` is told each time
    the reason changes: ``what`` is ``turn`` or what is short (``ROOM``). Raises ``Cancelled``."""
    known = expected(key, needs)
    with LINE.guard:
        LINE.count += 1
        ticket = _Ticket(job, title, known, LINE.count)
        LINE.waiting.append(ticket)
    told = None
    try:
        while True:
            if cancelled():
                raise Cancelled(job)
            why, got = _step(ticket, nowait())
            if got is not None:
                return Pass(ticket, key, *got)
            if why != told:
                say(*why)
                told = why
            time.sleep(POLL)
    except BaseException:
        with LINE.guard:
            if ticket in LINE.waiting:
                LINE.waiting.remove(ticket)
        _let_go()
        raise


def keep_model(job: str) -> bool:
    """Asked by the working job before it unloads its model: True when the next in the line works with the same one,
    so the model stays, and the next job does not have to find room for what is loaded already."""
    with LINE.guard:
        mine = LINE.now
        if mine is None or mine.job != job or not mine.model:
            return False
        if not any(t.model == mine.model for t in LINE.waiting):
            return False
        LINE.kept = (mine.model, time.monotonic())
        return True


def _let_go() -> None:
    """A model was left loaded for the next job, and that job has gone from the line: it is unloaded now."""
    with LINE.guard:
        kept = LINE.kept[0]
        if not kept or LINE.now is not None or any(t.model == kept for t in LINE.waiting):
            return
    _ask_idle()


def _make_room(kind: str) -> None:
    """Ask idle services to unload the models they keep (now and then, never while a heavy job works anywhere)."""
    if kind not in ("ram", "vram"):
        return
    with LINE.guard:
        if LINE.now is not None or time.monotonic() - LINE.asked < SETTLE:
            return
        if any(_loaded(t.model) for t in LINE.waiting):
            return  # it is loaded for the next in the line
        LINE.asked = time.monotonic()
    _ask_idle()


def _ask_idle() -> None:
    if holder(LOCK):
        return
    from . import services
    with LINE.guard:
        LINE.kept = ("", 0.0)  # what was loaded is not counted as loaded any more
    try:
        services.free_idle(state_dir())
    except Exception:  # noqa: BLE001 - a courtesy to the waiting job: a damaged description of a service is not its fault
        pass
