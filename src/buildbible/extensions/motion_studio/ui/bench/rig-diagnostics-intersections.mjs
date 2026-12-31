// Bounded narrow phase on the evaluated GLB surface. A pair counts only if both
// triangles cross the other's plane and their open intervals overlap on its line.
export function triangleOf(T, points) {
  const [a, b, c] = points;
  const u = b.clone().sub(a), v = c.clone().sub(a);
  const size = Math.max(u.length(), v.length(), b.distanceTo(c));
  const normal = u.cross(v);
  if (!size || normal.length() <= size ** 2 * 1e-10) return null;
  return { points, size, normal: normal.normalize(), box: new T.Box3().setFromPoints(points) };
}

function interval(triangle, plane, line, origin, tolerance) {
  const d = triangle.points.map(p => plane.normal.dot(p.clone().sub(plane.points[0])));
  if (Math.min(...d) >= -tolerance || Math.max(...d) <= tolerance) return null;
  const x = triangle.points.map(p => line.dot(p.clone().sub(origin))), crossings = [];
  for (let i = 0; i < 3; i++) {
    const j = (i + 1) % 3;
    if (Math.abs(d[i]) <= tolerance) crossings.push(x[i]);
    else if (d[i] * d[j] < 0 && Math.abs(d[j]) > tolerance) {
      crossings.push(x[i] + (x[j] - x[i]) * d[i] / (d[i] - d[j]));
    }
  }
  return [Math.min(...crossings), Math.max(...crossings)];
}

export function crosses(a, b) {
  if (!a || !b || !a.box.intersectsBox(b.box)) return false;
  const direction = a.normal.clone().cross(b.normal);
  if (direction.lengthSq() < 1e-12) return false;
  direction.normalize();
  const tolerance = Math.min(a.size, b.size) * 1e-6, origin = a.points[0];
  const left = interval(a, b, direction, origin, tolerance);
  if (!left) return false;
  const right = interval(b, a, direction, origin, tolerance);
  return Boolean(right && Math.min(left[1], right[1]) - Math.max(left[0], right[0]) > tolerance);
}

export function countCrossings(local, others) {
  let newPairs = 0, restPairs = 0;
  const seen = new Set();
  for (const a of local) {
    for (const b of others) {
      if (a === b || !a.now.box.intersectsBox(b.now.box)) continue;
      // Neighbours share an edge. Count seams with duplicated points as neighbours too.
      if (a.mesh === b.mesh) {
        const tolerance = Math.min(a.rest?.size ?? a.now.size, b.rest?.size ?? b.now.size) * 1e-6;
        const shared = a.points.filter(p => b.points.some(q => p === q || p.rest.distanceToSquared(q.rest) <= tolerance ** 2));
        if (shared.length >= 2) continue;
      }
      if (!crosses(a.now, b.now)) continue;
      const key = `${Math.min(a.id, b.id)}:${Math.max(a.id, b.id)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      if (crosses(a.rest, b.rest)) restPairs++;
      else newPairs++;
    }
  }
  return { newPairs, restPairs };
}
