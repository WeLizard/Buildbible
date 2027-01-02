"""«Эффекты» (V-145, V-168) without a page: files are read, the library is kept, an effect is packed for the engine, an agent has its own way.
The page and the formulas: tests/test_effects_page.mjs; both are held to one list of files, tests/effects_cases.json."""
import copy
import hashlib
import io
import json
import re
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from buildbible.extensions.effects import bundle, check, store
from buildbible.extensions.workbench import effects
from buildbible.onboarding import jobs, tool_guides
from buildbible.onboarding.adopt import adopt_project
from buildbible.server.app import create_app
from conftest import owner_client
from effects_project import DUST, HOME, KNOCK, bundle_bytes, picture, project_files
from test_conveyor import _product

CASES = json.loads((Path(__file__).parent / "effects_cases.json").read_text(encoding="utf-8"))
RECIPE = f"recipe:{HOME}:Knock"
MINE = {"schema": "buildbible.vfx/1.4", "duration": 0.5, "layers": [{"id": "dust", "asset": "", "renderMode": "burst3d", "end": 0.5}]}


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.delenv("BUILDBIBLE_TRACKS_DIR", raising=False)
    companion, product = tmp_path / "companion", _product(tmp_path)
    for rel, data in project_files().items():
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(data)
    pid = adopt_project(product, companion, db_path=tmp_path / "buildbible.db")["project_id"]
    jobs.load_operations(tmp_path)
    store._WALKS.clear()

    class Shop:
        state = tmp_path

        def act(self, action, **payload):
            return jobs.tool_action(effects.TOOL, action, {"project": pid, **payload}, tmp_path)

        def agent(self, action, name_of_agent="scout", **payload):
            return json.loads(tool_guides.use(companion, name_of_agent, effects.TOOL, action, payload, tmp_path))

        def picture(self, name="spark", data=None, ending="png"):
            jobs.add_asset_bytes(companion, "owner", name, f"{name}.{ending}", data or picture((16, 16), (255, 200, 80)))
            return self.act("add_picture", asset=name, title="Искра", modes=["burst3d", "no-such"])

    yield (one := Shop())
    assert one is not None
    store._WALKS.clear()
    jobs.load_operations(None)


def _files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file() and ".git" not in p.parts}


# ---------- the file of an effect ----------

def test_files_of_every_version_are_read_and_broken_ones_are_told_apart():
    for case in CASES["good"]:
        before = copy.deepcopy(case["source"])
        got = check.read(case["source"])
        assert got == case["want"] == check.read(got), case["name"]
        assert case["source"] == before, "the file itself stays as it was"
        assert check.read(check.lean(got)) == got, "what goes without saying comes back"
        assert check.same(case["source"], got)
    for case in CASES["versions"]:
        one = check.read({"schema": "sample.vfx/1.5", "duration": 1, **case.get("effect", {}), "layers": [{"id": "one", "asset": "", "end": 1, **case["layer"]}]})
        assert one["schema"] == f"sample.vfx/1.{case['version']}", case["name"]
    for case in CASES["bad"]:
        with pytest.raises(ValueError) as said:
            check.read(case["source"])
        assert case["says"] in str(said.value), case["name"]
    for number in (float("nan"), float("inf")):
        with pytest.raises(ValueError, match="нужно число"):
            check.read({**MINE, "layers": [{**MINE["layers"][0], "gravity": number}]})


def test_particle_nodes_storage_and_rejection(shop):
    flow = {"version": 1, "output": "w", "nodes": [
        {"id": "w", "type": "wind", "from": "source", "drive": "c", "enabled": True, "params": {"x": 1, "y": 2, "z": 3}},
        {"id": "c", "type": "curve", "drive": "life", "enabled": True, "params": {"start": 0, "mid": 1, "end": 0}}]}
    effect = copy.deepcopy(MINE)
    effect["layers"][0]["flow"] = flow
    added = shop.agent("save", effect=effect, title="Проверка графа", name="graphwind")
    opened = shop.act("open", key="own:" + added["id"])["effect"]
    assert opened["layers"][0]["flow"] == flow
    assert check.same(effect, opened) and not check.same(effect, MINE)
    for i, patch in [(0, {"from": "w"}), (0, {"from": "c"}), (1, {"drive": "c"}), (1, {"drive": "w"}),
                     (1, {"type": "unknown"}), (0, {"enabled": 1}), (1, {"id": "w"}), (1, {"id": "sink"}),
                     (0, {"params": {"x": 22, "y": 1, "z": 1}}), (0, {"extra": True})]:
        bad = copy.deepcopy(effect)
        bad["layers"][0]["flow"]["nodes"][i].update(patch)
        with pytest.raises(ValueError):
            check.read(bad)
    with pytest.raises(ValueError):
        shop.act("save", effect=bad, title="Неверный граф", name="broken")


