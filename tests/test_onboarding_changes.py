"""Owner changes reach agents at session start and while they work (scenario 2, WeLizard/BuildBible#1)."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from buildbible.onboarding import changes as ch
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.changes import ack, detect_queue_changes, hook, pending, record_owner_event


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _adopted(tmp_path):
    product = tmp_path / "product"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n- [~] **T2 Звук.**\n")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return product, companion


def test_gpt6_contract_partial_handling_does_not_block_later_events(tmp_path):
    _, companion = _adopted(tmp_path)
    q1 = record_owner_event(companion, "answer", "Q1", "Да, делаем мягкие тени")
    t2 = record_owner_event(companion, "cancel", "T2", "Звук пока не нужен")
    q3 = record_owner_event(companion, "answer", "Q3", "Камера сверху")
    ack(companion, "claude", [q1["id"]], "applied")
    ack(companion, "claude", [t2["id"]], "acknowledged")
    ack(companion, "claude", [q3["id"]], "deferred")
    assert [e["id"] for e in pending(companion, "claude")] == [q3["id"]]
    ack(companion, "claude", [q1["id"]], "applied")  # repeating an ack changes nothing
    later = record_owner_event(companion, "note", "T1", "Добавь дождь")
    assert [e["id"] for e in pending(companion, "claude")] == [q3["id"], later["id"]]
    assert len(pending(companion, "codex")) == 4, "every agent has its own acknowledgements"


def test_direct_queue_edits_become_events(tmp_path):
    product, companion = _adopted(tmp_path)
    assert detect_queue_changes(companion) == []  # first run takes the snapshot
    _write(product, "TASKS.md", "- [x] **T1 Сцена.**\n- [~] **T2 Звук.**\n- [ ] **T3 Свет.**\n")
    kinds = sorted(e["kind"] for e in detect_queue_changes(companion))
    assert kinds == ["queue_added", "queue_removed"], "a done item leaves the live queue; a new one appears"
    assert detect_queue_changes(companion) == []


def test_hook_announces_once_at_start_and_while_working(tmp_path):
    _, companion = _adopted(tmp_path)
    payload = {"hook_event_name": "PostToolUse", "session_id": "s1"}
    assert hook(companion, "claude", payload) == {}
    record_owner_event(companion, "note", "T1", "Срочно: другой ракурс")
    first = hook(companion, "claude", payload)["hookSpecificOutput"]
    assert first["hookEventName"] == "PostToolUse" and "1 неучтённых изменений" in first["additionalContext"]
    assert "другой ракурс" not in first["additionalContext"], "only counts, never the owner's text"
    assert hook(companion, "claude", payload) == {}, "announced once per session"
    start = hook(companion, "claude", {"hook_event_name": "SessionStart", "session_id": "s2"})
    assert "1 неучтённых изменений" in start["hookSpecificOutput"]["additionalContext"], "a new session sees what is pending"


def test_cli_hook_never_breaks_the_session(tmp_path):
    _, companion = _adopted(tmp_path)
    src = Path(__file__).resolve().parents[1] / "src"
    run = lambda *a, stdin="": subprocess.run([sys.executable, "-m", "buildbible.cli", *a], input=stdin,
                                              capture_output=True, text=True, encoding="utf-8",
                                              # Windows needs SystemRoot to initialise Winsock (_overlapped).
                                              env={**({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
                                                   "PYTHONPATH": str(src), "PATH": "", "PYTHONIOENCODING": "cp1252"})
    assert run("note", str(companion), "cancel", "Не нужно", "--target", "T2").returncode == 0
    out = run("hook", str(companion), "--agent", "claude", stdin=json.dumps({"hook_event_name": "SessionStart"}))
    assert out.returncode == 0 and "BuildBible: 1" in out.stdout
    assert run("hook", str(companion), "--agent", "claude", stdin="not json").returncode == 0
    assert run("hook", str(tmp_path / "missing"), "--agent", "claude", stdin="{}").returncode == 0
    listing = run("changes", str(companion), "--agent", "claude")
    assert "отмена задачи `T2`: Не нужно" in listing.stdout


def test_a_crash_between_journal_and_snapshot_loses_and_duplicates_nothing(tmp_path, monkeypatch):
    """Review on #14: the owner's direct edit must survive a crash in the middle of detection."""
    import buildbible.onboarding.changes as ch
    product, companion = _adopted(tmp_path)
    ch.detect_queue_changes(companion)
    _write(product, "TASKS.md", "- [!] **T1 Сцена.**\n- [x] **T2 Звук.**\n- [ ] **T3 Свет.**\n")
    real, calls = ch._append_locked, []

    def crash_on_second(companion_dir, event):
        calls.append(event["id"])
        if len(calls) == 2:
            raise OSError("power cut")
        return real(companion_dir, event)

    monkeypatch.setattr(ch, "_append_locked", crash_on_second)
    try:
        ch.detect_queue_changes(companion)
    except OSError:
        pass
    monkeypatch.setattr(ch, "_append_locked", real)
    ch.detect_queue_changes(companion)
    events = ch.read_events(companion)
    assert sorted(e["kind"] for e in events) == ["queue_added", "queue_removed", "status_changed"]
    assert len({e["id"] for e in events}) == len(events) == 3
    assert ch.detect_queue_changes(companion) == []


