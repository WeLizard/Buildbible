// The plan's own geometry and its list of edits: no page, no engine.
import assert from 'node:assert/strict';
import test from 'node:test';
import { areaOf, boxOf, footprint, fromLine, groundOf, heartOf, inPolygon, lengthOf, n2, snapped, turned } from '../src/buildbible/extensions/world_plan/ui/geometry.mjs';
import { boxOfEdit, outlineAt, pointsOf, poseOf, sizeOf, titleOf, Work } from '../src/buildbible/extensions/world_plan/ui/edits.mjs';

const near = (a, b, what = '') => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) < 1e-6, `${what} ${a} ≠ ${b}`));

test('a turn is clockwise seen from above, as the engine turns', () => {
  near(turned([0, 1], 90), [1, 0], 'north turned by 90° looks east');
  near(turned([1, 0], 90), [0, -1]);
  near(boxOf(footprint(10, 5, 4, 2, 90)), [9, 3, 11, 7]);
});

test('a point, a line and a bent room', () => {
  const bent = [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6]];
  assert.equal(inPolygon(1, 5, bent), true); assert.equal(inPolygon(4, 4, bent), false);
  assert.equal(areaOf(bent), 20); assert.equal(lengthOf([[0, 0], [3, 4], [3, 6]]), 7);
  assert.equal(fromLine([[0, 0], [10, 0]], 5, 2), 2); assert.equal(fromLine([[0, 0], [10, 0], [10, 10]], 0, 10, true), Math.hypot(5, 5));
  assert.ok(inPolygon(...heartOf(bent), bent), 'the name of a bent room stands inside it');
  assert.equal(snapped(1.13, .25), 1.25); assert.equal(snapped(1.137, 0), 1.14); assert.equal(n2(-0.001), '0'); assert.equal(n2(-1.5), '−1,5');
});

test('the ground is the upper surface that is no roof', () => {
  const floor = { layer: 'road', tris: [0, 0, 10, 0, 0, 10], ty: [0, 1, 0] }, roof = { layer: 'building', tris: [0, 0, 10, 0, 0, 10], ty: [9, 9, 9] };
  const at = groundOf([floor, roof]);
  assert.ok(Math.abs(at(5, 1) - .5) < 1e-9); assert.equal(at(9, 9), null); assert.equal(at(-1, 0), null);
});

test('a thing moved home again leaves no edit', () => {
  const work = new Work(), was = { x: 1, y: .5, z: 2, yaw: 350 };
  const made = work.move('a', was, { x: 3, z: 2, yaw: 350, ground: true });
  assert.deepEqual(made, { id: 'move-1', op: 'move', target: 'a', x: 3, z: 2, yaw: 350, ground: true });
  assert.equal(work.move('a', was, { x: 1, z: 2, yaw: -10, ground: true }), null);
  assert.deepEqual(work.edits, []);
  work.move('a', was, { x: 3, y: 1.25, z: 2, yaw: 0, ground: false });
  assert.equal(work.edits[0].y, 1.25);
  work.move('a', was, { x: 3, z: 4, yaw: 0, ground: true });
  assert.ok(!('y' in work.edits[0]), 'what stands on the ground has no height of its own');
  work.remove('a');
  assert.deepEqual(work.edits.map(e => e.op), ['remove'], 'a thing taken away is not moved too');
});

test('steps go back and forth, a hand that let go at once makes none', () => {
  const work = new Work({ edits: [{ id: 'place-1', op: 'place', x: 0 }], sha: 's' });
  assert.equal(work.dirty, false);
  work.change(w => w.add({ op: 'road', kind: 'path', width: 1, points: [0, 0, 1, 1] }));
  assert.equal(work.edits[1].id, 'path-1'); assert.equal(work.unsaved, 1);
  work.change(w => { w.find('place-1').x = 5; });
  assert.equal(work.unsaved, 2); assert.equal(work.editsDirty, true); assert.equal(work.changesDirty, false);
  work.hold(); work.settle();
  assert.equal(work.back.length, 2);
  assert.ok(work.undo()); assert.equal(work.find('place-1').x, 0);
  assert.ok(work.undo()); assert.equal(work.dirty, false); assert.equal(work.undo(), false);
  assert.ok(work.redo()); assert.ok(work.redo()); assert.equal(work.find('place-1').x, 5);
  work.revert(); assert.equal(work.dirty, false); assert.ok(work.undo()); assert.equal(work.unsaved, 2);
});

