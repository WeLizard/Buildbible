// «Эффекты» without a browser: the file of an effect, the formulas of its particles, the stand, the line of time, the words of the page.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

import { Drawing } from '../src/buildbible/extensions/effects/ui/drawing.mjs';
import * as E from '../src/buildbible/extensions/effects/ui/effect.mjs';
import { chance, orbitPoint, particleAt, stainEdge, stainRadius, trailPoint, trailWindow } from '../src/buildbible/extensions/effects/ui/particles.mjs';
import * as K from '../src/buildbible/extensions/effects/ui/kits.mjs';
import * as R from '../src/buildbible/extensions/effects/ui/rules.mjs';
import { flatBody, solid, solidBody } from '../src/buildbible/extensions/effects/ui/shapes.mjs';
import { anchorOf, Stand } from '../src/buildbible/extensions/effects/ui/stand.mjs';
import { chain } from '../src/buildbible/extensions/effects/ui/flow.mjs';
import { FORMAT } from '../src/buildbible/extensions/effects/ui/format.mjs';
import { looped } from '../src/buildbible/extensions/effects/ui/loop.mjs';
import { LOOKS } from '../src/buildbible/extensions/effects/ui/looks.mjs';
import { GROUPS, putStart, STARTS } from '../src/buildbible/extensions/effects/ui/starts.mjs';
import * as THREE from '../src/buildbible/web/vendor/three/three.module.js';

const json = path => JSON.parse(fs.readFileSync(new URL(path, import.meta.url), 'utf8'));
const CASES = json('./effects_cases.json'), RECIPES = json('../catalog/effects.json').recipes, SET = json('../catalog/effects/recipes.json').recipes;
const effect = (...layers) => E.readEffect({ schema: 'sample.vfx/1.4', duration: 1, layers: layers.map((l, i) => ({ id: `l${i}`, asset: '', renderMode: 'burst3d', ...l })) });
const near = (a, b, by = 1e-6) => assert.ok(Math.abs(a - b) <= by, `${a} ≠ ${b}`);

test('a file of any version is read as Python reads it, and the file itself stays as it was', () => {
  for (const { name, source, want } of CASES.good) {
    const before = JSON.stringify(source);
    assert.deepEqual(E.readEffect(source), want, name);
    assert.deepEqual(E.readEffect(want), want, `${name}: once more`);
    assert.equal(JSON.stringify(source), before, name);
  }
  for (const { name, layer, effect, version } of CASES.versions) assert.equal(E.readEffect({ schema: 'sample.vfx/1.5', duration: 1, ...effect, layers: [{ id: 'one', asset: '', end: 1, ...layer }] }).schema, `sample.vfx/1.${version}`, name);
  for (const { name, source, says } of CASES.bad) assert.throws(() => E.readEffect(source), e => e.message.includes(says) || assert.fail(`${name}: ${e.message}`), name);
});

test('every ready recipe is read, and bears each of the four sliders to its ends', () => {
  assert.equal(new Set(RECIPES.map(r => r.id)).size, RECIPES.length);
  for (const [id] of R.QUICK) assert.ok(RECIPES.some(r => r.id === id), `${id}: the quick button leads nowhere`);
  for (const r of SET) assert.ok(E.readEffect(r.effect).duration >= r.at, `${r.id}: its picture is taken after its end`);
  for (const r of RECIPES) {
    const base = E.readEffect(r.effect), snapshot = JSON.stringify(base);
    for (const [key, , least, most] of R.TUNES) for (const v of [least, most]) assert.doesNotThrow(() => E.tuned(base, { ...E.PLAIN, [key]: v, seed: 100000 }), `${r.id}: ${key} ${v}`);
    assert.deepEqual(E.tuned(base, E.PLAIN), base, `${r.id}: sliders in the middle change nothing`);
    assert.equal(JSON.stringify(base), snapshot);
    assert.ok(r.at >= 0 && r.at <= base.duration, r.id);
  }
});

