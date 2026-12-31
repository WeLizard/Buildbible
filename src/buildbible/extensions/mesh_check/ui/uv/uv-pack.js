// Упаковка островов в квадрат: чистый расчёт, без экрана (считается в отдельном потоке, проверяется в test_unfold.mjs).
//   Каждый остров — отпечаток на сетке с полем вокруг. Крупные ложатся первыми, мелкие заполняют просветы, в том числе внутри крупных.
//   Масштаб у всех один и подбирается: самый большой, при котором ещё помещается всё. Острова не делятся и не зеркалятся.
const box = (a) => { let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity; for (let i = 0; i < a.length; i += 2) { if (a[i] < x0) x0 = a[i]; if (a[i] > x1) x1 = a[i]; if (a[i + 1] < y0) y0 = a[i + 1]; if (a[i + 1] > y1) y1 = a[i + 1]; } return [x0, y0, x1, y1]; };
const turned = (a, angle) => { const c = Math.cos(angle), s = Math.sin(angle), out = new Float64Array(a.length); for (let i = 0; i < a.length; i += 2) { out[i] = a[i] * c - a[i + 1] * s; out[i + 1] = a[i] * s + a[i + 1] * c; } return out; };
const area = (a) => { let sum = 0; for (let i = 0; i < a.length; i += 6) sum += Math.abs((a[i + 2] - a[i]) * (a[i + 5] - a[i + 1]) - (a[i + 3] - a[i + 1]) * (a[i + 4] - a[i])) / 2; return sum; };

// поворот, при котором остров занимает самую тесную рамку: косо лежащая полоса съедает место впустую
function settle(a) {
  let best = 0, least = Infinity; const pts = hull(a); const try1 = (g) => { const [x0, y0, x1, y1] = box(turned(pts, g)), v = (x1 - x0) * (y1 - y0); if (v < least * 0.9999) { least = v; best = g; } };
  for (let i = 0; i < pts.length; i += 2) { const j = (i + 2) % pts.length; try1(-Math.atan2(pts[j + 1] - pts[i + 1], pts[j] - pts[i])); } return best;
}
export function hull(a) {
  const p = []; for (let i = 0; i < a.length; i += 2) p.push([a[i], a[i + 1]]); p.sort((q, r) => q[0] - r[0] || q[1] - r[1]); const half = (list) => { const h = []; for (const q of list) { while (h.length > 1 && (h.at(-1)[0] - h.at(-2)[0]) * (q[1] - h.at(-2)[1]) - (h.at(-1)[1] - h.at(-2)[1]) * (q[0] - h.at(-2)[0]) <= 0) h.pop(); h.push(q); } h.pop(); return h; };
  const all = [...half(p), ...half(p.reverse())]; return Float64Array.from((all.length ? all : [p[0]]).flat());
}

// отпечаток: для каждой строки сетки — занятые отрезки; треугольник заранее раздут на поле, поэтому между островами всегда остаётся зазор
function print(tri, k, pad) {
  const b = box(tri), ox = b[0] * k - pad, oy = b[1] * k - pad, w = Math.max(1, Math.ceil((b[2] - b[0]) * k + 2 * pad)), h = Math.max(1, Math.ceil((b[3] - b[1]) * k + 2 * pad)), words = (w + 31) >> 5, bits = new Uint32Array(words * h);
  for (let i = 0; i < tri.length; i += 6) {
    const X = [tri[i] * k - ox, tri[i + 2] * k - ox, tri[i + 4] * k - ox], Y = [tri[i + 1] * k - oy, tri[i + 3] * k - oy, tri[i + 5] * k - oy], y0 = Math.max(0, Math.floor(Math.min(...Y) - pad)), y1 = Math.min(h - 1, Math.floor(Math.max(...Y) + pad));
    for (let y = y0; y <= y1; y++) {
      const lo = y - pad, hi = y + 1 + pad; let a = Infinity, c = -Infinity; for (let e = 0; e < 3; e++) { const f = (e + 1) % 3; let ya = Y[e], yb = Y[f], xa = X[e], xb = X[f]; if (ya > yb) { [ya, yb] = [yb, ya]; [xa, xb] = [xb, xa]; } if (yb < lo || ya > hi) continue; const d = yb - ya, p = d > 1e-12 ? xa + (xb - xa) * Math.max(0, (lo - ya) / d) : xa, q = d > 1e-12 ? xa + (xb - xa) * Math.min(1, (hi - ya) / d) : xb; if (p < a) a = p; if (q < a) a = q; if (p > c) c = p; if (q > c) c = q; }
      if (c < a) continue; const x0 = Math.max(0, Math.floor(a - pad)), x1 = Math.min(w - 1, Math.floor(c + pad)), o = y * words; for (let q = x0 >> 5; q <= x1 >> 5; q++) { let m = 0xffffffff; if (q === x0 >> 5) m &= 0xffffffff << (x0 & 31); if (q === x1 >> 5) m &= 0xffffffff >>> (31 - (x1 & 31)); bits[o + q] |= m; }
    }
  }
  const runs = []; let cells = 0; for (let y = 0; y < h; y++) for (let x = 0; x < w;) { if (!(bits[y * words + (x >> 5)] >>> (x & 31) & 1)) { x++; continue; } const s = x; while (x < w && bits[y * words + (x >> 5)] >>> (x & 31) & 1) x++; runs.push([y, s, x - s]); cells += x - s; }
  return { w, h, runs, long: runs.slice().sort((p, q) => q[2] - p[2]), cells, ox: ox / k, oy: oy / k };
}

