"""«Проверка модели»: the project's models against its own rules.

The page (``mesh_check/ui``) lists the objects of the project with their models: the polygon budget of each object's
kind from the project's rules file, the count of each model against it, the model's size against its card and the
PBR maps beside it sorted into slots. «Замер моделей» (``mesh-measure``) has Blender count the models; it reads the
project and writes only the companion. Ported from the game project's studio on 2026-12-20 (V-116, item 9).
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs
from .folders import GUIDES, inside, project_folders, project_path

TOOL = "mesh-check"
MEASURE = "mesh-measure"
UI_DIR = Path(__file__).resolve().parents[1] / "mesh_check" / "ui"

MOST_MESH = 64_000_000   # a million triangles in base64

_STATE: Optional[Path] = None


class MeasureParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    paths: str = Field(default="", max_length=200_000, title="Модели",
                       description="пути от корня проекта, по одному в строке; пусто — все модели из папок проверки")
    only_new: bool = Field(default=True, title="Только незамеренные и изменённые")


def _blender() -> Optional[Path]:
    from ..motion_studio import providers

    return providers.resolve_blender(_STATE)


def _problem() -> Optional[str]:
    return None if _blender() else "Не найден Blender: укажите его в настройках программ BuildBible"


def _measure(inputs: Dict[str, Path], params: MeasureParams, out: Path) -> Dict[str, Path]:
    from ..mesh_check import measure

    companion = jobs.current_companion()
    product = jobs.product_of(companion) if companion else None
    if companion is None or product is None:
        raise ValueError("Замер идёт только в подключённом проекте")
    blender = _blender()
    if not blender:
        raise ValueError(_problem())
    me = jobs.current_job()
    running = [j["id"] for j in jobs.list_jobs(companion, 20, operation=MEASURE)
               if j["id"] != me and j["status"] in ("queued", "running")]
    if running:  # two Blenders on the same files only load the machine twice
        raise ValueError(f"Замер этого проекта уже идёт (задание {running[0]}): дождитесь его или остановите")
    files = measure.wanted(product, companion, params.paths, params.only_new)
    if not files:
        out.joinpath("measures.json").write_text('{"files": 0, "entries": {}}\n', encoding="utf-8")
        jobs.report_progress(1.0, "Готово: все модели уже замерены")
        return {"report": out / "measures.json"}
    jobs.report_progress(0.02, f"Моделей к замеру: {len(files)}")
    return measure.run(product, companion, files, str(blender), out)


def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    from ..mesh_check import inspect, models
    from .models import open_card_model

    payload = payload if isinstance(payload, dict) else {}
    product, companion = project_folders(state_dir if state_dir is not None else _STATE, payload.get("project"))
    if name == "open_package":
        exact = open_card_model(companion, payload, TOOL)
        if exact.get("root") == "product":
            from ...onboarding import dossier_resources
            card = dossier_resources.detail(companion, exact["thing"])
            exact["title"] = card.get("name") or exact["name"]
            exact["kind"] = card.get("kind") or (card.get("template") or {}).get("kind") or ""
            exact["package_roles"] = []
        exact["checks"] = _package_checks(product, companion, exact)
        return exact
    if name == "overview":
        return {**models.overview(product, companion), "said": inspect.counts(companion)}
    if name == "settings":
        return models.save_settings(product, companion, {k: v for k, v in payload.items() if k != "project"})
    path = payload.get("path")
    if name == "look":
        return inspect.read(product, companion, path)
    if name == "mark":
        return inspect.mark(product, companion, path, payload.get("mark"), payload.get("picture"))
    if name == "unmark":
        return inspect.unmark(product, companion, path, payload.get("id"))
    if name == "answer":
        return inspect.answer(product, companion, path, payload.get("n"), payload.get("text"), f"agent:{payload.get('author') or 'агент'}")
    if name == "seams":
        return inspect.seams(product, companion, path, payload.get("own"), payload.get("gone"), payload.get("version"), payload.get("bare"), payload.get("stamp"))
    if name == "flatten":
        return {"flat": _flat(payload.get("mesh"))}
    raise ValueError(f"Неизвестное действие: {name}")


def _package_checks(product: Path, companion: Path, exact: Dict[str, Any]) -> Dict[str, Any]:
    """Apply the existing light polygon-budget and map-coverage checks to one accepted GLB."""
    from ..mesh_check import budget, materials, models

    geometry = exact.get("geometry") or {}
    dimensions = (geometry.get("bounds") or {}).get("size")
    measures = {"meshes": geometry.get("meshes"), "triangles": geometry.get("triangles"),
                "faces": geometry.get("triangles"), "dimensions": dimensions}
    try:
        settings = models.load_settings(companion)
        rules_path, _ = models._places(product, settings, budgeted=True)
        if not rules_path:
            budget_check = {"state": "unavailable", "reason": "Файл правил бюджета в проекте не найден"}
        else:
            rules = budget.load(inside(product, project_path(rules_path)))
            tier = budget.choose(rules, settings["kinds"], exact.get("kind") or "", exact.get("role") or "", model_size=dimensions)
            budget_check = {**budget.verdict(tier, rules["counts"], measures, triangles_only=True),
                            "unit": rules["unit"], "tier": tier.get("label"), "reason": tier.get("why")}
    except (OSError, ValueError) as exc:
        budget_check = {"state": "unavailable", "reason": str(exc)}
    slots = {role[5:]: True for role in exact.get("package_roles", [])
             if isinstance(role, str) and role.startswith("maps.")}
    maps = materials.coverage(slots)
    return {"budget": budget_check, "package_maps": {"roles": sorted(f"maps.{slot}" for slot in slots), **maps},
            "not_checked": ["Габарит GLB к размеру из карточки", "Карты и правила PBR в папке проекта", "Замер Blender и UV"]}


def _flat(mesh: Any) -> str:
    """Pieces of a mesh laid flat for the screen, which cuts a model by its seams; base64 there and back. Nothing is read or written."""
    if not isinstance(mesh, str) or len(mesh) > MOST_MESH:
        raise ValueError("Кусок сетки не пришёл" if not isinstance(mesh, str) else "Кусок слишком большой: разрежьте модель на части помельче")
    try:
        from ..mesh_check import flatten
    except ImportError as e:
        raise ValueError(f"На этом компьютере нет пакета {e.name}: без него развёртку не посчитать. Он ставится вместе с BuildBible с дополнением workbench") from None
    body = base64.b64decode(mesh, validate=True)
    if len(body) < 12:
        raise ValueError("Кусок сетки пришёл пустым")
    return base64.b64encode(flatten.serve(body)).decode("ascii")


def look_view(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    from ..mesh_check import inspect

    companion = project_folders(_STATE, asked.get("project"))[1]
    return inspect.for_agent(companion, answer)


def overview_view(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """For an agent: the objects with something wrong in a line each; a folder or a model in full when it is named; by a
    word — where the models of an object lie."""
    path, word = str(asked.get("path") or "").replace("\\", "/").strip("/"), str(asked.get("q") or "").strip().casefold()
    common = {k: answer[k] for k in ("rules", "roots", "counts")}
    said = {model: f"исправить: {n['fix']}, ждут владельца: {n['check']}, швов: {n['seams']}" for model, n in (answer.get("said") or {}).items() if n["fix"] or n["seams"]}
    if said:
        common["said_on_models"] = {"about": "пометки владельца на самих моделях: прочитай их действием look", "models": said}
    if path:
        found = [{**obj, "models": models} for obj in answer["objects"]
                 if (models := [m for m in obj["models"] if m["path"] == path or m["path"].startswith(path + "/")])]
        if not found:
            raise ValueError(f"Моделей в «{path}» нет. Путь — от корня проекта, папки моделей: {', '.join(answer['roots'])}")
        return {**common, "objects": found}
    if word:
        found = [{"name": obj["name"], "kind": obj.get("kind"), "models": [m["path"] for m in obj["models"]]} for obj in answer["objects"]
                 if word in obj["name"].casefold() or any(word in m["path"].casefold() for m in obj["models"])]
        return {"found": found, "models": "бюджет, замеры и карты — overview с полем path"}
    rows = []
    for obj in answer["objects"]:
        over = [m["name"] for m in obj["models"] if m["verdict"]["state"] == "over"]
        off = [m["name"] for m in obj["models"] if m["scale"] and m["scale"]["off"]]
        if over or off:
            rows.append({"path": obj["key"], "name": obj["name"], "models": len(obj["models"]), "over_budget": over, "size_off": off})
    return {**common, "wrong": rows, "not_measured": sum(1 for o in answer["objects"] for m in o["models"] if not m["measure"]),
            "models": "бюджет, замеры и карты моделей — overview с полем path"}


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir) if state_dir is not None else None
    jobs.register(jobs.Operation(
        id=MEASURE, title="Замер моделей", inputs=[], params=MeasureParams, run=_measure, outputs=["report"],
        about="Blender открывает модели проекта по одной и считает, что получит движок: полигоны, треугольники, "
              "вершины, габарит, материалы и картинки. Модели не меняются; замеры видны в «Проверке модели» "
              "рядом с бюджетом проекта.",
        labels={"report": "замеры моделей (.json)"}, derives=True, problem=_problem))
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Проверка модели",
        about="Модели проекта по его правилам: бюджет полигонов по виду объекта, габарит против карточки, "
              "набор PBR-карт рядом с моделью.",
        operations=[MEASURE], ui_dir=UI_DIR, ui_entry="index.html", ui_title="Проверка модели", action_fn=action,
        kept_actions=("overview",), guide=GUIDES / "mesh-check.md", opens=("model",), opens_kept=True,
        resource_formats=("glb",),
        agent_actions={"overview": jobs.AgentAction(
            "правила и объекты проекта, у которых что-то не сошлось. С полем path — все модели этой папки с бюджетом, замерами и картами",
            {"path": "папка или файл модели от корня проекта, необязательно",
             "q": "слово в имени объекта или файла: где лежат его модели, необязательно"}, narrow="Укажи папку поуже.", view=overview_view),
            "look": jobs.AgentAction(
                "что владелец сказал прямо на модели: пометки с местом, гранями и снимком и швы, которые он нарисовал или убрал",
                {"path": "файл модели от корня проекта, из overview"}, view=look_view),
            "answer": jobs.AgentAction(
                "ответить на пометку: что сделано или почему не сделано. Закрывает её владелец",
                {"path": "файл модели от корня проекта", "n": "номер пометки, число", "text": "было → стало, коротко"}, author="author", view=look_view)}))
    return [MEASURE]
