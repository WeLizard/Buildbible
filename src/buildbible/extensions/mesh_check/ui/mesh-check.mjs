// «Проверка модели»: the project's models against its own rules (extensions/workbench/mesh_check.py). Above — the states of all of
// them, on the left — the objects with their models, on the right — the one that is looked at. The project is only read: the
// settings and the measurements lie in its companion.
import { ENDED, bar, button, count as quantity, el, icon, jobLine, openThing, projectOf, redraw, remembered, setChildren } from '/static/kit/kit.mjs';
import { inspectorOf } from './inspector.mjs';
import { standOf } from './stand.mjs';
import { settingsWindow } from './settings.mjs';
import { modelView } from '/static/kit/model.mjs';
import * as R from './rules.mjs';

const TOOL = 'mesh-check', MEASURE = 'mesh-measure', PORTION = 60, NARROW = matchMedia('(max-width: 860px)');
const query = new URLSearchParams(location.search), id = query.get('project') || '', project = projectOf(id), kept = remembered(`bb-mesh:${id}`);
const packageRequest = project.thing && query.get('card') && query.get('sha256') ? { card: query.get('card'), resource_id: project.resourceId || undefined, path: query.get('open') || '', sha256: query.get('sha256'), role: query.get('role') || '', resource_kind: query.get('resource_kind') || '' } : null;
const S = { data: null, filter: '', query: '', path: '', open: new Set(), ...kept.value, wanted: '', job: null, asked: 0, reading: 0, read: null, stood: 0, shown: [], drawn: 0 };
S.open = new Set(Array.isArray(S.open) ? S.open : []);
{ const [, path] = /^product:(.+)$/.exec(query.get('open') || '') || []; if (path) Object.assign(S, { path, wanted: path, filter: '', query: '' }); }   // the Studio may open the page for one model
const keep = () => kept.keep({ filter: S.filter, query: S.query, path: S.path, open: [...S.open] });

// ---- the parts that stand still ----
const filters = el('div', { class: 'mc-filters', role: 'group', 'aria-label': 'Какие модели показать' });
const search = el.search({ class: 'k-input', placeholder: 'Объект, вид, путь', 'aria-label': 'Найти модель', value: S.query, on: { input: () => { S.query = search.value; keep(); paintList(true); } } });
const go = button('', { class: 'mc-go', title: 'Программа Blender откроет модели, которые ещё не замерены, изменились или не открылись в прошлый раз. Сами модели не меняются', on: () => { if (R.waiting(S.data)) measure(); } }, 'bolt');
/** The rules are shown as they are now, not as the last list knew them: the window sends the tiers of all kinds together. */
const rules = button('Правила и папки', { on: async () => { rules.setAttribute('aria-busy', 'true'); await S.read; if (S.data.last) await load(); rules.removeAttribute('aria-busy'); if (!S.data.last && !document.querySelector('dialog[open]')) settingsWindow(S.data, save); } }, 'gear');
const work = el('div', { class: 'mc-work', hidden: true }), said = el('div', { class: 'mc-said', hidden: true });
const top = el('section', { class: 'k-panel mc-top', 'aria-label': 'Отбор и замер', hidden: true }, filters, el('div', { class: 'mc-line' }, search, go, rules), work, said);
const list = el('div', { class: 'mc-list' }), end = el('div', { class: 'mc-end' });
const look = inspectorOf(project, { measure: path => measure([path]), back, enlarge });
const stand = standOf({ window: look, shut: reduce, act: (name, payload) => project.act(TOOL, name, payload), said: remarked, project: project.id });
const body = el('div', { class: 'mc-body', hidden: true }, list, look.node), empty = el('p', { class: 'mc-empty' }, 'Читаю модели проекта…');
const packagePane = el('section', { class: 'k-panel mc-package-view', hidden: true });
const app = document.getElementById('app');
setChildren(app, top, body, stand.node, empty, packagePane);
const tool = bar({ refresh: load });

