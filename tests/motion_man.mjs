// The figure of the workshop for the tests of movement: a movement is laid on him by numbers, so what the bench has to
// find is known. `man` turns his bones, `walker` makes him walk or run with his feet where the floor holds them.
import { readFileSync } from 'node:fs';
class NoPicture extends EventTarget { style = {}; width = 1; height = 1; set src(url) { this.url = url; queueMicrotask(() => this.dispatchEvent(new Event('load'))); } get src() { return this.url; } }
globalThis.document ??= { createElementNS: () => new NoPicture() };
globalThis.self ??= globalThis;
globalThis.window ??= globalThis;
globalThis.ProgressEvent ??= class { constructor(type, more) { Object.assign(this, { type }, more); } };
const { THREE: T, loadModel } = await import('../src/buildbible/web/viewer3d.js');
const { Performer } = await import('../src/buildbible/extensions/motion_studio/ui/bench/performer.mjs');
const { lay } = await import('../src/buildbible/extensions/motion_studio/ui/bench/take.mjs');

export { T };
export const FPS = 30, G = 9.81;
const made = who => readFileSync(new URL(`../src/buildbible/extensions/motion_studio/ui/figures/${who}.glb`, import.meta.url)).toString('base64');

/** `tiptoe` — degrees his heels are up at rest, the toes flat on the floor: so stands a model made for high heels. `hang` — the toes go down with the
 *  foot, as of a figure that hangs; `one` — only his left heel is up, over a bent knee. `who` — another figure of the workshop. */
export async function figure({ tiptoe = 0, hang = false, one = false, who = 'man' } = {}) {
  const { root } = await loadModel(`data:application/octet-stream;base64,${made(who)}`, '.glb', () => 'data:,');
  if (!tiptoe) return new Performer(T, root);
  const flat = new Performer(T, root), { legL, legR } = flat.rig.limbs;
  const up = l => new T.Quaternion().setFromAxisAngle(new T.Vector3(0, 1, 0).cross(flat.restWorld[l.toe].clone().sub(flat.restWorld[l.end]).setY(0)).normalize(), tiptoe * Math.PI / 180);  // each foot round its own side
  const put = (i, q) => { const b = flat.bones[i]; b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(q)); b.updateMatrixWorld(true); };
  const rise = l => { put(l.end, up(l).multiply(flat.restTurn[l.end])); if (!hang) put(l.toe, flat.restTurn[l.toe]); };
  for (const l of one ? [legL] : [legL, legR]) rise(l);
  const risen = flat.restWorld[legL.toe].y - flat.bones[legL.toe].getWorldPosition(new T.Vector3()).y, hips = flat.bones[flat.rig.hips];
  if (one) { flat.solveLimb(legL, flat.restWorld[legL.end].clone().setY(flat.restWorld[legL.end].y + risen)); rise(legL); }
  else hips.position.copy(hips.parent.worldToLocal(flat.restWorld[flat.rig.hips].clone().setY(flat.restWorld[flat.rig.hips].y + risen)));
  root.updateMatrixWorld(true);
  // the skin stands so too, and this is the rest of the new figure
  root.traverse(m => {
    if (!m.isSkinnedMesh) return;
    const at = m.geometry.getAttribute('position'), v = new T.Vector3(), all = Array.from({ length: at.count }, (_, k) => m.worldToLocal(m.localToWorld(m.getVertexPosition(k, v))).toArray());
    all.forEach((p, k) => at.setXYZ(k, ...p));
    m.skeleton.calculateInverses(); m.bind(m.skeleton, m.matrixWorld);
  });
  return new Performer(T, root);
}

/** The man with pieces on his left arm: `where` — [name, 'upper' | 'lower', place along it, what it hangs on, how far off the line it lies]. The skin of the
 *  bone is dealt among them by place. `limb` — another limb; `far` — the bone itself holds the skin at its far end; `on` — { upper | lower: the piece the next joint hangs on }. */
