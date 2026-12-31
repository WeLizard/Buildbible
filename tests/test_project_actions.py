"""Actions of a project: one-off commands with a visible result, started by the owner from BuildBible.

The project, its repository address and every command here are made up; nothing leaves the computer.
"""
import json
import os
import subprocess
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

from buildbible import cli
from buildbible.onboarding import actions
from buildbible.onboarding import changes as ch
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client

SAY = "import sys; print('built', sys.argv[1]); print('warning: nothing to send', file=sys.stderr)"
FAIL = "import sys; print('step one'); sys.exit(3)"
SLOW = "import time; print('started', flush=True); time.sleep(120)"
WHERE = "import os; print(os.path.basename(os.getcwd()))"


def _wait(predicate, timeout=30.0, what="condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timeout: {what}")


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


BASE = {"TASKS.md": "- [ ] **T1 Выложить.**\n", "scripts/deploy_site.py": "print('deploy')\n",
        "scripts/build_pages.py": "print('build')\n", "scripts/tests/test_deploy_site.py": "\n",
        "scripts/notes.py": "\n", "scripts/buildings_report.py": "\n", "release_helpers.py": "\n",
        "frontend/src/app.js": "\n",
        "frontend/package.json": json.dumps({"scripts": {"deploy": "x", "dev": "y", "release:beta": "z"}})}

# Scripts as their authors write them: what the script does on top, how it is started under it.
SCRIPTED = {
    "scripts/build_docs.py": '"""Собрать страницы документации.\n\nRun: python scripts/build_docs.py [--check]\n"""\nprint("docs")\n',
    "scripts/build_one.py": '"""Собрать одного героя.\n\n  python scripts/build_one.py hero   # один герой\n"""\n',
    "scripts/build_rigs.py": "import argparse\nparser = argparse.ArgumentParser()\nparser.add_argument('name')\n",
    "scripts/export_scene.py": "# Export the scene of the 3D editor.\nimport bpy\n",
    "scripts/export_host_job.py": ('"""Export through the program it lives in.\n\nRun: blender scripts/export_host_job.py\n"""\n'
                                   "try:\n    import bpy\nexcept ImportError:\n    pass\nprint('host job')\n"),
    "scripts/smoke_build.py": '"""Smoke check of the build."""\n',
    "scripts/build_logged.py": '"""Build and keep a log.\n\nRun: python scripts/build_logged.py | tee build.log\n"""\n',
    "scripts/release_notes.sh": ("#!/usr/bin/env bash\n# SPDX-License-Identifier: MIT\n# =====================\n"
                                 "# Publish the release notes.\n#   bash scripts/release_notes.sh\necho notes\n"),
}


def _make(tmp_path, files):
    product = tmp_path / "service"
    for rel, text in files.items():
        path = product / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return product


@pytest.fixture
def project(tmp_path):
    yield from _adopted(tmp_path, BASE)


@pytest.fixture
def scripted(tmp_path, monkeypatch):
    # The 3D editor named by a usage line is "found" as this Python: its script runs without the editor.
    real = actions.program_path
    monkeypatch.setattr(actions, "program_path", lambda command, env=None:
                        sys.executable if command == "blender" else real(command, env))
    product = _make(tmp_path, {**BASE, **SCRIPTED})
    old = time.time() - 3600
    os.utime(product / "scripts" / "build_pages.py", (old, old))  # docs changed later than pages
    yield from _adopted(tmp_path, None)


def _adopted(tmp_path, files):
    product = _make(tmp_path, files) if files is not None else tmp_path / "service"
    _git(product, "init", "-q")
    _git(product, "add", ".")
    _git(product, "commit", "-qm", "Start")
    _git(product, "remote", "add", "origin", "https://example.invalid/team/service.git")
    companion = tmp_path / "service-bb"
    adopt_project(product, companion, project_id="service", db_path=tmp_path / "state" / "buildbible.db")
    yield product, companion, tmp_path / "state"
    for record in actions.runs(companion):
        if record["state"] == "running":
            try:
                actions.cancel(companion, record["id"])
            except ValueError:
                pass


