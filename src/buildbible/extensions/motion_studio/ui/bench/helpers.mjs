// Helper bones a clip already holds: pieces that share out the twist of a limb and the volumes at its joints. The rig the clip was
// made on has counted them for its own pose. When the bench turns a hand, a forearm or a foot, they would stay where they were and the
// skin between would be wrung, so they go with the joint by the same rule. A file with the laws of a rig tells the rule (`bonelaws.mjs`);
// without one it is read off the clips themselves, and only a rule that gives back what the clips hold is taken.
//
//   D       how far the neighbour (the next bone of the limb) is turned from rest, in the axes of the bone both hang on
//   θ       the twist in it round the line of the limb: of the shortest turn, or where a side of the neighbour has gone
//   helper  slerp(1, D · R(−θ), lean) · R(twist · θ) · rest
//   place   rest + K · (D − 1), D as the nine numbers of its matrix: a volume at a joint also goes aside when the joint bends. At a shoulder and
//           a hip D is how the limb leans and not its roll: who has that one, the bone or the pieces, is another matter in every movement
//
// three.js comes from the caller.
import { loose, ownRolls, rollLack, shared } from './ownroll.mjs';
import { livelyParts } from './springs.mjs';

const RAD = Math.PI / 180, ROUND = 2 * Math.PI;
export const CLIPS = 8;  // a few clips tell the rule; a file may hold hundreds
export const SAMPLES = 320;
const LEAST = 2;      // degrees a helper has to go to and fro: a pose that stands still is given back by any shares
/** Does a rule give back what the clips hold? Nine frames of ten within a small part of the way the helper goes: one that moves a little and
 *  by itself (a skirt, a tail) would else pass for a helper with no share at all. */
const holds = (middle, most, moves) => middle < Math.min(1.5, 0.1 * moves) && most < Math.max(0.15 * moves, Math.min(3, 0.25 * moves));
const GIVEN = 10;     // degrees of a correction over which what the clip had besides the rule goes away; more of it is given as many more
const OVER = 225 * RAD;  // a limb is never wrung so far: a twist that reads as more has come from the other side
const STILL = 0.05;   // degrees: turns of single precision are no nearer to each other

const SLIDES = 5e-4;  // shares of the height: a helper that goes aside by less stays where it is
const WELL = 0.5;     // of its way: nine places of ten have to be given back nearer than this, in clips the rule was not read off. One that goes by itself is off by all of it
const EVEN = 1e-5;    // keeps the nine numbers small where the clips say little of them

const wrap = a => a - ROUND * Math.round(a / ROUND);
const along = (q, a) => wrap(2 * Math.atan2(a.x * q.x + a.y * q.y + a.z * q.z, q.w));
const share = (list, k) => list[Math.min(list.length - 1, Math.floor(k * list.length))];
/** A turn as an axis by its angle, the short way. */
function vector(T, q) {
  const s = q.w < 0 ? -1 : 1, v = new T.Vector3(q.x * s, q.y * s, q.z * s), n = v.length();
  return n < 1e-9 ? v : v.multiplyScalar(2 * Math.atan2(n, q.w * s) / n);
}
/** How far these turns go to and fro: nine of ten are no farther than this from the middle one, in degrees. */
export function swing(T, turns) {
  const all = turns.reduce((s, q) => { const k = s.dot(q) < 0 ? -1 : 1; s.set(s.x + k * q.x, s.y + k * q.y, s.z + k * q.z, s.w + k * q.w); return s; }, new T.Quaternion(0, 0, 0, 0));
  if (all.lengthSq() < 1e-9) return 180;
  all.normalize();
  return share(turns.map(q => q.angleTo(all) / RAD).sort((a, b) => a - b), 0.9);
}

/** θ of a turn, within half a round. `side` — a direction across the line, null for the shortest turn. */
export function twistIn(T, d, axis, side) {
  if (!side) return along(d, axis);
  const from = side.clone().projectOnPlane(axis), to = side.clone().applyQuaternion(d).projectOnPlane(axis);
  return Math.atan2(from.clone().cross(to).dot(axis), from.dot(to));
}

