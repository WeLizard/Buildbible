"""Heavy work goes one at a time and only when the computer has room (onboarding/heavy.py; foundation О3).

The readings of the computer are set by the test: nothing here loads the machine it runs on.
"""
import http.server
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from pydantic import BaseModel

from buildbible.onboarding import engines, environment, heavy, jobs, machine, services
from buildbible.server.app import create_app
from conftest import owner_client


class Nothing(BaseModel):
    pass


class Machine:
    """A computer of 64 GB with a card of 16 GB, as busy as the test says."""

    def __init__(self):
        self.ram, self.vram, self.cpu = 20.0, 2.0, 10.0

    def measure(self):
        return heavy.Reading((self.ram, 64.0), ((self.vram, 16.0),), self.cpu)


def _said(text):
    """As it is shown: a number and its unit never part at the end of a line."""
    return re.sub(r"(?<=\d) (?=ГБ|%)", "\u00a0", text)


def _wait(predicate, timeout=30.0, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.03)
    raise AssertionError(f"timeout: {what}")


@pytest.fixture
def pc(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    pc = Machine()
    monkeypatch.setattr(heavy, "measure", pc.measure)
    monkeypatch.setattr(heavy, "READ_TTL", 0.0)
    monkeypatch.setattr(heavy, "POLL", 0.03)
    monkeypatch.setattr(heavy.process_load, "snapshot", lambda max_age=0: {
        "available": True, "ram": {"items": [{"name": "BigEditor", "processes": 2, "gb": 21.4}]},
        "vram": {"items": [{"name": "Painter", "processes": 1, "gb": 9.0}]}})
    yield pc
    for name in [n for n in jobs.OPERATIONS if n.startswith("hv-")]:
        jobs.OPERATIONS.pop(name)


@pytest.fixture
def studio(tmp_path, pc):
    product = tmp_path / "product"
    product.mkdir()
    (product / "README.md").write_text("# Demo\n", encoding="utf-8")
    client = owner_client(create_app(tmp_path / "state" / "bb.db"))
    made = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "comp")}).json()
    return client, Path(made["companion"]), made["project_id"]


def _op(name, done=None, gate=None, title="Тяжёлая работа", **kw):
    def run(inputs, params, out):
        if done is not None:
            done.append(name)
        if gate is not None:
            gate.wait(30)
        (out / "r.txt").write_text("ok", encoding="utf-8")
        return {"r": out / "r.txt"}
    return jobs.register(jobs.Operation(name, title, [], Nothing, run, ["r"], **kw))


def _takes(ram=0.0, vram=0.0, model=""):
    return lambda params: heavy.Needs(ram, vram, model)


def _start(companion, name):
    return jobs.start_job(companion, "owner", name, {}, {}, background=True)["id"]


def _status(companion, job):
    return jobs.job_state(companion, job)["status"]


def _waiting(companion, job, kind):
    def told():
        progress = jobs.job_state(companion, job)["progress"] or {}
        return progress if progress.get("waiting") == kind else None
    return _wait(told, what=f"the job waits: {kind}")


# ---- the rule --------------------------------------------------------------------------------------------

def _short(needs, now, how="said", **worked):
    return heavy.shortage(heavy.Known(needs, how, **worked), now)


def test_taken_plus_needed_must_stay_under_ninety_percent():
    calm = heavy.Reading((20.0, 64.0), ((2.0, 16.0),), 10.0)
    assert _short(heavy.Needs(33, 8), calm) is None
    short = _short(heavy.Needs(ram_gb=33), heavy.Reading((40.0, 64.0), (), None))
    assert short.kind == "ram" and short.text == _said("не хватает памяти — нужно 33 ГБ, а до порога 90 % свободно 18 ГБ")
    assert _short(heavy.Needs(ram_gb=33), heavy.Reading((40.0, 64.0)), "measured").text.startswith(_said("не хватает памяти — нужно около 33 ГБ"))
    # heavy, but nobody can say how much: only the limit counts
    assert _short(heavy.Needs(), heavy.Reading((57.0, 64.0))) is None
    assert _short(heavy.Needs(), heavy.Reading((58.0, 64.0))).text == _said("память занята на 91 %, порог 90 %")
    assert _short(heavy.Needs(vram_gb=12), heavy.Reading((20.0, 64.0), ((5.0, 16.0),))).kind == "vram"
    assert _short(heavy.Needs(vram_gb=12), heavy.Reading((20.0, 64.0), ((5.0, 16.0), (1.0, 24.0)))) is None, "one card with room is enough"
    assert _short(heavy.Needs(), heavy.Reading((20.0, 64.0), (), 97.0)).text == _said("процессор занят на 97 %, порог 90 %")
    assert _short(heavy.Needs(33, 8), heavy.Reading()) is None, "a reading the system does not give is no obstacle"


