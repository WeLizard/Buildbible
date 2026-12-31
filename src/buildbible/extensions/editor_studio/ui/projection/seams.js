// Швы развёртки: чистые расчёты на сетке, без экрана (test_seams.mjs).
//   meshGraph      — сетка без дублей вершин: рёбра, изгиб на каждом ребре, соседи;
//   seamsFromUV    — швы, которые уже есть в развёртке: их видно и можно править до переразвёртки;
//   seamPath       — линия шва между точками: идёт по граням и складкам, за резкий поворот платит, поэтому не скачет «буквой П»;
//   straighten     — то же правило для готовых швов: рваная граница острова заменяется ровной;
//   mergeTree      — швы с нуля: порядок слияния граней в куски, по нему режет unfold.js;
//   cutToDisk      — надрез, без которого кусок не ляжет: рукав, кольцо, закрытая форма.
const DEG = Math.PI / 180;

class Heap {      // двоичная куча пар (цена, номер)
  constructor(cap = 1024) { this.k = new Float64Array(cap); this.v = new Int32Array(cap); this.n = 0; }
  push(k, v) {
    if (this.n === this.k.length) { const a = new Float64Array(this.n * 2), b = new Int32Array(this.n * 2); a.set(this.k); b.set(this.v); this.k = a; this.v = b; }
    let i = this.n++;
    while (i) { const p = (i - 1) >> 1; if (this.k[p] <= k) break; this.k[i] = this.k[p]; this.v[i] = this.v[p]; i = p; }
    this.k[i] = k; this.v[i] = v;
  }
  pop() {
    this.key = this.k[0]; const out = this.v[0], k = this.k[--this.n], v = this.v[this.n];
    for (let i = 0; ;) {
      let c = 2 * i + 1; if (c >= this.n) { this.k[i] = k; this.v[i] = v; break; }
      if (c + 1 < this.n && this.k[c + 1] < this.k[c]) c++;
      if (this.k[c] >= k) { this.k[i] = k; this.v[i] = v; break; }
      this.k[i] = this.k[c]; this.v[i] = this.v[c]; i = c;
    }
    return out;
  }
}
class Union {
  constructor(n) { this.p = new Int32Array(n); for (let i = 0; i < n; i++) this.p[i] = i; }
  find(i) { const p = this.p; while (p[i] !== i) { p[i] = p[p[i]]; i = p[i]; } return i; }
  join(a, b) { a = this.find(a); b = this.find(b); if (a !== b) this.p[b] = a; return a !== b; }
}

// ---------------------------------------------------------------- сетка
export function meshGraph(pos, index) {      // pos — вершины как в файле, index — углы треугольников
  const nf = index.length / 3, count = pos.length / 3;
  let lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < pos.length; i++) { const k = i % 3; if (pos[i] < lo[k]) lo[k] = pos[i]; if (pos[i] > hi[k]) hi[k] = pos[i]; }
  const size = Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1, step = size * 2e-6;
  // файл повторяет вершину на каждом шве: точки в одном месте — одна вершина
  const map = new Map(), vid = new Uint32Array(count), P = [];
  for (let i = 0; i < count; i++) {
    const x = Math.round((pos[i * 3] - lo[0]) / step), y = Math.round((pos[i * 3 + 1] - lo[1]) / step), z = Math.round((pos[i * 3 + 2] - lo[2]) / step), key = x + ',' + y + ',' + z;
    let v = map.get(key); if (v === undefined) { v = map.size; map.set(key, v); P.push(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]); } vid[i] = v;
  }
  const nv = map.size, F = new Uint32Array(nf * 3), flat = new Uint8Array(nf), N = new Float64Array(nf * 3), area = new Float64Array(nf);
  for (let f = 0; f < nf; f++) {
    const [a, b, c] = [0, 1, 2].map((k) => (F[f * 3 + k] = vid[index[f * 3 + k]]));
    const e1 = [0, 1, 2].map((k) => P[b * 3 + k] - P[a * 3 + k]), e2 = [0, 1, 2].map((k) => P[c * 3 + k] - P[a * 3 + k]);
    const n = [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0]], l = Math.hypot(...n);
    area[f] = l / 2; if (a === b || b === c || a === c || l < size * size * 1e-14) { flat[f] = 1; continue; }      // вырожденный треугольник соседей не судит
    for (let k = 0; k < 3; k++) N[f * 3 + k] = n[k] / l;
  }
  const em = new Map(), ev = [], ef = [], fe = new Int32Array(nf * 3), hard = [];
  for (let f = 0; f < nf; f++) for (let k = 0; k < 3; k++) {
    const a = F[f * 3 + k], b = F[f * 3 + (k + 1) % 3], key = a < b ? a * nv + b : b * nv + a;
    let e = em.get(key); if (e === undefined) { e = hard.length; em.set(key, e); ev.push(a, b); ef.push(-1, -1); hard.push(0); }
    fe[f * 3 + k] = e;
    if (a === b) hard[e] = 1; else if (ef[e * 2] < 0) ef[e * 2] = f; else if (ef[e * 2 + 1] < 0) ef[e * 2 + 1] = f; else hard[e] = 1;      // три грани на ребре: по нему можно только резать
  }
  const ne = hard.length, len = new Float64Array(ne), bend = new Float64Array(ne);
  let total = 0;
  for (let e = 0; e < ne; e++) {
    const a = ev[e * 2], b = ev[e * 2 + 1], d = [0, 1, 2].map((k) => P[b * 3 + k] - P[a * 3 + k]); len[e] = Math.hypot(...d); total += len[e];
    const f = ef[e * 2], g = ef[e * 2 + 1]; if (f < 0 || g < 0) { hard[e] = 1; continue; }      // край сетки — готовый шов
    if (flat[f] || flat[g]) continue;
    const n = [N[f * 3], N[f * 3 + 1], N[f * 3 + 2]], m = [N[g * 3], N[g * 3 + 1], N[g * 3 + 2]], c = Math.max(-1, Math.min(1, n[0] * m[0] + n[1] * m[1] + n[2] * m[2]));
    const o = [0, 1, 2].map((k) => F[g * 3 + k]).find((v) => v !== a && v !== b);      // угол соседней грани: ниже плоскости — выпуклое ребро, выше — складка внутрь
    const side = o === undefined ? 0 : [0, 1, 2].reduce((s, k) => s + (P[o * 3 + k] - P[a * 3 + k]) * n[k], 0);
    bend[e] = (side > 0 ? -1 : 1) * Math.acos(c);
  }
  const at = new Int32Array(nv + 1); for (let e = 0; e < ne; e++) { at[ev[e * 2] + 1]++; at[ev[e * 2 + 1] + 1]++; }
  for (let i = 0; i < nv; i++) at[i + 1] += at[i];
  const fill = at.slice(), ve = new Int32Array(ne * 2); for (let e = 0; e < ne; e++) { ve[fill[ev[e * 2]]++] = e; ve[fill[ev[e * 2 + 1]]++] = e; }
  return { nv, nf, ne, P: Float64Array.from(P), F, N, area, flat, vid, ev: Uint32Array.from(ev), ef: Int32Array.from(ef), fe, hard: Uint8Array.from(hard), len, bend, at, ve, mean: total / Math.max(ne, 1), size };
}

