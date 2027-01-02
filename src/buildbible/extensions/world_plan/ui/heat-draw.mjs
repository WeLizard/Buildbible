// The drawing of a map on a canvas: the heights by colour with the lie of the land, over them water, woods, houses, roads and places. What nobody has drawn is hatched.
import { el } from '/static/kit/kit.mjs';
import { SIDE } from './heat.mjs';
import { levelLines, shadeOf, stepOf } from './relief.mjs';

const FINE = 512, C = { land: '#c3cf9c', paper: '#d8d2bf', hatch: '#aaa38d', water: [42, 104, 190], shore: 'rgba(224, 240, 250, .9)', road: '#4b555e', side: '#6d7881', trail: '#7d4a1e', case: 'rgba(250, 246, 232, .85)', ink: '#23292e', name: 'rgba(250, 248, 240, .9)' };
export const MARK = { start: '#3f9b55', exit: '#b8443c', hut: '#8f4c26', camp: '#e08a2c', lookout: '#3b74c4', ruins: '#6d6a70', cave: '#2b2f33' };
export const WIDE = { main: 7, side: 5, trail: 1.8 };
const canvasOf = n => { const node = el('canvas', { width: n, height: n }); return [node, node.getContext('2d')]; };

/** A painted spot with a smooth edge, as opacity; finer than its squares. */
function soft(rows, value) {
  const near = new Float32Array(SIDE * SIDE), out = new Uint8ClampedArray(FINE * FINE);
  for (let j = 0; j < SIDE; j++) for (let i = 0; i < SIDE; i++) { let s = 0, w = 0; for (let q = -1; q < 2; q++) for (let p = -1; p < 2; p++) { const x = i + p, y = j + q; if (x < 0 || y < 0 || x >= SIDE || y >= SIDE) continue; const by = p && q ? 1 : p || q ? 2 : 6; w += by; if (rows[y * SIDE + x] === value) s += by; } near[j * SIDE + i] = s / w; }
  const k = SIDE / FINE;
  for (let y = 0; y < FINE; y++) {
    const v = Math.min(SIDE - 1, Math.max(0, (y + .5) * k - .5)), j = Math.min(SIDE - 2, Math.floor(v)), t = v - j;
    for (let x = 0; x < FINE; x++) { const u = Math.min(SIDE - 1, Math.max(0, (x + .5) * k - .5)), i = Math.min(SIDE - 2, Math.floor(u)), s = u - i, a = j * SIDE + i, h = (near[a] * (1 - s) + near[a + 1] * s) * (1 - t) + (near[a + SIDE] * (1 - s) + near[a + SIDE + 1] * s) * t; out[(FINE - 1 - y) * FINE + x] = (h - .36) / .12 * 255; }
  }
  return out;
}
function tile(n, draw) { const [node, g] = canvasOf(n); draw(g); return node; }
const TILES = {
  woods: tile(40, g => { g.fillStyle = 'rgba(38, 82, 48, .55)'; g.fillRect(0, 0, 40, 40); for (const [x, y, r] of [[9, 10, 7.5], [29, 7, 6.5], [20, 25, 8], [37, 28, 6], [-3, 28, 6], [6, 37, 6.5], [6, -3, 6.5], [30, 42, 6.5], [30, 2, 0]]) if (r) { g.beginPath(); g.arc(x, y, r, 0, 7); g.fillStyle = '#3c7a45'; g.fill(); g.strokeStyle = '#1f4427'; g.lineWidth = 1.5; g.stroke(); } }),
  bare: tile(28, g => { g.strokeStyle = 'rgba(120, 52, 40, .6)'; g.lineWidth = 2; for (const k of [-14, 0, 14, 28]) { g.beginPath(); g.moveTo(k, 28); g.lineTo(k + 28, 0); g.stroke(); } }),
  homes: tile(44, g => { g.fillStyle = 'rgba(214, 176, 128, .62)'; g.fillRect(0, 0, 44, 44); for (const [x, y, w, h] of [[5, 6, 15, 11], [27, 3, 11, 15], [7, 26, 11, 13], [25, 27, 15, 10]]) { g.fillStyle = '#b04a3f'; g.fillRect(x, y, w, h); g.strokeStyle = '#3b2420'; g.lineWidth = 1.5; g.strokeRect(x, y, w, h); g.beginPath(); if (w > h) { g.moveTo(x, y + h / 2); g.lineTo(x + w, y + h / 2); } else { g.moveTo(x + w / 2, y); g.lineTo(x + w / 2, y + h); } g.stroke(); } }),
  none: tile(22, g => { g.fillStyle = C.paper; g.fillRect(0, 0, 22, 22); g.strokeStyle = C.hatch; g.lineWidth = 1.3; for (const k of [-11, 0, 11, 22]) { g.beginPath(); g.moveTo(k, 22); g.lineTo(k + 22, 0); g.stroke(); } }),
};

