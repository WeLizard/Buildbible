// The pencil for seams of «Проверка модели» (V-182) without a screen.   node --test tests/test_mesh_pencil.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import { meshGraph, seamCost } from '../src/buildbible/extensions/mesh_check/ui/uv/seams.js';
import { diagonals } from '../src/buildbible/extensions/mesh_check/ui/geometry.mjs';
import { Drawn, edgesOf, pencil, shifted, steady, straight } from '../src/buildbible/extensions/mesh_check/ui/pencil.mjs';

/** A cloth of n × n quads with sides of 1, bent by ``z``. */
function cloth(n, z = () => 0) {
  const pos = [], index = [];
  for (let j = 0; j <= n; j += 1) for (let i = 0; i <= n; i += 1) pos.push(i, j, z(i, j));
  for (let j = 0; j < n; j += 1) for (let i = 0; i < n; i += 1) { const a = j * (n + 1) + i; index.push(a, a + 1, a + n + 2, a, a + n + 2, a + n + 1); }
  return partOf(pos, index);
}
/** A pipe along Y: ``around`` quads in a ring, ``high`` rings, radius 1, a step of 0.5. */
function pipe(around, high) {
  const pos = [], index = [];
  for (let j = 0; j <= high; j += 1) for (let i = 0; i < around; i += 1) { const a = i / around * 2 * Math.PI; pos.push(Math.sin(a), j * .5, Math.cos(a)); }
  for (let j = 0; j < high; j += 1) for (let i = 0; i < around; i += 1) { const a = j * around + i, b = j * around + (i + 1) % around; index.push(a, b, b + around, a, b + around, a + around); }
  return partOf(pos, index);
}
function partOf(pos, index) {
  const G = meshGraph(new Float32Array(pos), new Uint32Array(index)), inner = diagonals(G), hand = seamCost(G);
  for (let e = 0; e < G.ne; e += 1) if (inner[e]) hand[e] *= 3;
  return { G, inner, hand, found: new Uint8Array(G.ne), seam: Uint8Array.from(G.hard) };
}
const P = (part, v) => [...part.G.P.slice(v * 3, v * 3 + 3)].map(x => Math.round(x * 1e4) / 1e4);
/** A stroke over the cloth seen from above, 50 pixels for a side of a quad. */
function over(part, points, n, step = .1, z = () => 0) {
  const out = [];
  for (let k = 0; k + 1 < points.length; k += 1) {
    const [a, b] = [points[k], points[k + 1]], many = Math.max(1, Math.round(Math.hypot(b[0] - a[0], b[1] - a[1]) / step));
    for (let i = k ? 1 : 0; i <= many; i += 1) {
      const x = a[0] + (b[0] - a[0]) * i / many, y = a[1] + (b[1] - a[1]) * i / many, q = Math.min(n - 1, Math.floor(y)) * n + Math.min(n - 1, Math.floor(x));
      out.push({ part, face: q * 2 + (y - Math.floor(y) > x - Math.floor(x) ? 1 : 0), at: [x, y, z(x, y)], x: x * 50, y: y * 50, px: .02 });
    }
  }
  return out;
}
const wobble = (from, to, n = 24, by = .3) => Array.from({ length: n + 1 }, (_, i) => { const t = i / n; return [from[0] + (to[0] - from[0]) * t + by * Math.sin(i * 2.1), from[1] + (to[1] - from[1]) * t + by * Math.cos(i * 1.7)]; });

test('a shaky stroke along the lines of the mesh becomes a straight seam', () => {
  const part = cloth(12), line = pencil(part, over(part, wobble([2, 5], [10, 5]), 12), { snap: 0 });
  assert.equal(line.loop, false);
  assert.deepEqual(line.verts.map(v => P(part, v)[1]), line.verts.map(() => 5));
  assert.equal(line.verts.length, 9);
  assert.ok(edgesOf(part.G, line).every(e => !part.inner[e]));
});

test('a seam follows the stroke and does not take a shorter way', () => {
  const part = cloth(16), line = pencil(part, over(part, [[2, 2], [2, 12], [12, 12], [12, 2]], 16), { snap: 0 }), at = line.verts.map(v => P(part, v));
  assert.equal(edgesOf(part.G, line).length, 30);
  for (const corner of [[2, 2], [2, 12], [12, 12], [12, 2]]) assert.ok(at.some(p => Math.hypot(p[0] - corner[0], p[1] - corner[1]) < 1.1), `${corner} is passed by`);
});

test('a crease beside the stroke draws the seam to itself', () => {
  const roof = (x) => -Math.abs(x - 6), part = cloth(12, roof), line = pencil(part, over(part, [[6.6, 1], [6.6, 11]], 12, .1, roof), { snap: 0 });
  assert.ok(line.verts.slice(1, -1).every(v => P(part, v)[0] === 6), line.verts.map(v => P(part, v)).join(' '));
});

