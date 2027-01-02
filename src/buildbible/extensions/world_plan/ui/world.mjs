// «План мира» (V-22, V-146): a place seen from above — a district by its real scene, a house inside, a place made by a generator — on one sheet,
// with one list of edits that goes to the engine. This file holds what the modes share: the map, the choice, the edits and the frame around them.
import { api, bar, button, el, freeName, fromStudio, hasCyrillic, icon, number as said, projectOf, redraw, remembered, setChildren, slides, stem, toast, when, windowOf } from '/static/kit/kit.mjs';
import { pageTakes, question } from '/static/kit/work.mjs';
import { check } from './check.mjs';
import { district } from './district.mjs';
import { Work } from './edits.mjs';
import { fill } from './fill.mjs';
import { gen } from './gen.mjs';
import { boxOf, groundOf, n1, n2, snapped } from './geometry.mjs';
import { house } from './house.mjs';
import { choice, give } from './parts.mjs';
import { outlineOf, topOf } from './plan.mjs';
import { send } from './send.mjs';
import { makeSheet } from './sheet.mjs';
import { sketch } from './sketch.mjs';
import { store } from './store.mjs';

export const TOOL = 'world';
const asked = new URLSearchParams(location.search), project = projectOf(asked.get('project') || ''), memory = remembered(`bb-world:${project.id}`), root = document.getElementById('app');
const world = (map, rest = '') => `${project.base}/world${map ? `/${encodeURIComponent(map)}` : ''}${rest}`;
let painting = false, turn = 0;

const app = {
  project, root, kept: memory.value, maps: [], map: '', data: null, houses: [], wantHouse: '', ground: () => null, work: new Work(), sel: null, mode: null, modes: new Map(), saving: false, failed: '', busy: '',
  keep(part, value) { app.kept[part] = value; memory.keep(app.kept); },
  act: (action, payload) => project.act(TOOL, action, { map: app.map, ...payload }),
  show() { if (!painting) { painting = true; requestAnimationFrame(() => { if (painting) { painting = false; paint(); } }); } },
  draw: () => app.sheet.draw(),
  choose(sel) { app.sel = sel; app.show(); app.draw(); },
  chosen: (kind, id) => app.sel?.kind === kind && app.sel.id === id,
  /** One step that can be taken back. */
  change(how) { app.work.change(how); app.changed(); },
  changed() { app.mode?.changed?.(); app.show(); app.draw(); },
  undo() { if (app.work.undo()) app.changed(); },
  redo() { if (app.work.redo()) app.changed(); },
  tool(id) { app.mode.tool = id; app.mode.begin?.(id); app.show(); app.draw(); },
  snap: v => snapped(v, app.mode.step),
  /** A map from the engine goes by the name of its scene, one made here by the name the person gave it. */
  mapName: (m = app.maps.find(r => r.map === app.map) || { map: app.map }) => m.title || (m.source?.kind === 'made' && m.source.name) || m.map,
  /** The report of the engine about an edit. */
  told: id => (app.data?.report?.results || []).find(r => r.id === id) || null,
};

// ---- the map -----------------------------------------------------------------------------------------------

// ---- the houses that have a plan inside ----------------------------------------------------------------------

