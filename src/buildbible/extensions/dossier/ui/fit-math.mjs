// The geometry of the fitting room: what a body measures, where a thing sits on it, whether it goes into the body and how it is moved apart.
// Nothing here knows of a screen: points and triangles are plain numbers in metres, Y up. A body is measured looking to +Z; ``front`` is how
// far the model is turned from that, in radians about Y. A thing stands by the middle of its box: ``pose = {c: [x, y, z], turn: [x, y, z]
// in degrees (R = Rx · Ry · Rz), size}``.

const RAD = Math.PI / 180, clamp = (v, a, b) => Math.min(b, Math.max(a, v)), add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k], long = v => Math.hypot(v[0], v[1], v[2]);
const round = angle => { const a = ((angle % 360) + 540) % 360 - 180; return a === -180 ? 180 : a; };

/** The nine numbers of a turn, row by row. */
export function matrixOf([x, y, z]) {
  const [a, b, c, d, e, f] = [Math.cos(x * RAD), Math.sin(x * RAD), Math.cos(y * RAD), Math.sin(y * RAD), Math.cos(z * RAD), Math.sin(z * RAD)];
  return [c * e, -c * f, d, a * f + b * e * d, a * e - b * f * d, -b * c, b * f - a * e * d, b * e + a * f * d, a * c];
}
/** The turn, in the order a pose keeps it, of a thing leaned by ``lean`` about its own X and then turned about Y. */
function leaned(lean, about) {
  const [c, s, a, b] = [Math.cos(about), Math.sin(about), Math.cos(lean * RAD), Math.sin(lean * RAD)];   // Ry · Rx
  return [Math.atan2(b, c * a), Math.asin(clamp(s * a, -1, 1)), Math.atan2(-s * b, c)].map(v => round(v / RAD));
}
const turned = (m, [x, y, z]) => [m[0] * x + m[1] * y + m[2] * z, m[3] * x + m[4] * y + m[5] * z, m[6] * x + m[7] * y + m[8] * z];

/** The same turn told nearest to ``was``: a handle that passes a quarter does not turn all three numbers over. */
export function likeTurn([x, y, z], was) {
  const far = t => t.reduce((s, v, k) => s + Math.abs(round(v - was[k])), 0);
  return [[x, y, z], [x + 180, 180 - y, z + 180]].map(t => t.map(round)).sort((a, b) => far(a) - far(b))[0];
}
/** How many metres one unit of a model is: files come in metres, centimetres and millimetres. ``height`` — how tall its owner is, when the card tells. */
export function unitOf(tall, height = 0) {
  const real = height > 0 ? height : tall > 30 ? 1.7 : tall;
  return [1, .01, .001].reduce((a, b) => (Math.abs(Math.log(tall * b / real)) < Math.abs(Math.log(tall * a / real)) ? b : a));
}

/** Where the zero of the file stands when its middle ``mid`` (in the units of the file) stands at ``c``, and back. */
export const originOf = ({ c, turn, size }, mid) => add(c, turned(matrixOf(turn), mid), -size);
export const centreOf = ({ at, turn, size }, mid) => add(at, turned(matrixOf(turn), mid), size);

/** Points of a thing — given about the middle of its box — where they stand in the body's metres. */
export function placed(points, { c, turn, size }) {
  const m = matrixOf(turn), out = new Float32Array(points.length);
  for (let i = 0; i < points.length; i += 3) {
    const p = turned(m, [points[i], points[i + 1], points[i + 2]]);
    out[i] = c[0] + p[0] * size; out[i + 1] = c[1] + p[1] * size; out[i + 2] = c[2] + p[2] * size;
  }
  return out;
}

/** Points spread evenly over a surface, with the way each looks: big faces of a simple model get as many as the small ones of a rich one.
 *  ``middle`` is taken away from them. */
