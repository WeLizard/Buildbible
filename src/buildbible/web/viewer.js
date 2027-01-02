// Common viewer (U1.4): any file of a connected project, opened over the Studio from anywhere.
// Models (glTF/GLB, FBX, OBJ), pictures, sound, video and text; "до/после" side by side with one
// linked camera (3D) or one linked zoom (pictures), a picture tiled 3×3 to check seams.
// Files are read through the owner-only, read-only routes; the product is never written.
// The numbers on the right are the server's inspection, the same a job receipt quotes.
// No HTML from data: every text goes in through textContent.

import { besideOf } from './beside.js';

const GROUP = { model: 'model', image: 'image', audio: 'audio', video: 'video', text: 'text', other: 'other' };
const BADGE = { model: '3D', image: 'рис', audio: 'звук', video: 'видео', text: 'текст', other: 'файл' };
const ROOT_LABEL = { product: 'проект', companion: 'спутник' };
const rootLabel = r => ROOT_LABEL[r] || r;
const SIDE = ['до', 'после'];
const NARROW = window.matchMedia('(max-width: 860px)');

const el = globalThis.BBControls.shell;

const api = id => `/api/connected/${encodeURIComponent(id)}`;
const query = (root, path) => `root=${encodeURIComponent(root)}&path=${encodeURIComponent(path || '')}`;
const fileUrl = (id, root, path) => `${api(id)}/file?${query(root, path)}`;

async function getJson(url) {
  const res = await fetch(url, { headers: { Accept: 'application/json' } });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `ошибка ${res.status}`);
  return body;
}

// ---- formatting -----------------------------------------------------------------------------------
const RU = 'ru-RU';
const int = n => (n === null || n === undefined ? '—' : Number(n).toLocaleString(RU));
const num = (n, d = 2) => Number(n).toLocaleString(RU, { minimumFractionDigits: d, maximumFractionDigits: d });
const seconds = s => `${num(s, 2)} с`;
function bytes(n) {
  if (n === null || n === undefined) return '—';
  if (n < 1024) return `${n} Б`;
  if (n < 1024 * 1024) return `${num(n / 1024, 1)} КБ`;
  if (n < 1024 ** 3) return `${num(n / 1024 / 1024, 1)} МБ`;
  return `${num(n / 1024 ** 3, 2)} ГБ`;
}
function clock(t) {
  if (!isFinite(t)) return '—';
  const m = Math.floor(t / 60);
  return `${m}:${num(t - m * 60, 1).padStart(4, '0')}`;
}
function dirOf(path) { const i = path.lastIndexOf('/'); return i < 0 ? '' : path.slice(0, i); }
function nameOf(path) { return path.slice(path.lastIndexOf('/') + 1); }
function extOf(path) { const n = nameOf(path).toLowerCase(); const i = n.lastIndexOf('.'); return i < 0 ? '' : n.slice(i); }

// ---- the numbers the server took --------------------------------------------------------------------
function factRows(f) {
  if (!f) return [];
  const rows = [];
  const m = f.model;
  if (m) {
    if (m.format === 'obj') {
      rows.push(['Треугольники', int(m.triangles)], ['Вершины', int(m.vertices)], ['Грани', int(m.faces)],
        ['Объекты', int(m.objects)]);
    } else {
      rows.push(['Треугольники', int(m.triangles)], ['Вершины', int(m.vertices)],
        ['Меши', `${int(m.meshes)}${m.mesh_instances !== m.meshes ? ` (размещений: ${int(m.mesh_instances)})` : ''}`],
        ['Кости', m.skins ? `${int(m.bones)} (скелетов: ${m.skins})` : '0'],
        ['Морфы', m.morph_targets ? [String(m.morph_targets), ...m.morph_target_names] : '0'],
        ['Клипы', m.animation_count ? m.animations.map(a => `${a.name} — ${seconds(a.duration_s)}`) : 'нет']);
    }
    if (m.bounds) {
      const [x, y, z] = m.bounds.size;
      const unit = m.bounds.unit === 'm' ? 'м' : 'ед.';
      rows.push(['Габарит', `${num(x, 3)} × ${num(y, 3)} × ${num(z, 3)} ${unit}`, 'ширина × высота × глубина']);
      rows.push(['Низ модели', `${num(m.bounds.min[1], 3)} ${unit}`, 'высота нижней точки над нулём']);
    }
    if (m.format !== 'obj') {
      rows.push(['Материалы', m.material_count ? [String(m.material_count), ...m.materials] : '0']);
      rows.push(['Текстуры', m.image_count
        ? [String(m.textures), ...m.images.map(i => `${i.name}: ${i.width ? `${i.width}×${i.height}` : 'размер неизвестен'}${i.mime ? ` ${i.mime.replace('image/', '').toUpperCase()}` : ''}`)]
        : String(m.textures)]);
      rows.push(['Формат', `${m.format.toUpperCase()} ${m.version}${m.generator ? `, ${m.generator}` : ''}`]);
      if (m.extensions_required.length) rows.push(['Нужны расширения', m.extensions_required]);
    }
  }
  if (f.image) {
    rows.push(['Размер', f.image.width ? `${f.image.width} × ${f.image.height} пикс.` : 'не прочитан']);
    if (f.image.mime) rows.push(['Формат', f.image.mime.replace('image/', '').toUpperCase()]);
  }
  if (f.audio) {
    rows.push(['Длительность', f.audio.duration_s !== null ? seconds(f.audio.duration_s) : '—'],
      ['Каналы', String(f.audio.channels)], ['Частота', `${int(f.audio.sample_rate)} Гц`], ['Разрядность', `${f.audio.bits} бит`]);
  }
  rows.push(['Файл', bytes(f.size)]);
  if (f.sha256) rows.push(['SHA-256', f.sha256.slice(0, 16) + '…', f.sha256]);
  return rows;
}

// ---- the window -----------------------------------------------------------------------------------
const S = {
  dom: null, projectId: null, projectName: '', rootLabels: { product: 'Проект', companion: 'Спутник' },
  browse: { root: 'product', dir: '', viewable: true, listing: null },
  files: [null, null],      // [main, compared]: {root, path, name, ext, kind, facts}
  stage: null, stageKind: null, opening: 0,
  look: { shading: 'pbr', overlay: false, skeleton: false, turntable: true, imageMode: 'side', tile: false },
  lastFocus: null,
  trail: [],                // the pages a link has led through in this window: { file, top }
  works: { of: null, at: 0, list: [], asked: null }, work: null, done: new Map(),   // small works on the open file (the operations with a button), the one that goes, and what came of the last one of each file
};

