// A thing in the hand: a pan, a broom, a rolling pin. The hand is known by its knuckles, the handle by the shape of the
// thing: it is the thinner end of its longest side. So any thing lies in any hand as it is held in life: the handle across
// the palm, the head of the thing on the side of the thumb. The screen and the transfer without a window (take_cli.mjs)
// hold things by this one code. No scene: three.js comes from the caller.
import { endOf } from './anatomy.mjs';
import { evalCurve } from './doc.mjs';
import { atRest } from './girth.mjs';
import { closeRound, palmOf } from './grip.mjs';
import { overlay, soft } from './overlay.mjs';

const SLICES = 40;
const THIN = 1.7;        // the handle goes on until the thing is so many times wider than its end
const FILLS = [0.1, 0.3];  // a hand holds a handle that is so thick at least and at most, half of it in shares of the width of the palm
const ROUND = 1.25;      // a handle that is wider than it is thick by more than this is held by its sides
const EASE = 0.2;        // seconds: so long the helping hand comes to the handle and leaves it
const REACH = 0.012;     // a hand that is farther from its place on the handle than this does not hold it, shares of the height
const AWAY = 0.03;       // so far from the handle it is as bad as a wrist at the end of what it can
const DEEP = 0.012;      // a thing may be so far under the skin, shares of the height: fur and cloth give way
const LONG = 0.07;       // seconds: a frame or two of a quick swing nobody sees
export const TOUCH = 0.02;  // metres: a thing so near to its target hits it, their surfaces are known by points
const POINTS = 700;
const OTHER = { L: 'R', R: 'L' };
const WHOSE = { L: 'Левая', R: 'Правая' };
const INTO = { head: 'в голову', torso: 'в туловище', root: 'в туловище', armL: 'в левую руку', armR: 'в правую руку', legL: 'в левую ногу', legR: 'в правую ногу' };

const spread = (list, n) => (list.length <= n ? list : Array.from({ length: n }, (_, k) => list[Math.floor(k * list.length / n)]));
const selectedFingers = (perf, side, selected) => {
  const all = perf.rig.fingers[side] || {};
  if (!Array.isArray(selected)) return all;
  const names = new Set(selected), aliases = { pinky: 'little' };
  return Object.fromEntries(Object.entries(all).filter(([name]) => names.has(aliases[name] || name)));
};

/** Points of the surface of a model, [x, y, z] of its own space: the corners of its triangles and, where a triangle is
 *  large, places inside of it, so that a flat side is known as well as a round one. */
function surface(T, model, n = POINTS) {
  model.updateMatrixWorld(true);
  const home = model.matrixWorld.clone().invert(), tri = [], v = [0, 1, 2].map(() => new T.Vector3());
  model.traverse(o => {
    if (!o.isMesh || !o.geometry?.attributes.position) return;
    const { index, attributes: { position } } = o.geometry, count = index ? index.count : position.count;
    for (let f = 0; f + 2 < count; f += 3) {
      v.forEach((p, k) => o.getVertexPosition(index ? index.getX(f + k) : f + k, p).applyMatrix4(o.matrixWorld).applyMatrix4(home));
      const area = v[1].clone().sub(v[0]).cross(v[2].clone().sub(v[0])).length() / 2;
      if (area > 0) tri.push({ p: v.map(p => p.clone()), area });
    }
  });
  if (!tri.length) return [];
  const all = tri.reduce((s, t) => s + t.area, 0), out = [];
  let sum = 0, k = 0;
  for (const { p, area } of tri) {
    sum += area;
    while (k < n && (k + 0.5) / n * all <= sum) {  // a row of numbers that fills a triangle evenly, the same every time
      let a = (k * 0.7548776662466927) % 1, b = (k * 0.5698402909980532) % 1;
      if (a + b > 1) { a = 1 - a; b = 1 - b; }
      out.push(p[0].clone().addScaledVector(p[1].clone().sub(p[0]), a).addScaledVector(p[2].clone().sub(p[0]), b));
      k += 1;
    }
  }
  const box = new T.Box3().setFromPoints(tri.flatMap(t => t.p));  // the farthest corners: they are what hits and what goes into the floor
  for (const axis of ['x', 'y', 'z']) for (const end of ['min', 'max']) out.push(tri.flatMap(t => t.p).reduce((best, p) => (Math.abs(p[axis] - box[end][axis]) < Math.abs(best[axis] - box[end][axis]) ? p : best)).clone());
  return out;
}

