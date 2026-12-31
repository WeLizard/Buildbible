// The line of time under the window of a build: pause, the place, and the moments worth a look over it. The movement and the show have the same one.
import { button, el, number, redraw, setChildren } from '/static/kit/kit.mjs';

/** ``long``: seconds, 0 — there is nothing to play. ``marks``: [{at, title, mood, on}]. ``show(t)`` puts it to a moment, ``goes(on)`` turns the
 *  button: the line itself stays, or a hand that drags the place would lose it. */
export function timeLine({ label, long, plays, still = '', toggle, seek, marks = [], more = null }) {
  const range = el.range({ min: 0, max: long || 1, step: .01, value: 0, disabled: !long, 'aria-label': label }), time = el('output', {}, '');
  range.addEventListener('input', () => { const t = Number(range.value); seek(t); show(t); });
  function show(at) {
    const t = Math.min(at, long);
    range.value = t; range.style.setProperty('--b', `${long ? t / long * 100 : 0}%`);
    time.textContent = long ? `${number(t, 1)} из ${number(long, 1)} с` : still;
  }
  const flags = marks.map(m => el.action({ class: `bd-line-mark ${m.mood}`, style: `left:${Math.min(1, m.at / long) * 100}%`, title: m.title, 'aria-label': `${m.title}, ${number(m.at, 1)} с`, on: m.on }));
  const press = el('span', { class: 'bd-line-press' }), goes = on => { if (press.dataset.on !== String(on)) redraw(press, () => { press.dataset.on = String(on); setChildren(press, button(on ? 'Пауза' : 'Пуск', { class: 'is-small', disabled: !long, 'data-id': 'press', on: toggle }, on ? 'pause' : 'play')); }); };
  goes(plays);
  const node = el('div', { class: 'bd-line' }, el('div', { class: 'bd-line-row' }, press,
    el('span', { class: 'k-slider bd-line-range' }, range, flags.length ? el('span', { class: 'bd-line-marks' }, flags) : null), time, more));
  return { node, show, goes };
}