/** The helper by its rule, from rest, for a neighbour turned by `d`, of which `turn` is the twist. */
export function byRule(T, r, d, turn) {
  const R = k => new T.Quaternion().setFromAxisAngle(r.axis, k * turn);
  return new T.Quaternion().slerp(d.clone().multiply(R(-1)), r.lean).multiply(R(r.twist));
}
/** The same where it is known how the helper stands: past half a round a twist reads as one the other way, and a part of it would be a part of
 *  the wrong one. Which it is the helper tells — when it tells it clearly. → { turn, goes, off: radians from the helper } */
function nearRule(T, r, d, h) {
  const turn = twistIn(T, d, r.axis, r.side), [own, ...round] = [0, -ROUND, ROUND].map(more => { const goes = byRule(T, r, d, turn + more); return { turn: turn + more, goes, off: goes.angleTo(h) }; });
  const best = round[0].off < round[1].off ? round[0] : round[1];
  return best.off < 0.5 * own.off - 1e-3 ? best : own;
}

/** The shares of one helper, when θ is measured so, by least squares: the twist and the lean by turns, each with the other taken away. Frames
 *  that go by no rule (a helper left behind in one of the clips) are soon far from the rest and count for little. */
function shares(T, rows, axis, side) {
  const list = rows.map(({ h, d }) => { const turn = twistIn(T, d, axis, side), lean = d.clone().multiply(new T.Quaternion().setFromAxisAngle(axis, -turn)); return { h, turn, lean, way: vector(T, lean), w: 1 }; });
  const from = (own, turn, twist) => Math.abs(wrap(own - twist * turn)), round = (own, turn, twist) => [turn - ROUND, turn + ROUND].reduce((best, x) => (from(own, x, twist) < 0.5 * from(own, best, twist) - 1e-3 ? x : best), turn);
  // the twist of the limb may have gone past half a round and read the other way: roughly, every share is tried
  const some = list.filter((_, k) => k % 4 === 0).map(({ h, turn }) => [along(h, axis), turn]), wrong = twist => some.reduce((sum, [own, turn]) => sum + from(own, round(own, turn, twist), twist), 0);
  let part = 0, twist = Array.from({ length: 21 }, (_, k) => k / 10 - 0.5).map(x => [wrong(x), x]).reduce((best, x) => (x[0] < best[0] ? x : best))[1];
  for (let k = 0; k < 7; k += 1) {
    let up = 0, down = 0;
    for (const row of list) {
      const own = along(new T.Quaternion().slerp(row.lean, part).invert().multiply(row.h), axis);
      row.goes = round(own, row.turn, twist);
      const off = wrap(own - twist * row.goes);
      row.w = k ? 1 / Math.max(1e-3, Math.abs(off)) : 1;
      up += row.w * (twist * row.goes + off) * row.goes; down += row.w * row.goes * row.goes;
    }
    twist = down > 1e-6 ? Math.min(1.5, Math.max(-0.5, up / down)) : 0;
    up = 0; down = 0;
    for (const { h, goes, way, w } of list) { up += w * vector(T, h.clone().multiply(new T.Quaternion().setFromAxisAngle(axis, -twist * goes))).dot(way); down += w * way.lengthSq(); }
    part = down > 1e-6 ? Math.min(1, Math.max(0, up / down)) : 0;
  }
  return { axis, side, twist, lean: part };
}

/** The nine numbers of a turn, all of them 0 at rest. They have no seam at half a round, and a part of a body that turns goes by them evenly.
 *  `leans` — the line of the limb, where only its lean is meant: the way it goes now and the products of that, for the shortest turn there has a seam
 *  where the limb goes right back. */
