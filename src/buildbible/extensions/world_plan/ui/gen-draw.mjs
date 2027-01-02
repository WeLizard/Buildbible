// The plans of the generator as small pictures: places in the colours of a map, houses as an architect draws them, room by room in its own colour.
import { el } from '/static/kit/kit.mjs';
import { areaOf, boxOf, inPolygon, n1 } from './geometry.mjs';
import { stepsOf } from './plan.mjs';
import { levelLines, shadeOf, stepOf } from './relief.mjs';
import { across } from './rooms.mjs';

const C = { grass: '#6f9a58', lawn: '#84b268', yard: '#7fa763', water: '#4f9fbd', deep: '#3f88a6', sand: '#d9c48f', walk: '#b9a98a', plaza: '#c9b893', path: '#cdb58b', road: '#59636c', edge: '#8d7f63', fence: '#5b4a38', roof: ['#a8443f', '#8f3d3a', '#4b545c', '#b0563f'], ink: '#2b2f33', tree: '#3f7040', crown: '#2e5530', bush: '#558a4b', lamp: '#f3b73a', bench: '#5a3b22', rail: '#5b4330', deck: '#c49a68' };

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
    way(points, width, ink, cap = 'round') { trace(points, false); g.strokeStyle = ink; g.lineWidth = Math.max(1, width * k); g.lineJoin = 'round'; g.lineCap = cap; g.stroke(); },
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
  plan.houses.forEach((h, i) => roof(p, h, i));
  for (const [x, z, r] of plan.bushes) p.dot(x, z, r, C.bush);
  for (const [x, z, r] of plan.trees) p.dot(x, z, r, C.tree, C.crown);
  for (const t of plan.things) p.dot(t.x, t.z, { fountain: 1.4, bench: .7, lamp: .5 }[t.kind] || .5, { fountain: C.water, bench: C.bench, lamp: C.lamp }[t.kind] || C.ink, t.kind === 'fountain' ? C.ink : '');
}

