"""The owner's bin (V-175): what he takes away with his own button comes back as it was."""
from __future__ import annotations

import errno
import json
import os
import random
import stat
import threading

import pytest

from buildbible.onboarding import changes, jobs, owner_bin


@pytest.fixture
def place(tmp_path):
    product, companion = tmp_path / "product", tmp_path / "companion"
    for name in ("v/walk.mp4", "v/walk.mp4.meta", "v/f_01.png", "v/f_02.png", "v/_thumb/walk.jpg", "v/_thumb/walk.jpg.meta", "v/_thumb/other.jpg", "v/other.mp4"):
        (product / name).parent.mkdir(parents=True, exist_ok=True)
        (product / name).write_text(name, encoding="utf-8")
    os.utime(product / "v/walk.mp4", (2000, 2000.25))
    companion.mkdir()
    return {"product": product, "companion": companion}


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}


def take(place, main="v/walk.mp4", more=("v/f_01.png", "v/f_02.png"), **about):
    return owner_bin.put(place["companion"], place, ("product", main), [("product", p) for p in more], **about)


def test_the_whole_cell_goes_with_what_belongs_to_it_and_comes_back_as_it_was(place):
    before = tree(place["product"])
    item = take(place, more=("v/f_01.png", "v/f_02.png", "v/lost.png"), title="Ходьба")
    assert set(tree(place["product"])) == {"v/_thumb/other.jpg", "v/other.mp4"}, "with its thumbnail and the files an engine keeps beside them"
    assert (item["title"], item["count"], item["path"], item["kind"]) == ("Ходьба", 3, "v/walk.mp4", "video")
    assert (place["companion"] / item["preview"]).read_text(encoding="utf-8") == "v/walk.mp4"
    taken = owner_bin.taken(place["companion"])
    assert owner_bin.count(place["companion"]) == 1 and set(taken) == {"product:v/walk.mp4", "product:v/f_01.png", "product:v/f_02.png"}
    assert taken["product:v/walk.mp4"] == {"at": item["at"], "modified": 2000.25}
    owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["product"]) == before and (place["product"] / "v/walk.mp4").stat().st_mtime == 2000.25
    assert owner_bin.items(place["companion"]) == [] and owner_bin.taken(place["companion"]) == {}
    assert not list((place["companion"] / owner_bin.FOLDER).iterdir()), "nothing is left of it"
    assert [(e["kind"], e["by"], e["target"], e["source"]) for e in changes.read_events(place["companion"])] == [
        ("file_binned", "owner", "v/walk.mp4", "product"), ("file_returned", "owner", "v/walk.mp4", "product")]


def test_a_thumbnail_stays_while_another_file_of_its_name_does(place):
    (place["product"] / "v/walk.wav").write_text("sound", encoding="utf-8")
    take(place, "v/walk.wav", ())
    assert "v/_thumb/walk.jpg" in tree(place["product"])
    take(place, more=())
    assert "v/_thumb/walk.jpg" not in tree(place["product"])


def test_nothing_moves_when_one_of_the_files_cannot(place, monkeypatch):
    before, rename = tree(place["product"]), os.rename
    monkeypatch.setattr(owner_bin, "SECONDS", 0.2)

    def held(source, target):
        if str(source).endswith("f_02.png"):
            raise PermissionError(errno.EACCES, "used by another process")
        rename(source, target)
    monkeypatch.setattr(owner_bin.os, "rename", held)
    with pytest.raises(ValueError, match="занят другой программой: f_02.png"):
        take(place)
    assert tree(place["product"]) == before and owner_bin.items(place["companion"]) == [] and not changes.read_events(place["companion"])


def test_a_place_taken_meanwhile_is_not_written_over(place):
    item = take(place)
    (place["product"] / "v/f_02.png").write_text("new", encoding="utf-8")
    now = tree(place["product"])
    with pytest.raises(ValueError, match="уже лежит другой файл: v/f_02.png"):
        owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["product"]) == now and owner_bin.count(place["companion"]) == 1, "refused as a whole"
    (place["product"] / "v/f_02.png").unlink()
    owner_bin.restore(place["companion"], place, item["id"])