export async function pieced(where, { limb = 'armL', far = false, on: hung = {} } = {}) {
  const { root, rig, bones } = await figure(), l = rig.limbs[limb], own = [], at = i => bones[i].getWorldPosition(new T.Vector3());
  root.updateMatrixWorld(true);
  for (const [name, what, s, on, off = 0] of where) {
    const [a, b] = what === 'upper' ? [l.upper, l.lower] : [l.lower, l.end], over = on === 'beside' ? bones[a].parent : on === 'above' ? bones[l.upper] : on ? own.find(x => x.name === on) : bones[a], bone = new T.Bone(), side = at(b).sub(at(a)).cross(new T.Vector3(1, 1, 1)).normalize();
    bone.name = name; over.add(bone); bone.position.copy(over.worldToLocal(at(a).lerp(at(b), s).addScaledVector(side, off))); bone.updateMatrixWorld(true); own.push(Object.assign(bone, { place: [a, b, s] }));
  }
  for (const [what, name] of Object.entries(hung)) own.find(x => x.name === name).attach(bones[what === 'upper' ? l.lower : l.end]);
  const mesh = []; root.traverse(o => { if (o.isSkinnedMesh) mesh.push(o); });
  for (const m of mesh) {
    const all = [...m.skeleton.bones, ...own], { skinIndex: J, skinWeight: W } = m.geometry.attributes, joints = new Uint16Array(4 * J.count), weights = new Float32Array(4 * J.count);
    for (let k = 0; k < J.count; k += 1) for (let c = 0; c < 4; c += 1) { joints[4 * k + c] = J.getComponent(k, c); weights[4 * k + c] = W.getComponent(k, c); }
    for (const from of [l.upper, l.lower]) {
      const mine = m.skeleton.bones.indexOf(bones[from]), list = [[mine, far ? 1 : 0], ...own.filter(b => b.place[0] === from).map(b => [all.indexOf(b), b.place[2]])].sort((x, y) => x[1] - y[1]), a = at(from), line = at(from === l.upper ? l.lower : l.end).sub(a);
      if (mine < 0 || list.length < 2) continue;
      for (let k = 0; k < J.count; k += 1) {
        const slots = [0, 1, 2, 3].map(c => 4 * k + c), held = slots.find(c => joints[c] === mine && weights[c] > 0), free = slots.find(c => !(weights[c] > 0));
        if (held === undefined) continue;
        const s = Math.min(list.at(-1)[1], Math.max(list[0][1], m.getVertexPosition(k, new T.Vector3()).applyMatrix4(m.matrixWorld).sub(a).dot(line) / line.lengthSq())), n = Math.max(1, list.findIndex(x => x[1] >= s)), part = (s - list[n - 1][1]) / (list[n][1] - list[n - 1][1]), w = weights[held];
        if (free === undefined) { joints[held] = list[part > 0.5 ? n : n - 1][0]; continue; }
        joints[held] = list[n - 1][0]; weights[held] = w * (1 - part); joints[free] = list[n][0]; weights[free] = w * part;
      }
    }
    Object.assign(m.geometry.attributes, { skinIndex: new T.BufferAttribute(joints, 4), skinWeight: new T.BufferAttribute(weights, 4) });
    m.bind(new T.Skeleton(all, [...m.skeleton.boneInverses, ...own.map(b => b.matrixWorld.clone().invert().multiply(bones[b.place[0]].matrixWorld).multiply(m.skeleton.boneInverses[m.skeleton.bones.indexOf(bones[b.place[0]])]))]), m.bindMatrix);
  }
  return new Performer(T, root);
}

/** The clip on its figure, as the bench opens it. */
export function laid(perf, long, tracks) {
  const file = { key: 'man', place: 'file', path: 'man.glb', name: 'man.glb', stamp: '', root: perf.root, clips: [] }, it = { file, perf };
  lay(T, it, file, new T.AnimationClip('move', long, tracks));
  return it;
}

