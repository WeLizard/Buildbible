import type { MeshBundle, MeshPartData, UVUnwrapSettings } from '../types/studio';

interface UVChart {
  partIndex: number;
  triIndices: number[];
  rawUvs: Map<number, [number, number]>; // vertex index in part -> [u, v]
  minU: number;
  minV: number;
  maxU: number;
  maxV: number;
  width: number;
  height: number;
  area3d: number;
  areaUv: number;
}

function normalize3(x: number, y: number, z: number): [number, number, number] {
  const len = Math.hypot(x, y, z);
  if (len < 1e-10) return [0, 1, 0];
  return [x / len, y / len, z / len];
}

function cross3(
  ax: number, ay: number, az: number,
  bx: number, by: number, bz: number,
): [number, number, number] {
  return [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx];
}

function buildTangentBasis(nx: number, ny: number, nz: number): {
  tx: number; ty: number; tz: number;
  bx: number; by: number; bz: number;
} {
  // Keep upright orientation when projecting side walls
  const up: [number, number, number] = Math.abs(ny) < 0.92 ? [0, 1, 0] : [0, 0, -1];
  const [tx, ty, tz] = normalize3(...cross3(up[0], up[1], up[2], nx, ny, nz));
  const [bx, by, bz] = normalize3(...cross3(nx, ny, nz, tx, ty, tz));
  return { tx, ty, tz, bx, by, bz };
}

/**
 * Splits a part's triangles into planar/angle-bounded charts using dihedral normal similarity
 * (xatlas / Smart UV region-growing principle) while keeping vertices cleanly mapped.
 */
