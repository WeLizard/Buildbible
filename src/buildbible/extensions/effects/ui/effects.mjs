// «Эффекты» (V-145, V-168): a workshop of dust, sparks, smoke and signs — recipes, layers in time, a stand to try them on, a file for the engine.
// This file holds what the panels share: the effect in work, the recipe looked at over it, the steps back, and what is kept in the project.
import { bar, count, el, projectOf, remembered, setChildren, stem, toast } from '/static/kit/kit.mjs';
import { pageTakes, question } from '/static/kit/work.mjs';
import { admix, matterOf, remix } from './admix.mjs';
import { partDoc } from './aim.mjs';
import { clamp, emptyEffect, fitLayer, freeBirths, newLayer, PLAIN, readEffect, round, schemaOf, Steps } from './effect.mjs';
import { newSheet, runIn } from './sheets.mjs';
import { sheetNamed } from './motion.mjs';
import { ID } from './camera.mjs';
import { elementsPanel } from './elements.mjs';
import { copyRow, groupAt, groupOf, mixIn, moveTo, rowOf, rowsOf, tidyKits } from './kits.mjs';
import { turnKnobs } from './knobs.mjs';
import { placeAt } from './drawing.mjs';
import { FORMAT } from './format.mjs';
import { movesOf } from './keys-panel.mjs';
import { layerPanel, layersPanel } from './layers.mjs';
import { picturesPanel, recipesPanel } from './library.mjs';
import { layerPreviews } from './previews.mjs';
import { trailPoint } from './particles.mjs';
import * as R from './rules.mjs';
import { scenePanel } from './scene.mjs';
import { timelinePanel } from './timeline.mjs';
import { layout } from './layout.mjs';
import { nodeEditor } from './node-editor.mjs';
import { nodeList } from './node-list.mjs';
import { putStart } from './starts.mjs';
import { studio } from './studio.mjs';
import { resolveCues } from './cues.mjs';
import { topRow } from './top.mjs';

const asked = new URLSearchParams(location.search), project = projectOf(asked.get('project') || ''), memory = remembered(`bb-effects:${project.scope}`), root = document.getElementById('app');
const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
let turn = 0, painting = false, read = 0;   // the last effect asked for; a repaint is on its way; when the library was read
let sent = 0, heard = 0, tight = '';     // which reading of the library was asked for last and which has come; a layer got fewer particles than it asked for

/** An effect as the page holds it. ``key`` — where it lies in the library, ``id`` — it was made here, ``saved`` — what it was like when it was
 *  opened or kept, ``name`` — how the engine calls it, ``home`` — the folder its pictures are looked for from. */
const newDoc = told => ({ key: '', id: '', title: 'Новый эффект', name: '', named: false, home: '', about: '', at: 0, surface: [], versions: [], ...told });
/** What a step back brings back: the folder of pictures goes with the layers. */
const stepOf = doc => ({ effect: doc.effect, home: doc.home });

