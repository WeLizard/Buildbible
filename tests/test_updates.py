"""BuildBible sees its newer version, brings the right file and never starts a wrong one."""
import hashlib
import io
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from buildbible.onboarding import updates
from buildbible.onboarding.reporting import community
from buildbible.server.app import create_app

REPOSITORY = community()["repository"]
SETUP = b"MZ the installer of the next version"
SUM = hashlib.sha256(SETUP).hexdigest()
NAME = "BuildBible-Setup-99.1.0.exe"
BODY = "Скачайте файл внизу.\r\n\r\n### Что нового\r\n- **Обновление** одной кнопкой\r\n"


def release(**changed):
    files = f"{REPOSITORY}/releases/download/v99.1.0/"
    return {"tag_name": "v99.1.0", "body": BODY, "published_at": "2027-01-02T10:00:00Z", "assets": [
        {"name": NAME, "size": len(SETUP), "digest": f"sha256:{SUM}", "browser_download_url": files + NAME},
        {"name": NAME + ".sha256", "size": 94, "browser_download_url": files + NAME + ".sha256"}], **changed}


@pytest.fixture
def web(monkeypatch):
    """The public home: what is asked and what it answers."""
    class Web(dict):
        asked: list = []
    pages = Web({"/releases/latest": json.dumps(release()).encode(), NAME: SETUP, NAME + ".sha256": f"{SUM}  {NAME}\n".encode()})
    pages.asked = []

    def answer(url, timeout=0):
        pages.asked.append(url)
        found = next((pages[end] for end in sorted(pages, key=len, reverse=True) if url.endswith(end)), None)
        if found is None:
            raise OSError("no such page")
        return io.BytesIO(found)
    monkeypatch.setattr(updates, "_open", answer)
    return pages


@pytest.fixture
def itself(monkeypatch):
    """The installed program; the installer is not started, only written down."""
    started = []
    monkeypatch.setattr(updates, "installed", lambda: True)
    monkeypatch.setattr(updates, "_launch", lambda setup, port, log: started.append((setup, port, setup.read_bytes())) or 0)
    updates._work.clear()
    updates._work["step"] = ""
    yield started
    updates.stop()
    wait_for(lambda: not updates._work["step"])


def wait_for(what, seconds=10):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if what():
            return True
        time.sleep(0.02)
    return False


@pytest.mark.parametrize("older, newer", [("0.9.2", "0.10.0"), ("v0.2.0", "0.2.1"), ("0.3.0-beta", "0.3.0"), ("0.2", "0.2.1")])
def test_versions_are_compared_as_numbers(older, newer):
    assert updates.number(older) < updates.number(newer) and updates.number("1.0") == updates.number("v1.0.0")


def test_a_newer_version_is_seen_with_its_news(tmp_path, web, itself):
    assert updates.overview(tmp_path, look=False)["newer"] is None
    updates.ask(tmp_path)
    now = updates.overview(tmp_path, look=False)
    assert now["can"] and now["newer"]["version"] == "99.1.0" and now["newer"]["size"] == len(SETUP)
    assert now["newer"]["news"].startswith("### Что нового") and now["newer"]["page"] == f"{REPOSITORY}/releases/tag/v99.1.0"
    assert web.asked == ["https://api.github.com/repos/" + REPOSITORY.removeprefix("https://github.com/") + "/releases/latest"]


def test_the_first_day_nothing_is_asked(tmp_path, web, itself):
    began = time.time()
    for _ in range(3):
        now = updates.overview(tmp_path)
        assert now["auto"] and not now["asked_at"] and 0 <= now["first_at"] - began - updates.ASK_EVERY < 60
    time.sleep(0.1)
    assert not web.asked
    updates.ask(tmp_path)                                         # the button asks at any time
    assert len(web.asked) == 1 and updates.overview(tmp_path)["first_at"] is None


