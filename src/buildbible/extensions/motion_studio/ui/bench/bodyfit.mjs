// Capsules that stand for the body when hair, a skirt or a tail touch it, fitted to its shape: the trunk is wide and flat,
// a thigh narrows to the knee, a palm is a plate. For every bone balls are found that fill the skin from inside, and out of
// the segments between them the fewest capsules are taken that leave no skin outside by more than a set measure — the
// choice of inner balls by covering the surface comes from Coverage Axis (Dou et al., 2021, arXiv 2110.00965).
// A model is made with its arms spread and its shoulders up, and lives with its arms down, where the shapes that correct
// a shoulder lower it by centimetres: a capsule fitted to a raised one would hang over it in the air for good. So the body
// is measured with its arms down and these shapes on, and only the capsules are written in the figure's rest pose, as all
// colliders are. three.js comes from the performer; metres.
import { atRest } from './girth.mjs';
import { FLOOR } from './springs.mjs';

/** How closely the capsules follow the skin: the part of the height that may stay outside of them. */
export const FITS = [
  { id: 'few', title: 'Меньше', off: 0.0085, most: 3, hint: 'Легче для телефона: руки и ноги грубее' },
  { id: 'usual', title: 'Обычно', off: 0.0045, most: 6, hint: 'Тело выступает из капсул меньше чем на сантиметр' }];
/** The body as a person names it, in the order it is shown. */
export const GROUPS = [
  { id: 'trunk', title: 'Корпус', has: p => p === 'root' || p === 'torso' },
  { id: 'head', title: 'Голова и шея', has: p => p === 'head' },
  { id: 'arms', title: 'Руки', has: p => p.startsWith('arm') },
  { id: 'hands', title: 'Ладони и пальцы', has: p => p.startsWith('fingers') },
  { id: 'legs', title: 'Ноги и стопы', has: p => /^(leg|toes)/.test(p) },
  { id: 'tail', title: 'Хвост', has: p => p === 'tail' }];
const LOOSE = /^(hair|cloth|whiskers|ears|wing[LR])$/, LID = 'ears';  // what swings over the body or is a thin sheet is no body; ears close the head they grow from
const round = v => Math.round(v * 1e4) / 1e4;

/** Bones a capsule is hung on: the spine, the two bones of a limb with its end, a phalanx, a link of a tail. Those that twist a
 *  forearm, fill an elbow or round a palm give their skin to the main one they hang on: they move with it. */
function mainBones(perf) {
  const { partOf, limbs, fingers } = perf.rig, main = new Set(), line = i => { for (let k = i; k >= 0; k = perf.parentOf[k]) if (GROUPS.some(g => g.has(partOf[k]))) main.add(k); };
  Object.values(limbs).forEach(l => { if (!l.kind?.startsWith('wing')) line(l.end); });
  const deep = i => { let n = 0; for (let k = i; k >= 0; k = perf.parentOf[k]) n += 1; return n; };
  const last = part => partOf.reduce((best, p, i) => (p === part && (best < 0 || deep(i) > deep(best)) ? i : best), -1);
  ['head', 'torso', 'root'].forEach(part => { const i = last(part); if (i >= 0 && (part === 'head' || !main.size)) line(i); });
  const palms = new Map(Object.values(limbs).filter(l => l.kind === 'arm').map(l => [l.end, l.side]));
  partOf.forEach((p, i) => {
    if (p === 'tail') main.add(i);
    // a finger is its last three bones with skin on them: what is before them lies in the palm, an empty one ends the last
    if (p.startsWith('fingers')) { let below = 0; for (let k = i, on = true; on;) { k = perf.parentOf.findIndex((q, m) => q === k && partOf[m] === p); on = k >= 0; if (on && perf.skin.has(k)) below += 1; } if (below < 3 || !palms.has(perf.parentOf[i])) main.add(i); }
  });
  for (const side of ['L', 'R']) { const all = partOf.map((p, i) => (p === `toes${side}` ? i : -1)).filter(i => i >= 0 && partOf[perf.parentOf[i]] !== `toes${side}`); if (all.length) main.add(all.find(i => /toes?[_. ]?(01|0|base)?[_. ]?[lr]?$/i.test(perf.names[i])) ?? all[0]); }
  return { main, palms };
}

