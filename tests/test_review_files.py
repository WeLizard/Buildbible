"""«Просмотр и оценка» (V-174): which files are one work in several forms, and what stays by itself."""
from __future__ import annotations

import os

import pytest

from buildbible.extensions.workbench import review_files as rf
from buildbible.onboarding import viewer_files as vf

KIND = {".mp4": "video", ".webm": "video", ".wav": "audio", ".mp3": "audio"}


def rows(*paths, modified=1000.0, sizes=None):
    return [{"path": p, "name": p.rpartition("/")[2], "size": (sizes or {}).get(p, 10), "modified": modified, "kind": KIND.get(p[p.rfind("."):], "image")} for p in paths]


def told(*paths, info=None, verdicts=None, sizes=None):
    """The cells in short: {path of the main file: {title of a tab: [its files]}}; a row of frames is «prefix×count»."""
    out = {}
    for cell in rf.cells({"product": rows(*paths, sizes=sizes)}, info or {}, verdicts or {})["product"]:
        own = cell["path"] if not cell.get("frames") else f"{cell['frames']['prefix']}×{cell['frames']['count']}"
        out[own] = {t["title"]: [f"{t['frames']['prefix']}×{t['frames']['count']}"] if t.get("frames") else [f["path"] for f in t["files"]] for t in cell.get("forms", [])}
    return out


def frames(prefix, count, step=1, digits=4, ext=".png"):
    return [f"{prefix}{i * step:0{digits}}{ext}" for i in range(count)]


def test_a_take_with_its_frames_sheet_and_sound_is_one_cell():
    assert told("rec/01_run/take.mp4", "rec/01_run/sound.mp4", "rec/01_run/cuts.jpg", *frames("rec/01_run/f_", 40)) == {
        "rec/01_run/take.mp4": {"Со звуком": ["rec/01_run/sound.mp4"], "Кадры": ["rec/01_run/f_×40"], "Лист": ["rec/01_run/cuts.jpg"]}}


def test_what_is_named_by_a_video_belongs_to_the_longest_such_name():
    assert told("v/walk.mp4", "v/walk_fast.mp4", "v/walk_sheet.png", "v/walk_fast_sheet.png", "v/walk_times.png", "v/walk_fast.jpg", "v/walk.wav", "v/walk_compare.mp4") == {
        "v/walk.mp4": {"Сравнение": ["v/walk_compare.mp4"], "Лист": ["v/walk_sheet.png"], "times": ["v/walk_times.png"], "Звук": ["v/walk.wav"]},
        "v/walk_fast.mp4": {"Кадр": ["v/walk_fast.jpg"], "Лист": ["v/walk_fast_sheet.png"]}}


@pytest.mark.parametrize("paths", [
    ("v/walk_v1.mp4", "v/walk_v2.mp4"),                       # attempts: they are versions, not forms
    ("v/walk.mp4", "v/walk_v2.png", "v/walk_2.png"),          # a picture of the next version, whose video is not here
    ("v/walk.mp4", "v/walk_v2_sheet.png", "v/walk_02_sheet.png", "v/walk_sheet_v3.png", "v/walk_take2.png", "v/walk_try3_sheet.png"),
    ("v/walk_v1.mp4", "v/walk_v2_sheet.png"),
    ("t/壁.png", "t/床_normal.png"),                          # names of another script are names too
    ("t/turn.png", "t/turn_r.png", "t/turn_e.png"),
    ("art/hero.png", "art/hero_front.png", "art/hero_side.png"),
    ("art/turn_l.png", "art/turn_r.png", "art/turn.png"),     # letters alone do not make maps of a material
    ("v/one.mp4", "v/two.mp4", "v/sheet.png"),                # whose sheet it is nobody knows
    ("one/walk.mp4", "two/walk_sheet.png"),                   # another folder
    ("a/sheet_walk.png", "a/sheet_run.png"),
    tuple(frames("spine_a_", 32, digits=2)), tuple(frames("DCIM/IMG_", 60)),
])
def test_works_of_their_own_are_not_put_together(paths):
    assert told(*paths) == {p: {} for p in paths}