/** Which houses of the map have a plan, and the things of the measured one: the map's edits may move them too. */
async function loadHouses(fresh = false) {
  const map = app.map;
  let got = [];
  try { got = (await app.act('houses', { fresh })).houses; } catch (e) { toast(e.message, true); }
  if (map !== app.map) return;
  app.houses = got; app.housesAsked = map;
  const inner = app.modes.get('house');
  if (app.mode === inner) inner.in(); else if (app.mode.houses) app.mode.houses(); else if (!inner.base && got.some(h => h.measured)) await inner.load(got.find(h => h.measured).house);
  app.show(); app.draw();
}
app.loadHouses = loadHouses;
const planOf = group => app.houses.find(h => h.house === group);
app.houseName = h => planOf(h.group)?.title || '';
app.insideOf = h => async () => {
  if (planOf(h.group)) { app.wantHouse = h.group; app.go('house'); return; }
  if (await question('Плана внутри этого дома нет', 'Его можно нарисовать: появится один этаж с одной комнатой во весь дом, дальше стены, двери и лестницы ставятся мышью.', [['draw', 'Нарисовать', 'is-yes', 'pencil']])) app.modes.get('house').start(h);
};
/** A thing of the plan as the map outside sees it. */
app.planThing = id => {
  const t = app.modes.get('house')?.plan?.objects.find(o => o.id === id);
  if (!t) return null;
  const [x0, z0, x1, z1] = boxOf(outlineOf(t));
  return { id, name: t.name, pos: [t.x, t.y, t.z], yaw: t.yaw, bounds: [x0, t.y, z0, x1, topOf(t), z1] };
};
app.thingName = id => app.planThing(id)?.name;

async function loadMaps(want = '') {
  try { app.maps = (await api(world(''))).maps; app.failed = ''; } catch (e) { app.failed = e.message; }
  const has = id => app.maps.some(m => m.map === id);
  app.map = [want, app.map, asked.get('map') || '', app.kept.map].find(id => id && has(id)) || app.maps[0]?.map || '';
  if (app.map) await loadMap(); else { app.data = null; app.show(); }
}

async function loadMap() {
  const mine = turn += 1, map = app.map;
  app.busy = 'Строю план…'; app.show();
  try {
    const data = await api(world(map));
    if (mine !== turn) return;
    const other = app.data?.analysis.map !== data.analysis.map;
    app.data = data; app.ground = groundOf(data.shapes); app.failed = '';
    app.work = new Work({ edits: data.edits.edits || [], sha: data.edits_sha256 || '' });
    if (other) { app.sel = null; app.keep('map', map); }
    for (const mode of app.modes.values()) { if (other) mode.view = null; mode.loaded?.(other); }   // another map is seen whole wherever one goes
    if (other) app.mode.fit();
    loadHouses();
  } catch (e) { if (mine !== turn) return; app.data = null; app.failed = e.message; }
  app.busy = ''; app.show(); app.draw();
}

/** Whether the changes nobody has saved may go. */
async function mayLeave() {
  if (!app.work.dirty) return true;
  const said = await question('Правки не сохранены', `На карте «${app.mapName()}» остались правки, которых нет в файле.`, [['save', 'Сохранить', 'is-yes', 'save'], ['drop', 'Не сохранять', '', 'trash']]);
  if (said === 'save') return save();
  return said === 'drop';
}

async function save() {
  if (app.saving) return false;
  app.saving = true; app.show();
  const { work } = app, write = async () => {
    const sent = work.shot();
    if (work.editsDirty) {
      const got = await api(world(app.map, '/edits'), { method: 'PUT', body: JSON.stringify({ document: { edits: work.edits }, base_sha256: work.sha }) });
      work.sha = got.sha256; work.saved = JSON.stringify([work.edits, JSON.parse(work.saved)[1]]);
    }
    for (const mode of app.modes.values()) await mode.save?.();
    work.saved = sent;
  };
  try {
    try { await write(); } catch (e) {
      if (e.status !== 409) throw e;
      const now = await api(world(app.map)), inner = await app.modes.get('house').newest();   // an agent or another window has saved: both sets of changes stay
      const mine = work.rebase({ edits: now.edits.edits || [], sha: now.edits_sha256 || '', ...(inner || { changes: work.changes, changesSha: work.changesSha }) });
      if (app.sel) { const id = mine[app.sel.kind === 'edit' ? 'edits' : app.sel.kind]?.[app.sel.id]; if (id) app.sel = { ...app.sel, id }; }
      await write(); app.changed();
      toast('Здесь успел сохранить кто-то ещё: его правки остались, твои добавлены к ним.');
    }
    const row = app.maps.find(m => m.map === app.map); if (row) row.edits = work.edits.length;
    return true;
  } catch (e) { toast(e.message, true); return false; } finally { app.saving = false; app.show(); }
}
app.save = save; app.reload = loadMap; app.loadMaps = loadMaps; app.mayLeave = mayLeave;

