'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { load } = require('./harness.cjs');

async function sample() {
  const { OpticalMapsEngine, FACE_OVAL_RING } = await load('opticalMapsEngine.ts');
  const engine = new OpticalMapsEngine();
  const landmarks = Array.from({ length: 478 }, () => ({ x: 0.5, y: 0.5, z: 0 }));
  function ring(ids, y, rx, ry) {
    ids.forEach((id, i) => {
      const a = i * Math.PI * 2 / ids.length - Math.PI / 2;
      landmarks[id] = { x: 0.5 + rx * Math.cos(a), y: y + ry * Math.sin(a), z: 0.02 };
    });
  }
  ring(FACE_OVAL_RING, 0.5, 0.36, 0.45);
  const mouth = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308, 324, 318, 402, 317, 14, 87, 178, 88, 95];
  const lips = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291, 375, 321, 405, 314, 17, 84, 181, 91, 146];
  function mouthRing(ids, width, height) {
    ids.forEach((id, i) => {
      const a = i * Math.PI * 2 / ids.length - Math.PI;
      landmarks[id] = { x: 0.5 + width * Math.cos(a), y: 0.72 + height * Math.sin(a), z: 0 };
    });
  }
  mouthRing(mouth, 0.13, 0.05);
  mouthRing(lips, 0.15, 0.067);
  const rgba = new Uint8ClampedArray(96 * 96 * 4);
  for (let y = 0; y < 96; y++) {
    for (let x = 0; x < 96; x++) {
      const pixel = (y * 96 + x) * 4;
      const shade = Math.round(18 * Math.cos(x * 0.1));
      const color = x > 40 && x < 56 && y > 67 && y < 74 ? [36, 24, 23] : [190 + shade, 145 + shade, 120 + shade];
      rgba.set([...color, 255], pixel);
    }
  }
  const render = (time = 10, tongueVisible = false) => engine.processRgbBuffer(
    rgba, landmarks, { x: 0, y: 0, w: 1, h: 1 }, time, tongueVisible);
  const paintCandidate = () => {
    for (let y = 67; y < 76; y++) {
      for (let x = 41; x < 55; x++) rgba.set([194, 79, 103, 255], (y * 96 + x) * 4);
    }
  };
  return { engine, render, paintCandidate };
}

test('six optical maps contain image data and report only a baseline captured from a face', async () => {
  const { engine, render } = await sample();
  assert.equal(engine.calibrateNeutralBaseline(), false);
  const frame = render();
  assert.equal(frame.metrics.baselineCalibrated, false);
  assert.equal(frame.metrics.cheekPuff, 0);
  assert.equal(frame.metrics.cheekSuckL, 0);
  assert.equal(frame.metrics.cheekSuckR, 0);
  for (const name of ['depth', 'normals', 'shadow', 'cheekRelief', 'oralSeg', 'wrinkles']) {
    const pixels = frame[`${name}Rgba`];
    assert.equal(pixels.length, 96 * 96 * 4);
    assert.ok(pixels.some((value, i) => i % 4 === 3 && value === 255));
    assert.ok(pixels.some((value, i) => i % 4 !== 3 && value > 0));
  }
  assert.equal(frame.metrics.tongue5Dof.tipNorm, null);
  assert.equal(engine.calibrateNeutralBaseline(), true);
  assert.equal(render(50).metrics.baselineCalibrated, true);
  engine.clearFrame();
  assert.equal(engine.calibrateNeutralBaseline(), false);
  engine.resetBaseline();
  const reset = render(100).metrics;
  assert.equal(reset.baselineCalibrated, false);
  assert.equal(reset.cheekPuff, 0);
});

test('mouth segmentation requires protrusion evidence and clears its tongue on loss', async () => {
  const { render, paintCandidate } = await sample();
  paintCandidate();
  const confirmed = render(10, true).metrics.tongue5Dof;
  assert.ok(confirmed.tipNorm && confirmed.blobPixels > 0);
  const rejected = render(50, false).metrics.tongue5Dof;
  assert.equal(rejected.tipNorm, null);
  assert.equal(rejected.blobPixels, 0);
  assert.equal(rejected.confidence, 0);
  assert.equal(rejected.out, 0);
});

test('fusion keeps tongueOut unchanged and applies cheek cues to the anatomical side', async () => {
  const { render } = await sample();
  const { fuseOpticalWeights, applyOpticalCheeks } = await load('opticalFusion.ts');
  const { OPENXR_IDX } = await load('openxrShapes.ts');
  const frame = render();
  const m = { ...frame.metrics, cheekPuffR: 0.7, cheekPuffL: 0.1, cheekSuckR: 0.4, cheekSuckL: 0,
    wrinkles: { ...frame.metrics.wrinkles, crowsFeetR: 0.8, crowsFeetL: 0 } };
  const weights = Array(52).fill(0);
  weights[51] = 0.15;
  const cheeks = fuseOpticalWeights(weights, m);
  assert.equal(weights[51], 0.15);
  assert.ok(weights[15] > weights[16]);
  assert.ok(weights.every(Number.isFinite));
  const openxr = Array(68).fill(0);
  applyOpticalCheeks(openxr, cheeks, { overall: 1, regions: {}, channels: {} }, false);
  assert.ok(openxr[OPENXR_IDX.CHEEK_PUFF_L] > openxr[OPENXR_IDX.CHEEK_PUFF_R]);
  assert.ok(openxr[OPENXR_IDX.CHEEK_SUCK_L] > openxr[OPENXR_IDX.CHEEK_SUCK_R]);
  const mirrored = Array(68).fill(0);
  applyOpticalCheeks(mirrored, cheeks, { overall: 1, regions: {}, channels: {} }, true);
  assert.equal(mirrored[OPENXR_IDX.CHEEK_PUFF_R], openxr[OPENXR_IDX.CHEEK_PUFF_L]);
  const muted = Array(68).fill(0);
  applyOpticalCheeks(muted, cheeks, { overall: 1, regions: { cheeks: 0 }, channels: {} }, false);
  assert.ok(muted.every(value => value === 0));
});