export function seamsFromUV(G, uv, index) {      // шов — ребро, у которого соседние грани лежат в развёртке в разных местах
  const seam = new Uint8Array(G.ne), at = new Float64Array(G.ne * 4), seen = new Uint8Array(G.ne);
  for (let f = 0; f < G.nf; f++) for (let k = 0; k < 3; k++) {
    const e = G.fe[f * 3 + k]; let i = index[f * 3 + k], j = index[f * 3 + (k + 1) % 3]; if (G.F[f * 3 + k] !== G.ev[e * 2]) [i, j] = [j, i];
    const q = [uv[i * 2], uv[i * 2 + 1], uv[j * 2], uv[j * 2 + 1]];
    if (!seen[e]) { seen[e] = 1; at.set(q, e * 4); } else if (q.some((v, n) => Math.abs(v - at[e * 4 + n]) > 1e-5)) seam[e] = 1;
  }
  for (let e = 0; e < G.ne; e++) if (G.hard[e]) seam[e] = 1;
  return seam;
}

export function islands(G, seam) {      // номер острова каждой грани
  const u = new Union(G.nf), id = new Int32Array(G.nf).fill(-1), root = new Map();
  for (let e = 0; e < G.ne; e++) if (!seam[e] && !G.hard[e]) u.join(G.ef[e * 2], G.ef[e * 2 + 1]);
  for (let f = 0; f < G.nf; f++) { const r = u.find(f); if (!root.has(r)) root.set(r, root.size); id[f] = root.get(r); }
  return { id, count: root.size };
}

// ---------------------------------------------------------------- цена ребра
// Дёшево резать по складке (там шва не видно), затем по острой грани, по границе цвета и там, куда не смотрят. Дорого — по гладкому на виду.
export function seamCost(G, { open = null, paint = null, prefer = null } = {}) {
  const c = new Float64Array(G.ne);
  for (let e = 0; e < G.ne; e++) {
    const s = Math.min(1, Math.max(0, (Math.abs(G.bend[e]) / DEG - 12) / 48)), sharp = G.bend[e] < 0 ? 0.88 * s : 0.75 * s;
    let k = 1 - sharp;
    if (paint) k *= 1 - 0.5 * paint[e];
    if (open) k *= 0.35 + 1.9 * open[e] ** 1.5;
    if (prefer && prefer[e]) k *= 0.6;
    c[e] = Math.max(G.len[e], G.mean * 0.02) * k;
  }
  return c;
}
const turnFee = (cos) => (1 - cos) * (1 - cos);      // 30° почти даром, 90° — единица, разворот — четыре
const fee = (G, e, d) => (G.len[e] + G.len[d]) / 2;      // штраф растёт вместе с рёбрами: «лесенка» из длинных рёбер заметнее, чем из коротких
const ease = (G, cost, e, d) => Math.min(1, Math.max(cost[e] / (G.len[e] || 1e-12), cost[d] / (G.len[d] || 1e-12)));      // острая грань поворачивает сама: штраф — за повороты на гладком
function direction(G, e, from) {      // единичный вектор ребра от вершины from
  const a = from, b = G.ev[e * 2] === from ? G.ev[e * 2 + 1] : G.ev[e * 2], l = G.len[e] || 1e-12;
  return [(G.P[b * 3] - G.P[a * 3]) / l, (G.P[b * 3 + 1] - G.P[a * 3 + 1]) / l, (G.P[b * 3 + 2] - G.P[a * 3 + 2]) / l];
}

