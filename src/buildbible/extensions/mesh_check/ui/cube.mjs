// The sides of the model as a small cube in the corner of its window: it turns with the camera, and a press on a side brings the camera there.
import { el } from '/static/kit/kit.mjs';

export const SIDES = [['front', 'Спереди'], ['side', 'Справа'], ['back', 'Сзади'], ['left', 'Слева'], ['top', 'Сверху'], ['under', 'Снизу']];
const PLACES = { front: '', side: 'rotateY(90deg)', back: 'rotateY(180deg)', left: 'rotateY(-90deg)', top: 'rotateX(90deg)', under: 'rotateX(-90deg)' };

export function cubeOf(look) {
  const body = el('div', { class: 'ms-cube-body' }, SIDES.map(([side, words]) => el.action({ tabindex: '-1', class: 'ms-cube-side', 'data-side': side, title: `Посмотреть ${words.toLowerCase()}`, style: `transform:${PLACES[side]} translateZ(var(--half))`, on: () => look(side) }, words)));
  const node = el('div', { class: 'ms-cube', 'aria-hidden': 'true' }, body);
  let was = '';
  return { node,
    /** ``turn`` — how far the front of the model is turned from the axis of the scene, radians. */
    frame(camera, turn) {
      // the turn of the camera, seen from the model's own front; on the screen the vertical goes down, so its signs change
      const m = camera.matrixWorldInverse.elements, c = Math.cos(turn), s = Math.sin(turn), row = i => [m[i] * c - m[8 + i] * s, m[4 + i], m[i] * s + m[8 + i] * c], [x, y, z] = [row(0), row(1), row(2)];
      const now = `matrix3d(${[x[0], -y[0], z[0], 0, -x[1], y[1], -z[1], 0, x[2], -y[2], z[2], 0, 0, 0, 0, 1].map(v => v.toFixed(4)).join(',')})`;
      if (now !== was) body.style.transform = was = now;
    } };
}
