// «Лицо из видео»: a video of a face → a track of its 52 shapes and of the head (extensions/workbench/face.py, face_tool.py). On the left
// what was filmed, on the right a character of the project playing it, under them the line of time where it is put right by hand.
// Everything is counted here at once; what is saved is counted by the server from the reading by the same rules.
import { goodTrack, shapeTitle } from '/api/workbench/ui/motion-studio/bench/faces.mjs';
import { FEELINGS } from '/api/workbench/ui/motion-studio/bench/facelang.mjs';
import { api, bar, button, el, icon, inside, projectOf, redraw, relabel, remembered, setChildren, slider, when } from '/static/kit/kit.mjs';
import { filePicker, fileRow, orders, pageTakes, toThing } from '/static/kit/work.mjs';
import { edited, isStill, still } from './edit.mjs';
import { headOf } from './head.mjs';
import { clockOf, videoOf } from './player.mjs';
import { profilesOf } from './profile.mjs';
import * as R from './rules.mjs';
import { timeline } from './timeline.mjs';

const TOOL = 'face', READ = 'face-track', LIVE = '/api/workbench/ui/face-capture/index.html', FEW = 7, FILMS = '.mp4,.webm,.m4v,.mov';
const asked = new URLSearchParams(location.search), project = projectOf(asked.get('project') || ''), kept = remembered(`bb-face:${project.scope}`);
// ``drafts`` — changes that were not saved, by the video: {edit, seen — the saved track they were begun over, '' — there was none}; ``brought`` —
// videos taken into the row now. ``seen`` — the same of what is open, ``asked`` — which track is open or being opened
const S = { key: '', profile: '', brought: [], drafts: {}, dots: true, ...kept.value, mode: 'video', shelf: null, tab: null, opened: null, seen: '', asked: '', read: null, track: null, feels: null, player: null, t: 0, turn: 0, saving: false, said: null, files: null };
const keep = () => kept.keep({ key: S.key, profile: S.profile, brought: S.brought, drafts: S.drafts, dots: S.dots });
let changes = R.history(still());

// ---- the parts that stand still -----------------------------------------------------------------------------------------------------
const films = el('div', { class: 'fv-films' });
const tabs = el('nav', { class: 'k-panel fv-tabs', 'aria-label': 'Ролики и записи' }, films, button('Загрузить ролик', { class: 'is-small', on: chooseFile }, 'plus')), told = el('div', { class: 'fv-said', hidden: true });
const dots = button('Точки', { class: 'is-small', title: 'Что программа увидела на лице', 'aria-pressed': String(S.dots), hidden: true, on: () => { S.dots = !S.dots; keep(); dots.setAttribute('aria-pressed', String(S.dots)); S.player?.show(S.dots); } }, 'eye');
const filmTitle = el('h2', {}, 'Исходный ролик'), chip = el('span', { class: 'fv-chip', hidden: true }), blind = button('', { class: 'is-small fv-lost', hidden: true, on: () => { S.player.media.pause(); seek(R.nextUnseen(S.read, S.t)); } }, 'unseen'), filmPlace = el('div', { class: 'fv-film' });
const left = el('section', { class: 'k-panel fv-source', 'aria-label': 'Исходный ролик' }, el.panelHead(filmTitle, blind, dots, chip), filmPlace);
const savePlace = el('span', { class: 'fv-save' }), head = headOf(project, savePlace);
const calm = slider('Приглушить дрожь', { min: 0, max: 1, step: .05, value: 0, say: v => (v ? `${Math.round(v * 100)} %` : 'нет'), title: 'Мелкие подёргивания уходят, моргания и резкие движения остаются', change: v => change({ ...changes.edit, calm: v }, 'calm') });
const gain = slider('Усилить эмоцию', { min: .5, max: 2, step: .05, zero: 1, value: 1, say: v => `${v.toLocaleString('ru-RU')}×`, title: 'Брови, рот, щёки и голова двигаются сильнее или слабее; моргание и взгляд остаются', change: v => change({ ...changes.edit, gain: v }, 'gain') });
const byHand = button('Править ключ руками', { class: 'is-small', 'aria-pressed': 'false', title: 'Открыть на ленте ту часть лица, что сейчас двигается сильнее всего', on: () => { if (line.open) line.shut(); else { S.player?.media.pause(); line.show(); } } }, 'curves');
const back = button('', { class: 'is-small is-sign', title: 'Отменить (Ctrl+Z)', 'aria-label': 'Отменить', on: () => step('undo') }, 'undo'), forth = button('', { class: 'is-small is-sign', title: 'Вернуть (Ctrl+Shift+Z)', 'aria-label': 'Вернуть', on: () => step('redo') }, 'redo');
const asRead = button('Как прочитано', { class: 'is-small', title: 'Убрать все правки', on: () => change(still()) });
const profile = el.action({ class: 'k-btn is-small fv-profile-of', title: 'По чьей мерке читать лицо', on: () => profiles.open() }), order = el('div', { class: 'fv-order' }), make = el('div', { class: 'fv-make' }, profile, order);
const strip = el('section', { class: 'k-panel fv-strip-of', 'aria-label': 'Правка и чтение' }, el('div', { class: 'fv-knobs' }, calm, gain), byHand, make);
const line = timeline({
  tools: [back, forth, asRead],
  seek, title: c => R.HEAD_TITLES[c] || shapeTitle(c), opened: () => {
    byHand.setAttribute('aria-pressed', String(Boolean(line.open)));
    if (line.open) line.reveal();   // under the video and the head, which stay in sight
  },
  turn: (kind, group) => change(R.turned(changes.edit, kind, group)),
  put: (l, t, v, what) => change(R.put(changes.edit, { c: l.c, pair: l.pair, t, v }, S.read.fps), what),
  shift: (l, t, to, what, base) => change(R.shift(base || changes.edit, [l.c, l.pair].filter(Boolean), t, S.read.fps, to), what),
  drop: (l, t) => change(R.drop(changes.edit, [l.c, l.pair].filter(Boolean), t, S.read.fps)),
});
const work = el('div', { class: 'fv-work' }, tabs, told, el('div', { class: 'fv-pair' }, left, head.node), strip, line.node), live = el('div', { class: 'fv-live', hidden: true }), app = document.getElementById('app');

