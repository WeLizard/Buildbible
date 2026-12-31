"""Every action an agent has over MCP, from the command line: ``buildbible call <companion> [<action>] [name=value …] --agent <name>``.

There is no second list here. The actions, their words and their parameters come from the registration the MCP server uses, so what one door
opens the other opens too, with the same rights: the owner's decisions are not among them.

A command ends at once, while a background job lives in the process that started it. Such an action is therefore done by a keeper: a hidden
process that writes the answer for this command and stays until its jobs are over.
"""
from __future__ import annotations

import argparse
import contextlib
import difflib
import inspect
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import typing
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# What may leave a job running behind it. An action that is missing here still finishes its job: the command then waits for it itself.
STARTS_WORK = frozenset({"start_job", "start_pipeline", "start_gated_job", "pipeline_again", "pipeline_status", "compare_takes", "use_tool"})
KEEP = "--keep"
LINE = 140  # of the list: enough to choose by
HOW = ("One action: buildbible call <companion> <action> --how. Values: name=text, name=<JSON> for numbers, lists and objects, "
       "name=@file for the text of a file, or all at once: --json '{…}' (--json - reads them from stdin).")


class _Actions:
    """Takes the place of the MCP server in the registration and keeps the functions."""

    def __init__(self) -> None:
        self.items: Dict[str, Callable[..., Any]] = {}

    def tool(self):
        def register(fn):
            self.items[fn.__name__] = fn
            return fn
        return register


def actions(companion: Path, agent: str) -> Dict[str, Callable[..., Any]]:
    from . import mcp_server
    found = _Actions()
    companion = mcp_server.opened(companion, agent)
    mcp_server.offer(found, companion, agent, mcp_server.scope(companion, agent))
    return found.items


# ---- Words of the command → values of the action ---------------------------------------------------------

_JSON = {dict: "an object", list: "a list", int: "a whole number", float: "a number", bool: "true or false"}


def _kinds(hint: Any) -> List[type]:
    """The plain types a parameter takes: Optional[Dict[str, Any]] → dict and None."""
    if typing.get_origin(hint) is typing.Union:
        return [kind for part in typing.get_args(hint) for kind in _kinds(part)]
    kind = typing.get_origin(hint) or hint
    return [kind] if isinstance(kind, type) else [object]


def _fits(value: Any, kinds: List[type]) -> bool:
    if object in kinds:
        return True
    if isinstance(value, bool):
        return bool in kinds
    return isinstance(value, tuple(kinds)) or (isinstance(value, int) and float in kinds)


def _read(name: str, text: str) -> str:
    if text.startswith("@@"):
        return text[1:]
    if not text.startswith("@"):
        return text
    if text == "@-":
        return sys.stdin.read()
    path = Path(text[1:])
    if not path.is_file():
        raise ValueError(f"{name}: no file {path}. A value that begins with @ itself is written @@")
    return path.read_text(encoding="utf-8-sig")


def _value(name: str, text: str, kinds: List[type]) -> Any:
    text = _read(name, text)
    if str in kinds and not {dict, list, object} & set(kinds):
        return text
    try:
        value = json.loads(text)
    except ValueError:
        if str in kinds or object in kinds:
            return text
        raise ValueError(f"{name} takes {_wanted(kinds)}, written as JSON. {_quotes(text)}") from None
    return text if str in kinds and not isinstance(value, (dict, list)) else value


def _quotes(text: str) -> str:
    """The shell of Windows eats the double quotes of an argument; say how to get around it."""
    return ("Quotes may have been lost in the shell: put the JSON in a file and pass name=@file."
            if text[:1] in "{[" and '"' not in text else "")


def _wanted(kinds: List[type]) -> str:
    return " or ".join(_JSON.get(kind, "text") for kind in kinds if kind is not type(None))


def _parameters(fn: Callable[..., Any]) -> Dict[str, inspect.Parameter]:
    return dict(inspect.signature(fn).parameters)


def arguments(name: str, fn: Callable[..., Any], words: List[str], whole: Optional[str] = None) -> Dict[str, Any]:
    known, hints = _parameters(fn), typing.get_type_hints(fn)
    given: Dict[str, Any] = {}
    if whole is not None:
        try:
            given = json.loads(_read("--json", "@-" if whole == "-" else whole))
        except json.JSONDecodeError as exc:
            raise ValueError(f"--json is not JSON: {exc}. {_quotes(whole)}") from None
        if not isinstance(given, dict):
            raise ValueError("--json takes an object: {\"name\": value}")
    for word in words:
        key, sign, text = word.partition("=")
        if not sign:
            raise ValueError(f"«{word}»: write name=value. {name} takes: {', '.join(known) or 'nothing'}")
        given[key] = _value(key, text, _kinds(hints[key])) if key in known else text
    for key, value in given.items():
        if key not in known:
            raise ValueError(f"{name} has no «{key}». It takes: {', '.join(known) or 'nothing'}")
        if not _fits(value, _kinds(hints[key])):
            raise ValueError(f"{name}: {key} takes {_wanted(_kinds(hints[key]))}")
    missing = [key for key, param in known.items() if param.default is param.empty and key not in given]
    if missing:
        raise ValueError(f"{name} also needs: {', '.join(missing)}")
    return given


# ---- What there is -----------------------------------------------------------------------------------------

def _doc(fn: Callable[..., Any]) -> str:
    return inspect.cleandoc(fn.__doc__ or "")