/** The handle of a thing, in the space of its model: { from: the end of it, dir: from there to the head, flat: across the
 *  flat of the thing, long: how long the handle is, all: how long the thing is, half: [half of its width in the flat of the
 *  thing, half of its thickness], edge: how round its edges are, 0 to 1 of the thinner half, at(x): the middle of the handle `x` from its end }. */
export function handleOf(T, model) {
  const points = surface(T, model, 4000);
  if (points.length < 8) throw new Error('у предмета нет поверхности: держать нечего');
  const box = new T.Box3().setFromPoints(points), size = box.getSize(new T.Vector3()), axes = ['x', 'y', 'z'].sort((a, b) => size[b] - size[a]), [l, w, f] = axes, all = size[l];
  const slice = Array.from({ length: SLICES }, () => ({ w: [Infinity, -Infinity], f: [Infinity, -Infinity], n: 0, own: [] }));
  for (const p of points) {
    const s = slice[Math.min(SLICES - 1, Math.floor((p[l] - box.min[l]) / all * SLICES))];
    for (const a of ['w', 'f']) { const x = p[a === 'w' ? w : f]; s[a][0] = Math.min(s[a][0], x); s[a][1] = Math.max(s[a][1], x); }
    s.n += 1; s.own.push(p);
  }
  const wide = s => (s.n ? Math.max(s.w[1] - s.w[0], s.f[1] - s.f[0]) : null), row = slice.map(wide), known = row.filter(v => v !== null);
  row.forEach((v, k) => { if (v === null) row[k] = row.slice(0, k).findLast(x => x !== null) ?? known[0]; });
  // the end itself is rounded: a little way from it the handle has its thickness
  const mean = (a, b) => { const list = row.slice(a, b).sort((x, y) => x - y); return list[list.length >> 1]; }, third = Math.floor(SLICES / 4), low = mean(1, third), high = mean(SLICES - third, SLICES - 1), up = high < low * 0.98;
  const line = up ? [...row].reverse() : row, own = up ? [...slice].reverse() : slice, thin = Math.min(low, high);
  let to = line.findIndex((v, k) => k > 1 && v > THIN * thin);
  if (to < 0) to = SLICES;
  const held = own.slice(1, Math.max(3, to)).filter(s => s.n), usual = of => { const v = held.map(of).sort((x, y) => x - y); return v[v.length >> 1]; }, middle = a => usual(s => (s[a][0] + s[a][1]) / 2), half = a => usual(s => (s[a][1] - s[a][0]) / 2);
  // across its corners a square handle is wider than a round one: so much are its edges rounded
  const sides = [half('w'), half('f')].map(v => Math.max(1e-4, v)), corner = usual(s => { const [a, b] = ['w', 'f'].map(x => (s[x][0] + s[x][1]) / 2), [hw, hf] = ['w', 'f'].map(x => Math.max(1e-4, (s[x][1] - s[x][0]) / 2)), far = Math.max(...s.own.map(p => Math.abs(p[w] - a) + Math.abs(p[f] - b))) / Math.SQRT2; return ((hw + hf) / Math.SQRT2 - far) / (Math.SQRT2 - 1) / Math.min(hw, hf); });
  const unit = (axis, k = 1) => { const v = new T.Vector3(); v[axis] = k; return v; }, dir = unit(l, up ? -1 : 1), from = new T.Vector3();
  from[l] = up ? box.max[l] : box.min[l]; from[w] = middle('w'); from[f] = middle('f');
  return { from, dir, flat: unit(f), all, long: all * to / SLICES, half: sides, edge: Math.min(1, Math.max(0, corner)), at: x => from.clone().addScaledVector(dir, x) };
}

