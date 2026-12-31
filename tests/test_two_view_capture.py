"""A movement read from a video that shows the figure twice (front and side), and the face that comes with it.

The figure is made here by numbers, so what has to come out is known: no video and no network is needed.
"""
import importlib.util
import json
import math
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

EXTENSIONS = Path(__file__).resolve().parents[1] / "src" / "buildbible" / "extensions"


def load(rel):
    path = EXTENSIONS / rel
    spec = importlib.util.spec_from_file_location(f"capture_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tv = load("motion_studio/two_view.py")
hf = load("motion_studio/hand_fit.py")
film = load("motion_studio/film_capture.py")
worker = load("media_workbench/face_worker.py")
face = load("media_workbench/face_track.py")

FPS = 24


# ---- the figure ------------------------------------------------------------------------------------------------

def walker(n=72, swing=.5, late=0.):
    """A figure that walks on the spot: 133 points (x to its left, y up, z ahead) by frame, and the angles of its thighs."""
    t = np.arange(n) / FPS * 2 * math.pi + late
    p = np.zeros((n, 133, 3))

    def put(j, x, y, z):
        p[:, j] = np.stack(np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float), np.asarray(z, float), t)[:3], 1)
    thighs = {}
    for side, s, phase in (("L", 1, 0), ("R", -1, math.pi)):
        a = swing * np.sin(t + phase)                    # the thigh ahead
        k = .1 + .5 * np.clip(np.cos(t + phase), 0, 1)   # the knee bent while the leg goes forward
        thighs[side] = a
        hip, knee, ankle, big, small, heel = [getattr(tv, f"{v}_{side}") for v in ("HIP", "KNE", "ANK", "BIG", "SMALL", "HEEL")]
        put(hip, 10 * s, 100, 0)
        put(knee, 10 * s, 100 - 45 * np.cos(a), 45 * np.sin(a))
        y, z = 100 - 45 * np.cos(a) - 45 * np.cos(a - k), 45 * np.sin(a) + 45 * np.sin(a - k)
        put(ankle, 10 * s, y, z)
        put(big, 9 * s, y - 8, z + 16)
        put(small, 14 * s, y - 8, z + 13)
        put(heel, 10 * s, y - 8, z - 6)
        b = -.8 * a                                      # the arm of the same side goes the other way
        sho, elb, wri = [getattr(tv, f"{v}_{side}") for v in ("SHO", "ELB", "WRI")]
        put(sho, 18 * s, 150, 0)
        put(elb, 21 * s, 150 - 28 * np.cos(b), 28 * np.sin(b))
        y, z = 150 - 28 * np.cos(b) - 26 * np.cos(b + .3), 28 * np.sin(b) + 26 * np.sin(b + .3)
        put(wri, 22 * s, y, z)
        first = tv.HAND[side]
        put(first, 22 * s, y, z)
        for f in range(5):
            for i in range(4):
                put(first + 1 + f * 4 + i, 22 * s - s * .5 * i, y - 5 - 3 * i, z + 4 - 2 * f)
        put(getattr(tv, f"EAR_{side}"), 8 * s, 172, 0)
        put(getattr(tv, f"EYE_{side}"), 4 * s, 175, 8)
    put(tv.NOSE, 0, 171, 11)
    p[:, 23:91] = p[:, [tv.NOSE]]
    return p, thighs


def filmed(p, noise=.25):
    """The figure as the two halves of the picture show it: (front, side), x and y in pixels, how sure."""
    shake = np.random.default_rng(3).normal(0, noise, (2, *p.shape[:2], 2))
    sure = np.full(p.shape[:2], .9)
    front = np.stack([300 + p[..., 0], 400 - p[..., 1], sure], -1)
    side = np.stack([800 + p[..., 2], 400 - p[..., 1] - .02 * p[..., 0], sure], -1)
    front[..., :2] += shake[0]
    side[..., :2] += shake[1]
    return front, side


def thigh_of(turn, rest, side):
    """How far the thigh is ahead, in radians, from the turns of the skeleton that came out."""
    name, knee = ("LeftUpLeg", "LeftLeg") if side == "L" else ("RightUpLeg", "RightLeg")
    d = np.einsum("tij,j->ti", turn[name], tv.unit(rest[knee] - rest[name]))
    return np.arctan2(d[:, 2], -d[:, 1])


def off_by(a, b):
    return math.degrees(float(np.quantile(np.abs(a - b), .95)))


def test_two_views_give_the_walk_back():
    p, thighs = walker()
    rest, turn, where, report, _shown = tv.solve(filmed(p))
    assert report["exchanged"] == 0 and not report["opposite"]
    assert off_by(thigh_of(turn, rest, "L"), thighs["L"]) < 5
    assert off_by(thigh_of(turn, rest, "R"), thighs["R"]) < 5
    assert set(report["hands"]) == {"L", "R"} and min(report["hands"].values()) > .9
    got = tv.walk(rest, turn, where)
    k = tv.HIPS_M / 100
    ankle = p[:, tv.ANK_L] * k - [0, p[:, tv.SOLES, 1].min() * k, 0]
    assert np.quantile(np.linalg.norm(got["LeftFoot"] - ankle, axis=1), .95) < .05  # metres, the hips stand at .95


def test_the_order_of_the_views_does_not_matter():
    p, _ = walker()
    front, side = filmed(p)
    a, b = tv.sort_views([side, front])
    assert a is front and b is side
    with pytest.raises(ValueError, match="двух видов"):
        tv.sort_views([front])


def test_legs_the_network_mixed_up_for_a_while_get_their_names_back():
    p, thighs = walker()
    front, side = filmed(p)
    legs_l, legs_r = map(list, tv.CHAINS[0])
    side[20:45][:, legs_l + legs_r] = side[20:45][:, legs_r + legs_l]
    rest, turn, _where, report, _shown = tv.solve((front, side))
    assert report["exchanged"] >= 20 and not report["opposite"]
    assert off_by(thigh_of(turn, rest, "L"), thighs["L"]) < 8
    assert off_by(thigh_of(turn, rest, "R"), thighs["R"]) < 8


def test_halves_that_contradict_each_other_still_give_a_walk_and_not_an_amble():
    """The side half is drawn with the other leg and the other arm ahead. The front half is the truth, and the arm and the
    leg of one side go apart: put together limb by limb they would go together."""
    (p, thighs), (other, _) = walker(), walker(late=math.pi)
    front, side = filmed(p)[0], filmed(other)[1]
    side[:, tv.LEFT_SIDE, 2] = .5  # it looks to the right of the picture: its left side is the far one
    rest, turn, where, report, _shown = tv.solve((front, side))
    got = tv.walk(rest, turn, where)
    assert report["opposite"] and report["exchanged"] == len(p)
    for letter, leg in (("Left", "L"), ("Right", "R")):
        assert off_by(thigh_of(turn, rest, leg), thighs[leg]) < 8
        hand = got[f"{letter}Hand"][:, 2] - got["Hips"][:, 2]
        assert np.corrcoef(hand, thigh_of(turn, rest, leg))[0, 1] < -.6, letter


def kneeler(n=96):
    """It stands and then goes down on its right knee: the left foot is ahead and just lifted, the right one behind on its toes."""
    p, _ = walker(n)
    p = np.repeat(p[:1], n, 0)
    down = p.copy()
    down[..., 1] -= 45
    for j, at in {tv.KNE_L: (10, 57, 45), tv.ANK_L: (10, 22, 60), tv.BIG_L: (9, 32, 76), tv.SMALL_L: (14, 30, 74), tv.HEEL_L: (10, 12, 58),
                  tv.KNE_R: (-10, 10, 0), tv.ANK_R: (-10, 24, -42), tv.BIG_R: (-9, 8, -50), tv.SMALL_R: (-14, 8, -47), tv.HEEL_R: (-10, 28, -52)}.items():
        down[:, j] = at
    k = np.clip((np.arange(n) - 30) / 12, 0, 1)[:, None, None]
    return p * (1 - k) + down * k


def test_a_knee_on_the_floor_seen_from_above_is_not_taken_for_the_other_leg():
    """The front camera looks from above: the foot behind is drawn far over the knee it belongs to, and by heights alone the
    names of the two legs fit better the other way round."""
    p = kneeler()
    front, side = filmed(p)
    front[..., 1] += .75 * p[..., 2]
    asked = side.copy()
    _side, _way, exchanged, _near = tv.one_scale(front, side)
    assert exchanged == 0
    rest, turn, where, _report, _shown = tv.solve((front, asked))
    got = tv.walk(rest, turn, where)
    assert got["RightLeg"][60:, 1].max() < .2 and got["LeftLeg"][60:, 1].min() > .4, "it kneels on the right knee"


def test_a_foot_the_side_view_puts_on_the_other_one_for_a_moment_stays_where_it_lies():
    """It kneels still. For three frames the side view takes the near foot for the far one as well, the front view shows
    that the foot behind did not move: neither that foot nor its shin goes up."""
    p = kneeler()
    front, side = filmed(p, noise=.1)
    front[..., 1] += .3 * p[..., 2]
    far, near = [tv.ANK_R, tv.HEEL_R, tv.BIG_R, tv.SMALL_R], [tv.ANK_L, tv.HEEL_L, tv.BIG_L, tv.SMALL_L]
    side[:, far, 2] = .55
    clean = tv.walk(*tv.solve((front, side.copy()))[:3])
    lost = side.copy()
    lost[70:73, far, :2] = side[70:73, near, :2]
    got = tv.walk(*tv.solve((front, lost))[:3])
    for bone in ("RightFoot", "RightLeg"):
        assert np.linalg.norm(got[bone] - clean[bone], axis=1)[64:80].max() < .03, bone


