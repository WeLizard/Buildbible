"""V-196: what the review board keeps about a project lies beside the history of the project and goes where it goes."""
import json
import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from buildbible.extensions.workbench import review_board as board, review_store as store
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.disconnect import disconnect_project
from buildbible.onboarding.reopen import open_ready
from buildbible.onboarding.result_files import resolve_attachment
from buildbible.onboarding.workspace import OWN_FOLDERS
from buildbible.storage.safe_io import exclusive_lock, update_json_file

KEY, SHOT = "product:art/hero.png", "0123456789ab.jpg"


@pytest.fixture
def film(tmp_path):
    product, companion, state = (tmp_path / "shelf" / n for n in ("film", "_buildbible/film", "../state"))
    (product / "art").mkdir(parents=True), state.mkdir()
    (product / "art" / "hero.png").write_bytes(b"picture")
    (product / "TASKS.md").write_text("- [ ] **T1 Сцена.**\n", encoding="utf-8")
    adopt_project(product, companion, project_id="film", db_path=state / "buildbible.db")
    return product, companion, state.resolve()


def _ask(state, action, **more):
    return board._run_action(action, {"project_id": "film", **more}, state)


def _before(state, name, body):
    """What an earlier version has written into the folder of the Studio."""
    file = state / "workbench" / name / "film.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return file


def _mark(verdict, at, *remarks, comment="", **more):
    return {"verdict": verdict, "comment": comment, "updated_at": at, "root": "product", "path": "art/hero.png", "kind": "image", "remarks": list(remarks), **more}


def _remark(ident, text, shot=""):
    return {"id": ident, "text": text, "created_at": "2026-12-01T10:00:00+00:00", "shot": shot}


def test_what_was_kept_by_the_studio_is_taken_over_once_with_its_pictures(film):
    _product, companion, state = film
    old = _before(state, "review_verdicts", {KEY: _mark("like", "2026-12-01T10:00:00+00:00", _remark(SHOT[:12], "Свет теплее", SHOT))})
    notes = _before(state, "review_agent_comments", {KEY: [{"id": "a" * 32, "agent": "художник", "observation": "Переснято", "suggested_uses": [], "issues": "", "created_at": "2026-12-01T09:00:00+00:00"}]})
    shot = state / "workbench" / "review_shots" / "film" / SHOT
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"frame")
    said, kept = old.read_bytes(), _ask(state, "list_verdicts")
    entry = kept["verdicts"][KEY]
    assert entry["verdict"] == "like" and [r["text"] for r in entry["remarks"]] == ["Свет теплее"]
    assert kept["agent_comments"][KEY][0]["observation"] == "Переснято"
    assert (companion / "review" / "marks.json").read_bytes() == said
    assert board.told(state, "film", entry["remarks"])[0]["says"].endswith(str(companion / "review" / "shots" / SHOT))
    assert (companion / "review" / "shots" / SHOT).read_bytes() == b"frame"
    assert not old.exists() and not notes.exists() and not shot.parent.exists()


LONG_AGO, LATER = "2026-12-01T10:00:00+00:00", "2099-01-01T00:00:00+00:00"


