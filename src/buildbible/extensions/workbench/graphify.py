"""A local Graphify index of exact files chosen by the owner.

The runtime registry names the executable, its pinned version and an owner config.
Only staged code reaches Graphify. Text evidence for cross-source links is checked
separately and stays out of AST extraction.
"""
from __future__ import annotations

import hashlib
import json
import ntpath
import os
import re
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from ...onboarding import jobs, services
from ...onboarding.machine_lock import MachineLock
from ...storage.safe_io import is_inside

def _reserved_windows_name(name: str) -> bool:
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(name)
    return PureWindowsPath(name).is_reserved()


OPERATION = "graphify-query"
CODE = {".py", ".cs", ".js"}
EVIDENCE = {".json", ".meta", ".controller", ".md", ".txt", ".yaml", ".yml"}
CACHE_SCHEMA = 2
MAX_FILE = 4 * 1024 * 1024
MAX_FILES = 256
MAX_REPORT = 64 * 1024


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class QueryParams(_Strict):
    query: str = Field(min_length=1, max_length=1000, title="Вопрос о связях в коде")
    seed: str | None = Field(None, min_length=1, max_length=300, title="Точное имя символа или путь")


class _Source(_Strict):
    root: str
    files: list[str] = Field(min_length=1, max_length=MAX_FILES)


class _Anchor(_Strict):
    source: str
    path: str
    contains: str = Field(min_length=1, max_length=500, pattern=r"^[^\r\n]+$")
    after: str | None = Field(None, min_length=1, max_length=500, pattern=r"^[^\r\n]+$")
    within_lines: int = Field(24, ge=1, le=50)


class _Link(_Strict):
    label: str = Field(min_length=1, max_length=500)
    seed: str | None = Field(None, min_length=1, max_length=300)
    terms: list[str] = Field(min_length=1, max_length=30)
    evidence: list[_Anchor] = Field(min_length=1, max_length=12)


class _Config(_Strict):
    product: str
    sources: dict[str, _Source] = Field(min_length=1, max_length=16)
    links: list[_Link] = Field(default_factory=list, max_length=100)


class _Profiles(_Strict):
    profiles: list[_Config] = Field(min_length=1)


@dataclass(frozen=True)
class _ProjectSources:
    roots: dict[str, Path]
    allowed: dict[tuple[str, str], Path]
    links: list[_Link]


def _absolute(value: object, label: str, kind: Literal["file", "folder"]) -> Path:
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError(f"Graphify: нужен абсолютный путь ({label})")
    path = Path(value).resolve()
    if not (path.is_file() if kind == "file" else path.is_dir()):
        raise ValueError(f"Graphify: путь не найден ({label}): {path}")
    return path


def _allowed_path(root: Path, rel: str) -> Path:
    parts = rel.split("/")
    if (not all(part and part not in {".", ".."} and part == part.rstrip(" .")
                and not part.startswith(".") and not _reserved_windows_name(part) for part in parts)
            or any(char in rel for char in '\\:<>|?*"\0')
            or Path(rel).suffix.lower() not in CODE | EVIDENCE):
        raise ValueError(f"Graphify: недопустимый путь в списке исходников: {rel!r}")
    path = (root / rel).resolve()
    if path != root / rel or not is_inside(path, root):
        raise ValueError(f"Graphify: ссылка в списке исходников: {rel!r}")
    return path


def _project_sources(config: _Config) -> _ProjectSources:
    roots, allowed = {}, {}
    for name, source in sorted(config.sources.items()):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", name) or _reserved_windows_name(name):
            raise ValueError(f"Graphify: недопустимое имя источника: {name!r}")
        root = _absolute(source.root, f"sources.{name}.root", "folder")
        roots[name] = root
        for rel in sorted(source.files):
            allowed[name, rel] = _allowed_path(root, rel)
    if len({f"{name}/{rel}".casefold() for name, rel in allowed}) != len(allowed):
        raise ValueError("Graphify: пути в списке исходников различаются только регистром")
    if len(allowed) > MAX_FILES or not any(path.suffix.lower() in CODE for path in allowed.values()):
        raise ValueError(f"Graphify: нужен код и не более {MAX_FILES} файлов")
    for link in config.links:
        if not all(term.strip() for term in link.terms):
            raise ValueError("Graphify: пустой поисковый термин связи")
        for anchor in link.evidence:
            if (anchor.source, anchor.path) not in allowed:
                raise ValueError(f"Graphify: недопустимая ссылка на доказательство: {anchor.source}/{anchor.path}")
    return _ProjectSources(roots, allowed, config.links)


