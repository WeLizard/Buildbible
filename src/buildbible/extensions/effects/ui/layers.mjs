// The right side of the workshop: the layers from the nearest to the farthest, and everything the one in hand has.
import { button, choicesOf, count, el, icon, redraw, relabel, setChildren, slider, windowOf } from '/static/kit/kit.mjs';
import { MATTERS } from './admix.mjs';
import { isDrawn, round, writeValue } from './effect.mjs';
import { chosen as filmOf, SIZES } from './film.mjs';
import { endsOf, keyed } from './keys.mjs';
import { motionPart } from './keys-panel.mjs';
import { flightPart } from './aim-panel.mjs';
import { joinUnder, moveRow, nameInside, placeRow, renameKit, rowOf, rowsOf, rowUnder, splitKit } from './kits.mjs';
import { knobsPart } from './knobs-panel.mjs';
import * as R from './rules.mjs';
import { question } from '/static/kit/work.mjs';
import { startsWindow } from './starts-window.mjs';

const CLOUDS = new Set(['burst3d', 'mesh3d']);

export function layersPanel(app) {
  const act = (words, title, how, sign) => button('', { class: 'is-small is-sign', title, 'aria-label': words, on: how }, sign);
  const add = button('', { class: 'is-small is-sign is-yes', 'aria-label': 'Добавить слой', title: 'Добавить слой: огонь, дым, молния, удар и другие заготовки или пустой слой. Слой из своей картинки добавляется из раздела «Спрайты»', on: () => startsWindow(app) }, 'plus');
  const up = act('Ближе', 'Ближе к зрителю (Alt+↑)', () => move(1), 'up');
  const down = act('Дальше', 'Дальше от зрителя (Alt+↓)', () => move(-1), 'lower');
  const twin = act('Сделать копию', 'Сделать копию слоя или группы', () => app.twin(), 'copy');
  const join = act('Объединить с нижним', 'Объединить в группу с тем, что ниже в списке', () => { let made = ''; if (app.edit(effect => { made = joinUnder(effect, app.chosen); }) && made) app.choose(made); }, 'layers');
  const off = act('Удалить', 'Удалить слой или группу (Delete)', () => app.drop(app.chosen), 'trash');
  const list = el('ul', { class: 'ef-layers' }), { previews } = app;
  const lock = el('p', { class: 'ef-layer-lock k-note', role: 'status', hidden: true },
    icon('lock'), el('span', {}));
  const node = el('section', { class: 'k-panel ef-box is-layers', 'aria-label': 'Слои' },
    el('div', { class: 'ef-head ef-layer-toolbar' }, el('h2', {}, 'Слои'), add,
      el('span', { class: 'ef-pair' }, up, down, join, twin, off)), lock, list);
  const move = by => app.edit(effect => { moveRow(effect, app.chosen, by); });

  let held = '';
  /** Keep each card mounted while its name, visibility or preview changes. A card is a layer or a whole ``group``. */
  function row({ id, group }) {
    const eye = el.action({ class: 'ef-eye', on: () => app.edit(effect => {
      const mine = group ? rowOf(effect, id)?.layers || [] : effect.layers.filter(x => x.id === id), on = !mine.some(l => l.visible);
      for (const l of mine) l.visible = on;
    }) });
    const fold = group && el.action({ class: 'ef-fold', on: () => app.unfold(id) }, icon('right', 15));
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
        if (one && one !== id && !app.locked()) app.edit(effect => { placeRow(effect, one, id); });
      },
    } }, eye, main, fold);
    previews.add(thumb);
    let shown = null, words = '', detail = '';
    if (group) li.classList.add('is-group');
    return { id, node: li, thumb, set({ layer, layers, home, ...whole }, chosen, locked) {
      const title = layer ? (home && nameInside(home, layer)) || R.nameOf(layer) : whole.title, many = count(layers.length, 'слой', 'слоя', 'слоёв');
      const caption = layer ? R.underName(layer) : whole.matter ? `Примесь, ${many}` : many, seen = layers.some(l => l.visible);
      li.classList.toggle('is-inside', Boolean(home));
      if (fold) { const open = app.opened.has(id); fold.setAttribute('aria-expanded', String(open)); fold.setAttribute('aria-label', fold.title = open ? 'Свернуть группу' : 'Показать слои группы'); }
      if (words !== title) { words = title; name.textContent = title; main.title = title; eye.setAttribute('aria-label', 'Показывать «' + title + '»'); }
      if (detail !== caption) { detail = caption; under.textContent = caption; under.title = caption; }
      main.setAttribute('aria-pressed', String(chosen));
      li.classList.toggle('is-chosen', chosen);
      li.draggable = !locked && !whole.matter;
      eye.disabled = locked;
      if (shown === seen) return;
      shown = seen;
      li.classList.toggle('is-off', !shown);
      eye.setAttribute('aria-pressed', String(shown));
      eye.title = shown ? 'Спрятать' : 'Показать';
      setChildren(eye, icon(shown ? 'eye' : 'unseen'));
    } };
  }

  let rows = [], ranks = null, drawn = null;
  return { node, move, paint() {
    const { effect, home } = app.now(), tops = rowsOf(effect), locked = app.locked();
    const order = tops.flatMap(r => (r.layer ? [r] : [{ ...r, group: true }, ...(app.opened.has(r.id) ? r.layers.map(l => ({ id: l.id, layer: l, layers: [l], home: r })) : [])]));
    const rank = order.map(l => l.id).join('\n'), chosen = app.chosen !== list.dataset.chosen;
    if (rank !== ranks) {
      const known = new Map(rows.map(r => [r.id, r])), kept = new Set(order.map(l => l.id));
      for (const old of rows) if (!kept.has(old.id)) previews.remove(old.thumb);
      rows = order.map(l => known.get(l.id) || row(l));
      redraw(list, () => setChildren(list, rows.length ? rows.map(r => r.node) :
        el('li', { class: 'k-note' }, 'Слоёв пока нет. Нажми «+» и выбери, с чего начать.')));
      ranks = rank;
    }
    let edited = false;
    order.forEach((l, i) => { if (previews.set(rows[i].thumb, l.layers, effect, home)) edited = true; });
    previews.schedule(edited);
    const key = JSON.stringify([app.chosen, locked, order.map(r => [r.id, r.title, app.opened.has(r.id), r.layers.map(l => [l.name, l.visible, l.renderMode, l.phase])])]);
    if (key === drawn) return;
    drawn = key;
    list.dataset.chosen = app.chosen;
    order.forEach((l, i) => rows[i].set(l, l.id === app.chosen, locked));
    if (chosen) list.querySelector('.ef-layer[aria-pressed="true"]')?.scrollIntoView({ block: 'nearest' });
    // a layer of a group goes among the layers of it, a group or a layer alone — among the rows; what is mixed in has its place already
    const one = order.find(r => r.id === app.chosen), among = one?.home?.layers || tops.filter(r => !r.matter), at = among.findIndex(r => r.id === app.chosen);
    add.disabled = locked;
    up.disabled = locked || at <= 0;
    down.disabled = locked || at < 0 || at >= among.length - 1;
    twin.disabled = locked || !one || Boolean(one.matter);
    off.disabled = locked || !one;
    join.disabled = locked || !one || Boolean(one.home) || !rowUnder(effect, one.id);
    lock.hidden = !locked; lock.lastChild.textContent = app.trial?.part ? 'Только просмотр. Вернись к выстрелу, чтобы менять слои.' : 'Только просмотр. Сохрани черновик, чтобы менять слои этого рецепта.';
  } };
}


