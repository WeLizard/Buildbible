import type { MeshPartData } from '../types/studio';

export interface PartAABB {
  partIndex: number;
  min: [number, number, number];
  max: [number, number, number];
  center: [number, number, number];
  halfSize: [number, number, number];
  volume: number;
}

export interface ExplodeLayoutOptions {
  /** Base isotropic 3D proportional expansion factor applied across X, Y, Z equally. */
  baseExpand?: number;
  /** Minimum guaranteed 3D air gap between every pair of part AABBs at explodeAmount = 1. */
  minGap?: number;
  /** Maximum Jacobi collision-resolution iterations. */
  maxIterations?: number;
  /** Minimum allowed Y coordinate for the exploded assembly (keeps bottom parts above studio floor). */
  floorY?: number;
}

export interface ExplodeLayoutResult {
  /** Full-explode (t = 1) translation offsets [dx, dy, dz] per part, ordered by input parts array. */
  offsets: [number, number, number][];
  /** Computed AABBs for each input part at t = 0. */
  partBounds: PartAABB[];
  /** Number of pairwise AABB overlaps remaining at t = 1 (target: 0). */
  remainingOverlaps: number;
  /** Minimum clearance gap enforced by the solver. */
  appliedGap: number;
}

/**
 * Computes exact Axis-Aligned Bounding Boxes (AABBs) from each part's vertex positions.
 * Uses geometric AABB center (0.5 * (min + max)) rather than vertex-count mean so
 * high-density detail areas (e.g. buckles/laces) never skew the explode direction.
 */
export function computePartBounds(
  parts: readonly Pick<MeshPartData, 'positions'>[],
): PartAABB[] {
  return parts.map((part, idx) => {
    const pos = part.positions;
    if (pos.length < 3) {
      return {
        partIndex: idx,
        min: [0, 0, 0],
        max: [0, 0, 0],
        center: [0, 0, 0],
        halfSize: [0, 0, 0],
        volume: 0,
      };
    }
    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    for (let i = 0; i < pos.length; i += 3) {
      const x = pos[i];
      const y = pos[i + 1];
      const z = pos[i + 2];
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
      if (z < minZ) minZ = z;
      if (z > maxZ) maxZ = z;
    }
    const cx = 0.5 * (minX + maxX);
    const cy = 0.5 * (minY + maxY);
    const cz = 0.5 * (minZ + maxZ);
    const hx = Math.max(1e-5, 0.5 * (maxX - minX));
    const hy = Math.max(1e-5, 0.5 * (maxY - minY));
    const hz = Math.max(1e-5, 0.5 * (maxZ - minZ));
    return {
      partIndex: idx,
      min: [minX, minY, minZ],
      max: [maxX, maxY, maxZ],
      center: [cx, cy, cz],
      halfSize: [hx, hy, hz],
      volume: 8 * hx * hy * hz,
    };
  });
}

/**
 * Counts how many distinct part pairs still have intersecting 3D AABBs at a given
 * explode interpolation factor `t` (with optional minimum clearance `gap`).
 */
export function countExplodedAabbOverlaps(
  partBounds: readonly PartAABB[],
  offsets: readonly [number, number, number][],
  t = 1,
  gap = 0,
  eps = 1e-4,
): number {
  let overlaps = 0;
  const n = partBounds.length;
  for (let i = 0; i < n; i++) {
    const bi = partBounds[i];
    const oi = offsets[i];
    const cix = bi.center[0] + oi[0] * t;
    const ciy = bi.center[1] + oi[1] * t;
    const ciz = bi.center[2] + oi[2] * t;

    for (let j = i + 1; j < n; j++) {
      const bj = partBounds[j];
      const oj = offsets[j];
      const cjx = bj.center[0] + oj[0] * t;
      const cjy = bj.center[1] + oj[1] * t;
      const cjz = bj.center[2] + oj[2] * t;

      const ovX = bi.halfSize[0] + bj.halfSize[0] + gap - Math.abs(cjx - cix);
      const ovY = bi.halfSize[1] + bj.halfSize[1] + gap - Math.abs(cjy - ciy);
      const ovZ = bi.halfSize[2] + bj.halfSize[2] + gap - Math.abs(cjz - ciz);

      if (ovX > eps && ovY > eps && ovZ > eps) {
        overlaps++;
      }
    }
  }
  return overlaps;
}

