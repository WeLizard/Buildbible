"""Explicitly install or run the Antigravity Desktop Sidecar for one BB companion.

Setup creates a disabled sidecar; the owner reviews/enables it in Automations.
The worker uses the officially provided agentapi only inside its sidecar process.
No executable is taken from a request, and the worker cannot submit user prompts.
"""
from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from buildbible.onboarding import window_wake, changes as ch
from buildbible.onboarding import agent_setup


def _atomic_write(path: Path, data: bytes) -> None:
    """Replace one file atomically, removing only the temporary file we made."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def send(prompt):
    exe = shutil.which("agentapi")
    if not exe:
        raise RuntimeError("agentapi not available inside sidecar")
    result = subprocess.run([exe, "new-conversation", prompt], capture_output=True,
                            encoding="utf-8", errors="replace", timeout=30)
    if result.returncode:
        raise RuntimeError("Agent delivery not confirmed")
    return json.loads(result.stdout)["response"]["newConversation"]["conversationId"]

def setup(companion, project, home):
    settings = home / ".gemini" / "config"
    with ch.file_lock(settings / ".buildbible-setup.lock", what="Antigravity Sidecar setup"):
        return _setup_locked(companion, project, home)


def _setup_locked(companion, project, home):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,80}", project):
        raise ValueError("Invalid project ID")
    if not (companion / ".buildbible" / "project.json").is_file():
        raise ValueError("Not a BuildBible companion")
    source_server = "buildbible-" + project
    server = "bb-window-" + project
    settings = home / ".gemini" / "config"
    config_file = settings / "mcp_config.json"
    original = config_file.read_bytes()
    config = json.loads(original.decode("utf-8"))
    servers = config.get("mcpServers", {})
    entry = servers.get(source_server, {})
    if server in servers:
        raise ValueError("Dedicated server already exists; no files overwritten")
    # Refuse a different project's server, even if its display name happens to match.
    command, args = entry.get("command"), entry.get("args")
    if not isinstance(command, str) or not command or not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise ValueError("Unexpected configured MCP format; do not copy extra credentials")
    executable = Path(command)
    if not executable.is_absolute() or not executable.is_file() or not Path(sys.executable).samefile(executable):
        raise ValueError("The standard MCP command must use the verified Python executable")
    expected_args = agent_setup.cli_argv(command)[1:] + ["mcp", str(companion), "--agent", "antigravity"]
    if args != expected_args:
        raise ValueError("Connect this exact companion with the standard Antigravity MCP command first")
    side = settings / "sidecars" / ("buildbible-" + project + "-wake")
    if side.exists():
        raise ValueError("Sidecar already exists; no files overwritten")
    if set(entry) != {"command", "args"}:
        raise ValueError("Unexpected configured MCP format; do not copy extra credentials")
    if window_wake.status(companion).get("binding"):
        raise ValueError("A wake binding already exists")
    dedicated_args = list(args)
    dedicated_args[dedicated_args.index("--agent") + 1] = "antigravity-wake"
    servers[server] = {"command": entry["command"], "args": dedicated_args}
    # Stage only our disabled Sidecar spec. Never copy the shared MCP config.
    side.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{side.name}-", dir=side.parent))
    spec = {"display_name": f"BuildBible — {project}", "description": "Deliver explicit read-only duty wakes for one project.",
            "command": sys.executable, "args": [str(Path(__file__).resolve()), "worker", str(companion)],
            "restart_policy": "always",
            "agent_permissions": {"workspace_uris": [], "access_grants": [
                f"mcp({server}/duty_take)", f"mcp({server}/duty_finish)"]}}
    spec_bytes = (json.dumps(spec, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    try:
        (staging / "sidecar.json").write_bytes(spec_bytes)
        if config_file.read_bytes() != original:
            raise ValueError("MCP configuration changed while planning; no configuration overwritten")
        os.replace(staging, side)
        updated_bytes = (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        try:
            if config_file.read_bytes() != original:
                raise ValueError("MCP configuration changed while planning; no configuration overwritten")
            _atomic_write(config_file, updated_bytes)
            window_wake.bind(companion, "antigravity-wake", server, "Antigravity Desktop")
        except Exception:
            # Roll back only our exact config version; concurrent edits win.
            if config_file.is_file() and config_file.read_bytes() == updated_bytes:
                _atomic_write(config_file, original)
            if (side / "sidecar.json").is_file() and (side / "sidecar.json").read_bytes() == spec_bytes:
                (side / "sidecar.json").unlink()
                side.rmdir()
            raise
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return side

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    install = sub.add_parser("setup")
    install.add_argument("companion", type=Path)
    install.add_argument("project")
    worker = sub.add_parser("worker")
    worker.add_argument("companion", type=Path)
    args = parser.parse_args()
    companion = args.companion.resolve()
    if args.action == "setup":
        print(setup(companion, args.project, Path.home()))
        print("Owner: enable the disabled Sidecar in Antigravity Automations.")
        return
    if not os.environ.get("ANTIGRAVITY_EXECUTABLE_DATA_DIR"):
        raise SystemExit("Run only inside the Antigravity Sidecar.")
    while True:
        try:
            window_wake.run_once(companion, send)
        except ValueError:
            # Invalid journal fails closed; owner sees the invalid state in BB.
            pass
        time.sleep(5)

if __name__ == "__main__":
    main()
