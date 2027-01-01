// A storyboard — one large picture with an effect in every row, drawn frame by frame — becomes sheets of frames with nothing behind them.
// A sheet that is drawn on nothing from the start is taken as it is, with frames of its own shape: wide, high or square.
// Only arithmetic over pictures here, no page: where the frames are, what is the ground and what is the effect, what the effect is made of.
import { chain } from './flow.mjs';

const LOOK = 1900;   // the picture is looked at in this size when the frames are searched for
const clamp = (x, a = 0, b = 1) => (x < a ? a : x > b ? b : x);
const ease = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };
const canvas = (w, h) => (typeof OffscreenCanvas === 'function' ? new OffscreenCanvas(w, h) : Object.assign(document.createElement('canvas'), { width: w, height: h }));
const middle = list => { const s = [...list].sort((a, b) => a - b); return s[s.length >> 1] ?? 0; };
/** A part of a picture in another size. */
function part(image, [x, y, w, h], wide, high) {
  const sheet = canvas(wide, high), c = sheet.getContext('2d', { willReadFrequently: true });
  c.imageSmoothingEnabled = true; c.imageSmoothingQuality = 'high'; c.drawImage(image, x, y, w, h, 0, 0, wide, high);
  return c.getImageData(0, 0, wide, high);
}

// ---- where the frames are ----
/** Lines across a picture: [where it begins, where it ends], out of how much the brightness steps there. */
function linesOf(steps) {
  const all = [...steps], low = middle(all), limit = low + (Math.max(...all) - low) * 0.3, out = [];
  for (let i = 0; i < all.length; i += 1) if (all[i] > limit) { let j = i; while (all.slice(j + 1, j + 4).some(v => v > limit)) j += 1 + all.slice(j + 1, j + 4).findIndex(v => v > limit); out.push([i, j + 1]); i = j + 2; }
  return out;
}
/** The longest row of even places among the gaps between lines: as wide as each other and as far from each other. */
function evenOf(gaps, loose = 0.09) {
  let best = [];
  for (const first of gaps) for (const second of gaps) {
    const wide = first[1] - first[0], pitch = second[0] - first[0];
    if (pitch < wide || pitch > wide * 1.6 || Math.abs(second[1] - second[0] - wide) > wide * 0.05) continue;
    const row = [first, second];
    for (;;) {
      const last = row.at(-1), next = gaps.filter(g => Math.abs(g[1] - g[0] - wide) < wide * 0.05 && Math.abs(g[0] - last[0] - pitch) < wide * loose).sort((a, b) => Math.abs(a[0] - last[0] - pitch) - Math.abs(b[0] - last[0] - pitch))[0];
      if (!next) break;
      row.push(next);
    }
    const close = row.reduce((sum, g) => sum + Math.abs(g[1] - g[0] - wide), 0) / row.length;
    if (row.length > best.length || (row.length === best.length && close < best.close)) { best = row; best.close = close; }
  }
  return best;
}
/** The places of the frames in parts of the picture: {columns: [[from, to]…], rows: [[from, to]…]}; null when there are no frames round them. */
export function framesIn(image) {
  const w = LOOK, h = Math.max(200, Math.round(LOOK * image.height / image.width)), { data } = part(image, [0, 0, image.width, image.height], w, h);
  const light = (x, y) => { const p = (y * w + x) * 4; return data[p] + data[p + 1] + data[p + 2]; };
  const across = new Float32Array(w - 1), down = new Float32Array(h - 1);
  for (let y = 0; y < h; y += 1) for (let x = 0; x < w - 1; x += 1) across[x] += Math.abs(light(x + 1, y) - light(x, y)) / h;
  const gaps = (lines, least) => lines.flatMap(a => lines.filter(b => b[0] - a[1] > least).map(b => [a[1], b[0]]));
  const near = lines => lines.slice(1).map((b, i) => [lines[i][1], b[0]]).filter(g => g[1] - g[0] > 40), columns = evenOf(near(linesOf(across)), 0.03);
  if (columns.length < 2) return null;
  const [x0, x1] = [columns[0][0], columns.at(-1)[1]], wide = columns[0][1] - columns[0][0];
  for (let y = 0; y < h - 1; y += 1) for (let x = x0; x < x1; x += 1) down[y] += Math.abs(light(x, y + 1) - light(x, y)) / (x1 - x0);
  const tall = gaps(linesOf(down), 40).filter(g => g[1] - g[0] < wide * 1.8 && g[1] - g[0] > wide * 0.5), square = tall.filter(g => Math.abs(g[1] - g[0] - wide) < wide * 0.08);
  const rows = evenOf(square).length > 1 ? evenOf(square) : square.length ? [square[0]] : evenOf(tall);
  return rows.length ? { columns: columns.map(g => g.map(v => (v + 0.5) / w)), rows: rows.map(g => g.map(v => (v + 0.5) / h)) } : null;
}
/** Even places for a picture without lines: so many in a row, so many rows. */
export const evenFrames = (columns, rows) => ({ columns: Array.from({ length: columns }, (_, i) => [i / columns, (i + 1) / columns]), rows: Array.from({ length: rows }, (_, i) => [i / rows, (i + 1) / rows]) });

