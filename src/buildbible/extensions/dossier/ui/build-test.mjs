// «Проверка» of a build (V-143): the character is alive in the window before it goes to a game. It walks, stands and makes faces at once, its
// tail and ears swing as they will in the game, and every place the program is not sure of is one press away.
import { button, chips, el, icon, number, segmented, slider } from '/static/kit/kit.mjs';
import { moodsDesk, share } from './build-moods.mjs';
import * as R from './build-rules.mjs';
import { BENCH } from './build-scene.mjs';

const RATE = 60, REST = .7;                            // steps of the springs a second; seconds a movement that does not go round stands at its end
const ROOM = 1.1;                                      // how much farther the camera stands from one who moves: a leg goes ahead of the figure
const FROM = { own: 'своё', given: 'из файла' };       // whose movement it is; one of a ready figure is told of in the report

/** ``said(whole)`` is told when what the panels show has changed; ``whole`` — also what stands to the left. */
export function testDesk({ scene, said }) {
  const S = { on: false, key: '', fig: null, report: null, sheet: '', clip: null, time: 0, plays: true, blinks: true, all: false, since: 0, id: '', share: 1, near: false, shift: null, last: 0, owed: 0, turn: 0 };
  const moods = moodsDesk(scene);
  let lib = null, play = null, springs = null, clock = null, stops = null;

  const filed = () => scene.view.scene?.stage.slots[0].clips || [];
  /** What the character can do: as the program has looked it over, else as it lies in the file. */
  const clips = () => {
    const told = (S.report?.clips || []).filter(c => filed().some(f => f.name === c.name));
    return told.length ? told : filed().map(f => ({ name: f.name, title: lib.clipWords(f.name), seconds: f.duration, source: 'own', marks: [] }));
  };

  // ---- the movement ----
  /** The movement is made ready: its bones, and what swings by itself while it goes. '' — the figure stands as it was made. */
  function take(name) {
    const { perf } = scene.figure, T = scene.view.scene.lib.THREE, file = filed().find(f => f.name === name);
    Object.assign(S, { clip: file ? name : '', time: 0, owed: 0 });
    play = null;
    if (!file) return;
    const doc = lib.newDoc(), sources = { base: perf.source(file) }, long = Math.max(file.duration, 1 / 30);
    springs ||= lib.usualSprings(T, perf);
    const loose = lib.frozenParts({ perf, doc, sources }).map(p => p.id), chains = Object.fromEntries(Object.entries(springs.physics.chains).filter(([id]) => loose.includes(id)));
    const rope = Object.keys(chains).length ? new lib.Rope(perf, { ...springs.physics, chains }) : null;
    play = { doc, sources, long, round: perf.repeats(sources, file.duration), rope: rope?.empty ? null : rope };
    play.way = R.wayOf(Array.from({ length: 17 }, (_, k) => { perf.pose(long * k / 16, doc, sources, false, false); return hipsAt(); }), perf.restWorld[perf.rig.hips].toArray());
  }
  const hipsAt = () => { const { bones, rig } = scene.figure.perf; return bones[rig.hips].getWorldPosition(new (scene.view.scene.lib.THREE.Vector3)()).toArray(); };
  /** The bones stand as the movement has them now; ``gone`` — seconds since they stood before, ``jumped`` — it was put to another moment. */
  function stand(gone, jumped = false) {
    if (!play) return;
    const { perf } = scene.figure, { rope } = play;
    perf.pose(Math.min(S.time, play.long), play.doc, play.sources, false, false);
    if (rope) {
      S.owed = Math.min(6, S.owed + gone * RATE);
      const n = jumped ? 1 : Math.floor(S.owed);
      S.owed = jumped ? 0 : S.owed - n;
      rope.begin();
      for (let k = 0; k < n; k += 1) rope.step(1 / RATE, jumped);
      if (!n) rope.joints.forEach(j => { if (!j.fresh) j.bone.quaternion.multiply(j.turn).normalize(); });   // between two steps the chains stay as the last one left them
      perf.root.updateMatrixWorld(true);
    }
    perf.settle(); perf.root.updateMatrixWorld(true);
    scene.moved();
  }
  function run(name) { take(name); if (play) stand(0, true); else { scene.pose('rest', 1); scene.moved(); } S.plays = true; put(); }
  function seek(t) { S.time = t; S.plays = false; play?.rope?.reset(); stand(0, true); put(); }

  // ---- the face ----
  const face = () => (S.all ? R.faceAt(stops, (performance.now() / 1000 - S.since) % R.lengthOf(stops)) : Object.fromEntries(Object.entries(moods.find(S.id)?.shapes || {}).map(([k, v]) => [k, v * S.share])));
  function put() {
    if (!S.id && !S.all && play?.sources.base.shapes.length) return;      // the movement has a face of its own
    const now = face();
    scene.face(S.blinks ? R.blinked(now, R.blinkAt(performance.now() / 1000)) : now);
  }

  // ---- the camera ----
  /** Close to the face the camera goes with the head, or a walking character leaves the window. */
  const headAt = () => { const i = scene.figure.perf.faceSpot()?.bone; return i === undefined ? null : scene.figure.perf.bones[i].getWorldPosition(new (scene.view.scene.lib.THREE.Vector3)()); };
  function follow() {
    if (!S.near) { beside(); return; }
    if (scene.side) { S.near = false; said(); return; }                 // he has asked for a side of the whole figure
    const at = headAt(), { stage } = scene.view.scene, gone = at.clone().sub(S.headAt);
    stage.camera.position.add(gone); stage.controls.target.add(gone); S.headAt = at;
  }
  /** The camera at a side is put there for a figure that only stands: it goes to where the movement is done, and after one that has a road. */
  function beside() {
    const { stage, lib } = scene.view.scene, { camera, controls } = stage, to = new lib.THREE.Vector3(...(play ? play.way(S.time / play.long) : [0, 0, 0]));
    if (!S.shift) { S.shift = new lib.THREE.Vector3(); if (play) camera.position.sub(controls.target).multiplyScalar(ROOM).add(controls.target); }
    const gone = to.clone().sub(S.shift);
    camera.position.add(gone); controls.target.add(gone); S.shift = to;
  }
  function closer(on) {
    S.near = on;
    if (on) { moods.near(1.7); S.headAt = headAt(); } else scene.look('front');
  }

  function tick() {
    const at = performance.now() / 1000, gone = Math.min(.1, at - S.last);
    S.last = at;
    if (S.plays && play) {
      const t = S.time + gone, over = t >= play.long + (play.round ? 0 : REST);
      S.time = over ? (play.round ? t % play.long : 0) : t;
      if (over && !play.round) play.rope?.reset();
      stand(gone, over && !play.round);
      clock?.();
    }
    put(); follow();
  }

  // ---- what he does ----
  const go = name => { run(name); said(true); };
  function pick(id) {
    Object.assign(S, { id: S.id === id ? '' : id, share: 1, all: false });
    if (S.id && !S.near) closer(true);
    put(); said(true);
  }
  /** The moment of a finding: the movement is stopped there and the camera comes near to the place. */
  function visit(clip, mark) {
    if (S.clip !== clip) run(clip);
    seek(Math.min(play?.long || 0, mark.at));
    const { perf } = scene.figure, bones = perf.rig.parts.find(p => p.id === mark.part)?.bones || [], bone = perf.bones[perf.rig.limbs[mark.part]?.end ?? bones[bones.length >> 1]];
    S.near = false; beside();
    if (bone) scene.near(bone.getWorldPosition(new (scene.view.scene.lib.THREE.Vector3)()).toArray());
    said(true);
  }

  return {
    /** A figure with bones stands in the window. ``report`` — what was found when it was tried, null when it was not yet; ``sheet`` — the
     *  address of its pictures. */
    async show(key, report, sheet = '') {
      const mine = S.turn += 1, same = S.on && S.key === key && S.report === report;
      lib ||= Object.assign({}, ...await Promise.all(['alive', 'doc', 'springs', 'take'].map(m => import(`${BENCH}/${m}.mjs`))));
      stops ||= R.stopsOf(await moods.load());
      if (mine !== S.turn || !scene.figure) return;
      const other = S.fig !== scene.figure;
      if (other) { Object.assign(S, { fig: scene.figure, clip: null, id: '', all: false, near: false }); springs = null; }
      Object.assign(S, { key, report, sheet, on: true });
      scene.tick = tick; scene.placed = () => { S.shift = null; };
      if (S.clip === null) { S.last = performance.now() / 1000; const all = clips(); run((all.find(c => /walk|шаг/i.test(`${c.name} ${c.title}`)) || all[0])?.name || ''); }
      if (!same || other) said(true);
    },
    leave() { S.turn += 1; if (!S.on) return; Object.assign(S, { on: false, fig: null, near: false }); play = clock = null; scene.tick = scene.placed = null; },
    get on() { return S.on && Boolean(scene.figure); },
    get title() { return clips().find(c => c.name === S.clip)?.title.toLowerCase() || ''; },
    get hasFace() { return Boolean(scene.figure?.faces.size); },
    visit,

    /** The panel to the left: what it can do, and the faces. ``more`` — what adds another movement. */
    moves(more) {
      const all = clips(), rows = S.report?.sheet?.clips || [], wide = S.report?.sheet?.columns || 1;
      const picture = c => { const i = rows.indexOf(c.name); return el('span', { class: 'bd-move-pic', style: S.sheet && i >= 0 ? `background-image:url("${S.sheet}");background-size:${wide * 100}% ${rows.length * 100}%;background-position:${wide > 1 ? 100 / (wide - 1) : 0}% ${rows.length > 1 ? i / (rows.length - 1) * 100 : 0}%` : null }, S.sheet && i >= 0 ? null : icon('play', 18)); };
      const row = (name, title, words, pic, mood = '') => el.action({ class: 'bd-item bd-move', 'data-id': name, 'aria-pressed': String(S.clip === name), on: () => go(name) }, pic, el('span', { class: 'bd-item-words' }, el('b', {}, title), words ? el('small', {}, words) : null), mood ? el('i', { class: `bd-move-mark ${mood}`, title: 'Есть замечания' }) : null);
      return [el('div', { class: 'bd-moves' }, all.map(c => row(c.name, c.title, [`${number(c.seconds, 1)} с`, c.speed ? `${number(c.speed, 1)} м/с` : '', FROM[c.source] || ''].filter(Boolean).join(', '), picture(c), R.worstMood(c.marks))),
        row('', 'Без движения', 'как поставлен', el('span', { class: 'bd-move-pic' }, icon('pause', 18)))), more];
    },
    cards() {
      if (!this.hasFace) return [];
      if (!moods.taken(S.key)) { scene.pose('rest', 1); const made = moods.cards({ key: S.key, now: {}, on: f => f.id === S.id, pick, none: true }); if (play) stand(0); put(); return made; }
      return moods.cards({ key: S.key, now: {}, on: f => !S.all && f.id === S.id, strong: share(S.share), pick, none: true });
    },

    /** Over the window: the whole figure or its face. */
    look() { return this.hasFace ? segmented('Что видно', [['', 'Тело'], ['face', 'Лицо']], S.near ? 'face' : '', id => { closer(id === 'face'); said(); }) : null; },
    /** Under the window: the time of the movement with the moments that are worth a look, and what the face does by itself. */
    line() {
      const long = play?.long || 0, now = clips().find(c => c.name === S.clip), range = el.range({ min: 0, max: long || 1, step: .01, value: S.time, disabled: !play, 'aria-label': 'Место в движении' }), time = el('output', {}, '');
      const show = () => { const t = Math.min(S.time, long); range.value = t; range.style.setProperty('--b', `${long ? t / long * 100 : 0}%`); time.textContent = play ? `${number(t, 1)} из ${number(long, 1)} с` : 'стоит'; };
      const pause = button(S.plays ? 'Пауза' : 'Пуск', { class: 'is-small', disabled: !play, on: () => { S.plays = !S.plays; said(); } }, S.plays ? 'pause' : 'play');
      range.addEventListener('input', () => { const was = S.plays; seek(Number(range.value)); show(); if (was) said(); });
      clock = show; show();
      const marks = play ? (now?.marks || []).map(m => el.action({ class: `bd-line-mark ${R.markMood(m)}`, style: `left:${Math.min(1, m.at / long) * 100}%`, title: m.title, 'aria-label': `${m.title}, ${number(m.at, 1)} с`, on: () => visit(S.clip, m) })) : [];
      return el('div', { class: 'bd-line' }, el('div', { class: 'bd-line-row' }, pause, el('span', { class: 'k-slider bd-line-range' }, range, marks.length ? el('span', { class: 'bd-line-marks' }, marks) : null), time,
        this.hasFace ? chips('Лицо', [['blink', 'Моргать', 'Веки закрываются сами раз в несколько секунд'], ['all', 'Лица подряд', 'Все выражения и звуки речи одно за другим, пока он движется']], [S.blinks ? 'blink' : '', S.all ? 'all' : ''].filter(Boolean), list => {
          const all = list.includes('all'), began = all && !S.all;
          Object.assign(S, { blinks: list.includes('blink'), all, ...(began ? { id: '', since: performance.now() / 1000 } : {}) });
          if (began && !S.near) closer(true);
          put(); said(true);
        }) : null));
    },
    /** How strong the chosen face is. */
    strength() {
      const f = moods.find(S.id);
      return f ? slider(f.sound ? `Звук «${f.title}»` : f.title, { min: 0, max: 1, step: .01, value: S.share, say: share, change: v => { S.share = v; put(); } }) : null;
    },
  };
}
