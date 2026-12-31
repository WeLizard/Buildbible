// Parts that move by themselves: ears, a tail, hair and clothes lag behind the body, swing, hit it and settle.
// The step is the one of the open standard VRMC_springBone 1.0 with its limits and planes, sixty times a second:
// what is seen on the bench is what an engine plays. A person turns «softer» and «heavier»; stiffness, drag and
// gravity of every joint are worked out from that and from its length, so a long tail and a short whisker obey the
// same words. Places are kept in the figure's rest pose (metres, up is +Y), never in axes of some bone.
// Two things go beyond the standard, for a hand is thinner than the room between two chains of a skirt: a body is hit by
// the whole bone, not by its end alone, and where one cloth covers two chains, by the cloth between them.
import { depthOf } from './anatomy.mjs';

export const RATE = 60;
const TOUCHES = 6;
const EDGE = 0.03;   // parts of the height: bodies nearer than this to a bone are looked at every step, the others when they come
const NEAR = 0.25;   // a push close to the head of a bone turns it too far: only what is past this part of it is pushed
const MESH = 0.045;   // parts of the height: a wider hole between two chains is crossed by more ties, or a knee comes through it
const STRETCH = 1.12;  // how far the cloth between two chains gives before one pulls the other
const DEG = Math.PI / 180;
const mix = (a, b, k) => a + (b - a) * Math.min(1, Math.max(0, k));

export const CHAIN = { on: true, soft: 0.4, damp: 0.5, heavy: 0.1, taper: 0.3, still: 0.7, radius: null, limit: 'cone', up: null, side: null, roll: 0, touch: true };
export const LIMITS = { none: 'Без предела', cone: 'Во все стороны', hinge: 'Как дверь', polar: 'Вверх и вбок отдельно' };
/** Ready characters of movement; the numbers can be turned afterwards. */
export const TEMPERS = [
  { id: 'tail', title: 'Хвост', set: { soft: 0.5, damp: 0.35, heavy: 0.1, taper: 0.35, still: 0.7 } },
  { id: 'heavy', title: 'Тяжёлый хвост', set: { soft: 0.6, damp: 0.6, heavy: 0.45, taper: 0.2, still: 0.6 } },
  { id: 'ears', title: 'Упругие уши', set: { soft: 0.18, damp: 0.3, heavy: 0, taper: 0.4, still: 0.85 } },
  { id: 'floppy', title: 'Висячие уши', set: { soft: 0.75, damp: 0.5, heavy: 0.7, taper: 0.2, still: 0.7 } },
  { id: 'whiskers', title: 'Усы', set: { soft: 0.02, damp: 0.45, heavy: 0, taper: 0.6, still: 0.9 } },
  { id: 'hair', title: 'Волосы', set: { soft: 0.65, damp: 0.55, heavy: 0.5, taper: 0.3, still: 0.7 } },
  { id: 'cloth', title: 'Ткань', set: { soft: 0.7, damp: 0.75, heavy: 0.8, taper: 0.1, still: 0.6 } },
  { id: 'flesh', title: 'Живот, щёки', set: { soft: 0.25, damp: 0.35, heavy: 0, taper: 0, still: 0.9 } },
];
const USUAL = { tail: 'tail', ears: 'ears', whiskers: 'whiskers', hair: 'hair', cloth: 'cloth' };

export const newPhysics = () => ({ chains: {}, colliders: null, fit: null, out: 'clip' });
/** The floor holds everything; it belongs to no bone. */
export const FLOOR = { id: 'floor', name: 'Пол', bone: '', shape: 'plane', from: [0, 0, 0], to: [0, 1, 0], radius: 0, on: true };

/** Parts of this skeleton that can move by themselves. */
export const livelyParts = rig => rig.parts.filter(p => p.group === 'extra' && p.id !== 'props' && p.id !== 'other');
export const physicsOn = physics => Object.values(physics?.chains || {}).some(c => c.on !== false);

/** The parts led by counted cloth in this clip: it lies there and is not switched off. */
export const wornCloth = doc => new Set((doc.strips || []).filter(s => s.cloth && s.on !== false).map(s => s.part));

