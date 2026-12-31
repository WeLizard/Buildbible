import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, man } from './motion_man.mjs';
import { bendOf, hingeOf } from '../src/buildbible/extensions/motion_studio/ui/bench/anatomy.mjs';
import { solvePoints } from '../src/buildbible/extensions/motion_studio/ui/bench/point-solve.mjs';
import { projectPoint } from '../src/buildbible/extensions/motion_studio/ui/bench/point-camera.mjs';

const camera = { right: [0.8, 0, 0.6], up: [0, 1, 0], cx: 0.5, cy: 0.85, scale: 0.35, aspect: 16 / 9 };
const defaults = { t: 0.5, fps: FPS, duration: 1, radius: 8, camera };
const angle = (axis, degrees) => new T.Quaternion().setFromAxisAngle(axis, degrees * Math.PI / 180);
const walkOnAir = () => man(1, () => [0, 0.22, 0]);
const pose = (it, t) => it.perf.pose(t, it.doc, it.sources);
const point = (perf, i) => perf.bones[i].getWorldPosition(new T.Vector3());

function observed(it, key, time, joints) {
  const { perf } = it, l = perf.rig.limbs[key];
  pose(it, time);
  perf._spin(perf.bones[l.upper], angle(new T.Vector3(0, 0, 1), l.kind === 'leg' ? 8 : 13));
  perf._spin(perf.bones[l.lower], angle(hingeOf(T, perf, l), 22));
  return joints.map(joint => ({ limb: key, joint, ...projectPoint(camera, point(perf, l[joint])) }));
}

function sample(it, key, time) {
  const { perf } = it, l = perf.rig.limbs[key];
  pose(it, time);
  return {
    positions: [l.upper, l.lower, l.end].map(i => point(perf, i)),
    world: perf.bones[l.end].getWorldQuaternion(new T.Quaternion()).normalize(),
    local: perf.bones[l.end].quaternion.clone().normalize(),
  };
}

test('joint pairs reach two visible marks together, keep bone lengths and restore their source by switching the layer off', async () => {
  for (const key of ['armL', 'legL']) {
    const it = await walkOnAir(), l = it.perf.rig.limbs[key], { t, radius } = defaults;
    const boundaries = [0.02, t - radius / FPS, t + radius / FPS, 0.99];
    const outside = boundaries.map(time => sample(it, key, time));
    const before = sample(it, key, t);
    const targets = observed(it, key, t, ['end', 'lower']);
    const { layer, errors } = solvePoints(it, { ...defaults, targets });
    assert.equal(it.doc.layers.at(-1), layer);
    assert.ok(errors.every(e => e < 0.005), `${key} misses: ${errors}`);
    const after = sample(it, key, t);
    for (let i = 1; i < 3; i += 1) {
      const length = row => row.positions[i].distanceTo(row.positions[i - 1]);
      assert.ok(Math.abs(length(after) - length(before)) < 1e-5);
    }
    assert.ok(l.kind === 'arm' ? after.world.angleTo(before.world) < 0.01 : after.local.angleTo(before.local) < 1e-6);
    assert.ok(bendOf(T, it.perf, l).back < 100);
    const errorsByReplay = targets.map((m, i) => {
      const seen = projectPoint(camera, after.positions[i === 0 ? 2 : 1]);
      return Math.hypot((seen.x - m.x) * camera.aspect, seen.y - m.y);
    });
    assert.deepEqual(errors, errorsByReplay);
    boundaries.forEach((time, i) => {
      const was = outside[i], seen = sample(it, key, time);
      assert.ok(seen.positions.every((p, k) => p.distanceTo(was.positions[k]) < 1e-8));
      assert.ok(seen.local.angleTo(was.local) < 1e-6 && seen.world.angleTo(was.world) < 1e-6);
    });
    layer.on = false;
    assert.deepEqual(sample(it, key, t), before);
  }
});