function buildChartsForPart(
  part: MeshPartData,
  partIndex: number,
  settings: UVUnwrapSettings,
): { newPart: MeshPartData; charts: UVChart[] } {
  const pos = part.positions;
  const nrm = part.normals;
  const idx = part.indices;
  const tCount = idx.length / 3;

  // Compute face normals & centroids
  const fn = new Float32Array(tCount * 3);
  const fArea = new Float32Array(tCount);

  for (let t = 0; t < tCount; t++) {
    const i0 = idx[t * 3];
    const i1 = idx[t * 3 + 1];
    const i2 = idx[t * 3 + 2];
    const e1x = pos[i1 * 3] - pos[i0 * 3];
    const e1y = pos[i1 * 3 + 1] - pos[i0 * 3 + 1];
    const e1z = pos[i1 * 3 + 2] - pos[i0 * 3 + 2];
    const e2x = pos[i2 * 3] - pos[i0 * 3];
    const e2y = pos[i2 * 3 + 1] - pos[i0 * 3 + 1];
    const e2z = pos[i2 * 3 + 2] - pos[i0 * 3 + 2];
    const cx = e1y * e2z - e1z * e2y;
    const cy = e1z * e2x - e1x * e2z;
    const cz = e1x * e2y - e1y * e2x;
    const len = Math.hypot(cx, cy, cz);
    fArea[t] = 0.5 * len;
    if (len > 1e-10) {
      fn[t * 3] = cx / len;
      fn[t * 3 + 1] = cy / len;
      fn[t * 3 + 2] = cz / len;
    } else {
      fn[t * 3 + 1] = 1;
    }
  }

  // Group triangles into chart buckets
  const chartGroups: number[][] = [];
  const chartIsCylindrical: boolean[] = [];

  if (settings.method === 'box-triplanar') {
    const buckets: number[][] = [[], [], [], [], [], []];
    for (let t = 0; t < tCount; t++) {
      const nx = fn[t * 3];
      const ny = fn[t * 3 + 1];
      const nz = fn[t * 3 + 2];
      const ax = Math.abs(nx), ay = Math.abs(ny), az = Math.abs(nz);
      let b = 0;
      if (ax >= ay && ax >= az) b = nx >= 0 ? 0 : 1;
      else if (ay >= ax && ay >= az) b = ny >= 0 ? 2 : 3;
      else b = nz >= 0 ? 4 : 5;
      buckets[b].push(t);
    }
    for (const b of buckets) {
      if (b.length > 0) {
        chartGroups.push(b);
        chartIsCylindrical.push(false);
      }
    }
  } else if (settings.method === 'cylindrical-organic') {
    // Separate horizontal top/bottom caps into planar charts so flat caps never collapse to zero UV area
    const cylSide: number[] = [];
    const topCap: number[] = [];
    const botCap: number[] = [];
    for (let t = 0; t < tCount; t++) {
      const ny = fn[t * 3 + 1];
      if (ny > 0.72) topCap.push(t);
      else if (ny < -0.72) botCap.push(t);
      else cylSide.push(t);
    }
    if (cylSide.length > 0) {
      chartGroups.push(cylSide);
      chartIsCylindrical.push(true);
    }
    if (topCap.length > 0) {
      chartGroups.push(topCap);
      chartIsCylindrical.push(false);
    }
    if (botCap.length > 0) {
      chartGroups.push(botCap);
      chartIsCylindrical.push(false);
    }
  } else {
    // Smart Angle Charts: build triangle adjacency over welded 3D edges, then region-grow
    const edgeToTris = new Map<string, number[]>();
    const qPos = (vi: number) =>
      `${Math.round(pos[vi * 3] * 1000)},${Math.round(pos[vi * 3 + 1] * 1000)},${Math.round(pos[vi * 3 + 2] * 1000)}`;

    for (let t = 0; t < tCount; t++) {
      const vs = [idx[t * 3], idx[t * 3 + 1], idx[t * 3 + 2]];
      for (let e = 0; e < 3; e++) {
        const ka = qPos(vs[e]);
        const kb = qPos(vs[(e + 1) % 3]);
        const key = ka < kb ? `${ka}|${kb}` : `${kb}|${ka}`;
        let list = edgeToTris.get(key);
        if (!list) {
          list = [];
          edgeToTris.set(key, list);
        }
        list.push(t);
      }
    }

    const adj: number[][] = Array.from({ length: tCount }, () => []);
    for (const list of edgeToTris.values()) {
      if (list.length === 2) {
        adj[list[0]].push(list[1]);
        adj[list[1]].push(list[0]);
      }
    }

    const cosThresh = Math.cos((settings.angleLimitDeg * Math.PI) / 180);
    const visited = new Uint8Array(tCount);

    for (let seed = 0; seed < tCount; seed++) {
      if (visited[seed]) continue;
      visited[seed] = 1;
      const queue = [seed];
      const group = [seed];
      let avgNx = fn[seed * 3];
      let avgNy = fn[seed * 3 + 1];
      let avgNz = fn[seed * 3 + 2];

      let head = 0;
      while (head < queue.length) {
        const cur = queue[head++];
        const nLen = Math.hypot(avgNx, avgNy, avgNz) || 1;
        const cnx = avgNx / nLen, cny = avgNy / nLen, cnz = avgNz / nLen;

        for (const nb of adj[cur]) {
          if (visited[nb]) continue;
          const dotSeed = fn[nb * 3] * cnx + fn[nb * 3 + 1] * cny + fn[nb * 3 + 2] * cnz;
          const dotLocal =
            fn[nb * 3] * fn[cur * 3] +
            fn[nb * 3 + 1] * fn[cur * 3 + 1] +
            fn[nb * 3 + 2] * fn[cur * 3 + 2];
          if (dotSeed >= cosThresh && dotLocal >= cosThresh * 0.85) {
            visited[nb] = 1;
            queue.push(nb);
            group.push(nb);
            const w = Math.max(1e-5, fArea[nb]);
            avgNx += fn[nb * 3] * w;
            avgNy += fn[nb * 3 + 1] * w;
            avgNz += fn[nb * 3 + 2] * w;
          }
        }
      }
      chartGroups.push(group);
    }

    // Post-Pass: Sliver absorption & coherent chart merging (eliminates thousands of tiny confetti UV shards
    // on smooth organic characters while preserving clean chart boundaries without planar self-folding)
    if (chartGroups.length > 24) {
      const triToChart = new Int32Array(tCount);
      const chartAreas = new Float64Array(chartGroups.length);
      const chartNx = new Float64Array(chartGroups.length);
      const chartNy = new Float64Array(chartGroups.length);
      const chartNz = new Float64Array(chartGroups.length);
      const alive = new Uint8Array(chartGroups.length);
      alive.fill(1);

      let totalArea = 0;
      for (let ci = 0; ci < chartGroups.length; ci++) {
        const grp = chartGroups[ci];
        for (const t of grp) {
          triToChart[t] = ci;
          const w = Math.max(1e-6, fArea[t]);
          chartAreas[ci] += w;
          chartNx[ci] += fn[t * 3] * w;
          chartNy[ci] += fn[t * 3 + 1] * w;
          chartNz[ci] += fn[t * 3 + 2] * w;
        }
        totalArea += chartAreas[ci];
      }

      const mergeInto = (src: number, dst: number) => {
        const srcTris = chartGroups[src];
        const dstTris = chartGroups[dst];
        for (let k = 0; k < srcTris.length; k++) {
          const t = srcTris[k];
          dstTris.push(t);
          triToChart[t] = dst;
        }
        chartGroups[src] = [];
        chartAreas[dst] += chartAreas[src];
        chartNx[dst] += chartNx[src];
        chartNy[dst] += chartNy[src];
        chartNz[dst] += chartNz[src];
        alive[src] = 0;
      };

      const minSliverTris = Math.max(8, Math.min(32, Math.floor(tCount / 900)));
      const minSliverArea = totalArea * 0.00045;
      const mergeCosCoherent = Math.cos((Math.min(78, settings.angleLimitDeg * 1.2) * Math.PI) / 180);

      for (let pass = 0; pass < 3; pass++) {
        let mergedAny = false;
        const order: number[] = [];
        for (let ci = 0; ci < chartGroups.length; ci++) {
          if (alive[ci]) order.push(ci);
        }
        // Absorb smallest slivers first so they fuse cleanly into adjacent major islands
        order.sort((a, b) => chartGroups[a].length - chartGroups[b].length);

        for (const ci of order) {
          if (!alive[ci]) continue;
          const grp = chartGroups[ci];
          const isSliver = grp.length < minSliverTris || chartAreas[ci] < minSliverArea;
          if (!isSliver && pass === 0) continue;

          const nLen = Math.hypot(chartNx[ci], chartNy[ci], chartNz[ci]) || 1;
          const cnx = chartNx[ci] / nLen;
          const cny = chartNy[ci] / nLen;
          const cnz = chartNz[ci] / nLen;

          // Collect adjacent charts sharing a welded 3D edge
          const nbBorderCount = new Map<number, number>();
          for (let k = 0; k < grp.length; k++) {
            const t = grp[k];
            const nbs = adj[t];
            for (let j = 0; j < nbs.length; j++) {
              const nbChart = triToChart[nbs[j]];
              if (nbChart !== ci && alive[nbChart]) {
                nbBorderCount.set(nbChart, (nbBorderCount.get(nbChart) ?? 0) + 1);
              }
            }
          }
          if (nbBorderCount.size === 0) continue;

          let bestNb = -1;
          let bestScore = -Infinity;
          for (const [nb, sharedEdges] of nbBorderCount.entries()) {
            // Only merge smaller into larger during coherent pass so charts don't ping-pong
            if (!isSliver && chartGroups[nb].length < grp.length) continue;
            const nbLen = Math.hypot(chartNx[nb], chartNy[nb], chartNz[nb]) || 1;
            const dot =
              (cnx * chartNx[nb] + cny * chartNy[nb] + cnz * chartNz[nb]) / nbLen;
            const minDot = isSliver ? 0.22 : mergeCosCoherent;
            if (dot < minDot) continue;

            // Strict zero-flip guard: ensure every triangle in the merged chart faces the combined planar normal
            const mx = chartNx[ci] + chartNx[nb];
            const my = chartNy[ci] + chartNy[nb];
            const mz = chartNz[ci] + chartNz[nb];
            const mLen = Math.hypot(mx, my, mz);
            if (mLen < 1e-8) continue;
            const mnx = mx / mLen, mny = my / mLen, mnz = mz / mLen;

            let flips = false;
            for (let k = 0; k < grp.length; k++) {
              const t = grp[k];
              if (fn[t * 3] * mnx + fn[t * 3 + 1] * mny + fn[t * 3 + 2] * mnz < 0.15) {
                flips = true;
                break;
              }
            }
            if (flips) continue;
            // Only re-scan destination chart triangles if merging actually tilts nb's average normal by > 1.5°
            const nbNormalTilt =
              (chartNx[nb] * mnx + chartNy[nb] * mny + chartNz[nb] * mnz) / nbLen;
            if (nbNormalTilt < 0.9996) {
              const dstGrp = chartGroups[nb];
              for (let k = 0; k < dstGrp.length; k++) {
                const t = dstGrp[k];
                if (fn[t * 3] * mnx + fn[t * 3 + 1] * mny + fn[t * 3 + 2] * mnz < 0.15) {
                  flips = true;
                  break;
                }
              }
              if (flips) continue;
            }

            const score = dot * 2.0 + Math.min(1.5, sharedEdges * 0.12);
            if (score > bestScore) {
              bestScore = score;
              bestNb = nb;
            }
          }

          if (bestNb >= 0) {
            mergeInto(ci, bestNb);
            mergedAny = true;
          }
        }
        if (!mergedAny) break;
      }

      const consolidated = chartGroups.filter((g) => g.length > 0);
      chartGroups.length = 0;
      for (const g of consolidated) chartGroups.push(g);
    }
  }

  // Always split vertices cleanly along chart boundaries for chart-based unwrapping so triangles
  // NEVER stretch across unrelated UV islands (spaghetti bug). Original topology & authored UVs
  // are preserved in bundle.originalPartsSnapshot for lossless 1-click Canonical Restore.
  const charts: UVChart[] = [];

  // Split vertices per chart so seam edges never stretch across the atlas
  const outPos: number[] = [];
  const outNrm: number[] = [];
  const outOrigUv: number[] = [];
  const outIdx: number[] = [];

  for (let ci = 0; ci < chartGroups.length; ci++) {
    const tris = chartGroups[ci];
    const localMap = new Map<number, number>();
    const remappedTris: number[] = [];

    // Compute average chart normal
    let nx = 0, ny = 0, nz = 0;
    let cx = 0, cy = 0, cz = 0;
    let totalW = 0;
    for (const t of tris) {
      const w = Math.max(1e-6, fArea[t]);
      nx += fn[t * 3] * w;
      ny += fn[t * 3 + 1] * w;
      nz += fn[t * 3 + 2] * w;
      const i0 = idx[t * 3];
      cx += pos[i0 * 3] * w;
      cy += pos[i0 * 3 + 1] * w;
      cz += pos[i0 * 3 + 2] * w;
      totalW += w;
    }
    const [anx, any, anz] = normalize3(nx, ny, nz);
    cx /= totalW || 1;
    cy /= totalW || 1;
    cz /= totalW || 1;
    const basis = buildTangentBasis(anx, any, anz);

    const rawUvs = new Map<number, [number, number]>();
    let minU = Infinity, minV = Infinity, maxU = -Infinity, maxV = -Infinity;
    let area3d = 0;

    const isCylChart = Boolean(chartIsCylindrical[ci]);
    let cylRadius = 1.0;
    if (isCylChart) {
      let rSum = 0;
      let rCount = 0;
      for (const t of tris) {
        const i0 = idx[t * 3];
        const r = Math.hypot(pos[i0 * 3] - cx, pos[i0 * 3 + 2] - cz);
        if (r > 1e-4) {
          rSum += r;
          rCount++;
        }
      }
      cylRadius = Math.max(0.05, rCount > 0 ? rSum / rCount : 1.0);
    }
    const cylCircum = 2 * Math.PI * cylRadius;
    const cylHalfCircum = Math.PI * cylRadius;

    for (const t of tris) {
      area3d += fArea[t];
      const triLocal: number[] = [];

      if (isCylChart) {
        // Precompute cylindrical U/V for all 3 corners to detect -pi/+pi seam-crossing triangles
        const cornerOld = [idx[t * 3], idx[t * 3 + 1], idx[t * 3 + 2]];
        const cornerU: number[] = [];
        const cornerV: number[] = [];
        for (let k = 0; k < 3; k++) {
          const oldVi = cornerOld[k];
          const px = pos[oldVi * 3] - cx;
          const py = pos[oldVi * 3 + 1] - cy;
          const pz = pos[oldVi * 3 + 2] - cz;
          cornerU.push((Math.atan2(px, pz) + Math.PI) * cylRadius);
          cornerV.push(py);
        }
        const uMinTri = Math.min(cornerU[0], cornerU[1], cornerU[2]);
        const uMaxTri = Math.max(cornerU[0], cornerU[1], cornerU[2]);
        const crossesSeam = uMaxTri - uMinTri > cylHalfCircum;

        for (let k = 0; k < 3; k++) {
          const oldVi = cornerOld[k];
          let u = cornerU[k];
          const v = cornerV[k];
          const wrappedShift = crossesSeam && u < cylHalfCircum;
          if (wrappedShift) {
            u += cylCircum;
          }
          // Use separate vertex copy when shifted across the back seam so no triangle stretches across the atlas
          const cacheKey = wrappedShift ? -(oldVi + 1) : oldVi;
          let newVi = localMap.get(cacheKey);
          if (newVi === undefined) {
            newVi = outPos.length / 3;
            localMap.set(cacheKey, newVi);
            outPos.push(pos[oldVi * 3], pos[oldVi * 3 + 1], pos[oldVi * 3 + 2]);
            outNrm.push(nrm[oldVi * 3], nrm[oldVi * 3 + 1], nrm[oldVi * 3 + 2]);
            outOrigUv.push(part.originalUvs[oldVi * 2], part.originalUvs[oldVi * 2 + 1]);
            rawUvs.set(newVi, [u, v]);
            if (u < minU) minU = u;
            if (u > maxU) maxU = u;
            if (v < minV) minV = v;
            if (v > maxV) maxV = v;
          }
          triLocal.push(newVi);
        }
      } else {
        for (let k = 0; k < 3; k++) {
          const oldVi = idx[t * 3 + k];
          let newVi = localMap.get(oldVi);
          if (newVi === undefined) {
            newVi = outPos.length / 3;
            localMap.set(oldVi, newVi);
            outPos.push(pos[oldVi * 3], pos[oldVi * 3 + 1], pos[oldVi * 3 + 2]);
            outNrm.push(nrm[oldVi * 3], nrm[oldVi * 3 + 1], nrm[oldVi * 3 + 2]);
            outOrigUv.push(part.originalUvs[oldVi * 2], part.originalUvs[oldVi * 2 + 1]);

            const px = pos[oldVi * 3] - cx;
            const py = pos[oldVi * 3 + 1] - cy;
            const pz = pos[oldVi * 3 + 2] - cz;
            const u = px * basis.tx + py * basis.ty + pz * basis.tz;
            const v = px * basis.bx + py * basis.by + pz * basis.bz;
            rawUvs.set(newVi, [u, v]);
            if (u < minU) minU = u;
            if (u > maxU) maxU = u;
            if (v < minV) minV = v;
            if (v > maxV) maxV = v;
          }
          triLocal.push(newVi);
        }
      }
      outIdx.push(triLocal[0], triLocal[1], triLocal[2]);
      remappedTris.push(outIdx.length / 3 - 1);
    }

    // Check average signed orientation of this chart in UV and flip U if inverted
    let signedAreaSum = 0;
    for (const tIdx of remappedTris) {
      const a = rawUvs.get(outIdx[tIdx * 3])!;
      const b = rawUvs.get(outIdx[tIdx * 3 + 1])!;
      const c = rawUvs.get(outIdx[tIdx * 3 + 2])!;
      signedAreaSum += (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]);
    }
    if (signedAreaSum < 0) {
      const oldMax = maxU;
      const oldMin = minU;
      for (const [vi, [u, v]] of rawUvs.entries()) {
        rawUvs.set(vi, [oldMax + oldMin - u, v]);
      }
    }

    const width = Math.max(1e-4, maxU - minU);
    const height = Math.max(1e-4, maxV - minV);
    charts.push({
      partIndex,
      triIndices: remappedTris,
      rawUvs,
      minU,
      minV,
      maxU,
      maxV,
      width,
      height,
      area3d,
      areaUv: Math.abs(signedAreaSum) * 0.5,
    });
  }

  const newPart: MeshPartData = {
    ...part,
    positions: new Float32Array(outPos),
    normals: new Float32Array(outNrm),
    uvs: new Float32Array((outPos.length / 3) * 2),
    originalUvs: new Float32Array(outOrigUv),
    indices: new Uint32Array(outIdx),
  };

  return { newPart, charts };
}

