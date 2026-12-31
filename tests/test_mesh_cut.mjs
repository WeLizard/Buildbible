// Cutting a model by the seams drawn on it (V-182), without a screen.   node --test tests/test_mesh_cut.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { asInFile, edgesAs, tasksOf, tiled } from '../src/buildbible/extensions/mesh_check/ui/cutting.mjs';
import { diagonals } from '../src/buildbible/extensions/mesh_check/ui/geometry.mjs';
import { Drawn } from '../src/buildbible/extensions/mesh_check/ui/pencil.mjs';
import { errandOf } from '../src/buildbible/extensions/mesh_check/ui/rules.mjs';
import { openGlb, imageBytes, pictures, writeGlb } from '../src/buildbible/extensions/mesh_check/ui/uv/glb-uv.js';
import { meshGraph, seamCost } from '../src/buildbible/extensions/mesh_check/ui/uv/seams.js';

const KINDS = { 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array }, WIDE = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };

/** A file with one square for each ``{material, bones, uv}``; ``materials`` — pictures of each material as numbers. */
function file(meshes, materials, pictureCount) {
  const accessors = [], bufferViews = [], chunks = [];
  let size = 0;
  const view = data => { const bytes = new Uint8Array(data.buffer, data.byteOffset, data.byteLength); bufferViews.push({ buffer: 0, byteOffset: size, byteLength: bytes.length }); const whole = new Uint8Array((bytes.length + 3) & ~3); whole.set(bytes); chunks.push(whole); size += whole.length; return bufferViews.length - 1; };
  const put = (data, type) => { accessors.push({ bufferView: view(data), componentType: +Object.keys(KINDS).find(k => data instanceof KINDS[k]), type, count: data.length / WIDE[type] }); return accessors.length - 1; };
  const json = {
    asset: { version: '2.0' }, scene: 0, scenes: [{ nodes: meshes.map((_, i) => i) }], nodes: meshes.map((_, i) => ({ mesh: i })),
    meshes: meshes.map(({ material, bones }, i) => ({ name: `кусок ${i + 1}`, primitives: [{ material, indices: put(new Uint16Array([0, 1, 2, 0, 2, 3]), 'SCALAR'), attributes: {
      POSITION: put(new Float32Array([0, 0, i, 1, 0, i, 1, 1, i, 0, 1, i]), 'VEC3'), TEXCOORD_0: put(new Float32Array([0, 0, 1, 0, 1, 1, 0, 1]), 'VEC2'),
      ...(bones ? { JOINTS_0: put(new Uint16Array([0, 1, 0, 0, 1, 2, 0, 0, 2, 3, 0, 0, 3, 0, 0, 0]), 'VEC4'), WEIGHTS_0: put(new Float32Array([1, 0, 0, 0, .5, .5, 0, 0, .25, .75, 0, 0, 1, 0, 0, 0]), 'VEC4') } : {}) } }] })),
    materials: materials.map(p => ({ pbrMetallicRoughness: p === null ? {} : { baseColorTexture: { index: p } } })), textures: Array.from({ length: pictureCount }, (_, i) => ({ source: i })),
  };
  json.images = Array.from({ length: pictureCount }, (_, i) => ({ mimeType: 'image/png', bufferView: view(new Uint8Array(40).fill(i + 1)) }));
  Object.assign(json, { accessors, bufferViews, buffers: [{ byteLength: size }] });
  const head = new TextEncoder().encode(JSON.stringify(json)), words = new Uint8Array((head.length + 3) & ~3).fill(32); words.set(head);
  const out = new Uint8Array(28 + words.length + size), d = new DataView(out.buffer);
  [0x46546C67, 2, out.length, words.length, 0x4E4F534A].forEach((v, i) => d.setUint32(i * 4, v, true)); out.set(words, 20);
  d.setUint32(20 + words.length, size, true); d.setUint32(24 + words.length, 0x004E4942, true);
  let at = 28 + words.length; for (const c of chunks) { out.set(c, at); at += c.length; }
  return openGlb(out.buffer);
}
/** What each corner of the faces has in the file, face after face. */
function corners({ json, bin }, mesh, name) {
  const p = json.meshes[mesh].primitives[0], read = i => { const a = json.accessors[i], v = json.bufferViews[a.bufferView], n = WIDE[a.type], K = KINDS[a.componentType], step = v.byteStride || n * K.BYTES_PER_ELEMENT, at = bin.byteOffset + (v.byteOffset || 0) + (a.byteOffset || 0);
    return Array.from({ length: a.count }, (_, k) => [...new K(bin.buffer.slice(at + k * step, at + k * step + n * K.BYTES_PER_ELEMENT))]); };
  const all = read(p.attributes[name]);
  return read(p.indices).map(([v]) => all[v]);
}
/** A square of the file as the screen has it. */
function square(place, { cut = false, uv = [0, 0, 1, 0, 1, 1, 0, 1] } = {}) {
  const pos = new Float32Array([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0]), index = new Uint32Array([0, 1, 2, 0, 2, 3]), G = meshGraph(pos, index), own = new Uint8Array(G.ne);
  if (cut) own[own.findIndex((_, e) => !G.hard[e])] = 1;
  return { place, pos, index, uv: new Float32Array(uv), G, own, gone: new Uint8Array(G.ne), seam: Uint8Array.from(G.hard, (h, e) => h || own[e]) };
}