async function again() {
  if (!app.map || !await mayLeave()) return;
  app.busy = 'Перечитываю выгрузку…'; app.show();
  try { await api(world(app.map, '/rebuild'), { method: 'POST' }); await app.act('houses', { fresh: true }); } catch (e) { toast(e.message, true); }
  await loadMaps();
}

async function drop() {
  const map = app.map, name = app.mapName();
  if (!await question(`Убрать карту «${name}»?`, 'Она уйдёт из списка вместе со своими правками. Папка карты останется в проекте-спутнике, в world/_removed.', [['drop', 'Убрать', 'is-stop', 'trash']])) return;
  try { await app.act('make_drop', { map }); app.work.revert(); app.map = ''; await loadMaps(); } catch (e) { toast(e.message, true); }
}

/** What the person calls the map; its folder and the scene of the engine keep their own name. */
function nameMap() {
  const { map } = app, field = el.textBox({ maxlength: 80, value: app.mapName(), 'aria-label': 'Название карты' }), said = el('p', { class: 'k-bad', role: 'alert', hidden: true });
  const go = button('Сохранить', { class: 'is-yes', on: async () => {
    go.disabled = true; said.hidden = true;
    try { const { title } = await app.act('map_name', { map, title: field.value.trim() === map ? '' : field.value }), row = app.maps.find(m => m.map === map); if (row) row.title = title; box.close(); app.show(); } catch (e) { said.textContent = e.message; said.hidden = false; go.disabled = false; }
  } }, 'save');
  field.addEventListener('keydown', ev => { if (ev.key === 'Enter') go.click(); });
  const box = windowOf('Название карты', [el('label', { class: 'k-field' }, el('span', { class: 'k-label' }, 'Как звать карту'), field), el('p', { class: 'k-note' }, `В движке и в папке проекта она остаётся «${map}». Пустое поле вернёт прежнее имя.`), said, el('div', { class: 'k-ends' }, button('Отмена', { on: () => box.close() }), go)], { class: 'wp-new' });
  field.select();
}

async function bring(file) {
  if (!/\.(glb|gltf|json)$/i.test(file.name)) { toast('Карта делается из модели .glb или .gltf либо из выгрузки сцены .json', true); return; }
  if (!await mayLeave()) return;
  const words = file.name.replace(/\.[^.]+$/, '').trim(), own = hasCyrillic(words) ? words : '';     // the folder of a map is called in Latin letters, the map keeps its Russian name
  let name = own ? stem(file.name, 'map') : words.replace(/[^\w.-]+/g, '_').replace(/^[^A-Za-z0-9]+/, '').slice(0, 60) || 'map', fresh = true;
  if (app.maps.some(m => m.map === name)) {
    const said = await question(`Карта «${app.mapName(app.maps.find(m => m.map === name))}» уже есть`, 'Файл может заменить её геометрию: правки останутся. Или из него выйдет новая карта.', [['new', 'Новая карта', 'is-yes', 'plus'], ['over', 'Заменить', '', 'refresh']]);
    if (!said) return;
    fresh = said === 'new'; if (fresh) name = freeName(name, app.maps.map(m => m.map));
  }
  app.busy = 'Читаю файл…'; app.show();
  try { await api(world(name, `/source?name=${encodeURIComponent(file.name)}`), { method: 'PUT', body: file }); if (own && fresh) await app.act('map_name', { map: name, title: own }); await loadMaps(name); }
  catch (e) { app.busy = ''; toast(e.message, true); app.show(); }
}

// ---- the frame ---------------------------------------------------------------------------------------------

