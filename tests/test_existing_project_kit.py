import json

from buildbible.onboarding.brief import route_view
from buildbible.onboarding.route import set_route
from buildbible.server.app import create_app
from conftest import owner_client


def test_opening_and_saving_the_kit_leaves_the_project_and_route_alone(tmp_path, monkeypatch):
    product = tmp_path / "device"
    product.mkdir()
    source = product / "platformio.ini"
    source.write_text("[env:board]\n", encoding="utf-8")
    companion = tmp_path / "companion"
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    connected = client.post("/api/connected", json={"product": str(product), "companion": str(companion)})
    base = f"/api/connected/{connected.json()['project_id']}/wizard"
    # A route can exist without any wizard answers and can differ from a file-based guess.
    set_route(companion, "owner", "Ранее заданная цель", ["software"])
    before = route_view(companion)
    events = companion / "events" / "events.jsonl"
    before_events = events.read_bytes()

    def no_stage_guess(*args, **kwargs):
        raise AssertionError("Kit configuration must not guess a position on the route")

    monkeypatch.setattr("buildbible.onboarding.wizard.stage_looks", no_stage_guess)
    request = {"keep_route": True, "off": ["firmware_build"]}
    response = client.post(f"{base}/step", json=request)
    assert response.status_code == 200
    kit = response.json()
    assert kit["keep_route"] and "board" in [g["id"] for g in kit["groups"]]
    assert kit["assembled"]["route"] == [], "the kit does not display a replacement route"
    assert kit["answers"]["kind"] == {"option": "firmware"}

    done = client.post(f"{base}/apply", json={**request, "answers": kit["answers"]})
    assert done.status_code == 200 and done.json()["saved"]
    setup = json.loads((companion / "studio" / "setup.json").read_text(encoding="utf-8"))
    assert setup["mechanisms"]["off"] == ["firmware_build"]
    assert client.get(base).json()["off"] == ["firmware_build"]
    assert route_view(companion) == before
    assert events.read_bytes() == before_events
    assert list(product.iterdir()) == [source] and source.read_text(encoding="utf-8") == "[env:board]\n"

    # A manual choice records the answer, while a plain kit save preserves earlier setup data.
    setup_path = companion / "studio" / "setup.json"
    retained = {"mode": "new", "position": {"stage": before["stages"][0]["id"]},
                "trail": [{"id": "position"}], "extra": {"keep": 1}}
    setup.update(retained)
    setup["assembled"].update(route=[{"title": "Сохранённый этап"}], tracks=[{"id": "software"}])
    setup_path.write_text(json.dumps(setup, ensure_ascii=False), encoding="utf-8")
    route_plan = companion / "route" / f"{before['plan']}.json"
    route_plan.write_text("damaged", encoding="utf-8")
    changed = {**kit["answers"], "board": {"option": "esp32"}}
    response = client.post(f"{base}/apply", json={**request, "configure_kit": True, "answers": changed})
    assert response.status_code == 200, "a damaged route must not block kit setup"
    updated = json.loads(setup_path.read_text(encoding="utf-8"))
    assert "answers" not in updated
    assert {k: updated[k] for k in retained} == retained
    assert updated["assembled"]["route"] == setup["assembled"]["route"]
    assert updated["assembled"]["tracks"] == setup["assembled"]["tracks"]
    assert updated["kit"]
    response = client.post(f"{base}/apply", json={**request, "configure_kit": True, "answers": changed, "edited_answers": True})
    assert response.status_code == 200
    assert client.get(base).json()["answers"]["board"] == {"option": "esp32"}
    assert events.read_bytes() == before_events


def test_an_unrecognized_project_can_open_and_save_the_kit_without_a_route(tmp_path):
    product = tmp_path / "unknown"
    product.mkdir()
    companion = tmp_path / "companion"
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    connected = client.post("/api/connected", json={"product": str(product), "companion": str(companion)})
    base = f"/api/connected/{connected.json()['project_id']}/wizard"

    kit = client.post(f"{base}/step", json={"keep_route": True}).json()
    assert [g["id"] for g in kit["groups"]] == ["kind"]
    assert kit["assembled"]["route"] == []
    assert kit["assembled"]["kit"], "the owner can configure project sections before choosing a kind"
    assert client.post(f"{base}/apply", json={"keep_route": True, "configure_kit": True}).json()["saved"]
    assert route_view(companion)["status"] == "unset"
    assert not (companion / "route").exists() and not list(product.iterdir())

    setup_path = companion / "studio" / "setup.json"
    for key, invalid in (("mechanisms", None), ("assembled", []), ("kit", [])):
        damaged = json.dumps({key: invalid})
        setup_path.write_text(damaged, encoding="utf-8")
        response = client.post(f"{base}/apply", json={"keep_route": True, "configure_kit": True})
        assert response.status_code == 422 and response.json()["detail"] == "Настройки проекта повреждены"
        assert setup_path.read_text(encoding="utf-8") == damaged


def test_an_invalid_setup_is_reported_before_an_explicit_route_can_change(tmp_path):
    product = tmp_path / "device"
    product.mkdir()
    (product / "platformio.ini").write_text("[env:board]\n", encoding="utf-8")
    companion = tmp_path / "companion"
    client = owner_client(create_app(db_path=tmp_path / "state" / "bb.db"))
    connected = client.post("/api/connected", json={"product": str(product), "companion": str(companion)})
    base = f"/api/connected/{connected.json()['project_id']}/wizard"
    setup = companion / "studio" / "setup.json"
    setup.parent.mkdir()
    setup.write_text("invalid json", encoding="utf-8")
    answers = {"kind": {"option": "firmware"}, "board": {"later": True}, "bench": {"option": "no"}}
    response = client.post(f"{base}/apply", json={"answers": answers, "position": "later"})
    assert response.status_code == 422 and response.json()["detail"] == "Настройки проекта повреждены"
    assert route_view(companion)["status"] == "unset"
    assert setup.read_text(encoding="utf-8") == "invalid json"
