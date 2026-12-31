// How a hand holds a handle: it lies in the palm, against the skin, a little askew; every finger is bent joint by joint
// inside what a joint can do until the skin of its phalanges lies on the handle and goes into it no deeper than flesh
// gives way; the thumb closes over from the other side. The same law for a paw and a human hand: all sizes are
// those of the hand itself. The law and its numbers were found before, on holds of weapons, by a solver of the owner's that
// works in a 3D editor; this is the same one for the screen. No scene: three.js comes from the caller.
import { atRest, lineOf } from './girth.mjs';

const RAD = Math.PI / 180;
const PALM = 1.35;                                     // a palm is wider than its knuckles are apart
const ALONG = 0.66;                                    // a handle lies no nearer to the wrist than this, of the way to the knuckles; a thin one goes on until it is at them
const TILT = 15 * RAD;                                 // across the palm, the end at the thumb is nearer to the fingers
const SAME = 0.085;                                    // metres: the width of a hand whose millimetres the numbers below are
const FLEX = [[-20, 90], [0, 105], [-5, 85]];           // degrees a finger bends in its three joints
const THUMB = [[-30, 80], [-45, 45], [-10, 60], [-10, 80]];  // the thumb: at its root there and aside, then its two joints
const SPREAD = { index: 2, middle: 0, ring: -2, pinky: -4 };
// mm flesh gives way; the price of going into the handle; degrees before the end of a joint and their price; the last joint goes
// with the middle one; how much the thumb wants its place; the price of flesh torn off the flesh before it and of a tip that is
// left on the side of the palm: a fist beside a handle touches it too, but does not hold
const GIVES = 1, HARD = 400, EASY = 15, COMFORT = 0.02, TIP = 0.002, PULL = 0.1, TORN = 1, ROUND = 60;
const TOUCHES = [0.3, 1, 2];                           // a hand that holds is seen by the tips of its fingers: they lie on the handle first
const SLICES = 3, SLICE = 14;                          // a phalanx is felt in so many places along it, by so many points of skin in each

/** The palm of a hand at rest, in the scene: { bone, side, along: from the wrist to the knuckles, across: to the side of the thumb,
 *  out: from the palm, wide, dir: the way a handle goes there, to the thumb, lies(r, broad): the middle of a handle that is `r` thick
 *  towards the palm and `broad` along the hand, halves of it }. */
export function palmOf(T, perf, side) {
  const limb = perf.rig.limbs[`arm${side}`], F = perf.rig.fingers[side] || {}, wrist = limb && perf.restWorld[limb.end];
  if (!limb) return null;
  const first = F.index || F.middle, last = F.pinky || F.ring;
  let along, across, wide, reach;
  if (first && last && first !== last) {
    const [a, b] = [first, last].map(list => perf.restWorld[list[0]]);
    along = a.clone().add(b).multiplyScalar(0.5).sub(wrist); reach = along.length(); across = a.clone().sub(b); wide = across.length() * PALM;
  } else {  // a hand without fingers: it goes on along the forearm, its thumb looks ahead
    along = wrist.clone().sub(perf.restWorld[limb.lower]); across = perf.front.clone(); wide = 0.05 * perf.height; reach = wide;
  }
  along.normalize(); across.addScaledVector(along, -across.dot(along)).normalize();
  const out = along.clone().cross(across).multiplyScalar(side === 'L' ? 1 : -1).normalize();
  const own = [limb.end, ...Object.entries(F).filter(([name]) => name !== 'thumb').map(([, list]) => list[0])], skin = [], v = new T.Vector3();
  if (perf.skinned) for (const i of own) {
    const cloud = perf.skin.get(i) || [];
    for (let k = 0; k < cloud.length; k += 3) { v.set(cloud[k], cloud[k + 1], cloud[k + 2]).sub(wrist); if (Math.abs(v.dot(across)) < 0.35 * wide) skin.push([v.dot(along), v.dot(out)]); }
  }
  const flesh = GIVES * wide / SAME / 1000, seat = broad => Math.max(ALONG * reach, reach - broad);
  // the handle lies on the highest of the skin under it; a palm may hang on the first bones of the fingers as well as on the hand
  const height = broad => { const under = skin.filter(([far]) => Math.abs(far - seat(broad)) < Math.max(0.15 * wide, broad)).map(([, high]) => high).sort((a, b) => a - b); return under.length > 8 ? under[Math.floor(under.length * 0.9)] : 0.2 * wide; };
  return { side, bone: limb.end, along, across, out, wide, dir: across.clone().multiplyScalar(Math.cos(TILT)).addScaledVector(along, Math.sin(TILT)), lies: (r, broad) => wrist.clone().addScaledVector(along, seat(broad)).addScaledVector(out, height(broad) + r - flesh) };
}