/** The chains that move in this clip: over clothes counted as cloth no spring swings, they would swing twice. */
export function besideCloth(doc) {
  const counted = wornCloth(doc);
  if (!doc.physics || !counted.size) return doc.physics;
  return { ...doc.physics, chains: Object.fromEntries(Object.entries(doc.physics.chains).filter(([, c]) => !counted.has(c.part))) };
}

/** Settings a part starts with: its own temper and an angle its number of joints allows. */
export function usualChain(perf, part) {
  const temper = TEMPERS.find(t => t.id === USUAL[part.id]) || TEMPERS.find(t => t.id === 'flesh');
  return { ...CHAIN, ...temper.set, temper: temper.id, title: part.title, part: part.id };
}

/** Bones where a chain begins: what hangs on them moves with them. */
export function rootsOf(perf, chain) {
  if (chain.roots?.length) return chain.roots.map(n => perf.byName.get(n)).filter(i => i !== undefined);
  const own = new Set(perf.rig.parts.find(p => p.id === chain.part)?.bones || []);
  return [...own].filter(i => !own.has(perf.parentOf[i]));
}

/** Bones of a chain as [{ i, child, depth, of }], parents first; `of` is how many joints its longest branch has. */
function jointsOf(perf, chain, taken) {
  const skip = new Set((chain.skip || []).map(n => perf.byName.get(n))), below = new Map();
  perf.parentOf.forEach((p, i) => { if (p >= 0) { if (!below.has(p)) below.set(p, []); below.get(p).push(i); } });
  const out = [];
  const walk = (i, depth) => {
    if (skip.has(i) || taken.has(i)) return 0;
    taken.add(i);
    const row = { i, depth, child: -1, of: 0 };
    out.push(row);
    let deep = 0;
    for (const k of below.get(i) || []) { const n = walk(k, depth + 1); if (n > deep) { deep = n; row.child = k; } }
    row.of = deep + 1;
    return deep + 1;
  };
  rootsOf(perf, chain).forEach(i => { const from = out.length, n = walk(i, 0); for (let k = from; k < out.length; k += 1) out[k].of = n; });
  return out;
}

/** An angle a joint may leave its rest by, when nobody has said: every joint adds to the ones before it. */
export const usualAngle = (soft, joints) => Math.round(Math.min(mix(15, 60, soft), mix(80, 260, soft) / joints));

