// Measure the same piece of skin in rest space and in every fitted pose.
const weldDistance = 1e-6;

function weld(positions) {
  const count = positions.length / 3;
  const representatives = new Uint32Array(count);
  const cells = new Map();
  const key = (x, y, z) => x + ',' + y + ',' + z;
  for (let id = 0; id < count; id++) {
    const x = positions[3 * id], y = positions[3 * id + 1], z = positions[3 * id + 2];
    if (![x, y, z].every(Number.isFinite)) return null;
    const i = Math.floor(x / weldDistance), j = Math.floor(y / weldDistance), k = Math.floor(z / weldDistance);
    let representative = id;
    for (let dx = -1; dx <= 1; dx++) {
      for (let dy = -1; dy <= 1; dy++) {
        for (let dz = -1; dz <= 1; dz++) {
          const bucket = cells.get(key(i + dx, j + dy, k + dz));
          if (!bucket) continue;
          for (const other of bucket) {
            if (other < representative && (x - positions[3 * other]) ** 2
                + (y - positions[3 * other + 1]) ** 2 + (z - positions[3 * other + 2]) ** 2 <= weldDistance ** 2) {
              representative = other;
            }
          }
        }
      }
    }
    representatives[id] = representative;
    if (representative === id) {
      const cell = key(i, j, k);
      if (!cells.has(cell)) cells.set(cell, []);
      cells.get(cell).push(id);
    }
  }
  return representatives;
}

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const edgeKey = (a, b) => a < b ? a + ':' + b : b + ':' + a;
const clamp = t => Math.max(0, Math.min(1, t));

function edgeDistance(a, b) {
  const edge = sub(b, a), lengthSquared = dot(edge, edge);
  const t = lengthSquared ? clamp(-dot(a, edge) / lengthSquared) : 0;
  return (a[0] + t * edge[0]) ** 2 + (a[1] + t * edge[1]) ** 2 + (a[2] + t * edge[2]) ** 2;
}

// The input points are relative to the joint center. Test its perpendicular
// projection onto the triangle, then its three edges if the projection is outside.
function triangleDistance(a, b, c) {
  const ab = sub(b, a), ac = sub(c, a);
  const uu = dot(ab, ab), vv = dot(ac, ac), uv = dot(ab, ac);
  const au = dot(a, ab), av = dot(a, ac);
  const det = uu * vv - uv * uv;
  if (det > 0) {
    const s = (uv * av - vv * au) / det;
    const t = (uv * au - uu * av) / det;
    if (s >= 0 && t >= 0 && s + t <= 1) {
      return (a[0] + s * ab[0] + t * ac[0]) ** 2 + (a[1] + s * ab[1] + t * ac[1]) ** 2
        + (a[2] + s * ab[2] + t * ac[2]) ** 2;
    }
  }
  return Math.min(edgeDistance(a, b), edgeDistance(b, c), edgeDistance(c, a));
}

function nearestComponent(polygons, edges, points, maxDistance) {
  const visited = new Uint8Array(polygons.length);
  let nearest = null, best = maxDistance ** 2;
  for (let seed = 0; seed < polygons.length; seed++) {
    if (visited[seed]) continue;
    const component = [seed];
    visited[seed] = 1;
    let distance = Infinity;
    for (const face of component) {
      const polygon = polygons[face];
      for (let i = 0; i < polygon.length; i++) {
        const a = polygon[i], b = polygon[(i + 1) % polygon.length];
        for (const edge of edges.get(edgeKey(a, b))) {
          if (visited[edge.face]) continue;
          visited[edge.face] = 1;
          component.push(edge.face);
        }
      }
      for (let i = 1; i + 1 < polygon.length; i++) {
        distance = Math.min(distance, triangleDistance(points[polygon[0]].point, points[polygon[i]].point,
          points[polygon[i + 1]].point));
      }
    }
    if (distance < best) {
      nearest = component;
      best = distance;
    }
  }
  return nearest;
}

function capLoops(component, polygons, edges, points) {
  const next = new Map(), incoming = new Set();
  for (const face of component) {
    const polygon = polygons[face];
    for (let i = 0; i < polygon.length; i++) {
      const a = polygon[i], b = polygon[(i + 1) % polygon.length];
      const uses = edges.get(edgeKey(a, b));
      if (uses.length === 2 && uses[0].a === uses[1].b) continue;
      if (uses.length !== 1 || !points[a].side || points[a].side !== points[b].side) return null;
      // Reverse the exposed skin edge so the cap has the same winding.
      if (next.has(b) || incoming.has(a)) return null;
      next.set(b, a);
      incoming.add(a);
    }
  }
  const loops = [];
  while (next.size) {
    const start = next.keys().next().value;
    const loop = [];
    let current = start;
    do {
      if (!next.has(current)) return null;
      loop.push(current);
      const following = next.get(current);
      next.delete(current);
      current = following;
    } while (current !== start);
    if (loop.length < 3) return null;
    loops.push(loop);
  }
  return loops;
}

