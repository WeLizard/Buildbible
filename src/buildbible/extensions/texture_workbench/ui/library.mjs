// The library of «Текстуры»: filters and import on the left, the pictures, and on the right the chosen one tried on in a room, with
// its signature and versions. What is known of a texture comes from the server (library.py, own.py); here it is shown and changed.
import { button, chips, count, el, fileName, link, number, openThing, redraw, segmented, setChildren, toast, when, windowOf } from '/static/kit/kit.mjs';
import { miniCard, orders, takesDrop, thingLink } from '/static/kit/work.mjs';
import * as R from './rules.mjs';

const FEW = 120, SHOWS = [['room', 'В комнате', 'cube'], ['spread', 'Раскладка', 'tiles'], ['one', 'Один тайл', 'eye']];

export function libraryMode(app) {
  const { project, scene } = app;
  const S = { chosen: '', filter: { ...R.NO_FILTER }, limit: FEW, how: 'room', place: 'wall', dress: {}, ...app.kept.library };
  S.filter = { ...R.NO_FILTER, ...S.filter };
  const looks = new Map();
  const keep = () => app.keep('library', { chosen: S.chosen, filter: S.filter, how: S.how });

  // ---- the frame of the page ----------------------------------------------------------------------------------------------------------------

  const filters = el('aside', { class: 'k-panel tx-filters', 'aria-label': 'Фильтры и импорт' }), search = el.search({ class: 'k-input', placeholder: 'Название, поверхность, заметка', 'aria-label': 'Найти текстуру', value: S.filter.query });
  const total = el('small', { role: 'status' }), more = button('Фильтры', { class: 'is-small tx-narrow', 'aria-expanded': 'false', on: () => { const on = filters.classList.toggle('is-open'); more.setAttribute('aria-expanded', String(on)); } });
  const grid = el('div', { class: 'tx-cards' }), catalog = el('section', { class: 'k-panel tx-catalog', 'aria-label': 'Каталог' }, el.panelHead(search, more, total), grid);
  const side = el('aside', { class: 'k-panel tx-side', 'aria-label': 'Выбранная текстура' });
  const node = el('div', { class: 'tx-library' }, filters, catalog, side);
  search.addEventListener('input', () => { S.filter.query = search.value; S.limit = FEW; keep(); paintFilters(); paintCards(); });

  const list = () => R.ordered([...R.listed(app.entries), ...app.packs]);
  const chosen = () => app.find(S.chosen);

  // ---- filters and import ------------------------------------------------------------------------------------------------------------------------

  const refine = change => { S.filter = { ...S.filter, ...change }; S.limit = FEW; keep(); redraw(filters, paintFilters); paintCards(); };
  function paintFilters() {
    const f = S.filter, all = list(), n = R.counted(all, f, app.kinds), whole = R.counted(all, R.NO_FILTER, app.kinds);
    const check = (words, on, much, pick) => el('label', { class: `k-check tx-check${much ? '' : ' is-none'}` }, el.check({ checked: on, 'aria-label': words, on: { change: ev => pick(ev.target.checked) } }), el('span', {}, words), el('small', {}, number(much, 0)));
    const surface = k => check(k.title, f.surfaces.includes(k.id), n.surfaces[k.id], on => refine({ surfaces: on ? [...f.surfaces, k.id] : f.surfaces.filter(x => x !== k.id) }));
    const folders = el.dropdown({ 'aria-label': 'Папка', on: { change: () => refine({ folder: folders.value }) } }, el.option({ value: '' }, 'Все папки'), app.folders.map(x => el.option({ value: x, selected: x === f.folder }, x)));
    const shown = R.filtered(f);
    more.querySelector('span').textContent = shown ? 'Фильтры: есть' : 'Фильтры';
    setChildren(filters, el.panelHead(el('h2', {}, 'Фильтры'), shown ? link('Сбросить', () => refine({ ...R.NO_FILTER, query: f.query })) : null),
      el('div', { class: 'tx-filter-body' },
        el('div', { role: 'group', 'aria-label': 'Назначение' }, el('h3', {}, 'Назначение'), app.kinds.surfaces.filter(k => whole.surfaces[k.id] || f.surfaces.includes(k.id)).map(surface)),
        el('div', {}, el('h3', {}, 'Материал'), chips('Материал', app.kinds.materials.filter(k => whole.materials[k.id] || f.materials.includes(k.id)).map(k => [k.id, [k.title, el('small', {}, number(n.materials[k.id], 0))]]), f.materials, materials => refine({ materials }), { class: 'tx-chips' })),
        el('div', { role: 'group', 'aria-label': 'Свойства' }, el('h3', {}, 'Свойства'), check('Только бесшовные', f.seamless, n.seamless, seamless => refine({ seamless })), check('Не разобраны', f.raw, n.raw, raw => refine({ raw })), check('Есть карта рельефа', f.relief, n.relief, relief => refine({ relief })), check('Сделаны здесь', f.own, n.own, own => refine({ own }))),
        app.folders.length ? el('div', {}, el('h3', {}, 'Папка'), folders) : null,
        app.data ? link(app.data.roots.length ? 'Какие папки читать…' : 'Указать папки с текстурами…', roots) : null,
        drop, unkept()));
  }

  const file = el.file({ accept: '.png,.jpg,.jpeg,.webp', multiple: true, hidden: true, 'aria-label': 'Картинки с компьютера' });
  file.addEventListener('change', () => { if (file.files.length) bring([...file.files]); file.value = ''; });
  const dropWords = el('span', {}, 'Перетащите картинки сюда или нажмите'), drop = el('div', { class: 'tx-import' }, file, el.action({ class: 'tx-drop', on: () => file.click() }, globalThis.BBIcons?.icon('down', 24), dropWords, el('small', {}, 'PNG, JPG, WebP')));
  takesDrop(drop, app.fits, (_, all) => bring(all));
  const coming = [];  // what is dropped while the first files are still on their way waits here
  let bringing = false;
  async function bring(files) {
    coming.push(...files);
    if (bringing) return;
    bringing = true;
    const said = [];
    let first = '';
    for (let n = 1; coming.length; n += 1) {
      const one = coming.shift(), whole = n + coming.length;
      dropWords.textContent = whole > 1 ? `Загружаю ${n} из ${whole}: ${one.name}` : `Загружаю ${one.name}`;
      try { const ref = await project.upload(one), { key } = await app.act('add', { asset: ref.split('@')[0], title: R.bare(one.name).slice(0, 80) }); first ||= key; } catch (e) { said.push(`${one.name}: ${e.message}`); }
    }
    bringing = false; dropWords.textContent = 'Перетащите картинки сюда или нажмите';
    if (said.length) toast(said[0], true);
    if (!first) return;
    await app.load();
    reveal(first);
  }

  function roots() {
    const box = el.textArea({ class: 'tx-roots', 'aria-label': 'Папки с текстурами, по одной в строке' }, app.data.roots.join('\n')), said = el('p', { class: 'k-bad', role: 'alert' });
    const save = async value => { try { await app.act('roots', { roots: value }); shut.close(); await app.load(); } catch (e) { said.textContent = e.message; } };
    const shut = windowOf('Папки с текстурами', [el.note({}, `Папки проекта, по одной в строке. ${app.data.roots_chosen ? '' : 'Сейчас они найдены по названиям. '}Сами файлы не меняются: подписи хранит BuildBible.`), box, said,
      el.actions(button('Искать по названиям', { on: () => save(null) }), button('Сохранить', { class: 'is-yes', on: () => save(box.value.split('\n').map(s => s.trim()).filter(Boolean)) }, 'tick'))]);
  }

  /** Finished work nobody has kept: the page was closed, or an agent has made it. */
  function unkept() {
    const thrown = app.thrown(), jobs = R.unkept(app.jobs, app.entries).filter(j => !thrown.includes(j.id)).slice(0, 6);
    const words = { [R.TILE]: 'Плитка', [R.MATERIAL]: 'Комплект материала', [R.UPSCALE]: 'Увеличенная картинка' }, main = { [R.TILE]: 'tile', [R.MATERIAL]: 'basecolor', [R.UPSCALE]: 'picture' };
    return jobs.length ? el('div', { class: 'tx-unkept' }, el('h3', {}, 'Готово, но не сохранено'), jobs.map(j => miniCard({ picture: project.url('companion', `jobs/${j.id}/${j.outputs[main[j.operation]].file}`, '&small=320'), title: words[j.operation], at: j.at, on: () => finished(j) }))) : null;
  }

  // ---- the cards ------------------------------------------------------------------------------------------------------------------------------------

  const badge = (words, look = '', sign = '') => el('span', { class: `tx-badge ${look}`.trim() }, sign ? globalThis.BBIcons?.icon(sign, 13) : null, words);
  function card(e) {
    const about = [R.titleOf(app.kinds.materials, e.material), R.repeatOf(e).known ? `повтор ${R.metres(R.repeatOf(e).size)}` : R.pixelsOf(e)].filter(Boolean).join(' · '), maps = Object.keys(e.maps || {}).filter(r => R.WORN.has(r)).length;
    return el.action({ class: 'tx-card', 'data-id': e.key, 'aria-pressed': String(e.key === S.chosen), title: R.pathOf(e.path), on: () => { picked = e.key; choose(e.key, true); } },
      el('span', { class: 'tx-card-pic' }, el('img', { src: app.url(e, e.path, 320), alt: '', loading: 'lazy', decoding: 'async' }), R.isNew(e) ? badge('новая', 'is-new') : null),
      el('span', { class: 'tx-card-words' }, el('b', {}, R.calledOf(e)),
        el('span', { class: 'tx-badges' }, e.meta.seamless === true ? badge('бесшовная', 'is-ok', 'refresh') : e.meta.seamless === false ? badge('со швом') : null, e.pack ? badge(e.pack.state === 'waiting' ? 'ждёт решения' : `версия ${e.pack.version}`, e.pack.state === 'waiting' ? 'is-wait' : '') : null,
          R.isRaw(e) ? badge('не разобрана', 'is-wait') : null, e.own === 'tile' ? badge('сделана здесь') : null, maps ? badge(count(maps + 1, 'карта', 'карты', 'карт')) : null, e.surfaces.slice(0, 2).map(id => badge(R.titleOf(app.kinds.surfaces, id)))),
        el('small', {}, e.pack ? `Карточка вещи: ${e.pack.name}` : about)));
  }
  function paintCards() {
    const found = R.passing(list(), S.filter), shown = found.slice(0, S.limit), empty = app.data && !list().length;
    total.textContent = app.data ? (found.length === list().length ? count(found.length, 'текстура', 'текстуры', 'текстур') : `${number(found.length, 0)} из ${number(list().length, 0)}`) : '';
    setChildren(grid, shown.map(card), found.length > S.limit ? el('div', { class: 'tx-more' }, button(`Показать ещё ${Math.min(FEW, found.length - S.limit)}`, { on: () => { S.limit += FEW; paintCards(); } })) : null,
      shown.length ? null : el.note({ class: 'tx-none' }, app.failed || (!app.data ? 'Читаю текстуры проекта…' : empty ? (app.data.roots.length ? `В папках ${app.data.roots.join(', ')} картинок нет. Перетащите свои сюда.` : 'В проекте не нашлось папок с текстурами. Укажите их слева или перетащите картинки сюда.') : 'Под эти фильтры ничего не подходит.')));
  }

  let picked;
  function choose(key, byHand = false) {
    S.chosen = key; keep();
    for (const c of grid.querySelectorAll('.tx-card')) c.setAttribute('aria-pressed', String(c.dataset.id === key));
    const e = chosen();
    if (e) { S.place = R.placeOf(e); S.dress[S.place] = key; }
    if (byHand) node.classList.add('is-looking');  // on a narrow screen the chosen one stands over the list
    paintSide();
    side.scrollTop = 0;
  }

  /** Chosen from elsewhere: its card is brought into sight, whatever filter would hide it. */
  function reveal(key, byHand = false) {
    const at = () => R.passing(list(), S.filter).findIndex(e => e.key === key);
    if (at() < 0) { search.value = ''; refine({ ...R.NO_FILTER }); }
    if (at() >= S.limit) { S.limit = at() + FEW; paintCards(); }
    choose(key, byHand);
    [...grid.children].find(c => c.dataset.id === key)?.scrollIntoView({ block: 'nearest' });
  }

  // ---- the chosen one --------------------------------------------------------------------------------------------------------------------------------

  /** What the 3D window wears: the same object while nothing has changed. */
  function lookOf(key, alone = false) {
    const e = app.find(key);
    if (!e) return null;
    const size = alone ? R.hungSize(e) : R.repeatOf(e).size, id = JSON.stringify([key, e.path, e.at, size, e.maps, e.material]);
    if (!looks.has(id)) looks.set(id, { size, down: Boolean(e.down), ...R.shineOf(e.material), maps: { basecolor: app.url(e, e.path, 1024), ...Object.fromEntries(Object.entries(e.maps || {}).filter(([role]) => R.WORN.has(role)).map(([role, path]) => [role, app.url(e, path, 1024)])) } });
    return looks.get(id);
  }
  const place = el('div', { class: 'tx-stage' }), turns = el('div', { class: 'tx-turn' }, [['Повернуть комнату', 'refresh', () => scene.turn(Math.PI / 2)], ['Ближе', 'plus', () => scene.zoom(.8)], ['Дальше', 'minus', () => scene.zoom(1.25)], ['Показать, как при открытии', 'cube', scene.home]]
    .map(([words, sign, on]) => button('', { class: 'is-small is-sign', 'aria-label': words, title: words, on }, sign)));
  async function paintStage() {
    if (app.mode !== 'library') return;  // the 3D window is one for the page: it is in another mode now
    const e = chosen();
    if (!e) { setChildren(place); return; }
    const { known, size } = R.repeatOf(e), words = S.place === 'decor' && S.how === 'room' ? (known ? R.metres(size) : 'Размер не измерен') : known ? `Повтор ${R.metres(size)}` : 'Повтор не измерен: показан метр';
    if (S.how === 'room') {
      if (scene.node.parentNode !== place) setChildren(place, scene.node, turns);
      scene.spin(false); scene.grid(false);  // these belong to the material under its lamp
      const whole = await scene.show({ shape: 'room', place: S.place, words, dress: { wall: lookOf(S.dress.wall), floor: lookOf(S.dress.floor), soft: lookOf(S.dress.soft), decor: lookOf(S.dress.decor, true) } });
      if (!whole && chosen() === e) toast(`Картинка «${e.name}» не открылась`, true);
      return;
    }
    const src = app.url(e, e.path, 1024);
    if (S.how === 'one') { setChildren(place, el('img', { class: 'tx-one', src, alt: e.name })); return; }
    const spread = el('div', { class: 'tx-spread', role: 'img', 'aria-label': `«${e.name}», три повтора в ряд` });
    spread.style.backgroundImage = `url("${src}")`;
    setChildren(place, spread);
  }

  const facts = rows => el('dl', { class: 'tx-facts' }, rows.filter(([, v]) => v && (!Array.isArray(v) || v.length)).map(([k, v]) => [el('dt', {}, k), el('dd', {}, v)]));
  function paintSide() {
    const e = chosen();
    if (!e) { setChildren(side, el.note({ class: 'tx-none' }, 'Выберите текстуру: она появится на стене или на полу комнаты в своём размере.')); return; }
    const tools = el('div', { class: 'tx-stage-tools', hidden: S.how !== 'room' }, segmented('Куда положить', R.PLACES, S.place, id => { S.place = id; S.dress[id] = e.key; paintStage(); }));
    const material = R.titleOf(app.kinds.materials, e.material), m = e.meta, maps = Object.entries(e.maps || {});
    redraw(side, () => setChildren(side, el.panelHead(button('К списку', { class: 'is-small tx-narrow', on: () => node.classList.remove('is-looking') }), segmented('Как показать', SHOWS, S.how, id => { S.how = id; tools.hidden = id !== 'room'; keep(); paintStage(); })),
      place, tools, el('div', { class: 'tx-about' },
      el('h2', {}, R.calledOf(e), material ? el('small', {}, material) : null),
      facts([
        ['Куда', e.surfaces.map(id => R.titleOf(app.kinds.surfaces, id)).join(', ')], ['Поверхность', m.applies_to],
        ['Повтор', R.repeatOf(e).known ? R.metres(R.repeatOf(e).size) : 'не измерен'],
        ['Картинка', `${R.pixelsOf(e)}${e.bytes ? `, ${R.bytesOf(e.bytes)}` : ''}${m.seamless === true ? ', бесшовная' : m.seamless === false ? ', со швом' : ''}`],
        ['Карты', maps.length ? el('span', { class: 'tx-maps' }, maps.map(([role, path]) => el('a', { href: app.url(e, path), target: '_blank', rel: 'noopener', title: fileName(path) }, el('img', { src: app.url(e, path, 128), alt: '', loading: 'lazy' }), R.slotWords(role)))) : null],
        ['Откуда', m.source], ['Заметка', m.note], ['Вещь', e.pack ? link(e.pack.name, () => openThing(project.id, e.pack.thing)) : null], ['Файл', e.own ? null : R.pathOf(e.path)],
      ]),
      e.pack || e.alone ? null : drafts.get(e.key) || signature(e), versions(e), acts(e))));
    paintStage(); desk.paint();
  }

  // ---- the signature -----------------------------------------------------------------------------------------------------------------------------------------

  const drafts = new Map(), unfolded = new Map();  // half-written signatures: reading the library anew does not wipe them; which ones he has opened or shut
  const shownOf = e => ({ surfaces: e.meta.surfaces || e.surfaces, material: e.meta.material || e.material || '', seamless: e.meta.seamless ?? null, tile_size_m: e.meta.tile_size_m ?? null,
    applies_to: e.meta.applies_to || '', note: e.meta.note || '', source: e.meta.source || '', ...(e.own ? {} : { title: e.meta.title || '' }) });
  /** What goes into the signature: his changes over the signature as it is now. The form may have stood on an older one, and what an agent
   *  has written since is not put back. */
  function signed(e, his) {
    const was = shownOf(e), now = shownOf(app.find(e.key) || e);
    return Object.fromEntries(Object.keys(was).map(k => [k, JSON.stringify(his[k]) === JSON.stringify(was[k]) ? now[k] : his[k]]));
  }
  function signature(e) {
    const m = e.meta, f = { surfaces: m.surfaces || e.surfaces, material: m.material || e.material || '', seamless: m.seamless ?? null };
    const width = el.textBox({ type: 'text', inputmode: 'decimal', value: m.tile_size_m ? number(m.tile_size_m, 3) : '', placeholder: 'не измерена', 'aria-label': 'Ширина одного повтора в метрах' });
    const text = (label, name, max, hint) => { const input = el.textBox({ type: 'text', maxlength: max, value: m[name] || '', placeholder: hint }); f[name] = () => input.value; return el.field(label, input); };
    const material = el.dropdown({ 'aria-label': 'Материал' }, el.option({ value: '' }, 'не указан'), app.kinds.materials.map(k => el.option({ value: k.id, selected: k.id === f.material }, k.title)));
    const said = el('p', { class: 'k-bad', role: 'alert', hidden: true }), raw = R.isRaw(e), touched = () => drafts.set(e.key, fold);
    const save = async further => {
      const go = further && nextRaw(e);
      const size = width.value.trim().replace(',', '.'), known = width.value === width.defaultValue ? m.tile_size_m ?? null : size === '' ? null : Number(size);
      if (known !== null && !(known >= .01 && known <= 100)) { said.hidden = false; said.textContent = 'Ширина повтора — число метров, от 0,01 до 100'; return; }
      await app.read;
      try { await app.act('sign', { ...(e.own ? { key: e.key } : { path: e.path }), meta: signed(e, { ...(e.own ? {} : { title: f.title() }), surfaces: f.surfaces, material: material.value, tile_size_m: known, seamless: f.seamless, applies_to: f.applies_to(), note: f.note(), source: f.source() }) }); } catch (x) { said.hidden = false; said.textContent = x.message; return; }
      drafts.delete(e.key); unfolded.delete(e.key);
      await app.load();
      if (go) choose(go); else toast('Подпись сохранена');
    };
    const fold = el('details', { class: 'tx-fold', open: unfolded.get(e.key) ?? raw, on: { toggle: () => unfolded.set(e.key, fold.open) } }, el('summary', {}, e.signed ? 'Изменить подпись' : 'Подписать: куда, из чего, какого размера'),
      el('div', { class: 'tx-sign', on: { input: touched, change: touched } },
        e.own ? null : text('Название', 'title', 80, R.calledOf({ ...e, meta: {} })),
        el.group('Куда кладут', chips('Куда кладут', app.kinds.surfaces.map(k => [k.id, k.title]), f.surfaces, v => { f.surfaces = v; touched(); }, { class: 'tx-chips' })),
        el('div', { class: 'tx-pair' }, el.field('Материал', material), el.field('Ширина повтора, м', width)),
        el.group('Кладётся без шва', segmented('Кладётся без шва', [['yes', 'Да'], ['no', 'Нет'], ['', 'Не проверено']], f.seamless === null ? '' : f.seamless ? 'yes' : 'no', v => { f.seamless = v === '' ? null : v === 'yes'; touched(); })),
        text('Поверхность словами', 'applies_to', 300, 'стена кухни, крыльцо'), text('Заметка', 'note', 600, ''), text('Откуда взята', 'source', 200, 'своё фото, сайт, нейросеть'), said,
        el.actions(raw && nextRaw(e) ? button('Сохранить и к следующей', { on: () => save(true) }, 'next') : null, button('Сохранить подпись', { class: 'is-yes', on: () => save(false) }, 'tick'))));
    return fold;
  }
  /** The next one that nobody has sorted, in the order of the list. */
  function nextRaw(e) { const raw = R.passing(list(), { ...S.filter, raw: true }), at = raw.findIndex(x => x.key === e.key); return raw[at + 1]?.key || (at > 0 ? raw[0].key : ''); }

  // ---- versions and what can be done ----------------------------------------------------------------------------------------------------------------------------

  function versions(e) {
    if (!e.versions?.length) return null;
    return el('div', { class: 'tx-versions' }, el('h3', {}, 'Версии'), el('ul', { class: 'k-list' }, e.versions.map(v => el('li', { class: `k-row${v.now ? ' is-now' : ''}` },
      el.action({ class: 'k-row-main', title: v.operation ? 'Открыть с настройками, с которыми она сделана' : 'Открыть в редакторе', on: () => (e.own === 'material' ? app.openMaterial(e, v) : app.openEditor(e, v)) }, el('span', {}, `Версия ${v.v}${v.now ? ', нынешняя' : ''}`), el('small', {}, when(v.at))),
      el('a', { class: 'k-link', href: project.url('companion', v.path), download: `${e.asset || e.id}-v${v.v}.${v.path.split('.').pop()}` }, 'Скачать')))));
  }

  const larger = el('div', { class: 'tx-larger' });
  function acts(e) {
    const told = el.note({ role: 'status' });
    return el('div', { class: 'tx-acts' },
      button('Открыть в редакторе', { class: 'is-go', on: () => app.openEditor(e) }, 'scissors'), button('Собрать комплект материала', { on: () => app.openMaterial(e) }, 'material'), larger,
      el('div', { class: 'tx-links' }, toCard(e, words => setChildren(told, words)), link('Правка по маске', () => app.openMask(e), { title: 'Закрасить, размыть или заменить часть картинки' }), el('a', { class: 'k-link', href: app.url(e, e.path), download: e.own ? `${e.name}.${e.path.split('.').pop()}` : fileName(e.path) }, 'Скачать'),
        e.own ? link('Убрать из библиотеки', () => forget(e)) : null), told);
  }
  function toCard(e, tell) {
    if (e.pack) return null;
    const root = R.rootOf(e), files = R.filesOfSet(e).filter(([role]) => R.WORN.has(role)).map(([role, path]) => ({ root, path: R.pathOf(path), role: `maps.${role}`, label: R.slotWords(role).toLowerCase() }));
    const text = [e.meta.applies_to, R.repeatOf(e).known ? `повтор ${R.metres(R.repeatOf(e).size)}` : '', e.meta.note].filter(Boolean).join('; ');
    return thingLink(project, files, text, tell);
  }
  function forget(e) {
    const shut = windowOf('Убрать из библиотеки?', [el('p', {}, `«${R.calledOf(e)}» исчезнет из списка. Файлы и версии останутся на диске.`), el.actions(button('Оставить', { on: () => shut.close() }), button('Убрать', { on: async () => { shut.close(); try { await app.act('forget', { key: e.key }); S.chosen = ''; await app.load(); } catch (x) { toast(x.message, true); } } }))]);
  }

  // ---- four times as large -----------------------------------------------------------------------------------------------------------------------------------------

  const desk = orders(project, {
    box: larger, mode: () => 'library', mark: () => S.chosen,
    of: () => {
      const e = chosen(), op = app.ops[R.UPSCALE], k = e?.width ? R.timesOf(e) : 4;
      return { words: k === 2 ? 'Увеличить вдвое' : 'Увеличить вчетверо', sign: 'spark', problem: op ? op.problem || '' : '', refusal: !op ? 'Читаю, что умеет компьютер…' : k ? '' : 'Картинка уже большая: вдвое больше 4096 пикселей по стороне не увеличить',
        order: async () => ({ operation: R.UPSCALE, inputs: { image: await project.ref(app.source(e)) }, params: { times: String(k), seamless: e.meta.seamless === true } }) };
    },
    done: async (mode, job, key) => { await app.load(); const from = app.find(key); if (app.mode === 'library' && !document.querySelector('dialog[open]')) finished(job, from); else toast('Увеличенная картинка готова: она ждёт в библиотеке слева'); },
  });

  /** A finished picture before it is kept: what it was and what it is, the same place at the same size. */
  function finished(job, from = null) {
    const main = { [R.TILE]: 'tile', [R.MATERIAL]: 'basecolor', [R.UPSCALE]: 'picture' }[job.operation], made = project.made(job, main, ''), said = el('p', { class: 'k-bad', role: 'alert' });
    const given = job.inputs?.image || job.inputs?.basecolor, base = from || app.entries.find(e => given?.asset && e.ref === `${given.asset}@${given.sha}`), title = el.textBox({ maxlength: 80, value: base ? R.another(R.calledOf(base), job.operation === R.UPSCALE ? ` ×${job.params.times}` : '') : '', placeholder: 'Название', 'aria-label': 'Название' });
    const store = async into => {
      const name = title.value.trim();
      if (!into && !name) { said.textContent = 'Назовите её'; title.focus(); return; }
      try {
        const answer = await app.act(job.operation === R.MATERIAL ? 'material_keep' : 'tile_keep', { job: job.id, output: main, title: name, name: app.fileStem(name), meta: base?.meta || {}, ...(into ? { into: into.key, expected: into.ref.split('@')[1] } : {}) });
        shut.close(); await app.load(); reveal(answer.key);
      } catch (e) { said.textContent = e.message; }
    };
    const pair = el('div', { class: 'tx-before' });
    const shut = windowOf(job.operation === R.UPSCALE ? `Увеличено в ${job.params.times} раза` : 'Готово, но не сохранено', [pair, el.field('Название', title), said,
      el.actions(button('Не нужно', { on: () => { app.throwAway(job.id); shut.close(); redraw(filters, paintFilters); } }), base?.own === 'tile' && job.operation !== R.MATERIAL ? button('Новой версией той же', { on: () => store(base) }) : null, button('Оставить в библиотеке', { class: 'is-yes', on: () => store(null) }, 'tick'))], { class: 'tx-finished' });
    const show = (name, src) => el('figure', {}, el('img', { src, alt: '' }), el('figcaption', {}, name));
    if (job.operation !== R.UPSCALE || !base) { setChildren(pair, show('Что вышло', project.url('companion', made.path, '&small=1024'))); return; }
    compare(pair, app.url(base, base.path), made.url).catch(() => setChildren(pair, show('Было', app.url(base, base.path, 1024)), show('Стало', project.url('companion', made.path, '&small=1024'))));
  }
  async function compare(box, was, now) {
    const open = src => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = src; });
    setChildren(box, el.note({}, 'Открываю обе картинки…'));
    const [a, b] = await Promise.all([open(was), open(now)]), side_ = 460, part = Math.min(a.naturalWidth, a.naturalHeight, 150), k = b.naturalWidth / a.naturalWidth;
    const piece = (picture, scale, name) => { const c = el('canvas', { width: side_, height: side_ }), w = part * scale; c.getContext('2d').drawImage(picture, (picture.naturalWidth - w) / 2, (picture.naturalHeight - w) / 2, w, w, 0, 0, side_, side_); return el('figure', {}, c, el('figcaption', {}, `${name}: ${picture.naturalWidth} × ${picture.naturalHeight}`)); };
    setChildren(box, piece(a, 1, 'Было'), piece(b, k, 'Стало'), el.note({}, 'Середина картинки крупно, один и тот же кусок.'));
  }

  paintFilters(); paintCards();
  return {
    node, bring, reveal, desk, picked: () => picked === S.chosen ? chosen() : null,
    paint() {
      if (S.chosen && !chosen()) S.chosen = '';
      if (app.data && !S.chosen) S.chosen = R.passing(list(), S.filter)[0]?.key || '';  // the room is never empty while there is something to hang in it
      const e = chosen();
      if (e && !S.dress[S.place]) { S.place = R.placeOf(e); S.dress[S.place] = e.key; }
      paintFilters(); paintCards(); paintSide();
    },
    /** What the computer can do and the finished jobs have become known: the pictures stay as they are. */
    told() { redraw(filters, paintFilters); desk.paint(); },
    /** The page has come to this mode or left it. */
    shown() { picked = null; paintStage(); desk.paint(); },
  };
}