const app = {
  project, kept: memory.value, data: null, failed: '', pictures: new Map(), panels: [],
  work: null, trial: null, dirty: false, steps: null, chosen: '', saving: false, coming: '',
  opened: new Set(), time: 0, playing: !still, speed: 1, loop: true, held: null, background: 'dark', tune: { base: null, by: { ...PLAIN } }, hand: null,
  keep(part, value) { app.kept[part] = value; memory.keep(app.kept); },
  act: (action, payload) => project.act(R.TOOL, action, payload),

  // ---- the library ----
  async load(fresh = false) {
    const mine = sent += 1;
    read = Date.now();
    try {
      const got = await app.act('library', { fresh });
      if (mine < heard) return;   // a later one has come already
      heard = mine; app.data = got; app.failed = '';
      app.pictures = new Map(app.data.pictures.map(p => [R.pictureKey(p.home, p.path), p]));
      tools.chip(count(app.data.recipes.length, 'рецепт', 'рецепта', 'рецептов'));
    } catch (e) { if (mine < heard) return; app.failed = e.message; if (app.data) toast(e.message, true); }
    app.show();
  },
  picture: (path, home = app.now().home) => app.pictures.get(R.pictureKey(home, path)) || null,
  /** ``small`` — a copy no larger than so many pixels; the time of the file is in the address: another picture under the same name is another address. */
  url: (p, small = 0) => project.url(p.root, p.file, `${small ? `&small=${small}` : ''}&at=${p.at}`),
  address: path => { const p = app.picture(path); return p ? app.url(p) : ''; },

  // ---- what is on the scene ----
  now: () => app.trial || app.work,
  linked: id => app.now().effect.cues?.some(c => c.to === id),
  layer: () => app.now().effect.layers.find(l => l.id === app.chosen) || null,
  /** The group in hand (kits.mjs), when it is a group and not one layer. */
  group: () => groupAt(app.now().effect, app.chosen),
  /** The effect as it was before the hand has touched it: what is pulled and stretched is counted from it. */
  before: () => app.steps.still.effect,
  /** A recipe is only looked at while the effect under it has changes nobody has kept. */
  locked: () => Boolean(app.trial) && (app.dirty || Boolean(app.trial.part)),
  choose(id) {
    if (app.chosen === id) return;
    app.chosen = id; const l = app.layer(), row = l && groupOf(l) && rowOf(app.now().effect, id);
    if (row && !row.layer) app.opened.add(row.id);   // a layer in hand is seen in the list
    app.show();
  },
  /** Opens a group in the list and on the line of time, or folds it. */
  unfold(id) { if (app.opened.delete(id)) { if (app.layer() && groupOf(app.layer()) === id) app.chosen = id; } else app.opened.add(id); app.show(); },
  /** Everything is drawn anew at the next frame, however many changes there were. */
  show() { if (painting) return; painting = true; requestAnimationFrame(() => { painting = false; for (const p of app.panels) p.paint(); }); },

  /** Changes the effect in work. ``live`` — the hand has not let go yet: the step is made by ``commit``; ``tune`` — one of the four sliders;
   *  ``hand`` — one of the knobs of the right side; ``mixes`` — what is mixed in is told by this very change. */
  edit(how, { live = false, tune = false, hand = false, mixes = false } = {}) {
    if (app.locked()) return false;
    if (app.trial) app.adopt();
    const were = app.work.effect.layers.length;
    try {
      const made = how(app.work.effect); if (made?.layers) app.work.effect = made;
      tidyKits(app.work.effect); resolveCues(app.work.effect); freeBirths(app.work.effect);
      if (!tune && !mixes) remix(app.work.effect, app.before());
      tight = fitLayer(app.work.effect, app.work.effect.layers.length > were ? newest(app.work.effect, app.before()) : app.chosen) || tight;
    } catch (e) { toast(e.message, true); app.revert(); return false; }
    if (!tune) app.tune = { base: null, by: { ...PLAIN } };
    if (!hand) app.hand = null;
    app.time = Math.min(app.time, app.work.effect.duration);
    if (live) app.show(); else app.commit();
    return true;
  },
  commit() {
    if (tight) toast(tight, true);
    tight = ''; app.steps.push(stepOf(app.work)); app.weigh();
  },
  /** A knob of what is in hand is turned: {size: 2}. All of them count from what it was like before the first of them was touched; that is forgotten with any other change. */
  turn(by) {
    const id = app.group()?.id || app.layer()?.id || '', was = app.hand?.id === id ? app.hand : { id, base: structuredClone(app.now().effect), by: {} }, next = { ...was.by, ...by };
    if (!app.edit(effect => turnKnobs(effect, was.base, id, next), { live: true, hand: true })) return false;
    app.hand = { ...was, by: next };
    return true;
  },
  /** As it was before the knobs. */
  unturn() { const was = app.hand; if (was && app.edit(effect => turnKnobs(effect, was.base, was.id, {}), { live: true, hand: true })) { app.hand = null; app.commit(); } },
  revert() { tight = ''; Object.assign(app.work, app.steps.now); app.tune = { base: null, by: { ...PLAIN } }; app.hand = null; app.show(); },
  step(on) {
    if (app.trial || !(on ? app.steps.canOn : app.steps.canBack)) return;
    Object.assign(app.work, on ? app.steps.on() : app.steps.back()); app.tune = { base: null, by: { ...PLAIN } }; app.hand = null;
    app.time = Math.min(app.time, app.work.effect.duration); app.weigh();
  },
  /** Whether there is something to keep; the draft stays with this window whatever happens to the page. */
  weigh() { app.dirty = R.stateOf(app.work) !== app.work.saved; app.keep('work', app.work.effect.layers.length || app.work.id ? app.work : null); app.show(); },
  rename(title) { if (app.locked()) return; if (app.trial) app.adopt(); app.work.title = title; app.weigh(); },

  // ---- from one effect to another ----
  stand(doc) {
    app.chosen = ''; app.held = null; app.hand = null; app.tune = { base: null, by: { ...PLAIN } }; app.background = doc.effect.stage.background || 'dark';
    app.playing = !still; app.time = still ? Math.min(doc.at, doc.effect.duration) : 0;
    scene.fresh(doc); app.show();
  },
  take(doc) { doc.saved ??= R.stateOf(doc); app.work = doc; app.trial = null; app.steps = new Steps(stepOf(doc)); app.keep('trial', ''); app.weigh(); app.stand(doc); },
  /** The recipe looked at becomes the effect in work. */
  adopt() { app.work = app.trial; app.trial = null; app.steps = new Steps(stepOf(app.work)); app.keep('trial', ''); app.weigh(); },
  back() { const from = app.trial?.part; app.trial = null; app.keep('trial', ''); app.stand(app.work); if (from) { app.bareView(false); app.choose(from.id); } },
  /** One part of a shot by itself (aim.mjs), as a game gets it: it is looked at and taken out as a picture, a film, a file; the shot in work stays as it is. */
  apart(id, part) {
    if (app.trial && !app.locked()) app.adopt();
    const doc = newDoc(partDoc(app.now(), id, part)); doc.saved = R.stateOf(doc); app.trial = doc; app.stand(doc); app.bareView(true);
  },
  /** Opens an effect of the library; ``trial`` — over the one in work, which stays as it is. */
  async open(key, { version = null, trial = false } = {}) {
    const mine = turn += 1, before = R.stateOf(app.work);
    app.coming = key; app.show();
    try {
      const got = await app.act('open', { key, ...(version ? { version } : {}) });
      if (mine !== turn) return false;
      // the person may have gone on with the one in work while this one was on its way
      if (!trial && R.stateOf(app.work) !== before && (!(await app.spare()) || mine !== turn)) return false;
      const effect = readEffect(got.effect), { name = '' } = effect;
      delete effect.name;
      const doc = newDoc({ ...got, effect, name, named: Boolean(got.id), base: got.versions?.[0].v, first: got.title });
      if (trial) { doc.saved = R.stateOf(doc); app.trial = doc; app.keep('trial', key); app.stand(doc); } else app.take(doc);
      return true;
    } catch (e) { if (mine === turn) toast(e.message, true); return false; } finally { if (mine === turn) { app.coming = ''; app.show(); } }
  },
  /** Whether the effect in work may be put away: what is not kept is asked about. */
  async spare() {
    if (!app.dirty) return true;
    const said = await question(`Сохранить «${app.work.title}»?`, 'В эффекте есть правки, которых нет в библиотеке.', [['drop', 'Не сохранять'], ['keep', 'Сохранить', 'is-yes', 'save']]);
    return said === 'drop' || (said === 'keep' && app.save());
  },
  async openAside(key, version = null) { if (await app.spare()) await app.open(key, { version }); },
  /** «Создать из рецепта»: the one looked at is taken into work, its first layer in hand. */
  async begin() {
    const doc = app.trial;
    if (!doc || !(await app.spare()) || app.trial !== doc) return;
    turn += 1; app.coming = '';   // another one on its way is not wanted any more
    app.adopt(); app.choose(rowsOf(doc.effect)[0]?.id || '');
  },
  async fresh() {
    if (!(await app.spare())) return;
    turn += 1; app.coming = '';
    const effect = emptyEffect(app.data?.engine.family); delete effect.name;
    app.take(newDoc({ effect, first: '' }));
  },
  /** A file of an effect from this computer. Its pictures are looked for in every folder of the project that has some. */
  async bring(file) {
    let effect;
    try { effect = readEffect(JSON.parse(await file.text())); } catch (e) { toast(e instanceof SyntaxError ? `«${file.name}» не читается: это не файл эффекта` : e.message, true); return; }
    if (!(await app.spare())) return;
    turn += 1; app.coming = '';
    const wants = [...new Set(effect.layers.map(l => l.asset).filter(a => a && !R.common(a)))], found = id => wants.filter(a => app.pictures.has(R.pictureKey(id, a))).length;
    const home = wants.length ? (app.data?.homes || []).map(h => h.id).sort((a, b) => found(b) - found(a))[0] || '' : '', title = file.name.replace(/(\.vfx)?\.json$/i, ''), name = effect.name || title;
    delete effect.name;
    const doc = newDoc({ effect, title, first: title, name, home });
    doc.saved = '';   // it lies nowhere in the library yet
    app.take(doc);
  },

  /** Keeps the effect in the library: the next version of its own, or a new one. ``apart`` — a new one beside it. */
  async save({ apart = false } = {}) {
    if (app.saving || app.trial?.part) return false;
    if (app.trial && !app.dirty) app.adopt();
    const doc = app.work, own = doc.id && !apart, state = R.stateOf(doc);
    if (own && !app.dirty) return true;
    if (!doc.title.trim()) { toast('Назовите эффект', true); return false; }
    if (!doc.effect.layers.length) { toast('В эффекте пока нет ни одного слоя', true); return false; }
    app.saving = true; app.show();
    try {
      const effect = { ...doc.effect, stage: { ...doc.effect.stage, ...(app.trial ? {} : { background: app.background }) } };
      const got = await app.act('save', { title: doc.title, effect, name: apart ? '' : R.engineName(doc), home: doc.home, ...(own ? { id: doc.id, base: doc.base } : { from: doc.key || undefined }) });
      const same = R.stateOf(doc) === state;   // the person may have gone on while it was being written
      Object.assign(doc, { id: got.id, key: got.key, version: got.version, versions: got.versions, base: got.version, name: got.name, named: true, first: doc.title, ...(own ? {} : { file: '', recipe: '', packed: null }) });
      doc.saved = same ? R.stateOf(doc) : '';
      if (app.work === doc) app.weigh();
      app.load();
      return same;
    } catch (e) {
      if (e.status !== 409) { toast(e.message, true); return false; }
      await app.load(); app.saving = false;
      const there = app.data.own.some(o => o.id === doc.id), said = await question(there ? 'Эффект уже сохранил кто-то ещё' : 'Эффекта в библиотеке уже нет', e.message, [there && ['theirs', 'Открыть новую версию'], ['apart', 'Сохранить отдельно', 'is-yes', 'save']].filter(Boolean));
      if (said === 'theirs') { await app.open(doc.key); return false; }
      return said === 'apart' && app.save({ apart: true });
    } finally { app.saving = false; app.show(); }
  },
  /** The effect as a file; the engine of the project says the family of the format. */
  asFile() { const doc = app.now(); return { ...doc.effect, schema: schemaOf(app.data?.engine.family, doc.effect), name: R.engineName(doc) || stem(doc.title, 'effect'), stage: { ...doc.effect.stage, background: app.background } }; },

  // ---- layers ----
  /** Where a layer is at the second that is shown. */
  placeOf: l => (l.renderMode === 'trail3d' ? trailPoint : placeAt)(l, app.time),
  /** Puts the layers of an effect of the library over those of the one in work; the answer is the first of them, '' when it did not come out. */
  async mix(key) {
    if (app.locked() && key !== app.trial.key) return '';   // the recipe looked at may always go into the effect under it
    const doc = app.now();
    try {
      const got = key === app.trial?.key ? app.trial : await app.act('open', { key }), more = readEffect(got.effect), to = app.trial && key === app.trial.key ? app.work : doc;
      if (more.layers.some(l => l.asset && !R.common(l.asset)) && got.home !== to.home && to.effect.layers.some(l => l.asset && !R.common(l.asset))) throw new Error('Картинки этого эффекта лежат в другой папке, чем картинки твоего: вместе их не сложить.');
      if (to !== app.now()) app.back();
      if (app.now() !== to) return '';
      let first = '';
      if (!app.edit(effect => { first = mixIn(effect, more, got.title); if (more.layers.some(l => l.asset && !R.common(l.asset))) app.work.home = got.home; })) return '';
      app.choose(first); app.replay();
      return first;
    } catch (e) { toast(e.message, true); return ''; }
  },
  add(layer) { if (!app.edit(effect => { effect.layers.push(layer(effect)); })) return ''; app.choose(app.work.effect.layers.at(-1).id); return app.chosen; },
  /** The layer or the group in hand once more. */
  twin() { let made = ''; if (app.edit(effect => { made = copyRow(effect, app.chosen); }) && made) app.choose(made); },
  /** The second something new begins at: the one the line of time stands on; while it plays nobody has chosen one. */
  beginning: () => (app.playing || app.time > app.now().effect.duration - 0.02 ? 0 : round(app.time, 2)),
  /** Puts a ready layer, or a group of them, into the effect; the answer is what to hold. ``at`` — the point of the scene it stands on. */
  start(id, at = null) {
    const from = app.beginning(); let first = '';
    if (!app.edit(effect => { first = putStart(effect, id, from); if (at) moveTo(effect, first, at); })) return '';
    app.choose(first); app.time = from; app.playing = !still; app.show();
    return first;
  },
  /** The same from the library: it goes into the effect in work, whatever is looked at over it. */
  element(id, at = null) { if (app.trial) app.back(); return app.start(id, at); },
  async addPicture(p, x = 0, y = 0) {
    if (app.locked()) return;
    if (!R.near(p, app.now().home, app.now().effect.layers)) { toast('Эта картинка лежит в другой папке, чем остальные картинки эффекта. Добавьте её с компьютера', true); return; }
    const sheet = sheetNamed(p.name) || sheetNamed(p.path), words = p.name.replace(/[\s_-]*\d{1,2}[xх×]\d{1,2}$/i, '') || p.name; let run = false;
    if (sheet) { const doc = app.now(); try { const image = new Image(); image.src = app.url(p, 640); await image.decode(); run = runIn(image, sheet); } catch { /* seen later, when it opens: then it is a set of drawings */ } if (app.now() !== doc || app.locked()) return; }
    app.add(effect => { if (p.home) app.work.home = p.home; return sheet ? newSheet(effect, p.path, sheet, { run, x, y, words }) : newLayer(effect, p.path, x, y, words); });
  },
  /** Takes away a layer, a group or the camera; what stood under it comes into the hand. */
  drop(id) {
    if (id === ID) { app.dropCamera(); return; }
    const { effect } = app.now(), group = groupAt(effect, id), home = rowOf(effect, id), list = group || !home || home.layer ? rowsOf(effect) : home.layers, at = list.findIndex(l => l.id === id), gone = new Set(group ? group.layers.map(l => l.id) : [id]);
    if (at < 0) return;
    const done = group?.matter ? app.edit(e => admix(e, group.matter, 0), { mixes: true }) : app.edit(e => { e.layers = e.layers.filter(l => !gone.has(l.id)); });
    if (done) app.choose((list[at + 1] || list[at - 1])?.id || '');
  },

  play(on = !app.playing) { if (on && app.time >= app.now().effect.duration) app.time = 0; app.playing = on; app.show(); },
  replay() { app.time = 0; app.playing = true; app.show(); },
  seek(t) { app.playing = false; app.time = clamp(round(t), 0, app.now().effect.duration); app.show(); },
};

