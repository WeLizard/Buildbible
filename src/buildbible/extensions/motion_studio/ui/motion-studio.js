// «Анимация персонажа»: the page around the bench. It knows the project, keeps the record of its game set and hands the
// bench everything it asks of the Studio; the work itself lives in bench/.
import { Stage3D } from '/static/viewer3d.js';
import { apiJson, el, fileName, setChildren, sha256Hex, stem, toast, toBase64 } from './dom.mjs';
import { mountConnections } from './connections.mjs';
import { mountBench } from './bench/bench.mjs';
import { clipOf, readPack, SCHEMA } from './bench/pack.mjs';
import { packModels } from './bench/things.mjs';
import { findFiles, oneAtATime } from './reading.mjs';

const MODEL = /\.(glb|gltf|fbx|bvh)$/i, VIDEO = /\.(mp4|mov|webm|mkv|avi|m4v)$/i;
const PACK = 'motion-studio-pack', TOOL = '/api/workbench/tools/motion-studio', LOOK_AGAIN = 3000;
const send = (method, body) => ({ method, body: JSON.stringify(body) });

const S = {
  era: 0, pid: '', projects: [], listed: false, loading: false, info: null, workbench: null, holds: '',
  status: null, knowing: null, runtimes: {}, trouble: '', unlisted: '',
  models: [], videos: [], searching: { model: false, video: false }, unread: {}, large: {}, figures: [], packs: [],
  asked: null, keeping: null, resourceCard: null, templates: [], resources: [], rigChoices: new Map(), resourceStamp: '',
  pack: null, packSha: '', saving: Promise.resolve(), writes: 0, timer: 0, looking: false,
  bench: null, stage: null,
};
const dom = {};
const connected = (tail = '', pid = S.pid) => `/api/connected/${encodeURIComponent(pid)}${tail}`;
const assets = () => S.workbench?.assets || [];
const refOf = a => `${a.asset}@${a.sha}`;
const byRef = ref => assets().find(a => a.asset === String(ref || '').split('@')[0]) || null;

// ---- what the Studio knows --------------------------------------------------------------------------------------
function readStatus() { S.knowing = askStatus(); return S.knowing; }
async function askStatus() {
  const [status, runtimes] = await Promise.allSettled([apiJson(`${TOOL}/status`), apiJson('/api/workbench/runtimes')]);
  if (status.status === 'fulfilled') { S.status = status.value; S.trouble = ''; } else S.trouble = `Состояние инструментов не прочитано: ${status.reason.message}`;
  if (runtimes.status === 'fulfilled') S.runtimes = runtimes.value?.runtimes || {};
  paintBanner(); S.bench?.told();
}
async function readProjects() {
  try { const rows = await apiJson('/api/connected'); S.projects = Array.isArray(rows) ? rows : []; S.unlisted = ''; } catch (e) { S.unlisted = `Список проектов не прочитан: ${e.message}`; }
  S.listed = true;
}
const act = (tool, action, payload) => apiJson(`/api/workbench/tools/${tool}/action`, send('POST', { action, payload }));

/** What the project has in work, read anew. The same as before is not drawn again: a panel made anew under the pointer
 *  blinks, and this is asked every few seconds. The jobs are followed by those who started them; the bench hears of the latest. */
async function readWorkbench(pid = S.pid) {
  const { jobs, ...wb } = await apiJson(connected('/workbench', pid)), holds = JSON.stringify(wb);
  if (pid === S.pid && holds !== S.holds) { Object.assign(S, { workbench: wb, holds }); S.bench?.refresh(); }
  if (pid === S.pid) S.bench?.heard(jobs || []);
  return wb;
}

/** Models or videos of the project's own folders. What was not read is said above the bench. */
async function search(kind) {
  const { era } = S, list = kind === 'model' ? 'models' : 'videos';
  S.searching[kind] = true;
  const { files, unread, large } = await findFiles((S.info?.sources || []).filter(s => s && s.available !== false), S[list],
    src => apiJson(connected(`/find?kind=${kind}&root=${encodeURIComponent(src.id)}`)), () => era === S.era);
  if (era !== S.era) return;
  if (kind === 'model') S.rigChoices.clear();
  S[list] = files;
  S.unread[kind] = unread; S.large[kind] = large;
  S.searching[kind] = false;
  paintBanner();
  S.bench?.refresh();
}

