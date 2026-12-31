// The sheet of the plan: a dark board with metre rulers at its sides, moved and brought nearer by the mouse, two fingers or the keys.
// The mode that is open draws on it and is told where the hand is, in metres.
import { el } from '/static/kit/kit.mjs';
import { clamp, round } from './geometry.mjs';

const STEPS = [.1, .2, .5, 1, 2, 5, 10, 20, 50, 100, 200, 500];
export const TOP = 22, LEFT = 38;   // the rulers
export const INK = { board: '#0f1920', ruler: '#121f27', fine: 'rgba(120, 156, 172, .10)', major: 'rgba(120, 156, 172, .24)', words: '#8fa6b2',
  choice: '#4fd6e6', edit: '#ffb454', move: '#6fa8f5', add: '#57d490', remove: '#ff7d6b', label: 'rgba(12, 20, 26, .88)', paper: '#e8f0f4' };

/** ``paint(g, sheet)`` draws the plan; ``on``: down(place, ev) — true: the hand has taken something and ``drag``, ``up`` follow; hover, twice, key, wheel.
 *  ``inset()`` — how much of the top and of the bottom is under the panels that lie over the sheet: a plan shown whole keeps out of there. */
export function makeSheet({ label, paint, on, inset = () => [0, 0] }) {
  const canvas = el('canvas', { class: 'wp-canvas', tabindex: '0', 'aria-label': label });
  const view = { cx: 0, cz: 0, s: 8, whole: 8 }, fingers = new Map();
  let asked = 0, pan = null, taken = false, want = null, pinch = null, full = null;   // full - how the plan was shown whole, until the person moves it

  const sheet = {
    canvas, view, grid: true,
    get w() { return canvas.clientWidth; }, get h() { return canvas.clientHeight; },
    toScreen: (x, z) => [(x - view.cx) * view.s + (sheet.w + LEFT) / 2, (view.cz - z) * view.s + (sheet.h + TOP) / 2],
    toWorld: (px, py) => [(px - (sheet.w + LEFT) / 2) / view.s + view.cx, view.cz - (py - (sheet.h + TOP) / 2) / view.s],
    /** The second press of a double click lands where the first did: it ends a line and is no point of it. */
    again: (points, p) => { const last = points.at(-1); if (!last) return false; const [px, py] = sheet.toScreen(...last), [qx, qy] = sheet.toScreen(...p); return Math.hypot(px - qx, py - qy) < 5; },
    draw() { if (!asked) asked = requestAnimationFrame(() => { asked = 0; render(); }); },
    /** The box [x0, z0, x1, z1] is seen whole; ``whole`` — it is all there is: this is 100 %; ``least`` — it is not shown smaller than that. */
    show(box, { whole = false, most = 220, least = .2, edge = 34 } = {}) {
      want = { box, whole, most, least, edge };   // the panels over the sheet may be drawn in this very frame: the scale is found when they are there
      sheet.draw();
    },
    /** How far the person has gone from the plan shown whole, in metres. */
    get shift() { return full ? Math.hypot(view.cx - full.cx, view.cz - full.cz) : 0; },
    zoom(times, px = (sheet.w + LEFT) / 2, py = (sheet.h + TOP) / 2) {
      const [x, z] = sheet.toWorld(px, py);
      view.s = clamp(view.s * times, view.whole / 4, 900);
      const [nx, nz] = sheet.toWorld(px, py);
      view.cx += x - nx; view.cz += z - nz;
      sheet.draw();
    },
    path(g, points, close = true) {
      g.beginPath();
      points.forEach(([x, z], i) => { const [px, py] = sheet.toScreen(x, z); if (i) g.lineTo(px, py); else g.moveTo(px, py); });
      if (close) g.closePath();
    },
    /** A ribbon of a width in metres along the points. */
    band(g, points, width) { g.lineWidth = Math.max(2, width * view.s); g.lineJoin = 'round'; g.lineCap = 'butt'; sheet.path(g, points, false); g.stroke(); },
    /** Words on a dark plate, their middle at the point of the screen. */
    tag(g, px, py, words, { ink = INK.paper, size = 12, back = INK.label, line = '' } = {}) {
      g.font = `${size}px ${font()}`; g.textBaseline = 'middle'; g.textAlign = 'center';
      const w = g.measureText(words).width + 12, h = size + 8;
      g.fillStyle = back; g.beginPath(); g.roundRect(px - w / 2, py - h / 2, w, h, 4); g.fill();
      if (line) { g.strokeStyle = line; g.lineWidth = 1; g.stroke(); }
      g.fillStyle = ink; g.fillText(words, px, py + .5); g.textAlign = 'start';
      return [px - w / 2, py - h / 2, px + w / 2, py + h / 2];
    },
  };
  let face = '';
  const font = () => (face ||= getComputedStyle(document.body).fontFamily);

  function settle() {
    const { box: [x0, z0, x1, z1], whole, most, least = .2, edge } = want, part = inset(), tight = Math.max(1, (part[0] + part[1]) / Math.max(1, sheet.h * .55)), [over, under] = part.map(v => v / tight); want = null;   // the bars over the plan never leave it without room
    const s = Math.min((sheet.w - LEFT - edge) / Math.max(.5, x1 - x0), (sheet.h - TOP - edge - over - under) / Math.max(.5, z1 - z0));
    view.s = clamp(s, Math.min(least, most), most); view.cx = (x0 + x1) / 2; view.cz = (z0 + z1) / 2 + (over - under) / 2 / view.s;
    if (whole) { view.whole = view.s; full = { box: [x0, z0, x1, z1], most, edge, w: sheet.w, h: sheet.h, s: view.s, cx: view.cx, cz: view.cz }; }
  }
  /** A plan that is seen whole stays whole when the window becomes another. */
  const refit = () => { if (!want && full && (full.w !== sheet.w || full.h !== sheet.h) && ['s', 'cx', 'cz'].every(k => full[k] === view[k])) want = { ...full, whole: true }; };

  function render() {
    const ratio = globalThis.devicePixelRatio || 1, { w, h } = sheet;
    if (!w || !h) return;
    on.before?.();
    refit();
    if (want) settle();
    if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) { canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio); }
    const g = canvas.getContext('2d');
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.setLineDash([]); g.globalAlpha = 1; g.textAlign = 'start';
    g.fillStyle = INK.board; g.fillRect(0, 0, w, h);
    g.save(); g.beginPath(); g.rect(LEFT, TOP, w - LEFT, h - TOP); g.clip();
    paint(g, sheet);
    g.restore();
    rulers(g, w, h);
  }

  /** Lines of the grid: a mode draws them under its things or over them. */
  sheet.lines = (g, strong = 1) => {
    if (!sheet.grid) return;
    const { w, h } = sheet, [x0, z1] = sheet.toWorld(LEFT, TOP), [x1, z0] = sheet.toWorld(w, h), major = STEPS.find(v => v * view.s >= 62) || 500;
    const minor = STEPS.filter(v => v < major && v * view.s >= 11).at(-1);
    g.globalAlpha = strong; g.lineWidth = 1;
    for (const [step, color] of [[minor, INK.fine], [major, INK.major]]) {
      if (!step) continue;
      g.strokeStyle = color; g.beginPath();
      for (let i = Math.ceil(x0 / step); i * step <= x1; i++) { const px = Math.round(sheet.toScreen(i * step, 0)[0]) + .5; g.moveTo(px, TOP); g.lineTo(px, h); }
      for (let i = Math.ceil(z0 / step); i * step <= z1; i++) { const py = Math.round(sheet.toScreen(0, i * step)[1]) + .5; g.moveTo(LEFT, py); g.lineTo(w, py); }
      g.stroke();
    }
    g.globalAlpha = 1;
  };

  function rulers(g, w, h) {
    const major = STEPS.find(v => v * view.s >= 46) || 500, [x0, z1] = sheet.toWorld(LEFT, TOP), [x1, z0] = sheet.toWorld(w, h);
    g.fillStyle = INK.ruler; g.fillRect(0, 0, w, TOP); g.fillRect(0, 0, LEFT, h);
    g.strokeStyle = INK.major; g.lineWidth = 1; g.beginPath(); g.moveTo(LEFT, TOP + .5); g.lineTo(w, TOP + .5); g.moveTo(LEFT + .5, TOP); g.lineTo(LEFT + .5, h); g.stroke();
    g.fillStyle = INK.words; g.font = `11px ${font()}`; g.textBaseline = 'middle';
    const words = v => String(round(v, 1)).replace('-', '−').replace('.', ',');
    g.beginPath(); g.textAlign = 'center';
    for (let i = Math.ceil(x0 / major); i * major <= x1; i++) { const px = sheet.toScreen(i * major, 0)[0]; if (px > LEFT + 12 && px < w - 12) g.fillText(words(i * major), px, 10); g.moveTo(px, TOP - 4); g.lineTo(px, TOP); }
    g.textAlign = 'right';
    for (let i = Math.ceil(z0 / major); i * major <= z1; i++) { const py = sheet.toScreen(0, i * major)[1]; if (py > TOP + 8 && py < h - 8) g.fillText(words(i * major), LEFT - 7, py); g.moveTo(LEFT - 4, py); g.lineTo(LEFT, py); }
    g.stroke(); g.textAlign = 'start';
  }

  // ---- the hand ----
  const place = ev => { const r = canvas.getBoundingClientRect(), px = ev.clientX - r.left, py = ev.clientY - r.top, [x, z] = sheet.toWorld(px, py); return { px, py, x, z }; };
  canvas.addEventListener('contextmenu', ev => ev.preventDefault());
  canvas.addEventListener('wheel', ev => {
    ev.preventDefault();
    if (on.wheel?.(ev)) return;
    const p = place(ev); sheet.zoom(Math.exp(-ev.deltaY * .0015), p.px, p.py); on.seen?.();
  }, { passive: false });
  canvas.addEventListener('pointerdown', ev => {
    canvas.focus({ preventScroll: true });
    canvas.setPointerCapture(ev.pointerId);
    const p = place(ev);
    fingers.set(ev.pointerId, p);
    if (fingers.size === 2) {   // the second finger: the plan is moved and brought nearer, what the first had taken is let go
      if (taken) { taken = false; on.up?.(); }
      pan = null; const [a, b] = [...fingers.values()]; pinch = { far: Math.hypot(a.px - b.px, a.py - b.py), px: (a.px + b.px) / 2, py: (a.py + b.py) / 2 };
      return;
    }
    if (ev.button === 0 && !ev.shiftKey && on.down?.(p, ev)) { taken = true; return; }
    pan = { ...p, cx: view.cx, cz: view.cz };
  });
  canvas.addEventListener('pointermove', ev => {
    const p = place(ev);
    if (fingers.has(ev.pointerId)) fingers.set(ev.pointerId, p);
    if (pinch && fingers.size === 2) {
      const [a, b] = [...fingers.values()], far = Math.hypot(a.px - b.px, a.py - b.py), px = (a.px + b.px) / 2, py = (a.py + b.py) / 2;
      view.cx -= (px - pinch.px) / view.s; view.cz += (py - pinch.py) / view.s;
      sheet.zoom(far / Math.max(1, pinch.far), px, py); pinch = { far, px, py };
      return;
    }
    if (taken) { on.drag?.(p, ev); return; }
    if (pan) { view.cx = pan.cx - (p.px - pan.px) / view.s; view.cz = pan.cz + (p.py - pan.py) / view.s; sheet.draw(); return; }
    on.hover?.(p, ev);
  });
  const let_go = ev => { fingers.delete(ev.pointerId); if (fingers.size < 2) pinch = null; if (taken) { taken = false; on.up?.(); } if (pan) { pan = null; on.seen?.(); } };
  canvas.addEventListener('pointerup', let_go);
  canvas.addEventListener('pointercancel', let_go);
  canvas.addEventListener('pointerleave', () => on.leave?.());
  canvas.addEventListener('dblclick', ev => on.twice?.(place(ev), ev));
  canvas.addEventListener('keydown', ev => {
    if (on.key?.(ev)) { ev.preventDefault(); return; }
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (ev.key === '+' || ev.key === '=') sheet.zoom(1.25);
    else if (ev.key === '-') sheet.zoom(.8);
    else return;
    ev.preventDefault(); on.seen?.();
  });
  new ResizeObserver(() => sheet.draw()).observe(canvas);
  return sheet;
}