def test_a_move_cut_short_is_put_right_by_returning(place):
    before, item = tree(place["product"]), take(place)
    kept = place["companion"] / owner_bin.FOLDER / item["id"]
    moved = json.loads((kept / owner_bin.ITEM).read_text(encoding="utf-8"))["moved"]
    os.rename(kept / moved[-1]["as"], place["product"] / moved[-1]["path"])       # as if the power went before the last file
    owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["product"]) == before


def test_another_disk_is_a_copy_that_is_compared_first(place, monkeypatch):
    before, rename = tree(place["product"]), os.rename

    def refused(source, target):
        raise OSError(errno.EXDEV, "another disk")
    monkeypatch.setattr(owner_bin.os, "rename", refused)
    with pytest.raises(ValueError, match="Не удалось перенести"):
        take(place)                                                              # the disk is the same: no reason to copy
    assert tree(place["product"]) == before
    monkeypatch.undo()
    on_another_disk(monkeypatch)
    item = take(place)
    assert "v/walk.mp4" not in tree(place["product"])
    monkeypatch.setattr(owner_bin, "calc_file_sha256", lambda path: str(path))   # the copy differs from the file
    left = tree(place["companion"])
    with pytest.raises(ValueError, match="изменился, пока его переносили"):
        owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["companion"]) == left and "v/walk.mp4" not in tree(place["product"])
    monkeypatch.undo()
    assert owner_bin.os.rename is rename
    owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["product"]) == before and (place["product"] / "v/walk.mp4").stat().st_mtime == 2000.25


def on_another_disk(monkeypatch):
    def refused(source, target):
        if str(source).endswith(owner_bin.UNFINISHED):
            return rename(source, target)
        raise OSError(errno.EXDEV, "another disk")
    rename = os.rename
    monkeypatch.setattr(owner_bin.os, "rename", refused)
    monkeypatch.setattr(owner_bin, "_another_disk", lambda source, target: True)


def test_a_copy_cut_short_never_passes_for_the_file(place, monkeypatch):
    """The power goes while a file is on its way to another disk: the half of it has no name of its own."""
    before = tree(place["product"])
    on_another_disk(monkeypatch)
    whole = owner_bin.calc_file_sha256

    class PowerCut(BaseException):
        pass

    def half(path):
        if path.name.endswith(".png" + owner_bin.UNFINISHED):
            path.write_text("v/f", encoding="utf-8")
            path.chmod(stat.S_IREAD)                             # the copy of a file that is «read only»
            raise PowerCut
        return whole(path)
    monkeypatch.setattr(owner_bin, "calc_file_sha256", half)
    monkeypatch.setattr(owner_bin, "_back", lambda pairs: ["nobody is there to put it back"])
    monkeypatch.setattr(owner_bin, "_drop", lambda path: None)
    with pytest.raises(ValueError):
        take(place)
    monkeypatch.undo()
    assert "v/walk.mp4" not in tree(place["product"]) and tree(place["product"])["v/f_01.png"] == "v/f_01.png"
    [item] = owner_bin.items(place["companion"])
    owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["product"]) == before and not tree(place["companion"] / owner_bin.FOLDER)


def test_a_half_of_a_copy_marked_read_only_does_not_stand_in_the_way(place, monkeypatch):
    before, item = tree(place["product"]), take(place)
    half = place["product"] / ("v/walk.mp4" + owner_bin.UNFINISHED)
    half.write_text("v/w", encoding="utf-8")
    half.chmod(stat.S_IREAD)
    on_another_disk(monkeypatch)
    owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["product"]) == before


def test_the_record_and_a_copy_are_on_the_disk_before_the_file_leaves(place, monkeypatch):
    """What only the cache of the disk holds is gone with the power."""
    before, kept, whole = tree(place["product"]), [], os.fsync

    def seen(fd):
        kept.append("v/walk.mp4" in tree(place["product"]))
        whole(fd)
    on_another_disk(monkeypatch)
    monkeypatch.setattr(os, "fsync", seen)
    item = take(place, more=())
    assert kept[:2] == [True, True], "the record, then the copy of the video"
    kept.clear()
    monkeypatch.setattr(os, "fsync", lambda fd: kept.append((place["companion"] / item["preview"]).exists()) or whole(fd))
    owner_bin.restore(place["companion"], place, item["id"])
    assert kept[0] is True and tree(place["product"]) == before


