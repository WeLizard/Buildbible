"""«Видео и GIF»: pictures out of a film, a GIF or an archive and an animation out of them (extensions/workbench/video_gif.py)."""
import base64
import io
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from buildbible.extensions.media_workbench import frame_set as fs
from buildbible.extensions.workbench import video_compress as vc
from buildbible.extensions.workbench import video_gif as vg
from test_face_live import node

COLOURS = [(220, 40, 40), (40, 200, 60), (50, 70, 230), (240, 220, 40)]


def _png(colour, size=(40, 30)):
    out = io.BytesIO()
    Image.new("RGBA", size, (*colour, 255) if len(colour) == 3 else colour).save(out, "PNG")
    return out.getvalue()


def _gif(path, delays=(100, 200, 50, 400), size=(40, 30), loop=0):
    images = [Image.new("RGB", size, c) for c in COLOURS[:len(delays)]]
    images[0].save(path, save_all=True, append_images=images[1:], duration=list(delays), **({} if loop is None else {"loop": loop}))
    return path


def _zip(path, names, manifest=None, size=(40, 30)):
    with zipfile.ZipFile(path, "w") as bundle:
        for i, name in enumerate(names):
            bundle.writestr(name, _png(COLOURS[i % 4], size))
        if manifest is not None:
            bundle.writestr("manifest.json", json.dumps(manifest))
    return path


