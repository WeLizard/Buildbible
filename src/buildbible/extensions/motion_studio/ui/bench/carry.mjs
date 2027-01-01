// A movement of one skeleton put on another at once, in the page: the captured figure on the character. Turns
// are copied in the world from rest pose to rest pose, and the
// difference between the two rest poses is taken away by the role of the bone — limbs and phalanges by their
// direction, a hand by its palm, a foot by its heading. Hips, spine, clavicles and head are not compared: rigs put
// those joints in different places. An arm and a leg divide their length differently in two bodies, so equal turns bring
// the hand elsewhere: the hand and the foot are then put where they were, by the length of the whole limb. Two hands that
// meet stay as near to each other, a hand at the head is put by the head, one that lies on the body comes onto the skin
// of this body, and a foot that stands lies on the floor with the sole of this one. Two beasts on four legs both stand at
// rest as they do in life: their limbs are not compared, the stand of one becomes the stand of the other.
// three.js comes from the caller.
import { rollsOf } from './rolls.mjs';
import { depthOf, headOf, plain as straight, shoulderOnChest } from './anatomy.mjs';
import { newDoc } from './doc.mjs';
import { feetOnFloor } from './plant.mjs';
import { standBy, standOf } from './stand.mjs';
import { handsOnSkin } from './touch.mjs';

const FINGERS = ['thumb', 'index', 'middle', 'ring', 'pinky'];

/** The joints of a body by their meaning. */
export function joints(perf) {
  const { rig, parentOf } = perf, out = { hips: rig.hips };
  const up = (i, test) => { const list = []; for (let k = parentOf[i]; k >= 0 && k !== rig.hips; k = parentOf[k]) if (test(k)) list.unshift(k); return list; };
  const plain = i => straight(perf, i), head = headOf(perf);
  if (head >= 0) { out.head = head; out.neck = up(head, k => rig.partOf[k] === 'head'); }
  const from = rig.limbs.armL?.upper ?? rig.limbs.armR?.upper ?? head;
  if (from >= 0) out.spine = up(from, k => rig.partOf[k] === 'torso' && plain(k));
  for (const side of ['L', 'R']) {
    const arm = rig.limbs[`arm${side}`], leg = rig.limbs[`leg${side}`];
    if (arm) {
      out[`collar${side}`] = up(arm.upper, k => rig.partOf[k] === `arm${side}`)[0] ?? -1;
      Object.assign(out, { [`arm${side}`]: arm.upper, [`fore${side}`]: arm.lower, [`hand${side}`]: arm.end });
      if (arm.stands) out[`paw${side}`] = arm.toe;
      else for (const f of FINGERS) out[f + side] = (rig.fingers[side][f] || []).filter(plain).slice(0, 3);
    }
    if (leg) Object.assign(out, { [`thigh${side}`]: leg.upper, [`shin${side}`]: leg.lower, [`foot${side}`]: leg.end, [`toe${side}`]: leg.toe, [`toes${side}`]: leg.toes });
  }
  return out;
}

const SOLES = ['footL', 'footR', 'toeL', 'toeR'];
/** How high the hips are over the lowest joint of the feet when the body stands: a clip is made as much longer or shorter as this
    height of the new body is of the old one's. 0 — the body has no feet. */
export function standing(perf, slots = SOLES, body = joints(perf)) {
  const { world } = standOf(perf), soles = slots.filter(s => (body[s] ?? -1) >= 0).map(s => world[body[s]].y);
  return soles.length && body.hips >= 0 ? world[body.hips].y - Math.min(...soles) : 0;
}

/** Where the last phalanx of a finger points at rest: to its end bone, or to the end of its skin, or on as the one before. */
function tipWay(T, perf, before, i) {
  const from = perf.restWorld[i], along = from.clone().sub(perf.restWorld[before]).normalize(), way = new T.Vector3();
  const end = perf.parentOf.findIndex((p, k) => p === i && perf.rig.partOf[k] === perf.rig.partOf[i]), skin = end < 0 && perf.skinned ? perf.skin.get(i) : null;
  if (end >= 0) way.subVectors(perf.restWorld[end], from);
  else if (skin?.length >= 36) {
    const points = [];
    for (let k = 0; k < skin.length; k += 3) { const p = new T.Vector3(skin[k], skin[k + 1], skin[k + 2]).sub(from); points.push([p.dot(along), p]); }
    points.sort((a, b) => b[0] - a[0]).slice(0, Math.max(4, Math.round(points.length * 0.2))).forEach(([, p]) => way.add(p));
  }
  return way.length() > 1e-4 && way.normalize().dot(along) > 0.3 ? way : along;
}