def test_a_file_left_in_both_places_is_the_same_file(place):
    """Copied whole to another disk, and the power went before it left its place."""
    before, item = tree(place["product"]), take(place)
    kept = place["companion"] / owner_bin.FOLDER / item["id"]
    moved = json.loads((kept / owner_bin.ITEM).read_text(encoding="utf-8"))["moved"][0]
    (place["product"] / moved["path"]).write_bytes((kept / moved["as"]).read_bytes())
    owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["product"]) == before and owner_bin.items(place["companion"]) == []


def test_what_does_not_go_back_is_named_and_waits_in_the_bin(place, monkeypatch):
    before, rename = tree(place["product"]), os.rename
    monkeypatch.setattr(owner_bin, "SECONDS", 0.2)

    def held(source, target):
        if str(source).endswith("f_02.png") or str(source).endswith("00000.mp4"):
            raise PermissionError(errno.EACCES, "used by another process")
        rename(source, target)
    monkeypatch.setattr(owner_bin.os, "rename", held)
    with pytest.raises(ValueError, match="занят другой программой: f_02.png.*Обратно не вернулось: walk.mp4"):
        take(place)
    monkeypatch.undo()
    assert set(before) - set(tree(place["product"])) == {"v/walk.mp4"}, "one that is held does not keep the others"
    [item] = owner_bin.items(place["companion"])
    owner_bin.restore(place["companion"], place, item["id"])
    assert tree(place["product"]) == before


def test_what_lies_behind_a_link_is_not_taken(place, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "walk.jpg").write_text("not of this project", encoding="utf-8")
    link(place["product"] / "v/thumbs", outside)
    take(place)
    assert tree(outside) == {"walk.jpg": "not of this project"}


def link(where, to):
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(to), str(where))
    else:
        where.symlink_to(to, target_is_directory=True)


def test_a_file_named_twice_goes_once(place):
    item = take(place, more=("v/f_01.png", "v/./f_01.png", "v/walk.mp4"))
    assert item["count"] == 2


