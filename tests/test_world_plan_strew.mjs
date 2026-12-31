// Several things at once: a row, a wall behind the back, a handful under the brush.
import assert from 'node:assert/strict';
import test from 'node:test';
import { facing, rowOf, seated, spanOf, strew, toWall } from '../src/buildbible/extensions/world_plan/ui/strew.mjs';

const room = [[0, 0], [6, 0], [6, 4], [0, 4]];

test('a row fills the line and no more', () => {
  assert.deepEqual(rowOf([0, 0], [5, 0], 1, 1), [[.5, 0], [2.5, 0], [4.5, 0]]);
  assert.deepEqual(rowOf([0, 0], [0, -2], 1), [[0, -.5], [0, -1.5]]);
  assert.deepEqual(rowOf([2, 2], [2, 2], 1), [[2, 2]], 'a press without a pull puts one');
  assert.equal(rowOf([0, 0], [1000, 0], .1).length, 200, 'a slip of the hand does not cover the map');
});

test('things of a row look aside from it', () => {
  assert.equal(facing([0, 0], [5, 0]), 180, 'to the right of the one who goes east is the south');
  assert.equal(facing([0, 0], [5, 0], -1), 0);
  assert.equal(facing([0, 0], [0, 5]), 90);
});

test('the back goes to the nearest wall, whichever way round the room is drawn', () => {
  for (const polygon of [room, [...room].reverse()]) {
    const wall = toWall(polygon, 2, 3.7);
    assert.equal(wall.yaw, 180); assert.ok(Math.abs(wall.far - .3) < 1e-9);
    assert.deepEqual(seated(wall, [1, .6]), { x: 2, z: 3.68, yaw: 180 });
    assert.deepEqual(seated(toWall(polygon, .1, 3.7), [2, .6]).yaw, 90);
  }
  assert.deepEqual(seated(toWall(room, 5.9, 3.95), [2, .6]), { x: 5, z: 3.68, yaw: 180 }, 'it does not go through the side wall');
  assert.equal(seated(toWall([[0, 0], [1, 0], [1, 1], [0, 1]], .5, .9), [2, .6]), null, 'a wall shorter than the thing');
});

test('the front of a model may be its narrow side', () => { assert.deepEqual(spanOf({ size: [2, 1, 1] }), [2, 1]); assert.deepEqual(spanOf({ size: [2, 1, 1], turn: -90 }), [1, 2]); });

test('the brush keeps things apart and out of where they may not stand', () => {
  let n = 7; const dice = () => (n = (n * 16807) % 2147483647) / 2147483647;
  const got = strew([0, 0], 5, .5, [[0, 0, .5]], [.3, .5], x => x > 0, dice), r = [.3, .5];
  assert.ok(got.length > 3);
  for (const [i, [x, z, k]] of got.entries()) {
    assert.ok(x > 0 && Math.hypot(x, z) <= 5.01);
    assert.ok(Math.hypot(x, z) > (.5 + r[k]) * 2.2 - .02, 'far from what was strewn before');
    for (const [px, pz, pk] of got.slice(0, i)) assert.ok(Math.hypot(px - x, pz - z) > (r[k] + r[pk]) * 2.2 - .02);
  }
  assert.ok(strew([0, 0], 3, 1, [], [.3], undefined, dice).length > strew([0, 0], 3, .1, [], [.3], undefined, dice).length);
});