export function spread(triangles, count, middle = [0, 0, 0]) {
  const n = triangles.length / 9, areas = new Float64Array(n + 1), look = new Float32Array(n * 3);
  for (let i = 0; i < n; i += 1) {
    const [ax, ay, az, bx, by, bz, cx, cy, cz] = triangles.subarray(i * 9, i * 9 + 9), [ux, uy, uz, vx, vy, vz] = [bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az], x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx, area = Math.hypot(x, y, z);
    areas[i + 1] = areas[i] + area; look.set(area ? [x / area, y / area, z / area] : [0, 0, 0], i * 3);
  }
  const points = new Float32Array(count * 3), normals = new Float32Array(count * 3);
  for (let i = 0, at = 0; i < count && n; i += 1) {
    const aim = (i + .5) / count * areas[n];
    while (at < n - 1 && areas[at + 1] < aim) at += 1;
    let u = (i * .7548776662466927) % 1, v = (i * .5698402909980532) % 1;
    if (u + v > 1) { u = 1 - u; v = 1 - v; }
    for (let k = 0; k < 3; k += 1) {
      const a = triangles[at * 9 + k];
      points[i * 3 + k] = a + (triangles[at * 9 + 3 + k] - a) * u + (triangles[at * 9 + 6 + k] - a) * v - middle[k];
      normals[i * 3 + k] = look[at * 3 + k];
    }
  }
  return { points, normals };
}

// ---- the body ----
const SLICES = 64, BINS = 96;

/** What a body measures, by points spread over it: ``{tall, floor, front, x, neck, crotch, skull, head, collar, torso, hips, hands, feet, reach}``, all
 *  looking to +Z. ``neck`` — how high the neck is, as a share of the height from the top, 0 when it is not seen; ``bones`` — ``{head, hand_l, hand_r}``,
 *  where the skeleton has them. */
