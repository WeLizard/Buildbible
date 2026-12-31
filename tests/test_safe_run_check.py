"""S.2: an agent runs only checks the owner approved, inside the product, as a killable process tree."""
import asyncio
import os
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import checks
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.changes import read_events
from buildbible.onboarding.mcp_server import build_server
from buildbible.onboarding.proctree import pid_alive
from buildbible.onboarding.work import run_check

PY = sys.executable


def _project(tmp_path):
    product = tmp_path / "product"
    (product / "sub").mkdir(parents=True)
    (product / "TASKS.md").write_text("- [ ] **T1 Задача.**\n", encoding="utf-8")
    (product / "AGENTS.md").write_text("Queue: `TASKS.md`.\n", encoding="utf-8")
    (product / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (product / "package.json").write_text('{"scripts": {"test": "x", "start": "y"}}', encoding="utf-8")
    git = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "start"]):
        subprocess.run(git + args, cwd=product, check=True, capture_output=True)
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    return product, companion


def test_an_unapproved_command_is_refused_with_a_clear_message(tmp_path):
    _, companion = _project(tmp_path)
    with pytest.raises(ValueError, match="не одобрена владельцем"):
        run_check(companion, "agent", "T1", [PY, "-c", "print(1)"])
    with pytest.raises(ValueError, match="Попроси владельца"):
        run_check(companion, "agent", "T1", "chk-00000000")
    assert not [e for e in read_events(companion) if e["kind"] == "evidence"]


def test_an_approved_check_runs_by_id_and_by_its_exact_argv(tmp_path):
    _, companion = _project(tmp_path)
    argv = [PY, "-c", "print('hi')"]
    entry = checks.approve(companion, argv=argv)
    assert run_check(companion, "agent", "T1", entry["id"])["exit"] == 0
    assert run_check(companion, "agent", "T1", argv)["exit"] == 0
    with pytest.raises(ValueError):
        run_check(companion, "agent", "T1", argv + ["extra"])  # not exactly the approved argv


def test_cwd_must_be_inside_the_product(tmp_path):
    product, companion = _project(tmp_path)
    entry = checks.approve(companion, argv=[PY, "-c", "import os;print(os.getcwd())"])
    ok = run_check(companion, "agent", "T1", entry["id"], product / "sub")
    assert ok["exit"] == 0 and ok["cwd"].endswith("sub")
    assert run_check(companion, "agent", "T1", entry["id"], "sub")["exit"] == 0
    for outside in (tmp_path, tmp_path / "other", "..", companion):
        with pytest.raises(ValueError):
            run_check(companion, "agent", "T1", entry["id"], outside)


def test_a_check_the_owner_tied_to_a_folder_runs_only_there(tmp_path):
    product, companion = _project(tmp_path)
    entry = checks.approve(companion, argv=[PY, "-c", "import os;print(os.getcwd())"], cwd="sub")
    for same in (None, "sub", product / "sub"):
        assert run_check(companion, "agent", "T1", entry["id"], same)["cwd"].endswith("sub")
    with pytest.raises(ValueError, match="отличается от одобренной"):
        run_check(companion, "agent", "T1", entry["id"], product)


@pytest.mark.requires_windows
@pytest.mark.skipif(os.name != "nt", reason="junctions exist only on Windows")
def test_a_junction_inside_the_product_is_refused(tmp_path):
    product, companion = _project(tmp_path)
    target = tmp_path / "elsewhere"
    target.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(product / "jn"), str(target)], check=True, capture_output=True)
    entry = checks.approve(companion, argv=[PY, "-c", "pass"])
    with pytest.raises(ValueError, match="junction"):
        run_check(companion, "agent", "T1", entry["id"], product / "jn")


@pytest.mark.requires_symlinks
def test_a_symlink_inside_the_product_is_refused(tmp_path):
    product, companion = _project(tmp_path)
    real = product / "real"
    real.mkdir()
    try:
        os.symlink(real, product / "ln", target_is_directory=True)
    except NotImplementedError:
        pytest.skip("this OS cannot create symbolic links")
    except OSError as exc:
        import errno
        if exc.errno in (errno.EACCES, errno.EPERM, errno.ENOSYS, errno.ENOTSUP) or getattr(exc, "winerror", None) == 1314:
            pytest.skip("symbolic links are not permitted in this test environment")
        raise
    entry = checks.approve(companion, argv=[PY, "-c", "pass"])
    with pytest.raises(ValueError, match="junction"):
        run_check(companion, "agent", "T1", entry["id"], product / "ln")


