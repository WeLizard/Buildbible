// «Просмотр и оценка»: videos, pictures and recordings of a project with the owner's mark and words on each (V-170). The marks are
// kept by extensions/workbench/review_board.py; which files need him and how they are ordered is decided in rules.mjs.
import { api, bar, button, count, el, icon, inside, link, number, openTool, projectOf, remembered, segmented, setChildren, windowOf } from '/static/kit/kit.mjs';
import { binWindow, lostWords, slipOf } from './bin.mjs';
import { cardOf } from './card.mjs';
import * as R from './rules.mjs';
import { viewerOf } from './viewer.mjs';

const STEP = 24;                 // cards put on the page at once; more come as he scrolls
const EVERY = 20_000, WALK = 6;  // the marks are read anew every 20 s, the folders every sixth time: walking them costs the Studio seconds

const wanted = new URLSearchParams(location.search);
let projects = [], B = null;     // B: the open project
const boards = new Map();        // of the projects opened here: words not kept yet wait there in their cards

// ---- the parts of the page ------------------------------------------------------------------------------------------

const tiles = {};
const tileRow = segmented('Оценка', R.TILES.map(([id, words]) => [id, [el('span', { class: 'rb-tile-word' }, words), tiles[id] = el('b', {})], R.MARKS.find(m => m.id === id)?.sign, words]), 'all', id => { B.tile = id; again(); }, { class: 'is-free rb-tiles' });
const kindRow = segmented('Что смотреть', R.KINDS, 'video', id => { B.kind = id; const { root } = placeNow(); if (root) B.place = `root:${root}`; again(); }, { class: 'rb-kinds' });
const sortRow = segmented('Порядок', [['newest', 'Сначала новые'], ['name', 'По имени']], 'newest', id => { B.sort = id; again(); }, { class: 'rb-sort' });
const placeBox = el.dropdown({ class: 'rb-place', 'aria-label': 'Папка', on: { change: () => { B.place = placeBox.value; go(); } } });
const searchBox = el.search({ class: 'k-input rb-search', placeholder: 'Название, комментарий, папка', 'aria-label': 'Найти', on: { input: () => { B.query = searchBox.value; again(); } } });
const projectBox = el.dropdown({ class: 'rb-project', 'aria-label': 'Проект', hidden: true, on: { change: () => open(projectBox.value) } });
const settingsButton = button('Что показывать', { on: settings }, 'eye');
const binCount = el('b', {}), binButton = button(el('span', { class: 'rb-bin-word' }, 'Корзина'), { class: 'rb-bin-button', on: openBin }, 'trash');
binButton.append(binCount);
const freshButton = button('', { class: 'is-sign', title: 'Обновить', 'aria-label': 'Обновить', hidden: inside(), on: () => load(true) }, 'refresh');
const pickedNow = el('span', { class: 'rb-picked' });
const moreButton = button('Фильтры', { class: 'rb-more-button', 'aria-expanded': 'false', on: () => { const on = panel.classList.toggle('is-open'); moreButton.setAttribute('aria-expanded', String(on)); } }, 'find');
const trouble = el('div', { class: 'rb-trouble', role: 'status' });
const panel = el('section', { class: 'k-panel rb-panel', 'aria-label': 'Отбор', inert: true, 'aria-busy': 'true' },
  el('div', { class: 'rb-row' }, projectBox, el('span', { class: 'rb-hides' }, kindRow), tileRow),
  el('div', { class: 'rb-row is-second' }, moreButton, pickedNow, el('span', { class: 'rb-hides' }, placeBox, searchBox, sortRow, settingsButton), binButton, freshButton));
const grid = el('div', { class: 'rb-grid' }), end = el('div', { class: 'rb-end', 'aria-hidden': 'true' }), empty = el('div', { class: 'rb-empty', role: 'status' }, el('p', {}, 'Читаю файлы проекта…')), undo = el('div', { class: 'rb-undo', role: 'status', hidden: true });
const moved = el.note({ class: 'rb-moved', hidden: true });
document.getElementById('app').append(panel, trouble, moved, empty, grid, end, undo);

const top = bar({ refresh: () => load(true) });

// ---- the open project ------------------------------------------------------------------------------------------------