/** Which bone of the body every bone goes with: eyes and a jaw with the head; -1 — it is no body, -2 — it only closes it. */
function ownersOf(perf) {
  const { partOf } = perf.rig, { main } = mainBones(perf), group = i => GROUPS.find(g => g.has(partOf[i]))?.id, toe = {};
  main.forEach(i => { if (partOf[i].startsWith('toes')) toe[partOf[i]] = i; });
  return partOf.map((own, i) => {
    if (toe[own] !== undefined) return toe[own];
    let above = i;
    for (; above >= 0 && !main.has(above); above = perf.parentOf[above]) if (LOOSE.test(partOf[above])) return partOf[above] === LID ? -2 : -1;
    // a bone that hangs past the limb it belongs to answers for itself
    return group(i) && !own.startsWith('fingers') && group(i) !== (above >= 0 ? group(above) : '') ? i : above;
  });
}

const DOWN = 60;  // degrees under the horizon an arm hangs at: lower it would grow together with the side of the body

/** The body in the pose a figure mostly has, for `act`: at rest, its arms let down, the face quiet, the shapes that go with the
 *  joints on. Everything is put back after it. */
function asItStands(T, perf, act) {
  const shapes = [...perf.shapes.values()].flat(), were = shapes.map(s => s.mesh.morphTargetInfluences[s.index]);
  try {
    return atRest(perf, () => {
      shapes.forEach(s => { s.mesh.morphTargetInfluences[s.index] = 0; });
      armsDown(T, perf);
      perf.fixes.apply();
      return act();
    });
  } finally { shapes.forEach((s, k) => { s.mesh.morphTargetInfluences[s.index] = were[k]; }); }
}

/** The arms go down from the pose the model was made in; a figure that has them low already stays as it is. */
function armsDown(T, perf) {
  const way = new T.Vector3(), to = new T.Vector3(), side = new T.Vector3(), up = new T.Quaternion(), swing = new T.Quaternion();
  for (const l of Object.values(perf.rig.limbs)) {
    if (l.kind !== 'arm' || perf.onFour) continue;
    way.subVectors(perf.restWorld[l.end], perf.restWorld[l.upper]).normalize();
    if (way.y < -Math.sin(DOWN * Math.PI / 180) || !side.set(way.x, 0, way.z).lengthSq()) continue;
    to.copy(side.normalize()).multiplyScalar(Math.cos(DOWN * Math.PI / 180)).setY(-Math.sin(DOWN * Math.PI / 180));
    const bone = perf.bones[l.upper];
    bone.parent.getWorldQuaternion(up).invert();
    bone.quaternion.copy(up.multiply(swing.setFromUnitVectors(way, to)).multiply(perf.restTurn[l.upper]));
  }
  perf.root.updateMatrixWorld(true);
}

/** The body as it stands: { skin: Map(bone → Float64Array [x, y, z, nx, ny, nz, …]), points spread evenly over its outer
 *  skin; solid; toRest, fromRest: a place on a bone, from this pose to the rest one and back }. */
