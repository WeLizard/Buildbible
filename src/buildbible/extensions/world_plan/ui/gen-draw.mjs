// The plans of the generator as small pictures: places in the colours of a map, houses as an architect draws them, room by room in its own colour.
import { el } from '/static/kit/kit.mjs';
import { areaOf, boxOf, inPolygon, n1 } from './geometry.mjs';
import { stepsOf } from './plan.mjs';
import { across } from './rooms.mjs';

const C = { grass: '#6f9a58', lawn: '#84b268', yard: '#7fa763', water: '#4f9fbd', deep: '#3f88a6', sand: '#d9c48f', walk: '#b9a98a', plaza: '#c9b893', path: '#cdb58b', road: '#59636c', edge: '#8d7f63', fence: '#5b4a38', roof: ['#a8443f', '#8f3d3a', '#4b545c', '#b0563f'], ink: '#2b2f33', tree: '#3f7040', crown: '#2e5530', bush: '#558a4b', lamp: '#f3b73a', bench: '#5a3b22' };

const ROOM = { hall: '#e4dccb', entry: '#e4dccb', living: '#e9c892', kitchen: '#f0dd8f', bedroom: '#b7cbe8', child: '#c6dba2', bathroom: '#a3dbe0', wc: '#a3dbe0', store: '#cfc4b6', laundry: '#b9d9d2', dressing: '#d9c3e0', office: '#d8cb9c', workshop: '#d0b597', garage: '#c3c9cd', terrace: '#a9ca90' };
const INK = { paper: '#f7f4ec', wall: '#3a4249', words: '#23292e', window: '#4a9bd8', leaf: '#a4562b', stair: '#7c5a44', rail: '#b8443c' };

/** Drawing in metres: the middle of the place is the middle of the picture, the north is up; ``to`` moves the middle. */
function pen(canvas, wide, tall, px) {
  const ratio = Math.min(2, devicePixelRatio || 1), k = px * ratio / Math.max(wide, tall), g = canvas.getContext('2d');
  canvas.width = Math.round(wide * k); canvas.height = Math.round(tall * k);
  let mx = 0, mz = 0;
  const at = ([x, z]) => [canvas.width / 2 + (x - mx) * k, canvas.height / 2 - (z - mz) * k];
  const trace = (points, close) => { g.beginPath(); points.forEach((p, i) => (i ? g.lineTo(...at(p)) : g.moveTo(...at(p)))); if (close) g.closePath(); };
  return {
    g, k, at, ratio, to(x, z) { mx = x; mz = z; },
    area(points, fill, line = '', width = .3) { trace(points, true); if (fill) { g.fillStyle = fill; g.fill(); } if (line) { g.strokeStyle = line; g.lineWidth = Math.max(1, width * k); g.stroke(); } },
    way(points, width, ink) { trace(points, false); g.strokeStyle = ink; g.lineWidth = Math.max(1, width * k); g.lineJoin = g.lineCap = 'round'; g.stroke(); },
    dot(x, z, r, fill, line = '') { g.beginPath(); g.arc(...at([x, z]), Math.max(1, r * k), 0, 7); g.fillStyle = fill; g.fill(); if (line) { g.strokeStyle = line; g.lineWidth = Math.max(.6, .12 * k); g.stroke(); } },
  };
}

const rect = (x0, z0, x1, z1) => [[x0, z0], [x1, z0], [x1, z1], [x0, z1]];
/** The ground of a house: its sides along the axes. */
export const groundOfHouse = h => { const [w, d] = h.yaw % 180 ? [h.d, h.w] : [h.w, h.d]; return rect(h.x - w / 2, h.z - d / 2, h.x + w / 2, h.z + d / 2); };