def test_concurrent_acks_from_separate_processes_are_all_kept(tmp_path):
    import time
    _, companion = _adopted(tmp_path)
    ids = [record_owner_event(companion, "note", f"T{n}", f"n{n}")["id"] for n in range(300)]
    go = tmp_path / "go"
    src = Path(__file__).resolve().parents[1] / "src"
    code = ("import sys, os, time; from buildbible.onboarding.changes import ack\n"
            "while not os.path.exists(sys.argv[2]): time.sleep(0.005)\n"
            "for e in sys.argv[3:]: ack(sys.argv[1], 'claude', [e], 'applied')\n")
    procs = [subprocess.Popen([sys.executable, "-c", code, str(companion), str(go), *half],
                              env={"PYTHONPATH": str(src), "PATH": "", "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")})
             for half in (ids[0::2], ids[1::2])]
    time.sleep(1.0)  # both interpreters are up and waiting
    go.write_text("go")
    assert all(p.wait(timeout=300) == 0 for p in procs)
    assert pending(companion, "claude") == [], "no acknowledgement overwrote another"


def test_a_corrupted_journal_is_reported_not_hidden(tmp_path):
    from buildbible.onboarding.changes import journal_errors, read_events, render_changes
    _, companion = _adopted(tmp_path)
    record_owner_event(companion, "note", "T1", "один")
    with (companion / "events" / "events.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"id": "e-torn", "kind": "no')  # torn by a crash
    second = record_owner_event(companion, "note", "T2", "два")
    assert [e["text"] for e in read_events(companion)] == ["один", "два"], "the next event is not swallowed"
    assert journal_errors(companion) == [2]
    assert "Журнал событий повреждён" in render_changes(pending(companion, "claude"), "claude", journal_errors(companion))
    assert second["id"] in {e["id"] for e in pending(companion, "claude")}


def test_an_id_scheme_change_is_not_reported_as_removed_and_added(tmp_path):
    import buildbible.onboarding.changes as ch
    _, companion = _adopted(tmp_path)
    ch.detect_queue_changes(companion)
    snap = companion / "events" / "queue_snapshot.json"
    data = json.loads(snap.read_text(encoding="utf-8"))
    data["items"] = {"old-" + k: v for k, v in data["items"].items()}  # ids from an older scheme
    data["ids"] = 1
    snap.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert ch.detect_queue_changes(companion) == []



def test_two_different_tasks_with_the_same_title_are_both_reported(tmp_path):
    import buildbible.onboarding.changes as ch
    product, companion = _adopted(tmp_path)
    ch.detect_queue_changes(companion)
    _write(product, "TASKS.md", "- [~] **T2 Звук.**\n- [ ] **T9 Сцена.**\n")  # T1 closed, T9 is new
    assert sorted(e["kind"] for e in ch.detect_queue_changes(companion)) == ["queue_added", "queue_removed"]


def test_hook_is_silent_in_other_projects(tmp_path):
    product, companion = _adopted(tmp_path)
    record_owner_event(companion, "note", "T1", "Срочно")
    elsewhere = tmp_path / "other-project"
    elsewhere.mkdir()
    assert hook(companion, "claude", {"hook_event_name": "SessionStart", "session_id": "x", "cwd": str(elsewhere)}) == {}
    inside = hook(companion, "claude", {"hook_event_name": "SessionStart", "session_id": "y", "cwd": str(product)})
    assert "1 неучтённых изменений" in inside["hookSpecificOutput"]["additionalContext"]


def test_user_prompt_submit_injects_fresh_owner_items_once(tmp_path):
    product, companion = _adopted(tmp_path)
    payload = {"hook_event_name": "UserPromptSubmit", "session_id": "u1", "cwd": str(product)}
    assert hook(companion, "claude", payload) == {}
    record_owner_event(companion, "answer", "Q1", "Секретный текст ответа")
    out = hook(companion, "claude", payload)["hookSpecificOutput"]
    assert out["hookEventName"] == "UserPromptSubmit"
    assert "1 неучтённых изменений" in out["additionalContext"] and "ответ владельца `Q1`" in out["additionalContext"]
    assert "Секретный текст" not in out["additionalContext"], "never the owner's text"
    assert hook(companion, "claude", payload) == {}, "not shown twice"
    assert hook(companion, "claude", {**payload, "cwd": str(tmp_path / "elsewhere")}) == {}


def test_user_prompt_submit_names_snapshot_files_and_skips_private(tmp_path):
    product, companion = _adopted(tmp_path)
    from buildbible.onboarding import changes as ch
    ch._record(companion, "owner", "snapshot_added", "T1", "вид сверху", path="snapshots/s1")
    ch._record(companion, "owner", "note", "T1", "только мне", private=True)
    out = hook(companion, "claude", {"hook_event_name": "UserPromptSubmit", "session_id": "u2",
                                     "cwd": str(product)})["hookSpecificOutput"]["additionalContext"]
    assert "1 неучтённых" in out and "snapshots/s1" in out and "только мне" not in out


def test_stop_blocks_once_per_new_owner_items_and_never_when_active(tmp_path):
    product, companion = _adopted(tmp_path)
    payload = {"hook_event_name": "Stop", "session_id": "st1", "cwd": str(product)}
    assert hook(companion, "claude", payload) == {}
    # seen at the start of the chat: not held at the end
    record_owner_event(companion, "note", "T1", "до начала")
    hook(companion, "claude", {"hook_event_name": "UserPromptSubmit", "session_id": "st1", "cwd": str(product)})
    assert hook(companion, "claude", payload) == {}
    record_owner_event(companion, "cancel", "T2", "отмена посреди хода")
    assert hook(companion, "claude", {**payload, "stop_hook_active": True}) == {}, "client loop flag"
    out = hook(companion, "claude", payload)
    assert out["decision"] == "block" and "отмена задачи `T2`" in out["reason"]
    assert "отмена посреди хода" not in out["reason"]
    assert hook(companion, "claude", payload) == {}, "the same items hold the stop only once"
    record_owner_event(companion, "answer", "Q9", "ещё")
    assert hook(companion, "claude", payload)["decision"] == "block", "a new item set holds again"


def test_stop_ignores_private_agent_and_other_project(tmp_path):
    product, companion = _adopted(tmp_path)
    from buildbible.onboarding import changes as ch
    ch._record(companion, "owner", "note", "T1", "личное", private=True)
    ch.record_agent_event(companion, "codex", "take", "T1", "беру")
    payload = {"hook_event_name": "Stop", "session_id": "st2", "cwd": str(product)}
    assert hook(companion, "claude", payload) == {}
    record_owner_event(companion, "note", "T1", "видно")
    assert hook(companion, "claude", {**payload, "cwd": str(tmp_path)}) == {}, "silent outside the project"
    assert hook(companion, "claude", payload)["decision"] == "block"


def test_hook_config_is_one_command_on_three_events_and_nothing_after_every_tool():
    from buildbible.onboarding.changes import hook_config
    hooks = hook_config(Path("list.json"), "claude")["hooks"]
    assert set(hooks) == {"SessionStart", "UserPromptSubmit", "Stop"}, "no PostToolUse: it ran after every tool call"
    assert "matcher" not in hooks["Stop"][0] and "matcher" not in hooks["UserPromptSubmit"][0]
    assert all(g["hooks"][0]["timeout"] <= 5 for gs in hooks.values() for g in gs)
    commands = {g["hooks"][0]["command"] for gs in hooks.values() for g in gs}
    assert len(commands) == 1 and f'--agent claude --projects "{Path("list.json").resolve()}"' in next(iter(commands))


def test_the_shared_hook_reports_for_the_project_the_session_works_in(tmp_path):
    from buildbible.onboarding.changes import connected_companions, hook_dispatch
    outer, outer_bb = tmp_path / "studio", tmp_path / "studio-bb"
    inner, inner_bb = outer / "games" / "kiosk", tmp_path / "kiosk-bb"
    other, other_bb = tmp_path / "tool", tmp_path / "tool-bb"
    for product, companion, pid in ((outer, outer_bb, "studio"), (inner, inner_bb, "kiosk"), (other, other_bb, "tool")):
        _write(product, "TASKS.md", "- [ ] **T1 Сцена.**\n")
        adopt_project(product, companion, project_id=pid, db_path=tmp_path / f"{pid}.db")
    listing = tmp_path / "home" / "buildbible-hooks.json"
    assert hook_dispatch(listing, "claude", {"hook_event_name": "SessionStart", "cwd": str(outer)}) == {}, "no list yet"
    _write(listing.parent, listing.name, json.dumps({"agents": {
        "claude": [str(outer_bb), str(tmp_path / "gone-bb"), str(inner_bb), str(other_bb)], "reviewer": "broken"}}))
    assert connected_companions(listing, "reviewer") == [] and len(connected_companions(listing, "claude")) == 4
    record_owner_event(inner_bb, "note", "T1", "только вложенному")
    record_owner_event(other_bb, "note", "T1", "первое")
    record_owner_event(other_bb, "note", "T1", "второе")

    def said(cwd, session):
        out = hook_dispatch(listing, "claude", {"hook_event_name": "SessionStart", "session_id": session, "cwd": str(cwd)})
        return out["hookSpecificOutput"]["additionalContext"] if out else ""

    assert "1 неучтённых" in said(inner / "src", "a") and str(inner_bb) in said(inner, "b"), "the nested project wins"
    quiet = said(outer / "docs", "c")
    assert "agent_entry" in quiet and "No pending changes" in quiet and str(outer_bb) in quiet
    assert str(inner_bb) not in quiet and str(other_bb) not in quiet, "orient in the actually selected project only"
    assert "2 неучтённых" in said(other, "d") and str(other_bb) in said(other, "e")
    assert said(tmp_path / "elsewhere", "f") == "", "a session outside every connected project hears nothing"
    assert hook_dispatch(listing, "claude", {"hook_event_name": "SessionStart"}) == {}, "no cwd: nothing to choose by"
    held = hook_dispatch(listing, "claude", {"hook_event_name": "Stop", "session_id": "d", "cwd": str(other)})
    assert held == {}, "what a session start already showed does not hold the end of a turn"
    record_owner_event(other_bb, "note", "T1", "третье")
    held = hook_dispatch(listing, "claude", {"hook_event_name": "Stop", "session_id": "d", "cwd": str(other)})
    assert held["decision"] == "block" and "пришло 1" in held["reason"]


def test_the_cli_serves_both_the_shared_hook_and_the_older_per_project_form(tmp_path, monkeypatch, capsys):
    import io
    from buildbible import cli
    product, companion = _adopted(tmp_path)
    listing = tmp_path / "list.json"
    listing.write_text(json.dumps({"agents": {"claude": [str(companion)]}}), encoding="utf-8")
    record_owner_event(companion, "note", "T1", "видно")

    def run(argv, payload):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        assert cli.main(argv) == 0
        return capsys.readouterr().out

    start = {"hook_event_name": "SessionStart", "session_id": "c1", "cwd": str(product)}
    assert "1 неучтённых" in run(["hook", "--agent", "claude", "--projects", str(listing)], start)
    assert run(["hook", "--agent", "claude", "--projects", str(listing)], {**start, "cwd": str(tmp_path)}) == ""
    assert "1 неучтённых" in run(["hook", str(companion), "--agent", "claude"], {**start, "session_id": "c2"})
    printed = json.loads(run(["hook", "--agent", "claude", "--projects", str(listing), "--print-config"], {}))
    assert set(printed["hooks"]) == {"SessionStart", "UserPromptSubmit", "Stop"}


def test_a_long_list_keeps_every_word_of_the_owner_and_the_newest_of_the_rest():
    events = [{"id": f"E{n}", "at": "2026-12-22T10:00:00", "kind": "task_added", "by": "owner" if n % 25 == 0 else "agent:scout",
               "text": f"запись {n}"} for n in range(100)]
    whole, short = ch.render_changes(events, "claude"), ch.render_changes(events, "claude", everything=False)
    assert all(f"запись {n}\n" in whole for n in range(100)) and "Не показано" not in whole
    assert short.startswith("# Изменения для агента `claude`: 100")
    assert all(f"запись {n}\n" in short for n in (0, 25, 50, 75, 99)) and "запись 40\n" not in short
    assert "Не показано более старых записей других агентов: 76." in short
    assert ch.render_changes(events[:60], "claude", everything=False) == ch.render_changes(events[:60], "claude")


def test_a_record_being_replaced_is_read_and_not_taken_for_an_empty_one(tmp_path):
    """Windows refuses a reader for the instant of the replacement: the build, the queue and the settings looked lost then."""
    path, over = tmp_path / "kept.json", threading.Event()
    ch._write_json(path, {"n": 0})

    def write():
        n = 0
        while not over.is_set():
            n += 1
            ch._write_json(path, {"n": n})

    writer = threading.Thread(target=write)
    writer.start()
    try:
        until = time.monotonic() + 1
        while time.monotonic() < until:
            assert ch._read_json(path, None) is not None
    finally:
        over.set()
        writer.join()