export function bodySkin(T, perf) {
  const own = ownersOf(perf), index = new Map(perf.bones.map((b, i) => [b, i])), H = perf.height, tris = new Map();
  const v = new T.Vector3(), a = new T.Vector3(), b = new T.Vector3(), c = new T.Vector3(), n = new T.Vector3();
  let stands = null;
  asItStands(T, perf, () => { stands = perf.bones.map(x => [x.getWorldPosition(new T.Vector3()), x.getWorldQuaternion(new T.Quaternion())]); perf.root.traverse(o => {
    if (!o.isSkinnedMesh) return;
    o.skeleton.update();
    const { position, skinIndex, skinWeight } = o.geometry.attributes, count = position.count, at = new Float64Array(count * 3), lead = new Int32Array(count).fill(-1);
    const bone = o.skeleton.bones.map(x => index.get(x) ?? -1);
    for (let p = 0; p < count; p += 1) {
      let best = 0, loose = 0;
      const sums = new Map();
      for (let k = 0; k < 4; k += 1) {
        const w = skinWeight.getComponent(p, k), i = w > 0 ? bone[skinIndex.getComponent(p, k)] : -1, j = i >= 0 ? own[i] : -1;
        if (w <= 0) continue;
        if (j === -1) { loose += w; continue; }
        const s = (sums.get(j) || 0) + w;
        sums.set(j, s);
        if (s > best) { best = s; lead[p] = j; }
      }
      if (loose > 0.1) lead[p] = -1;
      if (lead[p] === -1) continue;
      o.getVertexPosition(p, v).applyMatrix4(o.matrixWorld).toArray(at, p * 3);
    }
    const { index: order } = o.geometry, corners = order ? order.count : count, flip = o.matrixWorld.determinant() < 0 ? -1 : 1;
    for (let t = 0; t + 2 < corners; t += 3) {
      const [i, j, k] = order ? [order.getX(t), order.getX(t + 1), order.getX(t + 2)] : [t, t + 1, t + 2];
      if (lead[i] === -1 || lead[j] === -1 || lead[k] === -1) continue;
      a.fromArray(at, i * 3); b.fromArray(at, j * 3); c.fromArray(at, k * 3);
      n.copy(b).sub(a).cross(v.copy(c).sub(a)).multiplyScalar(flip);
      const area = n.length() / 2, who = lead[j] === lead[k] ? lead[j] : lead[i];
      if (area < 1e-12) continue;
      n.normalize();
      if (!tris.has(who)) tris.set(who, []);
      tris.get(who).push([area, a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z, n.x, n.y, n.z]);
    }
  }); });
  const carry = (p, at, turn, to, spin) => new T.Vector3(...p.slice(0, 3)).sub(at).applyQuaternion(turn.clone().invert()).applyQuaternion(spin).add(to).toArray();
  const toRest = (i, p) => carry(p, ...stands[i], perf.restWorld[i], perf.restTurn[i]), fromRest = (i, p) => carry(p, perf.restWorld[i], perf.restTurn[i], ...stands[i]);
  // a bare skeleton, or clothes with nobody in them
  if (![...tris.keys()].some(i => i >= 0)) return { fixes: perf.fixes, solid: null, toRest, fromRest, skin: new Map() };
  const skin = new Map(), gap = 0.0036 * H;
  for (const [who, list] of tris) {
    if (who < 0) continue;
    const all = list.reduce((s, t) => s + t[0], 0), want = Math.min(640, Math.max(60, Math.round(all / gap ** 2))), at = new Float64Array(want * 6);
    let k = 0, past = 0;
    for (let m = 0; m < want; m += 1) {
      const goal = (m + 0.5) / want * all;
      while (k < list.length - 1 && past + list[k][0] < goal) { past += list[k][0]; k += 1; }
      // the two shares of a point inside a triangle run evenly, so the same figure always gets the same capsules
      let s = (0.5 + m * 0.7548776662) % 1, r = (0.5 + m * 0.5698402909) % 1;
      if (s + r > 1) { s = 1 - s; r = 1 - r; }
      const t = list[k];
      for (let x = 0; x < 3; x += 1) { at[m * 6 + x] = t[1 + x] + s * (t[4 + x] - t[1 + x]) + r * (t[7 + x] - t[1 + x]); at[m * 6 + 3 + x] = t[10 + x]; }
    }
    skin.set(who, at);
  }
  const solid = solidOf(tris, H);
  // A point of the skin has free air over it: the layers under clothes, the inner sides of them and the mouth have not.
  // In a model whose faces look inside the air is on the other side of the face: the point is turned to it.
  return { fixes: perf.fixes, solid, toRest, fromRest, skin: new Map([...skin].map(([who, at]) => {
    const kept = [], out = 1.8 * solid.cell, air = (k, way) => !solid.inside(at[k] + way * out * at[k + 3], at[k + 1] + way * out * at[k + 4], at[k + 2] + way * out * at[k + 5]);
    for (let k = 0; k < at.length; k += 6) {
      const way = air(k, 1) ? 1 : air(k, -1) ? -1 : 0;
      if (way) kept.push(at[k], at[k + 1], at[k + 2], way * at[k + 3], way * at[k + 4], way * at[k + 5]);
    }
    return [who, kept.length >= 24 * 6 ? Float64Array.from(kept) : at];
  })) };
}

