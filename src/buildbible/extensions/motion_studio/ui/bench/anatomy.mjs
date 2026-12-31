// How far a body bends: signs of a pose a living figure cannot take, whatever the surface looks like. A knee turned
// back, a shoulder at the ear, a wrist wound round itself — with the frames, the angle and the usual limit.

const DEG = 180 / Math.PI;
// usual limits of a healthy adult, degrees, with a little to spare: a cartoon may break them, but on purpose
export const HUMAN = { elbow: 160, knee: 162, back: 12, wrist: 95, palm: 110, collar: 32, neck: 95, nod: 90, spine: 75, ankle: 75 };

/** How many bones are over this one. */
export const depthOf = (perf, i) => { let n = 0; for (let k = perf.parentOf[i]; k >= 0; k = perf.parentOf[k]) n += 1; return n; };

/** A bone of the body itself, not a helper beside it. */
export const plain = (perf, i) => !/twist|roll|bend|helper|mch|org|end$|top/i.test(perf.names[i]);

/** The bone of the head, -1 when there is none. The back of some rigs goes up into the head under one name, «spine.006»: the head is then the
 *  bone most of its skin is on. */
export function headOf(perf) {
  const own = perf.names.map((_, i) => i).filter(i => perf.rig.partOf[i] === 'head' && plain(perf, i)), skin = i => perf.skin?.get(i)?.length || 0;
  return own.filter(i => /head/i.test(perf.names[i])).sort((a, b) => depthOf(perf, a) - depthOf(perf, b))[0] ?? own.filter(skin).sort((a, b) => skin(b) - skin(a))[0] ?? -1;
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
    child = middle.find(j => !/base|metacarp/i.test(perf.names[j])) ?? middle[0];
  }
  child ??= perf.parentOf.findIndex(p => p === i);
  const from = perf.restWorld[i];
  const to = child >= 0 && perf.restWorld[child].distanceTo(from) > 1e-4 ? perf.restWorld[child].clone().sub(from)
    : perf.parentOf[i] >= 0 ? from.clone().sub(perf.restWorld[perf.parentOf[i]]) : new T.Vector3(0, 1, 0);
  return (to.length() > 1e-6 ? to.normalize() : to.set(0, 1, 0)).applyQuaternion(perf.restTurn[i].clone().invert());
}

/** Turn of a bone round its own length from its rest under the parent, degrees, −180…180. */
export function twistOf(T, perf, i) {
  const axes = perf._along || (perf._along = perf.bones.map((_, k) => along(T, perf, k)));
  const d = perf.rest[i].q.clone().invert().multiply(perf.bones[i].quaternion), a = axes[i];
  const w = 2 * Math.atan2(d.x * a.x + d.y * a.y + d.z * a.z, d.w) * DEG;
  return w > 180 ? w - 360 : w < -180 ? w + 360 : w;
}

/** Angle between the present and the rest direction of a bone as its parent sees it. */
export function swingOf(T, perf, i) {
  const a = along(T, perf, i);
  return a.clone().applyQuaternion(perf.bones[i].quaternion).angleTo(a.clone().applyQuaternion(perf.rest[i].q)) * DEG;
}

/** The axis the middle joint of a limb bends round, in the pose the figure is in: a turn round it bends the limb.
 *  It is found at rest and kept in the axes of the upper bone, so that it goes along with the thigh or the arm. */
export function hingeOf(T, perf, limb) {
  let own = perf._hinge?.get(limb);
  if (!own) {
    const p = i => perf.restWorld[i], ab = p(limb.lower).clone().sub(p(limb.upper)), bc = p(limb.end).clone().sub(p(limb.lower));
    const bend = ab.angleTo(bc) * DEG, seen = ab.clone().cross(bc).normalize();
    // a knee goes forward, an elbow back; a limb well bent at rest shows its way itself, a slight bend aside is nothing
    const usual = perf.front.clone().multiplyScalar(limb.kind === 'arm' ? -1 : 1).cross(ab.normalize());
    const plain = usual.length() > 0.2, trust = bend > 25 || (bend > 3 && (!plain || seen.angleTo(usual) * DEG < 60));
    own = trust ? seen : plain ? usual.normalize() : new T.Vector3(1, 0, 0);
    own.applyQuaternion(perf.restTurn[limb.upper].clone().invert());
    (perf._hinge = perf._hinge || new Map()).set(limb, own);
  }
  return own.clone().applyQuaternion(perf.bones[limb.upper].getWorldQuaternion(new T.Quaternion()));
}

