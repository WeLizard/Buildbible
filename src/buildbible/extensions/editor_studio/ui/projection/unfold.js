// Развёртка от швов до готовой раскладки. Экрана здесь нет: сервер вызывается через переданные функции (test_unfold.mjs).
//   layout     — острова по швам ложатся на плоскость, у каждого острова честный замер: растяжение, вывороты, наложение;
//   findSeams  — швы с нуля или поверх заданных: режется только тот кусок, который не лёг;
//   measure    — оценка любой развёртки одной меркой, чтобы способы сравнивались честно.
import { mergeTree, halve, seamsFromLabels, islands, shape, split, straighten, cutToDisk, chains, better, redraw, recut } from './seams.js';
import { hull } from './uv-pack.js';
import { inside } from './uv-measure.js';

const DEG = Math.PI / 180;

// ---------------------------------------------------------------- раскладка островов на плоскость
function pack(points, faces, quick) {
  const out = new ArrayBuffer(12 + points.length * 4 + faces.length * 4); new Uint32Array(out, 0, 3).set([points.length / 3, faces.length / 3, quick ? 1 : 0]);
  new Float32Array(out, 12, points.length).set(points); new Uint32Array(out, 12 + points.length * 4, faces.length).set(faces); return out;
}
function unpack(buffer, n, m) {
  const head = new Uint32Array(buffer, 0, 1)[0], report = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, head))); let o = 4 + head;
  const uv = new Float32Array(buffer, o, n * 2); o += n * 8; const stretch = new Float32Array(buffer, o, m * 2); o += m * 8; return { uv, stretch, chart: new Uint32Array(buffer, o, m), report };
}
// pick — номера граней, которые раскладываем (все, если не задано). flatten — обмен с uv_flatten.py. quick — проба: мелкие вывороты
// ещё не выправлены, их доля площади — flipArea.
// Доля острова, которая легла сама на себя: по точкам строго внутри граней, поэтому общее ребро соседей не считается.
function lap(corners) {      // corners — по 6 чисел на грань
  const n = corners.length / 6, N = Math.round(Math.min(512, Math.max(48, 24 * Math.sqrt(n)))); let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity; for (let i = 0; i < corners.length; i += 2) { if (corners[i] < x0) x0 = corners[i]; if (corners[i] > x1) x1 = corners[i]; if (corners[i + 1] < y0) y0 = corners[i + 1]; if (corners[i + 1] > y1) y1 = corners[i + 1]; }
  const k = 1 / (Math.max(x1 - x0, y1 - y0) || 1), seen = new Uint8Array(N * N); let fill = 0, twice = 0; const hit = (p) => { if (!seen[p]) { seen[p] = 1; fill++; } else if (seen[p] === 1) { seen[p] = 2; twice++; } }, q = (i, a) => (corners[i] - a) * k;
  for (let i = 0; i < corners.length; i += 6) inside(q(i, x0), q(i + 1, y0), q(i + 2, x0), q(i + 3, y0), q(i + 4, x0), q(i + 5, y0), N, hit); return fill ? twice / fill : 0;
}
export async function layout(G, seam, flatten, { pick = null, quick = false } = {}) {
  const { corner, vert } = split(G, seam), list = pick || Uint32Array.from({ length: G.nf }, (_, i) => i), num = new Int32Array(vert.length).fill(-1), points = [], faces = new Uint32Array(list.length * 3);
  const used = [];
  for (let i = 0; i < list.length; i++) for (let k = 0; k < 3; k++) {
    const c = corner[list[i] * 3 + k]; if (num[c] < 0) { num[c] = used.length; used.push(c); const v = vert[c]; points.push(G.P[v * 3], G.P[v * 3 + 1], G.P[v * 3 + 2]); } faces[i * 3 + k] = num[c];
  }
  const r = unpack(await flatten(pack(points, faces, quick)), used.length, list.length), n = r.report.charts, area = new Float64Array(n), rows = Array.from({ length: n }, () => []), flips = new Int32Array(n), turned = new Float64Array(n);
  for (let i = 0; i < list.length; i++) {
    const f = list[i], c = r.chart[i], hi = r.stretch[i * 2], lo = r.stretch[i * 2 + 1], p = [0, 1, 2].map((k) => faces[i * 3 + k] * 2), u = r.uv;
    area[c] += G.area[f]; if (G.flat[f]) continue; rows[c].push([Math.max(hi, 1 / Math.max(lo, 1e-6)), G.area[f]]);
    if ((u[p[1]] - u[p[0]]) * (u[p[2] + 1] - u[p[0] + 1]) - (u[p[1] + 1] - u[p[0] + 1]) * (u[p[2]] - u[p[0]]) <= 0) { flips[c]++; turned[c] += G.area[f]; }
  }
  const stretch = rows.map((row, c) => { row.sort((a, b) => a[0] - b[0]); let sum = 0; for (const [s, a] of row) if ((sum += a) >= 0.95 * area[c]) return s; return 1; });
  // «растопыренный» остров с пустотами ложится, но место на картинке пропадает: во сколько раз его оболочка больше него самого
  let whole = 0; for (let f = 0; f < G.nf; f++) whole += G.area[f]; const loose = new Float64Array(n).fill(1), overlap = new Float64Array(n), pts = Array.from({ length: n }, () => []);
  for (let i = 0; i < list.length; i++) for (let k = 0; k < 3; k++) { const p = faces[i * 3 + k] * 2; pts[r.chart[i]].push(r.uv[p], r.uv[p + 1]); }
  pts.forEach((l, c) => { if (l.length > 6) overlap[c] = lap(l); if (area[c] > 0.02 * whole) { let own = 0; for (let i = 0; i < l.length; i += 6) own += Math.abs((l[i + 2] - l[i]) * (l[i + 5] - l[i + 1]) - (l[i + 3] - l[i + 1]) * (l[i + 4] - l[i])) / 2; const h = hull(l); let all = 0; for (let i = 0; i < h.length; i += 2) { const j = (i + 2) % h.length; all += h[i] * h[j + 1] - h[j] * h[i + 1]; } loose[c] = Math.abs(all) / 2 / (own || 1); } });
  return { uv: r.uv, faces, list, chart: r.chart, triangles: r.stretch, points: Uint32Array.from(used), vert, charts: Array.from({ length: n }, (_, c) => ({ area: area[c], stretch: stretch[c], overlap: overlap[c], flips: flips[c], flipArea: turned[c] / (area[c] || 1), loose: loose[c] })) };
}
// Окончательная раскладка точнее пробы, но изредка точность оборачивается складкой: у каждого острова берётся тот вариант, который лёг.
export async function settleLayout(G, seam, flatten, limit = 1.4) {
  const [quick, full] = await Promise.all([layout(G, seam, flatten, { quick: true }), layout(G, seam, flatten)]), fee = (c) => c.stretch + c.overlap * 40 + c.flipArea * 40, back = new Set(); full.charts.forEach((c, i) => { if (!lies(c, limit) && fee(quick.charts[i]) < fee(c)) back.add(i); });
  if (back.size) { for (let i = 0; i < full.list.length; i++) if (back.has(full.chart[i])) for (let k = 0; k < 3; k++) { const p = full.faces[i * 3 + k] * 2; full.uv[p] = quick.uv[p]; full.uv[p + 1] = quick.uv[p + 1]; } for (const i of back) full.charts[i] = quick.charts[i]; }
  return full;
}
export const lies = (c, limit) => c.stretch <= limit && c.overlap <= 0.0005 && c.flipArea <= 0.004 && c.loose <= 2.1;

