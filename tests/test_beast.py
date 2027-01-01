"""Движение зверя с ролика: лапы стоят на полу, взгляд не прыгает от кадра к кадру, а неподходящий ролик отвергнут словами."""
import json
from pathlib import Path

import numpy as np
import pytest

from buildbible.extensions.motion_studio import beast, two_view
from buildbible.extensions.workbench import motion_carry
from buildbible.onboarding import engines

PACK = Path(beast.__file__).parent / "pack"
DOG = Path(beast.__file__).parent / "ui" / "figures" / "dog.glb"
FPS, ROWS, SPEED = 15, 46, .8
MORPH = np.array([.3, 0, .05, -.3, 0, .05, .25, .08, -.05, -.25, .08, -.05, .15, .15, .08, .17, .17, .1, .25])
HIGH = .42  # the trunk of this beast over the floor
ROOTS = ((6, 1, "Arm", 0), (6, -1, "Arm", .5), (9, 1, "UpLeg", .5), (9, -1, "UpLeg", 0))  # a trot: the legs go crosswise


def seen(bob=0.0, yaw=None):
    """What the network would tell of a beast that trots straight on: x ahead, y to the left, z up."""
    time = np.arange(ROWS) / FPS
    body = np.stack([SPEED * time, 0 * time, HIGH + bob * np.sin(9 * time)], -1)
    pts, stance = np.zeros((ROWS, 17, 3)), np.zeros((ROWS, 4))
    pts[:, 3], pts[:, 4] = body + MORPH[:3], body + MORPH[3:6]
    nose = pts[:, 3] + [.22, 0, .12]
    pts[:, 2], pts[:, 0], pts[:, 1] = nose, nose + [-.08, .03, .03], nose + [-.08, -.03, .03]
    for leg, (row, sign, kind, shift) in enumerate(ROOTS):
        phase = (time * 1.6 + shift) % 1
        stands = phase < .5
        # on the floor the paw goes back under the trunk as fast as the trunk goes on, in the air it comes forward and is lifted
        reach = SPEED / 1.6 / 2
        way = np.where(stands, reach / 2 - reach * phase / .5, -reach / 2 + reach * (phase - .5) / .5)
        up = np.where(stands, 0, .05 * np.sin(np.pi * (phase - .5) / .5))
        place = body + MORPH[row:row + 3] * [1, sign, 1]
        paw = np.stack([place[:, 0] + way, place[:, 1], up + bob * np.sin(9 * time)], -1)
        angles = np.radians(beast.STANDS[kind])
        for n in range(3):
            lengths = MORPH[(12 if kind == "Arm" else 15):][:3]
            rest = np.cumsum(np.stack([-np.sin(angles), 0 * angles, -np.cos(angles)], -1) * lengths[:, None], 0)
            share = (.35, .75, 1)[n]
            pts[:, 5 + 3 * leg + n] = place + rest[n] + (paw - place - rest[2]) * share
        stance[:, leg] = stands
    R = np.repeat(np.eye(3)[None], ROWS, 0)
    if yaw is not None:
        c, s = np.cos(yaw), np.sin(yaw)
        turn = np.stack([np.stack([c, -s, 0 * c], -1), np.stack([s, c, 0 * c], -1), np.stack([0 * c, 0 * c, 0 * c + 1], -1)], 1)
        R, pts = turn @ R, np.einsum("tij,tnj->tni", turn, pts - body[:, None]) + body[:, None]
    return {"R": R, "body": body, "pts": pts, "morph": MORPH, "stance": stance}


def paws(rest, turn, where):
    return beast._paws(rest, turn, where)


@pytest.mark.parametrize("bob", [0, .04])
def test_a_paw_that_stands_is_on_the_floor(bob):
    """The network is off in the height of the body from frame to frame: the paws take it back to the floor."""
    lifted = seen(bob)
    rest, turn, where = beast.solve(lifted, FPS)
    high = paws(rest, turn, where)
    stands = np.stack([np.interp(np.arange(len(where)) / beast.FPS, np.arange(ROWS) / FPS, s) for s in lifted["stance"].T], 1) > .95
    assert stands.sum() > 80
    assert np.quantile(np.abs(high[stands]), .9) < .015 and high.min() > -.012  # of hips half a metre high
    assert high[~stands].max() > .02  # and in the air they are lifted
    size = beast.HIPS_M / HIGH
    assert where[-1, 2] - where[0, 2] == pytest.approx(SPEED * (len(where) - 1) / beast.FPS * size, rel=.12)
    assert abs(where[:, 0]).max() < .01  # straight on


