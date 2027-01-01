import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, laid, man } from './motion_man.mjs';
import { along, endOf, hingeOf, posture } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { correctAnatomy } from '../src/buildbible/extensions/motion_studio/ui/bench/joint-limits.mjs';

const RAD = Math.PI / 180;
const nameOf = (it, key, joint) => it.perf.names[it.perf.rig.limbs[key][joint]];
const pose = (it, t) => it.perf.pose(t, it.doc, it.sources);
/** How far a hand is turned with its forearm, shares of its limit. */
const wound = (perf, arm) => { const { turn, turnWay, has } = endOf(T, perf, arm); return Math.abs(turn) / has[turnWay]; };
const marks = (it, t) => {
  pose(it, t);
  return posture(T, it.perf).map(m => m.bone);
};
const readLimb = (it, key, t) => {
  pose(it, t);
  const { perf } = it, limb = perf.rig.limbs[key];
  return ['upper', 'lower', 'end'].map(k => perf.bones[limb[k]].quaternion.toArray());
};

async function crooked() {
  const perf = await figure(), { legL, armL, armR } = perf.rig.limbs;
  const hinge = hingeOf(T, perf, legL).applyQuaternion(perf.restTurn[legL.lower].clone().invert());
  const runsAlong = along(T, perf, armL.end), across = new T.Vector3(0, 1, 0).cross(runsAlong).normalize();
  const times = Array.from({ length: FPS + 1 }, (_, f) => f / FPS);
  const tracks = [
    [legL.lower, hinge, -48],
    [armL.end, across, 135],
    [armR.end, along(T, perf, armR.end), 175],
  ].map(([i, axis, degrees]) => {
    const rest = perf.rest[i].q;
    const values = times.flatMap(t => {
      const room = Math.min(1, t / 0.1, (1 - t) / 0.1);
      return rest.clone().multiply(new T.Quaternion().setFromAxisAngle(axis, room * degrees * RAD)).toArray();
    });
    return new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, values);
  });
  return laid(perf, 1, tracks);
}

test('normal motion gets no anatomy layer', async () => {
  const it = await man(1, t => [0, 0.03 * Math.sin(2 * Math.PI * t), 0]);
  const initial = structuredClone(it.doc);
  const { layer, before, after, frames, changed } = correctAnatomy(it);
  assert.deepEqual({ layer, before, after, changed }, { layer: null, before: 0, after: 0, changed: 0 });
  assert.ok(frames >= FPS);
  assert.deepEqual(it.doc, initial);
});

test('the backwards knee and both wrist violations are fixed outside the export selection too', async () => {
  const it = await crooked(), { perf, doc, sources } = it;
  doc.range = [0.35, 0.65];
  const required = [nameOf(it, 'legL', 'lower'), nameOf(it, 'armL', 'end'), nameOf(it, 'armR', 'end')];
  for (const t of [0.2, 0.5, 0.8]) {
    const original = marks(it, t);
    assert.ok(required.every(name => original.includes(name)), `fixture at ${t}: ${original}`);
  }
  const original = perf.bake(doc, sources, 0, 1, FPS);
  const { armL, armR } = perf.rig.limbs, { layer, before, after, frames, changed } = correctAnatomy(it);
  assert.equal(layer.anatomy, true);
  assert.equal(doc.layers.at(-1), layer);
  assert.deepEqual(doc.range, [0.35, 0.65]);
  assert.ok(frames >= FPS && before > after && changed > 0);
  for (const t of [0.2, 0.5, 0.8]) {
    const corrected = marks(it, t);
    assert.ok(required.every(name => !corrected.includes(name)), `remaining at ${t}: ${corrected}`);
    const left = endOf(T, perf, armL);
    assert.ok(left.angle <= left.limit && wound(perf, armR) <= 1);
  }
  layer.on = false;
  assert.deepEqual(perf.bake(doc, sources, 0, 1, FPS), original);
  assert.throws(() => correctAnatomy(it), /сло|повтор/i);
  assert.equal(doc.layers.at(-1), layer);
});

test('pins and saved one-handed grips protect their limbs and leave the other wrist available', async () => {
  const it = await crooked(), { doc, perf } = it, t = 0.5;
  pose(it, t);
  const foot = perf.bones[perf.rig.limbs.legL.end], hand = perf.bones[perf.rig.limbs.armL.end];
  doc.pins.push(
    { id: 'foot', limb: 'legL', at: 0, len: 1, fadeIn: 0, fadeOut: 0, pos: foot.getWorldPosition(new T.Vector3()).toArray() },
    { id: 'hand', limb: 'armL', at: 0.13, len: 0.04, fadeIn: 0, fadeOut: 0, pos: hand.getWorldPosition(new T.Vector3()).toArray() },
  );
  const priorLayer = doc.layers[0];
  priorLayer.grip = { side: 'R', thing: 'fixture.glb', parts: [{ from: 0, to: 1, both: false }] };
  const pins = structuredClone(doc.pins), grip = structuredClone(priorLayer.grip);
  const protectedBones = ['legL', 'armR'].map(key => readLimb(it, key, t));
  const heldHand = readLimb(it, 'armL', 0.15);
  assert.ok(marks(it, t).includes(nameOf(it, 'armL', 'end')));
  const result = correctAnatomy(it);
  assert.ok(result.layer && result.changed > 0);
  assert.deepEqual(doc.pins, pins);
  assert.deepEqual(priorLayer.grip, grip);
  assert.deepEqual(['legL', 'armR'].map(key => readLimb(it, key, t)), protectedBones);
  assert.deepEqual(readLimb(it, 'armL', 0.15), heldHand);
  assert.ok(!marks(it, t).includes(nameOf(it, 'armL', 'end')));
});