test('the sliders count from the effect as it was, and chance is the same for the same number', () => {
  const base = effect({ particleCount: 20, end: 1, fadeOut: 0.2 }, { renderMode: 'trail3d', trailWidth: 0.4 }), by = { ...E.PLAIN, strength: 1.5, density: 1.5, duration: 0.5, seed: 273 };
  const a = E.tuned(base, by);
  assert.deepEqual(a, E.tuned(base, by));
  assert.deepEqual([a.duration, a.layers[0].particleCount, a.layers[0].strength, a.layers[0].seed], [0.5, 30, 1.5, 274]);
  near(a.layers[0].fadeOut, 0.1); near(a.layers[1].trailWidth, 0.6);
  assert.notDeepEqual(particleAt(a.layers[0], 2, 0.1), particleAt(base.layers[0], 2, 0.1));
  assert.ok(E.hasChance(base) && !E.hasChance(effect({ renderMode: 'symbol3d' })));
});

test('an effect bears only so many particles, whoever asks for more', () => {
  const { instances, layers } = FORMAT.limits, each = instances / 16, full = effect(...Array.from({ length: 16 }, () => ({ particleCount: each }))), more = (n, ...rest) => ({ ...structuredClone(full), layers: [...structuredClone(full.layers).slice(0, n), ...rest] });
  assert.equal(E.particles(full), instances);
  assert.equal(E.fitLayer(structuredClone(full), 'l0'), '', 'what fits is let alone');
  assert.throws(() => E.fitLayer(more(16, { ...full.layers[0], id: 'new' }), 'new'), /1\s000\s000 частиц/, 'there is no room for one more');
  const tight = more(15, { ...full.layers[0], id: 'a', particleCount: each - 100 }, { ...full.layers[0], id: 'b', particleCount: 500 });
  assert.ok(E.fitLayer(tight, 'b'));
  assert.deepEqual([tight.layers.at(-1).particleCount, tight.layers.at(-2).particleCount, E.particles(tight)], [100, each - 100, instances], 'the one who asked gets what is left');
  assert.doesNotThrow(() => E.readEffect(tight));
  const round = more(15, { ...full.layers[0], id: 'o', renderMode: 'orbit3d', asset: 'a.png', orbitCount: 32 }, { ...full.layers[0], id: 'p', particleCount: each - 31 });
  assert.ok(E.fitLayer(round, 'p')); assert.equal(round.layers.at(-1).particleCount, each - 32);
  // What is drawn between particles is counted by the processor: such a layer comes down by itself, whatever has made it too large.
  const tailed = effect({ flow: chain([['tail', {}]]) }); tailed.layers[0].particleCount = 50000; assert.match(E.fitLayer(tailed, 'l0'), /Хвостом/); assert.equal(tailed.layers[0].particleCount, FORMAT.large.particles);
  assert.throws(() => E.fitLayer({ layers: Array.from({ length: layers + 1 }, (_, i) => ({ id: String(i), renderMode: 'trail3d' })) }, '0'), /Слоёв/);
  // The slider «Плотность» of the whole effect stops at the same limit, and no layer is left empty.
  for (const base of [full, more(15, { ...full.layers[0], id: 'one', particleCount: 1 }, ...Array.from({ length: 127 }, (_, i) => ({ ...full.layers[0], id: `t${i}`, renderMode: 'trail3d' })))]) {
    const dense = E.tuned(base, { ...E.PLAIN, density: 2.5 });
    assert.ok(E.particles(dense) <= instances && dense.layers.every(l => E.instances(l) >= 1));
  }
});

test('a slider moves what it is for and leaves the rest as it was', () => {
  const base = effect({ renderMode: 'billboard', asset: 'a.png', scaleStart: 8, scaleEnd: 12, end: 0.5 }), sizes = by => { const [l] = E.tuned(base, { ...E.PLAIN, ...by }).layers; return [l.scaleStart, l.scaleEnd]; };
  assert.deepEqual([sizes({ duration: 2 }), sizes({ strength: 2.5 }), sizes({ strength: 0.25 })], [[8, 12], [8, 12], [4, 6]]);
});