/** Whether there is nothing behind the drawings: the rim of the picture is empty. */
export function isClear(image) {
  const n = 160, { data } = part(image, [0, 0, image.width, image.height], n, n); let free = 0, all = 0;
  for (let i = 0; i < n; i += 1) for (const p of [i, (n - 1) * n + i, i * n, i * n + n - 1]) { all += 1; if (data[p * 4 + 3] < 10) free += 1; }
  return free > all * 0.9;
}
/** How many frames lie on a clear sheet: the finest grid whose lines run through nothing and whose cells are almost all drawn. */
export function gridOn(image) {
  const n = 480, { data } = part(image, [0, 0, image.width, image.height], n, n), full = (x, y) => data[(y * n + x) * 4 + 3] > 24;
  const free = (at, down) => { let hit = 0; for (let i = 0; i < n; i += 1) if (down ? full(at, i) : full(i, at)) hit += 1; return hit < n * 0.012; };
  const even = down => Array.from({ length: 8 }, (_, i) => i + 1).filter(k => Array.from({ length: k - 1 }, (_, i) => Math.round((i + 1) * n / k)).every(at => free(at, down)));
  let best = { columns: 1, rows: 1 };
  for (const columns of even(true)) for (const rows of even(false)) {
    let drawn = 0;
    for (let r = 0; r < rows; r += 1) for (let c = 0; c < columns; c += 1) { let seen = false; for (let y = Math.ceil(r * n / rows); y < (r + 1) * n / rows && !seen; y += 2) for (let x = Math.ceil(c * n / columns); x < (c + 1) * n / columns; x += 2) if (full(x, y)) { seen = true; break; } drawn += seen ? 1 : 0; }
    if (drawn >= columns * rows - 1 && columns * rows > best.columns * best.rows) best = { columns, rows };
  }
  return best;
}