def test_project_template_graph_roundtrip_and_save_copy(shop):
    link = {"from": "dust", "to": "late", "edge": "end", "delay": 0.1}
    pixel = {"palette": "ice", "height": 64}
    effect = {**MINE, "duration": 2, "layers": [*MINE["layers"], dict(MINE["layers"][0], id="late")],
              "cues": [link], "stage": {"pixel": pixel}}
    info = {"source_id": "product", "about": "Две волны", "at": 0.7}
    added = shop.agent("save", effect=effect, title="Волны", name="waves", recipe=info)
    assert added["key"] == "template:" + added["id"]
    assert shop.agent("library", q="Волны")["recipes"][0]["source_id"] == "product"
    with pytest.raises(ValueError):
        shop.act("open", key="own:" + added["id"])
    library = shop.act("library")
    template = next(row for row in library["recipes"] if row["title"] == "Волны")
    assert template["source_id"] == "product" and template["key"] == "template:" + added["id"]
    opened = shop.act("open", key=template["key"])
    assert "id" not in opened and opened["effect"]["layers"][1]["start"] == pytest.approx(0.6)
    assert opened["effect"]["stage"]["pixel"] == pixel
    opened["effect"]["stage"]["pixel"]["palette"] = "ash"
    copy = shop.act("save", effect=opened["effect"], title="Изменённый", name="other")
    assert copy["id"] != added["id"]
    assert shop.act("open", key=template["key"])["effect"]["stage"]["pixel"]["palette"] == "ice"
    with pytest.raises(ValueError):
        shop.act("save", effect=effect, title="Подмена", id=added["id"], base=1)
    with pytest.raises(ValueError, match="отдельный рецепт"):
        shop.act("save", effect=effect, title="Был эффектом", id=copy["id"], base=1, recipe=info)
    newer = shop.act("save", effect=opened["effect"], title="Волны", name="waves", id=added["id"], base=1, recipe=dict(info, about="Три волны"))
    assert (newer["version"], newer["key"]) == (2, template["key"]), "said in so many words, it is the next version of the template"
    again = shop.act("open", key=template["key"])
    assert (again["effect"]["stage"]["pixel"]["palette"], again["recipe_version"]) == ("ash", 2)
    assert next(row for row in shop.act("library")["recipes"] if row["title"] == "Волны")["about"] == "Три волны"
    with pytest.raises(jobs.Conflict):
        shop.act("save", effect=effect, title="Волны", id=added["id"], base=1, recipe=info)
    with pytest.raises(ValueError):
        shop.act("save", effect=effect, title="Нет", recipe=dict(info, source_id="missing"))
    for links in ([link, dict(link, to="dust", **{"from": "late"})], [link, link],
                  [dict(link, to="missing")], [dict(link, delay=3)], [dict(link, delay=-3)]):
        with pytest.raises(ValueError):
            check.read(dict(effect, cues=links))
    with pytest.raises(ValueError):
        check.read(dict(effect, stage={"pixel": {"palette": "invalid", "height": 32}}))


def test_the_general_recipes_are_whole_and_need_no_picture():
    told = json.loads(store.BUILTIN.read_text(encoding="utf-8"))
    ready = store.recipes(store.BUILTIN)
    assert len(ready["recipes"]) == len(told["recipes"]) > 40, "none is lost by its name"
    for one in ready["recipes"]:
        effect = check.read(one["effect"])
        assert check.family_of(effect["schema"]) == check.OWN_FAMILY and not any(layer["asset"] for layer in effect["layers"]), one["id"]
        assert check.read(check.lean(effect)) == effect
        assert one["title"] and one["about"] and one["action"] in ready["actions"] and set(one["materials"]) <= set(ready["materials"]), one["id"]
        assert set(one["surface"]) <= {layer["id"] for layer in effect["layers"]}, one["id"]


def test_two_effects_are_alike_by_what_is_seen():
    one = check.read(KNOCK)
    renamed = {**one, "name": "Other", "stage": {"background": "dark"}}
    assert check.same(one, renamed)
    moved = copy.deepcopy(one)
    moved["layers"][0]["xStart"] += 0.000001
    assert check.same(one, moved)
    moved["layers"][0]["xStart"] += 0.01
    assert not check.same(one, moved)
    assert not check.same(one, {**one, "unity": {"unitsPerStageUnit": 0.5}})


# ---------- what the project has ----------

def test_the_library_finds_what_the_project_has(shop):
    got = shop.act("library")
    assert [(f["title"], f["home"], f["packed"]) for f in got["files"]] == [("StepDust", HOME, "engine/Imported/StepDust.samplevfx")]
    knock = next(r for r in got["recipes"] if r["id"] == "Knock")
    assert (knock["home"], knock["title"], knock["at"], knock["materials"]) == (HOME, "Стук в дверь", 0.2, ["oak"])
    assert got["actions"]["knock"] == "Стук" and got["materials"]["oak"] == "Дуб"
    assert sum(r["home"] == "" for r in got["recipes"]) > 40, "the general ones stand beside"
    assert {p["path"]: p["modes"][0] for p in got["pictures"] if p["root"] != "bb-catalog"} == {"dust/puff_01.png": "burst3d", "flash.webp": "billboard", "star_gold.png": "orbit3d"}
    assert [p["root"] == "bb-catalog" for p in got["pictures"]].index(True) == 3, "the pictures of the project go before the common set"
    assert got["engine"] == {"family": "sample", "suffix": ".samplevfx"}, "the engine of this project is told by what it already has"
    assert got["own"] == [] and got["roots"] is None


