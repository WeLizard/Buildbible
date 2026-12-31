import type {
  ActiveScannerStep,
  CameraSuggestion,
  MeshBundle,
  ProPBRBakeReport,
  ProPBRCameraRig,
  ProPBRDecalConfig,
  ProPBRFlags,
  ProPBRPalettePreset,
  ProPBRViewThumb,
} from '../types/studio';

export interface UnifiedMeshGeometry {
  verts: Float32Array;     // V * 3
  vnorm: Float32Array;     // V * 3
  uvs: Float32Array;       // V * 2
  tris: Uint32Array;       // T * 3
  vpart: Uint8Array;       // V
  partColors: [number, number, number][]; // RGB 0..255 per part
  partRoughness: number[];
  partMetalness: number[];
  boundsMin: [number, number, number];
  boundsMax: [number, number, number];
}

export interface UVGeometryBuffers {
  res: number;
  P: Float32Array;      // res*res*3 world XYZ
  N: Float32Array;      // res*res*3 unit normal
  curv: Float32Array;   // res*res [-1..1]
  ao: Float32Array;     // res*res [0..1]
  partId: Uint8Array;   // res*res (255 = invalid)
  valMask: Uint8Array;  // res*res (0 or 1)
}

export interface OrthoCameraView {
  name: string;
  label: string;
  segment?: string;
  ctr: [number, number, number];
  R: [number, number, number];
  U: [number, number, number];
  V_dir: [number, number, number];
  span: number;
  size: number;
  zbuf: Float32Array;
  cmask: Uint8Array;      // 0 or 255
  partBuf: Uint8Array;    // per-pixel part ID (255 = background)
  clayRgb: Uint8Array;    // size*size*3
  paintedRgb: Float32Array; // size*size*3 float 0..255
  cmaskClean: Uint8Array; // 0 or 1 (URA or eroded)
  djAtt: Float32Array;    // size*size [minAtt..1]
  tier: number;
  boost: number;
  isBlindSpotCam?: boolean;
}

export interface ProPBRBakeOutput {
  res: number;
  baseColorRgba: Uint8ClampedArray;
  normalRgba: Uint8ClampedArray;
  roughnessRgba: Uint8ClampedArray;
  metallicRgba: Uint8ClampedArray;
  aoRgba: Uint8ClampedArray;
  uncertaintyRgba: Uint8ClampedArray;
  uqBuffer: Float32Array;
  curvatureRgba: Uint8ClampedArray;
  uvGeo: UVGeometryBuffers;
  report: ProPBRBakeReport;
}

export const DEFAULT_PROPBR_FLAGS: ProPBRFlags = {
  pipelineMode: 'generate-multiview',
  cameraRig: 'capsule-macro-swarm',
  cameraResolution: 512,
  useLabHarmonize: true,
  useUraCull: true,
  uraMinDot: 0.28,
  uraCliffErodePx: 1,
  useMultiband: true,
  useGeodesicUvInpaint: true,
  geodesicIters: 42,
  use3dSeamBridge: true,
  useBevelCleaner: true,
  onlyUpwardRims: true,
  useFlatNormalRimClean: true,
  useLabMaterialDelight: true,
  useAoDelight: true,
  useDualScaleNormal: true,
  useBilateralPostFilter: true,
  bilateralRadius: 1,
  bilateralSigmaColor: 18,
  bilateralSigmaSpace: 1.4,
  useActiveScanner: true,
  activeScannerMaxCams: 6,
  activeScannerCandidates: 48,
  activeScannerTargetCov: 0.97,
  useGhostCleanup: true,
  ghostCleanStrength: 0.78,
  useCreaseEdgeAlign: true,
  useMicroDetailSharpen: true,
  detailSharpenAmount: 0.42,
  useCurvatureAwareBrushMask: false,
  curvatureMaskSensitivity: 0.55,
  curvatureMaskHardness: 3.2,
  useCurvatureChannelExclusion: false,
  curvatureMaskChannels: {
    albedo: true,
    roughness: true,
    metallic: true,
    normal: true,
  },
};

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace('#', '');
  const n = parseInt(clean.length === 3 ? clean.split('').map((c) => c + c).join('') : clean, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function clamp(v: number, lo: number, hi: number): number {
  return v < lo ? lo : v > hi ? hi : v;
}

function normalize3(x: number, y: number, z: number): [number, number, number] {
  const l = Math.hypot(x, y, z);
  return l > 1e-10 ? [x / l, y / l, z / l] : [0, 1, 0];
}

function cross3(
  ax: number, ay: number, az: number,
  bx: number, by: number, bz: number,
): [number, number, number] {
  return [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx];
}

/**
 * Merges multi-part MeshBundle (or a selected material slot subset) into unified typed arrays
 * matching ProPBRPainter load_glb_parts.
 */
export function buildUnifiedGeometry(
  bundle: MeshBundle,
  partFilterIndices?: number[],
): UnifiedMeshGeometry {
  const filterSet = partFilterIndices && partFilterIndices.length > 0 ? new Set(partFilterIndices) : null;
  const selectedParts = filterSet
    ? bundle.parts.filter((_, idx) => filterSet.has(idx))
    : bundle.parts;
  const partsToUse = selectedParts.length > 0 ? selectedParts : bundle.parts;

  let totalV = 0;
  let totalT = 0;
  for (const part of partsToUse) {
    totalV += part.positions.length / 3;
    totalT += part.indices.length / 3;
  }

  const verts = new Float32Array(totalV * 3);
  const vnorm = new Float32Array(totalV * 3);
  const uvs = new Float32Array(totalV * 2);
  const tris = new Uint32Array(totalT * 3);
  const vpart = new Uint8Array(totalV);
  const partColors: [number, number, number][] = [];
  const partRoughness: number[] = [];
  const partMetalness: number[] = [];

  let vOff = 0;
  let tOff = 0;

  partsToUse.forEach((part, pi) => {
    const vCnt = part.positions.length / 3;
    verts.set(part.positions, vOff * 3);
    vnorm.set(part.normals, vOff * 3);
    uvs.set(part.uvs, vOff * 2);
    vpart.fill(pi, vOff, vOff + vCnt);

    for (let i = 0; i < part.indices.length; i++) {
      tris[tOff + i] = part.indices[i] + vOff;
    }

    partColors.push(hexToRgb(part.defaultColor));
    partRoughness.push(part.defaultRoughness);
    partMetalness.push(part.defaultMetalness);

    vOff += vCnt;
    tOff += part.indices.length;
  });

  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  for (let i = 0; i < verts.length; i += 3) {
    const x = verts[i], y = verts[i + 1], z = verts[i + 2];
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
    if (z < minZ) minZ = z;
    if (z > maxZ) maxZ = z;
  }

  return {
    verts,
    vnorm,
    uvs,
    tris,
    vpart,
    partColors,
    partRoughness,
    partMetalness,
    boundsMin: Number.isFinite(minX) ? [minX, minY, minZ] : bundle.boundsMin,
    boundsMax: Number.isFinite(maxX) ? [maxX, maxY, maxZ] : bundle.boundsMax,
  };
}

/**
 * ProPBRPainter Module 1A: Discrete mean curvature / cavity per vertex using welded 1-ring Laplacian.
 * curv > 0 -> convex ridge (strap bevel, edge lip); curv < 0 -> concave crease (groove, recessed channel).
 */
export function computeVertexCurvature(
  verts: Float32Array,
  vnorm: Float32Array,
  tris: Uint32Array,
): Float32Array {
  const nV = verts.length / 3;
  const k2w = new Map<string, number>();
  const v2w = new Int32Array(nV);

  for (let i = 0; i < nV; i++) {
    const key = `${Math.round(verts[i * 3] * 2500)},${Math.round(verts[i * 3 + 1] * 2500)},${Math.round(verts[i * 3 + 2] * 2500)}`;
    let wid = k2w.get(key);
    if (wid === undefined) {
      wid = k2w.size;
      k2w.set(key, wid);
    }
    v2w[i] = wid;
  }

  const nW = k2w.size;
  const wPos = new Float64Array(nW * 3);
  const wNrm = new Float64Array(nW * 3);
  const wCnt = new Int32Array(nW);

  for (let i = 0; i < nV; i++) {
    const w = v2w[i];
    wPos[w * 3] += verts[i * 3];
    wPos[w * 3 + 1] += verts[i * 3 + 1];
    wPos[w * 3 + 2] += verts[i * 3 + 2];
    wNrm[w * 3] += vnorm[i * 3];
    wNrm[w * 3 + 1] += vnorm[i * 3 + 1];
    wNrm[w * 3 + 2] += vnorm[i * 3 + 2];
    wCnt[w]++;
  }

  for (let w = 0; w < nW; w++) {
    const c = Math.max(1, wCnt[w]);
    wPos[w * 3] /= c;
    wPos[w * 3 + 1] /= c;
    wPos[w * 3 + 2] /= c;
    const nl = Math.hypot(wNrm[w * 3], wNrm[w * 3 + 1], wNrm[w * 3 + 2]) || 1;
    wNrm[w * 3] /= nl;
    wNrm[w * 3 + 1] /= nl;
    wNrm[w * 3 + 2] /= nl;
  }

  const nbSum = new Float64Array(nW * 3);
  const nbCnt = new Int32Array(nW);
  const nT = tris.length / 3;

  for (let t = 0; t < nT; t++) {
    const a = v2w[tris[t * 3]];
    const b = v2w[tris[t * 3 + 1]];
    const c = v2w[tris[t * 3 + 2]];
    const pairs: [number, number][] = [[a, b], [b, c], [c, a]];
    for (const [u, v] of pairs) {
      nbSum[u * 3] += wPos[v * 3];
      nbSum[u * 3 + 1] += wPos[v * 3 + 1];
      nbSum[u * 3 + 2] += wPos[v * 3 + 2];
      nbCnt[u]++;
      nbSum[v * 3] += wPos[u * 3];
      nbSum[v * 3 + 1] += wPos[u * 3 + 1];
      nbSum[v * 3 + 2] += wPos[u * 3 + 2];
      nbCnt[v]++;
    }
  }

  const lap = new Float32Array(nW);
  const absLap: number[] = new Array(nW);
  for (let w = 0; w < nW; w++) {
    const c = Math.max(1, nbCnt[w]);
    const dx = wPos[w * 3] - nbSum[w * 3] / c;
    const dy = wPos[w * 3 + 1] - nbSum[w * 3 + 1] / c;
    const dz = wPos[w * 3 + 2] - nbSum[w * 3 + 2] / c;
    const val = dx * wNrm[w * 3] + dy * wNrm[w * 3 + 1] + dz * wNrm[w * 3 + 2];
    lap[w] = val;
    absLap[w] = Math.abs(val);
  }

  absLap.sort((a, b) => a - b);
  const p95 = absLap[Math.min(absLap.length - 1, Math.floor(absLap.length * 0.95))] + 1e-8;
  const scale = p95 * 1.4;

  const out = new Float32Array(nV);
  for (let i = 0; i < nV; i++) {
    out[i] = clamp(lap[v2w[i]] / scale, -1, 1);
  }
  return out;
}

/**
 * ProPBRPainter Module 1B: Fast 3D Geometric Mesh AO via spatial-hashed local hemisphere solid-angle occlusion.
 */
export function computeVertexMeshAO(
  verts: Float32Array,
  vnorm: Float32Array,
  tris: Uint32Array,
  radius = 0.24,
  strength = 0.55,
  minAo = 0.18,
): Float32Array {
  const nV = verts.length / 3;
  const nT = tris.length / 3;
  const occP = new Float32Array(nT * 3);
  const occA = new Float32Array(nT);

  const cellSize = Math.max(0.02, radius);
  const invCell = 1 / cellSize;
  const grid = new Map<string, number[]>();

  for (let t = 0; t < nT; t++) {
    const i0 = tris[t * 3];
    const i1 = tris[t * 3 + 1];
    const i2 = tris[t * 3 + 2];
    const x0 = verts[i0 * 3], y0 = verts[i0 * 3 + 1], z0 = verts[i0 * 3 + 2];
    const x1 = verts[i1 * 3], y1 = verts[i1 * 3 + 1], z1 = verts[i1 * 3 + 2];
    const x2 = verts[i2 * 3], y2 = verts[i2 * 3 + 1], z2 = verts[i2 * 3 + 2];

    const cx = (x0 + x1 + x2) / 3;
    const cy = (y0 + y1 + y2) / 3;
    const cz = (z0 + z1 + z2) / 3;
    occP[t * 3] = cx;
    occP[t * 3 + 1] = cy;
    occP[t * 3 + 2] = cz;

    const e1x = x1 - x0, e1y = y1 - y0, e1z = z1 - z0;
    const e2x = x2 - x0, e2y = y2 - y0, e2z = z2 - z0;
    occA[t] = 0.5 * Math.hypot(e1y * e2z - e1z * e2y, e1z * e2x - e1x * e2z, e1x * e2y - e1y * e2x);

    const gx = Math.floor(cx * invCell);
    const gy = Math.floor(cy * invCell);
    const gz = Math.floor(cz * invCell);
    const key = `${gx},${gy},${gz}`;
    let bucket = grid.get(key);
    if (!bucket) {
      bucket = [];
      grid.set(key, bucket);
    }
    bucket.push(t);
  }

  const r2 = radius * radius;
  const epsD2 = Math.max(1e-4, (radius * 0.32) ** 2);
  const vao = new Float32Array(nV);
  vao.fill(1.0);

  const maxPerBucket = nV > 15000 ? 12 : 24;
  for (let vi = 0; vi < nV; vi++) {
    const px = verts[vi * 3], py = verts[vi * 3 + 1], pz = verts[vi * 3 + 2];
    const nx = vnorm[vi * 3], ny = vnorm[vi * 3 + 1], nz = vnorm[vi * 3 + 2];
    const gx = Math.floor(px * invCell);
    const gy = Math.floor(py * invCell);
    const gz = Math.floor(pz * invCell);

    let occ = 0;
    for (let dz = -1; dz <= 1; dz++) {
      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          const bucket = grid.get(`${gx + dx},${gy + dy},${gz + dz}`);
          if (!bucket) continue;
          // Adaptive stride keeps high-poly character GLBs (50k+ tris) smooth and responsive
          const stride = bucket.length > maxPerBucket ? Math.ceil(bucket.length / maxPerBucket) : 1;
          for (let bi = 0; bi < bucket.length; bi += stride) {
            const ti = bucket[bi];
            const ddx = occP[ti * 3] - px;
            const ddy = occP[ti * 3 + 1] - py;
            const ddz = occP[ti * 3 + 2] - pz;
            const dist2 = ddx * ddx + ddy * ddy + ddz * ddz;
            if (dist2 <= 1e-8 || dist2 > r2) continue;
            const dist = Math.sqrt(dist2);
            const cosT = (ddx * nx + ddy * ny + ddz * nz) / dist;
            if (cosT > 0.12) {
              occ += (occA[ti] * stride * cosT) / (dist2 + epsD2);
            }
          }
        }
      }
    }
    vao[vi] = clamp(1.0 - occ * strength, minAo, 1.0);
  }

  return vao;
}

/**
 * ProPBRPainter Module 1C: Barycentric rasterization of 3D Position P, smooth Normal N,
 * vertex curvature, 3D Mesh AO, part ID, and valid mask into 2D UV space.
 */
export function rasterizeUVGeometry(
  geo: UnifiedMeshGeometry,
  vcurv: Float32Array,
  vao: Float32Array,
  res = 512,
): UVGeometryBuffers {
  const Npx = res * res;
  const P = new Float32Array(Npx * 3);
  const N = new Float32Array(Npx * 3);
  const curv = new Float32Array(Npx);
  const ao = new Float32Array(Npx);
  ao.fill(1.0);
  const partId = new Uint8Array(Npx);
  partId.fill(255);
  const valMask = new Uint8Array(Npx);

  const { verts, vnorm, uvs, tris, vpart } = geo;
  const nT = tris.length / 3;

  for (let t = 0; t < nT; t++) {
    const i0 = tris[t * 3];
    const i1 = tris[t * 3 + 1];
    const i2 = tris[t * 3 + 2];

    // Match Three.js UV convention: canvas y=0 is top (v=1), y=res-1 is bottom (v=0)
    const x0 = uvs[i0 * 2] * (res - 1);
    const y0 = (1 - uvs[i0 * 2 + 1]) * (res - 1);
    const x1 = uvs[i1 * 2] * (res - 1);
    const y1 = (1 - uvs[i1 * 2 + 1]) * (res - 1);
    const x2 = uvs[i2 * 2] * (res - 1);
    const y2 = (1 - uvs[i2 * 2 + 1]) * (res - 1);

    const xa = Math.max(0, Math.floor(Math.min(x0, x1, x2)));
    const xb = Math.min(res - 1, Math.ceil(Math.max(x0, x1, x2)));
    const ya = Math.max(0, Math.floor(Math.min(y0, y1, y2)));
    const yb = Math.min(res - 1, Math.ceil(Math.max(y0, y1, y2)));
    if (xb < xa || yb < ya) continue;

    const d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2);
    if (Math.abs(d) < 1e-6) continue;
    const invD = 1 / d;
    const pId = vpart[i0];

    for (let py = ya; py <= yb; py++) {
      const rowOff = py * res;
      for (let px = xa; px <= xb; px++) {
        const w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) * invD;
        const w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) * invD;
        const w2 = 1 - w0 - w1;
        if (w0 < -0.004 || w1 < -0.004 || w2 < -0.004) continue;

        const idx = rowOff + px;
        const idx3 = idx * 3;
        P[idx3] = w0 * verts[i0 * 3] + w1 * verts[i1 * 3] + w2 * verts[i2 * 3];
        P[idx3 + 1] = w0 * verts[i0 * 3 + 1] + w1 * verts[i1 * 3 + 1] + w2 * verts[i2 * 3 + 1];
        P[idx3 + 2] = w0 * verts[i0 * 3 + 2] + w1 * verts[i1 * 3 + 2] + w2 * verts[i2 * 3 + 2];

        const nx = w0 * vnorm[i0 * 3] + w1 * vnorm[i1 * 3] + w2 * vnorm[i2 * 3];
        const ny = w0 * vnorm[i0 * 3 + 1] + w1 * vnorm[i1 * 3 + 1] + w2 * vnorm[i2 * 3 + 1];
        const nz = w0 * vnorm[i0 * 3 + 2] + w1 * vnorm[i1 * 3 + 2] + w2 * vnorm[i2 * 3 + 2];
        const nl = Math.hypot(nx, ny, nz) || 1;
        N[idx3] = nx / nl;
        N[idx3 + 1] = ny / nl;
        N[idx3 + 2] = nz / nl;

        curv[idx] = w0 * vcurv[i0] + w1 * vcurv[i1] + w2 * vcurv[i2];
        ao[idx] = w0 * vao[i0] + w1 * vao[i1] + w2 * vao[i2];
        partId[idx] = pId;
        valMask[idx] = 1;
      }
    }
  }

  return { res, P, N, curv, ao, partId, valMask };
}

/**
 * ProPBRPainter Module 1D: Renders an orthographic Clay + Curvature + 3D AO camera view
 * alongside either the real existing UV Albedo texture (in Refine mode) or a clean universal
 * studio template paint pass (in Multi-View Generate mode).
 */
export function renderClayAndPaintedView(
  geo: UnifiedMeshGeometry,
  vcurv: Float32Array,
  vao: Float32Array,
  name: string,
  label: string,
  ctr: [number, number, number],
  vDirRaw: [number, number, number],
  span: number,
  size: number,
  palette: ProPBRPalettePreset,
  viewExposureDrift: [number, number, number],
  tier = 0,
  boost = 1.0,
  existingAlbedo?: { rgb: Float32Array; res: number } | null,
  segment?: string,
): OrthoCameraView {
  const V_dir = normalize3(vDirRaw[0], vDirRaw[1], vDirRaw[2]);
  const uRef: [number, number, number] = Math.abs(V_dir[1]) > 0.95 ? [0, 0, -1] : [0, 1, 0];
  const R = normalize3(...cross3(uRef[0], uRef[1], uRef[2], V_dir[0], V_dir[1], V_dir[2]));
  const U = normalize3(...cross3(V_dir[0], V_dir[1], V_dir[2], R[0], R[1], R[2]));

  const nV = geo.verts.length / 3;
  const sx = new Float32Array(nV);
  const sy = new Float32Array(nV);
  const sz = new Float32Array(nV);
  const invSpan = 1 / Math.max(1e-6, span);
  const sizeM1 = size - 1;

  for (let i = 0; i < nV; i++) {
    const rx = geo.verts[i * 3] - ctr[0];
    const ry = geo.verts[i * 3 + 1] - ctr[1];
    const rz = geo.verts[i * 3 + 2] - ctr[2];
    sx[i] = ((rx * R[0] + ry * R[1] + rz * R[2]) * invSpan + 0.5) * sizeM1;
    sy[i] = (-(rx * U[0] + ry * U[1] + rz * U[2]) * invSpan + 0.5) * sizeM1;
    sz[i] = rx * V_dir[0] + ry * V_dir[1] + rz * V_dir[2];
  }

  const clayRgb = new Uint8Array(size * size * 3);
  clayRgb.fill(22);
  const paintedRgb = new Float32Array(size * size * 3);
  paintedRgb.fill(22);
  const zbuf = new Float32Array(size * size);
  zbuf.fill(-1e9);
  const cmask = new Uint8Array(size * size);
  const partBuf = new Uint8Array(size * size);
  partBuf.fill(255);

  const lKey = normalize3(
    V_dir[0] * 0.55 + U[0] * 0.65 + R[0] * 0.52,
    V_dir[1] * 0.55 + U[1] * 0.65 + R[1] * 0.52,
    V_dir[2] * 0.55 + U[2] * 0.65 + R[2] * 0.52,
  );
  const lFill = normalize3(
    V_dir[0] * 0.45 - R[0] * 0.70 + U[0] * 0.25,
    V_dir[1] * 0.45 - R[1] * 0.70 + U[1] * 0.25,
    V_dir[2] * 0.45 - R[2] * 0.70 + U[2] * 0.25,
  );
  const lBot = normalize3(V_dir[0] * 0.35 - U[0] * 0.85, V_dir[1] * 0.35 - U[1] * 0.85, V_dir[2] * 0.35 - U[2] * 0.85);

  const partPalette = getPaletteColorsForPreset(palette, geo.partColors);
  const nT = geo.tris.length / 3;
  const exRgb = existingAlbedo?.rgb ?? null;
  const exRes = existingAlbedo?.res ?? 0;
  const exResM1 = Math.max(1, exRes - 1);

  for (let t = 0; t < nT; t++) {
    const i0 = geo.tris[t * 3];
    const i1 = geo.tris[t * 3 + 1];
    const i2 = geo.tris[t * 3 + 2];

    const x0 = sx[i0], y0 = sy[i0], z0 = sz[i0];
    const x1 = sx[i1], y1 = sy[i1], z1 = sz[i1];
    const x2 = sx[i2], y2 = sy[i2], z2 = sz[i2];

    // Fast frustum rejection for macro segment cameras (skips ~70% of out-of-frame triangles)
    const triMaxX = x0 > x1 ? (x0 > x2 ? x0 : x2) : (x1 > x2 ? x1 : x2);
    if (triMaxX < 0) continue;
    const triMinX = x0 < x1 ? (x0 < x2 ? x0 : x2) : (x1 < x2 ? x1 : x2);
    if (triMinX > sizeM1) continue;
    const triMaxY = y0 > y1 ? (y0 > y2 ? y0 : y2) : (y1 > y2 ? y1 : y2);
    if (triMaxY < 0) continue;
    const triMinY = y0 < y1 ? (y0 < y2 ? y0 : y2) : (y1 < y2 ? y1 : y2);
    if (triMinY > sizeM1) continue;

    const xa = triMinX < 0 ? 0 : Math.floor(triMinX);
    const xb = triMaxX > sizeM1 ? sizeM1 : Math.ceil(triMaxX);
    const ya = triMinY < 0 ? 0 : Math.floor(triMinY);
    const yb = triMaxY > sizeM1 ? sizeM1 : Math.ceil(triMaxY);
    if (xb < xa || yb < ya) continue;

    const dy12 = y1 - y2;
    const dx21 = x2 - x1;
    const dy20 = y2 - y0;
    const dx02 = x0 - x2;
    const d = dy12 * dx02 + dx21 * (y0 - y2);
    if (Math.abs(d) < 1e-4) continue;
    const invD = 1 / d;
    const pId = geo.vpart[i0];
    const baseRgb = partPalette[pId % partPalette.length];

    const u0 = geo.uvs[i0 * 2], v0 = geo.uvs[i0 * 2 + 1];
    const u1 = geo.uvs[i1 * 2], v1 = geo.uvs[i1 * 2 + 1];
    const u2 = geo.uvs[i2 * 2], v2 = geo.uvs[i2 * 2 + 1];

    const vn0x = geo.vnorm[i0 * 3], vn0y = geo.vnorm[i0 * 3 + 1], vn0z = geo.vnorm[i0 * 3 + 2];
    const vn1x = geo.vnorm[i1 * 3], vn1y = geo.vnorm[i1 * 3 + 1], vn1z = geo.vnorm[i1 * 3 + 2];
    const vn2x = geo.vnorm[i2 * 3], vn2y = geo.vnorm[i2 * 3 + 1], vn2z = geo.vnorm[i2 * 3 + 2];
    const vc0 = vcurv[i0], vc1 = vcurv[i1], vc2 = vcurv[i2];
    const va0 = vao[i0], va1 = vao[i1], va2 = vao[i2];
    const vx0 = geo.verts[i0 * 3], vy0 = geo.verts[i0 * 3 + 1], vz0 = geo.verts[i0 * 3 + 2];
    const vx1 = geo.verts[i1 * 3], vy1 = geo.verts[i1 * 3 + 1], vz1 = geo.verts[i1 * 3 + 2];
    const vx2 = geo.verts[i2 * 3], vy2 = geo.verts[i2 * 3 + 1], vz2 = geo.verts[i2 * 3 + 2];
    const lk0 = lKey[0], lk1 = lKey[1], lk2 = lKey[2];
    const lf0 = lFill[0], lf1 = lFill[1], lf2 = lFill[2];
    const lb0 = lBot[0], lb1 = lBot[1], lb2 = lBot[2];
    const bR = baseRgb[0], bG = baseRgb[1], bB = baseRgb[2];
    const dr0 = viewExposureDrift[0], dr1 = viewExposureDrift[1], dr2 = viewExposureDrift[2];

    for (let py = ya; py <= yb; py++) {
      const rowOff = py * size;
      const pyy2 = py - y2;
      const w0Base = dx21 * pyy2;
      const w1Base = dx02 * pyy2;
      for (let px = xa; px <= xb; px++) {
        const pxx2 = px - x2;
        const w0 = (dy12 * pxx2 + w0Base) * invD;
        const w1 = (dy20 * pxx2 + w1Base) * invD;
        const w2 = 1 - w0 - w1;
        if (w0 < -1e-4 || w1 < -1e-4 || w2 < -1e-4) continue;

        const zz = w0 * z0 + w1 * z1 + w2 * z2;
        const idx = rowOff + px;
        if (zz <= zbuf[idx]) continue;
        zbuf[idx] = zz;
        cmask[idx] = 255;
        partBuf[idx] = pId;

        const nx = w0 * vn0x + w1 * vn1x + w2 * vn2x;
        const ny = w0 * vn0y + w1 * vn1y + w2 * vn2y;
        const nz = w0 * vn0z + w1 * vn1z + w2 * vn2z;
        const invNl = 1 / (Math.sqrt(nx * nx + ny * ny + nz * nz) || 1);
        const nnx = nx * invNl, nny = ny * invNl, nnz = nz * invNl;

        const cc = w0 * vc0 + w1 * vc1 + w2 * vc2;
        const aoV = w0 * va0 + w1 * va1 + w2 * va2;

        const dKey = Math.max(0, nnx * lk0 + nny * lk1 + nnz * lk2);
        const dFill = Math.max(0, nnx * lf0 + nny * lf1 + nnz * lf2);
        const dBot = Math.max(0, nnx * lb0 + nny * lb1 + nnz * lb2);

        const aoClamp = aoV < 0 ? 0 : aoV > 1 ? 1 : aoV;
        const sh = (0.36 + 0.48 * dKey + 0.22 * dFill + 0.12 * dBot) * (0.45 + 0.55 * aoClamp);
        const clayRaw = Math.round(166 * sh + (cc >= 0 ? cc * 42 : cc * 65));
        const clayVal = clayRaw < 22 ? 22 : clayRaw > 248 ? 248 : clayRaw;

        const idx3 = idx * 3;
        clayRgb[idx3] = clayVal;
        clayRgb[idx3 + 1] = clayVal;
        clayRgb[idx3 + 2] = clayVal;

        if (exRgb && exRes > 1) {
          // Bilinear UV sampling from high-res model Albedo for razor-sharp macro frames!
          const uuRaw = w0 * u0 + w1 * u1 + w2 * u2;
          const vvRaw = w0 * v0 + w1 * v1 + w2 * v2;
          const uu = uuRaw < 0 ? 0 : uuRaw > 1 ? 1 : uuRaw;
          const vv = vvRaw < 0 ? 0 : vvRaw > 1 ? 1 : vvRaw;
          const fx = uu * exResM1;
          const fy = (1 - vv) * exResM1;
          const x0t = fx | 0;
          const y0t = fy | 0;
          const x1t = x0t < exResM1 ? x0t + 1 : exResM1;
          const y1t = y0t < exResM1 ? y0t + 1 : exResM1;
          const wx = fx - x0t;
          const wy = fy - y0t;
          const omx = 1 - wx;
          const omy = 1 - wy;
          const w00 = omx * omy;
          const w10 = wx * omy;
          const w01 = omx * wy;
          const w11 = wx * wy;
          const r0t = y0t * exRes;
          const r1t = y1t * exRes;
          const i00 = (r0t + x0t) * 3;
          const i10 = (r0t + x1t) * 3;
          const i01 = (r1t + x0t) * 3;
          const i11 = (r1t + x1t) * 3;
          paintedRgb[idx3] = exRgb[i00] * w00 + exRgb[i10] * w10 + exRgb[i01] * w01 + exRgb[i11] * w11;
          paintedRgb[idx3 + 1] =
            exRgb[i00 + 1] * w00 + exRgb[i10 + 1] * w10 + exRgb[i01 + 1] * w01 + exRgb[i11 + 1] * w11;
          paintedRgb[idx3 + 2] =
            exRgb[i00 + 2] * w00 + exRgb[i10 + 2] * w10 + exRgb[i01 + 2] * w01 + exRgb[i11 + 2] * w11;
        } else {
          // Universal studio template paint with micro grain, edge lift & subtle view WB drift
          const wx3 = w0 * vx0 + w1 * vx1 + w2 * vx2;
          const wy3 = w0 * vy0 + w1 * vy1 + w2 * vy2;
          const wz3 = w0 * vz0 + w1 * vz1 + w2 * vz2;
          const grain = (Math.sin(wx3 * 190 + wz3 * 170) * Math.cos(wy3 * 210 - wx3 * 130)) * 5.0;
          const edgeLift = cc > 0.12 ? cc * 14.0 : cc * 20.0;
          const shade = 0.88 + 0.16 * dKey * (0.65 + 0.35 * aoV);

          const pR = bR * shade + edgeLift + grain + dr0 + dr1;
          const pG = bG * shade + edgeLift + grain + dr0;
          const pB = bB * shade + edgeLift + grain + dr0 + dr2;
          paintedRgb[idx3] = pR < 4 ? 4 : pR > 252 ? 252 : pR;
          paintedRgb[idx3 + 1] = pG < 4 ? 4 : pG > 252 ? 252 : pG;
          paintedRgb[idx3 + 2] = pB < 4 ? 4 : pB > 252 ? 252 : pB;
        }
      }
    }
  }

  return {
    name,
    label,
    segment,
    ctr,
    R,
    U,
    V_dir,
    span,
    size,
    zbuf,
    cmask,
    partBuf,
    clayRgb,
    paintedRgb,
    cmaskClean: new Uint8Array(size * size),
    djAtt: new Float32Array(size * size).fill(1),
    tier,
    boost,
  };
}

