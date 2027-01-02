import { el as controls } from '../dom.mjs';
// «Станок»: the working surface of «Анимация персонажа». Its tabs are the stages a movement goes through — a video,
// a capture, the character, the game — with the same verdict and remarks on each, and a tab for correcting by hand.
// One scene never goes away, panels are around it and a real time scale under it; the game set (gameset.mjs) is played
// by the same figure in the same scene. The scene itself is the common viewer (viewer3d.js).
import { THREE, OrbitControls, TransformControls, loadModel, disposeHierarchy } from '/static/viewer3d.js';
import { besideOf } from '/static/beside.js';
import { openTool as openStudioTool } from '/static/kit/kit.mjs';
import { checkedResourceBytes } from '/static/kit/resource-input.mjs';
import { GROUPS, asSkeleton } from './rig.mjs';
import { History, activeLayers, correct, dropKeys, evalCurve, heldAt, layerKeys, moveEdge, moveKeys, newDoc, newId, newLayer } from './doc.mjs';
import { Performer } from './performer.mjs';
import { CELL, faceCards, poses, seenShapes } from './facecards.mjs';
import { drawFace, eachPicture, faceInside, facePlace, faceTitle, frameAt, goodTrack, shapeTitle } from './faces.mjs';
import { sameRig } from './carry.mjs';
import { hipsOf } from './gait.mjs';
import { canStep, stepOver } from './steps.mjs';
import { HAND_WAYS, handWays, handle } from './hands.mjs';
import { bake, bear, clipTitle, crooked, fileOf, holdFeet, inMetres, inVideo, inspect, lay, lengthOf, looseFeet, looseWeight, MAYBE_MEANT, pinFeet, putUpright, setApart, settleWeight, sourceOf, stillClip, stretch as stretchOut, takePart, wearFace } from './take.mjs';
import { smoothArc } from './arc.mjs';
import { isHuman } from './anatomy.mjs';
import { correctAnatomy } from './joint-limits.mjs';
import { saysLimits } from './limits.mjs';
import { saidReference } from './reference.mjs';
import { autoBalance } from './auto-balance.mjs';
import { addVolume, disposeVolume, restoreVolumeSettings, volumeBlocked, volumeReport, volumeZones } from './volume.mjs';
import { MotionTrail } from './motion-trail.mjs';
import { WeightShow } from './weight-show.mjs';
import { likeness } from './match.mjs';
import { compareSheet, moments } from './sheet.mjs';
import { Timeline, rowsHeight } from './timeline.mjs';
import { mountSpots } from './spots.mjs';
import { mountRigBench, digest } from './rig-bench.mjs';
import { mountMoves, REVIEW_TABS, splitKey } from './moves.mjs';
import { makerBy } from './recipes.mjs';
import { mountRelay } from './relay.mjs';
import { mountAnew } from './anew.mjs';
import { mountCloth } from './cloth.mjs';
import { among, holdAgain, holdOf, holdThing } from './hold.mjs';
import { findProp, propFileForCard, propFiles, propPhysicsForCard, propGripProblem, propGripSummary } from './props.mjs';
import { sourceFileForCard } from './card-source.mjs';
import { madeFrom, wordsOf } from './things.mjs';
import { topDown } from './files.mjs';
import { mountFace } from './facepanel.mjs';
import { mountFaceSound } from './facesound.mjs';
import { readVoiceHandoff, verifyVoiceAudio, voiceFits, voicePath, voiceScenePath } from './voice-handoff.mjs';
import { pieceNote, together } from './piece.mjs';
import { mountGameset } from './gameset.mjs';
import { mountReady } from './ready.mjs';
import { mountRigs } from './rigs.mjs';
import { mountRuns } from './runs.mjs';
import { mountLook } from './look.mjs';
import { mountNaming } from './naming.mjs';
import { mountPhysics } from './physics.mjs';
import { mostlyRuns, saysBody } from './mechanics.mjs';
import { saysStance } from './stance.mjs';
import { standOf } from './stand.mjs';
import { offVideo, onVideo, outTime, paceAt, setPace, setWhole } from './tempo.mjs';
import { clipKey, floorUnder, saidSpeed, setSpeed, wayLayer } from './floor.mjs';
import { mountFloor } from './floorshow.mjs';
import { icon } from './icons.mjs';
import { GlowBones, hologram } from './bones.mjs';
import { Calls } from './calls.mjs';
import { Pie } from './pie.mjs';
import { mountStart } from './start.mjs';
import { surelyCreature, unasked } from './who.mjs';
import { mountToolbox } from './toolbox.mjs';
import { mountAtlas } from './atlas.mjs';
import { mountRecord, recordType } from './record.mjs';
import { mountDraft } from './draft.mjs';
import { mountFilm } from './film-dialog.mjs';
import { keepFocus } from '../dom.mjs';

const WORKSPACES = [
  { id: 'rig', icon: 'bone', title: 'Риггинг', hint: 'Стенд рига · проверить модель до работы с движениями' },
  { id: 'video', icon: 'film', title: 'Видео', hint: 'Ролики, с которых снимают движение: заказать, посмотреть, оценить' },
  { id: 'capture', icon: 'capture', title: 'Захват', hint: 'Движение, снятое с ролика, сразу на персонаже и рядом с видео' },
  { id: 'body', icon: 'body', title: 'На персонаже', hint: 'Движение, перенесённое на игровой риг' },
  { id: 'edit', icon: 'edit', title: 'Правка', hint: 'Части тела, кости, кисти, лицо, прибитые стопы, физика хвоста, ушей и волос' },
  { id: 'game', icon: 'game', title: 'В игре', hint: 'Набор состояний с переходами, как в аниматоре движка, и записи из игры' },
];
const TOOLS = [
  { id: 'turn', icon: 'turn', title: 'Повернуть', key: 'E', hint: 'Повернуть выбранную кость' },
  { id: 'pull', icon: 'pull', title: 'Тянуть', key: 'W', hint: 'Тянуть кисть, стопу или таз: колено и локоть сгибаются сами' },
];
// What stands on the rail at the left of every tab: a press opens the card, a second press puts it away.
const SIDES = {
  video: [['moves', 'Движения', 'list'], ['make', 'Сделать', 'make']], capture: [['moves', 'Движения', 'list'], ['make', 'Сделать', 'make']], body: [['moves', 'Движения', 'list'], ['make', 'Сделать', 'make']],
  edit: [['parts', 'Части', 'bone'], ['face', 'Лицо', 'face'], ['physics', 'Физика', 'physics'], ['check', 'Проверка', 'check'], ['library', 'Файлы', 'folder']], game: [['moves', 'Движения', 'list'], ['pack', 'Набор', 'game']],
};
const CARD_NAMES = { moves: 'Движения', make: 'Сделать', parts: 'Части тела', face: 'Лицо', physics: 'Физика', check: 'Проверка', library: 'Файлы проекта', pack: 'Набор для игры' };
/** What puts the weight right, by what is wrong with it. */
const SETTLES = {
  balance: ['Вернуть равновесие', 'Таз вернётся над стопы, стопы останутся на месте'], arc: ['На дугу', 'Тело пойдёт в воздухе ровной дугой; время и высота прыжка останутся'],
  hang: ['Как в жизни', 'Время прыжка то же, а сам прыжок станет выше, чтобы успевать падать'], float: ['Опустить на пол', 'Фигура опустится, пока стопы не встанут на пол'],
  aside: ['Вес над стопы', 'Таз сдвинется вбок, стопы останутся на своём пути'], lies: ['Положить на пол', 'Тело поднимется или опустится целиком, пока не ляжет на пол; стопы ниже пола не уйдут'],
};
const KEEP_LOOK = 'bb-bench-look';
const VIDEO_EXT = /\.(mp4|webm|mov|m4v|mkv|avi)$/i;
const CLIP_EXT = /\.(glb|gltf|fbx)$/i;
const num = (v, d = 1) => Number(v).toFixed(d).replace('.', ',');
const dayOf = at => (at ? `${new Date(at * 1000).toLocaleDateString('ru', { day: 'numeric', month: 'short' })} · ` : '');
const stemWords = s => s.toLowerCase().replace(/\.[a-z0-9]+$/, '').split(/[^a-zа-я0-9]+/).filter(w => w.length > 1);

