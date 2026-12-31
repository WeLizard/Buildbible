"""V-149: how the page of the wizard is made of a phrase and cards: what was heard, whose word wins, the route."""
import json

import pytest

from buildbible.onboarding import needs, wizard, wizard_page as page
from buildbible.tracks.service import AddedStage, ProductionTracks

CATALOG = wizard.load_catalog()


def heard(phrase):
    return page.hear(CATALOG.questions, phrase, CATALOG.speech)


def understood(phrase):
    return page.understood(CATALOG.questions, heard(phrase))


def cards(state, question):
    group = next(g for g in state["groups"] if g["id"] == question)
    return {o["id"]: o for o in group["options"]}


def on(state, question):
    return [oid for oid, o in cards(state, question).items() if o["level"]]


def route(state):
    return [s["id"] for s in state["assembled"]["route"]]


# ---------------------------------------------------------------- the phrase

@pytest.mark.parametrize("phrase, text", [
    ("стратегия с элементами головоломки", "игра: стратегия + головоломка (элементы)"),
    ("пошаговая рпг", "игра: ролевая"),
    ("веб-сервис и бот", "программа: веб-сервис + бот"),
    ("деталь под 3D-печать", "3D-печать"),
    ("деталь в SolidWorks под печать", "деталь или сборка + 3D-печать"),
    ("печать игрушек", "3D-печать"),
    ("игра про часы", "игра"),
    ("реклама приложения", "фильм или ролик: реклама или обзор"),
    ("трейлер игры стратегии", "фильм или ролик: реклама или обзор"),
    ("игра и трейлер", "игра; фильм или ролик: реклама или обзор"),
    ("сайт игры", "программа: веб-сервис"),
    ("часы от батареи в печатном корпусе с приложением",
     "устройство: показывает + работает от батареи; 3D-печать; деталь или сборка; программа"),
    ("мультфильм-клип под музыку", "фильм или ролик: анимация + клип"),
    ("плагин к Blender", "плагин"),
    ("игра с приложением", "игра + программа"),
])
def test_a_phrase_is_read_into_cards(phrase, text):
    assert understood(phrase).split(". ")[0] == text


def test_a_phrase_about_nothing_known_says_nothing():
    assert heard("сделай мне что-нибудь") == {} and heard("") == {} and heard(None) == {} and understood("умничка") == ""
    state = wizard.step({}, phrase="сделай мне что-нибудь")
    assert state["understood"] == "" and state["assembled"]["route"] == []


def test_words_after_without_are_unticked_not_ticked():
    state = wizard.step({}, phrase="стратегия без звука и врагов")
    assert "foe" not in on(state, "has"), "a strategy brings an opponent, the owner said there is none"
    assert "sound" not in on(state, "has") and "Не нужно" in state["understood"]
    assert "foe" in on(wizard.step({}, phrase="стратегия"), "has")


def test_a_short_word_inside_another_one_does_not_count():
    """«ролик» is not «ролевая», «игрушка» on a printer is not a game."""
    assert "game" not in heard("рекламный ролик")["kind"]["options"]
    assert "game" not in heard("игрушка на 3D-принтере")["kind"]["options"]


# ---------------------------------------------------------------- whose word wins

def test_every_tick_says_where_it_comes_from():
    state = wizard.step({"has": {"options": ["story"], "not": []}}, phrase="стратегия")
    facts = cards(state, "has")
    assert (facts["story"]["by"], facts["foe"]["by"], facts["foe"]["from"]) == ("owner", "card", "Стратегия")
    assert cards(state, "genre")["strategy"]["by"] == "phrase"
    assert set(state["given"]) == {"has"}, "only what he said himself goes back"


def test_a_tick_brought_by_a_card_leaves_with_the_card_and_the_owners_stays():
    first = wizard.step({"kind": {"option": "game"}, "genre": {"option": "strategy"}, "has": {"options": ["story"], "not": []}})
    assert {"foe", "think", "story"} <= set(on(first, "has"))
    other = wizard.step({**first["given"], "genre": {"option": "puzzle"}})
    assert {"story", "solve"} <= set(on(other, "has")) and "foe" not in on(other, "has")


def test_an_unticked_fact_stays_off_whatever_brings_it():
    state = wizard.step({"kind": {"option": "game"}, "genre": {"option": "strategy"}, "has": {"options": [], "not": ["foe"]}})
    assert "foe" not in on(state, "has") and "think" in on(state, "has")
    assert "ИИ противника" not in [n["need"] for n in state["assembled"]["needs"]]


def test_a_cleared_question_is_not_answered_again_by_the_phrase():
    state = wizard.step({"genre": {"later": True}}, phrase="стратегия")
    assert on(state, "genre") == [] and on(state, "kind") == ["game"]