// Самая дешёвая линия от вершины к вершине (или к любой из множества). Состояние поиска — ребро с направлением, а не вершина:
// только так видно, под каким углом линия повернула.
export function seamPath(G, cost, from, to, { turn = 1.6, only = null, startDir = null, limit = Infinity } = {}) {
  const goal = typeof to === 'number' ? (v) => v === to : (v) => to[v] === 1, best = new Map(), back = new Map(), done = new Set(), H = new Heap();
  if (typeof to === 'number' && from === to) return { edges: [], verts: [from], cost: 0 };
  const go = (v, prev, base) => {
    const dir = prev < 0 ? startDir : direction(G, prev >> 1, G.ev[(prev >> 1) * 2 + (prev & 1)]);
    for (let i = G.at[v]; i < G.at[v + 1]; i++) {
      const e = G.ve[i]; if (prev >= 0 && e === prev >> 1) continue; if (only && !only[e]) continue;
      const s = e * 2 + (G.ev[e * 2] === v ? 0 : 1); if (done.has(s)) continue;      // младший бит — из какого конца вышли
      let c = base + cost[e]; if (dir) { const d = direction(G, e, v); c += turn * (prev < 0 ? G.len[e] : fee(G, e, prev >> 1) * ease(G, cost, e, prev >> 1)) * turnFee(dir[0] * d[0] + dir[1] * d[1] + dir[2] * d[2]); }
      if (c < limit && c < (best.get(s) ?? Infinity)) { best.set(s, c); back.set(s, prev); H.push(c, s); }
    }
  };
  if (typeof from === 'number') go(from, -1, 0); else for (const v of from) go(v, -1, 0);      // начало тоже может быть любым из множества
  while (H.n) {
    const s = H.pop(); if (done.has(s)) continue; done.add(s);
    const v = G.ev[(s >> 1) * 2 + 1 - (s & 1)];
    if (goal(v)) {
      const edges = [], verts = [v]; let k = s; while (k >= 0) { edges.push(k >> 1); verts.push(G.ev[(k >> 1) * 2 + (k & 1)]); k = back.get(k); }
      return { edges: edges.reverse(), verts: verts.reverse(), cost: H.key };
    }
    go(v, s, best.get(s));
  }
  return null;
}
export function lineCost(G, cost, edges, verts, turn = 1.6) {      // цена готовой линии по тому же правилу
  let c = 0; for (const e of edges) c += cost[e];
  for (let i = 1; i < edges.length; i++) { const a = direction(G, edges[i - 1], verts[i - 1]), b = direction(G, edges[i], verts[i]); c += turn * fee(G, edges[i - 1], edges[i]) * ease(G, cost, edges[i - 1], edges[i]) * turnFee(a[0] * b[0] + a[1] * b[1] + a[2] * b[2]); }
  return c;
}

// Швы как линии: от развилки до развилки. Кольцо без развилок режется в самом остром изломе.
export function chains(G, seam) {
  const deg = new Uint8Array(G.nv), used = new Uint8Array(G.ne), out = [];
  for (let e = 0; e < G.ne; e++) if (seam[e]) { deg[G.ev[e * 2]]++; deg[G.ev[e * 2 + 1]]++; }
  const walk = (v, e) => {
    const edges = [], verts = [v];
    for (;;) {
      used[e] = 1; edges.push(e); v = G.ev[e * 2] === v ? G.ev[e * 2 + 1] : G.ev[e * 2]; verts.push(v);
      if (deg[v] !== 2 || v === verts[0]) break;
      let next = -1; for (let i = G.at[v]; i < G.at[v + 1]; i++) if (seam[G.ve[i]] && !used[G.ve[i]]) next = G.ve[i];
      if (next < 0) break; e = next;
    }
    return { edges, verts, loop: v === verts[0] };
  };
  for (let v = 0; v < G.nv; v++) if (deg[v] && deg[v] !== 2) for (let i = G.at[v]; i < G.at[v + 1]; i++) { const e = G.ve[i]; if (seam[e] && !used[e]) out.push(walk(v, e)); }
  for (let e = 0; e < G.ne; e++) if (seam[e] && !used[e]) out.push(walk(G.ev[e * 2], e));
  return out;
}