function renderRoots(sources = null) {
  if (!S.dom) return;
  const list = [{ id: 'product', name: 'Проект' }, { id: 'companion', name: 'Спутник' }];
  if (Array.isArray(sources)) {
    for (const s of sources) {
      if (!s || !s.id || s.id === 'product' || s.id === 'companion') continue;
      if (s.available === false) continue;
      const label = s.name || s.id;
      ROOT_LABEL[s.id] = label.toLocaleLowerCase();
      S.rootLabels[s.id] = label;
      list.push({ id: s.id, name: label });
    }
  }
  if (S.browse.root && !list.some(r => r.id === S.browse.root)) {
    list.push({ id: S.browse.root, name: S.rootLabels[S.browse.root] || S.browse.root });
  }
  S.dom.roots.replaceChildren(...list.map(r => el('button', {
    type: 'button', 'data-root': r.id, 'aria-pressed': String(S.browse.root === r.id),
    on: { click: () => browse(r.id, '') },
  }, r.name)));
}

function build() {
  const d = {};
  d.title = el('h2', { id: 'vw-title', class: 'vw-title' }, 'Просмотр');
  d.sub = el('div', { class: 'vw-sub' });
  d.swap = el.action({ class: 'secondary small', hidden: true, title: 'Поменять «до» и «после» местами',
    on: { click: swap } }, 'Поменять местами');
  d.uncompare = el.action({ class: 'secondary small', hidden: true, on: { click: () => uncompare() } }, 'Убрать сравнение');
  d.filesToggle = el.action({ class: 'secondary small', 'aria-pressed': 'true', 'aria-controls': 'vw-files',
    on: { click: () => toggleFiles() } }, 'Файлы');
  d.close = el.action({ class: 'vw-x', 'aria-label': 'Закрыть просмотр', title: 'Закрыть (Esc)', on: { click: close } }, '×');
  const head = el('header', { class: 'vw-head' },
    el('div', { class: 'vw-head-name' }, d.title, d.sub),
    el('div', { class: 'vw-head-actions' }, d.swap, d.uncompare, d.filesToggle, d.close));

  d.roots = el('div', { class: 'vw-seg', role: 'group', 'aria-label': 'Где смотреть' },
    ...['product', 'companion'].map(r => el.action({ 'data-root': r, on: { click: () => browse(r, '') } },
      r === 'product' ? 'Проект' : 'Спутник')));
  d.shortcuts = el('div', { class: 'vw-shortcuts' },
    ...[['jobs', 'Задания'], ['inbox/snapshots', 'Снимки'], ['assets', 'Ассеты']].map(([dir, label]) =>
      el.action({ class: 'link', on: { click: () => browse('companion', dir) } }, label)));
  d.crumbs = el('nav', { class: 'vw-crumbs', 'aria-label': 'Папка' });
  d.viewable = el.check({ checked: true, on: { change: ev => { S.browse.viewable = ev.target.checked; paintList(); } } });
  d.list = el('ul', { class: 'vw-list', 'aria-label': 'Файлы папки' });
  d.files = el('aside', { class: 'vw-files', id: 'vw-files', 'aria-label': 'Файлы проекта' },
    d.roots, d.shortcuts, d.crumbs,
    el('label', { class: 'vw-filter' }, d.viewable, ' только то, что окно показывает'), d.list);

  d.tools = el('div', { class: 'vw-tools', role: 'toolbar', 'aria-label': 'Вид' });
  d.stage = el('div', { class: 'vw-stage' });
  d.msg = el('div', { class: 'vw-msg', role: 'status' });
  d.labels = el('div', { class: 'vw-labels', 'aria-hidden': 'true' });
  const main = el('section', { class: 'vw-main', 'aria-label': 'Файл' }, d.tools, el('div', { class: 'vw-stage-wrap' }, d.stage, d.labels, d.msg));

  d.facts = el('div', { class: 'vw-facts-body' });
  d.copy = el.action({ class: 'secondary small', hidden: true, on: { click: copyFacts } }, 'Копировать числа');
  d.copied = el('span', { class: 'vw-copied', role: 'status' });
  const facts = el('aside', { class: 'vw-facts', 'aria-label': 'Числа файла' },
    el('h3', {}, 'Числа'),
    el('p', { class: 'vw-facts-note' }, 'Сняты сервером — те же, что попадут в квитанцию задания.'),
    d.facts, el('div', { class: 'vw-facts-actions' }, d.copy, d.copied));

  d.root = el('div', { class: 'vw', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'vw-title', hidden: true },
    el('div', { class: 'vw-frame' }, head, el('div', { class: 'vw-body' }, d.files, main, facts)));
  // Esc closes from anywhere while the window is open (a click on a canvas leaves focus on the page).
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && !d.root.hidden) { ev.preventDefault(); close(); } });
  document.body.appendChild(d.root);
  S.dom = d;
}

function show() {
  if (!S.dom) build();
  if (S.dom.root.hidden) S.lastFocus = document.activeElement;
  S.dom.root.hidden = false;
  document.body.classList.add('vw-open');
  S.dom.close.focus();
}

function close() {
  if (!S.dom || S.dom.root.hidden) return;
  dropStage();
  S.files = [null, null];
  S.dom.root.hidden = true;
  document.body.classList.remove('vw-open');
  if (S.lastFocus && S.lastFocus.focus) S.lastFocus.focus();
}

function toggleFiles(force) {
  const on = force !== undefined ? force : S.dom.files.hidden;
  S.dom.files.hidden = !on;
  S.dom.filesToggle.setAttribute('aria-pressed', String(on));
  S.dom.root.querySelector('.vw-body').classList.toggle('no-files', !on);
}

function message(text, bad) {
  S.dom.msg.textContent = text || '';
  S.dom.msg.classList.toggle('bad', !!bad);
  S.dom.msg.hidden = !text;
}

// ---- browsing -----------------------------------------------------------------------------------
async function browse(root, dir) {
  S.browse.root = root;
  S.browse.dir = dir;
  S.dom.roots.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.root === root)));
  S.dom.shortcuts.hidden = root !== 'companion';
  S.dom.list.setAttribute('aria-busy', 'true');
  const ask = `${S.projectId}|${root}|${dir}`;
  S.browse.asked = ask;
  try {
    const listing = await getJson(`${api(S.projectId)}/files?${query(root, dir)}`);
    if (S.browse.asked !== ask) return;
    S.browse.listing = listing;
  } catch (e) {
    if (S.browse.asked !== ask) return;
    S.browse.listing = { path: dir, parent: dir ? dirOf(dir) : null, entries: [], error: e.message };
  }
  S.dom.list.removeAttribute('aria-busy');
  paintList();
}

function paintCrumbs() {
  const { root, dir } = S.browse;
  const parts = dir ? dir.split('/') : [];
  const crumbs = [el.action({ class: 'vw-crumb', on: { click: () => browse(root, '') } }, rootLabel(root))];
  parts.forEach((p, i) => {
    crumbs.push(el('span', { class: 'vw-sep', 'aria-hidden': 'true' }, '/'));
    const target = parts.slice(0, i + 1).join('/');
    crumbs.push(i === parts.length - 1 ? el('span', { class: 'vw-crumb here' }, p)
      : el.action({ class: 'vw-crumb', on: { click: () => browse(root, target) } }, p));
  });
  S.dom.crumbs.replaceChildren(...crumbs);
}

