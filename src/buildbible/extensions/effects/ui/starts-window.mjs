// «Новый слой»: what a layer can begin with, each in its own picture. What goes on goes on there too; what is over in a second rests on its best moment
// and is played when it is pointed at.
import { button, el, windowOf } from '/static/kit/kit.mjs';
import { newDrawn } from './effect.mjs';
import { gallery, known, SIDE } from './gallery.mjs';
import * as R from './rules.mjs';
import { GROUPS, STARTS } from './starts.mjs';

/** ``done(id)`` hears the layer that has come. */
export function startsWindow(app, done = () => {}) {
  const { effect } = app.now(), from = app.beginning(), usual = !effect.layers.length ? 'Нажми на картинку: эффект начнётся с неё.' : from ? `Нажми на картинку: она начнётся на ${R.seconds(from, 2)} с, где стоит лента.` : 'Нажми на картинку: она начнётся с первой секунды.';
  const told = el.note({ class: 'ef-starts-said', role: 'status' }, usual), shown = new Map();
  const hints = (words, heard = () => {}) => { const on = () => { told.textContent = words; heard(true); }, off = () => { told.textContent = usual; heard(false); }; return { pointerenter: on, focus: on, pointerleave: off, blur: off }; };
  const take = id => { dialog.close(); if (id) done(id); };
  const card = start => {
    const canvas = el('canvas', { width: SIDE, height: SIDE, 'aria-hidden': 'true' }); shown.set(start, canvas); known(start, canvas);
    return el('li', {}, el.action({ class: 'ef-start', 'data-id': start.id, 'aria-description': start.about, on: { click: () => take(app.start(start.id)), ...hints(start.about, on => { if (!start.steady) pictures?.play(start, on); }) } }, canvas, el('span', {}, start.title)));
  };
  const groups = GROUPS.map(([id, words]) => el('section', { class: `is-${id}` }, el('h3', {}, words), el('ul', { class: 'ef-starts-list' }, STARTS.filter(s => s.group === id).map(card))));
  const plain = el('section', {}, el('h3', {}, 'Пустой слой'), el('div', { class: 'ef-starts-plain' }, R.DRAWN_KINDS.map(([id, words]) => button(words, { class: 'is-small', on: { click: () => take(app.add(e => newDrawn(e, id, words))), ...hints(R.ABOUT_KINDS[id]) } }))));
  const others = (app.data?.own || []).filter(e => e.key !== app.now().key), own = others.length ? el('section', {}, el('h3', {}, 'Из моих эффектов'), el('div', { class: 'ef-starts-plain' }, others.map(e => button(e.title, { class: 'is-small', on: { click: () => { dialog.close(); app.mix(e.key).then(id => id && done(id)); }, ...hints('Все его слои встанут поверх слоёв этого эффекта.') } })))) : null;
  let pictures = null;
  const dialog = windowOf('Новый слой', [el('div', { class: 'ef-starts-body' }, groups, plain, own), told], { class: 'ef-starts', shut: () => pictures?.stop() });
  try { pictures = gallery(app); for (const [start, canvas] of shown) pictures.show(start, canvas, { goes: true }); } catch { for (const canvas of shown.values()) canvas.hidden = true; }   // no drawing in this browser: the words are left
  return dialog;
}