/** How a limb bends now: the angle at its middle joint and how far the plane of the bend has turned from the usual one. */
export function bendOf(T, perf, limb) {
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3());
  const a = at(limb.upper), b = at(limb.lower), c = at(limb.end), ab = b.clone().sub(a), bc = c.sub(b);
  const angle = ab.angleTo(bc) * DEG;
  return { angle, back: angle < 8 ? 0 : ab.cross(bc).normalize().angleTo(hingeOf(T, perf, limb)) * DEG };
}

export const isHuman = perf => Boolean(perf.rig.limbs.legL && perf.rig.limbs.armL && !perf.onFour);

/** Where a shoulder would be if its collar bone stood as at rest: the line of the back goes to it. A shoulder thrust forward or
 *  lifted by its collar bone says nothing of how the back is bent. */
export function shoulderOnChest(T, perf, i) {
  let k = perf.parentOf[i];
  while (k >= 0 && perf.rig.partOf[k].startsWith('arm')) k = perf.parentOf[k];
  return k < 0 ? perf.bones[i].getWorldPosition(new T.Vector3()) : perf.restWorld[i].clone().sub(perf.restWorld[k]).applyQuaternion(perf.turnOf(k)).add(perf.bones[k].getWorldPosition(new T.Vector3()));
}

/** The bone a shoulder is lifted by, or -1. */
export const collarOf = (perf, limb) => { const i = perf.parentOf[limb.upper]; return i >= 0 && /clav|collar|shoulder/i.test(perf.names[i]) ? i : -1; };

/** A bone turned too far from its rest comes back towards it, never past `from + room` degrees. Softly: from a turn that is
 *  still usual the rest is pressed together, so nothing jerks where the limit begins. */
export function pressBack(T, perf, i, from, room) {
  const bone = perf.bones[i], a = along(T, perf, i), now = a.clone().applyQuaternion(bone.quaternion), rest = a.applyQuaternion(perf.rest[i].q);
  const angle = rest.angleTo(now) * DEG, axis = rest.cross(now);
  if (angle <= from) return;
  if (axis.lengthSq() < 1e-12) {
    const turn = new T.Quaternion().setFromUnitVectors(a.normalize(), now.normalize());
    axis.set(turn.x, turn.y, turn.z);
  }
  bone.quaternion.premultiply(new T.Quaternion().setFromAxisAngle(axis.normalize(), (from + room * Math.tanh((angle - from) / room) - angle) / DEG));
  bone.updateMatrixWorld(true);
}

/** A bone wound round its own length past `free` degrees unwinds: the further it went the less of it is left, and nothing
 *  of half a turn, so a hand that goes on round does not jump from one side to the other. */
export function unwind(T, perf, i, free) {
  const w = twistOf(T, perf, i), far = Math.abs(w);
  if (far <= free) return;
  perf.bones[i].quaternion.multiply(new T.Quaternion().setFromAxisAngle(along(T, perf, i), (Math.sign(w) * free * (180 - far) / (180 - free) - w) / DEG));
  perf.bones[i].updateMatrixWorld(true);
}

/** Wrists and shoulders a model has turned past what they can do come back to their limit, in the pose the figure is in.
 *  The arm under an eased shoulder stays turned as it was. */
