// Pictures of the face of a character with one shape on at a time, for the reader that reads the face of a video. It
// answers how far each shape moves the brows and the mouth in its own eyes, and the strengths are found by that
// (`facefit.mjs`): what the reader sees less than there is, it sees less on both sides, and the errors go out.
import { atFace, studio } from './sheet.mjs';
import { FREE, GIVEN } from './facefit.mjs';

export const CELL = 512;
// a shape is shown so strong that the reader surely notices it and the face does not fall apart yet
const STRENGTH = { browDown: 1.5, browOuterUp: 1.5, noseSneer: 1.5, mouthUpperUp: 1.5, mouthLowerDown: 1.5, mouthStretch: 1.5, mouthFrown: 1.5, jawOpen: 0.5 };
const stem = c => c.replace(/(Left|Right)$/, '');

/** The pictures to take: a shape of the left and one of the right side are shown together, a face stays even. */
export function poses(has) {
  const list = [];
  for (const c of [...FREE, ...GIVEN]) {
    const name = stem(c), v = STRENGTH[name] || 1;
    if (c.endsWith('Right') || !has(c)) continue;
    list.push({ name: c, v, shapes: c === name ? { [c]: v } : { [c]: v, [`${name}Right`]: v } });
  }
  return list;
}

/** @param figure {root, height, front, size, at(), show(strengths)} @param look how it is taken: the side of a square, how much there
 *  is around the face (the reader needs some air, a person looks at the face itself), what is behind it @returns canvas: the calm face first, then `list`, in squares */
export function faceCards(T, figure, list, { cell = CELL, share = 1.5, ground = '' } = {}) {
  const across = Math.ceil(Math.sqrt(list.length + 1)), canvas = document.createElement('canvas');
  canvas.width = across * cell; canvas.height = Math.ceil((list.length + 1) / across) * cell;
  const g = canvas.getContext('2d'), room = studio(T, figure.root, cell, cell), camera = new T.PerspectiveCamera(24, 1, figure.height * 0.01, figure.height * 20);
  if (ground) room.scene.background.set(ground);
  try {
    const front = figure.front.clone().setY(0).normalize();
    [{}, ...list.map(p => p.shapes)].forEach((shapes, n) => {
      figure.show(shapes);
      atFace(T, camera, room.key, figure.at(), figure.size, front, figure.height, share);
      room.renderer.render(room.scene, camera);
      g.drawImage(room.renderer.domElement, n % across * cell, Math.floor(n / across) * cell);
    });
  } finally { room.done(); }
  return canvas;
}

/** The answer of the reader as `fitFace` wants it: every shape at its full strength, each side by itself.
 *  Null when it does not see the face of this character. */
export function seenShapes(answer, list) {
  const change = new Map();
  for (const { name, v } of list) {
    const row = answer.change[name];
    if (!row) continue;
    const all = Object.fromEntries(answer.names.map((m, i) => [m, row[i] / v]));
    if (stem(name) === name) { change.set(name, all); continue; }
    // what belongs to one side stays with it, what both sides do together is halved
    for (const [side, other] of [['l', 'r'], ['r', 'l']]) change.set(stem(name) + (side === 'l' ? 'Left' : 'Right'), Object.fromEntries(Object.entries(all).map(([m, x]) => [m, m.endsWith(`_${side}`) ? x : m.endsWith(`_${other}`) ? 0 : x / 2])));
  }
  return ['browDownLeft', 'mouthFrownLeft', 'jawOpen'].every(c => change.has(c)) ? { change, rest: Object.fromEntries(answer.names.map((m, i) => [m, answer.rest[i]])) } : null;
}
