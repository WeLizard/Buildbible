// The line of time under the scene: a row for every layer with the four marks of its life, the beats of the effect, the second that is shown.
import { button, el, setChildren } from '/static/kit/kit.mjs';
import { layersTop, round, shiftLife } from './effect.mjs';
import * as R from './rules.mjs';

const FRAME = 1 / 60;

export function timelinePanel(app) {
  const shown = el('b', {}), all = el('span', {}), length = el.textBox({ class: 'ef-num', type: 'number', min: 0.05, max: 30, step: 0.01, 'aria-label': 'Длительность эффекта, с' });
  length.addEventListener('change', () => {
    const v = Number(length.value);
    if (!Number.isFinite(v) || v < 0.05 || v > 30) { length.value = app.now().effect.duration; return; }
    app.edit(effect => stretch(effect, round(v)));
  });
  /** Layers that lasted to the very end go on lasting to it; the others only give way when the end comes nearer. */
  function stretch(effect, to) {
    const was = effect.duration;
    effect.duration = to;
    for (const l of effect.layers) { if (l.end >= was - 1e-6 || l.end > to) l.end = to; if (l.start > l.end - 0.001) l.start = Math.max(0, round(l.end - 0.05)); }
  }
  const step = (words, title, act, sign) => button('', { class: 'is-small is-sign', title, 'aria-label': words, on: act }, sign);
  const ruler = el('div', { class: 'ef-ruler', role: 'slider', tabindex: '0', 'aria-label': 'Текущая секунда', 'aria-valuemin': '0' }), marks = el('div', { class: 'ef-marks' }), beats = el('div', { class: 'ef-beats' });
  ruler.append(marks, beats);
  const rows = el('div', { class: 'ef-rows' }), head = el('div', { class: 'ef-playhead', 'aria-hidden': 'true' }), field = el('div', { class: 'ef-field' }, ruler, rows, head);
  const node = el('section', { class: 'k-panel ef-time', 'aria-label': 'Лента времени' },
    el('div', { class: 'ef-head' }, el('span', { class: 'ef-pair' }, step('В начало', 'В начало', () => app.seek(0), 'first'), step('На кадр назад', 'На кадр назад', () => app.seek(app.time - FRAME), 'earlier'), step('На кадр вперёд', 'На кадр вперёд', () => app.seek(app.time + FRAME), 'later'), step('В конец', 'В конец', () => app.seek(app.now().effect.duration), 'last')),
      el('span', { class: 'ef-clock' }, shown, all), el('label', { class: 'ef-length' }, 'Длительность', length, 'с')), field);

  // ---- the hand on the line ----
  const track = () => ruler.getBoundingClientRect(), secondAt = ev => { const r = track(); return Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)) * app.now().effect.duration; };
  let held = null;
  /** ``act(second, seconds gone since the press)`` while the hand moves; ``done(moved)`` when it lets go. */
  function hold(node, ev, act, done = () => {}) {
    if (ev.button !== 0) return;
    ev.preventDefault(); node.setPointerCapture(ev.pointerId); node.focus?.({ preventScroll: true });
    const from = secondAt(ev);
    held = { id: ev.pointerId, node, act, done, from, moved: false };
  }
  field.addEventListener('pointermove', ev => { if (held?.id !== ev.pointerId) return; const at = secondAt(ev); if (at !== held.from) held.moved = true; if (held.moved) held.act(at, at - held.from); });
  const free = lost => ev => { if (held?.id !== ev.pointerId) return; const was = held; held = null; was.done(was.moved, lost); };
  field.addEventListener('pointerup', free(false)); field.addEventListener('pointercancel', free(true));
  const kept = (moved, lost) => { if (moved) { if (lost) app.revert(); else app.commit(); } };

  ruler.addEventListener('pointerdown', ev => { app.seek(secondAt(ev)); hold(ruler, ev, at => app.seek(at)); });
  ruler.addEventListener('keydown', ev => {
    const by = { ArrowLeft: -FRAME, ArrowRight: FRAME, ArrowDown: -FRAME, ArrowUp: FRAME, PageDown: -0.1, PageUp: 0.1 }[ev.key], to = ev.key === 'Home' ? 0 : ev.key === 'End' ? app.now().effect.duration : by && app.time + by;
    if (to === undefined || ev.altKey) return;
    ev.preventDefault(); app.seek(to);
  });

  function row(l) {
    const mine = () => app.now().effect.layers.find(x => x.id === l.id), name = el.action({ class: 'ef-row-name', on: () => app.choose(l.id) }), bar = el('div', { class: 'ef-bar', role: 'slider', tabindex: '0', 'aria-valuemin': '0' }), line = el('div', { class: 'ef-track' }, bar);
    bar.addEventListener('pointerdown', ev => { app.choose(l.id); if (app.locked() || app.linked(l.id)) return; const was = mine().start; hold(bar, ev, (at, by) => app.edit(effect => { const one = mine(); shiftLife(one, was + by - one.start, effect.duration); }, { live: true }), kept); });
    bar.addEventListener('keydown', ev => !app.linked(l.id) && arrows(ev, (effect, by) => shiftLife(mine(), by, effect.duration)));
    /** A hundredth of a second for a press of an arrow, a tenth with Shift. */
    function arrows(ev, act) {
      const by = { ArrowLeft: -0.01, ArrowRight: 0.01 }[ev.key];
      if (!by || ev.altKey) return;
      ev.preventDefault(); app.choose(l.id); app.edit(effect => act(effect, by * (ev.shiftKey ? 10 : 1)));
    }
    const marks = R.PARTS.map(([part, words]) => {
      const mark = el('span', { class: `ef-mark is-${part}`, role: 'slider', tabindex: '0', 'aria-valuemin': '0', 'data-part': part });
      mark.addEventListener('pointerdown', ev => { ev.stopPropagation(); app.choose(l.id); if (app.locked() || (part === 'start' && app.linked(l.id))) return; hold(mark, ev, at => app.edit(effect => R.putMark(mine(), part, at, effect.duration), { live: true }), kept); });
      mark.addEventListener('keydown', ev => !(part === 'start' && app.linked(l.id)) && arrows(ev, (effect, by) => R.putMark(mine(), part, R.marksOf(mine())[part] + by, effect.duration)));
      line.append(mark);
      return [part, words, mark];
    });
    line.addEventListener('pointerdown', ev => { if (ev.target === line) { app.seek(secondAt(ev)); hold(line, ev, at => app.seek(at)); } });
    return { id: l.id, node: el('div', { class: 'ef-row', 'data-layer': l.id }, name, line), set(one, duration) {
      const part = v => `${v / duration * 100}%`, at = R.marksOf(one), words = R.nameOf(one);
      if (name.textContent !== words) name.textContent = name.title = words;
      name.setAttribute('aria-pressed', String(app.chosen === one.id)); this.node.classList.toggle('is-off', !one.visible);
      bar.style.left = part(one.start); bar.style.width = part(one.end - one.start);
      bar.setAttribute('aria-label', `${words}: весь слой`); bar.setAttribute('aria-valuemax', round(duration - one.end + one.start)); bar.setAttribute('aria-valuenow', round(one.start)); bar.setAttribute('aria-valuetext', `с ${R.seconds(one.start)} по ${R.seconds(one.end)} с`);
      bar.style.setProperty('--in', `${(at.in - at.start) / Math.max(0.001, one.end - one.start) * 100}%`); bar.style.setProperty('--out', `${(at.out - at.start) / Math.max(0.001, one.end - one.start) * 100}%`);
      for (const [key, said, mark] of marks) { mark.style.left = part(at[key]); mark.setAttribute('aria-label', `${words}: ${said}`); mark.setAttribute('aria-valuemax', duration); mark.setAttribute('aria-valuenow', round(at[key])); mark.setAttribute('aria-valuetext', `${R.seconds(at[key])} с`); mark.title = `${said}: ${R.seconds(at[key])} с`; }
    } };
  }

  let list = [], drawn = '';
  function tick() {
    const { duration } = app.now().effect;
    shown.textContent = R.seconds(app.time); head.style.setProperty('--at', app.time / duration);
    ruler.setAttribute('aria-valuenow', round(app.time)); ruler.setAttribute('aria-valuetext', `${R.seconds(app.time)} с`);
  }
  app.ticked = tick;
  function numbers() {
    const { duration } = app.now().effect, wide = marks.clientWidth, key = `${duration}|${wide}`;
    if (!wide || key === drawn) return;
    drawn = key;
    const step = R.rulerStep(duration, wide), digits = step < 0.1 ? 2 : step < 1 && step !== 0.5 && step !== 0.1 && step !== 0.2 ? 2 : 1;
    setChildren(marks, R.ruler(duration, step).map(t => el('span', { style: `left:${t / duration * 100}%`, class: t === 0 ? 'is-first' : duration - t < step * 0.4 ? 'is-last' : null }, R.seconds(t, step >= 1 ? 0 : digits))));
  }
  new ResizeObserver(numbers).observe(marks);

  return { node, paint() {
    const { effect } = app.now(), order = layersTop(effect), locked = app.locked();
    if (order.map(l => l.id).join() !== list.map(r => r.id).join()) {
      const known = new Map(list.map(r => [r.id, r]));
      list = order.map(l => known.get(l.id) || row(l));
      setChildren(rows, list.map(r => r.node), order.length ? null : el.note({}, 'Слои появятся здесь.'));
    }
    order.forEach((l, i) => list[i].set(l, effect.duration));
    all.textContent = ` / ${R.seconds(effect.duration)} с`;
    if (document.activeElement !== length) length.value = round(effect.duration);
    length.disabled = locked; rows.classList.toggle('is-locked', locked);
    ruler.setAttribute('aria-valuemax', effect.duration);
    const parts = R.beatsOf(effect.layers);
    beats.style.height = `${(Math.max(-1, ...parts.map(b => b.line)) + 1) * 15 + 1}px`;
    setChildren(beats, parts.map(b => el('span', { class: `is-${b.id}`, style: `left:${b.from / effect.duration * 100}%;width:${(b.to - b.from) / effect.duration * 100}%;top:${b.line * 15}px`, title: `${b.words}: ${R.seconds(b.from)}–${R.seconds(b.to)} с` }, b.words)));
    beats.hidden = !beats.childElementCount;
    numbers(); tick();
  } };
}
