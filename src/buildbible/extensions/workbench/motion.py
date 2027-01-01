"""Motion Studio workbench operations: character rig, a ready clip, carrying a movement over and pack export.

No heavy numerical packages (``numpy``, ``scipy``, ``PIL``) are imported at module load time.
All computation runs inside ``motion_studio/worker.py`` via ``jobs.run_program`` under the
configured worker Python runtime (``runtimes["motion-python"]`` / ``BB_MOTION_PYTHON`` / ``py -3``).
"""
from __future__ import annotations

import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...core.exceptions import InvalidPathOrIdentifierError
from ...onboarding import engines, heavy, jobs, pipelines
from ...storage.safe_io import is_inside, safe_resolve_path
from ..motion_studio import atlas, clip_library, engine_exec, providers, translator, unimate_exec, video_frame, video_recipes
from . import character_rules, face, motion_animator, motion_carry, motion_capture_log, motion_cloth, motion_film, motion_piece, review_guide, rig_seat, video_steady
from .folders import GUIDES, project_folders, sources_of
from .motion_carry import complaint, progress_line

log = logging.getLogger(__name__)

WORKER = Path(__file__).resolve().parents[1] / "motion_studio" / "worker.py"
TIMEOUT_LONG = 3600
TIMEOUT_SHORT = 1800

RIG = "motion-rig-character"
GENERATE = "motion-generate-clip"
EXPORT = "motion-export-pack"
VIDEO_FRAME = "motion-video-frame"
FACE_WORK = ("face-track", "face-voice")  # the face of a character, done from the same screen
# done by motion-carry since 22.12.2026; the jobs these made before keep their names
jobs.RETIRED.update({"motion-retarget-clip": "Перенос движения на персонажа", "motion-qa-clip": "Проверка посадки клипа",
                     "motion-land-clip": "Посадка клипа на персонажа"})

SLOT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")

_STATE: Optional[Path] = None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class RigParams(_Strict):
    provider: Literal["skintokens", "passthrough_rig", "blender_manual_rig"] = Field(
        default="skintokens",
        title="Провайдер рига",
        description="skintokens — авто-риг, passthrough_rig — приёмка готового скелета GLB",
    )
    device: Literal["vulkan", "cpu"] = Field(default="vulkan", title="Устройство инференса")
    skip_nodes: str = Field(
        default="",
        max_length=300,
        title="Пропустить узлы (через запятую)",
        description="необязательно: фильтры имён узлов, исключаемых при статической подготовке",
    )
    skip_meshes: str = Field(
        default="",
        max_length=300,
        title="Пропустить меши (через запятую)",
        description="синоним skip_nodes для совместимости с интерфейсом",
    )


class GenerateParams(_Strict):
    """A clip that is taken, not generated: from the clip library or an imported GLB. Generators are engines
    of the slots video-to-motion and text-to-motion (motion_studio/pack, V-85)."""
    provider: Literal["clip_library", "clip_import"] = Field(
        default="clip_import",
        title="Источник клипа",
    )
    fps: int = Field(default=30, ge=12, le=60, title="Кадров в секунду")
    slot: Optional[str] = Field(default=None, max_length=80, title="Слот анимации")
    library_file: Optional[str] = Field(default=None, max_length=500, title="Файл из библиотеки клипов")
    library_clip: Optional[str] = Field(default=None, max_length=200, title="Клип в файле библиотеки")
    auto_loop: bool = Field(default=False, title="Автозацикливание (поиск окна + сшивка)")
    loop_min_s: float = Field(default=0.8, ge=0.3, le=10.0, title="Минимальная длина цикла, сек")
    loop_max_s: float = Field(default=4.0, ge=0.4, le=10.0, title="Максимальная длина цикла, сек")


class ExportParams(_Strict):
    provider: Optional[Literal["both", "merged_glb", "clip_folder_pack"]] = Field(
        default=None,
        title="Формат экспорта пакета",
    )
    format: Optional[Literal["both", "merged_glb", "clip_folder_pack"]] = Field(
        default=None,
        title="Формат экспорта (синоним)",
    )
    pack_name: str = Field(default="motion_pack", min_length=1, max_length=80, title="Имя пакета")