/** Everything the step needs, worked out once from the settings. */
export function build(perf, physics) {
  const T = perf.T, taken = new Set(), joints = [], up = new T.Vector3(0, 1, 0);
  const right = up.clone().cross(perf.front).normalize();
  const colliders = (physics.colliders || [FLOOR]).filter(c => c.on !== false).map(c => {
    const i = c.bone ? perf.byName.get(c.bone) : -1;
    if (i === undefined) return null;
    const put = v => { const p = new T.Vector3(...v); return i < 0 ? p : p.sub(perf.restWorld[i]).applyQuaternion(perf.restTurn[i].clone().invert()); };
    const from = put(c.from), to = put(c.to || c.from), a = new T.Vector3(...c.from), b = new T.Vector3(...(c.shape === 'sphere' ? c.from : c.to || c.from));
    return { c, i, from, to: c.shape === 'sphere' ? from.clone() : to, a, b, solid: c.shape !== 'plane' && !c.inside, flat: c.shape === 'plane', more: Math.max(0, c.radius - (c.base ?? c.radius)), path: 0, rides: false };
  }).filter(Boolean);
  for (const [id, chain] of Object.entries(physics.chains || {})) {
    if (chain.on === false) continue;
    for (const { i, child, depth, of } of jointsOf(perf, chain, taken)) {
      const from = perf.restWorld[i], before = perf.parentOf[i];
      let tip = child >= 0 ? perf.restWorld[child].clone() : null;
      if (!tip || tip.distanceTo(from) < 1e-4) {
        // the last bone has no child to show its length: it goes on the way the bone before it came
        tip = depth > 0 ? from.clone().multiplyScalar(2).sub(perf.restWorld[before])
          : from.clone().add(new T.Vector3(0, 0.06 * perf.height, 0).applyQuaternion(perf.restTurn[i]));
      }
      const along = tip.clone().sub(from), length = Math.max(1e-3, along.length()), dir = along.normalize(), inv = perf.restTurn[i].clone().invert();
      const share = of > 1 ? depth / (of - 1) : 0, soft = chain.soft + (1 - chain.soft) * 0.7 * chain.taper * share;
      // Every joint answers the lag of the ones before it, so lags add up along a chain: with the same spring a long
      // tail would lash where an ear only nods. The more joints, the firmer each of them holds.
      const beat = 2 * Math.PI * (mix(7, 1.1, soft) + 9 * (1 - soft) ** 12),  // the last part is for a whisker: almost a wire
        omega = beat * of ** 0.6, zeta = mix(0.08, 1, chain.damp);
      // «Heavy» says how far a chain that lies flat bends down in all: the soft one hangs, the firm one only nods.
      const droop = Math.tan(Math.min(60, chain.heavy * mix(35, 120, soft) / of) * DEG), firm = omega * omega * length / RATE;
      // the frame of the limit: Y along the bone, X to the figure's right, so «up» and «aside» mean the same for all
      const y = dir, x = right.clone().addScaledVector(y, -right.dot(y));
      if (x.length() < 0.05) x.copy(perf.front).addScaledVector(y, -perf.front.dot(y));
      x.normalize().applyAxisAngle(y, (chain.roll || 0) * DEG);
      const frame = new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(x, y, x.clone().cross(y)));
      const angle = usualAngle(soft, of);
      const j = { i, chain: id, depth, of, length, share, bone: perf.bones[i],
        axis: dir.clone().applyQuaternion(inv), frame: inv.clone().multiply(frame),
        stiffness: firm, drag: Math.min(1, 2 * zeta * beat * Math.sqrt(of) / RATE), gravity: firm * droop, still: chain.still ?? 0,
        limit: chain.limit || 'none', pitch: Math.min(180, chain.up ?? angle) * DEG, yaw: Math.min(chain.limit === 'polar' ? 90 : 180, chain.side ?? angle) * DEG,
        rest: tip, touches: chain.touch !== false, hits: [], near: [], radius: Math.max(0, chain.radius ?? perf.girth?.(i) ?? 0), late: false, fresh: true,
        at: new T.Vector3(), was: new T.Vector3(), next: new T.Vector3(), head: new T.Vector3(), dir: new T.Vector3(), seen: new T.Vector3(), path: 0, good: -Infinity,
        own: new T.Quaternion(), above: new T.Quaternion(), world: new T.Quaternion(), hold: new T.Quaternion(), turn: new T.Quaternion() };
      joints.push(j);
    }
  }
  // What rides on a swinging bone, as a capsule on a tail, takes its place after that bone has moved: such chains go first,
  // together with what they hang on, and see only what does not swing.
  const by = new Map(joints.map(j => [j.i, j])), first = new Set();
  for (const c of colliders) if (by.has(c.i)) { c.rides = true; for (let i = c.i; i >= 0; i = perf.parentOf[i]) if (by.has(i)) first.add(by.get(i).chain); }
  joints.forEach(j => { j.late = first.size > 0 && !first.has(j.chain); });
  joints.sort((a, b) => a.late - b.late || depthOf(perf, a.i) - depthOf(perf, b.i));
  // A tail grows out of the pelvis: what a joint is inside of at rest does not push it, and what it lies on at rest
  // does not lift it. A bone that begins inside is met by its end. A capsule a person made thicker (`more`) may reach a
  // joint at rest: it is still met, no closer than it lies there, or «thicker» would let the cloth through.
  const allowed = (c, late, chain) => !(c.rides && !late) && !(c.c.only && !c.c.only.includes(chain));
  for (const j of joints) if (j.touches) for (const c of colliders) {
    if (!allowed(c, j.late, j.chain)) continue;
    const end = reach(T, c.c, c.a, c.b, j.rest, null);
    if (end + c.more < 0) continue;
    const whole = c.solid ? between(perf.restWorld[j.i].clone().lerp(j.rest, NEAR), j.rest, c.a, c.b, META).d - c.c.radius : -1;
    const line = c.solid && whole + c.more >= 0;
    j.hits.push({ c, line, r: Math.min(j.radius, line ? whole : end), end: Math.min(j.radius, end), until: -Infinity });
  }
  // A tie lies over the same part `at` of both bones; the one between their ends (1) also holds them together.
  const ties = tiesOf(perf, joints).flatMap(([a, b]) => {
    const r = Math.min(a.radius, b.radius), length = a.rest.distanceTo(b.rest), hole = MESH * perf.height, many = length > hole ? Math.min(4, Math.ceil(Math.max(a.length, b.length) / hole)) : 1;
    return Array.from({ length: many }, (_, k) => {
      const t = { a, b, at: (k + 1) / many, length, radius: r, hits: [], near: [], good: -Infinity }, p = perf.restWorld[a.i].clone().lerp(a.rest, t.at), q = perf.restWorld[b.i].clone().lerp(b.rest, t.at);
      if (a.touches && b.touches) for (const c of colliders) {
        if (!c.solid || !allowed(c, a.late, a.chain)) continue;
        const gap = between(p, q, c.a, c.b, META).d - c.c.radius;
        if (gap + c.more >= 0) t.hits.push({ c, r: Math.min(r, gap), until: -Infinity });
      }
      return t;
    });
  }).filter(t => t.at === 1 || t.hits.length);
  // joints that hang on nothing swinging of the same row: they move together, then touch, then turn their bones
  const rows = [];
  for (const j of joints) { const deep = depthOf(perf, j.i), last = rows[rows.length - 1]; if (last && last.deep === deep && last.late === j.late) last.joints.push(j); else rows.push({ deep, late: j.late, joints: [j], ties: [] }); }
  ties.forEach(t => rows.find(r => r.joints.includes(t.a)).ties.push(t));
  return { joints, colliders, ties, rows };
}

