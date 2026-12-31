import assert from 'node:assert/strict';
import test from 'node:test';
import type { MeshBundle } from '../types/studio';
import type { UVGeometryBuffers } from './proPbrPainter';
import {
  ANOMALY_BIT_CURV_UQ_FOLD,
  ANOMALY_BIT_NON_MANIFOLD,
  ANOMALY_BIT_SELF_INTERSECT,
  ANOMALY_BIT_UV_STRETCH,
  analyzeSurfaceAnomalies,
  renderSurfaceAnomalyRgba,
} from './surfaceAnomaly';

function makeBundle(
  parts: (Omit<MeshBundle['parts'][number], 'id' | 'partIndex' | 'originalUvs'> & {
    id?: string;
    partIndex?: number;
    originalUvs?: Float32Array;
  })[],
): MeshBundle {
  const normalized: MeshBundle['parts'] = parts.map((p, idx) => ({
    ...p,
    id: p.id ?? `part-${idx}`,
    partIndex: p.partIndex ?? idx,
    originalUvs: p.originalUvs ?? new Float32Array(p.uvs),
  }));
  let totalVertices = 0;
  let totalTriangles = 0;
  for (const p of normalized) {
    totalVertices += p.positions.length / 3;
    totalTriangles += p.indices.length / 3;
  }
  return {
    id: 'test-anomaly',
    name: 'Test Anomaly Mesh',
    source: 'uploaded',
    parts: normalized,
    totalVertices,
    totalTriangles,
    boundsMin: [-1, 0, -1],
    boundsMax: [1, 2, 1],
    topologyHash: '0000000000000000',
    hasEmbeddedUvs: true,
  };
}

function makeFlatCleanQuad(): MeshBundle {
  return makeBundle([
    {
      name: 'clean-quad',
      positions: new Float32Array([
        0, 0, 0,
        1, 0, 0,
        1, 1, 0,
        0, 1, 0,
      ]),
      normals: new Float32Array([
        0, 0, 1,
        0, 0, 1,
        0, 0, 1,
        0, 0, 1,
      ]),
      uvs: new Float32Array([
        0.1, 0.1,
        0.9, 0.1,
        0.9, 0.9,
        0.1, 0.9,
      ]),
      indices: new Uint32Array([0, 1, 2, 0, 2, 3]),
      defaultColor: '#888888',
      defaultRoughness: 0.5,
      defaultMetalness: 0.0,
    },
  ]);
}

test('Surface Anomaly reports clean status on a manifold 1:1 UV quad with zero anomalies', () => {
  const bundle = makeFlatCleanQuad();
  const res = analyzeSurfaceAnomalies(bundle, null, null, { stretchThreshold: 2.0, res: 64 });
  assert.equal(res.report.status, 'clean');
  assert.equal(res.report.nonManifoldEdges, 0);
  assert.equal(res.report.nonManifoldWindingEdges, 0);
  assert.equal(res.report.selfIntersectingPairs, 0);
  assert.equal(res.report.selfIntersectionScanCapped, false);
  assert.equal(res.report.stretchedTriangles, 0);
  assert.equal(res.report.hotspots.length, 0);
});

test('Surface Anomaly detects non-manifold edges (>2 triangles sharing an edge)', () => {
  // Three triangles sharing edge (0,0,0)-(1,0,0) -> classic non-manifold fin!
  const bundle = makeBundle([
    {
      name: 'non-manifold-fin',
      positions: new Float32Array([
        0, 0, 0,
        1, 0, 0,
        0.5, 1, 0,
        0.5, -1, 0,
        0.5, 0, 1,
      ]),
      normals: new Float32Array(5 * 3).fill(0),
      uvs: new Float32Array([
        0.1, 0.5,
        0.9, 0.5,
        0.5, 0.9,
        0.5, 0.1,
        0.5, 0.75,
      ]),
      indices: new Uint32Array([
        0, 1, 2,
        1, 0, 3,
        0, 1, 4,
      ]),
      defaultColor: '#888888',
      defaultRoughness: 0.5,
      defaultMetalness: 0.0,
    },
  ]);

  const res = analyzeSurfaceAnomalies(bundle, null, null, { stretchThreshold: 2.0, res: 64 });
  assert.equal(res.report.status, 'critical');
  assert.ok(res.report.nonManifoldEdges >= 1, `Expected nonManifoldEdges >= 1, got ${res.report.nonManifoldEdges}`);
  assert.equal(res.report.nonManifoldTriangles, 3);
  assert.ok(res.flagMask.some((m) => (m & ANOMALY_BIT_NON_MANIFOLD) !== 0));
  assert.ok(res.report.hotspots.some((h) => h.category === 'non-manifold'));
});