// ---- the row of videos ---------------------------------------------------------------------------------------------------------------
const all = () => (S.shelf ? R.tabsOf(S.shelf, S.brought) : []);
function paintTabs() {
  const list = all(), shown = list.slice(0, FEW), more = list.length - shown.length;
  if (more && !shown.some(t => t.key === S.key)) { const own = list.find(t => t.key === S.key); if (own) shown.splice(FEW - 1, 1, own); }
  redraw(films, () => setChildren(films, shown.map(tab => {
    const reading = desk.isLive(tab.key), waits = tab.key === S.key ? dirty() : Boolean(S.drafts[tab.key]) || Boolean(tab.item.read && R.openedOf(tab.item)?.fresh);
    return el.action({ class: 'fv-tab', 'data-id': tab.key, title: tab.name, 'aria-pressed': String(tab.key === S.key), on: () => open(tab.key) }, icon(tab.kind === 'video' ? 'film' : 'face', 16), el('span', {}, tab.name),
      reading ? el('small', {}, 'читаю…') : waits ? el('i', { class: 'fv-mark', title: 'Есть несохранённое' }) : null);
  }), more > 0 ? button(`Ещё ${more}`, { class: 'is-small', 'data-id': 'more', on: chooseFile }) : null));
}
let picker = null;
function chooseFile() {
  const files = path => path.split('/').pop(), fits = (query, ...words) => !query || words.join(' ').toLowerCase().includes(query);
  const go = key => { picker?.close(); open(key); };
  picker = filePicker({
    label: 'Ролик с лицом', accept: `video/*,${FILMS}`, empty: 'Роликов в проекте пока нет: выберите файл с компьютера.', own: file => bring(() => project.upload(file), file.name),
    read: S.files ? null : async () => { S.files = (await project.find('video')).files || []; },
    parts: query => [
      ['С дорожкой', all().filter(t => (t.item.read || t.item.kept) && fits(query, t.name, t.key)).map(t => fileRow(t.name, [t.item.kept ? 'дорожка сохранена' : 'дорожка прочитана, не сохранена', when(t.item.kept?.at || t.item.read?.at)].join(', '), () => go(t.key)))],
      ['Уже в BuildBible', (S.shelf?.videos || []).filter(v => !v.read && !v.kept && fits(query, v.name, v.asset)).slice(0, 60).map(v => fileRow(v.name, when(v.at), () => { taken(v.asset); go(v.asset); }))],
      ['Файлы проекта', (S.files || []).filter(f => fits(query, f.path)).slice(0, 60).map(f => fileRow(files(f.path), f.path, () => { picker.close(); bring(() => project.take('product', f.path), files(f.path)); }))],
    ], shut: () => { picker = null; },
  });
}
const taken = asset => { S.brought = [asset, ...S.brought.filter(a => a !== asset)].slice(0, 12); keep(); };
/** A video of the project or of this computer is taken into work and opened. ``then(ref)``: for whoever only needs the file. */
async function bring(take, name, then = null) {
  say('note', `Беру в работу: ${name}…`);
  try {
    const ref = await take(), [asset] = ref.split('@');
    if (!then) taken(asset);
    await load(); say();
    if (then) then(ref); else open(asset);
  } catch (e) { say('bad', `Ролик не взят: ${e.message}`); }
}

