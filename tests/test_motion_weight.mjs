// The weight of a figure: where it stands, how it flies, and how the tool puts both right. On the figure of the workshop
// itself, because the mass is measured from its skin; on a bare skeleton for captures that have none.
import test from 'node:test';
import assert from 'node:assert/strict';
import { FPS, G, man, T } from './motion_man.mjs';
import { WeightShow } from '../src/buildbible/extensions/motion_studio/ui/bench/weight-show.mjs';
const { Performer } = await import('../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs');
const { inspect, looseWeight, settleWeight } = await import('../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');
const { beyond, readWeight } = await import('../src/buildbible/extensions/motion_studio/ui/bench/weight.mjs');

const kinds = found => looseWeight(found).map(m => m.kind);
const jump = (from, long, up) => t => { const x = t - from; return [0, x > 0 && x < long ? up(x, long) : 0, 0]; };
const fall = (x, long) => 0.5 * G * x * (long - x);

test('the middle of the mass is in the belly and stands over the feet', async () => {
  const it = await man(1), found = inspect(it), { mass, feet, gap, low } = it.perf.scales.now(), h = it.perf.height;
  assert.ok(mass[1] / h > 0.5 && mass[1] / h < 0.62, `${mass[1] / h} of the height`);
  assert.ok(Math.abs(mass[0]) < 0.02 * h, 'neither on the left leg nor on the right one');
  assert.ok(feet.length > 5 && Math.abs(gap) < 0.01 * h && Math.abs(low - 1) < 0.01);
  assert.deepEqual(beyond(feet, [mass[0], mass[2]]), [0, 0]);
  assert.deepEqual(kinds(found), []);
});

test('how far a point lies beyond a rim', () => {
  const field = [[0, 0], [1, 0], [1, 1], [0, 1]];
  assert.deepEqual(beyond(field, [0.5, 0.5]), [0, 0]);
  assert.deepEqual(beyond(field, [1.5, 0.5]), [0.5, 0]);
  assert.deepEqual(beyond(field, [-3, -4]), [-3, -4]);
  assert.deepEqual(beyond([], [1, 1]), [0, 0], 'one who stands on nothing is another matter');
});

test('one who leans away from his feet loses his balance, and the hips bring it back with the feet where they were', async () => {
  const legs = 0.9, a = t => 0.45 * Math.min(1, Math.max(0, (t - 0.5) / 0.6)) * Math.min(1, Math.max(0, (3 - t) / 0.6)), it = await man(3.5, t => [0, -legs * (1 - Math.cos(a(t))), legs * Math.sin(a(t))],
    { LeftUpLeg: a, RightUpLeg: a, LeftFoot: t => -a(t), RightFoot: t => -a(t) });
  const found = looseWeight(inspect(it)), foot = it.perf.rig.limbs.legL.end, place = () => { it.perf.pose(1.7, it.doc, it.sources, false); return it.perf.bones[foot].getWorldPosition(new T.Vector3()); };
  assert.deepEqual(found.map(m => m.kind), ['balance']);
  assert.match(found[0].text, /^Теряет равновесие: вес на \d+ см впереди опоры$/);
  assert.ok(found[0].from > 0.5 && found[0].to < 3);
  const was = place(), hips = it.perf.bones[it.perf.rig.hips].getWorldPosition(new T.Vector3());
  assert.deepEqual(kinds(settleWeight(it, found)), []);
  assert.ok(place().distanceTo(was) < 0.01, 'the foot stayed');
  const back = hips.sub(it.perf.bones[it.perf.rig.hips].getWorldPosition(new T.Vector3())).dot(it.perf.facing());
  assert.ok(back > 0.03, `the hips went back by ${back}`);
  const layers = it.doc.layers.filter(l => l.name === 'Вес'), keys = Object.values(layers[0].bones)[0].p;
  assert.equal(layers.length, 1, 'in a layer of its own, to be weakened or switched off');
  assert.ok(keys.length > 4 && keys.length < 26, `${keys.length} keys on three seconds: few enough to go on by hand`);
});

test('a jump that falls as things fall is let be, one that hangs or leaves its arc is told of and put right', async () => {
  assert.deepEqual(kinds(inspect(await man(2, jump(0.6, 0.6, fall)))), []);
  const hung = await man(2, jump(0.6, 0.7, (x, long) => 0.3 * Math.min(1, x / 0.1, (long - x) / 0.1))), slow = looseWeight(inspect(hung));
  assert.deepEqual(slow.map(m => m.kind), ['hang']);
  assert.deepEqual(kinds(settleWeight(hung, slow)), []);
  assert.ok(hung.weight.flights[0].fall > 0.55 * G);
  const crooked = await man(2, jump(0.6, 0.6, (x, long) => fall(x, long) + 0.09 * Math.sin(4 * Math.PI * x / long))), off = looseWeight(inspect(crooked)), length = m => m.flight.b - m.flight.a;
  assert.deepEqual(off.map(m => m.kind), ['arc']);
  assert.deepEqual(kinds(settleWeight(crooked, off)), []);
  assert.ok(Math.abs(length({ flight: crooked.weight.flights[0] }) - length(off[0])) <= 1, 'it takes off and lands when it did');
});

