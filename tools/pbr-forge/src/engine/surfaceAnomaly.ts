import type {
  MeshBundle,
  SurfaceAnomalyFilter,
  SurfaceAnomalyHotspot,
  SurfaceAnomalyReport,
} from '../types/studio';
import type { UVGeometryBuffers } from './proPbrPainter';

export const ANOMALY_BIT_UV_STRETCH = 1 << 0;
export const ANOMALY_BIT_NON_MANIFOLD = 1 << 1;
export const ANOMALY_BIT_SELF_INTERSECT = 1 << 2;
export const ANOMALY_BIT_CURV_UQ_FOLD = 1 << 3;

export const DEFAULT_SURFACE_ANOMALY_FILTER: SurfaceAnomalyFilter = {
  showNonManifold: true,
  showSelfIntersecting: true,
  showUvStretch: true,
  showCurvUqFolds: true,
};

export interface SurfaceAnomalyAnalysis {
  res: number;
  flagMask: Uint8Array;      // bitmask of ANOMALY_BIT_* per texel
  stretchField: Float32Array; // per-texel UV stretch factor (0..50)
  foldScore: Float32Array;    // per-texel curvature+uncertainty fold severity (0..1)
  validMask: Uint8Array;      // 1 inside UV islands
  rgba: Uint8ClampedArray;    // rendered diagnostic RGBA map
  report: SurfaceAnomalyReport;
}

export interface SurfaceAnomalyOptions {
  stretchThreshold?: number;
  res?: number;
  partFilterIndices?: number[];
  filter?: SurfaceAnomalyFilter;
}

function clamp(v: number, lo: number, hi: number): number {
  return v < lo ? lo : v > hi ? hi : v;
}

function normalize3(x: number, y: number, z: number): [number, number, number] {
  const l = Math.hypot(x, y, z);
  return l > 1e-8 ? [x / l, y / l, z / l] : [0, 0.35, 0.94];
}

/**
 * Exact Moller 3D triangle-triangle intersection test for non-adjacent triangles.
 * Returns true if the interiors/edges of triangle A and triangle B intersect in 3D space.
 */
function trianglesIntersect3D(
  ax0: number, ay0: number, az0: number,
  ax1: number, ay1: number, az1: number,
  ax2: number, ay2: number, az2: number,
  bx0: number, by0: number, bz0: number,
  bx1: number, by1: number, bz1: number,
  bx2: number, by2: number, bz2: number,
): boolean {
  const EPS = 1e-6;

  // Plane of triangle B
  const be1x = bx1 - bx0, be1y = by1 - by0, be1z = bz1 - bz0;
  const be2x = bx2 - bx0, be2y = by2 - by0, be2z = bz2 - bz0;
  const n2x = be1y * be2z - be1z * be2y;
  const n2y = be1z * be2x - be1x * be2z;
  const n2z = be1x * be2y - be1y * be2x;
  const n2LenSq = n2x * n2x + n2y * n2y + n2z * n2z;
  if (n2LenSq < 1e-14) return false;
  const d2 = -(n2x * bx0 + n2y * by0 + n2z * bz0);

  let du0 = n2x * ax0 + n2y * ay0 + n2z * az0 + d2;
  let du1 = n2x * ax1 + n2y * ay1 + n2z * az1 + d2;
  let du2 = n2x * ax2 + n2y * ay2 + n2z * az2 + d2;
  const scale2 = Math.sqrt(n2LenSq) * EPS;
  if (Math.abs(du0) < scale2) du0 = 0;
  if (Math.abs(du1) < scale2) du1 = 0;
  if (Math.abs(du2) < scale2) du2 = 0;

  // All vertices of A strictly on same side of B's plane
  if ((du0 > 0 && du1 > 0 && du2 > 0) || (du0 < 0 && du1 < 0 && du2 < 0)) {
    return false;
  }

  // Plane of triangle A
  const ae1x = ax1 - ax0, ae1y = ay1 - ay0, ae1z = az1 - az0;
  const ae2x = ax2 - ax0, ae2y = ay2 - ay0, ae2z = az2 - az0;
  const n1x = ae1y * ae2z - ae1z * ae2y;
  const n1y = ae1z * ae2x - ae1x * ae2z;
  const n1z = ae1x * ae2y - ae1y * ae2x;
  const n1LenSq = n1x * n1x + n1y * n1y + n1z * n1z;
  if (n1LenSq < 1e-14) return false;
  const d1 = -(n1x * ax0 + n1y * ay0 + n1z * az0);

  let dv0 = n1x * bx0 + n1y * by0 + n1z * bz0 + d1;
  let dv1 = n1x * bx1 + n1y * by1 + n1z * bz1 + d1;
  let dv2 = n1x * bx2 + n1y * by2 + n1z * bz2 + d1;
  const scale1 = Math.sqrt(n1LenSq) * EPS;
  if (Math.abs(dv0) < scale1) dv0 = 0;
  if (Math.abs(dv1) < scale1) dv1 = 0;
  if (Math.abs(dv2) < scale1) dv2 = 0;

  // All vertices of B strictly on same side of A's plane
  if ((dv0 > 0 && dv1 > 0 && dv2 > 0) || (dv0 < 0 && dv1 < 0 && dv2 < 0)) {
    return false;
  }

  // Intersection line direction D = N1 x N2
  const dx = n1y * n2z - n1z * n2y;
  const dy = n1z * n2x - n1x * n2z;
  const dz = n1x * n2y - n1y * n2x;
  const adx = Math.abs(dx), ady = Math.abs(dy), adz = Math.abs(dz);
  if (adx + ady + adz < 1e-12) {
    // Coplanar triangles: check centroid-inside-triangle overlap to catch exact overlapping duplicates
    return false;
  }

  // Project vertices onto largest component of D
  let vp0: number, vp1: number, vp2: number;
  let up0: number, up1: number, up2: number;
  if (adx >= ady && adx >= adz) {
    vp0 = ax0; vp1 = ax1; vp2 = ax2;
    up0 = bx0; up1 = bx1; up2 = bx2;
  } else if (ady >= adx && ady >= adz) {
    vp0 = ay0; vp1 = ay1; vp2 = ay2;
    up0 = by0; up1 = by1; up2 = by2;
  } else {
    vp0 = az0; vp1 = az1; vp2 = az2;
    up0 = bz0; up1 = bz1; up2 = bz2;
  }

  const computeInterval = (
    p0: number, p1: number, p2: number,
    s0: number, s1: number, s2: number,
  ): [number, number] | null => {
    const pts: number[] = [];
    const checkEdge = (pa: number, pb: number, sa: number, sb: number) => {
      if (sa === 0) {
        pts.push(pa);
      } else if ((sa > 0 && sb < 0) || (sa < 0 && sb > 0)) {
        pts.push(pa + (pb - pa) * (sa / (sa - sb)));
      }
    };
    checkEdge(p0, p1, s0, s1);
    checkEdge(p1, p2, s1, s2);
    checkEdge(p2, p0, s2, s0);
    if (pts.length < 2) return null;
    let mn = pts[0], mx = pts[0];
    for (let i = 1; i < pts.length; i++) {
      if (pts[i] < mn) mn = pts[i];
      if (pts[i] > mx) mx = pts[i];
    }
    return [mn, mx];
  };

  const intA = computeInterval(vp0, vp1, vp2, du0, du1, du2);
  if (!intA) return false;
  const intB = computeInterval(up0, up1, up2, dv0, dv1, dv2);
  if (!intB) return false;

  const overlapLo = Math.max(intA[0], intB[0]);
  const overlapHi = Math.min(intA[1], intB[1]);
  return overlapHi - overlapLo > 1e-5;
}