function nine(T, d, leans) {
  if (leans) {
    const a = leans.clone().applyQuaternion(d).toArray(), b = leans.toArray();
    return [...a.map((v, k) => v - b[k]), ...[[0, 0], [1, 1], [2, 2], [0, 1], [0, 2], [1, 2]].map(([j, k]) => a[j] * a[k] - b[j] * b[k])];
  }
  const m = new T.Matrix4().makeRotationFromQuaternion(d).elements;
  return [m[0] - 1, m[1], m[2], m[4], m[5] - 1, m[6], m[8], m[9], m[10] - 1];
}
const placed = (T, s, x) => new T.Vector3(...s.k.map(row => row.reduce((sum, v, k) => sum + v * x[k], 0))), within = (v, low, high) => Math.min(high, Math.max(low, v));
/** How far from rest the helper stands while the neighbour is turned by `d`, in the axes of the bone both hang on. Past the turns and the
 *  places the clips have shown it goes no farther. `roll` — { axis, side, at }: the neighbour has taken the roll of that bone over (`rolls.mjs`), the
 *  clips had it in the bone, and the helper went round with it. */
export function slideAt(T, { roll, ...s }, d) {
  if (roll) {
    const q = new T.Quaternion().setFromAxisAngle(roll.axis, twistIn(T, d, roll.axis, roll.side));
    return slideAt(T, s, q.clone().invert().multiply(d)).add(roll.at).applyQuaternion(q).sub(roll.at);
  }
  const at = placed(T, s, nine(T, d, s.leans).map((v, k) => within(v, s.low[k], s.high[k])));
  return at.set(...['x', 'y', 'z'].map((c, k) => within(at[c], s.low[9 + k], s.high[9 + k])));
}
/** The three rows of K by least squares, `rows`: { x: nine numbers, y: a place }. */
function evenly(rows) {
  const at = ['x', 'y', 'z'], m = Array.from({ length: 9 }, (_, a) => [...Array.from({ length: 9 }, (_, b) => rows.reduce((s, r) => s + r.x[a] * r.x[b], a === b ? EVEN * rows.length : 0)), ...at.map(c => rows.reduce((s, r) => s + r.x[a] * r.y[c], 0))]);
  for (let i = 0; i < 9; i += 1) {  // symmetric and above nothing: the numbers on the diagonal are never 0
    for (let j = 0; j < 9; j += 1) if (j !== i) { const f = m[j][i] / m[i][i]; for (let c = i; c < 12; c += 1) m[j][c] -= f * m[i][c]; }
  }
  return at.map((_, c) => m.map((row, i) => row[9 + c] / row[i]));
}

/** Which bone may be counted from which: everything that hangs on a bone of a limb beside the next one, but what moves by itself. */
function pairs(perf) {
  const limbs = Object.values(perf.rig.limbs), chain = new Set(limbs.flatMap(l => [l.top, l.upper, l.lower, l.end, l.toe])), found = [];
  const carries = i => { for (const c of chain) for (let j = c; j >= 0; j = perf.parentOf[j]) if (j === i) return true; return false; };
  const free = new Set(livelyParts(perf.rig).concat(perf.rig.parts.filter(p => p.id === 'props')).flatMap(p => p.bones));
  for (const l of limbs) for (const [by, next] of [[l.upper, l.lower], [l.lower, l.end], [l.end, -1]]) {
    const on = perf.parentOf[by];
    if (!(by >= 0) || !(on >= 0) || on === l.end) continue;
    // the line of the limb: from the bone both hang on to the next joint, and for the first bone of a limb its own
    const axis = by === l.upper ? (next >= 0 ? perf.rest[next].p.clone().applyQuaternion(perf.rest[by].q) : null) : perf.rest[by].p.clone();
    if (!axis || axis.lengthSq() < 1e-12) continue;
    perf.parentOf.forEach((p, i) => { if (p === on && i !== by && !chain.has(i) && !free.has(i) && !carries(i)) found.push({ i, by, axis: axis.clone().normalize(), leans: by === l.upper ? axis.clone().normalize() : null }); });
  }
  return found;
}

/** One helper goes with one joint. What hangs on the hips is tried with both legs, and where the legs went alike in the clips either gives it back: the
 *  nearer one is its own. One that lies between the two is left as the clip has it. `slack` — how much worse is still as good. */
