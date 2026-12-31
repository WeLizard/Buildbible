"""Shared production workspace index and draft capture for data-driven tracks.

The core stays completely track- and domain-agnostic: pipeline stages, area
titles, and file-matching rules come exclusively from the active track catalog.
Source repositories remain strictly read-only; capturing a temporary draft
copies it into companion managed assets through ``onboarding.jobs``.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from ..storage.safe_io import safe_resolve_path
from ..tracks.service import ProductionTracks
from . import actions as actions_mod
from . import changes as ch
from . import checks as checks_mod
from . import discovery
from . import jobs as wb_jobs
from . import route as route_mod
from . import snapshots as snaps_mod
from . import viewer_files as vf

CACHE_TTL_SECONDS = 60.0
GROUP_THRESHOLD = 6

# A source of the project is walked whole: these only stop a walk that would never end (a whole disk by mistake), and the
# answer then names the source as cut. A cap per folder or a second of time left an arbitrary part of a large project.
MAX_FILES_DEFAULT = 200_000
MAX_DEPTH_DEFAULT = 32
SCAN_BUDGET_DEFAULT = 20.0

MAX_FILES_TEMP = 600
MAX_DEPTH_TEMP = 3
SCAN_BUDGET_TEMP = 0.65

REPO_NOISE_DIRS = frozenset({
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    "library", "temp", "obj", "logs", "build", "builds", ".vs", ".idea",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "coverage",
    ".godot", ".import", "intermediate", "saved", "deriveddatacache",
})

TEMP_NOISE_DIRS = frozenset({
    ".git", "node_modules", "__pycache__", ".venv", "venv",
})

TEMP_NOISE_PREFIXES = (
    "hsperfdata_", "qoder-", "play_in_editor-", "playwright",
    "bb-v84-check", "npm-cache", "pip-",
)
TEMP_NOISE_EXTS = frozenset({".tmp", ".lock", ".part", ".crdownload"})

INDEXED_EXTS = frozenset({
    # 3D models & motion
    ".glb", ".gltf", ".obj", ".fbx", ".dae", ".blend", ".ztl",
    ".bvh", ".anim", ".controller",
    # Images & textures
    ".png", ".jpg", ".jpeg", ".webp", ".tga", ".exr", ".ktx2",
    ".psd", ".kra", ".pur", ".svg", ".bmp", ".gif",
    # Audio & video
    ".wav", ".ogg", ".mp3", ".flac",
    ".mp4", ".mov", ".webm", ".mkv",
    # Scenes, UI, scripts & docs
    ".unity", ".prefab", ".scene", ".tscn", ".umap",
    ".uxml", ".uss", ".asmdef", ".inputactions",
    ".cs", ".js", ".mjs", ".ts", ".py", ".shader", ".hlsl", ".glsl",
    ".md", ".txt", ".json", ".csv", ".log",
    # Artifacts & builds
    ".exe", ".zip", ".apk",
})

# Notes and data about a file usually lie beside it: they belong where it belongs.
BESIDE_EXTS = frozenset({".json", ".txt", ".md", ".csv", ".log"})

# What BuildBible keeps in the companion for itself: the copies a job was given, the earlier versions of the documents
# and the records beside the work. A person looks for the work, and these are written last, so they would open every list.
OWN_FOLDERS = re.compile(r"assets|events|documents|jobs/[^/]+/in")
OWN_RECORDS = frozenset({".json", ".log"})
JOB_RESULT = re.compile(r"(jobs/[^/]+)/out(?:/|$)")
COMMON_NAME = 8             # a name that more files have says what they are («sheet», «front»), not that they belong together

STAGE_PRIORITY = {"unsorted": 0, "raw": 1, "intermediate": 2, "ready": 3}

RECIPE_CATALOG: Dict[str, Dict[str, str]] = {
    "concept_pass": {
        "title": "Сбор референсов и скетчей",
        "summary": "Храните наброски в папке концептов и фиксируйте удачные варианты из temp в спутник.",
    },
    "asset_capture": {
        "title": "Зафиксировать черновик в спутнике",
        "summary": "Скопировать рабочий результат из временной папки в ревизии спутника с проверкой SHA-256.",
    },
    "mesh_check": {
        "title": "Проверить геометрию модели",
        "summary": "Открыть GLB в 3D-просмотрщике: оценить треугольники, материалы и габариты.",
    },
    "retopo_uv": {
        "title": "Ретопология и UV-карты",
        "summary": "Сравнить промежуточную сетку и развёртку с целевой игровой моделью.",
    },
    "texture_bake": {
        "title": "Запечка PBR-карт",
        "summary": "Проверить normal, roughness, AO и альбедо без сдвигов UV и швов.",
    },
    "export_glb": {
        "title": "Экспорт в игровой формат (GLB/FBX)",
        "summary": "Сверить финальный экспорт с игровым бюджетом полигонов и текстур.",
    },
    "rig_qa": {
        "title": "Проверка рига и костей",
        "summary": "Показать скелет поверх меша в 3D-сцене и проверить количество костей.",
    },
    "clip_preview": {
        "title": "Просмотр клипа на модели",
        "summary": "Выбрать отдельный клип и привязать к нему базовую модель-носитель.",
    },
    "blend_check": {
        "title": "Тест перетекания A → B",
        "summary": "Сравнить плавный переход между двумя анимационными клипами по весу или crossfade.",
    },
    "scene_build": {
        "title": "Сборка локации и освещения",
        "summary": "Сверить сцену, пропсы и сохранённые префабы с актуальным уровнем.",
    },
    "room_qa": {
        "title": "Осмотр окружения",
        "summary": "Проверить коллизии, материалы и рендер-прогоны окружения.",
    },
    "compile_check": {
        "title": "Проверка компиляции",
        "summary": "Запустить проектные проверки и убедиться в отсутствии ошибок сборки.",
    },
    "unit_tests": {
        "title": "Тесты логики",
        "summary": "Прогнать модульные и интеграционные тесты систем проекта.",
    },
    "run_tests": {
        "title": "Тестовый прогон",
        "summary": "Запустить одобренные проверки и сохранить лог результата.",
    },
    "play_check": {
        "title": "Живой запуск и кадры",
        "summary": "Открыть результаты последних игровых прогонов и визуальных отчётов.",
    },
    "review_sheet": {
        "title": "Лист ревью кадров",
        "summary": "Просмотреть контакт-листы и снимки проверки перед приёмкой.",
    },
    "build_player": {
        "title": "Сборка билда",
        "summary": "Проверить выходные артефакты сборки и журналы выпусков.",
    },
}

_CACHE_LOCK = threading.Lock()
_INDEX_CACHE: Dict[str, Tuple[float, Tuple[Any, ...], Dict[str, Any]]] = {}


def _short_hash(text: str, length: int = 12) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:length]


def _glob_source(pattern: str) -> str:
    """The regular expression of one path pattern: ``**/`` is any folders or none, ``*`` stays inside one name. A pattern
    that ends in ``*`` also takes what lies deeper (``**/reviews*`` — the folder ``reviews`` with all it holds)."""
    norm = pattern.replace("\\", "/").strip().lower()
    parts: List[str] = []
    i = 0
    while i < len(norm):
        if norm.startswith("**/", i):
            parts.append("(?:.+/)?")
            i += 3
        elif norm.startswith("**", i) or norm[i] == "*" and i == len(norm) - 1:
            parts.append(".*")
            i += 2
        else:
            parts.append({"*": "[^/]*", "?": "[^/]"}.get(norm[i]) or re.escape(norm[i]))
            i += 1
    return "".join(parts)


class _Rule(NamedTuple):
    """A material rule of an area, ready to be asked about thousands of files."""
    area: str
    stage: str
    fallback: bool
    exts: frozenset
    kinds: frozenset
    anywhere: bool
    folders: Optional[re.Pattern[str]]   # patterns settled by the folder alone (``…/**``): one answer for all its files
    paths: Optional[re.Pattern[str]]     # patterns that look at the name too


def _rules(spec: Dict[str, Any]) -> List[_Rule]:
    def union(globs: List[str]) -> Optional[re.Pattern[str]]:
        return re.compile("(?:" + "|".join(map(_glob_source, globs)) + r")\Z", re.S) if globs else None

    out: List[_Rule] = []
    for area in spec.get("areas", []):
        for rule in area.get("material_rules", []):
            globs, exts, kinds = (rule.get(key) or [] for key in ("path_globs", "extensions", "kinds"))
            if not globs and not exts and not kinds:
                continue
            by_folder = [g for g in globs if g.endswith("/**")]
            out.append(_Rule(area["id"], rule.get("stage", "intermediate"), bool(rule.get("fallback")), frozenset(exts),
                             frozenset(() if exts else kinds), not globs, union(by_folder),
                             union([g for g in globs if g not in by_folder])))
    return out


def track_registries(companion: Path) -> List[ProductionTracks]:
    """The project's own rails first (``<companion>/rails/*.json``), then the built-in tracks."""
    rails = Path(companion) / "rails"
    registries: List[ProductionTracks] = []
    if rails.is_dir() and not rails.is_symlink() and any(rails.glob("*.json")):
        try:
            registries.append(ProductionTracks(catalog_dir=rails))
        except ValueError:
            pass
    try:
        registries.append(ProductionTracks())
    except ValueError:
        pass
    return registries