def test_timeout_kills_the_whole_process_tree(tmp_path):
    _, companion = _project(tmp_path)
    marker = tmp_path / "child.pid"
    code = ("import subprocess,sys,time;"
            "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);"
            f"open(r'{marker}','w').write(str(c.pid));time.sleep(120)")
    entry = checks.approve(companion, argv=[PY, "-c", code])
    for limit in (3, 15, 60):  # a busy computer may not even start the child in three seconds: then there is nothing to judge yet
        started = time.monotonic()
        record = run_check(companion, "agent", "T1", entry["id"], timeout=limit)
        assert record["exit"] is None and "[timeout]" in record["stderr_tail"]
        assert time.monotonic() - started < limit + 57
        if marker.exists() and marker.read_text():
            break
    pid = int(marker.read_text())
    deadline = time.monotonic() + 10
    while pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not pid_alive(pid), "the child of the check must not outlive the timeout"


def test_temp_points_into_the_companion_and_is_cleaned(tmp_path):
    _, companion = _project(tmp_path)
    entry = checks.approve(companion, argv=[PY, "-c", "import tempfile;print(tempfile.gettempdir())"])
    record = run_check(companion, "agent", "T1", entry["id"])
    temp = record["stdout_tail"].strip()
    assert os.path.normcase(temp).startswith(os.path.normcase(str(companion)))
    assert not os.path.exists(temp)


def test_candidates_come_from_the_scan_and_nothing_is_approved_by_default(tmp_path):
    _, companion = _project(tmp_path)
    listing = checks.listing(companion)
    titles = {c["title"] for c in listing["proposed"]}
    assert "Тесты pytest" in titles and "npm run test" in titles and "npm run start" not in titles
    assert listing["approved"] == []
    pytest_id = next(c["id"] for c in listing["proposed"] if c["title"] == "Тесты pytest")
    checks.approve(companion, pytest_id)
    assert [c["argv"] for c in checks.approved(companion)] == [["python", "-m", "pytest", "-q"]]
    checks.revoke(companion, pytest_id)
    assert checks.approved(companion) == []


def test_bad_owner_input_is_rejected(tmp_path):
    _, companion = _project(tmp_path)
    for bad in ([], [""], "python", [1], ["a"] * 41):
        with pytest.raises(ValueError):
            checks.approve(companion, argv=bad)
    with pytest.raises(ValueError):
        checks.approve(companion, argv=["python"], cwd="../x")
    with pytest.raises(ValueError):
        checks.approve(companion, "chk-unknown")


def test_the_agent_cannot_approve_through_mcp_and_unapproved_commands_do_not_run(tmp_path):
    _, companion = _project(tmp_path)
    server = build_server(companion, "claude")
    tools = {t.name for t in asyncio.run(server.list_tools())}
    assert {"list_checks", "run_check"} <= tools
    assert not any("approve" in t or "revoke" in t for t in tools)
    marker = tmp_path / "ran.txt"
    code = f"open(r'{marker}','w').write('x')"
    with pytest.raises(Exception, match="не одобрена"):
        asyncio.run(server.call_tool("run_check", {"task_id": "T1", "command": [PY, "-c", code]}))
    assert not marker.exists()


def test_the_brief_lists_approved_check_ids(tmp_path):
    from buildbible.onboarding.brief import build_brief, render_compact
    _, companion = _project(tmp_path)
    assert "RUN none approved" in render_compact(build_brief(companion))
    entry = checks.approve(companion, argv=[PY, "-c", "pass"])
    assert f"RUN {entry['id']} " in render_compact(build_brief(companion))


def test_the_studio_api_is_owner_only_and_lists_approves_and_revokes(tmp_path):
    from test_manual_work import _connected
    app, client, _, companion, _, pid = _connected(tmp_path)
    url = f"/api/connected/{pid}/checks"
    assert TestClient(app).get(url).status_code == 401
    assert TestClient(app).post(url, json={"action": "approve", "argv": ["x"]}).status_code == 401
    assert client.get(url).json()["approved"] == []
    done = client.post(url, json={"action": "approve", "argv": [PY, "-c", "pass"], "title": "Мой"})
    assert done.status_code == 200
    ident = done.json()["approved"][0]["id"]
    assert checks.approved(companion)[0]["approved_by"] == "owner"
    assert client.post(url, json={"action": "approve", "check_id": "chk-nope"}).status_code == 422
    assert client.post(url, json={"action": "approve", "argv": []}).status_code == 422
    assert client.post(url, json={"action": "run", "argv": ["x"]}).status_code == 422
    assert client.post(url, json={"action": "revoke", "check_id": ident}).json()["approved"] == []
