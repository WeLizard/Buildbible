"""Three views in one picture → front, side, back (V-116, ported with its tests from the game project's studio
on 2026-12-19), and the operation «Три вида → фас, профиль, спина» of the workbench «Модель по картинке»."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageDraw
from pydantic import BaseModel, ValidationError

from buildbible.extensions.media_workbench import split_views
from buildbible.extensions.workbench import image3d


def turnaround(alpha=True, size=(900, 400)):
    image = Image.new("RGBA", size, (0, 0, 0, 0) if alpha else (236, 236, 236, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((50, 50, 250, 380), fill=(200, 0, 0, 255))   # фас: широкий, руки в стороны
    draw.rectangle((380, 40, 470, 380), fill=(0, 200, 0, 255))  # профиль: узкий, чуть выше
    draw.rectangle((620, 50, 820, 370), fill=(0, 0, 200, 255))  # спина
    return image


class SplitViewsTests(unittest.TestCase):
    def test_detects_gaps(self):
        found = split_views.detect(turnaround())
        self.assertTrue(found["auto"] and found["alpha"])
        self.assertTrue(250 < found["cuts"][0] < 380 and 470 < found["cuts"][1] < 620)

    def test_thirds_when_no_gap(self):
        image = Image.new("RGBA", (300, 100), (10, 10, 10, 255))
        self.assertEqual({"cuts": [100, 200], "auto": False}, {k: split_views.detect(image)[k] for k in ("cuts", "auto")})

    def test_shared_canvas_scale_and_floor(self):
        views, report = split_views.split(turnaround(), split_views.detect(turnaround())["cuts"])
        sizes = {v.size for v in views.values()}
        self.assertEqual(1, len(sizes))
        w, h = sizes.pop()
        self.assertAlmostEqual(3 / 4, w / h, delta=0.02)
        # Масштаб не меняется: ширина фигуры фаса как в исходнике (201 px), профиль узкий (91 px).
        boxes = {name: view.getchannel("A").getbbox() for name, view in views.items()}
        self.assertEqual(201, boxes["front"][2] - boxes["front"][0])
        self.assertEqual(91, boxes["side"][2] - boxes["side"][0])
        # Одна линия стоп для фаса и профиля, спина в исходнике короче на 10 px — и здесь.
        self.assertEqual(boxes["front"][3], boxes["side"][3])
        self.assertEqual(boxes["front"][3] - 10, boxes["back"][3])
        self.assertTrue(report["alpha"])

    def test_neighbours_do_not_leak(self):
        views, _ = split_views.split(turnaround(), [300, 520])
        colours = {c for _, c in views["side"].getcolors(1 << 20) if c[3]}
        self.assertEqual({(0, 200, 0, 255)}, colours)

    def test_bad_cuts(self):
        for cuts in ([500, 300], [0, 400], [300], [300, 950], [260, 300]):
            with self.assertRaises(ValueError, msg=cuts):
                split_views.split(turnaround(), cuts)

    def column_regions(self, image):
        cuts = split_views.detect(image)["cuts"]
        w, h = image.size
        rect = lambda l, r: [[l, 0], [r, 0], [r, h], [l, h]]
        return {"front": rect(0, cuts[0]), "side": rect(cuts[0], cuts[1]), "back": rect(cuts[1], w)}, cuts

    def test_regions_equal_cuts_pixel_identical(self):
        for alpha in (True, False):
            image = turnaround(alpha)
            regions, cuts = self.column_regions(image)
            by_cuts, _ = split_views.split(image, cuts)
            by_regions, _ = split_views.split(image, regions=regions)
            for name in ("front", "side"):  # низ у них общий — совпадают до пикселя
                self.assertEqual(by_cuts[name].size, by_regions[name].size)
                self.assertIsNone(ImageChops.difference(by_cuts[name], by_regions[name]).getbbox(), (alpha, name))
            # Спина в исходнике на 10 px выше: в режиме областей её низ опускается на общую линию стоп.
            if alpha:
                feet = {n: v.getchannel("A").getbbox()[3] for n, v in by_regions.items()}
                self.assertEqual(1, len(set(feet.values())), feet)

    def test_regions_stacked_layout_share_floor(self):
        """Вид сзади под фасом и профилем (как у машины): один масштаб, одна линия стоп."""
        for alpha in (True, False):
            image = Image.new("RGBA", (900, 800), (0, 0, 0, 0) if alpha else (236, 236, 236, 255))
            draw = ImageDraw.Draw(image)
            draw.rectangle((40, 60, 240, 300), fill=(200, 0, 0, 255))
            draw.rectangle((320, 40, 860, 300), fill=(0, 200, 0, 255))
            draw.rectangle((300, 450, 500, 700), fill=(0, 0, 200, 255))
            rect = lambda l, t, r, b: [[l, t], [r, t], [r, b], [l, b]]
            views, _ = split_views.split(image, regions={"front": rect(20, 20, 280, 340), "side": rect(300, 20, 880, 340),
                                                              "back": rect(280, 420, 520, 740)})
            colour = {"front": (200, 0, 0, 255), "side": (0, 200, 0, 255), "back": (0, 0, 200, 255)}
            boxes = {}
            for name, view in views.items():
                diff = ImageChops.difference(view.convert("RGB"), Image.new("RGB", view.size, colour[name][:3]))
                fg = diff.convert("L").point(lambda d: 255 if d == 0 else 0)
                boxes[name] = fg.getbbox()
            self.assertEqual(1, len({b[3] for b in boxes.values()}), (alpha, boxes))
            self.assertEqual(251, boxes["back"][3] - boxes["back"][1])  # масштаб не меняется

    def overlapping(self, alpha=True):
        """Профиль заходит по X на фас и спину, но отделён по диагонали/по вертикали."""
        image = Image.new("RGBA", (600, 400), (0, 0, 0, 0) if alpha else (236, 236, 236, 255))
        draw = ImageDraw.Draw(image)
        draw.rectangle((20, 40, 220, 200), fill=(200, 0, 0, 255))     # фас, верхний левый
        draw.rectangle((150, 260, 330, 380), fill=(0, 200, 0, 255))   # профиль: X пересекается с фасом
        draw.rectangle((300, 40, 560, 200), fill=(0, 0, 200, 255))    # спина: X пересекается с профилем
        polys = {"front": [[10, 30], [240, 30], [240, 215], [10, 215]],
                 "side": [[140, 240], [340, 240], [340, 390], [140, 390]],
                 "back": [[290, 30], [580, 30], [580, 210], [290, 210]]}
        return image, polys

    def test_overlapping_figures_do_not_leak_with_regions(self):
        want = {"front": (200, 0, 0), "side": (0, 200, 0), "back": (0, 0, 200)}
        for alpha in (True, False):
            image, polys = self.overlapping(alpha)
            views, _ = split_views.split(image, regions=polys)
            for name, rgb in want.items():
                colours = {c[:3] for _, c in views[name].getcolors(1 << 20) if c[3]}
                others = {v for k, v in want.items() if k != name}
                self.assertIn(rgb, colours, (alpha, name))
                self.assertFalse(colours & others, (alpha, name))
        # треугольное лассо: срезает угол чужой фигуры, но не пускает её внутрь
        image, polys = self.overlapping(False)
        polys["side"] = [[140, 240], [340, 240], [340, 390]]
        views, _ = split_views.split(image, regions=polys)
        self.assertEqual({(0, 200, 0), (236, 236, 236)}, {c[:3] for _, c in views["side"].getcolors(1 << 20)})

    def test_bad_regions(self):
        image, good = self.overlapping()
        bad = [
            {k: v for k, v in good.items() if k != "back"},
            {**good, "front": [[0, 0], [10, 10]]},
            {**good, "front": [[0, 0], [10, 10], [True, 5]]},
            {**good, "front": [[0, 0], [10, "10"], [5, 5]]},
            {**good, "front": [[0, 0], [10, 10], [5]]},
            {**good, "extra": good["front"]},
            {**good, "front": [[0, 0]] * 4001},
            {**good, "front": [[500, 250], [510, 250], [510, 260]]},  # область без фигуры
        ]
        for regions in bad:
            with self.assertRaises(ValueError, msg=regions):
                split_views.split(image, regions=regions)
        with self.assertRaises(ValueError):
            split_views.split(image, [100, 200], regions=good)
        with self.assertRaises(ValueError):
            split_views.split(image)
        with self.assertRaisesRegex(ValueError, "Профиль"):
            split_views.split(image, regions={**good, "side": [[500, 250], [510, 250], [510, 260]]})


def test_the_operation_writes_three_views_and_a_report(tmp_path):
    source = tmp_path / "turnaround.png"
    turnaround().save(source)
    out = tmp_path / "out"
    out.mkdir()
    produced = image3d._split({"image": source}, image3d.SplitParams(), out)
    assert set(produced) == {"front", "side", "back", "report"}
    sizes = {Image.open(produced[name]).size for name in ("front", "side", "back")}
    assert len(sizes) == 1
    report = json.loads(produced["report"].read_text(encoding="utf-8"))
    assert report["auto"] is True and report["alpha"] is True and 250 < report["cuts"][0] < 380


def test_a_photo_lying_on_its_side_is_cut_as_it_is_seen(tmp_path):
    """A phone writes the picture as the sensor held it and the turn beside it: a browser shows it turned, so the lines are of that picture."""
    seen = turnaround(alpha=False).convert("RGB")
    exif = Image.Exif()
    exif[0x0112] = 6  # to be turned a quarter clockwise
    source = tmp_path / "photo.jpg"
    seen.transpose(Image.Transpose.ROTATE_90).save(source, exif=exif, quality=95)
    out = tmp_path / "out"
    out.mkdir()
    image3d._split({"image": source}, image3d.SplitParams(cuts=f"{seen.width // 3},{seen.width * 2 // 3}"), out)
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert [report["width"], report["height"]] == list(seen.size)


def test_the_operation_takes_given_cuts_or_regions_but_not_both(tmp_path):
    source = tmp_path / "turnaround.png"
    turnaround(alpha=False).save(source)
    out = tmp_path / "out"
    out.mkdir()
    produced = image3d._split({"image": source}, image3d.SplitParams(cuts="300,520"), out)
    report = json.loads(produced["report"].read_text(encoding="utf-8"))
    assert report["cuts"] == [300, 520] and report["auto"] is False and report["alpha"] is False
    rect = lambda l, r: [[l, 0], [r, 0], [r, 400], [l, 400]]
    regions = json.dumps({"front": rect(0, 300), "side": rect(300, 520), "back": rect(520, 900)})
    produced = image3d._split({"image": source}, image3d.SplitParams(regions=regions), out)
    assert json.loads(produced["report"].read_text(encoding="utf-8"))["cuts"] is None
    with pytest.raises(ValueError, match="не оба"):
        image3d._split({"image": source}, image3d.SplitParams(cuts="300,520", regions=regions), out)
    with pytest.raises(ValueError, match="JSON"):
        image3d._split({"image": source}, image3d.SplitParams(regions="{front"), out)
    with pytest.raises(ValidationError):
        image3d.SplitParams(cuts="300")


def test_the_workbench_offers_the_operation():
    from buildbible.onboarding import jobs

    image3d.configure(None)
    assert jobs.OPERATIONS[image3d.SPLIT].derives is True
    assert image3d.SPLIT in jobs.TOOLS[image3d.TOOL].operations


class _NoParams(BaseModel):
    pass


def _draw(inputs, params, out):
    target = out / "turnaround.png"
    turnaround().save(target)
    return {"picture": target}


def test_the_operation_runs_as_a_job_of_a_project(tmp_path, monkeypatch):
    from buildbible.onboarding import jobs
    from buildbible.onboarding.adopt import adopt_project

    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(tmp_path / "state"))
    product = tmp_path / "product"
    product.mkdir()
    (product / "TASKS.md").write_text("- [ ] **T1 Три вида.**\n", encoding="utf-8")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "bb.db")
    had = image3d.SPLIT in jobs.OPERATIONS
    image3d.configure(None)
    jobs.register(jobs.Operation("tp-turnaround", "Нарисовать три вида", [], _NoParams, _draw, ["picture"], derives=True))
    try:
        drawn = jobs.start_job(companion, "owner", "tp-turnaround", {}, {})
        made = drawn["outputs"]["picture"]
        ref = f"job:{drawn['id']}/picture@{made['sha']}"
        cut = jobs.start_job(companion, "owner", image3d.SPLIT, {"image": ref}, {"cuts": "300,520"})
        assert cut["status"] == "preview", cut
        assert set(cut["outputs"]) == {"front", "side", "back", "report"}
    finally:
        jobs.OPERATIONS.pop("tp-turnaround", None)
        if not had:
            jobs.OPERATIONS.pop(image3d.SPLIT, None)
