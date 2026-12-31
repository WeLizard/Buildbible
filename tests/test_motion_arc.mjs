import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, T, figure, laid } from './motion_man.mjs';
import { MotionTrail } from '../src/buildbible/extensions/motion_studio/ui/bench/motion-trail.mjs';
import { smoothArc } from '../src/buildbible/extensions/motion_studio/ui/bench/arc.mjs';
import { newDoc } from '../src/buildbible/extensions/motion_studio/ui/bench/doc.mjs';

const move = (it, key, a, b, strength) => smoothArc(it, key, a / FPS, b / FPS, FPS, strength);
const V = (...xyz) => new T.Vector3(...xyz);
const at = (it, key, frame) => {
  const { perf, doc, sources } = it;
  perf.pose(frame / FPS, doc, sources);
  const end = perf.bones[perf.rig.limbs[key].end];
  return { p: end.getWorldPosition(V()), q: end.getWorldQuaternion(new T.Quaternion()) };
};
const frames = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);

async function clip(key = 'armL', noise = 0.016, shortReach = false) {
  const perf = await figure(), { upper, lower, end } = perf.rig.limbs[key], hips = perf.rig.hips;
  const times = frames(0, 30).map(f => f / FPS), document = newDoc(), sources = { strips: new Map() };
  const chain = [upper, lower, end], poses = chain.map(() => []), hipsTrack = [];
  const root = perf.bones[hips], orientation = perf.restTurn[end], start = perf.restWorld[upper], home = perf.restWorld[end];
  const along = home.clone().sub(start).normalize(), span = start.distanceTo(perf.restWorld[lower]) + perf.restWorld[lower].distanceTo(home);
  for (const [i, t] of times.entries()) {
    perf.pose(t, document, sources);
    const bend = 0.05 * Math.sin(Math.PI * t), jitter = (i % 2 ? -1 : 1) * noise;
    let goal;
    if (shortReach) {
      // The unedited wrist is just within reach on the one frame where the body moves away.
      root.position.copy(root.parent.worldToLocal(perf.restWorld[hips].clone().addScaledVector(along, i === 15 ? -0.07 : 0)));
      root.updateMatrixWorld(true);
      goal = start.clone().addScaledVector(along, span * 0.997 - (i === 15 ? 0.07 : 0));
    } else {
      goal = home.clone().addScaledVector(along, -0.09).add(V(0, key.startsWith('arm') ? -0.09 : 0, bend + jitter));
    }
    const turn = new T.Quaternion().setFromAxisAngle(V(0, 1, 0), 0.3 * t).multiply(orientation);
    assert.ok(perf.solveLimb(perf.rig.limbs[key], goal, turn) < 0.002);
    chain.forEach((j, k) => poses[k].push(...perf.bones[j].quaternion.toArray()));
    hipsTrack.push(...root.position.toArray());
  }
  return laid(perf, 1, [
    new T.VectorKeyframeTrack(`${root.name}.position`, times, hipsTrack),
    ...chain.map((j, k) => new T.QuaternionKeyframeTrack(`${perf.bones[j].name}.quaternion`, times, poses[k])),
  ]);
}

test('picking a visible trail dot respects the selected interval, camera and the nearest time at a crossing', () => {
  const trail = new MotionTrail(T), cam = new T.OrthographicCamera(-1, 1, 1, -1, 0.1, 8);
  cam.position.z = 3;
  cam.updateMatrixWorld(true);
  const pick = (x, t = 0) => trail.pick(cam, { x, y: 0 }, { width: 500, height: 300 }, t);
  trail.sample([V(-0.2, 0, 0), V(0, 0, 1), V(0.7, 0, 4), V(0, 0, 0), V(0.2, 0, 0)], 30);
  assert.equal(pick(-0.2), 0);
  assert.equal(pick(0.7), null);
  assert.equal(pick(0.01), 1 / 30);
  assert.equal(pick(0, 0.1), 0.1);
  trail.range([2 / 30, 4 / 30]);
  assert.equal(pick(-0.2), null);
  assert.equal(pick(0), 0.1);
  trail.range(null);
  assert.equal(pick(-0.2), 0);
  trail.group.visible = false;
  assert.equal(pick(0.2), null);
  trail.dispose();
});

test('grip protection follows hand, interval and enabled layers', async () => {
  const it = await clip(), l = it.doc.layers[0], part = { from: 0.25, to: 0.6, both: true };
  l.grip = { side: 'R', parts: [part] };
  assert.throws(() => move(it, 'armL', 5, 25), /держит предмет/);
  part.both = false;
  assert.throws(() => move(it, 'armR', 5, 25), /держит предмет/);
  assert.ok(move(it, 'armL', 5, 25).layer);
  part.both = true;
  l.on = false;
  assert.ok(move(it, 'armL', 5, 25).layer);
});

