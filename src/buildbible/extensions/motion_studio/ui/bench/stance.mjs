// The bearing of a captured figure. A capture engine fits a real person to the picture: a cartoon figure with short
// legs comes out half-crouched for the whole clip, its back bent and its shoulders at the ears. Such an error is the
// same on every frame, so it can be measured on the frames where the figure stands straightest and taken away:
// the hips go up and the knees open while both feet stay where they were, the back turns upright while the head and
// the arms keep their directions, the collar bones come down to what a body can do. A clip that really crouches or
// sits is left alone: its knees are far from straight on every frame.
// A lean the laws of movement do not allow (mechanics.mjs) is taken away the same way, but only where they say so: the
// pelvis comes level, the trunk comes upright or down to the lean of its pace, the head stops hanging to one side or looking up.
import { shoulderOnChest } from './anatomy.mjs';
import { newDoc } from './doc.mjs';
import { standOf } from './stand.mjs';

const DEG = 180 / Math.PI;
const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
const share = (list, k) => { const v = [...list].sort((a, b) => a - b); return v[Math.floor((v.length - 1) * k)] ?? 0; };
const STRAIGHT = 0.997, CROUCH = 0.86, EASY = 3;
const COLLAR = { from: [0.56, 0.76], to: [0.87, 0.94] };  // shares of what a collar bone can do: from where on it comes back and what it never gets past, with the arm down and up: a raised arm lifts it by itself
const SOFT = 0.2;      // seconds a lean comes to its new measure in at the edges of the stretch it is put right on
/** What can be put right, by the finding it answers. */
export const UPRIGHT = { tilt: ['level'], list: ['side'], stoop: ['back', 'ahead'], nod: ['head'], chin: ['chin'] };
/** Everything at once: what a capture that only looks at the picture gets on a figure it was not made for. */
export const ALL_UPRIGHT = { legs: 1, back: 1, collars: 1, level: 1, side: 1, ahead: 1, head: 1, chin: 1 };
/** A leg comes to straight softly: it never locks with a click. */
const open = r => (r < 0.984 ? r : 0.984 + (STRAIGHT - 0.984) * (1 - Math.exp(-(r - 0.984) / (STRAIGHT - 0.984))));
const kneeOf = r => 2 * Math.acos(Math.min(1, r)) * DEG;

function body(perf) {
  const { rig, parentOf, names } = perf, legs = [rig.limbs.legL, rig.limbs.legR], arms = [rig.limbs.armL, rig.limbs.armR].filter(Boolean);
  if (!legs[0] || !legs[1] || rig.hips < 0 || perf.onFour) return null;
  const up = i => { const list = []; for (let k = parentOf[i]; k >= 0 && k !== rig.hips; k = parentOf[k]) list.unshift(k); return list; };
  const plain = i => !/twist|roll|helper|mch|org/i.test(names[i]);
  const trunk = arms[0] ? up(arms[0].upper).filter(i => rig.partOf[i] === 'torso' && plain(i)) : [];
  // a chain that stands on the trunk and must not turn with it: the arms, the neck with the head
  const top = trunk[trunk.length - 1] ?? rig.hips;
  const head = names.findIndex((_, i) => rig.partOf[i] === 'head' && (parentOf[i] === top || trunk.includes(parentOf[i])));
  const collars = arms.map(a => { const k = up(a.upper).find(i => rig.partOf[i].startsWith('arm')); return k === undefined ? null : { i: k, arm: a }; }).filter(Boolean);
  const crown = rig.parts.find(p => p.id === 'head')?.bones.find(i => /head/i.test(names[i]) && !/top|end|nub/i.test(names[i])) ?? -1;
  return { legs, arms, trunk, head, crown, collars, neck: head >= 0 ? head : arms[0]?.upper ?? top };
}

/** Forward lean of the trunk against its rest, degrees, in the direction the figure looks. */
function leanOf(T, perf, b, tmp) {
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3()), hips = perf.rig.hips;
  const v = at(b.neck).sub(at(hips)), front = perf.facing();
  const r = perf.restWorld[b.neck].clone().sub(perf.restWorld[hips]);
  tmp.front = front;
  return (Math.atan2(v.dot(front), v.y) - Math.atan2(r.dot(perf.front), r.y)) * DEG;
}

