// Small parts every mode of the plan is put together of: a field of a number, a part of a panel that folds, a row of a list.
import { button, el, icon } from '/static/kit/kit.mjs';
import { clamp, round } from './geometry.mjs';

/** A field of a number. ``set`` is told when the person is done with it, never of a word that is no number. */
export function number(label, value, set, { step = .1, min = -1e4, max = 1e4, digits = 2, unit = '', disabled = false, title = '' } = {}) {
  const input = el('input', { type: 'number', class: 'k-input', step, min, max, value: round(value, digits), disabled, title, 'aria-label': label,
    on: { change: () => { const v = parseFloat(input.value); if (Number.isFinite(v)) set(clamp(v, min, max)); else input.value = round(value, digits); } } });
  return el('label', { class: 'wp-num' }, el('span', {}, label), input, unit ? el('small', {}, unit) : null);
}
/** A house in a list of places: one that has only a number or a mark for its name is told to be a house. */
export const homeOf = h => (/^[а-яё]{3}/i.test(h.title) ? h.title : `Дом ${h.title}`);
/** What stands in a room, in few words: the same things are told once. */
export function alike(names, most = 4) {
  const by = new Map(); for (const n of names) by.set(n, (by.get(n) || 0) + 1);
  return [...by].slice(0, most).map(([n, k]) => (k > 1 ? `${n} ×${k}` : n)).join(', ') + (by.size > most ? '…' : '');
}
export const numbers = (...fields) => el('div', { class: 'wp-nums' }, fields);

const folded = new Map();
/** A part of a panel under its name; the person folds it and it stays so. */
export function part(title, count, body, { open = true, name = title } = {}) {
  const node = el('details', { class: 'wp-part', open: folded.has(name) ? !folded.get(name) : open, on: { toggle: () => folded.set(name, !node.open) } },
    el('summary', {}, title, count === null || count === undefined ? null : el('small', {}, String(count))), body);
  return node;
}

/** A row of a list: what it is, a word about it, and what is done with it at its side. */
export function row(title, note, act, { chosen = false, sign = '', side = null, hint = '', id = '', look = '' } = {}) {
  return el('li', { class: `wp-row ${look}`.trim() }, el.action({ class: 'wp-row-main', 'aria-pressed': String(chosen), title: hint || undefined, 'data-id': id || undefined, on: act },
    sign ? icon(sign, 16) : null, el('span', {}, title, note ? el('small', {}, note) : null)), side);
}
export const list = (rows, empty = '') => (rows.length ? el('ul', { class: 'wp-list' }, rows) : el.note({}, empty));
export const away = (what, act) => button('', { class: 'is-small is-sign is-bare', 'aria-label': `Убрать: ${what}`, title: 'Убрать', on: act }, 'close');

export const facts = rows => el('dl', { class: 'wp-facts' }, rows.filter(r => r && r[1]).map(([name, words]) => [el('dt', {}, name), el('dd', {}, words)]));
export const tick = (words, checked, act, attrs = {}) => el.toggle({ class: 'wp-tick', title: attrs.title }, el.check({ checked, disabled: attrs.disabled, on: { change: ev => act(ev.target.checked) } }), el('span', {}, words));
export const choice = (label, options, value, act, attrs = {}) => el.dropdown({ 'aria-label': label, value, ...attrs, on: { change: ev => act(ev.target.value) } },
  options.map(([id, words]) => el.option({ value: id, selected: String(id) === String(value) }, words)));

/** A file made here goes to the person's computer. */
export function give(name, body, type = 'application/json') {
  const a = el('a', { href: URL.createObjectURL(body instanceof Blob ? body : new Blob([body], { type })), download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
