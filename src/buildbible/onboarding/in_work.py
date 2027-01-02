"""Who makes what of BuildBible now: an open report «Беру: …» on GitHub is a thing somebody has taken.

The list lives where the reports live, so nothing of ours runs for it. What makes a report such a one is data
(``in_work`` in ``catalog/community.json``): its label, or the beginning of its title — a stranger's agent cannot set labels.
A report nobody wrote in for ``quiet_days`` keeps its author, but the others may pick the thing up.
The page of future tools asks GitHub itself (``web/in-work.js``), the Studio and ``buildbible in-work`` ask here.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .reporting import community, kind_of

FRESH = 300          # GitHub answers sixty questions an hour to an address: the same list serves everybody for five minutes
ENOUGH = 2_000       # of a report's text: the link to the card stands at its beginning
UNKNOWN = "GitHub не ответил, поэтому не видно, кто что делает."

_kept: Dict[str, Any] = {"at": 0.0, "claims": []}
_asking = threading.Lock()


def rules() -> Dict[str, Any]:
    """What a page needs to know: where to ask, what to look for and the form that takes a thing."""
    known = community()
    return {**known["in_work"], "template": kind_of(known["in_work"]["kind"])["template"], "repository": known["repository"], "future": known["future"],
            "first": known["first"]}


def _claim(issue: Dict[str, Any], known: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    title, labels = str(issue.get("title") or ""), [label.get("name") for label in issue.get("labels") or []]
    if issue.get("pull_request") or not (title.startswith(known["prefix"].strip()) or known["label"] in labels):
        return None
    return {"number": int(issue["number"]), "title": title.removeprefix(known["prefix"].strip()).strip(), "by": str((issue.get("user") or {}).get("login") or ""),
            "page": str(issue["html_url"]), "since": str(issue["created_at"]), "heard": str(issue["updated_at"]), "text": str(issue.get("body") or "")[:ENOUGH]}


def ask() -> List[Dict[str, Any]]:
    """The open reports of the public home, those that take a thing; a fresh answer is not asked for again."""
    from .updates import _open
    known = rules()
    with _asking:
        if 0 <= time.monotonic() - _kept["at"] < FRESH and _kept["at"]:
            return _kept["claims"]
        api = known["repository"].replace("https://github.com/", "https://api.github.com/repos/", 1)
        with _open(f"{api}/issues?state=open&sort=updated&per_page=100", 8) as answer:
            found = [_claim(issue, known) for issue in json.loads(answer.read(20_000_000).decode("utf-8"))]
        _kept.update(at=time.monotonic(), claims=[claim for claim in found if claim])
        return _kept["claims"]


def listing(state: Path, asked: bool = False) -> Dict[str, Any]:
    """{claims, rules, how}. ``how``: «ok»; «silent» — GitHub did not answer; «off» — the owner has turned off the questions to
    GitHub (the same switch as for new versions), and the list waits until a person asks for it."""
    from .updates import _saved
    if not asked and not _saved(state).get("auto", True):
        return {"claims": [], "rules": rules(), "how": "off"}
    try:
        return {"claims": ask(), "rules": rules(), "how": "ok"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"claims": [], "rules": rules(), "how": "silent"}


def quiet_days(claim: Dict[str, Any], now: Optional[datetime] = None) -> int:
    """Whole days since somebody wrote in the report."""
    heard = datetime.fromisoformat(claim["heard"].replace("Z", "+00:00"))
    return max(0, ((now or datetime.now(timezone.utc)) - heard).days)


def text(told: Dict[str, Any]) -> str:
    """The list for an agent in a terminal."""
    page = f"{told['rules']['repository']}/issues"
    if told["how"] != "ok":
        return f"{UNKNOWN} Посмотрите сами: {page}"
    lines = []
    for claim in told["claims"]:
        days = quiet_days(claim)
        state = f"без вестей {days} дн., можно подхватить" if days >= told["rules"]["quiet_days"] else "занято"
        lines.append(f"- {claim['title']}: {state}. Делает {claim['by']} с {claim['since'][:10]}, {claim['page']}")
    return "\n".join(["Сейчас делают:", *lines] if lines else ["Сейчас никто ничего не взял."]) + "\n\nЗанять дело: buildbible issue-draft --kind take. Отправляет человек или агент после его «да».\nНебольшие дела для первого раза: " + told["rules"]["first"]
