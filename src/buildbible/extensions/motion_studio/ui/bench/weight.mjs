// The weight of a figure: where the middle of its mass is, what it stands on and how it flies. While a foot is on the
// floor the weight lies over what the figure stands on, or the figure falls; in the air the middle of the mass goes along
// an arc nobody can change until the landing. Both are read from the movement itself, and both are put right by the hips:
// the whole figure goes with them. A walk falls from foot to foot, so what is measured is not where the mass is but where
// it presses on the floor, its push included. No scene here: three.js comes from the caller.
import { capsuleOf, lineOf } from './girth.mjs';
import { newLayer, putKey } from './doc.mjs';
import { standOf } from './stand.mjs';

const G = 9.81;
export const TOUCH = 0.02;      // a point of a sole this near the floor stands on it, shares of the height
const LEAP = 0.05;       // the feet come at least so high in a jump: lower they only miss the floor, as captured ones do
const LEAST = 0.06;      // the weight may go so far beyond the feet before it is told of: soft shoes, a loose capture
const SHOWN = 0.11;      // …and so far at the worst moment of a stretch
const LONG = 0.3;        // seconds: one who falls for less has caught himself
const STEP = 0.35;       // seconds: a foot that comes down so soon catches the body that is on its way there
export const SITS = 0.75;       // hips lower than this share of their height at rest: one who sits or lies
const HOP = 0.12;        // seconds: the air between the steps of a run is too short to read an arc from
const FLIES = 1.5;       // seconds: longer in the air than that is not a jump
const HOVER = 0.025;     // the feet this far over the floor for half a second, and not in a leap: the figure hangs over it
const CLIMBS = 0.08;     // a step of stairs is higher than that, shares of the height
const OFF = 0.02;        // how far from the arc the body may go, shares of the height
/** What a person weighs by parts: for a skeleton without a skin. */
const SHARES = { root: 0.14, torso: 0.36, head: 0.08, armL: 0.05, armR: 0.05, legL: 0.16, legR: 0.16 };
/** Feathers and fur take more room than they weigh. */
const LIGHT = { wingL: 0.15, wingR: 0.15, tail: 0.5 };
const NAME = 'Вес';

/** Where the mass of the figure is: [{ i, at, mass }], `at` in the space of the bone at its rest. A big head weighs as a big one. */
function massesOf(T, perf) {
  const own = new Set(perf.rig.parts.filter(p => p.group === 'body' || p.id === 'tail').map(p => p.id)), out = [];
  const keep = (i, at, mass) => { if (mass > 0) out.push({ i, at: at.applyMatrix4(home(T, perf, i)), mass }); };
  if (perf.skinned) perf.bones.forEach((_, i) => {
    const points = own.has(perf.rig.partOf[i]) && perf.skin.get(i), cap = points && capsuleOf(T, points, ...lineOf(T, perf, i));
    if (cap) keep(i, cap.from.clone().add(cap.to).multiplyScalar(0.5), cap.size * (LIGHT[perf.rig.partOf[i]] ?? 1));
  });
  if (out.length > 4) return out;
  out.length = 0;
  for (const [part, share] of Object.entries(SHARES)) {
    const rows = perf.rig.partOf.map((p, i) => ({ i, up: perf.parentOf[i], p })).filter(({ i, up, p }) => p === part && up >= 0).map(r => ({ ...r, long: perf.restWorld[r.i].distanceTo(perf.restWorld[r.up]) }));
    const all = rows.reduce((s, r) => s + r.long, 0);
    rows.forEach(r => keep(r.up, perf.restWorld[r.i].clone().add(perf.restWorld[r.up]).multiplyScalar(0.5), all ? share * r.long / all : 0));
  }
  return out;
}

const home = (T, perf, i, { world, turn } = { world: perf.restWorld, turn: perf.restTurn }) => new T.Matrix4().compose(world[i], turn[i], new T.Vector3(1, 1, 1)).invert();

/** The surface of what a body lies on — the trunk, the head and the thighs — as the few points of every bone that may come
 *  lowest: [{ i, at }]. Hands and feet lie any way they like. */