test('a CLI two-handed prop keeps both hands while the knee can be corrected', async () => {
  const it = await crooked(), t = 0.5;
  const original = ['armL', 'armR'].map(key => readLimb(it, key, t));
  const knee = nameOf(it, 'legL', 'lower');
  assert.ok(marks(it, t).includes(knee));
  const { layer, changed } = correctAnatomy(it, { side: 'R', both: true });
  assert.ok(layer && changed > 0);
  assert.deepEqual(['armL', 'armR'].map(key => readLimb(it, key, t)), original);
  assert.ok(!marks(it, t).includes(knee));
});

test('an active solo blocks the operation and does not change the assembly', async () => {
  const it = await crooked();
  it.doc.layers[0].solo = true;
  const original = structuredClone(it.doc);
  assert.throws(() => correctAnatomy(it), /соло|solo/i);
  assert.deepEqual(it.doc, original);
});

function rotationTrack(perf, i, axis, degrees) {
  const times = Array.from({ length: FPS + 1 }, (_, f) => f / FPS);
  const values = times.flatMap((_, f) => perf.rest[i].q.clone()
    .multiply(new T.Quaternion().setFromAxisAngle(axis, degrees(f) * RAD)).toArray());
  return new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, values);
}

test('the floor keeps the toe of a naturally planted twisted foot while the wrist is corrected', async () => {
  const perf = await figure(), { legL, armR } = perf.rig.limbs;
  // A turn around world vertical keeps the toe at its original height while turning it past the ankle limit.
  const up = new T.Vector3(0, 1, 0).applyQuaternion(perf.restTurn[legL.end].clone().invert());
  const it = laid(perf, 1, [
    rotationTrack(perf, legL.end, up, () => 112),
    rotationTrack(perf, armR.end, along(T, perf, armR.end), () => 175),
  ]);
  assert.deepEqual(it.doc.pins, []);
  const { grounds } = perf.check(it.doc, it.sources, 1, FPS, true);
  const stand = grounds.find(g => g.limb === 'legL' && g.b - g.a >= FPS / 2);
  assert.ok(stand, 'the left toe is recognised as standing without a pin');

  const times = Array.from({ length: 2 * (stand.b - stand.a) + 1 }, (_, k) => (stand.a + k / 2) / FPS);
  const toeAt = t => {
    pose(it, t);
    return perf.bones[legL.toe].getWorldPosition(new T.Vector3());
  };
  const expected = times.map(toeAt), middle = times[Math.floor(times.length / 2)];
  pose(it, middle);
  assert.ok(perf.rest[legL.end].q.angleTo(perf.bones[legL.end].quaternion) >= 100 * RAD);
  assert.ok(Math.abs(expected[0].y - perf.restWorld[legL.toe].y) < 0.0005);
  assert.ok(wound(perf, armR) > 1);

  const { layer, changed } = correctAnatomy(it);
  assert.ok(layer && changed > 0);
  assert.deepEqual(it.doc.pins, []);
  const drift = Math.max(...times.map((t, i) => toeAt(t).distanceTo(expected[i])));
  assert.ok(drift <= 0.0005, `the supporting toe moved ${(drift * 1000).toFixed(3)} mm`);
  pose(it, middle);
  assert.ok(wound(perf, armR) <= 1);
});

test('a sudden wrist turn is spread over time even when both endpoint poses are healthy', async () => {
  const perf = await figure(), wrist = perf.rig.limbs.armL.end;
  const it = laid(perf, 1, [rotationTrack(perf, wrist, along(T, perf, wrist), f => f < 3 ? 35 : f === 3 ? -10 : f < FPS / 2 ? -55 : 55)]);
  assert.deepEqual(marks(it, 14 / FPS), []);
  assert.deepEqual(marks(it, 15 / FPS), []);
  const read = () => Array.from({ length: 2 * FPS + 1 }, (_, f) => {
    pose(it, f / (2 * FPS));
    return perf.bones[wrist].quaternion.clone();
  });
  const peak = row => Math.max(...row.slice(1).map((q, i) => q.angleTo(row[i])));
  const before = read();
  assert.ok(peak(before) > 50 * RAD, 'the turn jumps by 110 degrees in one source frame');
  const result = correctAnatomy(it);
  assert.ok(result.layer && result.changed > 0 && result.after < result.before);
  const after = read();
  assert.ok(peak(after) < 0.75 * peak(before), `largest half-frame step: ${peak(after) / RAD} degrees`);
  assert.ok(before.slice(0, 12).every((q, i) => q.angleTo(after[i]) < 1e-6), 'unrelated 45° steps must stay intact');
  assert.ok(before[0].angleTo(after[0]) < 1e-6 && before.at(-1).angleTo(after.at(-1)) < 1e-6);
});