/** Where the hands of a capture are from the head while they are at it, { L | R: { from, w } }, see `at_the_head` in two_view.py. */
function atHead(root) { let found = null; root.traverse(o => { found ??= o.userData?.filmed?.at_head; }); return found || {}; }

/** The middle between the ears at rest: they are where the head is widest. */
function earsOf(T, perf) {
  const points = perf.skinned ? perf.bones.flatMap((_, i) => { const s = ['head', 'face', 'eyes'].includes(perf.rig.partOf[i]) ? perf.skin.get(i) || [] : [], out = []; for (let k = 0; k < s.length; k += 3) out.push(new T.Vector3(s[k], s[k + 1], s[k + 2])); return out; }) : [];
  if (points.length < 100) return null;
  const left = new T.Vector3(0, 1, 0).cross(perf.front), wide = points.map(p => p.dot(left)).sort((a, b) => a - b), few = Math.floor(points.length * 0.01), mid = new T.Vector3();
  for (const test of [v => v <= wide[few], v => v >= wide[wide.length - 1 - few]]) { const own = points.filter(p => test(p.dot(left))), one = own.reduce((s, p) => s.add(p), new T.Vector3()).divideScalar(own.length); mid.addScaledVector(one, 0.5); }
  return mid;
}

/** How near two wrists are for the hands to be busy with each other, shares of the height: all the way, not at all. */
const MEET = [0.16, 0.26];

/** [slot, joint of the source, joint of the target] for everything both bodies have. */
export function pairUp(a, b) {
  const out = [], add = (slot, i, k) => { if (i >= 0 && k >= 0) out.push([slot, i, k]); };
  const chain = (slot, from = [], to = []) => { if (from.length) to.forEach((k, n) => add(`${slot}${n}`, from[Math.max(0, Math.round((n + 1) / to.length * from.length) - 1)], k)); };
  add('hips', a.hips, b.hips);
  chain('spine', a.spine, b.spine);
  chain('neck', a.neck, b.neck);
  add('head', a.head ?? -1, b.head ?? -1);
  for (const s of ['L', 'R']) {
    for (const slot of ['collar', 'arm', 'fore', 'hand', 'paw', 'thigh', 'shin', 'foot', 'toe']) add(slot + s, a[slot + s] ?? -1, b[slot + s] ?? -1);
    (b[`toes${s}`] || []).forEach((k, n) => { if (k !== b[`toe${s}`]) add(`toe${s}${n}`, a[`toe${s}`] ?? -1, k); });  // toes that bend each by itself bend together
    for (const f of FINGERS) (b[f + s] || []).forEach((k, n) => add(`${f}${s}${n}`, a[f + s]?.[n] ?? -1, k));
  }
  return out;
}

/** How the rest poses of two bodies differ: { face: the turn that brings the look of `from` to that of `to`, align: slot → what the rest
 *  pose of `to` lacks to stand like the one of `from`, slotOf: slot → { a, b } }, `pairs` as `pairUp` gives them. `stand` — a stand on four is not compared, both stand as they live. */
