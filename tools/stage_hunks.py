"""Stage your own hunks of a file that another agent edits at the same moment.

Several agents work in one checkout. ``git add`` of a shared file takes the neighbour's unfinished lines too, and
``git add -p`` asks questions an agent cannot answer. Here a hunk is chosen by the words in it; what is taken and
what is left is printed, so a foreign line is seen before the commit. The working copy is not touched, the committed
line endings are kept. Cards of the queue have their own tool: stage_cards.py.

    python tools/stage_hunks.py src/a.py --with find_prop --with propBox     # only hunks with one of the words
    python tools/stage_hunks.py src/a.py --without spares_gpu                # all hunks but these
    python tools/stage_hunks.py src/a.py --with x --drop "^import foreign"   # …without the added lines that match
    python tools/stage_hunks.py --list mine.txt                              # one line per file, with the same options

A file without options is staged whole.
"""
from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import List, NamedTuple, Optional, Sequence

HEAD = re.compile(r"@@ -(\d+)(?:,(\d+))? ")


class Picked(NamedTuple):
    text: str
    taken: List[str]  # hunks as git prints them, without context
    left: List[str]


def _changed(hunk: str) -> str:
    """The lines a hunk changes, without its header: git writes the name of a function there."""
    return hunk.split("\n", 1)[1] if "\n" in hunk else ""


def pick(committed: str, diff: str, words: Sequence[str] = (), without: Sequence[str] = (), drop: Optional[str] = None) -> Picked:
    """``diff``: ``git diff -U0`` of one file against ``committed``."""
    eol = "\r\n" if "\r\n" in committed else "\n"
    lines = committed.split(eol)
    hunks = re.split(r"(?m)^(?=@@ )", diff.replace("\r\n", "\n"))[1:]

    def mine(hunk: str) -> bool:
        body = _changed(hunk)
        return (not words or any(w in body for w in words)) and not any(w in body for w in without)

    taken = [h for h in hunks if mine(h)]
    for hunk in reversed(taken):  # from the end: the numbers of the earlier lines stay true
        start, count = HEAD.match(hunk).groups()
        at, gone = int(start), 1 if count is None else int(count)
        new = [l[1:] for l in hunk.split("\n")[1:] if l.startswith("+") and not (drop and re.search(drop, l[1:]))]
        at = at - 1 if gone else at  # a pure insertion goes after the line it names
        lines[at:at + gone] = new
    return Picked(eol.join(lines), taken, [h for h in hunks if not mine(h)])


def _git(*args: str, cwd: Path, data: Optional[bytes] = None) -> bytes:
    return subprocess.run(["git", *args], input=data, stdout=subprocess.PIPE, cwd=cwd, check=True).stdout


def _say(title: str, hunks: List[str]) -> None:
    for hunk in hunks:
        print(f"   {title}: " + next((l for l in _changed(hunk).split("\n") if l[1:].strip()), "")[:110])


def stage(root: Path, rel: str, words: Sequence[str], without: Sequence[str], drop: Optional[str]) -> int:
    if not (words or without or drop):
        _git("add", "--", rel, cwd=root)
        print(f"{rel}: целиком")
        return 0
    committed = _git("show", f"HEAD:{rel}", cwd=root).decode("utf-8")
    found = pick(committed, _git("-c", "core.safecrlf=false", "diff", "-U0", "HEAD", "--", rel, cwd=root).decode("utf-8"), words, without, drop)
    print(f"{rel}: взято кусков {len(found.taken)}, оставлено {len(found.left)}")
    _say("беру", found.taken)
    _say("не моё", found.left)
    if not found.taken:
        print(f"{rel}: ни один кусок не подошёл, в индекс ничего не положено", file=sys.stderr)
        return 2
    mode = _git("ls-files", "-s", "--", rel, cwd=root).split()[0].decode()
    blob = _git("hash-object", "-w", "--stdin", "--no-filters", cwd=root, data=found.text.encode("utf-8")).strip().decode()
    _git("update-index", "--cacheinfo", f"{mode},{blob},{rel}", cwd=root)
    return 0


def _parser(whole: bool = True) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Stage your own hunks of files that other agents edit too.")
    ap.add_argument("file", nargs="?" if whole else None, help="файл, путь от корня репозитория")
    ap.add_argument("--with", dest="words", action="append", default=[], help="взять куски, где есть это слово (можно несколько раз)")
    ap.add_argument("--without", action="append", default=[], help="не брать куски, где есть это слово")
    ap.add_argument("--drop", help="не брать добавленные строки, подходящие под это выражение")
    if whole:
        ap.add_argument("--list", help="файл со списком: в каждой строке путь и те же настройки")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    if bool(args.file) == bool(args.list):
        print("Назовите файл или список через --list", file=sys.stderr)
        return 2
    root = Path(_git("rev-parse", "--show-toplevel", cwd=Path.cwd()).decode("utf-8").strip())
    rows = [args]
    if args.list:
        text = Path(args.list).read_text(encoding="utf-8")
        rows = [_parser(whole=False).parse_args(shlex.split(line)) for line in text.splitlines() if line.strip()]
    return max((stage(root, Path(r.file).as_posix(), r.words, r.without, r.drop) for r in rows), default=0)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # an agent reads UTF-8 whatever the code page of the console
    sys.exit(main())
