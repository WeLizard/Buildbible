// The pictures of a source: which of them are taken and how long each stands. They go into an archive or into an animation.
import { button, count, el, relabel, setChildren } from '/static/kit/kit.mjs';
import { zipOf } from '/static/kit/zip.mjs';
import * as R from './rules.mjs';

/** ``seek(p)`` hears a press on a picture, ``changed()`` — another choice or delay, ``build()`` asks for the animation, ``say(words, bad)``. */
export function framesPanel({ seek, changed, build, say }) {
  let set = null, last = -1, packing = false, cards = [];
  const title = el('h2', {}), list = el('ul', { class: 'vg-frames' }), all = button('Отметить все', { class: 'is-small', on: () => choose(set.frames.every(p => p.on) ? 'none' : 'all') }), second = button('Каждый второй', { class: 'is-small', title: 'Из отмеченных остаётся каждый второй', on: () => choose('second') });
  const every = el.textBox({ class: 'vg-delay', type: 'number', min: R.DELAY.min, max: R.DELAY.max, step: 10, 'aria-label': 'Сколько стоит каждый отмеченный кадр, миллисекунд' });
  every.addEventListener('change', () => { const ms = R.delayOf(every.value); if (ms === null) return; every.value = ms; set.frames.forEach((p, i) => { if (p.on) { p.ms = ms; cards[i].ms.value = ms; } }); paint(); changed(); });
  const pack = button('Скачать PNG (ZIP)', { class: 'is-small', title: 'Отмеченные кадры и сколько каждый стоит. Такой архив можно снова открыть здесь', on: () => zip() }, 'down'), make = button('Собрать GIF', { class: 'is-small', on: () => build() }, 'film');
  const node = el('section', { class: 'k-panel vg-frames-of', 'aria-label': 'Кадры', hidden: true }, el.panelHead(title, el('label', { class: 'vg-every' }, 'Каждому, мс', every), all, second, pack, make), list);

  function choose(what) { set.frames = R.ticked(set.frames, what); set.frames.forEach((p, i) => { cards[i].tick.checked = p.on; cards[i].node.toggleAttribute('data-off', !p.on); }); paint(); changed(); }
  function card(p, i) {
    const tick = el.check({ checked: p.on, 'aria-label': `Кадр ${i + 1}` }), ms = el('input', { class: 'vg-ms', type: 'number', min: R.DELAY.min, max: R.DELAY.max, step: 10, value: p.ms, 'aria-label': `Кадр ${i + 1}: сколько стоит, миллисекунд`, title: 'Сколько стоит кадр, миллисекунд' });
    tick.addEventListener('click', ev => {
      const on = tick.checked, [a, b] = ev.shiftKey && last >= 0 ? [Math.min(last, i), Math.max(last, i)] : [i, i];   // with Shift: all from the last pressed one to this
      for (let k = a; k <= b; k += 1) { set.frames[k].on = on; cards[k].tick.checked = on; cards[k].node.toggleAttribute('data-off', !on); }
      last = i; paint(); changed();
    });
    ms.addEventListener('change', () => { const now = R.delayOf(ms.value); if (now !== null) set.frames[i].ms = now; ms.value = set.frames[i].ms; paint(); changed(); });
    const one = el('li', { class: 'vg-frame', 'data-off': p.on ? null : '' }, el.action({ class: 'vg-frame-pic', title: 'Показать этот кадр', 'aria-label': `Показать кадр ${i + 1}`, on: () => seek(p) }, el('img', { src: p.small, alt: '', loading: 'lazy' })), el('div', {}, el('label', {}, tick, `Кадр ${i + 1}`), el('span', { class: 'vg-stands' }, ms, 'мс')));
    return { node: one, tick, ms };
  }
  function paint() {
    if (!set) return;
    const on = set.frames.filter(p => p.on);
    setChildren(title, 'Кадры', el('small', {}, `  ${set.name}, ${on.length === set.frames.length ? count(on.length, 'кадр', 'кадра', 'кадров') : `отмечено ${on.length} из ${set.frames.length}`}, ${R.moment(R.lengthOf(set.frames))}`));
    relabel(all, on.length === set.frames.length ? 'Снять все' : 'Отметить все'); second.disabled = on.length < 2; pack.disabled = !on.length || packing; make.disabled = !on.length;
    if (document.activeElement !== every) every.value = on.length && on.every(p => p.ms === on[0].ms) ? on[0].ms : '';
  }
  async function zip(from = set) {
    if (packing) return;
    packing = true; paint();
    try {
      const { rows, manifest, timing } = R.papersOf(from.frames, from.name, from.loop), kept = from.frames.filter(p => p.on), entries = [{ name: 'manifest.json', data: manifest }, { name: 'timing.csv', data: timing }];
      for (const [i, p] of kept.entries()) {
        const res = await fetch(p.url);
        if (!res.ok) throw new Error(`кадр ${i + 1} не прочитался`);
        entries.push({ name: rows[i].file, data: new Uint8Array(await res.arrayBuffer()) });
        if (i % 10 === 9) say(`Складываю архив: ${i + 1} из ${kept.length}`);
      }
      const url = URL.createObjectURL(zipOf(entries)), name = `${from.name.replace(/\.[^.]+$/, '')}-frames-${kept.length}.zip`;
      el('a', { href: url, download: name }).click(); setTimeout(() => URL.revokeObjectURL(url), 60000); say(`Архив готов: ${name}`);
    } catch (e) { say(`Архив не собран: ${e.message}`, true); }
    packing = false; paint();
  }
  return {
    node, zip,
    get set() { return set; },
    /** {job, name, params, loop, frames: [{file, url, small, t, ms, on}]} or null. */
    show(next) { set = next; last = -1; node.hidden = !set; cards = set ? set.frames.map(card) : []; setChildren(list, cards.map(c => c.node)); paint(); },
    at(t) { if (set) cards.forEach(({ node: one }, i) => one.toggleAttribute('data-now', t >= set.frames[i].t - .001 && t < (set.frames[i + 1]?.t ?? Infinity) - .001)); },
  };
}
