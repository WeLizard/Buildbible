"""P.1: what a project carries — components found by signals in its files.

The conductor's eyes. Detectors are data (``catalog/detectors.json`` in the
BuildBible repository, plus optional extra files); this module only matches
them, so it names no program, engine or format. A component is reported with
the files that prove it; nothing is guessed from a folder name alone and
nothing here chooses a route — ``suggests_tracks`` is a hint for the owner.

Signal kinds:

* ``{"file": "<glob>"}`` — a file path matches the glob;
* ``{"contains": {"glob": "<glob>", "regex": "<regex>"}}`` — a text file under
  the size limit of ``observe`` matches the glob and contains the regex;
* ``{"json_key": {"file": "<glob>", "key": "a.b.c"}}`` — a JSON file matches
  the glob and has the dotted key.

Any signal may carry ``"strong": true``. Globs: ``*`` stays inside one folder,
``**/`` crosses folders, a glob without ``/`` matches a file name at any depth.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..signals import _compile_signals, _glob_regex, validate_signals  # noqa: F401 (re-export)
from .observe import Walk, _archived, _inside_scan_root, _nested_of, _nested_projects, _read_text, _rel

BUILTIN = Path(__file__).resolve().parents[3] / "catalog" / "detectors.json"
DETECTOR_ID = re.compile(r"^[a-z0-9]+(\.[a-z0-9-]+)+$")
MAX_EVIDENCE = 5
MAX_CONTENT_FILES = 2000  # per signal: reading every text file of a huge repo is not worth it


def _compile(detector: Dict[str, Any], where: str) -> Dict[str, Any]:
    ident = detector.get("id")
    if not isinstance(ident, str) or not DETECTOR_ID.match(ident):
        raise ValueError(f"{where}: bad detector id {ident!r} (expected words joined by dots, e.g. 'kind.name')")
    if not isinstance(detector.get("title"), str) or not detector["title"].strip():
        raise ValueError(f"{where}: detector {ident} has no title")
    signals = detector.get("signals")
    if not isinstance(signals, list) or not signals:
        raise ValueError(f"{where}: detector {ident} has no signals")
    for field in ("needs", "suggests_tracks"):
        value = detector.get(field, [])
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            raise ValueError(f"{where}: detector {ident}: {field} must be a list of words")
    compiled = _compile_signals(signals, f"{where}: detector {ident}")
    return {"id": ident, "title": detector["title"].strip(), "signals": compiled,
            "needs": list(detector.get("needs", [])), "suggests_tracks": list(detector.get("suggests_tracks", [])),
            "checks": _compile_checks(detector.get("checks", []), len(compiled), f"{where}: detector {ident}")}


def _compile_checks(rows: Any, signals: int, where: str) -> List[Dict[str, Any]]:
    """Check commands a component suggests; data only. The owner still approves each one.

    ``argv`` is a program and its arguments, never a shell line; ``{folder}`` is the folder of a
    file found by signal ``on_signal``, written as ``./folder`` so it can never read as an option.
    """
    if not isinstance(rows, list):
        raise ValueError(f"{where}: checks must be a list")
    out = []
    for n, row in enumerate(rows):
        argv = row.get("argv") if isinstance(row, dict) else None
        if (not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a.strip() for a in argv)
                or not isinstance(row.get("title"), str) or not row["title"].strip()):
            raise ValueError(f"{where}: check {n} needs a title and argv, a list of words")
        on = row.get("on_signal", 0)
        if not isinstance(on, int) or not 0 <= on < signals:
            raise ValueError(f"{where}: check {n}: on_signal is not one of the detector's signals")
        out.append({"title": row["title"].strip(), "argv": list(argv), "on_signal": on})
    return out


def _folder_arg(path: str) -> str:
    folder = Path(path).parent.as_posix()
    return "." if folder in ("", ".") else "./" + folder


def catalog_digest() -> str:
    """A fingerprint of the built-in detector data: found components older than it are looked at again."""
    try:
        return hashlib.sha256(BUILTIN.read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def load_detectors(extra: Iterable[Path] = ()) -> List[Dict[str, Any]]:
    """The built-in detectors and any extra files; a repeated id is an error, not an override."""
    detectors: Dict[str, Dict[str, Any]] = {}
    for path in [BUILTIN, *map(Path, extra)]:
        if not path.is_file():
            if path == BUILTIN:
                continue
            raise ValueError(f"Detector file not found: {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"{path}: not valid JSON ({exc})") from exc
        rows = data.get("detectors") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ValueError(f"{path}: expected an object with a 'detectors' list")
        for n, row in enumerate(rows):
            detector = _compile(row if isinstance(row, dict) else {}, f"{path.name}[{n}]")
            if detector["id"] in detectors:
                raise ValueError(f"{path.name}: detector id {detector['id']} is repeated")
            detectors[detector["id"]] = detector
    return list(detectors.values())


def _json_has(text: Optional[str], key: List[str]) -> bool:
    if text is None:
        return False
    try:
        node: Any = json.loads(text)
    except ValueError:
        return False
    for part in key:
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def _signal_reader(walk: Walk, own_only: bool = False):
    """``own_only``: leave out archived copies and nested projects — what they carry is not this project's."""
    root = walk.root.resolve()
    rels = [(_rel(root, f), f) for f in walk.files if _inside_scan_root(root, f) and f.is_file()]
    if own_only:
        nested = [n["path"] for n in _nested_projects(walk)]
        rels = [(rel, f) for rel, f in rels if not _archived(rel) and not _nested_of(rel, nested)]
    texts: Dict[Path, Optional[str]] = {}  # several signals read the same files: read each once

    def text_of(path: Path) -> Optional[str]:
        if path not in texts:
            texts[path] = _read_text(path)
        return texts[path]

    def matches(compiled):
        for signal in compiled:
            matched = [(rel, path) for rel, path in rels if signal["glob"].match(rel)]
            if signal["kind"] == "contains":
                hits = []
                for rel, path in matched[:MAX_CONTENT_FILES]:
                    text = text_of(path)
                    found_at = signal["regex"].search(text) if text is not None else None
                    if found_at:
                        hits.append((rel, text.count("\n", 0, found_at.start()) + 1))
                matched_rows = [{"path": rel, "line": line} for rel, line in hits]
            elif signal["kind"] == "json_key":
                matched_rows = [{"path": rel} for rel, path in matched[:MAX_CONTENT_FILES] if _json_has(text_of(path), signal["key"])]
            else:
                matched_rows = [{"path": rel} for rel, _ in matched]
            yield signal, matched_rows
    return matches