def test_a_journal_that_cannot_be_written_does_not_undo_the_work(place, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(changes, "_record", broken)
    item = take(place)
    assert "v/walk.mp4" not in tree(place["product"])
    owner_bin.restore(place["companion"], place, item["id"])
    assert "v/walk.mp4" in tree(place["product"])


def test_a_bin_that_cannot_be_made_is_said_plainly(place):
    (place["companion"] / owner_bin.FOLDER).write_text("a file in the way", encoding="utf-8")
    before = tree(place["product"])
    with pytest.raises(ValueError, match="Не удалось убрать в корзину"):
        take(place)
    assert tree(place["product"]) == before


@pytest.mark.parametrize("path", ["../outside.mp4", "v/none.mp4", "v", ".git/config", ".git./config", ".git::$INDEX_ALLOCATION/config", ""])
def test_only_a_file_of_a_source_goes(place, path):
    (place["product"] / ".git").mkdir()
    (place["product"] / ".git/config").write_text("[core]", encoding="utf-8")
    with pytest.raises(ValueError):
        take(place, path)
    assert (place["product"] / ".git/config").is_file()
    with pytest.raises(ValueError):
        owner_bin.put(place["companion"], place, ("nowhere", "v/walk.mp4"))
    with pytest.raises(ValueError):
        owner_bin.restore(place["companion"], place, "../x")


def test_for_good_leaves_only_a_line_of_what_it_was(place):
    item, other = take(place), take(place, "v/other.mp4", ())
    freed = owner_bin.burn(place["companion"], [item["id"], item["id"]])
    assert freed == {"burned": 1, "freed": item["size"]} and [one["id"] for one in owner_bin.items(place["companion"])] == [other["id"]]
    assert [p.name for p in (place["companion"] / owner_bin.FOLDER / item["id"]).iterdir()] == [owner_bin.ITEM]
    assert "product:v/walk.mp4" in owner_bin.taken(place["companion"])
    with pytest.raises(ValueError, match="уже нет"):
        owner_bin.restore(place["companion"], place, item["id"])


@pytest.mark.requires_windows   # elsewhere an open file may be renamed and deleted
def test_for_good_waits_for_the_program_that_holds_a_file(place, monkeypatch):
    item = take(place)
    monkeypatch.setattr(owner_bin, "SECONDS", 0.2)
    with open(place["companion"] / item["preview"], encoding="utf-8"):
        with pytest.raises(ValueError, match="занят другой программой"):
            owner_bin.burn(place["companion"], [item["id"]])
    owner_bin.restore(place["companion"], place, item["id"])                     # nothing of it was deleted
    assert "v/walk.mp4" in tree(place["product"])


def test_for_good_cut_short_is_undone_or_finished(place):
    item, other = take(place), take(place, "v/other.mp4", ())
    home = place["companion"] / owner_bin.FOLDER
    os.rename(home / other["id"] / owner_bin.FILES, home / other["id"] / owner_bin.BURNING)       # not said yet: it can be returned
    owner_bin.restore(place["companion"], place, other["id"])
    assert "v/other.mp4" in tree(place["product"])
    owner_bin.burn(place["companion"], [item["id"]])
    (home / item["id"] / owner_bin.BURNING).mkdir()
    (home / item["id"] / owner_bin.BURNING / "00000.mp4").write_text("held then", encoding="utf-8")
    litter = home / "b-000000000000"
    (litter / owner_bin.FILES).mkdir(parents=True)
    last = take(place, "v/other.mp4", ())
    owner_bin.burn(place["companion"], [last["id"]])
    assert not (home / item["id"] / owner_bin.BURNING).exists() and not litter.exists()


def test_files_whose_record_is_damaged_are_named_and_never_deleted(place):
    item, other = take(place), take(place, "v/other.mp4", ())
    home = place["companion"] / owner_bin.FOLDER
    assert owner_bin.unread(place["companion"]) == []
    (home / item["id"] / owner_bin.ITEM).write_bytes(b"\0" * 400)
    lost = home / "b-222222222222"
    (lost / owner_bin.FILES).mkdir(parents=True)
    (lost / owner_bin.FILES / "00000.mp4").write_text("somebody's", encoding="utf-8")
    owner_bin.burn(place["companion"], [other["id"]])
    assert sorted(owner_bin.unread(place["companion"])) == sorted([f".bin/{item['id']}", ".bin/b-222222222222"])
    assert (place["companion"] / item["preview"]).read_text(encoding="utf-8") == "v/walk.mp4" and (lost / owner_bin.FILES / "00000.mp4").exists()


def test_a_file_lost_from_the_bin_does_not_keep_the_others(place):
    before, item = tree(place["product"]), take(place)
    kept = place["companion"] / owner_bin.FOLDER / item["id"]
    [lost] = [one for one in json.loads((kept / owner_bin.ITEM).read_text(encoding="utf-8"))["moved"] if one["path"] == "v/f_01.png"]
    os.unlink(kept / lost["as"])
    assert owner_bin.restore(place["companion"], place, item["id"])["missing"] == ["v/f_01.png"]
    assert set(before) - set(tree(place["product"])) == {"v/f_01.png"} and owner_bin.items(place["companion"]) == []


def test_a_record_without_any_files_is_not_returned_but_goes_for_good(place):
    item = take(place)
    owner_bin._erase(place["companion"] / owner_bin.FOLDER / item["id"] / owner_bin.FILES)
    with pytest.raises(ValueError, match="только запись"):
        owner_bin.restore(place["companion"], place, item["id"])
    owner_bin.burn(place["companion"], [item["id"]])
    assert owner_bin.items(place["companion"]) == []


def test_for_good_works_on_a_full_disk(place, monkeypatch):
    item, write = take(place), changes._write_json

    def full(path, data, **how):
        if (place["companion"] / owner_bin.FOLDER / item["id"] / owner_bin.BURNING).exists():
            raise OSError(errno.ENOSPC, "no space left")
        write(path, data, **how)
    monkeypatch.setattr(changes, "_write_json", full)
    owner_bin.burn(place["companion"], [item["id"]])
    assert owner_bin.items(place["companion"]) == [] and "product:v/walk.mp4" in owner_bin.taken(place["companion"])


# ---- two windows at once ----------------------------------------------------------------------------------------------------

class Held:
    """A file some program holds for a while: whoever moves it waits inside until ``let_go``."""

    def __init__(self, monkeypatch, name):
        self.reached, self.free, rename = threading.Event(), threading.Event(), os.rename

        def waits(source, target):
            if str(source).endswith(name):
                self.reached.set()
                assert self.free.wait(20)
            rename(source, target)
        monkeypatch.setattr(owner_bin.os, "rename", waits)


def at_once(first, held, second):
    """``second`` begins while ``first`` stands at the held file. What each said: None or the words of its refusal."""
    said = {}

    def run(name, work):
        try:
            work()
            said[name] = None
        except ValueError as exc:
            said[name] = str(exc)
    one = threading.Thread(target=run, args=("first", first))
    one.start()
    assert held.reached.wait(20)
    two = threading.Thread(target=run, args=("second", second))
    two.start()
    two.join(0.5)
    held.free.set()
    one.join(30)
    two.join(30)
    return said


def test_returned_from_two_windows_at_once_nothing_is_lost(place, monkeypatch):
    before, item = tree(place["product"]), take(place)
    held = Held(monkeypatch, "00000.mp4")
    back = lambda: owner_bin.restore(place["companion"], place, item["id"])  # noqa: E731
    said = at_once(back, held, back)
    assert said["first"] is None and "уже нет" in said["second"]
    assert tree(place["product"]) == before and not tree(place["companion"] / owner_bin.FOLDER)


@pytest.mark.parametrize("second", ["restore", "burn"])
def test_a_button_waits_until_the_file_has_gone_to_the_bin_whole(place, monkeypatch, second):
    before, held = tree(place["product"]), Held(monkeypatch, "f_02.png")

    def other():
        [item] = owner_bin.items(place["companion"])
        owner_bin.restore(place["companion"], place, item["id"]) if second == "restore" else owner_bin.burn(place["companion"], [item["id"]])
    said = at_once(lambda: take(place), held, other)
    assert said == {"first": None, "second": None}
    if second == "restore":
        assert tree(place["product"]) == before
    else:
        assert set(tree(place["product"])) == {"v/_thumb/other.jpg", "v/other.mp4"} and owner_bin.items(place["companion"]) == []


def test_a_button_does_not_wait_for_ever(place, monkeypatch):
    item = take(place)
    monkeypatch.setattr(owner_bin, "TURN", 0.2)
    with owner_bin.exclusive_lock(owner_bin._home(place["companion"])):
        with pytest.raises(ValueError, match="Корзина занята"):
            owner_bin.restore(place["companion"], place, item["id"])


def test_what_the_disk_refuses_is_said_in_words(place, monkeypatch):
    item = take(place)
    monkeypatch.setattr(owner_bin, "_restore", lambda *given: (_ for _ in ()).throw(PermissionError(errno.EACCES, "access denied")))
    with pytest.raises(ValueError, match="Диск не дал этого сделать"):
        owner_bin.restore(place["companion"], place, item["id"])


# ---- files sent to BuildBible: versions of a thing in work ------------------------------------------------------------------

def sent(place, asset, *texts):
    out = []
    for n, text in enumerate(texts):
        source = place["product"] / f"{asset}.mp4"
        source.write_text(text, encoding="utf-8")
        jobs.add_asset_file(place["companion"], "owner", asset, source.name, source, expected=out[-1].split("/")[3] if out else None)
        out.append(jobs.asset_state(place["companion"], asset)["file"])
    return out


def assets(place):
    return {a["asset"]: a["file"] for a in jobs.list_assets(place["companion"])}


def bin_sent(place, rel, *more):
    return owner_bin.put(place["companion"], place, ("companion", rel), [("companion", one) for one in more])


def state(place, asset="take"):
    kept = jobs._read_json(place["companion"] / "assets" / asset / "current.json", None)
    return kept and [sha[:6] for sha in kept["stack"]]


def test_the_only_version_goes_with_its_thing_and_the_list_of_things_still_opens(place):
    [one], [other] = sent(place, "take", "a"), sent(place, "spare", "b")
    item = bin_sent(place, one)
    assert assets(place) == {"spare": other}
    assert (place["companion"] / item["preview"]).read_text(encoding="utf-8") == "a"
    owner_bin.restore(place["companion"], place, item["id"])
    assert assets(place) == {"spare": other, "take": one}


def test_a_version_among_others_goes_alone_and_the_thing_stands_at_the_one_before(place):
    first, second, third = sent(place, "take", "a", "b", "c")
    last = bin_sent(place, third)
    assert assets(place) == {"take": second}
    middle = bin_sent(place, second)
    assert assets(place) == {"take": first}
    owner_bin.restore(place["companion"], place, middle["id"])
    owner_bin.restore(place["companion"], place, last["id"])
    assert assets(place) == {"take": third}
    state = jobs.asset_state(place["companion"], "take")
    jobs.undo(place["companion"], "owner", "take", state["sha"])
    assert assets(place) == {"take": second}, "the way back is as it was"


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
@pytest.mark.parametrize("taken", [(2, 1), (1, 2), (0, 2), (2, 0), (0, 1), (1, 0)])
def test_versions_taken_one_by_one_come_back_in_any_order(place, taken, order):
    files = sent(place, "take", "a", "b", "c")
    was = state(place)
    entries = [bin_sent(place, files[n])["id"] for n in taken]
    assert len(assets(place)) == 1 and len(state(place)) == 1
    for n in order:
        owner_bin.restore(place["companion"], place, entries[n])
        assert set(assets(place)) == {"take"}
    assert state(place) == was


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
@pytest.mark.parametrize("taken", [(0, 1), (1, 0)])
def test_all_versions_taken_one_by_one_come_back_in_any_order(place, taken, order):
    files = sent(place, "take", "a", "b")
    was = state(place)
    entries = [bin_sent(place, files[n])["id"] for n in taken]
    assert assets(place) == {} and not (place["companion"] / "assets/take").exists()
    for n in order:
        owner_bin.restore(place["companion"], place, entries[n])
        assert set(assets(place)) == {"take"}
    assert state(place) == was


@pytest.mark.parametrize("seed", range(60))
def test_a_thing_stands_as_it_stood_whatever_the_order(place, seed):
    """Sent, undone, applied again; then its versions are taken away and come back in any order, some of them together."""
    chance, files, texts = random.Random(seed), {}, "abcd"
    for text in texts[:chance.randint(1, 4)]:
        source = place["product"] / "take.mp4"
        source.write_text(text, encoding="utf-8")
        now = jobs.asset_state(place["companion"], "take")["sha"] if files else None
        jobs.add_asset_file(place["companion"], "owner", "take", source.name, source, expected=now)
        files[text] = jobs.asset_state(place["companion"], "take")["file"]
        while len(state(place)) > 1 and chance.random() < 0.4:
            jobs.undo(place["companion"], "owner", "take", jobs.asset_state(place["companion"], "take")["sha"])
    was, current = state(place), jobs.asset_state(place["companion"], "take")["sha"]
    going, entries = [f for f in files.values() if chance.random() < 0.85], []
    chance.shuffle(going)
    while going:
        together = [going.pop() for _ in range(min(len(going), chance.choice((1, 1, 2))))]
        entries.append(bin_sent(place, *together)["id"])
    chance.shuffle(entries)
    for entry in entries:
        owner_bin.restore(place["companion"], place, entry)
        assert set(assets(place)) == {"take"}
    after = jobs._read_json(place["companion"] / "assets/take/current.json", None)
    assert (after["sha"], state(place)) == (current, was)


@pytest.mark.parametrize("seed", range(25))
def test_a_thing_always_has_its_file_whatever_is_done_meanwhile(place, seed):
    """New versions and undos between the takings and the returns: the last thing decided stays, and no list breaks."""
    chance, entries, sends = random.Random(1000 + seed), [], 0
    sent(place, "spare", "s")
    for _ in range(14):
        has = assets(place).get("take")
        what = chance.choice(["send", "send", "undo", "take", "take", "back"])
        by_the_bin = bool(has if what == "take" else entries if what == "back" else False)
        if what == "send":
            sends += 1
            text = chance.choice(["a", "b", f"new {sends}"])
            source = place["product"] / "take.mp4"
            source.write_text(text, encoding="utf-8")
            jobs.add_asset_file(place["companion"], "owner", "take", source.name, source, expected=has and has.split("/")[3])
            assert (place["companion"] / assets(place)["take"]).read_text(encoding="utf-8") == text
        elif what == "undo" and has and len(state(place)) > 1:
            jobs.undo(place["companion"], "owner", "take", has.split("/")[3])
        elif what == "take" and has:
            lying = sorted((place["companion"] / "assets/take/revs").glob("*/take.mp4"))
            entries.append(bin_sent(place, chance.choice(lying).relative_to(place["companion"]).as_posix())["id"])
        elif what == "back" and entries:
            owner_bin.restore(place["companion"], place, entries.pop(chance.randrange(len(entries))))
            if has and chance.random() < 0.3:
                source = place["product"] / "take.mp4"
                source.write_text("the last word", encoding="utf-8")
                jobs.add_asset_file(place["companion"], "owner", "take", source.name, source, expected=assets(place)["take"].split("/")[3])
                last = assets(place)["take"]
                while entries:
                    owner_bin.restore(place["companion"], place, entries.pop())
                    assert assets(place)["take"] == last
        assert "spare" in assets(place), "the list of things opens"
        kept = state(place)
        assert kept is None or kept
        if by_the_bin:   # sending the same file twice is a step of its own; the bin adds none like it
            assert kept is None or all(a != b for a, b in zip(kept, kept[1:]))


def test_the_only_version_taken_from_two_windows_at_once(place):
    for turn in range(8):
        [one] = sent(place, f"t{turn}", "a")
        start, said = threading.Barrier(2), []

        def go():
            start.wait()
            try:
                said.append(bin_sent(place, one)["id"])
            except ValueError as exc:
                said.append(str(exc))
        both = [threading.Thread(target=go) for _ in range(2)]
        [t.start() for t in both]
        [t.join() for t in both]
        entries = [s for s in said if s.startswith("b-")]
        assert len(entries) == 1 and assets(place) == {}
        owner_bin.restore(place["companion"], place, entries[0])
        assert assets(place) == {f"t{turn}": one}
        bin_sent(place, one)


def test_the_same_file_sent_while_it_is_being_taken_away(place, monkeypatch):
    """An agent sends it again between the two steps: the thing never names a version that is not there."""
    [one] = sent(place, "take", "a")
    rename = os.rename

    def sends(source, target):
        if os.path.isdir(source) and "revs" in str(source):
            monkeypatch.setattr(owner_bin.os, "rename", rename)
            sent(place, "take", "a")
        rename(source, target)
    monkeypatch.setattr(owner_bin.os, "rename", sends)
    with pytest.raises(ValueError, match="только что прислали"):
        bin_sent(place, one)
    assert assets(place) == {"take": one} and owner_bin.items(place["companion"]) == []


def test_a_version_taken_away_while_it_is_being_sent_again(place, monkeypatch):
    """The thing stands on the second version, the first is sent once more, and the owner takes that first one away meanwhile."""
    one, now = sent(place, "take", "a", "b")
    store, source = jobs._store_revision, place["product"] / "take.mp4"
    source.write_text("a", encoding="utf-8")

    def again():
        jobs.add_asset_file(place["companion"], "owner", "take", source.name, source, expected=now.split("/")[3])

    def stored(*given):
        sha = store(*given)
        monkeypatch.setattr(jobs, "_store_revision", store)
        bin_sent(place, one)
        return sha
    monkeypatch.setattr(jobs, "_store_revision", stored)
    with pytest.raises(ValueError, match="только что убрали"):
        again()
    assert assets(place) == {"take": now}
    again()
    assert assets(place) == {"take": one}


def test_an_empty_folder_in_its_place_is_no_version(place):
    [one] = sent(place, "take", "a")
    item = bin_sent(place, one)
    (place["companion"] / one).parent.mkdir(parents=True)
    owner_bin.restore(place["companion"], place, item["id"])
    assert assets(place) == {"take": one}


def test_the_same_content_under_another_name_keeps_the_entry(place):
    [one] = sent(place, "take", "a")
    item = bin_sent(place, one)
    source = place["product"] / "renamed.mp4"
    source.write_text("a", encoding="utf-8")
    jobs.add_asset_file(place["companion"], "owner", "take", source.name, source, expected=None)
    with pytest.raises(ValueError, match="под другим именем"):
        owner_bin.restore(place["companion"], place, item["id"])
    assert assets(place)["take"].endswith("/renamed.mp4") and [i["id"] for i in owner_bin.items(place["companion"])] == [item["id"]]


def test_for_good_after_a_power_cut_leaves_the_thing_that_never_left(place, monkeypatch):
    """The thing has let go of the version, and the power went before the version moved."""
    [one] = sent(place, "take", "a")

    class PowerCut(BaseException):
        pass

    def cut(source, target):
        raise PowerCut
    monkeypatch.setattr(owner_bin, "_carry", cut)
    monkeypatch.setattr(jobs, "return_versions", cut_short := lambda *given: (_ for _ in ()).throw(PowerCut()))
    with pytest.raises(PowerCut):
        bin_sent(place, one)
    monkeypatch.undo()
    assert cut_short and assets(place) == {}
    [item] = owner_bin.items(place["companion"])
    owner_bin.burn(place["companion"], [item["id"]])
    assert assets(place) == {"take": one}


def test_a_link_inside_a_version_goes_and_what_is_behind_it_stays(place, tmp_path):
    [one] = sent(place, "take", "a")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "mine.txt").write_text("mine", encoding="utf-8")
    link((place["companion"] / one).parent / "door", outside)
    item = bin_sent(place, one)
    assert item["size"] < 1000
    owner_bin.burn(place["companion"], [item["id"]])
    assert (outside / "mine.txt").read_text(encoding="utf-8") == "mine"
    assert [p.name for p in (place["companion"] / owner_bin.FOLDER / item["id"]).iterdir()] == [owner_bin.ITEM]


