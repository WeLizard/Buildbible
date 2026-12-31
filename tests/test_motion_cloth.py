"""«Посчитать тканью» (V-135): what of a figure is cloth, how the bones repeat it, and how the Studio asks for it.

The solver itself needs a video card and a Python of its own, so it is not run here: the browser check
(``tools/e2e/motion_cloth_check.py --real``) runs the real one."""
import json
import re
from pathlib import Path

import numpy as np
import pytest
from test_motion_carry import MAN, write_walk

from buildbible.extensions.motion_studio import cloth_piece, engine_exec, toolbox
from buildbible.extensions.workbench import motion, motion_cloth
from buildbible.onboarding import engines, jobs

SIDES, ROWS, LEAD, COUNT = 24, 9, 2, 40


def turned(axis, angle):
    c, s = np.cos(angle), np.sin(angle)
    return np.array({"x": [[1, 0, 0], [0, c, -s], [0, s, c]], "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]], "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[axis])


def write_figure(folder: Path, with_bow=True):
    """Hips, two legs, a head of hair and a skirt of eight chains of two bones, as ``cloth_make.mjs`` gives them out."""
    names, parents, at = ["hips", "legL", "legR", "hair"], [-1, 0, 0, 0], [(0, 1, 0), (.09, 1, 0), (-.09, 1, 0), (0, 1.6, 0)]
    for k in range(8):
        x, z = np.sin(k * np.pi / 4), np.cos(k * np.pi / 4)
        names += [f"skirt_{k}_a", f"skirt_{k}_b"]
        parents += [0, len(names) - 2]
        at += [(.15 * x, 1, .15 * z), (.24 * x, .8, .24 * z)]
    points, slots, weights, tris = [], [], [], []

    def ring(radius, y, bones, centre=(0, 0)):
        first = len(points)
        for j in range(SIDES):
            a = 2 * np.pi * j / SIDES
            points.append((centre[0] + radius * np.sin(a), y, centre[1] + radius * np.cos(a)))
            s, w = bones(a)
            slots.append((s + [0] * 4)[:4])
            weights.append((w + [0.] * 4)[:4])
        return first

    def tube(rings):
        for a, b in zip(rings, rings[1:]):
            for j in range(SIDES):
                n = (j + 1) % SIDES
                tris.extend([(a + j, b + j, a + n), (a + n, b + j, b + n)])

    def skirt(t):
        def of(a):
            k = a / (np.pi / 4)
            low, part, deep = int(k) % 8, k % 1, min(1, max(0, 2 * t - .5))
            pairs = [(4 + 2 * low, (1 - part) * (1 - deep)), (5 + 2 * low, (1 - part) * deep), (4 + 2 * ((low + 1) % 8), part * (1 - deep)), (5 + 2 * ((low + 1) % 8), part * deep)]
            hold = 1 if t == 0 else 0
            return ([0], [1.]) if hold else ([p[0] for p in pairs], [p[1] for p in pairs])
        return of

    tube([ring(.15 + .18 * t, 1 - .4 * t, skirt(t)) for t in np.linspace(0, 1, ROWS)])
    for side, bone in ((.09, 1), (-.09, 2)):
        tube([ring(.07, y, lambda a: ([bone], [1.]), (side, 0)) for y in np.linspace(1, .1, 12)])
    tube([ring(.1, y, lambda a: ([3], [1.])) for y in (1.5, 1.6)])
    if with_bow:
        tris.append((len(points), len(points) + 1, len(points) + 2))
        points += [(.1, .95, .3), (.12, .95, .3), (.11, .98, .3)]
        slots += [[4, 0, 0, 0]] * 3
        weights += [[1., 0, 0, 0]] * 3
    way = np.zeros((LEAD + COUNT, len(names), 3, 4), "<f4")
    way[..., :3, :3] = np.eye(3)
    way[..., 3] = np.array(at)
    for f in range(LEAD, LEAD + COUNT):  # the whole figure turns
        turn = turned("y", .02 * (f - LEAD))
        way[f, :, :, :3], way[f, :, :, 3] = turn, np.array(at) @ turn.T
    back = np.zeros((len(names), 3, 4), "<f4")
    back[..., :3], back[..., 3] = np.eye(3), -np.array(at)
    for name, values, kind in (("points", points, "<f4"), ("weights", weights, "<f4"), ("back", back, "<f4"), ("way", way, "<f4"), ("slots", slots, "<u4"), ("tris", tris, "<u4")):
        np.asarray(values, kind).tofile(folder / f"{name}.{kind[1:].replace('4', '32')}")
    (folder / "figure.json").write_text(json.dumps({"names": names, "parents": parents, "owner": list(range(len(names))), "soft": list(range(4, len(names))), "loose": [3], "height": 1.65,
                                                    "count": COUNT, "sub": 1, "step": 1 / 30, "lead": LEAD - 1, "lap": None}), encoding="utf-8")
    return cloth_piece.Figure(folder)


def test_a_skirt_is_cloth_held_by_its_edge_and_a_bow_rides_on_the_bones(tmp_path):
    fig = write_figure(tmp_path)
    cloth = cloth_piece.Cloth(fig)
    assert (cloth.count, int(cloth.held.sum()), cloth.trimmings) == (SIDES * ROWS, SIDES, 1)
    assert np.allclose(cloth.at[cloth.points][cloth.held][:, 1], 1)
    # what it lies on is the legs: not the hair, not the bow, and coarser than they are drawn
    assert set(fig.lead_bone[cloth.first[cloth.body]]) == {1, 2} and 0 < len(cloth.solid) <= len(cloth.body)
    assert set(cloth.solid) <= set(cloth.body) and np.isin(cloth.solid_tris, cloth.solid).all()


def test_clothes_that_no_bone_moves_are_refused_in_words(tmp_path):
    fig = write_figure(tmp_path)
    fig.soft = []
    with pytest.raises(ValueError, match="считать не на чем"):
        cloth_piece.Cloth(fig)


def test_the_bones_find_the_moves_that_made_the_surface(tmp_path):
    """The cloth is made by known moves of the bones: the fit has to bring the surface there, and evenly from frame to frame."""
    fig = write_figure(tmp_path)
    cloth, frames = cloth_piece.Cloth(fig), LEAD - 1 + np.arange(COUNT)
    source, plain = cloth.first[cloth.points], fig.posed(frames, cloth.first[cloth.points]).astype(float)
    goal = np.zeros_like(plain)
    for f in range(COUNT):
        for k in range(4):
            slot, weight = fig.slots[source][:, k], fig.weights[source][:, k]
            for bone in np.unique(slot[weight > 0]):
                on = (slot == bone) & (weight > 0)
                swing = turned("x", .25 * np.sin(f / 6 + bone)) if bone >= 4 else np.eye(3)
                pivot = fig.way[frames[f], bone, :, 3]
                goal[f, on] += ((plain[f, on] - pivot) @ swing.T + pivot) * weight[on, None]
    bones, turns, shifts, led = cloth_piece.fit(fig, cloth, goal, frames)
    off = np.linalg.norm(led - goal, axis=-1) * 1000
    assert len(bones) == 16 and off.mean() < 3 < np.linalg.norm(plain - goal, axis=-1).mean() * 1000
    angle = np.degrees(np.arccos(np.clip((np.einsum("fbij,fbij->fb", turns[1:], turns[:-1]) - 1) / 2, -1, 1)))
    assert angle.max() < 8, "a bone does not jump from one frame to the next"
    assert np.allclose(np.linalg.det(turns), 1) and np.allclose(led[:, cloth.held], plain[:, cloth.held], atol=1e-6)


def test_a_bone_with_a_line_of_points_does_not_spin_around_it(tmp_path):
    """The turn of a chain around itself says nothing in the surface: noise of a tenth of a millimetre must not decide it."""
    fig = write_figure(tmp_path, with_bow=False)
    cloth, frames = cloth_piece.Cloth(fig), LEAD - 1 + np.arange(COUNT)
    fig.weights[:] = np.where(fig.weights >= fig.weights.max(1, keepdims=True), 1., 0)
    fig.weights /= fig.weights.sum(1, keepdims=True)
    goal = fig.posed(frames, cloth.first[cloth.points]) + np.random.default_rng(1).normal(0, 1e-4, (COUNT, cloth.count, 3))
    turns = cloth_piece.fit(fig, cloth, goal, frames)[1]
    angle = np.degrees(np.arccos(np.clip((np.einsum("fbij,fbij->fb", turns[1:], turns[:-1]) - 1) / 2, -1, 1)))
    assert angle.max() < 1


def test_a_long_movement_is_fitted_in_parts_without_a_seam(tmp_path, monkeypatch):
    monkeypatch.setattr(cloth_piece, "AT_ONCE", COUNT)
    fig = write_figure(tmp_path)
    cloth, frames = cloth_piece.Cloth(fig), LEAD - 1 + np.arange(COUNT)
    goal = fig.posed(frames, cloth.first[cloth.points]).astype(float)
    goal[:, ~cloth.held, 0] += .03 * np.sin(np.arange(COUNT) / 5)[:, None]
    whole = cloth_piece.fit(fig, cloth, goal, frames)
    monkeypatch.setattr(cloth_piece, "AT_ONCE", 15)
    parts = cloth_piece.fit(fig, cloth, goal, frames)
    assert parts[3].shape == whole[3].shape and np.abs(parts[3] - whole[3]).max() < 1e-3


ENGINE = {"id": "fixture-cloth", "title": "Проверочная ткань", "slot": "motion-cloth", "executor": "motion-cloth", "about": "", "body": {}}


def test_a_figure_without_clothes_on_bones_is_refused_before_the_solver_is_asked(monkeypatch, tmp_path):
    monkeypatch.setattr(engine_exec, "ask", lambda *_: pytest.fail("the solver was asked"))
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(ValueError, match="нет костей одежды"):
        motion_cloth.executor(lambda: None).run(engines.parse_engine(ENGINE, tmp_path, "fixture.json"), {}, {"motion": write_walk(tmp_path / "walk.glb"), "character": MAN}, {"frames": 2}, out)
    assert list(out.iterdir()) == []


def test_the_studio_offers_the_cloth_to_the_screen_and_to_an_agent():
    motion.configure(None)
    operation = jobs.OPERATIONS["motion-cloth"]
    assert operation.inputs == ["motion"] and set(operation.optional) == {"character"} and operation.gpu and operation.derives
    # the only engine of its kind is still a list to choose from: the screen reads ``enum`` and nothing else
    assert "newton-cloth" in operation.params.model_json_schema()["properties"]["engine"]["enum"]
    assert "motion-cloth" in jobs.TOOLS["motion-studio"].agent_operations
    assert "motion-cloth/newton-cloth" in {t.get("engine") for g in toolbox.groups() for t in g["tools"]}


def test_the_fabrics_are_the_same_everywhere():
    """The slot, the executor, the solver and the screen each name them: a new one has to reach all four."""
    home = Path(cloth_piece.__file__).parent
    slot = json.loads((home / "pack" / "slots" / "motion-cloth.json").read_text(encoding="utf-8"))["params"]["fabric"]["choices"]
    screen = re.findall(r"\{ id: '(\w+)'", (home / "ui" / "bench" / "cloth.mjs").read_text(encoding="utf-8").split("export const FABRICS")[1].split("];")[0])
    assert slot == list(motion_cloth.FABRICS) == list(cloth_piece.FABRICS) == screen