export function measure(points, { front = 0, neckAt = () => 0, bones = {} } = {}) {
  const n = points.length / 3, sin = Math.sin(-front), cos = Math.cos(-front), p = new Float32Array(points.length);
  let low = Infinity, high = -Infinity;
  for (let i = 0; i < points.length; i += 3) {
    p[i] = points[i] * cos + points[i + 2] * sin; p[i + 1] = points[i + 1]; p[i + 2] = points[i + 2] * cos - points[i] * sin;
    low = Math.min(low, p[i + 1]); high = Math.max(high, p[i + 1]);
  }
  const tall = Math.max(high - low, 1e-6), xs = Array.from({ length: n }, (_, i) => p[i * 3]).sort((a, b) => a - b), x = xs[n >> 1] || 0, bin = tall * 1.5 / BINS;
  const slices = Array.from({ length: SLICES }, () => []);
  for (let i = 0; i < points.length; i += 3) slices[clamp(Math.floor((p[i + 1] - low) / tall * SLICES), 0, SLICES - 1)].push(i);
  /** The part of a slice the middle of the body goes through, without the arms and the legs beside it; null where there is a gap in the middle. */
  const core = slices.map(list => {
    const filled = new Map();   // a strip of the slice → from where to where it goes front to back
    for (const i of list) { const b = Math.round((p[i] - x) / bin), s = filled.get(b); if (s) { s[0] = Math.min(s[0], p[i + 2]); s[1] = Math.max(s[1], p[i + 2]); } else filled.set(b, [p[i + 2], p[i + 2]]); }
    if (![-1, 0, 1].every(b => filled.has(b))) return null;
    const deep = b => { const s = filled.get(b); return s ? s[1] - s[0] : 0; }, most = Math.max(...[-2, -1, 0, 1, 2].map(deep));
    // outwards from the middle: three empty strips are the end, and so is a valley with a thick thing behind it — an arm pressed to the body
    const reach = way => {
      let b = 0, thin = most, at = 0;
      for (let k = 1, gap = 0; gap < 3; k += 1) {
        const d = deep(k * way);
        if (d < thin) { thin = d; at = k; } else if (thin < most * .3 && d > Math.max(thin * 2, most * .3)) return (at - 1) * way;
        if (filled.has(k * way)) { b = k * way; gap = 0; } else gap += 1;
      }
      return b;
    };
    const from = x + (reach(-1) - .5) * bin, to = x + (reach(1) + .5) * bin, inner = list.filter(i => p[i] >= from && p[i] <= to), z = inner.map(i => p[i + 2]).sort((a, b) => a - b), at = share => z[Math.min(z.length - 1, Math.floor(z.length * share))];
    const wide = inner.map(i => p[i]);
    return { x0: Math.min(...wide), x1: Math.max(...wide), z0: at(.03), z1: at(.97) };
  });
  const level = y => clamp(Math.floor((y - low) / tall * SLICES), 0, SLICES - 1), height = k => low + (k + .5) / SLICES * tall;
  /** The box round the middle of the body between two heights; ``share`` — the width most of it keeps, so that one slice with an arm does not count. */
  const between = (a, b, share = 1) => {
    const list = core.slice(level(Math.min(a, b)), level(Math.max(a, b)) + 1).filter(Boolean);
    if (!list.length) return { x, z: 0, w: tall * .2, d: tall * .15, z0: -tall * .075, z1: tall * .075 };
    const pick = (key, sign) => { const all = list.map(s => s[key]).sort((u, v) => (u - v) * sign); return all[Math.min(all.length - 1, Math.floor((all.length - 1) * share))]; };
    const x0 = pick('x0', -1), x1 = pick('x1', 1), z0 = pick('z0', -1), z1 = pick('z1', 1);
    return { x: (x0 + x1) / 2, z: (z0 + z1) / 2, w: x1 - x0, d: z1 - z0, z0, z1 };
  };

  const rows = 50, from = Array(rows).fill(Infinity), to = Array(rows).fill(-Infinity);
  for (let i = 0; i < points.length; i += 3) { const k = clamp(Math.floor((high - p[i + 1]) / tall * rows), 0, rows - 1); from[k] = Math.min(from[k], p[i]); to[k] = Math.max(to[k], p[i]); }
  const seen = neckAt(from.map((a, k) => Math.max(0, to[k] - a))), head0 = bones.head && bones.head[1] > low + tall * .3 ? bones.head[1] : 0;
  let neck = head0 || high - (seen || .3) * tall;
  /** The end of an arm held away from the body, or null when the arm hangs: the farthest the body reaches to a side. The side of a big head
   *  reaches far too, but it is round and an arm is thin there. */
  const trunk = between(low + tall * .3, low + tall * .55, .5), half = trunk.w / 2, held = [1, -1].map(side => {
    const strip = (from, to, ok) => { const got = []; for (let i = 0; i < points.length; i += 3) { const out = (p[i] - trunk.x) * side; if (out > from && out <= to && ok(p[i + 1])) got.push(i); } return got; };
    const high_ = y => y > low + tall * .25 && y < low + tall * .92, far = strip(half, Infinity, high_).reduce((m, i) => Math.max(m, (p[i] - trunk.x) * side), 0);
    if (far < half + tall * .12) return null;
    const heights = list => list.map(i => p[i + 1]).sort((a, b) => a - b), end = heights(strip(far - tall * .012, far, high_)), mid = end[end.length >> 1], beside = y => Math.abs(y - mid) < tall * .1;
    const tip = strip(far - tall * .05, far, beside), ys = heights(tip);
    if (ys[Math.floor(ys.length * .95)] - ys[Math.floor(ys.length * .05)] > tall * .14) return null;
    const arm = heights(strip(far - tall * .12, far - tall * .05, beside));
    return { hand: [0, 1, 2].map(k => tip.reduce((s, i) => s + p[i + k], 0) / tip.length), top: arm.length > 9 ? arm[Math.floor(arm.length * .97)] : -Infinity };
  });
  // the head begins over the arms held level: a collar often hides the neck itself
  if (!head0) neck = Math.max(neck, ...held.filter(Boolean).map(a => a.top));
  const headBox = between(neck + (high - neck) * .15, high, .5), up = core.map((s, k) => (s && s.x1 - s.x0 > headBox.w * .35 ? k : -1));
  // the ears stand higher than the skull, and between them there is nothing in the middle
  const skull = Math.min(high, height(Math.max(level(neck), ...up)) + tall / SLICES / 2), head = between(neck + (skull - neck) * .15, skull - (skull - neck) * .1, .9);
  const under = core.findLastIndex((s, k) => !s && k > 0 && !core[k - 1] && height(k) < neck - tall * .12), legs = height(under) + tall / SLICES / 2 - low;
  const crotch = low + (legs > (neck - low) * .14 && legs < (neck - low) * .7 ? legs : (neck - low) * .4);   // legs that touch, or a skirt, show no crotch
  const torso = between(crotch + (neck - crotch) * .2, neck - (neck - crotch) * .15, .6), waist = crotch + (neck - crotch) * .25, hips = between(waist - tall * .02, waist + tall * .02, .6), throat = between(neck - tall * .01, neck + tall * .03, .4);
  const collar = { ...throat, w: Math.min(throat.w, head.w, torso.w * .9) };

  // an arm that hangs ends where it is farthest from its shoulder; what stands beside the legs lower down is a leg
  const hand = side => {
    if (held[side > 0 ? 0 : 1]) return held[side > 0 ? 0 : 1].hand;
    const shoulder = [torso.x + side * torso.w / 2, neck - tall * .05], out = [];
    for (let i = 0; i < points.length; i += 3) if ((p[i] - torso.x) * side > torso.w * .56 && p[i + 1] > crotch - tall * .1 && p[i + 1] < neck + tall * .15) out.push([Math.hypot(p[i] - shoulder[0], p[i + 1] - shoulder[1]), i]);
    if (out.length < 4) return [torso.x + side * torso.w * .62, crotch + tall * .04, torso.z];
    const far = out.reduce((m, o) => Math.max(m, o[0]), 0), tip = out.filter(o => o[0] > far - tall * .045), mid = [0, 1, 2].map(k => tip.reduce((s, o) => s + p[o[1] + k], 0) / tip.length);
    return mid;
  };
  const inFront = b => b && [b[0] * cos + b[2] * sin, b[1], b[2] * cos - b[0] * sin];
  const soles = slices.slice(0, Math.ceil(SLICES * .08)).flat(), feet = soles.reduce((b, i) => ({ x0: Math.min(b.x0, p[i]), x1: Math.max(b.x1, p[i]), z0: Math.min(b.z0, p[i + 2]), z1: Math.max(b.z1, p[i + 2]) }), { x0: Infinity, x1: -Infinity, z0: Infinity, z1: -Infinity });
  return { tall, floor: low, front, x, neck, crotch, skull, waist, head, collar, torso, hips, feet, reach: xs[n - 1] ?? 0,
    hands: { l: inFront(bones.hand_l) || hand(1), r: inFront(bones.hand_r) || hand(-1) } };
}

