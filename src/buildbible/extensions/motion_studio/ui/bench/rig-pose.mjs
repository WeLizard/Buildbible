import { applyArpBody } from './rig-pose-arp.mjs';
import { rigPoseProfile } from './rig-pose-profile.mjs';

const UNPINNED = { position: false, orientation: false };
const fail = reason => ({ ok: false, reason });
const coords = (v, n) => Array.isArray(v) && v.length === n && v.every(x => Number.isFinite(x) && Math.abs(x) <= Number.MAX_SAFE_INTEGER);
const quaternion = v => coords(v, 4) && Math.hypot(...v) > 1e-8;
const copy = value => structuredClone(value);
const record = x => x && typeof x === 'object' && !Array.isArray(x);

function restBones(perf) {
  perf.bones.forEach((b, i) => {
    b.position.copy(perf.rest[i].p);
    b.quaternion.copy(perf.rest[i].q);
    b.scale.copy(perf.rest[i].s);
  });
  perf.root.updateMatrixWorld(true);
}

// Pick surface samples from the parts of this mesh that this morph actually
// moves. This also skips the zero targets that exporters duplicate over every
// material. The samples are read with the ordinary glTF skin evaluator.
function morphPoints(T, shapes) {
  const delta = new T.Vector3(), base = new T.Vector3(), samples = [];
  let peak = 0;
  for (const shape of shapes) {
    const { mesh, index } = shape, own = mesh.geometry?.morphAttributes.position?.[index];
    const pos = mesh.geometry?.attributes.position;
    if (!own || !pos) continue;
    const weights = new Float32Array(own.count);
    for (let i = 0; i < own.count; ++i) {
      delta.fromBufferAttribute(own, i);
      if (!mesh.geometry.morphTargetsRelative) delta.sub(base.fromBufferAttribute(pos, i));
      peak = Math.max(peak, weights[i] = delta.length());
    }
    samples.push({ shape, weights });
  }
  if (peak < 1e-8) return [];
  return samples.flatMap(({ shape, weights }) => {
    const active = [];
    for (let i = 0; i < weights.length; ++i) if (weights[i] >= peak / 2) active.push(i);
    const stride = Math.max(1, Math.ceil(active.length / 16));
    return active.length ? [{ shape, indices: active.filter((_, i) => i % stride === 0) }] : [];
  });
}

/** An independent, repeatable pose of a Performer. World targets are Three's
 *  scene coordinates. The state contains inputs, not baked vertex edits. */
