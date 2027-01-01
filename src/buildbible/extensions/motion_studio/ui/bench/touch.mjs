// Where a hand lies on the body. Two figures are never of one thickness, so a movement that brings the hand to the same
// share of its reach leaves it a little over the jacket, or inside of it. Here the gap between the skin of the hand and
// the skin of the head, the trunk and the thighs is measured, and what brings the hand onto the skin is told: out of the
// body always, onto it only from so near that a hand which merely holds a thing before the chest hardly notices.
// No scene: three.js comes from the caller.
import { lineOf, skinPoints } from './girth.mjs';

const CELL = 0.016;      // one point of the skin is kept in a cube of this side, shares of the height
const NEAR = 0.014;      // a hand that stays closer to the body than this lies on it, shares of the height
const DEEP = 0.035;      // how deep it may be found inside: what is deeper is another side of a jacket
const FEW = 6;           // frames: a hand that passes by does not lie
const OUT = 6;           // so many steps a hand takes to come out of the body
const FAR = 0.15;        // and no farther than this, shares of the height
const CALM = 2;          // frames: how softly the hand comes to the body and leaves it
const LONG = 0.35;       // seconds: for about so long a hand that stays at one place of the body keeps one way out of it
const PLACE = 0.05;      // and this is one place, shares of the height
const GROUPS = { head: p => ['head', 'face', 'eyes'].includes(p), torso: p => p === 'torso' || p === 'root', legL: p => p === 'legL', legR: p => p === 'legR' };

/** The skin of some bones as a few points with their normals, only the outermost of what lies in layers: {bone: Float32Array}. */
function shell(T, perf, skin, bones, height) {
  const cell = CELL * height, seen = new Map();
  for (const i of bones) {
    const s = skin.get(i) || [], [from, dir] = lineOf(T, perf, i), r = new T.Vector3();
    for (let k = 0; k < s.length; k += 6) {
      // the lining of a jacket looks inside
      r.set(s[k], s[k + 1], s[k + 2]).sub(from); r.addScaledVector(dir, -r.dot(dir));
      if (r.x * s[k + 3] + r.y * s[k + 4] + r.z * s[k + 5] < -0.2 * r.length()) continue;
      const key = `${Math.floor(s[k] / cell)},${Math.floor(s[k + 1] / cell)},${Math.floor(s[k + 2] / cell)}`;
      if (!seen.has(key)) seen.set(key, { i, p: s.slice(k, k + 6) });
    }
  }
  const all = [...seen.values()];
  // a shirt under a jacket: something lies over the point along its normal
  const under = ({ p }) => all.some(({ p: q }) => {
    const x = q[0] - p[0], y = q[1] - p[1], z = q[2] - p[2], up = x * p[3] + y * p[4] + z * p[5];
    return up > cell * 0.6 && up < cell * 4 && x * x + y * y + z * z - up * up < cell * cell * 0.6 && q[3] * p[3] + q[4] * p[4] + q[5] * p[5] > 0.3;
  });
  const out = new Map();
  for (const one of all) if (!under(one)) { if (!out.has(one.i)) out.set(one.i, []); out.get(one.i).push(...one.p); }
  return new Map([...out].map(([i, list]) => [i, Object.assign(Float32Array.from(list), ball(list))]));
}

/** What all the points of a bone lie in: nobody looks for the closest one where the whole of it is far. */
function ball(s) {
  const mid = [0, 0, 0];
  for (let k = 0; k < s.length; k += 1) if (k % 6 < 3) mid[k % 6] += s[k] * 6 / s.length;
  let far = 0;
  for (let k = 0; k < s.length; k += 6) far = Math.max(far, Math.hypot(s[k] - mid[0], s[k + 1] - mid[1], s[k + 2] - mid[2]));
  return { mid, far };
}

