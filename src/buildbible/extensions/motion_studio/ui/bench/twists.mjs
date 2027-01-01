// The pieces of an arm or a leg that share out its twist, when the skeleton of one model goes into another one (`seat.mjs`): which bones
// they are, how much of the skin each of them holds along the limb, and the same shares laid on the skin of the model. A piece the model
// has not takes its share from the bone of the limb and goes with that bone in the clips of the model: there the skin stays as it was, and
// in the movements of the standard it is wrung as evenly as there. three.js comes from the caller, no screen here.

import { called } from './anatomy.mjs';
import { atRest } from './girth.mjs';
import { readName } from './rig.mjs';

const STEPS = 24, RING = 0.45, NEAR = 0.3, LEAST = 0.02, SHARED = 0.05;
/** A thing worn on an arm or a leg goes round it too. */
const WORN = /\b(brace(r|let)|vambrace|gauntlet|greave|glove|cuff|sleeve|armou?r|plate|pad|guard|band|strap|ring|watch|boot|shoe|sock|stocking|holster|sheath)s?\b/;

/** The skin of a figure at rest, all its meshes: each(hold(mesh, vertex → [[bone, weight]], place → the point in the world)). */
function skinOf(T, perf, each) {
  const number = new Map(perf.bones.map((b, i) => [b, i]));
  perf.root.updateMatrixWorld(true);
  perf.root.traverse(m => {
    if (!m.isSkinnedMesh) return;
    const { skinIndex, skinWeight } = m.geometry.attributes, own = m.skeleton.bones.map(b => number.get(b) ?? -1);
    if (!skinIndex || !skinWeight) return;
    m.skeleton.update();
    const holds = k => { const out = []; for (let c = 0; c < 4; c += 1) { const w = skinWeight.getComponent(k, c), i = own[skinIndex.getComponent(k, c)]; if (w > 0 && i >= 0) out.push([i, w]); } return out; };
    for (let k = 0; k < skinIndex.count; k += 1) each(holds(k), () => m.getVertexPosition(k, new T.Vector3()).applyMatrix4(m.matrixWorld), m, k);
  });
}

/** Where along a bone a point is, 0 … 1 from its joint to the next one, and how it lies off the line. */
export function spotOn(from, to) {
  const line = to.clone().sub(from), long = line.lengthSq() || 1;
  return p => { const off = p.clone().sub(from), s = off.dot(line) / long; return { s, off: off.addScaledVector(line, -s) }; };
}

/** The twist pieces of the arms and legs: [{ limb, what: 'upper' | 'lower', bone, next, pieces: [bone, …] from the near joint to the far one,
 *  shares(s) → Map bone → its part of the skin there, of `bone` and the pieces, one in all }]. A piece goes round the limb and lies on its line: a
 *  bone at one side of a joint holds a volume, not a twist, and is none of them; one that shares its skin with no neighbour is a thing put on. */