// ---------------------------------------------------------------- поиск швов
// limit — насколько кусок может растянуться (у 95 % площади). fixed — швы человека: они остаются, новые добавляются только там,
// где кусок между ними не ложится; picky: false — не резать лишнего даже по острой грани. start — готовые швы как отправная точка: их можно и убрать, и подвинуть. Порядок: дерево слияний сверху вниз → склейка соседей, которые ложатся вместе → ровные линии.
export async function findSeams(G, cost, flatten, { limit = 1.25, paint = null, fixed = null, start = null, glue = true, picky = true, say = null } = {}) {
  const T = mergeTree(G, { paint, fixed }), label = new Int32Array(G.nf).fill(-1), sizeOf = (list) => list.reduce((s, f) => s + G.area[f], 0); let open = T.roots.map((id) => ({ id, faces: T.faces(id) })), next = 0;
  if (start) { const list = []; islands(G, start).id.forEach((l, f) => (list[l] ||= []).push(f)); open = list.map((faces) => ({ id: null, faces })); }      // не с нуля, а от готовых островов
  const cutInTwo = ({ id, faces }) => {      // по дереву, если обе части заметные; дерево отщипывает крошки — тогда на две половины по направлению
    const kids = id === null ? null : T.kids(id); if (kids) { const parts = kids.map((k) => ({ id: k, faces: T.faces(k) })), [a, b] = parts.map((p) => sizeOf(p.faces)); if (Math.min(a, b) > 0.12 * (a + b)) return parts; }
    const two = halve(G, faces, fixed); return two ? two.map((list) => ({ id: null, faces: list })) : null;
  };
  // разрезы внутри куска, с которыми он лёг: в итог идут именно они, а не найденные заново
  const frozen = new Uint8Array(G.ne), now = () => { const s = seamsFromLabels(G, label, fixed); for (let e = 0; e < G.ne; e++) if (frozen[e]) s[e] = 1; return s; };
  const inside = (faces, fn) => { for (const f of faces) for (let k = 0; k < 3; k++) { const e = G.fe[f * 3 + k]; if (!G.hard[e] && !(fixed && fixed[e]) && label[G.ef[e * 2]] === label[G.ef[e * 2 + 1]]) fn(e); } };
  // По острой грани и по границе рисунка резать даром, поэтому ради неё рисунок тянуть не стоит: чем острее граница, тем меньше разрешено.
  const edge = (e) => { const s = Math.min(1, Math.max(0, (Math.abs(G.bend[e]) / DEG - 15) / 45)); return Math.max(s * s, paint ? 0.7 * paint[e] : 0); }, allowed = (sharp) => (picky ? 1 + (limit - 1) * (1 - 0.7 * sharp) : limit);
  const border = (faces) => { const inner = new Set(faces); let len = 0, sharp = 0; for (const f of faces) for (let k = 0; k < 3; k++) { const e = G.fe[f * 3 + k]; if (G.hard[e] || (fixed && fixed[e])) continue; const g = G.ef[e * 2] === f ? G.ef[e * 2 + 1] : G.ef[e * 2]; if (inner.has(g) || !here.has(g)) continue; len += G.len[e]; sharp += G.len[e] * edge(e); } return len ? sharp / len : 0; }; let here = null;
  const test = async (list, id, limits = null) => {      // какие из кусков list ложатся; куски — массивы граней, их номера уже стоят в label. Грани идут по номерам, как в итоговой раскладке: от порядка зависит, как ляжет кусок
    const cut = cutToDisk(G, now(), cost), pick = Uint32Array.from(list.flat()).sort(), lay = await layout(G, cut.seam, flatten, { pick, quick: true }), at = new Map(), out = new Map();
    for (let i = 0; i < pick.length; i++) at.set(lay.chart[i], label[pick[i]]);
    const top = limits && new Map(id.map((l, i) => [l, limits[i]])); for (const [c, l] of at) out.set(l, lies(lay.charts[c], top ? top.get(l) : limit) && out.get(l) !== false);
    return id.map((l, i) => { const fine = out.get(l) === true; if (fine) inside(list[i], (e) => { frozen[e] = cut.seam[e]; }); return fine; });
  };
  for (let round = 0; open.length && round < 30; round++) {
    open = open.flatMap((p) => (p.id !== null && T.spread(p.id) > 0.12 && cutInTwo(p)) || [p]);      // явно круглое — сразу пополам, без пробы
    const ids = open.map(() => next++); open.forEach((p, i) => { for (const f of p.faces) label[f] = ids[i]; });
    const real = open.map((_, i) => i).filter((i) => open[i].faces.length > 1), halves = real.map((i) => cutInTwo(open[i])), limits = glue ? halves.map((h, k) => { if (!h) return limit; here = new Set(open[real[k]].faces); return allowed(border(h[0].faces)); }) : null;
    const fine = real.length ? await test(real.map((i) => open[i].faces), real.map((i) => ids[i]), limits) : [];
    open = real.flatMap((_, k) => (fine[k] ? [] : halves[k] || [])); say?.(`Режу то, что не ложится: осталось ${open.length}`);
  }
  if (glue) {
    const tried = new Set(), alone = new Set(); let whole = 0; for (let f = 0; f < G.nf; f++) whole += G.area[f];
    for (let round = 0; round < 20; round++) {
      const pair = new Map(), rim = new Map(), size = new Map(), key = (a, b) => (a < b ? a + ':' + b : b + ':' + a);
      for (let f = 0; f < G.nf; f++) size.set(label[f], (size.get(label[f]) || 0) + G.area[f]);
      for (let e = 0; e < G.ne; e++) {
        const f = G.ef[e * 2], g = G.ef[e * 2 + 1], a = f < 0 ? -1 : label[f], b = g < 0 ? -1 : label[g]; if (a === b) continue; for (const x of [a, b]) rim.set(x, (rim.get(x) || 0) + G.len[e]);
        if (G.hard[e] || (fixed && fixed[e])) continue; const k = key(a, b), w = pair.get(k) || [a, b, 0, 0], sharp = edge(e); w[2] += G.len[e]; w[3] += G.len[e] * sharp; pair.set(k, w);
      }
      const order = [...pair].filter(([k]) => !tried.has(k)).map(([k, [a, b, l, w]]) => { if (size.get(a) > size.get(b)) [a, b] = [b, a]; return { k, a, b, share: l / rim.get(a), soft: 1 - w / l, small: size.get(a) / whole }; })      // a — меньший
        .filter((p) => p.share > 0.08).sort((p, q) => q.share * (0.3 + q.soft) - p.share * (0.3 + p.soft));
      // крупные куски пробуются парами; крошки садятся на соседа сразу все. Не легла вся пачка — дальше каждая пробуется сама
      const into = new Map(), closed = new Set(), groups = new Map();
      for (const p of order) {
        if (into.has(p.a) || into.has(p.b) || groups.has(p.a) || closed.has(p.b) || closed.has(p.a)) continue; const solo = p.small >= 0.0006 || alone.has(p.k); if (solo && groups.has(p.b)) continue;
        into.set(p.a, p.b); if (!groups.has(p.b)) groups.set(p.b, []); groups.get(p.b).push(p); if (solo) closed.add(p.b);
      }
      if (!groups.size) break;
      const back = label.slice(), had = frozen.slice(), lists = new Map([...groups.keys()].map((l) => [l, []])); for (let f = 0; f < G.nf; f++) { const l = into.get(label[f]) ?? label[f]; if (lists.has(l)) { label[f] = l; lists.get(l).push(f); } }
      for (const l of lists.values()) inside(l, (e) => { frozen[e] = 0; });
      const roots = [...groups.keys()], fine = await test(roots.map((l) => lists.get(l)), roots, roots.map((l) => Math.min(...groups.get(l).map((p) => (p.small < 0.0006 ? limit : allowed(1 - p.soft)))))), grown = new Set();
      roots.forEach((l, i) => { if (fine[i]) { grown.add(l); return; } const g = groups.get(l); for (const p of g) (g.length > 1 ? alone : tried).add(p.k); for (const f of lists.get(l)) label[f] = back[f]; inside(lists.get(l), (e) => { frozen[e] = had[e]; }); });
      for (const k of [...tried]) if (k.split(':').some((l) => grown.has(+l))) tried.delete(k);      // кусок вырос — соседи пробуются заново
      say?.(`Склеиваю то, что ложится вместе: ${size.size}`); if (!grown.size && !order.some((p) => !tried.has(p.k))) break;
    }
  }
  if (glue) {      // границы переезжают туда, где резать дешевле: с гладкой панели на её край. Оба куска после этого должны лечь
    const tried = new Set(); let whole = 0; for (let f = 0; f < G.nf; f++) whole += G.area[f];
    for (let round = 0; round < 12; round++) {
      const lists = new Map(), pair = new Map(); for (let f = 0; f < G.nf; f++) { if (!lists.has(label[f])) lists.set(label[f], []); lists.get(label[f]).push(f); }
      for (let e = 0; e < G.ne; e++) { if (G.hard[e] || (fixed && fixed[e])) continue; const a = label[G.ef[e * 2]], b = label[G.ef[e * 2 + 1]]; if (a === b) continue; const k = a < b ? a + ':' + b : b + ':' + a, w = pair.get(k) || [Math.min(a, b), Math.max(a, b), 0, 0]; w[2] += cost[e]; w[3] += G.len[e] * (1 - edge(e)); pair.set(k, w); }
      const big = (l) => sizeOf(lists.get(l)) > 0.0006 * whole, busy = new Set(), moves = [];
      for (const [k, [a, b]] of [...pair].filter(([k, w]) => !tried.has(k) && w[3] > 0.02 * Math.sqrt(whole)).sort((x, y) => y[1][3] - x[1][3])) {
        if (busy.has(a) || busy.has(b)) continue; if (!big(a) || !big(b)) { tried.add(k); continue; } tried.add(k); const map = recut(G, cost, lists.get(a), lists.get(b), { free: fixed }); if (!map) continue;
        busy.add(a); busy.add(b); moves.push({ a, b, map });
      }
      if (!moves.length) break; say?.(`Двигаю границы кусков: ${moves.length}`);
      const back = label.slice(), had = frozen.slice(); for (const m of moves) for (const [f, side] of m.map) label[f] = side ? m.b : m.a;
      const roots = moves.flatMap((m) => [m.a, m.b]), after = new Map(roots.map((l) => [l, []])); for (let f = 0; f < G.nf; f++) after.get(label[f])?.push(f);
      for (const l of roots) inside([...lists.get(l), ...after.get(l)], (e) => { frozen[e] = 0; });
      const count = islands(G, seamsFromLabels(G, label, fixed)), one = (list) => list.length > 0 && list.every((f) => count.id[f] === count.id[list[0]]);
      const fine = await test(roots.map((l) => after.get(l)), roots); moves.forEach((m, i) => {
        const good = fine[i * 2] && fine[i * 2 + 1] && one(after.get(m.a)) && one(after.get(m.b)); if (good) { for (const k of [...tried]) if (k.split(':').some((l) => +l === m.a || +l === m.b) && k !== m.a + ':' + m.b) tried.delete(k); return; }
        for (const f of m.map.keys()) label[f] = back[f]; for (const f of m.map.keys()) for (let k = 0; k < 3; k++) { const e = G.fe[f * 3 + k]; frozen[e] = had[e]; }
      });
    }
  }
  const raw = cutToDisk(G, now(), cost).seam; if (!glue) return raw;
  // ровная граница чуть меняет куски. Кто после неё перестал ложиться, получает свою прежнюю границу обратно; что не легло и так — дорезается
  const keep = fixed ? fixed.slice() : new Uint8Array(G.ne), count = islands(G, raw).count; let best = raw;
  for (let round = 0; round < 4; round++) {
    say?.('Выпрямляю линии'); const even = straighten(G, raw, cost, { keep }), lay = await layout(G, even, flatten, { quick: true }), bad = new Set(); lay.charts.forEach((c, i) => { if (!lies(c, limit * 1.1)) bad.add(i); });
    if (islands(G, even).count <= count) best = even; if (!bad.size) break;
    const near = new Set(); for (let i = 0; i < lay.list.length; i++) if (bad.has(lay.chart[i])) near.add(label[lay.list[i]]);
    let more = 0; for (let e = 0; e < G.ne; e++) if (raw[e] && !keep[e] && !G.hard[e] && (near.has(label[G.ef[e * 2]]) || near.has(label[G.ef[e * 2 + 1]]))) { keep[e] = 1; more++; }
    if (!more) break;
  }
  best = await smoothLines(G, best, cost, flatten, limit * 1.1, fixed, say);
  return findSeams(G, cost, flatten, { limit: limit * 1.1, fixed: best, start: best, glue: false, say });      // контроль: режется только то, что и правда не легло
}