def _run_worker(subcommand: str, args: List[str], *, timeout: int = TIMEOUT_SHORT) -> None:
    py_cmd = providers.python_cmd(_STATE)
    argv = [*py_cmd, "-I", "-X", "utf8", str(WORKER), subcommand]
    if _STATE is not None:
        argv.extend(["--state-dir", str(_STATE)])
    argv.extend(args)

    result = jobs.run_program(argv, timeout=timeout, on_line=progress_line)
    if result.code != 0:
        raise ValueError(complaint(result))


def _rig_needs(params: RigParams) -> Optional[heavy.Needs]:
    """What the rig takes: a ready skeleton is only checked; the skeleton is built by a model of 1,2 GB, and on the
    processor it takes no video memory, so it does not wait for the programs that hold it."""
    if params.provider != "skintokens":
        return None
    return heavy.Needs(ram_gb=6.0, model="skintokens-cpu") if params.device == "cpu" else heavy.Needs(ram_gb=4.0, vram_gb=3.5, model="skintokens")


def _run_rig(inputs: Dict[str, Path], params: RigParams, out: Path) -> Dict[str, Path]:
    mesh = Path(inputs["mesh"])
    skip_val = ",".join(s for s in (params.skip_nodes.strip(), params.skip_meshes.strip()) if s)
    jobs.report_progress(0.02, "Запуск подготовки рига")
    _run_worker(
        "rig",
        [
            "--out-dir",
            str(out),
            "--provider",
            params.provider,
            "--mesh",
            str(mesh),
            "--device",
            params.device,
            "--skip",
            skip_val,
        ],
        timeout=TIMEOUT_LONG,
    )
    rigged = out / "rigged.glb"
    report = out / "rig_report.json"
    if not rigged.is_file() or not report.is_file():
        raise ValueError("Worker не создал файлы результата рига (rigged.glb / rig_report.json)")
    return {"rigged_glb": rigged, "rig_report": report}


def _run_generate(inputs: Dict[str, Path], params: GenerateParams, out: Path) -> Dict[str, Path]:
    if params.provider == "clip_library":
        if not params.library_file:
            raise ValueError("Для библиотеки клипов выберите файл (library_file)")
        lib_dir = providers.resolve_clip_library(_STATE)
        clip_library.resolve_library_file(lib_dir, params.library_file)
    if params.provider == "clip_import" and "clip" not in inputs:
        raise ValueError("Для импорта готового клипа передайте вход clip (.glb)")
    if params.auto_loop and params.loop_max_s < params.loop_min_s:
        raise ValueError("Максимальная длина цикла не может быть меньше минимальной")

    cli_args = ["--out-dir", str(out), "--provider", params.provider, "--fps", str(params.fps),
                "--loop-min", str(params.loop_min_s), "--loop-max", str(params.loop_max_s)]
    if params.auto_loop:
        cli_args.append("--auto-loop")
    if params.slot:
        cli_args.extend(["--slot", params.slot])
    if params.library_file:
        cli_args.extend(["--library-file", params.library_file])
    if params.library_clip:
        cli_args.extend(["--library-clip", params.library_clip])
    if "clip" in inputs:
        cli_args.extend(["--clip", str(inputs["clip"])])
    jobs.report_progress(0.02, "Подготовка клипа")
    _run_worker("generate", cli_args, timeout=TIMEOUT_SHORT)

    motion_glb = out / "motion.glb"
    sheet_png = out / "sheet.png"
    checks_json = out / "checks.json"
    if not motion_glb.is_file() or not sheet_png.is_file() or not checks_json.is_file():
        raise ValueError("Worker не оставил ожидаемые файлы результата (motion.glb / sheet.png / checks.json)")
    return {"motion_glb": motion_glb, "sheet_png": sheet_png, "checks_json": checks_json}


