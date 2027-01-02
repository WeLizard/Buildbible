// The middle of the workshop: the effect playing on a stand, the way of the layer in hand drawn over it, four sliders for the whole.
import { besideOf, backButton, button, el, relabel, segmented, setChildren, slider } from '/static/kit/kit.mjs';
import { againstStand, blocksOf, edgesOf, offStand, onStand, swollen } from './blocks.mjs';
import { ID } from './camera.mjs';
import { aim, partOf, shotInHand, shotOf } from './aim.mjs';
import { aimOver } from './aim-panel.mjs';
import { canRide, follow, letGo as letRide } from './follow.mjs';
import { growKit, groupAt, groupOf, roomTaken, rowsOf, shiftKit } from './kits.mjs';
import { rootOf } from './knobs.mjs';
import { readyFigures } from './actor.mjs';
import { hasChance, round, tuned } from './effect.mjs';
import { shapeOf } from './film.mjs';
import { isCloud, poseAt, wholeAt } from './keys.mjs';
import { pathPoint, trailPoint } from './particles.mjs';
import * as R from './rules.mjs';
import { ANCHORS, anchorOf, FACES, PLACES, STANDS } from './stand.mjs';
import { sceneTools } from './scene-tools.mjs';
import { effectView, VIEWS } from './view.mjs';

const SVG = 'http://www.w3.org/2000/svg', MODEL = /\.(glb|gltf|fbx)$/i;
const draw = (tag, attrs = {}, ...children) => { const n = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); n.append(...children); return n; };
const chooser = (label, list, value, change) => { const s = el.dropdown({ 'aria-label': label, title: label, on: { change: () => change(s.value) } }, list.map(([id, words]) => el.option({ value: id }, words))); s.value = value; return s; };
const check = (words, value, change, title) => { const input = el.check({ checked: value, on: { change: () => change(input.checked) } }); return el.toggle({ title }, input, words); };
const times = v => `${round(v, 2).toLocaleString('ru-RU')}×`;