function sidesOf(T, perf) {
  if (!perf.skinned) return [];
  const thighs = new Set(Object.values(perf.rig.limbs).filter(l => l.stands).map(l => l.upper)), ways = [-1, 0, 1].flatMap(x => [-1, 0, 1].flatMap(y => [-1, 0, 1].map(z => [x, y, z]))).filter(w => w.some(Boolean));
  return perf.bones.flatMap((_, i) => {
    const s = ['root', 'torso', 'head'].includes(perf.rig.partOf[i]) || thighs.has(i) ? perf.skin.get(i) || [] : [], far = new Set();
    if (s.length) for (const [x, y, z] of ways) { let best = 0, most = -Infinity; for (let k = 0; k < s.length; k += 3) { const v = s[k] * x + s[k + 1] * y + s[k + 2] * z; if (v > most) { most = v; best = k; } } far.add(best); }
    return [...far].map(k => ({ i, at: new T.Vector3(s[k], s[k + 1], s[k + 2]).applyMatrix4(home(T, perf, i)) }));
  });
}

/** The rim of the sole of a leg as the figure stands: [{ i: the bone that carries the point, p: where it is }]. */
export function soleOf(T, perf, l) {
  const h = perf.height, { place } = standOf(perf), under = i => { for (let k = i; k >= 0; k = perf.parentOf[k]) if (k === l.end) return true; return false; }, points = [];
  if (perf.skinned) perf.bones.forEach((_, i) => { if (under(i)) { const s = perf.skin.get(i) || []; for (let k = 0; k < s.length; k += 3) { const p = place(i, new T.Vector3(s[k], s[k + 1], s[k + 2])); points.push([p.x, p.z, p.y, i]); } } });
  const low = points.reduce((m, p) => Math.min(m, p[2]), Infinity), flat = rim(points.filter(p => p[2] < low + 0.012 * h));
  return (flat.length > 3 ? flat : bareSole(T, perf, l)).map(([x, z, y, i]) => ({ i, p: new T.Vector3(x, y, z) }));
}

/** The rim of every sole that stands on the floor: [{ i, at, y }], `y` — how high the point is when it stands. */
const solesOf = (T, perf) => Object.values(perf.rig.limbs).filter(l => l.stands).flatMap((l, foot) => soleOf(T, perf, l).map(({ i, p }) => ({ i, foot, y: p.y, at: p.clone().applyMatrix4(home(T, perf, i, standOf(perf))) })));

/** The sole of a foot that has no skin: from behind the ankle to before the toe. */
function bareSole(T, perf, l) {
  const { world } = standOf(perf), from = world[l.end], to = l.toe >= 0 ? world[l.toe] : from.clone().addScaledVector(perf.front, 0.08 * perf.height);
  const way = to.clone().sub(from).setY(0), long = way.length() || 0.08 * perf.height, side = new T.Vector3(0, 1, 0).cross(way.normalize());
  return [[from, -0.35, l.end], [to, 0.5, l.toe >= 0 ? l.toe : l.end]].flatMap(([p, k, i]) => [-0.25, 0.25].map(s => [p.x + way.x * k * long + side.x * s * long, p.z + way.z * k * long + side.z * s * long, 0, i]));
}

/** The convex rim of points [x, z, …]. */
function rim(points) {
  const all = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (all.length < 3) return all;
  const turn = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const half = list => { const out = []; for (const p of list) { while (out.length > 1 && turn(out[out.length - 2], out[out.length - 1], p) <= 1e-12) out.pop(); out.push(p); } return out.slice(0, -1); };
  return [...half(all), ...half([...all].reverse())];
}

/** How far a point lies beyond a rim: [x, z] from the rim to it, [0, 0] inside. */
export function beyond(rows, [x, z]) {
  if (!rows.length) return [0, 0];
  let inside = rows.length > 2, best = null, least = Infinity;
  rows.forEach((a, k) => {
    const b = rows[(k + 1) % rows.length], dx = b[0] - a[0], dz = b[1] - a[1], long = dx * dx + dz * dz;
    if (dx * (z - a[1]) - dz * (x - a[0]) < 0) inside = false;
    const t = long ? Math.min(1, Math.max(0, ((x - a[0]) * dx + (z - a[1]) * dz) / long)) : 0, v = [x - a[0] - t * dx, z - a[1] - t * dz], d = v[0] * v[0] + v[1] * v[1];
    if (d < least) { least = d; best = v; }
  });
  return inside ? [0, 0] : best;
}