def match_signals(walk: Walk, signals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Read-only observations, capped per signal; no stage verdict or acceptance.

    Each row keeps its signal index, including when two signals match one file.
    A caller can show the exact reason and does not lose later signals when an
    earlier one matches many files. The same matcher is used by P.1 detectors.
    """
    matches = _signal_reader(walk)
    return [{**row, "signal": signal["index"]}
            for signal, rows in matches(_compile_signals(signals, "signals"))
            for row in rows[:MAX_EVIDENCE]]


def detect(walk: Walk, detectors: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Components of the walked project, strong ones first, each with up to five proving files."""
    detectors = load_detectors() if detectors is None else detectors
    matches = _signal_reader(walk, own_only=True)
    found = []
    for detector in detectors:
        evidence: List[Dict[str, Any]] = []
        strong = False
        for signal, matched_rows in matches(detector["signals"]):
            if matched_rows:
                strong = strong or signal["strong"]
                for row in matched_rows:
                    if len(evidence) < MAX_EVIDENCE and all(e["path"] != row["path"] for e in evidence):
                        evidence.append({**row, "signal": signal["index"]})
        if evidence:
            checks = []
            for check in detector.get("checks", []):
                for row in evidence:
                    if row["signal"] == check["on_signal"]:
                        folder = _folder_arg(row["path"])
                        argv = [folder if a == "{folder}" else a for a in check["argv"]]
                        if all(argv != c["argv"] for c in checks):
                            checks.append({"title": check["title"], "argv": argv, "file": row["path"]})
            found.append({"id": detector["id"], "title": detector["title"], "strong": strong,
                          "evidence": evidence, "needs": detector["needs"],
                          "suggests_tracks": detector["suggests_tracks"],
                          **({"checks": checks} if checks else {})})
    return sorted(found, key=lambda c: (not c["strong"], c["id"]))