def test_a_server_of_an_earlier_version_goes_on_writing_and_nothing_is_lost(film):
    _product, companion, state = film
    _before(state, "review_verdicts", {KEY: _mark("rework", LONG_AGO, _remark("a" * 12, "Первая")), "product:b.png": _mark("like", LONG_AGO)})
    _ask(state, "save_verdict", item_key=KEY, verdict="like", comment="Теперь да", root="product", path="art/hero.png", kind="image")
    given = _ask(state, "list_verdicts")["verdicts"][KEY]
    # it found no file where it keeps them, and began a new one: a remark without a mark, later than his mark
    _before(state, "review_verdicts", {KEY: _mark("", LATER, _remark("b" * 12, "Вторая")), "product:b.png": _mark("dislike", LATER, sha256="f" * 64), "product:c.png": _mark("dislike", LATER)})
    got = _ask(state, "list_verdicts")["verdicts"]
    assert sorted(r["text"] for r in got[KEY]["remarks"]) == ["Вторая", "Первая"]
    # his «yes» stays of the day he gave it: with the day of the remark it would be a «yes» to a version he has not seen
    assert [got[KEY][name] for name in ("verdict", "comment", "updated_at", "sha256")] == [given[name] for name in ("verdict", "comment", "updated_at", "sha256")]
    assert [(got[key]["verdict"], got[key]["updated_at"]) for key in ("product:b.png", "product:c.png")] == [("dislike", LATER)] * 2
    assert not list((state / "workbench").glob("review_*/*.json"))
    once = (companion / "review" / "marks.json").read_bytes()
    _ask(state, "list_verdicts")
    assert (companion / "review" / "marks.json").read_bytes() == once


def test_words_of_one_entry_do_not_pass_to_the_verdict_of_another():
    now, was = _mark("rework", LONG_AGO, comment="Переделай руки", sha256="a" * 64), _mark("like", LATER)
    joined = store._mark(now, was)
    assert (joined["verdict"], joined["comment"], joined["updated_at"]) == ("like", "", LATER) and "sha256" not in joined
    closed = {**_remark("a" * 12, "Темно", SHOT), "done": True, "fixed": {"agent": "художник"}, "closure_history": [{"at": LONG_AGO}]}
    again = {**_remark("a" * 12, "Всё ещё темно"), "done": False, "fixed": None, "closure_history": []}
    row = store._mark(_mark("like", LONG_AGO, closed), _mark("like", LATER, again))["remarks"]
    assert row == [{**again, "shot": SHOT, "closure_history": closed["closure_history"]}]


def test_what_is_kept_whole_is_joined_whole(film):
    """A request, a route, a character of a movement, the settings of the board: of two the later one, never a mixture."""
    _product, companion, state = film
    (companion / "review").mkdir()
    put = lambda name, body: (companion / "review" / f"{name}.json").write_text(json.dumps(body), encoding="utf-8")  # noqa: E731
    step = lambda key, at, **more: {"stage": 0, "key": key, "note": "", "created_at": at, **more}  # noqa: E731
    put("requests", {KEY: {"sha": "a", "modified": 10.0}})
    put("settings", {"roots": {"product": {"under": ["old"], "skip": []}}, "updated_at": LONG_AGO})
    put("movements", {"steps": {"D13": [step("product:one.mp4", LONG_AGO, written=1.0)]}, "routes": {"D13": {"required": [0], "at": LONG_AGO}, "k1": {"required": [1], "at": LATER}},
                      "groups": {"d": "Дракон"}, "ways": {"d": {"character": "dragon.glb"}, "k": {"character": "a.glb", "character_sha256": "a"}}, "speeds": {}})
    _before(state, "review_requests", {KEY: {"sha": "b", "modified": 20.0}})
    _before(state, "review_board_settings", {"roots": {}, "updated_at": LATER})
    _before(state, "review_movements", {"steps": {"d13": [{**step("product:one.mp4", LATER, written=2.0), "stage": 2}, step("product:two.mp4", LATER)]}, "routes": {"d13": {"required": [2], "at": LATER}, "k1": {"required": [0], "at": LONG_AGO}},
                                        "groups": {"d": "Дева"}, "ways": {"d": {"character": "maiden.glb"}, "k": {"character": "b.glb"}}, "speeds": {"s": {"m_s": 1.0}}})
    store.configure(state)
    got = {name: json.loads((companion / "review" / f"{name}.json").read_text(encoding="utf-8")) for name in ("requests", "settings", "movements")}
    assert got["requests"] == {KEY: {"sha": "b", "modified": 20.0}} and got["settings"] == {"roots": {}, "updated_at": LATER}
    moves = got["movements"]
    assert [(s["key"], s["stage"], s.get("written")) for s in moves["steps"]["D13"]] == [("product:one.mp4", 0, 2.0), ("product:two.mp4", 0, None)] and list(moves["steps"]) == ["D13"]
    assert {code: route["required"] for code, route in moves["routes"].items()} == {"D13": [2], "k1": [1]}
    assert moves["groups"] == {"d": "Дракон"} and moves["ways"] == {"d": {"character": "dragon.glb"}, "k": {"character": "b.glb"}} and moves["speeds"] == {"s": {"m_s": 1.0}}


