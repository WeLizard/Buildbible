// Limit a captured motion after retargeting. The result is one ordinary, editable rotation layer.
// Each sample starts from the original pose, including any IK. A pin or a grip wins over the limits.
import { againstOf, bendOf, collarOf, easeCollar, easeHinges, easeWrist, endOf, headAngles, isHuman, neckChain, posture, straightOf } from './anatomy.mjs';
import { gripping, newLayer, pinned } from './doc.mjs';
import { heldBy, level, smooth } from './ground.mjs';
import { nearest } from './overlay.mjs';
import { standOf } from './stand.mjs';
import { lengthOf, rateOf } from './take.mjs';

const RAD = Math.PI / 180;
const bonesDirection = (T, perf, a, b) => perf.bones[b].getWorldPosition(new T.Vector3()).sub(perf.bones[a].getWorldPosition(new T.Vector3())).normalize();
const nearFloor = (perf, i) => perf.bones[i].getWorldPosition(new perf.T.Vector3()).y - standOf(perf).world[i].y;
/** How much of a foot is on the floor: 1 — it stands there, 0 — it is in the air. */
const grounding = (perf, i) => 1 - smooth(nearFloor(perf, i) / perf.height, 0.015, 0.085);

/** How far a foot is over what it can do: 1 — just at its limit. */
const over = (perf, l) => { const { angle, limit, turn } = endOf(perf.T, perf, l); return Math.max(angle / limit, Math.abs(turn) / perf.limits.ankle.turn); };

/** The most of a turn from straight that `fits`, a little less than that: `put(w)` stands the joint at the share `w` of it. */
function most(put, fits) {
  let lo = 0, hi = 1;
  for (let j = 0; j < 11; j++) {
    const mid = (lo + hi) / 2;
    put(mid);
    if (fits()) lo = mid; else hi = mid;
  }
  put(lo * 0.995);
}

// degrees between which a foot is not bent too far but turned the wrong way altogether, and a knee or an elbow comes from its limit over to its usual side
const LOST = [75, 118], OVER = 14;
// A flip at 180 degrees has no reliable axis. A foot past its limit keeps the way it leans and stops at the limit; one that is
// lost fades towards the shin's neutral orientation, levelling the sole close to the floor. It is never lost before its limit.
function ankle(perf, l) {
  const { T } = perf, i = l.end, bone = perf.bones[i], { q: rest, home, turn } = straightOf(T, perf, l);
  const far = over(perf, l);
  if (far <= 1) return;
  const angle = bone.quaternion.angleTo(rest) / RAD, neutral = rest.clone(), from = Math.max(LOST[0], angle / far);
  const lost = smooth(angle, from, Math.min(180, Math.max(LOST[1], from + LOST[1] - LOST[0])));
  const grounded = grounding(perf, i);
  if (grounded > 0 && lost > 0) {
    const above = bone.parent.getWorldQuaternion(new T.Quaternion());
    const delta = above.clone().multiply(rest).multiply(home.clone().invert());
    const flat = above.clone().invert().multiply(level(T, delta)).multiply(home);
    // Keep a believable toe contact when rolling the ankle upright. A completely reversed
    // foot cannot keep both its toe and heel. The ankle then remains the support point.
    if (l.toe >= 0) {
      const base = perf.restWorld[l.toe].clone().sub(perf.restWorld[i]).applyQuaternion(turn);
      const axis = bonesDirection(T, perf, l.end, l.toe);
      const yaw = new T.Quaternion().setFromUnitVectors(base.clone().setY(0).normalize(), axis.clone().setY(0).normalize());
      const toToe = new T.Quaternion().setFromUnitVectors(base.normalize().applyQuaternion(yaw), axis).multiply(yaw);
      const placed = above.invert().multiply(toToe).multiply(home), was = bone.quaternion.clone();
      bone.quaternion.copy(placed);
      if (over(perf, l) < 1) flat.copy(placed);
      bone.quaternion.copy(was);
    }
    neutral.slerp(flat, grounded);
  }
  bone.quaternion.slerp(neutral, lost);
  if (over(perf, l) > 1) {
    const goal = bone.quaternion.clone();
    most(w => bone.quaternion.copy(rest).slerp(goal, w), () => over(perf, l) <= 1);
  }
  bone.updateMatrixWorld(true);
}

