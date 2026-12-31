"""Proposal to bring a messy work queue into a conventional, readable shape.

BuildBible does not write into the product. ``tidy`` writes a proposal into the
companion: the queue reduced to its preamble and live part, everything else moved
verbatim into an ``archive/`` file next to it, a unified diff and a plan. An agent
applies it through a pull request after the owner agrees.

The split is mechanical and lossless: every original line ends up in one of the
two files. What needs judgement (a status for an item that has none) is marked
``уточнить`` for the agent or the owner instead of being guessed.
"""
from __future__ import annotations

import difflib
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .brief import HISTORY_SECTION, _sections, queue_items, read_inside
from .changes import source_path
from .observe import CHECKBOX, CHECKBOX_STATUS, TABLE_SEP

UNKNOWN_STATUS = "уточнить"
CLOSED = ("done", "cancelled")
ANCHOR_LINK = re.compile(r"\]\(#([^)\s]+)\)")


def _anchor(title: str) -> str:
    """GitHub-style heading anchor."""
    slug = re.sub(r"[^\w\- ]", "", title.strip().lower(), flags=re.UNICODE)
    return slug.replace(" ", "-")


def _add_status_column(table: List[str]) -> List[str]:
    """Insert a status column after the first one; values are left for judgement."""
    out = []
    for n, line in enumerate(table):
        cells = line.strip().strip("|").split("|")
        value = " Статус " if n == 0 else (" --- " if n == 1 else f" {UNKNOWN_STATUS} ")
        out.append("|" + "|".join([cells[0], value] + cells[1:]) + "|")
    return out


def _split_checkboxes(lines: List[str]) -> Tuple[List[str], List[str], int]:
    """Move closed top-level items (with their continuation lines) and history sections out."""
    keep, archive = [], []
    sections = _sections(lines)
    history_ranges = [(s["start"], s["end"]) for s in sections if HISTORY_SECTION.search(s["title"])]
    moving = False
    for i, line in enumerate(lines):
        if any(a <= i < b for a, b in history_ranges):
            archive.append(line)
            moving = False
            continue
        m = CHECKBOX.match(line)
        if m and not line[:1].isspace():
            moving = CHECKBOX_STATUS.get(m.group(1)) in CLOSED or m.group(1) == "-"
        elif moving and line.strip() and not line[:1].isspace():
            moving = False
        (archive if moving else keep).append(line)
    return keep, archive, 0


def _split_table_queue(lines: List[str], live: Tuple[int, int]) -> Tuple[List[str], List[str], int]:
    """Keep the preamble (before the first section after it) and the live section; move the rest."""
    start, end = live
    # Everything up to the end of the live section stays: the preamble describes the file.
    keep, archive, filled = list(lines[:end]), list(lines[end:]), 0
    # Status column for the live table.
    for i in range(start, end - 1):
        if lines[i].strip().startswith("|") and TABLE_SEP.match(lines[i + 1]):
            j = i + 2
            while j < end and lines[j].strip().startswith("|"):
                j += 1
            header = lines[i].lower()
            if not re.search(r"статус|status|состояни", header):
                keep[i:j] = _add_status_column(lines[i:j])
                filled = j - i - 2
            break
    return keep, archive, filled