function paintList() {
  paintCrumbs();
  const listing = S.browse.listing || { entries: [] };
  const main = S.files[0];
  const rows = [];
  if (listing.parent !== null && listing.parent !== undefined) {
    rows.push(el('li', { class: 'vw-row' }, el.action({ class: 'vw-open',
      on: { click: () => browse(S.browse.root, listing.parent) } }, el('span', { class: 'vw-badge dir' }, '↑'), el('span', { class: 'vw-name' }, 'на уровень выше'))));
  }
  const shown = listing.entries.filter(e => e.type === 'dir' || !S.browse.viewable || e.kind !== 'other');
  shown.forEach(e => {
    if (e.type === 'dir') {
      rows.push(el('li', { class: 'vw-row' }, el.action({ class: 'vw-open', title: e.path,
        on: { click: () => browse(S.browse.root, e.path) } }, el('span', { class: 'vw-badge dir', 'aria-hidden': 'true' }), el('span', { class: 'vw-name' }, e.name))));
      return;
    }
    const isOpen = S.files.some(f => f && f.root === S.browse.root && f.path === e.path);
    const canCompare = main && !isOpen && GROUP[e.kind] === GROUP[main.kind] && e.kind !== 'other' && e.kind !== 'text';
    rows.push(el('li', { class: 'vw-row' + (isOpen ? ' is-open' : '') },
      el.action({ class: 'vw-open', title: e.path, 'aria-current': isOpen ? 'true' : null,
        on: { click: () => { S.trail = []; openFile({ root: S.browse.root, path: e.path }); } } },
      el('span', { class: `vw-badge ${e.kind}` }, BADGE[e.kind] || 'файл'),
      el('span', { class: 'vw-name' }, e.name), el('span', { class: 'vw-size' }, bytes(e.size))),
      canCompare ? el.action({ class: 'vw-cmp', title: `Сравнить с «${main.name}»: этот файл — «после»`,
        'aria-label': `Сравнить ${e.name} с открытым`, on: { click: () => compareWith({ root: S.browse.root, path: e.path }) } }, '⇆') : null));
  });
  if (!shown.length) {
    rows.push(el('li', { class: 'vw-empty' }, listing.error ? `Папка не открылась: ${listing.error}`
      : listing.entries.length ? 'Здесь нет файлов, которые окно показывает. Снимите отметку выше, чтобы увидеть все.' : 'Папка пуста.'));
  }
  if (listing.truncated) rows.push(el('li', { class: 'vw-empty' }, 'Показаны первые 1000 записей.'));
  S.dom.list.replaceChildren(...rows);
}

// ---- opening files ------------------------------------------------------------------------------
async function inspect(root, path) {
  const facts = await getJson(`${api(S.projectId)}/inspect?${query(root, path)}`);
  return { root, path, name: nameOf(path), ext: extOf(path), kind: facts.kind, facts };
}

function dropStage() {
  if (S.stage) S.stage.dispose();
  S.stage = null;
  S.stageKind = null;
  S.dom.stage.replaceChildren();
  S.dom.tools.replaceChildren();
  S.dom.labels.replaceChildren();
}

async function ensureStage(kind) {
  if (S.stageKind === kind && S.stage) return S.stage;
  dropStage();
  S.stageKind = kind;
  const make = { model: modelStage, image: imageStage, audio: audioStage, video: videoStage, text: textStage }[kind] || otherStage;
  S.stage = await make(S.dom.stage);
  return S.stage;
}

// A file, a place of it or a folder, as a link names it. A name without a dot may be either. ``step`` is the page the link stands on.
async function openPlace(root, path, { anchor, compare, step } = {}) {
  const dir = path.replace(/\/$/, '');
  if (dir !== path || (!/\.[^./]+$/.test(path) && !(await inspect(root, path).then(() => true, () => false)))) {
    if (!step) blank(); // from a page of this window he stays at it, with the folder in the list
    toggleFiles(true);
    browse(root, dir);
    return;
  }
  if (step) S.trail.push(step);
  await openFile({ root, path }, compare);
  const now = S.files[0], page = S.dom.stage.querySelector('.vw-page .md');
  if (!now || now.path !== path) { S.trail = S.trail.filter(t => t !== step); return; }
  if (anchor && page && !window.BBMarkdown.jump(page, anchor)) lostPlace(anchor);
  if (S.browse.root !== root || S.browse.dir !== dirOf(path)) browse(root, dirOf(path));
}
function blank() {
  dropStage();
  S.files = [null, null];
  S.dom.root.querySelector('.vw-body').classList.remove('is-reading');
  toggleFiles(true); // a narrow window hides the list behind a file
  paintHead();
  paintFacts();
  message('Выберите файл в списке слева.');
}
function lostPlace(anchor) {
  let name = anchor;
  try { name = decodeURIComponent(anchor); } catch (e) { /* as written */ }
  const said = `Ссылка вела к месту «${name}», но в этом файле его нет.`;
  message(said, true);
  setTimeout(() => { if (S.dom.msg.textContent === said) message(''); }, 4000);
}
async function goBack() {
  const { file, top } = S.trail.pop();
  await openFile(file);
  const sheet = S.dom.stage.querySelector('.vw-page');
  if (sheet && S.files[0] && S.files[0].path === file.path) sheet.scrollTop = top;
  browse(file.root, dirOf(file.path));
}

async function openFile({ root, path, name }, compared) {
  const token = ++S.opening;
  message('Открываю…');
  let file;
  try {
    file = await inspect(root, path);
  } catch (e) {
    if (token === S.opening) message(`Файл не открылся: ${e.message}`, true);
    return;
  }
  if (token !== S.opening) return;
  if (name) file.name = name;
  S.files = [file, null];
  S.dom.root.querySelector('.vw-body').classList.toggle('is-reading', file.kind === 'text');
  if (NARROW.matches) toggleFiles(false); // the list covers the file there (studio.css)
  paintHead();
  paintFacts();
  paintList();
  try {
    const stage = await ensureStage(GROUP[file.kind] || 'other');
    if (token !== S.opening) return;
    stage.setCompare(false);
    await stage.setFile(0, file);
    if (token !== S.opening) return;
    message('');
    paintTools();
    paintLabels();
    if (compared) await compareWith(compared);
    await readWorks();
    if (token === S.opening) paintTools();
  } catch (e) {
    if (token === S.opening) message(`Файл не показан: ${e.message || e}`, true);
  }
}

/** ``name`` — what the file is called here when it lies under a name of its own (what a job has made). */
async function compareWith({ root, path, name }) {
  const main = S.files[0];
  if (!main) return;
  const token = ++S.opening;
  message('Открываю второй файл…');
  let file;
  try {
    file = await inspect(root, path);
  } catch (e) {
    if (token === S.opening) message(`Второй файл не открылся: ${e.message}`, true);
    return;
  }
  if (token !== S.opening) return;
  if (GROUP[file.kind] !== GROUP[main.kind]) {
    message('Сравнивать можно только файлы одного вида', true);
    return;
  }
  if (name) file.name = name;
  S.files[1] = file;
  paintHead();
  paintFacts();
  paintList();
  try {
    S.stage.setCompare(true);
    await S.stage.setFile(1, file);
    if (token !== S.opening) return;
    message('');
    paintTools();
    paintLabels();
  } catch (e) {
    if (token === S.opening) message(`Второй файл не показан: ${e.message || e}`, true);
  }
}

