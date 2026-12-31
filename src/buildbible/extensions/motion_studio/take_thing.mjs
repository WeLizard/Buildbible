// A thing in the hands and a target for it in a movement made without a window: take_cli.mjs asks, the holding itself is the
// code of the screen (ui/bench/hold.mjs). Here is what of it an agent asks for in numbers and what it is told back.
import { TOUCH, followThing, holdThing, reachOf, standTarget, takeHold, thingMarks } from './ui/bench/hold.mjs';

const HANDS = { right: ['R', false, 'правая'], left: ['L', false, 'левая'], both: ['R', true, 'обе, правая ближе к голове предмета'], both_left: ['L', true, 'обе, левая ближе к голове предмета'] };
const DOWN = 0.5;         // so much of the speed goes down when it is a blow from above
const AFTER = 0.4;        // seconds: so long a blow goes on after its fastest moment
const cm = v => Math.round(v * 1000) / 10, RAD = Math.PI / 180;

/** The thing goes into the hand and the hands close on it, over the whole movement. `ask`: { hand, long, slide, turn, tilt }: metres and degrees. */
export function giveThing(T, it, root, ask, long, fps) {
  const [side, both, hands] = HANDS[ask.hand], prop = holdThing(T, it.perf, root, side, { long: ask.long, both });
  prop.hands = hands;
  prop.hand.position.x = ask.slide;
  prop.turnTo({ round: ask.turn * RAD, fingers: ask.tilt * RAD });
  prop.layers = takeHold(it, prop, long, fps);
  return prop;
}

/** The moment of the blow: where the head of the thing is fastest, and of a blow from above — where it ends. */
function blow(rows, fps) {
  const top = rows.reduce((b, r, f) => (r.speed > rows[b].speed ? f : b), 0), last = rows[Math.max(0, top - 1)], fall = (last.at.y - rows[top].at.y) * fps;
  if (fall < DOWN * rows[top].speed) return top;
  let low = top;
  for (let f = top; f < rows.length && f <= top + AFTER * fps; f += 1) if (rows[f].low < rows[low].low) low = f;
  return low;
}

/** The target stands on the floor: where it was asked to, counted from where the figure stands at first, or right under the blow. */
export function putTarget(T, it, root, ask, prop, rows, pose, from, fps) {
  const { perf } = it, target = standTarget(T, perf, root, ask), front = perf.front.clone().setY(0).normalize(), left = new T.Vector3(0, 1, 0).cross(front);
  pose(from);
  const start = perf.bones[perf.rig.hips].getWorldPosition(new T.Vector3()).setY(0), said = ask.ahead != null || ask.aside != null, hit = said ? -1 : blow(rows, fps);
  const at = said ? start.clone().addScaledVector(front, ask.ahead || 0).addScaledVector(left, ask.aside || 0) : rows[hit].at.clone().setY(0), way = at.clone().sub(start);
  target.root.position.copy(at);
  target.root.updateMatrixWorld(true);
  return { ...target, ahead: way.dot(front), aside: way.dot(left), hit: said ? null : rows[hit].f };
}

/** The frames where the thing is at its target: [{ from_frame, to_frame, speed_m_s }], and the nearest of them all. */
function meetings(gaps, rows, fps) {
  const out = [];
  gaps.forEach((g, k) => {
    if (g > TOUCH) return;
    const last = out.at(-1), { f } = rows[k];
    if (last && last.to_frame === f - 1) last.to_frame = f;
    else out.push({ from_frame: f, to_frame: f, speed_m_s: Math.round(Math.max(rows[k].speed, rows[Math.max(0, k - 1)].speed) * 10) / 10 });
  });
  return out;
}

/** What the thing did between `from` and `to`: { report, target, marks, shown: the seconds a sheet has to show }. `targetRoot` with its `ask` — when there is one. */
export function followedThing(T, it, prop, pose, [from, to], fps, targetRoot = null, ask = null) {
  const { perf } = it, all = followThing(T, perf, prop, pose, to, fps).map((r, f) => ({ ...r, f })), rows = all.filter(r => r.t >= from - 1e-6), low = rows.reduce((a, b) => (b.low < a.low ? b : a)), fast = rows.reduce((a, b) => (b.speed > a.speed ? b : a));
  const marks = thingMarks(perf, prop, all, fps), bone = perf.bones[prop.bone];
  const at = new T.Vector3(), turn = new T.Quaternion(), size = new T.Vector3();
  prop.holder.updateWorldMatrix(true, true);
  new T.Matrix4().copy(bone.matrixWorld).invert().multiply(prop.model.matrixWorld).decompose(at, turn, size);
  const report = { hands: prop.hands, bone: perf.names[prop.bone], length_cm: cm(prop.long), in_file_cm: cm(prop.file), handle_cm: cm(prop.handle), layers: prop.layers.map(l => l.name),
    in_bone: { position: at.toArray().map(v => Math.round(v * 1e5) / 1e5), rotation_xyzw: turn.toArray().map(v => Math.round(v * 1e4) / 1e4), scale: Math.round(size.x * 1e5) / 1e5 },
    lowest: { frame: low.f, above_floor_cm: cm(low.low) }, fastest: { frame: fast.f, m_s: Math.round(fast.speed * 10) / 10 } };
  if (!targetRoot) return { report, marks, target: null, shown: [] };
  const stands = putTarget(T, it, targetRoot, ask, prop, rows, pose, from, fps), gaps = reachOf(T, prop, stands, pose, rows.map(r => r.t)), touches = meetings(gaps, rows, fps), near = gaps.reduce((b, g, k) => (g < gaps[b] ? k : b), 0);
  if (!touches.length) marks.push({ kind: 'thing', part: perf.rig.partOf[prop.bone], bone: perf.names[prop.bone], from: rows[near].t, to: rows[near].t, when: rows[near].t, value: gaps[near] * 100, limit: TOUCH * 100, unit: 'см', text: `Предмет не достаёт до цели: ближе всего ${Math.round(gaps[near] * 100)} см` });
  return { report, marks, shown: (touches.length ? touches.map(m => m.from_frame) : [rows[near].f]).map(f => f / fps), target: { root: stands.root, report: { length_cm: cm(stands.long), ahead_cm: cm(stands.ahead), aside_cm: cm(stands.aside), placed: stands.hit === null ? 'где сказано' : `под ударом: кадр ${stands.hit}`, touches, nearest: { frame: rows[near].f, cm: cm(gaps[near]) } } } };
}
