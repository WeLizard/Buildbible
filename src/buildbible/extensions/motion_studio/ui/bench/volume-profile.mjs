// Bind-space corrections for a three-joint chain. The skeleton supplies its own lengths,
// bend axis and distribution of skin. No assumptions about units, character or bone names.
import { hingeOf } from './anatomy.mjs';
import { atRest } from './girth.mjs';

export const clamp = x => Math.max(0, Math.min(1, x));
const smooth = x => { x = clamp(x); return x * x * (3 - 2 * x); };
const bell = x => Math.exp(-x * x);
const zero = 1e-8;

function zone(T, perf, key, limb) {
  const centre = perf.restWorld[limb.lower], sides = [limb.upper, limb.end].map(i => perf.restWorld[i].clone().sub(centre));
  const size = Math.min(...sides.map(v => v.length()));
  if (!(size > zero)) return null;
  const ax = hingeOf(T, perf, limb), along = sides.map(v => v.normalize());
  const inward = along.map((d, j) => ax.clone().cross(d).multiplyScalar(j ? 1 : -1).normalize());
  if (inward.some(d => d.lengthSq() < 0.99)) return null;
  return { key, limb, centre, size, ax, along, inward, rows: [], rest: Math.PI - along[0].angleTo(along[1]) };
}

// Skin matrices at rest can already include scaling, rotations and a translated bind pose.
function surface(T, mesh, perf, zones) {
  const g = mesh.geometry, { position, skinIndex, skinWeight } = g.attributes;
  const at = i => g.index ? g.index.getX(i) : i;
  const v = new T.Vector3(), a = new T.Vector3(), b = new T.Vector3();
  const map = new Map(perf.bones.map((bone, i) => [bone, i]));
  const owner = mesh.skeleton.bones.map(bone => {
    for (let i = map.get(bone); i >= 0; i = perf.parentOf[i]) {
      for (const z of zones) {
        if (z.limb.end === i) return null;
        if (z.limb.upper === i || z.limb.lower === i) return { zone: z, lower: z.limb.lower === i };
      }
    }
    return null;
  });
  const world = new Float32Array(position.count * 3), areas = new Float32Array(position.count);
  for (let i = 0; i < position.count; i++) {
    mesh.applyBoneTransform(i, v.fromBufferAttribute(position, i)).applyMatrix4(mesh.matrixWorld).toArray(world, 3 * i);
  }
  for (let j = 0; j + 2 < (g.index?.count ?? position.count); j += 3) {
    const x = at(j), y = at(j + 1), z = at(j + 2);
    v.fromArray(world, x * 3);
    const area = a.fromArray(world, y * 3).sub(v).cross(b.fromArray(world, z * 3).sub(v)).length() / 6;
    areas[x] += area; areas[y] += area; areas[z] += area;
  }
  const axes = [new T.Vector3(1, 0, 0), new T.Vector3(0, 1, 0), new T.Vector3(0, 0, 1)];
  for (let i = 0; i < position.count; i++) {
    let best = -1, z = null;
    for (let j = 0; j < 4; j++) {
      const w = skinWeight.getComponent(i, j);
      if (w > best) { best = w; z = owner[skinIndex.getComponent(i, j)]?.zone; }
    }
    if (!z || best <= 0 || !areas[i]) continue;
    let top = 0, bottom = 0;
    for (let j = 0; j < 4; j++) {
      const o = owner[skinIndex.getComponent(i, j)];
      if (o?.zone !== z) continue;
      if (o.lower) bottom += skinWeight.getComponent(i, j);
      else top += skinWeight.getComponent(i, j);
    }
    const point = v.fromArray(world, 3 * i), rel = point.clone().sub(z.centre);
    const side = rel.dot(z.along[1]) > rel.dot(z.along[0]) ? 1 : 0;
    const axis = z.along[side], dist = Math.max(0, rel.dot(axis));
    const radial = rel.addScaledVector(axis, -dist), len = radial.length();
    if (dist > z.size * 0.78 || len < zero || len > z.size * 0.55) continue;
    // The local differential for this specific vertex, including all its twist/helper weights.
    const cols = axes.map(d => mesh.applyBoneTransform(i, a.fromBufferAttribute(position, i).add(d))
      .applyMatrix4(mesh.matrixWorld).sub(point).clone());
    const inv = new T.Matrix3().setFromMatrix4(new T.Matrix4().makeBasis(...cols));
    const scale = cols[0].length() * cols[1].length() * cols[2].length();
    if (Math.abs(inv.determinant()) < Math.max(1e-20, scale * 0.015)) continue;
    radial.normalize();
    z.rows.push({ mesh, i, side, dist, radial, len, mix: clamp(4 * top * bottom), area: areas[i], inv: inv.invert(),
      front: radial.dot(z.inward[side]), lateral: radial.dot(z.ax) });
  }
}

