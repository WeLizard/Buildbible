// The knobs of what is in hand, as the person sees them: a sign, a word, a slider and a number. The same six for a layer, a group and the whole effect.
import { button, el, icon, setChildren, slider } from '/static/kit/kit.mjs';
import { clamp, round } from './effect.mjs';
import { coloursOf, readKnobs } from './knobs.mjs';
import { labelOf, names } from './node-kit.mjs';
import * as R from './rules.mjs';

const many = v => v.toLocaleString('ru-RU'), times = v => `${many(round(v, v < 10 ? 2 : 1))}×`, doubled = { to: v => Math.log2(v), from: at => 2 ** at };
/** A strength goes by its root: the slider is fine where little is changed. */
const rooted = most => ({ to: v => Math.sqrt(v / most) * 100, from: at => round((at / 100) ** 2 * most, 2) });
const counted = R.bendOf('particleCount'), GLOW = rooted(8), LAMP = rooted(20), SWATCHES = 8;

/** ``of`` — the name of what it reads in knobs.mjs, ``by`` — what it turns, ``bend`` — between the slider and the number. */
const KNOBS = [
  { of: 'size', sign: 'size', words: 'Размер', title: 'Всё сразу: и частицы, и то, как далеко они летят', min: -3.32, max: 3.32, step: 0.02, zero: 0, bend: doubled, say: times },
  { of: 'count', sign: 'many', words: 'Количество', title: 'Сколько частиц', min: 0, max: 1000, step: 1, zero: 0, bend: counted, say: many },
  { of: 'pace', sign: 'pace', words: 'Скорость', title: 'Во сколько раз быстрее идёт', min: -2, max: 2, step: 0.02, zero: 0, bend: doubled, say: times },
  { of: 'hue', sign: 'colour', words: 'Цвет', title: 'Поворот по радуге: тёмное остаётся тёмным, светлое светлым', min: -180, max: 180, step: 1, zero: 0, bend: { to: v => v, from: at => at }, say: v => (v ? `${v > 0 ? '+' : '−'}${Math.abs(v)}°` : 'свой') },
  { of: 'glow', sign: 'glow', words: 'Свечение', title: 'Насколько ярко светится само', min: 0, max: 100, step: 1, zero: 0, bend: GLOW, say: v => (v ? many(round(v, 2)) : 'нет') },
  { of: 'lamp', sign: 'lamp', words: 'Свет вокруг', title: 'Освещает пол, стены и соседние слои', min: 0, max: 100, step: 1, zero: 0, bend: LAMP, say: v => (v ? many(round(v, 2)) : 'нет') },
];

/** ``id`` — a layer, a group or '' for the whole effect. */
export function knobsPart(app, id) {
  const node = el('div', { class: 'ef-knobs' }), rows = new Map(), swatches = el('div', { class: 'ef-swatches', role: 'group', 'aria-label': 'Цвета слоя' });
  const back = button('Вернуть как было', { class: 'is-small ef-knobs-back', title: 'Все ручки — туда, где стояли', on: () => app.unturn() }, 'undo');
  const by = () => (app.hand?.id === id ? app.hand.by : {});
  for (const k of KNOBS) {
    /** What the number is multiplied by when the slider says ``to``. */
    const turn = to => {
      const now = readKnobs(app.now().effect, id), was = by();
      if (k.of === 'size') return to / (app.hand?.id === id ? readKnobs(app.hand.base, id).size : now.size);
      return k.of === 'count' ? (was.count ?? 1) * to / now.count : to;
    };
    const line = slider(k.words, { min: k.min, max: k.max, step: k.step, zero: k.zero, value: k.zero, title: k.title, say: at => k.say(k.bend.from(at)), change: at => app.turn({ [k.of]: turn(k.bend.from(at)) }) });
    line.addEventListener('change', () => app.commit());
    const row = el('div', { class: `ef-knob is-${k.of}` }, el('span', { class: 'ef-knob-sign', 'aria-hidden': 'true' }, icon(k.sign, 20)), line);
    rows.set(k.of, { k, line, row }); node.append(row); if (k.of === 'hue') node.append(swatches);
  }
  node.append(back);
  /** Every colour of a layer by itself: each is changed where it stands. */
  let painted = '';
  function paints(l) {
    const list = l ? coloursOf(l).slice(0, SWATCHES) : [], key = list.map(([name, , n]) => `${n?.id || ''}.${name}`).join();
    swatches.hidden = !list.length;
    if (key !== painted) {
      painted = key;
      setChildren(swatches, list.map(([name, , n], i) => {
        const words = n ? `${names[n.type]}: ${labelOf(n.type, name).toLowerCase()}` : 'Цвет слоя';
        return el('input', { type: 'color', title: words, 'aria-label': words, on: { change: () => app.commit(), input: ev => app.edit(() => {
          const one = app.layer(), at = coloursOf(one)[i]; if (!at) return;
          if (!at[2]) one.tint = ev.target.value; else one.flow = { ...one.flow, nodes: one.flow.nodes.map(m => (m.id === at[2].id ? { ...m, params: { ...m.params, [name]: ev.target.value } } : m)) };
        }, { live: true }) } });
      }));
    }
    list.forEach(([, value], i) => { const at = swatches.children[i]; if (at.value !== value.toLowerCase()) at.value = value; });
  }
  return { node, paint() {
    const now = readKnobs(app.now().effect, id), was = by(), said = { ...now, pace: now.pace ? was.pace ?? 1 : null, hue: now.hue ? was.hue ?? 0 : null, size: app.now().effect.kits?.[id] ? now.size : was.size ?? 1 };
    for (const [of, { k, line, row }] of rows) {
      const v = said[of]; row.hidden = v === null; if (row.hidden) continue;
      const slide = line.querySelector('input'), at = clamp(k.bend.to(v), k.min, k.max);
      if (document.activeElement === slide && slide.matches(':active')) { line.querySelector('.k-said').textContent = k.say(v); continue; }   // the hand leads it
      if (Math.abs(Number(slide.value) - at) > k.step * 0.51) line.set(at);
      line.querySelector('.k-said').textContent = k.say(v);
    }
    paints(app.layer()?.id === id ? app.layer() : null);
    back.hidden = !Object.keys(was).length || !changed(was);
  } };
}
const changed = by => Object.entries(by).some(([of, v]) => (of === 'hue' ? v !== 0 : of === 'glow' || of === 'lamp' ? v !== null : Math.abs(v - 1) > 1e-6));