/** Files kept in the cards of things; a project without a list of things has none. */
const readPacks = oneAtATime(() => S.era, async () => {
  const { era } = S;
  S.readingResources = !S.resourceStamp;
  try {
    const got = await apiJson(connected('/conveyor/packages?resources=true'));
    if (era !== S.era) return;
    if (got.schema !== 'buildbible.resources/1') throw Error('Обнови Студию для чтения версий');
    const stamp = JSON.stringify(got);
    if (S.resourceStamp === stamp && !S.resourceError) return;
    S.resourceStamp = stamp; S.resourceError = '';
    S.packs = packModels(got.files);
    S.resources = got.resources;
    S.sourceFiles = got.source_files || [];
    S.templates = got.templates || [];
    S.rigChoices.clear();
  } catch (e) {
    if (era !== S.era) return;
    S.resourceError = 'Не удалось сверить версии с карточками. ' + e.message;
  } finally {
    if (era === S.era) { S.readingResources = false; S.resourceAt = Date.now(); }
  }
  S.bench?.refresh();
});

// ---- files of the companion --------------------------------------------------------------------------------------
function freeName(wanted, fallback) {
  const base = stem(wanted, fallback), taken = new Set(assets().map(a => a.asset));
  if (!taken.has(base)) return base;
  for (let n = 2; n < 5000; n += 1) if (!taken.has(`${base.slice(0, 56)}-${n}`)) return `${base.slice(0, 56)}-${n}`;
  return `${base.slice(0, 48)}-${Date.now()}`;
}

/** A file of the project comes into the companion once: the same content asked for again is the same asset. */
async function importFile(root, path, hint = 'src') {
  const own = root === 'companion' && assets().find(a => a.file === path);
  if (own) return refOf(own);
  const made = await apiJson(connected('/assets'), send('POST', { asset: freeName(`${hint}-${fileName(path)}`, hint), source: root, path, reuse: true }));
  await readWorkbench();
  return refOf(made);
}

async function upload(file, hint = 'upload') {
  if (!file?.size) throw new Error('файл пуст или не выбран');
  const sha = await sha256Hex(await file.arrayBuffer()), held = sha && assets().find(a => a.sha === sha);
  if (held) return held;
  const name = freeName(`${hint}-${file.name}`, hint);
  const made = await apiJson(connected(`/assets/${encodeURIComponent(name)}/content?name=${encodeURIComponent(file.name)}`), { method: 'PUT', headers: { 'Content-Type': 'application/octet-stream' }, body: file });
  await readWorkbench();
  return byRef(refOf(made)) || made;
}

/** A record of the page's own: `sure` refuses to write over what somebody else has changed meanwhile. */
async function saveJson(asset, filename, payload, sure = null) {
  const data = toBase64(new TextEncoder().encode(JSON.stringify(payload, null, 2)));
  const write = () => {
    const was = assets().find(a => a.asset === asset);
    if (sure !== null && (was?.sha || '') !== sure) throw Object.assign(new Error('запись изменена не здесь'), { foreign: true });
    return apiJson(connected('/assets/upload'), send('POST', { asset, name: filename, data_base64: data, expected: was?.sha || null, generation: was?.generation ?? null }));
  };
  let made;
  try { made = await write(); } catch (e) {
    if (e.status !== 409) throw e;
    await readWorkbench();
    made = await write();
  }
  await readWorkbench();
  return made;
}

// ---- the record of the game set ------------------------------------------------------------------------------------
async function readSet() {
  const { era } = S, kept = assets().find(a => a.asset === PACK);
  let data = null;
  if (kept) {
    const res = await fetch(fileUrl('companion', kept.file), { cache: 'no-store' });
    if (era !== S.era) return;
    if (!res.ok) throw new Error(`набор проекта не прочитан (${res.status})`);
    data = await res.json();
    if (era !== S.era) return;
  }
  if (!data?.slots?.length) await S.knowing;  // a set of its own needs no example, and the page does not wait for one
  if (era !== S.era) return;
  S.packSha = kept?.sha || '';
  S.pack = readPack(data, S.status?.presets?.[0]?.slots || []);
}

