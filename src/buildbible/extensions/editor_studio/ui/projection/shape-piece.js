// The piece of a surface that sharp edges enclose around one triangle.
// Two triangles belong to the same piece when they share an edge and the surface bends there
// by no more than the crease angle. Points at the same position count as one point, so a UV seam
// or a split normal does not break a piece.

export function shapePiece(position, index, seed, creaseDegrees = 40) {
  const count = Math.floor((index ? index.count : position.count) / 3);
  if (!Number.isInteger(seed) || seed < 0 || seed >= count) throw new Error('The seed triangle is outside this part.');
  if (!(creaseDegrees >= 5 && creaseDegrees <= 120)) throw new Error('The crease angle must be between 5 and 120 degrees.');
  const corner = i => index ? index.getX(i) : i;
  const welded = new Map(), point = new Int32Array(count * 3);
  for (let i = 0; i < count * 3; i++) {
    const v = corner(i);
    const key = Math.round(position.getX(v) * 1e6) + ',' + Math.round(position.getY(v) * 1e6) + ',' + Math.round(position.getZ(v) * 1e6);
    let id = welded.get(key);
    if (id === undefined) welded.set(key, id = welded.size);
    point[i] = id;
  }
  const normal = new Float64Array(count * 3);
  for (let t = 0; t < count; t++) {
    const [a, b, c] = [0, 1, 2].map(k => corner(t * 3 + k));
    const ux = position.getX(b) - position.getX(a), uy = position.getY(b) - position.getY(a), uz = position.getZ(b) - position.getZ(a);
    const vx = position.getX(c) - position.getX(a), vy = position.getY(c) - position.getY(a), vz = position.getZ(c) - position.getZ(a);
    const x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx, length = Math.hypot(x, y, z) || 1;
    normal[t * 3] = x / length; normal[t * 3 + 1] = y / length; normal[t * 3 + 2] = z / length;
  }
  // An edge used by exactly two triangles joins them; an open edge or a fan of three joins nothing.
  const edges = new Map();
  for (let t = 0; t < count; t++) {
    for (let k = 0; k < 3; k++) {
      const a = point[t * 3 + k], b = point[t * 3 + (k + 1) % 3];
      if (a === b) continue;
      const key = a < b ? a * 4294967296 + b : b * 4294967296 + a;
      const users = edges.get(key);
      if (users) users.push(t); else edges.set(key, [t]);
    }
  }
  const neighbours = Array.from({ length: count }, () => []);
  const limit = Math.cos(creaseDegrees * Math.PI / 180);
  for (const users of edges.values()) {
    if (users.length !== 2) continue;
    const [s, t] = users;
    const cos = normal[s * 3] * normal[t * 3] + normal[s * 3 + 1] * normal[t * 3 + 1] + normal[s * 3 + 2] * normal[t * 3 + 2];
    if (cos >= limit) { neighbours[s].push(t); neighbours[t].push(s); }
  }
  const inside = new Uint8Array(count), queue = [seed];
  inside[seed] = 1;
  while (queue.length) {
    for (const next of neighbours[queue.pop()]) {
      if (!inside[next]) { inside[next] = 1; queue.push(next); }
    }
  }
  return inside;
}