def test_work_nobody_has_measured_yet_asks_for_a_share_of_the_memory():
    unknown = heavy.expected("x/new", heavy.Needs(model="new"))
    assert unknown.how == "unknown"
    assert heavy.shortage(unknown, heavy.Reading((40.0, 64.0), ((8.0, 16.0),))) is None
    text = heavy.shortage(unknown, heavy.Reading((52.0, 64.0), ((2.0, 16.0),))).text
    assert text == _said("для первого запуска мало памяти — до порога 90 % свободно 5,6 ГБ, "
                    "а сколько займёт задание, ещё не измерено")
    assert heavy.shortage(unknown, heavy.Reading((20.0, 64.0), ((10.0, 16.0),))).kind == "vram"


def test_the_processor_is_read_as_a_percent(tmp_path):
    assert 0 <= environment.cpu_busy_now(0.05) <= 100
    stat = tmp_path / "stat"
    stat.write_text("cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 1 1 1 1\n", encoding="ascii")
    if sys.platform != "win32":
        assert environment._cpu_times(stat) == (850.0, 1000.0)


# ---- a job waits and starts by itself --------------------------------------------------------------------

def test_a_job_waits_for_memory_says_why_and_starts_by_itself(studio, pc):
    client, companion, pid = studio
    _op("hv-big", needs=_takes(ram=33))
    pc.ram = 40.0
    job = _start(companion, "hv-big")
    told = _waiting(companion, job, "ram")
    assert told["text"] == _said("Ждёт: не хватает памяти — нужно 33 ГБ, а до порога 90 % свободно 18 ГБ. "
                                 "Больше всех занимает BigEditor: 21 ГБ.")
    row = next(j for j in client.get("/api/machine/status").json()["queued"] if j["job"] == job)
    assert row["waits"] == told["text"] and row["can_hurry"] is True
    time.sleep(0.2)
    assert _status(companion, job) == "queued"
    pc.ram = 20.0  # the owner closed the editor
    done = _wait(lambda: (s := jobs.job_state(companion, job))["finished"] and s, what="the job starts by itself")
    assert done["status"] == "preview" and not done["progress"].get("waiting") and not done["progress"]["text"]


def test_only_the_owner_may_tell_a_job_not_to_wait(studio, pc):
    client, companion, pid = studio
    _op("hv-hurry", gpu=True)
    pc.vram = 15.5
    job = _start(companion, "hv-hurry")
    assert _said("видеопамять занята на 97 %") in _waiting(companion, job, "vram")["text"]
    with pytest.raises(ValueError, match="только владелец"):
        jobs.hurry_job(companion, "agent:helper", job)
    assert _status(companion, job) == "queued"
    assert client.post(f"/api/connected/{pid}/jobs/{job}/hurry").status_code == 200
    _wait(lambda: _status(companion, job) == "preview", what="the job goes on")
    assert client.post(f"/api/connected/{pid}/jobs/{job}/hurry").status_code == 409, "a finished job waits for nothing"


def test_a_waiting_job_can_be_stopped_and_leaves_the_line(studio, pc):
    _, companion, _ = studio
    _op("hv-stop", needs=_takes(ram=50))
    pc.ram = 40.0
    job = _start(companion, "hv-stop")
    _waiting(companion, job, "ram")
    assert jobs.cancel_job(companion, "owner", job)["status"] == "cancelled"
    _wait(lambda: not heavy.LINE.waiting, what="the line is empty")


def test_a_need_the_computer_can_never_meet_is_refused_at_once(studio, pc):
    _, companion, _ = studio
    _op("hv-huge", needs=_takes(ram=70), title="Огромная модель")
    with pytest.raises(ValueError, match=_said("Огромная модель: нужно 70 ГБ памяти, а на этом компьютере 64 ГБ")):
        _start(companion, "hv-huge")
    assert jobs.list_jobs(companion) == []


