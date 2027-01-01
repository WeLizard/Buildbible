// How a figure stands on the floor. As a rule it does so as it rests. But a model made for heels rests on its toes with nothing under its
// heels, and so does one whose feet hang: a movement put on it from that rest would walk on tiptoe, its feet bent down by what the
// rest lacks. Such a figure is taken to stand with its feet flat and its toes on the floor, the body so much lower.
import { newDoc } from './doc.mjs';
import { smooth } from './ground.mjs';
import { isHuman } from './rig.mjs';

const DEG = 180 / Math.PI;
// From the ankle to the ball a bare foot flat on the floor goes down by 20–37° in the rigs looked at. One that goes down much steeper stands on
// its toes at rest: put flat it is not bent up.
const FLAT = -27, TIPTOE = -42;
const HUNG = 0.015;  // what of a foot at rest is no higher than this over its lowest point is on the floor, shares of the height
const HEEL = 0.55;   // and that is the heel of a shoe when it is so far under the line from the ankle to the ball, shares of that line: a bare sole is nearer
const TRUST = 20;    // degrees the skin of a sole may tell other than the bones do
const EVEN = 8;      // degrees toes may point down at rest and still lie on the floor: more, and they hang with their foot
const SHOD = 8;      // degrees a foot in a shoe with a heel stands off its rest at most: bare, it comes down to the floor or up on its toes by itself
const FLOOR = 0.05;  // a figure stands on the floor of its scene, or its soles are farther from it than this, shares of the height

const under = (perf, i, root) => { for (let k = i; k >= 0; k = perf.parentOf[k]) if (k === root) return true; return false; };
const soles = perf => (isHuman(perf) ? Object.values(perf.rig.limbs).filter(l => l.stands) : []);
/** Degrees from the ankle of a limb down to its ball in a pose: `at(i)` — where a bone is. */
const slopeOf = (at, l) => { const v = at(l.toe).clone().sub(at(l.end)), long = v.length(); return long > 1e-4 ? Math.asin(v.y / long) * DEG : FLAT; };
const lowest = (list, of) => list.reduce((m, v) => Math.min(m, of(v)), Infinity);
/** The turn from 0 to 90° at which `over` comes down to nothing, in radians. */
const level = over => { let [a, b] = [0, Math.PI / 2]; for (let k = 0; k < 24; k += 1) { const mid = (a + b) / 2; if (over(mid) > 0) a = mid; else b = mid; } return a; };
const skinOf = (perf, i) => { const s = perf.skinned ? perf.skin.get(i) || [] : [], out = []; for (let k = 0; k < s.length; k += 3) out.push(new perf.T.Vector3(s[k], s[k + 1], s[k + 2])); return out; };

/** How far the toes of a limb point down at rest beside lying on the floor, in radians. `flat(v)` — a way in the plane of the foot. */
function hungToes(perf, limb, flat, by) {
  const at = k => perf.restWorld[k], all = limb.toes.flatMap(t => perf.bones.flatMap((_, i) => (under(perf, i, t) ? skinOf(perf, i).map(p => flat(p.sub(at(t)))) : [])));
  if (all.length < 8) {  // no skin: they lie on the floor or go with the foot, whichever is nearer
    const tips = limb.toes.flatMap(t => perf.bones.map((_, i) => i).filter(i => i !== t && under(perf, i, t)).map(i => flat(at(i).clone().sub(at(t)))));
    const tip = tips.sort((a, b) => Math.hypot(...b) - Math.hypot(...a))[0];
    return tip && Math.atan2(tip[1], tip[0]) * DEG < -EVEN - by * DEG / 2 ? by : 0;
  }
  // their underside from where they begin to their tips is level when they lie on the floor
  const mean = [0, 1].map(k => all.reduce((sum, v) => sum + v[k], 0)), far = ([x, y]) => (x * mean[0] + y * mean[1]), half = Math.max(...all.map(far)) / 2;
  const back = all.filter(v => far(v) < half), tips = all.filter(v => far(v) >= half), y = a => ([x, z]) => z * Math.cos(a) + x * Math.sin(a);
  const a = back.length > 3 && tips.length > 3 ? level(k => lowest(back, y(k)) - lowest(tips, y(k))) : 0;
  return a * DEG > EVEN ? Math.min(a, by) : 0;
}

