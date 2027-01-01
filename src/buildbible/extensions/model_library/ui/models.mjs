// «Модели»: every model of the project on one shelf (extensions/workbench/models.py). Above — where they lie, the groups and the states;
// on the left — the cards, on the right — the one that is looked at. The project is only read.
import { bar, button, el, fromStudio, icon, inside, link, openThing, projectOf, redraw, remembered, saveToThing, segmented, setChildren } from '/static/kit/kit.mjs';
import { pageTakes } from '/static/kit/work.mjs';
import { inspectorOf } from './inspector.mjs';
import { expectModelSha } from '/static/kit/model.mjs';
import { pictureMaker } from './pictures.mjs';
import * as R from './rules.mjs';

const TOOL = 'models', PORTION = 60, NARROW = matchMedia('(max-width: 860px)'), HERE = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
const asked = new URLSearchParams(location.search), id = asked.get('project') || '', project = projectOf(id), kept = remembered(`bb-models:${project.scope}`);
const packageRequest = asked.get('card') && asked.get('sha256') ? { card: asked.get('card'), resource_id: project.resourceId || undefined, path: asked.get('open') || '', sha256: asked.get('sha256'), role: asked.get('role') || '', resource_kind: asked.get('resource_kind') || '' } : null;
// ``path`` — the file the chosen card was found by: a card is called after its folder, and what is read of the project may put its files together anew
const S = { root: 'product', group: '', state: '', query: '', key: '', path: '', ...kept.value, data: null, marks: null, shown: [], drawn: 0, turn: 0, stood: 0, wanted: '' };
const keep = () => kept.keep({ root: S.root, group: S.group, state: S.state, query: S.query, key: S.key, path: S.path });
{ const [, root, path] = /^(product|companion):(.+)$/.exec(asked.get('open') || '') || []; if (path) Object.assign(S, { root, wanted: path, key: '', path: '', group: '', state: '', query: '' }); }

// ---- the parts that stand still ----
const place = segmented('Где искать', [['product', 'Файлы проекта', null, 'Папка самого проекта'], ['companion', 'Хранит BuildBible', null, 'Взятое в работу, сделанное инструментами и файлы вещей']], S.root, root => { place.set(root); Object.assign(S, { root, group: '', state: '', key: '', path: '', data: null }); keep(); empty.textContent = 'Ищу модели…'; empty.hidden = false; body.hidden = tiles.hidden = states.hidden = true; load(); });
const search = el.search({ class: 'k-input', placeholder: 'Имя, вещь, папка', 'aria-label': 'Найти модель', value: S.query, on: { input: () => { S.query = search.value; keep(); paintList(); } } });
const count = el('span', { class: 'ml-count', role: 'status' }), pick = el.file({ accept: [...R.OPENS, '.blend'].join(','), multiple: true, hidden: true, on: { change: () => { bring([...pick.files]); pick.value = ''; } } });
const tiles = el('div', { class: 'ml-tiles', role: 'group', 'aria-label': 'Чьи модели' }), states = el('div', { class: 'ml-states', role: 'group', 'aria-label': 'Какие из них' }), said = el('div', { class: 'ml-said', hidden: true });
const top = el('section', { class: 'k-panel ml-top', 'aria-label': 'Отбор' }, el('div', { class: 'ml-line' }, place, search, count, inside() ? button('Принести модель', { title: 'Файл с компьютера ляжет в карточку вещи. Его можно и перетащить сюда', on: () => pick.click() }, 'plus') : null, pick), tiles, states, said);
const grid = el('ul', { class: 'ml-grid', 'aria-label': 'Модели' }), end = el('div', { class: 'ml-end' }), list = el('div', { class: 'ml-list' }, grid, end);
const maker = pictureMaker(project, TOOL, () => S.root);
const marks = new Map();   // item_key -> review-board verdict entry
const getMark = key => marks.get(key) || null;
function onMark(key, entry) {
  if (entry && (entry.verdict || entry.comment || entry.remarks?.length)) marks.set(key, entry);
  else marks.delete(key);
  const card = R.whereIs(S.data, key.replace(/^(product|companion):/, ''))?.card;
  const node = card && cardAt(card.key);
  if (card && node) paintCardMarks(node, card);
}
const look = inspectorOf(project, { opened: maker.after, toCard: (sources, text) => saveToThing(id, sources, text), back, getMark, marksRead: () => S.marks, onMark });
const body = el('div', { class: 'ml-body', hidden: true }, list, look.node), empty = el('p', { class: 'ml-empty' }, 'Ищу модели…'), app = document.getElementById('app');
setChildren(app, top, body, empty);
bar({ refresh: load });

