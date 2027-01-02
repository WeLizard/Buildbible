// What rides on a body: layers go after a place of the figure on the stand, a hand or the top of the head. The way of that place is written into the
// keys of the layers, so that the effect goes the same way where there is no stand: in a game, in a film. ``rides`` of a layer is the name of the bone;
// the keys of its place are then the way of the body, and growing the layer does not stretch that way. Data only, no page here.
import { boxOf } from './admix.mjs';
import { clamp, round } from './effect.mjs';
import { compileFlow } from './flow.mjs';
import { FORMAT } from './format.mjs';
import { carriedAt, isCloud, LAYER, poseAt } from './keys.mjs';

const PLACE = ['x', 'y', 'z'], RATE = 30, NEAR = 0.012, SAME = 0.004;   // pictures a second, how far the way may be from what was seen, two keys nearer than that are one
const TIED = new Set(['attract', 'orbit', 'bolt']);   // what holds particles by a point that goes with the whole cloud
/** What ``rides`` says of a layer that flies to its aim (aim.mjs): its turn belongs to the way, too. */
export const FLIES = '→';
const wayOf = l => (l.rides === FLIES ? [...PLACE, 'turn'] : PLACE);
const ofPlace = k => PLACE.some(c => k[c] !== undefined);
const planOf = l => (l.flow ? compileFlow(l.flow) : null);
/** Layers whose own way is laid by a curve from the beginning on. */
const curved = l => l.renderMode === 'trail3d' || (l.renderMode === 'mesh3d' && l.trailPath !== 'arc');

/** Where a point of a layer is seen and back: a cloud may be swollen as a whole. */
const shown = (l, p) => (l.swell ? { x: l.swell.x + (p.x - l.swell.x) * l.swell.by, y: l.swell.y + (p.y - l.swell.y) * l.swell.by, z: p.z * l.swell.by } : p);
const within = (l, p) => (l.swell ? { x: l.swell.x + (p.x - l.swell.x) / l.swell.by, y: l.swell.y + (p.y - l.swell.y) / l.swell.by, z: p.z / l.swell.by } : p);
/** Where a layer would be seen by itself, without the keys of a place. */
function own(l, at) {
  if (curved(l)) return shown(l, { x: l.xStart, y: l.yStart, z: 0 });
  const { x, y } = poseAt({ ...l, keys: undefined }, l.start + at);
  return shown(l, { x, y, z: 0 });
}
/** Takes the keys of a place away; the rest of them stays. */
function bare(l) {
  if (!l.keys) return;
  for (const k of l.keys) for (const c of wayOf(l)) delete k[c];
  l.keys = l.keys.filter(k => Object.keys(k).length > 2);
  if (!l.keys.length) delete l.keys;
}

/** As few points of a way, [second, x, y, z] in order, as keep it within ``far`` of all of them. */
export function thinned(points, far) {
  const keep = new Set([0, points.length - 1]), parts = [[0, points.length - 1]];
  while (parts.length) {
    const [a, b] = parts.pop(), from = points[a], to = points[b]; let worst = far, at = -1;
    for (let i = a + 1; i < b; i += 1) {
      const t = (points[i][0] - from[0]) / (to[0] - from[0]), off = Math.hypot(...[1, 2, 3].map(c => points[i][c] - from[c] - (to[c] - from[c]) * t));
      if (off > worst) { worst = off; at = i; }
    }
    if (at > 0) { keep.add(at); parts.push([a, at], [at, b]); }
  }
  const list = points.filter((_, i) => keep.has(i));
  return list.length === 2 && Math.hypot(...[1, 2, 3].map(c => list[1][c] - list[0][c])) < 1e-3 ? list.slice(0, 1) : list;
}
/** A point of the scene in the numbers of an effect that is carried by keys of its own. */
function uncarried(effect, t, p) {
  if (!effect.keys) return p;
  const s = carriedAt(effect, t), x = p.x - s.x, y = p.y - s.y;
  return { x: (s.cos * x + s.sin * y) / (s.wide || 1), y: (s.cos * y - s.sin * x) / (s.tall || 1), z: (p.z - s.z) / (s.deep || 1) };
}

