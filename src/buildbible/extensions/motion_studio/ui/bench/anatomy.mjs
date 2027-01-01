// How far a body bends: signs of a pose a living figure cannot take, whatever the surface looks like. A knee turned
// back, a shoulder at the ear, a wrist wound round itself — with the frames, the angle and how far the joint goes: as the
// model has told or as of people (`limits.mjs`). A cartoon may break them, but on purpose.
import { smooth } from './ground.mjs';
import { between, upTo } from './limits.mjs';
import { isHuman } from './rig.mjs';
import { flatFoot, footing } from './stand.mjs';
import { looseOf } from './twists.mjs';

export { isHuman };

const DEG = 180 / Math.PI;

/** How many bones are over this one. */
export const depthOf = (perf, i) => { let n = 0; for (let k = perf.parentOf[i]; k >= 0; k = perf.parentOf[k]) n += 1; return n; };

/** The name a bone is known by: its own, or the one it has got by the build of the body and from the file of its rig (`build.mjs`). */
export const called = (perf, i) => (perf.called || perf.names)[i] || '';

/** A bone of the body itself, not a helper beside it. */
export const plain = (perf, i) => !/twist|roll|bend|helper|mch|org|end$|top/i.test(called(perf, i));

/** The bone of the head, -1 when there is none. The back of some rigs goes up into the head under one name, «spine.006»: the head is then the
 *  bone most of its skin is on. */
export function headOf(perf) {
  const own = perf.names.map((_, i) => i).filter(i => perf.rig.partOf[i] === 'head' && plain(perf, i)), skin = i => perf.skin?.get(i)?.length || 0;
  return own.filter(i => /head/i.test(called(perf, i))).sort((a, b) => depthOf(perf, a) - depthOf(perf, b))[0] ?? own.filter(skin).sort((a, b) => skin(b) - skin(a))[0] ?? -1;
}

/** The way a bone goes from its joint, in its own axes at rest. */
export function along(T, perf, i) {
  const limb = Object.values(perf.rig.limbs).find(l => l.end === i || l.lower === i || l.upper === i);
  let child;
  if (limb?.upper === i) child = limb.lower;
  else if (limb?.lower === i) child = limb.end;
  else if (limb?.kind === 'leg' && limb.toe >= 0) child = limb.toe;
  else if (limb?.kind === 'arm') {
    // Metacarpal bases and helper bones may precede the middle knuckle in an exported hand.
    const middle = perf.rig.fingers?.[limb.side]?.middle || [];
    child = middle.find(j => !/base|metacarp/i.test(called(perf, j))) ?? middle[0];
  }
  child ??= perf.parentOf.findIndex(p => p === i);
  const from = perf.restWorld[i];
  const to = child >= 0 && perf.restWorld[child].distanceTo(from) > 1e-4 ? perf.restWorld[child].clone().sub(from)
    : perf.parentOf[i] >= 0 ? from.clone().sub(perf.restWorld[perf.parentOf[i]]) : new T.Vector3(0, 1, 0);
  return (to.length() > 1e-6 ? to.normalize() : to.set(0, 1, 0)).applyQuaternion(perf.restTurn[i].clone().invert());
}

/** How far a turn goes round an axis, degrees, −180…180. */
const roundOf = (q, axis) => { const w = 2 * Math.atan2(q.x * axis.x + q.y * axis.y + q.z * axis.z, q.w) * DEG; return w > 180 ? w - 360 : w < -180 ? w + 360 : w; };

/** Turn of a bone round its own length from its rest under the parent, degrees, −180…180. */
export function twistOf(T, perf, i) {
  const axes = perf._along || (perf._along = perf.bones.map((_, k) => along(T, perf, k)));
  return roundOf(perf.rest[i].q.clone().invert().multiply(perf.bones[i].quaternion), axes[i]);
}

/** The palm of a hand at rest, in the scene: `along` from the wrist to the knuckles, `across` to the side of the thumb, `out` from the
 *  palm; `reach`: how far the knuckles are, `wide`: how far the first of them is from the last. */
