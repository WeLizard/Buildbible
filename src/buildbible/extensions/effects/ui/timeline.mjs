// The line of time under the scene: a row for every layer with the four marks of its life, the beats of the effect, the second that is shown.
import { button, el, icon, setChildren } from '/static/kit/kit.mjs';
import { ID } from './camera.mjs';
import { round, shiftLife } from './effect.mjs';
import { FORMAT } from './format.mjs';
import { ownKeys } from './follow.mjs';
import { dropKey, moveKey } from './keys.mjs';
import { nameInside, rowsOf, shiftTime } from './kits.mjs';
import * as R from './rules.mjs';

const FRAME = 1 / 60, [LEAST, MOST] = FORMAT.limits.duration;

/** ``playing`` and ``speed`` are the scene's: here they stand while the line is open. */
export function timelinePanel(app, { playing, speed }) {
  const shown = el('b', {}), all = el('span', {}), length = el.textBox({ class: 'ef-num', type: 'number', min: LEAST, max: MOST, step: 0.01, 'aria-label': 'Длительность эффекта, с' });
  length.addEventListener('change', () => {
    const v = Number(length.value);
    if (!Number.isFinite(v) || v < LEAST || v > MOST) { length.value = app.now().effect.duration; return; }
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
  playing.append(el('span', { class: 'ef-clock' }, shown, all));
  const node = el('section', { class: 'k-panel ef-time', 'aria-label': 'Лента времени' },
    el('div', { class: 'ef-head' }, playing, el('span', { class: 'ef-pair ef-steps' }, step('В начало', 'В начало', () => app.seek(0), 'first'), step('На кадр назад', 'На кадр назад', () => app.seek(app.time - FRAME), 'earlier'), step('На кадр вперёд', 'На кадр вперёд', () => app.seek(app.time + FRAME), 'later'), step('В конец', 'В конец', () => app.seek(app.now().effect.duration), 'last')),
      speed, el('label', { class: 'ef-length' }, 'Длительность', length, 'с')), field);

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

  /** The keys of a layer, of the camera or of the whole effect under its bar: a mark for each, drawn along the line, taken away with Delete. ``id`` — '' for the whole. */
  function keyLane(id, line) {
    const lane = el('div', { class: 'ef-keys' }), marks = []; line.append(lane);
    const owner = () => { const { effect } = app.now(); return id === ID ? effect.camera : id ? effect.layers.find(x => x.id === id) : effect; }, from = () => owner().start || 0, life = () => { const one = owner(); return one.end === undefined ? app.now().effect.duration : one.end - one.start; };
    function mark(i) {
      const node = el('span', { class: 'ef-key', role: 'slider', tabindex: '0', 'aria-valuemin': '0' }), mine = () => ownKeys(owner())[i];
      node.addEventListener('pointerdown', ev => {
        ev.stopPropagation(); app.choose(id); app.seek(from() + mine().at);
        if (app.locked()) return;
        const was = mine().at; let now = was;
        hold(node, ev, (at, by) => app.edit(() => { now = moveKey(owner(), now, was + by, life()); app.time = from() + now; }, { live: true }), kept);
      });
      node.addEventListener('keydown', ev => {
        if (app.locked() || ev.altKey) return;
        const by = { ArrowLeft: -0.01, ArrowRight: 0.01 }[ev.key];
        if (by) { ev.preventDefault(); app.choose(id); app.edit(() => { app.time = from() + moveKey(owner(), mine().at, mine().at + by * (ev.shiftKey ? 10 : 1), life()); }); }
        else if (ev.key === 'Delete' || ev.key === 'Backspace') { ev.preventDefault(); ev.stopPropagation(); app.edit(() => dropKey(owner(), mine().at)); line.parentElement.querySelector('.ef-row-name').focus(); }
        else if (ev.key === 'Enter') { ev.preventDefault(); app.choose(id); app.seek(from() + mine().at); }
      });
      return node;
    }
    return (one, duration, words) => {
      const keys = ownKeys(one);
      lane.classList.toggle('is-riding', Boolean(one.rides)); lane.title = one.rides ? `Едет за телом: ${one.rides}` : ''; lane.style.setProperty('--from', `${(one.start || 0) / duration * 100}%`); lane.style.setProperty('--to', `${(1 - (one.end ?? duration) / duration) * 100}%`);
      while (marks.length < keys.length) { marks.push(mark(marks.length)); lane.append(marks.at(-1)); }
      while (marks.length > keys.length) marks.pop().remove();
      keys.forEach((k, i) => {
        const at = (one.start || 0) + k.at, node = marks[i];
        node.hidden = at > (one.end ?? duration) + 1e-4; node.style.left = `${at / duration * 100}%`;
        node.setAttribute('aria-label', `${words}: ключ ${i + 1}`); node.setAttribute('aria-valuemax', round(one.end ?? duration)); node.setAttribute('aria-valuenow', round(at)); node.setAttribute('aria-valuetext', `${R.seconds(at)} с`); node.title = `Ключ: ${R.seconds(at)} с. Тяни вбок, Delete — удалить`;
        node.classList.toggle('is-now', app.chosen === id && Math.abs(app.time - at) < 0.003);
      });
      line.parentElement.classList.toggle('has-keys', keys.length > 0 || Boolean(one.rides));
    };
  }
  /** The picture of a layer beside its name, the same as in the list. */
  const pictureOf = () => { const thumb = el('canvas', { class: 'ef-row-thumb', 'aria-hidden': 'true' }); app.previews.add(thumb); return thumb; };
  /** A row of keys alone: the effect as a whole, the camera. */
  function keysRow(id, words, title, of) {
    const name = el.action({ class: 'ef-row-name', title, on: () => app.choose(id) }, words), line = el('div', { class: 'ef-track' }), node = el('div', { class: 'ef-row is-whole' }, el('span', { class: 'ef-row-head' }, el('span', { class: 'ef-row-thumb is-sign', 'aria-hidden': 'true' }, icon(id === ID ? 'camera' : 'layers', 15)), name), line), lane = keyLane(id, line);
    line.addEventListener('pointerdown', ev => { if (!ev.target.closest('.ef-key')) { app.seek(secondAt(ev)); hold(line, ev, at => app.seek(at)); } });
    return { node, set(effect) { const one = of(effect); name.setAttribute('aria-pressed', String(!app.layer() && !app.group() && (id === ID) === Boolean(app.moves.camera()))); node.hidden = !one; if (one) lane(one, effect.duration, words); } };
  }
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
    const lane = keyLane(l.id, line);
    line.addEventListener('pointerdown', ev => { if (ev.target === line || ev.target.classList.contains('ef-keys')) { app.seek(secondAt(ev)); hold(line, ev, at => app.seek(at)); } });
    const thumb = pictureOf();
    return { id: l.id, thumb, node: el('div', { class: 'ef-row', 'data-layer': l.id }, el('span', { class: 'ef-row-head' }, thumb, name), line), set({ one, home }, duration) {
      const part = v => `${v / duration * 100}%`, at = R.marksOf(one), words = (home && nameInside(home, one)) || R.nameOf(one);
      this.node.classList.toggle('is-inside', Boolean(home));
      if (name.textContent !== words) name.textContent = name.title = words;
      name.setAttribute('aria-pressed', String(app.chosen === one.id)); this.node.classList.toggle('is-off', !one.visible);
      bar.style.left = part(one.start); bar.style.width = part(one.end - one.start);
      bar.setAttribute('aria-label', `${words}: весь слой`); bar.setAttribute('aria-valuemax', round(duration - one.end + one.start)); bar.setAttribute('aria-valuenow', round(one.start)); bar.setAttribute('aria-valuetext', `с ${R.seconds(one.start)} по ${R.seconds(one.end)} с`);
      bar.style.setProperty('--in', `${(at.in - at.start) / Math.max(0.001, one.end - one.start) * 100}%`); bar.style.setProperty('--out', `${(at.out - at.start) / Math.max(0.001, one.end - one.start) * 100}%`);
      lane(one, duration, words);
      for (const [key, said, mark] of marks) { mark.style.left = part(at[key]); mark.setAttribute('aria-label', `${words}: ${said}`); mark.setAttribute('aria-valuemax', duration); mark.setAttribute('aria-valuenow', round(at[key])); mark.setAttribute('aria-valuetext', `${R.seconds(at[key])} с`); mark.title = `${said}: ${R.seconds(at[key])} с`; }
    } };
  }

  /** A group of layers in one row: its bar goes from the first beginning to the last end and carries all of them. */
  function groupRow({ id, matter }) {
    const name = el.action({ class: 'ef-row-name', on: () => app.choose(id) }), fold = el.action({ class: 'ef-fold', on: () => app.unfold(id) }, icon('right', 13)), bar = el('div', { class: 'ef-bar is-group', role: 'slider', tabindex: '0', 'aria-valuemin': '0' }), line = el('div', { class: 'ef-track' }, bar);
    const go = (by, more) => app.edit(effect => shiftTime(effect, app.before(), id, by), more);
    bar.addEventListener('pointerdown', ev => { app.choose(id); if (app.locked() || matter) return; hold(bar, ev, (at, by) => go(by, { live: true }), kept); });
    bar.addEventListener('keydown', ev => { const by = { ArrowLeft: -0.01, ArrowRight: 0.01 }[ev.key]; if (!by || ev.altKey || matter || app.locked()) return; ev.preventDefault(); app.choose(id); go(by * (ev.shiftKey ? 10 : 1)); });
    line.addEventListener('pointerdown', ev => { if (ev.target === line) { app.seek(secondAt(ev)); hold(line, ev, at => app.seek(at)); } });
    const thumb = pictureOf();
    return { id, thumb, node: el('div', { class: 'ef-row is-group', 'data-group': id }, el('span', { class: 'ef-row-head' }, thumb, name, fold), line), set({ group }, duration) {
      const from = Math.min(...group.layers.map(l => l.start)), to = Math.max(...group.layers.map(l => l.end)), open = app.opened.has(id);
      if (name.textContent !== group.title) name.textContent = name.title = group.title;
      name.setAttribute('aria-pressed', String(app.chosen === id)); this.node.classList.toggle('is-off', !group.layers.some(l => l.visible));
      fold.setAttribute('aria-expanded', String(open)); fold.setAttribute('aria-label', fold.title = open ? 'Свернуть группу' : 'Показать слои группы');
      bar.style.left = `${from / duration * 100}%`; bar.style.width = `${(to - from) / duration * 100}%`;
      bar.setAttribute('aria-label', `${group.title}: вся группа`); bar.setAttribute('aria-valuemax', round(duration - to + from)); bar.setAttribute('aria-valuenow', round(from)); bar.setAttribute('aria-valuetext', `с ${R.seconds(from)} по ${R.seconds(to)} с`);
    } };
  }

  const whole = keysRow('', 'Весь эффект', 'Двигать все слои сразу', effect => effect), lens = keysRow(ID, 'Камера', 'Двигать камеру', effect => effect.camera);
  let list = null, drawn = '';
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
    const { effect } = app.now(), locked = app.locked();
    const order = rowsOf(effect).flatMap(r => (r.layer ? [{ id: r.id, one: r.layer }] : [{ id: r.id, group: r }, ...(app.opened.has(r.id) ? r.layers.map(l => ({ id: l.id, one: l, home: r })) : [])]));
    if (order.map(l => l.id).join() !== list?.map(r => r.id).join()) {
      const known = new Map((list || []).map(r => [r.id, r])), kept = new Set(order.map(l => l.id)); for (const r of list || []) if (!kept.has(r.id)) app.previews.remove(r.thumb);
      list = order.map(l => known.get(l.id) || (l.group ? groupRow(l.group) : row(l.one)));
      setChildren(rows, order.length ? [lens.node, whole.node] : null, list.map(r => r.node), order.length ? null : el.note({}, 'Слои появятся здесь.'));
    }
    whole.set(effect); lens.set(effect); order.forEach((l, i) => list[i].set(l, effect.duration));
    let edited = false; order.forEach((l, i) => { if (app.previews.set(list[i].thumb, l.one ? [l.one] : l.group.layers, effect, app.now().home)) edited = true; }); app.previews.schedule(edited);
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
