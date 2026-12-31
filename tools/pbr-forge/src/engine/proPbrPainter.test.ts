import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { DEFAULT_DECAL_CONFIG } from './presets';
import { createBuiltinModel } from './proceduralModels';
import {
  alignTextureToCreasesAndEdges,
  applyBilateralPostFilter,
  blend3DUVSeams,
  buildCameraRigSpecs,
  buildMacroCapsuleCameraSpecs,
  buildUnifiedGeometry,
  cleanGhostBleedAndOcclusion,
  computeUraCleanMask,
  computeVertexCurvature,
  computeVertexMeshAO,
  DEFAULT_PROPBR_FLAGS,
  detectTopBlindZones,
  dilateScalarUVPadding,
  fibonacciSphereDirections,
  flattenLocalLightingChromaSafe,
  flattenMaterialLightingLab,
  geodesicBarrierUVInpaint,
  type OrthoCameraView,
  planActiveCameraSet,
  projectPerTexelMultibandAndUQ,
  projectPlanarDecal,
  rasterizeFlatFaceNormalY,
  rasterizeUVGeometry,
  runProPBRPipeline,
  synthesizeDualScaleNormal,
  type UVGeometryBuffers,
} from './proPbrPainter';

describe('ProPBRPainter v4.1 Algorithms', () => {
  it('computes bounded vertex curvature and 3D Mesh AO on multi-part geometry', () => {
    const bundle = createBuiltinModel('mech-valve');
    const geo = buildUnifiedGeometry(bundle);

    const curv = computeVertexCurvature(geo.verts, geo.vnorm, geo.tris);
    assert.equal(curv.length, geo.verts.length / 3);
    let hasNonZeroCurv = false;
    for (let i = 0; i < curv.length; i++) {
      assert.ok(curv[i] >= -1.001 && curv[i] <= 1.001, `Curvature out of [-1, 1]: ${curv[i]}`);
      if (Math.abs(curv[i]) > 0.05) hasNonZeroCurv = true;
    }
    assert.ok(hasNonZeroCurv, 'Expected non-trivial geometric curvature');

    const ao = computeVertexMeshAO(geo.verts, geo.vnorm, geo.tris);
    assert.equal(ao.length, geo.verts.length / 3);
    let minAo = 1;
    let maxAo = 0;
    for (let i = 0; i < ao.length; i++) {
      minAo = Math.min(minAo, ao[i]);
      maxAo = Math.max(maxAo, ao[i]);
    }
    assert.ok(minAo >= 0.15 && maxAo <= 1.0, `AO range unexpected: [${minAo}, ${maxAo}]`);
  });

  it('culls Z-cliff silhouette borders via MVPaint URA mask', () => {
    const size = 16;
    const zbuf = new Float32Array(size * size).fill(0);
    const cmask = new Uint8Array(size * size).fill(255);
    // Create a sharp Z-cliff across x = 8
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        zbuf[y * size + x] = x < 8 ? 0.1 : 0.9;
      }
    }
    const clean = computeUraCleanMask(zbuf, cmask, size, 0.045, 2);
    // Pixels right along the depth cliff (x=7, x=8) must be culled (0)
    assert.equal(clean[8 * size + 7], 0);
    assert.equal(clean[8 * size + 8], 0);
    // Deep interior pixel away from cliff must remain valid (1)
    assert.equal(clean[8 * size + 3], 1);
  });

  it('runs end-to-end ProPBRPainter pipeline in 5-view legacy rig and 8-cam-uniform v4.1 rig', () => {
    const bundle = createBuiltinModel('street-sneaker');

    const out5 = runProPBRPipeline(
      bundle,
      {
        ...DEFAULT_PROPBR_FLAGS,
        pipelineMode: 'generate-multiview',
        cameraRig: '5-view',
        useActiveScanner: false,
        geodesicIters: 12,
      },
      'neutral-studio',
      DEFAULT_DECAL_CONFIG,
      128,
      96,
    );
    assert.equal(out5.report.views.length, 5);
    assert.equal(out5.report.cameraRig, '5-view');

    const out8 = runProPBRPipeline(
      bundle,
      {
        ...DEFAULT_PROPBR_FLAGS,
        pipelineMode: 'generate-multiview',
        cameraRig: '8-cam-uniform',
        useActiveScanner: true,
        activeScannerMaxCams: 3,
        useFlatNormalRimClean: true,
        useLabMaterialDelight: true,
        geodesicIters: 12,
      },
      'hard-surface-metal',
      DEFAULT_DECAL_CONFIG,
      128,
      96,
    );

    const expectedLen = 128 * 128 * 4;
    assert.equal(out8.baseColorRgba.length, expectedLen);
    assert.equal(out8.normalRgba.length, expectedLen);
    assert.equal(out8.roughnessRgba.length, expectedLen);
    assert.equal(out8.metallicRgba.length, expectedLen);
    assert.equal(out8.aoRgba.length, expectedLen);
    assert.equal(out8.uncertaintyRgba.length, expectedLen);
    assert.equal(out8.curvatureRgba.length, expectedLen);

    assert.ok(out8.report.totalValidTexels > 1000);
    assert.ok(out8.report.uraCoveragePct > 10);
    const expectedExtraScans = Math.max(0, out8.report.activeScannerLog.length - 1);
    assert.equal(
      out8.report.views.length,
      9 + expectedExtraScans,
      'Active 3D-Scanner must actually render and project every planned extra Fibonacci camera',
    );
    assert.equal(out8.report.cameraRig, '8-cam-uniform');
    assert.ok(out8.report.activeScannerLog.length >= 1, 'Expected Active 3D-Scanner telemetry');
    assert.ok(
      out8.report.delightStdAfter <= out8.report.delightStdBefore + 0.01,
      `Expected Lab delighting not to amplify luminance spread: ${out8.report.delightStdBefore} -> ${out8.report.delightStdAfter}`,
    );

    // Check dual-scale normal has positive Z hemisphere (> 128)
    let positiveZCount = 0;
    for (let i = 0; i < 128 * 128; i++) {
      if (out8.normalRgba[i * 4 + 2] >= 128) positiveZCount++;
    }
    assert.ok(positiveZCount > 128 * 128 * 0.95);
  });

  it('plans active camera viewpoints over a Fibonacci sphere to raise surface coverage (v4.0)', () => {
    const dirs = fibonacciSphereDirections(32, -0.2, 0.99);
    assert.ok(dirs.length >= 16);
    for (const d of dirs) {
      const len = Math.hypot(d[0], d[1], d[2]);
      assert.ok(Math.abs(len - 1) < 1e-4, `Expected unit direction, got len=${len}`);
      assert.ok(d[1] >= -0.201 && d[1] <= 0.991);
    }

    const bundle = createBuiltinModel('mech-valve');
    const geo = buildUnifiedGeometry(bundle);
    const curv = computeVertexCurvature(geo.verts, geo.vnorm, geo.tris);
    const ao = computeVertexMeshAO(geo.verts, geo.vnorm, geo.tris);
    const uvGeo = rasterizeUVGeometry(geo, curv, ao, 64);

    const validP: number[] = [];
    const validN: number[] = [];
    for (let i = 0; i < uvGeo.valMask.length; i++) {
      if (!uvGeo.valMask[i]) continue;
      validP.push(uvGeo.P[i * 3], uvGeo.P[i * 3 + 1], uvGeo.P[i * 3 + 2]);
      validN.push(uvGeo.N[i * 3], uvGeo.N[i * 3 + 1], uvGeo.N[i * 3 + 2]);
    }

    const ctr: [number, number, number] = [
      0.5 * (bundle.boundsMin[0] + bundle.boundsMax[0]),
      0.5 * (bundle.boundsMin[1] + bundle.boundsMax[1]),
      0.5 * (bundle.boundsMin[2] + bundle.boundsMax[2]),
    ];
    const span = Math.max(
      bundle.boundsMax[0] - bundle.boundsMin[0],
      bundle.boundsMax[1] - bundle.boundsMin[1],
      bundle.boundsMax[2] - bundle.boundsMin[2],
    ) * 1.2;

    // Starting from 0 existing views, greedy set cover must pick cameras and raise coverage monotonically
    const plan = planActiveCameraSet(
      geo,
      new Float32Array(validP),
      new Float32Array(validN),
      ctr,
      span,
      [],
      { nCandidates: 24, maxExtraCams: 3, targetCoverage: 0.9, scanRes: 64 },
    );
    assert.ok(plan.selectedDirs.length >= 1, 'Expected Active 3D-Scanner to select at least 1 camera');
    assert.ok(plan.log.length >= 2);
    assert.ok(
      plan.log[plan.log.length - 1].coveragePct > plan.log[0].coveragePct,
      'Expected monotonic coverage increase',
    );
  });

  it('rasterizes flat face normal Y and flattens low-frequency CIELAB shading gradients (v4.1)', () => {
    const bundle = createBuiltinModel('cybercat-visor');
    const geo = buildUnifiedGeometry(bundle);
    const curv = computeVertexCurvature(geo.verts, geo.vnorm, geo.tris);
    const ao = computeVertexMeshAO(geo.verts, geo.vnorm, geo.tris);
    const uvGeo = rasterizeUVGeometry(geo, curv, ao, 64);

    const fnY = rasterizeFlatFaceNormalY(geo, 64);
    assert.equal(fnY.length, 64 * 64);
    let hasPositiveY = false;
    for (let i = 0; i < fnY.length; i++) {
      assert.ok(fnY[i] >= -1.001 && fnY[i] <= 1.001);
      if (fnY[i] > 0.6) hasPositiveY = true;
    }
    assert.ok(hasPositiveY, 'Expected upward-facing horizontal surfaces with flat normal Y > 0.6');

    // Synthesize a strong horizontal brightness gradient + fine checkerboard detail on a 64x64 albedo
    const res = 64;
    const alb = new Float32Array(res * res * 3);
    for (let y = 0; y < res; y++) {
      for (let x = 0; x < res; x++) {
        const idx = y * res + x;
        const grad = 60 + (x / (res - 1)) * 140; // strong lighting ramp
        const detail = (x + y) % 2 === 0 ? 8 : -8; // HF weave
        const v = Math.max(0, Math.min(255, grad + detail));
        alb[idx * 3] = v;
        alb[idx * 3 + 1] = v;
        alb[idx * 3 + 2] = v;
      }
    }

    const resDelight = flattenMaterialLightingLab(alb, uvGeo, 0.9, 10);
    assert.ok(
      resDelight.stdAfter < resDelight.stdBefore * 0.65,
      `Expected CIELAB delighting to significantly reduce gradient std: ${resDelight.stdBefore} -> ${resDelight.stdAfter}`,
    );

    const rgb = new Float32Array(64 * 64 * 3).fill(128);
    const norm = synthesizeDualScaleNormal(rgb, 64, uvGeo.ao, uvGeo.curv, 0.4, 0.25);
    assert.equal(norm.length, 64 * 64 * 4);
    assert.equal(norm[3], 255);
  });

  it('enforces strict Part-ID isolation across touching materials (zero cross-part color bleed)', () => {
    // 1. Sub-pixel bilinear projection right next to a touching dz=0 part boundary (Part 0 white vs Part 1 near-black)
    const size = 32;
    const paintedRgb = new Float32Array(size * size * 3);
    const cmask = new Uint8Array(size * size).fill(255);
    const cmaskClean = new Uint8Array(size * size).fill(1);
    const zbuf = new Float32Array(size * size).fill(0.5);
    const djAtt = new Float32Array(size * size).fill(1.0);
    const partBuf = new Uint8Array(size * size);

    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        const idx = y * size + x;
        const isRight = x >= 16;
        partBuf[idx] = isRight ? 1 : 0;
        const v = isRight ? 16 : 245;
        paintedRgb[idx * 3] = v;
        paintedRgb[idx * 3 + 1] = v;
        paintedRgb[idx * 3 + 2] = v;
      }
    }

    const view: OrthoCameraView = {
      name: 'front',
      label: 'Front',
      ctr: [0, 0, 0],
      R: [1, 0, 0],
      U: [0, 1, 0],
      V_dir: [0, 0, 1],
      span: 2.0,
      size,
      zbuf,
      cmask,
      partBuf,
      clayRgb: new Uint8Array(size * size * 3),
      paintedRgb,
      cmaskClean,
      djAtt,
      tier: 0,
      boost: 1.0,
    };

    // Place 2 query texels right next to the x=16 seam (fx=15.4 for Part 0 and fx=16.4 for Part 1)
    const xLeft = ((15.4 / (size - 1)) - 0.5) * 2.0;
    const xRight = ((16.4 / (size - 1)) - 0.5) * 2.0;
    const validP = new Float32Array([xLeft, 0, 0.5, xRight, 0, 0.5]);
    const validN = new Float32Array([0, 0, 1, 0, 0, 1]);
    const validPart = new Uint8Array([0, 1]);

    const proj = projectPerTexelMultibandAndUQ(
      validP,
      validN,
      [view],
      { ...DEFAULT_PROPBR_FLAGS, useMultiband: true },
      validPart,
    );
    assert.equal(proj.hit[0], 1);
    assert.equal(proj.hit[1], 1);
    assert.ok(proj.color[0] > 240, `Expected Part 0 to stay pure white without black bleed, got ${proj.color[0]}`);
    assert.ok(proj.color[3] < 22, `Expected Part 1 to stay near-black without white bleed, got ${proj.color[3]}`);

    // 2. Geodesic UV inpainting & 3D seam bridging must NEVER diffuse across different partIds
    const res = 24;
    const Npx = res * res;
    const uvGeo: UVGeometryBuffers = {
      res,
      P: new Float32Array(Npx * 3),
      N: new Float32Array(Npx * 3),
      curv: new Float32Array(Npx),
      ao: new Float32Array(Npx).fill(0.8),
      partId: new Uint8Array(Npx).fill(255),
      valMask: new Uint8Array(Npx),
    };
    const alb = new Float32Array(Npx * 3);
    const hole = new Uint8Array(Npx);

    // Island A (part 0, bright white) at x=2..8, y=4..16; Island B (part 1, dark) at x=9..15, y=4..16
    for (let y = 4; y <= 16; y++) {
      for (let x = 2; x <= 15; x++) {
        const idx = y * res + x;
        uvGeo.valMask[idx] = 1;
        uvGeo.N[idx * 3 + 2] = 1;
        uvGeo.P[idx * 3] = x * 0.005;
        uvGeo.P[idx * 3 + 1] = y * 0.005;
        uvGeo.P[idx * 3 + 2] = 0;
        const isPartB = x >= 9;
        uvGeo.partId[idx] = isPartB ? 1 : 0;
        const c = isPartB ? 18 : 242;
        alb[idx * 3] = c;
        alb[idx * 3 + 1] = c;
        alb[idx * 3 + 2] = c;
        // Put a hole on Part B's border touching Part A
        if (x === 9) hole[idx] = 1;
      }
    }

    geodesicBarrierUVInpaint(alb, hole, uvGeo, 10, 4.0);
    // Hole at (9, 10) belongs to Part B so it must fill from Part B (18), never Part A (242)
    assert.ok(alb[(10 * res + 9) * 3] < 25, `Geodesic inpaint bled Part A into Part B: ${alb[(10 * res + 9) * 3]}`);

    // Now separate two islands in UV (>8px apart) that touch in 3D with different partIds
    const uvGeoSeam: UVGeometryBuffers = {
      res: 32,
      P: new Float32Array(32 * 32 * 3),
      N: new Float32Array(32 * 32 * 3),
      curv: new Float32Array(32 * 32),
      ao: new Float32Array(32 * 32).fill(0.8),
      partId: new Uint8Array(32 * 32).fill(255),
      valMask: new Uint8Array(32 * 32),
    };
    const albSeam = new Float32Array(32 * 32 * 3);
    for (let y = 6; y <= 16; y++) {
      // Island 0 at x=4..8 (part 0, white) and Island 1 at x=20..24 (part 1, black) at identical 3D coords!
      for (let x = 4; x <= 8; x++) {
        const idx = y * 32 + x;
        uvGeoSeam.valMask[idx] = 1;
        uvGeoSeam.partId[idx] = 0;
        uvGeoSeam.P[idx * 3 + 1] = y * 0.01;
        uvGeoSeam.N[idx * 3 + 2] = 1;
        albSeam[idx * 3] = albSeam[idx * 3 + 1] = albSeam[idx * 3 + 2] = 245;
      }
      for (let x = 20; x <= 24; x++) {
        const idx = y * 32 + x;
        uvGeoSeam.valMask[idx] = 1;
        uvGeoSeam.partId[idx] = 1;
        uvGeoSeam.P[idx * 3 + 1] = y * 0.01;
        uvGeoSeam.N[idx * 3 + 2] = 1;
        albSeam[idx * 3] = albSeam[idx * 3 + 1] = albSeam[idx * 3 + 2] = 15;
      }
    }
    const seamRes = blend3DUVSeams(albSeam, uvGeoSeam, 0.05, 8.0, 0.7, 0.55);
    assert.equal(seamRes.bridged, 0, '3D seam bridge must not blend across different Part IDs');
    assert.equal(albSeam[(10 * 32 + 8) * 3], 245);
    assert.equal(albSeam[(10 * 32 + 20) * 3], 15);
  });

  it('dilates AO and curvature gutters outside UV islands so seams have no white cracks or normal spikes', () => {
    const res = 32;
    const valMask = new Uint8Array(res * res);
    const ao = new Float32Array(res * res).fill(1.0); // raw background = white 1.0
    const curv = new Float32Array(res * res).fill(0.0);

    for (let y = 8; y <= 22; y++) {
      for (let x = 8; x <= 22; x++) {
        const idx = y * res + x;
        valMask[idx] = 1;
        ao[idx] = 0.42; // dark crevice island
        curv[idx] = -0.35;
      }
    }

    const aoPadded = dilateScalarUVPadding(ao, valMask, res, 10);
    const curvPadded = dilateScalarUVPadding(curv, valMask, res, 10);
    // 1px and 4px outside the UV island border must inherit 0.42 (NOT jump to white 1.0!)
    assert.ok(Math.abs(aoPadded[15 * res + 7] - 0.42) < 1e-4);
    assert.ok(Math.abs(aoPadded[15 * res + 4] - 0.42) < 1e-4);

    // Dual-scale normal right on the UV island border must stay flat (128,128,255), NOT spike from an AO cliff!
    const flatAlb = new Float32Array(res * res * 3).fill(140);
    const nrm = synthesizeDualScaleNormal(flatAlb, res, aoPadded, curvPadded, 0.44, 0.28);
    const borderIdx = (15 * res + 8) * 4;
    assert.ok(Math.abs(nrm[borderIdx] - 128) <= 2, `Unexpected normal X ridge on UV seam: ${nrm[borderIdx]}`);
    assert.ok(Math.abs(nrm[borderIdx + 1] - 128) <= 2, `Unexpected normal Y ridge on UV seam: ${nrm[borderIdx + 1]}`);
  });

  it('prevents planar decal bleed-through behind foreground occluders via decal Z-buffer', () => {
    const res = 32;
    const Npx = res * res;
    const uvGeo: UVGeometryBuffers = {
      res,
      P: new Float32Array(Npx * 3),
      N: new Float32Array(Npx * 3),
      curv: new Float32Array(Npx),
      ao: new Float32Array(Npx).fill(1),
      partId: new Uint8Array(Npx).fill(0),
      valMask: new Uint8Array(Npx),
    };
    const alb = new Float32Array(Npx * 3).fill(120);

    // Foreground surface patch at z = +0.4 (x in [-0.2..0.2], y in [-0.2..0.2]), UV rows 4..12
    for (let y = 4; y <= 12; y++) {
      for (let x = 4; x <= 12; x++) {
        const idx = y * res + x;
        uvGeo.valMask[idx] = 1;
        uvGeo.P[idx * 3] = ((x - 4) / 8 - 0.5) * 0.4;
        uvGeo.P[idx * 3 + 1] = ((y - 4) / 8 - 0.5) * 0.4;
        uvGeo.P[idx * 3 + 2] = 0.4;
        uvGeo.N[idx * 3 + 2] = 1.0;
      }
    }
    // Background surface patch directly behind it at z = -0.4, UV rows 18..26
    for (let y = 18; y <= 26; y++) {
      for (let x = 4; x <= 12; x++) {
        const idx = y * res + x;
        uvGeo.valMask[idx] = 1;
        uvGeo.P[idx * 3] = ((x - 4) / 8 - 0.5) * 0.4;
        uvGeo.P[idx * 3 + 1] = ((y - 18) / 8 - 0.5) * 0.4;
        uvGeo.P[idx * 3 + 2] = -0.4;
        uvGeo.N[idx * 3 + 2] = 1.0;
      }
    }

    const stampSize = 32;
    const stampData = new Uint8ClampedArray(stampSize * stampSize * 4);
    for (let i = 0; i < stampSize * stampSize; i++) {
      stampData[i * 4] = 250;
      stampData[i * 4 + 1] = 200;
      stampData[i * 4 + 2] = 20;
      stampData[i * 4 + 3] = 255;
    }

    const applied = projectPlanarDecal(
      alb,
      uvGeo,
      { ...DEFAULT_DECAL_CONFIG, enabled: true, viewAxis: 'front', scale: 1.0 },
      [0, 0, 0],
      1.0,
      { data: stampData, size: stampSize },
    );

    assert.ok(applied > 40, 'Foreground surface should receive decal');
    // Foreground center pixel (8, 8) should be stamped bright gold (~250)
    assert.ok(alb[(8 * res + 8) * 3] > 235, `Expected foreground decal hit, got ${alb[(8 * res + 8) * 3]}`);
    // Background center pixel (8, 22) directly behind foreground occluder MUST remain untouched (120)!
    assert.equal(
      alb[(22 * res + 8) * 3],
      120,
      `Decal bled through foreground occluder onto background surface: ${alb[(22 * res + 8) * 3]}`,
    );
  });

  it('builds 5, 9, 16, 24, and 32 camera rigs including upward under-cut angles for hard-to-reach zones', () => {
    assert.equal(buildCameraRigSpecs('5-view').length, 5);
    assert.equal(buildCameraRigSpecs('8-cam-uniform').length, 9);
    const dome16 = buildCameraRigSpecs('16-cam-dome');
    assert.equal(dome16.length, 16);
    assert.ok(
      dome16.some((c) => c.dir[1] < -0.45),
      '16-cam dome must include upward under-cut cameras (dir.y < -0.45)',
    );
    const geo24 = buildCameraRigSpecs('24-cam-geodesic');
    assert.equal(geo24.length, 24);
    assert.ok(geo24.some((c) => c.dir[1] < -0.8), '24-cam geodesic must include nadir/under-cut coverage');
    const ultra32 = buildCameraRigSpecs('32-cam-ultra');
    assert.equal(ultra32.length, 32);
    assert.ok(ultra32.some((c) => c.dir[1] < -0.5), '32-cam ultra must cover negative elevation angles');
  });

  it('detects symmetric blind pockets without opposite normals cancelling to zero', () => {
    // 200 blind texels split symmetrically between +X and -X normals
    const n = 200;
    const positions = new Float32Array(n * 3);
    const normals = new Float32Array(n * 3);
    const uq = new Float32Array(n).fill(0.95);
    const hit = new Uint8Array(n); // 0 = unpainted blind spot
    for (let i = 0; i < n; i++) {
      positions[i * 3] = i < 100 ? 0.5 : -0.5;
      normals[i * 3] = i < 100 ? 1 : -1;
      normals[i * 3 + 1] = 0;
      normals[i * 3 + 2] = 0;
    }
    const zones = detectTopBlindZones(positions, normals, uq, hit, 0.62, 3);
    assert.ok(zones.length >= 2, `Expected >= 2 distinct blind zones for +X/-X symmetry, got ${zones.length}`);
    const hasPosX = zones.some((z) => z.direction[0] > 0.6);
    const hasNegX = zones.some((z) => z.direction[0] < -0.6);
    assert.ok(hasPosX && hasNegX, 'Symmetric +X and -X blind zones must both be detected without cancellation');
  });

  it('protects thin foreground features in NI-Tex UQ while still culling background behind Z-cliffs', () => {
    const size = 16;
    const paintedRgb = new Float32Array(size * size * 3).fill(180);
    const cmask = new Uint8Array(size * size).fill(255);
    // Simulate silhouette erosion (cmaskClean = 0) on both pixels, but foreground has djAtt = 1.0 and background behind cliff has djAtt = 0.05
    const cmaskClean = new Uint8Array(size * size).fill(0);
    const zbuf = new Float32Array(size * size).fill(0.5);
    const djAtt = new Float32Array(size * size).fill(1.0);
    const partBuf = new Uint8Array(size * size).fill(0);
    // Pixel (12, 8) is occluded background behind a cliff
    djAtt[8 * size + 12] = 0.05;

    const view: OrthoCameraView = {
      name: 'front',
      label: 'Front',
      ctr: [0, 0, 0],
      R: [1, 0, 0],
      U: [0, 1, 0],
      V_dir: [0, 0, 1],
      span: 2.0,
      size,
      zbuf,
      cmask,
      partBuf,
      clayRgb: new Uint8Array(size * size * 3),
      paintedRgb,
      cmaskClean,
      djAtt,
      tier: 0,
      boost: 1.0,
    };

    const xFg = ((4 / (size - 1)) - 0.5) * 2.0;
    const xBg = ((12 / (size - 1)) - 0.5) * 2.0;
    const validP = new Float32Array([xFg, 0, 0.5, xBg, 0, 0.5]);
    const validN = new Float32Array([0, 0, 1, 0, 0, 1]);
    const validPart = new Uint8Array([0, 0]);

    const proj = projectPerTexelMultibandAndUQ(
      validP,
      validN,
      [view],
      { ...DEFAULT_PROPBR_FLAGS, useUraCull: true, useMultiband: false },
      validPart,
    );
    // Foreground thin feature (djAtt=1.0) MUST be kept with moderate/low uncertainty (< 0.85), NOT solid red 1.0!
    assert.equal(proj.hit[0], 1);
    assert.ok(proj.uncertainty[0] < 0.85, `Thin foreground feature got solid-red UQ=${proj.uncertainty[0]}`);
    // Background pixel behind depth cliff (djAtt=0.05) MUST stay culled (hit=0, uq=1.0)
    assert.equal(proj.hit[1], 0);
    assert.equal(proj.uncertainty[1], 1.0);
  });

  it('refines existing multi-colored Albedo: cleans Z-cliff ghost bleed while preserving distinct material colors', () => {
    const res = 24;
    const Npx = res * res;
    const uvGeo: UVGeometryBuffers = {
      res,
      P: new Float32Array(Npx * 3),
      N: new Float32Array(Npx * 3),
      curv: new Float32Array(Npx),
      ao: new Float32Array(Npx).fill(0.95),
      partId: new Uint8Array(Npx).fill(0),
      valMask: new Uint8Array(Npx),
    };
    const alb = new Float32Array(Npx * 3);
    const cliffRisk = new Float32Array(Npx);
    const uqFull = new Float32Array(Npx).fill(0.1);

    // Single-part mesh (like a character atlas!) with bright white shirt (x<14) and dark strap (x>=14)
    for (let y = 2; y <= 21; y++) {
      for (let x = 2; x <= 21; x++) {
        const idx = y * res + x;
        uvGeo.valMask[idx] = 1;
        uvGeo.P[idx * 3] = x * 0.01;
        uvGeo.P[idx * 3 + 1] = y * 0.01;
        uvGeo.N[idx * 3 + 2] = 1;
        const isDarkStrap = x >= 14;
        const c = isDarkStrap ? 28 : 238;
        alb[idx * 3] = c;
        alb[idx * 3 + 1] = c;
        alb[idx * 3 + 2] = c;
      }
    }
    // Inject a dark bleed-through ghost pixel inside the white shirt region with high cliffRisk
    const ghostIdx = 10 * res + 7;
    alb[ghostIdx * 3] = 35;
    alb[ghostIdx * 3 + 1] = 35;
    alb[ghostIdx * 3 + 2] = 35;
    cliffRisk[ghostIdx] = 0.95;

    const { cleanedTexels } = cleanGhostBleedAndOcclusion(alb, uvGeo, cliffRisk, uqFull, 0.9);
    assert.ok(cleanedTexels >= 1, 'Expected ghost bleed texel to be detected and cleaned');
    assert.ok(
      alb[ghostIdx * 3] > 180,
      `Expected ghost smear on white shirt to recover toward white, got ${alb[ghostIdx * 3]}`,
    );

    // Chroma-safe local delighting must NOT wash out the white shirt vs dark strap contrast on the same partId!
    flattenLocalLightingChromaSafe(alb, uvGeo, 0.55);
    const whiteSample = alb[(10 * res + 5) * 3];
    const darkSample = alb[(10 * res + 17) * 3];
    assert.ok(whiteSample > 210, `White shirt lost brightness: ${whiteSample}`);
    assert.ok(darkSample < 55, `Dark strap washed out: ${darkSample}`);

    // Crease alignment smooths noisy smear along a gentle crease (0.05..0.55) without NaN
    for (let y = 8; y <= 12; y++) {
      uvGeo.curv[y * res + 10] = 0.25;
      uvGeo.curv[y * res + 9] = 0.22;
      uvGeo.curv[y * res + 11] = 0.22;
    }
    alb[(10 * res + 10) * 3] = 212;
    alb[(10 * res + 10) * 3 + 1] = 212;
    alb[(10 * res + 10) * 3 + 2] = 212;
    const { alignedTexels } = alignTextureToCreasesAndEdges(alb, uvGeo);
    assert.ok(alignedTexels >= 1, `Expected crease alignment to refine jagged edge texel, got ${alignedTexels}`);
    assert.ok(Number.isFinite(alb[(10 * res + 10) * 3]));
  });

  it('builds 3D-Scanner Macro Capsule Swarm with per-segment centroids, tight macro spans, and arm pods on T-pose figures', () => {
    // Construct a synthetic vertical T-pose character point cloud (H=2.0, W=1.5, D=0.35)
    const verts: number[] = [];
    const pushBoxPts = (x0: number, x1: number, y0: number, y1: number, z0: number, z1: number, n: number) => {
      for (let i = 0; i < n; i++) {
        const f = i / Math.max(1, n - 1);
        verts.push(
          x0 + (x1 - x0) * ((i * 7) % 11) / 10,
          y0 + (y1 - y0) * f,
          z0 + (z1 - z0) * ((i * 5) % 9) / 8,
        );
      }
    };
    pushBoxPts(-0.18, 0.18, 1.55, 2.0, -0.15, 0.15, 24); // Head
    pushBoxPts(-0.22, 0.22, 0.95, 1.55, -0.14, 0.14, 24); // Torso
    pushBoxPts(-0.25, 0.25, 0.50, 0.95, -0.16, 0.16, 24); // Waist/Skirt
    pushBoxPts(-0.20, 0.20, 0.0, 0.50, -0.15, 0.15, 24); // Legs/Boots
    pushBoxPts(0.28, 0.75, 1.22, 1.46, -0.08, 0.08, 24); // Right Arm
    pushBoxPts(-0.75, -0.28, 1.22, 1.46, -0.08, 0.08, 24); // Left Arm

    const nV = verts.length / 3;
    const synthGeo = {
      verts: new Float32Array(verts),
      vnorm: new Float32Array(nV * 3),
      uvs: new Float32Array(nV * 2),
      tris: new Uint32Array([0, 1, 2]),
      vpart: new Uint8Array(nV),
      partColors: [[180, 180, 180] as [number, number, number]],
      partRoughness: [0.5],
      partMetalness: [0.05],
      boundsMin: [-0.75, 0.0, -0.16] as [number, number, number],
      boundsMax: [0.75, 2.0, 0.16] as [number, number, number],
    };

    const specs = buildMacroCapsuleCameraSpecs(synthGeo);
    assert.ok(specs.length >= 34, `Expected >= 34 macro capsule cameras on T-pose figure, got ${specs.length}`);

    const segments = new Set(specs.map((s) => s.segment));
    for (const reqSeg of ['Head & Crown', 'Upper Torso', 'Waist & Skirt', 'Legs & Boots', 'Right Arm', 'Left Arm']) {
      assert.ok(segments.has(reqSeg), `Missing macro segment: ${reqSeg}`);
    }

    const fullSpan = 2.0 * 1.24;
    for (const s of specs) {
      assert.ok(s.targetCtr, `Camera ${s.name} missing targetCtr`);
      assert.ok(
        typeof s.spanOverride === 'number' && s.spanOverride < fullSpan * 0.45,
        `Camera ${s.name} span ${s.spanOverride} is not tight macro (< ${fullSpan * 0.45})`,
      );
    }

    const headCam = specs.find((s) => s.segment === 'Head & Crown')!;
    const legsCam = specs.find((s) => s.segment === 'Legs & Boots')!;
    assert.ok(
      headCam.targetCtr![1] > legsCam.targetCtr![1] + 1.0,
      `Expected Head target Y (${headCam.targetCtr![1]}) well above Legs target Y (${legsCam.targetCtr![1]})`,
    );

    // Also verify end-to-end pipeline on a compact horizontal prop with capsule-macro-swarm
    const sneaker = createBuiltinModel('street-sneaker');
    const out = runProPBRPipeline(
      sneaker,
      {
        ...DEFAULT_PROPBR_FLAGS,
        pipelineMode: 'generate-multiview',
        cameraRig: 'capsule-macro-swarm',
        useActiveScanner: false,
        useBilateralPostFilter: true,
        geodesicIters: 8,
      },
      'neutral-studio',
      DEFAULT_DECAL_CONFIG,
      96,
      96,
      undefined,
      undefined,
      null,
      16,
    );
    assert.equal(out.report.cameraRig, 'capsule-macro-swarm');
    assert.equal(out.report.uvPaddingPx, 16);
    assert.equal(out.report.cameraResolution, 96);
    assert.ok(out.report.views.length >= 20, `Expected >= 20 macro capsule views on sneaker, got ${out.report.views.length}`);
    assert.ok(
      out.report.views.every((v) => (v.macroZoom ?? 1) > 1.3),
      'Every capsule macro view must carry > 1.3x optical macro zoom',
    );
  });

  it('applies edge-preserving Bilateral Post-Processing Filter: reduces noise while preserving sharp edges and Part-ID barriers', () => {
    const res = 32;
    const Npx = res * res;
    const uvGeo: UVGeometryBuffers = {
      res,
      P: new Float32Array(Npx * 3),
      N: new Float32Array(Npx * 3),
      curv: new Float32Array(Npx),
      ao: new Float32Array(Npx).fill(0.9),
      partId: new Uint8Array(Npx).fill(255),
      valMask: new Uint8Array(Npx),
    };
    const alb = new Float32Array(Npx * 3);

    // Valid UV island x=2..29, y=2..29:
    // Part 0 occupies x=2..21 (with sharp intra-part artwork step edge at x=12: 210 vs 70)
    // Part 1 occupies x=22..29 (bright 235)
    for (let y = 2; y <= 29; y++) {
      for (let x = 2; x <= 29; x++) {
        const idx = y * res + x;
        uvGeo.valMask[idx] = 1;
        uvGeo.N[idx * 3 + 2] = 1;
        const isPart1 = x >= 22;
        uvGeo.partId[idx] = isPart1 ? 1 : 0;

        // Deterministic checkerboard high-frequency noise (±10) inside smooth patches
        const grain = (x + y) % 2 === 0 ? 10 : -10;
        const base = isPart1 ? 235 : x < 12 ? 205 : 65;
        // Keep Part 1 boundary clean to test zero bleed across partId
        const val = isPart1 ? base : base + grain;
        alb[idx * 3] = val;
        alb[idx * 3 + 1] = val;
        alb[idx * 3 + 2] = val;
      }
    }

    const stats = applyBilateralPostFilter(alb, uvGeo, 1, 22, 1.5);
    assert.ok(stats.denoisedTexels > 100, `Expected bilateral filter to denoise texels, got ${stats.denoisedTexels}`);
    assert.ok(
      stats.noiseAfter < stats.noiseBefore * 0.65,
      `Expected bilateral filter to drop noise substantially: ${stats.noiseBefore} -> ${stats.noiseAfter}`,
    );
    assert.ok(stats.noiseReductionPct > 35, `Expected >35% noise reduction, got ${stats.noiseReductionPct}%`);

    // Sharp intra-part step edge between x=11 (205) and x=12 (65) must remain crisp (> 90% of 140 jump!)
    const leftEdge = alb[(15 * res + 11) * 3];
    const rightEdge = alb[(15 * res + 12) * 3];
    assert.ok(
      leftEdge - rightEdge > 125,
      `Bilateral filter blurred across sharp edge: left=${leftEdge}, right=${rightEdge}`,
    );

    // Part-ID barrier between x=21 (Part 0 ~65) and x=22 (Part 1 = 235) must have ZERO bleed!
    assert.equal(
      alb[(15 * res + 22) * 3],
      235,
      `Bilateral filter bled across Part-ID barrier: got ${alb[(15 * res + 22) * 3]}`,
    );
    // Invalid UV gutter (x=0, y=0) must remain untouched (0)
    assert.equal(alb[0], 0);
  });
});
