// «Текстуры» (V-170): the library, the editor of a seamless tile and the set of maps of a material — three modes over one project.
// This file holds what they share: what the project has, one 3D window, and the way of a texture from one mode to another.
import { api, bar, count, el, projectOf, remembered, setChildren, stem, toast } from '/static/kit/kit.mjs';
import { pageTakes } from '/static/kit/work.mjs';
import { editorMode } from './editor.mjs';
import { libraryMode } from './library.mjs';
import { materialMode } from './material.mjs';
import { reviewMode } from './review.mjs';
import * as R from './rules.mjs';
import { forgePage, modelRequest } from './forge.mjs';
import { materialScene } from './scene.mjs';

const asked = new URLSearchParams(location.search), project = projectOf(asked.get('project') || ''), memory = remembered(`bb-textures:${project.scope}`), root = document.getElementById('app');
let cardMap = null;
let toOpen = asked.get('open') || '';  // the file the Studio has opened this page for: «companion:…» or «product:…»
const modes = {};
const forge = forgePage(project);
// A file dropped from disk and the UV editor session cannot be restored from project paths.
function updateUnsaved() {
  const localFile = ['editor', 'material'].some(id => modes[id]?.has && !app.kept[id]?.last);
  document.documentElement.dataset.unsaved = String(localFile || forge.opened);
}
const initialModel = modelRequest(toOpen);
if (initialModel) toOpen = '';

const app = {
  project, kept: memory.value, scene: materialScene(), mode: !project.id ? 'review' : R.MODES.some(m => m[0] === memory.value.mode) ? memory.value.mode : 'library',
  data: null, read: null, failed: '', entries: [], packs: [], folders: [], kinds: { surfaces: [], materials: [] }, presets: {}, jobs: [], ops: {},
  keep(part, value) { app.kept[part] = value; memory.keep(app.kept); updateUnsaved(); },
  act: (action, payload) => project.act(R.TOOL, action, payload),
  find: key => app.entries.find(e => e.key === key) || app.packs.find(e => e.key === key) || null,
  /** The address of a file of an entry; ``small`` — a copy no larger than so many pixels. */
  url: (e, path, small = 0) => cardMap && R.rootOf(e) === cardMap.root && R.pathOf(path) === cardMap.path
    ? cardMap.url : project.url(R.rootOf(e), R.pathOf(path), small ? `&small=${small}` : ''),
  /** A file of an entry as something a job is given. */
  source: (e, path = e.path) => ({ title: e.name, root: R.rootOf(e), path: R.pathOf(path), url: app.url(e, path), ...(e.ref && path === e.path ? { ref: e.ref } : {}) }),
  fits: f => f.type.startsWith('image/') || R.PICTURE_FILE.test(f.name),
  fileStem: words => stem(words, 'texture'),
  thrown: () => { try { return JSON.parse(localStorage.getItem(`bb-textures-thrown:${project.id}`)) || []; } catch (e) { return []; } },
  throwAway(job) { try { localStorage.setItem(`bb-textures-thrown:${project.id}`, JSON.stringify([...app.thrown(), job].slice(-60))); } catch (e) { /* it is shown again next time */ } },

  /** ``seen`` is called once the pictures are on the page: what stands on them does not wait for the rest. */
  async load(seen = null) {
    if (toOpen && !cardMap) {
      cardMap = await project.resourceFile('textures');
      if (cardMap) cardMap.url = URL.createObjectURL(cardMap.file);
    }
    // The pictures do not wait for what the computer can do and for the finished jobs: that is asked for beside and told when it comes.
    const beside = Promise.all([app.act('presets').then(a => a.presets, () => ({})), project.workbench().catch(() => ({})), api(`${project.base}/jobs?limit=200`).catch(() => ({}))]);
    const first = !app.data, files = api(`${project.base}/conveyor/packages`).then(d => d.files, () => []);
    let stood = false;
    const stand = async (data, { same = false } = {}) => {
      if (same) return;
      const packs = await files;
      Object.assign(app, { data, failed: '', entries: data.entries, folders: data.folders, kinds: data.kinds, packs: R.ofPacks(packs.filter(f => f.kind === 'image' && f.role.startsWith('maps.'))) });
      tools.chip(count(R.listed(app.entries).length + app.packs.length, 'текстура', 'текстуры', 'текстур'));
      for (const m of Object.values(modes)) m.paint();
      if (!stood) { stood = true; seen?.(); }
    };
    // The first time the library stands as it was last time; a page opened for a file waits for the list that surely has it.
    const reading = first && !toOpen ? project.lately(R.TOOL, 'library', {}, stand) : app.act('library').then(stand);
    app.read = reading.catch(() => {});  // whoever writes into the library waits until it is as it is now
    await reading;
    const [presets, bench, jobs] = await beside, operations = new Map((bench.operations || []).map(o => [o.id, o]));
    Object.assign(app, { presets, jobs: project.jobs(jobs.jobs || []) });
    for (const id of [R.TILE, R.MATERIAL, R.UPSCALE]) app.ops[id] = operations.get(id) || { problem: 'Этой операции нет в вашей BuildBible' };
    for (const m of Object.values(modes)) if (m.told) m.told(); else m.paint();
  },

  show(key) { tools.go('library'); modes.library.reveal(key, true); },
  /** A texture on the table of the editor; ``version`` — with the picture and the settings it was made of. */
  async openEditor(e, version = null) {
    tools.go('editor');
    const tile = e.own === 'tile', made = version?.operation === R.TILE && version.inputs.image;
    const given = made && await input(made);
    if (given) { await modes.editor.open(given, { params: version.params, title: e.name, from: e.key, into: tile ? e.key : null }); return; }
    if (made) toast('Картинки, из которой сделана эта версия, больше нет: открыта сама плитка', true);
    await modes.editor.open(version && !version.now ? { title: e.name, root: 'companion', path: version.path, url: project.url('companion', version.path), ref: tile ? `${e.asset}@${version.sha}` : undefined } : app.source(e), { title: R.calledOf(e), from: e.key, into: tile ? e.key : null, whole: tile || e.meta.seamless === true });
  },
  async openMaterial(e, version = null) {
    tools.go('material');
    const about = { title: R.calledOf(e), from: e.key, size: Number(e.meta.tile_size_m) || 0, into: e.own === 'material' ? e.key : null, version: version?.v || 0 };
    const v = version || (e.own === 'material' ? e.versions.find(x => x.now) : null);
    if (v?.operation === R.MATERIAL) {
      const given = await Promise.all(Object.entries(v.inputs).map(async ([role, one]) => [role, await input(one)]));
      if (given.length && given.every(([, source]) => source)) { await modes.material.open(Object.fromEntries(given), { ...about, params: v.params }); return; }
      toast('Картинок, из которых собрана эта версия, больше нет: открыты её готовые карты', true);
    }
    const own = { basecolor: app.source(e, v?.path || e.path) };
    for (const [role, path] of Object.entries(v?.maps || e.maps || {})) if (R.WORN.has(role)) own[role] = { ...app.source(e, path), title: path.split('/').pop() };
    if (e.own === 'material') delete own.orm;  // it is made of the three beside it
    await modes.material.open(own, { ...about, down: Boolean(e.down) });
  },
  openSource(source) { if (app.mode === 'material') modes.material.open({ basecolor: source }, { title: R.bare(source.title) }); else modes.editor.open(source); },
  /** Painting over a part of the picture: these operations have a window of their own in the Studio. */
  async openMask(e) {
    try { parent.postMessage({ type: 'bb-workbench-open-ops', operation: 'texture-fill', inputs: { image: await project.asset(app.source(e)) } }, location.origin); } catch (x) { toast(x.message, true); }
  },
};

