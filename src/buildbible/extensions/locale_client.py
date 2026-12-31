"""Fixed stdio exchange for the single approved locale adapter."""
import json
import os
import sys
from pathlib import Path

from ..onboarding import jobs

ADAPTER = Path(__file__).with_name("locale_adapter.py")
ADAPTER_TIMEOUT = 45
PROTOCOL = "2025-03-26"


def _exchange(stdin, stdout, placeholders):
    def send(method, arguments, request_id=None):
        message = {"jsonrpc": "2.0", "method": method, "params": arguments}
        if request_id is not None:
            message["id"] = request_id
        stdin.write(json.dumps(message).encode("utf-8") + b"\n")
        stdin.flush()

    def receive(expected):
        raw = stdout.readline(16_385)
        if not raw or len(raw) > 16_384:
            raise ValueError("Invalid or missing MCP response")
        message = json.loads(raw)
        if message.get("id") != expected or "result" not in message or message.get("jsonrpc") != "2.0":
            raise ValueError("Unexpected MCP response")
        return message["result"]

    send("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                        "clientInfo": {"name": "buildbible-jobs", "version": "1"}}, 1)
    hello = receive(1)
    if hello.get("protocolVersion") != PROTOCOL or "tools" not in hello.get("capabilities", {}):
        raise ValueError("Unsupported local adapter protocol")
    send("notifications/initialized", {})
    send("tools/call", {"name": "compare", "arguments": {"placeholders": placeholders}}, 2)
    result = receive(2)
    if result.get("isError") or not result.get("content"):
        reason = next((item.get("text", "") for item in result.get("content", [])
                       if item.get("type") == "text"), "Missing tool result")
        raise ValueError(reason[:500])


def compare_locales(inputs, params, out):
    # All paths are pinned Jobs copies. The child receives a fixed script, no shell and no client secrets.
    target = out / "locales.json"
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "SYSTEMDRIVE", "LANG") if k in os.environ}
    result = jobs.run_program(
        [sys.executable, "-I", "-S", "-B", str(ADAPTER), str(inputs["reference"].resolve()),
         str(inputs["translation"].resolve()), str(target.resolve())],
        cwd=out, env=env, timeout=ADAPTER_TIMEOUT,
        interact=lambda stdin, stdout: _exchange(stdin, stdout, params.placeholders),
    )
    if result.code or not target.is_file():
        raise ValueError(f"Local locale adapter failed (exit {result.code}): {result.errors[-250:]}")
    return {"report": target}