/** A reviewed grip point, in the loaded GLB scene coordinates. Dimensions describe the full cross-section. */
export function gripHandle(T, model, grip, palmWidth) {
  const points = surface(T, model, 4000);
  if (points.length < 8) throw new Error('у предмета нет поверхности: проверить хват нечем');
  const dir = new T.Vector3(...grip.axis).normalize(), flat = new T.Vector3(...grip.flat);
  flat.addScaledVector(dir, -flat.dot(dir));
  if (flat.lengthSq() < 1e-8) throw new Error('направление плоской стороны хвата параллельно оси');
  flat.normalize();
  const point = new T.Vector3(...grip.point), extent = points.map(p => p.dot(dir));
  const min = Math.min(...extent), max = Math.max(...extent), at = point.dot(dir), ahead = max - at, all = max - min;
  if (!(all > 1e-5) || !(ahead > 1e-5)) throw new Error('точка хвата или ось не попадают в модель; проверьте хват в карточке');
  const last = Math.min(ahead, 0.62 * palmWidth), from = point.clone().addScaledVector(dir, -last);
  const length = ahead + last, width = grip.width, depth = grip.depth;
  return { from, dir, flat, all, long: length, half: [width / 2, depth / 2], edge: 0,
    at: x => from.clone().addScaledVector(dir, x) };
}

/** Which hands of this figure can hold a thing. */
export const holders = perf => ['R', 'L'].filter(s => perf.rig.limbs[`arm${s}`]);

/**
 * Put a thing into the hand `side`. `long`: how long it is, metres (without it as in the file when the hand can hold such a
 * handle, otherwise so long that it can; but no longer than the figure is high); `both`: the other hand takes the handle too. Returns { holder, hand, side, both, file, long, size(v), drop() }: `hand` is
 * the group to move it by hand: x — along the handle to the head, z — out of the palm, the turns round the same.
 */
export function holdThing(T, perf, model, side, { long = 0, both = false, grip = null } = {}) {
  const palm = palmOf(T, perf, side);
  if (!palm) throw new Error(`у персонажа нет ${side === 'L' ? 'левой' : 'правой'} руки: предмет держать нечем`);
  if (both && !perf.rig.limbs[`arm${OTHER[side]}`]) throw new Error('у персонажа одна рука: вдвоём держать нечем');
  const own = grip ? gripHandle(T, model, grip, palm.wide) : handleOf(T, model), holder = new T.Group(), hand = new T.Group(), fit = new T.Group();
  // the thing in the axes of its handle, those in the axes of the palm
  const up = own.flat, home = new T.Matrix4().makeBasis(own.dir, up, own.dir.clone().cross(up)), y = palm.out.clone().cross(palm.dir), inHand = y.dot(palm.along) > 0 ? -1 : 1;
  const face = new T.Matrix4().makeBasis(new T.Vector3(1, 0, 0), new T.Vector3(0, inHand, 0), new T.Vector3(0, 0, inHand));  // the upper side looks back to the wrist: a blow is struck with the bottom
  fit.quaternion.setFromRotationMatrix(face.multiply(home.invert()));
  fit.add(model); hand.add(fit); holder.add(hand);
  hand.rotation.order = 'ZYX';  // the turn round the handle is round the handle however it is tilted
  const bone = perf.bones[palm.bone], turn = perf.restTurn[palm.bone].clone().invert(), prop = { holder, hand, model, side, both, palm, bone: palm.bone, file: own.all, grip: grip ? { ...grip } : null };
  prop.size = v => {  // called again after the thing is turned: another side of the handle lies in the palm
    const k = v / own.all, [w0, f0] = own.half.map(x => x * k), a = hand.rotation.x, length = own.long * k, w = palm.wide;
    // one hand holds the end of the handle; of two hands the leading one is nearer to the head and the other one behind it
    const step = Math.min(w, Math.max(0, (length - w) * 0.9)), last = Math.min(length / 2, 0.62 * w);
    const at = prop.both && !grip ? Math.min(last + step, Math.max(last, length - w / 2)) : last;
    fit.scale.setScalar(k);
    fit.position.copy(own.at(at / k)).multiplyScalar(-k).applyQuaternion(fit.quaternion);
    atRest(perf, () => {
      const s = bone.getWorldScale(new T.Vector3());
      holder.scale.set(1 / s.x, 1 / s.y, 1 / s.z);
      holder.position.copy(palm.lies(Math.hypot(w0 * Math.cos(a), f0 * Math.sin(a)), Math.hypot(w0 * Math.sin(a), f0 * Math.cos(a)))).sub(perf.restWorld[palm.bone]).applyQuaternion(turn).divide(s);
      holder.quaternion.copy(turn).multiply(new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(palm.dir, y, palm.out)));
    });
    Object.assign(prop, { long: v, half: [w0, f0], edge: own.edge * Math.min(w0, f0), thick: Math.sqrt(w0 * f0), handle: length, helper: last - at, end: -at });
  };
  prop.drop = () => holder.removeFromParent();
  // the turns of the thing in words that mean the same for both hands: round the handle, its head to the fingers, its head off the palm
  const like = y.dot(palm.along) > 0 ? 1 : -1;
  prop.turns = () => ({ round: like * hand.rotation.x, fingers: like * hand.rotation.z, off: -hand.rotation.y });
  prop.turnTo = ways => { const { round, fingers, off } = { ...prop.turns(), ...ways }; hand.rotation.set(like * round, -off, like * fingers); prop.size(prop.long); };
  prop.place = () => ({ long: prop.long, both: prop.both, at: hand.position.toArray(), turn: hand.rotation.toArray().slice(0, 3) });
  prop.put = ({ long: v = prop.long, both: two = false, at = hand.position.toArray(), turn: r = hand.rotation.toArray() }) => { prop.both = two; hand.position.fromArray(at); hand.rotation.set(r[0], r[1], r[2]); prop.size(v); };
  const thick = Math.sqrt(own.half[0] * own.half[1]), [least, most] = FILLS.map(v => v * palm.wide);
  prop.size(grip ? own.all : long > 0 ? long : Math.min(own.all * Math.min(most, Math.max(least, thick)) / thick, perf.height));
  bone.add(holder);
  holder.updateMatrixWorld(true);
  return prop;
}