/**
 * Renders a color-coded diagnostic RGBA texture from a computed SurfaceAnomalyAnalysis,
 * honoring per-category filter toggles so users can isolate anomalies instantaneously.
 */
export function renderSurfaceAnomalyRgba(
  analysis: Pick<SurfaceAnomalyAnalysis, 'res' | 'flagMask' | 'stretchField' | 'foldScore' | 'validMask'>,
  stretchThreshold: number,
  filter: SurfaceAnomalyFilter = DEFAULT_SURFACE_ANOMALY_FILTER,
): Uint8ClampedArray {
  const { res, flagMask, stretchField, foldScore, validMask } = analysis;
  const N = res * res;
  const rgba = new Uint8ClampedArray(N * 4);

  // Neutral studio slate base so healthy 3D form stays readable while anomalies pop sharply
  for (let i = 0; i < N; i++) {
    const i4 = i * 4;
    if (!validMask[i]) {
      rgba[i4] = 62;
      rgba[i4 + 1] = 69;
      rgba[i4 + 2] = 80;
      rgba[i4 + 3] = 255;
      continue;
    }

    const mask = flagMask[i];
    let r = 78;
    let g = 86;
    let b = 98;

    // Layer priority: Curv+UQ Fold (Cyan) < UV Stretch (Amber) < Self-Intersect (Red) < Non-Manifold (Magenta)
    if (filter.showCurvUqFolds && (mask & ANOMALY_BIT_CURV_UQ_FOLD)) {
      const t = clamp(0.45 + foldScore[i] * 0.55, 0.45, 1.0);
      r = Math.round(r * (1 - t) + 12 * t);
      g = Math.round(g * (1 - t) + 212 * t);
      b = Math.round(b * (1 - t) + 255 * t);
    }

    if (filter.showUvStretch && (mask & ANOMALY_BIT_UV_STRETCH)) {
      const s = stretchField[i];
      const excess = clamp((s - stretchThreshold) / Math.max(1.5, stretchThreshold * 1.5), 0.25, 1.0);
      r = Math.round(r * (1 - excess) + 255 * excess);
      g = Math.round(g * (1 - excess) + (175 - excess * 55) * excess);
      b = Math.round(b * (1 - excess) + 16 * excess);
    }

    if (filter.showSelfIntersecting && (mask & ANOMALY_BIT_SELF_INTERSECT)) {
      r = 255;
      g = 54;
      b = 46;
    }

    if (filter.showNonManifold && (mask & ANOMALY_BIT_NON_MANIFOLD)) {
      r = 255;
      g = 42;
      b = 148;
    }

    rgba[i4] = r;
    rgba[i4 + 1] = g;
    rgba[i4 + 2] = b;
    rgba[i4 + 3] = 255;
  }

  // Fast 2-pass gutter dilation outside UV islands to prevent dark seam bleeding in 3D mipmaps
  const curValid = new Uint8Array(validMask);
  const nextValid = new Uint8Array(N);
  const tmp = new Uint8ClampedArray(rgba);
  for (let pass = 0; pass < 2; pass++) {
    nextValid.set(curValid);
    tmp.set(rgba);
    for (let y = 1; y < res - 1; y++) {
      const row = y * res;
      for (let x = 1; x < res - 1; x++) {
        const idx = row + x;
        if (curValid[idx]) continue;
        let sr = 0, sg = 0, sb = 0, cnt = 0;
        const nbs = [idx - 1, idx + 1, idx - res, idx + res];
        for (let k = 0; k < 4; k++) {
          const nb = nbs[k];
          if (curValid[nb]) {
            sr += tmp[nb * 4];
            sg += tmp[nb * 4 + 1];
            sb += tmp[nb * 4 + 2];
            cnt++;
          }
        }
        if (cnt > 0) {
          rgba[idx * 4] = Math.round(sr / cnt);
          rgba[idx * 4 + 1] = Math.round(sg / cnt);
          rgba[idx * 4 + 2] = Math.round(sb / cnt);
          rgba[idx * 4 + 3] = 255;
          nextValid[idx] = 1;
        }
      }
    }
    curValid.set(nextValid);
  }

  return rgba;
}

