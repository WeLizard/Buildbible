import type { MeshBundle, MeshPartData, UVValidationReport } from '../types/studio';

/**
 * Deterministic FNV-1a 64-bit-like hex digest over vertex counts, positions (quantized to 1e-4),
 * and triangle indices so canonical mesh topology preservation can be strictly verified.
 */
export function computeTopologyHash(parts: Pick<MeshPartData, 'positions' | 'indices'>[]): string {
  let h1 = 0x811c9dc5;
  let h2 = 0x01000193;
  const mix = (n: number) => {
    h1 ^= n & 0xffff;
    h1 = Math.imul(h1, 0x01000193) >>> 0;
    h2 ^= (n >>> 16) & 0xffff;
    h2 = Math.imul(h2, 0x85ebca6b) >>> 0;
  };

  mix(parts.length);
  for (let p = 0; p < parts.length; p++) {
    const pos = parts[p].positions;
    const idx = parts[p].indices;
    mix(pos.length);
    mix(idx.length);
    for (let i = 0; i < pos.length; i++) {
      mix(Math.round(pos[i] * 10000) | 0);
    }
    for (let i = 0; i < idx.length; i++) {
      mix(idx[i]);
    }
  }
  return `${h1.toString(16).padStart(8, '0')}${h2.toString(16).padStart(8, '0')}`;
}

function percentile(sorted: number[], p: number): number {
  if (sorted.length === 0) return 1.0;
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.floor((p / 100) * (sorted.length - 1))));
  return sorted[idx];
}

/**
 * Validates UV layout quality using the engineering protocol from
 * UV_Automation_Free_Local_Research:
 * - Finite coordinates & coverage check
 * - Flipped UV orientation detection (signed UV determinant)
 * - Collapsed UV triangles
 * - Per-triangle Jacobian SVD singular values s1 >= s2 -> anisotropy s1/s2 & normalized area distortion
 * - Connected UV island count & 3D seam length
 * - Full-tile occupancy % via fast 256x256 rasterization
 * - Canonical topology preservation verification
 */
