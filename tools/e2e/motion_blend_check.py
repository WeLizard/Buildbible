"""Exercise «Смешать движения» on the usual mannequin and walk in a temporary Studio.

    python -B tools/e2e/motion_blend_check.py [--shots DIR]
"""
from __future__ import annotations

import argparse
import hashlib

import numpy as np
from playwright.sync_api import expect
from scipy.spatial.transform import Rotation

from bench_stage import run
from buildbible.extensions.motion_studio import two_view
from test_motion_carry import FPS, N, REST
from test_motion_piece import apart

DONOR = "blend-donor.glb"
LAYER = "Смешивание движений"
BASE_FRAMES = (6, 15, 28)
DONOR_FRAMES = (5, 29, 44)


def donor_fixture(temp):
    """The same skeleton as the walk, with a right-arm gesture on a different beat."""
    poses = {name: np.repeat(np.eye(3)[None], N, axis=0) for name in REST}
    angle = np.interp(np.arange(N), [0, *DONOR_FRAMES, N - 1], [0, 0, 57, 0, 0])
    raised = Rotation.from_euler("z", angle[:, None], degrees=True).as_matrix()
    for bone in ("RightArm", "RightForeArm", "RightHand"):
        poses[bone] = raised
    two_view.write_glb(temp / "game" / "characters" / DONOR,
                       REST, poses, np.repeat(REST["Hips"][None], N, axis=0), FPS, "right-arm")


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(bench):
    page = bench.page
    page.set_default_timeout(10_000)
    bench.open_clip()
    project = page.locator(".bn-left").get_by_role("button", name="Проект", exact=True)
    project.click()
    expect(project).to_have_attribute("aria-pressed", "true")
    model_dir = bench.temp / "game" / "characters"
    inputs = [model_dir / name for name in (bench.args.character.name, bench.args.motion.name, DONOR)]
    hashes = [hash_file(path) for path in inputs]
    before = bench.download("before.glb")

    launch = page.locator(".bn-left").get_by_role("button", name="Смешать движения", exact=True)
    dialog = page.get_by_role("dialog", name="Смешать движения", exact=True)
    layer = page.locator(".bn-layer").filter(has_text=LAYER)

    def start():
        launch.click()
        expect(dialog).to_be_visible()
        expect(dialog.get_by_label("Доля второго клипа")).to_have_value("60")
        expect(dialog.get_by_role("button", name="Применить слоем")).to_be_disabled()
        expect(dialog.locator(".mix-note[role=status]")).to_contain_text("Загрузи второе движение")

    def preview():
        dialog.get_by_label("Поиск движения").fill(DONOR)
        dialog.get_by_label("Файл движения").select_option(label=f"characters/{DONOR}")
        dialog.get_by_role("button", name="Загрузить клип").click()
        expect(dialog.get_by_label("Движение файла")).to_have_value("0")
        expect(dialog.get_by_label("Второй клип · Пик")).to_be_enabled()
        for row, frames in (("Основа", BASE_FRAMES), ("Второй клип", DONOR_FRAMES)):
            for label, frame in zip(("Начало", "Пик", "Конец"), frames):
                dialog.get_by_label(f"{row} · {label}", exact=True).fill(str(frame))
        dialog.get_by_role("checkbox", name="Правая рука", exact=True).check()
        dialog.get_by_role("button", name="Предпросмотр", exact=True).click()
        expect(dialog.locator(".mix-note[role=status]")).to_contain_text("на пике")
        joint = dialog.get_by_label("Сустав для доводки")
        expect(joint).to_be_enabled()
        joint.select_option("legR:end", timeout=2500)
        expect(joint).to_have_value("legR:end")
        joint.select_option("")
        expect(dialog.get_by_role("button", name="Применить слоем")).to_be_enabled()
        canvases = dialog.locator(".mix-views canvas")
        expect(canvases).to_have_count(3)
        assert canvases.evaluate_all("""canvases => canvases.every(c => c.getContext('2d')
            .getImageData(0, 0, c.width, c.height).data.some((a, i) => i % 4 === 3 && a > 0))""")
        time = dialog.get_by_label("Кадр смешивания")
        count = dialog.locator(".mix-views figure").nth(1).locator("figcaption")
        expect(count).to_contain_text(f"{BASE_FRAMES[1]} ↔ {DONOR_FRAMES[1]}")
        time.press("Home")
        expect(count).to_contain_text(f"{BASE_FRAMES[0]} ↔ {DONOR_FRAMES[0]}")
        time.press("End")
        expect(count).to_contain_text(f"{BASE_FRAMES[2]} ↔ {DONOR_FRAMES[2]}")
        dialog.get_by_role("button", name="К пику").click()
        expect(count).to_contain_text(f"{BASE_FRAMES[1]} ↔ {DONOR_FRAMES[1]}")

    start()
    preview()
    bench.shot("1-preview")
    dialog.get_by_role("button", name="Закрыть", exact=True).click()
    expect(dialog).to_have_count(0)
    expect(layer).to_have_count(0)
    assert float(apart(before, bench.download("cancelled.glb")).max()) < 2e-6

    start()
    preview()
    dialog.get_by_role("button", name="Применить слоем").click()
    expect(dialog).to_have_count(0)
    page.locator("summary", has_text="Слои правок").click()
    expect(layer).to_be_visible()
    expect(layer.get_by_role("button", name="Вкл", exact=True)).to_have_attribute("aria-pressed", "true")
    bench.shot("2-layer")
    mixed = bench.download("mixed.glb")

    first, peak, last = BASE_FRAMES
    off = apart(before, mixed)
    assert off[peak] > 1e-3 and max(off[:first + 1].max(), off[last:].max()) < 2e-6, off
    affected = {key for key, values in before.items() if not np.allclose(values, mixed[key], atol=1e-5, rtol=0)}
    assert affected and all(kind == "rotation" and any(n in bone for n in ("RightArm", "RightForeArm", "RightHand", "RightShoulder"))
                            for bone, kind in affected), sorted(affected)

    transport = page.locator(".bn-transport")
    transport.get_by_role("button", name="Отменить", exact=True).click()
    expect(layer).to_have_count(0)
    assert float(apart(before, bench.download("undo.glb")).max()) < 2e-6
    transport.get_by_role("button", name="Вернуть", exact=True).click()
    expect(layer).to_be_visible()
    layer.get_by_role("button", name="Вкл", exact=True).click()
    expect(layer.get_by_role("button", name="Выкл", exact=True)).to_have_attribute("aria-pressed", "false")
    assert float(apart(before, bench.download("disabled.glb")).max()) < 2e-6
    assert [hash_file(path) for path in inputs] == hashes
    print(f"Пик основы {peak}, пик донора {DONOR_FRAMES[1]}, изменённых каналов {len(affected)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shots", help="a folder for the screenshots")
    args = parser.parse_args()
    args.character = args.motion = None
    args.real = False
    run(args, "bb-blend-", check, prepare=donor_fixture)
    print("Смешивание движений: предпросмотр, отдельная рука, выключение слоя, отмена и сохранность исходников проверены")


if __name__ == "__main__":
    main()
