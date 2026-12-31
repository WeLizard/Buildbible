"""Owner review inbox. Projection only, except for an explicit request for a specific file."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime

from . import review_board as board, review_guide as guide, review_movements as movements
from .review_video_index import _safe_file, _sha


def _requests(state, pid):
    return board._store_file(state, "review_requests", pid, "запросам на оценку")


def _receipts(state, pid):
    return board._store_file(state, "review_reply_reads", pid, "отметкам о прочтении")


def read_ids(state, pid):
    return list(board._verdicts_of(board.read_settled(_receipts(state, pid)))) if state else []


def read_replies(state, payload):
    """Owner acknowledgement of specific replies, independent of the file and its decision."""
    pid = board._validate_project_id(payload.get("project_id"))
    ids = payload.get("ids")
    if not state or not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise ValueError("Укажите прочитанные ответы")
    known = {n["id"] for notes in board._load_agent_comments(state, pid).values() for n in notes}
    if not set(ids) <= known:
        raise ValueError("Ответ не найден. Обновите список")

    def mark(data):
        data.update(dict.fromkeys(ids, True))

    board.update_json_file(_receipts(state, pid), board._verdicts_of, mark)
    return {"ok": True, "ids": ids}


def _status(key, bucket, reason, revision, **extra):
    # Optimistic concurrency, not authorization. Only the owner action can change a decision.
    data = json.dumps([key, bucket, reason, revision, extra], sort_keys=True).encode()
    return dict(bucket=bucket, protected=bucket == "history", reason=reason,
                token=hashlib.sha256(data).hexdigest(), **extra)


def _attempt(row, stage, attempt):
    now = row["now"]
    last = row["steps"][stage][-1]
    if attempt.get("integrity_error"):
        return "history", "Содержимое сохранённой ревизии изменилось. Нужна новая попытка."
    if attempt is not last:
        return "history", "Есть более новая попытка этого этапа."
    if attempt.get("review_covered_by") is not None:
        return "history", "Повторную проверку покрывает принятый следующий этап."
    if stage not in row["required"]:
        return "history", "Этап вне текущего маршрута."
    if row["legacy_final"] or now["need"] == "done":
        return "history", "Движение уже принято."
    if now["stage"] != stage:
        return "history", ("Этап уже пройден." if stage < now["stage"] else "Сначала нужен результат предыдущего этапа.")
    if now["need"] == "redo":
        return "history", "Решение сохранено. Ждём новую попытку."
    if now["need"] == "review":
        return "waits", ("Нужна повторная проверка этапа." if attempt.get("review_since") else
                         "Изменилась версия результата." if attempt["stale"] else "Текущий этап ждёт оценки.")
    return "history", "Ждём результат этапа."


def _gates(view, roots):
    out = {}
    for row in view["movements"]:
        # A media caption can make a synthetic row on projects without a map.
        if not (view["mapped"] or row["route_explicit"] or any(a["made"] for step in row["steps"] for a in step)):
            continue
        for stage, step in enumerate(row["steps"]):
            for a in step:
                key = a["key"]
                revision = [row["code"], row["required"], row["now"], stage, a["video"], a["model"],
                            movements._time(roots, a["model"]) if a["model"] else 0,
                            a["modified"], a["written"], a["updated_at"] if a["verdict"] or a.get("was") else "", a.get("binding"), a.get("review_since")]
                bucket, reason = _attempt(row, stage, a)
                if key in out:
                    bucket, reason = "history", "Файл относится к нескольким этапам. Проверьте привязку."
                    revision.append(out[key]["token"])
                out[key] = _status(key, bucket, reason, revision, stale=a["stale"],
                                   due=bool(a.get("review_since") and bucket == "waits"), modified=a["written"])
                if a["model"] and a["model"] != key:
                    out[a["model"]] = _status(a["model"], "history", "Оценивается вместе с видео.", revision)
    return out


def _answered(record, notes):
    try:
        return bool(record.get("verdict")) and any(
            datetime.fromisoformat(n["created_at"]) > datetime.fromisoformat(record["updated_at"]) for n in notes)
    except (ValueError, KeyError, TypeError):
        return False


def snapshot(state, pid, *, view=None, verdicts=None, comments=None, info=None, asking=None, only=None):
    if state is None:
        return {}
    roots = guide.roots(state, pid)
    if not roots:
        return {}
    if verdicts is None:
        verdicts = board._load_verdicts(state, pid)
    # Optional captions and replies have independent error banners on the board.
    if comments is None:
        try:
            comments = board._load_agent_comments(state, pid)
        except ValueError:
            comments = {}
    if info is None:
        try:
            info = board._load_media_info(state, pid)
        except ValueError:
            info = {}
    if view is None:
        view = movements._movements(state, pid, info=info, verdicts=verdicts)
    out = _gates(view, roots)
    if only in out:
        return out
    requests = board._verdicts_of(board.read_settled(_requests(state, pid)))
    series = defaultdict(list)
    for key, entry in info.items():
        name = entry.get("series")
        if name and (stamp := movements._time(roots, key)):
            series[name].append((stamp, key))
        if entry.get("made_from") not in (None, "", board.review_files.ALONE) and key not in out:
            out[key] = _status(key, "history", "Общая оценка с исходным материалом.", entry)
    for versions in series.values():
        latest = max(t for t, _ in versions)
        for t, key in versions:
            if t < latest and key not in out:
                out[key] = _status(key, "history", "Есть более новая версия серии.", [t, latest, verdicts.get(key)])
    # Only a deliberate request can promote an unbound item. Check supplemental roles
    # using the same index as the movement tool, never a basename or a date cutoff.
    if asking or (requests and (only is None or only in requests)):
        from .movement_binding import indexed_videos
        found = indexed_videos(state, pid, view, roots)
        for v in found["videos"]:
            key = v["key"]
            if (key == asking or key in requests) and key not in out and (v["role"] != "unassigned" or v["conflict"]):
                out[key] = _status(key, "history", v["reason"], [v["modified"], v.get("canonical"), verdicts.get(key)])
    candidates = requests.keys() | comments.keys() | ({asking} if asking else set())
    for key in candidates if only is None else candidates & {only}:
        if key in out:
            continue
        record = verdicts.get(key, {})
        modified = movements._time(roots, key)
        current = record.get("verdict") and not guide.outdated(record, modified)
        if current and (key in requests or _answered(record, comments.get(key, [])) or key == asking):
            out[key] = _status(key, "history", "Оценка сохранена. Ответ не меняет решение.", [modified, record])
        elif key in requests and (path := _safe_file(roots, key)):
            request = requests[key]
            if request["sha"] == _sha(path) and request["modified"] == modified:
                out[key] = _status(key, "waits", "Эта версия передана на оценку.", [request, record if record.get("verdict") else None],
                                   modified=modified, sha=request["sha"])
    return out


def request_review(state, payload):
    from .review_iterations import reserved_key
    pid = board._validate_project_id(payload.get("project_id"))
    key = board._validate_item_key(payload.get("item_key"))
    if not state or reserved_key(key):
        raise ValueError("Для этой версии нужна её серия приёмки")
    root, _, rel = key.partition(":")
    roots = guide.roots(state, pid)
    path = _safe_file(roots, key)
    if not path:
        raise ValueError("Нет доступа к файлу")
    listing = board._run_action("list_files", {"project_id": pid, "roots": [root]}, state)["roots"][root]
    folder, _, name = rel.rpartition("/")
    file = next((f for folders in listing.get("files", {}).values() for f in folders.get(folder, [])
                 if f["name"] == name), None)
    if not file or file.get("copy_of"):
        raise ValueError("Для оценки нужен отдельный исходный материал, видимый в просмотре")
    if file.get("earlier_of"):
        raise ValueError(f"Это прежняя версия: доска показывает её в карточке {root}:{file['earlier_of']}. На оценку подают рабочий файл")
    modified = movements.there(state, pid, key)
    if not (sha := _sha(path)):
        raise ValueError("Не удалось проверить версию файла")
    status = snapshot(state, pid, asking=key).get(key)
    if status:
        if status["bucket"] != "waits":
            raise ValueError(status["reason"])
    else:
        def add(data):
            data[key] = {"sha": sha, "modified": modified}
        board.update_json_file(_requests(state, pid), board._verdicts_of, add)
    return {"ok": True, "item_key": key, "sha256": sha, **_apart(state, pid, root, rel, listing)}


def _apart(state, pid, root, rel, listing):
    """A word to the agent when what it sends stands beside another take of the same work as a card of its own."""
    info = board._load_media_info(state, pid)
    series_of = lambda path: (info.get(f"{root}:{path}") or {}).get("series")  # noqa: E731
    if series_of(rel):
        return {}
    kind, cells = next((k, folders) for k, folders in listing["files"].items() if any(f["name"] == rel.rpartition("/")[2] for f in folders.get(rel.rpartition("/")[0], ())))
    others = board.review_files.takes_beside(rel, kind, cells)
    if not others:
        return {}
    return {"beside": [f"{root}:{p}" for p in others[:5]],
            "warning": "Рядом лежат другие попытки с тем же именем, а серии у файла нет: на доске это отдельные карточки. Если это версии одного результата, "
                       "дай им всем одну series через set_media_info: доска сложит их в одну карточку, новейшая сверху."}


def guard(state, pid, key, payload, about, *, remark=False):
    status = snapshot(state, pid, only=key).get(key)
    token = payload.get("review_token")
    if token and (not status or token != status["token"]):
        raise ValueError("Версия или этап изменились. Обновите список")
    if not status:
        if payload.get("reconsider"):
            raise ValueError("Обновите список перед пересмотром")
        return
    if status["protected"]:
        if remark or payload.get("reconsider") is not True or token != status["token"]:
            raise ValueError(status["reason"] + " Для изменения оценки выберите «Пересмотреть».")
    if token:
        if about["seen_updated_at"] is None:
            raise ValueError("Обновите список перед оценкой")
        about["strict_seen"] = True
    if not remark:
        if status.get("sha"):
            about["expected_sha256"] = status["sha"]
        if status.get("stale") or status.get("due"):
            about["new_version"] = True
        elif status["protected"]:
            about.update(reconsider=True, new_version=False)