def test_a_foot_that_does_go_there_and_back_is_believed():
    """A quick step ahead and back is seen by the front view too, in how high the foot is; and one that stays there went there."""
    size = 170
    front, side = np.zeros((40, 133, 3)) + [100, 400, .9], np.zeros((40, 133, 3)) + [500, 400, .9]
    side[20:23, tv.ANK_R, 0] += 60
    assert np.abs(tv.not_there(front, side, size)[..., 0] - 500).max() < 1e-6
    steps = front.copy()
    steps[20:23, tv.ANK_R, 1] -= 20
    assert np.array_equal(tv.not_there(steps, side, size), side)
    side[20:, tv.ANK_R, 0] = 560
    assert np.array_equal(tv.not_there(front, side, size), side)
    blind = front.copy()
    blind[:, tv.ANK_R, 2] = .3
    side[23:, tv.ANK_R, 0] = 500
    assert np.array_equal(tv.not_there(blind, side, size), side), "the front view does not see that foot"


def test_legs_that_change_names_in_one_frame_of_the_front_view_get_them_back():
    """It hardly sees whose the soles are and takes one leg for the other from the fortieth frame to the end. A leg that is
    seen well and does cross to the other side keeps its name."""
    p, _ = walker()
    front, _side = filmed(p)
    l, r = map(list, tv.CHAINS[0])
    lost = front.copy()
    lost[40:, l + r] = front[40:, r + l]
    lost[40:, l + r, 2] = .4
    assert np.abs(tv.front_names(lost)[:, l, :2] - front[:, l, :2]).max() < 1e-6
    p[..., tv.ANK_L, 0] -= 40 * np.clip((np.arange(len(p)) - 30) / 10, 0, 1)
    crosses = filmed(p)[0]
    assert np.array_equal(tv.front_names(crosses), crosses)


def test_a_figure_that_lies_with_its_feet_to_the_camera_lies_on_its_back():
    """It falls on its back and the front view sees two soles. Behind them the network puts the left and the right of the
    shoulders, the hips and the head nearly at one place, even the other way round, and the left hand onto the right one."""
    p, _ = walker(96)
    p = np.repeat(p[:1], 96, 0)
    for s, x in (("L", 1), ("R", -1)):  # the arms spread
        for name, far in (("ELB", 46), ("WRI", 72)):
            p[:, getattr(tv, f"{name}_{s}")] = [x * far, 150, 0]
    a = np.radians(88) * np.clip((np.arange(96) - 30) / 10, 0, 1)[:, None]
    falls = np.stack([p[..., 0], p[..., 1] * np.cos(a) + p[..., 2] * np.sin(a) + 10 * np.sin(a), p[..., 2] * np.cos(a) - p[..., 1] * np.sin(a)], -1)
    front, side = filmed(falls)
    side[..., 1] -= .3 * falls[..., 0]  # this camera looks from above too: the far side of the body is drawn higher
    for l, r in ((tv.SHO_L, tv.SHO_R), (tv.HIP_L, tv.HIP_R), (tv.EAR_L, tv.EAR_R), (tv.EYE_L, tv.EYE_R)):
        front[42:, [l, r], 0] = front[42:, [l, r], 0].mean(1, keepdims=True) + [-4, 4]
        front[42:, [l, r], 2] = .33
    front[42:, [tv.WRI_L, tv.ELB_L], 0], front[42:, [tv.WRI_L, tv.ELB_L], 2] = front[42:, [tv.WRI_R], 0], .33
    rest, turn, where, _report, _shown = tv.solve((front, side))
    lies = slice(46, 96)
    for name in ("Hips", "Spine2", "Head"):
        assert turn[name][lies][:, 1, 2].min() > .8, f"{name} looks up"
        assert turn[name][lies][:, 0, 0].min() > .8, f"the left of {name} is where it was"
    assert tv.walk(rest, turn, where)["LeftHand"][lies, 0].min() > 0, "the left hand is not on the right side"


def on_its_back():
    """(front, side) of a figure that stands, falls on its back and lies with its feet to the front camera from frame 42 on."""
    p, _ = walker(96)
    p = np.repeat(p[:1], 96, 0)
    a = np.radians(88) * np.clip((np.arange(96) - 30) / 10, 0, 1)[:, None]
    return filmed(np.stack([p[..., 0], p[..., 1] * np.cos(a) + p[..., 2] * np.sin(a) + 10 * np.sin(a), p[..., 2] * np.cos(a) - p[..., 1] * np.sin(a)], -1))


def test_a_knee_and_toes_the_front_view_gives_to_both_legs_do_not_cross_them():
    """Behind the soles of a figure that lies the network sees one knee for two, and the toes of one foot for both."""
    front, side = on_its_back()
    toes = [[tv.BIG_L, tv.SMALL_L], [tv.BIG_R, tv.SMALL_R]]
    front[42:, tv.KNE_L], front[42:, toes[1]] = front[42:, tv.KNE_R], front[42:, toes[0]]
    front[42:, [tv.KNE_L, tv.KNE_R, *toes[0], *toes[1]], 2] = .4
    got = tv.walk(*tv.solve((front, side))[:3])
    for bone, way in (("LeftLeg", 1), ("RightLeg", -1), ("LeftFoot", 1), ("RightFoot", -1)):
        assert np.abs(got[bone][46:, 0] - way * .095).max() < .02, bone


def bends_ahead(got, a, b, c):
    """How far the lower bone of a limb is ahead of its upper one, degrees by frame: more for an elbow, less for a knee."""
    up, low = tv.unit(got[b] - got[a]), tv.unit(got[c] - got[b])
    return np.degrees(np.arctan2(low[:, 2], -low[:, 1]) - np.arctan2(up[:, 2], -up[:, 1]))


@pytest.mark.parametrize("side", ("L", "R"))
def test_an_elbow_the_side_view_guesses_behind_the_body_bends_its_own_way(side):
    """From the front an arm looks the same whether its elbow goes ahead or back; hidden in the side view it is put ahead."""
    p, _thighs = walker()
    front, view = filmed(p)
    shoulder, elbow, wrist = (getattr(tv, f"{v}_{side}") for v in ("SHO", "ELB", "WRI"))
    line = (view[..., shoulder, 0] + view[..., wrist, 0]) / 2
    view[24:40, elbow, 0], view[:, elbow, 2] = line[24:40] + 11, .5
    rest, turn, where, _report, shown = tv.solve((front, view))
    got, name = tv.walk(rest, turn, where), {"L": "Left", "R": "Right"}[side]
    ahead = bends_ahead(got, f"{name}Arm", f"{name}ForeArm", f"{name}Hand")
    assert ahead.min() > -5, ahead.round()
    k = tv.HIPS_M / 100
    true = p[:, elbow] * k - [0, p[:, tv.SOLES, 1].min() * k, 0]
    assert np.linalg.norm(got[f"{name}ForeArm"] - true, axis=1)[24:40].max() < .09  # it was .2 away on the wrong side


def test_a_straight_leg_drawn_a_little_bent_back_does_not_bend_back():
    p, _thighs = walker(swing=.15)
    really = bends_ahead(p.transpose(1, 0, 2), tv.HIP_L, tv.KNE_L, tv.ANK_L)  # the step it begins with is on a bent leg
    p[:, tv.KNE_L, 2] = (p[:, tv.HIP_L, 2] + p[:, tv.ANK_L, 2]) / 2 - 7
    got = tv.walk(*tv.solve(filmed(p))[:3])
    against = bends_ahead(got, "LeftUpLeg", "LeftLeg", "LeftFoot")
    assert against.max() < 3, against.round()  # as drawn it was 16 against the joint
    assert (against > np.minimum(really - 3, -12)).all(), (against - really).round()  # nor is that turned over into a bend of its own


@pytest.mark.parametrize("tilt", (0, 14))
@pytest.mark.parametrize("aside", (0, 75))
def test_the_head_is_tilted_as_the_view_that_sees_both_ears_shows_it(tilt, aside):
    """The far ear and eye are behind the head, a network guesses them too high: that alone is no head leaned to one side."""
    p = stander()
    head = [tv.NOSE, tv.EYE_L, tv.EYE_R, tv.EAR_L, tv.EAR_R]
    a, b, neck = math.radians(tilt), math.radians(aside), np.array([0, 160, 0])
    roll = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    yaw = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    p[:, head] = (p[:, head] - neck) @ (yaw @ roll).T + neck
    p[:, 23:91] = p[:, [tv.NOSE]]
    front, side = filmed(p)
    far = [tv.EAR_R, tv.EYE_R]  # turned to its left, it hides these from the front camera; else one of the sides from the side one
    (front if aside else side)[:, far, 1] -= 4
    _rest, turn, *_ = tv.solve((front, side))
    line = turn["Head"][..., 0]
    assert abs(float(np.median(np.degrees(np.arcsin(line[:, 1])))) - tilt) < 2.5


def test_two_shoulders_at_one_place_are_not_a_body_that_moved_aside():
    front, side = on_its_back()
    front[42:, tv.SHO_L] = front[42:, tv.SHO_R]
    front[42:, [tv.SHO_L, tv.SHO_R], 2] = .33
    got = tv.walk(*tv.solve((front, side))[:3])
    for bone, way in (("LeftArm", 1), ("RightArm", -1)):
        assert np.abs(got[bone][46:, 0] - way * .171).max() < .02, bone