test('a stroke that comes back to its beginning is a loop', () => {
  const part = cloth(16), ring = Array.from({ length: 41 }, (_, i) => [8 + 4 * Math.sin(i / 40 * 2 * Math.PI), 8 + 4 * Math.cos(i / 40 * 2 * Math.PI)]), line = pencil(part, over(part, ring, 16), { snap: 0 });
  assert.equal(line.loop, true);
  const edges = edgesOf(part.G, line);
  assert.equal(new Set(edges).size, edges.length);
  const drawn = new Drawn([part]);
  drawn.add(part, line);
  assert.equal(drawn.lines('own').length, 1); assert.equal(drawn.lines('own')[0].loop, true);
});

test('an end beside a seam is put on it', () => {
  const part = cloth(12);
  for (let i = 0; i < 12; i += 1) part.seam[[...Array(part.G.ne).keys()].find(e => { const [a, b] = [P(part, part.G.ev[e * 2]), P(part, part.G.ev[e * 2 + 1])]; return a[1] === 9 && b[1] === 9 && Math.min(a[0], b[0]) === i; })] = 1;
  const drawn = over(part, [[5, 3], [5, 8.2]], 12);
  assert.equal(P(part, pencil(part, drawn, { snap: 0 }).verts.at(-1))[1], 8);
  assert.equal(P(part, pencil(part, drawn, { snap: 50 }).verts.at(-1))[1], 9);
});

test('a hand that slips to a thing behind has drawn two lines, the longer one counts', () => {
  const near = cloth(4), a = over(near, [[1, 1], [3, 1]], 4), b = over(near, [[3, 1], [3, 1.5]], 4).map(s => ({ ...s, at: [s.at[0], s.at[1], -9] }));
  assert.equal(steady([...a, ...b]).length, a.length);
  assert.equal(pencil(near, [a[0]]), null);
});

test('a moved seam goes through the new place and keeps its far ends', () => {
  const part = cloth(20), verts = straight(part, 21 * 10 + 1, 21 * 10 + 19), line = { verts, loop: false }, moved = shifted(part, line, 9, 21 * 13 + 10);
  assert.ok(moved.verts.includes(21 * 13 + 10));
  assert.deepEqual([moved.verts[0], moved.verts.at(-1)], [verts[0], verts.at(-1)]);
  assert.deepEqual(moved.verts.slice(0, 3), verts.slice(0, 3));
  assert.equal(new Set(edgesOf(part.G, moved)).size, moved.verts.length - 1);
  const end = shifted(part, line, verts.length - 1, 21 * 12 + 19);
  assert.equal(end.verts.at(-1), 21 * 12 + 19); assert.equal(end.verts[0], verts[0]);
});

test('a loop round a sleeve is moved as a loop', () => {
  const part = pipe(24, 12), ring = { verts: Array.from({ length: 24 }, (_, i) => 24 * 6 + i), loop: true }, moved = shifted(part, ring, 3, 24 * 7 + 3);
  assert.equal(moved.loop, true);
  assert.ok(moved.verts.includes(24 * 7 + 3));
  assert.equal(new Set(edgesOf(part.G, moved)).size, moved.verts.length);
});

test('drawing, sewing up and the way back', () => {
  const part = cloth(6), mine = { verts: [7, 8, 9], loop: false };
  part.found = Uint8Array.from(part.G.hard); const file = edgesOf(part.G, { verts: [21, 22, 23, 24], loop: false });
  for (const e of file) part.found[e] = 1;
  const d = new Drawn([part]), now = () => [d.long('own'), d.long('gone')];
  assert.equal(d.add(part, mine), true); assert.equal(d.add(part, mine), false);
  assert.deepEqual(now(), [2, 0]);
  assert.equal(d.rub(part, file.slice(0, 2)), true); assert.equal(d.rub(part, file.slice(2), true), true);
  assert.deepEqual(now(), [2, 3]); assert.ok(file.every(e => !part.seam[e]));
  d.undo(); assert.deepEqual(now(), [2, 0]); assert.ok(file.every(e => part.seam[e]));
  d.undo(); assert.deepEqual(now(), [0, 0]); assert.equal(d.undo(), false);
  d.redo(); d.redo(); assert.deepEqual(now(), [2, 3]);
  d.add(part, { verts: [21, 22], loop: false });   // over a seam that was sewn up: it is cut again
  assert.deepEqual(now(), [2, 2]);
  d.add(part, { verts: [14, 15, 16], loop: false }, mine);
  assert.deepEqual(d.lines('own').map(l => l.verts.map(Number).sort()), [[14, 15, 16]]);
  assert.equal(d.rub(part, [...Array(part.G.ne).keys()].filter(e => part.G.hard[e])), false);   // an open edge is no seam
});

test('what was saved lies down on the same mesh, and tells what does not fit another', () => {
  const part = cloth(6), d = new Drawn([part]);
  d.add(part, { verts: [7, 8, 9, 16], loop: false }); d.add(part, { verts: [24, 25, 32, 31], loop: true });
  const kept = JSON.parse(JSON.stringify({ own: d.saved('own'), gone: [] })), again = new Drawn([cloth(6)]);
  assert.equal(again.load(kept), 0);
  assert.deepEqual([...again.parts[0].own], [...part.own]);
  assert.equal(again.past.length, 0);
  const else_ = new Drawn([cloth(6, () => 5)]);
  assert.equal(else_.load(kept), 2);
});