function settlement(canvas, plan, px) {
  const p = pen(canvas, plan.size, plan.size, px), half = plan.size / 2;
  p.area(rect(-half, -half, half, half), C.grass);
  for (const q of plan.parks) p.area(q.points, C.lawn);
  for (const w of plan.water) p.area(w.points, C.water, C.deep, .4);
  for (const w of plan.water) if (w.beach) p.area(w.beach, C.sand);
  for (const h of plan.houses) p.area(rect(...h.lot), C.yard, h.fence ? C.fence : '', .2);
  for (const r of plan.roads) p.way(r.points, r.width + 2 * r.walk + .6, C.walk);
  for (const r of [...plan.links, ...plan.park_ways]) p.way(r.points, r.width, C.path);
  for (const r of plan.roads) p.way(r.points, r.width, C.road);
  if (plan.plaza) p.area(plan.plaza.points, C.plaza, C.edge);
  plan.houses.forEach((h, i) => {
    const ground = groundOfHouse(h), [x0, z0, x1, z1] = boxOf(ground), long = x1 - x0 >= z1 - z0;
    p.area(ground, C.roof[i % C.roof.length], C.ink, .25);
    p.way(long ? [[x0, (z0 + z1) / 2], [x1, (z0 + z1) / 2]] : [[(x0 + x1) / 2, z0], [(x0 + x1) / 2, z1]], .25, C.ink);
  });
  for (const [x, z, r] of plan.bushes) p.dot(x, z, r, C.bush);
  for (const [x, z, r] of plan.trees) p.dot(x, z, r, C.tree, C.crown);
  for (const t of plan.things) p.dot(t.x, t.z, { fountain: 1.4, bench: .7, lamp: .5 }[t.kind] || .5, { fountain: C.water, bench: C.bench, lamp: C.lamp }[t.kind] || C.ink, t.kind === 'fountain' ? C.ink : '');
}

/** The largest straight piece of a room that no stair stands in: there its name is written. */
function clearOf(polygon, stairs) {
  const marks = k => [...new Set([...polygon, ...stairs.flat()].map(p => p[k]))].sort((a, b) => a - b), xs = marks(0), zs = marks(1), free = xs.slice(1).map((x, i) => zs.slice(1).map((z, j) => { const at = [(x + xs[i]) / 2, (z + zs[j]) / 2]; return inPolygon(...at, polygon) && !stairs.some(s => inPolygon(...at, s)); }));
  let best = boxOf(polygon), most = 0;
  for (let i = 0; i < free.length; i++) for (let j = 0; j < free[i].length; j++) for (let k = i; k < free.length && free[k][j]; k++) for (let m = j; m < free[k].length; m++) {
    if (!free.slice(i, k + 1).every(col => col[m])) break;
    const size = (xs[k + 1] - xs[i]) * (zs[m + 1] - zs[j]);
    if (size > most) { most = size; best = [xs[i], zs[j], xs[k + 1], zs[m + 1]]; }
  }
  return best;
}