const file = el.file({ accept: '.glb,.gltf,.json', hidden: true, on: { change: () => { const [f] = file.files; file.value = ''; if (f) bring(f); } } });
const top = el('div', { class: 'wp-top' }), rail = el('div', { class: 'wp-rail-in', role: 'toolbar', 'aria-label': 'Инструменты' }), railBox = el('div', { class: 'k-panel wp-rail' }, slides(rail, 'Инструменты'));
const left = el('aside', { class: 'k-panel wp-left', 'aria-label': 'Слои и вещи' }), right = el('aside', { class: 'k-panel wp-right', 'aria-label': 'Выбранное' });
const strip = el('div', { class: 'wp-strip' }), corner = el('div', { class: 'wp-corner' }), level = el('span', { class: 'wp-level' }), measure = el('i', { class: 'wp-measure' }), place = el('span', {}), scale = el('span', {}), keep = el('div', { class: 'wp-keep' }), foot = el('div', { class: 'wp-foot' }, corner, keep), over = el('p', { class: 'wp-over', role: 'status' });
const over2 = el('div', { class: 'wp-over2' }), stage = el('section', { class: 'k-panel wp-stage', 'aria-label': 'Карта' }), page = el('div', { class: 'wp-page' }), board = el('div', { class: 'wp-board' }, railBox, left, stage, right, page), none = el('div', { class: 'k-panel wp-none' });

app.sheet = makeSheet({ label: 'План', paint: (g, sheet) => { app.mode?.paint(g, sheet); const long = [.1, .2, .5, 1, 2, 5, 10, 20, 50, 100].find(v => v * sheet.view.s >= 56) || 200; measure.style.width = `${Math.round(long * sheet.view.s)}px`; measure.dataset.long = `${n1(long)} м`; const words = `Масштаб ${Math.round(sheet.view.s / sheet.view.whole * 100)} %`; if (scale.textContent !== words) scale.textContent = words; },
  // a plan of a house keeps clear of the strip and of the saving bar; a map of a district may go under them: there is only grass at its sides
  inset: () => (app.mode?.clear ? [strip.offsetHeight + 8, Math.max(foot.offsetHeight, Math.min(96, stage.clientHeight * .15)) + 6] : [strip.offsetHeight * .5, keep.offsetHeight]),
  on: { before: () => { if (painting) { painting = false; paint(); } }, down: (...a) => app.mode.down?.(...a), drag: (...a) => app.mode.drag?.(...a), up: () => app.mode.up?.(), twice: (...a) => app.mode.twice?.(...a), wheel: ev => app.mode.wheel?.(ev),
    leave: () => { place.textContent = ''; app.mode.leave?.(); }, key: ev => key(ev),
    hover: (p, ev) => {
      const y = app.mode.heightAt ? app.mode.heightAt(p.x, p.z) : app.ground(p.x, p.z);
      place.textContent = `x ${n1(p.x)}   z ${n1(p.z)}${y === null || y === undefined ? '' : `   высота ${n2(y)}`}`;
      app.mode.hover?.(p, ev);
    } } });
setChildren(corner, measure, level, el('span', { class: 'wp-axes' }, 'X → восток  Z ↑ север'), scale, place);
setChildren(stage, app.sheet.canvas, strip, foot, over);
setChildren(root, top, over2, none, board, file);

function key(ev) {
  const letter = ev.code, ctrl = ev.ctrlKey || ev.metaKey;
  if (ctrl && letter === 'KeyZ') { if (ev.shiftKey) app.redo(); else app.undo(); return true; }
  if (ctrl && letter === 'KeyY') { app.redo(); return true; }
  if (ctrl && letter === 'KeyS') { if (app.work.dirty) save(); return true; }
  return !ctrl && Boolean(app.mode.key?.(ev));
}
document.addEventListener('keydown', ev => {
  // the keys of the plan work after a press on a tool too, not only while the plan itself is in focus; Enter and Space stay with the button they are on
  if (ev.defaultPrevented || ev.target.closest('input, textarea, select, dialog') || ev.target === app.sheet.canvas || document.querySelector('dialog[open]')) return;
  if (app.mode.page) { if (app.mode.keys?.(ev)) ev.preventDefault(); return; }
  if (!app.data) return;
  if (ev.target.closest('button, summary, a') && (ev.key === 'Enter' || ev.key === ' ')) return;
  if (key(ev)) ev.preventDefault();
});