# ---- the line --------------------------------------------------------------------------------------------

def test_a_small_job_is_not_held_by_a_big_one_that_waits_for_memory(studio, pc):
    _, companion, _ = studio
    done = []
    _op("hv-big", done, needs=_takes(ram=33))
    _op("hv-small", done, needs=_takes(ram=4))
    pc.ram = 40.0
    big = _start(companion, "hv-big")
    _waiting(companion, big, "ram")
    small = _start(companion, "hv-small")
    _wait(lambda: _status(companion, small) == "preview", what="the small job")
    assert _status(companion, big) == "queued" and done == ["hv-small"]


def test_jobs_of_one_model_go_in_a_row_but_the_first_in_line_is_not_passed_for_ever(studio, pc, monkeypatch):
    _, companion, _ = studio
    monkeypatch.setattr(heavy, "OVERTAKE", 2)
    done, gate = [], threading.Event()
    _op("hv-a0", done, gate, needs=_takes(model="a"))
    for name in ("hv-b", *(f"hv-a{n}" for n in range(1, 5))):
        _op(name, done, needs=_takes(model=name[3]))
    ids = [_start(companion, "hv-a0")]
    _wait(lambda: done == ["hv-a0"], what="the first works")
    for name in ("hv-b", "hv-a1", "hv-a2", "hv-a3"):
        ids.append(_start(companion, name))
        _wait(lambda: len(heavy.LINE.waiting) == len(ids) - 1, what="in the line")
    assert "идёт «Тяжёлая работа»" in _waiting(companion, ids[1], "turn")["text"]
    gate.set()
    _wait(lambda: all(_status(companion, j) == "preview" for j in ids), what="all of them")
    assert done == ["hv-a0", "hv-a1", "hv-a2", "hv-b", "hv-a3"]


def test_a_heavy_job_of_another_process_is_waited_out_by_name(studio, pc, tmp_path):
    _, companion, _ = studio
    code = ("import sys\nfrom buildbible.onboarding import heavy\nfrom buildbible.onboarding.machine_lock import MachineLock\n"
            "with MachineLock(heavy.LOCK, 'j-other', title='Ролик соседа'):\n    print('held', flush=True)\n    sys.stdin.readline()\n")
    other = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline().strip() == "held"
        _op("hv-second", gpu=True)
        job = _start(companion, "hv-second")
        assert _waiting(companion, job, "turn")["text"] == "Ждёт видеокарту: идёт «Ролик соседа»"
        other.stdin.write("\n")
        other.stdin.flush()
        _wait(lambda: _status(companion, job) == "preview", what="the job after the neighbour")
    finally:
        other.kill()
        other.wait()


def test_waiting_heavy_jobs_do_not_hold_up_the_light_ones(studio, pc, monkeypatch):
    _, companion, _ = studio
    monkeypatch.setattr(jobs, "_WORKERS", threading.BoundedSemaphore(1))
    _op("hv-wait", gpu=True)
    _op("hv-light")
    pc.ram = 60.0
    waits = _start(companion, "hv-wait")
    _waiting(companion, waits, "ram")
    light = _start(companion, "hv-light")
    _wait(lambda: _status(companion, light) == "preview", what="the light job")
    assert _status(companion, waits) == "queued"
    _wait(lambda: jobs._key(companion, light) not in jobs.ACTIVE, what="the light one left")
    jobs.cancel_job(companion, "owner", waits)


def test_a_place_is_given_back_where_it_was_taken(studio, pc, monkeypatch):
    _, companion, _ = studio
    mine, gate = threading.BoundedSemaphore(1), threading.Event()
    monkeypatch.setattr(jobs, "_WORKERS", mine)
    _op("hv-long", gate=gate)
    job = _start(companion, "hv-long")
    _wait(lambda: _status(companion, job) == "running", what="at work")
    monkeypatch.setattr(jobs, "_WORKERS", threading.BoundedSemaphore(1))
    gate.set()
    _wait(lambda: jobs._key(companion, job) not in jobs.ACTIVE, what="the worker left")
    assert mine.acquire(blocking=False)


