"""A project that comes with BuildBible: packed without anything of its maker's computer, put in place whole and fresh."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from buildbible.onboarding import changes, sample_projects
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client

LONG_AGO = "2026-01-02T03:04:05.123456+00:00"


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    """A tiny project was made, worked in and packed: samples/tiny."""
    product, companion = tmp_path / "maker/Little light", tmp_path / "maker/_buildbible/Little light"
    (product / "art").mkdir(parents=True)
    (product / "TASKS.md").write_text("# Little light\n\n- [ ] **T1 Lamp.** It shines.\n", encoding="utf-8")
    (product / "art/lamp.bin").write_bytes(bytes(range(256)))
    adopt_project(product, companion, db_path=tmp_path / "maker/state/buildbible.db")
    (companion / "studio").mkdir(exist_ok=True)
    (companion / "studio/setup.json").write_text(json.dumps({"assembled": {"route": [], "shelves": {"connect": [{"ref": "skill:his-own", "status": "on_pc"}]}}}), encoding="utf-8")
    (companion / "world/light/out").mkdir(parents=True)
    (companion / "world/light/out/analysis.json").write_text("{}", encoding="utf-8")
    (companion / "world/light/edits.json").write_text("{}", encoding="utf-8")
    changes.record_owner_event(companion, "create", None, f"see {product / 'art'} and {product.as_posix()}/art/lamp.bin")
    for file, text in list(sample_projects._each_text(companion)):  # it was all done long ago
        file.write_text(sample_projects.TIME.sub(LONG_AGO, text), encoding="utf-8")
    monkeypatch.setattr(sample_projects, "SAMPLES", tmp_path / "samples")
    told = sample_projects.pack(product, companion, tmp_path / "samples/tiny", title="Little light", about="A lamp to look at.")
    return tmp_path / "samples/tiny", told


@pytest.fixture
def client(tmp_path):
    (tmp_path / "state").mkdir()
    return owner_client(create_app(tmp_path / "state/buildbible.db"))


def test_nothing_of_the_makers_computer_leaves_with_it(shelf, tmp_path):
    sample, told = shelf
    everything = b"".join(p.read_bytes() for p in sample.rglob("*") if p.is_file())
    for way in (str(tmp_path), tmp_path.as_posix(), str(tmp_path).replace("\\", "\\\\")):
        assert way.encode() not in everything
    assert b"his-own" not in everything and json.loads((sample / "companion/studio/setup.json").read_text(encoding="utf-8")) == {"assembled": {"route": []}}
    assert [f.name for f in (sample / "companion/world/light").iterdir()] == ["edits.json"], "the reading of a map is made anew on every computer"
    assert "{{product}}/art and {{product}}/art/lamp.bin" in (sample / "companion/events/events.jsonl").read_text(encoding="utf-8")
    assert told["project"] and told["made_at"] == LONG_AGO


def test_a_path_that_cannot_be_replaced_stops_the_packing(shelf, tmp_path):
    maker = tmp_path / "maker"
    (maker / "Little light/art/scene.bin").write_bytes(b"\0" + str(maker).encode() + b"\0")
    with pytest.raises(ValueError, match="scene.bin"):
        sample_projects.pack(maker / "Little light", maker / "_buildbible/Little light", tmp_path / "samples/other", title="x", about="y")
    assert not (tmp_path / "samples/other").exists()


def test_one_press_puts_a_copy_among_the_projects(shelf, client, tmp_path):
    home = tmp_path / "Projects"
    assert client.post("/api/start/folder", json={"folder": str(home)}).status_code == 200
    offered = client.get("/api/start").json()["samples"]
    assert [(s["id"], s["title"], s["project"]) for s in offered] == [("tiny", "Little light", None)]
    put = client.post("/api/start/sample", json={"id": "tiny"})
    assert put.status_code == 201, put.text
    project = put.json()["project"]
    product, companion = home / "Little light", home / "_buildbible/Little light"
    assert (product / "art/lamp.bin").read_bytes() == bytes(range(256))
    meta = json.loads((companion / ".buildbible/project.json").read_text(encoding="utf-8"))
    assert Path(meta["sources"][0]["uri_or_path"]) == product and Path(meta["root_path"]) == companion
    assert "{{" not in (companion / "events/events.jsonl").read_text(encoding="utf-8")
    times = [datetime.fromisoformat(e["at"]) for e in map(json.loads, (companion / "events/events.jsonl").read_text(encoding="utf-8").splitlines())]
    assert max(times) > datetime.now(timezone.utc) - timedelta(days=1), "the work of the sample has just been done"
    page = client.get(f"/api/connected/{project}").json()
    assert page["tasks"] if "tasks" in page else page
    assert client.get("/api/start").json()["samples"][0]["project"] == project
    assert client.post("/api/start/sample", json={"id": "tiny"}).json()["project"] == project, "it is not copied twice"
    assert sorted(p.name for p in home.iterdir()) == ["Little light", "_buildbible"]


def test_a_folder_of_that_name_is_never_written_into(shelf, client, tmp_path):
    home = tmp_path / "Projects"
    (home / "Little light").mkdir(parents=True)
    (home / "Little light/mine.txt").write_text("mine", encoding="utf-8")
    client.post("/api/start/folder", json={"folder": str(home)})
    assert client.post("/api/start/sample", json={"id": "tiny"}).status_code == 201
    assert [p.name for p in (home / "Little light").iterdir()] == ["mine.txt"] and (home / "Little light 2/TASKS.md").is_file()


def test_a_failure_leaves_nothing_behind(shelf, client, tmp_path, monkeypatch):
    home = tmp_path / "Projects"
    client.post("/api/start/folder", json={"folder": str(home)})
    monkeypatch.setattr(sample_projects, "adopt_project", lambda *a, **k: (_ for _ in ()).throw(sample_projects.AdoptError("busy")))
    failed = client.post("/api/start/sample", json={"id": "tiny"})
    assert failed.status_code == 422 and "busy" in failed.json()["detail"]
    assert not (home / "Little light").exists() and not (home / "_buildbible/Little light").exists()
    assert client.post("/api/start/sample", json={"id": "no-such"}).status_code == 422


def test_times_move_and_keep_their_form():
    said = '"2026-12-31T23:59:59.100Z" 2026-01-01T00:00:00+03:00 2026-01-01'
    assert sample_projects._retimed(said, lambda t: t + 86401) == '"2027-01-02T00:00:00.100Z" 2026-01-02T00:00:01+03:00 2026-01-01'


def test_an_evening_of_work_becomes_days_of_work():
    start = datetime(2026, 12, 31, 20, tzinfo=timezone.utc).timestamp()
    times = [start + n * 300 + k for n in range(24) for k in (0, 20, 45)]  # twenty-four pieces of three steps each
    new = sample_projects._spread(times, 12)
    spread = [new(t) for t in times]
    days = {datetime.fromtimestamp(t, timezone.utc).date() for t in spread}
    assert spread == sorted(spread) and len(days) == 12 and max(days) == datetime(2026, 12, 31).date()
    assert all(sample_projects.WORKDAY[0] <= datetime.fromtimestamp(t, timezone.utc).hour < sum(sample_projects.WORKDAY) for t in spread)
    assert [round(new(times[1]) - new(times[0])), round(new(times[2]) - new(times[0]))] == [20, 45], "a piece keeps its own pace"


def test_the_marks_of_the_board_travel_with_the_project(shelf, client, tmp_path):
    sample, told = shelf
    maker, state = tmp_path / "maker", tmp_path / "maker/state"
    marks = {"art/lamp.bin": {"verdict": "like", "comment": "ярко", "updated_at": LONG_AGO, "root": "product", "path": (maker / "Little light/art/lamp.bin").as_posix()}}
    for name, body in ((f"review_verdicts/{told['project']}.json", json.dumps(marks).encode()), (f"review_shots/{told['project']}/a.png", b"png"), ("review_verdicts/other.json", b"{}")):
        (state / "workbench" / name).parent.mkdir(parents=True, exist_ok=True)
        (state / "workbench" / name).write_bytes(body)
    sample_projects.pack(maker / "Little light", maker / "_buildbible/Little light", sample, title="Little light", about="x", state_dir=state)
    assert not list(sample.rglob("other.json"))
    home = tmp_path / "Projects"
    client.post("/api/start/folder", json={"folder": str(home)})
    assert client.post("/api/start/sample", json={"id": "tiny"}).status_code == 201
    put = tmp_path / "state/workbench"
    got = json.loads((put / f"review_verdicts/{told['project']}.json").read_text(encoding="utf-8"))["art/lamp.bin"]
    assert got["comment"] == "ярко" and Path(got["path"]) == home / "Little light/art/lamp.bin" and (put / f"review_shots/{told['project']}/a.png").read_bytes() == b"png"
    assert datetime.fromisoformat(got["updated_at"]) > datetime.now(timezone.utc) - timedelta(days=370)


def test_what_is_shipped_is_whole():
    for sample in (p.parent for p in sample_projects.SAMPLES.glob("*/sample.json")):
        told = sample_projects._read(sample)
        assert told["title"] and told["about"] and (sample / "product").is_dir() and (sample / "companion/.buildbible/project.json").is_file()
        assert not [p for p in sample.rglob("*") if p.suffix in sample_projects.LEFT_OUT]
