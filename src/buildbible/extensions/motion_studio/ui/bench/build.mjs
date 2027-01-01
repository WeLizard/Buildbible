// What a skeleton is by its build, when its names tell nothing: «bone_0 … bone_51» of a rig made by a program, names in another
// language. A body is two alike sides about a middle line: the pair that reaches the floor are the legs, the long pair over them
// the arms, what goes up between the shoulders is the neck with the head. Every bone found is called by the open standard VRM,
// and from there on is read as any other name (`rig.mjs`). No DOM, no three.js.
import { describeRig } from './rig.mjs';

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], far = (a, b) => Math.hypot(...sub(a, b));
const angle = (a, b) => Math.acos(Math.min(1, Math.max(-1, dot(a, b) / (Math.hypot(...a) * Math.hypot(...b) || 1)))) * 180 / Math.PI;
const FINGERS = ['Index', 'Middle', 'Ring', 'Little'], JOINTS = ['Proximal', 'Intermediate', 'Distal'];

/** The bones of a limb by their names in the standard: { leftUpperArm: ['armL', 'upper'], … }. */
export const LIMB_SLOTS = Object.fromEntries(['left', 'right'].flatMap(side => [['UpperArm', 'arm', 'upper'], ['LowerArm', 'arm', 'lower'], ['Hand', 'arm', 'end'], ['UpperLeg', 'leg', 'upper'],
  ['LowerLeg', 'leg', 'lower'], ['Foot', 'leg', 'end'], ['Toes', 'leg', 'toe']].map(([what, limb, part]) => [side + what, [limb + (side === 'left' ? 'L' : 'R'), part]])));

/** Which bone is what: as a person or the file of the rig has told (`told`: Map index → name in the standard), else by the names, and
 *  when they name no limb — by the build. → { rig, called: the names it was read by, by: 'names' | 'build', guessed }.
 *  bones: [{ name, parent, at }]. */
export function knowRig(bones, told = null) {
  const own = describeRig(bones), built = Object.keys(own.limbs).length ? null : namesByBuild(bones), called = bones.map((b, i) => built?.names.get(i) ?? b.name);
  const first = built ? describeRig(bones.map((b, i) => ({ name: called[i], parent: b.parent }))) : own;
  if (told?.size) {
    for (const [i, slot] of told) {
      const [limb, part] = LIMB_SLOTS[slot] || [], was = slot === 'hips' ? first.hips : first.limbs[limb]?.[part] ?? -1;
      // what was taken for it stays a bone beside the limb
      called.forEach((name, k) => { if (k !== i && !told.has(k) && (k === was || name === slot)) called[k] = `${name} helper`; });
    }
    for (const [i, slot] of told) called[i] = slot;
  }
  const rig = told?.size ? describeRig(bones.map((b, i) => ({ name: called[i], parent: b.parent }))) : first;
  return { rig, called, by: built ? 'build' : 'names', guessed: Boolean(built?.guessed) };
}

/** The bones of a figure of the bench as they are read here. */
export const bonesOf = perf => perf.names.map((name, i) => ({ name, parent: perf.parentOf[i], at: perf.restWorld[i].toArray() }));

/** The bone over against this one on the other side of the body, −1 when it has none. */
export const twinOf = (bones, i) => alike(...measured(bones)).pair[i];

/** What the two sides are compared by: [places, height, how unlike two bones hang and carry]. */
function measured(bones) {
  const size = bones.map(() => 1), depth = bones.map(b => { let n = 0; for (let k = b.parent; k >= 0; k = bones[k].parent) n += 1; return n; }), ys = bones.map(b => b.at[1]);
  bones.forEach(b => { for (let k = b.parent; k >= 0; k = bones[k].parent) size[k] += 1; });
  return [bones.map(b => b.at), Math.max(...ys) - Math.min(...ys), (i, k) => Math.min(3, Math.abs(size[i] - size[k])) + Math.min(3, Math.abs(depth[i] - depth[k]))];
}

/** The line a body is alike about: { axis: 0 or 2, mid, pair: index → its twin on the other side or −1 }. */
function alike(at, height, likeness) {
  const close = 0.03 * height, off = 0.02 * height;
  let best = null;
  for (const axis of [0, 2]) {
    const line = at.map(p => p[axis]).sort((a, b) => a - b), mids = [(line[0] + line.at(-1)) / 2, line[line.length >> 1], 0];
    for (const mid of mids) {
      const twin = at.map((p, i) => {
        if (Math.abs(p[axis] - mid) < off) return -1;
        const there = [...p]; there[axis] = 2 * mid - p[axis];
        let near = -1, least = Infinity;
        // helpers stand in the very place of a joint: of several the one that hangs and carries alike
        at.forEach((q, k) => { const d = far(there, q); if (k !== i && d < close && d + 0.3 * close * likeness(i, k) < least) { near = k; least = d + 0.3 * close * likeness(i, k); } });
        return near;
      });
      const pair = twin.map((k, i) => (k >= 0 && twin[k] === i ? k : -1)), count = pair.filter(k => k >= 0).length;
      if (!best || count > best.count) best = { axis, mid, pair, count };
    }
  }
  return best;
}