/** What a version was made of, as a source: a file in work, or an output of another job. */
async function input({ ref, path }) {
  if (path) return { title: path.split('/').pop(), root: 'companion', path, url: project.url('companion', path), ref };
  const of = /^job:([^/]+)\/([^@]+)@/.exec(ref || '');
  if (!of) return null;
  try { const job = await project.job(of[1]), made = project.made(job, of[2], of[2]); return { ...made, root: 'companion' }; } catch (e) { return null; }
}

function turnTo(id) {
  forge.show(id === 'forge');
  updateUnsaved();
  root.hidden = id === 'forge';
  if (root.hidden) return;
  app.mode = id; app.keep('mode', id);
  setChildren(root, modes[id].node);
  modes[id].shown();
}
const tools = bar({ chip: 'мастерская', modes: project.id ? [...R.MODES, ['forge', 'UV и PBR']] : [['review', 'Сверка']], active: app.mode, pick: turnTo, refresh: () => project.id ? app.load().catch(e => toast(e.message, true)) : modes.review.paint() });
pageTakes(app.fits, (file, all) => { if (app.mode === 'library') modes.library.bring(all); else if (app.mode === 'review') modes.review.drop(all); else app.openSource({ title: file.name, file, url: URL.createObjectURL(file) }); }, () => toast('Сюда подходят картинки: PNG, JPG или WebP', true));

/** The file the page was opened for: an entry of the library, or the picture alone when the library does not show it. */
function openAsked() {
  if (!toOpen) return;
  const path = R.pathOf(toOpen), kept = toOpen.startsWith('companion:'), found = [...app.entries, ...app.packs].find(e => (R.rootOf(e) === 'companion') === kept && (R.pathOf(e.path) === path || (e.pack && Object.values(e.maps || {}).some(p => R.pathOf(p) === path))));
  toOpen = '';
  if (found) { app.show(found.of ? app.entries.find(e => e.path === found.of)?.key || found.key : found.key); return; }
  const name = path.split('/').pop(), of = /^packages\/([^/]+)\/v(\d+)\//.exec(path), one = { key: `alone:${path}`, path, name, folder: '', surfaces: [], material: null, signed: true, meta: {}, width: null, height: null, bytes: 0, at: '', alone: true, ...(kept ? { own: 'file' } : {}), ...(of ? { pack: { name: 'карточка вещи', thing: of[1], version: Number(of[2]), state: '' }, ref: `pack:${of[1]}@${of[2]}/${name}` } : {}) };
  app.packs.unshift(one); app.show(one.key);
}

