// The roll of arms and legs in a movement brought from another skeleton (`carry.mjs`). Such a movement tells how the shoulder, the forearm and
// the hand are turned and nothing of the bones between: the whole roll would sit in one place and the skin would break there. Here the pieces
// of this skeleton take their shares, and whatever is fastened to the limb goes with the skin under it: by the rules read off the clips of the
// figure itself, and where it has none, by the place along the limb where a piece holds the skin. three.js comes from the caller.
import { depthOf, hingeOf } from './anatomy.mjs';
import { byRule, SAMPLES, slideAt, swing, twistIn } from './helpers.mjs';
import { loose, NO_ROLL, ownRolls, rollBy, shared, stood } from './ownroll.mjs';
import { clearOf, looseOf, middles, piecesOf, shareAt, spotOn, twistOf } from './twists.mjs';

const ROUND = 2 * Math.PI, OVER = 225 * Math.PI / 180;
const ROLLS = 8;             // degrees to and fro: less of a roll tells nothing of who has it
const AT_JOINT = 0.15;       // along the bone: what holds the skin so near its joint and hangs on the bone before it keeps the joint full, and goes as its rig has it
const ASIDE = 1e-4;          // shares of the height: what stands off the line of the limb goes round it, not only turns

/** What shares out the roll here. `told` — what the clips of the figure itself say, if it has any: { rules, slides: how its helper bones go (`helpers.mjs`),
 *  owns: the upper bones that stand by a law of their own (`ownroll.mjs`), rolled: those that have the roll themselves }.
 *  → { bones: those it moves besides the joints, moved: those of them whose place changes too, touched: all it writes to, rules, slides and owns: the same as those of
 *  helpers, for who turns a joint afterwards, apply(f, arms): by the pose the figure is in now; `f` — the frame, so that a roll over half a round goes
 *  on from the frame before it; `arms` — true for the arms only, false for all the rest, both when it is left out }. */