const told = { read: '', done: null };
function paintSaid() {
  const d = S.data, all = [
    told.read && ['k-bad', told.read, button('Прочитать снова', { class: 'is-small', on: load })],
    told.done && ['k-note', told.done, button('Понятно', { class: 'is-small', on: () => { told.done = null; paintSaid(); search.focus(); } })],
    d?.problem && ['k-note', `Чьи это модели и что в них лежит, узнать не вышло: ${d.problem}`],
    d?.truncated && ['k-note', 'Проект очень большой: показана часть моделей.'],
    (d?.reading || d?.later && !d.last) && ['k-note', 'Читаю файлы: вещи, версии и движения ещё уточняются…'],
  ].filter(Boolean);
  said.hidden = !all.length;
  redraw(said, () => setChildren(said, all.map(([look_, words, act]) => el('p', { class: look_, role: look_ === 'k-bad' ? 'alert' : 'status' }, words, ' ', act || null))));
}

// ---- the filters ----
function paintFilters() {
  const { group } = asking();
  const tile = ([ident, words, n, sign]) => el.action({ class: 'ml-tile', 'data-id': ident || 'all', title: words, 'aria-pressed': String(ident === group), on: () => { S.group = ident; if (S.state && !R.statesOf(S.data, S.group).some(s => s[0] === S.state)) S.state = ''; keep(); paintFilters(); paintList(); } }, icon(sign, 15), el('span', {}, words), el('b', {}, n.toLocaleString('ru-RU')));
  redraw(tiles, () => setChildren(tiles, R.groupsOf(S.data).map(tile)));
  const all = R.statesOf(S.data, group, S.state);
  states.hidden = !all.length; tiles.hidden = S.data.groups.length < 2;
  redraw(states, () => setChildren(states, all.map(([ident, words, n, hint]) => el.action({ class: 'ml-state', 'data-id': ident, title: hint, 'aria-pressed': String(ident === S.state), on: () => { S.state = ident === S.state ? '' : ident; keep(); paintFilters(); paintList(); } }, words, ' ', el('b', {}, n.toLocaleString('ru-RU'))))));
}

// ---- the cards ----
const seen = new IntersectionObserver(rows => {
  if (!HERE) return;   // pictures are taken where the files lie: over the network every model would have to come whole
  for (const { target, isIntersecting } of rows) {
    const card = R.findCard(S.data, target.dataset.id), file = card && R.pictureOf(card);
    if (!file) continue;
    if (isIntersecting) maker.want(file, taken); else maker.drop(file);
  }
}, { rootMargin: '120px' });
/** A picture has come. The list may have been read anew meanwhile: the card and its file are looked up again. */
function taken(pic) {
  const card = S.data?.cards.find(c => R.pictureOf(c)?.pic === pic), node = card && cardAt(card.key);
  if (!card) return;
  R.pictureOf(card).has = true;
  if (node) face(node.querySelector('.ml-pic'), card);
}
const more = new IntersectionObserver(rows => { if (rows.some(r => r.isIntersecting)) grow(); }, { rootMargin: '900px' });
more.observe(end);

