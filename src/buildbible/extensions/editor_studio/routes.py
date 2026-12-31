"""Projection operations with bounded input and a single Studio process."""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from ...onboarding import jobs
from ...storage.safe_io import safe_resolve_path

_LIMIT = 256 << 20
_SERIAL = Lock()
_BINARY = "application/octet-stream"
_FILES = {"candidate.glb", "receipt.json", "mask.png", "strength.png", "base.png", "orm.png", "normal.png", "emission.png"}


def _parts(data, count):
    sizes = struct.unpack_from(f"<{count}I", data)
    start = count * 4
    if not all(sizes) or sum(sizes) + start != len(data):
        raise ValueError("Размеры частей не совпадают с длиной пакета.")
    for size in sizes:
        yield data[start:start + size]
        start += size


def _glb(data, headers, compose):
    from . import projection_receipt as receipt
    index = headers.get("x-projection-material")
    if index is not None and not re.fullmatch(r"[0-9]{1,9}", index):
        raise ValueError("Проверь номер материала.")
    with tempfile.TemporaryDirectory(prefix="bb-projection-") as work:
        if compose:
            source, before, after, mask = _parts(data, 4)
            src_hash = hashlib.sha256(source).hexdigest()
            mask_hash = hashlib.sha256(mask).hexdigest()
            if index is None or headers.get("x-projection-source") != src_hash or headers.get("x-projection-mask") != mask_hash:
                raise ValueError("Модель или маска изменилась. Выбери материал заново.")
            model, report = receipt.compose_material(source, before, after, mask, int(index), src_hash, mask_hash, work)
            extra = {"X-PBR-Receipt": json.dumps(report, ensure_ascii=True, separators=(",", ":"))}
        else:
            folder = Path(work)
            for name, part in zip(("source.glb", "atlas_before.png", "atlas_after.png"), _parts(data, 3)):
                (folder / name).write_bytes(part)
            source = folder / "source.glb"
            count = len(receipt.glb_read(source)[0].get("materials", []))
            if (index is None and count != 1) or int(index or 0) >= count:
                raise ValueError("Выбери материал исходной модели.")
            (folder / "operations.json").write_text("[]", encoding="utf-8")
            report = receipt.export_job(source, folder, "candidate.glb", {
                "protectedRegions": [], "maxChangedFraction": 1.0, "materialIndex": int(index or 0)})
            model = (folder / "candidate.glb").read_bytes()
            extra = {"X-Changed-Texels": str(report["atlasChangedTexels"])}
        return Response(model, media_type="model/gltf-binary", headers=extra)


def _unwrap(data):
    import numpy as np
    magic, mode, count, size, padding, scale, flags, steps = struct.unpack_from("<4s4If2I", data)
    if (magic != b"XCL1" or mode > 1 or not 1 <= count <= 256 or size > 8192 or padding > 128
            or not math.isfinite(scale) or not 0 <= scale <= 65536 or flags > 15 or steps > 16):
        raise ValueError("Проверь настройки UV.")
    offset = 32
    for _ in range(count):
        verts, indices, normals, uv = struct.unpack_from("<4I", data, offset)
        offset += 16
        if not (0 < verts <= 3_000_000 and 0 < indices <= 9_000_000 and indices % 3 == 0
                and normals <= 1 and mode <= uv <= 1):
            raise ValueError("Неполная сетка для развёртки.")
        n = verts * (3 + normals * 3 + uv * 2)
        if not np.isfinite(np.frombuffer(data, "<f4", n, offset)).all():
            raise ValueError("Повреждены координаты вершин.")
        offset += 4 * n
        if np.frombuffer(data, "<u4", indices, offset).max() >= verts:
            raise ValueError("Повреждены индексы сетки.")
        offset += 4 * indices
    if offset != len(data):
        raise ValueError("Неверная длина сетки.")
    exe = Path(__file__).parent / "unwrapper" / ("xatlas_cli.exe" if os.name == "nt" else "xatlas_cli")
    if not exe.is_file():
        raise ValueError("Для xatlas один раз выполни python tools/build_editor_uv.py или выбери другой способ.")
    with tempfile.TemporaryDirectory(prefix="bb-uv-") as tmp:
        (Path(tmp) / "in.bin").write_bytes(data)
        try:
            result = jobs.run_program([str(exe.resolve()), "in.bin", "out.bin"], cwd=Path(tmp), timeout=180)
        except TimeoutError as exc:
            raise subprocess.TimeoutExpired([str(exe.resolve()), "in.bin", "out.bin"], 180) from exc
        if result.code:
            raise subprocess.CalledProcessError(result.code, [str(exe.resolve()), "in.bin", "out.bin"])
        result = (Path(tmp) / "out.bin").read_bytes()
        if not result.startswith(b"XOU1"):
            raise ValueError("Не удалось разложить UV.")
        return result


