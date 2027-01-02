// The time scale of the bench: a row for every part of the body, or the curves of one bone. Drawn on a canvas
// (a clip has thousands of keys); the bench gives it a model and gets back what the hand did.

const C = {
  ground: '#1b242b', row: 'rgba(255,255,255,.018)', alt: 'rgba(255,255,255,.04)', chosen: 'rgba(98,205,218,.16)', line: 'rgba(170,200,214,.10)', strong: 'rgba(170,200,214,.22)', text: '#d3dde2', dim: '#93a5af',
  skin: '#c98a3c', base: 'rgba(120,170,196,.24)', baseKey: 'rgba(170,205,222,.6)', strip: '#7cc4ee', pin: '#57d490', key: '#f4b54a', bad: '#f0705c', hint: '#b79cf0', paper: '#eef4f6', video: 'rgba(140,150,220,.42)', drop: '#f0705c', keep: '#57d490',
  wave: '#5cc6d3', waveDim: 'rgba(92,198,211,.30)',
};
export const AXES = ['#f0806e', '#6fdc9c', '#7cc4ee'];
const RULER = 24, ROW = 22, FONT = '12px "Segoe UI", system-ui, sans-serif', PAD = 14;
/** How high the canvas is with all its rows in sight. */
export const rowsHeight = n => RULER + Math.max(3, n) * ROW + 6;

export class Timeline {
  /**
   * on: { seek(t), pickRow(row), pickKeys(refs), moveKeys(refs, dt, done), range(range|null), strip(item, change, done),
   *       pickItem(item), curveKey(ref, axis, value, t, done) }
   */
  constructor(host, on) {
    this.host = host;
    this.on = on;
    this.canvas = document.createElement('canvas');
    this.canvas.className = 'bn-time-canvas';
    this.canvas.tabIndex = 0;
    this.canvas.setAttribute('role', 'slider');
    this.canvas.setAttribute('aria-label', 'Шкала времени: стрелки листают кадры');
    host.appendChild(this.canvas);
    this.model = { duration: 1, fps: 30, rows: [], marks: [], range: null, chosenRow: '', chosenItem: '', chosenKeys: new Set(), curves: null, clip: '' };
    this.view = 'rows';
    this.from = 0; this.to = 1; this.top = 0; this.t = 0;
    this.gutter = 178;
    this.drag = null;
    this.canvas.addEventListener('pointerdown', ev => this.down(ev));
    this.canvas.addEventListener('pointermove', ev => this.move(ev));
    this.canvas.addEventListener('pointerup', ev => this.up(ev));
    this.canvas.addEventListener('pointercancel', ev => this.up(ev));
    this.canvas.addEventListener('wheel', ev => this.wheel(ev), { passive: false });
    this.watch = new ResizeObserver(() => this.draw());
    this.watch.observe(host);
  }

  dispose() { this.watch.disconnect(); this.canvas.remove(); }

  set(model) {
    const grown = model.duration !== undefined && Math.abs(model.duration - this.model.duration) > 1e-6;
    Object.assign(this.model, model);
    if (grown) this.fit();
    this.draw();
  }

  fit() { const pad = this.model.duration * 0.02; this.from = -pad; this.to = this.model.duration + pad; this.draw(); }

  show(t) {
    this.t = t;
    const w = this.to - this.from;
    if (w < this.model.duration && (t < this.from || t > this.to)) { this.from = t - w * 0.1; this.to = this.from + w; }
    this.canvas.setAttribute('aria-valuenow', String(Math.round(t * this.model.fps)));
    this.draw();
  }

  get w() { return this.canvas.clientWidth; }
  get h() { return this.canvas.clientHeight; }
  x(t) { return this.gutter + (t - this.from) / (this.to - this.from) * (this.w - this.gutter); }
  time(x) { return this.from + (x - this.gutter) / Math.max(1, this.w - this.gutter) * (this.to - this.from); }
  miniTime(x) { return (x - PAD) / Math.max(1, this.w - PAD * 2) * this.model.duration; }
  snap(t) { const f = this.model.fps; return Math.min(this.model.duration, Math.max(0, Math.round(t * f) / f)); }
  rowY(i) { return RULER + i * ROW - this.top; }