function boardOf(id) {
  const memory = remembered(`bb-review:${id}`), kept = memory.value, asked = wanted.get('kind');
  const own = {
    attention: new Map(), readIds: new Set(), movements: new Map(),  // files that are judged in «Анимация персонажа»: key → {code, open}
    refresh: () => own === B && load(false),
    async readReplies(replies) {
      const { ids } = await act(own, 'read_replies', { ids: replies.map(n => n.id) });
      for (const id of ids) own.readIds.add(id);
      if (own === B) paint();
    },
    id, project: projectOf(id), about: null, memory,
    kind: [asked, kept.kind].find(k => R.KINDS.some(x => x[0] === k)) || 'video', place: kept.place || 'all', sort: kept.sort === 'name' ? 'name' : 'newest', query: '',
    tile: R.TILES.some(t => t[0] === kept.tile) ? kept.tile : 'all',
    sign: '', asked: new Set(),    // what the marks of the last answer were, for the Studio; the sources asked for last
    walks: {}, signs: {},          // files by the source and the kind: {product: {video: [file…]}}, and what each list was, for the Studio
    verdicts: new Map(), notes: new Map(), info: new Map(), roots: {}, notesError: '', infoError: '', rootsError: '', guideError: '',
    failed: [], cut: [], parts: {},  // sources that did not answer, and those too large to be shown whole
    keptAt: new Map(), binAt: 0, clock: 0,   // marks kept by this page: an answer asked for before them does not take them back
    keep(key, entry) {
      own.keptAt.set(key, own.clock += 1);
      if (!entry.verdict && !(entry.comment || '').trim() && !(entry.previous || []).length && !(entry.remarks || []).length) own.verdicts.delete(key); else own.verdicts.set(key, entry);
    },
    stay: new Set(),               // what stands before him: only his mark or another choice takes it away
    bin: 0, gone: new Map(),       // how much lies in the bin; what went there from this page and has its slip: key → {…file, kind, gone, at}
    order: new Map(),              // the files of the list one after another, on the page or not yet: key → the place it stands in
    cards: new Map(), series: new Map(), opened: new Set(), room: STEP, error: '', reading: true,
    rules: 0,                      // grows when «Что показывать» is kept: files walked by the settings of before are not taken
  };
  return own;
}
/** Cards that are not on the screen any more go, but for those with something not kept yet. */
function letGo(board, used) {
  for (const [key, card] of board.cards) if (!used.has(key)) { card.flush(); if (!card.unsaved()) { card.drop(); board.cards.delete(key); } }
}
const act = (board, action, payload, more = {}) => api('/api/workbench/tools/review-board/action', { method: 'POST', keepalive: true, ...more, body: JSON.stringify({ action, payload: { project_id: board.id, ...payload } }) });

/** The full screen: it goes along the list of the board, and what was marked there leaves the list when he goes on. */
const viewer = viewerOf({ order: () => [...B.order.keys()], cardAt, left: (card, first) => (first === null ? paint() : marked(card, first)) });
function cardAt(key) {
  if (!B.cards.has(key)) { B.room = Math.max(B.room, (B.order.get(key) ?? -1) + STEP); paint(); }
  return B.cards.get(key) || null;
}
function enlarge(card, how) {
  if (viewer.card !== card) for (const other of B.cards.values()) if (other !== card) other.rest();
  viewer.open(card, how);
}

function open(id) {
  viewer.close();
  if (B) letGo(B, new Set());
  setChildren(grid); undo.hidden = true;
  if (!boards.has(id)) boards.set(id, boardOf(id));
  B = boards.get(id);
  panel.removeAttribute('inert');
  panel.removeAttribute('aria-busy');
  Object.assign(B, { query: '', room: STEP, error: '', reading: true });
  B.stay.clear(); B.gone.clear();
  kindRow.set(B.kind); tileRow.set(B.tile); sortRow.set(B.sort); searchBox.value = '';
  paint();
  return load(true);
}

const sources = (board = B) => R.sourcesOf(board.about);
/** The place is «all», «root:<source>» or «dir:<source>:<folder>». */
const placeNow = () => { const [, what, root, folder] = /^(all|root|dir)(?::([^:]+))?(?::(.*))?$/s.exec(B.place) || ['', 'all']; return { what, root, folder: folder || '' }; };
const walkOf = root => R.ofBoard(B.walks[root]?.[B.kind], B);
/** The sources of the chosen place: the common list is made of those that belong to it, one chosen by name need not. */
const placeSources = () => { const { what, root } = placeNow(); return sources().filter(s => (what === 'all' ? !R.isApart(s, B) : s.id === root)); };
const placeThere = () => { const { what, root, folder } = placeNow(); return what === 'all' || (sources().some(s => s.id === root) && (what === 'root' || (walkOf(root) || []).some(f => R.folderOf(f.path) === folder))); };

/** All files of the chosen place, before the marks and the search pick among them. */
function filesHere() {
  const { what, root, folder } = placeNow();
  if (what === 'all') return R.withoutCopies(placeSources().flatMap(s => walkOf(s.id) || []), B);
  return (walkOf(root) || []).filter(f => what === 'root' || R.folderOf(f.path) === folder);
}