function getPaletteColorsForPreset(
  preset: ProPBRPalettePreset,
  defaultPartColors: [number, number, number][],
): [number, number, number][] {
  if (preset === 'neutral-studio') {
    return defaultPartColors;
  }
  if (preset === 'stylized-character') {
    return [
      [216, 208, 204],
      [62, 68, 82],
      [196, 152, 138],
      [92, 102, 122],
      [234, 232, 228],
      [152, 118, 128],
      [74, 82, 98],
      [208, 188, 174],
      [112, 124, 144],
      [176, 166, 162],
    ];
  }
  if (preset === 'hard-surface-metal') {
    return [
      [72, 78, 88],
      [158, 166, 180],
      [194, 136, 82],
      [96, 104, 116],
      [48, 52, 60],
      [186, 194, 206],
      [208, 164, 76],
      [206, 212, 220],
      [142, 150, 164],
      [178, 134, 92],
    ];
  }
  if (preset === 'organic-fabric') {
    return [
      [164, 154, 144],
      [88, 82, 78],
      [132, 118, 104],
      [196, 188, 178],
      [68, 64, 62],
      [148, 136, 126],
      [114, 104, 96],
      [212, 206, 198],
      [98, 92, 86],
      [176, 162, 148],
    ];
  }
  // ceramic-studio
  return [
    [224, 222, 218],
    [198, 194, 188],
    [168, 164, 158],
    [238, 236, 232],
    [82, 86, 94],
    [212, 208, 202],
    [186, 158, 124],
    [244, 242, 238],
    [228, 224, 218],
    [194, 174, 144],
  ];
}

/**
 * ProPBRPainter Module 3A: MVPaint Unprojection Reduction Algorithm (URA).
 * Excludes both sides of Z-buffer depth cliffs (eroded by erodeCliffPx) so smeared edges
 * become clean holes for Geodesic Curvature-Barrier UV Inpainting.
 */
export function computeUraCleanMask(
  zbuf: Float32Array,
  cmask: Uint8Array,
  size: number,
  jumpThresh = 0.045,
  erodeCliffPx = 2,
): Uint8Array {
  const N = size * size;
  let zMinVal = 1e9;
  for (let i = 0; i < N; i++) {
    if (cmask[i] > 127 && zbuf[i] < zMinVal) zMinVal = zbuf[i];
  }
  if (zMinVal > 1e8) zMinVal = -1;

  const cliff = new Uint8Array(N);
  const r = 1;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const idx = y * size + x;
      if (cmask[idx] <= 127) continue;
      let zMax = -1e9;
      let zMin = 1e9;
      for (let dy = -r; dy <= r; dy++) {
        const ny = y + dy;
        if (ny < 0 || ny >= size) continue;
        for (let dx = -r; dx <= r; dx++) {
          const nx = x + dx;
          if (nx < 0 || nx >= size) continue;
          const nIdx = ny * size + nx;
          const zv = cmask[nIdx] > 127 ? zbuf[nIdx] : zMinVal;
          if (zv > zMax) zMax = zv;
          if (zv < zMin) zMin = zv;
        }
      }
      if (zMax - zMin > jumpThresh) {
        cliff[idx] = 1;
      }
    }
  }

  // Dilate cliff by erodeCliffPx
  let cliffDil = cliff;
  for (let it = 0; it < erodeCliffPx; it++) {
    const next = new Uint8Array(cliffDil);
    for (let y = 1; y < size - 1; y++) {
      for (let x = 1; x < size - 1; x++) {
        const idx = y * size + x;
        if (
          cliffDil[idx] ||
          cliffDil[idx - 1] ||
          cliffDil[idx + 1] ||
          cliffDil[idx - size] ||
          cliffDil[idx + size]
        ) {
          next[idx] = 1;
        }
      }
    }
    cliffDil = next;
  }

  // Erode valid silhouette mask by max(2, erodeCliffPx)
  let erMask = new Uint8Array(N);
  for (let i = 0; i < N; i++) erMask[i] = cmask[i] > 127 ? 1 : 0;
  const erIters = Math.max(1, erodeCliffPx);
  for (let it = 0; it < erIters; it++) {
    const next = new Uint8Array(N);
    for (let y = 1; y < size - 1; y++) {
      for (let x = 1; x < size - 1; x++) {
        const idx = y * size + x;
        if (
          erMask[idx] &&
          erMask[idx - 1] &&
          erMask[idx + 1] &&
          erMask[idx - size] &&
          erMask[idx + size]
        ) {
          next[idx] = 1;
        }
      }
    }
    erMask = next;
  }

  const out = new Uint8Array(N);
  for (let i = 0; i < N; i++) {
    out[i] = erMask[i] && !cliffDil[i] ? 1 : 0;
  }
  return out;
}

export function computeSoftDepthJumpAttenuation(
  zbuf: Float32Array,
  cmask: Uint8Array,
  size: number,
  jumpThresh = 0.04,
  minAtt = 0.05,
): Float32Array {
  const N = size * size;
  const att = new Float32Array(N);
  att.fill(1.0);
  const r = 1;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const idx = y * size + x;
      if (cmask[idx] <= 127) continue;
      let zMax = -1e9;
      for (let dy = -r; dy <= r; dy++) {
        const ny = y + dy;
        if (ny < 0 || ny >= size) continue;
        for (let dx = -r; dx <= r; dx++) {
          const nx = x + dx;
          if (nx < 0 || nx >= size) continue;
          const nIdx = ny * size + nx;
          if (cmask[nIdx] > 127 && zbuf[nIdx] > zMax) zMax = zbuf[nIdx];
        }
      }
      if (zMax - zbuf[idx] > jumpThresh) {
        att[idx] = minAtt;
      }
    }
  }
  return att;
}

// Fast CIELAB conversions (D65) matching OpenCV Lab scale (L: 0..100, a/b: -128..127)
function rgbToLab(r: number, g: number, b: number): [number, number, number] {
  let rl = r / 255;
  let gl = g / 255;
  let bl = b / 255;
  rl = rl > 0.04045 ? Math.pow((rl + 0.055) / 1.055, 2.4) : rl / 12.92;
  gl = gl > 0.04045 ? Math.pow((gl + 0.055) / 1.055, 2.4) : gl / 12.92;
  bl = bl > 0.04045 ? Math.pow((bl + 0.055) / 1.055, 2.4) : bl / 12.92;

  const X = (rl * 0.4124564 + gl * 0.3575761 + bl * 0.1804375) / 0.95047;
  const Y = rl * 0.2126729 + gl * 0.7151522 + bl * 0.0721750;
  const Z = (rl * 0.0193339 + gl * 0.1191920 + bl * 0.9503041) / 1.08883;

  const f = (t: number) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  const fx = f(X), fy = f(Y), fz = f(Z);
  return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
}

function labToRgb(L: number, a: number, b: number): [number, number, number] {
  const fy = (L + 16) / 116;
  const fx = a / 500 + fy;
  const fz = fy - b / 200;

  const invF = (t: number) => {
    const t3 = t * t * t;
    return t3 > 0.008856 ? t3 : (t - 16 / 116) / 7.787;
  };
  const X = invF(fx) * 0.95047;
  const Y = invF(fy);
  const Z = invF(fz) * 1.08883;

  let rl = X * 3.2404542 - Y * 1.5371385 - Z * 0.4985314;
  let gl = -X * 0.9692660 + Y * 1.8760108 + Z * 0.0415560;
  let bl = X * 0.0556434 - Y * 0.2040259 + Z * 1.0572252;

  const gamma = (c: number) => {
    const v = clamp(c, 0, 1);
    return v > 0.0031308 ? 1.055 * Math.pow(v, 1 / 2.4) - 0.055 : 12.92 * v;
  };
  return [gamma(rl) * 255, gamma(gl) * 255, gamma(bl) * 255];
}

function medianOf(arr: number[]): number {
  if (arr.length === 0) return 0;
  const s = arr.slice().sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
}

/**
 * ProPBRPainter Module 2B: Cross-view CIELAB exposure & white-balance harmonization
 * across overlapping 3D surface texels (Waechter 2014 / LumiTex principle).
 */
export function harmonizeViewsExposureLab(
  validP: Float32Array,
  validN: Float32Array,
  views: OrthoCameraView[],
  anchorIdx = 0,
  maxLShift = 10.0,
  maxAbShift = 6.0,
  validPart?: Uint8Array,
): { name: string; dL: number; da: number; db: number; overlap: number }[] {
  const M = validP.length / 3;
  const zTol = 0.05;
  const minDot = 0.26;

  const visMasks: Uint8Array[] = [];
  const sampledLabs: Float32Array[] = [];

  for (const v of views) {
    const vis = new Uint8Array(M);
    const labs = new Float32Array(M * 3);
    const { ctr, R, U, V_dir, span, size, zbuf, cmaskClean, partBuf, paintedRgb } = v;
    for (let i = 0; i < M; i++) {
      const dot = validN[i * 3] * V_dir[0] + validN[i * 3 + 1] * V_dir[1] + validN[i * 3 + 2] * V_dir[2];
      if (dot <= minDot) continue;
      const rx = validP[i * 3] - ctr[0];
      const ry = validP[i * 3 + 1] - ctr[1];
      const rz = validP[i * 3 + 2] - ctr[2];
      const ix = Math.round(((rx * R[0] + ry * R[1] + rz * R[2]) / span + 0.5) * (size - 1));
      const iy = Math.round((-(rx * U[0] + ry * U[1] + rz * U[2]) / span + 0.5) * (size - 1));
      if (ix < 0 || ix >= size || iy < 0 || iy >= size) continue;
      const sz = rx * V_dir[0] + ry * V_dir[1] + rz * V_dir[2];
      const pIdx = iy * size + ix;
      if (!cmaskClean[pIdx] || sz < zbuf[pIdx] - zTol) continue;
      if (validPart && partBuf && partBuf[pIdx] !== validPart[i]) continue;

      vis[i] = 1;
      const [L, a, b] = rgbToLab(paintedRgb[pIdx * 3], paintedRgb[pIdx * 3 + 1], paintedRgb[pIdx * 3 + 2]);
      labs[i * 3] = L;
      labs[i * 3 + 1] = a;
      labs[i * 3 + 2] = b;
    }
    visMasks.push(vis);
    sampledLabs.push(labs);
  }

  const refSum = new Float32Array(M * 3);
  const refCnt = new Int32Array(M);
  for (let i = 0; i < M; i++) {
    if (visMasks[anchorIdx][i]) {
      refSum[i * 3] = sampledLabs[anchorIdx][i * 3];
      refSum[i * 3 + 1] = sampledLabs[anchorIdx][i * 3 + 1];
      refSum[i * 3 + 2] = sampledLabs[anchorIdx][i * 3 + 2];
      refCnt[i] = 1;
    }
  }

  const report: { name: string; dL: number; da: number; db: number; overlap: number }[] = views.map((v) => ({
    name: v.name,
    dL: 0,
    da: 0,
    db: 0,
    overlap: 0,
  }));

  for (let vi = 0; vi < views.length; vi++) {
    if (vi === anchorIdx) continue;
    const dLs: number[] = [];
    const das: number[] = [];
    const dbs: number[] = [];
    for (let i = 0; i < M; i++) {
      if (visMasks[vi][i] && refCnt[i] > 0) {
        const inv = 1 / refCnt[i];
        dLs.push(refSum[i * 3] * inv - sampledLabs[vi][i * 3]);
        das.push(refSum[i * 3 + 1] * inv - sampledLabs[vi][i * 3 + 1]);
        dbs.push(refSum[i * 3 + 2] * inv - sampledLabs[vi][i * 3 + 2]);
      }
    }

    let dL = 0, da = 0, db = 0;
    if (dLs.length >= 40) {
      dL = clamp(medianOf(dLs), -maxLShift, maxLShift);
      da = clamp(medianOf(das), -maxAbShift, maxAbShift);
      db = clamp(medianOf(dbs), -maxAbShift, maxAbShift);

      const rgb = views[vi].paintedRgb;
      const totalPx = views[vi].size * views[vi].size;
      for (let p = 0; p < totalPx; p++) {
        if (views[vi].cmask[p] <= 127) continue;
        const [L, a, b] = rgbToLab(rgb[p * 3], rgb[p * 3 + 1], rgb[p * 3 + 2]);
        const [nr, ng, nb] = labToRgb(clamp(L + dL, 0, 100), clamp(a + da, -128, 127), clamp(b + db, -128, 127));
        rgb[p * 3] = nr;
        rgb[p * 3 + 1] = ng;
        rgb[p * 3 + 2] = nb;
      }
    }

    report[vi] = {
      name: views[vi].name,
      dL: Number(dL.toFixed(2)),
      da: Number(da.toFixed(2)),
      db: Number(db.toFixed(2)),
      overlap: dLs.length,
    };

    for (let i = 0; i < M; i++) {
      if (visMasks[vi][i]) {
        refSum[i * 3] += sampledLabs[vi][i * 3] + dL;
        refSum[i * 3 + 1] += sampledLabs[vi][i * 3 + 1] + da;
        refSum[i * 3 + 2] += sampledLabs[vi][i * 3 + 2] + db;
        refCnt[i]++;
      }
    }
  }

  return report;
}

/**
 * Fast separable edge-aware bilateral LF / HF split on a 2D view image
 * with strict Part-ID barrier so touching materials never bleed LF colors across borders.
 */
function splitEdgeAwareLFHF(
  img: Float32Array,
  cmask: Uint8Array,
  partBuf: Uint8Array | undefined,
  size: number,
  sigmaColor = 28.0,
): { lf: Float32Array; hf: Float32Array } {
  const lf = new Float32Array(img.length);
  const hf = new Float32Array(img.length);
  const inv2Sc2 = 1 / (2 * sigmaColor * sigmaColor);
  const r = 3;

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const idx = y * size + x;
      const idx3 = idx * 3;
      if (cmask[idx] <= 127) {
        lf[idx3] = img[idx3];
        lf[idx3 + 1] = img[idx3 + 1];
        lf[idx3 + 2] = img[idx3 + 2];
        continue;
      }
      const curPart = partBuf ? partBuf[idx] : 0;
      const cr = img[idx3], cg = img[idx3 + 1], cb = img[idx3 + 2];
      let sr = 0, sg = 0, sb = 0, sw = 0;
      for (let dy = -r; dy <= r; dy++) {
        const ny = y + dy;
        if (ny < 0 || ny >= size) continue;
        for (let dx = -r; dx <= r; dx++) {
          const nx = x + dx;
          if (nx < 0 || nx >= size) continue;
          const nIdx = ny * size + nx;
          if (cmask[nIdx] <= 127) continue;
          if (partBuf && partBuf[nIdx] !== curPart) continue;
          const nr = img[nIdx * 3], ng = img[nIdx * 3 + 1], nb = img[nIdx * 3 + 2];
          const dc2 = ((nr - cr) ** 2 + (ng - cg) ** 2 + (nb - cb) ** 2) / 3;
          const ds2 = dx * dx + dy * dy;
          const w = Math.exp(-dc2 * inv2Sc2 - ds2 * 0.08);
          sr += nr * w;
          sg += ng * w;
          sb += nb * w;
          sw += w;
        }
      }
      const invW = sw > 1e-6 ? 1 / sw : 1;
      lf[idx3] = sr * invW;
      lf[idx3 + 1] = sg * invW;
      lf[idx3 + 2] = sb * invW;
      hf[idx3] = cr - lf[idx3];
      hf[idx3 + 1] = cg - lf[idx3 + 1];
      hf[idx3 + 2] = cb - lf[idx3 + 2];
    }
  }
  return { lf, hf };
}

/**
 * ProPBRPainter Module 3B & 3C: Frequency-Separated Multi-Band Per-Texel Projection
 * + Accurate Continuous NI-Tex Uncertainty Quantification (UQ) with thin-feature foreground
 * protection and strict Part-ID isolation barrier!
 */
