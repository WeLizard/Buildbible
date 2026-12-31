"""P.8 / P.5 / V-149: the wizard is one page: a phrase and cards in, the tools and the route out.

How the page is made of the answers is tested in ``test_wizard_page``. Nothing here knows the owner's
projects: answers and folders are made up.
"""
import hashlib
import json
from pathlib import Path

import pytest

from buildbible.onboarding import depot, wizard
from buildbible.onboarding.adopt import adopt_project
from buildbible.onboarding.brief import route_view
from buildbible.onboarding.changes import read_events
from buildbible.onboarding.route import route_state
from buildbible.server.app import create_app
from conftest import owner_client


def answer(**picked):
    return {qid: ({"later": True} if oid == "later" else {"option": oid}) for qid, oid in picked.items()}


def cards(state, question):
    """The cards of one question on the page: ``{option id: card}``."""
    group = next(g for g in state["groups"] if g["id"] == question)
    return {o["id"]: o for o in group["options"]}


def asked(state):
    return [g["id"] for g in state["groups"]]


def test_the_catalog_is_valid_and_names_real_directions_and_mechanisms():
    catalog = wizard.load_catalog()
    assert catalog.questions[0].id == "kind"
    assert all(o.effects.tracks for o in catalog.questions[0].options), "every kind of work has its direction"


def test_the_page_starts_with_the_kinds_and_grows_with_the_answers():
    first = wizard.step({})
    assert asked(first) == ["kind"] and first["assembled"]["route"] == [] and first["given"] == {}
    assert first["examples"], "the owner sees how to say it in his own words"
    game = wizard.step(answer(kind="game"))
    assert {"kind", "genre", "has", "engine", "platform"} <= set(asked(game)) and "strategy_type" not in asked(game)
    assert [t["id"] for t in game["assembled"]["tracks"]] == ["game"]
    assert game["assembled"]["route"][-1]["terminal"], "the route ends with a final stage"
    assert "Плейтесты: сценарий и запись" in [m["title"] for m in game["assembled"]["mechanisms"]]


def test_an_answer_opens_its_branch_and_changing_it_closes_the_branch():
    strategy = wizard.step(answer(kind="game", genre="strategy", strategy_type="rts"))
    assert "strategy_type" in asked(strategy) and strategy["given"]["strategy_type"] == {"option": "rts"}
    changed = wizard.step({**strategy["given"], "genre": {"option": "rpg"}})
    assert "strategy_type" not in {*changed["answers"], *changed["given"], *asked(changed)}, "a closed branch drops its answers"
    other = wizard.step(answer(kind="firmware", engine="godot", genre="strategy", strategy_type="rts"))
    assert set(other["given"]) == {"kind"} and "board" in asked(other)


def test_nothing_has_to_be_answered_and_own_words_switch_on_nothing():
    state = wizard.step({"kind": {"option": "firmware"}, "board": {"later": True}, "bench": {"own": "стенд соберу позже"}})
    assert state["assembled"]["route"], "the kind alone makes a route"
    rows = {t["id"]: t for t in state["trail"]}
    assert rows["bench"]["own"] and rows["bench"]["answer"] == "стенд соберу позже" and rows["board"]["later"]
    assert "bench_log" not in [m["id"] for m in state["assembled"]["mechanisms"]], "free text switches on nothing by itself"


def test_tools_are_proposed_by_need_and_the_rest_is_a_gap():
    state = wizard.step(answer(kind="game", engine="godot", graphics="stylized3d", genre="platformer"))
    shelves = state["assembled"]["shelves"]  # no registry of the computer here: only the catalogs are known
    names = {t["ref"]: t["for"] for t in shelves["get"]}
    assert "анимация персонажей" in names.get("candidate:kimodo", []), "a platformer has living characters"
    assert "candidate:unity-mcp" not in names, "a tool for another engine is not proposed"
    assert "управление Godot" in names.get("candidate:godot-mcp", []), "the engine's own candidate covers its need"
    assert "управление Godot" not in [g["need"] for g in shelves["gaps"]] and shelves["connect"] == []
    cad = wizard.step(answer(kind="cad", docs_standard="eskd"))["assembled"]["shelves"]
    assert "нормоконтроль" in [g["need"] for g in cad["gaps"]], "no tool yet: said so"
    machine = [{"id": "tool:poses", "title": "Позы", "kind": "tool", "status": "on_pc"},
               {"id": "mcp:my-godot-link", "title": "my-godot-link", "kind": "mcp", "status": "configured"}]
    here = wizard.step(state["given"], machine=machine)["assembled"]["shelves"]["connect"]
    assert [(t["ref"], t["for"]) for t in here] == [("mcp:my-godot-link", ["управление Godot"])], "a connected server counts"


