// The drawing of a map as the page holds it (V-209): a height in metres or nothing in every square, painted spots, lines and marks - and what a hand does with them.
// The first row of every layer is the south; a place is two parts of the side, [0..1, 0..1].
export const SIDE = 128;
const cells = SIDE * SIDE, clamp = (v, a, b) => Math.min(b, Math.max(a, v));
export const MASKS = ['water', 'woods', 'homes'];

/** The colours of the heights: ``rgb(t)`` for a part of the scale, 0 the lowest. */
export function heatOf(list) {
  const stops = list.map(c => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)));
  const rgb = t => { const at = clamp(t, 0, 1) * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(at)), k = at - i; return stops[i].map((v, n) => Math.round(v + (stops[i + 1][n] - v) * k)); };
  return { rgb, css: t => `rgb(${rgb(t).join(' ')})`, line: way => `linear-gradient(${way}, ${list.join(', ')})` };
}

export const blank = (title, size = 240) => ({ title, size, scale: [0, 40], heights: new Float32Array(cells).fill(NaN), water: new Uint8Array(cells), woods: new Uint8Array(cells), homes: new Uint8Array(cells), roads: [], places: [] });

export function fromFile(s) {
  const out = { ...blank(s.title, s.size), scale: [...s.scale], roads: s.roads.map(r => ({ kind: r.kind, points: r.points.map(p => [...p]) })), places: s.places.map(p => ({ kind: p.kind, at: [...p.at] })) };
  s.heights.forEach((row, j) => row.forEach((v, i) => { if (v !== null) out.heights[j * SIDE + i] = v; }));
  for (const name of MASKS) s[name].forEach((row, j) => { for (let i = 0; i < SIDE; i++) out[name][j * SIDE + i] = Number(row[i]); });
  return out;
}
export function toFile(d) {
  const rows = pick => Array.from({ length: SIDE }, (_, j) => pick(j * SIDE)), round = v => Math.round(v * 1e4) / 1e4;
  return { title: d.title, size: d.size, scale: d.scale, heights: rows(k => Array.from(d.heights.subarray(k, k + SIDE), v => (Number.isNaN(v) ? null : Math.round(v * 10) / 10))),
    ...Object.fromEntries(MASKS.map(name => [name, rows(k => d[name].subarray(k, k + SIDE).join(''))])), roads: d.roads.map(r => ({ kind: r.kind, points: r.points.map(p => p.map(round)) })), places: d.places.map(p => ({ kind: p.kind, at: p.at.map(round) })) };
}
/** What a layer holds, for its row in the list: a part of the map or a number of things. */
export const shareOf = (d, name) => { let n = 0; const rows = d[name]; for (let k = 0; k < cells; k++) if (name === 'heights' ? !Number.isNaN(rows[k]) : rows[k]) n += 1; return n / cells; };
export const isEmpty = d => !d.roads.length && !d.places.length && ['heights', ...MASKS].every(name => !shareOf(d, name));
/** A copy of a layer, to go back to. */
export const copyOf = (d, name) => (d[name].slice ? (name === 'roads' ? d.roads.map(r => ({ ...r, points: r.points.map(p => [...p]) })) : name === 'places' ? d.places.map(p => ({ ...p, at: [...p.at] })) : d[name].slice()) : d[name]);

/** Every square under a round brush, with its weight: 1 in the middle, less to the edge the softer the brush is. ``wide`` - the radius in squares. */
function under([u, v], wide, soft, act) {
  const x = u * SIDE - .5, y = v * SIDE - .5, r = Math.max(.72, wide), hard = r * (1 - soft);      // the thinnest brush leaves no holes
  for (let j = Math.max(0, Math.ceil(y - r)); j <= Math.min(SIDE - 1, y + r); j++) for (let i = Math.max(0, Math.ceil(x - r)); i <= Math.min(SIDE - 1, x + r); i++) {
    const d = Math.hypot(i - x, j - y); if (d > r) continue;
    const t = d <= hard ? 1 : (r - d) / Math.max(1e-6, r - hard); act(j * SIDE + i, t * t * (3 - 2 * t));
  }
}
/** One touch of the brush on a layer. ``how`` for the heights: set, up, down, even; ``was`` - the layer before the stroke, so that a stroke over itself does not grow. */
export function dab(d, name, at, { wide, soft, value, how, worn, before }) {
  const rows = d[name];
  if (name !== 'heights') { under(at, wide, 0, k => { rows[k] = value; }); return; }
  const step = (d.scale[1] - d.scale[0]) * .012;
  if (how === 'set') under(at, wide, soft, (k, t) => {      // the strongest touch of the stroke counts
    if (t <= worn[k]) return;
    const was = before[k]; worn[k] = t; rows[k] = Number.isNaN(was) ? (t > .3 ? value : rows[k]) : was + (value - was) * t;
  });
  else if (how === 'clear') under(at, wide, 0, k => { rows[k] = NaN; });
  else if (how === 'even') {
    const old = rows.slice();
    under(at, wide + 1, .6, (k, t) => {
      if (Number.isNaN(old[k])) return;
      let sum = 0, n = 0; const i = k % SIDE, j = (k - i) / SIDE;
      for (let q = Math.max(0, j - 1); q <= Math.min(SIDE - 1, j + 1); q++) for (let p = Math.max(0, i - 1); p <= Math.min(SIDE - 1, i + 1); p++) { const v = old[q * SIDE + p]; if (!Number.isNaN(v)) { sum += v; n += 1; } }
      rows[k] = old[k] + (sum / n - old[k]) * t;
    });
  } else under(at, wide, Math.max(.35, soft), (k, t) => { const from = Number.isNaN(rows[k]) ? (d.scale[0] + d.scale[1]) / 2 : rows[k]; if (!Number.isNaN(rows[k]) || t > .3) rows[k] = clamp(from + (how === 'up' ? 1 : -1) * step * t, ...d.scale); });
}
/** From touch to touch without gaps. */
export function stroke(a, b, wide, act) { const far = Math.hypot(b[0] - a[0], b[1] - a[1]) * SIDE, n = Math.max(1, Math.ceil(far / Math.max(.5, wide * .3))); for (let k = 1; k <= n; k++) act([a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]); }