/** Where the handle is now: a point of it `x` metres from the palm of the hand that leads, and its line in the scene. */
function axisNow(T, prop, x = 0) {
  prop.holder.updateWorldMatrix(true, true);
  const dir = new T.Vector3(1, 0, 0).applyQuaternion(prop.hand.getWorldQuaternion(new T.Quaternion())), on = prop.hand.getWorldPosition(new T.Vector3()), palm = prop.holder.getWorldPosition(new T.Vector3());
  return { dir, at: on.addScaledVector(dir, palm.sub(on).dot(dir) + x) };
}

/** The handle as it lies in a hand at rest: the bar the fingers close on (grip.mjs `closeRound`). `out`: where that palm looks, in
 *  the axes of the thing; the hand that leads needs none, the thing is in it. */
function barIn(T, perf, prop, palm, out = null) {
  if (!out) {
    prop.holder.updateWorldMatrix(true, true);
    const q = prop.hand.getWorldQuaternion(new T.Quaternion()), ax = (x, y, z) => new T.Vector3(x, y, z).applyQuaternion(q);
    return { at: axisNow(T, prop).at, dir: ax(1, 0, 0), y: ax(0, 1, 0), z: ax(0, 0, 1), half: [prop.half[1], prop.half[0]], edge: prop.edge };
  }
  const side = palm.dir.clone().cross(palm.out), lie = (a, b) => palm.out.clone().multiplyScalar(a).addScaledVector(side, b);
  return { at: placeOf(prop, palm, out), dir: palm.dir, y: lie(out.y, -out.z), z: lie(out.z, out.y), half: [prop.half[1], prop.half[0]], edge: prop.edge };
}

/** Where the handle lies in a palm that looks to this side of it. */
const placeOf = ({ half: [w, f] }, palm, out) => palm.lies(Math.hypot(w * out.z, f * out.y), Math.hypot(w * out.y, f * out.z));

const stretch = (long, { from = 0, to = long } = {}) => { const a = Math.max(0, from), b = Math.min(long, to); if (!(b > a)) throw new Error('отрезок для предмета: конец должен быть позже начала'); return [a, b]; };
const strengthOf = (from, to, long) => t => Math.min(from > 1e-3 ? soft((t - from) / EASE) : 1, to < long - 1e-3 ? soft((to - t) / EASE) : 1);

