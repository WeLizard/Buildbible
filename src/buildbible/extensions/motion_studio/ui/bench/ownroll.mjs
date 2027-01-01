// The roll of the upper bone of an arm or a leg that leaves the roll of the limb to its pieces: what it holds is the skin beside the body, and
// the rig turns it round the limb by the way the limb goes and by nothing else. When the bench takes an arm elsewhere, such a bone has to
// stand as the rig would have put it, or the skin at the shoulder is wrung. Two laws are known, and the clips of the figure tell which:
//
//   none    the shortest turn from rest: a thigh has no roll of its own
//   aimed   a side of the bone looks at a point P beside the chest. P goes with the bone the limb hangs on, and round a point O near the joint by the
//           shortest turn that takes the line from O to the elbow where it is now
//
// The next bone takes what this one has given up, so nothing beyond the elbow or the knee moves, and the pieces between share it by their own rules
// (`helpers.mjs`). Places are told from the joint, in lengths of the bone and in the axes of the bone the limb hangs on. three.js comes from the caller.
import { clearOf, looseOf, piecesOf, twistOf } from './twists.mjs';

const DEG = 180 / Math.PI, ROUND = 2 * Math.PI;
/** The law of a bone that has no roll of its own. */
export const NO_ROLL = null;
const LEANS = 5;       // degrees to and fro: a limb that hardly moves does not tell how it would
const STILL = 0.5;     // degrees: nine frames of ten have no more roll than that where there is none
const LEAST = 0.3;     // degrees of roll to and fro: less of it says nothing of a point
const NEAR = 0.15;     // of its roll: nine frames of ten have to be given back nearer than this, in clips the law was not read off …
const WORST = 1.5;     // … and never farther than so many degrees
const ROWS = 320, FEW = 60;
const ALIKE = 0.05;    // degrees: two points that give the frames back so well are as good as each other
const AWAY = 40, SAME = 5;  // degrees: a law is told well when other clips give the same one so far past the ways they have shown
const OPEN = 15;       // degrees: how far these clips themselves may leave the roll open there

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = a => { const n = Math.hypot(...a) || 1; return [a[0] / n, a[1] / n, a[2] / n]; }, wrap = a => a - ROUND * Math.round(a / ROUND);
/** `v` turned the shortest way that takes the unit `a` to the unit `b`. */
function swung(v, a, b) {
  const k = cross(a, b), d = dot(a, b), s = dot(k, v) / Math.max(1e-9, 1 + d), c = cross(k, v);
  return [v[0] * d + c[0] + k[0] * s, v[1] * d + c[1] + k[1] * s, v[2] * d + c[2] + k[2] * s];
}
/** The roll of the aimed law, radians: `x` — O and P in six numbers, `line` — the limb at rest, `way` — where it goes now, units both. */
function aimed(x, line, way) {
  const O = [x[0], x[1], x[2]], P = [x[3], x[4], x[5]], to = swung(sub(P, O), unit(sub(line, O)), unit(sub(way, O))), at = [to[0] + O[0], to[1] + O[1], to[2] + O[2]], side = swung(P, line, way);
  const along = dot(at, way), a = [at[0] - along * way[0], at[1] - along * way[1], at[2] - along * way[2]], own = dot(side, way), b = [side[0] - own * way[0], side[1] - own * way[1], side[2] - own * way[2]];
  return Math.atan2(dot(cross(b, a), way), dot(b, a));
}
/** How the roll at each of these ways goes with each of the six numbers. */
const slopes = (x, line, ways) => { const at = y => ways.map(w => aimed(y, line, w)), now = at(x); return x.map((_, k) => { const y = x.slice(); y[k] += 1e-5; return at(y).map((v, i) => wrap(v - now[i]) / 1e-5); }); };
/** Six equations in six unknowns, each row with one or more right sides after its six numbers. → the unknowns, one list each. */
function solved(rows) {
  const m = rows.map(row => row.slice());
  for (let i = 0; i < 6; i += 1) for (let j = 0; j < 6; j += 1) if (j !== i) { const f = m[j][i] / m[i][i]; for (let c = i; c < m[j].length; c += 1) m[j][c] -= f * m[i][c]; }
  return m.map((row, i) => row.slice(6).map(v => v / row[i]));
}
/** How far the roll may be off at each of `ways`, degrees, when the rows it was read off are each `noise` degrees off: what they have not told shows here. */
function unsure(x, line, rows, ways, noise) {
  const by = slopes(x, line, rows.map(r => r.way)), there = slopes(x, line, ways), square = by.map((a, j) => [...by.map((b, k) => a.reduce((s, v, i) => s + v * b[i], j === k ? 1e-12 : 0)), ...by.map((_, k) => (j === k ? 1 : 0))]), back = solved(square);
  return ways.map((_, i) => noise * Math.sqrt(Math.max(0, back.reduce((s, row, j) => s + there[j][i] * row.reduce((t, v, k) => t + v * there[k][i], 0), 0))));
}
/** The six numbers nearest to what these rows say, from `start` (Levenberg and Marquardt). */
function settle(rows, line, start, steps = 40) {
  const off = x => rows.map(r => wrap(aimed(x, line, r.way) - r.roll)), sum = list => list.reduce((s, v) => s + v * v, 0);
  let x = start.slice(), now = off(x), cost = sum(now), damp = 1e-3;
  for (let step = 0; step < steps; step += 1) {
    const by = slopes(x, line, rows.map(r => r.way)), m0 = by.map((a, j) => [...by.map(b => a.reduce((s, v, i) => s + v * b[i], 0)), -a.reduce((s, v, i) => s + v * now[i], 0)]);
    let gain = 0;
    for (let tries = 0; tries < 8 && !gain; tries += 1, damp *= 5) {
      const step6 = solved(m0.map((row, j) => row.map((v, c) => (c === j ? v + damp * (1e-3 + v) : v)))), y = x.map((v, i) => v + step6[i][0]), next = off(y), less = sum(next);
      if (less < cost) { gain = (cost - less) / cost; x = y; now = next; cost = less; damp /= 25; }
    }
    if (gain < 1e-7) break;
  }
  return { x, cost };
}
const share = (list, k) => [...list].sort((a, b) => a - b)[Math.min(list.length - 1, Math.floor(k * list.length))];
const spread = list => { const middle = share(list, 0.5); return share(list.map(v => Math.abs(v - middle)), 0.9); };

