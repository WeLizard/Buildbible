"""The example of docs/MAKE_A_TOOL.md works as it is written there: added from its folder, it does everything a tool does."""
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible import cli
from buildbible.onboarding import jobs, tool_check
from buildbible.server.app import create_app

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "subtitle-shift"
SRT = "1\n00:00:01,000 --> 00:00:03,000\nПривет.\n\n2\n00:00:04,000 --> 00:00:06,500\nКуда едем?\n"
HERE = {"Origin": "http://127.0.0.1"}


@pytest.fixture
def given(tmp_path):
    folder = tmp_path / "given" / "subtitle-shift"
    shutil.copytree(EXAMPLE, folder, ignore=shutil.ignore_patterns("__pycache__"))
    return folder


@pytest.fixture
def studio(tmp_path):
    product = tmp_path / "film"
    (product / "video").mkdir(parents=True)
    (product / "video" / "ep1.srt").write_text(SRT, encoding="utf-8")
    state = tmp_path / "state"
    app = create_app(state / "buildbible.db")
    client = TestClient(app, base_url="http://127.0.0.1", headers=HERE)
    client.get("/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
    made = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "companion")})
    client.project = made.json()["project_id"]
    client.companion = tmp_path / "companion"
    yield client
    for plugin in jobs.list_plugins(state):   # the registers are one for the whole process: the next test starts without this tool
        jobs.forget_plugin_path(state, Path(plugin["path"]))


def add(client, folder):
    return client.post("/api/workbench/plugins", json={"path": str(folder)})


def tool_of(client, tool_id="subtitle-shift"):
    return next((t for t in client.get("/api/workbench/tools").json()["tools"] if t["id"] == tool_id), None)


def test_the_example_is_what_the_check_calls_whole(capsys):
    assert cli.main(["tool-check", str(EXAMPLE)]) == 0
    out = capsys.readouterr().out
    assert "«Сдвиг субтитров»" in out and "Всё на месте" in out
    assert "subtitle-shift" not in jobs.TOOLS   # a check leaves nothing registered


def test_the_folder_becomes_a_tool_that_works_and_can_be_taken_away(studio, given):
    added = add(studio, given)
    assert added.status_code == 201, added.text
    assert added.json()["plugins"] == [{"path": str(given), "problem": "", "tools": [{"id": "subtitle-shift", "title": "Сдвиг субтитров"}]}]
    tool = tool_of(studio)
    assert tool["group"] == "media" and tool["icon"] == "words" and tool["ui_url"]
    page = studio.get("/api/workbench/ui/subtitle-shift/")
    assert page.status_code == 200 and "page.mjs" in page.text and studio.get("/api/workbench/ui/subtitle-shift/page.mjs").status_code == 200

    act = lambda name, **said: studio.post("/api/workbench/tools/subtitle-shift/action", json={"action": name, "payload": {"project": studio.project, **said}})
    files = act("files")
    assert files.status_code == 200 and files.json()["files"] == ["video/ep1.srt"], files.text

    asset = f"ep1@{jobs.add_asset_bytes(studio.companion, 'owner', 'ep1', 'ep1.srt', SRT.encode())['sha']}"
    seen = act("look", subtitles=asset, shift_s=2.5).json()
    assert seen["count"] == 2 and seen["cues"][0]["start"] == "00:00:03,500" and seen["letters"] == ""

    job = jobs.start_job(studio.companion, "owner", "subtitle-shift", {"subtitles": asset}, {"shift_s": 2.5})
    assert job["status"] == "preview", job
    made = studio.companion / "jobs" / job["id"] / job["outputs"]["subtitles"]["file"]
    assert made.read_text(encoding="utf-8").startswith("1\n00:00:03,500 --> 00:00:05,500\nПривет.")
    assert (studio.companion.parent / "film" / "video" / "ep1.srt").read_text(encoding="utf-8") == SRT   # the project is not touched

    memo = studio.get(f"/api/connected/{studio.project}/tools/subtitle-shift/guide").json()
    assert "SRT" in memo["guide"] and [a["name"] for a in memo["actions"]] == ["look"]

    gone = studio.delete("/api/workbench/plugins", params={"path": str(given)})
    assert gone.status_code == 200 and gone.json()["plugins"] == [] and tool_of(studio) is None
    assert (given / "pyproject.toml").is_file()
    assert studio.delete("/api/workbench/plugins", params={"path": str(given)}).status_code == 404