const laidFor = (hand, layer) => Object.assign(layer, { hand });

/** The moments of a stretch, every frame of it. */
const framesOf = ([from, to], fps) => { const n = Math.max(2, Math.round((to - from) * fps) + 1); return Array.from({ length: n }, (_, k) => from + (to - from) * k / (n - 1)); };

/** The fingers of the hand lie round the handle over the whole stretch, whatever they do in the movement itself. Returns the layer, or null for a hand without fingers. */
export function closeHand(it, prop, side, long, fps = 30, part) {
  const { perf } = it, { T } = perf, leads = side === prop.side;
  const selected = prop.grip?.fingers;
  let solver = perf;
  if (Array.isArray(selected)) {
    const fingers = selectedFingers(perf, side, selected);
    solver = Object.create(perf);
    solver.rig = { ...perf.rig, fingers: { ...perf.rig.fingers, [side]: fingers } };
  }
  const palm = palmOf(T, perf, side), shut = atRest(solver, () => closeRound(T, solver, side, barIn(T, solver, prop, palm, leads ? null : prop.other)));
  if (!shut) return null;
  const [from, to] = stretch(long, part), list = [...shut.keys()];
  return laidFor(side, overlay(it, `${WHOSE[side]} кисть держит предмет`, list, framesOf([from, to], fps), () => list.forEach(i => perf.bones[i].quaternion.copy(shut.get(i))), strengthOf(from, to, long)));
}

/** Puts the hand `side` on the handle beside the one that leads, its thumb to the head of the thing too: returns (out) → () → how far
 *  it is from its place, metres. `out`: where its palm looks, in the axes of the thing. */
export function reacher(perf, prop, side) {
  const { T } = perf, palm = palmOf(T, perf, side), limb = perf.rig.limbs[`arm${side}`], back = perf.restTurn[limb.end].clone().invert(), own = v => v.clone().applyQuaternion(back);
  const basis = (a, b) => new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(a, b, a.clone().cross(b))), home = basis(own(palm.dir), own(palm.out)).invert();
  return out => {
    const grip = own(placeOf(prop, palm, out).sub(perf.restWorld[limb.end]));
    return () => {
      const { dir, at } = axisNow(T, prop, Math.max(prop.helper, prop.end + prop.hand.position.x + 0.3 * palm.wide)), turn = basis(dir, out.clone().applyQuaternion(prop.hand.getWorldQuaternion(new T.Quaternion()))).multiply(home);
      return perf.solveLimb(limb, at.sub(grip.clone().applyQuaternion(turn)), turn);
    };
  };
}

/** The side of the handle the palm of the other hand lies on: one for the whole movement, a hand that holds does not slide round. It
 *  is where the arm reaches it and the wrist is bent and wound the least over these moments; a flat handle is not held by its edges. */
function sideFor(it, prop, side, times) {
  const { perf, doc, sources } = it, { T } = perf, limb = perf.rig.limbs[`arm${side}`], list = [limb.upper, limb.lower, limb.end], reach = reacher(perf, prop, side), [w, f] = prop.half, flat = Math.max(w, f) > ROUND * Math.min(w, f);
  const ways = Array.from({ length: 24 }, (_, k) => k).filter(k => !flat || k % 6 !== 3).map(k => { const a = Math.PI * k / 12, out = new T.Vector3(0, Math.sin(a), Math.cos(a)); return { out, put: reach(out), cost: 0 }; });
  for (const t of times) {
    perf.pose(t, doc, sources, false);
    const was = list.map(i => perf.bones[i].quaternion.clone());
    for (const way of ways) {
      const far = way.put(), { angle, limit, turn, turnWay, has } = endOf(T, perf, limb);
      way.cost += (far / (AWAY * perf.height)) ** 2 + (angle / limit) ** 4 + (turn / has[turnWay]) ** 4;  // one frame of a broken wrist is worse than many of a bent one
      list.forEach((i, k) => perf.bones[i].quaternion.copy(was[k])); perf.bones[limb.upper].updateMatrixWorld(true);
    }
  }
  return ways.reduce((a, b) => (b.cost < a.cost ? b : a)).out;
}