def test_a_beast_seen_from_the_side_does_not_jump_to_the_camera_and_back():
    yaw = np.zeros(ROWS)
    yaw[[3, 4, 20]] = np.radians([70, 65, -60])
    ahead = np.stack([np.sin(yaw), 0 * yaw, np.cos(yaw)])
    whole, back = beast._looks(ahead, 7)
    assert abs(np.degrees(whole)) < 1
    assert np.degrees(np.abs(yaw + back)).max() <= beast.SWAYS
    straight, shaken = beast.solve(seen(), FPS), beast.solve(seen(yaw=yaw), FPS)
    apart = np.arccos(np.clip((np.einsum("tii->t", np.swapaxes(straight[1]["Hips"], 1, 2) @ shaken[1]["Hips"]) - 1) / 2, -1, 1))
    assert np.degrees(apart).max() < beast.SWAYS + 3


def test_a_beast_that_turns_is_left_to_turn():
    yaw = np.linspace(0, np.pi / 2, ROWS)
    whole, back = beast._looks(np.stack([np.sin(yaw), 0 * yaw, np.cos(yaw)]), 7)
    assert not back.any() and np.degrees(whole) < 15  # it looks where it begins


def test_a_video_the_program_reads_wrong_is_refused_in_words():
    lifted, sure = seen(), np.full((ROWS, 17), .8)
    assert beast.doubts(lifted, sure) == []
    assert "видны плохо" in beast.doubts(lifted, sure * .3)[0]
    c, s = np.cos(np.radians(60)), np.sin(np.radians(60))
    up = {**lifted, "R": np.repeat(np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])[None], ROWS, 0), "stance": lifted["stance"] * [0, 0, 1, 1]}
    assert "на задних лапах" in beast.doubts(up, sure)[0]
    with pytest.raises(ValueError, match="меньше трёх кадров"):
        beast.solve({**lifted, **{k: lifted[k][:2] for k in ("R", "body", "pts", "stance")}}, FPS)


def test_the_movement_lies_on_a_dog_with_its_paws_on_the_floor(tmp_path):
    clip = tmp_path / "trot.glb"
    beast.write(clip, *beast.solve(seen(), FPS), "рысь")
    out = tmp_path / "out"
    out.mkdir()
    made = motion_carry._run({"motion": clip, "character": DOG}, motion_carry.CarryParams(film=False, frames=4), out, tmp_path)
    told = json.loads(made["report"].read_text(encoding="utf-8"))
    assert told["carried"] and told["speed"]["m_s"] > .3
    broken = [f["what"] for f in told["findings"] if f["kind"] in ("sink", "float", "balance", "through")]
    assert broken == []


def test_the_engine_is_for_a_beast_on_four_legs_and_is_never_the_default_one():
    engine = engines.parse_engine(json.loads((PACK / "engines" / "physfauna.json").read_text(encoding="utf-8")), PACK, "physfauna.json")
    slot = engines.parse_slot(json.loads((PACK / "slots" / "video-to-motion.json").read_text(encoding="utf-8")), "video-to-motion.json")
    every = [engines.parse_engine(json.loads(p.read_text(encoding="utf-8")), PACK, p.name) for p in sorted((PACK / "engines").glob("*.json"))]
    field = engines.params_model(slot, [e for e in every if e.slot == slot.id]).model_json_schema()["properties"]["engine"]
    assert field["enum_for"] == {engine.id: ["quad"]} and field["default"] != engine.id
    assert "CC BY-NC-SA" in engine.about  # whoever chooses it is told what its weights allow
    shown = {t["id"]: t for g in json.loads((PACK / "toolbox.json").read_text(encoding="utf-8"))["groups"] for t in g["tools"]}
    assert shown[engine.id]["bodies"] == engine.body["for"] and "CC BY-NC-SA" in shown[engine.id]["gives"]


def test_the_words_an_engine_is_for_are_checked():
    raw = json.loads((PACK / "engines" / "physfauna.json").read_text(encoding="utf-8"))
    raw["body"]["for"] = "quad"
    with pytest.raises(ValueError, match="body.for"):
        engines.parse_engine(raw, PACK, "physfauna.json")


def test_the_skeleton_bears_the_names_the_page_carries_by():
    rest, turn, _ = beast.solve(seen(), FPS)
    assert set(rest) == set(turn) and set(rest) <= {name for name, _ in two_view.NAMES}