function railButton([id, words, sign, hint]) {
  const { work } = app, does = { undo: () => app.undo(), redo: () => app.redo() }[id];
  return el.action({ class: 'wp-tool', 'data-tool': id, title: hint, disabled: id === 'undo' ? !work.back.length : id === 'redo' ? !work.forward.length : false,
    'aria-pressed': does ? undefined : String(app.mode.tool === id), on: does || (() => app.tool(id)) }, icon(sign, 19), el('span', {}, words));
}

function paintTop() {
  const src = app.data?.analysis.source || {}, engine = { unity: 'Unity', gltf: 'Модель', plan: 'План', made: 'Генератор' }[src.kind] || src.kind || '', files = !app.data || !app.mode?.quiet;
  setChildren(top,
    app.mode?.head ? app.mode.head() : app.maps.length ? [el('label', { class: 'wp-map' }, el('span', {}, 'Карта'), choice('Карта', app.maps.map(m => [m.map, `${app.mapName(m)}${m.edits ? ` · правок ${said(m.edits, 0)}` : ''}`]), app.map, async id => {
      if (await mayLeave()) { app.map = id; app.sel = null; loadMap(); } else app.show();
    })), button('', { class: 'is-sign', 'aria-label': 'Назвать карту', title: 'Назвать карту', on: nameMap }, 'pencil')] : null,
    files ? button('Загрузить', { class: 'wp-file', title: 'Карта из модели .glb, .gltf или из выгрузки сцены .json', on: () => file.click() }, 'bring') : null,
    files && app.data ? button('Экспорт', { class: 'wp-file', title: 'Картинка плана и правки файлом', on: out }, 'fetch') : null,
    files && app.map ? button('Перечитать', { class: 'wp-file', title: 'Прочитать выгрузку сцены заново', on: again }, 'refresh') : null,
    files && src.kind === 'made' ? button('Убрать карту', { class: 'wp-file', title: 'Эта карта сделана генератором', on: drop }, 'trash') : null,
    app.mode?.alone ? null : el('span', { class: 'wp-source', role: 'status' }, app.busy || [engine, src.exported_at ? when(src.exported_at) : '', src.dirty ? 'сцена была не сохранена' : ''].filter(Boolean).join(' · ')),
    app.mode?.top?.() || null);
}

async function out() {
  const said = await question('Что сохранить на компьютер', `Карта «${app.mapName()}»`, [['picture', 'Картинку плана', '', 'map'], ['edits', 'Правки', '', 'pencil'], ...(app.mode.exports?.() || [])]);
  if (said === 'picture') app.sheet.canvas.toBlob(blob => give(`${app.map}.png`, blob));
  else if (said === 'edits') give(`${app.map}.edits.json`, JSON.stringify({ format: 'buildbible.world-edits', version: 1, edits: app.work.edits }, null, 1));
  else if (said) app.mode.export(said);
}

function paintKeep() {
  const { work } = app, n = work.unsaved;
  keep.hidden = !app.data || app.mode.quiet;
  keep.classList.toggle('is-dirty', Boolean(n));
  setChildren(keep, el('span', { role: 'status' }, n ? icon('warn', 16) : icon('done', 16), n ? [`${said(n, 0)} `, el('i', {}, `${globalThis.BBWords.plural(n, 'несохранённая', 'несохранённые', 'несохранённых')} `), globalThis.BBWords.plural(n, 'правка', 'правки', 'правок')] : 'Всё сохранено'),
    n ? button(app.saving ? 'Сохраняю' : 'Сохранить', { class: 'is-small is-yes', disabled: app.saving, on: save }, 'save') : null,
    n ? button('Отменить', { class: 'is-small wp-revert', 'aria-label': 'Отменить правки', disabled: app.saving, title: 'Вернуть то, что лежит в файле', on: () => { work.revert(); app.sel = null; app.changed(); } }, 'undo') : null);
}