// ---- a thing on its place ----

/** Where a thing of the box ``[w, h, d]`` sits by itself: a start he moves on from. ``share`` — how tall it is against the body when its words
 *  tell, ``nth`` — which it is of those in one place. What cannot go round a body — a flat or a long thing — is not blown up until it does: it
 *  hangs at the belt, a flat one on the head lies on the forehead. */
export function settle(place, [w, h, d], b, { share = 0, nth = 0 } = {}) {
  const t = b.tall, trunk = b.neck - b.crotch, most = Math.max(w, h, d, 1e-9), fit = v => Math.min(v, 1.2 * t / most);   // nothing worn is larger than who wears it
  let size, c, back = 0, lean = 0;
  if (place.id === 'waist' && d < w * .45) {
    size = (share || .13) * t / most;
    c = [b.hips.x + b.hips.w * .3, b.waist - h * size / 2, b.hips.z1 + d * size / 2];
  } else if (place.id === 'head' && d < w * .3) {
    size = fit(b.head.w * .9 / w);
    c = [b.head.x, b.skull - (b.skull - b.neck) * .22, b.head.z1 + t * .008 - d * size / 2];
  } else if (place.id === 'head') {
    size = fit(b.head.w * 1.1 / w);
    const brim = b.skull - (b.skull - b.neck) * .42, y = Math.max(brim + h * size / 2, b.skull + t * .008 - h * size / 2);
    c = [b.head.x, y, d > w * 1.15 ? b.head.z0 - t * .008 + d * size / 2 : b.head.z];   // a peak looks forward, the cap itself stays on the head
  } else if (place.id === 'face') {
    size = fit(b.head.w * .98 / w);
    c = [b.head.x, b.neck + (b.skull - b.neck) * .5, b.head.z1 + t * .012 - d * size / 2];
  } else if (place.id === 'neck' && h > w * 1.4) {   // a tie hangs down the chest
    size = fit(trunk * .6 / h);
    c = [b.collar.x, b.neck - h * size / 2, b.torso.z1 + d * size / 2];
  } else if (place.id === 'neck' && d < h * .6 && h > w * .7) {   // a ring made standing up — a chain, headphones — lies down round the neck, its top goes behind
    size = fit(Math.min(b.head.w * .85, b.collar.w * 1.6) / w); lean = -75;
    c = [b.collar.x, b.neck - (h * .26 + d * .97) * size * .4, b.collar.z];
  } else if (place.id === 'neck') {
    size = fit(Math.max(b.collar.w, b.head.w * .35) * 1.3 / w);
    c = [b.collar.x, b.neck - h * size * .15, b.collar.z];
  } else if (place.id === 'body' && d < w * .12) {   // an apron cut out of one sheet hangs before the chest
    size = fit(b.torso.w * 1.15 / w);
    c = [b.torso.x, b.neck + t * .015 - h * size / 2, b.torso.z1 + d * size / 2 + t * .008];
  } else if (place.id === 'body') {
    size = fit(Math.max(b.torso.w * 1.15 / w, b.torso.d * 1.15 / d));
    c = [b.torso.x, b.neck + t * .015 - h * size / 2, b.torso.z];
  } else if (place.way === 'wrap') {
    size = fit(Math.max(b.hips.w * 1.08 / w, b.hips.d * 1.08 / d));
    c = [b.hips.x, b.waist, b.hips.z];
  } else if (place.id === 'tail') {
    size = (share || .14) * t / most;
    c = [b.hips.x, b.crotch + t * .05, b.hips.z0 - d * size / 2];
  } else if (place.way === 'back') {
    size = fit(Math.min(trunk * .95 / h, b.torso.w * 1.15 / w)); back = 180;
    c = [b.torso.x, b.neck - t * .03 - h * size / 2, b.torso.z0 - d * size / 2];
  } else if (place.way === 'side') {
    const strap = h > w * 1.25;
    size = strap ? trunk * 1.1 / h : (share || .24) * t / most;
    c = strap ? [b.torso.x + b.torso.w * .2, b.neck + t * .01 - h * size / 2, b.torso.z] : [b.torso.x + b.torso.w / 2 + d * size / 2, b.crotch + t * .02, b.torso.z];
  } else if (place.way === 'hold') {
    const [x, y, z] = b.hands[place.side === 'l' ? 'l' : 'r'], tall = share || .14, second = [w, h, d].sort((u, v) => v - u)[1];
    size = tall * t / most;
    // a stick and a bag hang from the hand, a small tool lies in it
    const hangs = tall >= .4 || (tall >= .15 && second > most * .45);
    c = [x + (place.side === 'l' ? 1 : -1) * nth * t * .02, hangs ? Math.max(b.floor + h * size / 2, y + (tall >= .4 ? t * .03 : t * .005) - h * size / 2) : y, z + nth * t * .06];
  } else if (place.way === 'feet') {
    size = fit((b.feet.x1 - b.feet.x0) * 1.06 / w);
    c = [(b.feet.x0 + b.feet.x1) / 2, b.floor + h * size / 2, (b.feet.z0 + b.feet.z1) / 2];
  } else {
    size = (share || .25) * t / most;
    c = [b.reach + t * .05 + w * size / 2, b.floor + h * size / 2, nth * t * .3];
  }
  const sin = Math.sin(b.front), cos = Math.cos(b.front);
  return { c: [c[0] * cos + c[2] * sin, c[1], c[2] * cos - c[0] * sin], turn: lean ? leaned(lean, b.front) : [0, round(back + b.front / RAD), 0], size };
}

