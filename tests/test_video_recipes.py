"""Video recipes of «Анимация персонажа»: the prompt from the project's catalog and the source picture from the rig."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from buildbible.extensions.motion_studio import video_frame, video_recipes
from buildbible.extensions.workbench import motion
from buildbible.onboarding import jobs

SECTIONS = dict(
    identity="Animate the {SUBJECT} ({ACTORS}). {SHAPE_RULE}",
    layout="Canvas {RATIO}, {COUNT} panels: {PANELS}. Duration {DURATION} s.",
    synchrony="ONE SHARED performance in every panel.",
    camera_fixed="Fixed cameras.", camera_follow="Cameras follow the root.",
    start_transition="Settle within the first {SETTLE} seconds: {SETTLE_ACTION}",
    start_ready="Start in the working pose.",
    recipe_held_transition="Enter the held shape in {SETTLE} s.", recipe_held_ready="Already in the held shape.",
    recipe_header="Recipe (descriptions are content, not captions):",
    recipe_cycle="Play entry, hold and recovery.", recipe_held_loop="Stay in the shape.", recipe_recovery="Only recover.",
    recipe_held_audio="Small held sounds.", recipe_recovery_audio="Recovery sounds.",
    idle_end="End close to the start pose.", shape_rigid="Keep the shape rigid.", shape_elastic="Elastic shape allowed.",
    colours="Joint colours as the palette.", colours_elastic="Elastic colours.",
    audio_silent="No audio.", audio_actions="One action track: {ACTION_AUDIO}",
    voice_off="No voice.", voice_effort="Effort sounds only.", detail="Detail: {DETAIL}")


def _template(ident, **extra):
    row = dict(id=ident, title_ru=f"Движение {ident}", group="locomotion", default_duration_s=4,
               default_style="source_faithful", default_layout="side_front", scene="plain",
               motion_en=f"Motion of {ident}.", anatomy_en="Keep the limbs.", camera_motion="fixed_world",
               settle_en="lower the arms", audio_en="steps", allow_deformation=False,
               source_requirements=dict(actors=1, interaction_object=False, fixture=False))
    row.update(extra)
    return row


def _catalog():
    return dict(
        schema=video_recipes.SCHEMA, default_layout="side_front",
        layouts=[dict(id="side_front", title_ru="Сбоку и спереди", width=2048, height=1152, columns=2, rows=1, views=["side", "front"]),
                 dict(id="four_views", title_ru="Четыре вида", width=2048, height=2048, columns=2, rows=2,
                      views=["side", "front", "back", "top"])],
        styles=dict(source_faithful=dict(label_ru="Как в исходнике", prompt_en="Faithful style."),
                    slapstick=dict(label_ru="Слэпстик", prompt_en="Slapstick timing."),
                    deformation=dict(label_ru="Деформация", prompt_en="Elastic deformation.")),
        templates=[_template("M01", group="idle", motion_en="Perform the idle."), _template("M02"),
                   _template("M19", group="slapstick", default_duration_s=6)],
        scene_blocks=dict(plain="Plain grey scene."),
        guide_modes=[dict(id="generated_bones_and_joints", title_ru="Кости рисует генератор", capture_guide="off",
                          origin="video_generator", prompt_en="Draw coloured bones."),
                     dict(id="off", title_ru="Без разметки", capture_guide="off", origin="none", prompt_en="No overlay."),
                     dict(id="bones_and_joints", title_ru="По ригу", capture_guide="bones_and_joints",
                          origin="actual_rig_projection", prompt_en="Keep the drawn rig.")],
        defaults=dict(action="M01", layout="side_front", guide="generated_bones_and_joints", audio="actions",
                      voice="off", start="transition", idle="calm", recipe_mode="cycle"),
        groups=[dict(id="idle", title_ru="Покой"), dict(id="locomotion", title_ru="Передвижение"),
                dict(id="slapstick", title_ru="Слэпстик")],
        audio_modes=[dict(id="actions", title_ru="Звук действий"), dict(id="silent", title_ru="Без звука")],
        voice_modes=[dict(id="off", title_ru="Без голоса"), dict(id="effort", title_ru="Усилие")],
        start_modes=[dict(id="transition", title_ru="Плавно войти"), dict(id="ready", title_ru="Сразу")],
        recipe_modes=[dict(id="cycle", title_ru="Весь гэг"), dict(id="held_loop", title_ru="Idle в форме"),
                      dict(id="recovery", title_ru="Восстановление")],
        prompt_sections=SECTIONS,
        idle_variants=[dict(id="calm", title_ru="Спокойный", motion_en="Calm breathing.", audio_en="quiet",
                            state_motion_en="Breathe inside the shape.")],
        palette=[])


ATLAS = dict(families=[dict(id="squash", name_ru="Сплющивание")],
             entries=[dict(id="R-1", family_id="squash", family_ru="Сплющивание", kind="gag", name_ru="Лепёшка",
                           visual_result="flat as a pancake", entry_and_hold="falls flat", recovery="pops back")])


@pytest.fixture()
def product(tmp_path):
    root = tmp_path / "product"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "recipes.json").write_text(json.dumps(_catalog()), encoding="utf-8")
    (root / "docs" / "atlas.json").write_text(json.dumps(ATLAS), encoding="utf-8")
    return root


def test_default_recipe_is_two_strict_views_with_every_variable_filled(product):
    data = video_recipes.load(product, "docs/recipes.json")
    made = video_recipes.render(data, {"actionId": "M02"})
    assert "LEFT = strict orthographic SIDE PROFILE; RIGHT = strict orthographic FRONT" in made["prompt"]
    assert "Canvas 16:9, 2 panels" in made["prompt"] and "Motion of M02." in made["prompt"]
    assert "Settle within the first 0.8 seconds: lower the arms" in made["prompt"]
    assert "{" not in made["prompt"]
    assert made["settings"]["capture_guide"] == "off" and made["production"]["catalog_sha256"] == data["catalog_sha256"]


def test_listing_names_what_the_page_offers_without_the_wording(product):
    data = video_recipes.listing(video_recipes.load(product, "docs/recipes.json", "docs/atlas.json"))
    flags = {t["id"]: (t["uses_idle"], t["uses_recipe"]) for t in data["templates"]}
    assert flags == {"M01": (True, False), "M02": (False, False), "M19": (False, True)}
    assert data["atlas"]["status"] == "available" and data["atlas"]["entries"][0]["name_ru"] == "Лепёшка"
    assert "prompt_sections" not in data and "motion_en" not in data["templates"][0]


def test_a_recipe_from_the_atlas_and_its_phases(product):
    data = video_recipes.load(product, "docs/recipes.json", "docs/atlas.json")
    made = video_recipes.render(data, {"actionId": "M19", "recipeId": "R-1"})
    assert "Visual result: flat as a pancake" in made["prompt"] and "Recovery: pops back" in made["prompt"]
    assert made["production"]["recipe"]["path"] == "docs/atlas.json"
    with pytest.raises(video_recipes.PromptError, match="Сразу"):
        video_recipes.render(data, {"actionId": "M19", "recipeId": "R-1", "recipeMode": "recovery"})
    with pytest.raises(video_recipes.PromptError, match="Рецепт из атласа"):
        video_recipes.render(data, {"actionId": "M02", "recipeId": "R-1"})
    held = video_recipes.render(data, {"actionId": "M19", "recipeId": "R-1", "recipeMode": "held_loop"})
    assert held["settings"]["idle"] == "calm" and "Breathe inside the shape." in held["prompt"]


def test_wrong_choices_and_files_are_refused(product, tmp_path):
    data = video_recipes.load(product, "docs/recipes.json")
    for bad in ({"style": "deformation"}, {"audio": "silent", "voice": "effort"}, {"duration": 0.5},
                {"detail": "{{x}}"}, {"layoutId": "nowhere"}):
        with pytest.raises(video_recipes.PromptError):
            video_recipes.render(data, {"actionId": "M02", **bad})
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    for path in ("../outside.json", str(outside), "C:/Windows/win.ini"):
        with pytest.raises(video_recipes.PromptError, match="внутри проекта"):
            video_recipes.load(product, path)
    with pytest.raises(video_recipes.PromptError, match="не каталог"):
        video_recipes.load(product, "docs/atlas.json")
    broken = video_recipes.load(product, "docs/recipes.json", "docs/recipes.json")
    assert broken["slapstick"]["status"] == "unavailable"  # other actions stay usable
    with pytest.raises(video_recipes.PromptError, match="Неизвестные"):
        video_recipes.prompt_for(product, {"catalog": "docs/recipes.json", "options": {"shell": "x"}})


def test_the_workbench_reads_the_catalog_of_a_connected_project(product, tmp_path, monkeypatch):
    from buildbible.onboarding.adopt import adopt_project

    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("BUILDBIBLE_STATE_DIR", str(state))
    (product / "TASKS.md").write_text("- [ ] **T1 Видео.**\n", encoding="utf-8")
    result = adopt_project(product, tmp_path / "companion", db_path=state / "buildbible.db")
    project_id = result["project_id"] if isinstance(result, dict) else result.project_id
    before = {p: p.read_bytes() for p in product.rglob("*") if p.is_file()}
    listing = motion._run_tool_action("video_recipes", {"project": project_id, "catalog": "docs/recipes.json"}, state)
    assert [t["id"] for t in listing["templates"]] == ["M01", "M02", "M19"]
    made = motion._run_tool_action("video_recipe_prompt", {"project": project_id, "catalog": "docs/recipes.json",
                                                           "options": {"actionId": "M02", "layoutId": "four_views"}}, state)
    assert "TOP LEFT = strict orthographic SIDE PROFILE" in made["prompt"]
    assert {p: p.read_bytes() for p in product.rglob("*") if p.is_file()} == before  # nothing written into the project

    # an agent does not name the catalog: it is the one the owner chose on the screen
    with pytest.raises(ValueError, match="ещё не выбрал каталог"):
        motion._run_tool_action("video_recipes", {"project": project_id}, state)
    (product / "docs" / "pack.json").write_text(json.dumps({"videoRecipes": {"catalog": "docs/recipes.json", "atlas": "docs/atlas.json"}}), encoding="utf-8")
    jobs.import_asset(tmp_path / "companion", "owner", "motion-studio-pack", "product", "docs/pack.json")
    chosen = motion._run_tool_action("video_recipes", {"project": project_id}, state)
    assert chosen == motion._run_tool_action("video_recipes", {"project": project_id, "catalog": "docs/recipes.json", "atlas": "docs/atlas.json"}, state)
    assert len(chosen["templates"]) == 3


def test_frame_grid_follows_the_recipe_layout():
    grid = video_frame.panels(["side", "front", "back", "top"], 2, 2048, 2048)
    assert [(p["x"], p["y"], p["width"]) for p in grid] == [(0, 0, 1024), (1024, 0, 1024), (0, 1024, 1024), (1024, 1024, 1024)]
    for bad in ((["side", "nowhere"], 2, 2048, 1152), (["side", "front", "back"], 2, 2048, 1152), (["side", "front"], 2, 2047, 1152)):
        with pytest.raises(ValueError):
            video_frame.panels(*bad)


def test_shooting_glues_the_views_and_draws_the_rig_in_its_colours(tmp_path):
    from PIL import Image

    character = tmp_path / "hero.glb"
    character.write_bytes(b"glb")
    calls = []

    def fake_blender(argv, cwd, timeout):
        request = json.loads(Path(argv[-1]).read_text(encoding="utf-8"))
        calls.append(request)
        records = []
        for i, panel in enumerate(request["panels"]):
            Image.new("RGB", (panel["width"], panel["height"]), (200, 200, 200)).save(Path(request["output"]) / f"panel-{i}.png")
            records.append(dict(view=panel["view"], image=f"panel-{i}.png", ortho_scale=2.0, matrix_world=[],
                                joints=[dict(bone="Hips", chain="spine", x=100, y=100, in_frame=True)],
                                segments=[dict(chain="leftArm", bones=["LeftArm", "LeftForeArm"],
                                               a=dict(x=200, y=50, in_frame=True), b=dict(x=300, y=50, in_frame=True))]))
        Path(request["report"]).write_text(json.dumps(dict(state="completed", front="-Y", pose="rest", panels=records,
                                                           warnings=[])), encoding="utf-8")
        return type("R", (), {"code": 0, "output": "", "errors": ""})()

    out = tmp_path / "out"
    out.mkdir()
    found = video_frame.shoot(character, ["side", "front"], 2, 1024, 512, "bones_and_joints", 1.3, out, "blender",
                              run_program=fake_blender)
    assert calls[0]["panels"] == [dict(view="side", width=512, height=512), dict(view="front", width=512, height=512)]
    frame = Image.open(found["frame"]).convert("RGB")
    assert frame.size == (1024, 512)
    assert frame.getpixel((100, 100)) == (0xFF, 0xD6, 0x0A)          # a spine joint in the recipe palette
    assert frame.getpixel((250, 50)) == (0xFF, 0x3B, 0x30)           # a left-arm bone
    assert frame.getpixel((512, 300)) == video_frame.DIVIDER         # the divider between the panels
    assert Image.open(found["clean"]).convert("RGB").getpixel((100, 100)) == (200, 200, 200)
    report = json.loads(found["report"].read_text(encoding="utf-8"))
    assert report["guide_origin"] == "actual_rig_projection" and report["front"] == "-Y"
    assert not (out / "_work").exists()


def test_a_failed_shot_says_why(tmp_path):
    character = tmp_path / "hero.glb"
    character.write_bytes(b"glb")

    def fake_blender(argv, cwd, timeout):
        request = json.loads(Path(argv[-1]).read_text(encoding="utf-8"))
        Path(request["report"]).write_text(json.dumps(dict(state="failed", reason="В модели нет видимой геометрии")),
                                           encoding="utf-8")
        return type("R", (), {"code": 1, "output": "", "errors": ""})()

    with pytest.raises(ValueError, match="нет видимой геометрии"):
        video_frame.shoot(character, ["side", "front"], 2, 1024, 512, "off", 1.3, tmp_path, "blender", run_program=fake_blender)


def test_the_frame_operation_is_part_of_the_motion_workbench():
    motion.configure(None)
    assert motion.VIDEO_FRAME in jobs.TOOLS["motion-studio"].operations
    op = jobs.OPERATIONS[motion.VIDEO_FRAME]
    assert op.inputs == ["character"] and op.derives is True and op.gpu is True
    with pytest.raises(Exception):
        motion.VideoFrameParams(views="side;rm -rf")


def test_a_complete_prompt_skips_the_engines_framing():
    from buildbible.extensions.comfy_workflow import executor

    settings = {"prompt_prefix": "A young woman from the first frame.", "prompt_suffix": "Her whole body stays in frame."}
    assert executor.compose_prompt("Run.", settings, []) == "A young woman from the first frame. Run. Her whole body stays in frame."
    assert executor.compose_prompt("Animate the exact game character.", settings, [], own_framing=True) == \
        "Animate the exact game character."
