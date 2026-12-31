// Where the feet of a movement stand, and how such a foot lies on the floor of another figure. The look-over of a clip
// (performer.mjs) and the carrying of a movement onto a character (carry.mjs) ask the same rule, so what is put on the
// floor is what is later judged as standing. three.js comes from the caller.

const DEG = 180 / Math.PI;
export const NEAR = 0.02;  // a toe this near the floor may stand on it, shares of the height
const VARIES = 0.25;       // of its pace: a walk whose steps differ more than this gathers speed or loses it

/** The one speed that all these stands keep to best: a line through every frame of them. A foot that lands or leaves still
 *  goes its own way, and at the ends of a stand such a frame counts the least here and the most in the way from end to end. */
function evenPace(T, stands, fps) {
  const way = new T.Vector3();
  let all = 0;
  for (const full of stands) {
    const list = full.length > 4 ? full.slice(1, -1) : full, mid = (list.length - 1) / 2;
    list.forEach((p, k) => { const t = (k - mid) / fps; way.addScaledVector(p, t); all += t * t; });
  }
  return all ? way.divideScalar(all) : null;
}

/**
 * Where every foot stands: from one touch of the floor to another while it stays low and goes with the floor. A walk
 * made to play in place moves its planted feet back at the pace of the walk: that is not a slide. The pace and the
 * stands are found together, each from the other. A foot that goes against the floor, or much faster than it, is being
 * carried, however low.
 * A person may say himself how fast the floor goes under a clip made to play in place (`told`: frame → metres a second):
 * the stands are the same, but the floor under them goes so. `travels` — it is known to go over the floor by itself, however slowly.
 * @param feet [{ id, rows: [{ point: where its toe is, lift: how high over its rest }] }] by frame; a row that stands gets `stands`
 * @returns { pace, made: the pace the feet themselves tell, over: how far the hips went, speed(rows, f), point(rows, f),
 *   grounds: [{ limb, a, b, from, to, at, goes: how the floor goes under it, went: [x, z] of the toe by frame, fadeIn, fadeOut }] }
 */
export function standsOf(T, feet, hips, { height: h, fps, duration, cyclic = false, told = null, travels = false, front = null }) {
  const n = feet[0]?.rows.length ?? hips.length, near = NEAR * h, pace = new T.Vector3(), turn = n - 1;
  const over = hips.length ? hips[turn].clone().sub(hips[0]).setY(0) : new T.Vector3();
  const point = (rows, f) => (f > turn ? rows[f - turn].point.clone().add(over) : rows[f].point.clone()).setY(0);
  const speed = (rows, f) => (f > 0 && f < n ? point(rows, f).sub(point(rows, f - 1)).multiplyScalar(fps) : null);
  const standing = rows => {
    const own = [], goes = pace.length(), fast = Math.max(1.5 * goes, 0.5 * h);
    const planted = f => { const v = speed(rows, f); return v && v.distanceTo(pace) < fast && v.dot(pace) >= 0.2 * goes * goes; };
    let open = null;
    rows.forEach((r, f) => {
      if (r.lift >= 2 * near || !(planted(f) || planted(f + 1))) { open = null; return; }
      if (r.lift >= near) return;
      if (open) open.b = f; else own.push(open = { a: f, b: f });
    });
    if (cyclic && own.length > 1 && own[0].a === 0 && own.at(-1).b === turn) own.at(-1).b += own.shift().b;  // a stand cut by the end of the cycle is one
    return own;
  };
  const stays = !travels && over.length() / duration < 0.15 * h, said = f => told(f > turn ? f - turn : f);
  if (stays) {
    const low = feet.flatMap(({ rows }) => rows.map((r, f) => (f && r.lift < near && rows[f - 1].lift < near ? speed(rows, f) : null)).filter(Boolean));
    const mid = k => { const v = low.map(s => s[k]).sort((a, b) => a - b); return v[v.length >> 1] || 0; };
    let time = 0;
    if (low.length > 3) pace.set(mid('x'), 0, mid('z'));
    for (let k = 0; k < 6; k += 1) {
      const way = new T.Vector3();
      time = 0;
      feet.forEach(({ rows }) => standing(rows).forEach(g => { way.add(point(rows, g.b)).sub(point(rows, g.a)); time += (g.b - g.a) / fps; }));
      if (time) pace.copy(way.divideScalar(time));
    }
    // feet that rest longer than they go with the floor stand on a floor that rests: a fall or a kick is no walk in place
    if (pace.length() < 0.15 * h || low.filter(v => v.length() < 0.1 * h).length / fps > time) pace.set(0, 0, 0);
    if (pace.length()) pace.copy(evenPace(T, feet.flatMap(({ rows }) => standing(rows).map(g => Array.from({ length: g.b - g.a + 1 }, (_, k) => point(rows, g.a + k)))), fps) || pace);
  }
  const made = pace.clone(), says = Boolean(told && stays), mean = (a, b) => { let sum = 0; for (let f = a; f <= b; f += 1) sum += said(f); return sum / (b - a + 1); };
  // One who gathers speed on the spot has another pace at every step: then each stand goes with its own.
  const stands = feet.map(({ rows }) => standing(rows).map(g => ({ ...g, goes: g.b - g.a > 1 ? point(rows, g.b).sub(point(rows, g.a)).multiplyScalar(fps / (g.b - g.a)) : pace.clone() })));
  const off = stands.flat().filter(g => g.b - g.a > 1).map(g => g.goes.distanceTo(pace)).sort((x, y) => x - y), varies = pace.length() > 0 && off[off.length >> 1] > VARIES * pace.length();
  // the stands are found by the feet alone; where these tell of no pace at all, the figure goes where it looks
  if (says) (pace.length() ? pace : pace.copy(front || new T.Vector3(0, 0, 1)).setY(0).negate()).normalize().multiplyScalar(mean(0, turn));
  // The place of a stand asks for the least change; the way to it and from it is long enough not to jerk the leg.
  const grounds = [];
  feet.forEach(({ id, rows }, i) => {
    stands[i].forEach((g, k) => {
      const goes = says ? pace.clone().normalize().multiplyScalar(mean(g.a, g.b)) : varies ? g.goes : pace;
      for (let f = g.a; f <= g.b; f += 1) rows[f > turn ? f - turn : f].stands = true;
      const at = new T.Vector3();
      for (let f = g.a; f <= g.b; f += 1) at.add(point(rows, f)).addScaledVector(goes, (g.a - f) / fps);
      at.divideScalar(g.b - g.a + 1);
      const before = k ? g.a - stands[i][k - 1].b : cyclic ? g.a + turn - stands[i].at(-1).b : g.a, after = stands[i][k + 1] ? stands[i][k + 1].a - g.b : cyclic ? stands[i][0].a + turn - g.b : turn - g.b;
      const ease = (f, room) => Math.max(0, Math.min(room / fps, Math.max(0.1, 2.5 * point(rows, f).addScaledVector(goes, (g.a - f) / fps).sub(at).length() / h)));
      grounds.push({ limb: id, a: g.a, b: g.b, from: g.a / fps, to: g.b / fps, at: at.toArray(), goes: goes.toArray(),
        went: Array.from({ length: g.b - g.a + 1 }, (_, j) => { const p = point(rows, g.a + j); return [p.x, p.z]; }), fadeIn: ease(g.a, before), fadeOut: ease(g.b, after) });
    });
  });
  return { pace, made, over, grounds, speed, point };
}