export function projectPerTexelMultibandAndUQ(
  validP: Float32Array,
  validN: Float32Array,
  views: OrthoCameraView[],
  flags: ProPBRFlags,
  validPart?: Uint8Array,
): {
  color: Float32Array;
  hit: Uint8Array;
  uncertainty: Float32Array;
  cliffRisk: Float32Array;
} {
  const M = validP.length / 3;
  const nV = views.length;
  const minDot = flags.useUraCull ? flags.uraMinDot : 0.14;
  const tierDecay = [1.0, 0.55, 0.25, 0.14, 0.10];

  const lfList: Float32Array[] = [];
  const hfList: Float32Array[] = [];
  if (flags.useMultiband) {
    for (const v of views) {
      const split = splitEdgeAwareLFHF(v.paintedRgb, v.cmask, v.partBuf, v.size, 28.0);
      lfList.push(split.lf);
      hfList.push(split.hf);
    }
  }

  // First pass: find winner view per texel + accumulate multi-view UQ stats + Z-cliff bleed risk
  const bestView = new Int16Array(M).fill(-1);
  const bestScore = new Float32Array(M);
  const bestCol = new Float32Array(M * 3);
  const maxDot = new Float32Array(M);
  const viewCount = new Uint8Array(M);
  const cliffRisk = new Float32Array(M);
  const uqColSum = new Float32Array(M * 3);
  const uqColSq = new Float32Array(M * 3);
  const uqWSum = new Float32Array(M);

  const sampleBilerpSamePart = (
    arr: Float32Array,
    partBuf: Uint8Array | undefined,
    size: number,
    fx: number,
    fy: number,
    targetPart: number,
    fallbackIdx: number,
  ): [number, number, number] => {
    const x0 = clamp(Math.floor(fx), 0, size - 2);
    const y0 = clamp(Math.floor(fy), 0, size - 2);
    const wx = fx - x0;
    const wy = fy - y0;
    const p00 = y0 * size + x0;
    const p10 = p00 + 1;
    const p01 = p00 + size;
    const p11 = p01 + 1;

    const w00 = !partBuf || targetPart === 255 || partBuf[p00] === targetPart ? (1 - wx) * (1 - wy) : 0;
    const w10 = !partBuf || targetPart === 255 || partBuf[p10] === targetPart ? wx * (1 - wy) : 0;
    const w01 = !partBuf || targetPart === 255 || partBuf[p01] === targetPart ? (1 - wx) * wy : 0;
    const w11 = !partBuf || targetPart === 255 || partBuf[p11] === targetPart ? wx * wy : 0;
    const wSum = w00 + w10 + w01 + w11;

    if (wSum <= 1e-6) {
      const f3 = fallbackIdx * 3;
      return [arr[f3], arr[f3 + 1], arr[f3 + 2]];
    }
    const inv = 1 / wSum;
    const i00 = p00 * 3;
    const i10 = p10 * 3;
    const i01 = p01 * 3;
    const i11 = p11 * 3;
    return [
      (arr[i00] * w00 + arr[i10] * w10 + arr[i01] * w01 + arr[i11] * w11) * inv,
      (arr[i00 + 1] * w00 + arr[i10 + 1] * w10 + arr[i01 + 1] * w01 + arr[i11 + 1] * w11) * inv,
      (arr[i00 + 2] * w00 + arr[i10 + 2] * w10 + arr[i01 + 2] * w01 + arr[i11 + 2] * w11) * inv,
    ];
  };

  for (let vi = 0; vi < nV; vi++) {
    const v = views[vi];
    const decay = tierDecay[Math.min(v.tier, tierDecay.length - 1)];
    const { ctr, R, U, V_dir, span, size, zbuf, cmask, cmaskClean, partBuf, djAtt, paintedRgb, boost } = v;
    const zTol = Math.max(0.032, (span / size) * 2.2);

    for (let i = 0; i < M; i++) {
      const dot = validN[i * 3] * V_dir[0] + validN[i * 3 + 1] * V_dir[1] + validN[i * 3 + 2] * V_dir[2];
      if (dot <= minDot) continue;
      const rx = validP[i * 3] - ctr[0];
      const ry = validP[i * 3 + 1] - ctr[1];
      const rz = validP[i * 3 + 2] - ctr[2];
      const fx = ((rx * R[0] + ry * R[1] + rz * R[2]) / span + 0.5) * (size - 1);
      const fy = (-(rx * U[0] + ry * U[1] + rz * U[2]) / span + 0.5) * (size - 1);
      const ix = Math.round(fx);
      const iy = Math.round(fy);
      if (ix < 0 || ix >= size || iy < 0 || iy >= size) continue;
      const sz = rx * V_dir[0] + ry * V_dir[1] + rz * V_dir[2];
      const pIdx = iy * size + ix;
      if (cmask[pIdx] <= 127 || sz < zbuf[pIdx] - zTol) continue;

      const targetPart = validPart ? validPart[i] : 255;
      if (validPart && partBuf && partBuf[pIdx] !== targetPart) continue;

      // Track Z-cliff occlusion risk (background behind a foreground occluder has djAtt < 0.5)
      if (djAtt[pIdx] < 0.5) {
        const risk = clamp((1.0 - djAtt[pIdx]) * (1.15 - dot * 0.4), 0, 1);
        if (risk > cliffRisk[i]) cliffRisk[i] = risk;
      }

      // Thin foreground features (hands, weapons, ribbons, hair tips) have cmaskClean === 0 ONLY from
      // silhouette erosion against empty background (djAtt === 1.0). Preserve them with soft weight
      // while strictly culling background pixels occluded behind a foreground Z-cliff (djAtt < 0.5)!
      const isClean = cmaskClean[pIdx] === 1;
      if (!isClean && djAtt[pIdx] < 0.5) continue;
      const silFactor = isClean ? 1.0 : 0.42;

      const dClamped = clamp(dot, 0, 1);
      const sc = Math.pow(dClamped, 3.6) * djAtt[pIdx] * boost * decay * silFactor;
      const [cr, cg, cb] = sampleBilerpSamePart(
        paintedRgb,
        partBuf,
        size,
        clamp(fx, 0, size - 2.001),
        clamp(fy, 0, size - 2.001),
        targetPart,
        pIdx,
      );

      if (sc > bestScore[i]) {
        bestScore[i] = sc;
        bestView[i] = vi;
        bestCol[i * 3] = cr;
        bestCol[i * 3 + 1] = cg;
        bestCol[i * 3 + 2] = cb;
      }
      if (dot > maxDot[i]) maxDot[i] = dot;
      if (viewCount[i] < 255) viewCount[i]++;

      uqColSum[i * 3] += cr * sc;
      uqColSum[i * 3 + 1] += cg * sc;
      uqColSum[i * 3 + 2] += cb * sc;
      uqColSq[i * 3] += cr * cr * sc;
      uqColSq[i * 3 + 1] += cg * cg * sc;
      uqColSq[i * 3 + 2] += cb * cb * sc;
      uqWSum[i] += sc;
    }
  }

  // Second pass: Multi-band LF + Anti-ghosting HF fusion
  const accLf = new Float32Array(M * 3);
  const accWLf = new Float32Array(M);
  const accHf = new Float32Array(M * 3);
  const accWHf = new Float32Array(M);
  const inv2Lf = 1 / (2 * 52 * 52);
  const inv2Hf = 1 / (2 * 18 * 18);

  for (let vi = 0; vi < nV; vi++) {
    const v = views[vi];
    const decay = tierDecay[Math.min(v.tier, tierDecay.length - 1)];
    const { ctr, R, U, V_dir, span, size, zbuf, cmask, cmaskClean, partBuf, djAtt, paintedRgb, boost } = v;
    const zTol = Math.max(0.032, (span / size) * 2.2);
    const pLf = flags.useMultiband ? lfList[vi] : paintedRgb;
    const pHf = flags.useMultiband ? hfList[vi] : null;

    for (let i = 0; i < M; i++) {
      if (bestView[i] < 0) continue;
      const dot = validN[i * 3] * V_dir[0] + validN[i * 3 + 1] * V_dir[1] + validN[i * 3 + 2] * V_dir[2];
      if (dot <= minDot) continue;
      const rx = validP[i * 3] - ctr[0];
      const ry = validP[i * 3 + 1] - ctr[1];
      const rz = validP[i * 3 + 2] - ctr[2];
      const fx = ((rx * R[0] + ry * R[1] + rz * R[2]) / span + 0.5) * (size - 1);
      const fy = (-(rx * U[0] + ry * U[1] + rz * U[2]) / span + 0.5) * (size - 1);
      const ix = Math.round(fx);
      const iy = Math.round(fy);
      if (ix < 0 || ix >= size || iy < 0 || iy >= size) continue;
      const sz = rx * V_dir[0] + ry * V_dir[1] + rz * V_dir[2];
      const pIdx = iy * size + ix;
      if (cmask[pIdx] <= 127 || sz < zbuf[pIdx] - zTol) continue;
      const isClean = cmaskClean[pIdx] === 1;
      if (!isClean && djAtt[pIdx] < 0.5) continue;
      const targetPart = validPart ? validPart[i] : 255;
      if (validPart && partBuf && partBuf[pIdx] !== targetPart) continue;

      const silFactor = isClean ? 1.0 : 0.42;
      const dClamped = clamp(dot, 0, 1);
      const wLfBase = Math.pow(dClamped, 3.2) * djAtt[pIdx] * boost * decay * silFactor;
      const wHfBase = Math.pow(dClamped, 18.0) * djAtt[pIdx] * boost * decay * silFactor;

      const sfx = clamp(fx, 0, size - 2.001);
      const sfy = clamp(fy, 0, size - 2.001);
      const [cr, cg, cb] = sampleBilerpSamePart(paintedRgb, partBuf, size, sfx, sfy, targetPart, pIdx);
      const diffSq = ((cr - bestCol[i * 3]) ** 2 + (cg - bestCol[i * 3 + 1]) ** 2 + (cb - bestCol[i * 3 + 2]) ** 2) / 3;

      const isWinner = bestView[i] === vi;
      const agreeLf = isWinner ? 1.0 : Math.exp(-diffSq * inv2Lf);
      const wLf = wLfBase * agreeLf;
      const [lr, lg, lb] = sampleBilerpSamePart(pLf, partBuf, size, sfx, sfy, targetPart, pIdx);
      accLf[i * 3] += lr * wLf;
      accLf[i * 3 + 1] += lg * wLf;
      accLf[i * 3 + 2] += lb * wLf;
      accWLf[i] += wLf;

      if (pHf) {
        const agreeHf = isWinner ? 1.0 : Math.exp(-diffSq * inv2Hf);
        const wHf = wHfBase * agreeHf;
        const [hr, hg, hb] = sampleBilerpSamePart(pHf, partBuf, size, sfx, sfy, targetPart, pIdx);
        accHf[i * 3] += hr * wHf;
        accHf[i * 3 + 1] += hg * wHf;
        accHf[i * 3 + 2] += hb * wHf;
        accWHf[i] += wHf;
      }
    }
  }

  const outColor = new Float32Array(M * 3);
  const hit = new Uint8Array(M);
  const uncertainty = new Float32Array(M);

  for (let i = 0; i < M; i++) {
    if (bestView[i] >= 0 && accWLf[i] > 1e-8) {
      hit[i] = 1;
      const invLf = 1 / accWLf[i];
      let r = accLf[i * 3] * invLf;
      let g = accLf[i * 3 + 1] * invLf;
      let b = accLf[i * 3 + 2] * invLf;
      if (flags.useMultiband && accWHf[i] > 1e-8) {
        const invHf = 1 / accWHf[i];
        r += accHf[i * 3] * invHf;
        g += accHf[i * 3 + 1] * invHf;
        b += accHf[i * 3 + 2] * invHf;
      }
      outColor[i * 3] = clamp(r, 0, 255);
      outColor[i * 3 + 1] = clamp(g, 0, 255);
      outColor[i * 3 + 2] = clamp(b, 0, 255);

      const invU = 1 / Math.max(1e-8, uqWSum[i]);
      const mr = uqColSum[i * 3] * invU;
      const mg = uqColSum[i * 3 + 1] * invU;
      const mb = uqColSum[i * 3 + 2] * invU;
      const varCol =
        (Math.max(0, uqColSq[i * 3] * invU - mr * mr) +
          Math.max(0, uqColSq[i * 3 + 1] * invU - mg * mg) +
          Math.max(0, uqColSq[i * 3 + 2] * invU - mb * mb)) /
        3;
      const colorStd = Math.sqrt(varCol);
      const grazingU = clamp(1.0 - (maxDot[i] - 0.14) / 0.72, 0, 1);
      const redundancyU = viewCount[i] <= 1 ? 0.34 : viewCount[i] === 2 ? 0.12 : 0.0;
      const conflictU = clamp(colorStd / 42.0, 0, 1);
      const cliffU = cliffRisk[i] * 0.28;
      uncertainty[i] = clamp(0.42 * grazingU + 0.24 * redundancyU + 0.26 * conflictU + cliffU, 0.02, 0.94);
    } else {
      hit[i] = 0;
      uncertainty[i] = 1.0;
    }
  }

  return { color: outColor, hit, uncertainty, cliffRisk };
}

function describeCameraDirection(dir: [number, number, number]): string {
  const [x, y, z] = dir;
  const vert = y > 0.45 ? 'Top' : y < -0.25 ? 'Under-Cut' : 'Mid';
  const fb = z > 0.28 ? 'Front' : z < -0.28 ? 'Back' : '';
  const lr = x > 0.28 ? 'Right' : x < -0.28 ? 'Left' : '';
  const horiz = [fb, lr].filter(Boolean).join('-');
  return horiz ? `${vert} ${horiz}` : vert === 'Top' ? 'Top Zenith' : vert === 'Under-Cut' ? 'Bottom Nadir' : 'Equatorial';
}

/**
 * ProPBRPainter Module 3D: Non-cancelling NI-Tex Blind-Zone Detector.
 * Evaluates a full Fibonacci sphere (including upward under-cut angles) so symmetric
 * blind zones (e.g., left & right armpits or under-skirt) never cancel out to [0,0,0]!
 */
export function detectTopBlindZones(
  validP: Float32Array,
  validN: Float32Array,
  uncertainty: Float32Array,
  hit: Uint8Array,
  minU = 0.62,
  maxZones = 3,
): CameraSuggestion[] {
  const M = hit.length;
  const badIndices: number[] = [];
  for (let i = 0; i < M; i++) {
    if (!hit[i] || uncertainty[i] >= minU) {
      badIndices.push(i);
    }
  }
  const badCount = badIndices.length;
  if (badCount === 0) return [];

  // Subsample bad texels for fast full-sphere scoring
  const stride = Math.max(1, Math.floor(badCount / 2400));
  const sampleIdx: number[] = [];
  for (let k = 0; k < badCount; k += stride) sampleIdx.push(badIndices[k]);
  const S = sampleIdx.length;

  const candidates = fibonacciSphereDirections(56, -0.82, 0.995);
  const covered = new Uint8Array(S);
  const results: CameraSuggestion[] = [];
  const chosenDirs: [number, number, number][] = [];

  for (let z = 0; z < maxZones; z++) {
    let bestDir: [number, number, number] | null = null;
    let bestScore = 0;
    let bestHits = 0;
    let bestCx = 0, bestCy = 0, bestCz = 0;

    for (const dir of candidates) {
      // Require angular separation (> 40°) from already-selected blind-zone cameras
      let tooClose = false;
      for (const prev of chosenDirs) {
        if (dir[0] * prev[0] + dir[1] * prev[1] + dir[2] * prev[2] > 0.76) {
          tooClose = true;
          break;
        }
      }
      if (tooClose) continue;

      let score = 0;
      let hits = 0;
      let cx = 0, cy = 0, cz = 0;
      for (let si = 0; si < S; si++) {
        if (covered[si]) continue;
        const idx = sampleIdx[si];
        const dot =
          validN[idx * 3] * dir[0] +
          validN[idx * 3 + 1] * dir[1] +
          validN[idx * 3 + 2] * dir[2];
        if (dot > 0.34) {
          const w = (!hit[idx] ? 1.5 : uncertainty[idx]) * dot;
          score += w;
          hits++;
          cx += validP[idx * 3];
          cy += validP[idx * 3 + 1];
          cz += validP[idx * 3 + 2];
        }
      }

      if (score > bestScore && hits >= 4) {
        bestScore = score;
        bestHits = hits;
        bestDir = dir;
        bestCx = cx / hits;
        bestCy = cy / hits;
        bestCz = cz / hits;
      }
    }

    if (!bestDir) break;
    chosenDirs.push(bestDir);

    // Mark covered so next zone finds a distinct blind pocket
    for (let si = 0; si < S; si++) {
      if (covered[si]) continue;
      const idx = sampleIdx[si];
      const dot =
        validN[idx * 3] * bestDir[0] +
        validN[idx * 3 + 1] * bestDir[1] +
        validN[idx * 3 + 2] * bestDir[2];
      if (dot > 0.34) covered[si] = 1;
    }

    const estTexels = Math.min(badCount, Math.round(bestHits * stride));
    results.push({
      direction: [
        Number(bestDir[0].toFixed(3)),
        Number(bestDir[1].toFixed(3)),
        Number(bestDir[2].toFixed(3)),
      ],
      label: describeCameraDirection(bestDir),
      badTexels: badCount,
      badPct: Number(((100 * badCount) / Math.max(1, M)).toFixed(1)),
      wouldCoverTexels: estTexels,
      wouldCoverPct: Number(((100 * bestHits) / Math.max(1, S)).toFixed(1)),
      centroid: [
        Number(bestCx.toFixed(3)),
        Number(bestCy.toFixed(3)),
        Number(bestCz.toFixed(3)),
      ],
    });
  }

  return results;
}

/**
 * ProPBRPainter Module 3D: NI-Tex active next-camera suggestion (top blind pocket).
 */
export function suggestNextCamera(
  validP: Float32Array,
  validN: Float32Array,
  uncertainty: Float32Array,
  hit: Uint8Array,
  minU = 0.62,
): CameraSuggestion | null {
  const zones = detectTopBlindZones(validP, validN, uncertainty, hit, minU, 1);
  return zones[0] ?? null;
}

/**
 * ProPBRPainter Module 4A: Directed Upwind Convex-to-Concave Geodesic Curvature-Barrier UV Inpainting
 * (MVPaint S3I / VideoTex concept from pro_pbr_painter.py v3.2).
 */
export function geodesicBarrierUVInpaint(
  albRgb: Float32Array,
  holeMask: Uint8Array,
  uvGeo: UVGeometryBuffers,
  nIters = 40,
  nrmSharpness = 4.0,
): { filledCount: number; remainingHoles: number } {
  const { res, P, N, curv, ao, partId, valMask } = uvGeo;
  const totalPx = res * res;
  const filled = new Uint8Array(totalPx);
  let openHoles: number[] = [];

  for (let y = 1; y < res - 1; y++) {
    const rowOff = y * res;
    for (let x = 1; x < res - 1; x++) {
      const i = rowOff + x;
      if (valMask[i] && !holeMask[i]) filled[i] = 1;
      else if (valMask[i] && holeMask[i]) openHoles.push(i);
    }
  }
  const initialHoles = openHoles.length;
  if (initialHoles === 0) return { filledCount: 0, remainingHoles: 0 };

  const dirs = [-1, 1, -res, res];
  const updatedIdx: number[] = [];
  const updatedR: number[] = [];
  const updatedG: number[] = [];
  const updatedB: number[] = [];

  for (let it = 0; it < nIters && openHoles.length > 0; it++) {
    updatedIdx.length = 0;
    updatedR.length = 0;
    updatedG.length = 0;
    updatedB.length = 0;
    const stillOpen: number[] = [];

    for (let hi = 0; hi < openHoles.length; hi++) {
      const idx = openHoles[hi];
      const curPart = partId[idx];

      // Fast pre-check: only compute geodesic weights if at least 1 same-part neighbor is filled
      let hasNb = false;
      for (let d = 0; d < 4; d++) {
        const nIdx = idx + dirs[d];
        if (filled[nIdx] && partId[nIdx] === curPart) {
          hasNb = true;
          break;
        }
      }
      if (!hasNb) {
        stillOpen.push(idx);
        continue;
      }

      const idx3 = idx * 3;
      const cCur = curv[idx];
      const aCur = ao[idx];
      let ar = 0, ag = 0, ab = 0, aw = 0;

      for (let d = 0; d < 4; d++) {
        const nIdx = idx + dirs[d];
        if (!filled[nIdx] || partId[nIdx] !== curPart) continue;
        const nIdx3 = nIdx * 3;
        const ddx = P[idx3] - P[nIdx3];
        const ddy = P[idx3 + 1] - P[nIdx3 + 1];
        const ddz = P[idx3 + 2] - P[nIdx3 + 2];
        const d3 = Math.hypot(ddx, ddy, ddz);
        if (d3 > 0.16) continue;

        const ndot = clamp(
          N[idx3] * N[nIdx3] + N[idx3 + 1] * N[nIdx3 + 1] + N[idx3 + 2] * N[nIdx3 + 2],
          0.08,
          1.0,
        );
        const cNb = curv[nIdx];
        const aNb = ao[nIdx];

        // Upwind convex-to-concave barrier: prefer donor from convex/high-AO edge over concave wall!
        const upwind = cNb >= cCur - 0.03 || cNb > -0.05;
        const donorW = upwind ? 1.0 : cNb < -0.18 ? 1e-4 : 0.03;
        const aoW = aNb >= aCur - 0.05 ? 1.0 : 0.15;
        const nFactor = upwind ? Math.pow(ndot, 0.4) : Math.pow(ndot, nrmSharpness);
        const w = Math.exp(-d3 / 0.08) * nFactor * donorW * aoW;

        ar += albRgb[nIdx3] * w;
        ag += albRgb[nIdx3 + 1] * w;
        ab += albRgb[nIdx3 + 2] * w;
        aw += w;
      }

      if (aw > 1e-6) {
        const inv = 1 / aw;
        updatedIdx.push(idx);
        updatedR.push(ar * inv);
        updatedG.push(ag * inv);
        updatedB.push(ab * inv);
      } else {
        stillOpen.push(idx);
      }
    }

    if (updatedIdx.length === 0) break;

    for (let u = 0; u < updatedIdx.length; u++) {
      const idx = updatedIdx[u];
      albRgb[idx * 3] = updatedR[u];
      albRgb[idx * 3 + 1] = updatedG[u];
      albRgb[idx * 3 + 2] = updatedB[u];
      filled[idx] = 1;
    }
    openHoles = stillOpen;
  }

  return { filledCount: initialHoles - openHoles.length, remainingHoles: openHoles.length };
}

/**
 * ProPBRPainter Module 4B (v3.4): Smooth-Strip 3D Bevel-Face Cleaner (Union-Find over smooth diagonals).
 * Detects narrow bevel strips bordered by BOTH a convex parent strip and a concave crease wall,
 * then propagates clean interior parent color UV-seam-independently!
 */
export function clean3DBevelFacesFromConvexNeighbor(
  albRgb: Float32Array,
  res: number,
  geo: UnifiedMeshGeometry,
  smoothAngDeg = 22.0,
  convexAngDeg = 24.0,
  concaveAngDeg = 24.0,
  shadeFactor = 0.96,
  onlyUpwardRims = true,
  minDiffRgb = 28.0,
): { bevelStrips: number; bevelTris: number; cleanedPx: number } {
  const { verts, uvs, tris } = geo;
  const nV = verts.length / 3;
  const nT = tris.length / 3;

  // Weld vertices by rounded 3D position
  const k2w = new Map<string, number>();
  const v2w = new Int32Array(nV);
  for (let i = 0; i < nV; i++) {
    const key = `${Math.round(verts[i * 3] * 2000)},${Math.round(verts[i * 3 + 1] * 2000)},${Math.round(verts[i * 3 + 2] * 2000)}`;
    let wid = k2w.get(key);
    if (wid === undefined) {
      wid = k2w.size;
      k2w.set(key, wid);
    }
    v2w[i] = wid;
  }

  const fn = new Float32Array(nT * 3);
  const farea = new Float32Array(nT);
  const fctr = new Float32Array(nT * 3);
  const edgeMap = new Map<string, number[]>();

  for (let t = 0; t < nT; t++) {
    const i0 = tris[t * 3], i1 = tris[t * 3 + 1], i2 = tris[t * 3 + 2];
    const x0 = verts[i0 * 3], y0 = verts[i0 * 3 + 1], z0 = verts[i0 * 3 + 2];
    const x1 = verts[i1 * 3], y1 = verts[i1 * 3 + 1], z1 = verts[i1 * 3 + 2];
    const x2 = verts[i2 * 3], y2 = verts[i2 * 3 + 1], z2 = verts[i2 * 3 + 2];

    const cx = (y1 - y0) * (z2 - z0) - (z1 - z0) * (y2 - y0);
    const cy = (z1 - z0) * (x2 - x0) - (x1 - x0) * (z2 - z0);
    const cz = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0);
    const cl = Math.hypot(cx, cy, cz);
    farea[t] = 0.5 * cl;
    if (cl > 1e-10) {
      fn[t * 3] = cx / cl;
      fn[t * 3 + 1] = cy / cl;
      fn[t * 3 + 2] = cz / cl;
    }
    fctr[t * 3] = (x0 + x1 + x2) / 3;
    fctr[t * 3 + 1] = (y0 + y1 + y2) / 3;
    fctr[t * 3 + 2] = (z0 + z1 + z2) / 3;

    const w0 = v2w[i0], w1 = v2w[i1], w2 = v2w[i2];
    const pairs: [number, number][] = [[w0, w1], [w1, w2], [w2, w0]];
    for (const [a, b] of pairs) {
      const ek = a < b ? `${a}|${b}` : `${b}|${a}`;
      let list = edgeMap.get(ek);
      if (!list) {
        list = [];
        edgeMap.set(ek, list);
      }
      list.push(t);
    }
  }

  // 1. Union-Find over smooth edges (< smoothAngDeg)
  const parentUf = new Int32Array(nT);
  for (let i = 0; i < nT; i++) parentUf[i] = i;
  const find = (x: number): number => {
    while (parentUf[x] !== x) {
      parentUf[x] = parentUf[parentUf[x]];
      x = parentUf[x];
    }
    return x;
  };
  const union = (a: number, b: number) => {
    const ra = find(a);
    const rb = find(b);
    if (ra !== rb) parentUf[ra] = rb;
  };

  const sharpEdges: { t1: number; t2: number; ang: number; sign1: number }[] = [];
  for (const tlist of edgeMap.values()) {
    if (tlist.length !== 2) continue;
    const [t1, t2] = tlist;
    // Strict Part-ID barrier: never bridge bevel colors across distinct touching materials
    if (geo.vpart[tris[t1 * 3]] !== geo.vpart[tris[t2 * 3]]) continue;
    const cosA = clamp(
      fn[t1 * 3] * fn[t2 * 3] + fn[t1 * 3 + 1] * fn[t2 * 3 + 1] + fn[t1 * 3 + 2] * fn[t2 * 3 + 2],
      -1,
      1,
    );
    const ang = (Math.acos(cosA) * 180) / Math.PI;
    if (ang < smoothAngDeg) {
      union(t1, t2);
    } else {
      const d12x = fctr[t2 * 3] - fctr[t1 * 3];
      const d12y = fctr[t2 * 3 + 1] - fctr[t1 * 3 + 1];
      const d12z = fctr[t2 * 3 + 2] - fctr[t1 * 3 + 2];
      const sign1 = fn[t1 * 3] * d12x + fn[t1 * 3 + 1] * d12y + fn[t1 * 3 + 2] * d12z;
      sharpEdges.push({ t1, t2, ang, sign1 });
    }
  }

  const strips = new Map<number, number[]>();
  const stripArea = new Map<number, number>();
  for (let t = 0; t < nT; t++) {
    const sid = find(t);
    let arr = strips.get(sid);
    if (!arr) {
      arr = [];
      strips.set(sid, arr);
    }
    arr.push(t);
    stripArea.set(sid, (stripArea.get(sid) ?? 0) + farea[t]);
  }

  const stripConvexEdges = new Map<number, { myTri: number; otherTri: number; otherSid: number }[]>();
  const stripHasConcave = new Set<number>();

  for (const e of sharpEdges) {
    const s1 = find(e.t1);
    const s2 = find(e.t2);
    if (s1 === s2) continue;
    if (e.sign1 < 0 && e.ang >= convexAngDeg) {
      if (!stripConvexEdges.has(s1)) stripConvexEdges.set(s1, []);
      if (!stripConvexEdges.has(s2)) stripConvexEdges.set(s2, []);
      stripConvexEdges.get(s1)!.push({ myTri: e.t1, otherTri: e.t2, otherSid: s2 });
      stripConvexEdges.get(s2)!.push({ myTri: e.t2, otherTri: e.t1, otherSid: s1 });
    } else if (e.sign1 > 0 && e.ang >= concaveAngDeg) {
      stripHasConcave.add(s1);
      stripHasConcave.add(s2);
    }
  }

  const sampleTriMedian = (tIdx: number): [number, number, number] => {
    const i0 = tris[tIdx * 3], i1 = tris[tIdx * 3 + 1], i2 = tris[tIdx * 3 + 2];
    const barys: [number, number, number][] = [
      [0.33, 0.33, 0.34],
      [0.6, 0.2, 0.2],
      [0.2, 0.6, 0.2],
      [0.2, 0.2, 0.6],
    ];
    const rs: number[] = [], gs: number[] = [], bs: number[] = [];
    for (const [a, b, c] of barys) {
      const u = clamp(Math.round((a * uvs[i0 * 2] + b * uvs[i1 * 2] + c * uvs[i2 * 2]) * (res - 1)), 0, res - 1);
      const v = clamp(Math.round((1 - (a * uvs[i0 * 2 + 1] + b * uvs[i1 * 2 + 1] + c * uvs[i2 * 2 + 1])) * (res - 1)), 0, res - 1);
      const pIdx = (v * res + u) * 3;
      rs.push(albRgb[pIdx]);
      gs.push(albRgb[pIdx + 1]);
      bs.push(albRgb[pIdx + 2]);
    }
    return [medianOf(rs) * shadeFactor, medianOf(gs) * shadeFactor, medianOf(bs) * shadeFactor];
  };

  let bevelStrips = 0;
  let bevelTris = 0;
  let cleanedPx = 0;

  for (const [sid, tids] of strips.entries()) {
    if (!stripHasConcave.has(sid)) continue;
    const convEdges = stripConvexEdges.get(sid);
    if (!convEdges || convEdges.length === 0) continue;
    const myArea = stripArea.get(sid) ?? 0;
    if (myArea > 0.22) continue; // skip large main surfaces

    const validConv = convEdges.filter((ce) => (stripArea.get(ce.otherSid) ?? 0) >= myArea * 1.12);
    if (validConv.length === 0) continue;

    bevelStrips++;
    const pAnchors = validConv.map((ce) => ({
      x: fctr[ce.otherTri * 3],
      y: fctr[ce.otherTri * 3 + 1],
      z: fctr[ce.otherTri * 3 + 2],
      col: sampleTriMedian(ce.otherTri),
    }));

    for (const ti of tids) {
      if (onlyUpwardRims && fn[ti * 3 + 1] < 0.35) continue;
      bevelTris++;

      let bestA = pAnchors[0];
      let bestD = Infinity;
      const tx = fctr[ti * 3], ty = fctr[ti * 3 + 1], tz = fctr[ti * 3 + 2];
      for (const a of pAnchors) {
        const d = (a.x - tx) ** 2 + (a.y - ty) ** 2 + (a.z - tz) ** 2;
        if (d < bestD) {
          bestD = d;
          bestA = a;
        }
      }

      const i0 = tris[ti * 3], i1 = tris[ti * 3 + 1], i2 = tris[ti * 3 + 2];
      const x0 = uvs[i0 * 2] * (res - 1), y0 = (1 - uvs[i0 * 2 + 1]) * (res - 1);
      const x1 = uvs[i1 * 2] * (res - 1), y1 = (1 - uvs[i1 * 2 + 1]) * (res - 1);
      const x2 = uvs[i2 * 2] * (res - 1), y2 = (1 - uvs[i2 * 2 + 1]) * (res - 1);

      const xa = Math.max(0, Math.floor(Math.min(x0, x1, x2)) - 1);
      const xb = Math.min(res - 1, Math.ceil(Math.max(x0, x1, x2)) + 1);
      const ya = Math.max(0, Math.floor(Math.min(y0, y1, y2)) - 1);
      const yb = Math.min(res - 1, Math.ceil(Math.max(y0, y1, y2)) + 1);
      const d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2);
      if (Math.abs(d) < 1e-6) continue;
      const invD = 1 / d;

      for (let py = ya; py <= yb; py++) {
        for (let px = xa; px <= xb; px++) {
          const w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) * invD;
          const w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) * invD;
          const w2 = 1 - w0 - w1;
          if (w0 < -0.04 || w1 < -0.04 || w2 < -0.04) continue;
          const pIdx3 = (py * res + px) * 3;
          const diff = Math.hypot(
            albRgb[pIdx3] - bestA.col[0],
            albRgb[pIdx3 + 1] - bestA.col[1],
            albRgb[pIdx3 + 2] - bestA.col[2],
          );
          if (diff >= minDiffRgb) {
            albRgb[pIdx3] = bestA.col[0];
            albRgb[pIdx3 + 1] = bestA.col[1];
            albRgb[pIdx3 + 2] = bestA.col[2];
            cleanedPx++;
          }
        }
      }
    }
  }

  return { bevelStrips, bevelTris, cleanedPx };
}