export function palmAxes(T, perf, side) {
  const limb = perf.rig.limbs[`arm${side}`], F = perf.rig.fingers[side] || {}, wrist = perf.restWorld[limb.end], first = F.index || F.middle, last = F.pinky || F.ring;
  let along, across, wide, reach;
  if (first && last && first !== last) {
    const [a, b] = [first, last].map(list => perf.restWorld[list[0]]);
    along = a.clone().add(b).multiplyScalar(0.5).sub(wrist); reach = along.length(); across = a.clone().sub(b); wide = across.length();
  } else {  // a hand without fingers: it goes on along the forearm, its thumb looks ahead
    along = wrist.clone().sub(perf.restWorld[limb.lower]); across = perf.front.clone(); wide = reach = 0;
  }
  along.normalize(); across.addScaledVector(along, -across.dot(along)).normalize();
  return { along, across, out: along.clone().cross(across).multiplyScalar(side === 'L' ? 1 : -1).normalize(), wide, reach };
}

// the ways a joint goes aside, in pairs of opposite ones
const WAYS = { wrist: [['palm', 'back'], ['thumb', 'little']], ankle: [['up', 'down'], ['in', 'out']], neck: [['forward', 'back'], ['side', 'side']] };

/** How a joint is inclined when it is turned by `own` from straight: { angle, way: the nearest of its ways, limit: how far it goes just
 *  that way, turn: how far round `along` }. `axes` — of the straight joint: the length of what it hangs on, and where that leans to when
 *  the joint goes the first way of each pair; `has` — how far it goes each way. It is seen from the joint itself: a hand wound round with its forearm still bends to its own palm. */
function leanOf(T, has, joint, own, [along, ahead, near]) {
  const seen = along.clone().applyQuaternion(own.clone().invert()), x = seen.dot(ahead), y = seen.dot(near), [one, two] = WAYS[joint];
  return { angle: seen.angleTo(along) * DEG, limit: between(x, y, one.map(k => has[k]), two.map(k => has[k])), way: Math.abs(x) >= Math.abs(y) ? one[Number(x < 0)] : two[Number(y < 0)], turn: roundOf(own, along) };
}

/** The straight hand or foot of a limb, which its limits are told from: a hand in line with its forearm, its thumb the way the elbow bends,
 *  a foot flat on the floor. A model may rest otherwise, on its toes or with its palms ahead; the file of its rig tells where the joint has its zero (`reference.mjs`).
 *  { turn: from rest to straight, in the scene; home: how the bone then stands in it; q: the bone under its parent; axes: as `leanOf` takes them;
 *  still: how far round its length the model rests off it, degrees; bends: the way the elbow of a human arm bends, which the straight hand is turned to }. */
export function straightOf(T, perf, limb) {
  const known = perf._ends || (perf._ends = new Map()), i = limb.end, at = k => perf.restWorld[k], rest = perf.restTurn[i], turn = new T.Quaternion();
  if (known.has(i)) return known.get(i);
  let axes, bends = null;
  if (limb.kind === 'leg') {
    const up = new T.Vector3(0, 1, 0), { turn: flat, way: toe } = flatFoot(perf, limb), side = toe.clone().cross(up);
    turn.copy(flat);
    axes = [up, toe, side.multiplyScalar(limb.side === 'R' ? -1 : 1).normalize()];
  } else {
    const { along, across, out, wide } = palmAxes(T, perf, limb.side), fore = at(i).clone().sub(at(limb.lower)).normalize();
    const zero = perf.reference?.zero.get(i);
    if (zero) turn.copy(zero);
    else if (isHuman(perf)) {
      turn.setFromUnitVectors(along, fore);
      if (wide) {  // its fingers tell where the thumb is
        const thumb = across.clone().applyQuaternion(turn), to = hingeIn(T, perf, limb).clone().applyQuaternion(perf.restTurn[limb.upper]).cross(fore);
        turn.premultiply(new T.Quaternion().setFromAxisAngle(fore, Math.atan2(thumb.clone().cross(to).dot(fore), thumb.dot(to))));
      }
    }
    axes = [along, out.negate(), across.negate()].map(v => v.applyQuaternion(turn));
    if (isHuman(perf)) bends = hingeIn(T, perf, limb).clone().applyQuaternion(perf.restTurn[limb.upper]).cross(axes[0]);
  }
  const home = turn.clone().multiply(rest), straight = { turn, home, q: perf.rest[i].q.clone().multiply(rest.clone().invert()).multiply(home), axes, still: -roundOf(turn, axes[0]), bends };
  known.set(i, straight);
  return straight;
}