export function alignment(T, from, to, pairs, stand = from.onFour && to.onFour) {
  const Q = () => new T.Quaternion(), slotOf = new Map(pairs.map(([slot, a, b]) => [slot, { a, b }]));
  const restA = i => from.restWorld[i], restB = i => to.restWorld[i];

  // both look the same way
  const face = Q(), turnA = Math.atan2(from.front.x, from.front.z), turnB = Math.atan2(to.front.x, to.front.z);
  let yaw = turnB - turnA; yaw = Math.atan2(Math.sin(yaw), Math.cos(yaw));
  if (Math.abs(yaw) > 10 / 180 * Math.PI) face.setFromAxisAngle(new T.Vector3(0, 1, 0), yaw);

  const align = new Map();
  const way = (one, two) => {
    const p = slotOf.get(one), q = slotOf.get(two);
    if (!p || !q) return null;
    const v = [restA(q.a).clone().sub(restA(p.a)).applyQuaternion(face), restB(q.b).clone().sub(restB(p.b))];
    return Math.min(v[0].length(), v[1].length()) > 1e-4 ? v.map(x => x.normalize()) : null;
  };
  const swing = (slot, next, parent) => {
    const base = align.get(parent), seg = way(slot, next);
    if (seg) { const v = seg[1].clone(); if (base) v.applyQuaternion(base); align.set(slot, Q().setFromUnitVectors(v, seg[0]).multiply(base || Q())); }
    else if (base && slotOf.has(slot)) align.set(slot, base.clone());
  };
  const palm = (perf, rest, side, key) => {
    const at = f => { const p = slotOf.get(`${f}${side}0`); return p ? rest(p[key]) : null; };
    const hand = slotOf.get(`hand${side}`), near = at('index') || at('middle'), far = at('pinky') || at('ring') || at('middle');
    if (!hand || !near || !far || near === far) return null;
    const x = near.clone().add(far).multiplyScalar(0.5).sub(rest(hand[key])), n = near.clone().sub(rest(hand[key])).cross(far.clone().sub(rest(hand[key])));
    if (x.length() < 1e-5 || n.length() < 1e-9) return null;
    x.normalize(); n.normalize();
    return Q().setFromRotationMatrix(new T.Matrix4().makeBasis(x, n, x.clone().cross(n).normalize()));
  };
  for (const s of stand ? [] : ['L', 'R']) {
    swing(`arm${s}`, `fore${s}`); swing(`fore${s}`, `hand${s}`, `arm${s}`);
    swing(`thigh${s}`, `shin${s}`); swing(`shin${s}`, `foot${s}`, `thigh${s}`);
    const a = palm(from, restA, s, 'a'), b = palm(to, restB, s, 'b');
    if (a && b) align.set(`hand${s}`, face.clone().multiply(a).multiply(b.invert()));
    else if (align.has(`fore${s}`) && slotOf.has(`hand${s}`)) align.set(`hand${s}`, align.get(`fore${s}`).clone());
    for (const f of FINGERS) {
      swing(`${f}${s}0`, `${f}${s}1`, `hand${s}`); swing(`${f}${s}1`, `${f}${s}2`, `${f}${s}0`);
      const last = slotOf.get(`${f}${s}2`), mid = slotOf.get(`${f}${s}1`), base = align.get(`${f}${s}1`);
      if (last && mid && base) align.set(`${f}${s}2`, Q().setFromUnitVectors(tipWay(T, to, mid.b, last.b).applyQuaternion(base), tipWay(T, from, mid.a, last.a).applyQuaternion(face)).multiply(base));
    }
    const seg = way(`foot${s}`, `toe${s}`);
    if (seg) {
      seg.forEach(v => { v.y = 0; });
      if (Math.min(seg[0].length(), seg[1].length()) > 1e-3) { const q = Q().setFromUnitVectors(seg[1].normalize(), seg[0].normalize()); align.set(`foot${s}`, q); pairs.forEach(([slot]) => { if (slot.startsWith(`toe${s}`)) align.set(slot, q.clone()); }); }
    }
  }

  return { face, align, slotOf };
}

/** A clip of the skeleton `from` as a clip of the skeleton `to`, both of them Performers. `told` — how the helper bones of `to` go in its own clips
 *  (`rolls.mjs`), if it has any. The clip says in `helpers` how they go in it. */
export function carryClip(T, from, clip, to, fps = 30, told = undefined) {
  to.wholeRoll = true;  // until the roll is shared out
  try { return carried(T, from, clip, to, fps, told); } finally { to.wholeRoll = false; }
}