// ---- the ground and the effect ----
/** A frame as three even layers of light, 0…1. */
function pixels(image, place, side) {
  const { data } = part(image, place, side, side), n = side * side, out = [new Float32Array(n), new Float32Array(n), new Float32Array(n)];
  for (let i = 0; i < n; i += 1) for (let k = 0; k < 3; k += 1) out[k][i] = data[i * 4 + k] / 255;
  return out;
}
const BASIS = (x, y) => [1, x, y, x * x, y * y];
function solve(m, v) {
  const n = v.length, a = m.map((row, i) => [...row, v[i]]);
  for (let i = 0; i < n; i += 1) {
    let p = i; for (let j = i + 1; j < n; j += 1) if (Math.abs(a[j][i]) > Math.abs(a[p][i])) p = j;
    [a[i], a[p]] = [a[p], a[i]];
    for (let j = 0; j < n; j += 1) if (j !== i) { const k = a[j][i] / (a[i][i] || 1e-9); for (let q = i; q <= n; q += 1) a[j][q] -= k * a[i][q]; }
  }
  return a.map((row, i) => row[n] / (row[i] || 1e-9));
}
/** A floor, a wall or a cloud that stands at the edge in every frame is not the ground: where the colour jumps, the longest even part is kept. */
function withoutFloor(spots) {
  const far = (a, b) => Math.max(...a.c.map((v, k) => Math.abs(v - b.c[k]))), ends = [], keep = [];
  for (const e of [2, 3]) {
    const runs = [[]]; for (const s of spots.filter(one => one.edge === e).sort((a, b) => a.y - b.y)) { const last = runs.at(-1).at(-1); if (last && far(last, s) > 0.028) runs.push([]); runs.at(-1).push(s); }
    const best = runs.reduce((a, b) => (b.length > a.length ? b : a)); keep.push(...best); ends.push([best[0], best.at(-1)]);
  }
  for (const s of spots) if (s.edge < 2 && ends.some(pair => far(pair[s.edge], s) < 0.045)) keep.push(s);
  return keep.length > 7 ? keep : spots;
}
/** The even ground behind the frames of a row, read along their edges: what most of the frames have there. Gives five numbers for a colour. */
function groundOf(frames, side) {
  const spots = [], many = 10, size = Math.max(2, Math.round(side * 0.05));
  for (let e = 0; e < 4; e += 1) for (let i = 0; i < many; i += 1) {
    const a = Math.round((i + 0.5) / many * side - size / 2), b = e % 2 ? side - size - Math.round(side * 0.02) : Math.round(side * 0.02), [x0, y0] = e < 2 ? [a, b] : [b, a], seen = [];
    for (const f of frames) {
      const list = [];
      for (let y = Math.max(0, y0); y < Math.min(side, y0 + size); y += 2) for (let x = Math.max(0, x0); x < Math.min(side, x0 + size); x += 2) { const p = y * side + x; list.push([f[0][p], f[1][p], f[2][p]]); }
      list.sort((p, q) => p[0] + p[1] + p[2] - q[0] - q[1] - q[2]); seen.push(list[Math.floor(list.length * 0.4)]);
    }
    seen.sort((p, q) => p[0] + p[1] + p[2] - q[0] - q[1] - q[2]);
    spots.push({ edge: e, x: (x0 + size / 2) / side * 2 - 1, y: (y0 + size / 2) / side * 2 - 1, c: seen[Math.floor(seen.length * 0.4)] });
  }
  const plain = withoutFloor(spots);
  return [0, 1, 2].map(k => {
    let q = [middle(plain.map(s => s.c[k])), 0, 0, 0, 0];
    for (let turn = 0; turn < 6; turn += 1) {
      const m = Array.from({ length: 5 }, (_, i) => Array.from({ length: 5 }, (__, j) => (i === j && i ? 0.4 : 0))), v = [0, 0, 0, 0, 0];
      for (const s of plain) { const b = BASIS(s.x, s.y), off = s.c[k] - b.reduce((sum, x, i) => sum + x * q[i], 0), w = 1 / (1 + (off / 0.02) ** 2); b.forEach((bi, i) => { v[i] += w * bi * s.c[k]; b.forEach((bj, j) => { m[i][j] += w * bi * bj; }); }); }
      q = solve(m, v);
    }
    return q;
  });
}
const CORNER = [0.012, 0.2, 0.012, 0.215];
const isSign = (c, p) => { const hi = Math.max(c[0][p], c[1][p], c[2][p]), lo = Math.min(c[0][p], c[1][p], c[2][p]); return hi - lo < 0.17 && hi > 0.3 && hi < 0.78; };
/** Whether the frames bear numbers in the corner: most of them have as much grey there as a figure has. */
function numbered(frames, side) {
  const [x0, x1, y0, y1] = CORNER.map(v => Math.round(v * side));
  return frames.filter(f => { let n = 0; for (let y = y0; y < y1; y += 1) for (let x = x0; x < x1; x += 1) n += isSign(f, y * side + x) ? 1 : 0; const share = n / ((x1 - x0) * (y1 - y0)); return share > 0.018 && share < 0.34; }).length > frames.length / 2;
}
/** The number goes, and what is round it grows over its place. */
function unsign(c, side) {
  const [x0, x1, y0, y1] = CORNER.map(v => Math.round(v * side)), far = Math.max(2, Math.round(side * 0.008)), w = x1 - x0 + far * 2, h = y1 - y0 + far * 2, off = new Uint8Array(w * h), at = (x, y) => (y + y0 - far) * side + x + x0 - far;
  for (let y = 0; y < h; y += 1) for (let x = 0; x < w; x += 1) if (isSign(c, at(x, y))) for (let v = Math.max(1, y - far); v <= Math.min(h - 2, y + far); v += 1) for (let u = Math.max(1, x - far); u <= Math.min(w - 2, x + far); u += 1) off[v * w + u] = 1;
  const list = []; for (let y = 1; y < h - 1; y += 1) for (let x = 1; x < w - 1; x += 1) if (off[y * w + x]) list.push([at(x, y), y * w + x]);
  for (const one of c) {
    let sum = 0, n = 0; for (let y = 0; y < h; y += 1) for (let x = 0; x < w; x += 1) if (!off[y * w + x]) { sum += one[at(x, y)]; n += 1; }
    for (const [p] of list) one[p] = sum / Math.max(1, n);
    for (let k = 0; k < 90; k += 1) for (const [p] of k % 2 ? list : [...list].reverse()) one[p] = (one[p - 1] + one[p + 1] + one[p - side] + one[p + side]) / 4;
  }
}
/** How well a point is walled in by what is dense: the least of its four sides, each fading with the distance. */
function walled(a, side, far) {
  const out = new Float32Array(a.length).fill(1), less = 1 / (far * side);
  for (let d = 0; d < 4; d += 1) for (let i = 0; i < side; i += 1) {
    let run = 0;
    for (let j = 0; j < side; j += 1) { const k = d % 2 ? side - 1 - j : j, p = d < 2 ? k * side + i : i * side + k; run = Math.max(a[p], run - less); if (run < out[p]) out[p] = run; }
  }
  return out;
}
/** A frame without its ground: colour and density, four numbers a point. ``dense`` — how readily smoke and bodies are taken for solid, 0…1. */
function lifted(c, ground, side, dense) {
  const n = side * side, thin = new Float32Array(n), vivid = new Float32Array(n), dark = new Float32Array(n), light = new Float32Array(n), g = [new Float32Array(n), new Float32Array(n), new Float32Array(n)];
  for (let y = 0, p = 0; y < side; y += 1) for (let x = 0; x < side; x += 1, p += 1) {
    const b = BASIS(x / (side - 1) * 2 - 1, y / (side - 1) * 2 - 1); let up = 0, hi = 0, lo = 9, down = 0, least = 9;
    for (let k = 0; k < 3; k += 1) { const v = g[k][p] = clamp(b[0] * ground[k][0] + b[1] * ground[k][1] + b[2] * ground[k][2] + b[3] * ground[k][3] + b[4] * ground[k][4]), d = c[k][p] - v; up = Math.max(up, d / (1 - v)); hi = Math.max(hi, d); lo = Math.min(lo, Math.max(0, d)); down -= d / Math.max(0.03, v) / 3; least = Math.min(least, -d / Math.max(0.03, v)); }
    thin[p] = clamp((up - 0.025) / 0.975); vivid[p] = hi > 0.02 ? 1 - lo / hi : 0; dark[p] = least < -0.06 ? 0 : down; light[p] = (c[0][p] + c[1][p] + c[2][p]) / 3;
  }
  // what glows lets the world through; smoke, stone and ice do not. A glow is vivid and faint, a body is grey or bright
  const soft = smooth(vivid, side), fine = busy(light, side), black = smooth(dark, side), solid = new Float32Array(n), near = 0.045 + 0.05 * (1 - dense), full = 0.42 - 0.2 * dense, base = (g[0][n >> 1] + g[1][n >> 1] + g[2][n >> 1]) / 3, d0 = base > 0.14 ? 0.16 : 0.5, d1 = base > 0.14 ? 0.36 : 0.85;
  for (let p = 0; p < n; p += 1) { const v = ease(0.56, 0.82, soft[p]) * (1 - fine[p]); solid[p] = Math.max(ease(near + 0.25 * v, full + 0.36 * v, thin[p]), ease(d0, d1, black[p])); }
  const wall = walled(solid, side, 0.16), out = new Uint8ClampedArray(n * 4);
  for (let y = 0, p = 0; y < side; y += 1) for (let x = 0; x < side; x += 1, p += 1) {
    const edge = 1 - ease(0.94, 1, Math.max(Math.abs(x / (side - 1) * 2 - 1), Math.abs(y / (side - 1) * 2 - 1))), a = Math.max(thin[p], solid[p], ease(0.35, 0.8, wall[p]) * ease(0.03, 0.12, Math.max(thin[p], black[p] * 0.4)) * dense);
    if (a > 0.004) for (let k = 0; k < 3; k += 1) out[p * 4 + k] = 255 * clamp((c[k][p] - g[k][p] * (1 - a)) / a);
    out[p * 4 + 3] = 255 * a * edge;
  }
  return new ImageData(out, side, side);
}
/** Where there is much of fine drawing, 0…1: a surface has it, a glow has none. */
function busy(a, side) {
  const r = Math.max(2, Math.round(side * 0.022)), w = side + 1, sum = new Float32Array(w * w), out = new Float32Array(a.length), step = 2.4 / side;
  for (let y = 0; y < side; y += 1) for (let x = 0, row = 0; x < side; x += 1) { const p = y * side + x; row += Math.max(Math.abs(a[p] - a[p - (x ? 1 : 0)]), Math.abs(a[p] - a[p - (y ? side : 0)])) > step ? 1 : 0; sum[(y + 1) * w + x + 1] = sum[y * w + x + 1] + row; }
  for (let y = 0; y < side; y += 1) for (let x = 0; x < side; x += 1) { const x0 = Math.max(0, x - r), x1 = Math.min(side, x + r + 1), y0 = Math.max(0, y - r), y1 = Math.min(side, y + r + 1); out[y * side + x] = ease(0.5, 0.85, (sum[y1 * w + x1] - sum[y0 * w + x1] - sum[y1 * w + x0] + sum[y0 * w + x0]) / ((x1 - x0) * (y1 - y0))); }
  return out;
}
function smooth(a, side) { const b = new Float32Array(a.length); for (let y = 0; y < side; y += 1) for (let x = 0; x < side; x += 1) { let s = 0, n = 0; for (let v = Math.max(0, y - 2); v <= Math.min(side - 1, y + 2); v += 1) for (let u = Math.max(0, x - 2); u <= Math.min(side - 1, x + 2); u += 1) { s += a[v * side + u]; n += 1; } b[y * side + x] = s / n; } return b; }