def test_an_effect_opens_from_a_file_a_recipe_and_the_general_list(shop, tmp_path):
    before = _files(tmp_path / "product")
    dust = shop.act("open", key=f"file:{HOME}/projects/StepDust.vfx.json")
    assert (dust["title"], dust["home"], dust["packed"]) == ("StepDust", HOME, {"path": "engine/Imported/StepDust.samplevfx", "same": True})
    assert dust["effect"] == check.read(DUST)
    knock = shop.act("open", key=RECIPE)
    assert (knock["title"], knock["recipe"], knock["surface"], knock["at"]) == ("Стук в дверь", "Knock", ["stain"], 0.2)
    general = next(r for r in shop.act("library")["recipes"] if r["home"] == "")
    assert shop.act("open", key=general["key"])["home"] == ""
    # The engine holds another state of the effect: that is said.
    (tmp_path / "product/engine/Imported/StepDust.samplevfx").write_bytes(bundle_bytes({**DUST, "duration": 0.7}))
    assert shop.act("open", key=f"file:{HOME}/projects/StepDust.vfx.json")["packed"]["same"] is False
    (tmp_path / "product/engine/Imported/StepDust.samplevfx").write_bytes(b"not a zip")
    assert shop.act("open", key=f"file:{HOME}/projects/StepDust.vfx.json")["packed"]["same"] is False
    before.pop("engine/Imported/StepDust.samplevfx"), (now := _files(tmp_path / "product")).pop("engine/Imported/StepDust.samplevfx")
    assert now == before, "the project is only read"


@pytest.mark.parametrize("key", ["file:../secret.vfx.json", "file:AGENTS.md", "file:C:/x.vfx.json", f"file:{HOME}/projects/None.vfx.json", "recipe::NoSuch", "recipe:elsewhere:Knock", "own:none", "own:../x", "own:", "", None, "what"])
def test_nothing_else_can_be_opened(shop, key):
    with pytest.raises((ValueError, FileNotFoundError)):
        shop.act("open", key=key)


def test_the_owner_says_where_to_look(shop):
    assert [f["title"] for f in shop.act("roots", roots=["engine"])["files"]] == []
    assert shop.act("library")["roots"] == ["engine"]
    assert [f["title"] for f in shop.act("roots", roots=[HOME, HOME])["files"]] == ["StepDust"]
    for wrong in ([], ["no/such"], ["../out"], "engine", [f"f{i}" for i in range(13)]):
        with pytest.raises(ValueError):
            shop.act("roots", roots=wrong)
    assert shop.act("library")["roots"] == [HOME], "a refusal changes nothing"
    assert shop.act("roots", roots=None)["roots"] is None


# ---------- what is made here ----------

def test_versions_are_kept_and_the_oldest_goes(shop, tmp_path):
    first = shop.act("save", title="Стук  мой", effect=KNOCK, home=HOME, **{"from": RECIPE})
    assert (first["title"], first["version"], first["name"]) == ("Стук мой", 1, "stuk_moi") and first["id"] == "stuk_moi"
    for number in (2, 3, 4):
        longer = {**KNOCK, "duration": 0.8 + number / 10}
        assert shop.act("save", id=first["id"], base=number - 1, title="Стук мой", effect=longer, home=HOME)["version"] == number
    got = shop.act("open", key=first["key"])
    assert (got["version"], [v["v"] for v in got["versions"]], got["from"], got["home"]) == (4, [4, 3, 2], RECIPE, HOME)
    assert got["effect"]["schema"] == "sample.vfx/1.4" and got["effect"]["name"] == "stuk_moi"
    assert shop.act("open", key=first["key"], version=2)["effect"]["duration"] == 1.0
    with pytest.raises(ValueError, match="версии"):
        shop.act("open", key=first["key"], version=1)
    assert sorted(p.name for p in (tmp_path / "companion/effects" / first["id"]).iterdir()) == ["v2.vfx.json", "v3.vfx.json", "v4.vfx.json"]
    assert shop.act("save", title="Стук мой", effect=KNOCK, home=HOME)["id"] == "stuk_moi-2", "a new one never lands on the old"


def test_a_version_saved_meanwhile_is_not_written_over(shop):
    one = shop.act("save", title="Пыль", effect=MINE)
    shop.act("save", id=one["id"], base=1, title="Пыль", effect=MINE)
    for base in (1, None, "2", 7):
        with pytest.raises(jobs.Conflict, match="версия 2"):
            shop.act("save", id=one["id"], base=base, title="Пыль", effect=MINE)
    shop.act("remove", id=one["id"])
    with pytest.raises(jobs.Conflict, match="убрали"):
        shop.act("save", id=one["id"], base=2, title="Пыль", effect=MINE)


def test_what_cannot_be_saved(shop):
    pictured = {**MINE, "layers": [{"id": "a", "asset": "none.png", "end": 0.4}]}
    for words, asked in (("Назови", {"title": " "}), ("80 знаков", {"title": "я" * 81}), ("латинские", {"name": "имя"}), ("латинские", {"name": "../x"}), ("уже нет", {"home": "elsewhere"}),
                         ("Нет картинок: none.png", {"effect": pictured}), ("Нет картинок", {"effect": pictured, "home": HOME}), ("не файл эффекта", {"effect": None}), ("уже нет", {"id": "none", "base": 1})):
        with pytest.raises(ValueError, match=words):
            shop.act("save", **{"title": "Пыль", "effect": MINE, **asked})
    assert shop.act("library")["own"] == []