export function twistsOf(T, perf) {
  const limbs = Object.entries(perf.rig.limbs).filter(([id]) => /^(arm|leg)/.test(id)), chain = new Set(limbs.flatMap(([, l]) => [l.top, l.upper, l.lower, l.end, l.toe, ...(l.toes || [])])), segments = [], of = new Map();
  for (const [limb, l] of limbs) for (const [what, next] of [['upper', l.lower], ['lower', l.end]]) {
    const bone = l[what];
    if (!(bone >= 0) || !(next >= 0) || perf.restWorld[bone].distanceTo(perf.restWorld[next]) < 1e-6) continue;
    segments.push({ limb, what, bone, next, at: spotOn(perf.restWorld[bone], perf.restWorld[next]), long: perf.restWorld[bone].distanceTo(perf.restWorld[next]), rows: new Map(), pieces: [] });
  }
  // what may be a piece: of the same limb, on the bone itself, on a piece of it or beside it
  perf.bones.forEach((_, i) => {
    if (chain.has(i) || WORN.test(readName(called(perf, i)).words)) return;
    const mine = segments.filter(g => perf.rig.partOf[i] === perf.rig.partOf[g.bone] && (() => { for (let k = perf.parentOf[i]; k >= 0; k = perf.parentOf[k]) { if (k === g.bone || k === perf.parentOf[g.bone]) return true; if (chain.has(k)) return false; } return false; })());
    if (mine.length) of.set(i, mine);
  });
  if (!of.size) return [];
  const main = new Map(segments.map(g => [g.bone, g])), points = [];
  atRest(perf, () => skinOf(T, perf, (holds, place) => { if (holds.some(([i]) => of.has(i) || main.has(i))) points.push([holds, place()]); }));
  for (const [holds, p] of points) for (const [i, w] of holds) for (const g of of.get(i) || []) {
    const { s, off } = g.at(p), far = off.length(), row = g.rows.get(i) || { sum: 0, s: 0, far: 0, way: new T.Vector3(), shared: 0 };
    row.sum += w; row.shared += w * holds.reduce((a, [k, v]) => (k !== i ? a + v : a), 0); row.s += w * s; row.far += w * far; if (far > 1e-9) row.way.addScaledVector(off, w / far);
    g.rows.set(i, row);
  }
  const all = new Map();
  for (const g of segments) for (const [i, r] of g.rows) {
    const s = r.s / r.sum, joint = g.at(perf.restWorld[i]);
    if (r.shared / r.sum < SHARED || r.way.length() / r.sum > RING || s < -0.1 || s > 1.1 || joint.s < -0.15 || joint.s > 1.15 || joint.off.length() > NEAR * g.long) continue;
    const was = all.get(i);
    if (!was || Math.abs(s - 0.5) < Math.abs(was.s - 0.5)) all.set(i, { g, s });
  }
  for (const [i, { g, s }] of all) g.pieces.push([s, i]);
  const told = segments.filter(g => g.pieces.length).map(({ limb, what, bone, next, at, pieces }) => {
    const list = pieces.sort((a, b) => a[0] - b[0]).map(([, i]) => i), own = [bone, ...list], rows = Array.from({ length: STEPS + 1 }, () => own.map(() => 0));
    for (const [holds, p] of points) {
      const parts = own.map(i => holds.reduce((sum, [k, w]) => sum + (k === i ? w : 0), 0)), whole = parts.reduce((a, b) => a + b, 0);
      if (whole < 0.3) continue;  // the joint beyond holds more of it
      const k = Math.min(1, Math.max(0, at(p).s)) * STEPS, a = Math.floor(k), b = Math.min(STEPS, a + 1);
      parts.forEach((w, n) => { rows[a][n] += w * (1 - (k - a)); rows[b][n] += w * (k - a); });
    }
    const known = rows.map(r => { const sum = r.reduce((a, b) => a + b, 0); return sum > 1e-6 ? r.map(w => w / sum) : null; });
    const near = k => { for (let d = 0; d <= STEPS; d += 1) for (const j of [k - d, k + d]) if (known[j]) return known[j]; return own.map((_, n) => Number(!n)); };  // no skin there: as beside it
    const full = known.map((r, k) => r || near(k));
    return { limb, what, bone, next, pieces: list, shares(s) {
      const k = Math.min(1, Math.max(0, s)) * STEPS, a = Math.min(STEPS - 1, Math.floor(k));
      return new Map(own.map((i, n) => [i, full[a][n] + (full[a + 1][n] - full[a][n]) * (k - a)]));
    } };
  });
  points.length = 0;  // the answer outlives the skin it was read from
  return told;
}

/** The same once for a figure: while its joints are called as they are, nothing of it changes. */
export function piecesOf(T, perf) {
  if (perf._pieces?.rig !== perf.rig) perf._pieces = { rig: perf.rig, found: twistsOf(T, perf) };
  return perf._pieces.found;
}

/** The upper bones that leave their roll to their pieces: the skin at the far end of such a bone is held by a piece, and what the bone holds itself,
 *  if anything, is beside the body, where nothing rolls. */
