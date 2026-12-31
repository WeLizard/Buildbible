// What is counted on the mesh of a model that is looked at in «Проверка модели».
import test from 'node:test';
import assert from 'node:assert/strict';
import { meshGraph, seamsFromUV } from '../src/buildbible/extensions/mesh_check/ui/uv/seams.js';
import * as g from '../src/buildbible/extensions/mesh_check/ui/geometry.mjs';

/** Quads as pairs of triangles that stand one after the other, the way exporters write them. */
function quads(points, faces) {
  return { pos: new Float32Array(points.flat()), index: new Uint32Array(faces.flatMap(([a, b, c, d]) => [a, b, c, a, c, d])) };
}
const CORNERS = [0, 1, 2, 3, 4, 5, 6, 7].map(i => [i & 1, i >> 1 & 1, i >> 2 & 1]);
const CUBE = [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [2, 6, 7, 3], [0, 4, 6, 2], [1, 3, 7, 5]];
function sheet(n, step = 1) {
  const points = [], faces = [];
  for (let y = 0; y <= n; y += 1) for (let x = 0; x <= n; x += 1) points.push([x * step, y * step, 0]);
  for (let y = 0; y < n; y += 1) for (let x = 0; x < n; x += 1) { const a = y * (n + 1) + x; faces.push([a, a + 1, a + n + 2, a + n + 1]); }
  return quads(points, faces);
}
const graph = m => meshGraph(m.pos, m.index);
const flip = (m, ...triangles) => { const index = m.index.slice(); for (const t of triangles) [index[t * 3 + 1], index[t * 3 + 2]] = [index[t * 3 + 2], index[t * 3 + 1]]; return { ...m, index }; };

test('the line inside a quad is not a line of the polygons', () => {
  const G = graph(sheet(4)), lines = g.diagonals(G);
  assert.equal(lines.reduce((n, v) => n + v, 0), 16);
  assert.equal(g.facesCount(G, lines), 16);
  for (let e = 0; e < G.ne; e += 1) if (lines[e]) assert.ok(Math.abs(G.len[e] - Math.SQRT2) < 1e-6);
  assert.equal(g.facesCount(graph(quads(CORNERS, CUBE)), g.diagonals(graph(quads(CORNERS, CUBE)))), 6);
});

test('a mesh that is counted as triangles keeps all its lines', () => {
  const G = graph(sheet(4));
  assert.equal(g.diagonals(G, 0).reduce((n, v) => n + v, 0), 0);
  // a fan has no four-sided faces: neighbours in the file, but corners sharper than a quad has
  const fan = { pos: new Float32Array([0, 0, 0, ...Array.from({ length: 37 }, (_, i) => [Math.cos(i / 36 * 6.2831), Math.sin(i / 36 * 6.2831), 0]).flat()]), index: new Uint32Array(Array.from({ length: 36 }, (_, i) => [0, i + 1, i + 2]).flat()) };
  assert.equal(g.diagonals(graph(fan)).reduce((n, v) => n + v, 0), 0);
});

test('faces that look inside are found: one, a whole closed form, the smaller part of an open sheet', () => {
  const cube = quads(CORNERS, CUBE);
  assert.equal(g.inwards(graph(cube)).count, 0);
  const one = g.inwards(graph(flip(cube, 4)));
  assert.deepEqual([one.count, [...one.turned].indexOf(1)], [1, 4]);
  assert.equal(g.inwards(graph(flip(cube, ...Array(12).keys()))).count, 12);
  assert.equal(g.inwards(graph(sheet(3))).count, 0);
  assert.equal(g.inwards(graph(flip(sheet(3), ...Array(18).keys()))).count, 0);   // an open sheet has two good sides
  assert.equal(g.inwards(graph(flip(sheet(3), 0, 5))).count, 2);
});

test('seams that meet have different colours, an open edge has none', () => {
  const G = graph(quads(CORNERS, CUBE)), seam = new Uint8Array(G.ne).fill(0), lines = g.diagonals(G);
  for (let e = 0; e < G.ne; e += 1) seam[e] = lines[e] ? 0 : 1;
  const colours = g.seamColours(G, seam);
  for (let v = 0; v < G.nv; v += 1) {
    const here = [...Array(G.at[v + 1] - G.at[v]).keys()].map(i => G.ve[G.at[v] + i]).filter(e => seam[e]).map(e => colours[e]);
    assert.equal(new Set(here).size, here.length);
  }
  const S = graph(sheet(2)), open = g.seamColours(S, Uint8Array.from(S.hard));
  assert.deepEqual([...new Set(open)].sort(), [-1, -2]);
});

