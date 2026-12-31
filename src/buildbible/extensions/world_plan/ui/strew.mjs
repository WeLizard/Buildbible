// How several things are put at once: along a line, by a brush, with the back to a wall. Plain geometry: node tests import it.
import { round } from './geometry.mjs';

const MOST = 200;   // of one line: a slip of the hand does not cover the map

/** What a thing takes across its front and along it: the front of the model may be its narrow side (``turn``). */
export const spanOf = ({ size: [w, , d], turn = 0 }) => (turn ? [d, w] : [w, d]);

/** Middles of things that stand side by side from one end of a line to the other: ``wide`` each, ``gap`` between them. One at least. */
export function rowOf([ax, az], [bx, bz], wide, gap = 0) {
  const far = Math.hypot(bx - ax, bz - az), step = Math.max(.05, wide + gap), n = Math.min(MOST, Math.max(1, Math.floor((far + gap) / step + 1e-6))), [ux, uz] = far ? [(bx - ax) / far, (bz - az) / far] : [1, 0];
  return Array.from({ length: n }, (_, i) => { const t = far < wide ? far / 2 : wide / 2 + i * step; return [round(ax + ux * t, 3), round(az + uz * t, 3)]; });
}
/** The turn of a thing that looks aside from a line: to the right of the one who goes along it (1) or to the left (-1). */
export const facing = ([ax, az], [bx, bz], side = 1) => round((Math.atan2(side * (bz - az), -side * (bx - ax)) * 180 / Math.PI + 360) % 360, 1);

/** The nearest wall of a room: the point on it, how far it is and the turn of a thing that stands with its back to it. */
export function toWall(polygon, x, z) {
  const around = polygon.reduce((s, [ax, az], i) => { const [bx, bz] = polygon[(i + 1) % polygon.length]; return s + ax * bz - bx * az; }, 0);
  let best = null;
  polygon.forEach(([ax, az], i) => {
    const [bx, bz] = polygon[(i + 1) % polygon.length], run = Math.hypot(bx - ax, bz - az); if (run < .1) return;
    const ux = (bx - ax) / run, uz = (bz - az) / run, t = Math.min(run, Math.max(0, (x - ax) * ux + (z - az) * uz)), px = ax + ux * t, pz = az + uz * t, far = Math.hypot(px - x, pz - z), [nx, nz] = around > 0 ? [-uz, ux] : [uz, -ux];
    if (!best || far < best.far) best = { far, x: px, z: pz, nx, nz, ux, uz, t, run, yaw: round((Math.atan2(nx, nz) * 180 / Math.PI + 360) % 360, 1) };
  });
  return best;
}
/** The place of a thing by that wall: its back a finger from it, its sides within it. */
export function seated(wall, [wide, deep]) {
  if (wall.run < wide) return null;
  const by = Math.min(wall.run - wide / 2, Math.max(wide / 2, wall.t)) - wall.t;
  return { x: round(wall.x + wall.ux * by + wall.nx * (deep / 2 + .02), 3), z: round(wall.z + wall.uz * by + wall.nz * (deep / 2 + .02), 3), yaw: wall.yaw };
}

/** New places under the brush. ``share`` 0…1 — how closely they stand; ``taken``: [x, z, r] of those already strewn; ``reach``: half the width of every thing of the
 *  set; ``free(x, z, r)`` — whether a thing may stand there. → [x, z, which] */
export function strew([cx, cz], radius, share, taken, reach, free = () => true, dice = Math.random) {
  const out = [], all = [...taken], wide = 3.4 - 2.4 * share;
  for (let i = 0; i < 48; i++) {
    const which = Math.floor(dice() * reach.length), r = reach[which], a = dice() * Math.PI * 2, far = radius * Math.sqrt(dice()), x = cx + Math.cos(a) * far, z = cz + Math.sin(a) * far;
    if (all.some(([px, pz, pr]) => Math.hypot(px - x, pz - z) < (r + pr) * wide) || !free(x, z, r)) continue;
    all.push([x, z, r]); out.push([round(x), round(z), which]);
  }
  return out;
}
