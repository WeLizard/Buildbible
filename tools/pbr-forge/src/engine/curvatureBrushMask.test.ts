import assert from 'node:assert/strict';
import test from 'node:test';
import type { BrushSettings } from '../types/studio';
import {
  applyChannelAwareBrushDabToBuffers,
  applyCurvatureMaskedDabToRgba,
  computeCurvatureMaskWeight,
  shouldMaskChannel,
} from './curvatureBrushMask';
import type { UVGeometryBuffers } from './proPbrPainter';

function createHardEdgeTestBuffers(res = 64): UVGeometryBuffers {
  const N = res * res;
  const P = new Float32Array(N * 3);
  const Nrm = new Float32Array(N * 3);
  const curv = new Float32Array(N);
  const ao = new Float32Array(N).fill(1.0);
  const partId = new Uint8Array(N).fill(0);
  const valMask = new Uint8Array(N).fill(1);

  const mid = Math.floor(res / 2);
  for (let y = 0; y < res; y++) {
    for (let x = 0; x < res; x++) {
      const idx = y * res + x;
      if (x < mid - 1) {
        // Side A: flat face facing +Z
        Nrm[idx * 3] = 0;
        Nrm[idx * 3 + 1] = 0;
        Nrm[idx * 3 + 2] = 1;
        curv[idx] = 0.0;
      } else if (x <= mid + 1) {
        // Sharp 90-degree convex hard edge crease down the middle (x = mid)
        Nrm[idx * 3] = 0.707;
        Nrm[idx * 3 + 1] = 0;
        Nrm[idx * 3 + 2] = 0.707;
        curv[idx] = 0.88;
      } else {
        // Side B: flat face facing +X (90 degrees across the fold)
        Nrm[idx * 3] = 1;
        Nrm[idx * 3 + 1] = 0;
        Nrm[idx * 3 + 2] = 0;
        curv[idx] = 0.0;
      }
    }
  }

  return { res, P, N: Nrm, curv, ao, partId, valMask };
}

const TEST_BRUSH: BrushSettings = {
  sizePx: 320,
  hardness: 0.8,
  opacity: 1.0,
  color: '#FF3300',
  roughness: 0.4,
  metallic: 0.1,
  eraser: false,
  mirrorX: false,
};

test('Curvature-Aware Masking blocks paint bleed across a hard edge while painting the seed side fully', () => {
  const uvGeo = createHardEdgeTestBuffers(64);
  const size = 64;

  // Seed brush on Side A near the hard edge (u = 0.38, v = 0.5), radius large enough to easily reach Side B (u = 0.65)
  const unmasked = new Uint8ClampedArray(size * size * 4);
  applyCurvatureMaskedDabToRgba(unmasked, size, size, 0.38, 0.5, TEST_BRUSH, uvGeo, {
    enabled: false,
    sensitivity: 0.6,
    hardness: 3.5,
  });

  const masked = new Uint8ClampedArray(size * size * 4);
  const stats = applyCurvatureMaskedDabToRgba(masked, size, size, 0.38, 0.5, TEST_BRUSH, uvGeo, {
    enabled: true,
    sensitivity: 0.6,
    hardness: 3.5,
  });

  // Check sample on Side A (x = 24, y = 32) vs Side B across the hard edge (x = 40, y = 32)
  const sideA = (32 * size + 24) * 4;
  const sideB = (32 * size + 40) * 4;

  // Without masking, Side B receives heavy paint bleed
  assert.ok(unmasked[sideA + 3] > 200, 'Unmasked Side A should be painted');
  assert.ok(unmasked[sideB + 3] > 100, 'Unmasked Side B should receive bleed across the edge');

  // With Curvature-Aware Masking enabled, Side A is fully painted while Side B is completely protected!
  assert.ok(masked[sideA + 3] > 200, `Masked Side A should remain painted, got alpha ${masked[sideA + 3]}`);
  assert.equal(masked[sideB + 3], 0, `Masked Side B should have 0 bleed across hard edge, got alpha ${masked[sideB + 3]}`);
  assert.ok(stats.blockedPixels > 50, 'Expected substantial blocked pixels across hard edge');
});

test('Curvature-Aware Masking blocks bleeding across Part-ID boundaries even on smooth curvature', () => {
  const res = 32;
  const N = res * res;
  const uvGeo: UVGeometryBuffers = {
    res,
    P: new Float32Array(N * 3),
    N: new Float32Array(N * 3),
    curv: new Float32Array(N).fill(0),
    ao: new Float32Array(N).fill(1),
    partId: new Uint8Array(N),
    valMask: new Uint8Array(N).fill(1),
  };
  for (let y = 0; y < res; y++) {
    for (let x = 0; x < res; x++) {
      const idx = y * res + x;
      uvGeo.N[idx * 3 + 2] = 1;
      uvGeo.partId[idx] = x < 16 ? 0 : 1;
    }
  }

  const samePartWeight = computeCurvatureMaskWeight(uvGeo, 0.35, 0.5, 0.42, 0.5, {
    enabled: true,
    sensitivity: 0.5,
    hardness: 3.0,
  });
  const otherPartWeight = computeCurvatureMaskWeight(uvGeo, 0.35, 0.5, 0.65, 0.5, {
    enabled: true,
    sensitivity: 0.5,
    hardness: 3.0,
  });

  assert.equal(samePartWeight, 1.0);
  assert.equal(otherPartWeight, 0.0);
});