// ---- one video -------------------------------------------------------------------------------------------------------------------------
function say(look = '', words = '', ...acts) { S.said = words ? look : null; told.hidden = !words; setChildren(told, words ? el('p', { class: look === 'bad' ? 'k-bad' : 'k-note', role: look === 'bad' ? 'alert' : 'status' }, words, acts.length ? ' ' : null, acts) : null); }
const readJson = async (path, mark = '') => { const res = await fetch(project.url('companion', path, mark)); if (!res.ok) throw new Error(res.status === 404 ? 'файла больше нет' : `ошибка ${res.status}`); return res.json(); };

/** Opens a video or a track, with the changes that were not saved yet: they are his, whatever has been read anew or saved under them. */
async function open(key, { moment = 0 } = {}) {
  const tab = all().find(t => t.key === key) || null, mine = S.turn += 1, { item } = tab || {};
  if (S.key !== key) say();
  Object.assign(S, { key: tab ? key : '', tab, opened: null, seen: '', asked: '', read: null, track: null, feels: null, t: 0, saving: false }); keep();
  changes = R.history(still());
  const same = tab?.kind === 'video' && S.player?.of === `${item.asset}@${item.sha}`;
  if (!same) { S.player?.drop(); S.player = null; setChildren(filmPlace, tab ? null : emptyFilm()); chip.hidden = true; }
  filmTitle.textContent = tab ? tab.name : 'Исходный ролик'; filmTitle.title = tab?.name || '';
  if (tab?.kind === 'video' && !same) {
    S.player = Object.assign(videoOf(project.url('companion', item.file), item.name, { at: shown, sized: (w, h) => { S.size = [w, h]; paintChip(); } }), { of: `${item.asset}@${item.sha}` });
    S.player.show(S.dots); setChildren(filmPlace, S.player.node);
  }
  S.player?.points(null); S.player?.feel(''); dots.hidden = true; blind.hidden = true;
  recount(true); paintTabs(); desk.paint(); paintProfile();
  const opened = tab && R.openedOf(item);
  if (!opened) return;
  const draft = S.drafts[key];
  S.asked = opened.start; S.seen = draft ? draft.seen : item.kept?.sha || '';
  try {
    let read;
    try { read = goodTrack(await readJson(opened.file)); } catch (e) {
      if (!opened.last || opened.last === opened.file) throw e;
      read = goodTrack(await readJson(opened.last)); opened.edit = still();   // what the changes were made over is gone: the saved track is the beginning now
    }
    if (mine !== S.turn) return;
    if (!read) throw new Error('это не дорожка лица');
    Object.assign(S, { opened, read, feels: R.feelingsOf(read, FEELINGS) });
    changes = R.history(draft?.edit || opened.edit);
    if (tab.kind === 'track') {
      const player = await clockOf(read, tab.name, { at: shown });
      if (mine !== S.turn) { player.drop(); return; }
      S.player = player; setChildren(filmPlace, player.node);
    }
    S.player.frame(1 / read.fps); paintChip(); recount(true); paintTabs(); desk.paint();
    if (moment) seek(moment); else shown(S.player.media.currentTime || 0);
    if (item.read?.points && item.read.same) {
      const points = await readJson(item.read.points).catch(() => null);
      if (mine === S.turn && points?.frames?.some(Boolean)) { S.player.points(points); dots.hidden = false; }
    }
  } catch (e) { if (mine === S.turn) say('bad', `Дорожка не открылась: ${e.message}`); }
}
const emptyFilm = () => el('div', { class: 'fv-empty' }, icon('face', 46), el('p', {}, 'Нужен ролик, где лицо видно целиком и крупно. Из него выйдет дорожка: брови, глаза, рот и поворот головы.'), button('Загрузить ролик', { class: 'is-go', on: chooseFile }, 'plus'), el.note({}, 'Можно перетащить файл прямо сюда.'));
function paintChip() {
  const video = S.tab?.kind === 'video', words = R.pictureWords(video ? S.size?.[0] : 0, video ? S.size?.[1] : 0, S.read?.fps);
  chip.hidden = !words; chip.textContent = words;
  const lost = R.unseenWords(S.read); blind.hidden = !lost; if (lost) { relabel(blind, lost.words, 'unseen'); blind.title = lost.title; }
}