// Путь подешевле для одной готовой линии — в полосе шириной width рёбер вокруг неё. Концы остаются, чужие швы в полосу не входят.
// Возвращает новые рёбра или null, если ровнее не выходит.
export function better(G, seam, line, cost, { turn = 1.6, width = 3 } = {}) {
  if (line.edges.length < 3 || line.edges.every((e) => G.hard[e])) return null;
  const near = new Uint8Array(G.ne), busy = new Set(), own = new Set(line.edges), on = new Set(line.verts), ends = line.loop ? [line.verts[0], line.verts[line.verts.length >> 1]] : [line.verts[0], line.verts.at(-1)]; let ring = on;
  for (let r = 0; r < width; r++) { const next = new Set(); for (const v of ring) { if (busy.has(v)) continue; busy.add(v); for (let i = G.at[v]; i < G.at[v + 1]; i++) { const e = G.ve[i], w = G.ev[e * 2] === v ? G.ev[e * 2 + 1] : G.ev[e * 2]; near[e] = 1; next.add(w); } } ring = next; }
  const taken = new Set(); for (const v of busy) for (let i = G.at[v]; i < G.at[v + 1]; i++) { const e = G.ve[i]; if (seam[e] && !own.has(e)) { taken.add(G.ev[e * 2]); taken.add(G.ev[e * 2 + 1]); } }
  for (const v of ends) taken.delete(v);
  for (const v of taken) if (!on.has(v)) for (let i = G.at[v]; i < G.at[v + 1]; i++) near[G.ve[i]] = 0;
  const parts = line.loop ? [[0, line.verts.length >> 1], [line.verts.length >> 1, line.verts.length - 1]] : [[0, line.verts.length - 1]], fresh = []; let was = 0, now = 0;
  for (const [a, b] of parts) {
    const pe = line.edges.slice(a, b), pv = line.verts.slice(a, b + 1), old = lineCost(G, cost, pe, pv, turn), p = seamPath(G, cost, pv[0], pv.at(-1), { turn, only: near, limit: old * 1.0001 });
    was += old; if (!p) { now += old; fresh.push(...pe); } else { now += p.cost; fresh.push(...p.edges); for (const v of p.verts.slice(1, -1)) if (parts.length > 1 && a === 0) for (let i = G.at[v]; i < G.at[v + 1]; i++) near[G.ve[i]] = 0; }
  }
  return new Set(fresh).size !== fresh.length || now > was * 0.97 ? null : fresh;
}
export function redraw(G, seam, line, fresh) { for (const e of line.edges) if (!G.hard[e]) seam[e] = 0; for (const e of fresh) seam[e] = 1; }
// Выпрямить готовые швы: каждая линия по очереди, число островов остаётся.
export function straighten(G, seam, cost, { turn = 1.6, width = 3, rounds = 2, keep = null } = {}) {
  const cur = seam.slice();
  for (let round = 0; round < rounds; round++) {
    let moved = 0; for (const line of chains(G, cur)) { if (keep && line.edges.some((e) => keep[e])) continue; const fresh = better(G, cur, line, cost, { turn, width }); if (fresh) { redraw(G, cur, line, fresh); moved++; } }
    if (!moved) break;
  }
  return cur;
}

// Граница двух соседних кусков целиком: где между их серединами резать дешевле всего. Линия может уехать далеко — с гладкой панели на кант.
// Это минимальный разрез графа граней: истоки — дальние от общей границы грани одного куска, стоки — другого. Возвращает новый кусок для
// каждой грани (0 — первый, 1 — второй) или null, если дешевле не выходит.
export function recut(G, cost, A, B, { free = null, core = 0.5 } = {}) {      // free — рёбра, которые резать даром: чужие и человеческие швы
  const faces = [...A, ...B], n = faces.length, num = new Map(faces.map((f, i) => [f, i])), of = (i) => (i < A.length ? 0 : 1), head = new Int32Array(n + 2).fill(-1), to = [], next = [], cap = [], S = n, T = n + 1, link = (a, b, c, d) => { to.push(b); next.push(head[a]); cap.push(c); head[a] = to.length - 1; to.push(a); next.push(head[b]); cap.push(d); head[b] = to.length - 1; };
  const mid = (f, k) => (G.P[G.F[f * 3] * 3 + k] + G.P[G.F[f * 3 + 1] * 3 + k] + G.P[G.F[f * 3 + 2] * 3 + k]) / 3, near = Array.from({ length: n }, () => []), far = new Float64Array(n).fill(Infinity), H = new Heap(n + 8); let was = 0;
  for (let i = 0; i < n; i++) for (let k = 0; k < 3; k++) {
    const e = G.fe[faces[i] * 3 + k]; if (G.hard[e] || G.ef[e * 2] !== faces[i]) continue; const j = num.get(G.ef[e * 2 + 1]); if (j === undefined) continue; const c = free && free[e] ? 0 : cost[e]; link(i, j, c, c);
    if (of(i) !== of(j)) { was += c; for (const q of [i, j]) if (far[q] > 0) { far[q] = 0; H.push(0, q); } } else { const d = Math.hypot(mid(faces[i], 0) - mid(faces[j], 0), mid(faces[i], 1) - mid(faces[j], 1), mid(faces[i], 2) - mid(faces[j], 2)); near[i].push(j, d); near[j].push(i, d); }
  }
  if (!was) return null; const top = [0, 0]; while (H.n) { const i = H.pop(), d = H.key; if (d > far[i]) continue; top[of(i)] = Math.max(top[of(i)], d); for (let k = 0; k < near[i].length; k += 2) if (d + near[i][k + 1] < far[near[i][k]]) { far[near[i][k]] = d + near[i][k + 1]; H.push(d + near[i][k + 1], near[i][k]); } }
  if (!top[0] || !top[1]) return null; for (let i = 0; i < n; i++) if (far[i] >= core * top[of(i)]) { if (of(i)) link(i, T, 1e9, 0); else link(S, i, 1e9, 0); }
  const level = new Int32Array(n + 2), it = new Int32Array(n + 2), tiny = was * 1e-7; let flow = 0;
  for (;;) {      // алгоритм Диница: слои, затем проталкивание по слоям без рекурсии
    level.fill(-1); level[S] = 0; const q = [S]; for (let k = 0; k < q.length; k++) for (let e = head[q[k]]; e >= 0; e = next[e]) if (cap[e] > tiny && level[to[e]] < 0) { level[to[e]] = level[q[k]] + 1; q.push(to[e]); }
    if (level[T] < 0) break; it.set(head); const path = []; let v = S;
    for (;;) {
      if (v === T) { let f = Infinity, cut = 0; path.forEach((e, k) => { if (cap[e] < f) { f = cap[e]; cut = k; } }); for (const e of path) { cap[e] -= f; cap[e ^ 1] += f; } flow += f; if (flow > was * 0.9) return null; v = to[path[cut] ^ 1]; path.length = cut; continue; }
      let e = it[v]; while (e >= 0 && !(cap[e] > tiny && level[to[e]] === level[v] + 1)) e = next[e]; it[v] = e; if (e >= 0) { path.push(e); v = to[e]; continue; }
      if (v === S) break; level[v] = -1; v = to[path.pop() ^ 1];
    }
  }
  return new Map(faces.map((f, i) => [f, level[i] >= 0 ? 0 : 1]));
}

