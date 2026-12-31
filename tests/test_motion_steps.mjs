// A foot that slides to another place steps there instead: it leaves the floor, comes where it came and slides no more.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, laid } from './motion_man.mjs';
import { inspect, lengthOf } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';
import { canStep, stepAndStand, stepOver, stepPlan } from '../src/buildbible/extensions/motion_studio/ui/bench/steps.mjs';

const LONG = 3, soft = x => { const k = Math.min(1, Math.max(0, x)); return k * k * (3 - 2 * k); };
/** A man on bent knees whose feet go over the floor: `ways` — { L: [metres to his left, from, to seconds], R: … }. */
async function slides(ways) {
  const perf = await figure(), n = LONG * FPS, times = Array.from({ length: n + 1 }, (_, f) => f / FPS), rows = perf.bones.map(() => []), hips = perf.bones[perf.rig.hips], place = [], left = new T.Vector3(0, 1, 0).cross(perf.front);
  for (const t of times) {
    perf.bones.forEach((b, i) => { b.position.copy(perf.rest[i].p); b.quaternion.copy(perf.rest[i].q); });
    perf.root.updateMatrixWorld(true);
    hips.position.copy(hips.parent.worldToLocal(perf.restWorld[perf.rig.hips].clone().add(new T.Vector3(0, -0.06, 0)))); perf.root.updateMatrixWorld(true);
    for (const s of ['L', 'R']) { const [by, a, b] = ways[s] || [0, 0, 1], limb = perf.rig.limbs[`leg${s}`]; perf.solveLimb(limb, perf.restWorld[limb.end].clone().addScaledVector(left, by * soft((t - a) / (b - a)))); }
    place.push(...hips.position.toArray()); perf.bones.forEach((b, i) => rows[i].push(...b.quaternion.toArray()));
  }
  return laid(perf, LONG, [new T.VectorKeyframeTrack(`${hips.name}.position`, times, place), ...perf.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, rows[i]))]);
}
const track = (it, s) => Array.from({ length: LONG * FPS + 1 }, (_, f) => { it.perf.pose(f / FPS, it.doc, it.sources, false); return it.perf.bones[it.perf.rig.limbs[`leg${s}`].end].getWorldPosition(new T.Vector3()); });
const kinds = found => found.filter(m => ['slide', 'sink', 'jump', 'limit'].includes(m.kind)).map(m => `${m.kind} ${m.limb || m.part} ${m.text}`);

test('a foot that slid steps to the same place and slides no more', async () => {
  const it = await slides({ L: [0.18, 1, 1.6] }), before = track(it, 'L'), still = track(it, 'R'), found = canStep(it, inspect(it));
  assert.equal(found.length, 1, 'the check has found the slide');
  const [step] = stepOver(it, found, lengthOf(it)), after = track(it, 'L');
  assert.equal(step.limb, 'legL');
  const up = Math.max(...after.map((p, f) => p.y - before[f].y)) * 100;
  assert.ok(up > 3 && up < 16, `it rises by ${up.toFixed(1)} cm`);
  for (const f of [0, 15, 80, 90]) assert.ok(after[f].distanceTo(before[f]) < 0.004, `the same place at ${f}`);
  assert.ok(track(it, 'R').every((p, f) => p.distanceTo(still[f]) < 0.002), 'the other foot is left alone');
  assert.deepEqual(kinds(inspect(it)), [], 'nothing else is broken by it');
});

test('two feet that slid at once step one after the other', async () => {
  const it = await slides({ L: [0.14, 1, 1.8], R: [-0.14, 1.1, 1.8] }), before = ['L', 'R'].map(s => track(it, s)), found = canStep(it, inspect(it));
  assert.equal(found.length, 2);
  stepOver(it, found, lengthOf(it));
  const after = ['L', 'R'].map(s => track(it, s)), up = after.map((row, k) => row.map((p, f) => p.y - before[k][f].y > 0.012));
  assert.ok(up[0].some(Boolean) && up[1].some(Boolean), 'both have stepped');
  assert.ok(!up[0].some((x, f) => x && up[1][f]), 'one of them is always on the floor');
  assert.deepEqual(kinds(inspect(it)), []);
});

test('after the step the feet stand: what is too short for a step is held', async () => {
  const slide = { L: [0.18, 1, 1.6], R: [0.05, 2, 2.4] }, only = await slides(slide), it = await slides(slide), found = inspect(it);
  stepOver(only, canStep(only, found), lengthOf(only));
  assert.deepEqual(inspect(only).filter(m => m.kind === 'slide').map(m => m.limb), ['legR'], 'the steps alone leave a foot that creeps');
  const got = stepAndStand(it, found, lengthOf(it));
  assert.deepEqual([got.made.map(s => s.limb), got.held.map(p => p.limb)], [['legL'], ['legR']]);
  assert.deepEqual(kinds(got.found), []);
  const bare = await slides(slide), left = stepAndStand(bare, inspect(bare), lengthOf(bare), false);
  assert.deepEqual([left.held, bare.doc.pins, left.found.some(m => m.kind === 'slide')], [[], [], true], 'told not to hold the feet, it does not');
});

test('a tremble is no step, and a floor that goes by itself is no slide', () => {
  const it = { pace: 0, perf: { height: 1.8, rig: { limbs: { legL: { stands: true }, armL: {} } } } }, m = (value, limb = 'legL', kind = 'slide') => ({ kind, limb, value, from: 1, to: 2 });
  assert.equal(canStep(it, [m(3), m(9), m(9, 'armL'), m(9, 'legL', 'sink')]).length, 1);
  assert.equal(canStep({ ...it, pace: 1.2 }, [m(9)]).length, 0);
  const plan = stepPlan([m(9), { ...m(9, 'legR'), from: 1.2, to: 2 }], 3, 1 / 30);
  assert.equal(stepPlan([m(9), { ...m(9), from: 1.9, to: 2.3 }], 3, 1 / 30).length, 1, 'one way of one foot is one step');
  assert.ok(plan[0].to <= plan[1].from + 1e-9 && plan[1].b > 2, 'the second waits for the first');
});