/** The movements whose files would lie in the chosen place, were they judged here. */
function movedHere() {
  const { what, root, folder } = placeNow(), raw = id => B.walks[id]?.[B.kind] || [];
  return R.movedAway(what === 'all' ? placeSources().flatMap(s => raw(s.id)) : raw(root).filter(f => what === 'root' || R.folderOf(f.path) === folder), B, B.query);
}

/** ``files`` false: only the marks, notes and names are read. The marks and the folders are asked for at once: neither waits for the other. */
async function load(files) {
  const board = B;
  if (!board.id) return;
  try {
    if (!board.about) await (board.begun ||= begin(board).finally(() => { board.begun = null; }));
    if (board !== B) return;
    const { rules } = board, since = board.clock, marks = act(board, 'list_verdicts', { attention: true, movements: Boolean(files), seen: board.sign });
    const [said] = await Promise.all([marks, files && walk(board)]);
    if (board !== B) return;
    takeMarks(board, said, since, rules);
    if (files && !placeThere()) board.place = 'all';
    if (files && placeSources().some(s => !walkOf(s.id) && !board.asked.has(s.id))) await walk(board);  // another place, or sources shown since by another hand
    board.error = '';
    if (board === B && files && rules === board.rules) board.reading = false;
  } catch (e) { board.error = e.message; if (files) board.reading = false; }
  if (board === B) paint();
}

/** What was found last time and the marks of now come in one answer: the first cards stand while the folders are walked. */
async function begin(board) {
  const since = board.clock, said = await act(board, 'open_board', {});
  board.about = said;
  takeMarks(board, said.marks, since, board.rules);
  takeFiles(board, sources(board), said.files, since);
  if (board !== B) return;
  board.reading = !placeSources().every(s => walkOf(s.id)) || !filesHere().length;  // «there is nothing» is said by the walk alone
  paint();
}

/** ``since``: the clock of the page when they were asked for, ``rules`` likewise. */
function takeMarks(board, said, since, rules) {
  if (said.same) return;
  board.sign = said.sign || '';
  for (const id of said.read_replies || []) board.readIds.add(id);
  const verdicts = new Map(Object.entries(said.verdicts || {})), attention = new Map(Object.entries(said.attention || {}));
  for (const [key, at] of board.keptAt) if (at > since) {
    if (board.attention.has(key)) attention.set(key, board.attention.get(key)); else attention.delete(key);
    if (board.verdicts.has(key)) verdicts.set(key, board.verdicts.get(key)); else verdicts.delete(key);
  }
  if (said.movements) board.movements = new Map(Object.entries(said.movements));
  Object.assign(board, { verdicts, attention, notes: new Map(Object.entries(said.agent_comments || {})), info: new Map(Object.entries(said.media_info || {})), roots: rules === board.rules ? said.board_settings?.roots || {} : board.roots, bin: since < board.binAt ? board.bin : said.bin || 0,
    notesError: said.agent_comments_error || '', infoError: said.media_info_error || '', rootsError: said.board_settings_error || '', guideError: said.guide_error || '' });
}

/** The files of the sources of this place, of every kind at once; a source that has not changed is not told anew. */
async function walk(board) {
  const { rules } = board, since = board.clock, asked = placeSources();
  board.asked = new Set(asked.map(s => s.id));
  const { roots } = await act(board, 'list_files', { roots: [...board.asked], seen: board.signs });
  if (rules !== board.rules) return;  // «Что показывать» was changed meanwhile: these may hold what he has just hidden
  takeFiles(board, asked, roots, since);
  board.failed = asked.filter(s => roots[s.id]?.error).map(s => `${s.name || s.id}: ${roots[s.id].error}`);
  board.cut = asked.filter(s => board.parts[s.id]).map(s => s.name || s.id);
}

function takeFiles(board, asked, roots, since) {
  for (const s of asked) {
    const told = roots[s.id];
    if (!told?.files) continue;
    const files = R.filesOf(told.files, s);
    for (const [key, slip] of board.gone) {
      const there = files[slip.kind].some(f => R.keyOf(f) === key);
      if (slip.at > since) files[slip.kind] = files[slip.kind].filter(f => R.keyOf(f) !== key);  // the folders were read before it went
      else if (there) board.gone.delete(key);                                                    // it is there again, by another hand
    }
    board.walks[s.id] = files; board.signs[s.id] = told.sign; board.parts[s.id] = told.part;
  }
}

// ---- painting --------------------------------------------------------------------------------------------------------

/** Another place or kind: what was read before is shown at once and read anew behind it. */
function go() { B.reading = !placeSources().every(s => walkOf(s.id)); again(); load(true); }