/** How far a place is from the skin of a bar, less than nothing — inside: `y`, `z` from its middle, `half` of it there and there, `edge`: how round its edges are. */
function offBar(y, z, [hy, hz], edge) {
  const a = Math.abs(y) - hy + edge, b = Math.abs(z) - hz + edge;
  return Math.hypot(Math.max(a, 0), Math.max(b, 0)) + Math.min(Math.max(a, b), 0) - edge;
}

/** The phalanges of a finger at rest: { bone, joint: its matrix, turn: how it is turned there, curl, fan: its axes, bent: how far it is
 *  bent as it is, slices: its flesh from the root to the tip, { skin: points of it, mid, thick } in its own space }. The skin is what
 *  holds, and it need not lie round its bone: of a paw it is far from there. */
function phalanges(T, perf, chain, wrist, wide) {
  const known = chain.filter(i => perf.fingerAxes.get(i) && !perf.fingerAxes.get(i).last).slice(0, 3);
  let before = perf.restWorld[known[0]]?.clone().sub(wrist).normalize();
  return known.map(i => {
    const { curl, fan } = perf.fingerAxes.get(i), q = perf.restTurn[i], [from, dir] = lineOf(T, perf, i), cloud = (perf.skinned && perf.skin.get(i)) || [], next = chain[chain.indexOf(i) + 1];
    const axis = curl.clone().applyQuaternion(q), flat = v => v.clone().addScaledVector(axis, -v.dot(axis)).normalize(), p = flat(before), d = flat(dir), bent = Math.atan2(p.clone().cross(d).dot(axis), p.dot(d)) / RAD;
    before = dir;
    const joint = new T.Matrix4().compose(from, q, new T.Vector3(1, 1, 1)), home = joint.clone().invert(), points = [], slices = [];
    for (let k = 0; k < cloud.length; k += 3) { const at = new T.Vector3(cloud[k], cloud[k + 1], cloud[k + 2]); points.push({ at, far: at.clone().sub(from).dot(dir) }); }
    points.sort((a, b) => a.far - b.far);
    for (let k = 0; k < SLICES; k += 1) {
      const own = points.slice(Math.floor(points.length * k / SLICES), Math.floor(points.length * (k + 1) / SLICES)).map(x => x.at);
      if (own.length < 6) {  // no skin to feel with: a finger as fingers are
        const long = next !== undefined ? perf.restWorld[next].distanceTo(from) : 0.25 * wide, mid = from.clone().addScaledVector(dir, long * (k + 0.5) / SLICES).applyMatrix4(home);
        slices.push({ skin: [mid], mid, thick: 0.1 * wide, bare: 0.1 * wide });
        continue;
      }
      const mid = own.reduce((s, v) => s.add(v), new T.Vector3()).divideScalar(own.length), thick = own.reduce((s, v) => s + v.clone().sub(mid).addScaledVector(dir, -v.clone().sub(mid).dot(dir)).length(), 0) / own.length;
      slices.push({ skin: Array.from({ length: Math.min(SLICE, own.length) }, (_, m) => own[Math.floor(m * own.length / Math.min(SLICE, own.length))].clone().applyMatrix4(home)), mid: mid.applyMatrix4(home), thick, bare: 0 });
    }
    return { bone: i, joint, curl, fan, bent, slices };
  });
}

