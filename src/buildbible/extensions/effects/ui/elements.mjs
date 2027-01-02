// «Элементы»: the first part of the library — ready pieces an effect is put together of, each in its picture. A press puts one into the effect, a pull puts it
// where it is let go. A picture rests on its best moment and is played when it is pointed at.
import { button, el, setChildren } from '/static/kit/kit.mjs';
import { newDrawn } from './effect.mjs';
import { gallery, known, SIDE } from './gallery.mjs';
import * as R from './rules.mjs';
import { GROUPS, STARTS } from './starts.mjs';

const ALL = [['', 'Все'], ...GROUPS], REST = 45000, HELD = 3;   // the renderer is given back after so long without work; so many elements are kept ready to be played again
const plain = words => words.toLowerCase().replaceAll('ё', 'е');

export function elementsPanel(app) {
  let group = ALL.some(([id]) => id === app.kept.elements) ? app.kept.elements : '', shop = null, idle = 0, shown = false, queue = [], busy = false, closed = false;
  const ready = [], cards = new Map(), search = el.search({ class: 'k-input', placeholder: 'Найти', 'aria-label': 'Найти элемент', on: { input: () => sift() } });
  const chips = ALL.map(([id, words]) => el.action({ class: 'k-btn is-small', 'data-id': id, on: () => { group = id; app.keep('elements', id); sift(); } }, words));
  const none = el.note({ hidden: true }, 'Такого элемента нет.'), list = el('ul', { class: 'ef-cards' }, STARTS.map(card));
  const empty = el('section', { class: 'ef-empty-layers' }, el('h3', {}, 'Пустой слой'), el('div', { class: 'ef-starts-plain' }, R.DRAWN_KINDS.map(([id, words]) => button(words, { class: 'is-small', title: R.ABOUT_KINDS[id], on: () => { if (app.trial) app.back(); app.add(effect => newDrawn(effect, id, words)); } }))));
  const node = el('section', { class: 'k-panel ef-box is-elements', 'aria-label': 'Элементы' },
    el('div', { class: 'ef-in' }, search, el('div', { class: 'ef-chips', role: 'group', 'aria-label': 'Какие элементы' }, chips), el('div', { class: 'ef-shelf' }, none, list, empty)));

  /** The renderer comes with the first picture and goes when nobody has asked for anything for a while. */
  function open() {
    clearTimeout(idle); idle = setTimeout(() => { shop?.stop(); shop = null; ready.length = 0; }, REST);
    if (!shop) { try { shop = gallery(app); } catch { closed = true; } }   // no drawing in this browser: the words are left
    return shop;
  }
  function card(start) {
    const canvas = el('canvas', { width: SIDE, height: SIDE, 'aria-hidden': 'true' });
    const on = () => {
      if (closed || !app.data || !open()) return;
      const at = ready.indexOf(start); if (at >= 0) ready.splice(at, 1);
      ready.push(start); while (ready.length > HELD) shop.drop(ready.shift());
      shop.show(start, canvas); shop.play(start, true);
    }, off = () => shop?.play(start, false);
    const face = el.action({ class: 'ef-start', 'data-id': start.id, title: `${start.about}\nНажми или перетащи на сцену`, 'aria-description': start.about, draggable: 'true', on: {
      click: () => app.element(start.id), pointerenter: on, focus: on, pointerleave: off, blur: off,
      dragstart: ev => { ev.dataTransfer.setData('text/x-bb-start', start.id); ev.dataTransfer.effectAllowed = 'copy'; },
    } }, canvas, el('span', {}, start.title)), item = el('li', {}, face);
    cards.set(start, { item, canvas, drawn: false });
    return item;
  }
  function sift() {
    const asked = plain(search.value).split(/\s+/).filter(Boolean); let any = false;
    for (const [start, { item }] of cards) { const fits = (!group || start.group === group) && asked.every(w => plain(`${start.title} ${start.about}`).includes(w)); item.hidden = !fits; any ||= fits; }
    none.hidden = any; empty.hidden = Boolean(asked.length);
    for (const chip of chips) chip.setAttribute('aria-pressed', String(chip.dataset.id === group));
  }
  /** Those whose pictures are not known yet are drawn one after another, while the person looks at the shelf. */
  async function fill() {
    if (busy || closed) return;
    busy = true;
    try {
      while (queue.length && shown && app.data && !document.hidden) {
        const start = queue.shift(), it = cards.get(start);
        if (it.drawn || await known(start, it.canvas)) { it.drawn = true; continue; }
        if (!open()) return;
        it.drawn = await shop.show(start, it.canvas);
        if (!ready.includes(start)) shop?.drop(start);
      }
    } finally { busy = false; }
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) fill(); });
  sift();
  let asked = null;
  return { node,
    /** Whether the shelf is seen: only then is anything drawn. */
    seen(on) { shown = on; if (!on) return; queue = STARTS.filter(s => !cards.get(s).drawn); fill(); },
    paint() { if (asked !== app.data) { asked = app.data; if (shown) this.seen(true); } },
    dispose() { closed = true; clearTimeout(idle); shop?.stop(); shop = null; } };
}