/** What stands for the model until its own picture is taken: the picture of its thing, else a sign. */
function face(spot, card) {
  const file = R.pictureOf(card), own = file?.has && project.url('companion', `models/pictures/${file.pic}`), cover = !own && card.cover && (card.cover.startsWith('companion:') ? project.url('companion', card.cover.slice(10), '&small=320') : project.url('product', card.cover, '&small=320'));
  const src = own || cover, sign = () => icon(card.group === 'clips' ? 'walk' : 'cube', 38);
  setChildren(spot, src ? el('img', { src, alt: '', loading: 'lazy', decoding: 'async', class: cover ? 'is-cover' : null, on: { error: ev => ev.target.replaceWith(sign()) } }) : sign());
}
function cardMarkBadge(card) {
  const files = card.versions?.[0]?.files || [];
  let best = null;
  for (const f of files) {
    const m = marks.get(`${S.root}:${f.path}`);
    if (!m) continue;
    if (m.verdict === 'rework') { best = m; break; }
    if (!best || (!best.verdict && m.verdict)) best = m;
  }
  if (!best) return null;
  const spec = { rework: ['на доработке', 'warm', 'warn'], like: ['принято', 'good', 'tick'], dislike: ['отклонено', 'bad', 'close'] }[best.verdict]
    || (best.comment ? ['комментарий', 'new', ''] : null);
  if (!spec) return null;
  return el('span', { class: 'ml-badge is-mark', 'data-look': spec[1], title: best.comment || spec[0] }, spec[2] ? icon(spec[2], 12) : null, spec[0]);
}
function paintCardMarks(node, card) {
  const box = node.querySelector('.ml-badges');
  if (!box) return;
  box.querySelector('.is-mark')?.remove();
  const badge = cardMarkBadge(card);
  if (badge) box.prepend(badge);
}
function cardOf(card) {
  const [owner, about, n] = R.linesOf(card), number = R.numberOf(card.versions[0]), spot = el('span', { class: 'ml-pic' });
  face(spot, card);
  const node = el.action({ class: 'ml-card', 'data-id': card.key, 'aria-current': card.key === S.key ? 'true' : null, title: card.path, on: () => choose(card.key) }, spot,
    el('span', { class: 'ml-words' }, el('b', {}, card.name), el('span', { class: 'ml-badges' }, cardMarkBadge(card), number ? el('span', { class: 'ml-badge' }, number) : null, R.badgesOf(card).map(([words, tone, sign, hint]) => el('span', { class: 'ml-badge', 'data-look': tone || null, title: hint }, sign ? icon(sign, 12) : null, words)), card.clips ? el('span', { class: 'ml-badge', title: 'Движений внутри файла' }, icon('walk', 12), String(card.clips)) : null),
      el('small', {}, owner), el('small', { class: 'ml-about' }, el('span', {}, about), n ? el('span', { class: 'ml-versions' }, n) : null)));
  seen.observe(node);
  return el('li', {}, node);
}
const cardAt = key => [...grid.querySelectorAll('.ml-card')].find(c => c.dataset.id === key);
function grow() {
  if (!S.data || S.drawn >= S.shown.length) return;
  grid.append(...S.shown.slice(S.drawn, S.drawn += PORTION).map(cardOf));
  more.unobserve(end); more.observe(end);   // it is told again if the end is still in sight
}
/** What is asked for now. A group chosen earlier may come only with the cards of things: until then everything is shown. */
const asking = () => ({ ...S, group: S.data.groups.some(g => g.id === S.group) ? S.group : '' });
/** ``same``: the list has only been read anew, and as much of it is drawn as was. */
function paintList(same = false) {
  if (!S.data) return; // the first shelf response will apply the query already typed
  S.shown = R.shownOf(S.data, asking());
  const drawn = same ? Math.max(S.drawn, PORTION) : PORTION, all = S.data.cards.length;
  count.textContent = R.countWords(S.shown.length, all);
  for (const c of grid.querySelectorAll('.ml-card')) seen.unobserve(c);
  maker.forget();   // the cards in sight ask again
  redraw(grid, () => setChildren(grid, S.shown.slice(0, drawn).map(cardOf), S.shown.length ? null : el('li', { class: 'ml-empty' }, ...(all
    ? ['Под этот отбор ничего не подходит. ', button('Показать все модели', { class: 'is-small', on: () => { S.group = S.state = S.query = search.value = ''; keep(); paintFilters(); paintList(); search.focus(); } })]
    : [S.root === 'product' ? 'Моделей в проекте пока нет. Подходят GLB, glTF, FBX, OBJ и BLEND.' : 'BuildBible пока не хранит моделей этого проекта: они появятся, когда инструмент сделает модель или файл ляжет в карточку вещи.']))));
  S.drawn = Math.min(drawn, S.shown.length);
  more.unobserve(end); more.observe(end);
}