export function rollsOf(T, perf, { rules: told = [], slides: aside0 = [], owns: lawful = ownRolls(T, perf), rolled = new Set() } = {}) {
  const { parentOf, rest, restTurn, restWorld } = perf, counted = i => perf.laws?.names.has(perf.names[i]), done = new Set(), back = restTurn.map(q => q.clone().invert());
  const line = (g, i) => g.way.clone().applyQuaternion(back[i]);
  const under = (i, bone) => { const way = []; for (let k = i; k >= 0; k = parentOf[k]) { if (k === bone) return way; way.push(k); } return null; };
  const limbs = Object.entries(perf.rig.limbs).filter(([id]) => /^(arm|leg)/.test(id)).flatMap(([id, l]) => [[id, 'upper', l.upper, l.lower], [id, 'lower', l.lower, l.end]]).filter(([, , bone, next]) => bone >= 0 && next >= 0 && under(next, bone));
  // What tells how far the next bone is rolled: its elbow or knee, round which it bends, and for a foot the line across it. A figure that rests on its
  // toes has the whole foot swung up when it stands, and the shortest turn would take a good part of that for a roll.
  const sides = new Map(limbs.flatMap(([id, what, bone, next]) => {
    const l = perf.rig.limbs[id], along = restWorld[next].clone().sub(restWorld[bone]).normalize(), toe = l.toe >= 0 ? restWorld[l.toe].clone().sub(restWorld[next]).normalize() : null;
    const way = what === 'upper' ? hingeAtRest(T, perf, l) : id.startsWith('leg') && toe ? along.clone().cross(toe) : null;
    return way && way.projectOnPlane(along).length() > 0.3 ? [[next, way.normalize()]] : [];
  })), sideIn = (next, i) => sides.get(next)?.clone().applyQuaternion(back[i]) ?? null;
  const rules0 = told.filter(r => !counted(r.i)), by = rules0.map(r => (r.side ? r : { ...r, side: sideIn(r.by, parentOf[r.by]) })), found = piecesOf(T, perf), rolls = [];
  // whose each piece is: on its bone, or beside it where it holds the skin away from the joint and no clip shows it going only a part of the way
  const own = new Map(found.flatMap(g => middles(g).filter(([i, s]) => under(i, g.bone) || (s > AT_JOINT && !by.some(r => r.i === i && r.by === g.bone && r.lean < 0.9))).map(([i, s]) => [i, { bone: g.bone, s }])));
  for (const [id, what, bone, next] of limbs) {
    const seen = found.find(g => g.bone === bone && g.next === next), part = new Map(), way = new Set(under(next, bone)), plain = parentOf[next] === bone;
    const g = { bone, next, arm: id.startsWith('arm'), upper: what === 'upper', way: restWorld[next].clone().sub(restWorld[bone]).normalize(), was: [], past: [] }, place = spotOn(restWorld[bone], restWorld[next]), aside = i => place(restWorld[i]).off.length() > ASIDE * perf.height;
    for (const [i, x] of own) if (x.bone === bone) part.set(i, shareAt(x.s));
    for (const r of by) {
      if (plain && r.by === next && parentOf[r.i] === bone) { if (r.lean >= 0.05) part.delete(r.i); else if (!rolled.has(bone)) part.set(r.i, r.twist); }
      // a piece beside the bone is counted from it: that tells the share of the roll where the bone has it in those clips
      if (g.upper && r.by === bone && part.has(r.i) && rolled.has(bone)) part.set(r.i, r.twist);
    }
    // a skeleton without a skin tells a piece of the forearm by its name only: half of the roll is its
    if (!seen && id.startsWith('arm') && !g.upper) perf.names.forEach((name, i) => { if (parentOf[i] === bone && /twist|roll/i.test(name) && !part.has(i) && !by.some(r => r.i === i)) part.set(i, 0.5); });
    // what a piece hangs on, itself without a skin, goes as far as the piece
    for (const [i, s] of [...part]) for (const k of (under(i, bone) || under(i, parentOf[bone]) || []).slice(1)) if (!part.has(k) && !way.has(k) && !done.has(k)) part.set(k, s);
    g.own = g.upper && (perf.laws?.leads.has(perf.names[bone]) || !looseOf(T, perf).has(bone)) ? 1 : 0;  // the laws of a rig count the pieces from a bone that has the roll
    // and whatever else is fastened to the bone — a volume at a joint, a strap — goes as the skin under it
    if (seen && part.size) parentOf.forEach((over, i) => {
      if (over !== bone || part.has(i) || way.has(i) || own.has(i) || by.some(r => r.i === i)) return;
      const s = [...seen.shares(place(restWorld[i]).s)].reduce((sum, [k, w]) => sum + w * (k === bone ? g.own : part.get(k) ?? g.own), 0);
      if (Math.abs(s - g.own) > 0.01) part.set(i, s);
    });
    if (!part.size || (g.upper && parentOf[bone] < 0)) continue;
    g.pieces = [...part].filter(([i]) => !counted(i)).map(([i, s]) => ({ i, s, off: restWorld[i].clone().sub(restWorld[bone]), moves: !under(i, bone) || aside(i) || (part.has(parentOf[i]) && aside(parentOf[i])) })).sort((a, b) => depthOf(perf, a.i) - depthOf(perf, b.i));
    g.pieces.forEach(p => done.add(p.i));
    Object.assign(g, { line: line(g, bone), axis: g.upper ? line(g, parentOf[bone]) : null, side: (plain && by.find(r => r.by === next && parentOf[r.i] === bone && r.side && r.lean < 0.05)?.side) || sideIn(next, bone), whole: plain && g.upper && !g.own && rolled.has(bone), law: g.upper && !g.own ? lawful.find(o => o.i === bone) : null, back: back[bone].clone().multiply(restTurn[next]).invert() });
    rolls.push(g);
  }
  // A bone that goes a part of the bend, read where the shoulder had its roll: that roll is in the bend now, and the bone has all of it as before
  const now = by.map(r => (rolls.some(g => g.whole && g.next === r.by) ? { ...r, twist: 1, side: sideIn(r.by, parentOf[r.by]) } : r));
  const rest0 = now.filter(r => !done.has(r.i)).map(r => ({ r, was: [], arm: perf.rig.partOf[r.by].startsWith('arm') }));
  const free = (g, p) => !by.some(r => r.i === p.i), rules = [...now, ...rolls.flatMap(g => [
    ...(g.own || parentOf[g.next] !== g.bone ? [] : g.pieces.filter(p => parentOf[p.i] === g.bone && free(g, p)).map(p => ({ i: p.i, by: g.next, axis: g.line, side: g.side, twist: p.s, lean: 0, off: 0 }))),
    // what hangs beside the bone goes wherever the bone is taken, with its place
    ...g.pieces.filter(p => parentOf[p.i] === parentOf[g.bone]).map(p => ({ i: p.i, by: g.bone, axis: line(g, parentOf[g.bone]), side: null, twist: 1, lean: 1, off: 0, rides: true }))])];

  /** The same turn told round after round: from the frame before, or from what this one was told before. */
  const on = (was, f, turn) => {
    const from = was[f] ?? was[f - 1] ?? turn, goes = turn + ROUND * Math.round((from - turn) / ROUND);
    return (was[f] = Math.abs(goes) > OVER ? turn : goes);
  };
  const turned = i => perf.bones[i].quaternion.clone().multiply(rest[i].q.clone().invert()), world = i => perf.bones[i].getWorldQuaternion(new T.Quaternion()), about = (axis, a) => new T.Quaternion().setFromAxisAngle(axis, a);
  // a volume at a joint goes aside as it bends, but what hangs beside a bone has its place from that bone
  const carried = new Set(rolls.flatMap(g => g.pieces.filter(p => p.moves).map(p => p.i))), slides = aside0.filter(s => !counted(s.i) && !carried.has(s.i));
  // in the clips of the figure the roll of the shoulder took it along: it does so still, though the next bone has that roll now
  for (const g of rolls.filter(x => x.whole)) {
    const its = i => ({ axis: g.line, side: g.side, at: rest[i].p }), place = spotOn(restWorld[g.bone], restWorld[g.next]), still = Array(9).fill(0);
    slides.forEach((s, k) => { if (s.by === g.next) slides[k] = { ...s, roll: its(s.i) }; });
    for (const { r } of rest0) if (r.by === g.next && !slides.some(s => s.i === r.i) && place(restWorld[r.i]).off.length() > ASIDE * perf.height) slides.push({ i: r.i, by: r.by, leans: null, k: [still, still, still], low: Array(12).fill(0), high: Array(12).fill(0), roll: its(r.i) });
  }
  const bones = [...new Set([...done, ...rest0.map(x => x.r.i), ...slides.map(s => s.i)])], moved = new Set([...carried, ...slides.map(s => s.i)]);
  // a bone this has left without a roll stands by that from now on
  const owns = shared(T, perf, loose(T, perf).flatMap(o => { const g = rolls.find(x => x.bone === o.i && x.upper && !x.own); return g ? [g.law || { ...o, law: NO_ROLL }] : []; }), rules);
  return { bones, moved, touched: [...new Set([...rolls.flatMap(g => [g.bone, g.next]), ...bones])], rules, slides, owns, apply(f, arms) {
    for (const g of rolls) {
      if (arms !== undefined && g.arm !== arms) continue;
      const bone = perf.bones[g.bone], next = perf.bones[g.next], stays = world(g.next), beside = () => world(g.bone).invert().multiply(stays).multiply(g.back);
      let roll = 0;
      if (g.upper) {
        const d = stood(g.law, turned(g.bone)), own = g.law?.axis ?? g.axis, clear = clearOf(d, own);
        roll = on(g.was, f, twistOf(d, own)) * clear;
        if (!g.own) { bone.quaternion.multiply(about(g.line, (g.law ? rollBy(g.law, d) * clear : 0) - roll)).normalize(); bone.updateMatrixWorld(true); }
      }
      if (!g.own) { const d = beside(); roll = on(g.past, f, twistIn(T, d, g.line, g.side)) * clearOf(d, g.line, g.side); }  // what the bone has given up is in the next one now
      const gone = world(g.bone).multiply(back[g.bone]), from = bone.getWorldPosition(new T.Vector3()), axis = g.way.clone().applyQuaternion(gone);
      for (const p of g.pieces) {  // as the bone has carried it, and round the line of the limb by its share
        const b = perf.bones[p.i], turn = about(axis, (p.s - g.own) * roll).multiply(gone);
        b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(turn).multiply(restTurn[p.i])).normalize();
        if (p.moves) b.position.copy(b.parent.worldToLocal(p.off.clone().applyQuaternion(turn).add(from)));
        b.updateMatrixWorld(true);
      }
      next.quaternion.copy(next.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(stays)).normalize();
      next.updateMatrixWorld(true);
    }
    for (const { r, was, arm } of rest0) {
      if (arms !== undefined && arm !== arms) continue;
      const d = turned(r.by);
      perf.bones[r.i].quaternion.copy(byRule(T, r, d, on(was, f, twistIn(T, d, r.axis, r.side))).multiply(rest[r.i].q)).normalize();
      perf.bones[r.i].updateMatrixWorld(true);
    }
    for (const s of slides) {
      if (arms !== undefined && perf.rig.partOf[s.by].startsWith('arm') !== arms) continue;
      perf.bones[s.i].position.copy(rest[s.i].p).add(slideAt(T, s, turned(s.by)));
      perf.bones[s.i].updateMatrixWorld(true);
    }
  } };
}

