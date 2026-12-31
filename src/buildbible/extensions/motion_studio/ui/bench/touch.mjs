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
const CALM = 2;          // frames: how softly the hand comes to the body and leaves it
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
  return new Map([...out].map(([i, list]) => [i, Float32Array.from(list)]));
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
  const v = new T.Vector3();
  return {
    body, hands,
    /** {gap: metres, less than nothing inside; normal: out of the body} of the closest place, or null when it is farther than `far`. */
    gap(side, group, far = 1.5 * DEEP * perf.height) {
      const list = body[group], tips = hands[side];
      if (!list?.size || !tips) return null;
      const points = [];
      for (const [i, s] of tips) { const m = move(i); for (let k = 0; k < s.length; k += 6) points.push(new T.Vector3(s[k], s[k + 1], s[k + 2]).applyMatrix4(m)); }
      let best = null;
      for (const [i, s] of list) {
        const m = move(i), home = m.clone().invert();
        for (const p of points) {
          v.copy(p).applyMatrix4(home);
          let least = far * far, k0 = -1;
          for (let k = 0; k < s.length; k += 6) { const x = v.x - s[k], y = v.y - s[k + 1], z = v.z - s[k + 2], d = x * x + y * y + z * z; if (d < least) { least = d; k0 = k; } }
          if (k0 < 0) continue;
          const over = (v.x - s[k0]) * s[k0 + 3] + (v.y - s[k0 + 1]) * s[k0 + 4] + (v.z - s[k0 + 2]) * s[k0 + 5], dist = Math.sqrt(least), gap = over < -0.6 * dist && dist < DEEP * perf.height ? -dist : dist;
          if (!best || gap < best.gap) best = { gap, at: p, bone: i, normal: new T.Vector3(s[k0 + 3], s[k0 + 4], s[k0 + 5]).transformDirection(m) };
        }
      }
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

/** What the hands have to be moved by, frame by frame. `see(f, nudge)` is called with the figure in the pose of every frame in
 *  turn, `nudge(side, [x, y, z])` moves its hand there and then; `moves()` tells {side: Float32Array of [x, y, z] by frame}:
 *  only the sides that have to move. */
export function handsOnSkin(T, perf, n) {
  const feel = feeler(T, perf), found = {}, h = perf.height;
  if (!feel) return null;
  const groups = Object.keys(feel.body).filter(g => !g.startsWith('arm'));
  for (const s of Object.keys(feel.hands)) found[s] = { out: new Float32Array(n * 3), rows: groups.map(() => new Array(n).fill(null)), any: false };
  const add = (row, f, { gap, normal }) => { row[f * 3] -= gap * normal.x; row[f * 3 + 1] -= gap * normal.y; row[f * 3 + 2] -= gap * normal.z; };
  return {
    see(f, nudge) {
      for (const [s, one] of Object.entries(found)) {
        // out of the body, the deepest place first: what lies behind it is seen only from there
        for (let k = 0; k < OUT; k += 1) {
          const now = groups.map((g, i) => (one.rows[i][f] = feel.gap(s, g))), deep = now.filter(x => x?.gap < -0.002 * h).sort((a, b) => a.gap - b.gap)[0];
          if (!deep) break;
          const by = new Float32Array(3); add(by, 0, deep); add(one.out, f, deep); one.any = true;
          nudge(s, by);
          groups.forEach((g, i) => { if (now[i]) one.rows[i][f] = { gap: 0, normal: now[i].normal }; });
        }
      }
    },
    moves() {
      const out = {};
      for (const [s, one] of Object.entries(found)) {
        for (const row of one.rows) {
          for (let from = 0; from < n; from += 1) {
            let to = from; while (to < n && row[to] && row[to].gap < NEAR * h) to += 1;
            if (to - from >= FEW) for (let f = from; f < to; f += 1) if (row[f].gap > 0) { add(one.out, f, row[f]); one.any = true; }
            from = to;
          }
        }
        if (one.any) out[s] = soft(one.out, n);
      }
      return out;
    },
  };
}

/** The same row without the trembling: the middle of five frames, then a short bell. */
function soft(row, n) {
  const mid = new Float32Array(row.length), out = new Float32Array(row.length), near = (f, k) => Math.min(n - 1, Math.max(0, f + k)), bell = [];
  for (let k = -2 * CALM; k <= 2 * CALM; k += 1) bell.push([k, Math.exp(-0.5 * (k / CALM) ** 2)]);
  const all = bell.reduce((s, [, w]) => s + w, 0);
  for (let c = 0; c < 3; c += 1) {
    for (let f = 0; f < n; f += 1) mid[f * 3 + c] = [-2, -1, 0, 1, 2].map(k => row[near(f, k) * 3 + c]).sort((a, b) => a - b)[2];
    for (let f = 0; f < n; f += 1) out[f * 3 + c] = bell.reduce((s, [k, w]) => s + w * mid[near(f, k) * 3 + c], 0) / all;
  }
  return out;
}