/** Another choice of what is shown: from the top of the list. */
function again() {
  B.room = STEP; undo.hidden = true; B.stay.clear(); B.gone.clear();
  B.memory.keep({ kind: B.kind, place: B.place, tile: B.tile, sort: B.sort });
  if (scrollY > panel.offsetTop) scrollTo(0, panel.offsetTop);
  paint();
}

function paint() {
  paintPlaces();
  const here = filesHere(), slips = [...B.gone.values()].filter(f => f.kind === B.kind);
  const busy = file => Boolean(B.cards.get(R.keyOf(file))?.busy());
  const { counts, places, kept } = R.selectionOf([...here, ...slips], B, B, busy);
  const noCounts = B.reading || (B.error && !here.length);
  for (const [id, words] of R.TILES) {
    tiles[id].textContent = noCounts ? '' : number(counts[id], 0);
    tiles[id].parentNode.setAttribute('aria-label', `${words} ${tiles[id].textContent}`.trim());  // on a phone some show the sign alone
  }
  top.chip(noCounts ? '' : count(here.length, 'файл', 'файла', 'файлов'));
  pickedNow.textContent = [R.KINDS.find(k => k[0] === B.kind)[1], B.place === 'all' ? '' : placeBox.selectedOptions[0]?.textContent.trim(), B.query && `«${B.query}»`, B.sort === 'name' && 'по имени'].filter(Boolean).join(', ');
  pickedNow.classList.toggle('is-kind-only', B.place === 'all' && !B.query && B.sort !== 'name');
  binCount.textContent = B.bin ? number(B.bin, 0) : '';
  binButton.title = B.bin ? 'Корзина: вернуть убранное или удалить навсегда' : 'Корзина пуста'; binButton.setAttribute('aria-label', `Корзина: ${B.bin || 'пусто'}`);
  B.stay = kept;
  paintGrid(places, here, busy);
  paintMoved();
  paintTrouble();  // after the cards: it tells of those that are not among them
  const large = viewer.card && B.cards.get(viewer.card.key);
  viewer.check(large?.node.isConnected ? large : null);
}

function paintPlaces() {
  const rows = sources().map(s => ({ id: s.id, name: s.name || s.id, apart: R.isApart(s, B), files: walkOf(s.id) }));
  const sign = JSON.stringify([B.kind, B.place, rows.map(r => [r.id, r.name, r.apart, r.files && R.foldersOf(r.files)])]);
  if (placeBox.dataset.sign === sign) return;
  placeBox.dataset.sign = sign;
  setChildren(placeBox, el.option({ value: 'all' }, 'Все папки'), rows.map(r => el('optgroup', { label: r.apart ? `${r.name} (отдельно от общего списка)` : r.name },
    el.option({ value: `root:${r.id}` }, `${r.name}: целиком${r.files ? ` (${r.files.length})` : ''}`),
    R.foldersOf(r.files || []).filter(d => d.name).map(d => el.option({ value: `dir:${r.id}:${d.name}` }, `${d.words} (${d.count})`)))));
  const { what, folder } = placeNow();
  if (what === 'dir' && ![...placeBox.options].some(o => o.value === B.place)) placeBox.append(el.option({ value: B.place }, folder || 'Без папки'));  // its files are being read
  placeBox.value = B.place;
}

/** Where the recordings of movements are: they are judged on another screen, and he may look for one here. */
function paintMoved() {
  const away = B.reading && !B.movements.size ? [] : movedHere(), [first] = away, named = B.query && away.length <= 4;
  const words = !first ? '' : named ? `${away.map(m => m.code).join(', ')}: записи движения лежат в «Анимации персонажа».`
    : `Записи движений лежат в «Анимации персонажа»: ${count(away.length, 'движение', 'движения', 'движений')}.`;
  moved.hidden = !first;
  if (moved.dataset.words === words + (first?.key || '')) return;
  moved.dataset.words = words + (first?.key || '');
  setChildren(moved, words, first && inside() ? [' ', link(named ? `Открыть ${first.code}` : 'Перейти', () => openTool('motion-studio', B.id, named ? { open: first.key } : {}))] : null);
}

function paintTrouble() {
  const said = [B.error && `Не прочиталось: ${B.error}`, B.rootsError, B.infoError, B.guideError, ...B.failed.map(t => `Файлы не получены. ${t}`)].filter(Boolean);
  const lost = [...boards.values()].flatMap(board => [...board.cards.values()].filter(c => c.failed && !c.node.isConnected).map(card => ({ card, board })));
  setChildren(trouble, said.map(t => el('p', { class: 'k-bad' }, t)),
    lost.map(({ card, board }) => el('p', { class: 'k-bad' }, `${card.lost} «${card.file.name}»: ${card.failed.replace(/\.$/, '')}. `,
      link('Повторить', () => card.again((board.walks[card.file.root]?.[card.kind] || []).find(f => f.path === card.file.path)).then(paint)))),
    B.cut.length ? el('p', { class: 'rb-reason' }, `Файлов очень много, показана часть: ${B.cut.join(', ')}. Выберите нужные папки в «Что показывать».`) : null);
}