function volumeEvaluator(component, polygons, loops, points, representatives) {
  const local = new Map(), samples = [], triangles = [], caps = [];
  const sources = new Set();
  function offset(id) {
    if (!local.has(id)) {
      const { a, b, t } = points[id];
      local.set(id, samples.length * 3);
      samples.push({ a: a * 3, b: b * 3, t });
      sources.add(a);
      sources.add(b);
    }
    return local.get(id);
  }
  for (const face of component) {
    const polygon = polygons[face].map(offset);
    for (let i = 1; i + 1 < polygon.length; i++) triangles.push(polygon[0], polygon[i], polygon[i + 1]);
  }
  for (const loop of loops) {
    const offsets = loop.map(offset);
    const center = 3 * (samples.length + caps.length);
    caps.push(offsets);
    for (let i = 0; i < offsets.length; i++) {
      triangles.push(center, offsets[i], offsets[(i + 1) % offsets.length]);
    }
  }
  const coordinates = new Float64Array(3 * (samples.length + caps.length));
  const indices = Uint32Array.from(triangles);
  const origin = samples[0].a;
  function volume(pos) {
    const ox = pos[origin], oy = pos[origin + 1], oz = pos[origin + 2];
    let write = 0;
    for (const { a, b, t } of samples) {
      coordinates[write++] = pos[a] - ox + (pos[b] - pos[a]) * t;
      coordinates[write++] = pos[a + 1] - oy + (pos[b + 1] - pos[a + 1]) * t;
      coordinates[write++] = pos[a + 2] - oz + (pos[b + 2] - pos[a + 2]) * t;
    }
    for (const loop of caps) {
      let x = 0, y = 0, z = 0;
      for (const p of loop) {
        x += coordinates[p];
        y += coordinates[p + 1];
        z += coordinates[p + 2];
      }
      coordinates[write++] = x / loop.length;
      coordinates[write++] = y / loop.length;
      coordinates[write++] = z / loop.length;
    }
    let sum = 0;
    for (let i = 0; i < indices.length; i += 3) {
      const a = indices[i], b = indices[i + 1], c = indices[i + 2];
      sum += coordinates[a] * (coordinates[b + 1] * coordinates[c + 2] - coordinates[b + 2] * coordinates[c + 1])
        + coordinates[a + 1] * (coordinates[b + 2] * coordinates[c] - coordinates[b] * coordinates[c + 2])
        + coordinates[a + 2] * (coordinates[b] * coordinates[c + 1] - coordinates[b + 1] * coordinates[c]);
    }
    return Math.abs(sum) / 6;
  }

  const ids = [];
  for (let id = 0; id < representatives.length; id++) {
    if (sources.has(representatives[id])) ids.push(id);
  }
  return { volume, ids };
}

/** Build a closed section cut at fixed rest-space edge fractions. Axis must be a unit vector. */
export function makeSection(positions, indices, center, axis, halfWidth, radius) {
  if (positions.length % 3 || indices.length % 3 || !Number.isFinite(halfWidth) || halfWidth <= 0
      || !Number.isFinite(radius) || radius <= 0) return null;
  const representatives = weld(positions);
  if (!representatives) return null;
  const points = Array.from(representatives, (_, id) => {
    const point = [positions[3 * id] - center[0], positions[3 * id + 1] - center[1], positions[3 * id + 2] - center[2]];
    const s = dot(point, axis);
    // Keep vertices on a cut as vertices, so adjacent faces share their boundary.
    const tolerance = 32 * Number.EPSILON * Math.max(Math.abs(s), halfWidth);
    const side = Math.abs(Math.abs(s) - halfWidth) <= tolerance ? Math.sign(s) : 0;
    return { point, s: side ? side * halfWidth : s, side, a: id, b: id, t: 0 };
  });
  const cuts = new Map();
  function cut(a, b, side) {
    if (a > b) [a, b] = [b, a];
    const key = edgeKey(a, b) + ':' + side;
    if (cuts.has(key)) return cuts.get(key);
    const from = points[a], to = points[b];
    const t = (side * halfWidth - from.s) / (to.s - from.s);
    const point = from.point.map((v, i) => v + t * (to.point[i] - v));
    const id = points.length;
    points.push({ point, side, a, b, t });
    cuts.set(key, id);
    return id;
  }

  const polygons = [], edges = new Map();
  for (let i = 0; i < indices.length; i += 3) {
    const original = [indices[i], indices[i + 1], indices[i + 2]];
    if (original.some(id => id >= representatives.length)) return null;
    const triangle = original.map(id => representatives[id]);
    if (new Set(triangle).size < 3) continue;
    const polygon = [];
    // Walk the original edges once. An edge that crosses both planes contributes
    // both cuts in traversal order, even when neither endpoint lies in the slab.
    for (let j = 0; j < 3; j++) {
      const a = triangle[j], b = triangle[(j + 1) % 3];
      const from = points[a].s, to = points[b].s;
      if (Math.abs(from) <= halfWidth) polygon.push(a);
      if (from < to) {
        if (from < -halfWidth && to > -halfWidth) polygon.push(cut(a, b, -1));
        if (from < halfWidth && to > halfWidth) polygon.push(cut(a, b, 1));
      } else {
        if (from > halfWidth && to < halfWidth) polygon.push(cut(a, b, 1));
        if (from > -halfWidth && to < -halfWidth) polygon.push(cut(a, b, -1));
      }
    }
    if (polygon.length < 3) continue;
    const face = polygons.length;
    polygons.push(polygon);
    for (let j = 0; j < polygon.length; j++) {
      const a = polygon[j], b = polygon[(j + 1) % polygon.length];
      const key = edgeKey(a, b);
      if (!edges.has(key)) edges.set(key, []);
      edges.get(key).push({ face, a, b });
    }
  }

  // Radius is nominal. Allow a larger search distance for asymmetric joints.
  const component = nearestComponent(polygons, edges, points, 2 * radius);
  if (!component) return null;
  const loops = capLoops(component, polygons, edges, points);
  if (!loops) return null;
  const { volume, ids } = volumeEvaluator(component, polygons, loops, points, representatives);
  const rest = volume(positions);
  return Number.isFinite(rest) && rest > 0 ? { rest, volume, ids } : null;
}
