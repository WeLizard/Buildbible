"""The package of a thing (V-140, О2): files with roles, versions, whose they are, and one decision with the take."""
import asyncio
import json
import struct
import threading
import time
import wave

import pytest
from pydantic import BaseModel

from buildbible.onboarding import attention, changes, conveyor, jobs, packages
from buildbible.server.app import create_app
from conftest import owner_client
from synthetic_media import png_bytes, wav_bytes
from test_conveyor import game  # noqa: F401 - the fixture of a connected game project

AGENT = "agent:claude"
PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 512, 512) + b"\x08\x02\x00\x00\x00"


def _glb(path, size=(1.0, 2.0, 0.5), triangles=12, clip=None, bones=0, mark=""):
    """A glTF file with the numbers a reader sees; there is no geometry behind them."""
    doc = {"asset": {"version": "2.0", "generator": mark}, "scenes": [{"nodes": [0]}], "scene": 0,
           "nodes": [{"mesh": 0}] + [{} for _ in range(bones)],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
           "accessors": [{"count": 8, "componentType": 5126, "type": "VEC3", "min": [0, 0, 0], "max": list(size)},
                         {"count": triangles * 3, "componentType": 5123, "type": "SCALAR"}]}
    if bones:
        doc["skins"] = [{"joints": list(range(1, bones + 1))}]
    if clip:
        doc["accessors"].append({"count": 2, "componentType": 5126, "type": "SCALAR", "min": [0], "max": [clip]})
        doc["animations"] = [{"name": "walk", "channels": [{}], "samplers": [{"input": 2}]}]
    body = json.dumps(doc).encode()
    body += b" " * (-len(body) % 4)
    path.write_bytes(b"glTF" + struct.pack("<II", 2, 20 + len(body)) + struct.pack("<II", len(body), 0x4E4F534A) + body)


class _Params(BaseModel):
    mark: str = "a"
    engine: str = "fast"


@pytest.fixture
def made(game):  # noqa: F811
    """The game project with operations that make a model by a network, a tile by hand and a movement."""
    companion, pid = game
    product = changes.source_path(companion, "product")
    (product / "art").mkdir(exist_ok=True)
    (product / "art" / "photo.png").write_bytes(PNG)

    def model(inputs, params, out):
        _glb(out / "model.glb", mark=params.mark)
        _glb(out / "high_poly.glb", triangles=9000, mark=params.mark)
        return {"model": out / "model.glb", "high_poly": out / "high_poly.glb"}

    def tile(inputs, params, out):
        (out / "tile.png").write_bytes(PNG + params.mark.encode())
        (out / "repeat.png").write_bytes(PNG + b"r" + params.mark.encode())
        (out / "recipe.json").write_text("{}")
        return {"tile": out / "tile.png", "repeat": out / "repeat.png", "recipe": out / "recipe.json"}

    def motion(inputs, params, out):
        _glb(out / "motion.glb", clip=1.5, bones=3, mark=params.mark)
        return {"clip": out / "motion.glb"}

    before = dict(jobs.OPERATIONS)
    jobs.register(jobs.Operation("t-model", "Модель", [], _Params, model, ["model", "high_poly"], derives=True, ai=True,
                                 optional=["image"], roles={"model": "mesh", "high_poly": "mesh.high"}))
    jobs.register(jobs.Operation("t-tile", "Плитка", ["image"], _Params, tile, ["tile", "repeat", "recipe"], derives=True,
                                 roles={"tile": "maps.basecolor", "repeat": "preview"}))
    jobs.register(jobs.Operation("t-motion", "Движение", [], _Params, motion, ["clip"], derives=True, ai=True,
                                 optional=["character"], roles={"clip": "clip"}))
    yield companion, pid
    jobs.OPERATIONS.clear()
    jobs.OPERATIONS.update(before)


def _thing(companion, kind="prop", name="Ведро"):
    return conveyor.add_thing(companion, "owner", kind, name)["target"]


def _job(companion, op, inputs=None, by=AGENT, **params):
    done = jobs.start_job(companion, by, op, inputs or {}, params)
    assert done["status"] == "preview", done["error"]
    return done["id"]


def _save(companion, tid, step, *files, by="owner", **more):
    return packages.save(companion, by, tid, step, [{"from": f} if isinstance(f, str) else f for f in files], **more)


def _roles(companion, tid, number):
    return {f["role"]: f["file"] for f in packages.manifest(companion, tid, number)["files"]}


def test_the_catalog_of_roles_is_data_and_a_project_adds_its_own(game):  # noqa: F811
    companion, _ = game
    table = packages.roles(companion)
    assert packages.role_of(table, "mesh")["title"] == "Модель"
    assert packages.role_of(table, "maps.normal")["title"] == "Карта нормалей"
    assert packages.role_of(table, "maps.wetness")["title"] == "Карта wetness", "a part nobody named keeps its word"
    assert packages.role_of(table, "mesh.lod2")["title"] == "Упрощённая модель 2"
    assert packages.role_of(table, "maps.*") is None and packages.role_of(table, "nothing") is None
    assert {"maps.basecolor", "view.front", "clip"} <= {r["id"] for r in packages.role_choices(table)}
    own = companion / "packages" / "roles.json"
    own.parent.mkdir()
    own.write_text(json.dumps({"schema": packages.ROLES_SCHEMA, "roles": [
        {"id": "cut", "title": "Раскрой", "files": ["image"], "steps": ["textures"]}]}), encoding="utf-8")
    assert packages.role_of(packages.roles(companion), "cut")["title"] == "Раскрой"
    own.write_text(json.dumps({"schema": packages.ROLES_SCHEMA, "roles": [{"id": "Bad id", "title": "x"}]}), encoding="utf-8")
    with pytest.raises(conveyor.ConveyorError, match="id роли"):
        packages.roles(companion)