/** Where a thing stands when it is put on for the first time. ``mid`` — the middle of its box in its own file: a thing that was modelled on this
 *  very body is in its place already, and it is left there. */
export function first(place, box, mid, b, more) {
  const pose = settle(place, box, b, more), far = long(add(mid, pose.c, -1));
  return far < b.tall * .2 && pose.size > .5 && pose.size < 2 && place.way !== 'floor' ? { c: [...mid], turn: [0, 0, 0], size: 1 } : pose;
}

/** The same place on another body: everything is counted from the floor it stands on. ``body`` and ``item.body`` — ``{tall, floor}``. */
export function scaled(item, body) {
  if (!item.body) return item;
  const k = body.tall / item.body.tall;
  return Math.abs(k - 1) < .001 && Math.abs(body.floor - item.body.floor) < body.tall * .001 ? item
    : { ...item, at: [item.at[0] * k, body.floor + (item.at[1] - item.body.floor) * k, item.at[2] * k], size: item.size * k };
}

/** Which bone carries a place: the shortest name that says so, for a hand the one of its side. */
export function boneFor(place, names) {
  const words = name => name.replace(/([a-z])([A-Z])/g, '$1_$2').toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
  const sideOf = list => (list.some(w => w === 'l' || w === 'left') ? 'l' : list.some(w => w === 'r' || w === 'right') ? 'r' : '');
  for (const wanted of place.bones || []) {
    const like = `_${words(wanted).join('_')}_`, found = names.filter(n => { const list = words(n); return `_${list.join('_')}_`.includes(like) && (!place.side || sideOf(list) === place.side); });
    if (found.length) return found.sort((a, b) => a.length - b.length || (a < b ? -1 : 1))[0];
  }
  return '';
}