def test_a_removed_effect_comes_back_for_a_month(shop, tmp_path):
    one, other = shop.act("save", title="Пыль", effect=MINE), shop.act("save", title="Дым", effect=MINE)
    shop.act("remove", id=one["id"])
    assert [e["id"] for e in shop.act("library")["own"]] == [other["id"]]
    with pytest.raises(ValueError, match="уже нет"):
        shop.act("remove", id=one["id"])
    shop.act("restore", id=one["id"])
    assert len(shop.act("library")["own"]) == 2 and shop.act("open", key=one["key"])["version"] == 1
    for nothing in (one["id"], "none", None, ["x"]):
        with pytest.raises(ValueError, match="нечего"):
            shop.act("restore", id=nothing)
    shop.act("remove", id=one["id"])
    book = tmp_path / "companion/effects/library.json"
    told = json.loads(book.read_text(encoding="utf-8"))
    told["own"][one["id"]]["gone"] = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat(timespec="seconds")
    book.write_text(json.dumps(told), encoding="utf-8")
    shop.act("remove", id=other["id"])
    assert not (tmp_path / "companion/effects" / one["id"]).exists() and (tmp_path / "companion/effects" / other["id"]).is_dir()


def test_a_broken_library_is_said_and_not_written_over(shop, tmp_path):
    book = tmp_path / "companion/effects/library.json"
    book.parent.mkdir(parents=True, exist_ok=True)
    for text in ("{", "[]", '{"own": [1]}', '{"own": {"a": {"versions": []}}}', '{"pictures": {"a": 1}}'):
        book.write_text(text, encoding="utf-8")
        for asked in (lambda: shop.act("library"), lambda: shop.act("save", title="Пыль", effect=MINE)):
            with pytest.raises(ValueError, match="повреждён"):
                asked()
        assert book.read_text(encoding="utf-8") == text


def test_own_pictures(shop):
    added = shop.picture()
    assert (added["path"], added["name"], added["modes"]) == ("bb/spark.png", "Искра", ["burst3d"])
    mine = {**MINE, "layers": [{"id": "a", "asset": "bb/spark.png", "end": 0.4}]}
    kept = shop.act("save", title="Искры", effect=mine)
    shop.act("remove_picture", asset="spark")
    assert next(p for p in shop.act("library")["pictures"] if p["path"] == "bb/spark.png")["gone"] is True
    assert shop.act("save", id=kept["id"], base=1, title="Искры", effect=mine)["version"] == 2, "an effect made of it still lives"
    for wrong in ("none", None, "../x", ["spark"]):
        with pytest.raises(ValueError):
            shop.act("add_picture", asset=wrong)
        with pytest.raises(ValueError):
            shop.act("remove_picture", asset=wrong)
    with pytest.raises(ValueError, match="PNG или WebP"):
        shop.picture("words", b"text", "txt")


def test_damaged_files_do_not_close_the_library(shop, tmp_path):
    whole = shop.act("library")
    folder = tmp_path / "product" / HOME
    broken = {"schema": "sample.vfx-recipes/1.0", "actions": [1], "materials": 7}
    for n, recipes in enumerate((5, {"a": 1}, [1, None, {"id": "x"}, {"id": 5, "project": KNOCK}, {"id": "Odd", "materials": 5, "surface": 3, "preview": 4, "at": "later", "project": KNOCK}])):
        (folder / f"recipes-{n}.json").write_text(json.dumps({**broken, "recipes": recipes}), encoding="utf-8")
    (folder / "recipes-nan.json").write_text('{"schema": "sample.vfx-recipes/1.0", "recipes": [{"id": "Nan", "at": NaN, "project": {}}]}', encoding="utf-8")
    (folder / "recipes-inf.json").write_text('{"schema": "sample.vfx-recipes/1.0", "recipes": [{"id": "Inf", "at": 1e999, "project": {}}]}', encoding="utf-8")
    (folder / "projects/Nan.vfx.json").write_text('{"schema": "sample.vfx/1.4", "layers": [], "duration": NaN}', encoding="utf-8")
    packed = bytearray(bundle_bytes())
    at = packed.index(b"project.vfx.json") + len("project.vfx.json")
    packed[at:at + 40] = b"\xff" * 40
    for name in ("AAA.samplevfx", "Knock.samplevfx"):  # the first one is asked how this engine wants its effects
        (tmp_path / "product/engine/Imported" / name).write_bytes(packed)
    store._WALKS.clear()
    got = shop.act("library")
    json.dumps(got, allow_nan=False)
    odd = next(r for r in got["recipes"] if r["id"] == "Odd")
    assert (odd["materials"], odd["at"]) == ([], 0.25)
    assert {r["id"] for r in got["recipes"]} == {r["id"] for r in whole["recipes"]} | {"Odd"}
    assert got["pictures"] == whole["pictures"] and got["engine"] == whole["engine"]
    assert shop.act("open", key=RECIPE)["packed"] == {"path": "engine/Imported/Knock.samplevfx", "same": False}
    with pytest.raises(ValueError):
        shop.act("open", key=f"file:{HOME}/projects/Nan.vfx.json")