function carried(T, from, clip, to, fps, told) {
  const V = () => new T.Vector3(), Q = () => new T.Quaternion();
  standBy(from, from.source(clip));
  const bodyA = joints(from), bodyB = joints(to), stoodA = standOf(from), stoodB = standOf(to), bare = ['L', 'R'].filter(s => !(bodyA[`toe${s}`] >= 0));
  // a movement without toes says nothing of them; where they stand otherwise than they rest they go with the foot
  const pairs = pairUp(stoodB.own ? { ...bodyA, ...Object.fromEntries(bare.map(s => [`toe${s}`, bodyA[`foot${s}`] ?? -1])) } : bodyA, bodyB);
  if (!pairs.some(([slot]) => slot === 'hips') || pairs.length < 8) throw new Error('у движения и персонажа не нашлось общих суставов');
  const restA = i => from.restWorld[i], restB = i => to.restWorld[i], beasts = from.onFour && to.onFour, { face, align, slotOf } = alignment(T, from, to, pairs), back = face.clone().invert();

  const soles = SOLES.filter(s => slotOf.has(s) && bodyA[s] >= 0), standA = standing(from, soles, bodyA);
  const scale = standA > 1e-3 ? standing(to, soles, bodyB) / standA : to.height / from.height;

  const doc = newDoc(), src = { base: from.source(clip), strips: new Map() };
  const n = Math.max(2, Math.round(clip.duration * fps) + 1), times = Float32Array.from({ length: n }, (_, f) => (f === n - 1 ? clip.duration : f / fps));
  const order = pairs.map(([slot, a, b]) => ({ slot, a, b, level: depthOf(to, b), undo: stoodA.turn[a].clone().invert(), rest: (align.get(slot) || Q()).clone().multiply(stoodB.turn[b]), out: new Float32Array(n * 4) }))
    .filter((p, i, all) => all.findIndex(o => o.b === p.b) === i).sort((p, q) => p.level - q.level);
  const rolls = rollsOf(T, to, told), led = rolls.bones.filter(i => !order.some(p => p.b === i)).map(i => ({ b: i, out: new Float32Array(n * 4), at: rolls.moved.has(i) ? new Float32Array(n * 3) : null }));
  const hips = order.find(p => p.slot === 'hips'), place = new Float32Array(n * 3);
  const above = Q(), turn = Q(), at = V(), inverse = new T.Matrix4();
  const hipsRest = stoodB.world[hips.b], hipsFrom = stoodA.world[hips.a];
  const rig = i => to.bones[i];

  // Two spines share a bend differently, so equal turns bring the shoulders to different places. The line from the hips
  // to the shoulders is kept as the movement has it: what is missing is given to the bones of the back. A shoulder is
  // taken where the chest alone would have it: the collar bones turn after this by their own turns, and shoulders thrust
  // forward would otherwise bend the back as well, twice for one movement.
  const four = ['thighL', 'thighR', 'armL', 'armR'].map(s => slotOf.get(s)), backs = order.filter(p => p.slot.startsWith('spine'));
  const ofChest = perf => i => (perf.rig.partOf[i].startsWith('arm') ? shoulderOnChest(T, perf, i) : perf.bones[i].getWorldPosition(V()));
  const trunk = (key, place) => { const [a, b, c, d] = four.map(s => place(s[key])); return c.add(d).sub(a).sub(b).normalize(); };
  const hold = four.every(Boolean) && backs.length ? { from: trunk('a', i => restA(i).clone()).applyQuaternion(face), to: trunk('b', i => restB(i).clone()) } : null;
  const keepTrunk = () => {
    const now = trunk('a', ofChest(from)).applyQuaternion(face);
    const want = hold.to.clone().applyQuaternion(Q().setFromUnitVectors(hold.from, now));
    for (let k = 0; k < 3; k += 1) {
      const lack = Q().setFromUnitVectors(trunk('b', ofChest(to)), want), angle = 2 * Math.acos(Math.min(1, Math.abs(lack.w)));
      if (angle < 0.003) return;
      if (angle > 0.35) lack.slerp(Q(), 1 - 0.35 / angle);
      const turns = backs.map(p => rig(p.b).getWorldQuaternion(Q()).premultiply(lack));
      backs.forEach((p, i) => { rig(p.b).parent.getWorldQuaternion(above); rig(p.b).quaternion.copy(above.invert().multiply(turns[i])).normalize(); rig(p.b).updateMatrixWorld(true); });
    }
  };

  // where the hand and the foot of the movement are, seen from the shoulder and the hip, in shares of the limb
  const long = (perf, ...chain) => chain.slice(1).reduce((s, i, k) => s + perf.restWorld[i].distanceTo(perf.restWorld[chain[k]]), 0);
  const limbs = ['armL', 'armR', 'legL', 'legR'].map(id => [from.rig.limbs[id], to.rig.limbs[id]]).filter(([a, b]) => a && b)
    .map(([a, b]) => ({ a, b, share: long(to, b.upper, b.lower, b.end) / long(from, a.upper, a.lower, a.end) })).filter(l => l.share > 0 && Number.isFinite(l.share));
  const keepReach = () => {
    for (const { a, b, share } of limbs) {
      const far = from.bones[a.end].getWorldPosition(V()).sub(from.bones[a.upper].getWorldPosition(V()));
      if (beasts) {  // what the leg does besides standing, on top of how it stands here
        const body = from.turnOf(from.parentOf[a.upper]);
        far.sub(restA(a.end).clone().sub(restA(a.upper)).applyQuaternion(body)).applyQuaternion(face).multiplyScalar(share);
        far.add(restB(b.end).clone().sub(restB(b.upper)).applyQuaternion(body.premultiply(face).multiply(back)));
      } else far.applyQuaternion(face).multiplyScalar(share);
      to.solveLimb(b, rig(b.upper).getWorldPosition(V()).add(far));
    }
  };

  const legs = [...(beasts ? ['armL', 'armR'] : []), 'legL', 'legR'].map(id => ({ id, a: from.rig.limbs[id], b: to.rig.limbs[id], align: align.get(`foot${id.slice(-1)}`) || Q(), share: limbs.find(l => l.b === to.rig.limbs[id])?.share })).filter(l => l.a && l.b && l.share);
  const feet = legs.length ? feetOnFloor(T, { from, to, pairs: legs, face, scale, n, fps, duration: clip.duration, cyclic: from.repeats(src, clip.duration) }) : null;
  const setPose = f => {
    from.pose(times[f], doc, src, false);
    to.bones.forEach((b, i) => { b.quaternion.copy(to.rest[i].q); b.position.copy(to.rest[i].p); });
    to.root.updateMatrixWorld(true);
    let bent = !hold;
    for (const p of order) {
      const bone = rig(p.b);
      if (!bent && /^(collar|neck|head|arm)/.test(p.slot)) { keepTrunk(); bent = true; }
      from.bones[p.a].getWorldQuaternion(turn).multiply(p.undo).premultiply(face).multiply(back).multiply(p.rest);
      bone.parent.getWorldQuaternion(above);
      bone.quaternion.copy(above.invert().multiply(turn)).normalize();
      if (p === hips) {
        from.bones[p.a].getWorldPosition(at).sub(hipsFrom).applyQuaternion(face).multiplyScalar(scale).add(hipsRest);
        if (feet) at.y += feet.hips[f];
        bone.position.copy(at.applyMatrix4(inverse.copy(bone.parent.matrixWorld).invert()));
      }
      bone.updateMatrixWorld(true);
    }
    keepReach();
    feet?.put(f);
    rolls.apply(f, false);  // a hand is laid on the skin of a leg as it is in the end
  };
  // where the hands are is known from the shoulders; what they do to something else is told by where that is
  const drawn = {}, arms = (beasts ? [] : ['L', 'R']).filter(s => limbs.some(l => l.b === to.rig.limbs[`arm${s}`]));
  arms.forEach(s => { drawn[s] = new Float32Array(n * 3); });
  const draw = (s, f, by) => { const own = drawn[s].subarray(f * 3, f * 3 + 3); own[0] += by.x; own[1] += by.y; own[2] += by.z; nudge(s, by.toArray()); };
  // Two hands that meet, clap, hold one stick or cover the face are as far from each other as in the movement: broad
  // shoulders would part them, narrow ones would put one into the other
  const wrists = perf => arms.map(s => perf.bones[perf.rig.limbs[`arm${s}`].end].getWorldPosition(V())).reduce((a, b) => b.sub(a));
  const together = f => {
    if (arms.length < 2) return;
    const as = wrists(from), k = Math.min(1, Math.max(0, (MEET[1] - as.length() / from.height) / (MEET[1] - MEET[0])));
    if (k > 0) { as.applyQuaternion(face).multiplyScalar(scale).sub(wrists(to)).multiplyScalar(k / 2); draw(arms[1], f, as); draw(arms[0], f, as.negate()); }
  };
  // A hand at the head, scratching it or eating, is where the head is: shoulders lower than those of the movement would
  // bring it to the collar
  const known = atHead(from.root), headB = slotOf.get('head')?.b ?? -1, ears = headB >= 0 && Object.keys(known).length ? earsOf(T, to) : null;
  const toHead = f => arms.forEach(s => {
    const { from: off, w } = known[s] || {}, k = w?.length ? Math.min(w.length - 1, Math.round(times[f] / clip.duration * (w.length - 1))) : -1;
    if (!ears || !(w?.[k] > 0) || off?.length !== w.length * 3) return;
    const goal = ears.clone().sub(restB(headB)).applyQuaternion(to.turnOf(headB)).add(rig(headB).getWorldPosition(V())).add(V().fromArray(off, k * 3).applyQuaternion(face).multiplyScalar(scale));
    draw(s, f, goal.sub(rig(to.rig.limbs[`arm${s}`].end).getWorldPosition(V())).multiplyScalar(w[k]));
  });
  const nudge = (s, by) => to.solveLimb(to.rig.limbs[`arm${s}`], rig(to.rig.limbs[`arm${s}`].end).getWorldPosition(V()).add(at.fromArray(by)));
  const skin = beasts ? null : handsOnSkin(T, to, n, fps);
  // The roll of the arms is shared out only in what is written down: who moves a hand finds its elbow as the movement has it
  const keep = f => {
    const was = rolls.touched.map(i => [rig(i), rig(i).quaternion.clone(), rig(i).position.clone()]);
    rolls.apply(f, true);
    for (const { b, out, at: shift } of [...order, ...led]) { rig(b).quaternion.toArray(out, f * 4); if (shift) rig(b).position.toArray(shift, f * 3); }
    was.forEach(([b, q, p]) => { b.quaternion.copy(q); b.position.copy(p); });
    to.root.updateMatrixWorld(true);
  };
  if (feet) {  // where they stand, how high the hips are over them then
    times.forEach((t, f) => { from.pose(t, doc, src, false); feet.see(f); });
    feet.read();
    times.forEach((_, f) => setPose(f));
    feet.settle();
  }
  for (let f = 0; f < n; f += 1) {
    setPose(f);
    keep(f);
    rig(hips.b).position.toArray(place, f * 3);
    together(f);
    toHead(f);
    skin?.see(f, nudge);
  }
  for (const f of skin?.met() || []) {
    setPose(f);
    for (const s of arms) { const by = drawn[s].subarray(f * 3, f * 3 + 3); if (by.some(v => v)) nudge(s, by); }
    skin.settle(f, nudge);
  }
  const moved = Object.entries(skin?.moves() || {});
  for (const [s, by] of Object.entries(drawn)) { if (!by.some(v => v)) continue; const own = moved.find(([side]) => side === s); if (own) own[1] = own[1].map((v, i) => v + by[i]); else moved.push([s, by]); }
  for (let f = 0; f < n; f += 1) {
    const now = moved.map(([s, by]) => [to.rig.limbs[`arm${s}`], at.fromArray(by, f * 3).clone()]).filter(([, by]) => by.length() > 5e-4 * to.height);
    if (!now.length) continue;
    setPose(f);
    for (const [limb, by] of now) to.solveLimb(limb, rig(limb.end).getWorldPosition(V()).add(by));
    keep(f);
  }
  to.bones.forEach((b, i) => { b.quaternion.copy(to.rest[i].q); b.position.copy(to.rest[i].p); });
  to.root.updateMatrixWorld(true);
  const tracks = [...order, ...led].map(p => new T.QuaternionKeyframeTrack(`${rig(p.b).name}.quaternion`, times, p.out));
  tracks.push(new T.VectorKeyframeTrack(`${rig(hips.b).name}.position`, times, place), ...led.filter(p => p.at).map(p => new T.VectorKeyframeTrack(`${rig(p.b).name}.position`, times, p.at)));
  const done = new T.AnimationClip(clip.name, clip.duration, tracks);
  done.helpers = { rules: rolls.rules, slides: rolls.slides, owns: rolls.owns, bones: rolls.bones };
  done.userData = { carried: true, joints: pairs.length, moved: { fps, ...Object.fromEntries(moved) } };
  return done;
}

