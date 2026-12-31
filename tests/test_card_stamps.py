"""The stamp of a card: which there are, whose word it is and what an agent may answer to it."""
import json

import pytest

from buildbible.onboarding import card_fields as cf, cards, changes, conveyor_sources as cs
from buildbible.onboarding.attention import attention
from buildbible.server.app import create_app
from conftest import owner_client
from test_cards import _fields, _write, own  # noqa: F401 - the fixture
from test_conveyor import game  # noqa: F401 - the fixture

CAT, CAT_FILE = "hero:cat", "data/hero/cat.json"


@pytest.fixture
def marked(own):  # noqa: F811
    """The cards say how far they are, in words of their own."""
    companion, pid, product = own
    data = cs.load(companion)
    data["sources"][0]["card"]["fields"]["status"] = "card>status"
    cs.save(companion, data, "agent:claude")
    _write(product / "art/cat/card.json", {**json.loads((product / "art/cat/card.json").read_text(encoding="utf-8")), "status": "canonical"})
    return companion, pid, product


def _stamp(companion, name=CAT):
    return _fields(cards.card(companion, name))["status"]


def _waits(companion):
    return [i for i in attention(companion)["items"] if i["kind"] == "card_review"]


def _event(companion, source, name, value):
    """A line of the journal as an agent left it."""
    changes.record_checked(companion, "agent:old", cards.EVENT, source, f"{name} · Печать: {value}", lambda events: None, field="status", source=source, value=value)


def _said(path, word):
    _write(path, {**json.loads(path.read_text(encoding="utf-8")), "status": word})


def test_every_project_has_the_same_stamps_and_a_word_of_a_file_means_one_of_them(marked):
    companion, _, product = marked
    stamp = _stamp(companion)
    assert [o["title"] for o in stamp["options"]] == ["Черновик", "Ждёт решения", "Утверждено", "На доработку", "Отложено", "Устарело"]
    assert (stamp["value"], stamp["from"]) == ("approved", "file") and "same" not in stamp
    for word, value in (("Утверждено", "approved"), ("Approved", "approved"), ("На доработку", "rework"), ("Ждёт решения", "review"), ("DRAFT", "draft"),
                        ("WIP", "draft"), ("владелец играл", "владелец играл")):
        _said(product / "art/cat/card.json", word)
        cards._indexes.clear()   # the files are read at once, not in twenty seconds
        assert _stamp(companion)["value"] == value, word
    assert _stamp(companion, "prop:cup")["value"] is None and len(_stamp(companion, "prop:cup")["options"]) == 6


def test_the_word_of_the_project_goes_before_the_general_one(marked):
    companion, _, product = marked
    data = cs.load(companion)
    data["cards"]["words"]["status"] = {"canonical": "Канон", "shipped": "В магазине"}
    cs.save(companion, data, "agent:claude")
    titles = {o["value"]: o["title"] for o in _stamp(companion)["options"]}
    assert (titles["approved"], titles["shipped"], titles["draft"]) == ("Канон", "В магазине", "Черновик") and "canonical" not in titles
    for word, value in (("Канон", "approved"), ("в магазине", "shipped"), ("Shipped", "shipped"), ("Утверждено", "approved")):
        _said(product / "art/cat/card.json", word)
        cards._indexes.clear()
        assert _stamp(companion)["value"] == value, word


