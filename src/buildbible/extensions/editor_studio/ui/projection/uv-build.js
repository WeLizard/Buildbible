// Новая развёртка модели: способ → острова на плоскости → упаковка в квадрат → честная оценка. Экрана здесь нет (test_unfold.mjs).
// Тяжёлое приходит снаружи: net.flatten — раскладка кусков (/api/flatten), net.xatlas — быстрая нарезка (/api/uv), net.pack — упаковка (uv-pack.js).
import { meshGraph, seamsFromUV, seamCost, sewSmall, straighten, cutToDisk, islands } from './seams.js';
import { layout, settleLayout, findSeams, measure, lies } from './unfold.js';

export const WAYS = {
  mine: 'По швам на модели',
  better: 'Улучшить нынешнюю',
  auto: 'Найти швы с нуля',
  xatlas: 'Быстрая нарезка (xatlas)',
  repack: 'Только переупаковать',
};

// ---------------------------------------------------------------- обмен с xatlas
export function encodeRequest(meshData, opts) {
  const chunks = [], u32 = (v) => new Uint8Array(Uint32Array.of(v).buffer), f32 = (v) => new Uint8Array(Float32Array.of(v).buffer), raw = (a) => new Uint8Array(a.buffer, a.byteOffset, a.byteLength);
  chunks.push(new TextEncoder().encode('XCL1'), u32(opts.mode || 0), u32(meshData.length), u32(opts.resolution || 0), u32(opts.padding ?? 8), f32(opts.texelsPerUnit || 0), u32(opts.flags || 0), u32(opts.maxIterations || 1));
  for (const M of meshData) { chunks.push(u32(M.pos.length / 3), u32(M.index.length), u32(0), u32(M.uv ? 1 : 0), raw(Float32Array.from(M.pos))); if (M.uv) chunks.push(raw(Float32Array.from(M.uv))); chunks.push(raw(Uint32Array.from(M.index))); }
  const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0)); let o = 0; for (const c of chunks) { out.set(c, o); o += c.length; } return out;
}
export function decodeResponse(buffer) {
  const d = new DataView(buffer); let o = 4; if (d.getUint32(0, true) !== 0x31554f58) throw Error('Упаковщик вернул непонятный ответ.');
  const u32 = () => { o += 4; return d.getUint32(o - 4, true); }, i32 = () => { o += 4; return d.getInt32(o - 4, true); }, f32 = () => { o += 4; return d.getFloat32(o - 4, true); };
  const out = { width: u32(), height: u32(), texelsPerUnit: f32(), utilization: f32(), charts: u32(), meshes: [] }, count = u32();
  for (let m = 0; m < count; m++) {
    const vc = u32(), ic = u32(), cc = u32(), uv = new Float32Array(vc * 2), from = new Uint32Array(vc), chart = new Int32Array(vc);
    for (let v = 0; v < vc; v++) { uv[v * 2] = f32(); uv[v * 2 + 1] = f32(); from[v] = u32(); chart[v] = i32(); o += 4; }
    const index = new Uint32Array(ic); for (let i = 0; i < ic; i++) index[i] = u32(); for (let c = 0; c < cc; c++) { const n = u32(); o += 12 + n * 4; } out.meshes.push({ uv, from, chart, index });
  }
  return out;
}

// ---------------------------------------------------------------- часть модели
// pos — точки в пространстве модели (как на экране), index и uv — как в файле
export function makePart({ pos, index, uv, ...rest }) {
  const G = meshGraph(pos, index), found = uv ? seamsFromUV(G, uv, index) : Uint8Array.from(G.hard); return { ...rest, pos, index, uv, G, found, seam: found.slice(), cost: seamCost(G), hand: seamCost(G) };
}
export function weigh(part, { paint = null, open = null } = {}) { part.paint = paint; part.cost = seamCost(part.G, { paint, open }); part.hand = seamCost(part.G, { paint }); }      // hand — для линий, которые ведёт человек: он сам решает, на виду шов или нет
export const sew = (part, faces = 24, area = 0.0004) => sewSmall(part.G, part.seam, { faces, area });
export const even = (part) => straighten(part.G, part.seam, part.hand, { rounds: 3 });