def test_two_versions_of_one_thing_go_in_one_card(place):
    files = sent(place, "take", "a", "b", "c")
    was = state(place)
    some = bin_sent(place, files[2], files[0])
    assert assets(place) == {"take": files[1]}
    owner_bin.restore(place["companion"], place, some["id"])
    assert state(place) == was
    whole = bin_sent(place, *files)
    assert assets(place) == {} and whole["count"] == 3
    owner_bin.restore(place["companion"], place, whole["id"])
    assert state(place) == was and assets(place) == {"take": files[2]}


def test_the_same_file_sent_again_meanwhile_is_no_obstacle(place):
    [one] = sent(place, "take", "a")
    item = bin_sent(place, one)
    assert sent(place, "take", "a") == [one]
    owner_bin.restore(place["companion"], place, item["id"])
    assert assets(place) == {"take": one} and len(state(place)) == 1


def test_a_thing_that_stood_at_an_older_version_stands_there_again(place):
    first, second = sent(place, "take", "a", "b")
    jobs.undo(place["companion"], "owner", "take", second.split("/")[3])
    item = bin_sent(place, first)
    assert assets(place) == {"take": second}
    owner_bin.restore(place["companion"], place, item["id"])
    assert assets(place) == {"take": first}


def test_a_newer_version_is_not_pushed_out_by_one_that_comes_back(place):
    first, second = sent(place, "take", "a", "b")
    item = bin_sent(place, second)
    source = place["product"] / "new.mp4"
    source.write_text("new", encoding="utf-8")
    jobs.add_asset_file(place["companion"], "owner", "take", source.name, source, expected=first.split("/")[3])
    newest = assets(place)["take"]
    owner_bin.restore(place["companion"], place, item["id"])
    assert assets(place)["take"] == newest and (place["companion"] / second).is_file()