test('a value written by hand never breaks the layer', () => {
  const l = effect({ start: 0.1, end: 0.8 }).layers[0];
  E.writeValue(l, 'start', 99, 1); assert.ok(l.start < l.end);
  E.writeValue(l, 'end', -5, 1); assert.ok(l.start < l.end && l.end <= 1);
  E.writeValue(l, 'opacityEnd', 0, 1); assert.equal(l.opacityEnd, 0);
  E.writeValue(l, 'particleCount', 9999999, 1); assert.equal(l.particleCount, 200000);
  E.writeValue(l, 'seed', 2.6, 1); assert.equal(l.seed, 3);
  E.writeValue(l, 'tiltX', 500, 1); assert.equal(l.tiltX, 90);
  assert.equal(E.writeValue(l, 'xStart', Infinity, 1), false);
  assert.equal(E.writeValue(l, 'nothing', 1, 1), false);
  assert.doesNotThrow(() => E.readLayer(l, 1, 0));
  // Moved along the line of time a layer keeps its length and stays within the effect.
  const m = effect({ start: 0.2, end: 0.5 }).layers[0];
  E.shiftLife(m, 9, 1); assert.deepEqual([m.start, m.end], [0.7, 1]);
  E.shiftLife(m, -9, 1); assert.deepEqual([m.start, m.end], [0, 0.3]);
});

test('layers change places one by one and by dragging', () => {
  const p = effect({}, {}, {}), order = () => E.layersTop(p).map(l => l.id).join(' ');
  assert.equal(order(), 'l2 l1 l0');
  assert.ok(K.moveRow(p, 'l0', 1)); assert.equal(order(), 'l2 l0 l1');
  assert.equal(K.moveRow(p, 'l2', 1), false, 'the nearest has nowhere to go');
  assert.ok(K.placeRow(p, 'l1', 'l2')); assert.equal(order(), 'l1 l2 l0');
  assert.ok(K.placeRow(p, 'l1', 'l0')); assert.equal(order(), 'l2 l0 l1');
  assert.equal(K.placeRow(p, 'l1', 'l1'), false);
  const added = E.newLayer(p, 'fx/puff.png', 1, 2);
  assert.deepEqual([added.name, added.z, added.xEnd, added.end], ['puff', 3, 1, 0.35]);
  for (const [mode] of R.DRAWN_KINDS) assert.doesNotThrow(() => E.newDrawn(p, mode, 'x'), mode);
});

test('steps back and on: the same state is no step, a new one drops what was undone', () => {
  const s = new E.Steps({ x: 0 });
  s.push({ x: 2 }); s.push({ x: 2 });
  assert.deepEqual(s.back(), { x: 0 }); assert.equal(s.canBack, false);
  assert.deepEqual(s.on(), { x: 2 });
  s.back(); s.push({ x: 5 });
  assert.equal(s.canOn, false);
  assert.deepEqual([s.back(), s.back()], [{ x: 0 }, { x: 0 }]);
  const held = s.now; held.x = 9; assert.deepEqual(s.now, { x: 0 }, 'what is given out is a copy');
});

test('a particle is where its number and the second put it, whatever was shown before', () => {
  const l = effect({ duration: 2, end: 1 }).layers[0], a = particleAt(l, 2, 0.2);
  particleAt(l, 2, 0.5);
  assert.deepEqual(particleAt(l, 2, 0.2), a);
  assert.notDeepEqual(particleAt({ ...l, seed: 99 }, 2, 0.2), a);
  for (let i = 0; i < 200; i += 1) { const c = chance(i * 7, i, i % 9); assert.ok(c >= 0 && c < 1); }
  // Counted by the workshop these formulas came from and by the loader of its engine: files made there must look the same here.
  assert.deepEqual([chance(3, 4, 5), chance(0, 0, 0), chance(273, 17, 2)], [0.3506342840846628, 0.16512300074100494, 0.8684394734445959]);
  const there = { alive: true, x: 0.5721784017411782, y: 0.3095959003068287, z: -0.026040580010181325, size: 0.11973153144588332, alpha: 1, spin: 114.83000957407057, spinY: 181.85729334913194, age: 0.25, life: 0.8573839578777552 };
  const here = particleAt({ ...effect({ start: 0.1, particleCount: 9, emissionDuration: 0.4, emitterRadius: 0.3, particleSpread: 40, tiltX: 20, tiltY: -35, rotationStart: 15, drag: 1.5, seed: 77, xStart: 0.2, xEnd: 1 }).layers[0], end: 2 }, 4, 0.55);
  for (const key of ['random', 'vx', 'vy', 'vz']) assert.ok(Number.isFinite(here[key]), key);   // what the nodes lead a particle by
  for (const [key, value] of Object.entries(there)) near(Number(here[key]), Number(value), 1e-9);
});