def _load_config(path: Path) -> dict[Path, _ProjectSources]:
    config = TypeAdapter(_Config | _Profiles).validate_json(path.read_bytes())
    entries = config.profiles if isinstance(config, _Profiles) else [config]
    profiles = {}
    for entry in entries:
        product = _absolute(entry.product, "product", "folder")
        if product in profiles:
            raise ValueError(f"Graphify: настройки проекта повторяются: {product}")
        profiles[product] = _project_sources(entry)
    return profiles


def _read_sources(roots: dict[str, Path], allowed: dict[tuple[str, str], Path]) -> dict[tuple[str, str], bytes]:
    files = {}
    for (name, rel), path in allowed.items():
        jobs.check_cancelled()
        if _allowed_path(roots[name], rel) != path or not path.is_file():
            raise ValueError(f"Graphify: разрешённый файл отсутствует: {name}/{rel}")
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ValueError(f"Graphify: файл больше {MAX_FILE // (1024 * 1024)} МБ: {name}/{rel}")
        files[name, rel] = data
    return files


def _evidence(links: list[_Link], files: dict[tuple[str, str], bytes],
              params: QueryParams) -> tuple[list[dict], list[dict], str | None]:
    query = f"{params.query} {params.seed or ''}".casefold()
    verified, incomplete, seeds = [], [], set()
    for link in links:
        if not any(term.strip().casefold() in query for term in link.terms):
            continue
        found, missing = [], []
        for anchor in link.evidence:
            key = anchor.source, anchor.path
            lines = files[key].decode("utf-8-sig", errors="replace").splitlines()
            matches = []
            for i, line in enumerate(lines):
                if anchor.contains not in line:
                    continue
                record = {"line": i + 1, "text": line.strip()[:600]}
                if anchor.after:
                    first = max(0, i - anchor.within_lines)
                    context = [j for j in range(first, i) if anchor.after in lines[j]]
                    if len(context) != 1:
                        continue
                    j = context[0]
                    record["context"] = {"line": j + 1, "text": lines[j].strip()[:600]}
                matches.append(record)
            ref = {"source": anchor.source, "path": anchor.path}
            if len(matches) == 1:
                found.append({**ref, **matches[0]})
            else:
                missing.append({**ref, "matches": len(matches)})
        if missing:
            incomplete.append({"label": link.label, "unverified": missing})
        else:
            verified.append({"label": link.label, "evidence": found})
            if link.seed:
                seeds.add(link.seed)
    return verified, incomplete, next(iter(seeds)) if len(seeds) == 1 else None