// ---- what is told over the list ----
const told = { read: '', work: '', gone: '' };
/** A message was put away: the keyboard stays near it. */
const heard = what => () => { told[what] = ''; paintSaid(); (opened() && NARROW.matches ? look : rules).focus(); };
function paintSaid() {
  const r = S.data?.rules, all = [
    told.read && [told.read, true, button('Прочитать снова', { class: 'is-small', on: load })],
    told.work && [told.work, true, button('Понятно', { class: 'is-small', on: heard('work') })],
    told.gone && [told.gone, false, button('Понятно', { class: 'is-small', on: heard('gone') })],
    r?.error && [`Файл бюджетов ${r.path} не читается: ${r.error}`, true],
    r && !r.path && ['Файл бюджетов в проекте не нашёлся, поэтому сравнивать не с чем. Это JSON со словом budget в имени и разделом tiers. Другой файл можно указать в «Правила и папки».', false],
    S.data?.limit && [`Моделей больше, чем помещается: показаны первые ${R.filtersOf(S.data)[0].count}. Укажите папки поуже в «Правила и папки».`, false],
  ].filter(Boolean);
  said.hidden = !all.length;
  redraw(said, () => setChildren(said, all.map(([words, bad, act]) => el('p', { class: bad ? 'k-bad' : 'k-note', role: bad ? 'alert' : null }, words, ' ', act))));
}

// ---- the list ----
function paintFilters() {
  redraw(filters, () => setChildren(filters, R.filtersOf(S.data, S.filter).map(f => el.action({ class: 'mc-filter', 'data-id': f.id || 'all', title: f.hint, 'aria-pressed': String(f.id === S.filter),
    on: () => { S.filter = f.id === S.filter ? '' : f.id; keep(); paintFilters(); paintList(true); } }, f.icon ? icon(f.icon, 14) : null, f.words, ' ', el('b', {}, String(f.count))))));
  const n = R.waiting(S.data);
  setChildren(go, icon('bolt'), el('span', {}, n ? `Замерить незамеренные: ${n}` : 'Всё замерено'));
  go.setAttribute('aria-disabled', String(!n || Boolean(S.job)));
}
/** Remarks that wait: for an agent, or for the owner to look at what it has done. */
function saidOf(m) {
  const { fix = 0, check = 0 } = S.data.said?.[m.path] || {};
  return fix || check ? el('span', { class: 'mc-badge', 'data-said': check ? 'check' : 'fix', title: [fix ? `Пометок исправить: ${fix}` : '', check ? `Агент ответил, посмотрите: ${check}` : ''].filter(Boolean).join('. ') }, icon('pin', 13), String(fix + check)) : null;
}
function rowOf(o, m, unit) {
  const [words, sign, hint] = R.stateWords(m), [state, maps, about] = R.mapWords(m), name = R.fileOf(m.path);
  return el('li', {}, el.action({ class: 'mc-model', 'data-id': m.path, 'aria-current': m.path === S.path ? 'true' : null, title: m.path, on: () => choose(m.path) },
    el('span', { class: 'mc-name' }, el('small', {}, m.name.slice(0, -name.length)), el('span', {}, name)), el('span', { class: 'mc-count' }, R.countOf(m, unit)),
    el('span', { class: 'mc-badges' }, saidOf(m), m.scale?.off ? el('span', { class: 'mc-badge', 'data-state': 'under', title: R.scaleWords(o, m)[1] }, icon('warn', 13), 'габарит') : null,
      el('span', { class: 'mc-badge', 'data-state': R.stateOf(m), title: hint }, sign ? icon(sign, 13) : null, words)), el('span', { class: 'mc-badge', 'data-maps': state, title: about }, maps)));
}
function objectOf(o) {
  const { shown, hidden } = R.foldOf(o.models, S.open.has(o.key), S.path), unit = R.unitOf(S.data);
  return el('section', { class: 'k-panel mc-object', 'aria-label': o.name }, el('div', { class: 'mc-head' }, el('h2', {}, o.name), el('p', {}, el('span', { class: 'mc-key' }, o.key), el('span', {}, [R.kindWords(o), R.tierWords(o.tier, unit)].join(' • ')))),
    el('ul', { class: 'k-list' }, shown.map(m => rowOf(o, m, unit))),
    hidden ? button(`Показать ещё ${hidden}`, { class: 'is-small is-bare mc-more', 'data-id': `more:${o.key}`, on: () => { S.open.add(o.key); keep(); paintList(); rowAt(o.models.find(m => !shown.includes(m)).path)?.focus({ preventScroll: true }); } }, 'unfold') : null);
}
/** Where the list ends when ``PORTION`` more rows are drawn: a large project has hundreds of objects, and a screen shows a dozen. */
function portion(from) {
  let to = from;
  for (let rows = 0; to < S.shown.length && rows < PORTION; to += 1) rows += R.foldOf(S.shown[to].models, S.open.has(S.shown[to].key), S.path).shown.length;
  return to;
}
const more = new IntersectionObserver(rows => { if (rows.some(r => r.isIntersecting)) grow(); }, { rootMargin: '900px' });
function grow(to = portion(S.drawn)) {
  if (!S.data || to <= S.drawn) return;
  end.before(...S.shown.slice(S.drawn, to).map(objectOf));
  S.drawn = to;
  more.unobserve(end); more.observe(end);   // it is told again if the end is still in sight
}
/** ``anew``: another choice is shown from its beginning; else as much of the list is drawn as was. */
function paintList(anew = false) {
  S.shown = R.shownOf(S.data, S.filter, S.query);
  S.drawn = Math.min(S.shown.length, Math.max(portion(0), anew ? 0 : S.drawn));
  redraw(list, () => setChildren(list, S.shown.slice(0, S.drawn).map(objectOf), S.shown.length ? null : el('p', { class: 'mc-empty' }, ...(R.filtersOf(S.data)[0].count
    ? ['Под этот отбор ничего не подходит. ', button('Показать все модели', { class: 'is-small', on: () => { S.filter = S.query = search.value = ''; keep(); paintFilters(); paintList(true); search.focus(); } })]
    : [`Моделей нет в папках проверки: ${S.data.roots.map(r => (r === '.' ? 'весь проект' : r)).join(', ')}. Подходят GLB, glTF, FBX, OBJ и BLEND. Другие папки указываются в «Правила и папки».`])), end));
  more.unobserve(end); more.observe(end);
}

