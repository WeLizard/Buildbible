"""Scenario 3: the verdict on an agent's result comes from evidence on the same code state, not from words."""
import subprocess
import sys

from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.changes import pending, read_events, record_owner_event
from buildbible.onboarding.checks import approve as approve_check
from buildbible.onboarding.work import report, take, work_state
from buildbible.onboarding.work import run_check as _run_check


def run_check(companion, agent, task, command, *args, **kwargs):
    """These tests are about evidence, not approval: the owner approves the command first (S.2)."""
    approve_check(companion, argv=list(command))
    return _run_check(companion, agent, task, command, *args, **kwargs)


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(root, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=root, check=True,
                   capture_output=True)


def _project(tmp_path):
    product = tmp_path / "product"
    _write(product, "AGENTS.md", "Queue: `TASKS.md`.\n")
    _write(product, "TASKS.md", "- [ ] **T1 Калькулятор.**\n")
    _write(product, "calc.py", "def add(a, b):\n    return a - b\n")
    _write(product, "check.py", "from calc import add\nassert add(2, 2) == 4, 'add is broken'\nprint('ok')\n")
    _git(product, "init", "-q")
    _git(product, "add", "-A")
    _git(product, "commit", "-qm", "start")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return product, companion


def _verdict(companion, task="T1"):
    return work_state(read_events(companion))[task]["verdict"]


def test_done_is_computed_from_evidence_not_from_the_agents_word(tmp_path):
    product, companion = _project(tmp_path)
    check = [sys.executable, "-B", "check.py"]  # no bytecode cache: same-size edits within a second
    take(companion, "claude", "T1")
    assert _verdict(companion) == "in_work"

    report(companion, "claude", "T1", "Готово, всё работает")
    assert _verdict(companion) == "not_checked", "a claim without a check is not done"

    assert run_check(companion, "claude", "T1", check)["exit"] != 0
    report(companion, "claude", "T1", "Готово")
    assert _verdict(companion) == "checks_failed"

    _write(product, "calc.py", "def add(a, b):\n    return a + b\n")
    assert run_check(companion, "claude", "T1", check)["exit"] == 0
    report(companion, "claude", "T1", "Исправлено сложение", link="https://example.invalid/pr/1")
    state = work_state(read_events(companion))["T1"]
    assert state["verdict"] == "checks_passed" and state["checks_on_result"] == 1
    assert state["result"]["link"] == "https://example.invalid/pr/1"

    _write(product, "calc.py", "def add(a, b):\n    return a + b + 0\n")  # changed after the check
    report(companion, "claude", "T1", "Ещё поправил")
    assert _verdict(companion) == "not_checked", "evidence for another code state does not count"

    _git(product, "add", "-A")
    _git(product, "commit", "-qm", "fix")
    run_check(companion, "claude", "T1", check)
    report(companion, "claude", "T1", "Закоммичено")
    assert _verdict(companion) == "checks_passed"


def test_owner_accepts_or_returns_and_agents_hear_about_each_other(tmp_path):
    _, companion = _project(tmp_path)
    take(companion, "claude", "T1")
    report(companion, "claude", "T1", "Сделано")
    assert [e["kind"] for e in pending(companion, "claude")] == [], "an agent is not told about its own steps"
    assert [e["kind"] for e in pending(companion, "codex")] == ["take", "result"], "others see who works on what"

    first = work_state(read_events(companion))["T1"]["result"]["id"]
    record_owner_event(companion, "return", "T1", "Нет проверок, добавь тест", ref=first)
    assert work_state(read_events(companion))["T1"]["decision"]["kind"] == "return"
    assert [e["kind"] for e in pending(companion, "claude")] == ["return"]

    report(companion, "claude", "T1", "Добавил тест")
    assert work_state(read_events(companion))["T1"]["decision"] is None, "a new result waits for a new decision"
    second = work_state(read_events(companion))["T1"]["result"]["id"]
    record_owner_event(companion, "accept", "T1", "Принято", ref=second)
    assert work_state(read_events(companion))["T1"]["decision"]["kind"] == "accept"


def test_an_accept_for_a_result_the_owner_did_not_see_does_not_apply(tmp_path):
    _, companion = _project(tmp_path)
    report(companion, "claude", "T1", "Вариант А")
    seen = work_state(read_events(companion))["T1"]["result"]["id"]
    report(companion, "claude", "T1", "Вариант Б, непроверенный")  # handed in while the owner was reading A
    record_owner_event(companion, "accept", "T1", "Принято", ref=seen)
    assert work_state(read_events(companion))["T1"]["decision"] is None


def test_a_flaky_failure_fixed_by_a_rerun_and_safe_inputs(tmp_path):
    import pytest
    product, companion = _project(tmp_path)
    _write(product, "calc.py", "def add(a, b):\n    return a + b\n")
    flaky = [sys.executable, "-B", "-c", "import os, sys; sys.exit(0 if os.path.exists('.flaky_once') else (open('.flaky_once','w') and 1))"]
    _write(product, ".gitignore", ".flaky_once\n")
    assert run_check(companion, "claude", "T1", flaky)["exit"] == 1
    assert run_check(companion, "claude", "T1", flaky)["exit"] == 0
    report(companion, "claude", "T1", "Готово")
    state = work_state(read_events(companion))["T1"]
    assert state["verdict"] == "checks_passed" and len(state["evidence"]) == 2
    with pytest.raises(ValueError):
        report(companion, "claude", "T1", "x", link="javascript:alert(1)")
    with pytest.raises(ValueError):
        take(companion, "claude", "../escape")
    take(companion, "claude", "МФ-12")  # project keys may be Cyrillic