def test_a_program_on_the_computer_is_marked_on_its_card():
    machine = [{"id": "program:godot", "title": "Godot", "kind": "program", "status": "on_pc"}]
    engines = cards(wizard.step(answer(kind="game"), machine=machine), "engine")
    assert engines["godot"]["here"] and not engines["unity"]["here"] and not engines["own"]["here"]
    assert not any(o["here"] for o in cards(wizard.step(answer(kind="game")), "engine").values()), "nothing is known: nothing is said"


def test_an_agent_question_has_the_same_shape_and_waits_for_the_owner():
    extra = [{"id": "agent_scope", "text": "Сколько юнитов на карте?", "when": {"kind": ["game"]},
              "options": [{"id": "few", "title": "До сотни"}, {"id": "many", "title": "Тысячи",
                                                               "effects": {"needs": ["симуляция толпы"]}}]}]
    state = wizard.step(answer(kind="game"), extra)
    group = next(g for g in state["groups"] if g["id"] == "agent_scope")
    assert group["origin"] == "agent" and group["place"] == "agent"
    assert "симуляция толпы" not in [n["need"] for n in state["assembled"]["needs"]], "proposed, not applied"
    taken = wizard.step({**state["given"], "agent_scope": {"option": "many"}}, extra)
    assert "симуляция толпы" in [n["need"] for n in taken["assembled"]["needs"]]
    assert "agent_scope" not in asked(wizard.step(answer(kind="cad"), extra)), "its condition still counts"