function paintGrid(places, here, busy) {
  const board = B, used = new Set();
  let writing = null;
  const shown = places.filter((p, i) => i < board.room || p.files.some(busy));  // new files do not push out the card he writes in
  const cardFor = file => {
    const key = R.keyOf(file);
    if (file.gone) return file.slip ||= slipOf(file.gone.title, file.gone, () => giveBack(board, file.gone));
    let card = board.cards.get(key), draft = null;
    const other = Boolean(card) && card.file.modified !== file.modified;  // another version of the file under the same name
    if (card && (other || card.gone)) {
      draft = card.draft();
      if (draft) draft.why = other ? `Файл изменился. Посмотрите новую версию${card.dirty || draft.remark ? ', написанное сохранится к ней' : ''}` : `Не сохранилось: ${card.failed}`;
      card.drop(); card = null;
    }
    if (!card) {
      card = cardOf(file, { draft, refused: (one, e) => refused(board, one, e), board, kind: board.kind, urlOf: f => `${board.project.url(f.root, f.path)}&v=${Math.round((f.modified || 0) * 1000)}`, act: (...what) => act(board, ...what), enlarge, marked, taken: (...what) => taken(board, ...what), notice: words => { if (board === B) offer(words); }, hide: folder => hide(board, file.root, folder), renamed: moved => board === B && (moved ? load(true) : paint()), known: names });
      board.cards.set(key, card);
      if (draft?.at) writing = [card, draft.at];
    } else card.take(file);
    used.add(key);
    return card;
  };
  const openOf = ({ series, files }) => Boolean(series) && files.length > 1 && board.opened.has(series), seen = p => { const all = openOf(p); return p.files.filter((f, i) => all || i === p.files.length - 1 || busy(f)); };
  board.order = new Map(places.flatMap((p, i) => seen(p).filter(f => !f.gone).map(f => [R.keyOf(f), i])));
  const nodes = shown.map(one => {
    const { series, files } = one, open = openOf(one);
    const toggle = () => { if (!board.opened.delete(series)) board.opened.add(series); paint(); };
    const cards = seen(one).map(cardFor);
    for (const card of cards) card.version(files, open, toggle);
    if (!open) return cards.map(c => c.node);
    let row = board.series.get(series);
    if (!row) { row = el('section', { class: 'rb-series', 'aria-label': series }, el('header', {}, el('h2', {}, series), button('Свернуть', { class: 'is-small', on: () => { board.opened.delete(series); paint(); } })), el('div', { class: 'rb-grid' })); board.series.set(series, row); }
    place(row.lastElementChild, cards.map(c => c.node));
    return row;
  });
  place(grid, nodes.flat());
  letGo(board, used);
  if (writing) { const [{ node }, at] = writing, words = node.querySelector('textarea'); words.focus({ preventScroll: true }); words.setSelectionRange(...at); }
  end.hidden = places.length <= shown.length;
  const nothing = !board.id ? 'Нет подключённых проектов.' : board.error || places.length ? '' : board.reading ? 'Читаю файлы проекта…' : !here.length ? { video: 'Видео здесь нет.', image: 'Картинок здесь нет.', audio: 'Записей здесь нет.' }[board.kind]
    : board.tile === 'waits' && !board.query ? 'Сейчас нет запросов на оценку.'
    : board.tile === 'answers' && !board.query ? 'Нет непрочитанных ответов.' : 'Под этот отбор ничего не подходит.';
  empty.hidden = !nothing || (board.reading && places.length > 0);
  setChildren(empty, el('p', {}, nothing), nothing && !board.reading && here.length ? button('Показать все', { on: () => { board.tile = 'all'; board.query = ''; searchBox.value = ''; tileRow.set('all'); again(); } }) : null);
}

/** Puts the nodes into the place in this order. What stands where it should is not touched: videos go on. The card he writes in is
 *  never moved, the others go round it: a node that is moved loses the cursor, and its film stops. */
function place(host, nodes) {
  const want = new Set(nodes);
  for (const n of [...host.children]) if (!want.has(n)) n.remove();
  const still = host.querySelector(':scope > :is(.is-full, :has(.is-full))') || host.querySelector(':scope > :focus-within');
  nodes.forEach((n, i) => {
    if (n === still) while (host.children[i] !== n) host.append(host.children[i]);
    else if (host.children[i] !== n) host.insertBefore(n, host.children[i] || null);
  });
}