/** The man with a movement on him. `hips(t)` — how far his hips go, metres in the world; `turns` — { bone: t => radians around the axis that goes to his left, + bends him forward }. */
export async function man(long, hips = () => [0, 0, 0], turns = {}) {
  const perf = await figure(), n = Math.round(long * FPS), times = Array.from({ length: n + 1 }, (_, f) => f / FPS);
  const h = perf.rig.hips, up = perf.bones[h].parent, name = i => perf.bones[i].name, tracks = [];
  const place = t => up.worldToLocal(perf.restWorld[h].clone().add(new T.Vector3(...hips(t)))).toArray();
  tracks.push(new T.VectorKeyframeTrack(`${name(h)}.position`, times, times.flatMap(place)));
  perf.bones.forEach((b, i) => {
    const turn = Object.entries(turns).find(([k]) => perf.names[i].replace(':', '') === `mixamorig${k}`)?.[1], rest = perf.rest[i].q;
    tracks.push(new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, times.flatMap(t => (turn ? rest.clone().multiply(new T.Quaternion().setFromAxisAngle(new T.Vector3(1, 0, 0).applyQuaternion(perf.restTurn[i].clone().invert()), turn(t))) : rest).toArray())));
  });
  return laid(perf, n / FPS, tracks);
}

const wave = x => x * x * (3 - 2 * x);
/**
 * A walk or a run by numbers. `speed` metres a second, `cycle` seconds for two steps, `on` — the share of it a foot stands, `steps`
 * — how many cycles the clip lasts, `inPlace` — the floor goes back under him. How he bears himself, in degrees, + to his
 * left and ahead, each a number or t => number: `tilt` of the pelvis, `list` and `ahead` of the trunk, `nod` of the head, `chin` — how far it looks up.
 * `over` — metres his weight goes aside of his way, `hang` — metres all of him is over the floor (both a number or t => number), `low` — how far his
 * hips are let down, `bob` — how high the steps throw him up, `arms` — how his arms swing: −1 against the legs, 1 with them;
 * `stands(k)` — the share the foot k (0 the left one) stands when they differ.
 */
export async function walker({ speed = 1.3, cycle = 32 / FPS, on = 0.62, steps = 4, inPlace = false, tilt = 0, list = 0, ahead = 2, nod = 0, chin = 0, over = 0, hang = 0, low = 0.035, bob = 0.012, lift = 0.09, arms = -1, stands = () => on } = {}) {
  const perf = await figure(), long = cycle * steps, n = Math.round(long * FPS), times = Array.from({ length: n + 1 }, (_, f) => f / FPS), of = v => (typeof v === 'function' ? v : () => v), rad = d => d * Math.PI / 180;
  const { legL, legR, armL, armR } = perf.rig.limbs, hips = perf.bones[perf.rig.hips], front = perf.front.clone(), up = new T.Vector3(0, 1, 0), left = up.clone().cross(front), about = (axis, a) => new T.Quaternion().setFromAxisAngle(axis, a);
  const turned = (i, q) => { const b = perf.bones[i]; b.quaternion.copy(b.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(q)); b.updateMatrixWorld(true); };
  const spine = perf.bones.findIndex((_, i) => /Spine$/.test(perf.names[i])), neck = perf.bones.findIndex((_, i) => /Neck$/.test(perf.names[i])), head = perf.bones.findIndex((_, i) => /Head$/.test(perf.names[i]));
  const rows = perf.bones.map(() => []), place = [];
  for (const t of times) {
    perf.bones.forEach((b, i) => { b.position.copy(perf.rest[i].p); b.quaternion.copy(perf.rest[i].q); });
    perf.root.updateMatrixWorld(true);
    const way = speed * t, phase = k => ((t / cycle + k / 2) % 1 + 1) % 1, went = inPlace ? 0 : way;
    const y = -of(low)(t) + bob * Math.cos(4 * Math.PI * (t / cycle - on / 2)) * (on > 0.5 ? 1 : -1) + of(hang)(t);
    hips.position.copy(hips.parent.worldToLocal(perf.restWorld[perf.rig.hips].clone().addScaledVector(front, went).addScaledVector(up, y).addScaledVector(left, of(over)(t))));
    hips.updateMatrixWorld(true);
    turned(perf.rig.hips, about(front, rad(of(tilt)(t))).multiply(perf.restTurn[perf.rig.hips]));
    const lean = about(front, rad(-of(list)(t))).multiply(about(left, rad(of(ahead)(t))));
    turned(spine, lean.clone().multiply(perf.restTurn[spine]));
    turned(neck, perf.restTurn[neck]);
    turned(head, about(front, rad(of(nod)(t))).multiply(about(left, rad(-of(chin)(t)))).multiply(perf.restTurn[head]));
    [legL, legR].forEach((l, k) => {
      const p = phase(k), share = stands(k), stride = speed * cycle, down = p < share, q = down ? 0 : (p - share) / (1 - share);
      // the foot from the middle of its stand: still on the floor, or carried over to the next stand
      const z = down ? (share / 2 - p) * stride : -share / 2 * stride + share * stride * wave(q);
      const at = perf.restWorld[l.end].clone().addScaledVector(front, went + z).addScaledVector(up, of(hang)(t) + (down ? 0 : lift * Math.sin(Math.PI * q)));
      // an ankle goes only so far, and less without weight on it: where the shin leans over the foot more, the heel comes up and the foot rolls over its toes
      const bends = rad(50 - 16 * Math.min(1, lift * Math.sin(Math.PI * q) / 0.16));
      const toe = perf.restWorld[l.toe].clone().sub(perf.restWorld[l.end]);
      for (let roll = 0, n = 0; n < 8; n += 1) {
        const turn = about(left, roll);
        perf.solveLimb(l, at.clone().add(toe).sub(toe.clone().applyQuaternion(turn)), turn.clone().multiply(perf.restTurn[l.end]));
        const up = perf.bones[l.lower].getWorldPosition(new T.Vector3()).sub(perf.bones[l.end].getWorldPosition(new T.Vector3())), next = Math.max(0, Math.atan2(up.dot(front), up.y) - bends);
        if (Math.abs(next - roll) < 1e-4) break;
        roll = next;
      }
      const a = [armL, armR][k], swing = 0.42 * Math.cos(2 * Math.PI * (p - share / 2 + 0.25)) * -arms, drop = new T.Quaternion().setFromUnitVectors(perf.restWorld[a.end].clone().sub(perf.restWorld[a.upper]).normalize(), up.clone().negate().addScaledVector(left, k ? -0.3 : 0.3).normalize());
      turned(a.upper, about(left, swing).multiply(drop).multiply(perf.restTurn[a.upper]));
    });
    perf.bones.forEach((b, i) => rows[i].push(...b.quaternion.toArray()));
    place.push(...hips.position.toArray());
  }
  const tracks = [new T.VectorKeyframeTrack(`${hips.name}.position`, times, place), ...perf.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, rows[i]))];
  return laid(perf, n / FPS, tracks);
}