/** A foot put flat: { turn: from rest, in the scene; toes: the same of its toes; way: where it points along the floor; rests: it stands on that rest itself, flat or in a shoe with a heel }. */
export function flatFoot(perf, limb) {
  const { T } = perf, at = k => perf.restWorld[k], ankle = at(limb.end), turn = new T.Quaternion(), toes = new T.Quaternion(), up = new T.Vector3(0, 1, 0);
  const line = limb.toe >= 0 ? at(limb.toe).clone().sub(ankle) : perf.front.clone(), way = line.clone().setY(0), long = line.length();
  if (way.length() < 1e-4) way.copy(perf.front);
  way.normalize();
  const down = limb.toe >= 0 ? slopeOf(at, limb) : FLAT;
  const told = perf.reference?.zero.get(limb.end);  // the one who made the rig knows it better than it is seen
  if (!isHuman(perf) || down >= TIPTOE) return { turn: told ? turn.copy(told) : turn, toes, way, rests: true };
  const side = way.clone().cross(up), usual = FLAT - down, flat = v => [v.dot(way), v.y], hung = hungToes(perf, limb, flat, usual / DEG);
  // the skin of the foot from its ankle, ahead and up: of the heel, of the ball, and of the toes, which go with the ball and turn by themselves
  const [cos, sin] = [Math.cos(down / DEG), Math.sin(down / DEG)], heel = [], ball = [], ahead = [];
  perf.bones.forEach((_, i) => {
    if (!under(perf, i, limb.end)) return;
    const toe = limb.toes.find(t => under(perf, i, t)), root = toe === undefined ? null : flat(at(toe).clone().sub(ankle));
    for (const p of skinOf(perf, i)) { const [x, y] = flat(p.sub(ankle)), far = (x * cos + y * sin) / long; if (root) ahead.push([x, y, root]); else if (far < 0.3) heel.push([x, y]); else if (far > 0.7) ball.push([x, y]); }
  });
  const turned = ([x, y], a) => y * Math.cos(a) + x * Math.sin(a), toe = ([x, y, root], a) => turned([x - root[0], y - root[1]], hung) + turned(root, a);
  const over = a => lowest(heel, v => turned(v, a)) - Math.min(lowest(ball, v => turned(v, a)), lowest(ahead, v => toe(v, a)));
  const all = [...heel, ...ball, ...ahead], floor = lowest(all, v => v[1]);
  // without skin a shoe with a heel looks the same as a foot that hangs, and only a movement tells: `standBy`
  const rests = perf.skinned ? all.filter(([x, y]) => x * sin - y * cos > HEEL * long && y < floor + HUNG * perf.height).length > 3 : !perf.bare;
  if (told) return { turn: turn.copy(told), toes: toes.setFromAxisAngle(side, hung), way, rests };
  let by = usual;
  if (!rests && heel.length > 3 && ball.length + ahead.length > 3) { const a = level(over) * DEG; if (Math.abs(a - usual) < TRUST) by = a; }
  return { turn: turn.setFromAxisAngle(side, by / DEG), toes: toes.setFromAxisAngle(side, hung), way, rests };
}

/** A figure without skin that rests with its heels up: its own movement (a source of it, null — none) tells whether it stands so, in shoes
 *  with heels, or puts its feet flat. Call it before `standOf` is asked about that movement. */
export function standBy(perf, source) {
  const steep = perf.skinned ? [] : soles(perf).filter(l => l.toe >= 0 && slopeOf(k => perf.restWorld[k], l) < TIPTOE);
  if (!steep.length) return;
  let bare = false;
  if (source) {
    const n = Math.min(120, Math.ceil(source.duration * 15)), doc = newDoc(), sources = { base: source, strips: new Map() }, rows = [], at = i => perf.bones[i].getWorldPosition(new perf.T.Vector3());
    const feet = steep.map(l => { const rest = slopeOf(k => perf.restWorld[k], l); return { l, rest, room: Math.min(SHOD, (FLAT - rest) / 2) }; });
    for (let f = 0; f <= n; f += 1) { perf.pose(source.duration * f / (n || 1), doc, sources, false); feet.forEach(({ l, rest, room }) => rows.push({ y: at(l.toe).y, off: Math.abs(slopeOf(at, l) - rest) / room })); }
    const floor = lowest(rows, r => r.y), stands = rows.filter(r => r.y < floor + HUNG * perf.height).map(r => r.off).sort((a, b) => a - b);
    bare = stands[stands.length >> 1] > 1;  // most of the time it is on the floor
  }
  if (Boolean(perf.bare) !== bare) Object.assign(perf, { bare, _stood: undefined, _scales: undefined, _gauge: undefined });
}

