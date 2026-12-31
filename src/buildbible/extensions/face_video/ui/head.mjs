// The head on the right: a character of the project plays the track that is made on the left. How strong the shapes of its face must go to
// look like the face of the video is found by the animator (motion_studio/ui/bench): what is seen here is what will be seen there.
import { besideOf, button, el, icon, redraw, relabel, setChildren, windowOf } from '/static/kit/kit.mjs';
import { modelView } from '/static/kit/model.mjs';
import { newDoc } from '/api/workbench/ui/motion-studio/bench/doc.mjs';
import { CELL, faceCards, poses, seenShapes } from '/api/workbench/ui/motion-studio/bench/facecards.mjs';
import { Performer } from '/api/workbench/ui/motion-studio/bench/performer.mjs';
import { extOf, headsOf, playsWords } from './rules.mjs';

const REFIT = 120, AGAIN = 2500, NOBODY = 'В проекте нет персонажа с формами лица: нужны хотя бы десять из 52 общих (ARKit). Дорожку всё равно можно прочитать, поправить и сохранить.';
const keyOf = f => `${f.root}:${f.path}`;

/** ``save`` — the place of the button of the page in the head of the panel. */
export function headOf(project, save) {
  const place = `bb-face-head:${project.id}`, H = { faces: null, later: false, problem: '', now: null, perf: null, track: null, doc: null, sources: {}, t: 0, dirty: false, seen: new Map(), turn: 0, guess: false };
  const view = modelView({ empty: 'Ищу персонажей с мимикой…' }), who = button('', { class: 'is-small fv-who', title: 'Выбрать персонажа', hidden: true, on: choose }, 'face'), plays = el('p', { class: 'fv-plays', hidden: true });
  view.over.append(plays);
  const node = el('section', { class: 'k-panel fv-head', 'aria-label': 'Лицо персонажа' }, el.panelHead(el('h2', {}, '3D-голова'), who, save), el('div', { class: 'fv-head-body' }, view.node));
  let window_ = null, waits = 0;

  // ---- who plays ----
  async function load() {
    try {
      const told = await project.act('face', 'heads');
      Object.assign(H, { faces: told.faces, later: told.later, problem: '' });
      if (told.later) { clearTimeout(waits); waits = setTimeout(load, AGAIN); }
    } catch (e) { H.problem = `Персонажи не прочитались: ${e.message}`; H.faces ||= []; H.later = false; }
    window_?.paint();
    const same = H.now && H.faces.find(f => keyOf(f) === keyOf(H.now));
    if (same) { H.now = same; relabel(who, same.name, 'face'); }   // whose the file is has been read by now
    if (H.now && (!H.guess || H.later)) return;
    let last = '';
    try { last = localStorage.getItem(place) || ''; } catch (e) { /* the first of the list then */ }
    const known = H.faces.find(f => keyOf(f) === last), first = known || (H.later && last ? null : H.faces[0]);
    H.guess = H.later && !known;   // while the models are read the list has not its order yet: its first one stands until the whole list comes
    if (first && !(H.now && keyOf(first) === keyOf(H.now))) open(first); else if (!first && !H.later) view.clear(H.problem || NOBODY);
  }
  async function open(face) {
    const mine = H.turn += 1;
    Object.assign(H, { now: face, perf: null });
    who.hidden = false; relabel(who, face.name, 'face'); plays.hidden = true;
    const url = path => project.url(face.root, path, `&v=${Math.round(face.time || 0)}`), got = await view.show({ url: url(face.path), ext: extOf(face.path), resource: besideOf(face.path, url) });
    if (mine !== H.turn || !got || !view.scene) return;
    const { stage, lib } = view.scene;
    H.perf = new Performer(lib.THREE, stage.slots[0].model);
    if (H.seen.has(keyOf(face))) H.perf.setSeenFace(H.seen.get(keyOf(face)));
    stage.beforeDraw = pose;
    aim(stage); wear(); paintPlays();
    got.dressed.then(() => { if (mine === H.turn) study(lib.THREE, face); }, () => {});
  }
  /** The camera stands before the face, whichever way the model looks and however high its hair goes. */
  function aim(stage) {
    const { perf } = H, spot = perf.faceSpot(), front = perf.front.clone().setY(0).normalize();
    if (!spot) return;
    const at = perf.bones[spot.bone].localToWorld(spot.at.clone()), far = spot.size * .92 / Math.tan(stage.camera.fov * Math.PI / 360), side = front.clone().set(front.z, 0, -front.x);
    stage.figureFront = Math.atan2(front.x, front.z);
    stage.camera.position.copy(at).addScaledVector(front, far).addScaledVector(side, far * .16); stage.camera.position.y += far * .05;
    stage.controls.target.copy(at); stage.controls.update();
    stage.home = { position: stage.camera.position.clone(), target: at };
  }
  function paintPlays() {
    const words = H.perf && H.track ? playsWords(H.perf.canPlay(H.track), H.track.channels.length) : null;
    plays.hidden = !words;
    if (words) { plays.dataset.tone = words[1]; plays.title = words[2]; setChildren(plays, icon(words[1] === 'ok' ? 'tick' : 'warn', 15), words[0]); }
  }

  // ---- the play ----
  function pose() {
    if (!H.dirty || !H.perf || !H.doc) return;
    H.dirty = false; H.perf.pose(H.t, H.doc, H.sources);
  }
  /** The track goes on the face: the whole of it, from its first frame, with the turn of the head. */
  function wear() {
    if (H.track) H.doc = newDoc({ face: { src: { root: '', path: '' }, at: 0, from: 0, len: H.track.n / H.track.fps + 1, fadeIn: 0, fadeOut: 0, head: 1 } });
    H.sources = { face: H.track }; H.dirty = Boolean(H.track);
    if (!H.track && H.perf) H.perf.showShapes({});
  }
  let fit = 0;

  /** The reader of the video looks at this face too: what it sees less than there is, it sees less on both. Without its answer the surface of the face is measured. */
  async function study(THREE, face) {
    const { perf } = H, spot = perf?.faceSpot(), key = keyOf(face);
    if (!spot || !H.track?.moves || H.seen.has(key)) return;
    H.seen.set(key, null);
    const list = poses(c => perf.canPlay({ channels: [c] })), at = () => perf.bones[spot.bone].localToWorld(spot.at.clone());
    try {
      const sheet = faceCards(THREE, { root: view.scene.stage.slots[0].model, height: perf.height, front: perf.front, size: spot.size, at, show: s => perf.showShapes(s) }, list);
      H.dirty = true;
      const seen = seenShapes(await project.act('motion-studio', 'face_cards', { sheet: sheet.toDataURL('image/jpeg', .92), cell: CELL, names: list.map(p => p.name), character: `${face.root}:${face.path}` }), list);
      H.seen.set(key, seen);
      if (seen && perf === H.perf) { perf.setSeenFace(seen); H.dirty = true; }
    } catch (e) { console.info(`Лицо персонажа измерено по поверхности: ${e.message || e}`); }
  }

  // ---- the window that chooses ----
  function choose() {
    const search = el.search({ class: 'k-input', placeholder: 'Имя или папка', 'aria-label': 'Найти персонажа', on: { input: () => paint() } }), list = el('div', { class: 'fv-heads' }), said = el.note({ role: 'status' });
    const dialog = windowOf('Кто сыграет', [search, list, said], { class: 'fv-choose', shut: () => { window_ = null; who.focus(); } });
    function paint() {
      const found = headsOf(H.faces || [], search.value);
      redraw(list, () => setChildren(list, found.map(f => el.action({ class: 'fv-face', 'data-id': keyOf(f), title: f.path, 'aria-pressed': String(H.now && keyOf(H.now) === keyOf(f)), on: () => { try { localStorage.setItem(place, keyOf(f)); } catch (e) { /* the first of the list next time */ } H.guess = false; dialog.close(); if (!H.now || keyOf(H.now) !== keyOf(f)) open(f); } },
        el('span', { class: 'fv-face-pic' }, f.has ? el('img', { src: project.url('companion', `models/pictures/${f.pic}`), alt: '', loading: 'lazy' }) : icon('face', 34)), el('b', {}, f.name), el('small', {}, `Форм лица: ${Math.min(f.face, 52)}`)))));
      said.textContent = H.problem || (H.later ? 'Читаю модели проекта…' : found.length ? '' : (H.faces || []).length ? 'С таким именем никого нет.' : NOBODY); said.hidden = !said.textContent;
    }
    window_ = { paint }; paint(); search.focus();
  }

  return {
    node, load,
    /** The track that is played, or null. ``anew``: another one, not the same with other changes. */
    set(track, anew = false) {
      const first = !H.track; H.track = track;
      clearTimeout(fit);
      if (anew || first || !track) { wear(); paintPlays(); if (track && H.perf && view.scene) study(view.scene.lib.THREE, H.now); } else fit = setTimeout(wear, REFIT);
    },
    at(t) { H.t = t; H.dirty = Boolean(H.track); },
  };
}
