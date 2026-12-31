// Единая история действий студии: мазки, слои, части, точки, генерация.
// Механизм (этап 1); окно #histWin, dirty-rect мазков и сжатие старших снимков (этап 5).

const CAP = 100, HOT_RASTER = 20;

export function createHistory() {
  const H = { entries: [], at: -1, hot: 0, busy: false, packing: false };
  const subs = new Set();
  const notify = () => { for (const f of subs) { try { f(); } catch (e) { console.warn('hist: сбой подписчика', e); } } };
  const isHot = (e) => !!(e.raster && e.compress && !e.compressed);
  const dropHot = (e) => { if (isHot(e)) H.hot--; };

  function push(label, undo, redo, opts = {}) {
    for (let i = H.at + 1; i < H.entries.length; i++) dropHot(H.entries[i]);      // новая правка освобождает redo-ветку
    H.entries.length = H.at + 1;
    const e = { label, ts: Date.now(), undo, redo, raster: !!opts.raster, compress: opts.compress || null, bytesFn: opts.bytes || null, compressed: false, packing: false };
    H.entries.push(e);
    while (H.entries.length > CAP) dropHot(H.entries.shift());
    H.at = H.entries.length - 1;
    if (isHot(e)) { H.hot++; if (H.hot > HOT_RASTER) void packOldest(); }
    notify();
    return e;
  }

  // Старшие растровые записи ужимаются асинхронно и по одной: мазок не ждёт упаковку.
  async function packOldest() {
    if (H.packing) return;
    H.packing = true;
    try {
      while (H.hot > HOT_RASTER) {
        const e = H.entries.find((x) => isHot(x) && !x.packing);
        if (!e) break;
        e.packing = true;
        try {
          const freed = await e.compress();
          e.compressed = freed !== false;
        } catch (err) {
          console.warn('hist: сжатие не удалось, снимок остаётся в памяти', err);
        } finally {
          e.packing = false;
          if (!e.compressed) e.compress = null;      // больше не кандидат на сжатие
          if (H.entries.includes(e)) H.hot--;
          notify();
        }
      }
    } finally { H.packing = false; }
  }

  async function undoStep() {
    if (H.at < 0) return null;
    const e = H.entries[H.at];
    await e.undo();
    H.at--;
    return e;
  }
  async function redoStep() {
    if (H.at >= H.entries.length - 1) return null;
    const e = H.entries[H.at + 1];
    await e.redo();
    H.at++;
    return e;
  }
  // Переходы выстроены в очередь: распаковка снимка асинхронна, второй Ctrl+Z не должен
  // обгонять первый и не должен теряться (удержание клавиши даёт столько отмен, сколько нажатий).
  let queue = Promise.resolve();
  function guarded(fn) {
    const run = queue.then(async () => {
      H.busy = true;
      try { return await fn(); } finally { H.busy = false; notify(); }
    });
    queue = run.catch(() => {});
    return run;
  }
  const undo = () => guarded(undoStep);
  const redo = () => guarded(redoStep);
  const jumpTo = (idx) => guarded(async () => {
    const target = Math.max(-1, Math.min(idx, H.entries.length - 1));
    let last = null;
    while (H.at > target) last = await undoStep();
    while (H.at < target) last = await redoStep();
    return last;
  });

  function list() { return H.entries.map((e, i) => ({ i, label: e.label, ts: e.ts, active: i <= H.at, packed: !!e.compressed })); }
  function clear() { H.entries.length = 0; H.at = -1; H.hot = 0; notify(); }
  function canUndo() { return H.at >= 0; }
  function canRedo() { return H.at < H.entries.length - 1; }
  function bytes() {
    let n = 0;
    for (const e of H.entries) { if (!e.bytesFn) continue; try { n += e.bytesFn() || 0; } catch (_) {} }
    return n;
  }
  function stats() { return { entries: H.entries.length, at: H.at, hot: H.hot, packed: H.entries.filter((e) => e.compressed).length, bytes: bytes(), cap: CAP, hotLimit: HOT_RASTER }; }
  function subscribe(fn) { subs.add(fn); return () => subs.delete(fn); }

  return { push, undo, redo, jumpTo, list, clear, canUndo, canRedo, bytes, stats, subscribe, get at() { return H.at; }, get length() { return H.entries.length; }, get hot() { return H.hot; }, get busy() { return H.busy; }, CAP, HOT_RASTER };
}

// Снимок области холста: {x, y, w, h, data}. Копируется только изменённый прямоугольник, а не весь холст.
export function dirtyRectSnapshot(canvas, x, y, w, h) {
  x = Math.max(0, Math.floor(x)); y = Math.max(0, Math.floor(y));
  w = Math.min(canvas.width - x, Math.ceil(w)); h = Math.min(canvas.height - y, Math.ceil(h));
  if (w <= 0 || h <= 0) return null;
  const data = canvas.getContext('2d').getImageData(x, y, w, h);
  return { x, y, w, h, data, restore(cv) { cv.getContext('2d').putImageData(data, x, y); } };
}

// Растровый снимок с отложенной упаковкой. Сжатие — lossless deflate, а не PNG:
// PNG идёт через canvas с премноженной альфой и даёт дрейф ±1 на полупрозрачных пикселях мазка,
// а отмена обязана возвращать пиксель в пиксель.
export function createRasterSnap(rect) {
  let data = rect.data, blob = null;
  const raw = data.data.byteLength;
  return {
    get bytes() { return blob ? blob.size : raw; },
    get packed() { return !!blob; },
    get rawBytes() { return raw; },
    async pack() {
      if (blob || !data) return !!blob;
      if (typeof CompressionStream !== 'function') return false;
      const packed = await new Response(new Blob([data.data]).stream().pipeThrough(new CompressionStream('deflate'))).blob();
      if (packed.size >= raw) return false;      // выигрыша нет: не платим памятью за распаковку
      blob = packed; data = null;
      return true;
    },
    async apply(cv) {
      let r = data;
      if (!r) {
        const buf = await new Response(blob.stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer();
        r = new ImageData(new Uint8ClampedArray(buf), rect.w, rect.h);
      }
      cv.getContext('2d').putImageData(r, rect.x, rect.y);
    },
  };
}