def test_a_model_left_loaded_is_not_asked_room_for_again(studio, pc):
    _, companion, _ = studio
    kept = []

    def run(inputs, params, out):
        pc.vram = 14.0  # the model is in the video memory of a program that stays running
        if not kept:
            _wait(lambda: heavy.LINE.waiting, what="the next one stands in the line")
        kept.append(jobs.keep_model())
        if not kept[-1]:
            pc.vram = 2.0
        (out / "r.txt").write_text("ok", encoding="utf-8")
        return {"r": out / "r.txt"}

    jobs.register(jobs.Operation("hv-same", "Модель", [], Nothing, run, ["r"], needs=_takes(vram=12)))
    ids = [_start(companion, "hv-same") for _ in range(2)]
    _wait(lambda: all(_status(companion, j) == "preview" for j in ids), what="both")
    assert kept == [True, False], "the last one unloads it"


# ---- measured on earlier runs -----------------------------------------------------------------------------

def test_what_a_job_took_is_measured_and_remembered(studio, pc, monkeypatch):
    _, companion, _ = studio
    monkeypatch.setattr(heavy, "MEASURE_EVERY", 0.02)
    monkeypatch.setattr(heavy, "MEASURE_FROM", 0.0)

    def run(inputs, params, out):
        pc.ram, pc.vram = 32.0, 9.0
        time.sleep(0.3)
        pc.ram, pc.vram = 20.0, 2.0
        (out / "r.txt").write_text("ok", encoding="utf-8")
        return {"r": out / "r.txt"}

    jobs.register(jobs.Operation("hv-measured", "Модель", [], Nothing, run, ["r"], gpu=True))
    job = _start(companion, "hv-measured")
    _wait(lambda: jobs._key(companion, job) not in jobs.ACTIVE, what="the worker left")
    known = heavy.expected("hv-measured/hv-measured", heavy.Needs(model="hv-measured"))
    assert known == heavy.Known(heavy.Needs(12.0, 7.0, "hv-measured"), "measured", 20.0, 2.0)
    pc.vram = 8.0
    again = _start(companion, "hv-measured")
    assert _said("нужно около 7 ГБ, а до порога 90 % свободно 6,4 ГБ") in _waiting(companion, again, "vram")["text"]
    jobs.cancel_job(companion, "owner", again)


CALM = heavy.Reading((20.0, 64.0), ((1.5, 16.0),), 10.0)


def _ran(*runs, key="x/y", start=CALM, worked=True):
    for ram, vram in runs:
        heavy._remember(key, (ram, vram), start, worked)


def _needs_of(key="x/y", **said):
    needs = heavy.expected(key, heavy.Needs(**said)).needs
    return needs.ram_gb, needs.vram_gb


def test_one_odd_run_does_not_decide_and_a_loaded_model_does_not_hide_the_need(pc):
    _ran((4, 0), (30, 0), (4.2, 0))
    assert _needs_of() == (4.2, 0.0), "another program grew during one run"
    _ran((13, 13), *[(0.1, 0.1)] * 6, key="x/kept")
    assert _needs_of("x/kept") == (13.0, 13.0), "the server kept the model: its later runs say nothing"
    assert _needs_of(ram_gb=33) == (33.0, 0.0), "a run never argues a stated need down"
    _ran((0.1, 0.0), (0.0, 0.1), key="x/light")
    assert heavy.expected("x/light", heavy.Needs()).how == "measured" and _needs_of("x/light") == (0.0, 0.0)


def test_a_failed_run_is_remembered_only_when_it_took_more(pc):
    _ran((10, 5))
    _ran((3, 2), worked=False)
    assert _needs_of() == (10.0, 5.0)
    _ran((40, 5), worked=False)
    assert _needs_of() == (40.0, 5.0)
    assert heavy.expected("x/y", heavy.Needs()).ram_from == 20.0, "a failed run does not prove one may start from there"


def test_a_job_that_took_all_there_was_may_start_again_from_the_same_state(pc):
    _ran((2, 13.5))
    known = heavy.expected("x/y", heavy.Needs())
    assert heavy.shortage(known, CALM) is None, "an idle computer: waiting would last for ever"
    assert heavy.shortage(known, heavy.Reading((20.0, 64.0), ((2.2, 16.0),))) is None, "a browser took a little"
    assert heavy.shortage(known, heavy.Reading((20.0, 64.0), ((6.0, 16.0),))).kind == "vram"
    _ran((43, 0), key="x/strained")  # 63 of 64 GB: it worked, but the computer hardly did
    assert heavy.shortage(heavy.expected("x/strained", heavy.Needs()), CALM).kind == "ram"