def _film(path, seconds=2, fps=12, size="160x90", sound=True):
    """A film whose picture is brighter from second to second."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not vc.binaries():
        pytest.skip("local FFmpeg and ffprobe needed")
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s={size}:r={fps}", *(["-f", "lavfi", "-i", "sine=frequency=500"] if sound else []),
                    "-t", str(seconds), "-c:v", "libx264", "-pix_fmt", "yuv420p", *(["-c:a", "aac"] if sound else []), str(path)], check=True, timeout=30)
    return path


def _run(op, source, out, **params):
    out.mkdir(parents=True)
    params = json.loads(json.dumps(params))  # as they come over the wire
    return op({"video": source}, (vg.GifParams if op is vg._gif else vg.FrameParams if op is vg._frames else vc.CompressParams)(**params), out)


def _seen(path):
    """The colour of the middle and the delay of every picture of an animation."""
    with Image.open(path) as image:
        out = []
        for i in range(image.n_frames):
            image.seek(i)
            image.load()
            out.append((image.convert("RGBA").getpixel((image.size[0] // 2, image.size[1] // 2)), image.info["duration"]))
        return out


def _near(a, b, far=14):
    return all(abs(x - y) <= far for x, y in zip(a, b))


# ---- the counting ---------------------------------------------------------------------------------------------------------

def test_even_pictures_stand_hundredths_of_a_second_and_the_whole_keeps_its_length():
    rows = fs.even(24, 1000 / 24)
    assert sum(ms for _at, ms in rows) == 1000 and {ms for _at, ms in rows} == {40, 50}
    assert rows[12][0] == pytest.approx(500)


def test_a_stretch_of_uneven_pictures():
    delays = [100, 200, 50, 400]
    assert fs.taken(delays, 0, 0, 0) == [(0, 0, 100), (1, 100, 200), (2, 300, 50), (3, 350, 400)]
    assert fs.taken(delays, 150, 400, 0) == [(1, 150, 150), (2, 300, 50), (3, 350, 50)], "a picture that is cut stands shorter"
    assert [i for i, _at, _ms in fs.taken(delays, 0, 0, 10)] == [0, 1, 1, 2, 3, 3, 3, 3]
    with pytest.raises(ValueError, match="Конец отрезка"):
        fs.taken(delays, 800, 0, 0)


@pytest.mark.parametrize("said, stands", [(0, 100), (10, 100), (None, 100), (17, 17), (20, 20), (70, 70)])
def test_a_delay_is_the_one_a_browser_shows(said, stands):
    assert fs.shown(said) == stands


def test_no_picture_of_an_animation_is_too_short_and_the_whole_goes_as_fast_as_it_went():
    frames = [fs.Frame(Path(f"{i}.png"), at, ms) for i, (at, ms) in enumerate(fs.even(60, 1000 / 60))]
    assert min(f.ms for f in frames) == 10, "60 pictures in a second do not fit hundredths of a second"
    made = fs.steady(frames)
    assert min(f.ms for f in made) >= 20 and sum(f.ms for f in made) == 1000 and len(made) > 35
    kept = [fs.Frame(Path("a.png"), 0, 20), fs.Frame(Path("b.png"), 20, 300), fs.Frame(Path("a.png"), 320, 50)]
    assert fs.steady(kept) == kept, "delays that a browser shows stay as they are"
    assert [f.ms for f in fs.steady([fs.Frame(Path("a.png"), 0, 10)])] == [20]


def test_too_many_pictures_are_refused_with_a_way_out():
    with pytest.raises(ValueError, match="короче или кадры реже"):
        fs.refuse_many(601)


# ---- a GIF and an archive ---------------------------------------------------------------------------------------------------

def test_a_gif_comes_apart_with_its_delays(tmp_path):
    made = _run(vg._frames, _gif(tmp_path / "a.gif"), tmp_path / "out")
    told = json.loads(made["report"].read_text(encoding="utf-8"))
    assert [(f["file"], f["t"], f["duration_ms"]) for f in told["frames"]] == [
        ("frames/0001.png", 0, 100), ("frames/0002.png", 0.1, 200), ("frames/0003.png", 0.3, 50), ("frames/0004.png", 0.35, 400)]
    assert told["loop"] == 0 and made["sheet"].is_file()
    for row, colour in zip(told["frames"], COLOURS):
        assert _near(Image.open(tmp_path / "out" / row["file"]).getpixel((20, 15)), colour)


def test_an_archive_made_by_hand_goes_in_the_order_of_its_numbers(tmp_path):
    rows, loop = fs.archive_list(_zip(tmp_path / "a.zip", ["b/10.png", "b/2.png", "b/1.png"]))
    assert ([name for name, _ms in rows], {ms for _name, ms in rows}, loop) == (["b/1.png", "b/2.png", "b/10.png"], {100}, 0)


def test_an_archive_made_here_keeps_its_delays_and_a_drawn_over_picture_wins(tmp_path):
    names = ["frames/0001.png", "frames/0002.png", "keyframes/0001.png", "edited/0002.png"]
    rows, loop = fs.archive_list(_zip(tmp_path / "a.zip", names, {"loop": 2, "frames": [{"file": "frames/0002.png", "duration_ms": 70}, {"file": "frames/0001.png", "duration_ms": 0}]}))
    assert (rows, loop) == ([("edited/0002.png", 70), ("frames/0001.png", 100)], 2)


def test_an_archive_packed_again_with_its_folder_keeps_its_delays(tmp_path):
    path = _zip(tmp_path / "a.zip", ["walk/frames/0001.png", "walk/frames/0002.png", "walk/edited/0001.png"])
    with zipfile.ZipFile(path, "a") as bundle:
        bundle.writestr("walk/manifest.json", json.dumps({"loop": 0, "frames": [{"file": "frames/0002.png", "duration_ms": 10}, {"file": "frames/0001.png", "duration_ms": 80}]}))
    assert fs.archive_list(path) == ([("walk/frames/0002.png", 10), ("walk/edited/0001.png", 80)], 0)


@pytest.mark.parametrize("harm, said", [("password", "закрыт паролем"), ("method", "необычным способом"), ("bytes", "Картинка не читается: 1.png")])
def test_an_archive_that_cannot_be_read_says_why(tmp_path, harm, said):
    path = _zip(tmp_path / "a.zip", ["1.png", "2.png"])
    data = bytearray(path.read_bytes())
    head, listed = data.index(b"PK\x03\x04"), data.index(b"PK\x01\x02")
    if harm == "password":
        data[head + 6] |= 1
        data[listed + 8] |= 1
    elif harm == "method":
        data[head + 8:head + 10] = data[listed + 10:listed + 12] = (97).to_bytes(2, "little")
    else:
        data[head + 60:head + 90] = bytes(30)
    path.write_bytes(data)
    with pytest.raises(ValueError, match=said):
        vg.about(path)


def test_a_moving_png_is_an_animation_and_a_still_one_is_not(tmp_path):
    images = [Image.new("RGBA", (40, 30), (*c, 255)) for c in COLOURS[:3]]
    images[0].save(tmp_path / "a.png", save_all=True, append_images=images[1:], duration=[17, 17, 200], loop=0)
    told = vg.about(tmp_path / "a.png")
    assert (told["kind"], told["codec"], told["ms"]) == ("gif", "png", [17, 17, 200])
    (tmp_path / "still.png").write_bytes(_png(COLOURS[0]))
    with pytest.raises(ValueError, match="обычная картинка"):
        vg.about(tmp_path / "still.png")


def test_what_a_work_has_made_opens_by_its_own_name(tmp_path, monkeypatch):
    from buildbible.extensions.workbench import folders
    made = tmp_path / "jobs" / "j-1" / "a.gif"
    made.parent.mkdir(parents=True)
    _gif(made)
    monkeypatch.setattr(folders, "project_folders", lambda _state, _project: (tmp_path, tmp_path))
    monkeypatch.setattr(vg.jobs, "job_output_file", lambda _companion, ref: (made, {}) if ref == "job:j-1/gif@00" else pytest.fail(ref))
    told = vg.action("about", {"project": "p", "video": "job:j-1/gif@00"}, None)
    assert (told["video"], told["file"], told["name"], told["kind"]) == ("job:j-1/gif@00", "jobs/j-1/a.gif", "a.gif", "gif")


def test_pictures_of_different_sizes_stand_in_the_middle_of_the_largest(tmp_path):
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("1.png", _png(COLOURS[0], (40, 20)))
        bundle.writestr("2.png", _png(COLOURS[1], (20, 40)))
    one, two = fs.archive_pictures(path, ["1.png", "2.png"], 0)
    assert one.size == two.size == (40, 40)
    assert (one.getpixel((20, 5))[3], one.getpixel((20, 20))[3], two.getpixel((5, 20))[3]) == (0, 255, 0)


@pytest.mark.parametrize("name, data, said", [("a.zip", b"no archive", "Архив не читается"), ("a.gif", b"GIF89a....", "не читается как GIF")])
def test_a_broken_file_is_named_plainly(tmp_path, name, data, said):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(ValueError, match=said):
        vg.about(tmp_path / name)


def test_an_archive_without_pictures(tmp_path):
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as bundle:
        bundle.writestr("readme.txt", "words")
    with pytest.raises(ValueError, match="нет картинок"):
        fs.archive_list(tmp_path / "a.zip")


# ---- the programs of the video ------------------------------------------------------------------------------------------------

@pytest.mark.requires_ffmpeg
def test_a_gif_of_chosen_pictures_with_their_own_delays(tmp_path):
    vc.binaries() or pytest.skip("local FFmpeg and ffprobe needed")
    made = _run(vg._gif, _gif(tmp_path / "a.gif"), tmp_path / "out", picks=[(3, 120), (0, 250), (0, 30)], loop=-1)
    assert made["gif"].name == "a.gif"
    seen = _seen(made["gif"])
    assert sum(ms for _c, ms in seen) == 400 and _near(seen[0][0], COLOURS[3]) and _near(seen[1][0], COLOURS[0]) and seen[0][1] == 120
    assert fs.gif_facts(made["gif"])["loop"] is None, "it plays once"
    assert not (tmp_path / "out" / "_work").exists()


@pytest.mark.requires_ffmpeg
def test_a_see_through_animation_stays_so_in_both_formats(tmp_path):
    vc.binaries() or pytest.skip("local FFmpeg and ffprobe needed")
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as bundle:
        for i, left in enumerate((2, 14, 26)):
            image = Image.new("RGBA", (40, 30), (0, 0, 0, 0))
            image.paste((*COLOURS[i], 255), (left, 5, left + 10, 25))
            data = io.BytesIO()
            image.save(data, "PNG")
            bundle.writestr(f"{i}.png", data.getvalue())
    for kind in ("gif", "png"):
        made = _run(vg._gif, path, tmp_path / kind, kind=kind)["gif"]
        assert made.suffix == f".{kind}"
        with Image.open(made) as image:
            assert image.n_frames == 3
            for i, left in enumerate((2, 14, 26)):
                image.seek(i)
                now = image.convert("RGBA")
                assert [now.getpixel((x + 5, 15))[3] for x in (2, 14, 26)] == [255 if x == left else 0 for x in (2, 14, 26)], (kind, i)


@pytest.mark.requires_ffmpeg
def test_a_film_gives_the_pictures_of_a_stretch(tmp_path):
    film = _film(tmp_path / "film.mp4")
    assert {k: v for k, v in vg.about(film).items() if k != "bytes"} == {"kind": "film", "count": 24, "seconds": pytest.approx(2, abs=.1), "width": 160, "height": 90, "codec": "h264", "fps": 12, "sound": True, "uneven": False}
    told = json.loads(_run(vg._frames, film, tmp_path / "all", from_s=.5, to_s=1.5)["report"].read_text(encoding="utf-8"))
    assert told["count"] == 12 and told["frames"][0]["t"] == .5 and sum(f["duration_ms"] for f in told["frames"]) == 1000
    few = json.loads(_run(vg._frames, film, tmp_path / "few", fps=4, height=46)["report"].read_text(encoding="utf-8"))
    assert few["count"] == 8 and Image.open(tmp_path / "few" / "frames" / "0008.png").size == (82, 46)


@pytest.mark.requires_ffmpeg
def test_a_gif_of_a_film_takes_the_same_pictures_that_were_shown(tmp_path):
    film = _film(tmp_path / "film.mp4")
    asked = {"from_s": .5, "to_s": 1.5, "fps": 6}
    _run(vg._frames, film, tmp_path / "frames", **asked)
    made = _run(vg._gif, film, tmp_path / "gif", picks=[(4, 200), (1, 100)], **asked)["gif"]
    with Image.open(made) as image:
        for i, n in enumerate((4, 1)):
            image.seek(i)
            now, shown = image.convert("RGB"), Image.open(tmp_path / "frames" / "frames" / f"{n + 1:04d}.png").convert("RGB")
            far = [abs(a - b) for x in range(10, 160, 20) for y in range(10, 90, 20) for a, b in zip(now.getpixel((x, y)), shown.getpixel((x, y)))]
            assert sum(far) / len(far) < 12, n


@pytest.mark.requires_ffmpeg
def test_a_stretch_is_made_smaller_without_its_sound(tmp_path):
    film = _film(tmp_path / "film.mp4", seconds=3, fps=24)
    made = _run(vc.compress, film, tmp_path / "out", from_s=1, to_s=2.5, height=46, fps=12, sound=False)["mp4"]
    told = vc.facts(made)
    assert made.name == "film-compressed.mp4"
    assert (told["height"], told["fps"], told["sound"], told["seconds"]) == (46, 12, False, pytest.approx(1.5, abs=.1))
    with pytest.raises(ValueError, match="Конец отрезка"):
        _run(vc.compress, film, tmp_path / "wrong", from_s=2, to_s=1)


@pytest.mark.requires_ffmpeg
def test_a_gif_becomes_a_film(tmp_path):
    vc.binaries() or pytest.skip("local FFmpeg and ffprobe needed")
    made = _run(vc.compress, _gif(tmp_path / "a.gif", size=(320, 240)), tmp_path / "out")["mp4"]
    assert vc.facts(made)["codec"] == "h264", "though the film weighs more than so small a GIF"


@pytest.mark.requires_ffmpeg
def test_a_film_that_opens_everywhere_is_made_again_only_to_be_smaller(tmp_path):
    film = _film(tmp_path / "film.mp4", size="320x180")
    with pytest.raises(ValueError, match="уже меньше 5 МБ"):
        _run(vc.compress, film, tmp_path / "small", max_mib=5)
    with pytest.raises(ValueError, match="не меньше оригинала"):
        _run(vc.compress, _run(vc.compress, film, tmp_path / "first", crf=35)["mp4"], tmp_path / "again", crf=18)
    assert _run(vc.compress, film, tmp_path / "quiet", crf=18, sound=False)["mp4"].is_file(), "without its sound it is another film"


@pytest.mark.requires_ffmpeg
def test_a_film_of_an_old_kind_is_made_at_any_weight_and_not_blown_up_to_the_limit(tmp_path):
    film = _film(tmp_path / "film.mp4", seconds=3, size="320x180")
    old = tmp_path / "old.avi"
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-i", str(film), "-c:v", "mpeg4", "-q:v", "31", "-an", str(old)], check=True, timeout=30)
    for name, params in (("quality", {"crf": 18}), ("limit", {"max_mib": 4})):
        made = _run(vc.compress, old, tmp_path / name, **params)["mp4"]
        assert vc.facts(made)["codec"] == "h264"
    assert made.stat().st_size < max(old.stat().st_size, 80_000 * 3 / 8) * 1.3


# ---- the page and the server ----------------------------------------------------------------------------------------------

UI = Path(vg.__file__).parents[1] / "video_gif" / "ui"
KIT = Path(vg.__file__).parents[2] / "web" / "kit"


def _patches(path, disposal):
    """A GIF of small see-through pieces over a ground, each taken away the given way."""
    ground = Image.new("RGBA", (24, 18), (30, 60, 90, 255))
    pictures = [ground]
    for i in range(3):
        one = Image.new("RGBA", (24, 18), (0, 0, 0, 0))
        one.paste((250, 60 * i, 20, 255), (4 * i, 3 * i, 4 * i + 7, 3 * i + 6))
        pictures.append(one)
    pictures[0].save(path, save_all=True, append_images=pictures[1:], duration=[100, 0, 200, 70], loop=0, disposal=disposal, optimize=False)
    return path


@pytest.mark.parametrize("disposal", [0, 1, 2, 3])
def test_the_page_reads_a_gif_as_the_server_does(tmp_path, disposal):
    path = _patches(tmp_path / "a.gif", disposal)
    seen = node(f"""