test('the first and last steps of a feathered correction are small on both sides', async () => {
  const it = await walkOnAir(), { t, radius } = defaults;
  const targets = observed(it, 'legR', t, ['lower', 'end']);
  const { layer } = solvePoints(it, { ...defaults, targets });
  function delta(frame) {
    const at = t + frame / FPS;
    layer.on = false;
    const before = sample(it, 'legR', at);
    layer.on = true;
    const after = sample(it, 'legR', at);
    return before.positions[2].distanceTo(after.positions[2]);
  }
  const peak = delta(0);
  assert.ok(peak > 0.01);
  for (const sign of [-1, 1]) {
    assert.ok(delta(sign * (radius - 0.5)) < 0.05 * peak);
    assert.ok(delta(sign * (radius - 1)) < 0.12 * peak);
    assert.ok(delta(sign * (radius / 2)) > 0.35 * peak);
    assert.ok(delta(sign * (radius / 2)) < 0.65 * peak);
  }
});

test('a single elbow or wrist mark can correct the pose on its own', async () => {
  for (const joint of ['lower', 'end']) {
    const it = await walkOnAir(), targets = observed(it, 'armR', 0.5, [joint]);
    const { errors } = solvePoints(it, { ...defaults, targets });
    assert.ok(errors[0] < 0.005, `${joint} missed by ${errors[0]}`);
  }
});

test('a pin, a grip and solo each refuse a layer', async () => {
  const it = await walkOnAir(), { doc } = it;
  const targets = observed(it, 'armL', 0.5, ['end']);
  const apply = prop => solvePoints(it, { ...defaults, targets, prop });
  doc.pins.push({ limb: 'armL', at: 0.4, len: 0.2, fadeIn: 0, fadeOut: 0, pos: [0, 0, 0] });
  assert.throws(() => apply(), /закреплена/);
  doc.pins.length = 0;
  assert.throws(() => apply({ side: 'R', both: true }), /держит предмет/);
  doc.layers[0].grip = { side: 'L', parts: [{ from: 0.3, to: 0.7, both: false }] };
  assert.throws(() => apply(), /держит предмет/);
  delete doc.layers[0].grip;
  doc.layers[0].solo = true;
  assert.throws(() => apply(), /соло/);
  assert.equal(doc.layers.length, 1);
});

test('a correction in the air fades out by the next natural stance with the planted toe unchanged', async () => {
  const it = await man(1, t => [0, Math.max(0, 0.24 * (1 - t / 0.6)), 0]), { perf, doc, sources } = it;
  const stand = perf.check(doc, sources, 1, FPS, true).grounds.find(g => g.limb === 'legL');
  assert.ok(stand && stand.from >= 6 / FPS && stand.to - stand.from >= 3 / FPS);
  const t = stand.from - 5 / FPS, firstHalf = stand.from + 0.5 / FPS;
  const toe = time => { pose(it, time); return point(perf, perf.rig.limbs.legL.toe); };
  const checkpoints = [stand.from, firstHalf, stand.to], original = checkpoints.map(toe);
  const blocked = observed(it, 'legL', firstHalf, ['lower', 'end']);
  assert.throws(() => solvePoints(it, { ...defaults, t: firstHalf, targets: blocked }), /опирается/);
  const targets = observed(it, 'legL', t, ['lower', 'end']);
  assert.ok(solvePoints(it, { ...defaults, t, targets }).layer);
  checkpoints.forEach((time, i) => assert.ok(toe(time).distanceTo(original[i]) < 0.0005));
  assert.deepEqual(doc.pins, []);
});

test('a duplicated cycle boundary cannot be edited on just one side of the loop', async () => {
  const it = await walkOnAir(), original = JSON.stringify(it.doc);
  it.perf.cyclic = true;
  for (const t of [0, defaults.duration]) {
    const targets = observed(it, 'armR', t, ['end']);
    assert.throws(() => solvePoints(it, { ...defaults, t, targets }), /цикла/);
    assert.equal(JSON.stringify(it.doc), original);
  }
});

test('bad and unreachable marks preserve the assembly', async () => {
  const it = await walkOnAir(), original = JSON.stringify(it.doc);
  for (const targets of [[], [{ limb: 'armL', joint: 'end', x: NaN, y: 0.5 }], [{ limb: 'armL', joint: 'end', x: 0.01, y: 0.01 }]]) {
    assert.throws(() => solvePoints(it, { ...defaults, targets }), /метк/i);
    assert.equal(JSON.stringify(it.doc), original);
  }
});
