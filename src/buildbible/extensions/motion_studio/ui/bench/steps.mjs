// A foot that slides because it truly changes its place cannot be held: it has to step there. The way of the ankle over the
// slide is made anew, from where it was to where it came, over the floor; the heel leaves first and lands first. When both feet
// slide at once they step one after the other. No scene: the figure comes with `it` (take.mjs).
import { overlay, soft } from './overlay.mjs';
import { holdFeet, inspect } from './take.mjs';

const LEAST = 0.03;      // shares of the height: a shorter way is a tremble of the foot, not a step
const RISE = 0.3, LOW = 0.02, HIGH = 0.07;  // how high the ankle goes: a share of the way, and between these shares of the height
const ROLL = 14;         // degrees the sole is turned by as it leaves and as it lands
const UP = 0.2;          // the share of the step the foot takes to leave the floor and then to come down: only between them does it go ahead
const LONGER = 1;        // frames on both sides of what the check has named: there the foot still stands
const WHOSE = { L: 'Левая', R: 'Правая' };

/** The slides that can become steps. In a clip that plays in place the floor itself goes under the feet. */
export const canStep = (it, found) => (it.pace > 0 ? [] : found.filter(m => m.kind === 'slide' && it.perf.rig.limbs[m.limb]?.stands && m.value / 100 >= LEAST * it.perf.height));

/** When each foot steps: [{ limb, from, to, a, b }]; from a to b the foot is led, from `from` to `to` it is in the air. */
export function stepPlan(slides, long, frame) {
  const all = slides.map(m => ({ limb: m.limb, a: Math.max(0, m.from - LONGER * frame), b: Math.min(long, m.to + LONGER * frame) })).sort((x, y) => x.a - y.a || x.limb.localeCompare(y.limb))
    .reduce((list, s) => { const own = list.findLast(o => o.limb === s.limb && s.a < o.b); if (own) own.b = Math.max(own.b, s.b); else list.push(s); return list; }, []);  // one way of one foot is one step
  return all.map((s, i) => {
    const other = all.find((o, k) => k !== i && o.limb !== s.limb && o.a < s.b && s.a < o.b), out = { ...s, from: s.a, to: s.b };
    if (!other) return out;
    const middle = (Math.min(s.a, other.a) + Math.max(s.b, other.b)) / 2;
    if (all.indexOf(other) > i) out.to = Math.min(s.b, Math.max(s.a + 2 * frame, middle)); else out.from = Math.max(s.a, Math.min(s.b - 2 * frame, middle));
    return out;
  });
}

/** Make steps of these slides. Returns what was made: [{ limb, from, to, high }], `high` in metres. */
export function stepOver(it, slides, long) {
  const { perf, doc, sources } = it, { T } = perf, frame = 1 / (doc.fps || 30), left = new T.Vector3(0, 1, 0).cross(perf.front).normalize();
  return stepPlan(slides, long, frame).map(({ limb: id, from, to, a, b }) => {
    const limb = perf.rig.limbs[id], tip = limb.toe >= 0 ? limb.toe : limb.end, end = perf.bones[limb.end], place = i => perf.bones[i].getWorldPosition(new T.Vector3());
    const at = t => { perf.pose(t, doc, sources, false); return { p: place(limb.end), q: end.getWorldQuaternion(new T.Quaternion()), floor: place(tip).y }; };
    const [p, q] = [at(a), at(b)], way = Math.hypot(q.p.x - p.p.x, q.p.z - p.p.z), high = Math.min(HIGH * perf.height, Math.max(LOW * perf.height, RISE * way));
    const n = Math.max(3, Math.round((b - a) / frame) + 1), times = Array.from({ length: n }, (_, k) => a + (b - a) * k / (n - 1));
    overlay(it, `${WHOSE[id.at(-1)]} стопа переступает`, [limb.upper, limb.lower, limb.end], times, (_, t) => {
      const x = Math.min(1, Math.max(0, (t - from) / (to - from))), k = soft((x - UP) / (1 - 2 * UP)), goal = p.p.clone().lerp(q.p, k), floor = p.floor + (q.floor - p.floor) * k;
      const bump = v => Math.sin(Math.PI * Math.min(1, Math.max(0, v)));
      goal.y += high * Math.min(soft(x / (1.5 * UP)), soft((1 - x) / (1.5 * UP)));
      const turn = p.q.clone().slerp(q.q, k).premultiply(new T.Quaternion().setFromAxisAngle(left, ROLL * (bump(x / (2 * UP)) - bump((1 - x) / (2 * UP))) * Math.PI / 180));
      perf.solveLimb(limb, goal, turn);
      const deep = floor - place(tip).y;  // the toes stay over the floor while the heel is up
      if (deep > 1e-4) perf.solveLimb(limb, goal.setY(goal.y + deep), turn);
    });
    return { limb: id, from, to, high };
  });
}

/** The slides that can be steps become steps, and then the feet stand. A foot that has stepped comes to a place of its own: what
 *  still creeps there can be held now, while before the step the hold would have kept it off its place. `found` is what the check
 *  has said. Returns the steps, what the check says after them and the stretches held. */
export function stepAndStand(it, found, long, hold = true) {
  const made = stepOver(it, canStep(it, found), long);
  return { made, ...(made.length && hold ? holdFeet(it) : { found: made.length ? inspect(it) : found, held: [] }) };
}