const CELLS = 10e6;  // six bytes each

/** The body as a solid of small cells: inside is what skin closes from at least five sides of six, so a mouth, the
 *  room under a jacket and the body cut away under clothes are inside too, and a hole in the skin lets nothing out. */
function solidOf(tris, H) {
  const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
  for (const list of tris.values()) for (const t of list) for (let k = 1; k < 10; k += 1) { const x = (k - 1) % 3; if (t[k] < low[x]) low[x] = t[k]; if (t[k] > high[x]) high[x] = t[k]; }
  // a long low figure, as a lizard, is many heights long: its cells are bigger, the whole of it is inside the net
  const net = size => low.map((v, x) => Math.ceil((high[x] - v) / size) + 3), fine = net(0.0045 * H), cell = 0.0045 * H * Math.max(1, Math.cbrt(fine[0] * fine[1] * fine[2] / CELLS));
  const n = net(cell), step = [1, n[0], n[0] * n[1]], skin = new Uint8Array(n[0] * n[1] * n[2]), free = new Uint8Array(skin.length);
  const at = (x, y, z) => { const i = Math.floor((x - low[0]) / cell) + 1, j = Math.floor((y - low[1]) / cell) + 1, k = Math.floor((z - low[2]) / cell) + 1; return i < 0 || j < 0 || k < 0 || i >= n[0] || j >= n[1] || k >= n[2] ? -1 : i + j * step[1] + k * step[2]; };
  for (const list of tris.values()) for (const t of list) {
    const m = Math.ceil(1.6 * Math.max(Math.hypot(t[4] - t[1], t[5] - t[2], t[6] - t[3]), Math.hypot(t[7] - t[1], t[8] - t[2], t[9] - t[3]), Math.hypot(t[7] - t[4], t[8] - t[5], t[9] - t[6])) / cell) || 1;
    for (let i = 0; i <= m; i += 1) for (let j = 0; i + j <= m; j += 1) { const u = i / m, v = j / m, c = at(...[1, 2, 3].map(x => t[x] + u * (t[x + 3] - t[x]) + v * (t[x + 6] - t[x]))); if (c >= 0) skin[c] = 1; }
  }
  for (let x = 0; x < 3; x += 1) {
    const [y, z] = [(x + 1) % 3, (x + 2) % 3];
    for (let j = 0; j < n[y]; j += 1) for (let k = 0; k < n[z]; k += 1) for (const back of [false, true]) {
      let c = j * step[y] + k * step[z] + (back ? (n[x] - 1) * step[x] : 0);
      for (let i = 0; i < n[x] && !skin[c]; i += 1, c += back ? -step[x] : step[x]) free[c] += 1;
    }
  }
  const inside = c => skin[c] === 1 || free[c] < 2, deep = depths(n, step, inside);
  return { cell, inside: (x, y, z) => { const c = at(x, y, z); return c >= 0 && inside(c); },
    /** How far from the air a place inside is, metres: the half of a cell is what the skin itself takes. */
    depth(x, y, z) {
      const p = [x, y, z].map((v, k) => (v - low[k]) / cell + 0.5), f = p.map(Math.floor), w = p.map((v, k) => v - f[k]);
      if (f.some((v, k) => v < 0 || v + 1 >= n[k])) return 0;
      let sum = 0;
      for (let c = 0; c < 8; c += 1) { let share = 1, i = 0; for (let k = 0; k < 3; k += 1) { const up = (c >> k) & 1; share *= up ? w[k] : 1 - w[k]; i += (f[k] + up) * step[k]; } sum += share * deep[i]; }
      return Math.max(0, sum - 0.7) * cell;
    } };
}

