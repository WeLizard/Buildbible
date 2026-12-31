// What the check gives to the page: the squares of a floor, a way over a stair, and one who walks by hand.
import assert from 'node:assert/strict';
import test from 'node:test';
import { freeAhead, maskOf, nearest, placeOn, stepOf, wayOf } from '../src/buildbible/extensions/world_plan/ui/passing.mjs';

const box = (x0, z0, x1, z1) => [[x0, z0], [x1, z0], [x1, z1], [x0, z1]], near = (a, b, by = 1e-6) => assert.ok(Math.abs(a - b) <= by, `${a} ≠ ${b}`);
/** A floor 4 × 4 m of squares of half a metre; ``shut`` says which of them a body does not reach. */
const floor = (shut = () => false, lost = () => false) => {
  const rows = test => Array.from({ length: 8 }, (_, j) => { let n = 0; for (let i = 0; i < 8; i++) if (test(i, j)) n |= 1 << i; return n.toString(16); });
  return { seen: { x: 0, z: 0, cell: .5, w: 8, rows: rows((i, j) => !shut(i, j) && !lost(i, j)) }, lost: rows(lost) };
};
const plan = { levels: [{ id: 'G', y: 0 }, { id: 'U', y: 3 }], areas: [{ id: 'g', level: 'G', y: 0, polygon: box(0, 0, 4, 4) }, { id: 'u', level: 'U', y: 3, polygon: box(0, 0, 4, 4) }], stairs: [{ id: 'S', levels: ['G', 'U'], path: [[1, 0, 1], [1, 1.5, 3], [3, 3, 3]] }] };

test('the squares are read back, a repeated row is not written twice', () => {
  const m = maskOf({ seen: { x: -1, z: 2, cell: .5, w: 6, rows: ['3f', '', '01'] }, lost: ['', '', '3e'] });
  assert.equal(m.h, 3);
  assert.deepEqual([m.at(-.9, 2.1), m.at(1.9, 2.7), m.at(-.9, 3.2), m.at(0, 3.2)], [2, 2, 2, 1], 'reached, reached by the row before it, reached, room without a way');
  assert.deepEqual([m.at(-1.1, 2.1), m.at(2.1, 2.1), m.at(0, 3.6), m.at(0, 1.9)], [0, 0, 0, 0], 'outside there is nothing');
});

test('a way goes over the stair by its steps, whichever end it comes from', () => {
  const up = wayOf({ parts: [{ level: 'G', over: null, points: [[3, .5], [1, .5]] }, { level: 'U', over: 'S', points: [[3.5, 3.5]] }] }, plan);
  assert.deepEqual(up.map(p => p.y), [0, 0, 0, 1.5, 3, 3]);
  assert.deepEqual(up.map(p => p.level), ['G', 'G', 'G', 'G', 'U', 'U']);
  const down = wayOf({ parts: [{ level: 'U', over: null, points: [[3.5, 3.5]] }, { level: 'G', over: 'S', points: [[1, .5]] }] }, plan);
  assert.deepEqual(down.map(p => p.y), [3, 3, 1.5, 0, 0]);
  near(up.at(-1).far, down.at(-1).far + 2);
  assert.deepEqual(wayOf(null, plan), []);
  assert.equal(wayOf({ parts: [{ level: '', points: [[1, 1]] }] }, null, () => 7)[0].y, 7, 'outdoors the ground is asked');
});

test('one who goes a way is somewhere on it until its end', () => {
  const way = wayOf({ parts: [{ level: 'G', points: [[0, 0], [0, 2], [2, 2]] }] }, plan);
  assert.deepEqual([placeOn(way, 1), placeOn(way, 3)].map(p => [p.x, p.z, p.done]), [[0, 1, false], [1, 2, false]]);
  near(placeOn(way, 1).yaw, 0); near(placeOn(way, 3).yaw, Math.PI / 2);
  assert.deepEqual([placeOn(way, 9).x, placeOn(way, 9).done], [2, true]);
  assert.equal(placeOn([], 1), null);
});

test('it is free ahead as far as the first square that is shut', () => {
  const m = maskOf(floor((i, j) => j === 6));
  near(freeAhead(m, 1.25, 1.25, 0), 1.75, .26);
  near(freeAhead(m, 1.25, 1.25, Math.PI / 2), 2.75, .26);
});

test('a step by hand slides along a wall and stops in a corner', () => {
  const masks = { G: maskOf(floor((i, j) => j > 3)) }, me = { x: 3, z: 1.8, y: 0, level: 'G', yaw: Math.PI / 4, on: null };
  const slid = stepOf(me, .3, masks, plan);
  assert.ok(slid.x > me.x && slid.z === me.z, 'the wall takes the half of the step that goes into it');
  assert.equal(stepOf({ ...me, x: 3.9, z: 1.9 }, .3, masks, plan).x, 3.9);
  assert.ok(stepOf(me, -.3, masks, plan).z < me.z, 'back the way is free');
});

test('one who walks onto a stair is taken up by it, and down again', () => {
  const masks = { G: maskOf(floor()), U: maskOf(floor()) };
  let me = { x: 1, z: .6, y: 0, level: 'G', yaw: 0, on: null };
  me = stepOf(me, .05, masks, plan); assert.ok(me.on, 'the first step is taken');
  for (let k = 0; k < 60 && me.on; k++) me = stepOf({ ...me, yaw: placeOn(me.on.way, me.on.far + .01).yaw }, .1, masks, plan);
  assert.deepEqual([me.level, me.y, me.on], ['U', 3, null]);
  me = stepOf({ ...me, yaw: -Math.PI / 2 }, .05, masks, plan); assert.ok(me.on && me.y === 3);
  for (let k = 0; k < 60 && me.on; k++) me = stepOf({ ...me, yaw: placeOn(me.on.way, me.on.far + .01).yaw }, .1, masks, plan);
  assert.deepEqual([me.level, me.y], ['G', 0]);
  assert.equal(stepOf({ x: 1, z: .6, y: 0, level: 'G', yaw: Math.PI, on: null }, .05, masks, plan).on, null, 'with the back to it nobody goes up');
});

test('the nearest free place', () => {
  const m = maskOf(floor((i, j) => i < 4));
  const [x, z] = nearest(m, 1.2, 1.2); assert.ok(m.at(x, z) && Math.hypot(x - 1.2, z - 1.2) < 1.4);
  assert.deepEqual(nearest(m, 3, 3), [3, 3]);
  assert.deepEqual(nearest(m, -9, -9), [-9, -9], 'where there is none near, the point stays');
});
