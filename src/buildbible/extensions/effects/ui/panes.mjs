// The scene and the panel that goes with it: the line of time, the nodes or the links. The person says whether they stand side by
// side, one under another, or the panel takes the whole workshop with the scene in its corner. Each way remembers its own border.
import { button, el, splitter } from '/static/kit/kit.mjs';

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const LEAST = { x: [300, 300], y: [150, 120] };   // the scene and the panel never get less than that, in pixels
const WAYS = [['rows', 'rows', 'Друг под другом: просмотр сверху, панель снизу'], ['columns', 'columns', 'Рядом: просмотр слева, панель справа'], ['whole', 'full', 'На весь размер: панель занимает всё место, просмотр в углу']];

/** ``panels`` — the panels by their names, only one of them is open. ``show(name)`` opens it. */
export function panes(app, scene, panels) {
  const was = app.kept.effectPanes || {}, kept = { shares: {}, corner: 0.26, ...was, ways: { time: was.way === 'columns' ? 'columns' : 'rows', nodes: 'whole', ...was.ways } }, middle = scene.parentElement, root = middle.parentElement;
  const lower = el('div', { class: 'ef-lower' }, Object.values(panels));
  let open = Object.keys(panels)[0];
  const way = () => kept.ways[open] || kept.ways.time, whole = () => way() === 'whole', beside = () => way() === 'columns', axis = () => (beside() || whole() ? 'x' : 'y'), key = () => (beside() ? 'beside' : open);
  const keep = () => app.keep('effectPanes', kept);
  const split = splitter('Граница между просмотром и панелью', {
    way: axis,
    share() { if (whole()) return 1 - kept.corner; const a = scene.getBoundingClientRect(), b = middle.getBoundingClientRect(); return beside() ? a.width / Math.max(1, b.width) : a.height / Math.max(1, b.height); },
    move(share) {
      const room = Math.max(1, axis() === 'x' ? middle.clientWidth : middle.clientHeight), [scene_, panel] = LEAST[axis()];
      if (whole()) kept.corner = Number(clamp(1 - share, 0.16, 0.6).toFixed(3));
      else kept.shares[key()] = Number(clamp(share, Math.min(0.5, scene_ / room), Math.max(0.5, 1 - panel / room)).toFixed(4));
      dress();
    },
    done: keep,
    reset() { if (whole()) kept.corner = 0.26; else delete kept.shares[key()]; dress(); keep(); },
  });
  const ways = WAYS.map(([one, sign, words]) => [one, button('', { class: 'is-sign', title: words, 'aria-label': words, 'data-way': one, on: () => go(one) }, sign)]);
  const choice = el('div', { class: 'ef-place', role: 'group', 'aria-label': 'Как стоят просмотр и панель' }, ways.map(([, b]) => b));
  function go(to) { kept.ways[open] = to; dress(); keep(); app.show(); }
  function dress() {
    const share = kept.shares[key()] ?? (beside() ? 0.5 : null);
    root.classList.toggle('is-whole', whole());
    middle.classList.toggle('is-beside', beside());
    middle.classList.toggle('is-stacked', way() === 'rows');
    middle.classList.toggle('is-shared', share !== null && !whole());
    middle.style.setProperty('--ef-scene', String(share ?? 0.5));
    root.style.setProperty('--ef-corner', String(kept.corner));
    lower.dataset.panel = open;
    split.setAttribute('aria-orientation', axis() === 'x' ? 'vertical' : 'horizontal');
    for (const [one, b] of ways) b.setAttribute('aria-pressed', String(one === way()));
  }
  /** Leaves the whole size; false when it was not on. */
  app.narrow = () => { if (!whole() || open === 'nodes') return false; go('rows'); return true; };

  scene.after(split, lower);
  dress();
  return { choice, get open() { return open; }, show(name) { open = name; for (const [id, node] of Object.entries(panels)) node.hidden = id !== name; dress(); } };
}
