import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { DEFAULT_UV_SETTINGS } from './presets';
import { createBuiltinModel } from './proceduralModels';
import { unwrapMeshBundle } from './uvUnwrapper';
import { computeTopologyHash, validateUVs } from './uvValidator';

describe('UV Unwrapping & Validation Engine', () => {
  it('produces valid grounded composite models with deterministic topology hashes', () => {
    const sneaker = createBuiltinModel('street-sneaker');
    assert.ok(sneaker.parts.length >= 7, 'Expected composite sneaker with >= 7 parts');
    assert.ok(sneaker.totalTriangles > 400, 'Expected substantial triangle count');
    assert.ok(Math.abs(sneaker.boundsMin[1]) < 1e-3, 'Expected model grounded at y = 0');

    const h1 = computeTopologyHash(sneaker.parts);
    const h2 = computeTopologyHash(sneaker.parts);
    assert.equal(h1, h2);
    assert.equal(h1, sneaker.topologyHash);
  });

  it('validates canonical UVs with full coverage and non-zero occupancy', () => {
    const visor = createBuiltinModel('cybercat-visor');
    const report = validateUVs(visor, visor.topologyHash);

    assert.equal(report.topologyPreserved, true);
    assert.equal(report.uvCoverageComplete, true);
    assert.equal(report.validUvTriangles, report.totalTriangles);
    assert.ok(report.occupancyFullTilePct > 15, `Expected occupancy > 15%, got ${report.occupancyFullTilePct}`);
    assert.ok(report.islandCount >= visor.parts.length);
  });

  it('re-unwraps via smart-angle and box-triplanar while preserving UV bounds [0, 1]', () => {
    const valve = createBuiltinModel('mech-valve');
    const smart = unwrapMeshBundle(valve, {
      ...DEFAULT_UV_SETTINGS,
      method: 'smart-angle',
      angleLimitDeg: 55,
      canonicalMode: false,
    });
    const smartReport = validateUVs(smart);
    assert.equal(smartReport.uvCoverageComplete, true);
    assert.ok(smartReport.islandCount >= 1);
    assert.ok(smartReport.occupancyFullTilePct > 10);

    for (const part of smart.parts) {
      for (let i = 0; i < part.uvs.length; i++) {
        assert.ok(part.uvs[i] >= -1e-4 && part.uvs[i] <= 1.0001, `UV out of range: ${part.uvs[i]}`);
      }
    }

    const box = unwrapMeshBundle(valve, {
      ...DEFAULT_UV_SETTINGS,
      method: 'box-triplanar',
      canonicalMode: false,
    });
    const boxReport = validateUVs(box);
    assert.equal(boxReport.uvCoverageComplete, true);
    assert.ok(boxReport.anisotropyMedian >= 1.0);
  });

  it('detects flipped UV triangles and topology mismatch in validation gate', () => {
    const valve = createBuiltinModel('mech-valve');
    const mutated = {
      ...valve,
      parts: valve.parts.map((part, idx) => {
        if (idx !== 0) return part;
        const flippedUvs = new Float32Array(part.uvs);
        // Flip U coordinate to invert UV winding on part 0
        for (let i = 0; i < flippedUvs.length; i += 2) {
          flippedUvs[i] = 1 - flippedUvs[i];
        }
        return { ...part, uvs: flippedUvs };
      }),
    };

    const report = validateUVs(mutated, 'WRONG_HASH_0000');
    assert.equal(report.topologyPreserved, false);
    assert.ok(report.flippedTriangles > 0, 'Expected flipped UV triangles to be detected');
    assert.equal(report.status, 'fail');
  });

  it('splits UV seam vertices on smart-angle unwrap (no cross-atlas spaghetti even if canonicalMode=true) and restores original GLB UVs losslessly', () => {
    const valve = createBuiltinModel('mech-valve');
    const origVertCount = valve.parts[0].positions.length;
    const origUvSample = Array.from(valve.parts[0].uvs.slice(0, 12));

    // Even if canonicalMode is accidentally set to true, smart-angle MUST split seam vertices
    // so no single triangle stretches across distant UV islands (> 0.45 UV edge span)
    const unwrapped = unwrapMeshBundle(valve, {
      ...DEFAULT_UV_SETTINGS,
      method: 'smart-angle',
      angleLimitDeg: 45,
      canonicalMode: true,
    });
    assert.ok(unwrapped.originalPartsSnapshot, 'Expected originalPartsSnapshot to be preserved');

    let stretchedTris = 0;
    for (const part of unwrapped.parts) {
      for (let i = 0; i < part.indices.length; i += 3) {
        const a = part.indices[i];
        const b = part.indices[i + 1];
        const c = part.indices[i + 2];
        const d1 = Math.hypot(part.uvs[b * 2] - part.uvs[a * 2], part.uvs[b * 2 + 1] - part.uvs[a * 2 + 1]);
        const d2 = Math.hypot(part.uvs[c * 2] - part.uvs[b * 2], part.uvs[c * 2 + 1] - part.uvs[b * 2 + 1]);
        const d3 = Math.hypot(part.uvs[a * 2] - part.uvs[c * 2], part.uvs[a * 2 + 1] - part.uvs[c * 2 + 1]);
        if (Math.max(d1, d2, d3) > 0.55) stretchedTris++;
      }
    }
    assert.equal(stretchedTris, 0, `Found ${stretchedTris} cross-atlas stretched spaghetti triangles!`);

    // Restoring via method='canonical' must restore exact original geometry & authored UVs
    const restored = unwrapMeshBundle(unwrapped, {
      ...DEFAULT_UV_SETTINGS,
      method: 'canonical',
      canonicalMode: false,
    });
    assert.equal(restored.parts[0].positions.length, origVertCount);
    assert.deepEqual(Array.from(restored.parts[0].uvs.slice(0, 12)), origUvSample);
    assert.equal(restored.topologyHash, valve.topologyHash);
  });

  it('separates UV islands by the configured islandPaddingPx to prevent mipmap texture bleeding', () => {
    const valve = createBuiltinModel('mech-valve');

    const tight = unwrapMeshBundle(valve, {
      ...DEFAULT_UV_SETTINGS,
      method: 'smart-angle',
      angleLimitDeg: 50,
      islandPaddingPx: 2,
      islandMarginPx: 2,
      paddingAtlasRes: 1024,
      canonicalMode: false,
    });
    const padded = unwrapMeshBundle(valve, {
      ...DEFAULT_UV_SETTINGS,
      method: 'smart-angle',
      angleLimitDeg: 50,
      islandPaddingPx: 24,
      islandMarginPx: 24,
      paddingAtlasRes: 1024,
      canonicalMode: false,
    });

    const tightReport = validateUVs(tight, undefined, 1024);
    const paddedReport = validateUVs(padded, undefined, 1024);

    assert.equal(tightReport.uvCoverageComplete, true);
    assert.equal(paddedReport.uvCoverageComplete, true);
    assert.equal(paddedReport.flippedTriangles, 0);
    assert.ok(
      paddedReport.minGapEstimatePx > tightReport.minGapEstimatePx,
      `Expected 24px padding gap (${paddedReport.minGapEstimatePx}px) > 2px padding gap (${tightReport.minGapEstimatePx}px)`,
    );
    assert.ok(
      paddedReport.minGapEstimatePx >= 18,
      `Expected >= 18px measured island separation for 24px padding at 1024px, got ${paddedReport.minGapEstimatePx}px`,
    );
    assert.ok(
      paddedReport.occupancyFullTilePct < tightReport.occupancyFullTilePct,
      'Larger island padding should reserve more gutter space around islands',
    );
  });

  it('splits back-seam triangles on cylindrical-organic unwrap without cross-atlas stretching', () => {
    const valve = createBuiltinModel('mech-valve');
    const cyl = unwrapMeshBundle(valve, {
      ...DEFAULT_UV_SETTINGS,
      method: 'cylindrical-organic',
      canonicalMode: false,
    });
    const report = validateUVs(cyl);
    assert.equal(report.uvCoverageComplete, true);

    let stretchedSeamTris = 0;
    for (const part of cyl.parts) {
      for (let i = 0; i < part.indices.length; i += 3) {
        const a = part.indices[i];
        const b = part.indices[i + 1];
        const c = part.indices[i + 2];
        const d1 = Math.hypot(part.uvs[b * 2] - part.uvs[a * 2], part.uvs[b * 2 + 1] - part.uvs[a * 2 + 1]);
        const d2 = Math.hypot(part.uvs[c * 2] - part.uvs[b * 2], part.uvs[c * 2 + 1] - part.uvs[b * 2 + 1]);
        const d3 = Math.hypot(part.uvs[a * 2] - part.uvs[c * 2], part.uvs[a * 2 + 1] - part.uvs[c * 2 + 1]);
        if (Math.max(d1, d2, d3) > 0.55) stretchedSeamTris++;
      }
    }
    assert.equal(stretchedSeamTris, 0, `Found ${stretchedSeamTris} seam-wrapping triangles in cylindrical-organic unwrap`);
  });

  it('restricts unwrapMeshBundle to partFilterIndices so inactive multi-material slots keep intact UVs', () => {
    const sneaker = createBuiltinModel('street-sneaker');
    assert.ok(sneaker.parts.length >= 3);
    const untouchedPart1Uvs = Array.from(sneaker.parts[1].uvs);
    const untouchedPart2Uvs = Array.from(sneaker.parts[2].uvs);

    const partial = unwrapMeshBundle(
      sneaker,
      {
        ...DEFAULT_UV_SETTINGS,
        method: 'box-triplanar',
        canonicalMode: false,
      },
      [0],
    );

    assert.deepEqual(Array.from(partial.parts[1].uvs), untouchedPart1Uvs);
    assert.deepEqual(Array.from(partial.parts[2].uvs), untouchedPart2Uvs);
  });

  it('warns instead of failing when mirrored/symmetric UV islands exist with intact topology', () => {
    const valve = createBuiltinModel('mech-valve');
    const mirrored = {
      ...valve,
      parts: valve.parts.map((part, idx) => {
        if (idx !== 0) return part;
        const flippedUvs = new Float32Array(part.uvs);
        for (let i = 0; i < flippedUvs.length; i += 2) {
          flippedUvs[i] = 1 - flippedUvs[i];
        }
        return { ...part, uvs: flippedUvs };
      }),
    };

    const report = validateUVs(mirrored, mirrored.topologyHash);
    assert.equal(report.topologyPreserved, true);
    assert.ok(report.flippedTriangles > 0);
    assert.equal(report.status, 'warn');
  });
});