  // ---- drawing ---------------------------------------------------------------------------------------
  draw() {
    if (this.pending) return;
    this.pending = requestAnimationFrame(() => { this.pending = 0; this.paint(); });
  }

  paint() {
    const { canvas, w, h } = this;
    if (!w || !h) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr); }
    const g = canvas.getContext('2d');
    this.gutter = this.view === 'mini' ? PAD : w < 620 ? 112 : 178;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.font = FONT; g.textBaseline = 'middle';
    g.clearRect(0, 0, w, h);
    if (this.view === 'mini') { this.paintMini(g); return; }
    if (this.view === 'curves') this.paintCurves(g); else this.paintRows(g);
    this.paintRuler(g);
    this.paintHead(g);
  }

  /** The whole clip on one line: how much moves at every moment, and over it keys, pinned places, findings, remarks. */
  paintMini(g) {
    const { model, w, h } = this, dur = Math.max(1e-6, model.duration), a = PAD, b = w - PAD, x = t => a + t / dur * (b - a);
    const top = 14, low = h - 15, wave = model.wave || [], step = 5, n = Math.max(1, Math.floor((b - a) / step)), now = x(this.t);
    if (model.range) { g.fillStyle = 'rgba(244,181,74,.18)'; g.fillRect(x(model.range[0]), top - 4, Math.max(2, x(model.range[1]) - x(model.range[0])), low - top + 8); }
    for (let k = 0; k < n; k += 1) {
      const at = a + (k + 0.5) * step, i0 = Math.floor(k / n * wave.length), i1 = Math.max(i0 + 1, Math.ceil((k + 1) / n * wave.length));
      let v = 0;
      for (let i = i0; i < i1 && i < wave.length; i += 1) v = Math.max(v, wave[i]);
      const tall = Math.max(2, v * (low - top)), mid = (top + low) / 2;
      g.fillStyle = at <= now ? C.wave : C.waveDim;
      g.beginPath(); g.roundRect(at - 1.5, mid - tall / 2, 3, tall, 1.5); g.fill();
    }
    const lane = low + 5;
    for (const row of model.rows) {
      for (const item of row.items || []) {
        if (item.type === 'remark') { g.fillStyle = { drop: C.drop, keep: C.keep }[item.what] || C.key; g.globalAlpha = item.done ? 0.4 : 1; g.beginPath(); g.roundRect(x(item.at) - 1.5, 2, Math.max(4, x(item.at + item.len) - x(item.at)), 5, 2); g.fill(); g.globalAlpha = 1; } else {
          const from = Math.max(0, item.at), to = Math.min(dur, item.at + item.len);
          g.fillStyle = item.type === 'pin' ? C.pin : C.strip; g.fillRect(x(from), lane, Math.max(2, x(to) - x(from)), 2);
        }
      }
      for (const m of row.marks || []) if (!m.surface && !m.guess) { g.fillStyle = m.hint ? C.hint : C.bad; g.beginPath(); g.roundRect(x(m.from) - 1, 8, Math.max(4, x(m.to) - x(m.from)), 3, 1.5); g.fill(); }
      if (row.type === 'part') for (const k of row.keys || []) this.diamond(g, x(k.t), lane + 1, model.chosenKeys.has(k.id));
    }
    g.fillStyle = C.paper; g.beginPath(); g.roundRect(now - 1, 4, 2, h - 8, 1); g.fill();
    g.beginPath(); g.arc(now, h - 7, 4.5, 0, 7); g.fill();
  }

  ticks() {
    const px = (this.w - this.gutter) / Math.max(1e-6, (this.to - this.from) * this.model.fps);
    return [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find(s => s * px >= 46) || 2000;
  }

  paintRuler(g) {
    const { w, model } = this;
    g.clearRect(0, 0, w, RULER);
    const step = this.ticks();
    g.fillStyle = C.dim; g.strokeStyle = C.strong; g.lineWidth = 1; g.textAlign = 'left';
    for (let f = Math.max(0, Math.ceil(this.from * model.fps / step) * step); f <= Math.min(this.to, model.duration) * model.fps + 1e-6; f += step) {
      const x = Math.round(this.x(f / model.fps)) + 0.5;
      if (x < this.gutter) continue;
      g.beginPath(); g.moveTo(x, RULER - 7); g.lineTo(x, RULER); g.stroke();
      g.fillText(String(f), x + 3, 10);
    }
    if (model.range) {
      const a = this.x(model.range[0]), b = this.x(model.range[1]);
      g.fillStyle = 'rgba(242,169,59,.35)'; g.fillRect(a, RULER - 5, b - a, 5);
    }
    g.clearRect(0, 0, this.gutter, RULER);
    g.fillStyle = C.dim;
    g.fillText(`Кадр, ${model.fps} к/с`, 10, 12);
    g.strokeStyle = C.strong; g.beginPath(); g.moveTo(0, RULER + 0.5); g.lineTo(w, RULER + 0.5); g.stroke();
  }

  paintHead(g) {
    const x = Math.round(this.x(this.t)) + 0.5;
    if (x < this.gutter - 1) return;
    g.strokeStyle = C.paper; g.lineWidth = 1; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, this.h); g.stroke();
    const label = String(Math.round(this.t * this.model.fps)), tw = Math.max(24, g.measureText(label).width + 10);
    g.fillStyle = C.paper; g.fillRect(x - tw / 2, 2, tw, 16);
    g.fillStyle = C.ground; g.textAlign = 'center'; g.fillText(label, x, 10.5); g.textAlign = 'left';
  }

  clipBody(g) { g.save(); g.beginPath(); g.rect(this.gutter, RULER, this.w - this.gutter, this.h - RULER); g.clip(); }

  paintRows(g) {
    const { model, w, h } = this;
    const dur = model.duration;
    this.top = Math.max(0, Math.min(this.top, model.rows.length * ROW - (h - RULER)));
    model.rows.forEach((row, i) => {
      const y = this.rowY(i);
      if (y > h || y + ROW < RULER) return;
      const chosen = row.id === model.chosenRow;
      g.fillStyle = chosen ? C.chosen : i % 2 ? C.alt : C.row;
      g.fillRect(0, y, w, ROW);
      this.clipBody(g);
      const a = this.x(0), b = this.x(dur), mid = y + ROW / 2;
      if (row.type === 'video') {
        g.fillStyle = C.video;
        const from = this.x(-row.offset), to = this.x(-row.offset + (row.length || dur));
        g.fillRect(from, y + 4, to - from, ROW - 8);
        this.label(g, row.name, from, to, mid, C.paper);
      } else {
        if (row.type === 'part') {
          g.fillStyle = row.covered ? C.line : C.base;
          g.fillRect(a, y + 4, b - a, ROW - 8);
          this.paintBaseKeys(g, row.times, mid);
        }
        for (const item of row.items || []) this.paintItem(g, item, y, item.chosen || item.id === model.chosenItem);
        for (const m of row.marks || []) {
          const from = this.x(m.from), to = Math.max(from + 3, this.x(m.to));
          g.fillStyle = m.surface ? C.skin : m.hint ? C.hint : C.bad; g.fillRect(from, y + 1, to - from, m.surface ? 2 : 3);
        }
        for (const k of row.keys || []) this.diamond(g, this.x(k.t), mid, model.chosenKeys.has(k.id));
      }
      if (model.range && row.type !== 'video') {  // a stretch is of the whole body; the row it was drawn on is brighter
        g.fillStyle = row.id === model.chosenRow ? 'rgba(242,169,59,.16)' : 'rgba(242,169,59,.06)';
        g.fillRect(this.x(model.range[0]), y, this.x(model.range[1]) - this.x(model.range[0]), ROW);
      }
      g.restore();
      g.clearRect(0, y, this.gutter, ROW); g.fillStyle = chosen ? C.chosen : i % 2 ? C.alt : C.row; g.fillRect(0, y, this.gutter, ROW);
      g.fillStyle = row.type === 'bone' ? C.dim : chosen ? C.paper : C.text;
      g.save(); g.beginPath(); g.rect(0, y, this.gutter - 6, ROW); g.clip();
      g.fillText(row.title, row.type === 'bone' ? 22 : 10, mid + 0.5);
      g.restore();
      if (row.marks?.some(m => !m.surface)) { g.fillStyle = row.marks.some(m => !m.surface && !m.hint) ? C.bad : C.hint; g.beginPath(); g.arc(this.gutter - 11, mid, 3.5, 0, 7); g.fill(); }
    });
    g.strokeStyle = C.strong; g.beginPath(); g.moveTo(this.gutter + 0.5, RULER); g.lineTo(this.gutter + 0.5, h); g.stroke();
    this.clipBody(g);
    g.fillStyle = 'rgba(16,22,27,.5)';
    g.fillRect(this.x(dur), RULER, w, h); g.fillRect(this.gutter, RULER, Math.max(0, this.x(0) - this.gutter), h);
    g.restore();
  }

  paintBaseKeys(g, times, mid) {
    if (!times?.length) return;
    const gap = (this.x(times[times.length - 1]) - this.x(times[0])) / Math.max(1, times.length - 1);
    g.fillStyle = C.baseKey;
    if (gap < 5) { g.fillRect(this.x(times[0]), mid - 1, this.x(times[times.length - 1]) - this.x(times[0]), 2); return; }
    for (const t of times) { g.beginPath(); g.arc(this.x(t), mid, 2, 0, 7); g.fill(); }
  }

  /** A remark is a stretch with a coloured edge, or a flag when it is about one frame. */
  paintRemark(g, item, y, chosen) {
    const a = this.x(item.at), b = this.x(item.at + item.len), color = { drop: C.drop, keep: C.keep }[item.what] || C.key;
    g.globalAlpha = item.done ? 0.4 : 1;
    g.fillStyle = color;
    if (item.len > 0) {
      g.fillRect(a, y + 4, Math.max(3, b - a), ROW - 8);
      this.label(g, item.title, a, b, y + ROW / 2, C.ground);
    } else { g.fillRect(a - 1, y + 2, 2, ROW - 4); g.beginPath(); g.moveTo(a, y + 2); g.lineTo(a + 12, y + 7); g.lineTo(a, y + 12); g.closePath(); g.fill(); }
    if (chosen) { g.strokeStyle = C.paper; g.lineWidth = 1.5; if (item.len > 0) g.strokeRect(a, y + 4, Math.max(3, b - a), ROW - 8); else { g.beginPath(); g.arc(a + 3, y + 8, 9, 0, 7); g.stroke(); } }
    g.globalAlpha = 1;
  }

  paintItem(g, item, y, chosen) {
    if (item.type === 'remark') { this.paintRemark(g, item, y, chosen); return; }
    const a = this.x(item.at), b = this.x(item.at + item.len), fi = this.x(item.at + item.fadeIn), fo = this.x(item.at + item.len - item.fadeOut);
    g.globalAlpha = item.on === false ? 0.35 : 1;
    g.fillStyle = item.type === 'pin' ? C.pin : C.strip;
    g.beginPath(); g.moveTo(a, y + ROW - 3); g.lineTo(fi, y + 3); g.lineTo(fo, y + 3); g.lineTo(b, y + ROW - 3); g.closePath(); g.fill();
    if (chosen) { g.strokeStyle = C.paper; g.lineWidth = 1.5; g.stroke(); }
    this.label(g, item.title, Math.max(a, fi - 2), fo, y + ROW / 2, C.ground);
    g.globalAlpha = 1;
  }

  label(g, text, a, b, mid, color) {
    const from = Math.max(a, this.gutter) + 6;
    if (b - from < 24) return;
    g.save(); g.beginPath(); g.rect(from - 3, mid - 10, b - from, 20); g.clip();
    g.fillStyle = color; g.fillText(text, from, mid + 0.5); g.restore();
  }

  diamond(g, x, y, chosen, color = C.key) {
    const r = chosen ? 6 : 4.8;
    g.beginPath(); g.moveTo(x, y - r); g.lineTo(x + r, y); g.lineTo(x, y + r); g.lineTo(x - r, y); g.closePath();
    g.fillStyle = color; g.fill();
    if (chosen) { g.strokeStyle = C.paper; g.lineWidth = 1.5; g.stroke(); }
  }

  curveY(v) { const { min, max } = this.scale; return RULER + 12 + (max - v) / (max - min) * (this.h - RULER - 24); }
  curveV(y) { const { min, max } = this.scale; return max - (y - RULER - 12) / (this.h - RULER - 24) * (max - min); }

  paintCurves(g) {
    const c = this.model.curves, { w, h } = this;
    if (!c) { g.fillStyle = C.dim; g.fillText('Выберите кость в сцене или в списке частей: здесь будут её кривые.', this.gutter + 14, h / 2); return; }
    if (!this.drag) {
      let min = Infinity, max = -Infinity;
      c.axes.forEach((on, k) => { if (on) for (const v of [...c.result[k], ...c.base[k]]) { min = Math.min(min, v); max = Math.max(max, v); } });
      if (!Number.isFinite(min)) { min = -10; max = 10; }
      const pad = Math.max(3, (max - min) * 0.12);
      this.scale = { min: min - pad, max: max + pad };
    }
    const span = this.scale.max - this.scale.min, step = [1, 2, 5, 10, 15, 30, 45, 90, 180].find(s => span / s <= 7) || 360;
    this.clipBody(g);
    g.lineWidth = 1;
    for (let v = Math.ceil(this.scale.min / step) * step; v <= this.scale.max; v += step) {
      const y = Math.round(this.curveY(v)) + 0.5;
      g.strokeStyle = v === 0 ? C.strong : C.line; g.beginPath(); g.moveTo(this.gutter, y); g.lineTo(w, y); g.stroke();
      g.fillStyle = C.dim; g.fillText(`${v}°`, this.gutter + 5, y - 8);
    }
    const line = (list, color, alpha, width) => {
      g.globalAlpha = alpha; g.strokeStyle = color; g.lineWidth = width; g.beginPath();
      list.forEach((v, f) => { const x = this.x(Math.min(this.model.duration, f / this.model.fps)), y = this.curveY(v); if (f) g.lineTo(x, y); else g.moveTo(x, y); });
      g.stroke(); g.globalAlpha = 1;
    };
    c.axes.forEach((on, k) => { if (on) line(c.base[k], AXES[k], 0.35, 1); });
    c.axes.forEach((on, k) => { if (on) line(c.result[k], AXES[k], 1, 1.8); });
    c.keys.forEach(key => c.axes.forEach((on, k) => { if (on) this.diamond(g, this.x(key.t), this.curveY(this.at(c.result[k], key.t)), this.model.chosenKeys.has(key.id), AXES[k]); }));
    g.restore();
    g.clearRect(0, RULER, this.gutter, h - RULER);
    g.fillStyle = C.paper; g.save(); g.beginPath(); g.rect(0, 0, this.gutter - 6, h); g.clip(); g.fillText(c.title, 10, RULER + 16); g.restore();
    ['X', 'Y', 'Z'].forEach((name, k) => {
      const y = RULER + 40 + k * 20;
      g.globalAlpha = c.axes[k] ? 1 : 0.35;
      g.fillStyle = AXES[k]; g.fillRect(10, y - 5, 10, 10);
      g.fillStyle = C.text; g.fillText(`${name}  ${this.at(c.result[k], this.t).toFixed(1).replace('.', ',')}°`, 28, y + 0.5);
      g.globalAlpha = 1;
    });
    g.fillStyle = C.dim;
    if (h > 170) g.fillText('Бледные — до правок', 10, RULER + 108);
    g.strokeStyle = C.strong; g.beginPath(); g.moveTo(this.gutter + 0.5, RULER); g.lineTo(this.gutter + 0.5, h); g.stroke();
  }

  at(list, t) {
    const x = Math.min(list.length - 1, Math.max(0, t * this.model.fps)), a = Math.floor(x), b = Math.min(list.length - 1, a + 1);
    return list[a] + (list[b] - list[a]) * (x - a);
  }

  // ---- the hand --------------------------------------------------------------------------------------
  hit(x, y) {
    if (this.view === 'mini') return { what: 'mini' };
    if (y < RULER) return { what: 'ruler' };
    if (this.view === 'curves') {
      const c = this.model.curves;
      if (!c) return { what: 'none' };
      if (x < this.gutter) { const k = Math.floor((y - RULER - 30) / 20); return k >= 0 && k < 3 ? { what: 'axis', axis: k } : { what: 'none' }; }
      let best = null, d = 11;
      c.keys.forEach(key => c.axes.forEach((on, k) => { if (on) { const n = Math.hypot(this.x(key.t) - x, this.curveY(this.at(c.result[k], key.t)) - y); if (n < d) { d = n; best = { what: 'curveKey', key, axis: k }; } } }));
      return best || { what: 'time' };
    }
    const row = this.model.rows[Math.floor((y - RULER + this.top) / ROW)];
    if (!row) return { what: 'none' };
    if (x < this.gutter) return { what: 'title', row };
    const key = (row.keys || []).filter(k => Math.abs(this.x(k.t) - x) < 7).sort((a, b) => Math.abs(this.x(a.t) - x) - Math.abs(this.x(b.t) - x))[0];
    if (key) return { what: 'key', row, key };
    const item = (row.items || []).slice().reverse().find(i => x >= this.x(i.at) - 4 && x <= this.x(i.at + i.len) + (i.len ? 4 : 12));
    if (item) {
      const a = this.x(item.at), b = this.x(item.at + item.len), grip = Math.min(8, (b - a) / 4);
      return { what: 'item', row, item, edge: !item.len ? 'all' : x < a + grip ? 'from' : x > b - grip ? 'to' : 'all' };
    }
    return { what: 'row', row };
  }

  place(ev) { const r = this.canvas.getBoundingClientRect(); return [ev.clientX - r.left, ev.clientY - r.top]; }

  down(ev) {
    const [x, y] = this.place(ev);
    const hit = this.hit(x, y);
    this.canvas.focus({ preventScroll: true });
    try { this.canvas.setPointerCapture(ev.pointerId); } catch (e) { /* the pointer is already gone */ }
    if (ev.button === 1 || (ev.button === 0 && ev.altKey)) { this.drag = { what: 'pan', x, y, from: this.from, to: this.to, top: this.top }; ev.preventDefault(); return; }
    if (ev.button !== 0) return;
    if (hit.what === 'mini') { this.drag = { what: 'mini' }; this.on.seek(this.snap(this.miniTime(x))); return; }
    if (hit.what === 'ruler' || hit.what === 'time') { this.drag = { what: 'seek' }; this.on.seek(this.snap(this.time(x))); return; }
    if (hit.what === 'title') { this.on.pickRow(hit.row); return; }
    if (hit.what === 'axis') { const axes = this.model.curves.axes; axes[hit.axis] = !axes[hit.axis]; this.draw(); return; }
    if (hit.what === 'key') {
      const chosen = this.model.chosenKeys;
      if (ev.shiftKey || ev.ctrlKey) { const next = new Set(chosen); hit.key.id && (next.has(hit.key.id) ? next.delete(hit.key.id) : next.add(hit.key.id)); this.on.pickKeys(next, hit.row); }
      else if (!chosen.has(hit.key.id)) this.on.pickKeys(new Set([hit.key.id]), hit.row);
      this.drag = { what: 'keys', x, done: 0, t: hit.key.t };
      return;
    }
    if (hit.what === 'item') { this.on.pickItem(hit.item, hit.row); if (!hit.item.fixed) this.drag = { what: 'item', x, item: { ...hit.item }, edge: hit.edge }; return; }
    if (hit.what === 'curveKey') { this.on.pickKeys(new Set([hit.key.id]), null); this.drag = { what: 'curve', key: hit.key, axis: hit.axis, x, y, v0: this.at(this.model.curves.result[hit.axis], hit.key.t) }; return; }
    if (hit.what === 'row') { this.drag = { what: 'range', row: hit.row, x, t: this.snap(this.time(x)) }; }
  }

  move(ev) {
    const [x, y] = this.place(ev);
    const d = this.drag;
    if (!d) {
      const hit = this.hit(x, y);
      this.canvas.style.cursor = { mini: 'col-resize', ruler: 'col-resize', key: 'grab', item: hit.item?.fixed ? 'pointer' : hit.edge === 'all' ? 'grab' : 'ew-resize', curveKey: 'move', title: 'pointer', axis: 'pointer', row: 'text', time: 'col-resize' }[hit.what] || 'default';
      this.canvas.title = hit.what === 'key' ? `${hit.key.title || ''} · кадр ${Math.round(hit.key.t * this.model.fps)}` : hit.what === 'item' ? hit.item.title : '';
      return;
    }
    const f = this.model.fps, dt = Math.round((this.time(x) - this.time(d.x ?? x)) * f) / f;
    if (d.what === 'mini') this.on.seek(this.snap(this.miniTime(x)));
    else if (d.what === 'seek') this.on.seek(this.snap(this.time(x)));
    else if (d.what === 'pan') {
      const s = (x - d.x) / (this.w - this.gutter) * (d.to - d.from);
      this.from = d.from - s; this.to = d.to - s; this.top = d.top - (y - d.y); this.draw();
    } else if (d.what === 'keys') { if (dt !== d.done) { this.on.moveKeys(dt - d.done, false); d.done = dt; } }
    else if (d.what === 'item') { if (dt !== d.dt) { d.dt = dt; this.on.strip(d.item, d.edge, dt, false); } }
    else if (d.what === 'curve') { d.moved = true; this.on.curveKey(d.key, d.axis, this.curveV(y) - this.curveV(d.y) , false); }
    else if (d.what === 'range' && Math.abs(x - d.x) > 3) {
      const t = this.snap(this.time(x));
      d.moved = true;
      this.on.range(d.row, [Math.min(t, d.t), Math.max(t, d.t)], false);
    }
  }

  up() {
    const d = this.drag;
    this.drag = null;
    if (!d) return;
    if (d.what === 'keys' && d.done) this.on.moveKeys(0, true);
    if (d.what === 'item' && d.dt) this.on.strip(d.item, d.edge, d.dt, true);
    if (d.what === 'curve' && d.moved) this.on.curveKey(d.key, d.axis, null, true);
    if (d.what === 'range') { if (d.moved) this.on.range(d.row, this.model.range, true); else { this.on.pickRow(d.row); this.on.range(d.row, null, true); this.on.seek(d.t); } }
    this.draw();
  }

  wheel(ev) {
    if (this.view === 'mini') { ev.preventDefault(); this.on.seek(this.snap(this.t + Math.sign(ev.deltaY || ev.deltaX) / this.model.fps)); return; }
    ev.preventDefault();
    const [x] = this.place(ev);
    if (!ev.ctrlKey && !ev.shiftKey && this.view === 'rows' && this.model.rows.length * ROW > this.h - RULER && x < this.gutter) { this.top += ev.deltaY; this.draw(); return; }
    if (ev.shiftKey) { const s = (ev.deltaY || ev.deltaX) / 800 * (this.to - this.from); this.from += s; this.to += s; this.draw(); return; }
    const t = this.time(Math.max(this.gutter, x)), k = Math.exp(ev.deltaY / 600);
    const w = Math.min(this.model.duration * 3, Math.max(8 / this.model.fps, (this.to - this.from) * k)), r = (t - this.from) / (this.to - this.from);
    this.from = t - w * r; this.to = this.from + w;
    this.draw();
  }

  /** Bring a row into sight. */
  reveal(id) {
    const i = this.model.rows.findIndex(r => r.id === id);
    if (i < 0) return;
    const y = i * ROW, room = this.h - RULER;
    if (y < this.top) this.top = y; else if (y + ROW > this.top + room) this.top = y + ROW - room;
    this.draw();
  }
}
