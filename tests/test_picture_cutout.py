"""The two buttons over a picture in the viewer. «Убрать фон»: with a model and without it, no rim is left. «Увеличить»: a large picture goes in parts."""
from __future__ import annotations

import io

import pytest
from PIL import Image, ImageDraw
from test_comfy_workflow import FakeComfy, _enlarged, _project, state  # noqa: F401  (state is a fixture)

from buildbible.extensions.workbench import picture_cutout
from buildbible.onboarding import jobs, services

np = pytest.importorskip("numpy")
GROUND, THING = (236, 232, 226), (180, 40, 50)


@pytest.fixture(autouse=True)
def _tool(state):  # noqa: F811
    picture_cutout.configure(state)


def _drawn(size=(400, 300)):
    """A ring with a handle on an even background, smooth at the edge, and its true mask."""
    w, h = size
    big = Image.new("L", (w * 4, h * 4), 0)
    pen = ImageDraw.Draw(big)
    pen.ellipse((w * 1, h * .6, w * 2.8, h * 3), fill=255)
    pen.ellipse((w * 1.6, h * 1.4, w * 2.2, h * 2.2), fill=0)
    pen.rectangle((w * 2.7, h * 1.6, w * 3.4, h * 1.9), fill=255)
    mask = big.resize(size, Image.Resampling.BOX)
    picture = Image.new("RGB", size, GROUND)
    picture.paste(THING, mask=mask)
    return picture, mask


def _given(companion, tmp_path, name, picture, ending="png", **more):
    file = tmp_path / f"{name}.{ending}"
    picture.save(file, **more)
    return f"{name}@{jobs.add_asset_file(companion, 'owner', name, file.name, file)['sha']}"


def _out(companion, job, output="picture"):
    assert job["status"] == "preview", job.get("error")
    return companion / "jobs" / job["id"] / job["outputs"][output]["file"]


def _on(path, colour):
    with Image.open(path) as opened:
        picture = opened.convert("RGBA")
    return np.asarray(Image.alpha_composite(Image.new("RGBA", picture.size, colour), picture).convert("RGB"), np.int16)


def _should(mask, colour):
    share = np.asarray(mask, np.float32)[..., None] / 255
    return np.array(THING) * share + np.array(colour) * (1 - share)


def test_a_large_picture_goes_in_parts_without_a_border(state, tmp_path):  # noqa: F811
    companion, _ = _project(tmp_path)
    noise = Image.fromarray(np.random.default_rng(3).integers(0, 255, (1700, 2900, 3), np.uint8))
    inputs = {"image": _given(companion, tmp_path, "photo", noise)}
    comfy, done = _enlarged(state, companion, inputs, {})   # as many times as fit: four would be wider than 8192
    assert np.array_equal(np.asarray(Image.open(_out(companion, done)))[::2, ::2], np.asarray(noise))
    assert len(comfy.uploads) == len(comfy.graphs) == 2 and comfy.sent.size == (1450 + 48, 1700) and comfy.calls.count(("POST", "/free")) == 1
    _, done = _enlarged(state, companion, inputs, {"times": "4"})
    assert done["status"] == "failed" and "до 2048 пикселей" in done["error"]
    assert not [f for job in (companion / "jobs").iterdir() for f in job.rglob(".*.png")]


def test_the_viewer_is_told_of_both_buttons(state, tmp_path):  # noqa: F811
    companion, _ = _project(tmp_path)
    offered = {o["id"]: o for o in jobs.describe_operations(None, companion=companion, state_dir=state) if o.get("button")}
    assert {i: (o["button"], o["inputs"]) for i, o in offered.items()} == {"picture-cutout": ("Убрать фон", ["image"]), "picture-upscale": ("Увеличить", ["image"])}


def _mask_of_red(fake):
    body = fake.uploads[-1]
    sent = Image.open(io.BytesIO(body[body.index(b"\x89PNG"):])).convert("RGB")
    fake.sent = sent
    far = np.abs(np.asarray(sent, np.float32) - GROUND).sum(axis=2) / np.abs(np.subtract(THING, GROUND)).sum()
    out = io.BytesIO()
    Image.fromarray((far.clip(0, 1) * 255).astype(np.uint8)).convert("RGB").save(out, "PNG")
    return out.getvalue()


def _cut(state, companion, inputs, params, result=_mask_of_red):  # noqa: F811
    comfy = FakeComfy(result=("bb-cutout_00001_.png", result), idle=True)
    try:
        services.set_runtime(state, "comfy-cutout", {"comfy_url": comfy.url})
        return comfy, jobs.start_job(companion, "owner", "picture-cutout", inputs, params, state_dir=state)
    finally:
        comfy.close()