def test_the_owner_stamps_with_words_and_takes_it_back(marked):
    companion, _, product = marked
    before = (product / "art/cat/card.json").read_bytes()
    stamp = _fields(cards.set_field(companion, "owner", CAT, "status", "rework", note="глаза темнее,\n хвост короче"))["status"]
    assert (stamp["value"], stamp["note"], stamp["by"], stamp["file"]) == ("rework", "глаза темнее, хвост короче", "owner", "approved")
    assert changes.read_events(companion)[-1]["text"] == "Кот · Печать: На доработку. глаза темнее, хвост короче"
    assert "status: На доработку: глаза темнее, хвост короче [edited by owner; file: Утверждено]" in cards.as_text(cards.card(companion, CAT))
    count = len(changes.read_events(companion))
    cards.set_field(companion, "owner", CAT, "status", "rework", note="глаза темнее, хвост короче")
    assert len(changes.read_events(companion)) == count, "the same said twice is one event"
    assert _fields(cards.set_field(companion, "owner", CAT, "status", "rework", note="только хвост"))["status"]["note"] == "только хвост"
    assert "note" not in _fields(cards.set_field(companion, "owner", CAT, "status", "approved"))["status"], "words go away with their stamp"
    cards.set_field(companion, "owner", CAT, "status", "hold")
    back = _fields(cards.set_field(companion, "owner", CAT, "status", reset=True))["status"]
    assert (back["value"], back["from"]) == ("approved", "file") and (product / "art/cat/card.json").read_bytes() == before
    for field, value, note in (("personality", ["ленивый"], "слова"), ("status", None, "слова"), ("status", "hold", "я" * (cf.NOTE_MAX + 1))):
        with pytest.raises(cf.CardError, match="пояснение"):
            cards.set_field(companion, "owner", CAT, field, value, note=note)


def test_an_agent_answers_the_owner_and_does_not_decide_for_him(marked):
    companion, _, _ = marked
    agent = "agent:scout"
    with pytest.raises(PermissionError, match="«Утверждено» ставит только владелец"):
        cards.set_field(companion, agent, "prop:cup", "status", "approved")
    cards.set_field(companion, agent, CAT, "status", "canonical")   # what stands there already is not argued with
    assert _stamp(companion)["from"] == "file" and _waits(companion) == []
    cards.set_field(companion, "owner", CAT, "status", "rework", note="хвост короче")
    for value, reset in (("draft", False), ("hold", False), ("approved", False), (None, False), (None, True)):
        with pytest.raises(PermissionError):
            cards.set_field(companion, agent, CAT, "status", value, reset=reset)
    done = _fields(cards.set_field(companion, agent, CAT, "status", "review", note="хвост стал короче на треть"))["status"]
    assert (done["value"], done["by"], done["note"], done["asked"]) == ("review", agent, "хвост стал короче на треть", "хвост короче")
    (item,) = _waits(companion)
    assert (item["title"], item["text"], item["agent"], item["yes"], item["no"]) == ("Кот", "хвост стал короче на треть", "scout", "approved", "rework")
    for value, reset in (("draft", False), ("hold", False), ("deprecated", False), ("rework", False), (None, False), (None, True)):
        with pytest.raises(PermissionError):     # his word would go away from under the answer
            cards.set_field(companion, "agent:other", CAT, "status", value, reset=reset)
    again = _fields(cards.set_field(companion, agent, CAT, "status", "review", note="и ещё чуть короче"))["status"]
    assert (again["note"], again["asked"]) == ("и ещё чуть короче", "хвост короче"), "what he asked for is seen after a second answer too"
    assert [i["text"] for i in _waits(companion)] == ["и ещё чуть короче"]
    cards.set_field(companion, "owner", item["card"], item["field"], item["yes"])
    assert _waits(companion) == [] and _stamp(companion)["value"] == "approved" and "asked" not in _stamp(companion)
    with pytest.raises(PermissionError):
        cards.set_field(companion, agent, CAT, "status", "review")


def test_a_draft_of_the_owner_may_be_handed_in(marked):
    companion, _, _ = marked
    cards.set_field(companion, "owner", CAT, "status", "draft")
    cards.set_field(companion, "agent:scout", CAT, "status", "review")
    (item,) = _waits(companion)
    assert (item["yes"], item["no"]) == ("approved", "rework"), "it is sent back with words, not made a draft again"
    assert "asked" not in _stamp(companion)