// ---- the one that is looked at ----
const opened = () => app.hasAttribute('data-open'), drawnRow = path => [...list.querySelectorAll('.mc-model')].find(r => r.dataset.id === path);
/** The row of a model. The list is drawn down to it when it has not come to it yet. */
function rowAt(path) {
  const row = drawnRow(path);
  if (row) return row;
  grow(S.shown.findIndex(o => o.models.some(m => m.path === path)) + 1);
  return drawnRow(path);
}
/** On a narrow screen the model takes the place of the list; ``back`` brings the list where it stood. */
function choose(path) {
  S.path = path; keep();
  for (const row of list.querySelectorAll('.mc-model')) { if (row.dataset.id === path) row.setAttribute('aria-current', 'true'); else row.removeAttribute('aria-current'); }
  if (!opened()) { S.stood = scrollY; app.toggleAttribute('data-open', true); if (NARROW.matches) { scrollTo(0, 0); look.focus(); } }
  paintLook();
}
function back() {
  app.toggleAttribute('data-open', false);
  scrollTo(0, S.stood);
  rowAt(S.path)?.focus({ preventScroll: true });
}
function paintLook() {
  const found = R.findModel(S.data, S.path);
  // on a narrow screen a model is opened by the person, not by the page: it takes his traffic and the place of the list
  if (NARROW.matches && !opened()) return;
  look.show(found, S.data, Boolean(S.job));
  if (stand.opened) { if (found) stand.show(standing(found)); else stand.close(); }
}
// ---- the large screen of the same model ----
const standing = found => ({ ...found, data: S.data, file: look.file });
function enlarge() {
  const found = R.findModel(S.data, S.path);
  if (!found || !look.file) return;
  S.stood = scrollY; app.toggleAttribute('data-stand', true); scrollTo(0, 0);
  stand.open(standing(found));
}
function reduce() {
  app.toggleAttribute('data-stand', false); look.takeBack(); scrollTo(0, S.stood);
  (NARROW.matches ? look : rowAt(S.path))?.focus({ preventScroll: true });
}
/** The numbers beside a model in the list follow what is said of it on the large screen. */
function remarked({ path, marks, seams }) {
  if (!S.data) return;
  const n = state => marks.filter(m => m.state === state).length;
  S.data.said = { ...S.data.said, [path]: { fix: n('fix'), check: n('check'), done: n('done'), seams: seams.own.length + seams.gone.length + (seams.bare ? 1 : 0) } };
  paintList();
}
NARROW.addEventListener('change', () => { if (S.data) paintLook(); });
list.addEventListener('keydown', ev => {
  if (!['ArrowDown', 'ArrowUp'].includes(ev.key) || !ev.target.closest('.mc-model')) return;
  const step = () => { const rows = [...list.querySelectorAll('.mc-model')]; return rows[rows.indexOf(ev.target.closest('.mc-model')) + (ev.key === 'ArrowDown' ? 1 : -1)]; };
  let next = step();
  if (!next && ev.key === 'ArrowDown') { grow(); next = step(); }
  ev.preventDefault();
  if (!next) return;
  next.focus(); if (!NARROW.matches) choose(next.dataset.id);
});

