// Rooms of one floor and the walls between them. A room is the inside of its walls, so two neighbours stand a wall apart and a wall is what lies
// between two edges that face each other. A wall is moved with everything on it: the rooms of both sides, the doors, the windows.
// Pure geometry, node tests import it.
import { areaOf, boxOf, clamp, inPolygon, round } from './geometry.mjs';

const EPS = 1e-4, NEAR = .05;
export const LEAST = .6;   // a room is not made narrower than this by hand
const overlap = (a, b) => Math.min(a.to, b.to) - Math.max(a.from, b.from);
export const across = (axis, at, along) => (axis === 'x' ? [at, along] : [along, at]);

/** The edges of a room. ``axis`` — the wall's normal ('' — a slanting one), ``at`` — where it is on that axis, ``inner`` — on which side the room is. */
export function edgesOf(polygon) {
  return polygon.map((a, i) => {
    const b = polygon[(i + 1) % polygon.length], axis = Math.abs(a[0] - b[0]) < EPS ? 'x' : Math.abs(a[1] - b[1]) < EPS ? 'z' : '';
    if (!axis) return { i, axis, a, b };
    const k = axis === 'x' ? 0 : 1, at = a[k], from = Math.min(a[1 - k], b[1 - k]), to = Math.max(a[1 - k], b[1 - k]);
    return { i, axis, at, from, to, inner: inPolygon(...across(axis, at + .01, (from + to) / 2), polygon) ? 1 : -1 };
  });
}
const all = areas => areas.flatMap(r => edgesOf(r.polygon).filter(e => e.axis).map(e => ({ ...e, area: r.id })));
/** ``f`` looks at ``e`` from the other side of one wall. */
const faces = (e, f, wall) => f.axis === e.axis && f.inner === -e.inner && (e.at - f.at) * e.inner > -EPS && Math.abs(e.at - f.at) <= wall + NEAR && overlap(e, f) > NEAR;

/** The whole wall an edge belongs to: every edge that has to move with it. */
export function wallOf(areas, area, i, wall) {
  const edges = all(areas), first = edges.find(e => e.area === area && e.i === i);
  if (!first) return null;
  const set = [first];
  for (let n = 0; n < set.length; n++) for (const f of edges) if (!set.includes(f) && faces(set[n], f, wall)) set.push(f);
  return whole(set, wall);
}
function whole(set, wall) {
  const [e] = set, sides = set.flatMap(f => [f.at, set.some(g => g.inner === -f.inner && overlap(f, g) > NEAR) ? f.at : f.at - f.inner * wall]);
  const low = Math.min(...sides), high = Math.max(...sides);
  return { axis: e.axis, low, high, at: round((low + high) / 2, 4), from: Math.min(...set.map(f => f.from)), to: Math.max(...set.map(f => f.to)), edges: set, outer: set.every(f => f.inner === e.inner) };
}

/** The wall under a point, no farther than ``reach`` from it. */
export function wallAt(areas, x, z, wall, reach) {
  let best = null, far = reach;
  for (const e of all(areas)) {
    const [n, t] = e.axis === 'x' ? [x, z] : [z, x];
    if (t < e.from - NEAR || t > e.to + NEAR) continue;
    const out = (e.at - n) * e.inner, d = out < 0 ? -out : Math.max(0, out - wall);   // inside the wall itself the distance is none
    if (d < far) { far = d; best = e; }
  }
  return best && wallOf(areas, best.area, best.i, wall);
}

/** How far a wall may go each way: [down, up], the first is not above zero. */
export function room4(areas, w, wall) {
  let low = -1e4, high = 1e4;
  const edges = all(areas), held = new Set(w.edges.map(e => `${e.area}:${e.i}`)), shape = new Map(areas.map(r => [r.id, r.polygon]));
  const stop = (way, by) => { const v = Math.max(0, by); if (way > 0) high = Math.min(high, v); else low = Math.max(low, -v); };
  for (const e of w.edges) {
    for (const f of edges) {
      if (held.has(`${f.area}:${f.i}`) || f.axis !== e.axis || overlap(e, f) <= NEAR) continue;
      const ahead = (f.at - e.at) * e.inner;
      if (f.area === e.area && f.inner === -e.inner && ahead > 0) stop(e.inner, ahead - LEAST);         // the room would be no room
      else if (f.area !== e.area && f.inner === -e.inner && ahead <= 0) stop(-e.inner, -ahead - wall);  // a room on the other side of an empty place
    }
    const p = shape.get(e.area), k = e.axis === 'x' ? 0 : 1, n = p.length;
    for (const q of [p[(e.i + n - 1) % n][k], p[(e.i + 2) % n][k]]) if (Math.abs(q - e.at) > EPS) stop(Math.sign(q - e.at), Math.abs(q - e.at) - .1);  // the edges beside it do not turn over
  }
  return [low, high];
}

