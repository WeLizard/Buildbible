// How a floor of a house is drawn: walls as they are cut at the height of a door, openings in them, stairs with their steps, things with a front.
import { areaOf, boxOf, heartOf, inPolygon, n1, n2 } from './geometry.mjs';
import { outlineOf, roomsOf, stepsOf } from './plan.mjs';
import { across } from './rooms.mjs';
import { INK } from './sheet.mjs';

export const TONE = { wall: '#9db2be', floor: '#1b2a34', chosen: '#20434f', yard: '#1a2e2a', door: '#7fd0de', window: '#8cc6ff', way: '#f2c94c', stair: '#6f8894', thing: '#93b9cb', item: '#ffcf70', guard: '#d79a6a', point: '#c79bf2',
  zone: { keepclear: '#57d490', hide: '#6fa8f5', home: '#ffb454', void: '#ff7d6b', solid: '#8b98a1' } };
const zoneTone = kind => TONE.zone[kind] || '#8fa6b2';

/** Walls and floors. ``alpha`` below one: a floor seen through the one above it. */
export function drawRooms(g, sheet, plan, level, { room = '', alpha = 1 } = {}) {
  const rooms = roomsOf(plan, level.id);
  g.globalAlpha = alpha; g.lineJoin = 'miter'; g.miterLimit = 6;
  if (level.walls) {
    g.strokeStyle = TONE.wall; g.lineWidth = Math.max(2, 2 * plan.wall * sheet.view.s);
    for (const r of rooms) { sheet.path(g, r.polygon); g.stroke(); }
  }
  if (alpha === 1 || !level.walls) for (const r of rooms) {
    sheet.path(g, r.polygon); g.fillStyle = r.id === room ? TONE.chosen : level.walls ? TONE.floor : TONE.yard; g.fill();
    if (!level.walls) { g.strokeStyle = TONE.stair; g.lineWidth = 1; g.stroke(); }
  }
  g.globalAlpha = 1;
}

const slot = (o, wall, w = o.width) => { const [a, b] = [o.along - w / 2, o.along + w / 2], [c, d] = [o.at - wall / 2 - .01, o.at + wall / 2 + .01]; return [across(o.axis, c, a), across(o.axis, d, a), across(o.axis, d, b), across(o.axis, c, b)]; };
export const slotOf = (o, plan) => slot(o, plan.wall);

export function drawOpenings(g, sheet, plan, level, { doors = true, windows = true } = {}) {
  const { s } = sheet.view, line = (points, color, width = 1.5) => { g.strokeStyle = color; g.lineWidth = width; sheet.path(g, points, false); g.stroke(); };
  if (doors) for (const o of plan.links) {
    if (o.level !== level.id) continue;
    const low = o.along - o.width / 2, high = o.along + o.width / 2, small = o.kind === 'crawl';
    sheet.path(g, slot(o, plan.wall)); g.fillStyle = level.walls ? small ? '#5a4a1f' : TONE.floor : 'rgba(127, 208, 222, .25)'; g.fill();
    if (s < 6) continue;
    if (['door', 'double', 'gate'].includes(o.kind)) for (const leaf of o.kind === 'double' ? [['low', o.width / 2], ['high', o.width / 2]] : [[o.hinge || 'low', o.width]]) {
      const [hinge, w] = leaf, at = hinge === 'low' ? low : high, dir = hinge === 'low' ? 1 : -1, way = o.swing || 1, arc = [];
      for (let k = 0; k <= 10; k++) { const t = k / 10 * Math.PI / 2; arc.push(across(o.axis, o.at + way * w * Math.cos(t), at + dir * w * Math.sin(t))); }
      line(arc, 'rgba(127, 208, 222, .45)', 1); line([across(o.axis, o.at, at), arc[0]], TONE.door, 2);
    } else if (o.kind === 'sliding') { const d = plan.wall / 5; line([across(o.axis, o.at - d, low), across(o.axis, o.at - d, o.along + o.width * .1)], TONE.door, 2); line([across(o.axis, o.at + d, o.along - o.width * .1), across(o.axis, o.at + d, high)], TONE.door, 2); }
    else if (o.kind === 'roller') line([across(o.axis, o.at, low), across(o.axis, o.at, high)], TONE.door, 3);
    else if (o.kind === 'climb_window') line([across(o.axis, o.at, low), across(o.axis, o.at, high)], INK.edit, 2.5);
    else if (small) line([across(o.axis, o.at, low), across(o.axis, o.at, high)], INK.edit, 2);
    else { g.setLineDash([4, 4]); for (const d of [-1, 1]) line([across(o.axis, o.at + d * plan.wall / 2, low), across(o.axis, o.at + d * plan.wall / 2, high)], 'rgba(127, 208, 222, .7)', 1); g.setLineDash([]); }
  }
  if (windows) for (const o of plan.windows) {
    if (o.level !== level.id) continue;
    sheet.path(g, slot(o, plan.wall)); g.fillStyle = '#17303f'; g.fill(); g.strokeStyle = TONE.window; g.lineWidth = 1; g.stroke();
    line([across(o.axis, o.at, o.along - o.width / 2), across(o.axis, o.at, o.along + o.width / 2)], TONE.window, 1.5);
  }
}

