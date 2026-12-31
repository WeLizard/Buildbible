// How thick a figure is around its bones, read from its skin at rest: capsules that stand for the body when hair
// and a tail hit it, and the thickness of the chains themselves. three.js comes from the caller.

const SAMPLE = 24000;  // points of one mesh are enough to know its thickness

/** Do something with the figure in its rest pose, then put it back as it was. */
export function atRest(perf, act) {
  const now = perf.bones.map(b => [b.position.clone(), b.quaternion.clone(), b.scale.clone()]);
  perf.bones.forEach((b, i) => { b.position.copy(perf.rest[i].p); b.quaternion.copy(perf.rest[i].q); b.scale.copy(perf.rest[i].s); });
  perf.root.updateMatrixWorld(true);
  try { return act(); } finally {
    perf.bones.forEach((b, i) => { b.position.copy(now[i][0]); b.quaternion.copy(now[i][1]); b.scale.copy(now[i][2]); });
    perf.root.updateMatrixWorld(true);
  }
}

/** Points of the skin at rest by the bone that owns them most: Map(bone → [x, y, z, …]), or with `normals` [x, y, z, nx, ny, nz, …]. */
export function skinPoints(T, perf, normals = false) {
  const n = new T.Vector3(), out = new Map(), v = new T.Vector3(), bare = new T.Vector3(), index = new Map(perf.bones.map((b, i) => [b, i]));
  atRest(perf, () => perf.root.traverse(o => {
    if (!o.isSkinnedMesh) return;
    o.skeleton.update();
    const { position, skinIndex, skinWeight } = o.geometry.attributes, step = Math.max(1, Math.floor(position.count / SAMPLE));
    for (let p = 0; p < position.count; p += step) {
      let best = 0, w = 0;
      for (let k = 0; k < 4; k += 1) { const x = skinWeight.getComponent(p, k); if (x > w) { w = x; best = skinIndex.getComponent(p, k); } }
      const i = index.get(o.skeleton.bones[best]);
      if (i === undefined || w < 0.35) continue;
      o.getVertexPosition(p, v).applyMatrix4(o.matrixWorld);
      if (!out.has(i)) out.set(i, []);
      out.get(i).push(v.x, v.y, v.z);
      if (!normals) continue;
      // where the point goes together with its normal, less where it goes alone
      const { normal } = o.geometry.attributes;
      if (normal) o.applyBoneTransform(p, n.fromBufferAttribute(position, p).add(bare.fromBufferAttribute(normal, p))).sub(o.applyBoneTransform(p, bare.fromBufferAttribute(position, p))).transformDirection(o.matrixWorld);
      else n.set(0, 0, 0);
      out.get(i).push(n.x, n.y, n.z);
    }
  }));
  return out;
}

const at = (list, k) => list[Math.min(list.length - 1, Math.max(0, Math.round(k * (list.length - 1))))];

/** The capsule that a cloud of points around a line fills: { from, to, radius, half, thin: half of its narrow side, size: the room it takes, cubic metres } or null when it is too small. */
export function capsuleOf(T, points, origin, dir) {
  if (points.length < 24) return null;
  const side = Math.abs(dir.y) < 0.9 ? new T.Vector3(0, 1, 0) : new T.Vector3(1, 0, 0);
  const a = side.cross(dir).normalize(), b = dir.clone().cross(a), rows = [[], [], []], p = new T.Vector3();
  for (let i = 0; i < points.length; i += 3) {
    p.set(points[i], points[i + 1], points[i + 2]).sub(origin);
    rows[0].push(p.dot(dir)); rows[1].push(p.dot(a)); rows[2].push(p.dot(b));
  }
  rows.forEach(r => r.sort((x, y) => x - y));
  const [l0, l1] = [at(rows[0], 0.03), at(rows[0], 0.97)], [a0, a1] = [at(rows[1], 0.05), at(rows[1], 0.95)], [b0, b1] = [at(rows[2], 0.05), at(rows[2], 0.95)];
  const radius = 0.25 * (a1 - a0 + b1 - b0), centre = origin.clone().addScaledVector(a, (a0 + a1) / 2).addScaledVector(b, (b0 + b1) / 2);
  const mid = (l0 + l1) / 2, half = Math.max(0, (l1 - l0) / 2 - radius);
  return { from: centre.clone().addScaledVector(dir, mid - half), to: centre.clone().addScaledVector(dir, mid + half), radius, half, thin: Math.min(a1 - a0, b1 - b0) / 2, size: Math.PI / 4 * (a1 - a0) * (b1 - b0) * (l1 - l0) };
}

/** Where a bone begins and which way it goes at rest. */
export function lineOf(T, perf, i) {
  const kids = perf.parentOf.map((p, k) => (p === i ? k : -1)).filter(k => k >= 0);
  const limb = Object.values(perf.rig.limbs).find(l => l.upper === i || l.lower === i);
  const next = limb ? (limb.upper === i ? limb.lower : limb.end) : kids.sort((a, b) => perf.restWorld[b].distanceTo(perf.restWorld[i]) - perf.restWorld[a].distanceTo(perf.restWorld[i]))[0];
  const from = perf.restWorld[i].clone();
  let dir = next !== undefined ? perf.restWorld[next].clone().sub(from) : perf.parentOf[i] >= 0 ? from.clone().sub(perf.restWorld[perf.parentOf[i]]) : new T.Vector3(0, 1, 0);
  if (dir.length() < 1e-4) dir = new T.Vector3(0, 1, 0);
  return [from, dir.normalize()];
}

/** Half the thickness of the skin around a bone, in metres. */
export function girthOf(T, perf, points, i) {
  const cap = points.has(i) ? capsuleOf(T, points.get(i), ...lineOf(T, perf, i)) : null;
  // a sheet of a skirt or an ear is as thick as its narrow side, not as wide as its broad one
  return cap ? Math.min((cap.thin < 0.5 * cap.radius ? cap.thin : cap.radius) * 0.8, 0.06 * perf.height) : 0;
}