test('Curvature-Aware Masking sensitivity controls whether gentle folds block paint', () => {
  const res = 32;
  const N = res * res;
  const uvGeo: UVGeometryBuffers = {
    res,
    P: new Float32Array(N * 3),
    N: new Float32Array(N * 3),
    curv: new Float32Array(N).fill(0),
    ao: new Float32Array(N).fill(1),
    partId: new Uint8Array(N).fill(0),
    valMask: new Uint8Array(N).fill(1),
  };
  // Gentle 0.30 curvature crease at x = 16
  for (let y = 0; y < res; y++) {
    for (let x = 0; x < res; x++) {
      const idx = y * res + x;
      uvGeo.N[idx * 3 + 2] = 1;
      if (x === 16) uvGeo.curv[idx] = 0.32;
    }
  }

  const relaxed = computeCurvatureMaskWeight(uvGeo, 0.35, 0.5, 0.65, 0.5, {
    enabled: true,
    sensitivity: 0.2,
    hardness: 3.0,
  });
  const strict = computeCurvatureMaskWeight(uvGeo, 0.35, 0.5, 0.65, 0.5, {
    enabled: true,
    sensitivity: 0.85,
    hardness: 4.0,
  });

  assert.equal(relaxed, 1.0, 'Low sensitivity should allow paint over gentle 0.32 bevel');
  assert.ok(strict < 0.25, `High sensitivity should block gentle 0.32 fold, got ${strict}`);
});

test('Texture Channel Exclusion applies curvature masking selectively to Albedo/Metallic while bypassing Roughness/Normal', () => {
  const uvGeo = createHardEdgeTestBuffers(64);
  const size = 64;
  const albedo = new Uint8ClampedArray(size * size * 4);
  const roughness = new Uint8ClampedArray(size * size * 4);
  const metallic = new Uint8ClampedArray(size * size * 4);
  const normal = new Uint8ClampedArray(size * size * 4);

  const cfg = {
    enabled: true,
    sensitivity: 0.6,
    hardness: 3.5,
    channelExclusionEnabled: true,
    channels: {
      albedo: true,     // MASKED by curvature
      roughness: false, // EXCLUDED -> paints freely across hard edge
      metallic: true,   // MASKED by curvature
      normal: false,    // EXCLUDED -> paints freely across hard edge
    },
  };

  assert.equal(shouldMaskChannel(cfg, 'albedo'), true);
  assert.equal(shouldMaskChannel(cfg, 'roughness'), false);
  assert.equal(shouldMaskChannel(cfg, 'metallic'), true);
  assert.equal(shouldMaskChannel(cfg, 'normal'), false);

  const stats = applyChannelAwareBrushDabToBuffers(
    { albedo, roughness, metallic, normal },
    size,
    size,
    0.38,
    0.5,
    TEST_BRUSH,
    uvGeo,
    cfg,
    { roughness: 0.72, metallic: 0.85, normalStrength: 1.0 },
  );

  const sideA = (32 * size + 24) * 4;
  const sideB = (32 * size + 40) * 4;

  // All 4 channels paint Side A normally
  assert.ok(albedo[sideA + 3] > 200);
  assert.ok(roughness[sideA + 3] > 200);
  assert.ok(metallic[sideA + 3] > 200);
  assert.ok(normal[sideA + 3] > 200);

  // Side B across the 90-deg hard edge: Albedo & Metallic are BLOCKED (alpha === 0), while Roughness & Normal CROSS cleanly!
  assert.equal(albedo[sideB + 3], 0, 'Albedo should be blocked across hard edge when masked');
  assert.equal(metallic[sideB + 3], 0, 'Metallic should be blocked across hard edge when masked');
  assert.ok(roughness[sideB + 3] > 100, `Excluded Roughness should cross hard edge, got alpha ${roughness[sideB + 3]}`);
  assert.ok(normal[sideB + 3] > 100, `Excluded Normal should cross hard edge, got alpha ${normal[sideB + 3]}`);

  // Verify Roughness and Normal RGB values written properly
  assert.ok(Math.abs(roughness[sideB] - Math.round(0.72 * 255)) <= 2);
  assert.ok(normal[sideB + 2] > 170, 'Tangent normal Z should point outward (>170)');

  assert.ok(stats.albedo.blocked > 50);
  assert.ok(stats.metallic.blocked > 50);
  assert.equal(stats.roughness.blocked, 0);
  assert.equal(stats.normal.blocked, 0);
});

test('Disabling Texture Channel Exclusion enforces curvature masking on all 4 PBR channels even if individual channels were excluded', () => {
  const uvGeo = createHardEdgeTestBuffers(64);
  const size = 64;
  const albedo = new Uint8ClampedArray(size * size * 4);
  const roughness = new Uint8ClampedArray(size * size * 4);
  const metallic = new Uint8ClampedArray(size * size * 4);
  const normal = new Uint8ClampedArray(size * size * 4);

  const cfg = {
    enabled: true,
    sensitivity: 0.6,
    hardness: 3.5,
    channelExclusionEnabled: false,
    channels: {
      albedo: false,
      roughness: false,
      metallic: false,
      normal: false,
    },
  };

  assert.equal(shouldMaskChannel(cfg, 'albedo'), true);
  assert.equal(shouldMaskChannel(cfg, 'roughness'), true);
  assert.equal(shouldMaskChannel(cfg, 'metallic'), true);
  assert.equal(shouldMaskChannel(cfg, 'normal'), true);

  applyChannelAwareBrushDabToBuffers(
    { albedo, roughness, metallic, normal },
    size,
    size,
    0.38,
    0.5,
    TEST_BRUSH,
    uvGeo,
    cfg,
  );

  const sideB = (32 * size + 40) * 4;
  assert.equal(albedo[sideB + 3], 0);
  assert.equal(roughness[sideB + 3], 0);
  assert.equal(metallic[sideB + 3], 0);
  assert.equal(normal[sideB + 3], 0);
});