/** Joints side by side that one cloth covers: its points follow both chains at the same depth, or at the next one. */
function tiesOf(perf, joints) {
  const by = new Map(joints.map(j => [j.i, j])), seen = new Map();
  const pair = (x, y, n) => {
    if (x.chain !== y.chain || x.depth !== y.depth || x.late !== y.late || perf.parentOf[x.i] === y.i || depthOf(perf, x.i) !== depthOf(perf, y.i)) return;
    const [a, b] = x.i < y.i ? [x, y] : [y, x], key = `${a.i}:${b.i}`;
    if (!seen.has(key)) seen.set(key, { a, b, n: 0 });
    seen.get(key).n += n;
  };
  for (const [i, k, n] of sharedOf(perf)) {
    const [x, y] = [by.get(i), by.get(k)];
    if (!x || !y) continue;
    pair(x, y, n);
    // the head of a bone is the end of the one before it: cloth on two next ones is held by the ends of these
    const [u, v] = [by.get(perf.parentOf[i]), by.get(perf.parentOf[k])];
    if (u && v && u !== v) pair(u, v, n);
  }
  return [...seen.values()].filter(t => t.n >= 3).map(t => [t.a, t.b]);
}

/** Bones that move the same points of the skin: [[bone, bone, how many points], …], read once for a figure. */
function sharedOf(perf) {
  if (perf._shared) return perf._shared;
  const index = new Map(perf.bones.map((b, i) => [b, i])), seen = new Map();
  perf.root.traverse(o => {
    if (!o.isSkinnedMesh) return;
    const { skinIndex, skinWeight } = o.geometry.attributes, mine = o.skeleton.bones.map(b => index.get(b) ?? -1), size = perf.bones.length;
    for (let p = 0; p < skinIndex.count; p += 1) {
      const on = [];
      for (let k = 0; k < 4; k += 1) { const i = skinWeight.getComponent(p, k) > 0.08 ? mine[skinIndex.getComponent(p, k)] : -1; if (i >= 0) on.push(i); }
      for (let x = 0; x < on.length; x += 1) for (let y = x + 1; y < on.length; y += 1) { const key = Math.min(on[x], on[y]) * size + Math.max(on[x], on[y]); seen.set(key, (seen.get(key) || 0) + 1); }
    }
  });
  return (perf._shared = [...seen].map(([key, n]) => [Math.floor(key / perf.bones.length), key % perf.bones.length, n]));
}

