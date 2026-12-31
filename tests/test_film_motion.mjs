import test from 'node:test';
import assert from 'node:assert/strict';
import { motionMetrics } from '../src/buildbible/extensions/motion_studio/ui/bench/film-motion.mjs';

test('measures movement and planted foot travel in the horizontal plane', () => {
  const metrics = motionMetrics(Array.from({ length: 5 }, (_, i) => ({
    hip: [0.02 * i, 1 + 0.01 * i, 0], footL: [0.02 * i, 0.08, 0], toeL: [0.02 * i, 0, 0.2],
    footR: [0, 0.08, 0], toeR: [0, 0, 0.2],
  })), 25);
  assert.equal(metrics.hip.height_range_m, 0.04);
  assert.equal(metrics.hip.travel_m, 0.08);
  assert.equal(metrics.feet.left.slide_total_cm, 8);
  assert.equal(metrics.feet.left.worst_speed_cm_s, 50);
  assert.equal(metrics.feet.left.runs_over_3cm[0].to_frame, 4);
  assert.equal(metrics.feet.right.slide_total_cm, 0);
  assert.equal(metrics.airborne.frames, 0);
  assert.equal(metrics.joints.hip.peak_speed_cm_frame, 2.24);
  assert.match(metrics.warnings[0], /Кадры 0–4/);
});

test('counts elevated feet without warning about a smooth dance jump', () => {
  const heights = [0, 0, 0.04, 0.07, 0.08, 0.07, 0.04, 0, 0];
  const metrics = motionMetrics(heights.map(y => ({ hip: [0, 1 + y, 0], footL: [0, y, 0], toeR: [0, y + 0.01, 0] })), 30);
  assert.equal(metrics.airborne.frames, 5);
  assert.deepEqual(metrics.warnings, []);
});

test('names an isolated spike separately from the joint speed and jitter measurements', () => {
  const metrics = motionMetrics([0, 0, 0, 0.5, 0, 0, 0].map(x => ({ hip: [x, 1, 0] })), 30);
  assert.equal(metrics.joints.hip.max_jitter_frame, 3);
  assert.equal(metrics.joints.hip.peak_speed_cm_frame, 25);
  assert.equal(metrics.warnings.length, 1);
  assert.match(metrics.warnings[0], /кадрами 2 и 3/);
});

test('keeps short extracts and holes JSON-safe and avoids measuring travel across missing poses', () => {
  const empty = motionMetrics([], 25);
  assert.deepEqual(JSON.parse(JSON.stringify(empty)), empty);
  const single = motionMetrics([{ hip: [0, 0, 0], footL: [0, 0.05, 0] }], 24);
  assert.equal(single.joints.hip.peak_speed_cm_frame, null);
  assert.equal(single.feet.right, null);
  assert.equal(single.airborne.frames, null);
  const missing = motionMetrics([{ toeR: [0, 0, 0] }, {}, { toeR: [4, 0, 4], hip: [NaN, 0, 0] }], 30);
  assert.equal(missing.hip, null);
  assert.equal(missing.feet.right.observed_frames, 2);
  assert.equal(missing.feet.right.slide_total_cm, 0);
  assert.deepEqual(missing.warnings, []);
});