test('Surface Anomaly detects exact 3D self-intersecting triangles via Moller intersection test', () => {
  // Triangle A lies in XY plane (z = 0); Triangle B slices straight through it in XZ plane (y = 0.35)
  const bundle = makeBundle([
    {
      name: 'intersecting-tris',
      positions: new Float32Array([
        // Tri A (XY plane)
        0, 0, 0,
        1, 0, 0,
        0.5, 1, 0,
        // Tri B (pierces through Tri A at z=0, y=0.35)
        0.2, 0.35, -0.5,
        0.8, 0.35, -0.5,
        0.5, 0.35, 0.6,
      ]),
      normals: new Float32Array(6 * 3).fill(0),
      uvs: new Float32Array([
        0.05, 0.05,
        0.45, 0.05,
        0.25, 0.45,
        0.55, 0.55,
        0.95, 0.55,
        0.75, 0.95,
      ]),
      indices: new Uint32Array([0, 1, 2, 3, 4, 5]),
      defaultColor: '#888888',
      defaultRoughness: 0.5,
      defaultMetalness: 0.0,
    },
  ]);

  const res = analyzeSurfaceAnomalies(bundle, null, null, { stretchThreshold: 2.0, res: 64 });
  assert.equal(res.report.status, 'critical');
  assert.equal(res.report.selfIntersectingPairs, 1);
  assert.equal(res.report.selfIntersectingTriangles, 2);
  assert.ok(res.flagMask.some((m) => (m & ANOMALY_BIT_SELF_INTERSECT) !== 0));
  assert.ok(res.report.hotspots.some((h) => h.category === 'self-intersect'));
});

test('Surface Anomaly flags UV texels stretched beyond the 2.0 threshold and respects threshold changes', () => {
  // 1x1 square in 3D, mapped to a severely anisotropic 0.8 x 0.2 UV strip (4.0x anisotropy!)
  const bundle = makeBundle([
    {
      name: 'stretched-quad',
      positions: new Float32Array([
        0, 0, 0,
        1, 0, 0,
        1, 1, 0,
        0, 1, 0,
      ]),
      normals: new Float32Array([0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1]),
      uvs: new Float32Array([
        0.1, 0.4,
        0.9, 0.4,
        0.9, 0.6,
        0.1, 0.6,
      ]),
      indices: new Uint32Array([0, 1, 2, 0, 2, 3]),
      defaultColor: '#888888',
      defaultRoughness: 0.5,
      defaultMetalness: 0.0,
    },
  ]);

  const at2 = analyzeSurfaceAnomalies(bundle, null, null, { stretchThreshold: 2.0, res: 64 });
  assert.equal(at2.report.stretchedTriangles, 2);
  assert.ok(at2.report.maxUvStretch >= 3.9, `Expected stretch ~4.0, got ${at2.report.maxUvStretch}`);
  assert.ok(at2.flagMask.some((m) => (m & ANOMALY_BIT_UV_STRETCH) !== 0));

  // Raising threshold to 5.0 should clear the 4.0x stretched triangles
  const at5 = analyzeSurfaceAnomalies(bundle, null, null, { stretchThreshold: 5.0, res: 64 });
  assert.equal(at5.report.stretchedTriangles, 0);
});

test('Surface Anomaly fuses existing curvature & NI-Tex uncertainty buffers to detect pinch folds and updates RGBA with filters', () => {
  const bundle = makeFlatCleanQuad();
  const res = 32;
  const N = res * res;
  const uvGeo: UVGeometryBuffers = {
    res,
    P: new Float32Array(N * 3),
    N: new Float32Array(N * 3),
    curv: new Float32Array(N),
    ao: new Float32Array(N).fill(1),
    partId: new Uint8Array(N).fill(0),
    valMask: new Uint8Array(N).fill(1),
  };
  const uq = new Float32Array(N).fill(0.1);

  // Inject a high-curvature + high-uncertainty pinch fold patch in the center
  for (let y = 10; y < 22; y++) {
    for (let x = 10; x < 22; x++) {
      const idx = y * res + x;
      uvGeo.curv[idx] = 0.88;
      uq[idx] = 0.85;
    }
  }

  const analysis = analyzeSurfaceAnomalies(bundle, uvGeo, uq, { stretchThreshold: 2.0, res });
  assert.equal(analysis.report.uncertaintySource, 'nitex-uq');
  assert.ok(analysis.report.curvUqFoldTexels >= 100);
  assert.ok(analysis.flagMask.some((m) => (m & ANOMALY_BIT_CURV_UQ_FOLD) !== 0));

  // Verify filter toggles visibly change the rendered RGBA output
  const centerIdx4 = (16 * res + 16) * 4;
  assert.ok(analysis.rgba[centerIdx4 + 2] > 180, 'Expected cyan highlight when showCurvUqFolds=true');

  const filteredRgba = renderSurfaceAnomalyRgba(analysis, 2.0, {
    showNonManifold: true,
    showSelfIntersecting: true,
    showUvStretch: true,
    showCurvUqFolds: false,
  });
  assert.ok(filteredRgba[centerIdx4 + 2] < 100, 'Expected neutral slate when showCurvUqFolds=false');
});