def _find_companion(inputs: Dict[str, Path], out: Path) -> Path:
    """Derive the companion folder securely from the job out directory or input asset path."""
    out_resolved = out.resolve()
    if out_resolved.name == "out" and out_resolved.parent.parent.name == "jobs":
        cand = out_resolved.parents[2]
        if (cand / "assets").is_dir():
            return cand

    for key in ("character", "pack_spec"):
        if key not in inputs:
            continue
        p = Path(inputs[key]).resolve()
        for parent in p.parents:
            if parent.name in ("assets", "jobs") and (parent.parent / "assets").is_dir():
                return parent.parent
    raise ValueError("Не удалось определить каталог companion с ассетами проекта")


def _resolve_pack_entry(assets_root: Path, ref: str) -> Path:
    """Resolve ``<asset>@<sha>`` inside ``<companion>/assets`` strictly via ``safe_resolve_path``."""
    asset_id, sep, sha = str(ref).partition("@")
    if not sep or not jobs.ASSET_ID.match(asset_id) or not jobs.SHA.match(sha):
        raise ValueError(f"Некорректная ссылка на ассет в pack_spec: {ref!r} (ожидается <asset>@<sha256>)")
    try:
        rev_dir = safe_resolve_path(assets_root, f"{asset_id}/revs/{sha}")
    except InvalidPathOrIdentifierError as exc:
        raise ValueError(f"Запрещённый путь ассета в pack_spec: {ref!r}") from exc
    if not rev_dir.is_dir():
        raise ValueError(f"Ревизия ассета {asset_id}@{sha[:12]} не найдена")
    files = [f for f in rev_dir.glob("*") if f.is_file() and f.name != "meta.json"]
    if len(files) != 1:
        raise ValueError(f"Ревизия ассета {asset_id}@{sha[:12]} повреждена или пуста")
    target = files[0].resolve()
    if not is_inside(target, assets_root.resolve()):
        raise ValueError(f"Файл ассета {asset_id} выходит за пределы каталога assets")
    if target.suffix.lower() != ".glb":
        raise ValueError(f"Ассет {asset_id} должен быть в формате .glb, получен {target.suffix!r}")
    return target