def test_the_owner_says_his_word_on_what_the_file_or_an_agent_says(marked):
    companion, _, _ = marked
    mine = _fields(cards.set_field(companion, "owner", CAT, "status", "approved"))["status"]
    assert (mine["value"], mine["from"], mine["by"], mine["file"], mine["changed"]) == ("approved", "studio", "owner", "approved", False)
    count = len(changes.read_events(companion))
    cards.set_field(companion, "owner", CAT, "status", "approved")
    assert len(changes.read_events(companion)) == count, "said once is enough"
    for value in ("draft", "review"):
        with pytest.raises(PermissionError):
            cards.set_field(companion, "agent:scout", CAT, "status", value)
    assert _fields(cards.set_field(companion, "owner", CAT, "status", reset=True))["status"]["from"] == "file"
    cards.set_field(companion, "agent:scout", CAT, "status", "hold")
    assert _fields(cards.set_field(companion, "owner", CAT, "status", "hold"))["status"]["by"] == "owner"
    cards.set_field(companion, "owner", CAT, "status", reset=True)
    cards.set_field(companion, "agent:scout", CAT, "status", "review", note="готово")
    cards.set_field(companion, "owner", CAT, "status", "review", note="готово")
    assert len(_waits(companion)) == 1, "«Ждёт решения» pressed once more decides nothing"


def test_an_old_word_of_an_agent_is_no_approval(marked):
    companion, _, product = marked
    _said(product / "art/cat/card.json", "wip")
    for word in ("canonical", "approved", "Утверждено"):     # written when the field took any text
        _event(companion, CAT_FILE, "Кот", word)
        stamp = _stamp(companion)
        assert (stamp["value"], stamp["from"]) == ("draft", "file"), word
    assert _waits(companion) == []


def test_a_card_that_is_no_more_asks_for_nothing_and_a_thing_is_asked_about_once(marked):
    companion, _, product = marked
    cards.set_field(companion, "agent:scout", CAT, "status", "review", note="раз")
    thing = cards.take(companion, "owner", CAT)
    assert [i["card"] for i in _waits(companion)] == [CAT_FILE]
    cards.set_field(companion, "owner", thing, "status", "approved")
    assert _waits(companion) == []
    cards.set_field(companion, "agent:scout", "prop:cup", "status", "review")
    assert [i["title"] for i in _waits(companion)] == ["Чашка на столе"]
    _event(companion, "data/prop/lost.json", "Потеря", "review")
    assert [i["title"] for i in _waits(companion)] == ["Чашка на столе"], "nobody can decide on what is not there"


def test_the_screen_sends_the_words_with_the_stamp(marked, tmp_path):
    companion, pid, _ = marked
    client, place = owner_client(create_app(db_path=tmp_path / "bb.db")), f"/api/connected/{pid}/conveyor/card"
    got = client.post(place, json={"name": CAT, "field": "status", "value": "rework", "note": "хвост короче"})
    assert got.status_code == 200 and _fields(got.json())["status"]["note"] == "хвост короче"
    assert client.post(place, json={"name": CAT, "field": "status", "value": "rework", "note": "я" * 1001}).status_code == 422
    cards.set_field(companion, "agent:scout", CAT, "status", "review", note="короче на треть")
    waits = next(r for r in client.get("/api/attention").json() if r["id"] == pid)["items"]
    assert [(i["title"], i["text"]) for i in waits if i["kind"] == "card_review"] == [("Кот", "короче на треть")]


def test_a_wrong_stamp_in_a_catalog_is_named():
    def told(**more):
        field = {"id": "a", "title": "A", "type": "choice", "options": [{"value": "x", "title": "X", **more}]}
        return cf.problems({"schema": cf.SCHEMA, "sets": [{"id": "s", "title": "S", "for": ["*"], "fields": [field]}]})
    assert told(look="good", hint="Так", also=["y"], by="owner", ask="Что", answer="x") == []
    for wrong in ({"look": "blood"}, {"by": "agent"}, {"answer": "z"}, {"also": "y"}, {"hint": ""}, {"size": 3}):
        assert told(**wrong), wrong