/**
 * Evaluates scaled part offsets for any slider value `t` in [0, 1+].
 */
export function evaluateExplodeOffsets(
  fullOffsets: readonly [number, number, number][],
  t: number,
): [number, number, number][] {
  const clampedT = Math.max(0, t);
  return fullOffsets.map((o) => [o[0] * clampedT, o[1] * clampedT, o[2] * clampedT]);
}

const SYMMETRIC_CARDINAL_DIRECTIONS: readonly [number, number, number][] = [
  [1, 0, 0],
  [-1, 0, 0],
  [0, 0, 1],
  [0, 0, -1],
  [0, 1, 0],
  [0, -1, 0],
  [0.7071, 0, 0.7071],
  [-0.7071, 0, 0.7071],
  [0.7071, 0, -0.7071],
  [-0.7071, 0, -0.7071],
  [0.7071, 0.7071, 0],
  [-0.7071, 0.7071, 0],
  [0, 0.7071, 0.7071],
  [0, 0.7071, -0.7071],
];

/**
 * Computes deterministic, symmetry-preserving, collision-free 3D explode offsets
 * across all three axes (X, Y, Z):
 *
 * 1. Isotropic 3D proportional expansion from the assembly's AABB center across X, Y, Z equally
 *    (preserves left/right, front/back, top/bottom proportions and prevents parts on the same ray
 *    from crashing into one another).
 * 2. Outward-aligned tie-breaking for concentric/co-centered nested parts (e.g. straps wrapped
 *    around boots, concentric sleeves/shells), preserving mirror symmetry across the assembly center.
 * 3. Synchronous Jacobi 3D AABB minimum-penetration separation solver weighted by characteristic
 *    part size (heavier core moves less, smaller attachments step cleanly outward, equal symmetric
 *    parts separate 50/50 identically on opposite sides).
 * 4. Rigid zero-drift framing (centers X/Z and applies one uniform vertical lift if the lowest
 *    exploded part would dip beneath the studio floor, preserving 100% of pairwise Y separations).
 */