// ---- reading ----
/** ``last``: the list as it was last time, shown until it is read: what is not in it may have come since. ``same``: it has been read, and the
 *  list on the screen is right. */
function take(data, { last = false, same = false } = {}) {
  const { wanted, path } = S, found = Boolean(R.findModel(data, path)), gone = !last && !found && Boolean((S.data && !S.data.last || wanted) && path);
  if (found || !last) S.wanted = '';
  S.data = last ? { ...data, last } : data; told.read = '';
  if (gone) told.gone = `Модели ${R.fileOf(S.path)} в списке больше нет: её файл убран, переименован или лежит вне папок проверки.`;
  else if (found) told.gone = '';
  if (!found && !(last && path)) S.path = R.firstOf(data, path);
  if (gone && NARROW.matches && opened()) back();   // the list comes back in its place, not another model nobody chose
  tool.chip(R.chipOf(data));
  empty.hidden = true; top.hidden = body.hidden = false;
  if (!same || S.path !== path) { paintFilters(); paintList(); paintLook(); }
  paintSaid();
  if (wanted && found) { rowAt(S.path)?.scrollIntoView({ block: 'center' }); if (NARROW.matches) choose(S.path); }
}
async function load() {
  if (!id) { empty.textContent = 'Откройте проект: проверка показывает модели открытого проекта.'; return; }
  if (project.thing && !packageRequest) {
    top.hidden = body.hidden = stand.node.hidden = packagePane.hidden = true;
    empty.hidden = false;
    setChildren(empty, el('strong', {}, 'В карточке нет открытой принятой модели GLB.'),
      el('span', {}, ' Добавьте GLB в подходящую роль карточки и примите версию. После этого откройте мастерскую из карточки ещё раз.'),
      button('Открыть карточку', { class: 'is-small', on: () => openThing(id, project.thing) }));
    return;
  }
  if (packageRequest) return openPackage();
  const mine = S.asked += 1;
  S.reading += 1;
  try {
    if (S.data) { const data = await project.act(TOOL, 'overview'); if (mine === S.asked) take(data); }
    else {
      const reading = project.lately(TOOL, 'overview', {}, (data, how) => { if (mine === S.asked) take(data, how); });
      S.read = reading.catch(() => {});
      await reading;
    }
  } catch (e) {
    if (mine !== S.asked) return;
    if (S.data) { told.read = `Список не обновился: ${e.message}. Здесь то, что было прочитано раньше.`; paintSaid(); } else { empty.hidden = false; setChildren(empty, `Модели не прочитались: ${e.message} `, button('Прочитать снова', { class: 'is-small', on: load })); }
  } finally { S.reading -= 1; }
}

/** The answer to a choice is the list by the new rules. A reading that was under way may know the old ones: it is not taken, and the list is read once more. */
async function save(payload) {
  const data = await project.act(TOOL, 'settings', payload), again = S.reading > 0;
  S.asked += 1; take(data);
  if (again) load();
}