/**
 * Extracts existing connected UV islands from parts (for Pack Islands Only mode).
 */
function extractExistingCharts(parts: MeshPartData[]): UVChart[] {
  const charts: UVChart[] = [];
  parts.forEach((part, partIndex) => {
    const uv = part.uvs;
    const idx = part.indices;
    const tCount = idx.length / 3;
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

    const edgeMap = new Map<string, number>();
    const qUv = (vi: number) =>
      `${Math.round(uv[vi * 2] * 2000)},${Math.round(uv[vi * 2 + 1] * 2000)}`;

    for (let t = 0; t < tCount; t++) {
      const vs = [idx[t * 3], idx[t * 3 + 1], idx[t * 3 + 2]];
      for (let e = 0; e < 3; e++) {
        const ka = qUv(vs[e]);
        const kb = qUv(vs[(e + 1) % 3]);
        const key = ka < kb ? `${ka}|${kb}` : `${kb}|${ka}`;
        const prev = edgeMap.get(key);
        if (prev !== undefined) union(t, prev);
        else edgeMap.set(key, t);
      }
    }

    const groups = new Map<number, number[]>();
    for (let t = 0; t < tCount; t++) {
      const r = find(t);
      let g = groups.get(r);
      if (!g) {
        g = [];
        groups.set(r, g);
      }
      g.push(t);
    }

    for (const tris of groups.values()) {
      const rawUvs = new Map<number, [number, number]>();
      let minU = Infinity, minV = Infinity, maxU = -Infinity, maxV = -Infinity;
      let area3d = 0;
      for (const t of tris) {
        const i0 = idx[t * 3], i1 = idx[t * 3 + 1], i2 = idx[t * 3 + 2];
        const e1x = part.positions[i1 * 3] - part.positions[i0 * 3];
        const e1y = part.positions[i1 * 3 + 1] - part.positions[i0 * 3 + 1];
        const e1z = part.positions[i1 * 3 + 2] - part.positions[i0 * 3 + 2];
        const e2x = part.positions[i2 * 3] - part.positions[i0 * 3];
        const e2y = part.positions[i2 * 3 + 1] - part.positions[i0 * 3 + 1];
        const e2z = part.positions[i2 * 3 + 2] - part.positions[i0 * 3 + 2];
        area3d += 0.5 * Math.hypot(e1y * e2z - e1z * e2y, e1z * e2x - e1x * e2z, e1x * e2y - e1y * e2x);

        for (const vi of [i0, i1, i2]) {
          if (!rawUvs.has(vi)) {
            const u = uv[vi * 2];
            const v = uv[vi * 2 + 1];
            rawUvs.set(vi, [u, v]);
            if (u < minU) minU = u;
            if (u > maxU) maxU = u;
            if (v < minV) minV = v;
            if (v > maxV) maxV = v;
          }
        }
      }
      charts.push({
        partIndex,
        triIndices: tris,
        rawUvs,
        minU,
        minV,
        maxU,
        maxV,
        width: Math.max(1e-4, maxU - minU),
        height: Math.max(1e-4, maxV - minV),
        area3d,
        areaUv: Math.max(1e-6, (maxU - minU) * (maxV - minV)),
      });
    }
  });
  return charts;
}