function paint() {
  paintTop();
  const nothing = !app.data && !app.busy && !app.mode?.alone ? noMap() : app.data && app.mode?.empty?.() || null;
  none.hidden = !nothing; board.hidden = Boolean(nothing);
  if (nothing) { over2.hidden = true; setChildren(none, nothing); return; }
  const { mode } = app, tiles = mode.floors?.() || null;
  over2.hidden = !tiles; redraw(over2, () => setChildren(over2, tiles));
  level.textContent = mode.corner?.() || '';
  board.dataset.mode = mode.id; board.classList.toggle('is-page', Boolean(mode.page));
  for (const node of [railBox, left, stage, right]) node.hidden = Boolean(mode.page);
  page.hidden = !mode.page;
  if (mode.page) { redraw(page, () => mode.page(page)); return; }
  redraw(rail, () => setChildren(rail, mode.rail.map(t => (t ? railButton(t) : el('i', { class: 'wp-gap', 'aria-hidden': 'true' })))));
  const held = [left.scrollTop, right.scrollTop];
  for (const [host, rows] of [[left, [mode.left()].flat()], [right, app.data ? [mode.right()].flat() : []]])   // a pane that is the same stays in the page: one who walks in it is not stopped, a long list keeps its place
    if (!rows.length || rows.length !== host.childNodes.length || rows.some((node, i) => node !== host.childNodes[i])) redraw(host, () => setChildren(host, rows));
  [left.scrollTop, right.scrollTop] = held;
  redraw(strip, () => setChildren(strip, mode.strip()));
  redraw(keep, paintKeep);
  over.textContent = app.busy || mode.hint?.() || ''; over.hidden = !over.textContent; over.classList.toggle('is-busy', Boolean(app.busy));
}

function noMap() {
  if (app.failed) return [el('h2', {}, 'Карта не открылась'), el('p', { class: 'k-bad' }, app.failed), app.map ? button('Перечитать', { on: again }, 'refresh') : button('Прочитать ещё раз', { on: () => loadMaps() }, 'refresh')];
  return [icon('map', 44), el('h2', {}, 'Карты у этого проекта пока нет'),
    el('p', {}, 'План рисуется по сцене игры: дороги, дома и предметы видны сверху, их можно двигать, а правки уходят обратно в движок. В Unity откройте сцену и выберите BuildBible → Мир → Выгрузить сцену. Карта появится здесь сама. Подойдёт и модель места в .glb.'),
    el('div', { class: 'wp-does' }, button('Загрузить файл', { class: 'is-go', on: () => file.click() }, 'bring'), button('Сделать генератором', { on: () => app.go('gen') }, 'spark'))];
}

// ---- the start ---------------------------------------------------------------------------------------------

app.store = store(app);
for (const make of [district, house, gen, sketch, fill, check, send]) { const mode = make(app); app.modes.set(mode.id, mode); }
const first = [asked.get('mode'), app.kept.mode].find(id => app.modes.has(id)) || 'district';

function go(id) {
  const mode = app.modes.get(id), was = app.mode;
  was?.out?.();
  if (was && was !== mode) was.view = { ...app.sheet.view };
  app.mode = mode; app.came = was?.id || ''; app.sel = null; app.keep('mode', id);
  tools?.stand(id);
  if (mode.view) Object.assign(app.sheet.view, mode.view); else if (was) mode.fit?.();
  mode.in?.();
  app.show(); app.draw();
}
app.go = go;
const tools = bar({ chip: 'Редактор карт', modes: app.modes.size > 1 ? [...app.modes.values()].map(m => [m.id, m.title]) : [], active: first, pick: go, refresh: again });
go(first);
fromStudio({ 'bb-tool-project': () => app.show() });
pageTakes(f => app.mode.fits?.(f) || /\.(glb|gltf|json)$/i.test(f.name), f => (app.mode.fits?.(f) ? app.mode.bring(f) : bring(f)));
addEventListener('beforeunload', ev => { if (app.work.dirty) ev.preventDefault(); });
globalThis.BBWorld = app;   // the check in the browser reads it
loadMaps();