/** Writes go one after another, each with the record as it is at that moment. */
function saveSet() {
  const { era } = S;
  S.writes += 1;
  const go = async () => {
    if (era !== S.era || !S.pack) return;
    try { S.packSha = (await saveJson(PACK, `${PACK}.json`, { ...S.pack, schema: SCHEMA, updated_at: new Date().toISOString() }, S.packSha)).sha; } catch (e) {
      if (!e.foreign) throw e;
      await readSet();
      S.bench?.packCame();
      throw new Error('набор только что изменил агент. Показываю его версию, повторите свою правку');
    }
  };
  const mine = S.saving.catch(() => null).then(go);
  S.saving = mine;
  return mine.finally(() => { S.writes -= 1; });
}

// ---- what comes while the page stands open ---------------------------------------------------------------------------
const typing = () => /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '') && dom.bench.contains(document.activeElement);
function lookLater() { clearTimeout(S.timer); if (S.pid && !document.hidden) S.timer = setTimeout(lookAgain, LOOK_AGAIN); }

/** An agent works in the same project: its files and its changes of the set are seen here without a reload. */
async function lookAgain() {
  if (S.looking) return;
  const { era } = S;
  S.looking = true;
  try {
    const before = S.holds;
    await readWorkbench();
    if (era !== S.era) return;
    if (before !== S.holds || !readPacks.busy() && Date.now() - S.resourceAt > 30000) await readPacks();
    if (era !== S.era) return;
    const kept = assets().find(a => a.asset === PACK);
    if (S.pack && kept && kept.sha !== S.packSha && !S.writes && !typing()) { await readSet(); if (era === S.era) S.bench?.packCame(); }
  } catch (e) { /* the next look will tell */ } finally { S.looking = false; if (era === S.era) lookLater(); }
}

async function openProject(pid) {
  clearTimeout(S.timer);
  const era = S.era += 1;
  Object.assign(S, { pid, loading: Boolean(pid), info: null, workbench: null, holds: '', models: [], videos: [], packs: [], resources: [], sourceFiles: [], templates: [], resourceCard: null, resourceStamp: '', resourceAt: 0,
    resourceError: '', readingResources: Boolean(pid), rigChoices: new Map(), searching: { model: false, video: false }, unread: {}, large: {}, pack: null, packSha: '' });
  S.bench?.clear();
  paintHeader(); paintBanner();
  if (!pid) return;
  try {
    const [info] = await Promise.all([apiJson(connected('?only=sources')), readWorkbench(pid)]);
    if (era !== S.era) return;
    S.info = info;
    await readSet();
    if (era !== S.era) return;
    S.bench?.packCame();
  } catch (e) { if (era === S.era) toast(`Проект открыт не полностью: ${e.message}`, 'bad'); }
  if (era !== S.era) return;
  S.loading = false;
  paintHeader();
  ['model', 'video'].forEach(kind => search(kind));
  const requested = S.asked?.pid === pid && S.asked.card;
  if (requested) {
    await readPacks();
    if (era !== S.era) return;
    S.resourceCard = S.resources.find(r => r.thing === requested) || null;
  } else readPacks();
  if (era !== S.era) return;
  const first = !requested && firstLook();
  if (first) S.bench?.offer(first);
  lookLater();
}

/** What an empty scene shows: a clip of the set, or the character the set is made for. */
function firstLook() {
  const c = (S.pack?.slots || []).map(clipOf).find(Boolean), rig = byRef(S.pack?.riggedCharRef);
  return c ? { root: c.root, path: c.path, preferClip: c.clip } : rig ? { root: 'companion', path: rig.file } : null;
}

// ---- the bar: a menu under the name of the project --------------------------------------------------------------------
function paintHeader() {
  const busy = !S.pid || S.loading;
  setChildren(dom.header,
    el('label', { class: 'ms-project-field' }, 'Проект', el('select', { on: { change: ev => openProject(ev.target.value) } },
      S.projects.length ? S.projects.map(p => el('option', { value: p.id, selected: p.id === S.pid }, p.name || p.id)) : el('option', { value: '' }, S.listed ? 'Проектов нет' : 'Читаю список…'))),
    el('button', { type: 'button', class: 'bn-btn', disabled: busy, on: () => S.bench?.begin() }, 'Новое движение'),
    el('button', { type: 'button', class: 'bn-btn', on: () => S.bench?.toolbox() }, 'Инструменты'),
    el('button', { type: 'button', class: 'bn-btn', on: () => S.bench?.atlas() }, 'Атлас движений'),
    el('button', { type: 'button', class: 'bn-btn', disabled: busy, on: openPlan }, 'План действий'),
    el('button', { type: 'button', class: 'bn-btn', on: () => { S.bench?.menu(false); connections.open(); } }, 'Подключения инструментов'),
    el('button', { type: 'button', class: 'bn-btn', disabled: busy, title: 'Поискать новые модели и ролики в папках проекта', on: () => { readStatus(); if (S.unlisted) readProjects().then(() => { paintHeader(); paintBanner(); S.bench?.refresh(); }); ['model', 'video'].forEach(kind => search(kind)); readPacks(); S.bench?.refresh(); S.bench?.reread(); } }, 'Перечитать файлы проекта'));
}