const steps = ([lo, hi], step) => Array.from({ length: Math.floor((hi - lo) / step + 1e-6) + 1 }, (_, k) => lo + k * step);
const ease = (deg, [lo, hi]) => COMFORT * (Math.max(0, deg - hi + EASY) ** 2 + Math.max(0, lo + EASY - deg) ** 2);

/**
 * The hand closed round a bar: Map(bone → its own turn). `bar`: { at, dir, y, z: where its middle is, the way it goes and the two
 * axes of its section in the scene, with the figure at rest, half: [along y, along z], edge: how round
 * its edges are, of a round one as much as half of it }. Null for a hand without fingers.
 */
export function closeRound(T, perf, side, bar) {
  const F = perf.rig.fingers[side] || {}, palm = palmOf(T, perf, side);
  if (!palm || !Object.values(F).flat().length) return null;
  return atRest(perf, () => {
    const wrist = perf.restWorld[palm.bone], mm = SAME * 1000 / palm.wide, out = new Map(), v = new T.Vector3(), p = new T.Vector3(), sign = side === 'L' ? 1 : -1, fingers = [];
    const off = (s, M) => { let least = Infinity; for (const at of s.skin) { v.copy(at).applyMatrix4(M).sub(bar.at); least = Math.min(least, offBar(v.dot(bar.y), v.dot(bar.z), bar.half, bar.edge)); } return (least - s.bare) * mm; };  // how far the flesh is from the handle, in the millimetres of a human hand
    const price = d => HARD * Math.max(0, -d - GIVES) ** 2, spin = (axis, deg) => new T.Matrix4().makeRotationFromQuaternion(about(axis, deg));
    // the root of a phalanx stays with the flesh before it. A joint that is far from it carries it away and tears the skin: such a finger bends less
    const torn = (s, q) => { const { mid, thick } = s.slices[0]; return TORN * Math.max(0, p.copy(mid).applyQuaternion(q).distanceTo(mid) - thick) ** 2 * mm * mm; };
    const high = Math.hypot(palm.out.dot(bar.y) * bar.half[0], palm.out.dot(bar.z) * bar.half[1]), short = (s, M) => ROUND * Math.min(1.5, Math.max(0, -p.copy(s.slices.at(-1).mid).applyMatrix4(M).sub(bar.at).dot(palm.out) / high)) ** 2;
    const about = (axis, deg) => new T.Quaternion().setFromAxisAngle(axis, deg * RAD), links = list => list.map((s, k) => (k ? list[k - 1].joint.clone().invert().multiply(s.joint) : s.joint));
    const keep = (s, ...turns) => { const q = perf.rest[s.bone].q.clone(); turns.forEach(([axis, deg]) => q.multiply(about(axis, deg))); out.set(s.bone, q); };

    for (const [name, chain] of Object.entries(F)) {
      if (name === 'thumb') continue;
      const list = phalanges(T, perf, chain, wrist, palm.wide), rel = links(list), n = list.length;
      if (!n) continue;
      const cost = (f, k, M) => (k === n - 1 ? short(f, M) : 0) + f.slices.reduce((sum, s, m) => { const d = off(s, M); return sum + price(d) + (k > 0 || m > 0 ? TOUCHES[k] * Math.max(0, d) ** 2 : 0); }, 0);
      const turnsOf = (k, step) => steps(FLEX[k], step).map(deg => ({ deg, more: ease(deg, FLEX[k]) + torn(list[k], about(list[k].curl, deg - list[k].bent)), M: spin(list[k].curl, deg - list[k].bent) }));
      const root = turnsOf(0, 3), middle = n > 1 ? turnsOf(1, 4) : [null], tip = n > 2 ? turnsOf(2, 4) : [null], fan = spin(list[0].fan, (SPREAD[name] || 0) * sign);
      let best = Infinity, bend = null;
      for (const a of root) {
        const A = rel[0].clone().multiply(a.M).multiply(fan), first = a.more + cost(list[0], 0, A);
        for (const b of first < best ? middle : []) {
          const B = b && A.clone().multiply(rel[1]).multiply(b.M), second = first + (b ? b.more + cost(list[1], 1, B) : 0);
          for (const c of second < best ? tip : []) {
            const whole = second + (c ? c.more + TIP * (c.deg - 0.67 * b.deg) ** 2 + cost(list[2], 2, B.clone().multiply(rel[2]).multiply(c.M)) : 0);
            if (whole < best) { best = whole; bend = [a.deg, b?.deg, c?.deg]; }
          }
        }
      }
      let M = null;
      list.forEach((s, k) => {
        keep(s, [s.curl, bend[k] - s.bent], ...(k ? [] : [[s.fan, (SPREAD[name] || 0) * sign]]));
        M = (M ? M.multiply(rel[k]) : rel[k].clone()).multiply(spin(s.curl, bend[k] - s.bent));
        if (!k) M.multiply(fan); else fingers.push({ name, k, at: s.slices.map(x => ({ mid: x.mid.clone().applyMatrix4(M), thick: x.thick * mm })) });
      });
      chain.filter(i => !out.has(i)).forEach(i => out.set(i, perf.rest[i].q.clone()));  // the ends of the fingers go as they are
    }

    if (F.thumb) {
      const list = phalanges(T, perf, F.thumb, wrist, palm.wide), rel = links(list), over = fingers.find(f => f.name === 'index' && f.k === 1) || fingers[0];
      const goal = over && over.at[1].mid.clone(), away = goal && goal.clone().sub(bar.at).addScaledVector(bar.dir, -goal.clone().sub(bar.at).dot(bar.dir)).normalize();
      if (goal) goal.addScaledVector(away, over.at[1].thick / mm);
      const worth = deg => {
        let sum = 0, M = null;
        list.forEach((s, k) => {
          const turn = k ? deg[k + 1] : deg[0];
          M = (M ? M.multiply(rel[k]) : rel[k].clone()).multiply(spin(s.curl, turn));
          if (!k) M.multiply(spin(s.fan, deg[1] * sign));
          s.slices.forEach((x, m) => {
            const d = off(x, M);
            if (!k) { if (m === SLICES - 1) sum += HARD * Math.max(0, -d - 4) ** 2; return; }  // its root is soft: the handle presses into it
            let near = d;
            p.copy(x.mid).applyMatrix4(M);
            for (const f of fingers) for (const q of f.at) { const g = p.distanceTo(q.mid) * mm - x.thick * mm - q.thick; sum += price(g); near = Math.min(near, g); }
            sum += price(d) + (k === list.length - 1 || m > 0 ? Math.max(0, near) ** 2 : 0);
          });
          if (k === list.length - 1 && goal) sum += PULL * (p.copy(s.slices[1].mid).applyMatrix4(M).distanceTo(goal) * mm) ** 2;
        });
        list.forEach((s, k) => { sum += torn(s, k ? about(s.curl, deg[k + 1]) : about(s.curl, deg[0]).multiply(about(s.fan, deg[1] * sign))); });
        return sum + deg.reduce((s, x, k) => s + ease(x, THUMB[k]), 0);
      };
      const axes = THUMB.slice(0, list.length + 1), grid = axes.map((l, k) => steps(l, k < 2 ? 12.5 : 17.5));
      let best = Infinity, deg = axes.map(() => 0);
      const walk = (k, said) => { if (k === axes.length) { const w = worth(said); if (w < best) { best = w; deg = said; } return; } for (const x of grid[k]) walk(k + 1, [...said, x]); };
      if (list.length) walk(0, []);
      for (let step = 6; list.length && step > 0.7; step /= 2) for (let moved = true; moved;) {  // the coarse look is made finer
        moved = false;
        for (let k = 0; k < axes.length; k += 1) for (const by of [-step, step]) {
          const next = deg.with(k, Math.min(axes[k][1], Math.max(axes[k][0], deg[k] + by))), w = worth(next);
          if (w < best - 1e-6) { best = w; deg = next; moved = true; }
        }
      }
      list.forEach((s, k) => keep(s, [s.curl, k ? deg[k + 1] : deg[0]], ...(k ? [] : [[s.fan, deg[1] * sign]])));
      F.thumb.filter(i => !out.has(i)).forEach(i => out.set(i, perf.rest[i].q.clone()));
    }
    return out;
  });
}
