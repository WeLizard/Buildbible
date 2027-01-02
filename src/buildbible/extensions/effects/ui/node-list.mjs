// «Ноды» in the library: every node by its part of the work, each with a picture of what it does. A press puts one after the chosen one, a pull puts it
// where it is let go on the board.
import { el, icon, setChildren } from '/static/kit/kit.mjs';
import { signal } from './flow.mjs';
import { demoOf } from './node-demos.mjs';
import { courseIcon, found, NODES, PARTS, partOf } from './node-kit.mjs';
import { keep, markOf, recall } from './stills.mjs';

export const TYPE = 'text/x-bb-node';

/** ``editor`` — the board: ``add(type)`` puts a node there, ``takes()`` — whether it can take one now. */
export function nodeList(app, editor) {
  const shut = new Set(app.kept.nodeParts || []), rows = new Map();
  const search = el.search({ class: 'k-input', placeholder: 'Найти ноду', 'aria-label': 'Найти ноду в списке', on: { input: () => sift() } }), none = el.note({ hidden: true }, 'Такой ноды нет.');
  const parts = PARTS.map(([part, title, about]) => {
    const types = Object.keys(NODES).filter(type => partOf(type) === part), list = el('ul', { class: 'ef-node-rows' }, types.map(row));
    const node = el('details', { class: `ef-node-part is-${part}`, open: !shut.has(part) }, el('summary', { title: `${title}: ${about}` }, icon('right', 13), el('b', {}, title), el('small', {}, about)), list);
    node.addEventListener('toggle', () => { if (search.value.trim()) return; if (node.open) shut.delete(part); else shut.add(part); app.keep('nodeParts', [...shut]); });
    return { part, node, types };
  });
  const why = el('p', { class: 'k-note' }), shelf = el('div', { class: 'ef-shelf' }, none, parts.map(p => p.node));
  const node = el('section', { class: 'k-panel ef-box is-nodes', 'aria-label': 'Список нод' }, el('div', { class: 'ef-in' }, search, why, shelf));

  function row(type) {
    const [, name, about] = NODES[type], face = signal(type) ? courseIcon(type) : el('canvas', { class: 'ef-node-pic', 'aria-hidden': 'true' });
    const one = el.action({ class: 'ef-node-row', 'data-type': type, draggable: 'true', title: 'Нажми или перетащи на поле', on: {
      click: () => editor.add(type),
      dragstart: ev => { ev.dataTransfer.setData(TYPE, type); ev.dataTransfer.effectAllowed = 'copy'; },
    } }, face, el('span', {}, el('b', {}, name), el('small', {}, about)), icon('plus', 15)), item = el('li', {}, one);
    rows.set(type, { item, one, canvas: signal(type) ? null : face });
    return item;
  }
  function sift() {
    const asked = search.value.trim(), fits = new Set(found(asked).flatMap(p => p.types));
    for (const [type, { item }] of rows) item.hidden = !fits.has(type);
    for (const { part, node: one, types } of parts) { one.hidden = !types.some(t => fits.has(t)); one.open = asked ? true : !shut.has(part); }
    none.hidden = fits.size > 0;
  }
  /** The pictures are drawn once for this browser; only then does the list ask for the renderer. */
  let filled = false;
  async function fill() {
    if (filled) return;
    filled = true;
    for (const [type, { canvas }] of rows) {
      if (!canvas) continue;
      const { effect, seen, view } = demoOf(type), mark = markOf([effect, seen, view]), id = `node:${type}`;
      canvas.width = canvas.height = 160;
      if (await recall(id, mark, canvas)) continue;
      app.previews.add(canvas);
      app.previews.set(canvas, effect.layers, effect, '', { at: seen, view, done: () => { keep(id, mark, canvas); app.previews.remove(canvas); } });
    }
    app.previews.schedule();
  }
  sift();
  return { node, seen(on) { if (on && app.data) fill(); }, paint() {
    const said = editor.takes();
    why.hidden = !said; if (why.textContent !== said) setChildren(why, said);
    for (const { one } of rows.values()) one.disabled = Boolean(said);
    if (!node.closest('[hidden]')) fill();
  } };
}
