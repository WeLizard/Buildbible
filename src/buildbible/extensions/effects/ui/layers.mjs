// The right side of the workshop: the layers from the nearest to the farthest, and everything the one in hand has.
import { button, el, icon, redraw, setChildren, slider, windowOf } from '/static/kit/kit.mjs';
import { isDrawn, layersTop, moveLayer, newDrawn, placeLayer, round, topZ, uid, writeValue } from './effect.mjs';
import * as R from './rules.mjs';
import { question } from '/static/kit/work.mjs';
import { showThumbnail, thumbnailPainter } from './thumbnails.mjs';

const CLOUDS = new Set(['burst3d', 'mesh3d']);
const PREVIEW_DELAY = 160;

/** The list paints only visible previews, one at a time, after edits have settled. */
function layerPreviews(app) {
  const watched = new Map(), visible = new Set();
  let view = null, timer = null, busy = false, disposed = false, graphicsError = false, notBefore = 0;
  const observer = new IntersectionObserver(entries => {
    for (const { target, isIntersecting, intersectionRatio } of entries) {
      if (!watched.has(target)) continue;
      if (isIntersecting && intersectionRatio > 0) visible.add(target);
      else visible.delete(target);
    }
    schedule();
  }, { threshold: [0, 0.01] });

  function schedule(edited = false) {
    if (edited) {
      notBefore = performance.now() + PREVIEW_DELAY;
      if (timer !== null) { clearTimeout(timer); timer = null; }
    }
    if (disposed || busy || timer !== null || !visible.size) return;
    if (![...visible].some(canvas => {
      const row = watched.get(canvas);
      return row && row.done !== row.key;
    })) return;
    timer = setTimeout(() => { timer = null; void render(); }, Math.max(0, notBefore - performance.now()));
  }

  async function render() {
    const canvas = [...visible].find(target => {
      const row = watched.get(target);
      return row && row.done !== row.key;
    });
    if (!canvas || disposed) return;
    if (document.querySelector('.ef-layer-settings input[type="range"]:active')) { schedule(true); return; }
    const row = watched.get(canvas), { key, layer, duration, url } = row;
    const wanted = () => !disposed && visible.has(canvas) && watched.get(canvas) === row && row.key === key;
    busy = true;
    try {
      if (!view && !graphicsError) {
        try { view = thumbnailPainter(); }
        catch { graphicsError = true; }
      }
      const effect = { duration, layers: [{ ...structuredClone(layer), visible: true }] };
      const length = layer.end - layer.start, life = Math.min(length, layer.emissionDuration + layer.particleLife);
      const at = layer.start + (CLOUDS.has(layer.renderMode) ? life : length) * 0.45;
      const result = view ? await view.render(effect, at, () => url, wanted) : { message: 'Контекст 3D недоступен' };
      if (wanted() && result) { showThumbnail(canvas, result); row.done = key; }
    } catch (error) {
      if (wanted()) { showThumbnail(canvas, { message: error.message || 'Слой не отрисовался' }); row.done = key; }
    } finally {
      busy = false;
      schedule();
    }
  }

  return {
    add(canvas) {
      watched.set(canvas, { key: null, done: null });
      showThumbnail(canvas, null);
      observer.observe(canvas);
    },
    set(canvas, layer, duration, home) {
      const row = watched.get(canvas);
      if (!row) return false;
      const picture = layer.asset && app.picture(layer.asset, home), url = picture ? app.url(picture, 216) : '';
      const { id, name, visible: shown, phase, z, ...shape } = layer;
      const key = JSON.stringify([duration, url, shape]);
      row.layer = layer;
      if (row.key === key) return false;
      Object.assign(row, { key, duration, url });
      return visible.has(canvas);
    },
    remove(canvas) { observer.unobserve(canvas); watched.delete(canvas); visible.delete(canvas); },
    schedule,
    dispose() {
      disposed = true;
      if (timer !== null) clearTimeout(timer);
      observer.disconnect();
      watched.clear(); visible.clear();
      view?.dispose();
      view = null;
    },
  };
}