/** What is wrong with the bearing: `knee`, `back`, `collar` over the whole clip, `tilt`, `list`, `ahead`, `nod`, `chin` where the
 *  laws of movement (`laws`, what `check` has given for this very source) are broken. Degrees, 0 when all is well. */
export function readStance(T, perf, source, duration, fps, laws = null) {
  const b = body(perf);
  if (!b || !source || duration < 0.2) return null;
  const n = Math.max(2, Math.min(400, Math.round(duration * fps) + 1)), doc = newDoc(), sources = { base: source, strips: new Map() };
  const reach = b.legs.map(l => perf.restWorld[l.upper].distanceTo(perf.restWorld[l.lower]) + perf.restWorld[l.lower].distanceTo(perf.restWorld[l.end]));
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3()), long = [], lean = [], collar = [], tmp = {};
  for (let f = 0; f < n; f += 1) {
    perf.pose(Math.min(duration, f / (n - 1) * duration), doc, sources, false);
    long.push(Math.max(...b.legs.map((l, k) => at(l.upper).distanceTo(at(l.end)) / reach[k])));
    lean.push(leanOf(T, perf, b, tmp));
    collar.push(Math.max(0, ...b.collars.map(c => perf.bones[c.i].quaternion.angleTo(perf.rest[c.i].q) * DEG)));
  }
  // the straightest moments and the usual ones differ by the shiver of the capture: the measure lies between them
  const most = share(long, 0.95), best = most - 0.5 * (most - Math.max(share(long, 0.5), most - 0.045)), stands = lean.filter((_, f) => long[f] > best - 0.08);
  const crouch = most < 0.991 && best > CROUCH, back = share(stands, 0.1), high = share(collar, 0.9);
  const worst = kind => { const own = laws?.extra?.[kind]; return own ? Math.round(own.reduce((m, v) => (Math.abs(v) > Math.abs(m) ? v : m), 0)) : 0; };
  // a run leans ahead by itself: only what is over that is the capture's
  const own = laws?.calm ? share(laws.calm.filter((_, f, all) => long[Math.round(f / Math.max(1, all.length - 1) * (n - 1))] > best - 0.08), 0.5) - EASY : 0;
  return { reach, best, knee: crouch ? Math.round(kneeOf(best)) : 0, back: back - own > 6 && back < 45 ? Math.round(back) : 0, collar: high > COLLAR.to[1] * perf.limits.collar.any ? Math.round(high) : 0,
    tilt: worst('tilt'), list: worst('list'), ahead: worst('stoop'), nod: worst('nod'), chin: worst('chin'), extra: laws?.extra || null, calm: laws?.calm || null, down: laws?.seen.states.map(s => ['lies', 'tumbles', 'falls'].includes(s)) || null, fps, loop: perf.cyclic };
}

/** Whether there is anything to put right by this wish. */
export const wants = (fault, want) => Boolean(fault && want && (fault.knee && want.legs || fault.back && want.back || fault.collar && want.collars || fault.tilt && want.level || fault.list && want.side || fault.ahead && want.ahead || fault.nod && want.head || fault.chin && want.chin || want.over?.length));

/**
 * The clip with a better bearing. `amount`: { legs, back, collars, level, side, ahead, head, chin } from 0 to 1 and `over` — where
 * the weight goes to its left and by how many metres, [{ from, to, by }] in seconds; `fault` is what readStance gave.
 * Feet keep their places and turns on every frame.
 */