def test_limbs_at_one_height_keep_the_names_the_network_gave_them():
    """Both hands lie on the knees and one view has them a little higher: that is no reason to change left and right."""
    p, _ = walker()
    p = np.repeat(p[:1], len(p), 0)
    for s in ("L", "R"):
        p[:, getattr(tv, f"WRI_{s}")] = [15 if s == "L" else -15, 101, 24 if s == "L" else 18]
    front, side = filmed(p)
    front[20:50, tv.WRI_L, 1] -= 2
    side[20:50, tv.WRI_R, 1] -= 2
    assert tv.one_scale(front, side)[2] == 0


def test_a_figure_that_lies_near_the_camera_does_not_get_longer_legs():
    """It stands for a third of the clip and then lies, drawn a quarter larger. Measured where it lies its legs would be so long
    that it could stand only with bent knees."""
    p, thighs = walker(120)
    lies = np.stack([p[..., 0] * 1.25, 22 + p[..., 2] * 1.25, 90 - p[..., 1] * 1.25], -1)
    k = np.clip((np.arange(120) - 40) / 10, 0, 1)[:, None, None]
    rest, turn, _where, report, _shown = tv.solve(filmed(p * (1 - k) + lies * k))
    leg, trunk = rest["LeftUpLeg"][1] - rest["LeftFoot"][1], rest["LeftArm"][1] - rest["LeftUpLeg"][1]
    assert abs(leg / trunk - 90 / 50) < .08
    assert off_by(thigh_of(turn, rest, "L")[:36], thighs["L"][:36]) < 6
    assert report["lens"]["larger"][1] > 1.15


def bent(p, degrees):
    """The figure with everything over its hips leaned ahead by so many degrees, by frame."""
    a, over = np.radians(np.broadcast_to(degrees, len(p)))[:, None], p[..., 1] > 101
    y, z = p[..., 1] - 100, p[..., 2]
    return np.where(over[..., None], np.stack([p[..., 0], 100 + y * np.cos(a) - z * np.sin(a), y * np.sin(a) + z * np.cos(a)], -1), p)


def lean_of(rest, turn, where):
    """How far the line from the hips to the neck leans ahead, degrees by frame."""
    got = tv.walk(rest, turn, where)
    v = got["Neck"] - got["Hips"]
    return np.degrees(np.arctan2(v[:, 2], v[:, 1]))


def test_one_who_hunches_most_of_the_time_is_not_taken_for_standing_straight():
    """A drawn figure leans a little back when it stands straight, and every lean counts from there. One who stands so for
    a moment and then hunches, the head down, has its trunk upright just then: it would come out leaning back all through
    the clip."""
    p, _ = walker(96, swing=.02)
    hunch = np.clip((np.arange(96) - 24) / 8, 0, 1)
    p[:, [tv.NOSE, tv.EAR_L, tv.EAR_R, tv.EYE_L, tv.EYE_R, *range(23, 91)], 1] -= 7 * hunch[:, None]
    rest, turn, where, _report, _shown = tv.solve(filmed(bent(p, -5 + 5 * hunch)))
    lean = lean_of(rest, turn, where)
    assert abs(np.median(lean[3:20])) < 1.5 and abs(np.median(lean[40:90]) - 5) < 1.5


def test_how_a_character_stands_straight_is_known_from_its_other_videos():
    p, _ = walker(48, swing=.02)
    known = tv.figure_of(filmed(bent(p, -4)))[1]
    assert abs(math.degrees(known[0]) + 4) < 1
    never = filmed(bent(p, 6))  # bent ten degrees ahead from the first frame to the last
    alone, told = [np.median(lean_of(*tv.solve(never, stance=s)[:3])) for s in (None, known)]
    assert abs(alone) < 2 and abs(told - 8) < 2  # two degrees are left to the video itself


def test_a_head_drawn_in_between_the_shoulders_lifts_the_shoulders():
    """The neck of a skeleton does not get shorter. The hand by the head goes up with the shoulder, the one on the hip stays."""
    p, _ = walker(72, swing=.02)
    for j, at in ((tv.ELB_L, (30, 126, 8)), (tv.WRI_L, (26, 150, 16)), (tv.ELB_R, (-40, 134, -6)), (tv.WRI_R, (-22, 114, -2))):
        p[:, j] = at
    for side, wrist in (("L", tv.WRI_L), ("R", tv.WRI_R)):
        first = tv.HAND[side]
        p[:, first:first + 21] += p[:, [wrist]] - p[:, [first]]
    down = 7 * np.clip((np.arange(72) - 30) / 8, 0, 1)
    p[:, [tv.EAR_L, tv.EAR_R, tv.EYE_L, tv.EYE_R, *range(23, 91)], 1] -= down[:, None]
    p[:, tv.NOSE, 1] -= down
    rest, turn, where, _report, _shown = tv.solve(filmed(p))
    got = {name: (v - tv.walk(rest, turn, where)["Hips"]) * 100 / tv.HIPS_M for name, v in tv.walk(rest, turn, where).items()}
    went = lambda name: np.median(got[name][50:], axis=0) - np.median(got[name][5:25], axis=0)
    assert went("LeftArm")[1] > 4 and went("RightArm")[1] > 4 and abs(went("Head")[1]) < 1.5
    assert went("LeftHand")[1] > 4 and np.linalg.norm(went("RightHand")) < 1.5


def test_what_is_known_of_the_build_of_a_character_holds_for_a_take_that_shows_it_badly():
    p, _ = walker()
    known = tv.build_of(filmed(p))
    held = p.copy()  # the forearms are held forward all through the clip and drawn a third shorter than they are
    for e, w in ((tv.ELB_L, tv.WRI_L), (tv.ELB_R, tv.WRI_R)):
        held[:, w] = held[:, e] + [0, 0, 26 * .67]
    fore = lambda rest: np.linalg.norm(rest["LeftHand"] - rest["LeftForeArm"]) / np.linalg.norm(rest["LeftFoot"] - rest["LeftUpLeg"])
    alone, by_all = (fore(tv.solve(filmed(held), b)[0]) for b in (None, known))
    assert alone < .23 and abs(by_all - 26 / 90) < .03


def test_what_a_take_shows_well_it_knows_better_than_the_other_takes():
    """The same character is drawn a little differently in two videos: a leg that stands in full view is measured there."""
    p, _ = walker()
    known = tv.build_of(filmed(p))
    known[[k for k, (a, _b, _) in enumerate(tv.RODS) if a in (tv.KNE_L, tv.KNE_R)]] *= .8
    shin = lambda rest: np.linalg.norm(rest["LeftFoot"] - rest["LeftLeg"]) / np.linalg.norm(rest["LeftLeg"] - rest["LeftUpLeg"])
    alone, by_all = (shin(tv.solve(filmed(p), b)[0]) for b in (None, known))
    assert abs(by_all / alone - 1) < .06


def turned(p, angle):
    """The figure turned to its left by an angle (one for every frame), points in its own axes."""
    c, s = np.cos(angle)[:, None], np.sin(angle)[:, None]
    return np.stack([p[..., 0] * c + p[..., 2] * s, p[..., 1], p[..., 2] * c - p[..., 0] * s], -1)


def looks(turn, name="Spine2"):
    """Degrees between where the chest looks and the front camera."""
    return np.degrees(np.arccos(np.clip(turn[name][:, 2, 2], -1, 1)))


def test_a_front_figure_that_turns_aside_alone_is_not_believed():
    """The video forgets that it shows one figure: the front half turns into profile, the side one goes on as it was."""
    (p, thighs), angle = walker(96), np.radians(80) * np.clip((np.arange(96) - 30) / 12, 0, 1)
    front, side = filmed(turned(p, angle))[0], filmed(p)[1]
    rest, turn, _where, report, shown = tv.solve((front, side))
    (a, b), = report["argue"]
    assert 28 <= a <= 38 and b == 95
    assert looks(turn)[a + 4:].max() < 12, "the chest keeps the way it looked"
    assert off_by(thigh_of(turn, rest, "L"), thighs["L"]) < 8 and off_by(thigh_of(turn, rest, "R"), thighs["R"]) < 8
    trust = np.reshape(shown["sure"], (96, -1, 2))
    assert shown["argue"] == report["argue"] and trust[a:, :, 0].max() == 0 and trust[:a, :, 0].min() > .5 and trust[a:, :, 1].max() > .5


@pytest.mark.parametrize("angle", [20, -55, 90, 180])
def test_a_figure_that_turns_in_both_views_is_believed(angle):
    """The same turn, seen by both cameras: nothing is wrong, and the skeleton turns too. It stays turned for longer than it
    stood straight: the front view is still the front one, and the turn is no error of the network to be taken away."""
    p, _ = walker(96)
    both = filmed(turned(p, np.radians(angle) * np.clip((np.arange(96) - 30) / 12, 0, 1)))
    _rest, turn, _where, report, _shown = tv.solve(both)
    assert "argue" not in report
    for bone in ("Hips", "Spine2", "Head"):
        assert looks(turn, bone)[:28].max() < 5 and abs(np.median(looks(turn, bone)[50:]) - abs(angle)) < 5, bone
        side = np.sign(turn[bone][60:, 0, 2])
        assert abs(angle) == 180 or np.all(side == np.sign(angle)), bone