test('a seam lies on the unfolding twice, a line inside an island twice in one place', () => {
  const m = quads([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [1, 0, 0], [2, 0, 0], [2, 1, 0], [1, 1, 0]], [[0, 1, 2, 3], [4, 5, 6, 7]]);
  const uv = new Float32Array([0, 0, .4, 0, .4, .4, 0, .4, .5, .5, .9, .5, .9, .9, .5, .9]), G = graph(m), part = { ...m, uv, G }, seam = seamsFromUV(G, uv, m.index);
  const between = [...Array(G.ne).keys()].find(e => !G.hard[e] && seam[e]), sides = g.laid(part, between);
  assert.equal(sides.length, 2);
  assert.notDeepEqual(sides[0], sides[1]);
  const inner = [...Array(G.ne).keys()].find(e => !G.hard[e] && !seam[e]), same = g.laid(part, inner);
  assert.deepEqual(same[0], same[1]);
  assert.deepEqual(g.laid({ ...part, uv: null }, between), []);
});

test('a place on the model and its place on the unfolding lead to each other', () => {
  const m = quads([[0, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], [[0, 1, 2, 3]]), uv = new Float32Array([.1, .1, .5, .1, .5, .3, .1, .3]), part = { ...m, uv, G: graph(m) };
  const at = g.placeOn(part, 0, [1.5, .25, 0]);
  assert.ok(Math.hypot(at[0] - .4, at[1] - .15) < 1e-6);
  const back = g.faceAt([part], at[0], at[1]);
  assert.equal(back.face, 0);
  assert.ok(Math.hypot(back.at[0] - 1.5, back.at[1] - .25, back.at[2]) < 1e-6);
  assert.equal(g.faceAt([part], .8, .8), null);
  assert.equal(g.placeOn({ ...part, uv: null }, 0, [0, 0, 0]), null);
});

test('faces are told as stretches and read back', () => {
  assert.deepEqual(g.ranges(new Set([7, 3, 4, 5, 9])), [[3, 5], [7, 7], [9, 9]]);
  assert.deepEqual(g.unranged([[3, 5], [9, 9]]), [3, 4, 5, 9]);
});

test('an unfolding is told in numbers, by the texture it belongs to', () => {
  // two squares of one metre: the first lies as it is on the left half, the second is drawn out twice on the right
  const m = quads([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 5], [1, 0, 5], [1, 1, 5], [0, 1, 5]], [[0, 1, 2, 3], [4, 5, 6, 7]]);
  const uv = new Float32Array([0, 0, .5, 0, .5, .5, 0, .5, .5, 0, 1, 0, 1, 1, .5, 1]), G = graph(m), part = { ...m, uv, G, found: seamsFromUV(G, uv, m.index), sheet: new Uint16Array(4) };
  const both = g.unfolding(g.onSheet([part], 0));
  assert.equal(both.islands, 2);
  assert.ok(Math.abs(both.fill - .75) < .01 && both.overlap === 0);
  assert.ok(Math.abs(both.worst - 2) < 1e-4 && both.stretch < 1.001);
  part.sheet = new Uint16Array([0, 0, 1, 1]);
  assert.equal(g.unfolding(g.onSheet([part], 0)).islands, 1);
  assert.ok(Math.abs(g.unfolding(g.onSheet([part], 1)).scale - Math.sqrt(.5)) < 1e-4);
  assert.equal(g.faceAt([part], .75, .5, 0), null);
  assert.ok(g.faceAt([part], .75, .5, 1).face >= 2);
  assert.equal(g.unfolding([]), null);
});

test('an unfolding that goes beyond the texture is shown whole', () => {
  const m = quads([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], [[0, 1, 2, 3]]), G = graph(m), piece = uv => g.onSheet([{ ...m, G, uv: new Float32Array(uv), sheet: new Uint16Array(2) }], 0);
  assert.deepEqual(g.frameOf(piece([0, 0, 1, 0, 1, 1, 0, 1])), { x: 0, y: 0, size: 1, repeats: false });
  assert.deepEqual(g.frameOf(piece([-1, 0, 3, 0, 3, 2, -1, 2])), { x: -1, y: 0, size: 4, repeats: true });
});

test('a quad is taken whole and counted as one face', () => {
  const m = sheet(3), G = graph(m), part = { ...m, G, inner: g.diagonals(G) }, taken = g.whole(part, new Set([0, 7]));
  assert.deepEqual([...taken].sort((a, b) => a - b), [0, 1, 6, 7]);
  assert.equal(g.polygons(part, taken), 2);
  assert.equal(g.polygons({ ...part, inner: new Uint8Array(G.ne) }, taken), 4);
  assert.equal(g.mateOf({ ...part, inner: new Uint8Array(G.ne) }, 0), -1);
});