/** The scales a figure stands on. `now()` weighs the pose it is in: { mass: [x, y, z], feet: the rim it
 *  stands on, gap: from the lowest sole to the floor, low: the hips, leg: how straight the straighter leg is, stride: how far
 *  the first foot is ahead of the second one, in legs, front, under: how high the body itself is over the floor, for one whose
 *  hips are low }. */
export function scales(T, perf) {
  if (!Object.values(perf.rig.limbs).some(l => l.stands) || perf.rig.hips < 0) return null;
  const masses = massesOf(T, perf), soles = solesOf(T, perf), sides = sidesOf(T, perf), all = masses.reduce((s, m) => s + m.mass, 0), hips = perf.rig.hips;
  if (!all || !soles.length) return null;
  const used = [...new Set([...masses, ...soles, ...sides].map(m => m.i))], place = new Map(used.map(i => [i, new T.Matrix4()])), at = new T.Vector3(), way = new T.Vector3(), turn = new T.Quaternion(), unit = new T.Vector3(1, 1, 1), span = (a, b) => perf.restWorld[a].distanceTo(perf.restWorld[b]);
  const legs = Object.values(perf.rig.limbs).filter(l => l.stands).map(l => ({ upper: l.upper, end: l.end, long: span(l.upper, l.lower) + span(l.lower, l.end) || 1 }));
  return {
    now() {
      for (const [i, m] of place) m.compose(perf.bones[i].getWorldPosition(at), perf.bones[i].getWorldQuaternion(turn), unit);
      const mass = [0, 0, 0];
      for (const m of masses) { at.copy(m.at).applyMatrix4(place.get(m.i)); mass[0] += at.x * m.mass / all; mass[1] += at.y * m.mass / all; mass[2] += at.z * m.mass / all; }
      const gaps = legs.map(() => Infinity);
      const points = soles.map(s => {
        at.copy(s.at).applyMatrix4(place.get(s.i));
        const gap = at.y - s.y;
        gaps[s.foot] = Math.min(gaps[s.foot], gap);
        return [at.x, at.z, gap];
      });
      const gap = Math.min(...gaps);
      const down = gap < LEAP * perf.height ? points.filter(p => p[2] < Math.max(TOUCH * perf.height, gap + 0.012 * perf.height)) : [];  // a foot that misses the floor by a little still carries
      const front = perf.facing();
      const [one, other] = [legs[0], legs[1]].map(l => l && perf.bones[l.end].getWorldPosition(new T.Vector3()).dot(front) / l.long);
      const low = perf.bones[hips].getWorldPosition(at).y / standOf(perf).world[hips].y;
      let under = sides.length && low < SITS ? Infinity : null;
      if (under) for (const s of sides) under = Math.min(under, at.copy(s.at).applyMatrix4(place.get(s.i)).y);
      return { mass, feet: rim(down), gap, gaps, under, stride: other === undefined ? 0 : one - other, low, leg: Math.max(...legs.map(l => perf.bones[l.upper].getWorldPosition(at).distanceTo(perf.bones[l.end].getWorldPosition(way)) / l.long)), front: [front.x, front.z] };
    },
  };
}

/** A row of numbers without its shiver; past its ends it goes on the way it went. */
export function calm(list, width) {
  const n = list.length, r = Math.min(n - 1, Math.ceil(width * 2.5)), at = k => (k < 0 ? 2 * list[0] - list[-k] : k > n - 1 ? 2 * list[n - 1] - list[2 * (n - 1) - k] : list[k]);
  return list.map((_, f) => { let sum = 0, all = 0; for (let k = -r; k <= r; k += 1) { const w = Math.exp(-0.5 * (k / width) ** 2); sum += w * at(f + k); all += w; } return sum / all; });
}

/** What the weighed frames tell: { rows, flights, marks }. In `rows` the place the figure presses on the floor with is added
 *  (`press`), and how far beyond the feet it lies (`out`). Around a jerk of the whole body, `thrown`, there is nothing to weigh. */