export function layersPanel(app) {
  const act = (words, title, how, sign) => button('', { class: 'is-small is-sign', title, 'aria-label': words, on: how }, sign);
  const add = el.dropdown({
    'aria-label': 'Добавить слой',
    title: 'Добавить рисуемый слой. Слой из картинки создаётся из библиотеки спрайтов.',
    on: { change: () => {
      const kind = R.DRAWN_KINDS.find(([id]) => id === add.value);
      add.value = '';
      if (kind) app.add(effect => newDrawn(effect, ...kind));
    } },
  }, el.option({ value: '' }, '+ Слой'), R.DRAWN_KINDS.map(([id, words]) => el.option({ value: id }, words)));
  const up = act('Ближе', 'Ближе к зрителю (Alt+↑)', () => move(1), 'up');
  const down = act('Дальше', 'Дальше от зрителя (Alt+↓)', () => move(-1), 'lower');
  const twin = act('Сделать копию слоя', 'Сделать копию слоя', copy, 'copy');
  const off = act('Удалить слой', 'Удалить слой (Delete)', () => app.drop(app.chosen), 'trash');
  const list = el('ul', { class: 'ef-layers' }), previews = layerPreviews(app);
  const lock = el('p', { class: 'ef-layer-lock k-note', role: 'status', hidden: true },
    icon('lock'), 'Только просмотр. Сохрани черновик, чтобы менять слои этого рецепта.');
  const node = el('section', { class: 'k-panel ef-box is-layers', 'aria-label': 'Слои' },
    el('div', { class: 'ef-head ef-layer-toolbar' }, el('h2', {}, 'Слои'), add,
      el('span', { class: 'ef-pair' }, up, down, twin, off)), lock, list);
  const move = by => app.edit(effect => { moveLayer(effect, app.chosen, by); });

  function copy() {
    const was = app.layer();
    if (was) app.add(effect => ({
      ...structuredClone(effect.layers.find(l => l.id === was.id)), id: uid(), name: R.nameOf(was) + ', копия', z: topZ(effect),
    }));
  }

  let held = '';
  /** Keep each card mounted while its name, visibility or preview changes. */
  function row(id) {
    const eye = el.action({ class: 'ef-eye', on: () => app.edit(effect => {
      const one = effect.layers.find(x => x.id === id);
      if (one) one.visible = !one.visible;
    }) });
    const thumb = el('canvas', { class: 'ef-layer-thumb', 'aria-hidden': 'true' });
    const name = el('b', {}), under = el('small', {});
    const main = el.action({ class: 'ef-layer', 'data-id': id, on: () => app.choose(id) },
      thumb, el('span', { class: 'ef-layer-words' }, name, under));
    const li = el('li', { class: 'ef-layer-card', on: {
      dragstart: ev => {
        if (app.locked() || ev.target.closest?.('.ef-eye')) { ev.preventDefault(); return; }
        held = id;
        ev.dataTransfer.setData('text/x-bb-layer', id);
        ev.dataTransfer.effectAllowed = 'move';
      },
      dragend: () => { held = ''; list.querySelector('.is-over')?.classList.remove('is-over'); },
      dragover: ev => { if (!app.locked() && held && held !== id) { ev.preventDefault(); li.classList.add('is-over'); } },
      dragleave: ev => { if (!(ev.relatedTarget instanceof Node && li.contains(ev.relatedTarget))) li.classList.remove('is-over'); },
      drop: ev => {
        ev.preventDefault();
        li.classList.remove('is-over');
        const one = held;
        held = '';
        if (one && one !== id && !app.locked()) app.edit(effect => { placeLayer(effect, one, id); });
      },
    } }, eye, main);
    previews.add(thumb);
    let shown = null, words = '', detail = '';
    return { id, node: li, thumb, set(layer, chosen, locked) {
      const title = R.nameOf(layer), caption = R.underName(layer);
      if (words !== title) { words = title; name.textContent = title; main.title = title; eye.setAttribute('aria-label', 'Показывать «' + title + '»'); }
      if (detail !== caption) { detail = caption; under.textContent = caption; under.title = caption; }
      main.setAttribute('aria-pressed', String(chosen));
      li.classList.toggle('is-chosen', chosen);
      li.draggable = !locked;
      eye.disabled = locked;
      if (shown === layer.visible) return;
      shown = layer.visible;
      li.classList.toggle('is-off', !shown);
      eye.setAttribute('aria-pressed', String(shown));
      eye.title = shown ? 'Спрятать' : 'Показать';
      setChildren(eye, icon(shown ? 'eye' : 'unseen'));
    } };
  }

  let rows = [], ranks = null, drawn = null;
  return { node, move, dispose: previews.dispose, paint() {
    const { effect, home } = app.now(), order = layersTop(effect), locked = app.locked();
    const rank = order.map(l => l.id).join('\n'), chosen = app.chosen !== list.dataset.chosen;
    if (rank !== ranks) {
      const known = new Map(rows.map(r => [r.id, r])), kept = new Set(order.map(l => l.id));
      for (const old of rows) if (!kept.has(old.id)) previews.remove(old.thumb);
      rows = order.map(l => known.get(l.id) || row(l.id));
      redraw(list, () => setChildren(list, rows.length ? rows.map(r => r.node) :
        el('li', { class: 'k-note' }, 'Слоёв пока нет. Добавь слой или выбери спрайт в библиотеке.')));
      ranks = rank;
    }
    let edited = false;
    order.forEach((l, i) => { if (previews.set(rows[i].thumb, l, effect.duration, home)) edited = true; });
    previews.schedule(edited);
    const key = JSON.stringify([app.chosen, locked, order.map(l => [l.id, l.name, l.visible, l.renderMode, l.phase])]);
    if (key === drawn) return;
    drawn = key;
    list.dataset.chosen = app.chosen;
    order.forEach((l, i) => rows[i].set(l, l.id === app.chosen, locked));
    if (chosen) list.querySelector('.ef-layer[aria-pressed="true"]')?.scrollIntoView({ block: 'nearest' });
    const at = order.findIndex(l => l.id === app.chosen);
    add.disabled = locked;
    up.disabled = locked || at <= 0;
    down.disabled = locked || at < 0 || at >= order.length - 1;
    twin.disabled = off.disabled = locked || at < 0;
    lock.hidden = !locked;
  } };
}


