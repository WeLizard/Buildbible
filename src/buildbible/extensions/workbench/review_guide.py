"""Read-only placement hints for review iterations. Never write verdicts or change files."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ConfigDict, Field

from ...storage.safe_io import is_inside

GUIDE = "docs/review-board.json"
NUMBER = "[0-9]{2}[a-z]?"  # after the letters of the group; one movement shot as two keeps its number: a11a, a11b
INTRO = (
    "Просмотр и оценка. Найди серию по коду работы. Новую версию добавляй в неё отдельным файлом, "
    "сохраняй исходник. Сверь результат с исходником и предыдущей итерацией, запиши наблюдения. "
    "Только владелец оценивает каждую версию. Одобрение позволяет перейти на один этап. "
    "При отказе, переделке, пропущенной оценке или смене исходника остановись на этом этапе. "
    "Новая принятая переделка заменяет отклонённую. Укажи в имени код, движение и версию, "
    "например a01_action_v02.mp4. Не перезаписывай оценённый файл. "
    "Записи движений владелец смотрит в «Анимации персонажа», остальное — в «Просмотре и оценке». Проверь, что новый ролик там виден. Разбор приложи к нему в «Комментарии агентов» "
    "через add_agent_comment, если это действие доступно. Укажи item_key из списка, agent, observation и issues. "
    "До финальной приёмки оставляй пробы отдельно от рабочей версии. "
    "Сверь замечания с текущим решением владельца. Оно имеет приоритет. "
    "Время изменения помогает заметить замену файла, но не подтверждает его содержимое."
)


class Track(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    prefix: str = Field(pattern=r"^[a-z]{1,8}$")
    title: str = Field(min_length=1, max_length=48)
    folders: list[list[str]] = Field(min_length=1, max_length=12)
    review_since: dict[str, date] = Field(default_factory=dict)


class Guide(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    stages: list[str] = Field(min_length=1, max_length=12)
    tracks: list[Track] = Field(min_length=1, max_length=32)


class Unreachable(OSError, ValueError):
    """A project is on the list, but its history does not open. Both kinds: who passes over a folder that is not there, and who
    answers a wrong request in words, are asked in one way."""


def _registered(state, pid, companion=None):
    """The companion of a registered project and its manifest; both registration coordinates have to match."""
    if not state or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}", pid):
        return None
    db = Path(state) / "buildbible.db"
    if not db.is_file():
        return None
    conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    try:
        row = conn.execute("SELECT root_path FROM projects_index WHERE project_id=?", (pid,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    root = Path(row[0]).resolve()
    if companion is not None and root != Path(companion).resolve():
        return None
    manifest = (root / ".buildbible/project.json").resolve()
    if not is_inside(manifest, root):
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        same = data["id"] == pid and Path(data["root_path"]).resolve() == root
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Unreachable("История проекта не открывается: папка, где она лежит, недоступна или описание проекта повреждено") from exc
    return (root, data) if same else None


def _sources(pid, data, private=False):
    for src in data["sources"]:
        path = Path(src.get("uri_or_path") or "")
        if (private or not src.get("is_private")) and src.get("project_id") == pid and path.is_absolute():
            yield src["source_id"], path.resolve()


def project(state, pid, companion=None):
    """The product folder of a registered project; matched before reading any project data."""
    found = _registered(state, pid, companion)
    return dict(_sources(pid, found[1])).get("product") if found else None


def roots(state, pid, private=False):
    """Every folder whose files the board may name: the companion and the open sources of the project. ``private``: for the
    screen of the owner alone, the closed ones too."""
    found = _registered(state, pid)
    return {"companion": found[0], **dict(_sources(pid, found[1], private))} if found else {}


def load(product):
    if not product:
        return None
    file = (product / GUIDE).resolve()
    if not is_inside(file, product) or not file.is_file():
        return None
    if file.stat().st_size > 65536:
        raise ValueError(GUIDE)
    guide = Guide.model_validate_json(file.read_text(encoding="utf-8-sig"))
    if len({t.prefix for t in guide.tracks}) != len(guide.tracks):
        raise ValueError(GUIDE)
    if len(set(guide.stages)) != len(guide.stages) or any(not s.strip() or len(s) > 80 for s in guide.stages):
        raise ValueError(GUIDE)
    for t in guide.tracks:
        if not t.review_since.keys() <= set(guide.stages):
            raise ValueError(GUIDE)
        folders = [f for step in t.folders for f in step]
        if (len(t.folders) != len(guide.stages) or any(not step for step in t.folders)
                or len(folders) != len(set(folders)) or len(folders) > 48):
            raise ValueError(GUIDE)
        for folder in folders:
            if (not re.fullmatch(r"[\w-]+(?:/[\w-]+)*", folder)
                    or not is_inside((product / folder).resolve(), product)):
                raise ValueError(GUIDE)
    return guide


def visible(folder, settings):
    root = settings.get("roots", {}).get("product", {})
    name = folder.casefold() + "/"

    def matches(prefixes):
        return any(name.startswith(p.casefold() + "/") for p in prefixes)

    return (not root.get("under") or matches(root["under"])) and not matches(root.get("skip", []))


def iterations(product, guide, settings, code=""):
    """Match only opted-in public presentation folders, never an arbitrary caller path."""
    found = {}
    for track in guide.tracks:
        if code and not re.fullmatch(track.prefix + NUMBER, code):
            continue
        for stage, folders in enumerate(track.folders):
            for folder in folders:
                if not visible(folder, settings):
                    continue
                directory = product / folder
                if not directory.is_dir() or directory.resolve() != directory:
                    continue
                for path in directory.iterdir():
                    match = re.fullmatch(rf"({track.prefix}{NUMBER})_[\w.-]+\.mp4", path.name.lower())
                    if not match or (code and match[1] != code):
                        continue
                    if path.is_symlink() or not path.is_file() or path.resolve() != path:
                        continue
                    key = "product:" + path.relative_to(product).as_posix()
                    group = found.setdefault(match[1], [[] for _ in guide.stages])
                    group[stage].append((path.stat().st_mtime, key))
    for group in found.values():
        for step in group:
            step.sort()
    return found


def series_name(code, track, group, info):
    keys = [key for step in group for _, key in step]
    manual = {info[k]["series"] for k in keys if info.get(k, {}).get("series")}
    if len(manual) > 1:
        return ""
    if manual:
        return next(iter(manual))
    title = info.get(keys[0], {}).get("title", "") if keys else ""
    if code in title.lower().split() and len(title) <= 120:
        return title
    return f"{track.title} · {code.upper()}"


def grouped_info(state, pid, info, settings=None):
    """Project defaults are a view. Never replace saved labels, group conflicts or verdicts."""
    product = project(state, pid)
    guide = load(product)
    if not guide:
        return info
    result = dict(info)
    for code, group in iterations(product, guide, settings or {}).items():
        if sum(map(len, group)) < 2:
            continue
        track = next(t for t in guide.tracks if re.fullmatch(t.prefix + NUMBER, code))
        series = series_name(code, track, group, info)
        if not series:
            continue
        for step in group:
            for _, key in step:
                if not info.get(key, {}).get("series"):
                    entry = info.get(key) or {"title": PurePosixPath(key).stem, "generator": ""}
                    result[key] = {**entry, "series": series}
    return result


CLOCK_TICK = 0.02  # Windows moves the clock a program reads every 16 ms and gives a file its time more finely


def outdated(record, modified):
    """The file was written after what the owner said of it: a verdict, a comment or remarks about its frames."""
    said = record.get("verdict") or str(record.get("comment") or "").strip() or record.get("remarks")
    return bool(said) and _said_after(record, modified - CLOCK_TICK) is None


def decision_time(record, modified):
    return _said_after(record, modified - CLOCK_TICK) if record.get("verdict") in ("like", "rework", "dislike") else None


def _said_after(record, modified):
    """When it was said, if that was after the file had been written, or the file has been found to be the same (``review_same``)."""
    try:
        stamp = datetime.fromisoformat(record["updated_at"])
        if stamp.tzinfo is not None and (stamp.timestamp() >= modified or abs(record.get("same_at", 0) - modified) <= 2 * CLOCK_TICK):
            return stamp
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        pass
    return None


def step_status(title, step, verdicts, previous, since):
    if not step:
        return "Следующий материал для показа — " + title
    last = None
    for modified, key in step:
        if modified <= previous:
            return "Стоп. Проверь соответствие исходнику и порядок версий — " + title
        record = verdicts.get(key, {})
        stamp = decision_time(record, modified)
        if not stamp:
            return f"Стоп. Нужна принятая итерация — {title} · {key}"
        # A reviewed revision can supersede a previous rejection, never an unseen file.
        previous = stamp.timestamp()
        last = record["verdict"], stamp
    if last[0] != "like":
        return "Стоп. Нужна принятая итерация — " + title
    if since and last[1].date() < since:
        return f"Стоп. Сверь с владельцем этап {title}. Оценка предшествует решению от {since}."
    return ""


def review_help(companion, state, code=""):
    from . import review_board as board
    code = code.strip().lower()
    if code and not re.fullmatch("[a-z]{1,8}" + NUMBER, code):
        raise ValueError("Нужен код из справки проекта, без пути.")
    manifest = json.loads((Path(companion) / ".buildbible/project.json").read_text(encoding="utf-8-sig"))
    pid = manifest["id"]
    product = project(state, pid, companion)
    guide = load(product)
    if not guide:
        return INTRO + "\nНет привязанной карты размещения. Проверь правила проекта и " + GUIDE + "."
    lines = [INTRO, f"Проект {pid} · пути от корня product", "Порядок проекта — " + " → ".join(guide.stages)]
    settings = board._load_board_settings(state, pid)
    if not code:
        for track in guide.tracks:
            dirs = [step[0] if visible(step[0], settings) else "папка скрыта" for step in track.folders]
            lines.append(f"{track.title} · {track.prefix}NN · " + " → ".join(dirs))
        return "\n".join(lines + ["NN — две цифры. Вызови review_help с кодом движения для проверки файлов и решений."])
    track = next((t for t in guide.tracks if re.fullmatch(t.prefix + NUMBER, code)), None)
    if not track:
        raise ValueError("Такого кода нет в карте проекта.")
    group = iterations(product, guide, settings, code).get(code, [[] for _ in guide.stages])
    info = board._load_media_info(state, pid)
    verdicts = board._load_verdicts(state, pid)
    name = series_name(code, track, group, info)
    if not name:
        return "\n".join(lines + ["Стоп. Для этого кода заданы разные серии. Проверь их с владельцем."])
    lines.append("Серия — " + name)
    from . import review_movements as movements
    saved = movements._read(state, pid)
    required = movements._required(saved, code, len(guide.stages))
    row = next((r for r in movements.movements(state, pid)["movements"] if r["code"].casefold() == code.casefold()), None)
    lines.append("Обязательный маршрут — " + " → ".join(guide.stages[i] for i in required))
    stop, previous = "", 0
    for i, (title, step, folders) in enumerate(zip(guide.stages, group, track.folders)):
        target = f"{folders[0]}/{code}_*.mp4" if visible(folders[0], settings) else "папка скрыта"
        lines.append(f"{title} · {target}")
        extra = [folder for folder in folders[1:] if visible(folder, settings)]
        if extra:
            lines.append("  Предыдущие варианты также ищи в " + ", ".join(extra))
        for modified, key in step:
            record = verdicts.get(key, {})
            verdict = record.get("verdict") or "нет оценки"
            old = outdated(record, modified)
            if old:
                verdict += " · проверь версию после оценки" if record.get("verdict") else " · файл новее замечаний"
            lines.append(f"  {key} · {verdict} · {record.get('comment', '')[:300]}")
            lines.extend(f"    замечание{' к прежней версии' if old else ''}: {r['says']}" for r in board.told(state, pid, record.get("remarks")) if not r["done"])
        if i not in required:
            lines.append("  Не требуется по маршруту владельца")
            continue
        if not row and not stop:
            if not visible(folders[0], settings):
                stop = "Стоп. Папка этапа скрыта в настройках доски — " + title
            else:
                stop = step_status(title, step, verdicts, previous, track.review_since.get(title))
                if not stop:
                    previous = decision_time(verdicts[step[-1][1]], step[-1][0]).timestamp()
    if row:
        # The board also knows companion files, direct routes and accepted current revisions.
        # The folder-only scan is a historical diagnostic, not another gate.
        now = row["now"]
        for i, attempts in enumerate(row["steps"]):
            if attempts and "review_covered_by" in attempts[-1]:
                witness = attempts[-1]["review_covered_by"]
                lines.append(f"{guide.stages[i]} — прежняя оценка сохранена. После даты перепроверки принят этап «{guide.stages[witness]}». Для новой попытки сначала проверь допуск.")
        if row.get("legacy_final"):
            lines.append("Финал принят ранее. Для новой работы сначала уточни маршрут и проверь допуск к ступени.")
        elif now["need"] == "done":
            lines.append("Обязательные ступени маршрута приняты. Перед поставкой сверь точные версии и замечания.")
        else:
            goal = guide.stages[now["stage"]]
            current = row["steps"][now["stage"]]
            item = current[-1] if current else {}
            if item.get("review_since"):
                lines.append(f"Нужна повторная оценка по решению от {item['review_since']}.")
            elif item.get("refusal_pending"):
                lines.append("Более поздняя попытка отклонена.")
            elif item.get("stale"):
                lines.append("После оценки изменился файл попытки или её модель.")
            if now["need"] == "make":
                lines.append(f"Следующий материал для показа — {goal}. Перед работой проверь допуск к этой ступени.")
            else:
                lines.append(f"Стоп. Нужна принятая итерация — {goal} · {now['need']}. "
                             "Продолжить далее можно после принятия этой ступени.")
    else:
        lines.append(stop or "По карте нет зарегистрированных попыток; сначала уточни маршрут.")
    return "\n".join(lines)
