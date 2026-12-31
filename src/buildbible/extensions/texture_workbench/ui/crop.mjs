// The picture a tile is cut from, with the frame over it: eight handles, moving, a new frame drawn past the old one, arrows.
// The frame is always told in pixels of the picture, however large it is shown.
import { el, setChildren } from '/static/kit/kit.mjs';
import { clamp, dragged } from './rules.mjs';

const HANDLES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];
const EDGE = 26;  // room round the picture for the handles that stand on its border
const STEPS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

/** ``start()`` before a change, ``change(frame)`` at every move, ``finish()`` after it. ``show(picture, frame)``: a canvas or an image. */
export function cropEditor({ start, change, finish }) {
  const frame = el('div', { class: 'tx-frame', tabindex: 0, role: 'group', 'aria-label': 'Рамка куска: стрелки двигают на пиксель, с Shift — на десять' }, HANDLES.map(h => el('i', { class: `is-${h}`, 'data-side': h })), el('span', { class: 'tx-frame-name' }, 'Кусок для плитки'));
  const page = el('div', { class: 'tx-crop-page' }), node = el('div', { class: 'tx-crop' }, page);
  let size = null, crop = null, drag = null, zoom = 1;

  const point = ev => { const r = page.getBoundingClientRect(); return { x: clamp(Math.round((ev.clientX - r.left) / r.width * size.width), 0, size.width), y: clamp(Math.round((ev.clientY - r.top) / r.height * size.height), 0, size.height) }; };
  /** A frame round the whole picture has nowhere to go: drawing over it makes a new one. */
  const whole = () => crop.crop_width === size.width && crop.crop_height === size.height;
  function place() {
    if (!crop) return;
    const pc = (v, of) => `${v / of * 100}%`;
    Object.assign(frame.style, { left: pc(crop.x, size.width), top: pc(crop.y, size.height), width: pc(crop.crop_width, size.width), height: pc(crop.crop_height, size.height) });
    frame.classList.toggle('is-whole', whole()); frame.classList.toggle('is-low', crop.y + crop.crop_height > size.height * 0.88);
  }
  function fit() {
    if (!size || !node.clientWidth) return;
    const k = Math.min((node.clientWidth - EDGE) / size.width, (node.clientHeight - EDGE) / size.height) * zoom;
    page.style.width = `${size.width * k}px`; page.style.height = `${size.height * k}px`;
  }
  page.addEventListener('pointerdown', ev => {
    if (!size || ev.button !== 0) return;
    ev.preventDefault(); frame.focus({ preventScroll: true });
    drag = { from: point(ev), crop: { ...crop }, kind: ev.target.dataset?.side || (frame.contains(ev.target) && !whole() ? 'move' : 'new'), begun: false };
    page.setPointerCapture(ev.pointerId);
  });
  page.addEventListener('pointermove', ev => {
    if (!drag) return;
    const now = point(ev);
    if (!drag.begun) { if (Math.abs(now.x - drag.from.x) + Math.abs(now.y - drag.from.y) < 2) return; drag.begun = true; start(); }  // a press alone draws no new frame
    crop = dragged(drag.crop, drag.kind, drag.from, now, size); place(); change({ ...crop });
  });
  const end = () => { if (drag?.begun) finish(); drag = null; };
  page.addEventListener('pointerup', end); page.addEventListener('pointercancel', end);
  frame.addEventListener('keydown', ev => {
    const way = STEPS[ev.key];
    if (!way || !size) return;
    ev.preventDefault();
    const k = ev.shiftKey ? 10 : 1;
    start(ev.repeat); crop = dragged(crop, 'move', { x: 0, y: 0 }, { x: way[0] * k, y: way[1] * k }, size); place(); change({ ...crop }); finish();
  });
  new ResizeObserver(fit).observe(node);

  return {
    node,
    show(picture, frame_) { size = { width: picture.width, height: picture.height }; crop = { ...frame_ }; setChildren(page, picture, frame); fit(); place(); },
    set(frame_) { crop = { ...frame_ }; place(); },
    zoom(k) { zoom = k; fit(); node.classList.toggle('is-zoomed', k > 1); if (size) { const w = page.clientWidth, h = page.clientHeight; node.scrollLeft = (crop.x + crop.crop_width / 2) / size.width * w - node.clientWidth / 2; node.scrollTop = (crop.y + crop.crop_height / 2) / size.height * h - node.clientHeight / 2; } },
  };
}