export function drawStairs(g, sheet, plan, level) {
  for (const st of plan.stairs) {
    if (!st.levels?.includes(level.id)) continue;
    if (st.polygon) { sheet.path(g, st.polygon); g.fillStyle = 'rgba(111, 136, 148, .16)'; g.fill(); g.strokeStyle = TONE.stair; g.lineWidth = 1; g.stroke(); }
    g.strokeStyle = TONE.stair; g.lineWidth = 1;
    if (sheet.view.s > 9) for (const l of stepsOf(st)) { sheet.path(g, l, false); g.stroke(); }
    const way = st.path.at(-1)[1] >= st.path[0][1] ? st.path : [...st.path].reverse(), line = way.map(p => [p[0], p[2]]), [a, b] = line.slice(-2).map(p => sheet.toScreen(...p));
    g.strokeStyle = g.fillStyle = '#c6d6de'; g.lineWidth = 1.5; sheet.path(g, line, false); g.stroke();
    const r = Math.atan2(b[1] - a[1], b[0] - a[0]); g.beginPath(); g.moveTo(...b); g.lineTo(b[0] - 9 * Math.cos(r - .45), b[1] - 9 * Math.sin(r - .45)); g.lineTo(b[0] - 9 * Math.cos(r + .45), b[1] - 9 * Math.sin(r + .45)); g.fill();
    if (sheet.view.s > 14) { const [tx, tz] = line[0], rise = st.path.at(-1)[1] - st.path[0][1], up = st.levels[0] === level.id ? rise > 0 : rise < 0; const [px, py] = sheet.toScreen(tx, tz); sheet.tag(g, px, py + (up ? 12 : -12), up ? 'вверх' : 'вниз', { size: 10.5 }); }
  }
}

export function drawGuards(g, sheet, plan, level) {
  for (const o of plan.guards) if (o.level === level.id) { g.strokeStyle = TONE.guard; g.lineWidth = Math.max(2, .06 * sheet.view.s); sheet.path(g, o.points, false); g.stroke(); }
}

export function drawZones(g, sheet, plan, level) {
  for (const z of plan.zones) {
    if (z.level !== level.id) continue;
    const c = zoneTone(z.kind);
    sheet.path(g, z.polygon); g.globalAlpha = .13; g.fillStyle = c; g.fill(); g.globalAlpha = .75; g.setLineDash([5, 4]); g.strokeStyle = c; g.lineWidth = 1.2; g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
    const b = boxOf(z.polygon);
    if ((b[2] - b[0]) * sheet.view.s > 74 && (b[3] - b[1]) * sheet.view.s > 26) { const [px, py] = sheet.toScreen((b[0] + b[2]) / 2, b[1]); sheet.tag(g, px, py - 11, z.name || z.id, { size: 10.5, ink: c }); }
  }
}

export function drawPaths(g, sheet, plan, level, chosen = '') {
  for (const p of plan.paths) {
    if (p.level !== level.id) continue;
    g.strokeStyle = 'rgba(242, 201, 76, .1)'; if (p.width && p.id === chosen) sheet.band(g, p.points, p.width);
    g.setLineDash([7, 5]); g.strokeStyle = TONE.way; g.lineWidth = p.id === chosen ? 2.5 : 1.5; g.lineJoin = 'round'; sheet.path(g, p.points, false); g.stroke(); g.setLineDash([]);
  }
}

export function drawPoints(g, sheet, plan, level) {
  for (const p of plan.points) if (p.level === level.id) { const [px, py] = sheet.toScreen(p.at[0], p.at[2]); g.fillStyle = TONE.point; g.beginPath(); g.moveTo(px, py - 6); g.lineTo(px + 5, py); g.lineTo(px, py + 6); g.lineTo(px - 5, py); g.fill(); }
}