def stander(n=72, sway=1.5):
    """A figure that stands with both feet on the floor and sways a little over them."""
    p = np.repeat(walker(swing=0.)[0][6:7], n, axis=0)
    p[..., 0] += sway * np.sin(np.arange(n) / n * 4 * math.pi)[:, None] * np.clip(p[..., 1] / 100, 0, 1)
    return p


def near_the_side_camera(p, far=420., above=100.):
    """What a side camera that stands so far away shows: its right side is nearer, so it is larger, about the height of the camera."""
    front, side = filmed(p)
    larger = far / (far + p[..., 0])
    side[..., 1] = 400 - above - (p[..., 1] - above) * larger
    return front, side


def lowest(rest, turn, where):
    """How high the lower of the two feet is over the floor by frame, metres: the ankle less its height at rest."""
    got = tv.walk(rest, turn, where)
    return np.minimum(*[got[f"{s}Foot"][:, 1] - rest[f"{s}Foot"][1] for s in ("Left", "Right")])


HEAD = [tv.NOSE, tv.EYE_L, tv.EYE_R, tv.EAR_L, tv.EAR_R]


def test_which_way_the_side_figure_looks_is_told_by_the_whole_clip():
    """The clip begins with the head behind an arm: the network puts the nose and the eyes at the back of it, not quite sure."""
    p, thighs = walker()
    front, side = filmed(p)
    side[:20, HEAD[:3], 0] = 800 - 12
    for view in (front, side):
        view[:20, HEAD, 2] = .4
    assert tv.looks_to(front, side) == 1
    rest, turn, where, _report, _shown = tv.solve((front, side))
    assert off_by(thigh_of(turn, rest, "L"), thighs["L"]) < 6
    toes = tv.walk(rest, turn, where)["LeftToeBase"] - tv.walk(rest, turn, where)["LeftFoot"]
    assert toes[:, 2].min() > 0


def test_a_figure_that_shows_its_back_goes_away_from_the_camera():
    """Its left is on the left of the picture then, and all that is ahead of it is behind for the camera."""
    p, _ = walker()
    front, side = filmed(p * [-1, 1, -1])
    assert tv.looks_to(front, side) == 1
    rest, turn, where, _report, _shown = tv.solve((front, side))
    got = tv.walk(rest, turn, where)
    assert (got["LeftToeBase"] - got["LeftFoot"])[:, 2].max() < 0 < (got["RightUpLeg"] - got["LeftUpLeg"])[:, 0].min()


def test_a_head_nobody_sees_stays_over_the_shoulders_and_is_told():
    p, _ = walker()
    front, side = filmed(p)
    hidden = slice(24, 48)
    for view in (front, side):
        view[hidden, HEAD, 1] = 400 - 172 + np.array([-30, 25, 25, 40, 40])  # upside down, on what the hand holds before it
        view[hidden, HEAD, 2] = .33
    _rest, turn, _where, report, shown = tv.solve((front, side))
    assert turn["Head"][:, 1, 1].min() > .95 and turn["Head"][:, 2, 2].min() > .95
    (first, last), = report["guessed"]["head"]
    assert abs(first - 24) <= 1 and abs(last - 47) <= 1 and shown["guessed"] == report["guessed"]
    nose = shown["names"].index("nose")
    assert not np.any(np.array(shown["sure"]).reshape(len(p), -1, 2)[hidden, nose])


def test_a_head_no_frame_sees_is_straight_over_the_shoulders():
    """There is nothing to hold it by: its points lie anywhere from the first frame to the last."""
    p, _ = walker()
    front, side = filmed(p)
    for view in (front, side):
        view[:, HEAD, 1] = 400 - 172 + np.array([-30, 25, 25, 40, 40])
        view[:, HEAD, 2] = .33
    rest, turn, where, report, _shown = tv.solve((front, side))
    seen_rest, _, _, _, _ = tv.solve(filmed(p))
    assert report["guessed"]["head"] == [[0, len(p) - 1]]
    assert turn["Head"][:, 1, 1].min() > .95 and turn["Head"][:, 2, 2].min() > .95 and turn["Neck"][:, 1, 1].min() > .9
    assert rest["Head"][1] - rest["Neck"][1] == pytest.approx(seen_rest["Head"][1] - seen_rest["Neck"][1], rel=.5)
    assert abs(turn["LeftShoulder"][:, 1, 0]).max() < .1, "and the shoulders are not drawn up to it"


def test_a_head_one_view_sees_plainly_is_seen():
    """Of one who lies on his face the front view shows the crown only and is not sure of it, the side one sees the head."""
    front, side = filmed(walker()[0])
    front[24:48, HEAD, 2] = .4
    side[24:48, HEAD, 2] = .77
    assert "guessed" not in tv.solve((front, side))[3]


def test_a_head_thrown_back_that_is_seen_is_thrown_back():
    """For the last third of the clip: how it holds its head for most of a clip is how it stands."""
    p, _ = walker()
    ears, a = p[:, [tv.EAR_L, tv.EAR_R]].mean(1, keepdims=True), np.radians(-50) * np.clip((np.arange(len(p)) - 44) / 8, 0, 1)[:, None]
    d = p[:, HEAD] - ears
    p[:, HEAD] = ears + np.stack([d[..., 0], d[..., 1] * np.cos(a) - d[..., 2] * np.sin(a), d[..., 1] * np.sin(a) + d[..., 2] * np.cos(a)], -1)
    _rest, turn, _where, report, _shown = tv.solve(filmed(p))
    assert "guessed" not in report
    assert np.degrees(np.arctan2(turn["Head"][-10:, 1, 2], turn["Head"][-10:, 2, 2])).mean() == pytest.approx(50, abs=8)


def test_a_tail_taken_for_a_knee_leaves_the_foot_where_it_stands():
    """A tail beside a leg looks like one: the knee goes to its tip, the foot is found right."""
    p, _ = walker()
    front, side = filmed(p)
    taken = slice(20, 50)
    front[taken, tv.KNE_L, :2] = [300 + 52, 400 - 112]
    out = tv.in_reach(front, side)
    assert np.allclose(out[:, tv.ANK_L, :2], front[:, tv.ANK_L, :2])
    assert out[taken, tv.KNE_L, 2].max() <= tv.GUESS and out[:20, tv.KNE_L, 2].min() > .8
    rest, turn, where, _report, _shown = tv.solve((front, side))
    got = tv.walk(rest, turn, where)
    assert (got["LeftLeg"] - got["LeftUpLeg"])[:, 0].max() < .15  # metres aside, the tip of the tail is at .4


def test_a_leg_the_front_view_does_not_find_is_told():
    front, side = filmed(walker()[0])
    assert "guessed" not in tv.solve((front, side))[3]
    front[40:60, [tv.KNE_R, tv.ANK_R, tv.BIG_R], 2] = .25
    (first, last), = tv.solve((front, side))[3]["guessed"]["legs"]
    assert abs(first - 40) <= 1 and abs(last - 59) <= 1


def test_one_who_never_stands_straight_mostly_looks_straight_ahead():
    """The eyes of a drawn head are higher over its ears than those of a real one: without a frame to measure that by, it
    would look up all the clip. But one who does look up is not brought down."""
    level = lambda *eyes: math.degrees(tv.the_stance(None, None, .4, np.radians(eyes))[3])
    assert level(*[18] * 9) == pytest.approx(18) and level(*[60] * 9) == pytest.approx(23) and level() == pytest.approx(8)


def test_a_foot_drawn_lower_because_it_is_nearer_does_not_tilt_the_pelvis():
    """Both hips are at one height and both feet on the floor; only the side picture has the near foot lower."""
    rest, turn, where, report, _shown = tv.solve(near_the_side_camera(stander()))
    across = np.einsum("tij,j->ti", turn["Hips"], tv.unit(rest["LeftUpLeg"] - rest["RightUpLeg"]))
    assert report["lens"]["stands"] > .9
    assert np.abs(np.degrees(np.arcsin(across[:, 1]))).max() < 1.
    got = tv.walk(rest, turn, where)
    assert np.abs(got["LeftFoot"][:, 1] - got["RightFoot"][:, 1]).max() < .012


def test_a_picture_that_drifts_does_not_lift_the_figure_but_a_leap_stays():
    n = 120
    p = stander(n)
    leap = np.zeros(n)
    leap[60:72] = 30 * np.sin(np.linspace(0, math.pi, 12))
    p[..., 1] += leap[:, None]
    front, side = filmed(p)
    drift = 9 * np.sin(np.linspace(0, math.pi, n))[:, None]  # up to nine centimetres for a man of a metre eighty
    front[..., 1] -= drift
    side[..., 1] -= drift
    rest, turn, where, _report, shown = tv.solve((front, side))
    low = lowest(rest, turn, where)
    stands = np.r_[0:54, 78:n]
    assert np.abs(low[stands]).max() < .015
    assert low[60:72].max() > .8 * .3 * tv.HIPS_M
    # what the film shows is moved with the figure: whoever compares them does not see a figure that sank
    at = np.array(shown["at"]).reshape(shown["n"], -1, 4)[:, shown["names"].index("ankle_l"), 1]
    ankle = tv.walk(rest, turn, where)["LeftFoot"][:, 1]
    assert np.median(np.abs(at - ankle)[stands]) < .015


