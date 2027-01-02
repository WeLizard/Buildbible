"""Executor ``comfy-workflow``: runs a ComfyUI graph template an engine file names (V-85).

The engine's ``body`` says everything that differs between engines:

- ``graph`` — the API graph in the pack folder. A string ``"{{name}}"`` that is the whole value is replaced by
  the value itself (a number stays a number); inside a longer string it is replaced as text. Names: ``prompt``,
  ``negative``, ``seed``, ``seconds``, ``width``, ``height``, ``frames``, ``fps``, ``image`` (the uploaded
  frame), any field of the slot and ``runtime.<field>`` (the engine's settings, ``defaults`` filling gaps).
- ``required`` — settings without which the engine is not ready; ``files`` — settings that name a file that
  must exist; ``weights`` — model files under a folder setting (``folder``, pairs of subfolder and setting).
- ``size`` (``default``, ``align``, ``follow_image``: the video takes the shape of the input frame, at about the
  area of the size setting, so a generator that centre-crops keeps the whole frame), ``seconds`` (``minimum``, ``maximum``, ``round``), ``frames`` (``fps``,
  ``step``, ``plus``, ``minimum``: a frame count of the form step·k + plus), ``verbatim`` (prompt markers
  that keep a structured prompt as it is), ``startup_timeout``, ``timeout``, ``stage``.
- ``graph_with_image`` — a second graph for a job that brings a reference picture; ``numbers`` — settings the graph
  takes as numbers, with their limits; ``translate`` — the model reads English: a Russian prompt goes through the
  shared translator, the value says what the text describes; ``free_after`` — unload the models after the job when
  nothing else waits for them (so by default on this computer; ``false`` — leave them loaded); ``views`` — for each choice of the job's field ``view``, the words added to the prompt
  and to the negative prompt;
- ``enlarge`` — the engine gives the input picture back with more pixels (enlarge.py), ``cutout`` — with its thing cut out of the
  background (picture_cutout/cutout.py): the graph gives the mask; ``listed`` — settings that name a
  file as this ComfyUI lists it, ``{setting: "Node.input"}``: the bare name of the file is enough, whatever folder it lies in.

The file comes out under the slot's first output: ``video`` as .mp4, any other (``picture``) as .png.

The settings may add ``agent_url`` and ``token_file``: a sleeping ComfyUI behind a ComfyAgent is started first.
Only the standard library talks HTTP, and never through a proxy.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import mimetypes
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from ...onboarding import engines, jobs
from ..picture_cutout import cutout
from . import enlarge

KIND = "comfy-workflow"
WHOLE = re.compile(r"^\{\{([a-z][a-z0-9_.]{0,60})\}\}$")
PART = re.compile(r"\{\{([a-z][a-z0-9_.]{0,60})\}\}")
VIDEO = (".mp4", ".webm", ".mov", ".mkv")
SIZE = re.compile(r"^(\d{2,5})\s*[xх×]\s*(\d{2,5})\b")


# ---- HTTP ----------------------------------------------------------------------------------------------

class Refused(ValueError):
    """ComfyUI answered, and the answer is no: ``code`` is the HTTP status."""

    def __init__(self, text: str, code: int):
        super().__init__(text)
        self.code = code


def _http(url: str, *, data: Optional[bytes] = None, headers: Optional[Dict[str, str]] = None,
          method: Optional[str] = None, timeout: float = 60.0) -> bytes:
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise Refused(f"ComfyUI ответил {exc.code} ({url}): {exc.read().decode('utf-8', 'replace')[:1200]}", exc.code) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ValueError(f"Нет связи с {url}: {exc}") from exc


def _json(url: str, **kw: Any) -> Dict[str, Any]:
    return json.loads(_http(url, **kw).decode("utf-8"))


def _token(token_file: Path) -> str:
    raw = Path(token_file).read_text(encoding="utf-8").strip()
    token = str(json.loads(raw).get("token") or "").strip() if raw.startswith("{") else raw
    if not token:
        raise ValueError(f"В файле токена нет токена: {token_file}")
    return token


def _wake(settings: Dict[str, Any], startup_timeout: float) -> str:
    base = str(settings["comfy_url"]).rstrip("/")
    agent = str(settings.get("agent_url") or "").strip().rstrip("/")
    if agent:
        if not settings.get("token_file"):
            raise ValueError("Для ComfyAgent нужен token_file")
        headers = {"X-Token": _token(Path(settings["token_file"]))}
        if _json(f"{agent}/status", headers=headers, timeout=10.0).get("comfy") == "stopped":
            jobs.report_progress(0.06, "ComfyUI спал: запускаю")
            _json(f"{agent}/start", data=b"", headers=headers, method="POST", timeout=30.0)
    deadline = time.monotonic() + startup_timeout
    last = ""
    while True:
        try:
            _http(f"{base}/system_stats", timeout=3.0)
            return base
        except ValueError as exc:
            last = str(exc)
        if time.monotonic() >= deadline:
            raise ValueError(f"ComfyUI не отвечает по адресу {base}: {last}")
        jobs.check_cancelled()
        time.sleep(2.5)


def _on_white(image: Path) -> bytes:
    """A cut-out goes with white where it is see-through. A graph that drops the transparency shows what lies under it, and the program that cut
    the figure out often leaves scraps there. The transparency itself stays; a picture with a hole inside is not a cut-out: the hole may be a mask."""
    data = image.read_bytes()
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as opened:
            if "A" not in opened.getbands() and "transparency" not in opened.info:
                return data
            picture = opened.convert("RGBA")
    except (ImportError, OSError):
        return data             # not a picture Pillow knows: ComfyUI will say what it thinks of it
    alpha, (w, h) = picture.getchannel("A"), picture.size
    if any(alpha.getpixel(at) for at in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))):
        return data
    white = Image.alpha_composite(Image.new("RGBA", picture.size, "white"), picture)
    white.putalpha(alpha)
    out = io.BytesIO()
    white.save(out, "PNG")
    return out.getvalue()


def _upload(base: str, image: Path) -> str:
    boundary = uuid.uuid4().hex
    data = _on_white(image)
    if data[:4] == b"\x89PNG":
        image = image.with_suffix(".png")
    kind = mimetypes.guess_type(image.name)[0] or "image/png"
    # The input folder of a ComfyUI is shared, and the upload overwrites: a name of its own («picture.png») could
    # replace someone else's file. A name from the content can only replace the same picture, and a picture sent
    # again takes no new place. The suffix alone comes from the file, so the name never breaks the form header.
    suffix = re.sub(r"[^\w.]", "", image.suffix.lower())[:8] or ".png"
    name = f"bb-{hashlib.sha256(data).hexdigest()[:16]}{suffix}"
    payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
               f"Content-Type: {kind}\r\n\r\n").encode("utf-8") + data + (
        f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n"
        f"--{boundary}--\r\n").encode("utf-8")
    res = _json(f"{base}/upload/image", data=payload,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, timeout=60.0)
    name, sub = str(res.get("name") or ""), str(res.get("subfolder") or "")
    if not name:
        raise ValueError(f"ComfyUI не вернул имя загруженного кадра: {res}")
    return f"{sub}/{name}" if sub else name


def _post_quiet(url: str, body: Dict[str, Any]) -> None:
    try:
        _http(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"},
              method="POST", timeout=10.0)
    except ValueError:
        pass


def _drop(base: str, prompt_id: str) -> None:
    """Cancelled: take the prompt out of the queue and stop it if it already runs.

    A ComfyUI is shared: /interrupt stops whatever runs now, someone else's prompt as well. So it is sent only
    while this prompt is the one running, and names it (a ComfyUI that knows prompt_id checks it once more)."""
    _post_quiet(f"{base}/queue", {"delete": [prompt_id]})
    try:
        running = _json(f"{base}/queue", timeout=10.0).get("queue_running") or []
    except (ValueError, json.JSONDecodeError):
        return  # not known what runs: better leave a prompt to finish than stop someone else's
    if any(isinstance(item, list) and len(item) > 1 and item[1] == prompt_id for item in running):
        _post_quiet(f"{base}/interrupt", {"prompt_id": prompt_id})


def _queue(base: str, graph: Dict[str, Any], target: Path, timeout: float, stage: str, share: Tuple[float, float] = (0.0, 1.0)) -> Path:
    """``share``: which part of the whole work this graph is, for the line of progress."""
    queued = _json(f"{base}/prompt", data=json.dumps({"prompt": graph, "client_id": uuid.uuid4().hex}).encode(),
                   headers={"Content-Type": "application/json"}, timeout=60.0)
    if queued.get("node_errors"):
        raise ValueError(f"ComfyUI отклонил граф: {json.dumps(queued['node_errors'], ensure_ascii=False)[:800]}")
    prompt_id = str(queued.get("prompt_id") or "")
    if not prompt_id:
        raise ValueError(f"ComfyUI не вернул prompt_id: {queued}")
    started = time.monotonic()
    entry = None
    try:
        while entry is None:
            jobs.check_cancelled()
            elapsed = time.monotonic() - started
            if elapsed > timeout:
                raise ValueError(f"ComfyUI не закончил за {int(timeout)} с")
            history = _json(f"{base}/history/{prompt_id}", timeout=30.0)
            entry = history.get(prompt_id)
            if entry is None:
                done = min(1.0, elapsed / max(60.0, timeout))
                jobs.report_progress(0.2 + 0.65 * (share[0] + (share[1] - share[0]) * done), f"{stage} ({int(elapsed)} с)")
                time.sleep(1.0 if elapsed < 15 else 4.0)  # a picture is ready in seconds, a film in minutes
    except jobs.JobCancelled:
        _drop(base, prompt_id)
        raise
    status = entry.get("status") or {}
    if status.get("status_str") != "success":
        raise ValueError(f"ComfyUI закончил с ошибкой: {json.dumps(status, ensure_ascii=False)[:1000]}")
    files = [item for node in (entry.get("outputs") or {}).values() if isinstance(node, dict)
             for key in ("gifs", "videos", "images") for item in (node.get(key) or [])
             if isinstance(item, dict) and item.get("filename")]
    picked = next((f for f in files if str(f["filename"]).lower().endswith(VIDEO)), files[-1] if files else None)
    if picked is None:
        raise ValueError("ComfyUI не отдал файла: в графе нет узла, который сохраняет результат")
    query = urllib.parse.urlencode({"filename": str(picked["filename"]), "subfolder": str(picked.get("subfolder") or ""),
                                    "type": str(picked.get("type") or "output")})
    data = _http(f"{base}/view?{query}", timeout=600.0)
    out = target.with_suffix(Path(str(picked["filename"])).suffix.lower() or target.suffix)
    part = out.with_name(out.name + ".part")
    part.write_bytes(data)
    os.replace(part, out)
    return out


# ---- the template --------------------------------------------------------------------------------------

def parse_size(text: Any, default: str = "768x768", align: int = 16) -> Tuple[int, int]:
    def read(value: Any) -> Optional[Tuple[int, int]]:
        # «768x768», and a choice with words after it: «832x1216 вертикальный»
        found = SIZE.match(str(value or "").strip().lower())
        return (int(found.group(1)), int(found.group(2))) if found else None
    w, h = read(text) or read(default) or (768, 768)
    step = max(1, int(align))
    return tuple(max(step, ((max(v, step) + step // 2) // step) * step) for v in (w, h))  # type: ignore[return-value]


def image_size(path: Optional[Path]) -> Optional[Tuple[int, int]]:
    """Width and height of a picture, or None when it cannot be read as one."""
    if path is None:
        return None
    try:
        from PIL import Image

        with Image.open(path) as im:
            w, h = int(im.width), int(im.height)
            turned = im.getexif().get(0x0112) in (5, 6, 7, 8)  # EXIF orientation: ComfyUI shows it turned
        return (h, w) if turned else (w, h)
    except Exception:
        return None


def fit_shape(width: int, height: int, shape: Tuple[int, int], align: int = 16) -> Tuple[int, int]:
    """A size of the picture's shape with about the area of width × height, both sides multiples of align.

    The ratio is kept exactly when the grid allows it within reach (3:4 at 64 → 576x768, 3:2 → 960x640); an
    uneven shape (872x907) gets the nearest aligned size instead."""
    step = max(1, int(align))
    g = math.gcd(int(shape[0]), int(shape[1])) or 1
    rw, rh = max(1, int(shape[0]) // g), max(1, int(shape[1]) // g)
    area = max(1, int(width) * int(height))
    unit = math.lcm(step // math.gcd(step, rw), step // math.gcd(step, rh))
    base = math.sqrt(area / (rw * rh)) / unit
    best = min((max(1, k) for k in (math.floor(base), math.ceil(base))),
               key=lambda k: abs(rw * rh * (unit * k) ** 2 - area))
    w, h = rw * unit * best, rh * unit * best
    if max(w, h) <= 2 * max(int(width), int(height)):
        return w, h
    scale = math.sqrt(area / (rw * rh))
    limit = 2 * max(int(width), int(height))  # a strip of a picture does not become a video miles long
    scale = min(scale, limit / max(rw, rh))
    return (max(step, round(rw * scale / step) * step), max(step, round(rh * scale / step) * step))


def compose_prompt(text: str, settings: Dict[str, Any], verbatim: Any, own_framing: bool = False) -> str:
    body = str(text or "").strip()
    if not body:
        raise ValueError("Пустой промпт")
    # a complete prompt (a video recipe) describes the subject itself: the engine's framing, written for the
    # owner's usual subject, would contradict it
    if own_framing or any(isinstance(m, str) and m in body for m in (verbatim or [])):
        return body  # a structured prompt already carries its own framing
    parts = [str(p).strip() for p in (settings.get("prompt_prefix"), body, settings.get("prompt_suffix"))
             if isinstance(p, str) and p.strip()]
    return " ".join(parts)


def frame_count(seconds: float, rule: Dict[str, Any]) -> Tuple[int, int]:
    fps = max(1, int(rule.get("fps", 16)))
    step, plus = max(1, int(rule.get("step", 1))), int(rule.get("plus", 0))
    raw = max(int(rule.get("minimum", 1)), int(round(seconds * fps)))
    return ((raw - plus + step // 2) // step) * step + plus, fps


def values(engine: engines.Engine, settings: Dict[str, Any], params: Dict[str, Any],
           frame: Optional[Tuple[int, int]] = None) -> Dict[str, Any]:
    """Everything a template may name, from the settings and the job's fields; ``frame`` is the size of the input
    picture, which sets the video's shape when the engine's ``size`` says ``follow_image``."""
    body = engine.body
    runtime = engines.merged_settings(engine, settings)
    limits = body.get("seconds") or {}
    seconds = float(params.get("seconds", limits.get("minimum", 1)))
    seconds = max(float(limits.get("minimum", 0.1)), min(float(limits.get("maximum", 3600)), seconds))
    if limits.get("round") is not None:
        seconds = round(seconds, int(limits["round"]))
    size = body.get("size") or {}
    # a slot may let each job choose its frame (field ``size``); otherwise the engine's setting holds
    width, height = parse_size(params.get("size") or runtime.get("size"), size.get("default", "768x768"),
                               size.get("align", 16))
    if frame and size.get("follow_image"):
        width, height = fit_shape(width, height, frame, size.get("align", 16))
    found = {**params, "seconds": seconds, "width": width, "height": height,
             # a slot that only changes a picture has no words at all
             "prompt": compose_prompt(params["prompt"], runtime, body.get("verbatim"),
                                      bool(params.get("own_framing"))) if "prompt" in params else "",
             "negative": str(runtime.get("negative_prompt") or "")}
    # a chosen view (field ``view``) adds the engine's exact words for it: a translator retelling the
    # description may lose «from behind», the view's own words are never translated
    view, unwanted = engines.view_words(engine, params)
    found["prompt"] = ", ".join(p for p in (view, found["prompt"]) if p)
    found["negative"] = ", ".join(p for p in (found["negative"], unwanted) if p)
    if body.get("frames"):
        found["frames"], found["fps"] = frame_count(seconds, body["frames"])
    found.update({f"runtime.{k}": v for k, v in runtime.items()})
    found.update({f"runtime.{k}": v for k, v in numbers(runtime, body.get("numbers")).items()})
    return found


def numbers(runtime: Dict[str, Any], limits: Any) -> Dict[str, Any]:
    """Settings the graph needs as numbers (steps, cfg), kept within the engine's ``numbers`` limits: the owner
    types them as text, and one job must not hold the video card for hours."""
    result: Dict[str, Any] = {}
    for key, pair in (limits or {}).items():
        low, high = pair
        try:
            value = float(str(runtime.get(key, low)).replace(",", "."))
        except ValueError:
            raise ValueError(f"Настройка {key} должна быть числом, а не «{runtime.get(key)}»") from None
        if not math.isfinite(value):
            value = float(low)
        value = min(max(value, float(low)), float(high))
        result[key] = int(round(value)) if isinstance(low, int) and isinstance(high, int) else value
    return result


def fill(template: Any, known: Dict[str, Any]) -> Any:
    if isinstance(template, dict):
        return {k: fill(v, known) for k, v in template.items()}
    if isinstance(template, list):
        return [fill(v, known) for v in template]
    if not isinstance(template, str):
        return template
    whole = WHOLE.match(template)
    if whole:
        if whole.group(1) not in known:
            raise ValueError(f"Шаблон графа называет {{{{{whole.group(1)}}}}}, а такого значения нет")
        return known[whole.group(1)]

    def one(m: "re.Match[str]") -> str:
        if m.group(1) not in known:
            raise ValueError(f"Шаблон графа называет {{{{{m.group(1)}}}}}, а такого значения нет")
        return str(known[m.group(1)])
    return PART.sub(one, template)


def _graph(engine: engines.Engine, key: str = "graph") -> Dict[str, Any]:
    name = engine.body.get(key)
    if not isinstance(name, str) or engine.folder is None:
        raise ValueError(f"в описании движка нет {key}")
    path = (engine.folder / name).resolve()
    if not path.is_relative_to(engine.folder.resolve()) or not path.is_file():
        raise ValueError(f"нет файла графа {name}")
    return json.loads(path.read_text(encoding="utf-8"))


# ---- the executor --------------------------------------------------------------------------------------

def problem(engine: engines.Engine, settings: Dict[str, Any]) -> Optional[str]:
    body = engine.body
    runtime = engines.merged_settings(engine, settings)
    # required, files (first_frame is checked when a job needs it: a frame may come as input), dirs, contains
    common = engines.check_settings(engine, settings)
    if common:
        return common
    if runtime.get("agent_url") and not runtime.get("token_file"):
        return "для agent_url нужен token_file"
    weights = body.get("weights") or {}
    if weights:
        folder = runtime.get(weights.get("folder", ""))
        if not folder:
            return f"не задана папка весов {weights.get('folder')}"
        root = Path(str(folder))
        if not root.is_dir():
            return f"нет папки весов: {root}"
        lost = [str(runtime.get(key)) for sub, key in weights.get("files", [])
                if not any((p / str(runtime.get(key))).is_file() for p in (root / sub, root))]
        if lost:
            return "не скачаны веса: " + ", ".join(lost)
    try:
        for key in ("graph", "graph_with_image"):
            if key == "graph" or body.get(key):
                _graph(engine, key)
    except ValueError as exc:
        return str(exc)
    return None


def _english(engine: engines.Engine, prompt: Any) -> Any:
    """An engine whose model reads English names ``translate``: what the text describes, for the translator.
    A Russian prompt goes through the shared translator (LM Studio, then Argos), as for sound effects."""
    about = engine.body.get("translate")
    if not about or not isinstance(prompt, str):
        return prompt
    from ..motion_studio import translator

    if not translator.has_cyrillic(prompt):
        return prompt
    jobs.report_progress(0.02, "Перевожу описание на английский")
    try:
        return translator.translate_ru_en(prompt, engines._STATE, about=str(about))
    except ValueError as exc:
        raise ValueError(f"Описание по-русски, а переводчик не ответил: {exc}. Напишите описание по-английски.") from None


def elsewhere(engine: engines.Engine, settings: Dict[str, Any]) -> bool:
    """The ComfyUI of the settings is on another computer: this one is not loaded by the work."""
    host = (urllib.parse.urlsplit(str(engines.merged_settings(engine, settings).get("comfy_url") or "")).hostname or "").lower()
    return bool(host) and host not in ("127.0.0.1", "localhost", "::1", socket.gethostname().lower())


def free(engine: engines.Engine, settings: Dict[str, Any], base: str) -> None:
    """After its own work an engine unloads the models: the video card is shared with the owner's other programs.
    They stay when the next heavy job works with the same engine, or while anything waits in the ComfyUI's queue:
    someone else's work is never touched."""
    if not engine.body.get("free_after", not elsewhere(engine, settings)) or jobs.keep_model():
        return
    try:
        queue = _json(f"{base}/queue", timeout=10.0)
    except (ValueError, json.JSONDecodeError):
        return
    if not (queue.get("queue_running") or queue.get("queue_pending")):
        _post_quiet(f"{base}/free", {"unload_models": True, "free_memory": True})