/** A thing from above. ``state``: '' as measured, 'moved', 'new', 'gone'. */
export function drawThing(g, sheet, thing, pose, state = '', sizes = false) {
  const at = outlineOf(thing, pose), c = state === 'moved' ? INK.move : state === 'new' ? INK.add : state === 'gone' ? INK.remove : thing.item ? TONE.item : TONE.thing, s = sheet.view.s;
  sheet.path(g, at); g.fillStyle = c; g.globalAlpha = state === 'gone' ? .06 : state ? .3 : thing.item ? .5 : .2; g.fill(); g.globalAlpha = 1;
  g.strokeStyle = c; g.lineWidth = state ? 2 : 1.2; if (thing.stub) g.setLineDash([5, 3]); g.stroke(); g.setLineDash([]);
  const pts = at.map(p => sheet.toScreen(...p)), [a, b, d, e] = pts;
  if (state === 'gone') { g.beginPath(); g.moveTo(...a); g.lineTo(...d); g.moveTo(...b); g.lineTo(...e); g.stroke(); return; }
  if (thing.size[0] * s > 16) { g.lineWidth = 2.4; g.beginPath(); g.moveTo(...e); g.lineTo(...d); g.stroke(); }   // the front: the side it looks with
  const w = Math.abs(pts.reduce((m, p) => Math.max(m, p[0]), -1e9) - pts.reduce((m, p) => Math.min(m, p[0]), 1e9)), h = pts.reduce((m, p) => Math.max(m, p[1]), -1e9) - pts.reduce((m, p) => Math.min(m, p[1]), 1e9);
  g.font = `11px ${getComputedStyle(document.body).fontFamily}`;
  if (!sizes && h > 15 && g.measureText(thing.name).width < w - 6 && !hits(sheet.names, box2(pts))) { g.fillStyle = INK.paper; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(thing.name, pts.reduce((m, p) => m + p[0], 0) / 4, pts.reduce((m, p) => m + p[1], 0) / 4); g.textAlign = 'start'; }
  if (sizes) sheet.tag(g, pts.reduce((m, p) => m + p[0], 0) / 4, pts.reduce((m, p) => Math.max(m, p[1]), -1e9) + 15, `${n2(thing.size[0])} × ${n2(thing.size[2])} м`, { size: 11, ink: INK.choice });
}

const hits = (taken, a) => (taken || []).some(b => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]);
const box2 = pts => boxOf(pts);

/** Where the names of the rooms stand: codes and names, broken by words to stay inside their walls, each clear of the others and, where there is place,
 *  of the things. Counted before the things are drawn, so that a thing does not write its name under the name of a room. */
export function layNames(g, sheet, plan, level, things, room = '') {
  const face = getComputedStyle(document.body).fontFamily, small = `600 10.5px ${face}`, usual = `12px ${face}`, taken = [], out = [], blocks = things.map(t => box2(t.map(p => sheet.toScreen(...p))));
  for (const r of roomsOf(plan, level.id)) {
    const b = boxOf(r.polygon), wide = (b[2] - b[0]) * sheet.view.s - 6, high = (b[3] - b[1]) * sheet.view.s - 6, lines = [];
    g.font = usual;
    for (const word of r.name.split(/(?<=[\s-])/)) { const last = lines.at(-1); if (last && g.measureText(last + word.trimEnd()).width <= Math.max(wide, 60)) lines[lines.length - 1] += word; else lines.push(word); }
    if (lines.some(l => g.measureText(l.trim()).width > wide * 1.15)) continue;
    const rows = [[r.id, small, r.id === room ? INK.choice : INK.words], ...lines.map(l => [l.trim(), usual, r.id === room ? INK.choice : INK.paper])];
    if (rows.length * 14 + 14 < high * .7) rows.push([`${n1(areaOf(r.polygon))} м²`, `11px ${face}`, INK.words]);
    while (rows.length > 1 && rows.length * 14 > high) rows.shift();
    if (rows.length * 14 > high + 4) continue;
    const half = Math.max(...rows.map(([words, font]) => { g.font = font; return g.measureText(words).width; })) / 2 + 3, heart = heartOf(r.polygon);
    let best = null;
    for (let i = 0; i < 9; i++) for (let j = 0; j < 9; j++) {
      const at = i || j ? [b[0] + (b[2] - b[0]) * i / 9, b[1] + (b[3] - b[1]) * j / 9] : heart, [px, py] = sheet.toScreen(...at), k = rows.length * 7 + 1, box = [px - half, py - k, px + half, py + k];
      const inside = [[-half, -k], [half, -k], [half, k], [-half, k], [0, 0]].filter(([dx, dy]) => inPolygon(...sheet.toWorld(px + dx, py + dy), r.polygon)).length;
      if (inside < 5 && (i || j) || hits(taken, box)) continue;
      const cost = blocks.filter(q => hits([q], box)).length * 60 + Math.hypot(at[0] - heart[0], at[1] - heart[1]) * 6 + (5 - inside) * 90;
      if (!best || cost < best.cost) best = { cost, px, py, box };
    }
    if (best) { taken.push(best.box); out.push({ rows, px: best.px, py: best.py }); }
  }
  sheet.names = taken;
  return out;
}
export function drawNames(g, names) {
  g.textAlign = 'center'; g.textBaseline = 'middle'; g.lineJoin = 'round';
  for (const { rows, px, py } of names) rows.forEach(([words, font, ink], i) => { const y = py + (i - (rows.length - 1) / 2) * 14; g.font = font; g.lineWidth = 3.5; g.strokeStyle = 'rgba(15, 25, 32, .85)'; g.strokeText(words, px, y); g.fillStyle = ink; g.fillText(words, px, y); });
  g.textAlign = 'start';
}
export const roomUnder = (plan, level, x, z) => roomsOf(plan, level).find(r => inPolygon(x, z, r.polygon)) || null;