/** The names of the bones of a body by its build: { names: Map index → name in the standard, guessed } or null when it is no body
 *  the bench knows. `guessed` — nothing shows where it looks, so its left and its right may have changed places.
 *  bones: [{ parent, at: [x, y, z] }], Y up, a parent is an index or −1. */
export function namesByBuild(bones) {
  const n = bones.length, at = bones.map(b => b.at), kids = bones.map(() => []);
  bones.forEach((b, i) => { if (b.parent >= 0) kids[b.parent].push(i); });
  const ys = at.map(p => p[1]), floor = Math.min(...ys), height = Math.max(...ys) - floor;
  if (n < 10 || !(height > 0)) return null;
  const under = i => [i, ...kids[i].flatMap(under)], up = i => { const out = []; for (let k = i; k >= 0; k = bones[k].parent) out.push(k); return out; };
  const body = alike(...measured(bones)), { axis, mid, pair } = body, aside = i => at[i][axis] - mid, central = i => pair[i] < 0 && Math.abs(aside(i)) < 0.03 * height;

  /** The longest way down the tree from a bone, the bone first. */
  const ways = new Map();
  const way = i => {
    if (ways.has(i)) return ways.get(i);
    const next = kids[i].map(k => ({ list: way(k).list, long: way(k).long + far(at[i], at[k]) })).sort((a, b) => b.long - a.long)[0];
    const own = { list: [i, ...(next?.list || [])], long: next?.long || 0 };
    ways.set(i, own);
    return own;
  };
  const along = list => list.slice(1).reduce((s, k, j) => s + far(at[k], at[list[j]]), 0);

  // the two alike branches that go from the middle line: where they begin and where they hang
  const sides = bones.map((b, i) => i).filter(i => pair[i] > i && up(i).slice(1).every(k => pair[k] < 0) && up(pair[i]).slice(1).every(k => pair[k] < 0))
    .map(i => ({ two: [i, pair[i]], over: up(i).slice(1).find(k => up(pair[i]).includes(k)) ?? -1, long: way(i).long, low: Math.min(...under(i).map(k => ys[k])) }))
    .filter(s => s.over >= 0);
  // a limb begins high and reaches the floor; the handles of a control rig lie on the floor
  const stand = sides.filter(s => s.low - floor < 0.12 * height && s.long > 0.2 * height && at[s.two[0]][1] - floor > 0.2 * height).sort((a, b) => b.long - a.long);
  if (!stand.length) return null;
  const four = stand.length > 1 && stand[1].over !== stand[0].over && stand[1].long > 0.5 * stand[0].long && up(stand[1].over).at(-1) === up(stand[0].over).at(-1);
  let legs = stand[0], arms = four ? stand[1] : null;
  /** What goes on from a bone by the middle line, away from the other pair: the neck with the head, or a tail. */
  const middle = (from, without) => kids[from].filter(k => central(k) && !without.some(s => under(k).includes(s.over) || s.two.some(t => under(k).includes(t)))).map(k => {
    const list = [k];
    for (let next; (next = kids[list.at(-1)].filter(central).sort((a, b) => way(b).long - way(a).long)[0]) !== undefined;) list.push(next);
    return { list, size: under(k).length, top: Math.max(...list.map(i => ys[i])), long: along([from, ...list]) };
  });
  if (four) {
    // a beast: its head is at one end and its tail at the other; the head has more on it, or stands higher
    const weigh = s => Math.max(0, ...middle(s.over, [legs, arms]).map(m => (m.top - floor) / height + m.size / n));
    if (weigh(legs) > weigh(arms)) [legs, arms] = [arms, legs];
  } else {
    const above = sides.filter(s => s !== legs && up(s.over).at(-1) === up(legs.over).at(-1) && s.long > 0.15 * height && at[s.two[0]][1] > at[legs.two[0]][1] && (s.over === legs.over || up(s.over).includes(legs.over) || ys[s.over] > ys[legs.over]));
    // hands have fingers, wings and long hair do not; wings grow over the arms
    const hands = s => Number(way(s.two[0]).list.some(k => kids[k].length >= 3));
    arms = above.sort((a, b) => hands(b) - hands(a) || (Math.min(a.long, b.long) > 0.25 * height ? at[a.two[0]][1] - at[b.two[0]][1] : b.long - a.long))[0] || null;
  }
  if (!arms) return null;

  const names = new Map(), call = (i, name) => { if (i >= 0 && !names.has(i)) names.set(i, name); };
  // the back, from what the legs hang on to what the arms do
  const hips = legs.over, back = up(arms.over), spine = back.includes(hips) ? back.slice(0, back.indexOf(hips)).reverse() : [arms.over].filter(i => i !== hips);
  call(hips, 'hips');
  spine.forEach((i, k) => call(i, `spine${k + 1}`));
  const top = middle(arms.over, [legs]).sort((a, b) => b.top - a.top || b.size - a.size)[0];
  if (top) {
    const { list } = top, holds = list.findIndex(i => kids[i].length > 1), last = list.length > 2 && !kids[list.at(-1)].length ? list.length - 2 : list.length - 1;
    const head = holds > 0 ? holds : last;
    list.forEach((i, k) => call(i, k < head ? `neck${k + 1}` : k === head ? 'head' : `head_end${k - head}`));
  }
  const rear = middle(hips, [arms]).filter(m => m.list.length > 1 && m.long > 0.1 * height).sort((a, b) => b.long - a.long)[0];
  if (rear && (four || ys[rear.list.at(-1)] < ys[hips])) rear.list.forEach((i, k) => call(i, `tail${k + 1}`));

  /** upper, lower and end of a limb: two bones nearly as long one after another. A joint passed over costs, so does a long rest beyond
   *  the end. What goes on in one line with the limb before its first joint is a piece of it, but for a collar bone: that one begins by
   *  the middle of the body. `end` — known already. */
  const bones3 = (list, end = -1) => {
    const run = list.map((_, k) => along(list.slice(0, k + 1))), last = list.length - 1;
    let best = null;
    for (let h = end > 0 ? end : 2; h <= (end > 0 ? end : last); h += 1) for (let a = 0; a <= Math.min(3, h - 2); a += 1) for (let b = a + 1; b < h; b += 1) {
      const one = run[b] - run[a], two = run[h] - run[b], step = a ? run[a] - run[a - 1] : 0;
      if (!(one > 0 && two > 0)) continue;
      const near = i => Math.abs(aside(i)) < 0.18 * Math.abs(aside(list[h])), piece = a && !near(list[a - 1]) && (step < 1e-6 || angle(sub(at[list[a]], at[list[a - 1]]), sub(at[list[b]], at[list[a]])) < 35);
      const odd = Math.abs(Math.log(one / two)) + 0.15 * (h - a - 2) + (end > 0 ? 0 : Math.max(0, (run[last] - run[h]) / two - 0.7)) + 0.3 * Math.max(0, run[a] / one - 1.3) + (piece ? 0.5 : 0) + (near(list[a]) ? 0.4 : 0);
      if (!best || odd < best.odd - 1e-6) best = { odd, pick: [list[a], list[b], list[h]], next: list[h + 1] ?? -1 };
    }
    return best && { odd: best.odd, pick: [...best.pick, best.next], collar: best.pick[0] === list[0] ? -1 : list[0] };
  };
  /** The joints of a limb one after another; of several in one place the first. */
  const lineOf = root => way(root).list.filter((i, k, all) => !k || far(at[i], at[all[k - 1]]) > 0.01 * height);
  const legOf = root => {
    const list = lineOf(root), long = ys[root] - floor, low = list.map((_, k) => k).filter(k => k >= 2 && ys[list[k]] - floor < 0.3 * long);
    const bend = k => (k + 1 < list.length ? angle(sub(at[list[k]], at[list[k - 1]]), sub(at[list[k + 1]], at[list[k]])) : 0);
    const foot = low.find(k => bend(k) > 25) ?? low.sort((a, b) => bend(b) - bend(a) || a - b)[0];
    if (foot === undefined) return null;
    // who walks on his toes bends twice over them: in the knee and in the hock, and the hock is his foot
    const turns = list.map((_, k) => k).filter(k => k > 0 && k < foot && bend(k) > 25);
    return bones3(list, turns.length > 1 ? turns.at(-1) : foot);
  };
  /** The chains that go from a hand; a handle of a weapon beside them is none. */
  const fingersOf = i => { const all = kids[i].map(x => way(x).list), long = all.filter(l => l.length > 1); return long.length > 1 ? long : all.length > 3 ? all : []; };
  const armOf = root => {
    const list = lineOf(root), fan = least => (i, k) => k >= 2 && fingersOf(i).length >= least, many = list.some(fan(3)) ? list.findIndex(fan(3)) : list.findLastIndex(fan(2));
    return list.length < 3 ? null : bones3(list, many);
  };
  // the leg of a beast is told by the order of its joints, its hock stands high; a front one has the shoulder blade over it
  const rows = four ? legs.two.map(i => lineOf(i).length) : [];
  const pawOf = (root, more = 0) => { const list = lineOf(root), pick = list.slice(more, more + 4); return pick.length < 3 ? null : { pick: [...pick, -1].slice(0, 4), collar: more ? list[0] : -1 }; };
  /** Both limbs of a pair are read alike: as the one that is told the better, the joints of the other are over against its own. */
  const both = (two, read) => {
    const [one, other] = two.map(read).map((l, k) => l && { ...l, k }).filter(Boolean).sort((a, b) => (a.odd ?? 0) - (b.odd ?? 0));
    if (!one) return [null, null];
    const there = way(two[1 - one.k]).list, over = i => { if (i < 0) return -1; const p = [...at[i]]; p[axis] = 2 * mid - p[axis]; const near = [...there].sort((a, b) => far(at[a], p) - far(at[b], p))[0]; return far(at[near], p) < 0.08 * height ? near : -1; };
    const twin = { pick: one.pick.map(over), collar: over(one.collar) }, good = twin.pick.slice(0, 3).every((i, k, all) => i >= 0 && all.indexOf(i) === k);
    const out = []; out[one.k] = one; out[1 - one.k] = good ? twin : other || null;
    return out;
  };
  const leg = both(legs.two, i => (four ? pawOf(i) : legOf(i))), arm = both(arms.two, i => (four ? pawOf(i, Math.max(0, lineOf(i).length - rows[arms.two.indexOf(i)])) : armOf(i)));
  if (leg.some(x => !x) || arm.some(x => !x)) return null;

  // where it looks: the way of its toes, of a beast — from the hips to the chest
  const ahead = four ? sub(at[arms.over], at[legs.over]) : leg.reduce((s, { pick: [,, foot, toe] }) => (toe >= 0 ? sub(at[toe], sub(at[foot], s)) : s), [0, 0, 0]), flat = axis === 0 ? 2 : 0;
  const guessed = Math.abs(ahead[flat]) < 0.01 * height, looks = guessed ? 1 : Math.sign(ahead[flat]);
  const left = axis === 0 ? looks : -looks;  // up × ahead
  const sideOf = i => (Math.sign(aside(i)) === left ? 'left' : 'right');
  legs.two.forEach((root, k) => { const s = sideOf(root); ['UpperLeg', 'LowerLeg', 'Foot', 'Toes'].forEach((what, j) => call(leg[k].pick[j], s + what)); });
  arms.two.forEach((root, k) => {
    const s = sideOf(root), { pick, collar } = arm[k], hand = pick[2];
    call(collar, `${s}Shoulder`);
    ['UpperArm', 'LowerArm', 'Hand'].forEach((what, j) => call(pick[j], s + what));
    if (four) { call(pick[3] ?? -1, `${s}IndexProximal`); return; }
    const chains = fingersOf(hand);
    if (!chains.length) return;
    // the thumb begins nearest to the wrist and goes aside of the others; they lie in a row from its side of the palm
    const points = l => sub(at[l[1] ?? l[0]], at[hand]), total = list => list.reduce((m, l) => m.map((v, j) => v + points(l)[j]), [0, 0, 0]), mean = total(chains);
    const apart = l => far(at[l[0]], at[hand]) / height * 400 - angle(points(l), mean), thumb = [...chains].sort((a, b) => apart(a) - apart(b))[0];
    const others = chains.filter(l => l !== thumb), on = total(others), base = sub(at[thumb[0]], at[hand]).map((v, j) => v + points(thumb)[j]), across = base.map((v, j) => v - on[j] * dot(base, on) / (dot(on, on) || 1));
    const row = others.sort((a, b) => dot(points(b), across) - dot(points(a), across)), called = row.length === 3 ? [FINGERS[0], FINGERS[1], FINGERS[3]] : FINGERS;
    const give = (l, what) => {
      // four joints: the first is inside the palm when it is nearer to the wrist than to the next one, else the last is the tip
      const first = what !== 'Thumb' && l.length > 3 && far(at[l[0]], at[hand]) < far(at[l[0]], at[l[1]]) ? 1 : 0;
      JOINTS.forEach((joint, j) => call(l[first + j] ?? -1, s + what + joint));
    };
    give(thumb, 'Thumb');
    row.slice(0, 4).forEach((l, j) => give(l, called[j]));
  });
  return { names, guessed };
}