def options_of(node: Any, field: str) -> list:
    """What a list of a node offers; ``node`` — what /object_info says of it."""
    told = (node or {}).get("input") or {}
    found = ({**(told.get("optional") or {}), **(told.get("required") or {})}).get(field) or []
    return found[1].get("options", []) if len(found) > 1 and found[0] == "COMBO" else found[0] if found and isinstance(found[0], list) else []


def named_in(options: list, wanted: Any) -> Optional[str]:
    """The name of a model file the way this ComfyUI calls it: with its folder, in the slashes of its system. None — it is not there."""
    name = str(wanted).replace("\\", "/").casefold()
    for one in options:
        if str(one).replace("\\", "/").casefold() == name or str(one).replace("\\", "/").casefold().endswith("/" + name):
            return str(one)
    return None


def _listed(base: str, wanted: Any, place: str) -> str:
    node, _, field = place.partition(".")
    options = options_of(_json(f"{base}/object_info/{node}", timeout=30.0).get(node), field)
    found = named_in(options, wanted)
    if found:
        return found
    raise ValueError(f"В ComfyUI нет модели {wanted}. Есть: {', '.join(map(str, options[:12])) or 'ни одной'}. Выберите другую в настройках движка.")


def _ready(engine: engines.Engine, runtime: Dict[str, Any], known: Dict[str, Any]) -> str:
    """The address of a ComfyUI that answers; the files the settings name get the names it calls them by."""
    jobs.report_progress(0.03, f"{engine.title}: подключение к ComfyUI")
    base = _wake(runtime, float(engine.body.get("startup_timeout", 60)))
    for key, place in (engine.body.get("listed") or {}).items():
        known[f"runtime.{key}"] = _listed(base, known.get(f"runtime.{key}"), place)
    return base


