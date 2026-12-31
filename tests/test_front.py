"""The card of a project on the main page: its picture, what it is and the newest thing made in it."""
from datetime import datetime, timedelta, timezone

import pytest

from buildbible.onboarding import changes, front, work
from buildbible.onboarding.route import set_route
from buildbible.server.public_policy import owner_route, pc_owner_route
from synthetic_media import png_bytes
from test_documents import client, studio  # noqa: F401 - fixtures

SCENE = png_bytes(320, 180, lambda x, y: (x * 255 // 319, y, 90))
AVATAR = png_bytes(200, 200, lambda x, y: (x, y, 90))
STRIP = png_bytes(640, 160, lambda x, y: (x * 255 // 639, y, 90))
BADGE = png_bytes(90, 60, lambda x, y: (x * 2, y * 4, 90))
MASK = png_bytes(320, 180, lambda x, y: (255, 255, 255))


@pytest.fixture(autouse=True)
def nothing_is_remembered():
    front._kept.clear()
    front._looked.clear()


def _put(folder, **files):
    for name, data in files.items():
        path = folder / name.replace("__", "/").replace("_png", ".png").replace("_md", ".md")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def _cover(studio, **later):
    front._kept.clear()
    front._looked.clear()
    return front.state(studio.companion, **later)["cover"]


def test_the_picture_shown_to_the_owner_comes_before_the_picture_of_the_project(studio):
    _put(studio.product, art__fence_png=SCENE, art__door_png=SCENE, README_md="![дом](art/door.png)\n")
    assert _cover(studio) == {"root": "product", "path": "art/door.png"}
    work.take(studio.companion, "helper", "T2")
    work.report(studio.companion, "helper", "T2", "Покрашен", shows=[{"now": {"path": "art/fence.png"}}])
    shown = _cover(studio)
    assert shown["root"] == "companion" and (studio.companion / shown["path"]).read_bytes() == SCENE, "what was shown is kept as it was"
    _put(studio.product, art__detail_png=AVATAR)
    work.report(studio.companion, "helper", "T2", "Ещё и доска", shows=[{"now": {"path": "art/detail.png"}}])
    assert _cover(studio) == shown, "a detail cut out is no cover while there is a whole scene"
    long_after = datetime.now(timezone.utc) + timedelta(days=60)
    assert _cover(studio, at=long_after) == {"root": "product", "path": "art/door.png"}, "an old answer does not stand for the project"
    (studio.product / "README.md").unlink()
    assert _cover(studio, at=long_after)["root"] == "companion", "still better than nothing"


def test_a_picture_of_the_readme_is_the_projects_own_and_has_the_shape_of_a_cover(studio):
    _put(studio.product, badge_png=BADGE, mask_png=MASK, face_png=AVATAR, strip_png=STRIP, **{"shots__main view_png": SCENE})
    _put(studio.product.parent, outside_png=SCENE)
    _put(studio.product, README_md="\n".join((
        "![ci](https://example.invalid/badge.png)", "![up](../outside.png)", "![b](badge.png)", "![m](mask.png)", "![f](face.png)", "![s](strip.png)",
        '<img alt="Дом" src="./shots/main%20view.png?raw=true">')))
    assert _cover(studio) == {"root": "product", "path": "shots/main view.png"}


def test_a_project_is_known_by_the_file_it_calls_its_cover(studio):
    _put(studio.product, art__screenshot_png=SCENE, docs__img__hero_png=SCENE, tests__cover_png=SCENE, _old__cover_png=SCENE, art__discover_png=SCENE)
    assert _cover(studio) == {"root": "product", "path": "docs/img/hero.png"}, "a test, an old copy and a word inside another word do not count"
    _put(studio.product, docs__img__cover_png=MASK)
    assert _cover(studio)["path"] == "docs/img/hero.png", "an empty sheet is no cover even under this name"
    (studio.product / "docs" / "img" / "hero.png").unlink()
    assert _cover(studio)["path"] == "art/screenshot.png"


def test_what_a_tool_made_is_the_last_to_be_asked(studio):
    assert _cover(studio) is None
    folder = studio.companion / "jobs"
    for n, data in enumerate((SCENE, MASK)):
        _put(folder / f"j-{n}", wall_png=data)
        changes._record(studio.companion, "owner", "job_preview", "wall", "Плитка: готово", ref=f"j-{n}", outputs={"tile": {"file": "wall.png"}})
    assert _cover(studio) == {"root": "companion", "path": "jobs/j-0/wall.png"}
    (folder / "j-0" / "wall.png").write_bytes(b"broken")
    assert _cover(studio) is None


def test_the_card_says_what_the_project_is_and_what_is_new_in_it(studio):
    said = studio.ask("GET", "/front")
    assert said["kinds"] == [], "nobody said it yet"
    assert (said["news"]["kind"], said["news"]["title"]) == ("commit", "Первая запись")
    set_route(studio.companion, "owner", "Игра", ["game"])
    studio.ask("POST", "/lists/tasks/status", json={"task": "T1", "status": "done"})
    said = studio.ask("GET", "/front")
    assert said["kinds"] == ["Игра"] and said["news"] | {"at": ""} == {"kind": "task_done", "title": "Починить дверь", "word": "задача сделана", "at": ""}
    assert front.state(studio.companion, at=datetime.now(timezone.utc) + timedelta(days=60))["news"] is None


def test_the_card_is_not_read_anew_while_nothing_happened(studio, monkeypatch):
    first = studio.ask("GET", "/front")
    monkeypatch.setattr(front, "cover", lambda *_a: pytest.fail("read twice"))
    assert studio.ask("GET", "/front") == first
    monkeypatch.setattr(front, "cover", lambda *_a: None)
    studio.ask("POST", "/lists/tasks/status", json={"task": "T1", "status": "done"})
    assert studio.ask("GET", "/front")["news"]["title"] == "Починить дверь", "an event is seen at once"


def test_a_project_that_moved_away_still_has_a_card(studio):
    _put(studio.product, art__cover_png=SCENE)
    studio.product.rename(studio.product.with_name("gone"))
    assert front.state(studio.companion) == {"kinds": [], "cover": None, "news": None}


def test_the_card_is_read_from_outside_only_through_the_owners_computer():
    assert pc_owner_route("GET", "/api/connected/p/front") and not owner_route("GET", "/api/connected/p/front")
    assert not pc_owner_route("POST", "/api/connected/p/front")


def test_an_accepted_task_stands_among_the_done_ones_once(studio):
    from buildbible.onboarding import now
    changes._record(studio.companion, "owner", "accept", "T1", "Принято")
    changes._record(studio.companion, "owner", "task_done", "T1", "Готово")
    changes._record(studio.companion, "owner", "task_done", "T2", "Готово")
    made = [(r["kind"], r["id"]) for r in now.state(studio.companion, "p")["made"] if r["kind"] in ("accept", "task_done")]
    assert sorted(made) == [("accept", "T1"), ("task_done", "T2")]