def route_track_ids(companion: Path) -> List[str]:
    """Tracks of the route the owner chose; empty when there is no route or it cannot be read."""
    try:
        return list(route_mod.route_state(Path(companion)).get("track_ids") or [])
    except (OSError, ValueError):
        return []


def active_workspace_spec(companion: Path) -> Optional[Dict[str, Any]]:
    """Return workspace definition from the active track catalog, or None."""
    track_ids = route_track_ids(companion)
    if not track_ids:
        return None
    registries = track_registries(companion)
    for track_id in track_ids:
        for registry in registries:
            spec = registry.workspace_spec(track_id)
            if spec is not None:
                return spec
    return None


def is_temp_source(source_id: str, authority: str) -> bool:
    """A source of working files (agents' runs, drafts): shown on request, not among the project's own files."""
    return source_id == "temp" or authority in ("draft", "temp")


def _workspace_sources(companion: Path, extra_sources: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    companion = Path(companion)
    proj = ch._read_json(companion / ".buildbible" / "project.json", {})
    raw_sources = list(proj.get("sources") or [])
    seen: set[str] = set()
    out: List[Dict[str, Any]] = []

    def add_entry(sid: str, name: str, raw_path: str, authority: str, read_only: bool) -> None:
        if not sid or sid in seen:
            return
        seen.add(sid)
        path_obj = Path(raw_path) if raw_path else None
        available = False
        if path_obj is not None:
            try:
                available = path_obj.is_dir() and not vf._linked(path_obj)
            except OSError:
                available = False
        is_temp = is_temp_source(sid, authority)
        out.append({
            "id": sid,
            "name": name or sid,
            "path": path_obj,
            "authority": authority,
            "is_temp": is_temp,
            "read_only": bool(read_only),
            "available": available,
        })

    for s in raw_sources:
        sid = str(s.get("source_id") or "").strip()
        add_entry(
            sid,
            str(s.get("name") or sid),
            str(s.get("uri_or_path") or ""),
            str(s.get("authority") or "canonical"),
            bool(s.get("read_only", True)),
        )

    for s in extra_sources or []:
        sid = str(s.get("source_id") or s.get("id") or "").strip()
        auth = s.get("authority")
        auth_val = auth.value if hasattr(auth, "value") else str(auth or "canonical")
        add_entry(
            sid,
            str(s.get("name") or sid),
            str(s.get("uri_or_path") or s.get("path") or ""),
            auth_val,
            bool(s.get("read_only", True)),
        )

    add_entry("companion", "Спутник", str(companion), "companion", False)
    return out


def _read_captured_origins(companion: Path) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Map ``(source_id, rel_path)`` to already-captured managed companion asset."""
    captured: Dict[Tuple[str, str], Dict[str, Any]] = {}
    assets_root = Path(companion) / "assets"
    if not assets_root.is_dir() or vf._linked(assets_root):
        return captured
    try:
        asset_dirs = list(assets_root.iterdir())
    except OSError:
        return captured
    for folder in asset_dirs:
        if not folder.is_dir() or vf._linked(folder):
            continue
        cur = ch._read_json(folder / "current.json", None)
        if not isinstance(cur, dict) or not cur.get("sha"):
            continue
        sha = str(cur["sha"])
        meta = ch._read_json(folder / "revs" / sha / "meta.json", {})
        imp = ((meta.get("origin") or {}).get("import") if isinstance(meta, dict) else None)
        if isinstance(imp, dict) and imp.get("source") and imp.get("path"):
            key = (str(imp["source"]), str(imp["path"]).replace("\\", "/"))
            captured[key] = {
                "asset_id": folder.name,
                "sha": sha,
                "resource_id": f"asset:{folder.name}",
            }
    return captured


def _classify_item(rel_posix: str, ext: str, kind: str, rules: List[_Rule], seen: Dict[Tuple[int, str], bool],
                   *, is_temp: bool = False, captured: bool = False) -> Tuple[List[str], str]:
    """The areas a file belongs to and its stage. ``seen`` keeps the answers of the folders between the calls."""
    path = rel_posix.lower()
    folder = path.rpartition("/")[0]
    matched_areas: List[str] = []
    best_stage = "unsorted"
    # A ``fallback`` rule speaks only when no precise one did.
    for fallback in (False, True):
        for number, rule in enumerate(rules):
            if rule.fallback is not fallback or rule.exts and ext not in rule.exts or rule.kinds and kind not in rule.kinds:
                continue
            hit = rule.anywhere
            if not hit and rule.folders is not None and folder:
                known = seen.get((number, folder))
                if known is None:
                    known = seen[number, folder] = rule.folders.match(folder + "/") is not None
                hit = known
            if not hit and rule.paths is not None:
                hit = rule.paths.match(path) is not None
            if not hit:
                continue
            if rule.area not in matched_areas:
                matched_areas.append(rule.area)
            if STAGE_PRIORITY.get(rule.stage, 0) > STAGE_PRIORITY.get(best_stage, 0):
                best_stage = rule.stage
        if matched_areas:
            break

    if not matched_areas:
        matched_areas = ["unsorted"]
        best_stage = "unsorted"

    if is_temp:
        stage = "raw"
    elif captured:
        stage = "ready"
    else:
        stage = best_stage
    return matched_areas, stage


def _sort_beside(items: List[Dict[str, Any]]) -> None:
    """Give an unsorted note or data file the areas of the file it lies beside: of the one with the same name, else those
    most files of its folder have."""
    folders: Dict[str, List[Dict[str, Any]]] = {}
    for item in items:
        folders.setdefault(item["dir_path"], []).append(item)
    for rows in folders.values():
        lost = [x for x in rows if x["areas"] == ["unsorted"] and x["ext"] in BESIDE_EXTS]
        known = [x for x in rows if x["areas"] != ["unsorted"]] if lost else []
        if not known:
            continue
        same = {x["stem_key"]: x for x in known}
        most = max(known, key=lambda x: sum(y["areas"] == x["areas"] for y in known[:200]))
        for item in lost:
            near = same.get(item["stem_key"], most)
            item["areas"], item["stage"] = list(near["areas"]), item["stage"] if item["is_temp_draft"] else near["stage"]


def _should_skip_name(name: str, is_temp: bool) -> bool:
    low = name.lower()
    if is_temp:
        return low in TEMP_NOISE_DIRS or any(low.startswith(prefix) for prefix in TEMP_NOISE_PREFIXES)
    return low in REPO_NOISE_DIRS


def _scan_source(source: Dict[str, Any], rules: List[_Rule],
                 captured_origins: Dict[Tuple[str, str], Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], bool]:
    root: Optional[Path] = source["path"]
    if not source["available"] or root is None:
        return [], False

    from collections import deque

    sid = source["id"]
    is_temp = bool(source["is_temp"])
    is_companion = sid == "companion"
    max_depth = MAX_DEPTH_TEMP if is_temp else MAX_DEPTH_DEFAULT
    max_files = MAX_FILES_TEMP if is_temp else MAX_FILES_DEFAULT
    budget = SCAN_BUDGET_TEMP if is_temp else SCAN_BUDGET_DEFAULT
    deadline = time.monotonic() + budget
    truncated = False
    items: List[Dict[str, Any]] = []
    seen: Dict[Tuple[int, str], bool] = {}
    kinds: Dict[str, str] = {}
    makers: Dict[str, Optional[str]] = {}  # the folder of a job -> the tool that worked in it

    queue = deque([(root, "", 0)])
    while queue:
        if len(items) >= max_files or time.monotonic() > deadline:
            truncated = True
            break
        folder, rel_dir, depth = queue.popleft()
        group_id = f"grp:{_short_hash(f'{sid}:{rel_dir}')}"
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            continue

        if is_temp and depth == 0:
            def sort_key(entry: os.DirEntry) -> float:
                try:
                    return -entry.stat(follow_symlinks=False).st_mtime
                except OSError:
                    return 0.0
            entries.sort(key=sort_key)
        else:
            entries.sort(key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))

        for entry in entries:
            if len(items) >= max_files or time.monotonic() > deadline:
                truncated = True
                break
            name = entry.name
            if name.startswith(".") and name != ".buildbible":
                continue
            try:
                if vf.entry_linked(entry):
                    continue
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
            except OSError:
                continue

            rel_posix = f"{rel_dir}/{name}" if rel_dir else name
            if is_dir:
                if _should_skip_name(name, is_temp):
                    continue
                if depth + 1 > max_depth:
                    truncated = truncated or not is_temp
                    continue
                if is_companion and OWN_FOLDERS.fullmatch(rel_posix):
                    continue
                queue.append((Path(entry.path), rel_posix, depth + 1))
                continue

            if not is_file:
                continue
            stem, ext = os.path.splitext(name)
            ext = ext.lower()
            if is_temp and ext in TEMP_NOISE_EXTS:
                continue
            if ext not in INDEXED_EXTS:
                continue
            made = JOB_RESULT.match(rel_posix) if is_companion else None
            if is_companion and not made and ext in OWN_RECORDS and not rel_posix.startswith("docs/"):
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            kind = kinds.get(ext)
            if kind is None:
                kind = kinds[ext] = "model" if ext in (".blend", ".fbx", ".ztl", ".bvh") else vf.kind_of(name) or "file"
            areas, stage = _classify_item(rel_posix, ext, kind, rules, seen, is_temp=is_temp)
            if made and made[1] not in makers:
                makers[made[1]] = wb_jobs.maker_of(root / made[1])
            cap = captured_origins.get((sid, rel_posix))
            items.append({
                "id": f"res:{_short_hash(f'{sid}:{rel_posix}')}",
                "name": name,
                "stem": stem,
                "ext": ext,
                "kind": kind,
                "source_id": sid,
                "source_name": source["name"],
                "authority": source["authority"],
                "rel_path": rel_posix,
                "dir_path": rel_dir,
                "made_by": makers[made[1]] if made else None,
                "group_id": group_id,
                "areas": areas,
                "stage": stage,
                "size": st.st_size,
                "mtime": st.st_mtime,
                "revision": f"mtime:{int(st.st_mtime)}:{st.st_size}",
                "is_temp_draft": is_temp,
                "captured": bool(cap),
                "captured_asset": cap,
                "viewer_root": sid,
                "viewer_path": rel_posix,
                "stem_key": re.sub(r"[^a-zа-яё0-9]+", "_", stem.lower()).strip("_"),
            })

    _sort_beside(items)
    return items, truncated


def _companion_assets_items(companion: Path, rules: List[_Rule]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen: Dict[Tuple[int, str], bool] = {}
    try:
        assets = wb_jobs.list_assets(companion)
    except (OSError, ValueError):
        return items

    for asset in assets:
        name_id = asset["asset"]
        rel_companion_file = str(asset["file"]).replace("\\", "/")
        sha = str(asset.get("sha") or "")
        meta = ch._read_json(companion / "assets" / name_id / "revs" / sha / "meta.json", {})
        origin = meta.get("origin") if isinstance(meta, dict) else {}
        imp = origin.get("import") if isinstance(origin, dict) else None
        upload = origin.get("upload") if isinstance(origin, dict) else None
        display_name = Path(rel_companion_file).name
        classify_rel = display_name
        origin_info: Optional[Dict[str, Any]] = None
        if isinstance(imp, dict) and imp.get("path"):
            classify_rel = str(imp["path"]).replace("\\", "/")
            origin_info = {"source_id": imp.get("source"), "rel_path": classify_rel}
        elif isinstance(upload, dict) and upload.get("name"):
            classify_rel = str(upload["name"]).replace("\\", "/")
            origin_info = {"upload": classify_rel}

        ext = Path(display_name).suffix.lower()
        kind = vf.kind_of(display_name) or "file"
        if ext in (".blend", ".fbx", ".ztl", ".bvh"):
            kind = "model"
        areas, stage = _classify_item(classify_rel, ext, kind, rules, seen, captured=True)
        # Ensure captured models without matching folder still show up in modeling/asset_prep if generic model.
        if areas == ["unsorted"] and ext in (".glb", ".gltf", ".fbx", ".obj"):
            areas = ["modeling", "asset_prep"]
        file_obj = companion / rel_companion_file
        try:
            st = file_obj.stat()
            size, mtime = st.st_size, st.st_mtime
        except OSError:
            size, mtime = 0, 0.0
        items.append({
            "id": f"asset:{name_id}",
            "asset_id": name_id,
            "name": display_name,
            "stem": Path(display_name).stem,
            "ext": ext,
            "kind": kind,
            "source_id": "companion",
            "source_name": "Спутник",
            "authority": "companion",
            "rel_path": rel_companion_file,
            "dir_path": "assets",
            "group_id": f"grp:{_short_hash('companion:assets')}",
            "areas": areas,
            "stage": stage,
            "size": size,
            "mtime": mtime,
            "revision": sha[:12] if sha else "",
            "sha256": sha,
            "generation": asset.get("generation", 1),
            "is_temp_draft": False,
            "captured": True,
            "captured_asset": {"asset_id": name_id, "sha": sha, "resource_id": f"asset:{name_id}"},
            "origin": origin_info,
            "viewer_root": "companion",
            "viewer_path": rel_companion_file,
            "stem_key": re.sub(r"[^a-zа-яё0-9]+", "_", Path(display_name).stem.lower()).strip("_"),
        })
    return items


def _cache_signature(companion: Path, sources: List[Dict[str, Any]]) -> Tuple[Any, ...]:
    sig: List[Any] = []
    for s in sources:
        p = s.get("path")
        mtime_ns = None
        if p is not None and s["available"]:
            try:
                mtime_ns = p.stat().st_mtime_ns
            except OSError:
                mtime_ns = None
        sig.append((s["id"], mtime_ns))
    for sub in ("assets", "jobs", "events/events.jsonl"):
        target = Path(companion) / sub
        try:
            sig.append((sub, target.stat().st_mtime_ns if target.exists() else None))
        except OSError:
            sig.append((sub, None))
    return tuple(sig)


def invalidate_cache(companion: Path) -> None:
    key = str(Path(companion).resolve())
    with _CACHE_LOCK:
        _INDEX_CACHE.pop(key, None)


def _get_index(companion: Path, extra_sources: Optional[List[Dict[str, Any]]] = None,
               *, refresh: bool = False) -> Optional[Dict[str, Any]]:
    companion = Path(companion)
    spec = active_workspace_spec(companion)
    if spec is None:
        return None
    sources = _workspace_sources(companion, extra_sources)
    sig = _cache_signature(companion, sources)
    cache_key = str(companion.resolve())
    now = time.monotonic()

    if not refresh:
        with _CACHE_LOCK:
            cached = _INDEX_CACHE.get(cache_key)
            if cached and cached[0] > now and cached[1] == sig:
                return cached[2]

    captured_origins = _read_captured_origins(companion)
    all_items: List[Dict[str, Any]] = []
    truncated_sources: List[str] = []

    rules = _rules(spec)
    all_items.extend(_companion_assets_items(companion, rules))
    for src in sources:
        src_items, trunc = _scan_source(src, rules, captured_origins)
        all_items.extend(src_items)
        if trunc:
            truncated_sources.append(src["id"])

    by_id = {item["id"]: item for item in all_items}
    index = {
        "spec": spec,
        "sources": sources,
        "items": all_items,
        "by_id": by_id,
        "truncated_sources": truncated_sources,
        "scanned_at": time.time(),
    }
    with _CACHE_LOCK:
        _INDEX_CACHE[cache_key] = (time.monotonic() + CACHE_TTL_SECONDS, sig, index)
    return index


def _public_source(src: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": src["id"],
        "name": src["name"],
        "authority": src["authority"],
        "is_temp": bool(src["is_temp"]),
        "read_only": bool(src["read_only"]),
        "available": bool(src["available"]),
    }


def _public_item(item: Dict[str, Any], area_titles: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    out = {
        "id": item["id"],
        "name": item["name"],
        "ext": item["ext"],
        "kind": item["kind"],
        "source_id": item["source_id"],
        "source_name": item["source_name"],
        "authority": item["authority"],
        "rel_path": item["rel_path"],
        "dir_path": item["dir_path"],
        "made_by": item.get("made_by"),
        "group_id": item["group_id"],
        "areas": list(item["areas"]),
        "stage": item["stage"],
        "size": item["size"],
        "mtime": item["mtime"],
        "revision": item["revision"],
        "is_temp_draft": bool(item["is_temp_draft"]),
        "captured": bool(item["captured"]),
        "captured_asset": item.get("captured_asset"),
        "viewer_root": item["viewer_root"],
        "viewer_path": item["viewer_path"],
        "viewable": vf.kind_of(item["name"]) is not None,
    }
    if area_titles is not None:
        out["area_badges"] = [{"id": a, "title": area_titles.get(a, a)} for a in item["areas"]]
    if "asset_id" in item:
        out["asset_id"] = item["asset_id"]
    if "origin" in item and item["origin"] is not None:
        out["origin"] = item["origin"]
    return out


def _area_titles(spec: Dict[str, Any]) -> Dict[str, str]:
    titles = {a["id"]: a["title"] for a in spec.get("areas", [])}
    titles["unsorted"] = "Неразобранное"
    return titles


def _all_area_defs(spec: Dict[str, Any]) -> List[Dict[str, Any]]:
    areas = list(spec.get("areas", []))
    areas.append({
        "id": "unsorted",
        "title": "Неразобранное",
        "summary": "Файлы из накопленных папок, не попавшие под правила областей; исходники не меняются",
        "stage_ids": [],
        "material_rules": [],
        "tool_ids": [],
        "recipe_kinds": ["asset_capture"],
        "supports_3d_pairing": False,
    })
    return areas


def workspace_summary(companion: Path) -> Dict[str, Any]:
    """Cheap overview metadata for connected project header without full disk scan."""
    spec = active_workspace_spec(Path(companion))
    if spec is None:
        return {"enabled": False, "track_id": None, "areas": []}
    return {
        "enabled": True,
        "track_id": spec["track_id"],
        "track_title": spec["track_title"],
        "stages": spec["stages"],
        "areas": [{"id": a["id"], "title": a["title"]} for a in _all_area_defs(spec)],
    }


def workspace_overview(companion: Path, *, refresh: bool = False,
                       extra_sources: Optional[List[Dict[str, Any]]] = None,
                       allowed_sources: Optional[set[str]] = None) -> Dict[str, Any]:
    index = _get_index(companion, extra_sources, refresh=refresh)
    if index is None:
        return {"enabled": False, "track_id": None, "stages": [], "areas": [], "sources": []}

    spec = index["spec"]
    items = index["items"]
    if allowed_sources is not None:
        items = [x for x in items if x["source_id"] in allowed_sources]

    stage_totals = {s["id"]: 0 for s in spec["stages"]}
    for item in items:
        st = item["stage"]
        if st in stage_totals:
            stage_totals[st] += 1

    areas_out: List[Dict[str, Any]] = []
    for area in _all_area_defs(spec):
        aid = area["id"]
        area_items = [x for x in items if aid in x["areas"]]
        by_stage = {s["id"]: 0 for s in spec["stages"]}
        for x in area_items:
            if x["stage"] in by_stage:
                by_stage[x["stage"]] += 1
        areas_out.append({
            "id": aid,
            "title": area["title"],
            "summary": area.get("summary", ""),
            "supports_3d_pairing": bool(area.get("supports_3d_pairing", False)),
            "count": len(area_items),
            "by_stage": by_stage,
        })

    sources_out = [
        _public_source(s) for s in index["sources"]
        if allowed_sources is None or s["id"] in allowed_sources
    ]
    return {
        "enabled": True,
        "track_id": spec["track_id"],
        "track_title": spec["track_title"],
        "stages": [{**s, "count": stage_totals.get(s["id"], 0)} for s in spec["stages"]],
        "areas": areas_out,
        "sources": sources_out,
        "total_items": len(items),
        "truncated_sources": index["truncated_sources"],
    }


def _area_tools(companion: Path, state_dir: Optional[Path], area: Dict[str, Any]) -> List[Dict[str, Any]]:
    companion = Path(companion)
    product = wb_jobs.product_of(companion)
    tools_out: List[Dict[str, Any]] = [
        {
            "id": "builtin.viewer",
            "title": "Просмотрщик файлов и 3D-сцена",
            "kind": "viewer",
            "status": "installed",
            "status_label": "Установлено",
            "detail": "Встроен в BuildBible Studio (GLB, текстуры, аудио, видео, клипы)",
        }
    ]
    seen_ids = {"builtin.viewer"}

    for tool in wb_jobs.describe_tools(product):
        tid = tool["id"]
        if tid in seen_ids:
            continue
        seen_ids.add(tid)
        tools_out.append({
            "id": tid,
            "title": tool["title"],
            "kind": "workbench",
            "status": "installed",
            "status_label": "Установлено",
            "detail": tool.get("about", ""),
            "operations": tool.get("operations", []),
        })

    try:
        ops = wb_jobs.describe_operations(product, scoped=True, companion=companion, state_dir=state_dir)
    except (OSError, ValueError):
        ops = []
    for op in ops:
        oid = op["id"]
        if oid in seen_ids:
            continue
        seen_ids.add(oid)
        problem = op.get("problem")
        tools_out.append({
            "id": oid,
            "title": op["title"],
            "kind": "operation",
            "status": "unavailable" if problem else "installed",
            "status_label": "Не настроено" if problem else "Установлено",
            "detail": problem or op.get("about", ""),
        })

    if state_dir is not None:
        try:
            reg = discovery.registry(state_dir)
            for cap in reg.values():
                cid = cap.get("id", "")
                if not cid or cid in seen_ids:
                    continue
                if area.get("tool_ids") and cid not in area["tool_ids"]:
                    continue
                if discovery.permitted(companion, state_dir, cid, cap.get("version", 1)):
                    seen_ids.add(cid)
                    tools_out.append({
                        "id": cid,
                        "title": cap.get("title", cid),
                        "kind": "capability",
                        "status": "installed",
                        "status_label": "Подключено",
                        "detail": cap.get("summary", ""),
                    })
        except (OSError, ValueError):
            pass

    try:
        acts = actions_mod.listing(companion)
    except (OSError, ValueError):
        acts = {"approved": [], "proposed": []}
    for row in acts.get("approved", []):
        tools_out.append({
            "id": f"action:{row['id']}",
            "title": row.get("title", row["id"]),
            "kind": "action",
            "status": "installed",
            "status_label": "Закреплено",
            "detail": "Скрипт или команда проекта, закреплённая для запуска одной кнопкой",
        })
    for row in acts.get("proposed", [])[:4]:
        tools_out.append({
            "id": f"action:{row['id']}",
            "title": row.get("title", row["id"]),
            "kind": "action",
            "status": "available",
            "status_label": "Предложено",
            "detail": "Найдено в файлах проекта; запустить один раз или закрепить — во вкладке «Инструменты»",
        })

    try:
        chks = checks_mod.listing(companion)
    except (OSError, ValueError):
        chks = {"approved": [], "proposed": []}
    for row in chks.get("approved", []):
        tools_out.append({
            "id": f"check:{row['id']}",
            "title": row.get("title", row["id"]),
            "kind": "check",
            "status": "installed",
            "status_label": "Разрешено",
            "detail": "Автопроверка проекта",
        })

    return tools_out


def _area_recipes(companion: Path, area: Dict[str, Any]) -> List[Dict[str, Any]]:
    recipes: List[Dict[str, Any]] = []
    for rk in area.get("recipe_kinds", []):
        meta = RECIPE_CATALOG.get(rk)
        recipes.append({
            "id": f"recipe:{area['id']}:{rk}",
            "kind": rk,
            "title": meta["title"] if meta else rk,
            "summary": meta["summary"] if meta else "",
        })
    return recipes


def _recent_work(companion: Path, area_items: List[Dict[str, Any]],
                 area_titles: Dict[str, str], limit: int = 16) -> List[Dict[str, Any]]:
    companion = Path(companion)
    entries: List[Dict[str, Any]] = []

    try:
        for job in wb_jobs.list_jobs(companion, limit=12):
            entries.append({
                "kind": "job",
                "id": f"job:{job['id']}",
                "title": job.get("operation", job["id"]),
                "status": job.get("status", ""),
                "by": job.get("by", ""),
                "at": job.get("at", ""),
                "outputs": list((job.get("outputs") or {}).keys()),
                "can_capture": False,
            })
    except (OSError, ValueError):
        pass

    try:
        for snap in snaps_mod.list_snapshots(companion)[:6]:
            entries.append({
                "kind": "snapshot",
                "id": f"snap:{snap.get('id', '')}",
                "title": snap.get("note") or "Снимок",
                "status": "ready",
                "by": snap.get("by", "owner"),
                "at": snap.get("at", ""),
                "can_capture": False,
            })
    except (OSError, ValueError):
        pass

    temp_drafts = sorted(
        (x for x in area_items if x["is_temp_draft"]),
        key=lambda x: x["mtime"],
        reverse=True,
    )[:8]
    for item in temp_drafts:
        pub = _public_item(item, area_titles)
        pub["kind"] = "temp_draft"
        pub["status"] = "captured" if item["captured"] else "temp"
        pub["can_capture"] = not item["captured"]
        entries.append(pub)

    try:
        events = ch.read_events(companion)
        for ev in reversed(events[-10:]):
            if ev.get("kind") in ("asset_imported", "asset_applied", "submit", "accept"):
                entries.append({
                    "kind": "event",
                    "id": f"ev:{ev.get('id', '')}",
                    "title": ev.get("text") or ev.get("kind", ""),
                    "status": ev.get("kind", ""),
                    "by": ev.get("by", ""),
                    "at": ev.get("at", ""),
                    "can_capture": False,
                })
    except (OSError, ValueError):
        pass

    return entries[:limit]


def _carrier_models(items: List[Dict[str, Any]], limit: int = 24) -> List[Dict[str, Any]]:
    candidates = [
        x for x in items
        if x["ext"] in (".glb", ".gltf") and not x["is_temp_draft"]
        and any(a in x["areas"] for a in ("modeling", "asset_prep", "rig_motion"))
    ]
    # Prefer character/rig/non-prop meshes large enough to hold a skeleton, ahead of tiny props/clips.
    def score(x: Dict[str, Any]) -> Tuple[int, int, int, int, int, str]:
        low = x["rel_path"].lower()
        in_anim = 1 if ("anim" in low or "clip" in x["name"].lower() or "pose" in x["name"].lower()) else 0
        char_hint = 0 if any(k in low for k in ("char", "avatar", "actor", "human", "rig", "body", "base")) else 1
        prop_hint = 1 if any(k in low for k in ("prop", "furn", "room", "tile", "env")) else 0
        size_hint = 0 if x["size"] >= 200_000 else 1
        stage_rank = -STAGE_PRIORITY.get(x["stage"], 0)
        return (in_anim, char_hint, prop_hint, size_hint, stage_rank, x["name"].lower())

    candidates.sort(key=score)
    out = []
    for x in candidates[:limit]:
        out.append({
            "id": x["id"],
            "name": x["name"],
            "source_id": x["source_id"],
            "rel_path": x["rel_path"],
            "viewer_root": x["viewer_root"],
            "viewer_path": x["viewer_path"],
        })
    return out


def workspace_area(companion: Path, area_id: str, *, stage: Optional[str] = None,
                   source_id: Optional[str] = None, group_id: Optional[str] = None,
                   limit: int = 120, offset: int = 0, refresh: bool = False,
                   state_dir: Optional[Path] = None,
                   extra_sources: Optional[List[Dict[str, Any]]] = None,
                   allowed_sources: Optional[set[str]] = None) -> Dict[str, Any]:
    index = _get_index(companion, extra_sources, refresh=refresh)
    if index is None:
        raise ValueError("У проекта не подключён трек с общим рабочим пространством")

    spec = index["spec"]
    area_defs = _all_area_defs(spec)
    area = next((a for a in area_defs if a["id"] == area_id), None)
    if area is None:
        raise ValueError(f"Область '{area_id}' не найдена")

    area_titles = _area_titles(spec)
    all_items = index["items"]
    if allowed_sources is not None:
        all_items = [x for x in all_items if x["source_id"] in allowed_sources]

    area_items = [x for x in all_items if area_id in x["areas"]]
    by_stage = {s["id"]: 0 for s in spec["stages"]}
    for x in area_items:
        if x["stage"] in by_stage:
            by_stage[x["stage"]] += 1

    filtered = area_items
    if stage and stage != "all":
        filtered = [x for x in filtered if x["stage"] == stage]
    if source_id and source_id != "all":
        filtered = [x for x in filtered if x["source_id"] == source_id]

    if group_id:
        matching_group = sorted(
            (x for x in filtered if x["group_id"] == group_id),
            key=lambda x: x["name"].lower(),
        )
        sliced = matching_group[max(0, offset):max(0, offset) + max(1, limit)]
        return {
            "area": {
                "id": area["id"],
                "title": area["title"],
                "summary": area.get("summary", ""),
                "supports_3d_pairing": bool(area.get("supports_3d_pairing", False)),
            },
            "stages": spec["stages"],
            "sources": [_public_source(s) for s in index["sources"]
                        if allowed_sources is None or s["id"] in allowed_sources],
            "counts": {"total": len(area_items), "matched": len(filtered), "by_stage": by_stage},
            "materials": {
                "groups": [],
                "items": [],
                "group_id": group_id,
                "group_total": len(matching_group),
                "group_items": [_public_item(x, area_titles) for x in sliced],
                "carrier_models": _carrier_models(all_items) if area.get("supports_3d_pairing") else [],
            },
            "recipes": _area_recipes(companion, area),
            "tools": _area_tools(companion, state_dir, area),
            "recent_work": _recent_work(companion, area_items, area_titles),
        }

    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for x in filtered:
        buckets.setdefault((x["source_id"], x["dir_path"]), []).append(x)

    groups: List[Dict[str, Any]] = []
    singles: List[Dict[str, Any]] = []
    for bucket in buckets.values():
        bucket.sort(key=lambda x: (-x["mtime"], x["name"].lower()))
    for (sid, dir_path), bucket in sorted(buckets.items(), key=lambda kv: (-kv[1][0]["mtime"], kv[0])):
        if len(bucket) >= GROUP_THRESHOLD:
            dom_stage = max(bucket, key=lambda x: STAGE_PRIORITY.get(x["stage"], 0))["stage"]
            groups.append({
                "is_group": True,
                "group_id": bucket[0]["group_id"],
                "title": Path(dir_path).name if dir_path else bucket[0]["source_name"],
                "dir_path": dir_path,
                "source_id": sid,
                "source_name": bucket[0]["source_name"],
                "stage": dom_stage,
                "count": len(bucket),
                "mtime": bucket[0]["mtime"],
                "kinds": sorted({x["kind"] for x in bucket}),
                "sample_items": [_public_item(x, area_titles) for x in bucket[:4]],
            })
        else:
            singles.extend(bucket)

    singles.sort(key=lambda x: (-STAGE_PRIORITY.get(x["stage"], 0), -x["mtime"], x["name"].lower()))
    # One list of rows, the folders first: a page of a large area does not carry all its folders each time.
    start, end = max(0, offset), max(0, offset) + max(1, limit)
    sliced_groups = groups[start:end]
    sliced_singles = singles[max(0, start - len(groups)):max(0, end - len(groups))]

    return {
        "area": {
            "id": area["id"],
            "title": area["title"],
            "summary": area.get("summary", ""),
            "supports_3d_pairing": bool(area.get("supports_3d_pairing", False)),
        },
        "stages": spec["stages"],
        "sources": [_public_source(s) for s in index["sources"]
                    if allowed_sources is None or s["id"] in allowed_sources],
        "counts": {
            "total": len(area_items),
            "matched": len(filtered),
            "groups": len(groups),
            "singles": len(singles),
            "rows": len(groups) + len(singles),
            "by_stage": by_stage,
        },
        "materials": {
            "groups": sliced_groups,
            "items": [_public_item(x, area_titles) for x in sliced_singles],
            "group_items": [],
            "carrier_models": _carrier_models(all_items) if area.get("supports_3d_pairing") else [],
        },
        "recipes": _area_recipes(companion, area),
        "tools": _area_tools(companion, state_dir, area),
        "recent_work": _recent_work(companion, area_items, area_titles),
    }


def workspace_search(companion: Path, q: str = "", *, area_id: Optional[str] = None,
                     stage: Optional[str] = None, source_id: Optional[str] = None,
                     kind: Optional[str] = None, limit: int = 100, offset: int = 0,
                     extra_sources: Optional[List[Dict[str, Any]]] = None,
                     allowed_sources: Optional[set[str]] = None) -> Dict[str, Any]:
    index = _get_index(companion, extra_sources)
    if index is None:
        raise ValueError("У проекта не подключён трек с общим рабочим пространством")

    spec = index["spec"]
    area_titles = _area_titles(spec)
    term = (q or "").strip().casefold()
    terms = [part for part in term.split() if part]
    matches: List[Dict[str, Any]] = []

    for item in index["items"]:
        if allowed_sources is not None and item["source_id"] not in allowed_sources:
            continue
        if area_id and area_id != "all" and area_id not in item["areas"]:
            continue
        if stage and stage != "all" and item["stage"] != stage:
            continue
        if source_id and source_id != "all" and item["source_id"] != source_id:
            continue
        if kind and kind != "all" and item["kind"] != kind:
            continue
        if terms:
            haystack = " ".join((
                item["id"],
                item["name"],
                item["rel_path"],
                item.get("made_by") or "",
                item["source_id"],
                item["source_name"],
                item["stage"],
                " ".join(item["areas"]),
            )).casefold()
            if not all(t in haystack for t in terms):
                continue
        matches.append(item)

    # words ask for the finished thing first; without them the list says what was made last
    matches.sort(key=lambda x: (
        0 if (term and x["name"].casefold() == term) else 1,
        -STAGE_PRIORITY.get(x["stage"], 0) if term else 0,
        -x["mtime"],
        x["name"].lower(),
    ))
    start = max(0, offset)
    capped = matches[start:start + max(1, min(limit, 500))]
    return {
        "query": q,
        "total": len(matches),
        "returned": len(capped),
        "items": [_public_item(x, area_titles) for x in capped],
        # the index of a large source is cut: «nothing found» there is not «there is no such file»
        **({"not_all_of": index["truncated_sources"]} if index["truncated_sources"] else {}),
    }


def workspace_resource(companion: Path, resource_id: str,
                       extra_sources: Optional[List[Dict[str, Any]]] = None,
                       allowed_sources: Optional[set[str]] = None) -> Dict[str, Any]:
    index = _get_index(companion, extra_sources)
    if index is None:
        raise ValueError("У проекта не подключён трек с общим рабочим пространством")

    item = index["by_id"].get(resource_id)
    if item is None:
        raise ValueError(f"Ресурс '{resource_id}' не найден")
    if allowed_sources is not None and item["source_id"] not in allowed_sources:
        raise ValueError(f"Ресурс '{resource_id}' недоступен")

    spec = index["spec"]
    area_titles = _area_titles(spec)
    pub = _public_item(item, area_titles)
    source_obj = next((s for s in index["sources"] if s["id"] == item["viewer_root"]), None)
    inspect_data: Optional[Dict[str, Any]] = None
    if source_obj and source_obj["available"] and source_obj["path"] is not None:
        try:
            inspect_data = vf.inspect_file(source_obj["path"], item["viewer_path"])
        except (OSError, ValueError):
            inspect_data = None

    links: List[Dict[str, Any]] = []
    # The results of one job belong together, and a tool gives all its jobs the same names.
    job = JOB_RESULT.match(item["rel_path"]) if item.get("made_by") else None
    named = item["stem_key"] and len(item["stem_key"]) >= 3 and not job
    common = named and sum(x["stem_key"] == item["stem_key"] for x in index["items"]) > COMMON_NAME
    for other in index["items"]:
        if other["id"] == item["id"]:
            continue
        if allowed_sources is not None and other["source_id"] not in allowed_sources:
            continue
        same_job = bool(job and other["source_id"] == item["source_id"] and other["rel_path"].startswith(job[1] + "/"))
        same_stem = named and other["stem_key"] == item["stem_key"] and not other.get("made_by") \
            and (not common or other["dir_path"] == item["dir_path"])
        same_capture = (
            item.get("captured_asset") and other["id"] == item["captured_asset"]["resource_id"]
        ) or (
            other.get("captured_asset") and item["id"] == other["captured_asset"]["resource_id"]
        )
        if same_capture or same_job or same_stem:
            links.append({
                "id": other["id"],
                "name": other["name"],
                "relation": "captured_copy" if same_capture else "same_job" if same_job else "related_stem",
                "source_id": other["source_id"],
                "source_name": other["source_name"],
                "made_by": other.get("made_by"),
                "rel_path": other["rel_path"],
                "stage": other["stage"],
                "areas": other["areas"],
            })
        if len(links) >= 15:
            break

    return {
        "resource": pub,
        "inspect": inspect_data,
        "links": links,
    }


def _derive_asset_id(source_id: str, rel_path: str, requested: Optional[str] = None) -> str:
    if requested:
        wb_jobs._check(wb_jobs.ASSET_ID, "asset id", requested)
        return requested
    stem = Path(rel_path).stem.lower()
    slug = re.sub(r"[^a-z0-9_-]+", "-", stem).strip("-_")[:32] or "item"
    digest = _short_hash(f"{source_id}:{rel_path}", 8)
    candidate = f"draft-{slug}-{digest}"
    wb_jobs._check(wb_jobs.ASSET_ID, "asset id", candidate)
    return candidate


def workspace_capture_draft(companion: Path, *, by: str, source_id: str, rel_path: str,
                            asset_id: Optional[str] = None, task: Optional[str] = None,
                            extra_sources: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Capture a working file or temp draft permanently into companion asset storage."""
    wb_jobs._check(wb_jobs.BY, "author", by)
    companion = Path(companion)
    sources = _workspace_sources(companion, extra_sources)
    src = next((s for s in sources if s["id"] == source_id), None)
    if src is None or src["path"] is None or not src["available"]:
        raise ValueError(f"Источник '{source_id}' недоступен")

    target = safe_resolve_path(src["path"], rel_path)
    if vf._linked(target) or not target.is_file():
        raise ValueError(f"Файл '{rel_path}' не найден в источнике '{source_id}'")

    clean_rel = target.relative_to(src["path"].resolve()).as_posix()
    chosen_asset = _derive_asset_id(source_id, clean_rel, asset_id)
    file_sha = wb_jobs.sha_file(target)

    if wb_jobs.asset_exists(companion, chosen_asset):
        current = wb_jobs.asset_state(companion, chosen_asset)
        if current["sha"] == file_sha:
            invalidate_cache(companion)
            return {
                "captured": True,
                "already_captured": True,
                "asset_id": chosen_asset,
                "resource_id": f"asset:{chosen_asset}",
                "asset": current,
            }
        updated = wb_jobs.add_asset_file(
            companion, by, chosen_asset, target.name, target,
            expected=current["sha"], generation=current["generation"], task=task,
        )
        invalidate_cache(companion)
        return {
            "captured": True,
            "already_captured": False,
            "asset_id": chosen_asset,
            "resource_id": f"asset:{chosen_asset}",
            "asset": updated,
        }

    try:
        ch.source_path(companion, source_id)
        imported = wb_jobs.import_asset(companion, by, chosen_asset, source_id, clean_rel, task=task)
    except ValueError:
        imported = wb_jobs.add_asset_file(companion, by, chosen_asset, target.name, target, task=task)

    invalidate_cache(companion)
    return {
        "captured": True,
        "already_captured": False,
        "asset_id": chosen_asset,
        "resource_id": f"asset:{chosen_asset}",
        "asset": imported,
    }
