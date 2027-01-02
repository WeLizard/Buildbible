// The flight of a group, as the person sets it: how long it goes, how high it climbs, whose hand it comes from. Where it begins and where it strikes is
// drawn on the scene by the hand (``aimOver``). What a shot is, aim.mjs knows.
import { button, el, slider } from '/static/kit/kit.mjs';
import { aim, flyFor, makeShot, partsOf, shotInHand, shotOf, stopShot, wayPoint } from './aim.mjs';
import { clamp, round } from './effect.mjs';

const number = (v, digits = 2) => v.toLocaleString('ru-RU', { maximumFractionDigits: digits });
const TIME = { to: v => Math.log2(v), from: at => round(2 ** at, 3) };

/** The part of the settings of a group: of one that is not thrown — the button that makes a shot of it. */
export function flightPart(app, id) {
  const kit = () => app.now().effect.kits?.[id], flies = Boolean(kit()?.flight);
  if (!flies) return { node: el('div', { class: 'ef-here' }, button('Запустить снарядом', { class: 'is-small', title: 'Группа полетит от своего места к цели, которую ставят на сцене. Слои с тактом «Каст» останутся в начале, с тактом «Попадание» сработают у цели', on: () => app.edit(effect => makeShot(effect, id)) })), paint() {} };
  const live = change => v => app.edit(effect => change(effect, v), { live: true });
  const long = slider('Время полёта', { min: -5, max: 2.4, step: 0.05, value: 0, say: v => `${number(TIME.from(v))} с`, title: 'От броска до попадания', change: live((effect, v) => flyFor(effect, id, TIME.from(v))) });
  const arc = slider('Дуга', { min: -3, max: 6, step: 0.1, value: 0, say: v => (v ? number(v) : 'прямо'), title: 'Насколько путь выгнут вверх или вниз', change: live((effect, v) => aim(effect, id, { arc: round(v, 2) })) });
  const wide = slider('Разброс', { min: 0, max: 3, step: 0.05, value: 0, say: v => (v ? number(v) : 'нет'), title: 'Насколько выстрелы очереди уходят друг от друга', change: live((effect, v) => aim(effect, id, { spread: round(v, 2) })) });
  for (const one of [long, arc, wide]) one.addEventListener('change', () => app.commit());
  const alone = el('div', { class: 'ef-here' }, el('span', { class: 'k-label' }, 'Отдельно'), partsOf(app.now().effect, id).map(([part, words]) => button(words, { class: 'is-small', title: 'Посмотреть и выгрузить одну эту часть: так её получит игра', on: () => app.apart(id, part) })));
  const hand = button('Бросает персонаж', { class: 'is-small', title: 'Поставить персонажа лицом к цели: каст пойдёт за его рукой, снаряд вылетит из неё', on: () => app.castByHand(id) });
  const node = el('div', { class: 'ef-aim' }, el('h3', {}, 'Полёт'), long, arc, wide, el('div', { class: 'ef-here' }, hand, button('Не бросать', { class: 'is-small', title: 'Слои вернутся к началу пути и останутся на месте', on: () => app.edit(effect => stopShot(effect, id)) })), el.note({}, 'Кружок «Цель» тяни на сцене: туда попадёт снаряд.'), alone);
  const put = (line, v) => { const input = line.querySelector('input'); if (!input.matches(':active') && Math.abs(Number(input.value) - v) > 0.01) line.set(v); };
  return { node, paint() {
    const shot = shotOf(app.now().effect, id); if (!shot) return;
    put(long, clamp(TIME.to(shot.long), -5, 2.4)); put(arc, shot.flight.arc); wide.hidden = !(shot.flight.shots > 1); put(wide, shot.flight.spread || 0);
  } };
}

/** The way of a shot over the scene, with a mark to drag at each end. ``draw`` makes a shape of the overlay. */
export function aimOver(app, view, draw, stage) {
  const line = draw('path', { class: 'ef-flight' }), ends = ['from', 'to'].map(end => {
    const hand = draw('circle', { class: 'ef-aim-hand', r: 15 }), mark = draw('path', { class: `ef-aim-mark is-${end}`, d: end === 'to' ? 'M-9 0A9 9 0 1 1 9 0A9 9 0 1 1 -9 0M0 -14V-4M0 4V14M-14 0H-4M4 0H14' : 'M-7 0A7 7 0 1 1 7 0A7 7 0 1 1 -7 0' }), words = draw('text', { class: 'ef-end-said', 'text-anchor': 'middle' });
    words.textContent = end === 'to' ? 'Цель' : 'Начало';
    hand.addEventListener('pointerdown', ev => {
      const id = shotInHand(app.now().effect, app.chosen), shot = ev.button === 0 && !app.locked() && shotOf(app.now().effect, id); if (!shot) return;
      const p = shot.flight[end], from = view.across(ev, null, p); if (!from) return;
      ev.preventDefault(); ev.stopPropagation(); hand.setPointerCapture(ev.pointerId); pull = { pointer: ev.pointerId, id, end, from, was: { ...p }, at: p, moved: false };
    });
    hand.addEventListener('pointermove', ev => {
      const to = pull?.pointer === ev.pointerId && view.across(ev, null, pull.was); if (!to) return;
      const { id, was, from } = pull, p = Object.fromEntries(['x', 'y', 'z'].map(c => [c, round(was[c] + to[c] - from[c], 2)]));
      if (!pull.moved && Math.hypot(...['x', 'y', 'z'].map(c => to[c] - from[c])) < 0.02) return;
      pull.moved = true; view.still(); app.edit(effect => aim(effect, id, { [pull.end]: p }), { live: true });
    });
    const free = lost => ev => { if (pull?.pointer === ev.pointerId) drop(lost); };
    hand.addEventListener('pointerup', free(false)); hand.addEventListener('pointercancel', free(true));
    return { end, hand, mark, words };
  });
  let pull = null;
  function drop(lost) { const was = pull; pull = null; if (was.moved) { if (lost) app.revert(); else { app.commit(); app.aimed(); } } }
  return { nodes: [line, ...ends.flatMap(e => [e.mark, e.words, e.hand])], get held() { return Boolean(pull); }, drop,
    paint() {
      const { effect } = app.now(), shot = app.locked() ? null : shotOf(effect, shotInHand(effect, app.chosen)), rides = shot?.cast.some(l => l.rides);
      line.toggleAttribute('hidden', !shot);
      for (const { end, hand, mark, words } of ends) {
        const off = !shot || (end === 'from' && rides); for (const n of [hand, mark, words]) n.toggleAttribute('hidden', off); if (off) continue;
        const { x, y, z } = shot.flight[end], p = view.onScreen(null, x, y, z), at = `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`;
        hand.setAttribute('transform', at); mark.setAttribute('transform', at); words.setAttribute('x', clamp(p.x, 30, stage.clientWidth - 30)); words.setAttribute('y', p.y + 30 > stage.clientHeight - 6 ? p.y - 20 : p.y + 30);
      }
      if (shot) line.setAttribute('d', Array.from({ length: 33 }, (_, i) => { const p = wayPoint(shot.flight, i / 32), s = view.onScreen(null, p.x, p.y, p.z); return `${i ? 'L' : 'M'}${s.x.toFixed(1)} ${s.y.toFixed(1)}`; }).join(''));
    } };
}
