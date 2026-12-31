"""Executor ``codex-image``: a picture by the image tool of the Codex CLI (V-116, from the game Bible).

Codex works under the owner's ChatGPT subscription: no money per picture, the subscription's limit is spent.
``codex exec --json`` prints JSON lines; the first gives the thread, and the image tool puts its pictures into
``<CODEX_HOME>/generated_images/<thread>/``, from where they are copied into the job. The program runs through
``jobs.run_program``: cancelling the job stops its whole tree. The prompt goes in through stdin: npm installs a
``codex.cmd`` whose cmd.exe would parse quotes and ``&`` of an argument, so the native ``codex.exe`` of the package
is taken when there is one.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ...onboarding import engines, jobs

KIND = "codex-image"
IMAGE = (".png", ".jpg", ".jpeg", ".webp")


def executable() -> Optional[Tuple[List[str], Dict[str, str]]]:
    """The command that starts Codex and what its npm wrapper adds to the environment, or None."""
    found = shutil.which("codex")
    if not found:
        return None
    path = Path(found)
    if path.suffix.lower() in (".cmd", ".bat", ".ps1"):
        package = path.parent / "node_modules" / "@openai" / "codex"
        native = sorted(package.glob("node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe"))
        if native:
            return [str(native[0])], {"CODEX_MANAGED_PACKAGE_ROOT": str(package), "CODEX_MANAGED_BY_NPM": "1"}
    return [found], {}


def home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))


def orientation(width: int, height: int) -> str:
    if abs(width - height) <= 0.08 * max(width, height):
        return "square"
    return "landscape" if width > height else "portrait"


def brief(prompt: str, width: int, height: int, reference: bool, view: str, unwanted: str) -> str:
    """What Codex is asked: one picture and nothing else, no commands, no files."""
    return ("Use your image generation tool to generate exactly one image and nothing else. "
            "Do not run shell commands and do not write or edit files. "
            f"Format: {orientation(width, height)}, about {width}x{height} pixels. "
            + ("The attached reference image defines only the identity and look of the character; the pose, camera "
               "angle and view must follow the description below exactly, even if the reference shows another view. "
               if reference else "")
            + (f"View: {view}. " if view else "") + (f"Avoid: {unwanted}. " if unwanted else "")
            + "Image description:\n" + prompt)


def problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
    common = engines.check_settings(engine, settings)
    if common:
        return common
    if executable() is None:
        return "Codex CLI не найден в PATH: установите codex и войдите через ChatGPT (codex login)"
    return None


def run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
        out: Path) -> Dict[str, Path]:
    from ..comfy_workflow.executor import parse_size

    found = executable()
    if found is None:
        raise ValueError(problem(engine, settings) or "Codex CLI не найден")
    command, extra = found
    runtime = engines.merged_settings(engine, settings)
    width, height = parse_size(params.get("size") or runtime.get("size"), "1024x1024", 1)
    view, unwanted = engines.view_words(engine, params)
    reference = inputs.get("image")
    text = brief(str(params.get("prompt") or "").strip(), width, height, reference is not None, view, unwanted)
    argv: List[str] = [*command, "exec", "--skip-git-repo-check", "-s", "read-only", "--json"]
    if reference is not None:
        argv += ["-i", str(reference)]
    argv.append("-")  # the prompt comes from stdin: the arguments hold only our flags and the copy of the reference
    env = dict(os.environ, **extra)
    temp = str(runtime.get("temp_dir") or "")
    if temp and os.path.isdir(temp):
        env["TEMP"] = env["TMP"] = temp
    seen: Dict[str, Any] = {"thread": None, "message": "", "error": "", "completed": False}

    def talk(stdin, stdout) -> None:
        stdin.write(text.encode("utf-8"))
        stdin.close()
        for raw in iter(stdout.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "thread.started":
                seen["thread"] = event.get("thread_id")
                jobs.report_progress(0.2, "Codex рисует картинку")
            elif kind == "turn.completed":
                seen["completed"] = True
            elif kind in ("error", "turn.failed"):
                err = event.get("error")
                seen["error"] = str((err.get("message") if isinstance(err, dict) else err) or event.get("message") or "")[:300]
            elif kind == "item.completed":
                item = event.get("item") or {}
                if item.get("type") == "agent_message":
                    seen["message"] = str(item.get("text") or "")[:400]

    jobs.report_progress(0.05, "Запускаю Codex")
    result = jobs.run_program(argv, cwd=out, env=env, timeout=float(engine.body.get("timeout", 600)), interact=talk)
    pictures: List[Path] = []
    if seen["thread"]:
        folder = home() / "generated_images" / str(seen["thread"])
        if folder.is_dir():
            pictures = sorted((p for p in folder.iterdir() if p.suffix.lower() in IMAGE),
                              key=lambda p: (p.stat().st_mtime, p.name))
    if not pictures:
        reason = seen["message"] or seen["error"] or result.errors[-300:] or "Codex не вернул картинку"
        if not seen["completed"] and result.code != 0:
            reason = f"Codex оборвался (код {result.code}). " + reason
        raise ValueError(reason)
    target = out / f"picture{pictures[-1].suffix.lower()}"
    shutil.copy2(pictures[-1], target)
    (out / "request.json").write_text(json.dumps({"engine": engine.id, "brief": text, "thread": seen["thread"],
                                                  "reference": reference.name if reference is not None else None},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    jobs.report_progress(1.0, f"Готово: Codex, {orientation(width, height)}")
    return {"picture": target}


EXECUTOR = engines.Executor(KIND, run, problem, elsewhere=lambda engine, settings: True)