class Board {
  constructor(n) { this.n = n; this.words = (n + 31) >> 5; this.bits = new Uint32Array(this.words * n); this.gap = new Int32Array(n).fill(n); this.a = new Uint32Array(this.words + 1); this.b = new Uint32Array(this.words + 1); }
  // первое сверху место: для целой строки мест сразу, по 32 за шаг
  find(p, from, below) {
    const { n, words, bits, gap } = this, free = this.a, t = this.b; if (p.w > n || p.h > n) return null; const last = Math.min(n - p.h, below - p.h); let probe = p.long;
    next: for (let y = from; y <= last; y++) {
      for (let i = 0; i < Math.min(probe.length, 12); i++) if (gap[y + probe[i][0]] < probe[i][2]) continue next;
      free.fill(0); { const top = n - p.w; for (let q = 0; q <= top >> 5; q++) free[q] = q === top >> 5 ? 0xffffffff >>> (31 - (top & 31)) : 0xffffffff; }
      for (const [r, s, len] of probe) {
        const row = (y + r) * words; if (gap[y + r] === n) continue; if (gap[y + r] < len) continue next; for (let q = 0; q < words; q++) t[q] = bits[row + q]; t[words] = 0;
        for (let have = 1; have < len;) { const step = Math.min(have, len - have), w0 = step >> 5, c = step & 31; for (let q = 0; q < words; q++) { const u = q + w0 < words ? t[q + w0] : 0, v = q + w0 + 1 < words ? t[q + w0 + 1] : 0; t[q] |= c ? (u >>> c) | (v << (32 - c)) : u; } have += step; }
        const w0 = s >> 5, c = s & 31; let any = 0; for (let q = 0; q < words; q++) { const u = q + w0 < words ? t[q + w0] : 0, v = q + w0 + 1 < words ? t[q + w0 + 1] : 0; free[q] &= ~(c ? (u >>> c) | (v << (32 - c)) : u); any |= free[q]; } if (!any) continue next;
      }
      for (let q = 0; q < words; q++) if (free[q]) return { x: q * 32 + 31 - Math.clz32(free[q] & -free[q]), y };
    }
    return null;
  }
  put(p, x, y) {
    const { words, bits, n } = this; let at = -1; for (const [r, s, len] of p.runs) { const x0 = x + s, x1 = x0 + len - 1, o = (y + r) * words; for (let q = x0 >> 5; q <= x1 >> 5; q++) { let m = 0xffffffff; if (q === x0 >> 5) m &= 0xffffffff << (x0 & 31); if (q === x1 >> 5) m &= 0xffffffff >>> (31 - (x1 & 31)); bits[o + q] |= m; } }
    for (const [r] of p.runs) { if (r === at) continue; at = r; const o = (y + r) * words; let best = 0, run = 0; for (let q = 0; q < words; q++) { const w = bits[o + q]; if (w === 0) { run += 32; continue; } if (w === 0xffffffff) { if (run > best) best = run; run = 0; continue; } for (let b = 0; b < 32; b++) if (w >>> b & 1) { if (run > best) best = run; run = 0; } else run++; } this.gap[y + r] = Math.min(n, Math.max(best, run)); }
  }
}

