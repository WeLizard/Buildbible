// Развёртка: посмотреть нынешнюю, поправить швы на модели, разложить заново, сравнить способы и применить.
//   Модель меняется целым файлом: сетка и кости те же, развёртка и картинки новые, поэтому выгрузка и сохранение работают как обычно.
//   Слои-проекции от развёртки не зависят, а докраска, маски и внешняя основа переносятся вместе с картинками. Всё одной отменой.
import { floatingWindow } from './floating.js';
import { coverage, faceColors, drawLayout, uvDiagnostics } from './uv-measure.js';
import { buildUV, makePart, weigh, sew, even, score, WAYS } from './uv-build.js';
import { islands, chains, seamPath } from './seams.js';
import { openGlb, pictures, imageBytes, writeGlb, family } from './glb-uv.js';
import { writeImage } from './pixels.js';
import { createMover, turns } from './texture-move.js';
import { createSeamTool } from './uv-tool.js';
import { openness } from './uv-open.js';

const VIEWS = { islands: 'Острова', stretch: 'Растяжение', density: 'Плотность', overlap: 'Наложения', checker: 'Шахматка' };
const LEGEND = { islands: 'Один цвет на модели и на картинке — один и тот же остров.', stretch: 'Красное вытянуто: рисунок там поедет.', density: 'Синее — краски больше среднего, красное — меньше.', overlap: 'Красное лежит друг на друге и делит одни и те же точки картинки.', checker: 'Клетки должны быть ровными и одинаковыми по размеру.' };
const post = async (url, body) => { const r = await fetch(url, { method: 'POST', body }); if (!r.ok) { const j = await r.json().catch(() => ({})); throw Error(j.error || `сервер ответил ${r.status}`); } return r.arrayBuffer(); };
const pause = () => new Promise((r) => setTimeout(r, 0)), percent = (x) => (x * 100).toFixed(x < 0.1 && x > 0 ? 1 : 0).replace('.', ',') + ' %', times = (x) => (x > 99 ? '>99' : x.toFixed(2)).replace('.', ',') + '×';

