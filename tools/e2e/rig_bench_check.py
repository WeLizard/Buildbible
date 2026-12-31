"""Check the rig bench from the local Studio menu, with a temporary review project.

By hand: it goes over a running Studio of a person, with a rigged character of theirs (``--model``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "src" / "buildbible"
BENCH = BUILD / "extensions" / "motion_studio" / "ui" / "bench"
SOURCE = "source.glb"
CANDIDATE = "candidate.glb"
UNMAPPED = "unmapped.glb"
REVIEW_PATH = "/api/workbench/tools/review-board/action"
REVIEW_ACTIONS = {
    "freeze_iteration", "iteration_history", "publish_candidate", "refreeze_iteration",
    "verdict_iteration", "mark_iteration", "inspect_iteration_source",
}
READ_ACTIONS = {
    "about", "catalog", "characters", "clips", "figures", "films", "get", "kinds", "library",
    "list", "list_files", "list_verdicts", "look", "models", "options", "overview",
    "presets", "read", "recent", "roots", "settings", "sources", "status", "voices",
}


def guard(step):
    import psutil
    from buildbible.onboarding.environment import gpu_memory_now

    cpu = psutil.cpu_percent(0.45)
    ram = psutil.virtual_memory().percent
    cards = gpu_memory_now(timeout=5)
    if not cards or any(card["total_gb"] <= 0 for card in cards):
        raise RuntimeError("Не удалось измерить загрузку видеопамяти")
    vram = [100 * card["used_gb"] / card["total_gb"] for card in cards]
    listing = ", ".join(f"{value:.1f}%" for value in vram)
    print(f"{step} | CPU {cpu:.1f}% RAM {ram:.1f}% VRAM {listing}", flush=True)
    if max(cpu, ram, *vram) > 90:
        raise RuntimeError("Проверка остановлена: загрузка выше 90%")


def make_candidate(source, target, *, change_binding=False):
    raw = source.read_bytes()
    if len(raw) < 20:
        raise ValueError("Ожидается GLB 2.0 с JSON-разделом")
    magic, version, length, size, kind = struct.unpack_from("<4sIII4s", raw)
    if (magic, version, length, kind) != (b"glTF", 2, len(raw), b"JSON") or 20 + size > length:
        raise ValueError("Ожидается GLB 2.0 с JSON-разделом")
    doc = json.loads(raw[20:20 + size])
    if change_binding:
        joint = doc["nodes"][doc["skins"][0]["joints"][0]]
        joint["name"] = joint.get("name", "") + "_unmapped"
    for key in ("buffers", "images"):
        if any("uri" in entry and not entry["uri"].startswith("data:") for entry in doc.get(key, [])):
            raise ValueError("Проверка принимает GLB со встроенными ресурсами")
    materials = doc.setdefault("materials", [])
    material_default = len(materials)
    for mesh in doc.get("meshes", []):
        for primitive in mesh.get("primitives", []):
            if "material" not in primitive:
                if len(materials) == material_default:
                    materials.append({})
                primitive["material"] = material_default
    for material in materials:
        props = material.setdefault("pbrMetallicRoughness", {})
        current = props.get("baseColorFactor")
        blue, amber = [0.6, 0.81, 1, 1], [1, 0.81, 0.6, 1]
        props["baseColorFactor"] = amber if current == blue else blue
    payload = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    payload += b" " * (-len(payload) % 4)
    header = struct.pack("<4sIII4s", magic, version, length + len(payload) - size, len(payload), kind)
    target.write_bytes(header + payload + raw[20 + size:])


def report_action(route, pool, act, action, payload):
    try:
        answer = pool.submit(act, action, **payload).result()
    except Exception as error:
        print(f"Изолированный API: {action} | {str(error)[:500]}", flush=True)
        route.fulfill(status=422, json={"detail": str(error)[:500]})
        return
    print(f"Изолированный API: {action}", flush=True)
    route.fulfill(json=answer)


def intercept(route, origin, pool, act, stream):
    request = route.request
    uri = urlsplit(request.url)
    method = request.method
    if uri.scheme in ("blob", "data"):
        route.continue_()
        return
    if (uri.scheme, uri.netloc) != origin:
        route.abort()
        return

    if method == "GET":
        if uri.path.startswith("/api/workbench/ui/motion-studio/bench/"):
            file = BENCH / uri.path.rsplit("/", 1)[-1]
            if file.is_file():
                route.fulfill(path=file, content_type="text/css" if file.suffix == ".css" else "text/javascript")
                return
        if uri.path in {"/static/kit/iteration.mjs", "/static/viewer3d.js"}:
            route.fulfill(path=BUILD / "web" / uri.path.removeprefix("/static/"), content_type="text/javascript")
            return
        query = parse_qs(uri.query)
        if uri.path.endswith("/find") and query.get("kind") == ["model"]:
            files = [{"name": name, "path": name} for name in (SOURCE, CANDIDATE)]
            route.fulfill(json={"files": files if query.get("root") == ["product"] else []})
            return
        if uri.path.endswith("/file"):
            name = query.get("path", [""])[0]
            root = query.get("root", [""])[0]
            if (root == "product" and name in {SOURCE, CANDIDATE}) or (
                root == "companion" and ("review_iterations" in name or "review-" in name)
            ):
                body = pool.submit(stream, f"{root}:{name}").result()
                kind = "image/jpeg" if name.endswith(".jpg") else "model/gltf-binary"
                route.fulfill(body=body, content_type=kind)
                return
        route.continue_()
        return

    if method == "POST":
        if uri.path == "/auth/local":
            route.continue_()
            return
        if uri.path.endswith("/action"):
            body = request.post_data_json or {}
            action = body.get("action")
            if uri.path == REVIEW_PATH and action in REVIEW_ACTIONS:
                payload = dict(body["payload"])
                payload.pop("project_id", None)
                report_action(route, pool, act, action, payload)
                return
            if action == "list_movements":
                route.fulfill(json={"movements": []})
                return
            if action == "face_rules":
                route.fulfill(json={"rules": None})
                return
            if action in READ_ACTIONS:
                route.continue_()
                return
            print(f"Действие живой Студии заблокировано: {action}", flush=True)
    route.abort()


def drag(page, handle, dx, dy, *, to_center=False):
    box = handle.bounding_box()
    assert box, "Рукоятка или область разметки скрыта"
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    if to_center:
        x -= dx
        # Aim at the torso, above the possible gap between the legs.
        y -= dy + box["height"] * 0.06
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=6)
    page.mouse.up()


def exercise(page, frame, args, pool, agent, stream):
    from playwright.sync_api import expect

    def button(name):
        return frame.get_by_role("button", name=name, exact=True).first

    def click(name):
        button(name).click()

    def shot(name):
        if args.screenshots:
            guard(f"Снимок {name}")
            page.screenshot(
                path=args.screenshots / f"{name}.jpg", quality=85,
                mask=[page.locator(".nav-project:visible, #project-button:visible")],
                mask_color="#1b2832",
            )

    def control(ids):
        selectors = [f'.rb-handle[data-control="{item}"]:visible' for item in ids]
        return frame.locator(", ".join(selectors)).first

    def drag_outline(selector, dx, dy, shot_name):
        # Pick an exposed stroke, away from the original point button. SVG
        # coordinates are local to the iframe, Playwright mouse is page-wide.
        path = frame.locator(selector)
        expect(path).to_have_attribute("d", re.compile("^M"))
        point = path.evaluate("""p => {
            const r = p.getBoundingClientRect();
            for (let i = 1; i < 32; ++i) {
                const at = p.getPointAtLength(p.getTotalLength() * i / 32).matrixTransform(p.getScreenCTM());
                if (document.elementFromPoint(at.x, at.y) === p) return [at.x - r.x, at.y - r.y];
            }
        }""")
        box = path.bounding_box()
        assert point and box, f"Нельзя ухватиться за линию {selector}"
        x, y = box["x"] + point[0], box["y"] + point[1]
        page.mouse.move(x, y)
        page.mouse.down()
        try:
            page.mouse.move(x + dx, y + dy, steps=6)
            expect(frame.locator(".rb-gizmo-readout")).to_be_visible()
            expect(frame.locator(".rb-gizmo-trace")).to_have_attribute("d", re.compile("^M"))
            shot(shot_name)
        finally:
            page.mouse.up()

    def enter(field, value):
        field.focus()
        field.fill(str(value))
        assert float(field.input_value()) == value
        field.press("Tab")
        assert math.isclose(float(field.input_value()), value, rel_tol=1e-5, abs_tol=0.0001)

    controller = frame.get_by_label("Контроллер", exact=True)

    guard("Загрузка модели")
    click("Риггинг")
    model = frame.get_by_label("Модель проекта", exact=True)
    # Motion may have opened the project's first model before the tab click.
    frame.locator(".rb-source summary:visible, .rb-source input[type=search]:visible").first.wait_for()
    if frame.locator(".rb-source > details:not([open]) > summary").count():
        frame.locator(".rb-source > details > summary").click()
    frame.locator(".rb-source").get_by_role("button", name="Все GLB", exact=True).click()
    # Type as soon as the tab opens. The index and default character may
    # still be arriving while the owner chooses a different file.
    search = frame.locator(".rb-source").get_by_label("Найти GLB", exact=True)
    search.fill(SOURCE)
    expect(model.locator("option")).to_have_text([SOURCE], timeout=16_000)
    expect(search).to_be_focused()
    expect(search).to_have_value(SOURCE)
    model.select_option(f"product:{SOURCE}")
    click("Открыть модель")
    expect(frame.locator(".rb-source strong")).to_have_text(SOURCE, timeout=16_000)
    expect(model).to_be_hidden()
    expect(button("Проверить вершины")).to_be_visible(timeout=16_000)
    expect(frame.locator(".rb-right .rb-axis-inputs").first).to_be_visible()
    expect(button("Отменить")).to_be_disabled()
    expect(button("Сетка")).to_have_attribute("aria-pressed", "true")
    click("Сетка")
    expect(button("Сетка")).to_have_attribute("aria-pressed", "false")
    click("Сетка")
    shot("body")
    guard("Веса и кости")
    surface = frame.get_by_label("Поверхность", exact=True)
    surface.select_option("weights")
    probe = frame.get_by_label("Кость для замера", exact=True)
    preferred = probe.evaluate("""select => [...select.options].find(opt =>
        opt.value && /^(?:DEF-)?(?:head|spine[.]00[1-3])(?:[.]x)?$/i.test(opt.textContent))?.value""")
    if preferred:
        probe.select_option(preferred)
    click("Кости")
    expect(frame.locator(".rb-floor")).to_contain_text("полный вес")
    shot("weights")
    click("Кости")
    surface.select_option("")
    probe.select_option("")

    guard("Опоры, перемещение и вершины")
    click("Спереди")
    poses = frame.get_by_label("Пробная поза", exact=True)
    if poses.count() and poses.locator("option[value=split]").count():
        guard("Поперечный шпагат")
        ankle = control(("legL",))
        before = ankle.bounding_box()
        poses.select_option("split")
        click("Применить")
        expect(ankle).to_be_visible()
        assert ankle.bounding_box()["y"] < before["y"] - 10, (before, ankle.bounding_box())
        shot("split")
        click("Сбросить")
        assert abs(ankle.bounding_box()["y"] - before["y"]) < 1
    leg = control(("legL", "legR", "hindL", "hindR", "frontL", "frontR"))
    if leg.count():
        guard("Ползунок IK, числовое поле и отмена одного жеста")
        selected_leg = leg.get_attribute("data-control")
        group = frame.locator(f'[data-rig-group="{selected_leg}"]')
        group.locator(".rb-switch", has_text="FK").click()
        assert controller.input_value().startswith("fk:")
        group.locator(".rb-switch", has_text="IK").click()
        expect(controller).to_have_value(selected_leg)
        axis = frame.get_by_label("Координата Y цели", exact=True)
        track = frame.get_by_label("Ползунок Y цели", exact=True)
        expect(track).to_be_enabled()
        baseline = float(axis.input_value())
        bounds = [float(track.get_attribute(key)) for key in ("min", "max")]
        distant = bounds[1] + 20 * (bounds[1] - bounds[0])
        enter(axis, distant)
        print("Недостижимая координата", axis.input_value(), bounds, frame.locator(".rb-feedback").inner_text(), flush=True)
        expect(frame.locator(".rb-feedback")).to_contain_text("осталось")
        shot("unreachable")
        expect(frame.locator(".rb-gizmo-residual")).to_have_attribute("d", re.compile("^M"))
        assert [float(track.get_attribute(key)) for key in ("min", "max")] == bounds
        axis.focus()
        assert float(axis.input_value()) == distant
        axis.press("Tab")
        click("Отменить")
        assert float(axis.input_value()) == baseline
        track.scroll_into_view_if_needed()
        before = leg.bounding_box()
        drag(page, track, 22, 0)
        assert float(axis.input_value()) != baseline
        assert abs(leg.bounding_box()["y"] - before["y"]) > 1
        click("Отменить")
        assert float(axis.input_value()) == baseline
        assert abs(leg.bounding_box()["y"] - before["y"]) < 1
        click("Повторить")
        assert float(axis.input_value()) != baseline
        click("Отменить")
        click("Положение")
        expect(track).to_be_disabled()
        expect(axis).to_be_disabled()
        contact = frame.locator(f'[data-rig-contact="{selected_leg}"]')
        expect(contact.locator("[data-pin=position]")).to_have_attribute("aria-pressed", "true")
        button("Повернуть").press("Enter")
        expect(button("Повернуть")).to_be_focused()
        rotation = frame.get_by_label("Поворот X IK", exact=True)
        expect(rotation).to_be_enabled()
        initial_rotation = float(rotation.input_value())
        initial_angles = [float(field) for field in frame.locator(".rb-channel-block .rb-axis-inputs:not([hidden]) input[type=number]").evaluate_all(
            "fields => fields.map(f => f.value)")]
        before = leg.bounding_box()
        drag(page, leg, 20, -35)
        assert abs(leg.bounding_box()["y"] - before["y"]) < 1
        assert initial_angles != [float(field) for field in frame.locator(".rb-axis input[type=number]:visible").evaluate_all(
            "fields => fields.map(f => f.value)")]
        click("Отменить")
        enter(rotation, 8.5 if initial_rotation != 8.5 else 11)
        assert float(rotation.input_value()) != initial_rotation
        click("Отменить")
        assert math.isclose(float(rotation.input_value()), initial_rotation, abs_tol=0.0001)
        contact.locator("[data-pin=orientation]").click()
        expect(rotation).to_be_disabled()
        click("Отменить")
        click("Тянуть")
        expect(track).to_be_disabled()
        click("Отменить")
        expect(track).to_be_enabled()
        before = leg.bounding_box()
        drag(page, leg, 55, -38)
        assert leg.bounding_box()["y"] < before["y"] - 10
        assert float(axis.input_value()) != baseline
        click("Отменить")
        assert abs(leg.bounding_box()["y"] - before["y"]) < 1
        assert float(axis.input_value()) == baseline
    fk = controller.locator('option[value^="fk:"]').first
    if fk.count():
        guard("Локальный угол FK")
        controller.select_option(fk.get_attribute("value"))
        angle = frame.get_by_label("Поворот X FK", exact=True)
        old_angle = float(angle.input_value())
        middle = frame.get_by_label("Поворот Y FK", exact=True)
        old_middle = middle.input_value()
        middle.focus()
        middle.fill("105")
        middle.press("Tab")
        expect(middle).to_have_value(old_middle)
        expect(frame.locator(".rb-axis-inputs .rb-warn:visible")).to_contain_text("90")
        enter(angle, 12.5)
        assert float(frame.get_by_label("Ползунок X FK", exact=True).input_value()) == 12.5
        assert "e-" not in middle.input_value()
        shot("fk")
        click("Отменить")
        assert math.isclose(float(angle.input_value()), old_angle, abs_tol=0.0001)
    supports = button("Закрепить опоры").count()
    if supports:
        click("Закрепить опоры")
        expect(frame.locator(".rb-handle.is-held").first).to_be_visible()
        frame.locator('[data-rig-group="body"] .rb-chain-name').click()
        expect(controller).to_have_value("hips")
        hip = frame.get_by_label("Координата Y таза", exact=True)
        upright = float(hip.input_value())
        side = [frame.get_by_label(f"Координата {key} таза", exact=True) for key in "XZ"]
        unchanged = [field.input_value() for field in side]
        drag_outline('.rb-gizmo-axis[data-control="hips"]', 46, 65, "squat")
        assert unchanged == [field.input_value() for field in side]
        assert float(hip.input_value()) < upright
        click("3D")
        expect(frame.locator(".rb-gizmo-support").first).to_be_attached()
        expect(frame.locator('.rb-gizmo.is-held .rb-gizmo-support[d^=M]').first).to_be_visible()
        shot("pins")
        click("Спереди")
    else:
        print("Закрепление опор неприменимо к загруженному профилю", flush=True)
    arm = control(("armL", "armR"))
    has_arm = arm.count()
    if has_arm:
        arm_id = arm.get_attribute("data-control")
        drag_outline(f'.rb-gizmo[data-control="{arm_id}"] .rb-gizmo-hit', -50, -58, "reach")
        expect(controller).to_have_value(arm_id)
    click("Проверить вершины")
    results = frame.locator(".rb-results")
    expect(results).to_contain_text("вершины Three.js с весами и морфами")
    expect(results).to_contain_text("вершин выборки")
    print(results.inner_text(), flush=True)
    shot("pose")
    if args.smoke:
        return

    guard("Лицевые каналы")
    button("Лицо").press("Enter")
    expect(button("Лицо")).to_be_focused()
    page.wait_for_timeout(250)  # viewport handles arrive on the next render
    face = frame.locator(".rb-handle.is-face.is-selected:visible").first
    jaw = controller.locator('option[value^="fk:"]').first
    if jaw.count() and face.count():
        initial_channel = controller.input_value()
        controller.select_option(jaw.get_attribute("value"))
        angles = frame.locator(".rb-channel-block .rb-axis-inputs:not([hidden]) input[type=number]:visible")
        before = angles.evaluate_all("fields => fields.slice(0, 3).map(f => f.value)")
        drag(page, face, 6, -23)
        assert before != angles.evaluate_all("fields => fields.slice(0, 3).map(f => f.value)")
        shot("face-fk")
        click("Отменить")
        controller.select_option(initial_channel)
    active_morph = frame.locator('[data-rig-morph][aria-current="true"]')
    slider = active_morph.locator('input[type=range]:visible')
    if face.count():
        drag(page, face, 5, -26)
        if slider.count():
            if float(slider.input_value()) == 0:
                drag(page, face, -5, 26)
            assert float(slider.input_value()) > 0, "Перетаскивание не изменило лицевой канал"
    else:
        if slider.count():
            slider.press("ArrowRight")
        else:
            print("Лицевая рукоятка и ползунок неприменимы к этому профилю", flush=True)
    if slider.count():
        expect(frame.locator(".rb-right [data-rig-morph][aria-current=true]")).to_be_visible()
        weight = active_morph.locator('input[type=number]:visible')
        old_weight = float(weight.input_value())
        if face.count() and old_weight > 0:
            handle = frame.locator(".rb-handle.is-face.is-selected")
            expect(handle).to_have_attribute("data-control", controller.input_value())
            at = handle.bounding_box()
            weight.focus()
            precise = float(weight.input_value())
            weight.press("Tab")
            assert abs(float(slider.input_value()) - precise) <= float(slider.get_attribute("step"))
            active_morph.locator(".rb-restore-weight").click()
            assert float(weight.input_value()) != old_weight
            enter(weight, precise)
            for key in ("x", "y"):
                assert abs(handle.bounding_box()[key] - at[key]) < 0.5
            print("Повтор морфа", controller.input_value(), precise, "расхождение рукоятки < 0,5 px", flush=True)
        lower, upper = [float(slider.get_attribute(key)) for key in ("min", "max")]
        value = round(lower + (upper - lower) * (0.25 if old_weight > (lower + upper) / 2 else 0.75), 3)
        if face.count():
            weight.focus()
            weight.fill(str(value))
            face.click()
        else:
            enter(weight, value)
        assert math.isclose(float(slider.input_value()), value, abs_tol=0.001)
        click("Отменить")
        assert math.isclose(float(weight.input_value()), old_weight, abs_tol=0.0001)
        original_channel = controller.input_value()
        other_morph = frame.locator('[data-rig-morph]:not([aria-current=true])').first
        if other_morph.count():
            other_name = other_morph.get_attribute("data-rig-morph")
            other_slider = other_morph.locator('input[type=range]')
            endpoint = "Home" if float(other_slider.input_value()) == float(other_slider.get_attribute("max")) else "End"
            other_slider.press(endpoint)
            expect(controller).to_have_value(other_name)
            click("Отменить")
            controller.select_option(original_channel)
            assert math.isclose(float(weight.input_value()), old_weight, abs_tol=0.0001)
            if face.count():
                click("Выбор")
                expect(frame.locator(".rb-handle.is-face:visible")).to_have_count(1)
                second = other_morph.locator('input[type=number]')
                old_second = float(second.input_value())
                typed = 0.3 if old_second > 0.5 else 0.7
                second.focus()
                second.fill(str(typed))
                frame.locator(".rb-handle.is-face:visible").first.click()
                expect(controller).to_have_value(original_channel)
                assert math.isclose(float(second.input_value()), typed)
                click("Отменить")
                assert math.isclose(float(second.input_value()), old_second, abs_tol=0.0001)
                click("Все")
    shot("face")
    click("3D")
    shot("portrait")
    click("Тело")
    click("Спереди")
    right = control(("armR",))
    left = control(("armL",))
    other = control(("legR", "legL", "hindR", "hindL", "frontR", "frontL"))
    ik = next((handle for handle in (right, left, other) if handle.count()), None)
    if ik is not None:
        guard("Недостижимая цель IK")
        drag(page, ik, 330 if ik is left else -330, 0)
        expect(frame.locator(".rb-feedback")).to_contain_text("осталось")
        click("Отменить")
    else:
        print("Проверка недостижимости неприменима без доступной IK-рукоятки", flush=True)

    guard("Фиксация позы и пометка")
    saved_y = None
    if has_arm:
        controller.select_option(arm.get_attribute("data-control"))
        y_goal = frame.get_by_label("Координата Y цели", exact=True)
        y_bar = frame.get_by_label("Ползунок Y цели", exact=True)
        delta = (float(y_bar.get_attribute("max")) - float(y_bar.get_attribute("min"))) / 100
        entered = float(y_goal.input_value()) + delta
        enter(y_goal, entered)
        saved_y = y_goal.input_value()
    click("Заморозить позу")
    expect(frame.locator(".it-frame img").first).to_be_visible()
    expect(frame.locator("[data-rig-axis] input:visible:enabled")).to_have_count(0)
    if saved_y:
        expect(frame.locator(".rb-saved-axis")).to_contain_text(f"Y {saved_y}")
    click("Стрелка")
    drag(page, frame.locator(".it-frame svg").first, -90, 116, to_center=True)
    frame.get_by_label("Комментарий к позе").fill("Контрольный кадр · проверить область сгиба")
    click("Сохранить пометку")
    expect(frame.locator(".rb-mark").first).to_be_visible()
    click("Снять замечание")
    click("Открыть снова")
    expect(button("Снять замечание")).to_be_visible()
    click("Править")
    frame.get_by_label("Комментарий к позе").fill("Проверь объём корпуса в этой позе")
    click("Сохранить пометку")
    expect(frame.locator(".rb-mark").first).to_contain_text("Проверь объём")
    shot("marked")

    guard("Возврат и публикация кандидата")
    click("Вернуть на доработку")
    expect(frame.get_by_label("Новая версия модели")).to_be_visible()
    history = pool.submit(agent, "iteration_history", tool_id="rig-bench").result()
    record = history["iterations"][0]
    previous = pool.submit(agent, "iteration_history", iteration_id=record["id"]).result()["iteration"]
    spot = previous["current"]["remarks"][0]["spot"]
    assert spot["shape"] == "arrow"
    print("Якорь после правки", spot.get("mesh"), spot.get("bone"), spot.get("local"), flush=True)
    if args.expect_anchor:
        assert spot.get("mesh") and spot.get("bone")
        assert len(spot.get("local", [])) == 3 and all(math.isfinite(x) for x in spot["local"])
    if args.check_remap:
        guard("Несовместимая привязка")
        incorrect = pool.submit(
            agent, "publish_candidate", iteration_id=record["id"], expected_head=record["head"],
            item_key=f"product:{UNMAPPED}", note="Изменена привязка",
        ).result()
        assert incorrect["compatibility"]["status"] == "incompatible"
        frame.locator(".rb-history button").first.click()
        expect(frame.locator(".rb-review")).to_contain_text("Изменилась привязка")
        expect(button("Принять")).to_be_disabled()
        shot("unmapped")
        click("Вернуть на доработку")
        expect(frame.get_by_label("Новая версия модели")).to_be_visible()
        record = incorrect
    pool.submit(
        agent, "publish_candidate", iteration_id=record["id"], expected_head=record["head"],
        item_key=f"product:{CANDIDATE}", note="Тест повтора с изменённым материалом",
    ).result()

    guard("Смена режима и восстановление для сравнения")
    click("К стенду")
    click("Видео")
    expect(frame.locator(".rb")).to_be_hidden()
    shop = page.locator(".tv-shop-frame:visible").element_handle().content_frame()
    with page.expect_event("framenavigated", predicate=lambda item: item == shop):
        frame.locator(".bn-tabs").evaluate("el => location.reload()")
    frame.locator(".bn-tabs").wait_for()
    click("Риггинг")
    frame.locator(".rb-history button").first.click()
    click("Восстановить и сравнить")
    expect(frame.locator(".it-frame img")).to_have_count(2, timeout=20_000)
    before_after = [frame.locator(".it-frame").nth(i).bounding_box() for i in (0, 1)]
    assert all(abs(before_after[0][prop] - before_after[1][prop]) <= 1 for prop in ("width", "height", "y"))
    expect(frame.locator(".rb-review")).to_contain_text("Проверь объём")
    if saved_y:
        expect(frame.locator(".rb-saved-axis")).to_contain_text(f"Y {saved_y}")
    expect(button("Принять")).to_be_enabled()
    revision = pool.submit(agent, "iteration_history", iteration_id=record["id"]).result()["iteration"]
    exact_revisions = []
    snapshot_sha256 = revision["snapshot_sha256"]
    snapshot = pool.submit(stream, revision["snapshot_key"]).result()
    assert hashlib.sha256(snapshot).hexdigest() == snapshot_sha256
    data = json.loads(snapshot)
    pose = data["pose"]
    assert data["camera"]["flat"] and data["camera"]["aspect"] > 0
    assert data["grid"] and not data["turn"]
    assert data["model"]["sha256"] == revision["revisions"][0]["sha256"]
    print("Кости, профиль и значения морфов", len(data["transforms"]), data["rig"]["kind"], pose["morphs"])
    if supports:
        pinned = [t for t in pose["targets"].values() if t["pin"]["position"] and t["pin"]["orientation"]]
        assert pinned and pose["hips"]
    if has_arm:
        assert data["zone"] in ("armL", "armR")
        y = pose["targets"][data["zone"]]["position"][1]
        assert y == entered
        assert dict(data["zoneValues"]["axes"])["Y"] == y
        assert all(low < high for low, high in data["zoneValues"]["ranges"])
        expect(frame.locator(".rb-saved-track")).to_have_count(3)
    for metadata in revision["revisions"]:
        if metadata["compatibility"]["status"] == "incompatible":
            assert not metadata.get("picture_key") and metadata["verdict"] == "rework"
            continue
        keys = {"iteration_id": record["id"], "revision_id": metadata["id"]}
        result = pool.submit(agent, "iteration_history", **keys).result()
        exact, = result["iteration"]["revisions"]
        detail = pool.submit(
            agent, "iteration_history", **keys, snapshot_sha256=snapshot_sha256, snapshot_offset=0,
        ).result()["snapshot_page"]
        assert detail["revision_sha256"] == exact["sha256"]
        assert detail["snapshot_sha256"] == snapshot_sha256 and detail["total_bytes"] == len(snapshot)
        image = pool.submit(stream, exact["picture_key"]).result()
        assert image.startswith(b"\xff\xd8") and image.endswith(b"\xff\xd9")
        exact_revisions.append(exact)
    baseline, candidate = exact_revisions
    assert baseline["sha256"] != candidate["sha256"]
    assert baseline["picture_key"] != candidate["picture_key"]
    assert baseline["verdict"] == "rework" and not candidate.get("verdict")
    assert baseline["remarks"][0]["spot"]["shape"] == "arrow" and not baseline["remarks"][0].get("done")
    assert candidate["compatibility"]["status"] == "compatible"
    shot("compare")

    click("Открыть позу в 3D")
    expect(frame.locator(".rb-gallery")).to_be_hidden()
    expect(button("Сетка")).to_have_attribute("aria-pressed", "true")
    if saved_y:
        expect(frame.get_by_label("Координата Y цели", exact=True)).to_have_value(saved_y)
    for width in (1000, 820, 600, 390):
        guard(f"Ширина {width} px")
        page.set_viewport_size({"width": width, "height": 844})
        expect(frame.locator("body")).to_be_visible()
        assert frame.locator("body").evaluate("el => el.scrollWidth <= el.clientWidth + 1"), width
    if args.screenshots:
        guard("Широкий и узкий экран")
        page.set_viewport_size({"width": 2560, "height": 1080})
        shot("wide")
        page.set_viewport_size({"width": 390, "height": 844})
        shot("mobile")
        click("Инспектор")
        expect(frame.locator(".rb-right .rb-axis-inputs").first).to_be_visible()
        click("Модель")
        expect(frame.locator(".rb-right")).to_be_hidden()


def browser_check(args, pool, act, agent, stream, browser_env):
    from playwright.sync_api import sync_playwright
    from tools.studio_screens import ROWS, rows_of

    guard("Запуск headless Chrome")
    origin = urlsplit(args.url)
    errors = []
    with sync_playwright() as pw, pw.chromium.launch(
        channel="chrome", headless=True, env=browser_env,
        args=["--use-angle=d3d11", "--enable-gpu", "--disable-background-networking"],
    ) as browser:
        context = browser.new_context(viewport={"width": 1920, "height": 1080}, service_workers="block")
        context.route("**/*", lambda route: intercept(route, (origin.scheme, origin.netloc), pool, act, stream))
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(12_000)
        guard("Вход в Студию через меню")
        page.goto(args.url, wait_until="domcontentloaded")
        page.wait_for_function("() => window.BBTools && document.querySelector('.nav-project[data-project]')")
        projects = page.locator(".nav-project[data-project]").evaluate_all("""buttons => buttons.map(b => ({
            id:b.dataset.project, name:(b.querySelector('.nav-project-name') || b).textContent.trim()
        }))""")
        project = projects[0]["id"]
        if args.project:
            found = {row["id"] for row in projects if args.project in (row["id"], row["name"])}
            assert len(found) == 1, "Укажи уникальное имя или ID проекта из меню Студии"
            project = found.pop()
        page.evaluate("id => document.dispatchEvent(new CustomEvent('bb:open-project', {detail:id}))", project)
        page.wait_for_function(
            "selector => [...document.querySelectorAll(selector)].some(b => b.textContent.includes('Анимация персонажа'))",
            arg=ROWS,
        )
        choice = next(row for row in rows_of(page) if row["name"] == "Анимация персонажа")
        page.locator(ROWS).nth(choice["at"]).evaluate("el => el.click()")
        frame = page.frame_locator(".tv-shop-frame:visible")
        try:
            frame.locator(".bn-tabs").wait_for(timeout=25_000)
            frame.locator(".bn-tabs").get_by_role("button", name="Риггинг", exact=True).wait_for()
            exercise(page, frame, args, pool, agent, stream)
        except Exception:
            if errors:
                print("Ошибки страницы", errors, flush=True)
            print("Студия и раздел", [urlsplit(f.url).path for f in page.frames], flush=True)
            raise
        assert not errors, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path, help="Local copy of a self-contained, skinned GLB")
    parser.add_argument("--url", default="http://127.0.0.1:8790/", help="Running local Studio (local sign-in enabled)")
    parser.add_argument("--project", help="Project ID or name with Character Animation in the menu (defaults to first)")
    parser.add_argument("--smoke", action="store_true", help="Check loading, body pose and vertex diagnostics only")
    parser.add_argument("--check-remap", action="store_true", help="Insert a revision with a renamed joint before replay")
    parser.add_argument("--expect-anchor", action="store_true", help="Require a surface hit at 50%% width and 44%% height")
    parser.add_argument("--screenshots", type=Path, help="Optional directory for local screenshots")
    args = parser.parse_args()
    if not args.model.is_file() or args.model.suffix.lower() != ".glb":
        parser.error("--model must point to a local GLB file")
    url = urlsplit(args.url)
    if (
        url.scheme not in ("http", "https") or url.hostname not in ("127.0.0.1", "localhost", "::1")
        or url.username is not None or url.path not in ("", "/") or url.query or url.fragment
    ):
        parser.error("--url must point to the root of a loopback Studio")

    sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]
    import pytest
    from test_review_iterations import connected

    guard("Подготовка изолированного проекта")
    # The fixture redirects HOME and USERPROFILE for its locks. Chrome needs the real
    # OS environment to create its own fresh, non-default Playwright profile.
    browser_env = dict(os.environ)
    with (
        tempfile.TemporaryDirectory(prefix="bb-rig-check-") as tmp,
        pytest.MonkeyPatch.context() as monkeypatch,
        ThreadPoolExecutor(max_workers=1) as pool,
        contextmanager(connected.__wrapped__)(Path(tmp), monkeypatch) as fixture,
    ):
        product, _companion, _app, act, agent, stream = fixture
        shutil.copyfile(args.model, product / SOURCE)
        guard("Подготовка кандидата")
        make_candidate(product / SOURCE, product / CANDIDATE)
        if args.check_remap:
            guard("Подготовка несовместимого кандидата")
            make_candidate(product / SOURCE, product / UNMAPPED, change_binding=True)
        if args.screenshots:
            args.screenshots.mkdir(parents=True, exist_ok=True)
        browser_check(args, pool, act, agent, stream, browser_env)
    print("Стенд рига: проверка пройдена", flush=True)


if __name__ == "__main__":
    main()