/** The other hand takes the handle behind the one that leads. Returns the layer; `prop.other` keeps where its palm looks,
 *  `prop.missed` — how far the hand was from its place, by moments. */
export function helpHand(it, prop, long, fps = 30, part) {
  const { perf } = it, side = OTHER[prop.side], limb = perf.rig.limbs[`arm${side}`], [from, to] = stretch(long, part), times = framesOf([from, to], fps);
  prop.other = sideFor(it, prop, side, spread(times, 40)); prop.missed ||= [];
  const put = reacher(perf, prop, side)(prop.other);
  return laidFor(side, overlay(it, `${WHOSE[side]} рука держится за предмет`, [limb.upper, limb.lower, limb.end], times, (k, t) => { prop.missed.push({ t, by: put() }); }, strengthOf(from, to, long)));
}

/** Stretches that touch each other are one. */
const joined = parts => [...parts].sort((a, b) => a.from - b.from).reduce((out, { from, to }) => { const last = out.at(-1); if (last && from - last.to < 1e-3) last.to = Math.max(last.to, to); else out.push({ from, to }); return out; }, []);

/** All the hands do for a thing: the layers they were laid in. `parts`: where it is held and with how many hands, [{ from, to, both }];
 *  the hand that leads does not open where the other one comes or goes. */
export function takeHold(it, prop, long, fps, parts = [{ from: 0, to: long, both: prop.both }]) {
  const other = OTHER[prop.side];
  prop.missed = [];
  return [...joined(parts).map(p => closeHand(it, prop, prop.side, long, fps, p)), ...joined(parts.filter(p => p.both)).flatMap(p => [helpHand(it, prop, long, fps, p), closeHand(it, prop, other, long, fps, p)])].filter(Boolean);
}

/** What is left of the stretches outside of this one. */
const without = (parts, { from, to }) => parts.flatMap(p => [{ ...p, to: Math.min(p.to, from) }, { ...p, from: Math.max(p.from, to) }]).filter(p => p.to - p.from > 1e-3);
const crosses = (a, b) => Math.min(a.to, b.to) - Math.max(a.from, b.from) > 1e-3;

/** One more stretch among those of a hold: it takes its place, what is left of the others stays. */
export const among = (parts, { from, to, both }) => [...without(parts, { from, to }), { from, to, both }].sort((a, b) => a.from - b.from);

/** A layer that lets its bones go for this stretch and takes them again after it. */
function letGo(layer, { from, to }) {
  const bones = Object.fromEntries(Object.entries(layer.bones).map(([name, bone]) => {
    const { r, ...rest } = bone;
    if (!r?.length) return [name, bone];  // a person has only moved it, here in this layer
    const key = (t, v = evalCurve(r, t, 3)) => ({ t, v, e: 'line' }), a = from - EASE, b = to + EASE;
    return [name, { ...rest, r: [...r.filter(k => k.t < a - 1e-6), ...(a > r[0].t ? [key(a)] : []), key(from, [0, 0, 0]), key(to, [0, 0, 0]), ...(b < r.at(-1).t ? [key(b)] : []), ...r.filter(k => k.t > b + 1e-6)] }];
  }));
  return { ...layer, bones };
}

/** A hand holds one thing at a time: where it takes another one (`taken`: [{ hand, from, to }]), it lets go of this. Gives the layer as it is then, or null. */
function giveWay(layer, taken) {
  let now = layer;
  for (const one of taken) {
    const { grip, hand } = now, lead = one.hand === grip.side;
    if (!grip.parts.some(p => crosses(p, one) && (lead || p.both))) continue;
    const parts = lead ? without(grip.parts, one) : grip.parts.flatMap(p => (p.both && crosses(p, one) ? among([p], { from: Math.max(p.from, one.from), to: Math.min(p.to, one.to), both: false }) : [p]));
    // the hand that leads lets go of the thing: the other one does not hold it alone
    now = { ...(lead || hand === one.hand ? letGo(now, one) : now), grip: { ...grip, parts } };
    if (!parts.some(p => hand === grip.side || p.both)) return null;
  }
  return now;
}