@pytest.mark.parametrize("fps", (12., 24., 60.))
def test_a_low_hop_is_as_high_in_a_video_of_any_speed(fps):
    """What stands and what moves is told by the seconds: by the frames, a foot of a fast video would always stand."""
    n = int(4 * fps)
    at = np.arange(n) / fps
    p = stander(n)
    p[..., 1] += np.where((at > 2) & (at < 2.4), 8 * np.sin((at - 2) / .4 * math.pi), 0)[:, None]
    low = lowest(*tv.solve(filmed(p), None, fps)[:3])
    assert low[(at > 2) & (at < 2.4)].max() > .75 * .08 * tv.HIPS_M
    assert np.abs(low[(at < 1.8) | (at > 2.6)]).max() < .012


def test_the_foot_a_runner_on_the_spot_stands_on_does_not_leave_the_floor():
    """A leg far ahead and a leg far behind are drawn lower and higher than they are: that is the camera and no hop."""
    p, _ = walker(96, .7)
    p[..., 1] -= p[:, [tv.HEEL_L, tv.BIG_L, tv.HEEL_R, tv.BIG_R], 1].min(1)[:, None]
    front, side = near_the_side_camera(p)
    front[..., 1] += .2 * p[..., 2]
    low = lowest(*tv.solve((front, side))[:3])
    assert low.min() > -.01 and low.max() < .025


def test_the_clip_is_a_skeleton_that_carries_its_face(tmp_path):
    p, _ = walker(30)
    rest, turn, where, _report, _shown = tv.solve(filmed(p))
    out = tmp_path / "walk.glb"
    tv.write_glb(out, rest, turn, where, FPS, "walk", {"face": {"fps": FPS}})
    data = out.read_bytes()
    size = struct.unpack("<I", data[12:16])[0]
    doc = json.loads(data[20:20 + size])
    names = {n["name"] for n in doc["nodes"]}
    assert {"mixamorig:Hips", "mixamorig:LeftUpLeg", "mixamorig:RightHand", "mixamorig:LeftHandIndex1"} <= names
    assert doc["scenes"][0]["extras"] == {"measured": True, "face": {"fps": FPS}}
    assert len(data) == struct.unpack("<I", data[8:12])[0]


# ---- what a calm movement would hide -------------------------------------------------------------------------

def test_a_hand_thrown_out_in_three_frames_is_no_error_of_the_picture():
    x = np.zeros((40, 1, 1))
    x[18:21, 0, 0] = [40, 80, 120]
    x[21:, 0, 0] = 120
    steady = tv.kept_way(x, 100)[:, 0, 0]
    assert steady[19] > .9  # far from the smooth way, but it goes there steadily
    x = np.zeros((40, 1, 1))
    x[20] = 80
    assert tv.kept_way(x, 100)[20, 0, 0] == 0  # a point that jumped aside and back


def test_the_front_view_does_not_tell_how_high_a_heel_is():
    """From the front a heel is behind its foot, a model puts it on the floor. The side view sees it lifted."""
    p, _ = walker()
    dip = .35 * (1 + np.sin(np.arange(len(p)) / FPS * 2 * math.pi))
    for foot in "LR":  # the foot turns round its ankle, toes down
        ankle = p[:, getattr(tv, f"ANK_{foot}")]
        for name in ("HEEL", "BIG", "SMALL"):
            y, z = (p[:, getattr(tv, f"{name}_{foot}")] - ankle)[:, 1:].T
            p[:, getattr(tv, f"{name}_{foot}"), 1:] = ankle[:, 1:] + np.stack([y * np.cos(dip) - z * np.sin(dip), y * np.sin(dip) + z * np.cos(dip)], 1)
    front, side = filmed(p, noise=0)
    front[:, [tv.HEEL_L, tv.HEEL_R], 1] = front[:, [tv.BIG_L, tv.BIG_R], 1]
    rest, turn, *_ = tv.solve((front, side))
    ahead = turn["LeftFoot"] @ np.array([0, 0, 1.])
    dips, want = -np.degrees(np.arcsin(ahead[:, 1])), np.degrees(dip)
    assert np.quantile(np.abs(dips - want), .9) < 6, np.abs(dips - want).max()


def test_a_figure_that_sits_has_its_hip_joints_over_the_floor():
    """Of a figure that sits a model puts the hips on the floor, the way its clothes lie; the joint is higher."""
    p, _ = walker(48)
    sits = p.copy()
    for side in "LR":
        s = 1 if side == "L" else -1
        for name, y, z in (("HIP", 0, 0), ("KNE", 8, 44), ("ANK", 7, 88), ("HEEL", 0, 90), ("BIG", 18, 92), ("SMALL", 17, 92), ("SHO", 50, -2)):
            sits[24:, getattr(tv, f"{name}_{side}")] = [(18 if name == "SHO" else 10) * s, y, z]
        for name in ("ELB", "WRI", "EAR", "EYE"):
            sits[24:, getattr(tv, f"{name}_{side}"), 1] -= 100
        sits[24:, tv.HAND[side]:tv.HAND[side] + 21, 1] -= 100
    sits[24:, [tv.NOSE, *range(23, 91)], 1] -= 100
    rest, turn, where, *_ = tv.solve(filmed(sits))
    high = tv.walk(rest, turn, where)["LeftUpLeg"][30:, 1] / rest["Hips"][1]
    assert .06 < np.median(high) < .2


def test_the_clip_keeps_what_the_video_shows_beside_what_was_made_of_it():
    p, _ = walker(30)
    rest, *_, shown = tv.solve(filmed(p))
    assert shown["n"] == 30 and len(shown["at"]) == 30 * len(shown["names"]) * 4 == 2 * len(shown["sure"])
    assert {k: len(v) for k, v in shown["hands"].items()} == {"L": 30, "R": 30}
    k = tv.HIPS_M / 100
    at = np.array(shown["at"]).reshape(30, -1, 4)[:, shown["names"].index("wrist_l")]
    assert np.abs(at[:, 0] - 22 * k).max() < .03
    assert np.corrcoef(at[:, 3], p[:, tv.WRI_L, 2])[0, 1] > .98
    assert shown["reach"]["arm"] == pytest.approx(54 * k, abs=.03)


# ---- the hands -------------------------------------------------------------------------------------------------

def shown_hand(turns, joints, size=20., over=100., noise=.02, letters="LR"):
    """Hands made by numbers: what both pictures show of them. ``turns`` are rotation vectors of the wrist by frame."""
    n, rng = len(turns), np.random.default_rng(5)
    plain = np.broadcast_to(np.eye(3), (n, 3, 3))
    out = {"goal": {}, "plain": {}, "over": {}, "palm": {}, "points": {}}
    for letter in letters:
        s = np.full(n, 1. if letter == "L" else -1.)
        palm = hf.exp(np.asarray(turns, float) * ([1, 1, 1] if letter == "L" else [1, -1, -1]))
        points = hf.Shape(size).pose(s, palm, np.broadcast_to(joints, (n, 5, 3)).astype(float))[0]
        goal = points[:, :, [0, 1, 1, 2]] + rng.normal(0, noise * size, (n, 21, 4))
        out["goal"][letter], out["plain"][letter], out["over"][letter] = goal + [30 * s[0], 90, 90, 5], plain, np.full(n, over)
        out["palm"][letter], out["points"][letter] = palm, points
    return out


def fit(h, weight=None):
    n = len(next(iter(h["goal"].values())))
    return hf.fit(h["goal"], weight or {k: np.full((n, 21, 2), .8) for k in h["goal"]}, h["plain"], h["over"])


def off_turn(a, b):
    return np.degrees(np.linalg.norm(hf.log(np.swapaxes(a, 1, 2) @ b), axis=1))


OPEN = np.array([[5, 10, 15]] + [[0, 10, 12]] * 4) * math.pi / 180


def test_a_hand_seen_from_both_sides_is_given_back():
    k = np.linspace(0, 1, 14)[:, None]
    bent = OPEN.copy()
    bent[1:, 1:] = np.radians([40, 45])
    h = shown_hand(np.radians([20, 0, 10]) * (1 - k) + np.radians([60, 10, -30]) * k, bent)
    found, shape = fit(h)
    for letter in "LR":
        assert np.median(off_turn(found[letter]["palm"], h["palm"][letter])) < 8, letter
        assert np.degrees(np.abs(np.median(found[letter]["joints"][:, 1:, 1:], 0) - bent[1:, 1:])).max() < 15
    assert shape.size == pytest.approx(20, rel=.12)


def test_a_view_that_does_not_see_the_hand_does_not_spoil_it():
    """The hand hangs behind the body in the side view, the points there are a guess: a fist somewhere else."""
    k = np.linspace(0, 1, 14)[:, None]
    h = shown_hand(np.radians([20, 0, -40]) * (1 - k) + np.radians([20, 0, 20]) * k, OPEN)
    n = len(k)
    for goal in h["goal"].values():
        goal[:, :, 2:] = np.random.default_rng(1).normal(0, 4, (n, 21, 2)) + [70, 20]
    blind = {letter: np.stack([np.full((n, 21), .8), np.zeros((n, 21))], -1) for letter in "LR"}
    found, _ = fit(h, blind)
    for letter in "LR":
        miss = np.linalg.norm(found[letter]["points"][..., :2] - h["points"][letter][..., :2], axis=-1)
        assert np.median(miss) < .1 * 20, letter
        assert np.degrees(found[letter]["joints"][:, 1:, 1]).max() < 45  # nobody makes a fist of what was not seen


