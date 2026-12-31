// What is done to a hand over a whole stretch at once, as a layer of corrections of its own: the arm does what the other one
// does, mirrored; the fingers keep the hold they have at one moment; the hand comes to the body it hangs next to. A film shows
// one hand and hides the other, so the hidden one is often only guessed. The layer may be weakened or taken away as any other.
// No scene: the figure comes with `it` (take.mjs), three.js with the figure.
import { overlay, soft } from './overlay.mjs';
import { feeler } from './touch.mjs';

const STEP = 1 / 12;     // seconds between the keys
const EASE = 0.35;       // so long the hand takes to come and to leave
const FAR = 0.13;        // a hand farther from the body than this does not hang next to it, shares of the height
const LEAVE = 0.008;     // the skin is known by few points (half of a cell of touch.mjs): so near they are when the skins meet, shares of the height
const TRIES = 3;
const OTHER = { L: 'R', R: 'L' }, WHOSE = { L: 'Левая', R: 'Правая' }, WHERE = ['head', 'torso', 'legL', 'legR'];

/** What can be done, with the words for the button and for the layer. */
export const HAND_WAYS = {
  mirror: { title: 'Повторить за другой', layer: s => `${WHOSE[s]} рука как другая`, hint: 'Рука делает то же, что другая, зеркально — вместе с пальцами. Для руки, которую в ролике закрыло тело' },
  stay: { title: 'Встать как другая сейчас', layer: s => `${WHOSE[s]} рука стоит как другая`, hint: 'Рука держит зеркальную позу другой руки с кадра, который на экране' },
  grip: { title: 'Держать хват', layer: s => `${WHOSE[s]} кисть держит хват`, hint: 'Пальцы остаются такими, как на кадре, который на экране' },
  press: { title: 'Прижать к телу', layer: s => `${WHOSE[s]} кисть прижата`, hint: 'Кисть, которая висит рядом с телом или вошла в него, ложится на поверхность' },
};

/** What this figure can do with this hand: a list of the ways. */
export function handWays(perf, side) {
  const { limbs, fingers } = perf.rig;
  if (!limbs[`arm${side}`]) return [];
  const both = Boolean(limbs[`arm${OTHER[side]}`]);
  return Object.keys(HAND_WAYS).filter(k => (k === 'grip' ? Object.keys(fingers[side] || {}).length : k === 'press' ? perf.skinned : both));
}

/** The bones of an arm that have a bone of the other arm against them, from the body out: [[own, other], ...]. */
function pairs(perf, side) {
  const { limbs, fingers } = perf.rig, a = limbs[`arm${side}`], b = limbs[`arm${OTHER[side]}`], up = i => perf.parentOf[i], out = [];
  // the collar bones are there when each arm hangs on a bone of its own
  if (up(a.upper) !== up(b.upper) && up(up(a.upper)) === up(up(b.upper))) out.push([up(a.upper), up(b.upper)]);
  out.push([a.upper, b.upper], [a.lower, b.lower], [a.end, b.end]);
  for (const [name, list] of Object.entries(fingers[side] || {})) list.forEach((i, k) => { const j = fingers[OTHER[side]]?.[name]?.[k]; if (j !== undefined) out.push([i, j]); });
  return out;
}

/** The turns that make one arm the mirror of the other: take() reads the other arm as it is now, put(seen) gives them to this one. */
function mirror(perf, side) {
  const { T, bones, restTurn, restWorld, rig } = perf, list = pairs(perf, side), root = perf.parentOf[list[0][0]], back = i => restTurn[i].clone().invert();
  const across = restWorld[rig.limbs.armL.upper].clone().sub(restWorld[rig.limbs.armR.upper]).normalize(), turn = i => bones[i].getWorldQuaternion(new T.Quaternion());
  const flip = q => { const v = new T.Vector3(q.x, q.y, q.z), k = v.dot(across); v.multiplyScalar(-1).addScaledVector(across, 2 * k); return new T.Quaternion(v.x, v.y, v.z, q.w); };
  const chest = () => turn(root).multiply(back(root));
  return {
    bones: list.map(([i]) => i),
    take() { const c = chest().invert(); return list.map(([, j]) => flip(c.clone().multiply(turn(j)).multiply(back(j)))); },
    put(seen) {
      const c = chest();
      list.forEach(([i], k) => {
        const parent = bones[i].parent.getWorldQuaternion(new T.Quaternion()).invert();
        bones[i].quaternion.copy(parent.multiply(c).multiply(seen[k]).multiply(restTurn[i])).normalize();
        bones[i].updateMatrixWorld(true);
      });
    },
  };
}