def test_compressed_damage_is_no_bundle(tmp_path):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("bundle.json", json.dumps({"projectFile": "project.vfx.json", "words": "пыль " * 400}))
    data = bytearray(out.getvalue())
    at = data.index(b"bundle.json") + len("bundle.json")
    data[at:at + 12] = b"\xff" * 12
    (tmp_path / "a.samplevfx").write_bytes(data)
    assert store._packed(tmp_path / "a.samplevfx") is None


def test_files_of_the_engine_itself_are_no_bundles(shop, tmp_path):
    graph = tmp_path / "product/engine/Graphs/Knock.vfx"
    graph.parent.mkdir(parents=True)
    graph.write_text("%YAML 1.1\n--- !u!114\nMonoBehaviour:\n", encoding="utf-8")
    store._WALKS.clear()
    assert "packed" not in next(r for r in shop.act("library")["recipes"] if r["id"] == "Knock")
    assert "packed" not in shop.act("open", key=RECIPE)


def test_an_effect_in_the_root_does_not_take_every_picture_of_the_project(shop, tmp_path):
    product = tmp_path / "product"
    for rel in ("near.png", "art/spark.png", "node_modules/x/logo.png", "docs/shot.png"):
        (product / rel).parent.mkdir(parents=True, exist_ok=True)
        (product / rel).write_bytes(picture((8, 8), (1, 2, 3)))
    layers = [{"id": "a", "asset": "art/spark.png", "end": 0.4}, {"id": "b", "asset": "art/lost.png", "end": 0.4}, 5]
    (product / "a.vfx.json").write_text(json.dumps({**MINE, "layers": layers}), encoding="utf-8")
    store._WALKS.clear()
    assert {p["path"]: p["file"] for p in shop.act("library")["pictures"] if p["home"] == "."} == {"near.png": "near.png", "art/spark.png": "art/spark.png"}
    whole = {**MINE, "layers": layers[:1]}
    assert shop.act("save", title="Искра", effect=whole, home=".")["version"] == 1, "and it is found by its layer"


def test_pictures_are_walked_with_the_project_and_not_at_every_opening(shop, tmp_path, monkeypatch):
    shop.act("library")
    (tmp_path / "product" / HOME / "assets/late.png").write_bytes(picture((8, 8), (1, 2, 3)))
    walks = []
    monkeypatch.setattr(store, "_pictures", lambda *a, held=store._pictures: walks.append(a) or held(*a))
    assert "late.png" not in {p["path"] for p in shop.act("library")["pictures"]} and not walks
    assert "late.png" in {p["path"] for p in shop.act("library", fresh=True)["pictures"]}


@pytest.mark.parametrize("asked", [{"name": "Long" * 20}, {"name": "A" * 100}, {"title": "ы" * 80}, {"title": "Aux"}, {"title": "Con"}, {"title": "COM1"}, {"name": "nul.v2"}, {"title": "…"}])
def test_whatever_it_is_called_a_saved_effect_opens_again(shop, tmp_path, asked):
    first, second = (shop.act("save", **{"title": "Пыль", "effect": MINE, **asked}) for _ in range(2))
    assert first["id"] != second["id"]
    for one in (first, second):
        assert shop.act("open", key=one["key"])["title"] == asked.get("title", "Пыль")
        assert shop.act("save", id=one["id"], base=1, title="Иначе", effect=MINE, name=one["name"])["version"] == 2
        job = jobs.start_job(tmp_path / "companion", "owner", effects.TO_ENGINE, {}, {"effect": one["key"]}, f"e-{one['id']}")["id"]
        assert jobs.job_state(tmp_path / "companion", job)["status"] == "preview"
        shop.act("remove", id=one["id"])


# ---------- the engine ----------

@pytest.mark.parametrize("name", ["../../../../fx/PWNED", "dust/hit", "C:\\x", "Пыль", "", 5, None])
def test_the_name_in_a_file_of_the_project_never_leads_out_of_the_job(shop, tmp_path, name):
    (tmp_path / "product" / HOME / "projects/Dust hit.vfx.json").write_text(json.dumps({**MINE, "name": name}), encoding="utf-8")
    before = set(_files(tmp_path / "product"))
    job = jobs.start_job(tmp_path / "companion", "owner", effects.TO_ENGINE, {}, {"effect": f"file:{HOME}/projects/Dust hit.vfx.json"}, "e-1")["id"]
    assert jobs.job_state(tmp_path / "companion", job)["status"] == "preview"
    (made,) = (tmp_path / "companion/jobs" / job).rglob("*.samplevfx")
    assert made.name == "dust_hit.samplevfx", "what cannot be a name gives way to the title"
    assert json.loads(zipfile.ZipFile(made).read("bundle.json"))["name"] == "dust_hit"
    assert set(_files(tmp_path / "product")) == before and not list(tmp_path.rglob("*PWNED*"))