CHANGES = {"enlarge": enlarge, "cutout": cutout}   # what an engine does with the input picture itself: its rule in the body -> who prepares and finishes


def _changed(name: str, engine: engines.Engine, settings: Dict[str, Any], given: Optional[Path], params: Dict[str, Any], out: Path, output: str) -> Dict[str, Path]:
    """The input picture given back changed: it goes in as its module prepares it, in one piece or in several, and the module puts the answers together."""
    if given is None:
        raise ValueError("Нужна картинка")
    body, runtime, work = engine.body, engines.merged_settings(engine, settings), CHANGES[name]
    jobs.report_progress(0.02, "Готовлю картинку")
    sent, plan = work.prepare(given, body[name], params, out)
    made: list = []
    try:
        known = values(engine, settings, params)
        template = _graph(engine)
        base = _ready(engine, runtime, known)
        stage, timeout = str(body.get("stage") or engine.title), float(body.get("timeout", 2400))
        try:
            for i, part in enumerate(sent):
                known["image"] = _upload(base, part)
                made.append(_queue(base, fill(copy.deepcopy(template), known), out / f".made-{i}.png", timeout,
                                   f"{stage}: часть {i + 1} из {len(sent)}" if len(sent) > 1 else stage, (i / len(sent), (i + 1) / len(sent))))
        finally:
            free(engine, settings, base)
        jobs.report_progress(0.9, "Собираю картинку")
        outputs, told = work.finish(made, plan, out, output)
    finally:
        for file in (*sent, *made):
            file.unlink(missing_ok=True)
    (out / "request.json").write_text(json.dumps({"engine": engine.id, "model": known.get("runtime.model"), **told}, ensure_ascii=False, indent=1), encoding="utf-8")
    jobs.report_progress(1.0, f"Готово: {told['width']}×{told['height']}")
    return outputs