/** What tells the gap between a hand and a part of the body in the pose the figure is in now. */
export function feeler(T, perf) {
  if (!perf.skinned) return null;
  const skin = skinPoints(T, perf, true), of = test => shell(T, perf, skin, perf.bones.map((_, i) => i).filter(i => test(perf.rig.partOf[i])), perf.height);
  const body = Object.fromEntries(Object.entries(GROUPS).map(([id, test]) => [id, of(test)]).filter(([, m]) => m.size));
  const hands = {};
  for (const s of ['L', 'R']) {
    const arm = perf.rig.limbs[`arm${s}`];
    if (!arm) continue;
    const own = new Set([arm.end, ...Object.values(perf.rig.fingers[s] || {}).flat()]);
    const list = shell(T, perf, skin, [...own], perf.height * 0.75);
    if (list.size) { hands[s] = list; body[`arm${s}`] = shell(T, perf, skin, perf.bones.map((_, i) => i).filter(i => perf.rig.partOf[i] === `arm${s}` && i !== arm.upper && !own.has(i)), perf.height); }
  }
  const back = perf.bones.map((_, i) => new T.Matrix4().compose(perf.restWorld[i], perf.restTurn[i], new T.Vector3(1, 1, 1)).invert());
  const one = new T.Vector3(1, 1, 1), at = new T.Vector3(), turn = new T.Quaternion();
  const move = i => new T.Matrix4().compose(perf.bones[i].getWorldPosition(at), perf.bones[i].getWorldQuaternion(turn), one).multiply(back[i]);  // from the rest to now
  const v = new T.Vector3(), normal = new T.Vector3(), deep = DEEP * perf.height, cell = CELL * perf.height, about = deep + cell;
  return {
    body, hands,
    /** {gap: metres, less than nothing inside; normal: out of the body} of the closest place, or null when it is farther than `far`. The skin is
     *  known by few points, and the gap to the nearest of them would leap as the hand goes along: it is told from the surface that lies evenly
     *  between the points about the place. */
    gap(side, group, far = 1.5 * deep) {
      const list = body[group], tips = hands[side];
      if (!list?.size || !tips) return null;
      const points = [], skin = [...list].map(([i, s]) => { const m = move(i); return { i, s, m, home: m.clone().invert() }; });
      for (const [i, s] of tips) { const m = move(i); for (let k = 0; k < s.length; k += 6) points.push(new T.Vector3(s[k], s[k + 1], s[k + 2]).applyMatrix4(m)); }
      let best = null;
      for (const p of points) {
        const reach = best ? Math.min(far, Math.max(best.gap, deep) + cell) : far, wide = Math.max(reach, about);  // what lies farther than this changes nothing
        let least = Infinity, bone = -1, weight = 0, over = 0;
        normal.set(0, 0, 0);
        for (const { i, s, m, home } of skin) {
          v.copy(p).applyMatrix4(home);
          if (Math.hypot(v.x - s.mid[0], v.y - s.mid[1], v.z - s.mid[2]) > s.far + wide) continue;
          let nx = 0, ny = 0, nz = 0;
          for (let k = 0; k < s.length; k += 6) {
            const x = v.x - s[k], y = v.y - s[k + 1], z = v.z - s[k + 2], d = x * x + y * y + z * z;
            if (d < least) { least = d; bone = i; }
            if (d > about * about) continue;
            const w = Math.exp(-d / (cell * cell));
            weight += w; over += w * (x * s[k + 3] + y * s[k + 4] + z * s[k + 5]); nx += w * s[k + 3]; ny += w * s[k + 4]; nz += w * s[k + 5];
          }
          normal.add(v.set(nx, ny, nz).applyQuaternion(turn.setFromRotationMatrix(m)));
        }
        if (!(least < reach * reach)) continue;
        over = weight ? over / weight : Math.sqrt(least);
        // beyond the edge of a cloth or of the whole body it is the way to the edge that counts
        const beside = Math.sqrt(Math.max(0, least - over * over)), gap = over < 0 ? (beside < 0.8 * cell && least < deep * deep ? over : Math.sqrt(least)) : Math.hypot(over, Math.max(0, beside - 0.8 * cell));
        if (!best || gap < best.gap) best = { gap, at: p, bone, normal: normal.clone().normalize() };
      }
      if (best?.gap > far) return null;
      if (best?.gap < 0) best.normal = away(best);
      return best;
    },
  };
  /** Out of the body and not round it: away from the line of the bone, where the skin does not look quite another way. */
  function away({ at: p, bone, normal }) {
    const [from, dir] = lineOf(T, perf, bone), m = move(bone);
    from.applyMatrix4(m); dir.transformDirection(m);
    const r = p.clone().sub(from); r.addScaledVector(dir, -r.dot(dir));
    return r.length() > 0.01 * perf.height && r.normalize().dot(normal) > 0 ? r.add(normal).normalize() : normal;
  }
}

/** What the hands have to be moved by, in two looks at every frame. `see(f, nudge)` is called with the figure in the pose of every frame in turn,
 *  `nudge(side, [x, y, z])` moves its hand there and then: here is found which way a hand leaves the body. The deepest place of one frame is not
 *  that of the next, and a hand that went the shortest way out each time would tremble, so the way is one for as long as the hand stays there.
 *  `met()` — the frames where a hand is at the body: in these, in the same poses, `settle(f, nudge)` finds how far it has to go that way.
 *  `moves()` tells {side: Float32Array of [x, y, z] by frame}: only the sides that have to move. */