def test_the_file_for_the_engine_holds_everything(shop, tmp_path):
    job = jobs.start_job(tmp_path / "companion", "owner", effects.TO_ENGINE, {}, {"effect": RECIPE}, "e-1")["id"]
    told = jobs.job_state(tmp_path / "companion", job)
    assert told["status"] == "preview", told
    made = next((tmp_path / "companion/jobs" / job).rglob("*.samplevfx"))
    assert made.name == "Knock.samplevfx"
    with zipfile.ZipFile(made) as pack:
        words, effect = json.loads(pack.read("bundle.json")), json.loads(pack.read("project.vfx.json"))
        assert words["schema"] == "sample.vfx.bundle/1.4" and words["duration"] == 0.8 and words["pivot"] == {"x": 0.0, "y": 0.0, "mode": "median-visible-layers"}
        assert [layer["asset"] for layer in effect["layers"]] == ["flash.png", ""], "engines take PNG"
        (one,) = words["sprites"]
        data = pack.read(one["file"])
        assert (one["asset"], one["sha256"], one["bytes"]) == ("flash.png", hashlib.sha256(data).hexdigest(), len(data)) and data.startswith(b"\x89PNG")
        assert sorted(pack.namelist()) == ["bundle.json", "project.vfx.json", "sprites/flash.png"]
    assert check.same(effect, {**check.read(KNOCK), "layers": [{**layer, "asset": layer["asset"].replace("webp", "png")} for layer in check.read(KNOCK)["layers"]]})


def test_a_part_of_a_shot_is_packed_without_being_kept(shop, tmp_path):
    given = {"effect": {**check.read(KNOCK), "name": "Knock_hit"}, "title": "Стук: попадание", "home": HOME}
    job = jobs.start_job(tmp_path / "companion", "owner", effects.TO_ENGINE, {}, {"given": given}, "e-1")["id"]
    assert jobs.job_state(tmp_path / "companion", job)["status"] == "preview"
    (made,) = (tmp_path / "companion/jobs" / job).rglob("*.samplevfx")
    assert made.name == "Knock_hit.samplevfx" and "sprites/flash.png" in zipfile.ZipFile(made).namelist()
    for wrong in ({}, {"effect": RECIPE, "given": given}):
        with pytest.raises(ValueError, match="либо ключ эффекта, либо сам эффект"):
            jobs.start_job(tmp_path / "companion", "owner", effects.TO_ENGINE, {}, wrong, "e-2")


def test_two_pictures_of_one_name_and_a_lost_one(shop, tmp_path):
    product, companion = tmp_path / "product", tmp_path / "companion"
    (product / HOME / "assets/flash.png").write_bytes(picture((8, 8), (1, 2, 3)))
    layers = [{"id": "a", "asset": "flash.png", "end": 0.4, "xStart": 1, "visible": False}, {"id": "b", "asset": "flash.webp", "end": 0.4, "xStart": 3}, {"id": "c", "asset": "flash.webp", "end": 0.4, "xStart": 5}]
    engine = {"family": "buildbible", "suffix": ".vfx.zip"}
    opened = {"title": "Две вспышки", "home": HOME, "effect": check.read({**MINE, "layers": layers})}
    name, data, told = bundle.build(product, companion, opened, engine)
    assert name == "dve_vspyshki.vfx.zip" and [s["asset"] for s in told["sprites"]] == ["flash.png", "flash_2.png"]
    assert told["pivot"]["x"] == 4.0, "a hidden layer does not move the middle"
    assert [layer["asset"] for layer in json.loads(zipfile.ZipFile(io.BytesIO(data)).read("project.vfx.json"))["layers"]] == ["flash.png", "flash_2.png", "flash_2.png"]
    opened["effect"]["unity"]["pivot"] = {"x": 1, "y": -2}
    assert bundle.build(product, companion, opened, engine)[2]["pivot"] == {"x": 1.0, "y": -2.0, "mode": "authored"}
    (product / HOME / "assets/flash.webp").unlink()
    with pytest.raises(FileNotFoundError, match="flash.webp"):
        bundle.build(product, companion, opened, engine)


def test_a_project_without_effects_has_the_format_of_buildbible(tmp_path):
    empty = {"files": [], "recipes": [], "packs": []}
    assert store.made_for(tmp_path, empty) == {"family": "buildbible", "suffix": ".vfx.zip"}
    (tmp_path / "a.vfx.json").write_text(json.dumps(DUST), encoding="utf-8")
    assert store.made_for(tmp_path, {**empty, "files": ["a.vfx.json"]}) == {"family": "sample", "suffix": ".vfx.zip"}


# ---------- an agent, and the way through the Studio ----------

def test_an_agent_makes_its_own_and_never_touches_the_owners(shop):
    listed = shop.agent("library")
    common = len(list((store.BUILTIN.parent / "effects/pictures").iterdir()))
    assert "pictures" not in listed and listed["pictures_found"] == 3 + common and {"key", "title", "about"} <= set(listed["recipes"][0])
    assert [p["path"] for p in shop.agent("library", q="puff")["pictures"]] == ["dust/puff_01.png"]
    knock = shop.agent("open", key=RECIPE)
    assert "gravity" not in knock["effect"]["layers"][1], "what goes without saying is not said"
    made = shop.agent("save", title="Стук агента", effect=knock["effect"], home=HOME, **{"from": RECIPE})
    assert shop.agent("save", id=made["id"], base=1, title="Стук агента", effect=knock["effect"], home=HOME)["version"] == 2
    assert [v["by"] for v in shop.act("open", key=made["key"])["versions"]] == ["agent:scout", "agent:scout"]
    shop.act("save", id=made["id"], base=2, title="Стук агента", effect=KNOCK, home=HOME)
    for name in ("scout", "owner"):  # a name is only a name
        with pytest.raises(ValueError, match="владелец"):
            shop.agent("save", name, id=made["id"], base=3, title="Стук агента", effect=KNOCK, home=HOME)
    for closed in ("remove", "restore", "roots", "add_picture"):
        with pytest.raises(ValueError, match="нет действия"):
            shop.agent(closed, id=made["id"])
    with pytest.raises(ValueError, match="нет полей"):
        shop.agent("save", title="x", effect=MINE, by="owner")