def test_a_damaged_book_of_runs_costs_the_knowledge_and_not_the_job(pc):
    for broken in ("[1]", '{"runs": [1]}', '{"runs": {"x/y": [{"ram_gb": "много", "vram_gb": 1}, 5]}}', "{"):
        heavy._book().parent.mkdir(parents=True, exist_ok=True)
        heavy._book().write_text(broken, encoding="utf-8")
        assert heavy.expected("x/y", heavy.Needs()).how == "unknown"
        _ran((4, 0))
        assert _needs_of() == (4.0, 0.0)


def test_a_model_kept_for_a_job_that_left_the_line_is_unloaded(studio, pc, monkeypatch):
    _, companion, _ = studio
    asked, gate = [], threading.Event()
    monkeypatch.setattr(services, "free_idle", lambda state: asked.append(state))

    def run(inputs, params, out):
        gate.wait(30)
        assert jobs.keep_model()
        pc.ram = 60.0
        jobs.cancel_job(companion, "owner", ids[1])
        _wait(lambda: not heavy.LINE.waiting, what="the next one left")
        (out / "r.txt").write_text("ok", encoding="utf-8")
        return {"r": out / "r.txt"}

    jobs.register(jobs.Operation("hv-kept", "Модель", [], Nothing, run, ["r"], needs=_takes(vram=5, model="m")))
    ids = [_start(companion, "hv-kept")]
    _wait(lambda: heavy.LINE.now, what="the first works")
    ids.append(_start(companion, "hv-kept"))
    _wait(lambda: heavy.LINE.waiting, what="the second stands in the line")
    gate.set()
    _wait(lambda: asked, what="idle services are asked to unload")
    assert not heavy._loaded("m") and _status(companion, ids[0]) == "preview"


def test_a_damaged_list_of_services_does_not_fail_a_waiting_job(studio, pc, tmp_path):
    _, companion, _ = studio
    path = tmp_path / "state" / "workbench" / "backends.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{", encoding="utf-8")
    _op("hv-patient", needs=_takes(ram=33))
    pc.ram = 40.0
    job = _start(companion, "hv-patient")
    _waiting(companion, job, "ram")
    pc.ram = 20.0
    _wait(lambda: _status(companion, job) == "preview", what="the job")


# ---- engines ----------------------------------------------------------------------------------------------

def test_an_engine_is_as_heavy_as_what_it_loads(monkeypatch):
    slot = engines.parse_slot({"id": "hv-slot", "title": "Слот", "outputs": ["r"], "gpu": True})
    light = engines.parse_slot({"id": "hv-light", "title": "Слот", "outputs": ["r"]})
    here = engines.Executor("hv-here", lambda *a: {}, lambda *a: None)
    away = engines.Executor("hv-away", lambda *a: {}, lambda *a: None, elsewhere=lambda e, s: True)
    monkeypatch.setitem(engines.EXECUTORS, "hv-here", here)
    monkeypatch.setitem(engines.EXECUTORS, "hv-away", away)

    def needs(slot, executor, **body):
        engine = engines.parse_engine({"id": "hv-engine", "title": "Движок", "slot": slot.id, "executor": executor, "body": body})
        monkeypatch.setitem(engines.ENGINES, engine.id, engine)
        return engines._needs(slot)(engines.params_model(slot, [engine])())

    assert needs(slot, "hv-here") == heavy.Needs(model="hv-engine")
    assert needs(slot, "hv-here", gpu=False) is None, "an engine of the processor"
    assert needs(slot, "hv-here", heavy={"ram_gb": 33, "vram_gb": 8}) == heavy.Needs(33, 8, "hv-engine")
    assert needs(slot, "hv-away") is None, "the work is done on another computer"
    assert needs(light, "hv-here") is None and needs(light, "hv-here", gpu=True) == heavy.Needs(model="hv-engine")
    with pytest.raises(ValueError, match="сколько нужно памяти"):
        needs(slot, "hv-here", heavy={"ram_gb": "много"})