const PAIRS = { 'opacityStart,opacityEnd': 'Непрозрачность, %', 'scaleStart,scaleEnd': 'Размер', 'rotationStart,rotationEnd': 'Поворот, °', 'start,end': 'Время, с', 'xStart,xEnd': 'Вправо', 'yStart,yEnd': 'Вверх' };

export function layerPanel(app) {
  const heading = el('h2', {}, 'Настройки слоя'), selected = el('span', { class: 'ef-layer-selection k-note' });
  const body = el('div', { class: 'ef-in ef-fields ef-layer-fields' });
  const node = el('section', { class: 'k-panel ef-box is-layer ef-layer-settings', 'aria-label': 'Настройки слоя' },
    el('div', { class: 'ef-head ef-layer-settings-head' }, heading, selected), body);
  const open = new Map();   // which parts the person has opened or closed
  let made = null, sync = [];

  const set = (how, more) => app.edit(() => how(app.layer()), more);
  /** A number with its slider; both write while they are moved, the step is made when they are let go. */
  function numeric(key, words, label = R.titleOf(key)) {
    const duration = () => app.now().effect.duration, range = R.rangeOf(key, app.layer(), duration());
    const write = said => { if (Number.isFinite(said)) set(l => { writeValue(l, key, R.meant(key, said), duration()); }, { live: true }); };
    const input = el.textBox({ class: 'ef-num', type: 'number', step: range.step, 'aria-label': label, on: { input: () => { if (input.value !== '') write(Number(input.value)); }, change: () => { app.commit(); show(true); }, keydown: ev => { if (ev.key === 'Enter') input.blur(); } } });
    const unit = R.unitOf(key), value = R.shown(key, app.layer()[key]);
    const line = slider(label, { min: range.from, max: range.to, step: range.step, value,
      zero: Math.max(range.from, Math.min(range.to, 0)), say: v => [v, unit].filter(x => x !== '').join(' '), change: write });
    line.addEventListener('change', () => app.commit()); line.firstChild.remove();   // the name and the number stand above it already
    const show = always => {
      const l = app.layer(), v = R.shown(key, l[key]), slide = line.querySelector('input'), now = R.rangeOf(key, l, duration());
      if (key === 'start') {
        input.disabled = slide.disabled = app.locked() || !!app.linked(l.id);
        input.title = slide.title = app.linked(l.id) ? 'Начало задано в «Связях»' : '';
      }
      if ((always || document.activeElement !== input) && Number(input.value || NaN) !== v) input.value = v;
      if (Number(slide.max) < now.to) slide.max = now.to;
      if (Number(slide.value) !== v) line.set(v);
      // The end of a time or fade slider can change while its layer is selected.
      if (Number(slide.max) !== range.to) {
        const place = n => (n - range.from) / (Number(slide.max) - range.from) * 100;
        const ends = [place(Math.max(range.from, 0)), place(Number(slide.value))].sort((a, b) => a - b);
        slide.style.setProperty('--a', ends[0] + '%');
        slide.style.setProperty('--b', ends[1] + '%');
      }
    };
    sync.push(() => show(false)); input.disabled = app.locked();
    return el('div', { class: 'ef-value' }, words ? el('span', { class: 'ef-value-caption k-note' }, words) : null, line, input);
  }
  const single = key => { const unit = R.unitOf(key); return el('div', { class: 'ef-field-row' }, el('span', { class: 'k-label' }, unit ? `${R.titleOf(key)}, ${unit}` : R.titleOf(key)), numeric(key, '')); };
  const pair = ([a, b]) => el('div', { class: 'ef-field-pair', role: 'group', 'aria-label': PAIRS[`${a},${b}`] }, el('span', { class: 'k-label' }, PAIRS[`${a},${b}`]), el('div', {}, numeric(a, a === 'start' ? 'начало' : 'в начале'), numeric(b, b === 'end' ? 'конец' : 'в конце')));
  function choice(key) {
    const [words, list] = R.CHOICES[key], select = el.dropdown({ on: { change: () => set(l => { l[key] = select.value; }) } }, list.map(([id, said]) => el.option({ value: id }, key === 'trailPath' && id === 'arc' && app.layer().renderMode === 'mesh3d' ? 'Прямая' : said)));
    sync.push(() => { select.value = app.layer()[key]; });
    return el('label', { class: 'ef-field-row is-choice' }, el('span', { class: 'k-label' }, words), select);
  }
  function tint() {
    const input = el('input', { type: 'color', 'aria-label': 'Цвет', on: { input: () => set(l => { l.tint = input.value; }, { live: true }), change: () => app.commit() } }), said = el('span', { class: 'k-said' });
    sync.push(() => { const v = app.layer().tint.toLowerCase(); if (input.value !== v) input.value = v; said.textContent = v.toUpperCase(); });
    return el('label', { class: 'ef-field-row is-choice' }, el('span', { class: 'k-label' }, 'Цвет'), el('span', { class: 'ef-tint' }, input, said));
  }
  function flips() {
    const one = (key, words) => { const input = el.check({ on: { change: () => set(l => { l[key] = input.checked; }) } }); sync.push(() => { input.checked = app.layer()[key]; }); return el.toggle({}, input, words); };
    return el('div', { class: 'ef-flips' }, one('flipX', 'Отразить вбок'), one('flipY', 'Перевернуть'));
  }
  const field = key => (Array.isArray(key) ? pair(key) : key === 'tint' ? tint() : key === 'flips' ? flips() : Object.hasOwn(R.CHOICES, key) ? choice(key) : single(key));

  /** The buttons that put a value from what is on the scene now. */
  const HERE = {
    'Время': () => {
      const start = button('Начать сейчас', { class: 'is-small', on: () => edge('start') });
      sync.push(() => {
        start.disabled = !!app.linked(app.chosen);
        start.title = start.disabled ? 'Начало задано в «Связях»' : 'Слой начнётся на той секунде, которую показывает лента';
      });
      return el('div', { class: 'ef-here' }, start, button('Закончить сейчас', { class: 'is-small',
        title: 'Слой закончится на той секунде, которую показывает лента', on: () => edge('end') }));
    },
    'Место и наклон': () => {
      const said = el.note({}), free = button('Вернуть середину', { class: 'is-small', on: () => app.edit(effect => { delete effect.unity.pivot; }) });
      sync.push(() => { const at = app.now().effect.unity.pivot; said.textContent = at ? `Точка опоры в движке: ${R.seconds(at.x, 2)}; ${R.seconds(at.y, 2)}` : 'Точка опоры в движке — середина слоёв.'; free.hidden = !at; });
      return el('div', { class: 'ef-here' }, said, button('Опора — в этом слое', { class: 'is-small', title: 'Движок поставит эффект той точкой, где слой стоит сейчас', on: pivot }), free);
    },
  };
  const edge = part => !(part === 'start' && app.linked(app.chosen)) && app.edit(effect => { R.putMark(app.layer(), part, app.time, effect.duration); });
  function pivot() {
    const l = app.layer(), { x, y } = app.placeOf(l);
    app.edit(effect => { effect.unity.pivot = { x: round(x), y: round(y) }; });
  }

  /** The picture of the layer: another one, or none where the layer draws itself. */
  function picture(l) {
    const p = l.asset && app.picture(l.asset), pic = el('span', { class: 'ef-thumb' }, p ? el('img', { src: app.url(p, 160), alt: '' }) : null);
    return el('div', { class: 'ef-picture' }, pic, el('span', { class: 'ef-picture-words' }, l.asset ? (p?.name || l.asset.split('/').pop()) : 'Без картинки, рисуется сам'),
      ['mesh3d', 'trail3d', 'symbol3d'].includes(l.renderMode) ? null : button(l.asset ? 'Заменить' : 'Картинка', { class: 'is-small', on: () => choose(l) }), l.asset && isDrawn(l) ? button('', { class: 'is-small is-sign', title: 'Без картинки', 'aria-label': 'Без картинки', on: () => set(x => { x.asset = ''; }) }, 'close') : null);
  }
  function choose(l) {
    const search = el.search({ class: 'k-input', placeholder: 'Название', 'aria-label': 'Найти картинку' }), grid = el('ul', { class: 'ef-pics is-wide' });
    const others = app.now().effect.layers.filter(x => x.id !== l.id), dialog = windowOf('Картинка слоя', [search, grid]);
    const draw = () => setChildren(grid, R.picturesBy(app.data?.pictures || [], { q: search.value }).filter(p => R.near(p, app.now().home, others)).slice(0, 200).map(p => el('li', {}, el.action({ class: 'ef-pic', title: p.path, on: () => { dialog.close(); set(x => { x.asset = p.path; if (p.home) app.work.home = p.home; }); } }, el('img', { src: app.url(p, 160), alt: '', loading: 'lazy' }), el('span', {}, p.name)))));
    search.addEventListener('input', draw); draw();
  }

  const fast = ['particleCount', 'particleSize', 'particleSpeed', 'particleLife', 'tint', 'particleSpread', 'gravity'];

  function details(title, initial, ...fields) {
    const part = el('details', { on: { toggle: () => { if (part.isConnected) open.set(title, part.open); } } },
      el('summary', {}, title), el('div', { class: 'ef-part' }, fields));
    part.open = open.get(title) ?? initial;
    return part;
  }

  function build(l) {
    sync = [];
    const cloud = CLOUDS.has(l.renderMode);
    const name = el.textBox({ maxlength: 80, 'aria-label': 'Название слоя',
      on: { change: () => set(x => { x.name = name.value.trim(); }), keydown: ev => { if (ev.key === 'Enter') name.blur(); } } });
    // Changes to the kind can invalidate a particle graph.
    const kind = el.dropdown({ 'aria-label': 'Чем слой рисуется', on: { change: async () => {
      const was = app.layer(), mode = kind.value;
      if (was.flow && !CLOUDS.has(mode)) {
        kind.value = was.renderMode;
        const answer = await question('Сменить тип слоя?', 'У нового типа нет частиц. Граф этого слоя будет удалён.', [['change', 'Сменить и удалить ноды']]);
        if (answer !== 'change' || app.layer() !== was) return;
      }
      set(x => { x.renderMode = mode; if (!CLOUDS.has(mode)) delete x.flow; });
    } } }, (l.asset ? R.KINDS : R.DRAWN_KINDS).map(([id, words]) => el.option({ value: id }, words)));
    sync.push(() => {
      const x = app.layer(), title = R.nameOf(x);
      if (document.activeElement !== name) name.value = title;
      kind.value = x.renderMode;
      selected.textContent = title;
      selected.title = title;
    });
    const main = details('Слой и картинка', !cloud, name, kind, picture(l));
    const groups = R.partsOf(l).map(([title, keys, initial]) => {
      const later = cloud ? keys.filter(key => !fast.includes(key)) : keys;
      return details(title, initial && !cloud, later.map(field), HERE[title]?.());
    });
    const quick = cloud ? el('div', { class: 'ef-layer-quick' },
      ...fast.map(field), button('Открыть ноды', { class: 'is-small', on: () => app.openNodes(l.id) })) : null;
    setChildren(body, quick, main, groups);
  }
  return { node, paint() {
    const l = app.layer(), locked = app.locked(), key = l ? JSON.stringify([l.id, l.renderMode, l.trailPath, l.asset, locked, app.data ? 1 : 0]) : '';
    if (key !== made) {
      made = key;
      if (l) redraw(body, () => build(l)); else {
        sync = [];
        selected.textContent = selected.title = '';
        setChildren(body, el.note({}, 'Выберите слой в списке, на ленте или прямо на сцене.'));
      }
      body.inert = locked; node.classList.toggle('is-locked', Boolean(l) && locked);
    }
    for (const s of sync) s();
  } };
}