function paintBanner() {
  const part = [...new Set(Object.values(S.unread).flat())], missed = part.length ? [...part, 'В списках может не хватать файлов: перечитай файлы проекта'] : [];
  const bad = [S.unlisted, S.trouble, ...missed].filter(Boolean).join('. '), says = bad || (S.projects.length || !S.listed ? '' : 'Проектов пока нет: подключите папку проекта в Студии.');
  dom.banner.hidden = !says;
  dom.banner.className = `ms-banner ${bad ? 'is-bad' : 'is-warn'}`;
  dom.banner.textContent = says;
}

async function openPlan() {
  const { pid } = S;
  try {
    const { openActionPlan } = await import('./action-plan-ui.mjs');
    if (pid !== S.pid || S.loading) return;
    await openActionPlan({ pid, projectName: projectName(), projects: S.projects, slots: S.pack.slots.map(s => ({ id: s.id, title: s.title })), request: apiJson,
      fileUrl: (id, path) => connected(`/file?root=companion&path=${encodeURIComponent(path)}`, id), sourceFileUrl: (id, root, path) => connected(`/file?root=${encodeURIComponent(root)}&path=${encodeURIComponent(path)}`, id),
      onOpenSlot: id => { if (pid === S.pid) S.bench.openState(id); } });
  } catch (e) { toast(`План действий не открылся: ${e.message}`, 'bad'); }
}

const projectName = () => S.projects.find(p => p.id === S.pid)?.name || S.pid || 'Проект не выбран';
/** A ready figure lies next to this page, everything else in the project. */
const fileUrl = (root, path) => (root === 'figures' ? `figures/${encodeURIComponent(path)}` : connected(`/file?root=${encodeURIComponent(root)}&path=${encodeURIComponent(path)}`));

// ---- what the bench asks of the Studio ----------------------------------------------------------------------------------
const engineField = operation => (S.workbench?.operations || []).find(o => o.id === operation)?.params?.properties?.engine;
/** Files in work after those already ``listed``. A copy the project has a newer file for is not offered: the file itself stands instead of it. */
const mine = (pattern, listed) => assets().filter(a => pattern.test(a.file || '')).map(a => a.behind || { source: 'companion', path: a.file })
  .filter(f => !listed.some(l => l.source === f.source && l.path === f.path)).map(f => ({ ...f, name: fileName(f.path) }));