test('a leap that hangs only because it was slowed down is told of the pace, and the weight is not called to blame', async () => {
  const it = await man(2, jump(0.6, 0.6, fall));
  it.doc.tempo = [{ from: 0.4, to: 1.4, rate: 0.5 }];
  const slow = inspect(it).filter(m => m.kind === 'hang');
  assert.equal(slow.length, 1);
  assert.match(slow[0].text, /^Зависает в прыжке: .* — из-за темпа отрезка$/);
  assert.deepEqual(looseWeight(slow), [], 'there is nothing in the leap itself to put right');
  const hung = await man(2, jump(0.6, 0.7, (x, long) => 0.3 * Math.min(1, x / 0.1, (long - x) / 0.1)));
  hung.doc.tempo = [{ from: 0.4, to: 1.5, rate: 0.9 }];
  const both = looseWeight(inspect(hung));
  assert.deepEqual(both.map(m => m.kind), ['hang']);
  assert.doesNotMatch(both[0].text, /темпа/);
});

test('one who hangs over the floor comes down on it', async () => {
  const it = await man(2, jump(0.6, 0.8, (x, long) => 0.12 * Math.min(1, x / 0.08, (long - x) / 0.08))), found = looseWeight(inspect(it));
  assert.deepEqual(found.map(m => m.kind), ['float']);
  assert.match(found[0].text, /не достают до него на 1[12] см/);
  assert.deepEqual(kinds(settleWeight(it, found)), []);
  assert.ok(Math.max(...it.weight.rows.map(r => r.gap)) < 0.03);
});

test('one who sits is held by a chair that is not in the clip', async () => {
  const it = await man(2, () => [0, -0.45, 0], { LeftUpLeg: () => -1.5, RightUpLeg: () => -1.5, LeftLeg: () => 1.5, RightLeg: () => 1.5 });
  assert.deepEqual(kinds(inspect(it)), []);
});

/** Weighed frames made by hand: the mass goes along x, the feet come and go. */
const HANDY = { height: 1.8, rig: { hips: 0, partOf: ['root'], limbs: {} }, names: ['Hips'] };
const field = (x, w = 0.05) => [[x - w, -0.1], [x + w, -0.1], [x + w, 0.1], [x - w, 0.1]];
const rowsOf = (n, mass, feet) => Array.from({ length: n }, (_, f) => ({ mass: [mass(f), 1, 0], feet: feet(f), gap: 0, low: 1, front: [0, 1] }));

test('a body on the way to a foot that comes down at once is caught by it; without that foot it falls', () => {
  const walk = f => 0.02 * f, step = f => field(Math.floor(f / 15) * 0.3 + 0.1);
  assert.deepEqual(readWeight(HANDY, rowsOf(60, walk, step), FPS).marks, []);
  const alone = readWeight(HANDY, rowsOf(40, walk, () => field(0.1)), FPS).marks;
  assert.deepEqual(alone.map(m => m.kind), ['balance']);
  assert.match(alone[0].text, /слева от опоры/, 'it looks along +Z, so +X is its left side');
});

test('around a jerk of the whole body there is nothing to weigh', () => {
  const rows = () => rowsOf(60, f => (f >= 25 && f < 40 ? 0.5 : 0), () => field(0));
  assert.equal(readWeight(HANDY, rows(), FPS).marks.length, 1);
  assert.deepEqual(readWeight(HANDY, rows(), FPS, [{ from: 25, to: 40 }]).marks, []);
});

test('a skeleton without a skin weighs as people do, and one that has no legs is not weighed', () => {
  const root = new T.Group(), make = (name, parent, ...at) => { const b = new T.Bone(); b.name = name; b.position.set(...at); parent.add(b); return b; };
  const hips = make('Hips', root, 0, 0.95, 0), chest = make('Spine1', make('Spine', hips, 0, 0.15, 0), 0, 0.25, 0); make('HeadTop_End', make('Head', make('Neck', chest, 0, 0.15, 0), 0, 0.08, 0), 0, 0.2, 0);
  for (const [side, s] of [['Left', 1], ['Right', -1]]) {
    make(`${side}ToeBase`, make(`${side}Foot`, make(`${side}Leg`, make(`${side}UpLeg`, hips, 0.1 * s, 0, 0), 0, -0.43, 0), 0, -0.44, 0), 0, -0.07, 0.14);
    make(`${side}Hand`, make(`${side}ForeArm`, make(`${side}Arm`, chest, 0.18 * s, 0.1, 0), 0, -0.28, 0), 0, -0.25, 0);
  }
  root.updateMatrixWorld(true);
  const perf = new Performer(T, root), { mass, feet } = perf.scales.now();
  assert.ok(mass[1] > 0.85 && mass[1] < 1.1, String(mass[1]));
  assert.ok(Math.abs(mass[0]) < 1e-6 && feet.length >= 4);
  assert.deepEqual(beyond(feet, [mass[0], mass[2]]), [0, 0]);
  const snake = new T.Group(); make('Tail_02', make('Tail_01', make('Hips', snake, 0, 0.1, 0), 0, 0, -0.2), 0, 0, -0.2); snake.updateMatrixWorld(true);
  assert.equal(new Performer(T, snake).scales, null);
});

test('the weight of a figure that stands still is drawn once', () => {
  const scales = { mass: [0, 1, 0], feet: [[-.1, 0, 0], [.1, 0, 0], [.1, 0, .2], [-.1, 0, .2]] }, show = new WeightShow(T, { height: 1.7, scales: { now: () => scales } });
  const shapes = () => show.parts.map(o => o.geometry);
  show.draw(null, 0);
  const stood = shapes();
  show.draw(null, 0);
  assert.deepEqual(shapes().map((g, k) => g === stood[k]), stood.map(() => true));
  scales.mass = [.05, 1, 0]; show.draw(null, 1);
  assert.notEqual(show.drop.geometry, stood[show.parts.indexOf(show.drop)]);
  assert.ok(Math.abs(show.drop.geometry.attributes.position.getX(0) - .05) < 1e-6);
});
