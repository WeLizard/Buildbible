// «Лицо» of a build: ready faces and sounds of speech with small pictures of this very face, a line of time that tries them one after
// another, sliders by the parts of the face. The points the program has read it by are put right in build-marks.mjs.
import { button, chips, el, segmented, slider, slides } from '/static/kit/kit.mjs';
import { marksDesk } from './build-marks.mjs';
import { moodsDesk, share } from './build-moods.mjs';
import * as R from './build-rules.mjs';

const HALVES = [['both', 'Обе стороны'], ['Left', 'Левая', null, 'Левая у самого персонажа'], ['Right', 'Правая', null, 'Правая у самого персонажа']];
const strongest = list => list.reduce((a, b) => (Math.abs(b) > Math.abs(a) ? b : a), 0);
const oneSide = (shapes, side) => (side === 'both' ? shapes : Object.fromEntries(Object.entries(shapes).filter(([k]) => !k.endsWith(side === 'Left' ? 'Right' : 'Left'))));

/** ``said()`` is told when what the panels show has changed, ``changed({points, alone, mirror})`` when he has set the points of the face otherwise:
 *  {name: [x, y, z]}, and whether one side also sets the other; ``null`` — as it was. */
export function faceDesk({ scene, said, changed }) {
  const S = { lang: null, report: null, key: '', on: false, id: '', share: 1, side: 'both', hand: {}, bare: {}, time: null, plays: false, blinks: false, moved: {}, pairs: { made: true, now: true }, open: new Set(['Веки и взгляд', 'Губы и челюсть']), last: 0 };
  const moods = moodsDesk(scene, () => S.report?.points || []);
  let clock = null, calm = null;

  const ready = () => moods.find(S.id);
  const hand = () => R.mixFace({ ready: oneSide(ready()?.shapes || {}, S.side), share: S.share, hand: S.hand, bare: S.bare });
  const now = () => (marks.on ? {} : S.time === null ? hand() : R.faceAt(S.stops, S.time));
  const put = () => scene.face(S.blinks && !marks.on ? R.blinked(now(), R.blinkAt(performance.now() / 1000)) : now());
  /** Called before every frame: the time goes on, and the points stand at their places. */
  function tick() {
    const at = performance.now() / 1000, gone = Math.min(.1, at - S.last);
    S.last = at;
    if (S.plays) { S.time += gone; if (S.time >= R.lengthOf(S.stops)) { S.time = R.lengthOf(S.stops) - 1e-3; S.plays = false; said(); } }
    if (S.plays || S.blinks) put();
    if (S.plays) clock?.();
    if (marks.on) marks.follow();
  }

  // ---- the points ----
  const marks = marksDesk({ scene, said, changed, before: moods.before });
  function points(on) {
    S.plays = false;
    if (on) { S.id = ''; S.time = null; marks.open({ report: S.report, moved: S.moved, pairs: S.pairs.made, now: S.pairs.now, still: () => scene.face({}) }); } else marks.close();
    put(); said();
  }
  const leavePoints = () => { if (marks.on) marks.close(); };

  // ---- what he does ----
  const still = () => !S.id && S.time === null && !Object.keys(S.hand).length && !Object.keys(S.bare).length;
  const touch = () => { S.time = null; S.plays = false; leavePoints(); put(); if (calm) calm.hidden = still(); };
  const pick = id => { S.id = S.id === id && S.time === null ? '' : id; S.share = 1; touch(); said(); };
  const go = t => { S.time = t; S.plays = false; leavePoints(); put(); said(); };
  const stopTime = i => i * (R.COME + R.STAY) + R.COME;
  const bare = () => { S.id = ''; S.share = 1; S.hand = {}; S.bare = {}; touch(); said(); };

  return {
    /** A face stands in the window: ``report`` of the take, null for a file of his own; ``moved``: points he has moved and not made yet;
     *  ``pairs`` = {made, now}: whether one side set the other when the face was made, and whether it does since. */
    async show(key, report, moved = {}, pairs = { made: true, now: true }) {
      S.lang = await moods.load();
      S.stops ||= R.stopsOf(S.lang);
      const same = S.on && S.key === key && S.report === report;
      if (S.key !== key) Object.assign(S, { id: '', share: 1, hand: {}, bare: {}, time: null, plays: false });
      if (S.key !== key || S.report !== report) leavePoints();
      Object.assign(S, { key, report, on: true, moved: { ...moved }, pairs });
      scene.tick = tick;
      if (marks.on) marks.open({ report, moved: S.moved, pairs: pairs.made, now: pairs.now });
      put();
      if (!same) said();
    },
    leave() { if (!S.on) return; Object.assign(S, { on: false, plays: false }); marks.close(); scene.tick = null; },
    get on() { return S.on && Boolean(scene.figure); },
    get has() { return Boolean(scene.figure?.faces.size); },
    get dots() { return marks.on; },
    /** The panel to the left while the points are set: the hint and the parts of the face. */
    guide: () => marks.panel(),
    get title() { return marks.on ? ['разметка', marks.title].filter(Boolean).join(': ') : S.time !== null ? S.stops[R.stopAt(S.stops, S.time)].title.toLowerCase() : ready()?.title.toLowerCase() || ''; },
    /** The panel to the left: ready faces and sounds. */
    cards() {
      const at = S.time === null ? S.id : S.stops[R.stopAt(S.stops, S.time)].id;
      return moods.cards({ key: S.key, now: now(), on: f => at === f.id, strong: S.time === null ? share(S.share) : '', pick });
    },
    /** The line of time under the window. */
    line() {
      const long = R.lengthOf(S.stops), i = S.time === null ? -1 : R.stopAt(S.stops, S.time), range = el.range({ min: 0, max: long, step: .01, value: S.time ?? 0, 'aria-label': 'Место на шкале' }), time = el('output', {}, '');
      const buttons = S.stops.map((s, n) => el.action({ class: 'bd-stop', 'aria-pressed': String(n === i), on: () => go(stopTime(n)) }, s.title));
      const show = () => { const t = S.time ?? 0, n = S.time === null ? -1 : R.stopAt(S.stops, t); range.value = t; range.style.setProperty('--b', `${t / long * 100}%`); time.textContent = `${t.toFixed(1).replace('.', ',')} из ${long} с`; buttons.forEach((b, k) => b.setAttribute('aria-pressed', String(k === n))); };
      range.addEventListener('input', () => { S.time = Math.min(long - 1e-3, Number(range.value)); S.plays = false; put(); show(); });
      range.addEventListener('change', said);
      clock = show; show();
      const row = slides(el('div', { class: 'bd-stops' }, buttons), 'Шкала');
      return el('div', { class: 'bd-line' }, el('div', { class: 'bd-line-row' },
        button(S.plays ? 'Пауза' : 'Проиграть всё', { class: 'is-small', on: () => { leavePoints(); if (S.time === null || S.time >= long - .01) S.time = 0; S.plays = !S.plays; put(); said(); } }, S.plays ? 'pause' : 'play'),
        button('', { class: 'is-small is-sign', title: 'Предыдущее', 'aria-label': 'Предыдущее', disabled: i < 1, on: () => go(stopTime(i - 1)) }, 'back'), button('', { class: 'is-small is-sign', title: 'Следующее', 'aria-label': 'Следующее', disabled: i >= S.stops.length - 1, on: () => go(stopTime(i + 1)) }, 'next'),
        el('span', { class: 'k-slider bd-line-range' }, range), time, chips('Ещё', [['blink', 'Моргать', 'Веки закрываются сами раз в несколько секунд']], S.blinks ? ['blink'] : [], list => { S.blinks = list.length > 0; put(); })), row);
    },
    /** The panel to the right: how strong, which side, and every part by itself. */
    knobs() {
      const f = ready(), sides = S.side === 'both' ? [0, 1] : [S.side === 'Left' ? 0 : 1];
      const strong = f ? slider(f.sound ? `Звук «${f.title}»` : f.title, { min: 0, max: 1, step: .01, value: S.share, say: share, change: v => { S.share = v; touch(); steps.set(String(v)); } }) : null;
      const steps = f ? segmented('Сила', [['0', '0'], ['0.5', '½'], ['1', '1']], String(S.share), v => { S.share = Number(v); strong.set(S.share); touch(); }) : null;
      const groups = R.KNOBS.map(([title, list]) => fold(title, list.filter(k => k.shapes.some(x => scene.figure.faces.has(x))).map(k => slider(k.title, { min: k.less ? -1 : 0, max: 1, step: .01, zero: 0, value: strongest(sides.map(i => S.hand[k.id]?.[i] || 0)), say: share,
        change: v => { const was = S.hand[k.id] || [0, 0]; S.hand[k.id] = k.own ? was.map((x, i) => (sides.includes(i) ? v : x)) : [v, v]; if (S.hand[k.id].every(x => !x)) delete S.hand[k.id]; touch(); } }))));
      const bad = new Map((S.report?.shapes || []).filter(x => x.state !== 'ok').map(x => [x.id, x.note])), names = [...scene.figure.faces.keys()].sort((a, b) => bad.has(b) - bad.has(a));
      calm = button('Лицо в покое', { class: 'is-small', hidden: still(), title: 'Снять эмоцию и все ползунки', on: bare }, 'undo');
      return el('div', { class: 'bd-knobs' }, el('div', { class: 'bd-knobs-head' }, el('div', { class: 'bd-knobs-top' }, el('h3', {}, f ? 'Сила' : 'Лицо по частям'), calm), segmented('Сторона лица', HALVES, S.side, id => { S.side = id; touch(); said(); })), strong ? el('div', { class: 'bd-strong' }, strong, steps) : null, groups,
        fold(`Все формы: ${names.length}`, names.map(name => { const s = slider(R.shapeWords(S.lang, name), { min: 0, max: 1, step: .01, value: S.bare[name] || 0, say: share, title: bad.get(name) || name, change: v => { if (v) S.bare[name] = v; else delete S.bare[name]; touch(); } }); s.classList.toggle('is-odd', bad.has(name)); return s; }), 'all'));
    },
    /** The shape the program is not sure of, at its full. */
    try(name) { S.id = ''; S.hand = {}; S.bare = { [name]: 1 }; touch(); said(); },
    points, near: moods.near,
    get lang() { return S.lang; },
    get canPoint() { return Boolean(S.report?.points?.length && S.report.frame && scene.figure); },
  };
  /** A group that is folded and stays as he left it. */
  function fold(title, list, id = title) {
    if (!list.length) return null;
    const node = el('details', { class: 'bd-fold', open: S.open.has(id) }, el('summary', {}, title), el('div', { class: 'bd-sliders' }, list));
    node.addEventListener('toggle', () => { if (node.open) S.open.add(id); else S.open.delete(id); });
    return node;
  }
}