/** A knee or an elbow bent against its joint bends the way it can. Just past its limit it only stops there, and the further it went the more of
 *  the way to the other side is taken: a limb does not leap over straight in one frame. In the air it goes there through straight; the more
 *  of the foot is on the floor, the more the knee goes round instead, for a leg that straightens would push the foot into it. */
function unbend(perf, l, against, limit) {
  const { T, bones } = perf, list = [l.upper, l.lower], end = bones[l.end], turns = () => list.map(i => bones[i].quaternion.clone());
  const at = i => bones[i].getWorldPosition(new T.Vector3()), hip = at(l.upper), foot = at(l.end), line = foot.clone().sub(hip).normalize(), low = at(l.lower).distanceTo(foot);
  const aside = () => at(l.lower).sub(hip).projectOnPlane(line);  // where the knee is off the line from the hip to the foot
  const was = turns(), from = aside(), held = end.getWorldQuaternion(new T.Quaternion()), share = (against - limit) / OVER, grounded = l.stands ? grounding(perf, l.end) : 0;
  easeHinges(T, perf, [l]);
  if (share >= 1) return;
  const right = turns(), to = aside(), round = Math.atan2(from.clone().cross(to).dot(line), from.dot(to)), inside = () => againstOf(T, perf, l) <= limit;
  const aim = (i, far, goal) => perf._spin(bones[i], new T.Quaternion().setFromUnitVectors(at(far).sub(at(i)).normalize(), goal.clone().sub(at(i)).normalize()));
  const put = w => {
    list.forEach((i, k) => bones[i].quaternion.slerpQuaternions(was[k], right[k], w));
    bones[l.upper].updateMatrixWorld(true);
    const off = from.clone().lerp(to, w).lerp(from.clone().applyAxisAngle(line, round * w), grounded), long = at(l.lower).distanceTo(hip);
    const knee = hip.clone().add(off).addScaledVector(line, Math.sqrt(Math.max(0, long * long - off.lengthSq())));
    aim(l.upper, l.lower, knee);
    aim(l.lower, l.end, knee.clone().sub(off).addScaledVector(line, Math.sqrt(Math.max(0, low * low - off.lengthSq()))));
    end.quaternion.copy(end.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(held)).normalize();
    end.updateMatrixWorld(true);
  };
  put(share);
  if (!inside()) most(w => put(1 - w), inside);
}

function limitLimb(perf, l, planted) {
  const { T, bones } = perf, leg = l.kind === 'leg', limits = perf.limits[leg ? 'knee' : 'elbow'];
  const { angle } = bendOf(T, perf, l), against = againstOf(T, perf, l);
  if (against > limits.back) unbend(perf, l, against, limits.back);
  // An excessive fold cannot be opened around two fixed ends. Do not move a supporting foot.
  if (angle > limits.bend && !planted) {
    const at = i => bones[i].getWorldPosition(new T.Vector3());
    const b = at(l.lower), axis = b.clone().sub(at(l.upper)).cross(at(l.end).sub(b));
    if (axis.lengthSq() > 1e-14) perf._spin(bones[l.lower], new T.Quaternion().setFromAxisAngle(axis.normalize(), (limits.bend - 0.5 - angle) * RAD));
  }
  if (leg) return ankle(perf, l);
  easeCollar(T, perf, l, [0.845, 0.985]);
  easeWrist(T, perf, l, [0.9, 0.995], 0.99 * perf.limits.wrist.turn);
}