export function readWeight(perf, rows, fps, thrown = []) {
  const n = rows.length, h = perf.height, marks = [], flights = [], part = perf.rig.partOf[perf.rig.hips], bone = perf.names[perf.rig.hips];
  if (n < 4) return { rows, flights, marks };
  const [x, y, z] = [0, 1, 2].map(k => calm(rows.map(r => r.mass[k]), 0.07 * fps)), push = (v, f) => (f > 0 && f < n - 1 ? (v[f + 1] - 2 * v[f] + v[f - 1]) * fps * fps : 0);
  const stretches = test => { const out = []; let from = -1; for (let f = 0; f <= n; f += 1) { const yes = f < n && test(rows[f], f); if (yes && from < 0) from = f; if (!yes && from >= 0) { out.push([from, f - 1]); from = -1; } } return out; };
  // in the air: off the floor for a while, high enough, and not on its back with the legs up
  const air = stretches(r => r.gap > TOUCH * h).filter(([a, b]) => { const own = rows.slice(a, b + 1); return b - a > 1 && own.some(r => r.gap > LEAP * h) && own.every(r => r.low > SITS); });
  // Nothing in the air stays at its height: over a third of a second a body falls half a metre. One that does not is not in a
  // leap, it stands beside its floor. A clip that repeats, never touches the floor, keeps its knees bent and makes no steps is a
  // fall or a flight: there is no floor in it.
  const strides = rows.map(r => r.stride || 0), nowhere = perf.cyclic && rows.every(r => r.gap > TOUCH * h && r.leg < 0.92) && Math.max(...strides) - Math.min(...strides) < 0.5, falls = (a, b) => bend(rows.slice(a, b + 1).map(r => r.mass[1]), fps).fall;
  // Longer than a jump lasts it either hangs over its floor or stands on something that is not in the clip: a step, a box. That
  // one has a floor of its own elsewhere in the clip, is higher over it than a loose capture goes, and keeps its height while
  // a foot is on it: feet that hang drift up and down.
  const winged = perf.rig.limbs.wingL || perf.rig.limbs.wingR, usual = ([a, b]) => { const own = rows.slice(a, b + 1).map(r => r.gap).sort((p, q) => p - q); return own[Math.floor(own.length * 0.3)]; };
  const grounded = stretches(r => r.gap <= TOUCH * h && r.low > SITS).some(([a, b]) => (b - a + 1) / fps >= 0.3);
  const beat = Math.max(1, Math.round(0.1 * fps)), firm = ([a, b]) => { let k = 0; for (let f = a; f <= b; f += 1) { const own = rows.slice(Math.max(a, f - beat), Math.min(b, f + beat) + 1).map(r => r.gap); if (Math.max(...own) - Math.min(...own) < 0.006 * h) k += 1; } return k / (b - a + 1) > 0.5; };
  const what = ([a, b]) => {
    const long = (b - a + 1) / fps, base = usual([a, b]);
    if (winged || nowhere || long <= 0.3) return 'flies';
    if (long > FLIES) return grounded && base > CLIMBS * h && firm([a, b]) ? 'stands' : base < 0.3 * h ? 'hangs' : 'flies';
    return Math.max(...rows.slice(a, b + 1).map(r => r.gap)) < 0.15 * h && falls(a, b) < 0.2 * G ? 'hangs' : 'flies';
  };
  const ways = air.map(x => ({ x, is: what(x) })), hovers = ways.filter(w => w.is !== 'flies').map(w => w.x), set = (a, b, key) => { for (let f = a; f <= b; f += 1) rows[f][key] = true; };
  for (const { x: [a, b], is } of ways) {
    if (is === 'flies') set(a, b, 'flies');
    if (is === 'stands') set(a, b, 'aloft');
    if (is !== 'hangs' || (b - a + 1) / fps <= FLIES) continue;
    const base = usual([a, b]);  // one who hangs all the time leaps from where he hangs
    stretches((r, f) => f >= a && f <= b && r.gap > base + LEAP * h).filter(([p, q]) => (q - p + 1) / fps >= HOP).forEach(([p, q]) => set(p, q, 'flies'));
  }
  const caught = Math.round(STEP * fps), stands = f => rim(rows.slice(f, f + caught + 1).filter(r => !r.flies).flatMap(r => r.feet));
  rows.forEach((r, f) => {
    const load = G + push(y, f), k = y[f] / load;
    r.press = r.feet.length && !r.flies && load > 0.35 * G && !thrown.some(j => f > j.from - 0.25 * fps && f < j.to + 0.25 * fps) ? [x[f] - k * push(x, f), z[f] - k * push(z, f)] : null;
    r.pressureFactor = r.press ? k : 0;
    r.out = r.press && r.low > SITS ? beyond(stands(f), r.press) : [0, 0];  // who sits is held by what is not in the clip
  });
  const far = r => Math.hypot(...r.out);
  for (const [a, b] of stretches(r => far(r) > LEAST * h)) {
    let worst = a;
    for (let f = a; f <= b; f += 1) if (far(rows[f]) > far(rows[worst])) worst = f;
    const v = far(rows[worst]);
    if ((b - a + 1) / fps < LONG || v < SHOWN * h) continue;
    const { out, front } = rows[worst], ahead = (out[0] * front[0] + out[1] * front[1]) / v, left = (out[0] * front[1] - out[1] * front[0]) / v;
    const side = Math.abs(ahead) > 0.7 ? (ahead > 0 ? 'впереди' : 'позади') : left > 0 ? 'слева от' : 'справа от';
    marks.push({ kind: 'balance', part, bone, from: a / fps, to: b / fps, when: worst / fps, value: v * 100, limit: SHOWN * h * 100, unit: 'см', text: `Теряет равновесие: вес на ${Math.round(v * 100)} см ${side} опоры` });
  }
  if (winged) return { rows, flights, marks };
  if (!nowhere) for (const [a, b] of stretches(r => !r.flies && !r.aloft && r.gap > HOVER * h && r.low > SITS)) {
    if ((b - a + 1) / fps < 0.5 && !hovers.some(x => x[0] <= b && x[1] >= a)) continue;
    const gaps = rows.slice(a, b + 1).map(r => r.gap), top = gaps.reduce((m, v, k) => (v > gaps[m] ? k : m), 0), flight = { from: a / fps, to: b / fps, a: Math.max(0, a - 1), b: Math.min(n - 1, b + 1) };
    marks.push({ kind: 'float', part, bone, from: flight.from, to: flight.to, when: (a + top) / fps, value: gaps[top] * 100, limit: HOVER * h * 100, unit: 'см', flight, text: `Висит над полом: стопы не достают до него на ${says(gaps[top] * 100)} см` });
  }
  for (const [a, b] of air) {
    if (hovers.some(x => x[0] === a)) continue;
    const long = (b - a + 2) / fps;
    if (a === 0 || b === n - 1 || long < HOP || long > FLIES) continue;
    const mass = rows.slice(a, b + 1).map(r => r.mass), arc = bend(mass.map(m => m[1]), fps), lines = [0, 2].map(k => bend(mass.map(m => m[k]), fps, true));
    const off = mass.map((m, k) => Math.hypot(m[1] - arc.at(k), m[0] - lines[0].at(k), m[2] - lines[1].at(k))), most = off.reduce((i, v, k) => (v > off[i] ? k : i), 0);
    const flight = { from: (a - 1) / fps, to: (b + 1) / fps, a: a - 1, b: b + 1, fall: arc.fall, off: off[most], hangs: long >= 0.25 && arc.fall < G / 1.8 };
    flights.push(flight);
    const slow = G / Math.max(0.02 * G, arc.fall), all = { part, bone, from: flight.from, to: flight.to, flight }, top = rows.slice(a, b + 1).reduce((m, r, k) => (r.gap > rows[a + m].gap ? k : m), 0), gap = rows[a + top].gap;
    if (long >= 0.25 && slow > 5 && gap < 0.15 * h) marks.push({ ...all, kind: 'float', when: (a + top) / fps, value: gap * 100, limit: LEAP * h * 100, unit: 'см', text: `Висит над полом: стопы не достают до него на ${says(gap * 100)} см` });
    else if (flight.hangs) marks.push({ ...all, kind: 'hang', value: Math.min(50, slow), limit: 1.8, unit: '×', text: slow > 8 ? 'Зависает в прыжке: в воздухе почти не падает' : `Зависает в прыжке: падает в ${says(slow)} раза медленнее, чем в жизни` });
    else if (flight.off > OFF * h) marks.push({ ...all, kind: 'arc', when: (a + most) / fps, value: flight.off * 100, limit: OFF * h * 100, unit: 'см', text: `В прыжке тело сходит с дуги на ${says(flight.off * 100)} см` });
  }
  return { rows, flights, marks };
}