def test_a_change_in_any_file_of_the_tool_is_seen_without_a_restart(studio, given):
    add(studio, given)
    rules = given / "subtitle_shift" / "srt.py"
    before = tool_of(studio)["title"]
    operations = given / "subtitle_shift" / "operations.py"
    operations.write_text(operations.read_text(encoding="utf-8").replace("Сдвиг субтитров", "Сдвиг реплик"), encoding="utf-8")
    rules.write_text(rules.read_text(encoding="utf-8") + "\nMARK = 'новый'\n", encoding="utf-8")
    assert studio.post("/api/workbench/reload").status_code == 200
    assert before == "Сдвиг субтитров" and tool_of(studio)["title"] == "Сдвиг реплик"
    import sys
    assert sys.modules["subtitle_shift.srt"].MARK == "новый"


def test_the_same_tool_from_another_place_replaces_the_first(studio, given, tmp_path):
    """A folder was moved, or a newer copy was given: the files that are read are those of the folder in the list."""
    add(studio, given)
    newer = tmp_path / "newer" / "subtitle-shift"
    shutil.copytree(given, newer, ignore=shutil.ignore_patterns("__pycache__"))
    code = newer / "subtitle_shift" / "operations.py"
    code.write_text(code.read_text(encoding="utf-8").replace("Сдвиг субтитров", "Сдвиг субтитров 2"), encoding="utf-8")
    both = add(studio, newer)
    assert both.status_code == 422 and str(given) in both.json()["detail"]   # two at once: Python would run the first for both
    studio.delete("/api/workbench/plugins", params={"path": str(given)})
    assert add(studio, newer).status_code == 201 and tool_of(studio)["title"] == "Сдвиг субтитров 2"


def test_a_broken_tool_says_why_and_the_others_stay(studio, given):
    broken = given / "subtitle_shift" / "operations.py"
    whole = broken.read_text(encoding="utf-8")
    broken.write_text("import nothing_like_this\n", encoding="utf-8")
    told = add(studio, given).json()["plugins"][0]
    assert told["tools"] == [] and "nothing_like_this" in told["problem"]
    assert studio.get("/api/workbench/tools").json()["tools"], "the other tools are gone"
    broken.write_text(whole, encoding="utf-8")
    studio.post("/api/workbench/reload")
    assert tool_of(studio) and studio.get("/api/workbench/plugins").json()["plugins"][0]["problem"] == ""


def test_an_id_that_is_taken_is_not_given_away(studio, given):
    names = given / "subtitle_shift" / "operations.py"
    names.write_text(names.read_text(encoding="utf-8").replace('"subtitle-shift"', '"textures"'), encoding="utf-8")
    ours = tool_of(studio, "textures")
    told = add(studio, given).json()["plugins"][0]
    assert "textures" in told["problem"] and "другой id" in told["problem"]
    assert tool_of(studio, "textures")["title"] == ours["title"]


def test_a_folder_without_a_tool_is_refused_in_words(studio, tmp_path):
    (tmp_path / "empty").mkdir()
    refused = add(studio, tmp_path / "empty")
    assert refused.status_code == 422 and "pyproject.toml" in refused.json()["detail"]
    assert studio.get("/api/workbench/plugins").json() == {"plugins": []}


def test_the_check_shows_the_memo_as_an_agent_will_read_it(given):
    told = tool_check.check(given)
    assert told["problems"] == told["advice"] == []
    memo = told["memo"][0]
    assert memo.count("# Сдвиг субтитров") == 1 and "## Порядок" in memo and "shift_s — на сколько" in memo
    assert "Файл не создаётся. Поля:" in memo, "две точки подряд"
    assert memo in tool_check.text(told, memo=True) and memo not in tool_check.text(told)


def test_the_check_names_what_keeps_a_tool_out_and_what_is_left_to_do(given):
    page = given / "subtitle_shift" / "ui" / "index.html"
    page.write_text(page.read_text(encoding="utf-8").replace("</body>", '<script>alert(1)</script><img src="https://example.com/a.png"></body>'), encoding="utf-8")
    code = given / "subtitle_shift" / "operations.py"
    code.write_text(code.read_text(encoding="utf-8").replace('group="media"', 'group="nowhere"'), encoding="utf-8")
    (given / "subtitle_shift" / "guide.md").write_text("коротко", encoding="utf-8")
    look = given / "subtitle_shift" / "ui" / "page.css"
    look.write_text(look.read_text(encoding="utf-8") + "\n@media (max-width: 500px) { .ss-list, .rt-list { padding: .5em; } }\n.k-panel.is-over { color: red; } /* .rt-head */\n", encoding="utf-8")
    told = tool_check.check(given)
    assert len(told["problems"]) >= 2 and "index.html" in " ".join(told["problems"])
    assert any("nowhere" in a for a in told["advice"]) and any("памятка" in a for a in told["advice"])
    same = [a for a in told["advice"] if "studio.css" in a]
    assert len(same) == 1 and ".rt-list" in same[0], "имя, занятое общим видом Студии, меняет чужую страницу молча"
    assert not any(own in same[0] for own in (".ss-list", ".k-panel", ".is-over", ".rt-head")), same[0]
    json.dumps(told)