export function easeArms(T, perf) {
  if (!isHuman(perf)) return;
  for (const l of Object.values(perf.rig.limbs)) {
    if (l.kind !== 'arm') continue;
    const collar = collarOf(perf, l), arm = perf.bones[l.upper];
    if (collar >= 0) {
      const held = arm.getWorldQuaternion(new T.Quaternion());
      pressBack(T, perf, collar, HUMAN.collar - 17, 15);
      arm.quaternion.copy(arm.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(held)).normalize();
      arm.updateMatrixWorld(true);
    }
    pressBack(T, perf, l.end, HUMAN.wrist - 30, 20);
    unwind(T, perf, l.end, HUMAN.palm - 30);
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
  const top = part.find(i => /head|голов/i.test(perf.names[i])) ?? part.at(-1), chain = [];
  for (let i = top; i >= 0 && part.includes(i); i = perf.parentOf[i]) chain.unshift(i);
  return chain;
}

export function headAngles(T, perf, chain) {
  const chest = perf.parentOf[chain[0]], top = chain.at(-1);
  const turn = perf.turnOf(top);
  if (chest >= 0) turn.premultiply(perf.turnOf(chest).invert());
  const up = new T.Vector3(0, 1, 0);
  const yaw = 2 * Math.atan2(Math.abs(turn.y), Math.abs(turn.w)) * DEG;
  const bow = up.angleTo(up.clone().applyQuaternion(turn)) * DEG;
  const local = Math.max(...chain.map(i => perf.bones[i].quaternion.angleTo(perf.rest[i].q) * DEG));
  return { yaw, bow, local };
}

/** What is out of measure in the pose the figure is in: [{ part, bone, value, limit, text }]. */
export function posture(T, perf) {
  const out = [], { rig } = perf, add = (part, i, value, limit, text) => { if (value > limit) out.push({ part, bone: perf.names[i], value, limit, text }); };
  const human = isHuman(perf);
  for (const [id, l] of Object.entries(rig.limbs)) {
    if (!['arm', 'leg'].includes(l.kind)) continue;
    const side = l.side === 'L' ? 'Лев' : 'Прав', leg = l.kind === 'leg', { angle, back } = bendOf(T, perf, l);
    const joint = leg ? (l.side === 'L' ? 'Левое колено' : 'Правое колено') : `${side}ый локоть`;
    // The arm turns in its shoulder, so only a bend clearly against the joint is called wrong; a part of it that goes aside is not back.
    const against = back > (leg ? 100 : 125) ? -angle * Math.cos(back / DEG) : 0;
    add(id, l.lower, against, HUMAN.back, `${joint} согнут${leg ? 'о' : ''} в обратную сторону на ${Math.round(against)}°`);
    if (!human) continue;
    add(id, l.lower, angle, leg ? HUMAN.knee : HUMAN.elbow, `${joint} сложен${leg ? 'о' : ''} на ${Math.round(angle)}°, обычно до ${(leg ? HUMAN.knee : HUMAN.elbow) - 10}°`);
    if (leg) {
      // The local angle to bind is independent of the order of the toe and helper bones.
      const ankle = perf.rest[l.end].q.angleTo(perf.bones[l.end].quaternion) * DEG;
      add(id, l.end, ankle, HUMAN.ankle, `${side}ая стопа отклонена от нейтрального положения на ${Math.round(ankle)}°, предел ${HUMAN.ankle}°`);
      continue;
    }
    const wrist = swingOf(T, perf, l.end), turn = Math.abs(twistOf(T, perf, l.end));
    add(id, l.end, wrist, HUMAN.wrist, `${side}ая кисть согнута на ${Math.round(wrist)}°, обычно до 80°`);
    add(id, l.end, turn, HUMAN.palm, `${side}ая кисть скручена в запястье на ${Math.round(turn)}°, обычно до 90° вместе с предплечьем`);
    const collar = collarOf(perf, l);
    if (collar >= 0) {
      const v = swingOf(T, perf, collar);
      add(id, collar, v, HUMAN.collar, `${side}ое плечо вздёрнуто: ключица повёрнута на ${Math.round(v)}°, обычно до 30°`);
    }
  }
  if (human) {
    const head = neckChain(perf);
    if (head.length) {
      const { yaw, bow, local } = headAngles(T, perf, head);
      add('head', head[0], yaw, HUMAN.neck, `Голова повёрнута на ${Math.round(yaw)}° от плеч, обычно до 80°`);
      add('head', head[0], bow, HUMAN.nod, `Голова отклонена на ${Math.round(bow)}° от оси плеч, обычно до 75°${bow > 135 ? ': висит вверх ногами' : ''}`);
      if (yaw <= HUMAN.neck && bow <= HUMAN.nod) add('head', head[0], local, HUMAN.neck, `Часть шеи повёрнута на ${Math.round(local)}° относительно соседней кости`);
    }
  }
  return out;
}

/** The same over a clip, frames in a row are one mark. */
export function postureMarks(rows, fps) {
  const open = new Map(), out = [];
  rows.forEach((list, f) => {
    const here = new Set();
    list.forEach(p => {
      const key = `${p.part}:${p.bone}:${p.text.replace(/\d+/g, '#')}`;
      here.add(key);
      const m = open.get(key);
      if (!m) open.set(key, { ...p, kind: 'limit', unit: '°', from: f / fps, to: f / fps, when: f / fps }); else { m.to = f / fps; if (p.value > m.value) Object.assign(m, { value: p.value, text: p.text, when: f / fps }); }
    });
    for (const [key, m] of open) if (!here.has(key)) { out.push(m); open.delete(key); }
  });
  out.push(...open.values());
  return out.filter(m => m.to - m.from > 1.5 / fps);
}