/** The last of the layers that were not there before: when there is no room for all, it gives way. */
const newest = (effect, was) => { const had = new Set(was.layers.map(l => l.id)); return effect.layers.findLast(l => !had.has(l.id) && !matterOf(l.id))?.id || ''; };

const effect = emptyEffect(); delete effect.name;
app.work = newDoc({ effect, first: '' }); app.work.saved = R.stateOf(app.work); app.steps = new Steps(stepOf(app.work));
app.moves = movesOf(app); app.previews = layerPreviews(app);
const tools = bar({ refresh: () => app.load(true) }), scene = scenePanel(app), time = timelinePanel(app, scene);

function keys(ev) {
  if (document.querySelector('dialog[open]')) return;
  const key = ev.key.toLowerCase(), held = ev.ctrlKey || ev.metaKey, at = ev.target.closest?.('input:not([type="range"]):not([type="checkbox"]), textarea, select');
  const done = act => { ev.preventDefault(); act(); };
  if (held && ev.code === 'KeyS') { done(() => { at?.blur(); app.save(); }); return; }
  if (at) return;
  if (held && (ev.code === 'KeyZ' || ev.code === 'KeyY')) done(() => app.step(ev.code === 'KeyY' || ev.shiftKey));
  else if (held) return;
  else if (key === 'escape') { if (app.narrow?.() || scene.escape()) ev.preventDefault(); }
  else if (key === ' ') { if (!ev.target.closest?.(':is(button, a, summary, input):focus-visible')) done(() => app.play()); }
  else if (ev.code === 'KeyR' && !ev.altKey) done(() => app.replay());
  else if (ev.code === 'KeyK' && !ev.altKey && app.now().effect.layers.length && !app.group()) done(() => app.moves.put());
  else if (ev.altKey && (key === 'arrowup' || key === 'arrowdown') && app.chosen) done(() => layers.move(key === 'arrowup' ? 1 : -1));
  else if ((key === 'delete' || key === 'backspace') && app.chosen && !ev.target.closest?.('input')) done(() => app.drop(app.chosen));
}
const layers = layersPanel(app);

