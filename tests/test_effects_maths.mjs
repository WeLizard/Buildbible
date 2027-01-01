// The mathematics in the nodes of «Эффекты»: where particles are born on a figure, how a strange attractor leads them, what a signal gives, and the programs of what flows over a shape.
import assert from 'node:assert/strict';
import test from 'node:test';

import * as E from '../src/buildbible/extensions/effects/ui/effect.mjs';
import { chain, CHAOS, control, spec } from '../src/buildbible/extensions/effects/ui/flow.mjs';
import { fragment, LOOKS, paintKey, paintOf } from '../src/buildbible/extensions/effects/ui/looks.mjs';
import { chance, particleAt } from '../src/buildbible/extensions/effects/ui/particles.mjs';
import { SHELLS, shellBody } from '../src/buildbible/extensions/effects/ui/shapes.mjs';

const still = { particleSpeed: 0, emitterRadius: 0, gravity: 0, drag: 0, emissionDuration: 0, particleLife: 2 };
const cloud = (steps, more = {}) => E.readEffect({ schema: 'sample.vfx/1.5', duration: 3, layers: [{ id: 'one', asset: '', renderMode: 'burst3d', start: 0, end: 3, ...still, particleCount: 120, ...more, flow: chain(steps) }] }).layers[0];
const born = (form, more = {}, layer = {}) => { const l = cloud([['shape', { form, size: 1, out: 0, around: 0, even: 1, ...more }]], layer); return Array.from({ length: l.particleCount }, (_, i) => particleAt(l, i, 0.001)); };
const near = (a, b, by, words) => assert.ok(Math.abs(a - b) <= by, `${words || ''}: ${a} against ${b}`);

test('every form gives every particle a place of its own within its size, the same for the same number', () => {
  for (const form of spec.params.shape.form.of) for (const even of [0, 1]) {
    const one = born(form, { even }), far = one.map(p => Math.hypot(p.x, p.y, p.z));
    assert.ok(one.every(p => [p.x, p.y, p.z].every(Number.isFinite)), form);
    assert.ok(Math.max(...far) <= (form === 'gauss' ? 2.6 : form === 'box' ? 1.74 : 1.25) && Math.max(...far) > 0.5, `${form}: as far as ${Math.max(...far)}`);
    assert.ok(new Set(one.map(p => [p.x, p.y, p.z].map(v => v.toFixed(4)).join())).size > 110, `${form}: many in one place`);
    assert.deepEqual(born(form, { even }).map(p => p.x), one.map(p => p.x), form);
  }
});

test('the cloud of Gauss is dense in the middle: two thirds within one deviation along an axis', () => {
  const all = born('gauss', {}, { particleCount: 1500 }), within = k => all.filter(p => Math.abs(p.x) < 0.5 * k).length / all.length;
  near(within(1), 0.683, 0.05, 'one deviation'); near(within(2), 0.954, 0.03, 'two');
  near(all.reduce((s, p) => s + p.x, 0) / all.length, 0, 0.05, 'the middle');
});

