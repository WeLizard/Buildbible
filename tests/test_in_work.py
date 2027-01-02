"""Who already makes what (V-251): an open report «Беру: …» on GitHub, read by the Studio, by the command and by the page."""
from __future__ import annotations

import io
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from buildbible.onboarding import in_work, reporting, updates

ROOT = Path(__file__).resolve().parents[1]
HOME = reporting.community()["repository"]


def report(number, title, days=0, labels=(), **more):
    heard = datetime.now(timezone.utc) - timedelta(days=days, minutes=1)
    return {"number": number, "title": title, "body": "text " * 1000, "user": {"login": f"maker{number}"}, "labels": [{"name": name} for name in labels],
            "html_url": f"{HOME}/issues/{number}", "created_at": heard.isoformat().replace("+00:00", "Z"), "updated_at": heard.isoformat().replace("+00:00", "Z"), **more}


@pytest.fixture
def github(monkeypatch):
    """What GitHub answers; an exception instead of a list is raised."""
    said = {"reports": [], "asked": []}

    def answer(url, timeout=0):
        said["asked"].append(url)
        if isinstance(said["reports"], Exception):
            raise said["reports"]
        return io.BytesIO(json.dumps(said["reports"]).encode("utf-8"))
    monkeypatch.setattr(updates, "_open", answer)
    monkeypatch.setattr(in_work, "_kept", {"at": 0.0, "claims": []})
    return said


def test_only_reports_that_take_a_thing_are_in_the_list(tmp_path, github):
    github["reports"] = [report(1, "Беру: Мастерская одежды"), report(2, "Сделаю сам", labels=["in work"]), report(3, "Кнопка серая", labels=["bug"]),
                         report(4, "Беру: правка", pull_request={"url": "…"}), report(5, "Беру: Сад", days=20)]
    told = in_work.listing(tmp_path)
    assert [(c["number"], c["title"], c["by"]) for c in told["claims"]] == [(1, "Мастерская одежды", "maker1"), (2, "Сделаю сам", "maker2"), (5, "Сад", "maker5")]
    assert all(len(c["text"]) <= in_work.ENOUGH for c in told["claims"])
    said = in_work.text(told)
    assert "Мастерская одежды: занято. Делает maker1" in said and "Сад: без вестей 20 дн., можно подхватить" in said
    in_work.listing(tmp_path)
    assert len(github["asked"]) == 1, "the same answer serves everybody for a while"
    assert github["asked"][0].startswith("https://api.github.com/repos/") and "?state=open" in github["asked"][0]


def test_no_network_and_the_switched_off_questions(tmp_path, github):
    github["reports"] = OSError("no network")
    assert in_work.listing(tmp_path)["how"] == "silent" and in_work.UNKNOWN in in_work.text(in_work.listing(tmp_path))
    updates._put(tmp_path, auto=False)
    asked, github["reports"] = len(github["asked"]), [report(1, "Беру: Сад")]
    assert in_work.listing(tmp_path)["how"] == "off" and len(github["asked"]) == asked, "the owner has turned the questions off"
    assert len(in_work.listing(tmp_path, asked=True)["claims"]) == 1, "but a press of the button asks"


def test_the_draft_that_takes_a_thing_says_nothing_of_the_computer(tmp_path):
    told = reporting.draft("take", {"what": "Мастерская одежды\nhttps://welizard.github.io/Buildbible/#wardrobe"}, state_dir=tmp_path)
    assert told["title"] == "Беру: Мастерская одежды" and "#wardrobe" in told["body"] and "Версия и система" not in told["body"]
    assert "template=take.yml" in told["url"] and f"&{reporting.FACTS}=" not in told["url"]
    for address in ("https://welizard.github.io/Buildbible/#token=abc", "https://example.com/page#wardrobe"):
        assert "#" not in reporting.draft("take", {"what": address}, state_dir=tmp_path)["parts"][0]["text"], "only a card of our own page keeps what follows #"
    assert reporting.draft("take", {"what": "Сад"}, "Беру: Сад", tmp_path)["title"] == "Беру: Сад"


def test_the_form_sets_the_label_and_the_title_the_list_looks_for():
    rules = in_work.rules()
    form = (ROOT / ".github" / "ISSUE_TEMPLATE" / rules["template"]).read_text(encoding="utf-8")
    assert f'labels: ["{rules["label"]}"]' in form and re.search(rf'^title: "{rules["prefix"]}"$', form, re.M)
    assert rules["future"] in form
    assert rules["first"].startswith(rules["repository"] + "/issues?q=")


def test_the_studio_answers_it_from_outside_too(tmp_path, github):
    from fastapi.testclient import TestClient
    from buildbible.server import mobile_device, public_policy
    from buildbible.server.app import create_app
    github["reports"] = [report(1, "Беру: Сад")]
    app = create_app(tmp_path / "buildbible.db")
    client = TestClient(app)
    assert client.get("/api/stubs/in-work").status_code == 401 and not github["asked"]
    client.get("/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
    told = client.get("/api/stubs/in-work").json()
    assert told["how"] == "ok" and told["claims"][0]["title"] == "Сад" and told["rules"] == in_work.rules()
    assert "/api/stubs/in-work" in public_policy._READ_GLOBAL and "/api/stubs/in-work" in mobile_device.READ_GLOBAL