export function initUV(ctx) {
  const { S, THREE, meshes, hist, status, appToast } = ctx, $ = (id) => document.getElementById(id), api = {};
  let parts = null, materials = null, now = null, table = new Map(), chosen = 'now', view = null, busy = false;      // table: способ → готовая развёртка, ещё не применённая
  const pack = (islands, options) => new Promise((ok, no) => { const w = new Worker(new URL('./pack-worker.js', import.meta.url), { type: 'module' }); w.onmessage = ({ data }) => { w.terminate(); if (data.error) no(Error(data.error)); else ok(data.done); }; w.onerror = (e) => { w.terminate(); no(Error('упаковка остановилась: ' + e.message)); }; w.postMessage({ islands, options }); });
  const net = { pack, flatten: (b) => post('/api/editor/projection/flatten', b), xatlas: (b) => post('/api/editor/projection/uv', b), say: null };
  const at = new Map();      // исходный меш → часть

  // ---------------------------------------------------------------- модель → части
  const sourceMesh = (m) => m.userData.srcMesh || m;
  function gather() {
    if (parts) return parts; if (!S.source) throw Error('Сначала загрузите модель.');
    const glb = openGlb(S.source.buffer), seen = new Set(), list = []; at.clear();
    materials = S.materialScoped && S.activeMaterial !== null ? family(glb.json, S.activeMaterial) : null;
    for (const m of meshes) {
      const o = sourceMesh(m), mat = o.userData.sourceMaterialIndex, key = o.userData.primitive; if (!key || at.has(o) || (materials && !materials.has(mat))) continue; const name = key.mesh + '/' + key.primitive; if (seen.has(name)) continue; seen.add(name);
      const g = o.geometry, n = g.attributes.position.count, pos = new Float32Array(n * 3), v = new THREE.Vector3(), U = g.attributes.uv; o.updateMatrixWorld(true);
      for (let i = 0; i < n; i++) { (o.getVertexPosition ? o.getVertexPosition(i, v) : v.fromBufferAttribute(g.attributes.position, i)).applyMatrix4(o.matrixWorld); v.toArray(pos, i * 3); }      // как на экране: с масштабом узла и позой костей
      const index = g.index ? Uint32Array.from(g.index.array) : Uint32Array.from({ length: n }, (_, i) => i); let uv = null; if (U) { uv = new Float32Array(n * 2); for (let i = 0; i < n; i++) { uv[i * 2] = U.getX(i); uv[i * 2 + 1] = U.getY(i); } }
      const part = makePart({ pos, index, uv, mesh: key.mesh, primitive: key.primitive, material: mat }); list.push(part); at.set(o, part);
    }
    if (!list.length) throw Error('В модели нет сетки, которую можно разложить.');
    if (!materials) materials = new Set(list.map((p) => p.material).filter(Number.isInteger));
    parts = list; restoreSeams(); const has = parts.every((p) => p.uv); now = has ? { parts: parts.map((p) => ({ index: p.index, uv: p.uv })), seams: parts.map((p) => p.found) } : null; if (now) now.score = score(parts, now.parts, now.seams, (u) => coverage(u));
    tool.setParts(parts); return parts;
  }
  function forget() { parts = null; now = null; table.clear(); chosen = 'now'; at.clear(); tool.setParts([]); }
  // куда смотрят и где меняется цвет: шов дешевле там, где его не видно, и по границе рисунка
  let weighed = null;
  function weights() {
    if (weighed === parts) return; weighed = parts; const image = ctx.baker()?.base?.image; let data = null, W = 0, H = 0;
    if (image?.width) { W = Math.min(1024, image.width); H = Math.min(1024, image.height); const c = document.createElement('canvas'); c.width = W; c.height = H; const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(image, 0, 0, W, H); data = g.getImageData(0, 0, W, H).data; }
    const open = openness(ctx, parts);
    parts.forEach((p, i) => {
      let paint = null; if (data && p.uv) { paint = new Float32Array(p.G.ne); const color = (f, e) => { const c = [0, 1, 2].map((k) => p.index[f * 3 + k] * 2), side = [0, 1, 2].find((k) => p.G.fe[f * 3 + k] === e), w = [0, 1, 2].map((k) => (k === (side + 2) % 3 ? 0.3 : 0.35)), u = c.reduce((s, q, k) => s + p.uv[q] * w[k], 0), v = c.reduce((s, q, k) => s + p.uv[q + 1] * w[k], 0), x = Math.floor((u - Math.floor(u)) * W), y = Math.floor((v - Math.floor(v)) * H), o = (Math.min(H - 1, y) * W + Math.min(W - 1, x)) * 4; return [data[o], data[o + 1], data[o + 2]]; };
        for (let e = 0; e < p.G.ne; e++) { if (p.G.hard[e]) continue; const a = color(p.G.ef[e * 2], e), b = color(p.G.ef[e * 2 + 1], e), d = Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) / 255; paint[e] = Math.min(1, Math.max(0, (d - 0.1) / 0.3)); } }
      weigh(p, { paint, open: open[i] });
    });
  }

  // ---------------------------------------------------------------- швы на модели
  const pick = (e) => { const h = ctx.hitAt(e); if (!h) return null; const o = sourceMesh(h.object), part = at.get(o); if (!part) return null; const list = h.object.userData.sourceTriangles; return { part, face: list ? list[h.faceIndex] : h.faceIndex }; };
  const put = (list, k) => { for (const row of list) { row[0].seam = row[k]; } table.delete('mine'); if (chosen === 'mine') chosen = 'now'; keepSeams(); tool.redraw(); refresh(); };
  const changed = (label, list) => { const mine = parts; hist.push(label, () => { if (parts === mine) put(list, 1); }, () => { if (parts === mine) put(list, 2); }); put(list, 2); };
  const tool = createSeamTool({ THREE, overlay: ctx.overlay, canvas: ctx.canvas, camera: ctx.camera, renderer: ctx.renderer, pick, changed, hint: (t) => { if ($('uvHint')) $('uvHint').textContent = t; } });
  const everywhere = (label, fn) => { gather(); weights(); const list = parts.map((p) => [p, p.seam, fn(p)]).filter(([, a, b]) => a.some((v, i) => v !== b[i])); if (!list.length) { status(`${label}: менять нечего.`); return 0; } changed(label, list); return list.length; };
  const KEPT = 'uv-seams';      // правка швов переживает обновление страницы
  function keepSeams() { const same = parts.every((p) => p.seam.every((v, i) => v === p.found[i])); ctx.idbPut(KEPT, same ? null : { model: S.source.name, sha: S.source.sha, seams: parts.map((p) => p.seam) }); }
  async function restoreSeams() { const mine = parts, saved = await ctx.idbGet(KEPT); if (!saved || parts !== mine || saved.sha !== S.source.sha || saved.seams.length !== parts.length || saved.seams.some((s, i) => s.length !== parts[i].G.ne)) return; parts.forEach((p, i) => { p.seam = saved.seams[i]; }); tool.redraw(); refresh(); }

  api.showSeams = (on) => {
    if (on) { gather(); weights(); ctx.setMode('seams'); if (chosen !== 'mine') chosen = 'now'; parts.forEach((p) => { p.view = null; }); if (!view) view = 'islands'; } tool.open(!!on); if (!on && S.mode === 'seams') ctx.setMode('orbit'); if (parts) show(); refresh();
  };
  api.leave = () => { if (!tool.on && !view) return; tool.open(false); view = null; if (parts) show(); refresh(); };      // другой инструмент взяли в руки
  api.frame = () => tool.frame();

  // то же, что щелчки по модели, но по точкам: так швы правит агент. Точки — в координатах модели на экране
  function nearest(p, own = null) { let best = null, d = Infinity; for (const part of gather()) { if (own && part !== own) continue; const P = part.G.P; for (let v = 0; v < part.G.nv; v++) { const q = (P[v * 3] - p[0]) ** 2 + (P[v * 3 + 1] - p[1]) ** 2 + (P[v * 3 + 2] - p[2]) ** 2; if (q < d) { d = q; best = { part, v }; } } } return best && { ...best, away: Math.sqrt(d) }; }
  api.draw = (points) => {
    weights(); const start = nearest(points[0]), { part } = start, next = part.seam.slice(); let from = start.v, dir = null, count = 0;
    for (const p of points.slice(1)) { const to = nearest(p, part).v, path = seamPath(part.G, part.hand, from, to, { startDir: dir }); if (!path) throw Error('Точки лежат на разных, не соединённых деталях: шов между ними не провести.'); for (const e of path.edges) { count += !next[e]; next[e] = 1; } if (path.edges.length) { const [a, b] = [path.verts.at(-2) * 3, path.verts.at(-1) * 3], P = part.G.P, l = Math.hypot(P[b] - P[a], P[b + 1] - P[a + 1], P[b + 2] - P[a + 2]) || 1; dir = [0, 1, 2].map((k) => (P[b + k] - P[a + k]) / l); } from = to; }
    changed('Шов проведён', [[part, part.seam, next]]); return count;
  };
  api.erase = (p) => {
    gather(); let best = null, d = Infinity; for (const part of parts) for (const line of chains(part.G, part.seam)) for (const v of line.verts) { const P = part.G.P, q = (P[v * 3] - p[0]) ** 2 + (P[v * 3 + 1] - p[1]) ** 2 + (P[v * 3 + 2] - p[2]) ** 2; if (q < d && line.edges.some((e) => !part.G.hard[e])) { d = q; best = { part, line }; } }
    if (!best) return 0; const next = best.part.seam.slice(); let count = 0; for (const e of best.line.edges) if (!best.part.G.hard[e]) { next[e] = 0; count++; } changed('Шов убран', [[best.part, best.part.seam, next]]); return count;
  };
  // картинки способа: раскладка и модель со швами с четырёх сторон
  api.pictures = (way) => {
    choose(way); view = 'islands'; if (way === 'mine') parts.forEach((p, i) => { p.view = table.get(way).seams[i]; }); show(); const r = current(), layout = document.createElement('canvas'); layout.width = layout.height = 1024; drawLayout(layout, r.parts, faceColors(parts, r.parts, parts.map((p, i) => islands(p.G, r.seams[i]).id), 'islands'));
    return { layout: layout.toDataURL('image/png'), seams: tool.sheet([[0, 0.1, 1], [1, 0.1, 0.15], [0, 0.1, -1], [-1, 0.1, 0.15]]).toDataURL('image/png') };
  };

  // ---------------------------------------------------------------- способы
  const settings = () => { const side = $('uvSize')?.value || 'same', image = ctx.baker()?.base?.image; return { size: side === 'same' ? Math.max(512, Math.min(8192, image?.width || 2048)) : +side, pad: Math.max(0, Math.min(32, parseInt($('uvPad')?.value || '4', 10) || 0)), limit: +($('uvLimit')?.value || 1.4) }; };
  async function run(label, fn) {
    if (busy) return null; busy = true; refresh(); const t = performance.now(); const say = (x) => { $('uvStatus').textContent = x + '…'; status(`${label}: ${x}…`); }; net.say = say;
    try { await pause(); return await fn(say); } catch (e) { $('uvStatus').textContent = `${label}: не вышло. ${e.message}`; appToast(`${label}: ${e.message}`, 'warn', 12000); return null; }
    finally { busy = false; net.say = null; api.seconds = (performance.now() - t) / 1000; refresh(); }
  }
  async function build(way, opts = {}) { gather(); weights(); const o = { ...settings(), ...opts }, r = await buildUV(parts, way, net, { ...o, overlap: (u) => coverage(u) }); table.set(way, r); return r; }
  api.build = (way, opts) => run(WAYS[way], async () => { const r = await build(way, opts); choose(way); $('uvStatus').textContent = `${WAYS[way]}: готово, ${r.score.islands} островов. На модели — то, что получится; пока не применено.`; return r; });
  api.compare = (opts) => run('Сравнение', async (say) => {
    const failed = [], ways = Object.keys(WAYS); gather(); weights(); if (!now) ways.splice(0, ways.length, 'auto', 'xatlas'); let left = ways.length;
    await Promise.all(ways.map(async (way) => { try { await build(way, opts); } catch (e) { failed.push(`${WAYS[way]}: ${e.message}`); } left--; if (left) say(`Готово ${ways.length - left} из ${ways.length}`); refresh(); }));
    choose(best()); $('uvStatus').textContent = failed.length ? failed.join(' ') : 'Щёлкните строку: модель покажет эту развёртку.'; return table;
  });
  // Лучшая — без наложений и с терпимым растяжением, у которой меньше швов и кусков. Свои швы владельца не оцениваются: их он выбрал сам.
  function best() { const list = [...table].filter(([w, r]) => r.score.overlap < 0.005 && r.score.stretch < 1.6), cost = ([, r]) => r.score.line / 20 + r.score.main / 60 + r.score.islands / 1500 + (r.score.stretch - 1) * 1.5 + (1 - r.score.fill); return (list.length ? list : [...table]).sort((a, b) => cost(a) - cost(b))[0]?.[0] || 'now'; }

  function choose(way) { chosen = way; if (tool.on && way !== 'mine' && way !== 'now') { tool.open(false); ctx.setMode('orbit'); } const r = way === 'now' ? null : table.get(way); parts.forEach((p, i) => { p.view = r && way !== 'mine' ? r.seams[i] : null; }); if (!view) view = 'islands'; show(); refresh(); }
  api.choose = choose; api.view = (v) => { view = v; if (v) gather(); show(); refresh(); };
  function seen(p) { p.shown = new Uint8Array(p.G.nf); for (const m of meshes) { if (!m.visible || at.get(sourceMesh(m)) !== p) continue; const list = m.userData.sourceTriangles; if (list) for (const f of list) p.shown[f] = 1; else p.shown.fill(1); } }      // скрытые части не раскрашиваются
  const current = () => (chosen === 'now' ? now : table.get(chosen));
  function show() {      // раскраска модели и картинка развёртки — всегда об одном и том же
    if (!parts) return; const r = current(), cv = $('uvHeat'); parts.forEach(seen); tool.redraw();
    if (!r) { tool.paint(null); if (cv) { const g = cv.getContext('2d'); g.fillStyle = '#141418'; g.fillRect(0, 0, cv.width, cv.height); } return; }
    const ids = parts.map((p, i) => islands(p.G, r.seams[i]).id), colors = faceColors(parts, r.parts, ids, view === 'checker' || !view ? 'islands' : view);
    tool.paint(view ? colors : null, r.parts, view === 'checker' ? 64 : 0); if (cv) drawLayout(cv, r.parts, colors);
  }

  // ---------------------------------------------------------------- применить
  const imageOf = (blob) => createImageBitmap(blob, { premultiplyAlpha: 'none', colorSpaceConversion: 'none' });
  const pixels = (c) => c.getContext('2d').getImageData(0, 0, c.width, c.height);
  const snapshot = () => ({ buffer: S.source.buffer, name: S.source.name, paint: S.paint ? pixels(S.paint.canvas) : null, masks: new Map(S.layers.filter((l) => l.maskCanvas).map((l) => [l.id, pixels(l.maskCanvas)])), base: S.baseBlob ? { blob: S.baseBlob, name: S.baseName } : null });
  async function swap(to) {
    await ctx.reload({ buffer: to.buffer, name: to.name }); const fill = (c, data) => c.getContext('2d').putImageData(data, 0, 0);
    if (S.paint) { if (to.paint) fill(S.paint.canvas, to.paint); else S.paint.canvas.getContext('2d').clearRect(0, 0, S.paint.canvas.width, S.paint.canvas.height); S.paint.tex.needsUpdate = true; S.paint.dirty = true; S.paint.img = null; }
    for (const l of S.layers) { const m = to.masks.get(l.id); if (m && l.maskCanvas) { fill(l.maskCanvas, m); l.maskTex.needsUpdate = true; l.maskDirty = true; } }
    if (to.base) await ctx.setBase(to.base.blob, to.base.name); ctx.markDirty(300); ctx.bakeNow(); api.refreshPanel();
  }
  api.apply = (way = chosen) => run('Применяю', async (say) => {
    const r = table.get(way); if (!r) throw Error('Сначала разложите модель одним из способов.'); if (ctx.materialLayers()) throw Error('В проекте есть слои материалов: они нарисованы под нынешнюю развёртку. Сведите их в файл модели или удалите, потом меняйте развёртку.');
    const glb = openGlb(S.source.buffer), three = parts.map((p, i) => ({ pos: p.pos, index: p.index, uv: p.uv || new Float32Array(p.pos.length / 3 * 2), next: r.parts[i] })), old = parts.every((p) => p.uv), moved = new Map(), mover = createMover(), before = snapshot(), after = { name: before.name, paint: null, masks: new Map(), base: null };
    try {
      if (old) for (const p of pictures(glb, materials)) { say(p.kind === 'normal' ? 'Поворачиваю рельеф вместе с островами' : 'Переношу картинки'); await pause(); const { mime, bytes } = imageBytes(glb, p.image), image = await imageOf(new Blob([bytes], { type: mime })), keep = mime === 'image/jpeg' && p.kind !== 'normal', data = mover.move(turns(three, p.turn), image, { size: Math.max(r.size, image.width), kind: p.kind, pad: Math.ceil(r.pad * Math.max(r.size, image.width) / r.size) + 2 }), blob = await writeImage(data, keep ? 'image/jpeg' : 'image/png'); moved.set(p.key, { bytes: new Uint8Array(await blob.arrayBuffer()), mime: blob.type }); }
      const flat = turns(three), own = (c, rest) => mover.move(flat, c, { size: c.width, pad: 8, rest });
      if (before.paint) { say('Переношу докраску'); await pause(); after.paint = own(S.paint.canvas, [0, 0, 0, 0]); } for (const l of S.layers) if (l.maskCanvas) after.masks.set(l.id, own(l.maskCanvas, [1, 1, 1, 1]));
      if (before.base) { const image = await imageOf(before.base.blob); after.base = { name: before.base.name, blob: await writeImage(mover.move(flat, image, { size: image.width, pad: 8 })) }; }
    } finally { mover.dispose(); }
    say('Записываю модель'); await pause(); after.buffer = writeGlb(glb, materials, parts.map((p, i) => ({ mesh: p.mesh, primitive: p.primitive, ...r.parts[i] })), moved);
    const was = now?.score.islands, open = tool.on; await swap(after); hist.push(`Развёртка: ${WAYS[way]}`, () => swap(before), () => swap(after), { raster: true, bytes: () => before.buffer.byteLength + after.buffer.byteLength }); if (open) api.showSeams(true); else { view = null; show(); }
    const text = `Развёртка применена: ${was ?? '—'} → ${r.score.islands} островов. Рисунок, рельеф${after.paint ? ', докраска' : ''} и слои на месте. Отмена вернёт прежнюю.`; $('uvStatus').textContent = text; status(text); return { islands: r.score.islands, pictures: moved.size, bytes: after.buffer.byteLength };
  });
  // Заменить картинки модели, не трогая развёртку: докраска, маски и слои остаются. Одной отменой.
  api.exchange = async (label, change) => { const before = snapshot(), after = { ...before, ...change }; await swap(after); hist.push(label, () => swap(before), () => swap(after), { raster: true, bytes: () => before.buffer.byteLength + after.buffer.byteLength }); };
  api.download = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([S.source.buffer], { type: 'model/gltf-binary' })); a.download = S.source.name.replace(/\.glb$/i, '') + '-uv.glb'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000); };

  // ---------------------------------------------------------------- окно
  api.modelChanged = () => { forget(); view = null; if (tool.on) tool.open(false); if ($('uvWin') && $('uvWin').style.display !== 'none') api.refreshPanel(); };
  api.refreshPanel = () => { if (!$('uvWin') || $('uvWin').style.display === 'none') return; try { gather(); show(); } catch (e) { $('uvNow').textContent = e.message; } refresh(); };
  api.diagnostics = (opts) => uvDiagnostics(meshes, ctx.baker()?.res || 2048, opts);      // подробный разбор для осмотра модели
  api.partsChanged = () => { if (parts && view) show(); };
  api.state = () => ({ way: chosen, view, busy, seams: tool.on, tool: tool.tool, now: now?.score || null, ready: Object.fromEntries([...table].map(([w, r]) => [w, r.score])) });
  api.tool = tool; api.parts = () => gather(); api.sew = () => everywhere('Крошки пришиты', (p) => sew(p).seam); api.even = () => everywhere('Линии выпрямлены', even); api.reset = () => everywhere('Швы из файла', (p) => p.found.slice());
  api.takeSeams = (way = chosen) => { const r = table.get(way); if (!r) return 0; const list = parts.map((p, i) => [p, p.seam, r.seams[i]]); parts.forEach((p) => { p.view = null; }); changed(`Швы: ${WAYS[way]}`, list); choose('now'); api.showSeams(true); return list.length; };
  const words = (s) => `${s.islands} островов, 90 % модели — в ${s.main}. Растяжение ${times(s.stretch)}, место занято на ${percent(s.fill)}${s.overlap > 0.002 ? `, наложений ${percent(s.overlap)}` : ''}.`;
  function refresh() {
    if (!$('uvWin')) return; $('uvNow').textContent = !parts ? '' : now ? words(now.score) : 'У модели нет развёртки: рисовать по ней пока нельзя. Выберите способ ниже.';
    document.querySelectorAll('#uvWin [data-view]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.view === view))); $('uvLegend').textContent = view ? LEGEND[view] : 'Выберите показ: модель раскрасится так же, как картинка.';
    $('uvSeams').setAttribute('aria-pressed', String(tool.on)); $('uvSeamTools').hidden = !tool.on; document.querySelectorAll('#uvWin [data-tool]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.tool === tool.tool)));
    const body = $('uvTable').tBodies[0], rows = []; const row = (way, name, s) => { const tr = document.createElement('tr'); tr.dataset.way = way; tr.tabIndex = 0; tr.setAttribute('aria-selected', String(way === chosen)); for (const text of [name, s ? s.islands : '—', s ? s.main : '', s ? times(s.stretch) : '', s ? percent(s.fill) : '']) { const td = document.createElement('td'); td.textContent = text; tr.append(td); } if (s && s.overlap > 0.005) tr.lastChild.previousSibling.classList.add('bad'); rows.push(tr); };
    if (parts) { row('now', 'Сейчас', now?.score); for (const [way, name] of Object.entries(WAYS)) if (table.has(way)) row(way, name, table.get(way).score); } body.replaceChildren(...rows); $('uvResult').hidden = !table.size;
    for (const id of ['uvBuild', 'uvCompare', 'uvApply', 'uvTake', 'uvSew', 'uvEven', 'uvReset', 'uvWay']) $(id).disabled = busy; $('uvApply').disabled = busy || chosen === 'now'; $('uvTake').disabled = busy || chosen === 'now' || chosen === 'mine'; $('uvWin').setAttribute('aria-busy', String(busy)); $('uvLimitRow').hidden = $('uvWay').value === 'xatlas' || $('uvWay').value === 'repack';
  }
  const win = $('uvWin'), float = win && floatingWindow(win, $('uvHead'));
  api.open = (v) => {
    if (!win) return; const on = v === undefined ? win.style.display === 'none' : v; win.style.display = on ? 'flex' : 'none';
    if (on) { if (!win.style.left) float.place(window.innerWidth - win.offsetWidth - 8, 70); try { gather(); view = view || 'islands'; show(); } catch (e) { appToast(e.message, 'warn', 9000); } refresh(); } else { if (tool.on) api.showSeams(false); view = null; tool.paint(null); }
  };
  if (win) {
    const on = (id, fn) => $(id).addEventListener('click', () => { try { fn(); } catch (e) { appToast(e.message, 'warn', 9000); } });
    for (const [k, name] of Object.entries(VIEWS)) { const b = document.createElement('button'); b.dataset.view = k; b.textContent = name; b.addEventListener('click', () => { if (!busy) api.view(view === k ? null : k); }); $('uvViews').append(b); }
    for (const [k, name] of Object.entries(WAYS)) $('uvWay').add(new Option(name, k)); $('uvWay').value = 'better'; $('uvWay').addEventListener('change', refresh);
    on('tbUV', () => api.open()); on('uvClose', () => api.open(false)); on('uvSeams', () => api.showSeams(!tool.on)); document.querySelectorAll('#uvWin [data-tool]').forEach((b) => b.addEventListener('click', () => { tool.use(b.dataset.tool); refresh(); }));
    on('uvSew', api.sew); on('uvEven', api.even); on('uvReset', api.reset); on('uvBuild', () => api.build($('uvWay').value)); on('uvCompare', () => api.compare()); on('uvApply', () => api.apply()); on('uvTake', () => api.takeSeams()); on('uvSave', () => api.download());
    const pickRow = (e) => { const tr = e.target.closest('tr[data-way]'); if (tr && !busy) choose(tr.dataset.way); }; $('uvTable').addEventListener('click', pickRow); $('uvTable').addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickRow(e); } });
    const limit = () => { $('uvLimitText').textContent = `до ${(+$('uvLimit').value).toFixed(2).replace('.', ',')}×`; }; $('uvLimit').addEventListener('input', limit); limit();
  }
  return api;
}