test('particles are born in turn, fall and are held back by the air', () => {
  const l = { ...effect({}).layers[0], emissionDuration: 1, particleCount: 2, end: 2 };
  assert.equal(particleAt(l, 1, 0.9).alive, false); assert.equal(particleAt(l, 1, 1).alive, true); assert.equal(particleAt(l, 0, 2).alive, false);
  const up = { ...effect({}).layers[0], particleSpread: 0, gravity: 0, drag: 0 }, y = more => particleAt({ ...up, ...more }, 0, 0.3).y;
  assert.ok(y({ gravity: 10 }) < y({}) && y({ drag: 5 }) < y({}));
});

test('a trail keeps a window of its way, a stain closes and grows, a circle keeps its radius', () => {
  const l = { ...effect({ renderMode: 'trail3d', xEnd: 2 }).layers[0] }, [from, to] = trailWindow(l, 0.7);
  assert.notDeepEqual(trailPoint(l, 0.1), trailPoint(l, 0.6));
  near(to - from, l.trailLength, 1e-9);
  const stain = effect({ renderMode: 'surface3d' }).layers[0], a = stainEdge(stain, 0), b = stainEdge(stain, 48);
  near(Math.hypot(a.x - b.x, a.y - b.y), 0, 1e-9);
  near(stainRadius(stain, stain.start), 0); near(stainRadius(stain, 1), stain.surfaceRadius);
  const round = Array.from({ length: 4 }, (_, i) => orbitPoint(i, 4, 2, 0, 90, 0));
  for (const p of round) near(Math.hypot(p.x, p.y, p.z), 2, 1e-9);
  assert.ok(round[1].z > 1.99 && round[3].z < -1.99, 'it goes round, before the head and behind it');
});

test('showcase graphs render solid particles and 3D trails at the advertised time', async () => {
  const picks = RECIPES.filter(r => r.action === 'showcase');
  assert.equal(picks.length, 6);
  for (const recipe of picks) {
    const doc = E.readEffect(recipe.effect);
    assert.equal(doc.cues.length, doc.layers.length - 1);
    const faster = E.tuned(doc, { ...E.PLAIN, duration: 0.5 });
    faster.cues.forEach((cue, i) => near(cue.delay, doc.cues[i].delay / 2));
    faster.layers.forEach((layer, i) => near(layer.start, doc.layers[i].start / 2));
    assert.ok(doc.layers.every(l => !l.asset && ['mesh3d', 'trail3d'].includes(l.renderMode)));
    const drawing = new Drawing(THREE, () => { throw Error('unexpected texture'); });
    await drawing.take(doc);
    drawing.draw(recipe.at, new THREE.PerspectiveCamera());
    const depths = new Set();
    drawing.root.traverseVisible(o => {
      if (!o.geometry) return;
      assert.ok(o.isMesh);
      const positions = o.geometry.getAttribute('position');
      assert.ok(positions.array.every(Number.isFinite));
      const bodies = o.geometry.isInstancedBufferGeometry && o.geometry.getAttribute('iPlace');   // particles are drawn all at once: each has its place
      for (let i = 0; bodies && i < o.geometry.instanceCount; i += 1) { assert.ok([bodies.getX(i), bodies.getY(i), bodies.getZ(i)].every(Number.isFinite)); depths.add(bodies.getZ(i)); }
      if (positions.count > 500) {
        const z = Array.from({ length: positions.count }, (_, i) => positions.getZ(i));
        assert.ok(Math.max(...z) - Math.min(...z) > 0.1);
      }
    });
    assert.ok(depths.size > 3, recipe.id);
    drawing.dispose();
  }
});