// ---------------------------------------------------------------- способы
async function byseams(part, net, limit) {      // швы человека остаются; если кусок между ними не ложится — только он дорезается
  const { G, cost } = part, own = cutToDisk(G, part.seam, cost), lay = await layout(G, own.seam, net.flatten, { quick: true }); if (lay.charts.every((c) => lies(c, limit))) return own.seam;
  return findSeams(G, cost, net.flatten, { limit, fixed: own.seam, start: own.seam, picky: false, say: net.say });
}
async function unfold(part, seam, net, limit) {      // острова, вершины файла и точки развёртки в одной паре
  const { G, index } = part, lay = await settleLayout(G, seam, net.flatten, limit), n = lay.charts.length, lo = new Float64Array(n * 2).fill(Infinity), hi = new Float64Array(n * 2).fill(-Infinity), map = new Map(), from = [], uv = [], out = new Uint32Array(index.length), at = new Float64Array(n * 2);
  for (let i = 0; i < lay.list.length; i++) for (let k = 0; k < 3; k++) for (let a = 0; a < 2; a++) { const c = lay.chart[i] * 2 + a, v = lay.uv[lay.faces[i * 3 + k] * 2 + a]; if (v < lo[c]) lo[c] = v; if (v > hi[c]) hi[c] = v; }
  let x = 0, y = 0, row = 0; const gap = G.size * 0.01, wide = G.size * 8; for (let c = 0; c < n; c++) { const w = hi[c * 2] - lo[c * 2] + gap, h = hi[c * 2 + 1] - lo[c * 2 + 1] + gap; if (x + w > wide) { x = 0; y += row; row = 0; } at[c * 2] = x - lo[c * 2]; at[c * 2 + 1] = y - lo[c * 2 + 1]; x += w; row = Math.max(row, h); }      // упаковщик различает острова по координатам: они не должны лежать друг на друге
  for (let i = 0; i < lay.list.length; i++) for (let k = 0; k < 3; k++) {
    const corner = lay.list[i] * 3 + k, p = lay.faces[i * 3 + k], key = index[corner] * lay.points.length + p; let v = map.get(key);
    if (v === undefined) { v = from.length; map.set(key, v); from.push(index[corner]); uv.push(lay.uv[p * 2] + at[lay.chart[i] * 2], lay.uv[p * 2 + 1] + at[lay.chart[i] * 2 + 1]); } out[corner] = v;
  }
  return { from: Uint32Array.from(from), uv: Float32Array.from(uv), index: out };
}
// Упаковка: у каждого острова свой поворот и место, масштаб общий. id — остров каждой грани.
async function pack(pieces, ids, net, { size, pad }) {
  const flat = pieces.map(({ uv, index }, i) => { const list = []; for (let f = 0; f < index.length / 3; f++) (list[ids[i][f]] ||= []).push(f); return list.map((faces) => { const a = new Float64Array(faces.length * 6); faces.forEach((f, q) => { for (let k = 0; k < 3; k++) { a[q * 6 + k * 2] = uv[index[f * 3 + k] * 2]; a[q * 6 + k * 2 + 1] = uv[index[f * 3 + k] * 2 + 1]; } }); return a; }); });
  net.say?.('Упаковываю острова'); const { at, scale, share } = await net.pack(flat.flat(), { size, pad }); let base = 0;
  return { share, scale, parts: pieces.map(({ from, uv, index }, i) => {      // вершина на стыке двух островов раздваивается: места у них теперь разные
    const own = new Map(), nf = [], nu = [], out = new Uint32Array(index.length), n = from.length; for (let c = 0; c < index.length; c++) { const island = ids[i][Math.floor(c / 3)], v = index[c], key = island * n + v; let w = own.get(key); if (w === undefined) { w = nf.length; own.set(key, w); const p = at[base + island], cos = Math.cos(p.angle) * scale, sin = Math.sin(p.angle) * scale, x = uv[v * 2], y = uv[v * 2 + 1]; nf.push(from[v]); nu.push(x * cos - y * sin + p.x, x * sin + y * cos + p.y); } out[c] = w; }
    base += flat[i].length; return { from: Uint32Array.from(nf), uv: Float32Array.from(nu), index: out };
  }) };
}

export function score(parts, uvs, seams, overlap) {      // одна строка таблицы сравнения; uvs — [{index, uv}]
  const rows = parts.map((p, i) => measure(p.G, uvs[i].index, uvs[i].uv, seams[i])), area = parts.map((p) => p.G.area.reduce((a, b) => a + b, 0)), whole = area.reduce((a, b) => a + b, 0), mean = (k) => rows.reduce((s, r, i) => s + r[k] * area[i], 0) / whole;
  const o = overlap(uvs); return { islands: rows.reduce((s, r) => s + r.islands, 0), main: rows.reduce((s, r) => s + r.main, 0), line: mean('line'), stretch: mean('stretch'), typical: mean('typical'), fill: o.fill, overlap: o.overlap };
}

export async function buildUV(parts, way, net, { size = 2048, pad = 4, limit = 1.4, overlap } = {}) {
  let pieces, seams; const whole = (p) => Uint32Array.from({ length: p.pos.length / 3 }, (_, i) => i);
  if (way === 'repack') { if (parts.some((p) => !p.uv)) throw Error('У части модели нет развёртки: переупаковывать нечего.'); pieces = parts.map((p) => ({ from: whole(p), uv: p.uv, index: p.index })); seams = parts.map((p) => p.found); }
  else if (way === 'xatlas') {
    net.say?.('Режу на куски'); const r = decodeResponse(await net.xatlas(encodeRequest(parts.map((p) => ({ pos: p.pos, index: p.index })), { padding: 2, mode: 0 })));
    pieces = r.meshes.map((m, i) => { if (m.index.length !== parts[i].index.length || m.index.some((v, k) => m.from[v] !== parts[i].index[k])) throw Error('Быстрая нарезка переставила треугольники: такой ответ применять нельзя.'); return m; }); seams = parts.map((p, i) => seamsFromUV(p.G, pieces[i].uv, pieces[i].index));
  } else {
    seams = []; for (const p of parts) seams.push(way === 'mine' ? await byseams(p, net, Math.max(limit, 2.2)) : await findSeams(p.G, p.cost, net.flatten, { limit, paint: p.paint, say: net.say, start: way === 'better' ? p.seam : null }));
    net.say?.('Раскладываю острова'); pieces = []; for (let i = 0; i < parts.length; i++) pieces.push(await unfold(parts[i], seams[i], net, limit));
  }
  const done = await pack(pieces, parts.map((p, i) => islands(p.G, seams[i]).id), net, { size, pad }); return { way, ...done, seams, size, pad, score: score(parts, done.parts, seams, overlap) };
}
