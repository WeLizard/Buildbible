"""The clothes of a figure counted as cloth over its movement, and the bones of the clothes that repeat it the closest.

Runs in a Python that has numpy, NVIDIA Warp and Newton (``python -u -B cloth_piece.py request.json``), so it imports
nothing of BuildBible. The figure comes from ``cloth_make.mjs``: the points of its surface with the bones that lead them,
and where every bone stands, pose by pose — first from the rest pose into the first one, then the movement itself.

What is cloth. A point led for the most part by the bones of the clothes is free, the rest go where the skeleton leads
them. A connected piece of the surface that has both kinds is cloth held where the kinds meet; a piece that is led by the
bones of the clothes alone is held at its upper edge when it is big (an underskirt) and is a bow or a button when it is
small, whatever leads it: that rides on the bones, as it does in a game. Everything else of the figure, and the floor, is what cloth lies on.

A game moves clothes by bones, not by points. So the bones are turned and shifted until the surface they lead is as near to
the counted cloth as it can be: bone after bone takes the best rigid move for what the others leave to it, over all frames
at once — the way of "Smooth Skinning Decomposition with Rigid Bones" (Le, Deng, 2012) and of Dem Bones by Electronic Arts,
with the weights given. A thin bone leads a line of points, and a line may spin around itself: so every bone is also drawn
a little to the bone it hangs on and to itself in the frames beside.

No ``from __future__ import annotations`` here: Warp reads the types of a kernel from what is written in it.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np

# how much a cloth resists bending (N·m) and weighs (kg/m²); the shaped one stands out as if a petticoat were under it
FABRICS = {"thin": (.03, .12), "usual": (.1, .22), "dense": (.8, .45), "shaped": (20.0, .3)}
STEPS, TURNS = (10, 20, 40), 10  # steps of the solver inside one pose, the more the faster it goes; rounds inside one step
STRIDE = .0025             # metres: farther than this in one step a surface would jump through another
HUMAN = 1.65               # metres: the gaps between surfaces are given for a figure of this height
MARGIN, GAP, NEAR = .004, .003, .006  # when surfaces feel each other, how far they are kept, what lies closer at rest is one thing
REACH = .15                # metres from the free cloth: the body beyond it is left out
CELL = .012                # metres: the body is as coarse as this for the cloth
SMALL = .08                # a piece with a smaller share of the free points is a trimming
SETTLES = 2.0              # seconds of a movement that repeats before the round that is kept
ROUNDS = 14                # of the fit of the bones
TIE, FLOW = .05, .15       # how much a bone is drawn to the bone above it and to itself in the frames beside, in shares of its own points
AT_ONCE = 240              # frames fitted together: so many as the memory takes lightly
WATCH = 24                 # poses in which it is measured how much is inside the body


def say(share: float, text: str) -> None:
    print(json.dumps({"progress": round(share, 3), "say": text}, ensure_ascii=False), flush=True)


# ---- the figure ----------------------------------------------------------------------------------------------------------

class Figure:
    def __init__(self, folder: Path):
        told = json.loads((folder / "figure.json").read_text(encoding="utf-8"))
        self.names, self.parents, self.soft, self.loose, self.height = told["names"], told["parents"], told["soft"], told["loose"], float(told["height"])
        # frames that are kept, poses between two of them, seconds between two poses, poses before the movement, where a repeat begins
        self.count, self.sub, self.step, self.lead, self.lap = told["count"], told["sub"], float(told["step"]), told["lead"], told["lap"]
        owner = np.array(told["owner"])
        self.points = np.fromfile(folder / "points.f32", "<f4").reshape(-1, 3)
        self.slots = np.fromfile(folder / "slots.u32", "<u4").reshape(-1, 4).astype(np.int64)
        weights = np.fromfile(folder / "weights.f32", "<f4").reshape(-1, 4)
        self.tris = np.fromfile(folder / "tris.u32", "<u4").reshape(-1, 3).astype(np.int64)
        weights = np.where(owner[self.slots] < 0, 0, weights)
        self.weights = weights / np.maximum(1e-9, weights.sum(1, keepdims=True))
        # meshes of one skeleton name the same bones over again
        known = np.column_stack([owner, np.fromfile(folder / "back.f32", "<f4").reshape(-1, 12).round(6)])
        _, one, same = np.unique(known, axis=0, return_index=True, return_inverse=True)
        self.slots, self.owner, self.back = same.ravel()[self.slots], owner[one], known[one, 1:].reshape(-1, 3, 4)
        self.way = np.fromfile(folder / "way.f32", "<f4").reshape(-1, len(self.names), 3, 4)
        self.lead_bone = self.owner[np.take_along_axis(self.slots, self.weights.argmax(1)[:, None], 1)[:, 0]]

    def moves(self, frames):
        """What every slot does to the points at rest in these poses."""
        m, b = self.way[frames][:, np.maximum(0, self.owner)], self.back
        out = np.empty((len(m), len(b), 3, 4), "f4")
        out[..., :3] = np.einsum("fsij,sjk->fsik", m[..., :3], b[..., :3])
        out[..., 3] = np.einsum("fsij,sj->fsi", m[..., :3], b[..., 3]) + m[..., 3]
        return out

    def posed(self, frames, which):
        """The points ``which`` in these poses, as plain skinning leads them."""
        s, w, out, some = self.slots[which], self.weights[which], np.zeros((len(frames), len(which), 3), "f4"), max(1, 400_000 // max(1, len(which)))
        for start in range(0, len(frames), some):
            m = self.moves(frames[start:start + some])
            for k in range(4):
                at = m[:, s[:, k]]
                out[start:start + some] += (np.einsum("fnij,nj->fni", at[..., :3], self.points[which]) + at[..., 3]) * w[None, :, k, None]
        return out


def one_place(at, eps):
    """Points split along a seam of the texture are one point: → (the first of each, the number of the place of each)."""
    _, first, place = np.unique(np.round(at / eps).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    return first, place.ravel()


def pieces(count, tris):
    """The number of the connected piece every point belongs to."""
    own = np.arange(count)
    while True:
        low, new = own[tris].min(1), own.copy()
        for k in range(3):
            np.minimum.at(new, tris[:, k], low)
        new = new[new]
        if (new == own).all():
            return own
        own = new


class Cloth:
    """What of the figure is cloth, what of it is held, and what it lies on."""

    def __init__(self, fig: Figure):
        soft = np.isin(fig.owner, fig.soft)
        share = (fig.weights * soft[fig.slots]).sum(1)
        rest = fig.posed(np.arange(1), np.arange(len(fig.points)))[0]
        self.unit = fig.height / HUMAN
        first, place = one_place(rest, 1e-5 * self.unit)
        tris = place[fig.tris]
        tris = tris[(tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])]
        # the same triangle drawn from both sides is one triangle of the cloth
        tris = tris[np.unique(np.sort(tris, 1), axis=0, return_index=True)[1]]
        at, led = rest[first], share[first]
        own, free = pieces(len(at), tris), led >= .5
        if not free.any():
            raise ValueError("кости одежды не ведут ни одного места модели: ткань считать не на чем")
        cloth, held = np.zeros(len(at), bool), ~free
        self.trimmings = 0
        for piece in np.unique(own[free]):
            on = own == piece
            loose, tied = int((on & free).sum()), int((on & ~free).sum())
            if loose < SMALL * free.sum():  # a bow, a ribbon, a button: its bones are those of the big piece it sits on
                self.trimmings += 1
                continue
            if not tied:
                y = at[on, 1]
                held |= on & (at[:, 1] > y.max() - .06 * max(1e-6, y.max() - y.min()))  # hangs by its upper edge
            cloth |= on
        if not cloth.any():
            raise ValueError("одежда этой модели из одних мелких деталей: ткань считать не на чем")
        trims = np.isin(own, np.unique(own[free])) & ~cloth
        # hair and tails do not press on the clothes
        body = ~cloth & ~trims & ~np.isin(fig.lead_bone[first], fig.loose)
        self.first, self.at = first, at
        self.points = np.nonzero(cloth)[0]                                 # places that are cloth
        self.held = held[self.points]
        number = -np.ones(len(at), np.int64)
        number[self.points] = np.arange(len(self.points))
        self.tris = number[tris[cloth[tris].all(1)]]
        self.body_tris = tris[body[tris].all(1)]
        self.body = np.unique(self.body_tris)
        # what the cloth lies on is felt through a few millimetres of air: points of one bone in one cell are one point
        cell = np.column_stack([np.floor(at[self.body] / (CELL * self.unit)), fig.lead_bone[first[self.body]]]).astype(np.int64)
        _, chosen, group = np.unique(cell, axis=0, return_index=True, return_inverse=True)
        coarse = np.arange(len(at))
        coarse[self.body] = self.body[chosen][group.ravel()]
        t = coarse[self.body_tris]
        t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
        self.solid_tris = t[np.unique(np.sort(t, 1), axis=0, return_index=True)[1]]
        self.solid = np.unique(self.solid_tris)
        self.count = len(self.points)


# ---- the cloth -----------------------------------------------------------------------------------------------------------

def simulate(fig: Figure, cloth: Cloth, fabric: str, device: str):
    """Where every place of the cloth is in every kept frame."""
    try:
        import newton
        import warp as wp
        from scipy.spatial import cKDTree
        newton.ParticleFlags.KINEMATIC
    except (ImportError, AttributeError) as exc:
        raise ValueError(f"в этом Python нет того, чем считается ткань: нужны newton 1.9 или новее, warp-lang и scipy ({exc})") from exc

    say(.02, "Готовлю расчёт")
    wp.config.log_level = wp.LOG_WARNING
    wp.init()
    if device == "auto":
        device = "cuda:0" if wp.is_cuda_available() else "cpu"
    wp.set_device(device)
    unit, (stiff, heavy) = cloth.unit, FABRICS[fabric]
    lead, count, sub = fig.lead, fig.count, fig.sub
    # of the body only what the cloth can touch: the rest would take most of the time and change nothing
    some = np.arange(0, len(fig.way), max(1, round(.08 / fig.step)))
    plain, bodies, close = fig.posed(some, cloth.first[cloth.points]), fig.posed(some, cloth.first[cloth.solid]), np.zeros(len(cloth.solid), bool)
    for k in range(len(some)):
        close |= cKDTree(plain[k][~cloth.held]).query(bodies[k], distance_upper_bound=REACH * unit)[0] < np.inf
    near = cloth.solid[close]
    number = -np.ones(len(cloth.at), np.int64)
    number[near] = np.arange(len(near))
    body_tris = number[cloth.solid_tris[(number[cloth.solid_tris] >= 0).all(1)]]
    wide = float(np.abs(plain[..., [0, 2]]).max()) + 40 * unit
    floor = np.array([[-wide, 0, -wide], [-wide, 0, wide], [wide, 0, wide], [wide, 0, -wide]], float)

    build = newton.ModelBuilder(up_axis=newton.Axis.Y, gravity=(0.0, -9.81, 0.0))
    put = dict(pos=wp.vec3(0.0), rot=wp.quat_identity(), scale=1.0, vel=wp.vec3(0.0), particle_radius=GAP * unit)
    build.add_cloth_mesh(**put, vertices=[wp.vec3(*p) for p in cloth.at[cloth.points].astype(float)], indices=cloth.tris.ravel().tolist(),
                         density=heavy, tri_ke=2e3, tri_ka=2e3, tri_kd=1e-3, edge_ke=stiff, edge_kd=1e-2)
    still = dict(density=1.0, tri_ke=0.0, tri_ka=0.0, tri_kd=0.0, edge_ke=0.0, edge_kd=0.0)
    if len(body_tris):
        build.add_cloth_mesh(**put, **still, vertices=[wp.vec3(*p) for p in cloth.at[near].astype(float)], indices=body_tris.ravel().tolist())
    build.add_cloth_mesh(**put, **still, vertices=[wp.vec3(*p) for p in floor], indices=[0, 1, 2, 0, 2, 3])
    build.color()
    model = build.finalize()
    model.soft_contact_ke, model.soft_contact_kd, model.soft_contact_mu = 2e3, 1e-2, .25
    solids = near if len(body_tris) else near[:0]
    led = np.concatenate([np.nonzero(cloth.held)[0], cloth.count + np.arange(len(solids))])
    flags = model.particle_flags.numpy()
    flags[np.concatenate([led, cloth.count + len(solids) + np.arange(4)])] |= int(newton.ParticleFlags.KINEMATIC)
    model.particle_flags = wp.array(flags, dtype=model.particle_flags.dtype)
    solver = newton.solvers.SolverVBD(
        model, iterations=TURNS, particle_enable_self_contact=True, particle_self_contact_margin=MARGIN * unit, particle_self_contact_gap=GAP * unit,
        particle_vertex_contact_buffer_size=64, particle_edge_contact_buffer_size=128, particle_rest_shape_contact_exclusion_radius=NEAR * unit,
        collision_frequency_type={newton.solvers.SolverBase.CollisionSlot.SOFT_SELF_CONTACT: newton.solvers.SolverBase.CollisionFrequencyType.PRE_INIT})

    # the places that are led: skinned pose by pose on the device, and between two poses in a straight line
    source = cloth.first[np.concatenate([cloth.points[cloth.held], solids])]
    rows = wp.array(fig.moves(np.arange(len(fig.way))), dtype=wp.vec4)  # poses × slots × the three rows
    rest, slots, weights = wp.array(fig.points[source], dtype=wp.vec3), wp.array(fig.slots[source].astype("i4"), dtype=wp.vec4i), wp.array(fig.weights[source].astype("f4"), dtype=wp.vec4)
    who, was, now = wp.array(led.astype("i4"), dtype=int), wp.zeros(len(led), dtype=wp.vec3), wp.zeros(len(led), dtype=wp.vec3)
    clock = wp.zeros(2, dtype=int)  # the pose that comes, the step inside it

    @wp.kernel
    def pose(rows: wp.array3d(dtype=wp.vec4), clock: wp.array(dtype=int), rest: wp.array(dtype=wp.vec3), slots: wp.array(dtype=wp.vec4i), weights: wp.array(dtype=wp.vec4), out: wp.array(dtype=wp.vec3)):
        i = wp.tid()
        p = wp.vec4(rest[i][0], rest[i][1], rest[i][2], 1.0)
        at = wp.vec3(0.0)
        for k in range(4):
            s = slots[i][k]
            at += weights[i][k] * wp.vec3(wp.dot(rows[clock[0], s, 0], p), wp.dot(rows[clock[0], s, 1], p), wp.dot(rows[clock[0], s, 2], p))
        out[i] = at

    @wp.kernel
    def carry(who: wp.array(dtype=int), was: wp.array(dtype=wp.vec3), now: wp.array(dtype=wp.vec3), clock: wp.array(dtype=int), steps: float, to: wp.array(dtype=wp.vec3)):
        i = wp.tid()
        to[who[i]] = wp.lerp(was[i], now[i], float(clock[1]) / steps)

    @wp.kernel
    def tick(clock: wp.array(dtype=int), which: int, by: int):
        clock[which] = clock[which] + by

    @wp.kernel
    def nought(clock: wp.array(dtype=int)):
        clock[1] = 0

    @wp.kernel
    def back(turn: wp.quat, a: wp.vec3, b: wp.vec3, q: wp.array(dtype=wp.vec3), v: wp.array(dtype=wp.vec3)):
        i = wp.tid()
        q[i] = wp.quat_rotate(turn, q[i] - b) + a
        v[i] = wp.quat_rotate(turn, v[i])

    states, control = [model.state(), model.state()], model.control()

    def advance(steps):
        """From one pose to the next. The number of steps is even: the states come back to their places."""
        wp.copy(was, now)
        wp.launch(tick, 1, inputs=[clock, 0, 1])
        wp.launch(nought, 1, inputs=[clock])
        wp.launch(pose, len(led), inputs=[rows, clock, rest, slots, weights], outputs=[now])
        a, b = states
        solver.rebuild_bvh(a)
        for _ in range(steps):
            wp.launch(tick, 1, inputs=[clock, 1, 1])
            a.clear_forces()
            wp.launch(carry, len(led), inputs=[who, was, now, clock, float(steps)], outputs=[control.particle_target_q])
            solver.step(a, b, control, None, fig.step / steps)
            a, b = b, a

    def begin(frame):
        clock.assign([frame, 0])
        wp.launch(pose, len(led), inputs=[rows, clock, rest, slots, weights], outputs=[now])

    # how far the surfaces get from pose to pose tells how many steps each of them needs
    around = np.concatenate([cloth.first[cloth.points], cloth.first[solids]])
    far, before = np.zeros(len(fig.way)), None
    for start in range(0, len(fig.way), 60):
        at = fig.posed(np.arange(start, min(len(fig.way), start + 60)), around)
        moved = np.diff(at if before is None else np.concatenate([before, at]), axis=0)
        far[start + (before is None):start + len(at)] = np.linalg.norm(moved, axis=-1).max(1)
        before = at[-1:]
    need = [next((n for n in STEPS if d <= n * STRIDE * unit), STEPS[-1]) for d in far]

    begin(0)
    graphs = {}
    if device != "cpu":
        for steps in sorted(set(need[1:])):
            with wp.ScopedCapture() as captured:
                advance(steps)
            graphs[steps] = captured.graph
        for s in states:
            s.assign(model.state())
        begin(0)

    lap, inside = fig.lap, (count - 1) * sub
    rounds = 1 + int(np.ceil(SETTLES / (inside * fig.step))) if lap else 1
    whole, done, out, began = sum(need[1:lead + 1]) + rounds * sum(need[lead + 1:]), 0, [], time.time()
    if lap:
        angle = lap["from"]["turn"] - lap["to"]["turn"]
        turn, a, b = wp.quat_from_axis_angle(wp.vec3(0.0, 1.0, 0.0), float(angle)), wp.vec3(lap["from"]["x"], 0.0, lap["from"]["z"]), wp.vec3(lap["to"]["x"], 0.0, lap["to"]["z"])

    def go(first, frames):
        nonlocal done
        for f in range(1, frames + 1):
            steps = need[first + f]
            wp.capture_launch(graphs[steps]) if graphs else advance(steps)
            done += steps
            if f % 15 == 0:
                wp.synchronize()
                say(.08 + .8 * done / whole, f"Считаю ткань, осталось {max(1, round((time.time() - began) / done * (whole - done)))} с")
            yield f

    where = lambda: states[0].particle_q.numpy()[:cloth.count].copy()
    for _ in go(0, lead):
        pass
    for lap_number in range(rounds):
        last = lap_number == rounds - 1
        if lap_number:  # the figure is back where the round began, and the cloth with it
            wp.launch(back, cloth.count + len(solids), inputs=[turn, a, b], outputs=[states[0].particle_q, states[0].particle_qd])
            begin(lead)
        if last:
            out.append(where())
        for f in go(lead, inside):
            if last and f % sub == 0:
                out.append(where())
    out = np.array(out, "f4")
    if not np.isfinite(out).all():
        raise ValueError("расчёт ткани разошёлся: возьмите ткань плотнее или проверьте, не проходит ли в движении рука сквозь тело")
    if lap:  # the last frame is the first one: what is missing is given out evenly
        out += (np.linspace(0, 1, count)[:, None, None] * (out[0] - out[-1])).astype("f4")
    return out, {"seconds": round(time.time() - began, 1), "device": "видеокарта" if device != "cpu" else "процессор", "rounds": rounds, "steps_a_second": round(max(need[1:]) / fig.step)}


# ---- the bones -----------------------------------------------------------------------------------------------------------

def rigid(h):
    """The turn that brings the first points of these sums nearest to the second ones."""
    u, _, vt = np.linalg.svd(h)
    v, ut = np.swapaxes(vt, -1, -2), np.swapaxes(u, -1, -2)
    v[..., 2] *= np.sign(np.linalg.det(v @ ut))[..., None]
    return v @ ut


def fit(fig: Figure, cloth: Cloth, goal, frames):
    """Moves of the bones of the clothes over their plain way: (bones, turns, shifts, the surface they lead)."""
    found = []
    for start in range(0, len(frames), AT_ONCE):  # with some frames beside, or there would be a seam
        low, high = max(0, start - ROUNDS), min(len(frames), start + AT_ONCE)
        bones, *parts = _fit(fig, cloth, goal[low:high + ROUNDS], frames[low:high + ROUNDS])
        found.append((bones, *(part[start - low:high - low] for part in parts)))
        say(.88 + .08 * high / len(frames), "Подгоняю кости одежды")
    return found[0][0], *(np.concatenate(part) for part in zip(*(f[1:] for f in found)))


def _fit(fig: Figure, cloth: Cloth, goal, frames):
    source = cloth.first[cloth.points]
    plain = fig.posed(frames, source).astype(np.float64)
    full = np.zeros((cloth.count, len(fig.names)))
    np.add.at(full, (np.arange(cloth.count)[:, None], np.maximum(0, fig.owner[fig.slots[source]])), fig.weights[source])
    bones = [b for b in fig.soft if full[:, b].sum() > .5 and (full[:, b] > .02).sum() > 3]
    w = full[:, bones]
    goal = goal.astype(np.float64)
    turns, shifts = np.tile(np.eye(3), (len(goal), len(bones), 1, 1)), np.zeros((len(goal), len(bones), 3))
    now = plain.copy()
    led = [np.nonzero(w[:, k] > .02)[0] for k in range(len(bones))]
    above, still = [], np.tile(np.eye(3), (len(goal), 1, 1))
    for b in bones:
        up = fig.parents[b]
        while up >= 0 and up not in bones:
            up = fig.parents[up]
        above.append(bones.index(up) if up >= 0 else -1)
    for _ in range(ROUNDS):
        for k, on in enumerate(led):
            part = w[on, k][None, :, None]
            p, own = plain[:, on], np.einsum("fij,fnj->fni", turns[:, k], plain[:, on]) + shifts[:, k, None]
            want = (goal[:, on] - now[:, on]) / part + own
            weigh = part ** 2 / (part ** 2).sum()
            a, b = (p * weigh).sum(1), (want * weigh).sum(1)
            h = np.einsum("fni,fnj->fij", (p - a[:, None]) * weigh, want - b[:, None])
            upper, mine = turns[:, above[k]] if above[k] >= 0 else still, turns[:, k]
            beside = (np.concatenate([mine[1:2], mine[:-1]]) + np.concatenate([mine[1:], mine[-2:-1]])) / 2 if len(mine) > 1 else mine
            size = ((p - a[:, None]) ** 2 * weigh).sum((1, 2))[:, None, None]
            turns[:, k] = rigid(h + size * np.swapaxes(TIE * upper + FLOW * beside, 1, 2))
            shifts[:, k] = b - np.einsum("fij,fj->fi", turns[:, k], a)
            new = np.einsum("fij,fnj->fni", turns[:, k], p) + shifts[:, k, None]
            now[:, on] += (new - own) * part
    return bones, turns, shifts, now


# ---- how it came out -----------------------------------------------------------------------------------------------------

def inside(fig: Figure, cloth: Cloth, frames, surfaces):
    """For each of these surfaces: the share of free places inside the body, %, and the deepest one, mm."""
    import warp as wp

    @wp.kernel
    def depth(mesh: wp.uint64, points: wp.array(dtype=wp.vec3), far: float, out: wp.array(dtype=float)):
        p = points[wp.tid()]
        q = wp.mesh_query_point_sign_winding_number(mesh, p, far)
        if q.result:
            out[wp.tid()] = q.sign * wp.length(p - wp.mesh_eval_position(mesh, q.face, q.u, q.v))

    free = ~cloth.held
    if not len(cloth.body) or not free.any():
        return [None for _ in surfaces]
    number = np.zeros(len(cloth.at), np.int64)
    number[cloth.body] = np.arange(len(cloth.body))
    tris, bodies = number[cloth.body_tris].astype("i4"), fig.posed(frames, cloth.first[cloth.body])
    found = [[] for _ in surfaces]
    for k in range(len(frames)):
        mesh = wp.Mesh(wp.array(bodies[k], dtype=wp.vec3), wp.array(tris.ravel(), dtype=int), support_winding_number=True)
        for n, surface in enumerate(surfaces):
            out = wp.zeros(int(free.sum()), dtype=float)
            wp.launch(depth, len(out), inputs=[mesh.id, wp.array(surface[k][free].astype("f4"), dtype=wp.vec3), .2 * cloth.unit], outputs=[out])
            x = out.numpy()
            found[n].append(((x < -.001 * cloth.unit).mean() * 100, max(0.0, -x.min() * 1000)))
    return [{"percent": round(float(np.mean([a for a, _ in f])), 2), "deepest_mm": round(float(max(b for _, b in f)), 1)} for f in found]


def main() -> None:
    ask = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = Path(ask["out"])
    fig = Figure(Path(ask["context"]))
    cloth = Cloth(fig)
    goal, told = simulate(fig, cloth, ask["fabric"], ask.get("device") or "auto")
    frames = fig.lead + np.arange(fig.count) * fig.sub
    bones, turns, shifts, led = fit(fig, cloth, goal, frames)
    say(.97, "Смотрю, не вошла ли ткань в тело")
    watch = np.unique(np.linspace(0, fig.count - 1, min(WATCH, fig.count)).round().astype(int))
    plain = fig.posed(frames[watch], cloth.first[cloth.points])
    before, counted, after = inside(fig, cloth, frames[watch], [plain, goal[watch], led[watch]])
    off = np.linalg.norm(led - goal, axis=-1)[:, ~cloth.held] * 1000

    stands = fig.way[frames][:, bones].astype(np.float64)
    made = np.empty_like(stands)
    made[..., :3] = turns @ stands[..., :3]
    made[..., 3] = np.einsum("fbij,fbj->fbi", turns, stands[..., 3]) + shifts
    made.astype("<f4").tofile(out / "made.f32")
    about = {"fabric": ask["fabric"], "points": cloth.count, "free_points": int((~cloth.held).sum()), "trimmings_on_bones": cloth.trimmings, "bones": len(bones), **told,
             "inside_body_was": before, "inside_body_cloth": counted, "inside_body": after, "bones_off_cloth_mm": {"mean": round(float(off.mean()), 1), "worst": round(float(off.max()), 1)}}
    (out / "made.json").write_text(json.dumps({"names": [fig.names[b] for b in bones], "count": fig.count, "about": about}, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(about, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001 - the last line tells the Studio what went wrong, the log keeps the trace
        import traceback

        traceback.print_exc()
        print(json.dumps({"error": str(exc)[:400] or type(exc).__name__}, ensure_ascii=False), flush=True)
        sys.exit(1)