def propose_tidy(product: Path, queue_rel: str, today: date | None = None) -> Dict[str, Any]:
    text = read_inside(product, queue_rel)
    if text is None:
        return {"queue": queue_rel, "changed": False,
                "reason": "очередь не читается: к ней ведёт ссылка или она вне папки проекта"}
    lines = text.splitlines()
    info = queue_items(product, queue_rel)
    if info["method"] == "checkboxes":
        keep, moved, unknown = _split_checkboxes(lines)
    elif info["current_section"] is not None:
        sections = _sections(lines)
        cur = next(s for s in sections if s["title"] == info["current_section"])
        live_end = cur["start"] + info["current_lines"]
        keep, moved, unknown = _split_table_queue(lines, (cur["start"], live_end))
    else:
        return {"queue": queue_rel, "changed": False, "reason": "живой раздел не найден: нужен разбор агентом"}

    stamp = (today or date.today()).isoformat()
    queue_path = Path(queue_rel)
    archive_rel = (queue_path.parent / "archive" / f"{queue_path.stem}-history-{stamp}.md").as_posix()
    if moved:
        insert_at = next((i + 1 for i, l in enumerate(keep) if l.startswith("# ")), 0)
        keep[insert_at:insert_at] = ["", f"> История и закрытые пункты перенесены в `{archive_rel}` ({stamp})."]
        archive = [f"# История: {queue_path.name}", "",
                   f"Перенесено из `{queue_rel}` {stamp} без изменений. Это история, не очередь.", ""] + moved
    else:
        archive = []

    # Lossless: every original line is in the new queue or the archive.
    source = Counter(lines)
    result = Counter(keep) + Counter(archive)
    lost = [l for l, n in source.items() if result[l] < n and not l.strip().startswith("|")]
    rows_before = sum(1 for l in lines if l.strip().startswith("|"))
    rows_after = sum(1 for l in keep + archive if l.strip().startswith("|"))
    if rows_before != rows_after:
        lost.append(f"<table rows: {rows_before} before, {rows_after} after>")
    kept_titles = {_anchor(m.group(1)) for l in keep for m in [re.match(r"^#{1,6}\s+(.+?)\s*$", l)] if m}
    moved_titles = {_anchor(m.group(1)) for l in moved for m in [re.match(r"^#{1,6}\s+(.+?)\s*$", l)] if m}
    broken = sorted({a for l in keep for a in ANCHOR_LINK.findall(l) if a in moved_titles and a not in kept_titles})
    new_text = "\n".join(keep) + "\n"
    diff = "".join(difflib.unified_diff(text.splitlines(True), new_text.splitlines(True),
                                         f"a/{queue_rel}", f"b/{queue_rel}"))
    if archive:
        diff += "".join(difflib.unified_diff([], [l + "\n" for l in archive], "/dev/null", f"b/{archive_rel}"))
    return {
        "queue": queue_rel, "changed": bool(moved) or unknown > 0, "archive": archive_rel if archive else None,
        "lines_before": len(lines), "lines_after": len(keep), "lines_archived": len(moved),
        "status_to_fill": unknown, "broken_anchors": broken, "lost_lines": lost,
        "files": {queue_rel: new_text, **({archive_rel: "\n".join(archive) + "\n"} if archive else {})},
        "diff": diff,
    }


def render_plan(t: Dict[str, Any]) -> str:
    if not t["changed"]:
        return f"# Приведение очереди `{t['queue']}`\n\nИзменений не предлагается: {t.get('reason', 'очередь уже в порядке')}.\n"
    lines = [f"# Приведение очереди `{t['queue']}`", "",
             "Предложение BuildBible. В продукт ничего не записано: агент применяет `patch.diff` через PR "
             "после согласия владельца.", "",
             f"- Очередь: {t['lines_before']} строк → {t['lines_after']}.",
             f"- В архив `{t['archive']}` переносится {t['lines_archived']} строк без изменений." if t["archive"] else
             "- Архив не нужен.",
             f"- Пропавших строк: {len(t['lost_lines'])} (проверка без потерь)."]
    if t["status_to_fill"]:
        lines.append(f"- Добавлена колонка «Статус»: {t['status_to_fill']} пунктов помечены «{UNKNOWN_STATUS}». "
                     "Статус ставит агент по фактам из истории или владелец; BuildBible его не угадывает.")
    if t["broken_anchors"]:
        lines.append("- Ссылки на разделы, ушедшие в архив, нужно перенаправить: "
                     + ", ".join(f"`#{a}`" for a in t["broken_anchors"]))
    return "\n".join(lines) + "\n"


def write_proposal(companion: Path, product: Path, queue_rel: str) -> Dict[str, Any]:
    t = propose_tidy(product, queue_rel)
    out = companion / "tidy"
    out.mkdir(parents=True, exist_ok=True)
    for rel, content in t.get("files", {}).items():
        target = out / "proposed" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    (out / "patch.diff").write_text(t.get("diff", ""), encoding="utf-8")
    (out / "PLAN.md").write_text(render_plan(t), encoding="utf-8")
    summary = {k: v for k, v in t.items() if k not in ("files", "diff")}
    (out / "tidy.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def tidy_companion(companion: Path) -> Dict[str, Any]:
    companion = Path(companion).resolve()
    mapping = json.loads((companion / "onboarding" / "mapping.json").read_text(encoding="utf-8"))
    if not mapping["queue"]["canonical"]:
        raise ValueError("Каноническая очередь не определена: сначала решение владельца")
    return write_proposal(companion, source_path(companion, mapping["source_id"]), mapping["queue"]["canonical"])