function fit(shapes, order, n, k, pad) {      // все ли острова помещаются при масштабе k; места — в клетках сетки
  const board = new Board(n), places = new Array(shapes.length); let cells = 0, hint = 0, lately = Infinity;
  for (const i of order) {
    const s = shapes[i], prints = s.turns.map((t) => print(t, k, pad)); if (prints[0].cells < lately * 0.5) { hint = 0; lately = prints[0].cells; }      // для заметно меньших островов просветы ищутся заново сверху
    let best = null; const tiny = prints[0].w * prints[0].h <= 6; for (let r = 0; r < (tiny ? 1 : prints.length); r++) { const p = prints[r], at = board.find(p, Math.max(0, hint - p.h), best ? best.top : n + 1); if (at && (!best || at.y + p.h < best.top || (at.y + p.h === best.top && at.x < best.x))) best = { r, x: at.x, y: at.y, top: at.y + p.h, p }; }
    if (!best) return null; board.put(best.p, best.x, best.y); cells += best.p.cells; places[i] = { turn: best.r, x: best.x - best.p.ox * k, y: best.y - best.p.oy * k }; if (tiny) hint = Math.max(hint, best.y - 2);
    if (cells > n * n) return null;
  }
  return places;
}

// islands: [Float64Array — по 6 чисел на треугольник] в общем масштабе; size — сторона картинки в точках, pad — зазор в точках.
// → { scale, at: [{angle, x, y}] }: точка острова → поворот на angle, умножить на scale, прибавить (x, y); результат в 0…1
export function packIslands(islands, { size = 2048, pad = 4, grid = 512, fine = 1024, seconds = 4, say = null } = {}) {
  const stop = performance.now() + seconds * 1000;
  const live = islands.map((a) => (a.length && area(a) > 0 ? a : null)), shapes = live.map((a) => { if (!a) return null; const base = settle(a); return { tri: a, area: area(a), base }; });
  const some = shapes.map((s, i) => (s ? i : -1)).filter((i) => i >= 0), whole = some.reduce((s, i) => s + shapes[i].area, 0); if (!some.length) return { scale: 1, at: islands.map(() => ({ angle: 0, x: 0, y: 0 })) };
  { const big = some.slice().sort((a, b) => shapes[b].area - shapes[a].area).slice(0, 60); for (const i of some) { const s = shapes[i]; s.angles = (big.includes(i) ? [0, 2, 4, 6, 1, 3, 5, 7] : [0, 2, 4, 6]).map((q) => s.base + q * Math.PI / 4); s.turns = s.angles.map((g) => turned(s.tri, g)); } }      // крупные пробуют и косые повороты
  const span = (i) => { const b = box(shapes[i].turns[0]); return Math.max(b[2] - b[0], b[3] - b[1]); }, orders = [some.slice().sort((a, b) => shapes[b].area - shapes[a].area), some.slice().sort((a, b) => span(b) - span(a))];
  let best = null, step = 0; const attempt = (n, share, order) => { say?.(++step); const k = Math.sqrt(share / whole) * n, places = fit(shapes, order, n, k, pad / 2 * n / size); if (places && (!best || share > best.share)) best = { share, n, k, places, order }; return !!places; };
  for (const order of orders) {      // доля занятого: растёт, пока помещается; дальше — деление промежутка пополам
    let lo = 0, hi = 0.96, share = best ? best.share * 1.02 : 0.6; for (let i = 0; i < 9 && hi - lo > 0.008 && (!best || performance.now() < stop); i++) { if (attempt(grid, share, order)) lo = share; else hi = share; share = lo ? Math.min((lo + hi) / 2, lo * 1.12) : hi * 0.82; if (i === 0 && !lo && best) break; }
  }
  if (!best) throw Error('Острова не поместились в квадрат: уменьшите поле вокруг островов или возьмите картинку крупнее.');
  if (fine > grid) { const order = best.order; let lo = best.share, hi = 0.97, share = Math.min(0.96, lo * 1.05); for (let i = 0; i < 5 && hi - lo > 0.006 && performance.now() < stop; i++) { if (attempt(fine, share, order)) lo = share; else hi = share; share = (lo + Math.min(hi, lo * 1.1)) / 2; } }
  const { n, k, places } = best; return { share: best.share, scale: k / n, at: islands.map((_, i) => (places[i] ? { angle: shapes[i].angles[places[i].turn], x: places[i].x / n, y: places[i].y / n } : { angle: 0, x: 0, y: 0 })) };
}