const says = v => v.toFixed(v < 10 ? 1 : 0).replace('.', ',');

/** The arc (or, `straight`, the line) that goes nearest to a row of numbers: { fall: metres a second a second, at(k) }. */
function bend(list, fps, straight = false) {
  const n = list.length, mid = (n - 1) / 2, t = list.map((_, k) => (k - mid) / fps), sum = f => list.reduce((s, v, k) => s + f(t[k], v), 0);
  const s2 = sum(u => u * u), s4 = sum(u => u ** 4), v0 = sum((u, v) => v), v1 = sum((u, v) => u * v), v2 = sum((u, v) => u * u * v), slope = s2 ? v1 / s2 : 0;
  const own = n * s4 - s2 * s2, curve = straight || own < 1e-12 ? 0 : (n * v2 - s2 * v0) / own, base = (v0 - curve * s2) / n;
  return { fall: -2 * curve, at: k => base + slope * t[k] + curve * t[k] * t[k] };
}

/** The layer the weight is put right in: one for the whole clip, to be weakened or switched off as any other. */
function layerOf(doc) {
  let own = doc.layers.find(l => l.name === NAME);
  if (!own) doc.layers.push(own = newLayer(NAME));
  return own;
}

/** A row of keys without those it can do without: straight lines between the others pass nearer to them than `near`. */
export function sparse(keys, near) {
  if (keys.length < 3) return keys;
  const a = keys[0], b = keys.at(-1);
  let most = near, at = 0;
  keys.forEach((k, i) => { const x = (k.t - a.t) / (b.t - a.t), d = Math.hypot(...k.v.map((v, c) => v - a.v[c] - (b.v[c] - a.v[c]) * x)); if (d > most) { most = d; at = i; } });
  return at ? [...sparse(keys.slice(0, at + 1), near).slice(0, -1), ...sparse(keys.slice(at), near)] : [a, b];
}