def test_the_only_video_of_a_folder_takes_what_has_no_name_of_its_own():
    cell = told("v/film.mp4", "v/storyboard.jpg", *frames("v/frames/", 3), "v/sheets/a.jpg", "v/sheets/b.jpg")["v/film.mp4"]
    assert cell["Кадры"] == ["v/frames/×3"] and sorted(cell["Листы"]) == ["v/sheets/a.jpg", "v/sheets/b.jpg", "v/storyboard.jpg"]


def test_frames_without_a_video_are_a_cell_with_the_sheets_beside_them():
    assert told(*frames("rec/x/frames/f-", 50, digits=5, ext=".jpg"), "rec/x/sheets/one.jpg", "rec/x/sheets/two.jpg") == {
        "rec/x/frames/f-×50": {"Листы": ["rec/x/sheets/one.jpg", "rec/x/sheets/two.jpg"]}}


def test_a_row_of_frames_is_kept_as_numbers():
    row = rf.cells({"p": rows(*frames("r/f_", 5, step=6), "r/f_0100.png", "r/f_0106.png")})["p"][0]
    assert row["path"] == "r/f_0000.png"
    assert row["frames"] | {"size": 0, "modified": 0} == {"prefix": "r/f_", "digits": 4, "ext": ".png", "spans": [[0, 24, 6], [100, 106, 6]], "count": 7, "size": 0, "modified": 0}
    plain = rf.cells({"p": rows(*(f"seq/{i}.png" for i in range(1, 13)))})["p"][0]["frames"]
    assert (plain["digits"], plain["spans"]) == (1, [[1, 12, 1]]), "numbers without zeros before them are one row too"
    assert told(*frames("render/shot_", 30)) == {"render/shot_×30": {}}, "a long even row is frames without the word"


def test_maps_of_a_material_stand_with_its_colour():
    assert told("t/wall_BaseColor.png", "t/wall_Normal.png", "t/wall_Roughness.png", "t/roof.png", "t/roof_normal.png", "t/floor_normal.png") == {
        "t/wall_BaseColor.png": {"Рельеф": ["t/wall_Normal.png"], "Шероховатость": ["t/wall_Roughness.png"]}, "t/roof.png": {"Рельеф": ["t/roof_normal.png"]}, "t/floor_normal.png": {}}
    many = rf.cells({"p": rows(*(f"t/wall_{m}.png" for m in ("basecolor", "normal", "roughness", "ao", "metallic", "height")))})["p"][0]["forms"]
    assert [t["title"] for t in many] == ["Карты"] and [f["says"] for f in many[0]["files"]] == ["Рельеф", "Шероховатость", "Затенение", "Металл", "Высота"]


def test_only_a_small_copy_of_a_picture_that_is_shown_is_out_of_sight():
    paths = ("art/a.png", "art/_thumb/a.jpg", "art/_thumb/lost.jpg", "v/b.mp4", "v/thumbs/b.jpg", "v/c.wav", "v/thumbs/c.jpg")
    assert told(*paths, sizes={"art/a.png": 900}) == {
        "art/a.png": {}, "art/_thumb/lost.jpg": {}, "v/b.mp4": {"Превью": ["v/thumbs/b.jpg"]}, "v/c.wav": {"Превью": ["v/thumbs/c.jpg"]}}
    assert told(*paths[:2]) == {"art/a.png": {"Превью": ["art/_thumb/a.jpg"]}}, "not smaller: it may be another picture"
    # Said to be made from a thumbnail that nobody sees: it stays where it can be seen.
    assert told("art/a.png", "art/_thumb/a.jpg", "w.png", sizes={"art/a.png": 900}, info={"product:w.png": {"made_from": "product:art/_thumb/a.jpg"}}) == {"art/a.png": {}, "w.png": {}}