/** How far a point is from the surface of a collider (negative — inside); `out` gets the way out of it. */
function reach(T, c, a, b, p, out) {
  const way = out || new T.Vector3();
  if (c.shape === 'plane') { way.subVectors(b, a).normalize(); return (p.x - a.x) * way.x + (p.y - a.y) * way.y + (p.z - a.z) * way.z; }
  const x = b.x - a.x, y = b.y - a.y, z = b.z - a.z, size = x * x + y * y + z * z;
  const k = size > 1e-12 ? Math.min(1, Math.max(0, ((p.x - a.x) * x + (p.y - a.y) * y + (p.z - a.z) * z) / size)) : 0;
  way.set(p.x - a.x - x * k, p.y - a.y - y * k, p.z - a.z - z * k);
  const d = way.length();
  if (d > 1e-9) way.divideScalar(d); else way.set(0, 1, 0);
  if (c.inside) { way.negate(); return c.radius - d; }
  return d - c.radius;
}

const META = { s: 0, t: 0, d: 0, x: 0, y: 0, z: 0 };

/** The closest places of the segments a–b and p–q: shares along them `s`, `t`, the distance `d`, the way to the first one. */
function between(a, b, p, q, out) {
  const ux = b.x - a.x, uy = b.y - a.y, uz = b.z - a.z, vx = q.x - p.x, vy = q.y - p.y, vz = q.z - p.z, wx = a.x - p.x, wy = a.y - p.y, wz = a.z - p.z;
  const uu = ux * ux + uy * uy + uz * uz, vv = vx * vx + vy * vy + vz * vz, vw = vx * wx + vy * wy + vz * wz, uw = ux * wx + uy * wy + uz * wz, uv = ux * vx + uy * vy + uz * vz;
  const one = x => (x < 0 ? 0 : x > 1 ? 1 : x);
  let s = 0, t = 0;
  if (uu < 1e-12) t = vv < 1e-12 ? 0 : one(vw / vv);
  else if (vv < 1e-12) s = one(-uw / uu);
  else {
    const flat = uu * vv - uv * uv;
    s = flat > 1e-6 * uu * vv ? one((uv * vw - uw * vv) / flat) : 0.5;
    t = (uv * s + vw) / vv;
    if (t < 0) { t = 0; s = one(-uw / uu); } else if (t > 1) { t = 1; s = one((uv - uw) / uu); }
  }
  const x = wx + ux * s - vx * t, y = wy + uy * s - vy * t, z = wz + uz * s - vz * t, d = Math.sqrt(x * x + y * y + z * z);
  out.s = s; out.t = t; out.d = d;
  if (d > 1e-9) { out.x = x / d; out.y = y / d; out.z = z / d; } else { out.x = 0; out.y = 1; out.z = 0; }
  return out;
}

/** The chains of one figure in motion. `begin` reads the pose the clip gives, `step` moves one sixtieth on. */
export class Rope {
  constructor(perf, physics) {
    const T = perf.T;
    Object.assign(this, build(perf, physics), { perf, hips: perf.bones[perf.rig.hips] || null, pace: new T.Vector3(), hipsAt: null, pulled: null, path: 0, edge: EDGE * perf.height, base: null, along: new T.Vector3(), gone: new T.Vector3() });
    this.v = Array.from({ length: 3 }, () => new T.Vector3());
    this.from = new T.Vector3();
    this.to = new T.Vector3();
    this.q = Array.from({ length: 2 }, () => new T.Quaternion());
  }

  get empty() { return !this.joints.length; }
  reset() { this.joints.forEach(j => { j.fresh = true; }); this.hipsAt = null; this.pace.set(0, 0, 0); }

  begin() {
    this.joints.forEach(j => j.own.copy(j.bone.quaternion));
    // the way the whole figure has gone brings nothing closer together
    this.along.set(0, 0, 0);
    if (this.hips) {
      const at = this.hips.getWorldPosition(this.v[0]);
      if (this.base) this.along.subVectors(at, this.base); else this.base = at.clone();
      this.base.copy(at);
    }
    this.gone.add(this.along);
    this._place(this.colliders, this.along);
  }

