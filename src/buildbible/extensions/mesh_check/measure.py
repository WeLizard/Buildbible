"""«Замер моделей»: Blender opens the project's models one by one and counts them (``measure_blender.py``).

The models are read in place and never saved. Measurements go to the companion (``mesh-check/measures.json``), keyed
by the model's path with its size and change time (and those of a glTF's own geometry files), so a changed file shows
as not measured. Blender runs on batches of ``BATCH`` files with a time limit per batch: if it falls or hangs on a
file, that file is marked failed and Blender starts again from the next one. What was measured is kept even when the
job is stopped or fails.
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from ...onboarding import jobs
from . import models

HERE = Path(__file__).resolve().parent
MAX_FILES = models.MAX_MODELS
LINE = re.compile(r"^MEASURE (\d+)/(\d+) ")
BATCH = 10               # files per Blender start: a hung file holds the job at most one batch's limit
SECONDS_PER_FILE = 60
SECONDS_TO_START = 60


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def wanted(product: Path, companion: Path, paths: str, only_new: bool) -> List[str]:
    """The models to measure: those named (one path per line), else every model the page lists. ``only_new`` leaves
    out the models measured since they last changed; a model that did not open is tried again."""
    every = models.model_paths(product, companion)
    if paths.strip():
        named = [p.strip() for p in re.split(r"[\r\n]+", paths) if p.strip()]
        known = set(every)
        strange = [p for p in named if p not in known]
        if strange:
            raise ValueError("Это не модели из папок проверки: " + ", ".join(strange[:5]))
        chosen = list(dict.fromkeys(named))
    else:
        chosen = every
    if only_new:
        measures = models.load_measures(companion)
        base = product.resolve()
        kept = []
        for p in chosen:
            done = models.fresh(measures.get(p), models.signature(base / p))
            if not (done and done.get("state") == "measured"):
                kept.append(p)
        chosen = kept
    return chosen[:MAX_FILES]


def _collect(lines: Path, known: Dict[str, Any], results: Dict[str, Dict[str, Any]]) -> List[str]:
    """Rows Blender has written so far, added to ``results``; the paths of those new."""
    got: List[str] = []
    if lines.is_file():
        for raw in lines.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("path") in known and row["path"] not in results:
                got.append(row["path"])
                results[row["path"]] = row
    return got


def _save(companion: Path, signatures: Dict[str, Dict[str, Any]], results: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    found = {name: {**{k: v for k, v in row.items() if k != "path"}, **signatures[name], "at": _now()}
             for name, row in results.items() if name in signatures}
    if found:
        models.save_measures(companion, found)
    return found


def _one_batch(batch: List[str], base: Path, work: Path, blender: str, run_program: Callable[..., Any],
               known: Dict[str, Any], results: Dict[str, Dict[str, Any]], done_before: int, total: int) -> None:
    """Measure ``batch`` until every file has a row: a file Blender fell or hung on is marked failed."""
    left = list(batch)
    while left:
        lines = work / "results.jsonl"
        lines.unlink(missing_ok=True)
        request = {"root": str(base), "files": left, "results": str(lines)}
        (work / "request.json").write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
        start = done_before + len(batch) - len(left)

        def progress(line: str, start: int = start) -> None:
            match = LINE.match(line)
            if match:
                i = start + int(match.group(1))
                jobs.report_progress(i / (total + 1), f"Замер {i} из {total}: {line.split(' ', 2)[2]}")

        limit = SECONDS_TO_START + SECONDS_PER_FILE * len(left)
        try:
            result = run_program([blender, "-b", "--factory-startup", "--python-exit-code", "1", "--python",
                                  str(HERE / "measure_blender.py"), "--", "--request", str(work / "request.json")],
                                 cwd=work, timeout=limit, on_line=progress)
            why = None
        except TimeoutError:
            result, why = None, f"Blender не ответил за {limit} с — файл пропущен"
        finally:
            _collect(lines, known, results)  # a stop of the job keeps what was written
        left = [name for name in left if name not in results]
        if not left:
            return
        if result is not None and result.code == 0:
            # Blender went through the list and ended normally, but some rows are missing: do not go round again.
            for name in left:
                results[name] = {"path": name, "state": "failed", "reason": "Blender не записал замер этого файла"}
            return
        if why is None:
            tail = (result.errors or result.output or "").strip().splitlines() if result is not None else []
            why = "Blender закрылся на этом файле" + (f": {tail[-1][:300]}" if tail else "")
        results[left[0]] = {"path": left[0], "state": "failed", "reason": why}
        left = left[1:]


def run(product: Path, companion: Path, files: List[str], blender: str, out: Path,
        run_program: Optional[Callable[..., Any]] = None) -> Dict[str, Path]:
    run_program = run_program or jobs.run_program
    base = product.resolve()
    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    results: Dict[str, Dict[str, Any]] = {}
    signatures: Dict[str, Dict[str, Any]] = {}
    present: List[str] = []
    for name in files:
        try:
            signatures[name] = models.signature(base / name)
            present.append(name)
        except OSError:
            results[name] = {"path": name, "state": "failed", "reason": "файла больше нет"}
    try:
        for i in range(0, len(present), BATCH):
            _one_batch(present[i:i + BATCH], base, work, blender, run_program, signatures, results, i, len(present))
    finally:
        found = _save(companion, signatures, results)  # kept also when the job is stopped or fails on the way
        shutil.rmtree(work, ignore_errors=True)
    failed = sorted(n for n, r in results.items() if r.get("state") != "measured")
    report = {"schema": "bb.mesh-check-measure/1", "at": _now(), "files": len(files),
              "measured": len(results) - len(failed), "failed": failed, "entries": found}
    (out / "measures.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    jobs.report_progress(1.0, f"Готово: замерено {report['measured']} из {len(files)}"
                              + (f", не открылись: {len(failed)}" if failed else ""))
    return {"report": out / "measures.json"}