def test_every_file_is_somewhere():
    """Whatever the names are, a file of the walk is a cell, a tab, a frame of a row or a small copy of a picture that is shown."""
    paths = [*frames("v/walk_f_", 7), "v/walk.mp4", "v/walk_v2_sheet.png", "v/walk_sheet.png", "v/Walk_Sheet.jpg", "v/.png", "v/_.png", "v/sheet.png", "v/sheets/walk.png", "v/thumbs/walk.png",
             "v/thumbs/thumbs/walk.png", "t/a_n.png", "t/a_c.png", "t/a_normal.png", "t/A.png", "x/кадр_1.png", "x/кадр_2.png", "x/кадр_3.png", "壁.png", "frames/1.png", "frames/2.png", "frames/3.png"]
    keys = [f"product:{p}" for p in paths]
    for n in range(len(paths)):                               # each of them once set apart and once made from the next
        for info in ({keys[n]: {"made_from": "alone"}}, {keys[n]: {"made_from": keys[(n + 1) % len(keys)]}}):
            seen = set()
            for cell in rf.cells({"product": rows(*paths)}, info)["product"]:
                for one in ({"files": [cell], "frames": cell.get("frames")}, *cell.get("forms", [])):
                    seen.update(f["path"] for f in one["files"])
                    for a, b, step in (one.get("frames") or {}).get("spans", []):
                        seen.update(f"{one['frames']['prefix']}{str(i).zfill(one['frames']['digits'])}{one['frames']['ext']}" for i in range(a, b + 1, step))
            assert seen == set(paths), info


def test_one_picture_in_two_formats_is_one_cell():
    assert told("a/hero.webp", "a/hero.png", "a/clip.webm", "a/clip.mp4") == {"a/hero.png": {"WEBP": ["a/hero.webp"]}, "a/clip.mp4": {"WEBM": ["a/clip.webm"]}}


def test_a_word_of_the_owner_never_goes_out_of_sight():
    like, rework = {"verdict": "like", "comment": "", "remarks": []}, {"verdict": "rework", "comment": "", "remarks": []}
    paths, key = ("v/walk.mp4", "v/walk_compare.mp4"), "product:v/walk_compare.mp4"
    one, two = {"v/walk.mp4": {"Сравнение": ["v/walk_compare.mp4"]}}, {p: {} for p in paths}
    assert told(*paths, verdicts={key: rework}) == two
    assert told(*paths, verdicts={key: like, "product:v/walk.mp4": like}) == one, "the same mark on both says nothing more"
    assert told(*paths, verdicts={key: {**like, "comment": "рука"}, "product:v/walk.mp4": like}) == two
    assert told(*paths, verdicts={key: {"verdict": "", "comment": " ", "remarks": []}}) == one
    # A mark on one frame keeps that frame apart; on the first one it is the mark of the row.
    some = told(*frames("r/f_", 9), verdicts={"product:r/f_0004.png": like, "product:r/f_0000.png": like})
    assert some == {"r/f_×8": {}, "r/f_0004.png": {}}
    # A long row without the word for frames stays a row when some of its frames are marked.
    marked = {f"product:r/shot_{n:04}.png": like for n in (5, 11, 17, 23, 29)}
    assert told(*frames("r/shot_", 48), verdicts=marked) == {"r/shot_×43": {}, **{k.partition(":")[2]: {} for k in marked}}


def test_an_attempt_of_a_series_is_no_form_of_another_file():
    paths, sheet = ("v/walk.mp4", "v/walk_sheet.png"), "product:v/walk_sheet.png"
    assert told(*paths, info={sheet: {"title": "Фазы", "series": "S"}}) == {p: {} for p in paths}
    same = {sheet: {"series": "S"}, "product:v/walk.mp4": {"series": "S"}}
    assert told(*paths, info=same) == {"v/walk.mp4": {"Лист": ["v/walk_sheet.png"]}}, "of the same series: a form of that attempt"


def test_a_mark_is_compared_with_the_cell_the_file_would_stand_in():
    like, rework = {"verdict": "like"}, {"verdict": "rework"}
    key = "product:v/{}.png".format
    info = {key("x"): {"made_from": "product:v/walk.mp4"}, key("y"): {"made_from": key("x")}}
    assert told("v/walk.mp4", "v/x.png", "v/y.png", info=info, verdicts={"product:v/walk.mp4": like, key("x"): rework, key("y"): like}) == {"v/walk.mp4": {}, "v/x.png": {}, "v/y.png": {}}


def test_a_row_is_as_new_as_its_newest_frame():
    late = [*rows(*frames("r/f_", 5)), *rows("r/f_0005.png", modified=2000.0)]
    assert rf.cells({"p": late})["p"][0]["modified"] == 2000.0