@pytest.mark.parametrize("way", ["setup", "sources"])
def test_the_program_asks_once_a_day_until_told_not_to(tmp_path, web, itself, monkeypatch, way):
    monkeypatch.setattr(updates, "installed", lambda: way == "setup")     # who took the sources hears of a new version as well
    updates._put(tmp_path, tried_at=time.time() - 2 * updates.ASK_EVERY)
    for _ in range(3):
        updates.overview(tmp_path)
        assert wait_for(lambda: updates._saved(tmp_path).get("asked_at"))
    assert len(web.asked) == 1
    updates._put(tmp_path, tried_at=time.time() - 2 * updates.ASK_EVERY)
    updates.set_auto(tmp_path, False)
    updates.overview(tmp_path)
    time.sleep(0.1)
    assert len(web.asked) == 1


@pytest.mark.parametrize("way", ["git", "archive"])
def test_a_copy_of_the_sources_is_told_how_to_come_to_the_new_version(tmp_path, web, monkeypatch, way):
    root = tmp_path / "my copy"
    (root / ".git" if way == "git" else root).mkdir(parents=True)
    monkeypatch.setattr(updates, "sources", lambda: root)
    updates.ask(tmp_path)
    now = updates.overview(tmp_path, look=False)
    assert now["newer"]["version"] == "99.1.0" and not now["can"] and now["by_hand"]["way"] == way
    if way == "git":
        pull, put = now["by_hand"]["commands"]
        assert pull == f'git -C "{root}" pull' and put.endswith(f'-m pip install -e "{root}[workbench]"')
    else:
        assert now["by_hand"]["archive"] == f"{REPOSITORY}/archive/refs/tags/v99.1.0.zip"
    with pytest.raises(updates.Refused):
        updates.begin(tmp_path, 8801, lambda: [])


def test_no_network_is_said_and_what_was_known_stays(tmp_path, web, itself):
    updates.ask(tmp_path)
    web.clear()
    updates.ask(tmp_path)
    now = updates.overview(tmp_path, look=False)
    assert now["silent"] == updates.UNKNOWN and now["newer"]["version"] == "99.1.0"


def test_the_right_file_is_started_on_the_port_of_the_studio(tmp_path, web, itself):
    updates.ask(tmp_path)
    updates.begin(tmp_path, 8801, lambda: [])
    assert wait_for(lambda: itself)
    setup, port, body = itself[0]
    assert (setup, port, body) == (tmp_path / "updates" / NAME, 8801, SETUP)


@pytest.mark.parametrize("spoil", ["file", "sums", "no sum", "address"])
def test_a_wrong_file_is_neither_started_nor_kept(tmp_path, web, itself, spoil):
    if spoil == "file":
        web[NAME] = b"MZ something else"
    elif spoil == "sums":
        web[NAME + ".sha256"] = ("0" * 64).encode()
    elif spoil == "no sum":
        web["/releases/latest"] = json.dumps(release(assets=[{**release()["assets"][0], "digest": None}])).encode()
    updates.ask(tmp_path)
    if spoil == "address":
        saved = updates._saved(tmp_path)["latest"]
        updates._put(tmp_path, latest={**saved, "setup": {**saved["setup"], "url": "https://example.com/" + NAME}})
    updates.begin(tmp_path, 8801, lambda: [])
    assert wait_for(lambda: updates.overview(tmp_path, look=False)["failed"])
    assert not itself and not list((tmp_path / "updates").glob("*")) if (tmp_path / "updates").exists() else not itself
    assert not updates.overview(tmp_path, look=False)["work"]["step"]


def test_a_page_never_sees_a_failure_and_the_work_at_once(tmp_path, web, itself, monkeypatch):
    web[NAME] = b"MZ something else"
    updates.ask(tmp_path)
    write = updates._write_json
    monkeypatch.setattr(updates, "_write_json", lambda *a: (write(*a), time.sleep(0.05)))  # the moment between the two is made long
    updates.begin(tmp_path, 8801, lambda: [])
    seen = []
    assert wait_for(lambda: seen.append(updates.overview(tmp_path, look=False)) or seen[-1]["failed"])
    assert not seen[-1]["work"]["step"] and all(now["work"]["step"] for now in seen[:-1])


