// Hints about a lifeless movement: a body that goes as one is told of, the same movement with its parts one after another is not.
import test from 'node:test';
import assert from 'node:assert/strict';
import { T, man } from './motion_man.mjs';
import { inspect, setApart } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';

const ease = x => { const k = Math.min(1, Math.max(0, x)); return k * k * (3 - 2 * k); };
const LATER = { Spine: 0, Neck: 0.09, LeftArm: 0.06, LeftForeArm: 0.13, LeftHand: 0.2, RightArm: 0.05, RightForeArm: 0.12, RightHand: 0.19 };
const FAR = { Spine: 0.3, Neck: 0.3, LeftArm: -0.9, LeftForeArm: -0.8, LeftHand: 0.5, RightArm: -0.5, RightForeArm: -1, RightHand: 0.4 };
/** He bows and lifts his arms, and comes back. `apart` — how much one part is later than another, 1 as people do. */
const bow = (apart, far = FAR) => man(3, undefined, Object.fromEntries(Object.entries(far).map(([bone, by]) => {
  const at = t => t - LATER[bone] * apart;
  return [bone, t => by * (ease((at(t) - 0.6) / 0.6) - ease((at(t) - 1.8) / 0.6))];
})));
const hints = it => { inspect(it); return it.hints; };

test('a body that goes as one is a hint and not a finding', async () => {
  const it = await bow(0), found = inspect(it);
  const [hint] = it.hints.filter(h => h.kind === 'block');
  assert.ok(hint && !hint.limb && hint.from < 1 && hint.to > 0.9, 'the stretch where he bows');
  assert.match(hint.text, /^Всё разом: .*грудь.*голова.*кисти/);
  assert.ok(!found.some(m => m.hint), 'the findings stay as they were');
});

test('parts that follow one another are left in peace', async () => {
  assert.deepEqual(hints(await bow(1)).map(h => h.kind), []);
});

test('the correction lets the hands come after the trunk and keeps the ends, and the hint goes', async () => {
  const it = await bow(0), before = inspect(it).length, hand = it.perf.rig.limbs.armL.end, legs = [it.perf.rig.hips, it.perf.rig.limbs.legL.upper];
  const turns = t => { it.perf.pose(t, it.doc, it.sources); return it.perf.bones.map(b => b.quaternion.clone()); }, was = [0, 0.9, 3].map(turns);
  const { done, kept } = setApart(it, hints(it));
  assert.ok(done.length && !kept.length, kept[0]?.why);
  assert.deepEqual(it.hints.filter(h => h.kind === 'block'), []);
  assert.ok(it.bodyMarks.length <= before);
  const now = [0, 0.9, 3].map(turns), far = (k, i) => was[k][i].angleTo(now[k][i]) * 180 / Math.PI;
  assert.ok(far(1, hand) > 3, 'the hand is later in the middle');
  assert.ok(far(0, hand) < 0.5 && far(2, hand) < 0.5, 'and where it was at both ends');
  assert.ok(legs.every(i => far(1, i) < 1e-3), 'the pelvis and the legs go as they went');
});

test('a hand held in place is not moved', async () => {
  const it = await bow(0), limb = it.perf.rig.limbs.armR, end = it.perf.bones[limb.end];
  it.perf.pose(0, it.doc, it.sources);
  it.doc.pins.push({ id: 'pin', limb: 'armR', at: 0, len: 3, fadeIn: 0, fadeOut: 0, pos: end.getWorldPosition(new T.Vector3()).toArray(), quat: end.getWorldQuaternion(new T.Quaternion()).toArray() });
  const { done } = setApart(it, hints(it));
  const names = [limb.upper, limb.lower, limb.end].map(i => it.perf.names[i]);
  for (const d of done) { assert.deepEqual(d.held, ['armR']); assert.ok(names.every(n => !d.layer.bones[n])); }
});

test('a movement over the seam of a clip that repeats is corrected as one, and its ends stay one pose', async () => {
  for (const shift of [0.6, 2.2]) {
    const round = t => ((t + shift) % 3 + 3) % 3, it = await man(3, undefined, Object.fromEntries(Object.entries(FAR).map(([bone, by]) => [bone, t => by * (ease((round(t) - 0.6) / 0.6) - ease((round(t) - 1.8) / 0.6))])));
    const found = hints(it).filter(h => h.kind === 'block');
    assert.ok(it.perf.cyclic && found.length, `shift ${shift}`);
    const { done, kept } = setApart(it, found);
    assert.ok(done.length && !kept.length, `${shift}: ${kept[0]?.why}`);
    assert.deepEqual(it.hints.filter(h => h.kind === 'block').map(h => [h.from, h.to]), [], `shift ${shift}`);
    const turns = t => { it.perf.pose(t, it.doc, it.sources); return it.perf.bones.map(b => b.quaternion.clone()); }, last = turns(3);
    assert.ok(turns(0).every((q, i) => q.angleTo(last[i]) < 0.01), 'no jump at the seam');
  }
});

test('a hand that leans on something stays there though the trunk is late', async () => {
  const it = await bow(0, { Spine: 0.3, Neck: 0.3, LeftArm: -0.9, LeftForeArm: -0.8, LeftHand: 0.5 }), limb = it.perf.rig.limbs.armR, { T: three } = it.perf;
  const layer = { id: 'grip', name: 'grip', on: true, weight: 1, bones: {}, grip: { side: 'R', parts: [{ from: 0, to: 3 }] } };
  it.doc.layers.push(layer);
  const places = () => Array.from({ length: 91 }, (_, f) => { it.perf.pose(f / 30, it.doc, it.sources); return it.perf.bones[limb.end].getWorldPosition(new three.Vector3()); }), was = places();
  const { done } = setApart(it, hints(it));
  assert.ok(done.length);
  places().forEach((p, f) => assert.ok(p.distanceTo(was[f]) < 0.002, `frame ${f}: ${(p.distanceTo(was[f]) * 100).toFixed(2)} cm`));
});

test('an arm like a stick and hands like in a mirror; what the owner calls meant is told of no more', async () => {
  const swing = t => -1.2 * Math.sin(t * 4), it = await man(3, undefined, { LeftArm: swing, RightArm: swing }), kinds = () => [...new Set(hints(it).map(h => h.kind))].sort();
  assert.deepEqual(kinds(), ['mirror', 'plank']);
  it.doc.fine = ['plank'];
  assert.deepEqual(kinds(), ['mirror']);
  assert.ok(it.meant.every(m => m.kind === 'plank') && it.meant.length);
});
