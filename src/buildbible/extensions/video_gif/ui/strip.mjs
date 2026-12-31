// The strip of the source: its pictures from end to end, two handles that cut a stretch out, the moment that is on the screen.
import { el } from '/static/kit/kit.mjs';
import { moment } from './rules.mjs';

const HIGH = 46;

/** ``change(range, side)`` hears every move of a handle, ``seek(t)`` a press on the strip, ``drag(on)`` that a hand holds something. */
export function strip({ change, seek }) {
  let long = 0, step = 1 / 24, range = { from: 0, to: 0 }, held = null, turn = 0;
  const canvas = el('canvas', { class: 'vg-strip-pics', 'aria-hidden': 'true' }), before = el('i', { class: 'vg-cut' }), after = el('i', { class: 'vg-cut' }), frame = el('i', { class: 'vg-kept' }), head = el('i', { class: 'vg-head' });
  const handle = (side, words) => {
    const node = el('span', { class: `vg-hand is-${side}`, role: 'slider', tabindex: 0, 'aria-label': words, title: `${words}: тяните или стрелками, с Shift быстрее` });
    node.addEventListener('keydown', ev => {
      const n = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageUp: 10, PageDown: -10 }[ev.key], end = { Home: 0, End: long }[ev.key];
      if (!n && end === undefined) return;
      ev.preventDefault(); ev.stopPropagation(); move(side, end ?? range[side] + n * step * (ev.shiftKey ? 10 : 1));
    });
    return node;
  };
  const from = handle('from', 'Начало отрезка'), to = handle('to', 'Конец отрезка');
  const lane = el('div', { class: 'vg-lane' }, canvas, before, after, frame, head, from, to);
  const said = { from: el('b', {}), to: el('b', {}), long: el('span', {}) }, node = el('div', { class: 'vg-strip' }, lane, el('div', { class: 'vg-strip-said' }, said.from, said.long, said.to));
  const share = t => (long ? Math.min(1, Math.max(0, t / long)) * 100 : 0), time = ev => { const box = lane.getBoundingClientRect(); return Math.min(1, Math.max(0, (ev.clientX - box.left) / box.width)) * long; };

  function move(side, t) {
    const least = Math.min(step, long), next = side === 'from' ? { ...range, from: Math.min(Math.max(0, t), range.to - least) } : { ...range, to: Math.max(Math.min(long, t), range.from + least) };
    if (next.from === range.from && next.to === range.to) return;
    range = next; paint(); change({ ...range }, side);
  }
  function paint() {
    const a = share(range.from), b = share(range.to);
    before.style.width = `${a}%`; after.style.left = `${b}%`; frame.style.left = `${a}%`; frame.style.width = `${b - a}%`; from.style.left = `${a}%`; to.style.left = `${b}%`;
    for (const [side, hand] of [['from', from], ['to', to]]) { hand.setAttribute('aria-valuemin', 0); hand.setAttribute('aria-valuemax', long.toFixed(2)); hand.setAttribute('aria-valuenow', range[side].toFixed(2)); hand.setAttribute('aria-valuetext', moment(range[side])); said[side].textContent = moment(range[side]); }
    said.long.textContent = range.from <= 0 && range.to >= long ? 'Весь ролик' : `Отрезок ${moment(range.to - range.from)}`;
  }
  lane.addEventListener('pointerdown', ev => {
    if (ev.button || !long) return;
    ev.preventDefault();
    const hand = ev.target.closest('.vg-hand'); held = hand === from ? 'from' : hand === to ? 'to' : 'seek';
    (hand || lane).focus?.({ preventScroll: true }); lane.setPointerCapture(ev.pointerId);
    if (held === 'seek') seek(time(ev));
  });
  lane.addEventListener('pointermove', ev => { if (held === 'seek') seek(time(ev)); else if (held) move(held, time(ev)); });
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) lane.addEventListener(name, () => { held = null; });

  /** Pictures of the source along the strip, as many as fit. */
  async function pictures(view, shape) {
    const mine = turn += 1, wide = lane.clientWidth, dense = Math.min(2, devicePixelRatio || 1);
    canvas.width = Math.round(wide * dense); canvas.height = Math.round(HIGH * dense);
    if (!view || !long || !wide) return;
    const cell = Math.max(24, HIGH * shape), n = Math.max(1, Math.min(40, Math.ceil(wide / cell))), g = canvas.getContext('2d'), w = canvas.width / n;
    await view.pictures(Array.from({ length: n }, (_, i) => (i + .5) / n * long), (i, picture, pw, ph) => {
      const k = Math.max(w / pw, canvas.height / ph), sw = w / k, sh = canvas.height / k;
      g.drawImage(picture, (pw - sw) / 2, (ph - sh) / 2, sw, sh, i * w, 0, w, canvas.height);
    }, () => mine === turn);
  }
  return {
    node, pictures,
    set(seconds, frameLong, at) { long = seconds; step = frameLong; range = { from: Math.min(at.from, seconds), to: Math.min(at.to || seconds, seconds) }; node.hidden = !long; paint(); },
    at(t) { head.style.left = `${share(t)}%`; },
  };
}