/**
 * ProPBRPainter Module 4C: NVIDIA TSMD / DirectUV 3D-Aware UV Seam Bridge.
 * Matches boundary texels close in 3D XYZ but separated in 2D UV with compatible normals
 * and smoothly blends seam discontinuities.
 */
export function blend3DUVSeams(
  albRgb: Float32Array,
  uvGeo: UVGeometryBuffers,
  dist3dThresh = 0.045,
  minUvSepPx = 8.0,
  minNrmDot = 0.72,
  blendAlpha = 0.55,
): { seamTexels: number; bridged: number; meanDiffBefore: number; meanDiffAfter: number } {
  const { res, P, N, partId, valMask } = uvGeo;
  const seamXs: number[] = [];
  const seamYs: number[] = [];
  const isSeam = new Uint8Array(res * res);

  for (let y = 1; y < res - 1; y++) {
    for (let x = 1; x < res - 1; x++) {
      const idx = y * res + x;
      if (!valMask[idx]) continue;
      if (!valMask[idx - 1] || !valMask[idx + 1] || !valMask[idx - res] || !valMask[idx + res]) {
        seamXs.push(x);
        seamYs.push(y);
        isSeam[idx] = 1;
      }
    }
  }

  const nSeam = seamXs.length;
  if (nSeam < 8) {
    return { seamTexels: nSeam, bridged: 0, meanDiffBefore: 0, meanDiffAfter: 0 };
  }

  const cell = Math.max(0.01, dist3dThresh);
  const invCell = 1 / cell;
  const grid = new Map<number, number[]>();
  const hash3 = (gx: number, gy: number, gz: number) =>
    ((gx + 2048) & 4095) + (((gy + 2048) & 4095) * 4096) + (((gz + 2048) & 4095) * 16777216);

  for (let i = 0; i < nSeam; i++) {
    const idx3 = (seamYs[i] * res + seamXs[i]) * 3;
    const key = hash3(
      Math.floor(P[idx3] * invCell),
      Math.floor(P[idx3 + 1] * invCell),
      Math.floor(P[idx3 + 2] * invCell),
    );
    let list = grid.get(key);
    if (!list) {
      list = [];
      grid.set(key, list);
    }
    list.push(i);
  }

  const out = new Float32Array(albRgb);
  const seamDelta = new Float32Array(res * res * 3);
  const hasDelta = new Uint8Array(res * res);
  let bridged = 0;
  let sumBefore = 0;
  let sumAfter = 0;
  const d3Max2 = dist3dThresh * dist3dThresh;
  const uvMin2 = minUvSepPx * minUvSepPx;
  const maxPerBucket = nSeam > 30000 ? 18 : 36;

  for (let i = 0; i < nSeam; i++) {
    const idx = seamYs[i] * res + seamXs[i];
    const idx3 = idx * 3;
    const curPart = partId[idx];
    const px = P[idx3], py = P[idx3 + 1], pz = P[idx3 + 2];
    const nx = N[idx3], ny = N[idx3 + 1], nz = N[idx3 + 2];
    const gx = Math.floor(px * invCell);
    const gy = Math.floor(py * invCell);
    const gz = Math.floor(pz * invCell);

    let sr = 0, sg = 0, sb = 0, sw = 0;
    for (let dz = -1; dz <= 1; dz++) {
      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          const list: number[] | undefined = grid.get(hash3(gx + dx, gy + dy, gz + dz));
          if (!list) continue;
          const stride = list.length > maxPerBucket ? Math.ceil(list.length / maxPerBucket) : 1;
          for (let li = 0; li < list.length; li += stride) {
            const j: number = list[li];
            if (j === i) continue;
            const jIdx = seamYs[j] * res + seamXs[j];
            if (partId[jIdx] !== curPart) continue;
            const du = seamXs[j] - seamXs[i];
            const dv = seamYs[j] - seamYs[i];
            if (du * du + dv * dv < uvMin2) continue;

            const jIdx3 = jIdx * 3;
            const ddx = P[jIdx3] - px;
            const ddy = P[jIdx3 + 1] - py;
            const ddz = P[jIdx3 + 2] - pz;
            const d2 = ddx * ddx + ddy * ddy + ddz * ddz;
            if (d2 > d3Max2) continue;

            const ndot = N[jIdx3] * nx + N[jIdx3 + 1] * ny + N[jIdx3 + 2] * nz;
            if (ndot < minNrmDot) continue;

            const w = 1 / (Math.sqrt(d2) + 1e-4);
            sr += albRgb[jIdx3] * w;
            sg += albRgb[jIdx3 + 1] * w;
            sb += albRgb[jIdx3 + 2] * w;
            sw += w;
          }
        }
      }
    }

    if (sw > 0) {
      const nr = sr / sw, ng = sg / sw, nb = sb / sw;
      const cr = albRgb[idx3], cg = albRgb[idx3 + 1], cb = albRgb[idx3 + 2];
      const br = cr * (1 - blendAlpha) + nr * blendAlpha;
      const bg = cg * (1 - blendAlpha) + ng * blendAlpha;
      const bb = cb * (1 - blendAlpha) + nb * blendAlpha;

      out[idx3] = br;
      out[idx3 + 1] = bg;
      out[idx3 + 2] = bb;
      seamDelta[idx3] = br - cr;
      seamDelta[idx3 + 1] = bg - cg;
      seamDelta[idx3 + 2] = bb - cb;
      hasDelta[idx] = 1;
      bridged++;
      sumBefore += Math.hypot(cr - nr, cg - ng, cb - nb);
      sumAfter += Math.hypot(br - nr, bg - ng, bb - nb);
    }
  }

  // Smoothly feather 35% of the seam delta 1px inward within the same part so UV seams never show a hard 1px line
  const dirs = [-1, 1, -res, res];
  for (let y = 1; y < res - 1; y++) {
    const row = y * res;
    for (let x = 1; x < res - 1; x++) {
      const idx = row + x;
      if (!valMask[idx] || isSeam[idx]) continue;
      const curPart = partId[idx];
      let dr = 0, dg = 0, db = 0, cnt = 0;
      for (const off of dirs) {
        const nIdx = idx + off;
        if (hasDelta[nIdx] && partId[nIdx] === curPart) {
          dr += seamDelta[nIdx * 3];
          dg += seamDelta[nIdx * 3 + 1];
          db += seamDelta[nIdx * 3 + 2];
          cnt++;
        }
      }
      if (cnt > 0) {
        const k = 0.35 / cnt;
        out[idx * 3] = clamp(out[idx * 3] + dr * k, 0, 255);
        out[idx * 3 + 1] = clamp(out[idx * 3 + 1] + dg * k, 0, 255);
        out[idx * 3 + 2] = clamp(out[idx * 3 + 2] + db * k, 0, 255);
      }
    }
  }

  albRgb.set(out);
  return {
    seamTexels: nSeam,
    bridged,
    meanDiffBefore: bridged > 0 ? Number((sumBefore / bridged).toFixed(1)) : 0,
    meanDiffAfter: bridged > 0 ? Number((sumAfter / bridged).toFixed(1)) : 0,
  };
}

/**
 * ProPBRPainter Module 5A: Soft AO De-lighting (LumiTex principle).
 */
export function delightAlbedoWithAO(
  albRgb: Float32Array,
  ao: Float32Array,
  valMask: Uint8Array,
  strength = 0.22,
): void {
  for (let i = 0; i < valMask.length; i++) {
    if (!valMask[i]) continue;
    const aoC = clamp(ao[i], 0.35, 1.0);
    const lift = clamp(1 / Math.pow(aoC, strength), 1.0, 1.28);
    albRgb[i * 3] = clamp(albRgb[i * 3] * lift, 0, 255);
    albRgb[i * 3 + 1] = clamp(albRgb[i * 3 + 1] * lift, 0, 255);
    albRgb[i * 3 + 2] = clamp(albRgb[i * 3 + 2] * lift, 0, 255);
  }
}

/**
 * ProPBRPainter Module 5B: Occlusion-Aware Orthogonal Planar Decal Projection (FabricDiffusion style).
 * Builds a decal-space Z-buffer along V_dir so decals NEVER project through foreground pipes/straps onto surfaces behind them.
 */
export function projectPlanarDecal(
  albRgb: Float32Array,
  uvGeo: UVGeometryBuffers,
  decal: ProPBRDecalConfig,
  ctr: [number, number, number],
  span: number,
  customStamp?: { data: Uint8ClampedArray; size: number },
): number {
  if (!decal.enabled) return 0;
  let dSize = 160;
  let imgData: Uint8ClampedArray;

  if (customStamp) {
    dSize = customStamp.size;
    imgData = customStamp.data;
  } else {
    if (typeof document === 'undefined' && typeof OffscreenCanvas === 'undefined') return 0;
    const canvas = typeof document === 'undefined' ? new OffscreenCanvas(dSize, dSize) : document.createElement('canvas');
    canvas.width = dSize;
    canvas.height = dSize;
    const ctx = canvas.getContext('2d');
    if (!ctx) return 0;

    ctx.clearRect(0, 0, dSize, dSize);
    ctx.fillStyle = decal.bgColor;
    ctx.fillRect(14, 42, dSize - 28, 76);
    ctx.strokeStyle = decal.accentColor;
    ctx.lineWidth = 4;
    ctx.strokeRect(18, 46, dSize - 36, 68);
    ctx.fillStyle = decal.accentColor;
    ctx.font = '700 26px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText((decal.text || 'PBR-01').slice(0, 10).toUpperCase(), dSize / 2, dSize / 2);
    imgData = ctx.getImageData(0, 0, dSize, dSize).data;
  }

  const axisMap: Record<ProPBRDecalConfig['viewAxis'], [number, number, number]> = {
    front: [0, 0.1, 1],
    outer: [1, 0.1, 0],
    top: [0, 1, 0.15],
    back: [0, 0.1, -1],
  };
  const V_dir = normalize3(...axisMap[decal.viewAxis]);
  const uRef: [number, number, number] = Math.abs(V_dir[1]) > 0.92 ? [0, 0, -1] : [0, 1, 0];
  const R = normalize3(...cross3(uRef[0], uRef[1], uRef[2], V_dir[0], V_dir[1], V_dir[2]));
  const U = normalize3(...cross3(V_dir[0], V_dir[1], V_dir[2], R[0], R[1], R[2]));

  const projSpan = span * clamp(decal.scale, 0.25, 1.5);
  const { P, N, valMask } = uvGeo;

  // Pass 1: Build decal-space front-surface Z-buffer across ALL valid texels (including perpendicular occluders)
  const zBuf = new Float32Array(dSize * dSize);
  zBuf.fill(-1e9);
  for (let i = 0; i < valMask.length; i++) {
    if (!valMask[i]) continue;
    const i3 = i * 3;
    const rx = P[i3] - ctr[0];
    const ry = P[i3 + 1] - ctr[1];
    const rz = P[i3 + 2] - ctr[2];
    const du = (rx * R[0] + ry * R[1] + rz * R[2]) / projSpan + 0.5;
    const dv = -(rx * U[0] + ry * U[1] + rz * U[2]) / projSpan + 0.5;
    if (du < 0 || du > 1 || dv < 0 || dv > 1) continue;
    const sz = rx * V_dir[0] + ry * V_dir[1] + rz * V_dir[2];
    const dx = clamp(Math.floor(du * (dSize - 1)), 0, dSize - 1);
    const dy = clamp(Math.floor(dv * (dSize - 1)), 0, dSize - 1);
    const zIdx = dy * dSize + dx;
    if (sz > zBuf[zIdx]) zBuf[zIdx] = sz;
  }

  // 1px max-filter dilation on decal Z-buffer to close sub-texel pinhole leaks through foreground occluders
  const zBufClosed = new Float32Array(zBuf);
  for (let y = 1; y < dSize - 1; y++) {
    const row = y * dSize;
    for (let x = 1; x < dSize - 1; x++) {
      const idx = row + x;
      let zm = zBuf[idx];
      if (zBuf[idx - 1] > zm) zm = zBuf[idx - 1];
      if (zBuf[idx + 1] > zm) zm = zBuf[idx + 1];
      if (zBuf[idx - dSize] > zm) zm = zBuf[idx - dSize];
      if (zBuf[idx + dSize] > zm) zm = zBuf[idx + dSize];
      zBufClosed[idx] = zm;
    }
  }

  const zTol = Math.max(0.035, projSpan * 0.03);
  let applied = 0;

  // Pass 2: Stamp decal strictly onto unoccluded front-facing texels
  for (let i = 0; i < valMask.length; i++) {
    if (!valMask[i]) continue;
    const i3 = i * 3;
    const dot = N[i3] * V_dir[0] + N[i3 + 1] * V_dir[1] + N[i3 + 2] * V_dir[2];
    if (dot <= 0.35) continue;

    const rx = P[i3] - ctr[0];
    const ry = P[i3 + 1] - ctr[1];
    const rz = P[i3 + 2] - ctr[2];
    const du = (rx * R[0] + ry * R[1] + rz * R[2]) / projSpan + 0.5;
    const dv = -(rx * U[0] + ry * U[1] + rz * U[2]) / projSpan + 0.5;
    if (du < 0 || du > 1 || dv < 0 || dv > 1) continue;

    const dx = clamp(Math.floor(du * (dSize - 1)), 0, dSize - 1);
    const dy = clamp(Math.floor(dv * (dSize - 1)), 0, dSize - 1);
    const sz = rx * V_dir[0] + ry * V_dir[1] + rz * V_dir[2];
    if (sz < zBufClosed[dy * dSize + dx] - zTol) continue;

    const dIdx = (dy * dSize + dx) * 4;
    const aRaw = imgData[dIdx + 3] / 255;
    if (aRaw < 0.02) continue;

    const fade = clamp((dot - 0.35) / 0.25, 0, 1);
    const alpha = aRaw * fade;
    albRgb[i3] = albRgb[i3] * (1 - alpha) + imgData[dIdx] * alpha;
    albRgb[i3 + 1] = albRgb[i3 + 1] * (1 - alpha) + imgData[dIdx + 1] * alpha;
    albRgb[i3 + 2] = albRgb[i3 + 2] * (1 - alpha) + imgData[dIdx + 2] * alpha;
    applied++;
  }
  return applied;
}

/**
 * Multi-channel UV Padding dilators so mipmaps and Sobel normal filters NEVER produce
 * white AO halos, normal bevel spikes, or black cracks along UV island borders.
 */
/**
 * Fast ring-frontier BFS helper for multi-channel UV padding dilation.
 * Visits only active border pixels per ring (O(padded pixels) instead of O(iters * res^2)).
 */
function buildInitialDilationFrontier(filled: Uint8Array, res: number): { frontier: number[]; queued: Uint8Array } {
  const queued = new Uint8Array(res * res);
  const frontier: number[] = [];
  for (let y = 1; y < res - 1; y++) {
    const row = y * res;
    for (let x = 1; x < res - 1; x++) {
      const idx = row + x;
      if (filled[idx]) continue;
      if (filled[idx - 1] || filled[idx + 1] || filled[idx - res] || filled[idx + res]) {
        frontier.push(idx);
        queued[idx] = 1;
      }
    }
  }
  return { frontier, queued };
}

function dilateUVPadding(rgb: Float32Array, valMask: Uint8Array, res: number, iters = 16): void {
  const filled = new Uint8Array(valMask);
  const dirs = [-1, 1, -res, res];
  let { frontier, queued } = buildInitialDilationFrontier(filled, res);

  for (let it = 0; it < iters && frontier.length > 0; it++) {
    const ringR = new Float32Array(frontier.length);
    const ringG = new Float32Array(frontier.length);
    const ringB = new Float32Array(frontier.length);
    const nextFrontier: number[] = [];

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      let sr = 0, sg = 0, sb = 0, cnt = 0;
      for (let d = 0; d < 4; d++) {
        const nIdx = idx + dirs[d];
        if (filled[nIdx]) {
          sr += rgb[nIdx * 3];
          sg += rgb[nIdx * 3 + 1];
          sb += rgb[nIdx * 3 + 2];
          cnt++;
        }
      }
      if (cnt > 0) {
        const inv = 1 / cnt;
        ringR[fi] = sr * inv;
        ringG[fi] = sg * inv;
        ringB[fi] = sb * inv;
      }
    }

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      rgb[idx * 3] = ringR[fi];
      rgb[idx * 3 + 1] = ringG[fi];
      rgb[idx * 3 + 2] = ringB[fi];
      filled[idx] = 1;
    }

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      const y = (idx / res) | 0;
      const x = idx - y * res;
      if (x > 1 && !filled[idx - 1] && !queued[idx - 1]) { queued[idx - 1] = 1; nextFrontier.push(idx - 1); }
      if (x < res - 2 && !filled[idx + 1] && !queued[idx + 1]) { queued[idx + 1] = 1; nextFrontier.push(idx + 1); }
      if (y > 1 && !filled[idx - res] && !queued[idx - res]) { queued[idx - res] = 1; nextFrontier.push(idx - res); }
      if (y < res - 2 && !filled[idx + res] && !queued[idx + res]) { queued[idx + res] = 1; nextFrontier.push(idx + res); }
    }
    frontier = nextFrontier;
  }
}

export function dilateScalarUVPadding(
  src: Float32Array,
  valMask: Uint8Array,
  res: number,
  iters = 16,
): Float32Array {
  const buf = new Float32Array(src);
  const filled = new Uint8Array(valMask);
  const dirs = [-1, 1, -res, res];
  let { frontier, queued } = buildInitialDilationFrontier(filled, res);

  for (let it = 0; it < iters && frontier.length > 0; it++) {
    const ringVal = new Float32Array(frontier.length);
    const nextFrontier: number[] = [];

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      let sum = 0, cnt = 0;
      for (let d = 0; d < 4; d++) {
        const nIdx = idx + dirs[d];
        if (filled[nIdx]) {
          sum += buf[nIdx];
          cnt++;
        }
      }
      if (cnt > 0) ringVal[fi] = sum / cnt;
    }

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      buf[idx] = ringVal[fi];
      filled[idx] = 1;
    }

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      const y = (idx / res) | 0;
      const x = idx - y * res;
      if (x > 1 && !filled[idx - 1] && !queued[idx - 1]) { queued[idx - 1] = 1; nextFrontier.push(idx - 1); }
      if (x < res - 2 && !filled[idx + 1] && !queued[idx + 1]) { queued[idx + 1] = 1; nextFrontier.push(idx + 1); }
      if (y > 1 && !filled[idx - res] && !queued[idx - res]) { queued[idx - res] = 1; nextFrontier.push(idx - res); }
      if (y < res - 2 && !filled[idx + res] && !queued[idx + res]) { queued[idx + res] = 1; nextFrontier.push(idx + res); }
    }
    frontier = nextFrontier;
  }
  return buf;
}

function dilateUint8UVPadding(
  src: Uint8Array,
  valMask: Uint8Array,
  res: number,
  iters = 16,
): Uint8Array {
  const buf = new Uint8Array(src);
  const filled = new Uint8Array(valMask);
  const dirs = [-1, 1, -res, res];
  let { frontier, queued } = buildInitialDilationFrontier(filled, res);

  for (let it = 0; it < iters && frontier.length > 0; it++) {
    const ringVal = new Uint8Array(frontier.length);
    const nextFrontier: number[] = [];

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      for (let d = 0; d < 4; d++) {
        const nIdx = idx + dirs[d];
        if (filled[nIdx]) {
          ringVal[fi] = buf[nIdx];
          break;
        }
      }
    }

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      buf[idx] = ringVal[fi];
      filled[idx] = 1;
    }

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      const y = (idx / res) | 0;
      const x = idx - y * res;
      if (x > 1 && !filled[idx - 1] && !queued[idx - 1]) { queued[idx - 1] = 1; nextFrontier.push(idx - 1); }
      if (x < res - 2 && !filled[idx + 1] && !queued[idx + 1]) { queued[idx + 1] = 1; nextFrontier.push(idx + 1); }
      if (y > 1 && !filled[idx - res] && !queued[idx - res]) { queued[idx - res] = 1; nextFrontier.push(idx - res); }
      if (y < res - 2 && !filled[idx + res] && !queued[idx + res]) { queued[idx + res] = 1; nextFrontier.push(idx + res); }
    }
    frontier = nextFrontier;
  }
  return buf;
}

function dilateRgbaUVPadding(
  rgba: Uint8ClampedArray,
  valMask: Uint8Array,
  res: number,
  iters = 12,
): void {
  const filled = new Uint8Array(valMask);
  const dirs = [-1, 1, -res, res];
  let { frontier, queued } = buildInitialDilationFrontier(filled, res);

  for (let it = 0; it < iters && frontier.length > 0; it++) {
    const ringR = new Uint8Array(frontier.length);
    const ringG = new Uint8Array(frontier.length);
    const ringB = new Uint8Array(frontier.length);
    const nextFrontier: number[] = [];

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      let sr = 0, sg = 0, sb = 0, cnt = 0;
      for (let d = 0; d < 4; d++) {
        const nIdx = idx + dirs[d];
        if (filled[nIdx]) {
          sr += rgba[nIdx * 4];
          sg += rgba[nIdx * 4 + 1];
          sb += rgba[nIdx * 4 + 2];
          cnt++;
        }
      }
      if (cnt > 0) {
        ringR[fi] = Math.round(sr / cnt);
        ringG[fi] = Math.round(sg / cnt);
        ringB[fi] = Math.round(sb / cnt);
      }
    }

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      rgba[idx * 4] = ringR[fi];
      rgba[idx * 4 + 1] = ringG[fi];
      rgba[idx * 4 + 2] = ringB[fi];
      rgba[idx * 4 + 3] = 255;
      filled[idx] = 1;
    }

    for (let fi = 0; fi < frontier.length; fi++) {
      const idx = frontier[fi];
      const y = (idx / res) | 0;
      const x = idx - y * res;
      if (x > 1 && !filled[idx - 1] && !queued[idx - 1]) { queued[idx - 1] = 1; nextFrontier.push(idx - 1); }
      if (x < res - 2 && !filled[idx + 1] && !queued[idx + 1]) { queued[idx + 1] = 1; nextFrontier.push(idx + 1); }
      if (y > 1 && !filled[idx - res] && !queued[idx - res]) { queued[idx - res] = 1; nextFrontier.push(idx - res); }
      if (y < res - 2 && !filled[idx + res] && !queued[idx + res]) { queued[idx + res] = 1; nextFrontier.push(idx + res); }
    }
    frontier = nextFrontier;
  }
}