test('legacy arcs keep their curve and a mesh emitter tracks the new stroke in depth', () => {
  const l = effect({ renderMode: 'trail3d', xEnd: 2, trailLength: 0.5 }).layers[0];
  assert.equal(l.trailPath, 'arc');
  assert.deepEqual(trailPoint(l, 0.25), { x: 1, y: 1, z: 0 });
  assert.throws(() => effect({ trailPath: 'bogus' }));
  for (const trailPath of ['sweep', 'spiral', 'lightning']) {
    const path = { ...l, trailPath };
    const emitter = { ...path, renderMode: 'mesh3d', emissionDuration: 0.5, emitterRadius: 0, particleCount: 5 };
    const p = particleAt(emitter, 1, 0.125);
    assert.deepEqual({ x: p.x, y: p.y, z: p.z }, trailPoint(path, 0.125));
    assert.ok(Math.abs(p.z) > 0.01);
    near(trailPoint(path, 1).z, 0);
  }
});

test('every drawn shape is a whole body', () => {
  for (const name of [...FORMAT.choices.burstShape.filter(one => !LOOKS.includes(one)), ...FORMAT.choices.symbolShape]) {   // a look is painted by its program on a square
    const g = flatBody(THREE, name), count = g.getAttribute('position').count;
    assert.ok([...g.getAttribute('position').array].every(Number.isFinite), name);
    assert.ok([...g.index.array].every(i => i < count) && g.index.count % 3 === 0, name);
  }
  for (const name of FORMAT.choices.meshShape) {
    const g = solidBody(THREE, name);
    assert.ok(g.getAttribute('position').count > 6, name);
    const s = solid(name);
    if (!s) continue;   // a chip and a drop are bodies of the library of the page
    const edges = new Map(), faces = s.faces, at = i => new THREE.Vector3(...s.points.slice(i * 3, i * 3 + 3));
    let inside = 0;
    for (let i = 0; i < faces.length; i += 3) {
      const [a, b, c] = faces.slice(i, i + 3);
      for (const [x, y] of [[a, b], [b, c], [c, a]]) { const key = x < y ? `${x}:${y}` : `${y}:${x}`; edges.set(key, (edges.get(key) || 0) + (x < y ? 1 : -1)); }
      inside += at(a).dot(at(b).cross(at(c))) / 6;
    }
    assert.ok([...edges.values()].every(v => v === 0), `${name}: no holes`);
    assert.ok(inside > 0, `${name}: looks outwards`);
  }
});

test('the stand: a corner meets at the effect, signs stand over the head, stains lie on the floor', () => {
  const scene = new THREE.Scene(), stand = new Stand(THREE, scene), [star, stain] = effect({ renderMode: 'symbol3d' }, { renderMode: 'surface3d' }).layers, all = { layers: [star, stain] }, before = JSON.stringify(all);
  assert.ok(stand.bounds().isEmpty());
  stand.set({ kind: 'corner' });
  assert.deepEqual(stand.spot.position.toArray(), [0, 0, 0]);
  const box = o => new THREE.Box3().setFromObject(o);
  near(box(stand.floor).max.y, 0); near(box(stand.side).max.x, 0); near(box(stand.wall).max.z, 0);
  stand.take(all); stand.set({ kind: 'character' });
  const first = stand.spot.position.y;
  assert.ok(first > 2.35 && stand.frameOf(stain).position.y === 0);
  stand.set({ size: 2 }); assert.ok(stand.spot.position.y > first * 1.9 && stand.frameOf(stain).position.y === 0);
  stand.set({ size: 1, snap: false }); assert.equal(stand.frameOf(stain), stand.spot);
  stand.place(stain.id, 'surface'); assert.equal(stand.frameOf(stain), stand.surface, 'his word goes before the rule');
  stand.set({ kind: 'wall', snap: true });
  assert.ok(new THREE.Vector3(0, 1, 0).applyQuaternion(stand.spot.quaternion).distanceTo(new THREE.Vector3(0, 0, 1)) < 1e-6, 'up is out of the wall');
  stand.set({ kind: 'none' }); assert.deepEqual([...stand.spot.position.toArray(), stand.spot.quaternion.w], [0, 0, 0, 1]);
  assert.equal(JSON.stringify(all), before, 'the stand is only for the eye');
  assert.deepEqual([anchorOf(all), anchorOf({ layers: [{ renderMode: 'symbol3d', symbolShape: 'bite' }] }), anchorOf({ layers: [stain] })], ['head', 'mouth', 'body']);
});

