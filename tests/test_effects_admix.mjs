// What is mixed into an effect («Примеси») changes the effect itself, is counted from its size, and can be taken out without a trace.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { admix, boxOf, MATTERS, mixtureOf, ownLayers } from '../src/buildbible/extensions/effects/ui/admix.mjs';
import { mixIn } from '../src/buildbible/extensions/effects/ui/kits.mjs';
import { particles, readEffect, schemaOf } from '../src/buildbible/extensions/effects/ui/effect.mjs';
import { chain, compileFlow, dyed, flared, validateFlow } from '../src/buildbible/extensions/effects/ui/flow.mjs';
import { FORMAT } from '../src/buildbible/extensions/effects/ui/format.mjs';
import { paintOf } from '../src/buildbible/extensions/effects/ui/looks.mjs';
import { NODES } from '../src/buildbible/extensions/effects/ui/node-kit.mjs';

const quiet = { renderMode: 'burst3d', burstShape: 'smoke', start: 0, end: 2, particleSpeed: 0, gravity: 0, drag: 0, emitterRadius: 0 };
const whirl = (more = {}) => readEffect({ schema: 'buildbible.vfx/1.5', duration: 2, stage: { background: 'dark' }, layers: [
  { ...quiet, id: 'wall', name: 'Стенка', renderMode: 'mesh3d', meshShape: 'funnel', blend: 'normal', particleCount: 1, particleLife: 2.4, particleSize: 2, sizeEnd: 2, flow: chain([['stream', { kind: 'bands' }, ['curve', { start: 0, mid: 1, end: 0 }]]]) },
  { ...quiet, id: 'dust', name: 'Пыль', particleCount: 20, particleLife: 1, emissionDuration: 1, particleSize: 0.4, flow: chain([['shape', { form: 'ring', size: 0.5 }]]), tiltX: 90 },
  { ...quiet, id: 'bare', name: 'Без нод', particleCount: 5, particleLife: 1 },
  { id: 'picture', name: 'Картинка', renderMode: 'billboard', asset: 'a.png', tint: '#ffffff', start: 0, end: 2 }], ...more });
const plain = effect => JSON.parse(JSON.stringify(effect));

test('every matter of the format has its words, its dye and bodies that the format bears', () => {
  assert.deepEqual(Object.keys(MATTERS).sort(), [...FORMAT.matters].sort());
  for (const id of FORMAT.matters) {
    const effect = admix(whirl(), id, 1);
    assert.doesNotThrow(() => readEffect({ ...effect, schema: schemaOf('', effect) }), id);
    assert.ok(MATTERS[id].title && MATTERS[id].about, id);
    assert.ok(effect.layers.length > 6, `${id}: it brings bodies of its own`);
    assert.ok(effect.layers.every(l => l.end <= effect.duration && !/undefined|NaN/.test(JSON.stringify(l))), id);
  }
});

test('the effect itself changes: its particles are dyed, its pictures get another tint', () => {
  const effect = admix(whirl(), 'scourge', 0.5), by = id => effect.layers.find(l => l.id === id);
  for (const id of ['wall', 'dust', 'bare']) {
    const last = compileFlow(by(id).flow).path.at(-1);
    assert.equal(last.type, 'tinge', id); assert.equal(last.params.power, Number((MATTERS.scourge.dye.power * 0.5).toFixed(3)));
  }
  assert.notEqual(by('picture').tint, '#ffffff');
  assert.ok(effect.stage.light.power > 0, 'what shines needs the light of the camera');
});

test('lightning lights the body from inside and strikes out of its axis', () => {
  const effect = admix(whirl(), 'storm', 1), strike = effect.layers.find(l => /удары наружу/.test(l.name));
  assert.equal(compileFlow(effect.layers.find(l => l.id === 'wall').flow).path.at(-1).type, 'flare');
  assert.equal(compileFlow(strike.flow).bolt.params.to, 'axis');
  const over = effect.layers.find(l => /по стенкам/.test(l.name)), stream = compileFlow(over.flow).path.find(n => n.type === 'stream');
  assert.equal(over.meshShape, 'funnel', 'it runs along the very form of the effect');
  assert.equal(over.flow.nodes.find(n => n.id === stream.drive).type, 'curve', 'and comes and goes as the body does');
});

test('taken out, a matter leaves the effect as it was; the others stay', () => {
  const was = plain(whirl()), effect = admix(admix(whirl(), 'storm', 0.8), 'ice', 0.6);
  assert.deepEqual(mixtureOf(effect), { storm: 0.8, ice: 0.6 });
  admix(effect, 'storm', 0);
  assert.deepEqual(mixtureOf(effect), { ice: 0.6 });
  assert.ok(!JSON.stringify(effect).includes('mix-storm'));
  admix(effect, 'ice', 0);
  assert.deepEqual(plain(effect), was);
});