/** The frames of one row without their ground. ``inset`` — how much of the line round a frame is left out. */
export function cutRow(image, { columns, rows }, row, { side = 512, dense = 0.9, inset = 0.001 } = {}) {
  const [top, low] = rows[row], frames = columns.map(([from, to]) => pixels(image, [(from + inset) * image.width, (top + inset) * image.height, (to - from - inset * 2) * image.width, (low - top - inset * 2) * image.height], side)), ground = groundOf(frames, side);
  if (numbered(frames, side)) for (const f of frames) unsign(f, side);
  return frames.map(f => lifted(f, ground, side, dense));
}
/** The frames of a clear sheet as they are drawn, each in its own shape; ``row`` — one row of them, or null: all. ``side`` — how large the longer side of a frame is. */
export function cutClear(image, { columns, rows }, row = null, { side = 512 } = {}) {
  return (row === null ? rows : [rows[row]]).flatMap(([top, low]) => columns.map(([from, to]) => {
    const w = (to - from) * image.width, h = (low - top) * image.height, k = Math.min(side / Math.max(w, h), 1.0001);
    return part(image, [from * image.width, top * image.height, w, h], Math.max(2, Math.round(w * k)), Math.max(2, Math.round(h * k)));
  }));
}
/** How many frames lie in a row of the sheet and how many rows it has: as square as it can be. */
export const buildOf = count => { const columns = [1, 2, 3, 2, 3, 3, 4, 4, 3, 5, 4, 4][count - 1] || Math.ceil(Math.sqrt(count)); return { columns, rows: Math.ceil(count / columns), count }; };
/** The frames side by side in one picture. */
export function sheetFrom(frames) {
  const { columns, rows } = buildOf(frames.length), { width, height } = frames[0], sheet = canvas(columns * width, rows * height), c = sheet.getContext('2d');
  frames.forEach((f, i) => c.putImageData(f, (i % columns) * width, Math.floor(i / columns) * height));
  return sheet;
}
export const fileOf = async sheet => (sheet.convertToBlob ? sheet.convertToBlob({ type: 'image/webp', quality: 0.93 }) : new Promise(done => { sheet.toBlob(done, 'image/webp', 0.93); }));

