// Particles of the new kind without a browser: nodes of the picture, sheets of drawings, one layer born of another, light over the whole effect.
import assert from 'node:assert/strict';
import test from 'node:test';

import * as E from '../src/buildbible/extensions/effects/ui/effect.mjs';
import * as K from '../src/buildbible/extensions/effects/ui/kits.mjs';
import { boltOf } from '../src/buildbible/extensions/effects/ui/bolt.mjs';
import { chain, compileFlow, control, normalOf, spec, validateFlow } from '../src/buildbible/extensions/effects/ui/flow.mjs';
import { FORMAT } from '../src/buildbible/extensions/effects/ui/format.mjs';
import { lightOf } from '../src/buildbible/extensions/effects/ui/light.mjs';
import { fragment, LOOKS, paintKey, paintOf } from '../src/buildbible/extensions/effects/ui/looks.mjs';
import { isRun, sheetNamed, sheetOf, wayOf } from '../src/buildbible/extensions/effects/ui/motion.mjs';
import { arrange, choiceOf, courseOf, found, labelOf, names, NODES, PARTS, upTo, zonesOf } from '../src/buildbible/extensions/effects/ui/node-kit.mjs';
import { DEMOED, demoOf } from '../src/buildbible/extensions/effects/ui/node-demos.mjs';
import { particleAt } from '../src/buildbible/extensions/effects/ui/particles.mjs';
import * as R from '../src/buildbible/extensions/effects/ui/rules.mjs';
import { newSheet } from '../src/buildbible/extensions/effects/ui/sheets.mjs';
import { buildOf, effectFrom, LIVE } from '../src/buildbible/extensions/effects/ui/storyboard.mjs';

const read = (layers, more = {}) => E.readEffect({ schema: 'sample.vfx/1.5', duration: 2, ...more, layers: layers.map((l, i) => ({ id: `l${i}`, asset: '', renderMode: 'burst3d', start: 0, end: 2, ...l })) });
const quiet = { particleSpeed: 0, emitterRadius: 0, gravity: 0, drag: 0 };
/** A round spot in a frame of 64 by 64. */
const spot = (cx, cy, r = 9, n = 64) => Float32Array.from({ length: n * n }, (_, p) => { const d = Math.hypot(p % n - cx, Math.floor(p / n) - cy); return Math.max(0, Math.min(1, r - d + 1)); });

test('every node has a part, a name, words for what it does and for each of its values', () => {
  const parts = new Set(PARTS.map(p => p[0]));
  assert.deepEqual(Object.keys(NODES).sort(), Object.keys(spec.params).sort());
  for (const [type, [part, name, does]] of Object.entries(NODES)) {
    assert.ok(parts.has(part) && name && does, type);
    assert.equal(part === 'signal', spec.signals.includes(type), type);
    for (const [key, range] of Object.entries(spec.params[type])) {
      assert.ok(labelOf(type, key), `${type}.${key}`);
      for (const one of range.of || []) assert.notEqual(choiceOf(one), one, `${type}.${key}: «${one}» has no words`);
    }
    assert.doesNotThrow(() => validateFlow(chain([[type, {}]].filter(() => part !== 'signal')), 'burst3d'), type);
  }
  assert.equal(new Set(Object.values(names)).size, Object.keys(names).length, 'two nodes of one name');
  assert.ok(found('огонь').length && !found('такого нет').length);
});

