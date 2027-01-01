// The feet of a carried movement on the floor of the character. Equal turns and equal reach bring a foot near its place
// and never quite to it: the sole of a standing foot comes askew by some degrees, the heel in the floor and the toe over
// it, and the figure seems to stand on its heels. Here a foot keeps what the floor sees of it: how high its sole is over
// the floor, where it stands, and that a sole which stands is flat. A heel goes up over the toe, a toe over the heel, as in
// the movement; the hips stand as high over a planted foot as the leg is bent. three.js comes from the caller.
import { heldBy, laidDown, laidFlat, level, SHIN, smooth, soleBias, standsOf, toeDown } from './ground.mjs';
import { standOf } from './stand.mjs';
import { soleOf } from './weight.mjs';

const HIGH = [0.005, 0.03]; // over the floor, shares of the height: lower the floor tells where the foot is, higher the hip does
const DRIFT = 0.03;         // a foot that goes farther than this while it stands shuffles in truth, shares of the height;
const STRIDE = 0.07;        // in a walk made to play in place, from the even pace of its floor: nobody walks quite evenly
const SHIFT = 0.05;         // so far the hips may go up or down for their feet, shares of the height
const UNDER = 0.01;         // a movement that counts its height from another floor is put on this one, shares of the height
const LEAD = 0.1;           // seconds a foot takes to come to its place and to leave it
const SWING_ROOM = 0.015;  // ankle height we can trade for keeping the swing angle, as a share of height
const STRAIGHT = 0.9995;    // of its length a leg reaches at most

const quantile = (list, k) => Float32Array.from(list).sort()[Math.floor((list.length - 1) * k)] ?? 0;

/** The sole from the heel to the ball: what a movement tells of, for it has no shoes. */
const innerOf = (sole, toBall, ankle) => {
  if (!toBall || toBall.length() < 1e-4) return sole;
  const long = toBall.length(), some = sole.filter(s => s.p.clone().sub(ankle).dot(toBall) / long < 1.05 * long);
  return some.length > 3 ? some : sole;
};

/**
 * @param from, to the figure that moves and the character, Performers
 * @param pairs [{ id: 'legL', a: its limb in `from`, b: its limb in `to`, align: turn between the two rest poses of the foot, share: of their lengths }]
 * @param face how the movement is turned to look where the character looks
 * @param scale of the way of the hips
 * `see(f)` is called with `from` in the pose of every frame in turn, then `read()` once. `put(f)` places the feet of `to`,
 * whose body is in the pose of the frame with the hips `hips[f]` higher; after a first round of it `settle()` tells how
 * high the hips go and where each foot stays, and a second round is the result. A movement that is `cyclic` has itself before
 * its first frame and after its last one: a foot that stands over the seam stands once, and the end goes on as the beginning.
 */
