"""Video recipes: the full prompt for a reference video of a character, from the project's own recipe catalog.

A reference video shows one performance in several strict orthographic views at once (side and front by default),
so a motion can later be taken from it («Видео → движение»). The wording lives in the project's catalog
(schema ``animation-video-reference/3``); this module only fills it in. An optional atlas of recipes (entries with
``visual_result``, ``entry_and_hold``, ``recovery``) feeds the action that takes its recipe from the atlas.

Ported from the game project's studio (V-116, item 8, 2026-12-19). Pure: no provider, renderer or network calls;
the files are read from the project's own folder and never written.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from ...storage.safe_io import is_inside

SCHEMA = "animation-video-reference/3"
VIEWS = {"side": "strict orthographic SIDE PROFILE", "front": "strict orthographic FRONT",
         "back": "strict orthographic BACK", "top": "strict orthographic TOP",
         "three_quarter": "orthographic THREE-QUARTER"}
RECIPE_KEYS = ("id", "family_id", "family_ru", "kind", "name_ru", "visual_result", "entry_and_hold", "recovery")
MAX_FILE = 4 * 1024 * 1024
# the schema's two actions with their own wording rules: the idle variants, and a recipe taken from the atlas
IDLE_ACTION, RECIPE_ACTION, ELASTIC_ACTION = "M01", "M19", "M18"


class PromptError(ValueError):
    pass


# ---- reading the project's files ------------------------------------------------------------------------------

def _project_file(product: Path, rel: Any, label: str) -> Path:
    if not isinstance(rel, str) or not rel.strip():
        raise PromptError(f"Укажите путь к файлу: {label}")
    rel = rel.strip().replace("\\", "/")
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel) or ".." in rel.split("/"):
        raise PromptError(f"{label}: нужен путь внутри проекта")
    path = (product / rel).resolve()
    if not is_inside(path, product.resolve()):
        raise PromptError(f"{label}: нужен путь внутри проекта")
    if not path.is_file():
        raise FileNotFoundError(f"{label}: в проекте нет файла {rel}")
    if path.stat().st_size > MAX_FILE:
        raise PromptError(f"{label}: файл больше 4 МБ")
    return path


def load(product: Path, catalog: Any, atlas: Any = None) -> Dict[str, Any]:
    """The catalog with its hash and, when given, the atlas of recipes (a broken atlas leaves other actions usable)."""
    raw = _project_file(product, catalog, "каталог видеорецептов").read_bytes()
    try:
        data = json.loads(raw)
        ids = [row["id"] for row in data["templates"]]
        if data.get("schema") != SCHEMA or not ids or len(ids) != len(set(ids)) or not data.get("layouts"):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise PromptError(f"Это не каталог видеорецептов ({SCHEMA})") from None
    data["catalog_path"] = str(catalog).strip().replace("\\", "/")
    data["catalog_sha256"] = hashlib.sha256(raw).hexdigest()
    data["slapstick"] = {"entries": [], "families": [], "sha256": None, "path": None, "status": "absent"}
    if isinstance(atlas, str) and atlas.strip():
        try:
            atlas_raw = _project_file(product, atlas, "атлас рецептов").read_bytes()
            source = json.loads(atlas_raw)
            entries = [{key: row[key] for key in RECIPE_KEYS} for row in source["entries"]]
            if len({row["id"] for row in entries}) != len(entries):
                raise ValueError("повторяются номера рецептов")
            data["slapstick"] = {"entries": entries, "families": source.get("families") or [],
                                 "sha256": hashlib.sha256(atlas_raw).hexdigest(),
                                 "path": atlas.strip().replace("\\", "/"), "status": "available"}
        except (OSError, ValueError, KeyError, TypeError, PromptError) as error:
            data["slapstick"].update(status="unavailable", message=f"Атлас рецептов не прочитан: {error}")
    return data


def listing(data: Dict[str, Any]) -> Dict[str, Any]:
    """What the page needs to offer choices: titles, defaults and limits, without the prompt wording."""
    def pick(rows, *keys):
        return [{key: row.get(key) for key in keys} for row in rows or []]
    templates = [dict(id=t["id"], title_ru=t.get("title_ru") or t["id"], group=t.get("group"),
                      default_duration_s=t.get("default_duration_s"), default_style=t.get("default_style"),
                      default_layout=t.get("default_layout"), styles=allowed_styles(t),
                      actors=(t.get("source_requirements") or {}).get("actors", 1),
                      interaction_object=bool((t.get("source_requirements") or {}).get("interaction_object")),
                      fixture=bool((t.get("source_requirements") or {}).get("fixture")),
                      source_pose_ru=t.get("source_pose_ru") or "", notes_ru=t.get("notes_ru") or "",
                      uses_idle=t["id"] == IDLE_ACTION, uses_recipe=t["id"] == RECIPE_ACTION)
                 for t in data["templates"]]
    atlas = data.get("slapstick") or {}
    return dict(schema=data["schema"], catalog_path=data.get("catalog_path"), catalog_sha256=data.get("catalog_sha256"),
                defaults=data["defaults"], default_layout=data["default_layout"], groups=data.get("groups") or [],
                templates=templates,
                layouts=[dict(id=l["id"], title_ru=l.get("title_ru") or l["id"], width=l["width"], height=l["height"],
                              columns=l["columns"], rows=l["rows"], views=l["views"]) for l in data["layouts"]],
                styles=[dict(id=k, title_ru=v.get("label_ru") or k) for k, v in data["styles"].items()],
                guides=pick(data["guide_modes"], "id", "title_ru", "capture_guide", "origin"),
                audio=pick(data["audio_modes"], "id", "title_ru"), voice=pick(data["voice_modes"], "id", "title_ru"),
                start=pick(data["start_modes"], "id", "title_ru"), recipe_modes=pick(data["recipe_modes"], "id", "title_ru"),
                idle=pick(data["idle_variants"], "id", "title_ru"),
                palette=data.get("palette") or [],
                atlas=dict(status=atlas.get("status"), message=atlas.get("message"), path=atlas.get("path"),
                           families=pick(atlas.get("families"), "id", "name_ru"),
                           entries=pick(atlas.get("entries"), "id", "family_id", "family_ru", "name_ru")))


# ---- the prompt -----------------------------------------------------------------------------------------------

def _pick(rows, ident, label):
    if not isinstance(ident, str):
        raise PromptError(f"Неверное значение: {label}.")
    found = next((row for row in (rows or []) if row.get("id") == ident), None)
    if found is None:
        raise PromptError(f"Неизвестное значение ({label}): {ident}")
    return found


def _value(options, key, default):
    value = options.get(key)
    return default if value is None else value


def _text(value, label, limit=2000):
    if not isinstance(value, str) or len(value) > limit or "{{" in value or "}}" in value:
        raise PromptError(f"{label}: нужен текст до {limit} символов без переменных шаблона.")
    return value.strip()


def _num(value):
    # all durations are positive; rounding to milliseconds, the same as the page shows
    return format(math.floor(value * 1000 + .5) / 1000, ".3f").rstrip("0").rstrip(".")


def _fill(pattern, values):
    if not isinstance(pattern, str):
        raise PromptError("В каталоге отсутствует текст промпта.")

    def substitute(match):
        key = match.group(1)
        if key not in values:
            raise PromptError(f"Не заполнен параметр: {key}")
        return str(values[key])
    return re.sub(r"\{([A-Z_]+)\}", substitute, pattern)


def allowed_styles(action: Dict[str, Any]) -> List[str]:
    return action.get("allowed_styles") or (["deformation"] if action["id"] == ELASTIC_ACTION else ["source_faithful", "slapstick"])


def panel_layout(data: Dict[str, Any], ident: str, width: Any = None, height: Any = None) -> Dict[str, Any]:
    layout = _pick(data["layouts"], ident, "ракурсы")
    width = layout["width"] if width is None else width
    height = layout["height"] if height is None else height
    cols, rows = layout["columns"], layout["rows"]
    if (not all(type(n) is int and 256 <= n <= 8192 for n in (width, height)) or
            width * height > 16777216 or width % cols or height % rows or len(layout["views"]) != cols * rows):
        raise PromptError("Неверный размер или сетка исходного изображения.")
    positions = ((["LEFT", "RIGHT"] if cols == 2 else ["LEFT", "CENTRE", "RIGHT"]) if rows == 1
                 else ["TOP LEFT", "TOP RIGHT", "BOTTOM LEFT", "BOTTOM RIGHT"])
    panels = []
    for i, view in enumerate(layout["views"]):
        if view not in VIEWS:
            raise PromptError("Неизвестный ракурс в каталоге.")
        panels.append(dict(view=view, position=positions[i], x=(i % cols) * (width // cols),
                           y=(i // cols) * (height // rows), width=width // cols, height=height // rows))
    return dict(id=ident, width=width, height=height, columns=cols, rows=rows, panels=panels)


def render(data: Dict[str, Any], options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = options or {}
    if data.get("schema") != SCHEMA:
        raise PromptError(f"Нужен каталог видеорецептов {SCHEMA}.")
    defaults = data["defaults"]
    action = _pick(data["templates"], _value(options, "actionId", defaults["action"]), "движение")
    layout = panel_layout(data, _value(options, "layoutId", data["default_layout"]),
                          options.get("width"), options.get("height"))
    style = _value(options, "style", action["default_style"])
    if not isinstance(style, str) or style not in data["styles"] or style not in allowed_styles(action):
        raise PromptError("Эта подача не подходит движению.")
    guide_id = _value(options, "guide", defaults["guide"])
    if guide_id == "generated_bones":
        guide_id = "generated_bones_and_joints"
    guide = _pick(data["guide_modes"], guide_id, "разметка")
    audio = _pick(data["audio_modes"], _value(options, "audio", defaults["audio"]), "звук")
    voice = _pick(data["voice_modes"], _value(options, "voice", defaults["voice"]), "голос")
    start = _pick(data["start_modes"], _value(options, "start", defaults["start"]), "начало")
    idle = _pick(data["idle_variants"], _value(options, "idle", defaults["idle"]), "idle")
    mode = _pick(data["recipe_modes"], _value(options, "recipeMode", defaults["recipe_mode"]), "фаза рецепта")
    if audio["id"] == "silent" and voice["id"] != "off":
        raise PromptError("В режиме без звука голос должен быть выключен.")
    detail = _text(_value(options, "detail", ""), "Уточнение движения")
    duration = _value(options, "duration", action["default_duration_s"])
    if type(duration) not in (int, float) or not math.isfinite(duration) or not 1 <= duration <= 60:
        raise PromptError("Длительность должна быть числом от 1 до 60 секунд.")
    seconds = float(_num(duration))
    recipe = None
    if options.get("recipeId") and action["id"] != RECIPE_ACTION:
        raise PromptError("Рецепт атласа выбирается в движении «Рецепт из атласа».")
    if action["id"] == RECIPE_ACTION:
        recipe = _pick((data.get("slapstick") or {}).get("entries"), _value(options, "recipeId", ""), "рецепт из атласа")
        for key in ("name_ru", "visual_result", "entry_and_hold", "recovery"):
            _text(recipe.get(key), key, 6000)
        if mode["id"] == "recovery" and start["id"] != "ready":
            raise PromptError("Для восстановления исходник уже должен показывать деформированное состояние: выбери «Сразу».")
    idle_active = action["id"] == IDLE_ACTION or bool(recipe and mode["id"] == "held_loop")
    settle = float(_num(min(seconds * .2, 1.2))) if start["id"] == "transition" else 0
    common = data["prompt_sections"]
    elastic = bool(action.get("allow_deformation"))
    two = action["source_requirements"]["actors"] == 2
    divisor = math.gcd(layout["width"], layout["height"])
    values = dict(SUBJECT="two distinct game characters" if two else "game character",
                  ACTORS="pair" if two else "single subject", SHAPE_RULE=common["shape_elastic" if elastic else "shape_rigid"],
                  DURATION=_num(seconds), RATIO=f"{layout['width'] // divisor}:{layout['height'] // divisor}",
                  COUNT=len(layout["panels"]),
                  PANELS="; ".join(f"{p['position']} = {VIEWS[p['view']]}" for p in layout["panels"]),
                  SETTLE=_num(settle), SETTLE_ACTION=action["settle_en"], DETAIL=detail,
                  ACTION_AUDIO=idle["audio_en"] if action["id"] == IDLE_ACTION else
                  common["recipe_held_audio"] if recipe and mode["id"] == "held_loop" else
                  common["recipe_recovery_audio"] if recipe and mode["id"] == "recovery" else action["audio_en"])
    start_key = (("recipe_held_transition" if start["id"] == "transition" else "recipe_held_ready")
                 if recipe and mode["id"] == "held_loop"
                 else ("start_transition" if start["id"] == "transition" else "start_ready"))
    blocks = [_fill(common["identity"], values), _fill(common["layout"], values), common["synchrony"], action["anatomy_en"],
              common["camera_follow" if action["camera_motion"] == "follow_horizontal_root" else "camera_fixed"],
              _fill(common[start_key], values)]
    if recipe:
        phases = [f"Recipe {recipe['id']} — {recipe['name_ru']}", f"Visual result: {recipe['visual_result']}"]
        if mode["id"] == "cycle" or mode["id"] == "held_loop" and start["id"] == "transition":
            phases.append(f"Entry and hold: {recipe['entry_and_hold']}")
        if mode["id"] != "held_loop":
            phases.append(f"Recovery: {recipe['recovery']}")
        blocks.extend([common["recipe_header"], "\n".join(phases), common["recipe_" + mode["id"]]])
        if mode["id"] == "held_loop":
            blocks.append(idle["state_motion_en"])
    else:
        blocks.append(idle["motion_en"] if action["id"] == IDLE_ACTION else action["motion_en"])
        if action["id"] == IDLE_ACTION:
            blocks.append(common["idle_end"])
    blocks.extend([data["styles"][style]["prompt_en"], data["scene_blocks"][action["scene"]], guide["prompt_en"]])
    if guide["id"] != "off":
        blocks.append(common["colours"])
        if elastic:
            blocks.append(common["colours_elastic"])
    blocks.append(_fill(common["audio_silent" if audio["id"] == "silent" else "audio_actions"], values))
    if audio["id"] != "silent":
        blocks.append(common["voice_off" if voice["id"] == "off" else "voice_effort"])
    if detail:
        blocks.append(_fill(common["detail"], values))
    prompt = "\n\n".join(filter(None, blocks))
    if re.search(r"\{[A-Z_]+\}|\{\{|\}\}", prompt):
        raise PromptError("В тексте осталась переменная шаблона.")
    atlas = data.get("slapstick") or {}
    return dict(prompt=prompt, layout=layout,
                settings=dict(actionId=action["id"], layoutId=layout["id"], style=style, guide=guide["id"],
                              capture_guide=guide.get("capture_guide", "off"),
                              audio=audio["id"], voice=voice["id"], start=start["id"],
                              idle=idle["id"] if idle_active else None,
                              recipeId=recipe["id"] if recipe else None, recipeMode=mode["id"] if recipe else None,
                              duration=seconds, detail=detail),
                production=dict(catalog_version=3, catalog_path=data.get("catalog_path"),
                                catalog_sha256=data.get("catalog_sha256"),
                                recipe=dict(id=recipe["id"], path=atlas.get("path"), sha256=atlas.get("sha256"),
                                            snapshot={key: recipe[key] for key in
                                                      ("name_ru", "visual_result", "entry_and_hold", "recovery")})
                                if recipe else None,
                                requested_timing=dict(duration_s=seconds, setup_end_s=settle, setup_is_loop=False,
                                                      phase_times_status="requested_not_measured"),
                                requested_audio=dict(mode=audio["id"], voice=voice["id"], music=False,
                                                     shared_between_panels=True, actual_track_status="not_generated"),
                                requested_guide=dict(mode=guide["id"], origin=guide.get("origin"),
                                                     input_overlay=guide.get("capture_guide", "off"),
                                                     tracking_status="not_measured")))


def prompt_for(product: Path, payload: Dict[str, Any]) -> Dict[str, Any]:
    """The tool action: read the project's catalog (and atlas), fill the prompt with the page's choices."""
    data = load(product, payload.get("catalog"), payload.get("atlas"))
    given = payload.get("options")
    options: Dict[str, Any] = given if isinstance(given, dict) else {}
    allowed = {"actionId", "layoutId", "style", "guide", "audio", "voice", "start", "idle", "recipeId", "recipeMode",
               "detail", "duration"}
    unknown = sorted(set(options) - allowed)
    if unknown:
        raise PromptError("Неизвестные настройки рецепта: " + ", ".join(unknown))
    return render(data, options)