/** How far a hand is turned together with its forearm, degrees: from the way the elbow bends now to where its thumb looks, once it is laid in line with the
 *  forearm. One rig lays all of that turn on the hand, another a half of it on the bone of the forearm: the hand alone would tell of its part only.
 *  The arm turns in its shoulder too, and a movement may leave that off the bone of the upper arm: a well bent elbow then shows its axis itself. Nearly
 *  straight, or bent back, it shows none, and the one of the model holds. */
function woundOf(T, perf, limb, { turn, axes: [length], bends }, usual) {
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3()), low = at(limb.lower), arm = low.clone().sub(at(limb.upper)).normalize(), fore = at(limb.end).sub(low).normalize();
  const hinge = hingeOf(T, perf, limb), seen = arm.clone().cross(fore).normalize(), to = hinge.clone().lerp(seen, smooth(arm.angleTo(fore) * DEG, 10, 50) * (1 - smooth(seen.angleTo(hinge) * DEG, 100, 125))).cross(fore);
  if (to.lengthSq() < 1e-6) return usual;  // a forearm along the axis of its elbow bends no way at all
  const own = perf.bones[limb.end].getWorldQuaternion(new T.Quaternion()).multiply(perf.restTurn[limb.end].clone().invert()).multiply(turn.clone().invert());
  const thumb = bends.clone().applyQuaternion(own).applyQuaternion(new T.Quaternion().setFromUnitVectors(length.clone().applyQuaternion(own), fore));
  return Math.atan2(to.clone().cross(thumb).dot(fore), to.dot(thumb)) * DEG;
}

/** How far the hand or the foot of a limb is turned from straight and how far it goes: as `leanOf` tells, a human hand together with its forearm. */
export function endOf(T, perf, limb) {
  const straight = straightOf(T, perf, limb), { q, home, axes } = straight, own = home.clone().multiply(q.clone().invert()).multiply(perf.bones[limb.end].quaternion).multiply(home.clone().invert());
  if (limb.kind !== 'leg') {
    const has = perf.limits.wrist, end = leanOf(T, has, 'wrist', own, axes);
    if (straight.bends) end.turn = woundOf(T, perf, limb, straight, end.turn);
    return { ...end, has, turnWay: end.turn * (limb.side === 'R' ? -1 : 1) > 0 ? 'turn_in' : 'turn_out' };
  }
  const has = { ...perf.limits.ankle }, bears = has.up === has.lift ? 1 : footing(perf, limb);
  has.up = has.lift = 1 / (bears / has.up + (1 - bears) / has.lift);  // the less of its weight is on it, the less far up
  const end = leanOf(T, has, 'ankle', own, axes);
  return { ...end, has, way: end.way === 'up' && bears < 0.5 ? 'lift' : end.way, turnWay: 'turn' };
}

/** Angle between the present and the rest direction of a bone as its parent sees it. */
export function swingOf(T, perf, i) {
  const a = along(T, perf, i);
  return a.clone().applyQuaternion(perf.bones[i].quaternion).angleTo(a.clone().applyQuaternion(perf.rest[i].q)) * DEG;
}

/** The axis the middle joint of a limb bends round: a turn round it bends the limb. It is found at rest and kept in the axes of the
 *  upper bone, so that it goes along with the thigh or the arm. */
function hingeIn(T, perf, limb) {
  let own = perf._hinge?.get(limb);
  if (!own) {
    const p = i => perf.restWorld[i], ab = p(limb.lower).clone().sub(p(limb.upper)), bc = p(limb.end).clone().sub(p(limb.lower));
    const bend = ab.angleTo(bc) * DEG, seen = ab.clone().cross(bc).normalize();
    // a knee goes forward, an elbow back; a limb well bent at rest shows its way itself. A slight bend tells as much of where
    // the joints were put by hand as of their axis: two arms of one even body differed by 50° so. It counts the more, the more it is bent
    const usual = perf.front.clone().multiplyScalar(limb.kind === 'arm' ? -1 : 1).cross(ab.normalize());
    const plain = usual.length() > 0.2, shown = bend > 25 || (bend > 3 && !plain) ? 1 : seen.angleTo(usual) * DEG < 60 ? Math.max(0, (bend - 10) / 15) : 0;
    // a limb that points ahead at rest: a knee bends down, an elbow up
    own = (plain ? usual.normalize() : perf.front.clone().cross(new T.Vector3(0, limb.kind === 'arm' ? 1 : -1, 0))).lerp(seen, shown).normalize();
    own.applyQuaternion(perf.restTurn[limb.upper].clone().invert());
    (perf._hinge = perf._hinge || new Map()).set(limb, own);
  }
  return own;
}