def test_new_words_win_over_an_older_click_and_gone_words_take_nothing_away():
    mine = {"kind": {"option": "game"}, "genre": {"option": "rpg"}}
    edited = wizard.step(mine, phrase="головоломка", before="")
    assert on(edited, "genre") == ["puzzle"] and edited["given"].get("genre") is None
    untouched = wizard.step(mine, phrase="головоломка", before="головоломка")
    assert on(untouched, "genre") == ["rpg"], "the click came after these words"
    erased = wizard.step(mine, phrase="", before="головоломка")
    assert on(erased, "genre") == ["rpg"]


def test_a_mixed_in_genre_gives_things_to_do_and_no_stage():
    base = {"kind": {"option": "game"}}
    full = wizard.step({**base, "genre": {"options": ["strategy", "puzzle"], "some": []}}, size=3)
    some = wizard.step({**base, "genre": {"options": ["strategy", "puzzle"], "some": ["puzzle"]}}, size=3)
    assert cards(full, "genre")["puzzle"]["level"] == "equal" and cards(some, "genre")["puzzle"]["level"] == "some"
    assert cards(some, "genre")["strategy"]["level"] == "base"
    assert "game:puzzle_set" in route(full) and "game:puzzle_set" not in route(some)
    told = [(row["text"], row.get("from")) for s in some["assembled"]["route"] for row in s["todo"]]
    assert any(source == "Головоломка" for _, source in told), "elements are things to do at the common stages"


# ---------------------------------------------------------------- the cards

def test_facts_are_ordered_by_how_usual_they_are_and_rare_ones_are_folded():
    group = next(g for g in wizard.step({"kind": {"option": "game"}, "genre": {"option": "puzzle"}})["groups"] if g["id"] == "has")
    usual = [o["usual"] for o in group["options"]]
    assert usual == sorted(usual, reverse=True)
    assert any(o["more"] for o in group["options"]) and not any(o["more"] for o in group["options"] if o["level"])


def test_ticked_facts_guess_the_kind_until_it_is_chosen():
    facts = {"options": ["think", "solve"], "not": []}
    state = wizard.step({"kind": {"option": "game"}, "has": facts})
    offers = state["guess"]["offers"]
    assert state["guess"]["question"] == "genre" and offers[0]["answer"]["option"] in ("puzzle", "strategy")
    assert offers[-1]["answer"].get("some"), "the signs of both are there: a mix is offered too"
    taken = wizard.step({**state["given"], "genre": offers[-1]["answer"]})
    assert taken["guess"] is None and len(on(taken, "genre")) == 2
    assert wizard.step({"kind": {"option": "game"}})["guess"] is None, "nothing ticked: nothing to guess from"


def test_the_kind_of_a_second_part_goes_to_the_details():
    state = wizard.step({"kind": {"options": ["firmware", "software"]}})
    places = {g["id"]: g["place"] for g in state["groups"]}
    assert places["device_type"] == "which" and places["software_type"] == "details"


# ---------------------------------------------------------------- the route

@pytest.mark.parametrize("kind", [o.id for o in CATALOG.questions[0].options])
def test_a_smaller_size_is_a_shorter_route_with_the_same_end(kind):
    sizes = [wizard.step({"kind": {"option": kind}}, route={"size": n})["assembled"]["route"] for n in (1, 2, 3)]
    assert len(sizes[0]) < len(sizes[1]) < len(sizes[2]), [len(s) for s in sizes]
    assert {s[-1]["terminal"] for s in sizes} == {True} and [s["id"] for s in sizes[2]] == ProductionTracks().stage_ids(kind)
    for short, long in zip(sizes, sizes[1:]):
        assert {s["id"] for s in short} <= {s["id"] for s in long}
    for stage in sizes[1]:
        assert stage["todo"], f"{stage['id']}: nothing to do is written for it"


def test_every_stage_a_card_adds_has_its_place_in_the_route():
    """Whatever is ticked alone, its stage comes right where the data puts it, at each size it is meant for."""
    parents = {q.id: q for q in CATALOG.questions}
    for q in CATALOG.questions:
        for o in q.options:
            for stage in o.effects.stages:
                answers, up = {q.id: {"option": o.id}}, q
                while up.when:
                    parent, options = next(iter(up.when.items()))
                    answers[parent] = {"option": options[0]}
                    up = parents[parent]
                for size in range(stage.min_size, 4):
                    ids = route(wizard.step(answers, route={"size": size}))
                    assert stage.id in ids and stage.after in ids, (stage.id, size, ids)
                    assert ids.index(stage.after) < ids.index(stage.id) < len(ids) - 1, (stage.id, size, ids)


def test_every_need_of_the_data_is_known_and_every_text_to_do_has_a_stage():
    tracks = ProductionTracks()
    known = {i for t in tracks.list_tracks() for i in tracks.stage_ids(t["id"])}
    for q in CATALOG.questions:
        for e in [o.effects for o in q.options] + ([q.otherwise] if q.otherwise else []):
            assert [n for n in [*e.needs, *e.handy] if needs.find(n) is None] == [], q.id
            assert {*e.todo, *e.replaces, *(s.after for s in e.stages)} <= known, q.id