def test_a_model_becomes_the_package_of_a_thing_and_the_decision_on_the_take_is_the_decision_on_it(made):
    companion, _ = made
    tid = _thing(companion)
    job = _job(companion, "t-model")
    done = _save(companion, tid, "mesh", f"job:{job}/model", by=AGENT, text="Первая модель")
    data = packages.manifest(companion, tid, 1)
    one = data["files"][0]
    assert done["version"] == 1 and data["schema"] == "buildbible.package/1" and data["from"] is None
    assert (one["role"], one["file"], one["license"], one["ai"], one["job"], one["engine"]) == (
        "mesh", "vedro.glb", "своё", True, job, "fast"), "a network's result is the project's own and is marked"
    assert data["made_with"] == ["t-model"] and data["measures"] == {"triangles": 12, "size_m": [1.0, 2.0, 0.5]}
    assert one["of"] == "треугольников 12, 1 × 2 × 0,5 м"

    view = conveyor.thing(companion, tid)
    step = next(s for s in view["steps"] if s["id"] == "mesh")
    assert view["package"] is None and step["state"] == "wait" and step["takes"][-1]["package"] == 1
    assert step["takes"][-1]["files"] == [f"companion:packages/{tid}/v1/vedro.glb"]
    assert [i["target"] for i in attention.attention(companion)["items"] if i["kind"] == "conveyor_review"] == [f"{tid}/mesh"]

    with pytest.raises(PermissionError):
        conveyor.step_action(companion, AGENT, tid, "mesh", "accept", ref=done["take"])
    conveyor.step_action(companion, "owner", tid, "mesh", "accept", ref=done["take"])
    view = conveyor.thing(companion, tid)
    assert view["package"]["version"] == 1 and view["package"]["ai"] and not view["package"]["temporary"]
    assert packages.view(companion, tid)["versions"][0]["state"] == "acc"


def test_the_next_step_adds_to_the_approved_files_and_a_returned_take_leaves_them(made):
    companion, _ = made
    tid = _thing(companion)
    _save(companion, tid, "mesh", f"job:{_job(companion, 't-model')}/model", accept=True)
    image = jobs.import_asset(companion, "owner", "photo", "product", "art/photo.png")
    tile = _job(companion, "t-tile", {"image": f"photo@{image['sha']}"})
    done = _save(companion, tid, "textures", f"job:{tile}/tile", f"job:{tile}/repeat", origin="own")
    assert _roles(companion, tid, 2) == {"mesh": "vedro.glb", "maps.basecolor": "vedro_basecolor.png", "preview": "vedro_preview.png"}
    conveyor.step_action(companion, "owner", tid, "textures", "redo", "Слишком чисто", ref=done["take"])
    assert conveyor.thing(companion, tid)["package"]["version"] == 1

    tile = _job(companion, "t-tile", {"image": f"photo@{image['sha']}"}, mark="b")
    _save(companion, tid, "textures", f"job:{tile}/tile", accept=True)
    assert _roles(companion, tid, 3) == {"mesh": "vedro.glb", "maps.basecolor": "vedro_basecolor.png"}, \
        "the picture of the returned tile is not carried on"
    view = packages.view(companion, tid)
    assert [(v["version"], v["state"], v["kept"]) for v in view["versions"]] == [(3, "acc", True), (2, "rej", False), (1, "acc", True)]
    assert not view["versions"][0]["ai"] or [f["ai"] for f in view["versions"][0]["files"]] == [True, False]


def test_two_steps_at_once_accepting_one_does_not_lose_the_other(made):
    companion, _ = made
    tid = _thing(companion)
    model = _save(companion, tid, "mesh", f"job:{_job(companion, 't-model')}/model", by=AGENT)
    clip = _save(companion, tid, "joints", f"job:{_job(companion, 't-motion')}/clip", by=AGENT)
    assert _roles(companion, tid, 2) == {"clip": "vedro_clip.glb"}, "it does not lean on what is not approved"
    conveyor.step_action(companion, "owner", tid, "mesh", "accept", ref=model["take"])
    conveyor.step_action(companion, "owner", tid, "joints", "accept", ref=clip["take"])
    view = packages.view(companion, tid)
    assert view["current"] == 3 and _roles(companion, tid, 3) == {"mesh": "vedro.glb", "clip": "vedro_clip.glb"}
    top = packages.manifest(companion, tid, 3)
    assert top["merged"] == 2 and top["from"] == 1
    assert [(v["version"], v["state"], v.get("into")) for v in view["versions"]] == [(3, "acc", None), (2, "merged", 3), (1, "acc", None)]
    assert [(f["role"], f["new"]) for f in view["versions"][0]["files"]] == [("mesh", False), ("clip", True)]
    take = next(s for s in conveyor.thing(companion, tid)["steps"] if s["id"] == "joints")["takes"][-1]
    assert take["files"] == [f"companion:packages/{tid}/v3/vedro_clip.glb"] and not take.get("cleared"), "the accepted take shows its files"


def test_a_decision_that_does_not_go_through_leaves_no_version(made, monkeypatch):
    companion, _ = made
    tid = _thing(companion)
    model = _save(companion, tid, "mesh", f"job:{_job(companion, 't-model')}/model")
    clip = _save(companion, tid, "joints", f"job:{_job(companion, 't-motion')}/clip")
    conveyor.step_action(companion, "owner", tid, "mesh", "accept", ref=model["take"])
    with monkeypatch.context() as m:
        m.setattr(changes, "record_checked", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("журнал занят")))
        with pytest.raises(TimeoutError):
            conveyor.step_action(companion, "owner", tid, "joints", "accept", ref=clip["take"])
    assert packages.numbers(companion, tid) == [1, 2]
    job = _job(companion, "t-model", mark="z")
    with monkeypatch.context() as m:
        m.setattr(conveyor, "step_action", lambda *a, **k: (_ for _ in ()).throw(conveyor.ConveyorError("нет")))
        with pytest.raises(conveyor.ConveyorError):
            _save(companion, tid, "joints", f"job:{job}/model")
    assert packages.numbers(companion, tid) == [1, 2]


def test_what_was_changed_after_saving_is_not_accepted(made):
    companion, _ = made
    tid = _thing(companion)
    done = _save(companion, tid, "mesh", f"job:{_job(companion, 't-model')}/model")
    file = companion / "packages" / tid / "v1" / "vedro.glb"
    file.write_bytes(file.read_bytes() + b"    ")
    with pytest.raises(conveyor.ConveyorError, match="изменился после сохранения"):
        conveyor.step_action(companion, "owner", tid, "mesh", "accept", ref=done["take"])
    with pytest.raises(conveyor.ConveyorError, match="изменился"):
        packages.input_file(companion, packages.ref_to(tid, 1, "vedro.glb"))