function single(perf, rules, slack) {
  const far = r => perf.restWorld[r.i].distanceTo(perf.restWorld[r.by]), kept = [];
  for (const i of new Set(rules.map(r => r.i))) {
    const all = rules.filter(r => r.i === i), best = Math.min(...all.map(r => r.off)), [a, b] = all.filter(r => r.off <= 1.5 * best + slack).sort((x, y) => far(x) - far(y));
    if (!b || far(a) < 0.9 * far(b)) kept.push(a);
  }
  return kept;
}

/** The helpers that also go aside, and how: [{ i, by, leans, k, low, high, off }], `low` and `high` of the nine numbers and the place. A rule is tried three times on a third of the clips it was not read off (of
 *  a few clips, on a third of their time), by the turns it has seen, and only one that gives the places back is taken: then it is read off them all. */
function readSlides(T, perf, list, sources) {
  const each = Math.max(12, Math.floor(SAMPLES / Math.max(1, sources.length))), q = new T.Quaternion(), p = new T.Vector3(), found = [];
  const rule = (rows, { i, by, leans }) => {
    const bound = of => rows.reduce((m, r) => [...r.x, r.y.x, r.y.y, r.y.z].map((v, k) => of(m[k], v)), Array(12).fill(0));
    return { i, by, leans, k: evenly(rows), low: bound(Math.min), high: bound(Math.max) };
  };
  for (const pair of list) {
    const { i, by, leans } = pair, has = sources.filter(src => src.tracks.get(i)?.position && src.tracks.get(by)?.quaternion), back = perf.rest[by].q.clone().invert();
    if (!has.length) continue;
    const rows = has.flatMap((src, s) => Array.from({ length: each }, (_, k) => {
      const t = src.duration * k / each, y = (perf._read(src, i, t, q, p), p.clone().sub(perf.rest[i].p));
      perf._read(src, by, t, q, p);
      return { y, x: nine(T, q.normalize().multiply(back), leans), third: (has.length < 3 ? Math.floor(12 * k / each) : s) % 3 };
    }));
    const middle = rows.reduce((sum, r) => sum.add(r.y), new T.Vector3()).divideScalar(rows.length), ways = rows.map(r => r.y.distanceTo(middle)).sort((a, b) => a - b);
    if (ways.at(-1) * Math.abs(perf.bones[perf.parentOf[i]].getWorldScale(p).x) < SLIDES * perf.height) continue;
    const off = [0, 1, 2].flatMap(third => {
      const own = rule(rows.filter(r => r.third !== third), pair);
      return rows.filter(r => r.third === third && r.x.every((v, k) => v >= own.low[k] && v <= own.high[k])).map(r => r.y.distanceTo(placed(T, own, r.x)));
    }).sort((a, b) => a - b);
    if (off.length > rows.length / 4 && share(off, 0.9) < WELL * share(ways, 0.9)) found.push({ ...rule(rows, pair), off: share(off, 0.9) / share(ways, 0.9) });
  }
  return single(perf, found, 0.05);
}