def _work(op, body, request, companion):
    if op in ("material-compose", "export-glb"):
        return _glb(body, request.headers, op == "material-compose")
    if op == "material-rebuild":
        from .material_rebuild import RebuildRecipe, rebuild_material
        size, = struct.unpack_from("<I", body)
        if not 0 < size < min(len(body) - 4, 4 << 20):
            raise ValueError("Проверь длину рецепта.")
        recipe = RebuildRecipe.model_validate_json(body[4:4 + size])
        project = request.query_params.get("project", "")
        if not project:
            raise ValueError("Сначала выбери проект для результата.")
        root = companion(project)
        run = uuid4().hex
        folder = safe_resolve_path(root, f"workbench/projection/{run}")
        report = rebuild_material(body[4 + size:], recipe, folder)
        return JSONResponse({"runId": run, "directory": f"/api/editor/projection/results/{project}/{run}",
                             **report}, status_code=201)
    if op == "upscale":
        from PIL import Image
        size = int(request.query_params.get("target", "4096"))
        if size not in (512, 1024, 2048, 4096, 8192):
            raise ValueError("Недопустимый размер атласа.")
        out = io.BytesIO()
        with Image.open(io.BytesIO(body), formats=["PNG"]) as image:
            if max(image.size) > 8192 or image.width != image.height:
                raise ValueError("Нужен квадратный атлас до 8192 пикселей.")
            image.resize((size, size), Image.Resampling.LANCZOS).save(out, format="PNG")
        return Response(out.getvalue(), media_type="image/png", headers={"X-Tiles": "1"})
    if op == "picture":
        from .picture_tools import run
        return run(json.loads(body))
    if op == "uv":
        return Response(_unwrap(body), media_type=_BINARY)
    if op == "flatten":
        from .uv_flatten import serve
    else:
        from .relief_fit import serve
    return Response(serve(body), media_type=_BINARY)


def create_router(companion):
    router = APIRouter(prefix="/projection")

    @router.get("/results/{project}/{run}/{name}")
    def result(project: str, run: str, name: str):
        if not re.fullmatch("[a-f0-9]{32}", run) or name not in _FILES:
            raise HTTPException(404)
        root = companion(project)
        path = safe_resolve_path(root, f"workbench/projection/{run}/{name}")
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers={"Cache-Control": "no-store"})

    @router.post("/{op}")
    async def compute(op: str, request: Request):
        if op not in {"uv", "picture", "flatten", "relief", "upscale", "material-compose", "material-rebuild", "export-glb"}:
            raise HTTPException(404)
        if not _SERIAL.acquire(blocking=False):
            return JSONResponse({"error": "Дождись завершения текущего расчёта."}, status_code=409)
        try:
            data = bytearray()
            async for chunk in request.stream():
                if len(data) + len(chunk) > _LIMIT:
                    return JSONResponse({"error": "Размер пакета превышает 256 МБ."}, status_code=413)
                data.extend(chunk)
            return await run_in_threadpool(_work, op, bytes(data), request, companion)
        except ImportError:
            return JSONResponse({"error": "Нужны зависимости редакторов BuildBible [workbench]."}, status_code=503)
        except (OSError, KeyError, TypeError, IndexError, struct.error, subprocess.SubprocessError, OverflowError):
            return JSONResponse({"error": "Не удалось обработать модель или карты. Проверь исходники."}, status_code=400)
        except ValueError as exc:
            return JSONResponse({"error": str(exc).partition("\n")[0][:240] or "Проверь параметры."}, status_code=400)
        finally:
            _SERIAL.release()

    return router