def listing(found: Dict[str, Callable[..., Any]]) -> str:
    from .toolbelt import shortened
    return "\n".join([f"{name} — {shortened(re.split(r'(?<=[.:;]) ', ' '.join(_doc(fn).split()), maxsplit=1)[0], LINE)}"
                      for name, fn in found.items()] + ["", HOW])


def described(name: str, fn: Callable[..., Any]) -> str:
    rows = [f"  {key}: {param.annotation if isinstance(param.annotation, str) else getattr(param.annotation, '__name__', param.annotation)}"
            + (" — required" if param.default is param.empty else f" = {json.dumps(param.default, ensure_ascii=False)}")
            for key, param in _parameters(fn).items()]
    return "\n".join([name, _doc(fn), "", "Parameters:" if rows else "No parameters.", *rows])


def _picked(found: Dict[str, Callable[..., Any]], name: str) -> Callable[..., Any]:
    if name not in found:
        near = difflib.get_close_matches(name, found, 3)
        raise ValueError(f"No action «{name}» for this agent here." + (f" Close ones: {', '.join(near)}." if near else "")
                         + " The list: buildbible call <companion> --agent <name>")
    return found[name]


# ---- Doing it ----------------------------------------------------------------------------------------------

def _done(fn: Callable[..., Any], given: Dict[str, Any]) -> Dict[str, Any]:
    """The answer, or the reason of a refusal. A crash inside goes on up, as with the server."""
    from .mcp_server import _tool_error
    try:
        said = fn(**given)
    except (ValueError, FileNotFoundError, _tool_error()) as exc:
        return {"ok": False, "text": str(exc)}
    return {"ok": True, "text": said if isinstance(said, str) else json.dumps(said, ensure_ascii=False)}


def _wait_for_jobs() -> None:
    """A finished step may start the next one, so look again until nothing is left."""
    while True:
        working = [t for t in threading.enumerate() if t.name.startswith("job-") and not t.name.endswith("-cancel")]
        if not working:
            return
        for thread in working:
            thread.join()


def _through_keeper(companion: Path, agent: str, name: str, given: Dict[str, Any]) -> Dict[str, Any]:
    from .agent_setup import cli_argv
    from .services import HIDDEN_CONSOLE
    place = Path(tempfile.mkdtemp(prefix="bb-call-"))
    answer = place / "answer.json"
    try:
        keeper = subprocess.Popen(
            [*cli_argv(sys.executable), "call", KEEP, str(answer)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={**os.environ, "PYTHONUTF8": "1"}, **({"creationflags": HIDDEN_CONSOLE} if os.name == "nt" else {"start_new_session": True}))
        with contextlib.suppress(OSError):  # it may have ended already: the empty answer below says so
            keeper.stdin.write(json.dumps({"companion": str(companion), "agent": agent, "action": name, "arguments": given}).encode("utf-8"))
            keeper.stdin.close()
        while not answer.is_file():
            if keeper.poll() is not None and not answer.is_file():
                raise RuntimeError(f"{name}: the process that was to do it ended without an answer (code {keeper.returncode})")
            time.sleep(0.05)
        return json.loads(answer.read_text(encoding="utf-8"))
    finally:
        with contextlib.suppress(OSError):
            answer.unlink(missing_ok=True)
            place.rmdir()


def _keep(answer: Path) -> int:
    """The keeper's side: do the action, give the answer to the command that waits, stay with the jobs."""
    asked = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    try:
        said = _done(_picked(actions(Path(asked["companion"]), asked["agent"]), asked["action"]), asked["arguments"])
    except Exception as exc:  # nobody sees this process: the command has to say what happened
        said = {"ok": False, "text": f"{type(exc).__name__}: {exc}"}
    part = answer.with_suffix(".part")
    part.write_text(json.dumps(said, ensure_ascii=False), encoding="utf-8")
    os.replace(part, answer)
    _wait_for_jobs()
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="buildbible call", epilog=HOW, description=(
        "Agent: every action of the MCP server from the command line, with the same rights. Without an action — the list of them."))
    parser.add_argument("words", nargs="*", metavar="companion [action] [name=value …]")
    parser.add_argument("--agent", help="The name the owner knows this agent by")
    parser.add_argument("--json", dest="whole", metavar="OBJECT", help="All values at once as a JSON object; - reads it from stdin, @file from a file")
    parser.add_argument("--how", action="store_true", help="What the action does and takes; changes nothing")
    parser.add_argument(KEEP, help=argparse.SUPPRESS)
    return parser


def main(argv: List[str]) -> int:
    parser = _parser()
    args = parser.parse_intermixed_args(argv)
    if args.keep:
        return _keep(Path(args.keep))
    if not args.words or not args.agent:
        parser.error("name the companion folder and the agent: buildbible call <companion> [<action>] [name=value …] --agent <name>")
    companion, name, words = Path(args.words[0]), (args.words[1:2] or [""])[0], args.words[2:]
    try:
        found = actions(companion, args.agent)
        if not name:
            print(listing(found))
            return 0
        fn = _picked(found, name)
        if args.how:
            print(described(name, fn))
            return 0
        given = arguments(name, fn, words, args.whole)
        said = _through_keeper(companion.resolve(), args.agent, name, given) if name in STARTS_WORK else _done(fn, given)
    except (ValueError, OSError, RuntimeError) as exc:
        said = {"ok": False, "text": str(exc)}
    print(said["text"] if said["ok"] else f"error: {said['text']}", file=sys.stdout if said["ok"] else sys.stderr, flush=True)
    _wait_for_jobs()
    return 0 if said["ok"] else 1