// ---- the time: one for the video, the head and the line -----------------------------------------------------------------------------------
function shown(t) {
  S.t = t; head.at(t); line.at(t);
  if (!S.read) return;
  const frame = Math.min(S.read.n - 1, Math.max(0, Math.floor(t * S.read.fps + .1))), f = S.feels[frame], lost = R.isUnseen(S.read, frame);
  S.player?.feel(lost ? 'Лица не видно' : f ? `${f.title}, ${Math.round(f.share * 100)} %` : '', lost);
}
function seek(t) {
  if (!S.read || !S.player) return;
  const frame = Math.min(S.read.n - 1, Math.max(0, Math.round(t * S.read.fps))), at = frame / S.read.fps;
  shown(at); S.player.go(at + .1 / S.read.fps);   // a hair inside the frame: at its very edge some files show the one before
}

// ---- the changes --------------------------------------------------------------------------------------------------------------------------
const dirty = () => R.unsaved(S.opened, changes.edit);
function change(edit, what = '') { if (!S.read) return; changes.put(edit, what); changed(); }
function step(way) { if (!S.read) return; changes[way](); changed(); }
function changed() {
  if (R.sameEdit(changes.edit, S.opened.edit)) delete S.drafts[S.key]; else S.drafts[S.key] = { edit: changes.edit, seen: S.seen };
  keep(); recount();
}
let drawn = 0;
/** The track is counted once for a picture of the screen, however many moves a slider has made meanwhile. */
function recount(anew = false) {
  if (anew) { cancelAnimationFrame(drawn); drawn = 0; count(true); } else if (!drawn) drawn = requestAnimationFrame(() => { drawn = 0; count(false); });
}
function count(anew) {
  const { edit } = changes;
  S.track = S.read && (isStill(edit) ? S.read : edited(S.read, edit));
  line.set({ track: S.track, read: S.read, edit, anew }); if (!anew) line.at(S.t);
  head.set(S.track, anew); paintStrip(); paintSave();
}
function paintStrip() {
  const { edit } = changes, none = !S.read;
  calm.set(edit.calm); gain.set(edit.gain);
  for (const node of [calm, gain]) node.querySelector('input').disabled = none;
  byHand.disabled = none; back.disabled = none || !changes.back; forth.disabled = none || !changes.forth; asRead.disabled = none || R.untouched(edit);
}