def test_what_is_said_outright_wins_over_names():
    paths = ("v/walk.mp4", "v/walk_sheet.png", "v/other.png", "v/deep.png")
    key = "product:v/{}".format
    info = {key("walk_sheet.png"): {"made_from": "alone"}, key("other.png"): {"made_from": key("walk.mp4")}, key("deep.png"): {"made_from": key("other.png")}}
    assert told(*paths, info=info) == {"v/walk.mp4": {"Картинка": ["v/deep.png", "v/other.png"]}, "v/walk_sheet.png": {}}
    # What is set apart keeps what is named by it, and does not leave it to a neighbour.
    slow = {key("walk_slow.mp4"): {"made_from": "alone"}}
    assert told("v/walk.mp4", "v/walk_slow.mp4", "v/walk_slow_sheet.png", info=slow) == {"v/walk.mp4": {}, "v/walk_slow.mp4": {"Лист": ["v/walk_slow_sheet.png"]}}
    assert told("v/a.mp4", "v/b.mp4", *frames("v/f_", 9), info={key("b.mp4"): {"made_from": "alone"}}) == {"v/a.mp4": {}, "v/b.mp4": {}, "v/f_×9": {}}
    # Named round in a ring, both stay by themselves; when the file named is not there, the names speak again.
    ring = {key("other.png"): {"made_from": key("deep.png")}, key("deep.png"): {"made_from": key("other.png")}, key("walk_sheet.png"): {"made_from": key("gone.mp4")}}
    assert told(*paths, info=ring) == {"v/walk.mp4": {"Лист": ["v/walk_sheet.png"]}, "v/other.png": {}, "v/deep.png": {}}
    # Across sources: the copy given to BuildBible and what it is made from.
    both = rf.cells({"product": rows("v/walk.mp4"), "companion": rows("assets/x/revs/a/x.png")}, {"companion:assets/x/revs/a/x.png": {"made_from": key("walk.mp4")}})
    assert both["companion"] == [] and both["product"][0]["forms"][0]["files"][0]["root"] == "companion"


def test_an_old_copy_is_a_version_of_the_file_in_work():
    """A copy laid aside before a new version is put in its place must not look like one more result (31.12.2026)."""
    of = lambda *paths: rf.laid_aside(paths)  # noqa: E731
    walk = "clips/walk.mp4"
    assert of(walk, "clips/_backup_2026-12-31/walk.mp4", "_backup_2026-12-31/before_hands/walk.mp4", "clips/_backup_2026-12-30/walk_before_hands.mp4") == dict.fromkeys(
        ["clips/_backup_2026-12-31/walk.mp4", "_backup_2026-12-31/before_hands/walk.mp4", "clips/_backup_2026-12-30/walk_before_hands.mp4"], walk)
    assert of("suit/maps/AO.png", "suit/_backup_1/maps/AO.png", "boots/maps/AO.png") == {"suit/_backup_1/maps/AO.png": "suit/maps/AO.png"}
    # Which of two it was, or a name that says nothing, or a file of another place: it stays by itself. So does what is only named «old».
    assert of("a/walk.mp4", "b/walk.mp4", "_backup/walk.mp4") == {}
    assert of("a/front.png", "_backup/front.png") == {} and of("a/walk.mp4", "b/_backup/walk.mp4") == {}
    assert of("walk.mp4", "old_radio/walk.mp4") == {} and of("_backup/walk.mp4") == {}


