// The plans of the generator as small pictures: the ground, the water, the streets and the roofs, in the colours of a map.
import { el } from '/static/kit/kit.mjs';
import { boxOf } from './geometry.mjs';

const C = { grass: '#6f9a58', lawn: '#84b268', yard: '#7fa763', water: '#4f9fbd', deep: '#3f88a6', sand: '#d9c48f', walk: '#b9a98a', plaza: '#c9b893', path: '#cdb58b', road: '#59636c', edge: '#8d7f63', fence: '#5b4a38', roof: ['#a8443f', '#8f3d3a', '#4b545c', '#b0563f'], ink: '#2b2f33', tree: '#3f7040', crown: '#2e5530', bush: '#558a4b', lamp: '#f3b73a', bench: '#5a3b22' };

/** Drawing in metres: the middle of the place is the middle of the picture, the north is up. */
function pen(canvas, wide, tall, px) {
  const ratio = Math.min(2, devicePixelRatio || 1), k = px * ratio / Math.max(wide, tall), g = canvas.getContext('2d');
  canvas.width = Math.round(wide * k); canvas.height = Math.round(tall * k);
  const at = ([x, z]) => [canvas.width / 2 + x * k, canvas.height / 2 - z * k];
  const trace = (points, close) => { g.beginPath(); points.forEach((p, i) => (i ? g.lineTo(...at(p)) : g.moveTo(...at(p)))); if (close) g.closePath(); };
  return {
    g, k, at,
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

const DRAW = { settlement };
/** The picture of a variant, its longer side of so many points of the screen. */
export function pictureOf(card, px, attrs = {}) {
  const canvas = el('canvas', { class: 'wp-plan-pic', role: 'img', 'aria-label': `План: ${card.title}`, ...attrs });
  DRAW[card.kind](canvas, card.plan, px);
  return canvas;
}