const roughness = points => points.slice(1, -1).reduce((sum, p, k) =>
  sum + points[k].p.clone().add(points[k + 2].p).addScaledVector(p.p, -2).lengthSq(), 0);

test('the wrist loses jitter while keeping the main arc, the chosen boundaries and its orientation', async () => {
  const it = await clip(), key = 'armL', { perf, doc, sources } = it;
  const before = frames(0, 30).map(f => at(it, key, f));
  const exact = [0, 4.9, 5, 25, 25.1, 30].map(f => at(it, key, f));
  const bakedBefore = perf.bake(doc, sources, 0, 1, FPS);
  const { layer, miss } = move(it, key, 5, 25);
  assert.equal(layer.name, 'Дуга левой кисти');
  assert.equal(doc.layers.at(-1), layer);
  assert.ok(miss >= 0 && miss < 0.01, `${miss} m`);
  const after = frames(0, 30).map(f => at(it, key, f));
  assert.ok(roughness(after.slice(9, 22)) < 0.5 * roughness(before.slice(9, 22)), 'jitter drops in the centre of the selection');
  assert.ok(after[15].p.z - (after[5].p.z + after[25].p.z) / 2 > 0.03, 'the arc keeps its bow');
  assert.ok(after.every((joint, i) => joint.q.angleTo(before[i].q) < 0.02), 'the animated wrist keeps its orientation');
  [0, 4.9, 5, 25, 25.1, 30].forEach((f, i) => {
    const current = at(it, key, f);
    assert.deepEqual(current.p.toArray(), exact[i].p.toArray());
    assert.deepEqual(current.q.toArray(), exact[i].q.toArray());
  });
  const bakedAfter = perf.bake(doc, sources, 0, 1, FPS);
  assert.deepEqual(perf.bake(doc, sources, 0, 1, FPS), bakedAfter);
  layer.on = false;
  assert.deepEqual(perf.bake(doc, sources, 0, 1, FPS), bakedBefore);
  layer.on = true;
  const second = move(it, key, 5, 25);
  assert.notEqual(second.layer.id, layer.id);
  second.layer.on = false;
  assert.deepEqual(perf.bake(doc, sources, 0, 1, FPS), bakedAfter);
});

test('five frames suffice to smooth a foot, including an off-grid selection', async () => {
  const it = await clip('legL'), key = 'legL', middle = 15.1;
  const p = at(it, key, middle);
  const { layer } = move(it, key, middle - 2, middle + 2);
  assert.equal(layer.name, 'Дуга левой стопы');
  const current = at(it, key, middle);
  assert.ok(current.p.distanceTo(p.p) > 0.003);
  assert.ok(current.q.angleTo(p.q) < 0.01);
});

test('the tool leaves no layer for a smooth path, a short selection or an active solo', async () => {
  const it = await clip('armL', 0), { doc } = it, initial = JSON.stringify(doc);
  assert.throws(() => move(it, 'armL', 5, 25), /дуга уже ровная/);
  assert.throws(() => move(it, 'armL', 5, 8), /не меньше пяти кадров/);
  assert.equal(JSON.stringify(doc), initial);
  doc.layers[0].solo = true;
  assert.throws(() => move(it, 'armL', 5, 25), /соло/);
  assert.equal(doc.layers.length, 1);
});

test('a short or cyclic pin stops smoothing, a fully released pin does not', async () => {
  const it = await clip(), { doc } = it, key = 'armL';
  const pin = { id: 'hold', limb: key, at: 0.389, len: 0.002, fadeIn: 0, fadeOut: 0, pos: at(it, key, 12).p.toArray() };
  doc.pins.push(pin);
  assert.throws(() => move(it, key, 5, 25), /действует удержание/);
  pin.at += 1;
  pin.cycle = 1;
  assert.throws(() => move(it, key, 5, 25), /действует удержание/);
  assert.equal(doc.layers.length, 1);
  doc.strips.push({ on: true, at: 0.1, len: 0.8, free: [pin.id] });
  assert.equal(move(it, key, 5, 25).layer.name, 'Дуга левой кисти');
});

test('an unreachable goal leaves the entire document as it was', async () => {
  const it = await clip('armL', 0, true), before = JSON.stringify(it.doc);
  assert.throws(() => move(it, 'armL', 11, 19, 1), /цель.*не достигается/);
  assert.equal(JSON.stringify(it.doc), before);
});
