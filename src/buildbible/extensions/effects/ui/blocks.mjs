// The obstacles of a layer of particles on the scene: their edges, and how the stand under the effect becomes obstacles. How a particle strikes one is in flow.mjs.
import { clamp, round } from './effect.mjs';
import { emptyFlow, normalOf, spec } from './flow.mjs';
import { isCloud } from './keys.mjs';
import { pathOf, remove } from './node-kit.mjs';

const RAD = Math.PI / 180, MINE = 'stand-', ROUND = 40, WIDE = 3;
export const blocksOf = l => (isCloud(l) && l.flow ? pathOf(l.flow).filter(n => n.type === 'block' && n.enabled) : []);

/** A point of an obstacle, told along its own axes, in the numbers of its layer. */
function placed(p, a, b, d) {
  const c = Math.cos(p.turn * RAD), s = Math.sin(p.turn * RAD), k = Math.cos(p.lean * RAD), m = Math.sin(p.lean * RAD), up = k * b - m * d;
  return [p.x + c * a - s * up, p.y + s * a + c * up, p.z + m * b + k * d];
}
const ring = (radius, at, from = 0, to = 1) => Array.from({ length: ROUND + 1 }, (_, i) => at(radius * Math.cos(2 * Math.PI * (from + (to - from) * i / ROUND)), radius * Math.sin(2 * Math.PI * (from + (to - from) * i / ROUND))));
/** The edges of an obstacle as lines of points [x, y, z], in the numbers of its layer. A plane has no end: a piece of it is shown. */
export function edgesOf(p) {
  const half = p.size / 2, high = p.tall / 2; let lines;
  if (p.form === 'plane') {
    lines = [[[0, 0, 0], [0, 0.45, 0]]];
    for (let i = -WIDE; i <= WIDE; i += WIDE / 2) lines.push([[i, 0, -WIDE], [i, 0, WIDE]], [[-WIDE, 0, i], [WIDE, 0, i]]);
  } else if (p.form === 'ball') lines = [ring(half, (a, b) => [a, b, 0]), ring(half, (a, b) => [a, 0, b]), ring(half, (a, b) => [0, a, b])];
  else if (p.form === 'pillar') {
    const e = Math.max(0, high - half);
    lines = [ring(half, (a, b) => [a, e, b]), ring(half, (a, b) => [a, -e, b]), ...[[1, 0], [0, 1]].map(([x, z]) => {
      const line = [...ring(half, (a, b) => [a * x, b + e, a * z], 0, 0.5), ...ring(half, (a, b) => [a * x, b - e, a * z], 0.5, 1)]; return [...line, line[0]];
    })];
  } else {
    const at = (x, y, z) => [x * half, y * high, z * half];
    lines = [-1, 1].map(y => [at(-1, y, -1), at(1, y, -1), at(1, y, 1), at(-1, y, 1), at(-1, y, -1)]); for (const x of [-1, 1]) for (const z of [-1, 1]) lines.push([at(x, -1, z), at(x, 1, z)]);
  }
  return lines.map(line => line.map(([a, b, d]) => placed(p, a, b, d)));
}
/** Where a point of the numbers of a layer stands once the layer has swollen, and back. */
export const swollen = (l, [x, y, z]) => (l.swell ? [l.swell.x + (x - l.swell.x) * l.swell.by, l.swell.y + (y - l.swell.y) * l.swell.by, z * l.swell.by] : [x, y, z]);
const shrunk = (l, [x, y, z]) => (l.swell ? [l.swell.x + (x - l.swell.x) / l.swell.by, l.swell.y + (y - l.swell.y) / l.swell.by, z / l.swell.by] : [x, y, z]);

export const onStand = l => Boolean(l.flow?.nodes.some(n => n.id.startsWith(MINE)));
export function offStand(l) {
  if (!onStand(l)) return;
  l.flow = structuredClone(l.flow); for (const n of [...l.flow.nodes]) if (n.id.startsWith(MINE)) remove(l.flow, n.id);
  if (!l.flow.nodes.length) delete l.flow;
}
/** A floor of the layer itself. */
const grounds = n => n.enabled && (n.type === 'floor' || (n.type === 'block' && n.params.form === 'plane' && n.params.side === 'out' && !n.params.turn && !n.params.lean));
/** The particles of a layer strike what the effect stands on, where it stands now. ``bodies`` — of the stand, in the numbers of the group the layer hangs in (stand.mjs). */
export function againstStand(l, bodies) {
  offStand(l);
  const range = spec.params.block, flow = l.flow = l.flow ? structuredClone(l.flow) : emptyFlow(), by = l.swell?.by || 1, usual = Object.fromEntries(Object.entries(range).map(([key, r]) => [key, normalOf(r)]));
  const fits = (key, v) => round(clamp(v, range[key][0], range[key][1]), 3), gap = fits('gap', (l.particleSize + l.sizeEnd) * Math.max(l.scaleStart, l.scaleEnd) * 0.12);   // a large puff would be cut by the floor
  for (const body of bodies) {
    if (flow.nodes.length >= spec.limit) return false;
    const [x, y, z] = shrunk(l, body.at), [ux, uy, uz] = body.up, id = MINE + body.id;
    const own = body.form === 'plane' && uy > 0.9999 && pathOf(flow).findLast(grounds), key = own && own.type === 'floor' ? 'level' : 'y';
    if (own && y >= spec.params[own.type][key][0] && y + gap <= spec.params[own.type][key][1]) { own.params[key] = round(y + gap, 3); continue; }   // the layer has a floor of its own, with its own bounce: it comes to where the stand has one
    flow.nodes.push({ id, type: 'block', enabled: true, params: { ...usual, form: body.form, x: fits('x', x), y: fits('y', y), z: fits('z', z), size: fits('size', (body.size || 2) / by), tall: fits('tall', (body.tall || 2) / by),
      turn: fits('turn', Math.hypot(ux, uy) < 1e-6 ? 0 : Math.atan2(-ux, uy) / RAD), lean: fits('lean', Math.asin(clamp(uz, -1, 1)) / RAD), gap }, drive: 'one', from: flow.output });
    flow.output = id;
  }
  return true;
}