def test_the_studio_tells_a_conflict_from_a_mistake(shop, tmp_path):
    client = owner_client(create_app(db_path=tmp_path / "buildbible.db"))
    pid = next(p.get("id") or p.get("project_id") for p in client.get("/api/connected").json())
    ask = lambda action, **payload: client.post(f"/api/workbench/tools/{effects.TOOL}/action", json={"action": action, "payload": {"project": pid, **payload}})  # noqa: E731
    one = ask("save", title="Пыль", effect=MINE).json()
    assert ask("save", id=one["id"], base=1, title="Пыль", effect=MINE).status_code == 200
    late = ask("save", id=one["id"], base=1, title="Пыль", effect=MINE)
    assert (late.status_code, "версия 2" in late.json()["detail"]) == (409, True)
    assert ask("save", title="", effect=MINE).status_code == 422 and ask("open", key="recipe::NoSuch").status_code == 404
    page = client.get(f"/api/workbench/ui/{effects.TOOL}/index.html")
    assert page.status_code == 200 and all(client.get(f"/api/workbench/ui/{effects.TOOL}/{name}").status_code == 200 for name in re.findall(r'(?:src|href)="(?!/)([^"]+)"', page.text))


def test_the_light_over_the_effect_and_the_sheet_of_a_cloud_are_read():
    """What only the newest format knows: the light of the whole effect, a cloud that plays a sheet, the moment a particle lands."""
    own = {"take": "own", "columns": 4, "rows": 2, "count": 7, "smooth": 0, "times": 1, "lift": 0}
    flow = {"version": 1, "output": "s", "nodes": [
        {"id": "s", "type": "sheet", "from": "f", "drive": "one", "enabled": True, "params": own},
        {"id": "f", "type": "floor", "from": "source", "drive": "one", "enabled": True, "params": {"level": -0.2, "bounce": 0.3, "friction": 0.4}},
        {"id": "o", "type": "opacity", "from": "s", "drive": "t", "enabled": True, "params": {"start": 1, "end": 0}},
        {"id": "t", "type": "touch", "drive": "one", "enabled": True, "params": {"soft": 0.1}}]}
    flow["output"] = "o"
    layer = {**MINE["layers"][0], "renderMode": "burst3d", "asset": "leaf.png", "flow": flow}
    wide = {**MINE, "stage": {"light": {"power": 0.4, "reach": 0.6}}, "layers": [layer]}
    read = check.read(copy.deepcopy(wide))
    assert read["stage"]["light"] == {"power": 0.4, "reach": 0.6}
    assert read["layers"][0]["flow"] == flow
    assert check.schema_of("sample", read).endswith(f".{check.WIDE['version']}") and check.schema_of("sample", check.read(MINE)).endswith(f".{check.FORMAT['version']}")
    for light in ({"power": 99, "reach": 0.5}, {"power": 0.4, "reach": -1}, "много"):
        with pytest.raises(ValueError):
            check.read({**wide, "stage": {"light": light}})
    for patch in ({"take": "backwards"}, {"columns": 0}, {"rows": 99}):
        bad = copy.deepcopy(wide)
        bad["layers"][0]["flow"]["nodes"][0]["params"] = {**own, **patch}
        with pytest.raises(ValueError):
            check.read(bad)


# ---- the common set: one shelf for all projects of this computer, one comes with BuildBible ------------------------------------------

@pytest.fixture
def shelf(tmp_path):
    """A shelf of this computer with one recipe and two pictures; what is said of a picture stands in the list of recipes."""
    place = tmp_path / "shared/effects"
    (place / "pictures").mkdir(parents=True)
    for name, colour in (("smoke 4x4.webp", (180, 180, 190)), ("ember.png", (255, 120, 40))):
        (place / "pictures" / name).write_bytes(picture((32, 32), colour, name.rpartition(".")[2].upper()))
    (place / "pictures/notes.txt").write_text("not a picture", encoding="utf-8")
    storm = {**MINE, "name": "Storm", "layers": [{"id": "smoke", "asset": "set/smoke 4x4.webp", "renderMode": "burst3d", "end": 0.5}]}
    (place / "recipes.json").write_text(json.dumps({"schema": "buildbible.effect-recipes/1", "actions": {"sky": "Небо"}, "materials": {}, "pictures": {"smoke 4x4.webp": {"title": "Дым", "modes": ["burst3d", "no-such"]}},
                                                    "recipes": [{"id": "Storm", "title": "Гроза на полке", "description": "", "action": "sky", "materials": [], "project": storm}]}, ensure_ascii=False), encoding="utf-8")
    return place