const roof = (p, h, i) => {
  const ground = groundOfHouse(h), [x0, z0, x1, z1] = boxOf(ground), long = x1 - x0 >= z1 - z0;
  p.area(ground, C.roof[i % C.roof.length], C.ink, .25);
  p.way(long ? [[x0, (z0 + z1) / 2], [x1, (z0 + z1) / 2]] : [[(x0 + x1) / 2, z0], [(x0 + x1) / 2, z1]], .25, C.ink);
};
/** Roads, bridges, paths and houses in open country. ``over(point)`` - there is water under it. */
function built(p, plan, over) {
  const ways = plan.roads.filter(r => r.kind !== 'trail');
  for (const r of ways) p.way(r.points, r.width + 1.4, C.walk);
  for (const r of plan.links) p.way(r.points, r.width, C.path);
  for (const r of ways) p.way(r.points, r.width, C.road);
  for (const r of plan.roads) {      // where a road goes over water it has boards at its sides
    const fine = r.points.flatMap((b, i) => { if (!i) return [b]; const a = r.points[i - 1], m = Math.max(1, Math.ceil(Math.hypot(b[0] - a[0], b[1] - a[1]) / 1.5)); return Array.from({ length: m }, (_, k) => [a[0] + (b[0] - a[0]) * (k + 1) / m, a[1] + (b[1] - a[1]) * (k + 1) / m]); });
    for (let i = 0; i < fine.length; i++) {
      if (!over(fine[i])) continue;
      let k = i; while (k + 1 < fine.length && over(fine[k + 1])) k += 1;
      const deck = fine.slice(Math.max(0, i - 2), k + 3); i = k;
      if (deck.length > 1) { p.way(deck, r.width + 2.4, C.rail, 'butt'); p.way(deck, r.width + 1, C.deck, 'butt'); if (r.kind !== 'trail') p.way(deck, r.width, C.road, 'butt'); }
    }
  }
  plan.houses.forEach((h, i) => roof(p, h, i));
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

const UNDER = { mouth: '#9fd3a4', treasury: '#eec65a', great: '#dfa27c', secret: '#c3a3dc', camp: '#a3dbe0', way: '#e0d8c6', maze: '#d3c9b3', guard: '#c9d2e6', crypt: '#cdc8dd', cell: '#c8cfd4', shrine: '#d9cbe4', store: '#d6cab6', cave: '#d2c9ba' };
const DEEP = { rock: '#4b4a52', edge: '#26262b', door: '#8f4c26', shut: '#d23b33', gate: '#2c8a4b', stone: '#6d6a70', key: '#d99a12', way: ['#2f74c0', '#c8452f'] };

/** Halls and ways cut in the rock: what is locked is red, the way to the key and with it - in two colours. */
function dungeon(canvas, plan, px) {
  const p = pen(canvas, plan.size, plan.size, px), { g } = p, half = plan.size / 2, big = px > 500, own = new Map(plan.rooms.map(r => [r.id, r.box])), shut = new Set(plan.order.lock);
  p.to(half, half); p.area(rect(0, 0, plan.size, plan.size), DEEP.rock);
  for (const a of plan.areas) p.area(a.polygon, UNDER[a.role] || INK.paper, DEEP.edge, .3);
  for (const o of plan.links) {
    const slot = (thick, fill) => p.area([[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([s, t]) => across(o.axis, o.at + s * thick, o.along + t * o.width / 2)), fill), lock = shut.has(o.id);
    slot(.35, UNDER.way); if (lock || o.kind !== 'arch' && o.kind !== 'open_zone') slot(lock ? .5 : .28, lock ? DEEP.shut : o.kind === 'double' ? DEEP.gate : DEEP.door);
  }
  for (const o of plan.goods) if (o.name === 'Колонна') p.dot(o.x, o.z, .55, DEEP.stone);
  if (big) plan.paths.forEach((w, i) => { g.setLineDash([.9 * p.k, .7 * p.k]); g.globalAlpha = .85; p.way(w.points, .28, DEEP.way[i]); g.setLineDash([]); g.globalAlpha = 1; });
  const face = getComputedStyle(document.body).fontFamily; g.textAlign = 'center'; g.textBaseline = 'middle';
  for (const o of plan.goods) if (o.name !== 'Колонна') p.dot(o.x, o.z, Math.max(.7, 3 * p.ratio / p.k), o.id === 'key' ? DEEP.key : UNDER.treasury, DEEP.edge);
  g.font = `${11 * p.ratio}px ${face}`;
  for (const a of plan.areas) {
    const b = own.get(a.id); if (!b || a.role === 'way') continue;
    const lines = a.role === 'maze' ? [] : a.name.split(' ').length > 1 && !/\d$/.test(a.name) ? a.name.split(' ') : [a.name], [x, y] = p.at([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2]), busy = plan.goods.some(o => o.name !== 'Колонна' && o.x > b[0] && o.x < b[2] && o.z > b[1] && o.z < b[3]);
    if (!lines.length || Math.max(...lines.map(l => g.measureText(l).width)) > (b[2] - b[0]) * p.k * .92 || (lines.length + (busy ? 2.4 : .6)) * 13 * p.ratio > (b[3] - b[1]) * p.k) continue;
    g.fillStyle = INK.words; lines.forEach((l, n) => g.fillText(l, x, y + (n - (lines.length - 1) / 2) * 13 * p.ratio + (busy ? (lines.length / 2 + 1) * 13 * p.ratio : 0)));
  }
}

const LAND = { low: [126, 168, 96], mid: [158, 174, 108], high: [203, 189, 148], rock: [150, 138, 124], sand: [217, 196, 143], shoal: [116, 182, 204], deep: [47, 112, 146], stone: '#7d7a76', trail: '#8a5a2b', name: 'rgba(250, 248, 240, .86)' };
const MARK = { start: '#3f9b55', exit: '#b8443c', camp: '#e08a2c', lookout: '#3b74c4', ruins: '#6d6a70', cave: '#2b2f33' };

/** Open country: the ground by its height and light, water by its depth - of one level or of its own at every corner - lines of equal height on the large picture. What people have built lies over it. */
function terrain(canvas, plan, px) {
  const p = pen(canvas, plan.size, plan.size, px), { g } = p, { heights: rows } = plan, n = rows.length - 1, tops = plan.top || (plan.level === null ? null : rows.map(row => row.map(() => plan.level * 100))), wet = (i, j) => Boolean(tops) && tops[j][i] !== null && rows[j][i] < tops[j][i], cell = plan.size / n, big = px > 500, wide = Math.min(canvas.width, n * (big ? 7 : 4));
  let low = Infinity, high = -Infinity;
  rows.forEach((row, j) => row.forEach((v, i) => { low = Math.min(low, wet(i, j) ? tops[j][i] : v); high = Math.max(high, v); }));
  // water goes on to the corner past its last one and the sand fades out there, so the banks have no steps
  const has = tops && tops.map(row => row.map(v => (v === null ? 0 : 1))), full = tops && tops.map((row, j) => row.map((v, i) => { if (v !== null) return v; let most = null; for (let b = Math.max(0, j - 1); b <= Math.min(n, j + 1); b++) for (let a = Math.max(0, i - 1); a <= Math.min(n, i + 1); a++) if (tops[b][a] !== null && (most === null || tops[b][a] > most)) most = tops[b][a]; return most; }));
  const image = el('canvas', { width: wide, height: wide }), pic = image.getContext('2d'), img = pic.createImageData(wide, wide), mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * Math.min(1, Math.max(0, t))), dry = low / 100, span = Math.max(4, high / 100 - dry);
  const up = (i, j, x, z) => { const a = Math.max(0, i - x), b = Math.min(n, i + x), c = Math.max(0, j - z), d = Math.min(n, j + z); return (rows[d][b] - rows[c][a]) / 100 / ((b - a + d - c) * cell); }, lean = [[1, 0], [0, 1]].map(([x, z]) => rows.map((row, j) => row.map((_, i) => up(i, j, x, z))));      // the slope at every corner: between them it changes smoothly
  for (let y = 0; y < wide; y++) for (let x = 0; x < wide; x++) {
    const u = (x + .5) / wide * n, v = (wide - y - .5) / wide * n, i = Math.min(n - 1, Math.floor(u)), j = Math.min(n - 1, Math.floor(v)), s = u - i, t = v - j, between = r => (r[j][i] * (1 - s) + r[j][i + 1] * s) * (1 - t) + (r[j + 1][i] * (1 - s) + r[j + 1][i + 1] * s) * t;
    const h = between(rows) / 100, dx = between(lean[0]), dz = between(lean[1]), near = tops ? between(has) : 0, top = near ? between(full) / 100 : null;
    let ink;
    if (near && h < top) ink = mix(LAND.shoal, LAND.deep, (top - h) / 1.5);
    else {
      const high = (h - dry) / span, light = shadeOf(dx, dz);
      ink = mix(high < .5 ? mix(LAND.low, LAND.mid, high * 2) : mix(LAND.mid, LAND.high, high * 2 - 1), LAND.rock, (Math.hypot(dx, dz) - .5) / .25);
      if (near) ink = mix(ink, LAND.sand, near * near * (1 - Math.min(1, Math.max(0, (h - top) / .5))));
      ink = light < 0 ? mix(ink, [28, 34, 40], Math.min(.52, -light * .75)) : mix(ink, [255, 250, 226], light * .6);
    }
    img.data.set([...ink, 255], (y * wide + x) * 4);
  }
  pic.putImageData(img, 0, 0); g.imageSmoothingEnabled = true; g.drawImage(image, 0, 0, canvas.width, canvas.height);
  p.to(plan.size / 2, plan.size / 2);
  if (big) for (const [k, lines] of levelLines(n, n, 0, 0, cell, (i, j) => (wet(i, j) ? null : rows[j][i] / 100), stepOf(span))) { g.strokeStyle = `rgba(74, 58, 36, ${k % 5 ? .22 : .42})`; g.lineWidth = p.ratio; g.beginPath(); for (const [ax, az, bx, bz] of lines) { g.moveTo(...p.at([ax, az])); g.lineTo(...p.at([bx, bz])); } g.stroke(); }
  for (const h of plan.houses || []) p.area(rect(...h.lot), 'rgba(127, 167, 99, .75)', h.fence ? C.fence : '', .2);
  for (const t of [...plan.trails, ...(plan.roads || []).filter(r => r.kind === 'trail')]) { g.setLineDash(big ? [2.2 * p.k, 1.1 * p.k] : []); p.way(t.points, Math.max(t.width, 1.6 * p.ratio / p.k), LAND.trail); g.setLineDash([]); }
  if (plan.roads) built(p, plan, ([x, z]) => wet(Math.min(n, Math.max(0, Math.round(x / cell))), Math.min(n, Math.max(0, Math.round(z / cell)))));
  for (const [x, z, r] of plan.rocks) p.dot(x, z, r * .6, LAND.stone);
  for (const [x, z, r] of plan.bushes) p.dot(x, z, r, C.bush);
  for (const [x, z, r] of plan.trees) p.dot(x, z, r * 1.15, C.tree, C.crown);
  const mark = Math.max(2.4, 4.5 * p.ratio / p.k); g.textAlign = 'center'; g.textBaseline = 'middle'; g.font = `${12 * p.ratio}px ${getComputedStyle(document.body).fontFamily}`;
  for (const q of plan.places) {
    if (q.kind === 'hut') p.area(rect(q.x - Math.max(3.5, mark), q.z - Math.max(3, mark * .8), q.x + Math.max(3.5, mark), q.z + Math.max(3, mark * .8)), C.roof[0], INK.paper, .3); else p.dot(q.x, q.z, mark, MARK[q.kind], INK.paper);
    if (!big) continue;
    const [x, y] = p.at([q.x, q.z]), half = g.measureText(q.name).width / 2 + 6 * p.ratio, at = Math.min(canvas.width - half - 4, Math.max(half + 4, x)), down = y > 40 * p.ratio ? y - mark * p.k - 13 * p.ratio : y + mark * p.k + 13 * p.ratio;
    g.fillStyle = LAND.name; g.beginPath(); g.roundRect(at - half, down - 9 * p.ratio, half * 2, 18 * p.ratio, 5 * p.ratio); g.fill(); g.fillStyle = INK.words; g.fillText(q.name, at, down);
  }
}

const DRAW = { settlement, house, dungeon, terrain, drawn: terrain };
/** The picture of a variant, its longer side of so many points of the screen. */
export function pictureOf(card, px, attrs = {}) {
  const canvas = el('canvas', { class: 'wp-plan-pic', role: 'img', 'aria-label': `План: ${card.title}`, ...attrs });
  DRAW[card.kind](canvas, card.plan, px);
  return canvas;
}
