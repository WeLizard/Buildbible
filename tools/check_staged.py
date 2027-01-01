"""Run the tests on exactly what the next commit will contain.

The working copy holds unfinished changes of other agents, so tests there say little about the commit. This writes the
index (what ``git add``, stage_cards.py and stage_hunks.py have put there) into a throwaway folder and runs pytest in
it, in several parts at once and at a low priority, so that the computer stays usable. The folder is removed after.

    python tools/check_staged.py                                  # the whole suite in 4 parts
    python tools/check_staged.py --parts 6
    python tools/check_staged.py tests/test_a.py tests/test_b.py  # only these

Run it with the Python that has the test dependencies. The parts go into the folder TEMP names.
"""
from __future__ import annotations

import argparse
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import List, Optional

LOW = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
TELL = re.compile(r"^(FAILED|ERROR)\b|\b(passed|failed|error|errors|no tests ran)\b.* in ")


def parts_of(files: List[str], count: int) -> List[List[str]]:
    """The files dealt out like cards: slow neighbours of one name do not meet in one part."""
    return [part for part in (files[i::max(1, count)] for i in range(max(1, count))) if part]


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Run the tests on exactly what the next commit will contain.")
    ap.add_argument("tests", nargs="*", help="файлы тестов от корня; без них — весь набор")
    ap.add_argument("--parts", type=int, default=4, help="на сколько частей делить (по умолчанию 4)")
    args = ap.parse_args(argv)
    git = lambda *a: subprocess.run(["git", *a], stdout=subprocess.PIPE, check=True).stdout  # noqa: E731
    os.chdir(git("rev-parse", "--show-toplevel").decode("utf-8").strip())
    tree = git("write-tree").decode().strip()
    with tempfile.TemporaryDirectory(prefix="bb-staged-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp) / "repo"
        with tarfile.open(fileobj=io.BytesIO(git("archive", tree))) as tar:
            tar.extractall(root, filter="data")
        files = args.tests or sorted(p.relative_to(root).as_posix() for p in (root / "tests").glob("test_*.py"))
        missing = [f for f in files if not (root / f.split("::")[0]).is_file()]
        if missing:
            print(f"В том, что войдёт в коммит, нет: {', '.join(missing)}", file=sys.stderr)
            return 2
        # The caller may use an index of his own (GIT_INDEX_FILE): with that variable the tests which run git in
        # their folders would write into it.
        mine = set(git("rev-parse", "--local-env-vars").decode().split())
        env = {**{k: v for k, v in os.environ.items() if k not in mine}, "PYTHONPATH": str(root / "src"), "PYTHONUTF8": "1"}
        for command in (["init", "-q"], ["-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "add", "-A"]):  # some tests ask git what the project holds
            subprocess.run(["git", *command], cwd=root, env=env, check=True)
        runs = []
        for n, part in enumerate(parts_of(files, args.parts)):
            out = open(Path(tmp) / f"{n}.txt", "w+", encoding="utf-8", errors="replace")
            runs.append((out, subprocess.Popen(
                [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--basetemp={Path(tmp) / f'pt{n}'}", *part],
                cwd=root, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=LOW)))
        worst = 0
        for n, (out, run) in enumerate(runs, 1):
            code = run.wait()
            worst = max(worst, code)
            out.seek(0)
            lines = out.read().splitlines()
            out.close()
            print(f"часть {n} из {len(runs)}: {'прошла' if code == 0 else 'НЕ прошла'}")
            told = [l for l in lines if TELL.search(l)]
            print("\n".join("   " + l[:300] for l in (told if code == 0 else lines[-60:] if not told else [l for l in lines if l.startswith("E ")][:30] + told)))
        print(f"дерево {tree}: {'всё прошло' if not worst else 'есть провалы'}")
        return worst


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # an agent reads UTF-8 whatever the code page of the console
    sys.exit(main())