// ---- a thing inside the body ----

/** A closed surface that tells whether a point is inside it and how far from there to the outside. ``triangles`` — nine numbers each. A ray is
 *  sent both ways along each axis: a point is inside when two of the three axes say so, so a small hole does not turn the answer over. */
export class Solid {
  constructor(triangles, cells = 0) {
    this.t = triangles;
    const n = triangles.length / 9, g = this.g = cells || clamp(Math.round(Math.sqrt(n / 3)), 8, 160), lo = this.lo = [Infinity, Infinity, Infinity], hi = this.hi = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < triangles.length; i += 3) for (let k = 0; k < 3; k += 1) { const v = triangles[i + k]; if (v < lo[k]) lo[k] = v; if (v > hi[k]) hi[k] = v; }
    this.step = [0, 1, 2].map(k => (hi[k] - lo[k]) / g || 1e-9);
    // the triangles over each square of a net laid across the axis: where each square begins in one long list
    this.nets = [0, 1, 2].map(axis => {
      const u = (axis + 1) % 3, v = (axis + 2) % 3, start = new Uint32Array(g * g + 1), spans = new Uint16Array(n * 4);
      for (let i = 0; i < n; i += 1) {
        const at = i * 9, cell = (k, how) => clamp(Math.floor((how(triangles[at + k], triangles[at + 3 + k], triangles[at + 6 + k]) - lo[k]) / this.step[k]), 0, g - 1);
        spans.set([cell(u, Math.min), cell(u, Math.max), cell(v, Math.min), cell(v, Math.max)], i * 4);
        for (let a = spans[i * 4]; a <= spans[i * 4 + 1]; a += 1) for (let b = spans[i * 4 + 2]; b <= spans[i * 4 + 3]; b += 1) start[a * g + b + 1] += 1;
      }
      for (let i = 0; i < g * g; i += 1) start[i + 1] += start[i];
      const list = new Uint32Array(start[g * g]), fill = start.slice();
      for (let i = 0; i < n; i += 1) for (let a = spans[i * 4]; a <= spans[i * 4 + 1]; a += 1) for (let b = spans[i * 4 + 2]; b <= spans[i * 4 + 3]; b += 1) { list[fill[a * g + b]] = i; fill[a * g + b] += 1; }
      return { u, v, start, list };
    });
  }

  /** The shortest way out along an axis, ``[x, y, z]``, or null for a point outside. */
  out(x, y, z) {
    const { t, lo, hi, step, g } = this, p = [x + step[0] * 1.37e-4, y + step[1] * 1.91e-4, z + step[2] * 2.23e-4];   // never quite on an edge two triangles share
    if (p.some((v, k) => v <= lo[k] || v >= hi[k])) return null;
    let said = 0, best = Infinity, way = null;
    for (let axis = 0; axis < 3; axis += 1) {
      const { u, v, start, list } = this.nets[axis], cell = clamp(Math.floor((p[u] - lo[u]) / step[u]), 0, g - 1) * g + clamp(Math.floor((p[v] - lo[v]) / step[v]), 0, g - 1);
      let before = 0, after = 0, near = Infinity, side = 0;
      for (let i = start[cell]; i < start[cell + 1]; i += 1) {
        const at = list[i] * 9, au = t[at + u] - p[u], av = t[at + v] - p[v], bu = t[at + 3 + u] - p[u], bv = t[at + 3 + v] - p[v], cu = t[at + 6 + u] - p[u], cv = t[at + 6 + v] - p[v];
        const wa = bu * cv - bv * cu, wb = cu * av - cv * au, wc = au * bv - av * bu, all = wa + wb + wc;
        if (!all || (wa < 0) !== (all < 0) || (wb < 0) !== (all < 0) || (wc < 0) !== (all < 0)) continue;
        const far = (wa * t[at + axis] + wb * t[at + 3 + axis] + wc * t[at + 6 + axis]) / all - p[axis];
        if (far > 0) after += 1; else before += 1;
        if (Math.abs(far) < near) { near = Math.abs(far); side = far > 0 ? 1 : -1; }
      }
      if (before % 2 && after % 2) { said += 1; if (near < best) { best = near; way = [0, 0, 0]; way[axis] = near * side; } }
    }
    return said >= 2 ? way : null;
  }
}