def test_all_of_a_project_is_taken_over_when_the_studio_starts(film):
    """Its board may not be opened before the folder is taken to another computer."""
    _product, companion, state = film
    for name in store.STORES:
        _before(state, name, {})
    shot = state / "workbench" / "review_shots" / "film" / SHOT
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"frame")
    stranger = _before(state, "review_verdicts", {}).with_name("gone.json")
    stranger.write_text("{}", encoding="utf-8")
    store.configure(state)
    assert {p.name for p in (companion / "review").iterdir()} == {f"{name}.json" for name, _join in store.STORES.values()} | {"shots"}
    assert [p for p in (state / "workbench").rglob("*") if p.is_file()] == [stranger]


def test_writers_of_an_earlier_version_lose_nothing_while_it_is_taken_over(film):
    _product, _companion, state = film
    old, keys = state / "workbench" / "review_verdicts" / "film.json", [f"product:{n}.png" for n in range(40)]

    def write():
        for key in keys:
            update_json_file(old, lambda raw: json.loads(raw) if raw else {}, lambda data, key=key: data.update({key: _mark("like", LONG_AGO)}))

    other = threading.Thread(target=write)
    other.start()
    while other.is_alive():
        _ask(state, "list_verdicts")
    other.join()
    assert set(_ask(state, "list_verdicts")["verdicts"]) == set(keys)


def test_a_picture_drawn_anew_takes_the_place_of_the_former_one(film):
    _product, companion, state = film
    old, new = state / "workbench" / "review_shots" / "film" / SHOT, companion / "review" / "shots" / SHOT
    for at, held, comes, stays in ((20, b"first", b"anew", b"anew"), (10, b"anew", b"first", b"anew")):
        for file, body, when in ((new, held, 15), (old, comes, at)):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(body)
            os.utime(file, (when, when))
        assert store.pictures_of(state, "film") == new.parent and new.read_bytes() == stays and not old.exists()


def test_two_at_once_take_the_pictures_over(film):
    _product, companion, state = film
    old = state / "workbench" / "review_shots" / "film"
    old.mkdir(parents=True)
    for n in range(30):
        (old / f"{n:012x}.jpg").write_bytes(bytes([n]))
    with ThreadPoolExecutor(6) as pool:
        assert len({pool.submit(store.pictures_of, state, "film").result() for _ in range(12)} | set(pool.map(lambda _n: store.pictures_of(state, "film"), range(12)))) == 1
    assert sorted(p.name for p in (companion / "review" / "shots").iterdir()) == [f"{n:012x}.jpg" for n in range(30)] and not old.exists()


def test_who_holds_the_files_does_not_wait_for_himself(film):
    _product, companion, state = film
    _ask(state, "save_verdict", item_key=KEY, verdict="like", comment="", root="product", path="art/hero.png", kind="image")
    new = companion / "review" / "marks.json"
    with store.as_they_lie(), exclusive_lock(new, 1):
        late = _before(state, "review_verdicts", {"product:late.png": _mark("like", LATER)})
        assert list(_ask(state, "list_verdicts")["verdicts"]) == [KEY] and late.is_file()
    assert set(_ask(state, "list_verdicts")["verdicts"]) == {KEY, "product:late.png"} and not late.exists()