def test_a_file_of_another_place_is_not_taken_for_the_installer(tmp_path, web, itself):
    web["/releases/latest"] = json.dumps(release(assets=[{**release()["assets"][0], "browser_download_url": "https://example.com/" + NAME}])).encode()
    updates.ask(tmp_path)
    now = updates.overview(tmp_path, look=False)
    assert now["newer"] and not now["can"]
    with pytest.raises(updates.Refused):
        updates.begin(tmp_path, 8801, lambda: [])


def test_it_waits_for_running_work_and_can_be_called_off(tmp_path, web, itself, monkeypatch):
    monkeypatch.setattr(updates.time, "sleep", lambda seconds, real=time.sleep: real(min(seconds, 0.02)))
    updates.ask(tmp_path)
    updates.begin(tmp_path, 8801, lambda: ["Игра: задание 7 (идёт)"])
    assert wait_for(lambda: updates._work["step"] == "wait") and updates._work["waits"] == ["Игра: задание 7 (идёт)"]
    updates.stop()
    assert wait_for(lambda: not updates._work["step"])
    now = updates.overview(tmp_path, look=False)
    assert not itself and not now["failed"] and now["can"]


@pytest.mark.parametrize("became", [True, False])
def test_the_next_studio_says_how_it_ended(tmp_path, itself, became):
    (tmp_path / "updates").mkdir()
    (tmp_path / "updates" / NAME).write_bytes(SETUP)
    updates._put(tmp_path, installing={"from": "0.0.1", "to": updates.__version__ if became else "99.1.0", "log": "update.log"})
    now = updates.overview(tmp_path, look=False)
    assert bool(now["updated"]) is became and bool(now["failed"]) is not became
    assert (tmp_path / "updates" / NAME).exists() is not became
    assert updates.overview(tmp_path, look=False)["failed"] == now["failed"], "it is not judged twice"


def test_only_the_owner_at_this_computer_has_it(tmp_path, web, itself):
    app = create_app(tmp_path / "bb.db")
    client = TestClient(app, base_url="http://127.0.0.1", headers={"Origin": "http://127.0.0.1"})
    assert client.get("/api/updates").status_code in (401, 403)
    client.get("/auth/bootstrap?code=" + app.state.session_mgr.issue_bootstrap_code())
    assert client.post("/api/updates", json={"action": "auto_off"}).json()["auto"] is False
    assert client.post("/api/updates", json={"action": "install"}).status_code == 409
    assert client.post("/api/updates", json={"action": "ask"}).json()["newer"]["version"] == "99.1.0"
    assert client.post("/api/updates", json={"action": "install"}).status_code == 200 and wait_for(lambda: itself)
    from buildbible.server.public_policy import owner_route, pc_owner_route
    assert not owner_route("POST", "/api/updates") and not pc_owner_route("POST", "/api/updates")


def test_a_new_release_is_tried_from_the_one_before_it(monkeypatch):
    """tools/e2e/release_update_check.py: a draft, a trial version and one without an installer are not releases an owner has."""
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools/e2e"))
    from release_update_check import way

    def one(tag, **changed):
        return {"tag_name": tag, "draft": False, "prerelease": False, "assets": [{"name": f"BuildBible-Setup-{tag[1:]}.exe"}], **changed}

    known = [one("v0.9.2"), one("v0.10.0"), one("v0.11.0", draft=True), one("v0.10.1", assets=[]), one("v0.9.10"), one("v0.10.2", prerelease=True)]
    assert [r["tag_name"] for r in way(known)] == ["v0.9.10", "v0.10.0"]
    assert [r["tag_name"] for r in way(known, "0.9.2")] == ["v0.9.2", "v0.10.0"]
    with pytest.raises(SystemExit):
        way(known, "0.8.0")
