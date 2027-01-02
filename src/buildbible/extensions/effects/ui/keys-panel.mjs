// «Движение»: the keys of the layer in hand, or of the whole effect when none is. The second on the line of time is the one a value is written at.
import { button, choicesOf, el, slider } from '/static/kit/kit.mjs';
import { cameraAt, ID } from './camera.mjs';
import { clamp, round } from './effect.mjs';
import { addMove, CAMERA, channelsOf, dropKey, EASES, isCloud, keyed, keyNear, LAYER, MOVES, poseAt, putKey, SHOTS, wholeAt } from './keys.mjs';
import { layWay, led, trailPoint } from './particles.mjs';

const WORDS = { x: ['Вправо'], y: ['Вверх'], z: ['К зрителю'], scale: ['Размер', '×'], wide: ['Вширь', '×'], tall: ['Ввысь', '×'], turn: ['Поворот', '°'], seen: ['Видимость', '%'] };
const EYE = { away: ['Расстояние'], around: ['Вокруг', '°'], rise: ['Сверху', '°'], x: ['Вправо'], y: ['Вверх'], z: ['К зрителю'], lens: ['Угол обзора', '°'], roll: ['Наклон', '°'], shake: ['Тряска', '%'] }, SIX = ['away', 'around', 'rise', 'x', 'y', 'z'];
const WAYS = { smooth: 'Плавно', linear: 'Ровно', in: 'Разгоняется', out: 'Тормозит', back: 'С перехлёстом', bounce: 'Отскакивает', spring: 'Пружинит', hold: 'Стоит, потом скачок' };
const PICTURES = new Set(['billboard', 'plane3d', 'symbol3d']), MAIN = ['x', 'y', 'scale', 'turn', 'seen'];

/** What can be told of a layer by keys: a trail is only a way and a width. */
const channelsFor = l => (l?.renderMode === 'trail3d' ? ['x', 'y', 'z', 'scale', 'seen'] : ['x', 'y', 'scale', 'wide', 'tall', 'turn', 'seen', 'z']);

/** What the panels do with keys: the same for the layer in hand, for the camera and for the whole effect. */
export function movesOf(app) {
  const layer = () => app.layer(), camera = () => (app.chosen === ID && app.now().effect.camera) || null, table = () => (camera() ? CAMERA : LAYER), owner = () => layer() || camera() || app.now().effect, start = () => layer()?.start || 0, life = () => { const l = layer(); return l ? l.end - l.start : app.now().effect.duration; };
  const at = () => clamp(round(app.time - start(), 4), 0, life());
  function pose() {
    const l = layer();
    if (!l) return (camera() ? cameraAt : wholeAt)(app.now().effect, at());
    return { ...poseAt(l, l.start + at()), ...(l.renderMode === 'trail3d' ? trailPoint(l, l.start + at()) : {}) };
  }
  /** Before the first key of a place a trail has its whole way laid in keys. */
  const laid = (one, values) => { if (one.renderMode === 'trail3d' && !led(one) && ['x', 'y', 'z'].some(c => c in values)) layWay(one); };
  const all = () => owner().keys || [];
  return {
    layer, camera, table, owner, start, life, at, pose, all,
    channels: () => (camera() ? Object.keys(EYE) : channelsFor(layer())),
    /** Whether the place of it goes by keys, so that the hand on the scene writes a key. */
    placed: () => ['x', 'y', 'z'].some(c => keyed(all(), c)),
    here: () => keyNear(owner(), at()),
    write(values, more) { return app.edit(() => { const one = owner(); laid(one, values); putKey(one, at(), values, life(), table()); }, more); },
    /** A key that remembers what is seen now: of a thing without keys all of it, of one that has them — what they tell. */
    put() {
      const now = pose(), led_ = channelsOf(all(), table()), channels = led_.length ? led_ : camera() ? SIX : MAIN.filter(c => channelsFor(layer()).includes(c));
      return this.write(Object.fromEntries(channels.map(c => [c, now[c]])));
    },
    drop(when = at()) { return Boolean(keyNear(owner(), when)) && app.edit(() => dropKey(owner(), when)); },
    /** The mark beside a value: puts a key of it alone, or takes it away. */
    toggle(channel) {
      const k = this.here();
      if (k?.[channel] === undefined) return this.write({ [channel]: pose()[channel] });
      return app.edit(() => { const one = owner(), mine = keyNear(one, at()); delete mine[channel]; if (Object.keys(mine).length < 3) dropKey(one, mine.at); });
    },
    /** To the key before or after this second. */
    jump(by) { const now = at(), list = all().map(k => k.at).filter(t => t <= life() + 1e-6), to = by > 0 ? list.find(t => t > now + 0.002) : list.findLast(t => t < now - 0.002); if (to !== undefined) app.seek(start() + to); },
    add(id) {
      const from = at(), was = app.time;
      let first = from; const moves = camera() ? SHOTS : MOVES;
      if (!app.edit(() => { const one = owner(), now = pose(), told = moves[id][1].flatMap(([, v]) => Object.keys(v)); laid(one, Object.fromEntries(told.map(c => [c, 0]))); first = addMove(one, id, from, life(), c => now[c], table()); })) return;
      if (camera()) app.lookFrom('camera');
      app.time = Math.max(0, Math.min(was, start() + first)); app.playing = true; app.show();
    },
    /** A camera without movement stays where it is now. */
    clear() { const now = camera() && pose(); app.edit(() => { const one = owner(); delete one.keys; delete one.behind; delete one.hold; if (now) putKey(one, 0, now, life(), CAMERA); }); },
  };
}