def test_the_listing_names_the_card_an_old_copy_stands_in(tmp_path):
    for name in ("v/walk.mp4", "v/walk_sheet.png", "_backup_1/walk.mp4", "_backup_1/walk_sheet.png", "_backup_1/v/walk_sheet.png", "_backup_1/run.mp4"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    files = rf.listing({"product": tmp_path}, {}, {}, {}, {})["product"]["files"]
    says = {f"{folder}/{f['name']}": f.get("earlier_of") for kind in files.values() for folder, cells in kind.items() for f in cells}
    # The sheet in work is a tab of the video: its old copy goes to the card of the video.
    assert says == {"v/walk.mp4": None, "_backup_1/walk.mp4": "v/walk.mp4", "_backup_1/v/walk_sheet.png": "v/walk.mp4", "_backup_1/run.mp4": None}


def test_takes_of_one_work_beside_a_file_are_known_by_their_names():
    beside = lambda name, *others: rf.takes_beside(f"v/{name}", "video", {"v": rows(*(f"v/{n}" for n in (name, *others)))})  # noqa: E731
    assert beside("walk_v2.mp4", "walk.mp4", "walk_heel.mp4", "run_v2.mp4") == ["v/walk.mp4"]
    assert beside("walk.mp4", "walk_new.mp4", "walk_take03.mp4") == ["v/walk_new.mp4", "v/walk_take03.mp4"]
    assert beside("walk.mp4", "talk.mp4") == [] and beside("01.mp4", "02.mp4") == []
    # A number alone is the number of a thing in a set (31.12.2026: sixteen spines of books were offered as takes of one).
    assert beside("spine_01.mp4", "spine_02.mp4", "spine.mp4", "spine (3).mp4") == []
    assert beside("spine_01_v2.mp4", "spine_01.mp4", "spine_02.mp4", "spine_02_v2.mp4") == ["v/spine_01.mp4"]


def test_the_listing_reads_folders_once_and_says_when_nothing_changed(tmp_path, monkeypatch):
    for name in ("v/walk.mp4", "v/walk_sheet.png", "v/a.wav", "hidden/b.mp4", "v/readme.txt", "node_modules/c.mp4"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    os.utime(tmp_path / "v/walk.mp4", (2000, 2000.25))
    ask = lambda seen={}, **more: rf.listing({"product": tmp_path, "gone": tmp_path / "no"}, {"product": {"under": [], "skip": ["hidden"]}}, seen, {}, {})  # noqa: E731, B006
    first = ask()
    assert first["gone"] == {"error": "Папка источника недоступна"}
    one = first["product"]
    assert one["files"]["video"] == {"v": [{"name": "walk.mp4", "size": 1, "modified": 2000.25, "says": "Ролик", "forms": one["files"]["video"]["v"][0]["forms"]}]}
    assert [f["path"] for f in one["files"]["video"]["v"][0]["forms"][0]["files"]] == ["v/walk_sheet.png"]
    assert one["files"]["image"] == {} and list(one["files"]["audio"]) == ["v"] and one["part"] is False
    assert ask({"product": one["sign"]})["product"] == {"same": True}
    (tmp_path / "v/new.mp4").write_bytes(b"x")
    assert "files" in ask({"product": one["sign"]})["product"]
    monkeypatch.setattr(rf, "CELLS", 1)
    assert ask()["product"]["part"] is True and sum(map(len, ask()["product"]["files"]["video"].values())) == 1


def test_a_walk_for_several_kinds_is_the_walk_for_each_of_them(tmp_path):
    for name in ("a.mp4", "b/c.PNG", "b/d.wav", "e.glb"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    both = vf.find_files(tmp_path, ("video", "image"), 10, 5.0)["files"]
    assert {(f["path"], f["kind"]) for f in both} == {("a.mp4", "video"), ("b/c.PNG", "image")}
    assert [set(f) for f in vf.find_kind(tmp_path, "image")["files"]] == [{"path", "name", "size", "modified"}]


def test_a_cut_list_keeps_the_newest_files(tmp_path):
    """More files than the list holds: what was made last is what the owner looks for."""
    import os
    for n in range(30):
        path = tmp_path / f"day_{n % 5}" / f"take_{n:02d}.mp4"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x")
        os.utime(path, (1_700_000_000 + n, 1_700_000_000 + n))
    found = vf.find_files(tmp_path, ("video",), 4, 5.0)
    assert found["truncated"] is True and found["stopped"] is False
    cut = vf.find_files(tmp_path, ("video",), 40, -1.0)     # out of time at the first name
    assert cut["truncated"] is True and cut["stopped"] is True and len(cut["files"]) < 30
    assert [f["name"] for f in found["files"]] == ["take_29.mp4", "take_28.mp4", "take_27.mp4", "take_26.mp4"]
