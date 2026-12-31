// The common line of time: a row for every part of the face with the stretches where it is lively, its farthest moments (cyan) and the
// keys put by hand (amber). An opened row shows the courses of its channels, and there the keys are put and dragged.
// It keeps only what is seen of the time and which row is open; the track and the changes belong to the page.
import { button, el, icon, redraw, setChildren, slider } from '/static/kit/kit.mjs';
import { HEAD_FAR } from './edit.mjs';
import * as R from './rules.mjs';

const TALL = 190, EDGE = 12;

/** ``acts``: ``tools`` — buttons of the page for its head, ``seek(t)``, ``turn(kind, group)``, ``put(line, t, v, what)``, ``shift(line, t, {to, v, spread}, what, base)`` (``base`` — the changes a dragging has begun from), ``drop(line, t)``, ``title(channel)``,
 *  ``opened()`` is told when a row has been opened or shut. */
export function timeline(acts) {
  const S = { track: null, read: null, edit: null, length: 1, from: 0, to: 1, t: 0, open: '', line: null, key: null, both: true, lives: new Map(), hover: '' };
  const title = el('h2', {}, 'Лента времени'), time = el('output', { class: 'fv-time' });
  const zoom = [button('', { class: 'is-small is-sign', title: 'Показать больше времени', 'aria-label': 'Показать больше времени', on: () => near(.5) }, 'minus'), button('', { class: 'is-small is-sign', title: 'Приблизить (Ctrl и колесо)', 'aria-label': 'Приблизить', on: () => near(2) }, 'plus')];
  const axis = el('div', { class: 'fv-axis fv-strip', 'aria-hidden': 'true' }), rows = el('div', { class: 'fv-rows' }), head = el('i', { class: 'fv-playhead', 'aria-hidden': 'true' });
  const slide = el.range({ min: 0, max: 1, step: 'any', 'aria-label': 'Какая часть времени видна', on: { input: () => { const wide = S.to - S.from; S.from = Number(slide.value) * (S.length - wide); S.to = S.from + wide; paint(); } } }), pan = el('div', { class: 'fv-pan k-slider', hidden: true }, slide);
  const board = el('div', { class: 'fv-board' }, el('div', { class: 'fv-row fv-axis-row' }, el('span', { class: 'fv-name' }), axis), rows, head);
  const node = el('section', { class: 'k-panel fv-line', 'aria-label': 'Лента времени' }, el.panelHead(title, el('span', { class: 'fv-acts' }, acts.tools), time, el('span', { class: 'fv-zoom' }, zoom)), board, pan);
  const canvas = el('canvas', { class: 'fv-curves' }), keys = el('div', { class: 'fv-keys' }), names = el('ul', { class: 'fv-channels' }), tools = el('div', { class: 'fv-key-tools' }), field = el('div', { class: 'fv-field fv-strip' }, canvas, keys);
  const editor = el('div', { class: 'fv-editor' }, tools, names, field);

  const at = t => (t - S.from) / (S.to - S.from), moment = x => S.from + x * (S.to - S.from), frame = t => Math.min(S.track.n - 1, Math.max(0, Math.round(t * S.track.fps)));
  const placeOf = (ev, strip) => { const box = strip.getBoundingClientRect(); return Math.min(S.length, Math.max(0, moment((ev.clientX - box.left) / box.width))); };
  const sides = line => [line.c, line.pair].filter(Boolean);

  // ---- what is seen of the time ----
  function near(times, about = S.t >= S.from && S.t <= S.to ? S.t : (S.from + S.to) / 2) { if (S.track) { Object.assign(S, R.closer(S, S.length, times, about)); paint(); } }
  board.addEventListener('wheel', ev => {
    if (!S.track || !(ev.ctrlKey || ev.shiftKey || Math.abs(ev.deltaX) > Math.abs(ev.deltaY))) return;   // a plain wheel is for the page
    ev.preventDefault();
    if (ev.ctrlKey) { near(ev.deltaY < 0 ? 1.25 : .8, placeOf(ev, axis)); return; }
    const wide = S.to - S.from; S.from = Math.min(S.length - wide, Math.max(0, S.from + (ev.deltaX || ev.deltaY) / 600 * wide)); S.to = S.from + wide; paint();
  }, { passive: false });
  board.addEventListener('pointerdown', ev => {
    const strip = ev.target.closest('.fv-strip');
    if (!S.track || !strip || ev.button || ev.target.closest('.fv-dot')) return;
    strip.setPointerCapture(ev.pointerId); acts.seek(placeOf(ev, strip));
    const go = e => acts.seek(placeOf(e, strip)), end = () => { strip.removeEventListener('pointermove', go); };
    strip.addEventListener('pointermove', go); strip.addEventListener('pointerup', end, { once: true }); strip.addEventListener('pointercancel', end, { once: true });
  });

  // ---- the rows ----
  const sign = (kind, name, words, on, group) => el.action({ class: 'fv-turn', 'data-id': `${kind}-${group}`, title: words, 'aria-label': words, 'aria-pressed': String(on), on: () => acts.turn(kind, group) }, icon(name, 16));
  function rowOf([group, words, about]) {
    const life = S.lives.get(group), off = S.edit.off.includes(group), held = S.edit.held.includes(group), open = S.open === group, none = !life.channels.length;
    const own = [...new Set(S.edit.keys.filter(k => life.channels.includes(k.c)).map(k => k.t))].map(t => ({ t, c: S.edit.keys.filter(k => k.t === t && life.channels.includes(k.c)).map(k => k.c) }));
    const seen = t => t >= S.from - 1e-6 && t <= S.to + 1e-6, spans = off ? [] : R.spansOf(life, S.track.fps).filter(([a, b]) => b > S.from && a < S.to), tops = off ? [] : R.topsOf(life, S.track.fps).filter(k => seen(k.t) && !own.some(o => Math.abs(o.t - k.t) < .5 / S.track.fps));
    return el('div', { class: 'fv-row', 'data-id': group, 'data-off': off ? '' : null, 'data-held': held ? '' : null },
      el('span', { class: 'fv-name' }, sign('off', off ? 'unseen' : 'eye', off ? `${words}: вернуть движение` : `${words}: сделать спокойными`, off, group), sign('held', held ? 'lock' : 'unlock', held ? `${words}: ползунки снова действуют` : `${words}: не менять ползунками`, held, group),
        el.action({ class: 'fv-open', 'data-id': `open-${group}`, 'aria-expanded': String(open), disabled: none, title: none ? 'В этой дорожке их нет' : open ? 'Свернуть' : 'Показать каналы и ключи', on: () => show(open ? '' : group) }, el('span', {}, words), el('small', {}, about), icon(open ? 'up' : 'down', 14))),
      el('div', { class: 'fv-strip' }, blind('Лица не видно: движение здесь только угадано'),
        spans.map(([a, b]) => el('i', { class: 'fv-span', style: `left:${at(Math.max(a, S.from)) * 100}%;width:${(at(Math.min(b, S.to)) - at(Math.max(a, S.from))) * 100}%` })),
        tops.map(k => dot(k.t, `${R.clock(k.t)}: ${acts.title(k.c)}, ${R.valueWords(k.c, R.isHead(k.c) ? k.v * R.HEAD_WHOLE : k.v)}`, () => { acts.seek(k.t); if (S.open === group) choose(lineOf(k.c)); }, '', `top-${group}-${k.t}`)),
        off ? null : own.filter(k => seen(k.t)).map(k => dot(k.t, `${R.clock(k.t)}: ключ руками, ${acts.title(k.c[0])}`, () => { acts.seek(k.t); show(group, k.c[0], k.t); }, 'is-key', `key-${group}-${k.t}`))));
  }
  /** Hatched: the reader has not seen the face there. */
  const blind = words => R.unseenOf(S.read).filter(([a, b]) => b > S.from && a < S.to).map(([a, b]) => { const from = at(Math.max(a, S.from)); return el('i', { class: 'fv-blind', title: words, style: `left:${from * 100}%;width:${(at(Math.min(b, S.to)) - from) * 100}%` }); });
  const dot = (t, words, act, look, id) => el.action({ class: `fv-dot ${look}`, style: `left:${at(t) * 100}%`, title: words, 'aria-label': words, 'data-id': id, on: act });

  // ---- the opened row ----
  const lines = () => R.linesOf(S.track, S.open, S.both, acts.title), lineOf = c => lines().find(l => l.c === c || l.pair === c) || null;
  function show(group, channel = '', t = null) {
    S.open = group; S.line = null; S.key = null;
    if (group) {
      const all = lines(), now = channel ? lineOf(channel) : null;
      S.line = now || liveliest(all) || all[0] || null;
      if (S.line && t !== null) S.key = t;
    }
    paint(); acts.opened?.();
  }
  /** The channel that is the strongest at this moment: it is most likely the one to be put right. */
  function liveliest(all) { let best = null, most = .1; for (const l of all) { const v = Math.max(...sides(l).map(c => Math.abs(value(S.track, c)) / (R.isHead(c) ? R.HEAD_WHOLE : 1))); if (v > most) { most = v; best = l; } } return best; }
  const value = (track, c, t = S.t) => R.courseOf(track, c)[frame(t)] || 0;
  function choose(line, key = null) { S.line = line; S.key = key; paintEditor(); }
  const far = line => (R.isHead(line.c) ? HEAD_FAR : 1), low = line => (R.isHead(line.c) ? -HEAD_FAR : 0);
  const room = () => (S.open === 'head' ? Math.max(30, Math.ceil(Math.max(...R.channelsOf(S.track, 'head').map(c => R.courseOf(S.track, c).reduce((m, v) => Math.max(m, Math.abs(v)), 0))) / 10) * 10) : 1);
  const high = v => (S.open === 'head' ? (room() - v) / (2 * room()) : 1 - v) * (TALL - 2 * EDGE) + EDGE, valueAt = y => { const k = Math.min(1, Math.max(0, (y - EDGE) / (TALL - 2 * EDGE))); return S.open === 'head' ? room() - k * 2 * room() : 1 - k; };

  let strength = null, reach = null, strengthOf = '', dragging = false, drags = 0;
  function paintTools() {
    const { line } = S, stand = S.key ?? Math.round(S.t * S.track.fps) / S.track.fps, key = line && R.keyAt(S.edit, line.c, stand, S.track.fps), off = S.edit.off.includes(S.open);
    if (!line) { setChildren(tools, el.note({}, 'Выберите канал слева')); strengthOf = ''; return; }
    const id = `${S.open}/${line.c}/${line.pair}`;
    if (strengthOf !== id) {
      strengthOf = id;
      strength = slider(line.title, { min: low(line), max: far(line), step: R.isHead(line.c) ? 1 : .01, zero: 0, value: 0, say: v => R.valueWords(line.c, v), title: 'Сдвиньте — на этом кадре встанет ключ', change: v => acts.put(S.line, S.key ?? S.t, v, `value-${id}`) });
      reach = slider('Охват ключа', { min: .04, max: 1.5, step: .01, value: .25, say: v => `${v.toLocaleString('ru-RU', { maximumFractionDigits: 2 })} с`, title: 'За сколько секунд дорожка возвращается к своей', change: v => acts.shift(S.line, S.key ?? S.t, { spread: v }, `reach-${id}`) });
      const both = el.toggle({}, el.check({ checked: S.both, on: { change: ev => { S.both = ev.target.checked; strengthOf = ''; S.line = lineOf(S.line.c); paintEditor(); } } }), 'Обе стороны');
      setChildren(tools, strength, reach, S.open === 'head' ? null : both, button('Удалить ключ', { class: 'is-small fv-drop', title: 'Клавиша Delete', on: () => remove() }, 'trash'), el.note({ class: 'fv-key-note' }));
    }
    strength.set(value(S.track, line.c, stand)); reach.set(key?.spread ?? .25);
    strength.querySelector('input').disabled = off; reach.querySelector('input').disabled = !key || off; tools.querySelector('.fv-drop').disabled = !key;
    tools.querySelector('.fv-key-note').textContent = off ? 'Эта часть лица спокойна: включите её глазком, и ключи снова сыграют.' : key ? `Ключ на ${R.clock(stand)}` : `Кадр ${frame(stand) + 1}: ключа нет`;
  }
  function paintNames() {
    redraw(names, () => setChildren(names, lines().map(l => el('li', {}, el.action({ class: 'fv-channel', 'data-id': l.c, 'aria-pressed': String(S.line?.c === l.c), 'data-still': l.peak < .03 ? '' : null, on: { click: () => choose(l), pointerenter: () => { S.hover = l.c; draw(); }, pointerleave: () => { S.hover = ''; draw(); } } },
      el('span', {}, l.title), S.edit.keys.some(k => sides(l).includes(k.c)) ? el('i', { class: 'fv-mark', title: 'Есть ключи руками' }) : null, el('b', { 'data-c': l.c }))))));
    paintValues();
  }
  const paintValues = () => { for (const b of names.querySelectorAll('b')) b.textContent = R.valueWords(b.dataset.c, value(S.track, b.dataset.c)); };
  function paintKeys() {
    const { line } = S, own = line ? S.edit.keys.filter(k => k.c === line.c && k.t >= S.from - 1e-6 && k.t <= S.to + 1e-6) : [];
    redraw(keys, () => setChildren(keys, own.map((k, n) => { const b = dot(k.t, `Ключ ${R.clock(k.t)}, ${R.valueWords(k.c, k.v)}. Тяните, Delete — удалить`, () => { acts.seek(k.t); choose(S.line, k.t); }, 'is-key', `own-${n}`); b.style.top = `${high(k.v)}px`; b.setAttribute('aria-pressed', String(S.key !== null && Math.abs(S.key - k.t) < .5 / S.track.fps)); b.dataset.t = k.t; return b; })));
  }
  keys.addEventListener('pointerdown', ev => {
    const key = ev.target.closest('.fv-dot');
    if (!key || ev.button) return;
    ev.preventDefault();   // the page would begin to choose words
    let to = Number(key.dataset.t), moved = false;
    // every place is counted from what there was at the press: the keys he only passes over stay where they are
    const x = ev.clientX, y = ev.clientY, from = to, base = S.edit, what = `drag-${drags += 1}`;
    if (!base.keys.some(k => k.c === S.line.c && k.t === from)) return;
    dragging = true; field.setPointerCapture(ev.pointerId);   // the point itself is drawn anew at every move
    const go = e => {
      if (!moved && Math.hypot(e.clientX - x, e.clientY - y) < 4) return;
      moved = true;
      const box = field.getBoundingClientRect(), v = Math.min(far(S.line), Math.max(low(S.line), valueAt(e.clientY - box.top)));
      to = Math.round(Math.round(placeOf(e, field) * S.track.fps) / S.track.fps * 1e4) / 1e4;
      S.key = to; acts.shift(S.line, from, { to, v }, what, base);
    };
    const over = ['pointerup', 'pointercancel', 'lostpointercapture'], end = () => { field.removeEventListener('pointermove', go); for (const e of over) field.removeEventListener(e, end); dragging = false; acts.seek(to); choose(S.line, to); keys.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true }); };
    field.addEventListener('pointermove', go); for (const e of over) field.addEventListener(e, end);
  });
  keys.addEventListener('keydown', ev => {
    const key = ev.target.closest('.fv-dot'), t = Number(key?.dataset.t), own = key && S.edit.keys.find(k => k.c === S.line.c && k.t === t);
    if (!own) return;
    const step = (ev.shiftKey ? 5 : 1) * (R.isHead(own.c) ? 1 : .01), up = { ArrowUp: step, ArrowDown: -step }[ev.key], on = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
    if (!up && !on) return;
    ev.preventDefault(); ev.stopPropagation();
    const to = on ? R.freeFrame(S.edit, sides(S.line), t, on, S.track.fps, S.length) : t;
    acts.shift(S.line, t, { to, v: Math.min(far(S.line), Math.max(low(S.line), own.v + (up || 0))) }, `nudge-${own.c}`);
    S.key = Math.round(Math.round(to * S.track.fps) / S.track.fps * 1e4) / 1e4; acts.seek(S.key); paintEditor(); keys.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
  });
  field.addEventListener('dblclick', ev => { if (ev.target.closest('.fv-dot') || !S.line || S.edit.off.includes(S.open)) return; const t = placeOf(ev, field); acts.put(S.line, t, valueAt(ev.clientY - field.getBoundingClientRect().top)); choose(S.line, Math.round(t * S.track.fps) / S.track.fps); });

  /** The courses of the opened row: the chosen one bright, with what it was before the changes; the others stand behind it. */
  function draw() {
    const w = field.clientWidth, dense = devicePixelRatio || 1;
    if (!S.open || !w) return;
    if (canvas.width !== Math.round(w * dense)) { canvas.width = Math.round(w * dense); canvas.height = Math.round(TALL * dense); }
    const g = canvas.getContext('2d'), x = i => at(i / S.track.fps) * w, first = Math.max(0, Math.floor(S.from * S.track.fps) - 1), last = Math.min(S.track.n - 1, Math.ceil(S.to * S.track.fps) + 1), colour = name => getComputedStyle(node).getPropertyValue(name);
    g.setTransform(dense, 0, 0, dense, 0, 0); g.clearRect(0, 0, w, TALL);
    g.strokeStyle = colour('--line-soft'); g.lineWidth = 1; g.beginPath();
    for (const v of S.open === 'head' ? [-room(), 0, room()] : [0, .5, 1]) { const y = Math.round(high(v)) + .5; g.moveTo(0, y); g.lineTo(w, y); }
    g.stroke();
    const course = (track, c, look, wide, dash = []) => { const all = R.courseOf(track, c); g.strokeStyle = look; g.lineWidth = wide; g.setLineDash(dash); g.beginPath(); for (let i = first; i <= last; i += 1) g[i === first ? 'moveTo' : 'lineTo'](x(i), high(all[i])); g.stroke(); g.setLineDash([]); };
    const chosen = S.line ? sides(S.line) : [], hover = S.hover && lineOf(S.hover);
    for (const c of R.channelsOf(S.track, S.open)) if (!chosen.includes(c)) course(S.track, c, colour('--line-strong'), 1);
    if (hover && !chosen.includes(hover.c)) course(S.track, hover.c, colour('--paper-dim'), 1.5);
    if (chosen.length && S.track !== S.read) course(S.read, chosen[0], colour('--graphite'), 1.2, [4, 4]);
    chosen.slice(1).forEach(c => course(S.track, c, colour('--chosen-edge'), 1.4)); if (chosen.length) course(S.track, chosen[0], colour('--link'), 2);
  }
  function paintEditor() { if (!S.open) return; paintTools(); paintNames(); paintKeys(); draw(); }
  function remove() { if (S.line) { acts.drop(S.line, S.key ?? S.t); S.key = null; paintEditor(); names.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true }); } }

  // ---- the whole ----
  function paint() {
    const has = Boolean(S.track);
    node.toggleAttribute('data-empty', !has); for (const b of zoom) b.disabled = !has;
    if (!has) { setChildren(axis); setChildren(rows, el('p', { class: 'fv-none' }, 'Здесь встанут брови, глаза, рот и поворот головы, когда лицо будет прочитано.')); head.hidden = true; pan.hidden = true; time.textContent = ''; return; }
    if (S.open && !R.channelsOf(S.track, S.open).length) S.open = '';
    if (S.open) S.line = S.line ? lineOf(S.line.c) || lines()[0] || null : S.line;
    S.lives = new Map(R.ROWS.map(([g]) => [g, R.lifeOf(S.track, g)]));
    setChildren(axis, blind(''), R.marksOf(S.from, S.to, Math.max(3, Math.min(9, Math.floor(axis.clientWidth / 80)))).map(t => el('span', { style: `left:${at(t) * 100}%`, 'data-first': at(t) < .02 }, S.length < 60 ? `${t.toLocaleString('ru-RU')} с` : R.clock(t).split(',')[0])));
    redraw(rows, () => {
      const all = R.ROWS.map(rowOf), under = all.findIndex(r => r.dataset.id === S.open);
      if (under < 0) { setChildren(rows, all); return; }
      // the editor stays in its place while the rows round it are drawn anew: taken out for a moment, it would drop the slider or the key he is dragging
      if (editor.parentNode !== rows) setChildren(rows, editor);
      for (const n of [...rows.children]) if (n !== editor) n.remove();
      editor.before(...all.slice(0, under + 1)); editor.after(...all.slice(under + 1));
    });
    const wide = S.to - S.from; pan.hidden = wide > S.length - 1e-3; slide.value = String(S.from / Math.max(1e-6, S.length - wide));
    paintEditor(); moveHead();
  }
  function moveHead() {
    const x = at(S.t); head.hidden = !S.track || x < -1e-6 || x > 1 + 1e-6; head.style.setProperty('--x', String(x));
    if (S.track) time.textContent = `${R.clock(S.t)} из ${R.clock(S.length)}, ${Math.round(S.track.fps * 100) / 100} к/с`.replace('.', ',');
  }
  new ResizeObserver(() => { if (S.track) paint(); }).observe(board);

  return {
    node, get open() { return S.open; }, get line() { return S.line; }, get key() { return S.key; }, remove,
    show(group) { if (S.track) show(group || R.ROWS.map(([g]) => [g, S.lives.get(g).strength[frame(S.t)] || 0]).filter(([g]) => S.lives.get(g).channels.length).sort((a, b) => b[1] - a[1])[0][0]); },
    shut() { if (S.open) show(''); },
    /** The opened row is seen as a whole: a curve is put right by dragging, and a half of it cannot be dragged. */
    reveal() { editor.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); },
    /** ``anew``: another track, not the same one with other changes: the whole of it is seen. */
    set({ track, read, edit, anew = false }) {
      Object.assign(S, { track, read, edit });
      if (track) { S.length = Math.max(1 / track.fps, track.n / track.fps); if (anew) { Object.assign(S, { from: 0, to: S.length, line: null, key: null, open: '' }); strengthOf = ''; } S.to = Math.min(S.to, S.length); }
      paint();
    },
    at(t) {
      S.t = Math.min(S.length, Math.max(0, t));
      if (!S.track) return;
      if (S.t > S.to || S.t < S.from) { const wide = S.to - S.from; S.from = Math.min(S.length - wide, Math.max(0, S.t - (S.t > S.to ? 0 : wide * .1))); S.to = S.from + wide; paint(); return; }
      if (S.key !== null && !dragging && Math.abs(S.key - S.t) > .75 / S.track.fps) S.key = null;
      moveHead();
      if (S.open && !dragging) { paintValues(); paintTools(); }
    },
  };
}