/** ``paint(canvas, d, {seen, grid, names, under, land})`` draws the drawing (``land`` - plain ground instead of the hatching); ``stale(layer)`` says that a layer was changed. */
export function drawer(heat) {
  const kept = new Map(), at = (name, make) => { if (!kept.has(name)) kept.set(name, make()); return kept.get(name); };
  const spot = (d, name, value, ink) => at(`${name}${value}`, () => {
    const alpha = soft(d[name], value), [node, g] = canvasOf(FINE), img = g.createImageData(FINE, FINE);
    for (let k = 0; k < alpha.length; k++) if (alpha[k]) { img.data[k * 4] = ink[0]; img.data[k * 4 + 1] = ink[1]; img.data[k * 4 + 2] = ink[2]; img.data[k * 4 + 3] = alpha[k]; }
    g.putImageData(img, 0, 0); return node;
  });
  const relief = d => at('heights', () => {
    const rows = d.heights, [low, high] = d.scale, cell = d.size / SIDE, [node, g] = canvasOf(SIDE), img = g.createImageData(SIDE, SIDE), get = (i, j) => rows[Math.min(SIDE - 1, Math.max(0, j)) * SIDE + Math.min(SIDE - 1, Math.max(0, i))];
    let least = Infinity, most = -Infinity;
    for (let j = 0; j < SIDE; j++) for (let i = 0; i < SIDE; i++) {
      const h = rows[j * SIDE + i]; if (Number.isNaN(h)) continue;
      least = Math.min(least, h); most = Math.max(most, h);
      const or = v => (Number.isNaN(v) ? h : v), light = shadeOf((or(get(i + 1, j)) - or(get(i - 1, j))) / 2 / cell, (or(get(i, j + 1)) - or(get(i, j - 1))) / 2 / cell), ink = heat.rgb((h - low) / (high - low)), by = Math.min(.42, Math.abs(light) * .55);
      img.data.set([...ink.map(v => (light < 0 ? v * (1 - by) : v + (255 - v) * by)), 255], ((SIDE - 1 - j) * SIDE + i) * 4);
    }
    g.putImageData(img, 0, 0);
    const lines = new Path2D(), step = most > least ? stepOf(most - least, 14) : 0;
    if (step) for (const [, row] of levelLines(SIDE - 1, SIDE - 1, .5 / SIDE, .5 / SIDE, 1 / SIDE, (i, j) => { const h = rows[j * SIDE + i]; return Number.isNaN(h) ? null : h; }, step)) for (const [a, b, p, q] of row) { lines.moveTo(a, 1 - b); lines.lineTo(p, 1 - q); }
    return { node, lines };
  });

  return {
    stale(name) { for (const k of [...kept.keys()]) if (!name || k.startsWith(name)) kept.delete(k); },
    paint(canvas, d, { seen = {}, grid = 0, names = true, under = null, ratio = 1, land = false } = {}) {
      const g = canvas.getContext('2d'), n = canvas.width, k = n / d.size, put = ([u, v]) => [u * n, (1 - v) * n], shown = name => seen[name] !== false;
      g.save(); g.clearRect(0, 0, n, n); g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high';
      const pattern = (node, by = ratio / 2) => { const p = g.createPattern(node, 'repeat'); p.setTransform(new DOMMatrix().scale(by)); return p; };
      g.fillStyle = land ? C.land : pattern(TILES.none); g.fillRect(0, 0, n, n);
      if (shown('heights')) {
        const { node, lines } = relief(d);
        g.drawImage(node, 0, 0, n, n);
        g.save(); g.scale(n, n); g.strokeStyle = 'rgba(40, 28, 20, .3)'; g.lineWidth = ratio / n; g.stroke(lines); g.restore();
      }
      if (under?.image && under.by) { g.globalAlpha = under.by; g.drawImage(under.image, 0, 0, n, n); g.globalAlpha = 1; }
      const filled = (name, value, look) => {      // a spot in its own pattern
        const [node, pic] = canvasOf(n); pic.imageSmoothingEnabled = true; pic.drawImage(spot(d, name, value, [0, 0, 0]), 0, 0, n, n); pic.globalCompositeOperation = 'source-in'; pic.fillStyle = (() => { const p = pic.createPattern(look, 'repeat'); p.setTransform(new DOMMatrix().scale(ratio / 2)); return p; })(); pic.fillRect(0, 0, n, n); g.drawImage(node, 0, 0);
      };
      if (shown('woods')) { if (d.woods.includes(1)) filled('woods', 1, TILES.woods); if (d.woods.includes(2)) filled('woods', 2, TILES.bare); }
      if (shown('homes') && d.homes.includes(1)) filled('homes', 1, TILES.homes);
      if (shown('water') && d.water.includes(1)) { const node = spot(d, 'water', 1, C.water); g.save(); g.shadowColor = C.shore; g.shadowBlur = 3 * ratio; g.drawImage(node, 0, 0, n, n); g.drawImage(node, 0, 0, n, n); g.restore(); }
      if (shown('roads')) for (const [casing, kinds] of [[true, ['trail', 'side', 'main']], [false, ['trail', 'side', 'main']]]) for (const kind of kinds) for (const r of d.roads) {
        if (r.kind !== kind || r.points.length < 2) continue;
        g.beginPath(); r.points.forEach((p, i) => (i ? g.lineTo(...put(p)) : g.moveTo(...put(p)))); g.lineJoin = g.lineCap = 'round';
        const wide = Math.max({ main: 4.5, side: 3.5, trail: 2 }[kind] * ratio, WIDE[kind] * k);
        g.setLineDash(kind === 'trail' && !casing ? [wide * 2.2, wide * 1.8] : []); g.strokeStyle = casing ? C.case : C[kind === 'main' ? 'road' : kind]; g.lineWidth = casing ? wide + 2.5 * ratio : wide; g.stroke(); g.setLineDash([]);
      }
      if (grid) { g.strokeStyle = 'rgba(20, 26, 32, .28)'; g.lineWidth = ratio; g.beginPath(); for (let m = grid; m < d.size - .01; m += grid) { const x = Math.round(m * k) + .5; g.moveTo(x, 0); g.lineTo(x, n); g.moveTo(0, n - x); g.lineTo(n, n - x); } g.stroke(); }
      if (shown('places')) {
        g.textAlign = 'center'; g.textBaseline = 'middle'; g.font = `${12.5 * ratio}px ${getComputedStyle(document.body).fontFamily}`;
        for (const p of d.places) {
          const [x, y] = put(p.at); g.beginPath(); g.arc(x, y, 7 * ratio, 0, 7); g.fillStyle = MARK[p.kind]; g.fill(); g.strokeStyle = '#fff'; g.lineWidth = 2 * ratio; g.stroke();
          if (!names) continue;
          const words = names[p.kind] || p.kind, half = g.measureText(words).width / 2 + 7 * ratio, cx = Math.min(n - half - 3, Math.max(half + 3, x)), cy = y > 34 * ratio ? y - 20 * ratio : y + 20 * ratio;
          g.fillStyle = C.name; g.beginPath(); g.roundRect(cx - half, cy - 10 * ratio, half * 2, 20 * ratio, 5 * ratio); g.fill(); g.fillStyle = C.ink; g.fillText(words, cx, cy);
        }
      }
      g.restore();
    },
  };
}