const names = file => {
  const all = [...B.info.values()], of = key => [...new Set(all.map(x => x[key]).filter(Boolean))].sort(R.natural), folder = R.folderOf(file.path);
  const beside = Object.values(B.walks[file.root] || {}).flat().filter(f => R.folderOf(f.path) === folder && R.keyOf(f) !== R.keyOf(file)).sort((a, b) => R.natural(a.name, b.name)).slice(0, 300);
  return { generators: of('generator'), series: of('series'), beside };
};

/** A mark is kept. The card leaves a list it no longer belongs to; since it is out of sight then, the mark can be taken back here. */
function marked(card, before) {
  const key = R.keyOf(card.file);
  if (B.cards.get(key) !== card) { paint(); return; }
  if (viewer.card === card) { if (before !== null) viewer.marked(before); paint(); return; }  // it leaves the list when he goes on
  if (before !== null) B.stay.delete(key);
  paint();
  if (before === null || B.cards.has(key)) return;
  const board = B, current = R.markOf(card.file, board), now = current.verdict;
  if (current.protected) { offer(`${R.titleOf(card.file, board)} — ${R.markWords(now).toLowerCase()}`); return; }
  offer(`${R.titleOf(card.file, board)}: ${R.markWords(now).toLowerCase()}`, async () => { await card.save(before); if (board === B) paint(); });
}
/** What was just done and can be taken back; it goes away by itself. Without ``back`` it is only said. */
function offer(words, back = null) {
  const said = el('span', {}, words), leave = () => { clearTimeout(offer.timer); offer.timer = setTimeout(() => { undo.hidden = true; }, 8000); };
  const again = back && link('Вернуть', async () => {
    again.disabled = true; clearTimeout(offer.timer);        // a second press while it is on its way would ask for it twice
    try { await back(); if (said.isConnected) undo.hidden = true; } catch (e) { again.disabled = false; said.textContent = `Не вернулось: ${e.message}`; if (said.isConnected) leave(); }
  });
  setChildren(undo, said, again);
  undo.hidden = false; leave();
}
/** Stays until he has read it. */
function warn(words) {
  clearTimeout(offer.timer);
  setChildren(undo, el('span', { class: 'is-long' }, words), link('Понятно', () => { undo.hidden = true; }));
  undo.hidden = false;
}

/** Not kept. When it was the Studio that refused, the file is another one now: the folders are read anew and its card is made. */
function refused(board, card, error) {
  const key = R.keyOf(card.file);
  if (!board.cards.has(key)) board.cards.set(key, card);  // «Вернуть» is said of a card that has left already
  paintTrouble();
  if (error.status === 422 && board === B && board.cards.get(key) === card) load(true);
}

// ---- the bin --------------------------------------------------------------------------------------------------------------

const binned = (board, bin) => { board.bin = bin; board.binAt = board.clock += 1; };

/** A card went to the bin, or one tab of it. */
function taken(board, card, item, bin, tab) {
  binned(board, bin);
  const { file } = card, key = R.keyOf(file), walk = board.walks[file.root];
  delete board.signs[file.root];
  if (tab) {
    if (walk) walk[card.kind] = walk[card.kind].map(f => (R.keyOf(f) === key ? file : f));
    if (board !== B) return;
    paint(); load(true);
    offer(`${item.title}: в корзине`, () => giveBack(board, item));
    return;
  }
  const at = document.activeElement, elsewhere = !card.node.contains(at) && at?.closest('input, textarea, select, dialog');  // he writes there already
  const next = viewer.card === card ? viewer.after() : null;
  const seen = board === B && card.node.isConnected;   // while it was on its way he may have chosen something else to look at
  if (walk) walk[card.kind] = walk[card.kind].filter(f => R.keyOf(f) !== key);
  if (seen) { board.gone.set(key, { ...file, kind: card.kind, gone: item, at: board.clock }); board.stay.add(key); }
  if (board.cards.get(key) === card) board.cards.delete(key);
  if (next) viewer.go(next);
  if (viewer.card === card) viewer.close();
  card.drop();
  if (board !== B) return;
  paint(); load(true);   // its copy taken into work is not shown in its stead: the Studio knows which one that is
  if (!seen || viewer.card) offer(`${item.title}: в корзине`, () => giveBack(board, item));
  else if (!elsewhere) board.gone.get(key)?.slip?.undo.focus({ preventScroll: true });
}

