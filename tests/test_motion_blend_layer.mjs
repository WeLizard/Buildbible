import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, laid } from './motion_man.mjs';
import { blendDonorTime, blendMotion } from '../src/buildbible/extensions/motion_studio/ui/bench/motion-blend.mjs';
import { newLayer } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';
import { sourceOf } from '../src/buildbible/extensions/motion_studio/ui/bench/take.mjs';

const RAD = Math.PI / 180, X = new T.Vector3(1, 0, 0), Y = new T.Vector3(0, 1, 0);
const duration = 1.5, base = [0.2, 0.6, 1.2], donor = [0.3, 1, 1.8];
const options = { base, donor, duration, weight: 0.6, fps: FPS };
const turn = (perf, i, axis, degrees) => perf.rest[i].q.clone().multiply(new T.Quaternion().setFromAxisAngle(axis, degrees * RAD));
const track = (perf, i, values, times = [0, duration], axis = X) =>
  new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, values.flatMap(v => turn(perf, i, axis, v).toArray()));
const where = (it, i, t) => {
  it.perf.pose(t, it.doc, it.sources);
  return it.perf.bones[i].getWorldPosition(new T.Vector3());
};
const own = (it, i, t) => {
  it.perf.pose(t, it.doc, it.sources);
  return it.perf.bones[i].quaternion.clone().normalize();
};
const clip = (it, tracks, long = 2) => sourceOf(T, it, it.file, new T.AnimationClip('donor', long, tracks));
const about = (it, i, t, expected) => assert.ok(own(it, i, t).angleTo(expected.normalize()) < 4e-4);
const configure = async (lift = () => 0.22) => {
  const perf = await figure(), { hips } = perf.rig, root = perf.bones[hips];
  const times = Array.from({ length: Math.round(duration * FPS) + 1 }, (_, f) => f / FPS);
  const values = times.flatMap(t => root.parent.worldToLocal(perf.restWorld[hips].clone().add(new T.Vector3(t * 0.02, lift(t), 0))).toArray());
  return laid(perf, duration, [new T.VectorKeyframeTrack(`${root.name}.position`, times, values)]);
};

test('the time map holds the edges and meets nonuniform source and donor peaks', () => {
  assert.equal(blendDonorTime(base, donor, 0), 0.3);
  assert.equal(blendDonorTime(base, donor, 2), 1.8);
  assert.equal(blendDonorTime(base, donor, base[1]), donor[1]);
  assert.ok(Math.abs(blendDonorTime(base, donor, 0.4) - 0.65) < 1e-10);
  assert.ok(Math.abs(blendDonorTime(base, donor, 0.9) - 1.4) < 1e-10);
});

test('the donor contributes 60 percent of its peak over the already edited base', async () => {
  const it = await configure(), { perf, doc, sources } = it, { hips, limbs: { armL, armR } } = perf.rig, i = armL.upper;
  const strip = { id: 'existing-strip', part: 'armL', at: 0, len: duration, from: 0, on: true };
  doc.strips.push(strip);
  sources.strips.set(strip.id, clip(it, [track(perf, i, [30, 30])], duration));
  const previous = newLayer('Earlier layer');
  previous.bones[perf.names[i]] = { r: [{ t: 0, v: [20, 0, 0] }] };
  doc.layers.push(previous);
  const root = perf.bones[hips], p = root.position.toArray();
  const source = clip(it, [
    track(perf, i, [70, 70, 110, 150, 150], [0, 0.3, 1, 1.8, 2]),
    track(perf, armR.upper, [75, 75]), track(perf, hips, [60, 60]),
    new T.VectorKeyframeTrack(`${root.name}.position`, [0, 2], [...p, p[0] + 8, p[1], p[2]]),
  ]);
  const check = [0, base[0], base[1], base[2], duration], originals = check.map(t => own(it, i, t));
  const pelvis = check.map(t => where(it, hips, t)), other = check.map(t => own(it, armR.upper, t));
  const { layer } = blendMotion(it, { ...options, source, parts: ['armL'] });
  assert.equal(doc.layers.at(-1), layer);
  assert.deepEqual(doc.strips, [strip]);
  assert.equal(doc.layers.at(-2), previous);
  assert.deepEqual(Object.keys(layer.bones), [perf.names[i]]);
  about(it, i, 0.6, turn(perf, i, X, 86));
  about(it, i, 0.4, turn(perf, i, X, 62));
  about(it, i, 0.9, turn(perf, i, X, 74));
  for (const [k, t] of check.entries()) {
    if (t !== base[1]) assert.deepEqual(own(it, i, t), originals[k]);
    assert.deepEqual(where(it, hips, t), pelvis[k]);
    assert.deepEqual(own(it, armR.upper, t), other[k]);
  }
  layer.on = false;
  assert.deepEqual(check.map(t => own(it, i, t)), originals);
});

