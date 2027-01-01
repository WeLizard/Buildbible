"""«Эффекты»: dust, sparks, steam, a splash — put together of layers in time, tried on a stand, handed to the engine (V-145, V-168).

The owner's own workshop of effects moved here from a game project; the format of the file is the same, so both open each other's work.
Nothing is written into the project: its effects, recipes and pictures are read (``effects/store.py``), what is made here is kept in the
companion, version after version, and «Файл для движка» (``effect-to-engine``, ``effects/bundle.py``) packs one for the engine.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from ...onboarding import jobs
from ..effects import bundle, check, store
from .folders import GUIDES, project_folders, sources_of

TOOL = "effects"
TO_ENGINE = "effect-to-engine"
UI_DIR = Path(__file__).resolve().parents[1] / "effects" / "ui"
SHOWN = 60  # pictures in one answer for an agent

_STATE: Optional[Path] = None


class EngineParams(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    effect: str = Field(min_length=1, max_length=500, title="Эффект", description="ключ из библиотеки эффектов: own:…, file:…, template:… или recipe:…")
    version: Optional[int] = Field(default=None, ge=1, title="Версия", description="без неё — последняя")


def _to_engine(inputs: Dict[str, Path], params: EngineParams, out: Path) -> Dict[str, Path]:
    companion = jobs.current_companion()
    product = sources_of(companion).get("product")
    if companion is None or product is None:
        raise ValueError("У проекта нет доступной папки")
    jobs.report_progress(0.2, "Собираю эффект и его картинки")
    opened = store.opened(product, companion, params.effect, params.version)
    engine = store.made_for(product, store.survey(product, store.load(companion)["roots"]))
    name, data, told = bundle.build(product, companion, opened, engine)
    (out / name).write_bytes(data)
    jobs.report_progress(1.0, f"Готово: {name}, картинок внутри — {len(told['sprites'])}")
    return {"bundle": out / name}


def action(name: str, payload: Dict[str, Any], state_dir: Optional[Path]) -> Dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    product, companion = project_folders(state_dir if state_dir is not None else _STATE, payload.get("project"))
    if name == "library":
        return store.listing(product, companion, bool(payload.get("fresh")))
    if name == "open":
        return store.opened(product, companion, payload.get("key"), payload.get("version"))
    if name == "save":
        return store.save(product, companion, payload, f"agent:{payload['author']}" if payload.get("author") else store.OWNER)
    if name == "remove":
        return store.remove(companion, payload.get("id"))
    if name == "restore":
        return store.restore(companion, payload.get("id"))
    if name == "add_picture":
        return store.add_picture(companion, payload)
    if name == "remove_picture":
        return store.remove_picture(companion, payload.get("asset"))
    if name == "roots":
        return store.set_roots(product, companion, payload.get("roots"))
    raise ValueError(f"Неизвестное действие: {name}")


def library_view(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    """For an agent: what there is to begin with; pictures only when a word of their name is given."""
    word = str(asked.get("q") or "").lower()
    fits = lambda *said: not word or any(word in str(s).lower() for s in said)  # noqa: E731
    pictures = [p for p in answer["pictures"] if not p.get("gone") and fits(p["path"], p["name"])]
    return {"own": [{k: e[k] for k in ("key", "title", "version", "by")} for e in answer["own"] if fits(e["title"], e["name"])],
            "files": [{k: e[k] for k in ("key", "title")} for e in answer["files"] if fits(e["title"])],
            "recipes": [{k: e[k] for k in ("key", "title", "about", "action", "materials", "source_id", "at") if k in e} for e in answer["recipes"] if fits(e["title"], e["about"], e["id"])],
            "pictures": [{k: p[k] for k in ("path", "home", "modes")} for p in pictures[:SHOWN]] if word else [],
            "pictures_found": len(pictures), "engine": answer["engine"]}


def open_view(answer: Dict[str, Any], asked: Dict[str, Any]) -> Dict[str, Any]:
    return {**{k: v for k, v in answer.items() if k != "versions"}, "effect": check.lean(answer["effect"])}


def configure(state_dir: Optional[Path]) -> List[str]:
    global _STATE
    _STATE = Path(state_dir) if state_dir is not None else None
    store.SHARED = _STATE / "shared" if _STATE is not None else None
    jobs.register(jobs.Operation(
        id=TO_ENGINE, title="Эффект для движка", inputs=[], params=EngineParams, run=_to_engine, outputs=["bundle"],
        about="Эффект из библиотеки → один файл для движка игры: описание, слои и картинки. Семейство формата и окончание файла — "
              "как у сборок, которые в проекте уже есть.",
        labels={"bundle": "эффект для движка"}, roles={"bundle": "effect"}, derives=True))
    jobs.register_tool(jobs.Tool(
        id=TOOL, title="Эффекты",
        about="Вспышки, пыль, искры, пар, брызги и знаки: готовые рецепты, слои по времени, проба на полу, стене и персонаже, "
              "файл для движка игры.",
        operations=[TO_ENGINE], ui_dir=UI_DIR, ui_entry="index.html", ui_title="Эффекты", resource_formats=("json",),
        action_fn=action, guide=GUIDES / "effects.md",
        agent_actions={
            "library": jobs.AgentAction(
                "что есть: сделанное здесь, файлы проекта, рецепты; с полем q — ещё и картинки для слоёв",
                {"q": "слово в названии, необязательно"}, narrow="Дай слово из названия.", view=library_view),
            "open": jobs.AgentAction("один эффект целиком; значения по умолчанию не названы",
                                     {"key": "key из ответа library", "version": "номер версии, необязательно"}, view=open_view),
            "save": jobs.AgentAction(
                "сохранить свой эффект: новый (без id) или следующую версию своего. Поверх версии владельца не пишется",
                {"title": "название словами", "effect": "эффект в том же виде, что у open", "id": "id своего эффекта, необязательно", "base": "номер версии, с которой начинал; нужен вместе с id",
                 "name": "имя для движка латиницей, необязательно", "home": "home из ответа open или картинки, если в слоях есть картинки проекта", "from": "key того, с чего начинал, необязательно",
                 "recipe": "для шаблона: объект source_id, about, at (секунды), необязательно; вместе с id и base (recipe_version из open) — следующая версия этого шаблона"}, author="author"),
        }))
    return [TO_ENGINE]