/** The rules of the helper bones of these clips. `sources` — clips laid on the figure (`perf.source`). */
function read(T, perf, list, sources) {
  const each = Math.max(12, Math.floor(SAMPLES / Math.max(1, sources.length))), p = new T.Vector3(), back = new Map(), known = new Map(), rules = [];
  const turns = i => {  // every bone is read once, whoever asks
    if (!known.has(i)) {
      back.set(i, perf.rest[i].q.clone().invert());
      known.set(i, sources.map(src => src.tracks.get(i)?.quaternion && Array.from({ length: each }, (_, k) => { const q = new T.Quaternion(); perf._read(src, i, src.duration * k / each, q, p); return q.normalize().multiply(back.get(i)); })));
    }
    return known.get(i);
  };
  for (const { i, by, axis } of list) {
    const own = turns(i), its = turns(by), rows = own.flatMap((hs, s) => (hs && its[s] ? hs.map((h, k) => ({ h, d: its[s][k] })) : []));
    if (rows.length < 12) continue;
    const moves = swing(T, rows.map(r => r.h));
    if (moves < LEAST) continue;
    const sides = [null, ...[[1, 0, 0], [0, 1, 0], [0, 0, 1]].map(v => new T.Vector3(...v).applyQuaternion(perf.rest[by].q)).filter(v => Math.abs(v.dot(axis)) < 0.7)];
    let best = null;
    for (const side of sides) {
      const rule = shares(T, rows, axis, side), off = rows.map(r => nearRule(T, rule, r.d, r.h).off / RAD).sort((a, b) => a - b), most = share(off, 0.9);
      if (!holds(share(off, 0.5), most, moves)) continue;
      // while a joint only bends, every way to measure the twist gives the same: the shortest turn is then the one that goes on past a right angle
      if (!best || most < best.off - (best.side ? 0 : Math.max(0.3, 0.2 * best.off))) best = { i, by, ...rule, off: most };
    }
    if (best) rules.push(best);
  }
  return single(perf, rules, 0.5);
}

/** The helper bones of the clip on the figure. Their rules are read off it and off some others of its file, and only when they are asked for:
 *  a clip nobody corrects costs nothing. `clips()` — those clips as sources, this one first; `told` — { rules, slides, owns, bones }: a clip from another skeleton has been given its helper bones
 *  here (`rolls.mjs`), by these rules. */
export class Helpers {
  constructor(T, perf, clips, told = null) { Object.assign(this, { T, perf, clips, told: told && { rig: perf.rig, rules: told.rules, slides: told.slides || [], owns: told.owns || [] }, laid: told?.bones || [], led: new Map(), eased: new Map(), _of: null, _list: [], _rules: null, _slides: null, _owns: null }); }

  /** What may be a helper here. A skeleton whose joints have been told anew is looked at again. */
  get list() {
    const { rig, reference, laws } = this.perf, by = [rig, reference, laws];
    if (!this._of?.every((x, k) => x === by[k])) { this._of = by; this._list = pairs(this.perf); this._heads = [...new Set(this._list.map(x => x.by))]; this._loose = this._list.length ? loose(this.T, this.perf) : []; this._rules = this._slides = this._owns = null; }
    return this._list;
  }
  get rules() {
    const { list } = this;
    if (!this._rules) this._rules = this.told?.rig === this.perf.rig ? this.told.rules : list.length ? read(this.T, this.perf, list, this.clips()) : [];
    return this._rules;
  }
  /** Those that go aside, by the same clips. What rides on a bone has its place from it. */
  get slides() {
    const { list } = this;
    if (!this._slides) this._slides = this.told?.rig === this.perf.rig ? this.told.slides : list.length ? readSlides(this.T, this.perf, list, this.clips()).filter(s => !this.rules.some(r => r.i === s.i && r.rides)) : [];
    return this._slides;
  }

  /** The upper bones that stand by a law of their own (`ownroll.mjs`): what they give up goes into the next bone, so all the skin between has to be held by
   *  pieces that share it out. */
  get owns() {
    const { list, T, perf } = this;
    if (!this._owns) this._owns = this.told?.rig === perf.rig ? this.told.owns : list.length && this._loose.length ? shared(T, perf, ownRolls(T, perf, this.clips()), this.rules) : [];
    return this._owns;
  }

  /** The helpers that go with these bones, by number. The ones the laws of the rig count are theirs. `turn` — only those that turn with them: one that
   *  only goes aside has a turn of its own, and so has the bone next to an upper one that stands by its law. */
  of(bones, turn = false) {
    const { list } = this, all = new Set(bones), next = this._loose.some(o => all.has(o.i)) ? this.owns.filter(o => all.has(o.i)).map(o => o.by) : [];
    next.forEach(i => all.add(i));
    const ours = list => list.filter(r => all.has(r.by) && !this.perf.laws?.names.has(this.perf.names[r.i])).map(r => r.i);
    return list.some(x => all.has(x.by)) ? [...new Set([...ours(this.rules), ...(turn ? [] : [...next, ...ours(this.slides)])])] : [];
  }