test('a model on the stand is as tall as the dummy, on the floor, its face to the viewer', () => {
  const stand = new Stand(THREE, new THREE.Scene()), model = new THREE.Mesh(new THREE.BoxGeometry(2, 4, 1));
  model.position.set(9, 12, -4); stand.set({ kind: 'character' });
  stand.put(model, { front: new THREE.Vector3(1, 0, 0), head: new THREE.Vector3(9, 13.5, -4) });
  const b = stand.bounds();
  near(b.min.y, 0); near(b.max.y, 2.35); near(b.max.x - b.min.x, 2.35 / 4, 1e-5);
  assert.throws(() => stand.put(new THREE.Group()), /нет высоты/);
  assert.equal(stand.model, model, 'what cannot stand there leaves the former in its place');
  assert.equal(stand.put(null), model); assert.ok(stand.dummy[0].visible);
});

test('a layer told to be drawn another way waits for its new body', async () => {
  const drawing = new Drawing(THREE, () => ''), camera = new THREE.PerspectiveCamera(), doc = effect({ renderMode: 'billboard', asset: 'signs/spark.png', start: 0, end: 1 });
  const seen = () => { let n = 0; drawing.root.traverseVisible(o => { n += Boolean(o.geometry); }); return n; };
  await drawing.take(doc);
  drawing.draw(0.3, camera);
  for (const mode of ['symbol3d', 'trail3d', 'mesh3d', 'symbol3d']) {
    doc.layers[0].renderMode = mode;   // the hand is quicker than the page: a picture is painted before `take`
    assert.doesNotThrow(() => drawing.draw(0.3, camera), mode);
    await drawing.take(doc);
    drawing.draw(0.3, camera);
    assert.ok(seen() > 0, mode);
  }
  drawing.dispose();
});

test('the marks of a layer on the line of time', () => {
  const l = effect({ start: 0.1, end: 0.6, fadeIn: 0.1, fadeOut: 0.2 }).layers[0], at = () => Object.values(R.marksOf(l)).map(v => Number(v.toFixed(3)));
  assert.deepEqual(at(), [0.1, 0.2, 0.4, 0.6]);
  R.putMark(l, 'end', 0.9, 1); assert.deepEqual(at(), [0.1, 0.2, 0.4, 0.9], 'the end alone goes');
  R.putMark(l, 'start', 0.3, 1); assert.deepEqual(at(), [0.3, 0.3, 0.4, 0.9]);
  R.putMark(l, 'in', 5, 1); R.putMark(l, 'out', -5, 1); assert.deepEqual(at(), [0.3, 0.9, 0.3, 0.9]);
  R.putMark(l, 'start', 7, 1); assert.ok(l.start < l.end); assert.doesNotThrow(() => E.readLayer(l, 1, 0));
});

test('the ruler is not crowded; beats that overlap stand in lines of their own', () => {
  for (const [duration, width] of [[0.3, 400], [1, 300], [3, 600], [30, 250]]) {
    const step = R.rulerStep(duration, width), marks = R.ruler(duration, step);
    assert.ok(marks.length * 58 <= width + 58 && marks[0] === 0 && marks.at(-1) <= duration + 1e-9, `${duration} in ${width}`);
  }
  const beat = (phase, start, end, visible = true) => ({ phase, start, end, visible });
  assert.deepEqual(R.beatsOf([beat('contact', 0.2, 0.4), beat('contact', 0.1, 0.3), beat('residue', 0.3, 1), beat('anticipation', 0, 0.1), beat('', 0, 1), beat('consequence', 0.5, 0.6, false)]).map(b => [b.id, b.from, b.to, b.line]),
    [['anticipation', 0, 0.1, 0], ['contact', 0.1, 0.4, 0], ['residue', 0.3, 1, 1]]);
});