/** The outside of what is worn round the body, seen from its middle: a lining under the skin is hidden, the outside under it is a hole in the cap.
 *  The underside does not count, a cap closed from below has it inside the head. */
export function outside({ points, normals }) {
  const out = [];
  for (let i = 0; i < points.length; i += 3) {
    const r = Math.hypot(points[i], points[i + 1], points[i + 2]) || 1e-9, facing = (points[i] * normals[i] + points[i + 1] * normals[i + 1] + points[i + 2] * normals[i + 2]) / r;
    if (facing > .5 && points[i + 1] > r * -.6) out.push(points[i], points[i + 1], points[i + 2]);
  }
  return new Float32Array(out);
}

/** How a thing goes into a solid: ``{depth, share, push}`` — how deep, the few deepest points left out, what part of it is inside, and the way out most
 *  of those points show. */
export function clipping(points, solid) {
  const deep = [], push = [0, 0, 0];
  for (let i = 0; i < points.length; i += 3) {
    const way = solid.out(points[i], points[i + 1], points[i + 2]);
    if (!way) continue;
    const far = long(way);
    deep.push(far);
    for (let k = 0; k < 3; k += 1) push[k] += way[k] * far;
  }
  deep.sort((a, b) => b - a);
  const strong = long(push);
  return { depth: deep[Math.floor(deep.length * .02)] || 0, share: deep.length * 3 / Math.max(points.length, 1), push: strong > 0 ? push.map(v => v / strong) : [0, 0, 0] };
}