import {{ readFileSync }} from 'node:fs';
import {{ parseGIF, renderGIF }} from {json.dumps((UI / 'gif.mjs').as_uri())};
const file = JSON.parse(readFileSync(0, 'utf8')), data = readFileSync(file), gif = parseGIF(data.buffer.slice(data.byteOffset, data.byteOffset + data.length));
console.log(JSON.stringify([...renderGIF(gif)].map(f => [f.duration_ms, [...f.rgba]])));""", str(path))
    facts = fs.gif_facts(path)
    assert [fs.shown(ms) for ms, _ in seen] == [100, 100, 200, 70] and facts["count"] == len(seen) == 4
    for (_ms, rgba), picture in zip(seen, fs.gif_pictures(path, range(4), 0)):
        want = picture.convert("RGBA").tobytes()
        assert len(want) == len(rgba)
        assert [rgba[i:i + 4] for i in range(0, len(rgba), 4) if rgba[i + 3] or want[i + 3]] == [list(want[i:i + 4]) for i in range(0, len(want), 4) if want[i + 3]]


def test_an_archive_put_together_by_the_page_opens_here(tmp_path):
    raw = node(f"""
import {{ readFileSync }} from 'node:fs';
import {{ papersOf }} from {json.dumps((UI / 'rules.mjs').as_uri())};
import {{ zipParts }} from {json.dumps((KIT / 'zip.mjs').as_uri())};
const pictures = JSON.parse(readFileSync(0, 'utf8')), {{ rows, manifest, timing }} = papersOf(pictures.map(([ms], i) => ({{ file: `frames/кадр-${{i}}.png`, ms, on: i !== 1 }})), 'Ролик.mp4', null);
const kept = pictures.filter((p, i) => i !== 1).map(([, data], i) => ({{ name: rows[i].file, data: new Uint8Array(Buffer.from(data, 'base64')) }}));
console.log(JSON.stringify(Buffer.concat(zipParts([{{ name: 'manifest.json', data: manifest }}, {{ name: 'timing.csv', data: timing }}, ...kept])).toString('base64')));""",
               [[ms, base64.b64encode(_png(colour)).decode()] for ms, colour in zip((80, 90, 300, 40), COLOURS)])
    path = tmp_path / "кадры.zip"
    path.write_bytes(base64.b64decode(raw))
    with zipfile.ZipFile(path) as bundle:
        assert bundle.testzip() is None
    names, loop = fs.archive_list(path)
    assert names == [("frames/кадр-0.png", 80), ("frames/кадр-2.png", 300), ("frames/кадр-3.png", 40)] and loop is None, "null: once"
    assert [p.getpixel((5, 5))[:3] for p in fs.archive_pictures(path, [n for n, _ in names], 0)] == [COLOURS[0], COLOURS[2], COLOURS[3]]


# ---- pictures at uneven moments ----------------------------------------------------------------------------------------------------

MOMENTS = [0, .1, .2, .3, .5, 1, 1.04, 1.08, 1.12, 1.5, 1.9, 2]


def _uneven(path, *more):
    """A film that stands still for half a second and goes on by leaps, as a recording of a screen does."""
    _film(path.with_name("even.mp4"), 1, 5, "64x48", sound=False)  # refuses when there is no decoder
    chosen = "+".join(f"eq(n,{round(at * 100)})" for at in MOMENTS)
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=64x48:r=100:d=2.4", "-vf", f"select='{chosen}'", "-fps_mode", "vfr",
                    "-c:v", "libx264", "-bf", "0", "-pix_fmt", "yuv420p", "-enc_time_base", "1:1000", *more, str(path)], check=True, timeout=30)
    return path


@pytest.mark.requires_ffmpeg
@pytest.mark.parametrize("name, more", [("a.mp4", []), ("a.mkv", []), ("live.mkv", ["-live", "1"])], ids=["tells its pace", "wrong about its pace", "says nothing of its length"])
def test_every_picture_of_an_uneven_film_is_taken_once_at_its_own_moment(tmp_path, name, more):
    film = _uneven(tmp_path / name, *more)
    told = vg.about(film)
    assert told["uneven"] and told["count"] == 12 and len(told["ms"]) == 12 and told["seconds"] >= 2 and told["fps"] < 8, told
    assert told["ms"][:9] == [100, 100, 100, 200, 500, 40, 40, 40, 380]
    made = _run(vg._frames, film, tmp_path / "all")
    rows = json.loads(made["report"].read_text(encoding="utf-8"))["frames"]
    assert [f["t"] for f in rows] == pytest.approx(MOMENTS, abs=.002)
    assert [f["duration_ms"] for f in rows][:9] == told["ms"][:9]
    assert len({(tmp_path / "all" / f["file"]).read_bytes() for f in rows}) == 12, "no picture is there twice"

    # a stretch that begins while a picture stands: that picture is its first
    part = _run(vg._frames, film, tmp_path / "part", from_s=.7, to_s=1.1)
    rows = json.loads(part["report"].read_text(encoding="utf-8"))["frames"]
    assert [(round(f["t"], 2), f["duration_ms"]) for f in rows] == [(.7, 300), (1, 40), (1.04, 40), (1.08, 20)]
    picked = _run(vg._gif, film, tmp_path / "gif", from_s=.7, to_s=1.1, picks=[[3, 90], [0, 30]])
    assert [ms for _c, ms in _seen(picked["gif"])] == [90, 30]
    with pytest.raises(ValueError, match="в отрезке их 4"):
        _run(vg._gif, film, tmp_path / "none", from_s=.7, to_s=1.1, picks=[[4, 90]])


@pytest.mark.requires_ffmpeg
@pytest.mark.parametrize("kind", ["gif", "png"])
def test_an_animation_of_a_fast_film_goes_as_fast_as_the_film(tmp_path, kind):
    film = _film(tmp_path / "a.mp4", 1, 60, "64x48", sound=False)
    assert vg.about(film)["count"] == 60
    made = _seen(_run(vg._gif, film, tmp_path / "out", kind=kind)["gif"])
    assert min(ms for _c, ms in made) >= 20 and sum(ms for _c, ms in made) == pytest.approx(1000, abs=30)


@pytest.mark.requires_ffmpeg
def test_a_gif_too_long_to_be_opened_picture_by_picture_goes_the_way_of_a_film(tmp_path, monkeypatch):
    _film(tmp_path / "even.mp4", 1, 5, "64x48", sound=False)
    monkeypatch.setattr(fs, "MAX_FRAMES", 3)
    long = _gif(tmp_path / "long.gif", (100, 200, 100, 400))
    told = vg.about(long)
    assert (told["kind"], told["count"], told["seconds"]) == ("film", 4, pytest.approx(.8, abs=.02))
    with pytest.raises(ValueError, match="короче или кадры реже"):
        _run(vg._frames, long, tmp_path / "all")
    assert len(json.loads(_run(vg._frames, long, tmp_path / "part", to_s=.3)["report"].read_text(encoding="utf-8"))["frames"]) == 2
    assert vc.facts(_run(vc.compress, long, tmp_path / "mp4")["mp4"])["seconds"] == pytest.approx(.8, abs=.12)


@pytest.mark.requires_ffmpeg
def test_a_moving_png_made_here_becomes_a_film(tmp_path):
    film = _film(tmp_path / "a.mp4", 1, 10, "64x48", sound=False)
    made = _run(vg._gif, film, tmp_path / "png", kind="png")["gif"]
    assert vg.about(made)["count"] == 10
    assert vc.facts(_run(vc.compress, made, tmp_path / "mp4")["mp4"])["seconds"] == pytest.approx(1, abs=.12)


@pytest.mark.requires_ffmpeg
def test_a_damaged_film_is_named_plainly(tmp_path):
    _film(tmp_path / "even.mp4", 1, 5, "64x48", sound=False)
    (tmp_path / "a.mp4").write_bytes(b"not a film at all" * 40)
    with pytest.raises(ValueError, match="повреждён или другого вида"):
        vg.about(tmp_path / "a.mp4")