const environment = {
  el, setChildren, toast, projectName, fileUrl, importFile, first: firstLook,
  /** The file this page was opened for from another section, told once. */
  asked: () => { const { asked } = S; S.asked = null; return asked?.pid === S.pid ? asked : null; },
  pid: () => S.pid,
  stageHost: () => dom.stageHost,
  /** The connections open at the one that is asked for: `key` of a program or of its place in the settings. */
  openConnections: key => { S.bench.menu(false); connections.open(key); },
  openTool: tool => { if (window.parent !== window) window.parent.postMessage({ type: 'bb-open-tool', tool, project: S.pid }, location.origin); else toast('Откройте «Лицо из видео» в списке инструментов Студии.'); },
  showMenu: on => { dom.app.classList.toggle('show-menu', on); },
  stem: name => stem(name, 'clip'),
  status: () => S.status, knowing: () => S.knowing,
  figures: () => S.figures,
  presets: () => S.status?.presets || [],
  pack: () => S.pack,
  savePack: saveSet,
  studio: (action, payload) => act('motion-studio', action, payload),
  // movements, verdicts and remarks are the review board's own records
  board: (action, payload) => act('review-board', action, payload),
  request: apiJson,
  connected,
  jobs: {
    list: async limit => (await apiJson(connected(`/jobs?limit=${limit}`))).jobs,
    start: (operation, inputs, params, key, binding) => apiJson(connected('/jobs'), send('POST', { operation, inputs, params, ...(!binding && S.resourceCard?.thing.startsWith('t-') ? { thing: S.resourceCard.thing } : {}), ...(key ? { key } : {}), ...(binding ? { binding } : {}) })),
    cancel: id => apiJson(connected(`/jobs/${encodeURIComponent(id)}/cancel`), { method: 'POST' }),
    // «Не ждать»: only a job that waits for memory; a turn is waited out
    waitsForRoom: job => job.status === 'queued' && !!job.progress?.waiting && job.progress.waiting !== 'turn',
    hurry: id => apiJson(connected(`/jobs/${encodeURIComponent(id)}/hurry`), { method: 'POST' }),
    kept: name => assets().find(a => a.asset === name),
    keep: async (id, output, name, binding) => {
      const pid = S.pid;
      const made = await apiJson(connected(`/jobs/${encodeURIComponent(id)}/keep`, pid), send('POST', { output, asset: freeName(name, 'motion'), ...(binding ? { binding } : {}) }));
      if (pid === S.pid && made.resource_warning?.message)
        toast('Файл сохранён без привязки к карточке. ' + made.resource_warning.message, 'bad');
      await readWorkbench(pid);
      return (pid === S.pid && byRef(refOf(made))) || made;
    },
  },
  engines: operation => {
    const field = engineField(operation), problem = (S.workbench?.operations || []).find(o => o.id === operation)?.problem;
    const told = new Map([...(S.status?.pipelines || []).flatMap(p => p.steps || []).flatMap(s => s.engines || []), ...(S.status?.pieces || [])].map(e => [e.id, e]));
    const own = new Map((S.status?.stages?.motion || []).filter(p => p.engine && p.operation === operation).map(p => [p.engine, p]));
    // one short text of an engine for the tiles and for the list of instruments; its own long one is for whoever set it up
    const tools = (S.status?.toolbox || []).flatMap(g => g.tools), short = new Map(tools.map(t => [t.id, t.gives]));
    // what an engine lacks is said there in the words of the screen; the server's own answer ends with a command for a terminal
    const lacks = new Map(tools.filter(t => t.state === 'off' && t.says).map(t => [t.id, t.says])), plain = (id, said) => said && (lacks.get(id) || said.replace(/\s*\(buildbible runtime set [^)]*\)/, ''));
    // till the answer comes nobody knows whether an engine is ready and what it needs: it is shown, but not offered
    const unknown = S.status ? '' : S.trouble ? 'Не знаю, готов ли он: нажмите «Перечитать файлы проекта»' : 'Узнаю, готов ли он на этом компьютере…';
    return problem ? [] : (field?.enum || []).map(id => ({ id, title: field.enum_titles?.[id] || id, about: short.get(id) || field.enum_about?.[id] || told.get(id)?.about || (own.get(id)?.ready ? own.get(id).detail : '') || '', bodies: field.enum_for?.[id] || null,
      waits: !S.status && !S.trouble, off: unknown || plain(id, told.get(id)?.problem || (own.get(id) && !own.get(id).ready ? own.get(id).detail : '') || ''), needs: own.get(id)?.inputs || [], kind: told.get(id)?.kind || '', seconds: told.get(id)?.seconds || null }));
  },
  engineOf: (operation, wanted) => { const field = engineField(operation); return field?.enum?.includes(wanted) ? wanted : field?.default; },
  /** The file of an asset by its reference, also of one that has only just appeared. */
  fileOf: async ref => { if (!byRef(ref)) await readWorkbench(); const kept = byRef(ref); if (!kept) throw new Error('файл не найден в проекте'); return kept.file; },
  uploadRef: async (file, hint) => refOf(await upload(file, hint)),
  keepFile: async (file, hint) => (await upload(file, hint)).file,
  /** The window «В карточку вещи» of the Studio: gives what was saved, null when it was closed. Without the Studio around there is none. */
  toThing: window.parent === window ? null : (sources, text = '', thing = null) => new Promise(done => {
    S.keeping?.(null);
    S.keeping = done;
    window.parent.postMessage({ type: 'bb-save-to-thing', project: S.pid, sources, text, thing }, location.origin);
  }),
  forCard: card => {
    if (S.resourceCard?.thing === card?.thing && S.resourceCard?.name === card?.name) return;
    S.resourceCard = card || null;
    const tools = S.templates.find(t => t.kind === card?.kind)?.tools || [];
    window.parent.postMessage({ type: 'bb-thing-context', project: S.pid,
      thing: card ? { id: card.thing, source: card.source, name: card.name, kind: card.kind, tools } : null }, location.origin);
  },
  openThing: (thing, step) => window.parent.postMessage({ type: 'bb-open-thing', project: S.pid, thing, step }, location.origin),
  saveJson: (asset, filename, payload) => saveJson(stem(asset, 'bench'), filename, payload),
  // the Studio around this page opens its own form of an errand; without it the text goes to the clipboard
  askAgent: async text => {
    if (window.parent !== window) { window.parent.postMessage({ type: 'bb-ask-agent', project: S.pid, note: text }, location.origin); return true; }
    try { await navigator.clipboard.writeText(text); } catch (e) { return false; }  // the browser keeps the clipboard to itself: the bench shows the text
    toast('Поручение скопировано: вставьте его агенту.');
    return true;
  },
  // the search begins when the project itself is read: till then an empty list says nothing
  refreshResources: readPacks,
  files: () => ({ models: [...S.packs, ...S.models, ...mine(MODEL, S.models)], videos: [...S.videos, ...mine(VIDEO, S.videos)], assets: assets(),
    resources: S.resources, sourceFiles: S.sourceFiles || [], templates: S.templates, readingResources: S.readingResources, rigChoices: S.rigChoices, resourceError: S.resourceError,
    large: S.large.model, searching: S.loading || S.searching.model || S.readingResources, searchingVideo: S.loading || S.searching.video }),
};