/** For every cell inside — the distance to the nearest one outside, in cells (Felzenszwalb, Huttenlocher: a pass along each axis). */
function depths(n, step, inside) {
  const d = new Float32Array(n[0] * n[1] * n[2]), most = Math.max(...n), far = 1e6, f = new Float32Array(most), v = new Int32Array(most), z = new Float32Array(most + 1);
  for (let c = 0; c < d.length; c += 1) if (inside(c)) d[c] = far;
  for (let x = 0; x < 3; x += 1) {
    const [y, w] = [(x + 1) % 3, (x + 2) % 3], s = step[x], m = n[x];
    for (let j = 0; j < n[y]; j += 1) for (let k = 0; k < n[w]; k += 1) {
      const from = j * step[y] + k * step[w];
      let any = false;
      for (let i = 0, c = from; i < m; i += 1, c += s) { f[i] = d[c]; if (f[i]) any = true; }
      if (!any) continue;
      let q = 0;
      v[0] = 0; z[0] = -Infinity; z[1] = Infinity;
      for (let i = 1; i < m; i += 1) {
        let cut = (f[i] + i * i - f[v[q]] - v[q] * v[q]) / (2 * i - 2 * v[q]);
        while (cut <= z[q]) { q -= 1; cut = (f[i] + i * i - f[v[q]] - v[q] * v[q]) / (2 * i - 2 * v[q]); }
        q += 1; v[q] = i; z[q] = cut; z[q + 1] = Infinity;
      }
      q = 0;
      for (let i = 0, c = from; i < m; i += 1, c += s) { while (z[q + 1] < i) q += 1; d[c] = (i - v[q]) ** 2 + f[v[q]]; }
    }
  }
  for (let c = 0; c < d.length; c += 1) d[c] = Math.sqrt(d[c]);
  return d;
}

/** Distances from points to a segment, squared, into `out`. */
function away(points, a, b, out) {
  const x = b[0] - a[0], y = b[1] - a[1], z = b[2] - a[2], size = x * x + y * y + z * z;
  for (let k = 0, n = 0; k < points.length; k += 6, n += 1) {
    const px = points[k] - a[0], py = points[k + 1] - a[1], pz = points[k + 2] - a[2], s = size > 1e-12 ? Math.min(1, Math.max(0, (px * x + py * y + pz * z) / size)) : 0;
    out[n] = (px - s * x) ** 2 + (py - s * y) ** 2 + (pz - s * z) ** 2;
  }
  return out;
}

const THICK = 4;  // cells: what is thicker is measured by the solid, a finger and the tip of a tail by the points of the skin

/** Balls that fill the skin from inside: each touches it at one point and goes out of it nowhere further than `off`. */
function ballsOf(own, around, off, H, solid) {
  const out = [], step = Math.max(1, Math.round(own.length / 6 / 160)) * 6;
  for (let k = 0; k < own.length; k += step) {
    const [x, y, z, nx, ny, nz] = own.subarray(k, k + 6), ball = r => [x - r * nx, y - r * ny, z - r * nz];
    let r = 0;
    for (let next = 0.5 * solid.cell; next < 0.3 * H && solid.depth(...ball(next)) + off >= next; next += 0.5 * solid.cell) r = next;
    if (r < THICK * solid.cell) {
      r += solid.cell;
      for (let m = 0; m < around.length; m += 6) {
        const dx = around[m] - x, dy = around[m + 1] - y, dz = around[m + 2] - z, deep = dx * nx + dy * ny + dz * nz + off;
        if (deep < 0) { const fits = (dx * dx + dy * dy + dz * dz - off * off) / (-2 * deep); if (fits < r) r = fits; }
      }
    }
    if (r > 0.0022 * H && solid.inside(...ball(r))) out.push([...ball(r), r]);
  }
  if (!out.length) return out;
  // from the thickest on, each next one is the farthest from those taken, so an ankle gets its balls as a thigh does
  const kept = [out.reduce((a, b) => (b[3] > a[3] ? b : a))], far = out.map(() => Infinity);
  while (kept.length < 28) {
    const last = kept[kept.length - 1];
    let next = 0;
    out.forEach((b, k) => { far[k] = Math.min(far[k], Math.hypot(b[0] - last[0], b[1] - last[1], b[2] - last[2])); if (far[k] > far[next]) next = k; });
    if (far[next] < 0.6 * off) break;
    kept.push(out[next]);
  }
  return kept;
}