async function start() {
  app.panels = [topRow(app), elementsPanel(app), recipesPanel(app), picturesPanel(app), scene, time, layers, layerPanel(app)];
  const [top, elements, recipes, pictures, , , list, one] = app.panels;
  setChildren(root, top.node, el('div', { class: 'ef-side is-left' }, elements.node, recipes.node, pictures.node), el('div', { class: 'ef-middle' }, scene.node, time.node), el('div', { class: 'ef-side is-right' }, list.node, one.node));
  const editor = nodeEditor(app), shell = layout(app, { root, top, elements, recipes, pictures, nodes: nodeList(app, editor) });
  app.panels.push(studio(app, scene, time, shell, editor), shell);   // the list of nodes asks the board, so the board goes first
  window.addEventListener('pagehide', e => { if (!e.persisted) { app.previews.dispose(); elements.dispose(); } });
  document.addEventListener('keydown', keys);
  pageTakes(f => /\.json$/i.test(f.name) || R.PICTURE.test(f.name), (file, all) => { if (/\.json$/i.test(file.name)) app.bring(file); else pictures.bring(all.filter(f => R.PICTURE.test(f.name))); }, () => toast('Сюда подходят картинки PNG и WebP и файлы эффектов .vfx.json', true));
  // pictures may have been put into the folder of the project meanwhile
  document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - read > 60000) app.load(); });
  const { work, trial } = app.kept;
  if (work?.effect) { try { app.work = newDoc({ ...work, effect: readEffect(work.effect) }); app.steps = new Steps(stepOf(app.work)); app.dirty = R.stateOf(app.work) !== app.work.saved; } catch (e) { toast(`Черновик «${work.title || ''}» не открылся. ${e.message}`, true); } }
  app.stand(app.work);
  await app.load();
  if (!app.data) return;
  const first = R.QUICK.map(([id]) => app.data.recipes.find(r => r.id === id)).find(Boolean) || app.data.recipes[0], open = asked.get('open') || '';
  if (project.thing && open) {
    try {
      const source = await project.resourceFile('effects');
      if (source) await app.bring(source.file);
    } catch (e) { toast(e.message, true); }
    return;
  }
  const file = open && app.data.files.find(f => open === `product:${f.file}`);
  if (file) await app.openAside(file.key);
  else if (trial && app.data.recipes.some(r => r.key === trial)) await app.open(trial, { trial: true });
  else if (!project.thing && !app.work.effect.layers.length && !app.work.id && first && shell.tab() === 'recipes') await app.open(first.key, { trial: true });
  else app.stand(app.work);   // its pictures can be found now
}

if (!project.id) setChildren(root, el('p', { class: 'k-bad' }, 'Откройте инструмент из проекта: эффекты хранятся в нём.'));
else start();
