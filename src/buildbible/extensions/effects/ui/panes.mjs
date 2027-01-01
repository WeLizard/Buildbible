// The scene and the panel that goes with it: the line of time, the nodes or the links. The person says whether they stand side by
// side, one under another, or the panel takes the whole workshop with the scene in its corner. Each way remembers its own border.
import { button, el, splitter } from '/static/kit/kit.mjs';

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const LEAST = { x: [300, 300], y: [150, 120] };   // the scene and the panel never get less than that, in pixels
const WAYS = [['rows', 'rows', 'Друг под другом: просмотр сверху, панель снизу'], ['columns', 'columns', 'Рядом: просмотр слева, панель справа'], ['whole', 'full', 'На весь размер: панель занимает всё место, просмотр в углу']];

/** ``panels`` — the panels by their names, only one of them is open. ``show(name)`` opens it. */
export function panes(app, scene, panels) {
  const kept = { way: app.kept.effectPanes?.beside ? 'columns' : 'rows', shares: {}, corner: 0.26, ...(app.kept.effectPanes || {}) }, middle = scene.parentElement, root = middle.parentElement;
  const lower = el('div', { class: 'ef-lower' }, Object.values(panels));
  let open = Object.keys(panels)[0], last = kept.way === 'whole' ? 'rows' : kept.way;
  const beside = () => kept.way === 'columns', axis = () => (beside() ? 'x' : 'y'), key = () => (beside() ? 'beside' : open);
  const keep = () => app.keep('effectPanes', kept);
  const split = splitter('Граница между просмотром и панелью', {
    way: axis,
    share() { const a = scene.getBoundingClientRect(), b = middle.getBoundingClientRect(); return beside() ? a.width / Math.max(1, b.width) : a.height / Math.max(1, b.height); },
    move(share) {
      const whole = Math.max(1, beside() ? middle.clientWidth : middle.clientHeight), [scene_, panel] = LEAST[axis()];
      kept.shares[key()] = Number(clamp(share, Math.min(0.5, scene_ / whole), Math.max(0.5, 1 - panel / whole)).toFixed(4));
      dress();
    },
    done: keep,
    reset() { delete kept.shares[key()]; dress(); keep(); },
  });
  const ways = WAYS.map(([way, sign, words]) => [way, button('', { class: 'is-sign', title: words, 'aria-label': words, 'data-way': way, on: () => go(kept.way === way && way === 'whole' ? last : way) }, sign)]);
  const choice = el('div', { class: 'ef-place', role: 'group', 'aria-label': 'Как стоят просмотр и панель' }, ways.map(([, b]) => b));
  // the small scene in the corner grows by its own corner
  const grip = el('div', { class: 'ef-grip', title: 'Потяните, чтобы изменить размер просмотра', 'aria-hidden': 'true' });
  let pull = null;
  grip.addEventListener('pointerdown', ev => { if (ev.button) return; ev.preventDefault(); const r = scene.getBoundingClientRect(); pull = { id: ev.pointerId, x: r.right }; grip.setPointerCapture(ev.pointerId); });
  grip.addEventListener('pointermove', ev => { if (pull?.id !== ev.pointerId) return; kept.corner = Number(clamp((pull.x - ev.clientX) / Math.max(1, root.clientWidth), 0.14, 0.6).toFixed(3)); dress(); });
  for (const end of ['pointerup', 'pointercancel']) grip.addEventListener(end, ev => { if (pull?.id === ev.pointerId) { pull = null; keep(); } });
  scene.append(grip);

  function go(way) { if (way !== 'whole') last = way; kept.way = way; dress(); keep(); app.show(); }
  function dress() {
    const whole = kept.way === 'whole', share = kept.shares[key()] ?? (beside() ? 0.5 : null);
    root.classList.toggle('is-whole', whole);
    middle.classList.toggle('is-beside', beside());
    middle.classList.toggle('is-stacked', kept.way === 'rows');
    middle.classList.toggle('is-shared', share !== null && !whole);
    middle.style.setProperty('--ef-scene', String(share ?? 0.5));
    root.style.setProperty('--ef-corner', String(kept.corner));
    lower.dataset.panel = open;
    split.setAttribute('aria-orientation', beside() ? 'vertical' : 'horizontal');
    for (const [way, b] of ways) b.setAttribute('aria-pressed', String(way === kept.way));
  }
  /** Leaves the whole size; false when it was not on. */
  app.narrow = () => { if (kept.way !== 'whole') return false; go(last); return true; };

  scene.after(split, lower);
  dress();
  return { choice, get open() { return open; }, show(name) { open = name; for (const [id, node] of Object.entries(panels)) node.hidden = id !== name; dress(); } };
}