/** Out of the bin. Its card is made at once; what else came back with it is read from the folders. ``say``: of what was lost. */
async function giveBack(board, item, say = warn) {
  const back = await act(board, 'return_file', { id: item.id }), lost = lostWords(back.item);
  binned(board, back.bin);
  const key = `${item.source}:${item.path}`, slip = board.gone.get(key);
  delete board.signs[item.source];
  if (slip) {
    const { gone, slip: node, at, kind, ...file } = slip;
    board.gone.delete(key);
    if (!back.item.missing?.includes(item.path)) board.walks[file.root]?.[kind].push(file);
  }
  if (board === B && wanted.get('view') !== 'owner-bin') { paint(); load(true); }
  if (lost) say(lost);
}

function openBin() {
  const board = B;
  const standalone = wanted.get('view') === 'owner-bin';
  const ask = (action, data) => act(board, action, data, { keepalive: false });
  binWindow({
    projectName: board.about?.name || projectBox.selectedOptions[0]?.textContent || board.id,
    close: () => {
      if (standalone && parent !== window) parent.postMessage({ type: 'bb:close-owner-bin' }, location.origin);
      else if (standalone) { document.body.classList.remove('rb-owner-bin-only'); open(board.id); }
    },
    plan: data => ask('plan_bin', data),
    apply: async data => {
      const result = await ask('apply_bin_plan', data);
      binned(board, result.bin);
      if (!standalone && board === B) await load(true);
      return result;
    },
    urlForKey: key => board.project.url(key.split(':', 1)[0], key.slice(key.indexOf(':') + 1)),
    list: () => ask('list_bin', {}), urlOf: path => board.project.url('companion', path),
    back: async item => { let lost = ''; await giveBack(board, item, words => { lost = words; }); return lost; },
    burn: async items => {
      binned(board, (await ask('burn_files', { ids: items.map(i => i.id), confirm_permanent: true })).bin);
      const gone = new Set(items.map(i => i.id));
      for (const [key, slip] of board.gone) if (gone.has(slip.gone.id)) board.gone.delete(key);
      if (!standalone && board === B) paint();
    } });
}

// ---- «Что показывать» ---------------------------------------------------------------------------------------------------

/** The settings as the Studio holds them now: an agent or another window may have changed them since. */
async function rootsNow(board) {
  const said = await act(board, 'list_verdicts', {});
  if (said.board_settings_error) throw new Error(said.board_settings_error);
  return said.board_settings?.roots || {};
}
async function keepRoots(board, roots) {
  board.roots = (await act(board, 'set_board_settings', { roots })).board_settings?.roots || {};
  board.rules += 1; board.walks = {}; board.signs = {};
  if (board === B) { B.reading = true; paint(); await load(true); }  // the place stays; ``load`` leaves it when it is hidden
}
async function hide(board, root, folder) {
  try {
    const roots = await rootsNow(board), had = roots[root] || { under: [...R.foldersByItself(root)], skip: [] };
    await keepRoots(board, { ...roots, [root]: { ...had, skip: [...new Set([...(had.skip || []), folder])] } });
  } catch (e) { board.error = e.message; if (board === B) paint(); }
}

function settings() {
  const board = B, said = el.note({ role: 'status' });
  const rows = sources().map(source => {
    const cfg = R.settingsOf(source.id, board), name = source.name || source.id;
    const shown = el.check({ checked: !R.isApart(source, board) });
    const area = (label, value, blank) => el.textArea({ class: 'rb-folders', rows: 2, 'aria-label': `${label}: ${name}`, placeholder: blank, value: (value || []).join('\n') });
    const under = area('Только папки', cfg.under, 'весь источник'), skip = area('Не показывать папки', cfg.skip, 'ничего не скрыто');
    return { source, shown, under, skip, node: el('fieldset', { class: 'rb-source' }, el('legend', {}, name), el.toggle({}, shown, 'В общем списке'),
      el.field('Только эти папки, по одной в строке', under), el.field('Не показывать папки', skip)) };
  });
  const keep = button('Сохранить', { class: 'is-yes', on: async () => {
    keep.disabled = true; said.className = 'k-note'; said.textContent = 'Сохраняю…';
    try {
      const roots = R.rootsAfter(await rootsNow(board), rows.map(r => ({ source: r.source, shown: r.shown.checked, under: R.linesOf(r.under.value), skip: R.linesOf(r.skip.value) })));
      await keepRoots(board, roots);
      dialog.close();
    } catch (e) { keep.disabled = false; said.className = 'k-bad'; said.textContent = e.message; }
  } }, 'tick');
  const dialog = windowOf('Что показывать', [el('div', { class: 'rb-sources' }, rows.map(r => r.node)), el.actions(said, keep)]);
}

// ---- the keyboard ---------------------------------------------------------------------------------------------------------