def test_a_hand_on_the_floor_leans_on_its_palm():
    """The pictures show a flat hand and not which way it is turned: over the floor there is one answer."""
    h = shown_hand(np.zeros((10, 3)), OPEN * .3, over=5.)
    for goal in h["goal"].values():
        goal[:, :, 1:3] = 90  # quite flat: no picture tells the back from the palm
    found, _ = fit(h)
    assert all(found[letter]["palm"][:, 1, 1].min() > .3 for letter in "LR")


def test_a_fist_is_closed_and_the_thumb_lies_over_it():
    closed = OPEN.copy()
    closed[1:, 1:] = np.radians([55, 60])  # so much a model shows of a fist: it does not see the tips
    found, _ = fit(shown_hand(np.radians([[15, 0, 0]] * 10), closed))
    for letter in "LR":
        assert np.degrees(found[letter]["joints"][:, 1:4, 1:].sum(-1)).min() > 145
        assert np.degrees(found[letter]["joints"][:, 0, 1]).min() > 35
    open_hand, _ = fit(shown_hand(np.radians([[15, 0, 0]] * 10), OPEN))
    assert np.degrees(open_hand["L"]["joints"][:, 1:4, 1:].sum(-1)).max() < 60


def test_two_hands_at_one_place_of_a_picture_are_the_near_one():
    n = 9
    one = np.concatenate([np.random.default_rng(2).uniform(0, 30, (21, 2)), np.full((21, 1), .9)], 1)
    apart = {"L": np.repeat(one[None], n, 0), "R": np.repeat(one[None], n, 0) + [100, 0, 0]}
    same = {"L": np.repeat(one[None], n, 0), "R": np.repeat(one[None], n, 0) + [2, 0, 0]}
    w = hf.weights(apart, same, near=-1)  # the right side is nearer to the side camera
    assert w["R"][..., 1].min() > .5 and w["L"][1:-1, :, 1].max() == 0
    assert w["L"][..., 0].min() > .5 and w["R"][..., 0].min() > .5
    dim = {k: v * [1, 1, .4] for k, v in apart.items()}
    assert hf.weights(dim, apart, near=1)["L"][..., 0].max() == 0


@pytest.mark.parametrize("n", [1, 2])
def test_a_piece_of_one_or_two_frames_has_hands_too(n):
    same = {k: np.full((n, 21, 3), .9) for k in "LR"}
    assert hf.weights(same, same, near=1)["L"].shape == (n, 21, 2)


# ---- the face --------------------------------------------------------------------------------------------------

REST = {"brow_in_l": (.18, .3, .1), "brow_in_r": (-.18, .3, .1), "brow_out_l": (.5, .25, 0), "brow_out_r": (-.5, .25, 0),
        "eye_l": (.3, 0, 0), "eye_r": (-.3, 0, 0), "nose": (0, -.3, .3), "lip_top": (0, -.5, .2), "lip_low": (0, -.52, .2),
        "corner_l": (.35, -.5, .1), "corner_r": (-.35, -.5, .1), "chin": (0, -1.1, .1)}


def seen_face(**moved):
    """One frame of the reader: the calm face with some of its points moved up by so much, and the head turned."""
    bow, yaw = moved.pop("pitch", 0), moved.pop("yaw", 0)
    first = moved.pop("first", {})
    p = []
    for name in face.KEYS:
        x, y, z = REST[name]
        p += [x, y + moved.get(name, 0), z]
    g = [first.get(k, v) for k, v in zip(face.GEO, (.3, .3, .7, 0, 1, 0))]
    return {"ok": 1, "s": [0.05] * len(face.ARKIT), "h": [yaw, bow, 0], "g": g, "p": [*p, 0, 0, 0, 0], "at": [.25, .1, .1]}


LOST = {"ok": 0, "s": None, "h": None, "g": None, "p": None, "at": None}


def raw_of(frames, **more):
    return face.Raw({"fps": FPS, "channels": face.ARKIT, "keys": face.KEYS, "frames": frames}, **more)


def at(track, frame, name):
    return track["data"][frame * len(track["channels"]) + track["channels"].index(name)]


def went(track, frame, name):
    names = track["moves"]["names"]
    return track["moves"]["data"][frame * len(names) + names.index(name)]


ANGRY = dict(brow_in_l=-.13, brow_in_r=-.13, brow_out_l=-.03, brow_out_r=-.03, corner_l=-.1, corner_r=-.1)


def test_brows_and_mouth_are_read_from_where_they_are():
    track = face.make_track(raw_of([seen_face()] * 12 + [seen_face(**ANGRY)] * 12), "x")
    assert at(track, 2, "browDownLeft") == 0 and at(track, 20, "browDownLeft") > .8
    assert at(track, 20, "mouthFrownRight") > .8 and at(track, 20, "mouthSmileLeft") == 0
    assert went(track, 20, "brow_in_l") == pytest.approx(-.13, abs=.005)
    assert went(track, 20, "curve") == pytest.approx(-.1, abs=.005)


def test_a_face_not_seen_for_long_goes_calm_and_a_short_gap_does_not_show():
    frames = [seen_face()] * 12 + [seen_face(**ANGRY)] * 12
    short = face.make_track(raw_of([*frames, *[LOST] * 10, *[seen_face(**ANGRY)] * 12]), "x")
    assert min(at(short, f, "browDownLeft") for f in range(16, 46)) > .8
    gone = face.make_track(raw_of([*frames, *[LOST] * 48]), "x")
    assert at(gone, 26, "browDownLeft") > .8  # it was seen a moment ago
    assert at(gone, 60, "browDownLeft") == 0 and went(gone, 60, "brow_in_l") == 0


def test_the_calm_face_of_a_character_is_the_middle_of_how_its_takes_begin():
    calm = [face.start_of(raw_of([seen_face(brow_in_l=.002 * i)] * 12)) for i in range(4)]
    furious = raw_of([seen_face(**ANGRY)] * 24)
    assert face.calm(calm[:2]) is None
    rest = face.calm([*calm, face.start_of(furious)])
    alone, known = face.make_track(furious, "x"), face.make_track(furious, "x", rest=rest)
    assert at(alone, 12, "browDownLeft") == 0  # by its own start the take is calm all through
    assert at(known, 12, "browDownLeft") > .8


def test_a_bowed_head_is_not_lowered_brows_when_the_network_sees_the_calm_face_bowed():
    """The network gives a calm drawn face a pitch of -20 degrees; its points come turned by as much."""
    def turned(frame, deg):
        c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        p = frame["p"][:36]
        q = [v for i in range(12) for v in (p[i * 3], c * p[i * 3 + 1] + s * p[i * 3 + 2], -s * p[i * 3 + 1] + c * p[i * 3 + 2])]
        return {**frame, "p": [*q, 0, 0, 0, 0], "h": [0, deg, 0]}
    raw = raw_of([turned(seen_face(), -20)] * 12 + [turned(seen_face(brow_in_l=-.1, brow_in_r=-.1), -20)] * 12)
    track = face.make_track(raw, "x")
    assert went(track, 20, "brow_in_l") == pytest.approx(-.1, abs=.01)
    assert went(track, 20, "chin") == pytest.approx(0, abs=.01)


def test_the_hidden_half_of_a_turned_face_does_what_the_seen_one_does():
    odd = dict(brow_in_l=-.1, brow_in_r=.05)  # turned to one side the right brow is only a guess
    track = face.make_track(raw_of([seen_face()] * 12 + [seen_face(yaw=-45, **odd)] * 12), "x")
    assert went(track, 20, "brow_in_r") == pytest.approx(-.1, abs=.01)
    straight = face.make_track(raw_of([seen_face()] * 12 + [seen_face(**odd)] * 12), "x")
    assert went(straight, 20, "brow_in_r") == pytest.approx(.05, abs=.01)


def test_the_pictures_of_a_character_tell_what_each_shape_moves():
    data = {"fps": 1, "channels": face.ARKIT, "keys": face.KEYS,
            "frames": [seen_face(), seen_face(brow_in_l=-.05, brow_in_r=-.05), LOST, seen_face(corner_l=.08, corner_r=.08)]}
    answer = face.cards(data, ["browDownLeft", "mouthPucker", "mouthSmileLeft"])
    assert answer["names"] == face.MOVES and set(answer["change"]) == {"browDownLeft", "mouthSmileLeft"}
    assert answer["change"]["browDownLeft"][0] == pytest.approx(-.05, abs=.001)
    assert answer["change"]["mouthSmileLeft"][answer["names"].index("curve")] == pytest.approx(.08, abs=.001)
    with pytest.raises(ValueError, match="спокойного лица"):
        face.cards({**data, "frames": [LOST, *data["frames"][1:]]}, ["a", "b", "c"])


def small_face(middle, size=60):
    """A reader that sees one face of ``size`` pixels, only when it takes enough of the piece it is shown."""
    looked = []

    def look(square):
        x, y, side = square
        looked.append(side)
        cx, cy = middle()
        if abs(cx - x) > side / 2 or abs(cy - y) > side / 2 or not .12 < size / side < .9:
            return None
        points = [(cx, cy)] * 468
        for i, (right, down) in {10: (-.5, -.5), 152: (.5, .5), 33: (-.3, -.15), 133: (-.1, -.15), 362: (.1, -.15), 263: (.3, -.15), 61: (-.15, .25), 291: (.15, .25)}.items():
            points[i] = (cx + right * size, cy + down * size)
        return {"m": np.eye(4).tolist(), "points": points}  # as the library tells it: how the head is turned, all its points
    return look, looked