export function validateUVs(
  bundle: MeshBundle,
  expectedTopologyHash?: string,
  tileRes = 1024,
): UVValidationReport {
  const t0 = performance.now();
  const currentHash = computeTopologyHash(bundle.parts);
  const topologyPreserved = expectedTopologyHash ? currentHash === expectedTopologyHash : currentHash === bundle.topologyHash;
  const positionsPreserved = topologyPreserved;

  let totalTriangles = 0;
  let validUvTriangles = 0;
  let flippedTriangles = 0;
  let collapsedTriangles = 0;
  let nonFiniteCount = 0;
  let outOfBoundsCount = 0;

  const anisotropies: number[] = [];
  const rawAreaRatios: number[] = [];
  let totalArea3D = 0;
  let totalAreaUV = 0;
  let totalIslands = 0;
  let totalSeamLength3D = 0;

  // Raster occupancy grid (256x256 is fast and accurate to ~0.2% full-tile occupancy)
  const occRes = 256;
  const occGrid = new Uint8Array(occRes * occRes);
  const islandBoxes: { minU: number; minV: number; maxU: number; maxV: number }[] = [];

  for (const part of bundle.parts) {
    const pos = part.positions;
    const uv = part.uvs;
    const idx = part.indices;
    const vCount = pos.length / 3;
    const tCount = idx.length / 3;
    totalTriangles += tCount;

    // Check finite UVs
    for (let i = 0; i < vCount; i++) {
      const u = uv[i * 2];
      const v = uv[i * 2 + 1];
      if (!Number.isFinite(u) || !Number.isFinite(v)) {
        nonFiniteCount++;
      } else if (u < -0.005 || u > 1.005 || v < -0.005 || v > 1.005) {
        outOfBoundsCount++;
      }
    }

    // Union-Find for UV islands (connected by shared UV-quantized edge)
    const uf = new Int32Array(tCount);
    for (let i = 0; i < tCount; i++) uf[i] = i;
    const find = (x: number): number => {
      while (uf[x] !== x) {
        uf[x] = uf[uf[x]];
        x = uf[x];
      }
      return x;
    };
    const union = (a: number, b: number) => {
      const ra = find(a);
      const rb = find(b);
      if (ra !== rb) uf[ra] = rb;
    };

    const uvEdgeMap = new Map<string, number>();
    const posEdgeMap = new Map<string, { tri: number; u0: number; v0: number; u1: number; v1: number; len3d: number }[]>();

    const qPos = (vi: number) =>
      `${Math.round(pos[vi * 3] * 2000)},${Math.round(pos[vi * 3 + 1] * 2000)},${Math.round(pos[vi * 3 + 2] * 2000)}`;
    const qUv = (vi: number) =>
      `${Math.round(uv[vi * 2] * 4000)},${Math.round(uv[vi * 2 + 1] * 4000)}`;

    for (let t = 0; t < tCount; t++) {
      const i0 = idx[t * 3];
      const i1 = idx[t * 3 + 1];
      const i2 = idx[t * 3 + 2];

      const x0 = pos[i0 * 3], y0 = pos[i0 * 3 + 1], z0 = pos[i0 * 3 + 2];
      const x1 = pos[i1 * 3], y1 = pos[i1 * 3 + 1], z1 = pos[i1 * 3 + 2];
      const x2 = pos[i2 * 3], y2 = pos[i2 * 3 + 1], z2 = pos[i2 * 3 + 2];

      const e1x = x1 - x0, e1y = y1 - y0, e1z = z1 - z0;
      const e2x = x2 - x0, e2y = y2 - y0, e2z = z2 - z0;

      const e1Len = Math.hypot(e1x, e1y, e1z);
      const cx = e1y * e2z - e1z * e2y;
      const cy = e1z * e2x - e1x * e2z;
      const cz = e1x * e2y - e1y * e2x;
      const crossLen = Math.hypot(cx, cy, cz);
      const area3d = 0.5 * crossLen;

      const u0 = uv[i0 * 2], v0 = uv[i0 * 2 + 1];
      const u1 = uv[i1 * 2], v1 = uv[i1 * 2 + 1];
      const u2 = uv[i2 * 2], v2 = uv[i2 * 2 + 1];

      if (
        !Number.isFinite(u0) || !Number.isFinite(v0) ||
        !Number.isFinite(u1) || !Number.isFinite(v1) ||
        !Number.isFinite(u2) || !Number.isFinite(v2)
      ) {
        collapsedTriangles++;
        continue;
      }

      const du1 = u1 - u0, dv1 = v1 - v0;
      const du2 = u2 - u0, dv2 = v2 - v0;
      const detUv = du1 * dv2 - du2 * dv1;
      const areaUv = 0.5 * Math.abs(detUv);

      if (areaUv < 1e-10 || area3d < 1e-12) {
        collapsedTriangles++;
      } else {
        validUvTriangles++;
        totalArea3D += area3d;
        totalAreaUV += areaUv;

        if (detUv < 0) {
          flippedTriangles++;
        }

        // Build local orthonormal 2D basis in 3D triangle plane:
        // p0=(0,0), p1=(e1Len, 0), p2=(projX, projY)
        if (e1Len > 1e-10) {
          const projX = (e1x * e2x + e1y * e2y + e1z * e2z) / e1Len;
          const projY = crossLen / e1Len;
          if (projY > 1e-10) {
            // Jacobian J maps local 3D plane (x,y) -> UV (u,v)
            // J = [[a, b], [c, d]]
            const a = du1 / e1Len;
            const b = (du2 - a * projX) / projY;
            const c = dv1 / e1Len;
            const d = (dv2 - c * projX) / projY;

            // Singular values of 2x2 J from J^T J = [[E, F], [F, G]]
            const E = a * a + c * c;
            const G = b * b + d * d;
            const F = a * b + c * d;
            const tr = E + G;
            const disc = Math.sqrt(Math.max(0, (E - G) * (E - G) + 4 * F * F));
            const s1 = Math.sqrt(Math.max(1e-12, 0.5 * (tr + disc)));
            const s2 = Math.sqrt(Math.max(1e-12, 0.5 * (tr - disc)));
            anisotropies.push(Math.min(50, s1 / s2));
            rawAreaRatios.push(areaUv / area3d);
          }
        }

        // Rasterize triangle into occupancy grid
        const su0 = u0 * (occRes - 1), sv0 = v0 * (occRes - 1);
        const su1 = u1 * (occRes - 1), sv1 = v1 * (occRes - 1);
        const su2 = u2 * (occRes - 1), sv2 = v2 * (occRes - 1);
        const minX = Math.max(0, Math.floor(Math.min(su0, su1, su2)));
        const maxX = Math.min(occRes - 1, Math.ceil(Math.max(su0, su1, su2)));
        const minY = Math.max(0, Math.floor(Math.min(sv0, sv1, sv2)));
        const maxY = Math.min(occRes - 1, Math.ceil(Math.max(sv0, sv1, sv2)));
        const denom = (sv1 - sv2) * (su0 - su2) + (su2 - su1) * (sv0 - sv2);
        if (Math.abs(denom) > 1e-6) {
          for (let py = minY; py <= maxY; py++) {
            for (let px = minX; px <= maxX; px++) {
              const w0 = ((sv1 - sv2) * (px - su2) + (su2 - su1) * (py - sv2)) / denom;
              const w1 = ((sv2 - sv0) * (px - su2) + (su0 - su2) * (py - sv2)) / denom;
              const w2 = 1 - w0 - w1;
              if (w0 >= -0.02 && w1 >= -0.02 && w2 >= -0.02) {
                occGrid[py * occRes + px] = 1;
              }
            }
          }
        }
      }

      // Track UV connectivity & 3D seams
      const vertsTri = [i0, i1, i2];
      for (let e = 0; e < 3; e++) {
        const va = vertsTri[e];
        const vb = vertsTri[(e + 1) % 3];
        const ua = qUv(va);
        const ub = qUv(vb);
        const uvKey = ua < ub ? `${ua}|${ub}` : `${ub}|${ua}`;
        const prev = uvEdgeMap.get(uvKey);
        if (prev !== undefined) {
          union(t, prev);
        } else {
          uvEdgeMap.set(uvKey, t);
        }

        const pa = qPos(va);
        const pb = qPos(vb);
        const pKey = pa < pb ? `${pa}|${pb}` : `${pb}|${pa}`;
        const len3d = Math.hypot(
          pos[vb * 3] - pos[va * 3],
          pos[vb * 3 + 1] - pos[va * 3 + 1],
          pos[vb * 3 + 2] - pos[va * 3 + 2],
        );
        let list = posEdgeMap.get(pKey);
        if (!list) {
          list = [];
          posEdgeMap.set(pKey, list);
        }
        list.push({
          tri: t,
          u0: uv[va * 2],
          v0: uv[va * 2 + 1],
          u1: uv[vb * 2],
          v1: uv[vb * 2 + 1],
          len3d,
        });
      }
    }

    // Count islands and record per-island UV bounding boxes for true inter-island padding measurement
    const islandBBoxMap = new Map<number, { minU: number; minV: number; maxU: number; maxV: number }>();
    for (let t = 0; t < tCount; t++) {
      const root = find(t);
      let box = islandBBoxMap.get(root);
      if (!box) {
        box = { minU: Infinity, minV: Infinity, maxU: -Infinity, maxV: -Infinity };
        islandBBoxMap.set(root, box);
      }
      const i0 = idx[t * 3];
      const i1 = idx[t * 3 + 1];
      const i2 = idx[t * 3 + 2];
      const triVerts = [i0, i1, i2];
      for (const vi of triVerts) {
        const u = uv[vi * 2];
        const v = uv[vi * 2 + 1];
        if (!Number.isFinite(u) || !Number.isFinite(v)) continue;
        if (u < box.minU) box.minU = u;
        if (u > box.maxU) box.maxU = u;
        if (v < box.minV) box.minV = v;
        if (v > box.maxV) box.maxV = v;
      }
    }
    totalIslands += islandBBoxMap.size;
    for (const box of islandBBoxMap.values()) {
      if (Number.isFinite(box.minU)) islandBoxes.push(box);
    }

    // Sum 3D seam lengths where two triangles share a 3D edge but have disjoint UV edges
    for (const list of posEdgeMap.values()) {
      if (list.length === 2) {
        const a = list[0];
        const b = list[1];
        const dDirect = Math.hypot(a.u0 - b.u0, a.v0 - b.v0) + Math.hypot(a.u1 - b.u1, a.v1 - b.v1);
        const dFlip = Math.hypot(a.u0 - b.u1, a.v0 - b.v1) + Math.hypot(a.u1 - b.u0, a.v1 - b.v0);
        if (Math.min(dDirect, dFlip) > 1e-3) {
          totalSeamLength3D += a.len3d;
        }
      }
    }
  }

  // Normalized area distortion: max(r/rAvg, rAvg/r)
  const avgAreaRatio = totalArea3D > 1e-10 ? totalAreaUV / totalArea3D : 1.0;
  const areaDistortions = rawAreaRatios.map((r) => {
    const norm = r / Math.max(1e-10, avgAreaRatio);
    return Math.min(50, norm >= 1 ? norm : 1 / Math.max(1e-6, norm));
  });

  anisotropies.sort((a, b) => a - b);
  areaDistortions.sort((a, b) => a - b);

  let occupiedPx = 0;
  for (let i = 0; i < occGrid.length; i++) occupiedPx += occGrid[i];
  const occupancyFullTilePct = (occupiedPx / occGrid.length) * 100;

  const warnings: string[] = [];
  if (!topologyPreserved) warnings.push('Нарушен хеш канонической топологии сетки.');
  if (nonFiniteCount > 0) warnings.push(`Обнаружены некорректные UV (NaN/Inf): ${nonFiniteCount}.`);
  if (outOfBoundsCount > 0) warnings.push(`Вершины за пределами тайла [0..1]: ${outOfBoundsCount}.`);
  if (flippedTriangles > 0) {
    const flippedPct = (flippedTriangles / Math.max(1, totalTriangles)) * 100;
    warnings.push(
      flippedPct >= 10
        ? `Зеркальные/инвертированные UV (${flippedTriangles}, ${flippedPct.toFixed(1)}% — обычно норма для симметричных моделей).`
        : `Инвертированные UV-треугольники (flips): ${flippedTriangles}.`,
    );
  }
  if (collapsedTriangles > 0) warnings.push(`Вырожденные UV-треугольники: ${collapsedTriangles}.`);

  const anisoP95 = percentile(anisotropies, 95);
  const areaP95 = percentile(areaDistortions, 95);
  if (anisoP95 > 4.0) warnings.push(`Высокая анизотропия P95 (${anisoP95.toFixed(2)}).`);

  const uvCoverageComplete = nonFiniteCount === 0 && validUvTriangles === totalTriangles;
  const severeCollapse = collapsedTriangles > Math.max(5, totalTriangles * 0.15);
  const status: 'pass' | 'warn' | 'fail' =
    !topologyPreserved || nonFiniteCount > 0 || severeCollapse
      ? 'fail'
      : warnings.length > 0
        ? 'warn'
        : 'pass';

  // Measure true inter-island separation in pixels at target resolution (fast pairwise AABB gap)
  let minGapEstimatePx = Math.max(
    1,
    Math.round(
      (1 - Math.sqrt(Math.min(0.99, occupancyFullTilePct / 100))) *
        (tileRes / Math.max(6, Math.sqrt(Math.max(1, totalIslands)) * 4)),
    ),
  );
  if (islandBoxes.length >= 2 && islandBoxes.length <= 2500) {
    let minSepNorm = Infinity;
    let nonOverlappingPairs = 0;
    for (let i = 0; i < islandBoxes.length; i++) {
      const a = islandBoxes[i];
      for (let j = i + 1; j < islandBoxes.length; j++) {
        const b = islandBoxes[j];
        const dx = Math.max(0, a.minU - b.maxU, b.minU - a.maxU);
        const dy = Math.max(0, a.minV - b.maxV, b.minV - a.maxV);
        if (dx === 0 && dy === 0) continue; // nested/overlapping bboxes (e.g. L-shaped charts)
        nonOverlappingPairs++;
        const sep = Math.hypot(dx, dy);
        if (sep < minSepNorm) minSepNorm = sep;
      }
    }
    if (nonOverlappingPairs > 0 && Number.isFinite(minSepNorm)) {
      minGapEstimatePx = Math.max(0, Math.round(minSepNorm * tileRes));
    }
  }

  return {
    status,
    topologyPreserved,
    positionsPreserved,
    uvCoverageComplete,
    totalTriangles,
    validUvTriangles,
    flippedTriangles,
    collapsedTriangles,
    anisotropyMedian: Number(percentile(anisotropies, 50).toFixed(2)),
    anisotropyP95: Number(anisoP95.toFixed(2)),
    areaDistortionP95: Number(areaP95.toFixed(2)),
    islandCount: totalIslands,
    seamLength3D: Number(totalSeamLength3D.toFixed(3)),
    occupancyFullTilePct: Number(occupancyFullTilePct.toFixed(1)),
    minGapEstimatePx,
    warnings,
    elapsedMs: Number((performance.now() - t0).toFixed(1)),
  };
}
