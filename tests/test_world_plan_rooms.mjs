// Rooms, walls and doors of a floor: moved, cut and joined without a page.
import assert from 'node:assert/strict';
import test from 'node:test';
import { areaOf, boxOf } from '../src/buildbible/extensions/world_plan/ui/geometry.mjs';
import { crosses, edgesOf, fitted, inWall, joined, movedWall, pieces, room4, seat, sides, split, wallAt, wallOf } from '../src/buildbible/extensions/world_plan/ui/rooms.mjs';

const W = .2, box = (x0, z0, x1, z1) => [[x0, z0], [x1, z0], [x1, z1], [x0, z1]];
// a hall along the south, two rooms north of it
const areas = [{ id: 'hall', polygon: box(0, 0, 8, 3) }, { id: 'left', polygon: box(0, 3.2, 3.9, 7) }, { id: 'right', polygon: box(4.1, 3.2, 8, 7) }];
const links = [{ id: 'D1', axis: 'z', at: 3.1, along: 2, width: .9 }, { id: 'D2', axis: 'z', at: 3.1, along: 6, width: .9 }, { id: 'D3', axis: 'x', at: 4, along: 5, width: .9 }], windows = [{ id: 'W1', axis: 'z', at: 7.1, along: 2, width: 1 }];

test('an edge knows on which side its room is', () => {
  const e = edgesOf(areas[0].polygon);
  assert.deepEqual(e.map(v => [v.axis, v.at, v.inner]), [['z', 0, 1], ['x', 8, -1], ['z', 3, -1], ['x', 0, 1]]);
  assert.equal(edgesOf([[0, 0], [4, 1], [0, 3]])[0].axis, '');
});

test('one wall is moved with the rooms of both its sides and the doors in it', () => {
  const w = wallAt(areas, 2, 3.12, W, .3);
  assert.equal(w.edges.length, 3); assert.equal(w.from, 0); assert.equal(w.to, 8); assert.equal(w.at, 3.1); assert.equal(w.outer, false);
  const got = movedWall(areas, links, windows, w, .5);
  assert.deepEqual(got.areas.hall.polygon, box(0, 0, 8, 3.5)); assert.deepEqual(got.areas.left.polygon, box(0, 3.7, 3.9, 7)); assert.deepEqual(got.areas.right.polygon, box(4.1, 3.7, 8, 7));
  assert.deepEqual(got.links, { D1: { at: 3.6 }, D2: { at: 3.6 } }); assert.deepEqual(got.windows, {});
  assert.deepEqual(areas[0].polygon, box(0, 0, 8, 3), 'what is given is not touched');
});

test('a wall stops where a room would be no room, and at a room across an empty place', () => {
  const w = wallAt(areas, 2, 3.1, W, .3), near = (a, b) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-9, `${a} ≠ ${b}`));
  near(room4(areas, w, W), [-(3 - .6), 7 - 3.2 - .6]);
  const far = [{ id: 'a', polygon: box(0, 0, 2, 2) }, { id: 'b', polygon: box(3, 0, 5, 2) }], own = wallAt(far, 2.1, 1, W, .3);
  assert.equal(own.outer, true); assert.equal(own.edges.length, 1); near(room4(far, own, W), [-1.4, .8]);
});

test('an outer wall is as thick as the others and holds its window', () => {
  const w = wallAt(areas, 1, 7.15, W, .3);
  assert.deepEqual([w.low, w.high, w.at].map(v => +v.toFixed(3)), [7, 7.2, 7.1]); assert.deepEqual(inWall(windows, w).map(o => o.id), ['W1']);
  assert.equal(wallAt(areas, 2, 5, W, .3), null, 'the middle of a room is no wall');
});

test('a room is cut in two and joined again', () => {
  const [big, small] = split(areas[0].polygon, 'x', 5, W);
  assert.deepEqual(boxOf(big), [0, 0, 4.9, 3]); assert.deepEqual(boxOf(small), [5.1, 0, 8, 3]);
  assert.equal(split(areas[0].polygon, 'x', .3, W), null, 'too narrow a piece');
  assert.equal(areaOf(joined(big, small, W)), 24);
  const bent = joined(areas[0].polygon, areas[1].polygon, W);
  assert.equal(bent.length, 6); assert.ok(Math.abs(areaOf(bent) - (24 + 3.9 * 4)) < 1e-9);
  assert.equal(joined(areas[1].polygon, box(20, 0, 22, 2), W), null);
});

test('a bent room cut across both arms gives every piece, a ring is refused', () => {
  const u = [[0, 0], [6, 0], [6, 5], [4, 5], [4, 2], [2, 2], [2, 5], [0, 5]];
  assert.equal(split(u, 'z', 3.5, W).length, 3);
  assert.equal(pieces([0, 1, 2, 3], [0, 1, 2, 3], (x, z) => !(x > 1 && x < 2 && z > 1 && z < 2)), null);
  assert.equal(pieces([0, 1, 2], [0, 1, 2], (x, z) => (x < 1) === (z < 1)).length, 2, 'squares that touch by a corner are two rooms');
});

test('a door finds its rooms and its place in the wall', () => {
  assert.deepEqual(sides(areas, links[0], W), ['hall', 'left']); assert.deepEqual(sides(areas, windows[0], W), ['left', '']);
  const w = wallOf(areas, 'hall', 2, W);
  assert.equal(seat(areas, w, .1, .9), .5, 'pushed off the corner'); assert.equal(seat(areas, w, 3.8, .9), 3.4, 'a door does not stand across two rooms');
  assert.equal(seat(areas, w, 4.4, .9), 4.6); assert.equal(seat(areas, w, 2, 5), null);
});

test('a new room leans against its neighbours', () => {
  assert.deepEqual(fitted(areas, [8.15, .1, 11, 3.1], W, .3), [8.2, 0, 11, 3]);
  assert.equal(crosses([0, 0, 1, 1], [1, 0, 2, 1]), false); assert.equal(crosses([0, 0, 1, 1], [.5, .5, 2, 2]), true);
});