/** Several walks one after another as one movement: each begins where the one before it came to. */
export async function onAndOn(...ways) {
  const perf = await figure(), hips = perf.bones[perf.rig.hips], parts = [], rows = perf.bones.map(() => []), place = [], times = [];
  for (const how of ways) parts.push((await walker(how)).sources.base.clip);
  let went = new T.Vector3(), from = 0;
  for (const clip of parts) {
    const at = clip.tracks.find(t => t.name.endsWith('.position')), first = new T.Vector3().fromArray(at.values), last = new T.Vector3().fromArray(at.values, at.values.length - 3), n = at.times.length;
    for (let f = 0; f < n - 1; f += 1) { times.push(from + at.times[f]); place.push(...new T.Vector3().fromArray(at.values, f * 3).add(went).toArray()); perf.bones.forEach((b, i) => rows[i].push(...clip.tracks.find(t => t.name === `${b.name}.quaternion`).values.slice(f * 4, f * 4 + 4))); }
    went = went.clone().add(last).sub(first).setY(0); from += at.times[n - 1];
  }
  return laid(perf, times.at(-1), [new T.VectorKeyframeTrack(`${hips.name}.position`, times, place), ...perf.bones.map((b, i) => new T.QuaternionKeyframeTrack(`${b.name}.quaternion`, times, rows[i]))]);
}

/** How far the feet of two assemblies are apart at the worst, metres, `lift` — how high the second ones are let to be. */
export function feetApart(it, poseA, poseB, long) {
  const ends = [it.perf.rig.limbs.legL.end, it.perf.rig.limbs.legR.end], at = () => ends.map(i => it.perf.bones[i].getWorldPosition(new T.Vector3()));
  let most = 0;
  for (let k = 0; k <= 24; k += 1) { const t = long * k / 24; poseA(t); const a = at(); poseB(t); at().forEach((p, i) => { most = Math.max(most, p.distanceTo(a[i])); }); }
  return most;
}