// Distribute excess rotation across neighbouring samples, using actual source times.
// The shortest angle works for q and -q and for a spin through the +/-180 representation boundary.
const fast = (a, b, q) => a[q].angleTo(b[q]) > Math.min(135, Math.max(35, 1800 * (b.t - a.t))) * RAD + 1e-5;
function bridge(rows, cyclic, rest) {
  // For a wrist going from one extreme to the other, the short path can go through
  // a half-turn behind the limit. Pull both towards neutral instead in that case.
  const towards = (a, b, weight) => {
    const left = rest.clone().invert().multiply(a), right = rest.clone().invert().multiply(b);
    if (left.dot(right) * left.w * right.w < 0) a.slerp(rest, Math.min(1, weight * 1.6));
    else a.slerp(b, weight);
  };
  const edges = rows.slice(1).map((b, f) => [rows[f], b, Math.min(110, 1320 * (b.t - rows[f].t)) * RAD]);
  if (cyclic && rows.at(-1).q.angleTo(rows[0].q) < 1e-3) edges.push([rows.at(-1), rows[0], 0]);
  // A fast gesture elsewhere in the take is not a reason to edit this one.
  const active = new Set();
  for (const [a, b] of edges) if (fast(a, b, 'goal')) { active.add(a); active.add(b); }
  if (!active.size) return;
  for (let k = 0; k < 18; k++) {
    let done = true;
    for (const [a, b, step] of edges) {
      if ((a.fixed && b.fixed) || (!active.has(a) && !active.has(b))) continue;
      const angle = a.goal.angleTo(b.goal);
      if (angle < step + 1e-5) continue;
      const w = (1 - step / angle) / (a.fixed || b.fixed ? 1 : 2);
      const old = a.goal.clone();
      if (!a.fixed) towards(a.goal, b.goal, w);
      if (!b.fixed) towards(b.goal, old, w);
      if (!a.fixed) active.add(a);
      if (!b.fixed) active.add(b);
      done = false;
    }
    if (done) break;
    edges.reverse();
  }
}

function limitHead(perf, chain) {
  const { T, bones, rest } = perf;
  const ok = () => {
    const { yaw, bow, limit, local } = headAngles(T, perf, chain), { turn } = perf.limits.neck;
    return yaw <= turn && bow <= limit && local <= turn;
  };
  if (ok()) return;
  // Scale the whole gesture towards bind instead of adding turns around unrelated bone axes.
  const goal = chain.map(i => bones[i].quaternion.clone());
  const pose = w => {
    chain.forEach((i, k) => bones[i].quaternion.copy(rest[i].q).slerp(goal[k], w));
    bones[chain[0]].updateMatrixWorld(true);
  };
  most(pose, ok);
}

// A large rotation between captures also needs keys between frames. Otherwise the source
// and its correction can pass each other on opposite sides of a half turn at slow playback.
function curve(T, rows, changed) {
  const keys = [], euler = new T.Euler();
  const push = (t, q) => {
    euler.setFromQuaternion(q);
    const v = nearest([euler.x / RAD, euler.y / RAD, euler.z / RAD], keys.at(-1)?.v);
    if (!v.every(Number.isFinite)) throw new Error('В клипе есть некорректный поворот кости');
    keys.push({ t, v, e: 'line' });
  };
  function offset(a, b, x) {
    const d = a.q.clone().slerp(b.q, x).invert().multiply(a.goal.clone().slerp(b.goal, x));
    if (!a.auto && !b.auto) return d;
    const auto = (a.auto?.clone() || new T.Quaternion()).slerp(b.auto || new T.Quaternion(), x);
    return d.premultiply(auto).multiply(auto.invert());
  }
  for (let f = 0; f < rows.length; f += 1) {
    const b = rows[f], a = rows[f - 1];
    if (!b.changed && !a?.changed && !rows[f + 1]?.changed) continue;
    if (a && (a.changed || b.changed)) {
      const n = Math.ceil(Math.max(a.q.angleTo(b.q), a.goal.angleTo(b.goal)) / (18 * RAD));
      for (let j = 1; j < n; j += 1) push(a.t + (b.t - a.t) * j / n, offset(a, b, j / n));
    }
    if (b.changed) changed.add(f);
    push(b.t, b.changed ? offset(b, b, 0) : new T.Quaternion());
  }
  return keys;
}