// Разрезы внутри острова: они только распарывают рукав или кольцо, поэтому концы у них свободны — оба могут ехать по краю.
// Каждый такой разрез ищет себе самое дешёвое место между теми же двумя краями: за спиной, по складке, прямо.
export function slide(G, seam, cost, { turn = 1.6, keep = null, passes = 6 } = {}) {
  const cur = seam.slice(), { id } = islands(G, cur), only = new Uint8Array(G.ne), goal = new Uint8Array(G.nv), still = new Set(), mine = (e, i) => (G.ef[e * 2] >= 0 && id[G.ef[e * 2]] === i) || (G.ef[e * 2 + 1] >= 0 && id[G.ef[e * 2 + 1]] === i);
  const inner = new Map(); for (let e = 0; e < G.ne; e++) if (!G.hard[e] && id[G.ef[e * 2]] === id[G.ef[e * 2 + 1]]) { const i = id[G.ef[e * 2]]; if (!inner.has(i)) inner.set(i, []); inner.get(i).push(e); }
  const rim = (from, i) => { const seen = new Set([from]), q = [from]; let edges = 0; while (q.length) { const v = q.pop(); for (let k = G.at[v]; k < G.at[v + 1]; k++) { const e = G.ve[k]; if (!(cur[e] || G.hard[e]) || !mine(e, i)) continue; edges++; const w = G.ev[e * 2] === v ? G.ev[e * 2 + 1] : G.ev[e * 2]; if (!seen.has(w)) { seen.add(w); q.push(w); } } } return edges ? seen : null; };
  for (let pass = 0; pass < passes; pass++) {
    const by = new Map(); for (const line of chains(G, cur)) { const e0 = line.edges[0]; if (line.loop || line.edges.some((e) => G.hard[e] || (keep && keep[e]) || id[G.ef[e * 2]] !== id[G.ef[e * 2 + 1]])) continue; const i = id[G.ef[e0 * 2]]; if (still.has(i)) continue; if (!by.has(i)) by.set(i, []); by.get(i).push({ ...line, cost: lineCost(G, cost, line.edges, line.verts, turn) }); }
    if (!by.size) break; let moved = 0;
    for (const [i, lines] of by) {
      let done = false; const edges = inner.get(i); for (const line of lines.sort((a, b) => b.cost - a.cost)) {
        for (const e of line.edges) cur[e] = 0; const a = rim(line.verts[0], i), b = a && !a.has(line.verts.at(-1)) ? rim(line.verts.at(-1), i) : null; let p = null;
        if (b) { for (const e of edges) only[e] = cur[e] ? 0 : 1; for (const v of b) goal[v] = 1; p = seamPath(G, cost, a, goal, { turn, only, limit: line.cost * 0.97 }); for (const v of b) goal[v] = 0; for (const e of edges) only[e] = 0; }
        for (const e of p ? p.edges : line.edges) cur[e] = 1; if (p) { done = true; moved++; break; }      // линии острова изменились: остальные пересчитываются в следующий проход
      }
      if (!done) still.add(i);
    }
    if (!moved) break;
  }
  return cur;
}

// ---------------------------------------------------------------- раскладка на плоскость: топология
export function split(G, seam) {      // вершины, разделённые швами: у каждого угла грани свой номер точки развёртки
  const u = new Union(G.nf * 3);
  for (let e = 0; e < G.ne; e++) {
    if (seam[e] || G.hard[e]) continue;
    const f = G.ef[e * 2], g = G.ef[e * 2 + 1];
    for (const v of [G.ev[e * 2], G.ev[e * 2 + 1]]) { const a = [0, 1, 2].find((k) => G.F[f * 3 + k] === v), b = [0, 1, 2].find((k) => G.F[g * 3 + k] === v); if (a !== undefined && b !== undefined) u.join(f * 3 + a, g * 3 + b); }
  }
  const num = new Map(), corner = new Uint32Array(G.nf * 3), vert = [];
  for (let c = 0; c < G.nf * 3; c++) { const r = u.find(c); let n = num.get(r); if (n === undefined) { n = num.size; num.set(r, n); vert.push(G.F[c]); } corner[c] = n; }
  return { corner, vert: Uint32Array.from(vert), count: num.size };
}
export function shape(G, seam) {      // для каждого острова: можно ли разложить (диск) и сколько в нём граней
  const { id, count } = islands(G, seam), { corner } = split(G, seam), chi = new Int32Array(count), faces = new Int32Array(count), area = new Float64Array(count), seenV = new Uint8Array(G.nf * 3), rim = new Float64Array(count);
  for (let f = 0; f < G.nf; f++) { const i = id[f]; chi[i]++; faces[i]++; area[i] += G.area[f]; for (let k = 0; k < 3; k++) { const c = corner[f * 3 + k]; if (!seenV[c]) { seenV[c] = 1; chi[i]++; } } }
  for (let f = 0; f < G.nf; f++) for (let k = 0; k < 3; k++) {      // шов — свой край у каждой грани; граней на ребре бывает и три
    const e = G.fe[f * 3 + k]; if (seam[e] || G.hard[e]) { chi[id[f]]--; rim[id[f]] += G.len[e]; } else if (G.ef[e * 2] === f) chi[id[f]]--;
  }
  return { id, count, chi, faces, area, rim, corner };
}

