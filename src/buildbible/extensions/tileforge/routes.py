"""Native BuildBible routes for the TileForge editor.

TileForge's numerical modules are imported inside the requested operations so
opening the editor and listing recipes does not load NumPy, SciPy or Pillow.
"""
from __future__ import annotations

from base64 import b64decode
from binascii import Error as Base64Error
from contextlib import contextmanager
import io
import json
import re
import threading
import uuid
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

EXTENSION_ROOT = Path(__file__).resolve().parent
RECIPE_DIR = EXTENSION_ROOT / "forge" / "recipes"
MAX_UPLOAD = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 32_000_000
MAX_HEIGHT_BYTES = 34 * 1024 * 1024  # 4096 × 4096 × 16 bits plus PNG overhead
_RECIPE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


# All routers share the numerical modules, so the project and caches must share the same lock.
_RENDER_LOCK = threading.Lock()


@contextmanager
def _rendering(project):
    from .forge import escherize, fields, geom, mosaic, periodic, shade, wfc
    with _RENDER_LOCK:
        periodic.PROJECT = str(project) if project else None
        try:
            yield
        finally:
            periodic.PROJECT = None
            periodic._RGB_CACHE.clear()
            for cache in (shade._noise, fields.perlin, fields.worley, fields.fourier, fields.gray_scott,
                          fields.lsystem_segments, mosaic._flow_field, mosaic.seeds, wfc.run, escherize.fit,
                          escherize.cell, geom.archimedean, geom.laves, geom.supercell, geom.escher,
                          geom.escher_cell, geom.multigrid):
                cache.cache_clear()


