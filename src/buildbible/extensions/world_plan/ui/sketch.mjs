// «Рисунок карты» (V-209): the person paints what is to be where, every layer by itself, the heights as a heat map. The generator builds nine places by it.
import { button, count, el, icon, number as said, segmented, setChildren, slider, toast, windowOf } from '/static/kit/kit.mjs';
import { question } from '/static/kit/work.mjs';
import { blank, copyOf, dab, fromFile, heatOf, isEmpty, pour, rubbed, shareOf, SIDE, stroke, thinned, toFile } from './heat.mjs';
import { drawer, MARK } from './heat-draw.mjs';
import { reliefView } from './heat-view.mjs';
import { choice, number } from './parts.mjs';
import { reading } from './sketch-read.mjs';

const KEEP_AFTER = 900, STEPS = 60, LOST = 'Не сохранено: рисунок изменён в другом окне', clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const LAYERS = [['heights', 'Высоты', 'terrain'], ['water', 'Вода', 'water'], ['roads', 'Дороги', 'road'], ['woods', 'Лес', 'tree'], ['homes', 'Дома', 'home'], ['places', 'Важные места', 'pin']];
const HOW = [['set', 'Задать', 'brush', 'Красить выбранной высотой'], ['up', 'Выше', 'up', 'Поднимать под кистью'], ['down', 'Ниже', 'down', 'Опускать под кистью'], ['even', 'Сгладить', 'lower-tri', 'Убирать уступы']];
const ABOUT = { water: 'Веди линию — выйдет река, закрась пятно — озеро. Течёт река туда, где ниже.', homes: 'Большое пятно станет посёлком со своими улицами, маленькое — одним домом.', places: 'Нажми на карту, чтобы поставить место. Его можно перетащить.', roads: 'Веди линию от края до края. Через воду ляжет мост.' };
const NAMES = [[1, 'Вершины'], [.66, 'Холмы'], [.33, 'Равнина'], [0, 'Низина']];