  /** Bodies go where their bones are now; `path` — how far each has gone at most besides `along`, and the quickest of them.
   *  Those of one bone stand in a row. */
  _place(list, along) {
    const [at, a, b] = this.v, [turn] = this.q;
    let last = -1, most = 0;
    for (const c of list) {
      if (c.i < 0) { a.copy(c.from); b.copy(c.to); } else {
        if (c.i !== last) { const bone = this.perf.bones[last = c.i]; bone.getWorldQuaternion(turn); at.setFromMatrixPosition(bone.matrixWorld); }
        a.copy(c.from).applyQuaternion(turn).add(at);
        b.copy(c.to).applyQuaternion(turn).add(at);
      }
      const gone = Math.max(a.distanceTo(c.a.add(along)), b.distanceTo(c.b.add(along)));
      c.path += gone;
      if (gone > most) most = gone;
      c.a.copy(a); c.b.copy(b);
    }
    this.path += most;
  }

  /** `jumped`: the clip has started over and the figure was put back — that is not a movement. */
  step(dt = 1 / RATE, jumped = false) {
    const [head, want, way] = this.v;
    // The even part of the figure's own travel does not blow the chains back; every start, stop and sway still does.
    if (this.hips) {
      this.hips.getWorldPosition(way);
      if (!this.hipsAt) this.hipsAt = way.clone();
      if (!jumped) { want.subVectors(way, this.hipsAt).divideScalar(dt); want.y = 0; this.pace.lerp(want, Math.min(1, 2 * dt)); }
      this.hipsAt.copy(way);
    }
    let late = false;
    for (const row of this.rows) {
      if (row.late && !late) { late = true; this._place(this.colliders.filter(c => c.rides), this.along.set(0, 0, 0)); }
      for (const j of row.joints) this._swing(j, dt, jumped, head, way);
      this._touch(row, way);
      for (const j of row.joints) this._turn(j, way);
    }
    this.gone.set(0, 0, 0);
  }

  /** Where the end of a bone flies by itself. */
  _swing(j, dt, jumped, head, way) {
    const bone = j.bone, k = dt * RATE;
    bone.quaternion.copy(j.own);
    bone.parent.getWorldQuaternion(j.above);
    bone.updateWorldMatrix(false, false);
    bone.getWorldPosition(head);
    j.world.copy(j.above).multiply(j.own);
    j.dir.copy(j.axis).applyQuaternion(j.world).normalize();
    const gone = this.from.copy(j.head).add(this.gone).distanceTo(head);
    if (j.fresh) { j.at.copy(j.dir).multiplyScalar(j.length).add(head); j.was.copy(j.at); j.head.copy(head); j.fresh = false; }
    if (jumped) { way.subVectors(head, j.head); j.at.add(way); j.was.add(way); }
    j.head.copy(head);
    way.copy(this.pace).multiplyScalar(dt * j.still);
    j.at.add(way); j.was.add(way);
    j.next.copy(j.at).addScaledVector(way.subVectors(j.at, j.was), 1 - j.drag).addScaledVector(j.dir, dt * j.stiffness * k);
    j.next.y -= dt * j.gravity * k;
    if (this.pulled && j.pull) j.next.add(j.pull);
    j.hold.copy(j.world).multiply(j.frame);
    this._hold(j);
    j.path += Math.max(gone, j.next.distanceTo(j.seen.add(this.gone)));
    j.seen.copy(j.next);
  }

  /** The end of a bone was pushed: how far it has gone, and back to its length. */
  _went(j) { j.path += j.next.distanceTo(j.seen); j.seen.copy(j.next); }
  _settle(j) { this._hold(j); this._went(j); }