/**
 * Packs UV charts into the unit [0..1]x[0..1] tile using height-sorted shelf packing
 * with binary-search optimal scale, explicit pixel margin, texel-density equalization,
 * and optional 90-degree rotation when lockOrientation is false.
 */
export function packChartsIntoAtlas(
  parts: MeshPartData[],
  charts: UVChart[],
  marginPx: number,
  lockOrientation: boolean,
  normalizeTexelDensity: boolean,
  atlasRes = 1024,
): void {
  if (charts.length === 0) return;

  // Optionally normalize texel density so each chart's UV area matches its 3D surface area
  const items = charts.map((chart) => {
    let scale = 1.0;
    if (normalizeTexelDensity && chart.area3d > 1e-8) {
      const boxArea = chart.width * chart.height;
      const targetScale = Math.sqrt(chart.area3d / Math.max(1e-8, boxArea));
      scale = Math.max(0.05, Math.min(20, targetScale));
    }
    let w = chart.width * scale;
    let h = chart.height * scale;
    let rotated = false;
    if (!lockOrientation && h > w * 1.15) {
      const tmp = w;
      w = h;
      h = tmp;
      rotated = true;
    }
    return { chart, w, h, scale, rotated, x: 0, y: 0 };
  });

  // Sort tallest first for dense shelf packing
  items.sort((a, b) => b.h - a.h || b.w - a.w);

  // Explicit pixel padding between UV islands (and tile border) to prevent mipmap bleed
  const safeAtlasRes = Math.max(256, atlasRes);
  const clampedPadPx = Math.max(0, Math.min(64, marginPx));
  const marginNorm =
    clampedPadPx <= 0 ? 0 : Math.max(0.001, Math.min(0.08, clampedPadPx / safeAtlasRes));
  const usable = Math.max(0.1, 1.0 - marginNorm * 2);

  const tryPack = (globalScale: number): boolean => {
    let curX = marginNorm;
    let curY = marginNorm;
    let rowH = 0;

    for (const it of items) {
      const rw = it.w * globalScale;
      const rh = it.h * globalScale;
      if (rw > usable || rh > usable) return false;

      if (curX + rw > 1.0 - marginNorm + 1e-6) {
        curX = marginNorm;
        curY += rowH + marginNorm;
        rowH = 0;
      }
      if (curY + rh > 1.0 - marginNorm + 1e-6) return false;

      it.x = curX;
      it.y = curY;
      curX += rw + marginNorm;
      if (rh > rowH) rowH = rh;
    }
    return true;
  };

  // Binary search maximum globalScale that fits inside [marginNorm .. 1-marginNorm]
  let lo = 1e-4;
  let hi = 1.0;
  // Find upper bound
  while (tryPack(hi) && hi < 500) {
    lo = hi;
    hi *= 2;
  }
  while (!tryPack(lo) && lo > 1e-7) {
    hi = lo;
    lo *= 0.5;
  }
  for (let iter = 0; iter < 22; iter++) {
    const mid = 0.5 * (lo + hi);
    if (tryPack(mid)) lo = mid;
    else hi = mid;
  }
  tryPack(lo);

  const uvMinBound = marginNorm > 0 ? Math.min(0.04, marginNorm * 0.5) : 0.0005;
  const uvMaxBound = 1.0 - uvMinBound;

  // Write packed UVs back into each part's uv buffer
  for (const it of items) {
    const part = parts[it.chart.partIndex];
    const uvOut = part.uvs;
    const s = it.scale * lo;
    for (const [vi, [ru, rv]] of it.chart.rawUvs.entries()) {
      const lu = (ru - it.chart.minU) * s;
      const lv = (rv - it.chart.minV) * s;
      if (it.rotated) {
        uvOut[vi * 2] = Math.min(uvMaxBound, Math.max(uvMinBound, it.x + lv));
        uvOut[vi * 2 + 1] = Math.min(uvMaxBound, Math.max(uvMinBound, it.y + (it.chart.width * s - lu)));
      } else {
        uvOut[vi * 2] = Math.min(uvMaxBound, Math.max(uvMinBound, it.x + lu));
        uvOut[vi * 2 + 1] = Math.min(uvMaxBound, Math.max(uvMinBound, it.y + lv));
      }
    }
  }
}