/**
 * ProPBRPainter Module 5C: Dual-Scale Tangent-Space Normal Map Synthesizer
 * (micro luminance HF + macro 3D AO & curvature Sobel gradients).
 */
export function synthesizeDualScaleNormal(
  albPaddedRgb: Float32Array,
  res: number,
  ao: Float32Array | null,
  curv: Float32Array | null,
  microStrength = 0.44,
  macroStrength = 0.28,
): Uint8ClampedArray {
  const N = res * res;
  const lum = new Float32Array(N);
  for (let i = 0; i < N; i++) {
    lum[i] = (0.299 * albPaddedRgb[i * 3] + 0.587 * albPaddedRgb[i * 3 + 1] + 0.114 * albPaddedRgb[i * 3 + 2]) / 255;
  }

  // Simple 3x3 blur to extract HF luminance residual
  const hp = new Float32Array(N);
  for (let y = 1; y < res - 1; y++) {
    for (let x = 1; x < res - 1; x++) {
      const idx = y * res + x;
      const avg =
        (lum[idx - res - 1] + lum[idx - res] + lum[idx - res + 1] +
          lum[idx - 1] + lum[idx] + lum[idx + 1] +
          lum[idx + res - 1] + lum[idx + res] + lum[idx + res + 1]) / 9;
      hp[idx] = lum[idx] - avg;
    }
  }

  const macroH = new Float32Array(N);
  if (ao || curv) {
    for (let i = 0; i < N; i++) {
      macroH[i] = (ao ? ao[i] * 0.65 : 0) + (curv ? curv[i] * 0.35 : 0);
    }
  }

  const out = new Uint8ClampedArray(N * 4);
  for (let y = 0; y < res; y++) {
    for (let x = 0; x < res; x++) {
      const idx = y * res + x;
      let gx = 0, gy = 0;
      if (x > 0 && x < res - 1 && y > 0 && y < res - 1) {
        const sobel = (arr: Float32Array): [number, number] => {
          const sx =
            -arr[(y - 1) * res + (x - 1)] + arr[(y - 1) * res + (x + 1)] -
            2 * arr[y * res + (x - 1)] + 2 * arr[y * res + (x + 1)] -
            arr[(y + 1) * res + (x - 1)] + arr[(y + 1) * res + (x + 1)];
          const sy =
            -arr[(y - 1) * res + (x - 1)] - 2 * arr[(y - 1) * res + x] - arr[(y - 1) * res + (x + 1)] +
            arr[(y + 1) * res + (x - 1)] + 2 * arr[(y + 1) * res + x] + arr[(y + 1) * res + (x + 1)];
          return [sx, sy];
        };
        const [mx, my] = sobel(hp);
        gx = clamp(mx * 1.4, -0.45, 0.45) * microStrength;
        gy = clamp(my * 1.4, -0.45, 0.45) * microStrength;

        if (ao || curv) {
          const [ax, ay] = sobel(macroH);
          gx = clamp(gx + clamp(ax * 0.4, -0.35, 0.35) * macroStrength, -0.58, 0.58);
          gy = clamp(gy + clamp(ay * 0.4, -0.35, 0.35) * macroStrength, -0.58, 0.58);
        }
      }

      const nx = -gx;
      const ny = gy;
      const nz = Math.sqrt(Math.max(0.45, 1 - nx * nx - ny * ny));
      const nl = Math.hypot(nx, ny, nz);
      out[idx * 4] = Math.round(((nx / nl) * 0.5 + 0.5) * 255);
      out[idx * 4 + 1] = Math.round(((ny / nl) * 0.5 + 0.5) * 255);
      out[idx * 4 + 2] = Math.round(((nz / nl) * 0.5 + 0.5) * 255);
      out[idx * 4 + 3] = 255;
    }
  }
  return out;
}

function rgbBufferToDataUrl(rgb: Uint8Array | Float32Array, size: number): string {
  if (typeof document === 'undefined') return '';
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (!ctx) return '';
  const img = ctx.createImageData(size, size);
  for (let i = 0; i < size * size; i++) {
    img.data[i * 4] = clamp(Math.round(rgb[i * 3]), 0, 255);
    img.data[i * 4 + 1] = clamp(Math.round(rgb[i * 3 + 1]), 0, 255);
    img.data[i * 4 + 2] = clamp(Math.round(rgb[i * 3 + 2]), 0, 255);
    img.data[i * 4 + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);
  const webp = canvas.toDataURL('image/webp', 0.86);
  if (webp.startsWith('data:image/webp')) return webp;
  return canvas.toDataURL('image/jpeg', 0.9);
}

/**
 * ProPBRPainter v4.0 Module 9A: Uniform golden-angle Fibonacci sphere directions
 * for Active Next-Best-View 3D-Scanner planning.
 */
export function fibonacciSphereDirections(
  nSamples = 48,
  minY = -0.25,
  maxY = 0.995,
): [number, number, number][] {
  const dirs: [number, number, number][] = [];
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  const denom = Math.max(1, nSamples - 1);
  for (let i = 0; i < nSamples; i++) {
    const y = 1 - (i / denom) * 2;
    if (y < minY || y > maxY) continue;
    const r = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = goldenAngle * i;
    dirs.push(normalize3(Math.cos(theta) * r, y, Math.sin(theta) * r));
  }
  return dirs;
}

function fastZbufOnly(
  geo: UnifiedMeshGeometry,
  ctr: [number, number, number],
  vDir: [number, number, number],
  span: number,
  size = 96,
): {
  ctr: [number, number, number];
  R: [number, number, number];
  U: [number, number, number];
  V_dir: [number, number, number];
  span: number;
  size: number;
  zbuf: Float32Array;
} {
  const V_dir = normalize3(vDir[0], vDir[1], vDir[2]);
  const uRef: [number, number, number] = Math.abs(V_dir[1]) > 0.94 ? [0, 0, -1] : [0, 1, 0];
  const R = normalize3(...cross3(uRef[0], uRef[1], uRef[2], V_dir[0], V_dir[1], V_dir[2]));
  const U = normalize3(...cross3(V_dir[0], V_dir[1], V_dir[2], R[0], R[1], R[2]));

  const nV = geo.verts.length / 3;
  const sx = new Float32Array(nV);
  const sy = new Float32Array(nV);
  const sz = new Float32Array(nV);
  for (let i = 0; i < nV; i++) {
    const rx = geo.verts[i * 3] - ctr[0];
    const ry = geo.verts[i * 3 + 1] - ctr[1];
    const rz = geo.verts[i * 3 + 2] - ctr[2];
    sx[i] = ((rx * R[0] + ry * R[1] + rz * R[2]) / span + 0.5) * (size - 1);
    sy[i] = (-(rx * U[0] + ry * U[1] + rz * U[2]) / span + 0.5) * (size - 1);
    sz[i] = rx * V_dir[0] + ry * V_dir[1] + rz * V_dir[2];
  }

  const zbuf = new Float32Array(size * size);
  zbuf.fill(-1e9);
  const nT = geo.tris.length / 3;

  for (let t = 0; t < nT; t++) {
    const i0 = geo.tris[t * 3], i1 = geo.tris[t * 3 + 1], i2 = geo.tris[t * 3 + 2];
    const x0 = sx[i0], y0 = sy[i0], z0 = sz[i0];
    const x1 = sx[i1], y1 = sy[i1], z1 = sz[i1];
    const x2 = sx[i2], y2 = sy[i2], z2 = sz[i2];
    const xa = Math.max(0, Math.floor(Math.min(x0, x1, x2)));
    const xb = Math.min(size - 1, Math.ceil(Math.max(x0, x1, x2)));
    const ya = Math.max(0, Math.floor(Math.min(y0, y1, y2)));
    const yb = Math.min(size - 1, Math.ceil(Math.max(y0, y1, y2)));
    if (xb < xa || yb < ya) continue;
    const d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2);
    if (Math.abs(d) < 1e-4) continue;
    const invD = 1 / d;

    for (let py = ya; py <= yb; py++) {
      const row = py * size;
      for (let px = xa; px <= xb; px++) {
        const w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) * invD;
        const w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) * invD;
        const w2 = 1 - w0 - w1;
        if (w0 < -1e-4 || w1 < -1e-4 || w2 < -1e-4) continue;
        const zz = w0 * z0 + w1 * z1 + w2 * z2;
        const idx = row + px;
        if (zz > zbuf[idx]) zbuf[idx] = zz;
      }
    }
  }

  return { ctr, R, U, V_dir, span, size, zbuf };
}

export interface ActiveBlindSpotTarget {
  dir: [number, number, number];
  ctr: [number, number, number];
  span: number;
  label: string;
}

/**
 * ProPBRPainter v4.0 Module 9B: Active Next-Best-View 3D-Scanner
 * (Greedy Set-Cover over Fibonacci Sphere candidates with per-pocket macro framing).
 */
export function planActiveCameraSet(
  geo: UnifiedMeshGeometry,
  validP: Float32Array,
  validN: Float32Array,
  ctr: [number, number, number],
  span: number,
  existingViews: OrthoCameraView[],
  options?: {
    nCandidates?: number;
    maxExtraCams?: number;
    targetCoverage?: number;
    minDot?: number;
    scanRes?: number;
  },
): {
  selectedDirs: [number, number, number][];
  selectedTargets: ActiveBlindSpotTarget[];
  log: ActiveScannerStep[];
} {
  const nCandidates = options?.nCandidates ?? 32;
  const maxExtraCams = options?.maxExtraCams ?? 4;
  const targetCoverage = options?.targetCoverage ?? 0.97;
  const minDot = options?.minDot ?? 0.32;
  const scanRes = options?.scanRes ?? 88;
  const zTol = Math.max(0.045, (span / scanRes) * 1.4);

  const totalM = validP.length / 3;
  const step = Math.max(1, Math.floor(totalM / 2500));
  const qIndices: number[] = [];
  for (let i = 0; i < totalM; i += step) qIndices.push(i);
  const M = qIndices.length;
  if (M === 0) return { selectedDirs: [], selectedTargets: [], log: [] };

  const evalCam = (cam: {
    ctr: [number, number, number];
    R: [number, number, number];
    U: [number, number, number];
    V_dir: [number, number, number];
    span: number;
    size: number;
    zbuf: Float32Array;
  }): Uint8Array => {
    const vis = new Uint8Array(M);
    const { ctr: cCtr, R, U, V_dir, span: cSpan, size, zbuf } = cam;
    for (let qi = 0; qi < M; qi++) {
      const i = qIndices[qi];
      const dot = validN[i * 3] * V_dir[0] + validN[i * 3 + 1] * V_dir[1] + validN[i * 3 + 2] * V_dir[2];
      if (dot <= minDot) continue;
      const rx = validP[i * 3] - cCtr[0];
      const ry = validP[i * 3 + 1] - cCtr[1];
      const rz = validP[i * 3 + 2] - cCtr[2];
      const ix = Math.round(((rx * R[0] + ry * R[1] + rz * R[2]) / cSpan + 0.5) * (size - 1));
      const iy = Math.round((-(rx * U[0] + ry * U[1] + rz * U[2]) / cSpan + 0.5) * (size - 1));
      if (ix < 0 || ix >= size || iy < 0 || iy >= size) continue;
      const sz = rx * V_dir[0] + ry * V_dir[1] + rz * V_dir[2];
      const zb = zbuf[iy * size + ix];
      if (zb > -1e8 && sz >= zb - zTol) vis[qi] = 1;
    }
    return vis;
  };

  const covered = new Uint8Array(M);
  for (const v of existingViews) {
    const vis = evalCam(v);
    for (let i = 0; i < M; i++) if (vis[i]) covered[i] = 1;
  }

  let covCount = 0;
  for (let i = 0; i < M; i++) if (covered[i]) covCount++;
  const initCov = covCount / M;
  const log: ActiveScannerStep[] = [
    {
      step: 0,
      label: 'Existing Rig',
      coveragePct: Number((initCov * 100).toFixed(1)),
      addedPct: 0,
      direction: null,
    },
  ];
  if (initCov >= targetCoverage) {
    return { selectedDirs: [], selectedTargets: [], log };
  }

  // Include full lower-hemisphere upward under-cut angles (-0.82..-0.15) to photograph under-chin, under-arms, under-skirt!
  const candDirs = fibonacciSphereDirections(nCandidates, -0.82, 0.995);
  const candVis = candDirs.map((vd) => evalCam(fastZbufOnly(geo, ctr, vd, span, scanRes)));
  const used = new Set<number>();
  const selectedDirs: [number, number, number][] = [];
  const selectedTargets: ActiveBlindSpotTarget[] = [];

  for (let s = 1; s <= maxExtraCams; s++) {
    let bestIdx = -1;
    let bestGain = 0;
    for (let ci = 0; ci < candVis.length; ci++) {
      if (used.has(ci)) continue;
      let gain = 0;
      const cv = candVis[ci];
      for (let i = 0; i < M; i++) if (cv[i] && !covered[i]) gain++;
      if (gain > bestGain) {
        bestGain = gain;
        bestIdx = ci;
      }
    }
    if (bestIdx < 0 || bestGain < Math.max(3, Math.floor(0.0015 * M))) break;
    used.add(bestIdx);
    const cv = candVis[bestIdx];

    // Compute exact 3D centroid & tight macro span of the newly uncovered blind pocket!
    let sx = 0, sy = 0, sz = 0, cnt = 0;
    let minX = Infinity, maxX = -Infinity;
    let minY = Infinity, maxY = -Infinity;
    let minZ = Infinity, maxZ = -Infinity;
    for (let i = 0; i < M; i++) {
      if (cv[i] && !covered[i]) {
        const qi = qIndices[i];
        const px = validP[qi * 3];
        const py = validP[qi * 3 + 1];
        const pz = validP[qi * 3 + 2];
        sx += px; sy += py; sz += pz; cnt++;
        if (px < minX) minX = px; if (px > maxX) maxX = px;
        if (py < minY) minY = py; if (py > maxY) maxY = py;
        if (pz < minZ) minZ = pz; if (pz > maxZ) maxZ = pz;
      }
      if (cv[i]) covered[i] = 1;
    }

    covCount += bestGain;
    const covNow = covCount / M;
    const vd = candDirs[bestIdx];
    const pocketCtr: [number, number, number] =
      cnt > 0 ? [sx / cnt, sy / cnt, sz / cnt] : ctr;
    const pocketMaxDim =
      cnt > 0 ? Math.max(maxX - minX, maxY - minY, maxZ - minZ) : span * 0.5;
    const macroSpan = clamp(pocketMaxDim * 1.45, span * 0.24, span * 0.56);
    const label = `Blind-Spot #${s} (${describeCameraDirection(vd)})`;

    selectedDirs.push(vd);
    selectedTargets.push({ dir: vd, ctr: pocketCtr, span: macroSpan, label });
    log.push({
      step: s,
      label,
      coveragePct: Number((covNow * 100).toFixed(1)),
      addedPct: Number(((bestGain / M) * 100).toFixed(1)),
      direction: [Number(vd[0].toFixed(3)), Number(vd[1].toFixed(3)), Number(vd[2].toFixed(3))],
    });
    if (covNow >= targetCoverage) break;
  }

  return { selectedDirs, selectedTargets, log };
}

/**
 * ProPBRPainter v4.1 Module 10A: Rasterizes flat (unsmoothed) triangle face normal Y-component
 * into UV space so horizontal top rims/bevels stay crisp right up to hard creases.
 */
export function rasterizeFlatFaceNormalY(
  geo: UnifiedMeshGeometry,
  res: number,
): Float32Array {
  const fnY = new Float32Array(res * res);
  const { verts, uvs, tris } = geo;
  const nT = tris.length / 3;

  for (let t = 0; t < nT; t++) {
    const i0 = tris[t * 3], i1 = tris[t * 3 + 1], i2 = tris[t * 3 + 2];
    const e1x = verts[i1 * 3] - verts[i0 * 3];
    const e1y = verts[i1 * 3 + 1] - verts[i0 * 3 + 1];
    const e1z = verts[i1 * 3 + 2] - verts[i0 * 3 + 2];
    const e2x = verts[i2 * 3] - verts[i0 * 3];
    const e2y = verts[i2 * 3 + 1] - verts[i0 * 3 + 1];
    const e2z = verts[i2 * 3 + 2] - verts[i0 * 3 + 2];
    const cx = e1y * e2z - e1z * e2y;
    const cy = e1z * e2x - e1x * e2z;
    const cz = e1x * e2y - e1y * e2x;
    const len = Math.hypot(cx, cy, cz);
    if (len < 1e-10) continue;
    const ny = cy / len;

    const x0 = uvs[i0 * 2] * (res - 1);
    const y0 = (1 - uvs[i0 * 2 + 1]) * (res - 1);
    const x1 = uvs[i1 * 2] * (res - 1);
    const y1 = (1 - uvs[i1 * 2 + 1]) * (res - 1);
    const x2 = uvs[i2 * 2] * (res - 1);
    const y2 = (1 - uvs[i2 * 2 + 1]) * (res - 1);

    const xa = Math.max(0, Math.floor(Math.min(x0, x1, x2)));
    const xb = Math.min(res - 1, Math.ceil(Math.max(x0, x1, x2)));
    const ya = Math.max(0, Math.floor(Math.min(y0, y1, y2)));
    const yb = Math.min(res - 1, Math.ceil(Math.max(y0, y1, y2)));
    if (xb < xa || yb < ya) continue;

    const d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2);
    if (Math.abs(d) < 1e-6) continue;
    const invD = 1 / d;

    for (let py = ya; py <= yb; py++) {
      const row = py * res;
      for (let px = xa; px <= xb; px++) {
        const w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) * invD;
        const w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) * invD;
        const w2 = 1 - w0 - w1;
        if (w0 < -0.002 || w1 < -0.002 || w2 < -0.002) continue;
        fnY[row + px] = ny;
      }
    }
  }
  return fnY;
}

/**
 * ProPBRPainter v4.1 Module 10B: Per-Material Frequency-Separated CIELAB Delighting
 * (Uniformity Normalizer from pro_pbr_painter.py v4.1 / fix_v9_3_final_uniform.py).
 * Decomposes L* strictly inside each material/part mask into L_low (normalized masked blur,
 * zero cross-border bleed) + high-frequency detail (L - L_low), flattening L_low toward
 * median(L[part]) to remove camera hotspots & brightness steps while keeping 100% micro-weave.
 */
export function flattenMaterialLightingLab(
  albRgb: Float32Array,
  uvGeo: UVGeometryBuffers,
  strength = 0.85,
  radiusPx = 10,
): { stdBefore: number; stdAfter: number } {
  const { res, valMask, partId } = uvGeo;
  const N = res * res;

  // Convert valid texels to CIELAB once
  const L = new Float32Array(N);
  const A = new Float32Array(N);
  const B = new Float32Array(N);
  const partsPresent = new Set<number>();

  let validCount = 0;
  for (let i = 0; i < N; i++) {
    if (!valMask[i]) continue;
    const [l, a, b] = rgbToLab(albRgb[i * 3], albRgb[i * 3 + 1], albRgb[i * 3 + 2]);
    L[i] = l;
    A[i] = a;
    B[i] = b;
    partsPresent.add(partId[i]);
    validCount++;
  }
  if (validCount < 16) return { stdBefore: 0, stdAfter: 0 };

  // Separable normalized masked box-blur (2 passes approximates Gaussian cleanly with zero bleed)
  const blurMaskedSeparable = (src: Float32Array, mask: Uint8Array, r: number): Float32Array => {
    const tmpNum = new Float32Array(N);
    const tmpDen = new Float32Array(N);
    for (let y = 0; y < res; y++) {
      const row = y * res;
      let accV = 0;
      let accM = 0;
      for (let x = 0; x <= Math.min(res - 1, r); x++) {
        const m = mask[row + x];
        accV += src[row + x] * m;
        accM += m;
      }
      for (let x = 0; x < res; x++) {
        tmpNum[row + x] = accV;
        tmpDen[row + x] = accM;
        const addX = x + r + 1;
        if (addX < res) {
          const m = mask[row + addX];
          accV += src[row + addX] * m;
          accM += m;
        }
        const remX = x - r;
        if (remX >= 0) {
          const m = mask[row + remX];
          accV -= src[row + remX] * m;
          accM -= m;
        }
      }
    }
    const out = new Float32Array(N);
    for (let x = 0; x < res; x++) {
      let accV = 0;
      let accM = 0;
      for (let y = 0; y <= Math.min(res - 1, r); y++) {
        accV += tmpNum[y * res + x];
        accM += tmpDen[y * res + x];
      }
      for (let y = 0; y < res; y++) {
        const idx = y * res + x;
        out[idx] = accM > 1e-4 ? accV / accM : src[idx];
        const addY = y + r + 1;
        if (addY < res) {
          accV += tmpNum[addY * res + x];
          accM += tmpDen[addY * res + x];
        }
        const remY = y - r;
        if (remY >= 0) {
          accV -= tmpNum[remY * res + x];
          accM -= tmpDen[remY * res + x];
        }
      }
    }
    return out;
  };

  let withinVarBefore = 0;
  let withinVarAfter = 0;
  let measuredCount = 0;
  const partMask = new Uint8Array(N);
  for (const pid of partsPresent) {
    const partLs: number[] = [];
    partMask.fill(0);
    let pSumBefore = 0;
    for (let i = 0; i < N; i++) {
      if (valMask[i] && partId[i] === pid) {
        partMask[i] = 1;
        partLs.push(L[i]);
        pSumBefore += L[i];
      }
    }
    if (partLs.length < 16) continue;
    const pMeanBefore = pSumBefore / partLs.length;
    for (const lv of partLs) {
      withinVarBefore += (lv - pMeanBefore) * (lv - pMeanBefore);
    }

    const lTarget = medianOf(partLs);
    // 2-pass masked box blur approximates Gaussian low-frequency illumination field strictly inside partMask
    const lLow1 = blurMaskedSeparable(L, partMask, radiusPx);
    const lLow = blurMaskedSeparable(lLow1, partMask, radiusPx);

    const partLsAfter: number[] = [];
    let pSumAfter = 0;
    for (let i = 0; i < N; i++) {
      if (!partMask[i]) continue;
      const lNew = clamp(L[i] + strength * (lTarget - lLow[i]), 0, 100);
      L[i] = lNew;
      partLsAfter.push(lNew);
      pSumAfter += lNew;
      const [nr, ng, nb] = labToRgb(lNew, A[i], B[i]);
      albRgb[i * 3] = nr;
      albRgb[i * 3 + 1] = ng;
      albRgb[i * 3 + 2] = nb;
    }
    const pMeanAfter = pSumAfter / partLsAfter.length;
    for (const lv of partLsAfter) {
      withinVarAfter += (lv - pMeanAfter) * (lv - pMeanAfter);
    }
    measuredCount += partLs.length;
  }

  const denom = Math.max(1, measuredCount);
  const stdBefore = Math.sqrt(Math.max(0, withinVarBefore / denom));
  const stdAfter = Math.sqrt(Math.max(0, withinVarAfter / denom));

  return {
    stdBefore: Number(stdBefore.toFixed(2)),
    stdAfter: Number(stdAfter.toFixed(2)),
  };
}

export interface ExistingAlbedoInput {
  rgba: Uint8ClampedArray;
  width: number;
  height: number;
}

export interface CameraRigSpec {
  name: string;
  label: string;
  segment?: string;
  dir: [number, number, number];
  targetCtr?: [number, number, number];
  spanOverride?: number;
  drift: [number, number, number];
  tier: number;
  boost: number;
}

/**
 * Computes exact 3D centroid and tight macro framing span for a subset of mesh vertices
 * matching a spatial predicate (used by the 3D-Scanner Macro Capsule Swarm).
 */
function computeSegmentBounds(
  geo: UnifiedMeshGeometry,
  predicate: (x: number, y: number, z: number) => boolean,
): { count: number; ctr: [number, number, number]; maxDim: number } {
  const nV = geo.verts.length / 3;
  let minX = Infinity, maxX = -Infinity;
  let minY = Infinity, maxY = -Infinity;
  let minZ = Infinity, maxZ = -Infinity;
  let sx = 0, sy = 0, sz = 0, count = 0;

  for (let i = 0; i < nV; i++) {
    const x = geo.verts[i * 3];
    const y = geo.verts[i * 3 + 1];
    const z = geo.verts[i * 3 + 2];
    if (!predicate(x, y, z)) continue;
    sx += x; sy += y; sz += z; count++;
    if (x < minX) minX = x; if (x > maxX) maxX = x;
    if (y < minY) minY = y; if (y > maxY) maxY = y;
    if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
  }

  if (count === 0) {
    return { count: 0, ctr: [0, 0, 0], maxDim: 0 };
  }
  const ctr: [number, number, number] = [
    0.5 * (minX + maxX),
    0.5 * (minY + maxY),
    0.5 * (minZ + maxZ),
  ];
  // Blend geometric box center with vertex mean so asymmetrical appendages stay framed cleanly
  ctr[0] = ctr[0] * 0.65 + (sx / count) * 0.35;
  ctr[1] = ctr[1] * 0.65 + (sy / count) * 0.35;
  ctr[2] = ctr[2] * 0.65 + (sz / count) * 0.35;
  const maxDim = Math.max(maxX - minX, maxY - minY, maxZ - minZ);
  return { count, ctr, maxDim };
}

/**
 * 3D-Scanner Macro Capsule Swarm:
 * Places dense rings of close-up orthographic macro cameras around every distinct anatomical
 * or spatial segment of the mesh (Head/Crown, Upper Torso, Waist/Skirt, Legs/Boots + automatic
 * Left/Right Arm macro pods on wide T/A-pose figures; or 4 spatial macro zones on horizontal props).
 * Every camera frames ONLY its local segment (22%..44% of full-body span -> 2.3x..4.5x optical zoom!).
 */
