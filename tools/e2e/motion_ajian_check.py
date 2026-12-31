"""Браузерная проверка Ajian Motion во временном проекте.

Без аргументов проверяет диагностику отсутствующего движка. С --real использует
настройки локальной Студии и создаёт два дубля. На Windows для --real передайте
путь к when_free.ps1. Параметр --shots сохраняет кадры предпросмотра.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urljoin

from bench_stage import run
from playwright.sync_api import expect

OPERATION = "procedural-motion"
OUTPUTS = {"motion_glb", "sheet_png", "checks_json", "recipe_json", "motion_json", "motion_bvh"}
COMMENT = "На первом дубле нужен более заметный кивок"
REMARK = "Проверить наклон головы в этом кадре"


def check(bench):
    page, args = bench.page, bench.args
    page.set_default_timeout(30_000)

    def board(name):
        response = bench.context.request.post(
            f"{bench.base}/api/workbench/tools/review-board/action",
            headers={"Origin": bench.base},
            data={"action": name, "payload": {"project_id": bench.pid}},
        )
        assert response.ok, response.text()
        return response.json()

    def asset(link):
        response = bench.context.request.get(urljoin(page.url, link.get_attribute("href")))
        assert response.ok, response.text()
        return response

    def send(label):
        button = page.get_by_role("button", name=label, exact=True)
        expect(button).to_be_enabled()
        if args.guard:
            # Same machine check before every UI submit. A busy result ends the test before it queues anything.
            subprocess.run(
                ["pwsh", "-NoProfile", "-File", str(args.guard), sys.executable, "-c", "pass"],
                check=True, timeout=100,
            )
        with page.expect_response(lambda r: r.request.method == "POST" and r.url == bench.api + "/jobs") as started:
            button.click()
        response = started.value
        assert response.ok, response.text()
        posted = response.request.post_data_json
        assert posted["operation"] == OPERATION and posted["inputs"] == {} and posted["params"]["engine"] == "ajian-motion"
        return response.json()["id"], json.loads(posted["params"]["recipe_json"])

    def pause():
        transport = page.locator(".bn-transport")
        playing = transport.get_by_role("button", name="Пауза", exact=True)
        expect(playing).to_be_visible(timeout=bench.wait)
        playing.click()

    def capture(name):
        frame = page.get_by_label("Кадр", exact=True).first
        expect(frame).to_be_visible()
        for index in (0, 99):
            frame.fill(str(index))
            frame.press("Tab")
            expect(frame).to_have_value(str(index))
            bench.shot(f"{name}-{index}")
        page.get_by_role("button", name="Четыре вида", exact=True).click()
        bench.shot(f"{name}-angles")
        page.get_by_role("button", name="Четыре вида", exact=True).click()

    page.goto(f"{bench.base}/api/workbench/ui/motion-studio/index.html?project={bench.pid}")
    page.get_by_role("button", name="Инструменты", exact=True).click()
    tool = page.locator(".bn-tool", has_text="Ajian Motion")
    expect(tool).to_be_visible()
    if not args.real:
        expect(tool.get_by_role("button", name="Подключить", exact=True)).to_be_visible()
        expect(tool.get_by_role("button", name="Открыть", exact=True)).to_have_count(0)
        assert not bench.jobs_of(OPERATION)
        bench.shot("ajian-unconfigured")
        print("Ajian Motion: отсутствие программы видно в «Инструментах».")
        return

    tool.get_by_role("button", name="Открыть", exact=True).click()
    start = page.get_by_role("dialog", name="Новое движение")
    start.get_by_role("radio", name=re.compile(r"^Человек ")).click()
    start.get_by_role("button", name="Ajian Motion", exact=False).click()
    bench.shot("ajian-recipe")
    expect(page.get_by_role("combobox", name=re.compile(r"^Тип движения"))).to_have_value("gesture")
    expect(page.get_by_label("Название", exact=True)).to_have_value("Приветствие")
    first_id, first_recipe = send("Сделать движение")
    assert [event["kind"] for event in first_recipe["events"]] == ["shift", "wave", "nod"]
    shift, wave, nod = first_recipe["events"]
    assert shift["side"] == wave["side"] == "right" and wave["cycles"] == 2 and nod["cycles"] == 1

    recipe_link = page.get_by_role("link", name="Рецепт JSON", exact=True)
    expect(recipe_link).to_be_visible(timeout=bench.wait)
    assert first_id in recipe_link.get_attribute("href")
    pause()
    capture("ajian-first")
    assert asset(recipe_link).json() == first_recipe
    first_motion = asset(page.get_by_role("link", name="Движение JSON", exact=True)).json()
    assert first_motion["duration"] == 4 and len(first_motion["poses"]) == 241
    if bench.shots:
        sheet = asset(page.get_by_role("link", name="Кадры спереди и сбоку", exact=True))
        (bench.shots / "ajian-source-sheet.png").write_bytes(sheet.body())

    # Keep both the review comment and an annotation pinned to the first take.
    page.get_by_label("Комментарий", exact=True).fill(COMMENT)
    page.get_by_label("Комментарий", exact=True).press("Tab")
    expect(page.get_by_text("Сохранено", exact=True)).to_be_visible()
    four = page.get_by_role("button", name="Четыре вида", exact=True)
    four.click()
    front = page.locator('.bn-view[data-view="front"]').bounding_box()
    page.get_by_role("button", name="Поставить пометку", exact=True).click()
    page.mouse.click(front["x"] + 0.5 * front["width"], front["y"] + 0.3 * front["height"])
    note = page.get_by_label("Замечание", exact=True)
    note.fill(REMARK)
    note.press("Enter")
    expect(page.locator(".bn-right").get_by_text(REMARK, exact=True)).to_be_visible()
    four.click()

    page.get_by_role("button", name="Изменить рецепт", exact=True).click()
    angle = page.get_by_role("group", name="Кивок").get_by_label("Наклон, °", exact=True)
    expect(angle).to_have_value(str(nod["amount"]))
    angle.fill("20")
    second_id, second_recipe = send("Сделать новый дубль")
    wanted = copy.deepcopy(first_recipe)
    wanted["events"][2]["amount"] = 20
    assert second_recipe == wanted
    tries = page.get_by_role("group", name="Попытки", exact=True)
    two = tries.get_by_role("button", name="2", exact=True)
    expect(two).to_have_attribute("aria-pressed", "true", timeout=bench.wait)
    pause()
    capture("ajian-second")
    assert second_id in recipe_link.get_attribute("href")
    second_motion = asset(page.get_by_role("link", name="Движение JSON", exact=True)).json()
    assert second_motion["poses"] != first_motion["poses"]
    expect(page.get_by_label("Комментарий", exact=True)).to_have_value("")
    tries.get_by_role("button", name="1", exact=True).click()
    expect(page.get_by_label("Комментарий", exact=True)).to_have_value(COMMENT)
    expect(angle).to_have_value(str(nod["amount"]))
    expect(page.locator(".bn-right").get_by_text(REMARK, exact=True)).to_be_visible()
    assert asset(recipe_link).json() == first_recipe
    bench.shot("ajian-first-comment")

    movements = board("list_movements")["movements"]
    assert len(movements) == 1
    first, second = movements[0]["steps"][1]
    assert first["comment"] == COMMENT and not second["comment"] and first["model"] != second["model"]
    assert len(first["remarks"]) == 1 and first["remarks"][0]["text"] == REMARK and not second["remarks"]
    jobs = {job["id"]: job for job in bench.jobs_of(OPERATION)}
    assert set(jobs) == {first_id, second_id}
    for job in jobs.values():
        assert job["status"] == "preview" and set(job["outputs"]) == OUTPUTS
    print(json.dumps({"jobs": list(jobs), "output_roles": sorted(OUTPUTS), "takes": 2, "first_comment": first["comment"], "frames": len(first_motion["poses"])}, ensure_ascii=False))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--real", action="store_true")
    ap.add_argument("--guard", type=Path, help="путь к when_free.ps1")
    ap.add_argument("--shots", type=Path)
    args = ap.parse_args()
    if args.real and os.name == "nt" and (not args.guard or not args.guard.is_file()):
        ap.error("на Windows для --real нужен --guard с путём к when_free.ps1")
    args.character = args.motion = None
    run(args, "bb-motion-ajian-", check)


if __name__ == "__main__":
    main()