export function sketch(app) {
  const kept = app.kept.sketch || {};
  let asked = null, wrong = '', about = null, heat = null, art = null, d = null, id = '', sha = '', list = [], picture = null, layer = kept.layer || 'heights', tool = 'brush', level = null, how = 'set', timer = 0, state = '', saving = Promise.resolve(), dirty = false, hand = null, over = null, fitted = 0, wanted = 0, read = null, lost = false, starting = null;
  const seen = {}, brush = { heights: 40, water: 10, woods: 30, homes: 30, roads: 10, places: 10, ...kept.brush }, more = { soft: 60, road: 'main', wood: 1, place: 'lookout', grid: false, under: 30, ...kept.more }, back = [], forward = [];
  const remember = () => app.keep('sketch', { id, layer, brush, more });
  const titles = { roads: {}, places: {} };

  // ---- what lies in the project ----
  async function start() {
    asked = app.project.id; wrong = ''; d = null; app.show();
    try {
      const [what, had] = await Promise.all([app.act('make_kinds'), app.act('sketches')]);
      about = what.sketch; list = had.sketches; heat = heatOf(about.heat); art = drawer(heat); titles.roads = Object.fromEntries(about.roads); titles.places = Object.fromEntries(about.places);
      const want = list.find(r => r.id === kept.id) || list[0];
      if (want) await open(want.id); else fresh();
    } catch (e) { wrong = e.message; asked = null; }
    app.show();
  }
  function begin(next) { d = next; back.length = forward.length = 0; level = d.scale[0] + (d.scale[1] - d.scale[0]) * .7; art.stale(); dirty = false; state = ''; lost = false; remember(); paintAll(); }
  function fresh() { id = ''; sha = ''; picture = null; let n = list.length + 1; while (list.some(r => r.title === `Рисунок ${n}`)) n += 1; begin(blank(`Рисунок ${n}`)); }
  async function open(want) {
    const got = await app.act('sketch', { id: want });
    id = got.id; sha = got.sha256; picture = null; begin(fromFile(got.sketch));
    if (got.picture) { const image = new Image(); image.onload = () => { picture = { image, data: null }; draw(); app.show(); }; image.src = got.picture; }
  }
  const row = () => list.find(r => r.id === id);

  function changed() { dirty = true; state = lost ? LOST : 'Не сохранено'; clearTimeout(timer); timer = setTimeout(save, KEEP_AFTER); paintState(); }
  /** What is drawn is written by itself; nothing is written for a sheet that stayed empty. One after another: each names what the one before it has left.
   *  ``asks`` - the person waits for it: what he has not decided about two windows is asked once more. */
  function save(asks = false) { clearTimeout(timer); saving = saving.then(() => write(asks)); return saving; }
  const jpegOf = image => { const c = el('canvas', { width: image.width, height: image.height }); c.getContext('2d').drawImage(image, 0, 0); return c.toDataURL('image/jpeg', .9); };
  async function write(asks) {
    if (!dirty || !d) return true;
    if (!id && isEmpty(d) && !picture) { dirty = false; state = ''; paintState(); return true; }
    if (lost && !asks) return false;      // until it is decided nothing is written over the other one
    const under = picture; dirty = false; state = 'Сохраняю…'; paintState();
    try {
      const got = await app.act('sketch_save', { id, sketch: toFile(d), base: sha, ...(typeof under?.data === 'string' ? { picture: under.data } : {}) });
      id = got.id; sha = got.sha256; lost = false; if (under) under.data = null;
      list = [{ id, title: d.title, size: d.size, drawn: got.drawn, saved_at: new Date().toISOString() }, ...list.filter(r => r.id !== id)];
      if (!dirty) state = 'Сохранено'; remember(); if (!hand) app.show(); return true;
    } catch (e) {
      dirty = true; lost ||= e.status === 409; state = lost ? LOST : 'Не сохранено'; paintState();
      if (e.status !== 409) { toast(e.message, true); return false; }
      const what = await question('Рисунок изменили в другом окне', 'Здесь другие правки. Можно сохранить их отдельным рисунком или открыть то, что сохранено там.', [['mine', 'Сохранить отдельно', 'is-yes', 'save'], ['theirs', 'Открыть сохранённый', '', 'folder']]);
      if (what === 'mine') { lost = false; d.title = `${d.title} (второй)`; id = ''; sha = ''; if (picture?.image) picture.data ??= jpegOf(picture.image); return write(); }
      if (what === 'theirs') try { await open(id); } catch (bad) { toast(bad.message, true); }
      app.show(); return false;
    }
  }

  // ---- one step back and forward: a step is the layer as it was ----
  const shot = name => (name === 'size' ? { size: d.size } : name === 'all' ? { size: d.size, scale: [...d.scale], ...Object.fromEntries(LAYERS.map(([one]) => [one, copyOf(d, one)])) } : { [name]: copyOf(d, name) });
  function step(name) { back.push([name, shot(name)]); if (back.length > STEPS) back.shift(); forward.length = 0; }
  function turn(from, to) { const last = from.pop(); if (!last) return; const [name, was] = last; to.push([name, shot(name)]); Object.assign(d, was); level = clamp(level, ...d.scale); art.stale(['all', 'size'].includes(name) ? '' : name); changed(); paintAll(); app.show(); }
  app.sketchUndo = () => turn(back, forward);

  // ---- the sheet ----
  const sheet = el('canvas', { class: 'wp-heat-map', tabindex: '0', role: 'img', 'aria-label': 'Рисунок карты, вид сверху' }), ring = el('canvas', { class: 'wp-heat-ring', 'aria-hidden': 'true' }), place = el('span', { class: 'wp-heat-at' }), stand = el('div', { class: 'wp-heat-stand' }, sheet, ring, place), status = el('span', { class: 'wp-heat-state', role: 'status' });
  const knob = el('div', { class: 'wp-heat-knob', role: 'slider', tabindex: '0', 'aria-label': 'Высота кисти' }), bar = el('div', { class: 'wp-heat-bar' }, knob), marks = el('div', { class: 'wp-heat-marks', 'aria-hidden': 'true' }), scale = el('div', { class: 'wp-heat-scale' }, bar, marks);
  const view = reliefView(), left = el('aside', { class: 'k-panel wp-sk-left', 'aria-label': 'Слои и кисть' }), head = el('header', { class: 'wp-head wp-sk-head' }), does = el('div', { class: 'wp-sk-does', role: 'toolbar', 'aria-label': 'Действия с рисунком' }), right = el('aside', { class: 'k-panel wp-sk-right', 'aria-label': 'Объёмный вид' }), side = el('div', { class: 'wp-sk-side' });
  setChildren(right, el('h2', {}, 'Объёмный вид'), view.node, side);
  const room = el('div', { class: 'wp-heat-room' }, scale, stand), box = el('div', { class: 'wp-sk' }, left, el('section', { class: 'k-panel wp-sk-mid', 'aria-label': 'Рисунок' }, head, room, does), right);
  const ratio = () => Math.min(2, devicePixelRatio || 1), t = v => clamp((v - d.scale[0]) / (d.scale[1] - d.scale[0]), 0, 1);

  function fit() {
    const at = Math.floor(Math.min(room.clientWidth - scale.offsetWidth - 14, innerWidth < 720 ? 1e6 : room.clientHeight));
    if (at < 80 || at === fitted) return;
    fitted = at; stand.style.width = stand.style.height = `${at}px`; scale.style.height = `${at}px`;
    for (const c of [sheet, ring]) c.width = c.height = Math.round(at * ratio());
    draw();
  }
  new ResizeObserver(() => { if (d) fit(); }).observe(room);
  const grid = () => (more.grid ? (d.size <= 160 ? 10 : d.size <= 320 ? 25 : 50) : 0);
  function draw() { if (!wanted) wanted = requestAnimationFrame(() => { wanted = 0; if (!d || !fitted || !sheet.isConnected) return; art.paint(sheet, d, { seen, grid: grid(), names: titles.places, under: picture && { image: picture.image, by: more.under / 100 }, ratio: ratio() }); drawRing(); }); }
  let later = 0;
  function relief() { clearTimeout(later); later = setTimeout(() => { if (d && box.isConnected) { const pic = el('canvas', { width: 1024, height: 1024 }); art.paint(pic, d, { seen: { ...seen, places: false }, names: false, ratio: 1.6 }); view.show(d, pic); } }, 120); }
  function paintAll() { draw(); relief(); }
  const wide = () => brush[layer] / 2 / d.size;      // the radius, in parts of the side
  function drawRing() {
    const g = ring.getContext('2d'), n = ring.width, k = ratio(); g.clearRect(0, 0, n, n);
    if (hand?.line?.length > 1) { g.beginPath(); hand.line.forEach((p, i) => (i ? g.lineTo(p[0] * n, (1 - p[1]) * n) : g.moveTo(p[0] * n, (1 - p[1]) * n))); g.strokeStyle = '#fff'; g.lineWidth = 6 * k; g.lineJoin = g.lineCap = 'round'; g.stroke(); g.strokeStyle = more.road === 'trail' ? '#7d4a1e' : '#4b555e'; g.lineWidth = 4 * k; g.stroke(); }
    if (!over || tool === 'pour' || (layer === 'places' || layer === 'roads') && tool === 'brush') return;
    const r = Math.max(4 * k, wide() * n); g.beginPath(); g.arc(over[0] * n, (1 - over[1]) * n, r, 0, 7);
    if (layer === 'heights' && tool === 'brush' && how === 'set') { g.fillStyle = heat.css(t(level)); g.globalAlpha = .45; g.fill(); g.globalAlpha = 1; }
    g.strokeStyle = '#10161b'; g.lineWidth = 3 * k; g.stroke(); g.strokeStyle = '#fff'; g.lineWidth = 1.5 * k; g.stroke();
  }

  // ---- the hand ----
  const spot = ev => { const b = sheet.getBoundingClientRect(); return [clamp((ev.clientX - b.left) / b.width, 0, 1), clamp(1 - (ev.clientY - b.top) / b.height, 0, 1)]; };
  const heightAt = p => d.heights[clamp(Math.floor(p[1] * SIDE), 0, SIDE - 1) * SIDE + clamp(Math.floor(p[0] * SIDE), 0, SIDE - 1)];
  const marked = p => d.places.findIndex(q => Math.hypot(q.at[0] - p[0], q.at[1] - p[1]) * fitted < 14);
  function touch(p) {      // one touch of what is in the hand
    if (layer === 'places') { if (tool === 'eraser') { const i = marked(p); if (i >= 0) d.places.splice(i, 1); } return; }
    if (layer === 'roads') { if (tool === 'eraser') { const now = rubbed(d.roads, p, Math.max(wide(), 6 / fitted)); if (now) d.roads = now; } return; }
    const rub = tool === 'eraser';
    dab(d, layer, p, { wide: wide() * SIDE, soft: more.soft / 100, value: layer === 'heights' ? level : rub ? 0 : layer === 'woods' ? more.wood : 1, how: rub ? 'clear' : how, worn: hand.worn, before: hand.before });
  }
  sheet.addEventListener('pointerdown', ev => {
    if (!d || hand || ev.button > 0 && ev.button !== 2) return;
    const p = spot(ev); over = p;
    if (ev.altKey || ev.button === 2) { const h = heightAt(p); if (layer === 'heights' && !Number.isNaN(h)) { level = h; how = 'set'; tool = 'brush'; app.show(); } return; }
    ev.preventDefault(); sheet.focus({ preventScroll: true }); sheet.setPointerCapture(ev.pointerId);
    if (seen[layer] === false) { seen[layer] = true; app.show(); }
    step(layer);
    if (tool === 'pour' && !['roads', 'places'].includes(layer)) { pour(d, layer, p, layer === 'heights' ? level : layer === 'woods' ? more.wood : 1); art.stale(layer); finish(); return; }
    hand = { id: ev.pointerId, at: p, worn: new Float32Array(SIDE * SIDE), before: layer === 'heights' ? d.heights.slice() : null };
    if (tool === 'brush' && layer === 'roads') hand.line = [p];
    else if (tool === 'brush' && layer === 'places') {
      const i = marked(p); if (i >= 0) hand.pulled = d.places[i];
      else { if (['start', 'exit'].includes(more.place)) d.places = d.places.filter(q => q.kind !== more.place); hand.pulled = { kind: more.place, at: p }; d.places.push(hand.pulled); }
    } else touch(p);
    art.stale(layer); draw();
  });
  sheet.addEventListener('pointermove', ev => {
    if (!d) return;
    over = spot(ev); tell(over);
    if (hand?.id !== ev.pointerId) { drawRing(); return; }
    for (const one of ev.getCoalescedEvents?.().length ? ev.getCoalescedEvents() : [ev]) {
      const p = spot(one);
      if (hand.line) { if (Math.hypot(p[0] - hand.at[0], p[1] - hand.at[1]) * fitted > 2) { hand.line.push(p); hand.at = p; } } else if (hand.pulled) hand.pulled.at = p; else { stroke(hand.at, p, Math.max(.72, wide() * SIDE), touch); hand.at = p; }
    }
    if (hand.line) drawRing(); else { art.stale(layer); draw(); }
  });
  function finish() { hand = null; changed(); paintAll(); app.show(); }
  function undone() { const [, was] = back.pop(); Object.assign(d, was); art.stale(layer); hand = null; paintAll(); app.show(); }
  const free = drop => ev => {
    if (hand?.id !== ev.pointerId) return;
    if (drop) { undone(); return; }
    if (hand.line) { const line = thinned(hand.line, 1.2 / d.size); if (hand.line.length < 3 || Math.hypot(line.at(-1)[0] - line[0][0], line.at(-1)[1] - line[0][1]) * d.size < 4 && line.length < 3) { undone(); return; } if (d.roads.length >= 60) { undone(); toast('Дорог на рисунке не больше 60', true); return; } d.roads.push({ kind: more.road, points: line.slice(0, 400) }); }
    finish();
  };
  sheet.addEventListener('pointerup', free(false)); sheet.addEventListener('pointercancel', free(true));
  sheet.addEventListener('contextmenu', ev => ev.preventDefault());
  sheet.addEventListener('pointerleave', () => { if (!hand) { over = null; drawRing(); tell(null); } });
  sheet.addEventListener('wheel', ev => { if (!ev.ctrlKey && !ev.shiftKey || !(layer in brush)) return; ev.preventDefault(); brush[layer] = clamp(Math.round(brush[layer] * (ev.deltaY < 0 ? 1.15 : .87)), 2, Math.round(d.size / 2)); remember(); app.show(); drawRing(); }, { passive: false });
  function tell(p) { if (!p) { place.textContent = ''; return; } const h = heightAt(p); place.textContent = `${said(p[0] * d.size, 0)} × ${said(p[1] * d.size, 0)} м · ${Number.isNaN(h) ? 'высота не задана' : `высота ${said(h)} м`}`; }

  // ---- the scale of the heights ----
  function setLevel(v, whole = true) { level = clamp(Math.round(v * 2) / 2, ...d.scale); how = 'set'; paintScale(); drawRing(); if (whole) app.show(); }
  function paintScale() {
    bar.style.background = heat.line('to top'); knob.style.bottom = `${t(level) * 100}%`; knob.style.setProperty('--at', heat.css(t(level)));
    for (const [k, v] of [['aria-valuemin', d.scale[0]], ['aria-valuemax', d.scale[1]], ['aria-valuenow', level], ['aria-valuetext', `${said(level)} метров`]]) knob.setAttribute(k, v);
    knob.dataset.says = `${said(level)} м`;
    setChildren(marks, NAMES.map(([at, words]) => { const v = d.scale[0] + (d.scale[1] - d.scale[0]) * at; return el('span', { class: Math.abs(at - t(level)) < .075 ? 'is-under' : '', style: `bottom:${at * 100}%` }, el('b', {}, words), `${said(v, 0)} м`); }));
  }
  const slide = ev => { const b = bar.getBoundingClientRect(); setLevel(d.scale[0] + (d.scale[1] - d.scale[0]) * clamp(1 - (ev.clientY - b.top) / b.height, 0, 1), false); };
  bar.addEventListener('pointerdown', ev => { if (!d) return; ev.preventDefault(); bar.setPointerCapture(ev.pointerId); bar.dataset.held = '1'; layer = 'heights'; if (tool === 'eraser') tool = 'brush'; slide(ev); });
  bar.addEventListener('pointermove', ev => { if (bar.dataset.held) slide(ev); });
  for (const end of ['pointerup', 'pointercancel']) bar.addEventListener(end, () => { if (bar.dataset.held) { delete bar.dataset.held; app.show(); } });
  knob.addEventListener('keydown', ev => { const by = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1, PageUp: 10, PageDown: -10 }[ev.key]; if (by) { ev.preventDefault(); setLevel(level + by * Math.max(.5, (d.scale[1] - d.scale[0]) / 80)); } });
  /** Other metres under the same colours: what is drawn goes with the scale. */
  function setScale(low, high) {
    if (high - low < 2) { toast('Верх шкалы — хотя бы на 2 м выше низа', true); app.show(); return; }
    step('all'); const [a, b] = d.scale, by = (high - low) / (b - a); d.heights = d.heights.map(v => low + (v - a) * by); level = low + (level - a) * by; d.scale = [low, high]; art.stale('heights'); changed(); paintAll(); app.show();
  }

  // ---- the parts of the page ----
  const measure = name => { if (name === 'roads') return d.roads.length ? count(d.roads.length, 'линия', 'линии', 'линий') : ''; if (name === 'places') return d.places.length ? String(d.places.length) : ''; const v = (name === 'woods' ? d.woods.filter(t => t === 1).length / d.woods.length : shareOf(d, name)) * 100; if (!v && name === 'woods' && shareOf(d, name)) return 'нет'; return v ? `${said(v < 1 ? .1 * Math.ceil(v * 10) : v, v < 1 ? 1 : 0)} %` : ''; };
  const layerRow = ([name, words, sign]) => { const on = seen[name] !== false, has = measure(name); return el('li', {}, el.action({ class: 'wp-kind-of', 'aria-pressed': String(layer === name), 'data-id': name, on: () => { layer = name; if (tool === 'pour' && ['roads', 'places'].includes(name)) tool = 'brush'; remember(); app.show(); drawRing(); } }, icon(sign, 19), el('span', {}, words), el('small', {}, has)),
    button('', { class: 'is-sign is-bare', 'aria-label': `${on ? 'Скрыть' : 'Показать'}: ${words.toLowerCase()}`, title: on ? 'Скрыть слой' : 'Показать слой', on: () => { seen[name] = !on; paintAll(); app.show(); } }, on ? 'eye' : 'unseen')); };
  const take = (key, v) => { more[key] = v; if (tool === 'eraser') tool = 'brush'; remember(); app.show(); };
  function brushPart() {
    const rows = [], size = () => slider('Размер кисти', { min: 2, max: Math.round(d.size / 2), step: 1, value: Math.min(brush[layer], Math.round(d.size / 2)), say: v => `${v} м`, change: v => { brush[layer] = v; remember(); drawRing(); } });
    if (layer === 'heights') rows.push(segmented('Что делает кисть', HOW, how, v => { how = v; tool = 'brush'; app.show(); }, { class: 'wp-sk-how' }), how === 'set' ? el('div', { class: 'wp-sk-level' }, el('i', { style: `background:${heat.css(t(level))}` }), number('Высота', level, v => setLevel(v), { step: .5, min: d.scale[0], max: d.scale[1], digits: 1, unit: 'м' })) : null, size(), slider('Мягкость края', { min: 0, max: 100, step: 5, value: more.soft, say: v => `${v} %`, change: v => { more.soft = v; remember(); } }));
    if (layer === 'roads') rows.push(segmented('Какая дорога', about.roads, more.road, v => take('road', v)));
    if (layer === 'woods') rows.push(segmented('Что красить', [[1, 'Лес'], [2, 'Без леса']], more.wood, v => take('wood', v)), size());
    if (layer === 'water' || layer === 'homes' || layer === 'roads' && tool === 'eraser') rows.push(size());
    if (layer === 'places') rows.push(el('div', { class: 'wp-sk-marks', role: 'group', 'aria-label': 'Какое место' }, about.places.map(([kind, words]) => el.action({ 'aria-pressed': String(more.place === kind), on: () => take('place', kind) }, el('i', { style: `background:${MARK[kind]}` }), words))));
    if (ABOUT[layer]) rows.push(el('p', { class: 'wp-about' }, ABOUT[layer]));
    return rows;
  }
  function paintLeft() {
    const was = left.scrollTop;
    setChildren(left, el('h2', {}, 'Слои'), el('ul', { class: 'wp-sk-layers' }, LAYERS.map(layerRow)), el('h2', {}, tool === 'eraser' ? 'Ластик' : 'Кисть'), brushPart(),
      picture ? [el('h2', {}, 'Картинка под рисунком'), slider('Видно', { min: 0, max: 100, step: 5, value: more.under, say: v => `${v} %`, change: v => { more.under = v; remember(); draw(); } }), button('Убрать картинку', { class: 'is-small', on: () => { picture = { image: null, data: '' }; changed(); save().then(() => { picture = null; app.show(); }); picture.image = null; draw(); app.show(); } }, 'trash')] : null,
      el('h2', {}, 'Место'), slider('Сторона карты', { min: about.sizes[0], max: about.sizes[1], step: 20, value: d.size, say: v => `${v} м`, change: v => { if (back.at(-1)?.[0] !== 'size' || forward.length) step('size'); d.size = v; changed(); art.stale('heights'); paintAll(); paintDoes(); } }),
      el('div', { class: 'wp-sk-ends' }, number('Самое низкое', d.scale[0], v => setScale(v, d.scale[1]), { step: 1, min: about.heights[0], max: about.heights[1], digits: 0, unit: 'м' }), number('Самое высокое', d.scale[1], v => setScale(d.scale[0], v), { step: 1, min: about.heights[0], max: about.heights[1], digits: 0, unit: 'м' })));
    left.scrollTop = was;
  }
  function paintHead() {
    setChildren(head, el('div', {}, el('h2', {}, 'Рисунок карты'), el('p', { class: 'wp-note' }, 'Вид сверху, север вверху. Заштрихованное придумает программа.')), status, lost ? button('Решить', { class: 'is-small is-yes', title: 'Сохранить отдельно или открыть то, что сохранено там', on: () => save(true) }, 'warn') : null, button('Из картинки', { class: 'is-small', title: 'Снимок сверху, рисунок или готовая карта высот: цвета станут слоями', on: () => { fromPicture(); app.show(); } }, 'bring'));
  }
  function paintDoes() {
    const pick = (what, words, sign, off) => button(words, { class: 'is-small', 'aria-pressed': String(tool === what), disabled: off, on: () => { tool = what; app.show(); drawRing(); } }, sign), full = ['roads', 'places'].includes(layer);
    setChildren(does, button('', { class: 'is-small is-sign', 'aria-label': 'Назад', disabled: !back.length, title: 'Шаг назад: Ctrl+Z', on: () => turn(back, forward) }, 'undo'), button('', { class: 'is-small is-sign is-redo', 'aria-label': 'Вперёд', disabled: !forward.length, title: 'Шаг вперёд: Ctrl+Y', on: () => turn(forward, back) }, 'undo'), el('i', { class: 'wp-sk-gap' }),
      pick('brush', layer === 'roads' ? 'Линия' : layer === 'places' ? 'Ставить' : 'Кисть', layer === 'places' ? 'pin' : 'brush'), pick('eraser', 'Ластик', 'eraser'), pick('pour', 'Заливка', 'pour', full), el('i', { class: 'wp-sk-gap' }),
      button('Сетка', { class: 'is-small', 'aria-pressed': String(more.grid), title: d.size <= 160 ? 'Клетка 10 м' : d.size <= 320 ? 'Клетка 25 м' : 'Клетка 50 м', on: () => { more.grid = !more.grid; remember(); draw(); app.show(); } }, 'grid'),
      button('Очистить слой', { class: 'is-small', disabled: !measure(layer), on: () => { step(layer); d[layer] = blank('')[layer]; art.stale(layer); changed(); paintAll(); app.show(); } }, 'trash'));
  }
  function paintState() { status.textContent = state; }
  function paintSide() {
    const none = isEmpty(d), heights = shareOf(d, 'heights');
    setChildren(side, button('Построить по рисунку', { class: 'is-go', disabled: none, title: none ? 'Сначала нарисуй хоть что-нибудь' : '', on: build }, 'spark'),
      el('p', { class: 'wp-about' }, none ? 'Раскрась высоты: синее — низина, красное — вершина. Проведи реку и дороги, отметь лес и дома. Рисовать всё не нужно.' : !heights ? 'Высоты не раскрашены: рельеф программа придумает сама, в девяти видах.' : heights < .98 ? 'Нарисованное останется на своих местах. Где не раскрашено, программа продолжит рельеф сама — выйдет девять вариантов.' : 'Нарисованное останется на своих местах. Программа сделает девять вариантов: с разным лесом, домами и тропами.'));
  }
  async function build() {
    clearTimeout(timer); dirty = true;
    if (await save(true) === false || !id) return;
    app.modes.get('gen').byDrawing(id);
  }
  const fromPicture = () => (read ||= reading({ app, heat, size: d.size, sizes: about.sizes, scale: d.scale, take: taken, back: () => { read = null; app.show(); } }));
  /** The layers read from a picture come into the drawing: what was not found in it stays as it was. */
  function taken(got) {
    step('all'); const next = { ...d, size: got.size };
    for (const [name, rows] of Object.entries(got.layers)) next[name] = rows;
    if (got.scale) next.scale = got.scale;
    if (got.rise) next.heights = d.heights.map((v, n) => (Number.isNaN(v) ? got.rise[n] : v));       // where he has painted a height himself, his stays
    d = next; level = clamp(level, ...d.scale); if (got.scale) level = d.scale[0] + (d.scale[1] - d.scale[0]) * .7;
    if (got.picture) picture = got.picture;
    for (const [name] of LAYERS) seen[name] = true;
    read = null; art.stale(); changed(); paintAll(); app.show();
  }

  // ---- the list of the drawings ----
  /** Another drawing: what is being written of this one is waited for, and nothing is painted meanwhile. */
  async function other(go) {
    box.inert = true;
    try { if (await save(true) !== false) await go(); } catch (e) { toast(e.message, true); } finally { box.inert = false; }
    app.show();
  }
  function named() {
    const field = el.textBox({ maxlength: 80, value: d.title, 'aria-label': 'Название рисунка' }), go = button('Сохранить', { class: 'is-yes', on: () => { const words = field.value.trim(); if (!words) { field.focus(); return; } d.title = words; changed(); box_.close(); app.show(); } }, 'save');
    field.addEventListener('keydown', ev => { if (ev.key === 'Enter') go.click(); });
    const box_ = windowOf('Название рисунка', [el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Как звать рисунок'), field), el('div', { class: 'k-ends' }, button('Отмена', { on: () => box_.close() }), go)], { class: 'wp-new' });
    field.select();
  }
  async function drop() {
    if (!await question(`Убрать «${d.title}»?`, 'Рисунок уйдёт из списка. Файл останется в проекте-спутнике, в world/_removed. Карты, построенные по нему, не изменятся.', [['drop', 'Убрать', 'is-stop', 'trash']])) return;
    clearTimeout(timer); await saving; dirty = false;
    try { if (id) await app.act('sketch_drop', { id }); list = list.filter(r => r.id !== id); if (list[0]) await open(list[0].id); else fresh(); } catch (e) { toast(e.message, true); }
    app.show();
  }

  const mode = {
    id: 'sketch', title: 'Рисунок карты', alone: true, quiet: true, rail: [], tool: '', step: 1, paint: () => {}, strip: () => [], left: () => [], right: () => [],
    head() {
      if (!d || read) return null;
      const rows = [...list.map(r => [r.id, r.title]), ...(id ? [] : [['', `${d.title} (новый)`]])];
      return [el('label', { class: 'wp-map' }, el('span', {}, 'Рисунок'), choice('Рисунок', rows, id, want => other(() => (want ? open(want) : null)))), button('', { class: 'is-sign', 'aria-label': 'Назвать рисунок', title: 'Назвать рисунок', on: named }, 'pencil'),
        button('Новый', { class: 'wp-file', title: 'Чистый лист', disabled: !id, on: () => other(fresh) }, 'plus'), button('Убрать', { class: 'wp-file', title: 'Убрать этот рисунок', disabled: !id, on: drop }, 'trash')];
    },
    in() { if (asked !== app.project.id) starting = start(); else { fitted = 0; requestAnimationFrame(() => { if (d) { fit(); paintAll(); view.again(); } }); } },
    out() { if (dirty) save(); },
    fit() {},
    page(host) {
      if (!d) { host.replaceChildren(...(wrong ? [el('p', { class: 'k-bad' }, wrong), button('Прочитать ещё раз', { on: () => { starting = start(); } }, 'refresh')] : [el('p', { class: 'wp-note' }, 'Открываю рисунки…')])); return; }
      if (read) { read.page(host); return; }
      paintLeft(); paintHead(); paintDoes(); paintState(); paintScale(); paintSide(); box.dataset.layer = layer;
      if (host.firstChild !== box || host.childNodes.length > 1) { host.replaceChildren(box); fitted = 0; fit(); view.again(); paintAll(); }
      drawRing();
    },
    keys(ev) {
      if (box.inert) return false;
      const ctrl = ev.ctrlKey || ev.metaKey;
      if (ctrl && ev.code === 'KeyZ') { if (ev.shiftKey) turn(forward, back); else turn(back, forward); return true; }
      if (ctrl && ev.code === 'KeyY') { turn(forward, back); return true; }
      if (ctrl || read) return false;
      const what = { KeyB: 'brush', KeyE: 'eraser', KeyG: 'pour' }[ev.code];
      if (what && !(what === 'pour' && ['roads', 'places'].includes(layer))) { tool = what; app.show(); drawRing(); return true; }
      const by = { BracketLeft: .85, BracketRight: 1.18 }[ev.code]; if (by) { brush[layer] = clamp(Math.round(brush[layer] * by) + (by > 1 ? 1 : 0), 2, Math.round(d.size / 2)); remember(); app.show(); return true; }
      if (ev.code === 'Escape' && hand) { undone(); return true; }
      return false;
    },
    /** A picture dropped on the page or pasted into it. */
    fits: f => Boolean(d) && f.type.startsWith('image/'), bring(f) { fromPicture().put(read.on, f); },
    /** The drawings for the generator: [{id, title, drawn}]. */
    get list() { return list; }, get drawing() { return d; }, get saved() { return saving; }, get unsaved() { return dirty; },
    async open(want) { kept.id = want; if (asked !== app.project.id) starting = start(); await starting; if (d && want && want !== id) await other(() => open(want)); },
    async load() { if (asked !== app.project.id) { const had = (await app.act('sketches')).sketches; if (asked !== app.project.id) list = had; } return list; },
  };
  addEventListener('beforeunload', ev => { if (dirty && !(d && !id && isEmpty(d))) ev.preventDefault(); });
  return mode;
}
