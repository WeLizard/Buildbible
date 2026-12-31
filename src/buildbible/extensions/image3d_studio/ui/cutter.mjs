// The sheet of three views with what it is cut by: two lines that are dragged, or an outline drawn round every view.
import { el, setChildren } from '/static/kit/kit.mjs';
import { boxOf, holds, moveCut, PARTS, thin, thirds } from './rules.mjs';

const NS = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; };

/** ``changed(line)`` — he has moved a line (true) or drawn an outline. The node shows the picture of ``show(url)``; what it is cut by is in
 *  ``cuts`` and ``areas``, ``how`` is «lines» or «areas», ``view`` and ``tool`` — which view is outlined and with what. */
export function cutter({ changed }) {
  const C = { width: 0, height: 0, cuts: null, areas: {}, how: 'lines', view: 'front', tool: 'box' };
  const img = el('img', { alt: 'Лист трёх видов', draggable: 'false' }), over = svg('svg', { class: 'mp-outlines', preserveAspectRatio: 'none', 'aria-hidden': 'true' });
  const names = el('div', { class: 'mp-names', 'aria-hidden': 'true' }, PARTS.map(([, words]) => el('span', {}, words)));
  const grips = [0, 1].map(i => {
    const grip = el.action({ class: 'mp-grip', role: 'slider', 'aria-label': i ? 'Граница профиля и спины' : 'Граница фаса и профиля', title: 'Тяните, стрелки двигают точно', 'aria-valuemin': 0 });
    grip.addEventListener('pointerdown', ev => { ev.preventDefault(); grip.focus(); grip.setPointerCapture(ev.pointerId); });
    grip.addEventListener('pointermove', ev => { if (grip.hasPointerCapture(ev.pointerId)) move(i, at(ev)[0]); });
    grip.addEventListener('keydown', ev => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
      if (step) { ev.preventDefault(); move(i, C.cuts[i] + step * (ev.shiftKey ? 20 : 2)); }
    });
    return grip;
  });
  const lines = grips.map(g => el('div', { class: 'mp-border' }, g));
  const box = el('div', { class: 'mp-cut', hidden: true }, img, over, names, lines);

  const at = ev => { const r = box.getBoundingClientRect(); return [(ev.clientX - r.left) / r.width * C.width, (ev.clientY - r.top) / r.height * C.height]; };
  function move(i, x) { C.cuts = moveCut(C.cuts, i, x, C.width); paint(); changed(true); }

  let drawn = null;
  box.addEventListener('pointerdown', ev => {
    if (C.how !== 'areas' || ev.button !== 0) return;
    ev.preventDefault(); box.setPointerCapture(ev.pointerId); drawn = [at(ev)];
  });
  box.addEventListener('pointermove', ev => {
    if (!drawn) return;
    if (C.tool === 'box') drawn = [drawn[0], at(ev)]; else drawn.push(at(ev));
    paint();
  });
  const end = keep => () => {
    if (!drawn) return;
    const points = shape(drawn); drawn = null;
    if (keep && holds(points, C.width)) {
      C.areas[C.view] = thin(points.map(([x, y]) => [Math.min(C.width, Math.max(0, x)), Math.min(C.height, Math.max(0, y))]));
      C.view = PARTS.map(p => p[0]).find(id => !C.areas[id]) || C.view;  // the next one that is not outlined yet
      changed(false);
    }
    paint();
  };
  box.addEventListener('pointerup', end(true)); box.addEventListener('pointercancel', end(false));
  const shape = points => (C.tool === 'box' ? (points.length > 1 ? boxOf(points[0], points[points.length - 1]) : []) : points);

  function paint() {
    const byLines = C.how === 'lines';
    box.classList.toggle('is-drawn', !byLines);
    names.hidden = !byLines || !C.cuts; lines.forEach(l => { l.hidden = !byLines || !C.cuts; });
    if (C.cuts) {
      const [a, b] = C.cuts.map(c => c / C.width * 100);
      names.style.gridTemplateColumns = `${a}% ${b - a}% ${100 - b}%`;
      lines.forEach((l, i) => { l.style.left = `${[a, b][i]}%`; });
      grips.forEach((g, i) => { g.setAttribute('aria-valuenow', C.cuts[i]); g.setAttribute('aria-valuemax', C.width); g.setAttribute('aria-valuetext', `${C.cuts[i]} из ${C.width} пикселей`); });
    }
    over.setAttribute('viewBox', `0 0 ${C.width || 1} ${C.height || 1}`);
    setChildren(over, byLines ? null : [...PARTS.filter(([id]) => C.areas[id]).map(([id]) => svg('polygon', { points: C.areas[id].join(' '), class: `is-${id}${id === C.view ? ' is-now' : ''}` })), drawn && drawn.length > 1 ? svg('polygon', { points: shape(drawn).join(' '), class: `is-${C.view} is-now` }) : null]);
  }

  return {
    node: box, state: C, paint,
    /** Another picture: its lines are not known yet, so they stand at thirds until the sheet is cut. */
    async show(url) {
      Object.assign(C, { width: 0, height: 0, cuts: null, areas: {}, view: 'front' }); drawn = null;
      box.hidden = true;
      if (!url) { img.removeAttribute('src'); return false; }
      img.src = url;
      try { await img.decode(); } catch (e) { if (img.src.endsWith(url)) throw new Error('картинка не прочиталась'); return false; }
      if (!img.naturalWidth) return false;
      Object.assign(C, { width: img.naturalWidth, height: img.naturalHeight, cuts: C.cuts || thirds(img.naturalWidth) });
      box.style.setProperty('--shape', `${C.width} / ${C.height}`); box.style.setProperty('--ratio', C.width / C.height);
      box.hidden = false; paint();
      return true;
    },
  };
}