def test_the_shipped_engines_say_where_they_work(tmp_path):
    jobs.load_operations(tmp_path)
    weight = lambda op, engine: jobs._needs(jobs.OPERATIONS[op], jobs.OPERATIONS[op].params.model_construct(engine=engine))
    for op, engine in (("image-to-model", "comfy-3d-game"), ("model-texture-from-image", "ultratex-10"), ("image-to-video", "wan22")):
        assert weight(op, engine).model == engine, "a local model shares the card with the others"
    for op, engine in (("image-to-model", "tripo-api"), ("text-to-image", "gemini-image"), ("text-to-image", "codex-image")):
        assert weight(op, engine) is None, "a service in the net does not load this computer"


# ---- programs ----------------------------------------------------------------------------------------------

def _entry(tmp_path, ident, **raw):
    argv = [sys.executable, "-c", "import time; time.sleep(60)"]
    services.add(tmp_path / "state", ident, {"title": "Редактор", "start": {"argv": argv}, **raw})


def test_a_program_is_not_started_silently_on_a_busy_computer(studio, pc, tmp_path):
    client, _, _ = studio
    _entry(tmp_path, "editor", kind="program")
    pc.ram = 60.0
    refused = client.post("/api/services/editor/start")
    assert refused.status_code == 409
    assert refused.json()["detail"] == _said("Компьютер занят: память занята на 94 %, порог 90 %. "
                                             "Больше всех занимает BigEditor: 21 ГБ.")
    assert client.get("/api/services/editor/status").json()["state"] == "stopped"
    try:
        assert client.post("/api/services/editor/start?anyway=true").json()["result"] == "started", "the owner has decided"
        assert client.post("/api/services/editor/start").json()["result"] == "already_running", "nothing new to start"
    finally:
        services.stop(tmp_path / "state", "editor")
    pc.ram = 20.0
    try:
        assert client.post("/api/services/editor/start").json()["result"] == "started"
    finally:
        services.stop(tmp_path / "state", "editor")


def test_a_small_server_is_started_on_a_busy_computer_and_a_heavy_one_is_not(pc, tmp_path):
    state = tmp_path / "state"
    _entry(tmp_path, "small", kind="service", health_url="http://127.0.0.1:9/")
    _entry(tmp_path, "models", kind="service", health_url="http://127.0.0.1:9/", heavy={"ram_gb": 30})
    pc.ram = 40.0
    with pytest.raises(services.ComputerBusy, match=_said("нужно 30 ГБ")):
        services.start(state, "models")
    pc.ram = 60.0
    try:
        assert services.start(state, "small")["result"] == "started"
    finally:
        services.stop(state, "small")


class _Generator(http.server.BaseHTTPRequestHandler):
    queue, freed = {}, []

    def _say(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._say(type(self).queue if self.path == "/queue" else {})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        type(self).freed.append(self.path)
        self._say({})

    def log_message(self, *args):
        pass


def test_an_idle_generator_gives_its_memory_to_a_waiting_job_and_a_busy_one_is_left_alone(studio, pc, tmp_path):
    _, companion, _ = studio
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Generator)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, state = f"http://127.0.0.1:{server.server_port}", tmp_path / "state"
    services.add(state, "generator", {"kind": "service", "title": "Генератор", "health_url": f"{base}/", "free": {
        "url": f"{base}/free", "body": {}, "when_empty": {"url": f"{base}/queue", "keys": ["running", "pending"]}}})
    try:
        _Generator.freed = []
        for queue in ({"running": [1], "pending": []}, {"pending": []}, ["?"]):
            _Generator.queue = queue
            assert services.free_idle(state) == [] and _Generator.freed == [], "busy, or it does not say"
        _Generator.queue = {"running": [], "pending": []}
        _op("hv-card", gpu=True)
        pc.vram = 15.5
        job = _start(companion, "hv-card")
        _wait(lambda: _Generator.freed == ["/free"], what="the idle generator is asked")
        pc.vram = 3.0
        _wait(lambda: _status(companion, job) == "preview", what="the job")
    finally:
        server.shutdown()


def test_the_machine_bar_counts_a_waiting_job(studio, pc):
    _, companion, pid = studio
    _op("hv-seen", gpu=True)
    pc.cpu = 99.0
    job = _start(companion, "hv-seen")
    _waiting(companion, job, "cpu")
    items, _, counts = machine._all_jobs([{"id": pid, "name": "Demo", "companion": str(companion)}])
    assert counts["queued"] == counts["waiting_gpu"] == 1 and "процессор" in items[0]["waits"]
    pc.cpu = 5.0
    _wait(lambda: _status(companion, job) == "preview", what="the job")