/** The upper bones that have most of the roll of their limb in these clips themselves: a rig may leave it to the pieces, and then the next bone shows it. */
export function rolledIn(T, perf, sources) {
  const { parentOf, rest, restTurn, restWorld } = perf, each = Math.max(12, Math.floor(SAMPLES / Math.max(1, sources.length))), p = new T.Vector3(), out = new Set();
  for (const [id, l] of Object.entries(perf.rig.limbs)) {
    if (!/^(arm|leg)/.test(id) || !(l.upper >= 0) || !(l.lower >= 0) || !(l.end >= 0)) continue;
    const way = [], back = restTurn[l.upper].clone().invert(), line = restWorld[l.lower].clone().sub(restWorld[l.upper]).normalize().applyQuaternion(back), over = line.clone().applyQuaternion(rest[l.upper].q), side = hingeAtRest(T, perf, l).applyQuaternion(back);
    for (let k = l.lower; k >= 0 && k !== l.upper; k = parentOf[k]) way.unshift(k);
    const first = back.clone().multiply(restTurn[l.lower]).invert(), own = [], next = [], put = (list, axis, a) => list.push(new T.Quaternion().setFromAxisAngle(axis, a));
    for (const src of sources) for (let k = 0; k < each; k += 1) {
      const at = i => { const q = rest[i].q.clone(); perf._read(src, i, src.duration * k / each, q, p); return q; };
      put(own, over, twistIn(T, at(l.upper).multiply(rest[l.upper].q.clone().invert()), over, null));
      put(next, line, twistIn(T, way.reduce((q, i) => q.multiply(at(i)), new T.Quaternion()).multiply(first), line, side));
    }
    const has = own.length ? swing(T, own) : 0;
    if (has > ROLLS && has > swing(T, next)) out.add(l.upper);
  }
  return out;
}

/** The axis of the elbow or the knee in the world while the figure is at rest. */
const hingeAtRest = (T, perf, l) => hingeOf(T, { __proto__: perf, wholeRoll: true }, l).applyQuaternion(perf.bones[l.upper].getWorldQuaternion(new T.Quaternion()).invert()).applyQuaternion(perf.restTurn[l.upper]);