/** The floors of a house side by side, or one over another where they are larger so. */
function house(canvas, plan, px) {
  const floors = plan.levels.filter(l => l.walls), outdoors = plan.areas.filter(a => !floors.some(l => l.id === a.level)), gap = 1.2, head = floors.length > 1 ? 1.5 : 0;
  const boxes = floors.map((l, i) => boxOf([...plan.areas.filter(a => a.level === l.id), ...(i ? [] : outdoors)].flatMap(a => a.polygon))), most = (rows, k) => Math.max(...rows.map(i => boxes[i][k + 2] - boxes[i][k]));
  const laid = floors.map((_, i) => i + 1).map(cols => {
    const rows = Array.from({ length: Math.ceil(floors.length / cols) }, (_, r) => floors.map((_, i) => i).slice(r * cols, r * cols + cols)), wide = Math.max(...rows.map(r => r.reduce((s, i) => s + boxes[i][2] - boxes[i][0] + gap, gap))), tall = rows.reduce((s, r) => s + most(r, 1) + gap + head, gap);
    return { rows, wide: Math.max(wide, tall / .75), tall };
  }), { rows, wide, tall } = laid.reduce((a, b) => (b.wide < a.wide - .01 ? b : a)), mid = [];
  let z = tall / 2 - gap;
  for (const r of rows) {      // the grounds of the floors of one row stand on one line
    let x = -(r.reduce((s, i) => s + boxes[i][2] - boxes[i][0] + gap, -gap)) / 2;
    z -= head + most(r, 1);
    for (const i of r) { mid[i] = [boxes[i][0] - x, Math.min(...r.map(k => boxes[k][1])) - z]; x += boxes[i][2] - boxes[i][0] + gap; }
    z -= gap;
  }
  const p = pen(canvas, wide, wide * .75, px), { g } = p, face = getComputedStyle(document.body).fontFamily, font = size => `${size * p.ratio}px ${face}`;
  g.fillStyle = INK.paper; g.fillRect(0, 0, canvas.width, canvas.height); g.textAlign = 'center'; g.textBaseline = 'middle';
  floors.forEach((level, i) => {
    const rooms = plan.areas.filter(a => a.level === level.id), yard = i ? [] : outdoors, stairs = plan.stairs.filter(s => s.levels.includes(level.id)), [x0, , x1, z1] = boxes[i];
    p.to(...mid[i]);
    for (const a of yard) p.area(a.polygon, ROOM[a.role] || ROOM.terrace);
    g.lineJoin = 'miter';
    for (const a of rooms) p.area(a.polygon, '', INK.wall, .4);
    for (const a of rooms) p.area(a.polygon, ROOM[a.role] || INK.paper);
    const slot = (o, thick, fill) => p.area([[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([s, t]) => across(o.axis, o.at + s * thick, o.along + t * o.width / 2)), fill);
    for (const o of plan.links) if (o.level === level.id) {
      slot(o, .115, INK.paper);
      if (o.kind === 'door') { const at = o.along + (o.hinge === 'high' ? 1 : -1) * o.width / 2; p.way([across(o.axis, o.at, at), across(o.axis, o.at + (o.swing || 1) * o.width, at)], .08, INK.leaf); }
      if (o.kind === 'roller') slot(o, .04, INK.leaf);
    }
    for (const o of plan.windows) if (o.level === level.id) slot(o, .1, INK.window);
    for (const s of stairs) for (const step of stepsOf(s)) p.way(step, .05, INK.stair);
    for (const o of plan.guards) if (o.level === level.id) p.way(o.points, .1, INK.rail);
    if (head) { g.font = font(12); g.fillStyle = INK.words; g.fillText(level.name, ...p.at([(x0 + x1) / 2, z1 + .85])); }
    for (const a of [...yard, ...rooms]) {
      const room = clearOf(a.polygon, stairs.map(s => s.polygon)), [px0, py0] = p.at([(room[0] + room[2]) / 2, (room[1] + room[3]) / 2]), lines = a.name.split(' ').length > 1 && !/\d$/.test(a.name) ? a.name.split(' ') : [a.name];
      g.font = font(11);
      if (Math.max(...lines.map(l => g.measureText(l).width)) > (room[2] - room[0]) * p.k * .96 || (lines.length + .4) * 13 * p.ratio > (room[3] - room[1]) * p.k) continue;
      if (px > 500 && (lines.length + 1.2) * 13 * p.ratio < (room[3] - room[1]) * p.k) lines.push(`${n1(areaOf(a.polygon))} м²`);
      g.fillStyle = INK.words; lines.forEach((l, n) => g.fillText(l, px0, py0 + (n - (lines.length - 1) / 2) * 13 * p.ratio));
    }
  });
}

const DRAW = { settlement, house };
/** The picture of a variant, its longer side of so many points of the screen. */
export function pictureOf(card, px, attrs = {}) {
  const canvas = el('canvas', { class: 'wp-plan-pic', role: 'img', 'aria-label': `План: ${card.title}`, ...attrs });
  DRAW[card.kind](canvas, card.plan, px);
  return canvas;
}