test('the order of switching on does not matter for the colours, and the strength is told anew, not added', () => {
  const nodes = effect => ownLayers(effect).map(l => [l.tint, l.flow?.nodes]);
  const one = admix(admix(whirl(), 'storm', 1), 'scourge', 1), two = admix(admix(whirl(), 'scourge', 1), 'storm', 1);
  assert.deepEqual(nodes(one), nodes(two));
  assert.deepEqual(plain(admix(admix(whirl(), 'fire', 1), 'fire', 0.5)).layers, plain(admix(whirl(), 'fire', 0.5)).layers);
});

test('a colour the person has given meanwhile is kept when the matter goes', () => {
  const effect = admix(whirl(), 'fire', 1);
  effect.layers.find(l => l.id === 'picture').tint = '#123456';
  admix(effect, 'fire', 0);
  assert.equal(effect.layers.find(l => l.id === 'picture').tint, '#123456');
});

test('bodies of a matter are as large as the effect asks', () => {
  const grown = whirl(); for (const l of grown.layers) { l.particleSize = Math.min(3, l.particleSize * 1.5); l.sizeEnd = Math.min(3, l.sizeEnd * 1.5); }
  const [small, large] = [boxOf(whirl()), boxOf(grown)];
  assert.ok(large.h > small.h * 1.3 && large.r > small.r * 1.3);
  const far = effect => compileFlow(admix(effect, 'storm', 1).layers.find(l => /удары наружу/.test(l.name)).flow).shapes.at(-1).params.size;
  assert.ok(far(grown) > far(whirl()));
  const crowd = readEffect({ schema: 'buildbible.vfx/1.5', duration: 1, layers: Array.from({ length: 4 }, (_, i) => ({ ...quiet, id: `l${i}`, end: 1, particleCount: 1990 })) });
  assert.ok(particles(admix(crowd, 'storm', 1)) <= FORMAT.limits.instances, 'a full effect takes what is left');
  assert.doesNotThrow(() => boxOf({ duration: 1, layers: [] }));
});

test('an effect with matters laid over another one is a part of it for good', () => {
  const to = whirl(); mixIn(to, admix(whirl(), 'storm', 1));
  assert.equal(to.layers.some(l => l.flow && JSON.stringify(l.flow).includes('"mix-')), false);
  const many = to.layers.length;
  admix(to, 'storm', 1); admix(to, 'storm', 0);
  assert.equal(to.layers.length, many);
});

test('what a file says of matters is checked as the rest is', () => {
  const effect = admix(whirl(), 'ice', 0.7);
  assert.deepEqual(readEffect(plain(effect)).mixture, effect.mixture);
  for (const wrong of [{ matters: { lava: 1 } }, { matters: { ice: 2 } }, { matters: { ice: 0 } }, { matters: [] }, 'ice', { matters: { ice: 1 }, tints: { picture: ['red', '#ffffff'] } }]) assert.throws(() => readEffect({ ...plain(effect), mixture: wrong }), /Примеси/, JSON.stringify(wrong));
});

test('a signal may be written inside the node it leads', () => {
  const flow = validateFlow(chain([['opacity', {}, ['flicker', { speed: 9 }, ['window', {}]]], ['glow', {}]]), 'burst3d');
  assert.deepEqual(flow.nodes.map(n => n.type), ['window', 'flicker', 'opacity', 'glow']);
  assert.equal(flow.nodes[2].drive, flow.nodes[1].id); assert.equal(flow.nodes[1].drive, flow.nodes[0].id); assert.equal(flow.output, flow.nodes[3].id);
});

test('the dye goes by brightness, the flash carries its number and its strength', () => {
  const four = [[0, 0, 0], [0.1, 0, 0.2], [0.5, 0, 0.9], [1, 0.8, 1]], by = { power: 1, lift: 0, shine: 0 };
  assert.deepEqual(dyed([0, 0, 0], by, four), [0, 0, 0]);
  assert.ok(dyed([1, 1, 1], by, four)[1] > 0.75 && dyed([0.2, 0.2, 0.2], by, four)[1] < 0.2);
  assert.deepEqual(dyed([0.3, 0.4, 0.5], { ...by, power: 0 }, four), [0.3, 0.4, 0.5]);
  const beats = Array.from({ length: 400 }, (_, i) => flared(i / 20, 0.3, 1));
  assert.ok(beats.every(v => v >= 0 && v < 64 && v % 1 < 0.995) && beats.some(v => v % 1 > 0.9) && beats.some(v => v % 1 === 0));
  const all = paintOf(chain([['stream', {}], ['tinge', {}], ['flare', {}]]).nodes), haze = paintOf(chain([['stream', {}], ['tinge', {}]]).nodes, 'tinge');
  assert.ok(all.after.includes('p1_shine') && all.after.includes('p2_rate') === false);
  assert.ok(Object.keys(haze.values).every(name => name.startsWith('p1_')), 'the haze takes the dye alone');
});

test('the page tells every node, form and choice in words', () => {
  const rules = readFileSync(new URL('../src/buildbible/extensions/effects/ui/rules.mjs', import.meta.url), 'utf8');
  for (const name of FORMAT.choices.meshShape) assert.ok(rules.includes(`['${name}', '`), name);
  for (const type of Object.keys(FORMAT.flow.params)) assert.ok(NODES[type], type);
});
