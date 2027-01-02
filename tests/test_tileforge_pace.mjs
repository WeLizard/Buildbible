import test from 'node:test';
import assert from 'node:assert/strict';
import '../src/buildbible/extensions/tileforge/ui/pace.js';

const { pacer, COARSEST, CALM } = globalThis.BBPace;

/** A machine that takes ``full`` ms for a frame in all the points and as much less as there are fewer of them, but never under ``least``. */
const turn = (pace, frames, full, least = 16) => { const took = []; for (let n = 0; n < frames; n += 1) { const ms = Math.max(least, full * pace.fine ** 2); pace.frame(ms); took.push(ms); } return took; };

test('a slow machine gets a plate it can turn, and keeps it', () => {
  const pace = pacer();
  pace.start();
  const took = turn(pace, 1500, 400);
  assert.ok(pace.fine < 0.5 && took.slice(-600).every(ms => ms <= 100), `${pace.fine}`);
});

test('a machine too slow for the coarsest plate leaves the page as much time as a frame takes', () => {
  const pace = pacer();
  pace.start();
  turn(pace, 20, 9000);
  assert.equal(pace.fine, COARSEST);
  assert.equal(pace.frame(600), 600);
  assert.equal(pace.frame(5000), 1000);
});

test('a good machine draws all the points: neither a hiccup nor the loading of pictures takes them away', () => {
  const pace = pacer();
  pace.start();
  for (const ms of [3000, 900, 16, 16, 700, 16, 16, 120, 130, 16]) assert.equal(pace.frame(ms), 0);
  assert.equal(pace.fine, 1);
});

test('points that were lost come back when the frames are quick again', () => {
  const pace = pacer();
  pace.start();
  turn(pace, 10, 300);
  assert.ok(pace.fine < 1);
  turn(pace, CALM * 8, 10);
  assert.equal(pace.fine, 1);
});