def _local(companion, code, *args, title="Сборка", **kwargs):
    return actions.approve(companion, argv=[sys.executable, "-c", code, *args], title=title, outward=False, **kwargs)


def test_buildbible_proposes_actions_from_the_projects_own_files_and_allows_none(project):
    product, companion, _ = project
    proposed = {" ".join(a["argv"]): a for a in actions.propose(companion)}
    assert proposed["git push"]["outward"] and proposed["git push"]["title"] == "Отправить в репозиторий"
    deploy = proposed["python scripts/deploy_site.py"]
    assert deploy["outward"] and deploy["title"] == "Выкладка: deploy_site.py", "no description: what it is and its name"
    assert proposed["python scripts/build_pages.py"]["outward"] is False, "a build stays on this computer"
    assert proposed["npm run deploy"]["cwd"] == "frontend" and "npm run release:beta" in proposed
    assert "npm run dev" not in proposed and not any("notes.py" in k or "/tests/" in k for k in proposed)
    assert not any("buildings_report" in k for k in proposed), "letters inside a longer word are not a build script"
    assert "python release_helpers.py" in proposed, "the word stands on its own in the file name"
    listing = actions.listing(companion)
    assert listing["approved"] == [] and len(listing["proposed"]) == len(proposed)
    assert not (companion / actions.FILE).exists(), "looking allows nothing"

    allowed = actions.approve(companion, deploy["id"])
    assert allowed["argv"] == ["python", "scripts/deploy_site.py"] and allowed["approved_at"]
    listing = actions.listing(companion)
    assert [a["id"] for a in listing["approved"]] == [deploy["id"]] and listing["approved"][0]["last"] is None
    assert deploy["id"] not in {a["id"] for a in listing["proposed"]}
    with pytest.raises(ValueError, match="Нет предложенного"):
        actions.approve(companion, "act-00000000")
    with pytest.raises(ValueError, match="внутри проекта"):
        actions.approve(companion, argv=["python", "x.py"], cwd="../elsewhere")
    with pytest.raises(ValueError):
        actions.approve(companion, argv=[])
    actions.revoke(companion, deploy["id"])
    assert actions.listing(companion)["approved"] == []
    with pytest.raises(ValueError, match="не разрешено"):
        actions.revoke(companion, deploy["id"])


def test_a_run_shows_its_output_and_leaves_its_result_in_the_projects_journal(project):
    product, companion, _ = project
    build = _local(companion, SAY, "site")
    done = actions.start(companion, build["id"], wait=True)
    assert (done["state"], done["exit"], done["by"]) == ("done", 0, "owner") and done["seconds"] >= 0
    assert "built site" in done["output"] and "warning: nothing to send" in done["output"], "both streams are kept"
    assert (companion / "actions" / f"{done['id']}.json").is_file() and (companion / "actions" / f"{done['id']}.log").is_file()
    event = ch.read_events(companion)[-1]
    assert (event["kind"], event["by"], event["ref"], event["action"]) == ("action_done", "owner", done["id"], build["id"])
    assert event["text"].startswith("✓ Сборка")
    told = ch.render_changes(ch.pending(companion, "helper"), "helper")
    assert "действие выполнено" in told and "Сборка" in told, "an agent on the project learns what the owner did"
    assert actions.listing(companion)["approved"][0]["last"]["id"] == done["id"]

    broken = _local(companion, FAIL, title="Проверка сборки")
    failed = actions.start(companion, broken["id"], wait=True)
    assert (failed["state"], failed["exit"]) == ("failed", 3) and "step one" in failed["output"]
    assert ch.read_events(companion)[-1]["kind"] == "action_failed"

    here = _local(companion, WHERE, title="Где я", cwd="frontend")
    assert actions.start(companion, here["id"], wait=True)["output"].strip() == "frontend", "runs in its folder of the product"
    missing = actions.approve(companion, argv=["bb-no-such-program-here"], title="Нет программы", outward=False)
    with pytest.raises(ValueError, match="не запустилось"):
        actions.start(companion, missing["id"])
    with pytest.raises(ValueError, match="не разрешено владельцем"):
        actions.start(companion, "act-ffffffff")