export function buildMacroCapsuleCameraSpecs(geo: UnifiedMeshGeometry): CameraRigSpec[] {
  const minX = geo.boundsMin[0], maxX = geo.boundsMax[0];
  const minY = geo.boundsMin[1], maxY = geo.boundsMax[1];
  const minZ = geo.boundsMin[2], maxZ = geo.boundsMax[2];
  const W = Math.max(1e-4, maxX - minX);
  const H = Math.max(1e-4, maxY - minY);
  const D = Math.max(1e-4, maxZ - minZ);
  const cx = 0.5 * (minX + maxX);
  const cy = 0.5 * (minY + maxY);
  const cz = 0.5 * (minZ + maxZ);
  const fullSpan = Math.max(W, H, D) * 1.24;

  const specs: CameraRigSpec[] = [];
  const isVerticalCharacter = H >= Math.max(W, D) * 0.72;

  const addRing = (
    segKey: string,
    segment: string,
    segCtr: [number, number, number],
    segSpan: number,
    angles: { suf: string; label: string; dir: [number, number, number]; tier?: number; boost?: number }[],
  ) => {
    for (let i = 0; i < angles.length; i++) {
      const a = angles[i];
      specs.push({
        name: `cap_${segKey}_${a.suf}`,
        label: `${segment} · ${a.label}`,
        segment,
        dir: normalize3(a.dir[0], a.dir[1], a.dir[2]),
        targetCtr: segCtr,
        spanOverride: segSpan,
        drift: [((i % 3) - 1) * 0.6, 0.15, -0.15],
        tier: a.tier ?? 0,
        boost: a.boost ?? 1.18,
      });
    }
  };

  if (isVerticalCharacter) {
    // Core torso/body X corridor so outstretched T-pose arms don't inflate head/torso macro span
    const hasOutstretchedArms = W > H * 0.54;
    const coreHalfW = hasOutstretchedArms ? W * 0.30 : W * 0.60;

    // 1. Head & Crown (top 73%..100%)
    const headB = computeSegmentBounds(
      geo,
      (x, y) => y >= minY + H * 0.73 && Math.abs(x - cx) <= coreHalfW * 1.15,
    );
    const headCtr: [number, number, number] =
      headB.count >= 12 ? headB.ctr : [cx, minY + H * 0.86, cz];
    const headSpan = clamp(
      (headB.count >= 12 ? headB.maxDim : H * 0.27) * 1.20,
      fullSpan * 0.22,
      fullSpan * 0.38,
    );
    addRing('head', 'Head & Crown', headCtr, headSpan, [
      { suf: 'f', label: 'Front', dir: [0, 0.04, 1], tier: 0, boost: 1.35 },
      { suf: 'fr', label: 'FR 45°', dir: [0.70, 0.05, 0.71], tier: 0, boost: 1.30 },
      { suf: 'r', label: 'Right +X', dir: [1, 0.04, 0.05], tier: 0, boost: 1.24 },
      { suf: 'b', label: 'Back -Z', dir: [0, 0.08, -1], tier: 0, boost: 1.24 },
      { suf: 'l', label: 'Left -X', dir: [-1, 0.04, 0.05], tier: 0, boost: 1.24 },
      { suf: 'fl', label: 'FL 45°', dir: [-0.70, 0.05, 0.71], tier: 0, boost: 1.30 },
      { suf: 'top', label: 'Crown +58°', dir: [0, 0.85, 0.53], tier: 1, boost: 1.16 },
      { suf: 'chin', label: 'Under-Chin', dir: [0, -0.62, 0.78], tier: 1, boost: 1.12 },
    ]);

    // 2. Upper Torso, Collar & Chest (46%..76%)
    const torsoB = computeSegmentBounds(
      geo,
      (x, y) => y >= minY + H * 0.46 && y <= minY + H * 0.76 && Math.abs(x - cx) <= coreHalfW,
    );
    const torsoCtr: [number, number, number] =
      torsoB.count >= 12 ? torsoB.ctr : [cx, minY + H * 0.61, cz];
    const torsoSpan = clamp(
      (torsoB.count >= 12 ? torsoB.maxDim : H * 0.30) * 1.22,
      fullSpan * 0.25,
      fullSpan * 0.42,
    );
    addRing('torso', 'Upper Torso', torsoCtr, torsoSpan, [
      { suf: 'f', label: 'Front', dir: [0, 0.05, 1], tier: 0, boost: 1.32 },
      { suf: 'fr', label: 'FR 45°', dir: [0.70, 0.06, 0.71], tier: 0, boost: 1.28 },
      { suf: 'r', label: 'Right +X', dir: [1, 0.05, 0.04], tier: 0, boost: 1.22 },
      { suf: 'br', label: 'BR 45°', dir: [0.70, 0.06, -0.71], tier: 0, boost: 1.26 },
      { suf: 'b', label: 'Back -Z', dir: [0, 0.06, -1], tier: 0, boost: 1.26 },
      { suf: 'bl', label: 'BL 45°', dir: [-0.70, 0.06, -0.71], tier: 0, boost: 1.26 },
      { suf: 'l', label: 'Left -X', dir: [-1, 0.05, 0.04], tier: 0, boost: 1.22 },
      { suf: 'fl', label: 'FL 45°', dir: [-0.70, 0.06, 0.71], tier: 0, boost: 1.28 },
    ]);

    // 3. Waist, Skirt & Props (23%..51%)
    const waistB = computeSegmentBounds(
      geo,
      (x, y) => y >= minY + H * 0.23 && y <= minY + H * 0.51 && Math.abs(x - cx) <= coreHalfW * 1.15,
    );
    const waistCtr: [number, number, number] =
      waistB.count >= 12 ? waistB.ctr : [cx, minY + H * 0.37, cz];
    const waistSpan = clamp(
      (waistB.count >= 12 ? waistB.maxDim : H * 0.29) * 1.22,
      fullSpan * 0.25,
      fullSpan * 0.42,
    );
    addRing('waist', 'Waist & Skirt', waistCtr, waistSpan, [
      { suf: 'f', label: 'Front', dir: [0, 0.04, 1], tier: 0, boost: 1.30 },
      { suf: 'fr', label: 'FR 45°', dir: [0.70, 0.04, 0.71], tier: 0, boost: 1.26 },
      { suf: 'r', label: 'Right +X', dir: [1, 0.04, 0.03], tier: 0, boost: 1.20 },
      { suf: 'b', label: 'Back -Z', dir: [0, 0.06, -1], tier: 0, boost: 1.24 },
      { suf: 'l', label: 'Left -X', dir: [-1, 0.04, 0.03], tier: 0, boost: 1.20 },
      { suf: 'fl', label: 'FL 45°', dir: [-0.70, 0.04, 0.71], tier: 0, boost: 1.26 },
      { suf: 'ufr', label: 'Under FR -36°', dir: [0.56, -0.59, 0.58], tier: 1, boost: 1.10 },
      { suf: 'ubl', label: 'Under BL -36°', dir: [-0.56, -0.59, -0.58], tier: 1, boost: 1.10 },
    ]);

    // 4. Legs, Knees & Boots (0%..29%)
    const legsB = computeSegmentBounds(
      geo,
      (x, y) => y <= minY + H * 0.29 && Math.abs(x - cx) <= coreHalfW * 1.15,
    );
    const legsCtr: [number, number, number] =
      legsB.count >= 12 ? legsB.ctr : [cx, minY + H * 0.145, cz];
    const legsSpan = clamp(
      (legsB.count >= 12 ? legsB.maxDim : H * 0.29) * 1.22,
      fullSpan * 0.25,
      fullSpan * 0.42,
    );
    addRing('legs', 'Legs & Boots', legsCtr, legsSpan, [
      { suf: 'f', label: 'Front', dir: [0, 0.06, 1], tier: 0, boost: 1.30 },
      { suf: 'fr', label: 'FR 45°', dir: [0.70, 0.08, 0.71], tier: 0, boost: 1.25 },
      { suf: 'r', label: 'Right +X', dir: [1, 0.06, 0.03], tier: 0, boost: 1.20 },
      { suf: 'b', label: 'Back -Z', dir: [0, 0.08, -1], tier: 0, boost: 1.24 },
      { suf: 'l', label: 'Left -X', dir: [-1, 0.06, 0.03], tier: 0, boost: 1.20 },
      { suf: 'low', label: 'Low Step -28°', dir: [0.15, -0.47, 0.87], tier: 1, boost: 1.08 },
    ]);

    // 5. Auto-detected Left & Right Extremities / Arms & Hands (T-pose / A-pose characters)
    if (hasOutstretchedArms) {
      const rightArmB = computeSegmentBounds(
        geo,
        (x, y) => x >= cx + W * 0.20 && y >= minY + H * 0.35 && y <= minY + H * 0.88,
      );
      if (rightArmB.count >= 16) {
        const armSpan = clamp(rightArmB.maxDim * 1.24, fullSpan * 0.24, fullSpan * 0.42);
        addRing('rarm', 'Right Arm', rightArmB.ctr, armSpan, [
          { suf: 'f', label: 'Front', dir: [0.15, 0.12, 0.98], tier: 0, boost: 1.26 },
          { suf: 'b', label: 'Back', dir: [0.15, 0.12, -0.98], tier: 0, boost: 1.24 },
          { suf: 'u', label: 'Under-Arm', dir: [0.22, -0.82, 0.52], tier: 1, boost: 1.12 },
        ]);
      }

      const leftArmB = computeSegmentBounds(
        geo,
        (x, y) => x <= cx - W * 0.20 && y >= minY + H * 0.35 && y <= minY + H * 0.88,
      );
      if (leftArmB.count >= 16) {
        const armSpan = clamp(leftArmB.maxDim * 1.24, fullSpan * 0.24, fullSpan * 0.42);
        addRing('larm', 'Left Arm', leftArmB.ctr, armSpan, [
          { suf: 'f', label: 'Front', dir: [-0.15, 0.12, 0.98], tier: 0, boost: 1.26 },
          { suf: 'b', label: 'Back', dir: [-0.15, 0.12, -0.98], tier: 0, boost: 1.24 },
          { suf: 'u', label: 'Under-Arm', dir: [-0.22, -0.82, 0.52], tier: 1, boost: 1.12 },
        ]);
      }
    }
  } else {
    // Horizontal / compact props (sneakers, helmets, mechanical valves): 4 overlapping macro zones
    const splitAlongX = W >= D;
    const zoneDefs: {
      key: string;
      label: string;
      pred: (x: number, y: number, z: number) => boolean;
      fallbackCtr: [number, number, number];
      dirs: { suf: string; label: string; dir: [number, number, number]; tier?: number; boost?: number }[];
    }[] = [
      {
        key: 'upper',
        label: 'Upper Deck',
        pred: (_x, y) => y >= minY + H * 0.48,
        fallbackCtr: [cx, minY + H * 0.72, cz],
        dirs: [
          { suf: 'top', label: 'Top +72°', dir: [0.08, 0.95, 0.30], boost: 1.32 },
          { suf: 'fr', label: 'High FR', dir: [0.62, 0.48, 0.62], boost: 1.28 },
          { suf: 'fl', label: 'High FL', dir: [-0.62, 0.48, 0.62], boost: 1.28 },
          { suf: 'br', label: 'High BR', dir: [0.62, 0.48, -0.62], boost: 1.24 },
          { suf: 'bl', label: 'High BL', dir: [-0.62, 0.48, -0.62], boost: 1.24 },
        ],
      },
      {
        key: 'front',
        label: splitAlongX ? 'Right Half +X' : 'Front Half +Z',
        pred: (x, _y, z) => (splitAlongX ? x >= cx - W * 0.08 : z >= cz - D * 0.08),
        fallbackCtr: splitAlongX ? [cx + W * 0.25, cy, cz] : [cx, cy, cz + D * 0.25],
        dirs: [
          { suf: 'f', label: 'Front', dir: [0, 0.14, 1], boost: 1.30 },
          { suf: 'fr', label: 'FR 45°', dir: [0.70, 0.16, 0.70], boost: 1.28 },
          { suf: 'r', label: 'Right +X', dir: [1, 0.14, 0.04], boost: 1.26 },
          { suf: 'br', label: 'BR 45°', dir: [0.70, 0.16, -0.70], boost: 1.24 },
          { suf: 'fl', label: 'FL 45°', dir: [-0.70, 0.16, 0.70], boost: 1.24 },
          { suf: 'top', label: 'Top 55°', dir: [0.25, 0.82, 0.51], tier: 1, boost: 1.18 },
        ],
      },
      {
        key: 'rear',
        label: splitAlongX ? 'Left Half -X' : 'Rear Half -Z',
        pred: (x, _y, z) => (splitAlongX ? x <= cx + W * 0.08 : z <= cz + D * 0.08),
        fallbackCtr: splitAlongX ? [cx - W * 0.25, cy, cz] : [cx, cy, cz - D * 0.25],
        dirs: [
          { suf: 'b', label: 'Back -Z', dir: [0, 0.14, -1], boost: 1.30 },
          { suf: 'bl', label: 'BL 45°', dir: [-0.70, 0.16, -0.70], boost: 1.28 },
          { suf: 'l', label: 'Left -X', dir: [-1, 0.14, 0.04], boost: 1.26 },
          { suf: 'fl', label: 'FL 45°', dir: [-0.70, 0.16, 0.70], boost: 1.24 },
          { suf: 'br', label: 'BR 45°', dir: [0.70, 0.16, -0.70], boost: 1.24 },
          { suf: 'top', label: 'Top 55°', dir: [-0.25, 0.82, -0.51], tier: 1, boost: 1.18 },
        ],
      },
      {
        key: 'base',
        label: 'Lower & Base',
        pred: (_x, y) => y <= minY + H * 0.45,
        fallbackCtr: [cx, minY + H * 0.22, cz],
        dirs: [
          { suf: 'uf', label: 'Under Front', dir: [0, -0.45, 0.89], tier: 1, boost: 1.15 },
          { suf: 'ur', label: 'Under Right', dir: [0.89, -0.45, 0], tier: 1, boost: 1.15 },
          { suf: 'ul', label: 'Under Left', dir: [-0.89, -0.45, 0], tier: 1, boost: 1.15 },
          { suf: 'ub', label: 'Under Back', dir: [0, -0.45, -0.89], tier: 1, boost: 1.15 },
          { suf: 'nad', label: 'Nadir -Y', dir: [0.05, -0.98, 0.18], tier: 2, boost: 1.05 },
        ],
      },
    ];

    for (const zd of zoneDefs) {
      const b = computeSegmentBounds(geo, zd.pred);
      const segCtr = b.count >= 12 ? b.ctr : zd.fallbackCtr;
      const segSpan = clamp(
        (b.count >= 12 ? b.maxDim : fullSpan * 0.48) * 1.20,
        fullSpan * 0.34,
        fullSpan * 0.62,
      );
      addRing(zd.key, zd.label, segCtr, segSpan, zd.dirs);
    }
  }

  return specs;
}

/**
 * Builds deterministic multi-camera rig configurations from 5 up to 36+ macro capsule cameras,
 * including low upward under-cut rings (-36°..-55°) for hard-to-reach anatomy & overhangs.
 */
export function buildCameraRigSpecs(rig: ProPBRCameraRig, geo?: UnifiedMeshGeometry): CameraRigSpec[] {
  if (rig === 'capsule-macro-swarm') {
    if (geo) return buildMacroCapsuleCameraSpecs(geo);
    // Geometry-less fallback (returns 30 macro-capsule directions across 4 bands)
    return buildCameraRigSpecs('32-cam-ultra');
  }

  if (rig === '5-view') {
    return [
      { name: 'front', label: 'Front', segment: 'Full Model', dir: [0, 0.12, 1], drift: [0, 0, 0], tier: 0, boost: 1.15 },
      { name: 'outer', label: 'Right +X', segment: 'Full Model', dir: [1, 0.10, 0.15], drift: [6.0, 2.0, -1.5], tier: 0, boost: 1.15 },
      { name: 'inner', label: 'Left -X', segment: 'Full Model', dir: [-1, 0.10, 0.15], drift: [-5.5, -1.8, 2.0], tier: 0, boost: 1.15 },
      { name: 'back', label: 'Back -Z', segment: 'Full Model', dir: [0, 0.14, -1], drift: [-4.5, 1.5, -1.8], tier: 0, boost: 1.12 },
      { name: 'top55', label: 'Top 55°', segment: 'Full Model', dir: [0.12, 0.82, 0.56], drift: [4.2, -1.4, 1.6], tier: 0, boost: 1.22 },
    ];
  }

  if (rig === '8-cam-uniform') {
    return [
      { name: 'fr45', label: 'FR 45°', dir: [0.70, 0.08, 0.71], drift: [0, 0, 0], tier: 0, boost: 1.35 },
      { name: 'fl45', label: 'FL 45°', dir: [-0.70, 0.08, 0.71], drift: [2.2, 0.8, -0.8], tier: 0, boost: 1.35 },
      { name: 'br45', label: 'BR 45°', dir: [0.70, 0.08, -0.71], drift: [-2.4, -0.6, 1.0], tier: 0, boost: 1.35 },
      { name: 'bl45', label: 'BL 45°', dir: [-0.70, 0.08, -0.71], drift: [1.8, -0.9, 0.7], tier: 0, boost: 1.35 },
      { name: 'front', label: 'Front', dir: [0, 0.10, 1], drift: [3.2, 0.9, -0.9], tier: 0, boost: 1.14 },
      { name: 'outer', label: 'Right +X', dir: [1, 0.10, 0.05], drift: [5.4, 1.6, -1.2], tier: 1, boost: 1.00 },
      { name: 'inner', label: 'Left -X', dir: [-1, 0.10, 0.05], drift: [-4.8, -1.4, 1.6], tier: 1, boost: 1.00 },
      { name: 'back', label: 'Back -Z', dir: [0, 0.12, -1], drift: [-4.2, 1.2, -1.4], tier: 1, boost: 0.96 },
      { name: 'top55', label: 'Top 55°', dir: [0.10, 0.84, 0.54], drift: [3.8, -1.0, 1.2], tier: 1, boost: 1.10 },
    ];
  }

  if (rig === '16-cam-dome') {
    const specs: CameraRigSpec[] = [
      // 8 Equatorial 360° ring
      { name: 'fr45', label: 'FR 45°', dir: [0.70, 0.08, 0.71], drift: [0, 0, 0], tier: 0, boost: 1.30 },
      { name: 'fl45', label: 'FL 45°', dir: [-0.70, 0.08, 0.71], drift: [1.6, 0.5, -0.5], tier: 0, boost: 1.30 },
      { name: 'br45', label: 'BR 45°', dir: [0.70, 0.08, -0.71], drift: [-1.8, -0.5, 0.7], tier: 0, boost: 1.30 },
      { name: 'bl45', label: 'BL 45°', dir: [-0.70, 0.08, -0.71], drift: [1.4, -0.6, 0.5], tier: 0, boost: 1.30 },
      { name: 'front', label: 'Front', dir: [0, 0.08, 1], drift: [2.2, 0.6, -0.6], tier: 0, boost: 1.15 },
      { name: 'outer', label: 'Right +X', dir: [1, 0.08, 0.04], drift: [3.4, 1.0, -0.9], tier: 1, boost: 1.02 },
      { name: 'inner', label: 'Left -X', dir: [-1, 0.08, 0.04], drift: [-3.2, -0.9, 1.1], tier: 1, boost: 1.02 },
      { name: 'back', label: 'Back -Z', dir: [0, 0.10, -1], drift: [-2.8, 0.8, -1.0], tier: 1, boost: 1.00 },
      // 4 High Dome (+48°)
      { name: 'hi_f', label: 'High Front', dir: [0, 0.74, 0.67], drift: [2.4, -0.7, 0.8], tier: 1, boost: 1.05 },
      { name: 'hi_b', label: 'High Back', dir: [0, 0.74, -0.67], drift: [-2.2, 0.6, -0.8], tier: 1, boost: 1.05 },
      { name: 'hi_r', label: 'High Right', dir: [0.67, 0.74, 0], drift: [2.0, -0.5, 0.6], tier: 1, boost: 1.00 },
      { name: 'hi_l', label: 'High Left', dir: [-0.67, 0.74, 0], drift: [-2.0, 0.5, -0.6], tier: 1, boost: 1.00 },
      // 4 Low Under-Cut (-38° looking up under chin, arms, skirt, hands!)
      { name: 'lo_fr', label: 'Under FR', dir: [0.56, -0.61, 0.56], drift: [-1.6, 0.4, -0.4], tier: 2, boost: 0.96 },
      { name: 'lo_fl', label: 'Under FL', dir: [-0.56, -0.61, 0.56], drift: [1.6, -0.4, 0.4], tier: 2, boost: 0.96 },
      { name: 'lo_br', label: 'Under BR', dir: [0.56, -0.61, -0.56], drift: [-1.4, -0.5, 0.5], tier: 2, boost: 0.94 },
      { name: 'lo_bl', label: 'Under BL', dir: [-0.56, -0.61, -0.56], drift: [1.4, 0.5, -0.5], tier: 2, boost: 0.94 },
    ];
    return specs;
  }

  if (rig === '24-cam-geodesic') {
    const specs: CameraRigSpec[] = [
      // 8 Equatorial
      { name: 'fr45', label: 'FR 45°', dir: [0.70, 0.06, 0.71], drift: [0, 0, 0], tier: 0, boost: 1.28 },
      { name: 'fl45', label: 'FL 45°', dir: [-0.70, 0.06, 0.71], drift: [1.2, 0.4, -0.4], tier: 0, boost: 1.28 },
      { name: 'br45', label: 'BR 45°', dir: [0.70, 0.06, -0.71], drift: [-1.4, -0.4, 0.5], tier: 0, boost: 1.28 },
      { name: 'bl45', label: 'BL 45°', dir: [-0.70, 0.06, -0.71], drift: [1.1, -0.5, 0.4], tier: 0, boost: 1.28 },
      { name: 'front', label: 'Front', dir: [0, 0.06, 1], drift: [1.6, 0.4, -0.4], tier: 0, boost: 1.16 },
      { name: 'outer', label: 'Right +X', dir: [1, 0.06, 0.03], drift: [2.2, 0.7, -0.6], tier: 1, boost: 1.04 },
      { name: 'inner', label: 'Left -X', dir: [-1, 0.06, 0.03], drift: [-2.0, -0.6, 0.7], tier: 1, boost: 1.04 },
      { name: 'back', label: 'Back -Z', dir: [0, 0.08, -1], drift: [-1.8, 0.5, -0.6], tier: 1, boost: 1.02 },
    ];
    // 6 Upper Ring (+42°)
    for (let k = 0; k < 6; k++) {
      const a = (k * Math.PI) / 3 + Math.PI / 6;
      const d = normalize3(Math.cos(a) * 0.74, 0.67, Math.sin(a) * 0.74);
      specs.push({
        name: `up_${k}`,
        label: `Up ${Math.round((a * 180) / Math.PI)}°`,
        dir: d,
        drift: [k % 2 === 0 ? 1.4 : -1.4, 0.3, -0.3],
        tier: 1,
        boost: 1.02,
      });
    }
    // 6 Lower Under-Cut Ring (-36°)
    for (let k = 0; k < 6; k++) {
      const a = (k * Math.PI) / 3;
      const d = normalize3(Math.cos(a) * 0.81, -0.59, Math.sin(a) * 0.81);
      specs.push({
        name: `low_${k}`,
        label: `Under ${Math.round((a * 180) / Math.PI)}°`,
        dir: d,
        drift: [k % 2 === 0 ? -1.2 : 1.2, -0.3, 0.3],
        tier: 2,
        boost: 0.96,
      });
    }
    // 4 Polar & Steep Crevice Cams (Zenith, Nadir, Steep Front-Up, Steep Back-Down)
    specs.push(
      { name: 'top_z', label: 'Zenith +Y', dir: [0.08, 0.98, 0.18], drift: [1.5, -0.4, 0.4], tier: 1, boost: 1.02 },
      { name: 'bot_n', label: 'Nadir -Y', dir: [-0.08, -0.96, 0.26], drift: [-1.5, 0.4, -0.4], tier: 2, boost: 0.92 },
      { name: 'chin_up', label: 'Under-Chin', dir: [0.0, -0.78, 0.62], drift: [0.8, 0.2, -0.2], tier: 2, boost: 0.95 },
      { name: 'neck_bk', label: 'Under-Back', dir: [0.0, -0.78, -0.62], drift: [-0.8, -0.2, 0.2], tier: 2, boost: 0.95 },
    );
    return specs;
  }

  // 32-cam-ultra: 4 anchor cardinals + 28 uniform Fibonacci sphere directions spanning -58°..+84°
  const specs: CameraRigSpec[] = [
    { name: 'front', label: 'Front', dir: [0, 0.08, 1], drift: [0, 0, 0], tier: 0, boost: 1.24 },
    { name: 'outer', label: 'Right +X', dir: [1, 0.08, 0.02], drift: [1.4, 0.4, -0.4], tier: 0, boost: 1.12 },
    { name: 'inner', label: 'Left -X', dir: [-1, 0.08, 0.02], drift: [-1.4, -0.4, 0.4], tier: 0, boost: 1.12 },
    { name: 'back', label: 'Back -Z', dir: [0, 0.10, -1], drift: [-1.2, 0.3, -0.3], tier: 0, boost: 1.12 },
  ];
  const fib = fibonacciSphereDirections(34, -0.84, 0.99);
  for (let i = 0; i < fib.length && specs.length < 32; i++) {
    const d = fib[i];
    specs.push({
      name: `fib_${i + 1}`,
      label: `Cam ${specs.length + 1} (${describeCameraDirection(d)})`,
      dir: d,
      drift: [((i % 3) - 1) * 1.1, 0.25, -0.25],
      tier: d[1] < -0.25 ? 2 : 1,
      boost: d[1] < -0.25 ? 0.95 : 1.04,
    });
  }
  return specs;
}

