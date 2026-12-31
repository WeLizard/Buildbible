import { button, el, redraw, segmented, setChildren, stamp } from '/static/kit/kit.mjs';
import { bare, PICTURE_FILE } from './rules.mjs';

const SCHEMA = 'buildbible.texture-review/1';
const MAX_SETS = 40, MAX_VARIANTS = 300, MAX_FILE = 32 * 1024 * 1024, MAX_JSON = 16 * 1024 * 1024;
const MARKS = [
  ['like', 'Утвердить', 'Утверждено', 'good', 'tick'],
  ['rework', 'На доработку', 'На доработку', 'draft', 'refresh'],
  ['dislike', 'Брак', 'Брак', 'bad', 'close'],
];
const validMark = value => MARKS.some(([id]) => id === value) ? value : '';
const shortName = value => typeof value === 'string' ? value.trim().slice(0, 256) : '';
const text = value => typeof value === 'string' ? value.slice(0, 2000) : '';
const refOf = value => {
  const name = shortName(value?.name), id = value?.id;
  if (!name || typeof id !== 'string' || id.length > 2000 || !/^(?:local:[a-f0-9]{64}|bb:.+)$/.test(id)) {
    throw new Error('В наборе есть изображение с неверным идентификатором.');
  }
  return { id, name };
};
const markOf = raw => ({ mark: validMark(raw?.mark), note: text(raw?.note) });
const rowOf = (image, raw) => ({ image: refOf(image), ...markOf(raw) });
const setOf = (image, raw) => ({ source: rowOf(image, raw?.source), variants: [] });
const rowsOf = set => set ? set.variants.length ? set.variants : [set.source] : [];
const field = (title, input) => el.field(title, input);

function checkedSets(data) {
  if (data?.schema !== SCHEMA || !Array.isArray(data.sets) || data.sets.length > MAX_SETS) {
    throw new Error('Это не файл разметки сверки текстур BuildBible.');
  }
  const sources = new Set();
  return data.sets.map(raw => {
    const set = setOf(raw?.source?.image, raw);
    if (!Array.isArray(raw.variants) || raw.variants.length > MAX_VARIANTS || sources.has(set.source.image.id)) {
      throw new Error('В JSON повторяется набор или превышен лимит вариантов.');
    }
    sources.add(set.source.image.id);
    const images = new Set([set.source.image.id]);
    set.variants = raw.variants.map(row => {
      const reading = rowOf(row?.image, row);
      if (images.has(reading.image.id)) throw new Error('В наборе повторяется изображение.');
      images.add(reading.image.id);
      return reading;
    });
    return set;
  });
}

function legacyReview(data, set) {
  if (!['tilelab-review.v1', 'tilelab-candidate-review.v1'].includes(data?.schema) || !set) return null;
  const byName = new Map(), duplicates = new Set();
  for (const row of [set.source, ...set.variants]) {
    const name = row.image.name;
    if (byName.has(name)) duplicates.add(name);
    byName.set(name, row);
  }
  const mark = data.marks && typeof data.marks === 'object' ? data.marks : {};
  const comments = data.comments && typeof data.comments === 'object' ? data.comments : {};
  const matches = [];
  for (const [name, row] of byName) {
    if (duplicates.has(name)) continue;
    const value = Object.hasOwn(mark, name) ? mark[name] : '';
    const note = Object.hasOwn(comments, name) ? text(comments[name]) : '';
    const verdict = value === 'ok' ? 'like' : value === 'bad' ? 'dislike' : '';
    if (verdict || note) matches.push({ row, mark: verdict, note });
  }
  return matches;
}