test('every kind of layer has its fields, each with a name and a range', () => {
  for (const mode of FORMAT.choices.renderMode) for (const asset of ['', 'a.png']) {
    if (!asset && !FORMAT.drawn.includes(mode)) continue;
    const l = effect({ renderMode: mode, asset }).layers[0], fields = R.partsOf(l).flatMap(([, keys]) => keys).flat();
    assert.equal(new Set(fields).size, fields.length, `${mode}: a field stands twice`);
    for (const key of fields) {
      if (key === 'tint' || key === 'flips') continue;
      if (Object.hasOwn(R.CHOICES, key)) { assert.deepEqual(R.CHOICES[key][1].map(c => c[0]).sort(), [...FORMAT.choices[key]].sort(), key); assert.ok(R.CHOICES[key][1].every(c => c[1])); continue; }
      const { from, to, step } = R.rangeOf(key, l, 1);
      assert.ok(R.titleOf(key) && from < to && step > 0, key);
    }
    assert.ok(R.underName(l));
  }
  assert.deepEqual([R.shown('opacityStart', 0.425), R.meant('opacityStart', 42.5)], [42.5, 0.425]);
  assert.deepEqual(R.KINDS.map(k => k[0]), FORMAT.choices.renderMode);
});

test('recipes and pictures are found; a picture belongs to its folder', () => {
  const list = [{ id: 'A', title: 'Стук', about: 'о дверь', action: 'knock', materials: ['oak'] }, { id: 'B', title: 'Пар', about: '', action: 'emit', materials: [] }];
  assert.deepEqual(R.recipesBy(list, { action: 'knock', material: 'oak' }).map(r => r.id), ['A']);
  assert.deepEqual(R.recipesBy(list, { q: ' ДВЕРЬ ' }).map(r => r.id), ['A']);
  assert.deepEqual(R.inUse({ knock: 'Стук', gone: 'Нет', emit: 'Пар' }, list, r => [r.action]), [['knock', 'Стук'], ['emit', 'Пар']]);
  const pics = [{ name: 'puff', path: 'a/puff.png', modes: ['burst3d'] }, { name: 'old', path: 'bb/old.png', modes: ['burst3d'], gone: true }];
  assert.deepEqual(R.picturesBy(pics, { mode: 'burst3d' }).map(p => p.name), ['puff']);
  assert.equal(R.pictureKey('fx', 'bb/x.png'), R.pictureKey('other', 'bb/x.png')); assert.notEqual(R.pictureKey('fx', 'x.png'), R.pictureKey('other', 'x.png'));
  const mine = [{ asset: 'x.png' }];
  assert.ok(R.near({ home: 'fx' }, 'fx', mine) && !R.near({ home: 'other' }, 'fx', mine) && R.near({ home: 'other' }, 'fx', [{ asset: 'bb/x.png' }]) && R.near({ home: '' }, 'fx', mine));
});

test('the words beside the title and the name for the engine', () => {
  assert.equal(R.standing({ id: 'a', version: 2 }, false), 'версия 2'); assert.equal(R.standing({ id: 'a', version: 2 }, true), 'версия 2, есть правки');
  assert.equal(R.standing({ file: 'a.vfx.json' }, false), 'файл проекта'); assert.equal(R.standing({ file: 'a.vfx.json' }, true), 'не сохранён'); assert.equal(R.standing({ recipe: 'A' }, false), 'не сохранён');
  const doc = { title: 'Стук', first: 'Стук', name: 'Knock' };
  assert.equal(R.engineName(doc), 'Knock'); assert.equal(R.engineName({ ...doc, title: 'Мой стук' }), '', 'his own effect does not take the name of the recipe');
  assert.equal(R.engineName({ ...doc, title: 'Мой стук', named: true }), 'Knock');
  for (const name of ['Пыль', 'dust/hit', '../x', '', undefined]) assert.equal(R.engineName({ title: 'Пыль', first: 'Пыль', name }) || '', '', 'a name no engine takes was chosen by nobody');
  // The same path in another folder is another picture; without pictures the folder means nothing.
  const work = (home, asset) => R.stateOf({ title: 'a', name: '', home, effect: { duration: 1, unity: {}, layers: [{ asset }] } });
  assert.notEqual(work('fx', 'x.png'), work('other', 'x.png')); assert.equal(work('fx', 'bb/x.png'), work('other', 'bb/x.png')); assert.equal(work('fx', ''), work('', ''));
  assert.ok(R.NAME.test('A-1.b_c') && !R.NAME.test('Стук') && !R.NAME.test('../x'));
});