def test_the_common_shelf_is_seen_from_every_project(shop, shelf):
    library = shop.act("library")
    seen = {p["path"]: p for p in library["pictures"] if p["path"].startswith("set/")}
    assert {"set/smoke 4x4.webp", "set/ember.png"} <= set(seen) and not any(path.endswith(".txt") for path in seen)
    smoke = seen["set/smoke 4x4.webp"]
    assert (smoke["name"], smoke["modes"], smoke["root"], smoke["file"], smoke["home"]) == ("Дым", ["burst3d"], "bb-shared", "effects/pictures/smoke 4x4.webp", "")
    assert seen["set/ember.png"]["modes"] == ["billboard"], "what nobody has told is guessed by the name"
    (one,) = [r for r in library["recipes"] if r["title"] == "Гроза на полке"]
    opened = shop.act("open", key=one["key"])
    assert opened["effect"]["layers"][0]["asset"] == "set/smoke 4x4.webp"
    kept = shop.act("save", title="Моя гроза", effect=opened["effect"])
    assert shop.act("open", key="own:" + kept["id"])["effect"]["layers"][0]["asset"] == "set/smoke 4x4.webp", "the picture stays on the shelf and is not copied"


def test_the_shelf_of_the_computer_goes_before_what_comes_with_buildbible(shop, shelf, tmp_path, monkeypatch):
    with_program = tmp_path / "program/effects"
    (with_program / "pictures").mkdir(parents=True)
    (with_program / "pictures/ember.png").write_bytes(picture((8, 8), (0, 0, 255)))
    (with_program / "pictures/rune.png").write_bytes(picture((8, 8), (0, 255, 0)))
    monkeypatch.setattr(store, "BUILTIN", tmp_path / "program/effects.json")
    roots = {p["path"]: p["root"] for p in shop.act("library")["pictures"] if p["path"].startswith("set/")}
    assert roots == {"set/ember.png": "bb-shared", "set/rune.png": "bb-catalog", "set/smoke 4x4.webp": "bb-shared"}
    product, companion = tmp_path / "product", tmp_path / "companion"
    assert store.picture_file(product, companion, "", "set/ember.png") == shelf / "pictures/ember.png"
    assert store.picture_file(product, companion, "", "set/rune.png") == with_program / "pictures/rune.png"
    for wrong in ("set/none.png", "set/../recipes.json", "set/a/ember.png", "set/notes.txt", "set"):
        assert store.picture_file(product, companion, "", wrong) is None, wrong


def test_the_set_that_comes_with_buildbible_is_whole():
    """Every recipe of the set is read as it is, its pictures lie beside it, and nothing lies there that no recipe needs."""
    here = store.BUILTIN.parent / "effects"
    told, plain = (json.loads(path.read_text(encoding="utf-8")) for path in (here / "recipes.json", store.BUILTIN))
    needed = set()
    for one in told["recipes"]:
        effect = check.read(one["effect"])
        assert effect["layers"] and one["about"] and one["action"] in {**plain["actions"], **told["actions"]} and set(one["materials"]) <= {**plain["materials"], **told["materials"]}.keys(), one["id"]
        needed |= {layer["asset"] for layer in effect["layers"] if layer["asset"]}
    assert {f"set/{file.name}" for file in (here / "pictures").iterdir()} == needed == {f"set/{name}" for name in told["pictures"]}
    every = [*plain["recipes"], *told["recipes"]]
    for word in ("id", "title"):
        names = [one[word] for one in every]
        assert sorted({name for name in names if names.count(name) > 1}) == [], word


def test_a_picture_of_the_shelf_goes_into_the_file_for_the_engine(shop, shelf, tmp_path):
    effect = check.read({**MINE, "layers": [{"id": "a", "asset": "set/smoke 4x4.webp", "end": 0.4}, {"id": "b", "asset": "set/smoke 4x4.webp", "end": 0.4}]})
    name, data, told = bundle.build(tmp_path / "product", tmp_path / "companion", {"title": "Гроза", "home": "", "effect": effect}, {"family": "buildbible", "suffix": ".vfx.zip"})
    assert [s["asset"] for s in told["sprites"]] == ["set/smoke 4x4.png"] and "sprites/set/smoke 4x4.png" in zipfile.ZipFile(io.BytesIO(data)).namelist()


def test_the_server_gives_pictures_of_the_shelf_and_nothing_beside_them(shop, shelf, tmp_path):
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    client = owner_client(create_app(db_path=tmp_path / "buildbible.db"))
    pid = next(p.get("id") or p.get("project_id") for p in client.get("/api/connected").json())
    ask = lambda path, root="bb-shared": client.get(f"/api/connected/{pid}/file", params={"root": root, "path": path})  # noqa: E731
    given = ask("effects/pictures/ember.png")
    assert given.status_code == 200 and given.content == (shelf / "pictures/ember.png").read_bytes()
    assert all(ask(path).status_code in (400, 404, 422) for path in ("../secret.txt", "effects/../../secret.txt", str(tmp_path / "secret.txt"), "effects/pictures/none.png"))
    assert ask("effects.json", "bb-catalog").status_code == 200 and ask("effects.json", "bb-nothing").status_code in (404, 422)


def test_a_broken_list_of_the_shelf_does_not_close_the_library(shop, shelf):
    (shelf / "recipes.json").write_text("{", encoding="utf-8")
    library = shop.act("library")
    assert any(p["path"] == "set/ember.png" for p in library["pictures"]) and not any(r["title"] == "Гроза на полке" for r in library["recipes"]) and library["recipes"]
