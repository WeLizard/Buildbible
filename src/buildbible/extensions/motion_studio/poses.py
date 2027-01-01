"""A character looked over by a program before a person does (V-143). ``prove`` bends a skeleton into poses and tells what the skin does,
``tried`` gives it movements and tells how it goes. The figures are counted by ``poses_cli.mjs`` and ``moves_cli.mjs`` in Node, here their
pictures get their colours.

``prove`` writes into ``out``: ``report.json`` (the findings, with the size of a tile and which pose stands in which column), ``poses.json``
(how every bone stands in each pose) and ``sheet.png``: a column a pose, from half a turn above and from the side below.
``tried``: ``moves.glb`` (the character with its movements), ``report.json`` and ``sheet.jpg``: a row a movement, its moments from left to right."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

from . import take_sheet

HOME = Path(__file__).resolve().parent
FIGURES = HOME / "ui" / "figures"
TILE = (220, 300)
# movements a character may borrow: of which figure, and what each is called for a game and on the screen
LENT = {"man": ("Мужчина", (("Покой", "Idle", "Покой"), ("Шаг", "Walk", "Шаг"), ("Бег", "Run", "Бег"))),
        "woman": ("Женщина", (("Покой", "Idle", "Покой"), ("Шаг", "Walk", "Шаг"), ("Бег", "Run", "Бег"))),
        "fox": ("Зверь на двух ногах", (("Покой", "Idle", "Покой"), ("Шаг", "Walk", "Шаг"), ("Бег", "Run", "Бег"))),
        "dog": ("Зверь на четырёх лапах", (("Покой", "Idle", "Покой"), ("Шаг", "Walk", "Шаг"), ("Рысь", "Trot", "Рысь")))}


def _count(script: str, work: Path, request: Dict[str, Any], node: str, run: Callable[[List[str]], None]) -> Tuple[dict, dict]:
    """``run`` starts a command and raises when it fails. The report and how the pictures stand."""
    (work / "request.json").write_text(json.dumps({**request, "out": str(work), "tile": list(TILE)}), encoding="utf-8")
    run([node, str(HOME / script), str(work / "request.json")])
    report, sheet = (json.loads((work / f"{name}.json").read_text(encoding="utf-8")) for name in ("report", "sheet"))
    return report, sheet


def _page(work: Path, sheet: dict, model: Path, columns: int, rows: int, down: bool) -> Image.Image:
    """The pictures on one sheet; ``down``: they go down a column first."""
    wide, high, sharp = sheet["wide"], sheet["high"], sheet["sharp"]
    paint = take_sheet.Paint(sheet["materials"], [(model, [model.parent])])
    page = Image.new("RGB", (TILE[0] * columns, TILE[1] * rows), take_sheet.ROOM)
    for i, one in enumerate(np.fromfile(work / "pictures.bin", dtype=np.float32).reshape(-1, high, wide, 4)):
        number = one[..., 0].astype(np.uint8)
        here = number.ravel() > 0
        x, y = (i // rows, i % rows) if down else (i % columns, i // columns)
        page.paste(take_sheet._coloured(number, one[..., 1].ravel()[here], one[..., 2:].reshape(-1, 2)[here], paint, sharp), (x * TILE[0], y * TILE[1]))
    return page


def _told(out: Path, report: dict) -> dict:
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def prove(model: Path, out: Path, node: str, run: Callable[[List[str]], None]) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bb-poses-") as tmp:
        work = Path(tmp)
        report, sheet = _count("poses_cli.mjs", work, {"model": str(model)}, node, run)
        _page(work, sheet, model, len(sheet["poses"]), sheet["rows"], True).save(out / "sheet.png", optimize=True)
        (out / "poses.json").write_bytes((work / "poses.json").read_bytes())
    return _told(out, {**report, "sheet": {"tile": list(TILE), "rows": sheet["rows"], "poses": sheet["poses"]}})


def tried(model: Path, out: Path, node: str, run: Callable[[List[str]], None], lend: str = "auto", motions: Sequence[Path] = (), progress: Optional[Callable[[float, str], None]] = None, joints: Optional[dict] = None) -> dict:
    """``lend``: whose movements the character takes, ``auto`` — by its body and only when it has none of its own; ``motions``: files with others;
    ``joints``: how its joints bend (``character_rules.joints_of``)."""
    out.mkdir(parents=True, exist_ok=True)
    sets = {k: {"title": title, "path": str(FIGURES / f"{k}.glb"), "clips": clips} for k, (title, clips) in LENT.items()}
    with tempfile.TemporaryDirectory(prefix="bb-moves-") as tmp:
        work = Path(tmp)
        report, sheet = _count("moves_cli.mjs", work, {"model": str(model), "glb": str(out / "moves.glb"), "lend": lend, "sets": sets, "motions": [str(m) for m in motions], **(joints or {})}, node, run)
        if progress:
            progress(0.93, "Собираю лист кадров")
        _page(work, sheet, model, sheet["columns"], sheet["rows"], False).save(out / "sheet.jpg", quality=90)
    return _told(out, {**report, "sheet": {"tile": list(TILE), "columns": sheet["columns"], "clips": sheet["clips"]}})