export function straighten(T, perf, source, clip, fault, amount, fps) {
  const b = body(perf), doc = newDoc(), sources = { base: source, strips: new Map() }, duration = clip.duration;
  const n = Math.max(2, Math.round(duration * fps) + 1), times = Float32Array.from({ length: n }, (_, f) => Math.min(duration, f / fps));
  const at = i => perf.bones[i].getWorldPosition(new T.Vector3()), turn = i => perf.bones[i].getWorldQuaternion(new T.Quaternion());
  const put = (i, world) => { const bone = perf.bones[i]; bone.quaternion.copy(bone.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(world)).normalize(); bone.updateMatrixWorld(true); };
  const mid = (a, c, of) => of(a).add(of(c)).multiplyScalar(0.5);
  const legs = fault.knee ? amount.legs ?? 0 : 0, collars = fault.collar ? amount.collars ?? 0 : 0;
  // a row the laws gave for every frame, even at its edges and told for the frames of this clip
  const row = (list, by) => { if (!list || !by) return null; const soft = blur(list, SOFT * fault.fps, fault.loop); return Array.from(times, t => soft[Math.min(soft.length - 1, Math.round(t * fault.fps))] * by); };
  const tilt = row(fault.tilt && fault.extra.tilt, amount.level), side = row(fault.list && fault.extra.list, amount.side), ahead = row(fault.ahead && fault.extra.stoop, amount.ahead), nod = row(fault.nod && fault.extra.nod, amount.head), chin = row(fault.chin && fault.extra.chin, amount.chin), over = amount.over?.length ? row(Array.from({ length: Math.round(duration * fault.fps) + 1 }, (_, f) => amount.over.reduce((s, o) => s + (f / fault.fps >= o.from - 1e-3 && f / fault.fps <= o.to + 1e-3 ? o.by : 0), 0)), 1) : null;
  // the back of one who lies leans neither ahead nor back
  const back = fault.back && amount.back ? row(fault.calm?.map((v, f) => (fault.down[f] ? 0 : Math.max(0, fault.back - v))), amount.back) || Array(n).fill((fault.back - EASY) * amount.back) : null;
  const up = new T.Vector3(0, 1, 0), rise = new Float32Array(n), hips = perf.bones[perf.rig.hips];
  if (legs) for (let f = 0; f < n; f += 1) {
    perf.pose(times[f], doc, sources, false);
    let sum = 0, all = 0;
    b.legs.forEach((l, k) => {
      const v = at(l.upper).sub(at(l.end)), r = v.length() / fault.reach[k];
      const want = Math.max(r, open(r + (STRAIGHT - fault.best) * smooth(fault.best - 0.22, fault.best, r) * legs)) * fault.reach[k];
      const flat = v.x * v.x + v.z * v.z, h = Math.sqrt(Math.max(0, want * want - flat)) - v.y;
      // the leg that stands decides, the one in the air follows
      const w = Math.exp(-Math.max(0, at(l.end).y - standOf(perf).world[l.end].y) / (0.03 * perf.height)) + 1e-4;
      sum += Math.max(0, h) * w; all += w;
    });
    rise[f] = sum / all;
  }
  // who bows to the ground, falls or lies is held upright by nothing: what is taken away dies out before that
  const [mine, chest] = [b.legs, b.arms].map(two => two.map(l => l.upper)), slopes = [tilt, side, ahead, nod, chin, over, back].filter(Boolean);
  if (slopes.length && b.arms.length > 1) times.forEach((t, f) => {
    if (!slopes.some(list => list[f])) return;
    perf.pose(t, doc, sources, false);
    const line = mid(...chest, i => shoulderOnChest(T, perf, i)).sub(mid(...mine, at)).normalize(), keeps = 1 - smooth(50, 75, Math.acos(Math.max(-1, Math.min(1, line.y))) * DEG);
    if (keeps < 1) slopes.forEach(list => { list[f] *= keeps; });
  });
  const even = blur(rise, Math.max(1, 0.06 * fps));
  // a pelvis that comes level or goes aside takes a hip away from its foot: a leg that is straight already cannot follow, so
  // the hips go down by what it lacks, and a little before and after it, or they would twitch
  const set = f => {
    const front = perf.facing(), left = up.clone().cross(front).normalize(), p = at(perf.rig.hips).addScaledVector(up, even[f]).addScaledVector(left, over?.[f] || 0);
    hips.position.copy(hips.parent.worldToLocal(p)); hips.updateMatrixWorld(true);
    if (!tilt?.[f]) return;
    const hold = [...(b.trunk.length ? [b.trunk[0]] : []), ...b.legs.map(l => l.upper)].map(i => [i, turn(i)]);
    put(perf.rig.hips, turn(perf.rig.hips).premultiply(new T.Quaternion().setFromAxisAngle(front, -tilt[f] / DEG)));
    hold.forEach(([i, q]) => put(i, q));
  };
  if (tilt || over) {
    const lack = Array.from(times, (t, f) => {
      perf.pose(t, doc, sources, false);
      const feet = b.legs.map(l => at(l.end)), had = b.legs.map((l, k) => at(l.upper).distanceTo(feet[k]));
      set(f);
      return Math.max(0, ...b.legs.map((l, k) => { const v = at(l.upper).sub(feet[k]), most = Math.max(had[k], STRAIGHT * fault.reach[k]), flat = v.x * v.x + v.z * v.z; return v.length() > most && flat < most * most ? v.y - Math.sqrt(most * most - flat) : 0; }));
    }), near = Math.ceil(0.1 * fps), place = f => (fault.loop && n > 1 ? ((f % (n - 1)) + n - 1) % (n - 1) : Math.min(n - 1, Math.max(0, f)));
    const wide = lack.map((_, f) => { let v = 0; for (let k = -near; k <= near; k += 1) v = Math.max(v, lack[place(f + k)]); return v; });
    blur(wide, 0.04 * fps, fault.loop).forEach((v, f) => { even[f] -= v; });
  }
  // the line of the trunk and how it leans: the same one the laws are told by
  const trunkLine = () => mid(b.arms[0].upper, b.arms[1].upper, i => shoulderOnChest(T, perf, i)).sub(mid(b.legs[0].upper, b.legs[1].upper, at)).normalize();
  const leans = (v, front, left) => [Math.atan2(v.dot(front), v.y) * DEG, Math.atan2(v.dot(left), v.y) * DEG], nearer = (a, c, e) => (e > 0 ? Math.min(a, c) : e < 0 ? Math.max(a, c) : a);
  const used = new Set([perf.rig.hips, ...b.trunk, ...(b.head >= 0 ? [b.head] : []), ...((nod || chin) && b.crown >= 0 ? [b.crown] : []), ...b.collars.map(c => c.i), ...b.arms.map(a => a.upper), ...b.legs.flatMap(l => [l.upper, l.lower, l.end])]);
  const out = new Map([...used].map(i => [i, new Float32Array(n * 4)])), place = new Float32Array(n * 3);
  for (let f = 0; f < n; f += 1) {
    perf.pose(times[f], doc, sources, false);
    const feet = b.legs.map(l => ({ l, at: at(l.end), turn: turn(l.end) }));
    const keep = [...b.arms.map(a => a.upper), ...(b.head >= 0 ? [b.head] : [])].map(i => [i, turn(i)]);
    const front = perf.facing(), left = up.clone().cross(front).normalize(), about = (axis, deg) => new T.Quaternion().setFromAxisAngle(axis, deg / DEG), leaned = (ahead || side) && b.arms.length > 1 && b.trunk.length ? leans(trunkLine(), front, left) : null;
    if (nod?.[f] || chin?.[f]) {
      // half of it is in the neck
      const eyes = perf.front.clone().applyQuaternion(perf.turnOf(b.crown >= 0 ? b.crown : b.head)).setY(0).normalize(), by = part => about(up.clone().cross(eyes), part * (chin?.[f] || 0)).multiply(about(eyes, -part * (nod?.[f] || 0)));
      const crown = b.crown >= 0 && b.crown !== b.head ? turn(b.crown).premultiply(by(1)) : null;
      const neck = keep.find(([i]) => i === b.head);
      if (neck) neck[1].premultiply(by(crown ? 0.5 : 1));
      if (crown) keep.push([b.crown, crown]);
    }
    const lifts = Math.abs(even[f]) > 1e-6 || Boolean(over?.[f]);
    if (lifts || tilt?.[f]) set(f);
    if (back?.[f] && b.trunk.length) {
      const part = about(left, -back[f] / b.trunk.length);
      b.trunk.forEach(i => put(i, turn(i).premultiply(part)));
    }
    if (leaned && (ahead?.[f] || side?.[f])) {
      const line = trunkLine(), now = leans(line, front, left), fore = ahead?.[f] ? nearer(now[0], leaned[0] - ahead[f], ahead[f]) - now[0] : 0;
      const want = line.applyQuaternion(about(left, fore)).applyQuaternion(about(front, side?.[f] ? now[1] - leaned[1] + side[f] : 0));
      for (let k = 0; k < 6; k += 1) {
        const lack = new T.Quaternion().setFromUnitVectors(trunkLine(), want);
        if (2 * Math.acos(Math.min(1, Math.abs(lack.w))) < 0.002) break;
        const part = new T.Quaternion().slerp(lack, 1 / b.trunk.length);
        b.trunk.forEach(i => put(i, turn(i).premultiply(part)));
      }
    }
    if (collars) for (const { i, arm } of b.collars) {
      const bone = perf.bones[i], rest = perf.rest[i].q, a = bone.quaternion.angleTo(rest) * DEG, up = smooth(0, 0.85, at(arm.lower).sub(at(arm.upper)).normalize().y);
      const [from, to] = [COLLAR.from, COLLAR.to].map(([down, raised]) => perf.limits.collar.any * (down + (raised - down) * up));
      if (a <= from) continue;
      const soft = from + (to - from) * (1 - Math.exp(-(a - from) / (to - from)));
      bone.quaternion.copy(rest.clone().slerp(bone.quaternion, 1 - (1 - soft / a) * collars)).normalize(); bone.updateMatrixWorld(true);
    }
    keep.forEach(([i, q]) => put(i, q));
    if (lifts || tilt?.[f]) feet.forEach(x => perf.solveLimb(x.l, x.at, x.turn));
    out.forEach((list, i) => perf.bones[i].quaternion.toArray(list, f * 4));
    hips.position.toArray(place, f * 3);
  }
  // everything this did not touch stays as it is in the clip
  const own = new Set([...used].map(i => `${perf.bones[i].name}.quaternion`).concat(`${hips.name}.position`));
  const tracks = clip.tracks.filter(t => !own.has(t.name.replace(/^.*\//, '')));
  out.forEach((list, i) => tracks.push(new T.QuaternionKeyframeTrack(`${perf.bones[i].name}.quaternion`, times, even3(list))));
  tracks.push(new T.VectorKeyframeTrack(`${hips.name}.position`, times, place));
  const done = new T.AnimationClip(clip.name, duration, tracks);
  done.userData = { ...clip.userData, own: [...used] };
  return done;
}

/** Neighbouring turns are written on the same side, so nothing spins the long way between two frames. */
function even3(q) {
  for (let i = 4; i < q.length; i += 4) if (q[i] * q[i - 4] + q[i + 1] * q[i - 3] + q[i + 2] * q[i - 2] + q[i + 3] * q[i - 1] < 0) for (let k = 0; k < 4; k += 1) q[i + k] = -q[i + k];
  return q;
}

function blur(list, width, loop = false) {
  const r = Math.ceil(width * 2.5), n = list.length, out = new Float32Array(n), place = k => (loop && n > 1 ? ((k % (n - 1)) + n - 1) % (n - 1) : Math.min(n - 1, Math.max(0, k)));
  for (let f = 0; f < n; f += 1) {
    let sum = 0, all = 0;
    for (let k = -r; k <= r; k += 1) { const w = Math.exp(-k * k / (2 * width * width)); sum += list[place(f + k)] * w; all += w; }
    out[f] = sum / all;
  }
  return out;
}

const aside = v => (v > 0 ? 'влево' : 'вправо');
/** What is wrong with the bearing; `did`: only what these shares of it take away. */
export const saysStance = (all, did = null) => saysAll(did ? { knee: did.legs && all.knee, back: did.back && all.back, collar: did.collars && all.collar, tilt: did.level && all.tilt, list: did.side && all.list, ahead: did.ahead && all.ahead, nod: did.head && all.nod, chin: did.chin && all.chin } : all);
const saysAll = s => [s.knee ? `колени весь клип согнуты не меньше ${s.knee}°` : '', s.back && !(s.ahead > 0) ? `спина наклонена вперёд не меньше ${s.back}°` : '', s.collar ? `плечи подняты до ${s.collar}°` : '',
  s.tilt ? `таз перекошен на ${Math.abs(s.tilt)}° больше, чем бывает` : '', s.list ? `корпус кренится ${aside(s.list)} на ${Math.abs(s.list)}° лишних` : '', s.ahead ? `корпус завален ${s.ahead > 0 ? 'вперёд' : 'назад'} на ${Math.abs(s.ahead)}° лишних` : '',
  s.nod ? `голова клонится ${aside(-s.nod)} на ${Math.abs(s.nod)}° лишних` : '', s.chin ? `голова запрокинута на ${s.chin}°` : ''].filter(Boolean).join(', ');
