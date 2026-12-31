// The unfolding of the model in a corner of its window: the islands as they lie on the texture, their seams in the same colours as on the model.
// A place under the mouse is shown on both: here and on the model.
import { button, el, redraw, setChildren } from '/static/kit/kit.mjs';
import { drawLayout } from './uv/uv-measure.js';
import { SEAMS, faceAt, frameOf, laid, onSheet, placeOn, seamColours } from './geometry.mjs';

const rgb = (c, a = 1) => `rgba(${c.map(v => Math.round(v * 255)).join(',')},${a})`;
const DARK = '#141a20', EDGE = [.62, .7, .74];

/** ``over(hit)`` — the mouse stands on a face of the unfolding, null — it has left; ``go(hit)`` — a place was pressed. */
export function mapOf({ over, go }) {
  const M = { surface: null, sheet: 0, tint: null, lines: [], frame: null, pieces: [], big: false, at: null };
  const base = document.createElement('canvas'), top = el('canvas', { class: 'ms-map-pic', 'aria-label': 'Развёртка модели', role: 'img' });
  const grow = button('', { class: 'is-small is-sign', on: () => wide(!M.big) }, 'full'), choice = el.dropdown({ 'aria-label': 'Чья развёртка', hidden: true, on: { change: () => { M.sheet = Number(choice.value); lay(); node.dispatchEvent(new CustomEvent('sheet')); } } });
  const words = el('p', { class: 'ms-map-words', hidden: true }), node = el('section', { class: 'ms-map', 'aria-label': 'Развёртка', hidden: true }, el('div', { class: 'ms-map-head' }, el('h3', {}, 'Развёртка'), choice, grow), el('div', { class: 'ms-map-body' }, top, words));
  let asked = 0;

  function wide(on) {
    M.big = on; node.classList.toggle('is-big', on);
    grow.title = on ? 'Вернуть в угол' : 'Показать крупно'; grow.setAttribute('aria-label', `Развёртка: ${on ? 'вернуть в угол' : 'показать крупно'}`); grow.setAttribute('aria-pressed', String(on));
    if (M.surface) lay();
  }
  /** A point of the unfolding in the points of the picture and back. */
  const put = ([u, v]) => [(u - M.frame.x) / M.frame.size * top.width, (v - M.frame.y) / M.frame.size * top.height];

  /** The islands are drawn once for a model, a texture and a colouring; the seams and the place under the mouse go over them. */
  function lay() {
    const { surface } = M, unfolded = Boolean(surface?.parts.some(p => p.uv));
    node.hidden = !unfolded;
    if (!unfolded) return;
    M.pieces = onSheet(surface.parts, M.sheet); M.frame = frameOf(M.pieces);
    base.width = base.height = top.width = top.height = M.big ? 2048 : 640;
    const { x, y, size } = M.frame, fit = uv => (size === 1 ? uv : uv.map((v, i) => (v - (i & 1 ? y : x)) / size));
    drawLayout(base, M.pieces.map(p => ({ index: p.index, uv: fit(p.uv) })), M.pieces.map(p => { const i = surface.parts.indexOf(p.part), out = new Float32Array(p.faces.length * 3); p.faces.forEach((f, n) => out.set(M.tint ? M.tint[i].subarray(f * 3, f * 3 + 3) : [.36, .43, .47], n * 3)); return out; }), { line: 'rgba(0,0,0,0)' });
    const g = base.getContext('2d');
    if (size !== 1) { g.strokeStyle = 'rgba(255,255,255,.55)'; g.setLineDash([8, 6]); g.lineWidth = 2; const [a, b] = [put([0, 0]), put([1, 1])]; g.strokeRect(a[0], a[1], b[0] - a[0], b[1] - a[1]); g.setLineDash([]); }
    seams(g);
    words.hidden = !M.frame.repeats; words.textContent = M.frame.repeats ? 'Картинка повторяется: развёртка больше неё. Пунктиром — сама картинка.' : '';
    paint();
  }
  function seams(g) {
    const rows = SEAMS.map(() => new Path2D()), edge = new Path2D(), line = (path, [u, v, p, q]) => { long += Math.hypot(p - u, q - v); path.moveTo(...put([u, v])); path.lineTo(...put([p, q])); };
    let long = 0;   // of all lines, in sides of the picture
    for (const { part } of M.pieces) {
      part.colours ||= seamColours(part.G, part.found);
      for (let e = 0; e < part.G.ne; e += 1) {
        const c = part.colours[e];
        if (c === -1) continue;
        const f = part.G.ef[e * 2] >= 0 ? part.G.ef[e * 2] : part.G.ef[e * 2 + 1];
        if (part.sheet[f] === M.sheet) for (const side of laid(part, e)) line(c < 0 ? edge : rows[c], side);
      }
    }
    g.lineCap = 'round'; g.lineWidth = Math.min(3, Math.max(1, base.width * .1 / (long || 1)));   // hundreds of small islands are not to drown in their own edges
    g.strokeStyle = rgb(EDGE, .8); g.stroke(edge);
    rows.forEach((path, i) => { g.strokeStyle = rgb(SEAMS[i]); g.stroke(path); });
  }
  function paint() {
    if (node.hidden || !M.frame) return;
    const g = top.getContext('2d');
    g.fillStyle = DARK; g.fillRect(0, 0, top.width, top.height); g.drawImage(base, 0, 0);
    g.lineCap = 'round';
    for (const { part, edges, colour, dash } of M.lines) {
      g.strokeStyle = rgb(colour); g.lineWidth = M.big ? 5 : 4; g.setLineDash(dash ? [10, 8] : []); g.beginPath();
      for (const e of edges) if (part.sheet[Math.max(part.G.ef[e * 2], 0)] === M.sheet) for (const [u, v, p, q] of laid(part, e)) { g.moveTo(...put([u, v])); g.lineTo(...put([p, q])); }
      g.stroke(); g.setLineDash([]);
    }
    if (M.at) { const [x, y] = put(M.at), r = M.big ? 11 : 9; g.lineWidth = 3; g.strokeStyle = DARK; g.beginPath(); g.arc(x, y, r + 2, 0, 7); g.stroke(); g.strokeStyle = '#fff'; g.beginPath(); g.arc(x, y, r, 0, 7); g.stroke(); }
  }

  const hitAt = ev => { const r = top.getBoundingClientRect(), { x, y, size } = M.frame; return faceAt(M.pieces.map(p => p.part), x + (ev.clientX - r.left) / r.width * size, y + (ev.clientY - r.top) / r.height * size, M.sheet); };
  top.addEventListener('pointermove', ev => { cancelAnimationFrame(asked); asked = requestAnimationFrame(() => { if (M.surface) over(hitAt(ev)); }); });
  top.addEventListener('pointerleave', () => { cancelAnimationFrame(asked); over(null); });
  top.addEventListener('click', ev => { const hit = hitAt(ev); if (hit) go(hit); });
  wide(false);

  return {
    node,
    get sheet() { return M.sheet; },
    get big() { return M.big; }, wide,
    /** A model has been taken apart, or there is none. */
    show(surface) {
      Object.assign(M, { surface, sheet: 0, tint: null, lines: [], at: null });
      const sheets = surface ? surface.sheets.map((s, i) => [i, s.name || `материал ${i + 1}`]).filter(([i]) => surface.parts.some(p => p.uv && p.sheet.includes(i))) : [];
      M.sheet = sheets[0]?.[0] || 0; choice.hidden = sheets.length < 2;
      redraw(choice.parentNode, () => setChildren(choice, sheets.map(([i, name]) => el.option({ value: i, selected: i === M.sheet }, name))));
      lay();
    },
    /** The unfolding of another texture of the model. */
    turnTo(sheet) { if (sheet === M.sheet || ![...choice.options].some(o => Number(o.value) === sheet)) return; M.sheet = sheet; choice.value = String(sheet); lay(); node.dispatchEvent(new CustomEvent('sheet')); },
    /** The same colours of the faces as on the model; null — plain. */
    tint(colours) { M.tint = colours; if (M.surface) lay(); },
    /** Lines the person draws: ``[{part, edges, colour, dash}]``. */
    draw(lines) { M.lines = lines; paint(); },
    /** The place under the mouse on the model. A model of several textures turns the map to the one that is meant only when it is pressed. */
    point(hit, turn = false) {
      if (hit && turn && hit.part.uv) this.turnTo(hit.part.sheet[hit.face]);
      const at = hit && hit.part.uv && hit.part.sheet[hit.face] === M.sheet ? placeOn(hit.part, hit.face, hit.at) : null;
      if (at === M.at) return;
      M.at = at; paint();
    },
  };
}