function clonePartsSnapshot(parts: MeshPartData[]): MeshPartData[] {
  return parts.map((p) => ({
    ...p,
    positions: new Float32Array(p.positions),
    normals: new Float32Array(p.normals),
    uvs: new Float32Array(p.uvs),
    originalUvs: new Float32Array(p.originalUvs),
    indices: new Uint32Array(p.indices),
  }));
}

/**
 * Runs the selected UV unwrapping algorithm on a MeshBundle and returns a new immutable MeshBundle.
 * Preserves bundle.originalPartsSnapshot so Canonical Restore always recovers original GLB geometry & UVs.
 * When partFilterIndices is provided (multi-material GLB), only the selected material slot's parts are
 * unwrapped/repacked so inactive material slots preserve their independent UV atlases intact.
 */
export function unwrapMeshBundle(
  bundle: MeshBundle,
  settings: UVUnwrapSettings,
  partFilterIndices?: number[],
): MeshBundle {
  const snapshot = bundle.originalPartsSnapshot ?? clonePartsSnapshot(bundle.parts);
  const activePartSet =
    partFilterIndices && partFilterIndices.length > 0 && partFilterIndices.length < bundle.parts.length
      ? new Set(partFilterIndices)
      : null;

  if (settings.method === 'canonical') {
    const restoredParts = bundle.parts.map((curPart, idx) => {
      if (activePartSet && !activePartSet.has(idx)) {
        return {
          ...curPart,
          positions: new Float32Array(curPart.positions),
          normals: new Float32Array(curPart.normals),
          uvs: new Float32Array(curPart.uvs),
          originalUvs: new Float32Array(curPart.originalUvs),
          indices: new Uint32Array(curPart.indices),
        };
      }
      const snapPart = snapshot[idx] ?? curPart;
      return {
        ...snapPart,
        positions: new Float32Array(snapPart.positions),
        normals: new Float32Array(snapPart.normals),
        uvs: new Float32Array(snapPart.uvs),
        originalUvs: new Float32Array(snapPart.originalUvs),
        indices: new Uint32Array(snapPart.indices),
      };
    });
    let totalVertices = 0;
    let totalTriangles = 0;
    for (const p of restoredParts) {
      totalVertices += p.positions.length / 3;
      totalTriangles += p.indices.length / 3;
    }
    return {
      ...bundle,
      parts: restoredParts,
      originalPartsSnapshot: snapshot,
      totalVertices,
      totalTriangles,
    };
  }

  const effectivePaddingPx =
    typeof settings.islandPaddingPx === 'number'
      ? settings.islandPaddingPx
      : settings.islandMarginPx;
  const paddingAtlasRes = settings.paddingAtlasRes ?? 1024;

  if (settings.method === 'pack-only') {
    const clonedParts = bundle.parts.map((part) => ({
      ...part,
      uvs: new Float32Array(part.uvs),
    }));
    const targetParts = activePartSet
      ? clonedParts.filter((_, idx) => activePartSet.has(idx))
      : clonedParts;
    const targetCharts = extractExistingCharts(targetParts);
    if (activePartSet) {
      const idxMap = bundle.parts
        .map((_, i) => i)
        .filter((i) => activePartSet.has(i));
      for (const ch of targetCharts) {
        ch.partIndex = idxMap[ch.partIndex];
      }
    }
    packChartsIntoAtlas(
      clonedParts,
      targetCharts,
      effectivePaddingPx,
      settings.lockOrientation,
      settings.normalizeTexelDensity,
      paddingAtlasRes,
    );
    return {
      ...bundle,
      parts: clonedParts,
      originalPartsSnapshot: snapshot,
    };
  }

  const newParts: MeshPartData[] = [];
  const allCharts: UVChart[] = [];

  bundle.parts.forEach((part, idx) => {
    if (activePartSet && !activePartSet.has(idx)) {
      newParts.push({
        ...part,
        positions: new Float32Array(part.positions),
        normals: new Float32Array(part.normals),
        uvs: new Float32Array(part.uvs),
        originalUvs: new Float32Array(part.originalUvs),
        indices: new Uint32Array(part.indices),
      });
      return;
    }
    const { newPart, charts } = buildChartsForPart(part, idx, settings);
    newParts.push(newPart);
    allCharts.push(...charts);
  });

  packChartsIntoAtlas(
    newParts,
    allCharts,
    effectivePaddingPx,
    settings.lockOrientation,
    settings.normalizeTexelDensity,
    paddingAtlasRes,
  );

  let totalVertices = 0;
  let totalTriangles = 0;
  for (const p of newParts) {
    totalVertices += p.positions.length / 3;
    totalTriangles += p.indices.length / 3;
  }

  return {
    ...bundle,
    parts: newParts,
    originalPartsSnapshot: snapshot,
    totalVertices,
    totalTriangles,
  };
}