/** The law these rows go by: NO_ROLL, { aim: six numbers } or undefined when they tell none. `rows`: [{ way, roll, third }]. */
export function lawOf(rows, line, say = null) {
  if (rows.length < 12) return undefined;
  const leans = Math.max(...[0, 1, 2].map(k => spread(rows.map(r => r.way[k])))) * DEG;
  if (share(rows.map(r => Math.abs(r.roll) * DEG), 0.9) < STILL) return leans > LEANS ? NO_ROLL : undefined;
  const rolls = spread(rows.map(r => r.roll * DEG));
  if (rolls < LEAST) return undefined;
  const side = unit(cross(Math.abs(line[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0], line)), other = cross(line, side), few = rows.filter((_, k) => k % Math.ceil(rows.length / FEW) === 0);
  const starts = [[1, 0], [-1, 0], [0, 1], [0, -1]].map(([a, b]) => settle(few, line, [...line.map(v => -0.3 * v), ...line.map((v, k) => 0.2 * v + 0.5 * (a * side[k] + b * other[k]))])).sort((a, b) => a.cost - b.cost);
  const miss = (x, list) => share(list.map(r => Math.abs(wrap(aimed(x, line, r.way) - r.roll)) * DEG), 0.9);
  const aim = settle(rows, line, starts[0].x).x, folds = [0, 1, 2].map(third => settle(rows.filter(r => r.third !== third), line, aim).x);
  const off = rows.map(r => Math.abs(wrap(aimed(folds[r.third], line, r.way) - r.roll)) * DEG), good = miss(aim, few);
  // another point that gives these frames back as well, or other clips: where they would put the bone otherwise, a limb in one place has told too little
  const rivals = [...folds, ...starts.slice(1).map(s => s.x).filter(x => miss(x, few) < Math.max(ALIKE, 3 * good))], apart = [], aside = [], s = AWAY / DEG;
  for (const r of few) for (const [a, b] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
    const go = unit(cross(r.way, Math.abs(r.way[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0])), up = cross(r.way, go), way = unit(r.way.map((v, k) => v * Math.cos(s) + (a * go[k] + b * up[k]) * Math.sin(s)));
    aside.push(way);
    for (const f of rivals) apart.push(Math.abs(wrap(aimed(f, line, way) - aimed(aim, line, way))) * DEG);
  }
  const missed = share(off, 0.9), others = share(apart, 0.9), open = share(unsure(aim, line, few, aside, Math.max(ALIKE, good)), 0.9);
  say?.({ rolls, off: missed, worst: Math.max(...off), apart: others, unsure: open, aim, rivals: rivals.length - 3 });
  return missed < Math.min(WORST, NEAR * rolls) && others < SAME && open < OPEN ? { aim } : undefined;
}

/** The upper bones of this figure that may have a law of their own: [{ i, by: the next bone, line: the limb in the axes of the bone, axis: in those of the bone it
 *  hangs on }]. Where the laws of a rig count the pieces from the bone, it has the whole roll (`bonelaws.mjs`). */
export function loose(T, perf) {
  const free = looseOf(T, perf);
  return Object.entries(perf.rig.limbs).filter(([id, l]) => /^(arm|leg)/.test(id) && free.has(l.upper) && perf.parentOf[l.lower] === l.upper && perf.parentOf[l.upper] >= 0 && !perf.laws?.leads.has(perf.names[l.upper])).map(([, l]) => {
    const line = perf.rest[l.lower].p.clone().normalize();
    return { i: l.upper, by: l.lower, line, axis: line.clone().applyQuaternion(perf.rest[l.upper].q) };
  });
}

/** Such a bone with its law. `from` — the turn from the rest of this figure to the one the law is told from, in the axes of the bone it hangs on, when they are two: a
 *  skeleton that stands in another model (`seat.mjs`) rests as that one does, and its clips turn the bone as before. `axis` is the line at the rest of the law then. */
export const withLaw = (own, { law, from = null }) => (from ? { ...own, law, from, axis: own.axis.clone().applyQuaternion(from) } : { ...own, law });

/** Those of them whose law is known, with it in `law`: as the file of the rig tells it (`reference.mjs`), else as the clips do. `sources` — clips laid on the figure
 *  (`perf.source`). */
export function ownRolls(T, perf, sources = []) {
  const said = perf.reference?.rolls;
  const each = Math.max(12, Math.floor(ROWS / Math.max(1, sources.length))), p = new T.Vector3();
  return loose(T, perf).flatMap(own => {
    if (said?.has(own.i)) return [withLaw(own, said.get(own.i))];
    const has = sources.filter(src => src.tracks.get(own.i)?.quaternion), back = perf.rest[own.i].q.clone().invert();
    const law = lawOf(has.flatMap((src, s) => Array.from({ length: each }, (_, k) => {
      const q = new T.Quaternion();
      perf._read(src, own.i, src.duration * k / each, q, p);
      q.normalize().multiply(back);
      return { way: own.axis.clone().applyQuaternion(q).toArray(), roll: twistOf(q, own.axis), third: (has.length < 3 ? Math.floor(12 * k / each) : s) % 3 };
    })), own.axis.toArray());
    return law === undefined ? [] : [{ ...own, law }];
  });
}

/** Those of `owns` whose roll is shared out by every piece of the limb: what the bone gives up goes into the next one, and a piece without a rule by that one — one
 *  that hangs on another piece, or beside the bone — would stay behind and wring the skin at the joint. `rules` — how the helper bones go (`helpers.mjs`). */
export const shared = (T, perf, owns, rules) => owns.filter(own => piecesOf(T, perf).find(g => g.bone === own.i).pieces.every(i => rules.some(r => r.i === i && r.by === own.by && !r.rides)));

/** The turn `d` of the bone from the rest of the figure, told from the rest of its law. */
export const stood = (own, d) => (own?.from ? d.clone().multiply(own.from.clone().invert()) : d);
/** The roll its law gives the bone while the limb goes as the turn `d` from the rest of the law takes it, in the axes of the bone it hangs on. Radians. */
export const rollBy = ({ law, axis }, d) => (law ? aimed(law.aim, axis.toArray(), axis.clone().applyQuaternion(d).toArray()) : 0);
/** How much it has to be rolled more, radians: `d` — the turn from the rest of the figure it has now, `before` — the one it had in the clip, of which `besides` (0 … 1) is kept: what the
 *  clip itself does with the bone besides its law. */
export function rollLack(own, d, before = null, besides = 0) {
  const lack = turn => { const q = stood(own, turn); return wrap(rollBy(own, q) - twistOf(q, own.axis)) * clearOf(q, own.axis); };
  return lack(d) - (before ? besides * lack(before) : 0);
}
