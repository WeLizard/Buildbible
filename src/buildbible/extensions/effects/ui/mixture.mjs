// The panel «Примеси»: matters that are mixed into the effect in work. Each is a card with a switch and its strength; what they do is in admix.mjs.
import { button, el, setChildren, slider } from '/static/kit/kit.mjs';
import { admix, MATTERS, mixtureOf } from './admix.mjs';

const USUAL = 0.8, ORDER = ['storm', 'scourge', 'fire', 'ice', 'poison', 'water', 'light', 'void', 'glitch'];   // as people look for them; any other stands at the end

export function mixture(app) {
  const cards = new Map(), strength = Object.fromEntries(Object.keys(MATTERS).map(id => [id, USUAL]));
  let waits = 0;
  const put = (id, power, live = false) => app.edit(effect => admix(effect, id, power), { live, mixes: true });
  const many = el('span', { class: 'ef-mix-said', role: 'status' });
  const none = button('Убрать все', { class: 'is-small', on: () => app.edit(effect => { for (const id of Object.keys(mixtureOf(effect))) admix(effect, id, 0); return effect; }, { mixes: true }) });
  for (const [id, { title, about, dye }] of Object.entries(MATTERS).sort(([a], [b]) => (ORDER.indexOf(a) + 99) % 99 - (ORDER.indexOf(b) + 99) % 99)) {
    const on = el.action({ class: 'ef-mix-switch', title: about, on: () => put(id, mixtureOf(app.now().effect)[id] ? 0 : strength[id]) },
      el('span', { class: 'ef-mix-ball', 'aria-hidden': 'true', style: `--one:${dye.a};--two:${dye.b};--three:${dye.c};--four:${dye.d}` }), el('span', { class: 'ef-mix-words' }, el('b', {}, title), el('small', {}, about)));
    // the effect is mixed anew a moment after the hand has moved; letting go makes one step of it
    const power = slider('Сила', { min: 0.1, max: 1, step: 0.05, value: USUAL, say: v => `${Math.round(v * 100)} %`, change: v => { strength[id] = v; clearTimeout(waits); waits = setTimeout(() => put(id, v, true), 140); } });
    power.querySelector('input').setAttribute('aria-label', `Сила: ${title}`);
    power.addEventListener('change', () => { clearTimeout(waits); put(id, strength[id]); });
    cards.set(id, { on, power, node: el('div', { class: 'ef-mix-card' }, on, power) });
  }
  const list = el('div', { class: 'ef-mix-list' }), empty = el.note({ class: 'ef-mix-empty', hidden: true }, 'Сначала откройте эффект или добавьте слой: примеси меняют то, что уже есть.');
  setChildren(list, ...[...cards.values()].map(c => c.node));
  const node = el('section', { class: 'k-panel ef-mix', 'aria-label': 'Примеси', hidden: true }, el('div', { class: 'ef-mix-top' }, many, none), list, empty);

  function paint() {
    if (node.hidden) return;
    const { effect } = app.now(), said = mixtureOf(effect), locked = app.locked(), bare = !effect.layers.length;
    for (const [id, { on, power, node: card }] of cards) {
      const now = said[id] || 0;
      on.setAttribute('aria-pressed', String(Boolean(now))); on.disabled = locked || (bare && !now);
      card.classList.toggle('is-on', Boolean(now)); power.hidden = !now; power.querySelector('input').disabled = locked;
      if (now && now !== strength[id] && !card.contains(document.activeElement)) { strength[id] = now; power.set(now); }
    }
    const names = Object.keys(MATTERS).filter(id => said[id]).map(id => MATTERS[id].title.toLowerCase());
    many.textContent = names.length ? `Подмешано: ${names.join(', ')}` : 'Включи одну или несколько: они перекрасят сам эффект и добавят своё по его размеру';
    none.hidden = !names.length; none.disabled = locked; empty.hidden = !bare; list.hidden = bare;
  }
  return { node, paint };
}