/**
 * Resamples an ExistingAlbedoInput RGBA image cleanly into a texRes×texRes Float32 RGB buffer.
 */
function sampleExistingAlbedoToRgb(src: ExistingAlbedoInput, texRes: number): Float32Array {
  const out = new Float32Array(texRes * texRes * 3);
  const sw = src.width;
  const sh = src.height;
  const rgba = src.rgba;
  for (let y = 0; y < texRes; y++) {
    const fy = (y / Math.max(1, texRes - 1)) * (sh - 1);
    const y0 = Math.floor(fy);
    const y1 = Math.min(sh - 1, y0 + 1);
    const wy = fy - y0;
    const rowOut = y * texRes;
    for (let x = 0; x < texRes; x++) {
      const fx = (x / Math.max(1, texRes - 1)) * (sw - 1);
      const x0 = Math.floor(fx);
      const x1 = Math.min(sw - 1, x0 + 1);
      const wx = fx - x0;

      const i00 = (y0 * sw + x0) * 4;
      const i10 = (y0 * sw + x1) * 4;
      const i01 = (y1 * sw + x0) * 4;
      const i11 = (y1 * sw + x1) * 4;
      const w00 = (1 - wx) * (1 - wy);
      const w10 = wx * (1 - wy);
      const w01 = (1 - wx) * wy;
      const w11 = wx * wy;

      const o3 = (rowOut + x) * 3;
      out[o3] = rgba[i00] * w00 + rgba[i10] * w10 + rgba[i01] * w01 + rgba[i11] * w11;
      out[o3 + 1] = rgba[i00 + 1] * w00 + rgba[i10 + 1] * w10 + rgba[i01 + 1] * w01 + rgba[i11 + 1] * w11;
      out[o3 + 2] = rgba[i00 + 2] * w00 + rgba[i10 + 2] * w10 + rgba[i01 + 2] * w01 + rgba[i11 + 2] * w11;
    }
  }
  return out;
}

/**
 * Refine Mode Pass 1: Ghost / Bleed-Through & Oblique Occlusion Artifact Cleaner.
 * Detects texels sitting in 3D Z-cliff / self-occlusion / grazing bleed-risk zones whose color
 * deviates anomalously from their clean, smooth, same-normal 3D surface neighborhood (e.g., dark
 * backpack-strap ghosts or hair bleed smeared onto a white shirt), then repairs them strictly
 * without crossing high-curvature crease barriers!
 */
export function cleanGhostBleedAndOcclusion(
  albRgb: Float32Array,
  uvGeo: UVGeometryBuffers,
  cliffRiskFull: Float32Array,
  uqFull: Float32Array,
  strength = 0.78,
): { cleanedTexels: number } {
  const { res, P, N, curv, ao, partId, valMask } = uvGeo;
  const Npx = res * res;
  const ghostMask = new Uint8Array(Npx);
  const targetRgb = new Float32Array(albRgb);
  let cleanedTexels = 0;

  // Ring offsets (radius 2..4px) for sampling clean surrounding same-surface donors
  const ringOffsets: [number, number][] = [];
  for (let dy = -4; dy <= 4; dy++) {
    for (let dx = -4; dx <= 4; dx++) {
      const d2 = dx * dx + dy * dy;
      if (d2 >= 4 && d2 <= 16) ringOffsets.push([dx, dy]);
    }
  }

  for (let y = 4; y < res - 4; y++) {
    const row = y * res;
    for (let x = 4; x < res - 4; x++) {
      const idx = row + x;
      if (!valMask[idx]) continue;

      // Only inspect texels sitting on smooth surfaces that are exposed to Z-cliff occlusion,
      // deep crevice occlusion, or steep grazing angles — never touch crisp flat front-facing artwork!
      const cRisk = cliffRiskFull[idx];
      const uRisk = uqFull[idx];
      const aoRisk = ao[idx] < 0.62 ? (0.62 - ao[idx]) * 1.4 : 0;
      const risk = Math.max(cRisk, uRisk > 0.48 ? (uRisk - 0.42) * 1.3 : 0, aoRisk);
      if (risk < 0.22) continue;

      // Do not overwrite sharp geometric crease/edge features themselves
      if (Math.abs(curv[idx]) > 0.28) continue;

      const idx3 = idx * 3;
      const curPart = partId[idx];
      const px = P[idx3], py = P[idx3 + 1], pz = P[idx3 + 2];
      const nx = N[idx3], ny = N[idx3 + 1], nz = N[idx3 + 2];

      const rs: number[] = [];
      const gs: number[] = [];
      const bs: number[] = [];

      for (let k = 0; k < ringOffsets.length; k++) {
        const [dx, dy] = ringOffsets[k];
        const nIdx = (y + dy) * res + (x + dx);
        if (!valMask[nIdx] || partId[nIdx] !== curPart) continue;
        // Prefer clean low-risk, low-curvature donors on the exact same smooth 3D patch
        if (cliffRiskFull[nIdx] > 0.25 || uqFull[nIdx] > 0.58 || Math.abs(curv[nIdx]) > 0.24) continue;
        const nIdx3 = nIdx * 3;
        const ndot = N[nIdx3] * nx + N[nIdx3 + 1] * ny + N[nIdx3 + 2] * nz;
        if (ndot < 0.86) continue;
        const d3 = Math.hypot(P[nIdx3] - px, P[nIdx3 + 1] - py, P[nIdx3 + 2] - pz);
        if (d3 > 0.085) continue;

        rs.push(albRgb[nIdx3]);
        gs.push(albRgb[nIdx3 + 1]);
        bs.push(albRgb[nIdx3 + 2]);
      }

      if (rs.length < 5) continue;
      const mr = medianOf(rs);
      const mg = medianOf(gs);
      const mb = medianOf(bs);

      // Compute clean donor spread (MAD) so high-frequency textures (stripes, lace, hair strands) are protected!
      let spread = 0;
      for (let k = 0; k < rs.length; k++) {
        spread += Math.abs(rs[k] - mr) + Math.abs(gs[k] - mg) + Math.abs(bs[k] - mb);
      }
      const meanSpread = spread / (rs.length * 3);
      if (meanSpread > 26) continue; // busy intentional texture detail — leave untouched!

      const cr = albRgb[idx3], cg = albRgb[idx3 + 1], cb = albRgb[idx3 + 2];
      const diff = Math.hypot(cr - mr, cg - mg, cb - mb);
      // Ghost bleed is an anomalous color/shadow outlier on an otherwise clean uniform smooth surface
      if (diff > 24 + meanSpread * 1.4) {
        const blend = clamp(strength * clamp((risk - 0.18) * 1.35, 0.35, 1.0), 0, 0.96);
        targetRgb[idx3] = cr * (1 - blend) + mr * blend;
        targetRgb[idx3 + 1] = cg * (1 - blend) + mg * blend;
        targetRgb[idx3 + 2] = cb * (1 - blend) + mb * blend;
        if (diff > 55 && blend > 0.72) {
          ghostMask[idx] = 1;
        }
        cleanedTexels++;
      }
    }
  }

  albRgb.set(targetRgb);

  // Follow-up curvature-barrier geodesic pass only on severe ghost patches so borders stay razor-sharp
  if (cleanedTexels > 0) {
    geodesicBarrierUVInpaint(albRgb, ghostMask, uvGeo, 8, 5.0);
  }

  return { cleanedTexels };
}

/**
 * Refine Mode Pass 2: 3D-Curvature- & Normal-Guided Edge/Crease Alignment.
 * Smooths jagged stair-stepping and smear along flat surfaces parallel to geometric folds
 * while enforcing strict normal + curvature + chromaticity barriers across real edges.
 */
export function alignTextureToCreasesAndEdges(
  albRgb: Float32Array,
  uvGeo: UVGeometryBuffers,
): { alignedTexels: number } {
  const { res, N, curv, partId, valMask } = uvGeo;
  const out = new Float32Array(albRgb);
  let alignedTexels = 0;
  const dirs: [number, number][] = [
    [-1, 0], [1, 0], [0, -1], [0, 1],
    [-1, -1], [1, -1], [-1, 1], [1, 1],
  ];

  for (let y = 1; y < res - 1; y++) {
    const row = y * res;
    for (let x = 1; x < res - 1; x++) {
      const idx = row + x;
      if (!valMask[idx]) continue;

      const cAbs = Math.abs(curv[idx]);
      // Focus alignment right along crease transitions & beveled zones (0.06..0.48)
      if (cAbs < 0.05 || cAbs > 0.55) continue;

      const idx3 = idx * 3;
      const curPart = partId[idx];
      const nx = N[idx3], ny = N[idx3 + 1], nz = N[idx3 + 2];
      const cr = albRgb[idx3], cg = albRgb[idx3 + 1], cb = albRgb[idx3 + 2];

      let sr = cr * 1.5, sg = cg * 1.5, sb = cb * 1.5, sw = 1.5;
      for (let d = 0; d < dirs.length; d++) {
        const nIdx = (y + dirs[d][1]) * res + (x + dirs[d][0]);
        if (!valMask[nIdx] || partId[nIdx] !== curPart) continue;
        const nIdx3 = nIdx * 3;
        const ndot = N[nIdx3] * nx + N[nIdx3 + 1] * ny + N[nIdx3 + 2] * nz;
        if (ndot < 0.90) continue; // hard geometric crease barrier!
        const cDiff = Math.abs(curv[nIdx] - curv[idx]);
        if (cDiff > 0.16) continue;

        const nr = albRgb[nIdx3], ng = albRgb[nIdx3 + 1], nb = albRgb[nIdx3 + 2];
        const dc2 = ((nr - cr) ** 2 + (ng - cg) ** 2 + (nb - cb) ** 2) / 3;
        // Edge-preserving color weight so crisp printed graphics stay sharp while noisy smear snaps to edge
        const wCol = Math.exp(-dc2 / (2 * 26 * 26));
        const wNrm = Math.pow(ndot, 12.0);
        const w = wCol * wNrm * (d < 4 ? 1.0 : 0.7);
        sr += nr * w;
        sg += ng * w;
        sb += nb * w;
        sw += w;
      }

      if (sw > 1.8) {
        const inv = 1 / sw;
        const nr = sr * inv, ng = sg * inv, nb = sb * inv;
        if (Math.abs(nr - cr) + Math.abs(ng - cg) + Math.abs(nb - cb) > 2.5) {
          out[idx3] = nr;
          out[idx3 + 1] = ng;
          out[idx3 + 2] = nb;
          alignedTexels++;
        }
      }
    }
  }

  albRgb.set(out);
  return { alignedTexels };
}

/**
 * Refine Mode Pass 3: Chroma-Preserving Local CIELAB De-Lighting.
 * Unlike global per-part median flattening (which washes out multi-colored single-mesh characters),
 * this estimates low-frequency illumination strictly within matching chroma + lightness clusters
 * so white shirts, pink hair, red bows, and black straps keep 100% of their real contrast while
 * baked lighting shadows and uneven shading blotches are smoothed out!
 */
export function flattenLocalLightingChromaSafe(
  albRgb: Float32Array,
  uvGeo: UVGeometryBuffers,
  strength = 0.45,
): { stdBefore: number; stdAfter: number } {
  const { res, valMask, partId } = uvGeo;
  const Npx = res * res;
  const L = new Float32Array(Npx);
  const A = new Float32Array(Npx);
  const B = new Float32Array(Npx);

  let sumL = 0, cnt = 0;
  for (let i = 0; i < Npx; i++) {
    if (!valMask[i]) continue;
    const [l, a, b] = rgbToLab(albRgb[i * 3], albRgb[i * 3 + 1], albRgb[i * 3 + 2]);
    L[i] = l;
    A[i] = a;
    B[i] = b;
    sumL += l;
    cnt++;
  }
  if (cnt < 16) return { stdBefore: 0, stdAfter: 0 };

  const meanBefore = sumL / cnt;
  let varBefore = 0;
  for (let i = 0; i < Npx; i++) {
    if (valMask[i]) varBefore += (L[i] - meanBefore) ** 2;
  }

  const outL = new Float32Array(L);
  // Sparse 2D bilateral kernel (radius 6px, stride 2px) gated strictly by chroma (a*,b*) and broad L*
  const offsets: [number, number][] = [];
  for (let dy = -6; dy <= 6; dy += 2) {
    for (let dx = -6; dx <= 6; dx += 2) {
      if (dx === 0 && dy === 0) continue;
      offsets.push([dx, dy]);
    }
  }

  let sumAfter = 0;
  for (let y = 6; y < res - 6; y++) {
    const row = y * res;
    for (let x = 6; x < res - 6; x++) {
      const idx = row + x;
      if (!valMask[idx]) continue;
      const curPart = partId[idx];
      const l0 = L[idx], a0 = A[idx], b0 = B[idx];

      let accL = l0, accW = 1.0;
      for (let k = 0; k < offsets.length; k++) {
        const nIdx = (y + offsets[k][1]) * res + (x + offsets[k][0]);
        if (!valMask[nIdx] || partId[nIdx] !== curPart) continue;
        const da = A[nIdx] - a0;
        const db = B[nIdx] - b0;
        const dChroma2 = da * da + db * db;
        if (dChroma2 > 144) continue; // strictly different material color!
        const dl = L[nIdx] - l0;
        if (Math.abs(dl) > 22) continue; // strictly different value material (white vs dark)!
        const w = Math.exp(-dChroma2 / 64 - (dl * dl) / 260);
        accL += L[nIdx] * w;
        accW += w;
      }

      const lLocal = accL / accW;
      // Gently equalize local baked shadow/hotspot unevenness while keeping crisp HF micro-detail
      const lNew = clamp(l0 + strength * (lLocal - l0) * 0.65, 0, 100);
      outL[idx] = lNew;
      const [nr, ng, nb] = labToRgb(lNew, a0, b0);
      albRgb[idx * 3] = nr;
      albRgb[idx * 3 + 1] = ng;
      albRgb[idx * 3 + 2] = nb;
      sumAfter += lNew;
    }
  }

  const meanAfter = sumAfter / Math.max(1, cnt);
  let varAfter = 0;
  for (let i = 0; i < Npx; i++) {
    if (valMask[i]) varAfter += (outL[i] - meanAfter) ** 2;
  }

  return {
    stdBefore: Number(Math.sqrt(varBefore / cnt).toFixed(2)),
    stdAfter: Number(Math.sqrt(varAfter / cnt).toFixed(2)),
  };
}

/**
 * Refine Mode Pass 4: Halo-Clamped Micro-Detail Sharpening on Luminance.
 * Enhances fine fabric weave, hair strands, collar stitching, and emblem crisping without color fringes.
 */
export function sharpenAlbedoLabDetail(
  albRgb: Float32Array,
  uvGeo: UVGeometryBuffers,
  amount = 0.42,
): void {
  if (amount <= 0.01) return;
  const { res, valMask, partId } = uvGeo;
  const out = new Float32Array(albRgb);
  const k = clamp(amount, 0, 1) * 0.55;

  for (let y = 1; y < res - 1; y++) {
    const row = y * res;
    for (let x = 1; x < res - 1; x++) {
      const idx = row + x;
      if (!valMask[idx]) continue;
      const pid = partId[idx];
      const n0 = idx - 1, n1 = idx + 1, n2 = idx - res, n3 = idx + res;
      if (
        !valMask[n0] || !valMask[n1] || !valMask[n2] || !valMask[n3] ||
        partId[n0] !== pid || partId[n1] !== pid || partId[n2] !== pid || partId[n3] !== pid
      ) {
        continue;
      }
      const idx3 = idx * 3;
      const lum = 0.299 * albRgb[idx3] + 0.587 * albRgb[idx3 + 1] + 0.114 * albRgb[idx3 + 2];
      const lumNb =
        0.25 *
        (0.299 * (albRgb[n0 * 3] + albRgb[n1 * 3] + albRgb[n2 * 3] + albRgb[n3 * 3]) +
          0.587 * (albRgb[n0 * 3 + 1] + albRgb[n1 * 3 + 1] + albRgb[n2 * 3 + 1] + albRgb[n3 * 3 + 1]) +
          0.114 * (albRgb[n0 * 3 + 2] + albRgb[n1 * 3 + 2] + albRgb[n2 * 3 + 2] + albRgb[n3 * 3 + 2]));
      const detail = clamp((lum - lumNb) * k, -18, 18);
      out[idx3] = clamp(albRgb[idx3] + detail, 0, 255);
      out[idx3 + 1] = clamp(albRgb[idx3 + 1] + detail, 0, 255);
      out[idx3 + 2] = clamp(albRgb[idx3 + 2] + detail, 0, 255);
    }
  }
  albRgb.set(out);
}

/**
 * Lightweight UV-Island-Aware, Part-ID-Aware, Edge-Preserving Bilateral Post-Processing Filter.
 * Smooths projection/baking micro-noise on generated textures BEFORE they are applied to the
 * material stack while strictly preserving sharp color edges, geometric creases (ndot >= 0.86),
 * Part-ID boundaries, and UV island borders.
 */
export function applyBilateralPostFilter(
  albRgb: Float32Array,
  uvGeo: UVGeometryBuffers,
  radius: 1 | 2 = 1,
  sigmaColor = 18.0,
  sigmaSpace = 1.4,
): {
  denoisedTexels: number;
  noiseBefore: number;
  noiseAfter: number;
  noiseReductionPct: number;
} {
  const { res, valMask, partId, N } = uvGeo;
  const r = radius === 2 ? 2 : 1;
  const safeSigmaColor = clamp(sigmaColor, 4, 64);
  const safeSigmaSpace = clamp(sigmaSpace, 0.4, 4.0);
  const inv2SigmaC2 = 1 / (2 * safeSigmaColor * safeSigmaColor);
  const inv2SigmaS2 = 1 / (2 * safeSigmaSpace * safeSigmaSpace);

  // Precompute spatial Gaussian kernel weights for the small (2r+1)x(2r+1) window
  const kSide = r * 2 + 1;
  const spatialW = new Float32Array(kSide * kSide);
  for (let dy = -r; dy <= r; dy++) {
    for (let dx = -r; dx <= r; dx++) {
      spatialW[(dy + r) * kSide + (dx + r)] = Math.exp(-(dx * dx + dy * dy) * inv2SigmaS2);
    }
  }

  // Measure high-frequency local Laplacian residual on smooth same-part texels before filtering
  const measureNoise = (buf: Float32Array): number => {
    let sum = 0;
    let cnt = 0;
    const step = res >= 512 ? 2 : 1;
    for (let y = 1; y < res - 1; y += step) {
      const row = y * res;
      for (let x = 1; x < res - 1; x += step) {
        const idx = row + x;
        if (!valMask[idx]) continue;
        const p = partId[idx];
        const l = idx - 1, ri = idx + 1, u = idx - res, d = idx + res;
        if (
          !valMask[l] || !valMask[ri] || !valMask[u] || !valMask[d] ||
          partId[l] !== p || partId[ri] !== p || partId[u] !== p || partId[d] !== p
        ) {
          continue;
        }
        const i3 = idx * 3;
        const avgR = 0.25 * (buf[l * 3] + buf[ri * 3] + buf[u * 3] + buf[d * 3]);
        const avgG = 0.25 * (buf[l * 3 + 1] + buf[ri * 3 + 1] + buf[u * 3 + 1] + buf[d * 3 + 1]);
        const avgB = 0.25 * (buf[l * 3 + 2] + buf[ri * 3 + 2] + buf[u * 3 + 2] + buf[d * 3 + 2]);
        const dr = buf[i3] - avgR;
        const dg = buf[i3 + 1] - avgG;
        const db = buf[i3 + 2] - avgB;
        const diff = Math.sqrt((dr * dr + dg * dg + db * db) / 3);
        // Ignore high-contrast intentional artwork edges (> 2.2 * sigmaColor) when measuring grain
        if (diff <= safeSigmaColor * 2.2) {
          sum += diff;
          cnt++;
        }
      }
    }
    return cnt > 0 ? sum / cnt : 0;
  };

  const noiseBefore = measureNoise(albRgb);
  const out = new Float32Array(albRgb);
  let denoisedTexels = 0;

  for (let y = r; y < res - r; y++) {
    const row = y * res;
    for (let x = r; x < res - r; x++) {
      const idx = row + x;
      if (!valMask[idx]) continue;

      const curPart = partId[idx];
      const idx3 = idx * 3;
      const cr = albRgb[idx3];
      const cg = albRgb[idx3 + 1];
      const cb = albRgb[idx3 + 2];
      const nx = N[idx3];
      const ny = N[idx3 + 1];
      const nz = N[idx3 + 2];

      let sumR = cr;
      let sumG = cg;
      let sumB = cb;
      let sumW = 1.0;

      for (let dy = -r; dy <= r; dy++) {
        const nRow = (y + dy) * res;
        const kRow = (dy + r) * kSide;
        for (let dx = -r; dx <= r; dx++) {
          if (dx === 0 && dy === 0) continue;
          const nIdx = nRow + (x + dx);
          if (!valMask[nIdx] || partId[nIdx] !== curPart) continue;
          const n3 = nIdx * 3;
          // Preserve sharp geometric creases & bevel corners
          const ndot = N[n3] * nx + N[n3 + 1] * ny + N[n3 + 2] * nz;
          if (ndot < 0.86) continue;

          const dr = albRgb[n3] - cr;
          const dg = albRgb[n3 + 1] - cg;
          const db = albRgb[n3 + 2] - cb;
          const cDistSq = 0.299 * dr * dr + 0.587 * dg * dg + 0.114 * db * db;
          const w = spatialW[kRow + (dx + r)] * Math.exp(-cDistSq * inv2SigmaC2);
          sumR += albRgb[n3] * w;
          sumG += albRgb[n3 + 1] * w;
          sumB += albRgb[n3 + 2] * w;
          sumW += w;
        }
      }

      if (sumW > 1.001) {
        const inv = 1 / sumW;
        const nr = sumR * inv;
        const ng = sumG * inv;
        const nb = sumB * inv;
        out[idx3] = nr;
        out[idx3 + 1] = ng;
        out[idx3 + 2] = nb;
        if (Math.abs(nr - cr) + Math.abs(ng - cg) + Math.abs(nb - cb) > 0.35) {
          denoisedTexels++;
        }
      }
    }
  }

  albRgb.set(out);
  const noiseAfter = measureNoise(albRgb);
  const noiseReductionPct =
    noiseBefore > 1e-4
      ? Number(clamp(((noiseBefore - noiseAfter) / noiseBefore) * 100, 0, 99.9).toFixed(1))
      : 0;

  return {
    denoisedTexels,
    noiseBefore: Number(noiseBefore.toFixed(3)),
    noiseAfter: Number(noiseAfter.toFixed(3)),
    noiseReductionPct,
  };
}

/**
 * Smooth 5-stop perceptual scientific heatmap for NI-Tex UQ Uncertainty:
 * 0.00 = Deep Teal (Confident Multi-View) -> 0.28 = Emerald -> 0.52 = Amber Yellow (Grazing)
 * -> 0.76 = Orange (High Risk/Bleed) -> 1.00 = Crimson Red (True Unpainted Blind Pocket).
 */
function uqToScientificRgb(u: number): [number, number, number] {
  const t = clamp(u, 0, 1);
  const stops: [number, number, number, number][] = [
    [0.00, 14, 138, 120],
    [0.28, 52, 196, 128],
    [0.52, 242, 201, 76],
    [0.76, 242, 132, 48],
    [1.00, 232, 54, 58],
  ];
  for (let i = 0; i < stops.length - 1; i++) {
    const a = stops[i];
    const b = stops[i + 1];
    if (t <= b[0]) {
      const f = (t - a[0]) / Math.max(1e-5, b[0] - a[0]);
      return [
        Math.round(a[1] + (b[1] - a[1]) * f),
        Math.round(a[2] + (b[2] - a[2]) * f),
        Math.round(a[3] + (b[3] - a[3]) * f),
      ];
    }
  }
  return [232, 54, 58];
}

export interface ReferenceViewPixelMap {
  rgba: Uint8ClampedArray;
  width: number;
  height: number;
}

/**
 * Fast geometry-only UV baker (Curvature + 3D Mesh AO + UV Geometry buffers) for uploaded
 * GLB assets that already carry their own embedded PBR textures.
 */
export function bakeMeshGeometryOnly(
  bundle: MeshBundle,
  texRes = 512,
  partFilterIndices?: number[],
): {
  uvGeo: UVGeometryBuffers;
  curvatureRgba: Uint8ClampedArray;
  aoRgba: Uint8ClampedArray;
} {
  const geo = buildUnifiedGeometry(bundle, partFilterIndices);
  const vcurv = computeVertexCurvature(geo.verts, geo.vnorm, geo.tris);
  const vao = computeVertexMeshAO(geo.verts, geo.vnorm, geo.tris, 0.24, 0.55, 0.20);
  const uvGeo = rasterizeUVGeometry(geo, vcurv, vao, texRes);
  const aoPadded = dilateScalarUVPadding(uvGeo.ao, uvGeo.valMask, texRes, 12);
  const curvPadded = dilateScalarUVPadding(uvGeo.curv, uvGeo.valMask, texRes, 12);
  const totalPx = texRes * texRes;
  const curvatureRgba = new Uint8ClampedArray(totalPx * 4);
  const aoRgba = new Uint8ClampedArray(totalPx * 4);
  for (let i = 0; i < totalPx; i++) {
    const cByte = clamp(Math.round((curvPadded[i] * 0.5 + 0.5) * 255), 0, 255);
    const aByte = clamp(Math.round(aoPadded[i] * 255), 25, 255);
    curvatureRgba[i * 4] = cByte;
    curvatureRgba[i * 4 + 1] = cByte;
    curvatureRgba[i * 4 + 2] = cByte;
    curvatureRgba[i * 4 + 3] = 255;
    aoRgba[i * 4] = aByte;
    aoRgba[i * 4 + 1] = aByte;
    aoRgba[i * 4 + 2] = aByte;
    aoRgba[i * 4 + 3] = 255;
  }
  return { uvGeo, curvatureRgba, aoRgba };
}

