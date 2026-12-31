"""An agent without MCP does the whole work through one command: ``buildbible call``."""
import asyncio
import builtins
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from buildbible import cli
from buildbible.onboarding import agent_call, jobs, mcp_server
from buildbible.onboarding.adopt import adopt_project

SRC = Path(__file__).resolve().parents[1] / "src"
SLOW_TOOL = '''
import time
from pydantic import BaseModel
from buildbible.onboarding.jobs import Operation, register

class Pause(BaseModel):
    seconds: float = 1.0

def slow(inputs, params, out):
    time.sleep(params.seconds)
    (out / "copy.txt").write_text(inputs["page"].read_text(encoding="utf-8").upper(), encoding="utf-8")
    return {"copy": out / "copy.txt"}

register(Operation("slow-copy", "Медленная копия", ["page"], Pause, slow, ["copy"]))
'''


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("BUILDBIBLE_MCP_PROFILE", raising=False)
    return tmp_path / "state"


@pytest.fixture
def companion(tmp_path, state):
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Переписать страницу.**\n", encoding="utf-8")
    (product / "page.txt").write_text("привет", encoding="utf-8")
    adopt_project(product, tmp_path / "companion", db_path=state / "bb.db")
    return tmp_path / "companion"


def call(*words):
    """One run of the command as an agent makes it: its own process, nothing shared with the next one."""
    done = subprocess.run([sys.executable, "-m", "buildbible", "call", *map(str, words)], capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONPATH": str(SRC), "PYTHONUTF8": "1"}, timeout=50, stdin=subprocess.DEVNULL)
    return done.returncode, done.stdout.strip(), done.stderr.strip()


@pytest.mark.parametrize("profile", ["", "discovery"])
def test_both_doors_open_the_same_actions(companion, monkeypatch, profile):
    monkeypatch.setenv("BUILDBIBLE_MCP_PROFILE", profile)
    served = {tool.name for tool in asyncio.run(mcp_server.build_server(companion, "helper").list_tools())}
    assert set(agent_call.actions(companion, "helper")) == served and "start_job" in served


def test_an_agent_woken_for_one_delivery_gets_no_more_here_than_over_mcp(companion, monkeypatch):
    from buildbible.onboarding import window_wake
    monkeypatch.setattr(window_wake, "restricted", lambda *_: True)
    assert set(agent_call.actions(companion, "helper")) == {"duty_take", "duty_finish"}


def test_the_list_and_the_words_about_one_action(companion, capsys):
    assert cli.main(["call", str(companion), "--agent", "helper"]) == 0
    rows = capsys.readouterr().out.splitlines()
    assert len([row for row in rows if " — " in row]) == len(agent_call.actions(companion, "helper"))
    assert all(len(row) < 200 for row in rows if " — " in row)
    assert cli.main(["call", str(companion), "ask_owner", "--how", "--agent", "helper"]) == 0
    how = capsys.readouterr().out
    assert "question: str — required" in how and "options: Optional[List[Any]] = null" in how


def test_values_become_what_the_action_takes(tmp_path):
    def act(title: str, count: int = 1, options: "agent_call.Optional[agent_call.List[str]]" = None, sure: bool = False,
            where: "agent_call.Dict[str, str]" = None, size: float = 1.0) -> str: ...

    said = tmp_path / "said.txt"
    said.write_text("два слова\nи строка", encoding="utf-8")
    read = lambda *words, **more: agent_call.arguments("act", act, list(words), **more)
    assert read("title=12", "count=3", 'options=["а", "б"]', "sure=true", 'where={"a": "b=c"}', "size=2") == {
        "title": "12", "count": 3, "options": ["а", "б"], "sure": True, "where": {"a": "b=c"}, "size": 2}
    assert read(f"title=@{said}") == {"title": "два слова\nи строка"} and read("title=@@имя") == {"title": "@имя"}
    assert read("title=ещё", whole='{"title": "да", "count": 2}') == {"title": "ещё", "count": 2}
    for words, reason in ((["count=2"], "also needs: title"), (["title=а", "count=много"], "a whole number"), (["title=а", "count=true"], "a whole number"),
                          (["title=а", "colour=red"], "has no «colour»"), (["title"], "write name=value"), (["title=а", "where={a: b}"], "name=@file"),
                          ([f"title=@{tmp_path / 'нет.txt'}"], "no file")):
        with pytest.raises(ValueError, match=reason.replace("+", r"\+")):
            read(*words)


def test_a_refusal_is_an_error_of_the_command_even_without_the_mcp_package(companion, monkeypatch, capsys):
    real = builtins.__import__

    def without_mcp(name, *args, **kwargs):
        if name.split(".")[0] == "mcp":
            raise ImportError(name)
        return real(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", without_mcp)
    assert cli.main(["call", str(companion), "job_status", "job_id=j-20260101-000000-abcdef", "--agent", "helper"]) == 1
    said = capsys.readouterr()
    assert said.err.startswith("error: ") and "j-20260101-000000-abcdef" in said.err and not said.out
    assert cli.main(["call", str(companion), "take_tsk", "--agent", "helper"]) == 1
    assert "take_task" in capsys.readouterr().err


def test_from_the_entry_to_the_result_with_a_question_and_a_job_that_outlives_its_command(companion, state, tmp_path):
    tool = tmp_path / "slow-copy"
    (tool / "slow_copy_tool").mkdir(parents=True)
    (tool / "slow_copy_tool" / "__init__.py").write_text(SLOW_TOOL, encoding="utf-8")
    (tool / "pyproject.toml").write_text('[project]\nname = "slow-copy"\nversion = "1.0"\n'
                                         '[project.entry-points."buildbible.workbench"]\nslow-copy = "slow_copy_tool"\n', encoding="utf-8")
    jobs.register_plugin_path(state, tool)
    me = ("--agent", "helper")
    try:
        code, entry, wrong = call(companion, "agent_entry", *me)
        assert code == 0 and "buildbible call" in entry, wrong
        code, taken, wrong = call(companion, "take_task", "task_id=T1", *me)
        assert code == 0, wrong
        code, asked, wrong = call(companion, *me, "ask_owner", "question=Какой заголовок?", 'options=["Привет", "Здравствуйте"]', "recommended=1", "because=короче")
        assert code == 0, wrong
        code, brought, wrong = call(companion, "import_asset", "asset=page", "path=page.txt", *me)
        assert code == 0, wrong
        sha = jobs.asset_state(companion, "page")["sha"]
        code, started, wrong = call(companion, "start_job", "operation=slow-copy", "--json",
                                    json.dumps({"inputs": {"page": f"page@{sha}"}, "params": {"seconds": 2.5}}), *me)
        assert code == 0, wrong
        job = started.split()[0]
        assert jobs.job_state(companion, job)["status"] in ("queued", "running"), "the command came back before the job was over"
        for _ in range(100):
            if jobs.job_state(companion, job)["status"] not in ("queued", "running"):
                break
            time.sleep(0.2)
        code, over, wrong = call(companion, "job_status", f"job_id={job}", *me)
        assert code == 0 and "[preview]" in over, over + wrong
        code, handed, wrong = call(companion, "report_result", "task_id=T1", "summary=Страница переписана", *me)
        assert code == 0, wrong
    finally:
        jobs.forget_plugin_path(state, tool)