/** Shift the hips by `by(f)` = [x, y, z] metres from frame a to frame b, over what the layer already does there. */
function shift(it, a, b, by) {
  const { perf, doc, weight } = it, fps = doc.fps || 30, bones = layerOf(doc).bones, name = perf.names[perf.rig.hips], own = (bones[name] ||= {}), had = own.p || [];
  const was = had.length ? f => { const t = f / fps, i = had.findIndex(k => k.t >= t - 1e-5); if (i < 0) return had.at(-1).v; if (!i || had[i].t - t < 1e-5) return had[i].v; const p = had[i - 1], q = had[i], x = (t - p.t) / (q.t - p.t); return p.v.map((v, c) => v + (q.v[c] - v) * x); } : () => [0, 0, 0];
  const fresh = [];
  for (let f = Math.max(0, a); f <= Math.min(weight.rows.length - 1, b); f += 1) { const v = was(f), d = by(f); fresh.push({ t: f / fps, v: v.map((x, c) => x + d[c]), e: 'line' }); }
  own.p = had.filter(k => k.t < a / fps - 1e-5 || k.t > b / fps + 1e-5);
  sparse(fresh, 0.0015 * perf.height).forEach(k => putKey(own.p, k.t, k.v, k.e));
}

/** Put a flight on its arc: it takes off, lands and lasts as it did. One that hangs falls as in this world and so goes
 *  higher, though not without end; the others keep the fall they have, only even. */
export function rideArc(it, { a, b, fall }, hangs = false) {
  const { rows } = it.weight, fps = it.doc.fps || 30, long = (b - a) / fps, own = Math.max(0, fall), from = rows[a].mass, to = rows[b].mass;
  const g = hangs ? Math.min(G, own + 8 * 0.35 * it.perf.height / long ** 2) : Math.min(2.5 * G, Math.max(0.2 * G, own));
  shift(it, a, b, f => {
    const k = (f - a) / (b - a), up = 0.5 * g * (f - a) * (b - f) / fps / fps;
    return [0, 1, 2].map(c => from[c] + (to[c] - from[c]) * k + (c === 1 ? up : 0) - rows[f].mass[c]);
  });
}