def test_an_action_that_reaches_outside_starts_only_with_the_owners_word_for_this_run(project):
    product, companion, _ = project
    send = actions.approve(companion, argv=[sys.executable, "-c", SAY, "remote"], title="Отправить")
    assert send["outward"] is True, "a typed command is taken as reaching outside unless the owner says otherwise"
    with pytest.raises(ValueError, match="подтвердите запуск"):
        actions.start(companion, send["id"])
    assert actions.runs(companion) == [], "nothing was started"
    done = actions.start(companion, send["id"], confirm=True, wait=True)
    assert done["state"] == "done" and done["outward"] is True
    assert ch.read_events(companion)[-1]["outward"] is True


def test_one_run_at_a_time_and_it_can_be_stopped_or_found_interrupted(project):
    product, companion, _ = project
    slow = _local(companion, SLOW, title="Долгая выкладка")
    run = actions.start(companion, slow["id"])
    assert run["state"] == "running" and run["pid"]
    _wait(lambda: "started" in actions.run_state(companion, run["id"])["output"], what="output arrives while it runs")
    with pytest.raises(ValueError, match="уже выполняется"):
        actions.start(companion, slow["id"])
    with pytest.raises(ValueError, match="сейчас выполняется"):
        actions.revoke(companion, slow["id"])
    stopped = actions.cancel(companion, run["id"])
    assert stopped["state"] == "cancelled"
    assert ch.read_events(companion)[-1]["kind"] == "action_cancelled"
    assert actions.cancel(companion, run["id"])["state"] == "cancelled", "stopping a finished run changes nothing"

    # A run whose BuildBible was closed is not shown as finished.
    lost = {"id": "run-0123456789ab", "action": slow["id"], "title": slow["title"], "argv": slow["argv"], "cwd": str(product),
            "by": "owner", "outward": False, "started_at": "2026-11-14T10:00:00+00:00", "state": "running", "pid": 2 ** 22 + 12345}
    (companion / "actions" / "run-0123456789ab.json").write_text(json.dumps(lost), encoding="utf-8")
    assert actions.run_state(companion, "run-0123456789ab")["state"] == "interrupted"
    with pytest.raises(ValueError, match="Нет такого запуска"):
        actions.run_state(companion, "run-000000000000")
    with pytest.raises(ValueError, match="Нет такого запуска"):
        actions.run_state(companion, "../../etc/passwd")
    assert actions.start(companion, slow["id"])["state"] == "running", "an interrupted run does not block the next one"


def test_a_run_read_at_its_very_end_is_never_called_interrupted(project, monkeypatch):
    _, companion, _ = project
    write, load, seen = ch._write_json, json.loads, []

    def read_first(path, value):
        if value.get("state") == "done":
            seen.append(actions.run_state(companion, value["id"])["state"])
        write(path, value)
    monkeypatch.setattr(ch, "_write_json", read_first)
    run = actions.start(companion, _local(companion, SAY, "pages")["id"], wait=True)
    assert run["state"] == "done" and seen == ["running"], "the program has ended, its result is about to be written"

    # The run ends between the reading of its file and the look at who runs it.
    path = companion / "actions" / f"{run['id']}.json"
    write(path, {**run, "state": "running"})
    actions._running[run["id"]] = None

    def ends_now(text, *args, **kwargs):
        record = load(text, *args, **kwargs)
        if actions._running.pop(run["id"], run) is None:
            write(path, run)
        return record
    monkeypatch.setattr(actions.json, "loads", ends_now)
    actions.run_state(companion, run["id"])
    assert actions.run_state(companion, run["id"])["state"] == "done", "a reader does not write over the result"