// ---- what the effect is made of ----
const hex = c => `#${c.map(v => Math.round(clamp(v, 0, 255)).toString(16).padStart(2, '0')).join('')}`;
/** When it is brightest, how far it reaches then, where its middle is and its colours from the bright to the dark. */
export function storyOf(frames) {
  const seen = frames.map(f => {
    let sum = 0, mass = 0, x = 0, y = 0, far = 0; const { data, width, height } = f, most = Math.max(width, height);
    for (let p = 0, i = 0; p < data.length; p += 4, i += 1) { const a = data[p + 3] / 255; if (a < 0.02) continue; const l = Math.max(data[p], data[p + 1], data[p + 2]) / 255 * a; sum += l * l; mass += a; x += a * (i % width); y += a * Math.floor(i / width); }
    x /= mass || 1; y /= mass || 1;
    for (let p = 3, i = 0; p < data.length; p += 4, i += 1) far += data[p] / 255 * Math.hypot(i % width - x, Math.floor(i / width) - y);
    return { bright: sum / (width * height), x: mass ? (x * 2 - width) / most : 0, y: mass ? (height - y * 2) / most : 0, far: mass ? far / mass / most * 2 : 0 };
  });
  const peak = seen.reduce((best, s, i) => (s.bright > seen[best].bright ? i : best), 0), { data } = frames[peak], list = [];
  for (let p = 0; p < data.length; p += 4 * 7) if (data[p + 3] > 140) { const c = [data[p], data[p + 1], data[p + 2]], hi = Math.max(...c), lo = Math.min(...c); list.push({ c, hi, vivid: hi - lo }); }
  const vivid = list.filter(s => s.vivid > 60), from = (vivid.length > list.length * 0.08 ? vivid : list).sort((a, b) => b.hi * 2 + b.c[1] - a.hi * 2 - a.c[1]), at = share => { const s = from.slice(Math.floor(from.length * share), Math.floor(from.length * share) + Math.max(1, Math.floor(from.length * 0.08))); return s.length ? hex([0, 1, 2].map(k => s.reduce((sum, one) => sum + one.c[k], 0) / s.length)) : '#ffffff'; };
  return { count: frames.length, wide: frames[0].width / frames[0].height, peak, seen, colours: [at(0.02), at(0.25), at(0.55), at(0.85)] };
}