/** The capsules of one bone: [[from, to, radius], …], the one that covers most first. */
function capsOf(own, around, { off, most, taper }, H, solid) {
  const balls = ballsOf(own, around, off, H, solid), n = own.length / 6, far = new Float64Array(around.length / 6), near = new Float64Array(n), rows = [];
  // a bow, a frill or a heel is no body: what is much thinner than the bone's own bulk gets no capsule; a tail does taper
  const thin = Math.max(0.0022 * H, taper ? 0 : 0.22 * Math.max(0, ...balls.map(b => b[3])));
  for (let i = 0; i < balls.length; i += 1) for (let j = i; j < balls.length; j += 1) {
    const [a, b] = [balls[i], balls[j]], parts = Math.ceil(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) / solid.cell) + 1;
    let room = Infinity, least = Infinity;
    for (let k = 0; k <= parts && room > 0; k += 1) room = Math.min(room, solid.depth(...[0, 1, 2].map(x => a[x] + (b[x] - a[x]) * k / parts)));
    if (room < THICK * solid.cell) {
      away(around, a, b, far);
      for (let k = 0; k < far.length; k += 1) if (far[k] < least) least = far[k];
      room = Math.min(room + solid.cell, Math.sqrt(least));
    }
    const r = room + off, out = new Float32Array(n);
    if (r < thin) continue;
    away(own, a, b, near);
    for (let k = 0; k < n; k += 1) out[k] = Math.max(0, Math.sqrt(near[k]) - r - off);
    rows.push([a, b, r, out]);
  }
  // the next one is the one that brings the skin still outside closest: first the bulk, then what stands out of it
  const bare = new Float32Array(n).fill(0.06 * H), out = [], worth = 0.12 * off * n;
  while (out.length < most) {
    let best = null, gain = worth;
    for (const row of rows) {
      let got = -0.1 * worth * Math.hypot(...[0, 1, 2].map(x => row[0][x] - row[1][x])) / H;  // of two alike the shorter one
      for (let k = 0; k < n; k += 1) if (row[3][k] < bare[k]) got += bare[k] - row[3][k];
      if (got > gain) { gain = got; best = row; }
    }
    if (!best) break;
    for (let k = 0; k < n; k += 1) if (best[3][k] < bare[k]) bare[k] = best[3][k];
    out.push(best.slice(0, 3));
  }
  // the skin runs along a capsule, not just outside of it: every one takes the middle of the points that are nearest to it
  const gaps = out.map(() => []), apart = out.map(([a, b]) => away(own, a, b, new Float64Array(n)));
  for (let k = 0; k < n; k += 1) {
    let mine = 0, least = Infinity;
    out.forEach((c, m) => { const gap = Math.sqrt(apart[m][k]) - c[2]; if (gap < least) { least = gap; mine = m; } });
    if (out.length && Math.abs(least) < 3 * off) gaps[mine].push(least);
  }
  return out.map(([a, b, r], m) => [a, b, gaps[m].length > 8 ? r + Math.min(off, Math.max(-off, gaps[m].sort((x, y) => x - y)[Math.floor(0.6 * gaps[m].length)])) : r]);
}

const bodyOf = (T, perf) => (perf._body?.fixes === perf.fixes ? perf._body : (perf._body = { ...bodySkin(T, perf), sets: {} }));  // the rules of its shapes may come later than the model
/** Where a capsule is when the body stands with its arms down: [from, to]. */
const standing = (perf, c) => { const i = perf.names.indexOf(c.bone), at = p => (i < 0 ? p : perf._body.fromRest(i, p)); return [at(c.from), at(c.shape === 'sphere' ? c.from : c.to)]; };

/** Capsules along the whole body, by bone: [{ id, name, bone, group, shape, from, to, radius, on, auto }]. */
export function bodyCapsules(T, perf, fit = 'usual') {
  const { sets } = bodyOf(T, perf);
  return (sets[fit] || (sets[fit] = put(T, perf, fit))).map(c => ({ ...c, from: [...c.from], to: [...c.to] }));
}