/**
 * Lays the hold of a thing in place of the one laid before: the thing has one place in the hand, so when it is moved or another
 * stretch is held, all of it is laid again. Its layers remember it: `grip` = { thing, side, parts, place }. They stay where they were
 * among the others: what a person has corrected over them stays, and where he has moved the arm that leads the other hand comes
 * after it. With `asIs` they stay as weak or switched off as they were. When it cannot, all is as before.
 */
export function holdAgain(it, prop, long, fps, parts, asIs = false) {
  const { perf } = it, before = it.doc.layers, other = OTHER[prop.side], old = l => l.grip?.thing === prop.path, were = before.filter(old), first = before.findIndex(old), at = first < 0 ? before.length : first;
  const twos = parts.filter(p => p.both), taken = [...joined(parts).map(p => ({ ...p, hand: prop.side })), ...joined(twos).map(p => ({ ...p, hand: other }))];
  const rest = list => list.flatMap(l => { if (old(l)) return []; const left = l.grip ? giveWay(l, taken) : l; return left ? [left] : []; }), under = rest(before.slice(0, at)), over = rest(before.slice(at));
  const fingers = side => Object.values(selectedFingers(perf, side, prop.grip?.fingers)).flat(), arm = perf.rig.limbs[`arm${other}`], own = new Set([...fingers(prop.side), ...(twos.length ? [arm.upper, arm.lower, arm.end, ...fingers(other)] : [])].map(i => perf.names[i]));
  it.doc.layers = [...under, ...over.map(l => ({ ...l, bones: Object.fromEntries(Object.entries(l.bones).filter(([name]) => !own.has(name))) }))];
  try {
    const laid = takeHold(it, prop, long, fps, parts), grip = { thing: prop.path, side: prop.side, parts, place: prop.place(), ...(prop.grip ? { physics: prop.grip } : {}) };
    laid.forEach((l, k) => { const was = asIs && were[k]?.name === l.name && were[k]; Object.assign(l, was && { on: was.on, solo: was.solo, weight: was.weight }, { grip }); });
    it.doc.layers = [...under, ...laid, ...over];
    return laid;
  } catch (e) { it.doc.layers = before; throw e; }
}

/** The hold of this thing as its layers remember it: { thing, parts, place }, or null. */
export const holdOf = (doc, thing) => doc.layers.find(l => l.grip && l.grip.thing === thing)?.grip || null;

/** A model that stands in the scene for the thing to hit: `long` — its largest side, metres. */
export function standTarget(T, perf, model, { long = 0, turn = 180 } = {}) {
  const root = new T.Group(), size = new T.Box3().setFromObject(model).getSize(new T.Vector3()), file = Math.max(size.x, size.y, size.z);
  if (!(file > 0)) throw new Error('у цели нет поверхности: бить не по чему');
  if (long > 0) model.scale.multiplyScalar(long / file);
  model.updateMatrixWorld(true);
  const box = new T.Box3().setFromObject(model), middle = box.getCenter(new T.Vector3());
  model.position.x -= middle.x; model.position.z -= middle.z; model.position.y -= box.min.y;
  root.add(model);
  root.quaternion.setFromAxisAngle(new T.Vector3(0, 1, 0), Math.atan2(perf.front.x, perf.front.z) + turn * Math.PI / 180);
  root.updateMatrixWorld(true);
  return { root, long: long > 0 ? long : file };
}

/**
 * What the thing does over the movement: `pose(t)` puts the figure. Returns a row a frame:
 * { t, low: the lowest place of the thing over the floor, at: the middle of its head, speed, deep, into }.
 */