// ---- measuring ----
/** One measurement at a time. It is a job of the project: it goes on when the page is closed and is stopped in «Операции и задания» too. */
async function measure(paths = []) {
  if (S.job) return;
  told.work = ''; paintSaid();
  S.job = { id: '' }; busy();
  try { follow(await project.start({ operation: MEASURE, inputs: {}, params: { paths: paths.join('\n'), only_new: !paths.length } })); } catch (e) { S.job = null; told.work = `Замер не начался: ${e.message}`; paintSaid(); busy(); }
}
function busy() { paintFilters(); look.busy(Boolean(S.job)); }
async function follow(job) {
  S.job = job; busy();
  const line = jobLine(project, job, words => { told.work = words; paintSaid(); });
  setChildren(work, line); work.hidden = false;
  try {
    const end = await project.watch(job.id, now => line.set(now));
    told.work = end.status === 'preview' ? '' : end.status === 'cancelled' ? 'Замер остановлен. То, что успело замериться, сохранено.' : `Замер не прошёл: ${end.error || 'причина не записана'}`;
  } catch (e) { told.work = `Замер идёт, но его ход не виден: ${e.message}`; }
  S.job = null; work.hidden = true; busy(); paintSaid();
  await load();
}
async function resume() {
  try {
    const { jobs } = await fetch(`${project.base}/jobs?limit=30`).then(r => r.json()), running = jobs.find(j => j.operation === MEASURE && !j.finished && !ENDED.has(j.status));
    if (running && !S.job) follow(running);
  } catch (e) { /* the page works without it */ }
}
async function openPackage() {
  empty.hidden = false; empty.textContent = 'Проверяю принятую версию модели…';
  try {
    const exact = await project.act(TOOL, 'open_package', packageRequest);
    const target = R.openedCardModel(packageRequest, exact);
    if (!target) throw Error('Сервер не подтвердил точную модель из карточки');
    const ext = `.${exact.name.split('.').pop().toLowerCase()}`;
    const geometry = exact.geometry || {}, say = value => Number.isFinite(value) ? Number(value).toLocaleString('ru-RU') : 'нет данных';
    const size = geometry.bounds?.size;
    const tally = (n, ...words) => Number.isFinite(n) ? quantity(n, ...words) : 'нет данных';
    const budget = exact.checks?.budget || {}, maps = exact.checks?.package_maps || {};
    const budgetText = ['ok', 'over', 'under'].includes(budget.state)
      ? `${budget.state === 'ok' ? 'В пределах' : budget.state === 'over' ? 'Выше' : 'Ниже'} бюджета: ${say(budget.value)} ${budget.unit || 'полигонов'}${budget.min !== undefined ? ` · норма ${say(budget.min)}–${say(budget.max)}` : ''}${budget.estimate ? ' · оценка граней по треугольникам GLB' : ''}`
      : budget.reason || 'Для этой модели бюджет не рассчитан';
    const facts = el('dl', { class: 'mc-package-facts' },
      el('dt', {}, 'Геометрия'), el('dd', {}, Number(geometry.meshes) ? [tally(geometry.meshes, 'сетка', 'сетки', 'сеток'), tally(geometry.triangles, 'треугольник', 'треугольника', 'треугольников'), tally(geometry.vertices, 'вершина', 'вершины', 'вершин')].join(' · ') : 'Меши не найдены'),
      el('dt', {}, 'Габарит'), el('dd', {}, Array.isArray(size) ? `${size.map(value => Number(value).toLocaleString('ru-RU')).join(' × ')} м` : 'Габарит не рассчитан'),
      el('dt', {}, 'Скелет'), el('dd', {}, tally(geometry.bones, 'кость', 'кости', 'костей')),
      el('dt', {}, 'Морфы и движения'), el('dd', {}, [tally(geometry.morph_targets, 'морф', 'морфа', 'морфов'), tally(geometry.animation_count, 'движение', 'движения', 'движений')].join(' · ')),
      el('dt', {}, 'Бюджет сетки'), el('dd', {}, budgetText),
      el('dt', {}, target.source ? 'Карты в исходном GLB' : 'Карты в принятом пакете'), el('dd', {}, maps.roles?.length ? `${maps.roles.join(', ')} · покрытие ${maps.covered?.length || 0}/${maps.total || 0}` : target.source ? 'Внешние карты не включены в проверку исходника' : 'Карт PBR в принятом пакете нет'));
    const view = modelView({ empty: 'Выберите модель', clips: false });
    setChildren(packagePane,
      el('header', { class: 'mc-package-head' }, el('h2', {}, exact.title || exact.name), el('p', {}, target.source ? `Исходная модель карточки · не принята · роль ${exact.role}` : `Принятая версия ${exact.version} · ${exact.name}`)),
      el('p', { class: 'mc-package-source' }, `Источник: ${exact.path} · ${Number(exact.size).toLocaleString('ru-RU')} байт · SHA-256 ${exact.sha256}`),
      facts,
      el('p', { class: 'mc-package-source' }, target.source ? 'Показан исходный файл из карточки. Он не принят и не изменён. Проверка UV, внешних карт и замер в Blender не запускались.' : 'Здесь показана геометрия GLB. Проверка UV, внешних карт, соответствия размерам карточки и замер в Blender не запускались.'),
      (geometry.notes || []).map(note => el('p', { class: 'mc-package-note' }, note)),
      view.node);
    packagePane.hidden = false; top.hidden = body.hidden = stand.node.hidden = true; empty.hidden = true;
    const opened = await view.show({ url: project.url(target.root, exact.path, `&sha256=${encodeURIComponent(exact.sha256)}`), ext });
    if (!opened) throw Error(view.error || 'Модель не открылась в просмотрщике');
  } catch (e) {
    packagePane.hidden = true; empty.hidden = false;
    setChildren(empty, `Не удалось открыть точную модель карточки: ${e.message} `, button('Повторить', { class: 'is-small', on: openPackage }));
  }
}
if (packageRequest) openPackage(); else load().then(resume);