/** Is it one skeleton in two files? Names alone do not tell: a captured figure often borrows the usual names. */
export function sameRig(T, a, b) {
  if (a === b) return true;
  const shared = [];
  a.names.forEach((name, i) => { const k = b.byName.get(name); if (k !== undefined) shared.push([i, k]); });
  if (shared.length < Math.min(12, b.bones.length * 0.4)) return false;
  const known = p => p.bones.some(x => x.userData?.restWorld) || p.skinned;
  const lengths = shared.filter(([i, k]) => a.parentOf[i] >= 0 && b.parentOf[k] >= 0).map(([i, k]) => [a.rest[i].p, b.rest[k].p, i, k]).filter(([p, q]) => p.length() > 1e-6 && q.length() > 1e-6);
  if (!lengths.length) return false;
  const ratios = lengths.map(([p, q]) => q.length() / p.length()).sort((x, y) => x - y), usual = ratios[ratios.length >> 1];
  const turns = known(a) && known(b), u = new T.Quaternion();
  const off = lengths.filter(([p, q, i, k]) => p.angleTo(q) > 0.12 || Math.abs(q.length() / p.length() / usual - 1) > 0.06
    || (turns && u.copy(a.rest[i].q).angleTo(b.rest[k].q) > 0.12)).length;
  return off / lengths.length < 0.15;
}
