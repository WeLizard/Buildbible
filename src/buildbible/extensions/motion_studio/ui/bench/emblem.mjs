// Pictures of the ways to make a movement (../engines/<id>.webp) and the tiles to choose one by. An engine without a
// picture of its own gets a plain line icon, so a new engine needs nothing here.
import { icon } from './icons.mjs';

const without = new Set();  // engines known to have no picture of their own: asked for once

export function emblem(id, size = 44, plain = 'make') {
  const box = document.createElement('span'), img = new Image(size, size);
  box.className = 'bn-emblem';
  box.style.setProperty('--size', `${size}px`);
  // a way of a program that has several (`name-way`) shows the picture of the program
  const family = id.includes('-') ? id.slice(0, id.indexOf('-')) : '';
  const show = name => { img.src = `engines/${encodeURIComponent(name)}.webp`; img.onerror = () => { without.add(name); next(name); }; };
  const next = name => { if (name === id && family && !without.has(family)) show(family); else img.replaceWith(icon(plain, Math.round(size * 0.5))); };
  img.alt = '';
  box.append(img);
  if (without.has(id)) next(id); else show(id);
  return box;
}

/** One way in one tile. list: [{ id, title, about, picture, off }]; the chosen one is lit. */
export function tiles(el, name, list, chosen, on) {
  return el('div', { class: 'bn-tiles', role: 'radiogroup', 'aria-label': name }, list.map(x => el('button', { type: 'button', role: 'radio', class: 'bn-tile', 'aria-checked': String(x.id === chosen), disabled: Boolean(x.off), title: x.off || null,
    on: { click: () => on(x.id) } }, emblem(x.picture || x.id), el('span', {}, el('b', {}, x.title), x.off || x.about ? el('small', {}, x.off || x.about) : null))));
}