def test_whose_a_file_is_must_be_said_once_and_a_strangers_file_needs_its_conditions(made):
    companion, _ = made
    tid = _thing(companion, "material", "Доски")
    image = jobs.import_asset(companion, "owner", "photo", "product", "art/photo.png")
    tile = _job(companion, "t-tile", {"image": f"photo@{image['sha']}"})
    asked = packages.plan(companion, [{"from": f"job:{tile}"}])
    assert [(f["role"], f["on"]) for f in asked["files"]] == [("maps.basecolor", True), ("preview", True)], "a report is not offered"
    assert [(r["name"], r["known"]) for r in asked["roots"]] == [("photo.png", None)] and not asked["files"][0]["ai"]
    with pytest.raises(conveyor.ConveyorError, match="чей файл photo.png"):
        _save(companion, tid, "tile", f"job:{tile}/tile")
    with pytest.raises(conveyor.ConveyorError, match="источник"):
        _save(companion, tid, "tile", f"job:{tile}/tile", origin="outside", license="CC0")
    _save(companion, tid, "tile", f"job:{tile}/tile", origin="outside", license="CC0", source="https://example.org/oak", accept=True)
    assert conveyor.thing(companion, tid)["package"]["licenses"] == [{"license": "CC0", "source": "https://example.org/oak"}]
    assert packages.plan(companion, [{"from": f"job:{tile}/tile"}])["roots"][0]["known"]["license"] == "CC0"
    again = _job(companion, "t-tile", {"image": f"photo@{image['sha']}"}, mark="b")
    _save(companion, tid, "tile", f"job:{again}/tile")
    assert packages.manifest(companion, tid, 2)["files"][0]["source"] == "https://example.org/oak", "not asked twice"
    with pytest.raises(conveyor.ConveyorError, match="чей файл"):
        (changes.source_path(companion, "product") / "art" / "other.png").write_bytes(PNG + b"o")
        _save(companion, tid, "maps", {"from": "product:art/other.png", "role": "maps.normal"})


def _tile_of_a_stranger(companion):
    """A material whose tile was cut from a stranger's picture."""
    tid = _thing(companion, "material", "Доски")
    image = jobs.import_asset(companion, "owner", "photo", "product", "art/photo.png")
    made = _job(companion, "t-tile", {"image": f"photo@{image['sha']}"})
    _save(companion, tid, "tile", f"job:{made}/tile", origin="outside",
          license="CC BY 4.0", source="https://example.org/oak", accept=True)
    return tid, image


def test_a_strangers_conditions_go_along_with_everything_made_of_his_file(made):
    companion, _ = made
    planks, image = _tile_of_a_stranger(companion)
    ref = packages.ref_to(planks, 1, packages.manifest(companion, planks, 1)["files"][0]["file"])
    want = [{"license": "CC BY 4.0", "source": "https://example.org/oak"}]
    cut = _job(companion, "t-tile", {"image": ref}, mark="b")          # a program changed it
    seen = _job(companion, "t-model", {"image": ref})                  # a network was shown it
    shown = _job(companion, "t-model", {"image": f"photo@{image['sha']}"}, mark="p")   # or his picture itself
    for step, files in (("textures", [f"job:{cut}/tile"]), ("textures", [ref]), ("mesh", [f"job:{seen}/model"]), ("mesh", [f"job:{shown}/model"])):
        tid = _thing(companion)
        assert packages.plan(companion, [{"from": files[0]}])["files"][0]["outside"] == want
        _save(companion, tid, step, *files, accept=True)
        assert conveyor.thing(companion, tid)["package"]["licenses"] == want, (step, files)


def test_a_file_named_by_its_place_is_the_same_source(made):
    """The pages of tools know what they show by the place it lies in: «В карточку вещи» sends just that."""
    companion, _ = made
    job = _job(companion, "t-tile", {"image": f"photo@{jobs.import_asset(companion, 'owner', 'photo', 'product', 'art/photo.png')['sha']}"})
    file, sha = jobs.job_state(companion, job)["outputs"]["tile"]["file"], jobs.asset_state(companion, "photo")["sha"]
    photo = jobs.asset_state(companion, "photo")["file"]
    for place, source in ((f"companion:jobs/{job}/{file}", f"job:{job}/tile"), (f"companion:{photo}", f"asset:photo@{sha}")):
        by_place, by_name = (packages.plan(companion, [{"from": ref}]) for ref in (place, source))
        assert by_place == by_name and by_place["files"], place
    tid = _thing(companion, "material", "Доски")
    _save(companion, tid, "tile", f"companion:jobs/{job}/{file}", origin="own")
    kept = packages.manifest(companion, tid, 1)["files"][0]
    assert kept["job"] == job
    again = packages.plan(companion, [{"from": f"companion:{packages.place(companion, tid, 1, kept['file']).removeprefix('companion:')}"}])
    assert again["files"][0]["sha"] == kept["sha256"] and again["needs"], "a file of a thing rests on that thing"
    for nowhere in ("companion:jobs/j-none/out/a.png", "companion:notes/a.png", f"companion:jobs/{job}/out/other.png"):
        with pytest.raises(ValueError):
            packages.plan(companion, [{"from": nowhere}])


def test_what_a_file_was_made_from_must_be_here_and_an_agent_is_asked_all_the_same(made):
    companion, _ = made
    tid = _thing(companion)
    product = changes.source_path(companion, "product")
    _glb(product / "art" / "own.glb", mark="by hand")
    job = _job(companion, "t-model")
    gone = {"from": "product:art/own.glb", "role": "mesh", "made_from": ["companion:jobs/no-such/out/a.glb"]}
    here = {**gone, "made_from": [f"job:{job}/model"]}
    assert [r["name"] for r in packages.plan(companion, [gone])["roots"]] == ["own.glb"], "nothing is known of it: the owner is asked"
    for row, by in ((gone, "owner"), (gone, AGENT), (here, AGENT)):
        with pytest.raises(conveyor.ConveyorError, match="чей файл own.glb"):
            _save(companion, tid, "mesh", row, by=by)
    _save(companion, tid, "mesh", here, by=AGENT, origin="own")
    one = packages.manifest(companion, tid, 1)["files"][0]
    assert one["ai"] and one["license"] == "своё"
    with pytest.raises(conveyor.ConveyorError, match="чей файл own.glb"):
        _save(companion, tid, "mesh", gone)  # the word of an agent is not the owner's answer
    _save(companion, tid, "mesh", here)
    assert packages.numbers(companion, tid) == [1], "the owner saves what the agent has handed in: it is the same package"