// Надрезать острова, которые не диск. Остаётся самое дешёвое дерево разреза, затем линии выпрямляются.
export function cutToDisk(G, seam, cost) {
  const out = seam.slice(), { id, count, chi, rim } = shape(G, out), bad = new Set(); for (let i = 0; i < count; i++) if (chi[i] !== 1) bad.add(i);
  if (!bad.size) return { seam: out, added: 0, left: 0 };
  const list = []; for (let e = 0; e < G.ne; e++) if (!out[e] && !G.hard[e] && bad.has(id[G.ef[e * 2]])) list.push(e);
  // закрытая форма: сначала шов от края до края самой длинной стороны
  for (const i of bad) if (rim[i] === 0) {
    const only = new Uint8Array(G.ne), inside = []; for (const e of list) if (id[G.ef[e * 2]] === i) { only[e] = 1; inside.push(e); }
    const far = (from) => { const d = new Map([[from, 0]]), q = [from]; let last = from; for (let k = 0; k < q.length; k++) { last = q[k]; for (let j = G.at[last]; j < G.at[last + 1]; j++) { const e = G.ve[j]; if (!only[e]) continue; const w = G.ev[e * 2] === last ? G.ev[e * 2 + 1] : G.ev[e * 2]; if (!d.has(w)) { d.set(w, 1); q.push(w); } } } return last; };
    const a = far(G.ev[inside[0] * 2]), b = far(a), p = seamPath(G, cost, a, b, { only }); if (p) for (const e of p.edges) out[e] = 1;
  }
  const u = new Union(G.nf), cand = new Uint8Array(G.ne);
  list.sort((a, b) => cost[b] - cost[a]);      // по дорогим рёбрам остров остаётся целым, дешёвые — кандидаты в разрез
  for (const e of list) if (!out[e] && !u.join(G.ef[e * 2], G.ef[e * 2 + 1])) cand[e] = 1;
  const deg = new Uint16Array(G.nv), bump = (e, d) => { deg[G.ev[e * 2]] += d; deg[G.ev[e * 2 + 1]] += d; };
  for (let e = 0; e < G.ne; e++) if (cand[e] || out[e] || G.hard[e]) bump(e, 1);
  const tips = list.filter((e) => cand[e]);
  for (let k = 0; k < tips.length; k++) {      // ветки, которые ни к чему не ведут, отпадают
    const e = tips[k]; if (!cand[e] || (deg[G.ev[e * 2]] > 1 && deg[G.ev[e * 2 + 1]] > 1)) continue;
    cand[e] = 0; bump(e, -1);
    for (const v of [G.ev[e * 2], G.ev[e * 2 + 1]]) if (deg[v] === 1) for (let i = G.at[v]; i < G.at[v + 1]; i++) if (cand[G.ve[i]]) tips.push(G.ve[i]);
  }
  let added = 0; for (const e of list) if (cand[e]) { out[e] = 1; added++; }
  // линии двигаются только внутри своего острова; остров, который от этого распался или перестал ложиться, получает прежние разрезы
  const a = shape(G, out), even = straighten(G, slide(G, out, cost, { keep: seam }), cost, { width: 6, keep: seam }), b = shape(G, even), first = new Int32Array(a.count).fill(-1), spoiled = new Set();
  for (let f = 0; f < G.nf; f++) { const i = a.id[f]; if (first[i] < 0) first[i] = b.id[f]; else if (first[i] !== b.id[f]) spoiled.add(i); } for (let i = 0; i < a.count; i++) if (a.chi[i] === 1 && b.chi[first[i]] !== 1) spoiled.add(i);
  if (spoiled.size) for (let e = 0; e < G.ne; e++) if (!G.hard[e] && spoiled.has(a.id[G.ef[e * 2]]) && a.id[G.ef[e * 2]] === a.id[G.ef[e * 2 + 1]]) even[e] = out[e];
  let left = 0; for (let i = 0; i < a.count; i++) if ((spoiled.has(i) ? a.chi[i] : b.chi[first[i]]) !== 1) left++; return { seam: even, added, left };
}