/** { parts: the bones along the upper part of a limb that may have its roll at the elbow or the knee instead of the upper one, first: the one at the
 *  shoulder or the hip }. Where the upper bone holds the
 *  skin there itself, it has the roll too, and a piece only holds the shoulder back. A skeleton without a skin does not tell: its pieces of the far half. */
function sharesOf(T, perf, limb) {
  const known = perf._shares || (perf._shares = new Map());
  if (!known.has(limb)) {
    const from = perf.restWorld[limb.upper], way = perf.restWorld[limb.lower].clone().sub(from), long = way.length(), under = (i, top) => { while (i >= 0 && i !== top) i = perf.parentOf[i]; return i === top; };
    way.divideScalar(long || 1);
    known.set(limb, perf.skinned && !looseOf(T, perf).has(limb.upper) ? [] : perf.names.map((_, i) => i).filter(i => {
      if (i === limb.upper || !under(i, limb.upper) || under(i, limb.lower)) return false;
      const v = perf.restWorld[i].clone().sub(from), x = v.dot(way) / long;
      return x > (perf.skinned ? -0.02 : 0.5) && x < 0.98 && v.addScaledVector(way, -x * long).length() < 0.02 * long;
    }));
    const at = i => perf.restWorld[i].distanceTo(from) / long, parts = known.get(limb), first = [...parts].sort((a, b) => at(a) - at(b))[0];
    known.set(limb, { parts, first: parts.length && at(first) < 0.2 ? first : limb.upper });
  }
  return known.get(limb);
}

const LAGS = 0.35, AWRY = 16;  // the last piece may be behind the elbow by this share of the roll, and never by more degrees than that
/** The same axis in the pose the figure is in. An upper arm that leaves its roll to its pieces stands turned to its elbow by as much as 70°: the
 *  one that has gone farthest from what stands at the shoulder is asked. It may still be a little behind, and the forearm tells the rest; what the forearm is turned
 *  more than that is the turn of the palm, and the elbow does not go with it. `wholeRoll` — the whole roll is still in the upper bone (`carry.mjs`);
 *  where the laws of a rig count the pieces from it, it is always there. */
export function hingeOf(T, perf, limb) {
  const home = hingeIn(T, perf, limb).clone().applyQuaternion(perf.restTurn[limb.upper]), by = i => home.clone().applyQuaternion(perf.turnOf(i)), upper = by(limb.upper);
  if (perf.wholeRoll || perf.laws?.leads?.has(perf.names[limb.upper])) return upper;
  const { parts, first } = sharesOf(T, perf, limb);
  if (!parts.length) return upper;
  const still = by(first);
  let far = upper, gone = upper.angleTo(still) * DEG;
  for (const i of parts) { const x = by(i), a = x.angleTo(still) * DEG; if (a > gone) { far = x; gone = a; } }
  const own = by(limb.lower), lag = Math.max(0.01, Math.min(AWRY, LAGS * gone));
  return own.lerp(far, smooth(own.angleTo(far) * DEG, lag / 2, lag)).normalize();
}

/** To which side of its axis the lower part of a limb lies at rest: a limb that goes over straight goes by that side. */
export function sideOf(perf, limb) {
  const p = i => perf.restWorld[i], way = p(limb.lower).clone().sub(p(limb.upper)).normalize(), home = perf._hinge.get(limb).clone().applyQuaternion(perf.restTurn[limb.upper]);
  return p(limb.end).clone().sub(p(limb.lower)).dot(home.addScaledVector(way, -home.dot(way))) < 0 ? -1 : 1;
}

/** How far a limb is bent off its axis now, 0 … 1: how much more or less than at rest one of its bones leans along it. `arm` and `fore` — the ways they go. */
export function offHinge(perf, limb, hinge, arm, fore) {
  const at = i => perf.restWorld[i], home = perf._hinge.get(limb).clone().applyQuaternion(perf.restTurn[limb.upper]), lies = (a, b) => at(b).clone().sub(at(a)).normalize().dot(home);
  return Math.max(Math.abs(arm.dot(hinge) - lies(limb.upper, limb.lower)), Math.abs(fore.dot(hinge) - lies(limb.lower, limb.end)));
}