  /** Lay the helpers by the pose the figure is in. `was(i, helper)` — the turn bone `i` has in the clip as far as it knows of this helper: a piece
   *  from elsewhere that turns the joint and holds nothing for the helper is like a correction (`pieces` — there are pieces). Where the bench has
   *  turned nothing the helpers stay as the clip has them; a correction a person has put on a helper itself stays on it. `led` keeps what has
   *  been added to each, before its own correction, and `eased` what an upper bone has to be rolled back by, after it: both are taken away when a correction is
   *  read off the pose. */
  follow(was, pieces = false) {
    const { T, perf, led, eased } = this, from = (i, q) => q.clone().multiply(perf.rest[i].q.clone().invert());
    led.clear();
    eased.clear();
    if (!this.list.length) return;
    for (const { i: by } of this._loose) {  // an upper bone first: the pieces are counted from its roll
      const bone = perf.bones[by], now = bone.quaternion, before = was(by, by).normalize(), apart = now.angleTo(before) / RAD, own = apart < STILL ? null : this.owns.find(o => o.i === by);
      if (!own) continue;
      const stood = from(by, before), lack = rollLack(own, from(by, now), stood, 1 - Math.min(1, apart / Math.max(GIVEN, Math.abs(rollLack(own, stood)) / RAD)));
      if (Math.abs(lack) < 1e-6) continue;
      const turn = new T.Quaternion().setFromAxisAngle(own.line, lack), next = perf.bones[own.by], back = turn.clone().invert();
      bone.quaternion.multiply(turn).normalize();
      next.quaternion.premultiply(back).normalize();
      next.position.applyQuaternion(back);
      bone.updateMatrixWorld(true);
      eased.set(by, back);
      led.set(own.by, turn);
    }
    for (const by of this._heads) {
      const now = perf.bones[by].quaternion, d = from(by, now);
      if (!pieces && now.angleTo(was(by).normalize()) < STILL * RAD) continue;
      for (const i of this.of([by])) {
        const before = was(by, i).normalize(), apart = now.angleTo(before) / RAD;
        if (apart < STILL) continue;
        const its = x => x.i === i && x.by === by, r = this.rules.find(its), slide = this.slides.find(its), b = perf.bones[i], own = was(i, i).normalize();
        if (slide) { b.position.add(slideAt(T, slide, d)).sub(slideAt(T, slide, from(by, before))); b.updateMatrixWorld(true); }
        if (!r) continue;
        if (r.rides) {  // it hangs beside the bone: the bone takes it along as it stands, with its place
          const turned = now.clone().multiply(before.invert()), at = perf.bones[by].position;
          led.set(i, own.clone().multiply(turned.clone().multiply(own).invert()));
          b.quaternion.premultiply(turned).normalize();
          b.position.sub(at).applyQuaternion(turned).add(at);
          b.updateMatrixWorld(true);
          continue;
        }
        const h = from(i, own), stood = nearRule(T, r, from(by, before), h);
        // a little over half a round it goes on as it went; one brought over from the other side is counted from rest, as the rig counts it
        const turn = twistIn(T, d, r.axis, r.side), on = turn + ROUND * Math.round((stood.turn - turn) / ROUND), goes = Math.abs(on) > Math.max(OVER, Math.abs(stood.turn) + 30 * RAD) ? turn : on;
        const besides = new T.Quaternion().slerp(stood.goes.clone().invert().multiply(h), 1 - Math.min(1, apart / Math.max(GIVEN, stood.off / RAD)));
        const laid = byRule(T, r, d, goes).multiply(besides).multiply(perf.rest[i].q).normalize();
        led.set(i, own.clone().multiply(laid.clone().invert()));
        b.quaternion.copy(laid.multiply(own.invert().multiply(b.quaternion))).normalize();
        b.updateMatrixWorld(true);
      }
    }
  }
}