  /** The room between a bone and a body, or a tie and a body; the way out and its place on the bone are left in META. */
  _room(j, h) {
    const { from, to } = this, { c } = h;
    if (h.line) return between(from.copy(j.head).lerp(j.next, NEAR), j.next, c.a, c.b, META).d - c.c.radius - h.r;
    const gap = reach(null, c.c, c.a, c.b, j.next, to) - h.r;
    META.s = 1; META.x = to.x; META.y = to.y; META.z = to.z;
    return gap;
  }
  _roomOfTie({ a, b, at }, h) {
    const { from, to } = this, { c } = h;
    return between(from.lerpVectors(a.head, a.next, at), to.lerpVectors(b.head, b.next, at), c.a, c.b, META).d - c.c.radius - h.r;
  }

  /** What may be touched soon. Most pairs are far apart, and a distance once measured says until when they cannot meet:
   *  while the two have gone less than that (`until` against the sum of their `path`), it is not measured again. The list
   *  itself holds until the bone and the quickest body have gone the edge that was left around it. */
  _beside(it, gone, room) {
    const { edge } = this;
    it.near.length = 0;
    it.good = gone + this.path + edge;
    for (const h of it.hits) {
      if (h.until - h.c.path - gone > edge) continue;
      const gap = room.call(this, it, h);
      h.until = h.c.flat ? -Infinity : h.c.path + gone + gap;  // a plane that turns comes closer than its own points go
      if (gap < edge || h.c.flat) it.near.push(h);
    }
  }

  /** Bodies push the bones of a row out, the cloth between them pulls. The way out of a body shortens or stretches a bone,
   *  and giving its length back pushes it in again a little: a few rounds leave it on the surface. */
  _touch(row, way) {
    for (let round = 0, hit = true; hit && round < TOUCHES; round += 1) {
      hit = false;
      for (const j of row.joints) {
        if (j.path + this.path >= j.good) this._beside(j, j.path, this._room);
        for (const h of j.near) {
          const gone = h.c.path + j.path;
          if (h.until > gone) continue;
          const gap = this._room(j, h);
          if (!h.c.flat) h.until = gone + gap;
          if (gap >= -1e-6) continue;
          const push = -gap / (NEAR + (1 - NEAR) * META.s);
          j.next.x += META.x * push; j.next.y += META.y * push; j.next.z += META.z * push;
          hit = true;
          this._settle(j);
        }
      }
      for (const t of row.ties) {
        const { a, b, at } = t, most = STRETCH * t.length;
        let moved = false;
        if (at === 1) {
          way.subVectors(b.next, a.next);
          const d = way.length();
          if (d > most + 1e-6) { way.multiplyScalar((d - most) / 2 / d); a.next.add(way); b.next.sub(way); this._went(a); this._went(b); moved = true; }
        }
        if (a.path + b.path + this.path >= t.good) this._beside(t, a.path + b.path, this._roomOfTie);
        for (const h of t.near) {
          const gone = h.c.path + a.path + b.path;
          if (h.until > gone) continue;
          const gap = this._roomOfTie(t, h);
          h.until = gone + gap;
          if (gap >= -1e-6) continue;
          const s = META.s, push = -gap / (at * (s * s + (1 - s) * (1 - s))), u = push * (1 - s), v = push * s;
          a.next.x += META.x * u; a.next.y += META.y * u; a.next.z += META.z * u;
          b.next.x += META.x * v; b.next.y += META.y * v; b.next.z += META.z * v;
          this._went(a); this._went(b);
          moved = true;
        }
        if (moved) { hit = true; this._settle(a); this._settle(b); }
      }
    }
  }

  /** The bone looks at its end; what is added to the clip's own turn is kept. */
  _turn(j, way) {
    const [swing, inv] = this.q, { bone } = j;
    j.was.copy(j.at);
    j.at.copy(j.next);
    way.subVectors(j.next, j.head).normalize();
    swing.setFromUnitVectors(j.dir, way);
    j.turn.copy(j.above).invert().multiply(swing).multiply(j.world).normalize();
    bone.quaternion.copy(j.turn);
    bone.updateWorldMatrix(false, false);
    j.turn.premultiply(inv.copy(j.own).invert()).normalize();
    if (j.turn.w < 0) j.turn.set(-j.turn.x, -j.turn.y, -j.turn.z, -j.turn.w);
  }

