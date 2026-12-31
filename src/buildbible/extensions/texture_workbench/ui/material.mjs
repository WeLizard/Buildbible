// A whole material out of one picture: seven maps in a row, the thing under a light that goes after the mouse, and the sliders. The page
// counts the maps small and at once (maps.mjs); the files are made by the operation of the same formulas. A map of one's own stays as it is.
import { button, el, fileName, icon, link, number, segmented, setChildren, slider, toast } from '/static/kit/kit.mjs';
import { filePicker, fileRow, orders } from '/static/kit/work.mjs';
import { DEFAULTS, darkIsHigh, flipped, make } from './maps.mjs';
import * as R from './rules.mjs';
import { SHAPES } from './scene.mjs';
import { canvas } from './tilekit.mjs';

const VIEW = 512, QUICK = 256;  // pixels of the longer side: at rest and while a slider moves
const PACKED = ['ao', 'roughness', 'metallic'];  // the three channels of an ORM, in their order

export function materialMode(app) {
  const { project, scene } = app;
  /** own — maps that are given: {role: {title, root, path | ref | file, url}}; basecolor is always one of them. */
  const S = { own: {}, values: { ...DEFAULTS }, glow: false, down: false, size: 0, shape: 'slab', place: 'wall', title: '', from: null, into: null, version: 0, guess: false, light: true, spin: false, grid: false, run: 0, ...app.kept.material };
  const pictures = new Map();  // address of a map -> the picture itself
  let look = null, timer = 0, frame = 0, counted = {};

  const slots = el('section', { class: 'k-panel tx-slots', 'aria-label': 'Карты материала' }), view = el('section', { class: 'k-panel tx-view', 'aria-label': 'Материал под светом' }), tune = el('section', { class: 'k-panel tx-tune', 'aria-label': 'Настройка карт' }), save = el('section', { class: 'k-panel tx-keep', 'aria-label': 'Сохранение' });
  const place = el('div', { class: 'tx-stage' }), angle = el('span', { class: 'k-tag tx-angle' });
  /** A button that stays pressed: S[name] says so, ``tell`` passes it to the window. */
  const held = (words, name, tell, sign, title) => { const b = button(words, { class: 'is-small', 'aria-pressed': String(S[name]), title, on: () => { S[name] = !S[name]; b.setAttribute('aria-pressed', String(S[name])); tell(S[name]); } }, sign); return b; };
  const light = held('Свет за мышью', 'light', scene.light, 'spark', 'Лампа идёт за указателем: так виден рельеф. Отожмите, чтобы она осталась на месте');
  const where = segmented('Куда положить', R.PLACES.filter(p => p[0] !== 'decor'), S.place, id => { S.place = id; showView(); });
  const hands = el('div', { class: 'tx-stage-tools tx-over' }, el('div', { class: 'tx-over-said' }, angle), button('Камера', { class: 'is-small', title: 'Камера встаёт, как при открытии', on: scene.home }, 'capture'), held('Вращение', 'spin', scene.spin, 'refresh', 'Материал поворачивается сам'), light, held('Сетка', 'grid', scene.grid, 'tiles', 'Показать границы повтора'), where);
  scene.listen((side, up) => { angle.textContent = `Свет: ${side ? `${Math.abs(side)}° ${side < 0 ? 'слева' : 'справа'}` : 'прямо'}, ${Math.abs(up)}° ${up < 0 ? 'снизу' : 'сверху'}`; });
  view.append(el.panelHead(el('h2', {}, 'Материал под светом'), segmented('На чём показать', SHAPES, S.shape, id => { S.shape = id; keep(); showView(); })), place);
  const empty = el.panel({ class: 'tx-empty' }, icon('material', 34), el('p', {}, 'Из одной картинки получается весь материал: рельеф, шероховатость, затенение, металл и высота. Карты, которые уже есть, можно поставить свои.'),
    el('div', { class: 'tx-line' }, button('Выбрать картинку', { class: 'is-go', on: () => pickMap('basecolor') }, 'folder')), el('small', {}, 'Можно перетащить сюда или вставить из буфера'));
  const node = el('div', { class: 'tx-material' });

  const keep = () => { const plain = Object.values(S.own).every(o => o.path); app.keep('material', { shape: S.shape, ...(S.own.basecolor && plain ? { last: { own: Object.fromEntries(Object.entries(S.own).map(([r, o]) => [r, { ...o, url: undefined }])), values: S.values, glow: S.glow, down: S.down, size: S.size, title: S.title, from: S.from, into: S.into } } : {}) }); };

  // ---- counting ---------------------------------------------------------------------------------------------------------------------------------

  const open_ = url => { if (!pictures.has(url)) pictures.set(url, (async () => { const i = new Image(); i.src = url; await i.decode(); return i; })()); return pictures.get(url); };
  async function read(role, w, h) { const c = canvas(w, h), x = c.getContext('2d', { willReadFrequently: true }); x.imageSmoothingQuality = 'high'; x.drawImage(await open_(S.own[role].url), 0, 0, w, h); return x.getImageData(0, 0, w, h).data; }
  const channel = (rgba, at) => { const out = new Uint8ClampedArray(rgba.length); for (let p = 0; p < rgba.length; p += 4) { out[p] = out[p + 1] = out[p + 2] = rgba[p + at]; out[p + 3] = 255; } return out; };
  const taken = new Map();  // pixels of the given maps at the size of the last counting
  async function count(side) {
    const mine = S.run += 1, base = await open_(S.own.basecolor.url), k = Math.min(1, side / Math.max(base.naturalWidth, base.naturalHeight)), w = Math.max(1, Math.round(base.naturalWidth * k)), h = Math.max(1, Math.round(base.naturalHeight * k)), given = {};
    for (const role of Object.keys(S.own)) {
      const id = `${role}|${S.own[role].url}|${w}`;
      if (!taken.has(id)) taken.set(id, await read(role, w, h));
      given[role] = taken.get(id);
    }
    if (mine !== S.run) return;
    if (taken.size > 40) taken.clear();
    const { basecolor, orm, ...maps } = given;
    if (orm) PACKED.forEach((role, at) => { maps[role] ||= channel(orm, at); });
    if (maps.normal && S.down) maps.normal = flipped(maps.normal);
    if (S.guess) { S.guess = false; S.values.dark_is_high = darkIsHigh(basecolor, w, h); }  // what the picture itself says; he may say otherwise
    counted = { basecolor, ...make(basecolor, w, h, S.values, maps, S.glow) };
    const size = R.repeatOf({ meta: { tile_size_m: S.size }, width: base.naturalWidth, height: base.naturalHeight }).size, sheets = Object.fromEntries(Object.entries(counted).map(([role, data]) => { const c = canvas(w, h); c.getContext('2d').putImageData(new ImageData(data, w, h), 0, 0); return [role, c]; }));
    look = { size, relief: S.values.relief, maps: sheets };
    const pixels = [base.naturalWidth, base.naturalHeight], known = String(S.pixels) === String(pixels);
    S.pixels = pixels;
    if (known) paintPictures(sheets); else { paintSlots(); desk.paint(); }
    showView();
  }
  /** Counted small while the hand is on a slider, and once more in full when it has stopped. */
  function recount(quick = false) {
    clearTimeout(timer);
    const failed = e => { toast(`Карта не открылась: ${e.message || 'файл не читается'}`, true); };
    if (!quick) { count(VIEW).catch(failed); return; }
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; count(QUICK).catch(failed); });
    timer = setTimeout(() => count(VIEW).catch(failed), 220);
  }

  // ---- the row of maps ------------------------------------------------------------------------------------------------------------------------------

  const pics = {};
  function paintPictures(sheets) {
    for (const [role, pic] of Object.entries(pics)) {
      const sheet = sheets[role]; pic.hidden = !sheet;
      if (!sheet) continue;
      const k = Math.min(1, 320 / sheet.width); pic.width = Math.round(sheet.width * k); pic.height = Math.round(sheet.height * k); pic.getContext('2d').drawImage(sheet, 0, 0, pic.width, pic.height);
    }
  }
  function paintSlots() {
    setChildren(slots, R.SLOTS.map(([role, title, about]) => {
      const own = S.own[role], fromOrm = !own && S.own.orm && PACKED.includes(role), none = role === 'emissive' && !own && !S.glow;
      const state = own ? ['Своя', 'is-ok', own.title] : fromOrm ? ['Из ORM', 'is-ok', S.own.orm.title] : none ? ['Нет', '', 'Поверхность не светится'] : ['Из цвета', 'is-link', 'Посчитана из картинки'];
      const again = () => { paintSlots(); paintTune(); recount(); keep(); }, act = (words, on) => button(words, { class: 'is-small', on });
      const does = role === 'basecolor' ? act('Заменить', () => pickMap(role)) : own ? act(role === 'emissive' ? 'Убрать' : 'Вернуть расчёт', () => { delete S.own[role]; again(); }) : role === 'emissive' ? act(S.glow ? 'Убрать' : 'Сделать из цвета', () => { S.glow = !S.glow; again(); }) : act('Поставить свою', () => pickMap(role));
      pics[role] = el('canvas', { 'aria-hidden': 'true', hidden: true });
      return el('div', { class: 'tx-slot', 'data-role': role }, el('h3', { title: about }, title), el.action({ class: 'tx-slot-pic', title: `${about}. Нажмите, чтобы поставить свою карту`, 'aria-label': `${title}: поставить свою карту`, on: () => pickMap(role) }, pics[role], none ? icon('plus', 22) : null),
        el('span', { class: `tx-badge ${state[1]}`, title: state[2] }, state[0]), el('small', { title: state[2] }, [none || !S.pixels ? '' : S.pixels.join(' × '), own || none ? state[2] : ''].filter(Boolean).join(', ')), does);
    }));
    if (look) paintPictures(look.maps);
  }
  function pickMap(role) {
    const put = source => { if (role === 'basecolor') { app.openSource(source); return; } S.own[role] = source; if (role === 'emissive') S.glow = false; if (role === 'normal') S.down = Boolean(source.down); paintSlots(); paintTune(); recount(); keep(); };
    const row = e => fileRow(R.calledOf(e), R.pixelsOf(e), () => { shut.close(); if (role === 'basecolor') app.openMaterial(e); else put({ ...app.source(e), down: e.down }); }, el('img', { class: 'tx-row-pic', src: app.url(e, e.path, 128), alt: '', loading: 'lazy' }));
    const shut = filePicker({ label: role === 'basecolor' ? 'Выбрать картинку' : `Своя карта: ${R.slotWords(role).toLowerCase()}`, accept: '.png,.jpg,.jpeg,.webp', empty: 'В библиотеке пока пусто: возьмите файл с компьютера.', own: file => put({ title: file.name, file, url: URL.createObjectURL(file) }),
      parts: q => { const fits = e => !q || `${e.name} ${R.pathOf(e.path)}`.toLowerCase().includes(q), same = app.entries.filter(e => role !== 'basecolor' && e.role === role && fits(e)); return [['Такие карты', same.slice(0, 60).map(row)], ['Библиотека', (role === 'basecolor' ? R.listed(app.entries) : app.entries.filter(e => e.role !== role)).filter(fits).slice(0, 60).map(row)]]; } });
  }

  // ---- the window and the sliders ------------------------------------------------------------------------------------------------------------------------

  function showView() {
    if (app.mode !== 'material' || !look) return;
    if (scene.node.parentNode !== place) setChildren(place, scene.node);
    const inRoom = S.shape === 'room';
    if (hands.parentNode !== place) place.append(hands);
    where.hidden = !inRoom; light.hidden = angle.hidden = inRoom;
    scene.light(S.light); scene.spin(S.spin); scene.grid(S.grid);
    scene.show({ shape: S.shape, place: S.place, words: S.size ? `Повтор ${R.metres(look.size)}` : 'Повтор не измерен: показан метр', dress: inRoom ? { [S.place]: look } : { item: look } });
  }
  function paintTune() {
    const v = S.values, percent = (label, key, max, title, say = x => `${x} %`) => slider(label, { min: 0, max, step: key === 'relief' ? 5 : 1, value: v[key], say, title, change: x => { v[key] = x; recount(true); keep(); } });
    const deep = x => { const cm = .02 * Math.min(...(look?.size || [1, 1])) * x; return `${x} %, до ${number(cm, 1)} см`; };
    const width = el.textBox({ type: 'text', inputmode: 'decimal', value: S.size ? number(S.size, 3) : '', placeholder: 'не измерена', 'aria-label': 'Ширина одного повтора в метрах', on: { change: () => { const n = Number(width.value.trim().replace(',', '.')); S.size = n >= .01 && n <= 100 ? n : 0; width.value = S.size ? number(S.size, 3) : ''; recount(); paintTune(); keep(); } } });
    const check = (words, on, change, title) => { const input = el.check({ checked: on, on: { change: () => { change(input.checked); recount(); keep(); } } }); return el.toggle({ title }, input, words); };
    const own = role => S.own[role] || (S.own.orm && PACKED.includes(role)), all = own('normal') && own('height');
    setChildren(tune, el.panelHead(el('h2', {}, 'Настройка карт'), link('Сбросить', async () => { S.values = { ...DEFAULTS }; S.guess = !S.own.height; try { await count(VIEW); } catch (e) { /* said when the picture was opened */ } paintTune(); keep(); })), el('div', { class: 'tx-panel-body' },
      all ? null : percent('Сила рельефа', 'relief', 400, 'На сколько поднимаются выступы: доля от короткой стороны повтора', deep), own('height') ? null : percent('Мелкие детали', 'detail', 100, 'Сколько мелкой фактуры картинки попадает в рельеф'), own('height') ? null : check('Тёмное выше светлого', v.dark_is_high, on => { v.dark_is_high = on; }, 'Для тёмного камня в светлом растворе'),
      own('ao') ? null : percent('Затенение впадин', 'shading', 100), own('roughness') ? null : [percent('Шероховатость', 'roughness', 100, '0 — зеркало, 100 — мел'), percent('Разброс шероховатости', 'spread', 100, 'Насколько впадины шершавее выступов')], own('metallic') ? null : percent('Металл', 'metal', 100, 'Металл бывает либо весь, либо никакой: промежуточное — для грязи и ржавчины'),
      S.glow ? percent('Светится всё ярче', 'glow', 100) : null, S.own.normal ? check('Зелёный канал рельефа смотрит вниз', S.down, on => { S.down = on; }, 'Так сохраняют карты для DirectX. Если выступы кажутся ямами, переключите') : null,
      el.field(['Ширина повтора, м', el('span', { class: 'k-said' }, S.size && look ? R.metres(look.size) : '')], width)));
  }

  // ---- saving ----------------------------------------------------------------------------------------------------------------------------------------------------

  const title = el.textBox({ maxlength: 80, placeholder: 'Название материала', 'aria-label': 'Название материала', on: { input: () => { S.title = title.value; keep(); desk.paint(); } } }), run = el('div', { class: 'tx-run' }), told = el('span', { class: 'tx-told', role: 'status' });
  const desk = orders(project, {
    box: run, mode: () => 'material', mark: () => ({ title: S.title.trim(), into: S.into, size: S.size, meta: metaOf() }),
    of: () => ({ words: S.into ? 'Собрать новую версию' : 'Собрать комплект материала', sign: 'material', problem: app.ops[R.MATERIAL]?.problem || '', refusal: !S.own.basecolor ? 'Выберите картинку' : S.pixels && S.pixels[0] * S.pixels[1] > R.COUNTED ? 'Картинка больше 16 Мп: уменьшите её в редакторе' : S.into || S.title.trim() ? '' : 'Назовите материал',
      order: async () => {
        const { dark_is_high: dark, ...values } = S.values, params = { ...values, high: dark ? 'dark' : 'light', make_glow: S.glow, normal_down: Boolean(S.own.normal && S.down), size_m: S.size }, inputs = {};
        for (const [role, source] of Object.entries(S.own)) inputs[role] = await project.ref(source);
        return { operation: R.MATERIAL, inputs, params };
      } }),
    done: async (mode, job, m) => {
      const answer = await app.act('material_keep', { job: job.id, title: m.title, name: app.fileStem(m.title), meta: m.meta, ...(m.into ? { into: m.into } : {}) });
      await app.load();
      const e = app.find(answer.key);
      if (e && (S.title.trim() === m.title || m.into === S.into)) { S.into = e.key; S.title = e.name; S.version = 0; }
      setChildren(told, el('span', { class: 'k-held' }, icon('tick', 15), `В библиотеке: ${e?.name || m.title}, версия ${answer.version}`), link('Показать', () => app.show(answer.key)), e ? link('Скачать архивом', () => pack(e)) : null);
      paintSave(); keep();
    },
  });
  function metaOf() {
    const from = S.from && app.find(S.from), m = { ...(from?.meta || {}) };
    if (from) { m.surfaces = from.surfaces; if (from.material) m.material = from.material; }
    m.tile_size_m = S.size || null;
    return m;
  }
  function paintSave() {
    title.value = S.title; title.disabled = Boolean(S.into);
    const versions = (S.into && app.find(S.into)?.versions) || [], pick = versions.length > 1 ? el.dropdown({ class: 'tx-version', 'aria-label': 'Версия', on: { change: () => app.openMaterial(app.find(S.into), versions.find(v => String(v.v) === pick.value)) } }, versions.map(v => el.option({ value: v.v, selected: v.v === (S.version || versions.find(x => x.now)?.v) }, `Версия ${v.v}${v.now ? ', нынешняя' : ''}`))) : null;
    setChildren(save, title, pick, S.into ? link('Сохранить отдельным', () => { S.into = null; S.title = R.another(S.title); paintSave(); keep(); title.focus(); }, { title: 'Собрать как новый материал, а не как версию этого' }) : null, told, el('span', { class: 'tx-gap' }), run);
    desk.paint();
  }
  async function pack(e) {
    try {
      const v = e.versions[0], files = R.filesOfSet(e).map(([role, path]) => [`${e.id}_${role}.${path.split('.').pop()}`, path]), about = `${v.path.split('/').slice(0, -1).join('/')}/material.json`;
      const got = await Promise.all([...files, ['material.json', about]].map(async ([name, path]) => { const res = await fetch(project.url('companion', path)); if (!res.ok) throw new Error(fileName(path)); return [name, new Uint8Array(await res.arrayBuffer())]; }));
      const told = got.at(-1);  // it names the files as they lie in the library; in the archive they are called after the material
      told[1] = new TextEncoder().encode(R.renamed(new TextDecoder().decode(told[1]), files));
      const url = URL.createObjectURL(new Blob(R.zipped(got), { type: 'application/zip' }));
      el('a', { href: url, download: `${e.id}-v${v.v}.zip` }).click(); setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (x) { toast(`Архив не собрался: ${x.message}`, true); }
  }

  // ---- opening ------------------------------------------------------------------------------------------------------------------------------------------------------

  function paint() {
    if (!S.own.basecolor) { setChildren(node, empty); return; }
    if (!slots.isConnected) setChildren(node, slots, view, tune, save);
    paintSlots(); paintTune(); paintSave();
  }
  /** ``own``: the maps there are; ``params`` — the settings a version was made with. */
  async function open(own, { params = null, values = null, glow = false, down = false, size = 0, title: name = '', from = null, into = null, version = 0 } = {}) {
    look = null; told.replaceChildren();
    const p = params ? { ...params, dark_is_high: params.high === 'dark' } : {};
    Object.assign(S, { own, values: values || Object.fromEntries(Object.entries(DEFAULTS).map(([k, v]) => [k, p[k] ?? v])), glow: glow || Boolean(p.make_glow), down: down || Boolean(p.normal_down), size: size || p.size_m || 0, title: name.slice(0, 80), from, into, version, guess: !params && !values && !own.height, pixels: null });
    paint(); keep();
    try { await count(VIEW); paintTune(); keep(); return true; } catch (e) { toast(`Картинка «${own.basecolor.title}» не открылась`, true); }
  }
  async function restore() {
    const last = app.kept.material?.last;
    if (last?.own?.basecolor?.path) await open(Object.fromEntries(Object.entries(last.own).map(([r, o]) => [r, { ...o, url: project.url(o.root, o.path) }])), last);
  }
  paint();
  const revision = () => JSON.stringify([Object.entries(S.own).map(([role, source]) => [role, source.url]), S.values, S.down, S.glow]);
  const complete = () => ['basecolor', 'normal', 'roughness', 'height', 'ao'].every(role => S.own[role]);
  async function patch(inputs, replace, removed) {
    // Replace only the channels that changed outside this mode. Keep the
    // controls of the current recipe and the origin of project files.
    const before = S.own;
    try {
      await Promise.all(Object.values(inputs).map(o => open_(o.url)));
      if (replace) {
        if (!await open(inputs, { title: R.bare(inputs.basecolor.title) })) throw Error('Не удалось открыть комплект карт.');
      } else {
        S.own = { ...before, ...inputs };
        for (const role of removed) if (S.own[role]?.exchanged) delete S.own[role];
        await count(VIEW);
        paint(); paintTune(); keep();
      }
    } finally {
      for (const source of [...Object.values(before), ...Object.values(inputs)]) {
        if (!source.exchanged || Object.values(S.own).includes(source)) continue;
        pictures.delete(source.url);
        URL.revokeObjectURL(source.url);
      }
      taken.clear();
    }
  }
  async function transfer() {
    clearTimeout(timer);
    cancelAnimationFrame(frame); frame = 0;
    await count(VIEW);
    return { ...look.maps, ...S.own, ...(S.down ? { normal: look.maps.normal } : {}) };
  }
  return { node, open, patch, revision, complete, transfer, restore, desk, paint: () => desk.paint(), shown() { showView(); desk.paint(); }, get has() { return Boolean(S.own.basecolor); } };
}