def create_router(companion: Callable[[str], Path]) -> APIRouter:
    """Create the lazily mounted /api/editor/tileforge router.

    ``companion`` is the connected_routes ``_companion(proj_service, id)``
    closure. Project roots are resolved only for requests that include an ID.
    """
    router = APIRouter(prefix="/tileforge", tags=["TileForge"])

    def project_dir(project_id: Optional[str]) -> Optional[Path]:
        if not project_id:
            return None
        root = Path(companion(project_id)).resolve()
        if not root.is_dir():
            raise HTTPException(404, "Папка проекта недоступна")
        return root

    def inside_project(project: Path, *parts: str) -> Path:
        cursor = project
        for part in parts:
            cursor = cursor / part
            if cursor.is_symlink():
                raise HTTPException(400, "Папки и файлы TileForge не должны быть ссылками")
        target = cursor.resolve()
        if target != project and project not in target.parents:
            raise HTTPException(400, "Путь TileForge выходит за пределы папки спутника")
        return target

    def clean_recipe(value: Any) -> Dict[str, Any]:
        if not isinstance(value, dict):
            raise HTTPException(400, "Нужен рецепт TileForge")
        result = dict(value)
        name = _recipe_name(result.get("name", "material"))
        result["name"] = name
        for key in ("picture", "source"):
            raw = result.get(key)
            if raw in (None, ""):
                continue
            if not isinstance(raw, str) or "\\" in raw or "\x00" in raw:
                raise HTTPException(400, "Картинка должна лежать в папке проекта")
            rel = PurePosixPath(raw)
            if not rel.parts or rel.is_absolute() or any(part in ("", ".", "..") for part in rel.parts) or ":" in rel.parts[0]:
                raise HTTPException(400, "Картинка должна лежать в папке проекта")
            allowed_sample = rel.parts in {
                ("forge", "samples", "grass.jpg"),
                ("forge", "samples", "gravel.jpg"),
                ("forge", "samples", "landscape.jpg"),
            }
            allowed_upload = len(rel.parts) == 3 and rel.parts[:2] == ("tileforge", "inputs") and bool(
                re.fullmatch(r"[A-Za-z0-9_-]{1,60}\.png", rel.parts[2])
            )
            if not (allowed_sample or allowed_upload):
                raise HTTPException(400, "Картинка должна быть загружена в TileForge или входить в набор образцов")
            result[key] = rel.as_posix()
        return result

    def _recipe_name(value: Any) -> str:
        if not isinstance(value, str) or not _RECIPE_NAME.fullmatch(value):
            raise HTTPException(400, "Имя рецепта: латинские буквы, цифры, дефис или подчёркивание")
        return value

    def recipe_path(name: str, project: Optional[Path]) -> Optional[Path]:
        safe = _recipe_name(name)
        if project is not None:
            user = inside_project(project, "tileforge", "recipes", f"{safe}.json")
            if user.is_file() and not user.is_symlink():
                return user
        bundled = RECIPE_DIR / f"{safe}.json"
        if bundled.is_symlink():
            raise HTTPException(400, "Встроенный рецепт не должен быть ссылкой")
        return bundled if bundled.is_file() else None

    def recipes(project: Optional[Path]) -> list[dict[str, str]]:
        found: dict[str, dict[str, str]] = {}
        folders = [(RECIPE_DIR, "Мои рецепты")]
        if project is not None:
            folders.append((inside_project(project, "tileforge", "recipes"), "Мои рецепты проекта"))
        for folder, default_group in folders:
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.json"), key=lambda p: p.name.casefold()):
                if path.is_symlink() or not _RECIPE_NAME.fullmatch(path.stem):
                    continue
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                found[path.stem] = {"name": path.stem,
                                    "title": str(data.get("title") or ""),
                                    "group": str(data.get("group") or default_group)}
        return list(found.values())

    def recipe_from(name: str, project: Optional[Path]) -> Dict[str, Any]:
        if name.startswith("new:"):
            layout = name[4:]
            if not re.fullmatch(r"[a-z0-9_-]{1,40}", layout):
                raise HTTPException(400, "Неизвестный тип каркаса")
            try:
                from .forge import shade
            except ModuleNotFoundError as exc:
                raise HTTPException(503, "Для TileForge нужны зависимости набора workbench") from exc
            if layout not in shade.LAYOUT_TITLES:
                raise HTTPException(404, "Неизвестный тип каркаса")
            return shade.defaults(layout)
        path = recipe_path(name, project)
        if path is None:
            raise HTTPException(404, "Рецепт не найден")
        try:
            return clean_recipe(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            raise HTTPException(400, "Рецепт повреждён") from exc

    @router.get("/schema")
    def get_schema(project_id: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        project = project_dir(project_id)
        try:
            from .forge import shade
        except ModuleNotFoundError as exc:
            raise HTTPException(503, "Для TileForge нужны зависимости набора workbench") from exc
        return {"schema": shade.schema(), "recipes": recipes(project)}

    @router.get("/recipe")
    def get_recipe(name: str, project_id: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        return recipe_from(name, project_dir(project_id))

    @router.get("/source")
    def get_source(src: str, project_id: Optional[str] = Query(default=None)) -> Response:
        if "\\" in src or "\x00" in src:
            raise HTTPException(400, "Неверный путь к картинке")
        rel = PurePosixPath(src)
        if not rel.parts or rel.is_absolute() or any(part in ("", ".", "..") for part in rel.parts) or ":" in rel.parts[0]:
            raise HTTPException(400, "Неверный путь к картинке")
        sample = rel.parts in {
            ("forge", "samples", "grass.jpg"),
            ("forge", "samples", "gravel.jpg"),
            ("forge", "samples", "landscape.jpg"),
        }
        uploaded = len(rel.parts) == 3 and rel.parts[:2] == ("tileforge", "inputs") and bool(
            re.fullmatch(r"[A-Za-z0-9_-]{1,60}\.png", rel.parts[2])
        )
        if not (sample or uploaded):
            raise HTTPException(400, "Картинка должна быть образцом TileForge или загруженным файлом")
        project = project_dir(project_id)
        candidate = None
        if uploaded and project is not None:
            resolved = inside_project(project, *rel.parts)
            if resolved.is_file():
                candidate = resolved
        elif sample:
            bundled_root = EXTENSION_ROOT.resolve()
            resolved = bundled_root.joinpath(*rel.parts)
            if resolved.is_symlink():
                raise HTTPException(400, "Встроенный образец не должен быть ссылкой")
            resolved = resolved.resolve()
            if resolved.is_file() and bundled_root in resolved.parents:
                candidate = resolved
        if candidate is None:
            raise HTTPException(404, "Картинка не найдена")
        if candidate.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise HTTPException(415, "Поддерживаются PNG, JPG и WebP")
        return FileResponse(candidate, headers={"Cache-Control": "no-store"})

    @router.post("/upload")
    async def upload(request: Request, project_id: Optional[str] = Query(default=None), name: str = Query(default="image.png")) -> Dict[str, Any]:
        project = project_dir(project_id)
        if project is None:
            raise HTTPException(400, "Выбери проект, чтобы сохранить картинку")
        chunks = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > MAX_UPLOAD:
                raise HTTPException(413, "Картинка пуста или больше 20 МБ")
            chunks.append(chunk)
        raw = b"".join(chunks)
        if not raw or len(raw) > MAX_UPLOAD:
            raise HTTPException(413, "Картинка пуста или больше 20 МБ")
        return await run_in_threadpool(store_image, project, name, raw)

    def store_image(project: Path, name: str, raw: bytes) -> Dict[str, Any]:
        try:
            from PIL import Image, ImageOps
            with Image.open(io.BytesIO(raw)) as opened:
                if opened.width * opened.height > MAX_IMAGE_PIXELS:
                    raise HTTPException(413, "Картинка больше 32 мегапикселей")
                image = ImageOps.exif_transpose(opened).convert("RGB")
                image.load()
        except HTTPException:
            raise
        except ModuleNotFoundError as exc:
            raise HTTPException(503, "Для загрузки картинок нужна библиотека Pillow") from exc
        except Exception as exc:
            raise HTTPException(415, "Файл не является поддерживаемой картинкой") from exc
        stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(name).stem)[:60].strip("_") or "image"
        folder = inside_project(project, "tileforge", "inputs")
        folder.mkdir(parents=True, exist_ok=True)
        # Keep the suffix within the very same limit that source() and clean_recipe() accept.
        # Exclusive creation also protects simultaneous drops and existing links.
        for counter in range(1, 10001):
            suffix = "" if counter == 1 else f"-{counter}"
            chosen = f"{stem[:60-len(suffix)]}{suffix}.png"
            try:
                output = (folder / chosen).open("xb")
            except FileExistsError:
                continue
            with output:
                image.save(output, "PNG", optimize=False)
            break
        else:
            raise HTTPException(409, "Выбери другое имя картинки")
        return {"picture": f"tileforge/inputs/{chosen}", "size": [image.width, image.height]}

    @router.post("/render")
    def render(payload: Dict[str, Any] = Body(...), project_id: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        project = project_dir(project_id)
        recipe = clean_recipe(payload.get("recipe"))
        size = int(payload.get("size", 512))
        if size not in {256, 512, 1024}:
            raise HTTPException(400, "Предпросмотр: выбери 256, 512 или 1024")
        height_bits = payload.get("height_bits", 8)
        if type(height_bits) is not int or height_bits not in {8, 16}:
            raise HTTPException(400, "Карта высот: выбери 8 или 16 бит")
        try:
            from .forge import export
        except ModuleNotFoundError as exc:
            raise HTTPException(503, "Для TileForge нужны зависимости набора workbench") from exc
        with _rendering(project):
            try:
                return export.preview(recipe, size, height_bits=height_bits)
            except Exception as exc:
                raise HTTPException(400, f"Не удалось собрать предпросмотр: {exc}") from exc

    @router.post("/save")
    def save(payload: Dict[str, Any] = Body(...), project_id: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        project = project_dir(project_id)
        if project is None:
            raise HTTPException(400, "Выбери проект, чтобы сохранить рецепт")
        recipe = clean_recipe(payload.get("recipe"))
        folder = inside_project(project, "tileforge", "recipes")
        folder.mkdir(parents=True, exist_ok=True)
        path = inside_project(project, "tileforge", "recipes", f"{recipe['name']}.json")
        path.write_text(json.dumps(recipe, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return {"saved": recipe["name"], "recipes": recipes(project)}

    @router.post("/build")
    def build(payload: Dict[str, Any] = Body(...), project_id: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        project = project_dir(project_id)
        if project is None:
            raise HTTPException(400, "Выбери проект, чтобы сохранить сборку")
        recipe = clean_recipe(payload.get("recipe"))
        size = int(payload.get("size", 2048))
        if size not in {512, 1024, 2048, 4096}:
            raise HTTPException(400, "Размер сборки должен быть 512, 1K, 2K или 4K")
        height_png = payload.get("height_png")
        if height_png is not None:
            if not isinstance(height_png, str) or len(height_png) > 4 * ((MAX_HEIGHT_BYTES + 2) // 3):
                raise HTTPException(400, "Размер карты высот превышает допустимый")
            try:
                height_png = b64decode(height_png, validate=True)
            except (Base64Error, ValueError) as exc:
                raise HTTPException(400, "Не удалось прочитать карту высот") from exc
        try:
            from .forge import export
        except ModuleNotFoundError as exc:
            raise HTTPException(503, "Для TileForge нужны зависимости набора workbench") from exc
        token = uuid.uuid4().hex
        with _rendering(project):
            try:
                height = export.read_height(height_png, size) if height_png is not None else None
            except (ValueError, OSError) as exc:
                raise HTTPException(400, "Для сборки нужна серая карта высот PNG 16 бит до 4096 × 4096") from exc
            try:
                output = inside_project(project, "tileforge", "builds")
                output.mkdir(parents=True, exist_ok=True)
                output = inside_project(project, "tileforge", "builds")
                run_dir = inside_project(project, "tileforge", "builds", token)
                run_dir.mkdir(exist_ok=False)
                report = export.build(recipe, str(run_dir), size, height=height)
            except Exception as exc:
                raise HTTPException(400, f"Не удалось собрать материал: {exc}") from exc
        artifact_path = Path(report["zip"]).resolve()
        if run_dir != artifact_path.parent and run_dir not in artifact_path.parents:
            raise HTTPException(500, "TileForge вернул файл вне папки сборки")
        return {"name": report["name"], "size": report["size"], "seconds": report["seconds"],
                "seam": report["seam"], "zip": f"/api/editor/tileforge/artifact/{token}"}

    @router.get("/artifact/{token}")
    def artifact(token: str, project_id: str = Query(...)) -> FileResponse:
        project = project_dir(project_id)
        if project is None or not re.fullmatch(r"[a-f0-9]{32}", token):
            raise HTTPException(404, "Сборка не найдена")
        # A build contains a single named material. Revalidate it after restarts, too.
        run = inside_project(project, "tileforge", "builds", token)
        if not run.is_dir():
            raise HTTPException(404, "Сборка не найдена")
        names = [entry.name for entry in run.iterdir() if _RECIPE_NAME.fullmatch(entry.name) and entry.is_dir()]
        if len(names) != 1:
            raise HTTPException(404, "Сборка не найдена")
        path = inside_project(project, "tileforge", "builds", token, names[0], f"pbrgen_{names[0]}.zip")
        if not path.is_file():
            raise HTTPException(404, "Сборка не найдена")
        return FileResponse(path, filename=path.name, media_type="application/zip")

    return router