export function looseOf(T, perf) {
  const found = piecesOf(T, perf);
  return (perf._pieces.loose ??= new Set(found.filter(g => g.what === 'upper' && g.shares(0.9).get(g.bone) < 0.5).map(g => g.bone)));
}

/** Which piece of the model is which piece of the standard, on one bone of a limb: as many as both have, in order, those that hold the
 *  nearest stretches. Both — lists of [bone, where along the bone it holds the most]. → [[piece of the standard, piece of the model]] */
export function pairPieces(a, b) {
  const few = Math.min(a.length, b.length), best = Array.from({ length: a.length + 1 }, () => Array(b.length + 1).fill(null));
  for (let i = 0; i <= a.length; i += 1) for (let j = 0; j <= b.length; j += 1) {
    const ways = i && j ? [best[i - 1][j], best[i][j - 1], { n: best[i - 1][j - 1].n + 1, off: best[i - 1][j - 1].off + Math.abs(a[i - 1][1] - b[j - 1][1]), list: [...best[i - 1][j - 1].list, [a[i - 1][0], b[j - 1][0]]] }] : [{ n: 0, off: 0, list: [] }];
    best[i][j] = ways.sort((x, y) => y.n - x.n || x.off - y.off)[0];
  }
  return best[a.length][b.length].list.slice(0, few);
}

/** Where along its bone each piece of a segment holds the most: [[piece, 0 … 1]]. */
export const middles = (g, bones = g.pieces) => bones.map(i => {
  let sum = 0, all = 0;
  for (let k = 0; k <= STEPS; k += 1) { const w = g.shares(k / STEPS).get(i); sum += w * k / STEPS; all += w; }
  return [i, all > 1e-6 ? sum / all : 0.5];
});

/** What part of the twist of the next joint a piece takes, by where along the bone it holds the skin: none at the near joint, all of it beside the
 *  far one. So skeletons share it out (a third, two thirds and the whole of it for three pieces). */
export const shareAt = s => Math.min(1, Math.max(0, s / 0.85));
/** The turn `q` round the line, radians within half a round. */
export function twistOf(q, line) { const a = 2 * Math.atan2(line.x * q.x + line.y * q.y + line.z * q.z, q.w); return a - 2 * Math.PI * Math.round(a / (2 * Math.PI)); }

const FAR = [0.17, 0.34];  // a limb swung nearly right round has no roll to tell, nor a foot whose cross line looks along the shin: it fades out between them
/** How far the roll of the turn `d` round `line` can be told at all: 1 wholly, 0 not at all. `side` — a line across it, when the roll is where that one
 *  has gone, null for the shortest turn. */
export function clearOf(d, line, side = null) {
  const x = side ? side.clone().projectOnPlane(line).normalize().applyQuaternion(d).projectOnPlane(line).length() : Math.hypot(d.w, line.x * d.x + line.y * d.y + line.z * d.z), k = Math.min(1, Math.max(0, (x - FAR[0]) / (FAR[1] - FAR[0])));
  return k * k * (3 - 2 * k);
}

/** One vertex: `joints` and `weights` of four, in place. What `from` holds of it is dealt among `parts` ([joint, share], `from` is one of them);
 *  where there are more parts than free places, the least ones go to the rest: the whole weight stays as it was. */
export function deal(joints, weights, at, from, parts) {
  const mine = [], free = [];
  let whole = 0;
  for (let c = at; c < at + 4; c += 1) if (!(weights[c] > 0)) free.push(c); else if (joints[c] === from) { whole += weights[c]; mine.push(c); }
  if (!mine.length) return false;
  const places = [...mine, ...free], own = parts.filter(([, w]) => w > LEAST).sort((a, b) => b[1] - a[1]).slice(0, places.length), sum = own.reduce((s, [, w]) => s + w, 0);
  if (!own.length) return false;
  places.forEach((c, n) => { joints[c] = own[n]?.[0] ?? 0; weights[c] = own[n] ? whole * own[n][1] / sum : 0; });
  return true;
}