export function computeCollisionFreeExplodeOffsets(
  parts: readonly Pick<MeshPartData, 'positions'>[],
  options: ExplodeLayoutOptions = {},
): ExplodeLayoutResult {
  const partBounds = computePartBounds(parts);
  const n = partBounds.length;

  if (n <= 1) {
    return {
      offsets: partBounds.map(() => [0, 0, 0]),
      partBounds,
      remainingOverlaps: 0,
      appliedGap: 0,
    };
  }

  // Assembly global AABB
  let gMinX = Infinity, gMinY = Infinity, gMinZ = Infinity;
  let gMaxX = -Infinity, gMaxY = -Infinity, gMaxZ = -Infinity;
  for (const b of partBounds) {
    if (b.min[0] < gMinX) gMinX = b.min[0];
    if (b.max[0] > gMaxX) gMaxX = b.max[0];
    if (b.min[1] < gMinY) gMinY = b.min[1];
    if (b.max[1] > gMaxY) gMaxY = b.max[1];
    if (b.min[2] < gMinZ) gMinZ = b.min[2];
    if (b.max[2] > gMaxZ) gMaxZ = b.max[2];
  }

  const globalCenter: [number, number, number] = [
    0.5 * (gMinX + gMaxX),
    0.5 * (gMinY + gMaxY),
    0.5 * (gMinZ + gMaxZ),
  ];
  const maxDim = Math.max(1e-3, gMaxX - gMinX, gMaxY - gMinY, gMaxZ - gMinZ);

  const isDenseAssembly = n > 14;
  const baseExpand = options.baseExpand ?? (isDenseAssembly ? 0.34 : 0.55);
  const minGap =
    options.minGap ??
    (isDenseAssembly ? Math.max(0.018, 0.024 * maxDim) : Math.max(0.03, 0.055 * maxDim));
  const maxIterations = options.maxIterations ?? 320;
  const floorY = options.floorY ?? Math.min(0, gMinY);

  // Step 1: Uniform isotropic 3D proportional expansion from assembly center
  const pos: [number, number, number][] = partBounds.map((b) => [
    b.center[0] + baseExpand * (b.center[0] - globalCenter[0]),
    b.center[1] + baseExpand * (b.center[1] - globalCenter[1]),
    b.center[2] + baseExpand * (b.center[2] - globalCenter[2]),
  ]);

  // Characteristic inverse-mass weight: larger core moves less, equal symmetric parts move equally
  const invMass = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const charLen = Math.max(1e-3 * maxDim, Math.cbrt(Math.max(1e-12, partBounds[i].volume)));
    invMass[i] = 1 / charLen;
  }

  // Step 2: Symmetry-preserving tie-break for concentric / exact co-centered part clusters
  const clusterEps = 1e-4 * maxDim;
  const visited = new Uint8Array(n);
  for (let i = 0; i < n; i++) {
    if (visited[i]) continue;
    const cluster: number[] = [i];
    visited[i] = 1;
    for (let j = i + 1; j < n; j++) {
      if (visited[j]) continue;
      if (
        Math.abs(pos[j][0] - pos[i][0]) <= clusterEps &&
        Math.abs(pos[j][1] - pos[i][1]) <= clusterEps &&
        Math.abs(pos[j][2] - pos[i][2]) <= clusterEps
      ) {
        cluster.push(j);
        visited[j] = 1;
      }
    }

    if (cluster.length > 1) {
      // Sort descending by volume so the main core stays anchored at the cluster center
      cluster.sort((a, b) => partBounds[b].volume - partBounds[a].volume || a - b);

      const relX = pos[i][0] - globalCenter[0];
      const relY = pos[i][1] - globalCenter[1];
      const relZ = pos[i][2] - globalCenter[2];
      const signX = Math.abs(relX) > clusterEps ? Math.sign(relX) : 1;
      const signY = Math.abs(relY) > clusterEps ? Math.sign(relY) : 1;
      const signZ = Math.abs(relZ) > clusterEps ? Math.sign(relZ) : 1;
      const nudgeMag = 2e-3 * maxDim;

      for (let k = 1; k < cluster.length; k++) {
        const idx = cluster[k];
        const baseDir = SYMMETRIC_CARDINAL_DIRECTIONS[(k - 1) % SYMMETRIC_CARDINAL_DIRECTIONS.length];
        const ring = 1 + Math.floor((k - 1) / SYMMETRIC_CARDINAL_DIRECTIONS.length);
        // Flip cardinal signs with cluster quadrant so mirrored limbs push mirrored attachments outward
        pos[idx][0] += baseDir[0] * signX * nudgeMag * ring;
        pos[idx][1] += baseDir[1] * signY * nudgeMag * ring;
        pos[idx][2] += baseDir[2] * signZ * nudgeMag * ring;
      }
    }
  }

  // Step 3: Synchronous Jacobi 3D AABB collision resolution across X, Y, Z
  const pushX = new Float64Array(n);
  const pushY = new Float64Array(n);
  const pushZ = new Float64Array(n);
  const contacts = new Int32Array(n);
  const overlapEps = 1e-5 * maxDim;
  const tieEps = 1e-5 * maxDim;

  for (let iter = 0; iter < maxIterations; iter++) {
    pushX.fill(0);
    pushY.fill(0);
    pushZ.fill(0);
    contacts.fill(0);

    let activeOverlaps = 0;

    for (let i = 0; i < n; i++) {
      const bi = partBounds[i];
      const pi = pos[i];
      for (let j = i + 1; j < n; j++) {
        const bj = partBounds[j];
        const pj = pos[j];

        const dx = pj[0] - pi[0];
        const dy = pj[1] - pi[1];
        const dz = pj[2] - pi[2];

        const ovX = bi.halfSize[0] + bj.halfSize[0] + minGap - Math.abs(dx);
        const ovY = bi.halfSize[1] + bj.halfSize[1] + minGap - Math.abs(dy);
        const ovZ = bi.halfSize[2] + bj.halfSize[2] + minGap - Math.abs(dz);

        if (ovX <= overlapEps || ovY <= overlapEps || ovZ <= overlapEps) {
          continue;
        }

        activeOverlaps++;

        const wSum = invMass[i] + invMass[j];
        const shareI = invMass[i] / wSum;
        const shareJ = invMass[j] / wSum;

        // Minimum-penetration axis selection with symmetric tie handling
        const minOv = Math.min(ovX, ovY, ovZ);
        const tiedAxes: number[] = [];
        if (ovX - minOv <= tieEps) tiedAxes.push(0);
        if (ovY - minOv <= tieEps) tiedAxes.push(1);
        if (ovZ - minOv <= tieEps) tiedAxes.push(2);

        let chosenAxes = tiedAxes;
        if (tiedAxes.length > 1) {
          // Prefer whichever tied axis(es) already carry the largest separation distance
          const diffs = [Math.abs(dx), Math.abs(dy), Math.abs(dz)];
          let bestSep = -1;
          for (const a of tiedAxes) {
            if (diffs[a] > bestSep) bestSep = diffs[a];
          }
          const sepTied = tiedAxes.filter((a) => bestSep - diffs[a] <= tieEps);
          chosenAxes = sepTied;
        }

        // Split penetration equally across symmetrically tied axes (preserves octant/cubic symmetry)
        const axisWeight = 1 / chosenAxes.length;
        const diffVec = [dx, dy, dz];
        const origDiffVec = [
          bj.center[0] - bi.center[0],
          bj.center[1] - bi.center[1],
          bj.center[2] - bi.center[2],
        ];
        const ovVec = [ovX, ovY, ovZ];

        for (const axis of chosenAxes) {
          let dir = 0;
          if (Math.abs(diffVec[axis]) > 1e-7) {
            dir = diffVec[axis] > 0 ? 1 : -1;
          } else if (Math.abs(origDiffVec[axis]) > 1e-7) {
            dir = origDiffVec[axis] > 0 ? 1 : -1;
          } else {
            // Deterministic outward fallback based on midpoint relative to assembly center
            const midRel = 0.5 * (pi[axis] + pj[axis]) - globalCenter[axis];
            if (Math.abs(midRel) > 1e-7) {
              dir = midRel > 0 ? 1 : -1;
            } else {
              dir = (i + j) % 2 === 0 ? 1 : -1;
            }
          }

          const delta = ovVec[axis] * axisWeight;
          const deltaI = -dir * delta * shareI;
          const deltaJ = dir * delta * shareJ;

          if (axis === 0) {
            pushX[i] += deltaI;
            pushX[j] += deltaJ;
          } else if (axis === 1) {
            pushY[i] += deltaI;
            pushY[j] += deltaJ;
          } else {
            pushZ[i] += deltaI;
            pushZ[j] += deltaJ;
          }
        }

        contacts[i]++;
        contacts[j]++;
      }
    }

    if (activeOverlaps === 0) {
      break;
    }

    // Jacobi-averaged relaxation guarantees unconditional stability & exact mirror symmetry
    const relaxation = 0.92;
    for (let i = 0; i < n; i++) {
      const c = contacts[i];
      if (c > 0) {
        const invC = relaxation / c;
        pos[i][0] += pushX[i] * invC;
        pos[i][1] += pushY[i] * invC;
        pos[i][2] += pushZ[i] * invC;
      }
    }
  }

  // Step 4: Safety uniform isotropic polish if dense adversarial stack still has residual overlap
  let rawOffsets: [number, number, number][] = pos.map((p, i) => [
    p[0] - partBounds[i].center[0],
    p[1] - partBounds[i].center[1],
    p[2] - partBounds[i].center[2],
  ]);

  let remaining = countExplodedAabbOverlaps(partBounds, rawOffsets, 1, minGap * 0.5, 1e-4);
  if (remaining > 0) {
    for (let s = 0; s < 40 && remaining > 0; s++) {
      for (let i = 0; i < n; i++) {
        pos[i][0] = globalCenter[0] + (pos[i][0] - globalCenter[0]) * 1.08;
        pos[i][1] = globalCenter[1] + (pos[i][1] - globalCenter[1]) * 1.08;
        pos[i][2] = globalCenter[2] + (pos[i][2] - globalCenter[2]) * 1.08;
        rawOffsets[i][0] = pos[i][0] - partBounds[i].center[0];
        rawOffsets[i][1] = pos[i][1] - partBounds[i].center[1];
        rawOffsets[i][2] = pos[i][2] - partBounds[i].center[2];
      }
      remaining = countExplodedAabbOverlaps(partBounds, rawOffsets, 1, minGap * 0.5, 1e-4);
    }
  }

  // Step 5: Rigid zero-drift framing + uniform vertical lift (never clamps individual parts!)
  let expMinX = Infinity, expMaxX = -Infinity;
  let expMinY = Infinity, expMaxY = -Infinity;
  let expMinZ = Infinity, expMaxZ = -Infinity;
  for (let i = 0; i < n; i++) {
    const b = partBounds[i];
    const o = rawOffsets[i];
    if (b.min[0] + o[0] < expMinX) expMinX = b.min[0] + o[0];
    if (b.max[0] + o[0] > expMaxX) expMaxX = b.max[0] + o[0];
    if (b.min[1] + o[1] < expMinY) expMinY = b.min[1] + o[1];
    if (b.max[1] + o[1] > expMaxY) expMaxY = b.max[1] + o[1];
    if (b.min[2] + o[2] < expMinZ) expMinZ = b.min[2] + o[2];
    if (b.max[2] + o[2] > expMaxZ) expMaxZ = b.max[2] + o[2];
  }

  const shiftX = globalCenter[0] - 0.5 * (expMinX + expMaxX);
  const shiftZ = globalCenter[2] - 0.5 * (expMinZ + expMaxZ);
  let shiftY = globalCenter[1] - 0.5 * (expMinY + expMaxY);
  if (expMinY + shiftY < floorY) {
    shiftY = floorY - expMinY;
  }

  const offsets: [number, number, number][] = rawOffsets.map((o) => [
    o[0] + shiftX,
    o[1] + shiftY,
    o[2] + shiftZ,
  ]);

  const finalOverlaps = countExplodedAabbOverlaps(partBounds, offsets, 1, 0, 1e-4);

  return {
    offsets,
    partBounds,
    remainingOverlaps: finalOverlaps,
    appliedGap: minGap,
  };
}