/** One operation for the bench and motion-carry. Count affected frames, not the number of findings. */
export function correctAnatomy(it, prop = null) {
  const { perf, doc, sources } = it, { T, bones } = perf;
  if (!sources.base || !isHuman(perf)) throw new Error('Нужен клип двуногого персонажа с руками и ногами');
  if (doc.layers.some(l => l.anatomy)) throw new Error('Удали прежний слой ограничений перед повторной правкой');
  if (doc.layers.some(l => l.on && l.solo)) throw new Error('Выключи соло слоя перед правкой суставов');
  const duration = lengthOf(it), fps = rateOf(it), frames = Math.round(duration * fps) + 1;
  if (!(duration > 0 && fps > 0 && Number.isFinite(frames))) throw new Error('Проверь длительность и частоту кадров движения');
  const times = Array.from({ length: frames }, (_, f) => f === frames - 1 ? duration : f / fps);
  const chains = Object.entries(perf.rig.limbs).filter(([, l]) => ['arm', 'leg'].includes(l.kind)).map(([key, l]) => {
    const collar = l.kind === 'arm' ? collarOf(perf, l) : -1;
    const indices = [collar, l.upper, l.lower, l.end].filter(i => i >= 0);
    return { key, l, tracks: indices.map(i => ({ i, rows: [] })) };
  });
  const layer = newLayer('Ограничения суставов'), changed = new Set(), head = neckChain(perf);
  if (head.length) chains.push({ key: 'head', tracks: head.map(i => ({ i, rows: [] })) });
  layer.anatomy = true;
  const bad = new Set(), remaining = new Set();
  const { grounds } = perf.check(doc, sources, duration, fps, true);
  for (const c of chains) if (c.l?.stands) {
    c.support = heldBy(grounds, c.key, frames, fps);
    // A stand may cross the seam of a cyclic take. Its first and last sample coincide.
    for (const g of grounds) if (g.limb === c.key && g.b >= frames) c.support.fill(1, 0, g.b - frames + 2);
    if (perf.cyclic && (c.support[0] === 1 || c.support[frames - 1] === 1)) c.support[0] = c.support[frames - 1] = 1;
  }
  times.forEach((t, f) => {
    perf.pose(t, doc, sources);
    const issues = posture(T, perf);
    if (issues.length) bad.add(f);
    const from = times[f - 1] ?? t, to = times[f + 1] ?? t;
    for (const { key, l, tracks, support } of chains) {
      const locked = !l ? Boolean(perf.headAt(t, doc, sources)) :
        // Keep the entire chain unchanged throughout a measured stand, including the toe
        // lever between samples. Turning around the ankle alone displaces a planted toe.
        Boolean(support?.[f] === 1 || (prop && l.kind === 'arm' && (prop.both || prop.side === l.side)) ||
          pinned(doc, key, from, to) || gripping(doc, key, from, to));
      const original = tracks.map(({ i }) => bones[i].quaternion.clone());
      const planted = support && (support[f] > 0 || nearFloor(perf, l.end) < perf.height * 0.025);
      if (!locked && issues.some(x => x.part === key)) {
        if (l) limitLimb(perf, l, planted);
        else limitHead(perf, head);
      }
      tracks.forEach(({ i, rows }, k) => {
        const q = original[k], goal = bones[i].quaternion.clone();
        const fixed = locked || (planted && q.angleTo(goal) < 1e-5);
        const row = { t, q, goal, fixed, auto: perf._alone(i, t)?.clone() };
        if (f && fast(rows[f - 1], row, 'q')) bad.add(f);
        rows.push(row);
      });
    }
  });
  const before = bad.size, none = { layer: null, before, after: before, frames, changed: 0 };
  if (!before) return none;
  const tracks = chains.flatMap(c => c.tracks);
  for (const { l, tracks: chain } of chains) for (const { i, rows } of chain) {
    // Smoothing a proximal bone in isolation can carry the hand or foot far from its
    // intended path. Only bridge terminal turns and neck rotations.
    if (!l || l.end === i) bridge(rows, perf.cyclic, l ? straightOf(T, perf, l).q : perf.rest[i].q);
    rows.forEach(row => { row.changed = row.q.angleTo(row.goal) > 0.001 * RAD; });
    if (!rows.some(r => r.changed)) continue;
    const r = curve(T, rows, changed);
    layer.bones[perf.names[i]] = { r };
  }
  if (!changed.size) return none;
  const preview = { ...doc, layers: [...doc.layers, layer] };
  times.forEach((t, f) => {
    perf.pose(t, preview, sources);
    if (posture(T, perf).length) remaining.add(f);
    for (const track of tracks) {
      const q = bones[track.i].quaternion;
      if (f && fast(track.last, { q, t }, 'q')) remaining.add(f);
      track.last = { q: q.clone(), t };
    }
  });
  const after = remaining.size;
  if (after > before) return none;
  doc.layers.push(layer);
  return { layer, before, after, frames, changed: changed.size };
}
