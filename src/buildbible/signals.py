"""Declarative file signals: syntax and validation, shared by onboarding and tracks.

Neutral module (imports nothing from the product layers). Signal kinds:
``{"file": glob}``, ``{"contains": {"glob", "regex"}}``,
``{"json_key": {"file", "key"}}``, each optionally ``"strong": true`` and
``"label"``: what is looked for, in plain words, for a person reading the result
(several signals may share one label; the label is never matched against files).
Matching lives in ``onboarding.detect``; this module only validates/compiles.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, List


@lru_cache(maxsize=4096)  # the same few hundred patterns are compiled for every project of the list
def _glob_regex(glob: str) -> "re.Pattern[str]":
    if not isinstance(glob, str) or not glob or glob.startswith("/") or ".." in glob.split("/"):
        raise ValueError(f"Bad glob: {glob!r}")
    if "/" not in glob:
        glob = "**/" + glob
    out, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] == "*":
            out.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out) + r"\Z", re.IGNORECASE)


def _compile_signals(signals: List[Dict[str, Any]], where: str) -> List[Dict[str, Any]]:
    if not isinstance(signals, list):
        raise ValueError(f"{where}: signals must be a list")
    compiled = []
    for n, signal in enumerate(signals):
        if not isinstance(signal, dict):
            raise ValueError(f"{where}, signal {n}: must be an object")
        kinds = [k for k in ("file", "contains", "json_key") if k in signal]
        extra = set(signal) - {"file", "contains", "json_key", "strong", "label"}
        if len(kinds) != 1 or extra:
            raise ValueError(f"{where}, signal {n}: exactly one of file, contains, json_key")
        kind = kinds[0]
        try:
            if not isinstance(signal.get("strong", False), bool):
                raise ValueError("strong must be a boolean")
            label = signal.get("label")
            if label is not None and (not isinstance(label, str) or not label.strip() or len(label) > 120):
                raise ValueError("label must be a non-empty string up to 120 characters")
            if kind == "file":
                compiled.append({"kind": kind, "glob": _glob_regex(signal["file"])})
            elif kind == "contains":
                spec = signal["contains"]
                if not isinstance(spec, dict) or set(spec) != {"glob", "regex"}:
                    raise ValueError("contains requires only glob and regex")
                if not isinstance(spec["regex"], str) or not spec["regex"]:
                    raise ValueError("regex must be a non-empty string")
                compiled.append({"kind": kind, "glob": _glob_regex(spec["glob"]),
                                 "regex": re.compile(spec["regex"], re.MULTILINE)})
            else:
                spec = signal["json_key"]
                if not isinstance(spec, dict) or set(spec) != {"file", "key"}:
                    raise ValueError("json_key requires only file and key")
                if not isinstance(spec["key"], str) or not all(p.strip() for p in spec["key"].split(".")):
                    raise ValueError("key must contain non-empty dotted parts")
                compiled.append({"kind": kind, "glob": _glob_regex(spec["file"]), "key": spec["key"].split(".")})
        except (KeyError, TypeError, re.error, ValueError) as exc:
            raise ValueError(f"{where}, signal {n}: {exc}") from exc
        compiled[-1]["strong"] = signal.get("strong", False)
        compiled[-1]["label"] = signal["label"].strip() if signal.get("label") else None
        compiled[-1]["index"] = n
    return compiled


def validate_signals(signals: List[Dict[str, Any]]) -> None:
    """Validate declarative file signals, shared by components and stage hints."""
    _compile_signals(signals, "signals")
