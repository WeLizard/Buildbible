"""Shipped stdio MCP child. The parent pins both inputs and the output at process creation."""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

PLACEHOLDER = re.compile(r"(?<!\{)\{([A-Za-z_]\w*)\}(?!\})")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate locale key")
        result[key] = value
    return result


def _strings(path):
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("Locale file exceeds 1 MiB")
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(data, dict) or not all(isinstance(value, str) for value in data.values()):
        raise ValueError("Expected a flat JSON object with string values")
    return data


def compare_files(reference, translation, placeholders):
    base, target = _strings(reference), _strings(translation)
    findings = []
    for key in sorted(base.keys() | target.keys()):
        if key not in base:
            kind = "extra"
        elif key not in target:
            kind = "missing"
        elif placeholders and Counter(PLACEHOLDER.findall(base[key])) != Counter(PLACEHOLDER.findall(target[key])):
            kind = "placeholders"
        else:
            continue
        findings.append({"key": key, "kind": kind})
    return {"findings": findings}


PROTOCOL = "2025-03-26"
TOOL = {"name": "compare", "description": "Compare the two pinned locale dictionaries.",
        "inputSchema": {"type": "object", "additionalProperties": False,
                        "properties": {"placeholders": {"type": "boolean", "default": True}}}}


def call_compare(params, reference, translation, output):
    arguments = params.get("arguments", {})
    if params.get("name") != TOOL["name"]:
        raise ValueError("Unknown tool")
    if not isinstance(arguments, dict) or arguments.keys() - {"placeholders"}:
        raise ValueError("Invalid compare arguments")
    placeholders = arguments.get("placeholders", True)
    if type(placeholders) is not bool:
        raise ValueError("Expected a boolean for placeholders")
    try:
        report = compare_files(reference, translation, placeholders)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except (ValueError, OSError, RecursionError) as exc:
        return {"isError": True, "content": [{"type": "text", "text": str(exc)[:500]}]}
    return {"content": [{"type": "text", "text": f"{len(report['findings'])} findings"}]}


class InvalidRequest(ValueError):
    """The message is not a JSON-RPC request object."""


def main(reference, translation, output):
    """Bounded stdio MCP endpoint for one pinned tool. EOF ends the process."""
    state = "new"
    while raw := sys.stdin.buffer.readline(16385):
        if len(raw) > 16384:
            raise ValueError("MCP message exceeds limit")
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            msg = json.loads(raw)
            if (not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0"
                    or not isinstance(msg.get("method"), str)
                    or ("id" in msg and type(msg["id"]) not in (int, str))):
                raise InvalidRequest("Invalid JSON-RPC request")
            method = msg["method"]
            if "id" not in msg:
                if method == "notifications/initialized" and state == "negotiating":
                    state = "ready"
                continue
            reply["id"] = msg["id"]
            params = msg.get("params", {})
            if not isinstance(params, dict):
                raise ValueError("Expected object parameters")
            if method == "initialize" and state == "new":
                info = params.get("clientInfo")
                if (not isinstance(params.get("protocolVersion"), str)
                        or not isinstance(params.get("capabilities"), dict)
                        or not isinstance(info, dict)
                        or not all(isinstance(info.get(key), str) for key in ("name", "version"))):
                    raise ValueError("Invalid MCP initialize parameters")
                reply["result"] = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                                   "serverInfo": {"name": "buildbible-local-locales", "version": "1"}}
                state = "negotiating"
            elif method == "ping":
                reply["result"] = {}
            elif state != "ready":
                raise ValueError("Initialize the adapter first")
            elif method == "tools/list":
                reply["result"] = {"tools": [TOOL]}
            elif method == "tools/call":
                reply["result"] = call_compare(params, reference, translation, output)
            else:
                reply["error"] = {"code": -32601, "message": "Unknown method"}
        except InvalidRequest as exc:
            reply["error"] = {"code": -32600, "message": str(exc)}
        except json.JSONDecodeError:
            reply["error"] = {"code": -32700, "message": "Invalid JSON"}
        except ValueError as exc:
            reply["error"] = {"code": -32602, "message": str(exc)}
        sys.stdout.buffer.write(json.dumps(reply).encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    main(*(Path(arg) for arg in sys.argv[1:]))