@pytest.mark.parametrize("broken, message", [
    ({"mechanisms": {}, "questions": [{"id": "a", "text": "?", "options": [{"id": "x", "title": "x", "effects": {"mechanisms": ["nope"]}}, {"id": "y", "title": "y"}]}]}, "unknown mechanisms"),
    ({"mechanisms": {}, "questions": [{"id": "a", "text": "?", "when": {"ghost": ["x"]}, "options": [{"id": "x", "title": "x"}, {"id": "y", "title": "y"}]}]}, "unknown question"),
    ({"mechanisms": {}, "questions": [{"id": "a", "text": "?", "options": [{"id": "x", "title": "x", "effects": {"tracks": ["nowhere"]}}, {"id": "y", "title": "y"}]}]}, "unknown directions"),
    ({"mechanisms": {}, "questions": [{"id": "a", "text": "?", "options": [{"id": "x", "title": "x", "detected_by": ["no.such-detector"]}, {"id": "y", "title": "y"}]}]}, "unknown detectors"),
])
def test_a_broken_catalog_is_refused_with_a_clear_reason(tmp_path, broken, message):
    path = tmp_path / "wizard.json"
    path.write_text(json.dumps({"schema_version": "bb.wizard/1", **broken}), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        wizard.load_catalog(path)


def test_a_new_project_gets_an_empty_folder_a_companion_and_its_route(tmp_path):
    state_dir, home = tmp_path / "state", tmp_path / "Projects"
    home.mkdir()
    depot.set_depot(state_dir, str(home))
    done = answer(kind="firmware", board="esp32", bench="yes")
    made = wizard.create(state_dir, state_dir / "bb.db", done, "Метеостанция", phrase="датчик погоды от батареи",
                         route={"size": 2, "cut": ["firmware:closeout_no_such"], "own": [{"id": "own:s1", "title": "Показать соседу"}]})
    product = home / "метеостанция"
    assert made["product"] == str(product.resolve()) and list(product.iterdir()) == [], "only an empty folder in the project"
    companion = home / "_buildbible" / "метеостанция"
    setup = json.loads((companion / "studio" / "setup.json").read_text(encoding="utf-8"))
    assert setup["answers"]["board"] == {"option": "esp32"} and setup["phrase"] == "датчик погоды от батареи"
    state = route_state(companion)
    stages = [s["id"] for s in state["stages"]]
    assert stages[0].startswith("firmware:") and "own:s1" in stages and state["stages"][-1]["terminal"]
    assert "firmware:power" in stages, "the phrase says it runs on a battery"
    view = {s["id"]: s for s in route_view(companion)["stages"]}
    assert any(row.get("from") for s in view.values() for row in s["todo"]), "the route tells what to do and why"
    with pytest.raises(ValueError, match="Подключить существующую папку"):
        (product / "main.c").write_text("x", encoding="utf-8")
        wizard.create(state_dir, state_dir / "bb.db", done, "Метеостанция")


def test_a_project_may_start_without_a_kind_and_has_no_route_yet(tmp_path):
    state_dir = tmp_path / "state"
    made = wizard.create(state_dir, state_dir / "bb.db", {}, "Пока идея", folder=str(tmp_path / "idea"))
    assert route_view(Path(made["companion"]))["status"] == "unset"


def test_handy_tools_the_owner_ticked_are_kept_and_unknown_ones_are_not(tmp_path):
    state_dir = tmp_path / "state"
    machine = [{"id": "skill:save-systems", "title": "save-systems", "kind": "skill", "status": "on_pc"}]
    done = answer(kind="game", genre="puzzle")
    assert "skill:save-systems" in [i["ref"] for i in wizard.step(done, machine=machine)["assembled"]["shelves"]["handy"]]
    made = wizard.create(state_dir, state_dir / "bb.db", done, "Puzzle", folder=str(tmp_path / "puzzle"), machine=machine,
                         take=["skill:save-systems", "skill:nobody-offered"])
    assert wizard.saved(Path(made["companion"]))["take"] == ["skill:save-systems"]


def test_studio_runs_the_wizard_for_the_owner_only(tmp_path):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    assert asked(client.post("/api/wizard/step", json={"answers": {}}).json()) == ["kind"]
    said = client.post("/api/wizard/step", json={"answers": {}, "phrase": "стратегия с элементами головоломки"}).json()
    assert said["answers"]["genre"] == {"options": ["strategy", "puzzle"], "some": ["puzzle"]} and said["given"] == {}
    assert client.post("/api/wizard/step", json={"answers": {}, "actor": "agent"}).status_code == 422
    from fastapi.testclient import TestClient
    assert TestClient(app).post("/api/wizard/step", json={"answers": {}}).status_code in (401, 403)
    client.put("/api/depot", json={"folder": str(tmp_path)})
    done = {"kind": {"option": "print"}, "print_tech": {"option": "fdm"}}
    made = client.post("/api/wizard/create", json={"answers": done, "name": "Кронштейн", "route": {"size": 1}}).json()
    assert made["project_id"] in {row["id"] for row in client.get("/api/connected").json()}
    assert wizard.project_kit(Path(made["companion"])) == {}, "old clients have no explicit section choice"
    assert client.get(f"/api/connected/{made['project_id']}/wizard").json()["route"]["size"] == 1
    assert client.post("/api/wizard/create", json={"answers": done, "name": "a/b"}).status_code == 422


def test_new_project_persists_section_choices_independently_of_wizard_answers(tmp_path):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    answers = answer(kind="print", print_tech="fdm")
    off = ["inspector3d", "unknown"]
    preview = client.post("/api/wizard/step", json={"answers": answers, "off": off}).json()
    choices = {"asset_workbench": True, "inspector3d": False, "test_run": True}
    assert {section["id"]: section["on"] for section in preview["assembled"]["kit"]} == choices
    assert not next(section for section in preview["assembled"]["kit"] if section["id"] == "inspector3d")["recommended"]
    detected = wizard.step(answers, found=[{"id": "3d.gltf-assets"}])
    assert next(section for section in detected["assembled"]["kit"] if section["id"] == "inspector3d")["recommended"]
    assert preview["off"] == ["inspector3d"]
    product = tmp_path / "Bracket"
    assert not product.exists()
    response = client.post("/api/wizard/create", json={
        "answers": answers, "off": off, "configure_kit": True, "name": "Bracket", "folder": str(product),
    })
    assert response.status_code == 200
    made = response.json()
    assert wizard.project_kit(Path(made["companion"])) == choices
    saved = client.get(f"/api/connected/{made['project_id']}/wizard").json()
    assert saved["off"] == ["inspector3d"] and saved["kit"] == choices
    assert list(product.iterdir()) == []


# ------------------------------------------------ an existing project (P.5)

def _device(tmp_path, *extra):
    """A made-up device project: a firmware build file, some code and maybe more files."""
    product = tmp_path / "weather-station"
    (product / "src").mkdir(parents=True)
    (product / "platformio.ini").write_text("[env:board]\nplatform = espressif32\n", encoding="utf-8")
    (product / "src" / "main.cpp").write_text("void setup() {}\nvoid loop() {}\n", encoding="utf-8")
    for name in extra:
        (product / name).write_text("G1 X0\n", encoding="utf-8")
    companion = tmp_path / "companion"
    adopt_project(product, companion, db_path=tmp_path / "state" / "bb.db")
    return product, companion


def _snapshot(folder):
    return sorted((str(p.relative_to(folder)), p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*"))


def test_an_existing_project_fills_in_what_its_files_prove(tmp_path):
    _, companion = _device(tmp_path)
    state = wizard.existing_step(companion, {})
    assert state["mode"] == "existing" and "firmware.platformio" in [c["id"] for c in state["found"]]
    assert state["answers"]["kind"] == {"option": "firmware"}, "the build file answers what the project is"
    assert state["given"] == {}, "the owner has said nothing yet"
    card = cards(state, "kind")["firmware"]
    assert card["by"] == "files" and card["found"] == ["platformio.ini"], "the owner sees the file the answer comes from"
    kind = next(t for t in state["trail"] if t["id"] == "kind")
    assert kind["filled"] is True and kind["found"] == ["platformio.ini"]
    changed = wizard.existing_step(companion, {"kind": {"option": "print"}})
    assert changed["answers"]["kind"] == {"option": "print"}, "the owner's choice wins over a finding"
    assert cards(changed, "kind")["print"]["by"] == "owner" and cards(changed, "kind")["firmware"]["found"]


def test_two_findings_for_one_question_fill_in_nothing(tmp_path):
    _, companion = _device(tmp_path, "part.gcode")
    state = wizard.existing_step(companion, {})
    assert "kind" not in state["answers"] and state["assembled"]["route"] == [] and state["position_card"] is None
    proven = {oid for oid, o in cards(state, "kind").items() if o["found"]}
    assert proven == {"firmware", "print"}, "both are shown as found, the owner decides"
    with pytest.raises(ValueError, match="Без направления"):
        wizard.connect_existing(companion, {})


def test_the_page_offers_where_the_project_is(tmp_path):
    _, companion = _device(tmp_path)
    state = wizard.existing_step(companion, {})
    card = state["position_card"]
    ids = [s["id"] for s in card["stages"]]
    assert ids[0].startswith("firmware:") and card["stages"][-1]["terminal"] and card["by_files"]
    assert state["position"] == card["suggested"] and state["position_basis"] == "files" and not state["position_said"]
    here = ids[2]
    placed = wizard.existing_step(companion, state["given"], position=here)
    assert [s["place"] for s in placed["assembled"]["route"]][:4] == ["before", "before", "here", "after"]
    assert placed["position_said"] and placed["position_basis"] == "owner_word" and placed["trail"][1]["id"] == "position"
    stray = wizard.existing_step(companion, state["given"], position="nowhere:stage")
    assert stray["position"] == card["suggested"] and not stray["position_said"]
    later = wizard.existing_step(companion, state["given"], position="later")
    assert later["position"] == "later" and {s["place"] for s in later["assembled"]["route"]} == {"after"}


def test_agreeing_sets_the_route_but_accepts_no_stage(tmp_path):
    product, companion = _device(tmp_path)
    before = _snapshot(product)
    answers = answer(kind="firmware", board="esp32", bench="yes")
    stages = [s["id"] for s in wizard.existing_step(companion, answers)["position_card"]["stages"]]
    done = wizard.connect_existing(companion, answers, position=stages[2], off=["bench_log"])
    assert done["before"] == stages[:2] and done["accepted"] == []
    state = route_state(companion)
    assert [s["id"] for s in state["stages"]] == stages
    assert state["accepted"] == [] and {s["status"] for s in state["stages"][:3]} <= {"open", "waiting"}, \
        "the owner's word is not an acceptance: each stage is accepted separately (C.3)"
    events = read_events(companion)
    where = [e for e in events if e["kind"] == "route_position"]
    assert len(where) == 1 and where[0]["by"] == "owner" and where[0]["stage"] == stages[2]
    assert where[0]["before"] == stages[:2] and "не приёмка" in where[0]["text"]
    assert not any(e["kind"] == "accept" for e in events)
    setup = json.loads((companion / "studio" / "setup.json").read_text(encoding="utf-8"))
    assert setup["mode"] == "existing" and setup["answers"]["board"] == {"option": "esp32"}
    assert setup["position"] == {"stage": stages[2], "later": False, "before": stages[:2], "basis": "owner_word",
                                 "said": {stages[0]: "inferred", stages[1]: "inferred"},
                                 "evidence": {stages[2]: [{"label": "проект прошивки", "files": ["platformio.ini"]}]}}, \
        "earlier stages without traces are marked because the chosen stage's work is visible, not by his word"
    assert "bench_log" in setup["mechanisms"]["off"] and "bench_log" not in setup["mechanisms"]["on"]
    assert "firmware_build" in setup["mechanisms"]["on"]
    assert _snapshot(product) == before, "the owner's project is only read"

    # A second pass starts from the first one and may change it.
    again = wizard.saved(companion)
    assert again == {"answers": answers, "phrase": "", "route": {"size": 3, "cut": [], "own": []}, "take": [],
                     "position": stages[2], "off": ["bench_log"]}
    wizard.connect_existing(companion, {**again["answers"], "bench": {"option": "no"}}, position="later",
                            route={**again["route"], "size": 1})
    assert [e["kind"] for e in read_events(companion)].count("route_set") == 2
    assert wizard.saved(companion)["position"] == "later" and route_state(companion)["accepted"] == []
    assert len(route_state(companion)["stages"]) < len(stages), "a shorter route for a smaller project"
    assert _snapshot(product) == before


def test_a_setup_made_before_the_page_still_opens_with_its_answers(tmp_path):
    """V-149: a project set up by the earlier wizard has only ``answers``, with facts as plain options."""
    _, companion = _device(tmp_path)
    old = {"kind": {"option": "software"}, "platform": {"options": ["pc", "web"]}, "software_type": {"option": "library"}}
    (companion / "studio").mkdir(exist_ok=True)
    (companion / "studio" / "setup.json").write_text(json.dumps({
        "schema_version": "bb.project_setup/1", "mode": "existing", "answers": old,
        "mechanisms": {"on": [], "off": []}, "position": {"stage": None, "later": True}}), encoding="utf-8")
    again = wizard.saved(companion)
    assert again["answers"] == old and again["phrase"] == "" and again["take"] == [] and again["route"] == {}
    state = wizard.existing_step(companion, again["answers"], again["position"], route=again["route"])
    assert state["answers"]["kind"] == {"option": "software"} and state["answers"]["platform"]["options"] == ["pc", "web"]
    assert state["route"]["size"] == 3 and state["position"] == "later"


def test_the_last_step_switches_off_what_the_owner_unticks(tmp_path):
    done = answer(kind="game", engine="godot", graphics="stylized3d", genre="rpg", platform="pc")
    state = wizard.step(done, off=["inspector3d", "unknown"])
    marks = {m["id"]: m["on"] for m in state["assembled"]["mechanisms"]}
    assert marks["inspector3d"] is False and marks["playtests"] is True and state["off"] == ["inspector3d"]
    state_dir, home = tmp_path / "state", tmp_path / "Projects"
    home.mkdir()
    depot.set_depot(state_dir, str(home))
    wizard.create(state_dir, state_dir / "bb.db", done, "Arena", off=["inspector3d"])
    setup = json.loads((home / "_buildbible" / "arena" / "studio" / "setup.json").read_text(encoding="utf-8"))
    assert setup["mode"] == "new" and setup["mechanisms"]["off"] == ["inspector3d"]
    assert "inspector3d" not in setup["mechanisms"]["on"] and "playtests" in setup["mechanisms"]["on"]


def test_studio_connects_an_existing_project_for_the_owner_only(tmp_path):
    from fastapi.testclient import TestClient
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    product = tmp_path / "device"
    product.mkdir()
    (product / "platformio.ini").write_text("[env:board]\n", encoding="utf-8")
    pid = client.post("/api/connected", json={"product": str(product), "companion": str(tmp_path / "c")}).json()["project_id"]
    assert client.get(f"/api/connected/{pid}").json()["setup"] == {"route": False, "wizard": False}
    base = f"/api/connected/{pid}/wizard"
    state = client.post(f"{base}/step", json={"answers": {}}).json()
    assert state["answers"]["kind"] == {"option": "firmware"} and state["position_card"]["stages"]
    for body in ({"answers": {}, "actor": "agent"}, {"answers": {}, "by": "agent:x"}):
        assert client.post(f"{base}/apply", json=body).status_code == 422
    plain = TestClient(app)
    assert plain.post(f"{base}/step", json={"answers": {}}).status_code in (401, 403)
    assert plain.post(f"{base}/apply", json={"answers": {}, "position": "later"}).status_code in (401, 403)
    assert client.post(f"{base}/apply", json={"answers": {"kind": {"later": True}}}).status_code == 422, "no direction, no route"
    stage = state["position_card"]["stages"][1]["id"]
    cut = state["assembled"]["route"][0]["id"]
    done = client.post(f"{base}/apply", json={"answers": state["given"], "position": stage, "phrase": "датчик погоды",
                                              "route": {"size": 3, "cut": [cut], "own": []}}).json()
    assert done["position"] == stage and done["accepted"] == []
    view = client.get(f"/api/connected/{pid}").json()
    assert view["setup"] == {"route": True, "wizard": True}
    assert "route_position" in view["kind_labels"]
    again = client.get(base).json()
    assert again["position"] == stage and again["phrase"] == "датчик погоды" and again["route"]["cut"] == [cut]
    assert cut not in [s["id"] for s in route_state(tmp_path / "c")["stages"]]


# --------------------------------------- remembered components (P.5, no observe report)

def _old_device(tmp_path):
    """A project connected before P.1: its observe report has no components."""
    product, companion = _device(tmp_path)
    report = companion / "onboarding" / "observe.json"
    data = json.loads(report.read_text(encoding="utf-8"))
    data.pop("components", None)
    report.write_text(json.dumps(data), encoding="utf-8")
    return product, companion


def _counted_walks(monkeypatch):
    calls, real = [], wizard._walk

    def walk(root):
        calls.append(root)
        return real(root)

    monkeypatch.setattr(wizard, "_walk", walk)
    return calls


def _hashes(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file()}


def test_a_found_component_is_remembered_and_the_next_step_does_not_walk(tmp_path, monkeypatch):
    _, companion = _old_device(tmp_path)
    calls = _counted_walks(monkeypatch)
    first = wizard.components(companion)
    assert "firmware.platformio" in [c["id"] for c in first]
    assert wizard.components(companion) == first
    assert len(calls) == 1, "the second step returns what was found without walking again"
    assert (companion / "onboarding" / "components.json").is_file(), "kept in the companion"


def test_a_new_commit_makes_the_components_be_found_again(tmp_path, monkeypatch):
    product, companion = _old_device(tmp_path)
    git = product / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (git / "refs" / "heads" / "main").write_text("a" * 40 + "\n", encoding="utf-8")
    calls = _counted_walks(monkeypatch)
    assert wizard.components(companion)
    (git / "refs" / "heads" / "main").write_text("b" * 40 + "\n", encoding="utf-8")
    assert wizard.components(companion)
    assert len(calls) == 2, "the mark no longer matches: the product is looked at again"


def test_head_is_read_from_packed_refs_without_running_git(tmp_path, monkeypatch):
    product, companion = _old_device(tmp_path)
    git = product / ".git"
    git.mkdir()
    (git / "HEAD").write_text("ref: refs/heads/trunk\n", encoding="utf-8")
    (git / "packed-refs").write_text("# pack-refs with: peeled\n" + "c" * 40 + " refs/heads/trunk\n",
                                     encoding="utf-8")
    calls = _counted_walks(monkeypatch)
    assert wizard.components(companion)
    cached = json.loads((companion / "onboarding" / "components.json").read_text(encoding="utf-8"))
    assert cached["mark"] == {"vcs": "git", "head": "c" * 40}
    (git / "packed-refs").write_text("d" * 40 + " refs/heads/trunk\n", encoding="utf-8")
    wizard.components(companion)
    assert len(calls) == 2, "the old commit is not reused"


def test_a_changed_folder_without_git_is_looked_at_again(tmp_path, monkeypatch):
    product, companion = _old_device(tmp_path)
    calls = _counted_walks(monkeypatch)
    assert wizard.components(companion)
    (product / "notes.md").write_text("# Заметки\n", encoding="utf-8")
    assert wizard.components(companion)
    assert len(calls) == 2, "the folder changed: walking it again is right"


def test_remembering_components_writes_only_to_the_companion(tmp_path):
    product, companion = _old_device(tmp_path)
    before = _hashes(product)
    wizard.components(companion)
    wizard.components(companion)
    assert _hashes(product) == before, "the owner's project is only read"


def test_the_observe_report_wins_and_no_cache_is_made(tmp_path):
    _, companion = _device(tmp_path)
    (companion / "onboarding").mkdir(exist_ok=True)
    found = [{"id": "firmware.from-report", "title": "Из отчёта", "strong": True,
              "suggests_tracks": [], "evidence": [{"path": "platformio.ini"}]}]
    from buildbible.onboarding.detect import catalog_digest
    report = {"components": found, "components_catalog": catalog_digest()}
    (companion / "onboarding" / "observe.json").write_text(json.dumps(report), encoding="utf-8")
    assert wizard.components(companion) == found
    assert not (companion / "onboarding" / "components.json").exists(), "nothing to remember"
    # A report made with an older detector catalog is looked at again: new detectors reach the project.
    (companion / "onboarding" / "observe.json").write_text(json.dumps({"components": found}), encoding="utf-8")
    assert wizard.components(companion) != found


# ------------------------------------------ several answers

def test_a_multi_question_takes_several_options_and_merges_their_effects():
    base = answer(kind="software", software_type="library")
    state = wizard.step({**base, "platform": {"options": ["web", "pc", "web"], "not": []}})
    assert state["answers"]["platform"]["options"] == ["pc", "web"], "catalog order, no repeats"
    ids = [m["id"] for m in state["assembled"]["mechanisms"]]
    assert {"release_check", "web_check"} <= set(ids) and len(ids) == len(set(ids)), "effects are a union"
    assert "проверка веб-интерфейса" in [n["need"] for n in state["assembled"]["needs"]]
    assert next(t for t in state["trail"] if t["id"] == "platform")["answer"] == "Компьютер, Браузер"


def test_old_single_answers_still_load_and_a_single_question_takes_one_option():
    base = answer(kind="software", software_type="library")
    for old in ({"option": "web"}, {"options": ["web"]}):
        state = wizard.step({**base, "platform": old})
        assert [i for i, o in cards(state, "platform").items() if o["level"]] == ["web"]
    assert "platform" not in wizard.step({**base, "platform": {"options": ["web", "nowhere"]}})["given"]
    assert "platform" not in wizard.step({**base, "platform": {"options": []}})["given"]
    assert "engine" not in wizard.step({**answer(kind="game"), "engine": {"options": ["godot", "unity"]}})["given"], \
        "a question with one answer takes one option"
    both = wizard.step({"kind": {"options": ["game", "software"]}})
    assert [t["id"] for t in both["assembled"]["tracks"]] == ["game", "software"], "a project may have several parts"


def test_wizard_js_builds_text_without_html():
    script = (Path(wizard.__file__).resolve().parents[1] / "web" / "wizard.js").read_text(encoding="utf-8")
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert unsafe not in script, unsafe