// The keys belong to the card under the pointer, or to the one the keyboard went to last.
let pointer = null;
document.addEventListener('pointermove', ev => { pointer = { x: ev.clientX, y: ev.clientY }; });
document.documentElement.addEventListener('pointerleave', () => { pointer = null; });
const cardOfNode = node => { const key = node?.closest?.('.rb-card')?.dataset.key; return key ? B?.cards.get(key) : null; };
document.addEventListener('keydown', ev => {
  if (ev.key === 'Tab') { pointer = null; return; }
  const at = ev.target, large = viewer.card;
  if (ev.key === 'Escape' && large && !document.querySelector('dialog[open]')) { if (large.talk.armed) large.talk.disarm(); else viewer.close(); ev.preventDefault(); return; }
  if (ev.ctrlKey || ev.metaKey || ev.altKey || ev.defaultPrevented || at.closest?.('textarea, select, dialog, input:not([type="range"])')) return;
  const under = pointer && (large || cardOfNode(document.elementFromPoint(pointer.x, pointer.y)));
  const card = large || under || cardOfNode(document.activeElement);
  if (!card) return;
  const mark = R.MARKS.find(m => m.key === ev.key), frame = { ArrowLeft: -1, ArrowRight: 1 }[ev.key], next = large && { ArrowUp: -1, ArrowDown: 1 }[ev.key], edge = large && { KeyI: 0, KeyO: 1 }[ev.code];
  if (next) viewer.step(next);
  else if (ev.code === 'KeyM' || ev.code === 'KeyF') { if (!ev.repeat) enlarge(card, ev.code === 'KeyM' ? { point: true } : {}); }  // by the place of the key: the letters are Russian
  else if (Number.isInteger(edge) && card.player?.edge) card.player.edge(edge);
  else if (mark && !ev.repeat) card.press(mark.id);
  else if (ev.key === 'Delete') { if (!ev.repeat && !large?.talk.erase()) card.away(); }  // while he points at a place, or has a remark open, it is of that and not of the file
  else if (ev.key === ' ' && card.player && (under || !at.closest?.('button, summary, a'))) { if (!ev.repeat) card.player.toggle(); }  // under his hand it is the card's, whatever was clicked before
  else if (frame && card.player) card.player.step(frame);
  else return;
  ev.preventDefault();
});
addEventListener('pagehide', () => { for (const board of boards.values()) for (const card of board.cards.values()) card.leave(); });

// ---- the start ------------------------------------------------------------------------------------------------------------

new IntersectionObserver(entries => { if (B && entries.some(e => e.isIntersecting)) { B.room += STEP; paint(); } }, { rootMargin: '1200px 0px' }).observe(end);

try {
  const asked = wanted.get('project') || '', idOf = p => String(p.id || p.project_id || ''), binOnly = wanted.get('view') === 'owner-bin';
  projectBox.hidden = Boolean(asked);
  // the project is named already: its files do not wait for the list of all projects, and inside the Studio nobody sees that list
  const ahead = asked && !binOnly ? open(asked) : null;
  if (ahead) await B.begun?.catch(() => {});  // what went wrong the page says itself
  const all = ahead && inside() ? [{ id: asked }] : await api('/api/connected');
  projects = Array.isArray(all) ? all : [];
  const first = projects.some(p => idOf(p) === asked) ? asked : projects[0] ? idOf(projects[0]) : '';
  // inside the Studio the project is chosen by the Studio itself
  setChildren(projectBox, projects.map(p => el.option({ value: idOf(p) }, p.name || p.title || idOf(p))));
  projectBox.hidden = inside() && Boolean(asked); projectBox.value = first;
  if (binOnly) {
    document.body.classList.add('rb-owner-bin-only');
    if (asked && asked === first) {
      B = boardOf(asked);
      openBin();
    } else {
      const choose = el.dropdown({ 'aria-label': 'Выберите проект' },
        el.option({ value: '' }, 'Выберите проект'), ...Array.from(projectBox.options, option => option.cloneNode(true)));
      const picker = windowOf('Корзина проекта', [
        asked ? el('p', { class: 'k-bad' }, 'Этот проект больше не подключён.') : null,
        projects.length ? choose : el('p', {}, 'Сначала подключите проект в Студии.'),
      ], { class: 'rb-bin', shut: () => {
        if (!choose.value) { parent.postMessage({ type: 'bb:close-owner-bin' }, location.origin); return; }
        projectBox.value = choose.value;
        B = boardOf(choose.value);
        openBin();
      } });
      choose.addEventListener('change', () => { if (choose.value) picker.close(); });
    }
  } else {
    await (ahead && first === asked ? ahead : open(first));
    let ticks = 0;
    setInterval(() => { if (document.visibilityState === 'visible') { ticks += 1; load(ticks % WALK === 0); } }, EVERY);
  }
} catch (e) { setChildren(empty, el('p', { class: 'k-bad' }, `Не удалось открыть «Просмотр и оценка»: ${e.message}`)); }