test('only what was cut is unfolded anew, with all that share its picture', () => {
  const { json } = file([{ material: 0 }, { material: 1 }, { material: 2 }, { material: 3 }], [0, 0, 1, null], 2);
  const parts = [square([0, 0], { cut: true }), square([1, 0]), square([2, 0]), square([3, 0])], [one, ...more] = tasksOf(json, parts);
  assert.equal(more.length, 0);
  assert.deepEqual(one.parts.map(x => x.part.place[0]), [0, 1], 'the second piece wears the same picture');
  assert.deepEqual([...one.materials].sort(), [0, 1]);
  assert.deepEqual(tasksOf(json, parts.map(p => ({ ...p, own: new Uint8Array(p.G.ne) }))), [], 'nothing was drawn');
});
test('a mesh that stands in the model twice is cut on any of its copies', () => {
  const { json } = file([{ material: 0 }], [0], 1);
  const [{ parts: [{ seam }], ...rest }] = tasksOf(json, [square([0, 0]), square([0, 0], { cut: true })]);
  assert.ok(rest.materials.has(0));
  assert.equal(seam.reduce((n, v) => n + v, 0), 5, 'four sides and the seam of the copy');
});
test('a seam drawn on a mirrored copy is the same seam of the mesh', () => {
  const plain = square([0, 0]), pos = plain.pos.map((v, i) => (i % 3 ? v : -v)), index = asInFile({ mirrored: true }, plain.index), G = meshGraph(pos, index), copy = { ...plain, pos, index, G, mirrored: true }, to = edgesAs(copy, plain);
  for (let e = 0; e < G.ne; e += 1) assert.deepEqual([G.ev[e * 2], G.ev[e * 2 + 1]].sort(), [plain.G.ev[to[e] * 2], plain.G.ev[to[e] * 2 + 1]].sort(), 'the same two corners');
  assert.ok(to.some((v, e) => v !== e), 'the numbers do differ');
});
test('what cannot be cut is named', () => {
  const lines = file([{ material: 0 }], [0], 1); lines.json.meshes[0].primitives[0].mode = 1;
  assert.throws(() => tasksOf(lines.json, [square([0, 0], { cut: true })]), /«кусок 1» записана не треугольниками/);
  const two = file([{ material: 0 }, { material: 0 }], [0], 1);
  assert.throws(() => tasksOf(two.json, [square([0, 0], { cut: true })]), /«кусок 2» делит картинку/);
});
test('faces of a mirrored piece go back to the file as they were', () => {
  const index = Uint32Array.from([0, 1, 2, 3, 4, 5]);
  assert.equal(asInFile({ mirrored: false, turned: new Uint8Array(2) }, index), index, 'faces that look inside are no mirror');
  assert.deepEqual([...asInFile({ mirrored: true }, index)], [0, 2, 1, 3, 5, 4]);
  assert.deepEqual([...index], [0, 1, 2, 3, 4, 5], 'the list on the screen is not touched');
});
test('a picture laid several times over is seen', () => {
  assert.equal(tiled(square([0, 0])), false);
  assert.equal(tiled(square([0, 0], { uv: [0, 0, 3, 0, 3, 3, 0, 3] })), true);
  assert.equal(tiled({ uv: null }), false);
});
test('bones and shape stay with their corners, the other mesh and its picture are as they were', () => {
  const a = file([{ material: 0, bones: true }, { material: 1 }], [0, 1], 2), old = [0, 1, 2, 0, 2, 3];   // every face gets corners of its own
  const uv = Float32Array.from([0, 0, .4, 0, .4, .4, .5, .5, .9, .9, .5, .9]), [picture] = pictures(a, new Set([0])), fresh = new Uint8Array(12).fill(9);
  const b = openGlb(writeGlb(a, new Set([0]), [{ mesh: 0, primitive: 0, from: Uint32Array.from(old), uv, index: Uint32Array.from(old, (_, i) => i) }], new Map([[picture.key, { bytes: fresh, mime: 'image/png' }]])));
  for (const name of ['POSITION', 'JOINTS_0', 'WEIGHTS_0']) assert.deepEqual(corners(b, 0, name), corners(a, 0, name), name);
  assert.deepEqual(corners(b, 0, 'TEXCOORD_0').flat(), [...uv]);
  for (const name of ['POSITION', 'TEXCOORD_0']) assert.deepEqual(corners(b, 1, name), corners(a, 1, name));
  const seen = m => [...imageBytes(b, b.json.textures[b.json.materials[m].pbrMetallicRoughness.baseColorTexture.index].source).bytes];
  assert.deepEqual(seen(0), [...fresh]); assert.deepEqual(seen(1), Array(40).fill(2));
});