export interface ExtractedVisualShell {
  id: string;
  name: string;
  partIndex: number;
  positions: Float32Array;
  normals: Float32Array;
  uvs: Float32Array;
  indices: Uint32Array;
}

/**
 * Splits a single monolithic MeshPartData into physically disconnected 3D shells
 * using quantized 3D vertex welding (so UV/hard-normal seams NEVER tear a solid piece apart).
 * If a high-detail character has many micro-fragments (rivets, eyelashes, stray polygons),
 * tiny fragments are automatically attached to their spatially nearest major shell so
 * real-world characters (100+ shells) still explode cleanly without returning null.
 */
export function extractPhysicalSubShells(
  part: MeshPartData,
  maxShells = 256,
): ExtractedVisualShell[] | null {
  const triCount = Math.floor(part.indices.length / 3);
  if (triCount < 2) return null;

  // Quantize 3D positions to weld vertices across UV / shading seams
  const vCount = Math.floor(part.positions.length / 3);
  const posKeyToRep = new Map<string, number>();
  const vertToWelded = new Int32Array(vCount);
  let weldedCount = 0;

  for (let i = 0; i < vCount; i++) {
    const qx = Math.round(part.positions[i * 3] * 2000);
    const qy = Math.round(part.positions[i * 3 + 1] * 2000);
    const qz = Math.round(part.positions[i * 3 + 2] * 2000);
    const key = `${qx},${qy},${qz}`;
    let rep = posKeyToRep.get(key);
    if (rep === undefined) {
      rep = weldedCount++;
      posKeyToRep.set(key, rep);
    }
    vertToWelded[i] = rep;
  }

  // Disjoint-set (Union-Find) over welded vertices connected by triangles
  const parent = new Int32Array(weldedCount);
  for (let i = 0; i < weldedCount; i++) parent[i] = i;

  const find = (x: number): number => {
    let r = x;
    while (parent[r] !== r) r = parent[r];
    let cur = x;
    while (parent[cur] !== r) {
      const next = parent[cur];
      parent[cur] = r;
      cur = next;
    }
    return r;
  };
  const unite = (a: number, b: number) => {
    const ra = find(a);
    const rb = find(b);
    if (ra !== rb) parent[rb] = ra;
  };

  for (let t = 0; t < triCount; t++) {
    const wa = vertToWelded[part.indices[t * 3]];
    const wb = vertToWelded[part.indices[t * 3 + 1]];
    const wc = vertToWelded[part.indices[t * 3 + 2]];
    unite(wa, wb);
    unite(wb, wc);
  }

  // Group triangles by connected welded root
  const rootToTris = new Map<number, number[]>();
  for (let t = 0; t < triCount; t++) {
    const root = find(vertToWelded[part.indices[t * 3]]);
    let list = rootToTris.get(root);
    if (!list) {
      list = [];
      rootToTris.set(root, list);
      // Safety ceiling for degenerate unindexed triangle soups
      if (rootToTris.size > 2048) return null;
    }
    list.push(t);
  }

  if (rootToTris.size < 2) return null;

  // Compute AABB centroid of each raw shell so tiny fragments can attach cleanly to their nearest major shell
  interface RawShellCluster {
    tris: number[];
    cx: number;
    cy: number;
    cz: number;
  }

  const rawClusters: RawShellCluster[] = [];
  for (const tris of rootToTris.values()) {
    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    for (let k = 0; k < tris.length; k++) {
      const t = tris[k];
      for (let c = 0; c < 3; c++) {
        const vi = part.indices[t * 3 + c];
        const x = part.positions[vi * 3];
        const y = part.positions[vi * 3 + 1];
        const z = part.positions[vi * 3 + 2];
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
        if (z < minZ) minZ = z;
        if (z > maxZ) maxZ = z;
      }
    }
    rawClusters.push({
      tris,
      cx: 0.5 * (minX + maxX),
      cy: 0.5 * (minY + maxY),
      cz: 0.5 * (minZ + maxZ),
    });
  }

  // Sort largest shells first; if there are many tiny fragments (e.g. rivets/stray quads)
  // or count > maxShells, attach smallest fragments to their spatially nearest major shell
  rawClusters.sort((a, b) => b.tris.length - a.tris.length);

  let finalClusters = rawClusters;
  if (rawClusters.length > 32) {
    const minMajorTris = Math.max(12, Math.floor(triCount * 0.0012));
    const majorCount = Math.max(
      2,
      Math.min(
        maxShells,
        rawClusters.filter((c) => c.tris.length >= minMajorTris).length || Math.min(rawClusters.length, maxShells),
      ),
    );
    if (majorCount < rawClusters.length) {
      const majors = rawClusters.slice(0, majorCount).map((c) => ({
        tris: [...c.tris],
        cx: c.cx,
        cy: c.cy,
        cz: c.cz,
      }));
      for (let k = majorCount; k < rawClusters.length; k++) {
        const minor = rawClusters[k];
        let bestIdx = 0;
        let bestD2 = Infinity;
        for (let m = 0; m < majors.length; m++) {
          const dx = minor.cx - majors[m].cx;
          const dy = minor.cy - majors[m].cy;
          const dz = minor.cz - majors[m].cz;
          const d2 = dx * dx + dy * dy + dz * dz;
          if (d2 < bestD2) {
            bestD2 = d2;
            bestIdx = m;
          }
        }
        for (let ti = 0; ti < minor.tris.length; ti++) {
          majors[bestIdx].tris.push(minor.tris[ti]);
        }
      }
      finalClusters = majors;
    }
  }

  const shells: ExtractedVisualShell[] = [];
  for (let shellIdx = 0; shellIdx < finalClusters.length; shellIdx++) {
    const tris = finalClusters[shellIdx].tris;
    const oldToNew = new Map<number, number>();
    const compactOld: number[] = [];
    const subIndices = new Uint32Array(tris.length * 3);

    for (let k = 0; k < tris.length; k++) {
      const t = tris[k];
      for (let c = 0; c < 3; c++) {
        const oldV = part.indices[t * 3 + c];
        let newV = oldToNew.get(oldV);
        if (newV === undefined) {
          newV = compactOld.length;
          oldToNew.set(oldV, newV);
          compactOld.push(oldV);
        }
        subIndices[k * 3 + c] = newV;
      }
    }

    const nv = compactOld.length;
    const positions = new Float32Array(nv * 3);
    const normals = new Float32Array(nv * 3);
    const uvs = new Float32Array(nv * 2);

    for (let i = 0; i < nv; i++) {
      const ov = compactOld[i];
      positions[i * 3] = part.positions[ov * 3];
      positions[i * 3 + 1] = part.positions[ov * 3 + 1];
      positions[i * 3 + 2] = part.positions[ov * 3 + 2];
      normals[i * 3] = part.normals[ov * 3];
      normals[i * 3 + 1] = part.normals[ov * 3 + 1];
      normals[i * 3 + 2] = part.normals[ov * 3 + 2];
      uvs[i * 2] = part.uvs[ov * 2];
      uvs[i * 2 + 1] = part.uvs[ov * 2 + 1];
    }

    shells.push({
      id: `${part.id}-shell-${shellIdx}`,
      name: `${part.name} #${shellIdx + 1}`,
      partIndex: part.partIndex,
      positions,
      normals,
      uvs,
      indices: subIndices,
    });
  }

  return shells;
}
