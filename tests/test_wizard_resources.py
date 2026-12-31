from pathlib import Path

from buildbible.onboarding import conveyor, wizard
from buildbible.server.app import create_app
from conftest import owner_client


def answer(kind):
    return {"kind": {"option": kind}}


def test_templates_follow_each_new_route_and_steps_are_real_track_steps():
    game = wizard.step(answer("game"))["assembled"]["resources"]
    film = wizard.step(answer("film"))["assembled"]["resources"]
    assert game and film
    assert {item["kind"] for item in game} != {item["kind"] for item in film}
    assert all(item["steps"] and all(set(step) == {"id", "title"} for step in item["steps"])
               for item in [*game, *film])
    assert all(isinstance(item["roles"], list) and isinstance(item["tools"], list)
               for item in [*game, *film])
    assert any(item["kind"] == "character" for item in game)


def test_software_template_does_not_invent_characters_and_no_direction_is_empty():
    assert "character" not in {item["kind"] for item in wizard.step(answer("software"))["assembled"]["resources"]}
    assert wizard.step({})["assembled"]["resources"] == []


def test_new_project_creates_owner_resource_cards_from_current_template_only(tmp_path):
    product = tmp_path / "game"
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    preview = client.post("/api/wizard/step", json={"answers": answer("game")}).json()
    assert any(item["kind"] == "character" for item in preview["assembled"]["resources"])
    response = client.post("/api/wizard/create", json={
        "answers": answer("game"), "name": "Game", "folder": str(product),
        "resources": {"character": ["  Robin\t Jr  ", "Casey"]},
    })
    assert response.status_code == 200, response.text
    companion = Path(response.json()["companion"])
    state = conveyor.state(companion)
    cards = [item for item in state["things"] if item["kind"] == "character"]
    assert [item["name"] for item in cards] == ["Robin Jr", "Casey"]
    assert all(card["steps"] for card in cards)
    assert list(product.iterdir()) == [], "new resource cards stay in BuildBible, not the product folder"


def test_invalid_or_stale_resource_names_fail_before_creating_project(tmp_path):
    app = create_app(db_path=tmp_path / "state" / "bb.db")
    client = owner_client(app)
    product = tmp_path / "should-not-exist"
    stale = client.post("/api/wizard/create", json={
        "answers": answer("game"), "name": "Game", "folder": str(product),
        "resources": {"film_character": ["Robin"]},
    })
    assert stale.status_code == 422 and not product.exists()
    duplicate = client.post("/api/wizard/create", json={
        "answers": answer("game"), "name": "Game", "folder": str(product),
        "resources": {"character": ["Robin", " robin "]},
    })
    assert duplicate.status_code == 422 and not product.exists()


def test_resources_are_optional_and_empty_creation_keeps_no_cards(tmp_path):
    state_dir = tmp_path / "state"
    product = tmp_path / "empty-game"
    made = wizard.create(state_dir, state_dir / "bb.db", answer("game"), "Empty game",
                         folder=str(product), resources={})
    assert conveyor.state(Path(made["companion"]))["things"] == []
    assert list(product.iterdir()) == []

    idea = tmp_path / "no-direction"
    unplanned = wizard.create(state_dir, state_dir / "bb.db", {}, "No direction",
                              folder=str(idea), resources={})
    assert conveyor.state(Path(unplanned["companion"]))["enabled"] is False
    assert list(idea.iterdir()) == []