// ---- the one that is looked at ----
const opened = () => app.hasAttribute('data-open');
function choose(key, path = '') {
  S.key = key; S.path = path || R.findCard(S.data, key)?.path || ''; keep();
  for (const c of grid.querySelectorAll('.ml-card')) { if (c.dataset.id === key) c.setAttribute('aria-current', 'true'); else c.removeAttribute('aria-current'); }
  if (!opened()) { S.stood = scrollY; app.toggleAttribute('data-open', true); if (NARROW.matches) { scrollTo(0, 0); look.focus(); } }
  paintLook(path);
}
function back() { app.toggleAttribute('data-open', false); scrollTo(0, S.stood); cardAt(S.key)?.focus({ preventScroll: true }); }
function paintLook(path = '') {
  if (NARROW.matches && !opened()) return;   // on a narrow screen a model is opened by the person: it takes the place of the list
  look.show(R.findCard(S.data, S.key), S.root, path);
}
NARROW.addEventListener('change', () => { if (S.data) paintLook(); });
grid.addEventListener('keydown', ev => {
  const now = ev.target.closest('.ml-card'), step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: 0, ArrowUp: 0 }[ev.key];
  if (!now || step === undefined) return;
  ev.preventDefault();
  const all = [...grid.querySelectorAll('.ml-card')], row = getComputedStyle(grid).gridTemplateColumns.split(' ').length, to = all[all.indexOf(now) + (step || (ev.key === 'ArrowDown' ? row : -row))];
  if (!to) return;
  to.focus(); if (!NARROW.matches) choose(to.dataset.id);
});

// ---- a file of this computer goes into the card of a thing ----
function bring(files) { if (files.length) saveToThing(id, [], '', { files: files.map(file => ({ file, role: '' })) }); }
if (inside()) {
  pageTakes(f => [...R.OPENS, '.blend'].includes(R.extOf(f.name)), (_, all) => bring(all));
  fromStudio({ 'bb-saved-to-thing': ({ result }) => { if (!result) return; told.done = ['В карточке: ', link(`${result.name}, версия ${result.version}`, () => openThing(id, result.thing))]; paintSaid(); load(); } });
}