/** Moves a thing out of the solids by the least change that does it: ``{pose, depth}``; ``depth`` is what is left when no change of a sane size helps.
 *  First it walks the way out its points show; from there, and from where it stood, the change is made smaller while it still helps. What goes
 *  round the body may grow, ``grows`` times at most; ``reach`` — how far a thing may go at all: a belt in front of the body is no answer; ``level`` — how
 *  much more a way to a side weighs than the same way up: what goes round the body stays round it. */
export function apart(points, pose, solids, { grows = 1, enough = .004, reach = enough * 20, level = 1 } = {}) {
  const thin = Math.ceil(points.length / 4200), few = thin > 1 ? points.filter((_, i) => Math.floor(i / 3) % thin === 0) : points, half = points.reduce((m, v) => Math.max(m, Math.abs(v)), 1e-9) * pose.size, most = pose.size * grows;
  const look = (p, all = few) => { const at = placed(all, p); return solids.map(s => clipping(at, s)).reduce((worst, x) => (x.depth > worst.depth ? x : worst), { depth: 0, share: 0, push: [0, 0, 0] }); };
  // out of the solid comes first, the smaller change second; where it does not come out, what still goes in weighs more than the way gone
  const judge = (p, all) => { const hit = look(p, all), rest = Math.max(0, hit.depth - enough * .9), [x, y, z] = add(p.c, pose.c, -1), gone = Math.hypot(x * level, y, z * level); return { pose: p, ...hit, cost: gone > reach ? Infinity : (rest ? half + rest * 4 : 0) + Math.hypot(gone, (p.size / pose.size - 1) * half) }; };
  const least = list => list.reduce((a, x) => (x.cost < a.cost ? x : a)), here = judge(pose, points);
  if (here.depth <= enough) return { pose, depth: here.depth };
  const walk = (from, grow, all) => {
    let now = from, best = from;
    for (let i = 0; i < 24 && now.depth > enough * .8; i += 1) {
      const far = Math.max(now.depth * .6, enough * .5);
      now = judge({ ...now.pose, c: add(now.pose.c, now.push, grow ? far * .5 : far), size: grow ? Math.min(most, now.pose.size * (1 + far / half)) : now.pose.size }, all);
      best = least([best, now]);
    }
    return best;
  };
  const tighten = from => {
    let best = from;
    for (let step = here.depth * .5, tries = 0; step > enough * .3 && tries < 18; tries += 1) {
      const p = best.pose, sizes = grows > 1 ? [p.size, Math.min(most, p.size * (1 + step / half)), Math.max(pose.size, p.size / (1 + step / half))] : [p.size], home = add(pose.c, p.c, -1), back = long(home) || 1;
      const ways = [[0, 0, 0], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1], best.push, home.map(v => v / back)];
      const next = least(sizes.flatMap((size, k) => (k ? [ways[0], ways[3], best.push] : ways.slice(1)).map(way => judge({ ...p, size, c: add(p.c, way, step) }))));
      if (next.cost < best.cost - enough * .02) best = next; else step /= 2;
    }
    return best;
  };
  const best = judge(least([here, walk(here, false), ...(grows > 1 ? [walk(here, true)] : [])].map(tighten)).pose, points);
  // a finger the few points have missed
  const { pose: end, depth } = few === points || best.depth <= enough ? best : least([best, walk(best, false, points), ...(grows > 1 ? [walk(best, true, points)] : [])]);
  return { pose: end, depth };
}

// ---- the call-outs ----
const LEFT = ['face', 'neck', 'body', 'waist', 'hand_r', 'feet'];
/** The names of the things in two columns beside the body: a place keeps its side, the right hand of the body stands on the left of the picture;
 *  the last of a much longer column goes over to the other one. */
export function columns(items, order) {
  const at = i => order.indexOf(i.place), sorted = [...items].sort((a, b) => at(a) - at(b)), left = sorted.filter(i => LEFT.includes(i.place)), right = sorted.filter(i => !LEFT.includes(i.place));
  while (Math.abs(left.length - right.length) > 2) { const [from, to] = left.length > right.length ? [left, right] : [right, left]; to.push(from.pop()); }
  return { left, right };
}
