// The middle of the workshop: the effect playing on a stand, the way of the layer in hand drawn over it, four sliders for the whole.
import { besideOf, backButton, button, el, setChildren, slider } from '/static/kit/kit.mjs';
import { hasChance, round, tuned } from './effect.mjs';
import { pathPoint, trailPoint } from './particles.mjs';
import * as R from './rules.mjs';
import { ANCHORS, PLACES, STANDS } from './stand.mjs';
import { effectView, VIEWS } from './view.mjs';

const SVG = 'http://www.w3.org/2000/svg', MODEL = /\.(glb|gltf|fbx)$/i;
const draw = (tag, attrs = {}, ...children) => { const n = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); n.append(...children); return n; };
const chooser = (label, list, value, change) => { const s = el.dropdown({ 'aria-label': label, title: label, on: { change: () => change(s.value) } }, list.map(([id, words]) => el.option({ value: id }, words))); s.value = value; return s; };
const check = (words, value, change, title) => { const input = el.check({ checked: value, on: { change: () => change(input.checked) } }); return el.toggle({ title }, input, words); };
const times = v => `${round(v, 2).toLocaleString('ru-RU')}×`;

export function scenePanel(app) {
  const kept = { stand: 'none', size: 1, anchor: 'auto', snap: true, shift: [0, 0, 0], guides: false, look: 'front', speed: 1, loop: true, ...(app.kept.scene || {}) };
  const keep = part => { Object.assign(kept, part); app.keep('scene', kept); };
  app.speed = kept.speed; app.loop = kept.loop;

  // ---- over the picture ----
  const play = button('Пауза', { title: 'Играть или остановить (пробел)', on: () => app.play() }, 'pause');
  const speed = slider('Скорость', { min: 0.05, max: 3, step: 0.05, value: kept.speed, say: times, change: v => { app.speed = v; keep({ speed: v }); } });
  const back = chooser('Фон', R.BACKGROUNDS, app.background, v => { app.background = v; app.show(); });
  const look = chooser('Ракурс', [...VIEWS, ['free', 'Свой ракурс']], kept.look, v => { if (v !== 'free') { view.look(v); keep({ look: v }); } });
  look.lastChild.hidden = true;
  const stand = chooser('Стенд', STANDS, kept.stand, v => { keep({ stand: v, ...(v === 'character' && !kept.open ? { open: true } : {}) }); put(); view.fit(); });
  const guides = check('Центр', kept.guides, v => { keep({ guides: v }); view.guides(v); }, 'Линии через точку, куда движок поставит эффект');

  // ---- the stand ----
  const who = chooser('Кто на стенде', [['', 'Болванка']], '', v => figure(v)), own = el.file({ accept: '.glb,.fbx', hidden: true });
  own.addEventListener('change', () => { const f = own.files[0]; own.value = ''; if (f) load({ url: URL.createObjectURL(f), ext: (/\.[^.]+$/.exec(f.name) || [''])[0].toLowerCase(), resource: () => 'data:,', words: f.name }); });
  const tall = slider('Рост', { min: 0.5, max: 2, step: 0.1, value: kept.size, say: times, change: v => { keep({ size: v }); put(); } });
  const anchor = chooser('Где эффект на персонаже', ANCHORS, kept.anchor, v => { keep({ anchor: v }); put(); });
  const shift = ['вправо', 'вверх', 'вперёд'].map((words, i) => el.textBox({ class: 'ef-num', type: 'number', step: 0.05, min: -20, max: 20, value: kept.shift[i], 'aria-label': `Сдвиг ${words}`, title: `Сдвиг ${words}`, on: { change: ev => { const to = [...kept.shift]; to[i] = Math.max(-20, Math.min(20, Number(ev.target.value) || 0)); keep({ shift: to }); put(); } } }));
  const snap = check('Пятна лежат на поверхности', kept.snap, v => { keep({ snap: v }); put(); });
  const place = chooser('Где выбранный слой', PLACES, 'auto', v => { view.stand.place(app.chosen, v); view.again(); });
  const said = el.note({ role: 'status' });
  const row = (words, ...nodes) => el('div', { class: 'ef-stand-row' }, el('span', { class: 'k-label' }, words), nodes), figureLines = [row('Кто', who, own), row('Место', anchor), tall, said];
  const standing = el('div', { class: 'ef-standing', hidden: true }, figureLines, row('Слой', place), row('Сдвиг', el('span', { class: 'ef-shift' }, shift)), snap);
  const more = button('', { class: 'is-sign', title: 'Настройки стенда', 'aria-label': 'Настройки стенда', 'aria-expanded': 'false', on: () => { keep({ open: !kept.open }); put(); } }, 'gear');

  // ---- four sliders for the whole effect ----
  const tunes = R.TUNES.map(([id, words, min, max]) => slider(words, { min, max, step: 0.05, value: 1, say: times, change: v => tune({ [id]: v }) }));
  for (const t of tunes) t.addEventListener('change', () => { if (app.tune.base) app.commit(); });
  const shine = slider('Сияние', { min: 0, max: 2, step: 0.05, value: 0, say: v => (v ? `${Math.round(v * 100)} %` : 'нет'), title: 'Свет камеры: яркое светится вокруг себя, как на фотографии', change: v => app.edit(effect => { if (v > 0) effect.stage.light = { power: v, reach: effect.stage.light?.reach ?? 0.6 }; else delete effect.stage.light; }, { live: true }) });
  shine.addEventListener('change', () => app.commit());
  const other = button('Новый вариант', { class: 'is-small', 'aria-label': 'Новый вариант', title: 'Другая случайность: частицы разлетятся иначе', on: () => { if (tune({ seed: (app.tune.by.seed + 7919) % 100001 })) app.commit(); } }, 'dice');
  function tune(by) {
    const base = app.tune.base || structuredClone(app.now().effect), next = { ...app.tune.by, ...by };
    if (!app.edit(() => tuned(base, next), { live: true, tune: true })) return false;
    app.tune = { base, by: next };
    return true;
  }

  // ---- the picture ----
  const over = draw('svg', { class: 'ef-over', 'aria-hidden': 'true' }), strip = el('div', { class: 'ef-strip', hidden: true }), words = el('p', { class: 'ef-said', role: 'status' });
  const stage = el('div', { class: 'ef-stage' });
  const tuning = el('div', { class: 'ef-tunes' }, tunes, shine, other);
  const node = el('section', { class: 'k-panel ef-scene', 'aria-label': 'Сцена' },
    el('div', { class: 'ef-head' }, el('h2', {}, 'Сцена')),
    el('div', { class: 'ef-line' }, button('Заново', { title: 'Сыграть сначала (R)', on: () => app.replay() }, 'refresh'), play, check('Повтор', kept.loop, v => { app.loop = v; keep({ loop: v }); }), speed),
    el('div', { class: 'ef-line' }, back, look, stand, more, guides),
    tuning, stage, standing);

  let hand = null, taken = null, wasOpen = false;
  const move = (layer, from, dx, dy, ends) => { for (const end of ends) { layer[`x${end}`] = round(from[`x${end}`] + dx, 2); layer[`y${end}`] = round(from[`y${end}`] + dy, 2); } };
  const view = effectView(stage, {
    address: path => app.address(path),
    grab(id) { app.choose(id); if (app.locked()) return false; const l = app.layer(); hand = { from: { ...l }, moved: false }; return true; },
    drag(dx, dy) { if (!hand || (!hand.moved && Math.hypot(dx, dy) < 0.02)) return; hand.moved = true; app.edit(() => move(app.layer(), hand.from, dx, dy, ['Start', 'End']), { live: true }); },
    drop(lost) { const was = hand; hand = null; if (was?.moved) { if (lost) app.revert(); else app.commit(); } },
    frame(dt) {
      if (app.playing) {
        const { duration } = app.now().effect;
        app.time += dt * app.speed;
        if (app.time >= duration) { if (app.loop) app.time %= duration; else { app.time = duration; app.playing = false; app.show(); } }
        app.ticked?.();
      }
      return { time: app.time, held: app.held, stale: app.playing };
    },
    turned() { look.value = 'free'; },
    drawn() { overlay(); },
    room() { return !standing.hidden && getComputedStyle(standing).position === 'absolute' ? standing.offsetWidth + 10 : 0; },
  });
  stage.append(over, button('', { class: 'is-small is-sign ef-whole', title: 'Весь эффект в кадр', 'aria-label': 'Весь эффект в кадр', on: () => view.fit() }, 'full'), strip, words);
  view.guides(kept.guides); view.look(kept.look);
  // a picture of the library is let go over the scene: the layer begins there
  stage.addEventListener('dragover', ev => { if (ev.dataTransfer.types.includes('text/x-bb-picture')) { ev.preventDefault(); ev.dataTransfer.dropEffect = 'copy'; } });
  stage.addEventListener('drop', ev => {
    const p = app.pictures.get(ev.dataTransfer.getData('text/x-bb-picture'));
    if (!p) return;
    ev.preventDefault();
    const at = view.under(ev, null) || { x: 0, y: 0 };
    app.addPicture(p, round(at.x, 2), round(at.y, 2));
  });

  function put() {
    view.stand.set({ kind: kept.stand, size: kept.size, anchor: kept.anchor, snap: kept.snap, shift: kept.shift });
    view.dress(); view.again();
    more.hidden = kept.stand === 'none'; standing.hidden = more.hidden || !kept.open; more.setAttribute('aria-expanded', String(!standing.hidden));
    for (const n of figureLines) n.hidden = kept.stand !== 'character';
    if (wasOpen !== !standing.hidden) { wasOpen = !standing.hidden; view.resize(); }
    if (kept.stand === 'character') people();
  }

  // ---- who stands there ----
  let asked = null, cards = [];
  function listed(at = who.value) {
    setChildren(who, el.option({ value: '' }, 'Болванка'), cards.map(c => el.option({ value: c.name }, c.words)), taken?.words ? el.option({ value: 'own' }, taken.words) : null, el.option({ value: 'file' }, 'Свой файл GLB или FBX…'));
    who.value = at;
  }
  function people() {
    if (asked) return;
    listed();
    asked = app.project.act('dossier', 'shelf', { kind: 'character' }).then(got => { if (got.kind === 'character') { cards = got.cards.map(c => ({ name: c.thing || c.source, words: c.name })); listed(); } }, e => { asked = null; said.textContent = `Персонажи проекта не прочитались: ${e.message}`; });
  }
  const stands = () => { who.value = taken ? taken.name || 'own' : ''; };
  async function figure(name) {
    if (name === 'file') { stands(); own.click(); return; }
    if (!name) { taken = null; said.textContent = ''; await view.figure(null); listed(''); view.fit(); return; }
    said.textContent = 'Читаю карточку…';
    try {
      const [got, { modelsOf, extOf }] = await Promise.all([app.project.act('dossier', 'open', { name }), import('../dossier/rules.mjs')]);
      if (who.value !== name) return;
      const m = modelsOf(got.card.media).find(x => MODEL.test(x.path));
      if (!m) throw new Error('в карточке нет модели');
      const at = m.path.startsWith('companion:') ? 'companion' : 'product', path = m.path.replace(/^(companion|product):/, ''), url = p => app.project.url(at, p);
      await load({ url: `${url(path)}&at=${m.time || 0}`, ext: extOf(m.path), resource: besideOf(path, url), name });
    } catch (e) { if (who.value === name) { said.textContent = `Не вышло: ${e.message}`; stands(); } }
  }
  async function load(model) {
    said.textContent = 'Ставлю модель…';
    try {
      if (!await view.figure(model.url, model.ext, model.resource)) return;
      taken = model; said.textContent = ''; listed(model.name || 'own'); view.fit();
    } catch (e) { said.textContent = `Модель не открылась: ${e.message}`; stands(); } finally { if (model.url.startsWith('blob:')) URL.revokeObjectURL(model.url); }
  }

  // ---- the way of the layer in hand ----
  const line = draw('path', { class: 'ef-way' }), dot = draw('circle', { class: 'ef-dot', r: 3.5 }), both = draw('text', { class: 'ef-end-said', 'text-anchor': 'middle' }), pivot = draw('path', { class: 'ef-pivot' });
  const ends = Object.fromEntries([['Start', 'начало'], ['End', 'конец']].map(([end, name]) => [end, { circle: draw('circle', { class: `ef-end is-${name === 'начало' ? 'start' : 'end'}`, r: 7 }), text: draw('text', { class: 'ef-end-said' }) }]));
  over.append(pivot, line, dot, ends.Start.circle, ends.End.circle, ends.Start.text, ends.End.text, both);
  let pull = null;
  for (const [end, { circle }] of Object.entries(ends)) {
    circle.addEventListener('pointerdown', ev => {
      const l = app.layer(), from = l && ev.button === 0 && !app.locked() && view.under(ev, l);
      if (!from) return;
      ev.preventDefault(); ev.stopPropagation(); circle.setPointerCapture(ev.pointerId);
      pull = { id: ev.pointerId, end, from, was: { ...l }, moved: false }; app.playing = false; app.held = { id: l.id, end: end.toLowerCase() }; app.show(); view.again();
    });
    circle.addEventListener('pointermove', ev => {
      const l = app.layer(), to = pull?.id === ev.pointerId && l && view.under(ev, l);
      if (!to) return;
      pull.moved = true; app.edit(() => move(app.layer(), pull.was, to.x - pull.from.x, to.y - pull.from.y, [pull.end]), { live: true });
    });
    const free = lost => ev => { if (pull?.id === ev.pointerId) letGo(lost); };
    circle.addEventListener('pointerup', free(false)); circle.addEventListener('pointercancel', free(true));
  }
  function letGo(lost) { const was = pull; pull = null; app.held = null; if (was.moved) { if (lost) app.revert(); else app.commit(); } view.again(); }

  const NEAR = 18;   // two ends in one point stand side by side, so that each can be taken
  function overlay() {
    const l = app.layer(), { effect } = app.now(), at = effect.unity?.pivot;
    pivot.setAttribute('d', '');
    if (kept.guides && at) { const p = view.onScreen(null, at.x, at.y); pivot.setAttribute('d', `M${p.x - 8} ${p.y}h16M${p.x} ${p.y - 8}v16`); }
    for (const n of [line, dot, both, ...Object.values(ends).flatMap(e => [e.circle, e.text])]) n.toggleAttribute('hidden', !l || app.locked());
    if (!l || app.locked()) return;
    const trail = l.renderMode === 'trail3d', emitter = l.renderMode === 'mesh3d' && l.trailPath !== 'arc';
    const points = trail || emitter ? Array.from({ length: 65 }, (_, i) => pathPoint(l, i / 64)) : [{ x: l.xStart, y: l.yStart }, { x: l.xEnd, y: l.yEnd }];
    const seen = points.map(p => view.onScreen(l, p.x, p.y, p.z)), first = seen[0], last = seen.at(-1), now = trail ? trailPoint(l, app.time) : emitter ? pathPoint(l, Math.max(0, Math.min(1, (app.time - l.start) / Math.max(0.001, l.emissionDuration)))) : view.placeAt(l, app.time), here = view.onScreen(l, now.x, now.y, now.z);
    line.setAttribute('d', seen.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(''));
    dot.setAttribute('cx', here.x); dot.setAttribute('cy', here.y);
    const close = Math.hypot(last.x - first.x, last.y - first.y) < NEAR ? NEAR / 2 : 0, wide = stage.clientWidth, high = stage.clientHeight;
    over.classList.toggle('is-quiet', app.playing);
    both.toggleAttribute('hidden', !close); dot.toggleAttribute('hidden', Boolean(close));
    if (close) { both.textContent = `${R.seconds(l.start)} – ${R.seconds(l.end)} с`; both.setAttribute('x', Math.max(70, Math.min(wide - 70, first.x))); both.setAttribute('y', Math.min(high - 8, first.y + 26)); }
    for (const [end, p, side, second, name] of [['Start', first, -1, l.start, 'Начало'], ['End', last, 1, l.end, 'Конец']]) {
      const { circle, text } = ends[end], x = p.x + side * close, left = p.x < (first.x + last.x) / 2 || (end === 'Start' && first.x === last.x);
      circle.setAttribute('cx', x); circle.setAttribute('cy', p.y); text.toggleAttribute('hidden', Boolean(close));
      if (close) continue;
      text.textContent = `${name} ${R.seconds(second)} с`;
      const room = 112, on = left ? x - 12 > room : wide - x - 12 < room;   // a word that would leave the picture goes to the other side
      text.setAttribute('text-anchor', on ? 'end' : 'start'); text.setAttribute('x', on ? x - 12 : x + 12);
      text.setAttribute('y', Math.max(14, Math.min(high - 8, p.y + (Math.abs(first.y - last.y) > 24 ? 4 : side * 10 + 4))));
    }
  }

  let turn = 0, whole = '';
  return { node, view, controls: { stage, play, speed, back, look, stand, more, guides, tuning: node.querySelector('.ef-tunes') },
    /** Another effect has come: it is shown whole, its stains where its recipe wants them. */
    fresh(doc) { for (const id of [...view.stand.where.keys()]) view.stand.place(id, 'auto'); for (const id of doc.surface || []) view.stand.place(id, 'surface'); whole = 'due'; },
    escape() { if (pull) { letGo(true); return true; } if (hand) { hand = null; app.revert(); return true; } if (app.chosen) { app.choose(''); return true; } return false; },
    paint() {
      const { effect } = app.now(), locked = app.locked(), mine = turn += 1;
      view.take(effect).then(() => {
        if (mine !== turn) return;
        if (whole && effect.layers.length) { whole = ''; view.fit(); }
        const lost = view.lost;
        words.textContent = !effect.layers.length ? 'Нажмите на рецепт слева или добавьте слой справа' : lost.length ? `Не нашлись картинки: ${lost.slice(0, 3).join(', ')}${lost.length > 3 ? ` и ещё ${lost.length - 3}` : ''}` : '';
      });
      stage.className = `ef-stage is-${app.background}`; back.value = app.background;
      if (play.dataset.on !== String(app.playing)) { play.dataset.on = String(app.playing); setChildren(play, ...button(app.playing ? 'Пауза' : 'Играть', {}, app.playing ? 'pause' : 'play').childNodes); }
      tunes.forEach((t, i) => { const v = app.tune.by[R.TUNES[i][0]]; if (Number(t.querySelector('input').value) !== v) t.set(v); });
      const light = effect.stage.light?.power || 0; if (Number(shine.querySelector('input').value) !== light) shine.set(light);
      tuning.hidden = !effect.layers.length; tuning.inert = locked; other.hidden = !hasChance(effect);
      place.disabled = !app.chosen; place.value = view.stand.where.get(app.chosen) || 'auto';
      const over = app.trial && (app.work.effect.layers.length || app.work.id);
      strip.hidden = !over;
      const about = over ? `${locked}|${app.trial.title}|${app.work.title}` : '';
      if (strip.dataset.on !== about) { strip.dataset.on = about; if (over) setChildren(strip, el('span', {}, locked ? `Только просмотр: в «${app.work.title}» есть несохранённые правки` : `Рецепт «${app.trial.title}»`), backButton(locked ? 'Вернуться к правкам' : `Вернуться к «${app.work.title}»`, { on: () => app.back() })); }
      put();
    } };
}