export function feetOnFloor(T, { from, to, pairs, face, scale, n, fps, duration, cyclic = false }) {
  const V = () => new T.Vector3(), stoodA = standOf(from), stoodB = standOf(to), back = face.clone().invert(), h = to.height, own = from.height, flat = !from.onFour && !to.onFour, beasts = from.onFour && to.onFour;
  const way = [], tall = [], hips = new Float32Array(n), asks = Array.from({ length: n }, () => []);
  const last = n - 1, lap = V(), rounds = f => (!cyclic ? 0 : f < 0 ? -1 : f > last ? 1 : 0), inClip = f => f - rounds(f) * last;  // a frame before the first or after the last one
  const around = (list, moved) => (cyclic ? [...list.slice(0, last).map(x => moved(x, -1)), ...list, ...list.slice(1).map(x => moved(x, 1))] : list), first = cyclic ? last : 0;
  const placeOf = (perf, i) => perf.bones[i].getWorldPosition(V()), turnOf = (perf, i) => perf.bones[i].getWorldQuaternion(new T.Quaternion()).multiply(standOf(perf).turn[i].clone().invert());
  const feet = pairs.map(({ id, a, b, align, share }) => {
    const A = stoodA.world[a.end], B = stoodB.world[b.end], tip = a.toe >= 0 ? stoodA.world[a.toe] : A.clone().addScaledVector(from.front, 0.1 * own);
    const heel = A.clone().addScaledVector(tip.clone().sub(A).setY(0), -0.35).setY(tip.y), span = (i, k) => to.restWorld[i].distanceTo(to.restWorld[k]);
    const sole = soleOf(T, to, b);
    return { id, a, b, align, share, rows: [], ends: beasts ? [tip.clone().sub(A)] : [tip.clone().sub(A), heel.sub(A)], sole, inner: innerOf(sole, b.toe >= 0 ? stoodB.world[b.toe].clone().sub(B).setY(0) : null, B), ankle: B, long: STRAIGHT * (span(b.upper, b.lower) + span(b.lower, b.end)),
      knuckle: b.toe >= 0 ? stoodB.world[b.toe].clone().sub(B) : null, plan: [], held: null, tips: [], stays: [] };
  });

  /** From the ankle of the character to a point of its sole, for these turns of the foot and the toe. */
  const ofToe = (one, i) => { for (let k = i; k >= 0 && k !== one.b.end; k = to.parentOf[k]) if (one.b.toes.includes(k)) return stoodB.world[k].clone().sub(one.ankle); return null; };
  const pointOf = (one, { i, p }, foot, toe) => { const from = ofToe(one, i); return from ? p.clone().sub(one.ankle).sub(from).applyQuaternion(toe).add(from.applyQuaternion(foot)) : p.clone().sub(one.ankle).applyQuaternion(foot); };
  /** How high the ankle is when the lowest point of the sole just touches the floor. */
  const touching = (one, foot, toe, points = one.sole) => points.reduce((y, s) => Math.max(y, s.p.y - pointOf(one, s, foot, toe).y), -Infinity);
  const upright = r => smooth(r.shin, ...SHIN);
  const tipOf = (one, foot) => (one.knuckle || V()).clone().applyQuaternion(foot);

  /** How high every sole of the movement is over the place it has at rest. */
  const measure = () => feet.forEach(one => one.rows.forEach(r => { r.lift = Math.min(...one.ends.map(v => r.ankle.y - stoodA.world[one.a.end].y + v.clone().applyQuaternion(r.turn).y - v.y)); }));
  /** The floor of the movement: where the lowest foot is while the body stands as tall as it does in this clip. The feet of one who
   *  falls or lies turn any way, and a toe in the floor would lift the whole movement. */
  const floorOf = () => {
    const low = tall.map((_, f) => Math.min(...feet.map(one => one.rows[f].lift))), most = Math.min(1, quantile(tall, 0.9)), stood = low.filter((_, f) => tall[f] > 0.95 * most);
    const under = quantile(most > 0.75 && stood.length ? stood : low, 0.05);
    return Math.abs(under) > UNDER * own ? under : 0;
  };

  return {
    hips,
    see(f) {
      way.push(placeOf(from, from.rig.hips));
      tall.push(way[f].y / stoodA.world[from.rig.hips].y);
      for (const one of feet) {
        const { upper, lower, end, toe } = one.a, turn = turnOf(from, end), ankle = placeOf(from, end);
        one.rows.push({ turn, toe: toe >= 0 ? turnOf(from, toe) : turn.clone(), ankle, point: toe >= 0 ? placeOf(from, toe) : ankle.clone().add(one.ends[0].clone().applyQuaternion(turn)), leg: ankle.distanceTo(placeOf(from, upper)), shin: (placeOf(from, lower).y - ankle.y) / from.restWorld[lower].distanceTo(from.restWorld[end]) });
      }
    },
    read() {
      measure();
      let under = floorOf();
      if (flat) {
        const bias = soleBias(T, feet.map(one => ({ id: one.id, rows: one.rows.map(r => ({ turn: r.turn, lift: r.lift - under })) })), { height: own, fps });
        for (const one of feet) if (bias[one.id]) one.rows.forEach(r => { r.turn.multiply(bias[one.id]); r.toe.multiply(bias[one.id]); });
        measure();
        under = floorOf();
      }
      hips.fill(-under * scale);
      feet.forEach(one => one.rows.forEach(r => { r.lift -= under; }));
      if (cyclic) lap.copy(way[last]).sub(way[0]).setY(0);
      const long = feet.map(one => ({ id: one.id, rows: around(one.rows, (r, k) => ({ ...r, point: r.point.clone().addScaledVector(lap, k) })) }));
      const { grounds: found, pace, point } = standsOf(T, long, around(way, (p, k) => p.clone().addScaledVector(lap, k)), { height: own, fps, duration: cyclic ? 3 * duration : duration });
      const grounds = found.map(g => ({ ...g, a: g.a - first, b: g.b - first })), turned = q => face.clone().multiply(q).multiply(back), carried = v => v.applyQuaternion(face).multiplyScalar(scale);
      feet.forEach((one, i) => {
        const { rows } = long[i];
        one.held = heldBy(grounds, one.id, n, fps).map((w, f) => w * upright(one.rows[f]));
        // where the toe goes while it stands: with the floor, and as far as it shuffles in truth
        one.stands = grounds.filter(g => g.limb === one.id).map(g => {
          const goes = V().fromArray(g.goes), off = f => point(rows, f + first).addScaledVector(goes, (g.a - f) / fps).sub(V().fromArray(g.at)), shuffles = rows.slice(g.a + first, g.b + first + 1).some((_, k) => off(g.a + k).length() > (pace.length() ? STRIDE : DRIFT) * own);
          return { ...g, goes: f => carried((shuffles ? off(f) : V()).addScaledVector(goes, (f - g.a) / fps)) };
        });
        one.plan = one.rows.map((r, f) => {
          const w = one.held[f], turn = turned(r.turn), toe = turned(r.toe), foot = flat ? turn.clone().slerp(laidFlat(T, turn, to.front), w) : turn;
          return { foot: foot.clone().multiply(one.align), toe: toe.clone().slerp(toeDown(T, foot, toe, to.front), w).multiply(one.align), lift: r.lift * scale * (1 - w), near: Math.max(w, 1 - smooth(r.lift / own, ...HIGH)), leg: Math.min(one.long, r.leg * one.share) };
        });
      });
    },
    put(f) {
      asks[f] = [];
      for (const one of feet) {
        const { lift, near, leg } = one.plan[f], { b } = one, w = one.held[f], goal = placeOf(to, b.end), stays = one.stays[f];
        // how high the ankle is over a sole that is `lift` over the floor; near it the ball and the heel count, the tip of a shoe
        // only keeps out of the floor
        const over = (q, t) => Math.max(touching(one, q, t), goal.y + (touching(one, q, t, one.inner) + lift - goal.y) * near);
        // A shoe is larger than the foot of the movement, and one that passes low and askew would bend the knee for itself.
        // It goes over the floor more level instead, and the leg stays as long as in the movement; the foot of one who lies
        // on his face stretches along the floor
        let foot = one.plan[f].foot, toe = one.plan[f].toe, high = over(foot, toe);
        if (w < 1 && high > goal.y) {
          const up = upright(one.rows[f]), flat = [foot, toe].map(q => laidDown(T, q, to.front).slerp(level(T, q), up)), at = k => [foot.clone().slerp(flat[0], k), toe.clone().slerp(flat[1], k)];
          // Let the ankle rise a little before turning the foot. A tiny height difference can
          // otherwise ask for a large turn where levelling barely changes the sole height.
          const room = SWING_ROOM * h;
          let a = 0, b = 1;
          for (let k = 0; k < 6; k += 1) { const mid = (a + b) / 2; if (over(...at(mid)) - goal.y > room * mid) a = mid; else b = mid; }
          [foot, toe] = at(b * (1 - w));
          high = over(foot, toe);
        }
        goal.y = high;
        if (stays) { const at = goal.clone().add(tipOf(one, foot)); goal.x += (stays.x - at.x) * w; goal.z += (stays.z - at.z) * w; }
        to.solveLimb(b, goal);
        for (const [i, q] of [[b.end, foot], ...b.toes.map(k => [k, toe])]) {
          const bone = to.bones[i];
          bone.quaternion.copy(bone.parent.getWorldQuaternion(new T.Quaternion()).invert().multiply(q).multiply(stoodB.turn[i])).normalize();
          bone.updateMatrixWorld(true);
        }
        one.tips[f] = goal.clone().add(tipOf(one, foot));
        // a leg over a planted foot is as long as in the movement: how much higher the hips would have to be. A straight one
        // tells it best, a bent one hardly shows a centimetre
        const hip = placeOf(to, b.upper), aside = Math.hypot(hip.x - goal.x, hip.z - goal.z), up = d => goal.y + Math.sqrt(Math.max(0, d * d - aside * aside)) - hip.y;
        // (a beast stands on bent legs, each kind in its own way: its hips only come down when a paw would not reach the floor)
        if (w > 0) asks[f].push({ w: w / (0.02 + 1 - leg / one.long), by: beasts ? 0 : up(leg), most: w > 0.5 ? up(one.long) : Infinity });
      }
    },
    settle() {
      const reach = Math.round(LEAD * fps * 1.5), bell = Array.from({ length: 2 * reach + 1 }, (_, i) => [i - reach, Math.exp(-0.5 * ((i - reach) / (reach / 2)) ** 2)]), limit = SHIFT * h, clamp = v => Math.min(limit, Math.max(-limit, v));
      const rows = asks.map(list => { const all = list.reduce((s, a) => s + a.w, 0); return { w: Math.min(1, all), by: all ? clamp(Math.min(list.reduce((s, a) => s + a.w * a.by, 0) / all, ...list.map(a => a.most))) : 0 }; });
      const base = hips[0], soft = rows.map((_, f) => { let s = 0, all = 0.05; for (const [k, v] of bell) { const r = rows[inClip(f + k)]; if (r) { s += v * r.w * r.by; all += v * r.w; } } return s / all; });
      soft.forEach((v, f) => { hips[f] = base + v; });
      const lapHere = lap.clone().applyQuaternion(face).multiplyScalar(scale);
      for (const one of feet) {
        const tip = f => one.tips[inClip(f)].clone().addScaledVector(lapHere, rounds(f)), nearest = new Float32Array(n).fill(Infinity), lead = Math.ceil(LEAD * fps);
        for (const g of one.stands) {
          const at = V();
          for (let f = g.a; f <= g.b; f += 1) at.add(tip(f)).sub(g.goes(f));
          at.divideScalar(g.b - g.a + 1);
          for (let f = Math.max(0, g.a - lead); f <= Math.min(n - 1, g.b + lead); f += 1) {
            const inside = Math.min(g.b, Math.max(g.a, f)), far = Math.abs(f - inside);
            if (far < nearest[f]) { nearest[f] = far; one.stays[f] = at.clone().add(g.goes(inside)).sub(tip(inside)).add(one.tips[f]); }
          }
        }
      }
    },
  };
}