def test_cli_check_with_double_dash(tmp_path):
    product, companion = _project(tmp_path)
    from buildbible.cli import main
    assert main(["take", str(companion), "T1", "--agent", "claude"]) == 0
    assert main(["checks", str(companion), "--approve-command", "--", sys.executable, "-B", "-c", "print('hi')"]) == 0
    assert main(["check", str(companion), "--agent", "claude", "--task", "T1", "--",
                 sys.executable, "-B", "-c", "print('hi')"]) == 0
    assert work_state(read_events(companion))["T1"]["evidence"][0]["passed"] is True


def test_owner_task_gets_an_id_agents_can_take(tmp_path):
    _, companion = _project(tmp_path)
    created = record_owner_event(companion, "create", None, "Добавить умножение")
    assert created["target"].startswith("new-")
    take(companion, "claude", created["target"])
    assert work_state(read_events(companion))[created["target"]]["agent"] == "claude"


def test_ignored_check_artifacts_do_not_change_the_code_state(tmp_path):
    product, companion = _project(tmp_path)
    _write(product, ".gitignore", "report.txt\n")
    _write(product, "calc.py", "def add(a, b):\n    return a + b\n")
    writes_report = [sys.executable, "-B", "-c", "import check; open('report.txt', 'w').write('ok')"]
    assert run_check(companion, "claude", "T1", writes_report)["exit"] == 0
    report(companion, "claude", "T1", "Сделано")
    assert _verdict(companion) == "checks_passed"


# Review on WeLizard/BuildBible#16: three ways to get a false "checks passed".

def test_changing_an_untracked_file_after_the_check_is_not_passed(tmp_path):
    product, companion = _project(tmp_path)
    _write(product, "calc.py", "def add(a, b):\n    return a + b\n")
    _write(product, "extra.py", "VALUE = 1\n")
    assert run_check(companion, "claude", "T1", [sys.executable, "-B", "check.py"])["exit"] == 0
    _write(product, "extra.py", "VALUE = 2\n")  # same path, other content
    report(companion, "claude", "T1", "Готово")
    assert _verdict(companion) == "not_checked"


def test_a_project_without_git_never_gets_passed(tmp_path):
    product = tmp_path / "plain"
    _write(product, "TASKS.md", "- [ ] **T1 Калькулятор.**\n")
    _write(product, "calc.py", "def add(a, b):\n    return a + b\n")
    _write(product, "check.py", "from calc import add\nassert add(2, 2) == 4\n")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    assert run_check(companion, "claude", "T1", [sys.executable, "-B", "check.py"])["exit"] == 0
    _write(product, "calc.py", "def add(a, b):\n    return a * b\n")
    report(companion, "claude", "T1", "Готово")
    assert _verdict(companion) == "state_unknown"


def test_a_check_that_rewrites_the_code_does_not_vouch_for_the_new_code(tmp_path):
    product, companion = _project(tmp_path)
    rewrites = [sys.executable, "-B", "-c",
                "open('calc.py', 'w').write('def add(a, b):\\n    return 42\\n'); print('ok')"]
    record = run_check(companion, "claude", "T1", rewrites)
    assert record["exit"] == 0 and record["after"] != {k: record[k] for k in record["after"]}
    report(companion, "claude", "T1", "Готово")
    assert _verdict(companion) == "not_checked"
    assert "изменила рабочую копию" in read_events(companion)[-2]["text"]


def test_report_cwd_is_same_product_scope_as_run_check(tmp_path):
    import pytest
    product, companion = _project(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    original = read_events(companion)
    with pytest.raises(ValueError):
        report(companion, "claude", "T1", "outside", cwd=outside)
    assert read_events(companion) == original
    sub = product / "sub"
    sub.mkdir()
    # Report cwd is interpreted relative to the registered product, just like checks.
    result = report(companion, "claude", "T1", "inside", cwd="sub")
    assert result["state"]["known"]


def test_report_does_not_read_code_state_after_stale_claim(tmp_path, monkeypatch):
    from buildbible.onboarding import work
    from buildbible.onboarding.claims import save_checkpoint, transition_claim
    product, companion = _project(tmp_path)
    a = take(companion, "claude", "T1")
    cp = save_checkpoint(companion, "agent:claude", "T1", a["id"], "next", "saved", "rev")
    transition_claim(companion, "owner", "T1", a["id"], cp["id"], successor="agent:codex", reason="handoff")
    def forbidden(*args, **kwargs):
        raise AssertionError("stale worker should not start code-state scan")
    monkeypatch.setattr(work, "code_state", forbidden)
    import pytest
    with pytest.raises(ValueError, match="assignment changed"):
        work.report(companion, "claude", "T1", "late", claim_id=a["id"])


def test_report_rechecks_generation_after_code_state_scan(tmp_path, monkeypatch):
    from buildbible.onboarding import work
    from buildbible.onboarding.claims import save_checkpoint, transition_claim
    import pytest
    _, companion = _project(tmp_path)
    a = take(companion, "claude", "T1")
    cp = save_checkpoint(companion, "agent:claude", "T1", a["id"], "next", "saved", "rev")
    def scan(cwd):
        transition_claim(companion, "owner", "T1", a["id"], cp["id"], successor="agent:codex", reason="handoff")
        return {"head":"abc", "known":True, "changes":None}
    monkeypatch.setattr(work, "code_state", scan)
    with pytest.raises(ValueError, match="assignment changed"):
        work.report(companion, "claude", "T1", "late", claim_id=a["id"])
    assert not [e for e in read_events(companion) if e["kind"] == "result"]