/** How a limb bends now: the angle at its middle joint and how far the plane of the bend has turned from the usual one. A limb as good as straight has no plane. */
export function bendOf(T, perf, limb) {
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3());
  const a = at(limb.upper), b = at(limb.lower), c = at(limb.end), ab = b.clone().sub(a), bc = c.sub(b);
  const angle = ab.angleTo(bc) * DEG;
  return { angle, back: angle < 2 ? 0 : ab.cross(bc).normalize().angleTo(hingeOf(T, perf, limb)) * DEG };
}

/** How far a knee or an elbow is bent against its joint, degrees, 0 when it is not. The arm turns in its shoulder, so only a bend clearly
 *  against the joint is called so; a part of it that goes aside is not back. */
export function againstOf(T, perf, limb) {
  const { angle, back } = bendOf(T, perf, limb);
  return back > (limb.kind === 'leg' ? 100 : 125) ? -angle * Math.cos(back / DEG) : 0;
}

/** Where a shoulder would be if its collar bone stood as at rest: the line of the back goes to it. A shoulder thrust forward or
 *  lifted by its collar bone says nothing of how the back is bent. */
export function shoulderOnChest(T, perf, i) {
  let k = perf.parentOf[i];
  while (k >= 0 && perf.rig.partOf[k].startsWith('arm')) k = perf.parentOf[k];
  return k < 0 ? perf.bones[i].getWorldPosition(new T.Vector3()) : perf.restWorld[i].clone().sub(perf.restWorld[k]).applyQuaternion(perf.turnOf(k)).add(perf.bones[k].getWorldPosition(new T.Vector3()));
}

/** The bone a shoulder is lifted by, or -1. */
export const collarOf = (perf, limb) => { const i = perf.parentOf[limb.upper]; return i >= 0 && /clav|collar|shoulder/i.test(called(perf, i)) ? i : -1; };

/** A turn of a joint that has gone `angle` comes back softly: from `from` on, which is still usual, it is pressed together, so nothing
 *  jerks where the limit begins, and it never gets past `from + room`. */
const pressed = (angle, from, room) => angle <= from ? angle : from + room * Math.tanh((angle - from) / room);

/** A bone turned too far from its rest comes back towards it, never past `from + room` degrees. */
export function pressBack(T, perf, i, from, room) {
  const bone = perf.bones[i], a = along(T, perf, i), now = a.clone().applyQuaternion(bone.quaternion), rest = a.applyQuaternion(perf.rest[i].q);
  const angle = rest.angleTo(now) * DEG;
  if (angle > from) pullBack(T, bone, rest, now, pressed(angle, from, room) - angle);
}

/** Turns a bone by `by` degrees on the way from one direction to another, both as its parent sees them. */
function pullBack(T, bone, from, to, by) {
  const axis = from.clone().cross(to);
  if (axis.lengthSq() < 1e-12) {
    const turn = new T.Quaternion().setFromUnitVectors(from.clone().normalize(), to.clone().normalize());
    axis.set(turn.x, turn.y, turn.z);
  }
  bone.quaternion.premultiply(new T.Quaternion().setFromAxisAngle(axis.normalize(), by / DEG));
  bone.updateMatrixWorld(true);
}

/** A wrist turned past what it can do comes back inside its limit, which begins to hold at the share `from` of it and never lets it past the share `to`. First it unwinds, for a
 *  hand turned round its own length bends another way. Just past the share `share` of its limit it stops there; the further it went the less of it is left, and
 *  nothing of half a turn, so a hand that goes on round does not jump from one side to the other. A hand turned as the model rests stays so, when that is within the limit. */
export function easeWrist(T, perf, limb, [from, to], share) {
  const { q, home, axes: [length], still } = straightOf(T, perf, limb), bone = perf.bones[limb.end], own = length.clone().applyQuaternion(home.clone().invert());
  const { turn, turnWay, has } = endOf(T, perf, limb), far = Math.abs(turn), free = Math.max(share * has[turnWay], Math.min(still * Math.sign(turn), 0.995 * has[turnWay]));
  if (far > free) {
    bone.quaternion.multiply(new T.Quaternion().setFromAxisAngle(own, (Math.sign(turn) * free * (1 - ((far - free) / (180 - free)) ** 2) - turn) / DEG));
    bone.updateMatrixWorld(true);
  }
  const { angle, limit } = endOf(T, perf, limb);
  if (Number.isFinite(limit) && angle > from * limit) pullBack(T, bone, own.clone().applyQuaternion(q), own.applyQuaternion(bone.quaternion), pressed(angle, from * limit, (to - from) * limit) - angle);
}

