// What is drawn over a picture in the snapshot window (screenshot.js). Places are pixels of the picture as it was taken, the
// same shapes the helper of the PC sends (snip/render.py). One painter draws the screen and the file that goes to the project.
const RED = '#e53935', MARKER = 'rgba(255, 214, 0, .4)', COVER = '#2b3942', TEXT = 22, LINE = 4;

export const TOOLS = [
  ['rect', 'Рамка', 'Обвести место'], ['arrow', 'Стрелка', 'Показать стрелкой'], ['marker', 'Маркер', 'Выделить полупрозрачным'],
  ['text', 'Подпись', 'Поставить слова на картинку'], ['blur', 'Закрасить', 'Спрятать личное: закрашенное в проект не попадёт'],
  ['crop', 'Обрезать', 'Оставить только обведённое'],
];
const AREA = ['rect', 'marker', 'blur', 'crop'];

const font = k => `600 ${TEXT * k}px "Segoe UI", system-ui, sans-serif`;

function arrow(ctx, { x1, y1, x2, y2 }, k) {
  const angle = Math.atan2(y2 - y1, x2 - x1), size = 18 * k, spread = 26 * Math.PI / 180;
  const wing = turn => [x2 - size * Math.cos(angle + turn), y2 - size * Math.sin(angle + turn)];
  ctx.beginPath();
  ctx.moveTo(x1, y1);
  ctx.lineTo(x2 - size * .7 * Math.cos(angle), y2 - size * .7 * Math.sin(angle)); // the line ends inside the head, not at its point
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(x2, y2);
  ctx.lineTo(...wing(-spread));
  ctx.lineTo(...wing(spread));
  ctx.fill();
}

/** The plate the words stand on; the font of ``ctx`` is set already. */
function plate(ctx, { x, y, text }, k) {
  const pad = 5 * k;
  return { x: x - pad, y: y - pad, w: ctx.measureText(text).width + pad * 2, h: TEXT * k * 1.25 + pad * 2 };
}

function words(ctx, s, k) {
  const { x, y, w, h } = plate(ctx, s, k);
  ctx.fillStyle = 'rgba(255, 255, 255, .94)';
  ctx.fillRect(x, y, w, h);
  ctx.lineWidth = 2 * k;
  ctx.strokeRect(x, y, w, h);
  ctx.fillStyle = RED;
  ctx.fillText(s.text, s.x, s.y + TEXT * k * .1);
}

const apart = (a, b) => a.x >= b.x + b.w || b.x >= a.x + a.w || a.y >= b.y + b.h || b.y >= a.y + a.h;
const inside = (a, b) => a.x >= b.x && a.y >= b.y && a.x + a.w <= b.x + b.w && a.y + a.h <= b.y + b.h;

function paint(ctx, shapes, k) {
  for (const s of shapes) {
    Object.assign(ctx, { strokeStyle: RED, fillStyle: RED, lineWidth: LINE * k, lineJoin: 'round', lineCap: 'round', font: font(k), textBaseline: 'top' });
    if (s.type === 'rect') ctx.strokeRect(s.x, s.y, s.w, s.h);
    else if (s.type === 'marker') { ctx.fillStyle = MARKER; ctx.fillRect(s.x, s.y, s.w, s.h); }
    else if (s.type === 'blur') { ctx.fillStyle = COVER; ctx.fillRect(s.x, s.y, s.w, s.h); }
    else if (s.type === 'arrow') arrow(ctx, s, k);
    else if (s.type === 'text') words(ctx, s, k);
  }
}