// ---- saving --------------------------------------------------------------------------------------------------------------------------------
const save = button('Сохранить дорожку в проект', { class: 'is-small is-yes', on: store }, 'save'), toCard = button('В карточку вещи', { class: 'is-small', title: 'Положить дорожку в карточку персонажа', on: () => {
  const { kept: own } = S.tab.item; toThing(project, [{ path: own.file, role: 'face', label: S.tab.name }], `Мимика: ${S.tab.name}`, words => say('note', words));
} }, 'dossier');
function paintSave() {
  const own = S.tab?.item.kept, wait = dirty(), held = S.read && !wait && own;
  save.hidden = !S.read || !wait; save.setAttribute('aria-disabled', String(S.saving)); relabel(save, S.saving ? 'Сохраняю…' : own ? 'Сохранить дорожку' : 'Сохранить дорожку в проект', 'save');
  toCard.hidden = !held || !inside();
  if (!savePlace.firstChild) setChildren(savePlace, el('span', { class: 'k-held', title: 'Лежит среди файлов в работе' }, icon('tick', 15), el('span', {})), save, toCard);
  const mark = savePlace.firstChild; mark.hidden = !held; if (held) mark.lastChild.textContent = `В проекте: ${own.asset}`;
}
async function store() {
  if (S.saving || !dirty()) return;
  const { opened, tab } = S, { edit } = changes, mine = S.turn;
  S.saving = true; paintSave();
  try {
    const own = await project.act(TOOL, 'save', { track: opened.start, edit, expected: S.seen }), later = S.drafts[tab.key];
    // changed once more while it was being saved: that is not saved yet, and it goes on over what has just been
    if (later && !R.sameEdit(later.edit, edit)) later.seen = own.sha; else delete S.drafts[tab.key];
    keep();
    await load();
    if (mine !== S.turn) return;   // something else is looked at by now
    S.tab = all().find(t => t.key === tab.key) || { ...tab, item: { ...tab.item, kept: own } };
    S.opened = R.openedOf({ kept: own }); S.seen = own.sha; S.asked = S.opened.start;   // his own save, whoever has saved after it
    if (!R.sameEdit(changes.edit, S.opened.edit)) S.drafts[tab.key] = { edit: changes.edit, seen: own.sha };
    keep(); say(); save.blur?.();
  } catch (e) {
    if (mine !== S.turn) return;
    if (e.status === 409) say('bad', e.message, button('Открыть сохранённую', { class: 'is-small', on: async () => { say(); delete S.drafts[tab.key]; await load(); open(tab.key); } }));
    else say('bad', `Не сохранилось: ${e.message}`);
  } finally { if (mine === S.turn) { S.saving = false; paintSave(); paintTabs(); } }
}

// ---- the reading ---------------------------------------------------------------------------------------------------------------------------
const profileOf = () => S.shelf?.profiles.find(p => p.asset === S.profile) || null;
const desk = orders(project, {
  box: order, mode: () => S.key, mark: key => key,
  of: () => {
    const video = S.tab?.kind === 'video' ? S.tab.item : null, own = profileOf();
    return { words: video?.read || video?.kept ? 'Прочитать заново' : 'Сделать дорожку', sign: video?.read || video?.kept ? 'refresh' : 'bolt', quiet: Boolean(video?.read || video?.kept), problem: S.shelf?.problem || '', refusal: !S.shelf ? 'Читаю ролики…' : video ? '' : 'Выберите ролик',
      order: async () => ({ operation: READ, inputs: { video: `${video.asset}@${video.sha}`, ...(own ? { profile: `${own.asset}@${own.sha}` } : {}) }, params: {} }) };
  },
  moved: () => paintTabs(),
  done: async key => {
    await load();
    if (S.key === key) await open(key, { moment: S.t });   // the same changes go over the new reading
  },
});
const paintProfile = () => { make.hidden = S.tab?.kind === 'track'; setChildren(profile, icon('face', 15), el('span', {}, profileOf() ? `Профиль: ${R.profileTitle(S.profile)}` : 'Без профиля'), icon('unfold', 14)); };
const profiles = profilesOf(project, { shelf: () => S.shelf, again: load, chosen: () => (profileOf() ? S.profile : ''), pick: asset => { S.profile = asset; keep(); paintProfile(); }, bring: then => {
  const input = el.file({ accept: `video/*,${FILMS}`, on: { change: () => { if (input.files[0]) bring(() => project.upload(input.files[0]), input.files[0].name, then); } } }); input.click();
} });

// ---- the live capture: a page of its own that owns the camera -------------------------------------------------------------------------------
function turnTo(mode) {
  S.mode = mode; work.hidden = mode === 'live'; live.hidden = mode !== 'live';
  const frame = live.querySelector('iframe');
  if (mode === 'live') {
    S.player?.media.pause();
    if (!S.shelf?.live) setChildren(live, el('p', { class: 'fv-none' }, S.shelf ? 'Живой захват на этом компьютере не собран: нет его программы распознавания. Чтение из ролика работает и без него.' : 'Читаю, что установлено…'));
    else if (!frame) setChildren(live, el('iframe', { title: 'Живой захват лица', src: `${LIVE}?project=${encodeURIComponent(project.id)}&tool=face-capture`, referrerpolicy: 'no-referrer', allow: 'camera; fullscreen' }));
  } else { frame?.contentWindow?.postMessage({ type: 'mocap-pause' }, location.origin); refresh(); }   // the camera rests; what was recorded meanwhile stands in the row
}