def run(engine: engines.Engine, settings: Dict[str, Any], inputs: Dict[str, Path], params: Dict[str, Any],
        out: Path) -> Dict[str, Path]:
    body = engine.body
    runtime = engines.merged_settings(engine, settings)
    slot = engines.SLOTS.get(engine.slot)
    output = slot.outputs[0] if slot and slot.outputs else "video"
    given = inputs.get("image")
    image = given or (Path(str(runtime["first_frame"])) if runtime.get("first_frame") else None)
    written = params.get("prompt")
    if written is not None:
        # a complete prompt goes as written: a recipe keeps its source descriptions in their own language on purpose
        params = {**params, "prompt": written if params.get("own_framing") else _english(engine, written)}
    change = next((name for name in CHANGES if body.get(name)), None)
    if change:
        return _changed(change, engine, settings, given, params, out, output)
    known = values(engine, settings, params, image_size(image) if image is not None and image.is_file() else None)
    # an engine may keep a second graph for a job that brings a reference picture
    template = _graph(engine, "graph_with_image" if given is not None and body.get("graph_with_image") else "graph")
    needs_image = "{{image}}" in json.dumps(template)
    if needs_image and (image is None or not image.is_file()):
        raise ValueError("Нужен опорный кадр: вход image или first_frame в настройках движка")
    base = _ready(engine, runtime, known)
    if needs_image:
        jobs.report_progress(0.12, "Загрузка опорной картинки")
        known["image"] = _upload(base, image)  # type: ignore[arg-type]
    graph = fill(copy.deepcopy(template), known)
    stage = str(body.get("stage") or engine.title)
    target = out / (f"{output}.mp4" if output == "video" else f"{output}.png")
    try:
        saved = _queue(base, graph, target, float(body.get("timeout", 2400)), stage)
    finally:
        free(engine, settings, base)
    request = {"engine": engine.id, "prompt": known["prompt"], "seed": known.get("seed"),
               "width": known["width"], "height": known["height"]}
    if written != params.get("prompt"):
        request["written"] = written  # what the owner wrote, before the translator
    if output == "video":
        request.update(seconds=known["seconds"], frames=known.get("frames"))
    if given is not None:
        request["reference"] = given.name
    (out / "request.json").write_text(json.dumps(request, ensure_ascii=False, indent=1), encoding="utf-8")
    kilobytes = saved.stat().st_size // 1024
    if output == "video":
        jobs.report_progress(0.97, f"Видео получено ({kilobytes} КБ)")
    else:
        jobs.report_progress(1.0, f"Готово: {known['width']}×{known['height']}, seed {known.get('seed')}")
    return {output: saved}


EXECUTOR = engines.Executor(KIND, run, problem, elsewhere)
PACK = Path(__file__).resolve().parent / "pack"
