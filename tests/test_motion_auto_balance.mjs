import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, man } from './motion_man.mjs';
import { autoBalance } from '../src/buildbible/extensions/motion_studio/ui/bench/auto-balance.mjs';
import { inspect } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';

const duration = 3.5;
const balanceMarks = it => inspect(it).filter(mark => mark.kind === 'balance');

function leaning() {
  const legs = 0.9;
  const angle = t => 0.45 * Math.min(1, Math.max(0, (t - 0.5) / 0.6)) *
    Math.min(1, Math.max(0, (3 - t) / 0.6));
  return man(duration, t => [0, -legs * (1 - Math.cos(angle(t))), legs * Math.sin(angle(t))],
    { LeftUpLeg: angle, RightUpLeg: angle, LeftFoot: t => -angle(t), RightFoot: t => -angle(t) });
}

function positions(it, time) {
  const { perf, doc, sources } = it;
  perf.pose(time, doc, sources, false);
  return perf.bones.map(bone => bone.getWorldPosition(new T.Vector3()));
}

function pinAt(it, limb, at, len, time) {
  const { perf, doc, sources } = it;
  perf.pose(time, doc, sources, false);
  const end = perf.bones[perf.rig.limbs[limb].end];
  doc.pins.push({ id: 'existing-pin', limb, at, len, fadeIn: 0, fadeOut: 0,
    pos: end.getWorldPosition(new T.Vector3()).toArray(),
    quat: end.getWorldQuaternion(new T.Quaternion()).toArray() });
}

test('a healthy clip keeps its assembly', async () => {
  const it = await man(1);
  assert.equal(balanceMarks(it).length, 0);
  const original = structuredClone(it.doc);
  const result = autoBalance(it);
  assert.equal(result.changed, false);
  assert.equal(result.before, 0);
  assert.equal(result.after, 0);
  assert.ok(result.reason);
  assert.deepEqual(it.doc, original);
});

test('an active solo layer blocks auto-balance', async () => {
  const it = await leaning();
  assert.ok(balanceMarks(it).length > 0);
  it.doc.layers[0].solo = true;
  const original = structuredClone(it.doc);
  const result = autoBalance(it);
  assert.equal(result.changed, false);
  assert.match(result.reason, /слоя/);
  assert.deepEqual(it.doc, original);
});

test('an existing hold across a balance finding keeps the pose and the assembly', async () => {
  const it = await leaning();
  pinAt(it, 'legL', 0, duration, 1.7);
  const original = structuredClone(it.doc);
  const found = balanceMarks(it);
  assert.ok(found.length > 0, 'the held clip still needs balance correction');
  const before = positions(it, 1.7);
  const result = autoBalance(it);
  assert.equal(result.changed, false);
  assert.equal(result.before, found.length);
  assert.match(result.reason, /закреплен/);
  assert.deepEqual(it.doc, original);
  assert.deepEqual(positions(it, 1.7), before);
});

test('a candidate that introduces foot sliding is rejected without editing the assembly', async () => {
  const it = await leaning();
  assert.ok(balanceMarks(it).length > 0);
  const original = structuredClone(it.doc), checkMotion = it.perf.check.bind(it.perf);
  let candidates = 0;
  it.perf.check = (doc, ...args) => {
    const checked = checkMotion(doc, ...args);
    if (!doc.layers.some(layer => layer.autoBalance)) return checked;
    candidates++;
    return { ...checked, marks: [...checked.marks, { kind: 'slide', part: 'legL', from: 0, to: duration, value: 100 }] };
  };
  const result = autoBalance(it);
  assert.ok(candidates > 0, 'a fitted layer was measured before rejection');
  assert.equal(result.changed, false);
  assert.ok(result.reason);
  assert.deepEqual(it.doc, original);
});

test('a supported lean is improved by one switchable layer on the root', async () => {
  const it = await leaning(), { perf, doc, sources } = it;
  pinAt(it, 'armL', 0.05, 0.08, 0.1);
  const original = structuredClone(doc);
  const marks = balanceMarks(it);
  assert.ok(marks.length > 0);
  const times = [0.1, 0.8, 1.7, 2.5, 3.4];
  const before = times.map(time => positions(it, time));
  const baseline = perf.bake(doc, sources, 0, duration, FPS);

  const result = autoBalance(it);
  assert.equal(result.changed, true, result.reason);
  const { layer } = result;
  assert.equal(result.before, marks.length);
  assert.equal(result.after, balanceMarks(it).length);
  assert.ok(result.after <= result.before && result.peakAfter <= result.peakBefore);
  assert.equal(doc.layers.length, original.layers.length + 1);
  assert.equal(doc.layers.at(-1), layer);
  assert.equal(layer.on, true);
  assert.deepEqual(Object.keys(layer.bones), [perf.names[perf.parentOf.findIndex(parent => parent < 0)]]);
  assert.deepEqual({ ...doc, layers: doc.layers.slice(0, -1) }, original);

  const after = times.map(time => positions(it, time));
  assert.deepEqual(after[0], before[0], 'the pose during the earlier hold is the same');
  assert.ok(after[2].some((point, index) => point.distanceTo(before[2][index]) > 1e-4));
  for (const [sample, pose] of before.entries()) {
    for (const [first, point] of pose.entries()) {
      for (let second = first + 1; second < pose.length; second++) {
        const originalDistance = point.distanceTo(pose[second]);
        const newDistance = after[sample][first].distanceTo(after[sample][second]);
        assert.ok(Math.abs(originalDistance - newDistance) < 1e-5,
          `bone distance changed at ${times[sample]} s: ${perf.names[first]} to ${perf.names[second]}`);
      }
    }
  }

  layer.on = false;
  assert.deepEqual(perf.bake(doc, sources, 0, duration, FPS), baseline);
  const turnedOff = structuredClone(doc);
  const repeat = autoBalance(it);
  assert.equal(repeat.changed, false);
  assert.match(repeat.reason, /Автобаланс/);
  assert.deepEqual(doc, turnedOff);
});