// ---- the life of the page -------------------------------------------------------------------------------------------------
const connections = (() => {
  dom.app = document.getElementById('ms-app');
  dom.header = el('header', { class: 'ms-header bn-forms', 'aria-label': 'Проект и подключения' });
  dom.banner = el('div', { hidden: true, role: 'status' });
  dom.bench = el('section', { class: 'bench', hidden: true, 'aria-label': 'Станок анимации' });
  dom.stageHost = el('div', { class: 'ms-stage-host' });
  dom.app.append(dom.header, dom.banner, dom.bench);
  return mountConnections({ host: dom.app, status: () => S.status, values: () => S.runtimes, reload: readStatus });
})();

function openBench() {
  dom.bench.appendChild(dom.stageHost);  // the scene measures its place: it is made in the page and moved by the bench
  S.stage = new Stage3D(dom.stageHost);
  S.bench = mountBench(dom.bench, environment);
  dom.app.classList.remove('is-waiting');
  S.bench.open(S.stage);
  fetch('figures/figures.json').then(r => r.json()).then(d => { S.figures = d.figures || []; S.bench.refresh(); }).catch(() => {});
}

async function start() {
  const query = new URLSearchParams(location.search), asked = query.get('project') || '', [, root, path] = /^([^:]+):(.+)$/.exec(query.get('open') || '') || [];
  const card = query.get('card');
  if (path || card) S.asked = { pid: asked, root, path, card, resourceKind: query.get('resource_kind') || '', role: query.get('role') || '', sha256: query.get('sha256') || '' };
  // What the tools of this computer are able to do is found out for seconds, on a busy computer for half a minute: the
  // project is opened meanwhile, and what depends on the answer is drawn when it comes.
  readStatus();
  const listed = readProjects();
  if (!asked) await listed;
  await openProject(asked || S.projects[0]?.id || '');
  try { openBench(); } catch (e) {
    dom.app.querySelector('.ms-wait').textContent = `3D-сцена не открылась: ${e.message}. Проверьте, что в браузере включено аппаратное ускорение, и обновите страницу.`;
  }
  await listed;
  if (asked && S.projects.length && !S.projects.some(p => p.id === asked)) await openProject(S.projects[0].id); else { paintHeader(); paintBanner(); }
}

document.addEventListener('visibilitychange', () => { if (document.hidden) clearTimeout(S.timer); else if (S.pid) lookAgain(); });
window.addEventListener('message', ev => {
  if (ev.source !== window.parent || ev.origin !== location.origin || ev.data?.type !== 'bb-saved-to-thing') return;
  S.keeping?.(ev.data.result || null);
  S.keeping = null;
  if (ev.data.result) readPacks();
});
window.addEventListener('pagehide', ev => { if (ev.persisted) return; clearTimeout(S.timer); S.bench?.dispose(); S.stage?.dispose(); });
start();
