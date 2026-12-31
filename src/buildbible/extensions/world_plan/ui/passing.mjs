// What a check of a plan gives to the page: where a body has been, its way with the heights of the stairs, and a step of one who walks by hand.
// There is no page in it, so it is checked by itself.
import { floorAt } from './plan.mjs';

/** The squares of one floor: ``at(x, z)`` — 2: the body gets there, 1: there is room but no way, 0: something stands there. */
export function maskOf({ seen, lost }) {
  const { x, z, cell, w, rows } = seen, h = rows.length, data = new Uint8Array(w * h);
  const lay = (all, value) => {
    let row = '';
    all.forEach((said, j) => {   // an empty word: the row is as the one before it
      row = said || row;
      for (let k = row.length - 1, i = 0; k >= 0; k--, i += 4) { const four = parseInt(row[k], 16); for (let b = 0; b < 4 && i + b < w; b++) if (four >> b & 1) data[j * w + i + b] = value; }
    });
  };
  lay(lost, 1); lay(rows, 2);
  return { x, z, cell, w, h, data, at: (px, pz) => { const i = Math.floor((px - x) / cell), j = Math.floor((pz - z) / cell); return i < 0 || j < 0 || i >= w || j >= h ? 0 : data[j * w + i]; } };
}

/** The way of a route as points with heights: over a stair it goes by the steps. */
export function wayOf(route, plan, ground = () => 0) {
  const out = [], stairs = new Map((plan?.stairs || []).map(s => [s.id, s]));
  for (const part of route?.parts || []) {
    const stair = stairs.get(part.over);
    if (stair) {
      const last = out.at(-1), path = !last || Math.hypot(last.x - stair.path[0][0], last.z - stair.path[0][2]) + Math.abs(last.y - stair.path[0][1]) <= Math.hypot(last.x - stair.path.at(-1)[0], last.z - stair.path.at(-1)[2]) + Math.abs(last.y - stair.path.at(-1)[1]) ? stair.path : [...stair.path].reverse();
      path.forEach(([x, y, z], i) => out.push({ x, y, z, level: i < path.length / 2 ? last?.level ?? part.level : part.level, stair: stair.id }));
    }
    for (const [x, z] of part.points) out.push({ x, z, y: plan ? floorAt(plan, part.level, x, z) : ground(x, z) ?? 0, level: part.level });
  }
  let far = 0;
  out.forEach((p, i) => { if (i) far += Math.hypot(p.x - out[i - 1].x, p.z - out[i - 1].z, p.y - out[i - 1].y); p.far = far; });
  return out;
}

/** Where one who has gone ``far`` metres of a way is, and which way they look. */
export function placeOn(way, far) {
  if (!way.length) return null;
  let i = way.findIndex(p => p.far > far);
  if (i < 0) i = way.length - 1;
  const b = way[i], a = way[Math.max(0, i - 1)], long = b.far - a.far, t = long ? Math.min(1, Math.max(0, (far - a.far) / long)) : 1;
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, z: a.z + (b.z - a.z) * t, level: t < .5 ? a.level : b.level, stair: a.stair && b.stair ? b.stair : '', yaw: Math.atan2(b.x - a.x, b.z - a.z), done: far >= way.at(-1).far };
}

/** How far it is free ahead, in metres. */
export function freeAhead(mask, x, z, yaw, most = 12) {
  const dx = Math.sin(yaw), dz = Math.cos(yaw);
  for (let d = 0; d < most; d += mask.cell / 2) if (!mask.at(x + dx * d, z + dz * d)) return d;
  return most;
}

const NEAR = .5;
/** One step by hand. ``masks``: a mask for every floor. A wall lets one slide along it, a stair takes one who walks onto it. */
export function stepOf(me, by, masks, plan) {
  const dx = Math.sin(me.yaw) * by, dz = Math.cos(me.yaw) * by;
  if (me.on) {   // on a stair: forward and back along its line
    const { way } = me.on, at = placeOn(way, me.on.far), same = Math.cos(at.yaw - me.yaw) >= 0 ? 1 : -1, far = me.on.far + same * by, end = far <= 0 ? way[0] : far >= way.at(-1).far ? way.at(-1) : null;
    if (end) { const m = masks[end.level], out = nearest(m, end.x, end.z); return { ...me, on: null, level: end.level, x: out[0], z: out[1], y: floorAt(plan, end.level, ...out) }; }
    const p = placeOn(way, far);
    return { ...me, on: { way, far }, x: p.x, y: p.y, z: p.z, level: p.level };
  }
  for (const s of plan?.stairs || []) {
    if (!s.levels?.includes(me.level) || !(s.path?.length > 1)) continue;
    const down = s.path.at(-1), up = s.path[0], fromStart = Math.abs(up[1] - me.y) < .4 && Math.hypot(up[0] - me.x, up[2] - me.z) < NEAR + .4, fromEnd = Math.abs(down[1] - me.y) < .4 && Math.hypot(down[0] - me.x, down[2] - me.z) < NEAR + .4;
    if (!fromStart && !fromEnd) continue;
    const path = fromStart ? s.path : [...s.path].reverse(), other = s.levels.find(l => l !== me.level), into = Math.atan2(path[1][0] - path[0][0], path[1][2] - path[0][2]);
    if (by <= 0 || Math.cos(into - me.yaw) < .5 || !masks[other]) continue;
    const way = wayOf({ parts: [{ level: other, over: s.id, points: [] }] }, { ...plan, stairs: [{ ...s, path }] });
    way.forEach((p, i) => { p.level = i < way.length / 2 ? me.level : other; });
    return { ...me, on: { way, far: Math.min(by, .05) }, x: way[0].x, y: way[0].y, z: way[0].z };
  }
  for (const [x, z] of [[me.x + dx, me.z + dz], [me.x + dx, me.z], [me.x, me.z + dz]]) {
    if (masks[me.level]?.at(x, z)) return { ...me, x, z, y: plan ? floorAt(plan, me.level, x, z) : me.y };
    const beside = plan && Object.keys(masks).find(l => l !== me.level && masks[l].at(x, z) && Math.abs(floorAt(plan, l, x, z) - me.y) < .4);   // through a door to the yard
    if (beside) return { ...me, x, z, level: beside, y: floorAt(plan, beside, x, z) };
  }
  return me;
}

/** The free place nearest to a point. */
export function nearest(mask, x, z, most = 2) {
  if (!mask || mask.at(x, z)) return [x, z];
  for (let r = mask.cell; r < most; r += mask.cell) for (let a = 0; a < 24; a++) { const p = [x + Math.cos(a / 12 * Math.PI) * r, z + Math.sin(a / 12 * Math.PI) * r]; if (mask.at(...p)) return p; }
  return [x, z];
}