export function mountBench(host, env) {
  const { el, setChildren, toast } = env;
  const B = {
    open: false, ws: 'body', side: { video: 'moves', capture: 'moves', body: 'moves', edit: 'parts', game: 'moves' }, stage: null, timeline: null,
    watch: null, at: null, draftWaits: false,
    file: null, perf: null, clipName: '', sources: { base: null, strips: new Map(), face: null }, doc: newDoc(), history: new History(),
    files: new Map(), t: 0, playing: false, loop: true, speed: 1, sel: -1, part: '', tool: 'turn', local: true, spread: 0.2,
    keys: new Set(), item: '', range: null, marks: [], bodyMarks: [], hints: [], filmMarks: [], film: null, like: null, pace: 0, layer: '', four: false, hands: false, faces: true, bones: null, follow: true, ground: '', ruler: false, trail: false, arcStrength: 65, heft: false, notes: true,
    shut: { edit: true }, shutRight: {}, line: false, tracks: false, tall: 'rows', folds: { layers: false }, free: { l: 0, r: 1, t: 0, b: 1 }, open: { l: 0, r: 1, t: 0, b: 1 },
    video: 'off', ghost: null, ghostOn: false, axes: [true, true, true], query: '', kind: 'clip', load: 0, showing: 0, opening: 0, turn: 0, era: 0, begun: false, first: null, waiting: null, filmKey: '', dirty: false, kept: '', saved: [], prop: null, resourceProp: null,
  };
  try { Object.assign(B, JSON.parse(localStorage.getItem(KEEP_LOOK) || '{}')); } catch (e) { /* no storage */ }
  const keepLook = () => { try { localStorage.setItem(KEEP_LOOK, JSON.stringify({ bones: B.bones, faces: B.faces, follow: B.follow, ground: B.ground, ruler: B.ruler, notes: B.notes, shut: B.shut, shutRight: B.shutRight, line: B.line, tracks: B.tracks, tall: B.tall, folds: B.folds })); } catch (e) { /* no storage */ } };
  const facing = () => B.ws === 'edit' && B.side.edit === 'face' && leftOpen();  // the card of the face is open: the face has to be seen
  const bonesOn = () => B.bones ?? (B.ws === 'edit' && !facing());  // light bones help to correct and hinder to judge
  const D = {};
  const stage = () => B.stage;
  /** The game set is on the screen: the scene is its own, there is no open clip and no line of time. */
  const inSet = () => B.open && B.ws === 'game' && B.side.game === 'pack';
  const reviewing = () => REVIEW_TABS.includes(B.ws) && !inSet();
  const duration = () => (B.watch ? B.watch.length || 1 : lengthOf(B));
  const fps = () => (B.watch ? B.watch.fps : B.doc.fps) || 30;
  const snap = t => Math.min(duration(), Math.max(0, Math.round(t * fps()) / fps()));
  const layer = () => B.doc.layers.find(l => l.id === B.layer) || B.doc.layers[B.doc.layers.length - 1];
  const boneName = i => B.perf?.names[i] || '';
  const partTitle = id => B.perf?.rig.parts.find(p => p.id === id)?.title || '';
  const limbOf = i => Object.entries(B.perf?.rig.limbs || {}).find(([, l]) => l.end === i);

  // ---- the shell -----------------------------------------------------------------------------------------
  function press(title, on, { active, hint, cls = '', disabled, icon: pic } = {}) {
    return el('button', { type: 'button', class: `bn-btn ${cls}`, title: hint || null, disabled: Boolean(disabled),
      'aria-pressed': active === undefined ? null : String(Boolean(active)), on: { click: on } }, pic ? icon(pic, 16) : null, title);
  }

  /** A button that is only a picture; its name comes up beside it at once. */
  function knob(pic, title, on, { active, disabled, key = '', label = false, badge = 0, cls = '' } = {}) {
    return el('button', { type: 'button', class: `bn-knob ${label ? 'has-label' : ''} ${cls}`, 'aria-label': title, 'data-tip': label && !key ? null : key ? `${title} · ${key}` : title, disabled: Boolean(disabled),
      'aria-pressed': active === undefined ? null : String(Boolean(active)), on: { click: on } }, icon(pic, label ? 20 : 18), label ? el('span', {}, label === true ? title : label) : null, badge ? el('b', { class: 'bn-count' }, String(badge)) : null);
  }

  function build() {
    D.tabs = el('nav', { class: 'bn-tabs bn-glass', 'aria-label': 'Рабочее пространство' });
    D.what = el('div', { class: 'bn-strip bn-glass bn-what' });
    D.caption = el('p', { class: 'bn-caption' });
    D.set = el('div', { class: 'bn-strip bn-glass bn-set', role: 'group', 'aria-label': 'Свет, поверхность и видео' });
    D.rail = el('div', { class: 'bn-rail bn-glass', role: 'toolbar', 'aria-label': 'Панели и инструменты' });
    D.looks = el('div', { class: 'bn-looks bn-glass', role: 'toolbar', 'aria-label': 'Вид сцены' });
    D.left = el('aside', { class: 'bn-card bn-glass bn-left', 'aria-label': 'Левая панель' });
    D.right = el('aside', { class: 'bn-card bn-glass bn-right', 'aria-label': 'Свойства' });
    D.canvas = el('div', { class: 'bn-canvas' });
    const view = (id, title) => el('div', { class: 'bn-view', 'data-view': id }, el('span', { class: 'bn-view-name' }, title));
    D.main = view('main', '');
    D.front = view('front', 'Спереди');
    D.side = view('side', 'Сбоку');
    D.top = view('top', 'Сверху');
    D.views = el('div', { class: 'bn-views' }, D.main, D.front, D.side, D.top);
    D.handL = el('div', { class: 'bn-pip bn-hand-l', hidden: true }, el('span', {}, 'Левая кисть'));
    D.handR = el('div', { class: 'bn-pip bn-hand-r', hidden: true }, el('span', {}, 'Правая кисть'));
    D.faceFilm = el('canvas', { width: 360, height: 360 });
    D.faceView = el('div', { class: 'bn-face-view' });
    D.faceNote = el('span', {});
    D.face = el('div', { class: 'bn-face', hidden: true }, D.faceFilm, D.faceView, D.faceNote);
    D.player = el('video', { muted: true, playsinline: true, preload: 'auto' });
    D.player.muted = true;
    D.refilm = eachPicture(D.player, drawFaceFilm);
    D.videoNote = el('span', {});
    D.compare = el('button', { type: 'button', class: 'bn-compare', title: 'Восемь моментов рядом: кадр ролика и персонаж, тело и лицо', on: { click: compare } }, icon('four', 15), 'Сверить');
    D.points = el('button', { type: 'button', class: 'bn-compare vp-open', hidden: true, on: { click: editVideoPoints } }, 'Точки на видео');
    D.videoBox = el('div', { class: 'bn-video', hidden: true }, D.player, D.videoNote, D.compare, D.points);
    D.empty = el('div', { class: 'bn-empty' });
    D.legend = el('div', { class: 'bn-legend bn-glass', hidden: true });
    D.floor = el('div', { class: 'bn-floor bn-glass', role: 'group', 'aria-label': 'Пол под персонажем', hidden: true });
    D.under = el('div', { class: 'bn-under' }, D.legend, D.floor);
    D.scene = el('div', { class: 'bn-scene' }, D.canvas, D.views, D.handL, D.handR, D.face);
    D.middle = el('div', { class: 'bn-middle' }, D.scene, D.videoBox, D.under, D.empty);
    D.chips = el('div', { class: 'bn-path' });
    D.transport = el('div', { class: 'bn-transport', role: 'toolbar', 'aria-label': 'Воспроизведение' });
    D.timeHost = el('div', { class: 'bn-time' });
    D.scheme = el('div', { class: 'bn-scheme', role: 'group', 'aria-label': 'Состояния набора и переходы между ними', hidden: true });
    const grip = el('div', { class: 'bn-grip', role: 'separator', 'aria-orientation': 'horizontal', title: 'Потяните: выше или ниже', on: { pointerdown: dragDock } });
    D.bottom = el('section', { class: 'bn-dock bn-glass', 'aria-label': 'Время' }, grip, D.chips, D.timeHost, D.scheme, D.transport,
      knob('down', 'Развернуть: этапы, дорожки и кнопки с подписями', () => setLine(false), { cls: 'bn-unline' }));
    setChildren(host, D.middle, D.tabs, D.what, D.caption, D.set, D.rail, D.left, D.looks, D.right, D.bottom);
    B.cardOpen = leftOpen;
    B.calls = new Calls(D.scene);
    B.pie = new Pie(host, pieItems);
    D.scene.addEventListener('pointerdown', ev => {
      if (physics.trying && ev.button === 0 && physics.grab(ev, B.views?.find(v => v.el === ev.target.closest('.bn-view')))) { B.clickAt = null; return; }
      B.clickAt = [ev.clientX, ev.clientY];
    }, true);
    D.scene.addEventListener('pointerup', ev => {
      if (!B.clickAt || ev.button !== 0 || Math.hypot(ev.clientX - B.clickAt[0], ev.clientY - B.clickAt[1]) > 4 || B.gizmoBusy || inSet()) return;
      const at = ev.target.closest('.bn-view, .bn-pip');
      if (at) pickInScene(at, ev);
    });
    // the right button turns out the round menu where it was pressed; dragged, it moves the view as before
    D.middle.addEventListener('pointerdown', ev => { if (ev.button === 2) B.rightAt = [ev.clientX, ev.clientY]; }, true);
    D.middle.addEventListener('contextmenu', ev => {
      if (ev.target.closest('input, textarea')) return;
      ev.preventDefault();
      const from = B.rightAt;
      B.rightAt = null;
      if (from && Math.hypot(ev.clientX - from[0], ev.clientY - from[1]) > 6) return;
      const at = B.ws === 'edit' && !B.watch && !B.gizmoBusy && ev.target.closest('.bn-view');
      if (at) pickInScene(at, ev);  // the menu speaks of the part it was called on
      B.pie.open(ev.clientX, ev.clientY);
    });
    host.addEventListener('pointermove', ev => { B.mouse = [ev.clientX, ev.clientY]; });
    B.timeline = new Timeline(D.timeHost, {
      seek: t => { seek(t); }, pickRow, pickKeys: (set, row) => { B.keys = set; if (row) pickRow(row, true); paintTime(); paintRight(); },
      moveKeys: moveChosen, range: (row, range, done) => { if (row?.part) { B.part = row.part; } B.range = range && range[1] - range[0] > 1e-6 ? range : null; B.rangeRow = row?.id || ''; paintTime(); if (done) paintRight(); },
      strip: dragItem, pickItem: (item, row) => { if (item.type === 'remark') { moves.pickRemark(item.id); return; } B.item = item.id; B.keys = new Set(); pickRow(row, true); paintTime(); paintRight(); }, curveKey: dragCurve,
    });
    // on a small screen a chosen movement matters more than the list it was chosen from
    D.left.addEventListener('click', ev => { if (host.classList.contains('is-tight') && ev.target.closest('.bn-move')) { host.classList.remove('show-left'); layout(); } });
    const sized = new ResizeObserver(() => layout());
    [host, D.left, D.right, D.bottom, D.what, D.set, D.rail, D.looks, D.floor].forEach(n => sized.observe(n));
  }

  /** Cards float over the scene; what they leave open is where the figure stands and where notes may be written. */
  function layout() {
    const W = host.clientWidth, H = host.clientHeight;
    if (!W || !H) return;
    // a tall place (a tablet held upright, a screen on its side) keeps both cards in a row above the line of time
    const tall = W >= 760 && H > W * 1.2, narrow = W < 1080 && !tall;
    const turned = B.open && host.classList.contains('is-narrow') !== narrow;
    host.classList.toggle('is-narrow', narrow);
    host.classList.toggle('is-tall', tall);
    host.classList.toggle('is-tight', W < 760);
    host.classList.toggle('is-low', H < 520);
    if (turned) { paintTools(); paintLeft(); }  // which buttons and cards are there depends on it
    // the two lines at the top share the row by what they hold, not half and half
    for (const n of [D.what, D.set]) n.style.maxWidth = 'none';
    D.set.classList.remove('is-short');
    if (W >= 760 && H >= 520) {
      const a = seen(D.what) ? D.what.offsetWidth : 0, z = seen(D.set) ? D.set.offsetWidth : 0, room = W - 36;
      if (a + z > room) { D.set.classList.add('is-short'); const keep = Math.max(room - a, Math.min(z, room * 0.5)); D.set.style.maxWidth = `${keep}px`; D.what.style.maxWidth = `${room - keep}px`; }
    } else { D.set.classList.add('is-short'); for (const n of [D.what, D.set]) n.style.maxWidth = ''; }
    host.classList.toggle('is-short', W >= 760 && H >= 520 && !tall && seen(D.bottom) && H - D.bottom.offsetHeight - 146 < Math.max(330, D.rail.querySelectorAll('.bn-knob').length * 53 + 24));
    const rail = seen(D.rail) ? D.rail.offsetLeft + D.rail.offsetWidth : 0;
    host.style.setProperty('--rail-r', `${rail}px`);  // its words may be wider in the font of another computer
    const dock = seen(D.bottom) ? D.bottom.offsetHeight + 12 : 0;
    host.style.setProperty('--dock-h', `${dock}px`);
    const card = !narrow && !tall && seen(D.right) ? D.right.offsetWidth + 12 : 0;
    host.style.setProperty('--card-r', `${card}px`);
    // the line of time stands between the cards while it fits there, otherwise it takes the whole bottom
    host.classList.toggle('is-under', !narrow && !tall && W - (seen(D.left) ? D.left.offsetLeft + D.left.offsetWidth : rail) - card - 36 < (host.classList.contains('is-line') ? 1000 : 700));
    const looks = seen(D.looks) ? D.looks.offsetWidth + 12 : 0;
    const row = tall ? Math.max(0, ...[D.left, D.right].filter(seen).map(n => n.offsetHeight + 12)) : 0;
    // whoever works on a face has to see it: its card takes its place even in a small window, and in a tiny one it goes under the face
    const near = narrow && facing() && seen(D.left), aside = near && W >= 760 && W - D.left.offsetLeft - D.left.offsetWidth - looks > 220;
    const l = (!narrow && !tall || aside) && seen(D.left) ? D.left.offsetLeft + D.left.offsetWidth : rail, r = card + looks, b = dock + row;
    const t = Math.max(seen(D.what) ? D.what.offsetTop + D.what.offsetHeight : 0, seen(D.set) ? D.set.offsetTop + D.set.offsetHeight : 0, D.tabs.offsetTop + D.tabs.offsetHeight);
    for (const [k, v] of Object.entries({ '--in-l': l, '--in-r': r, '--in-b': b, '--in-t': t })) host.style.setProperty(k, `${Math.round(v)}px`);
    const side = !D.videoBox.hidden && (B.watch ? draft.on() : B.video === 'side');
    const free = { l: l + 12, r: W - r - 12, t: t + 10, b: H - b - 10 - (seen(D.floor) ? D.floor.offsetHeight + 8 : 0) };  // the feet are what one looks at there
    B.open = { ...free };
    // the video stands beside the figure in a wide place and above it in a tall one
    const w = free.r - free.l, h = free.b - free.t, stack = side && w < h * 1.15;
    host.classList.toggle('is-stack', stack);
    const face = !D.face.hidden && (D.faceFilm.hidden ? 1 : 2);
    let down = 0, under = 0;
    if (stack) {
      const tall = Math.min(h * 0.42, w / videoAspect()), beside = (w - tall * videoAspect()) / 2 - 10;
      host.style.setProperty('--vid-h', `${Math.round(tall)}px`);
      free.t += tall + 8; under = tall + 8;
      // the face stands beside the video when there is room, or under it, and then the figure moves aside
      if (face && beside >= 80 * face) putFace(free.r - Math.min(beside, 200 * face), t + 10, Math.min(beside, 200 * face), face);
      else if (face) { const wide = Math.min(w * (face > 1 ? 0.42 : 0.3), 130 * face); putFace(free.r - wide, free.t, wide, face); free.face = { l: free.r - wide, b: free.t + wide / face, r: free.r }; free.r -= wide * 0.6; under += wide / face + 8; }
    } else if (side) {
      // what was filmed is one column: the face over the video it was taken from
      const most = w * 0.46 - 8, high = face ? Math.min(200, most / face, Math.max(h * 0.3, h - most / videoAspect() - 8)) : 0;
      down = face ? high + 8 : 0;
      const film = Math.min(most / videoAspect(), h - down), wide = film * videoAspect();
      host.style.setProperty('--vid-w', `${Math.round(wide)}px`);
      if (face) putFace(free.l, free.t + (h - film - down) / 2, high * face, face);
      free.l += Math.max(wide, high * face) + 8;
    } else if (face) {
      // under the small video while there is height for it, beside it otherwise
      const pip = !D.videoBox.hidden && !B.watch, below = pip ? h - D.videoBox.offsetHeight - 8 : 0, beside = pip && below < 110;
      if (near) {
        const room = w - (pip ? D.videoBox.offsetWidth + 12 : 0), wide = Math.min(room, Math.min(H * (aside ? 0.36 : 0.26), 260) * face);
        putFace(free.r - (room + wide) / 2, free.t, wide, face);
        under = Math.max(wide / face, pip ? D.videoBox.offsetHeight : 0) + 8;
        free.t += under;
      } else {
        const wide = pip ? Math.min(D.videoBox.offsetWidth, (beside ? Math.min(h, 170) : below) * face) : Math.min(w * (face > 1 ? 0.4 : 0.26), 170 * face);
        putFace(free.l + (beside ? D.videoBox.offsetWidth + 10 : pip ? 2 : 0), free.t + (pip && !beside ? D.videoBox.offsetHeight + 8 : 0), wide, face);
        if (w < 760) free.l += wide * 0.6;
      }
    }
    // the head or the tail of one on four would go under the video in the corner: he stands below it while there is height for him
    if (!side && !face && B.perf?.long && !D.videoBox.hidden && !B.watch && h - D.videoBox.offsetHeight > 240) free.t += D.videoBox.offsetHeight + 8;
    host.style.setProperty('--under-face', `${near && !aside ? Math.round(under) + 8 : 0}px`);
    // the windows on the left cover what is written there: the notes begin after them
    free.notes = !side && !stack ? Math.max(free.l, ...[D.videoBox, D.face].filter(n => seen(n)).map(n => n.offsetLeft + n.offsetWidth + 10)) : free.l;
    host.style.setProperty('--face-h', `${Math.round(down)}px`);
    if (inSet()) set.bringUp();
    captionYields();
    // the figure keeps its share of the open place when a card or the tracks take some of it
    const share = f => Math.min(5, f.H / Math.max(120, Math.min(f.b - f.t, (f.r - f.l) * 1.25)));
    free.H = H;
    if (B.main && B.free.H && !B.four) { const k = share(free) / share(B.free), at = B.main.orbit.target; if (Math.abs(k - 1) > 0.01) B.main.camera.position.sub(at).multiplyScalar(k).add(at); }
    B.free = free;
    fitDock();
  }

  function putFace(left, top, wide, across) {
    D.faceNote.hidden = wide < 200;  // there it would lie on the face
    for (const [k, v] of Object.entries({ left, top, width: wide, height: wide / across })) D.face.style[k] = `${Math.round(v)}px`;
  }

  function dragDock(ev) {
    const start = ev.clientY, size = D.timeHost.offsetHeight;
    const move = e => { host.style.setProperty('--time-h', `${Math.round(Math.max(120, Math.min(window.innerHeight * 0.6, size - e.clientY + start)))}px`); };
    const stop = () => { window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', stop); };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', stop);
    ev.preventDefault();
  }

  // ---- opening a character and a clip --------------------------------------------------------------------
  /** The version of a file on the disk, as the server tells it: an agent writes a new clip under the old name. */
  async function stampOf(root, path) {
    try {
      const res = await fetch(env.fileUrl(root, path), { headers: { Range: 'bytes=0-0' } });
      res.body?.cancel().catch(() => {});
      return res.ok ? res.headers.get('etag') || res.headers.get('last-modified') || '' : '';
    } catch (e) { return ''; }
  }
  const rewritten = async file => { const now = await stampOf(file.place, file.path); return Boolean(now) && now !== file.stamp; };

  const readModel = (root, path, url = env.fileUrl(root, path)) => loadModel(url, path.slice(path.lastIndexOf('.')).toLowerCase(), besideOf(path, at => env.fileUrl(root, at)));

  async function modelBytes(root, path) {
    const response = await fetch(env.fileUrl(root, path), { cache: 'no-store' });
    if (!response.ok) throw new Error(`Модель недоступна (${response.status})`);
    return response.arrayBuffer();
  }

  async function readFile(root, path, expectedSha) {
    const key = `${root}:${path}`, { files } = B, had = files.get(key);
    if (had && !(await rewritten(had))) return had;
    const stamp = await stampOf(root, path);
    // The receipt must identify the exact bytes given to the loader, even if a file is replaced during review.
    const glb = /\.glb$/i.test(path) && root !== 'figures';
    const bytes = glb ? await modelBytes(root, path) : null;
    const sha = bytes && globalThis.crypto?.subtle ? await digest(bytes) : null;
    if (expectedSha && sha !== expectedSha) throw Error('Версия GLB изменилась. Перечитай файлы проекта.');
    const loaded = bytes ? await loadModel(env.fileUrl(root, path), '.glb', besideOf(path, at => env.fileUrl(root, at)), bytes) : await readModel(root, path);
    const { skinned, joints } = asSkeleton(loaded.root);
    if (skinned) await Promise.race([loaded.ready, new Promise(ok => setTimeout(ok, 5000))]);  // it comes in painted; a lost picture does not hold it
    const file = { key, stamp, sha256: sha, place: root, path, ...loaded, skinned, joints, name: path.split('/').pop() };
    if (!skinned) files.set(key, file);  // a character is put in the scene and disposed with it, a clip is kept
    return file;
  }

  /** Open a file of the project: a model with a skin becomes the character, a bare skeleton — its movement.
   *  `onto`: the character is open already and the file brings only a movement for it, even if a copy of the body
   *  lies inside — `any` skeleton, or the `same` one only. `clean`: as it is in the file, its unfinished corrections wait.
   *  Returns whether it stands in the scene now: it did not open, or something else was opened meanwhile. */
  async function load({ root = 'companion', path, preferClip = '', clean = false, onto = '', expectedSha }) {
    if (!path) return false;
    if (B.watch) leaveWatch();
    if (!CLIP_EXT.test(path)) { toast('Станок открывает GLB, GLTF и FBX.', 'bad'); return false; }
    const mine = B.opening = ++B.load;
    B.openingKey = `${root}:${path}`;
    note(`Открываю ${path.split('/').pop()}…`);
    try {
      const file = B.file?.key === `${root}:${path}` && !(await rewritten(B.file)) ? B.file : await readFile(root, path, expectedSha);
      if (mine !== B.load) { if (file.skinned && file !== B.file) disposeHierarchy(file.root); return false; }
      if (expectedSha && file.sha256 !== expectedSha) {
        if (file.skinned && file !== B.file) disposeHierarchy(file.root);
        throw Error('Версия GLB изменилась. Перечитай файлы проекта.');
      }
      if (B.ws === 'rig' && !file.skinned) { note(''); toast('В этом файле нет сетки с весами.', 'bad'); return false; }
      const given = onto && file.skinned && file !== B.file && B.file?.skinned && file.clips.length > 0;
      if (given) file.perf = file.perf || new Performer(THREE, file.root);
      if (given && (onto === 'any' || sameRig(THREE, file.perf, B.perf))) return await setBase(file, preferClip, clean);
      if (file.skinned) return await setCharacter(file, preferClip, clean);
      if (B.perf) return await setBase(file, preferClip, clean);
      toast('В файле только скелет. Откройте персонажа, чтобы видеть движение на нём.');
      return await setCharacter(file, preferClip, clean);
    } catch (err) {
      if (mine === B.load) { note(''); toast(`Не открылось: ${err.message || err}`, 'bad'); }
      return false;
    } finally { if (mine === B.load) B.opening = 0; }
  }

  /** A clip of an open file chosen by hand: whatever is still on its way to the scene comes too late. */
  function openClip(file, name) { B.load += 1; B.showing += 1; B.opening = 0; return setBase(file, name); }

  async function setCharacter(file, preferClip = '', clean = false) {
    if (B.file !== file) {
      rig.detach();
      dropGhost(); dropProp(); look.drop(); physics.forget(); set.loose();
      disposeVolume(B.perf);
      B.file = file;
      stage().put(0, { root: file.root, clips: [] });
      file.root.traverse(o => { if (o.isMesh) o.frustumCulled = false; });
      B.perf = new Performer(THREE, file.root);
      file.rulesReady = readRules(file, B.perf);
      B.sel = -1; B.part = B.perf.rig.parts[0]?.id || '';
      B.gizmo.detach();
      refreshHandles();
      frame();
      look.dress();
    }
    return setBase(file, preferClip, clean);
  }

  async function setBase(file, preferClip = '', clean = false) {
    const clip = file.clips.find(c => c.name === preferClip) || file.clips[0] || null, who = B.file, mine = B.load;
    if (file !== who && who?.rulesReady) { await who.rulesReady; if (mine !== B.load || who !== B.file) return false; }  // a movement from another skeleton is laid by the rules of the character
    try { lay(THREE, B, file, clip, physics.own()); } catch (e) {
      note('');
      toast(`Движение не ложится на этого персонажа: ${e.message}.`, 'bad');
      return false;
    }
    B.turn += 1;
    physics.stop();
    if (B.sources.face) { B.faceFrom = `${file.place}|${file.path}`; studyFace(); }
    B.layer = B.doc.layers[0].id;
    B.history.reset(B.doc);
    Object.assign(B, { t: 0, keys: new Set(), item: '', range: null, marks: [], bodyMarks: [], hints: [], filmMarks: [], like: null, weight: null, looked: false, route: null, grounds: [], pace: 0, dirty: false, kept: '' });
    ground.tell();  // the panel of the floor leaves together with the clip it spoke of: a speed typed into it now would be lost
    setVideo(null);
    settle();
    note('');
    // a character who came only to be measured for a recipe is not judged: the clip he came with is nobody's result
    B.guest = Boolean(B.bringing) && B.bringing === file.key;
    moves.opened(B.guest ? '' : B.sources.base ? file.key : B.file.key);
    keptSpeed();
    B.draftWaits = clean; B.waiting = clean ? readDraft() : null;
    if (!clean) restoreDraft();
    changed(false);
    if (!B.doc.physics) physics.ownFromProject();
    B.timeline.fit();
    if (B.ghostOn) await showGhost(true);
    if (clip) frame();
    paintAll();
    return true;
  }

  const note = text => {
    // the request on the left is the next step already: the first question does not stand beside it once more
    const idle = !B.perf && !B.watch && !text && !inSet(), asks = idle && reviewing() && leftOpen() && B.side[B.ws] === 'make', first = idle && reviewing() && !asks && moves.isEmpty();
    D.empty.classList.toggle('is-start', first);
    host.classList.toggle('is-begin', first);
    if (first) { D.empty.hidden = false; B.noted = text; start.into(D.empty); return; }
    start.into(null);
    setChildren(D.empty, text ? el('p', {}, text) : idle ? el('p', {}, asks ? { video: 'Здесь появится ролик.', capture: 'Здесь появится движение.', body: 'Здесь появится движение на персонаже.' }[B.ws] : reviewing() ? moves.invite() : 'Откройте персонажа, клип или готовую фигуру из «Файлов».') : null);
    D.empty.hidden = !text && !idle;
    B.noted = text;
  };

  // ---- a movement at one of its stages -------------------------------------------------------------------
  /** Show a result of a movement: a video by itself, or its movement on the character with the first video beside. */
  async function show(move, stage, item) {
    const n = move.steps.length, tab = moves.tabOf(stage, n);
    B.at = { code: move.code, stage };
    try { localStorage.setItem(lastKey(), JSON.stringify({ ...B.at, tab })); } catch (e) { /* no storage */ }
    if (B.ws !== tab || inSet()) { const was = inSet(); if (tab === 'game') B.side.game = 'moves'; setWorkspace(tab, true, was); paintAll(); }
    const source = move.steps[0].filter(s => s.video).pop();
    const mine = B.showing += 1;
    // something opened by hand, or the next movement, goes before what is still being read
    const open = async what => { const read = load({ ...what, clean: true }), turn = B.load; await read; return mine === B.showing && turn === B.load; };
    if (!item) {
      watch('');
      note(stage ? 'На этом этапе ещё ничего нет: что делать дальше, написано справа.' : 'Ролика ещё нет. Закажите его или положите свой в «Сделать».');
    } else if (item.model && tab !== 'video') {
      // the project's own model comes with the end of the search; a copy found on the way may be the wrong one
      for (let i = 0; i < 240 && !relay.wayOf(move).character && env.files().searching; i += 1) { note('Ищу модель персонажа в проекте…'); await new Promise(r => { setTimeout(r, 250); }); }
      if (mine !== B.showing) return;
      const who = relay.characterOf(move);
      if (who && (B.file?.key !== `${who.root}:${who.path}` || await rewritten(B.file)) && !(await open(who))) return;
      if (mine !== B.showing) return;
      const [root, path] = splitKey(item.model);
      const has = who && B.file?.key === `${who.root}:${who.path}`;
      if (!(await open({ root, path, preferClip: move.code, onto: !has ? '' : tab === 'capture' ? 'any' : 'same' }))) return;
      if (openKey() !== item.model) { if (item.video) watch(item.video); moves.broken(item); paintAll(); return; }  // it did not open or does not fit him: that is just what he has to say of it
      if (B.sources.base && B.baseFile.key === item.model && source) { const [r, p] = splitKey(source.video); setVideo({ root: r, path: p, offset: B.videoStart || 0 }); B.video = tab === 'capture' ? 'side' : 'pip'; B.history.reset(B.doc); settle(); }
      if (B.ws === 'edit') bringDraft();  // «Правка» was pressed while the clip was being read
      paintAll();
      play(true);
    } else watch(item.video);
    paintAll();
  }

  /** The scene steps aside for a video: it has its own length and frame rate, the character stays as it was. */
  function watch(key) {
    B.load += 1; B.opening = 0;  // a character still on its way to the scene would take the video off it
    play(false);
    note('');
    B.t = 0; B.range = null; B.item = '';
    const [root, path] = key ? splitKey(key) : ['', ''];
    draft.off();
    B.watch = { root, path, length: 0, fps: 24 }; B.filmKey = '';
    D.player.onloadedmetadata = () => { shapeVideo(); if (B.watch?.path === path) { B.watch.length = D.player.duration; B.timeline.fit(); paintTime(); play(true); } };
    D.player.onerror = () => { if (B.watch?.path === path && path) note('Браузер не читает это видео.'); };
    if (path) { D.player.src = env.fileUrl(root, path); measureRate(); } else { D.player.removeAttribute('src'); D.player.load(); }
    D.videoNote.textContent = path.split('/').pop();
    applyViews(); paintTime();
  }

  function leaveWatch() {
    if (!B.watch) return;
    play(false);
    draft.off();
    B.watch = null; B.t = 0;
    setVideo(B.doc.video);
  }

  // A browser does not name the frame rate of a video: it is read from the moments its frames are shown at.
  function measureRate() {
    if (!D.player.requestVideoFrameCallback) return;
    const mine = B.watch, gaps = [];
    let last = null;
    const see = (now, frame) => {
      if (B.watch !== mine) return;
      if (last && frame.mediaTime > last.mediaTime && frame.presentedFrames - last.presentedFrames === 1) gaps.push(frame.mediaTime - last.mediaTime);
      last = frame;
      if (gaps.length < 12) { D.player.requestVideoFrameCallback(see); return; }
      const gap = gaps.sort((a, b) => a - b)[gaps.length >> 1], rate = 1 / gap;
      mine.fps = [8, 12, 15, 16, 24, 25, 30, 48, 50, 60].reduce((a, b) => (Math.abs(b - rate) < Math.abs(a - rate) ? b : a));
      paintTime(); showTime();
    };
    D.player.requestVideoFrameCallback(see);
  }

  // ---- cameras and helpers of the scene ------------------------------------------------------------------
  function setScene() {
    if (B.views) return;
    const cam = new THREE.PerspectiveCamera(38, 1, 0.01, 500);
    const orbit = new OrbitControls(cam, D.main);
    orbit.enableDamping = true; orbit.dampingFactor = 0.12;
    const flat = (node, dir, up) => {
      const c = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.01, 500);
      c.up.copy(up);
      const o = new OrbitControls(c, node);
      o.enableRotate = false;
      o.mouseButtons = { LEFT: THREE.MOUSE.PAN, MIDDLE: THREE.MOUSE.PAN, RIGHT: THREE.MOUSE.PAN };
      return { camera: c, el: node, orbit: o, dir, flat: true };
    };
    const hand = (node, side) => {
      const c = new THREE.PerspectiveCamera(30, 1, 0.005, 100);
      const o = new OrbitControls(c, node);
      o.enablePan = false;
      const v = { camera: c, el: node, orbit: o, side };
      o.addEventListener('start', () => { v.turned = true; });
      return v;
    };
    B.main = { camera: cam, el: D.main, orbit, main: true };
    const Y = new THREE.Vector3(0, 1, 0);
    B.views = [B.main, flat(D.front, new THREE.Vector3(0, 0, 1), Y), flat(D.side, new THREE.Vector3(1, 0, 0), Y),
      flat(D.top, new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, -1)), hand(D.handL, 'L'), hand(D.handR, 'R'), hand(D.faceView, 'face')];
    B.views.forEach(v => { v.prepare = ratio => prepareView(v, ratio); });
    B.proxy = new THREE.Object3D();
    B.gizmo = new TransformControls(cam, D.main);
    B.gizmo.setSize(0.7);
    B.gizmo.addEventListener('dragging-changed', ev => {
      orbit.enabled = !ev.value;
      if (B.gizmo.object === B.proxy) { if (ev.value) startPull(); else endPull(); return; }
      if (ev.value) physics.dragStart(); else { physics.dragEnd(); B.gizmoBusy = true; setTimeout(() => { B.gizmoBusy = false; }, 0); }
    });
    B.gizmo.addEventListener('objectChange', () => { if (B.grab) pull(); else physics.drag(); });
    B.gizmoView = B.gizmo.getHelper();
    const ball = new THREE.SphereGeometry(1, 16, 12);
    B.handles = new Map();
    B.handleMat = { free: new THREE.MeshBasicMaterial({ color: 0x86cdf6, depthTest: false, transparent: true, opacity: 0.85 }),
      held: new THREE.MeshBasicMaterial({ color: 0x57d490, depthTest: false, transparent: true, opacity: 0.95 }),
      chosen: new THREE.MeshBasicMaterial({ color: 0xf6b64c, depthTest: false, transparent: true }) };
    B.ball = ball;
    B.dot = new THREE.Mesh(ball, B.handleMat.chosen);
    B.path = new MotionTrail(THREE);
  }

  function prepareView(v, ratio) {
    v.orbit.update();
    const c = v.camera;
    if (v.flat) {
      const h = v.half || 1;
      c.left = -h * ratio; c.right = h * ratio; c.top = h; c.bottom = -h;
      c.updateProjectionMatrix();
    } else if (v.main && !B.four) {
      // the middle of the picture is the middle of what the cards leave open, not of the window
      const w = v.el.clientWidth, h = v.el.clientHeight, dx = Math.round((B.free.l + B.free.r - w) / 2), dy = Math.round((B.free.t + B.free.b - h) / 2), key = `${w}|${h}|${dx}|${dy}`;
      if (v.off !== key) { v.off = key; c.setViewOffset(w, h, -dx, -dy, w, h); }
    } else if (v.off || Math.abs(c.aspect - ratio) > 1e-4) { v.off = ''; c.clearViewOffset?.(); c.aspect = ratio; c.updateProjectionMatrix(); }
    B.gizmoView.visible = Boolean(v.main && B.gizmo.object && !B.playing);
    if (v.main) B.gizmoView.updateMatrixWorld();
    const px = v.flat ? (v.half || 1) * 2 / Math.max(1, v.el.clientHeight) : 0;
    const size = o => (v.flat ? px * 6 / c.zoom : c.position.distanceTo(o.position) * Math.tan(c.fov * Math.PI / 360) * 2 / Math.max(1, v.el.clientHeight) * 6);
    B.handles.forEach(h => { h.visible = B.tool === 'pull' && !v.side && !B.playing && !physics.open && !inSet(); h.scale.setScalar(size(h)); });
    if (B.glow) B.glow.group.visible = bonesOn() && !physics.open && v.side !== 'face';
    B.dot.visible = B.sel >= 0 && !B.playing && B.tool !== 'pull' && !inSet();
    B.dot.scale.setScalar(size(B.dot) * 0.75);
  }

  /** Look at the whole figure from three quarters, the flat views straight at it, the hand views at the palms. */
  function frame() {
    if (!B.perf) return;
    const box = new THREE.Box3();
    // a draft stands as it was put: the clip under it may look another way
    if (!set.draw(0) && !B.watch?.fit) B.perf.pose(B.t, B.doc, B.sources);
    B.perf.bones.forEach(b => box.expandByPoint(b.getWorldPosition(new THREE.Vector3())));
    const h = Math.max(B.perf.height, box.getSize(new THREE.Vector3()).length() * 0.6), mid = box.getCenter(new THREE.Vector3());
    const H = Math.max(1, D.main.clientHeight), room = Math.max(120, Math.min(B.free.b - B.free.t, (B.free.r - B.free.l) * 1.25));
    const far = h * 0.6 / Math.tan(B.main.camera.fov * Math.PI / 360) * (B.four ? 1 : Math.min(2.6, H / room));
    // one on four may turn any side to the camera on his way: there is room for his whole length
    const back = B.perf.long ? B.perf.middle() : null, across = back ? B.perf.long * 1.15 * H / (2 * Math.tan(B.main.camera.fov * Math.PI / 360) * Math.max(120, B.free.r - B.free.l)) : 0;
    if (back) mid.set(back.x, mid.y, back.z);
    // Files disagree which way a figure looks; its toes do not.
    // In a clip it may also have turned: a captured figure often walks another way than it stands at rest.
    const front = B.perf.facing();
    stage().figureFront = Math.atan2(front.x, front.z);
    const face = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), front);
    B.main.orbit.target.copy(mid);
    B.main.camera.position.copy(mid).add(new THREE.Vector3(0.55, 0.28, 1).normalize().applyQuaternion(face).multiplyScalar(Math.max(far * (B.watch?.fit ? 1.3 : 1.15), B.four ? 0 : across)));  // a draft leaps and has a hat on: more room for him
    B.main.camera.near = h / 200; B.main.camera.far = h * 60; B.main.camera.updateProjectionMatrix();
    B.views.filter(v => v.flat).forEach(v => {
      v.half = h * 0.66; v.camera.zoom = 1; v.camera.near = h / 100; v.camera.far = h * 40;
      v.orbit.target.copy(mid); v.camera.position.copy(mid).addScaledVector(v.dir.clone().applyQuaternion(v.dir.y ? new THREE.Quaternion() : face), h * 10);
      if (v.dir.y) v.camera.up.copy(front).negate();
    });
    B.views.filter(v => v.side).forEach(v => {
      const limb = B.perf.rig.limbs[`arm${v.side}`];
      if (!limb) return;
      const at = handCentre(v.side);
      v.orbit.target.copy(at); v.at = at.clone();
      v.camera.near = h / 500; v.camera.far = h * 20;
      v.turned = false;
      v.camera.position.copy(at).add(openSide(at, v.side).multiplyScalar(h * 0.42));
    });
    followFace(true);
    B.pivot = mid.clone();
    B.hipsAt = figureAt(); B.hipsBy = Boolean(ground.place());
  }

  /** Where the camera takes the figure to be: its middle, or its way without their sway while the floor goes under it. */
  function figureAt() {
    const at = ground.place();
    return at ? new THREE.Vector3(at[0], 0, at[1]) : B.perf.middle();
  }

  function handCentre(side) {
    const limb = B.perf.rig.limbs[`arm${side}`], f = B.perf.rig.fingers[side], list = [limb.end, ...Object.values(f).map(c => c[0])];
    const at = new THREE.Vector3();
    list.forEach(i => at.add(B.perf.bones[i].getWorldPosition(new THREE.Vector3())));
    return at.multiplyScalar(1 / list.length);
  }

  /** The camera goes with the figure over the floor; a hand camera goes with its hand. */
  /** From where a hand is seen past the body: away from the spine, a little from above and from the front. */
  function openSide(at, side) {
    const p = i => B.perf.bones[i].getWorldPosition(new THREE.Vector3()), { limbs, hips } = B.perf.rig, arms = ['armL', 'armR'].map(id => limbs[id]).filter(Boolean);
    // On a standalone arm the camera looks out from the shoulder. There is no pelvis to follow.
    const high = arms.reduce((v, l) => v.add(p(l.upper)), new THREE.Vector3()).multiplyScalar(1 / arms.length);
    const low = B.perf.bones[hips] ? p(hips) : high, axis = high.clone().sub(low);
    const near = low.clone().addScaledVector(axis, Math.min(1.1, Math.max(0, at.clone().sub(low).dot(axis) / Math.max(1e-9, axis.lengthSq()))));
    const out = at.clone().sub(near).divideScalar(B.perf.height * 0.25), front = B.perf.facing();
    if (out.length() > 1) out.normalize();
    const own = arms.length > 1 ? p(limbs[`arm${side}`].upper).sub(high).normalize().multiplyScalar(0.35) : new THREE.Vector3();
    return out.add(own).addScaledVector(front, 0.45).add(new THREE.Vector3(0, 0.3, 0)).normalize();
  }
  /** Beside the face of the video the camera looks from where the video does, so the two are compared straight.
   *  Alone it rides with the head: the face is what is asked for, however the figure turns. */
  function followFace(anew = false) {
    const v = B.views.find(x => x.side === 'face'), spot = !D.face.hidden && B.perf.faceSpot();
    if (!spot) return;
    const at = B.perf.bones[spot.bone].localToWorld(spot.at.clone()), ride = D.faceFilm.hidden, turn = ride ? B.perf.turnOf(spot.bone) : B.perf.lookTurn(spot.bone), Y = new THREE.Vector3(0, 1, 0);
    v.camera.up.copy(Y).applyQuaternion(turn);
    if (anew || !v.at || ride !== v.ride) {
      const far = spot.size * 1.05 / Math.tan(v.camera.fov * Math.PI / 360);
      v.turned = false; v.camera.near = far / 50; v.camera.far = far * 40;
      v.camera.position.copy(B.perf.front).applyQuaternion(turn).multiplyScalar(far).add(at);
    } else v.camera.position.sub(v.at).applyQuaternion(turn.clone().multiply(v.turn.invert())).add(at);
    v.orbit.target.copy(at); Object.assign(v, { at, turn, ride });
  }

  /** The picture of the video at its second `t`, only the face: the reader wrote down where it was in every frame. */
  function drawFaceFilm(t) {
    const track = B.sources?.face, v = B.doc?.video;
    if (D.face.hidden || D.faceFilm.hidden || !track?.at || !v) return;
    const place = facePlace(track, frameAt(track, onVideo(offVideo(B.videoTimes), t - (v.offset || 0))));
    if (!place) return;
    drawFace(D.faceFilm.getContext('2d'), D.player, place, 0, 0, D.faceFilm.width);
    D.faceNote.textContent = !place.seen ? 'В ролике лица сейчас не видно' : B.doc.face ? 'Лицо: ролик и персонаж' : 'Лицо персонажа отключено';
  }

  function followFigure() {
    const now = B.hipsAt && figureAt();
    if (now) {
      const d = now.clone().sub(B.hipsAt), calm = Boolean(ground.place());
      d.y = 0;
      if (calm !== B.hipsBy) { B.hipsBy = calm; d.set(0, 0, 0); }  // the point the camera goes after is another one: it stays where it stands
      if ((B.follow || calm) && !physics.trying && d.length() > 1e-6) B.views.filter(v => !v.side).forEach(v => { v.camera.position.add(d); v.orbit.target.add(d); });
      B.hipsAt.copy(now);
    }
    followFace();
    if (B.hands) B.views.filter(v => v.side && B.perf.rig.limbs[`arm${v.side}`]).forEach(v => {
      const at = handCentre(v.side), d = at.clone().sub(v.at || at);
      v.camera.position.add(d); v.orbit.target.add(d); v.at = at;
      if (v.turned) return;  // the person looks from where they want
      const now = v.camera.position.clone().sub(at), far = now.length();
      v.camera.position.copy(at).add(now.normalize().lerp(openSide(at, v.side), B.playing ? 0.12 : 1).normalize().multiplyScalar(far));
    });
  }

  function applyViews() {
    if (!B.views) return;
    if (B.ws === 'rig') { host.classList.remove('is-watch'); rig.open(); return; }  // the video is left behind, and with it the scene it had covered
    D.views.classList.toggle('is-four', B.four);
    D.scene.classList.toggle('is-four-hands', B.four && B.hands);
    D.main.firstChild.textContent = B.four ? 'Свободная камера' : '';
    D.handL.hidden = !(B.hands && B.perf?.rig.limbs.armL);
    D.handR.hidden = !(B.hands && B.perf?.rig.limbs.armR);
    const face = (B.faces || facing()) && !B.watch && !B.four && (B.sources?.base || set.live || facing()) && B.perf?.faceSpot(), anew = face && D.face.hidden;
    D.face.hidden = D.faceView.hidden = !face;
    D.faceFilm.hidden = !(face && B.doc.video && B.sources.face?.at && !inSet());
    D.face.classList.toggle('is-alone', D.faceFilm.hidden);
    if (D.faceFilm.hidden) D.faceNote.textContent = B.doc?.face || inSet() || facing() ? 'Лицо' : 'Лицо: движения для него нет';
    if (anew) followFace(true);
    const tried = draft.on();  // the draft of a video stands beside it
    stage().views = tried ? B.views.filter(v => v.main) : B.watch ? [] : B.views.filter(v => (v.main || (v.flat ? B.four : !v.el.hidden)));
    host.classList.toggle('is-watch', Boolean(B.watch) && !tried);
    look.legend();
    D.videoBox.hidden = B.watch ? !B.watch.path : inSet() || B.video === 'off' || !B.doc.video;
    D.compare.hidden = Boolean(B.watch) || !B.sources?.base;
    D.points.hidden = D.compare.hidden || B.ws !== 'edit' || !B.doc.video;
    host.classList.toggle('is-video-side', tried || !B.watch && B.video === 'side' && !D.videoBox.hidden);
    host.classList.toggle('is-video-pip', !B.watch && B.video === 'pip' && !D.videoBox.hidden);
    host.classList.toggle('is-four', B.four && !B.watch);
    layout();
    stage().fit();
  }

  // A video by itself is its own clock: playing it by seeks would stutter.
  function drawWatch() {
    const v = D.player;
    if (v.readyState < 1) return;
    const from = B.range ? B.range[0] : 0, to = B.range ? B.range[1] : duration();
    if (B.playing) {
      if (v.playbackRate !== B.speed) v.playbackRate = B.speed;
      if (B.range && (v.currentTime > to || v.currentTime < from - 0.05)) { if (B.loop || v.currentTime < from) v.currentTime = from; else { play(false); B.t = to; } }
      if (v.ended) { if (B.loop) { v.currentTime = from; v.play().catch(() => {}); } else play(false); } else if (v.paused && !v.seeking) v.play().catch(() => {});
      B.t = Math.min(duration(), v.currentTime);
      showTime();
    } else {
      if (!v.paused) v.pause();
      const want = Math.min(v.duration - 1e-3, B.t + 0.5 / fps());  // the middle of the frame: its edge may show the one before
      if (Math.abs(v.currentTime - want) > 0.25 / fps() && !v.seeking) v.currentTime = want;
    }
  }

  /** The weight of the figure that is open, over it and on the floor. */
  function drawWeight() {
    const on = B.heft && B.perf.scales;
    if (B.weigh && (!on || B.weigh.perf !== B.perf)) { B.weigh.dispose(); B.weigh = null; }
    if (!on) return;
    if (!B.weigh) { B.weigh = new WeightShow(THREE, B.perf); stage().slots[0].helpers.add(B.weigh.group); }
    B.weigh.group.visible = true;
    B.weigh.draw(B.grab ? null : B.weight, Math.round(B.t * fps()));
  }

  /** How many times as fast as it was made the movement goes at `t`: as it will in the file. */
  const tempoAt = t => (B.doc.tempo?.length ? paceAt(B.doc, t, B.doc.range || [0, duration()]) : 1);

  function beforeDraw(delta) {
    if (B.ws === 'rig') { rig.draw(); return; }
    faceSound.sync(!B.watch && !inSet());
    if (B.weigh) B.weigh.group.visible = false;
    if (B.path?.group.visible) B.path.range(B.range);
    if (B.watch || inSet()) ground.rest();
    if (B.watch) { drawWatch(); if (draft.on()) { draft.draw(); B.handles.forEach(h => { h.visible = false; }); followFigure(); } spots.draw(); return; }
    if (!B.perf) return;
    if (inSet()) { drawSet(delta); return; }
    if (B.playing) {
      const from = B.range ? B.range[0] : 0, to = B.range ? B.range[1] : duration();
      B.t += delta * B.speed * tempoAt(B.t);
      if (B.t < from) B.t = from;
      if (B.t > to) { if (B.loop) { ground.round(); B.t = from + (B.t - to) % Math.max(1e-3, to - from); } else { B.t = to; play(false); } }
      showTime();
    }
    if (!physics.pose(delta)) {
      B.perf.pose(B.t, B.doc, B.sources);
      if (B.side[B.ws] === 'check') paintVolumeReport();
    }
    if (B.ws === 'edit' && B.side.edit === 'face') face.tick();
    if (B.ghost && B.ghostOn) B.ghost.perf.pose(B.t, B.ghost.doc, { base: B.sources.base && B.ghost.base, strips: new Map() });
    look.draw(`${B.t.toFixed(4)}|${B.mapNo || 0}`);
    drawWeight();
    ground.draw();
    followFigure();
    syncVideo();
    const film = [D.face.hidden || D.faceFilm.hidden, B.sources.face, B.doc.face, B.doc.video, B.videoTimes];
    if (film.some((x, i) => x !== B.filmed?.[i])) { B.filmed = film; D.refilm(); }  // else it is drawn when its picture comes
    B.perf.rig.limbs && B.handles.forEach((h, i) => {
      B.perf.bones[i].getWorldPosition(h.position);
      const limb = limbOf(i);
      const held = limb && B.doc.pins.some(p => p.limb === limb[0] && heldAt(p, B.t).w > 0);
      h.material = i === B.sel ? B.handleMat.chosen : held ? B.handleMat.held : B.handleMat.free;
    });
    if (B.sel >= 0) B.perf.bones[B.sel].getWorldPosition(B.dot.position);
    if (B.sel >= 0 && !B.grab) placeProxy();
    if (B.glow && bonesOn()) B.glow.follow();
    physics.draw();
    writeNotes();
    spots.draw();
  }

  /** The set lives by its own time: no video, no marks, no frame that one could go back to. */
  function drawSet(delta) {
    if (!set.draw(B.playing ? delta * B.speed : 0)) B.perf.pose(B.t, B.doc, B.sources);
    look.draw(`${B.playing ? performance.now() : 'still'}|${B.mapNo || 0}`);
    followFigure();
    if (!D.player.paused) D.player.pause();
    if (B.calls.nodes.size) B.calls.clear();
    B.handles.forEach(h => { h.visible = false; });
    if (B.glow && bonesOn()) B.glow.follow();
    spots.draw();
  }

  // ---- choosing and moving bones ---------------------------------------------------------------------------
  function refreshHandles() {
    B.handles.forEach(h => h.removeFromParent());
    B.handles.clear();
    if (!B.perf) return;
    const list = Object.values(B.perf.rig.limbs).map(l => l.end);
    if (B.perf.rig.hips >= 0) list.push(B.perf.rig.hips);
    const helpers = stage().slots[0].helpers;
    B.glow?.dispose();
    B.glow = new GlowBones(THREE, B.perf);
    helpers.add(B.glow.group);
    list.forEach(i => {
      const h = new THREE.Mesh(B.ball, B.handleMat.free);
      h.renderOrder = 10;
      helpers.add(h);
      B.handles.set(i, h);
    });
    B.dot.renderOrder = 9;
    helpers.add(B.proxy, B.gizmoView, B.dot, B.path.group);
  }

  /** The surface of the figure under a point of the window: { bone, point, mesh }. */
  function hitAt(v, x, y) {
    const r = v.el.getBoundingClientRect(), ray = new THREE.Raycaster(), meshes = [];
    ray.setFromCamera(new THREE.Vector2((x - r.left) / r.width * 2 - 1, 1 - (y - r.top) / r.height * 2), v.camera);
    B.file.root.traverse(o => { if (o.isSkinnedMesh && o.visible) { o.boundingSphere = null; o.boundingBox = null; meshes.push(o); } });
    const hit = ray.intersectObjects(meshes, false)[0];
    if (!hit) return null;
    const { skinIndex, skinWeight } = hit.object.geometry.attributes, sum = new Map();
    for (const vert of [hit.face.a, hit.face.b, hit.face.c]) for (let k = 0; k < 4; k += 1) {
      const j = skinIndex.getComponent(vert, k);
      sum.set(j, (sum.get(j) || 0) + skinWeight.getComponent(vert, k));
    }
    const bone = B.perf.bones.indexOf(hit.object.skeleton.bones[[...sum].sort((a, b) => b[1] - a[1])[0][0]]);
    return bone < 0 ? null : { bone, point: hit.point, mesh: hit.object.userData?.name || hit.object.name || '' };
  }

  function pickInScene(node, ev) {
    if (!B.perf) return;
    const v = B.views.find(x => x.el === node);
    if (!v) return;
    const r = node.getBoundingClientRect();
    const p = new THREE.Vector2((ev.clientX - r.left) / r.width * 2 - 1, 1 - (ev.clientY - r.top) / r.height * 2);
    if (ev.button === 0 && B.ws === 'edit' && B.path?.group.visible && !physics.trying) {
      const t = B.path.pick(v.camera, p, r, B.t);
      if (t !== null) { seek(t); return; }
    }
    if (B.tool === 'pull') {
      let best = -1, d = 16;
      B.handles.forEach((h, i) => {
        const s = h.position.clone().project(v.camera);
        const n = Math.hypot((s.x - p.x) * r.width / 2, (s.y - p.y) * r.height / 2);
        if (n < d) { d = n; best = i; }
      });
      if (best >= 0) { choose(best); return; }
    }
    const i = hitAt(v, ev.clientX, ev.clientY)?.bone ?? -1;
    if (i >= 0) choose(B.tool === 'pull' ? pullable(i) : i);
  }

  // Pulling works on the end of a limb or on the pelvis: a touch anywhere on a limb means its end.
  function pullable(i) {
    const part = B.perf.rig.partOf[i];
    const id = { armL: 'armL', armR: 'armR', fingersL: 'armL', fingersR: 'armR', legL: 'legL', legR: 'legR', toesL: 'legL', toesR: 'legR' }[part];
    return id && B.perf.rig.limbs[id] ? B.perf.rig.limbs[id].end : B.perf.rig.hips >= 0 ? B.perf.rig.hips : i;
  }

  function choose(i) {
    B.sel = i;
    if (i >= 0) B.part = B.perf.rig.partOf[i];
    if (i >= 0 && B.tool === 'pull' && !B.handles.has(i)) B.tool = 'turn';
    physics.touched(i);
    B.glow?.tint(i, i >= 0 ? B.part : '');
    hold();
    paintTrail();
    paintTools(); paintLeft(); paintRight(); paintTime();
    B.timeline.reveal(`part:${B.part}`);
  }

  function placeProxy() {
    const bone = B.perf.bones[B.sel];
    bone.getWorldPosition(B.proxy.position);
    bone.getWorldQuaternion(B.proxy.quaternion);
    B.proxy.updateMatrixWorld(true);
  }

  function hold() {
    if (physics.open) {
      const knob = physics.knob;
      if (!knob) { B.gizmo.detach(); return; }
      if (!knob.parent) stage().slots[0].helpers.add(knob);
      B.gizmo.attach(knob); B.gizmo.setMode('translate'); B.gizmo.setSpace('world');
      return;
    }
    if (B.sel < 0 || !B.perf || B.ws !== 'edit') { B.gizmo.detach(); return; }
    placeProxy();
    B.gizmo.attach(B.proxy);
    B.gizmo.setMode(B.tool === 'pull' ? 'translate' : 'rotate');
    B.gizmo.setSpace(B.tool === 'pull' ? 'world' : B.local ? 'local' : 'world');
  }

  function startPull() {
    play(false);
    B.t = snap(B.t); showTime();
    B.perf.pose(B.t, B.doc, B.sources);
    placeProxy();
    const turnOf = i => B.perf.bones[i].getWorldQuaternion(new THREE.Quaternion()), placeOf = i => B.perf.bones[i].getWorldPosition(new THREE.Vector3());
    B.grab = { at: placeOf(B.sel), turn: turnOf(B.sel), eased: B.sources.helpers?.eased.get(B.sel)?.clone(), limb: limbOf(B.sel)?.[1] || null,
      feet: Object.values(B.perf.rig.limbs).filter(l => l.kind === 'leg').map(l => ({ l, at: placeOf(l.end), turn: turnOf(l.end) })),
      shift: B.sel === B.perf.rig.hips ? evalCurve(layer().bones[boneName(B.sel)]?.p, B.t, 3) : null };
  }

  function pull() {
    const { perf, doc, sources, grab } = B, L = layer(), dur = duration();
    perf.pose(B.t, doc, sources);
    if (B.tool === 'turn') {
      perf.turnTo(B.sel, B.proxy.quaternion, grab.eased, B.t, doc, sources, L, B.spread, dur);
    } else if (grab.limb) {
      B.short = perf.solveLimb(grab.limb, B.proxy.position, grab.turn);
      perf.keep([grab.limb.upper, grab.limb.lower, grab.limb.end], B.t, doc, sources, L, B.spread, dur);
    } else if (grab.shift) {
      const d = B.proxy.position.clone().sub(grab.at);
      correct(L.bones, boneName(B.sel), 'p', B.t, [grab.shift[0] + d.x, grab.shift[1] + d.y, grab.shift[2] + d.z], B.spread, dur, B.perf.cyclic);
      perf.pose(B.t, doc, sources);
      for (const f of grab.feet) {
        perf.solveLimb(f.l, f.at, f.turn);
        perf.keep([f.l.upper, f.l.lower, f.l.end], B.t, doc, sources, L, B.spread, dur);
      }
    }
    B.dirty = true;
    paintTime();
    paintAngles();
  }

  function endPull() {
    B.grab = null;
    B.gizmoBusy = true; setTimeout(() => { B.gizmoBusy = false; }, 0);
    if (B.short > 0.01 * B.perf.height && B.tool === 'pull') toast(`Не дотянулась на ${num(B.short * 100, 0)} см: конечность уже прямая.`);
    B.short = 0;
    changed();
    hold();
  }

  // ---- changes ---------------------------------------------------------------------------------------------
  function changed(commit = true) {
    bear(THREE, B);
    physics.changed();
    if (commit && B.history.commit(B.doc)) keepDraft();
    B.dirty = unsaved();
    clearTimeout(B.checkTimer);
    B.mapNo = (B.mapNo || 0) + 1;
    B.checkTimer = setTimeout(() => { if (inSet() || B.ws === 'rig') return; relive(); runCheck(); }, 180);
    paintTabs(); paintTime(); paintRight(); paintTransport(); paintWhat(); paintTrail();
    if (B.ws === 'edit' && ['parts', 'physics', 'face'].includes(B.side.edit)) paintLeft();
    B.glow?.tint(B.sel, B.part);
  }

  // Ears, a tail, hair and clothes answer the whole movement, so any change of it is a new swing for them.
  function relive() {
    if (!B.perf || !B.sources.base) return;
    if (!B.perf.springs && !B.perf.autos && !physics.on) return;
    B.perf.enliven(B.doc, B.sources, duration());
    B.perf.pose(B.t, B.doc, B.sources);
  }

  function runCheck() {
    if (!B.perf || !B.sources.base) return;
    inspect(B);
    B.looked = true;
    B.perf.pose(B.t, B.doc, B.sources);
    look.scan();  // the surface takes longer: its findings come later, by bites
    foundMarks();
  }

  /** The movement first, then the skin: a stretched armpit is the figure's, not the clip's. */
  const marksNow = () => (reviewing() && B.guest ? [] : [...B.hints, ...B.filmMarks, ...B.bodyMarks, ...look.marks]);  // a mistake is drawn over a hint

  function foundMarks() {
    B.marks = marksNow();
    paintTime(); paintTools();
    if (B.ws === 'edit' && !['library', 'face'].includes(B.side.edit)) paintLeft(); else if (reviewing()) paintRight();
  }

  /** Go to a finding: its part, its frames, the worst of them, and the map that shows it. */
  function goMark(m) {
    B.part = m.part; B.range = [snap(m.from), snap(m.to)]; B.rangeRow = `part:${m.part}`;
    if (B.ws === 'edit') { const i = B.perf.byName.get(m.bone); if (i !== undefined) choose(i); }
    look.show(m);
    if (looseWeight([m]).length && !B.heft) { B.heft = true; paintTools(); }
    seek(m.when ?? (m.from + m.to) / 2);
    paintTime();
  }

  function step(doc) {
    if (!doc) return;
    B.doc = doc;
    if (!B.doc.layers.some(l => l.id === B.layer)) B.layer = B.doc.layers[B.doc.layers.length - 1].id;
    B.keys = new Set();
    readStrips();
    const face = B.doc.face?.src;  // a step back may bring another track
    if (face && `${face.root}|${face.path}` !== B.faceFrom) readFace(face, true);
    if (filmOf(B.doc.video) !== B.filmKey) setVideo(B.doc.video);
    else if (B.doc.video) B.doc.video.length ||= D.player.duration || 0;  // the browser told it after this step was kept
    keepDraft(); physics.remember(); asHeld();
    changed(false); hold(); paintLeft(); applyViews();
  }

  const keyId = (l, ref) => `${l.id}|${ref.kind}|${ref.bone}|${ref.t.toFixed(4)}`;
  const chosenRefs = () => B.doc.layers.map(l => [l, layerKeys(l).filter(k => B.keys.has(keyId(l, k)))]).filter(([, r]) => r.length);

  function moveChosen(dt, done) {
    if (dt) {
      const next = new Set();
      chosenRefs().forEach(([l, refs]) => moveKeys(l, refs, dt, duration()).forEach(r => next.add(keyId(l, r))));
      B.keys = next;
    }
    if (done) changed(); else paintTime();
  }

  function dragItem(was, edge, dt, done) {
    if (was.type === 'remark') { moves.dragRemark(was, edge, dt); if (done) moves.dragged(true); return; }
    const item = [...B.doc.strips, ...B.doc.pins].find(i => i.id === was.id);
    if (!item) return;
    // in a clip that repeats a hold may lie across the end; its part drawn at the other end is the same hold, `shift` away
    const min = 2 / fps(), dur = duration(), low = item.cycle ? -Infinity : 0, high = item.cycle ? Infinity : dur;
    if (edge === 'all') { item.at = Math.min(high - was.len, Math.max(low, was.at + dt)); }
    else if (edge === 'from') { const at = Math.min(was.at + was.len - min, Math.max(low, was.at + dt)); item.len = was.at + was.len - at; item.at = at; if (was.type === 'strip') item.from = (was.from || 0) + (at - was.at) * (item.rate || 1); }
    else { item.at = was.at; item.len = Math.min(high - was.at, Math.max(min, was.len + dt)); }
    item.at -= was.shift || 0;
    if (item.cycle) {
      item.len = Math.min(item.len, item.cycle);
      const back = item.at >= item.cycle ? -item.cycle : item.at + item.len <= 0 ? item.cycle : 0;
      item.at += back; if (item.drift) item.since = was.since + back;
    }
    item.fadeIn = Math.min(item.fadeIn, item.len / 2); item.fadeOut = Math.min(item.fadeOut, item.len / 2);
    if (done) changed(); else paintTime();
  }

  function dragCurve(key, axis, dv, done) {
    const name = boneName(B.sel);
    for (const l of B.doc.layers) {
      const k = (l.bones[name]?.r || []).find(x => keyId(l, { kind: 'r', bone: name, t: x.t }) === key.id);
      if (!k) continue;
      if (B.curveStart?.id !== key.id) B.curveStart = { id: key.id, v: k.v.slice() };
      if (dv !== null) k.v[axis] = B.curveStart.v[axis] + dv;
      break;
    }
    if (done) { B.curveStart = null; changed(); } else paintTime();
  }

  function removeChosen() {
    if (B.keys.size) chosenRefs().forEach(([l, refs]) => dropKeys(l, refs));
    else if (B.item) {
      const gone = together(B.doc, B.item);
      B.doc.strips = B.doc.strips.filter(s => !gone.includes(s));
      B.doc.pins = B.doc.pins.filter(p => p.id !== B.item);
      B.item = '';
    } else return;
    B.keys = new Set();
    changed();
  }

  /** Hold the end of a limb where it is now (or at `t0`) over the range. */
  function pin(limbId, from, to, t0, quiet = false) {
    const limb = B.perf.rig.limbs[limbId];
    if (!limb) return;
    B.perf.pose(t0, B.doc, B.sources);
    const bone = B.perf.bones[limb.end], fade = 0.1;
    const a = Math.max(0, from - fade), b = Math.min(duration(), to + fade), at = bone.getWorldPosition(new THREE.Vector3());
    // a foot is never put inside the floor: it rises until neither the ankle nor the toe is below where they stand
    if (limb.stands) at.y += Math.max(0, ...[limb.end, limb.toe].filter(i => i >= 0).map(i => standOf(B.perf).world[i].y - B.perf.bones[i].getWorldPosition(new THREE.Vector3()).y));
    const item = { id: newId('pin'), limb: limbId, at: a, len: b - a, fadeIn: from - a, fadeOut: b - to,
      pos: at.toArray(), quat: bone.getWorldQuaternion(new THREE.Quaternion()).toArray() };
    if (limb.stands && B.pace > 0) Object.assign(item, { drift: [...(B.grounds?.find(g => g.limb === limbId && g.from <= t0 && g.to >= t0)?.goes || B.floor)], since: t0 });
    B.doc.pins.push(item);
    B.item = item.id;
    if (!quiet) changed();
  }

  function standFeet(found) {
    const pins = pinFeet(B, found);
    B.item = found.length === 1 && pins.length ? pins.at(-1).id : '';
    changed();
  }

  function rightWeight(found) {
    const was = JSON.stringify(B.doc);
    settleWeight(B, found);
    if (JSON.stringify(B.doc) === was) {
      B.perf.pose(B.t, B.doc, B.sources);
      toast(found.every(m => m.kind === 'balance') ? 'Не выровнялось: похоже, здесь персонаж падает на самом деле. Поправить можно тазом и стопами.' : 'Само не выровнялось. Поправить можно тазом и стопами на этих кадрах.', 'bad');
      return;
    }
    changed();
  }

  /** The body goes as one here: let its parts go one after another, and show at once how it was. */
  function spreadOut(hints) {
    if (spots.armed) { toast('Заверши пометку на кадре.'); return; }
    play(false);
    let made;
    try { made = setApart(B, hints); } finally { B.perf.pose(B.t, B.doc, B.sources); }
    if (made.kept.length) toast(hints.length > 1 ? `Не развелось мест: ${made.kept.length}. ${made.kept[0].why}` : made.kept[0].why, 'bad');
    if (!made.done.length) return;
    B.layer = made.done.at(-1).layer.id;
    B.keys.clear();
    changed();
    goMark(made.done[0].hint);
    choose(-1);  // the rings of a bone would lie over what has changed
    if (!B.ghostOn) showGhost(true).catch(e => toast(e.message, 'bad'));
  }
  function dropLayer(l) {
    B.doc.layers = B.doc.layers.filter(x => x.id !== l.id);
    if (B.doc.layers.every(x => x.way)) B.doc.layers.push(newLayer('Правки'));
    B.layer = B.doc.layers.at(-1).id;
    changed();
  }

  function setUpright(found) { putUpright(B, found); changed(); }
  /** A finding is the style of this figure: it is told of no more, until it is asked for again. */
  function callMeant(kind, yes = true) { B.doc.fine = [...(B.doc.fine || []).filter(k => k !== kind), ...(yes ? [kind] : [])]; changed(); }

  async function addStrip(part, file, clip) {
    B.item = takePart(THREE, B, part, file, clip, B.range || undefined).id;
    B.take = '';
    changed();
    paintLeft();
  }

  /** The clips of the strips that have come with an assembly or a step back; a piece is one file for all of its strips. */
  function readStrips() {
    const all = B.doc.strips.filter(s => !B.sources.strips.has(s.id));
    all.filter((s, i) => !s.piece || all.findIndex(x => x.piece === s.piece) === i).forEach(readStrip);
  }

  async function readStrip(s) {
    const { turn } = B;
    try {
      const file = B.file.key === `${s.src.root}:${s.src.path}` ? B.file : await readFile(s.src.root, s.src.path);
      await B.file?.rulesReady;
      if (turn !== B.turn) return;  // another clip is open by now
      const clip = file.clips.find(c => c.name === s.src.clip);
      if (clip) { const src = sourceOf(THREE, B, file, clip); together(B.doc, s.id).forEach(x => B.sources.strips.set(x.id, src)); }
      changed(false);
    } catch (e) { toast(`${s.piece ? `Кусок «${s.says}»` : `Клип для «${partTitle(s.part)}»`} не открылся: ${e.message}`, 'bad'); }
  }

  // ---- video, the clip before the corrections, a thing in the hand -------------------------------------------
  /** The box beside the figure takes the shape of the picture: no black bars. */
  const videoAspect = () => (D.player.videoWidth && D.player.videoHeight ? D.player.videoWidth / D.player.videoHeight : 16 / 9);
  function shapeVideo() { if (D.player.videoWidth) { D.videoBox.style.setProperty('--aspect', `${D.player.videoWidth} / ${D.player.videoHeight}`); layout(); } }
  const filmOf = v => (v ? `${v.root}:${v.path}` : '');
  function setVideo(v) {
    B.doc.video = v; B.filmKey = filmOf(v);
    if (v) {
      D.player.src = env.fileUrl(v.root, v.path);
      D.player.onloadedmetadata = () => { shapeVideo(); v.length = D.player.duration; paintTime(); };
      D.player.onerror = () => { D.videoNote.textContent = 'Браузер не читает это видео'; };
      D.videoNote.textContent = v.path.split('/').pop();
    } else { D.player.removeAttribute('src'); D.player.load(); }
    applyViews();
  }

  function syncVideo() {
    const v = B.doc.video;
    if (!v || B.video === 'off' && D.faceFilm.hidden || D.player.readyState < 1) return;
    const of = inVideo(B), now = of(B.t), want = Math.min(D.player.duration - 0.001, Math.max(0, now));
    if (B.playing && now < D.player.duration) {
      const rate = Math.min(16, Math.max(0.0625, B.speed * tempoAt(B.t) * (of(B.t + 0.02) - of(B.t - 0.02)) / 0.04));  // what a browser can
      if (Math.abs(D.player.playbackRate - rate) > 0.01) D.player.playbackRate = rate;
      if (D.player.paused) D.player.play().catch(() => {});
      if (Math.abs(D.player.currentTime - want) > 0.12) D.player.currentTime = want;
    } else {
      if (!D.player.paused) D.player.pause();
      if (Math.abs(D.player.currentTime - want) > 0.4 / fps() && !D.player.seeking) D.player.currentTime = want;
    }
  }

  /** The movement against its video, moment by moment, on one page. */
  async function compare(ev, count = 8) {
    const v = B.doc?.video;
    if (!v || !B.perf || !B.sources?.base || D.compare.disabled) return;
    D.compare.disabled = true;
    const at = new THREE.Vector3(), { perf } = B, spot = perf.faceSpot();
    try {
      const page = await compareSheet(THREE, { video: env.fileUrl(v.root, v.path), moment: inVideo(B), duration: duration(), fps: fps(), times: moments(duration(), count),
        figure: { root: B.file.root, height: perf.height, front: perf.front, ahead: times => perf.frontIn(t => perf.pose(t, B.doc, B.sources, false), times), pose: t => perf.pose(t, B.doc, B.sources, false), middle: () => (perf.bones[perf.rig.hips] || perf.bones[0] || B.file.root).getWorldPosition(at),
          face: spot && { track: B.sources.face, size: spot.size, at: () => perf.bones[spot.bone].localToWorld(spot.at.clone()), turn: () => perf.lookTurn(spot.bone) } } });
      if (perf !== B.perf) return;
      showPage(page, count);
    } catch (e) { toast(`Лист сверки не собрался: ${e.message || e}`, 'bad'); } finally { D.compare.disabled = false; }
  }

  function showPage(page, count) {
    document.querySelector('.bn-page')?.remove();
    const name = `${B.doc.title || 'движение'}, сверка с роликом`;
    const box = el('dialog', { class: 'bn-page', 'aria-label': name },
      el('header', {}, el('strong', {}, name), el('span', { class: 'bn-muted' }, 'Ролик, лицо в ролике и у персонажа, персонаж спереди и сбоку. Число слева вверху — кадр.'), el('span', { class: 'bn-grow' }),
        count < 24 ? press('Чаще', () => { box.close(); compare(null, count * 2 > 24 ? 24 : count * 2); }) : null,
        press('Сохранить картинку', () => page.toBlob(b => { const a = el('a', { href: URL.createObjectURL(b), download: `${name}.png` }); a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }, 'image/png')),
        press('Закрыть', () => box.close())),
      el('div', { class: 'bn-page-body' }, page));
    box.addEventListener('close', () => box.remove());
    box.addEventListener('click', e => { if (e.target === box) box.close(); });
    page.addEventListener('click', () => box.classList.toggle('is-full'));
    host.appendChild(box);
    box.showModal();
  }

  async function showGhost(on) {
    B.ghostOn = on;
    paintTools();
    if (!on || !B.perf) { if (B.ghost) B.ghost.root.visible = false; return; }
    if (!B.ghost || B.ghost.of !== B.file.key) {
      dropGhost();
      const loaded = await readFreshCopy(B.file);
      if (!B.ghostOn) { disposeHierarchy(loaded.root); return; }
      const mat = hologram(THREE);
      loaded.root.traverse(o => { if (o.isMesh) { [].concat(o.material).forEach(m => { Object.values(m).forEach(x => x?.isTexture && x.dispose()); m.dispose(); }); o.material = mat; o.frustumCulled = false; o.castShadow = false; } });
      stage().slots[0].scene.add(loaded.root);
      B.ghost = { of: B.file.key, root: loaded.root, perf: new Performer(THREE, loaded.root), doc: newDoc() };
    }
    B.ghost.root.visible = true;
    const clip = B.baseFile.clips.find(c => c.name === B.clipName);
    B.ghost.base = B.raw?.carried ? B.ghost.perf.source(B.raw.clip) : clip ? B.ghost.perf.source(clip, B.baseFile === B.file ? null : B.baseFile.root) : null;
  }

  const readFreshCopy = file => readModel(file.place, file.path);

  function dropGhost() { if (B.ghost) { B.ghost.root.removeFromParent(); disposeHierarchy(B.ghost.root); B.ghost = null; } }

  async function takeProp(root, path, sha = '', physics = null) {
    const actor = B.perf, side = B.part.endsWith('L') ? 'L' : 'R', problem = physics && propGripProblem(physics, actor, side);
    if (problem) throw Error(problem);
    const bytes = sha && await modelBytes(root, path);
    if (sha && await digest(bytes) !== sha) throw Error('Файл предмета изменился после приёмки');
    const file = bytes ? await loadModel(env.fileUrl(root, path), '.glb', besideOf(path, at => env.fileUrl(root, at)), bytes) : await readModel(root, path);
    try {
      await dress(file.root, root, path);
      if (!B.open || B.perf !== actor) { disposeHierarchy(file.root); return; }
      const prop = holdThing(THREE, actor, file.root, side, physics ? { grip: physics.grip, both: physics.grip.mode === 'both' } : {});
      dropProp();
      B.prop = Object.assign(prop, { root, path, sourcePhysics: physics,
        ...(physics ? { grip: { ...physics.grip, ref: physics.ref, sha: physics.sha, version: physics.version } } : {}) });
    } catch (e) { disposeHierarchy(file.root); throw e; }
    asHeld(); paintRight();
  }

  function requestedPropFile() {
    const files = env.files(), request = B.resourceProp?.request;
    if (!request?.path || !request.sha256 || files.resourceError) return null;
    const card = files.resources?.find(r => r.thing === request.thing && r.kind === 'prop');
    if (!card || card.temporary || card.missing) return null;
    if (request.root === 'product') {
      const source = B.resourceProp?.sourceFile;
      if (source?.thing !== request.thing || source.role !== request.role || source.path !== request.path || source.sha256 !== request.sha256) return null;
      const physics = propPhysicsForCard(card, source, source.physics);
      return { ...source, physicsState: physics.state, physics: physics.state === 'accepted' ? physics.value : null };
    }
    const file = propFileForCard(files.models, request);
    if (!file) return null;
    const physics = propPhysicsForCard(card, file);
    return { ...file, physicsState: physics.state, physics: physics.state === 'accepted' ? physics.value : null };
  }

  async function liveCardSource(card, request) {
    if (!card || card.temporary || card.missing || request.root !== 'product') return null;
    const response = await fetch(`/api/connected/${encodeURIComponent(env.pid())}/conveyor/packages?card=${encodeURIComponent(request.thing)}`, { cache: 'no-store' });
    if (!response.ok) throw Error(`Карточка недоступна (${response.status})`);
    const data = await response.json();
    if (data.thing !== request.thing || data.missing || data.temporary || data.template?.kind !== card.kind) return null;
    const source = sourceFileForCard(card, request, data.sources);
    return source ? { ...source, physics: data.physics || null } : null;
  }

  /** The fingers close on the handle, with `both` the other hand takes it too: over the chosen stretch or the whole clip. */
  function holdProp(both) {
    const [from, to] = B.range || [0, duration()];
    grasp(among(holdOf(B.doc, B.prop.path)?.parts || [], { from, to, both }));
  }
  /** The hands are laid on the thing over these stretches. What a person corrects after that goes into a layer over them: the hold is laid again whenever the thing is moved. */
  function grasp(parts, asIs) {
    const { prop } = B, was = prop.place();
    try {
      prop.put({ ...was, both: parts.some(p => p.both) });
      holdAgain(B, prop, duration(), fps(), parts, asIs);
      if (B.doc.layers.at(-1).grip) B.doc.layers.push(newLayer('Правки поверх хвата'));
      B.layer = B.doc.layers.at(-1).id;
    } catch (e) { prop.put(was); toast(e.message, 'bad'); }
    changed();
  }
  /** The thing lies in the hand as it lay when the hands took it: after a step back and when it is taken again. */
  function asHeld() { if (B.prop) B.prop.put(holdOf(B.doc, B.prop.path)?.place || { ...B.prop.place(), both: false }); }

  /** A model that came without its pictures: a list of materials beside it (`<name>.materials.json`: { material: { texture, color } }) gives them back. */
  async function dress(model, root, path) {
    const dir = path.slice(0, path.lastIndexOf('/') + 1), bare = [];
    model.traverse(o => { if (o.isMesh) bare.push(...[o.material].flat().filter(m => m && !m.map)); });
    if (!bare.length) return;
    try {
      const list = await (await fetch(env.fileUrl(root, path.replace(/\.[^.]+$/, '.materials.json')))).json();
      await Promise.all(bare.filter(m => list[m.name]?.texture).map(async m => {
        m.map = await new THREE.TextureLoader().loadAsync(env.fileUrl(root, dir + list[m.name].texture));
        m.map.flipY = !topDown(path); m.map.colorSpace = THREE.SRGBColorSpace; m.needsUpdate = true;
      }));
    } catch { /* no list: it stays as it came */ }
  }

  function dropProp() { if (B.prop) { B.prop.holder.removeFromParent(); disposeHierarchy(B.prop.holder); B.prop = null; } }

  function paintTrail() {
    if (!B.path) return;
    B.path.group.visible = false;
    if (!B.trail || B.sel < 0 || !B.perf || B.ws !== 'edit' || B.watch) return;
    try {
      B.path.sample(B.perf.trail(B.sel, B.doc, B.sources, 0, duration(), fps()), fps());
      B.path.range(B.range);
    } finally { B.perf.pose(B.t, B.doc, B.sources); }
  }

  function arcBox() {
    if (!B.trail || !B.sources.base || B.ws !== 'edit') return null;
    const limb = limbOf(B.sel)?.[0], names = { armL: 'Левая кисть', armR: 'Правая кисть', legL: 'Левая стопа', legR: 'Правая стопа' };
    const choices = Object.keys(names).filter(k => B.perf.rig.limbs[k]);
    const pick = k => { play(false); B.item = ''; B.keys.clear(); choose(B.perf.rig.limbs[k].end); };
    const label = el('output', {}, `${B.arcStrength}%`);
    const slider = el('input', { type: 'range', min: 1, max: 100, value: B.arcStrength, 'aria-label': 'Сила сглаживания',
      on: { input: ev => { B.arcStrength = Number(ev.target.value); label.value = `${B.arcStrength}%`; } } });
    const apply = () => {
      if (!B.range || !limb) return;
      play(false);
      let result;
      try { result = smoothArc(B, limb, ...B.range, fps(), B.arcStrength / 100); }
      catch (err) { toast(err.message); return; }
      finally { B.perf.pose(B.t, B.doc, B.sources); }
      B.layer = result.layer.id;
      B.keys.clear();
      changed();
      toast(`Добавлен слой «${result.layer.name}». Отклонение от дуги до ${num(result.miss * 1000)} мм.`);
    };
    return section('Траектория',
      choices.length ? el('div', { class: 'bn-acts' }, choices.map(k => press(names[k], () => pick(k), { active: limb === k }))) : null,
      el('p', { class: 'bn-muted' }, B.sel < 0 ? 'Выбери кость, чтобы увидеть её путь.' : 'Каждая точка — кадр. Нажми на точку, чтобы перейти к нему.'),
      choices.includes(limb) && !B.item ? B.range ? [
        el('label', { class: 'bn-field is-wide' }, 'Сила', slider, label),
        el('div', { class: 'bn-acts' }, press('Сгладить дугу', apply, { cls: 'is-main', hint: 'На выделенных кадрах. Отдельный слой, края остаются на месте.' }),
          el('small', { class: 'bn-muted' }, `Кадры ${B.range.map(t => Math.round(t * fps())).join('–')}`))]
        : el('div', { class: 'bn-acts' }, press('Выделить секунду', () => aroundNow(false), { hint: 'Вокруг текущего кадра. Границы можно изменить на дорожке.' })) : null);
  }

  // ---- time ------------------------------------------------------------------------------------------------
  function play(on = !B.playing) {
    if (on && !(set.live || (B.watch ? B.watch.path : B.sources.base))) return;
    if (on && !set.live && !B.loop && B.t >= duration() - 1e-3) { B.t = 0; ground.begin(); if (B.watch) D.player.currentTime = 0; }
    if (B.playing === on) return;
    B.playing = on;
    if (!on) B.t = snap(B.t);
    showTime(); paintTransport(); paintAngles();
  }
  function seek(t) { if (B.playing) play(false); B.t = snap(t); if (B.t <= (B.range ? B.range[0] : 0) + 1e-6) ground.begin(); showTime(); paintAngles(); }
  const seen = n => n.offsetParent !== null && n.offsetWidth > 0;
  // the caption repeats the dock: where a window needs its place, it gives way
  function captionYields() {
    const says = D.caption.getBoundingClientRect(), over = n => { const q = n.getBoundingClientRect(); return seen(n) && q.left < says.right && q.right > says.left && q.top < says.bottom && q.bottom > says.top; };
    D.caption.style.visibility = [D.face, D.videoBox, D.left].some(over) ? 'hidden' : '';
  }
  // a longer line may reach a window the shorter one did not; the same length is not measured again on every frame
  function caption(text) {
    if (!D.caption || D.caption.textContent === text) return;
    const same = D.caption.textContent.length === text.length;
    D.caption.textContent = text;
    if (!same) captionYields();
  }
  function showTime() {
    if (inSet()) { caption(B.perf ? ['Набор', B.said].filter(Boolean).join('  |  ') : ''); return; }
    B.timeline.show(B.t);
    if (D.frame && document.activeElement !== D.frame) D.frame.value = String(Math.round(B.t * fps()));
    if (D.clock) D.clock.textContent = `/ ${Math.round(duration() * fps())}`;
    const says = [B.watch ? 'Видео' : B.four ? 'Четыре вида' : 'Свободная камера', `Кадр ${Math.round(B.t * fps())} из ${Math.round(duration() * fps())}`, `${num(B.t, 2)} с`].join('  |  ');
    caption(B.perf || B.watch ? says : '');
  }

  // ---- saving ----------------------------------------------------------------------------------------------
  const draftKey = (clip = B.doc.base?.clip) => `bb-bench:${env.pid()}:${B.doc.character?.path}:${B.doc.base?.path}#${clip}`;
  /** What a clip may have the moment it is opened: a correction is what differs from it. */
  const AT_FIRST = { speed: d => d.speed, way: d => wayLayer(d)?.bones, stance: d => d.stance, face: d => d.face, title: d => d.title, range: d => d.range, video: d => d.video && [filmOf(d.video), d.video.offset || 0] };
  const same = (k, a, b) => { const of = AT_FIRST[k] || (d => d[k]); return JSON.stringify(of(a) || 0) === JSON.stringify(of(b) || 0); };
  /** The assembly as it stands now is the opened clip itself; `part`: what came to it a moment later by itself. */
  function settle(part = null) { B.first = part ? { ...B.first, ...part } : JSON.parse(JSON.stringify(B.doc)); }
  const isBare = doc => (!B.first || Object.keys(AT_FIRST).every(k => same(k, doc, B.first))) && !doc.strips.length && !doc.pins.length && !doc.tempo?.length && !doc.seam && !doc.floor && !doc.wrinkles && !doc.long && !doc.fine?.length && !Object.keys(doc.autos || {}).length && doc.layers.every(l => l.way || !l.volume && !Object.keys(l.bones).length && !Object.keys(l.shapes).length);
  /** The assembly is not what lies in the file of the project; a clip that was never saved — not what it was opened as. */
  const unsaved = () => (B.kept ? JSON.stringify(B.doc) !== B.kept : !isBare(B.doc));
  const readDraft = (key = draftKey()) => {
    let doc;
    try { doc = JSON.parse(localStorage.getItem(key) || 'null'); } catch { return null; }
    try { restoreVolumeSettings(doc?.layers); }
    catch (e) { toast(`Черновик не открыт: ${e.message}`, 'bad'); return null; }
    return doc;
  };
  function keepDraft() {
    let doc = B.doc;
    // the corrections of this clip wait for «Правка»: what is changed beside them joins them and does not replace them
    if (B.waiting) { doc = { ...B.waiting }; for (const k of Object.keys(B.doc)) if (!same(k, B.doc, B.first)) doc[k] = B.doc[k]; }
    try { if (!B.waiting && isBare(doc)) localStorage.removeItem(draftKey()); else localStorage.setItem(draftKey(), JSON.stringify(doc)); } catch (e) { /* no room or no storage */ }
  }
  function restoreDraft(doc = readDraft()) {
    B.waiting = null;
    if (doc) { openDoc({ ...doc, speed: doc.speed ?? B.first?.speed ?? 0 }); changed(false); toast('Возвращены незаконченные правки этого клипа. Убрать их: «Начать заново» в свойствах клипа.'); }
  }

  /** The speed the owner has kept for this very clip: it is opened with it. What he has begun to correct goes before it. */
  function keptSpeed() {
    const said = B.sources.base && !B.sources.base.carried && !B.watch && !inSet() ? moves.speedOf(clipKey(B.baseFile, B.clipName)) : undefined, mark = `${B.turn}|${said}`;
    if (said === undefined || B.keptBy === mark || !isBare(B.doc)) return;
    B.keptBy = mark;
    if (Math.abs((B.route ? saidSpeed(B.doc, floorUnder(B)) : B.doc.speed) - said) > 0.006) { setSpeed(B, said); B.history.reset(B.doc); }
    settle(); changed(false);
  }
  /** What is said of the floor now is what the clip is opened with from here on: it is kept and is no correction any more. */
  function floorKept(key, speed, here) {
    moves.keepSpeed(key, speed);
    if (!here) return;
    B.keptBy = `${B.turn}|${speed}`;  // it stands so already: the list read anew has nothing to add
    const way = wayLayer(B.doc);
    settle({ speed: B.doc.speed, layers: [...(way ? [structuredClone(way)] : []), ...B.first.layers.filter(l => !l.way)] });
    keepDraft(); B.dirty = unsaved(); paintTabs(); paintWhat();
  }

  /** The corrections that waited for «Правка» come when it is open. */
  function bringDraft() { if (B.draftWaits) { B.draftWaits = false; restoreDraft(); } }

  /** `before`: the assembly that gives way to this one stays a step back, under «Отменить». */
  function openDoc(saved, before = null) {
    const doc = inMetres(THREE, saved, B.file?.root);
    B.doc = { ...newDoc(), ...doc };
    B.layer = B.doc.layers[B.doc.layers.length - 1].id;
    B.history.reset(before ? { ...newDoc(), ...before } : B.doc);
    if (before) B.history.commit(B.doc);
    B.dirty = !isBare(doc);
    bear(THREE, B);
    if (doc.video) { setVideo(doc.video); if (B.video === 'off') B.video = 'pip'; applyViews(); }
    readStrips();
    if (doc.face?.src) readFace(doc.face.src, true);
  }

  async function saveDoc() {
    const name = (B.doc.title || 'сборка').trim(), written = JSON.stringify(B.doc);
    try {
      await env.saveJson(`bench-${name}`, `${env.stem(name)}.bench.json`, B.doc);
      B.kept = written;
      B.dirty = unsaved();
      toast('Сборка сохранена в рабочих файлах проекта.');
      paintWhat();
    } catch (e) { toast(`Сборка не сохранена: ${e.message}`, 'bad'); }
  }

  /** The assembly as a file: a GLB character with the clip in it, for other formats — its skeleton with the clip.
   *  `settle`: nobody has corrected this movement by hand, so the feet that slide are held by the tool itself. */
  async function bakeFile(title = '', settle = false, forFilm = false) {
    if (!B.sources.base) throw new Error('в сцене нет движения');
    const { file: who, perf } = B, it = { ...B, doc: structuredClone(B.doc) };
    physics.stop();
    if (forFilm && it.doc.physics) it.doc.physics.out = 'clip';
    const held = settle && isBare({ ...B.doc, layers: B.doc.layers.filter(l => !l.volume || l.on || layerKeys(l).length) }) ? holdFeet(it).held.length : 0;
    if (perf.springs || perf.autos || physics.on) perf.enliven(it.doc, it.sources, lengthOf(it));
    const made = bake(it, title);
    if (held || it.doc.floor !== B.doc.floor) relive();  // the springs in the scene were counted for the corrected copy
    perf.pose(B.t, B.doc, B.sources);
    let body = null;  // the file is read while another clip may be opened: all of this one is taken by now
    if (made.own) {
      const res = await fetch(env.fileUrl(who.place, who.path));
      if (!res.ok) throw new Error(`файл персонажа не прочитан (${res.status})`);
      body = await res.arrayBuffer();
    }
    return { file: new File([fileOf(made, body)], `${env.stem(made.name)}.glb`, { type: 'model/gltf-binary' }), name: made.name, touched: made.touched.size, held, speed: made.notes.speed_m_s || 0 };
  }

  /** The clip as it stands goes into the working files; with a state of the set — straight into it. */
  async function giveClip(state = null) {
    if (!B.sources.base) return;
    const button = document.activeElement;
    if (button) button.disabled = true;
    try {
      const { file, name, touched } = await bakeFile();
      const path = await env.keepFile(file, 'bench');
      if (!state) { toast(`Клип сохранён: ${path.split('/').pop()}. Изменено костей: ${touched}.`); return; }
      await set.give(setFor(), state, path, name);
      B.side.game = 'pack'; B.shut.game = false;
      setWorkspace('game');
    } catch (e) { toast(`Клип не вынесен: ${e.message}`, 'bad'); } finally { if (button) button.disabled = false; }
  }
  /** The clip as it stands goes into the card of a thing: every section of the Studio opens it from there. */
  async function keepInThing(button) {
    if (B.resourceProp) { toast('Клип нельзя сохранять в карточку предмета. Выберите карточку движения или персонажа.'); return; }
    button.disabled = true;
    try {
      const from = madeFrom(B.doc), { file, name } = await bakeFile(), ref = await env.uploadRef(file, 'bench');
      const kept = await env.toThing([{ from: `asset:${ref}`, made_from: from, role: 'clip', label: name.slice(0, 60) }]);
      if (kept) { B.keptIn = { ...kept, title: B.doc.title }; paintRight(); }
    } catch (e) { toast(`Клип не вынесен: ${e.message}`, 'bad'); } finally { button.disabled = false; }
  }
  /** The set a clip of the scene belongs to: that of the open movement's character. */
  const setFor = () => (B.at && moves.current()?.track) || null;

  async function downloadClip() {
    try {
      const { file } = await bakeFile();
      const url = URL.createObjectURL(file), a = el('a', { href: url, download: file.name });
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) { toast(`Клип не вынесен: ${e.message}`, 'bad'); }
  }

  /** The rules by which the corrective shapes of a character set themselves and how far its joints go lie beside its file. */
  async function readRules(file, perf) {
    if (!file.skinned || file.place === 'figures') return;  // helper bones have rules of their own, also on a figure without shapes
    try {
      const { rules } = await env.studio('face_rules', { project: env.pid(), character: file.key });
      if (!rules) return;
      for (const text of rules.troubles || []) toast(`${text}. Вместо них действуют общие`, 'bad');
      perf.setCorrectives(rules);
      perf.setJoints(rules);
      file.rules = rules;
      if (perf === B.perf && B.ws !== 'rig') { if (B.doc) perf.pose(B.t, B.doc, B.sources); if ((rules.limits || rules.reference) && B.looked) runCheck(); else paintLeft(); }
    } catch (e) { toast(`Правила персонажа не взяты, он двигается по общим: ${e.message || e}`, 'bad'); }
  }

  /** The first face put on a character: its own face is shown to the reader of the video with every shape, and from its
   *  answer the bench knows how strong the shapes have to be. Until then, or without the reader, the surface tells it. */
  const posed = perf => { if (B.ws === 'rig') rig.stand(); else perf.pose(B.t, B.doc, B.sources); };  // back to the pose that is on the screen
  async function studyFace(always = false) {
    const { perf, file } = B, spot = perf?.faceSpot();
    if (!spot || !(always || B.sources.face?.moves) || perf.seenFace !== undefined) return;
    perf.seenFace = null;
    const list = poses(c => perf.canPlay({ channels: [c] })), at = () => perf.bones[spot.bone].localToWorld(spot.at.clone());
    try {
      await file.ready;  // the pictures of the skin
      if (perf !== B.perf) return;
      const sheet = faceCards(THREE, { root: file.root, height: perf.height, front: perf.front, size: spot.size, at, show: s => perf.showShapes(s) }, list);
      posed(perf);
      const seen = seenShapes(await env.studio('face_cards', { sheet: sheet.toDataURL('image/jpeg', 0.92), cell: CELL, names: list.map(p => p.name), project: env.pid(), character: file.key }), list);
      if (seen) { perf.setSeenFace(seen); if (perf === B.perf) posed(perf); }
    } catch (e) { console.info(`Лицо персонажа измерено по поверхности: ${e.message || e}`); }
  }

  async function readVoiceFile({ root, path }) {
    const sha = path.split('/')[3];
    const { buffer } = await checkedResourceBytes({ url: env.fileUrl(root, path), sha });
    const track = readVoiceHandoff(JSON.parse(new TextDecoder().decode(buffer)), env.pid());
    await verifyVoiceAudio(track);
    return track;
  }

  function verifyVoiceRig(track) {
    const who = track.buildbible_voice.character;
    if (B.file?.key !== who.root + ':' + who.path || B.file.sha256 !== who.sha ||
        !B.perf || !voiceFits(track, B.perf)) throw new Error('Версия рига или набор форм не совпадает с озвучкой.');
  }

  async function openVoice(src) {
    const { era } = B, route = B.load;
    try {
      const track = await readVoiceFile(src);
      if (B.era !== era || B.load !== route || !B.open) return;
      const { character: who, take, at, from, len, cursor } = track.buildbible_voice;
      if (!(await load({ root: who.root, path: who.path, expectedSha: who.sha, clean: true })) || B.era !== era || !B.open) return;
      verifyVoiceRig(track);
      const title = 'Озвучка · ' + (take.title || take.id), seconds = Math.max(at + len, cursor);
      const sha = src.path.split('/')[3], clip = 'voice:' + sha + '|' + title.replaceAll('|', '¦');
      giveStill(clip, seconds);
      if (!(await setBase(B.file, clip, true)) || B.era !== era || !B.open) return;
      verifyVoiceRig(track);
      const prior = B.waiting, legacy = !prior && readDraft(draftKey(title));
      const oldFace = legacy?.face?.src, oldRig = legacy?.character;
      const recover = oldFace?.root === src.root && oldFace.path === src.path && oldRig?.sha256 === who.sha &&
        oldRig.root === who.root && oldRig.path === who.path && legacy.base?.clip === title;
      B.doc.title = title;
      B.doc.base.still = seconds;
      B.doc.fps = track.fps;
      B.doc.character.sha256 = who.sha;
      wearFace(B, src, track, at);
      Object.assign(B.doc.face, { from, len, fadeIn: 0, fadeOut: 0 });
      B.faceFrom = src.root + '|' + src.path;
      settle();
      B.history.reset(B.doc);
      B.draftWaits = false;
      const restored = recover ? { ...legacy, base: { ...legacy.base, clip } } : prior;
      restoreDraft(restored);
      if (recover) keepDraft();
      B.t = cursor;
      B.perf.pose(B.t, B.doc, B.sources);
      B.side.edit = 'face'; B.shut.edit = false;
      B.tracks = true; B.tall = 'rows';
      setWorkspace('edit');
      changed(false);
    } catch (e) {
      if (B.era === era && B.open) toast('Озвучка не открылась: ' + e.message, 'bad');
    }
  }

  /** `src`: a file with a track, or a clip that has the face inside. */
  async function readFace(src, quiet = false, at = 0) {
    const { turn } = B;
    try {
      let track;
      if (src.inside) {
        const own = B.baseFile?.place === src.root && B.baseFile?.path === src.path ? B.baseFile : await readFile(src.root, src.path);
        track = faceInside(own.root);
      } else if (voicePath(src.root, src.path)) track = await readVoiceFile(src);
      else {
        const res = await fetch(env.fileUrl(src.root, src.path));
        if (!res.ok) throw new Error(`${res.status}`);
        track = goodTrack(await res.json());
      }
      if (turn !== B.turn) return;  // another clip is open by now
      if (!track) throw new Error('это не дорожка лица');
      if (voicePath(src.root, src.path)) verifyVoiceRig(track);
      const found = B.perf.canPlay(track);
      if (!found) { toast('У персонажа нет ключей формы с именами этой дорожки: лицо останется как есть.', 'bad'); return; }
      if (quiet) B.sources.face = track; else wearFace(B, src, track, at);
      B.faceFrom = `${src.root}|${src.path}`;
      if (!voicePath(src.root, src.path)) studyFace();
      if (!quiet) {
        if (found < track.channels.length * 0.6) toast(`Из ${track.channels.length} форм этой дорожки у персонажа есть ${found}: остальное не сыграет.`, 'bad');
        changed();
      }
    } catch (e) { toast(`Дорожка лица не открылась: ${e.message}`, 'bad'); }
  }

  function stretch(seconds, always = false) { const done = stretchOut(THREE, B, seconds, always); if (done) changed(); return done; }

  // ---- painting: head, tools, transport ----------------------------------------------------------------------
  function paintAll() { paintTabs(); paintWhat(); paintTools(); paintTransport(); paintLeft(); paintRight(); paintTime(); applyViews(); showTime(); }

  function paintTabs() {
    // how much is changed by hand, under its tab; what is said of a movement stands in the row of its steps
    const edits = B.doc.layers.reduce((n, l) => n + (l.way ? 0 : layerKeys(l).length + Number(Boolean(l.volume))), 0) + B.doc.pins.length + new Set(B.doc.strips.map(s => s.piece || s.id)).size;
    const says = B.ws === 'edit' && B.perf ? (edits ? `правок: ${edits}` : isBare(B.doc) ? 'без правок' : 'с правками') : '';
    setChildren(D.tabs, ...WORKSPACES.map(w => {
      const wait = REVIEW_TABS.includes(w.id) ? moves.waitingAt(w.id) : 0;
      return el('button', { type: 'button', title: w.hint, 'aria-label': wait ? `${w.title}. Ждут оценки: ${wait}` : w.title, 'aria-current': B.ws === w.id ? 'page' : null, on: { click: () => goTab(w.id) } },
        icon(w.icon, 19), el('span', {}, w.title), wait ? el('b', { class: 'bn-count', title: `Ждут вашей оценки: ${wait}` }, String(wait)) : null, B.ws === w.id && says ? el('small', {}, says) : null);
    }), el('button', { type: 'button', class: 'bn-film-entry', 'aria-label': 'Снять клип', title: 'Снять видео из текущего движения или готового GLB', on: { click: film.open } },
      icon('film', 19), el('span', {}, 'Снять клип')));
  }

  /** A stage tab shows the open movement at that stage; «Правка» takes what is in the scene. */
  function goTab(id) {
    if (REVIEW_TABS.includes(id) && B.side[id] === 'moves' && moves.openTab(id)) return;
    // from the video of a movement one goes to correct this movement, not what stood in the scene before it
    const m = id === 'edit' && B.watch ? moves.current() : null, last = m ? m.steps.findLastIndex(s => s.some(i => i.model)) : -1;
    if (last > 0) { moves.openAnd(m.code, last).then(() => { if (moves.current()?.code === m.code && !B.watch) setWorkspace(id); }); return; }
    setWorkspace(id);
  }

  const dotted = list => list.filter(Boolean).flatMap((n, i) => (i ? [el('i', { class: 'bn-dot-sep' }), n] : [n]));

  /** The strip at the left: the project, then what is open. */
  function paintWhat() {
    const menu = el('button', { type: 'button', class: 'bn-word', title: 'Проект, план действий и подключения', 'aria-expanded': String(Boolean(B.menu)), on: { click: () => toggleMenu() } }, el('span', {}, env.projectName()), icon('down', 13));
    const m = moves.current();
    if (inSet()) { setChildren(D.what, dotted([menu, B.perf ? el('span', { class: 'bn-char', title: B.file.path }, B.file.name.replace(/\.[^.]+$/, '')) : null])); return; }
    if (reviewing() || !B.perf) { setChildren(D.what, dotted([menu, m && reviewing() ? el('strong', {}, moves.titleOf(m)) : null, m && reviewing() ? el('span', { class: 'bn-muted' }, m.code) : null])); return; }
    const clips = B.baseFile?.clips || [];
    const pick = clips.length > 1 ? el('select', { 'aria-label': 'Клип файла', on: { change: ev => openClip(B.baseFile, ev.target.value) } },
      clips.map(c => el('option', { value: c.name, selected: c.name === B.clipName }, clipTitle(c.name)))) : B.clipName ? el('strong', {}, clipTitle(B.clipName)) : el('span', { class: 'bn-muted' }, 'без движения');
    const scene = B.sources.face?.buildbible_voice?.take?.scene;
    const back = window.parent !== window && voiceScenePath(scene) ?
      press('Вернуться в озвучку', () => openStudioTool('sound-fx', env.pid(), { open: 'companion:' + scene }),
        { icon: 'back', cls: 'is-low' }) : null;
    setChildren(D.what, dotted([menu, el('span', { class: 'bn-char', title: B.file.path }, B.file.name.replace(/\.[^.]+$/, '')), pick, back,
      B.sources.base ? press(B.dirty ? 'Сохранить правки' : 'Сохранить', saveDoc, { icon: 'save', cls: B.dirty ? 'is-main is-low' : 'is-low', hint: 'Клип, слои и настройки в рабочих файлах проекта; исходники не меняются' }) : null]));
  }

  /** The workshop's own bar (project, plan, connections) opens as a menu under the project's name. */
  function toggleMenu(on = !B.menu) {
    B.menu = on;
    env.showMenu(on);
    paintWhat();
    window.removeEventListener('pointerdown', awayFromMenu, true);
    if (on) window.addEventListener('pointerdown', awayFromMenu, true);
  }
  function awayFromMenu(ev) { if (!ev.target.closest('.ms-header, .bn-what, .modal, dialog')) toggleMenu(false); }

  function paintTools() {
    if (B.ws === 'rig') return;
    const has = Boolean(B.perf) && !B.watch, edit = B.ws === 'edit', sep = () => el('i', { class: 'bn-sep' }), side = B.side[B.ws], narrow = host.classList.contains('is-narrow');
    setChildren(D.rail,
      SIDES[B.ws].map(([id, title, pic]) => knob(pic, title, () => pressSide(id), { label: true, active: leftOpen() && side === id, badge: id === 'check' ? B.filmMarks.length + B.bodyMarks.length : 0 })),
      edit ? [sep(), TOOLS.map(t => knob(t.icon, t.title, () => setTool(t.id), { label: true, key: t.key, active: B.tool === t.id, disabled: !has }))] : null,
      sep(), knob('tools', 'Инструменты', () => toolbox.open(kindNow()), { label: true }), knob('atlas', 'Атлас', () => atlas.open(), { label: true }));
    const toggle = (pic, title, key, after = applyViews) => knob(pic, title, () => { B[key] = !B[key]; keepLook(); after(); paintTools(); }, { active: B[key], disabled: !has });
    setChildren(D.looks,
      narrow || !rightOpen() ? knob('side', rightOpen() ? 'Убрать карточку' : `Открыть «${RIGHT_NAME()}»`, () => showRight(!rightOpen())) : null,
      B.watch ? null : [
        knob('frame', 'Показать целиком', () => frame(), { key: 'F', disabled: !has }), toggle('follow', 'Камера идёт за персонажем', 'follow', () => {}), knob('ruler', 'Линейка на полу: сколько персонаж прошёл', () => ground.flip(), { active: ground.ruled, disabled: !has || !B.sources.base || inSet() }), sep(),
        knob('bone', 'Кости', () => { B.bones = !bonesOn(); keepLook(); paintTools(); }, { active: bonesOn(), disabled: !has }), toggle('tag', 'Подписи у тела', 'notes', () => {}),
        B.perf?.scales ? toggle('scales', 'Вес и равновесие: где середина тяжести и на чём она стоит', 'heft', () => {}) : null,
        edit ? toggle('trail', 'Путь выбранной кости', 'trail', () => {
          paintTrail(); paintRight();
          if (B.trail) { D.right.scrollTop = 0; showRight(); }
        }) : null,
        edit ? knob('ghost', 'Как было до правок', () => showGhost(!B.ghostOn).catch(e => toast(e.message, 'bad')), { active: B.ghostOn, disabled: !has }) : null, sep(),
        toggle('four', 'Четыре вида', 'four'), toggle('hand', 'Кисти крупно', 'hands'), B.perf?.faceSpot() ? toggle('face', 'Лицо крупно: ролик и персонаж', 'faces') : null],
      knob('pie', 'Меню по кругу', ev => { const b = D.scene.getBoundingClientRect(); B.pie.open(b.left + (B.free.l + B.free.r) / 2, b.top + (B.free.t + B.free.b) / 2); ev.stopPropagation(); }, { key: 'правая кнопка мыши' }));
    D.looks.hidden = Boolean(B.watch) && !narrow && rightOpen();
    setChildren(D.set, B.watch ? null : dotted([
      inSet() ? null : el('span', { class: 'bn-muted bn-rate' }, `${fps()} к/с`),
      B.doc.video && !inSet() ? el('label', { class: 'bn-field' }, 'Видео', el('select', { on: { change: ev => { B.video = ev.target.value; applyViews(); } } }, [['off', 'скрыто'], ['pip', 'в углу'], ['side', 'рядом']].map(([v, t]) => el('option', { value: v, selected: B.video === v }, t)))) : null,
      ...look.tools(has),
      inSet() ? null : ground.field(has && Boolean(B.sources.base)),
      physics.on ? el('span', { class: 'bn-muted' }, 'Физика: ', el('em', {}, 'вкл')) : null]));
    D.set.hidden = Boolean(B.watch);
  }

  /** What the round menu offers here. */
  function pieItems() {
    const general = [{ icon: 'make', title: 'Новое', run: () => start.open() }, { icon: 'tools', title: 'Инструменты', run: () => toolbox.open(kindNow()) }, { icon: 'atlas', title: 'Атлас', run: () => atlas.open() }];
    if (!(B.perf || B.watch)) return general;
    const flip = (key, after = applyViews) => () => { B[key] = !B[key]; keepLook(); after(); paintTools(); };
    const view = [{ icon: 'hand', title: 'Кисти', on: B.hands, run: flip('hands') }, ...(B.perf?.faceSpot() ? [{ icon: 'face', title: 'Лицо', on: B.faces, run: flip('faces') }] : []), { icon: 'four', title: '4 вида', on: B.four, run: flip('four') }, { icon: 'bone', title: 'Кости', on: bonesOn(), run: () => { B.bones = !bonesOn(); keepLook(); paintTools(); } }];
    if (B.watch) return [{ icon: B.playing ? 'pause' : 'play', title: B.playing ? 'Пауза' : 'Играть', run: () => play() }, ...(B.watch.path && !surelyCreature(kindNow()) && !draft.strange() ? [{ icon: 'capture', title: 'Черновик', on: draft.on(), run: () => draft.flip() }] : []), { icon: 'note', title: 'Замечание', run: () => moves.mark() }, { icon: 'loop', title: 'Повтор', on: B.loop, run: () => { B.loop = !B.loop; paintTransport(); } }, { icon: 'skip', title: 'Следующее', run: () => moves.next() }, ...general];
    if (inSet()) return [{ icon: B.playing ? 'pause' : 'play', title: B.playing ? 'Пауза' : 'Играть', run: () => play() }, { icon: 'frame', title: 'Целиком', run: frame }, ...view, { icon: 'first', title: 'На место', run: setBack }];
    if (B.ws !== 'edit') return [{ icon: 'frame', title: 'Целиком', run: frame }, { icon: 'note', title: 'Замечание', run: () => moves.mark() }, ...view, { icon: 'film', title: 'Видео', on: B.video !== 'off', off: !B.doc.video, run: () => { B.video = B.video === 'off' ? 'side' : 'off'; applyViews(); paintTools(); } }, { icon: 'edit', title: 'Правка', run: () => setWorkspace('edit') }, { icon: 'skip', title: 'Следующее', run: () => moves.next() }, general[0]];
    const limb = B.sel >= 0 ? limbOf(B.sel) : null;
    return [{ icon: 'turn', title: 'Повернуть', on: B.tool === 'turn', run: () => setTool('turn') }, { icon: 'pull', title: 'Тянуть', on: B.tool === 'pull', run: () => setTool('pull') },
      { icon: 'key', title: 'Ключ', off: B.sel < 0, run: keyNow }, { icon: 'pin', title: limb?.[1].kind === 'arm' ? 'Удержать' : 'Прибить', off: !limb, run: () => pinHere(limb) },
      ...view, { icon: 'ghost', title: 'До правок', on: B.ghostOn, run: () => showGhost(!B.ghostOn).catch(e => toast(e.message, 'bad')) }];
  }
  function keyNow() { if (B.sel < 0) return; B.perf.pose(B.t, B.doc, B.sources); B.perf.keep([B.sel], B.t, B.doc, B.sources, layer(), 0, duration()); changed(); }
  function pinHere(limb) { const [a, b] = B.range || [Math.max(0, B.t - 0.25), Math.min(duration(), B.t + 0.25)]; pin(limb[0], a, b, B.t); }

  /** Notes with a line to the body: what is chosen, what is held, what is wrong on this very frame. */
  function writeNotes() {
    if (!B.notes || B.playing || B.four || !B.perf || B.grab) { if (B.calls.nodes.size) B.calls.clear(); return; }
    const w = D.main.clientWidth, h = D.main.clientHeight, v = new THREE.Vector3(), cam = B.main.camera;
    const seen = p => { p.project(cam); return [(p.x + 1) * w / 2, (1 - p.y) * h / 2]; }, place = i => seen(v.setFromMatrixPosition(B.perf.bones[i].matrixWorld));
    const list = [], used = new Set(), add = (id, i, note) => { if (i === undefined || i < 0 || list.length >= 6) return; used.add(i); list.push({ id, at: place(i), ...note }); };
    const half = 0.5 / fps();
    B.marks.filter(m => !m.guess && !m.hint && B.t >= m.from - half && B.t <= m.to + half && (!m.surface || look.state.map)).slice(0, 3)
      .forEach(m => add(`mark:${m.kind}:${m.bone}`, B.perf.byName.get(m.bone) ?? mainBone(m.part), { title: m.text.replace(/, чем в ролике$/, ''), tone: m.surface ? 'skin' : 'bad', on: B.ws === 'edit' ? () => goMark(m) : null }));
    B.doc.pins.filter(p => heldAt(p, B.t).w > 0).forEach(p => add(`pin:${p.id}`, B.perf.rig.limbs[p.limb]?.end, { title: p.limb.startsWith('leg') ? 'Стопа прибита' : 'Кисть держится', tone: 'pin' }));
    if (physics.open) physics.notes().forEach(n => add(n.id, n.bone, { title: n.title, sub: n.sub, tone: 'extra' }));
    else if (B.sel >= 0 && !used.has(B.sel)) add(`bone`, B.sel, { title: partTitle(B.perf.rig.partOf[B.sel]) || 'Кость', sub: boneName(B.sel), tone: 'chosen' });
    if (!list.length) { if (B.calls.nodes.size) B.calls.clear(); return; }
    const skin = B.perf.outline(), all = skin.length ? skin.map(([i, at]) => seen(v.copy(at).applyMatrix4(B.perf.bones[i].matrixWorld))) : B.perf.rig.parts.filter(p => p.group !== 'extra').flatMap(p => p.bones).map(place), xs = all.map(p => p[0]), ys = all.map(p => p[1]);
    B.calls.show(list, B.free, { l: Math.min(...xs) - 6, r: Math.max(...xs) + 6, t: Math.min(...ys) - 6, b: Math.max(...ys) + 6 });
  }

  function setTool(id) {
    B.tool = id;
    if (id === 'pull' && B.sel >= 0) { B.sel = pullable(B.sel); B.part = B.perf.rig.partOf[B.sel]; paintTrail(); }
    hold(); paintTools(); paintRight(); paintTime();
  }

  /** The way of the movement through its stages, or the clips of the open file: one step from the other. */
  function paintChips() {
    const path = reviewing() || (B.at && (B.baseFile?.clips.length || 0) < 2) ? moves.path() : [];
    const clips = !reviewing() && !path.length && (B.baseFile?.clips.length || 0) > 1 ? B.baseFile.clips : [];
    const pics = ['film', 'capture', 'body', 'game'];
    setChildren(D.chips, path.flatMap((s, i) => [i ? el('i', { class: 'bn-arrow' }) : null,
      el('button', { type: 'button', class: `bn-stage is-${s.state}`, 'aria-current': s.now && reviewing() ? 'step' : null, title: `${s.title}: ${s.says}${s.own && s.own !== s.title ? `. В проекте этот этап называется «${s.own}»` : ''}`, on: { click: s.run } }, icon(pics[Math.min(i, 3)], 16), el('span', {}, s.title), el('small', {}, s.brief))]),
    clips.map(c => el('button', { type: 'button', class: 'bn-stage', 'aria-current': c.name === B.clipName ? 'step' : null, on: { click: () => openClip(B.baseFile, c.name) } }, el('span', {}, clipTitle(c.name)), el('small', {}, `${num(c.duration, 1)} с`))));
    D.chips.hidden = !path.length && !clips.length;
    D.chips.classList.toggle('is-clips', clips.length > 0);
    const now = D.chips.querySelector('[aria-current]');
    if (!clips.length) { D.chips.scrollLeft = 0; B.chipShown = ''; }
    if (now && clips.length && B.chipShown !== B.clipName) { B.chipShown = B.clipName; D.chips.scrollLeft = now.offsetLeft - D.chips.clientWidth / 2 + now.offsetWidth / 2; }
  }

  function paintTransport() {
    if (inSet()) { paintSetBar(); return; }
    const has = B.watch ? Boolean(B.watch.path) : Boolean(B.sources.base), edit = B.ws === 'edit';
    D.frame = el('input', { type: 'number', min: 0, 'aria-label': 'Кадр', value: Math.round(B.t * fps()), on: { change: ev => seek(Number(ev.target.value) / fps()) } });
    D.clock = el('span', { class: 'bn-clock' });
    const k = (pic, title, on, more = {}) => knob(pic, title, on, { disabled: !has, ...more });
    paintChips();
    setChildren(D.transport,
      el('div', { class: 'bn-group' }, k('first', 'В начало', () => seek(B.range ? B.range[0] : 0), { key: 'Home' }), k('prev', 'Кадр назад', () => seek(B.t - 1 / fps()), { key: '←' }),
        k(B.playing ? 'pause' : 'play', B.playing ? 'Пауза' : 'Играть', () => play(), { key: 'Пробел', cls: 'is-play' }), k('next', 'Кадр вперёд', () => seek(B.t + 1 / fps()), { key: '→' }), k('last', 'В конец', () => seek(B.range ? B.range[1] : duration()), { key: 'End' })),
      el('div', { class: 'bn-group' }, el('label', { class: 'bn-field' }, 'Кадр', D.frame), D.clock),
      el('div', { class: 'bn-group' }, k('loop', 'Повторять', () => { B.loop = !B.loop; paintTransport(); }, { active: B.loop }),
        el('select', { class: 'bn-pick', 'aria-label': 'Скорость', on: { change: ev => { B.speed = Number(ev.target.value); } } }, [0.1, 0.25, 0.5, 1, 2].map(v => el('option', { value: v, selected: v === B.speed }, `${num(v, v < 1 ? (v === 0.25 ? 2 : 1) : 0)}×`)))),
      edit ? el('div', { class: 'bn-group bn-undo' }, k('undo', 'Отменить', () => step(B.history.undo()), { disabled: !B.history.past?.length, key: 'Ctrl+Z' }), k('redo', 'Вернуть', () => step(B.history.redo()), { disabled: !B.history.future?.length, key: 'Ctrl+Shift+Z' }),
        k('bin', 'Удалить выбранное', removeChosen, { disabled: !(B.keys.size || B.item), key: 'Delete' })) : null,
      el('div', { class: 'bn-group bn-end' },
        B.range ? press('Весь клип', () => { B.range = null; B.timeline.fit(); paintTime(); paintRight(); paintTransport(); }, { icon: 'whole', hint: 'Снять выделенный отрезок' }) : null,
        press('Пометка', () => (spots.armed ? spots.disarm() : moves.mark()), { icon: 'mark', active: spots?.armed, disabled: !has, hint: 'Показать место на персонаже или на видео и написать, что не так. Клавиша M' }),
        press('Дорожки', () => setTimeView('rows'), { icon: 'rows', active: B.tracks && B.timeline.view === 'rows', disabled: !has, hint: 'Дорожки по времени' }),
        edit ? press('Кривые', () => setTimeView('curves'), { icon: 'curves', active: B.tracks && B.timeline.view === 'curves', disabled: !has, hint: 'Кривые выбранной кости' }) : null,
        B.line ? null : knob('down', 'Свернуть низ в одну строку', () => setLine(true), { cls: 'bn-to-line' })));
    showTime();
    fitDock();
  }

  const setBack = () => { set.back(); frame(); };
  /** Under the scheme of the states: the time runs or stands, and what the keys do. */
  function paintSetBar() {
    const has = set.live && set.moving, keys = has ? set.says() : '';
    D.frame = D.clock = null;
    D.said = el('span', { class: 'bn-said-now', 'aria-live': 'polite' }, B.said || '');
    setChildren(D.transport,
      el('div', { class: 'bn-group' }, knob(B.playing ? 'pause' : 'play', B.playing ? 'Пауза' : 'Играть', () => play(), { key: 'Пробел', cls: 'is-play', disabled: !has }), knob('first', 'Вернуть на место', setBack, { disabled: !has }),
        el('select', { class: 'bn-pick', 'aria-label': 'Скорость', on: { change: ev => { B.speed = Number(ev.target.value); } } }, [0.1, 0.25, 0.5, 1, 2].map(v => el('option', { value: v, selected: v === B.speed }, `${num(v, v < 1 ? (v === 0.25 ? 2 : 1) : 0)}×`)))),
      el('div', { class: 'bn-group bn-now' }, D.said), keys ? el('div', { class: 'bn-group bn-end bn-keys' }, keys) : null);
    showTime();
    fitDock();
  }

  /** The last buttons of the dock keep only their pictures where their words do not fit. The stages give up what is said of them,
   *  then their pictures and arrows, before one of them would leave the sight: the colour and the hint still say it. */
  function fitDock() {
    D.chips.classList.remove('is-names', 'is-bare');
    if (!D.chips.classList.contains('is-clips') && seen(D.chips)) {
      if ([...D.chips.querySelectorAll('small')].some(n => n.scrollWidth > n.clientWidth + 1)) D.chips.classList.add('is-names');
      if (D.chips.scrollWidth > D.chips.clientWidth + 1) D.chips.classList.add('is-names', 'is-bare');
    }
    D.transport.classList.remove('is-crowded');
    if (!host.classList.contains('is-tight')) D.transport.classList.toggle('is-crowded', D.transport.scrollWidth > D.transport.clientWidth + 1);
  }

  /** The line of time opens into rows or curves; a second press folds it back into one line. */
  function setTimeView(v) {
    const same = !B.line && B.tracks && B.tall === v;
    B.line = false; B.tracks = !same; B.tall = v;
    keepLook(); paintTime(); paintTransport(); layout();
  }

  /** The whole bottom in one row: the buttons of time and the line itself; the stages and the tracks come back with it. */
  function setLine(on) {
    B.line = on;
    keepLook(); paintTime(); paintTransport(); layout();
  }

  /** No taller than its rows: a line of time with two of them leaves the place to the figure. */
  function fitRows(rows) {
    const high = B.timeline.view === 'rows' && rows ? `${rowsHeight(rows)}px` : '';
    if (host.style.getPropertyValue('--rows-h') === high) return;
    host.style.setProperty('--rows-h', high); layout();
  }

  function paintTime() {
    const own = inSet();
    host.classList.toggle('is-set', own);
    host.classList.toggle('is-line', B.line && !own);  // the scheme of a set is what one works with there: it is not folded
    D.timeHost.hidden = own; D.scheme.hidden = !own;
    if (own) { D.chips.hidden = true; host.classList.remove('is-tracks'); B.wasTall = false; set.scheme(D.scheme); return; }
    const perf = B.perf, review = reviewing();
    const tall = B.tracks && !B.line && Boolean(B.watch?.path || (!B.watch && B.sources.base));  // an empty stage has no use for a tall line of time
    B.timeline.view = !tall ? 'mini' : review || B.watch ? 'rows' : B.tall;
    if (host.classList.toggle('is-tracks', tall) !== B.wasTall) { B.wasTall = tall; layout(); }
    const remarks = { id: 'remarks', type: 'remarks', title: 'Замечания', items: moves.rows() };
    if (B.watch) {
      B.timeline.set({ rows: B.watch.path ? [{ id: 'video', type: 'video', title: 'Видео', name: B.watch.path.split('/').pop(), offset: 0, length: B.watch.length }, remarks] : [], wave: null,
        duration: duration(), fps: fps(), range: B.range, chosenRow: 'remarks', chosenItem: moves.chosen(), chosenKeys: B.keys, curves: null });
      fitRows(2);
      return;
    }
    if (!perf) { B.timeline.set({ rows: [], duration: 1, curves: null, wave: null }); return; }
    const rows = [], base = B.sources.base, chosen = together(B.doc, B.item).map(s => s.id);
    if (moves.item()) rows.push(remarks);
    if (B.doc.video) {
      const { path, offset = 0, length } = B.doc.video, at = v => onVideo(offVideo(B.videoTimes), v - offset);
      rows.push({ id: 'video', type: 'video', title: 'Видео', name: path.split('/').pop(), offset: -at(0), length: length && at(length) - at(0) });
    }
    const keysOf = bones => B.doc.layers.filter(l => l.on).flatMap(l => layerKeys(l).filter(k => bones.has(k.bone)).map(k => ({ ...k, id: keyId(l, k), title: `${l.name}: ${k.bone}` })));
    for (const part of perf.rig.parts) {
      if (review && !B.marks.some(m => m.part === part.id && !m.surface && !m.guess)) continue;  // while watching only the rows with a finding are of use
      const names = new Set(perf.partBones[part.id]);
      const strips = B.doc.strips.filter(s => s.part === part.id).map(s => (s.piece ? { ...s, type: 'strip', title: s.says || 'Новый кусок', fixed: true, chosen: chosen.includes(s.id) } : { ...s, type: 'strip', title: clipTitle(s.src.clip) }));
      const pins = B.doc.pins.filter(p => p.limb === part.id).flatMap(p => [0, p.cycle || 0, -(p.cycle || 0)].filter((s, k) => !k || (s && p.at + s < duration() && p.at + p.len + s > 0)).map(s => ({ ...p, at: p.at + s, shift: s }))).map(p => ({ ...p, type: 'pin', title: p.limb.startsWith('leg') ? 'Стопа прибита' : 'Кисть держится' }));
      let times = null;
      if (base) for (const i of part.bones) { const t = base.tracks.get(i)?.times; if (t && (!times || t.length > times.length)) times = t; }
      const keys = keysOf(names);
      const shapes = part.id === 'face' ? keysOf(new Set(perf.shapes.keys())).filter(k => k.kind === 'v') : [];
      const face = part.id === 'face' && B.doc.face ? [{ ...B.doc.face, id: 'face', type: 'strip', title: faceTitle(B.doc.face) }] : [];
      const seen = new Map();
      [...keys, ...shapes].forEach(k => { if (!seen.has(k.t.toFixed(3)) || B.keys.has(k.id)) seen.set(k.t.toFixed(3), k); });
      rows.push({ id: `part:${part.id}`, type: 'part', part: part.id, title: part.title, times, covered: !times, items: [...strips, ...pins, ...face], keys: [...seen.values()], marks: B.marks.filter(m => m.part === part.id && (!m.surface || look.state.map)) });
      const shown = new Set([...keys.map(k => k.bone), ...shapes.map(k => k.bone)]);
      if (part.id === B.part && !review) {
        if (B.sel >= 0 && names.has(boneName(B.sel))) shown.add(boneName(B.sel));
        [...shown].forEach(name => rows.push({ id: `bone:${name}`, type: 'bone', part: part.id, bone: name, title: name, keys: [...keys, ...shapes].filter(k => k.bone === name) }));
      }
    }
    let curves = null;
    if (B.timeline.view === 'curves' && B.sel >= 0 && base) {
      const name = boneName(B.sel);
      const first = B.doc.layers[0]?.id;
      curves = { title: name, axes: B.axes, result: perf.curves(B.sel, B.doc, B.sources, duration(), fps()), base: perf.curves(B.sel, B.doc, B.sources, duration(), fps(), first),
        keys: B.doc.layers.filter(l => l.on).flatMap(l => (l.bones[name]?.r || []).map(k => ({ t: k.t, id: keyId(l, { kind: 'r', bone: name, t: k.t }) }))) };
    }
    B.timeline.set({ rows, wave: base ? perf.wave : null, duration: duration(), fps: fps(), range: B.range, chosenRow: B.sel >= 0 && B.timeline.view === 'rows' && rows.some(r => r.id === B.rangeRow) && B.range ? B.rangeRow : review ? 'remarks' : `part:${B.part}`,
      chosenItem: review ? moves.chosen() : B.item, chosenKeys: B.keys, curves });
    fitRows(rows.length);
  }

  function pickRow(row, quiet = false) {
    if (B.watch || !B.perf) { paintTransport(); return; }
    const previous = B.sel;
    if (row.part) B.part = row.part;
    if (!quiet) { B.item = ''; B.keys = new Set(); B.range = null; }
    if (row.type === 'bone' && B.perf.byName.has(row.bone)) { B.sel = B.perf.byName.get(row.bone); hold(); }
    else if (!quiet && row.type === 'part' && B.perf.rig.partOf[B.sel] !== row.part) { B.sel = mainBone(row.part); hold(); }
    if (!quiet) { paintLeft(); paintRight(); paintTime(); }
    if (previous !== B.sel) paintTrail();
    paintTransport();
  }

  const mainBone = part => {
    const limb = B.perf.rig.limbs[part];
    if (limb) return limb.end;
    if (part === 'root' && B.perf.rig.hips >= 0) return B.perf.rig.hips;
    return B.perf.rig.parts.find(p => p.id === part)?.bones[0] ?? -1;
  };

  // ---- painting: the left panel -------------------------------------------------------------------------------
  function setWorkspace(id, quiet = false, was = inSet()) {
    if (B.ws === 'rig' && id !== 'rig') rig.close();
    if (id !== 'edit') physics.stop();
    B.ws = id;
    if (!quiet) play(false);
    host.dataset.ws = id;
    if (was && !inSet()) leaveSet();
    if (!REVIEW_TABS.includes(id) && B.watch) {
      leaveWatch();
      bringDraft();
      note(B.perf ? '' : '');
    } else if (id === 'edit') bringDraft();
    B.marks = marksNow();
    paintTrail();
    host.classList.remove('show-left', 'show-right');
    hold();
    if (!quiet) { note(inSet() ? '' : B.noted || ''); paintAll(); }
    if (inSet()) set.open();
  }

  /** The scene goes back to the clip that was in it: its pose, its springs and its findings. */
  function leaveSet() {
    set.rest();
    if (!B.perf) return;
    if (B.sources.base) B.perf.cyclic = B.perf.repeats(B.sources, duration());
    B.perf.pose(B.t, B.doc, B.sources);
    frame(); changed(false);
  }

  /** Panels that lie over the scene go away: something has to be shown on it. */
  const clearScene = () => { if (host.classList.contains('is-narrow')) { host.classList.remove('show-left', 'show-right'); layout(); } };
  const leftOpen = () => (host.classList.contains('is-narrow') ? host.classList.contains('show-left') : !B.shut[B.ws]);

  function paintLeft() {
    if (B.ws === 'rig') { face.leave(); return; }
    host.dataset.ws = B.ws;
    host.classList.toggle('is-making', B.side[B.ws] === 'make');
    host.classList.toggle('is-face', B.side[B.ws] === 'face');
    const side = B.side[B.ws], keep = D.left.querySelector('.bn-scroll')?.scrollTop || 0;
    D.left.hidden = !leftOpen() && !host.classList.contains('is-narrow');
    if (side !== 'face' || D.left.hidden) face.leave();  // a camera is never on behind a card that is not there
    if (D.left.hidden || side === 'check' && D.left.querySelector('.bn-volume input[type=range]:active')) return;
    const box = side === 'moves' ? el('div', { class: 'bn-scroll' }, moves.list()) : side === 'pack' ? el('div', { class: 'bn-scroll' }, set.left()) : side === 'make' ? makePanel()
      : el('div', { class: 'bn-scroll' }, side === 'parts' ? partsList() : side === 'face' ? face.view() : side === 'physics' ? physics.left() : side === 'check' ? checkList() : libraryList());
    keepFocus(D.left, () => setChildren(D.left, el('header', { class: 'bn-card-head' }, el('h2', {}, CARD_NAMES[side]), knob('close', 'Убрать карточку', () => pressSide(side))), box));
    const list = D.left.querySelector('.bn-scroll');
    if (list) list.scrollTop = keep;
  }

  /** The card on the right is put away as the left one is, each tab remembers it; what has to be shown there brings it back. */
  const RIGHT_NAME = () => (reviewing() ? 'Оценка и замечания' : 'Свойства');
  const rightOpen = () => (host.classList.contains('is-narrow') ? host.classList.contains('show-right') : !B.shutRight[B.ws]);
  function showRight(on = true) {
    if (host.classList.contains('is-narrow')) { host.classList.toggle('show-right', on); if (on) host.classList.remove('show-left'); }
    else if (on !== rightOpen()) { B.shutRight = { ...B.shutRight, [B.ws]: !on }; keepLook(); sideAway(); }
    paintTools(); layout();
  }
  const sideAway = () => host.classList.toggle('no-right', Boolean(B.shutRight[B.ws]) && B.ws !== 'rig');
  const putRight = (...body) => setChildren(D.right, knob('close', 'Убрать карточку', () => showRight(false), { cls: 'bn-away' }), ...body);

  /** A press on the rail: another card comes out, the same one goes away. */
  function pressSide(id) {
    const same = leftOpen() && B.side[B.ws] === id;
    if (host.classList.contains('is-narrow')) { host.classList.toggle('show-left', !same); host.classList.remove('show-right'); } else { B.shut[B.ws] = same; keepLook(); }
    if (same && id === 'physics') physics.stop();
    setSide(id);
  }

  function setSide(id) {
    const was = inSet();
    B.side[B.ws] = id;
    if (id !== 'physics') physics.stop();
    if (was && !inSet()) { leaveSet(); if (!moves.openTab('game')) paintAll(); } else if (inSet() && !was) { play(false); note(''); paintAll(); set.open(); } else { paintTools(); paintLeft(); paintRight(); hold(); applyViews(); if (!B.perf && !B.watch) note(B.noted || ''); }
    layout();
  }

  /** What the stage of this tab is made with. */
  function makePanel() {
    const forms = { video: () => relay.videoForm(), capture: () => relay.captureForm(), body: () => [ready.form('body'), rigs.form()] }[B.ws];
    return el('div', { class: 'bn-scroll bn-make' }, forms?.());
  }

  function partsList() {
    if (!B.perf) return el('p', { class: 'bn-muted' }, 'Сначала откройте персонажа в «Файлах проекта».');
    const box = [];
    for (const [group, title] of Object.entries(GROUPS)) {
      const parts = B.perf.rig.parts.filter(p => p.group === group);
      if (!parts.length) continue;
      box.push(el('h3', {}, title));
      parts.forEach(p => {
        const strips = B.doc.strips.filter(s => s.part === p.id), open = B.part === p.id;
        const from = p.id === 'face' && B.doc.face ? faceTitle(B.doc.face) : strips.length ? [...new Set(strips.map(s => (s.piece ? s.says : clipTitle(s.src.clip))))].join(', ') : '';
        const bad = [...B.filmMarks, ...B.bodyMarks].filter(m => m.part === p.id).length;
        box.push(el('div', { class: `bn-part${open ? ' is-open' : ''}` },
          el('button', { type: 'button', class: 'bn-part-name', 'aria-expanded': String(open), on: { click: () => { if (open && B.sel >= 0) { choose(-1); return; } B.part = p.id; choose(mainBone(p.id)); } } },
            el('span', {}, p.title), from ? el('em', { title: 'Движение взято из этого клипа' }, from) : null, bad ? el('b', { title: 'Есть замечания проверки' }, String(bad)) : null, el('small', {}, String(p.bones.length))),
          open ? el('ul', {}, p.bones.map(i => el('li', {}, el('button', { type: 'button', style: `--depth:${depthIn(p, i)}`, 'aria-current': i === B.sel ? 'true' : null, on: { click: () => choose(i) } }, boneName(i), naming.title(i) ? el('small', {}, naming.title(i)) : null)))) : null));
      });
    }
    return el('div', { class: 'bn-parts' }, naming.word(), box);
  }

  const depthIn = (part, i) => { let n = 0; for (let k = B.perf.parentOf[i]; k >= 0 && part.bones.includes(k) && n < 8; k = B.perf.parentOf[k]) n += 1; return n; };

  function libraryList() {
    const kinds = [['clip', 'Проект'], ['figure', 'Готовые'], ['video', 'Видео'], ['bench', 'Сборки']];
    const q = B.query.toLowerCase();
    const row = (file, title, sub, acts) => el('div', { class: 'bn-file' }, el('div', { class: 'bn-file-name', title: file }, el('span', {}, title), el('small', {}, sub)), el('div', { class: 'bn-acts' }, acts));
    const files = env.files();
    let list = [], found = 1;
    if (B.resourceProp && !B.resourceProp.browse) {
      const actors = (files.resources || []).filter(r => r.kind === 'character' && !r.temporary && !r.missing);
      const choices = actors.flatMap(actor => (actor.roles.rig?.approved || []).filter(f => /\.glb$/i.test(f.path)).map(f =>
        row(f.path, actor.name, `Риг · версия ${f.version}`, press('Открыть', () => load({ root: 'companion', path: f.path.replace(/^companion:/, ''), expectedSha: f.sha })))));
      return el('div', { class: 'bn-library' }, el('h3', {}, 'Персонаж для примерки'),
        ...choices, choices.length ? null : el('p', { class: 'bn-muted' }, 'В карточках пока нет принятых ригов. Можно открыть персонажа из файлов проекта.'),
        press('Все файлы проекта', () => { B.resourceProp.browse = true; paintLeft(); }));
    }
    if (B.kind === 'clip') {
      const opened = [B.file, B.baseFile, ...B.files.values()].filter((f, i, a) => f && a.indexOf(f) === i && !pieceNote(f)), fits = (f, c) => !q || c.name.toLowerCase().includes(q) || f.name.toLowerCase().includes(q);
      opened.filter(f => !q || f.name.toLowerCase().includes(q) || f.clips.some(c => fits(f, c))).forEach(f => {
        list.push(el('div', { class: 'bn-opened' }, el('strong', { title: f.path }, f.name), f.clips.length ? null : el('small', {}, ' без клипов'), f.clips.filter(c => fits(f, c)).map(c =>
          el('div', { class: `bn-clip${f === B.baseFile && c.name === B.clipName ? ' is-now' : ''}` }, el('button', { type: 'button', class: 'bn-clip-name', title: `${c.name}: открыть клип`, on: { click: () => openClip(f, c.name) } }, clipTitle(c.name)), el('small', {}, `${num(c.duration, 1)} с`),
            press('Часть', () => addStrip(B.part, f, c).catch(e => toast(e.message, 'bad')), { disabled: !B.sources.base || !B.part || (f === B.baseFile && c.name === B.clipName), hint: `Взять из него только: ${partTitle(B.part) || 'выберите часть'}` })))));
      });
      // what a piece was made from and the pieces themselves are kept for the assembly that asked for them
      const inThings = files.models.filter(f => f.pack && (!B.resourceProp || (f.pack.thing_kind === 'character' && f.pack.role === 'rig' && f.pack.state === 'approved')) && CLIP_EXT.test(f.path) && (!q || `${f.pack.name} ${wordsOf(f.pack)} ${f.name}`.toLowerCase().includes(q)));
      const models = files.models.filter(f => !f.pack && CLIP_EXT.test(f.path) && !(f.source === 'companion' && /^assets\/piece-/.test(f.path)) && (!q || f.path.toLowerCase().includes(q)));
      found = models.length + inThings.length;
      const likely = f => (/(anim|clip|motion|mocap|loco|walk|run|idle|take|character|npc|hero|rig|char)/i.test(f.path) ? 0 : 1);
      models.sort((a, b) => Boolean(a.temp) - Boolean(b.temp) || likely(a) - likely(b) || (b.modified || 0) - (a.modified || 0));
      if (B.sources.base) list.push(blendButton());
      if (B.file) list.push(el('p', { class: 'bn-muted' }, `Нажмите имя, чтобы открыть клип. «Часть» берёт из него только: ${partTitle(B.part) || '—'}${B.range ? ', на выделенном отрезке' : ''}.`));
      if (inThings.length) list.push(el('h3', {}, `Из карточек вещей: ${inThings.length}`), ...inThings.map(f => row(f.name, f.pack.name, wordsOf(f.pack), press('Открыть', () => load({ root: f.source, path: f.path })))));
      list.push(el('h3', {}, files.searching ? 'Ищу модели и клипы проекта…' : `Модели и клипы проекта: ${models.length}`));
      list = list.concat(models.slice(0, 80).map(f => row(f.path, f.name, `${dayOf(f.modified)}${f.path.slice(0, -f.name.length - 1)}`, press('Открыть', () => load({ root: f.source, path: f.path })))));
      if (models.length > 80) list.push(el('p', { class: 'bn-muted' }, 'Показаны первые 80: уточните поиск.'));
    } else if (B.kind === 'figure') {
      list.push(el('p', { class: 'bn-muted' }, 'Готовые фигуры с костями и простыми клипами: примерить движение, когда своего персонажа ещё нет. Настоящий размер, у каждой есть покой и шаг.'));
      const groups = new Map();
      env.figures().forEach(f => { if (!groups.has(f.group)) groups.set(f.group, []); groups.get(f.group).push(f); });
      groups.forEach((rows, title) => list.push(el('h3', {}, title), ...rows.map(f => row(f.title, f.title, `рост или длина ${num(f.height, f.height < 1 ? 2 : 1)} м`, press('Открыть', () => load({ root: 'figures', path: f.file.split('/').pop() }), { active: B.file?.key === `figures:${f.file.split('/').pop()}` })))));
    } else if (B.kind === 'video') {
      const words = stemWords(`${B.clipName} ${B.baseFile?.name || ''}`);
      const like = f => stemWords(f.name).filter(w => words.includes(w)).length;
      const videos = files.videos.filter(f => VIDEO_EXT.test(f.path) && (!q || f.path.toLowerCase().includes(q))).map(f => ({ f, n: like(f) })).sort((a, b) => b.n - a.n);
      found = videos.length;
      if (files.searchingVideo) list.push(el('p', { class: 'bn-muted' }, 'Ищу видео проекта…'));
      if (!B.perf) list.push(el('p', { class: 'bn-muted' }, 'Видео подключается к открытому клипу.'));
      list = list.concat(videos.slice(0, 80).map(({ f, n }) => row(f.path, f.name, (n ? 'похоже по имени · ' : '') + f.path.slice(0, -f.name.length - 1), press('Рядом с клипом', () => {
        setVideo({ root: f.source, path: f.path, offset: B.videoStart || 0 }); B.video = 'side'; applyViews(); paintTools(); changed(); }, { disabled: !B.perf }))));
    } else {
      const assets = files.assets;
      const saved = assets.filter(a => /\.bench\.json$/i.test(a.file)), faces = assets.filter(a => /\.face\.json$/i.test(a.file));
      const name = a => a.file.split('/').pop();
      list.push(el('h3', {}, 'Сохранённые сборки'));
      list.push(...(saved.length ? saved.map(a => row(a.file, name(a).replace(/\.bench\.json$/i, ''), a.asset, press('Открыть', () => openSaved(a.file)))) : [el('p', { class: 'bn-muted' }, 'Пока нет: «Сохранить сборку» кладёт их сюда.')]));
      list.push(el('h3', {}, 'Дорожки лица'));
      list.push(...(faces.length ? faces.map(a => row(a.file, name(a), a.asset, press('На лицо', () => readFace({ root: 'companion', path: a.file }), { disabled: !B.sources.base }))) : [el('p', { class: 'bn-muted' }, 'Пока нет. Их снимает «Лицо из видео»: по ролику или живой камерой.')]));
    }
    return el('div', { class: 'bn-library' },
      el('div', { class: 'bn-switch is-small' }, kinds.map(([id, t]) => el('button', { type: 'button', 'aria-pressed': String(B.kind === id), on: { click: () => { B.kind = id; B.query = ''; paintLeft(); } } }, t))),
      ['clip', 'video'].includes(B.kind) && controls.search({ placeholder: 'Найти по имени или папке', value: B.query, 'data-focus': 'find-file', 'aria-label': 'Поиск файла', on: { input: ev => { B.query = ev.target.value; clearTimeout(B.findTimer); B.findTimer = setTimeout(paintLeft, 200); } } }),
      ...list,
      q && !found && !files.searching && !files.searchingVideo ? el('div', { class: 'bn-acts' }, el('span', { class: 'bn-muted' }, `По «${B.query}» ничего нет.`), press('Показать все', () => { B.query = ''; paintLeft(); })) : null);
  }

  async function openSaved(path) {
    try {
      const doc = await (await fetch(env.fileUrl('companion', path))).json(), { character: who, base } = doc;
      restoreVolumeSettings(doc.layers);
      // its corrections are laid on what they were made for, and on nothing else
      if (!(await load({ ...who, preferClip: base?.clip, clean: true }))) return;
      if (base?.still && B.clipName !== base.clip) { giveStill(base.clip, base.still); if (!(await setBase(B.file, base.clip, true))) return; }
      const apart = base && (base.root !== who.root || base.path !== who.path);
      if (apart && !(await load({ ...base, preferClip: base.clip, clean: true }))) return;
      if (base && B.clipName !== base.clip) throw new Error(`в файле ${base.path.split('/').pop()} больше нет клипа «${base.clip}»`);
      const before = B.waiting;
      B.waiting = null; B.draftWaits = false;
      openDoc(doc, before);
      B.kept = JSON.stringify(B.doc);
      paintAll(); changed(false);
      if (before) toast('Сборка открыта. Прежние незаконченные правки этого клипа вернёт «Отменить».');
    } catch (e) { toast(`Сборка не открылась: ${e.message}`, 'bad'); }
  }

  function anatomyBlocked() {
    if (B.ws !== 'edit' || B.side.edit !== 'check' || B.watch || !B.perf || !B.sources.base) return 'Открой клип в «Правке».';
    if (B.doc.layers.some(l => l.anatomy === true)) return 'Удалите прежний слой ограничений, чтобы применить правку заново.';
    if (B.doc.layers.some(l => l.on && l.solo)) return 'Выключите соло слоя перед правкой суставов.';
    return '';
  }

  let blendOpening = false;
  function blendButton() {
    return B.ws === 'edit' && B.perf && B.sources?.base && !B.watch
      ? press('Смешать движения', editBlend, { hint: 'Совместить пики двух клипов и добавить выбранные части тела отдельным слоем' })
      : null;
  }

  async function editBlend() {
    if (blendOpening || host.querySelector('.bn-mix[open]')) return;
    if (spots.armed) { toast('Заверши пометку на кадре.'); return; }
    play(false);
    const doc = B.doc;
    blendOpening = true;
    try {
      const { openBlend } = await import('./motion-blend-dialog.mjs');
      if (!B.open || B.doc !== doc || B.ws !== 'edit' || B.watch || !B.sources?.base) return;
      openBlend({ ...common, read: (root, path) => B.file.key === root + ':' + path ? B.file : readFile(root, path),
        files: () => env.files().models.filter(f => CLIP_EXT.test(f.path)), dispose: disposeHierarchy,
        commit(layers, t) {
          doc.layers.push(...layers);
          B.layer = layers.at(-1).id;
          B.keys.clear();
          seek(t); changed(); paintLeft(); hold();
          toast(layers.length === 1 ? 'Добавлен слой «Смешивание движений».' : 'Смешивание и доводка добавлены отдельными слоями.');
        } });
    } catch (error) { toast(error.message, 'bad'); }
    finally { blendOpening = false; }
  }

  let pointsOpening = false;
  async function editVideoPoints() {
    if (pointsOpening || host.querySelector('.bn-points[open]')) return;
    if (B.ws !== 'edit' || B.watch || !B.perf || !B.sources?.base || !B.doc.video) return;
    if (spots.armed) { toast('Заверши пометку на кадре.'); return; }
    play(false);
    const doc = B.doc;
    pointsOpening = true;
    try {
      const { openPoints } = await import('./video-points.mjs');
      if (B.doc !== doc || !B.open || B.watch || B.ws !== 'edit' || !doc.video) return;
      seek(B.t);
      openPoints({ ...common, videoAt: inVideo(B), url: env.fileUrl(doc.video.root, doc.video.path),
        commit(layer) {
          doc.layers.push(layer);
          B.layer = layer.id;
          B.keys.clear();
          changed(); paintLeft(); hold();
          toast('Добавлен слой «' + layer.name + '». Проверь позу сбоку и в движении.');
        } });
    } catch (error) { toast(error.message, 'bad'); }
    finally { pointsOpening = false; }
  }

  async function limitJoints() {
    const { file, doc } = B;
    await file?.rulesReady;  // its own limits may still be on their way
    if (B.file !== file || B.doc !== doc) return;
    const blocked = anatomyBlocked();
    if (blocked) { toast(blocked); return; }
    play(false);
    let result;
    try { result = correctAnatomy(B); }
    catch (err) { toast(err.message, 'bad'); return; }
    finally { B.perf.pose(B.t, B.doc, B.sources); }
    const { layer, before, after, frames, changed: fixed } = result;
    if (layer) {
      B.layer = layer.id;
      B.keys.clear();
      changed();
      paintLeft();
    }
    const outcome = layer ? `Добавлен слой «${layer.name}». Изменено кадров: ${fixed}.` : before ? 'Подходящих исправлений нет.' : 'Нарушений не найдено.';
    toast(`${outcome} Проверено кадров: ${frames}. С нарушениями до правки: ${before}, после: ${after}.`);
  }

  function balanceClip() {
    if (spots.armed) { toast('Заверши пометку на кадре.'); return; }
    play(false);
    let result;
    try { result = autoBalance(B); }
    catch (error) { toast(error.message, 'bad'); return; }
    finally { B.perf.pose(B.t, B.doc, B.sources); }
    const { changed: fixed, before, after, peakBefore, peakAfter, reason, layer } = result;
    if (!fixed) { toast(reason); return; }
    B.layer = layer.id;
    B.keys.clear();
    changed();
    paintLeft();
    toast(`Добавлен слой «${layer.name}». Отрезки с потерей равновесия: ${before} → ${after}. Наибольшее отклонение: ${num(peakBefore)} → ${num(peakAfter)} см.`);
  }

  function volumeReportText() {
    const names = { armL: 'Левый локоть', armR: 'Правый локоть', legL: 'Левое колено', legR: 'Правое колено' };
    const joints = volumeReport(B.perf);
    return joints.length ? joints.map(({ key, before, after }) =>
      `${names[key] || key} ${num(before, 1)} → ${num(after, 1)} %`).join(' · ')
      : 'Для этого кадра нет замеров объёма. Проверьте, подходит ли сетка в выбранной зоне.';
  }

  function paintVolumeReport() {
    const output = D.left.querySelector('.bn-volume-measured');
    if (!output) return;
    const text = volumeReportText();
    if (output.textContent !== text) output.textContent = text;
  }

  /** How far the joints of this character go and who has said so. */
  function jointsPanel() {
    const rows = saysLimits(B.perf.limits), own = rows.some(r => r.own), human = isHuman(B.perf), from = B.file.rules?.files?.limits, rig = saidReference(B.perf.reference);
    return el('details', { class: 'bn-more', open: B.folds.joints || null, on: { toggle: ev => { if ((B.folds.joints ?? false) !== ev.target.open) { B.folds.joints = ev.target.open; keepLook(); } } } },
      el('summary', {}, `Пределы суставов: ${own ? 'свои у этой модели' : human ? 'как у людей' : 'только излом назад'}`),
      el('ul', { class: 'bn-left-out' }, rows.map(r => el('li', {}, el('b', {}, r.joint), `: ${r.text}${own && !r.own ? ' — как у людей' : ''}`))),
      rig ? el('p', { class: 'bn-muted' }, rig) : null,
      el('p', { class: 'bn-muted' }, own ? `${from && from === B.file.name ? 'Взяты у эталона, на который посажена модель.' : `Взяты из файла ${from || 'joint_limits'} рядом с моделью.`}${human ? ' Чего в нём нет, взято у здоровых взрослых людей.' : ''}`
        : `${human ? 'Это измерения здоровых взрослых людей, только поворот стопы — оценка.' : 'Для такого тела измерений нет.'} Свои пределы модель приносит файлом joint_limits_<имя модели>.json рядом с собой.`));
  }

  function volumePanel() {
    const layer = B.doc.layers.find(l => l.volume), blocked = volumeBlocked(B);
    const psd = layer?.volume.psd === true;
    const zones = layer && !blocked ? volumeZones(B.perf, psd) : null;
    const measured = !blocked && psd && activeLayers(B.doc).includes(layer);
    const hasZone = (available, zone) => zone === 'all' ? Boolean(available?.size) : Boolean(available?.has(zone));
    const psdUnavailable = () => toast('Для PSD в этой зоне нужна замкнутая сетка тела. Выберите другую зону или способ «По сгибу».', 'bad');
    const refresh = () => {
      changed();
      B.perf.pose(B.t, B.doc, B.sources);
      paintLeft();
    };
    const toggle = () => {
      if (!layer) {
        try { addVolume(B); }
        catch (error) { toast(error.message, 'bad'); return; }
      } else {
        if (!layer.on && psd && !hasZone(zones, layer.volume.zone)) { psdUnavailable(); return; }
        layer.on = !layer.on;
      }
      refresh();
    };
    const set = (key, value) => {
      layer.volume[key] = value;
      refresh();
    };
    const setMode = ev => {
      const usePsd = ev.target.value === 'psd';
      if (usePsd && !hasZone(volumeZones(B.perf, true), layer.volume.zone)) {
        ev.target.value = psd ? 'psd' : 'bend';
        psdUnavailable();
        return;
      }
      set('psd', usePsd);
    };
    const amount = (key, label) => {
      const percent = value => Math.round(value * 100) + '%';
      const output = el('output', {}, percent(layer.volume[key]));
      return el('label', { class: 'bn-volume-amount' }, el('span', {}, label),
        el('span', { class: 'bn-weight' }, el('input', { type: 'range', min: 0, max: 1, step: 0.01,
          value: layer.volume[key], disabled: Boolean(blocked), 'aria-label': label, 'data-focus': 'volume-' + key,
          on: { input: ev => { output.textContent = percent(ev.target.valueAsNumber); }, change: ev => set(key, ev.target.valueAsNumber) } }), output));
    };
    return el('section', { class: 'bn-volume', 'aria-label': 'Объём на сгибах' },
      el('h3', {}, 'Объём на сгибах'),
      el('p', { class: 'bn-muted' }, 'Возвращает объём в локтях и коленях. При экспорте правка запекается в GLB с сеткой персонажа.'),
      el('div', { class: 'bn-acts' },
        press(layer?.on ? 'Выключить' : 'Включить', toggle, { active: Boolean(layer?.on), disabled: !layer?.on && blocked, hint: blocked || 'Включить или выключить объём на сгибах' })),
      blocked ? el('p', { class: 'bn-muted' }, blocked) : null,
      layer ? el('div', { class: 'bn-volume-fields' },
        el('label', { class: 'bn-volume-amount bn-volume-zone' }, el('span', {}, 'Способ'),
          el('select', { disabled: Boolean(blocked), 'aria-label': 'Способ коррекции объёма', 'data-focus': 'volume-mode',
            on: { change: setMode } },
            el('option', { value: 'bend', selected: !psd }, 'По сгибу'),
            el('option', { value: 'psd', selected: psd }, 'По позе (PSD)'))),
        amount('lift', 'Восстановление объёма'), amount('compression', 'Сжатие'), amount('spread', 'Перенос объёма'),
        el('label', { class: 'bn-volume-amount bn-volume-zone' }, el('span', {}, 'Зона'),
          el('select', { disabled: Boolean(blocked), 'aria-label': 'Зона', 'data-focus': 'volume-zone', on: { change: ev => set('zone', ev.target.value) } },
            ...[['all', 'Локти и колени'], ['arm', 'Локти'], ['leg', 'Колени']].map(([value, name]) =>
              el('option', { value, selected: layer.volume.zone === value, disabled: (psd || value !== 'all') && !hasZone(zones, value) }, name)))),
        measured ? el('div', {}, el('strong', {}, 'Объём на текущем кадре'),
          el('p', { class: 'bn-muted' }, 'До → после. Объём в покое — 100 %.'),
          el('p', { class: 'bn-muted bn-volume-measured' }, volumeReportText())) : null) : null);
  }

  function checkList() {
    const feet = looseFeet(B.bodyMarks), heavy = looseWeight(B.bodyMarks), askew = crooked(B, B.bodyMarks), skin = look.marks;
    const inPlace = B.pace > 0, does = B.looked ? saysBody(B.laws, fps()) : [], limitsBlocked = anatomyBlocked();
    const says = m => el('button', { type: 'button', on: { click: () => goMark(m) } }, el('span', {}, m.text), el('small', {}, framesOf(m)));
    const right = m => (askew.includes(m) ? press('Выпрямить', () => setUpright([m]), { hint: 'Уйдёт только лишний наклон. Стопы останутся на местах, руки пойдут за корпусом. Сколько убрать — в «Осанке» справа' })
      : feet.includes(m) ? press(m.kind === 'sink' ? 'Поднять' : 'Прибить', () => standFeet([m]), { hint: m.kind === 'sink' ? 'Стопы во всём клипе не опустятся ниже пола, колени подстроятся' : inPlace ? 'Стопа поедет ровно вместе с полом, колено подстроится' : 'Стопа встанет на место, колено подстроится' })
        : m.kind === 'seam' ? press('Сомкнуть', () => { B.doc.seam = true; changed(); }, { hint: 'Разница раздаётся поровну на все кадры клипа, как Loop Pose в Unity' })
        : SETTLES[m.kind] ? press(SETTLES[m.kind][0], () => rightWeight([m]), { hint: SETTLES[m.kind][1] }) : null);
    const step = m => (canStep(B, [m]).length ? press('Переступить', () => { stepOver(B, [m], duration()); changed(); }, { hint: 'Стопа правда меняет место: пусть поднимется и сделает шаг, а не едет по полу' }) : null);
    const meant = m => (MAYBE_MEANT.has(m.kind) ? press('Так и надо', () => callMeant(m.kind), { cls: 'is-quiet', hint: 'Это стиль персонажа, а не ошибка: в этом клипе больше не показывать' }) : null);
    const row = m => { const acts = [right(m), step(m), meant(m)].filter(Boolean); return el('div', { class: `bn-mark is-${m.kind}` }, says(m), acts.length ? el('div', { class: 'bn-mark-acts' }, ...acts) : null); };
    const loose = B.sources.base && !B.watch ? B.doc.layers.filter(l => l.on && l.spread) : [], whole = B.watch ? [] : B.hints.filter(m => m.kind === 'block');
    const hinted = m => el('div', { class: 'bn-mark is-hint' }, el('button', { type: 'button', on: { click: () => goMark(m) } }, el('span', {}, m.text), el('small', {}, `${framesOf(m)}. ${m.helps}`)),
      el('div', { class: 'bn-mark-acts' }, m.kind === 'block' && !B.watch ? press('Развести', () => spreadOut([m]), { hint: 'Грудь, голова, плечи, локти и кисти пойдут за тазом с задержкой до 0,15 секунды. Ноги и занятые руки останутся как есть. Правка ляжет отдельным слоем' }) : null, meant(m)));
    return el('div', { class: 'bn-check' },
      B.like ? el('h3', {}, likeTitle()) : null,
      B.like ? el('p', { class: 'bn-muted' }, B.filmMarks.length ? 'Программа сравнила руки, ноги, корпус и голову с роликом на каждом кадре. Худшие места сверху.' : 'Руки, ноги, корпус и голова на каждом кадре там же, где в ролике.') : null,
      ...B.filmMarks.map(row),
      el('h3', {}, B.sources.base ? (!B.looked ? 'Смотрю движение…' : B.bodyMarks.length ? `В движении: ${B.bodyMarks.length}` : 'В движении замечаний нет') : 'Откройте клип'),
      el('p', { class: 'bn-muted' }, 'Проверяются стопы, вес, пол под лежащим, наклон таза, корпуса и головы, скорость шага, дуга прыжка, суставы, рывки и руки внутри тела. Стоящий, идущий и прыгающий судятся по-разному. Решение остаётся за вами.'),
      B.sources.base && !B.watch ? el('div', { class: 'bn-acts' },
        B.doc.video ? press('Точки на видео', editVideoPoints, { hint: 'Совместить скелет с кадром и поправить позу отдельным слоем' }) : null,
        press('Автобаланс', balanceClip, { hint: 'Проверить равновесие и добавить отдельный слой, если правка помогает' }),
        press('Ограничить суставы', limitJoints, { disabled: limitsBlocked, hint: limitsBlocked || 'Проверить весь клип и исправить выход суставов за допустимые углы отдельным слоем' }),
        el('span', { class: 'bn-muted' }, limitsBlocked || 'Проверяет весь клип. Исправления сохраняются отдельным слоем.')) : null,
      B.sources.base && !B.watch ? jointsPanel() : null,
      B.sources.base && !B.watch ? volumePanel() : null,
      does.length ? el('div', { class: 'bn-does' }, ...does.slice(0, 40).map(s => el('button', { type: 'button', title: s.law, on: { click: () => { B.range = null; seek(s.from); paintTime(); } } }, s.says, el('small', {}, framesOf(s))))) : null,
      inPlace ? el('p', { class: 'bn-muted' }, `Клип идёт на месте: пол едет под ногами со скоростью ${num(B.doc.speed || B.pace, B.doc.speed ? 2 : 1)} м/с, это учтено.${B.doc.speed ? ' Скорость задана вручную.' : ''}`) : null,
      feet.length > 1 ? press('Поставить стопы на место везде', () => standFeet(feet), { cls: 'is-main', hint: 'Стопы перестанут скользить и уходить в пол на всех найденных отрезках' }) : null,
      askew.length > 1 ? press('Выпрямить везде', () => setUpright(askew), { hint: 'Таз, корпус и голова встанут ровно там, где наклон лишний. Сколько убрать — в «Осанке» справа' }) : null,
      heavy.length > 1 ? press('Выровнять вес везде', () => rightWeight(heavy), { hint: 'Таз вернётся над стопы, прыжки лягут на дугу. Правка ляжет слоем «Вес»: её можно ослабить или выключить' }) : null,
      B.doc.seam ? el('div', { class: 'bn-acts' }, el('span', { class: 'bn-muted' }, 'Шов цикла сомкнут.'), press('Вернуть как в клипе', () => { B.doc.seam = false; changed(); })) : null,
      B.doc.floor ? el('div', { class: 'bn-acts' }, el('span', { class: 'bn-muted' }, 'Стопы не уходят ниже пола.'), press('Вернуть как в клипе', () => { B.doc.floor = false; changed(); })) : null,
      ...B.bodyMarks.slice(0, 200).map(row),
      B.hints.length ? el('h3', {}, `Похоже на деревянное: ${B.hints.length}`) : null,
      B.hints.length ? el('p', { class: 'bn-muted' }, 'Это подсказки, не ошибки: у живых людей на съёмке такого почти не бывает. Скучную позу и слабую игру программа не видит.') : null,
      whole.length > 1 ? press('Развести везде', () => spreadOut(whole), { cls: 'is-main', hint: 'Части тела пойдут друг за другом на всех отрезках, где они двигаются разом' }) : null,
      ...B.hints.slice(0, 60).map(hinted),
      ...loose.map(l => el('div', { class: 'bn-acts' }, el('span', { class: 'bn-muted' }, `Части разведены: ${l.spread.at.map(([from, to]) => framesOf({ from, to })).join(' и ')}, последняя отстаёт на ${l.spread.delay} ${globalThis.BBWords.plural(l.spread.delay, 'кадр', 'кадра', 'кадров')}.`), press('Вернуть как было', () => dropLayer(l)))),
      B.meant?.length ? el('p', { class: 'bn-muted' }, 'Отмечено «так и надо»:') : null,
      ...[...new Map((B.meant || []).map(m => [m.kind, m])).values()].map(m => el('div', { class: 'bn-mark is-meant' }, says(m), press(m.hint ? 'Показывать снова' : 'Считать ошибкой', () => callMeant(m.kind, false), { cls: 'is-quiet' }))),
      B.sources.base && B.perf.skinned ? el('h3', {}, look.busy || !B.looked ? 'Поверхность: смотрю…' : skin.length ? `Поверхность: ${skin.length}` : 'Поверхность цела') : null,
      skin.length ? el('p', { class: 'bn-muted' }, 'Где кожа и одежда растянуты, сжаты или заломлены сильнее обычного. Чаще всего это веса персонажа, а не клип. Нажмите — включится карта, худшие места сверху.') : null,
      ...skin.map(row),
    );
  }

  const framesOf = m => { const a = Math.round(m.from * fps()), b = Math.round(m.to * fps()), all = Math.round(duration() * fps()); return a <= 0 && b >= all - 1 ? 'весь клип' : a === b ? `кадр ${a}` : `кадры ${a}–${b}`; };

  // ---- painting: the right panel --------------------------------------------------------------------------------
  function section(title, ...body) { return el('section', { class: 'bn-box' }, title ? el('h3', {}, title) : null, ...body); }
  /** A section that stays folded until it is needed; the choice is remembered. */
  function fold(id, title, ...body) {
    return el('details', { class: 'bn-box bn-fold', open: B.folds[id] ?? false, on: { toggle: ev => { if ((B.folds[id] ?? false) !== ev.target.open) { B.folds[id] = ev.target.open; keepLook(); } } } }, el('summary', {}, el('span', {}, title), icon('down', 15)), ...body);
  }

  function paintRight() {
    sideAway();
    if (B.ws === 'rig') return;
    D.right.hidden = false;
    if (inSet()) { const top = D.right.scrollTop; keepFocus(D.right, () => putRight(set.right())); D.right.scrollTop = top; return; }
    if (reviewing()) {
      const top = D.right.scrollTop;
      keepFocus(D.right, () => putRight(moves.panel(), B.watch ? null : [moves.item()?.model ? stanceBox() : null, marksBox()]));
      D.right.scrollTop = top;
      return;
    }
    if (!B.perf) {
      D.right.hidden = !B.resourceProp;
      if (B.resourceProp) putRight(propBox());
      return;
    }
    const keep = D.right.scrollTop;
    if (physics.open) { putRight(physics.right()); D.right.scrollTop = keep; return; }
    keepFocus(D.right, () => putRight(B.resourceProp ? propBox() : null, anew.news(), cloth.news(), arcBox(), B.item ? itemBox() : null, B.range && !B.item ? rangeBox() : null, anew.laid(), B.sel < 0 ? physics.frozenBox() : null, boneBox(), handBox(), handWaysBox(), shapesBox(), stanceBox(), layersBox(), B.resourceProp ? null : propBox(), clipBox()));
    D.right.scrollTop = keep;
    paintAngles();
  }

  /** What the machine sees in the movement that is being judged: a hint, not a verdict. */
  function marksBox() {
    if (!B.sources.base || !moves.item()?.model) return null;
    const row = m => el('div', { class: `bn-mark is-${m.hint ? 'hint' : m.kind}` }, el('button', { type: 'button', on: { click: () => { goMark(m); paintRight(); } } },
      el('span', {}, m.text), el('small', {}, framesOf(m))), press('В замечания', () => moves.take(m), { hint: 'Записать замечанием к этим кадрам: его увидит агент' }));
    const list = (title, all, id, ...head) => (all.length || head.length ? section(title, ...head, ...(B.allMarks === id ? all : all.slice(0, 4)).map(row),
      all.length > 4 ? press(B.allMarks === id ? 'Свернуть' : `Ещё ${all.length - 4}`, () => { B.allMarks = B.allMarks === id ? '' : id; paintRight(); }) : null) : null);
    const others = B.marks.filter(m => m.kind !== 'video' && !m.hint), stiff = B.marks.filter(m => m.hint);
    return [B.like ? list(likeTitle(), B.filmMarks, 'video', B.filmMarks.length ? null : el('p', { class: 'bn-muted' }, 'Руки, ноги, корпус и голова на каждом кадре там же, где в ролике.')) : null,
      others.length ? list(`Программа заметила: ${others.length}`, others, 'own') : null, stiff.length ? list(`Похоже на деревянное: ${stiff.length}`, stiff, 'stiff') : null];
  }

  /** How like the video the character moves, in one line. */
  function likeTitle() { return `Совпадает с роликом: ${Math.floor(likeness(B.like) * 100)} %`; }

  function boneBox() {
    if (B.sel < 0) return section('', el('p', { class: 'bn-muted' }, 'Нажмите на место на теле, чтобы поправить его. Меню инструментов — правая кнопка мыши или Tab.'),
      B.sources.base && !B.range && !B.item ? el('div', { class: 'bn-acts' }, press('Сделать отрезок заново', aroundNow, { hint: 'Секунда вокруг этого кадра; границы можно поправить или протянуть мышью по дорожке' })) : null);
    D.angles = ['X', 'Y', 'Z'].map((axis, k) => el('input', { type: 'number', step: 1, 'aria-label': `Правка поворота ${axis}`, on: { change: ev => setAngle(k, Number(ev.target.value) || 0) } }));
    const limb = limbOf(B.sel), name = boneName(B.sel);
    const clear = () => { const l = layer(), c = l.bones[name]; if (!c) return; dropKeys(l, layerKeys(l).filter(k => k.bone === name && Math.abs(k.t - B.t) < 0.5 / fps())); changed(); };
    return section(name, naming.row(B.sel), el('p', { class: 'bn-muted' }, `${partTitle(B.part)}. Правка в слое «${layer().name}» на этом кадре, градусы:`),
      el('div', { class: 'bn-xyz' }, D.angles.map((input, k) => el('label', {}, 'XYZ'[k], input))),
      el('div', { class: 'bn-acts' }, press('Ключ', () => { B.perf.pose(B.t, B.doc, B.sources); B.perf.keep([B.sel], B.t, B.doc, B.sources, layer(), 0, duration()); changed(); }, { hint: 'Запомнить позу кости на этом кадре (K)' }),
        press('Убрать ключ', clear), press('Убрать все правки кости', () => { delete layer().bones[name]; changed(); }, { disabled: !layer().bones[name] })),
      limb ? el('div', { class: 'bn-acts' }, press(limb[1].kind === 'leg' ? 'Прибить стопу' : 'Удержать кисть', () => { const [a, b] = B.range || [Math.max(0, B.t - 0.25), Math.min(duration(), B.t + 0.25)]; pin(limb[0], a, b, B.t); }, { hint: B.range ? 'На выделенном отрезке, в том месте, где она сейчас' : 'Полсекунды вокруг этого кадра; точнее — сначала выделите отрезок на дорожке' })) : null);
  }

  function setAngle(k, v) {
    const l = layer(), name = boneName(B.sel), now = evalCurve(l.bones[name]?.r, B.t, 3);
    now[k] = v;
    correct(l.bones, name, 'r', B.t, now, B.spread, duration(), B.perf.cyclic);
    changed();
  }

  function paintAngles() {
    if (!D.angles || B.sel < 0 || !B.perf) return;
    const v = evalCurve(layer().bones[boneName(B.sel)]?.r, B.t, 3);
    D.angles.forEach((input, k) => { if (document.activeElement !== input) input.value = String(Math.round(v[k] * 10) / 10); });
  }

  function handBox() {
    const side = /^(fingers|arm)([LR])$/.exec(B.part)?.[2];
    if (!side || !Object.keys(B.perf.rig.fingers[side]).length) return null;
    const act = (bend, fan) => { B.perf.pose(B.t, B.doc, B.sources); const list = B.perf.bendFingers(side, bend, fan); B.perf.keep(list, B.t, B.doc, B.sources, layer(), B.spread, duration()); changed(); };
    return section(side === 'L' ? 'Левая кисть' : 'Правая кисть', el('p', { class: 'bn-muted' }, 'Все пальцы сразу; отдельный палец удобно взять в окне «Кисти».'),
      el('div', { class: 'bn-acts' }, press('Согнуть', () => act(15, 0)), press('Разогнуть', () => act(-15, 0)), press('Развести', () => act(0, 5)), press('Свести', () => act(0, -5))));
  }

  /** What is done to the hand over the chosen stretch at once; a layer of its own is made for it. */
  function handWaysBox() {
    const side = /^(fingers|arm)([LR])$/.exec(B.part)?.[2], ways = side && B.sources.base ? handWays(B.perf, side) : [];
    if (!ways.length) return null;
    const act = way => {
      const [from, to] = B.range || [0, duration()];
      try { B.layer = handle(B, { do: way, side, from, to, at: B.t }, duration()).id; changed(); } catch (e) { toast(e.message, 'bad'); }
    };
    return section(side === 'L' ? 'Левая рука на отрезке' : 'Правая рука на отрезке', el('p', { class: 'bn-muted' }, B.range ? `Кадры ${Math.round(B.range[0] * fps())}–${Math.round(B.range[1] * fps())}. Правка ляжет своим слоем.` : 'Отрезок не выбран: правка ляжет на весь клип, своим слоем.'),
      el('div', { class: 'bn-acts' }, ways.map(k => press(HAND_WAYS[k].title, () => act(k), { hint: HAND_WAYS[k].hint }))));
  }

  function shapesBox() {
    if (!B.perf.shapes.size || !['face', 'eyes', 'head'].includes(B.part)) return null;
    return section(`Мимика: ${B.perf.shapes.size - B.perf.between.size} форм`, el('div', { class: 'bn-acts' }, press('Открыть «Лицо»', () => openFace(), { icon: 'face', hint: 'Речь, съёмка, эмоции, мышцы, отдельные формы и морщины' })));
  }
  /** The card of the face comes out, on the tab that is asked for. */
  function openFace(tab = '') {
    B.side.edit = 'face'; B.shut.edit = false; face.open(tab);
    setWorkspace('edit');
    if (host.classList.contains('is-narrow')) { host.classList.add('show-left'); host.classList.remove('show-right'); layout(); }
  }

  /** The bearing of the whole figure: what the capture got wrong on every frame and how much of it is taken away. */
  function stanceBox() {
    if (!B.sources.base || !B.stance || !saysStance(B.stance) && !B.doc.stance?.over?.length) return null;
    const { stance } = B, askew = stance.tilt || stance.list || stance.ahead || stance.nod || stance.chin, runs = B.pace > 0 || mostlyRuns(B.laws);
    if (runs && !B.doc.stance && !askew) return null;  // a run is on bent knees all the time, and so it should be
    const set = B.doc.stance || { legs: 0, back: 0, collars: 0 };
    const slider = (keys, title, on) => (on ? el('label', { class: 'bn-weight' }, el('span', {}, title), el('input', { type: 'range', min: 0, max: 1, step: 0.05, value: Math.max(...keys.map(k => set[k] ?? 0)), 'aria-label': title,
      on: { change: ev => { B.doc.stance = { ...set, ...Object.fromEntries(keys.map(k => [k, Number(ev.target.value)])) }; changed(); } } })) : null);
    const says = saysStance(stance);
    return fold('stance', 'Осанка', says ? el('p', { class: 'bn-muted' }, `В исходном движении ${says}. ${askew ? 'Лишнее — то, чего движение не оправдывает.' : 'Так ошибается захват с мультяшной фигуры.'} Вправо — прямее, влево — как снято; стопы остаются на своих местах.`) : null,
      slider(['legs'], 'Ноги', stance.knee && (!runs || set.legs)), slider(stance.ahead ? ['back', 'ahead'] : ['back'], 'Спина', stance.back || stance.ahead), slider(['collars'], 'Плечи', stance.collar),
      slider(['level'], 'Таз ровно', stance.tilt), slider(['side'], 'Корпус вбок', stance.list), slider(['head'], 'Голова', stance.nod), slider(['chin'], 'Подбородок', stance.chin),
      ...(set.over || []).map((o, i) => el('div', { class: 'bn-acts' }, el('span', { class: 'bn-muted' }, `Вес сдвинут ${o.by > 0 ? 'влево' : 'вправо'} на ${num(Math.abs(o.by) * 100, 0)} см, ${framesOf(o)}.`), press('Вернуть как в клипе', () => { B.doc.stance = { ...set, over: set.over.filter((_, k) => k !== i) }; changed(); }))));
  }

  function layersBox() {
    return fold('layers', `Слои правок: ${B.doc.layers.length}`, blendButton(), ...B.doc.layers.slice().reverse().map(l => el('div', { class: `bn-layer${l.id === layer().id ? ' is-now' : ''}` },
      l.way ? el('span', { class: 'bn-layer-name' }, l.name, el('small', {}, ' по скорости пола'))  // it is told anew with every speed: nothing is written there by hand
        : el('button', { type: 'button', class: 'bn-layer-name', title: 'Писать правки в этот слой', on: { click: () => { B.layer = l.id; paintRight(); } } }, l.name, el('small', {}, l.volume ? ' правка сетки' : ` ключей: ${layerKeys(l).length}`)),
      press(l.on ? 'Вкл' : 'Выкл', () => { l.on = !l.on; changed(); }, { active: l.on }), press('Соло', () => { l.solo = !l.solo; changed(); }, { active: l.solo, hint: 'Показать только этот слой' }),
      el('label', { class: 'bn-weight' }, el('input', { type: 'range', min: 0, max: 1, step: 0.01, value: l.weight, 'aria-label': `Вес слоя ${l.name}`, on: { input: ev => { l.weight = Number(ev.target.value); ev.target.nextSibling.textContent = `${Math.round(l.weight * 100)}%`; }, change: () => changed() } }), el('span', {}, `${Math.round(l.weight * 100)}%`)))),
      el('div', { class: 'bn-layer is-base' }, el('span', { class: 'bn-layer-name' }, clipTitle(B.clipName) || 'Без движения', el('small', {}, B.sources.base?.carried ? ' перенесён с другого скелета, исходник не меняется' : ' исходный клип, не меняется'))),
      el('div', { class: 'bn-acts' }, press('Новый слой', () => { const l = newLayer(`Правки ${B.doc.layers.length + 1}`); B.doc.layers.push(l); B.layer = l.id; changed(); }),
        press('Удалить слой', () => dropLayer(layer()), { disabled: B.doc.layers.filter(l => !l.way).length < 2 && !layer().volume && !layerKeys(layer()).length })));
  }

  /** A stretch without a mouse on the line of time: a second around the frame that is shown. */
  function aroundNow(focusWords = true) {
    const long = Math.min(1, duration()), from = snap(Math.min(duration() - long, Math.max(0, B.t - long / 2)));
    B.range = [from, snap(from + long)]; B.rangeRow = '';
    paintTime(); paintRight();
    if (focusWords) showRight();
    if (focusWords) D.right.querySelector('[data-focus="piece-says"]')?.focus({ preventScroll: true });
  }

  const RATES = [[0.33, 'втрое медленнее'], [0.5, 'вдвое медленнее'], [0.75, 'медленнее в 1,3 раза'], [1, 'как снято'], [1.25, 'быстрее в 1,25 раза'], [1.5, 'быстрее в 1,5 раза'], [2, 'вдвое быстрее'], [3, 'втрое быстрее']];
  const saysRate = v => RATES.find(([r]) => Math.abs(r - v) < 0.01)?.[1] || (v > 1 ? `быстрее в ${num(v, 2)} раза` : `медленнее в ${num(1 / v, 2)} раза`);
  /** The pace of the chosen stretch: the body gathers it and loses it softly at its edges, the feet stay on their places. */
  function tempoField(a, b) {
    const mid = (a + b) / 2, now = (B.doc.tempo || []).find(s => !s.whole && s.from <= mid && s.to >= mid)?.rate ?? 1, list = RATES.some(([r]) => Math.abs(r - now) < 0.01) ? RATES : [...RATES, [now, saysRate(now)]].sort((x, y) => x[0] - y[0]);
    return el('label', { class: 'bn-field is-wide', title: 'Движение здесь пойдёт быстрее или медленнее. Разгон и замедление мягкие, следы стоп не меняются' }, 'Темп отрезка',
      el('select', { 'aria-label': 'Темп отрезка', on: { change: ev => { setPace(B.doc, a, b, Number(ev.target.value)); changed(); } } }, list.map(([v, title]) => el('option', { value: v, selected: Math.abs(v - now) < 0.01 }, title))));
  }
  /** What was made faster or slower, and how long the clip is now. */
  function tempoList() {
    if (!B.doc.tempo?.length) return [];
    const [from, to] = B.doc.range || [0, duration()];
    return [el('p', { class: 'bn-muted' }, `С новым темпом клип длится ${num(outTime(B.doc, from, to).long, 1)} с вместо ${num(to - from, 1)} с.`),
      ...B.doc.tempo.map(s => el('div', { class: 'bn-acts' }, el('span', { class: 'bn-muted' }, `${s.whole ? 'Весь клип' : `Кадры ${Math.round(s.from * fps())}–${Math.round(s.to * fps())}`}: ${saysRate(s.rate)}`), press('Вернуть темп', () => { if (s.whole) setWhole(B.doc, duration(), 1); else setPace(B.doc, s.from, s.to, 1); changed(); })))];
  }

  function rangeBox() {
    const [a, b] = B.range, limb = B.perf.rig.limbs[B.part];
    const edge = (title, k) => el('label', { class: 'bn-field' }, title, el('input', { type: 'number', min: 0, max: Math.round(duration() * fps()), value: Math.round(B.range[k] * fps()), on: { change: ev => { B.range = moveEdge(B.range, k, snap((Number(ev.target.value) || 0) / fps()), duration(), 1 / fps()); paintTime(); paintRight(); } } }));
    return section('Отрезок', el('div', { class: 'bn-xyz' }, edge('С кадра', 0), edge('до кадра', 1), press('Снять', () => { B.range = null; paintTime(); paintRight(); }, { hint: 'Убрать выделение отрезка' })),
      B.sources.base ? tempoField(a, b) : null,
      B.sources.base ? anew.form({ from: a, to: b }) : null,
      el('p', { class: 'bn-muted' }, B.part ? `Или только: ${partTitle(B.part).toLowerCase()}` : 'Для остального выберите часть тела.'),
      el('div', { class: 'bn-acts' }, press('Взять из другого клипа', () => { B.side.edit = 'library'; B.kind = 'clip'; if (B.ws !== 'edit') setWorkspace('edit'); paintLeft(); }, { disabled: !B.part, hint: 'Остальное тело и кадры вне отрезка не изменятся' }),
        limb ? press(limb.kind === 'leg' ? 'Прибить стопу' : 'Удержать кисть', () => pin(B.part, a, b, Math.min(b, Math.max(a, B.t))), { hint: 'Там, где она стоит на текущем кадре' }) : null,
        press('Стереть правки', () => { const names = new Set([...(B.perf.partBones[B.part] || []), ...(B.part === 'face' ? B.perf.shapes.keys() : [])]); B.doc.layers.forEach(l => dropKeys(l, layerKeys(l).filter(k => names.has(k.bone) && k.t >= a - 1e-4 && k.t <= b + 1e-4))); changed(); }),
        press('Оставить в клипе только его', () => { B.doc.range = [a, b]; B.range = null; changed(); }, { hint: 'Обрезать клип на выходе; исходник не меняется' })));
  }

  function itemBox() {
    const strip = B.doc.strips.find(s => s.id === B.item), held = B.doc.pins.find(p => p.id === B.item), item = strip || held || (B.item === 'face' ? B.doc.face : null);
    if (!item) { B.item = ''; return null; }
    if (strip?.cloth) return cloth.box(strip);
    if (strip?.piece) return anew.pieceBox(strip, { remove: removeChosen, flip: () => { const on = strip.on === false; together(B.doc, strip.id).forEach(s => { s.on = on; }); changed(); } });
    const field = (title, get, set) => el('label', { class: 'bn-field' }, title, el('input', { type: 'number', value: Math.round(get() * fps()), on: { change: ev => { set((Number(ev.target.value) || 0) / fps()); changed(); } } }));
    return section(strip ? `${partTitle(strip.part)} из «${clipTitle(strip.src.clip)}»` : held ? (held.limb.startsWith('leg') ? 'Прибитая стопа' : 'Удержанная кисть') : 'Дорожка лица',
      el('div', { class: 'bn-xyz' }, field('С кадра', () => item.at, v => { item.at = Math.max(0, v); }), field('Длина', () => item.len, v => { item.len = Math.max(2 / fps(), v); }), field('Вход', () => item.fadeIn, v => { item.fadeIn = Math.max(0, v); }), field('Выход', () => item.fadeOut, v => { item.fadeOut = Math.max(0, v); }),
        strip || item === B.doc.face ? field('Сдвиг внутри', () => item.from || 0, v => { item.from = v; }) : null),
      el('div', { class: 'bn-acts' }, press(item.on === false ? 'Включить' : 'Выключить', () => { item.on = item.on === false; changed(); }),
        held ? press('Взять место с этого кадра', () => { const limb = B.perf.rig.limbs[held.limb]; held.on = false; B.perf.pose(B.t, B.doc, B.sources); held.on = true; const bone = B.perf.bones[limb.end]; held.pos = (held.ground && limb.toe >= 0 ? B.perf.bones[limb.toe] : bone).getWorldPosition(new THREE.Vector3()).toArray(); if (!held.ground) held.quat = bone.getWorldQuaternion(new THREE.Quaternion()).toArray(); if (held.drift) held.since = B.t; changed(); }) : null,
        press('Удалить', () => { if (item === B.doc.face) { B.doc.face = null; B.item = ''; changed(); } else removeChosen(); })));
  }

  function propBox() {
    const metric = value => new Intl.NumberFormat('ru-RU', { minimumSignificantDigits: 3, maximumSignificantDigits: 3 }).format(value);
    const dimensions = size => [size[0], size[2], size[1]].map(value => `${metric(value)} м`).join(' × ');
    const props = propFiles(env.files().models);
    if (!props.length && !B.prop && !B.resourceProp) return null;
    if (!B.prop) {
      const requested = requestedPropFile();
      return fold('prop', 'Предмет в руке',
      B.resourceProp ? el('section', { class: 'bn-prop-request', role: 'status' },
        el('strong', {}, B.resourceProp.card?.name || 'Предмет из карточки'),
          requested ? el('p', { class: 'bn-muted' }, requested.state === 'source'
            ? `Исходный файл проекта · SHA-256 ${requested.sha256.slice(0, 12)} · модель не принята.${requested.physics
              ? ` Физика подтверждена для этого источника: Ш × Г × В ${dimensions(requested.physics.size)} · масса ${metric(requested.physics.mass_kg)} кг · хват ${propGripSummary(requested.physics.grip)}.`
              : ' Пробный хват по форме.'} ${B.perf ? 'Можно примерить предмет в руке.' : 'Сначала откройте персонажа слева.'}`
            : `Модель · версия ${requested.pack.version}. ${requested.physics
          ? `Ш × Г × В ${dimensions(requested.physics.size)} · масса ${metric(requested.physics.mass_kg)} кг · хват ${propGripSummary(requested.physics.grip)}.`
          : requested.physicsState === 'stale' ? 'Пробный хват по форме. Данные карточки относятся к другой версии.'
            : requested.physicsState === 'invalid' ? 'Пробный хват по форме. Данные карточки не прошли проверку.'
              : 'Пробный хват по форме.'} ${B.perf ? 'Можно примерить предмет в руке.' : 'Сначала откройте персонажа слева.'}`)
          : el('p', { class: 'bn-muted' }, B.resourceProp.reason || 'Проверьте принятую модель в карточке предмета.'),
        requested ? press('Загрузить предмет в сцену', async () => {
          const task = B.resourceProp, actor = B.perf;
          await env.refreshResources();
          if (!B.open || B.resourceProp !== task || B.perf !== actor) return;
          let current = requestedPropFile();
          if (task.request.root === 'product') {
            try { current = await liveCardSource(task.card, task.request); }
            catch (e) { task.reason = e.message; current = null; }
            if (B.resourceProp !== task || !B.open || B.perf !== actor) return;
            task.sourceFile = current;
            if (current) {
              const physics = propPhysicsForCard(task.card, current, current.physics);
              current = { ...current, physicsState: physics.state, physics: physics.state === 'accepted' ? physics.value : null };
            }
          }
          if (!current) { B.resourceProp.reason ||= 'Исходный файл изменился или больше не указан в этой карточке. Откройте его заново из карточки.'; paintRight(); return; }
          B.resourceProp.physicsState = current.physicsState;
          if (!B.perf) { B.resourceProp.reason = 'Сначала откройте персонажа в рабочей области. Предмет не будет загружать риг автоматически.'; paintRight(); return; }
          takeProp(current.root || current.source, current.path, current.sha256 || current.pack?.sha256 || current.pack?.sha,
            current.physicsState === 'accepted' ? current.physics : null).catch(e => toast(`Предмет не открылся: ${e.message}`, 'bad'));
        }, { disabled: !B.perf }) : null)
        : null,
      controls.search({ list: 'bn-props', 'aria-label': 'Предмет', 'data-focus': 'find-prop', placeholder: `Начните писать имя, всего ${props.length}`,
        on: { change: ev => {
          const { prop, close } = findProp(props, ev.target.value);
          if (prop && B.perf) { takeProp(prop.source, prop.path).catch(e => toast(`Предмет не открылся: ${e.message}`, 'bad')); }
          else if (prop) toast('Сначала откройте персонажа в рабочей области', 'bad');
          else if (ev.target.value.trim()) toast(close.length ? `Подходит предметов: ${close.length}. Уточните имя: ${close.slice(0, 3).map(p => p.title).join(', ')}` : 'Предмета с таким именем в проекте нет', 'bad');
        } } }),
      props.length ? el('datalist', { id: 'bn-props' }, props.map(p => el('option', { value: p.title }))) : null);
    }
    const { prop } = B, h = prop.hand, deg = 180 / Math.PI, fit = () => prop.size(prop.long);
    const field = (title, get, set, step) => el('label', { class: 'bn-field' }, title, el('input', { type: 'number', step, 'data-focus': `prop-${title}`, value: Math.round(get() * 10) / 10, on: { input: ev => { set(Number(ev.target.value) || 0); fit(); }, change: () => { const held = holdOf(B.doc, prop.path); if (held) grasp(held.parts, true); } } }));
    const turn = (title, way) => field(title, () => prop.turns()[way] * deg, v => prop.turnTo({ [way]: v / deg }), 5);
    const source = B.resourceProp?.request.path === prop.path && B.resourceProp.card;
    const title = source ? `${source.name} · версия ${source.version}` : prop.path.split('/').pop().replace(/\.[^.]+$/, '');
    const physics = prop.sourcePhysics;
    const summary = physics ? `По карточке · Ш × Г × В ${dimensions(physics.size)} · масса ${metric(physics.mass_kg)} кг · хват ${propGripSummary(physics.grip)}.`
      : B.resourceProp?.physicsState === 'stale' ? 'Данные хвата не относятся к этой версии. Пробный хват по форме.'
        : B.resourceProp?.physicsState === 'invalid' ? 'Данные хвата в карточке не прошли проверку. Пробный хват по форме.'
          : 'Пробный хват по форме. Проверьте и поправьте вручную.';
    const fingers = Object.values(B.perf.rig.fingers[prop.side] || {}).some(chain => chain.length);
    const contact = physics?.grip?.mode === 'paw' ? 'лапа' : 'рука';
    return section(`В руке · ${title}`, el('p', { class: 'bn-muted' }, `${prop.side === 'L' ? 'Левая' : 'Правая'} ${contact} держит предмет. Сам предмет в клип не попадает, поза управляемых частей попадает.`),
      el('p', { class: 'bn-muted' }, summary),
      el('div', { class: 'bn-acts' }, fingers ? press('Сжать пальцы на рукояти', () => holdProp(false), { hint: 'На выбранном отрезке или на весь клип, своим слоем' }) : el('span', { class: 'bn-muted' }, 'На этой руке нет управляемых пальцев.'),
        prop.palm && B.perf.rig.limbs[`arm${prop.side === 'L' ? 'R' : 'L'}`] ? press('Взять в обе руки', () => holdProp(true), { hint: 'Вторая рука держится за рукоять рядом с первой. Поправили первую — нажмите ещё раз, вторая придёт за ней' }) : null),
      el('div', { class: 'bn-xyz' }, field('Длина, см', () => prop.long * 100, v => { if (v > 0) prop.long = v / 100; }, 1), field('Вдоль рукояти, см', () => h.position.x * 100, v => { h.position.x = v / 100; }, 0.5), field('От ладони, см', () => h.position.z * 100, v => { h.position.z = v / 100; }, 0.5)),
      el('div', { class: 'bn-xyz' }, turn('Вокруг рукояти, °', 'round'), turn('Наклон к пальцам, °', 'fingers'), turn('Наклон от ладони, °', 'off')),
      Math.abs(prop.file - prop.long) > 0.005 ? el('p', { class: 'bn-muted' }, `В файле он длиной ${Math.round(prop.file * 100)} см: размер подогнан под руку.`) : null,
      el('div', { class: 'bn-acts' }, press('Убрать предмет', () => { dropProp(); paintRight(); })));
  }

  function clipBox() {
    if (!B.sources.base) return null;
    const slots = set.statesOf(setFor()), words = stemWords(B.doc.title), alike = slots.find(s => stemWords(`${s.id} ${s.title}`).some(w => words.includes(w)));
    const target = el('select', { 'aria-label': 'Состояние набора' }, slots.map(s => el('option', { value: s.id, selected: s.id === alike?.id }, s.title)));
    const v = B.doc.video;
    return fold('clip', 'Готовый клип',
      el('label', { class: 'bn-field is-wide' }, 'Имя', el('input', { type: 'text', value: B.doc.title, on: { change: ev => { B.doc.title = ev.target.value; changed(); } } })),
      B.doc.range ? el('div', { class: 'bn-acts' }, el('span', { class: 'bn-muted' }, `Выйдут кадры ${Math.round(B.doc.range[0] * fps())}–${Math.round(B.doc.range[1] * fps())}`), press('Весь клип', () => { B.doc.range = null; changed(); }),
        B.doc.seam ? press('Разомкнуть цикл', () => { B.doc.seam = false; changed(); }) : press('Замкнуть в цикл', () => { B.doc.seam = true; changed(); }, { hint: 'Конец отрезка сойдётся с его началом: разница раздаётся поровну на все его кадры' })) : null,
      ...tempoList(),
      v ? el('div', { class: 'bn-acts' }, el('label', { class: 'bn-field', title: 'Если видео и движение начинаются не вместе' }, 'Сдвиг видео', el('input', { type: 'number', value: Math.round((v.offset || 0) * fps()), on: { change: ev => { v.offset = (Number(ev.target.value) || 0) / fps(); changed(); } } }), 'кадр.'), press('Убрать видео', () => { setVideo(null); changed(); })) : null,
      relay.editBox(),
      el('div', { class: 'bn-acts' }, slots.length ? target : null, slots.length ? press('В набор', () => giveClip(target.value), { cls: B.at ? '' : 'is-main', hint: 'Клип встанет в это состояние набора для игры и откроется там с переходами' }) : null,
        press('Сохранить клип', () => giveClip(), { hint: 'GLB в рабочих файлах проекта' }), press('Скачать GLB', downloadClip), press('Снять клип', film.open, { icon: 'film' }),
        env.toThing && !B.resourceProp ? press('В карточку вещи', ev => keepInThing(ev.currentTarget), { hint: 'Клип станет движением этой вещи: его увидят остальные разделы' }) : null),
      B.keptIn?.title === B.doc.title ? el('div', { class: 'bn-acts' }, el('span', { class: 'bn-muted' }, 'В карточке:'), press(`${B.keptIn.name}, посылка ${B.keptIn.version}`, () => env.openThing(B.keptIn.thing))) : null,
      isBare(B.doc) ? null : press('Начать заново', () => { B.item = ''; const doc = JSON.parse(JSON.stringify(B.first)); B.history.commit(doc); step(doc); }, { hint: 'Клип станет таким, каким открылся; вернуть правки можно отменой' }));
  }

  // ---- keys of the keyboard --------------------------------------------------------------------------------------
  function onKey(ev) {
    if (B.ws === 'rig') return;
    const over = document.querySelector('dialog[open]');
    if (over) { if (ev.key === 'Escape') { ev.preventDefault(); if (over.requestClose) over.requestClose(); else over.close(); } return; }  // the keys belong to the window in front
    if (!B.open || !(B.perf || B.watch)) return;
    const at = ev.target;
    const time = at.dataset?.focus === 'check-time';  // the slider of an open place: its keys go by frames, as they are told under the scene
    if (!time && at.closest?.('input, textarea, select, [contenteditable]')) return;
    if (ev.code === 'Tab' && (time || !overScene())) return;  // away from the scene Tab walks the buttons, as everywhere
    if (inSet() && !ev.ctrlKey && !ev.metaKey && !ev.altKey && set.key(ev, true)) { ev.preventDefault(); return; }
    const act = {
      Space: () => play(), KeyF: () => { if (!B.watch) frame(); }, KeyG: () => { if (!B.watch) { B.bones = !bonesOn(); keepLook(); paintTools(); } },
      Tab: () => { if (!ev.repeat && !B.pie.isOpen && B.mouse) B.pie.open(...B.mouse, true); },
      ...(inSet() ? { Escape: () => B.pie.close() } : { ArrowLeft: () => seek(B.t - (ev.shiftKey ? 10 : 1) / fps()), ArrowRight: () => seek(B.t + (ev.shiftKey ? 10 : 1) / fps()), Home: () => seek(0), End: () => seek(duration()),
      KeyM: () => moves.mark(),
      ...(reviewing() ? { KeyN: () => moves.next() } : { KeyE: () => setTool('turn'), KeyW: () => setTool('pull'), Delete: removeChosen, Backspace: removeChosen }),
      KeyK: () => { if (B.ws === 'edit') keyNow(); },
      KeyZ: () => { if (B.ws === 'edit' && (ev.ctrlKey || ev.metaKey)) step(ev.shiftKey ? B.history.redo() : B.history.undo()); }, KeyY: () => { if (B.ws === 'edit' && ev.ctrlKey) step(B.history.redo()); },
      Escape: () => { if (B.pie.isOpen) { B.pie.close(); return; } if (spots.armed) { spots.disarm(); return; } if (moves.dropDraft()) return; B.item = ''; B.keys = new Set(); B.range = null; if (B.perf && !B.watch) choose(-1); else { paintTime(); paintRight(); } } }),
    }[ev.code];
    if (!act || ((ev.ctrlKey || ev.metaKey || ev.altKey) && !['KeyZ', 'KeyY'].includes(ev.code))) return;
    if (ev.code === 'Space' && at.closest?.('button')) at.blur();
    ev.preventDefault();
    act();
  }

  const overScene = () => { const n = B.mouse && document.elementFromPoint(...B.mouse); return Boolean(n?.closest('.bn-middle, .bn-pie')); };
  function onKeyUp(ev) { if (inSet()) set.key(ev, false); if (ev.code === 'Tab' && B.pie.isOpen && B.pie.held) { ev.preventDefault(); B.pie.take(); } }

  // ---- the life of the bench ---------------------------------------------------------------------------------------
  const common = { host, env, el, setChildren, press, section, toast, bench: B, fps, duration, seek };
  const openKey = () => (B.watch ? (B.watch.path ? `${B.watch.root}:${B.watch.path}` : '') : B.sources.base && B.baseFile ? B.baseFile.key : B.file?.key || '');
  const moves = mountMoves({ ...common, show, stop: () => play(false), time: () => snap(B.t), range: () => B.range,
    parts: () => (B.watch ? null : B.perf?.rig.parts.map(p => ({ id: p.id, title: p.title }))), part: () => (B.watch || B.sel < 0 ? null : { id: B.part, title: partTitle(B.part) }),
    goto: (t, until, part) => { B.range = until !== null && until !== undefined ? [t, until] : null; if (part && B.perf && !B.watch && B.perf.partBones[part]) B.part = part; seek(t); },
    side: id => { B.side[B.ws] = id; }, begin: () => start.open(), batch: () => [runs.batch(), relay.batch()],
    focus: key => { const n = [...spots.card.querySelectorAll('[data-focus]'), ...D.right.querySelectorAll('[data-focus]')].find(x => x.dataset.focus === key); if (!n) return; if (D.right.contains(n)) showRight(); n.focus({ preventScroll: true }); },
    openKey,
    point: () => spots.arm(), repaintMark: () => paintTransport(),
    /** The camera stands where it stood when the place was shown; the figure may have gone since, so after its step. */
    lookFrom: spot => requestAnimationFrame(() => requestAnimationFrame(() => { if (!B.main || B.watch) return; B.main.camera.position.fromArray(spot.eye); B.main.orbit.target.fromArray(spot.look); })),
    listed: () => { keptSpeed(); rig.files(); }, approved: (m, stage, it) => relay.approved(m, stage, it), nextStep: (m, stage, it) => relay.box(m, stage, it),
    repaint: () => {
      if (B.ws === 'rig' && !moves.state.loading && moves.state.error) rig.files();
      set.known(); paintTabs(); paintLeft(); paintRight(); paintTime(); paintWord();
      if (!inSet()) paintChips();  // a verdict and a new result show in the row of stages at once
    }, repaintLeft: () => paintLeft(), repaintRight: () => paintRight(), repaintTime: () => paintTime() });
  /** The character of the movement whose video is watched comes into the scene, and the video stays where it was. */
  async function hero() {
    const m = moves.current(), who = m && relay.characterOf(m), film = `${B.watch.root}:${B.watch.path}`;
    if (!who && !B.perf?.skinned) { toast('Сначала выберите персонажа: список справа.', 'bad'); return false; }
    if (!who || B.file?.key === `${who.root}:${who.path}`) return true;
    const turn = B.showing, back = B.t;
    const read = load({ ...who, clean: true }), mine = B.load, came = await read;
    if (!came && !B.watch && turn === B.showing && mine === B.load) watch(film);  // he did not come: the video is not lost for it
    if (!came || turn !== B.showing) return false;
    watch(film); B.t = back;
    return true;
  }
  /** A recipe is made to the size of the character, so he comes into the scene. By himself only into an empty one, and once:
   *  a video or another movement on it is put away by the person (`asked`). */
  function standIn(who, asked = false) {
    const key = `${who.root}:${who.path}`;
    if (B.opening || B.bringing || B.file?.key === key || (!asked && (B.watch?.path || B.perf || B.stoodIn === key))) return;
    B.stoodIn = B.bringing = key;
    setTimeout(async () => { try { await load({ ...who, clean: true }); } finally { if (B.bringing === key) { B.bringing = ''; paintLeft(); } } }, 0);  // the form is being drawn right now
  }
  /** Where the character of a recipe is: `here` in the scene, `coming` to it, or `away`. */
  function whereIs(who) {
    const key = `${who.root}:${who.path}`;
    return B.bringing === key || (B.opening && B.openingKey === key) ? 'coming' : B.perf && B.file?.key === key ? 'here' : 'away';
  }
  const draft = mountDraft({ ...common, player: () => D.player, box: () => D.videoBox, url: () => env.fileUrl(B.watch.root, B.watch.path), note, hero, views: () => { applyViews(); if (B.watch?.fit) { frame(); play(true); } }, repaint: () => { paintTools(); paintRight(); } });
  const paintWord = () => keepFocus(spots.card, () => setChildren(spots.card, moves.word()));
  const relay = mountRelay({ ...common, standOf: who => (B.perf && B.file?.key === `${who.root}:${who.path}` ? hipsOf(B.perf) : 0), standIn, whereIs, draft: { on: () => draft.on(), busy: () => draft.busy, strange: () => draft.strange(), flip: () => draft.flip(), start: () => draft.start() }, frozen: () => physics.frozenBox(), env: { ...env, goTab, makeIn: ws => { B.side[ws] = 'make'; B.shut[ws] = false; setWorkspace(ws); if (host.classList.contains('is-narrow')) { host.classList.add('show-left'); host.classList.remove('show-right'); layout(); } } }, moves, load, bake: bakeFile, player: () => D.player, begin: from => start.open(from), toolbox: kind => toolbox.open(kind), record: code => record.open(code), readyForm: code => ready.form('capture', code), repaint: () => { paintTabs(); paintLeft(); paintRight(); }, repaintRight: () => paintRight() });
  const making = { ...common, moves, relay, load, repaint: () => { paintTabs(); paintLeft(); paintRight(); } };
  const ready = mountReady(making), rigs = mountRigs(making), runs = mountRuns(making);
  const windows = { ...common, moves, relay };
  const record = mountRecord({ ...windows, quiet: () => draft.quit(), take: (code, file) => relay.filmed(code, file) });
  const start = mountStart({ ...windows, keep: keepFocus, canRecord: () => Boolean(recordType()), atlas: pick => atlas.open(pick), toolbox: () => toolbox.open(), run: beginBy });
  const toolbox = mountToolbox({ ...windows, why: lacksFor, run: openTool });
  const atlas = mountAtlas({ ...windows, begin: idea => start.open({ idea }), canSet: () => Boolean(env.pack()), toSet: title => { if (set.addState(title)) toast(`Состояние «${title}» ждёт движения в «Наборе для игры».`); } });
  const kindNow = () => (moves.current() ? relay.wayOf(moves.current()).kind : '');

  /** The way chosen at the start, with the code the new movement got. */
  async function beginBy(way, code, idea) {
    const m = relay.meant(code), maker = makerBy(way), first = way === 'hands' ? relay.bodyStage(m) : maker || ['words', 'ready'].includes(way) ? 1 : 0;
    await relay.setRoute(code, first, ({ film: 'С ролика', camera: 'Запись с камеры', words: 'По описанию', ready: 'Готовый клип', hands: 'Ручная анимация на персонаже' })[way] || (maker ? 'Процедурная анимация' : 'Видео'));
    if (way === 'film') relay.goFilm(code, idea);
    else if (way === 'camera') { relay.goFilm(code, idea); record.open(code, idea?.title); } else if (way === 'hands') await byHand(code, idea);
    else if (maker) relay.goRecipe(way, code);
    else relay.goWords(code, idea, way);
  }

  const STILL = 2;
  /** The first pose of the character as a clip of his own file. `base.still` in an assembly: the clip is in no file and is made so again. */
  function giveStill(name, seconds = STILL) { B.file.clips = [...B.file.clips.filter(c => c.name !== name), stillClip(THREE, B.perf, name, seconds)]; }
  /** A face needs a movement to lie on: a character who has none is given a stand. What was already done to his face stays. */
  async function stand() {
    if (B.sources.base || !B.perf) return;
    const { layers, wrinkles } = B.doc, name = 'Стойка';
    giveStill(name);
    if (!(await openClip(B.file, name))) return;
    B.doc.base.still = STILL; settle({ base: B.doc.base });
    Object.assign(B.doc, { layers, wrinkles }); B.layer = layers.at(-1).id;
    changed();
  }

  /** From nothing: the character stands in his first pose for two seconds, and a person puts the keys himself. */
  async function byHand(code, idea) {
    const m = relay.meant(code), who = relay.characterOf(m);
    if (!who) throw new Error('выберите модель персонажа');
    if (!(await load({ ...who, clean: true })) || B.file?.key !== `${who.root}:${who.path}`) return;
    giveStill(code);
    moves.begin(m, relay.bodyStage(m));
    B.at = { code, stage: relay.bodyStage(m) };
    if (!(await openClip(B.file, code))) return;
    B.doc.title = idea?.title || code; B.doc.base.still = STILL; settle({ title: B.doc.title, base: B.doc.base });
    Object.assign(B, { tracks: true, line: false }); B.side.edit = 'parts'; B.shut.edit = false;
    setWorkspace('edit');
  }

  /** What an instrument of the list needs before it can be opened here. */
  function lacksFor(t) {
    if ((['edit', 'physics', 'piece', 'check'].includes(t.open) || t.open.startsWith('face')) && !B.perf) return 'Сначала откройте движение или персонажа';
    if (['piece', 'check'].includes(t.open) && !B.sources.base) return 'Сначала откройте движение';
    if ((makerBy(t.open) || ['order', 'film', 'words', 'camera', 'library', 'file', 'body', 'rig', 'set'].includes(t.open)) && !env.pid()) return 'Сначала выберите проект';
    return '';
  }
  /** «Открыть» in the list of instruments: the place where this one works, with it already chosen. */
  function openTool(t) {
    const m = moves.current(), engine = t.engine?.split('/')[1], fits = m && (!t.bodies || t.bodies.includes(relay.wayOf(m).kind));
    const side = (ws, id) => { B.side[ws] = id; B.shut[ws] = false; setWorkspace(ws); if (host.classList.contains('is-narrow')) { host.classList.add('show-left'); layout(); } };
    if (t.open === 'agent') { if (m) relay.askAgent(m, t.ask); else env.askAgent(t.ask); } else if (t.open === 'atlas') atlas.open();
    else if (t.open.startsWith('tool:')) env.openTool(t.open.slice(5)); else if (t.open.startsWith('face:')) openFace(t.open.slice(5));
    else if (t.open === 'edit') side('edit', 'parts'); else if (t.open === 'physics') side('edit', 'physics'); else if (t.open === 'check') side('edit', 'check');
    else if (t.open === 'piece') { side('edit', 'parts'); const at = Math.min(Math.max(0, B.t - 0.5), Math.max(0, duration() - 1)); B.range = [snap(at), snap(at + 1)]; B.tracks = true; B.line = false; paintAll(); showRight(); } else if (t.open === 'set') { B.side.game = 'pack'; side('game', 'pack'); }
    else if (t.open === 'body') side('body', 'make'); else if (t.open === 'rig') { rigs.unfold(); side('body', 'make'); }
    else if (!fits) start.open(m ? { track: m.track } : {});
    else if (makerBy(t.open)) relay.goRecipe(t.open, m.code, m.steps[1]?.find(it => it.key === moves.state.key));
    else if (t.open === 'order') { if (t.engine.startsWith('image-to-video/')) relay.state.order.engine = engine; relay.goFilm(m.code); }
    else if (t.open === 'camera') record.open(relay.nextCode(m.track) || m.code);
    else { if (engine && t.open === 'film') relay.state.engine.set(m.code, engine); if (engine && t.open === 'words') relay.state.text.engine = engine; if (['library', 'file'].includes(t.open)) ready.from(t.open); relay.goWords(m.code, { words: relay.state.text.to === m.code ? relay.state.text.prompt : '' }, { library: 'ready', file: 'ready' }[t.open] || t.open); }
  }
  const follow = () => { relay.sync(); anew.sync(); cloth.sync(); face.sync(); rigs.sync(); runs.sync(); };
  /** The body the owner named, while it is his character that is open; his old word «существо» names no body, and a figure is itself. */
  const kindOf = () => { const m = moves.current(), kind = m ? relay.wayOf(m).kind : '', who = m && relay.characterOf(m); return unasked(kind) || (who && B.file && who.path !== B.file.path) ? '' : kind; };
  const pieces = { ...common, three: THREE, readFile, changed, partTitle, rigRef: relay.rigRef, kindOf, repaint: (time = false) => { if (B.ws !== 'edit' || inSet()) return; paintRight(); if (time) paintTime(); } };
  const anew = mountAnew(pieces), cloth = mountCloth(pieces);
  const faceSound = mountFaceSound({ bench: B });
  const face = mountFace({ ...common, three: THREE, fold, play, changed, layer, readFace, stretch, stand, study: () => studyFace(true), setVideo: v => { setVideo(v); if (B.video === 'off') B.video = 'pip'; applyViews(); }, sound: faceSound, views: () => applyViews(), repaintTime: () => paintTime(),
    repaint: () => { if (B.ws === 'edit' && B.side.edit === 'face' && !inSet()) paintLeft(); } });
  const set = mountGameset({ ...common, stage, three: THREE, moves, relay, play, here: inSet, settings: () => physics.own(), leaveWatch: () => { leaveWatch(); applyViews(); },
    open: what => { B.showing += 1; return load({ ...what, clean: true }); }, halt: () => { B.load += 1; B.showing += 1; B.opening = 0; note(''); }, begin: () => { look.halt(); B.gizmo.detach(); applyViews(); frame(); }, fresh: () => { B.hipsAt?.copy(B.perf.bones[B.perf.rig.hips].getWorldPosition(new THREE.Vector3())); frame(); },
    readModel: async (url, ext, root, path) => {
      const loaded = await readModel(root, path, url);
      return { key: `${root}:${path}`, place: root, path, ...loaded, ...asSkeleton(loaded.root), name: path.split('/').pop() };
    },
    said: text => { B.said = text; if (D.said) D.said.textContent = text; showTime(); }, clear: clearScene,
    showLeft: () => { if (host.classList.contains('is-narrow')) { host.classList.add('show-left'); host.classList.remove('show-right'); layout(); } else if (B.shut.game) { B.shut.game = false; paintTools(); paintLeft(); } },
    repaint: () => { if (inSet()) { paintTools(); paintLeft(); paintRight(); paintTransport(); paintTime(); } } });

  const lastKey = () => `bb-bench:last:${env.pid()}`;
  const lastSeen = () => { try { return JSON.parse(localStorage.getItem(lastKey()) || 'null'); } catch (e) { return null; } };
  /** The page opens where the owner stopped, or at what waits for his word; a project without movements shows its model. */
  async function begin() {
    const { era, ws } = B;
    B.begun = false;
    await moves.load();
    if (era !== B.era) return;
    B.begun = true;
    follow();
    if (isEmpty()) note(B.noted);
    if (!B.open || !isEmpty()) return;
    const asked = env.asked();
    if (voicePath(asked?.root, asked?.path)) { await openVoice({ root: asked.root, path: asked.path }); return; }
    if (asked?.resourceKind === 'prop' && asked.card) {
      const card = env.files().resources?.find(item => item.thing === asked.card && item.kind === 'prop') || null;
      const request = { thing: asked.card, role: asked.role || 'mesh', root: asked.root, path: asked.path, sha256: asked.sha256 };
      B.resourceProp = { card, reason: '', request };
      const file = requestedPropFile();
      const candidates = env.files().models.filter(item => item.pack?.thing === asked.card && item.pack?.thing_kind === 'prop' && item.pack?.role === 'mesh');
      const reason = file ? '' : asked.root === 'product' ? 'Проверяю исходную модель и её версию…' : candidates.length ? 'Проверьте принятую версию на шаге «Модель» в карточке предмета.' : 'В карточке пока нет принятой модели.';
      B.resourceProp.reason = reason;
      B.folds.prop = true;
      B.side.edit = 'library'; B.shut.edit = false;
      setWorkspace('edit');
      note(`${card?.name || 'Предмет из карточки'}: ${reason || 'откройте персонажа для примерки.'}`);
      if (card && asked.root === 'product') (async () => {
        try {
          const sourceFile = await liveCardSource(card, request);
          if (B.resourceProp?.request !== request || !B.open) return;
          B.resourceProp.sourceFile = sourceFile;
          B.resourceProp.reason = sourceFile ? '' : 'Файл не совпадает с точной моделью этой карточки и её SHA-256.';
          if (!B.perf) note(B.resourceProp.reason || `${card.name} · Открой персонажа для примерки`);
          paintRight();
        } catch (e) {
          if (B.resourceProp?.request !== request) return;
          if (!B.perf) note(e.message);
          B.resourceProp.reason = e.message; paintRight();
        }
      })();
      return;
    }
    if (asked?.card) {
      const card = env.files().resources?.find(item => item.thing === asked.card && item.kind === 'character');
      if (card && (!asked.path || /\.glb$/i.test(asked.path))) {
        setWorkspace('rig');
        if (asked.root === 'product' && asked.path) {
          const request = { thing: asked.card, role: asked.role || 'rig', root: asked.root, path: asked.path, sha256: asked.sha256 };
          (async () => {
            try {
              const source = await liveCardSource(card, request);
              if (!B.open) return;
              if (!source) throw Error('Исходный файл не совпадает с точной моделью этой карточки и её SHA-256.');
              rig.openCard(card, `${source.root}:${source.path}`, source.sha256);
            } catch (e) { toast(`Модель персонажа не открылась: ${e.message}`, 'bad'); }
          })();
        } else rig.openCard(card, asked.path ? asked.root + ':' + asked.path : '', asked.sha256);
        return;
      }
    }
    if (asked?.path && moves.openFile(`${asked.root}:${asked.path}`)) return;
    if (asked?.path) { setWorkspace('edit'); load(asked); return; }
    // The rig workspace has its own GLB picker. A late movement list must
    // not redirect an empty rig workspace to a clip awaiting review.
    if (B.ws === 'rig') return;
    const kept = lastSeen(), list = moves.state.data?.movements || [], last = list.find(m => m.code === kept?.code), waits = list.find(m => m.now.need === 'review');
    // a tab pressed while the list was being read is the person's word: what stood here last time does not take it back
    if (B.ws !== ws) { if (REVIEW_TABS.includes(B.ws) && B.side[B.ws] === 'moves' && (last || waits)) moves.openTab(B.ws, last || waits); return; }
    if (last) moves.open(last.code, last.steps[kept.stage]?.length ? kept.stage : null);
    else if (waits) moves.open(waits.code);
    else { const first = env.first(); if (first) load(first); }
  }
  const isEmpty = () => !B.perf && !B.watch && !B.at && !B.opening;

  const film = mountFilm({
    host, env, press, goTab, bake: () => bakeFile('', false, true),
    current: () => ({
      ready: !B.watch && !inSet() && B.file?.skinned && /[.]glb$/i.test(B.file.path) && Boolean(B.sources.base),
      name: B.doc.title || B.clipName || B.file?.name,
    }),
  });
  let spots = null;
  build();
  spots = mountSpots({ el, three: THREE, bench: B, path: D.chips, writing: on => host.classList.toggle('is-writing', on), middle: D.middle, player: D.player, stage, fps, time: () => B.t, hit: hitAt, armed: () => { if (spots.armed) clearScene(); paintTransport(); },
    moves: { ...moves, pointed: (spot, picture, i) => { if (i >= 0) B.part = B.perf.rig.partOf[i]; moves.pointed(spot, picture, i >= 0 ? { id: B.part, title: partTitle(B.part) } : null); } },
    fileOfVideo: () => (B.watch ? `${B.watch.root}:${B.watch.path}` : B.doc.video ? `${B.doc.video.root}:${B.doc.video.path}` : '') });
  const look = mountLook({ ...common, stage, apart: inSet, three: THREE, legendHost: D.legend, repaint: () => { paintTools(); paintTime(); }, found: foundMarks });
  const rig = mountRigBench({ host, env, B, moves, relay, stage, press, load, THREE, OrbitControls, look, hitAt });
  const ground = mountFloor({ ...common, stage, three: THREE, host: D.floor, apart: inSet, busy: () => physics.trying, changed, layout: () => layout(), keepLook, repaint: () => { paintTools(); },
    kept: key => moves.speedOf(key), written: key => { const it = moves.item(); return it?.key === key ? it.written ?? null : null; }, keep: floorKept });
  const naming = mountNaming({ ...common, renamed: () => {
    if (B.sel >= 0) B.part = B.perf.rig.partOf[B.sel];
    refreshHandles();
    if (B.doc) B.perf.pose(B.t, B.doc, B.sources);
    paintAll();
    if (B.looked) runCheck();
  } });
  const physics = mountPhysics({ ...common, cloth, stage, three: THREE, changed, relive, settle, repaint: () => { paintLeft(); paintRight(); hold(); } });
  window.addEventListener('keydown', onKey);
  window.addEventListener('keyup', onKeyUp);
  const onLost = () => { if (inSet()) ['KeyW', 'ShiftLeft'].forEach(code => set.key({ code }, false)); };  // a key let go in another window is never heard of here
  window.addEventListener('blur', onLost);
  // an agent puts new attempts while the page stands open: they are here when the owner comes back to it
  let lookedAt = 0;
  const onBack = () => {
    if (!B.open || document.hidden || performance.now() - lookedAt < 5000) return;
    lookedAt = performance.now();
    moves.load(true).then(follow);
  };
  window.addEventListener('focus', onBack);
  document.addEventListener('visibilitychange', onBack);
  paintAll();
  note('');

  return {
    get isOpen() { return B.open; },
    get state() { return B; },
    /** The set has something to show: it is opened in an empty scene, never over what a person is at. */
    offer(what) { if (B.ws !== 'rig' && B.begun && isEmpty()) load(what); },
    open(theStage) {
      B.open = true; B.stage = theStage;
      setScene();
      host.hidden = false;
      D.canvas.appendChild(env.stageHost());
      Object.assign(theStage, { beforeDraw, skeleton: false });  // the bench poses the figure and draws its bones itself
      theStage.controls.enabled = false;
      look.light();
      setWorkspace((isEmpty() && WORKSPACES.find(w => w.id === lastSeen()?.tab)?.id) || B.ws);
      begin();
    },
    load, setWorkspace, moves, relay, set, menu: on => toggleMenu(on), begin: () => start.open(), toolbox: () => toolbox.open(kindNow()), atlas: () => atlas.open(),
    /** The set of the project was read or was changed by an agent. */
    packCame() { set.took(); if (inSet()) paintAll(); else if (B.ws === 'edit') paintRight(); },
    /** A state of the set is opened by its name: `id` comes from the plan of actions. */
    openState(id) { if (!set.show(id)) return false; B.side.game = 'pack'; B.shut.game = false; setWorkspace('game'); return true; },
    /** What the tools of this computer can do has become known, or was read again: every form is made of it. */
    told() { if (!B.open) return; this.refresh(); paintLeft(); paintRight(); },
    heard: jobs => set.heard(jobs), reread: () => set.reread(),
    refresh() { if (B.open) { film.refresh(); set.known(); if (B.ws === 'rig') rig.files(); if (B.ws === 'edit' && B.side.edit === 'library') paintLeft(); if (reviewing()) paintRight(); paintWhat(); } },
    clear() {
      rig.close(true);
      film.close();
      host.querySelector('.bn-points[open], .bn-mix[open]')?.close();
      draft.quit();
      dropGhost(); dropProp(); look.drop(); ground.drop(); physics.forget(); set.forget(); B.said = '';
      disposeVolume(B.perf);
      if (B.file) { const root = B.file.root; if (stage()?.slots[0].model === root) stage().clear(0); else disposeHierarchy(root); }
      B.files.forEach(f => disposeHierarchy(f.root)); B.files = new Map();
      // whatever is still being read belongs to the project that is left
      B.load += 1; B.showing += 1; B.turn += 1; B.era += 1; Object.assign(B, { opening: 0, first: null, waiting: null, draftWaits: false });
      Object.assign(B, { file: null, baseFile: null, perf: null, clipName: '', sources: { base: null, strips: new Map(), face: null }, doc: newDoc(), sel: -1, part: '', marks: [], t: 0, playing: false, resourceProp: null });
      B.history.reset(B.doc); B.gizmo?.detach(); paintTrail(); setVideo(null); note('');
      B.watch = null; B.at = null; B.stoodIn = B.bringing = ''; [moves, relay, anew, cloth, face, ready, rigs, runs, start, toolbox, atlas].forEach(x => x.forget()); paintAll();
      if (B.open) begin();
    },
    dispose() { rig.close(true); film.close(); disposeVolume(B.perf); host.querySelector('.bn-points[open], .bn-mix[open]')?.close(); window.removeEventListener('keydown', onKey); window.removeEventListener('keyup', onKeyUp); window.removeEventListener('blur', onLost); window.removeEventListener('focus', onBack); document.removeEventListener('visibilitychange', onBack); B.path?.dispose(); B.glow?.dispose(); B.timeline.dispose(); B.gizmo?.detach(); B.gizmo?.disconnect?.(); },
  };
}
