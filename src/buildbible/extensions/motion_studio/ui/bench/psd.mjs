// Pose-space deformation after authored correctives and skinning. The three
// procedural examples are fixed in bind space. Only their weights are animated.
import { atRest } from './girth.mjs';
import { clamp } from './volume-profile.mjs';
import { makeSection } from './psd-volume.mjs';

const samples = [
  // Flexion, lateral support, convex support, muscle peak, longitudinal redistribution.
  [45, 0.20, 0.26, 0.55, 0.08],
  [95, 0.22, 0.28, 1.15, 0.14],
  [145, 0.26, 0.31, 1.65, 0.22],
];
export const poseNames = samples.map(([degrees]) => 'PSD' + degrees);

function ease(x) {
  x = clamp(x);
  return x * x * (3 - 2 * x);
}

function example(z, r, [, width, height, peak, slide]) {
  const d = r.dist / z.radius;
  const falloff = ease((Math.min(5.2, 0.75 * z.size / z.radius) - d) / 3.0);
  const envelope = falloff * ease((2.1 - r.len / z.radius) / 0.7);
  const muscle = Math.exp(-(((d - peak) / 1.32) ** 2));
  // Leave the two opposing faces to the contact layer. Distribute volume
  // between the flanks and the convex arc. Let skin slide away from the
  // centre over both bones instead of turning the joint into a sphere.
  const extent = Math.min(r.len, z.radius * 1.18) * envelope;
  const free = ease((0.93 - r.front) / 1.02);
  const flank = width * (0.75 + 0.25 * muscle) * free;
  const travel = slide * z.radius * Math.min(d, 2.2) * envelope * free;
  const arc = height * (0.45 + 0.55 * muscle) * Math.max(0, -r.front);
  return z.ax.clone().multiplyScalar(flank * r.lateral * extent)
    .addScaledVector(z.along[r.side], travel)
    .addScaledVector(z.inward[r.side], -arc * extent).applyMatrix3(r.inv);
}

function restSkin(T, mesh) {
  const g = mesh.geometry, p = g.attributes.position, v = new T.Vector3();
  const xyz = new Float64Array(3 * p.count);
  for (let i = 0; i < p.count; i++) {
    mesh.applyBoneTransform(i, v.fromBufferAttribute(p, i)).applyMatrix4(mesh.matrixWorld).toArray(xyz, i * 3);
  }
  return { xyz, triangles: g.index?.array ?? Uint32Array.from({ length: p.count }, (_, i) => i) };
}

// Grow the support into the taper, without jumping to disconnected clothing
// even when an exporter has packed it into the very same primitive.
function support({ ids, rows }, triangles) {
  const edges = new Map();
  for (const id of rows.keys()) edges.set(id, []);
  for (let i = 0; i < triangles.length; i += 3) {
    for (let j = 0; j < 3; j++) {
      const a = triangles[i + j], b = triangles[i + (j + 1) % 3];
      if (!edges.has(a) || !edges.has(b)) continue;
      edges.get(a).push(b);
      edges.get(b).push(a);
    }
  }
  const seen = new Set(ids.filter(i => rows.has(i)));
  for (const i of seen) for (const j of edges.get(i)) seen.add(j);
  return seen;
}

export function preparePSD(perf, zones) {
  const cache = new Map();
  atRest(perf, () => {
    for (const z of zones) {
      const axis = z.along[0].clone().sub(z.along[1]).normalize();
      const half = Math.min(z.size * 3 / 13, z.radius * 2.4);
      const candidates = new Map();
      for (const r of z.rows) {
        if (!candidates.has(r.mesh)) candidates.set(r.mesh, new Map());
        candidates.get(r.mesh).set(r.i, r);
      }
      // Never sum concentric shells. Require a continuous skin spanning both
      // cuts and prefer the innermost of the eligible surfaces.
      for (const [mesh, rows] of candidates) {
        if (rows.size < 6) continue;
        if (!cache.has(mesh)) cache.set(mesh, restSkin(perf.T, mesh));
        const { xyz, triangles } = cache.get(mesh);
        const section = makeSection(xyz, triangles, z.centre.toArray(), axis.toArray(), half, z.radius);
        if (!section || section.rest >= (z.psd?.section.rest ?? Infinity)) continue;
        const ids = Array.from(section.ids);
        const covered = ids.filter(i => rows.has(i));
        if (covered.length < ids.length * 0.75 || ![0, 1].every(s => covered.some(i => {
          const r = rows.get(i);
          return r.side === s && r.dist >= half * 0.9;
        }))) continue;
        const array = () => new Float64Array(xyz.length);
        z.psd = { mesh, section, ids, rows, base: array(), offset: array(), field: array(), trial: array() };
      }
      if (!z.psd) continue;
      for (const id of support(z.psd, cache.get(z.psd.mesh).triangles)) {
        const r = z.psd.rows.get(id);
        r.vectors.push(...samples.map(s => example(z, r, s)));
      }
    }
  });
}