def test_the_studio_allows_only_proposed_actions_and_runs_allowed_ones(project):
    product, companion, state = project
    app = create_app(state / "buildbible.db")
    assert TestClient(app).get("/api/connected/service/actions").status_code == 401
    assert TestClient(app).post("/api/connected/service/actions/act-00000000/run", json={}).status_code == 401
    owner = owner_client(app)
    listing = owner.get("/api/connected/service/actions").json()
    build = next(a for a in listing["proposed"] if a["argv"][-1] == "scripts/build_pages.py")
    typed = owner.post("/api/connected/service/actions", json={"action": "approve", "action_id": build["id"],
                                                               "argv": ["python", "-c", "print(1)"]})
    assert typed.status_code == 422, "a command never arrives over HTTP"
    assert owner.post("/api/connected/service/actions", json={"action": "approve", "action_id": "act-00000000"}).status_code == 422
    allowed = owner.post("/api/connected/service/actions", json={"action": "approve", "action_id": build["id"]}).json()
    assert [a["id"] for a in allowed["approved"]] == [build["id"]]

    started = owner.post(f"/api/connected/service/actions/{build['id']}/run", json={})
    assert started.status_code == 202 and started.json()["state"] in ("running", "done")
    run_id = started.json()["id"]
    final = _wait(lambda: (lambda r: r if r["state"] != "running" else None)(
        owner.get(f"/api/connected/service/actions/runs/{run_id}").json()), what="the run ends")
    assert final["state"] == "done" and "build" in final["output"]
    assert owner.get("/api/connected/service/actions").json()["approved"][0]["last"]["state"] == "done"
    assert owner.get("/api/connected/service/actions/runs/run-000000000000").status_code == 404

    push = next(a for a in owner.get("/api/connected/service/actions").json()["proposed"] if a["argv"] == ["git", "push"])
    owner.post("/api/connected/service/actions", json={"action": "approve", "action_id": push["id"]})
    refused = owner.post(f"/api/connected/service/actions/{push['id']}/run", json={})
    assert refused.status_code == 422 and "подтвердите" in refused.json()["detail"], "nothing is sent without the owner's word"
    assert owner.post("/api/connected/service/actions", json={"action": "revoke", "action_id": push["id"]}).status_code == 200
    assert owner.get("/api/connected/nobody/actions").status_code == 404
    page = owner.get("/api/connected/service").json()
    assert page["kind_labels"]["action_done"] == "действие выполнено", "the journal on the project's page names the result"
    assert any(e["kind"] == "action_done" for e in page["events"])


def test_the_owner_writes_his_own_action_in_the_command_line(project, capsys):
    product, companion, _ = project
    assert cli.main(["action", "add", str(companion), "--title", "Собрать страницы", "--local",
                     "--", sys.executable, "-c", SAY, "pages"]) == 0
    made = capsys.readouterr().out.split()[1]
    assert actions.ACTION_ID.match(made)
    assert cli.main(["action", "list", str(companion)]) == 0
    out = capsys.readouterr().out
    assert "Собрать страницы" in out and "ещё не запускалось" in out and "предложено" in out and "git push" in out
    assert cli.main(["action", "run", str(companion), made]) == 0
    out = capsys.readouterr().out
    assert "built pages" in out and "выполнено" in out

    assert cli.main(["action", "add", str(companion), "--title", "Выложить", "--", sys.executable, "-c", FAIL]) == 0
    outward = capsys.readouterr().out.split()[1]
    with pytest.raises(SystemExit):
        cli.main(["action", "run", str(companion), outward])  # reaches outside: needs --yes
    capsys.readouterr()
    assert cli.main(["action", "run", str(companion), outward, "--yes"]) == 1, "a failed action is a failed command"
    assert "не удалось" in capsys.readouterr().out
    push = next(a for a in actions.propose(companion) if a["argv"] == ["git", "push"])
    assert cli.main(["action", "allow", str(companion), push["id"]]) == 0
    assert cli.main(["action", "remove", str(companion), push["id"]]) == 0
    assert "убрано" in capsys.readouterr().out