// ---- the sole ------------------------------------------------------------------------------------------------------

const BIAS = 15;           // degrees: a sole that stands more askew than this is meant so, it is not how the figure was measured
const FLAT = [6, 14];      // degrees: a standing sole that is less askew along the foot than the first lies flat, from the second on it goes as in the movement
const EDGE = [25, 45];     // the same to a side: an ankle gives so far, from the second on the foot does not stand, it lies
const TOE = 60;            // degrees a toe may bend up against its foot
export const SHIN = [0.4, 0.65];  // how upright a shin is over a foot that carries: who lies or kneels does not stand on his feet
const CALM = 60;           // degrees a second: a foot that turns faster only passes through this angle
const EASE = 0.1;          // seconds a foot takes to come to the floor and to leave it

export const smooth = (x, a, b) => { const k = Math.min(1, Math.max(0, (x - a) / (b - a))); return k * k * (3 - 2 * k); };
const middle = list => { const v = [...list].sort((a, b) => a - b); return v.length ? (v[(v.length - 1) >> 1] + v[v.length >> 1]) / 2 : 0; };

/**
 * How the soles of a movement are askew where its feet stand: { limb: turn that lays the sole flat, in the space of the foot at
 * rest }. A camera takes the top of a boot for its sole, another skeleton stands on a foot of another shape: whatever the
 * reason, a sole that stands is flat on the floor, and what is missing is the same through the whole clip.
 * @param feet [{ id, rows: [{ lift, turn: how the foot is turned from its rest, a quaternion of the world }] }]
 */
export function soleBias(T, feet, { height, fps }) {
  const out = {}, up = new T.Vector3(0, 1, 0);
  for (const { id, rows } of feet) {
    const lies = rows.filter((r, f) => {
      const next = rows[Math.min(rows.length - 1, f + 1)], last = rows[Math.max(0, f - 1)], gap = Math.max(1, Math.min(rows.length - 1, f + 1) - Math.max(0, f - 1));
      return r.lift < 2 * NEAR * height && last.turn.angleTo(next.turn) * DEG * fps / gap < CALM;
    }).map(r => up.clone().applyQuaternion(r.turn.clone().invert())).filter(v => v.angleTo(up) * DEG < BIAS);
    if (lies.length < Math.max(3, 0.15 * fps)) continue;
    const at = new T.Vector3(...['x', 'y', 'z'].map(c => middle(lies.map(v => v[c])))).normalize();
    out[id] = new T.Quaternion().setFromUnitVectors(up, at);
  }
  return out;
}