function applyReferenceImageToView(
  view: OrthoCameraView,
  ref: ReferenceViewPixelMap,
): void {
  const { size, cmask, paintedRgb } = view;
  let minX = size, maxX = 0, minY = size, maxY = 0;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      if (cmask[y * size + x] > 127) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  const bw = Math.max(1, maxX - minX);
  const bh = Math.max(1, maxY - minY);

  for (let y = minY; y <= maxY; y++) {
    const v = (y - minY) / bh;
    const ry = clamp(Math.floor(v * (ref.height - 1)), 0, ref.height - 1);
    for (let x = minX; x <= maxX; x++) {
      const idx = y * size + x;
      if (cmask[idx] <= 127) continue;
      const u = (x - minX) / bw;
      const rx = clamp(Math.floor(u * (ref.width - 1)), 0, ref.width - 1);
      const rIdx = (ry * ref.width + rx) * 4;
      const alpha = ref.rgba[rIdx + 3] / 255;
      if (alpha < 0.05) continue;
      paintedRgb[idx * 3] = paintedRgb[idx * 3] * (1 - alpha) + ref.rgba[rIdx] * alpha;
      paintedRgb[idx * 3 + 1] = paintedRgb[idx * 3 + 1] * (1 - alpha) + ref.rgba[rIdx + 1] * alpha;
      paintedRgb[idx * 3 + 2] = paintedRgb[idx * 3 + 2] * (1 - alpha) + ref.rgba[rIdx + 2] * alpha;
    }
  }
}

/**
 * Full end-to-end ProPBRPainter v4.2 Pipeline Runner supporting BOTH:
 * 1. `refine-existing`: Refines the model's existing UV + Albedo (Ghost/Bleed-Through cleanup,
 *    Crease/Edge alignment, 3D UV seam healing, Chroma-safe CIELAB de-lighting, Micro-detail
 *    sharpening, Dual-Scale Normal & Roughness synthesis) while shooting multi-camera views of
 *    the real textured model for URA/NI-Tex blind-spot & occlusion diagnostics!
 * 2. `generate-multiview`: Projects 5..32 cameras + up to 12 Active Blind-Spot Fibonacci cameras
 *    (+ optional 3-view references) into a clean, seam-bridged, de-lit PBR material pack!
 */
export function runProPBRPipeline(
  bundle: MeshBundle,
  flags: ProPBRFlags,
  palette: ProPBRPalettePreset,
  decal: ProPBRDecalConfig,
  texRes = 512,
  viewSize = 512,
  referenceViews?: Partial<Record<'front' | 'outer' | 'back', ReferenceViewPixelMap>>,
  partFilterIndices?: number[],
  existingAlbedoInput?: ExistingAlbedoInput | null,
  uvPaddingPx = 8,
  preview = rgbBufferToDataUrl,
): ProPBRBakeOutput {
  const t0 = performance.now();
  const geo = buildUnifiedGeometry(bundle, partFilterIndices);
  const vcurv = computeVertexCurvature(geo.verts, geo.vnorm, geo.tris);
  const vao = computeVertexMeshAO(geo.verts, geo.vnorm, geo.tris, 0.24, 0.55, 0.20);
  const uvGeo = rasterizeUVGeometry(geo, vcurv, vao, texRes);

  const isRefineMode = flags.pipelineMode === 'refine-existing' && Boolean(existingAlbedoInput);
  const existingAlbedoRgb =
    isRefineMode && existingAlbedoInput ? sampleExistingAlbedoToRgb(existingAlbedoInput, texRes) : null;

  // Keep a high-resolution albedo buffer (up to 2048px when available) for razor-sharp macro camera sampling!
  const cameraAlbedoSource = (() => {
    if (!existingAlbedoInput) return null;
    const nativeMax = Math.max(existingAlbedoInput.width, existingAlbedoInput.height);
    const camAlbRes = clamp(nativeMax, texRes, 2048);
    if (existingAlbedoRgb && camAlbRes === texRes) {
      return { rgb: existingAlbedoRgb, res: texRes };
    }
    return { rgb: sampleExistingAlbedoToRgb(existingAlbedoInput, camAlbRes), res: camAlbRes };
  })();

  const ctr: [number, number, number] = [
    0.5 * (geo.boundsMin[0] + geo.boundsMax[0]),
    0.5 * (geo.boundsMin[1] + geo.boundsMax[1]),
    0.5 * (geo.boundsMin[2] + geo.boundsMax[2]),
  ];
  const span = Math.max(
    geo.boundsMax[0] - geo.boundsMin[0],
    geo.boundsMax[1] - geo.boundsMin[1],
    geo.boundsMax[2] - geo.boundsMin[2],
  ) * 1.24;

  const viewSpecs = buildCameraRigSpecs(flags.cameraRig, geo);
  // Honor requested high-res camera capture (384..1024px in UI, or smaller in fast unit tests)
  const effViewSize = clamp(Math.round(viewSize), 64, 1024);

  const views = viewSpecs.map((spec) => {
    const camCtr = spec.targetCtr ?? ctr;
    const camSpan = spec.spanOverride ?? span;
    const v = renderClayAndPaintedView(
      geo,
      vcurv,
      vao,
      spec.name,
      spec.label,
      camCtr,
      spec.dir,
      camSpan,
      effViewSize,
      palette,
      isRefineMode ? [0, 0, 0] : spec.drift,
      spec.tier,
      spec.boost,
      cameraAlbedoSource,
      spec.segment ?? 'Full Model',
    );
    if (!isRefineMode && referenceViews) {
      const vz = v.V_dir[2];
      const vx = Math.abs(v.V_dir[0]);
      const refMap =
        vz > 0.52
          ? referenceViews.front
          : vz < -0.52
            ? referenceViews.back
            : vx > 0.58
              ? referenceViews.outer
              : undefined;
      if (refMap) {
        applyReferenceImageToView(v, refMap);
      }
    }
    const cliffJump = Math.max(0.04, (camSpan / effViewSize) * 4.8);
    const erodePx = effViewSize >= 320 ? flags.uraCliffErodePx : Math.min(1, flags.uraCliffErodePx);
    v.cmaskClean = flags.useUraCull
      ? computeUraCleanMask(v.zbuf, v.cmask, v.size, cliffJump, erodePx)
      : computeUraCleanMask(v.zbuf, v.cmask, v.size, 999, 1);
    v.djAtt = computeSoftDepthJumpAttenuation(v.zbuf, v.cmask, v.size, cliffJump, 0.06);
    return v;
  });

  // Compact list of valid UV texels for fast projection
  const validIndices: number[] = [];
  for (let i = 0; i < uvGeo.valMask.length; i++) {
    if (uvGeo.valMask[i]) validIndices.push(i);
  }
  const M = validIndices.length;
  const validP = new Float32Array(M * 3);
  const validN = new Float32Array(M * 3);
  const validPart = new Uint8Array(M);
  for (let i = 0; i < M; i++) {
    const vIdx = validIndices[i];
    const idx3 = vIdx * 3;
    validP[i * 3] = uvGeo.P[idx3];
    validP[i * 3 + 1] = uvGeo.P[idx3 + 1];
    validP[i * 3 + 2] = uvGeo.P[idx3 + 2];
    validN[i * 3] = uvGeo.N[idx3];
    validN[i * 3 + 1] = uvGeo.N[idx3 + 1];
    validN[i * 3 + 2] = uvGeo.N[idx3 + 2];
    validPart[i] = uvGeo.partId[vIdx];
  }

  // Stage 1B: Active 3D-Scanner Full-Sphere Blind-Spot Hunter (Greedy Set-Cover with Macro Pocket Framing)
  const maxExtra = clamp(Math.round(flags.activeScannerMaxCams ?? 6), 0, 12);
  const nCand = clamp(Math.round(flags.activeScannerCandidates ?? 48), 24, 96);
  const tgtCov = clamp(flags.activeScannerTargetCov ?? 0.97, 0.85, 0.995);

  const activeScanner =
    flags.useActiveScanner && maxExtra > 0
      ? planActiveCameraSet(geo, validP, validN, ctr, span, views, {
          nCandidates: nCand,
          maxExtraCams: maxExtra,
          targetCoverage: tgtCov,
          minDot: Math.max(0.22, flags.uraMinDot),
          scanRes: 72,
        })
      : { selectedDirs: [], selectedTargets: [], log: [] };

  if (flags.useActiveScanner && activeScanner.selectedTargets.length > 0) {
    const erodePx = effViewSize >= 320 ? flags.uraCliffErodePx : Math.min(1, flags.uraCliffErodePx);
    activeScanner.selectedTargets.forEach((tgt, idx) => {
      const scanCliffJump = Math.max(0.04, (tgt.span / effViewSize) * 4.8);
      const scanView = renderClayAndPaintedView(
        geo,
        vcurv,
        vao,
        `scan_${idx + 1}`,
        tgt.label,
        tgt.ctr,
        tgt.dir,
        tgt.span,
        effViewSize,
        palette,
        [0, 0, 0],
        2,
        1.04,
        cameraAlbedoSource,
        'Blind-Spot',
      );
      scanView.isBlindSpotCam = true;
      scanView.cmaskClean = flags.useUraCull
        ? computeUraCleanMask(scanView.zbuf, scanView.cmask, scanView.size, scanCliffJump, erodePx)
        : computeUraCleanMask(scanView.zbuf, scanView.cmask, scanView.size, 999, 1);
      scanView.djAtt = computeSoftDepthJumpAttenuation(scanView.zbuf, scanView.cmask, scanView.size, scanCliffJump, 0.06);
      views.push(scanView);
    });
  }

  // Stage 2: Cross-view CIELAB Harmonization (skipped in Refine mode where views sample unified Albedo)
  const labReport =
    flags.useLabHarmonize && !isRefineMode
      ? harmonizeViewsExposureLab(validP, validN, views, 0, 12.0, 5.0, validPart)
      : views.map((v) => ({ name: v.name, dL: 0, da: 0, db: 0, overlap: 0 }));

  // Stage 3: Multi-Band Projection + Continuous NI-Tex UQ + Z-Cliff Bleed Risk
  const proj = projectPerTexelMultibandAndUQ(validP, validN, views, flags, validPart);

  const albRgb = new Float32Array(texRes * texRes * 3);
  const holeMask = new Uint8Array(texRes * texRes);
  const uqFull = new Float32Array(texRes * texRes);
  const cliffRiskFull = new Float32Array(texRes * texRes);
  const partPalette = getPaletteColorsForPreset(palette, geo.partColors);

  let hitCount = 0;
  let uqSum = 0;
  if (isRefineMode && existingAlbedoRgb) {
    // Preserve the user's real existing UV Albedo intact!
    albRgb.set(existingAlbedoRgb);
    for (let i = 0; i < M; i++) {
      const pxIdx = validIndices[i];
      uqFull[pxIdx] = proj.uncertainty[i];
      cliffRiskFull[pxIdx] = proj.cliffRisk[i];
      uqSum += proj.uncertainty[i];
      if (proj.hit[i]) hitCount++;
    }
  } else {
    for (let i = 0; i < M; i++) {
      const pxIdx = validIndices[i];
      uqFull[pxIdx] = proj.uncertainty[i];
      cliffRiskFull[pxIdx] = proj.cliffRisk[i];
      uqSum += proj.uncertainty[i];
      if (proj.hit[i]) {
        hitCount++;
        albRgb[pxIdx * 3] = proj.color[i * 3];
        albRgb[pxIdx * 3 + 1] = proj.color[i * 3 + 1];
        albRgb[pxIdx * 3 + 2] = proj.color[i * 3 + 2];
      } else {
        holeMask[pxIdx] = 1;
        const pColor = partPalette[uvGeo.partId[pxIdx] % partPalette.length];
        albRgb[pxIdx * 3] = pColor[0] * 0.72;
        albRgb[pxIdx * 3 + 1] = pColor[1] * 0.72;
        albRgb[pxIdx * 3 + 2] = pColor[2] * 0.72;
      }
    }
  }

  const blindZones = detectTopBlindZones(validP, validN, proj.uncertainty, proj.hit, 0.62, 3);
  const nextCamera = blindZones[0] ?? null;

  let geoStats = { filledCount: 0, remainingHoles: isRefineMode ? 0 : M - hitCount };
  let ghostCleanedTexels = 0;
  let creaseAlignedTexels = 0;

  if (isRefineMode) {
    // Refine Pass 1: Clean ghost bleed-through & oblique silhouette smears using 3D Z-cliff & normal barriers
    if (flags.useGhostCleanup) {
      const gRes = cleanGhostBleedAndOcclusion(
        albRgb,
        uvGeo,
        cliffRiskFull,
        uqFull,
        flags.ghostCleanStrength ?? 0.78,
      );
      ghostCleanedTexels = gRes.cleanedTexels;
    }
    // Refine Pass 2: Curvature- & normal-guided crease & hard-edge alignment
    if (flags.useCreaseEdgeAlign) {
      const cRes = alignTextureToCreasesAndEdges(albRgb, uvGeo);
      creaseAlignedTexels = cRes.alignedTexels;
    }
  } else {
    // Stage 4A: Geodesic Curvature-Barrier UV Inpaint for multi-view projection holes
    geoStats = flags.useGeodesicUvInpaint
      ? geodesicBarrierUVInpaint(albRgb, holeMask, uvGeo, flags.geodesicIters, 4.0)
      : { filledCount: 0, remainingHoles: M - hitCount };
  }

  // Stage 4B: 3D-Aware UV Seam Bridge
  const seamStats = flags.use3dSeamBridge
    ? blend3DUVSeams(albRgb, uvGeo, 0.055, 8.0, 0.72, isRefineMode ? 0.48 : 0.55)
    : { seamTexels: 0, bridged: 0, meanDiffBefore: 0, meanDiffAfter: 0 };

  // Stage 4C: Smooth-Strip 3D Bevel Cleaner + Flat-Normal Rim Cleaning
  const bevelStats = flags.useBevelCleaner
    ? clean3DBevelFacesFromConvexNeighbor(
        albRgb,
        texRes,
        geo,
        22.0,
        24.0,
        24.0,
        0.96,
        flags.onlyUpwardRims,
        isRefineMode ? 36.0 : 24.0,
      )
    : { bevelStrips: 0, bevelTris: 0, cleanedPx: 0 };

  if (flags.useFlatNormalRimClean) {
    const fnY = rasterizeFlatFaceNormalY(geo, texRes);
    for (let y = 1; y < texRes - 1; y++) {
      const row = y * texRes;
      for (let x = 1; x < texRes - 1; x++) {
        const idx = row + x;
        if (!uvGeo.valMask[idx] || fnY[idx] < 0.45) continue;
        const lum = (albRgb[idx * 3] + albRgb[idx * 3 + 1] + albRgb[idx * 3 + 2]) / 3;
        if (lum >= 135) continue;
        const pid = uvGeo.partId[idx];
        let bestLum = lum;
        let bestIdx = -1;
        const nbs = [idx - 1, idx + 1, idx - texRes, idx + texRes];
        for (const nb of nbs) {
          if (!uvGeo.valMask[nb] || uvGeo.partId[nb] !== pid || fnY[nb] > 0.45) continue;
          const nbLum = (albRgb[nb * 3] + albRgb[nb * 3 + 1] + albRgb[nb * 3 + 2]) / 3;
          if (nbLum > bestLum + (isRefineMode ? 42 : 32)) {
            bestLum = nbLum;
            bestIdx = nb;
          }
        }
        if (bestIdx >= 0) {
          albRgb[idx * 3] = albRgb[bestIdx * 3] * 0.96;
          albRgb[idx * 3 + 1] = albRgb[bestIdx * 3 + 1] * 0.96;
          albRgb[idx * 3 + 2] = albRgb[bestIdx * 3 + 2] * 0.96;
          bevelStats.cleanedPx++;
        }
      }
    }
  }

  // Stage 4D: CIELAB De-Lighting (chroma-safe local cluster in Refine mode so multi-color characters never wash out!)
  const delightStats = flags.useLabMaterialDelight
    ? isRefineMode
      ? flattenLocalLightingChromaSafe(albRgb, uvGeo, 0.45)
      : flattenMaterialLightingLab(albRgb, uvGeo, 0.85, Math.max(6, Math.round(texRes / 48)))
    : { stdBefore: 0, stdAfter: 0 };

  // Optional FabricDiffusion planar decal
  if (decal.enabled) {
    projectPlanarDecal(albRgb, uvGeo, decal, ctr, span * 0.55);
  }

  // Stage 5A: Soft AO De-lighting
  if (flags.useAoDelight) {
    delightAlbedoWithAO(albRgb, uvGeo.ao, uvGeo.valMask, isRefineMode ? 0.14 : 0.22);
  }

  // Stage 5A-2: Micro-Detail Sharpening (Refine mode or when explicitly enabled)
  if (isRefineMode && flags.useMicroDetailSharpen) {
    sharpenAlbedoLabDetail(albRgb, uvGeo, flags.detailSharpenAmount ?? 0.42);
  }

  // Stage 5A-3: Edge-Preserving Lightweight Bilateral Post-Processing Filter
  // Reduces projection/bake noise artifacts BEFORE UV gutter dilation & material stack application!
  const bilateralStats = flags.useBilateralPostFilter
    ? applyBilateralPostFilter(
        albRgb,
        uvGeo,
        flags.bilateralRadius ?? 1,
        flags.bilateralSigmaColor ?? 18,
        flags.bilateralSigmaSpace ?? 1.4,
      )
    : { denoisedTexels: 0, noiseBefore: 0, noiseAfter: 0, noiseReductionPct: 0 };

  // Multi-channel UV island gutter dilation synchronized with UV Unwrapper islandPaddingPx
  const effectivePadPx = clamp(Math.round(uvPaddingPx), 0, 64);
  const padIters = clamp(
    Math.max(Math.round(texRes / 48), Math.round((Math.max(4, effectivePadPx) / 1024) * texRes * 1.35)),
    4,
    48,
  );
  dilateUVPadding(albRgb, uvGeo.valMask, texRes, padIters);
  const aoPadded = dilateScalarUVPadding(uvGeo.ao, uvGeo.valMask, texRes, padIters);
  const curvPadded = dilateScalarUVPadding(uvGeo.curv, uvGeo.valMask, texRes, padIters);
  const uqPadded = dilateScalarUVPadding(uqFull, uvGeo.valMask, texRes, padIters);
  const partIdPadded = dilateUint8UVPadding(uvGeo.partId, uvGeo.valMask, texRes, padIters);

  // Build RGBA output buffers + physically-aware roughness/metallic
  const totalPx = texRes * texRes;
  const baseColorRgba = new Uint8ClampedArray(totalPx * 4);
  const roughnessRgba = new Uint8ClampedArray(totalPx * 4);
  const metallicRgba = new Uint8ClampedArray(totalPx * 4);
  const aoRgba = new Uint8ClampedArray(totalPx * 4);
  const uncertaintyRgba = new Uint8ClampedArray(totalPx * 4);
  const curvatureRgba = new Uint8ClampedArray(totalPx * 4);

  for (let i = 0; i < totalPx; i++) {
    const r = clamp(Math.round(albRgb[i * 3]), 0, 255);
    const g = clamp(Math.round(albRgb[i * 3 + 1]), 0, 255);
    const b = clamp(Math.round(albRgb[i * 3 + 2]), 0, 255);
    baseColorRgba[i * 4] = r;
    baseColorRgba[i * 4 + 1] = g;
    baseColorRgba[i * 4 + 2] = b;
    baseColorRgba[i * 4 + 3] = 255;

    const pId = partIdPadded[i];
    const baseRough = pId < geo.partRoughness.length ? geo.partRoughness[pId] : 0.55;
    const baseMetal = pId < geo.partMetalness.length ? geo.partMetalness[pId] : 0.05;
    const lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
    const roughAdj = isRefineMode
      ? baseRough + (0.5 - lum) * 0.14 + (1.0 - aoPadded[i]) * 0.12 - Math.max(0, curvPadded[i]) * 0.08
      : baseRough + (0.5 - lum) * 0.08;
    const roughByte = clamp(Math.round(roughAdj * 255), 18, 245);
    const metalByte = clamp(Math.round(baseMetal * 255), 0, 255);
    const aoByte = clamp(Math.round(aoPadded[i] * 255), 25, 255);

    roughnessRgba[i * 4] = roughByte;
    roughnessRgba[i * 4 + 1] = roughByte;
    roughnessRgba[i * 4 + 2] = roughByte;
    roughnessRgba[i * 4 + 3] = 255;

    metallicRgba[i * 4] = metalByte;
    metallicRgba[i * 4 + 1] = metalByte;
    metallicRgba[i * 4 + 2] = metalByte;
    metallicRgba[i * 4 + 3] = 255;

    aoRgba[i * 4] = aoByte;
    aoRgba[i * 4 + 1] = aoByte;
    aoRgba[i * 4 + 2] = aoByte;
    aoRgba[i * 4 + 3] = 255;

    const [ur, ug, ub] = uqToScientificRgb(uqPadded[i]);
    uncertaintyRgba[i * 4] = ur;
    uncertaintyRgba[i * 4 + 1] = ug;
    uncertaintyRgba[i * 4 + 2] = ub;
    uncertaintyRgba[i * 4 + 3] = 255;

    const cNorm = clamp(curvPadded[i] * 0.5 + 0.5, 0, 1);
    curvatureRgba[i * 4] = Math.round(cNorm * 255);
    curvatureRgba[i * 4 + 1] = Math.round(cNorm * 255);
    curvatureRgba[i * 4 + 2] = Math.round(cNorm * 255);
    curvatureRgba[i * 4 + 3] = 255;
  }

  // Stage 5B: Dual-Scale Normal Map computed on seam-padded channels + post-dilated UV borders
  const normalRgba = flags.useDualScaleNormal
    ? (() => {
        const nrm = synthesizeDualScaleNormal(
          albRgb,
          texRes,
          aoPadded,
          curvPadded,
          isRefineMode ? 0.52 : 0.44,
          isRefineMode ? 0.24 : 0.28,
        );
        dilateRgbaUVPadding(nrm, uvGeo.valMask, texRes, Math.max(8, Math.round(padIters * 0.75)));
        return nrm;
      })()
    : (() => {
        const flat = new Uint8ClampedArray(totalPx * 4);
        for (let i = 0; i < totalPx; i++) {
          flat[i * 4] = 128;
          flat[i * 4 + 1] = 128;
          flat[i * 4 + 2] = 255;
          flat[i * 4 + 3] = 255;
        }
        return flat;
      })();

  const viewThumbs: ProPBRViewThumb[] = views.map((v, idx) => {
    let silPx = 0;
    let cleanPx = 0;
    for (let p = 0; p < v.cmask.length; p++) {
      if (v.cmask[p] > 127) {
        silPx++;
        if (v.cmaskClean[p] || v.djAtt[p] >= 0.5) cleanPx++;
      }
    }
    return {
      name: v.name,
      label: v.label,
      segment: v.segment ?? 'Full Model',
      direction: [
        Number(v.V_dir[0].toFixed(3)),
        Number(v.V_dir[1].toFixed(3)),
        Number(v.V_dir[2].toFixed(3)),
      ],
      target: [
        Number(v.ctr[0].toFixed(3)),
        Number(v.ctr[1].toFixed(3)),
        Number(v.ctr[2].toFixed(3)),
      ],
      span: Number(v.span.toFixed(3)),
      macroZoom: Number((span / Math.max(1e-4, v.span)).toFixed(1)),
      resolution: v.size,
      clayDataUrl: preview(v.clayRgb, v.size),
      paintedDataUrl: preview(v.paintedRgb, v.size),
      validPct: Number(((100 * cleanPx) / Math.max(1, silPx)).toFixed(1)),
      isBlindSpotCam: v.isBlindSpotCam,
      dL: labReport[idx]?.dL ?? 0,
      da: labReport[idx]?.da ?? 0,
      db: labReport[idx]?.db ?? 0,
    };
  });

  const uraCoveragePct = Number(((100 * hitCount) / Math.max(1, M)).toFixed(1));
  const report: ProPBRBakeReport = {
    elapsedMs: Number((performance.now() - t0).toFixed(0)),
    resolution: texRes,
    cameraResolution: effViewSize,
    uvPaddingPx: effectivePadPx,
    pipelineMode: isRefineMode ? 'refine-existing' : 'generate-multiview',
    cameraRig: flags.cameraRig,
    uraCoveragePct,
    unpaintedPct: Number(Math.max(0, 100 - uraCoveragePct).toFixed(1)),
    culledTexels: M - hitCount,
    totalValidTexels: M,
    geodesicFilledTexels: geoStats.filledCount,
    remainingIsolatedHoles: geoStats.remainingHoles,
    ghostCleanedTexels,
    creaseAlignedTexels,
    bilateralDenoisedTexels: bilateralStats.denoisedTexels,
    bilateralNoiseReductionPct: bilateralStats.noiseReductionPct,
    seamBridgedTexels: seamStats.bridged,
    seamRgbJumpBefore: seamStats.meanDiffBefore,
    seamRgbJumpAfter: seamStats.meanDiffAfter,
    bevelStripsFound: bevelStats.bevelStrips,
    bevelTrisCleaned: bevelStats.bevelTris,
    bevelCleanedPx: bevelStats.cleanedPx,
    delightStdBefore: delightStats.stdBefore,
    delightStdAfter: delightStats.stdAfter,
    meanUncertainty: Number((uqSum / Math.max(1, M)).toFixed(3)),
    nextCamera,
    blindZones,
    activeScannerLog: activeScanner.log,
    views: viewThumbs,
  };

  return {
    res: texRes,
    baseColorRgba,
    normalRgba,
    roughnessRgba,
    metallicRgba,
    aoRgba,
    uncertaintyRgba,
    uqBuffer: uqPadded,
    curvatureRgba,
    uvGeo,
    report,
  };
}