def test_a_proposal_says_what_it_does_and_scripts_a_button_would_start_wrong_are_not_offered(scripted):
    product, companion, _ = scripted
    listing = actions.listing(companion)
    offered = {a["source"]: a for a in listing["proposed"]}
    docs = offered["scripts/build_docs.py"]
    assert docs["title"] == "Собрать страницы документации" and docs["argv"] == ["python", "scripts/build_docs.py"], \
        "the first line of the description is the title; the usage line is the command, [--check] is optional"
    notes = offered["scripts/release_notes.sh"]
    assert notes["title"] == "Publish the release notes" and notes["outward"], "a licence line and a ruler say nothing"
    host = offered["scripts/export_host_job.py"]
    assert host["argv"] == ["blender", "scripts/export_host_job.py"], "a script of another program starts as its author wrote"
    why = {s["path"]: s["why"] for s in listing["skipped"]}
    assert why["scripts/build_one.py"] == why["scripts/build_rigs.py"] == "запускается с аргументами"
    assert why["scripts/export_scene.py"] == "запускается внутри Blender", "the program catalog says whose module bpy is"
    assert why["scripts/smoke_build.py"].startswith("тест") and why["scripts/tests/test_deploy_site.py"].startswith("тест")
    assert why["scripts/build_logged.py"] == "команду запуска из описания не разобрать"
    order = [a["source"] for a in listing["proposed"]]
    assert order[0] == "у проекта есть удалённый репозиторий", "sending to the repository comes first"
    releases = [a for a in listing["proposed"] if a["outward"]]
    assert listing["proposed"][:len(releases)] == releases, "then releases, then builds"
    assert order.index("scripts/build_docs.py") < order.index("scripts/build_pages.py"), "the recently changed first"
    assert not (companion / actions.FILE).exists(), "looking allows nothing"


def test_a_proposal_is_run_once_with_a_word_or_hidden_for_good(scripted):
    product, companion, _ = scripted
    job = next(a for a in actions.propose(companion) if a["source"] == "scripts/export_host_job.py")
    with pytest.raises(ValueError, match="не закреплено"):
        actions.start(companion, job["id"])
    assert actions.runs(companion) == [], "nothing was started"
    done = actions.start(companion, job["id"], confirm=True, wait=True)
    assert done["state"] == "done" and done["once"] is True and "host job" in done["output"], \
        "the program of the usage line is found through the program catalog"
    assert ch.read_events(companion)[-1]["kind"] == "action_done"
    listing = actions.listing(companion)
    assert listing["approved"] == [] and next(a for a in listing["proposed"] if a["id"] == job["id"])["last"]["id"] == done["id"]

    docs = next(a for a in listing["proposed"] if a["source"] == "scripts/build_docs.py")
    actions.dismiss(companion, docs["id"])
    listing = actions.listing(companion)
    assert docs["id"] not in {a["id"] for a in listing["proposed"]} and [a["id"] for a in listing["dismissed"]] == [docs["id"]]
    for hidden in (lambda: actions.approve(companion, docs["id"]), lambda: actions.start(companion, docs["id"], confirm=True),
                   lambda: actions.dismiss(companion, docs["id"])):
        with pytest.raises(ValueError, match="Нет предложенного|не разрешено"):
            hidden()
    pinned = actions.approve(companion, job["id"])
    assert actions.listing(companion)["dismissed"] == [a for a in listing["dismissed"]], "pinning keeps what was hidden"
    actions.revoke(companion, pinned["id"])
    actions.restore(companion, docs["id"])
    assert docs["id"] in {a["id"] for a in actions.listing(companion)["proposed"]}
    with pytest.raises(ValueError, match="не скрыто"):
        actions.restore(companion, docs["id"])


def test_the_studio_and_the_command_line_run_once_pin_and_hide_the_same_way(scripted, capsys):
    product, companion, state = scripted
    owner = owner_client(create_app(state / "buildbible.db"))
    listing = owner.get("/api/connected/service/actions").json()
    assert {"proposed", "dismissed", "skipped"} <= set(listing)
    job = next(a for a in listing["proposed"] if a["source"] == "scripts/export_host_job.py")
    refused = owner.post(f"/api/connected/service/actions/{job['id']}/run", json={})
    assert refused.status_code == 422 and "подтвердите" in refused.json()["detail"]
    started = owner.post(f"/api/connected/service/actions/{job['id']}/run", json={"confirm": True})
    assert started.status_code == 202 and started.json()["once"] is True
    _wait(lambda: owner.get(f"/api/connected/service/actions/runs/{started.json()['id']}").json()["state"] != "running",
          what="the run ends")
    hidden = owner.post("/api/connected/service/actions", json={"action": "dismiss", "action_id": job["id"]}).json()
    assert [a["id"] for a in hidden["dismissed"]] == [job["id"]]
    assert owner.post("/api/connected/service/actions", json={"action": "restore", "action_id": job["id"]}).json()["dismissed"] == []
    assert owner.post("/api/connected/service/actions", json={"action": "restore", "action_id": job["id"]}).status_code == 422

    assert cli.main(["action", "dismiss", str(companion), job["id"]]) == 0
    assert cli.main(["action", "list", str(companion)]) == 0
    out = capsys.readouterr().out
    assert f"скрыто     {job['id']}" in out and "не предложено  scripts/build_one.py: запускается с аргументами" in out
    assert cli.main(["action", "restore", str(companion), job["id"]]) == 0
    with pytest.raises(SystemExit):
        cli.main(["action", "run", str(companion), job["id"]])  # a proposal runs once only with --yes
    capsys.readouterr()
    assert cli.main(["action", "run", str(companion), job["id"], "--yes"]) == 0
    assert "host job" in capsys.readouterr().out


