import test from 'node:test';
import assert from 'node:assert/strict';
import { applyRamp, sheetPlan, settings } from '../src/buildbible/extensions/effects/ui/atlas.mjs';

test('a sheet accounts for the partial last frame and fits every tile', () => {
  const { frames, meta } = sheetPlan(1.02, 12, 176, 96);
  assert.equal(frames.length, 13);
  assert.equal(frames.at(-1).duration, 20);
  assert.equal(frames.reduce((sum, f) => sum + f.duration, 0), 1020);
  assert.ok(frames.every(({ frame: f }) => f.x + f.w <= meta.size.w && f.y + f.h <= meta.size.h));
  assert.throws(() => sheetPlan(30, 60, 256, 256));
});
test('pixel ramps preserve transparency and reject unknown settings', () => {
  const bytes = new Uint8ClampedArray([255, 255, 255, 127, 16, 20, 4, 0]);
  applyRamp(bytes, 'fire');
  assert.deepEqual([...bytes], [255, 252, 225, 127, 16, 20, 4, 0]);
  assert.throws(() => settings({ pixel: { height: 32, palette: 'unknown' } }));
});
