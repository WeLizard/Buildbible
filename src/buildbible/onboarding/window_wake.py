"""Owner requests a desktop wake; the duty queue remains the only source of work.

A wake stores delivery evidence, not work. The app connector receives a fixed
prompt pointing to an existing project MCP, never the owner's queue text.
An ambiguous dispatch is never sent twice. The agent completes events via the
existing duty_take/duty_finish tools, not by acknowledging a transport call.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Callable, Any
from . import changes as ch, duty
from ..storage.safe_io import read_settled

_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}$")
_ACTIVE = {"pending", "sending", "sent", "uncertain"}


def _dir(companion: Path) -> Path:
    return Path(companion) / "duty"


def _binding(companion: Path) -> dict:
    row = ch._read_json(_dir(companion) / "window-wake-binding.json", {})
    if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("client", "server", "title")):
        return {}
    if (
        not _NAME.fullmatch(row["client"])
        or not _NAME.fullmatch(row["server"])
        or not row["server"].startswith(("buildbible-", "bb-window-"))
        or not 1 <= len(row["title"].strip()) <= 160
    ):
        return {}
    return {k: row[k] for k in ("client", "server", "title")}


def _read(companion: Path) -> dict:
    path = _dir(companion) / "window-wake.json"
    try:
        body = read_settled(path)
        if body is None:
            return {}
        row = json.loads(body.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Повреждён журнал пробуждения; автоматическая отправка остановлена") from exc
    if (
        not isinstance(row, dict)
        or not re.fullmatch(r"wake-[0-9a-f]{16}", str(row.get("id")))
        or not all(isinstance(row.get(k), str) and _NAME.fullmatch(row[k]) for k in ("client", "server"))
        or not isinstance(row.get("state"), str)
        or row["state"] not in _ACTIVE | {"not_needed", "complete", "settled"}
        or not isinstance(row.get("events"), list)
        or not row["events"]
        or not all(isinstance(e, str) and duty.EVENT_ID.fullmatch(e) for e in row["events"])
        or len(set(row["events"])) != len(row["events"])
    ):
        raise ValueError("Повреждён журнал пробуждения; автоматическая отправка остановлена")
    return row


def _write(companion: Path, row: dict) -> dict:
    ch._write_json(_dir(companion) / "window-wake.json", row)
    return dict(row)


def bind(companion: Path, client: str, server: str, title: str) -> dict:
    """Explicit local setup; does not launch anything or change duty settings."""
    if (
        not _NAME.fullmatch(client)
        or not _NAME.fullmatch(server)
        or not server.startswith(("buildbible-", "bb-window-"))
    ):
        raise ValueError("Invalid desktop binding")
    if not isinstance(title, str) or not title.strip() or len(title) > 160:
        raise ValueError("Invalid desktop label")
    with duty._lock(companion):
        if _view(companion, _read(companion)).get("state") in _ACTIVE:
            raise ValueError("An existing wake is unresolved")
        row = {"client": client, "server": server, "title": title}
        ch._write_json(_dir(companion) / "window-wake-binding.json", row)
        return row


def _remaining(companion: Path, row: dict) -> list:
    ids = set(row.get("events", []))
    return [e for e in duty.inbox(companion) if e["id"] in ids and e["status"] in ("pending", "taken")]


def _view(companion: Path, row: dict) -> dict:
    row = dict(row)
    if row.get("state") == "pending":
        at = duty._parse_time(row.get("at"))
        if at is None or (duty._utc() - at).total_seconds() > 900:
            row["state"] = "not_needed"
    if row.get("state") == "sending":
        at = duty._parse_time(row.get("dispatch_started_at"))
        if at is None or (duty._utc() - at).total_seconds() > 90:
            row["state"] = "uncertain"
    if row.get("state") in ("sent", "uncertain") and row.get("events") and not _remaining(companion, row):
        by_id = {e["id"]: e for e in duty.inbox(companion, limit=500)}
        worker = f"window:{row['client']}:{row['id']}"
        completed = all(
            by_id.get(e, {}).get("status") == "done"
            and by_id[e].get("outcome") == "done"
            and by_id[e].get("taken_by") == worker
            for e in row["events"]
        )
        row["state"] = "complete" if completed else "settled"
    return row


def status(companion: Path) -> dict:
    try:
        row = _view(companion, _read(companion))
    except ValueError:
        row = {"state": "invalid"}
    # Do not expose raw stdout, local paths or authentication data.
    binding = _binding(companion)
    reason = ""
    if binding and row.get("state") not in _ACTIVE | {"invalid"}:
        try:
            if not _ready(companion):
                reason = "Нет ожидающих событий для окна агента"
        except ValueError as exc:
            reason = str(exc)
    return {
        "state": row.get("state", "idle"),
        "binding": binding,
        "unavailable": reason,
        **{k: row[k] for k in ("id", "at", "events") if k in row},
    }


def _ready(companion: Path) -> list:
    s = duty.settings(companion)
    if not duty.master_on() or not s["enabled"] or s["worker"] != "window" or s["paused"]:
        raise ValueError("Включите дежурство в режиме окна агента")
    if s["allow_edits"]:
        raise ValueError("Первый этап пробуждения поддерживает только чтение")
    rows = duty.inbox(companion)
    if any(e["status"] == "taken" for e in rows):
        raise ValueError("Другой исполнитель уже держит события")
    return [e for e in rows if e["status"] == "pending" and duty._eligible(e, s, "window")]


def request(companion: Path) -> dict:
    """Owner-only explicit request. No a priori event claim, no model call."""
    with duty._lock(companion):
        binding = _binding(companion)
        if not binding:
            raise ValueError("Сначала подключите адаптер окна агента")
        existing = _view(companion, _read(companion))
        if existing.get("state") in _ACTIVE:
            return existing
        rows = _ready(companion)
        if not rows:
            raise ValueError("Нет ожидающих событий")
        return _write(
            companion,
            {
                "id": "wake-" + uuid.uuid4().hex[:16],
                "state": "pending",
                "events": [e["id"] for e in rows],
                "at": duty._iso(duty._utc()),
                "client": binding["client"],
                "server": binding["server"],
            },
        )


def run_once(companion: Path, send: Callable[[str], str]) -> dict:
    """Sidecar delivery. Claim durably before crossing the process boundary."""
    with duty._lock(companion):
        row = _read(companion)
        if row.get("state") != "pending":
            return _view(companion, row)
        if _view(companion, row)["state"] == "not_needed":
            return _write(companion, {**row, "state": "not_needed"})
        binding = _binding(companion)
        try:
            rows = _ready(companion)
        except ValueError:
            return _write(companion, {**row, "state": "not_needed"})
        if row.get("server") != binding.get("server") or row.get("client") != binding.get("client"):
            return _write(companion, {**row, "state": "not_needed"})
        if not set(row["events"]).issubset({e["id"] for e in rows}):
            return _write(companion, {**row, "state": "not_needed"})
        row = _write(companion, {**row, "state": "sending", "dispatch_started_at": duty._iso(duty._utc())})
    prompt = (
        f"BuildBible: owner explicitly requested a desktop wake {row['id']}. "
        f"Use only MCP server {row['server']} for this project. "
        f"Call duty_take with wake_id={row['id']}; if no work, stop. Follow the project instructions for read-only work. "
        "Do not modify product files, run shell commands, or contact services. "
        f"Return the result via duty_finish with wake_id={row['id']} and the exact event IDs; if blocked, do not report completion."
    )
    try:
        conversation = send(prompt)
        if not isinstance(conversation, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", conversation):
            raise ValueError("No verifiable conversation ID")
        updates = {"state": "sent", "conversation_id": conversation}
    except Exception:
        # Even a timeout or nonzero exit may have created a conversation. Never retry.
        updates = {"state": "uncertain"}
    with duty._lock(companion):
        latest = _read(companion)
        if latest.get("id") != row["id"] or latest.get("state") != "sending":
            return _view(companion, latest)
        return _write(companion, {**latest, **updates})


def restricted(companion: Path, agent: str) -> bool:
    # A missing or unreadable binding must never unlock the general MCP surface.
    return agent == "antigravity-wake" or _binding(companion).get("client") == agent


def _bound_row(companion: Path, agent: str, wake_id: str | None) -> dict:
    row = _read(companion)
    binding = _binding(companion)
    if (
        binding.get("client") != agent
        or binding.get("server") != row.get("server")
        or not wake_id
        or row.get("id") != wake_id
        or row.get("client") != agent
    ):
        raise ValueError("Desktop wake identifier does not match this request")
    return row


def take_bound(companion: Path, agent: str, wake_id: str | None) -> dict:
    """Grant only the events captured by this exact wake, even after a delayed message."""
    row = _bound_row(companion, agent, wake_id)
    if row["state"] not in ("sending", "sent", "uncertain"):
        return {"events": [], "why": "запрос ещё не отправлен или снят"}
    worker = f"window:{agent}:{wake_id}"

    def select(pending):
        # Called inside the existing queue lock: recheck the durable request and owner mode.
        current = _bound_row(companion, agent, wake_id)
        settings = duty.settings(companion)
        if (
            current["state"] not in ("sending", "sent", "uncertain")
            or not duty.master_on()
            or not settings["enabled"]
            or settings["worker"] != "window"
            or settings["paused"]
            or settings["allow_edits"]
        ):
            raise ValueError("Desktop wake no longer authorized")
        scope = set(current["events"])
        return [e for e in pending if e["id"] in scope and duty._eligible(e, settings, "window")]

    try:
        events = duty.take(companion, worker, select)
    except duty.Busy:
        return {"events": [], "why": "события уже разбирает другой работник"}
    return {"events": events, "why": None if events else "событий нет"}


def render_take(companion: Path, agent: str, wake_id: str | None) -> str:
    taken = take_bound(companion, agent, wake_id)
    if not taken["events"]:
        return duty.render_take(companion, taken)
    # The general renderer suggests other MCP tools, which are unavailable here.
    lines = [f"Только чтение. Код поручения {wake_id}. Никаких внешних отправок или изменений файлов."]
    lines += [f"- `{e['id']}` {e['text'][:3000]}" for e in taken["events"]]
    if instructions := duty.instructions(companion).strip():
        lines.append(instructions)
    lines.append(
        f"Когда закончишь, передай итог в duty_finish с wake_id={wake_id} и кодами выполненных событий."
    )
    return "\n".join(lines)


def finish_bound(companion: Path, agent: str, wake_id: str | None, event_ids: list, summary: str) -> list:
    row = _bound_row(companion, agent, wake_id)
    if not set(event_ids).issubset(set(row["events"])):
        raise ValueError("Event belongs to a different desktop wake")
    return duty.finish(companion, event_ids, f"window:{agent}:{wake_id}", summary)