// ---- reading ----
/** ``data.last``: the shelf as it was last time, shown until it is read. ``same``: it has been read, and the cards on the screen are right. */
function take(data, same = false) {
  // Whose the files are is not known yet, and the list on the screen knows it: his group and his card would go away and come back.
  if (R.poorer(data, S.data) && !R.whereIs(data, S.wanted)) { S.data.reading = true; paintSaid(); return; }
  const first = !S.data;
  if (packageRequest) {
    const card = R.whereIs(data, S.wanted)?.card;
    const cards = card ? [card] : [];
    data = { ...data, cards, groups: [], files: cards.length };
    place.hidden = true;
  }
  S.data = data; told.read = '';
  let path = '';   // the file the page was opened for
  if (packageRequest) {
    const exact = R.whereIs(data, S.wanted);
    if (!exact || (exact.card.key !== packageRequest.card && exact.card.thing?.id !== packageRequest.card)) {
      body.hidden = true; empty.hidden = false;
      empty.textContent = 'Принятая модель не найдена в точной версии вещи. Обновите карточку и откройте файл снова.';
      return;
    }
  }
  if (S.wanted) { if (R.whereIs(data, S.wanted)) S.path = path = S.wanted; else if (!data.later) told.read = `Файла ${R.nameOf(S.wanted)} на полке нет: его убрали или переименовали.`; if (path || !data.later) S.wanted = ''; }
  if (!data.later && !data.groups.some(g => g.id === S.group)) S.group = '';
  const found = S.path && R.whereIs(data, S.path)?.card || R.findCard(data, S.key), card = found || R.shownOf(data, asking())[0] || data.cards[0];
  S.key = card?.key || '';
  if (!data.later || found) S.path ||= card?.path || '';
  if (!found && !data.later) { S.path = card?.path || ''; if (NARROW.matches && opened()) back(); }
  empty.hidden = true; body.hidden = false;
  if (!same) { paintFilters(); paintList(!first); }
  paintSaid(); paintLook(path);
  if (path && NARROW.matches && !opened()) choose(S.key, path);
}
async function loadMarks() {
  if (!id) return;
  try {
    const got = await project.act('review-board', 'list_verdicts', { project_id: id, only: 'marks' });
    marks.clear();
    for (const [key, entry] of Object.entries(got?.verdicts || {})) {
      if (entry && (entry.verdict || entry.comment || entry.remarks?.length)) marks.set(key, entry);
    }
    for (const node of S.data ? grid.querySelectorAll('.ml-card') : []) {
      const card = R.findCard(S.data, node.dataset.id);
      if (card) paintCardMarks(node, card);
    }
    look.refreshReview();
  } catch { /* shelf still works without review-board */ }
}
async function load() {
  if (!id) { empty.textContent = 'Откройте проект: здесь стоят модели открытого проекта.'; return; }
  if (project.thing && !packageRequest) {
    top.hidden = body.hidden = true;
    setChildren(empty, 'В карточке пока нет принятой модели GLB. ',
      button('Принести модель', { on: () => pick.click() }),
      button('Открыть карточку', { on: () => openThing(id, project.thing) }));
    return;
  }
  const mine = S.turn += 1;
  try {
    S.marks = loadMarks();
    if (!S.data && !packageRequest) {   // nothing is on the screen yet
      await project.lately(TOOL, 'shelf', { root: S.root }, (data, { last, same }) => { if (mine === S.turn) take(last ? { ...data, last, later: true } : data, same); });
      if (mine === S.turn && S.data.later) setTimeout(() => { if (mine === S.turn) load(); }, 1500);
      return;
    }
    const data = await project.act(TOOL, 'shelf', { root: S.root });
    if (mine !== S.turn) return;
    if (packageRequest) {
      const exact = await project.act(TOOL, 'open_package', packageRequest);
      if (mine !== S.turn) return;
      const source = packageRequest.path.startsWith('product:');
      if (source) Object.assign(data, { cards: [exact.card], groups: [], files: 1, later: false, truncated: false });
      const expectedPath = source ? packageRequest.path.slice('product:'.length) : '';
      const safeSourcePath = typeof exact.path === 'string' && exact.path.split('/').every(part =>
        part && part !== '.' && part !== '..' && !/[\\:]/.test(part));
      const pathOkay = source
        ? exact.root === 'product' && exact.path === expectedPath && safeSourcePath && /\.glb$/i.test(exact.path)
        : exact.root !== 'product' && /^packages\/[a-z0-9-]+\/v[1-9][0-9]*\/[^/\\:]+$/i.test(exact.path);
      if (exact.thing !== packageRequest.card || exact.sha256 !== packageRequest.sha256 ||
          (packageRequest.role && exact.role !== packageRequest.role) || !pathOkay) throw Error('Сервер не подтвердил точную модель из карточки');
      const root = source ? 'product' : 'companion';
      expectModelSha(root, exact.path, exact.sha256);
      Object.assign(S, { root, wanted: exact.path });
    }
    take(data);
    if (data.later) setTimeout(() => { if (mine === S.turn) load(); }, 1500);
  } catch (e) {
    if (mine !== S.turn) return;
    if (packageRequest) {
      body.hidden = true; empty.hidden = false; empty.textContent = e.message;
      return;
    }
    if (S.data) { told.read = `Полка не обновилась: ${e.message}. Здесь то, что было прочитано раньше.`; paintSaid(); } else setChildren(empty, `Модели не прочитались: ${e.message} `, button('Прочитать снова', { class: 'is-small', on: load }));
  }
}
load();
fetch('/api/workbench/tools').then(r => r.json()).then(({ tools }) => look.tools(tools.filter(t => (t.opens || []).includes('model') && (!t.project || t.project === id))), () => { /* the page works without its neighbours */ });