/** One that hangs over the floor comes down on it: by as much as its steps miss the floor, not by as much as it is over it on
 *  every frame, or a run would lose its flights and a walk its rise and fall. */
export function setDown(it, { from, to }) {
  const { rows } = it.weight, n = rows.length, fps = it.doc.fps || 30, touches = f => rows[f].gap <= TOUCH * it.perf.height;
  let a = Math.max(0, Math.round(from * fps)), b = Math.min(n - 1, Math.round(to * fps));
  while (a < b && touches(a)) a += 1;  // the frames it still or already stands on tell nothing of how high it hangs
  while (b > a && touches(b)) b -= 1;
  const loop = it.perf.cyclic && n > 2, step = Math.round(0.35 * fps);
  const at = k => (loop ? ((k % (n - 1)) + n - 1) % (n - 1) : Math.min(n - 1, Math.max(0, k)));
  const over = rows.map((r, f) => (f >= a && f <= b ? Math.max(0, r.gap) : r.flies ? null : 0));
  // a leap between two places goes down with them
  for (let f = 0; f < n; f += 1) if (over[f] === null) { let to = f; while (over[to] === null && to < n) to += 1; const p = over[f - 1] ?? over[to] ?? 0, q = over[to] ?? p; for (let k = f; k < to; k += 1) over[k] = p + (q - p) * (k - f + 1) / (to - f + 1); }
  const each = (list, pick) => list.map((_, f) => { if (f < a || f > b) return list[f]; let v = list[f]; for (let k = -step; k <= step; k += 1) { const i = at(f + k); if (i >= a && i <= b) v = pick(v, list[i]); } return v; });
  const low = each(each(over, Math.min), Math.max), width = 0.05 * fps, r = Math.ceil(width * 2.5);
  const down = low.map((_, f) => { let sum = 0, all = 0; for (let k = -r; k <= r; k += 1) { const w = Math.exp(-0.5 * (k / width) ** 2); sum += low[at(f + k)] * w; all += w; } return sum / all; });
  shift(it, a - 6, b + 6, f => [0, -Math.min(down[f], Math.max(0, rows[f].gap)), 0]);
}

/** One who lies in the floor or over it comes to lie on it. */
export function layDown(it, { from, to }) {
  const { rows } = it.weight, fps = it.doc.fps || 30, a = Math.round(from * fps), b = Math.round(to * fps), room = Math.round(0.25 * fps), at = f => rows[Math.min(b, Math.max(a, f))].under ?? 0;
  const own = calm(Array.from({ length: b - a + 1 }, (_, k) => at(a + k)), 0.1 * fps);
  shift(it, a - room, b + room, f => { const x = Math.min(1, Math.max(0, f < a ? (f - a + room) / room : f > b ? (b + room - f) / room : 1)); return [0, -own[Math.min(b, Math.max(a, f)) - a] * x * x * (3 - 2 * x), 0]; });
}

/** Bring the weight nearer to the feet on a stretch, softly there and back: a bit over half of the way. It is called until
 *  the figure holds itself, so the hips go no farther than they have to. */
export function lean(it, { from, to }) {
  const { rows } = it.weight, fps = it.doc.fps || 30, h = it.perf.height, room = Math.round(0.45 * fps), a = Math.max(0, Math.round(from * fps) - room), b = Math.min(rows.length - 1, Math.round(to * fps) + room);
  const out = [0, 1].map(c => calm(rows.map((r, f) => (f >= a + room / 2 && f <= b - room / 2 ? r.out[c] : 0)), 0.14 * fps)), most = 0.2 * h;
  shift(it, a, b, f => { const v = [out[0][f], out[1][f]], k = -0.6 * Math.min(1, most / Math.max(1e-6, Math.hypot(...v))) * Math.min(1, (f - a) / 3, (b - f) / 3); return [v[0] * k, 0, v[1] * k]; });
}