def test_the_face_is_found_small_and_followed():
    place = [300.0, 120.0]
    look, looked = small_face(lambda: place)
    follow = worker.Follower(look)
    assert follow.next(1152, 768)
    searched = len(looked)
    for _ in range(30):
        place[0] += 6
        place[1] += 3
        assert follow.next(1152, 768)
    assert abs(follow.box[0] - place[0]) < 1 and abs(follow.box[1] - place[1]) < 1
    assert len(looked) - searched <= 60  # it goes with the face and does not search the picture again


def test_a_lost_face_is_found_again_elsewhere():
    place = [300.0, 120.0]
    look, _ = small_face(lambda: place)
    follow = worker.Follower(look)
    follow.next(1152, 768)
    place[:] = [-500, -500]
    assert not any(follow.next(1152, 768) for _ in range(20))
    place[:] = [900, 600]
    assert any(follow.next(1152, 768) for _ in range(14))


def test_a_hand_before_a_hidden_face_is_not_taken_for_it():
    """The head is known from the body: a "face" that the library sees on a hand or a bag away from it is let go, and
    the true one is found again as soon as it is seen."""
    place, head = [300.0, 120.0], (300, 115)
    look, _ = small_face(lambda: place)
    follow = worker.Follower(look)
    assert follow.next(1152, 768, head)
    place[:] = [240, 190]  # the bag hides the face, and there is something like a face on the hand
    assert not any(follow.next(1152, 768, head) for _ in range(20))
    assert worker.Follower(look).next(1152, 768)  # it would have been taken: where the head is, nobody said
    place[:] = [300, 122]
    assert any(follow.next(1152, 768, head) for _ in range(14))
    assert abs(follow.box[0] - 300) < 1 and abs(follow.box[1] - 122) < 1


def test_where_the_head_is_comes_from_the_points_of_the_body():
    front = np.zeros((3, 133, 3))
    front[:, :5] = [[570, 100, .9], [580, 90, .9], [560, 90, .9], [590, 95, .1], [550, 95, .8]]
    front[2, :5, 2] = .1  # nobody is seen
    heads = film.heads_of(front, (1000, 500))
    assert heads[0] == pytest.approx([.565, .0925]) and heads[2] is None


def test_what_is_found_on_a_head_that_looks_at_the_floor_is_not_a_face(tmp_path, monkeypatch):
    """The reader sees a face on a cap; the side view knows that the head looks down."""
    count = 48
    faces = [seen_face() if f < 24 else seen_face(corner_l=.1, corner_r=.1) for f in range(count)]
    found = {"fps": FPS, "channels": face.ARKIT, "keys": face.KEYS, "frames": faces}
    parts = {"face_worker": SimpleNamespace(watch=lambda *a, **k: found), "face_track": face}
    monkeypatch.setattr(film, "neighbour", lambda name, folder=None: parts[name])
    monkeypatch.setattr(film, "pictures", lambda *a: iter(()))
    for name in ("clip.mp4", "face.task"):
        (tmp_path / name).write_bytes(b"0")
    args = SimpleNamespace(video=tmp_path / "clip.mp4", face=tmp_path / "face.task", start=0, seconds=0, who="", memory=None)
    ahead, down = np.eye(3), np.array([[1, 0, 0], [0, .1, -1], [0, 1, .1]])
    front = filmed(walker(count)[0])[0]
    track, told = film.face_of(args, front, (1152, 768), FPS, count, [ahead] * 24 + [down] * 24)
    assert told["found"] == .5
    assert track["at"][30 * 3 + 2] == 0 and track["at"][10 * 3 + 2] > 0
    assert at(track, 47, "mouthSmileLeft") == 0
    # and a figure that stands aside in the front view shows a profile, whatever the solved head says
    track, told = film.face_of(args, front, (1152, 768), FPS, count, [ahead] * count, [[12, 47]])
    assert told["found"] == .25 and track["at"][12 * 3 + 2] == 0 and track["at"][11 * 3 + 2] > 0


def test_a_take_that_begins_without_a_face_is_counted_from_the_calm_face_of_the_character(tmp_path, monkeypatch):
    """A man lies on the floor, his face comes into view bowed and with half shut eyes; he looked calm in other takes."""
    count, unseen = 48, dict.fromkeys(("s", "h", "g", "p", "at")) | {"ok": 0}
    calm_face, bowed = seen_face(), seen_face(corner_l=.1, corner_r=.1)
    parts = {"face_track": face, "face_worker": None}
    monkeypatch.setattr(film, "neighbour", lambda name, folder=None: parts[name])
    monkeypatch.setattr(film, "pictures", lambda *a: iter(()))
    (tmp_path / "face.task").write_bytes(b"0")
    front, told = filmed(walker(count)[0])[0], []
    for i, frames in enumerate([[calm_face] * count] * 3 + [[unseen] * 16 + [bowed] * 32]):
        parts["face_worker"] = SimpleNamespace(watch=lambda *a, **k: {"fps": FPS, "channels": face.ARKIT, "keys": face.KEYS, "frames": frames})
        (tmp_path / f"take{i}.mp4").write_bytes(bytes([i]))
        args = SimpleNamespace(video=tmp_path / f"take{i}.mp4", face=tmp_path / "face.task", start=0, seconds=0, who="The cook", memory=tmp_path)
        track, said = film.face_of(args, front, (1152, 768), FPS, count, [np.eye(3)] * count)
        told.append(said["rest"])
    assert told == ["take", "take", "character", "character"]
    assert at(track, 40, "mouthSmileLeft") > .9 > at(track, 0, "mouthSmileLeft")  # out of sight it fades to the calm one
    assert len(film.Memory(tmp_path, "The cook").starts) == 3  # and it is not remembered as a calm one


def test_the_starts_of_takes_are_kept_for_each_character(tmp_path):
    start = {"scores": [0.1], "first": [1.0], "points": [0.0], "head": [0.0, 0.0, 0.0]}
    for i in range(3):
        film.Memory(tmp_path, "The cook").add(f"take{i}", {**start, "scores": [0.1 * i]})
    film.Memory(tmp_path, "The cook").add("take0", start)  # the same take once more does not count twice
    known = film.Memory(tmp_path, "The cook")
    assert len(known.starts) == 3
    known.starts["old"] = {"scores": [1, 2], "head": [0]}  # written by an older reader
    assert len(known.same_kind(start)) == 3
    assert not film.Memory(tmp_path, "Another").starts and not list(tmp_path.glob("*.tmp"))
    # two captures at once: both looked before either wrote
    one, two = film.Memory(tmp_path, "The cook"), film.Memory(tmp_path, "The cook")
    one.add("take3", start), two.add("take4", start)
    assert len(film.Memory(tmp_path, "The cook").starts) == 5 and not list(tmp_path.glob("*.lock"))


def test_a_memory_that_cannot_be_written_does_not_cost_the_clip(tmp_path, monkeypatch, capsys):
    import pathlib
    memory, tries = film.Memory(tmp_path, "The cook"), []

    def held(self, target):
        tries.append(target)
        raise PermissionError("another process reads it")
    monkeypatch.setattr(film.time, "sleep", lambda s: None)
    monkeypatch.setattr(pathlib.Path, "replace", held)
    memory.add("take", {"scores": [1.0]})
    assert len(tries) > 5 and "Не запомнила" in capsys.readouterr().err
    assert memory.starts == {"take": {"scores": [1.0]}} and not list(tmp_path.iterdir())
    monkeypatch.undo()
    memory.add("take", {"scores": [1.0]})
    assert film.Memory(tmp_path, "The cook").starts


def test_the_build_of_a_character_is_taken_from_the_third_take_on(tmp_path):
    both, seen = filmed(walker()[0]), []
    for i in range(3):
        (tmp_path / f"take{i}.mp4").write_bytes(bytes([i]))
        args = SimpleNamespace(video=tmp_path / f"take{i}.mp4", start=0, who="The cook", memory=tmp_path)
        seen.append(film.build_for(args, tv, both))
    assert [takes for *_, takes in seen] == [1, 2, 3] and [[v is None for v in row[:2]] for row in seen] == [[True, True], [True, True], [False, False]]
    assert np.allclose(seen[2][0], tv.build_of(both), atol=1e-3) and np.allclose(seen[2][1], tv.figure_of(both)[1], atol=1e-3)
    assert film.build_for(SimpleNamespace(**{**vars(args), "who": ""}), tv, both) == (None, None, 0)


# ---- the joints between what is seen -----------------------------------------------------------------------------

def spun(q_from, q_to):
    """Degrees between two turns, by frame."""
    return np.degrees(np.arccos(np.clip((np.einsum("tij,tij->t", q_from, q_to) - 1) / 2, -1, 1)))


def arm_of(bend, noise=0., n=40):
    """The two bones of an arm that hangs and bends by ``bend`` degrees (by frame) round the line across the body."""
    a = np.radians(np.broadcast_to(np.asarray(bend, float), n))
    first = np.tile([0, -1., 0], (n, 1))
    second = np.stack([np.zeros(n), -np.cos(a), np.sin(a)], -1)
    return first, second + np.random.default_rng(5).normal(0, noise, (n, 3))