def _run_export(inputs: Dict[str, Path], params: ExportParams, out: Path) -> Dict[str, Path]:
    mode = params.provider or params.format or "both"
    companion = _find_companion(inputs, out)
    assets_root = (companion / "assets").resolve()
    raw_spec = json.loads(Path(inputs["pack_spec"]).read_text(encoding="utf-8"))
    raw_clips = raw_spec.get("clips") if isinstance(raw_spec, dict) else raw_spec
    if not isinstance(raw_clips, list) or not raw_clips:
        raise ValueError("Файл pack_spec должен содержать непустой список клипов")

    resolved_clips: List[Dict[str, str]] = []
    seen_slots = set()
    for idx, entry in enumerate(raw_clips, 1):
        if not isinstance(entry, dict):
            raise ValueError(f"Запись {idx} в pack_spec должна быть JSON-объектом")
        slot = str(
            entry.get("slot")
            or entry.get("slot_id")
            or entry.get("clip_name")
            or entry.get("id")
            or entry.get("name")
            or ""
        ).strip()
        if not SLOT_RE.match(slot):
            raise ValueError(f"Некорректное имя слота в pack_spec: {slot!r}")
        if slot in seen_slots:
            raise ValueError(f"Повторяющийся слот в pack_spec: {slot!r}")
        seen_slots.add(slot)

        ref_val = entry.get("ref")
        asset_val = entry.get("asset")
        sha_val = entry.get("sha")
        if isinstance(ref_val, str) and "@" in ref_val:
            asset_ref = ref_val
        elif isinstance(asset_val, str) and "@" in asset_val:
            asset_ref = asset_val
        elif isinstance(asset_val, str) and isinstance(sha_val, str):
            asset_ref = f"{asset_val}@{sha_val}"
        else:
            raise ValueError(f"Для слота «{slot}» не указана корректная ссылка asset (<id>@<sha>)")

        clip_file = _resolve_pack_entry(assets_root, asset_ref)
        resolved_clips.append(
            {
                "slot": slot,
                "title": str(entry.get("title") or slot)[:120],
                "path": str(clip_file),
            }
        )

    work = out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    try:
        spec_file = work / "resolved_spec.json"
        spec_file.write_text(
            json.dumps({"clips": resolved_clips}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        jobs.report_progress(0.05, "Запуск сборки пакета анимаций")
        _run_worker(
            "export",
            [
                "--out-dir",
                str(out),
                "--character",
                str(inputs["character"]),
                "--spec",
                str(spec_file),
                "--mode",
                mode,
            ],
            timeout=TIMEOUT_SHORT,
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)

    produced: Dict[str, Path] = {}
    manifest = out / "manifest.json"
    if not manifest.is_file():
        raise ValueError("Worker не создал manifest.json")
    produced["manifest_json"] = manifest
    if mode in ("both", "merged_glb"):
        merged = out / "merged.glb"
        if not merged.is_file():
            raise ValueError("Worker не создал merged.glb")
        produced["merged_glb"] = merged
    if mode in ("both", "clip_folder_pack"):
        pack_zip = out / "animation_pack.zip"
        if not pack_zip.is_file():
            raise ValueError("Worker не создал animation_pack.zip")
        produced["pack_zip"] = pack_zip
    return produced


class VideoFrameParams(_Strict):
    """The source picture of a video recipe: the recipe's views of the character, one scale, grey background."""
    views: str = Field(default="side,front", min_length=3, max_length=80, pattern=r"^[a-z_]+(,[a-z_]+){0,3}$",
                       title="Ракурсы через запятую", description="side, front, back, top, three_quarter")
    columns: int = Field(default=2, ge=1, le=3, title="Столбцов в сетке")
    width: int = Field(default=2048, ge=256, le=8192, title="Ширина, px")
    height: int = Field(default=1152, ge=256, le=8192, title="Высота, px")
    guide: Literal["off", "joints", "bones_and_joints"] = Field(
        default="off", title="Разметка по ригу", description="off — чистый кадр; joints / bones_and_joints — суставы и кости настоящего рига")
    padding: float = Field(default=1.3, ge=1.05, le=3.0, title="Запас кадра вокруг персонажа")


def _video_frame_problem() -> Optional[str]:
    return None if providers.resolve_blender(_STATE) else "Не найден Blender: укажите его в настройках «Анимации персонажа»"


def _run_video_frame(inputs: Dict[str, Path], params: VideoFrameParams, out: Path) -> Dict[str, Path]:
    blender = providers.resolve_blender(_STATE)
    if not blender:
        raise ValueError(_video_frame_problem())
    return video_frame.shoot(Path(inputs["character"]), params.views.split(","), params.columns, params.width,
                             params.height, params.guide, params.padding, out, str(blender))


def _owner_recipes(companion: Path) -> Dict[str, str]:
    """The recipe catalog and atlas the owner chose on the screen: kept in the set of motions of the project."""
    try:
        chosen = json.loads((companion / jobs.asset_state(companion, "motion-studio-pack")["file"]).read_text(encoding="utf-8"))
        chosen = chosen.get("videoRecipes")
    except (OSError, ValueError, AttributeError):
        chosen = None
    found = {k: v for k, v in chosen.items() if k in ("catalog", "atlas") and isinstance(v, str) and v} if isinstance(chosen, dict) else {}
    if "catalog" not in found:
        raise ValueError("Владелец ещё не выбрал каталог видеорецептов: назови его путь в проекте полем catalog")
    return found


def _run_tool_action(action: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    if action == "motion_lab":
        from ..motion_studio import motion_lab
        if payload.get("kind") in ("transition", "foot"):
            product, _ = project_folders(state_dir, payload.get("project"))
            return motion_lab.run(payload, product)
        return motion_lab.run(payload)
    if action == "pose_logs":
        product, _ = project_folders(state_dir, payload.get("project"))
        return motion_capture_log.pose_logs(product, payload.get("path"), payload.get("frame"))
    if action in ("video_recipes", "video_recipe_prompt"):
        # the project's own recipe catalog, read in place; nothing is written into the project
        product, companion = project_folders(state_dir, payload.get("project"))
        if "catalog" not in payload:
            payload = {**payload, **_owner_recipes(companion), **{k: v for k, v in payload.items() if k == "atlas"}}
        if action == "video_recipes":
            return video_recipes.listing(video_recipes.load(product, payload.get("catalog"), payload.get("atlas")))
        return video_recipes.prompt_for(product, payload)
    if action == "animators":
        return {"animators": motion_animator.animators_of(sources_of(project_folders(state_dir, payload.get("project"))[1], temp=False))}
    if action == "translate":
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Для действия translate укажите непустую строку text")
        translated = translator.translate_ru_en(text, state_dir)
        return {"translated": translated, "source": text}
    if action == "face_cards":
        # how far each shape of a character moves its face, seen by the same reader as the face of a video
        seen = face.measure_cards(payload.get("sheet"), payload.get("cell"), payload.get("names"), state_dir)
        root, _, path = str(payload.get("character") or "").partition(":")
        folder = review_guide.roots(state_dir, str(payload.get("project") or "")).get(root) if path else None
        if folder is not None:  # an agent's «Перенести движение и проверить» puts the face on by the same measure
            try:
                face.remember_face(state_dir, safe_resolve_path(folder, path), seen)
            except OSError as exc:  # the screen has its answer; only the copy for the agent is missing
                log.warning("Лицо персонажа не запомнено: %s", exc)
        return seen
    if action == "face_take":
        # what a person played before the camera of the page, measured there
        return {"track": face.take(payload)}
    if action in ("face_rules", "name_bones"):
        # by what rules the corrective shapes of a character set themselves: the file beside the model; what a person calls its bones
        root, _, path = str(payload.get("character") or "").partition(":")
        folder = review_guide.roots(state_dir, str(payload.get("project") or "")).get(root) if path else None
        if folder is None:
            raise ValueError(f"Для действия {action} укажите character: «корень:путь к модели»")
        character = safe_resolve_path(folder, path)
        if action == "name_bones":
            character_rules.name_bones(state_dir, character, payload.get("bones"))
        return {"rules": character_rules.rules_of(state_dir, character, must=())}
    if action in ("atlas", "atlas_find", "atlas_card", "atlas_pictures"):
        known = providers.runtimes_of(state_dir)
        if action == "atlas":
            return atlas.listing(known)
        if action == "atlas_find":
            return atlas.find(known, payload.get("query"))
        if action == "atlas_card":
            return atlas.card(known, payload.get("book"), payload.get("id"))
        cache = Path(state_dir) / "cache" / "motion-atlas" if state_dir is not None else None
        return atlas.pictures(known, payload.get("book"), payload.get("ids"), bool(payload.get("wide")), bool(payload.get("board")), cache)
    if action == "library_clips":
        rel_file = payload.get("file")
        if not isinstance(rel_file, str) or not rel_file.strip():
            raise ValueError("Для действия library_clips укажите file")
        lib_dir = providers.resolve_clip_library(state_dir)
        return {"file": rel_file, "clips": clip_library.list_file_clips(lib_dir, rel_file)}
    raise ValueError(f"Неизвестное действие motion-studio: {action!r}")


_RECIPE_FILES = {"catalog": "путь каталога видеорецептов в проекте; без него — тот, что владелец выбрал на экране",
                 "atlas": "путь атласа рецептов в проекте; без него — выбранный владельцем"}


def configure(state_dir: Optional[Path]) -> List[str]:
    """Register Motion Studio operations and global workbench tool."""
    global _STATE
    _STATE = Path(state_dir).resolve() if state_dir is not None else None

    jobs.register(
        jobs.Operation(
            RIG,
            "Подготовка рига персонажа",
            ["mesh"],
            RigParams,
            _run_rig,
            ["rigged_glb", "rig_report"],
            gpu=True,
            needs=_rig_needs,
            about="Принимает уже зариганный GLB (Passthrough) или строит гуманоидный скелет через SkinTokens с пробной проверкой.",
            labels={
                "mesh": "модель персонажа (.glb)",
                "rigged_glb": "персонаж со скелетом (.glb)",
                "rig_report": "отчёт о риге (.json)",
            },
            roles={"rigged_glb": "rig"},
            derives=True,
            problem=lambda: providers.operation_problem(_STATE),
        )
    )

    jobs.register(
        jobs.Operation(
            GENERATE,
            "Клип из библиотеки или импорт",
            [],
            GenerateParams,
            _run_generate,
            ["motion_glb", "sheet_png", "checks_json"],
            gpu=True,
            about="Берёт скелетный клип из библиотеки клипов или импортирует готовый GLB. Клип по видео или тексту "
                  "делают движки слотов «Видео → движение» и «Текст → движение».",
            labels={
                "clip": "готовый клип .glb (необязательно)",
                "motion_glb": "клип движения (.glb)",
                "sheet_png": "контакт-лист кадров (.png)",
                "checks_json": "отчёт проверок движения (.json)",
            },
            roles={"motion_glb": "clip", "sheet_png": "preview"},
            derives=True,
            optional=["clip"],
            problem=lambda: providers.operation_problem(_STATE),
        )
    )

    jobs.register(
        jobs.Operation(
            EXPORT,
            "Экспорт пакета анимаций",
            ["character", "pack_spec"],
            ExportParams,
            _run_export,
            ["merged_glb", "pack_zip", "manifest_json"],
            gpu=False,
            about="Собирает единый GLB со всеми слотами анимации и/или ZIP-пакет (character.glb + clips/ + manifest.json).",
            labels={
                "character": "зариганный персонаж (.glb)",
                "pack_spec": "спецификация слотов пакета (.json)",
                "merged_glb": "объединённый GLB (.glb)",
                "pack_zip": "архив пакета (.zip)",
                "manifest_json": "манифест пакета (.json)",
            },
            derives=True,
            problem=lambda: providers.operation_problem(_STATE),
        )
    )

    jobs.register(
        jobs.Operation(
            VIDEO_FRAME,
            "Кадр для видеорецепта",
            ["character"],
            VideoFrameParams,
            _run_video_frame,
            ["frame", "clean", "report"],
            gpu=True,
            about="Снимает персонажа в ракурсах видеорецепта (сбоку, спереди, сзади, сверху, три четверти) "
                  "строгими ортографическими камерами в одном масштабе на сером фоне и склеивает их в одну картинку. "
                  "По выбору рисует поверх суставы и кости настоящего рига цветами рецепта. Это исходный кадр "
                  "для видео по рецепту; файл персонажа не меняется.",
            labels={
                "character": "персонаж со скелетом (.glb)",
                "frame": "исходный кадр (.png)",
                "clean": "тот же кадр без разметки (.png)",
                "report": "ракурсы, камеры и суставы (.json)",
            },
            derives=True,
            problem=_video_frame_problem,
        )
    )

    operations = [motion_carry.CARRY, motion_film.FILM, motion_animator.ANIMATOR, RIG, rig_seat.SEAT, GENERATE, EXPORT, VIDEO_FRAME, video_steady.OP]
    jobs.register_tool(
        jobs.Tool(
            id="motion-studio",
            title="Анимация персонажа",
            about="Рабочее место анимации персонажа: скелет, движения, перенос на персонажа с проверкой, правка и пакет для игры. Каждую попытку оценивает владелец.",
            operations=operations,
            product=None,
            ui_dir=Path(__file__).resolve().parents[1] / "motion_studio" / "ui",
            ui_entry="index.html",
            ui_title="Анимация персонажа",
            opens=("model",), resource_formats=("glb",),
            status_fn=lambda sd: {**providers.get_status(sd or _STATE), "problems": {name: jobs.problem_of(name) for name in (*FACE_WORK, motion_film.FILM)}},
            action_fn=lambda action, payload, sd: _run_tool_action(action, payload, sd or _STATE),
            guide=GUIDES / "motion-studio.md",
            agent_operations=("video-to-motion", "text-to-motion", "procedural-motion", "motion-piece", motion_cloth.CLOTH, "text-to-image", "image-to-video", *FACE_WORK),
            agent_actions={
                "motion_lab": jobs.AgentAction(
                    "локальные инструменты движения, контактов и лица, без путей к файлам",
                    fields={"kind": "catalog, ardy, gnm, handhold, intent-demo, transition или foot", "path": "запись поз в проекте",
                            "actor": "персонаж записи", "channel": "имя и вид канала", "fromFrame": "первый кадр", "toFrame": "последний кадр",
                            "protectedFrames": "кадры, которые должны остаться границами фаз",
                            "floor": "мировая координата пола в метрах", "prompt": "описание движения ARDY", "frames": "30–300 при 30 кадрах/с",
                            "seed": "номер варианта", "constraints": "ограничения ARDY SOMA30", "track": "коэффициенты gnm-expression/1",
                            "targets": "карта каналов OpenXR в имена рига", "hand": "встроенный GLB в base64", "item": "GLB предмета в base64",
                            "grip": "три доли габаритов предмета"}),
                "pose_logs": jobs.AgentAction(
                    "записи поз из Unity: список безопасных файлов или каналы и один выбранный кадр",
                    fields={"path": "путь pose_*.json внутри docs/media/poses (без path — список)", "frame": "необязательный номер кадра, когда задан path"}),
                "video_recipes": jobs.AgentAction(
                    "рецепты роликов проекта: какие движения можно снять, в каких ракурсах, стилях и с какой разметкой",
                    fields=_RECIPE_FILES),
                "video_recipe_prompt": jobs.AgentAction(
                    "готовое описание ролика (prompt) по выбранному рецепту и раскладка кадра",
                    fields={**_RECIPE_FILES, "options": "выбор из ответа video_recipes, объект: actionId (templates), layoutId "
                            "(layouts), style, guide, audio, voice, start, idle, recipeId (atlas.entries) и recipeMode "
                            "(recipe_modes), duration (секунды), detail (своё уточнение движения); чего нет — как в каталоге"}),
                "name_bones": jobs.AgentAction(
                    "назвать кости модели, если по именам и строению они узнаны неверно; пустой bones возвращает узнанное",
                    fields={"character": "модель: «product:путь.glb»", "bones": "объект: имя кости по стандарту VRM → имя кости в модели, {\"leftHand\": \"bone_15\"}"}),
                "animators": jobs.AgentAction("аниматоры игры в проекте: путь каждого для операции motion-animator и сколько в нём состояний"),
                "library_clips": jobs.AgentAction("клипы внутри файла библиотеки движений",
                                                  fields={"file": "имя файла из библиотеки движений"}),
                "atlas_find": jobs.AgentAction("поиск в атласе движений владельца: какие движения бывают, когда нужны и из чего состоят",
                                               fields={"query": "слова для поиска: «ходьба», «сесть стул»"}),
                "atlas_card": jobs.AgentAction("карточка движения из атласа целиком: условия, как устроено, из каких частей, что до и после",
                                               fields={"book": "book из ответа atlas_find", "id": "id из ответа atlas_find"}),
            },
        )
    )

    motion_carry.register(lambda: _STATE)
    motion_film.register(lambda: _STATE)
    motion_animator.register(lambda: _STATE)
    rig_seat.register(lambda: _STATE)

    # the motion generators are engines of the slots video-to-motion and text-to-motion; the pack also holds
    # «Текст → видео → движение» and other chains of steps with the owner's gates (V-85)
    if _STATE is not None:  # the import-time call must not drop the state another extension set
        engines.configure(_STATE)
    for executor in [*engine_exec.executors(_run_worker, lambda: _STATE),
                     unimate_exec.executor(_run_worker, lambda: _STATE), motion_piece.executor(lambda: _STATE), motion_cloth.executor(lambda: _STATE)]:
        engines.register_executor(executor)
    pipelines.register_pack(Path(__file__).resolve().parents[1] / "motion_studio" / "pack")
    return operations


configure(None)