function design(z) {
  const { rows, size } = z;
  // A robust local radius from both sides of the joint. Isolated props must not set it.
  const widths = [0, 1].map(side => rows.filter(r => r.side === side && r.dist < 0.53 * size).map(r => r.len).sort((a, b) => a - b));
  if (widths.some(w => w.length < 6)) return false;
  const radii = widths.map(w => w[Math.floor(w.length * 0.55)]);
  const radius = z.radius = Math.min(0.27 * size, (radii[0] + radii[1]) / 2);
  if (!(radius > zero)) return false;
  z.limit = radius * 0.24; // maximum local indentation at control value 1
  const domain = Math.min(0.76 * size, 3.9 * radius);
  // Opposing samples must be away from the fold itself. Compare matching longitudinal
  // and lateral bands, so the two faces of a fold do not count as a collision.
  const bins = Array.from({ length: 12 }, () => [[], []]);
  // Estimate the contraction along the outside in short cross-sections. A single
  // sharp transition of weights must not punch a corner through a coarse silhouette.
  const bands = Array.from({ length: 33 }, () => ({ area: 0, mix: 0 }));
  for (const r of rows) {
    if (r.front >= 0 || r.dist > radius * 2) continue;
    const b = bands[16 + (r.side ? 1 : -1) * Math.round(8 * r.dist / radius)];
    const area = -r.front * r.area;
    b.area += area;
    b.mix += area * r.mix;
  }
  function contraction(r, d) {
    let area = 0, sum = 0;
    for (let k = 0; k < bands.length; k++) {
      const w = bell(((k - 16) / 8 - (r.side ? d : -d)) / 0.62);
      area += w * bands[k].area;
      sum += w * bands[k].mix;
    }
    return area > zero ? 0.15 * r.mix + 0.85 * sum / area : r.mix;
  }
  let pressed = 0, free = 0;
  for (const r of rows) {
    const d = r.dist / radius;
    const edge = smooth((domain - r.dist) / (radius * 0.8)) * smooth((2.1 - r.len / radii[r.side]) / 0.6);
    const muscle = bell((d - 1.65) / 0.87) * (r.side ? 0.38 : 0.68) * smooth(r.front);
    const cap = bell(d / 1.2) * (1 - smooth((r.front + 0.18) / 0.94));
    // A linear blend of two rotations contracts the bend plane by
    // sqrt(1 - 4*w0*w1*sin(angle/2)^2). Counter the loss on the convex
    // side, leaving the hinge axis and rigidly weighted points alone.
    const outer = smooth((-r.front + 0.14) / 1.05) * bell(d / 1.42);
    const loss = outer && d < 3 ? 1 / Math.sqrt(1 - 0.8 * contraction(r, d)) - 1 : 0;
    const arc = r.radial.clone().addScaledVector(z.ax, -r.lateral);
    r.lift = arc.multiplyScalar(edge * outer * Math.min(r.len, 1.35 * radius) * loss)
      .addScaledVector(r.radial, edge * (0.11 * cap + 0.19 * muscle) * radius);
    const patch = smooth((d - 0.52) / 0.85) * edge;
    r.press = patch * smooth((r.front - 0.12) / 0.82);
    r.spread = patch * bell(r.front / 0.55) * Math.abs(r.lateral);
    pressed += r.press * r.area * Math.max(0, r.front);
    free += r.spread * r.area;
    if (r.front > 0.48 && d > 1.05 && edge > 0.25) {
      const band = Math.min(3, Math.floor((d - 1.05) / 0.65));
      const lane = r.lateral < -0.3 ? 0 : r.lateral > 0.3 ? 2 : 1;
      bins[3 * band + lane][r.side].push(r);
    }
  }
  z.pairs = bins.filter(pair => pair.every(side => side.length));
  // Match first-order lost volume (area times displacement along the surface normal)
  // on the free flanks. Bound the gain if only a sliver of free skin is available.
  const gain = free > zero ? Math.min(1.25, pressed / free) : 0;
  for (const r of rows) {
    r.vectors = [r.lift.clone(),
      z.inward[r.side].clone().multiplyScalar(-r.press * z.limit),
      r.radial.clone().multiplyScalar(r.spread * gain * z.limit)].map(v => v.applyMatrix3(r.inv));
  }
  return rows.some(r => r.lift.lengthSq() > 0);
}

export function prepareZones(perf, meshes) {
  const { T } = perf;
  return atRest(perf, () => {
    const zones = Object.entries(perf.rig.limbs).map(([k, l]) => zone(T, perf, k, l)).filter(Boolean);
    for (const m of meshes) surface(T, m, perf, zones);
    return zones.filter(design);
  });
}

// Measure on the posed surface (including authored morphs) before the new layer.
// A positive gap means open air. The two sides share penetration, each up to its limit.
export function evaluateZone(perf, z, settings) {
  const { T, bones } = perf, { limb } = z;
  const at = i => bones[i].getWorldPosition(new T.Vector3());
  const centre = at(limb.lower), a = centre.clone().sub(at(limb.upper)), b = at(limb.end).sub(centre);
  const angle = a.angleTo(b);
  if (angle - z.rest < 1e-5) return { values: [0, 0, 0], depth: 0, limit: z.limit };
  const alignment = a.clone().cross(b).normalize().dot(hingeOf(T, perf, limb));
  const gate = smooth((alignment - 0.05) / 0.65) * smooth((angle - z.rest) / 0.45);
  const bend = Math.pow(clamp((Math.cos(z.rest / 2) - Math.cos(angle / 2)) / 0.72), 1.45) * gate;
  let depth = 0;
  if (gate > 0 && angle > Math.PI / 2 && settings.compression > 0) {
    const across = a.normalize().add(b.normalize()).normalize(), point = new T.Vector3();
    for (const pair of z.pairs) {
      const edges = pair.map((samples, s) => {
        let reach = -Infinity;
        for (const { mesh, i } of samples) {
          mesh.getVertexPosition(i, point).applyMatrix4(mesh.matrixWorld).sub(centre);
          reach = Math.max(reach, point.dot(across) * (s ? -1 : 1));
        }
        return reach;
      });
      depth = Math.max(depth, edges[0] + edges[1]);
    }
  }
  const squeeze = Math.min(settings.compression, depth / (2 * z.limit)) * gate * smooth((angle - Math.PI / 2) / 0.18);
  return { values: [settings.lift * bend, squeeze, squeeze * settings.spread], depth, limit: z.limit };
}