/** Doors and windows that stand in a wall. */
export const inWall = (openings, w) => openings.filter(o => o.axis === w.axis && o.at > w.low - NEAR && o.at < w.high + NEAR && o.along > w.from - NEAR && o.along < w.to + NEAR);

/** A wall moved by ``d``: what becomes different, by lists and ids. */
export function movedWall(areas, links, windows, w, d) {
  const out = { areas: {}, links: {}, windows: {} }, k = w.axis === 'x' ? 0 : 1;
  for (const e of w.edges) {
    const p = out.areas[e.area]?.polygon || areas.find(r => r.id === e.area).polygon.map(q => [...q]);
    for (const i of [e.i, (e.i + 1) % p.length]) p[i][k] = round(e.at + d, 4);
    out.areas[e.area] = { polygon: p };
  }
  for (const [name, list] of [['links', links], ['windows', windows]]) for (const o of inWall(list, w)) out[name][o.id] = { at: round(o.at + d, 4) };
  return out;
}

// ---- cutting and joining: rooms of right angles by the squares between their lines ------------------------------

export const straight = polygon => edgesOf(polygon).every(e => e.axis);
const lines = values => [...new Set(values.map(v => round(v, 4)))].sort((a, b) => a - b);

/** Every connected piece of the squares ``inside`` names, as a room of its own; a piece with a hole in it is refused (null). */
export function pieces(xs, zs, inside) {
  const X = lines(xs), Z = lines(zs), w = X.length - 1, h = Z.length - 1, on = new Map();
  for (let i = 0; i < w; i++) for (let j = 0; j < h; j++) if (X[i + 1] - X[i] > EPS && Z[j + 1] - Z[j] > EPS && inside((X[i] + X[i + 1]) / 2, (Z[j] + Z[j + 1]) / 2)) on.set(i * (h + 1) + j, 0);
  const out = [];
  for (const start of on.keys()) {
    if (on.get(start)) continue;
    const mark = out.length + 1, queue = [start], next = new Map();
    on.set(start, mark);
    let edges = 0;
    while (queue.length) {
      const c = queue.pop(), i = Math.floor(c / (h + 1)), j = c % (h + 1);
      for (const [di, dj, a, b] of [[0, -1, [i, j], [i + 1, j]], [1, 0, [i + 1, j], [i + 1, j + 1]], [0, 1, [i + 1, j + 1], [i, j + 1]], [-1, 0, [i, j + 1], [i, j]]]) {
        const n = (i + di) * (h + 1) + j + dj, there = i + di >= 0 && i + di < w && j + dj >= 0 && j + dj < h && on.has(n);
        if (there) { if (!on.get(n)) { on.set(n, mark); queue.push(n); } } else { edges++; next.set(a.join(), [...(next.get(a.join()) || []), b]); }
      }
    }
    const [first] = next.keys(), ring = [];
    let at = first, came = null;
    do {   // walked round once: where two squares touch by a corner only, the turn to the right keeps to this side
      const ways = next.get(at), [px, pz] = at.split(',').map(Number);
      const go = ways.length === 1 || !came ? ways[0] : ways.reduce((best, b) => (turnOf(came, [px, pz], b) < turnOf(came, [px, pz], best) ? b : best));
      ways.splice(ways.indexOf(go), 1); edges--;
      ring.push([X[px], Z[pz]]); came = [px, pz]; at = go.join();
    } while (at !== first && next.get(at)?.length);
    if (edges > 0) return null;
    out.push(ring.filter((p, n) => { const a = ring.at(n - 1), b = ring[(n + 1) % ring.length]; return !(a[0] === p[0] && p[0] === b[0]) && !(a[1] === p[1] && p[1] === b[1]); }));
  }
  return out;
}
const turnOf = (a, p, b) => { const s = (p[0] - a[0]) * (b[1] - p[1]) - (p[1] - a[1]) * (b[0] - p[0]); return s > 0 ? -1 : s < 0 ? 1 : 0; };