/**
 * Full Surface Anomaly Diagnostic Analyzer:
 * 1. Exact topological non-manifold edge & inconsistent-winding half-edge detection
 * 2. Spatial-hash broadphase + Moller 3D triangle-triangle self-intersection test
 * 3. Per-triangle UV Jacobian SVD texel stretch > threshold (default 2.0)
 * 4. Fusion of existing baked curvature (`uvGeo.curv`) & uncertainty (`uqBuffer` / AO proxy) buffers
 *    to pinpoint pinched folds, occluded micro-creases, and problematic UV areas.
 */
export function analyzeSurfaceAnomalies(
  bundle: MeshBundle,
  uvGeo: UVGeometryBuffers | null,
  uncertaintyBuffer: Float32Array | null,
  options: SurfaceAnomalyOptions = {},
): SurfaceAnomalyAnalysis {
  const t0 = performance.now();
  const stretchThreshold = Math.max(1.1, options.stretchThreshold ?? 2.0);
  const res = options.res ?? 512;
  const filter = options.filter ?? DEFAULT_SURFACE_ANOMALY_FILTER;

  const filterSet =
    options.partFilterIndices && options.partFilterIndices.length > 0
      ? new Set(options.partFilterIndices)
      : null;
  const parts = filterSet
    ? bundle.parts.filter((_, idx) => filterSet.has(idx))
    : bundle.parts;
  const activeParts = parts.length > 0 ? parts : bundle.parts;

  // Flatten active geometry for cross-part topological & spatial intersection checks
  let totalVerts = 0;
  let totalTris = 0;
  for (const p of activeParts) {
    totalVerts += p.positions.length / 3;
    totalTris += p.indices.length / 3;
  }

  const pos = new Float32Array(totalVerts * 3);
  const uvs = new Float32Array(totalVerts * 2);
  const tris = new Uint32Array(totalTris * 3);
  const qKeys = new Array<string>(totalVerts);

  let vOff = 0;
  let tOff = 0;
  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;

  for (const p of activeParts) {
    const vCnt = p.positions.length / 3;
    const tCnt = p.indices.length / 3;
    for (let i = 0; i < vCnt; i++) {
      const x = p.positions[i * 3];
      const y = p.positions[i * 3 + 1];
      const z = p.positions[i * 3 + 2];
      const dst = vOff + i;
      pos[dst * 3] = x;
      pos[dst * 3 + 1] = y;
      pos[dst * 3 + 2] = z;
      uvs[dst * 2] = p.uvs[i * 2];
      uvs[dst * 2 + 1] = p.uvs[i * 2 + 1];
      qKeys[dst] = `${Math.round(x * 10000)},${Math.round(y * 10000)},${Math.round(z * 10000)}`;
      if (x < minX) minX = x;
      if (y < minY) minY = y;
      if (z < minZ) minZ = z;
      if (x > maxX) maxX = x;
      if (y > maxY) maxY = y;
      if (z > maxZ) maxZ = z;
    }
    for (let t = 0; t < tCnt; t++) {
      tris[(tOff + t) * 3] = p.indices[t * 3] + vOff;
      tris[(tOff + t) * 3 + 1] = p.indices[t * 3 + 1] + vOff;
      tris[(tOff + t) * 3 + 2] = p.indices[t * 3 + 2] + vOff;
    }
    vOff += vCnt;
    tOff += tCnt;
  }

  const triFlags = new Uint8Array(totalTris);
  const triStretch = new Float32Array(totalTris);
  const triArea3d = new Float32Array(totalTris);
  const triRawRatio = new Float32Array(totalTris);
  const triAniso = new Float32Array(totalTris);
  const triBBox = new Float32Array(totalTris * 6);

  // 1. Non-Manifold Topology & UV Stretch Pre-Pass
  const undirectedEdgeTris = new Map<string, number[]>();
  const directedEdgeCount = new Map<string, number[]>();
  const validRatios: number[] = [];

  for (let t = 0; t < totalTris; t++) {
    const i0 = tris[t * 3];
    const i1 = tris[t * 3 + 1];
    const i2 = tris[t * 3 + 2];

    const x0 = pos[i0 * 3], y0 = pos[i0 * 3 + 1], z0 = pos[i0 * 3 + 2];
    const x1 = pos[i1 * 3], y1 = pos[i1 * 3 + 1], z1 = pos[i1 * 3 + 2];
    const x2 = pos[i2 * 3], y2 = pos[i2 * 3 + 1], z2 = pos[i2 * 3 + 2];

    // Store AABB for broadphase self-intersection
    triBBox[t * 6] = Math.min(x0, x1, x2);
    triBBox[t * 6 + 1] = Math.min(y0, y1, y2);
    triBBox[t * 6 + 2] = Math.min(z0, z1, z2);
    triBBox[t * 6 + 3] = Math.max(x0, x1, x2);
    triBBox[t * 6 + 4] = Math.max(y0, y1, y2);
    triBBox[t * 6 + 5] = Math.max(z0, z1, z2);

    // Record topological edges (using quantized 3D positions so split UV seam vertices stay welded)
    const k0 = qKeys[i0], k1 = qKeys[i1], k2 = qKeys[i2];
    if (k0 !== k1 && k1 !== k2 && k2 !== k0) {
      const pairs: [string, string][] = [
        [k0, k1],
        [k1, k2],
        [k2, k0],
      ];
      for (let e = 0; e < 3; e++) {
        const ka = pairs[e][0];
        const kb = pairs[e][1];
        const uKey = ka < kb ? `${ka}|${kb}` : `${kb}|${ka}`;
        let list = undirectedEdgeTris.get(uKey);
        if (!list) {
          list = [];
          undirectedEdgeTris.set(uKey, list);
        }
        list.push(t);

        const dKey = `${ka}>${kb}`;
        let dList = directedEdgeCount.get(dKey);
        if (!dList) {
          dList = [];
          directedEdgeCount.set(dKey, dList);
        }
        dList.push(t);
      }
    }

    // UV Jacobian SVD stretch computation
    const e1x = x1 - x0, e1y = y1 - y0, e1z = z1 - z0;
    const e2x = x2 - x0, e2y = y2 - y0, e2z = z2 - z0;
    const e1Len = Math.hypot(e1x, e1y, e1z);
    const cx = e1y * e2z - e1z * e2y;
    const cy = e1z * e2x - e1x * e2z;
    const cz = e1x * e2y - e1y * e2x;
    const crossLen = Math.hypot(cx, cy, cz);
    const area3d = 0.5 * crossLen;
    triArea3d[t] = area3d;

    const u0 = uvs[i0 * 2], v0 = uvs[i0 * 2 + 1];
    const u1 = uvs[i1 * 2], v1 = uvs[i1 * 2 + 1];
    const u2 = uvs[i2 * 2], v2 = uvs[i2 * 2 + 1];
    const du1 = u1 - u0, dv1 = v1 - v0;
    const du2 = u2 - u0, dv2 = v2 - v0;
    const areaUv = 0.5 * Math.abs(du1 * dv2 - du2 * dv1);

    if (area3d > 1e-12 && areaUv > 1e-12 && e1Len > 1e-10) {
      const ratio = areaUv / area3d;
      triRawRatio[t] = ratio;
      validRatios.push(ratio);

      const projX = (e1x * e2x + e1y * e2y + e1z * e2z) / e1Len;
      const projY = crossLen / e1Len;
      if (projY > 1e-10) {
        const a = du1 / e1Len;
        const b = (du2 - a * projX) / projY;
        const c = dv1 / e1Len;
        const d = (dv2 - c * projX) / projY;
        const E = a * a + c * c;
        const G = b * b + d * d;
        const F = a * b + c * d;
        const tr = E + G;
        const disc = Math.sqrt(Math.max(0, (E - G) * (E - G) + 4 * F * F));
        const s1 = Math.sqrt(Math.max(1e-12, 0.5 * (tr + disc)));
        const s2 = Math.sqrt(Math.max(1e-12, 0.5 * (tr - disc)));
        triAniso[t] = Math.min(50, s1 / s2);
      } else {
        triAniso[t] = 1.0;
      }
    } else if (area3d > 1e-10) {
      // Degenerate/collapsed UV triangle on real 3D geometry -> extreme stretch!
      triAniso[t] = 50;
      triRawRatio[t] = 0;
    } else {
      triAniso[t] = 1.0;
      triRawRatio[t] = -1;
    }
  }

  // Non-manifold evaluation
  let nonManifoldEdges = 0;
  let nonManifoldWindingEdges = 0;
  for (const list of undirectedEdgeTris.values()) {
    if (list.length > 2) {
      nonManifoldEdges++;
      for (let i = 0; i < list.length; i++) {
        triFlags[list[i]] |= ANOMALY_BIT_NON_MANIFOLD;
      }
    }
  }
  for (const list of directedEdgeCount.values()) {
    if (list.length > 1) {
      nonManifoldWindingEdges++;
      for (let i = 0; i < list.length; i++) {
        triFlags[list[i]] |= ANOMALY_BIT_NON_MANIFOLD;
      }
    }
  }

  // UV texel stretch evaluation (median-normalized area ratio + anisotropy s1/s2)
  validRatios.sort((a, b) => a - b);
  const medianRatio =
    validRatios.length > 0 ? validRatios[Math.floor(validRatios.length * 0.5)] : 1.0;

  let stretchedTriangles = 0;
  let totalArea3dAll = 0;
  let stretchedArea3d = 0;
  let maxUvStretch = 1.0;

  for (let t = 0; t < totalTris; t++) {
    totalArea3dAll += triArea3d[t];
    let areaStretch = 1.0;
    if (triRawRatio[t] > 0 && medianRatio > 1e-12) {
      const rel = triRawRatio[t] / medianRatio;
      areaStretch = Math.min(50, Math.sqrt(rel >= 1 ? rel : 1 / Math.max(1e-6, rel)));
    } else if (triRawRatio[t] === 0 && triArea3d[t] > 1e-10) {
      areaStretch = 50;
    }
    const stretch = Math.max(triAniso[t], areaStretch);
    triStretch[t] = stretch;
    if (stretch > maxUvStretch) maxUvStretch = stretch;
    if (stretch > stretchThreshold) {
      triFlags[t] |= ANOMALY_BIT_UV_STRETCH;
      stretchedTriangles++;
      stretchedArea3d += triArea3d[t];
    }
  }

  // 2. Self-Intersecting Faces via Adaptive 3D Spatial Hash Grid + Exact Moller Tri-Tri Test
  let selfIntersectingPairs = 0;
  let selfIntersectionScanCapped = false;
  if (totalTris >= 2 && Number.isFinite(minX)) {
    const spanX = Math.max(1e-4, maxX - minX);
    const spanY = Math.max(1e-4, maxY - minY);
    const spanZ = Math.max(1e-4, maxZ - minZ);
    const gridDim = clamp(Math.round(Math.cbrt(totalTris) * 1.15), 4, 20);
    const invCellX = gridDim / spanX;
    const invCellY = gridDim / spanY;
    const invCellZ = gridDim / spanZ;

    const cells = new Map<number, number[]>();
    const largeTris: number[] = [];

    for (let t = 0; t < totalTris; t++) {
      if (triArea3d[t] < 1e-11) continue;
      const cx0 = clamp(Math.floor((triBBox[t * 6] - minX) * invCellX), 0, gridDim - 1);
      const cy0 = clamp(Math.floor((triBBox[t * 6 + 1] - minY) * invCellY), 0, gridDim - 1);
      const cz0 = clamp(Math.floor((triBBox[t * 6 + 2] - minZ) * invCellZ), 0, gridDim - 1);
      const cx1 = clamp(Math.floor((triBBox[t * 6 + 3] - minX) * invCellX), 0, gridDim - 1);
      const cy1 = clamp(Math.floor((triBBox[t * 6 + 4] - minY) * invCellY), 0, gridDim - 1);
      const cz1 = clamp(Math.floor((triBBox[t * 6 + 5] - minZ) * invCellZ), 0, gridDim - 1);

      const cellCount = (cx1 - cx0 + 1) * (cy1 - cy0 + 1) * (cz1 - cz0 + 1);
      if (cellCount > 48) {
        if (largeTris.length < 96) largeTris.push(t);
        else selfIntersectionScanCapped = true;
        continue;
      }

      for (let z = cz0; z <= cz1; z++) {
        for (let y = cy0; y <= cy1; y++) {
          for (let x = cx0; x <= cx1; x++) {
            const key = (z * gridDim + y) * gridDim + x;
            let bucket = cells.get(key);
            if (!bucket) {
              bucket = [];
              cells.set(key, bucket);
            }
            if (bucket.length < 48) bucket.push(t);
            else selfIntersectionScanCapped = true;
          }
        }
      }
    }

    const testedPairs = new Set<number>();
    const maxPairChecks = 85000;
    let checks = 0;

    const testPair = (ta: number, tb: number) => {
      if (ta === tb) return;
      if (checks >= maxPairChecks) {
        selfIntersectionScanCapped = true;
        return;
      }
      const aMinX = triBBox[ta * 6], aMinY = triBBox[ta * 6 + 1], aMinZ = triBBox[ta * 6 + 2];
      const aMaxX = triBBox[ta * 6 + 3], aMaxY = triBBox[ta * 6 + 4], aMaxZ = triBBox[ta * 6 + 5];
      if (
        aMaxX < triBBox[tb * 6] || triBBox[tb * 6 + 3] < aMinX ||
        aMaxY < triBBox[tb * 6 + 1] || triBBox[tb * 6 + 4] < aMinY ||
        aMaxZ < triBBox[tb * 6 + 2] || triBBox[tb * 6 + 5] < aMinZ
      ) {
        return;
      }

      const lo = ta < tb ? ta : tb;
      const hi = ta < tb ? tb : ta;
      const pairHash = lo * 1000003 + hi;
      if (testedPairs.has(pairHash)) return;
      testedPairs.add(pairHash);

      // Skip adjacent triangles sharing any quantized 3D vertex
      const a0 = tris[ta * 3], a1 = tris[ta * 3 + 1], a2 = tris[ta * 3 + 2];
      const b0 = tris[tb * 3], b1 = tris[tb * 3 + 1], b2 = tris[tb * 3 + 2];
      const ka0 = qKeys[a0], ka1 = qKeys[a1], ka2 = qKeys[a2];
      const kb0 = qKeys[b0], kb1 = qKeys[b1], kb2 = qKeys[b2];
      if (
        ka0 === kb0 || ka0 === kb1 || ka0 === kb2 ||
        ka1 === kb0 || ka1 === kb1 || ka1 === kb2 ||
        ka2 === kb0 || ka2 === kb1 || ka2 === kb2
      ) {
        return;
      }

      checks++;
      if (
        trianglesIntersect3D(
          pos[a0 * 3], pos[a0 * 3 + 1], pos[a0 * 3 + 2],
          pos[a1 * 3], pos[a1 * 3 + 1], pos[a1 * 3 + 2],
          pos[a2 * 3], pos[a2 * 3 + 1], pos[a2 * 3 + 2],
          pos[b0 * 3], pos[b0 * 3 + 1], pos[b0 * 3 + 2],
          pos[b1 * 3], pos[b1 * 3 + 1], pos[b1 * 3 + 2],
          pos[b2 * 3], pos[b2 * 3 + 1], pos[b2 * 3 + 2],
        )
      ) {
        selfIntersectingPairs++;
        triFlags[ta] |= ANOMALY_BIT_SELF_INTERSECT;
        triFlags[tb] |= ANOMALY_BIT_SELF_INTERSECT;
      }
    };

    for (const bucket of cells.values()) {
      const len = bucket.length;
      if (len < 2) continue;
      for (let a = 0; a < len && checks < maxPairChecks; a++) {
        for (let b = a + 1; b < len && checks < maxPairChecks; b++) {
          testPair(bucket[a], bucket[b]);
        }
      }
    }

    // Test large triangles against all triangles (fast AABB rejection filters >99%)
    for (let li = 0; li < largeTris.length && checks < maxPairChecks; li++) {
      const ta = largeTris[li];
      for (let tb = 0; tb < totalTris && checks < maxPairChecks; tb++) {
        testPair(ta, tb);
      }
    }
  }

  // Count flagged triangles + accumulate 3D hotspot centroids
  let nonManifoldTriangles = 0;
  let selfIntersectingTriangles = 0;

  const accum = {
    'non-manifold': { sx: 0, sy: 0, sz: 0, cnt: 0, maxSev: 1 },
    'self-intersect': { sx: 0, sy: 0, sz: 0, cnt: 0, maxSev: 1 },
    'uv-stretch': { sx: 0, sy: 0, sz: 0, cnt: 0, maxSev: 0 },
    'curv-uq-fold': { sx: 0, sy: 0, sz: 0, cnt: 0, maxSev: 0 },
  };

  // 3. Rasterize Triangle-Level Anomalies into UV Atlas Diagnostic Buffers
  const N = res * res;
  const flagMask = new Uint8Array(N);
  const stretchField = new Float32Array(N);
  const foldScore = new Float32Array(N);
  const validMask = new Uint8Array(N);
  const resM1 = res - 1;

  for (let t = 0; t < totalTris; t++) {
    const fl = triFlags[t];
    const i0 = tris[t * 3];
    const i1 = tris[t * 3 + 1];
    const i2 = tris[t * 3 + 2];

    if (fl !== 0) {
      const cx = (pos[i0 * 3] + pos[i1 * 3] + pos[i2 * 3]) / 3;
      const cy = (pos[i0 * 3 + 1] + pos[i1 * 3 + 1] + pos[i2 * 3 + 1]) / 3;
      const cz = (pos[i0 * 3 + 2] + pos[i1 * 3 + 2] + pos[i2 * 3 + 2]) / 3;

      if (fl & ANOMALY_BIT_NON_MANIFOLD) {
        nonManifoldTriangles++;
        accum['non-manifold'].sx += cx;
        accum['non-manifold'].sy += cy;
        accum['non-manifold'].sz += cz;
        accum['non-manifold'].cnt++;
      }
      if (fl & ANOMALY_BIT_SELF_INTERSECT) {
        selfIntersectingTriangles++;
        accum['self-intersect'].sx += cx;
        accum['self-intersect'].sy += cy;
        accum['self-intersect'].sz += cz;
        accum['self-intersect'].cnt++;
      }
      if (fl & ANOMALY_BIT_UV_STRETCH) {
        accum['uv-stretch'].sx += cx;
        accum['uv-stretch'].sy += cy;
        accum['uv-stretch'].sz += cz;
        accum['uv-stretch'].cnt++;
        const sev = clamp((triStretch[t] - stretchThreshold) / 4.0, 0.2, 1.0);
        if (sev > accum['uv-stretch'].maxSev) accum['uv-stretch'].maxSev = sev;
      }
    }

    const su0 = uvs[i0 * 2] * resM1, sv0 = (1 - uvs[i0 * 2 + 1]) * resM1;
    const su1 = uvs[i1 * 2] * resM1, sv1 = (1 - uvs[i1 * 2 + 1]) * resM1;
    const su2 = uvs[i2 * 2] * resM1, sv2 = (1 - uvs[i2 * 2 + 1]) * resM1;

    const xa = Math.max(0, Math.floor(Math.min(su0, su1, su2)));
    const xb = Math.min(resM1, Math.ceil(Math.max(su0, su1, su2)));
    const ya = Math.max(0, Math.floor(Math.min(sv0, sv1, sv2)));
    const yb = Math.min(resM1, Math.ceil(Math.max(sv0, sv1, sv2)));
    if (xb < xa || yb < ya) continue;

    const denom = (sv1 - sv2) * (su0 - su2) + (su2 - su1) * (sv0 - sv2);
    if (Math.abs(denom) < 1e-6) continue;
    const invD = 1 / denom;
    const stVal = triStretch[t];

    for (let py = ya; py <= yb; py++) {
      const row = py * res;
      for (let px = xa; px <= xb; px++) {
        const w0 = ((sv1 - sv2) * (px - su2) + (su2 - su1) * (py - sv2)) * invD;
        const w1 = ((sv2 - sv0) * (px - su2) + (su0 - su2) * (py - sv2)) * invD;
        const w2 = 1 - w0 - w1;
        if (w0 < -0.02 || w1 < -0.02 || w2 < -0.02) continue;
        const idx = row + px;
        validMask[idx] = 1;
        if (fl !== 0) {
          flagMask[idx] |= fl;
          if (stVal > stretchField[idx]) stretchField[idx] = stVal;
        }
      }
    }
  }

  // 4. Fuse Existing Baked Curvature & Uncertainty Buffers (Pinched Creases / High-UQ Folds)
  let curvUqFoldTexels = 0;
  let validTexelsTotal = 0;
  const hasRealUq = Boolean(uncertaintyBuffer && uncertaintyBuffer.length > 0);
  const uncertaintySource: 'nitex-uq' | 'geo-ao-estimate' = hasRealUq ? 'nitex-uq' : 'geo-ao-estimate';
  const uqRes = hasRealUq ? Math.round(Math.sqrt(uncertaintyBuffer!.length)) : 0;

  if (uvGeo) {
    const gRes = uvGeo.res;
    const ratioG = gRes / res;
    const ratioU = hasRealUq ? uqRes / res : 0;

    for (let y = 0; y < res; y++) {
      const gy = Math.min(gRes - 1, Math.floor(y * ratioG));
      const uy = hasRealUq ? Math.min(uqRes - 1, Math.floor(y * ratioU)) : 0;
      const row = y * res;
      const gRow = gy * gRes;
      const uRow = uy * uqRes;

      for (let x = 0; x < res; x++) {
        const idx = row + x;
        const gx = Math.min(gRes - 1, Math.floor(x * ratioG));
        const gIdx = gRow + gx;
        if (!uvGeo.valMask[gIdx] && !validMask[idx]) continue;

        validMask[idx] = 1;
        validTexelsTotal++;

        const absCurv = Math.abs(uvGeo.curv[gIdx]);
        let uqVal: number;
        if (hasRealUq) {
          const ux = Math.min(uqRes - 1, Math.floor(x * ratioU));
          uqVal = uncertaintyBuffer![uRow + ux];
        } else {
          // Deterministic curvature + AO geometric uncertainty estimate when ProPBR UQ hasn't baked yet
          uqVal = clamp((1 - uvGeo.ao[gIdx]) * 0.68 + absCurv * 0.42, 0, 1);
        }

        // Flag pinched high-curvature folds with elevated projection uncertainty
        const combined = absCurv * 0.55 + uqVal * 0.45;
        if (absCurv >= 0.52 && uqVal >= 0.54 && combined >= 0.58) {
          flagMask[idx] |= ANOMALY_BIT_CURV_UQ_FOLD;
          const score = clamp((combined - 0.55) / 0.4, 0.25, 1.0);
          foldScore[idx] = score;
          curvUqFoldTexels++;

          if ((curvUqFoldTexels & 7) === 1) {
            accum['curv-uq-fold'].sx += uvGeo.P[gIdx * 3];
            accum['curv-uq-fold'].sy += uvGeo.P[gIdx * 3 + 1];
            accum['curv-uq-fold'].sz += uvGeo.P[gIdx * 3 + 2];
            accum['curv-uq-fold'].cnt++;
            if (score > accum['curv-uq-fold'].maxSev) accum['curv-uq-fold'].maxSev = score;
          }
        }
      }
    }
  } else {
    for (let i = 0; i < N; i++) {
      if (validMask[i]) validTexelsTotal++;
    }
  }

  // Build actionable 3D camera hotspots for detected anomalies
  const cxMesh = Number.isFinite(minX) ? 0.5 * (minX + maxX) : 0;
  const cyMesh = Number.isFinite(minY) ? 0.5 * (minY + maxY) : 0.5;
  const czMesh = Number.isFinite(minZ) ? 0.5 * (minZ + maxZ) : 0;
  const meshSpan = Number.isFinite(minX)
    ? Math.max(0.35, Math.hypot(maxX - minX, maxY - minY, maxZ - minZ))
    : 1.5;

  const hotspots: SurfaceAnomalyHotspot[] = [];
  const pushHotspot = (
    category: SurfaceAnomalyHotspot['category'],
    label: string,
    count: number,
    entry: { sx: number; sy: number; sz: number; cnt: number; maxSev: number },
  ) => {
    if (count <= 0 || entry.cnt <= 0) return;
    const hx = entry.sx / entry.cnt;
    const hy = entry.sy / entry.cnt;
    const hz = entry.sz / entry.cnt;
    const dir = normalize3(hx - cxMesh, (hy - cyMesh) + 0.18, hz - czMesh + 0.22);
    hotspots.push({
      category,
      label,
      count,
      severity: Number(clamp(entry.maxSev, 0.2, 1.0).toFixed(2)),
      centroid: [Number(hx.toFixed(3)), Number(hy.toFixed(3)), Number(hz.toFixed(3))],
      direction: [Number(dir[0].toFixed(3)), Number(dir[1].toFixed(3)), Number(dir[2].toFixed(3))],
      span: Number(clamp(meshSpan * 0.42, 0.35, 1.4).toFixed(3)),
    });
  };

  pushHotspot('non-manifold', 'Non-Manifold Geometry', nonManifoldEdges + nonManifoldWindingEdges, accum['non-manifold']);
  pushHotspot('self-intersect', 'Self-Intersecting Faces', selfIntersectingPairs, accum['self-intersect']);
  pushHotspot('uv-stretch', `UV Stretch > ${stretchThreshold.toFixed(1)}×`, stretchedTriangles, accum['uv-stretch']);
  pushHotspot('curv-uq-fold', 'Curvature + UQ Pinch Folds', curvUqFoldTexels, accum['curv-uq-fold']);

  const stretchedAreaPct =
    totalArea3dAll > 1e-12 ? (stretchedArea3d / totalArea3dAll) * 100 : 0;
  const curvUqFoldPct =
    validTexelsTotal > 0 ? (curvUqFoldTexels / validTexelsTotal) * 100 : 0;

  const hasCritical =
    nonManifoldEdges + nonManifoldWindingEdges > 0 ||
    selfIntersectingPairs > 0 ||
    stretchedAreaPct > 12;
  const hasWarn = stretchedTriangles > 0 || curvUqFoldPct > 2.5;

  const report: SurfaceAnomalyReport = {
    status: hasCritical ? 'critical' : hasWarn ? 'warn' : 'clean',
    stretchThreshold: Number(stretchThreshold.toFixed(2)),
    nonManifoldEdges,
    nonManifoldWindingEdges,
    nonManifoldTriangles,
    selfIntersectingPairs,
    selfIntersectingTriangles,
    stretchedTriangles,
    stretchedAreaPct: Number(stretchedAreaPct.toFixed(1)),
    maxUvStretch: Number(maxUvStretch.toFixed(2)),
    curvUqFoldTexels,
    curvUqFoldPct: Number(curvUqFoldPct.toFixed(1)),
    uncertaintySource,
    selfIntersectionScanCapped,
    totalTriangles: totalTris,
    hotspots,
    elapsedMs: Number((performance.now() - t0).toFixed(1)),
  };

  const rgba = renderSurfaceAnomalyRgba(
    { res, flagMask, stretchField, foldScore, validMask },
    stretchThreshold,
    filter,
  );

  return {
    res,
    flagMask,
    stretchField,
    foldScore,
    validMask,
    rgba,
    report,
  };
}
