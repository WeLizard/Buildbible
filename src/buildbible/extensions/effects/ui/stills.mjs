// Small pictures that take time to draw and are always the same: kept in this browser, so that the next time the whole shelf is there at once.
const SHELF = 'bb-effect-stills', DELAY = 800, drawn = new Map();   // id → what can be drawn on a canvas
let shelf = null, writing = 0;
function shelved() {
  if (shelf) return shelf;
  try { shelf = JSON.parse(localStorage.getItem(SHELF)) || {}; } catch { shelf = {}; }
  return shelf;
}
/** A short mark of what a picture is made of: another one means it has to be drawn anew. */
export function markOf(made) { let h = 7; for (const c of JSON.stringify(made)) h = (Math.imul(h, 31) + c.charCodeAt(0)) | 0; return String(h); }
/** Puts the kept picture on the canvas. → whether there was one. */
export async function recall(id, mark, canvas) {
  if (!drawn.has(id)) {
    const was = shelved()[id];
    if (was?.mark !== mark) return false;
    try { const image = new Image(); image.src = was.picture; await image.decode(); if (!drawn.has(id)) drawn.set(id, image); } catch { return false; }
  }
  canvas.getContext('2d').drawImage(drawn.get(id), 0, 0, canvas.width, canvas.height); canvas.dataset.preview = 'ready';
  return true;
}
export function keep(id, mark, canvas) {
  const copy = Object.assign(document.createElement('canvas'), { width: canvas.width, height: canvas.height }); copy.getContext('2d').drawImage(canvas, 0, 0); drawn.set(id, copy);
  shelved()[id] = { mark, picture: copy.toDataURL('image/webp', 0.86) };
  clearTimeout(writing); writing = setTimeout(() => { try { localStorage.setItem(SHELF, JSON.stringify(shelf)); } catch { /* no room for it: they are drawn anew the next time */ } }, DELAY);
}