def test_an_arm_that_is_almost_straight_does_not_spin_round_itself():
    """Its bend of five degrees is noise of the points: the axis goes over from where the arm is bent to where it is again."""
    n = 60
    bend = np.where((np.arange(n) < 15) | (np.arange(n) >= 45), 50, 4)
    first, second = arm_of(bend, .03, n)
    guess = np.tile([-1., 0, 0], (n, 1))
    axis = tv.hinge(first, second, guess)
    step = np.degrees(np.arccos(np.clip(np.sum(axis[1:] * axis[:-1], 1), -1, 1)))
    assert step.max() < 4 and np.sum(axis * guess, 1).min() > .95
    assert np.allclose(np.sum(axis * first, 1), 0, atol=1e-9)


def test_an_axis_that_turns_over_turns_the_short_way_and_not_through_nothing():
    """The arm bends to one side, is straight for a while and bends to the other one: the sleeve goes round evenly."""
    first, second = arm_of(np.concatenate([np.full(20, 50.), np.linspace(50, -50, 20), np.full(20, -50.)]), 0, 60)
    axis = tv.hinge(first, second, np.tile([-1., 0, 0], (60, 1)), within=-2)
    step = np.degrees(np.arccos(np.clip(np.sum(axis[1:] * axis[:-1], 1), -1, 1)))
    assert axis[5, 0] < -.99 and axis[-5, 0] > .99
    assert step.max() < 40


def test_where_an_arm_points_ahead_nothing_usual_judges_its_elbow():
    chest = np.tile(np.eye(3), (3, 1, 1))
    _, clear = tv.elbow_way(np.array([[0, -1., 0], [0, .3, 1.], [1., 0, 0]]), chest)
    assert clear[:, 0].tolist() == [1, 0, 1]
    # raised so, it bends the hand back to the head, against what is usual: that is believed
    n = 30
    first = np.tile(tv.unit(np.array([0, .3, 1.])), (n, 1))
    second = np.tile(tv.unit(np.array([0, 1., .1])), (n, 1))
    guess = np.tile([1., 0, 0], (n, 1))
    truth = tv.unit(np.cross(first, second))
    assert np.sum(tv.hinge(first, second, guess, clear=np.zeros((n, 1))) * truth, 1).min() > .99


def test_a_joint_one_view_puts_elsewhere_is_believed_by_the_other():
    """The body hides the elbow in the side view, and there it is now here, now a hand lower. The arm does not move."""
    p, _ = walker(swing=0.)
    front, side = filmed(p, noise=.1)
    front[:, tv.ELB_R, 2], side[:, tv.ELB_R, 2] = .75, .35
    side[::3, tv.ELB_R, 1] += 40
    side[::3, tv.ELB_R, 0] += 25
    rest, turn, *_ = tv.solve((front, side))
    still = turn["RightArm"]
    assert spun(still[1:], still[:-1]).max() < 3
    clean, there, *_ = tv.solve(filmed(p, noise=.1))
    assert np.median(spun(still, there["RightArm"])) < 12
    seen = np.zeros((2, tv.BODY, 4)) + 100
    seen[0, :, 1], seen[1, 0, 1] = 100, 200
    seen[1, tv.ELB_R, 2] = 150
    sure = np.full((2, tv.BODY, 4), .5)
    sure[:, tv.ELB_R, 2:] = .05
    out = tv.one_place(seen, sure)
    assert out[1, tv.ELB_R].tolist() == [.5, .5, 0, 0] and out[0, tv.ELB_R].tolist() == sure[0, tv.ELB_R].tolist()


def test_a_limb_is_led_to_where_its_end_was_seen():
    start, axis = np.zeros((4, 3)), np.tile([1., 0, 0], (4, 1))
    end = np.array([[0, -.8, .1], [0, -.5, .3], [.1, -.3, 0], [0, -3., 0]])
    first, second = tv.led(start, end, axis, .5, .4)
    assert np.allclose(np.linalg.norm(first, axis=1), .5) and np.allclose(np.linalg.norm(second, axis=1), .4)
    assert np.allclose((first + second)[:3], end[:3])
    assert (np.sum(np.cross(first, second) * axis, 1)[:3] > 0).all()
    assert np.allclose(tv.unit((first + second)[3]), [0, -1, 0])  # what is too far is reached for


def test_an_ankle_does_not_turn_a_foot_over():
    n = 20
    sole, knee = np.tile([0, 0, 1.], (n, 1)), np.tile([1., 0, 0], (n, 1))
    over = np.tile([-1., .1, 0], (n, 1))
    for sure in (1., .1):
        got = tv.across_the_foot(sole, over, np.full((n, 1), sure), knee)
        angle = np.degrees(np.arccos(np.clip(got[:, 0], -1, 1)))
        assert angle.max() <= math.degrees(tv.ROLL) + 1e-6
    tilted = np.tile([math.cos(.3), math.sin(.3), 0], (n, 1))
    assert np.degrees(np.arctan2(*tv.across_the_foot(sole, tilted, np.ones((n, 1)), knee)[10, [1, 0]])) == pytest.approx(8.6, abs=1.5)


def test_feet_that_stand_put_the_whole_figure_on_one_floor(monkeypatch):
    """The picture has one sole four hundredths lower than the other one: both stand, and the floor is one."""
    front, side = filmed(stander(), noise=.1)
    for view in (front, side):
        view[:, [tv.ANK_L, tv.HEEL_L, tv.BIG_L, tv.SMALL_L], 1] += 4
    found, settle = [], tv.settle
    monkeypatch.setattr(tv, "settle", lambda *a, **k: found.append(settle(*a, **k)) or found[-1])
    tv.solve((front, side))
    p = found[-1]
    assert all(abs(np.median(p[:, a, 1] - p[:, b, 1])) < 1.5 for a, b in ((tv.BIG_L, tv.BIG_R), (tv.HEEL_L, tv.HEEL_R), (tv.ANK_L, tv.ANK_R)))
    # a foot on a step stands on something else, and a figure that never stands has no such floor
    p, stands = np.tile(p[:1], (10, 1, 1)), np.ones((10, 6), bool)
    p[:, [tv.ANK_L, tv.HEEL_L, tv.BIG_L, tv.SMALL_L], 1] -= 40
    mask, _high = tv.on_its_floor(p, stands)
    assert mask[:, tv.ANK_R].all() and not mask[:, tv.ANK_L].any()
    assert tv.on_its_floor(p, np.zeros((10, 6), bool)) is None


EAR = np.array([14., 172, 6])


def at_the_ear(p):
    """The same figure with its left hand at its ear."""
    p, hand = p.copy(), range(tv.HAND["L"], tv.HAND["L"] + 21)
    p[:, tv.ELB_L], p[:, tv.WRI_L] = [40, 158, 14], EAR - [0, 4, 0]
    p[:, hand] = EAR - [0, 4, 0] + (p[:, hand] - p[:, [tv.HAND["L"]]]) * [1, -1, 1]
    return p


def test_a_hand_at_the_head_is_told_by_the_head_and_only_there():
    p, _ = walker(swing=0.)
    rest, turn, where, _report, shown = tv.solve(filmed(p))
    assert not any(np.max(one["w"]) > 0 for one in shown["at_head"].values())
    front, side = filmed(at_the_ear(p))
    shown = tv.solve((front, side))[4]
    assert np.median(shown["at_head"]["L"]["w"]) > .9
    assert "R" not in shown["at_head"] or max(shown["at_head"]["R"]["w"]) == 0
    away = np.reshape(shown["at_head"]["L"]["from"], (-1, 3)) / (tv.HIPS_M / 100)
    assert np.linalg.norm(np.median(away, axis=0) - (EAR - [0, 4, 0] - [0, 172, 0])) < 8
    # a head nobody sees tells nothing of the hand
    for view in (front, side):
        view[:, [tv.NOSE, tv.EAR_L, tv.EAR_R, tv.EYE_L, tv.EYE_R], 2] = .5
    hidden = tv.solve((front, side))[4]["at_head"]
    assert not any(np.max(one["w"]) > 0 for one in hidden.values())


def test_the_fingers_of_a_hand_nobody_sees_stand_as_a_fan_and_not_as_a_paddle():
    h = shown_hand(np.zeros((8, 3)), OPEN)
    found, _shape = fit(h, {letter: np.zeros((8, 21, 2)) for letter in "LR"})
    for letter in "LR":
        aside = np.degrees(np.median(found[letter]["joints"][:, 1:, 0], 0))
        assert (np.diff(aside) > 4).all() and 18 < aside[-1] - aside[0] < 32, f"{letter}: {aside}"


def test_a_single_frame_is_a_capture_too():
    p, _ = walker(12)
    rest, turn, where, _report, _shown = tv.solve(tuple(view[:1] for view in filmed(p)))
    assert np.isfinite(where).all() and all(np.isfinite(t).all() for t in turn.values())


def test_all_a_capture_tells_by_frames_is_cut_with_its_clip():
    """What is left whole when a clip is cut to a cycle belongs to another moment: a hand went to the head too late."""
    from buildbible.extensions.motion_studio import loop_utils as cut
    p, _ = walker()
    more = {"filmed": {**tv.solve(filmed(at_the_ear(p)))[4], "fps": FPS}}

    def rows(one, path=()):
        if isinstance(one, dict):
            return {k: v for key, value in one.items() for k, v in rows(value, (*path, key)).items()}
        return {path: len(one)} if isinstance(one, list) and one and isinstance(one[0], (int, float)) else {}

    was, before = rows(more), more["filmed"]["n"]
    cut._cut_told(more, .5, 1., .1)
    count = more["filmed"]["n"]
    assert count == FPS + 1 and ("filmed", "at_head", "L", "w") in was
    assert {k: v / count for k, v in rows(more).items()} == {k: v / before for k, v in was.items()}