def test_what_he_has_said_is_not_a_file_of_the_project(film):
    """A phone and an agent's answer may take files of the companion: not these, nor are they found among the work."""
    _product, companion, state = film
    _ask(state, "save_verdict", item_key=KEY, verdict="like", comment="", root="product", path="art/hero.png", kind="image")
    with pytest.raises(ValueError, match="не прикладываются"):
        resolve_attachment({"companion": companion}, [], "companion", "review/marks.json")
    assert OWN_FOLDERS.fullmatch("review")


def test_a_damaged_file_is_neither_lost_nor_written_over(film):
    _product, companion, state = film
    _before(state, "review_verdicts", {}).write_bytes(b"{torn")
    with pytest.raises(ValueError, match="Повреждено"):
        _ask(state, "list_verdicts")
    assert (companion / "review" / "marks.json").read_bytes() == b"{torn"
    (companion / "review" / "marks.json").write_text(json.dumps({KEY: _mark("like", "2026-12-01T10:00:00+00:00")}), encoding="utf-8")
    old = _before(state, "review_verdicts", {})
    old.write_bytes(b"{torn again")
    with pytest.raises(ValueError, match="не читается"):
        _ask(state, "list_verdicts")
    assert old.read_bytes() == b"{torn again" and KEY in json.loads((companion / "review" / "marks.json").read_text(encoding="utf-8"))


def test_the_marks_are_there_on_another_computer(film, tmp_path):
    product, companion, state = film
    _ask(state, "save_verdict", item_key=KEY, verdict="like", comment="Берём", root="product", path="art/hero.png", kind="image")
    shutil.move(str(tmp_path / "shelf"), str(tmp_path / "elsewhere"))
    new = tmp_path / "another" / "state"
    new.mkdir(parents=True)
    open_ready(tmp_path / "elsewhere" / "_buildbible" / "film", same=True, db_path=new / "buildbible.db")
    assert _ask(new, "list_verdicts")["verdicts"][KEY]["comment"] == "Берём"


def test_only_a_companion_keeps_them(film, tmp_path):
    """A project off the list, or one BuildBible leads in its own folder, is not written into."""
    _product, companion, state = film
    _ask(state, "save_verdict", item_key=KEY, verdict="like", comment="", root="product", path="art/hero.png", kind="image")
    meta = companion / ".buildbible" / "project.json"
    whole = json.loads(meta.read_text(encoding="utf-8"))
    meta.write_text(json.dumps({**whole, "metadata": {}}), encoding="utf-8")
    assert store.home(state, "film") is None and store.pictures_of(state, "film") == state / "workbench" / "review_shots" / "film"
    meta.write_text(json.dumps(whole), encoding="utf-8")
    assert store.home(state, "film") == companion
    disconnect_project("film", [], db_path=state / "buildbible.db", state_dir=state)
    assert store.home(state, "film") is None
    assert (companion / "review" / "marks.json").is_file()


def test_a_history_that_cannot_be_reached_is_said_to_be_so(film):
    """Marks made meanwhile would part from the rest: none are taken until the disk is back."""
    _product, companion, state = film
    companion.rename(companion.with_name("unplugged"))
    with pytest.raises(ValueError, match="недоступна"):
        _ask(state, "save_verdict", item_key=KEY, verdict="like", comment="", root="product", path="art/hero.png", kind="image")
    assert not (state / "workbench").exists()


def test_the_pictures_of_his_remarks_are_not_files_to_look_at(film):
    """Even when he has all but one folder of the companion shown."""
    _product, companion, state = film
    (companion / "review" / "shots").mkdir(parents=True), (companion / "renders").mkdir()
    (companion / "review" / "shots" / SHOT).write_bytes(b"frame"), (companion / "renders" / "night.png").write_bytes(b"picture")
    _ask(state, "set_board_settings", roots={"companion": {"under": [], "skip": ["runs"]}})
    assert list(_ask(state, "list_files", roots=["companion"])["roots"]["companion"]["files"]["image"]) == ["renders"]