def _environment(cache: Path) -> dict[str, str]:
    inherited = {"SYSTEMROOT", "WINDIR", "PATH", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR"}
    return {**{key: val for key, val in os.environ.items() if key.upper() in inherited},
            "HOME": str(cache), "USERPROFILE": str(cache), "XDG_CONFIG_HOME": str(cache),
            "PYTHONUTF8": "1", "GRAPHIFY_NO_AUTO_REFRESH": "1", "GRAPHIFY_QUERY_LOG_DISABLE": "1"}


def _run(executable: Path, args: list[str], cwd: Path, env: dict[str, str], *,
         timeout: int, allowed_codes: tuple[int, ...] = (0,)) -> jobs.ProgramResult:
    result = jobs.run_program([str(executable), *args], cwd=cwd, env=env, timeout=timeout)
    if result.code not in allowed_codes:
        detail = (result.errors.strip() or result.output.strip())[-600:]
        raise ValueError(f"Graphify {args[0]} завершился с кодом {result.code}: {detail}")
    return result


def _indexed_files(graph: dict, code: dict[str, bytes], corpus: Path | None = None) -> list[str]:
    indexed = set()
    for node in graph["nodes"]:
        source = node.get("source_file")
        if not isinstance(source, str):
            continue
        path = Path(source)
        if corpus is not None and path.is_absolute() and path.is_relative_to(corpus):
            path = path.relative_to(corpus)
        normalized = path.as_posix()
        if normalized in code:
            indexed.add(normalized)
            node["source_file"] = normalized
    return sorted(indexed)


def _index(code: dict[str, bytes], cache: Path, executable: Path, version: str,
           env: dict[str, str]) -> tuple[Path, str, bool, list[str]]:
    digest = json.dumps([CACHE_SCHEMA, str(executable), version,
                         [[name, hashlib.sha256(data).hexdigest()] for name, data in code.items()]])
    fingerprint = hashlib.sha256(digest.encode()).hexdigest()
    graph = cache / "graphify-out" / "graph.json"
    if graph.is_file():
        try:
            data = json.loads(graph.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("buildbible_fingerprint") == fingerprint and data.get("nodes"):
                return graph, fingerprint, False, _indexed_files(data, code)
        except (OSError, ValueError):
            pass

    jobs.report_progress(0.25, "Graphify строит индекс разрешённого кода")
    with TemporaryDirectory(prefix="extract-", dir=cache) as temporary:
        workspace = Path(temporary)
        corpus = workspace / "code"
        for name, raw in code.items():
            dest = corpus / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
        _run(executable, ["extract", str(corpus), "--code-only", "--no-cluster", "--no-gitignore",
                          "--no-dedup", "--out", str(workspace)], corpus, env, timeout=180)
        staged_graph = workspace / "graphify-out" / "graph.json"
        if not staged_graph.is_file():
            raise ValueError("Graphify не записал индекс разрешённых файлов")
        data = json.loads(staged_graph.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not data.get("nodes"):
            raise ValueError("Graphify построил пустой индекс разрешённых файлов")
        indexed = _indexed_files(data, code, corpus)
        data["buildbible_fingerprint"] = fingerprint
        staged_graph.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        graph.parent.mkdir(exist_ok=True)
        jobs.check_cancelled()
        os.replace(staged_graph, graph)
    return graph, fingerprint, True, indexed


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _bounded_entries(entries: list, budget: int) -> list:
    packed = []
    for entry in entries:
        size = len(_json_bytes(entry)) + 1
        if size <= budget:
            packed.append(entry)
            budget -= size
    return packed


def _report_bytes(report: dict) -> bytes:
    raw = _json_bytes(report)
    if len(raw) + 1 <= MAX_REPORT:
        return raw + b"\n"

    # Preserve whole evidence groups and enough space for the query and graph result.
    omitted = {}
    for parent, key, budget in [
        (report, "sources", 6 * 1024),
        (report, "links", 20 * 1024),
        (report, "unverified_links", 5 * 1024),
        (report["index"], "files", 4 * 1024),
        (report["index"], "missing_files", 2 * 1024),
    ]:
        entries = parent[key]
        mapping = isinstance(entries, dict)
        packed = _bounded_entries(list(entries.items()) if mapping else entries, budget)
        parent[key] = dict(packed) if mapping else packed
        if len(packed) < len(entries):
            omitted[key] = len(entries) - len(packed)
    graph = report["graphify"]
    original = text = graph["text"]
    while len(_json_bytes(text)) > 12 * 1024:
        text = text[:len(text) // 2]
    if text != original:
        graph["text"] = text.rsplit("\n", 1)[0] if "\n" in text else text
        graph["text_truncated"] = True
    report["omitted"] = omitted
    return _json_bytes(report) + b"\n"


def _query(_inputs: dict[str, Path], params: QueryParams, out: Path, *, state: Path,
           profiles: dict[Path, _ProjectSources], executable: Path, version: str) -> dict[str, Path]:
    job_product = jobs.product_of(out.parents[2])
    product = job_product.resolve() if job_product is not None else None
    if product is None or product not in profiles:
        raise ValueError("Graphify: требуется регистрация проекта, указанного в конфиге")
    profile = profiles[product]
    key = hashlib.sha256(os.path.normcase(str(product)).encode("utf-8")).hexdigest()[:24]
    cache = (state / "cache" / "graphify" / key).resolve()
    protected = set(profiles)
    for project_sources in profiles.values():
        protected.update(project_sources.roots.values())
    if any(is_inside(folder, root) for root in protected
           for folder in [cache, (cache / "graphify-out").resolve(), out.resolve(), (state / "locks").resolve()]):
        raise ValueError("Graphify: служебные файлы должны находиться вне исходников проекта")

    cache.mkdir(parents=True, exist_ok=True)
    env = _environment(cache)
    lock = MachineLock(f"graphify-{key}", jobs.current_job() or OPERATION, state)

    def cancelled() -> bool:
        jobs.check_cancelled()
        return False

    jobs.report_progress(0.05, "Проверяю разрешённые файлы и готовность Graphify")
    lock.acquire(cancelled=cancelled, timeout=240)
    try:
        files = _read_sources(profile.roots, profile.allowed)
        code = {f"{name}/{rel}": data for (name, rel), data in files.items() if Path(rel).suffix.lower() in CODE}
        installed = _run(executable, ["--version"], cache, env, timeout=20).output.strip()
        if installed != f"graphify {version}":
            raise ValueError(f"Graphify: ожидалась версия {version}, программа сообщила {installed[:100]!r}")
        verified, incomplete, linked_seed = _evidence(profile.links, files, params)
        seed = params.seed or linked_seed
        graph, fingerprint, rebuilt, indexed = _index(code, cache, executable, version, env)
        jobs.report_progress(0.8, "Ищу связи в графе")
        args = ["query", params.query, "--graph", str(graph), "--budget", "1600"]
        if seed:
            args += ["--seed", seed]
        result = _run(executable, args, cache, env, timeout=30, allowed_codes=(0, 3, 4))
    finally:
        lock.release()
    report = out / "report.json"
    report.write_bytes(_report_bytes({
        "query": params.query,
        "seed": params.seed,
        "sources": {name: str(root) for name, root in profile.roots.items()},
        "index": {"version": version, "fingerprint": fingerprint, "rebuilt": rebuilt, "files": indexed,
                  "missing_files": sorted(code.keys() - set(indexed))},
        "graphify": {"status": {0: "matched", 3: "ambiguous", 4: "not_found"}[result.code],
                     "seed": seed, "text": result.output.strip()},
        "links": verified,
        "unverified_links": incomplete,
    }))
    jobs.report_progress(1.0, "Отчёт о связях сохранён")
    return {"report": report}


def configure(state_dir: Path) -> list[str]:
    """Register the operation only for configured projects."""
    try:
        runtime = services.runtimes(state_dir).get("graphify")
        if not runtime:
            jobs.OPERATIONS.pop(OPERATION, None)
            return []
        config = _absolute(runtime.get("config"), "config", "file")
        profiles = _load_config(config)
        executable = _absolute(runtime.get("executable"), "executable", "file")
        version = runtime.get("version")
        if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise ValueError("Graphify: укажите точную версию в настройке runtime")
    except (ValueError, OSError):
        jobs.OPERATIONS.pop(OPERATION, None)
        raise
    jobs.register(jobs.Operation(
        OPERATION, "Поиск связей в коде", [], QueryParams,
        partial(_query, state=state_dir.resolve(), profiles=profiles, executable=executable, version=version),
        ["report"], about="Ищет связи в индексе разрешённых файлов проекта. "
                          "После правок кода обновляет индекс при запросе.",
        labels={"report": "Связи и ссылки на исходники"}, derives=True, products=tuple(profiles)))
    return [OPERATION]
