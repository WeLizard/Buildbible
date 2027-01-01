// Helper bones a clip already holds: pieces that share out the twist of a limb and the volumes at its joints. The rig the clip was
// made on has counted them for its own pose. When the bench turns a hand, a forearm or a foot, they would stay where they were and the
// skin between would be wrung, so they go with the joint by the same rule. A file with the laws of a rig tells the rule (`bonelaws.mjs`);
// without one it is read off the clips themselves, and only a rule that gives back what the clips hold is taken.
//
//   D       how far the neighbour (the next bone of the limb) is turned from rest, in the axes of the bone both hang on
//   θ       the twist in it round the line of the limb: of the shortest turn, or where a side of the neighbour has gone
//   helper  slerp(1, D · R(−θ), lean) · R(twist · θ) · rest
//
// three.js comes from the caller.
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
    perf.parentOf.forEach((p, i) => { if (p === on && i !== by && !chain.has(i) && !free.has(i) && !carries(i)) found.push({ i, by, axis: axis.clone().normalize() }); });
  }
  return found;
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
  return rules;
}

/** The helper bones of the clip on the figure. Their rules are read off it and off some others of its file, and only when they are asked for:
 *  a clip nobody corrects costs nothing. `clips()` — those clips as sources, this one first; `told` — { rules, bones }: a clip from another skeleton has been given its helper bones
 *  here (`rolls.mjs`), by these rules. */
export class Helpers {
  constructor(T, perf, clips, told = null) { Object.assign(this, { T, perf, clips, told: told && { rig: perf.rig, rules: told.rules }, laid: told?.bones || [], led: new Map(), _of: null, _list: [], _rules: null }); }

  /** What may be a helper here. A skeleton whose joints have been told anew is looked at again. */
  get list() {
    if (this._of !== this.perf.rig) { this._of = this.perf.rig; this._list = pairs(this.perf); this._heads = [...new Set(this._list.map(x => x.by))]; this._rules = null; }
    return this._list;
  }
  get rules() {
    const { list } = this;
    if (!this._rules) this._rules = this.told?.rig === this.perf.rig ? this.told.rules : list.length ? read(this.T, this.perf, list, this.clips()) : [];
    return this._rules;
  }

  /** The helpers that go with these bones, by number. The ones the laws of the rig count are theirs. */
  of(bones) { const all = new Set(bones); return this.list.some(x => all.has(x.by)) ? this.rules.filter(r => all.has(r.by) && !this.perf.laws?.names.has(this.perf.names[r.i])).map(r => r.i) : []; }

  /** Lay the helpers by the pose the figure is in. `was(i, helper)` — the turn bone `i` has in the clip as far as it knows of this helper: a piece
   *  from elsewhere that turns the joint and holds nothing for the helper is like a correction (`pieces` — there are pieces). Where the bench has
   *  turned nothing the helpers stay as the clip has them; a correction a person has put on a helper itself stays on it. `led` keeps what has
   *  been added to each, before its own correction: it is taken away when that one is read off the pose. */
  follow(was, pieces = false) {
    const { T, perf, led } = this, from = (i, q) => q.clone().multiply(perf.rest[i].q.clone().invert());
    led.clear();
    if (!this.list.length) return;
    for (const by of this._heads) {
      const now = perf.bones[by].quaternion, d = from(by, now);
      if (!pieces && now.angleTo(was(by).normalize()) < STILL * RAD) continue;
      for (const i of this.of([by])) {
        const before = was(by, i).normalize(), apart = now.angleTo(before) / RAD;
        if (apart < STILL) continue;
        const r = this.rules.find(x => x.i === i), b = perf.bones[i], own = was(i, i).normalize();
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