  /** The bone keeps its length and does not leave its limit. */
  _hold(j) {
    const { head, next, hold: frame } = j, inv = this.q[1];
    next.sub(head).normalize();
    if (j.limit !== 'none') {
      next.applyQuaternion(inv.copy(frame).invert());
      if (j.limit === 'cone') {
        const c = Math.cos(j.pitch);
        if (next.y < c) { const s = Math.sin(j.pitch), flat = Math.hypot(next.x, next.z) || 1; next.set(next.x / flat * s, c, next.z / flat * s); }
      } else if (j.limit === 'hinge') {
        const a = Math.max(-j.pitch, Math.min(j.pitch, Math.atan2(next.z, next.y)));
        next.set(0, Math.cos(a), Math.sin(a));
      } else {
        const a = Math.max(-j.pitch, Math.min(j.pitch, Math.atan2(next.z, next.y))), b = Math.max(-j.yaw, Math.min(j.yaw, Math.asin(Math.max(-1, Math.min(1, next.x)))));
        next.set(Math.sin(b), Math.cos(b) * Math.cos(a), Math.cos(b) * Math.sin(a));
      }
      next.applyQuaternion(frame);
    }
    next.multiplyScalar(j.length).add(head);
  }

  /** A hand holds the tip of this joint at `point`: the joints before it come along. null lets it go. */
  pull(joint, point) {
    this.joints.forEach(j => { j.pull = null; });
    this.pulled = joint || null;
    if (!joint) return;
    const line = [];
    for (let j = joint; j; j = this.joints.find(x => x.i === this.perf.parentOf[j.i])) line.push(j);
    const way = point.clone().sub(joint.at);
    line.forEach(j => { j.pull = way.clone().multiplyScalar(j === joint ? 0.5 : 0.35); });
  }
}

/**
 * Own movement of the chains over the whole clip: { fps, n, byBone: Map(bone → turns after the bone's own) }.
 * `cyclic`: the clip repeats, so it is played round until the movement repeats too.
 */
export function settle(perf, doc, sources, duration, cyclic) {
  const physics = besideCloth(doc);
  if (!sources.base || !physicsOn(physics)) return null;
  const rope = new Rope(perf, physics);
  if (rope.empty) return null;
  const n = Math.max(2, Math.round(duration * RATE) + 1), dt = duration / (n - 1);
  const byBone = new Map(rope.joints.map(j => [j.i, new Float32Array(n * 4)]));
  const keep = f => rope.joints.forEach(j => j.turn.toArray(byBone.get(j.i), f * 4));
  const move = (f, jumped) => { perf.pose(Math.min(duration, f * dt), doc, sources, false); rope.begin(); rope.step(dt, jumped); };
  if (cyclic) {
    for (let round = 0; round < 4; round += 1) for (let f = 0; f < n - 1; f += 1) { move(f, f === 0 && round > 0); if (round === 3) keep(f); }
    for (const turns of byBone.values()) turns.copyWithin((n - 1) * 4, 0, 4);
  } else {
    perf.pose(0, doc, sources, false);
    rope.begin();
    for (let f = 0; f < 2 * RATE; f += 1) rope.step(dt);
    for (let f = 0; f < n; f += 1) { move(f, false); keep(f); }
  }
  return { fps: (n - 1) / duration, n, byBone, rope };
}

/** The bone's own swing at the moment `t`, or null when it has none. */
export function swingAt(springs, i, t, q, other) {
  const turns = springs?.byBone.get(i);
  if (!turns) return null;
  const x = Math.min(springs.n - 1, Math.max(0, t * springs.fps)), a = Math.floor(x), b = Math.min(springs.n - 1, a + 1);
  q.fromArray(turns, a * 4);
  return x === a ? q : q.slerp(other.fromArray(turns, b * 4), x - a);
}

/** Bones the physics moves, by name. */
export function drivenBones(perf, physics) {
  if (!physicsOn(physics)) return [];
  const taken = new Set();
  return Object.values(physics.chains).filter(c => c.on !== false).flatMap(c => jointsOf(perf, c, taken).map(j => perf.names[j.i]));
}
