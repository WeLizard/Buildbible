// What is done to a hand over a stretch: as the other hand, holding, against the body. The figure is the one of the bench.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, man } from './motion_man.mjs';
import { lengthOf } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';
import { handWays, handle } from '../src/buildbible/extensions/motion_studio/ui/bench/hands.mjs';
import { feeler } from '../src/buildbible/extensions/motion_studio/ui/bench/touch.mjs';

const LONG = 3, still = () => [0, 0, 0], at = (perf, i) => perf.bones[i].getWorldPosition(new T.Vector3());
const pose = (it, t) => it.perf.pose(t, it.doc, it.sources, false);
/** The right arm swings, the left one hangs. */
const swings = () => man(LONG, still, { RightArm: t => -0.9 * Math.sin(Math.PI * t / LONG), RightForeArm: t => -0.7 * Math.sin(Math.PI * t / LONG) });
/** A place seen from the chest, the other side of the body: how far from the middle, how high, how far ahead. */
function seen(perf, i) {
  const { armL, armR } = perf.rig.limbs, a = at(perf, armL.upper), b = at(perf, armR.upper), middle = a.clone().add(b).multiplyScalar(0.5), across = a.clone().sub(b).normalize(), d = at(perf, i).sub(middle), side = d.dot(across);
  return [Math.abs(side), d.y, d.dot(perf.front)];
}
const apart = (a, b) => Math.hypot(...a.map((x, k) => x - b[k])) * 100;

test('an arm does what the other one does, mirrored, and comes to it softly', async () => {
  const it = await swings(), { perf } = it, { armL, armR } = perf.rig.limbs;
  pose(it, 1.5);
  assert.ok(apart(seen(perf, armL.end), seen(perf, armR.end)) > 20, 'at first they go apart');
  const layer = handle(it, { do: 'mirror', side: 'L', from: 0.6, to: 2.4 }, lengthOf(it));
  assert.equal(it.doc.layers.at(-1), layer);
  for (const t of [1.0, 1.31, 1.5, 1.97]) {
    pose(it, t);
    for (const k of ['lower', 'end']) assert.ok(apart(seen(perf, armL[k]), seen(perf, armR[k])) < 1, `${k} at ${t}: ${apart(seen(perf, armL[k]), seen(perf, armR[k])).toFixed(2)} cm`);
  }
  let most = 0, last = null;
  for (let f = 0; f <= LONG * FPS; f += 1) { pose(it, f / FPS); const p = at(perf, armL.end); if (last) most = Math.max(most, p.distanceTo(last) * 100); last = p; }
  assert.ok(most < 12, `no jerk: ${most.toFixed(1)} cm a frame`);
  const right = [0.2, 2.8].map(t => { pose(it, t); return at(perf, armL.end); });
  layer.on = false;
  [0.2, 2.8].forEach((t, k) => { pose(it, t); assert.ok(at(perf, armL.end).distanceTo(right[k]) < 1e-3, 'outside of the stretch nothing changes'); });
});

test('an arm stays as the other one was at the moment that is shown, to the last frame', async () => {
  const it = await swings(), { perf } = it, { armL, armR } = perf.rig.limbs;
  pose(it, 1.5);
  const want = seen(perf, armR.end);
  handle(it, { do: 'stay', side: 'L', from: 0.5, to: LONG, at: 1.5 }, lengthOf(it));
  for (const t of [1, 2, LONG - 1 / FPS, LONG]) { pose(it, t); assert.ok(apart(seen(perf, armL.end), want) < 1, `at ${t}`); }
});

test('the fingers keep the hold of one moment', async () => {
  const it = await man(LONG, still, { LeftHandIndex1: t => (t > 1 && t < 2 ? 0.8 : 0) }), { perf } = it, i = perf.rig.fingers.L.index[0], turn = () => perf.bones[i].quaternion.clone();
  pose(it, 1.5);
  const held = turn();
  handle(it, { do: 'grip', side: 'L', at: 1.5 }, lengthOf(it));
  for (const t of [0, 0.7, 1.5, 2.6, LONG]) { pose(it, t); assert.ok(turn().angleTo(held) < 0.02, `at ${t}`); }
  const more = await man(LONG), j = perf.rig.fingers.L.index[1];  // the middle joint takes all of the bend
  pose(more, 1);
  const open = more.perf.bones[j].quaternion.clone();
  handle(more, { do: 'grip', side: 'L', at: 1, bend: 30 }, lengthOf(more));
  pose(more, 2);
  assert.ok(Math.abs(more.perf.bones[j].quaternion.angleTo(open) * 180 / Math.PI - 30) < 3, 'bent more by what is asked');
});

test('a hand beside the body comes to lie on it, one far away is refused', async () => {
  const it = await man(LONG), { perf } = it, gap = () => { const f = feeler(T, perf); return Math.min(...['torso', 'legL', 'legR'].map(g => f.gap('L', g, 0.5)?.gap ?? 9)) * 100; };
  const { armL } = perf.rig.limbs, upper = perf.names[armL.upper];
  // the arm is let down until the hand is near the thigh
  let found = null;
  for (const by of [-21, -18, -15, -12]) { const v = [by, 0, 0]; it.doc.layers[0].bones = { [upper]: { r: [{ t: 0, v }] } }; pose(it, 1); const g = gap(); if (g > 4 && g < 18 && (!found || Math.abs(g - 7) < Math.abs(found.g - 7))) found = { g, v }; }
  assert.ok(found, 'the hand can be put beside the body');
  it.doc.layers[0].bones = { [upper]: { r: [{ t: 0, v: found.v }] } };
  handle(it, { do: 'press', side: 'L', from: 0.5 }, lengthOf(it));
  for (const t of [1, 2, LONG]) { pose(it, t); assert.ok(gap() > 0 && gap() < 2, `${gap().toFixed(2)} cm at ${t}, was ${found.g.toFixed(1)}`); }
  const far = await man(LONG), was = far.doc.layers.length;
  far.doc.layers[0].bones = { [upper]: { r: [{ t: 0, v: found.v.map(x => -3 * x) }] } };
  assert.throws(() => handle(far, { do: 'press', side: 'L' }, lengthOf(far)), /далеко от тела/);
  assert.equal(far.doc.layers.length, was, 'nothing is left of what was refused');
});

test('what cannot be done is said in words', async () => {
  const it = await man(LONG);
  assert.deepEqual(handWays(it.perf, 'L'), ['mirror', 'stay', 'grip', 'press']);
  assert.deepEqual(handWays(it.perf, 'X'), []);
  assert.throws(() => handle(it, { do: 'wave', side: 'L' }, LONG), /нельзя сделать «wave»/);
  assert.throws(() => handle(it, { do: 'grip', side: 'X' }, LONG), /нужна L или R/);
  assert.throws(() => handle(it, { do: 'grip', side: 'L', from: 2, to: 1 }, LONG), /конец должен быть позже/);
});