test('a sunflower: every next seed stands by the golden angle and the disc is filled evenly', () => {
  const all = born('sunflower', { even: 1 }, { particleCount: 400 }), angle = p => Math.atan2(p.y, p.x), golden = Math.PI * (3 - Math.sqrt(5)), turn = v => ((v % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI);
  for (let i = 5; i < 395; i += 30) near(turn(angle(all[i + 1]) - angle(all[i])), golden, 1e-6, 'the angle');
  near(all.filter(p => Math.hypot(p.x, p.y) < 0.5).length / 400, 0.25, 0.01, 'a quarter of the seeds lies in a quarter of the disc');
});

test('a knot closes and never meets itself; a heart has two sides alike and a tip below', () => {
  const knot = born('knot', { even: 1 }), step = (a, b) => Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
  const steps = knot.map((p, i) => step(p, knot[(i + 1) % knot.length])); assert.ok(Math.max(...steps) < 0.12, 'one line without a gap');
  knot.forEach((p, i) => knot.forEach((q, j) => { const apart = Math.min(Math.abs(i - j), knot.length - Math.abs(i - j)); if (apart > 8) assert.ok(step(p, q) > 0.2, `${i} and ${j} touch`); }));
  const heart = born('heart', { even: 1 }), low = heart.reduce((a, b) => (b.y < a.y ? b : a));
  near(low.x, 0, 0.05, 'the tip is in the middle'); near(Math.max(...heart.map(p => p.x)), -Math.min(...heart.map(p => p.x)), 0.01, 'alike');
});

test('a strange attractor leads for as long as is asked and never lets a particle out of its figure', () => {
  for (const kind of Object.keys(CHAOS)) {
    const l = cloud([['shape', { form: 'ball', size: 0.6, out: 0 }], ['chaos', { kind, size: 1, speed: 3 }]], { particleCount: 24, particleLife: 2.4, particleSpeed: 0 });
    let went = 0;
    for (let i = 0; i < 24; i += 1) { let was = null; for (let t = 0.05; t < 1.9; t += 0.05) { const p = particleAt(l, i, t); if (!p.alive) break; assert.ok(Math.max(Math.abs(p.x), Math.abs(p.y), Math.abs(p.z)) < 1.6, `${kind}: ${[p.x, p.y, p.z]}`); if (was) went += Math.hypot(p.x - was.x, p.y - was.y, p.z - was.z); was = p; } }
    assert.ok(went / 24 > 1, `${kind} stands still: ${went / 24}`);
    assert.deepEqual(particleAt(l, 3, 1.234), particleAt(l, 3, 1.234), 'seeking gives the same place');
  }
});

test('a bell and a spring as signals: the peak, the width, the last rest', () => {
  const of = (type, params) => { const nodes = new Map([['s', { id: 's', type, enabled: true, params, drive: 'life' }]]); return v => control(nodes, 's', v, 0.5); };
  const bell = of('bell', { peak: 0.4, width: 0.1 }); near(bell(0.4), 1, 1e-9, 'the peak'); near(bell(0.5), Math.exp(-0.5), 1e-9, 'one width off'); near(bell(0.3), bell(0.5), 1e-9, 'both sides alike'); assert.ok(bell(1) < 1e-4);
  const spring = of('spring', { times: 3, fall: 5 }); near(spring(0), 0, 1e-9, 'from rest'); near(spring(1), 1, 0.01, 'to rest');
  const way = Array.from({ length: 100 }, (_, i) => spring(i / 99)); assert.ok(Math.max(...way) > 1.3 && way.slice(20).some(v => v < 0.9), 'it goes beyond and comes back'); assert.ok(way.every(v => v >= 0));
});

test('a throw sends the whole layer one way and the air holds it as it holds the rest', () => {
  const at = (steps, t, more) => particleAt(cloud(steps, { particleCount: 1, ...more }), 0, t);
  near(at([['throw', { x: 2, y: 1, z: -1 }]], 0.5).x, 1, 1e-6, 'even'); near(at([['throw', { x: 2, y: 1, z: -1 }]], 0.5).z, -0.5, 1e-6, 'in depth');
  assert.ok(at([['throw', { x: 2, y: 0, z: 0 }], ['brake', { power: 6 }]], 1).x < 0.5, 'held back'); near(at([['throw', { x: 2, y: 0, z: 0 }], ['throw', { x: -2, y: 3, z: 0 }]], 0.5).x, 0, 1e-6, 'two throws add up');
});

test('what flows over a shape: every kind is a program of its own, with relief and without, and its brackets meet', () => {
  const keys = new Set(), kinds = spec.params.stream.kind.of;
  for (const kind of kinds) for (const relief of [0, 0.6]) {
    const nodes = chain([['stream', { kind, relief }]]).nodes, made = paintOf(nodes); keys.add(paintKey(nodes)); assert.ok(made.block, 'it needs the noise');
    for (const look of ['body', ...LOOKS]) { const code = fragment(look, false, made), count = sign => code.split(sign).length; assert.equal(count('('), count(')'), `${kind} ${look}`); assert.equal(count('{'), count('}'), `${kind} ${look}`); assert.ok(!/undefined|NaN|\[object/.test(code), `${kind} ${look}`); }
  }
  assert.equal(keys.size, kinds.length * 2);
});

test('a shell is whole: its points are finite, every look of a point has the length of one, those that go round close', () => {
  const THREE = { BufferGeometry: class { attributes = {}; setAttribute(k, v) { this.attributes[k] = v; return this; } setIndex(v) { this.index = v; return this; } computeBoundingSphere() {} }, Float32BufferAttribute: class { constructor(array, size) { Object.assign(this, { array: [...array], size }); } } };
  for (const name of SHELLS) {
    const g = shellBody(THREE, name), { position, normal, uv } = Object.fromEntries(Object.entries(g.attributes).map(([k, v]) => [k, v.array])), count = position.length / 3;
    assert.ok(position.every(Number.isFinite) && Math.max(...position.map(Math.abs)) < 2.5, name); assert.equal(uv.length / 2, count); assert.ok(g.index.every(i => i < count) && g.index.length > 1000, name);
    for (let i = 0; i < count; i += 7) near(Math.hypot(...normal.slice(i * 3, i * 3 + 3)), 1, 1e-6, `${name}: where it looks`);
    if (['tube', 'funnel', 'dome', 'globe', 'hoop', 'ground'].includes(name)) for (let j = 0; j <= 20; j += 1) { const a = j * 65 * 3, b = a + 64 * 3; for (let k = 0; k < 3; k += 1) near(position[a + k], position[b + k], 1e-6, `${name}: the seam`); }
  }
  const surge = shellBody(THREE, 'surge').attributes.position.array, tops = Array.from({ length: 65 }, (_, i) => Math.max(...Array.from({ length: 21 }, (_, j) => surge[(j * 65 + i) * 3 + 1])));
  assert.ok(tops[32] > 3 * tops[2] && new Set(tops.slice(16, 48).map(v => v.toFixed(2))).size > 6, 'the crest of a wave is uneven and its ends are low');
});

test('chance is even and no two channels are alike', () => {
  const row = channel => Array.from({ length: 400 }, (_, i) => chance(7, i, channel)), mean = v => v.reduce((a, b) => a + b, 0) / v.length;
  for (const channel of [10, 11, 12, 15, 16, 17]) near(mean(row(channel)), 0.5, 0.05, `channel ${channel}`);
  assert.notDeepEqual(row(10), row(11));
});