// ---------------------------------------------------------------- швы с нуля: дерево слияний
// Соседние куски сливаются от самых похожих к самым непохожим, пока оболочка не станет целой; порядок слияний — дерево, по которому
// unfold.js потом режет ровно столько, сколько нужно. Мера непохожести — разброс нормалей поперёк общей плоскости: у плоской детали,
// трубы и конуса он нулевой, у шара растёт. Острая грань и граница цвета слияние задерживают, поэтому швы ложатся на них.
export function mergeTree(G, { sharp = 1, paint = null, fixed = null, smooth = 4 } = {}) {
  const n = G.nf, S = new Float64Array(n * 10), rim = new Float64Array(n), near = Array.from({ length: n }, () => new Map());      // S: площадь, сумма нормалей, их произведения
  let N = G.N.slice(); const next = new Float64Array(n * 3);      // шум сетки не должен выглядеть формой: нормали усредняются по соседям, но не через грань
  for (let pass = 0; pass < smooth; pass++) {
    for (let f = 0; f < n; f++) {
      let x = N[f * 3], y = N[f * 3 + 1], z = N[f * 3 + 2];
      for (let k = 0; k < 3; k++) { const e = G.fe[f * 3 + k]; if (G.hard[e]) continue; const g = G.ef[e * 2] === f ? G.ef[e * 2 + 1] : G.ef[e * 2], b = G.bend[e] / (40 * DEG), w = Math.exp(-b * b); x += N[g * 3] * w; y += N[g * 3 + 1] * w; z += N[g * 3 + 2] * w; }
      const l = Math.hypot(x, y, z) || 1; next[f * 3] = x / l; next[f * 3 + 1] = y / l; next[f * 3 + 2] = z / l;
    }
    N = next.slice();
  }
  let whole = 0; for (let f = 0; f < n; f++) whole += G.area[f];
  for (let f = 0; f < n; f++) { const a = Math.max(G.area[f] / whole, 1e-12), x = N[f * 3], y = N[f * 3 + 1], z = N[f * 3 + 2]; S.set([a, a * x, a * y, a * z, a * x * x, a * y * y, a * z * z, a * x * y, a * x * z, a * y * z], f * 10); }
  const unit = Math.sqrt(whole), wall = (e) => { const s = Math.min(1, Math.max(0, (Math.abs(G.bend[e]) / DEG - 15) / 45)); return Math.max(s * s, paint ? 0.7 * paint[e] : 0); };
  for (let e = 0; e < G.ne; e++) {
    const f = G.ef[e * 2], g = G.ef[e * 2 + 1], l = G.len[e] / unit; if (f >= 0) rim[f] += l; if (g >= 0) rim[g] += l;
    if (G.hard[e] || (fixed && fixed[e])) continue; const m = Math.max(l, 1e-9), w = near[f].get(g) || [0, 0]; w[0] += m; w[1] += m * wall(e); near[f].set(g, w); near[g].set(f, w);
  }
  const spread = (s) => {      // наименьшее собственное число матрицы разброса нормалей
    const A = s[0], m = [s[1] / A, s[2] / A, s[3] / A], xx = s[4] / A - m[0] * m[0], yy = s[5] / A - m[1] * m[1], zz = s[6] / A - m[2] * m[2], xy = s[7] / A - m[0] * m[1], xz = s[8] / A - m[0] * m[2], yz = s[9] / A - m[1] * m[2];
    const q = (xx + yy + zz) / 3, p = Math.sqrt(Math.max(0, ((xx - q) ** 2 + (yy - q) ** 2 + (zz - q) ** 2 + 2 * (xy * xy + xz * xz + yz * yz)) / 6)); if (p < 1e-12) return Math.max(0, q);
    const [a, b, c, d, e, f] = [(xx - q) / p, (yy - q) / p, (zz - q) / p, xy / p, xz / p, yz / p], det = (a * (b * c - f * f) - d * (d * c - f * e) + e * (d * f - b * e)) / 2;
    return Math.max(0, q + 2 * p * Math.cos(Math.acos(Math.max(-1, Math.min(1, det))) / 3 + 2 * Math.PI / 3));
  };
  const sum = new Float64Array(10), node = new Int32Array(n), left = [], right = [], err = [], ver = new Int32Array(n), H = new Heap(n * 4), pairs = [];
  for (let i = 0; i < n; i++) node[i] = i;
  const offer = (a, b) => {
    const w = near[a].get(b); if (!w) return; for (let k = 0; k < 10; k++) sum[k] = S[a * 10 + k] + S[b * 10 + k];
    const s = spread(sum), p = rim[a] + rim[b] - 2 * w[0], less = Math.min(S[a * 10], S[b * 10]);
    // изрезанный кусок хуже круглого; крошка примыкает охотно, крупное с крупным — только если вместе ложится
    H.push((s * 40 + sharp * w[1] / w[0] + 0.02 * Math.min(20, p * p / sum[0] / 12.6)) * Math.sqrt(Math.sqrt(less) + 0.002), pairs.length / 4); pairs.push(a, b, ver[a], ver[b]);
  };
  for (let a = 0; a < n; a++) for (const b of near[a].keys()) if (a < b) offer(a, b);
  while (H.n) {
    const i = H.pop() * 4; let a = pairs[i], b = pairs[i + 1]; if (ver[a] !== pairs[i + 2] || ver[b] !== pairs[i + 3]) continue;
    if (near[a].size < near[b].size) [a, b] = [b, a];
    const w = near[a].get(b); rim[a] += rim[b] - 2 * w[0]; for (let k = 0; k < 10; k++) S[a * 10 + k] += S[b * 10 + k]; ver[a]++; ver[b] = -1;
    left.push(node[a]); right.push(node[b]); err.push(spread(S.subarray(a * 10, a * 10 + 10))); node[a] = n + left.length - 1;
    near[a].delete(b); near[b].delete(a);
    for (const [c, v] of near[b]) { near[c].delete(b); const t = near[a].get(c); if (t) { t[0] += v[0]; t[1] += v[1]; } else { near[a].set(c, v); near[c].set(a, v); } }
    near[b] = null; for (const c of near[a].keys()) offer(a, c);
  }
  const roots = []; for (let i = 0; i < n; i++) if (ver[i] >= 0) roots.push(node[i]);
  const faces = (id) => { const out = [], q = [id]; while (q.length) { const k = q.pop(); if (k < n) out.push(k); else q.push(left[k - n], right[k - n]); } return out; };
  return { roots, faces, kids: (id) => (id < n ? null : [left[id - n], right[id - n]]), spread: (id) => (id < n ? 0 : err[id - n]) };
}
// Круглое пополам: от двух граней, которые смотрят в самые разные стороны, растут две половины; дважды с уточнением направления.
export function halve(G, faces, fixed = null) {
  const inside = new Map(faces.map((f, i) => [f, i])), side = new Int8Array(faces.length), dot = (f, m) => G.N[f * 3] * m[0] + G.N[f * 3 + 1] * m[1] + G.N[f * 3 + 2] * m[2];
  const least = (m) => faces.reduce((best, f) => (!G.flat[f] && (best < 0 || dot(f, m) < dot(best, m)) ? f : best), -1), n = (f) => [G.N[f * 3], G.N[f * 3 + 1], G.N[f * 3 + 2]];
  const big = faces.reduce((a, f) => (G.area[f] > G.area[a] ? f : a), faces[0]); let a = least(n(big)); if (a < 0) return null; let b = least(n(a)), na = n(a), nb = n(b);
  if (a === b) b = faces.find((f) => f !== a);
  for (let round = 0; round < 4; round++) {
    side.fill(-1); const H = new Heap(faces.length + 4), way = [], add = (f, s, base, step) => { const i = inside.get(f); if (i === undefined || side[i] >= 0) return; H.push(base + G.area[f] * (1 - dot(f, s ? nb : na)) + step, way.length); way.push([i, s]); };
    add(a, 0, 0, 0); add(b, 1, 0, 0);
    while (H.n) { const [i, s] = way[H.pop()]; if (side[i] >= 0) continue; side[i] = s; const at = H.key, f = faces[i]; for (let k = 0; k < 3; k++) { const e = G.fe[f * 3 + k]; if (!G.hard[e] && !(fixed && fixed[e])) add(G.ef[e * 2] === f ? G.ef[e * 2 + 1] : G.ef[e * 2], s, at, G.area[f] * 0.05); } }
    const sum = [[0, 0, 0], [0, 0, 0]]; faces.forEach((f, i) => { if (side[i] >= 0) for (let k = 0; k < 3; k++) sum[side[i]][k] += G.N[f * 3 + k] * G.area[f]; });
    [na, nb] = sum.map((v) => { const l = Math.hypot(...v) || 1; return v.map((x) => x / l); }); const top = (s, m) => faces.reduce((best, f, i) => (side[i] === s && (best < 0 || dot(f, m) > dot(best, m)) ? f : best), -1), p = top(0, na), q = top(1, nb); if (p < 0 || q < 0) break; a = p; b = q;
  }
  const out = [faces.filter((_, i) => side[i] !== 1), faces.filter((_, i) => side[i] === 1)]; return out[0].length && out[1].length ? out : null;
}
export function seamsFromLabels(G, id, fixed = null) {      // шов — граница между гранями с разными номерами
  const seam = new Uint8Array(G.ne); for (let e = 0; e < G.ne; e++) if (G.hard[e] || (fixed && fixed[e]) || id[G.ef[e * 2]] !== id[G.ef[e * 2 + 1]]) seam[e] = 1;
  return seam;
}

