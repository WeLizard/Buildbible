import assert from 'node:assert/strict';
import test from 'node:test';
import {
  computeCollisionFreeExplodeOffsets,
  computePartBounds,
  countExplodedAabbOverlaps,
  evaluateExplodeOffsets,
  extractPhysicalSubShells,
} from './explodeLayout';
import { createBuiltinModel } from './proceduralModels';

function makeBoxPositions(
  cx: number,
  cy: number,
  cz: number,
  sx: number,
  sy: number,
  sz: number,
  extraCornerVerts = 0,
): { positions: Float32Array } {
  const hx = sx * 0.5;
  const hy = sy * 0.5;
  const hz = sz * 0.5;
  const baseCorners = [
    cx - hx, cy - hy, cz - hz,
    cx + hx, cy - hy, cz - hz,
    cx - hx, cy + hy, cz - hz,
    cx + hx, cy + hy, cz - hz,
    cx - hx, cy - hy, cz + hz,
    cx + hx, cy - hy, cz + hz,
    cx - hx, cy + hy, cz + hz,
    cx + hx, cy + hy, cz + hz,
  ];
  for (let i = 0; i < extraCornerVerts; i++) {
    baseCorners.push(cx + hx, cy + hy, cz + hz);
  }
  return { positions: new Float32Array(baseCorners) };
}

test('2x2x2 touching cube grid explodes symmetrically into all 8 3D octants with zero overlaps', () => {
  const parts: { positions: Float32Array }[] = [];
  const signs: [number, number, number][] = [];
  for (const sx of [-1, 1]) {
    for (const sy of [-1, 1]) {
      for (const sz of [-1, 1]) {
        parts.push(makeBoxPositions(sx * 0.25, 0.5 + sy * 0.25, sz * 0.25, 0.5, 0.5, 0.5));
        signs.push([sx, sy, sz]);
      }
    }
  }

  const res = computeCollisionFreeExplodeOffsets(parts);
  assert.equal(res.remainingOverlaps, 0, 'Expected zero overlaps at full explode');

  // At every intermediate interpolation step t > 0, no cubes may collide
  for (const t of [0.25, 0.5, 0.75, 1.0]) {
    const ov = countExplodedAabbOverlaps(res.partBounds, res.offsets, t, 0, 1e-4);
    assert.equal(ov, 0, `Expected zero overlaps at t=${t}`);
  }

  // Check equal radial distance and exact sign symmetry across X, Y, Z relative to exploded center
  const avgY = res.offsets.reduce((acc, o) => acc + o[1], 0) / res.offsets.length;
  const refDx = Math.abs(res.offsets[0][0]);
  const refDy = Math.abs(res.offsets[0][1] - avgY);
  const refDz = Math.abs(res.offsets[0][2]);
  assert.ok(refDx > 0.1 && refDy > 0.1 && refDz > 0.1, 'All 3 axes should expand significantly');
  assert.ok(Math.abs(refDx - refDy) < 1e-3 && Math.abs(refDy - refDz) < 1e-3, 'Equal 3-axis expansion');

  for (let i = 0; i < parts.length; i++) {
    const [sx, sy, sz] = signs[i];
    const [ox, oy, oz] = res.offsets[i];
    assert.equal(Math.sign(ox), sx, `Cube ${i} must move along X sign ${sx}`);
    assert.equal(Math.sign(oy - avgY), sy, `Cube ${i} must move along Y sign ${sy}`);
    assert.equal(Math.sign(oz), sz, `Cube ${i} must move along Z sign ${sz}`);
    assert.ok(Math.abs(Math.abs(ox) - refDx) < 1e-3);
    assert.ok(Math.abs(Math.abs(oy - avgY) - refDy) < 1e-3);
    assert.ok(Math.abs(Math.abs(oz) - refDz) < 1e-3);
  }
});

