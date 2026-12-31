// The lie of the land on a plan: shade on the slopes turned away from the light, and lines of equal height.
import { el } from '/static/kit/kit.mjs';

const LIGHT = [-.45, .74, .5];      // from the north-west, as on paper maps
const STEPS = [.5, 1, 2, 5, 10, 20];

/** How much lighter or darker than flat ground a slope is, -1..1. */
export const shadeOf = (dx, dz) => ((-dx * LIGHT[0] + LIGHT[1] - dz * LIGHT[2]) / Math.hypot(dx, 1, dz) - LIGHT[1]) / LIGHT[1];

/** Lines of equal height over a net of heights: ``at(i, j)`` of the corner, null where there is no ground. Every line is [x0, z0, x1, z1]. */
export function levelLines(n, m, x0, z0, cell, at, step) {
  const out = new Map();
  for (let j = 0; j < m; j++) for (let i = 0; i < n; i++) {
    const h = [at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)];
    if (h.includes(null)) continue;
    const p = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]];
    for (let k = Math.ceil(Math.min(...h) / step); k * step < Math.max(...h); k++) {
      const cut = [];
      for (let e = 0; e < 4; e++) { const f = (e + 1) % 4, a = h[e] - k * step, b = h[f] - k * step; if ((a > 0) !== (b > 0)) { const t = a / (a - b); cut.push([x0 + (p[e][0] + (p[f][0] - p[e][0]) * t) * cell, z0 + (p[e][1] + (p[f][1] - p[e][1]) * t) * cell]); } }
      for (let q = 0; q + 1 < cut.length; q += 2) { if (!out.has(k)) out.set(k, []); out.get(k).push([...cut[q], ...cut[q + 1]]); }
    }
  }
  return out;
}
export const stepOf = (span, most = 12) => STEPS.find(s => span / s <= most) || 50;

/** The relief of a scene, or null where the ground is level: a picture of the shade and the lines, both drawn in metres with the north down. */
export function reliefOf([x0, z0, x1, z1], ground, least = 3) {
  const cell = Math.max(1, Math.max(x1 - x0, z1 - z0) / 170), n = Math.ceil((x1 - x0) / cell), m = Math.ceil((z1 - z0) / cell), rows = [];
  let low = Infinity, high = -Infinity;
  for (let j = 0; j <= m; j++) for (let i = 0; i <= n; i++) { const y = ground(Math.min(x1 - .01, x0 + i * cell), Math.min(z1 - .01, z0 + j * cell)); rows.push(y); if (y !== null) { low = Math.min(low, y); high = Math.max(high, y); } }
  if (high - low < least) return null;
  const at = (i, j) => rows[j * (n + 1) + i], canvas = el('canvas', { width: n, height: m }), g = canvas.getContext('2d'), img = g.createImageData(n, m);
  for (let j = 0; j < m; j++) for (let i = 0; i < n; i++) {
    const a = at(i, j), b = at(i + 1, j), c = at(i, j + 1); if (a === null || b === null || c === null) continue;
    const v = shadeOf((b - a) / cell, (c - a) / cell);
    img.data.set(v < 0 ? [8, 14, 18, Math.min(150, -v * 190)] : [255, 246, 214, Math.min(95, v * 150)], ((m - 1 - j) * n + i) * 4);
  }
  g.putImageData(img, 0, 0);
  const step = stepOf(high - low), thin = new Path2D(), thick = new Path2D();
  for (const [k, lines] of levelLines(n, m, x0, z0, cell, at, step)) for (const [ax, az, bx, bz] of lines) { const p = k % 5 ? thin : thick; p.moveTo(ax, -az); p.lineTo(bx, -bz); }
  return { span: high - low, step, draw(g, s) {
    g.save(); g.imageSmoothingEnabled = true; g.drawImage(canvas, x0, -(z0 + m * cell), n * cell, m * cell);
    g.strokeStyle = 'rgba(235, 240, 230, .3)'; g.lineWidth = 1 / s; g.stroke(thin); g.strokeStyle = 'rgba(235, 240, 230, .55)'; g.lineWidth = 1.4 / s; g.stroke(thick); g.restore();
  } };
}