// ---- an effect out of a sheet ----
/** What may fly over the drawn frames, each particle by itself. */
export const LIVE = [['auto', 'Подобрать по цвету'], ['none', 'Без них'], ['sparks', 'Искры'], ['drops', 'Капли'], ['motes', 'Светящаяся пыль'], ['snow', 'Снежинки'], ['leaves', 'Листья'], ['dust', 'Пыль и дым']];
const warmth = c => { const [r, , b] = [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16)); return r - b; };
/** Which of them suits the colours: what is hot gives sparks, the rest — glowing dust. */
export const suits = story => (warmth(story.colours[1]) > 70 ? 'sparks' : 'motes');
/** The effect as a file: one particle that plays the sheet, and the living ones over it. ``live`` — one of LIVE, ``glow`` — the light of the camera, ``size`` — the longer side of the frame.
 *  ``drawn`` — a cartoon: one drawing after another as they are, with no flowing between them, no light and no particles of their own unless they are asked for. */
export function effectFrom({ asset, title, story, seconds = 1.6, size = 3, drawn = false, live = drawn ? 'none' : 'auto', glow = drawn ? 0 : 0.35 }) {
  const { columns, rows, count } = buildOf(story.count), [c0, c1, c2, c3] = story.colours, kind = live === 'auto' ? suits(story) : live, { x, y, far } = story.seen[story.peak], at = (story.peak + 0.2) / count * seconds, half = size / 2, high = size / Math.max(1, story.wide || 1);
  const plain = { renderMode: 'burst3d', easing: 'linear', fadeIn: 0, fadeOut: 0, emitterRadius: 0, particleSpeed: 0, particleSpread: 180, gravity: 0, drag: 0, spin: 0, seed: 7 };
  const layers = [{ ...plain, id: 'frames', name: title, asset, start: 0, end: seconds, particleCount: 1, particleLife: seconds, emissionDuration: 0, particleSize: high, sizeEnd: high, tint: '#ffffff', z: 1,
    flow: chain([['sheet', { take: 'life', columns, rows, count, smooth: drawn ? 0 : 1, times: 1 }, 'life'], ['opacity', { start: 1, end: 1 }, 'life'], ...(drawn ? [] : [['glow', { power: 0.25, halo: 0 }]])]) }];
  const over = (name, from, to, values, ...steps) => layers.push({ ...plain, id: kind, name, asset: '', start: Math.max(0, from), end: Math.min(seconds, to), xStart: x * half, xEnd: x * half, yStart: y * half, yEnd: y * half, z: 2, blend: 'additive', tint: c0, ...values, flow: chain(steps) });
  const ramp = ['ramp', { a: c0, b: c1, c: c1, d: c2 }, 'life'], reach = Math.max(0.35, far) * size, fade = ['opacity', { start: 1, end: 0 }, 'life'], ball = (wide, out) => ['shape', { form: 'ball', size: wide, out, around: 0, even: 0 }];
  if (kind === 'sparks') over('Искры', at, at + 1, { burstShape: 'spark', particleCount: 44, particleLife: 0.6, emissionDuration: 0.04, particleSize: 0.05, sizeEnd: 0.02 }, ball(reach * 0.18, reach * 4.2), ['brake', { power: 3.4 }], ['gravity', { g: 2 }], ['stretch', { amount: 1.6, most: 12, always: 0 }], ramp, ['glow', { power: 2, halo: 0 }]);
  if (kind === 'drops') over('Капли', at, at + 1, { burstShape: 'glow', particleCount: 40, particleLife: 0.75, emissionDuration: 0.05, particleSize: 0.07, sizeEnd: 0.03 }, ball(reach * 0.25, reach * 2.4), ['gravity', { g: 7 }], ['stretch', { amount: 0.5, most: 4, always: 0 }], ramp, fade);
  if (kind === 'motes') over('Светящаяся пыль', at - 0.35, seconds, { burstShape: 'glow', particleCount: 46, particleLife: 0.9, emissionDuration: Math.max(0.1, seconds - at - 0.3), particleSize: 0.06, sizeEnd: 0.02 }, ball(reach * 0.6, 0.35), ['curl', { power: 1.2, scale: 0.8 }], ['wind', { x: 0, y: 0.35, z: 0 }], ramp, fade, ['glow', { power: 1.6, halo: 0 }]);
  if (kind === 'snow') over('Снежинки', at - 0.2, seconds, { burstShape: 'snow', particleCount: 30, particleLife: 1, emissionDuration: Math.max(0.1, seconds - at - 0.4), particleSize: 0.12, sizeEnd: 0.08 }, ball(reach * 0.7, 0.5), ['curl', { power: 1, scale: 0.7 }], ['gravity', { g: 0.5 }], fade);
  if (kind === 'leaves') over('Листья', at - 0.1, seconds, { burstShape: 'leaf', particleCount: 18, particleLife: 1.1, emissionDuration: 0.3, particleSize: 0.16, sizeEnd: 0.14, blend: 'normal', tint: c2 }, ball(reach * 0.5, 2), ['brake', { power: 1.6 }], ['curl', { power: 1.6, scale: 0.7 }], ['gravity', { g: 1.2 }], fade);
  if (kind === 'dust') over('Пыль', at, seconds, { burstShape: 'smoke', particleCount: 7, particleLife: 0.9, emissionDuration: 0.1, particleSize: 0.9, sizeEnd: 1.3, blend: 'normal', tint: c3, z: 0 }, ball(reach * 0.4, 1.1), ['brake', { power: 2.4 }], ['erode', { grain: 2.4, soft: 0.5 }, 'life'], ['opacity', { start: 0.5, end: 0.3 }, 'life']);
  return { schema: 'buildbible.vfx/1.5', duration: seconds, stage: { background: 'dark', ...(glow > 0 ? { light: { power: glow, reach: 0.6 } } : {}) }, unity: { unitsPerStageUnit: 0.25 }, layers };
}