test('rotations across the quaternion sign boundary take the shorter turn', async () => {
  const it = await configure(), { perf, doc } = it, i = perf.rig.limbs.armL.upper;
  const first = newLayer('First angle');
  first.bones[perf.names[i]] = { r: [{ t: 0, v: [0, 170, 0] }] };
  doc.layers.push(first);
  const source = clip(it, [track(perf, i, [-170, -170], [0, 2], Y)]);
  blendMotion(it, { ...options, source, parts: ['armL'], weight: 0.5 });
  about(it, i, base[1], turn(perf, i, Y, 180));
});

test('the leg layer ends at a natural stance and never replaces an existing support', async () => {
  const it = await configure(t => Math.max(0, Math.min(0.23, (0.95 - t) * 0.65)));
  const { perf, doc, sources } = it, leg = perf.rig.limbs.legR;
  const stand = perf.check(doc, sources, duration, FPS, true).grounds.find(g => g.limb === 'legR');
  assert.ok(stand && stand.from > base[1] && stand.from < base[2]);
  const before = [stand.from, stand.from + 0.5 / FPS, stand.to].map(t => where(it, leg.toe, t));
  const source = clip(it, [track(perf, leg.lower, [70, 70], [0, 2])]);
  assert.throws(() => blendMotion(it, { ...options, base: [base[0], (stand.from + stand.to) / 2, duration], source, parts: ['legR'] }), /опирается/);
  const { layer } = blendMotion(it, { ...options, source, parts: ['legR'] });
  assert.deepEqual(doc.pins, []);
  assert.equal(layer.bones[perf.names[leg.lower]].r.at(-1).t, stand.from);
  [stand.from, stand.from + 0.5 / FPS, stand.to].forEach((t, i) => assert.ok(where(it, leg.toe, t).distanceTo(before[i]) < 0.0005));
  about(it, leg.lower, base[1], turn(perf, leg.lower, X, 42));
});

test('pins, grips, solo, the cycle seam and position-only tracks reject without a layer', async () => {
  const it = await configure(), { perf, doc } = it, i = perf.rig.limbs.armL.upper;
  const source = clip(it, [track(perf, i, [60, 60], [0, 2])]);
  const apply = more => blendMotion(it, { ...options, source, parts: ['armL'], ...more });
  doc.pins.push({ id: 'locked', limb: 'armL', at: 0.5, len: 0.2, pos: [0, 0, 0] });
  assert.throws(() => apply(), /закреплена/);
  doc.pins.length = 0;
  assert.throws(() => apply({ prop: { side: 'R', both: true } }), /держит предмет/);
  doc.layers[0].grip = { side: 'L', parts: [{ from: 0.4, to: 0.8, both: false }] };
  assert.throws(() => apply(), /держит предмет/);
  delete doc.layers[0].grip;
  doc.layers[0].solo = true;
  assert.throws(() => apply(), /соло/);
  doc.layers[0].solo = false;
  doc.seam = true;
  doc.range = [0.3, 1.4];
  assert.throws(() => apply(), /стык/);
  doc.seam = false;
  const p = perf.bones[i].position.toArray();
  const positionOnly = clip(it, [new T.VectorKeyframeTrack(`${perf.bones[i].name}.position`, [0, 2], [...p, ...p])]);
  assert.throws(() => apply({ source: positionOnly }), /нет вращений/);
  assert.throws(() => apply({ parts: ['root'] }), /корня/);
  assert.equal(doc.layers.length, 1);
});