export function handsOnSkin(T, perf, n, fps = 30) {
  const feel = feeler(T, perf), found = {}, h = perf.height, { hips } = perf.rig, near = NEAR * h, inside = -0.002 * h;
  if (!feel) return null;
  const groups = Object.keys(feel.body).filter(g => !g.startsWith('arm')), turns = new Array(n), V = (...a) => new T.Vector3(...a);
  for (const s of Object.keys(feel.hands)) found[s] = { way: new Array(n).fill(null), spot: new Array(n), close: new Array(n).fill(null), go: new Float32Array(n), lies: new Array(n).fill(false) };
  const gaps = (s, list) => list.map(g => [g, feel.gap(s, g)]).filter(([, x]) => x);
  return {
    see(f, nudge) {
      const turn = turns[f] = perf.turnOf(hips), back = turn.clone().invert(), home = v => v.applyQuaternion(back);
      const middle = perf.bones[hips].getWorldPosition(V());
      for (const [s, one] of Object.entries(found)) {
        const hand = perf.bones[perf.rig.limbs[`arm${s}`].end], out = V();
        one.spot[f] = home(hand.getWorldPosition(V()).sub(middle));
        // out of the body, the deepest place first: what lies behind it is seen only from there
        for (let k = 0; k < OUT; k += 1) {
          const now = gaps(s, groups), deep = now.filter(([, x]) => x.gap < inside).sort(([, a], [, b]) => a.gap - b.gap)[0];
          if (!k) one.close[f] = now.map(([g]) => g);
          if (!deep) { if (!k) for (const [, x] of now) if (x.gap < near) out.addScaledVector(x.normal, near - Math.max(0, x.gap)); break; }
          const by = deep[1].normal.clone().multiplyScalar(-deep[1].gap);
          out.add(by); nudge(s, by.toArray());
        }
        if (out.lengthSq() > 0) one.way[f] = home(out);
      }
    },
    met() {
      for (const one of Object.values(found)) one.out = ways(T, one, n, fps, h);
      return Array.from({ length: n }, (_, f) => f).filter(f => Object.values(found).some(one => one.way[f]));
    },
    settle(f, nudge) {
      for (const [s, one] of Object.entries(found)) {
        if (!one.way[f]) continue;
        const way = one.out[f].clone().applyQuaternion(turns[f]), along = x => Math.max(0.4, x.normal.dot(way)), list = one.close[f];
        let now = [];
        for (let k = 0; k < OUT; k += 1) {
          now = gaps(s, list);
          const by = Math.max(0, ...now.filter(([, x]) => x.gap < inside).map(([, x]) => -x.gap / along(x)));
          if (!by) break;
          one.go[f] += by; nudge(s, way.clone().multiplyScalar(by).toArray());
        }
        one.lies[f] = true;
        // onto it from a little over it: a hand that was inside wholly, one that hangs beside the more surely the nearer it is
        const was = one.go[f] > 0, over = now.filter(([, x]) => x.gap > 0 && x.gap < near).map(([, x]) => x.gap * (was ? 1 : Math.min(1, 3 * (1 - x.gap / near))) / along(x));
        if (over.length) one.go[f] = Math.max(was ? 0 : -near, one.go[f] - Math.min(...over));
      }
    },
    moves() {
      const out = {};
      for (const [s, { go, lies, out: way }] of Object.entries(found)) {
        for (let from = 0; from < n; from += 1) {
          let to = from; while (to < n && lies[to]) to += 1;
          if (to - from < FEW) for (let f = from; f < to; f += 1) go[f] = Math.max(0, go[f]);
          from = to;
        }
        if (!go.some(x => x)) continue;
        const row = new Float32Array(n * 3);
        held(go, n).forEach((by, f) => { if (way[f]) way[f].clone().applyQuaternion(turns[f]).multiplyScalar(Math.min(by, FAR * h)).toArray(row, f * 3); });
        out[s] = soft(row, n);
      }
      return out;
    },
  };
}

/** Which way a hand goes in every frame, seen from the hips: the way out of the frames about it while the hand was in the same place. */
function ways(T, { way, spot }, n, fps, h) {
  const wide = Math.round(3 * LONG * fps), out = new Array(n).fill(null);
  for (let f = 0; f < n; f += 1) {
    const sum = new T.Vector3();
    for (let k = Math.max(0, f - wide); k <= Math.min(n - 1, f + wide); k += 1) if (way[k]) sum.addScaledVector(way[k], Math.exp(-0.5 * (((k - f) / (LONG * fps)) ** 2 + spot[k].distanceToSquared(spot[f]) / (PLACE * h) ** 2)) + 1e-9);
    if (sum.lengthSq() > 0) out[f] = sum.normalize();
  }
  return out;
}

/** What is asked for on both sides of a frame is asked for in it too: a hand is not let in between for a frame or two. */
function held(row, n) {
  const among = (list, best) => Float32Array.from(list, (_, f) => best(...[-2, -1, 0, 1, 2].map(k => list[Math.min(n - 1, Math.max(0, f + k))])));
  return among(among(row, Math.max), Math.min);
}

/** The same way, come to and left softly. */
function soft(row, n) {
  const out = new Float32Array(row.length), bell = [];
  for (let k = -2 * CALM; k <= 2 * CALM; k += 1) bell.push([k, Math.exp(-0.5 * (k / CALM) ** 2)]);
  const all = bell.reduce((s, [, w]) => s + w, 0);
  for (let f = 0; f < n; f += 1) for (let c = 0; c < 3; c += 1) out[f * 3 + c] = bell.reduce((s, [k, w]) => s + w * row[Math.min(n - 1, Math.max(0, f + k)) * 3 + c], 0) / all;
  return out;
}