// Линии, которые общий проход не тронул: каждая пробуется отдельно и остаётся ровной, если куски по обе стороны от неё ложатся.
// За один заход проверяются линии, у которых нет общих кусков.
async function smoothLines(G, seam, cost, flatten, limit, fixed, say) {
  const cur = seam.slice(), tried = new Set();
  for (let round = 0; round < 12; round++) {
    const { id } = islands(G, cur), busy = new Set(), sides = (edges) => { const s = new Set(); for (const e of edges) for (let k = 0; k < 2; k++) { const f = G.ef[e * 2 + k]; if (f >= 0) s.add(f); } return [...s]; }, list = [];
    for (const line of chains(G, cur)) {
      const key = line.edges[0] + ':' + line.edges.at(-1) + ':' + line.edges.length; if (tried.has(key) || (fixed && line.edges.some((e) => fixed[e]))) continue; const near = [...new Set(sides(line.edges).map((f) => id[f]))]; if (near.some((i) => busy.has(i))) continue;
      const fresh = better(G, cur, line, cost, { width: 5 }); tried.add(key); if (!fresh) continue; for (const i of near) busy.add(i); list.push({ line, fresh, near });
    }
    if (!list.length) break; say?.(`Выпрямляю линии: ещё ${list.length}`);
    const next = cur.slice(); for (const m of list) redraw(G, next, m.line, m.fresh); const s = shape(G, next), pick = []; for (let f = 0; f < G.nf; f++) if (busy.has(id[f])) pick.push(f);
    const lay = await layout(G, next, flatten, { pick: Uint32Array.from(pick), quick: true }), fine = new Map(); for (let i = 0; i < pick.length; i++) { const k = s.id[pick[i]]; if (!fine.has(k)) fine.set(k, s.chi[k] === 1 && lies(lay.charts[lay.chart[i]], limit)); }
    const parts = new Map(); for (const f of pick) { if (!parts.has(id[f])) parts.set(id[f], new Set()); parts.get(id[f]).add(s.id[f]); }
    for (const m of list) if (m.near.every((i) => [...parts.get(i)].every((k) => fine.get(k))) && new Set(m.near.flatMap((i) => [...parts.get(i)])).size === m.near.length) redraw(G, cur, m.line, m.fresh);
  }
  return cur;
}