export function createRigPose(T, perf, provenance = {}) {
  restBones(perf);
  const { profile, controls, arp, gripSides, hands, forward } = rigPoseProfile(T, perf, provenance);
  const limbs = [...controls.values()].filter(c => c.mode === 'ik');
  const face = new Map(profile.face.filter(c => c.mode === 'morph').map(c => [c.id, c]));
  const shapes = new Map(), back = [], ahead = [];
  const fresh = () => ({ version: 1, fingerprint: profile.fingerprint, calibration: profile.calibration,
    hips: null, fk: {}, targets: {}, morphs: {}, grips: [] });
  let state = fresh(), edit = null, dragBasis = new Map();
  let calibrated = profile.calibrationSource === 'asset';
  const vector = v => new T.Vector3().fromArray(v), rotation = v => new T.Quaternion().fromArray(v).normalize();
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3());
  const turn = i => perf.bones[i].getWorldQuaternion(new T.Quaternion());
  const delta = i => i < 0 ? new T.Quaternion() : turn(i).multiply(perf.restTurn[i].clone().invert());
  const targetOf = c => Object.hasOwn(state.targets, c.id) ? state.targets[c.id] : null;
  const faceValue = c => Object.hasOwn(state.morphs, c.id) ? state.morphs[c.id] : c.rest;

  function setWorld(i, q, p = null) {
    const b = perf.bones[i];
    if (p) b.position.copy(b.parent.worldToLocal(p));
    if (q) b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(q)).normalize();
    b.updateMatrixWorld(true);
  }
  function follow(i, source, move = delta(source), displace = move) {
    const q = move.clone().multiply(perf.restTurn[i]);
    const p = perf.restWorld[i].clone().sub(perf.restWorld[source]).applyQuaternion(displace).add(at(source));
    setWorld(i, q, p);
  }
  function applyFK(entries) {
    for (const [i, q] of entries) {
      perf.bones[i].quaternion.copy(rotation(q));
      perf.bones[i].updateMatrixWorld(true);
    }
  }
  function apply() {
    restBones(perf);
    const hips = controls.get('hips');
    if (hips && state.hips) setWorld(hips.bone, null, vector(state.hips));
    const digits = [], turns = new Map();
    for (const [id, q] of Object.entries(state.fk)) {
      const channel = controls.get(id);
      if (channel.kind === 'finger') digits.push([channel.bone, q]);
      else turns.set(channel.bone, q);
    }
    if (arp) {
      // The independent head branch is attached to the cervical branch in
      // the native rig. Carry it before applying the user's head rotation.
      const neckTurn = turns.get(arp.neck);
      if (neckTurn) applyFK([[arp.neck, neckTurn]]);
      follow(arp.headBase, arp.neck);
    }
    applyFK(turns);

    for (const c of limbs) {
      const t = targetOf(c);
      if (!t) continue;
      const q = t.rotation ? rotation(t.rotation) : null;
      if (t.position && at(c.bone).distanceToSquared(vector(t.position)) > 1e-14) perf.solveLimb(c.l, vector(t.position), q);
      else if (q) setWorld(c.bone, q);
      if (c.control !== c.bone) {
        // Move the original control too. Its rest-frame orientation can be
        // different from the driven foot, so keep the exported offset.
        const offset = delta(c.bone);
        const anchor = (t.position ? vector(t.position) : at(c.bone)).add(
          perf.restWorld[c.control].clone().sub(perf.restWorld[c.bone]).applyQuaternion(offset));
        const controlTurn = q ? q.clone().multiply(perf.restTurn[c.bone].clone().invert()) : offset;
        setWorld(c.control, controlTurn.multiply(perf.restTurn[c.control]), anchor);
      }
    }
    for (const side of state.grips) hands.bendFingers(side, 55, 0);
    applyFK(digits);
    if (arp) applyArpBody(T, perf, arp, { at, delta, follow }, calibrated);

    // Reset every weight, including drivers and in-between shapes, before
    // setting inputs. Performer owns corrective and calibrated helper order.
    for (const [name, list] of perf.shapes) {
      const posed = Object.hasOwn(state.morphs, name);
      for (const s of list) {
        delete s.asked;
        s.mesh.morphTargetInfluences[s.index] = posed ? state.morphs[name] : s.rest;
      }
    }
    perf.settle();
    perf.root.updateMatrixWorld(true);
  }

  function faceHandle(c) {
    if (!c.drag) return null;
    if (!shapes.has(c.id)) shapes.set(c.id, morphPoints(T, perf.shapes.get(c.id)));
    const p = new T.Vector3(), d = new T.Vector3(), sample = new T.Vector3();
    let count = 0;
    for (const { shape: { mesh, index }, indices } of shapes.get(c.id)) {
      const original = mesh.morphTargetInfluences[index];
      const here = indices.map(i => mesh.getVertexPosition(i, new T.Vector3()).applyMatrix4(mesh.matrixWorld));
      try {
        mesh.morphTargetInfluences[index] = original + 1;
        indices.forEach((i, k) => {
          p.add(here[k]);
          d.add(mesh.getVertexPosition(i, sample).applyMatrix4(mesh.matrixWorld).sub(here[k]));
        });
      } finally {
        mesh.morphTargetInfluences[index] = original;
      }
      count += indices.length;
    }
    if (!count || d.lengthSq() < 1e-12) return null;
    return { position: p.divideScalar(count), direction: d.divideScalar(count), value: faceValue(c) };
  }
  function residual(c) {
    const t = targetOf(c), p = t?.position, q = t?.rotation;
    const position = p ? at(c.bone).distanceTo(vector(p)) : 0;
    const orientation = q ? turn(c.bone).angleTo(rotation(q)) : 0;
    const tolerance = c.limits ? c.limits.lengths.reduce((a, b) => a + b) * 0.001 : 1e-6;
    return { position, orientation, reached: position <= tolerance && orientation <= 1e-3 };
  }
  function handles() {
    const jointHandles = [...controls.values()].map(({ l, ...c }) => {
      const t = targetOf(c), actualPosition = at(c.bone).toArray(), actualRotation = turn(c.bone).toArray();
      const targetPosition = t?.position?.slice() ?? null, targetRotation = t?.rotation?.slice() ?? null;
      return { ...c, position: targetPosition ?? actualPosition, rotation: targetRotation ?? actualRotation,
        targetPosition, targetRotation,
        actualPosition, actualRotation, pin: { ...(t?.pin ?? UNPINNED) }, residual: residual(c) };
    });
    return [...jointHandles, ...[...face.values()].flatMap(c => {
      const h = faceHandle(c);
      if (!h) return [];
      const position = h.position.toArray(), q = c.bone >= 0 ? turn(c.bone).toArray() : [0, 0, 0, 1];
      return [{ ...c, position, actualPosition: position, rotation: q, actualRotation: q, direction: h.direction.toArray(),
        value: h.value, pin: { ...UNPINNED }, residual: { position: 0, orientation: 0, reached: true } }];
    })];
  }

  function remember(before) {
    if (JSON.stringify(before) === JSON.stringify(state)) return;
    back.push(before);
    if (back.length > 50) back.shift();
    ahead.length = 0;
  }
  function change(operation, control = null) {
    const before = edit ? null : copy(state);
    operation();
    apply();
    if (before) remember(before);
    return { ok: true, ...(control ? { residual: residual(control) } : {}) };
  }
  function capture(c) {
    return targetOf(c) ?? { position: null, rotation: null, pin: { ...UNPINNED } };
  }
  function moveHips(c, p) {
    const shift = vector(p).sub(at(c.bone));
    for (const t of Object.values(state.targets)) if (t.position && !t.pin.position) t.position = vector(t.position).add(shift).toArray();
    state.hips = [...p];
  }
  function morph(id, value) {
    const c = face.get(id);
    if (!c || !Number.isFinite(value)) return fail('Некорректный канал или вес морфа');
    const input = T.MathUtils.clamp(value, c.min, c.max);
    return change(() => { state.morphs[id] = input; });
  }
  function move(id, p) {
    if (!coords(p, 3)) return fail('Некорректные координаты цели');
    if (face.has(id)) {
      const c = face.get(id), basis = dragBasis.get(id) || faceHandle(c);
      if (!basis) return fail('У морфа нет ручки на поверхности');
      if (edit) dragBasis.set(id, basis);
      const value = basis.value + vector(p).sub(basis.position).dot(basis.direction) / basis.direction.lengthSq();
      return morph(id, value);
    }
    const c = controls.get(id);
    if (!c || c.mode === 'fk') return fail('Эту ручку можно поворачивать');
    if (c.mode === 'translate') return change(() => moveHips(c, p));
    const t = capture(c);
    if (t.pin.position) return fail('Положение закреплено');
    return change(() => { state.targets[id] = { ...t, position: [...p] }; }, c);
  }
  function rotate(id, q) {
    const c = controls.get(id);
    if (!c || c.mode === 'translate' || !quaternion(q)) return fail('Некорректный поворот ручки');
    if (c.mode === 'ik') {
      const t = capture(c);
      if (t.pin.orientation) return fail('Поворот закреплён');
      return change(() => { state.targets[id] = { ...t, rotation: rotation(q).toArray() }; }, c);
    }
    const parent = perf.bones[c.bone].parent.getWorldQuaternion(new T.Quaternion());
    return setFK(c, parent.invert().multiply(rotation(q)));
  }
  function localRotation(id) {
    const c = controls.get(id);
    if (c?.mode !== 'fk') return null;
    return perf.rest[c.bone].q.clone().invert().multiply(perf.bones[c.bone].quaternion).toArray();
  }
  function rotateLocal(id, q) {
    const c = controls.get(id);
    if (c?.mode !== 'fk' || !quaternion(q)) return fail('Некорректный локальный поворот FK');
    return setFK(c, perf.rest[c.bone].q.clone().multiply(rotation(q)));
  }
  function setFK(c, q) {
    const limb = controls.get(c.limb), t = limb && targetOf(limb);
    if (t?.pin.position || t?.pin.orientation) return fail('Сними закрепления цепи перед поворотом FK');
    return change(() => {
      if (t) {
        // Switching to FK starts from the actual evaluated pose, even with an
        // unreachable IK target. Preserve all three local joint rotations.
        limb.indices.forEach(i => { state.fk[`fk:${perf.names[i]}`] = perf.bones[i].quaternion.toArray(); });
        delete state.targets[limb.id];
      }
      state.fk[c.id] = q.toArray();
    });
  }
  function pin(id, flags) {
    const c = controls.get(id);
    if (!c?.pin || !record(flags) || ['position', 'orientation'].some(k => flags[k] !== undefined && typeof flags[k] !== 'boolean')) return fail('Некорректный контакт');
    const t = capture(c), position = flags.position ?? t.pin.position, orientation = flags.orientation ?? t.pin.orientation;
    return change(() => {
      // Lock the attained point, rather than a goal the pose cannot reach.
      if (position && !t.pin.position) t.position = at(c.bone).toArray();
      if (orientation && !t.pin.orientation) t.rotation = turn(c.bone).toArray();
      state.targets[id] = { ...t, pin: { position, orientation } };
    }, c);
  }
  function lockAt(c) {
    const t = capture(c);
    state.targets[c.id] = { position: t.pin.position ? t.position : at(c.bone).toArray(),
      rotation: t.pin.orientation ? t.rotation : turn(c.bone).toArray(), pin: { position: true, orientation: true } };
  }
  const aimed = (c, p) => {
    state.targets[c.id] = { position: p.toArray(), rotation: turn(c.bone).toArray(), pin: { ...UNPINNED } };
  };
  const locked = c => {
    const t = targetOf(c);
    return t?.pin.position || t?.pin.orientation;
  };
  function legPreset(id, left, right) {
    if (id.startsWith('step')) {
      const step = id === 'stepL' ? left : right;
      lockAt(step === left ? right : left);
      const [thigh, shin] = step.limits.lengths;
      const p = at(step.l.upper).addScaledVector(forward, thigh).add(new T.Vector3(0, -shin / 3, 0));
      aimed(step, p);
      return;
    }
    const along = id === 'split' ? perf.restWorld[left.bone].clone().sub(perf.restWorld[right.bone]).setY(0).normalize() : forward;
    let vertical = 0;
    if (id === 'long-split') {
      const hip = controls.get('hips');
      vertical = ([left, right].reduce((d, c) => d + perf.restWorld[c.bone].y - at(c.l.upper).y, 0)) / 2;
      moveHips(hip, at(hip.bone).add(new T.Vector3(0, vertical, 0)).toArray());
    }
    for (const [sign, c] of [[1, left], [-1, right]]) {
      const origin = at(c.l.upper).add(new T.Vector3(0, vertical, 0));
      const dy = id === 'long-split' ? perf.restWorld[c.bone].y - origin.y : 0;
      const reach = 0.9995 * (c.limits.lengths[0] + c.limits.lengths[1]);
      aimed(c, origin.addScaledVector(along, sign * Math.sqrt(Math.max(0, reach * reach - dy * dy))).add(new T.Vector3(0, dy, 0)));
    }
  }
  function preset(id) {
    if (!profile.presets.some(p => p.id === id)) return fail('Пресет неприменим к этому ригу');
    if (id === 'rest') return change(() => { state = fresh(); });
    if (id.startsWith('grip')) return change(() => {
      const side = id.at(-1);
      for (const c of controls.values()) if (c.kind === 'finger' && c.side === side) delete state.fk[c.id];
      state.grips = [...new Set([...state.grips, side])];
    });
    const left = controls.get('legL'), right = controls.get('legR');
    const legs = id.startsWith('step') ? [id === 'stepL' ? left : right] : id.endsWith('split') ? [left, right] : [];
    if (legs.some(locked)) return fail('Сними закрепление с ноги, которую нужно поднять');
    if (legs.length) return change(() => legPreset(id, left, right));
    return change(() => {
      const support = limbs.filter(c => c.stands);
      for (const c of support) lockAt(c);
      if (id === 'squat') {
        const hip = controls.get('hips');
        const step = Math.min(...support.map(c => c.limits.lengths[0])) / 2;
        moveHips(hip, at(hip.bone).add(new T.Vector3(0, -step, 0)).toArray());
      }
    });
  }

  function restore(value) {
    if (!record(value) || value.version !== 1 || value.fingerprint !== profile.fingerprint ||
      (value.calibration ?? null) !== profile.calibration) return fail('Снимок относится к другой схеме рига или калибровке');
    const { hips, fk, targets, morphs, grips = [] } = value;
    if (!(hips === null || (controls.has('hips') && coords(hips, 3))) || ![fk, targets, morphs].every(record)) return fail('Некорректные данные позы');
    if (!Array.isArray(grips) || new Set(grips).size !== grips.length || grips.some(s => !gripSides.includes(s))) return fail('Несовместимый хват');
    for (const [id, q] of Object.entries(fk)) if (controls.get(id)?.mode !== 'fk' || !quaternion(q)) return fail('Несовместимый поворот FK');
    for (const [id, t] of Object.entries(targets)) {
      if (!controls.get(id)?.pin || !record(t) || !record(t.pin) || typeof t.pin.position !== 'boolean' || typeof t.pin.orientation !== 'boolean' ||
        !(coords(t.position, 3) || (!t.pin.position && t.position === null)) || !(quaternion(t.rotation) || (!t.pin.orientation && t.rotation === null))) return fail('Несовместимая цель или закрепление');
    }
    for (const [id, w] of Object.entries(morphs)) {
      const c = face.get(id);
      if (!c || !Number.isFinite(w) || w < c.min || w > c.max) return fail('Несовместимый морф');
    }
    return change(() => {
      calibrated = Boolean(profile.calibration);
      state = { ...fresh(), hips: copy(hips), fk: copy(fk), morphs: copy(morphs), grips: grips.slice(), targets: Object.fromEntries(Object.entries(targets).map(([id, t]) => [id, {
        position: copy(t.position), rotation: copy(t.rotation), pin: { position: t.pin.position, orientation: t.pin.orientation },
      }])) };
    });
  }

  function replay(source, destination) {
    if (edit || !source.length) return fail('Нет сохранённого шага');
    destination.push(state);
    state = source.pop();
    apply();
    return { ok: true };
  }
  apply();
  return { profile, handles, apply, move, rotate, localRotation, rotateLocal, pin, morph, preset, restore, reset: () => preset('rest'),
    snapshot: () => copy(calibrated ? state : { ...state, calibration: null }),
    get canUndo() { return back.length > 0; }, get canRedo() { return ahead.length > 0; },
    undo: () => replay(back, ahead), redo: () => replay(ahead, back),
    begin: () => { edit ??= copy(state); }, end: () => { if (edit) remember(edit); edit = null; dragBasis = new Map(); } };
}