/** The picture with marks on it. ``stage`` holds the canvas; ``changed`` is told of every mark, ``ask(at, done)`` asks for words. */
export function board(stage, { changed, ask }) {
  const canvas = document.createElement('canvas');
  canvas.className = 'shot-canvas';
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', 'Картинка. Пометки ставятся мышью или пальцем');
  // ``about`` — what the window knows of this picture; ``before`` — the picture with marks that another one has replaced: it comes back with «Отменить»
  let picture = null, about = null, steps = [], before = null, tool = 'rect', from = null, now = null;

  const cut = list => list.reduce((area, s) => (s.type === 'crop' ? s : area), { x: 0, y: 0, w: picture.width, h: picture.height });
  const marks = list => list.filter(s => s.type !== 'crop');
  const weight = () => Math.max(1, Math.max(picture.width, picture.height) / 1500);

  /** ``only`` — the kinds of marks to put on it. */
  function render(target, list, area, only) {
    target.width = Math.round(area.w);
    target.height = Math.round(area.h);
    const ctx = target.getContext('2d');
    ctx.translate(-area.x, -area.y);
    ctx.drawImage(picture, 0, 0);
    paint(ctx, marks(list).filter(s => !only || only.includes(s.type)), weight());
    return ctx;
  }

  function draw() {
    if (!picture) return;
    const ctx = render(canvas, [...steps, ...(now && now.type !== 'crop' ? [now] : [])], cut(steps));
    if (now && now.type === 'crop') { // what goes away is darkened while the frame is drawn
      const all = cut(steps);
      ctx.fillStyle = 'rgba(4, 10, 16, .6)';
      ctx.beginPath();
      ctx.rect(all.x, all.y, all.w, all.h);
      ctx.rect(now.x, now.y, now.w, now.h);
      ctx.fill('evenodd');
    }
  }

  function place(event) {
    const box = canvas.getBoundingClientRect(), area = cut(steps);
    const within = (v, low, size) => Math.min(low + size, Math.max(low, v));
    return { x: within(area.x + (event.clientX - box.left) * area.w / box.width, area.x, area.w),
      y: within(area.y + (event.clientY - box.top) * area.h / box.height, area.y, area.h) };
  }

  function shape(a, b) {
    if (tool === 'arrow') return { type: 'arrow', x1: a.x, y1: a.y, x2: b.x, y2: b.y };
    if (AREA.includes(tool)) return { type: tool, x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) };
    return null;
  }

  function add(step) { steps.push(step); draw(); changed(); }

  canvas.addEventListener('pointerdown', e => {
    if (e.button || !picture || from) return;
    e.preventDefault();
    canvas.setPointerCapture(e.pointerId);
    from = { ...place(e), left: e.clientX, top: e.clientY };
  });
  canvas.addEventListener('pointermove', e => {
    if (!from || !canvas.hasPointerCapture(e.pointerId)) return;
    now = shape(from, place(e));
    draw();
  });
  canvas.addEventListener('pointerup', e => {
    if (!from) return;
    const start = from, far = Math.hypot(e.clientX - from.left, e.clientY - from.top);
    const made = shape(from, place(e));
    from = now = null;
    if (tool === 'text') {
      ask({ left: start.left, top: start.top }, text => { if (text.trim()) add({ type: 'text', x: start.x, y: start.y, text: text.trim().slice(0, 300) }); });
    } else if (far >= 6 && (tool === 'arrow' || (made.w >= 2 && made.h >= 2))) { add(made); return; }
    draw();
  });
  canvas.addEventListener('pointercancel', () => { from = now = null; draw(); });

  /** The marks as data. Words that were painted over later or cut off are gone from the picture: they do not go in the data either. */
  function told(area) {
    const k = weight(), ctx = document.createElement('canvas').getContext('2d');
    ctx.font = font(k);
    const boxOf = s => (s.type === 'text' ? plate(ctx, s, k)
      : s.type === 'arrow' ? { x: Math.min(s.x1, s.x2), y: Math.min(s.y1, s.y2), w: Math.abs(s.x1 - s.x2), h: Math.abs(s.y1 - s.y2) } : s);
    const cropped = steps.some(s => s.type === 'crop');
    return steps.filter((s, i) => {
      if (s.type === 'crop') return false;
      const box = boxOf(s);
      if (cropped && apart(box, area)) return false;
      return s.type !== 'text' || !(cropped && !inside(box, area)) && !steps.slice(i + 1).some(later => later.type === 'blur' && !apart(box, later));
    });
  }

  const file = target => new Promise((done, fail) => target.toBlob(b => (b ? done(b) : fail(new Error('Картинка не сохранилась'))), 'image/png'));

  return {
    show(source, kept) {
      if (steps.length) before = { picture, about, steps };
      picture = source; about = kept; steps = []; from = now = null;
      stage.replaceChildren(canvas); draw(); changed();
    },
    has: () => Boolean(picture),
    about: () => about,
    marked: () => steps.length,
    /** Is there something «Отменить» takes back. */
    undoes: () => Boolean(steps.length || before),
    pick(id) { tool = id; canvas.dataset.tool = id; },
    undo() {
      if (!steps.pop() && before) { ({ picture, about, steps } = before); before = null; }
      if (picture) { draw(); changed(); }
    },
    size: () => { const area = cut(steps); return { w: Math.round(area.w), h: Math.round(area.h) }; },
    /** The files for the project: as taken (what was painted over is gone from here too), with the marks, and the marks as data. */
    async result() {
      const area = cut(steps), drawn = marks(steps), data = told(area), plain = document.createElement('canvas');
      render(plain, steps, area, ['blur']);
      const original = await file(plain);
      let preview = null;
      if (drawn.some(s => s.type !== 'blur')) { render(plain, steps, area); preview = await file(plain); }
      const dx = Math.round(area.x), dy = Math.round(area.y), move = { x: -dx, x1: -dx, x2: -dx, y: -dy, y1: -dy, y2: -dy };
      return { original, preview, shapes: data.map(s => Object.fromEntries(Object.entries(s).map(([k, v]) => [k, typeof v === 'number' ? Math.round(v + (move[k] || 0)) : v]))) };
    },
  };
}
