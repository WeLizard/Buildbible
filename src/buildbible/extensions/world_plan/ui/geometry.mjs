// Plain geometry of a plan seen from above: x goes east, z goes north, a turn is clockwise seen from above, metres.
// Nothing here touches the page: node tests import it.

export const clamp = (v, low, high) => Math.min(high, Math.max(low, v));
export const round = (v, digits = 2) => { const k = 10 ** digits, n = Math.round(v * k) / k; return n === 0 ? 0 : n; };
export const whole = yaw => ((yaw % 360) + 360) % 360;

const said = (v, digits) => String(round(v, digits)).replace('.', ',').replace('-', '−');
export const n1 = v => said(v, 1);
export const n2 = v => said(v, 2);
export const boxText = b => `x ${n1(b[0])}…${n1(b[2])}, z ${n1(b[1])}…${n1(b[3])} (${n1(b[2] - b[0])}×${n1(b[3] - b[1])} м)`;

/** A point turned about the origin: the way the engine turns a thing. */
export function turned([x, z], yaw) {
  const r = yaw * Math.PI / 180, c = Math.cos(r), s = Math.sin(r);
  return [x * c + z * s, -x * s + z * c];
}

export const footprint = (cx, cz, w, d, yaw = 0) =>
  [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]].map(p => { const [x, z] = turned(p, yaw); return [cx + x, cz + z]; });

export const pairs = flat => { const out = []; for (let i = 0; i + 1 < flat.length; i += 2) out.push([flat[i], flat[i + 1]]); return out; };

/** The box of points: [x0, z0, x1, z1]. */
export function boxOf(points) {
  const xs = points.map(p => p[0]), zs = points.map(p => p[1]);
  return [Math.min(...xs), Math.min(...zs), Math.max(...xs), Math.max(...zs)];
}
/** From the engine's box [x0, y0, z0, x1, y1, z1] to the plan's. */
export const flatBox = b => [b[0], b[2], b[3], b[5]];
export const areaOf = points => Math.abs(points.reduce((sum, p, i) => { const q = points[(i + 1) % points.length]; return sum + p[0] * q[1] - q[0] * p[1]; }, 0)) / 2;

export function inPolygon(x, z, points) {
  let inside = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const [ax, az] = points[i], [bx, bz] = points[j];
    if ((az > z) !== (bz > z) && x < (bx - ax) * (z - az) / (bz - az) + ax) inside = !inside;
  }
  return inside;
}

/** How far a point is from a line of points; ``closed`` — the last one is joined to the first. */
export function fromLine(points, x, z, closed = false) {
  let best = Infinity;
  for (let i = 0; i < points.length - (closed ? 0 : 1); i++) {
    const [ax, az] = points[i], [bx, bz] = points[(i + 1) % points.length], vx = bx - ax, vz = bz - az;
    const t = clamp(((x - ax) * vx + (z - az) * vz) / (vx * vx + vz * vz || 1), 0, 1);
    best = Math.min(best, Math.hypot(ax + t * vx - x, az + t * vz - z));
  }
  return best;
}

export const lengthOf = points => points.reduce((sum, p, i) => sum + (i ? Math.hypot(p[0] - points[i - 1][0], p[1] - points[i - 1][1]) : 0), 0);
export const snapped = (v, step) => (step ? round(Math.round(v / step) * step, 3) : round(v));

/** The point inside a room where its name stands: the middle, or, for a bent room, the middle of its widest part. */
export function heartOf(points) {
  const [x0, z0, x1, z1] = boxOf(points), mid = [(x0 + x1) / 2, (z0 + z1) / 2];
  if (inPolygon(...mid, points)) return mid;
  let best = mid, far = -1;
  for (let i = 1; i < 12; i++) for (let j = 1; j < 12; j++) {
    const x = x0 + (x1 - x0) * i / 12, z = z0 + (z1 - z0) * j / 12;
    if (!inPolygon(x, z, points)) continue;
    const d = fromLine(points, x, z, true);
    if (d > far) { far = d; best = [x, z]; }
  }
  return best;
}

// ---- the ground of a scene ---------------------------------------------------------------------------------

const NOT_GROUND = new Set(['building', 'fence', 'vehicle', 'rock', 'prop']), CELL = 4;

/** Heights of the ground: the upper surfaces that are not roofs or fences, found by squares of four metres. */
export function groundOf(shapes) {
  const cells = new Map();
  for (const s of shapes) {
    if (!s.tris || !s.ty || NOT_GROUND.has(s.layer)) continue;
    const t = s.tris;
    for (let k = 0; k + 5 < t.length; k += 6) {
      const [x0, z0, x1, z1] = boxOf([[t[k], t[k + 1]], [t[k + 2], t[k + 3]], [t[k + 4], t[k + 5]]]);
      for (let i = Math.floor(x0 / CELL); i <= Math.floor(x1 / CELL); i++) for (let j = Math.floor(z0 / CELL); j <= Math.floor(z1 / CELL); j++) {
        const key = `${i},${j}`;
        if (!cells.has(key)) cells.set(key, []);
        cells.get(key).push([s, k]);
      }
    }
  }
  return (x, z) => {
    let best = null;
    for (const [s, k] of cells.get(`${Math.floor(x / CELL)},${Math.floor(z / CELL)}`) || []) {
      const t = s.tris, [ax, az, bx, bz, cx, cz] = [t[k], t[k + 1], t[k + 2], t[k + 3], t[k + 4], t[k + 5]];
      const d = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz);
      if (!d) continue;
      const a = ((bz - cz) * (x - cx) + (cx - bx) * (z - cz)) / d, b = ((cz - az) * (x - cx) + (ax - cx) * (z - cz)) / d;
      if (a < -1e-6 || b < -1e-6 || a + b > 1 + 1e-6) continue;
      const v = k / 2, y = a * s.ty[v] + b * s.ty[v + 1] + (1 - a - b) * s.ty[v + 2];
      if (best === null || y > best) best = y;
    }
    return best;
  };
}