/** A cloth of n × n quads; ``found`` — the seams of its file: every line between the columns. */
function cloth(n) {
  const pos = [], index = [];
  for (let j = 0; j <= n; j += 1) for (let i = 0; i <= n; i += 1) pos.push(i, j, 0);
  for (let j = 0; j < n; j += 1) for (let i = 0; i < n; i += 1) { const a = j * (n + 1) + i; index.push(a, a + 1, a + n + 2, a, a + n + 2, a + n + 1); }
  const G = meshGraph(new Float32Array(pos), new Uint32Array(index)), x = v => G.P[v * 3], found = new Uint8Array(G.ne);
  for (let e = 0; e < G.ne; e += 1) if (!G.hard[e] && x(G.ev[e * 2]) === x(G.ev[e * 2 + 1])) found[e] = 1;
  return { G, inner: diagonals(G), hand: seamCost(G), found };
}
const ones = a => a.reduce((n, v) => n + v, 0);

test('all seams of the file are sewn up in one step, and come back in one', () => {
  const p = cloth(6), drawn = new Drawn([p]), before = ones(p.seam);
  assert.equal(drawn.sew(), true);
  assert.equal(ones(p.seam), ones(p.G.hard), 'only the open edge is left');
  assert.equal(drawn.sew(), false, 'nothing more to sew');
  drawn.undo(); assert.equal(ones(p.seam), before);
});
test('seams of the computer stand in the place of all there were', () => {
  const p = cloth(6), drawn = new Drawn([p]), y = v => p.G.P[v * 3 + 1], across = Uint8Array.from(p.found, (_, e) => (!p.G.hard[e] && y(p.G.ev[e * 2]) === 3 && y(p.G.ev[e * 2 + 1]) === 3 ? 1 : 0));
  assert.equal(ones(across), 6);
  drawn.put([across]);
  assert.deepEqual([ones(p.own), ones(p.gone)], [6, ones(p.found)]);
  drawn.undo(); assert.deepEqual([ones(p.own), ones(p.gone)], [0, 0]);
});
test('a shredded model with its seams sewn up is saved as what is left, not as thousands of lines that are gone', () => {
  const p = cloth(24), drawn = new Drawn([p]), columns = p.found;
  p.found = Uint8Array.from(columns, (v, e) => (!p.G.hard[e] && !p.inner[e] ? 1 : 0));   // every quad is an island of its own
  const all = new Drawn([p]), y = v => p.G.P[v * 3 + 1], across = Uint8Array.from(p.found, (_, e) => (!p.G.hard[e] && y(p.G.ev[e * 2]) === 12 && y(p.G.ev[e * 2 + 1]) === 12 ? 1 : 0));
  all.put([across]);
  const kept = JSON.parse(JSON.stringify(all.record())), seam = p.seam.slice();
  assert.equal(kept.bare, true); assert.equal(kept.gone.length, 0); assert.equal(kept.own.length, 1);
  const again = new Drawn([p]); again.load(kept);
  assert.deepEqual([...p.seam], [...seam]);
  assert.ok(drawn);
});

test('the errand tells what to do, where the rest is and how to answer', () => {
  const marks = [{ n: 2, state: 'fix', words: 'Ручка кривая' }, { n: 1, state: 'fix', words: 'Дыра у дна' }, { n: 3, state: 'done', words: 'Закрыто' }], text = errandOf({ path: 'art/barrel/models/barrel.glb', marks, seams: { own: '2 линии, 1,4 м', gone: '' } });
  assert.match(text, /^Доработай модель barrel\.glb \(art\/barrel\/models\/barrel\.glb\)/);
  assert.ok(text.indexOf('1. Дыра у дна') < text.indexOf('2. Ручка кривая') && text.indexOf('1. Дыра у дна') > 0);
  assert.ok(!text.includes('Закрыто') && text.includes('проведены: 2 линии, 1,4 м') && !text.includes('зашиты'));
  assert.match(text, /действие look/); assert.match(text, /действием answer/);
  const bare = errandOf({ path: 'a/b.glb', marks: [], seams: { own: '', gone: '3 линии' } });
  assert.ok(!bare.includes('Пометки прямо') && !bare.includes('answer') && bare.includes('зашиты: 3 линии'));
  const many = errandOf({ path: 'a/b.glb', seams: { own: '', gone: '' }, marks: Array.from({ length: 90 }, (_, i) => ({ n: i + 1, state: 'fix', words: 'очень длинные слова '.repeat(40) })) });
  assert.ok(many.length < 8000 && many.includes('И ещё 50.'), String(many.length));
});