/** How strongly what a layer gives birth to holds on to the hand: single sparks fly by themselves, smoke is drawn after it, a flame is one body with it. */
function bodily(effect, l) {
  const box = boxOf(effect, [{ ...l, visible: true }]), size = Math.max(l.particleSize, l.sizeEnd) * l.scaleStart * (l.swell?.by || 1);
  return size < Math.max(box.r * 2, box.h) * 0.12 ? 0 : l.sizeEnd > l.particleSize * 1.6 ? 0.45 : 0.85;
}
/** What can ride: particles born of other ones come where those are. */
export const canRide = (effect, ids) => effect.layers.filter(l => ids.includes(l.id) && !planOf(l)?.born);
/** Puts layers on a bone. ``roots`` — for every layer the point it is held by, {x, y}; ``way(t, l)`` — where the bone is at a second of the effect, in the
 *  numbers of the group the layer hangs in; ``bone`` — its name. */
export function follow(effect, layers, roots, way, bone) {
  const parents = new Set(effect.layers.map(l => planOf(l)?.born?.params.layer).filter(Boolean));
  for (const l of layers) {
    const life = l.end - l.start, many = Math.max(1, Math.ceil(life * RATE)), root = roots.get(l.id), lies = l.renderMode === 'surface3d', points = [];
    const kept = l.rides ? { behind: l.behind, hold: l.hold } : null;   // what a person has set since then stays
    bare(l); delete l.behind; const hold = isCloud(l) ? bodily(effect, l) : 0;
    for (let i = 0; i <= many; i += 1) {
      const at = life * i / many, p = uncarried(effect, l.start + at, way(l.start + at, l)), me = own(l, at), to = within(l, { x: p.x + me.x - root.x, y: lies ? me.y : p.y + me.y - root.y, z: p.z });
      points.push([at, ...PLACE.map(c => clamp(to[c], LAYER[c][4], LAYER[c][5]))]);
    }
    const room = FORMAT.keys.most - (l.keys?.length || 0); let far = NEAR / (l.swell?.by || 1), list = thinned(points, far);
    while (list.length > room) { far *= 1.5; list = thinned(points, far); }
    const keys = l.keys ||= [];
    for (const [at, x, y, z] of list) {
      let k = keys.find(one => Math.abs(one.at - at) < SAME); if (!k) { k = { at: round(at, 4), ease: 'linear' }; keys.push(k); }
      Object.assign(k, { x: round(x, 4), y: round(y, 4), z: round(z, 4) });
    }
    keys.sort((a, b) => a.at - b.at);
    l.rides = bone;
    // what has flown out stays in the air while the hand goes on, unless a particle lives as long as the layer and is a part of the thing
    const tied = l.flow?.nodes.some(n => n.enabled && TIED.has(n.type));
    delete l.behind; delete l.hold;
    if (kept) { if (kept.behind) l.behind = true; if (kept.hold) l.hold = kept.hold; } else if (isCloud(l) && (parents.has(l.id) || (!tied && l.particleLife < life * 0.9))) { l.behind = true; if (hold) l.hold = hold; }
  }
}
/** Lets layers go: they stand where they stood before. */
export function letGo(layers) { for (const l of layers) if (l.rides) unlaid(l); }
export function unlaid(l) { if (!l.rides) return; bare(l); for (const key of ['rides', 'behind', 'hold']) delete l[key]; }
/** Does to a layer what ``how`` does, and the way of the body stays: only the place of the layer beside the bone is another one. */
export function keepingWay(l, how) {
  if (!l.rides) { how(l); return; }
  const was = (l.keys || []).filter(ofPlace).map(k => ({ at: k.at, p: shown(l, { x: 0, y: 0, z: 0, ...k }), me: own(l, k.at) }));
  how(l);
  for (const { at, p, me } of was) {
    const k = l.keys.find(one => one.at === at), now = own(l, at), to = within(l, { x: p.x + now.x - me.x, y: p.y + now.y - me.y, z: p.z });
    for (const c of PLACE) if (k[c] !== undefined) k[c] = round(clamp(to[c], LAYER[c][4], LAYER[c][5]), 4);
  }
}
/** The keys of a layer that a person has put: those of the way of a body are not for the hand. */
export const ownKeys = one => (one.rides ? (one.keys || []).filter(k => Object.keys(k).some(c => c !== 'at' && c !== 'ease' && !wayOf(one).includes(c))) : one.keys || []);
