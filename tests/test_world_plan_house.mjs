// The plan of a house as the page reads it: changes over the measured plan, floors, what stands on what.
import assert from 'node:assert/strict';
import test from 'node:test';
import { along, between, carried, floorAt, freshId, levelAt, merged, outlineOf, patched, roomAt, stepsOf, topOf } from '../src/buildbible/extensions/world_plan/ui/plan.mjs';

const rect = (x0, z0, x1, z1) => [[x0, z0], [x1, z0], [x1, z1], [x0, z1]];
const plan = { wall: .2, levels: [{ id: 'SITE', y: 0 }, { id: 'G', y: 0, walls: true }, { id: 'U', y: 3, walls: true }],
  areas: [{ id: 'YARD', level: 'SITE', polygon: rect(-5, -5, 10, -.2), y: -.2 }, { id: 'A', level: 'G', polygon: rect(0, 0, 4, 4), y: 0 }, { id: 'B', level: 'G', polygon: rect(4.2, 0, 8, 4), y: .3 }, { id: 'C', level: 'U', polygon: rect(0, 0, 4, 4), y: 3 }],
  links: [{ id: 'D1', level: 'G', width: .9 }], windows: [], stairs: [], guards: [], paths: [], zones: [], points: [], bodies: [], blocks: [] };

test('changes lie over the plan, a record is taken away and a new one is added', () => {
  const now = merged(plan, { areas: { A: { name: 'Кухня' }, B: null, N: { level: 'U', polygon: rect(5, 0, 8, 4) } } });
  assert.deepEqual(now.areas.map(r => r.id), ['YARD', 'A', 'C', 'N']);
  assert.equal(now.areas[1].name, 'Кухня'); assert.equal(plan.areas.length, 4);
});

test('a change of what the project has measured away waits and is not drawn', () => {
  const now = merged(plan, { areas: { GONE: { name: 'Столовая' } }, links: { D7: { width: 1 }, D8: { level: 'G', between: ['A', 'B'], axis: 'x', at: 4.1, along: 2, width: 1 } }, bodies: { dog: { height: .6, width: .4 } } });
  assert.deepEqual([now.areas.length, now.links.map(r => r.id), now.bodies[0].name], [4, ['D1', 'D8'], 'dog']);
});

test('what became as it was measured is no change', () => {
  assert.deepEqual(patched(plan, {}, 'links', 'D1', { width: 1.1 }), { width: 1.1 });
  assert.equal(patched(plan, { links: { D1: { width: 1.1 } } }, 'links', 'D1', { width: .9 }), undefined);
  assert.equal(freshId(plan, { links: { D2: {} } }, 'links', 'D'), 'D3');
});

test('a height belongs to the floor under it, with its room or without', () => {
  assert.equal(levelAt(plan, .75, 1, 1), 'G'); assert.equal(levelAt(plan, 3.4, 1, 1), 'U'); assert.equal(levelAt(plan, 3.4, 6, 1), 'G', 'there is no room above, only the high one of the floor below');
  assert.equal(floorAt(plan, 'G', 6, 1), .3); assert.equal(roomAt(plan, 'U', 6, 1), null);
});

test('an opening knows the rooms of both sides and the yard at the door', () => {
  assert.deepEqual(between(plan, { level: 'G', axis: 'x', at: 4.1, along: 2 }), ['A', 'B']);
  assert.deepEqual(between(plan, { level: 'G', axis: 'z', at: -.1, along: 2 }), ['YARD', 'A']);
});

test('what stands on a thing goes and turns with it', () => {
  const table = { id: 't', x: 1, y: 0, z: 1, yaw: 0, size: [2, .8, 1], middle: [0, .4, 0] }, plate = { id: 'p', on: 't' }, cup = { id: 'c', on: 'p' };
  assert.deepEqual(carried([table, cup, plate], 't').map(t => t.id), ['p', 'c']);
  assert.equal(topOf(table), .8);
  assert.deepEqual(along({ x: 2, y: .8, z: 1, yaw: 0 }, { x: 1, y: 0, z: 1, yaw: 0 }, { x: 5, y: .3, z: 5, yaw: 90 }), { x: 5, y: 1.1, z: 4, yaw: 90 }, 'clockwise from above: what was to the east is to the south');
  assert.deepEqual(outlineOf(table, { ...table, yaw: 90 }).map(p => p.map(v => Math.round(v * 10) / 10)), [[.5, 2], [.5, 0], [1.5, 0], [1.5, 2]]);
});

test('a flight has as many steps as its rise needs', () => {
  assert.equal(stepsOf({ width: 1, riser: .2, path: [[0, 0, 0], [0, 1, 2], [1, 1, 2]] }).length, 6, 'a landing has no steps');
});
