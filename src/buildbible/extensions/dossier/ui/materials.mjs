// «Материалы»: the maps of a thing on the thing itself, its sides and what it puts on. A file is handed in by dropping it here: its name
// tells what it is, and the window «В карточку вещи» shows that before anything is saved.
import { button, el, icon, inside, link, redraw, segmented, setChildren, stem, toast } from '/static/kit/kit.mjs';
import { filesFor } from './hand.mjs';
import * as R from './rules.mjs';

const HERE = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const UNFOLDED = 'uv';

/** ``view`` — the one window with a model (kit/model.mjs): the page moves it into ``stand`` and back. ``hand(files)`` puts files of the computer
 *  into the card: ``[{file, role, worn, made_from}]``, ``open(path)`` shows a file in the viewer, ``model()`` — the path of the model in the window. */
export function materialsView(app, view, { open, hand, model: shownModel }) {
  const M = { got: null, on: false, from: '', picks: {}, at: 0, title: '' };

  // ---- the parts that stand still ----
  const { chooser, ask, drops } = filesFor(hand);
  const strip = el('div', { class: 'ds-drop', hidden: !inside() }, icon('down', 18), el('span', {}, 'Перетащите файлы сюда: модели, карты, виды, звуки. Что это за файл, видно по имени.'), button('Выбрать файлы', { class: 'is-small', on: () => ask() }), chooser);
  const stand = el('div', { class: 'ds-scene' }), source = el('div', { class: 'ds-source' }), channels = el('div', { class: 'ds-channels' }), note = el('p', { class: 'ds-note', hidden: true });
  const model = el('section', { class: 'k-panel ds-look', 'aria-label': 'Модель' }, el.panelHead(el('h2', {}, 'Модель'), source), channels, stand, note);
  const maps = el('section', { class: 'k-panel', 'aria-label': 'Карты материала' }), sides = el('section', { class: 'k-panel', 'aria-label': 'Виды' }), worn = el('div', { class: 'ds-worn' });
  const both = el('div', { class: 'ds-both' }, model, el('div', { class: 'ds-column' }, maps, sides));
  const node = el('div', { class: 'ds-mats' }, strip, both, worn);

  // ---- what there is ----
  const parts = () => M.got?.kit?.parts || [], mapParts = () => parts().filter(R.mapOf), sideParts = () => parts().filter(R.viewOf);
  const surface = () => view.maps?.materials[M.at] || null;
  /** What the model carries itself: ``{roughness: [2048, 2048]}`` of the material chosen, or of all of them together. */
  const own = (all = false) => (!view.maps ? {} : all ? Object.assign({}, ...view.maps.materials.map(m => view.maps.own(m))) : surface() ? view.maps.own(surface()) : {});
  const fileOf = part => R.mapFile(part, M.picks[part.id]);
  /** Whether there are files that can be put on the model; of several materials they go on the one that is chosen, at first the largest. */
  const suits = () => Boolean(view.maps?.unfolds) && mapParts().some(p => fileOf(p));
  const dressed = () => M.from === 'files' && suits();

  async function dress() {
    if (!view.maps) return;
    const { files, down } = dressed() ? R.mapSet(mapParts(), f => app.url(f.path, HERE ? 0 : 1024, f.time), M.picks) : { files: null, down: false };
    try { if (await view.maps.wear(files, { down, only: surface() })) paint(); } catch (e) { M.from = 'model'; toast(e.message, true); dress(); }
  }

  // ---- the model and its switches ----
  function paintModel() {
    const has = R.modelsOf(M.got.card.media).length > 0, pick = has && suits() && Object.keys(own(true)).length > 0, many = view.maps?.materials.length > 1;
    model.hidden = !has;
    both.classList.toggle('is-alone', !has);
    setChildren(source, pick ? segmented('Откуда карты', [['model', 'Из модели', null, 'Карты, которые лежат внутри файла модели'], ['files', 'Из файлов', null, 'Карты из отдельных файлов вещи: так видно, как они лягут']], dressed() ? 'files' : 'model', id => { M.from = id; dress(); }) : null);
    const wears = view.maps?.wearing() || [], shown = [['', 'Полный материал'], ...mapParts().filter(p => wears.includes(R.mapOf(p))).map(p => [R.mapOf(p), p.title]), ...(view.maps?.unfolds ? [[UNFOLDED, 'Развёртка', null, 'Клетки с номерами вместо материала: видно швы и где картинка растянута']] : []), ...(view.maps ? [['clay', 'Глина', null, 'Одна серая глина: видна форма'], ['wire', 'Сетка', null, 'Только рёбра треугольников']] : [])];
    channels.hidden = shown.length < 2;
    redraw(channels, () => setChildren(channels, segmented('Что видно на модели', shown, view.shown, id => view.channel(id), { class: 'is-free' })));
    const said = !view.maps ? '' : !view.maps.unfolds ? 'У модели нет развёртки: картинки на неё не лягут.'
      : !wears.length ? 'Карт у модели пока нет: на ней ровный цвет.'
        : dressed() && many ? `Карты из файлов надеты на материал «${surfaceName(M.at)}». Другой выбирается справа, над картами.`
          : dressed() && !Object.keys(own(true)).length ? 'Внутри модели карт нет: на ней карты из отдельных файлов.' : '';
    note.textContent = said; note.hidden = !said;
  }

  /** The square of a tile: the picture itself, to be pressed, or the empty place a file can be put on. */
  const square = (name, id, src, words, press, more = {}) => (press || !inside() || words
    ? el(press ? 'button' : 'span', { ...(press ? { type: 'button', on: press } : {}), class: 'ds-tile-pic', 'aria-label': name, 'data-id': id, ...more }, src ? el('img', { src, alt: '', loading: 'lazy', decoding: 'async' }) : el('span', {}, words))
    : el.action({ class: 'ds-tile-pic', title: 'Выбрать файл. Его можно и перетащить сюда', 'aria-label': `Добавить: ${name}`, 'data-id': id, on: () => ask({ role: more.role }, false) }, icon('plus', 20)));

  // ---- the maps ----
  const surfaceName = i => view.maps.materials[i].name || `Материал ${i + 1}`;
  const acts = (...list) => (inside() ? el('span', { class: 'ds-tile-acts' }, list) : null);

  function mapTile(p) {
    const id = R.mapOf(p), f = fileOf(p), files = R.mapFiles(p), held = own()[id], mine = held && !(f && dressed()), on = view.maps?.wearing().includes(id) || false, now = view.shown === id;
    const there = mine || Boolean(f) || p.files.length > 0, three = f && !mine && f.role === 'maps.orm';
    const size = R.pixels(mine ? held : f?.px), at = mine || !f ? 'внутри модели' : R.fileName(f.path);
    const src = mine ? view.maps.picture(surface(), id) : f ? app.url(f.path, 256, f.time) : '';
    const press = on ? () => view.channel(view.shown === id ? '' : id) : f ? () => open(f.path) : null;
    return drops(el('li', { class: `ds-tile${there ? '' : p.must ? ' is-wait' : ' is-none'}`, 'data-id': p.id },
      square(p.title, p.id, src, there ? 'внутри' : '', press, press ? { title: on ? 'Показать эту карту на модели' : 'Открыть файл', 'aria-pressed': on ? String(now) : null } : { role: `maps.${id}` }),
      el('b', {}, p.title),
      there ? [files.length > 1 && !mine ? el.dropdown({ 'aria-label': `Какой файл: ${p.title}`, on: { change: ev => { M.picks[p.id] = ev.target.value; if (dressed()) dress(); else paint(); } } }, files.map(x => el.option({ value: x.path, selected: x === f }, R.fileName(x.path)))) : f && !mine ? link(at, () => open(f.path), { class: 'ds-tile-file', title: `Открыть файл ${at}` }) : el('small', { title: at }, at),
        three ? el('small', {}, 'три карты в одном файле') : null, size ? el('small', { class: 'is-done' }, icon('done', 13), size) : null] : el('small', { class: 'ds-lack' }, p.must ? 'не хватает' : 'нет'),
      there ? acts(link(f ? 'Заменить' : 'Добавить', () => ask({ role: `maps.${id}` }, false), { 'aria-label': `${f ? 'Заменить' : 'Добавить'}: ${p.title}` })) : null), { role: `maps.${id}` });
  }

  function paintMaps() {
    const list = mapParts(), all = view.maps?.materials || [], inner = own(true);
    maps.hidden = !list.length;
    if (!list.length) return;
    const which = all.length > 1 ? el.dropdown({ 'aria-label': 'Материал модели', on: { change: ev => { M.at = Number(ev.target.value); if (dressed()) dress(); else paint(); } } }, all.map((m, i) => el.option({ value: i, selected: i === M.at }, surfaceName(i)))) : null;
    redraw(maps, () => setChildren(maps, el.panelHead(el('h2', {}, 'Карты материала'), which, el('small', {}, `есть ${R.mapsThere(list, inner)} из ${list.length}`)), el('ul', { class: 'ds-tiles' }, list.map(mapTile))));
  }

  // ---- the sides ----
  function sideTile(p) {
    const f = R.ownFiles(p)[0], role = `view.${R.viewOf(p)}`;
    return drops(el('li', { class: `ds-tile${f ? '' : p.must ? ' is-wait' : ' is-none'}`, 'data-id': p.id },
      square(p.title, p.id, f && app.url(f.path, 256, f.time), '', f && (() => open(f.path)), f ? { title: 'Открыть картинку' } : { role }),
      el('b', {}, p.title), f ? el('small', { title: R.fileName(f.path) }, R.fileName(f.path)) : el('small', { class: 'ds-lack' }, p.must ? 'не хватает' : 'нет'),
      f ? acts(link('Заменить', () => ask({ role }, false), { 'aria-label': `Заменить: ${p.title}` })) : null), { role });
  }
  async function photograph(press) {
    press.disabled = true;
    try {
      // the picture shows the maps that are put on the model too: whose they are goes with it
      const dressing = dressed() ? mapParts().map(fileOf).filter(Boolean).map(f => f.path) : [], from = [shownModel(), ...dressing].filter(Boolean).map(R.refOf), made = await view.portraits(sideParts().map(R.viewOf)), name = stem(M.got.card.name, 'model');
      hand(made.map(({ side, blob }) => ({ file: new File([blob], `${name}_${side}.png`, { type: 'image/png' }), role: `view.${side}`, made_from: from })));
    } catch (e) { toast(`Виды не снялись: ${e.message}`, true); }
    press.disabled = false;
  }
  function paintSides() {
    const list = sideParts();
    sides.hidden = !list.length;
    redraw(sides, () => setChildren(sides, el.panelHead(el('h2', {}, 'Виды'),
      inside() && view.maps ? button('Снять с модели', { class: 'is-small', title: 'Снимки модели с этих сторон при ровном свете. Откроется окно: что из них взять', on: ev => photograph(ev.currentTarget) }, 'capture') : null), el('ul', { class: 'ds-tiles' }, list.map(sideTile))));
  }

  // ---- what the character puts on ----
  function wornCard(row) {
    const at = id => row.kit.parts.find(p => p.id === id), list = row.kit.parts.filter(R.mapOf), n = R.mapsThere(list), body = at('mesh')?.files[0], picture = at('concept')?.files[0] || at('basecolor')?.files[0], less = list.length - n;
    const names = list.filter(p => p.files.length).map(p => p.title);
    return drops(el('li', { class: 'ds-worn-card', 'data-name': row.name },
      el(picture ? 'button' : 'span', { ...(picture ? { type: 'button', title: 'Открыть картинку', 'aria-label': `Открыть картинку: ${row.name}`, on: () => open(picture.path) } : {}), class: 'ds-worn-pic' }, picture ? el('img', { src: app.url(picture.path, 256, picture.time), alt: '', loading: 'lazy', decoding: 'async' }) : icon('cube', 26)),
      el('div', { class: 'ds-worn-words' }, el('b', {}, row.name), row.about ? el('p', {}, row.about) : null,
        body ? link(R.fileName(body.path), () => open(body.path), { title: 'Открыть модель' }) : el('small', { class: 'ds-lack' }, 'модели нет'),
        el('span', { class: 'ds-meter', style: `--n:${n / list.length}`, title: names.join(', ') || null }, `карт ${n} из ${list.length}`),
        names.length ? el('small', {}, names.join(', ')) : null,
        inside() && (less || !body) ? link(body ? `Добавить карты: ${less}` : 'Добавить файлы', () => ask({ worn: row.name }), { 'aria-label': `Добавить файлы: ${row.name}` }) : null)), { worn: row.name }, true);
  }
  function paintWorn() {
    const tables = (M.got?.worn || []).filter(t => t.rows.length);
    worn.hidden = !tables.length;
    redraw(worn, () => setChildren(worn, tables.map(t => el('section', { class: 'k-panel', 'aria-label': t.title }, el.panelHead(el('h2', {}, t.title), el('small', {}, `с файлами ${t.rows.filter(r => r.kit.parts.some(p => p.files.length)).length} из ${t.rows.length}`)), el('ul', { class: 'ds-worn-list' }, t.rows.map(wornCard))))));
  }

  function paint() { if (!M.on || !M.got) return; paintModel(); paintMaps(); paintSides(); paintWorn(); }

  return {
    node, stand, ask,
    /** Another thing, or the same one read anew. */
    took(got, anew) { M.got = got; if (anew) Object.assign(M, { from: '', picks: {}, at: 0 }); if (M.on && !anew && dressed()) dress(); paint(); },
    /** The maps of a model that has come: a model with none of its own is dressed in the files at once. */
    came() { M.at = 0; if (!M.from && suits() && !Object.keys(own(true)).length) M.from = 'files'; if (M.on) { paint(); if (dressed()) dress(); } },
    enter() { M.on = true; paint(); if (dressed()) dress(); },
    /** The model goes back the way it is. */
    leave() { if (!M.on) return; M.on = false; view.channel(''); if (view.maps) view.maps.wear(null); },
    channelled: id => { const box = channels.firstChild; box?.set?.(id); for (const b of maps.querySelectorAll('.ds-tile-pic[aria-pressed]')) b.setAttribute('aria-pressed', String(R.mapOf(parts().find(p => p.id === b.dataset.id)) === id)); },
  };
}
