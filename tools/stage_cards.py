"""Stage chosen cards of a queue file (TASKS.md) without the rest of the working copy.

Several agents edit TASKS.md at once, and the file is kept byte-exact (``*.md -text``). An agent
that finished its card must commit that card only, not the neighbours' unfinished lines, and must not
turn every line ending of the file around. This builds the staged file from the committed one: each
named card line is taken from the working copy (replaced in place, or inserted after the nearest
earlier card that is already committed), the committed line endings are kept, and the index entry is
written. The working copy is not touched.

    python tools/stage_cards.py TASKS.md V-82 V-88
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

CARD = re.compile(r"^- \[.\] \*\*(?P<id>[A-Z][A-Z0-9]*-[A-Z0-9-]+)[ .*]")


def card_id(line: str) -> Optional[str]:
    m = CARD.match(line)
    return m.group("id") if m else None


def merge(committed: str, working: str, ids: List[str]) -> str:
    """The committed text with the cards ``ids`` taken from the working text. Raises on an unknown card."""
    eol = "\r\n" if "\r\n" in committed else "\n"
    old = committed.split(eol)
    new = working.replace("\r\n", "\n").split("\n")
    work_cards: Dict[str, int] = {}
    for i, line in enumerate(new):
        cid = card_id(line)
        if cid and cid not in work_cards:
            work_cards[cid] = i
    for cid in ids:
        if cid not in work_cards:
            raise ValueError(f"в рабочей копии нет карточки {cid}")
        line = new[work_cards[cid]]
        at = next((i for i, l in enumerate(old) if card_id(l) == cid), None)
        if at is not None:
            old[at] = line
            continue
        # A new card: after the nearest earlier card of the working copy that is already committed.
        anchor = None
        for j in range(work_cards[cid] - 1, -1, -1):
            prev = card_id(new[j])
            if prev:
                anchor = next((i for i, l in enumerate(old) if card_id(l) == prev), None)
                if anchor is not None:
                    break
        if anchor is None:
            raise ValueError(f"не нашлось, после какой карточки вставить {cid}: добавьте её вручную")
        old.insert(anchor + 1, line)
    return eol.join(old)


def _git(*args: str, data: Optional[bytes] = None, cwd: Path) -> str:
    done = subprocess.run(["git", *args], input=data, capture_output=True, cwd=cwd, check=True)
    return done.stdout.decode("utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Stage chosen cards of a queue file without the rest of the working copy.")
    ap.add_argument("file", help="файл очереди, путь от корня репозитория (обычно TASKS.md)")
    ap.add_argument("cards", nargs="+", help="id карточек, например V-82")
    args = ap.parse_args(argv)
    root = Path(_git("rev-parse", "--show-toplevel", cwd=Path.cwd()).strip())
    rel = Path(args.file).as_posix()
    committed = _git("show", f"HEAD:{rel}", cwd=root)
    working = (root / rel).read_text(encoding="utf-8")
    try:
        text = merge(committed, working, args.cards)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    blob = _git("hash-object", "-w", "--stdin", data=text.encode("utf-8"), cwd=root).strip()
    _git("update-index", "--cacheinfo", f"100644,{blob},{rel}", cwd=root)
    print(_git("diff", "--cached", "--stat", "--", rel, cwd=root).strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