const LED = { opacityStart: 'seen', scaleStart: 'scale', rotationStart: 'turn', xStart: 'x', yStart: 'y' };
/** Whether keys tell a value now, so that its own beginning and end mean nothing. */
const told = (l, key) => { const first = Array.isArray(key) ? key[0] : key, channel = LED[first]; return Boolean(channel) && keyed(l.keys, channel) && (l.renderMode === 'surface3d' || endsOf(l, channel)?.[0] === first); };
const PAIRS = { 'opacityStart,opacityEnd': 'Непрозрачность, %', 'scaleStart,scaleEnd': 'Размер', 'rotationStart,rotationEnd': 'Поворот, °', 'start,end': 'Время, с', 'xStart,xEnd': 'Вправо', 'yStart,yEnd': 'Вверх' };

export function layerPanel(app) {
  const heading = el('h2', {}, 'Настройки'), selected = el('span', { class: 'ef-layer-selection k-note' });
  const body = el('div', { class: 'ef-in ef-fields ef-layer-fields' });
  const node = el('section', { class: 'k-panel ef-box is-layer ef-layer-settings', 'aria-label': 'Настройки слоя' },
    el('div', { class: 'ef-head ef-layer-settings-head' }, heading, selected), body);
  const open = new Map();   // which parts the person has opened or closed
  let made = null, sync = [];

  const set = (how, more) => app.edit(() => how(app.layer()), more);
  /** A number with its slider; both write while they are moved, the step is made when they are let go. */
  function numeric(key, words, label = R.titleOf(key)) {
    const duration = () => app.now().effect.duration, range = R.rangeOf(key, app.layer(), duration()), bend = R.bendOf(key), on = v => (bend ? bend.to(v) : v), off = at => (bend ? bend.from(at) : at);
    const write = said => { if (Number.isFinite(said)) set(l => { writeValue(l, key, R.meant(key, said), duration()); }, { live: true }); };
    const input = el.textBox({ class: 'ef-num', type: 'number', step: range.step, 'aria-label': label, on: { input: () => { if (input.value !== '') write(Number(input.value)); }, change: () => { app.commit(); show(true); }, keydown: ev => { if (ev.key === 'Enter') input.blur(); } } });
    const unit = R.unitOf(key), value = R.shown(key, app.layer()[key]);
    const line = slider(label, { min: on(range.from), max: on(range.to), step: bend ? 1 : range.step, value: on(value),
      zero: bend ? 0 : Math.max(range.from, Math.min(range.to, 0)), say: at => [off(at), unit].filter(x => x !== '').join(' '), change: at => write(off(at)) });
    line.addEventListener('change', () => app.commit()); line.firstChild.remove();   // the name and the number stand above it already
    const show = always => {
      const l = app.layer(), v = R.shown(key, l[key]), slide = line.querySelector('input'), now = R.rangeOf(key, l, duration());
      if (key === 'start') {
        input.disabled = slide.disabled = app.locked() || !!app.linked(l.id);
        input.title = slide.title = app.linked(l.id) ? 'Начало задано в «Связях»' : '';
      }
      if ((always || document.activeElement !== input) && Number(input.value || NaN) !== v) input.value = v;
      if (bend) { if (off(Number(slide.value)) !== v) line.set(on(v)); return; }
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
    const [words, list] = R.CHOICES[key], select = el.dropdown({ on: { change: () => set(l => { l[key] = select.value; }) } }, choicesOf(list, (id, said) => (key === 'trailPath' && id === 'arc' && app.layer().renderMode === 'mesh3d' ? 'Прямая' : said)));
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
    const main = details('Слой и картинка', true, name, kind, picture(l));
    const groups = R.partsOf(l).map(([title, keys, initial]) => details(title, initial, keys.filter(key => !told(l, key)).map(field), HERE[title]?.()));
    const moving = motionPart(app), knobs = knobsPart(app, l.id); sync.push(moving.paint, knobs.paint);
    setChildren(body, knobs.node, cloud ? nodes(l.id) : null, everything(details('Движение', Boolean(l.keys), moving.node), main, groups));
  }
  const nodes = id => button('Открыть ноды', { class: 'is-small ef-to-nodes', title: 'Собрать вид и движение частиц из нод', on: () => app.openNodes(id) }, 'graph');
  /** All the numbers there are: under the knobs, closed until somebody wants them. */
  const everything = (...parts) => details('Подробные настройки', false, ...parts);
  /** A group in hand: its name and its size; of what is mixed in — where it is ruled from. */
  function buildGroup({ id, matter }) {
    sync = [];
    sync.push(() => { const { title } = app.group(); selected.textContent = selected.title = title; });
    if (matter) { setChildren(body, el.note({}, `«${MATTERS[matter].title}» — примесь ко всему эффекту: меняет его вид и сама идёт за ним. Сила задаётся в «Примесях».`)); return; }
    const name = el.textBox({ maxlength: 80, 'aria-label': 'Название группы', on: { change: () => { const said = name.value.trim(); if (said) app.edit(effect => renameKit(effect, id, said)); else name.value = app.group().title; }, keydown: ev => { if (ev.key === 'Enter') name.blur(); } } });
    const knobs = knobsPart(app, id); sync.push(knobs.paint, () => { if (document.activeElement !== name) name.value = app.group().title; });
    const flight = flightPart(app, id); sync.push(flight.paint);
    setChildren(body, knobs.node, flight.node, el('label', { class: 'ef-field-row is-choice ef-kit-name' }, el('span', { class: 'k-label' }, 'Название'), name), el('div', { class: 'ef-here' }, button('Разъединить', { class: 'is-small', title: 'Слои останутся на своих местах, каждый сам по себе', on: () => app.edit(effect => { splitKit(effect, id); }) && app.choose('') })),
      el.note({}, 'Тяни на сцене, чтобы двигать всё вместе, за угол рамки — чтобы менять размер. Нажми на слой ещё раз, чтобы взять его одного.'));
  }
  /** The camera in hand: how it goes, the shape of its picture, and what is done with all of it. */
  function buildEye() {
    sync = []; selected.textContent = selected.title = '';
    const shape = el.dropdown({ title: 'Рамка на сцене и размер ролика', on: { change: () => { app.keep('effectFilm', { ...filmOf(app.kept.effectFilm), size: shape.value }); app.show(); } } }, SIZES.map(([w, h, words]) => el.option({ value: `${w}x${h}` }, `${w} × ${h}, ${words}`)));
    const look = button('Смотреть из камеры', { class: 'is-small', on: () => app.lookFrom('camera') }, 'eye'), moving = motionPart(app);
    sync.push(() => { shape.value = filmOf(app.kept.effectFilm).size; look.hidden = app.looksFrom() === 'camera'; }, moving.paint);
    setChildren(body, el.note({}, 'Тяни сцену, чтобы облететь эффект. Колесо приближает, правая кнопка сдвигает. Каждое движение ложится ключом на ту секунду, которую показывает лента.'),
      el('div', { class: 'ef-here' }, look, button('Весь эффект в кадр', { class: 'is-small', on: () => app.aimAtAll() }, 'full'), button('Убрать камеру', { class: 'is-small', on: () => app.dropCamera() }, 'trash')),
      el('label', { class: 'ef-field-row is-choice' }, el('span', { class: 'k-label' }, 'Рамка'), shape), moving.node);
  }
  return { node, paint() {
    const l = app.layer(), locked = app.locked(), group = app.group(), eye = Boolean(app.moves.camera()), whole = !l && !eye && !group && app.now().effect.layers.length > 0;
    const key = l ? JSON.stringify([l.id, l.renderMode, l.trailPath, l.asset, locked, app.data ? 1 : 0, Object.values(LED).filter(c => keyed(l.keys, c))]) : group ? `${group.id} ${locked} ${Boolean(app.now().effect.kits?.[group.id]?.flight)}` : eye ? `camera ${locked}` : whole ? `whole ${locked}` : '';
    if (key !== made) {
      made = key;
      relabel(heading, eye ? 'Камера' : whole ? 'Весь эффект' : l || group ? 'Настройки:' : 'Настройки');
      if (l) redraw(body, () => build(l)); else if (group) buildGroup(group); else if (eye) buildEye(); else {
        sync = [];
        selected.textContent = selected.title = '';
        const moving = whole ? motionPart(app) : null, knobs = whole ? knobsPart(app, '') : null; if (whole) sync.push(moving.paint, knobs.paint);
        setChildren(body, knobs?.node, el.note({}, whole ? 'Меняется всё сразу. Чтобы настроить один слой, выбери его в списке, на ленте или на сцене.' : 'Нажми на картинку слева, и она появится на сцене. Потом выбери слой в списке, на ленте или прямо на сцене.'),
          whole ? everything(details('Движение', true, moving.node), details('Общий вид', true, app.tuning)) : null);
      }
      body.inert = locked; node.classList.toggle('is-locked', (Boolean(l) || eye || whole || group) && locked);
    }
    for (const s of sync) s();
  } };
}