/** A spot poured full: over what is alike the square it began in, up to what is drawn. */
export function pour(d, name, [u, v], value) {
  const rows = d[name], first = clamp(Math.floor(v * SIDE), 0, SIDE - 1) * SIDE + clamp(Math.floor(u * SIDE), 0, SIDE - 1), from = rows[first], near = (d.scale[1] - d.scale[0]) * .04;
  const alike = k => (name !== 'heights' ? rows[k] === from : Number.isNaN(from) ? Number.isNaN(rows[k]) : Math.abs(rows[k] - from) <= near), seen = new Uint8Array(cells), line = [first]; seen[first] = 1;
  const spot = [];
  while (line.length) {
    const k = line.pop(), i = k % SIDE; spot.push(k);
    for (const q of [i ? k - 1 : -1, i < SIDE - 1 ? k + 1 : -1, k - SIDE, k + SIDE]) if (q >= 0 && q < cells && !seen[q] && alike(q)) { seen[q] = 1; line.push(q); }
  }
  for (const k of spot) rows[k] = value;
  return spot.length;
}

/** A line of a hand with as few points as it takes: no point goes off it farther than ``by``. */
export function thinned(points, by) {
  if (points.length < 3) return points;
  const [a, b] = [points[0], points.at(-1)], dx = b[0] - a[0], dy = b[1] - a[1], long = Math.hypot(dx, dy);
  let far = 0, at = 0;
  points.forEach((p, i) => { const off = long ? Math.abs(dx * (a[1] - p[1]) - dy * (a[0] - p[0])) / long : Math.hypot(p[0] - a[0], p[1] - a[1]); if (off > far) { far = off; at = i; } });
  return far > by ? [...thinned(points.slice(0, at + 1), by).slice(0, -1), ...thinned(points.slice(at), by)] : [a, b];
}
/** The roads without what lies under the eraser: a road rubbed in the middle becomes two. */
export function rubbed(roads, at, wide) {
  const out = []; let hit = false;
  for (const r of roads) {
    const fine = [r.points[0]]; r.points.slice(1).forEach((b, i) => { const a = r.points[i], n = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / .008)); for (let k = 1; k <= n; k++) fine.push([a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n]); });
    if (!fine.some(p => Math.hypot(p[0] - at[0], p[1] - at[1]) < wide)) { out.push(r); continue; }
    hit = true; let piece = [];
    for (const p of [...fine, null]) if (p && Math.hypot(p[0] - at[0], p[1] - at[1]) >= wide) piece.push(p); else { if (piece.length > 3) out.push({ kind: r.kind, points: thinned(piece, .002) }); piece = []; }
  }
  return hit ? out : null;
}

/** The heights with the empty places filled from about them: for a look at the drawing in three dimensions. */
export function whole(d) {
  const levels = [[SIDE, d.heights, null]];
  while (levels.at(-1)[0] > 1) {
    const [n, rows] = levels.at(-1), m = n / 2, half = new Float32Array(m * m);
    for (let j = 0; j < m; j++) for (let i = 0; i < m; i++) { let s = 0, c = 0; for (const k of [0, 1, n, n + 1]) { const v = rows[2 * j * n + 2 * i + k]; if (!Number.isNaN(v)) { s += v; c += 1; } } half[j * m + i] = c ? s / c : NaN; }
    levels.push([m, half]);
  }
  let under = levels.pop()[1]; if (Number.isNaN(under[0])) under = new Float32Array([d.scale[0]]);
  while (levels.length) {
    const [n, rows] = levels.pop(), m = n / 2, out = new Float32Array(n * n);
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      const v = rows[j * n + i]; if (!Number.isNaN(v)) { out[j * n + i] = v; continue; }
      const x = clamp(i / 2 - .25, 0, m - 1), y = clamp(j / 2 - .25, 0, m - 1), a = Math.floor(x), b = Math.floor(y), p = Math.min(m - 1, a + 1), q = Math.min(m - 1, b + 1), s = x - a, t = y - b;
      out[j * n + i] = (under[b * m + a] * (1 - s) + under[b * m + p] * s) * (1 - t) + (under[q * m + a] * (1 - s) + under[q * m + p] * s) * t;
    }
    under = out;
  }
  return under;
}