function put(T, perf, fit) {
  const set = FITS.find(f => f.id === fit) || FITS[1], H = perf.height, how = { off: set.off * H, most: set.most };
  const { skin, solid, toRest } = bodyOf(T, perf), { palms } = mainBones(perf), out = [], room = 0.06 * H;
  for (const [i, own] of [...skin].sort((x, y) => x[0] - y[0])) {
    if (own.length < 24 * 6) continue;
    const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity], around = [];
    for (let k = 0; k < own.length; k += 6) for (let x = 0; x < 3; x += 1) { low[x] = Math.min(low[x], own[k + x]); high[x] = Math.max(high[x], own[k + x]); }
    for (const [j, p] of skin) { const step = j === i ? 6 : 12; for (let k = 0; k < p.length; k += step) if ([0, 1, 2].every(x => p[k + x] > low[x] - room && p[k + x] < high[x] + room)) for (let m = 0; m < 6; m += 1) around.push(p[k + m]); }
    const part = perf.rig.partOf[i], group = palms.has(i) ? 'hands' : GROUPS.find(g => g.has(part))?.id || 'trunk', bone = perf.names[i];
    capsOf(own, Float64Array.from(around), { ...how, taper: group === 'tail' }, H, solid).forEach(([a, b, r], k) => {
      const long = Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) > 0.1 * r;
      out.push({ id: `auto-${bone}-${k + 1}`, name: k ? `${bone}, ${k + 1}` : bone, bone, group, shape: long ? 'capsule' : 'sphere', from: toRest(i, a).map(round), to: toRest(i, long ? b : a).map(round), radius: round(r), base: round(r), on: true, auto: true });
    });
  }
  return out;
}

const thick = (c, grow) => Math.max(0.001, round(c.base + (grow[c.group] || 0)));

/** The capsule of `list` that stands where `one` does, or nothing: fewer of them on a bone stand in other places. */
function sameIn(list, one) {
  const ends = c => [c.from, c.shape === 'sphere' ? c.from : c.to], far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]), [a, b] = ends(one);
  const apart = c => { const [p, q] = ends(c); return Math.min(Math.max(far(a, p), far(b, q)), Math.max(far(a, q), far(b, p))); };
  return list.filter(c => c.bone === one.bone && apart(c) < Math.max(c.radius, one.radius)).sort((x, y) => apart(x) - apart(y))[0];
}

/** Put the capsules by the body into the settings anew. What a person switched off or thickened stays so, their own
 *  capsules stay where they are, and one they have moved is not put a second time. Numbers of capsules mean nothing in
 *  the other detail, so what is switched off is kept for each (`fit.off`), and a moved one is found by its place. */
export function refit(T, perf, physics, detail = physics.fit?.detail || 'usual') {
  const old = physics.colliders || [], before = physics.fit?.detail, grow = physics.fit?.grow || {}, auto = old.filter(c => c.auto), own = old.filter(c => !c.auto && c.id !== FLOOR.id), shut = c => c.on === false;
  const quiet = new Set(GROUPS.map(g => g.id).filter(g => auto.some(c => c.group === g) && auto.every(c => c.group !== g || shut(c)))), off = { ...physics.fit?.off };
  if (before) off[before] = auto.filter(c => shut(c) && !quiet.has(c.group)).map(c => c.id);
  // the capsules of earlier files stood one on a bone and had no group: what was done to one is done to its bone
  const still = before ? [] : auto.length && auto.every(shut) ? perf.names : auto.filter(shut).map(c => c.bone);
  const earlier = own.filter(c => !c.group && /^auto-/.test(c.was || c.id)).map(c => c.bone), given = bodyCapsules(T, perf, detail), moved = new Set();
  for (const c of own) if (c.group && c.was) {
    const from = c.fit || before || detail, one = bodyCapsules(T, perf, from).find(x => x.id === c.was), same = from === detail ? one : one && sameIn(given, one);
    if (same) moved.add(same.id);
  }
  const mute = c => quiet.has(c.group) || still.includes(c.bone) || Boolean(off[detail]?.includes(c.id));
  physics.fit = { detail, grow, off };
  physics.colliders = [old.find(c => c.id === FLOOR.id) || { ...FLOOR }, ...given.filter(c => !moved.has(c.id) && !earlier.includes(c.bone)).map(c => ({ ...c, radius: thick(c, grow), on: !mute(c) })), ...own];
  return physics;
}