test('the picture of a particle is put together of the nodes, in the order that is right for the program', () => {
  const nodes = chain([['warp', {}], ['twist', {}], ['texture', { kind: 'cells' }], ['mask', { form: 'up' }], ['heat', {}], ['tones', {}]]).nodes, made = paintOf(nodes);
  assert.ok(made.before.indexOf('p1_turns') < made.before.indexOf('p0_power'), 'what moves the place goes from the last to the first');
  assert.ok(made.after.indexOf('p2_scale') < made.after.indexOf('p4_lift') && made.after.indexOf('p4_lift') < made.after.indexOf('p5_count'), 'what works on the colour goes as it stands');
  for (const name of Object.keys(made.values)) assert.match(made.uniforms, new RegExp(` ${name};`));
  assert.notEqual(paintKey(nodes), paintKey(chain([['warp', {}], ['twist', {}], ['texture', { kind: 'clouds' }]]).nodes), 'another kind is another program');
  for (const look of [...LOOKS, 'picture']) {
    const code = fragment(look, false, made), open = (code.match(/[{(]/g) || []).length, shut = (code.match(/[})]/g) || []).length;
    assert.equal(open, shut, `${look}: brackets`); assert.ok(!/undefined|\[object/.test(code), look);
  }
});

test('a sheet: every particle keeps its own drawing, or the frames go by', () => {
  const code = take => paintOf(chain([['sheet', { take }]]).nodes).sheet;
  assert.ok(!code('own').includes('motion') && code('own').includes('life.x * n'), 'its own drawing is chosen by chance and never moves');
  assert.ok(code('life').includes('motion') && !code('life').includes('+ life.x') && code('loop').includes('+ life.x'), 'round and round each begins from a frame of its own');
  assert.notEqual(paintKey(chain([['sheet', { take: 'own' }]]).nodes), paintKey(chain([['sheet', { take: 'loop' }]]).nodes));
  assert.deepEqual(sheetOf({ columns: 3.2, rows: 2, count: 99 }), { columns: 3, rows: 2, count: 6 });
  assert.deepEqual(['petals 4x4.webp', 'smoke_8x8', 'fx/Дым-4х2.png', 'core.png', 'photo 1920x1080.png', '1x1.png'].map(n => sheetNamed(n)?.count || 0), [16, 64, 8, 0, 0, 0]);
});

test('frames of one movement are told from a set of drawings, and the way between them is found', () => {
  assert.ok(isRun(Array.from({ length: 8 }, (_, i) => spot(12 + i * 5, 30))));
  assert.ok(!isRun([[12, 12], [50, 50], [12, 50], [50, 12], [30, 30], [14, 30]].map(([x, y]) => spot(x, y))));
  const [fx, fy] = wayOf(spot(26, 30), spot(32, 34)), at = 30 * 64 + 26;
  assert.ok(Math.abs(fx[at] - 6) < 1.5 && Math.abs(fy[at] - 4) < 1.5, `${fx[at]} ${fy[at]}`);
});

test('a sheet of the library becomes particles that any reader of the format takes', () => {
  const effect = E.emptyEffect(), sheet = { columns: 4, rows: 4, count: 16 };
  for (const run of [true, false]) {
    const l = newSheet(effect, 'fx/petals 4x4.webp', sheet, { run }), node = l.flow.nodes.find(n => n.type === 'sheet');
    assert.equal(node.params.take, run ? 'life' : 'own'); assert.equal(l.particleCount === 1, run);
    assert.doesNotThrow(() => E.readEffect({ ...effect, schema: 'sample.vfx/1.5', layers: [l] }));
  }
});

test('a drop that lands bears its splash there and then, and is gone itself', () => {
  const fall = chain([['gravity', { g: 8 }], ['floor', { level: -1, bounce: 0, friction: 1 }], ['opacity', { start: 1, end: 0 }, 'after']]);
  fall.nodes.push({ id: 'after', type: 'touch', enabled: true, params: { soft: 0 }, drive: 'one' });
  const effect = read([{ ...quiet, id: 'rain', particleCount: 3, particleLife: 1, emissionDuration: 0.3, flow: fall }, { ...quiet, id: 'splash', particleCount: 3, particleLife: 0.4, flow: chain([['born', { layer: 'rain', when: 'hit' }]]) }]), [rain, splash] = effect.layers, find = id => effect.layers.find(l => l.id === id);
  const seen = t => particleAt(rain, 0, t, find), born = t => particleAt(splash, 0, t, find);
  assert.ok(seen(0.4).alpha === 1 && !born(0.4).alive); assert.ok(seen(0.55).alpha === 0 && born(0.55).alive);
  assert.ok(Math.abs(born(0.55).y + 1) < 0.01, 'on the floor');
  assert.equal(control(compileFlow(fall).nodes, 'after', 0.5, 0.5), 0, 'no touch, no signal');
  // The layer it is born of is gone or goes round: such an effect is not read.
  assert.throws(() => read([{ id: 'a', flow: chain([['born', { layer: 'a' }]]) }]), /по кругу/);
  assert.throws(() => read([{ id: 'a', flow: chain([['born', { layer: 'gone' }]]) }]), /пропал/);
  const left = structuredClone(effect); left.layers.shift(); E.freeBirths(left);
  assert.doesNotThrow(() => E.readEffect({ ...left, schema: 'sample.vfx/1.5' }));
  // On the page the same effect has been drawn before its parent is taken away: what is born of nothing is born by itself.
  assert.ok(!particleAt(splash, 0, 0.1, find).alive);
  effect.layers.shift(); E.freeBirths(effect);
  assert.ok(particleAt(effect.layers[0], 0, 0.1, find).alive);
});

test('an effect is put over another one whole: names of its own, births led to the new layers', () => {
  const rain = { ...quiet, id: 'rain' }, splash = { ...quiet, id: 'splash', flow: chain([['born', { layer: 'rain' }]]) }, one = read([rain]), two = read([rain, splash]), first = K.mixIn(one, two);
  assert.equal(one.layers.length, 3); assert.equal(new Set(one.layers.map(l => l.id)).size, 3); assert.deepEqual(K.groupAt(one, first).layers.map(l => l.id), [one.layers[2].id, one.layers[1].id]);
  const child = one.layers.at(-1); assert.equal(child.flow.nodes[0].params.layer, one.layers.at(-2).id);
  assert.doesNotThrow(() => E.readEffect({ ...one, schema: 'sample.vfx/1.5' }));
});

test('light over the effect is read, kept and told from no light; the format grows only when it is needed', () => {
  const plain = read([{}], { schema: 'sample.vfx/1.4' }), lit = read([{}], { stage: { background: 'dark', light: { power: 0.5, reach: 0.4 } } });
  assert.equal(lightOf(read([{}], { stage: { background: 'dark', light: { power: 1 } } })).reach, FORMAT.light.reach[2], 'what is not said is usual');
  assert.equal(lightOf(plain), null); assert.deepEqual(lightOf(lit), { power: 0.5, reach: 0.4 });
  assert.match(E.schemaOf('sample.vfx', plain), /1\.[0-4]$/); assert.match(E.schemaOf('sample.vfx', lit), /1\.5$/);
  for (const light of [{ power: 99, reach: 0 }, { power: 1, reach: -1 }, 'много']) assert.throws(() => read([{}], { stage: { background: 'dark', light } }));
});

test('a lightning goes from its beginning to its end with branches, and is the same for the same number', () => {
  const how = { jag: 0.5, forks: 3, seed: 7, back: [0, 0, 1] }, one = boltOf([0, 2, 0], [0, -2, 0], how), [trunk] = one;
  assert.deepEqual([...trunk.points.slice(0, 2), ...trunk.points.slice(-3, -1)].map(v => Math.round(v * 1000) / 1000 + 0), [0, 2, 0, -2]);
  assert.equal(one.length, 4); assert.ok(one.slice(1).every(b => b.thick < 1));
  assert.deepEqual(one.map(b => [...b.points]), boltOf([0, 2, 0], [0, -2, 0], how).map(b => [...b.points]));
  assert.notDeepEqual([...boltOf([0, 2, 0], [0, -2, 0], { ...how, seed: 8 })[0].points], [...trunk.points]);
});

test('an effect cut out of a storyboard is a whole one: its frames, living particles, light', () => {
  const story = { count: 8, peak: 3, colours: ['#fff0c0', '#ff9a30', '#c04010', '#301008'], seen: Array.from({ length: 8 }, () => ({ x: 0, y: 0, far: 0.5 })) };
  for (const [live] of LIVE) {
    const made = E.readEffect(effectFrom({ asset: 'boom 4x2.webp', title: 'Взрыв', story, live })), { columns, rows, count } = made.layers[0].flow.nodes[0].params;
    assert.deepEqual({ columns, rows, count }, buildOf(8)); assert.equal(made.layers.length, live === 'none' ? 1 : 2, live); assert.ok(lightOf(made));
  }
  assert.equal(E.readEffect(effectFrom({ asset: 'a.webp', title: 'А', story, live: 'auto' })).layers[1].burstShape, 'spark', 'fire throws sparks');
});

test('a cartoon is one drawing after another: nothing flows, shines or flies of itself, and a wide frame keeps its shape', () => {
  const story = { count: 12, wide: 2, peak: 4, colours: ['#fff0c0', '#ff9a30', '#c04010', '#301008'], seen: Array.from({ length: 12 }, () => ({ x: 0, y: 0, far: 0.5 })) };
  const made = E.readEffect(effectFrom({ asset: 'skid 4x3.webp', title: 'Занос', story, drawn: true, size: 4 })), [one] = made.layers;
  assert.equal(made.layers.length, 1); assert.ok(!lightOf(made)); assert.deepEqual(one.flow.nodes.filter(n => n.type !== 'source' && n.type !== 'output').map(n => n.type), ['sheet', 'opacity']); assert.equal(one.flow.nodes.find(n => n.type === 'sheet').params.smooth, 0);
  assert.equal(one.particleSize, 2, 'the longer side is as long as it was asked for'); assert.equal(one.aspectMode, 'native');
  assert.equal(E.readEffect(effectFrom({ asset: 'skid 4x3.webp', title: 'Занос', story, drawn: true, live: 'dust' })).layers.length, 2, 'living particles come when they are asked for');
});

test('looks have Russian names in groups, signals show their course, cards never lie over each other', () => {
  assert.ok(R.CHOICES.burstShape[1].every(([, words, group]) => /^[А-ЯЁ]/.test(words) && group));
  const flow = chain([['wind', {}], ['curl', {}], ['opacity', {}, 'rise']]); flow.nodes.push({ id: 'rise', type: 'curve', enabled: true, params: { start: 0, mid: 1, end: 0 }, drive: 'life' });
  const line = courseOf(flow, 'rise'); assert.ok(line[0][1] < 0.01 && line[24][1] > 0.99 && line.at(-1)[1] < 0.01);
  const ids = ['source', ...flow.nodes.map(n => n.id), 'sink'], places = [...arrange(flow, new Map(ids.map(id => [id, [190, 160]]))).values()];
  assert.equal(places.length, ids.length);
  places.forEach(([x, y], i) => places.slice(i + 1).forEach(([u, v]) => assert.ok(Math.abs(x - u) >= 190 || Math.abs(y - v) >= 160, 'two cards in one place')));
  const long = chain([['shape', {}], ['throw', {}], ['wind', {}], ['gravity', {}], ['curl', {}], ['brake', {}], ['size', {}], ['ramp', {}], ['opacity', {}, 'rise'], ['glow', {}]]); long.nodes.push({ id: 'rise', type: 'curve', enabled: true, params: { start: 0, mid: 1, end: 0 }, drive: 'life' });
  const all = ['source', ...long.nodes.map(n => n.id), 'sink'], sizes = new Map(all.map(id => [id, [190, 260]])), rows = [...arrange(long, sizes, { room: [950, 720] }).values()], line_ = [...arrange(long, sizes).values()];
  assert.equal(rows.length, all.length); assert.ok(new Set(rows.map(p => p[1])).size > new Set(line_.map(p => p[1])).size, 'a long stream goes on in the next row');
  rows.forEach(([x, y], i) => rows.slice(i + 1).forEach(([u, v]) => assert.ok(Math.abs(x - u) >= 190 || Math.abs(y - v) >= 260, 'two cards in one place')));
  for (const range of [[0, 1, 0.4], { of: ['a', 'b'] }, { layer: true }, '#ffffff']) assert.ok(normalOf(range) !== undefined);
  assert.ok(FORMAT.flow.signals.includes('touch'));
});

test('the picture on a card shows the particles as far as this node, and the frames gather the cards of one part', () => {
  const flow = chain([['shape', {}], ['wind', {}], ['gravity', {}], ['opacity', {}, 'rise']]), [form, wind, pull, pale] = flow.nodes.map(n => n.id); flow.nodes.push({ id: 'rise', type: 'curve', enabled: true, params: { start: 0, mid: 1, end: 0 }, drive: 'life' });
  assert.deepEqual(upTo(flow, wind).nodes.map(n => n.id), [form, wind]); assert.equal(upTo(flow, wind).output, wind); assert.ok(upTo(flow, pale).nodes.some(n => n.id === 'rise'), 'with what leads it');
  const boxes = new Map(['source', form, wind, pull, pale].map((id, i) => [id, [i * 200, 0, 180, 100]]));
  assert.deepEqual(zonesOf(flow, boxes).map(z => z.part), ['birth', 'move', 'look']);
  boxes.set(wind, [0, 900, 180, 100]); assert.equal(zonesOf(flow, boxes).filter(z => z.part === 'move').length, 2, 'a card taken away has a frame of its own');
});

test('every node that can be put into the stream has its picture, and its example is a right effect', () => {
  for (const type of ['shape', 'block', 'lamp', 'flare', ...DEMOED]) { const { effect, seen, view } = demoOf(type); assert.ok(effect.layers.some(l => l.flow.nodes.some(n => n.type === type)), type); assert.ok(seen > 0 && seen <= effect.duration && view[0] > 0, type); }
  assert.deepEqual(Object.keys(NODES).filter(type => !FORMAT.flow.signals.includes(type) && !DEMOED.includes(type)), []);
});