// ---------------------------------------------------------------- одна мерка для всех способов
// uv — точки развёртки 0…1 по вершинам файла. Растяжение считается к общему масштабу атласа: разная плотность островов — тоже изъян.
export function measure(G, index, uv, seam) {
  const s = shape(G, seam), row = [], order = [...s.area].sort((a, b) => b - a); let whole = 0, flat = 0, line = 0, seen = 0, main = 0;
  const jac = (f) => {
    const [a, b, c] = [0, 1, 2].map((k) => G.F[f * 3 + k] * 3), [p, q, r] = [0, 1, 2].map((k) => index[f * 3 + k] * 2), P = G.P, x = [0, 1, 2].map((k) => P[b + k] - P[a + k]), y = [0, 1, 2].map((k) => P[c + k] - P[a + k]);
    const l = Math.hypot(...x), t = (x[0] * y[0] + x[1] * y[1] + x[2] * y[2]) / l, h = 2 * G.area[f] / l, u1 = uv[q] - uv[p], v1 = uv[q + 1] - uv[p + 1], u2 = uv[r] - uv[p], v2 = uv[r + 1] - uv[p + 1];
    return [u1 / l, (u2 - u1 * t / l) / h, v1 / l, (v2 - v1 * t / l) / h, (u1 * v2 - v1 * u2) / 2];
  };
  for (let f = 0; f < G.nf; f++) { if (G.flat[f]) continue; const j = jac(f); whole += G.area[f]; flat += Math.abs(j[4]); row.push([f, j]); }
  const scale = Math.sqrt(flat / whole) || 1, list = row.map(([f, [a, b, c, d]]) => { const m = (a * a + b * b + c * c + d * d) / 2, det = Math.abs(a * d - b * c), k = Math.sqrt(Math.max(0, m * m - det * det)), hi = Math.sqrt(m + k) / scale, lo = Math.sqrt(Math.max(0, m - k)) / scale; return [Math.max(hi, 1 / Math.max(lo, 1e-6)), G.area[f]]; }).sort((a, b) => a[0] - b[0]);
  const at = (q) => { let sum = 0; for (const [v, a] of list) if ((sum += a) >= q * whole) return v; return 1; };
  for (let e = 0; e < G.ne; e++) if (seam[e] && !G.hard[e]) line += G.len[e];
  while (seen < 0.9 * whole && main < order.length) seen += order[main++];
  return { islands: s.area.reduce((n, a) => n + (a > whole * 1e-9), 0), main, line: line / Math.sqrt(whole), stretch: at(0.95), typical: at(0.5), fill: flat };
}