export function scenePanel(app) {
  const kept = { stand: 'none', size: 1, anchor: 'auto', snap: true, shift: [0, 0, 0], who: '', clip: '', faces: 'viewer', bone: 'handR', still: true, day: 1, guides: false, look: 'front', speed: 1, loop: true, ...(app.kept.scene || {}) };
  const keep = part => { Object.assign(kept, part); app.keep('scene', kept); };
  app.speed = kept.speed; app.loop = kept.loop;

  // ---- over the picture ----
  const play = button('Пауза', { class: 'is-small ef-play', title: 'Играть или остановить (пробел)', on: () => app.play() }, 'pause');
  const loop = button('Повтор', { class: 'is-small', title: 'Дойдя до конца, играть снова', 'aria-pressed': String(kept.loop), on: () => { app.loop = !app.loop; loop.setAttribute('aria-pressed', String(app.loop)); keep({ loop: app.loop }); } }, 'repeat');
  const playing = el('div', { class: 'ef-playing' }, button('', { class: 'is-small is-sign', title: 'Сыграть сначала (R)', 'aria-label': 'Заново', on: () => app.replay() }, 'refresh'), play, loop);
  const speed = slider('Скорость', { min: 0.05, max: 3, step: 0.05, value: kept.speed, say: times, change: v => { app.speed = v; keep({ speed: v }); } });
  const back = segmented('Фон', R.BACKGROUNDS, app.background, v => { app.background = v; app.show(); }, { class: 'is-free' });
  const look = segmented('Ракурс', [...VIEWS, ['camera', 'Из камеры эффекта']], kept.look, v => app.lookFrom(v), { class: 'is-list' }), byCamera = look.lastChild;
  app.looksFrom = () => view.looks;
  app.lookFrom = v => { view.look(v); look.set(v); if (v !== 'camera') keep({ look: v }); app.show(); };
  // ---- the camera of the effect ----
  app.putCamera = () => { const pose = view.pose(); if (app.edit(effect => { effect.camera = { keys: [{ at: 0, ease: 'smooth', ...pose }] }; })) { app.choose(ID); app.lookFrom('camera'); } };
  const camera = button('Снимать камерой', { class: 'is-small', title: 'Своя камера эффекта: перспектива, наезд, облёт и тряска', on: () => app.putCamera() }, 'film');
  const ringed = button('По кругу', { class: 'is-small', title: 'Конец плавно переходит в начало, при повторе нет рывка: для огня, дыма, ауры', on: () => app.edit(effect => { if (effect.loop) delete effect.loop; else effect.loop = true; }) }, 'repeat');
  app.dropCamera = () => { if (app.edit(effect => { delete effect.camera; }) && app.chosen === ID) app.choose(''); };
  app.aimAtAll = () => { app.choose(ID); const { x, y, z, away } = view.whole(app.moves.pose()); app.moves.write({ x, y, z, away }); };
  const stand = chooser('Стенд', STANDS, kept.stand, v => { keep({ stand: v, ...(v === 'character' && !kept.open ? { open: true } : {}) }); put(); view.fit(); });
  const guides = check('Центр', kept.guides, v => { keep({ guides: v }); view.guides(v); }, 'Линии через точку, куда движок поставит эффект');

  // ---- the stand ----
  const who = chooser('Кто на стенде', [['', 'Болванка']], '', v => reseated(() => figure(v))), own = el.file({ accept: '.glb,.fbx', hidden: true });
  own.addEventListener('change', () => { const f = own.files[0]; own.value = ''; if (f) reseated(() => load({ url: URL.createObjectURL(f), ext: (/\.[^.]+$/.exec(f.name) || [''])[0].toLowerCase(), resource: () => 'data:,', words: f.name })); });
  // ---- how the figure moves, and what goes after its hand ----
  const moving = chooser('Движение персонажа', [['', 'Стоит']], '', v => reseated(() => act(v))), movement = el.file({ accept: '.glb,.fbx', hidden: true });
  movement.addEventListener('change', async () => {
    const f = movement.files[0]; movement.value = ''; if (!f) return;
    const url = URL.createObjectURL(f); said.textContent = 'Читаю движение…';
    try { const id = await view.actor.bring(url, (/\.[^.]+$/.exec(f.name) || [''])[0].toLowerCase(), f.name.replace(/\.[^.]+$/, '')); reseated(() => act(id)); } catch (e) { said.textContent = `Движение не подошло: ${e.message}`; } finally { URL.revokeObjectURL(url); }
  });
  const still = check('Идёт на месте', kept.still, v => { keep({ still: v }); reseated(() => act(moving.value)); }, 'Персонажа, который уходит, вести должна игра: здесь он шагает на месте. Сними отметку, чтобы он пошёл по сцене');
  const bone = chooser('За чем едет эффект', [], '', v => { keep({ bone: v }); if (riding(app.now().effect).length) ridden(); });
  const ride = button('Ехать следом', { class: 'is-small', title: 'Выбранный слой или группа поедет за этим местом тела; ничего не выбрано — весь эффект. Путь запишется в ключи и останется в игре и в ролике', on: () => ridden() }), off = button('Отпустить', { class: 'is-small', title: 'Вернуть туда, где стояло', on: () => app.edit(effect => letRide(riding(effect))) });
  const mine = effect => { const ids = inHand(); return canRide(effect, ids.length ? ids : effect.layers.map(l => l.id)).filter(l => !(effect.kits?.[l.kit]?.flight && ['flight', 'hit'].includes(partOf(l)))); }, riding = effect => mine(effect).filter(l => l.rides);   // of a shot only the cast is in the hand: the rest flies
  const rides = () => { const { effect } = app.now(), on = mine(effect); ride.disabled = app.locked() || !on.length || !view.actor; off.hidden = !riding(effect).length; off.disabled = app.locked(); relabel(ride, off.hidden ? 'Ехать следом' : 'Обновить путь'); };
  /** A group is held by its foot, a layer by what it grows from; several things keep their places beside each other. */
  function rootsOf(effect, layers) {
    const ids = new Set(layers.map(l => l.id)), rows = rowsOf(effect).map(r => ({ ...r, layers: r.layers.filter(l => ids.has(l.id)) })).filter(r => r.layers.length), feet = rows.map(r => { const kit = effect.kits?.[r.id]; return kit ? { x: kit.x, y: kit.y } : rootOf(r.layers[0]); });
    const middle = { x: feet.reduce((s, f) => s + f.x, 0) / feet.length, y: feet.reduce((s, f) => s + f.y, 0) / feet.length };
    return new Map(layers.map(l => [l.id, middle]));
  }
  /** Puts layers on a bone; a shot is let go from where the hand is at that second. */
  function seat(effect, layers, way, name) {
    for (const id of new Set(layers.map(l => l.kit))) { const shot = id && shotOf(effect, id); if (shot) aim(effect, id, { from: { ...way(shot.launch, shot.flying[0] || layers[0]) } }); }
    follow(effect, layers, rootsOf(effect, layers), way, name);
  }
  function ridden() {
    const place = view.actor?.place(bone.value); if (!place) return;
    if (kept.anchor === 'auto') { const at = anchorOf(app.now().effect); keep({ anchor: at }); anchor.value = at; put(); }   // the place the way is counted from is not to change by itself
    const way = view.ways(place), name = view.actor.perf.names[place.bone];
    app.edit(effect => seat(effect, mine(effect), way, name));
    view.again();
  }
  /** Changes something about the figure, and what rides on it goes after this body and this movement at once. */
  async function reseated(change) {
    const was = view.actor, seats = new Map();
    for (const l of was ? app.now().effect.layers : []) {
      const bone = l.rides ? was.perf.names.indexOf(l.rides) : -1, chosen = was?.place(kept.bone), at = bone < 0 ? null : chosen?.bone === bone ? chosen : [...was.places, ...was.bones].find(p => p.bone === bone);
      if (at) { const key = was.bones.includes(at) ? `=${at.words}` : at.id; seats.set(key, [...seats.get(key) || [], l.id]); }
    }
    await change();
    const a = view.actor; if (!a || !seats.size || app.locked()) return;
    app.edit(effect => {
      for (const [key, ids] of seats) {
        const at = key[0] === '=' ? a.bones.find(b => b.words === key.slice(1)) : a.place(key), layers = effect.layers.filter(l => ids.includes(l.id));
        if (at && layers.length) seat(effect, layers, view.ways(at), a.perf.names[at.bone]);
      }
    });
    view.again();
  }
  /** Lets the figure play a movement and says what came of it. */
  function act(id) {
    const a = view.actor; if (!a) return;
    if (id === 'file') { moving.value = a.now?.id || ''; movement.click(); return; }
    try { a.play(id, kept.still); said.textContent = ''; keep({ clip: id, move: a.all.find(c => c.id === id)?.words || '' }); } catch (e) { a.play(''); said.textContent = `Движение не подошло: ${e.message}`; }
    moves(); view.again();
  }
  function moves() {
    const a = view.actor, options = list => list.map(c => el.option({ value: c.id }, c.words)), group = (label, list) => (list.length ? el('optgroup', { label }, options(list)) : null);
    for (const n of bodyLines) n.hidden = kept.stand !== 'character' || !a;
    if (!a) return;
    setChildren(moving, el.option({ value: '' }, 'Стоит'), group('Бой', a.led), options(a.clips), group('От готовой фигуры', a.lent), group('Из файлов', a.brought), el.option({ value: 'file' }, 'Из файла GLB или FBX…'));
    moving.value = a.now?.id || ''; still.hidden = !a.now?.goes;
    setChildren(bone, options(a.places), group('Все кости', a.bones)); bone.value = a.place(kept.bone) ? kept.bone : a.places[0]?.id || a.bones[0].id;
    rides();
  }
  const tall = slider('Рост', { min: 0.5, max: 2, step: 0.1, value: kept.size, say: times, change: v => { keep({ size: v }); reseated(put); } });
  const day = slider('Освещение', { min: 0, max: 1, step: 0.05, value: kept.day, say: v => (v ? `${Math.round(v * 100)} %` : 'темно'), title: 'Сколько света вокруг стенда. В темноте видно, что освещает сам эффект', change: v => { keep({ day: v }); view.day(v); } });
  const anchor = chooser('Где эффект на персонаже', ANCHORS, kept.anchor, v => { keep({ anchor: v }); reseated(put); });
  const faces = chooser('Куда смотрит персонаж', FACES, kept.faces, v => { keep({ faces: v }); reseated(put); });
  const shift = ['вправо', 'вверх', 'вперёд'].map((words, i) => el.textBox({ class: 'ef-num', type: 'number', step: 0.05, min: -20, max: 20, value: kept.shift[i], 'aria-label': `Сдвиг ${words}`, title: `Сдвиг ${words}`, on: { change: ev => { const to = [...kept.shift]; to[i] = Math.max(-20, Math.min(20, Number(ev.target.value) || 0)); keep({ shift: to }); reseated(put); } } }));
  const snap = check('Пятна лежат на поверхности', kept.snap, v => { keep({ snap: v }); put(); });
  const place = chooser('Где выбранный слой', PLACES, 'auto', v => { for (const id of inHand()) view.stand.place(id, v); view.again(); });
  const inHand = () => (app.group()?.layers || [app.layer()]).filter(Boolean).map(l => l.id);
  // the particles of what is in hand, or of the whole effect, strike the stand: it is put into their nodes as obstacles
  const clouds = (effect = app.now().effect) => { const mine = new Set(inHand()); return effect.layers.filter(l => isCloud(l) && (!mine.size || mine.has(l.id))); };
  const strike = button('Ударяются о стенд', { class: 'is-small', title: 'Пол, стены и фигура станут преградами для частиц выбранного слоя или группы. Ничего не выбрано — для частиц всего эффекта', on: () => app.edit(effect => { for (const l of clouds(effect)) againstStand(l, view.stand.bodies(view.stand.frameOf(l))); }) });
  const pass = button('Насквозь', { class: 'is-small', title: 'Убрать преграды стенда', on: () => app.edit(effect => { for (const l of clouds(effect)) offStand(l); }) });
  const striking = () => { const list = clouds(), on = list.some(onStand); strike.disabled = app.locked() || !list.length; relabel(strike, on ? 'Обновить' : 'Ударяются о стенд'); pass.hidden = !on; pass.disabled = app.locked(); };
  const said = el.note({ role: 'status' });
  const row = (words, ...nodes) => el('div', { class: 'ef-stand-row' }, el('span', { class: 'k-label' }, words), nodes), bodyLines = [row('Движение', moving, movement), row('Кость', bone, el('span', { class: 'ef-strike' }, ride, off)), still], figureLines = [row('Кто', who, own), said, row('Смотрит', faces), row('Место', anchor), tall];
  const standing = el('div', { class: 'ef-standing', hidden: true }, figureLines.slice(0, 2), bodyLines, figureLines.slice(2), row('Слой', place), row('Сдвиг', el('span', { class: 'ef-shift' }, shift)), row('Частицы', el('span', { class: 'ef-strike' }, strike, pass)), day, snap);
  const more = button('', { class: 'is-sign', title: 'Настройки стенда', 'aria-label': 'Настройки стенда', 'aria-expanded': 'false', on: () => { keep({ open: !kept.open }); put(); } }, 'gear');

  // ---- four sliders for the whole effect ----
  const tunes = R.TUNES.map(([id, words, min, max]) => slider(words, { min, max, step: 0.05, value: 1, say: times, change: v => tune({ [id]: v }) }));
  for (const t of tunes) t.addEventListener('change', () => { if (app.tune.base) app.commit(); });
  const shine = slider('Сияние', { min: 0, max: 2, step: 0.05, value: 0, say: v => (v ? `${Math.round(v * 100)} %` : 'нет'), title: 'Свет камеры: яркое светится вокруг себя, как на фотографии', change: v => app.edit(effect => { if (v > 0) effect.stage.light = { power: v, reach: effect.stage.light?.reach ?? 0.6 }; else delete effect.stage.light; }, { live: true }) });
  shine.addEventListener('change', () => app.commit());
  const other = button('Новый вариант', { class: 'is-small', 'aria-label': 'Новый вариант', title: 'Другая случайность: частицы разлетятся иначе', on: () => { if (tune({ seed: (app.tune.by.seed + 7919) % 100001 })) app.commit(); } }, 'dice');
  function tune(by) {
    const base = app.tune.base || structuredClone(app.now().effect), next = { ...app.tune.by, ...by };
    if (!app.edit(() => tuned(base, next), { live: true, tune: true })) return false;
    app.tune = { base, by: next };
    return true;
  }

  // ---- the picture ----
  const over = draw('svg', { class: 'ef-over', 'aria-hidden': 'true' }), strip = el('div', { class: 'ef-strip', hidden: true }), words = el('p', { class: 'ef-said', role: 'status' });
  const stage = el('div', { class: 'ef-stage' });
  const tuning = app.tuning = el('div', { class: 'ef-tunes' }, tunes, shine, other);   // it stands among the settings of the whole effect
  const node = el('section', { class: 'k-panel ef-scene', 'aria-label': 'Сцена' },
    stage, standing);

  let hand = null, taken = null, wasOpen = false;
  const move = (layer, from, dx, dy, ends) => { for (const end of ends) { layer[`x${end}`] = round(from[`x${end}`] + dx, 2); layer[`y${end}`] = round(from[`y${end}`] + dy, 2); } };
  const view = effectView(stage, {
    address: path => app.address(path),
    /** The first press takes the whole group, the next one — a layer of it: at once if the hand lets go without a pull, or when another layer of it is in hand already. */
    grab(id) {
      const l = app.now().effect.layers.find(x => x.id === id), group = groupAt(app.now().effect, groupOf(l)), within = group?.layers.some(x => x.id === app.chosen);
      if (group && !within) {
        const held = app.chosen === group.id; app.choose(group.id); if (app.locked()) return false;
        hand = { kit: group.id, matter: group.matter, deeper: held ? id : '', moved: false }; return true;
      }
      app.choose(id); if (app.locked()) return false;
      if (app.layer().rides) { hand = { kit: id, matter: '', deeper: '', moved: false }; return true; }   // the whole way goes with the hand: the layer moves beside the bone
      const keys = app.moves.placed(); if (keys) { app.playing = false; app.show(); }
      hand = { from: keys ? app.moves.pose() : { ...app.layer() }, keys, moved: false }; return true;
    },
    drag(dx, dy) { if (!hand || (!hand.moved && Math.hypot(dx, dy) < 0.02)) return; hand.moved = true; view.still(); if (hand.kit) { if (!hand.matter) app.edit(effect => shiftKit(effect, app.before(), hand.kit, round(dx, 2), round(dy, 2)), { live: true }); } else if (hand.keys) app.moves.write({ x: round(hand.from.x + dx, 2), y: round(hand.from.y + dy, 2) }, { live: true }); else app.edit(() => move(app.layer(), hand.from, dx, dy, ['Start', 'End']), { live: true }); },
    drop(lost) { const was = hand; hand = null; if (was?.moved) { if (lost) app.revert(); else app.commit(); } else if (was?.deeper && !lost) app.choose(was.deeper); },
    frame(dt) {
      if (app.playing) {
        const { duration } = app.now().effect;
        app.time += dt * app.speed;
        if (app.time >= duration) { if (app.loop) app.time %= duration; else { app.time = duration; app.playing = false; app.show(); } }
        app.ticked?.();
      }
      return { time: app.time, held: app.held, stale: app.playing };
    },
    turned() { look.set('free'); tools.paint('free'); },
    lens: {
      shape: () => shapeOf(app.kept.effectFilm), floor: () => app.kept.effectGrid !== false, chosen: () => Boolean(app.moves.camera()),
      begin() { if (app.locked()) return null; app.choose(ID); if (app.playing) { app.playing = false; app.show(); } return app.moves.pose(); },
      move(values) { app.moves.write(values, { live: true }); },
      done(lost) { if (lost) app.revert(); else app.commit(); },
    },
    drawn() { overlay(); },
    room() { return !standing.hidden && getComputedStyle(standing).position === 'absolute' ? standing.offsetWidth + 10 : 0; },
  });
  stage.append(over, button('', { class: 'is-small is-sign ef-whole', title: 'Весь эффект в кадр', 'aria-label': 'Весь эффект в кадр', on: () => { if (view.looks === 'camera') app.aimAtAll(); else view.fit(); } }, 'full'), words);
  const tools = sceneTools(app, node, stage, { look, back, stand, more, guides, camera, round: ringed, strip });
  view.guides(kept.guides); view.look(kept.look);
  // a picture of the library is let go over the scene: the layer begins there
  stage.addEventListener('dragover', ev => { if (ev.dataTransfer.types.some(t => t === 'text/x-bb-picture' || t === 'text/x-bb-start')) { ev.preventDefault(); ev.dataTransfer.dropEffect = 'copy'; } });
  stage.addEventListener('drop', ev => {
    const p = app.pictures.get(ev.dataTransfer.getData('text/x-bb-picture')), start = ev.dataTransfer.getData('text/x-bb-start');
    if (!p && !start) return;
    ev.preventDefault();
    const at = view.under(ev, null) || { x: 0, y: 0 };
    if (start) app.element(start, { x: round(at.x, 2), y: round(at.y, 2) }); else app.addPicture(p, round(at.x, 2), round(at.y, 2));
  });

  /** The side a figure looks to: a shot has a target, and the one who lets it go faces it. */
  function turned() {
    if (kept.faces !== 'target') return { viewer: 0, right: Math.PI / 2, left: -Math.PI / 2 }[kept.faces] || 0;
    const { effect } = app.now(), flight = effect.kits?.[shotInHand(effect, app.chosen)]?.flight; if (!flight) return view.stand.turn;
    const dx = flight.to.x - flight.from.x, dz = flight.to.z - flight.from.z; return Math.hypot(dx, dz) < 0.05 ? view.stand.turn : Math.atan2(dx, dz);
  }
  /** The arm of the one who throws goes in time with the shot. */
  function armed() {
    const { effect } = app.now(), a = view.actor, shot = a && shotOf(effect, shotInHand(effect, app.chosen)); if (!shot) return;
    const said = { launch: shot.launch, shots: shot.flight.shots, pause: shot.flight.pause };
    if (JSON.stringify(said) !== JSON.stringify(a.shot)) { a.shot = said; a.last = null; view.again(); }
  }
  /** Somebody throws it: the figure stands where the shot begins, faces the target and lets it go out of its hand in time. */
  app.castByHand = async id => {
    const { effect } = app.now(), shot = shotOf(effect, id), { from } = shot.flight, sudden = shot.launch < 0.3;
    keep({ stand: 'character', faces: 'target', anchor: 'feet', open: true }); stand.value = 'character'; faces.value = 'target'; anchor.value = 'feet'; put(); await asked;
    if (!view.actor) { const stock = ready.find(f => `figure:${f.id}` === kept.who) || ready[0]; if (!stock) return; who.value = `figure:${stock.id}`; await figure(who.value); }
    const a = view.actor; if (!a) return;
    const place = a.place('handR') || a.place('handL') || a.place('head') || a.places[0], move = a.led.find(c => c.id === (sudden ? 'shoot' : 'throw')); if (!place) return;
    armed(); if (move) act(move.id); keep({ bone: place.id, shift: [0, 0, 0] }); put(); bone.value = place.id;
    const hand = view.ways(place)(shot.launch, shot.flying[0] || shot.cast[0]), to = [hand.x - from.x, hand.y - from.y, hand.z - from.z].map(v => round(v, 3));
    keep({ shift: to }); shift.forEach((input, i) => { input.value = to[i]; }); put();   // the shot stays where it was, the one who throws comes to it
    const way = view.ways(place), name = a.perf.names[place.bone], mine = shot.cast.map(l => l.id);
    app.edit(now => seat(now, canRide(now, mine), way, name)); view.fit();
  };
  /** A part of a shot is seen without the stand, as it goes into the file; then the stand is there again. */
  let stood = null;
  app.bareView = on => { if (on) stood ??= kept.stand; else if (stood === null) return; const to = on ? 'none' : stood; if (!on) stood = null; keep({ stand: to }); stand.value = to; put(); view.fit(); };
  app.aimed = () => { if (kept.stand === 'character' && kept.faces === 'target' && view.actor) reseated(put); };

  function put() {
    view.stand.set({ turn: turned(), kind: kept.stand, size: kept.size, anchor: kept.anchor, snap: kept.snap, shift: kept.shift });
    view.dress(); view.day(kept.day); view.again();
    more.hidden = kept.stand === 'none'; standing.hidden = more.hidden || !kept.open; more.setAttribute('aria-expanded', String(!standing.hidden));
    striking(); rides(); for (const n of figureLines) n.hidden = kept.stand !== 'character'; for (const n of bodyLines) n.hidden = kept.stand !== 'character' || !view.actor; still.hidden ||= !view.actor?.now?.goes;
    if (wasOpen !== !standing.hidden) { wasOpen = !standing.hidden; view.resize(); }
    if (kept.stand === 'character') people();
  }

  // ---- who stands there ----
  let asked = null, cards = [], ready = [];
  function listed(at = who.value) {
    const group = (label, list) => (list.length ? el('optgroup', { label }, list) : null);
    setChildren(who, el.option({ value: '' }, 'Болванка'), group('Готовые, с движениями', ready.map(f => el.option({ value: `figure:${f.id}` }, f.title))), group('Персонажи проекта', cards.map(c => el.option({ value: c.name }, c.words))), taken?.words ? el.option({ value: 'own' }, taken.words) : null, el.option({ value: 'file' }, 'Свой файл GLB или FBX…'));
    who.value = at;
  }
  function people() {
    if (asked) return;
    listed();
    const wrong = e => { asked = null; said.textContent = `Персонажи не прочитались: ${e.message}`; };
    asked = Promise.all([
      readyFigures().then(list => { ready = list; listed(); }).catch(wrong),
      app.project.act('dossier', 'shelf', { kind: 'character' }).then(got => { if (got.kind === 'character') { cards = got.cards.map(c => ({ name: c.thing || c.source, words: c.name })); listed(); } }).catch(wrong),
    ]).then(() => { const last = kept.who; if (!taken && last && [...who.options].some(o => o.value === last)) { who.value = last; figure(last); } });   // the one who stood here the last time
  }
  const stands = () => { who.value = taken ? taken.name || 'own' : ''; };
  async function figure(name) {
    if (name === 'file') { stands(); own.click(); return; }
    if (!name) { taken = null; said.textContent = ''; keep({ who: '', clip: '' }); await view.figure(null); listed(''); moves(); view.fit(); return; }
    const stock = ready.find(f => `figure:${f.id}` === name); if (stock) { await load({ url: stock.url, ext: '.glb', resource: () => 'data:,', name }); return; }
    said.textContent = 'Читаю карточку…';
    try {
      const [got, { modelsOf, extOf }] = await Promise.all([app.project.act('dossier', 'open', { name }), import('../dossier/rules.mjs')]);
      if (who.value !== name) return;
      const m = modelsOf(got.card.media).find(x => MODEL.test(x.path));
      if (!m) throw new Error('в карточке нет модели');
      const at = m.path.startsWith('companion:') ? 'companion' : 'product', path = m.path.replace(/^(companion|product):/, ''), url = p => app.project.url(at, p);
      await load({ url: `${url(path)}&at=${m.time || 0}`, ext: extOf(m.path), resource: besideOf(path, url), name });
    } catch (e) { if (who.value === name) { said.textContent = `Не вышло: ${e.message}`; stands(); } }
  }
  async function load(model) {
    said.textContent = 'Ставлю модель…';
    try {
      if (!await view.figure(model.url, model.ext, model.resource)) return;
      const again = kept.who === (model.name || 'own'); taken = model; said.textContent = ''; listed(model.name || 'own'); keep({ who: model.name || '' });
      await view.actor?.borrow().catch(e => { said.textContent = `Готовые движения не прочитались: ${e.message}`; });
      if (taken !== model) return;
      const a = view.actor, first = a && [...a.led, ...a.clips, ...a.lent]; act(again && first?.some(c => c.id === kept.clip) ? kept.clip : first?.find(c => c.words === kept.move)?.id || a?.clips[0]?.id || '');   // another one goes on with the same movement
      if (!a) { said.textContent = 'У модели нет скелета: двигаться она не может'; moves(); } view.fit();
    } catch (e) { said.textContent = `Модель не открылась: ${e.message}`; stands(); } finally { if (model.url.startsWith('blob:')) URL.revokeObjectURL(model.url); }
  }

  // ---- the way of the layer in hand ----
  const line = draw('path', { class: 'ef-way' }), dot = draw('circle', { class: 'ef-dot', r: 3.5 }), both = draw('text', { class: 'ef-end-said', 'text-anchor': 'middle' }), pivot = draw('path', { class: 'ef-pivot' });
  const ends = Object.fromEntries([['Start', 'начало'], ['End', 'конец']].map(([end, name]) => [end, { circle: draw('circle', { class: `ef-end is-${name === 'начало' ? 'start' : 'end'}`, r: 7 }), text: draw('text', { class: 'ef-end-said' }) }]));
  // the keys of a place: each is a mark on the way that can be drawn elsewhere; the whole effect has a mark of its own to be drawn by
  const posts = draw('g'), carry = draw('path', { class: 'ef-carry', d: 'M0 -11V11M-11 0H11M-3 -8L0 -11L3 -8M-3 8L0 11L3 8M-8 -3L-11 0L-8 3M8 -3L11 0L8 3' }), grip = draw('circle', { class: 'ef-carry-hand', r: 13 }); let pulled = null;
  function pullable(node, at) {
    node.addEventListener('pointerdown', ev => {
      if (ev.button !== 0 || app.locked()) return;
      ev.preventDefault(); ev.stopPropagation(); app.playing = false;
      const k = at(); if (k) app.seek(app.moves.start() + k.at);
      const from = view.under(ev, app.layer()); if (!from) return;
      node.setPointerCapture(ev.pointerId); pulled = { id: ev.pointerId, from, pose: app.moves.pose(), moved: false }; app.show();
    });
    node.addEventListener('pointermove', ev => {
      const to = pulled?.id === ev.pointerId && view.under(ev, app.layer());
      if (!to) return;
      pulled.moved = true; view.still(); app.moves.write({ x: round(pulled.pose.x + to.x - pulled.from.x, 2), y: round(pulled.pose.y + to.y - pulled.from.y, 2) }, { live: true });
    });
    const free = lost => ev => { if (pulled?.id === ev.pointerId) dropPull(lost); };
    node.addEventListener('pointerup', free(false)); node.addEventListener('pointercancel', free(true));
  }
  function dropPull(lost) { const was = pulled; pulled = null; if (was.moved) { if (lost) app.revert(); else app.commit(); } }
  pullable(grip, () => null);
  /** The way by keys. → whether there is one. */
  function wayByKeys(l, effect) {
    const m = app.moves, keys = m.placed() && !m.camera() && !app.group(), whole = !l && !m.camera() && !app.group() && effect.layers.length > 0 && !app.locked(), at = { x: 0, y: 0, ...effect.unity?.pivot }, led = keys && !app.locked();
    const spot = t => { const p = !l ? wholeAt(effect, t) : l.renderMode === 'trail3d' ? trailPoint(l, l.start + t) : poseAt(l, l.start + t); return l ? view.onScreen(l, p.x, p.y, p.z) : view.onScreen(null, p.x + at.x, p.y + at.y, p.z); };
    for (const n of [carry, grip]) n.toggleAttribute('hidden', !whole);
    posts.toggleAttribute('hidden', !led);
    if (whole) { const p = spot(app.time); carry.setAttribute('transform', `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`); grip.setAttribute('cx', p.x); grip.setAttribute('cy', p.y); }
    if (!led) return false;
    const life = m.life(), list = m.all().filter(k => ['x', 'y', 'z'].some(c => k[c] !== undefined) && k.at <= life + 1e-4), many = Math.min(400, Math.max(64, list.length * 16));
    line.setAttribute('d', Array.from({ length: many + 1 }, (_, i) => { const p = spot(life * i / many); return `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`; }).join(''));
    const marks = l?.rides ? [] : list;   // the way of a body is not drawn by hand
    while (posts.childNodes.length < marks.length) { const post = draw('path', { class: 'ef-post', d: 'M0 -7L7 0L0 7L-7 0Z' }); pullable(post, () => post.key); posts.append(post); }
    while (posts.childNodes.length > marks.length) posts.lastChild.remove();
    marks.forEach((k, i) => { const post = posts.childNodes[i], p = spot(k.at); post.key = k; post.setAttribute('transform', `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`); post.classList.toggle('is-now', Math.abs(m.at() - k.at) < 0.003); });
    const now = spot(m.at()); dot.setAttribute('cx', now.x); dot.setAttribute('cy', now.y);
    over.classList.toggle('is-quiet', app.playing);
    return true;
  }
  // ---- the group in hand: its edge, and two corners to stretch it by ----
  const around = draw('path', { class: 'ef-around' }), corners = ['left', 'right'].map(side => draw('circle', { class: `ef-corner is-${side}`, r: 7 })); let stretch = null, taking = { key: '', room: null };
  /** The place of the group; counted once for every change. */
  function roomOf() {
    const group = app.group(); if (!group || group.matter) return null;
    const key = JSON.stringify([group.id, group.layers]);
    if (taking.key !== key) { const room = roomTaken(app.now().effect, group.layers); taking = { key, room: room && { ...room, layer: group.layers[0], foot: app.now().effect.kits[group.id] } }; }
    return taking.room;
  }
  function outline() {
    const room = app.locked() ? null : roomOf();
    for (const n of [around, ...corners]) n.toggleAttribute('hidden', !room);
    if (!room) return;
    const [a, b, c, d] = [[room.left, room.low], [room.left, room.high], [room.right, room.high], [room.right, room.low]].map(([x, y]) => view.onScreen(room.layer, x, y));
    around.setAttribute('d', `M${[a, b, c, d].map(p => `${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join('L')}Z`);
    [b, c].forEach((p, i) => { corners[i].setAttribute('cx', p.x); corners[i].setAttribute('cy', p.y); });
  }
  for (const corner of corners) {
    corner.addEventListener('pointerdown', ev => {
      const room = roomOf(), from = room && ev.button === 0 && !app.locked() && view.under(ev, room.layer); if (!from) return;
      const long = Math.hypot(from.x - room.foot.x, from.y - room.foot.y); if (long < 0.01) return;
      ev.preventDefault(); ev.stopPropagation(); corner.setPointerCapture(ev.pointerId);
      stretch = { id: ev.pointerId, kit: app.chosen, room, long, moved: false };
    });
    corner.addEventListener('pointermove', ev => {
      const to = stretch?.id === ev.pointerId && view.under(ev, stretch.room.layer); if (!to) return;
      const { room, long, kit } = stretch, by = Math.max(0.05, Math.hypot(to.x - room.foot.x, to.y - room.foot.y) / long);
      if (!stretch.moved && Math.abs(by - 1) < 0.01) return;
      stretch.moved = true; view.still(); app.edit(effect => growKit(effect, app.before(), kit, by), { live: true });
    });
    const free = lost => ev => { if (stretch?.id === ev.pointerId) endStretch(lost); };
    corner.addEventListener('pointerup', free(false)); corner.addEventListener('pointercancel', free(true));
  }
  function endStretch(lost) { const was = stretch; stretch = null; if (was.moved) { if (lost) app.revert(); else app.commit(); } }
  // ---- the obstacles of the layer in hand: their edges, and a hand in the middle of each ----
  const walls = draw('path', { class: 'ef-walls' }), holds = draw('g'); let held = null;
  function obstacles(l) {
    const list = l && !app.locked() ? blocksOf(l) : [];
    walls.toggleAttribute('hidden', !list.length); holds.toggleAttribute('hidden', !list.length);
    if (!list.length) return;
    const spot = p => view.onScreen(l, ...swollen(l, p));
    walls.setAttribute('d', list.flatMap(n => edgesOf(n.params)).map(points => points.map(spot)).filter(points => points.every(p => p.x > -9000)).map(points => points.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join('')).join(''));
    while (holds.childNodes.length < list.length) { const one = draw('rect', { class: 'ef-hold', x: -6, y: -6, width: 12, height: 12, rx: 2 }); held_(one); holds.append(one); }
    while (holds.childNodes.length > list.length) holds.lastChild.remove();
    list.forEach((n, i) => { const p = spot([n.params.x, n.params.y, n.params.z]); holds.childNodes[i].node = n.id; holds.childNodes[i].setAttribute('transform', `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})`); });
  }
  function held_(one) {
    one.addEventListener('pointerdown', ev => {
      const l = app.layer(), n = l && blocksOf(l).find(x => x.id === one.node), from = n && ev.button === 0 && view.under(ev, l); if (!from) return;
      ev.preventDefault(); ev.stopPropagation(); one.setPointerCapture(ev.pointerId); held = { id: ev.pointerId, node: n.id, from, x: n.params.x, y: n.params.y, by: l.swell?.by || 1, moved: false };
    });
    one.addEventListener('pointermove', ev => {
      const to = held?.id === ev.pointerId && view.under(ev, app.layer()); if (!to) return;
      held.moved = true; view.still();
      app.edit(() => { const l = app.layer(); l.flow = structuredClone(l.flow); const { params } = l.flow.nodes.find(n => n.id === held.node); for (const k of ['x', 'y']) params[k] = Math.max(-20, Math.min(20, round(held[k] + (to[k] - held.from[k]) / held.by, 2))); }, { live: true });
    });
    const free = lost => ev => { if (held?.id === ev.pointerId) dropHeld(lost); };
    one.addEventListener('pointerup', free(false)); one.addEventListener('pointercancel', free(true));
  }
  function dropHeld(lost) { const was = held; held = null; if (was.moved) { if (lost) app.revert(); else app.commit(); } }
  const edge = draw('path', { class: 'ef-frame', 'fill-rule': 'evenodd' });   // what the picture of the camera does not hold
  const aiming = aimOver(app, view, draw, stage);
  over.append(edge, pivot, walls, around, ...corners, ...aiming.nodes, line, dot, holds, posts, carry, grip, ends.Start.circle, ends.End.circle, ends.Start.text, ends.End.text, both);
  let pull = null;
  for (const [end, { circle }] of Object.entries(ends)) {
    circle.addEventListener('pointerdown', ev => {
      const l = app.layer(), from = l && ev.button === 0 && !app.locked() && view.under(ev, l);
      if (!from) return;
      ev.preventDefault(); ev.stopPropagation(); circle.setPointerCapture(ev.pointerId);
      pull = { id: ev.pointerId, end, from, was: { ...l }, moved: false }; app.playing = false; app.held = { id: l.id, end: end.toLowerCase() }; app.show(); view.again();
    });
    circle.addEventListener('pointermove', ev => {
      const l = app.layer(), to = pull?.id === ev.pointerId && l && view.under(ev, l);
      if (!to) return;
      pull.moved = true; view.still(); app.edit(() => move(app.layer(), pull.was, to.x - pull.from.x, to.y - pull.from.y, [pull.end]), { live: true });
    });
    const free = lost => ev => { if (pull?.id === ev.pointerId) letGo(lost); };
    circle.addEventListener('pointerup', free(false)); circle.addEventListener('pointercancel', free(true));
  }
  function letGo(lost) { const was = pull; pull = null; app.held = null; if (was.moved) { if (lost) app.revert(); else app.commit(); } view.again(); }

  const NEAR = 18;   // two ends in one point stand side by side, so that each can be taken
  function overlay() {
    const l = app.layer(), { effect } = app.now(), at = effect.unity?.pivot;
    pivot.setAttribute('d', '');
    const f = view.frame; edge.setAttribute('d', f ? `M0 0H${stage.clientWidth}V${stage.clientHeight}H0ZM${f.x.toFixed(1)} ${f.y.toFixed(1)}h${f.w.toFixed(1)}v${f.h.toFixed(1)}h${(-f.w).toFixed(1)}Z` : '');
    if (kept.guides && at) { const p = view.onScreen(null, at.x, at.y); pivot.setAttribute('d', `M${p.x - 8} ${p.y}h16M${p.x} ${p.y - 8}v16`); }
    outline(); obstacles(l); aiming.paint(); armed(); const led = wayByKeys(l, effect);
    for (const n of [line, dot]) n.toggleAttribute('hidden', !led && (!l || app.locked()));
    for (const n of [both, ...Object.values(ends).flatMap(e => [e.circle, e.text])]) n.toggleAttribute('hidden', led || !l || app.locked());
    if (led || !l || app.locked()) { over.classList.toggle('is-quiet', app.playing); return; }
    const trail = l.renderMode === 'trail3d', emitter = l.renderMode === 'mesh3d' && l.trailPath !== 'arc';
    const points = trail || emitter ? Array.from({ length: 65 }, (_, i) => pathPoint(l, i / 64)) : [{ x: l.xStart, y: l.yStart }, { x: l.xEnd, y: l.yEnd }];
    const seen = points.map(p => view.onScreen(l, p.x, p.y, p.z)), first = seen[0], last = seen.at(-1), now = trail ? trailPoint(l, app.time) : emitter ? pathPoint(l, Math.max(0, Math.min(1, (app.time - l.start) / Math.max(0.001, l.emissionDuration)))) : view.placeAt(l, app.time), here = view.onScreen(l, now.x, now.y, now.z);
    line.setAttribute('d', seen.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(''));
    dot.setAttribute('cx', here.x); dot.setAttribute('cy', here.y);
    const close = Math.hypot(last.x - first.x, last.y - first.y) < NEAR ? NEAR / 2 : 0, wide = stage.clientWidth, high = stage.clientHeight;
    over.classList.toggle('is-quiet', app.playing);
    both.toggleAttribute('hidden', !close); dot.toggleAttribute('hidden', Boolean(close));
    if (close) { both.textContent = `${R.seconds(l.start)} – ${R.seconds(l.end)} с`; both.setAttribute('x', Math.max(70, Math.min(wide - 70, first.x))); both.setAttribute('y', Math.min(high - 8, first.y + 26)); }
    for (const [end, p, side, second, name] of [['Start', first, -1, l.start, 'Начало'], ['End', last, 1, l.end, 'Конец']]) {
      const { circle, text } = ends[end], x = p.x + side * close, left = p.x < (first.x + last.x) / 2 || (end === 'Start' && first.x === last.x);
      circle.setAttribute('cx', x); circle.setAttribute('cy', p.y); text.toggleAttribute('hidden', Boolean(close));
      if (close) continue;
      text.textContent = `${name} ${R.seconds(second)} с`;
      const room = 112, on = left ? x - 12 > room : wide - x - 12 < room;   // a word that would leave the picture goes to the other side
      text.setAttribute('text-anchor', on ? 'end' : 'start'); text.setAttribute('x', on ? x - 12 : x + 12);
      text.setAttribute('y', Math.max(14, Math.min(high - 8, p.y + (Math.abs(first.y - last.y) > 24 ? 4 : side * 10 + 4))));
    }
  }

  let turn = 0, whole = '';
  return { node, view, stage, playing, speed,
    /** Another effect has come: it is shown whole, its stains where its recipe wants them. */
    fresh(doc) { for (const id of [...view.stand.where.keys()]) view.stand.place(id, 'auto'); for (const id of doc.surface || []) view.stand.place(id, 'surface'); whole = 'due'; const from = doc.effect.camera ? 'camera' : kept.look; view.look(from); look.set(from); },
    escape() { if (aiming.held) { aiming.drop(true); return true; } if (held) { dropHeld(true); return true; } if (stretch) { endStretch(true); return true; } if (pulled) { dropPull(true); return true; } if (pull) { letGo(true); return true; } if (hand) { hand = null; app.revert(); return true; } if (app.chosen) { const l = app.layer(), kit = l && groupOf(l); app.choose(kit && groupAt(app.now().effect, kit) ? kit : ''); return true; } return false; },
    paint() {
      const { effect } = app.now(), locked = app.locked(), mine = turn += 1;
      view.take(effect).then(() => {
        if (mine !== turn) return;
        if (whole && effect.layers.length) { whole = ''; view.fit(); }
        const lost = view.lost;
        words.textContent = !effect.layers.length ? 'Нажми на картинку слева или перетащи её сюда: с неё начнётся эффект' : lost.length ? `Не нашлись картинки: ${lost.slice(0, 3).join(', ')}${lost.length > 3 ? ` и ещё ${lost.length - 3}` : ''}` : '';
      });
      stage.className = `ef-stage is-${app.background}`; back.value = app.background;
      if (play.dataset.on !== String(app.playing)) { play.dataset.on = String(app.playing); setChildren(play, ...button(app.playing ? 'Пауза' : 'Играть', {}, app.playing ? 'pause' : 'play').childNodes); }
      tunes.forEach((t, i) => { const v = app.tune.by[R.TUNES[i][0]]; if (Number(t.querySelector('input').value) !== v) t.set(v); });
      const light = effect.stage.light?.power || 0; if (Number(shine.querySelector('input').value) !== light) shine.set(light);
      tuning.hidden = !effect.layers.length; tuning.inert = locked; other.hidden = !hasChance(effect);
      node.classList.toggle('is-bare', !effect.layers.length);
      node.classList.toggle('is-by-camera', view.looks === 'camera' && Boolean(effect.camera));
      camera.hidden = Boolean(effect.camera) || !effect.layers.length; camera.disabled = ringed.disabled = locked;
      ringed.hidden = !effect.layers.length; ringed.setAttribute('aria-pressed', String(Boolean(effect.loop)));
      byCamera.hidden = !effect.camera; if (!effect.camera && view.looks === 'camera') { view.look(kept.look); look.set(kept.look); }
      tools.paint(view.looks);
      place.disabled = !inHand().length; place.value = view.stand.where.get(inHand()[0]) || 'auto';
      const over = app.trial && (app.work.effect.layers.length || app.work.id);
      strip.hidden = !over;
      const about = over ? `${locked}|${app.trial.title}|${app.work.title}|${Boolean(app.trial.part)}` : '';
      if (strip.dataset.on !== about) { strip.dataset.on = about; if (over) setChildren(strip, el('span', {}, app.trial.part ? `«${app.trial.title}» отдельно, как в игре. «Экспорт» и «Атлас» возьмут только эту часть` : locked ? `Только просмотр: в «${app.work.title}» есть несохранённые правки` : `Рецепт «${app.trial.title}»`), backButton(app.trial.part ? 'Вернуться к выстрелу' : locked ? 'Вернуться к правкам' : `Вернуться к «${app.work.title}»`, { on: () => app.back() })); }
      put();
    } };
}