// Interpolate adjacent examples with zero slope at each knot.
function blend(angle) {
  const a = ease((angle - samples[0][0]) / (samples[1][0] - samples[0][0]));
  const b = ease((angle - samples[1][0]) / (samples[2][0] - samples[1][0]));
  return [1 - a, a - b, b];
}

function posedFields(T, z, weights) {
  const { mesh, ids, rows, base, offset, field } = z.psd;
  const p = mesh.geometry.attributes.position, at = new T.Vector3(), v = new T.Vector3(), src = new T.Vector3();
  for (const i of ids) {
    // Includes active native morphs. Transform differences with the same skin
    // Jacobian the exported GLB will use, without translating vectors.
    mesh.getVertexPosition(i, v).applyMatrix4(mesh.matrixWorld).toArray(base, i * 3);
    const r = rows.get(i);
    if (!r) continue;
    src.fromBufferAttribute(p, i);
    mesh.applyBoneTransform(i, at.copy(src)).applyMatrix4(mesh.matrixWorld);
    v.copy(src);
    for (let k = 0; k < 3; k++) v.addScaledVector(r.vectors[k], z.values[k]);
    mesh.applyBoneTransform(i, v).applyMatrix4(mesh.matrixWorld).sub(at).toArray(offset, i * 3);
    v.copy(src);
    for (let k = 0; k < weights.length; k++) v.addScaledVector(r.vectors[3 + k], weights[k]);
    mesh.applyBoneTransform(i, v).applyMatrix4(mesh.matrixWorld).sub(at).toArray(field, i * 3);
  }
}

// Find the first attainable crossing. The volume is cubic in amplitude and a
// folded skin need not be monotone. Keep the best bounded result if capped.
function restore(ratio, start, target, limit) {
  if (start >= target || !limit) return 0;
  let best = 0, highest = start;
  for (let step = 1; step <= 4; step++) {
    let high = limit * step / 4;
    const value = ratio(high);
    if (value >= target) {
      let low = limit * (step - 1) / 4;
      for (let i = 0; i < 12; i++) {
        const mid = (high + low) / 2;
        if (ratio(mid) < target) low = mid;
        else high = mid;
      }
      return (low + high) / 2;
    }
    if (value > highest) { highest = value; best = high; }
  }
  return best;
}

export function solvePSD(perf, z, lift) {
  const { T, bones } = perf, { limb } = z;
  const point = i => bones[i].getWorldPosition(new T.Vector3());
  const c = point(limb.lower);
  const flex = c.clone().sub(point(limb.upper)).angleTo(point(limb.end).sub(c));
  const angle = flex * 180 / Math.PI, weights = blend(angle);
  const { section, ids, base, offset, field, trial } = z.psd;
  posedFields(T, z, weights);
  const ratio = scale => {
    for (const id of ids) {
      for (let i = 3 * id; i < 3 * id + 3; i++) trial[i] = base[i] + offset[i] + field[i] * scale;
    }
    return section.volume(trial) / section.rest;
  };
  const before = section.volume(base) / section.rest, start = ratio(0);
  const gain = lift * ease((flex - z.rest) / 0.35);
  const scale = restore(ratio, start, start + gain * (1 - start), gain);
  weights.forEach((v, k) => { z.values[3 + k] = scale * v; });
  return { key: z.key, angle, before: before * 100, after: ratio(scale) * 100 };
}