/** The same turn with its up straight up: a sole that is level, looking where it looked. */
export const level = (T, turn) => { const up = new T.Vector3(0, 1, 0); return new T.Quaternion().setFromUnitVectors(up.clone().applyQuaternion(turn), up).multiply(turn); };

/** The same turn with the toe no lower than the ankle: so a foot lies under one who lies on his face. */
export function laidDown(T, turn, front) {
  const way = front.clone().applyQuaternion(turn), along = way.clone().setY(0);
  return way.y < 0 && along.length() > 1e-3 ? new T.Quaternion().setFromUnitVectors(way, along.normalize()).multiply(turn) : turn.clone();
}

/** The turn of a foot that stands. Nobody stands on the edge of his sole: a side of it that is up comes down, as far as an ankle
 *  gives. Along the foot a sole a little askew lies flat, one that rolls over its toe or its heel goes on as it did. */
export function laidFlat(T, turn, front) {
  const along = front.clone().applyQuaternion(turn), left = new T.Vector3(0, 1, 0).cross(front).applyQuaternion(turn), even = new T.Vector3(0, 1, 0).cross(along);
  const by = even.length() > 0.3 ? new T.Quaternion().setFromUnitVectors(left, even.normalize()) : new T.Quaternion(), angle = 2 * Math.acos(Math.min(1, Math.abs(by.w))) * DEG;
  const stood = turn.clone().premultiply(by.slerp(new T.Quaternion(), smooth(angle, ...EDGE))), flat = level(T, stood);
  return stood.clone().slerp(flat, 1 - smooth(stood.angleTo(flat) * DEG, ...FLAT));
}

/** The toe of a foot whose heel is off the floor stays on it: how the toe is turned from its rest. `foot`, `toe` — how they are turned. */
export function toeDown(T, foot, toe, front) {
  if (front.clone().applyQuaternion(foot).y > 0) return foot.clone();  // on the heel the toe goes with the foot
  const flat = level(T, toe), off = foot.angleTo(flat) * DEG;
  return off > TOE ? foot.clone().slerp(flat, TOE / off) : flat;
}

const RESTS = 0.3;         // seconds: a heel that lands and a toe that leaves take less, a foot that stays so longer stands so
const ASKEW = { heel: 4, toe: 4, edge: 8 };  // degrees a standing sole may be off the floor by: its toe up, its heel up, a side of it up
const RISEN = 12;          // degrees: a heel that is higher than this is lifted on purpose

/**
 * Where a foot carries the figure and its sole does not lie on the floor: on the heel, with the heel hanging a finger over
 * it, or on an edge: [{ kind: 'heel' | 'toe' | 'edge', a, b, angle, limit }]. Neither a slide nor a depth tells of it: the
 * heel is in the floor by a finger, the toe is over it, and all stays in place.
 * @param rows [{ turn: how the foot is turned from its rest, low: how high its lowest end is, shin: how upright the shin is, 0…1, slip: how fast it goes over the floor }] by frame
 */
export function askewStands(T, rows, front, { height, fps }) {
  const left = new T.Vector3(0, 1, 0).cross(front), up = (v, q) => Math.asin(Math.max(-1, Math.min(1, v.clone().applyQuaternion(q).y))) * DEG, out = [];
  const carries = rows.map(r => r.low < NEAR * height && r.shin > SHIN[1] && r.slip < 0.15 * height), ahead = rows.map(r => up(front, r.turn)), aside = rows.map(r => Math.abs(up(left, r.turn)));
  const look = (kind, of, most = Infinity) => {
    for (let a = 0, b; a < rows.length; a = b + 1) {
      b = a;
      while (b < rows.length && carries[b] && of(b) > ASKEW[kind]) b += 1;
      const list = rows.slice(a, b).map((_, k) => of(a + k)), angle = Math.max(...list);
      if (b - 1 - a >= RESTS * fps && angle < most) out.push({ kind, a, b: b - 1, angle, limit: ASKEW[kind] });
    }
  };
  look('heel', f => ahead[f]); look('toe', f => -ahead[f], RISEN); look('edge', f => aside[f]);
  return out;
}

/** How much a foot belongs to the floor, 0…1 by frame: whole while it stands, eased before it lands and after it leaves. */
export function heldBy(grounds, limb, n, fps) {
  const out = new Float32Array(n), room = Math.max(1, Math.round(EASE * fps));
  for (const g of grounds.filter(x => x.limb === limb)) for (let f = Math.max(0, g.a - room); f <= Math.min(n - 1, g.b + room); f += 1) out[f] = Math.max(out[f], smooth(1 - Math.max(g.a - f, f - g.b, 0) / (room + 1), 0, 1));
  return out;
}
