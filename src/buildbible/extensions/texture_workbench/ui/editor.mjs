// The editor of a seamless tile: a frame on the picture, the tile beside it and the same tile laid many times below. Everything is
// shown at once by the page (tilekit.mjs) and made by the operation of the same formulas when it is saved.
import { button, el, icon, link, segmented, setChildren, slider, toast, windowOf } from '/static/kit/kit.mjs';
import { filePicker, fileRow, orders } from '/static/kit/work.mjs';
import { cropEditor } from './crop.mjs';
import * as R from './rules.mjs';
import { canvas, compose, pixels, renderTile, seamSeen, suggestCrop, tooBig } from './tilekit.mjs';

const VIEW = 768, UNDO = 40;  // pixels of the tile that is only looked at; steps back

export function editorMode(app) {
  const { project } = app;
  /** source — {title, root, path | ref | file, url}; from — the entry it was opened from; into — the tile whose next version is made. */
  const S = { source: null, picture: null, s: null, from: null, into: null, linked: true, many: false, rows: 3, lines: true, centre: true, title: '', said: null, run: 0, ...app.kept.editor };
  const undo = [];
  let frame = 0, tile = null;

  // ---- the frame of the page --------------------------------------------------------------------------------------------------------------

  const panel = (title, ...more) => { const box = el('div', { class: 'tx-panel-body' }), node_ = el('section', { class: 'k-panel', 'aria-label': title }, el.panelHead(el('h2', {}, title), more), box); node_.body = box; return node_; };
  const sets = panel('Наборы настроек'), tune = panel('Настройка плитки'), save = panel('Сохранение');
  const caption = el('p', { class: 'tx-caption' }), outcome = el('p', { class: 'tx-caption' }), verdict = el('p', { class: 'tx-verdict', role: 'status' });
  const back = button('Отменить', { class: 'is-small', disabled: true, title: 'Вернуть, как было до последней правки', on: () => stepBack() }, 'turn');
  const zoom = segmented('Масштаб', [[1, 'Вписать'], [2, '2×'], [4, '4×']], 1, k => crop.zoom(k));
  const tileBox = el('div', { class: 'tx-tile' }), wall = el('canvas', { class: 'tx-wall', role: 'img', 'aria-label': 'Плитка, уложенная много раз' }), wallBox = el('div', { class: 'tx-wall-box' }, wall);
  const crop = cropEditor({ start: again => { if (!again) push(); }, change: f => { Object.assign(S.s, f); if (S.linked) fitShape(); later(); numbers(); }, finish: () => { paintTune(); paintSets(); keep(); } });
  const cut = el('div', { class: 'tx-pair-stage' },
    el('div', {}, caption, el('div', { class: 'tx-line' }, button('Другая картинка', { class: 'is-small', on: pickPicture }, 'folder'), zoom), crop.node),
    el('div', {}, outcome, el('div', { class: 'tx-line' }, verdict), tileBox));
  const empty = el('div', { class: 'tx-empty' }, icon('scissors', 34), el('p', {}, 'Плитка вырезается из фотографии или рисунка: рамка на картинке, рядом готовая плитка, внизу она же много раз подряд.'),
    el('div', { class: 'tx-line' }, button('Выбрать картинку', { class: 'is-go', on: pickPicture }, 'folder')), el('small', {}, 'Можно перетащить сюда или вставить из буфера'));
  const top = panel('Исходная картинка и плитка', back);
  const linesOn = el.check({ checked: S.lines, on: { change: () => { S.lines = linesOn.checked; paintWall(); } } }), centreOn = el.check({ checked: S.centre, on: { change: () => { S.centre = centreOn.checked; paintWall(); } } });
  const below = panel('Проверка повтора', el.toggle({}, linesOn, 'Границы'), el.toggle({}, centreOn, 'Стык в середине'), segmented('Сколько рядов', [[2, '2 ряда'], [3, '3 ряда'], [6, '6 рядов']], S.rows, n => { S.rows = n; paintWall(); }));
  below.body.append(wallBox);
  const node = el('div', { class: 'tx-editor' }, el('div', { class: 'tx-tools' }, sets, tune, save), el('div', { class: 'tx-work' }, top, below));
  new ResizeObserver(() => paintWall()).observe(wallBox);

  // ---- changes -----------------------------------------------------------------------------------------------------------------------------------

  const keep = () => app.keep('editor', S.source && !S.source.file ? { linked: S.linked, title: S.title, last: { source: { ...S.source, url: undefined }, s: S.s, from: S.from, into: S.into } } : {});
  function push() { undo.push({ s: { ...S.s }, source: S.source, picture: S.picture, title: S.title, from: S.from, into: S.into }); if (undo.length > UNDO) undo.shift(); back.disabled = false; }
  function stepBack() {
    const was = undo.pop();
    back.disabled = !undo.length;
    if (!was) return;
    const same = was.source === S.source;
    Object.assign(S, was);
    if (same) crop.set(S.s); else stagePicture();
    paint(); keep();
  }
  /** One change of the settings: it can be taken back. A slider takes its step back as one. */
  function change(more, again = false) { if (!again) push(); Object.assign(S.s, more); later(); keep(); }
  const slide = () => { let held = false; return { change: (key, v) => { change({ [key]: v }, held); if (!held) { held = true; addEventListener('change', () => { held = false; paintSets(); }, { once: true }); } } }; };
  const fitShape = () => Object.assign(S.s, R.linked(S.s, 'width', S.s.width));
  const later = () => { if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw(); }); };

  document.addEventListener('keydown', ev => { if (app.mode === 'editor' && (ev.ctrlKey || ev.metaKey) && ev.code === 'KeyZ' && !ev.shiftKey && !ev.target.closest('input:not([type="checkbox"]):not([type="range"]), textarea, dialog')) { ev.preventDefault(); stepBack(); } });

  // ---- drawing -----------------------------------------------------------------------------------------------------------------------------------------

  function draw() {
    if (!S.picture) return;
    const bad = tooBig(S.s), scale = Math.min(1, VIEW / Math.max(S.s.width, S.s.height));
    tile = renderTile(S.picture, S.s, scale);
    tile.className = S.s.nearest ? 'is-sharp' : '';
    setChildren(tileBox, tile);
    const w = S.s.width * S.s.columns, h = S.s.height * S.s.rows, seen = seamSeen(pixels(tile), pixels(tile, Math.max(1, Math.round(tile.width * Math.min(1, 256 / Math.max(tile.width, tile.height)))), Math.max(1, Math.round(tile.height * Math.min(1, 256 / Math.max(tile.width, tile.height))))));
    outcome.textContent = `Плитка ${S.s.width} × ${S.s.height}${w * h > S.s.width * S.s.height ? `, полотно ${w} × ${h}` : ''}`;
    S.seen = seen;
    verdict.title = seen ? 'Противоположные края отличаются сильнее, чем соседние точки внутри. Посмотрите на стык внизу' : '';
    verdict.className = `tx-verdict ${bad ? 'is-bad' : seen ? 'is-wait' : 'is-ok'}`;
    setChildren(verdict, icon(bad || seen ? 'eye' : 'tick', 15), bad || (seen ? 'Шов может быть заметен' : 'Шов не виден'));
    paintWall(); desk.paint();
  }
  /** The tile laid as on a wall: as many as fit beside one another, the middle of the window on a corner of four tiles or on a tile. */
  function paintWall() {
    const w = wallBox.clientWidth, h = wallBox.clientHeight, ratio = Math.min(2, globalThis.devicePixelRatio || 1);
    if (!tile || !w || !h) return;
    wall.width = w * ratio; wall.height = h * ratio;
    const high = wall.height / S.rows, k = high / tile.height, wide = tile.width * k, ctx = wall.getContext('2d'), small = canvas(Math.max(1, Math.round(wide)), Math.max(1, Math.round(high))), x = small.getContext('2d');
    x.imageSmoothingEnabled = !S.s.nearest; x.imageSmoothingQuality = 'high'; x.drawImage(tile, 0, 0, small.width, small.height);
    const start = (size, step) => { const at = S.centre ? size / 2 : size / 2 - step / 2; return at - Math.ceil(at / step) * step; };
    const left = start(wall.width, small.width), up = start(wall.height, small.height);
    for (let y = up; y < wall.height; y += small.height) for (let at = left; at < wall.width; at += small.width) ctx.drawImage(small, Math.round(at), Math.round(y));
    if (!S.lines) return;
    ctx.strokeStyle = 'rgba(111,211,220,.8)'; ctx.lineWidth = ratio; ctx.beginPath();
    for (let at = left; at < wall.width; at += small.width) { ctx.moveTo(Math.round(at) + .5, 0); ctx.lineTo(Math.round(at) + .5, wall.height); }
    for (let y = up; y < wall.height; y += small.height) { ctx.moveTo(0, Math.round(y) + .5); ctx.lineTo(wall.width, Math.round(y) + .5); }
    ctx.stroke();
    if (S.centre) { ctx.lineWidth = 2 * ratio; ctx.beginPath(); ctx.arc(wall.width / 2, wall.height / 2, 11 * ratio, 0, Math.PI * 2); ctx.stroke(); }
  }

  // ---- the panels ---------------------------------------------------------------------------------------------------------------------------------------------

  function paintSets() {
    const own = Object.entries(app.presets).map(([name, s]) => [`own:${name}`, name, R.readSet(s)]), all = [...R.BUILT_IN, ...own], now = S.s && all.find(([, , s]) => R.sameSet(S.s, s, S.linked));
    const option = ([id, name]) => el.option({ value: id, selected: now?.[0] === id }, name);
    const pick = el.dropdown({ 'aria-label': 'Набор настроек', disabled: !S.s, on: { change: () => { const one = all.find(a => a[0] === pick.value); if (!one) return; push(); Object.assign(S.s, one[2]); if (S.linked) fitShape(); S.many = S.s.columns * S.s.rows > 1; later(); keep(); paintTune(); paintSets(); } } },
      now ? null : el.option({ value: '', selected: true }, 'Свои настройки'), el('optgroup', { label: 'Готовые' }, R.BUILT_IN.map(option)), own.length ? el('optgroup', { label: 'Ваши' }, own.map(option)) : null);
    setChildren(sets.body, pick, el('div', { class: 'tx-line' }, button('Запомнить нынешние', { class: 'is-small', disabled: !S.s, on: nameSet }, 'plus'), now?.[0].startsWith('own:') ? button('Удалить', { class: 'is-small', on: async () => { try { app.presets = (await app.act('preset_remove', { name: now[1] })).presets; paintSets(); } catch (e) { toast(e.message, true); } } }) : null));
  }
  function nameSet() {
    const name = el.textBox({ maxlength: 80, placeholder: 'Например: кирпич крупно', 'aria-label': 'Название набора' }), said = el('p', { class: 'k-bad', role: 'alert' });
    const store = async () => { try { app.presets = (await app.act('preset_save', { name: name.value, settings: R.keptOf(S.s) })).presets; shut.close(); paintSets(); } catch (e) { said.textContent = e.message; } };
    name.addEventListener('keydown', ev => { if (ev.key === 'Enter') store(); });
    const shut = windowOf('Запомнить настройки', [el.note({}, 'Запомнятся размер, смешивание краёв, поворот и цвет. Рамка своя у каждой картинки.'), name, said, el.actions(button('Запомнить', { class: 'is-yes', on: store }, 'tick'))], { class: 'is-small' });
    name.focus();
  }

  const fields = {};
  /** A whole number that is taken when the field is left or Enter is pressed. */
  function field(label, key, { min = 1, max = 4096, set = v => ({ [key]: v }) } = {}) {
    const input = el.textBox({ type: 'text', inputmode: 'numeric', value: S.s[key], 'aria-label': label, on: { change: () => { const n = Math.round(Number(input.value.replace(',', '.'))); if (Number.isFinite(n) && input.value.trim()) change(set(R.clamp(n, min, max))); numbers(); crop.set(S.s); paintSets(); } } });
    fields[key] = input;
    return el('label', { class: 'k-field tx-number' }, el('span', { class: 'k-label' }, label), input);
  }
  const numbers = () => { for (const [key, input] of Object.entries(fields)) if (document.activeElement !== input || input.value === '') input.value = S.s[key]; };
  const folds = new Set(S.open || ['seam']);
  const fold = (id, title, note, ...inside) => el('details', { class: 'tx-fold', open: folds.has(id), on: { toggle: ev => { if (ev.target.open) folds.add(id); else folds.delete(id); } } }, el('summary', {}, title, note ? el('small', {}, note) : null), el('div', { class: 'tx-fold-body' }, inside));

  function paintTune() {
    if (!S.s) { setChildren(tune.body, el.note({}, 'Появится вместе с картинкой.')); return; }
    const s = S.s, w = S.picture.width, h = S.picture.height, held = slide();
    const check = (words, key, hint) => { const input = el.check({ checked: s[key], on: { change: () => { change({ [key]: input.checked }); paintTune(); paintSets(); } } }); return el.toggle({ title: hint }, input, words); };
    const percent = (label, key, min, max, zero, title) => slider(label, { min, max, step: 1, value: s[key], zero, title, say: v => `${v} %`, change: v => held.change(key, v) });
    const linked = el.check({ checked: S.linked, on: { change: () => { S.linked = linked.checked; if (S.linked) { push(); fitShape(); later(); numbers(); } keep(); } } });
    const seams = [s.seam_x && 'бока', s.seam_y && 'верх и низ'].filter(Boolean).join(', '), turned = [s.rotation && `${s.rotation * 90}°`, (s.flip_x || s.flip_y) && 'отражена'].filter(Boolean).join(', '), coloured = s.brightness !== 100 || s.contrast !== 100 || s.saturation !== 100 || s.nearest;
    setChildren(tune.body,
      button('Подобрать повтор', { title: 'Найти на картинке ровный узор и поставить рамку на целое число повторов', on: suggest }, 'spark'),
      segmented('Что сделать', [['one', 'Одна плитка'], ['many', 'Полотно']], S.many ? 'many' : 'one', id => { S.many = id === 'many'; change(S.many ? { columns: Math.max(2, s.columns), rows: Math.max(2, s.rows) } : { columns: 1, rows: 1 }); paintTune(); }, { class: 'is-wide' }),
      S.many ? el('div', { class: 'tx-pair' }, field('Плиток в ряду', 'columns', { max: 16 }), field('Рядов', 'rows', { max: 16 })) : null,
      el('div', { class: 'tx-pair' }, field('Ширина, точек', 'width', { set: v => (S.linked ? R.linked(S.s, 'width', v) : { width: v }) }), field('Высота, точек', 'height', { set: v => (S.linked ? R.linked(S.s, 'height', v) : { height: v }) })),
      el.toggle({}, linked, 'Сохранять форму рамки'),
      fold('seam', 'Смешать края', seams, el('div', { class: 'tx-line' }, check('Левый с правым', 'seam_x'), check('Верхний с нижним', 'seam_y')), percent('Полоса смешивания', 'blend', 1, 40, 1, 'Какая часть стороны плавно переходит в противоположную'), el.note({}, 'Если картинка и так повторяется ровно, смешивать не нужно: рисунок у края задвоится.')),
      fold('frame', 'Рамка и поворот', turned, el('div', { class: 'tx-pair' }, field('Слева', 'x', { min: 0, max: w - 1, set: v => ({ x: Math.min(v, w - S.s.crop_width) }) }), field('Сверху', 'y', { min: 0, max: h - 1, set: v => ({ y: Math.min(v, h - S.s.crop_height) }) }), field('Ширина рамки', 'crop_width', { max: w, set: v => shaped({ crop_width: v, x: Math.min(S.s.x, w - v) }) }), field('Высота рамки', 'crop_height', { max: h, set: v => shaped({ crop_height: v, y: Math.min(S.s.y, h - v) }) })),
        el('div', { class: 'tx-line' }, button('Вся картинка', { class: 'is-small', on: () => { change(shaped({ x: 0, y: 0, crop_width: w, crop_height: h })); crop.set(S.s); numbers(); } }), button('Повернуть', { class: 'is-small', on: () => { change({ rotation: (s.rotation + 1) % 4, width: s.height, height: s.width }); paintTune(); } }, 'refresh')), el('div', { class: 'tx-line' }, check('Отразить вбок', 'flip_x'), check('Отразить вверх ногами', 'flip_y'))),
      fold('colour', 'Цвет', coloured ? 'изменён' : '', percent('Яркость', 'brightness', 0, 200, 100), percent('Контраст', 'contrast', 0, 200, 100), percent('Насыщенность', 'saturation', 0, 200, 100), check('Без сглаживания', 'nearest', 'Для пиксельной графики')));
  }
  const shaped = more => (S.linked ? { ...more, ...R.linked({ ...S.s, ...more }, 'width', S.s.width) } : more);
  function suggest() { try { const f = suggestCrop(S.picture); change(shaped(f)); crop.set(S.s); numbers(); paintSets(); toast(`Найден повтор: рамка ${f.crop_width} × ${f.crop_height}`); } catch (e) { toast(e.message, true); } }

  // ---- saving -----------------------------------------------------------------------------------------------------------------------------------------------------

  const title = el.textBox({ maxlength: 80, placeholder: 'Название плитки', 'aria-label': 'Название плитки', on: { input: () => { S.title = title.value; keep(); desk.paint(); } } }), run = el('div', { class: 'tx-run' }), told = el('p', { class: 'k-held', role: 'status', hidden: true });
  /** What is known of the new tile without asking: where it goes and what it is made of come from the picture it was cut from, and so does its size.
   *  A next version of a tile keeps the signature the tile has: the server takes only the size and the seam from here. */
  function metaOf() {
    const from = S.from && app.find(S.from), { tile_size_m: old, ...m } = from?.meta || {}, wide = R.metresOf({ s: S.s, picture: S.picture, ref: S.source.ref, from, into: S.into && app.find(S.into) });
    if (from) { m.surfaces = from.surfaces; if (from.material) m.material = from.material; }
    if (wide) m.tile_size_m = wide;
    m.seamless = S.seen ? null : true;
    return m;
  }
  /** The version the next one is put upon: if it is no longer the newest, somebody has saved in between, and the server says so. */
  const newest = key => app.find(key)?.ref.split('@')[1] || '';
  const desk = orders(project, {
    box: run, mode: () => 'editor', mark: () => ({ title: S.title.trim(), into: S.into, over: S.into && newest(S.into), source: S.source, meta: S.s && metaOf() }),
    of: () => ({ words: S.into ? 'Сохранить новую версию' : 'Сохранить в библиотеку', sign: 'save', problem: app.ops[R.TILE]?.problem || '', refusal: !S.s ? 'Выберите картинку' : tooBig(S.s) || (S.into || S.title.trim() ? '' : 'Назовите плитку'),
      order: async () => { const params = R.paramsOf(S.s); return { operation: R.TILE, inputs: { image: await project.ref(S.source) }, params }; } }),
    done: async (mode, job, m) => {
      const answer = await app.act('tile_keep', { job: job.id, output: 'tile', title: m.title, name: app.fileStem(m.title), meta: m.meta, ...(m.into ? { into: m.into, expected: m.over } : {}) });
      await app.load();
      const e = app.find(answer.key);
      if (e) for (const was of [S, ...undo]) if (was.source === m.source && was.into === m.into) { was.into = e.key; was.title = e.name; }  // a step back returns the settings, not the time before the tile was there
      told.hidden = false; setChildren(told, icon('tick', 15), `В библиотеке: ${e?.name || m.title}, версия ${e?.versions[0].v || 1}`, link('Показать', () => app.show(answer.key)));
      paintSave(); keep();
    },
  });
  function paintSave() {
    title.value = S.title; title.disabled = Boolean(S.into);
    setChildren(save.body, title, S.into ? el.note({}, 'Прежние версии останутся. ', link('Сохранить отдельной плиткой', () => { S.into = null; S.title = R.another(S.title); paintSave(); keep(); title.focus(); })) : null, run, told, el('div', { class: 'tx-line' }, button('Скачать PNG', { class: 'is-small', disabled: !S.s, on: download }, 'down')));
    desk.paint();
  }
  function download() {
    const bad = tooBig(S.s);
    if (bad) { toast(bad, true); return; }
    let out = renderTile(S.picture, S.s);
    if (S.s.columns * S.s.rows > 1) out = compose(out, S.s.columns, S.s.rows);
    out.toBlob(blob => { const url = URL.createObjectURL(blob); el('a', { href: url, download: `${app.fileStem(S.title || 'tile')}.png` }).click(); setTimeout(() => URL.revokeObjectURL(url), 60000); });
  }

  // ---- the picture ------------------------------------------------------------------------------------------------------------------------------------------------------

  function stagePicture() { setChildren(top.body, cut); caption.textContent = `${S.source.title}: ${S.picture.width} × ${S.picture.height}`; zoom.set(1); crop.show(S.picture, S.s); crop.zoom(1); }
  function paint() { if (!S.picture) setChildren(top.body, empty); below.hidden = !S.picture; paintSets(); paintTune(); paintSave(); if (S.picture) later(); }
  /** Opens a picture: with the settings it was made with, or with the whole of it in the frame. */
  async function open(source, { params = null, settings = null, from = null, into = null, whole = false, title: name = '' } = {}) {
    const mine = S.run += 1, picture = new Image();
    picture.src = source.url;
    try { await picture.decode(); } catch (e) { if (mine === S.run) toast(`Картинка «${source.title}» не открылась`, true); return; }
    if (mine !== S.run) return;
    if (S.picture) push();
    const flat = canvas(picture.naturalWidth, picture.naturalHeight); flat.getContext('2d').drawImage(picture, 0, 0);  // the pixels as they are seen, once
    Object.assign(S, { source, picture: flat, s: settings || (params ? R.reopened(params, flat) : R.opening(flat, whole)), from, into, title: (name || R.bare(source.title)).slice(0, 80) });
    S.many = S.s.columns * S.s.rows > 1; told.hidden = true;
    stagePicture(); paint(); keep();
    return true;
  }
  function pickPicture() {
    const row = e => fileRow(R.calledOf(e), [R.titleOf(app.kinds.materials, e.material), R.pixelsOf(e)].filter(Boolean).join(', '), () => { shut.close(); app.openEditor(e); }, el('img', { class: 'tx-row-pic', src: app.url(e, e.path, 128), alt: '', loading: 'lazy' }));
    const shut = filePicker({ label: 'Выбрать картинку', accept: '.png,.jpg,.jpeg,.webp', empty: 'В библиотеке пока пусто: возьмите файл с компьютера.', own: ownFile,
      parts: q => [['Библиотека', [...R.listed(app.entries), ...app.packs].filter(e => !q || `${e.name} ${R.pathOf(e.path)}`.toLowerCase().includes(q)).slice(0, 80).map(row)]] });
  }
  const ownFile = file => open({ title: file.name, file, url: URL.createObjectURL(file) });

  /** What was on the table when the page was left. */
  async function restore() {
    const last = app.kept.editor?.last;
    if (last?.source?.path) await open({ ...last.source, url: project.url(last.source.root, last.source.path) }, { settings: last.s, from: last.from, into: last.into, title: app.kept.editor.title });
  }
  paint();
  function transfer() {
    const reason = tooBig(S.s);
    if (reason) throw Error(reason);
    const tile = renderTile(S.picture, S.s, 1);
    return { basecolor: compose(tile, S.s.columns, S.s.rows) };
  }
  const revision = () => JSON.stringify([S.source.url, S.s]);
  return { node, open, transfer, revision, ownFile, restore, desk, paint: () => { paintSets(); desk.paint(); }, shown() { paintWall(); desk.paint(); }, get has() { return Boolean(S.picture); } };
}