/** The part of the panel. ``paint()`` brings it to what is there now. */
export function motionPart(app) {
  const m = app.moves, kind = m.layer(), lens = Boolean(m.camera()), moves = lens ? SHOTS : MOVES, table = m.table(), cloud = kind && isCloud(kind), channels = m.channels();
  const ready = el.dropdown({ 'aria-label': 'Готовое движение', title: 'Начнётся с той секунды, которую показывает лента', on: { change: () => { const id = ready.value; ready.value = ''; if (id) m.add(id); } } },
    el.option({ value: '' }, 'Готовое движение…'), Object.entries(moves).filter(([, [, steps]]) => steps.every(([, told]) => Object.keys(told).every(c => channels.includes(c.replace('×', ''))))).map(([id, [words]]) => el.option({ value: id }, words)));
  const sign = (words, how, icon) => button('', { class: 'is-small is-sign', title: words, 'aria-label': words, on: how }, icon);
  const put = button('Ключ здесь', { class: 'is-small', title: 'Запомнить, каким всё видно на этой секунде (K)', on: () => m.put() }, 'keyframe'), before = sign('К прошлому ключу', () => m.jump(-1), 'left'), after = sign('К следующему ключу', () => m.jump(1), 'right'), off = sign('Удалить ключ на этой секунде', () => m.drop(), 'trash');
  const rows = channels.map(channel => {
    const [words, unit = ''] = (lens ? EYE : WORDS)[channel], [from, to, step] = table[channel], by = unit === '%' ? 100 : 1, name = cloud && channel === 'scale' ? 'Размер всего' : words;
    const input = el.textBox({ class: 'ef-num', type: 'number', step: step * by, 'aria-label': name }), slide = el.range({ min: from, max: to, step, 'aria-label': name });
    const mark = el.action({ class: 'ef-key-mark', on: () => m.toggle(channel) });
    const write = v => { if (Number.isFinite(v)) m.write({ [channel]: v }, { live: true }); };
    input.addEventListener('input', () => { if (input.value !== '') write(Number(input.value) / by); }); slide.addEventListener('input', () => write(Number(slide.value)));
    for (const one of [input, slide]) one.addEventListener('change', () => app.commit());
    input.addEventListener('keydown', ev => { if (ev.key === 'Enter') input.blur(); });
    return { channel, node: el('div', { class: 'ef-key-row' }, el('span', { class: 'k-label' }, unit ? `${name}, ${unit}` : name), slide, input, mark), paint(pose, here) {
      const v = pose[channel], keys = m.all(), led_ = keyed(keys, channel), on = here?.[channel] !== undefined;
      if (document.activeElement !== input) input.value = round(v * by, by === 100 ? 1 : 2);
      slide.min = Math.min(from, v); slide.max = Math.max(to, v); slide.value = v;
      const place = n => `${(n - slide.min) / (slide.max - slide.min) * 100}%`, ends = [Math.max(Number(slide.min), Math.min(Number(slide.max), table[channel][3])), v].sort((a, b) => a - b); slide.style.setProperty('--a', place(ends[0])); slide.style.setProperty('--b', place(ends[1]));
      mark.classList.toggle('is-led', led_); mark.setAttribute('aria-pressed', String(on)); mark.title = on ? `${name}: убрать ключ` : `${name}: ключ на этой секунде`; mark.setAttribute('aria-label', mark.title);
    } };
  });
  const way = el.dropdown({ title: 'Как идёт от этого ключа к следующему', on: { change: () => app.edit(() => { const k = starts(); if (k) k.ease = way.value; }) } }, choicesOf(EASES.map(id => [id, WAYS[id]])));
  const starts = () => m.owner().keys?.findLast(k => k.at <= m.at() + 0.002);
  const going = el('label', { class: 'ef-field-row is-choice' }, el('span', { class: 'k-label' }, 'Ход дальше'), way);
  const flag = (key, words, title) => { const input = el.check({ on: { change: () => app.edit(() => { const one = m.owner(); if (input.checked) one[key] = true; else delete one[key]; if (key === 'foot') stand(one, input.checked); }) } }), node = el.toggle({ title }, input, words); return { node, paint() { input.checked = Boolean(m.owner()[key]); } }; };
  const behind = cloud ? flag('behind', 'Частицы остаются позади', 'Едет только источник: то, что уже вылетело, не тянется за ним') : null, foot = kind && PICTURES.has(kind.renderMode) ? flag('foot', 'Держится низом', 'Растёт, сплющивается и качается от нижнего края, как то, что стоит на земле') : null;
  const hold = behind ? slider('Держатся источника', { min: 0, max: 1, step: 0.05, value: 0, say: v => `${Math.round(v * 100)} %`, title: '0 — вылетевшее висит в воздухе, больше — тянется за источником, как пламя за факелом', change: v => app.edit(() => { const one = m.owner(); if (v > 0) one.hold = v; else delete one.hold; }, { live: true }) }) : null;
  hold?.addEventListener('change', () => app.commit());
  const clear = button('Убрать движение', { class: 'is-small', on: () => m.clear() });
  const hint = el.note({}, 'Поставь секунду на ленте и измени значение: появится ключ.');
  const node = el('div', { class: 'ef-motion' }, ready, el('div', { class: 'ef-here' }, put, el('span', { class: 'ef-pair' }, before, after, off)), rows.map(r => r.node), going, behind?.node, hold, foot?.node, hint, clear);
  return { node, paint() {
    const keys = m.all(), here = m.here(), pose = m.pose(), now = m.at();
    for (const r of rows) r.paint(pose, here);
    put.setAttribute('aria-pressed', String(Boolean(here))); off.disabled = !here;
    before.disabled = !keys.some(k => k.at < now - 0.002); after.disabled = !keys.some(k => k.at > now + 0.002 && k.at <= m.life() + 1e-6);
    const from = starts(); going.hidden = !from || keys.at(-1) === from; if (from) way.value = from.ease;
    const still = keys.length < (lens ? 2 : 1); clear.hidden = still; hint.hidden = !still;
    behind?.paint(); foot?.paint(); if (behind) { behind.node.hidden = !keys.length; hold.hidden = !keys.length || !m.owner().behind; if (Number(hold.querySelector('input').value) !== (m.owner().hold || 0)) hold.set(m.owner().hold || 0); }
  } };
}

/** The picture stays where it was when it is told to be held by its lower edge instead of its middle, or back. */
function stand(l, on) {
  const by = (on ? -1 : 1) / 2, size = end => l[`scale${end}`];
  for (const k of l.keys || []) if (k.y !== undefined) k.y = round(k.y + by * poseAt(l, l.start + k.at).scale, 3);
  l.yStart = round(l.yStart + by * size('Start'), 3); l.yEnd = round(l.yEnd + by * size('End'), 3);
}
