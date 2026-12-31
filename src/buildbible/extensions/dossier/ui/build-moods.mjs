// The ready faces of a figure on the page of a build: their list, small pictures taken on this very face, and the camera before it.
// The stage of the face (build-face.mjs) and the stage where the character moves (build-test.mjs) show them alike.
import { el, icon } from '/static/kit/kit.mjs';
import * as R from './build-rules.mjs';
import { BENCH } from './build-scene.mjs';

export const share = v => `${Math.round(v * 100)} %`;

/** ``points()`` — where the parts of the face were found ``[{id, at}]``; without them the camera looks where the shapes of the face are. */
export function moodsDesk(scene, points = () => []) {
  const shots = new Map();
  let lang = null, list = [];

  /** Where the camera stands before the middle of the face, near enough for the eyes and the mouth; ``wide`` — how much more it takes in. */
  function before(wide = 1) {
    const { stage, lib } = scene.view.scene, T = lib.THREE, at = Object.fromEntries(points().map(p => [p.id, new T.Vector3(...p.at)])), spot = at.chin ? null : scene.figure.perf.faceSpot();
    if (!at.chin && !spot) return stage.seenFrom('head', 1);
    const target = at.chin ? new T.Vector3().add(at.eye_l_in).add(at.eye_r_in).multiplyScalar(.5).lerp(at.chin, .3) : scene.figure.perf.bones[spot.bone].localToWorld(spot.at.clone());
    const tall = at.chin ? Math.max(at.brow_l_mid.distanceTo(at.chin) * 1.3, at.eye_l_out.distanceTo(at.eye_r_out) * 1.05) * wide : spot.size * 1.9 * wide;
    return { target, position: target.clone().addScaledVector(lib.frontOf(stage.slots[0].model).setY(.05).normalize(), tall / 2 / Math.tan(stage.camera.fov * Math.PI / 360)) };
  }

  return {
    before,
    async load() {
      lang ||= await import(`${BENCH}/facelang.mjs`);
      if (!list.length) list = [...R.MOODS.map(id => lang.FEELINGS.find(f => f.id === id)), ...R.SOUNDS.map(([id, letter]) => ({ id: `v-${id}`, title: letter, sound: true, shapes: lang.VISEMES.find(v => v.id === id).shapes }))];
      return lang;
    },
    get list() { return list; },
    /** The pictures of this figure are here already: it need not be stood still for them. */
    taken: key => shots.has(key),
    find: id => list.find(f => f.id === id) || null,
    /** The camera of the window comes to the face. */
    near(wide) {
      const seen = before(wide), { stage } = scene.view.scene;
      stage.setTurntable(false); stage.camera.position.copy(seen.position); stage.controls.target.copy(seen.target); stage.controls.update(); scene.free();
    },
    /** The faces as pictures to press: ``key`` — the figure they were taken of, ``now`` — the face it wears, ``on(face)`` — is it pressed,
     *  ``strong`` — what is written in the corner of that one, ``none`` — the first picture takes any face off. */
    cards({ key, now, on, strong = '', pick, none = false }) {
      if (!shots.has(key)) shots.set(key, scene.faces(list.map(f => f.shapes), before(), 112, 96, now));
      const seen = shots.get(key), some = list.some(on), card = (f, i) => el.action({ class: 'bd-face', 'data-id': f.id, 'aria-pressed': String(on(f)), on: () => pick(f.id) }, seen[i] ? el('img', { src: seen[i], alt: '' }) : icon('face', 26), el('b', {}, f.title), on(f) && strong ? el('small', {}, strong) : null);
      const all = list.map(card), bare = none ? [el.action({ class: 'bd-face is-none', 'data-id': '', 'aria-pressed': String(!some), on: () => pick('') }, el('span', {}, icon('close', 22)), el('b', {}, 'Без выражения'))] : [];
      return [['Готовые эмоции', [...bare, ...all.filter((_, i) => !list[i].sound)]], ['Звуки речи', all.filter((_, i) => list[i].sound), 'is-sounds']].map(([words, items, look = '']) => [words, el('div', { class: `bd-faces ${look}`.trim() }, items)]);
    },
  };
}