function uncompare() {
  if (!S.files[1]) return;
  S.files[1] = null;
  S.stage.setCompare(false);
  paintHead();
  paintFacts();
  paintList();
  paintTools();
  paintLabels();
}

async function swap() {
  const [a, b] = S.files;
  if (!a || !b) return;
  await openFile({ root: b.root, path: b.path, name: b.name }, { root: a.root, path: a.path, name: a.name });
}

function paintHead() {
  const [a, b] = S.files;
  const d = S.dom;
  d.title.textContent = a ? (b ? `${a.name}  ⇆  ${b.name}` : a.name) : 'Просмотр файлов';
  d.sub.textContent = a ? [S.projectName, b ? `до: ${rootLabel(a.root)}/${a.path} · после: ${rootLabel(b.root)}/${b.path}`
    : `${rootLabel(a.root)}/${a.path}`, 'только чтение'].filter(Boolean).join(' · ')
    : [S.projectName, 'выберите файл слева; файлы только читаются'].filter(Boolean).join(' · ');
  d.swap.hidden = !b;
  d.uncompare.hidden = !b;
}

function paintLabels() {
  const b = S.files[1];
  const wipe = S.stageKind === 'image' && S.look.imageMode === 'wipe';
  S.dom.labels.className = 'vw-labels' + (b && (S.stageKind === 'model' || (S.stageKind === 'image' && !wipe)) ? ' halves' : '')
    + (b && wipe ? ' wipe' : '');
  S.dom.labels.replaceChildren(...(b && ['model', 'image'].includes(S.stageKind)
    ? SIDE.map((s, i) => el('span', { class: 'vw-label' }, `${s}: ${S.files[i].name}`)) : []));
}

function paintFacts() {
  const [a, b] = S.files;
  const d = S.dom;
  d.copy.hidden = !a;
  d.copied.textContent = '';
  if (!a) {
    d.facts.replaceChildren(el('p', { class: 'vw-facts-note' }, 'Откройте файл — здесь будут его числа.'));
    return;
  }
  const notes = f => [f.facts.note, f.facts.error ? `Не разобран: ${f.facts.error}` : null,
    ...((f.facts.model && f.facts.model.notes) || [])].filter(Boolean);
  const value = v => (Array.isArray(v)
    ? el('span', { class: 'vw-val' }, el('strong', {}, v[0]), v.length > 1 ? el('ul', {}, ...v.slice(1).map(x => el('li', {}, x))) : null)
    : el('span', { class: 'vw-val' }, v));
  if (!b) {
    const rows = factRows(a.facts);
    d.facts.replaceChildren(
      el('dl', { class: 'vw-dl' }, ...rows.flatMap(([k, v, hint]) => [el('dt', { title: hint || null }, k), el('dd', { title: hint || null }, value(v))])),
      ...notes(a).map(n => el('p', { class: 'vw-facts-warn' }, n)));
    return;
  }
  const ra = new Map(factRows(a.facts).map(r => [r[0], r]));
  const rb = new Map(factRows(b.facts).map(r => [r[0], r]));
  const labels = [...new Set([...ra.keys(), ...rb.keys()])];
  const text = v => (v === undefined ? '—' : Array.isArray(v) ? v.join('\n') : v);
  d.facts.replaceChildren(
    el('table', { class: 'vw-table' },
      el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, ''), el('th', { scope: 'col' }, 'до'), el('th', { scope: 'col' }, 'после'))),
      el('tbody', {}, ...labels.map(k => {
        const va = ra.get(k), vb = rb.get(k);
        const differs = text(va && va[1]) !== text(vb && vb[1]);
        return el('tr', { class: differs ? 'differs' : '' }, el('th', { scope: 'row', title: (va || vb)[2] || null }, k),
          el('td', {}, va ? value(va[1]) : '—'), el('td', {}, vb ? value(vb[1]) : '—'));
      }))),
    el('p', { class: 'vw-facts-note' }, 'Отличия отмечены.'),
    ...notes(a).map(n => el('p', { class: 'vw-facts-warn' }, `до: ${n}`)),
    ...notes(b).map(n => el('p', { class: 'vw-facts-warn' }, `после: ${n}`)));
}

async function copyFacts() {
  const [a, b] = S.files;
  const out = b ? { before: a.facts, after: b.facts } : a.facts;
  try {
    await navigator.clipboard.writeText(JSON.stringify(out, null, 2));
    S.dom.copied.textContent = 'Скопировано';
  } catch (e) {
    S.dom.copied.textContent = 'Буфер обмена недоступен';
  }
}

// ---- toolbar pieces -----------------------------------------------------------------------------
function seg(label, options, current, pick) {
  return el('div', { class: 'vw-seg', role: 'group', 'aria-label': label },
    ...options.map(([id, text, title]) => el.action({ 'aria-pressed': String(id === current), title: title || null,
      on: { click: () => pick(id) } }, text)));
}
function toggle(text, on, flip, title) {
  return el.action({ class: 'vw-toggle', 'aria-pressed': String(!!on), title: title || null,
    on: { click: ev => { const next = ev.currentTarget.getAttribute('aria-pressed') !== 'true'; ev.currentTarget.setAttribute('aria-pressed', String(next)); flip(next); } } }, text);
}
function paintTools() {
  const row = S.stage && S.stage.tools ? S.stage.tools() : [], hint = row.findIndex(n => n.classList.contains('vw-note'));
  row.splice(hint < 0 ? row.length : hint, 0, ...workTools());   // what is pressed stands before what is only read
  S.dom.tools.replaceChildren(...row);
}