// ---- the page --------------------------------------------------------------------------------------------------------------------------------
async function load() { S.shelf = await project.act(TOOL, 'shelf'); paintTabs(); paintProfile(); if (S.mode === 'live' && !live.querySelector('iframe')) turnTo('live'); }
/** Readings under way, whoever has started them, are followed under their own videos. */
async function follow() {
  const { jobs = [] } = await api(`${project.base}/jobs?limit=100`);
  for (const job of jobs) if (job.operation === READ && !job.finished && job.inputs?.video?.asset && !desk.isLive(job.inputs.video.asset)) { const { asset } = job.inputs.video; if (!S.brought.includes(asset)) taken(asset); desk.follow(asset, job); }
  profiles.resume(jobs); paintTabs();
}
async function refresh() {
  try {
    await load(); await follow();
    const tab = all().find(t => t.key === S.key), now = tab && R.openedOf(tab.item);
    if (!tab) open(all()[0]?.key || '');
    else if (now && now.start !== S.asked && !dirty()) open(S.key, { moment: S.t });   // an agent has read or saved it
    else { S.tab = tab; paintSave(); desk.paint(); }
  } catch (e) { say('bad', `Ролики не прочитались: ${e.message}`, button('Прочитать снова', { class: 'is-small', on: start })); }
}
async function start() {
  say();
  try { await load(); } catch (e) { say('bad', `Ролики не прочитались: ${e.message}`, button('Прочитать снова', { class: 'is-small', on: start })); return; }
  follow().catch(e => console.info(`Задания не прочитались: ${e.message}`)); head.load();
  const [, root, path] = /^(product|companion):(.+)$/.exec(asked.get('open') || '') || [], inWork = /^assets\/([^/]+)\//.exec(path || '');
  if (project.thing) {
    open('');
    if (path) await bring(async () => {
      const source = await project.resourceInput('face');
      const ref = await project.take(source.root, source.path);
      if (ref.split('@')[1] !== source.sha) throw new Error('Содержимое файла изменилось после принятия.');
      return ref;
    }, path.split('/').pop());
    return;
  }
  if (root === 'companion' && inWork && S.shelf.videos.some(v => v.asset === inWork[1])) { if (!all().some(t => t.key === inWork[1])) taken(inWork[1]); open(inWork[1]); return; }
  if (path) { open(''); await bring(() => (root === 'product' ? project.take(root, path) : project.ref({ root, path, title: path })), path.split('/').pop()); return; }
  open(all().some(t => t.key === S.key) ? S.key : all()[0]?.key || '');
}
document.addEventListener('keydown', ev => {
  if (S.mode !== 'video' || !S.read || document.querySelector('dialog[open]')) return;
  const key = ev.key.toLowerCase(), typed = ev.target.closest?.('input:not([type="range"], [type="checkbox"]), textarea, select');
  if ((ev.ctrlKey || ev.metaKey) && !typed && ['z', 'я', 'y', 'н'].includes(key)) { ev.preventDefault(); step(ev.shiftKey || key === 'y' || key === 'н' ? 'redo' : 'undo'); return; }
  if (typed || ev.ctrlKey || ev.metaKey || ev.altKey || ev.defaultPrevented) return;
  if (ev.key === ' ' && !ev.target.closest('button, a, input, summary')) { ev.preventDefault(); S.player?.toggle(); }
  if ((ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') && !ev.target.closest('input')) { ev.preventDefault(); S.player?.step(ev.key === 'ArrowLeft' ? -1 : 1); }
  if (ev.key === 'Delete' && line.open) { ev.preventDefault(); line.remove(); }
});
pageTakes(file => file.type.startsWith('video/') && FILMS.split(',').some(e => file.name.toLowerCase().endsWith(e)), file => { if (S.mode === 'video') bring(() => project.upload(file), file.name); }, () => say('bad', 'Сюда подходит ролик: MP4, WebM, M4V или MOV.'));

if (!project.id) setChildren(app, el('p', { class: 'fv-none' }, 'Откройте инструмент из проекта: ролики и дорожки хранятся в нём.'));
else {
  setChildren(app, work, live);
  bar({ modes: [['video', 'Из ролика'], ['live', 'Живой захват']], active: 'video', pick: turnTo, refresh });
  setChildren(filmPlace, emptyFilm()); recount(true); paintProfile(); start();
}