test('an effect that goes round is at its end what it is at its beginning', () => {
  const plain = { schema: 'sample.vfx/1.4', duration: 2, layers: [{ id: 'a', asset: '', renderMode: 'burst3d', end: 2, particleCount: 40, emissionDuration: 1.4, particleLife: 0.6, particleSpeed: 1 }, { id: 'b', asset: '', renderMode: 'burst3d', start: 0.5, end: 1.2 }] };
  assert.equal(E.readEffect(plain).loop, undefined); assert.equal(looped(E.readEffect(plain)).length, 2);
  const layers = looped(E.readEffect({ ...plain, loop: true })), seen = t => layers.flatMap(l => (t < l.start || t > l.end ? [] : Array.from({ length: l.particleCount }, (_, i) => particleAt(l, i, t)).filter(p => p.alive && p.age > 0.01).map(p => [p.x, p.y, p.z, p.size].map(v => v.toFixed(3)).join()))).sort();
  assert.ok(seen(0).length > 8); assert.deepEqual(seen(0), seen(2 - 1e-7));
  assert.deepEqual(layers.map(l => l.of || l.id), ['a', 'a', 'b']);   // what is over before the end leaves nothing for the next round
});

test('every start is a file that is read, stands where the line of time is and does not cut what is there', () => {
  for (const start of STARTS) {
    const made = E.emptyEffect('x'), top = putStart(made, start.id), read = E.readEffect(made);
    assert.ok(GROUPS.some(([id]) => id === start.group) && start.seen < read.duration, start.id);
    assert.deepEqual([read.duration, read.layers.length, K.rowsOf(read)[0].id, Boolean(read.loop)], [start.long, start.layers.length, top, Boolean(start.steady)], start.id);
    putStart(made, 'lightning', 0.5);
    const after = E.readEffect(made);
    assert.ok(after.layers.slice(start.layers.length).every(l => l.start >= 0.5) && after.duration >= start.long, start.id);
    assert.deepEqual(after.layers.slice(0, start.layers.length), read.layers, start.id);
  }
});

test('a group is one thing: it goes, grows and is copied as a whole, and comes back to what it was', () => {
  const made = E.emptyEffect('x'), id = putStart(made, 'whirl'), many = made.layers.length, room = () => K.roomTaken(made, K.groupAt(made, id).layers), was = room(), wide = r => r.right - r.left;
  K.growKit(made, structuredClone(made), id, 8); near(wide(room()) / wide(was), 8, 0.05); assert.ok(E.readEffect(made).layers.some(l => l.swell), 'past the limits of the numbers the cloud swells as a whole');
  K.growKit(made, structuredClone(made), id, 1 / 8); near(wide(room()), wide(was), 0.02);
  K.shiftKit(made, structuredClone(made), id, 2, 1); near(room().left, was.left + 2, 0.02); near(room().low, was.low + 1, 0.02);
  const twin = K.copyRow(made, id); assert.deepEqual(K.rowsOf(E.readEffect(made)).map(r => [r.id, r.title, r.layers.length]), [[twin, 'Вихрь 2', many], [id, 'Вихрь', many]]);
  K.splitKit(made, twin); assert.equal(K.rowsOf(made).length, many + 1); assert.deepEqual(Object.keys(made.kits), [id]);
});