// ---- small works on the open file ------------------------------------------------------------------
// An operation that says the words of its button (onboarding/jobs.py) is offered over a file of the kind its one input is named by. What
// comes of it is a new file: it opens beside the one it was made of.
const ownPlace = f => f && (f.root === 'product' || f.root === 'companion');
const workKey = (f, project = S.projectId) => `${project}|${f.root}|${f.path}`;
function readWorks() {
  const project = S.projectId, had = S.works;
  if (had.of === project && Date.now() - had.at < 60000) return had.asked;   // whoever comes while they are being asked for waits for the same answer
  const works = S.works = { of: project, at: Date.now(), list: had.of === project ? had.list : [], asked: null };
  return works.asked = getJson(`${api(project)}/workbench`)
    .then(({ operations = [] }) => { works.list = operations.filter(o => o.button && o.inputs.length === 1); }, () => { works.at = 0; });
}
const enginesOf = o => Object.entries(o.params?.properties?.engine?.enum_titles || {}).filter(([id]) => !o.params.properties.engine.enum_paid?.[id]);
const showMade = work => compareWith({ root: 'companion', path: work.made[0].path, name: work.made[0].title });
function workTools() {
  const [main, other] = S.files;
  if (!ownPlace(main)) return [];
  const key = workKey(main), now = S.work, done = S.done.get(key);
  const say = (text, bad) => el('span', { class: `vw-note${bad ? ' bad' : ''}`, role: bad ? 'alert' : 'status' }, text), press = (words, act, title) => el.action({ class: 'vw-toggle', title: title || null, on: { click: act } }, words);
  const row = (...parts) => [el('span', { class: 'vw-work' }, ...parts)];
  if (now?.key === key) return row(say(now.said), now.job ? press('Остановить', ev => { ev.currentTarget.disabled = true; now.project.cancel(now.job).catch(() => {}); }) : null);
  const others = () => enginesOf(done.what).filter(([id]) => id !== done.engine).map(([id, title]) => { const b = press(`Иначе: ${title}`, () => runWork(done.what, id), done.what.params.properties.engine.enum_about?.[id]); b.disabled = Boolean(now); return b; });
  if (done?.error) return row(say(done.error, true), ...others(), press('Закрыть', () => { S.done.delete(key); paintTools(); }));
  if (done && other?.root === 'companion' && other.path === done.made[0].path) {
    return row(
      ...done.made.map((m, i) => el('a', { class: 'vw-toggle', href: `${m.url}&save=${encodeURIComponent(m.title)}`, download: m.title }, i ? `Скачать: ${m.words}` : 'Скачать')),
      done.kept ? say(`В проекте: ${done.kept}`) : press('Оставить в проекте', async ev => {
        ev.currentTarget.disabled = true; done.unkept = '';
        try { done.kept = await done.project.keep(done.job, done.made[0].output, done.made[0].title); } catch (e) { done.unkept = `Не сохранилось: ${e.message}`; }
        paintTools();
      }), ...others(), done.unkept ? say(done.unkept, true) : null);
  }
  const ready = done ? [press('Показать готовое', () => showMade(done), `${done.what.title}: ${done.made[0].title}`)] : [];
  if (other) return ready;
  return [...S.works.list.filter(o => o.inputs[0] === GROUP[main.kind]).map(o => {
    const b = press(o.button, () => runWork(o), o.problem || (now ? `Сначала закончится другая работа: ${now.name}` : o.about));
    b.disabled = Boolean(o.problem || now); b.classList.add('is-work');
    return b;
  }), ...ready];
}
async function runWork(what, engine = enginesOf(what)[0]?.[0]) {
  if (S.work) return;
  const file = S.files[0], key = workKey(file), work = { what, engine, key, name: file.name, said: 'Отдаю в работу…', job: '', error: '', made: [] };
  const here = () => !S.dom.root.hidden && S.files[0] && workKey(S.files[0]) === key;
  S.work = work;
  S.done.delete(key);
  if (S.files[1]) uncompare(); else paintTools();
  const view = S.opening;   // another file asked for since then is what the person wants to see
  try {
    const { projectOf } = await import('./kit/kit.mjs');
    const project = work.project = projectOf(key.split('|')[0], new URLSearchParams());
    const job = await project.start({ operation: what.id, inputs: { [what.inputs[0]]: await project.ref({ root: file.root, path: file.path, title: file.name }) }, params: engine ? { engine } : {}, key: crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}` });
    work.job = job.id;
    const end = await project.watch(job.id, now => { const said = `${what.title}: ${now.progress?.text || 'жду очереди'}`; if (work.said !== said) { work.said = said; if (here()) paintTools(); } });
    if (end.status === 'cancelled') { S.work = null; if (S.files[0]) paintTools(); return; }
    if (end.status !== 'preview') throw new Error(end.error || 'Работа не дошла до конца: запустите её ещё раз');
    const bare = file.name.replace(/\.[^.]+$/, '');
    work.made = what.outputs.map((output, i) => { const words = (what.labels?.[output] || output).split(':')[0], path = end.outputs[output].file; return { ...project.made(end, output, `${bare}-${i ? output : what.id.split('-').pop()}${extOf(path)}`), output, words }; });
  } catch (e) { work.error = e.message; }
  S.work = null;
  S.done.set(key, work);
  if (here() && !work.error && S.opening === view) await showMade(work); else if (S.files[0]) paintTools();
}

// ---- 3D ---------------------------------------------------------------------------------------------
async function modelStage(host) {
  const mod = await import('./viewer3d.js');
  const stage = new mod.Stage3D(host);
  const look = S.look;
  stage.shading = look.shading;
  stage.overlay = look.overlay;
  stage.skeleton = look.skeleton;
  stage.setTurntable(look.turntable);
  let timeLabel = null, slider = null, playBtn = null, turnBtn = null;
  stage.onUserTurn = () => {
    if (!stage.controls.autoRotate) return;
    stage.setTurntable(false);
    look.turntable = false;
    if (turnBtn) turnBtn.setAttribute('aria-pressed', 'false');
  };
  stage.onFrame = () => {
    if (!slider || !stage.clip) return;
    const t = stage.time();
    if (document.activeElement !== slider) slider.value = String(t);
    timeLabel.textContent = `${num(t, 2)} / ${num(stage.duration(), 2)} с`;
  };
  const resource = file => besideOf(file.path, path => fileUrl(S.projectId, file.root, path));
  return {
    async setFile(slot, file) {
      const loaded = await mod.loadModel(fileUrl(S.projectId, file.root, file.path), file.ext, resource(file));
      stage.put(slot, loaded);
      const names = stage.clipNames();
      if (!names.includes(stage.clip)) stage.setClip(names[0] || null);
    },
    setCompare(on) { stage.setCompare(on); stage.frameModels(); },
    tools() {
      const names = stage.clipNames();
      const parts = [
        seg('Вид модели', [['pbr', 'Материалы', 'Как задумано: материалы и текстуры'], ['clay', 'Глина', 'Одна серая глина: видна форма'],
          ['wire', 'Сетка', 'Только рёбра треугольников']], look.shading, id => {
          look.shading = id; stage.shading = id; paintTools();
        }),
        toggle('Каркас поверх', look.overlay, v => { look.overlay = v; stage.overlay = v; }, 'Рёбра поверх материалов'),
        toggle('Кости', look.skeleton, v => { look.skeleton = v; stage.skeleton = v; }, 'Показать скелет'),
      ];
      turnBtn = toggle('Вращение', look.turntable, v => { look.turntable = v; stage.setTurntable(v); }, 'Камера медленно обходит модель');
      parts.push(turnBtn, el.action({ class: 'vw-toggle', on: { click: () => stage.resetView() } }, 'Сбросить вид'));
      if (names.length) {
        const select = el('select', { class: 'vw-select', 'aria-label': 'Клип анимации',
          on: { change: ev => { stage.setClip(ev.target.value); slider.max = String(stage.duration() || 0); } } },
        ...names.map(n => el.option({ value: n }, n)));
        select.value = stage.clip || names[0];
        playBtn = el.action({ class: 'vw-toggle', 'aria-pressed': String(stage.playing),
          on: { click: () => { stage.playing = !stage.playing; playBtn.setAttribute('aria-pressed', String(stage.playing)); playBtn.textContent = stage.playing ? 'Пауза' : 'Играть'; } } },
        stage.playing ? 'Пауза' : 'Играть');
        slider = el.range({ class: 'vw-range', min: '0', max: String(stage.duration() || 0), step: '0.01', value: '0',
          'aria-label': 'Время клипа', on: { input: ev => { stage.playing = false; playBtn.setAttribute('aria-pressed', 'false'); playBtn.textContent = 'Играть'; stage.seek(+ev.target.value); } } });
        timeLabel = el('span', { class: 'vw-time' });
        parts.push(el('div', { class: 'vw-clip' }, select, playBtn, slider, timeLabel));
      } else {
        slider = null;
        parts.push(el('span', { class: 'vw-note' }, 'анимаций нет'));
      }
      if (stage.cell) parts.push(el('span', { class: 'vw-note', title: 'Сетка лежит на нуле высоты, через начало координат' }, `клетка: ${mod.cellLabel(stage.cell)}`));
      return parts;
    },
    dispose() { stage.dispose(); },
  };
}

// ---- pictures -----------------------------------------------------------------------------------
function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('картинка не прочитана браузером'));
    img.src = url;
  });
}

function imageStage(host) {
  const canvas = el('canvas', { class: 'vw-canvas' });
  host.appendChild(canvas);
  const ctx = canvas.getContext('2d');
  const imgs = [null, null];
  let compare = false;
  const view = { zoom: 1, cx: 0, cy: 0, fitted: true };
  let split = 0.5;
  const look = S.look;
  let zoomLabel = null;
  const checker = (() => {
    const c = document.createElement('canvas');
    c.width = c.height = 16;
    const g = c.getContext('2d');
    g.fillStyle = '#1a2e40'; g.fillRect(0, 0, 16, 16);
    g.fillStyle = '#22394e'; g.fillRect(0, 0, 8, 8); g.fillRect(8, 8, 8, 8);
    return ctx.createPattern(c, 'repeat');
  })();
  const content = () => {
    const img = imgs[0];
    if (!img) return { w: 1, h: 1 };
    const k = look.tile ? 3 : 1;
    return { w: img.naturalWidth * k, h: img.naturalHeight * k };
  };
  // The same picture with more or fewer pixels is laid over the first one size to size; of another shape — pixel to pixel.
  const scaleOf = img => { const [a] = imgs, wide = a.naturalWidth / img.naturalWidth; return Math.abs(wide * img.naturalHeight / a.naturalHeight - 1) < .02 ? wide : 1; };
  const side = () => compare && imgs[1] && look.imageMode === 'side';
  const panes = () => {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    return side() ? [{ x: 0, y: 0, w: w / 2 - 1, h }, { x: w / 2 + 1, y: 0, w: w / 2 - 1, h }] : [{ x: 0, y: 0, w, h }];
  };
  function fit() {
    const { w, h } = content();
    const p = panes()[0];
    view.zoom = Math.min(p.w / w, p.h / h) * 0.94;
    view.cx = w / 2;
    view.cy = h / 2;
    view.fitted = true;
    draw();
  }
  function drawImage(img, pane) {
    const { w: cw, h: ch } = content(), k = scaleOf(img);
    ctx.save();
    ctx.translate(pane.x + pane.w / 2, pane.y + pane.h / 2);
    ctx.scale(view.zoom, view.zoom);
    ctx.translate(-view.cx, -view.cy);
    ctx.fillStyle = checker;
    ctx.fillRect(0, 0, cw, ch);
    ctx.scale(k, k);
    ctx.imageSmoothingEnabled = view.zoom * k < 2;
    ctx.imageSmoothingQuality = 'medium';
    if (look.tile) {
      // One repeating pattern, not nine drawImage calls: separate tiles leave hairlines at fractional
      // zoom that look like seams the texture does not have.
      ctx.fillStyle = ctx.createPattern(img, 'repeat');
      ctx.fillRect(0, 0, img.naturalWidth * 3, img.naturalHeight * 3);
    } else {
      ctx.drawImage(img, 0, 0);
    }
    ctx.restore();
  }
  function draw() {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    if (!imgs[0]) return;
    const ps = panes();
    ps.forEach((pane, i) => {
      ctx.save();
      ctx.beginPath();
      ctx.rect(pane.x, pane.y, pane.w, pane.h);
      ctx.clip();
      drawImage(imgs[i] || imgs[0], pane);
      ctx.restore();
    });
    if (compare && imgs[1] && look.imageMode === 'wipe') {
      const x = w * split;
      ctx.save();
      ctx.beginPath();
      ctx.rect(x, 0, w - x, h);
      ctx.clip();
      drawImage(imgs[1], ps[0]);
      ctx.restore();
      ctx.fillStyle = '#e8eff3';
      ctx.fillRect(x - 1, 0, 2, h);
      ctx.beginPath();
      ctx.arc(x, h / 2, 9, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = '#0d151b';
      ctx.font = '12px sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('⇆', x, h / 2 + 1);
    }
    if (side()) {
      ctx.fillStyle = '#56717f';
      ctx.fillRect(w / 2 - 1, 0, 2, h);
    }
    if (zoomLabel) zoomLabel.textContent = `${Math.round(view.zoom * 100)} %`;
  }
  // Wheel zooms around the pointer, drag pans (both halves move together), the wipe line drags.
  canvas.addEventListener('wheel', ev => {
    if (!imgs[0]) return;
    ev.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const pane = panes().find(p => ev.clientX - rect.left >= p.x && ev.clientX - rect.left <= p.x + p.w) || panes()[0];
    const px = ev.clientX - rect.left - (pane.x + pane.w / 2), py = ev.clientY - rect.top - (pane.y + pane.h / 2);
    const before = { x: view.cx + px / view.zoom, y: view.cy + py / view.zoom };
    view.zoom = Math.min(64, Math.max(0.02, view.zoom * Math.exp(-ev.deltaY * 0.0015)));
    view.cx = before.x - px / view.zoom;
    view.cy = before.y - py / view.zoom;
    view.fitted = false;
    draw();
  }, { passive: false });
  let drag = null;
  canvas.addEventListener('pointerdown', ev => {
    const rect = canvas.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const wipe = compare && imgs[1] && look.imageMode === 'wipe' && Math.abs(x - canvas.clientWidth * split) < 14;
    drag = { wipe, x: ev.clientX, y: ev.clientY, cx: view.cx, cy: view.cy };
    canvas.setPointerCapture(ev.pointerId);
  });
  canvas.addEventListener('pointermove', ev => {
    const rect = canvas.getBoundingClientRect();
    if (!drag) {
      const near = compare && imgs[1] && look.imageMode === 'wipe' && Math.abs(ev.clientX - rect.left - canvas.clientWidth * split) < 14;
      canvas.style.cursor = near ? 'ew-resize' : 'grab';
      return;
    }
    if (drag.wipe) split = Math.min(0.98, Math.max(0.02, (ev.clientX - rect.left) / canvas.clientWidth));
    else {
      view.cx = drag.cx - (ev.clientX - drag.x) / view.zoom;
      view.cy = drag.cy - (ev.clientY - drag.y) / view.zoom;
      view.fitted = false;
    }
    draw();
  });
  canvas.addEventListener('pointerup', () => { drag = null; });
  canvas.addEventListener('dblclick', fit);
  const resize = new ResizeObserver(() => (view.fitted ? fit() : draw()));
  resize.observe(host);
  return {
    async setFile(slot, file) {
      imgs[slot] = await loadImage(fileUrl(S.projectId, file.root, file.path));
      if (slot === 0) fit(); else draw();
    },
    setCompare(on) { compare = on; if (!on) imgs[1] = null; fit(); },
    tools() {
      const parts = [];
      if (compare && imgs[1]) {
        parts.push(seg('Как сравнивать', [['side', 'Рядом', 'Две картинки рядом, общий масштаб'], ['wipe', 'Шторка', 'Одна поверх другой, линию можно тянуть']],
          look.imageMode, id => { look.imageMode = id; fit(); paintTools(); paintLabels(); }));
      }
      parts.push(toggle('Плитка 3×3', look.tile, v => { look.tile = v; fit(); }, 'Картинка девять раз встык: видны швы'),
        el.action({ class: 'vw-toggle', on: { click: fit } }, 'Вписать'),
        el.action({ class: 'vw-toggle', title: 'Один пиксель картинки — один пиксель экрана',
          on: { click: () => { view.zoom = 1 / (window.devicePixelRatio || 1); view.fitted = false; draw(); } } }, '1:1'));
      zoomLabel = el('span', { class: 'vw-note' });
      parts.push(zoomLabel, el('span', { class: 'vw-note' }, 'колесо — масштаб, перетаскивание — сдвиг'));
      draw();
      return parts;
    },
    dispose() { resize.disconnect(); },
  };
}

// ---- sound --------------------------------------------------------------------------------------
function audioStage(host) {
  const rows = [null, null];
  let listening = 0, compare = false, frame = 0;
  let playBtn = null, timeLabel = null;
  const box = el('div', { class: 'vw-audio' });
  host.appendChild(box);
  function layout() {
    box.replaceChildren(...rows.filter((r, i) => r && (i === 0 || compare)).map((r, i) => r.node));
    rows.forEach((r, i) => r && r.node.classList.toggle('is-on', i === listening));
  }
  function peaks(row) {
    const w = Math.max(1, Math.round(row.canvas.clientWidth));
    if (row.peaks && row.peaks.w === w) return row.peaks;
    const data = row.buffer.getChannelData(0);
    const per = Math.max(1, Math.floor(data.length / w));
    const lo = new Float32Array(w), hi = new Float32Array(w);
    for (let x = 0; x < w; x++) {
      let a = 1, b = -1;
      for (let i = x * per, end = Math.min(data.length, i + per); i < end; i++) { const v = data[i]; if (v < a) a = v; if (v > b) b = v; }
      lo[x] = a; hi[x] = b;
    }
    row.peaks = { w, lo, hi };
    return row.peaks;
  }
  function drawRow(row, i) {
    const c = row.canvas, g = c.getContext('2d');
    const dpr = window.devicePixelRatio || 1;
    const w = c.clientWidth, h = c.clientHeight;
    if (!w || !h) return;
    if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.fillStyle = '#263640';
    g.fillRect(0, h / 2, w, 1);
    if (!row.buffer) return;
    const p = peaks(row);
    const t = row.audio.currentTime / (row.buffer.duration || 1);
    for (let x = 0; x < p.w; x++) {
      g.fillStyle = x / p.w <= t ? '#f0b24a' : (i === listening ? '#6fd3dc' : '#56717f');
      const y0 = (1 - p.hi[x]) * h / 2, y1 = (1 - p.lo[x]) * h / 2;
      g.fillRect(x, y0, 1, Math.max(1, y1 - y0));
    }
    g.fillStyle = '#e8eff3';
    g.fillRect(Math.round(t * w), 0, 1, h);
  }
  function tick() {
    frame = requestAnimationFrame(tick);
    rows.forEach((r, i) => r && (i === 0 || compare) && drawRow(r, i));
    const cur = rows[listening];
    if (cur && timeLabel) timeLabel.textContent = `${clock(cur.audio.currentTime)} / ${clock(cur.buffer ? cur.buffer.duration : cur.audio.duration)}`;
  }
  tick();
  function listen(i) {
    if (!rows[i] || i === listening) return;
    const from = rows[listening], to = rows[i];
    const playing = from && !from.audio.paused;
    if (from) { to.audio.currentTime = Math.min(from.audio.currentTime, to.audio.duration || from.audio.currentTime); from.audio.pause(); }
    listening = i;
    if (playing) to.audio.play();
    layout();
  }
  return {
    async setFile(slot, file) {
      const url = fileUrl(S.projectId, file.root, file.path);
      const audio = new Audio();
      audio.preload = 'auto';
      audio.src = url;
      audio.addEventListener('ended', () => { if (playBtn) playBtn.textContent = 'Слушать'; });
      const canvas = el('canvas', { class: 'vw-wave', 'aria-label': `Звуковая волна: ${file.name}` });
      const node = el('div', { class: 'vw-audio-row' }, el('div', { class: 'vw-audio-name' }, compare || slot ? `${SIDE[slot]}: ${file.name}` : file.name), canvas);
      const row = { audio, canvas, node, buffer: null, peaks: null };
      canvas.addEventListener('click', ev => {
        if (!row.buffer) return;
        const rect = canvas.getBoundingClientRect();
        const t = (ev.clientX - rect.left) / rect.width * row.buffer.duration;
        listen(slot);
        row.audio.currentTime = t;
      });
      if (rows[slot]) rows[slot].audio.pause();
      rows[slot] = row;
      if (slot === 0) listening = 0;
      layout();
      const res = await fetch(url);
      if (!res.ok) throw new Error(`файл не прочитан (${res.status})`);
      const ctx = new OfflineAudioContext(1, 1, 22050);
      row.buffer = await ctx.decodeAudioData(await res.arrayBuffer());
    },
    setCompare(on) {
      compare = on;
      if (!on) { if (rows[1]) rows[1].audio.pause(); rows[1] = null; if (listening === 1) listening = 0; }
      if (rows[0]) rows[0].node.firstChild.textContent = on ? `${SIDE[0]}: ${S.files[0].name}` : S.files[0].name;
      layout();
    },
    tools() {
      playBtn = el.action({ class: 'vw-toggle', on: { click: () => {
        const cur = rows[listening];
        if (!cur) return;
        if (cur.audio.paused) { cur.audio.play(); playBtn.textContent = 'Пауза'; } else { cur.audio.pause(); playBtn.textContent = 'Слушать'; }
      } } }, rows[listening] && !rows[listening].audio.paused ? 'Пауза' : 'Слушать');
      timeLabel = el('span', { class: 'vw-time' });
      const parts = [playBtn, timeLabel];
      if (compare && rows[1]) parts.push(seg('Что слушать', [[0, 'до'], [1, 'после']], listening, i => { listen(i); paintTools(); }),
        el('span', { class: 'vw-note' }, 'переключение сохраняет место в записи; щелчок по волне — перейти'));
      else parts.push(el('span', { class: 'vw-note' }, 'щелчок по волне — перейти к месту'));
      return parts;
    },
    dispose() { cancelAnimationFrame(frame); rows.forEach(r => r && (r.audio.pause(), r.audio.removeAttribute('src'))); },
  };
}

// ---- video ------------------------------------------------------------------------------------
function videoStage(host) {
  const box = el('div', { class: 'vw-video' });
  host.appendChild(box);
  const vids = [null, null];
  let compare = false;
  const follow = () => {
    const [a, b] = vids;
    if (!a || !b || !compare) return;
    if (Math.abs(b.currentTime - a.currentTime) > 0.12) b.currentTime = a.currentTime;
    if (a.paused !== b.paused) (a.paused ? b.pause() : b.play());
  };
  const layout = () => box.replaceChildren(...vids.filter((v, i) => v && (i === 0 || compare)).map(v => v.parentNode));
  return {
    async setFile(slot, file) {
      const v = el('video', { class: 'vw-vid', preload: 'metadata', controls: slot === 0 ? true : null, muted: slot === 1 ? true : null });
      v.src = fileUrl(S.projectId, file.root, file.path);
      if (slot === 1) v.muted = true;
      else ['play', 'pause', 'seeked', 'timeupdate'].forEach(ev => v.addEventListener(ev, follow));
      el('figure', { class: 'vw-vid-box' }, v, el('figcaption', {}, compare || slot ? `${SIDE[slot]}: ${file.name}` : file.name));
      if (vids[slot]) vids[slot].pause();
      vids[slot] = v;
      layout();
    },
    setCompare(on) { compare = on; if (!on && vids[1]) { vids[1].pause(); vids[1] = null; } layout(); },
    tools() { return [el('span', { class: 'vw-note' }, compare && vids[1] ? 'второе видео идёт следом за первым, без звука' : 'управление — под видео')]; },
    dispose() { vids.forEach(v => v && (v.pause(), v.removeAttribute('src'))); },
  };
}

// ---- text and the rest ------------------------------------------------------------------------
// A Markdown file reads as a page (mdview.js), any other text as it is. The book of documents has the same page with
// editing and earlier versions: one button leads there.
function textStage(host) {
  const pre = el('pre', { class: 'vw-text' }), sheet = el('div', { class: 'vw-page', hidden: true });
  const toc = window.BBMarkdown.folding('vw-toc');
  let shown = null, raw = false, isPage = false;
  host.append(sheet, pre);
  const look = () => { sheet.hidden = !isPage || raw; pre.hidden = !sheet.hidden; toc.node.classList.toggle('is-off', sheet.hidden); };
  let asked = 0;
  function paint(text, file) {
    const drawn = window.BBMarkdown.render(text, { path: file.path, image: path => fileUrl(S.projectId, file.root, path), lost: lostPlace,
      href: (path, anchor) => (window.BBBook && file.root !== 'companion' && window.BBMarkdown.isPage(path) ? window.BBBook.address(S.projectId, file.root, path, anchor) : null),
      open: (path, anchor) => openPlace(file.root, path, { anchor, step: { file: { root: file.root, path: file.path }, top: sheet.scrollTop } }) });
    sheet.replaceChildren(drawn.node);
    toc.fill(window.BBMarkdown.contents(drawn.heads));
  }
  return {
    async setFile(slot, file) {
      const turn = ++asked;
      const whole = file.facts.text && file.facts.text.shown_whole;
      const res = await fetch(fileUrl(S.projectId, file.root, file.path), whole ? {} : { headers: { Range: 'bytes=0-1048575' } });
      if (!res.ok) throw new Error(`файл не прочитан (${res.status})`);
      const text = (await res.text()).replace(/\r\n?/g, '\n');
      if (turn !== asked) return; // another file has been opened meanwhile
      shown = file;
      isPage = window.BBMarkdown.isPage(file.path);
      pre.textContent = text;
      if (isPage) paint(text, file);
      const cut = () => (whole ? '' : el('p', { class: 'vw-note' }, '… показан первый мегабайт файла'));
      pre.append(cut());
      sheet.append(cut());
      sheet.scrollTop = pre.scrollTop = 0;
      look();
    },
    setCompare() {},
    tools() {
      const from = S.trail[S.trail.length - 1];
      const back = from ? el.action({ class: 'vw-toggle vw-back', title: `Назад: ${from.file.path}`, on: { click: goBack } }, `← ${nameOf(from.file.path)}`) : null;
      if (!isPage) return [back, el('span', { class: 'vw-note' }, 'текст только читается')].filter(Boolean);
      return [back, toc.node, toggle('Как в файле', raw, on => { raw = on; look(); }, 'Показать текст файла с его знаками разметки'),
        shown.root === 'companion' || !window.BBBook ? null : el.action({ class: 'vw-toggle', title: 'Там документ можно править и видеть прежние версии',
          on: { click: () => { const f = shown; close(); window.BBBook.open(S.projectId, f.root, f.path); } } }, 'Открыть в документах')].filter(Boolean);
    },
    dispose() {},
  };
}

function otherStage(host) {
  const box = el('div', { class: 'vw-other' });
  host.appendChild(box);
  return {
    async setFile(slot, file) {
      box.replaceChildren(el('p', {}, `«${file.name}» — этот вид файла окно не показывает.`),
        el('p', { class: 'vw-note' }, 'Размер и отпечаток — справа. Открыть его можно в своей программе.'));
    },
    setCompare() {},
    tools() { return []; },
    dispose() {},
  };
}

// ---- entry points -------------------------------------------------------------------------------
/** Open a file, at ``anchor`` of a document, or a folder. ``compare`` (optional) opens a second one as «после». */
async function open({ projectId, projectName, root = 'product', path, anchor, compare, sources } = {}) {
  if (!projectId) return;
  show();
  if (S.projectId !== projectId) S.files = [null, null];
  S.projectId = projectId;
  S.projectName = projectName || '';
  renderRoots(sources);
  S.trail = [];
  paintHead();
  browse(root, path ? dirOf(path.replace(/\/$/, '')) : '');
  if (path) await openPlace(root, path, { anchor, compare });
  else blank();
}

/** Open the window on a folder, with no file yet. */
function browseFolder({ projectId, projectName, root = 'product', dir = '', sources } = {}) {
  return open({ projectId, projectName, root, path: null, sources }).then(() => browse(root, dir));
}

window.BBViewer = { open, browse: browseFolder, close };
window.dispatchEvent(new CustomEvent('bb-viewer-ready'));