def test_the_owner_takes_a_stage_out_puts_it_back_and_adds_his_own():
    answers = {"kind": {"option": "software"}}
    mine = [{"id": "own:a", "title": " Показать другу "}, {"id": "own:b", "title": "Второй показ"}]
    whole = wizard.step(answers, route={"size": 3})
    victim = whole["assembled"]["route"][1]
    less = wizard.step(answers, route={"size": 3, "cut": [victim["id"]], "own": mine})
    assert victim["id"] not in route(less) and less["assembled"]["cut"] == [{"id": victim["id"], "title": victim["title"]}]
    assert route(less)[-3:] == ["own:a", "own:b", "software:closeout"], "before the closing one, in his order"
    own = less["assembled"]["route"][-3]
    assert own["title"] == "Показать другу" and own["from"] == "ваш этап"
    assert route(wizard.step(answers, route={"size": 3, "cut": [], "own": []})) == route(whole)
    short = wizard.step(answers, route={"size": 1, "own": mine})
    assert route(short)[-2:] == ["own:a", "own:b"], "a trial has no closing stage: his are the last"
    with pytest.raises(ValueError, match="Свой этап"):
        wizard.step(answers, route={"own": [{"id": "software:goal", "title": "подмена"}]})


def test_a_thing_to_do_at_a_stage_that_is_out_moves_to_the_next_one():
    answers = {"kind": {"option": "game"}, "genre": {"option": "strategy"}}
    texts = {size: {row["text"] for s in wizard.step(answers, route={"size": size})["assembled"]["route"]
                    for row in s["todo"] if row.get("from") == "Стратегия"} for size in (1, 2, 3)}
    assert texts[1] and texts[1] == texts[2] == texts[3], "a trial has fewer stages, not fewer things to do"


def test_parts_meet_in_one_stage_and_wait_for_what_they_need():
    state = wizard.step({"kind": {"options": ["firmware", "cad", "print"]}}, size=3)
    stages = {s["id"]: s for s in state["assembled"]["route"]}
    assert {s["track"] for s in stages.values() if s["side"]} >= {"cad", "print"}
    joined = [s for s in stages.values() if s["from"] == "несколько частей"]
    assert len(joined) == 1 and joined[0]["todo"], "the parts are put together once"
    ids = list(stages)
    assert ids.index(joined[0]["id"]) > max(i for i, sid in enumerate(ids) if stages[sid]["track"] in ("cad", "print"))
    small = wizard.step({"kind": {"options": ["firmware", "cad", "print"]}}, route={"size": 1})
    assert len(small["assembled"]["route"]) < len(stages) and small["assembled"]["route"][-1]["terminal"]


def test_the_page_and_the_route_that_is_set_are_the_same(tmp_path):
    from buildbible.onboarding.route import route_state
    answers = {"kind": {"options": ["firmware", "cad", "print"]}, "device_type": {"option": "battery"}}
    say = {"size": 2, "cut": [], "own": [{"id": "own:x", "title": "Показать"}]}
    shown = wizard.step(answers, route=say)["assembled"]["route"]
    made = wizard.create(tmp_path / "state", tmp_path / "state" / "bb.db", answers, "Часы", folder=str(tmp_path / "clock"), route=say)
    from pathlib import Path
    stages = route_state(Path(made["companion"]))["stages"]
    assert [(s["id"], s["title"], s["terminal"]) for s in stages] == [(s["id"], s["title"], s["terminal"]) for s in shown]
    told = wizard.stage_todo(Path(made["companion"]), [s["id"] for s in stages])
    assert told == {s["id"]: s["todo"] for s in shown}


def test_the_full_plan_is_the_one_projects_already_have():
    """Size, own stages and skipping are additions: a plan made without them keeps its identity."""
    tracks = ProductionTracks()
    plain = tracks.preview("Цель", ["game", "film"])
    assert plain == tracks.preview("Цель", ["game", "film"], sizes={}, cut=[], added=[], titles={})
    assert {s["id"] for s in plain["stages"]} == {*tracks.stage_ids("game"), *tracks.stage_ids("film")}
    with pytest.raises(ValueError, match="already in the route"):
        tracks.preview("Цель", ["software"], added=[AddedStage(id="software:goal", title="x")])


def test_todo_of_a_route_made_outside_the_wizard_comes_from_the_track(tmp_path):
    from buildbible.onboarding.adopt import adopt_project
    product = tmp_path / "p"
    product.mkdir()
    adopt_project(product, tmp_path / "c", db_path=tmp_path / "state" / "bb.db")
    tracks = ProductionTracks()
    stage = next(i for i in tracks.stage_ids("software") if tracks.stage_todo(i))
    assert wizard.stage_todo(tmp_path / "c", [stage]) == {stage: [{"text": t} for t in tracks.stage_todo(stage)]}
    (tmp_path / "c" / "studio").mkdir(exist_ok=True)
    (tmp_path / "c" / "studio" / "setup.json").write_text(
        json.dumps({"route": {"todo": {stage: "не список"}}}), encoding="utf-8")
    assert wizard.stage_todo(tmp_path / "c", [stage])[stage], "a damaged list does not hide the track's words"