def test_working_files_of_the_studio_are_not_taken(place):
    run = place["companion"] / "jobs/j-1/out/x.mp4"
    run.parent.mkdir(parents=True)
    run.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="рабочий файл Студии"):
        bin_sent(place, "jobs/j-1/out/x.mp4")


def test_the_events_of_the_bin_are_written_by_the_bin_alone(place):
    for kind in ("file_binned", "file_returned", "file_burned"):
        with pytest.raises(ValueError):
            changes.record_owner_event(place["companion"], kind, "v/walk.mp4", "x")


def test_preflight_refuses_revision_with_new_component(place):
    from buildbible.extensions.workbench import bin_preflight as bp

    old, current = sent(place, "take", "first", "second")
    first = place["companion"] / old
    os.utime(first, (1000, 1000))
    sibling = first.with_name("new.png")
    sibling.write_bytes(b"untouched")
    key = "companion:" + old
    facts = {key: bp.Evidence("derived", bp.calc_file_sha256(first), closed=True)}
    selection = bp.Selection(project_id="demo", before="2026-12-20T00:00:00+01:00", keys=[key], verdict="all")
    marks = {key: {"verdict": "dislike", "updated_at": "2026-12-19T13:00:00+01:00"}}
    plan = bp.inspect(selection, place, marks, bp.Snapshot("revision", facts, complete=True))
    assert plan["rows"][0]["group"] == "blocked"
    assert "новый или непроверенный файл" in plan["rows"][0]["blockers"][0]
    assert sibling.read_bytes() == b"untouched" and assets(place) == {"take": current}