// ---- the handle of a chosen thing --------------------------------------------------------------------------

const ARM = 46, HEAD = 9;

/** Arrows along x and z for moving, a ring for turning, a square for the size: about the point ``at`` of the plan. */
export function drawHandle(g, sheet, at, tool, yaw = 0) {
  const [px, py] = sheet.toScreen(...at);
  g.setLineDash([]); g.lineCap = 'round';
  if (tool === 'turn') {
    g.lineWidth = 3; g.strokeStyle = INK.choice; g.beginPath(); g.arc(px, py, ARM, 0, Math.PI * 2); g.stroke();
    const r = yaw * Math.PI / 180, kx = px + Math.sin(r) * ARM, ky = py - Math.cos(r) * ARM;
    g.lineWidth = 2; g.beginPath(); g.moveTo(px, py); g.lineTo(kx, ky); g.stroke();
    g.fillStyle = INK.paper; g.beginPath(); g.arc(kx, ky, 6, 0, Math.PI * 2); g.fill();
  } else if (tool === 'size') {
    g.lineWidth = 2; g.strokeStyle = INK.choice; g.beginPath(); g.moveTo(px, py); g.lineTo(px + ARM * .8, py - ARM * .8); g.stroke();
    g.fillStyle = INK.paper; g.fillRect(px + ARM * .8 - 6, py - ARM * .8 - 6, 12, 12);
  } else {
    for (const [dx, dy, color] of [[1, 0, '#ff6b5e'], [0, -1, '#57d490']]) {
      g.strokeStyle = g.fillStyle = color; g.lineWidth = 3;
      g.beginPath(); g.moveTo(px + dx * 9, py + dy * 9); g.lineTo(px + dx * (ARM - HEAD), py + dy * (ARM - HEAD)); g.stroke();
      g.beginPath(); g.moveTo(px + dx * ARM, py + dy * ARM);
      g.lineTo(px + dx * (ARM - HEAD) - dy * 6, py + dy * (ARM - HEAD) + dx * 6); g.lineTo(px + dx * (ARM - HEAD) + dy * 6, py + dy * (ARM - HEAD) - dx * 6); g.fill();
    }
    g.fillStyle = INK.choice; g.fillRect(px - 4.5, py - 4.5, 9, 9);
  }
  g.lineCap = 'butt';
}

/** Which part of the handle is under the hand: 'x', 'z', 'free', 'turn', 'size' or ''. */
export function handleAt(sheet, at, tool, p) {
  const [px, py] = sheet.toScreen(...at), dx = p.px - px, dy = p.py - py;
  if (tool === 'turn') return Math.abs(Math.hypot(dx, dy) - ARM) < 11 ? 'turn' : '';
  if (tool === 'size') return Math.abs(dx - ARM * .8) < 12 && Math.abs(dy + ARM * .8) < 12 ? 'size' : '';
  if (Math.abs(dx) < 9 && Math.abs(dy) < 9) return 'free';
  if (dx > 0 && dx < ARM + 4 && Math.abs(dy) < 8) return 'x';
  if (dy < 0 && dy > -ARM - 4 && Math.abs(dx) < 8) return 'z';
  return '';
}
