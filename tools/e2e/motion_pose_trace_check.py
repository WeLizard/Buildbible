"""Check Unity pose recordings in the Motion Studio browser workspace."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import expect

from bench_stage import run


RECORDING = "pose_game_fixture.json"
LOCAL_MARKER = "local-trace-never-upload"
BONE = "LeftFoot"
OLD_DESCRIPTION = "Без мировых координат"


def recording(measured=True, actor=LOCAL_MARKER):
    def pose(x, y, angle=0):
        half = math.radians(angle / 2)
        return [x, y, 0, 0, math.sin(half), 0, math.cos(half)]

    def skeleton(x, angle=0):
        return {"Hips": pose(0, 1), BONE: pose(x, .12, angle), "RightFoot": pose(-.15, .12)}

    rest = skeleton(.1)
    frames = {"0": rest, "1": skeleton(.4, 90), "2": skeleton(.2, 45)}
    trace = {"unity": True, "up": [0, 1, 0], "fps": 24, "rest": rest, "frames": frames}
    if measured:
        trace.update(
            schema="unity-poses/2",
            actor=actor,
            parents={BONE: "Hips", "RightFoot": "Hips"},
            samples={
                str(i): {
                    "time": i / 24,
                    "root": pose(i * .15, 0),
                    "before": rest,
                    "beforeRoot": pose(i * .15, 0),
                    "clips": [{"name": "FixtureContact", "weight": 1}],
                    "supports": {"MovingSupport": pose(i * .15, 0)},
                    **({"blendshapes": {"Blink.L": i * 12.5, "Jaw": 6}} if i != 1 else {}),
                }
                for i in range(len(frames))
            },
        )
    return trace


def fixture_bytes(measured=True, actor=LOCAL_MARKER):
    return json.dumps(recording(measured, actor), allow_nan=False).encode("utf-8")


def prepare(temp):
    folder = temp / "game" / "docs" / "media" / "poses"
    folder.mkdir(parents=True)
    trace = recording(actor="project-trace-fixture")
    del trace["frames"]["2"]
    del trace["samples"]["2"]
    (folder / RECORDING).write_text(json.dumps(trace, allow_nan=False), encoding="utf-8")


def check(bench):
    page = bench.page
    page.goto(f"{bench.base}/api/workbench/ui/motion-studio/index.html?project={bench.pid}")
    page.get_by_role("navigation", name="Рабочее пространство").get_by_role("button", name="В игре").click()
    panel = page.locator(".bn-trace")
    if not panel.is_visible():
        bench.side("Набор")
    expect(panel.get_by_text("Позы из Unity", exact=True)).to_be_visible(timeout=30_000)
    upload = panel.locator("input[type=file][aria-label='Файл поз Unity']")
    bone = panel.get_by_role("combobox", name="Кость записи")
    frame = panel.locator("input[type=range][aria-label='Кадр записи']")
    side = panel.get_by_role("button", name="Сбоку", exact=True)
    values = panel.locator(".bn-trace-values")
    plot = panel.get_by_label("Скелет и график положения кости")

    def upload_bytes(name, data):
        upload.set_input_files({"name": name, "mimeType": "application/json", "buffer": data})

    def pick_frame(index):
        if index == 0:
            frame.press("Home")
        else:
            frame.press("Home")
            for _ in range(index):
                frame.press("ArrowRight")
        expect(frame).to_have_value(str(index))

    def download(button, name):
        with page.expect_download() as downloaded:
            button.click()
        path = bench.temp / name
        downloaded.value.save_as(path)
        return json.loads(path.read_text(encoding="utf-8"))

    def contact(start, end):
        box = panel.locator("details", has=page.locator("summary", has_text="Контакты и опоры"))
        if box.get_attribute("open") is None:
            box.locator("summary").click()
        pick_frame(start)
        box.get_by_role("button", name="Начало здесь").click()
        pick_frame(end)
        box.get_by_role("button", name="Конец здесь").click()
        return box

    forbidden = []

    def sent(request):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            body = request.post_data_buffer or b""
            if LOCAL_MARKER.encode() in body or LOCAL_MARKER in request.url:
                forbidden.append((request.method, request.url))

    page.on("request", sent)
    bench.context.set_offline(True)
    try:
        upload_bytes("pose_legacy.json", fixture_bytes(False))
        expect(panel).to_contain_text(OLD_DESCRIPTION)
        expect(bone).to_be_visible()
        expect(frame).to_have_attribute("max", "2")
        pick_frame(1)

        upload_bytes(f"{LOCAL_MARKER}.json", fixture_bytes())
        expect(panel).to_contain_text(LOCAL_MARKER)
        expect(panel).to_contain_text("После Animator")
        expect(panel).to_contain_text("В игре")
        expect(panel).not_to_contain_text(OLD_DESCRIPTION)
        bone.select_option(label=BONE)
        pick_frame(0)
        first = values.inner_text()
        panel.get_by_role("button", name="+1", exact=True).click()
        expect(frame).to_have_value("1")
        expect(values.get_by_text("300 мм", exact=True)).to_be_visible()
        expect(values.get_by_text("450 мм", exact=True)).to_be_visible()
        expect(values.get_by_text("90,0°", exact=True)).to_be_visible()
        assert values.inner_text() != first, "Вывод остался прежним после перехода к следующему кадру"
        bone.select_option(label="RightFoot")
        expect(values.get_by_text("300 мм", exact=True)).to_have_count(0)
        bone.select_option(label=BONE)
        projection = plot.evaluate("canvas => canvas.toDataURL()")
        bench.shot("01-trace-front")

        side.click()
        expect(side).to_have_attribute("aria-pressed", "true")
        assert plot.evaluate("canvas => canvas.toDataURL()") != projection, "Ракурс не изменил рисунок"
        expect(frame).to_have_value("1")
        expect(bone).to_have_value(BONE)
        bench.shot("02-trace-side")
        panel.get_by_role("button", name="−1", exact=True).click()
        expect(frame).to_have_value("0")

        bone.select_option(label=BONE)
        support = panel.get_by_role("combobox", name="Опора контакта")
        contacts = contact(0, 2)
        support.select_option(label="MovingSupport")
        expect(contacts.get_by_role("button", name="Всего 300.0 мм · 1")).to_be_visible()
        contacts.get_by_role("button", name="Сохранить контакт").click()
        exported = download(contacts.get_by_role("button", name="Скачать контакты для Unity"), "contact-check.json")
        assert exported["schema"] == "unity-contacts/1" and exported["units"] == "metres"
        saved, = exported["contacts"]
        assert (saved["bone"], saved["support"], saved["from"], saved["to"]) == (BONE, "MovingSupport", 0, 2)
        assert math.isclose(saved["frames"][-1]["target"][0], .4)
        assert math.isclose(saved["frames"][-1]["tangent"], .1)
        bench.shot("05-contact")

        face = panel.locator(".bn-trace-face")
        expect(face.get_by_role("heading", name="Лицо из записи Unity")).to_be_visible()
        face_channel = face.get_by_role("combobox", name="Канал лица")
        weight = face.get_by_role("spinbutton", name="Точный вес канала лица, проценты")
        pick_frame(0)
        face_channel.select_option(label="Blink.L")
        expect(weight).to_have_value("0")
        weight.fill("38.5")
        weight.press("Tab")
        pick_frame(1)
        expect(face.get_by_text("В этом кадре нет замера лица.", exact=True)).to_be_visible()
        pick_frame(2)
        expect(weight).to_have_value("25")
        pick_frame(0)
        expect(weight).to_have_value("38.5")
        patch = download(face.get_by_role("button", name="Скачать правки лица"), "face-check.json")
        assert patch["schema"] == "unity-face/1" and patch["source"] == "recorded"
        assert patch["units"] == "percent" and patch["actor"] == LOCAL_MARKER
        assert patch["frames"] == [{"frame": 0, "time": 0, "blendshapes": {"Blink.L": 38.5}}]
        assert patch["mode"] == "patch"
        assert patch["baseline"] == [
            {"frame": 0, "time": 0, "blendshapes": {"Blink.L": 0}},
            {"frame": 1, "time": 1 / 24, "blendshapes": {}},
            {"frame": 2, "time": 2 / 24, "blendshapes": {"Blink.L": 25}},
        ]
        bench.shot("06-face")
        face.get_by_role("button", name="Вернуть вес из записи").click()
        expect(weight).to_have_value("0")
        expect(face.get_by_role("button", name="Скачать правки лица")).to_be_disabled()

        upload_bytes("pose_broken.json", b'{"unity":true,"frames":')
        status = panel.locator('.bn-warn[role="status"]')
        expect(status).to_be_visible()
        expect(status).to_contain_text("Файл не удалось прочитать")
        recovered = f"recovered-{LOCAL_MARKER}"
        upload_bytes(f"{recovered}.json", fixture_bytes(actor=recovered))
        expect(panel).to_contain_text(recovered)
        expect(status).to_be_hidden()
        expect(panel).to_contain_text("После Animator")
        bench.fits(panel, "03-trace-narrow")
        page.set_viewport_size({"width": 400, "height": 860})
        tools_title = page.get_by_text("Инструменты анимации", exact=True)
        if not tools_title.is_visible():
            page.get_by_role("button", name="Свойства", exact=True).first.click()
        expect(tools_title).to_be_visible()
        tools = tools_title.locator("..")
        if tools.get_attribute("open") is None:
            tools_title.click()
        ardy_title = tools.get_by_text("Тело · ARDY-Lite", exact=True)
        ardy_title.click()
        ardy = ardy_title.locator("..")
        ardy.get_by_role("combobox", name="Что закрепить").select_option(label="Путь по полу")
        ardy.get_by_role("spinbutton", name="Путь X").fill("0.75")
        ardy.get_by_role("spinbutton", name="Путь Z").fill("-1.25")
        ardy.get_by_role("spinbutton", name="Кадр нового дубля").fill("12")
        ardy.get_by_role("button", name="Добавить условие").click()
        expect(ardy.get_by_role("button", name=re.compile(r"Путь по полу .* 12"))).to_be_visible()
        conditions = download(ardy.get_by_role("button", name="Скачать условия"), "ardy-conditions.json")
        assert conditions == [{"type": "root2d", "frame_indices": [12], "root_2d": [[.75, -1.25]]}]
        assert tools.evaluate("n => n.scrollWidth <= n.clientWidth + 1"), "Инструменты выходят за границу на 400 px"
        bench.shot("07-tools-400")
        page.set_viewport_size({"width": 1440, "height": 900})
    finally:
        bench.context.set_offline(False)
        page.remove_listener("request", sent)
    assert not forbidden, f"Найдена отправка локальной записи: {forbidden}"

    project = panel.get_by_role("button", name="Записи проекта", exact=True)
    project.click()
    entry = panel.get_by_role("button", name=re.compile(re.escape(RECORDING)))
    expect(entry).to_be_visible()
    entry.click()
    expect(panel).to_contain_text("После Animator")
    expect(panel).to_contain_text("project-trace-fixture")
    expect(frame).to_have_attribute("max", "1")

    if bench.args.recording:
        external = json.loads(bench.args.recording.read_bytes())
        upload.set_input_files(str(bench.args.recording))
        expect(panel).to_contain_text(external.get("actor") or bench.args.recording.name)
        expect(bone).to_be_visible()
        expect(bone.locator("option").first).not_to_have_text("")
        expect(frame).to_have_attribute("max", str(len(external["frames"]) - 1))
        if external.get("schema") == "unity-poses/2":
            expect(panel).to_contain_text("После Animator")
            if BONE in external["frames"].get("0", {}) and len(external["frames"]) > 2:
                bone.select_option(label=BONE)
                real_contacts = contact(0, 2)
                expect(real_contacts.get_by_role("button", name=re.compile(r"Всего .* мм"))).to_be_visible()
            if not any(row.get("blendshapes") for row in external.get("samples", {}).values()):
                expect(panel.get_by_text("В записи нет весов лица.", exact=True)).to_be_visible()
        bench.shot("04-external-recording")
        if bench.args.lab:
            project.click()
            panel.get_by_role("button", name=re.compile("pose_hero.json")).first.click()
            expect(panel.get_by_text("Из проекта · poses/pose_hero.json", exact=True)).to_be_visible(timeout=30000)
            face_select = panel.get_by_role("combobox", name="Канал лица")
            expect(face_select.locator("option[value='Smile_L']")).to_have_count(1, timeout=30000)
            pick_frame(1)
            face_select.select_option("Smile_L")
            title = panel.get_by_text("Переходы и проверка опоры", exact=True)
            title.click()
            area = title.locator("..")
            area.get_by_role("combobox", name="Канал перехода").select_option("blendshape")
            area.get_by_role("button", name="От кадра", exact=True).click()
            pick_frame(10)
            area.get_by_role("button", name="До кадра", exact=True).click()
            expect(area).to_contain_text("Границы · 1 → 10")
            area.get_by_role("button", name="Закрепить кадр").click()
            pick_frame(5)
            area.get_by_role("button", name="Закрепить кадр").click()
            area.get_by_role("button", name="Сравнить переходы").click()
            expect(area).to_contain_text("Раздели переход в закреплённом кадре 5")
            area.get_by_role("button", name="Снять закрепление").click()
            area.get_by_role("button", name="Сравнить переходы").click()
            try:
                button = area.get_by_role("button", name=re.compile("ML-Agents PPO"))
                expect(button).to_be_visible(timeout=140000)
            except Exception:
                print(area.inner_text()[-700:])
                raise
            button.click()
            pick_frame(5)
            area.get_by_role("button", name="Закрепить кадр").click()
            apply = area.get_by_role("button", name="Перенести вариант в правки лица")
            apply.click()
            expect(area).to_contain_text("Раздели переход в закреплённом кадре 5")
            area.get_by_role("button", name="Снять закрепление").click()
            apply.click()
            expect(area).to_contain_text("Изменены только промежуточные веса")
            bench.shot("08-transition")
            changed = download(panel.get_by_role("button", name="Скачать правки лица"), "transition-test.json")
            assert len(changed["baseline"]) == len(external["frames"])
            assert 0 < len(changed["frames"]) <= 8
            assert all(1 < item["frame"] < 10 and list(item["blendshapes"]) == ["Smile_L"] for item in changed["frames"])
            area.get_by_role("button", name="Проверить лапы в Blender").click()
            expect(area.get_by_text(re.compile("Foot Contact · Y пола"))).to_be_visible(timeout=160000)
            area.get_by_role("button", name=re.compile("Слева ·")).first.click()
            bench.shot("09-foot")
            print("В ББ проверены ML-переход, исходные и изменённые ключи, отчёт Foot Contact.")



def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recording", type=Path, help="Дополнительная реальная запись pose_*.json")
    parser.add_argument("--shots", type=Path, help="Сохранить кадры стенда в эту папку")
    parser.add_argument("--lab", action="store_true", help="На установленном ПК проверить движение Smile_L из записи и Blender")
    args = parser.parse_args()
    if args.lab and not args.recording:
        parser.error("Для --lab нужна запись: --recording")
    if args.recording and not args.recording.is_file():
        parser.error(f"Запись не найдена: {args.recording}")
    args.character = args.motion = None
    args.real = False
    def setup(temp):
        prepare(temp)
        if args.lab:
            (temp / "game/docs/media/poses/pose_hero.json").write_bytes(args.recording.read_bytes())
    run(args, "bb-motion-pose-trace-", check, setup)
    print("Позы Unity: старый и новый форматы, файл браузера, запись проекта, кадры, контакты, baseline лица и экспорт условий на 400 px проверены.")


if __name__ == "__main__":
    main()