/**
 * The figure as it stands: { world, turn: where its bones are then and how they are turned, as `restWorld` and `restTurn` tell of its rest;
 * own: it is not its rest; place(i, p): where a point of the skin of a bone is then; toes: Map of the toe bones to their turns
 * under the parent }. Every foot is as high as it is on the floor, the body as its straightest leg holds it: lengths are measured at rest,
 * not here. A figure that stands as it rests has the very lists of its rest here.
 */
export function standOf(perf) {
  if (perf._stood) return perf._stood;
  const { restWorld, restTurn, height } = perf, legs = soles(perf).map(l => ({ l, ...flatFoot(perf, l) }));
  if (legs.every(f => f.rests)) return (perf._stood = { world: restWorld, turn: restTurn, own: false, place: (i, p) => p, toes: new Map() });
  const world = restWorld.map(p => p.clone()), turn = restTurn.map(q => q.clone()), moved = new Map(), toes = new Map();
  const low = (l, put) => lowest(perf.bones.flatMap((_, i) => (under(perf, i, l.end) ? skinOf(perf, i).map(p => put(i, p).y) : [])), y => y);
  const rest = Math.min(...legs.map(({ l }) => low(l, (i, p) => p))), floor = Math.abs(rest) < FLOOR * height ? 0 : rest, lifts = [];
  for (const { l, turn: q, toes: bent, rests } of legs) {
    if (rests) { lifts.push(0); continue; }
    const from = restWorld[l.end], round = p => p.clone().sub(from).applyQuaternion(q).add(from), puts = new Map();
    perf.bones.forEach((_, i) => {
      if (!under(perf, i, l.end)) return;
      const toe = l.toes.find(t => under(perf, i, t)), ball = toe === undefined ? null : round(restWorld[toe]);
      puts.set(i, ball ? p => p.clone().sub(restWorld[toe]).applyQuaternion(bent).add(ball) : round);
      turn[i].premultiply(ball ? bent : q);
    });
    for (const t of l.toes) toes.set(t, turn[perf.parentOf[t]].clone().invert().multiply(turn[t]));
    // its sole comes to the floor
    const now = low(l, (i, p) => puts.get(i)(p)), lift = Number.isFinite(now) && Number.isFinite(floor) ? floor - now : restWorld[l.toe].y - round(restWorld[l.toe]).y;
    lifts.push(lift);
    for (const [i, put] of puts) { moved.set(i, p => { const to = put(p); to.y += lift; return to; }); world[i].copy(moved.get(i)(restWorld[i])); }
  }
  const body = Math.max(...lifts);
  world.forEach((p, i) => { if (!moved.has(i)) p.y += body; });
  const place = (i, p) => { if (moved.has(i)) return moved.get(i)(p); const to = p.clone(); to.y += body; return to; };
  return (perf._stood = { world, turn, own: true, place, toes });
}

/** How high a bone is over where it is when the figure stands. */
export const overFloor = (perf, i) => perf.bones[i].getWorldPosition(new perf.T.Vector3()).y - standOf(perf).world[i].y;
/** How much of a joint of the foot is on the floor: 1 — it stands there, 0 — it is in the air. */
export const grounding = (perf, i) => 1 - smooth(overFloor(perf, i) / perf.height, 0.015, 0.085);
/** How much a foot bears: its ankle may be up, on its toes it still does. */
export const footing = (perf, limb) => Math.max(...[limb.end, limb.toe].filter(i => i >= 0).map(i => grounding(perf, i)));