/** A room with a new wall across it: the rooms that come out, the biggest first; null — the wall does not divide it. */
export function split(polygon, axis, at, wall) {
  if (!straight(polygon)) return null;
  const k = axis === 'x' ? 0 : 1, cut = [at - wall / 2, at + wall / 2], values = [0, 1].map(n => polygon.map(p => p[n]).concat(n === k ? cut : []));
  const out = pieces(values[0], values[1], (x, z) => { const v = k ? z : x; return (v < cut[0] || v > cut[1]) && inPolygon(x, z, polygon); });
  if (!out || out.length < 2 || out.some(p => { const [x0, z0, x1, z1] = boxOf(p); return Math.min(x1 - x0, z1 - z0) < LEAST; })) return null;
  return out.sort((a, b) => areaOf(b) - areaOf(a));
}

/** Two neighbours without the wall between them; null — they do not make one plain room. */
export function joined(a, b, wall) {
  if (!straight(a) || !straight(b)) return null;
  const between = [];
  for (const e of edgesOf(a)) for (const f of edgesOf(b)) if (faces(e, f, wall)) {
    const from = Math.max(e.from, f.from), to = Math.min(e.to, f.to), low = Math.min(e.at, f.at), high = Math.max(e.at, f.at);
    between.push(e.axis === 'x' ? [low, from, high, to] : [from, low, to, high]);
  }
  if (!between.length) return null;
  const xs = [...a, ...b].map(p => p[0]).concat(between.flatMap(r => [r[0], r[2]])), zs = [...a, ...b].map(p => p[1]).concat(between.flatMap(r => [r[1], r[3]]));
  const out = pieces(xs, zs, (x, z) => inPolygon(x, z, a) || inPolygon(x, z, b) || between.some(r => x > r[0] && x < r[2] && z > r[1] && z < r[3]));
  return out?.length === 1 ? out[0] : null;
}

// ---- doors and windows in the walls --------------------------------------------------------------------------

/** The rooms on both sides of an opening: [the one with the smaller coordinate, the other]; '' — nothing is there. */
export function sides(areas, o, wall) {
  return [-1, 1].map(way => areas.find(r => inPolygon(...across(o.axis, o.at + way * (wall / 2 + NEAR), o.along), r.polygon))?.id || '');
}

/** The free stretch of the wall an opening may stand in: where both its sides look into the same rooms. */
export function stretch(areas, w, along) {
  const at = w.edges.filter(e => e.from <= along + EPS && e.to >= along - EPS);
  return at.length ? [Math.max(...at.map(e => e.from)), Math.min(...at.map(e => e.to))] : null;
}

/** Where an opening of a width stands when the hand is at ``along``; null — it does not fit here. */
export function seat(areas, w, along, width) {
  const free = stretch(areas, w, clamp(along, w.from, w.to));
  if (!free || free[1] - free[0] < width + .1) return null;
  return round(clamp(along, free[0] + width / 2 + .05, free[1] - width / 2 - .05), 3);
}

/** A rectangle drawn by hand, its sides put a wall apart from the rooms beside it. */
export function fitted(areas, [x0, z0, x1, z1], wall, reach) {
  const near = (v, axis, inner) => { let best = v, far = reach; for (const e of all(areas)) { if (e.axis !== axis) continue; const to = e.inner === inner ? e.at : e.at - e.inner * wall; if (Math.abs(to - v) < far) { far = Math.abs(to - v); best = to; } } return round(best, 3); };
  return [near(x0, 'x', 1), near(z0, 'z', 1), near(x1, 'x', -1), near(z1, 'z', -1)];
}
export const crosses = (a, b) => a[0] < b[2] - EPS && b[0] < a[2] - EPS && a[1] < b[3] - EPS && b[1] < a[3] - EPS;