/** Room between the skin and what touches it, metres: for one part of the body or for `all`. */
export function thicken(physics, group, by) {
  const grow = { ...physics.fit.grow };
  GROUPS.forEach(g => { if (group === 'all' || g.id === group) grow[g.id] = round(by); });
  physics.fit = { ...physics.fit, grow };
  physics.colliders.forEach(c => { if (c.auto && c.base) c.radius = thick(c, grow); });
}

/** How far the skin of the body stands out of the capsules, metres: { share: 95 of 100 points, worst: 99 of 100, bones }. */
export function standsOut(T, perf, capsules) {
  const { skin } = bodyOf(T, perf), all = [], bones = [], solids = capsules.filter(c => c.shape !== 'plane').map(c => [c, ...standing(perf, c)]);
  for (const [i, own] of skin) {
    const n = own.length / 6, best = new Float64Array(n).fill(Infinity), d = new Float64Array(n);
    for (const [c, from, to] of solids) { away(own, from, to, d); for (let k = 0; k < n; k += 1) best[k] = Math.min(best[k], Math.sqrt(d[k]) - c.radius); }
    const area = Array.from(best).sort((x, y) => x - y);
    bones.push([perf.names[i], area[Math.floor(0.98 * (n - 1))]]);
    all.push(...area);
  }
  all.sort((x, y) => x - y);
  return { most: all[Math.floor(0.95 * (all.length - 1))] ?? 0, worst: all[Math.floor(0.99 * (all.length - 1))] ?? 0, bones: bones.sort((x, y) => y[1] - x[1]) };
}

/** The capsules a skirt needs most, no more than `most`: an engine's own cloth takes few of them. A palm of each hand comes
 *  first, then what covers most of the skin near the clothes. */
export function fewFor(T, perf, capsules, most = 16) {
  const solids = capsules.filter(c => c.on !== false && !c.inside && ['capsule', 'sphere'].includes(c.shape)), { partOf } = perf.rig, { palms } = mainBones(perf), H = perf.height;
  if (solids.length <= most) return solids;
  const long = c => Math.hypot(...[0, 1, 2].map(k => (c.to || c.from)[k] - c.from[k])), out = [];
  for (const i of palms.keys()) { const mine = solids.filter(c => c.bone === perf.names[i]).sort((a, b) => b.radius ** 2 * (long(b) + b.radius) - a.radius ** 2 * (long(a) + a.radius)); if (mine.length) out.push(mine[0]); }
  const lower = new Set(Object.values(perf.rig.limbs).filter(l => l.kind === 'arm').map(l => l.lower)), hung = perf.restWorld.filter((_, i) => partOf[i] === 'cloth'), rows = [];
  for (const [i, own] of bodyOf(T, perf).skin) for (let k = 0; k < own.length; k += 18) {
    const near = !hung.length || hung.some(p => Math.hypot(p.x - own[k], p.y - own[k + 1], p.z - own[k + 2]) < 0.12 * H);
    rows.push([own[k], own[k + 1], own[k + 2], near ? 1 : lower.has(i) ? 0.2 : 0.004]);
  }
  if (!rows.length) return solids.slice(0, most);
  const points = Float64Array.from(rows.flatMap(r => [r[0], r[1], r[2], 0, 0, 0])), d = new Float64Array(rows.length), bare = Float64Array.from(rows, () => 0.06 * H);
  const outside = c => away(points, ...standing(perf, c), d).map(v => Math.max(0, Math.sqrt(v) - c.radius)), sets = new Map(solids.map(c => [c, outside(c)]));
  const take = c => { const o = sets.get(c); for (let k = 0; k < bare.length; k += 1) if (o[k] < bare[k]) bare[k] = o[k]; };
  out.forEach(take);
  while (out.length < most) {
    let best = null, gain = 0;
    for (const [c, o] of sets) { if (out.includes(c)) continue; let got = 0; for (let k = 0; k < bare.length; k += 1) if (o[k] < bare[k]) got += (bare[k] - o[k]) * rows[k][3]; if (got > gain) { gain = got; best = c; } }
    if (!best) break;
    out.push(best); take(best);
  }
  return out;
}