// Пришить крошки готовой развёртки к соседям: остальные швы человека остаются на месте.
export function sewSmall(G, seam, { faces = 24, area = 0.0004 } = {}) {
  const out = seam.slice(); let whole = 0, sewn = 0; for (let f = 0; f < G.nf; f++) whole += G.area[f];
  for (let round = 0; round < 6; round++) {
    const s = shape(G, out), touch = new Map(); let done = 0;
    for (let e = 0; e < G.ne; e++) { if (!out[e] || G.hard[e]) continue; const a = s.id[G.ef[e * 2]], b = s.id[G.ef[e * 2 + 1]]; if (a === b) continue; const w = G.len[e] * (1 - 0.8 * Math.min(1, Math.abs(G.bend[e]) / (60 * DEG))) + 1e-12; for (const [x, y] of [[a, b], [b, a]]) { if (s.faces[x] >= faces && s.area[x] >= area * whole) continue; if (!touch.has(x)) touch.set(x, new Map()); const m = touch.get(x); m.set(y, (m.get(y) || 0) + w); } }
    const into = new Map(), moved = new Set();
    for (const [x, m] of [...touch].sort((p, q) => s.area[p[0]] - s.area[q[0]])) { if (moved.has(x)) continue; let y = -1, top = 0; for (const [k, w] of m) if (w > top && !into.has(k)) { top = w; y = k; } if (y >= 0) { into.set(x, y); moved.add(y); } }
    for (let e = 0; e < G.ne; e++) if (out[e] && !G.hard[e]) { const a = s.id[G.ef[e * 2]], b = s.id[G.ef[e * 2 + 1]]; if (a !== b && (into.get(a) === b || into.get(b) === a)) { out[e] = 0; done = 1; } }
    sewn += into.size; if (!done) break;
  }
  return { seam: out, sewn };
}

// Ближайшая линия шва к ребру: щелчок убирает её целиком, а не по одному ребру.
export function chainAt(G, seam, e) { return seam[e] ? chains(G, seam).find((c) => c.edges.includes(e)) || null : null; }