HEADERS = {  # how scripts really start, and what a button must make of them
    "deploy_site.sh": ("#!/usr/bin/env bash\n# deploy_site.sh - push the site to prod\nlog() { echo \"$1\"; }\n"
                       "ls | awk '{print $1}'\nlog done\n", ["bash", "deploy_site.sh"], "deploy_site.sh - push the site to prod"),
    "build_pack.ps1": ("<#\n.SYNOPSIS\n  Pack the build.\n#>\nparam([Parameter(Mandatory=$false)][string]$Out = 'dist')\n",
                       ["pwsh", "-NoProfile", "-File", "build_pack.ps1"], "Pack the build"),
    "build_out.py": ('import argparse\np = argparse.ArgumentParser()\np.add_argument("out", help="Output (dir)", default="dist")\n',
                     ["python", "build_out.py"], ""),
    "build_spec.py": ("print('spec of the build')\n", ["python", "build_spec.py"], ""),
    "build_soft.py": ('"""Build with the 3D editor when it is there."""\ntry:\n    import bpy\nexcept ImportError:\n    bpy = None\n',
                      ["python", "build_soft.py"], "Build with the 3D editor when it is there"),
    "build_tag.js": ("const [,, tag] = process.argv;\nconsole.log(tag);\n", "запускается с аргументами", None),
    "build_any.py": ('"""Build through some tool.\n\nRun: git build_any.py\n"""\n', "запускается через git", None),
    "build_size.sh": ('#!/bin/sh\n: "${1:?size}"\necho "$1"\n', "запускается с аргументами", None),
    "app.spec.js": ("\n", "тест", None),
}


def test_script_headers_as_people_write_them(tmp_path):
    hosts = actions._host_programs()
    for name, (text, expected, about) in HEADERS.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
        made = actions._script(tmp_path, name, "build", hosts)
        if isinstance(expected, list):
            assert made.get("argv") == expected and made["about"] == about, (name, made)
        else:
            assert made.get("why", "").startswith(expected), (name, made)


def test_a_pinned_action_is_not_hidden(scripted):
    product, companion, _ = scripted
    docs = next(a for a in actions.propose(companion) if a["source"] == "scripts/build_docs.py")
    actions.approve(companion, docs["id"])
    with pytest.raises(ValueError, match="закреплено"):
        actions.dismiss(companion, docs["id"])
    actions.revoke(companion, docs["id"])
    assert docs["id"] in {a["id"] for a in actions.listing(companion)["proposed"]}, "unpinned goes back to the proposals"


def test_a_run_is_there_while_its_record_is_being_rewritten(tmp_path):
    """Windows refuses a reader for the moment of the replacement: the owner was told there is no such run."""
    run = "run-0123456789ab"
    path = tmp_path / actions.RUNS / f"{run}.json"
    record = {"id": run, "action": "act-01234567", "state": "done", "output": ""}
    ch._write_json(path, record)
    stop = threading.Event()

    def rewrite():
        while not stop.is_set():
            ch._write_json(path, record)

    writer = threading.Thread(target=rewrite)
    writer.start()
    try:
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            assert actions.run_state(tmp_path, run)["state"] == "done"
    finally:
        stop.set()
        writer.join()
