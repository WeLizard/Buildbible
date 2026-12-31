"""Read-only, bounded friction hints for a single explicitly selected Studio run.

This detects repeated *reported* BB MCP failures, not root causes. It never
exports commands, arguments, raw outputs, session IDs or chat text; no model,
background scanning, feedback writes or task changes.
"""
from pathlib import Path
import json
import re
from collections import defaultdict

from . import runs
from .mcp_server import registered_tool_names

MAX_RECORDS = 4000
MAX_BYTES = 4 * 1024 * 1024
MAX_LINE = 256 * 1024
MIN_FAILURES = 3
MAX_SIGNALS = 5


def _safe_file(root, run_id, name):
    if not isinstance(run_id, str) or not runs.RUN_ID.fullmatch(run_id):
        raise ValueError("Invalid run ID")
    root = Path(root).resolve()
    for path in (root / "runs", root / "runs" / run_id, root / "runs" / run_id / name):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("Redirected run metadata is not allowed")
        try:
            path.resolve().relative_to(root)
        except ValueError:
            raise ValueError("Run metadata is outside the registered project") from None
    return path


def _pairs(record, runner):
    """Emit only start or completed evidence; never examine payload text."""
    kind = record.get("type")
    fmt = runner.get("format")
    if fmt == "stream_json":
        msg = record.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            return
        prefix = runner.get("mcp_tool_prefix")
        for block in content:
            if not isinstance(block, dict):
                continue
            if kind == "assistant" and block.get("type") == "tool_use":
                name = block.get("name")
                if isinstance(name, str) and prefix and name.startswith(prefix):
                    yield "start", block.get("id"), name[len(prefix):]
            elif kind == "user" and block.get("type") == "tool_result":
                val = block.get("is_error", False)
                if type(val) is bool:
                    yield "end", block.get("tool_use_id"), val
    elif fmt == "exec_jsonl":
        item = record.get("item")
        if not isinstance(item, dict) or item.get("type") != "mcp_tool_call":
            return
        if kind == "item.started" and item.get("server") == runner.get("mcp_tool_server"):
            yield "start", item.get("id"), item.get("tool")
        elif kind == "item.completed" and item.get("status") in ("completed", "failed"):
            yield "end", item.get("id"), item["status"] == "failed"


def preview(companion, run_id):
    """No mutation even if a run was interrupted; bound bytes and record count."""
    meta_path = _safe_file(companion, run_id, "run.json")
    trace_path = _safe_file(companion, run_id, "events.jsonl")
    if not meta_path.is_file():
        raise FileNotFoundError("Run not found")
    with meta_path.open("rb") as f:
        meta = f.read(MAX_LINE + 1)
    if len(meta) > MAX_LINE:
        raise ValueError("Run metadata exceeds preview limit")
    try:
        summary = json.loads(meta)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("Invalid run metadata") from None
    if not isinstance(summary, dict) or summary.get("id") != run_id:
        raise ValueError("Run metadata identity mismatch")
    task = summary.get("target") if summary.get("kind") == "task" else None
    if not isinstance(task, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", task):
        task = None
    out = {"run_id": run_id, "task_id": task, "coverage": "unavailable",
           "reason": None, "records": 0, "bytes": 0, "malformed_records": 0, "signals": []}
    if summary.get("status") not in ("finished", "failed", "cancelled", "interrupted"):
        out["reason"] = "run_not_finished"
        return out
    if not trace_path.is_file():
        out["reason"] = "trace_unavailable"
        return out
    runner_id = summary.get("runner")
    if not isinstance(runner_id, str):
        out["reason"] = "unsupported_harness"
        return out
    try:
        runner = runs.load_catalog()["runners"].get(runner_id)
    except (OSError, ValueError):
        runner = None
    if not runner or not (runner.get("format") == "stream_json" and runner.get("mcp_tool_prefix") or
                          runner.get("format") == "exec_jsonl" and runner.get("mcp_tool_server")):
        out["reason"] = "unsupported_harness"
        return out
    allowed = frozenset(registered_tool_names())
    pending, seen = {}, set()
    streaks = defaultdict(list)
    candidates = {}
    out["coverage"] = "complete"
    initial = trace_path.stat()
    with trace_path.open("rb") as f:
        while out["records"] < MAX_RECORDS and out["bytes"] < MAX_BYTES:
            line = f.readline(min(MAX_LINE, MAX_BYTES - out["bytes"]) + 1)
            if not line:
                break
            if len(line) > MAX_LINE or len(line) > MAX_BYTES - out["bytes"]:
                out["coverage"], out["reason"] = "partial", "preview_limit"
                break
            n = out["records"]
            out["records"] += 1
            out["bytes"] += len(line)
            try:
                record = json.loads(line)
            except (ValueError, UnicodeError, RecursionError):
                out["malformed_records"] += 1
                continue
            if not isinstance(record, dict):
                out["malformed_records"] += 1
                continue
            for action, ident, value in _pairs(record, runner):
                if not isinstance(ident, str) or not 1 <= len(ident) <= 256:
                    continue
                if action == "start":
                    if isinstance(value, str) and value in allowed and ident not in seen:
                        pending.setdefault(ident, value)
                    continue
                tool = pending.pop(ident, None)
                if tool is None or ident in seen:
                    continue
                seen.add(ident)
                if value:
                    seq = streaks[tool]
                    seq.append(n)
                    if len(seq) >= MIN_FAILURES:
                        old = candidates.get(tool)
                        if old is None or len(seq) >= old["count"]:
                            candidates[tool] = {"kind": "repeated_tool_failure", "tool": tool,
                                                "count": len(seq), "first_line": seq[0], "last_line": n,
                                                "recovered_later": False}
                else:
                    if tool in candidates:
                        candidates[tool]["recovered_later"] = True
                    streaks[tool].clear()
        if out["coverage"] == "complete" and f.read(1):
            out["coverage"], out["reason"] = "partial", "preview_limit"
    final = trace_path.stat()
    if (initial.st_size, initial.st_mtime_ns) != (final.st_size, final.st_mtime_ns):
        out["coverage"], out["reason"] = "partial", "trace_changed"
    if out["malformed_records"] and out["coverage"] == "complete":
        out["coverage"], out["reason"] = "partial", "invalid_records"
    if pending and out["coverage"] == "complete":
        out["coverage"], out["reason"] = "partial", "unmatched_tool_calls"
    if summary.get("status") == "interrupted" and out["coverage"] == "complete":
        out["coverage"], out["reason"] = "partial", "interrupted_run"
    out["signals"] = sorted(candidates.values(), key=lambda s: (-s["count"], s["tool"]))[:MAX_SIGNALS]
    return out