@pytest.mark.parametrize("size", [(400, 300), (3000, 2250)])
def test_a_background_is_cut_out_and_leaves_no_rim(state, tmp_path, size):  # noqa: F811
    companion, _ = _project(tmp_path)
    picture, mask = _drawn(size)
    comfy, done = _cut(state, companion, {"image": _given(companion, tmp_path, "cup", picture)}, {"engine": "comfy-cutout"})
    made = _out(companion, done)
    assert max(comfy.sent.size) <= 2048 and comfy.graphs[0]["2"]["inputs"]["bg_removal_name"] == "Cut\\birefnet.safetensors"
    assert Image.open(made).size == size == Image.open(_out(companion, done, "mask")).size
    for colour in ((255, 255, 255), (0, 150, 60)):
        wrong = np.abs(_on(made, colour) - _should(mask, colour)).max(axis=2)
        assert wrong.mean() < 1 and np.percentile(wrong, 99.5) < 40, colour


def test_an_even_background_goes_without_a_network_and_holes_go_when_asked(state, tmp_path):  # noqa: F811
    companion, _ = _project(tmp_path)
    picture, mask = _drawn()
    image = _given(companion, tmp_path, "cup", picture)
    for holes in (False, True):
        done = jobs.start_job(companion, "owner", "picture-cutout", {"image": image}, {"engine": "even-background", "holes": holes}, state_dir=state)
        made = _out(companion, done)
        with Image.open(made) as opened:
            assert opened.getpixel((2, 2))[3] == 0 and opened.getpixel((110, 135))[3] == 255 and opened.getpixel((190, 135))[3] == (0 if holes else 255)
    assert np.abs(_on(made, (0, 150, 60)) - _should(mask, (0, 150, 60))).max(axis=2).mean() < .6
    empty = _given(companion, tmp_path, "empty", Image.new("RGB", (50, 50), GROUND))
    failed = jobs.start_job(companion, "owner", "picture-cutout", {"image": empty}, {"engine": "even-background"}, state_dir=state)
    assert failed["status"] == "failed" and "не нашёлся" in failed["error"]


def test_colours_of_another_profile_and_a_turned_photo_stay_right(state, tmp_path):  # noqa: F811
    from PIL import ImageCms

    companion, _ = _project(tmp_path)
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    picture, _mask = _drawn()
    turned = Image.Exif()
    turned[0x0112] = 6  # lies on its side: shown turned by a quarter
    image = _given(companion, tmp_path, "phone", picture, "jpg", quality=95, icc_profile=profile, exif=turned)
    done = jobs.start_job(companion, "owner", "picture-cutout", {"image": image}, {"engine": "even-background"}, state_dir=state)
    with Image.open(_out(companion, done)) as made:
        assert made.size == (300, 400) and made.info["icc_profile"] == profile


def test_what_is_see_through_around_has_no_background(state, tmp_path):  # noqa: F811
    companion, _ = _project(tmp_path)
    picture, mask = _drawn()
    sticker = Image.new("RGB", picture.size, "white")
    sticker.putalpha(mask)
    image = _given(companion, tmp_path, "sticker", sticker)
    failed = jobs.start_job(companion, "owner", "picture-cutout", {"image": image}, {"engine": "even-background"}, state_dir=state)
    assert failed["status"] == "failed" and "уже прозрачная" in failed["error"]


def test_sixteen_bits_and_colours_of_print_are_read_right(tmp_path):
    from PIL import ImageCms

    from buildbible.extensions.picture_cutout import files

    ramp = np.linspace(0, 65535, 256).astype(np.uint16)
    Image.fromarray(np.tile(ramp, (8, 1))).save(tmp_path / "deep.png")
    colours, alpha, _icc = files.read(tmp_path / "deep.png")
    assert alpha is None and np.abs(np.asarray(colours)[0, :, 1].astype(int) - np.arange(256)).max() <= 1
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    foreign = srgb[:16] + b"CMYK" + srgb[20:]
    Image.new("CMYK", (20, 10), (0, 255, 255, 0)).save(tmp_path / "print.jpg", icc_profile=foreign)
    colours, _alpha, icc = files.read(tmp_path / "print.jpg")
    assert colours.mode == "RGB" and icc is None and colours.getpixel((5, 5))[0] > 200 > 60 > colours.getpixel((5, 5))[2]


def test_a_picture_counted_by_rows_is_the_picture_counted_at_once(monkeypatch):
    from buildbible.extensions.picture_cutout import edges, even

    picture, mask = _drawn((640, 480))
    colours, coarse = np.asarray(picture), np.asarray(mask.resize((160, 120)), np.float32) / 255
    made = []
    for rows in (64, 4096):
        monkeypatch.setattr(edges, "BAND", rows)
        brought = edges.brought(edges.resized(coarse, (640, 480)), colours, 4)
        found, _uneven = even.mask_of(colours, 12, False)
        made.append((brought, found, edges.cut(colours, found).astype(np.float32) / 255))
    for a, b in zip(*made):
        assert np.abs(a - b).max() < .006