export function followThing(T, perf, prop, pose, long, fps) {
  const cloud = surface(T, prop.model), n = Math.max(2, Math.round(long * fps) + 1), rows = [], solid = perf.solid, v = new T.Vector3();
  const arms = new Set([`arm${prop.side}`, ...(prop.both ? [`arm${OTHER[prop.side]}`] : [])]), few = spread(cloud, 160);
  const along = p => p.clone().applyMatrix4(prop.model.matrixWorld);
  let last = null;
  for (let f = 0; f < n; f += 1) {
    const t = Math.min(long, f / fps);
    pose(t);
    const { dir, at } = axisNow(T, prop), now = cloud.map(along), far = now.map(p => v.copy(p).sub(at).dot(dir)), end = Math.max(...far), head = now.filter((_, k) => far[k] > end - 0.35 * prop.long), middle = head.reduce((s, p) => s.add(p), new T.Vector3()).divideScalar(head.length);
    const inside = solid ? solid.into(few.map(along), arms) : { deep: 0, into: '' };
    rows.push({ t, low: Math.min(...now.map(p => p.y)), at: middle, speed: last ? middle.distanceTo(last) * fps : 0, ...inside });
    last = middle;
  }
  rows[0].speed = rows[1].speed;
  return rows;
}

/** How near the thing comes to its target at these moments: metres between their surfaces. */
export function reachOf(T, prop, target, pose, times) {
  const cells = new Map(), size = 0.05, key = (x, y, z) => `${Math.floor(x / size)},${Math.floor(y / size)},${Math.floor(z / size)}`, stands = surface(T, target.root, 3000).map(p => p.applyMatrix4(target.root.matrixWorld));
  for (const p of stands) { const k = key(p.x, p.y, p.z); if (!cells.has(k)) cells.set(k, []); cells.get(k).push(p); }
  const cloud = surface(T, prop.model, 900);
  return times.map(t => {
    pose(t);
    prop.holder.updateWorldMatrix(true, true);
    let least = Infinity;
    for (const c of cloud) {
      const p = c.clone().applyMatrix4(prop.model.matrixWorld), near = [];
      for (let x = -1; x <= 1; x += 1) for (let y = -1; y <= 1; y += 1) for (let z = -1; z <= 1; z += 1) near.push(...(cells.get(key(p.x + x * size, p.y + y * size, p.z + z * size)) || []));
      for (const q of near.length ? near : least > size ? spread(stands, 300) : []) least = Math.min(least, p.distanceTo(q));
    }
    return least;
  });
}

/** The stretches where `test` says yes for longer than an instant: [first frame, last frame, the row where `value` is the most]. */
function runs(rows, fps, value) {
  const out = [];
  let from = -1, worst = -1;
  rows.concat(null).forEach((r, f) => {
    const v = r ? value(r) : 0;
    if (v > 0) { if (from < 0) { from = f; worst = f; } if (v > value(rows[worst])) worst = f; return; }
    if (from >= 0 && (f - from) / fps >= LONG) out.push([from, f - 1, worst]);
    from = -1;
  });
  return out;
}

/** The findings about a thing, as the check of a movement tells its own (performer.mjs `check`). */
export function thingMarks(perf, prop, rows, fps) {
  const h = perf.height, marks = [], short = rows.map(() => 0), cm = v => Math.round(v * 100), helper = perf.rig.limbs[`arm${OTHER[prop.side]}`]?.end;
  const add = (kind, a, b, f, value, limit, text, hand = prop.bone) => marks.push({ kind, part: perf.rig.partOf[hand], bone: perf.names[hand], from: a / fps, to: b / fps, when: f / fps, value: value * 100, limit: limit * 100, unit: 'см', text });
  for (const [a, b, f] of runs(rows, fps, r => (r.deep > DEEP * h ? r.deep : 0))) add('thing', a, b, f, rows[f].deep, DEEP * h, `Предмет входит ${INTO[rows[f].into] || 'в тело'} на ${cm(rows[f].deep)} см`);
  for (const [a, b, f] of runs(rows, fps, r => (r.low < -DEEP * h ? -r.low : 0))) add('thing', a, b, f, -rows[f].low, DEEP * h, `Предмет уходит в пол на ${cm(-rows[f].low)} см`);
  for (const { t, by } of prop.missed || []) { const f = Math.min(rows.length - 1, Math.round(t * fps)); short[f] = Math.max(short[f], by); }
  for (const [a, b, f] of runs(short, fps, by => (by > REACH * h ? by : 0))) add('thing', a, b, f, short[f], REACH * h, `${WHOSE[OTHER[prop.side]]} рука не дотягивается до рукояти на ${cm(short[f])} см`, helper);
  return marks.sort((a, b) => a.from - b.from);
}