test('vertical stack separates cleanly along Y (bottom moves down relative to middle) without clipping floor', () => {
  const parts = [
    makeBoxPositions(0, 0.15, 0, 0.4, 0.3, 0.4), // bottom
    makeBoxPositions(0, 0.45, 0, 0.4, 0.3, 0.4), // middle
    makeBoxPositions(0, 0.75, 0, 0.4, 0.3, 0.4), // top
  ];

  const res = computeCollisionFreeExplodeOffsets(parts);
  assert.equal(res.remainingOverlaps, 0);

  const yBottom = res.partBounds[0].center[1] + res.offsets[0][1];
  const yMiddle = res.partBounds[1].center[1] + res.offsets[1][1];
  const yTop = res.partBounds[2].center[1] + res.offsets[2][1];

  const gapLower = (yMiddle - 0.15) - (yBottom + 0.15);
  const gapUpper = (yTop - 0.15) - (yMiddle + 0.15);

  assert.ok(gapLower > 0.04, `Lower Y gap must be positive, got ${gapLower}`);
  assert.ok(gapUpper > 0.04, `Upper Y gap must be positive, got ${gapUpper}`);
  assert.ok(Math.abs(gapLower - gapUpper) < 1e-3, `Lower (${gapLower}) and upper (${gapUpper}) gaps must match`);

  // No part sinks below floor (y = 0) at any interpolation step
  for (const t of [0, 0.5, 1.0]) {
    const scaled = evaluateExplodeOffsets(res.offsets, t);
    for (let i = 0; i < parts.length; i++) {
      const minY = res.partBounds[i].min[1] + scaled[i][1];
      assert.ok(minY >= -1e-4, `Part ${i} sank below floor at t=${t}: minY=${minY}`);
    }
  }
});

test('symmetric boots with overlapping straps preserve exact mirror symmetry and resolve all collisions', () => {
  const parts = [
    makeBoxPositions(-0.30, 0.20, 0.00, 0.22, 0.40, 0.32), // left boot
    makeBoxPositions(+0.30, 0.20, 0.00, 0.22, 0.40, 0.32), // right boot
    makeBoxPositions(-0.30, 0.24, 0.04, 0.24, 0.08, 0.28), // left strap wrapping left boot
    makeBoxPositions(+0.30, 0.24, 0.04, 0.24, 0.08, 0.28), // right strap wrapping right boot
    makeBoxPositions(0.00, 0.90, 0.00, 0.44, 0.60, 0.26), // torso above
  ];

  const res = computeCollisionFreeExplodeOffsets(parts);
  assert.equal(res.remainingOverlaps, 0, 'All boot/strap/torso AABBs must separate completely');

  // Exact mirror symmetry between left boot (0) & right boot (1)
  assert.ok(Math.abs(res.offsets[0][0] + res.offsets[1][0]) < 1e-4, 'Boot X offsets must be mirror opposites');
  assert.ok(Math.abs(res.offsets[0][1] - res.offsets[1][1]) < 1e-4, 'Boot Y offsets must match');
  assert.ok(Math.abs(res.offsets[0][2] - res.offsets[1][2]) < 1e-4, 'Boot Z offsets must match');

  // Exact mirror symmetry between left strap (2) & right strap (3)
  assert.ok(Math.abs(res.offsets[2][0] + res.offsets[3][0]) < 1e-4, 'Strap X offsets must be mirror opposites');
  assert.ok(Math.abs(res.offsets[2][1] - res.offsets[3][1]) < 1e-4, 'Strap Y offsets must match');
  assert.ok(Math.abs(res.offsets[2][2] - res.offsets[3][2]) < 1e-4, 'Strap Z offsets must match');

  // Left boot goes -X, right boot goes +X, torso stays centered on X
  assert.ok(res.offsets[0][0] < -0.05);
  assert.ok(res.offsets[1][0] > 0.05);
  assert.ok(Math.abs(res.offsets[4][0]) < 1e-4);
});

test('concentric nested shells sharing the exact same center separate with zero overlaps', () => {
  const parts = [
    makeBoxPositions(0, 0.6, 0, 0.50, 0.50, 0.50),
    makeBoxPositions(0, 0.6, 0, 0.36, 0.36, 0.36),
    makeBoxPositions(0, 0.6, 0, 0.24, 0.24, 0.24),
    makeBoxPositions(0, 0.6, 0, 0.14, 0.14, 0.14),
  ];

  const res = computeCollisionFreeExplodeOffsets(parts);
  assert.equal(res.remainingOverlaps, 0, 'Concentric nested parts must resolve to zero overlaps');
});

