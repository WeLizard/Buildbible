"""Task execution shared by the human Studio and agent interfaces.

Automated checks are bound to code state. Human observations are explicit manual
evidence, never substituted for executed tests. Both use the companion journal;
no LLM, external service or HTTP command executor is required for manual work.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Union
from urllib.parse import urlsplit

from . import checks as approved_checks
from . import owner_words
from .changes import TASK_ID, _check_name, _record, _write_json, record_agent_event, source_path

TAIL = 8000
UNTRACKED_LIMIT = 50 * 1024 * 1024


def _task(task: str) -> str:
    return _check_name("task", task, TASK_ID)


def _git(cwd: Path, *args: str, stdin: Optional[bytes] = None) -> Optional[bytes]:
    try:
        input_args = {"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}
        out = subprocess.run(["git", "--no-optional-locks", *args], cwd=cwd,
                             capture_output=True, timeout=120, **input_args)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout if out.returncode == 0 else None


def code_state(cwd: Path) -> Dict[str, Any]:
    """Identity of the exact code a check runs on, or ``known: False`` when it cannot be established.

    Commit, tracked changes (binary-safe diff) and the content of untracked files that
    the project does not ignore. Ignored files (caches, reports) do not count. Without
    git, or with an unreadable or oversized untracked file, the state is unknown and
    no evidence can count for it (review on WeLizard/BuildBible#16).
    """
    head = (_git(cwd, "rev-parse", "HEAD") or b"").decode("ascii", "replace").strip()

    def unknown(reason: str) -> Dict[str, Any]:
        return {"head": head or None, "known": False, "reason": reason}

    if not head:
        return unknown("не git-репозиторий: состояние кода не зафиксировать")
    # No external diff tools or textconv: the hash must depend on the bytes only.
    status = _git(cwd, "status", "--porcelain=v1", "-z")
    diff = _git(cwd, "diff", "HEAD", "--binary", "--no-ext-diff", "--no-textconv")
    untracked = _git(cwd, "ls-files", "--others", "--exclude-standard", "-z")
    if status is None or diff is None or untracked is None:
        return unknown("git не ответил")
    digest = hashlib.sha256(status)
    digest.update(b"\0")
    digest.update(diff)
    names = sorted(n for n in untracked.split(b"\0") if n)
    for name in names:
        shown = name.decode(errors="replace")
        try:
            if (Path(cwd) / name.decode("utf-8", "surrogateescape")).lstat().st_size > UNTRACKED_LIMIT:
                return unknown(f"слишком большой новый файл: {shown}")
        except OSError:
            return unknown(f"не читается новый файл: {shown}")
    if names:
        # git hashes the content itself, without loading the files into this process.
        blobs = _git(cwd, "hash-object", "--no-filters", "--stdin-paths", stdin=b"\n".join(names) + b"\n")
        if blobs is None:
            return unknown("не удалось вычислить содержимое новых файлов")
        for name, blob in zip(names, blobs.split()):
            digest.update(b"\0" + name + b"\0" + blob)
    dirty = bool(status.strip())
    return {"head": head, "known": True, "dirty": dirty, "changes": digest.hexdigest()[:20] if dirty else None}


def project_state(companion: Path, cwd: Path) -> Dict[str, Any]:
    """Use Git only within the registered product, or an explicitly approved file scope.

    Never allow Git's ancestor discovery to scan an enclosing repository that
    is outside the product. Scope capture is opt-in and independent of cwd.
    """
    from ..storage.safe_io import is_inside, plain_path
    from . import evidence_scope
    product = approved_checks.checked_cwd(companion, None)
    cwd = approved_checks.checked_cwd(companion, cwd)
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if top:
        try:
            repo = plain_path(Path(top.decode("utf-8", "surrogateescape").strip()).resolve(strict=True))
            if is_inside(repo, product):
                state = code_state(repo)
                if state.get("known"):
                    state["repo_root"] = os.path.normcase(repo.relative_to(product).as_posix()).replace(os.sep, "/")
                return state
        except (OSError, ValueError, UnicodeError):
            return {"head": None, "known": False, "reason": "Git root cannot be established inside the product."}
        local = evidence_scope.capture(companion)
        if not local.get("known") and not local.get("kind"):
            local["reason"] = "Git root is outside the registered product; no owner-approved local file evidence scope."
        return local
    return evidence_scope.capture(companion)


def _workdir(companion: Path, cwd: Optional[Path]) -> Path:
    # Result identity is subject to the same registered-product boundary as a check.
    return approved_checks.checked_cwd(companion, cwd)


def _task_stage(companion: Path, task: str, stage: Optional[str]) -> dict:
    if stage is None:
        return {}
    from .route import route_state, stage_of
    route = route_state(Path(companion))
    if stage_of(task):
        raise ValueError(f"{task} — сам этап маршрута: бери его без поля stage")
    if not any(row["id"] == stage for row in route["stages"]):
        known = ", ".join(f"{row['id']} «{row['title']}»" for row in route["stages"])
        raise ValueError(f"В маршруте проекта нет этапа {stage!r}. " + (f"Есть: {known}. " if known else "Маршрут пуст. ")
                         + "Поле stage необязательно: без него задача берётся сама по себе")
    return {"task_stage": stage, "task_stage_plan": route["plan"]}


def take(companion: Path, agent: str, task: str, note: str = "", *, stage: Optional[str] = None) -> Dict[str, Any]:
    from .claims import claim_task
    return claim_task(companion, f"agent:{agent}", _task(task), note or "взял задачу",
                      **_task_stage(companion, task, stage))


def _execute(argv: List[str], cwd: Path, temp: Path, timeout: int):
    """Run in a process tree (killed whole on timeout) with TEMP/TMP inside the companion."""
    from .proctree import Tree
    temp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for name in ("TEMP", "TMP", "TMPDIR"):
        env[name] = str(temp)
    program = shutil.which(argv[0], path=env.get("PATH")) or argv[0]
    try:
        tree = Tree([program, *argv[1:]], str(cwd), env)
    except OSError as exc:
        shutil.rmtree(temp, ignore_errors=True)
        return None, b"", str(exc).encode("utf-8")
    try:
        try:
            out, err = tree.proc.communicate(timeout=timeout)
            return tree.proc.returncode, out, err
        except subprocess.TimeoutExpired:
            tree.kill()
            try:
                out, err = tree.proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                out, err = b"", b""
            return None, out or b"", (err or b"") + b"\n[timeout]"
    finally:
        tree.close()
        shutil.rmtree(temp, ignore_errors=True)


def execution_binding(record: Dict[str, Any]) -> str:
    """Whether the executed process was tied to a known stable state at execution.

    This is distinct from exit code and from whether the state still matches
    an eventual result; even a known bound check does not imply acceptance.
    """
    after = record.get("after") or {}
    if not record.get("known") or not after.get("known"):
        return "unknown"
    if {key: record.get(key) for key in after} != after:
        return "changed_during_check"
    return "bound_at_execution"


def describe_execution_binding(record: Dict[str, Any]) -> str:
    binding = execution_binding(record)
    if binding == "unknown":
        reason = record.get("reason") or (record.get("after") or {}).get("reason") or "state unavailable"
        return f"Evidence binding: unknown ({reason}); process exit does not prove file state. Do not count as a state-bound check."
    if binding == "changed_during_check":
        return "Evidence binding: changed_during_check; process exit does not prove the final state. Rerun on the final state."
    scope_note = (f" Scope: {record.get('input_count')} owner-approved files, not a whole-project proof."
                  if record.get("kind") == "file_scope" else "")
    return "Evidence binding: bound_at_execution; evidence is evaluated again against the submitted state. Owner acceptance remains separate." + scope_note


def run_check(companion: Path, agent: str, task: str, command: Union[str, List[str]],
              cwd: Optional[Path] = None, timeout: int = 1800, *,
              claim_id: Optional[str] = None) -> Dict[str, Any]:
    """Run a check the owner approved: ``command`` is its id or exactly its argv (S.2)."""
    companion = Path(companion)
    _task(task)
    from .claims import before_check
    effective_claim = before_check(companion, f"agent:{agent}", task, claim_id)
    check = approved_checks.resolve(companion, command)
    command = list(check["argv"])
    approved = check.get("cwd", "")
    cwd = approved_checks.checked_cwd(companion, cwd, approved)
    if approved and cwd != approved_checks.checked_cwd(companion, None, approved):
        raise ValueError("Папка запуска отличается от одобренной владельцем. Укажите check_id нужной проверки.")
    check_cwd = cwd.relative_to(approved_checks.checked_cwd(companion, None)).as_posix()
    from . import evidence_scope
    state = evidence_scope.check_coverage(companion, cwd, command, project_state(companion, cwd))
    started = time.monotonic()
    evidence_id = "ev-" + uuid.uuid4().hex[:12]
    exit_code, out, err = _execute(command, cwd, companion / "tmp" / evidence_id, timeout)
    seconds = round(time.monotonic() - started, 1)
    # Evidence counts only for the state the check ran on. A check that changed the
    # working copy (outside ignored files) did not test what it left behind.
    after = evidence_scope.check_coverage(companion, cwd, command, project_state(companion, cwd))
    changed_by_check = after != state
    record = {"id": evidence_id, "task": task, "agent": agent, "command": command, "check": check["id"], "cwd": str(cwd),
              "exit": exit_code, "seconds": seconds, **state, "after": after,
              "stdout_tail": out[-TAIL:].decode("utf-8", "replace"),
              "stderr_tail": err[-TAIL:].decode("utf-8", "replace")}
    record["evidence_binding"] = execution_binding(record)
    path = companion / "evidence" / task / f"{evidence_id}.json"
    _write_json(path, record)
    passed = exit_code == 0
    where = ((state["head"] or "без git")[:10] + (" + незакоммиченное" if state.get("dirty") else "")
             if state["known"] else f"неизвестном состоянии ({owner_words.said(state['reason'])})")
    text = f"{'✓' if passed else '✗'} {' '.join(command)} (код {exit_code}, {seconds} с) на {where}"
    if state.get("kind") == "file_scope" and state.get("known"):
        text += f"; проверка относится к {state['input_count']} выбранным файлам, а не ко всему проекту"
    if changed_by_check:
        text += "; проверка изменила рабочую копию — новое состояние ею не проверено"
    record_agent_event(companion, agent, "evidence", task, text, evidence=evidence_id, passed=passed,
                       state=state, changed_by_check=changed_by_check or None, command=command,
                       check_id=check["id"], check_cwd=check_cwd, evidence_binding=record["evidence_binding"],
                       file=str(path.relative_to(companion)), claim_id=effective_claim, expected_unchanged=True)
    return record


def _evidence_type(value: Optional[str]) -> Optional[str]:
    if value is None or value == "":
        return None
    kinds = kinds_of(value) if isinstance(value, str) else []
    if not kinds or len(kinds) > 8 or not all(re.fullmatch(r"[a-z][a-z0-9_]{0,63}", kind) for kind in kinds):
        raise ValueError("Некорректный вид доказательства")
    return ",".join(kinds)


def kinds_of(value: Optional[str]) -> List[str]:
    """The kinds one entry names: a stage may ask for several and one hand-in may carry them all."""
    return list(dict.fromkeys(kind.strip() for kind in (value or "").split(",") if kind.strip()))


def _result_check_coverage(companion: Path, task: str, state: dict) -> tuple[dict[str, str], list[str]]:
    """Revalidate explicit arguments of matching previously executed checks.

    A literal path absent at check time may now exist outside the observed
    state. Only the recorded argv/cwd of checks on the same state are examined;
    no commands are run and older unbound checks cannot become evidence.
    """
    if not state.get("known"):
        return {}, []
    from . import changes as ch, evidence_scope
    errors: list[int] = []
    events = ch.read_events(companion, errors)
    if errors:
        raise ValueError("Cannot establish check coverage: damaged event journal.")
    latest = {}
    for e in events:
        if (e.get("target") == task and e.get("kind") == "evidence" and e.get("check_id")
                and e.get("evidence_kind") != "manual" and not e.get("changed_by_check")
                and e.get("evidence_binding") in (None, "bound_at_execution")
                and _same_state(e.get("state"), state)):
            latest[e["check_id"]] = e
    if len(latest) > 64:
        return {"*": "Too many matching checks for bounded coverage revalidation; submit a smaller verified set."}, []
    rejected, verified = {}, []
    for check_id, e in latest.items():
        try:
            if (not isinstance(e.get("check_cwd"), str) or not isinstance(e.get("command"), list)
                    or not e["command"] or not all(isinstance(arg, str) for arg in e["command"])
                    or not isinstance(e.get("evidence"), str)):
                raise ValueError("Recorded check has no exact identity or working folder; rerun it.")
            cwd = approved_checks.checked_cwd(companion, e["check_cwd"])
            covered = evidence_scope.check_coverage(companion, cwd, e["command"], state)
            if not covered.get("known"):
                rejected[check_id] = covered.get("reason", "Check coverage unavailable.")
            else:
                verified.append(e["evidence"])
        except (OSError, ValueError, TypeError):
            rejected[check_id] = "Recorded check folder or explicit input coverage cannot be established; rerun it."
    return rejected, verified


def report(companion: Path, agent: str, task: str, summary: str, link: Optional[str] = None,
           cwd: Optional[Path] = None, evidence_type: Optional[str] = None,
           files: Optional[List[Dict[str, str]]] = None, *, stage: Optional[str] = None,
           claim_id: Optional[str] = None, shows: Optional[List[Dict[str, Any]]] = None, changed: Optional[str] = None,
           checked: Optional[str] = None, left: Optional[str] = None, _stage_guard: Optional[dict] = None) -> Dict[str, Any]:
    """Record a result, optionally referencing existing files in the product or companion. ``shows``: pairs «было —
    стало» the owner decides by; ``changed``, ``checked``, ``left``: the same in words (``answers.py``)."""
    companion = Path(companion)
    _task(task)
    from .claims import before_check
    effective_claim = before_check(companion, f"agent:{agent}", task, claim_id)
    if link and not re.match(r"^https?://", link, re.I):
        raise ValueError("The result link must be an http(s) URL")
    kind = _evidence_type(evidence_type)
    from . import route
    stage_id = route.stage_of(task)
    if stage_id is not None and _stage_guard is None:
        _stage_guard = route.prepare_stage_submission(companion, stage_id, kind)
    if files is not None:
        from .result_files import validate_files
        files = validate_files(companion, files, stage=task.startswith("stage."))
    from .answers import clean_words, forget_files, handed_shows
    said = {"shows": handed_shows(companion, task, shows, files, stage=task.startswith("stage.")) or None,
            **{name: clean_words(name, value) for name, value in (("changed", changed), ("checked", checked), ("left", left))}}
    state = project_state(companion, _workdir(companion, cwd))
    coverage_rejections, covered_evidence_ids = _result_check_coverage(companion, task, state)
    try:
        return record_agent_event(companion, agent, "result", task, summary, link=link, state=state,
                                  coverage_rejections=coverage_rejections or None, covered_evidence_ids=covered_evidence_ids, evidence_type=kind, files=files or None, claim_id=effective_claim, expected_unchanged=True,
                                  _stage_guard=_stage_guard, **said, **_task_stage(companion, task, stage))
    finally:
        forget_files(companion, task)  # of an answer that was not taken nothing is left either


def record_manual_work(companion: Path, task: str, action: str, text: str,
                       link: Optional[str] = None, evidence_type: Optional[str] = None, *,
                       claim_id: Optional[str] = None, _stage_guard: Optional[dict] = None) -> Dict[str, Any]:
    """Owner-authorized UI/API entry to the SAME task journal and result reducer.

    The HTTP adapter must authenticate the owner before calling this function.
    Identity/state/command/success are not accepted from the client. An optional
    link is a reference only: no request, upload, installation or shell execution.
    Manual evidence is a signed-in owner's statement, not a verified test result.
    """
    if not isinstance(task, str) or not TASK_ID.fullmatch(task):
        raise ValueError("Некорректный ID задачи")
    if action not in ("take", "evidence", "result"):
        raise ValueError("Неизвестное действие ручной работы")
    if not isinstance(text, str) or not text.strip() or len(text) > 20000:
        raise ValueError("Нужно описание от 1 до 20000 символов")
    if link:
        if len(link) > 2048 or any(ord(c) < 32 or c.isspace() for c in link) or "\\" in link:
            raise ValueError("Некорректная ссылка")
        try:
            parsed = urlsplit(link)
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Некорректная ссылка") from exc
        if (parsed.scheme.lower() not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            raise ValueError("Ссылка должна быть HTTP(S), без учётных данных")
        if action == "take":
            raise ValueError("Для начала работы ссылка не нужна")
    kind = _evidence_type(evidence_type)
    if kind and action == "take":
        raise ValueError("Вид доказательства не нужен для начала работы")
    companion = Path(companion)
    effective_claim = claim_id
    if action == "result":
        from .claims import before_check
        effective_claim = before_check(companion, "owner", task, claim_id)
        from . import route
        stage_id = route.stage_of(task)
        if stage_id is not None and _stage_guard is None:
            _stage_guard = route.prepare_stage_submission(companion, stage_id, kind)
    fields: Dict[str, Any] = {"actor_type": "human", "evidence_type": kind}
    # Reading Git metadata is local. A non-Git source stays state_unknown; manual
    # work itself remains available and an owner decision is still independent.
    if action != "take":
        fields.update(state=project_state(companion, source_path(companion, "product")), link=link)
    if action == "result":
        rejected, covered = _result_check_coverage(companion, task, fields["state"])
        fields.update(coverage_rejections=rejected or None, covered_evidence_ids=covered)
    if action == "evidence":
        fields.update(evidence="manual-" + uuid.uuid4().hex,
                      evidence_kind="manual", verification="owner_statement")
    if action == "take":
        from .claims import claim_task
        return claim_task(companion, "owner", task, text, **fields)
    from .claims import append_work_event
    return append_work_event(companion, "owner", action, task, text, effective_claim,
                             expected_unchanged=action == "result", _stage_guard=_stage_guard, **fields)


VERDICT_TEXT = {
    "none": "", "in_work": "в работе",
    "not_checked": "сдано, но проверки на этом состоянии кода не запускались",
    "checks_failed": "сдано, но есть упавшие проверки на этом состоянии кода",
    "checks_passed": "сдано, проверки пройдены на этом состоянии кода",
    "state_unknown": "сдано; проверки не засчитаны: состояние файлов проекта не удалось зафиксировать",
}


def _agent(event: Dict[str, Any]) -> str:
    return event["by"].removeprefix("agent:")


def _same_state(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> bool:
    if not (a and b and a.get("known") and b.get("known")):
        return False  # an unknown state never matches, not even another unknown one
    if a.get("kind", "git") != b.get("kind", "git"):
        return False
    if a.get("kind") == "file_scope" and a.get("scope_id") != b.get("scope_id"):
        return False
    if a.get("kind", "git") == "git" and a.get("repo_root") != b.get("repo_root"):
        return False  # legacy/new or distinct roots require a fresh check
    return a["head"] == b["head"] and a["changes"] == b["changes"]


def work_state(events: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Same task/result history for people and agents; acceptance stays separate.

    Only executed checks contribute to the automatic verdict. Manual statements
    remain visible with author and source state but never become pass/fail tests.
    """
    from .answers import SAID, attempt_of, decision_of, said_attempt
    from .claims import claim_state, public_state
    events_by_task: Dict[str, List[Dict[str, Any]]] = {}
    tasks: Dict[str, Dict[str, Any]] = {}
    for e in events:
        if e.get("target"):
            events_by_task.setdefault(e["target"], []).append(e)
    claims = {task: claim_state(task_events, task) for task, task_events in events_by_task.items()}
    for e in events:
        target = e.get("target")
        if not target or e["kind"] not in ("take", "evidence", "result", "accept", "return",
                                           "claim_release", "claim_handoff", "claim_recover", "cancel", "task_reopened"):
            continue
        claim = claims[target]
        if e["id"] in claim["ignored_events"]:
            continue
        if e["kind"] == "task_reopened":  # the owner put it back on the list: nobody holds it
            if target in tasks:
                tasks[target].update(result=None, decision=None, word=None)
            continue
        if e["kind"] in ("claim_release", "claim_handoff", "claim_recover") and e["id"] not in claim["transitions"]:
            continue
        # ``attempts``: every answer with what he said about it then; ``word``: what holds now, nothing once the work goes on
        t = tasks.setdefault(target, {"agent": None, "evidence": [], "result": None, "decision": None, "attempts": [], "word": None})
        if e["kind"] == "take":
            t.update(agent=_agent(e), word=None)
        elif e["kind"] in ("claim_release", "claim_handoff", "claim_recover"):
            t.update(agent=(e.get("successor") or "").removeprefix("agent:") or None,
                     result=None, decision=None)
            if t["word"] and t["word"]["kind"] == "accept":
                t["word"] = None
        elif e["kind"] == "evidence":
            t["evidence"].append({"id": e.get("evidence"), "at": e["at"], "passed": e.get("passed"),
                                  "text": e["text"], "state": e.get("state"), "command": e.get("command"), "check_id": e.get("check_id"), "check_cwd": e.get("check_cwd"),
                                  "file": e.get("file"), "by": e["by"], "link": e.get("link"),
                                  "evidence_kind": e.get("evidence_kind", "automated"),
                                  "evidence_type": e.get("evidence_type"), "claim_id": e.get("claim_id"),
                                  "changed_by_check": bool(e.get("changed_by_check")),
                                  "evidence_binding": e.get("evidence_binding")})
        elif e["kind"] == "result":
            t.update(result={"id": e["id"], "at": e["at"], "summary": e["text"], "link": e.get("link"),
                             "state": e.get("state"), "agent": _agent(e),
                             "evidence_type": e.get("evidence_type"), "files": e.get("files"),
                             "claim_id": e.get("claim_id"),
                             **({"coverage_rejections": e["coverage_rejections"]} if e.get("coverage_rejections") else {}),
                             **({"covered_evidence_ids": e["covered_evidence_ids"]} if "covered_evidence_ids" in e else {})}, decision=None, word=None)
            t["attempts"].append(attempt_of(e))
        elif e["kind"] in ("accept", "return"):
            if str(e.get("ref") or "").startswith(SAID) and all(a["id"] != e["ref"] for a in t["attempts"]):
                t["attempts"].append(said_attempt(e))
            for attempt in t["attempts"]:
                if attempt["id"] == e.get("ref"):
                    attempt["decision"] = decision_of(e)
            if t["result"] and e.get("ref") == t["result"]["id"]:
                t["decision"] = decision_of(e)
            if str(e.get("ref") or "").startswith(SAID) or t["result"] and e.get("ref") == t["result"]["id"]:
                t["word"] = {**decision_of(e), "ref": e["ref"]}
    for task, t in tasks.items():
        t["claim"] = public_state(claims[task])
        # A conflicting or stopped holder is not a current executor; keep its
        # identity and history inside claim rather than labeling it active.
        t["agent"] = (None if t["claim"]["status"] in ("free", "cancelled", "conflict")
                      else (t["claim"]["holder"] or "").removeprefix("agent:") or None)
        result = t["result"]
        t["manual_evidence_count"] = sum(ev["evidence_kind"] == "manual" for ev in t["evidence"])
        if not result:
            t["verdict"] = "in_work" if t["agent"] else "none"
            t["verdict_text"] = VERDICT_TEXT[t["verdict"]]
            continue
        latest: Dict[tuple, Dict[str, Any]] = {}
        rejected = result.get("coverage_rejections") or {}
        covered = result.get("covered_evidence_ids")
        late_coverage = set()
        for ev in t["evidence"]:  # journal order: the last run of a command on this state wins
            if (ev["evidence_kind"] != "manual" and not ev["changed_by_check"]
                    and ev.get("evidence_binding") in (None, "bound_at_execution")
                    and _same_state(ev["state"], result["state"])
                    and "*" not in rejected and ev.get("check_id") not in rejected
                    and (not t["claim"]["generation_required"] or ev.get("claim_id") == result.get("claim_id"))):
                if covered is not None and ev.get("check_id") and ev["id"] not in covered:
                    late_coverage.add(ev["check_id"])
                    continue
                late_coverage.discard(ev.get("check_id"))
                key = ("check", ev["check_id"]) if ev.get("check_id") else ("legacy_argv", *tuple(ev["command"] or ()))
                latest[key] = ev
        if not (result["state"] or {}).get("known"):
            t["verdict"] = "state_unknown"
        elif late_coverage or not latest:
            t["verdict"] = "not_checked"
        elif all(ev["passed"] for ev in latest.values()):
            t["verdict"] = "checks_passed"
        else:
            t["verdict"] = "checks_failed"
        t["checks_on_result"] = len(latest)
        t["verdict_text"] = VERDICT_TEXT[t["verdict"]]
        if (result.get("state") or {}).get("kind") == "file_scope" and (result.get("state") or {}).get("known"):
            t["verdict_text"] += f" (сверено выбранных файлов: {result['state']['input_count']}, а не весь проект)"
        if rejected:
            t["verdict_text"] += " (часть проверок не засчитана: файлы с тех пор изменились; их нужно запустить снова)"
        if late_coverage:
            t["verdict_text"] += " (после сдачи запускали ещё проверки; чтобы их засчитать, работу нужно сдать снова)"
    return tasks


def cancelled_tasks(events: List[Dict[str, Any]]) -> set:
    """Tasks the owner cancelled and has not taken back into work since."""
    from .claims import lifts_cancel
    out: set = set()
    for e in events:
        if e.get("kind") == "cancel" and e.get("by") == "owner":
            out.add(e.get("target"))
        elif e.get("target") in out and lifts_cancel(e):
            out.discard(e.get("target"))
    return out


def owner_tasks(events: List[Dict[str, Any]], closed: bool = False) -> List[Dict[str, Any]]:
    """Tasks the owner added in the Studio (not copies of the source queue), in his latest words. ``closed``: with
    those he marked done (``done``) or cancelled (``cancelled``)."""
    cancelled = cancelled_tasks(events)
    text = {e["target"]: e["text"] for e in events if e["kind"] == "own_text" and e.get("target")}
    done: Dict[str, bool] = {}
    for e in events:
        if e["kind"] in ("task_done", "task_reopened") and e.get("target"):
            done[e["target"]] = e["kind"] == "task_done"
    return [{"id": e["target"], "text": text.get(e["target"], e["text"]), "at": e["at"],
             **({"done": True} if done.get(e["target"]) else {}), **({"cancelled": True} if e["target"] in cancelled else {})}
            for e in events if e["kind"] == "create" and e.get("target")
            and (closed or not (done.get(e["target"]) or e["target"] in cancelled))]


def read_task_status(companion: Path, task: str) -> dict[str, Any]:
    """Resolve the same queue identity in MCP and CLI as the checked writers.

    This operation never reserves, updates or repairs the task.
    """
    from . import changes as ch
    from .claims import claim_state, public_state
    from .queue_identity import queue_identities
    _task(task)
    for _ in range(2):
        errors: list[int] = []
        events = ch.read_events(companion, errors)
        if errors:
            raise ValueError("Task state unavailable: damaged event journal.")
        queue = ch.canonical_queue(companion, include_closed=True)
        identities = queue_identities(companion, queue, events)
        if ch.read_events(companion, errors) == events and not errors:
            break
    else:
        raise ValueError("Task state unavailable: journal changed during status read.")
    requested = task
    identity = next((i for i in identities if task in i["related_ids"]), None)
    if identity and identity["requires_owner"]:
        raise ValueError(f"{task}: ambiguous queue identity {identity['label']}; ask the owner to reconcile existing tasks.")
    if identity:
        task = identity["effective_id"]
    own = [e for e in events if e.get("target") == task]
    if not own and (queue or {}).get("unreadable"):
        raise ValueError("Task state unavailable: canonical queue unreadable; cannot resolve this task.")
    state = work_state(own).get(task) or {"claim": public_state(claim_state(own, task))}
    if task != requested:
        state = {**state, "task_id": task, "requested_task_id": requested,
                 "identity_label": identity["label"], "note": "Use task_id, not the alternate queue reference, for writes."}
    return state