def test_a_model_that_keeps_its_parts_beside_itself_is_not_saved_without_them(made):
    companion, _ = made
    tid = _thing(companion)
    art = changes.source_path(companion, "product") / "art"
    (art / "parts.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": "parts.bin", "byteLength": 4}]}), encoding="utf-8")
    seen = packages.plan(companion, [{"from": "product:art/parts.gltf"}])["files"][0]
    assert "parts.bin" in seen["problem"] and not seen["on"]
    with pytest.raises(conveyor.ConveyorError, match="одним файлом"):
        _save(companion, tid, "mesh", {"from": "product:art/parts.gltf", "role": "mesh"}, origin="own")
    (art / "crate.obj").write_text("# made by hand\nmtllib crate.mtl\nv 0 0 0\n", encoding="utf-8")
    _save(companion, tid, "mesh", {"from": "product:art/crate.obj", "role": "mesh"}, origin="own")
    assert "crate.mtl" in packages.view(companion, tid)["versions"][0]["checks"][0]["text"]


def test_savings_at_once_wait_for_each_other_and_lose_nothing(made):
    companion, _ = made
    tid = _thing(companion, "sound", "Скрип")
    art, said = changes.source_path(companion, "product") / "art", []
    for i in range(6):
        with wave.open(str(art / f"p{i}.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(bytes(16000 + i * 2))

    def one(i):
        try:
            said.append(_save(companion, tid, "variant", {"from": f"product:art/p{i}.wav", "role": "sound", "label": f"п{i}"},
                              origin="own", accept=True)["problem"])
        except Exception as exc:  # noqa: BLE001 - the thread must tell it
            said.append(repr(exc))
    threads = [threading.Thread(target=one, args=(i,)) for i in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert said == [None] * 6
    top = packages.view(companion, tid)["versions"][0]
    assert top["version"] == 6 and top["kept"] and sorted(f["label"] for f in top["files"]) == [f"п{i}" for i in range(6)]
    for f in top["files"]:
        packages.input_file(companion, f["ref"])


def test_a_package_that_could_not_be_accepted_is_saved_and_the_same_button_ends_it(made, monkeypatch):
    companion, _ = made
    tid = _thing(companion)
    job, real = _job(companion, "t-model"), conveyor.step_action

    def busy(companion_, by, thing, step, action, *args, **more):
        if action == "accept":
            raise TimeoutError("журнал занят")
        return real(companion_, by, thing, step, action, *args, **more)
    with monkeypatch.context() as m:
        m.setattr(conveyor, "step_action", busy)
        done = _save(companion, tid, "mesh", f"job:{job}/model", accept=True)
    assert done["problem"] == "журнал занят" and done["thing"]["package"] is None and packages.numbers(companion, tid) == [1]
    again = _save(companion, tid, "mesh", f"job:{job}/model", accept=True)
    assert again["problem"] is None and again["version"] == 1 and again["thing"]["package"]["version"] == 1
    assert len(next(s for s in again["thing"]["steps"] if s["id"] == "mesh")["takes"]) == 1


def test_what_was_made_of_a_file_is_looked_at_again_when_that_file_is_replaced(made):
    companion, _ = made
    hero, run = _thing(companion, "character", "Герой"), _thing(companion, "action", "Бег")
    _save(companion, hero, "mesh", f"job:{_job(companion, 't-model')}/model", accept=True)
    job = _job(companion, "t-motion", {"character": packages.ref_to(hero, 1, "geroi.glb")})
    _save(companion, run, "motion", f"job:{job}/clip", accept=True)
    station = lambda: conveyor.thing(companion, run)["station"]  # noqa: E731
    _save(companion, hero, "rig", f"job:{_job(companion, 't-motion', mark='r')}/clip", accept=True)
    assert station() != "stale", "a file was added, the model is the same"
    _save(companion, hero, "mesh", f"job:{_job(companion, 't-model', mark='new')}/model", accept=True)
    use = conveyor.thing(companion, run)["uses"][0]
    assert station() == "stale" and (use["newer"], use["seen_package"], use["package"]) == ("package", 1, 3)
    assert [i["text"] for i in attention.attention(companion)["items"] if i["kind"] == "conveyor_stale"][0].endswith("(Герой, файлы версии 3)")
    conveyor.recheck(companion, run)
    assert station() != "stale"


def test_a_package_is_an_input_of_the_next_job_and_the_new_thing_rests_on_it(made):
    companion, _ = made
    hero = _thing(companion, "character", "Герой")
    _save(companion, hero, "mesh", f"job:{_job(companion, 't-model')}/model", accept=True)
    ref = packages.ref_to(hero, 1, "geroi.glb")
    job = _job(companion, "t-motion", {"character": ref})
    assert jobs.job_state(companion, job)["inputs"]["character"]["package"] == f"{hero}@1"
    run = _thing(companion, "action", "Бег")
    assert packages.plan(companion, [{"from": f"job:{job}"}])["needs"][0]["name"] == "Герой"
    _save(companion, run, "motion", f"job:{job}/clip", accept=True)
    assert packages.manifest(companion, run, 1)["needs"] == [f"{hero}@1"]
    assert [u["id"] for u in conveyor.thing(companion, run)["uses"]] == [hero]
    _save(companion, hero, "mesh", f"job:{_job(companion, 't-model', mark='new')}/model", accept=True)
    need = packages.view(companion, run)["versions"][0]["needs"][0]
    assert need["newer"] and need["now"] == 2
    listed = {(i["name"], i["version"], i["role"]) for i in packages.index(companion)}
    assert listed == {("Герой", 2, "mesh"), ("Бег", 1, "clip")}
    for bad in ("pack:t-00000000@1/a.glb", f"pack:{hero}@9/geroi.glb", f"pack:{hero}@1/../x", f"pack:{hero}"):
        with pytest.raises(ValueError):
            jobs.start_job(companion, "owner", "t-motion", {"character": bad}, {})


def test_a_file_corrected_by_hand_keeps_what_is_known_of_the_files_it_was_made_from(made):
    companion, _ = made
    hero = _thing(companion, "character", "Герой")
    _save(companion, hero, "mesh", f"job:{_job(companion, 't-model')}/model", accept=True)
    job = _job(companion, "t-motion", {"character": packages.ref_to(hero, 1, "geroi.glb")})
    kept = jobs.keep_output(companion, "owner", job, "clip", "run")
    product = changes.source_path(companion, "product")
    _glb(product / "art" / "fixed.glb", clip=1.5, bones=3, mark="by hand")
    fixed = jobs.import_asset(companion, "owner", "fixed", "product", "art/fixed.glb")
    alone = packages.plan(companion, [{"from": "asset:fixed"}])
    assert [r["name"] for r in alone["roots"]] == ["fixed.glb"] and not alone["files"][0]["ai"]
    source = {"from": f"asset:fixed@{fixed['sha']}", "made_from": [f"companion:{kept['file']}", f"companion:packages/{hero}/v1/geroi.glb"]}
    told = packages.plan(companion, [source])
    assert told["roots"] == [] and told["files"][0]["ai"] and [m["id"] for m in told["made_with"]] == ["t-motion"]
    run = _thing(companion, "action", "Бег")
    _save(companion, run, "motion", {**source, "role": "clip"})
    one = packages.manifest(companion, run, 1)["files"][0]
    assert one["ai"] and one["needs"] == [f"{hero}@1"] and one["license"] == "своё"
    with pytest.raises(conveyor.ConveyorError, match="откуда файл"):
        packages.plan(companion, [{"from": "asset:fixed", "made_from": ["companion:events/x.json"]}])


def test_a_job_started_for_a_thing_says_so_when_its_result_is_saved(made):
    companion, _ = made
    tid = _thing(companion)
    job = jobs.start_job(companion, "owner", "t-model", {}, {}, origin={"thing": tid})["id"]
    assert packages.plan(companion, [{"from": f"job:{job}"}])["for"] == tid
    assert packages.plan(companion, [{"from": f"job:{_job(companion, 't-model', mark='z')}"}])["for"] is None


def test_a_screen_that_works_with_assets_opens_a_file_of_a_package_once(made):
    companion, _ = made
    hero = _thing(companion, "character", "Герой")
    _save(companion, hero, "mesh", f"job:{_job(companion, 't-model')}/model", accept=True)
    path = f"packages/{hero}/v1/geroi.glb"
    asset = jobs.import_asset(companion, "owner", "hero", "companion", path)
    assert jobs.import_asset(companion, "owner", "hero-2", "companion", path)["asset"] == asset["asset"] == "hero"
    job = _job(companion, "t-motion", {"character": f"hero@{asset['sha']}"})
    assert [n["thing"] for n in packages.plan(companion, [{"from": f"job:{job}"}])["needs"]] == [hero], "it is still known where it is from"
    for other in ("packages/roles.json", f"packages/{hero}/v1/../../../events/x.glb", "jobs/x/out/a.glb"):
        with pytest.raises(ValueError):
            jobs.import_asset(companion, "owner", "x", "companion", other)


def test_no_more_versions_are_kept_than_are_needed_and_the_history_stays(made):
    companion, _ = made
    tid = _thing(companion)
    for mark in "abcde":
        _save(companion, tid, "mesh", f"job:{_job(companion, 't-model', mark=mark)}/model", accept=True)
    versions = packages.view(companion, tid)["versions"]
    assert [v["version"] for v in versions] == [5, 4, 3, 2, 1]
    assert [v["version"] for v in versions if v["kept"]] == [5, 4, 1], "now, the one before and the first"
    takes = next(s for s in conveyor.thing(companion, tid)["steps"] if s["id"] == "mesh")["takes"]
    assert [bool(t.get("cleared")) for t in takes] == [False, True, True, False, False]
    with pytest.raises(conveyor.ConveyorError, match="убраны"):
        packages.input_file(companion, packages.ref_to(tid, 2, "vedro.glb"))
    back = _save(companion, tid, "mesh", f"job:{_job(companion, 't-model', mark='f')}/model")
    kept = lambda: [v["version"] for v in packages.view(companion, tid)["versions"] if v["kept"]]  # noqa: E731
    assert kept() == [6, 5, 4, 1], "what waits for a decision is kept besides"
    conveyor.step_action(companion, "owner", tid, "mesh", "redo", "Нет", ref=back["take"])
    assert kept() == [5, 4, 1]


def test_the_program_warns_and_does_not_forbid(made):
    companion, _ = made
    tid = _thing(companion)
    from buildbible.onboarding import cards
    cards.set_field(companion, "owner", tid, "size", [0.3, 0.3, 0.3])
    model = _save(companion, tid, "mesh", f"job:{_job(companion, 't-model')}/model")
    check = packages.view(companion, tid)["versions"][0]["checks"][0]
    assert not check["ok"] and "2 м, а в карточке 0,3 м" in check["text"]
    conveyor.step_action(companion, "owner", tid, "mesh", "accept", ref=model["take"])
    cards.set_field(companion, "owner", tid, "size", [1, 0.5, 2])
    assert packages.view(companion, tid)["versions"][0]["checks"][0]["ok"], "the card was corrected"
    image = jobs.import_asset(companion, "owner", "photo", "product", "art/photo.png")
    tile = _job(companion, "t-tile", {"image": f"photo@{image['sha']}"})
    _save(companion, tid, "textures", f"job:{tile}/tile", origin="own", accept=True)
    _save(companion, tid, "mesh", f"job:{_job(companion, 't-model', mark='n')}/model", accept=True)
    texts = [c["text"] for c in packages.view(companion, tid)["versions"][0]["checks"] if not c["ok"]]
    assert len(texts) == 1 and "Карта цвета — из версии 2, а модель новее: версия 3" in texts[0]


def test_what_cannot_be_saved_is_refused_in_words(made):
    companion, _ = made
    tid = _thing(companion)
    job = _job(companion, "t-model")
    for files, more, words in (
            ([], {}, "нет файлов"),
            ([{"from": f"job:{job}/model", "role": "maps.normal"}], {}, "не подходит"),
            ([{"from": f"job:{job}/model", "role": "dragon"}], {}, "что это за файл"),
            ([f"job:{job}/model", {"from": f"job:{job}/high_poly", "role": "mesh"}], {}, "оставьте один"),
            (["file:C:/x.glb"], {}, "называют так")):
        with pytest.raises(ValueError, match=words):
            packages.save(companion, "owner", tid, "mesh", [f if isinstance(f, dict) else {"from": f} for f in files], **more)
    with pytest.raises(conveyor.ConveyorError, match="нет шага"):
        _save(companion, tid, "sing", f"job:{job}/model")
    broken = changes.source_path(companion, "product") / "art" / "broken.glb"
    broken.write_bytes(b"not a model at all")
    with pytest.raises(conveyor.ConveyorError, match="не открывается"):
        _save(companion, tid, "mesh", {"from": "product:art/broken.glb", "role": "mesh"}, origin="own")
    _save(companion, tid, "mesh", f"job:{job}/model", accept=True)
    with pytest.raises(conveyor.ConveyorError, match="уже закрыт"):
        _save(companion, tid, "mesh", f"job:{job}/high_poly", by=AGENT)
    with pytest.raises(PermissionError):
        _save(companion, tid, "mesh", f"job:{job}/model", by=AGENT, accept=True)
    assert packages.numbers(companion, tid) == [1]


def test_several_files_of_one_role_are_told_apart_and_replaced_by_name(made):
    companion, _ = made
    tid = _thing(companion, "sound", "Скрип")
    product = changes.source_path(companion, "product")
    for i in range(3):
        with wave.open(str(product / "art" / f"s{i}.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000), w.writeframes(bytes(16000 + i * 2))
    _save(companion, tid, "variant", *[{"from": f"product:art/s{i}.wav", "role": "sound"} for i in range(2)], origin="own", accept=True)
    files = packages.manifest(companion, tid, 1)["files"]
    assert [f["file"] for f in files] == ["skrip_2.wav", "skrip_sound.wav"] and files[0]["of"] == "1 с"
    _save(companion, tid, "variant", {"from": "product:art/s2.wav", "role": "sound", "label": "2"}, origin="own", temporary=True, accept=True)
    data = packages.manifest(companion, tid, 2)
    assert [(f["file"], f["since"]) for f in data["files"]] == [("skrip_2.wav", 2), ("skrip_sound.wav", 1)] and data["temporary"]


def test_a_second_file_without_a_name_stands_beside_the_first(made):
    companion, _ = made
    run = _thing(companion, "action", "Бег")
    jobs_ = [_job(companion, "t-motion", mark=m) for m in "abc"]
    for job in jobs_[:2]:
        _save(companion, run, "motion", f"job:{job}/clip", accept=True)
    names = lambda number: [(f["label"] if "label" in f else "", f["since"]) for f in packages.manifest(companion, run, number)["files"]]  # noqa: E731
    assert sorted(names(2)) == [("", 1), ("2", 2)], "the second movement does not push the first out"
    _save(companion, run, "motion", {"from": f"job:{jobs_[2]}/clip", "replace": True}, accept=True)
    assert sorted(names(3)) == [("", 3), ("2", 2)], "in the place of the unnamed one, when asked to"
    _save(companion, run, "motion", f"job:{jobs_[1]}/clip", accept=True)
    assert sorted(names(4)) == [("", 3), ("2", 4)], "the same file is not kept twice"


def test_the_studio_plans_saves_shows_and_the_owner_accepts(made):
    companion, pid = made
    tid = _thing(companion)
    job = _job(companion, "t-model")
    client = owner_client(create_app(db_path=companion.parent / "bb.db"))
    base = f"/api/connected/{pid}/conveyor"
    asked = client.post(f"{base}/packages/plan", json={"sources": [{"from": f"job:{job}"}]})
    assert asked.status_code == 200, asked.text
    assert [(f["role"], f["on"]) for f in asked.json()["files"]] == [("mesh", True), ("mesh.high", False)]
    done = client.post(f"{base}/things/{tid}/packages", json={"step": "mesh", "files": [{"from": f"job:{job}/model", "role": "mesh"}],
                                                              "accept": True})
    assert done.status_code == 201, done.text
    assert done.json()["thing"]["package"]["version"] == 1
    view = client.get(f"{base}/things/{tid}/packages").json()
    path = view["versions"][0]["files"][0]["path"]
    assert client.get(f"/api/connected/{pid}/file", params={"root": "companion", "path": path.removeprefix("companion:")}).status_code == 200
    assert client.get(f"{base}/packages").json()["files"][0]["ref"] == f"pack:{tid}@1/vedro.glb"
    assert client.post(f"{base}/things/{tid}/packages", json={"step": "mesh", "files": [{"from": "x"}]}).status_code == 409
    assert client.get(f"{base}/things/t-00000000/packages").status_code == 404


def test_the_sender_may_say_what_a_file_is(made):
    """The bench and the library of textures know their files better than a guess by the extension."""
    companion, _ = made
    tid = _thing(companion)
    seen = packages.plan(companion, [{"from": "product:art/photo.png", "role": "maps.normal", "label": "кора"},
                                     {"from": f"job:{_job(companion, 't-motion')}"}])["files"]
    assert [(f["role"], f["label"], f["made_with"]) for f in seen] == [("maps.normal", "кора", []), ("clip", "", ["t-motion"])]
    assert packages.plan(companion, [{"from": "product:art/photo.png", "role": "no-such"}])["files"][0]["role"] == "preview"
    _save(companion, tid, "mesh", f"job:{_job(companion, 't-model')}/model", accept=True)
    walk = _job(companion, "t-motion", {"character": f"pack:{tid}@1/vedro.glb"}, mark="w")
    assert packages.plan(companion, [{"from": f"job:{walk}"}])["files"][0]["needs"] == [tid], "each file tells what it rests on"


def test_files_dropped_together_are_laid_out_by_their_names(made):
    """What is dropped on the page of a thing: the names tell the places, a thing the character puts on has places of its own."""
    companion, _ = made
    product = changes.source_path(companion, "product")
    for n, name in enumerate(("cap_basecolor.png", "cap_normal.png", "cap_r.png", "cap_front.png", "IMG_0412.png")):
        (product / "art" / name).write_bytes(png_bytes(4, 4, lambda x, y, n=n: (n, x, y)))
    names = ["cap_basecolor.png", "cap_normal.png", "cap_r.png", "cap_front.png", "IMG_0412.png"]
    seen = packages.plan(companion, [{"from": f"product:art/{n}"} for n in names])["files"]
    assert [f["role"] for f in seen] == ["maps.basecolor", "maps.normal", "maps.roughness", "view.front", "preview"]
    assert [f["known"] for f in seen] == [True] * 4 + [False], "nothing tells what the last picture is: the window asks"
    assert all(len(f["sha"]) == 64 for f in seen), "the window tells a file the thing has already by its content"
    seen = packages.plan(companion, [{"from": f"product:art/{n}", "worn": "Кепка"} for n in [*names, names[0]]])["files"]
    assert [(f["role"], f["label"]) for f in seen][:4] == [("worn.basecolor", "Кепка"), ("worn.normal", "Кепка"), ("worn.roughness", "Кепка"), ("worn.concept", "Кепка")]
    tid = _thing(companion)
    save = lambda n, role, label: _save(companion, tid, "textures", {"from": f"product:art/{n}", "role": role, "label": label}, accept=True, origin="own")  # noqa: E731
    save(names[0], "worn.basecolor", "Кепка")
    save(names[1], "worn.basecolor", "Шарф")
    save(names[2], "worn.basecolor", "Кепка")
    kept = packages.manifest(companion, tid, 3)["files"]
    assert sorted(f["label"] for f in kept) == ["Кепка", "Шарф"], "a new colour of the cap takes the place of the old one and leaves the scarf alone"


def test_files_brought_one_by_one_add_up_until_he_decides(made):
    """Maps are dropped on a page one after another; each saving is a new variant, and the earlier ones must not vanish from it."""
    companion, _ = made
    product, tid = changes.source_path(companion, "product"), _thing(companion)
    for n in range(24):
        (product / "art" / f"m{n}.png").write_bytes(png_bytes(4, 4, lambda x, y, n=n: (n, x, y)))
    bring = lambda n, role, label="", **more: _save(companion, tid, "textures", {"from": f"product:art/m{n}.png", "role": role, "label": label}, origin="own", **more)["version"]  # noqa: E731
    held = lambda v: {(f["role"], f.get("label") or ""): f for f in packages.manifest(companion, tid, v)["files"]}  # noqa: E731
    bring(0, "maps.normal", temporary=True)
    two = held(bring(1, "maps.roughness", with_waiting=True))
    assert set(two) == {("maps.normal", ""), ("maps.roughness", "")}
    assert [two[k]["temporary"] for k in sorted(two)] == [True, False], "what was said of a file stays with it"
    three = held(bring(2, "maps.normal", with_waiting=True))
    assert len(three) == 2 and three[("maps.normal", "")]["sha256"] != two[("maps.normal", "")]["sha256"], "a new file takes the place of the old one"
    assert set(held(bring(3, "maps.metallic"))) == {("maps.metallic", "")}, "a new variant is whole by itself unless he asks to add"
    # Several of one kind stand side by side, a picture of how it looks goes with the newest.
    bring(4, "worn.basecolor", "Кепка", with_waiting=True)
    bring(5, "preview", with_waiting=True)
    last = held(bring(6, "worn.basecolor", "Шарф", with_waiting=True))
    assert set(last) == {("maps.metallic", ""), ("worn.basecolor", "Кепка"), ("worn.basecolor", "Шарф"), ("preview", "")}
    assert set(held(bring(6, "worn.basecolor", "Шарф", with_waiting=True))) == set(last), "the very same file is not kept twice"
    (product / "art" / "one.wav").write_bytes(wav_bytes())
    (product / "art" / "two.wav").write_bytes(wav_bytes(rate=8000))
    for name in ("one", "two"):
        more = _save(companion, tid, "textures", {"from": f"product:art/{name}.wav", "role": "sound"}, origin="own", with_waiting=True)["version"]
    assert {k for k in held(more) if k[0] == "sound"} == {("sound", ""), ("sound", "2")}, "one without a name stands beside the one that waits"
    # What he has returned or accepted does not wait any more.
    take = conveyor.thing(companion, tid)["steps"]
    waits = next(s for s in take if s["id"] == "textures")["takes"][-1]["id"]
    conveyor.step_action(companion, "owner", tid, "textures", "redo", "не то", ref=waits)
    assert set(held(bring(8, "maps.ao", with_waiting=True))) == {("maps.ao", "")}
    for n in range(9, 24, 5):
        many = [{"from": f"product:art/m{k}.png", "role": "worn.basecolor", "label": f"Вещь {k}"} for k in range(n, n + 5)]
        _save(companion, tid, "textures", *many, origin="own", with_waiting=True)
    more = [{"from": f"product:art/m{k}.png", "role": "worn.normal", "label": f"Вещь {k}"} for k in range(5)]
    with pytest.raises(conveyor.ConveyorError, match="сначала решите"):
        _save(companion, tid, "textures", *more, origin="own", with_waiting=True)


def test_what_the_thing_puts_on_does_not_speak_for_its_own_step(made):
    """A cap accepted on the step of the model is not the model of its owner: the step stands as it stood."""
    companion, _ = made
    product, hero = changes.source_path(companion, "product"), _thing(companion, "character", "Кот")
    for n, name in enumerate(("cap", "cap2", "cat", "bag")):
        _glb(product / f"art/{name}.glb", triangles=10 + n)
    cap = lambda name="cap", label="Кепка", step="mesh", **more: _save(  # noqa: E731
        companion, hero, step, {"from": f"product:art/{name}.glb", "role": "worn.mesh", "label": label}, origin="own", **more)
    step = lambda name="mesh": next(s for s in conveyor.thing(companion, hero)["steps"] if s["id"] == name)  # noqa: E731
    in_use = lambda: conveyor.thing(companion, hero)["package"]["version"]  # noqa: E731
    first = cap()
    assert step()["state"] == "wait" and [w["thing"] for w in conveyor.waiting(companion)] == [hero], "he decides on it as on anything else"
    conveyor.step_action(companion, "owner", hero, "mesh", "accept", ref=first["take"])
    assert (step()["state"], step()["decision"], in_use()) == ("no", None, 1), "the cap is accepted, the model of the cat is not begun"
    assert not conveyor.waiting(companion)
    # Sent back it calls for work, and the next one, accepted, leaves the step where it was before both.
    conveyor.step_action(companion, "owner", hero, "mesh", "redo", "козырёк криво", ref=cap("cap2")["take"])
    assert step()["state"] == "redo"
    assert cap("bag", "Рюкзак", accept=True)["problem"] is None and step()["state"] == "no"
    # With the model of the thing itself in the same take the step is decided by it.
    _save(companion, hero, "mesh", {"from": "product:art/cat.glb", "role": "mesh"}, origin="own")
    both = cap("cap2", with_waiting=True, accept=True)
    assert step()["state"] == "ok" and {f["role"] for f in packages.manifest(companion, hero, both["version"])["files"]} == {"mesh", "worn.mesh"}
    # A closed step stays closed, his decision and what was accepted there stay on the page.
    decided = step()["decision"]
    late = cap("cap", "Шарф")
    assert not [e for e in changes.read_events(companion) if e["kind"] == "step_reopened"]
    conveyor.step_action(companion, "owner", hero, "mesh", "accept", ref=late["take"])
    assert (step()["state"], step()["decision"], step()["takes"][-1]["package"], in_use()) == ("ok", decided, both["version"], late["version"])
    with pytest.raises(conveyor.ConveyorError, match="закрыт"):
        cap("bag", "Очки", by=AGENT)


def test_a_step_closed_by_the_files_of_the_project_stays_so_after_a_cap(made):
    companion, _ = made
    product, hero = changes.source_path(companion, "product"), _thing(companion, "character", "Кот")
    _glb(product / "art/cap.glb")
    conveyor.step_action(companion, conveyor.FILES_AUTHOR, hero, "textures", "submit", "по файлам", files=["art/photo.png"], untouched=True)
    steps = lambda: {s["id"]: s for s in conveyor.thing(companion, hero)["steps"]}  # noqa: E731
    assert (steps()["mesh"]["state"], steps()["textures"]["state"]) == ("made", "made")
    for step in ("mesh", "textures"):   # one is passed because the next one is, the other by a file of its own
        _save(companion, hero, step, {"from": "product:art/cap.glb", "role": "worn.mesh", "label": f"Кепка {step}"}, origin="own", accept=True)
    assert (steps()["mesh"]["state"], steps()["textures"]["state"]) == ("made", "made")
    assert steps()["textures"]["takes"][-1]["files"] == ["art/photo.png"], "his decision there is still to be on the files of the project"
    conveyor.step_action(companion, "owner", hero, "textures", "accept", ref=steps()["textures"]["takes"][-1]["id"])
    conveyor.step_action(companion, "owner", hero, "mesh", "accept")
    assert (steps()["mesh"]["state"], steps()["textures"]["state"]) == ("ok", "ok")


def test_a_kept_file_still_says_whose_it_is_and_which_way_its_relief_looks(made):
    companion, _ = made
    product, hero = changes.source_path(companion, "product"), _thing(companion, "character", "Кот")
    for name in ("a_normal_dx", "b_normal", "c"):
        (product / f"art/{name}.png").write_bytes(png_bytes(4, 4, lambda x, y, name=name: (len(name), x, y)))
    row = lambda name, role, label="": {"from": f"product:art/{name}.png", "role": role, "label": label}  # noqa: E731
    got = _save(companion, hero, "textures", row("a_normal_dx", "maps.normal"), row("a_normal_dx", "worn.normal", " Red  cap "), row("b_normal", "worn.normal", "Bag"), row("c", "worn.basecolor", "Red cap"), origin="own")
    files = {(f["role"], f.get("label", "")): f["file"] for f in packages.manifest(companion, hero, got["version"])["files"]}
    assert files == {("maps.normal", ""): "kot_normal_dx.png", ("worn.normal", "Red cap"): "kot_red_cap_normal_dx.png", ("worn.normal", "Bag"): "kot_bag_normal.png",
                     ("worn.basecolor", "Red cap"): "kot_red_cap_basecolor.png"}
    again = _save(companion, hero, "textures", {"from": f"pack:{hero}@1/kot_normal_dx.png", "role": "maps.normal"})
    assert _roles(companion, hero, again["version"])["maps.normal"] == "kot_normal_dx.png", "handed on, it says it still"
    with pytest.raises(conveyor.ConveyorError, match="впишите, что это за вещь"):
        _save(companion, hero, "textures", row("c", "worn.basecolor", "  "), origin="own")
    with pytest.raises(conveyor.ConveyorError, match="«Bag» одна"):
        _save(companion, hero, "textures", row("c", "worn.basecolor", "Bag"), row("b_normal", "worn.basecolor", "Bag"), origin="own")


def test_a_job_started_from_a_card_leads_back_to_it(made):
    companion, pid = made
    tid = _thing(companion)
    client = owner_client(create_app(db_path=companion.parent / "bb.db"))
    base = f"/api/connected/{pid}"
    started = client.post(f"{base}/jobs", json={"operation": "t-model", "inputs": {}, "params": {}, "thing": tid})
    assert started.status_code in (200, 201, 202), started.text
    job = started.json()["id"]
    for _ in range(200):
        if client.get(f"{base}/jobs/{job}").json()["finished"]:
            break
        time.sleep(0.05)
    asked = client.post(f"{base}/conveyor/packages/plan", json={"sources": [{"from": f"job:{job}"}]}).json()
    assert asked["for"] == tid
    refused = client.post(f"{base}/jobs", json={"operation": "t-model", "inputs": {}, "params": {}, "thing": "../x"})
    assert refused.status_code in (404, 409, 422), refused.text


def test_the_screens_are_told_what_each_tool_takes_and_makes(made):
    """«Открыть в…» and «Сделать инструментом» are built from this: no tool is named in the screens."""
    companion, _ = made
    before = dict(jobs.TOOLS)
    jobs.register_tool(jobs.Tool("t-shop", "Проба", "О пробе", ["t-model", "t-tile"], opens=("image",)))
    try:
        client = owner_client(create_app(db_path=companion.parent / "bb.db"))
        tool = next(t for t in client.get("/api/workbench/tools").json()["tools"] if t["id"] == "t-shop")
    finally:
        jobs.TOOLS.clear()
        jobs.TOOLS.update(before)
    assert tool["opens"] == ["image"]
    assert [(o["id"], o["inputs"], o["optional"], o["roles"]) for o in tool["offers"]] == [
        ("t-model", [], ["image"], {"model": "mesh", "high_poly": "mesh.high"}),
        ("t-tile", ["image"], [], {"tile": "maps.basecolor", "repeat": "preview"})]


def test_an_agent_hands_in_a_package_and_sees_it_among_the_things(made):
    from buildbible.onboarding.mcp_server import build_server
    companion, _ = made
    tid = _thing(companion)
    server = build_server(companion, "claude")

    def call(name, **given):
        result = asyncio.run(server.call_tool(name, given))
        content = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
        return "".join(getattr(c, "text", str(c)) for c in content)

    said = call("save_package", thing=tid, step="mesh", files=[{"from": f"job:{_job(companion, 't-model')}/model"}], text="Ведро")
    assert "vedro.glb" in said, said
    assert packages.view(companion, tid)["versions"][0]["state"] == "cur", "an agent hands in, the owner decides"
    assert f"pack:{tid}@1/vedro.glb" in call("thing_package")
    _save(companion, tid, "mesh", f"job:{_job(companion, 't-model', mark='z')}/model", accept=True)
    assert "package 2" in call("conveyor_state")