let restored;
modes.review = reviewMode(app);
if (!project.id) turnTo('review');
else {
  Object.assign(modes, { library: libraryMode(app), editor: editorMode(app), material: materialMode(app) });
  turnTo(app.mode);
  if (initialModel) { tools.go('forge'); forge.open(initialModel).catch(e => toast(e.message, true)); }
  let stood = null;
  restored = app.load(() => {
    stood = (async () => { openAsked(); for (const m of ['editor', 'material']) if (!modes[m].has) await modes[m].restore(); })();
  }).then(async () => {
    await stood;
    modes.library.desk.resume(app.jobs, { library: R.UPSCALE });
  }, e => { app.failed = e.message; if (app.data) toast(e.message, true); for (const m of Object.values(modes)) m.paint(); });
}

// Files are shared by identity within this project. Re-entering a mode with the
// same inputs must not reset its crop, recipe, history or local model.
const packetAt = new Map();
function localSource(file) {
  return { exchanged: true, title: file.name, file, url: URL.createObjectURL(file) };
}
async function asFile(role, source) {
  if (source.file) return source.file;
  if (source.url) {
    const response = await fetch(source.url);
    if (!response.ok) throw Error('Не удалось получить карту «' + source.title + '».');
    const blob = await response.blob();
    return new File([blob], source.path.split('/').pop(), { type: blob.type });
  }
  const blob = await new Promise(resolve => source.toBlob(resolve, 'image/png'));
  if (!blob) throw Error('Не удалось прочитать карту «' + R.slotWords(role) + '».');
  return new File([blob], role + '.png', { type: blob.type });
}
async function mapFiles(sources) {
  return Object.fromEntries(await Promise.all(Object.entries(sources).map(async ([role, value]) => [role, await asFile(role, value)])));
}
window.BBModeExchange = {
  pause(hidden) { app.scene.pause(hidden); forge.pause(hidden || !forge.visible); },
  async capture(target, mode, previous) {
    await restored;
    if (forge.visible) return (await forge.adapter()).capture(target, mode, previous);
    const id = app.mode;
    if (id === 'library') {
      const entry = modes.library.picked();
      if (!entry) return previous;
      const sources = { basecolor: app.source(entry) };
      for (const [role, path] of Object.entries(entry.maps || {})) if (R.WORN.has(role)) sources[role] = app.source(entry, path);
      const packet = { ...previous, maps: await mapFiles(sources) };
      return packet;
    }
    const current = modes[id];
    if (!current?.has || !current.transfer) return previous;
    const mark = current.revision();
    if (packetAt.get(id)?.mark === mark) return previous;
    const maps = await mapFiles(await current.transfer());
    const packet = { ...previous, maps: id === 'editor' ? { ...previous?.maps, ...maps } : maps };
    packetAt.set(id, { packet, mark });
    return packet;
  },
  async receive(packet, mode) {
    await restored;
    const maps = packet?.maps || {};
    const file = maps.basecolor || maps.height;
    const id = mode || (packet?.model ? 'forge' : file ? 'material' : app.mode);
    const current = modes[id];
    const prior = packetAt.get(id)?.packet;
    if (id === 'forge') {
      const visible = forge.visible;
      forge.show(true);
      try { if (packet) await (await forge.adapter()).receive(packet, id); }
      catch (error) { forge.show(visible); throw error; }
    } else if (file && prior !== packet) {
      if (id === 'editor' && (prior?.maps?.basecolor || prior?.maps?.height) !== file) {
        if (!await current.open(localSource(file), { whole: true })) throw Error('Редактор не открыл карту.');
        packetAt.set(id, { packet, mark: current.revision() });
      }
      if (id === 'material') {
        const accepted = Object.entries({ ...maps, basecolor: file }).filter(([role]) => R.WORN.has(role));
        const replace = !current.has || !prior || (prior.model !== packet.model && prior.model && packet.model)
          || (prior.maps?.basecolor !== file && accepted.every(([role, image]) => prior.maps?.[role] !== image));
        const changed = accepted.filter(([role, image]) => replace || prior.maps?.[role] !== image);
        const removed = Object.keys(prior?.maps || {}).filter(role => role !== 'basecolor' && R.WORN.has(role) && !maps[role]);
        if (changed.length || removed.length) {
          const sources = Object.fromEntries(changed.map(([role, image]) => [role, localSource(image)]));
          await current.patch(sources, replace, removed);
          packetAt.set(id, { packet, mark: current.complete() ? current.revision() : null });
        }
      }
      if (id === 'review') {
        await current.compare(file);
        packetAt.set(id, { packet });
      }
    }
    tools.go(id);
  },
};