export function reviewMode(app) {
  const storage = `bb-textures-review:${app.project.id}`;
  const local = new Map();
  let sets = [], active = '', filter = 'all', pattern = 'cross', query = '', shownCount = 24, dialogId = '', partial = false;
  let catalog = new Map(), canStore = true, busy = false;
  try {
    const value = JSON.parse(localStorage.getItem(storage) || 'null');
    if (value) {
      sets = checkedSets(value);
      active = sets.some(s => s.source.image.id === value.active) ? value.active : sets[0]?.source.image.id || '';
    }
  } catch {
    partial = true;
  }
  const batch = () => sets.find(s => s.source.image.id === active);
  const match = rows => rows.filter(row => (filter === 'all' || (row.mark || 'pending') === filter) &&
    (!query || row.image.name.toLocaleLowerCase().includes(query)));
  const suggest = rows => rows.find(row => row.image.id === dialogId);
  const reports = () => ({ schema: SCHEMA, active, sets });
  const stats = el('div', { class: 'tr-filters', role: 'group', 'aria-label': 'Фильтр по оценке' });
  const cards = el('div', { class: 'tr-cards', 'aria-label': 'Сверка вариантов' });
  const choice = el.dropdown({ class: 'tr-set', 'aria-label': 'Набор сверки', on: { change: event => select(event.target.value) } });
  const status = el('p', { class: 'tr-note', role: 'status' });
  const search = el.search({ class: 'k-input tr-search', placeholder: 'Найти вариант', 'aria-label': 'Найти вариант',
    on: { input: event => { query = event.target.value.trim().toLocaleLowerCase(); shownCount = 24; paintCards(); } } });
  const modes = segmented('Вид плитки', [['single','Плитка'],['cross','2×2'],['repeat','3×3']], pattern, value => {
    pattern = value;
    paintCards();
    showPair();
  });
  const addSet = button('Загрузить набор', { on: () => openPicker('set') }, 'plus');
  const addVariants = button('Добавить варианты', { on: () => openPicker('variants') });
  const relink = button('Подключить файлы', { on: () => reconnect.click() });
  const save = button('Скачать JSON', { on: download }, 'save');
  const read = button('Импорт JSON', { on: () => fromJSON.click() });
  const remove = button('Убрать набор', { on: removeSet });
  const fromJSON = el.file({ accept: '.json,application/json', hidden: true, 'aria-label': 'Файл разметки',
    on: { change: event => importReview(event.target.files[0]).finally(() => { event.target.value = ''; }) } });
  const reconnect = el.file({ multiple: true, accept: '.png,.jpg,.jpeg,.webp', hidden: true, 'aria-label': 'Файлы для восстановления изображений',
    on: { change: async event => {
      try { await attach(event.target.files); } finally { event.target.value = ''; }
    } } });
  const searchArea = el('div', { class: 'tr-options' }, stats, el('div', { class: 'tr-line' }, modes, search));
  const top = el('header', { class: 'k-panel tr-top' },
    el('div', { class: 'tr-line' }, choice, addSet, addVariants, relink),
    el('div', { class: 'tr-line tr-meta' }, read, save, remove, status),
    searchArea,
    fromJSON, reconnect);
  const node = el('section', { class: 'tr-review', 'aria-label': 'Сверка материалов' }, top, cards);
  const empty = el('section', { class: 'k-panel tr-empty' },
    el('h2', {}, 'Сравни исходник с вариантами'),
    el('p', { class: 'tr-note' }, 'Выбери исходную плитку и варианты с диска или из библиотеки проекта. Сверяй швы и повтор с одинаковым масштабом.'),
    button('Выбрать изображения', { class: 'is-go', on: () => openPicker('set') }),
    el('p', { class: 'tr-note' }, 'Можно перетащить изображения сюда.'));
  const note = (message, error = false) => { status.textContent = message; status.classList.toggle('k-bad', error); };
  const filterCap = new Map([['all','Все'], ['pending','Без оценки'], ...MARKS.map(([id,,title]) => [id,title])]);

  function store() {
    try {
      localStorage.setItem(storage, JSON.stringify(reports()));
      canStore = true;
    } catch {
      canStore = false;
      note('Браузер не смог сохранить разметку. Скачай JSON.', true);
    }
    if (!canStore) return;
    if (status.classList.contains('k-bad')) note('');
  }

  function select(id, reset = true) {
    active = id;
    if (reset) {
      filter = 'all';
      query = '';
      search.value = '';
      shownCount = 24;
    }
    store();
    paint();
  }

  function removeSet() {
    const set = batch();
    if (!set || !confirm(`Убрать набор «${set.source.image.name}» и его местные отметки?`)) return;
    sets = sets.filter(value => value !== set);
    const stillUsed = new Set(sets.flatMap(value => [value.source.image.id,...value.variants.map(row => row.image.id)]));
    for (const [id, url] of local) if (!stillUsed.has(id)) { URL.revokeObjectURL(url); local.delete(id); }
    select(sets[0]?.source.image.id || '');
    if (canStore) note('Набор убран из сверки.');
  }

  function updateCatalog() {
    const next = new Map();
    for (const entry of [...app.entries.filter(e => !e.of), ...app.packs]) {
      if (!entry.path || !PICTURE_FILE.test(entry.path)) continue;
      const id = `bb:${entry.key}:${entry.ref || entry.at || ''}`;
      next.set(id, { ref: { id, name: entry.name }, url: app.url(entry, entry.path), small: app.url(entry, entry.path, 480) });
    }
    catalog = next;
  }

  function asset(ref, large) {
    const file = catalog.get(ref.id);
    return file ? large ? file.url : file.small : local.get(ref.id);
  }

  function preview(ref, title, large = false) {
    const url = asset(ref, large);
    const image = el('div', { class: 'tr-visual', 'aria-label': title });
    if (!url) image.append(el('span', { class: 'tr-missing' }, 'Файл не подключён'));
    else if (pattern === 'single') image.append(el('img', { src: url, alt: `${title} — ${ref.name}`, loading: large ? 'eager' : 'lazy', decoding: 'async',
      on: { error: () => setChildren(image, el('span', { class: 'tr-missing' }, 'Не удалось прочитать изображение')) } }));
    else {
      image.classList.add('is-repeat');
      image.style.setProperty('--tr-repeat', pattern === 'cross' ? '50%' : '33.333333%');
      const value = 'url(' + JSON.stringify(url) + ')';
      if (large || !repeats) image.style.backgroundImage = value;
      else {
        image.dataset.image = value;
        repeats.observe(image);
      }
    }
    return el('figure', { class: 'tr-preview' }, el('figcaption', { title: ref.name }, title, el('span', {}, ref.name)), image);
  }

  const repeats = typeof IntersectionObserver === 'function' ? new IntersectionObserver(entries => {
    for (const item of entries) if (item.isIntersecting) {
      item.target.style.backgroundImage = item.target.dataset.image;
      delete item.target.dataset.image;
      repeats.unobserve(item.target);
    }
  }, { rootMargin: '250px' }) : null;

  function compare(set, row, large = false) {
    return el('div', { class: `tr-pair${row === set.source ? ' is-single' : ''}`,
      ...(large ? {} : { role: 'button', tabindex: 0, 'aria-label': `Увеличить: ${row.image.name}`, on: {
        click: () => openPair(row.image.id), keydown: event => {
          if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); openPair(row.image.id); }
        }
      } }) }, preview(set.source.image, 'Исходник', large), row === set.source ? null : preview(row.image, 'Вариант', large));
  }

  function comment(row) {
    const label = `Комментарий: ${row.image.name}`;
    return el.textArea({ class: 'tr-comment', 'aria-label': label, placeholder: 'Комментарий к решению',
      rows: 2, maxLength: 2000, on: { input: event => {
        row.note = event.target.value;
        store();
        for (const box of node.querySelectorAll('textarea.tr-comment')) {
          if (box !== event.target && box.getAttribute('aria-label') === label && box.closest('[data-review-row]')?.dataset.reviewRow === row.image.id) box.value = row.note;
        }
      } }, value: row.note });
  }

  function rate(row, mark) {
    row.mark = mark === row.mark ? '' : mark;
    store();
    redraw(top, paintFilters);
    redraw(cards, paintCards);
    if (detail.open) redraw(detailBody, showPair);
  }

  function buttonsFor(row) {
    return el('div', { class: 'tr-line tr-marks', role: 'group', 'aria-label': `Решение: ${row.image.name}` },
      MARKS.map(([id, title,,look,sign]) => button(title, { class: `is-small tr-${look}`,
        'aria-pressed': String(row.mark === id), 'data-id': id, on: () => rate(row, id) }, sign)));
  }

  function marker(row) {
    const mark = MARKS.find(([id]) => id === row.mark);
    return stamp(mark?.[2] || 'Без оценки', mark?.[3] || 'none');
  }

  function card(set, row) {
    return el('article', { class: 'k-panel tr-card', 'data-review-row': row.image.id },
      el('header', { class: 'tr-card-head' }, el('h2', { title: row.image.name }, bare(row.image.name)), marker(row)),
      compare(set, row), el('div', { class: 'tr-comment-area' }, buttonsFor(row), comment(row)));
  }

  function paintFilters() {
    const rows = rowsOf(batch()), counts = new Map([['all', rows.length], ['pending', 0], ...MARKS.map(([id]) => [id, 0])]);
    for (const row of rows) {
      const id = row.mark || 'pending';
      counts.set(id, counts.get(id) + 1);
    }
    setChildren(stats, [...filterCap.entries()].map(([id, label]) => button(`${label}: ${counts.get(id)}`, { class: 'is-small',
      'data-id': id, 'aria-pressed': String(filter === id), on: () => {
        filter = id; shownCount = 24; redraw(top, paintFilters); paintCards();
      } })));
  }

  function paintCards() {
    repeats?.disconnect();
    const set = batch();
    if (!set) { setChildren(cards, empty); return; }
    const visible = match(rowsOf(set));
    setChildren(cards, visible.length ? visible.slice(0,shownCount).map(row => card(set,row))
      : el('p', { class: 'k-panel tr-empty' }, 'По этим условиям ничего нет. Выбери другой фильтр или очисти поиск.'),
    visible.length > shownCount ? button('Показать ещё', { class: 'tr-more', on: () => {
      shownCount += 24; paintCards();
    } }) : null);
  }

  function paint() {
    redraw(top, () => {
      const set = batch();
      choice.hidden = sets.length < 2;
      setChildren(choice, sets.map(value => el.option({ value: value.source.image.id, selected: value === set }, value.source.image.name)));
      addVariants.hidden = !set;
      relink.hidden = !set || [set.source, ...set.variants].every(row => asset(row.image, false));
      save.disabled = !sets.length;
      remove.hidden = !set;
      searchArea.hidden = !set;
      paintFilters();
    });
    redraw(cards, paintCards);
  }

  const detailTitle = el('h2', { id: 'tr-detail-title' }, 'Сверка');
  const detailBody = el('div', { class: 'k-dialog-body tr-detail-body' });
  const previous = button('←', { class: 'is-small is-sign', 'aria-label': 'Предыдущий', title: 'Предыдущий', on: () => step(-1) });
  const next = button('→', { class: 'is-small is-sign', 'aria-label': 'Следующий', title: 'Следующий', on: () => step(1) });
  const detailModes = segmented('Вид в сравнении', [['single','Плитка'],['cross','2×2'],['repeat','3×3']], pattern, value => {
    pattern = value; modes.set(value); paintCards(); redraw(detailBody, showPair);
  });
  const detail = el('dialog', { class: 'k-dialog tr-detail', 'aria-labelledby': 'tr-detail-title', on: { keydown: key } },
    el('div', { class: 'k-panel-head tr-detail-head' }, detailTitle, previous, next,
      button('Закрыть', { class: 'is-small', on: () => detail.close() }, 'close')),
    detailModes,
    detailBody);
  node.append(detail);

  function showPair() {
    const set = batch(), row = suggest(rowsOf(set));
    if (!set || !row) return;
    const list = rowsOf(set), position = list.indexOf(row);
    detailTitle.textContent = row.image.name;
    previous.disabled = !position;
    next.disabled = position === list.length - 1;
    detailModes.set(pattern);
    setChildren(detailBody, el('div', { 'data-review-row': row.image.id, class: 'tr-detail-comparison' },
      compare(set, row, true), el('div', { class: 'tr-comment-area' }, marker(row), buttonsFor(row), comment(row))));
  }

  function openPair(id) {
    dialogId = id;
    showPair();
    detail.showModal();
  }

  function step(delta) {
    const rows = rowsOf(batch());
    const index = rows.findIndex(row => row.image.id === dialogId) + delta;
    if (index >= 0 && index < rows.length) {
      dialogId = rows[index].image.id;
      showPair();
    }
  }

  function key(event) {
    if (event.target.matches('input, textarea, select, [contenteditable]') || event.ctrlKey || event.altKey || event.metaKey) return;
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault(); step(event.key === 'ArrowLeft' ? -1 : 1);
    } else if (['0','1','2','3'].includes(event.key)) {
      const row = suggest(rowsOf(batch()));
      if (row) { event.preventDefault(); rate(row, MARKS[Number(event.key) - 1]?.[0] || ''); }
    }
  }

  async function localFile(file) {
    if (!PICTURE_FILE.test(file.name) || file.size <= 0 || file.size > MAX_FILE) throw new Error('Нужны PNG, JPG или WebP до 32 МБ на изображение.');
    const data = await file.arrayBuffer();
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
    const id = 'local:' + Array.from(hash, byte => byte.toString(16).padStart(2, '0')).join('');
    if (!local.has(id)) {
      const url = URL.createObjectURL(file);
      const test = new Image();
      test.src = url;
      try { await test.decode(); } catch { URL.revokeObjectURL(url); throw new Error(`Не удалось прочитать «${file.name}».`); }
      local.set(id, url);
    }
    return refOf({ id, name: file.name });
  }

  async function attach(files) {
    if (!files.length || busy) return;
    busy = true;
    try {
      const needed = new Set(sets.flatMap(set => [set.source,...set.variants]).map(row => row.image.id));
      const matched = new Set();
      for (const file of Array.from(files).slice(0, MAX_VARIANTS + 1)) {
        const ref = await localFile(file);
        if (needed.has(ref.id)) matched.add(ref.id);
        else { URL.revokeObjectURL(local.get(ref.id)); local.delete(ref.id); }
      }
      paint();
      note(matched.size ? `Подключены изображения: ${matched.size}.` : 'Выбранные изображения не совпадают с файлами разметки.', !matched.size);
    } catch (error) {
      note(error.message, true);
    } finally { busy = false; }
  }

  function chosenSources(multiple = false) {
    return el.dropdown({ class: 'tr-pick-library', multiple, size: multiple ? 5 : undefined,
      'aria-label': multiple ? 'Варианты из библиотеки' : 'Исходник из библиотеки' });
  }

  function addProjectChoices(menu, multiple) {
    setChildren(menu, multiple ? null : el.option({ value: '' }, 'Выбрать из библиотеки'),
      [...catalog.values()].sort((a,b) => a.ref.name.localeCompare(b.ref.name,'ru')).map(({ref}) =>
        el.option({ value: ref.id }, ref.name)));
    menu.disabled = !catalog.size;
  }

  const pickerTitle = el('h2', { id: 'tr-picker-title' }, 'Загрузить набор');
  const sourceUpload = el.file({ class: 'k-input', accept: '.png,.jpg,.jpeg,.webp', 'aria-label': 'Файл исходника' });
  const variantUpload = el.file({ class: 'k-input', multiple: true, accept: '.png,.jpg,.jpeg,.webp', 'aria-label': 'Файлы вариантов' });
  const sourceMenu = chosenSources();
  const variantsMenu = chosenSources(true);
  const sourceFields = el('div', { class: 'tr-picker-column' }, field('Исходник с диска', sourceUpload), field('Или исходник из библиотеки', sourceMenu));
  const variantFields = el('div', { class: 'tr-picker-column' }, field('Варианты с диска', variantUpload),
    el('details', {}, el('summary', {}, 'Добавить из библиотеки проекта'), field('Варианты из библиотеки', variantsMenu)));
  const pickerStatus = el('p', { class: 'tr-note', role: 'status' });
  const submit = el('button', { type: 'submit', class: 'k-btn is-go' }, 'Добавить');
  const pickForm = el('form', { class: 'tr-picker-form', on: { submit: readPicker } },
    el('div', { class: 'tr-picker-grid' }, sourceFields, variantFields), pickerStatus, el('div', { class: 'tr-line' }, submit,
      button('Отмена', { on: () => { if (!busy) picker.close(); } })));
  const picker = el('dialog', { class: 'k-dialog tr-picker', 'aria-labelledby': 'tr-picker-title',
    on: { cancel: event => { if (busy) event.preventDefault(); } } },
  el.panelHead(pickerTitle), el('div', { class: 'k-dialog-body' }, pickForm));
  node.append(picker);

  let picking = '', droppedSource = null, droppedVariants = [];

  function openPicker(mode, dropped = []) {
    if (busy) return;
    picking = mode;
    droppedSource = mode === 'set' ? dropped[0] : null;
    droppedVariants = mode === 'set' ? dropped.slice(1) : dropped;
    pickForm.reset();
    addProjectChoices(sourceMenu, false);
    addProjectChoices(variantsMenu, true);
    sourceFields.hidden = mode === 'variants';
    pickerTitle.textContent = mode === 'set' ? 'Загрузить набор' : 'Добавить варианты';
    pickerStatus.textContent = droppedSource ? `Исходник: ${droppedSource.name}. Остальных файлов: ${droppedVariants.length}.`
      : droppedVariants.length ? `Перетащено вариантов: ${droppedVariants.length}.` : '';
    picker.showModal();
  }

  async function readPicker(event) {
    event.preventDefault();
    if (busy) return;
    busy = true;
    submit.disabled = true;
    pickerStatus.textContent = 'Читаю изображения…';
    const oldURLs = new Set(local.keys());
    try {
      const dropped = variantUpload.files.length ? [...variantUpload.files] : droppedVariants;
      const refs = [...variantsMenu.selectedOptions].map(option => catalog.get(option.value)?.ref).filter(Boolean);
      if (dropped.length + refs.length > MAX_VARIANTS) throw new Error('За один раз можно добавить до 300 вариантов.');
      const sourceFile = sourceUpload.files[0] || (!sourceMenu.value && droppedSource);
      const source = picking === 'variants' ? batch()?.source.image
        : sourceFile ? await localFile(sourceFile) : catalog.get(sourceMenu.value)?.ref;
      if (!source) throw new Error('Выбери исходную плитку.');
      if (picking === 'variants' && !dropped.length && !refs.length) throw new Error('Выбери хотя бы один вариант.');
      for (const file of dropped) refs.push(await localFile(file));
      const existing = sets.find(value => value.source.image.id === source.id);
      const set = existing || setOf(source);
      if (!existing && sets.length >= MAX_SETS) throw new Error('В проекте можно хранить до 40 наборов сверки.');
      const entries = new Map(set.variants.map(row => [row.image.id, row]));
      for (const ref of refs) if (ref.id !== source.id && !entries.has(ref.id)) entries.set(ref.id, rowOf(ref));
      if (entries.size > MAX_VARIANTS) throw new Error('В наборе можно хранить до 300 вариантов.');
      set.variants = [...entries.values()];
      if (!existing) sets.push(set);
      picker.close();
      select(source.id);
      if (canStore) note(`Вариантов в наборе: ${set.variants.length}.`);
    } catch (error) {
      for (const [id,url] of local) if (!oldURLs.has(id)) { URL.revokeObjectURL(url); local.delete(id); }
      pickerStatus.textContent = error.message;
    } finally { submit.disabled = false; busy = false; }
  }

  async function importReview(file) {
    if (!file || busy) return;
    busy = true;
    try {
      if (file.size > MAX_JSON) throw new Error('Файл разметки больше 16 МБ.');
      const raw = JSON.parse(await file.text());
      const legacy = legacyReview(raw, batch());
      if (legacy) {
        if (!legacy.length) throw new Error('В открытом наборе нет изображений с совпадающими именами.');
        for (const {row, mark, note: comment} of legacy) {
          if (!row.mark) row.mark = mark;
          if (!row.note) row.note = comment;
        }
        store(); paint();
        if (canStore) note(`Совпало по именам: ${legacy.length}.`);
        return;
      }
      const incoming = checkedSets(raw), snapshot = checkedSets(reports());
      const merged = new Map(snapshot.map(set => [set.source.image.id, set]));
      let preserved = 0;
      function marks(old, item) {
        if ((old.mark && item.mark && old.mark !== item.mark) || (old.note && item.note && old.note !== item.note)) preserved++;
        old.mark ||= item.mark;
        old.note ||= item.note;
      }
      for (const set of incoming) {
        const existing = merged.get(set.source.image.id);
        if (!existing) merged.set(set.source.image.id,set);
        else {
          marks(existing.source,set.source);
          const entries = new Map(existing.variants.map(row => [row.image.id,row]));
          for (const row of set.variants) {
            const old = entries.get(row.image.id);
            if (old) marks(old,row);
            else entries.set(row.image.id,row);
          }
          existing.variants = [...entries.values()];
        }
      }
      sets = checkedSets({ schema:SCHEMA, sets:[...merged.values()] });
      select(sets.some(set => set.source.image.id === raw.active) ? raw.active : sets[0]?.source.image.id || '');
      if (canStore) note(preserved ? `Наборов в разметке: ${sets.length}. Сохранены местные отметки с расхождениями: ${preserved}.`
        : `Наборов в разметке: ${sets.length}.`);
    } catch (error) { note(error.message, true); } finally { busy = false; }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(reports(), null, 2)], { type: 'application/json' }));
    el('a', { href: url, download: 'texture-review.json' }).click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
    note('Разметка скачана в JSON.');
  }

  if (partial) note('Не удалось открыть сохранённую разметку. Можно импортировать её из JSON.', true);
  return {
    node, paint() { updateCatalog(); paint(); }, told() { /* it needs the pictures alone */ }, shown() { updateCatalog(); paint(); },
    async compare(file) {
      const source = await localFile(file);
      if (!sets.some(set => set.source.image.id === source.id)) {
        if (sets.length >= MAX_SETS) throw Error('В проекте уже 40 наборов сверки.');
        sets.push(setOf(source));
      }
      select(source.id);
    },
    drop(files) { openPicker(batch() ? 'variants' : 'set', files); },
  };
}