test('the changes of a house are counted one by one', () => {
  const work = new Work({ changes: { areas: { G01: { name: 'Кухня' } } } });
  work.change(w => { w.put('links', 'D1', { width: 1.1 }); w.put('areas', 'G02', null); });
  assert.equal(work.unsaved, 2); assert.equal(work.changesDirty, true); assert.equal(work.editsDirty, false);
  work.change(w => { w.forget('links', 'D1'); w.forget('areas', 'G02'); w.forget('zones', 'none'); });
  assert.equal(work.dirty, false);
});

test('outlines: a thing of the scene about its pivot, a placed one by its sample, a box in place of a model', () => {
  const thing = { pos: [0, 0, 0], yaw: 0, bounds: [0, 0, -1, 4, 2, 1] };
  near(boxOf(outlineAt(thing, { ...poseOf(thing), x: 10, z: 10, yaw: 90 })), [9, 6, 11, 10]);
  assert.deepEqual(sizeOf({ scale: 2 }, { size: [1, 2, 3] }), [2, 4, 6]); assert.deepEqual(sizeOf({ stub: [1, 1, 2] }), [1, 1, 2]);
  near(boxOfEdit({ op: 'place', x: 1, z: 1, yaw: 0 }, null, { size: [2, 1, 4] }), [0, -1, 2, 3]);
  assert.deepEqual(pointsOf({ op: 'move', x: 3, z: 4 }, null, null), [[3, 4]], 'the thing is not in the scene any more: its place is still shown');
  assert.equal(titleOf({ op: 'place', prefab: 'Assets/Tree.prefab', x: 1, z: -2 }), 'Поставить «Tree.prefab» в (1; −2)');
});

test('what both have made anew under one id are two things', () => {
  const work = new Work({ edits: [{ id: 'move-1', op: 'move', target: 'a', x: 1 }], changes: { areas: { G6: { name: 'Чулан' } } } });
  work.change(w => {
    w.add({ op: 'place', prefab: 'лампа' });
    w.put('levels', 'L2', { name: 'Мой этаж' }); w.put('areas', 'G7', { name: 'Моя', level: 'L2' }); w.put('links', 'D1', { level: 'L2', between: ['G7', 'G1'] }); w.put('windows', 'W1', { area: 'G7' }); w.put('stairs', 'ST1', { levels: ['G', 'L2'] });
    w.put('links', 'D9', { width: 2 });
  });
  const theirs = { areas: { G6: { name: 'Чулан' }, G7: { name: 'Чужая' } }, levels: { L2: { name: 'Чужой этаж' } }, links: { D9: { width: 1 } } };
  const now = work.rebase({ edits: [{ id: 'move-1', op: 'move', target: 'a', x: 1 }, { id: 'place-1', op: 'place', prefab: 'стул' }], changes: theirs, measured: { areas: ['G1', 'G8'], links: ['D9'] } });
  assert.deepEqual(now, { edits: { 'place-1': 'place-2' }, levels: { L2: 'L1' }, areas: { G7: 'G2' } });
  assert.deepEqual(work.edits.map(e => [e.id, e.prefab]), [['move-1', undefined], ['place-1', 'стул'], ['place-2', 'лампа']]);
  assert.equal(work.changes.areas.G7.name, 'Чужая'); assert.deepEqual(work.changes.areas.G2, { name: 'Моя', level: 'L1' });
  assert.deepEqual(work.changes.links.D1, { level: 'L1', between: ['G2', 'G1'] }); assert.equal(work.changes.windows.W1.area, 'G2'); assert.deepEqual(work.changes.stairs.ST1.levels, ['G', 'L1']);
  assert.equal(work.changes.links.D9.width, 2, 'one door of the measured plan is one door: mine goes over it');
  assert.equal(work.changes.levels.L2.name, 'Чужой этаж');
});

test('what another has saved stays, mine goes over it record by record', () => {
  const work = new Work({ edits: [{ id: 'a', x: 1 }, { id: 'b', x: 1 }], changes: { areas: { R1: { name: 'Зал' } } } });
  work.change(w => { w.find('a').x = 2; w.drop('b'); w.put('links', 'D1', { width: 1 }); });
  work.rebase({ edits: [{ id: 'a', x: 1 }, { id: 'b', x: 1 }, { id: 'c', x: 3 }], sha: 's', changes: { areas: { R1: { name: 'Зал' }, R2: null } }, changesSha: 'h' });
  assert.deepEqual(work.edits, [{ id: 'a', x: 2 }, { id: 'c', x: 3 }]);
  assert.deepEqual(work.changes, { areas: { R1: { name: 'Зал' }, R2: null }, links: { D1: { width: 1 } } });
  assert.equal(work.unsaved, 3); assert.equal(work.sha, 's');
});