/** A shoulder thrust up or forward by its collar bone comes back inside its limit; the arm under it stays turned as it was. */
export function easeCollar(T, perf, limb, [from, to]) {
  const collar = collarOf(perf, limb), arm = perf.bones[limb.upper], limit = perf.limits.collar.any;
  if (collar < 0 || !Number.isFinite(limit)) return;
  const held = arm.getWorldQuaternion(new T.Quaternion());
  pressBack(T, perf, collar, from * limit, (to - from) * limit);
  arm.quaternion.copy(arm.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(held)).normalize();
  arm.updateMatrixWorld(true);
}

/** Wrists and shoulders a model has turned past what they can do come back to their limit, in the pose the figure is in. */
export function easeArms(T, perf) {
  if (!isHuman(perf)) return;
  for (const l of Object.values(perf.rig.limbs)) {
    if (l.kind !== 'arm') continue;
    easeCollar(T, perf, l, [0.47, 0.94]);
    easeWrist(T, perf, l, [0.68, 0.9], 0.9);
  }
}

/** A knee or an elbow a model has bent against its joint bends the way it can; the foot or the hand stays where it is and as
 *  it is turned. A bend to the side is left alone up to `free`; from there on the further it goes the less of it is left,
 *  and nothing of one straight back, so a limb that passes through straight does not jump. */
export function easeHinges(T, perf, limbs = Object.values(perf.rig.limbs)) {
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3()), turn = (axis, angle) => new T.Quaternion().setFromAxisAngle(axis, angle);
  for (const l of limbs) {
    if (!['arm', 'leg'].includes(l.kind)) continue;
    const a = at(l.upper), b = at(l.lower), c = at(l.end), way = b.clone().sub(a), low = c.clone().sub(b), angle = way.angleTo(low), free = l.kind === 'leg' ? 60 : 100;
    const axis = way.normalize().clone().cross(low), usual = hingeOf(T, perf, l).projectOnPlane(way);
    if (angle * DEG < 0.5 || axis.length() < 1e-6 || usual.length() < 1e-3) continue;
    const off = usual.normalize().angleTo(axis.normalize()) * DEG;
    if (off <= free) continue;
    const side = Math.sign(usual.clone().cross(axis).dot(way)) || 1, right = usual.applyQuaternion(turn(way, side * free * (180 - off) / (180 - free) / DEG));
    const end = perf.bones[l.end], held = end.getWorldQuaternion(new T.Quaternion());
    perf._spin(perf.bones[l.lower], turn(right, angle).multiply(turn(axis, -angle)));
    perf._spin(perf.bones[l.upper], new T.Quaternion().setFromUnitVectors(at(l.end).sub(a).normalize(), c.clone().sub(a).normalize()));
    end.quaternion.copy(end.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(held)).normalize();
    end.updateMatrixWorld(true);
  }
}

/** Follow only the neck and head on the way from the chest. Hair, eyes and jaws do not turn the neck. */
export function neckChain(perf) {
  const part = perf.rig.parts.find(p => p.id === 'head')?.bones || [];
  const top = part.find(i => /head|голов/i.test(called(perf, i))) ?? part.at(-1), chain = [];
  for (let i = top; i >= 0 && part.includes(i); i = perf.parentOf[i]) chain.unshift(i);
  return chain;
}

export function headAngles(T, perf, chain) {
  const chest = perf.parentOf[chain[0]], top = chain.at(-1);
  const turn = perf.turnOf(top);
  if (chest >= 0) turn.premultiply(perf.turnOf(chest).invert());
  const up = new T.Vector3(0, 1, 0), { angle, limit, way, turn: yaw } = leanOf(T, perf.limits.neck, 'neck', turn, [up, perf.front.clone().negate(), up.clone().cross(perf.front)]);
  const local = Math.max(...chain.map(i => perf.bones[i].quaternion.angleTo(perf.rest[i].q) * DEG));
  return { yaw: Math.abs(yaw), bow: angle, limit, way, local };
}

const HAND = { palm: 'согнута к ладони', back: 'отогнута к тылу', thumb: 'отклонена к большому пальцу', little: 'отклонена к мизинцу' };
const FOOT = { up: 'поднята носком вверх', lift: 'поднята носком вверх', down: 'вытянута носком вниз', in: 'подвёрнута подошвой внутрь', out: 'вывернута подошвой наружу' };
const HEAD = { forward: 'опущена вперёд', back: 'запрокинута назад', side: 'наклонена вбок' };