test('vertex density skew does not bias part AABB center or explode direction', () => {
  const parts = [
    makeBoxPositions(-0.4, 0.5, 0, 0.3, 0.3, 0.3, 120), // heavily skewed vertex density in +corner
    makeBoxPositions(+0.4, 0.5, 0, 0.3, 0.3, 0.3, 0),
  ];

  const bounds = computePartBounds(parts);
  assert.ok(Math.abs(bounds[0].center[0] - -0.4) < 1e-5);
  assert.ok(Math.abs(bounds[1].center[0] - 0.4) < 1e-5);

  const res = computeCollisionFreeExplodeOffsets(parts);
  assert.ok(Math.abs(res.offsets[0][0] + res.offsets[1][0]) < 1e-5);
  assert.ok(Math.abs(res.offsets[0][1] - res.offsets[1][1]) < 1e-5);
  assert.ok(Math.abs(res.offsets[0][2] - res.offsets[1][2]) < 1e-5);
});

test('single-part mesh stays stationary at origin', () => {
  const res = computeCollisionFreeExplodeOffsets([makeBoxPositions(0.2, 0.8, -0.1, 0.6, 0.6, 0.6)]);
  assert.deepEqual(res.offsets, [[0, 0, 0]]);
  assert.equal(res.remainingOverlaps, 0);
});

test('real multi-part assemblies (mech-valve, street-sneaker, cybercat-visor) explode with zero AABB collisions', () => {
  for (const id of ['mech-valve', 'street-sneaker', 'cybercat-visor'] as const) {
    const model = createBuiltinModel(id);
    const res = computeCollisionFreeExplodeOffsets(model.parts);
    assert.equal(res.remainingOverlaps, 0, `${id} must have zero exploded overlaps`);
    for (let i = 0; i < model.parts.length; i++) {
      const minY = res.partBounds[i].min[1] + res.offsets[i][1];
      assert.ok(minY >= -1e-3, `${id} part ${i} must stay above floor (minY=${minY})`);
    }
  }
});

test('extractPhysicalSubShells separates merged disconnected shells without tearing UV seams', () => {
  // Two disconnected quads sharing duplicated seam vertices within each shell
  const positions = new Float32Array([
    // Shell A (left, x = -0.5) — 2 triangles with duplicated shared edge vertices (simulating UV seam)
    -0.6, 0.2, 0.0,  -0.4, 0.2, 0.0,  -0.4, 0.4, 0.0,
    -0.6, 0.2, 0.0,  -0.4, 0.4, 0.0,  -0.6, 0.4, 0.0,
    // Shell B (right, x = +0.5) — 2 triangles with duplicated shared edge vertices
     0.4, 0.2, 0.0,   0.6, 0.2, 0.0,   0.6, 0.4, 0.0,
     0.4, 0.2, 0.0,   0.6, 0.4, 0.0,   0.4, 0.4, 0.0,
  ]);
  const normals = new Float32Array(positions.length);
  const uvs = new Float32Array((positions.length / 3) * 2);
  const indices = new Uint32Array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);

  const shells = extractPhysicalSubShells({
    id: 'merged',
    name: 'Merged',
    partIndex: 0,
    positions,
    normals,
    uvs,
    originalUvs: new Float32Array(uvs),
    indices,
    defaultColor: '#ffffff',
    defaultRoughness: 0.5,
    defaultMetalness: 0,
  });

  assert.ok(shells !== null, 'Should detect 2 physical shells');
  assert.equal(shells!.length, 2, 'Must keep UV-seam triangles welded into 2 solid shells');

  const res = computeCollisionFreeExplodeOffsets(shells!);
  assert.equal(res.remainingOverlaps, 0);
  assert.ok(Math.abs(res.offsets[0][0] + res.offsets[1][0]) < 1e-4, 'Shells must explode symmetrically along X');
});
