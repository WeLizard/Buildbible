// The way of a lightning: a broken line from one point to another with forks, the same for the same number. Nothing is drawn here.
const chance = n => { const s = Math.sin(n * 91.3458) * 47453.5453; return s - Math.floor(s); };
export const PARTS = 24, FORK = 9;   // pieces of the main line and of a fork

/** ``a``, ``b`` — [x, y, z]; ``jag`` — how far it strays, a share of its length; ``back`` — the side of the viewer. Gives lines: {points, thick}. */
export function boltOf(a, b, { jag, forks, seed, back }) {
  const main = broken(a, b, PARTS, jag, seed, back), out = [{ points: main, thick: 1 }], long = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
  for (let i = 0; i < forks; i += 1) {
    const s = seed + i * 17.13 + 5, k = Math.floor((0.12 + 0.7 * chance(s)) * PARTS) * 3, at = [main[k], main[k + 1], main[k + 2]], left = chance(s + 1) < 0.5 ? -1 : 1, turn = left * (0.45 + 0.75 * chance(s + 2)), far = long * (0.14 + 0.24 * chance(s + 3));
    const way = [b[0] - a[0], b[1] - a[1], b[2] - a[2]].map(v => v / Math.max(1e-6, long)), side = cross(way, back), c = Math.cos(turn), d = Math.sin(turn);
    out.push({ points: broken(at, at.map((v, j) => v + (way[j] * c + side[j] * d) * far), FORK, jag * 0.9, s + 7, back), thick: 0.5 });
  }
  return out;
}
const cross = (a, b) => { const v = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], n = Math.hypot(...v); return n < 1e-6 ? [1, 0, 0] : v.map(x => x / n); };
function broken(a, b, parts, jag, seed, back) {
  const way = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], long = Math.hypot(...way), side = cross(way, back), points = new Float64Array((parts + 1) * 3);
  for (let i = 0; i <= parts; i += 1) {
    const t = i / parts, hold = Math.min(1, t * 6, (1 - t) * 6);   // both ends stay where they are
    let off = 0, deep = 0;
    for (const [n, w] of [[3, 0.5], [7, 0.3], [15, 0.2], [31, 0.1]]) { const x = t * n + seed * 3.7, j = Math.floor(x), f = x - j; off += ((chance(j + n * 13 + seed) * (1 - f) + chance(j + 1 + n * 13 + seed) * f) - 0.5) * w; deep += (chance(j + n * 29 + seed) - 0.5) * w * 0.4; }
    for (let k = 0; k < 3; k += 1) points[i * 3 + k] = a[k] + way[k] * t + (side[k] * off + back[k] * deep) * long * jag * hold;
  }
  return points;
}