/** What is out of measure in the pose the figure is in: [{ part, bone, joint, value, limit, text }]. */
export function posture(T, perf) {
  const out = [], { rig, limits } = perf, add = (part, i, joint, value, limit, text) => { if (value > limit) out.push({ part, bone: perf.names[i], joint, value, limit, text: text() }); };
  for (const [id, l] of Object.entries(rig.limbs)) {
    if (!['arm', 'leg'].includes(l.kind)) continue;
    const side = l.side === 'L' ? 'Лев' : 'Прав', leg = l.kind === 'leg', { angle } = bendOf(T, perf, l), against = againstOf(T, perf, l), fold = leg ? 'knee' : 'elbow';
    const name = leg ? (l.side === 'L' ? 'Левое колено' : 'Правое колено') : `${side}ый локоть`;
    add(id, l.lower, 'back', against, limits[fold].back, () => `${name} согнут${leg ? 'о' : ''} в обратную сторону на ${Math.round(against)}°`);
    add(id, l.lower, 'bend', angle, limits[fold].bend, () => `${name} сложен${leg ? 'о' : ''} на ${Math.round(angle)}°, ${upTo(limits, fold, 'bend')}`);
    const end = endOf(T, perf, l), joint = leg ? 'ankle' : 'wrist', turn = Math.abs(end.turn), here = { own: limits.own, [joint]: end.has };
    add(id, l.end, 'lean', end.angle, end.limit, () => `${side}ая ${leg ? `стопа ${FOOT[end.way]}` : `кисть ${HAND[end.way]}`} на ${Math.round(end.angle)}°, ${upTo(here, joint, end.way, end.limit)}`);
    add(id, l.end, 'turn', turn, end.has[end.turnWay], () => (leg ? `${side}ая стопа повёрнута относительно голени на ${Math.round(turn)}°, ${upTo(limits, joint, 'turn')}`
      : `${side}ая кисть повёрнута ${end.turnWay === 'turn_in' ? 'внутрь' : 'наружу'} на ${Math.round(turn)}°, ${upTo(limits, joint, end.turnWay)} вместе с предплечьем`));
    const collar = leg ? -1 : collarOf(perf, l);
    if (collar >= 0) {
      const v = swingOf(T, perf, collar);
      add(id, collar, 'collar', v, limits.collar.any, () => `${side}ое плечо вздёрнуто: ключица повёрнута на ${Math.round(v)}°, ${upTo(limits, 'collar', 'any')}`);
    }
  }
  const head = neckChain(perf), most = limits.neck.turn;
  if (head.length && Object.values(limits.neck).some(Number.isFinite)) {
    const { yaw, bow, limit, way, local } = headAngles(T, perf, head);
    add('head', head[0], 'turn', yaw, most, () => `Голова повёрнута на ${Math.round(yaw)}° от плеч, ${upTo(limits, 'neck', 'turn')}`);
    add('head', head[0], 'lean', bow, limit, () => `Голова ${HEAD[way]} на ${Math.round(bow)}° от оси плеч, ${upTo(limits, 'neck', way, limit)}${bow > 135 ? ': висит вверх ногами' : ''}`);
    if (yaw <= most && bow <= limit) add('head', head[0], 'local', local, most, () => `Часть шеи повёрнута на ${Math.round(local)}° относительно соседней кости`);
  }
  return out;
}

/** The same over a clip, frames in a row are one mark. */
export function postureMarks(rows, fps) {
  const open = new Map(), out = [];
  rows.forEach((list, f) => {
    const here = new Set();
    list.forEach(p => {
      const key = `${p.part}:${p.bone}:${p.joint}`;
      here.add(key);
      const m = open.get(key);
      if (!m) open.set(key, { ...p, kind: 'limit', unit: '°', from: f / fps, to: f / fps, when: f / fps }); else { m.to = f / fps; if (p.value - p.limit > m.value - m.limit) Object.assign(m, { value: p.value, limit: p.limit, text: p.text, when: f / fps }); }
    });
    for (const [key, m] of open) if (!here.has(key)) { out.push(m); open.delete(key); }
  });
  out.push(...open.values());
  return out.filter(m => m.to - m.from > 1.5 / fps);
}