/** A row of [x, y, z] without the trembling: the middle of three, then a short bell. */
function calm(row) {
  const n = row.length, near = (list, i) => list[Math.min(n - 1, Math.max(0, i))], mid = row.map((_, i) => [0, 1, 2].map(c => [-1, 0, 1].map(j => near(row, i + j)[c]).sort((a, b) => a - b)[1]));
  return mid.map((_, i) => [0, 1, 2].map(c => [1, 2, 3, 2, 1].reduce((s, w, j) => s + w * near(mid, i + j - 2)[c], 0) / 9));
}

/**
 * Do it. `ask`: { do, side, from, to, at, bend }: the way, whose hand, the stretch in seconds of the movement (without it the
 * whole clip), the moment the pose or the hold is taken from, how much more the fingers are bent than there, degrees.
 * The hand comes and leaves softly inside the stretch, all but at the ends of the clip. Returns the layer.
 */
export function handle(it, ask, long) {
  const { perf, doc, sources } = it, { T } = perf, { do: way, side } = ask, from = Math.max(0, ask.from ?? 0), to = Math.min(long, ask.to ?? long), limb = perf.rig.limbs[`arm${side}`];
  if (!HAND_WAYS[way]) throw new Error(`с кистью нельзя сделать «${way}»; можно: ${Object.keys(HAND_WAYS).join(', ')}`);
  if (!handWays(perf, side).includes(way)) throw new Error(`${side === 'R' ? 'с правой' : side === 'L' ? 'с левой' : `«${side}»: нужна L или R —`} рукой этого персонажа так сделать нельзя: ${{ grip: 'у неё нет костей пальцев', press: 'у персонажа нет поверхности' }[way] || 'у него нет двух рук'}`);
  if (!(to > from)) throw new Error(`отрезок для кисти: конец должен быть позже начала, а движение длится ${long.toFixed(2)} с`);
  const at = Math.min(long, Math.max(0, ask.at ?? from)), pose = t => perf.pose(t, doc, sources, false);
  // the pose the clip ends in is a frame before the moment it begins anew
  const last = Math.min(to, long - 1e-3), n = Math.max(2, Math.ceil((last - from) / STEP) + 1), times = Array.from({ length: n }, (_, k) => from + (last - from) * k / (n - 1)), ease = Math.min(EASE, (to - from) / 3);
  const strength = t => Math.min(from > 1e-3 ? soft((t - from) / ease) : 1, to < long - 1e-3 ? soft((to - t) / ease) : 1);
  let list = [], act = null;
  if (way === 'mirror' || way === 'stay') {
    const arm = mirror(perf, side); list = arm.bones;
    let held = null;
    if (way === 'stay') { pose(at); held = arm.take(); }
    act = () => arm.put(held || arm.take());
  } else if (way === 'grip') {
    list = Object.values(perf.rig.fingers[side]).flat();
    pose(at);
    if (ask.bend) perf.bendFingers(side, ask.bend, 0);
    const held = list.map(i => perf.bones[i].quaternion.clone());
    act = () => list.forEach((i, k) => perf.bones[i].quaternion.copy(held[k]));
  } else {
    list = [limb.upper, limb.lower, limb.end];
    const by = calm(gaps(it, side, times));
    act = k => { const go = new T.Vector3(...by[k]).applyQuaternion(chestOf(perf, limb)); perf.solveLimb(limb, perf.bones[limb.end].getWorldPosition(new T.Vector3()).add(go)); };
  }
  return overlay(it, HAND_WAYS[way].layer(side), list, times, act, strength);
}

const chestOf = (perf, limb) => perf.bones[perf.parentOf[limb.upper]].getWorldQuaternion(new perf.T.Quaternion());

/** By how much the hand has to move at each of these moments to lie on the body, [x, y, z] beside the chest. */
function gaps(it, side, times) {
  const { perf, doc, sources } = it, { T } = perf, limb = perf.rig.limbs[`arm${side}`], feel = feeler(T, perf), far = FAR * perf.height, leave = LEAVE * perf.height;
  let met = false;
  const rows = times.map(t => {
    perf.pose(t, doc, sources, false);
    const end = () => perf.bones[limb.end].getWorldPosition(new T.Vector3()), was = end();
    for (let k = 0; k < TRIES; k += 1) {
      const near = WHERE.filter(g => feel.body[g]).map(g => feel.gap(side, g, far)).filter(Boolean).sort((a, b) => a.gap - b.gap)[0];
      if (!near) break;
      met = true;
      const by = leave - near.gap;
      if (Math.abs(by) < leave / 4) break;
      perf.solveLimb(limb, end().addScaledVector(near.normal, by));
    }
    return end().sub(was).applyQuaternion(chestOf(perf, limb).invert()).toArray();
  });
  if (!met) throw new Error(`${WHOSE[side].toLowerCase()} кисть здесь далеко от тела: прижимать не к чему. Возьмите отрезок, где она рядом`);
  return rows;
}
